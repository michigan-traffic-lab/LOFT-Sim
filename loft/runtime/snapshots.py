"""Read-only, JSON-compatible ACI views of the active runtime."""

from __future__ import annotations

from copy import deepcopy
import math

from loft.config import settings
from loft.config.operation_strategy import TACTICAL_RULE_RESOLUTION
from loft.core.infrastructure import NodeType
from loft.safety.saturation import saturation_registry


def build_simulation_snapshot(sim) -> dict:
    """Return the coherent read model consumed by all public ACI domains."""

    vehicles = [build_vehicle_snapshot(sim, vehicle) for vehicle in getattr(sim, "drones", [])]
    corridors = [build_corridor_snapshot(sim, corridor) for corridor in sim.network.corridors.values()]
    nodes = [build_node_snapshot(sim, node) for node in sim.network.nodes.values()]
    netops = getattr(sim, "netops", None)
    return {
        "time": float(sim.time),
        "begin_time": float(getattr(sim, "simulation_begin_s", 0.0)),
        "end_time": float(getattr(sim, "simulation_end_s", 0.0)),
        "statistics": collect_simulation_metrics(sim),
        "resolved_configuration": deepcopy(getattr(sim, "resolved_configuration", {})),
        "requests": (
            sim.request_ledger.snapshots() if getattr(sim, "request_ledger", None) is not None else []
        ),
        "vehicles": vehicles,
        "corridors": corridors,
        "nodes": nodes,
        "element_states": deepcopy(netops.element_states) if netops is not None else {},
        # Every configured quantity that a floor, ceiling, fallback, overflow
        # bin or integer quantization silently altered during this run,
        # aggregated by channel.  Empty means nothing saturated.
        "saturation": saturation_registry().records(),
        "decision_history": (
            [deepcopy(dict(vars(decision))) for decision in netops.policy_manager.decision_log]
            if netops is not None
            else []
        ),
    }


def collect_simulation_metrics(sim) -> dict:
    """Small online statistics set; detailed analysis remains output-file based."""

    pending = (
        len(sim.request_get_pending_ids())
        if callable(getattr(sim, "request_get_pending_ids", None))
        else 0
    )
    metrics = {
        "active_vehicles": len(getattr(sim, "drones", [])),
        "spawned_vehicles": int(getattr(sim, "drone_counter", 0)),
        "completed_vehicles": int(getattr(sim, "completed_count", 0)),
        "requests": int(getattr(sim, "requested_count", 0)),
        "planned_requests": int(getattr(sim, "planned_count", 0)),
        "rejected_requests": int(getattr(sim, "rejected_request_count", 0)),
        "pending_requests": pending,
        "priority_requests": int(getattr(sim, "priority_requested_count", 0)),
        "priority_planned": int(getattr(sim, "priority_planned_count", 0)),
        "aci_interventions": len(getattr(sim, "intervention_log", [])),
        "strategy_id": str(getattr(sim, "strategy_id", "") or ""),
        "strategic_model": str(getattr(sim, "strategic_model", "") or ""),
    }
    controller = getattr(sim, "capacity_departure_controller", None)
    if controller is not None:
        metrics.update(controller.get_metrics())
    dcb = getattr(sim, "dcb_controller", None)
    if dcb is not None:
        metrics.update(dcb.get_metrics())
    return metrics


