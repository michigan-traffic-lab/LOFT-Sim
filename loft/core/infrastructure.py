import math
from bisect import bisect_left
from dataclasses import dataclass

from loft.models import normalize_vehicle_type, parse_vehicle_access
import numpy as np
from enum import IntEnum
from collections import deque
from loft.config import settings
from loft.core.smoothing import DEFAULT_RESOLUTION, DEFAULT_TENSION, smooth_path

try:
    from shapely.geometry import Polygon
except ImportError:  # pragma: no cover - optional dependency for headless/debug runs
    Polygon = None


class _SimpleCentroid:
    def __init__(self, x, y):
        self.x = x
        self.y = y


class _SimpleExterior:
    def __init__(self, coords):
        self.coords = coords


class _SimplePolygon:
    def __init__(self, coords):
        self._coords = list(coords)
        if self._coords and self._coords[0] != self._coords[-1]:
            self._coords.append(self._coords[0])

        if self._coords:
            xs = [p[0] for p in self._coords[:-1]]
            ys = [p[1] for p in self._coords[:-1]]
            cx = sum(xs) / max(len(xs), 1)
            cy = sum(ys) / max(len(ys), 1)
        else:
            cx = 0.0
            cy = 0.0

        self.centroid = _SimpleCentroid(cx, cy)
        self.exterior = _SimpleExterior(self._coords)
        if self._coords:
            xs = [p[0] for p in self._coords]
            ys = [p[1] for p in self._coords]
            self.bounds = (min(xs), min(ys), max(xs), max(ys))
        else:
            self.bounds = (0.0, 0.0, 0.0, 0.0)
        self.geom_type = "Polygon"

    def buffer(self, _distance):
        return self


class AirspaceUnit:
    """String constants identifying airspace unit types.

    Each network component (corridor segment, node neighbourhood) belongs to
    exactly one airspace unit.  The unit determines which local tactical rule
    governs drone behaviour in that region.  Future unit types (e.g. corridor
    class A/B, priority lanes) are added here as new constants.

    Priority (highest first): INTERSECTION > VERTIPORT_TERMINAL > CORRIDOR.
    """
    CORRIDOR = "corridor"
    INTERSECTION = "intersection"
    VERTIPORT_TERMINAL = "vertiport_terminal"


class NodeType(IntEnum):
    VERTIPORT = 1
    INTERSECTION = 2
    WAYPOINT = 3
    DIVERGING_POINT = 4


@dataclass(frozen=True, slots=True)
class TerminalZone:
    """A route-local interval linked to a vertiport node resource.

    Terminal zones are derived from 3-D geometry and endpoint topology after
    the network is loaded.  They are not corridor classes and do not require
    an OSM ``corridor_type`` tag.
    """

    role: str
    node: "Node"
    start_dist: float
    end_dist: float
    clearance_altitude_m: float = 0.0
    source: str = "derived"

    @property
    def length(self) -> float:
        return max(0.0, float(self.end_dist) - float(self.start_dist))

    def contains(self, dist_m: float, *, include_end: bool = False) -> bool:
        dist = float(dist_m)
        if include_end:
            return self.start_dist <= dist <= self.end_dist
        return self.start_dist <= dist < self.end_dist


