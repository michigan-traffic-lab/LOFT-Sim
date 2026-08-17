import math
import os
import xml.etree.ElementTree as ET
import networkx as nx

from loft.config import settings
from loft.core.infrastructure import AirspaceUnit, Building, Corridor, Node, NodeType, TerminalZone
from loft.core.osm_schema import (
    AIRSPACE_WAY_GATE_TAGS,
    CANONICAL_NODE_TYPES,
    CANONICAL_WAY_TYPES,
    LEGACY_ROUTE_RELATION_TYPE,
    LEGACY_STATIC_TAG_ALIASES,
    ROUTE_RELATION_TYPE,
    SEMANTIC_ID_TAG_BY_KIND,
    SEMANTIC_ID_TAGS,
    STANDALONE_NETWORK_NODE_TYPES,
    WAY_ALTITUDE_TAGS,
    forbidden_network_tags,
    is_legacy_raw_derived_semantic_id,
    parse_canonical_bool,
    parse_finite_float,
    parse_measurement_m,
    parse_positive_integer,
)
from loft.core.smoothing import (
    APPROXIMATING_METHODS,
    CANONICAL_PARAMETERIZATIONS,
    CANONICAL_SMOOTHING_METHODS,
    DEFAULT_RESOLUTION,
    DEFAULT_TENSION,
    interior_waypoint_deviation,
    max_plan_curvature,
)
from loft.core.projection import projection_from_osm_root
from loft.models import normalize_vehicle_type

class Route:
    """A user-defined path through the network: an ordered chain of
    consecutive directed corridors (typically authored as an OSM relation of
    type=air_route whose members are corridor ways)."""

    def __init__(self, route_id, corridors):
        route_id = str(route_id)
        corridor_list = list(corridors)
        if not corridor_list:
            raise ValueError(f"Route {route_id} must contain at least one corridor.")
        if any(
            upstream.end_node is not downstream.start_node
            for upstream, downstream in zip(corridor_list, corridor_list[1:])
        ):
            raise ValueError(
                f"Route {route_id} must be a consecutive head-to-tail corridor chain."
            )
        interior_vertiports = [
            corridor.end_node
            for corridor in corridor_list[:-1]
            if corridor.end_node.node_type == NodeType.VERTIPORT
        ]
        if interior_vertiports:
            ids = ", ".join(str(node.node_id) for node in interior_vertiports)
            raise ValueError(
                f"Route {route_id} contains interior vertiport stop(s) {ids}. "
                "Multi-stop itineraries are not supported yet: split the "
                "itinerary into separate route legs (landing at intermediate "
                "vertiports is a planned feature)."
            )
        self.route_id = route_id
        self.corridors = corridor_list

    @property
    def start_node(self):
        return self.corridors[0].start_node

    @property
    def end_node(self):
        return self.corridors[-1].end_node

    def allows_vehicle(self, vehicle_type):
        if vehicle_type in {None, "", "all", "any"}:
            return True
        return all(corridor.allows_vehicle(vehicle_type) for corridor in self.corridors)

    def __repr__(self):
        return (
            f"Route({self.route_id}: "
            f"{self.start_node.node_id}->{self.end_node.node_id}, "
            f"{len(self.corridors)} corridors)"
        )


