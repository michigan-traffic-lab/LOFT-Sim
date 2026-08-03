"""Canonical corridor-path smoothing algorithms.

The public :func:`smooth_path` API consumes and returns three-dimensional
points.  Method names are intentionally strict: configuration aliases belong
in migrations, not in the simulation core.

Shape and resolution are separate concerns:

* SHAPE is chosen by ``method`` and tuned by ``tension``, ``parameterization``,
  ``chaikin_iterations``, and the NURBS ``weights`` / ``anchors``.
* RESOLUTION is one scale-free knob, ``resolution``, the target spacing in
  metres of the returned polyline.  Every method samples its curve densely
  enough for that spacing and the result is then resampled by ARC LENGTH, so
  output spacing does not depend on how many waypoints the corridor happens to
  carry.  There is no absolute output-point count anywhere in this module.

``bspline`` and ``chaikin`` are APPROXIMATING methods: they pin the two
endpoints but pass beside interior waypoints (see
:func:`interior_waypoint_deviation`).  ``catmull_rom`` interpolates every
waypoint, and ``nurbs`` interpolates the ones marked as anchors.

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

# Methods whose curve does NOT pass through interior waypoints.
APPROXIMATING_METHODS = ("bspline", "chaikin")

# Catmull-Rom knot spacing.  ``centripetal`` (knot spacing = distance ** 0.5)
# is provably free of cusps and self-intersections on unevenly spaced
# waypoints (Yuksel, Schaefer & Keyser 2011), which is the normal case once a
# way has been auto-split.  ``uniform`` is the historical parameterization and
# is retained ONLY as a legacy pin for reproducing published results.
CANONICAL_PARAMETERIZATIONS = ("centripetal", "uniform")

# Target spacing in metres of the returned polyline.
DEFAULT_RESOLUTION = 10.0

# ``tension`` scales the Hermite tangents by ``1 - tension``.  HIGHER tension
# therefore means SHORTER tangents, a curve hugging the authored polyline, and
# HIGHER peak curvature -- the opposite of what the name suggests.  The default
# is the standard cusp-free Catmull-Rom setting.
DEFAULT_TENSION = 0.0

# Internal curve sampling is derived from ``resolution`` and the local segment
# length: dense enough that the final arc-length resample is accurate, floored
# so that a very short segment still gets a usable number of samples.
_INTERNAL_OVERSAMPLE = 4
_MIN_SAMPLES_PER_SEGMENT = 4

# Upper bound on the returned point count.  Reaching it means the requested
# ``resolution`` is finer than this corridor can afford; the spacing is
# coarsened and the corridor is NAMED in a warning -- never clamped silently.
MAX_OUTPUT_POINTS = 20000


def smooth_path(
    points: Iterable[Sequence[float]],
    *,
    method: str,
    resolution: float = DEFAULT_RESOLUTION,
    smooth_z: bool = False,
    chaikin_iterations: int = 2,
    tension: float = DEFAULT_TENSION,
    parameterization: str = "centripetal",
    clamp_smoothed_altitude: bool = True,
    weights: Sequence[float] | None = None,
    anchors: Sequence[bool] | None = None,
    start_tangent_reference: Sequence[float] | None = None,
    end_tangent_reference: Sequence[float] | None = None,
    legacy_samples_per_segment: int | None = None,
    label: str = "",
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
        resolution: Target spacing in metres of the returned polyline. The
            single resolution knob: internal sampling density is derived from
            it and the output is resampled by arc length to it.
        smooth_z: Smooth XYZ when true; otherwise preserve the source altitude
            profile by local arc-length sampling.
        chaikin_iterations: Number of Chaikin corner-cutting passes. This is a
            SHAPE parameter: it sets how much the corners are cut, not the
            output spacing.
        tension: Catmull-Rom tension, clamped to ``[0, 1]``. Tangents are
            scaled by ``1 - tension``, so HIGHER tension gives a tighter,
            higher-curvature turn that hugs the authored polyline.
        parameterization: Catmull-Rom knot spacing, one value from
            :data:`CANONICAL_PARAMETERIZATIONS`.
        clamp_smoothed_altitude: With ``smooth_z``, hold every output altitude
            inside the ``[min, max]`` band of the two authored waypoints that
            bracket it, so a smoothed climb cannot overshoot the authored
            vertical band.
        weights: Optional positive NURBS weights aligned with ``points``.
        anchors: Optional NURBS hard anchors aligned with ``points``.
        start_tangent_reference: Optional ``(x, y, z)`` point BEFORE the first
            waypoint, used as the leading Catmull-Rom control point.
        end_tangent_reference: Optional ``(x, y, z)`` point AFTER the last
            waypoint, used as the trailing Catmull-Rom control point.
        legacy_samples_per_segment: LEGACY PIN. Reproduces the removed
            absolute-count sampling model for ``catmull_rom``: this many
            uniform curve samples per authored segment, and no arc-length
            resampling. It exists solely to reproduce published results and
            must not be used by new scenarios.
        label: Corridor name used when a warning has to name the offender.

    Raises:
        ValueError: If the method, parameterization, or resolution is not
            valid, if the legacy pin is combined with a method it cannot
            reproduce, or if a point is not finite 3-D geometry.
    """

    if method not in CANONICAL_SMOOTHING_METHODS:
        expected = ", ".join(CANONICAL_SMOOTHING_METHODS)
        raise ValueError(
            f"Unsupported smoothing method {method!r}; expected one of: {expected}"
        )
    if parameterization not in CANONICAL_PARAMETERIZATIONS:
        expected = ", ".join(CANONICAL_PARAMETERIZATIONS)
        raise ValueError(
            f"Unsupported smoothing parameterization {parameterization!r}; "
            f"expected one of: {expected}"
        )
    resolution = float(resolution)
    if not math.isfinite(resolution) or resolution <= 0.0:
        raise ValueError(
            f"Smoothing resolution must be a positive distance in metres, got {resolution!r}"
        )
    legacy_samples = (
        None
        if legacy_samples_per_segment in (None, "")
        else max(2, int(legacy_samples_per_segment))
    )
    if legacy_samples is not None and method != "catmull_rom":
        raise ValueError(
            "legacy_samples_per_segment reproduces the removed catmull_rom "
            f"sampling model and cannot be applied to method {method!r}"
        )

    source, kept_indices, source_count = _coerce_and_clean_points(points)
    if len(source) < 3:
        return source

    working: list[Point]
    if smooth_z:
        working = list(source)
    else:
        working = [(point[0], point[1]) for point in source]

    effective_resolution = _effective_resolution(working, resolution, label)
    # Output indices the resample must reproduce exactly (NURBS hard anchors).
    pinned: Sequence[int] = ()

    if method == "catmull_rom":
        dimensions = len(working[0])
        result = _catmull_rom_path(
            working,
            resolution=effective_resolution,
            tension=min(1.0, max(0.0, float(tension))),
            parameterization=parameterization,
            before=_tangent_reference(start_tangent_reference, dimensions),
            after=_tangent_reference(end_tangent_reference, dimensions),
            legacy_samples_per_segment=legacy_samples,
        )
    elif method == "bspline":
        result = _bspline_path(working, resolution=effective_resolution)
    elif method == "nurbs":
        result, pinned = _anchored_nurbs_path(
            working,
            _aligned_values(weights, source_count, kept_indices, default=1.0),
            _aligned_values(anchors, source_count, kept_indices, default=False),
            resolution=effective_resolution,
        )
    else:
        # Chaikin's shape resolution is set by its iteration count, not by
        # ``resolution``, and its output can be coarser than the requested
        # spacing. Subdividing its chords adds sampling density without moving
        # the polyline at all, which the altitude pass below needs.
        result = _densify(
            _chaikin_path(working, iterations=max(1, int(chaikin_iterations))),
            effective_resolution / _INTERNAL_OVERSAMPLE,
        )

    # Altitude is resolved on the dense curve, BEFORE resampling, so the
    # spacing bound holds for the final 3-D geometry rather than for a
    # plan-view projection of it. Both steps preserve point order and count,
    # so the pinned indices stay valid.
    if smooth_z:
        smoothed = [
            (float(point[0]), float(point[1]), float(point[2]))
            for point in result
        ]
        if clamp_smoothed_altitude:
            smoothed = _clamp_altitude_to_authored_band(smoothed, source)
    else:
        smoothed = _restore_altitude_by_arclength(result, source)

    if legacy_samples is None:
        smoothed = [
            (float(point[0]), float(point[1]), float(point[2]))
            for point in _resample_by_arclength(
                smoothed, effective_resolution, pinned=pinned
            )
        ]

    return _force_3d_endpoints(smoothed, source)