def build_vehicle_snapshot(sim, vehicle) -> dict:
    state = vehicle.dynamics.true_state
    corridor = _current_corridor(vehicle)
    next_corridor = _next_corridor(vehicle)
    route = list(getattr(vehicle, "path_corridors", []) or [])
    route_index = int(getattr(vehicle, "current_corridor_idx", -1))
    remaining_distance = _remaining_distance(vehicle, corridor, route_index)
    baseline_speed = _baseline_speed(vehicle, corridor, route_index)
    corridor_speed = float(getattr(corridor, "speed_mps", 0.0) or baseline_speed)
    allowed_speed = _allowed_speed(vehicle, corridor_speed)
    target_speed = _target_speed(vehicle, allowed_speed, sim.time)
    requested_target_speed = _requested_target_speed(vehicle, sim.time)
    leader, follower = _adjacent_vehicles(vehicle, corridor)
    leader_gap = _space_gap(vehicle, leader) if leader is not None else None
    requested_departure = None
    request_id = str(getattr(vehicle, "request_id", "") or "")
    if request_id and getattr(sim, "request_ledger", None) is not None:
        try:
            requested_departure = sim.request_ledger.require(request_id).requested_departure_time_s
        except ValueError:
            requested_departure = None
    actual_departure = getattr(vehicle, "depart_time", None)
    effective_hold_active, effective_hold_reason = _effective_hold(vehicle)
    departure_delay = (
        max(0.0, float(actual_departure) - float(requested_departure))
        if actual_departure is not None and requested_departure is not None
        else 0.0
    )
    return {
        "id": str(vehicle.drone_id),
        "request_id": request_id,
        "vehicle_type": str(getattr(vehicle, "vehicle_type", "")),
        "state": str(getattr(vehicle, "state", "")),
        "flight_phase": str(getattr(vehicle, "_actual_flight_phase", "cruise")),
        "position": [float(state.x), float(state.y), float(state.z)],
        "velocity": [float(state.vx), float(state.vy), float(state.vz)],
        "speed": float(getattr(state, "speed", 0.0)),
        "vertical_speed": float(getattr(state, "vz", 0.0)),
        "acceleration": float(getattr(state, "accel", 0.0)),
        "heading": float(getattr(state, "heading", 0.0)),
        "current_corridor_id": str(getattr(corridor, "corridor_id", "")),
        "next_corridor_id": str(getattr(next_corridor, "corridor_id", "")),
        "distance_on_element": float(getattr(state, "dist_on_path", 0.0)),
        "route": [str(c.corridor_id) for c in route],
        "route_index": route_index,
        "route_valid": _route_is_valid(route),
        "route_id": str(getattr(vehicle, "route_id", "")),
        "origin": _public_node_id(vehicle.start_node),
        "destination": _public_node_id(vehicle.end_node),
        "remaining_distance": remaining_distance,
        "requested_departure_time": requested_departure,
        "actual_departure_time": actual_departure,
        "departure_delay": departure_delay,
        "eta": _estimated_arrival_time(sim, vehicle, corridor, route_index),
        "leader_id": str(getattr(leader, "drone_id", "")),
        "follower_id": str(getattr(follower, "drone_id", "")),
        "time_headway": (
            leader_gap / max(float(getattr(state, "along_path_speed", 0.0)), 0.1)
            if leader_gap is not None
            else None
        ),
        "space_headway": leader_gap,
        "allowed_speed": allowed_speed,
        "target_speed": target_speed,
        "requested_target_speed": requested_target_speed,
        "baseline_speed": baseline_speed,
        "control_source": _vehicle_control_source(sim, vehicle),
        "aci_hold_active": bool(getattr(vehicle, "aci_hold_active", False)),
        "aci_hold_reason": str(getattr(vehicle, "aci_hold_reason", "")),
        "effective_hold_active": effective_hold_active,
        "effective_hold_reason": effective_hold_reason,
        "is_tactical_hold": bool(getattr(vehicle, "is_tactical_hold", False)),
        # The tactical constraint currently shaping the vehicle's speed, held
        # or not (e.g. "approaching node J closed" while still decelerating).
        "hold_reason": _effective_hold_reason(vehicle),
        "stopped": _stopped(state, effective_hold_active),
        "waiting_time": float(getattr(vehicle, "total_waiting_time_s", 0.0)),
        "energy_consumed": float(getattr(vehicle, "energy_consumed", 0.0)),
        "soc": float(getattr(vehicle, "soc", 0.0)),
        "current_power": float(getattr(vehicle, "current_power", 0.0)),
        "priority_class": str(getattr(vehicle, "priority_class", "")),
        "priority_rank": int(getattr(vehicle, "priority_rank", 0)),
    }


