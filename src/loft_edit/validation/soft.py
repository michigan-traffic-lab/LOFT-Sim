"""Soft diagnostics (LOFT-V-S*): plausibility judgements, never rejections.

Capacity-derived checks run on a fixed per-way_type headway ASSUMPTION and
label every number they produce as such. Geometry is measured in the
simulator's own projected frame and, when the scenario smooths, on the
smoothed polyline the simulator will fly.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

from loft_edit.contract import (
    parse_measurement_m,
    projection_from_osm_root,
    simulator_curvature_speed_cap_mps,
    simulator_plan_curvature,
    vehicle_max_turn_rate_deg,
)
from loft_edit.geometry import smoothing_geometry_by_way as _smoothing_geometry_by_way
from loft_edit.osm import is_corridor_way, resolve_way_type, tags_of
from loft_edit.validation.tag_level import (
    _assumed_min_headway,
    _load_thresholds,
    _message,
    _public_identity_maps,
    _public_identity_value,
    _range_contains,
    _split_csv,
    _to_float,
)


def _node_xyz_index(root: ET.Element) -> dict[str, tuple[float, float, float]]:
    """Every node in the SIMULATOR's frame: projected x, y and authored z.

    The projection is the simulator's own (``loft.core.projection``), imported
    through loft_edit.contract. This function used to carry a private flat-earth
    projection anchored on ``<bounds>``; the simulator anchors on the node
    extent and takes its reference latitude from there, which is a different
    metres-per-degree-longitude -- 4.1e-6 relative on the case-study network.
    Every distance here is a difference, so the ORIGIN never mattered, but the
    SCALE does, and LOFT-V-S08 now reports a number that has to equal one the
    simulator computes. Two frames cannot produce one number.

    ``z`` is the node's authored ``altitude``, 0.0 when it is absent or does
    not parse. This module validates broken networks for a living, so an
    unreadable altitude is a finding elsewhere (LOFT-V-H32), never a crash
    here.
    """
    projection = projection_from_osm_root(root)
    xyz: dict[str, tuple[float, float, float]] = {}
    for node in root.findall("node"):
        node_id = node.get("id", "")
        if not node_id:
            continue
        try:
            lat = float(node.get("lat", "0.0"))
            lon = float(node.get("lon", "0.0"))
        except ValueError:
            continue
        x, y = projection.to_xy(lat, lon)
        altitude = parse_measurement_m(tags_of(node).get("altitude"))
        xyz[node_id] = (x, y, float(altitude) if altitude is not None else 0.0)
    return xyz


def _node_xy_index(root: ET.Element) -> dict[str, tuple[float, float]]:
    return {ref: (point[0], point[1]) for ref, point in _node_xyz_index(root).items()}


def _polyline_length(refs: list[str], xy: dict[str, tuple[float, float]]) -> float | None:
    points = [xy[ref] for ref in refs if ref in xy]
    if len(points) < 2:
        return None
    length = 0.0
    for p0, p1 in zip(points, points[1:]):
        length += math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    return length


def _point_segment_distance(
    p: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
) -> float:
    vx = b[0] - a[0]
    vy = b[1] - a[1]
    denom = vx * vx + vy * vy
    if denom <= 1e-12:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / denom))
    q = (a[0] + t * vx, a[1] + t * vy)
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _orientation(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_intersect(
    a0: tuple[float, float],
    a1: tuple[float, float],
    b0: tuple[float, float],
    b1: tuple[float, float],
) -> bool:
    def within(p: tuple[float, float], q0: tuple[float, float], q1: tuple[float, float]) -> bool:
        return (
            min(q0[0], q1[0]) - 1e-9 <= p[0] <= max(q0[0], q1[0]) + 1e-9
            and min(q0[1], q1[1]) - 1e-9 <= p[1] <= max(q0[1], q1[1]) + 1e-9
        )

    o1 = _orientation(a0, a1, b0)
    o2 = _orientation(a0, a1, b1)
    o3 = _orientation(b0, b1, a0)
    o4 = _orientation(b0, b1, a1)
    if o1 * o2 < 0.0 and o3 * o4 < 0.0:
        return True
    return (
        abs(o1) <= 1e-9 and within(b0, a0, a1)
        or abs(o2) <= 1e-9 and within(b1, a0, a1)
        or abs(o3) <= 1e-9 and within(a0, b0, b1)
        or abs(o4) <= 1e-9 and within(a1, b0, b1)
    )


def _segment_distance(
    a0: tuple[float, float],
    a1: tuple[float, float],
    b0: tuple[float, float],
    b1: tuple[float, float],
) -> float:
    if _segments_intersect(a0, a1, b0, b1):
        return 0.0
    return min(
        _point_segment_distance(a0, b0, b1),
        _point_segment_distance(a1, b0, b1),
        _point_segment_distance(b0, a0, a1),
        _point_segment_distance(b1, a0, a1),
    )


def _polyline_distance(point_sets_a: list[list[tuple[float, float]]], point_sets_b: list[list[tuple[float, float]]]) -> float | None:
    best = math.inf
    for points_a in point_sets_a:
        if len(points_a) < 2:
            continue
        for points_b in point_sets_b:
            if len(points_b) < 2:
                continue
            for a0, a1 in zip(points_a, points_a[1:]):
                for b0, b1 in zip(points_b, points_b[1:]):
                    best = min(best, _segment_distance(a0, a1, b0, b1))
                    if best <= 1e-9:
                        return 0.0
    return best if math.isfinite(best) else None


def _corridor_proximity_messages(
    path: Path,
    thresholds: dict,
    additional_file: Path | None,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    tree = ET.parse(path)
    root = tree.getroot()
    identity_maps = _public_identity_maps(root)
    xy = _node_xy_index(root)
    geometry_by_way = _smoothing_geometry_by_way(path, additional_file).by_way
    vertical_threshold = float(thresholds.get("corridor_vertical_separation", 30.0))
    margin = float(thresholds.get("corridor_proximity_margin", 10.0))
    records: list[dict[str, object]] = []

    for way in root.findall("way"):
        tags = tags_of(way)
        if not is_corridor_way(way):
            continue
        way_id = way.get("id", "")
        refs = [nd.get("ref") for nd in way.findall("nd") if nd.get("ref")]
        geofence = _to_float(tags.get("geofencing_buffer"))
        altitude = _to_float(tags.get("altitude"))
        if not way_id or geofence is None or geofence <= 0.0 or altitude is None:
            continue
        raw_points = [xy[ref] for ref in refs if ref in xy]
        geometry = geometry_by_way.get(way_id, {})
        point_sets = geometry.get("point_sets") if geometry else [raw_points]
        point_sets = [points for points in point_sets if len(points) >= 2]
        if not point_sets:
            continue
        label = str(
            tags.get("corridor_id")
            or _public_identity_value(identity_maps, "way", way_id)
        )
        records.append({
            "way_id": way_id,
            "label": label,
            "refs": set(refs),
            "geofence": geofence,
            "altitude": altitude,
            "point_sets": point_sets,
        })

    hard: list[dict[str, str]] = []
    soft: list[dict[str, str]] = []
    for i, a in enumerate(records):
        for b in records[i + 1:]:
            if a["refs"] & b["refs"]:
                continue
            vertical_gap = abs(float(a["altitude"]) - float(b["altitude"]))
            if vertical_gap >= vertical_threshold:
                continue
            distance = _polyline_distance(a["point_sets"], b["point_sets"])
            if distance is None:
                continue
            buffer_sum = float(a["geofence"]) + float(b["geofence"])
            pair_label = f"{a['label']} vs {b['label']}"
            detail = (
                f"{pair_label}: horizontal distance {distance:.1f} m, "
                f"buffer sum {buffer_sum:.1f} m, altitude gap {vertical_gap:.1f} m"
            )
            if distance < buffer_sum:
                # WARNING, not error: the loader has no opinion on corridor
                # clearance and loads this network happily. It is a design
                # judgement, and CHECK_SEVERITY says so.
                hard.append(_message(
                    "warning",
                    f"way:{a['way_id']},way:{b['way_id']}",
                    "corridor geofencing buffers overlap at insufficient vertical separation; " + detail,
                    check_id="LOFT-V-H34",
                ))
            elif distance < buffer_sum + margin:
                soft.append(_message(
                    "warning",
                    f"way:{a['way_id']},way:{b['way_id']}",
                    "corridors are closer than buffer sum plus safety margin; " + detail,
                    check_id="LOFT-V-S19",
                    category="soft",
                ))
    return hard, soft


def soft_check_report(
    path: Path,
    thresholds: dict | None = None,
    additional_file: Path | None = None,
) -> dict:
    thresholds = thresholds or _load_thresholds()
    tree = ET.parse(path)
    root = tree.getroot()
    identity_maps = _public_identity_maps(root)
    xyz = _node_xyz_index(root)
    xy = {ref: (point[0], point[1]) for ref, point in xyz.items()}
    node_tags = {node.get("id", ""): tags_of(node) for node in root.findall("node") if node.get("id")}
    messages: list[dict[str, str]] = []
    corridor_metrics: list[dict[str, object]] = []
    incident: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    speed_by_type: dict[str, list[float]] = defaultdict(list)
    vehicle_max_speed = thresholds.get("vehicle_profile_max_speeds", {})
    # The simulator's own max_turn_rate per vehicle type. This used to be
    # thresholds["vehicle_profile_max_turn_rate"], a hand-copied table in
    # resources/schema/validation_thresholds.json; the values agreed, which is how such a
    # copy survives long enough to go stale. LOFT-V-S08 is measured against what
    # RouteSpeedProfilePlanner actually caps the planned speed by, so it reads
    # the same registry the planner does.
    vehicle_turn_rates = vehicle_max_turn_rate_deg()
    speed_limits = thresholds.get("speed_limit_by_way_type", {})
    # WHICH GEOMETRY THESE CHECKS RAN ON, always stated.
    #
    # The simulator smooths only when the scenario's simulation_config.xml
    # declares a non-empty input/additional_file AND that file enables
    # network_smoothing; example/scenarios/case_study declares it empty on
    # purpose and flies the authored polyline. Both answers are normal, so the
    # report says which one it got AND what it read to get there: a finding that
    # did not fire because the corridor was evaluated straight is otherwise
    # indistinguishable from a corridor that passed.
    geometry = _smoothing_geometry_by_way(path, additional_file)
    geometry_by_way = geometry.by_way
    # "raw" is the export/overlay vocabulary; the reports say "authored".
    geometry_mode = "smoothed" if geometry.mode == "smoothed" else "authored"
    geometry_reason = geometry.reason
    geometry_warning = geometry.warning
    if geometry_warning:
        geometry_mode = "authored"
        geometry_reason = (
            "the scenario's smoothed geometry could not be loaded, so the "
            f"authored polyline was checked instead ({geometry_warning}). The "
            "simulator would not load this scenario either"
        )
    messages.append(_message(
        "info",
        "network",
        f"soft geometry checks ran on {geometry_mode} corridor geometry: "
        f"{geometry_reason}",
        check_id="LOFT-V-S16",
        category="soft",
    ))

    for node_id, tags in sorted(node_tags.items()):
        if tags.get("airspace") != "yes" and "node_type" not in tags:
            continue
        if tags.get("node_type") == "vertiport":
            continue

    for way in root.findall("way"):
        way_id = way.get("id", "")
        tags = tags_of(way)
        if not is_corridor_way(way):
            continue
        # The canonical STRUCTURAL class drives every check here.
        way_type = resolve_way_type(tags)
        refs = [nd.get("ref") for nd in way.findall("nd") if nd.get("ref")]
        speed = _to_float(tags.get("nominal_speed"))
        headway = _assumed_min_headway(tags)
        geofence = _to_float(tags.get("geofencing_buffer"))
        geometry = geometry_by_way.get(str(way_id), {})
        length = geometry.get("length") if geometry else _polyline_length(refs, xy)
        object_token = f"way:{way_id}"
        display_id = tags.get("corridor_id") or object_token

        if speed is not None:
            speed_by_type[way_type].append(speed)
            limit = _to_float(speed_limits.get(way_type))
            if limit is not None and speed > limit:
                messages.append(_message(
                    "warning",
                    object_token,
                    f"nominal_speed {speed:g} m/s exceeds {way_type} soft limit {limit:g} m/s",
                    check_id="LOFT-V-S01",
                    category="soft",
                ))
            tokens = _split_csv(tags.get("vehicle_access", "all"))
            if not tokens or "all" in tokens:
                tokens = list(vehicle_max_speed.keys())
            too_fast_for = [
                token for token in tokens
                if token in vehicle_max_speed and speed > float(vehicle_max_speed[token])
            ]
            if too_fast_for:
                messages.append(_message(
                    "warning",
                    object_token,
                    f"nominal_speed {speed:g} m/s exceeds configured max speed for {', '.join(sorted(too_fast_for))}",
                    check_id="LOFT-V-S02",
                    category="soft",
                ))

        if speed is not None and headway is not None and headway > 0.0:
            spacing_time = headway / max(speed, 1e-6)
            capacity = 3600.0 / max(spacing_time, 1e-6)
            capacity_range = thresholds.get("capacity_per_hour_range", [50.0, 500.0])
            spacing_range = thresholds.get("spacing_time_range", [2.0, 120.0])
            headway_note = f" (assumed min_headway {headway:g} m for {way_type})"
            if not _range_contains(capacity, capacity_range):
                messages.append(_message(
                    "warning",
                    object_token,
                    f"implied corridor capacity {capacity:.1f} flights/h is outside [{capacity_range[0]:g}, {capacity_range[1]:g}]{headway_note}",
                    check_id="LOFT-V-S03",
                    category="soft",
                ))
            if not _range_contains(spacing_time, spacing_range):
                messages.append(_message(
                    "warning",
                    object_token,
                    f"headway time {spacing_time:.1f} s is outside [{spacing_range[0]:g}, {spacing_range[1]:g}]{headway_note}",
                    check_id="LOFT-V-S04",
                    category="soft",
                ))
            corridor_metrics.append({
                "object": object_token,
                "corridor_id": display_id,
                "nominal_speed": speed,
                "min_headway": headway,
                "capacity_per_hour": capacity,
                "spacing_time": spacing_time,
                "length": length,
            })

        if geofence is not None:
            geofence_range = thresholds.get("geofencing_buffer_range", [10.0, 200.0])
            if not _range_contains(geofence, geofence_range):
                messages.append(_message(
                    "warning",
                    object_token,
                    f"geofencing_buffer {geofence:g} m is outside [{geofence_range[0]:g}, {geofence_range[1]:g}]",
                    check_id="LOFT-V-S06",
                    category="soft",
                ))

        if length is not None:
            length_range = thresholds.get("corridor_length_range", [5.0, 50000.0])
            if not _range_contains(length, length_range):
                messages.append(_message(
                    "warning",
                    object_token,
                    f"corridor length {length:.1f} m is outside [{length_range[0]:g}, {length_range[1]:g}]",
                    check_id="LOFT-V-S07",
                    category="soft",
                ))

        raw_points = [xyz[ref] for ref in refs if ref in xyz]
        # The corridor as the simulator's speed planner will see it: 3-D points
        # in the simulator's frame, smoothed when the scenario smooths.
        point_sets = geometry.get("point_sets_3d") if geometry else [raw_points]
        if speed is not None and any(len(points) >= 3 for points in point_sets):
            tokens = _split_csv(tags.get("vehicle_access", "all"))
            if not tokens or "all" in tokens:
                tokens = list(vehicle_turn_rates.keys())
            # ONE estimator, and it is the simulator's own.
            #
            # This used to be two, neither of which was the planner's. On
            # smoothed geometry it was loft.core.smoothing.max_plan_curvature
            # (exact Menger curvature over consecutive triples); on authored
            # geometry it was a fillet radius fitted to each corner,
            # 0.5 * min(leg) / tan(theta / 2). Both were then fed to the
            # planner's RELATION, v = omega / kappa, which made the advice look
            # derived from the simulator while the curvature came from here.
            #
            # It was wrong in both directions. On
            # example/scenarios/case_study .../airspace_network_enriched.osm
            # with the hybrid profile (14 deg/s), the fillet radius passed
            # arterial_corridor_001/002 and corridor_001/002 as "ok" while the
            # simulator flies them at 24.9 / 27.7 / 21.2 / 26.4 m/s against an
            # authored 30, and it told the author priority_corridor_001 would
            # cap "near 30.9 m/s" where the planner caps at 11.1 -- 2.8x
            # optimistic, on the one number in the message whose whole job is
            # to say what to lower nominal_speed TO. Menger, on the smoothed
            # geometry of the same network, lands between 0.66x and 1.02x of
            # the planner's answer: closer, still not it.
            #
            # Which curvature is the physically better one is the simulator's
            # question to settle (its window is a fixed 25 m, tied to no
            # vehicle's turn dynamics). The editor's question is narrower and
            # has one right answer: what will the simulator DO. So it asks.
            worst_curvature = max(
                (simulator_plan_curvature(points) for points in point_sets),
                default=0.0,
            )
            tightest = 1.0 / worst_curvature if worst_curvature > 0.0 else None
            min_required_radius = thresholds.get("turn_radius_min", 20.0)
            for token in tokens:
                turn_rate = _to_float(vehicle_turn_rates.get(token))
                if turn_rate and turn_rate > 0.0:
                    min_required_radius = max(min_required_radius, speed / math.radians(turn_rate))
            min_required_radius *= float(thresholds.get("turn_radius_margin", 1.0))
            if tightest is not None and tightest < min_required_radius:
                # The speed the simulator will cap this corridor to, for the
                # accessible vehicle type that fares WORST - the binding one,
                # and the one the author has to author for. It is named,
                # because on a corridor open to all three types the number
                # belongs to whichever has the lowest max_turn_rate and an
                # unattributed figure sends the reader to the wrong profile.
                capped = {
                    token: min(
                        (
                            simulator_curvature_speed_cap_mps(points, rate)
                            for points in point_sets
                        ),
                        default=float("inf"),
                    )
                    for token, rate in (
                        (name, _to_float(vehicle_turn_rates.get(name)) or 0.0)
                        for name in tokens
                    )
                    if rate > 0.0
                }
                worst_token = min(capped, key=lambda token: capped[token], default=None)
                detail = (
                    f"estimated turn radius {tightest:.1f} m on {geometry_mode} geometry "
                    f"is below required {min_required_radius:.1f} m at {speed:g} m/s"
                )
                if worst_token is not None and math.isfinite(capped[worst_token]):
                    detail += (
                        f"; the simulator will cap the planned speed at "
                        f"{capped[worst_token]:.1f} m/s here for {worst_token}"
                    )
                messages.append(_message(
                    "warning",
                    object_token,
                    detail,
                    check_id="LOFT-V-S08",
                    category="soft",
                ))

        # The retired comm_level / nav_level / surv_level tags are gone: the
        # simulator never read them, and CNS support is derived from the
        # infrastructure layer at run time.

        if refs:
            incident[refs[0]].append(("out", way_id, way_type))
            incident[refs[-1]].append(("in", way_id, way_type))

    # Structural-class speed sanity: a terminal way should not be faster than
    # the en-route corridors it feeds.
    medians = {
        label: sorted(values)[len(values) // 2]
        for label, values in speed_by_type.items()
        if values
    }
    for faster, slower in (("corridor", "vertiport_terminal"),):
        if faster in medians and slower in medians and medians[faster] < medians[slower]:
            messages.append(_message(
                "info",
                "network",
                f"median {faster} speed ({medians[faster]:g} m/s) is below {slower} ({medians[slower]:g} m/s)",
                check_id="LOFT-V-S12",
                category="soft",
            ))

    ratio_threshold = float(thresholds.get("speed_ratio_warning_threshold", 2.0))
    for node_id, items in incident.items():
        speeds = []
        for _, way_id, _ in items:
            way = root.find(f"way[@id='{way_id}']")
            if way is not None:
                speed = _to_float(tags_of(way).get("nominal_speed"))
                if speed:
                    speeds.append((way_id, speed))
        for idx, (way_a, speed_a) in enumerate(speeds):
            for way_b, speed_b in speeds[idx + 1:]:
                ratio = max(speed_a, speed_b) / max(min(speed_a, speed_b), 1e-6)
                if ratio > ratio_threshold:
                    messages.append(_message(
                        "info",
                        f"node:{node_id}",
                        "adjacent corridors "
                        f"{_public_identity_value(identity_maps, 'way', way_a)} and "
                        f"{_public_identity_value(identity_maps, 'way', way_b)} "
                        f"have speed ratio {ratio:.1f}",
                        check_id="LOFT-V-S13",
                        category="soft",
                    ))

    for node_id, tags in node_tags.items():
        if tags.get("node_type") == "vertiport":
            if str(tags.get("emergency_landing", "")).strip().lower() in {"yes", "true", "1"}:
                priority_incident = [item for item in incident.get(node_id, []) if item[2] == "priority"]
                if not priority_incident:
                    messages.append(_message(
                        "warning",
                        f"node:{node_id}",
                        "emergency_landing vertiport is not directly connected to a priority corridor",
                        check_id="LOFT-V-S15",
                        category="soft",
                    ))

    by_check = Counter(msg.get("check_id", "LOFT-V-S00") for msg in messages)
    return {
        "messages": messages,
        "warnings": sum(1 for msg in messages if msg["level"] == "warning"),
        "info": sum(1 for msg in messages if msg["level"] == "info"),
        "by_check": dict(sorted(by_check.items())),
        "corridor_metrics": corridor_metrics,
        "thresholds": thresholds,
        "geometry_mode": geometry_mode,
        "geometry_mode_reason": geometry_reason,
        "additional_file": str(additional_file) if additional_file else "",
    }