class Node:
    def __init__(
        self,
        node_id,
        x,
        y,
        node_type,
        z=0.0,
        access_controlled=False,
        access_control_exempt=False,
        priority_rule=None,
        control_radius_m=None,
        queue_capture_distance=None,
        protected_exit_distance=None,
        protected_zone_timeout=None,
        node_occupancy_time=None,
        node_window=None,
        pad_count=None,
        smoothing_weight=1.0,
        smoothing_anchor=False,
    ):
        # The semantic node id is the ONLY public identity of a node. Raw OSM
        # element ids are XML plumbing resolved away by the network loader.
        self.node_id = str(node_id)
        self.x = x
        self.y = y
        self.z = z
        self.node_type = node_type
        self.access_controlled = access_controlled
        self.access_control_exempt = access_control_exempt
        # Keep the authored/local sequencing rule separate from the effective
        # tactical model.  A missing rule must remain empty so the operation
        # strategy's module default (for example ``uncontrolled``) can reach
        # the execution layer.  The effective built-in fallback is resolved
        # by ``IntersectionTactic`` and the public snapshots.
        self.priority_rule = (
            None if priority_rule is None or priority_rule == "" else priority_rule
        )
        # Vertiport terminal-zone control is bound by Operation Strategy (or
        # temporarily overlaid by ACI).  It deliberately is not inferred from
        # a neighbouring corridor's rule.
        self.terminal_control_rule = None
        self.control_radius_m = control_radius_m
        self.queue_capture_distance = queue_capture_distance
        self.protected_exit_distance = protected_exit_distance
        self.protected_zone_timeout = protected_zone_timeout
        self.node_occupancy_time = node_occupancy_time
        self.node_window = node_window
        self.pad_count = self._normalize_pad_counts(pad_count)
        self.smoothing_weight = max(1e-6, float(smoothing_weight or 1.0))
        self.smoothing_anchor = bool(smoothing_anchor)

        self.queue = deque()
        self.occupier = None
        self.vertiport_queue = deque()
        self.vertiport_slots = set()

        # reservation / occupancy timing
        self.reserved_by = None
        self.occupancy_start = 0.0
        self.occupancy_until = 0.0

        self.closed_until_s = 0.0
        self.closure_reason = ""

    def _normalize_pad_counts(self, pad_count):
        if self.node_type != NodeType.VERTIPORT:
            return 0
        if pad_count in {None, ""}:
            return 1
        try:
            return max(1, int(float(pad_count)))
        except (TypeError, ValueError):
            return 1

    def requires_access_control(self):
        if self.access_control_exempt:
            return False
        return self.access_controlled or self.node_type == NodeType.INTERSECTION

    def is_temporarily_closed(self, current_time: float | None = None) -> bool:
        if current_time is not None and current_time >= self.closed_until_s:
            self.closed_until_s = 0.0
            self.closure_reason = ""
            return False
        return self.closed_until_s > 0.0

    def close_temporarily(self, current_time: float, duration_s: float, reason: str) -> None:
        self.closed_until_s = max(self.closed_until_s, float(current_time) + max(0.0, float(duration_s)))
        self.closure_reason = reason

    def _refresh_state(self, current_time):
        if self.occupier is not None and current_time >= self.occupancy_until:
            occupier_state = getattr(self.occupier, "state", None)
            if occupier_state == "COMPLETED":
                self.occupier = None
                self.reserved_by = None
                self.occupancy_start = 0.0
                self.occupancy_until = 0.0

    def request_access(self, drone, current_time, eta_to_node=0.0):
        """Request stop-line FCFS access at an explicit simulation time."""
        self._refresh_state(current_time)

        # A closure prevents new admission, but never revokes a grant from a
        # vehicle that is already occupying/protected by this node.  This lets
        # traffic already inside clear the resource instead of being frozen in
        # place when a contingency starts.
        if self.occupier == drone or self.reserved_by == drone:
            return True

        if self.is_temporarily_closed(current_time):
            if drone not in self.queue:
                self.queue.append(drone)
            return False

        if self.occupier is None and self.reserved_by is None:
            if not self.queue or self.queue[0] == drone:
                if self.queue and self.queue[0] == drone:
                    self.queue.popleft()

                self.occupier = drone
                self.reserved_by = drone
                self.occupancy_start = current_time
                node_occupancy_time = (
                    self.node_occupancy_time
                    or settings.active.separation.node_occupancy_time
                )
                protected_timeout = (
                    self.protected_zone_timeout
                    or settings.active.separation.protected_zone_timeout
                )
                self.occupancy_until = current_time + max(node_occupancy_time, protected_timeout)
                return True

        if drone not in self.queue:
            self.queue.append(drone)
        return False

    def release_access(self, drone, current_time, force=False):
        if self.occupier == drone:
            if force or current_time >= self.occupancy_until:
                self.occupier = None
                self.reserved_by = None
                self.occupancy_start = 0.0
                self.occupancy_until = 0.0

    def has_vertiport_slot(self, drone) -> bool:
        return drone in self.vertiport_slots

    def _vertiport_queue_rank(self, drone):
        """Spatial priority for slot grants.

        The request window opens at ``braking_distance + queue_gap`` from the
        entry, which depends on speed, so pure request-order FCFS can grant a
        slot to a fast drone BEHIND a slower one already holding at the entry.
        The rear drone then owns a slot it can never use (the queue barrier
        pins it behind the slot-less leader) and the queue deadlocks.

        Rank instead: departures first (they already occupy a pad physically;
        releasing them frees capacity), then arrivals by remaining approach
        distance. Request order only breaks ties.
        """
        # Departure: not yet inside its route (pre-takeoff hold on a pad).
        if int(getattr(drone, "current_corridor_idx", 0)) < 0:
            return (0, -1.0)
        # Arrival: rank by distance to the automatically derived terminal-zone
        # boundary associated with this vertiport resource.
        remaining = (
            drone._distance_to_terminal_resource(self)
            if hasattr(drone, "_distance_to_terminal_resource")
            else None
        )
        if remaining is not None:
            return (0, max(0.0, float(remaining)))
        return (1, float("inf"))

    def _slot_reclaimable_holder(self, my_remaining: float):
        """A slot holder stuck BEHIND an approach at ``my_remaining``, or None.

        Slot grants are greedy on the spatial snapshot at request time, but
        the approach order keeps changing afterwards: a later arrival can end
        up physically ahead of every slot holder.  A holder pinned behind a
        slot-less queue head can never reach the interface (the queue barrier
        forbids pass-through), so its slot is dead capital and the queue
        deadlocks.  Such a slot is transferable to the vehicle ahead of it.

        Never reclaimable: departures (they hold a pad physically) and
        holders already inside this node's terminal zone.
        """
        worst = None
        worst_remaining = my_remaining
        for holder in self.vertiport_slots:
            if int(getattr(holder, "current_corridor_idx", 0)) < 0:
                continue
            corridor = holder._current_corridor() if hasattr(holder, "_current_corridor") else None
            if corridor is not None:
                role = getattr(holder, "_held_terminal_slots", {}).get(self)
                zone = corridor.terminal_zone_for_node(self, role=role)
                if zone is not None and zone.contains(holder.dynamics.true_state.dist_on_path, include_end=True):
                    continue
            rank_class, remaining = self._vertiport_queue_rank(holder)
            if rank_class != 0:
                remaining = float("inf")
            if remaining > worst_remaining + 1e-6:
                worst = holder
                worst_remaining = remaining
        return worst

    def request_vertiport_slot(self, drone, current_time=None) -> bool:
        """Request capacity to enter a vertiport terminal zone.

        Vertiports use a multi-slot queue ordered by remaining approach
        distance (see :meth:`_vertiport_queue_rank`). A slot is associated
        with this node resource, independently of corridor classification.
        """
        if self.node_type != NodeType.VERTIPORT:
            return True
        # As with controlled-node access, an already-admitted movement keeps
        # its slot through a later closure so it can safely clear the terminal
        # resource.  Only new admission is blocked.
        if drone in self.vertiport_slots:
            return True
        if drone not in self.vertiport_queue:
            self.vertiport_queue.append(drone)
        if self.is_temporarily_closed(current_time):
            return False
        if len(self.vertiport_slots) >= self.pad_count:
            rank_class, my_remaining = self._vertiport_queue_rank(drone)
            if rank_class == 0 and my_remaining >= 0.0:
                holder = self._slot_reclaimable_holder(my_remaining)
                if holder is not None:
                    self.vertiport_slots.remove(holder)
                    if holder not in self.vertiport_queue:
                        self.vertiport_queue.append(holder)
                    if hasattr(holder, "_forget_vertiport_slot"):
                        holder._forget_vertiport_slot(self)
        if len(self.vertiport_slots) < self.pad_count and drone is min(
            self.vertiport_queue, key=self._vertiport_queue_rank
        ):
            self.vertiport_queue = deque(
                item for item in self.vertiport_queue if item is not drone
            )
            self.vertiport_slots.add(drone)
            return True
        return False

    def release_vertiport_slot(self, drone) -> None:
        if drone in self.vertiport_slots:
            self.vertiport_slots.remove(drone)
        if drone in self.vertiport_queue:
            self.vertiport_queue = deque(item for item in self.vertiport_queue if item is not drone)

    def vertiport_queue_length(self) -> int:
        return len(self.vertiport_queue)