def build_corridor_snapshot(sim, corridor) -> dict:
    monitored = (
        getattr(getattr(sim, "netops", None), "element_states", {})
        .get("corridors", {})
        .get(corridor.corridor_id, {})
    )
    active = list(getattr(corridor, "active_drones", []))
    length_km = max(float(getattr(corridor, "length", 0.0)) / 1000.0, 1e-9)
    speed = _nullable_float(getattr(corridor, "speed_mps", None))
    headway = _nullable_float(getattr(corridor, "min_headway", None))
    derived_capacity = (
        3600.0 * speed / headway if speed is not None and headway not in {None, 0.0} else None
    )
    public_id = _public_element_id(corridor)
    override = getattr(sim, "_aci_overrides", {}).get("corridor", {}).get(public_id, {})
    tactical_rule, tactical_rule_source = _effective_tactical_rule(
        sim,
        element=corridor,
        domain="corridor",
        override=override,
    )
    capacity, capacity_source = _effective_corridor_capacity(
        sim,
        corridor,
        derived_capacity,
        override,
    )
    closed = bool(corridor.is_temporarily_closed(sim.time))
    closure_reason = str(getattr(corridor, "closure_reason", ""))
    control_sources = {
        "closure": (
            "aci"
            if "closure_state" in override
            else ("internal" if closed or closure_reason else "default")
        ),
        "speed_limit": (
            "aci" if "speed_limit" in override else "network_representation"
        ),
        "capacity": capacity_source,
        "tactical_rule": tactical_rule_source,
    }
    return {
        "id": public_id,
        "from": _public_node_id(corridor.start_node),
        "to": _public_node_id(corridor.end_node),
        "start_node": _public_node_id(corridor.start_node),
        "end_node": _public_node_id(corridor.end_node),
        # The read model deliberately carries no corridor label field: the
        # retired corridor_type never reached it, because an ACI client that
        # branched on an inert label would be branching on nothing.
        "length": float(getattr(corridor, "length", 0.0)),
        "path_points": [
            [float(point[0]), float(point[1]), float(point[2])]
            for point in getattr(corridor, "path_points", [])
        ],
        "shape_3d": [
            [float(point[0]), float(point[1]), float(point[2])]
            for point in getattr(corridor, "path_points", [])
        ],
        "active_vehicles": [str(vehicle.drone_id) for vehicle in active],
        # Occupancy and density are counted live, like active_vehicles and
        # corridor_output. The element state monitor refreshes only every
        # monitoring interval, so its occupancy lagged the vehicle list by up
        # to one interval. Flow is inherently windowed and stays monitored.
        "occupancy": len(active),
        "density_veh_per_km": len(active) / length_km,
        "flow_veh_per_hour": float(monitored.get("entry_flow_per_hour", 0.0)),
        "speed_limit": speed,
        "speed_limit_source": control_sources["speed_limit"],
        "effective_restriction": deepcopy(override),
        "capacity_veh_per_hour": capacity,
        "capacity_source": control_sources["capacity"],
        "capacity_consumed": _capacity_consumed(sim),
        "closed": closed,
        "closed_until": _reported_closed_until(corridor, override),
        "closure_reason": _reported_closure_reason(corridor, override),
        "closure_source": control_sources["closure"],
        "tactical_rule": tactical_rule,
        "tactical_rule_source": control_sources["tactical_rule"],
        "control_sources": control_sources,
        "control_source": _aggregate_control_source(control_sources),
    }