def max_plan_curvature(points: Sequence[Sequence[float]]) -> float:
    """Return the largest plan-view curvature (1/m) along a polyline.

    Menger curvature of every consecutive triple. Plan view, because the
    quantity it is compared against -- the vehicle's maximum turn rate -- is a
    heading rate.
    """

    worst = 0.0
    for first, middle, last in zip(points, points[1:], points[2:]):
        a = math.hypot(middle[0] - first[0], middle[1] - first[1])
        b = math.hypot(last[0] - middle[0], last[1] - middle[1])
        c = math.hypot(last[0] - first[0], last[1] - first[1])
        if min(a, b, c) < 1e-6:
            continue
        cross = abs(
            (middle[0] - first[0]) * (last[1] - first[1])
            - (last[0] - first[0]) * (middle[1] - first[1])
        )
        worst = max(worst, 2.0 * cross / (a * b * c))
    return worst


def interior_waypoint_deviation(points: Sequence[Sequence[float]]) -> float:
    """Return how far an approximating curve leaves the authored waypoints.

    A uniform cubic B-spline sits at ``(P[i-1] + 4*P[i] + P[i+1]) / 6`` when the
    authored waypoints are used as control points, so it misses ``P[i]`` by
    ``|P[i-1] + P[i+1] - 2*P[i]| / 6``.  At a right-angle corner with equal legs
    of length ``L`` that is ``0.236 * L``.  Chaikin deviates by the same order.

    Measured in the plan view, because it is compared against the corridor's
    lateral ``geofencing_buffer``.  Endpoints are excluded: both approximating
    methods pin them.
    """

    worst = 0.0
    for first, middle, last in zip(points, points[1:], points[2:]):
        worst = max(
            worst,
            math.hypot(
                first[0] + last[0] - 2.0 * middle[0],
                first[1] + last[1] - 2.0 * middle[1],
            )
            / 6.0,
        )
    return worst