class Building:
    def __init__(self, polygon, height=0):
        self.polygon = polygon
        self.height = height
        self.x = polygon.centroid.x
        self.y = polygon.centroid.y
        self.safe_polygon = self.polygon.buffer(
            settings.active.map_context.building_safe_buffer
        )
        self.path_polygon = self.polygon.buffer(
            settings.active.map_context.building_path_buffer
        )

    @classmethod
    def from_dict(cls, data):
        if Polygon is not None:
            polygon = Polygon(data["polygon"])
        else:
            polygon = _SimplePolygon(data["polygon"])
        return cls(polygon, data["height"])


class Corridor:
    def __init__(
        self,
        corridor_id,
        start_node,
        end_node,
        waypoints=None,
        route_points=None,
        node_lookup=None,
        way_type="corridor",
        corridor_type="",
        priority_corridor=False,
        speed_mps=None,
        direction="forward",
        control_rule=None,
        min_headway=None,
        queue_gap=None,
        reservation_buffer=None,
        geofencing_buffer=None,
        vehicle_access=None,
    ):
        # The semantic corridor id is the ONLY public identity of a corridor.
        # Corridors are pre-split by the editor, so every authored way is
        # exactly one independent corridor (no parent/segment grouping).
        self.corridor_id = str(corridor_id)
        self.start_node = start_node
        self.end_node = end_node
        # ``way_type`` is the canonical structural classification (see
        # osm_schema.CANONICAL_WAY_TYPES) and is what every behavioural
        # consumer keys on. ``corridor_type`` is a FREE-FORM AUTHORING LABEL
        # ("" when unset): it is parsed, stored, and written back out
        # unchanged, and drives nothing at all.
        self.way_type = str(way_type or "corridor")
        self.corridor_type = str(corridor_type or "")
        # Priority is authored explicitly, never derived from a label.
        self.priority_corridor = bool(priority_corridor)
        self.speed_mps = speed_mps
        self.direction = direction or "forward"
        # This attribute is the element-level override, not the resolved
        # model.  Leaving it unset allows tactical.defaults.corridor_model to
        # select IDM/constant-speed instead of being masked by a fake Newell
        # value installed while loading the network.
        self.control_rule = (
            None if control_rule is None or control_rule == "" else control_rule
        )
        self.min_headway = min_headway
        self.queue_gap = queue_gap
        self.reservation_buffer = reservation_buffer
        self.geofencing_buffer = (
            float(geofencing_buffer)
            if geofencing_buffer not in {None, ""}
            else settings.active.separation.geofencing_buffer
        )
        self.vehicle_access = parse_vehicle_access(vehicle_access)
        self.active_drones = []
        self.conflicting_corridors = []
        self.closed_until_s = 0.0
        self.closure_reason = ""

        # Spatial execution zones are derived after geometry is finalised.
        self.airspace_zones: list = []
        self.terminal_zones: list[TerminalZone] = []

        self.route_points = self._normalize_route_points(
            route_points=route_points,
            waypoints=waypoints,
        )
        self.raw_waypoints = self._route_points_to_xyz(self.route_points, node_lookup)
        self._set_geometry_from_xyz_waypoints(self.raw_waypoints)

    @property
    def is_priority_corridor(self) -> bool:
        """Whether the author declared this corridor a priority corridor.

        Reads the explicit ``priority_corridor`` attribute. It used to be
        inferred from ``corridor_type == "priority"``, which made a free-form
        label decide which corridors the safety metrics single out.
        """
        return self.priority_corridor

    def _normalize_route_points(self, route_points, waypoints):
        if route_points is not None and waypoints is not None:
            raise ValueError("Provide either route_points or waypoints, not both")

        if route_points is not None:
            route_points = list(route_points)
            if not route_points:
                raise ValueError("Corridor route_points must contain at least two explicit 3-D points")
            normalized = []
            for index, item in enumerate(route_points):
                if not isinstance(item, dict):
                    raise ValueError(f"Corridor route point {index} must be a mapping")
                kind = item.get("kind")
                if kind == "node":
                    if item.get("node_id") in {None, ""}:
                        raise ValueError(f"Corridor route point {index} has no node_id")
                    normalized.append({
                        "kind": "node",
                        "node_id": item["node_id"],
                    })
                elif kind == "coord":
                    missing = [axis for axis in ("x", "y", "z") if axis not in item]
                    if missing:
                        raise ValueError(
                            f"Corridor route point {index} must provide explicit x, y, and z; "
                            f"missing {', '.join(missing)}"
                        )
                    x, y, z = self._coerce_xyz_point(
                        (item["x"], item["y"], item["z"]),
                        label=f"Corridor route point {index}",
                    )
                    normalized.append({
                        "kind": "coord",
                        "x": x,
                        "y": y,
                        "z": z,
                    })
                else:
                    raise ValueError(
                        f"Corridor route point {index} has unsupported kind {kind!r}; "
                        "expected 'node' or 'coord'"
                    )
            return normalized

        if waypoints is not None:
            waypoints = list(waypoints)
            if not waypoints:
                raise ValueError("Corridor waypoints must contain at least two explicit 3-D points")
            normalized = []
            for index, point in enumerate(waypoints):
                x, y, z = self._coerce_xyz_point(
                    point,
                    label=f"Corridor waypoint {index}",
                )
                normalized.append({"kind": "coord", "x": x, "y": y, "z": z})
            return normalized

        # The convenience constructor is already fully 3-D because both Node
        # objects carry their own xyz. It must not require a lookup table merely
        # to resolve the two objects that were passed directly.
        return [
            {
                "kind": "coord",
                "x": float(self.start_node.x),
                "y": float(self.start_node.y),
                "z": float(self.start_node.z),
            },
            {
                "kind": "coord",
                "x": float(self.end_node.x),
                "y": float(self.end_node.y),
                "z": float(self.end_node.z),
            },
        ]

    @staticmethod
    def _coerce_xyz_point(point, *, label):
        try:
            coordinate_count = len(point)
        except TypeError as exc:
            raise ValueError(f"{label} must contain exactly three coordinates") from exc
        if coordinate_count != 3:
            raise ValueError(f"{label} must contain exactly three coordinates")
        try:
            converted = tuple(float(value) for value in point)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label} contains a non-numeric coordinate") from exc
        if not all(math.isfinite(value) for value in converted):
            raise ValueError(f"{label} contains a non-finite coordinate")
        return converted

    def _route_points_to_xyz(self, route_points, node_lookup=None):
        pts = []
        for item in route_points:
            if item["kind"] == "node":
                if node_lookup is None or item["node_id"] not in node_lookup:
                    raise ValueError(f"Missing node reference while resolving corridor route points: {item['node_id']}")
                node = node_lookup[item["node_id"]]
                pts.append(self._coerce_xyz_point(
                    (node.x, node.y, node.z),
                    label=f"Corridor node {item['node_id']}",
                ))
            else:
                pts.append(self._coerce_xyz_point(
                    (item["x"], item["y"], item["z"]),
                    label="Corridor coordinate route point",
                ))
        return pts

    def _set_geometry_from_xyz_waypoints(self, waypoints):
        self.raw_waypoints = [
            self._coerce_xyz_point(point, label=f"Corridor path point {index}")
            for index, point in enumerate(waypoints)
        ]
        self._validate_path_endpoints(self.raw_waypoints)
        self.path_points = list(self.raw_waypoints)
        self._refresh_length_from_path_points()

    def _validate_path_endpoints(self, path_points):
        if len(path_points) < 2:
            raise ValueError("Corridor path must contain at least two explicit 3-D points")
        expected_start = self._coerce_xyz_point(
            (self.start_node.x, self.start_node.y, self.start_node.z),
            label=f"Corridor start node {self.start_node.node_id}",
        )
        expected_end = self._coerce_xyz_point(
            (self.end_node.x, self.end_node.y, self.end_node.z),
            label=f"Corridor end node {self.end_node.node_id}",
        )
        for role, actual, expected in (
            ("start", path_points[0], expected_start),
            ("end", path_points[-1], expected_end),
        ):
            if any(
                not math.isclose(float(value), target, rel_tol=0.0, abs_tol=1e-6)
                for value, target in zip(actual, expected)
            ):
                raise ValueError(
                    f"Corridor path {role} point {tuple(actual)!r} does not match "
                    f"the {role} node xyz {expected!r}"
                )

    def _refresh_length_from_path_points(self):
        # Public/visualization compatibility statistic: the maximum altitude
        # of the explicit 3-D path. It is derived geometry, never a separate
        # scalar input that can disagree with the authored waypoints.
        self.altitude = max(float(point[2]) for point in self.path_points)
        self.length = 0.0
        self.segment_lengths = []
        self.segment_start_distances = []
        self.segment_vectors = []
        self.segment_norm_sq = []
        self.cumulative_distances = [0.0]
        for i in range(len(self.path_points) - 1):
            p1 = self.path_points[i]
            p2 = self.path_points[i + 1]
            dx = p2[0] - p1[0]
            dy = p2[1] - p1[1]
            dz = p2[2] - p1[2]
            dist = math.sqrt(
                dx * dx
                + dy * dy
                + dz * dz
            )
            self.segment_start_distances.append(self.length)
            self.segment_lengths.append(dist)
            self.segment_vectors.append((dx, dy, dz))
            self.segment_norm_sq.append(dx * dx + dy * dy + dz * dz)
            self.length += dist
            self.cumulative_distances.append(self.length)

        self._segment_p0_array = np.asarray(self.path_points[:-1], dtype=float)
        self._segment_vector_array = np.asarray(self.segment_vectors, dtype=float)
        self._segment_length_array = np.asarray(self.segment_lengths, dtype=float)
        self._segment_start_array = np.asarray(self.segment_start_distances, dtype=float)
        self._segment_norm_sq_array = np.asarray(self.segment_norm_sq, dtype=float)
        self._valid_segment_mask = self._segment_norm_sq_array > 1e-9
        self._project_p0_array = self._segment_p0_array[self._valid_segment_mask]
        self._project_vector_array = self._segment_vector_array[self._valid_segment_mask]
        self._project_length_array = self._segment_length_array[self._valid_segment_mask]
        self._project_start_array = self._segment_start_array[self._valid_segment_mask]
        self._project_norm_sq_array = self._segment_norm_sq_array[self._valid_segment_mask]
        self._project_segments = [
            (
                float(p0[0]), float(p0[1]), float(p0[2]),
                float(vec[0]), float(vec[1]), float(vec[2]),
                float(start), float(length), float(norm_sq),
            )
            for p0, vec, start, length, norm_sq in zip(
                self._project_p0_array,
                self._project_vector_array,
                self._project_start_array,
                self._project_length_array,
                self._project_norm_sq_array,
            )
        ]
        self._project_start_list = [seg[6] for seg in self._project_segments]

    def apply_smoothing(
        self,
        *,
        method,
        node_lookup=None,
        resolution=DEFAULT_RESOLUTION,
        smooth_z=False,
        chaikin_iterations=2,
        tension=DEFAULT_TENSION,
        parameterization="centripetal",
        clamp_smoothed_altitude=True,
        weights=None,
        anchors=None,
        start_tangent_reference=None,
        end_tangent_reference=None,
        legacy_samples_per_segment=None,
    ):
        """Apply one canonical Editor-aligned smoothing method to the 3-D path.

        ``resolution`` is the single output-spacing knob, in metres; every
        other parameter selects the SHAPE of the curve.
        """
        waypoints = self._route_points_to_xyz(self.route_points, node_lookup)
        self.raw_waypoints = waypoints
        smoothed = smooth_path(
            waypoints,
            method=method,
            resolution=resolution,
            smooth_z=smooth_z,
            chaikin_iterations=chaikin_iterations,
            tension=tension,
            parameterization=parameterization,
            clamp_smoothed_altitude=clamp_smoothed_altitude,
            weights=weights,
            anchors=anchors,
            start_tangent_reference=start_tangent_reference,
            end_tangent_reference=end_tangent_reference,
            legacy_samples_per_segment=legacy_samples_per_segment,
            label=self.corridor_id,
        )
        smoothed_points = [
            self._coerce_xyz_point(point, label=f"Smoothed corridor path point {index}")
            for index, point in enumerate(smoothed)
        ]
        self._validate_path_endpoints(smoothed_points)
        self.path_points = smoothed_points
        self._refresh_length_from_path_points()

    def airspace_unit_at(self, dist_m: float) -> str:
        """Return the airspace unit name active at *dist_m* along this corridor.

        Scans the pre-computed ``airspace_zones`` list (set by
        ``AirspaceNetwork.compute_airspace_zones()``). Unfinalised networks
        are ordinary corridor space; runtime topology inference is forbidden.
        """
        if self.airspace_zones:
            for zone in self.airspace_zones:
                if zone["start_dist"] <= dist_m < zone["end_dist"]:
                    return zone["unit"]
            # At or past the very end of the last zone
            if self.airspace_zones:
                return self.airspace_zones[-1]["unit"]

        return AirspaceUnit.CORRIDOR

    @property
    def departure_terminal_zone(self) -> TerminalZone | None:
        return next((zone for zone in self.terminal_zones if zone.role == "departure"), None)

    @property
    def arrival_terminal_zone(self) -> TerminalZone | None:
        return next((zone for zone in self.terminal_zones if zone.role == "arrival"), None)

    def terminal_zone_for_node(self, node, *, role: str | None = None) -> TerminalZone | None:
        return next(
            (
                zone
                for zone in self.terminal_zones
                if zone.node is node and (role is None or zone.role == role)
            ),
            None,
        )

    def terminal_zone_at(self, dist_m: float) -> TerminalZone | None:
        """Return the endpoint-resource zone active at ``dist_m``.

        On a very short vertiport-to-vertiport corridor the departure and
        arrival intervals can overlap. The zone whose endpoint is locally
        nearer owns the overlap, so resource handoff remains deterministic.
        """
        dist = min(max(0.0, float(dist_m)), max(0.0, float(self.length)))
        matches = [
            zone
            for zone in self.terminal_zones
            if zone.contains(dist, include_end=dist >= self.length)
        ]
        if not matches:
            return None
        if len(matches) == 1:
            return matches[0]
        return min(
            matches,
            key=lambda zone: dist if zone.role == "departure" else self.length - dist,
        )

    def local_path_slope(self, dist_m: float) -> float:
        """Return local ``dz / horizontal_distance`` on the authored 3-D path."""
        if not self.segment_lengths:
            return 0.0
        dist = min(max(0.0, float(dist_m)), max(0.0, float(self.length)))
        idx = bisect_left(self.cumulative_distances, dist, 1) - 1
        idx = min(max(idx, 0), len(self.segment_vectors) - 1)
        dx, dy, dz = self.segment_vectors[idx]
        horizontal = math.hypot(dx, dy)
        if horizontal < 1e-9:
            if abs(dz) < 1e-9:
                return 0.0
            return math.copysign(math.inf, dz)
        return dz / horizontal

    def planned_flight_phase_at(self, dist_m: float, slope_threshold: float) -> str:
        slope = self.local_path_slope(dist_m)
        threshold = max(0.0, float(slope_threshold))
        if slope > threshold:
            return "climb"
        if slope < -threshold:
            return "descend"
        return "cruise"

    def allows_vehicle(self, vehicle_type: str | None) -> bool:
        if not self.vehicle_access:
            return True
        return normalize_vehicle_type(vehicle_type) in self.vehicle_access

    def is_temporarily_closed(self, current_time: float | None = None) -> bool:
        if current_time is not None and current_time >= self.closed_until_s:
            self.closed_until_s = 0.0
            self.closure_reason = ""
            return False
        return self.closed_until_s > 0.0

    def close_temporarily(self, current_time: float, duration_s: float, reason: str) -> None:
        self.closed_until_s = max(self.closed_until_s, float(current_time) + max(0.0, float(duration_s)))
        self.closure_reason = reason

    def enter(self, drone):
        self.active_drones.append(drone)

    def exit(self, drone):
        if drone in self.active_drones:
            self.active_drones.remove(drone)

    def get_coords(self, d):
        if d <= 0.0:
            return self.path_points[0]
        if d >= self.length:
            return self.path_points[-1]

        segment_count = len(self.segment_lengths)
        if segment_count == 0:
            return self.path_points[-1]

        idx = bisect_left(self.cumulative_distances, d, 1) - 1
        idx = min(max(idx, 0), segment_count - 1)
        seg_len = self.segment_lengths[idx]
        overshoot = d - self.segment_start_distances[idx]
        ratio = overshoot / seg_len if seg_len > 1e-6 else 0.0

        p1 = self.path_points[idx]
        dx, dy, dz = self.segment_vectors[idx]
        x = p1[0] + dx * ratio
        y = p1[1] + dy * ratio
        z = p1[2] + dz * ratio
        return x, y, z

    # Hint window for project_distance: segments whose start distance lies in
    # [hint - HINT_BEHIND_M, hint + HINT_AHEAD_M] are searched first. A flying
    # vehicle advances a few meters per dynamics sub-step, so the window is
    # generous; if the best match lands on the window edge the full search
    # runs as a fallback, keeping results identical to the unhinted version.
    _PROJECT_HINT_BEHIND_M = 60.0
    _PROJECT_HINT_AHEAD_M = 120.0

    def project_distance(self, coords, hint_dist=None):
        """Return nearest along-corridor distance for a 3-D point.

        ``hint_dist`` optionally gives the caller's last known along-corridor
        distance; the nearest-segment search is then restricted to a window
        around it (amortized O(1) for a vehicle progressing along the
        corridor) with an automatic full-search fallback.
        """
        if not self.path_points:
            return 0.0

        px = float(coords[0])
        py = float(coords[1])
        pz = float(coords[2])
        segments = self._project_segments
        if not segments:
            return 0.0

        n = len(segments)
        lo = 0
        hi = n
        if hint_dist is not None and n > 1:
            starts = self._project_start_list
            lo = max(0, bisect_left(starts, float(hint_dist) - self._PROJECT_HINT_BEHIND_M) - 1)
            hi = min(n, max(bisect_left(starts, float(hint_dist) + self._PROJECT_HINT_AHEAD_M) + 1, lo + 1))

        while True:
            window = segments[lo:hi]
            if len(window) > 16:
                # Large scan: vectorized nearest-segment search.
                point = np.array((px, py, pz), dtype=float)
                p0 = self._project_p0_array[lo:hi]
                vectors = self._project_vector_array[lo:hi]
                offsets = point - p0
                ratios = np.einsum("ij,ij->i", offsets, vectors) / self._project_norm_sq_array[lo:hi]
                ratios = np.clip(ratios, 0.0, 1.0)
                projections = p0 + ratios[:, None] * vectors
                errors = np.sum((point - projections) ** 2, axis=1)
                idx = int(np.argmin(errors))
                best_ratio = float(ratios[idx])
            else:
                # Small scan (the common hinted case): scalar loop beats
                # numpy dispatch. Strict '<' keeps the first minimum, matching
                # np.argmin tie-breaking.
                best_error = math.inf
                idx = 0
                best_ratio = 0.0
                for offset, (p0x, p0y, p0z, vx, vy, vz, _start, _length, norm_sq) in enumerate(window):
                    ox = px - p0x
                    oy = py - p0y
                    oz = pz - p0z
                    ratio = (ox * vx + oy * vy + oz * vz) / norm_sq
                    if ratio < 0.0:
                        ratio = 0.0
                    elif ratio > 1.0:
                        ratio = 1.0
                    err_x = px - (p0x + ratio * vx)
                    err_y = py - (p0y + ratio * vy)
                    err_z = pz - (p0z + ratio * vz)
                    error = err_x * err_x + err_y * err_y + err_z * err_z
                    if error < best_error:
                        best_error = error
                        idx = offset
                        best_ratio = ratio

            windowed = lo > 0 or hi < n
            on_window_edge = (idx == 0 and lo > 0) or (idx == hi - lo - 1 and hi < n)
            if windowed and on_window_edge:
                lo, hi = 0, n
                continue
            segment = segments[lo + idx]
            best_dist = segment[6] + best_ratio * segment[7]
            return min(self.length, max(0.0, best_dist))