def build_node_snapshot(sim, node) -> dict:
    is_vertiport = node.node_type == NodeType.VERTIPORT
    is_junction = not is_vertiport and node.requires_access_control()
    element_kind = "vertiport" if is_vertiport else ("junction" if is_junction else "waypoint")
    domain = "vertiport" if is_vertiport else ("junction" if is_junction else "")
    override = (
        getattr(sim, "_aci_overrides", {}).get(domain, {}).get(_public_node_id(node), {})
        if domain
        else {}
    )
    tactical_rule, tactical_rule_source = _effective_tactical_rule(
        sim,
        element=node,
        domain=domain,
        override=override,
    ) if domain else ("", "default")
    incoming = [
        corridor for corridor in sim.network.corridors.values() if corridor.end_node is node
    ]
    outgoing = [
        corridor for corridor in sim.network.corridors.values() if corridor.start_node is node
    ]
    closed = bool(node.is_temporarily_closed(sim.time))
    closure_reason = str(getattr(node, "closure_reason", ""))
    control_sources = {
        "closure": (
            "aci"
            if "closure_state" in override
            else ("internal" if closed or closure_reason else "default")
        ),
        "tactical_rule": tactical_rule_source,
    }
    if is_vertiport:
        control_sources["pad_capacity"] = (
            "aci" if "pad_capacity" in override else "network_representation"
        )
    common = {
        "id": _public_node_id(node),
        "element_kind": element_kind,
        "node_type": getattr(node.node_type, "name", str(node.node_type)).lower(),
        "position": [float(node.x), float(node.y), float(node.z)],
        "incoming_corridor_ids": [str(c.corridor_id) for c in incoming],
        "outgoing_corridor_ids": [str(c.corridor_id) for c in outgoing],
        "closed": closed,
        "closed_until": _reported_closed_until(node, override),
        "closure_reason": _reported_closure_reason(node, override),
        "closure_source": control_sources["closure"],
        "tactical_rule": tactical_rule,
        "tactical_rule_source": control_sources["tactical_rule"],
        "control_sources": control_sources,
        "control_source": _aggregate_control_source(control_sources),
    }
    if is_vertiport:
        queue = list(getattr(node, "vertiport_queue", []))
        slots = list(getattr(node, "vertiport_slots", []))
        common.update(
            {
                "pad_capacity": int(getattr(node, "pad_count", 0) or 0),
                "pad_capacity_source": control_sources["pad_capacity"],
                "occupied_pads": len(slots),
                "arrival_queue": [
                    str(vehicle.drone_id)
                    for vehicle in queue
                    if getattr(vehicle, "end_node", None) is node
                ],
                "departure_queue": [
                    str(vehicle.drone_id)
                    for vehicle in queue
                    if getattr(vehicle, "start_node", None) is node
                ],
                "reservations": _vertiport_reservations(sim, node),
                "available_slots": max(0, int(getattr(node, "pad_count", 0) or 0) - len(slots)),
                "terminal_zones": _terminal_zones(sim, node),
            }
        )
    elif is_junction:
        queue = list(getattr(node, "queue", []))
        occupier = getattr(node, "occupier", None)
        common.update(
            {
                "active_vehicles": (
                    [str(getattr(occupier, "drone_id", ""))] if occupier is not None else []
                ),
                "queue": [str(getattr(vehicle, "drone_id", "")) for vehicle in queue],
                "occupancy": bool(occupier is not None),
            }
        )
    return common


def _vertiport_reservations(sim, node) -> list[dict]:
    resource_id = f"vertiport:{_public_node_id(node)}:pads"
    rows = []
    for flight in getattr(sim, "_scheduled_flights", []) or []:
        request_id = str(getattr(flight, "request_id", "") or "")
        if request_id and getattr(sim, "request_ledger", None) is not None:
            try:
                record = sim.request_ledger.require(request_id)
            except ValueError:
                record = None
            if record is not None and record.status in {"DECLINED", "CANCELLED", "COMPLETED"}:
                continue
            vehicle_id = record.vehicle_id if record is not None else ""
        else:
            vehicle_id = ""
        for reservation in getattr(flight, "reservations", []) or []:
            if str(reservation.get("resource", "")) != resource_id:
                continue
            if float(reservation.get("protected_end_s", 0.0)) < float(sim.time) - 1e-9:
                continue
            rows.append(
                {
                    "request_id": request_id,
                    "vehicle_id": vehicle_id,
                    "resource_id": resource_id,
                    "role": str(reservation.get("terminal_role", "") or ""),
                    "start": float(reservation.get("start_s", 0.0)),
                    "end": float(reservation.get("end_s", 0.0)),
                    "protected_start": float(reservation.get("protected_start_s", 0.0)),
                    "protected_end": float(reservation.get("protected_end_s", 0.0)),
                }
            )
    return rows


def _terminal_zones(sim, node) -> list[dict]:
    zones = []
    for corridor in sim.network.corridors.values():
        for zone in getattr(corridor, "terminal_zones", ()) or ():
            if getattr(zone, "node", None) is node:
                zones.append(
                    {
                        "corridor_id": str(corridor.corridor_id),
                        "role": str(getattr(zone, "role", "")),
                        "start_distance": float(getattr(zone, "start_dist", 0.0)),
                        "end_distance": float(getattr(zone, "end_dist", 0.0)),
                    }
                )
    return zones


def _current_corridor(vehicle):
    route = list(getattr(vehicle, "path_corridors", []) or [])
    index = int(getattr(vehicle, "current_corridor_idx", -1))
    return route[index] if 0 <= index < len(route) else None


def _next_corridor(vehicle):
    route = list(getattr(vehicle, "path_corridors", []) or [])
    index = int(getattr(vehicle, "current_corridor_idx", -1)) + 1
    return route[index] if 0 <= index < len(route) else None