class AirspaceNetwork:
    def __init__(self):
        # MultiDiGraph: parallel corridors sharing the same (start, end) node
        # pair are legal network designs and must stay separate routing edges.
        self.graph = nx.MultiDiGraph()
        self.nodes = {}
        self.corridors = {}
        self.routes = {}
        # Lat/lon -> local-xy projection of the source OSM document. Set by
        # load_osm; used to place externally authored positions (e.g. the CNS
        # sites of the infrastructure .osm layer) in the same frame as node
        # coordinates.
        self.projection = None
        # Path of the source OSM document. Set by load_osm; lets consumers
        # (e.g. the web UI telemetry server) recover the authored text.
        self.source_file = None
        # Semantic ids (node_id / corridor_id / route_id) share ONE uniqueness
        # namespace: a value may identify at most one element of any kind.
        self._element_id_kinds = {}

    def find_route(self, key):
        """Resolve a route by its semantic route_id."""
        text = str(key or "").strip()
        if not text:
            return None
        return self.routes.get(text)

    def find_node(self, key):
        """Resolve a node by its semantic node_id."""
        text = str(key or "").strip()
        if not text:
            return None
        return self.nodes.get(text)

    def find_corridor(self, key):
        """Resolve a corridor by its semantic corridor_id."""
        text = str(key or "").strip()
        if not text:
            return None
        return self.corridors.get(text)

    def _claim_element_id(self, element_id, kind):
        element_id = str(element_id or "").strip()
        if not element_id:
            raise ValueError(f"Cannot register a {kind} without a semantic id")
        previous = self._element_id_kinds.get(element_id)
        if previous is not None:
            if previous == kind:
                raise ValueError(f"Duplicate {kind} id: {element_id}")
            raise ValueError(
                f"Duplicate element id {element_id!r}: used by both a {previous} and a {kind}"
            )
        self._element_id_kinds[element_id] = kind

    def _register_node(self, node):
        self._claim_element_id(node.node_id, "node")
        self.nodes[node.node_id] = node
        self.graph.add_node(node.node_id, obj=node)

    def _register_corridor(self, corridor):
        self._claim_element_id(corridor.corridor_id, "corridor")
        self.corridors[corridor.corridor_id] = corridor
        self.graph.add_edge(
            corridor.start_node.node_id,
            corridor.end_node.node_id,
            weight=self._corridor_routing_weight(corridor),
            object=corridor,
        )

    def _register_route(self, route):
        self._claim_element_id(route.route_id, "route")
        self.routes[route.route_id] = route

    # ------------------------------------------------------------------
    # Airspace-unit zone computation
    # ------------------------------------------------------------------

    def compute_airspace_zones(
        self,
        intersection_radius_m: float = 40.0,
        terminal_distance_m: float = 50.0,
        terminal_time_s: float = 5.0,
        clearance_altitude_m: float = 30.0,
    ):
        """Annotate every corridor with a spatially-explicit airspace-unit zone list.

        This post-processing step runs after the network topology is finalised.
        OSM/JOSM networks compute these zones at load time so the simulator can
        dispatch the correct airspace-unit tactic along each corridor.

        Zone design
        -----------
        Each corridor is divided into up to three ordered zones:

        1. **Start zone** (dist 0 → ``intersection_radius_m``): if the
           corridor's start node is an intersection, the first section of the
           corridor is still inside that node's control region (the drone has
           just cleared it and is in the protected-exit phase).
        2. **Middle zone** (``start_zone_end`` → ``end_zone_start``): pure
           corridor cruising; ``CorridorTactic`` governs here.
        3. **End zone** (``end_zone_start`` → ``corridor.length``): the drone
           is approaching the next controlled node and enters that node's
           airspace unit.  The zone boundary coincides with the FCFS stop line.

        Vertiport endpoint intervals are derived from distance, nominal travel
        time, and clearance altitude. They are independent of corridor type.
        """
        for corridor in self.corridors.values():
            corridor.terminal_zones = self._derive_terminal_zones(
                corridor,
                terminal_distance_m=terminal_distance_m,
                terminal_time_s=terminal_time_s,
                clearance_altitude_m=clearance_altitude_m,
            )
            corridor.airspace_zones = self._zones_for_corridor(
                corridor, intersection_radius_m
            )

    def recompute_airspace_zones_from_settings(self):
        """Recompute airspace-unit zones from the active separation settings.

        Single entry point for callers that changed zone-relevant element
        state (access control, geometry) and need the derived zones refreshed
        without knowing the individual separation parameters.
        """
        self.compute_airspace_zones(
            settings.active.separation.intersection_control_radius,
            settings.active.separation.vertiport_terminal_distance,
            settings.active.separation.vertiport_terminal_time,
            settings.active.separation.vertiport_clearance_altitude,
        )

    def apply_additional_config(self, additional_cfg):
        """Apply optional network post-processing configured outside the base scenario."""
        if not isinstance(additional_cfg, dict):
            return
        smoothing_cfg = additional_cfg.get("network_smoothing") or {}
        if not isinstance(smoothing_cfg, dict) or not self._cfg_bool(
            smoothing_cfg.get("enabled"), self.NETWORK_SMOOTHING_DEFAULTS["enabled"]
        ):
            return
        self.apply_network_smoothing(smoothing_cfg)

    #: Every attribute of ``<network_smoothing>`` in additional.xml, with the
    #: value used when it is absent. This is the authoritative definition of
    #: the section: ``apply_network_smoothing`` reads its defaults from here,
    #: ``tools/generate_xsd.py`` generates the schema from here, and
    #: ``tests/test_config_schemas.py`` asserts by AST that the two cannot
    #: drift apart. ``""`` means "unset" for the one key that has no value of
    #: its own (``legacy_samples_per_segment``).
    NETWORK_SMOOTHING_DEFAULTS = {
        "enabled": False,
        "method": "catmull_rom",
        "resolution": DEFAULT_RESOLUTION,
        "tension": DEFAULT_TENSION,
        "parameterization": "centripetal",
        "chaikin_iterations": 2,
        "smooth_z": False,
        "clamp_smoothed_altitude": True,
        "legacy_samples_per_segment": "",
        "way_types": "all",
        "preserve_vertiport_interfaces": True,
        "blend_endpoint_tangents": False,
    }

    # Removed smoothing keys, each mapped to the reason and the replacement.
    # An absolute output-point count does not scale with corridor length, so
    # it is gone from the schema outright rather than silently ignored.
    _REMOVED_SMOOTHING_KEYS = {
        "num_points": (
            "an absolute output-point count that truncated long corridors; "
            "use resolution (target output spacing in metres)"
        ),
        "samples_per_segment": (
            "a per-segment curve-sample count; use resolution (target output "
            "spacing in metres)"
        ),
        "corridor_types": (
            "a filter keyed on the retired corridor_type label; use way_types "
            "(the canonical structural class)"
        ),
    }

    def apply_network_smoothing(self, smoothing_cfg):
        defaults = self.NETWORK_SMOOTHING_DEFAULTS
        method = smoothing_cfg.get("method", defaults["method"])
        if method not in CANONICAL_SMOOTHING_METHODS:
            raise ValueError(f"Unsupported network smoothing method: {method}")
        self._reject_removed_smoothing_keys(smoothing_cfg)

        resolution = float(smoothing_cfg.get("resolution", defaults["resolution"]))
        tension = float(smoothing_cfg.get("tension", defaults["tension"]))
        parameterization = (
            str(
                smoothing_cfg.get("parameterization")
                or defaults["parameterization"]
            ).strip()
        )
        if parameterization not in CANONICAL_PARAMETERIZATIONS:
            expected = ", ".join(CANONICAL_PARAMETERIZATIONS)
            raise ValueError(
                f"Unsupported network smoothing parameterization: "
                f"{parameterization} (expected one of: {expected})"
            )
        chaikin_iterations = int(
            float(
                smoothing_cfg.get(
                    "chaikin_iterations", defaults["chaikin_iterations"]
                )
            )
        )
        smooth_z = self._cfg_bool(
            smoothing_cfg.get("smooth_z"), defaults["smooth_z"]
        )
        clamp_smoothed_altitude = self._cfg_bool(
            smoothing_cfg.get("clamp_smoothed_altitude"),
            defaults["clamp_smoothed_altitude"],
        )
        legacy_samples_per_segment = smoothing_cfg.get(
            "legacy_samples_per_segment", defaults["legacy_samples_per_segment"]
        )
        if legacy_samples_per_segment in {None, ""}:
            legacy_samples_per_segment = None
        else:
            legacy_samples_per_segment = int(float(legacy_samples_per_segment))
        way_types = self._cfg_set(
            smoothing_cfg.get("way_types", defaults["way_types"])
        )
        # Editor parity (tools/airspace_geometry.py `_should_smooth`): terminal
        # ways keep their authored vertical geometry by default.
        preserve_vertiport_interfaces = self._cfg_bool(
            smoothing_cfg.get("preserve_vertiport_interfaces"),
            defaults["preserve_vertiport_interfaces"],
        )
        blend_endpoint_tangents = self._cfg_bool(
            smoothing_cfg.get("blend_endpoint_tangents"),
            defaults["blend_endpoint_tangents"],
        )

        selected = [
            corridor
            for corridor in self.corridors.values()
            if self._corridor_is_smoothed(
                corridor,
                way_types=way_types,
                preserve_vertiport_interfaces=preserve_vertiport_interfaces,
            )
        ]
        # Tangent references are read from the AUTHORED geometry of every
        # neighbour, before any corridor is replaced, so the blended result
        # does not depend on corridor iteration order.
        tangent_references = (
            self._endpoint_tangent_references(selected)
            if blend_endpoint_tangents and method == "catmull_rom"
            else {}
        )

        for corridor in selected:
            weights, anchors = self._corridor_smoothing_metadata(corridor)
            start_reference, end_reference = tangent_references.get(
                corridor.corridor_id, (None, None)
            )
            corridor.apply_smoothing(
                method=method,
                node_lookup=self.nodes,
                resolution=resolution,
                smooth_z=smooth_z,
                chaikin_iterations=chaikin_iterations,
                tension=tension,
                parameterization=parameterization,
                clamp_smoothed_altitude=clamp_smoothed_altitude,
                weights=weights,
                anchors=anchors,
                start_tangent_reference=start_reference,
                end_tangent_reference=end_reference,
                legacy_samples_per_segment=legacy_samples_per_segment,
            )
            self._report_smoothing_quality(corridor, method=method)

        self._refresh_graph_weights()
        self.recompute_airspace_zones_from_settings()

    @classmethod
    def _reject_removed_smoothing_keys(cls, smoothing_cfg):
        """Fail loudly on smoothing keys that no longer exist.

        These were removed, not renamed with a fallback: honouring them is
        impossible and ignoring them would silently change a scenario's
        geometry.
        """
        present = [key for key in cls._REMOVED_SMOOTHING_KEYS if key in smoothing_cfg]
        if not present:
            return
        details = "; ".join(
            f"{key} is {cls._REMOVED_SMOOTHING_KEYS[key]}" for key in present
        )
        raise ValueError(f"Removed <network_smoothing> attribute(s): {details}")

    @staticmethod
    def _corridor_is_smoothed(corridor, *, way_types, preserve_vertiport_interfaces):
        """Whether the smoothing pass rewrites this corridor's geometry.

        Mirrors the Editor's preview filter so preview geometry equals flown
        geometry: terminal ways are skipped when
        ``preserve_vertiport_interfaces`` is on, and the ``way_types`` filter
        selects by the canonical STRUCTURAL class -- a label must never
        decide geometry.
        """
        if preserve_vertiport_interfaces and corridor.way_type == "vertiport_terminal":
            return False
        if way_types and "all" not in way_types:
            return str(corridor.way_type).lower() in way_types
        return True

    @classmethod
    def _report_smoothing_quality(cls, corridor, *, method):
        """Report smoothing outcomes that a scenario author needs to see.

        Robust, not rejecting: a corridor is never refused, but a path the
        vehicle cannot fly, or an approximating curve that leaves the authored
        waypoints by more than the geofence allows, is named out loud.
        """
        cls._warn_on_infeasible_curvature(corridor)
        if method in APPROXIMATING_METHODS:
            cls._warn_on_approximation_deviation(corridor, method=method)

    @staticmethod
    def _warn_on_infeasible_curvature(corridor):
        """Warn when smoothed curvature exceeds what the vehicle can fly.

        Guidance and the performance envelope answer an unflyable curve by
        cutting the corner, so the flown path leaves the centerline the
        geofence buffer is drawn around: the checked line stops being the
        flown line.
        """
        performance = getattr(settings.active, "performance", None)
        max_turn_rate = math.radians(
            float(getattr(performance, "max_turn_rate", 0.0) or 0.0)
        )
        vehicle = getattr(settings.active, "vehicle", None)
        speed = float(
            getattr(corridor, "speed_mps", None)
            or getattr(vehicle, "cruise_speed", 0.0)
            or 0.0
        )
        if max_turn_rate <= 0.0 or speed <= 0.0:
            return
        curvature = max_plan_curvature(corridor.path_points)
        limit = max_turn_rate / speed
        if curvature <= limit or curvature <= 0.0:
            return
        print(
            f"Warning: smoothed corridor {corridor.corridor_id!r} reaches curvature "
            f"{curvature:.4g} 1/m (turn radius {1.0 / curvature:.1f} m); at its "
            f"{speed:.1f} m/s nominal speed the vehicle can fly at most "
            f"{limit:.4g} 1/m (turn radius {1.0 / limit:.1f} m) with a "
            f"{math.degrees(max_turn_rate):.1f} deg/s turn rate"
        )

    @staticmethod
    def _warn_on_approximation_deviation(corridor, *, method):
        """Warn when an approximating method misses interior waypoints badly.

        ``bspline`` and ``chaikin`` pin the two endpoints but treat interior
        waypoints as control points only. A waypoint an author placed to skirt
        an obstacle can therefore be cut by roughly a quarter of the leg
        length.
        """
        deviation = interior_waypoint_deviation(corridor.raw_waypoints)
        buffer_m = float(getattr(corridor, "geofencing_buffer", 0.0) or 0.0)
        if buffer_m <= 0.0 or deviation <= buffer_m:
            return
        print(
            f"Warning: {method} is an approximating method and leaves the interior "
            f"waypoints of corridor {corridor.corridor_id!r} by up to "
            f"{deviation:.1f} m, beyond its {buffer_m:.1f} m geofencing_buffer"
        )

    def _endpoint_tangent_references(self, corridors):
        """Resolve the cross-corridor Catmull-Rom endpoint control points.

        ``blend_endpoint_tangents`` removes the tangent discontinuity at a node
        two corridors share. Without it, each corridor fabricates its endpoint
        control point by mirroring its own first/last segment, so both curves
        arrive straight and the joint shows a kink whenever the corridors meet
        at an angle. With it, a corridor's leading control point is the last
        interior waypoint of its unique upstream neighbour and its trailing
        control point is the first interior waypoint of its unique downstream
        neighbour, which is exactly the interior Catmull-Rom tangent and
        therefore C1-continuous across the boundary.

        A blend needs an unambiguous neighbour: at a network end, or at a
        diverging/merging node with several candidates, the endpoint keeps its
        mirrored phantom control point.
        """
        smoothed_ids = {corridor.corridor_id for corridor in corridors}
        inbound: dict[str, list] = {}
        outbound: dict[str, list] = {}
        for corridor in self.corridors.values():
            inbound.setdefault(corridor.end_node.node_id, []).append(corridor)
            outbound.setdefault(corridor.start_node.node_id, []).append(corridor)

        def _sole(candidates, exclude_id):
            others = [c for c in candidates or [] if c.corridor_id != exclude_id]
            return others[0] if len(others) == 1 else None

        references: dict[str, tuple] = {}
        for corridor in corridors:
            upstream = _sole(inbound.get(corridor.start_node.node_id), corridor.corridor_id)
            downstream = _sole(outbound.get(corridor.end_node.node_id), corridor.corridor_id)
            start_reference = (
                upstream.raw_waypoints[-2]
                if upstream is not None and len(upstream.raw_waypoints) >= 2
                else None
            )
            end_reference = (
                downstream.raw_waypoints[1]
                if downstream is not None and len(downstream.raw_waypoints) >= 2
                else None
            )
            if start_reference is not None or end_reference is not None:
                references[corridor.corridor_id] = (start_reference, end_reference)
        del smoothed_ids
        return references

    def _corridor_smoothing_metadata(self, corridor):
        weights = []
        anchors = []
        for item in corridor.route_points:
            node = self.nodes.get(item.get("node_id")) if item.get("kind") == "node" else None
            weights.append(float(getattr(node, "smoothing_weight", 1.0)))
            anchors.append(bool(getattr(node, "smoothing_anchor", False)))
        return weights, anchors

    def _refresh_graph_weights(self):
        for _start_id, _end_id, data in self.graph.edges(data=True):
            corridor = data.get("object")
            if corridor is not None:
                data["weight"] = self._corridor_routing_weight(corridor)

    def refresh_routing_weights(self):
        """Refresh shortest-path edge weights after runtime speed changes."""
        self._refresh_graph_weights()

    @staticmethod
    def _cfg_bool(value, default=False):
        if value in {None, ""}:
            return default
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on"}

    @staticmethod
    def _cfg_set(value):
        if value in {None, ""}:
            return set()
        if isinstance(value, (list, tuple, set)):
            items = value
        else:
            items = str(value).split(",")
        return {str(item).strip().lower() for item in items if str(item).strip()}

    def _zones_for_corridor(
        self,
        corridor: Corridor,
        int_r: float,
    ) -> list:
        """Return non-overlapping execution-unit intervals for one corridor."""
        L = corridor.length
        if L < 1e-6:
            return [{"start_dist": 0.0, "end_dist": max(L, 0.0), "unit": AirspaceUnit.CORRIDOR}]

        candidates = []
        if corridor.start_node.requires_access_control():
            radius = float(corridor.start_node.control_radius_m or int_r)
            candidates.append((0.0, min(L, radius), AirspaceUnit.INTERSECTION))
        if corridor.end_node.requires_access_control():
            radius = float(corridor.end_node.control_radius_m or int_r)
            candidates.append((max(0.0, L - radius), L, AirspaceUnit.INTERSECTION))
        candidates.extend(
            (zone.start_dist, zone.end_dist, AirspaceUnit.VERTIPORT_TERMINAL)
            for zone in corridor.terminal_zones
        )

        boundaries = {0.0, L}
        for start, end, _unit in candidates:
            boundaries.add(min(L, max(0.0, float(start))))
            boundaries.add(min(L, max(0.0, float(end))))
        ordered = sorted(boundaries)
        priority = {
            AirspaceUnit.INTERSECTION: 2,
            AirspaceUnit.VERTIPORT_TERMINAL: 1,
            AirspaceUnit.CORRIDOR: 0,
        }
        zones = []
        for start, end in zip(ordered, ordered[1:]):
            if end <= start + 1e-9:
                continue
            midpoint = 0.5 * (start + end)
            active = [
                unit for zone_start, zone_end, unit in candidates
                if zone_start <= midpoint < zone_end
            ]
            unit = max(active, key=priority.get) if active else AirspaceUnit.CORRIDOR
            if zones and zones[-1]["unit"] == unit:
                zones[-1]["end_dist"] = end
            else:
                zones.append({"start_dist": start, "end_dist": end, "unit": unit})
        return zones or [{"start_dist": 0.0, "end_dist": L, "unit": AirspaceUnit.CORRIDOR}]

    def _derive_terminal_zones(
        self,
        corridor: Corridor,
        *,
        terminal_distance_m: float,
        terminal_time_s: float,
        clearance_altitude_m: float,
    ) -> list[TerminalZone]:
        """Build endpoint terminal intervals from topology and 3-D geometry."""
        if corridor.length <= 1e-9:
            return []
        speed = float(
            corridor.speed_mps or settings.active.vehicle.cruise_speed
        )
        base_extent = max(
            0.0,
            float(terminal_distance_m),
            speed * max(0.0, float(terminal_time_s)),
        )
        clearance = max(0.0, float(clearance_altitude_m))
        explicit_override = (
            str(getattr(corridor, "way_type", "") or "").strip()
            == "vertiport_terminal"
        )
        source = "derived+explicit-corridor-override" if explicit_override else "derived"
        zones = []

        if corridor.start_node.node_type == NodeType.VERTIPORT:
            clearance_extent = self._clearance_distance(
                corridor, corridor.start_node.z, clearance, from_start=True
            )
            end = min(corridor.length, max(base_extent, clearance_extent))
            zones.append(TerminalZone(
                role="departure",
                node=corridor.start_node,
                start_dist=0.0,
                end_dist=end,
                clearance_altitude_m=clearance,
                source=source,
            ))

        if corridor.end_node.node_type == NodeType.VERTIPORT:
            clearance_extent = self._clearance_distance(
                corridor, corridor.end_node.z, clearance, from_start=False
            )
            start = max(0.0, corridor.length - max(base_extent, clearance_extent))
            zones.append(TerminalZone(
                role="arrival",
                node=corridor.end_node,
                start_dist=start,
                end_dist=corridor.length,
                clearance_altitude_m=clearance,
                source=source,
            ))
        return zones

    @staticmethod
    def _clearance_distance(corridor, reference_z, clearance_altitude_m, *, from_start):
        """Distance from one endpoint until the path clears its altitude band."""
        threshold = max(0.0, float(clearance_altitude_m))
        if threshold <= 0.0:
            return 0.0
        points = corridor.path_points if from_start else list(reversed(corridor.path_points))
        lengths = corridor.segment_lengths if from_start else list(reversed(corridor.segment_lengths))
        travelled = 0.0
        previous_delta = abs(float(points[0][2]) - float(reference_z))
        if previous_delta >= threshold:
            return 0.0
        for point, segment_length in zip(points[1:], lengths):
            delta = abs(float(point[2]) - float(reference_z))
            if delta >= threshold:
                span = delta - previous_delta
                ratio = 1.0 if span <= 1e-12 else (threshold - previous_delta) / span
                return min(corridor.length, travelled + max(0.0, min(1.0, ratio)) * segment_length)
            travelled += segment_length
            previous_delta = delta
        return corridor.length

    @staticmethod
    def _corridor_routing_weight(corridor):
        speed = getattr(corridor, "speed_mps", None)
        if speed is not None and float(speed) > 0.0:
            return float(corridor.length) / float(speed)
        return float(corridor.length)

    def _vehicle_allowed_edge_view(self, graph, vehicle_type=None):
        """Read-only view of *graph* keeping only vehicle-accessible edges.

        A lazy ``subgraph_view`` avoids copying the graph on every routing
        query; edge-data (weights) and vehicle-access changes are reflected
        automatically because the view shares the underlying data dicts.
        """
        if vehicle_type in {None, "", "all", "any"}:
            return graph
        normalized = normalize_vehicle_type(vehicle_type)

        def edge_allowed(u, v, key):
            corridor = graph[u][v][key].get("object")
            return corridor is None or corridor.allows_vehicle(normalized)

        return nx.subgraph_view(graph, filter_edge=edge_allowed)

    def _open_resource_edge_view(self, graph, current_time=None):
        """Read-only view of *graph* keeping only currently open resources."""

        def edge_open(u, v, key):
            corridor = graph[u][v][key].get("object")
            if corridor is not None and corridor.is_temporarily_closed(current_time):
                return False
            start = self.nodes.get(u)
            if start is not None and start.is_temporarily_closed(current_time):
                return False
            end = self.nodes.get(v)
            return end is None or not end.is_temporarily_closed(current_time)

        return nx.subgraph_view(graph, filter_edge=edge_open)

    def find_path(self, start_node, end_node, vehicle_type=None, current_time=None, avoid_closed=False):
        """
        Return a list of Node objects along the shortest travel-time path.
        """
        try:
            if avoid_closed and (
                start_node.is_temporarily_closed(current_time)
                or end_node.is_temporarily_closed(current_time)
            ):
                return None
            allowed_node_ids = {
                node_id
                for node_id, node in self.nodes.items()
                if node.node_type != NodeType.VERTIPORT
                or node_id in {start_node.node_id, end_node.node_id}
            }
            routing_graph = self.graph.subgraph(allowed_node_ids)
            routing_graph = self._vehicle_allowed_edge_view(routing_graph, vehicle_type)
            if avoid_closed:
                routing_graph = self._open_resource_edge_view(routing_graph, current_time)
            # On a MultiDiGraph, a string weight makes Dijkstra reduce every
            # parallel-edge bundle to its minimum-weight member, so the node
            # path already reflects the cheapest parallel corridor.
            path_ids = nx.shortest_path(
                routing_graph,
                source=start_node.node_id,
                target=end_node.node_id,
                weight="weight",
            )
            return [self.nodes[node_id] for node_id in path_ids]
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None

    def nodes_to_corridors(self, path_nodes):
        """
        Convert a node path into the corresponding ordered corridor list.

        Parallel corridors between the same node pair are separate edges of
        the routing MultiDiGraph. This reconstruction picks the CHEAPEST
        (minimum routing weight) parallel corridor for each hop — the same
        reduction ``find_path``'s shortest-path weighting applies, so the
        returned corridor sequence is consistent with the chosen node path.
        """
        if not path_nodes or len(path_nodes) < 2:
            return []

        path_corridors = []
        for i in range(len(path_nodes) - 1):
            u = path_nodes[i].node_id
            v = path_nodes[i + 1].node_id
            edge_bundle = self.graph.get_edge_data(u, v)
            candidates = [
                data
                for data in (edge_bundle or {}).values()
                if data.get("object") is not None
            ]
            if not candidates:
                return []
            cheapest = min(
                candidates, key=lambda data: data.get("weight", float("inf"))
            )
            path_corridors.append(cheapest["object"])
        return path_corridors

    @classmethod
    def load_osm(cls, filepath, context_osm_file=None):
        """Load the canonical 3-D OSM network representation."""
        if os.path.splitext(str(filepath))[1].lower() != ".osm":
            raise ValueError(
                f"Network files must use the canonical .osm format: {filepath}. "
                "Run scripts/migrate_legacy_network.py once for an older map."
            )
        if not os.path.isfile(filepath):
            # An installed wheel carries ``loft/`` only, so the repo-relative
            # default in ``DEFAULT_SIMULATION_CONFIG["input"]["network_file"]``
            # resolves to nothing and the caller gets here with a path built by
            # joining a config directory onto a repository path. A bare
            # FileNotFoundError naming that path tells the user nothing about
            # what to do, so say it.
            raise FileNotFoundError(
                f"Network file not found: {filepath}\n"
                "LOFT-Sim ships no scenario inside the installed package, so "
                "there is no network to fall back on. Point at one explicitly:\n"
                "  loft-sim run -c <scenario>/config/simulation_config.xml\n"
                "The shipped scenarios (example/scenarios/case_study and "
                "example/scenarios/default) live in the repository; clone it, or "
                "author a scenario with the Airspace Network Editor."
            )
        print(f"Loading network from {filepath}...")
        network, buildings, map_bounds = cls._load_osm_airspace(filepath, context_osm_file)
        print(f"Loaded {len(network.nodes)} nodes and {len(network.corridors)} corridors.")
        return network, buildings, map_bounds

    @classmethod
    def _load_osm_airspace(cls, filepath, context_osm_file=None):
        tree = ET.parse(filepath)
        root = tree.getroot()
        if root.tag != "osm":
            raise ValueError(
                f"Network file root must be <osm>, found <{root.tag}> in {filepath}"
            )

        # The retired route-relation type is rejected, not read. A relation
        # spelled type=route claims OpenStreetMap's public route relation type,
        # which means a real-world transport route and requires a route=<mode>
        # subtag; a UAM corridor sequence is not one. Accepting it silently
        # would keep shipping documents JOSM flags, so the load fails and names
        # the replacement.
        for index, rel_elem in enumerate(root.findall("relation")):
            if (
                cls._osm_tags(rel_elem).get("type")
                == LEGACY_ROUTE_RELATION_TYPE
            ):
                raise ValueError(
                    f"OSM relation #{index + 1} carries the retired route type "
                    f"'type={LEGACY_ROUTE_RELATION_TYPE}', which is "
                    "OpenStreetMap's public relation type for real-world "
                    "transport routes; author "
                    f"'type={ROUTE_RELATION_TYPE}' instead or run "
                    "scripts/migrate_legacy_network.py"
                )

        # Structural-id uniqueness. <nd ref> and route <member ref> resolve
        # against DOCUMENT-WIDE maps of node and way structural ids, so a
        # duplicate node or way id anywhere in the file — even on an element
        # the simulator never ingests, such as an editor infrastructure site
        # — makes reference resolution ambiguous. That is broken structure
        # and stays a hard error document-wide. Relation structural ids are
        # never a resolution target (relations cannot be members of anything
        # the loader reads), so duplicates among relations only matter for
        # ingested route relations.
        for element_kind in ("node", "way", "relation"):
            raw_id_ordinals = {}
            for index, element in enumerate(root.findall(element_kind)):
                if element_kind == "relation" and not cls._is_route_relation(
                    cls._osm_tags(element)
                ):
                    continue
                raw_id = str(element.get("id") or "").strip()
                previous_ordinal = raw_id_ordinals.get(raw_id) if raw_id else None
                if previous_ordinal is not None:
                    raise ValueError(
                        f"Duplicate OSM {element_kind} structural id on "
                        f"{element_kind} #{previous_ordinal} and {element_kind} #{index + 1}"
                    )
                if raw_id:
                    raw_id_ordinals[raw_id] = index + 1

        node_elements_by_id = {
            str(node.get("id")): node
            for node in root.findall("node")
            if node.get("id") not in {None, ""}
        }

        # Ingestion gate: a way is an airspace way iff it carries ANY of the
        # gate tags (way_type / corridor_id); everything else is silently
        # ignored context. See osm_schema.AIRSPACE_WAY_GATE_TAGS.
        corridor_way_refs = {}
        way_types_by_elem = {}
        used_node_ids = set()
        for index, way_elem in enumerate(root.findall("way")):
            tags = cls._osm_tags(way_elem)
            if not any(gate_tag in tags for gate_tag in AIRSPACE_WAY_GATE_TAGS):
                continue
            label = cls._semantic_element_label("way", tags, index)
            corridor_id = cls._require_semantic_id(
                tags,
                element_kind="way",
                label=label,
            )
            label = f"corridor {corridor_id!r}"
            way_types_by_elem[way_elem] = cls._resolve_way_type(tags, element=label)
            nd_elements = list(way_elem.findall("nd"))
            if len(nd_elements) < 2:
                raise ValueError(
                    f"OSM {label} must contain at least two authored nd refs"
                )
            refs = []
            for position, nd in enumerate(nd_elements):
                ref = str(nd.get("ref") or "").strip()
                if not ref:
                    raise ValueError(
                        f"OSM {label} waypoint #{position + 1} has no structural ref"
                    )
                refs.append(ref)
            missing_positions = [
                position + 1
                for position, ref in enumerate(refs)
                if ref not in node_elements_by_id
            ]
            if missing_positions:
                raise ValueError(
                    f"OSM {label} references missing node(s) at waypoint position(s) "
                    + ", ".join(str(position) for position in missing_positions)
                )
            corridor_way_refs[way_elem] = refs
            used_node_ids.update(refs)

        # A contingency landing site is an authored airspace-network element
        # even before a corridor interface exists.  Ingest only this explicit
        # standalone node type; unrelated editor/background nodes remain inert.
        standalone_node_ids = set()
        for index, node_elem in enumerate(root.findall("node")):
            tags = cls._osm_tags(node_elem)
            node_type = str(tags.get("node_type") or "").strip()
            if node_type not in STANDALONE_NETWORK_NODE_TYPES:
                continue
            raw_node_id = str(node_elem.get("id") or "").strip()
            if not raw_node_id:
                label = cls._semantic_element_label("node", tags, index)
                raise ValueError(f"OSM {label} has no structural id")
            standalone_node_ids.add(raw_node_id)
        ingested_node_ids = used_node_ids | standalone_node_ids

        # Validate ONLY the elements the simulator actually ingests: nodes
        # referenced by an airspace way, standalone contingency landing sites,
        # airspace ways, and route relations.
        # Non-ingested elements (editor infrastructure sites, background
        # geometry, foreign relations) are inert context: whatever ids or
        # tags they carry never reach the runtime and must not fail the load.
        def _ingested_elements(element_kind):
            for index, element in enumerate(root.findall(element_kind)):
                tags = cls._osm_tags(element)
                if element_kind == "node":
                    if str(element.get("id") or "") not in ingested_node_ids:
                        continue
                elif element_kind == "way":
                    if element not in corridor_way_refs:
                        continue
                else:
                    if not cls._is_route_relation(tags):
                        continue
                yield index, element, tags

        # Identity-tag shape and known-but-ignored tag warnings, over
        # ingested elements only. Genuinely unknown tags stay silent.
        for element_kind in ("node", "way", "relation"):
            for index, element, tags in _ingested_elements(element_kind):
                label = cls._semantic_element_label(element_kind, tags, index)
                cls._validate_identity_tag_shape(
                    element,
                    element_kind=element_kind,
                    label=label,
                )
                cls._warn_ignored_network_tags(
                    tags,
                    element=label,
                    element_kind=element_kind,
                )

        # Authored semantic ids of INGESTED elements share one uniqueness
        # namespace across kinds. A non-ingested element (for example an
        # editor infrastructure site) may reuse a value freely: it never
        # becomes a runtime identity.
        semantic_id_owners = {}
        for element_kind, id_tag in SEMANTIC_ID_TAG_BY_KIND.items():
            for _index, _element, tags in _ingested_elements(element_kind):
                semantic_id = str(tags.get(id_tag) or "").strip()
                if not semantic_id:
                    continue
                public_kind = {
                    "node": "node",
                    "way": "corridor",
                    "relation": "route",
                }[element_kind]
                previous_kind = semantic_id_owners.get(semantic_id)
                if previous_kind is not None:
                    raise ValueError(
                        f"Duplicate OSM semantic id {semantic_id!r}: used more than "
                        f"once across network elements ({previous_kind}, {public_kind})"
                    )
                semantic_id_owners[semantic_id] = public_kind

        node_ids_by_raw_ref = {}
        for index, node_elem in enumerate(root.findall("node")):
            raw_node_id = str(node_elem.get("id") or "")
            # Nodes with no corridor references are inert context unless they
            # explicitly declare the standalone contingency-site node type.
            if raw_node_id not in ingested_node_ids:
                continue
            tags = cls._osm_tags(node_elem)
            label = cls._semantic_element_label("node", tags, index)
            node_type = str(tags.get("node_type") or "").strip()
            if node_type and node_type not in CANONICAL_NODE_TYPES:
                raise ValueError(
                    f"OSM {label} has unsupported node_type "
                    f"{node_type!r}; run scripts/migrate_legacy_network.py"
                )
            node_id = cls._require_semantic_id(
                tags,
                element_kind="node",
                label=label,
            )
            node_ids_by_raw_ref[raw_node_id] = node_id
            label = f"node {node_id!r}"
            for coordinate in ("lat", "lon"):
                raw_value = node_elem.get(coordinate)
                if raw_value is None or not str(raw_value).strip():
                    raise ValueError(
                        f"OSM corridor {label} has no {coordinate}; explicit "
                        "latitude and longitude are required"
                    )
                try:
                    value = float(raw_value)
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        f"OSM corridor {label} has invalid {coordinate}={raw_value!r}"
                    ) from exc
                if not math.isfinite(value):
                    raise ValueError(
                        f"OSM corridor {label} has non-finite {coordinate}={raw_value!r}"
                    )

        projection = cls._projection_from_osm_root(root)
        map_bounds = projection.map_bounds()
        network = cls()
        network.projection = projection
        network.source_file = str(filepath)
        # Register nodes in OSM document order, NOT set-iteration order:
        # element registration order propagates into node/vertiport listings
        # and OD-pair ordering, and set iteration over string ids varies with
        # per-process hash randomization, making runs irreproducible across
        # processes for demand modes that sample from those listings.
        #
        # Nodes are registered under their SEMANTIC node_id. The raw OSM
        # element id exists only in this loader-local map used to resolve
        # <nd ref> and route relation members; it is discarded after loading.
        nodes_by_raw_ref = {}
        for node_elem in root.findall("node"):
            raw_node_id = str(node_elem.get("id") or "").strip()
            if raw_node_id not in ingested_node_ids:
                continue

            tags = cls._osm_tags(node_elem)
            node_id = node_ids_by_raw_ref[raw_node_id]
            node_label = f"node {node_id!r}"
            x, y = projection.to_xy(node_elem.get("lat"), node_elem.get("lon"))
            node_type = cls._osm_node_type(tags.get("node_type", "waypoint"))
            altitude = cls._osm_optional_measurement(
                tags,
                "altitude",
                element=node_label,
            )
            if altitude is None:
                raise ValueError(
                    f"OSM corridor {node_label} has no altitude. The Simulation Core "
                    "requires every corridor node, including vertiports, to provide an "
                    "explicit 3-D waypoint; run scripts/migrate_legacy_network.py once "
                    "for a 2-D map."
                )
            # Cosmetic/capacity node tags degrade gracefully: a malformed
            # value falls back to the built-in default with a warning instead
            # of failing the whole network load.
            pad_count = cls._osm_lenient_element_tag(
                cls._osm_optional_positive_integer,
                tags,
                "pad_count",
                element_label=node_label,
                default_note="the default pad_count=1",
            )
            smoothing_weight = cls._osm_lenient_element_tag(
                cls._osm_optional_float,
                tags,
                "smoothing_weight",
                element_label=node_label,
                default_note="the default smoothing_weight=1.0",
                positive=True,
            )
            smoothing_anchor = cls._osm_lenient_element_tag(
                cls._osm_optional_bool,
                tags,
                "smoothing_anchor",
                element_label=node_label,
                default_note="the default smoothing_anchor=false",
            )

            node = Node(
                node_id=node_id,
                x=x,
                y=y,
                node_type=node_type,
                z=altitude,
                access_controlled=node_type == NodeType.INTERSECTION,
                access_control_exempt=False,
                pad_count=pad_count,
                smoothing_weight=1.0 if smoothing_weight is None else smoothing_weight,
                smoothing_anchor=False if smoothing_anchor is None else smoothing_anchor,
            )
            network._register_node(node)
            nodes_by_raw_ref[raw_node_id] = node

        ref_use_counts = {}
        for way_elem in root.findall("way"):
            refs = corridor_way_refs.get(way_elem)
            if refs is None:
                continue
            for ref in refs:
                ref_use_counts[ref] = ref_use_counts.get(ref, 0) + 1

        # Derived split-segment ids must stay unique against every authored
        # semantic id in the document AND against ids derived earlier.
        taken_semantic_ids = set(semantic_id_owners)

        # Each raw way id maps to the ORDERED corridor segment list the way
        # materialized into (usually exactly one corridor; more after an
        # automatic split). Route relations expand members through this map.
        corridors_by_way = {}
        for index, way_elem in enumerate(root.findall("way")):
            refs = corridor_way_refs.get(way_elem)
            if refs is None:
                continue
            tags = cls._osm_tags(way_elem)

            raw_way_id = str(way_elem.get("id") or "")
            corridor_id = str(tags["corridor_id"]).strip()
            corridor_label = f"corridor {corridor_id!r}"
            way_type = way_types_by_elem[way_elem]
            # Absent/malformed nominal_speed leaves the corridor speed unset;
            # the ONE fallback is the vehicle cruise speed, applied downstream.
            speed_mps = cls._osm_lenient_element_tag(
                cls._osm_optional_measurement,
                tags,
                "nominal_speed",
                element_label=corridor_label,
                default_note="the vehicle cruise speed",
                positive=True,
            )
            geofencing_buffer = cls._osm_lenient_element_tag(
                cls._osm_optional_measurement,
                tags,
                "geofencing_buffer",
                element_label=corridor_label,
                default_note="the configured separation.geofencing_buffer",
                nonnegative=True,
            )
            segments = cls._materialize_required_splits(
                refs,
                nodes_by_raw_ref,
                ref_use_counts,
            )
            segment_ids = cls._derive_segment_corridor_ids(
                corridor_id,
                len(segments),
                taken_semantic_ids,
            )
            if len(segments) > 1:
                print(
                    f"Auto-split corridor {corridor_id!r} at "
                    f"{len(segments) - 1} interior boundary node(s) -> "
                    + ", ".join(segment_ids)
                )

            way_corridors = []
            for segment_refs, segment_id in zip(segments, segment_ids):
                route_points = [
                    {"kind": "node", "node_id": nodes_by_raw_ref[ref].node_id}
                    for ref in segment_refs
                ]
                corridor = Corridor(
                    corridor_id=segment_id,
                    start_node=nodes_by_raw_ref[segment_refs[0]],
                    end_node=nodes_by_raw_ref[segment_refs[-1]],
                    route_points=route_points,
                    node_lookup=network.nodes,
                    way_type=way_type,
                    speed_mps=speed_mps,
                    geofencing_buffer=geofencing_buffer,
                    vehicle_access=tags.get("vehicle_access"),
                )
                network._register_corridor(corridor)
                way_corridors.append(corridor)
            corridors_by_way[raw_way_id] = way_corridors

        cls._load_osm_routes(root, network, corridors_by_way)
        network.recompute_airspace_zones_from_settings()
        buildings = cls._load_osm_context_buildings(context_osm_file, projection)
        return network, buildings, map_bounds

    @classmethod
    def _load_osm_routes(cls, root, network, corridors_by_way):
        """Parse OSM route relations into Route objects.

        A route relation lists corridor ways as ordered members; each member
        way must continue where the previous one ends (head-to-tail in the
        way's nd direction), so the resolved corridor chain is consecutive.

        A member way that was auto-split at load time expands in place into
        its ordered corridor segments (authored nd order), so the resolved
        chain stays consecutive across the split boundaries.
        """
        for index, rel_elem in enumerate(root.findall("relation")):
            tags = cls._osm_tags(rel_elem)
            if not cls._is_route_relation(tags):
                continue
            generic_label = cls._semantic_element_label("relation", tags, index)
            route_id = cls._require_semantic_id(
                tags,
                element_kind="relation",
                label=generic_label,
            )
            label = f"route {route_id!r}"
            members = list(rel_elem.findall("member"))
            if not members:
                raise ValueError(f"OSM {label} has no corridor members")
            member_way_refs = []
            for position, member in enumerate(members):
                member_type = str(member.get("type") or "").strip()
                member_ref = str(member.get("ref") or "").strip()
                if member_type != "way" or not member_ref:
                    raise ValueError(
                        f"OSM {label} member #{position + 1} must reference "
                        "a corridor way"
                    )
                member_way_refs.append(member_ref)

            corridors = []
            missing_positions = [
                position + 1
                for position, raw_ref in enumerate(member_way_refs)
                if raw_ref not in corridors_by_way
            ]
            if missing_positions:
                raise ValueError(
                    f"OSM {label} references missing or non-corridor member(s) at "
                    "position(s) "
                    + ", ".join(str(position) for position in missing_positions)
                )
            for raw_ref in member_way_refs:
                corridors.extend(corridors_by_way[raw_ref])

            connected = all(
                upstream.end_node is downstream.start_node
                for upstream, downstream in zip(corridors, corridors[1:])
            )
            if not corridors or not connected:
                raise ValueError(
                    f"OSM {label} is not a consecutive corridor chain; "
                    "each member way must start where the previous one ends"
                )

            route_node_ids = []
            for corridor in corridors:
                node_ids = [
                    str(point["node_id"])
                    for point in corridor.route_points
                    if point.get("kind") == "node"
                ]
                if route_node_ids and node_ids and route_node_ids[-1] == node_ids[0]:
                    node_ids = node_ids[1:]
                route_node_ids.extend(node_ids)
            interior_vertiports = [
                node_id
                for node_id in route_node_ids[1:-1]
                if network.nodes[node_id].node_type == NodeType.VERTIPORT
            ]
            if interior_vertiports:
                raise ValueError(
                    f"OSM {label} contains interior vertiport stop(s) "
                    f"{interior_vertiports}; multi-stop itineraries are not "
                    "supported yet: split the itinerary into separate route "
                    "legs (landing at intermediate vertiports is a planned "
                    "feature)"
                )

            route = Route(route_id=route_id, corridors=corridors)
            network._register_route(route)

    @classmethod
    def _projection_from_osm_root(cls, root):
        # One shared projection with the telemetry registry; see
        # loft/core/projection.py for why the frame is anchored to the
        # network's node extent rather than to the <bounds> display extent.
        return projection_from_osm_root(root)

    @staticmethod
    def _osm_tags(elem):
        return {
            tag.get("k"): tag.get("v", "")
            for tag in elem.findall("tag")
            if tag.get("k")
        }

    @staticmethod
    def _semantic_element_label(element_kind, tags, index):
        id_tag = SEMANTIC_ID_TAG_BY_KIND[element_kind]
        semantic_id = str(tags.get(id_tag) or "").strip()
        public_kind = {"node": "node", "way": "corridor", "relation": "route"}[
            element_kind
        ]
        if semantic_id and not is_legacy_raw_derived_semantic_id(semantic_id):
            return f"{public_kind} {semantic_id!r}"
        return f"{public_kind} #{index + 1}"

    @staticmethod
    def _require_semantic_id(tags, *, element_kind, label):
        id_tag = SEMANTIC_ID_TAG_BY_KIND[element_kind]
        semantic_id = str(tags.get(id_tag) or "").strip()
        if not semantic_id:
            raise ValueError(
                f"OSM {label} is missing required semantic {id_tag}; "
                "run Editor Enrich or scripts/migrate_legacy_network.py"
            )
        if is_legacy_raw_derived_semantic_id(semantic_id):
            raise ValueError(
                f"OSM {label} uses a legacy raw-derived {id_tag}; assign a stable "
                "semantic ID or run scripts/migrate_legacy_network.py"
            )
        return semantic_id

    @staticmethod
    def _validate_identity_tag_shape(element, *, element_kind, label):
        expected = SEMANTIC_ID_TAG_BY_KIND[element_kind]
        identity_keys = [
            str(tag.get("k") or "")
            for tag in element.findall("tag")
            if str(tag.get("k") or "") in SEMANTIC_ID_TAGS
        ]
        misplaced = sorted({key for key in identity_keys if key != expected})
        if misplaced:
            raise ValueError(
                f"OSM {label} carries identity tag(s) for another element kind: "
                f"{misplaced}; expected only {expected}"
            )
        if identity_keys.count(expected) > 1:
            raise ValueError(f"OSM {label} carries duplicate {expected} tags")
        value = next(
            (
                str(tag.get("v") or "").strip()
                for tag in element.findall("tag")
                if str(tag.get("k") or "") == expected
            ),
            "",
        )
        if value and is_legacy_raw_derived_semantic_id(value):
            raise ValueError(
                f"OSM {label} uses a legacy raw-derived {expected}; assign a stable "
                "semantic ID or run scripts/migrate_legacy_network.py"
            )

    @staticmethod
    def _is_route_relation(tags):
        return tags.get("type") == ROUTE_RELATION_TYPE

    @staticmethod
    def _resolve_way_type(tags, *, element):
        """Resolve the canonical way_type of an ingested airspace way.

        - explicit canonical ``way_type``: taken as authored
        - unknown ``way_type`` value: one warning, treated as ``corridor``
        - absent ``way_type``: ``corridor``

        The structural class is authored, never derived from a label; every
        shipped network authors ``way_type`` explicitly.
        """
        raw_way_type = str(tags.get("way_type") or "").strip()
        if raw_way_type and raw_way_type not in CANONICAL_WAY_TYPES:
            print(
                f"Warning: OSM {element} has unknown way_type {raw_way_type!r}; "
                "treated as 'corridor'"
            )
            return "corridor"
        return raw_way_type or "corridor"

    @staticmethod
    def _warn_ignored_network_tags(tags, *, element, element_kind):
        """Warn once per element about known-but-ignored tags.

        These tag spellings are registered non-network input (strategy rules,
        retired geometry flags, legacy static aliases, retired network tags,
        the retired shared-ID tag). Their values are IGNORED — never honored —
        and loading continues; scripts/migrate_legacy_network.py
        renames/relocates/drops them. Genuinely unknown tags are silently
        ignored without any warning.
        """
        (
            strategy_tags,
            geometry_tags,
            static_alias_tags,
            retired_tags,
            legacy_id_target,
        ) = forbidden_network_tags(
            tags,
            element_kind=element_kind,
        )
        if (
            not strategy_tags
            and not geometry_tags
            and not static_alias_tags
            and not retired_tags
            and legacy_id_target is None
        ):
            return
        altitude_tags = sorted(set(geometry_tags) & WAY_ALTITUDE_TAGS)
        legacy_geometry_tags = sorted(set(geometry_tags) - WAY_ALTITUDE_TAGS)
        details = []
        if strategy_tags:
            details.append(
                f"operation-strategy tag(s) {strategy_tags} are ignored; "
                "they belong in operation_strategy.xml"
            )
        if altitude_tags:
            details.append(
                f"way-level altitude tag(s) {altitude_tags} are ignored; "
                "altitude lives on the way's nodes"
            )
        if legacy_geometry_tags:
            details.append(
                f"legacy geometry flag(s) {legacy_geometry_tags} are ignored; "
                "the authored 3-D node waypoints define the geometry"
            )
        if static_alias_tags:
            renames = ", ".join(
                f"{tag} -> {LEGACY_STATIC_TAG_ALIASES[tag]}"
                for tag in static_alias_tags
            )
            details.append(
                f"legacy static tag alias(es) are ignored; the canonical "
                f"spelling is {renames}"
            )
        if retired_tags:
            details.append(
                f"retired network tag(s) {retired_tags} are ignored; the "
                "runtime never reads them"
            )
        if legacy_id_target is not None:
            details.append(
                f"legacy object_id tag is ignored; the semantic "
                f"{legacy_id_target} is authoritative"
            )
        print(
            f"Warning: OSM {element}: "
            + "; ".join(details)
            + ". Run scripts/migrate_legacy_network.py to rename/relocate them."
        )

    @staticmethod
    def _osm_node_type(value):
        normalized = str(value or "waypoint").strip()
        if normalized == "vertiport":
            return NodeType.VERTIPORT
        if normalized == "intersection":
            return NodeType.INTERSECTION
        if normalized == "diverging_point":
            return NodeType.DIVERGING_POINT
        if normalized == "contingency_landing_site":
            return NodeType.CONTINGENCY_LANDING_SITE
        if normalized == "waypoint":
            return NodeType.WAYPOINT
        raise ValueError(f"Unsupported canonical node_type: {normalized!r}")

    @classmethod
    def _osm_optional_measurement(
        cls,
        tags,
        key,
        *,
        element,
        positive=False,
        nonnegative=False,
    ):
        raw_value = tags.get(key)
        if raw_value is None or not str(raw_value).strip():
            return None
        value = parse_measurement_m(raw_value)
        if value is None:
            raise ValueError(
                f"OSM {element} has invalid {key}={raw_value!r}; expected a complete "
                "finite number with an optional m/ft unit"
            )
        if positive and value <= 0.0:
            raise ValueError(f"OSM {element} requires {key} > 0, got {raw_value!r}")
        if nonnegative and value < 0.0:
            raise ValueError(f"OSM {element} requires {key} >= 0, got {raw_value!r}")
        return value

    @staticmethod
    def _osm_optional_positive_integer(tags, key, *, element):
        raw_value = tags.get(key)
        if raw_value is None or not str(raw_value).strip():
            return None
        value = parse_positive_integer(raw_value)
        if value is None:
            raise ValueError(
                f"OSM {element} requires {key} to be a positive integer, got {raw_value!r}"
            )
        return value

    @staticmethod
    def _osm_optional_float(tags, key, *, element, positive=False):
        raw_value = tags.get(key)
        if raw_value is None or not str(raw_value).strip():
            return None
        value = parse_finite_float(raw_value)
        if value is None:
            raise ValueError(
                f"OSM {element} has invalid {key}={raw_value!r}; expected a complete finite number"
            )
        if positive and value <= 0.0:
            raise ValueError(f"OSM {element} requires {key} > 0, got {raw_value!r}")
        return value

    @staticmethod
    def _osm_optional_bool(tags, key, *, element):
        raw_value = tags.get(key)
        if raw_value is None or not str(raw_value).strip():
            return None
        value = parse_canonical_bool(raw_value)
        if value is None:
            raise ValueError(
                f"OSM {element} requires {key} to be exactly 'true' or 'false', "
                f"got {raw_value!r}"
            )
        return value

    @staticmethod
    def _materialize_required_splits(refs, nodes_by_raw_ref, ref_use_counts):
        """Split one corridor way's nd-ref list at interior topology boundaries.

        Every corridor must be an independent element whose boundary nodes
        carry the network semantics (access control, terminal zones, route
        branching). An interior node that is shared with another corridor
        way, access-controlled, a diverging point, or a vertiport is such a
        boundary, so the way is split there: the node becomes the end node of
        one segment and the start node of the next. Returns the ordered list
        of ref-list segments (a single segment when no split is required) —
        the same canonicalization the editor's Enrich action and
        scripts/migrate_legacy_network.py perform ahead of time.
        """
        segments = []
        current = [refs[0]]
        for ref in refs[1:-1]:
            current.append(ref)
            node = nodes_by_raw_ref.get(ref)
            is_boundary = ref_use_counts.get(ref, 0) > 1 or (
                node is not None
                and (
                    node.requires_access_control()
                    or node.node_type == NodeType.DIVERGING_POINT
                    or node.node_type == NodeType.VERTIPORT
                )
            )
            if is_boundary:
                segments.append(current)
                current = [ref]
        current.append(refs[-1])
        segments.append(current)
        return segments

    @staticmethod
    def _derive_segment_corridor_ids(parent_corridor_id, count, taken_semantic_ids):
        """Assign semantic corridor ids to the ordered segments of one way.

        The first segment keeps the authored corridor_id; every later segment
        receives a derived ``{parent}__s{n}`` id (n starting at 2). A derived
        id is checked against every semantic id already claimed in the
        document (and previously derived ids) and against the legacy
        raw-derived spelling registry; the suffix counter keeps incrementing
        until the id is unique and canonical.
        """
        segment_ids = [parent_corridor_id]
        suffix = 2
        for _ in range(count - 1):
            while True:
                candidate = f"{parent_corridor_id}__s{suffix}"
                suffix += 1
                if (
                    candidate not in taken_semantic_ids
                    and not is_legacy_raw_derived_semantic_id(candidate)
                ):
                    break
            taken_semantic_ids.add(candidate)
            segment_ids.append(candidate)
        return segment_ids

    @classmethod
    def _osm_lenient_element_tag(
        cls,
        parse_method,
        tags,
        key,
        *,
        element_label,
        default_note,
        **parse_kwargs,
    ):
        """Parse an optional element tag, warning and defaulting when malformed.

        Absent (or empty) tags return ``None`` SILENTLY; only a present but
        malformed value produces one warning before falling back.
        """
        try:
            return parse_method(tags, key, element=element_label, **parse_kwargs)
        except ValueError:
            print(
                f"Warning: OSM {element_label} has invalid {key}={tags.get(key)!r}; "
                f"ignoring it and using {default_note}"
            )
            return None

    @classmethod
    def _load_osm_context_buildings(cls, context_file, projection):
        """Load buildings from an explicitly configured OSM base-map file."""
        if not context_file or not os.path.isfile(context_file):
            return []

        try:
            tree = ET.parse(context_file)
        except ET.ParseError:
            return []

        root = tree.getroot()
        node_xy = {}
        for node_elem in root.findall("node"):
            node_id = node_elem.get("id")
            if not node_id:
                continue
            node_xy[node_id] = projection.to_xy(node_elem.get("lat", "0.0"), node_elem.get("lon", "0.0"))

        buildings = []
        for way_elem in root.findall("way"):
            tags = cls._osm_tags(way_elem)
            if "building" not in tags and "building:part" not in tags:
                continue
            refs = [nd.get("ref") for nd in way_elem.findall("nd") if nd.get("ref") in node_xy]
            if len(refs) < 4 or refs[0] != refs[-1]:
                continue

            polygon = [node_xy[ref] for ref in refs]
            height = cls._osm_building_height(tags)
            try:
                buildings.append(Building.from_dict({"polygon": polygon, "height": height}))
            except Exception:
                continue

        return buildings

    @classmethod
    def _osm_building_height(cls, tags):
        height = cls._measurement_to_m(tags.get("height"), None)
        if height is not None and height > 0.0:
            return height

        levels = cls._optional_float(tags.get("building:levels"))
        roof_levels = cls._optional_float(tags.get("roof:levels")) or 0.0
        if levels is not None and levels > 0.0:
            return (levels + roof_levels) * 3.0
        return settings.active.map_context.default_building_height

    @classmethod
    def _measurement_to_m(cls, value, default=None):
        if value is None:
            return default
        if not str(value).strip():
            return default
        parsed = parse_measurement_m(value)
        return default if parsed is None else parsed

    @staticmethod
    def _optional_float(value):
        return parse_finite_float(value)
