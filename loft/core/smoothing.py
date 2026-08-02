"""Canonical corridor-path smoothing algorithms.

The public :func:`smooth_path` API consumes and returns three-dimensional
points.  Method names are intentionally strict: configuration aliases belong
in migrations, not in the simulation core.

When ``smooth_z`` is false, an algorithm only changes the plan-view geometry.
Altitude is then sampled from the original 3-D polyline by normalized local
arc length.  This preserves authored climb, level, and descent portions instead
of replacing them with one start-to-end altitude ramp.
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Iterable, Sequence


Point = tuple[float, ...]
Point3D = tuple[float, float, float]

CANONICAL_SMOOTHING_METHODS = (
    "catmull_rom",
    "bspline",
    "nurbs",
    "chaikin",
)


def smooth_path(
    points: Iterable[Sequence[float]],
    *,
    method: str,
    smooth_z: bool = False,
    samples_per_segment: int = 12,
    num_points: int = 50,
    chaikin_iterations: int = 2,
    tension: float = 0.8,
    weights: Sequence[float] | None = None,
    anchors: Sequence[bool] | None = None,
    start_tangent_reference: Sequence[float] | None = None,
    end_tangent_reference: Sequence[float] | None = None,
) -> list[Point3D]:
    """Return a smoothed 3-D path using one canonical method.

    ``weights`` and ``anchors`` are used by ``nurbs`` only. Missing weights
    default to ``1``; the first and last points are always NURBS anchors.

    ``start_tangent_reference`` / ``end_tangent_reference`` are used by
    ``catmull_rom`` only (the Hermite family, the only one whose endpoint
    tangent is a free parameter). Each replaces the mirrored phantom control
    point the curve otherwise fabricates from its own first/last segment, so
    the endpoint tangent can be taken across a corridor boundary instead
    (see ``blend_endpoint_tangents``).

    Args:
        points: Ordered ``(x, y, z)`` waypoints.
        method: One exact value from :data:`CANONICAL_SMOOTHING_METHODS`.
        smooth_z: Smooth XYZ when true; otherwise preserve the source altitude
            profile by local arc-length sampling.
        samples_per_segment: Catmull-Rom samples for each source segment.
        num_points: Target sampling density for B-spline and NURBS.
        chaikin_iterations: Number of Chaikin corner-cutting passes.
        tension: Catmull-Rom tension, clamped to ``[0, 1]``.
        weights: Optional positive NURBS weights aligned with ``points``.
        anchors: Optional NURBS hard anchors aligned with ``points``.
        start_tangent_reference: Optional ``(x, y, z)`` point BEFORE the first
            waypoint, used as the leading Catmull-Rom control point.
        end_tangent_reference: Optional ``(x, y, z)`` point AFTER the last
            waypoint, used as the trailing Catmull-Rom control point.

    Raises:
        ValueError: If the method is not canonical or a point is not finite 3-D
            geometry.
    """

    if method not in CANONICAL_SMOOTHING_METHODS:
        expected = ", ".join(CANONICAL_SMOOTHING_METHODS)
        raise ValueError(
            f"Unsupported smoothing method {method!r}; expected one of: {expected}"
        )

    source, kept_indices, source_count = _coerce_and_clean_points(points)
    if len(source) < 3:
        return source

    working: list[Point]
    if smooth_z:
        working = list(source)
    else:
        working = [(point[0], point[1]) for point in source]

    if method == "catmull_rom":
        dimensions = len(working[0])
        result = _catmull_rom_path(
            working,
            samples_per_segment=max(2, int(samples_per_segment)),
            tension=min(1.0, max(0.0, float(tension))),
            before=_tangent_reference(start_tangent_reference, dimensions),
            after=_tangent_reference(end_tangent_reference, dimensions),
        )
    elif method == "bspline":
        result = _bspline_path(working, max(2, int(num_points)))
    elif method == "nurbs":
        result = _anchored_nurbs_path(
            working,
            _aligned_values(weights, source_count, kept_indices, default=1.0),
            _aligned_values(anchors, source_count, kept_indices, default=False),
            max(2, int(num_points)),
        )
    else:
        result = _chaikin_path(
            working,
            iterations=max(1, int(chaikin_iterations)),
        )

    if smooth_z:
        smoothed = [
            (float(point[0]), float(point[1]), float(point[2]))
            for point in result
        ]
    else:
        smoothed = _restore_altitude_by_arclength(result, source)

    return _force_3d_endpoints(smoothed, source)


def _coerce_and_clean_points(
    points: Iterable[Sequence[float]],
    *,
    tolerance: float = 0.1,
) -> tuple[list[Point3D], list[int], int]:
    raw: list[Point3D] = []
    for index, point in enumerate(points):
        if len(point) != 3:
            raise ValueError(
                f"Smoothing point {index} must contain exactly three coordinates"
            )
        converted = (float(point[0]), float(point[1]), float(point[2]))
        if not all(math.isfinite(value) for value in converted):
            raise ValueError(f"Smoothing point {index} contains a non-finite value")
        raw.append(converted)

    clean: list[Point3D] = []
    kept_indices: list[int] = []
    for index, point in enumerate(raw):
        if not clean or _distance(point, clean[-1]) > tolerance:
            clean.append(point)
            kept_indices.append(index)
    return clean, kept_indices, len(raw)


def _aligned_values(
    values: Sequence[object] | None,
    source_count: int,
    kept_indices: Sequence[int],
    *,
    default: object,
) -> list[object]:
    aligned = [default] * source_count
    if values is not None:
        for index, value in enumerate(values[:source_count]):
            aligned[index] = value
    return [aligned[index] for index in kept_indices]


def _tangent_reference(
    reference: Sequence[float] | None,
    dimensions: int,
) -> Point | None:
    """Project an optional 3-D tangent reference onto the working dimensions."""
    if reference is None:
        return None
    values = tuple(float(value) for value in reference)
    if len(values) < dimensions or not all(math.isfinite(v) for v in values):
        return None
    return values[:dimensions]


def _catmull_rom_path(
    waypoints: Sequence[Point],
    *,
    samples_per_segment: int,
    tension: float,
    before: Point | None = None,
    after: Point | None = None,
) -> list[Point]:
    clean = _clean_points(waypoints, tolerance=0.1)
    if len(clean) < 3:
        return clean

    start_scale = max(_distance(clean[1], clean[0]), 1.0)
    end_scale = max(_distance(clean[-1], clean[-2]), 1.0)
    p_before = (
        before
        if before is not None and _distance(before, clean[0]) > 0.1
        else _sub(
            clean[0],
            _scale(_unit_or_default(_sub(clean[1], clean[0])), start_scale),
        )
    )
    p_after = (
        after
        if after is not None and _distance(after, clean[-1]) > 0.1
        else _add(
            clean[-1],
            _scale(_unit_or_default(_sub(clean[-1], clean[-2])), end_scale),
        )
    )
    extended = [p_before, *clean, p_after]
    tangent_scale = 0.5 * (1.0 - tension)
    smoothed: list[Point] = []

    for index in range(1, len(extended) - 2):
        p0, p1, p2, p3 = extended[index - 1 : index + 3]
        m1 = _scale(_sub(p2, p0), tangent_scale)
        m2 = _scale(_sub(p3, p1), tangent_scale)
        for sample_index in range(samples_per_segment):
            if index > 1 and sample_index == 0:
                continue
            t = sample_index / float(samples_per_segment - 1)
            h00 = 2 * t**3 - 3 * t**2 + 1
            h10 = t**3 - 2 * t**2 + t
            h01 = -2 * t**3 + 3 * t**2
            h11 = t**3 - t**2
            smoothed.append(
                tuple(
                    h00 * p1[dimension]
                    + h10 * m1[dimension]
                    + h01 * p2[dimension]
                    + h11 * m2[dimension]
                    for dimension in range(len(p1))
                )
            )
    return smoothed


def _bspline_path(waypoints: Sequence[Point], num_points: int) -> list[Point]:
    clean = _clean_points(waypoints, tolerance=0.1)
    if len(clean) < 3:
        return clean
    if len(clean) < 4:
        return _catmull_rom_path(
            clean,
            samples_per_segment=max(2, num_points // 2),
            tension=0.5,
        )

    dimension_count = len(clean[0])
    controls = [clean[0], clean[0], clean[0], *clean, clean[-1], clean[-1], clean[-1]]
    span_count = len(controls) - 3
    samples_per_span = max(2, math.ceil(num_points / span_count))
    result: list[Point] = []

    for index in range(span_count):
        p0, p1, p2, p3 = controls[index : index + 4]
        for sample_index in range(samples_per_span):
            if index > 0 and sample_index == 0:
                continue
            t = sample_index / float(samples_per_span - 1)
            b0 = (1 - t) ** 3 / 6.0
            b1 = (3 * t**3 - 6 * t**2 + 4) / 6.0
            b2 = (-3 * t**3 + 3 * t**2 + 3 * t + 1) / 6.0
            b3 = t**3 / 6.0
            result.append(
                tuple(
                    b0 * p0[dimension]
                    + b1 * p1[dimension]
                    + b2 * p2[dimension]
                    + b3 * p3[dimension]
                    for dimension in range(dimension_count)
                )
            )
            if len(result) >= num_points:
                break
        if len(result) >= num_points:
            break
    return _force_endpoints(result, clean)


def _chaikin_path(
    waypoints: Sequence[Point],
    *,
    iterations: int,
) -> list[Point]:
    points = _clean_points(waypoints, tolerance=0.1)
    if len(points) < 3:
        return points
    for _ in range(iterations):
        refined = [points[0]]
        for p0, p1 in zip(points, points[1:]):
            refined.append(
                tuple(0.75 * p0[d] + 0.25 * p1[d] for d in range(len(p0)))
            )
            refined.append(
                tuple(0.25 * p0[d] + 0.75 * p1[d] for d in range(len(p0)))
            )
        refined.append(points[-1])
        points = refined
    return points


def _anchored_nurbs_path(
    waypoints: Sequence[Point],
    weights: Sequence[object],
    anchors: Sequence[object],
    num_points: int,
) -> list[Point]:
    clean: list[Point] = []
    kept_indices: list[int] = []
    for index, point in enumerate(waypoints):
        if not clean or _distance(point, clean[-1]) > 0.1:
            clean.append(point)
            kept_indices.append(index)
    if len(clean) < 3:
        return clean

    source_weights = _positive_weights(weights, len(waypoints))
    source_anchors = _boolean_anchors(anchors, len(waypoints))
    point_weights = [source_weights[index] for index in kept_indices]
    point_anchors = [source_anchors[index] for index in kept_indices]
    point_anchors[0] = True
    point_anchors[-1] = True
    split_indices = [index for index, anchor in enumerate(point_anchors) if anchor]

    lengths = [
        max(_polyline_length_2d(clean[start : end + 1]), 1.0)
        for start, end in zip(split_indices, split_indices[1:])
    ]
    total_length = sum(lengths) or 1.0
    result: list[Point] = []

    for span_index, (start, end) in enumerate(zip(split_indices, split_indices[1:])):
        segment = clean[start : end + 1]
        segment_weights = point_weights[start : end + 1]
        if len(segment) < 2:
            continue
        samples = max(2, int(round(num_points * lengths[span_index] / total_length)))
        curve = _nurbs_segment(segment, segment_weights, samples)
        if span_index > 0 and curve:
            curve = curve[1:]
        result.extend(curve)
    return _force_endpoints(result, clean)


def _nurbs_segment(
    points: Sequence[Point],
    weights: Sequence[float],
    samples: int,
) -> list[Point]:
    if len(points) < 3:
        return _resample_polyline(points, samples)

    controls, control_weights = _with_pseudo_waypoints(points, weights)
    degree = min(3, len(controls) - 1)
    knots = _open_uniform_knots(len(controls), degree)
    dimension_count = len(controls[0])
    result: list[Point] = []
    denominator = max(samples - 1, 1)

    for sample_index in range(samples):
        u = sample_index / float(denominator)
        numerator = [0.0] * dimension_count
        rational_denominator = 0.0
        for index, control in enumerate(controls):
            basis = _basis_function(index, degree, u, knots)
            weighted_basis = basis * control_weights[index]
            rational_denominator += weighted_basis
            for dimension in range(dimension_count):
                numerator[dimension] += weighted_basis * control[dimension]
        if rational_denominator <= 1e-12:
            result.append(controls[-1] if sample_index == samples - 1 else controls[0])
        else:
            result.append(
                tuple(value / rational_denominator for value in numerator)
            )
    return _force_endpoints(result, points)


def _with_pseudo_waypoints(
    points: Sequence[Point],
    weights: Sequence[float],
) -> tuple[list[Point], list[float]]:
    controls: list[Point] = []
    control_weights: list[float] = []
    for index, point in enumerate(points):
        controls.append(point)
        control_weights.append(max(float(weights[index]), 1e-6))
        if index < len(points) - 1:
            following = points[index + 1]
            controls.append(
                tuple(
                    (point[dimension] + following[dimension]) / 2.0
                    for dimension in range(len(point))
                )
            )
            control_weights.append(1.0)
    return controls, control_weights


def _open_uniform_knots(control_count: int, degree: int) -> list[float]:
    interior_count = max(control_count - degree - 1, 0)
    knots = [0.0] * (degree + 1)
    if interior_count:
        knots.extend(
            index / float(interior_count + 1)
            for index in range(1, interior_count + 1)
        )
    knots.extend([1.0] * (degree + 1))
    return knots


def _basis_function(index: int, degree: int, u: float, knots: Sequence[float]) -> float:
    if degree == 0:
        if knots[index] <= u < knots[index + 1] or (
            u >= 1.0 and knots[index + 1] >= 1.0
        ):
            return 1.0
        return 0.0
    left = 0.0
    left_denominator = knots[index + degree] - knots[index]
    if left_denominator > 1e-12:
        left = (
            (u - knots[index])
            / left_denominator
            * _basis_function(index, degree - 1, u, knots)
        )
    right = 0.0
    right_denominator = knots[index + degree + 1] - knots[index + 1]
    if right_denominator > 1e-12:
        right = (
            (knots[index + degree + 1] - u)
            / right_denominator
            * _basis_function(index + 1, degree - 1, u, knots)
        )
    return left + right


def _positive_weights(values: Sequence[object], count: int) -> list[float]:
    result = [1.0] * count
    for index, value in enumerate(values[:count]):
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(numeric) and numeric > 0.0:
            result[index] = numeric
    return result


def _boolean_anchors(values: Sequence[object], count: int) -> list[bool]:
    result = [False] * count
    for index, value in enumerate(values[:count]):
        result[index] = bool(value)
    return result


def _resample_polyline(points: Sequence[Point], samples: int) -> list[Point]:
    if len(points) < 2 or samples <= 2:
        return list(points)
    # Keep the Editor's NURBS span sampling convention: allocate samples by
    # plan-view length even when the control points are 3-D.
    total = _polyline_length_2d(points)
    if total <= 1e-6:
        return list(points)
    targets = [total * index / float(samples - 1) for index in range(samples)]
    result = [points[0]]
    current_length = 0.0
    segment = 0
    for target in targets[1:-1]:
        while segment < len(points) - 2:
            segment_length = _distance(points[segment], points[segment + 1])
            if current_length + segment_length >= target:
                break
            current_length += segment_length
            segment += 1
        start = points[segment]
        end = points[segment + 1]
        segment_length = max(_distance(start, end), 1e-6)
        ratio = min(1.0, max(0.0, (target - current_length) / segment_length))
        result.append(
            tuple(
                start[dimension]
                + (end[dimension] - start[dimension]) * ratio
                for dimension in range(len(start))
            )
        )
    result.append(points[-1])
    return result


def _restore_altitude_by_arclength(
    smoothed_xy: Sequence[Point],
    source: Sequence[Point3D],
) -> list[Point3D]:
    """Attach source altitude by normalized source/smoothed arc length."""

    if not smoothed_xy:
        return list(source)
    source_lengths = _cumulative_lengths(source)
    source_total = source_lengths[-1]
    smoothed_lengths = _cumulative_lengths(smoothed_xy)
    smoothed_total = smoothed_lengths[-1]
    denominator = max(len(smoothed_xy) - 1, 1)
    result: list[Point3D] = []

    for index, point in enumerate(smoothed_xy):
        if smoothed_total > 1e-12:
            progress = smoothed_lengths[index] / smoothed_total
        else:
            progress = index / float(denominator)
        target = progress * source_total
        source_point = _interpolate_point(source, source_lengths, target)
        result.append((float(point[0]), float(point[1]), float(source_point[2])))
    return result


def _interpolate_point(
    points: Sequence[Point],
    cumulative: Sequence[float],
    target: float,
) -> Point:
    if target <= 0.0:
        return points[0]
    if target >= cumulative[-1]:
        return points[-1]
    segment = max(0, bisect.bisect_right(cumulative, target) - 1)
    segment = min(segment, len(points) - 2)
    length = cumulative[segment + 1] - cumulative[segment]
    if length <= 1e-12:
        return points[segment]
    ratio = (target - cumulative[segment]) / length
    return tuple(
        points[segment][dimension]
        + (points[segment + 1][dimension] - points[segment][dimension]) * ratio
        for dimension in range(len(points[segment]))
    )


def _cumulative_lengths(points: Sequence[Point]) -> list[float]:
    cumulative = [0.0]
    for start, end in zip(points, points[1:]):
        cumulative.append(cumulative[-1] + _distance(start, end))
    return cumulative


def _clean_points(points: Sequence[Point], *, tolerance: float) -> list[Point]:
    clean: list[Point] = []
    for point in points:
        if not clean or _distance(point, clean[-1]) > tolerance:
            clean.append(tuple(float(value) for value in point))
    return clean


def _distance(first: Sequence[float], second: Sequence[float]) -> float:
    return math.sqrt(
        sum((first[index] - second[index]) ** 2 for index in range(len(first)))
    )


def _polyline_length_2d(points: Sequence[Point]) -> float:
    return sum(
        math.hypot(start[0] - end[0], start[1] - end[1])
        for start, end in zip(points, points[1:])
    )


def _add(first: Point, second: Point) -> Point:
    return tuple(first[index] + second[index] for index in range(len(first)))


def _sub(first: Point, second: Point) -> Point:
    return tuple(first[index] - second[index] for index in range(len(first)))


def _scale(point: Point, factor: float) -> Point:
    return tuple(value * factor for value in point)


def _unit_or_default(vector: Point) -> Point:
    norm = math.sqrt(sum(component * component for component in vector))
    if norm < 1e-9:
        fallback = [0.0] * len(vector)
        fallback[0] = 1.0
        return tuple(fallback)
    return tuple(component / norm for component in vector)


def _force_endpoints(points: Sequence[Point], source: Sequence[Point]) -> list[Point]:
    if not points:
        return list(source)
    result = list(points)
    result[0] = source[0]
    result[-1] = source[-1]
    return result


def _force_3d_endpoints(
    points: Sequence[Point3D],
    source: Sequence[Point3D],
) -> list[Point3D]:
    if not points:
        return list(source)
    result = list(points)
    result[0] = source[0]
    result[-1] = source[-1]
    return result


__all__ = ["CANONICAL_SMOOTHING_METHODS", "Point3D", "smooth_path"]