def _remaining_distance(vehicle, corridor, route_index: int) -> float:
    route = list(getattr(vehicle, "path_corridors", []) or [])
    if corridor is None:
        return sum(float(getattr(item, "length", 0.0)) for item in route)
    current_remaining = max(
        0.0,
        float(getattr(corridor, "length", 0.0))
        - float(getattr(vehicle.dynamics.true_state, "dist_on_path", 0.0)),
    )
    return current_remaining + sum(
        float(getattr(item, "length", 0.0)) for item in route[route_index + 1 :]
    )


def _estimated_arrival_time(sim, vehicle, corridor, route_index: int) -> float:
    """Arrival estimate from the vehicle's own planned speed profile.

    The remaining part of the current corridor is charged at the profile's
    remaining share of that corridor's planned duration, and every later
    corridor at its full planned duration. Dividing the whole remaining
    distance by one speed (the old estimate) charged the slow climb-out speed
    for the entire trip at departure and the cruise speed for the slow
    landing segment mid-route: errors of several minutes either way.

    A vehicle still at its origin is charged from its scheduled start time.
    Tactical holds and ACI speed commands are not forecast; the estimate is
    the planned free-flow arrival from the current position.
    """
    from loft.netops.travel_time import corridor_traversal_s, remaining_traversal_s

    now = float(sim.time)
    route = list(getattr(vehicle, "path_corridors", []) or [])
    profile = list(getattr(vehicle, "speed_profile", []) or [])
    default_speed = float(settings.active.vehicle.cruise_speed)

    def row_for(index, item):
        if 0 <= index < len(profile):
            row = profile[index]
            if str(row.get("corridor_id", "")) == str(getattr(item, "corridor_id", "")):
                return row
        corridor_id = str(getattr(item, "corridor_id", ""))
        return next(
            (row for row in profile if str(row.get("corridor_id", "")) == corridor_id),
            None,
        )

    if corridor is None:
        start = getattr(vehicle, "start_time", None)
        start_s = max(now, float(start)) if start is not None else now
        return start_s + sum(
            corridor_traversal_s(item, row_for(index, item), default_speed)
            for index, item in enumerate(route)
        )
    distance = float(getattr(vehicle.dynamics.true_state, "dist_on_path", 0.0))
    remaining_s = remaining_traversal_s(
        corridor, row_for(route_index, corridor), distance, default_speed
    )
    remaining_s += sum(
        corridor_traversal_s(item, row_for(index, item), default_speed)
        for index, item in enumerate(route)
        if index > route_index
    )
    return now + remaining_s


def _baseline_speed(vehicle, corridor, route_index: int) -> float:
    profile = list(getattr(vehicle, "speed_profile", []) or [])
    if 0 <= route_index < len(profile):
        value = profile[route_index].get("max_speed_mps")
        if value not in {None, ""}:
            return max(0.0, float(value))
    if corridor is not None and getattr(corridor, "speed_mps", None) not in {None, ""}:
        return max(0.0, float(corridor.speed_mps))
    return float(settings.active.vehicle.cruise_speed)


def _allowed_speed(vehicle, default: float) -> float:
    """Current tactical/resource safety envelope in ground-speed units."""

    allowed = getattr(vehicle, "last_allowed_ground_speed_mps", None)
    if allowed is None:
        return max(0.0, float(default))
    numeric = float(allowed)
    return max(0.0, numeric) if math.isfinite(numeric) else max(0.0, float(default))


def _target_speed(vehicle, allowed_speed: float, current_time_s: float) -> float:
    """Return the effective ground-speed target, never a raw ACI request."""

    if bool(getattr(vehicle, "aci_hold_active", False)):
        return 0.0

    command_reader = getattr(vehicle, "current_manual_speed_command", None)
    requested = command_reader(current_time_s) if callable(command_reader) else None
    if requested is not None:
        return max(0.0, min(float(requested), float(allowed_speed)))

    effective = getattr(vehicle, "last_effective_ground_speed_target_mps", None)
    if effective is None:
        target = getattr(vehicle, "last_motion_target", None)
        if target is not None:
            effective = getattr(target, "nominal_ground_speed_ref", None)
    if effective is None or not math.isfinite(float(effective)):
        return max(0.0, float(allowed_speed))
    return max(0.0, min(float(effective), float(allowed_speed)))


def _requested_target_speed(vehicle, current_time_s: float) -> float | None:
    """Raw ACI request for diagnostics; it is never used as effective state."""

    target_reader = getattr(vehicle, "requested_manual_speed_target", None)
    if callable(target_reader):
        value = target_reader(current_time_s)
    else:
        value = getattr(vehicle, "manual_speed_command", None)
    return None if value is None else float(value)