def stop_line_distance(corridor, corridor_len=None) -> float:
    """Along-track distance of the FCFS stop line on *corridor*.

    One definition, shared by the vehicle agent's queue barrier and the
    intersection tactic's braking envelope. There were two, and their
    FALLBACKS disagreed: the tactic preferred the end node's own
    ``control_radius_m`` while the agent always used the global
    ``separation.stop_line_offset``, so a junction with a non-default control
    radius put the queue barrier and the stop line in different places. A third
    copy of the same formula was written into ``BehaviorIntent.stop_line_dist``
    and never read at all.

    When the corridor carries pre-computed airspace zones (set by
    ``AirspaceNetwork.compute_airspace_zones()``), the stop line is the
    boundary where the approaching intersection zone begins -- the spatial edge
    of the control region, so the queue forms at the perimeter of the airspace
    unit rather than at an arbitrary offset from the node. Networks that have
    not been post-processed fall back to an offset from the corridor end.
    """
    if corridor is None:
        return 0.0
    length = float(
        corridor.length if corridor_len is None else corridor_len
    )
    if getattr(corridor, "airspace_zones", None):
        cached = getattr(corridor, "_stop_line_distance_cache", None)
        if cached is not None:
            return cached
        for zone in reversed(corridor.airspace_zones):
            if zone["unit"] == AirspaceUnit.INTERSECTION:
                value = max(0.0, zone["start_dist"])
                corridor._stop_line_distance_cache = value
                return value
    node = getattr(corridor, "end_node", None)
    offset = (
        getattr(node, "control_radius_m", None)
        or settings.active.separation.stop_line_offset
    )
    return max(0.0, length - offset)