def _effective_resolution(
    points: Sequence[Point],
    resolution: float,
    label: str,
) -> float:
    """Coarsen ``resolution`` if it would blow past :data:`MAX_OUTPUT_POINTS`.

    The corridor is named in the warning; the request is never clamped
    silently.
    """

    total = _polyline_length(points)
    if total <= 0.0:
        return resolution
    projected = int(total / resolution) + 1
    if projected <= MAX_OUTPUT_POINTS:
        return resolution
    coarsened = total / float(MAX_OUTPUT_POINTS - 1)
    print(
        f"Warning: smoothing resolution {resolution:g} m on corridor "
        f"{label or '<unnamed>'} ({total:.0f} m) would produce {projected} "
        f"points, above the {MAX_OUTPUT_POINTS}-point ceiling; using "
        f"{coarsened:.3g} m spacing instead"
    )
    return coarsened


def _segment_samples(chord_length: float, resolution: float) -> int:
    """Internal curve samples for one segment, derived from ``resolution``.

    Oversampled relative to the target spacing so the arc-length resample that
    follows lands accurately, and floored so a short segment is still curved
    rather than chorded.
    """

    span = max(float(chord_length), 0.0)
    derived = int(math.ceil(span / resolution)) * _INTERNAL_OVERSAMPLE + 1
    return max(_MIN_SAMPLES_PER_SEGMENT, derived)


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
    resolution: float,
    tension: float,
    parameterization: str = "centripetal",
    before: Point | None = None,
    after: Point | None = None,
    legacy_samples_per_segment: int | None = None,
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
    smoothed: list[Point] = []

    for index in range(1, len(extended) - 2):
        p0, p1, p2, p3 = extended[index - 1 : index + 3]
        if parameterization == "uniform":
            m1, m2 = _uniform_hermite_tangents(p0, p1, p2, p3, tension)
        else:
            m1, m2 = _centripetal_hermite_tangents(p0, p1, p2, p3, tension)
        samples = (
            legacy_samples_per_segment
            if legacy_samples_per_segment is not None
            else _segment_samples(_distance(p1, p2), resolution)
        )
        for sample_index in range(samples):
            if index > 1 and sample_index == 0:
                continue
            t = sample_index / float(samples - 1)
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


def _uniform_hermite_tangents(
    p0: Point,
    p1: Point,
    p2: Point,
    p3: Point,
    tension: float,
) -> tuple[Point, Point]:
    """Historical cardinal-spline tangents: knot spacing ignores segment length."""

    tangent_scale = 0.5 * (1.0 - tension)
    return _scale(_sub(p2, p0), tangent_scale), _scale(_sub(p3, p1), tangent_scale)