#: Below this 3-D speed (m/s) a vehicle whose tactical constraint commands a
#: stop counts as held. A hold is a zero-speed reference, not a position lock:
#: a held hovering vehicle keeps a residual drift of a few cm/s to ~0.35 m/s.
_HELD_SPEED_TOLERANCE_MPS = 0.5
#: Horizontal ground speed (m/s) below which any vehicle counts as stopped.
_STOPPED_SPEED_MPS = 0.1


def _speed_3d(state) -> float:
    return math.sqrt(
        float(getattr(state, "vx", 0.0)) ** 2
        + float(getattr(state, "vy", 0.0)) ** 2
        + float(getattr(state, "vz", 0.0)) ** 2
    )


def _effective_hold(vehicle, _depth: int = 0) -> tuple[bool, str]:
    """Whether the vehicle is held for any reason right now, and why.

    The engine's own hold flag (``is_tactical_hold``) covers ACI holds,
    junction sequencing, vertiport pad capacity and the vehicle at a closed
    boundary. A vehicle stopped further back is just as held but carries no
    flag of its own. It counts here when it has come to a stop and either a
    tactical constraint names a reason (``approaching ... closed``,
    ``leader queue spacing``, ``hard separation floor``) or it is queued at
    following distance behind a leader on the same corridor that is itself
    held. The reason is empty whenever the hold is inactive.
    """
    if bool(getattr(vehicle, "is_tactical_hold", False)):
        return True, _effective_hold_reason(vehicle)
    if getattr(vehicle, "depart_time", None) is None:
        return False, ""
    state = vehicle.dynamics.true_state
    if _speed_3d(state) >= _HELD_SPEED_TOLERANCE_MPS:
        return False, ""
    reason = str(getattr(vehicle, "hold_reason", "") or "")
    if reason:
        return True, reason
    if _depth >= 64:
        return False, ""
    corridor = _current_corridor(vehicle)
    leader, _follower = _adjacent_vehicles(vehicle, corridor)
    if leader is None:
        return False, ""
    gap = _space_gap(vehicle, leader)
    spacing = float(
        getattr(corridor, "min_headway", None)
        or settings.active.separation.safe_headway
    ) + float(
        getattr(corridor, "queue_gap", None)
        or settings.active.separation.queue_gap
    )
    if gap is None or gap > spacing + 1.0:
        return False, ""
    leader_held, _leader_reason = _effective_hold(leader, _depth + 1)
    if not leader_held:
        return False, ""
    return True, f"queued behind {getattr(leader, 'drone_id', '')}"


def _stopped(state, effective_hold_active: bool) -> bool:
    horizontal = float(getattr(state, "speed", 0.0))
    if horizontal < _STOPPED_SPEED_MPS:
        return True
    # A held vehicle that has braked keeps drifting slightly around its hold
    # point; it is stopped for as long as the hold lasts.
    return bool(effective_hold_active) and _speed_3d(state) < _HELD_SPEED_TOLERANCE_MPS


def _effective_hold_reason(vehicle) -> str:
    if bool(getattr(vehicle, "aci_hold_active", False)):
        return str(getattr(vehicle, "aci_hold_reason", "") or "ACI hold")
    return str(getattr(vehicle, "hold_reason", ""))


def _vehicle_control_source(sim, vehicle) -> str:
    command_reader = getattr(vehicle, "current_manual_speed_command", None)
    speed_command_active = (
        command_reader(sim.time) is not None
        if callable(command_reader)
        else getattr(vehicle, "manual_speed_command", None) is not None
    )
    if (
        bool(getattr(vehicle, "aci_hold_active", False))
        or speed_command_active
        or getattr(vehicle, "aci_target_headway_m", None) is not None
        or bool(getattr(vehicle, "aci_route_override", False))
    ):
        return "aci"
    return "operation_strategy" if getattr(sim, "strategy_id", "") else "default"


def _adjacent_vehicles(vehicle, corridor):
    if corridor is None:
        return None, None
    ordered = sorted(
        list(getattr(corridor, "active_drones", []) or []),
        key=lambda item: float(getattr(item.dynamics.true_state, "dist_on_path", 0.0)),
    )
    try:
        index = ordered.index(vehicle)
    except ValueError:
        return None, None
    leader = ordered[index + 1] if index + 1 < len(ordered) else None
    follower = ordered[index - 1] if index > 0 else None
    return leader, follower