def _centripetal_hermite_tangents(
    p0: Point,
    p1: Point,
    p2: Point,
    p3: Point,
    tension: float,
) -> tuple[Point, Point]:
    """Non-uniform Catmull-Rom tangents for centripetal knot spacing.

    Knot spacing is ``distance ** 0.5``; the Barry-Goldman tangent is then
    rescaled so the Hermite parameter still runs over ``[0, 1]`` on the middle
    segment.  With equal knot spacing this reduces exactly to ``(p2 - p0) / 2``,
    the uniform cardinal tangent.
    """

    d1 = max(math.sqrt(_distance(p1, p0)), 1e-9)
    d2 = max(math.sqrt(_distance(p2, p1)), 1e-9)
    d3 = max(math.sqrt(_distance(p3, p2)), 1e-9)
    scale = 1.0 - tension
    dimensions = range(len(p1))
    m1 = tuple(
        d2
        * (
            (p1[d] - p0[d]) / d1
            - (p2[d] - p0[d]) / (d1 + d2)
            + (p2[d] - p1[d]) / d2
        )
        * scale
        for d in dimensions
    )
    m2 = tuple(
        d2
        * (
            (p2[d] - p1[d]) / d2
            - (p3[d] - p1[d]) / (d2 + d3)
            + (p3[d] - p2[d]) / d3
        )
        * scale
        for d in dimensions
    )
    return m1, m2


def _bspline_path(waypoints: Sequence[Point], *, resolution: float) -> list[Point]:
    clean = _clean_points(waypoints, tolerance=0.1)
    if len(clean) < 3:
        return clean
    if len(clean) < 4:
        return _catmull_rom_path(clean, resolution=resolution, tension=0.5)

    dimension_count = len(clean[0])
    controls = [clean[0], clean[0], clean[0], *clean, clean[-1], clean[-1], clean[-1]]
    span_count = len(controls) - 3
    result: list[Point] = []

    for index in range(span_count):
        p0, p1, p2, p3 = controls[index : index + 4]
        # Sampling density comes from the local control leg, so the whole
        # corridor is traversed. There is deliberately no output-point budget
        # here: the historical absolute ``num_points`` cap abandoned the rest
        # of the corridor and left a straight-line shortcut to its end.
        samples = _segment_samples(_distance(p1, p2), resolution)
        for sample_index in range(samples):
            if index > 0 and sample_index == 0:
                continue
            t = sample_index / float(samples - 1)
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
    *,
    resolution: float,
) -> tuple[list[Point], list[int]]:
    """Return the NURBS polyline and the output indices of its hard anchors."""

    clean: list[Point] = []
    kept_indices: list[int] = []
    for index, point in enumerate(waypoints):
        if not clean or _distance(point, clean[-1]) > 0.1:
            clean.append(point)
            kept_indices.append(index)
    if len(clean) < 3:
        return clean, []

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
    result: list[Point] = []
    pinned: list[int] = []

    for span_index, (start, end) in enumerate(zip(split_indices, split_indices[1:])):
        segment = clean[start : end + 1]
        segment_weights = point_weights[start : end + 1]
        if len(segment) < 2:
            continue
        # Density from the span's own length, so every span is sampled at the
        # requested spacing instead of sharing one absolute point budget.
        samples = _segment_samples(lengths[span_index], resolution)
        curve = _nurbs_segment(segment, segment_weights, samples)
        if result and curve:
            # The span boundary IS a hard anchor. Record it so the arc-length
            # resample reproduces it verbatim instead of chording past it.
            pinned.append(len(result) - 1)
            curve = curve[1:]
        result.extend(curve)
    return _force_endpoints(result, clean), pinned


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


def _resample_by_arclength(
    points: Sequence[Point],
    resolution: float,
    *,
    pinned: Sequence[int] = (),
) -> list[Point]:
    """Re-space a polyline at (at most) ``resolution`` metres of ARC LENGTH.

    Parameter-uniform curve samples bunch up where the curve is slow, so a
    corridor's point spacing -- and therefore its measured length, its ETA, and
    the guidance lookahead resolution -- varies along the corridor. Resampling
    by arc length removes that bias and makes ``resolution`` mean what it says.

    ``pinned`` indices survive verbatim: the polyline is resampled piecewise
    between them.  NURBS hard anchors use this, since an anchor that a chord
    merely passes near is not anchored at all.
    """

    if len(points) < 2:
        return [tuple(point) for point in points]
    last = len(points) - 1
    breaks = sorted(
        {0, last, *(int(index) for index in pinned if 0 < int(index) < last)}
    )
    if len(breaks) > 2:
        result: list[Point] = []
        for start, end in zip(breaks, breaks[1:]):
            piece = _resample_span(points[start : end + 1], resolution)
            result.extend(piece if not result else piece[1:])
        return result
    return _resample_span(points, resolution)


def _densify(points: Sequence[Point], spacing: float) -> list[Point]:
    """Subdivide every chord to at most ``spacing``, keeping every vertex.

    Purely a sampling change: the polyline is identical, so a corner-cutting
    method's shape is untouched.
    """

    if len(points) < 2 or spacing <= 0.0:
        return [tuple(point) for point in points]
    result: list[Point] = [tuple(points[0])]
    for start, end in zip(points, points[1:]):
        steps = max(1, int(math.ceil(_distance(start, end) / spacing)))
        for step in range(1, steps + 1):
            ratio = step / float(steps)
            result.append(
                tuple(
                    start[dimension]
                    + (end[dimension] - start[dimension]) * ratio
                    for dimension in range(len(start))
                )
            )
    return result


def _resample_span(points: Sequence[Point], resolution: float) -> list[Point]:
    if len(points) < 2:
        return [tuple(point) for point in points]
    cumulative = _cumulative_lengths(points)
    total = cumulative[-1]
    if total <= 1e-9:
        return [tuple(points[0]), tuple(points[-1])]
    steps = max(1, int(math.ceil(total / resolution)))
    result: list[Point] = [tuple(points[0])]
    for index in range(1, steps):
        result.append(
            _interpolate_point(points, cumulative, total * index / float(steps))
        )
    result.append(tuple(points[-1]))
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
    result: list[Point3D] = []

    for point, target in zip(
        smoothed_xy, _source_targets(smoothed_xy, source_total)
    ):
        source_point = _interpolate_point(source, source_lengths, target)
        result.append((float(point[0]), float(point[1]), float(source_point[2])))
    return result


def _clamp_altitude_to_authored_band(
    smoothed: Sequence[Point3D],
    source: Sequence[Point3D],
) -> list[Point3D]:
    """Hold smoothed altitude inside the authored vertical band.

    A level-climb-level profile run through the same Hermite basis as the plan
    view overshoots at the top of the climb and undershoots at the bottom, i.e.
    leaves the corridor's authored floor/ceiling. Each output point is held
    inside the ``[min, max]`` altitude of the two authored waypoints that
    bracket it by arc length, which removes the overshoot without flattening
    the profile in between.
    """

    if not smoothed:
        return list(source)
    source_lengths = _cumulative_lengths(source)
    source_total = source_lengths[-1]
    result: list[Point3D] = []

    for point, target in zip(smoothed, _source_targets(smoothed, source_total)):
        segment = _bracketing_segment(source_lengths, target)
        low = min(source[segment][2], source[segment + 1][2])
        high = max(source[segment][2], source[segment + 1][2])
        result.append(
            (
                float(point[0]),
                float(point[1]),
                min(high, max(low, float(point[2]))),
            )
        )
    return result


def _source_targets(points: Sequence[Point], source_total: float) -> list[float]:
    """Map each smoothed point onto a source arc-length position."""

    lengths = _cumulative_lengths(points)
    total = lengths[-1]
    denominator = max(len(points) - 1, 1)
    if total > 1e-12:
        return [length / total * source_total for length in lengths]
    return [index / float(denominator) * source_total for index in range(len(points))]


def _bracketing_segment(cumulative: Sequence[float], target: float) -> int:
    segment = max(0, bisect.bisect_right(cumulative, target) - 1)
    return min(segment, len(cumulative) - 2)


def _interpolate_point(
    points: Sequence[Point],
    cumulative: Sequence[float],
    target: float,
) -> Point:
    if target <= 0.0:
        return points[0]
    if target >= cumulative[-1]:
        return points[-1]
    segment = _bracketing_segment(cumulative, target)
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


def _polyline_length(points: Sequence[Point]) -> float:
    return sum(_distance(start, end) for start, end in zip(points, points[1:]))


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


__all__ = [
    "APPROXIMATING_METHODS",
    "CANONICAL_PARAMETERIZATIONS",
    "CANONICAL_SMOOTHING_METHODS",
    "DEFAULT_RESOLUTION",
    "DEFAULT_TENSION",
    "MAX_OUTPUT_POINTS",
    "Point3D",
    "interior_waypoint_deviation",
    "max_plan_curvature",
    "smooth_path",
]