def _space_gap(vehicle, leader) -> float | None:
    if leader is None:
        return None
    return max(
        0.0,
        float(getattr(leader.dynamics.true_state, "dist_on_path", 0.0))
        - float(getattr(vehicle.dynamics.true_state, "dist_on_path", 0.0)),
    )


def _route_is_valid(route) -> bool:
    return bool(route) and all(
        upstream.end_node is downstream.start_node for upstream, downstream in zip(route, route[1:])
    )


def _public_node_id(node) -> str:
    return str(node.node_id)


def _public_element_id(element) -> str:
    return str(
        getattr(element, "corridor_id", "") or getattr(element, "node_id", "")
    )


def _effective_tactical_rule(sim, *, element, domain: str, override: dict) -> tuple[str, str]:
    """Resolve the rule the execution layer actually consumes.

    Element attributes hold only explicit class/element rules.  Module
    defaults live in ``sim.tactical_cfg`` and built-ins are the final safety
    net.  The per-domain attribute/key/built-in table is shared with the
    execution layer via ``TACTICAL_RULE_RESOLUTION`` so the public ACI read
    model cannot drift from what the tactics consume.
    """

    attr, config_key, built_in = TACTICAL_RULE_RESOLUTION[domain]

    if "tactical_rule" in override:
        return str(override["tactical_rule"]).strip().lower(), "aci"

    local = str(getattr(element, attr, "") or "").strip().lower()
    if local:
        source = "operation_strategy" if getattr(sim, "strategy_id", "") else "default"
        return local, source

    configured = str(
        (getattr(sim, "tactical_cfg", {}) or {}).get(config_key, "") or ""
    ).strip().lower()
    if configured:
        source = "operation_strategy" if getattr(sim, "strategy_id", "") else "default"
        return configured, source

    settings_default = str(
        getattr(settings.active.tactical, config_key, "") or ""
    ).strip().lower()
    return settings_default or built_in, "default"


def _effective_corridor_capacity(sim, corridor, derived_capacity, override):
    """Return the capacity actually consumed by the active strategic model."""
    if "capacity" in override:
        return float(override["capacity"]), "aci"

    dcb = getattr(sim, "dcb_controller", None)
    if dcb is not None:
        value = getattr(dcb, "_capacity_cache", {}).get(corridor.corridor_id)
        if value is not None:
            numeric = float(value)
            return (numeric if math.isfinite(numeric) else None), "operation_strategy"

    meter = getattr(sim, "capacity_departure_controller", None)
    if meter is not None:
        scope = str(getattr(meter, "capacity_scope", "") or "")
        explicit = meter._lookup_capacity(
            getattr(meter, "corridor_capacity_per_hour", {}),
            corridor,
            "corridor_id",
        )
        if scope == "resource_path":
            return float(
                meter.default_capacity_per_hour if explicit is None else explicit
            ), "operation_strategy"
        if scope == "route_bottleneck" and explicit is not None:
            return float(explicit), "operation_strategy"

    return (
        None if derived_capacity is None else float(derived_capacity),
        "derived",
    )


def _capacity_consumed(sim) -> bool:
    reader = getattr(sim, "corridor_capacity_consumed", None)
    return bool(reader()) if callable(reader) else False


def _reported_closed_until(element, override) -> float:
    """An ACI closure reports its own end (the run end when open-ended)."""
    if override.get("closure_state") == "closed" and override.get("closed_until") is not None:
        return float(override["closed_until"])
    return float(getattr(element, "closed_until_s", 0.0))


def _reported_closure_reason(element, override) -> str:
    """An ACI closure override reports the reason it was given, open or closed.

    Opening an element empties its own closure_reason (an open element has no
    closure to explain), so reading only the element would lose the reason
    passed to open() although the command echoes it. Without an override the
    element's own reason (an internal policy's, or none) is reported.
    """
    if "closure_state" in override:
        return str(override.get("closure_reason", ""))
    return str(getattr(element, "closure_reason", ""))


def _nullable_float(value) -> float | None:
    if value in {None, ""}:
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _aggregate_control_source(control_sources: dict[str, str]) -> str:
    """Summarize property provenance without hiding a partial override."""

    sources = {str(source) for source in control_sources.values()}
    return next(iter(sources)) if len(sources) == 1 else "mixed"
