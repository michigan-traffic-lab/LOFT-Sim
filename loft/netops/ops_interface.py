"""Operation-to-execution interface.

The channel through which the network operation layer issues per-flight
operational inputs to the vehicle execution layer, and through which
vehicles submit element-level requests (node access, pad capacity, corridor
transitions). Vehicles hold one handle to this interface instead of
reaching into element objects directly.
"""

from __future__ import annotations

from .travel_time import terminal_resource_id


def _flight_distance_on_path(flight) -> float:
    estimator = getattr(flight, "estimator", None)
    dynamics = getattr(flight, "dynamics", None)
    estimated = getattr(estimator, "estimated_state", None)
    true_state = getattr(dynamics, "true_state", None)
    state = estimated if estimated is not None else true_state
    return float(getattr(state, "dist_on_path", 0.0) or 0.0)


def _terminal_zone_payload(zone) -> dict | None:
    if zone is None:
        return None
    node = zone.node
    node_id = str(node.node_id)
    return {
        "role": getattr(zone, "role", None),
        "node_id": node_id,
        "resource_id": terminal_resource_id(node),
        "start_dist_m": float(getattr(zone, "start_dist", 0.0) or 0.0),
        "end_dist_m": float(getattr(zone, "end_dist", 0.0) or 0.0),
        "capacity": max(1, int(getattr(node, "pad_count", 1) or 1)),
    }


class OperationToExecutionInterface:
    def __init__(self, element_manager):
        self._elements = element_manager

    # ------------------------------------------------------------------
    # Element requests from a flight (upward)
    # ------------------------------------------------------------------

    def request_node_access(self, node, flight, current_time, eta_to_node=0.0) -> bool:
        return self._elements.request_node_access(node, flight, current_time, eta_to_node)

    def release_node_access(self, node, flight, current_time, force=False) -> None:
        self._elements.release_node_access(node, flight, current_time, force=force)

    def has_vertiport_slot(self, node, flight) -> bool:
        return self._elements.has_vertiport_slot(node, flight)

    def request_vertiport_slot(self, node, flight) -> bool:
        return self._elements.request_vertiport_slot(node, flight)

    def release_vertiport_slot(self, node, flight) -> None:
        self._elements.release_vertiport_slot(node, flight)

    def can_enter_corridor(self, corridor, flight, current_time=None) -> bool:
        return self._elements.can_enter_corridor(corridor, flight, current_time)

    def notify_corridor_entered(self, corridor, flight, current_time=None) -> bool:
        return self._elements.notify_corridor_entered(corridor, flight, current_time)

    def notify_corridor_exited(self, corridor, flight, current_time=None) -> None:
        self._elements.notify_corridor_exited(corridor, flight, current_time)

    def extend_node_occupancy(self, node, until_s: float) -> None:
        """Extend a node's protected occupancy window (tactic-side request)."""
        self._elements.extend_node_occupancy(node, until_s)

    # ------------------------------------------------------------------
    # Per-flight operational input (downward)
    # ------------------------------------------------------------------

    def operational_input(self, flight, corridor, *, distance_on_path=None) -> dict:
        """Per-flight operational input a_op_i(t) for the active element.

        The paper defines this input as the flight's assignment, active
        element, access decision, holding/routing instruction, and the local
        operating rules of the active element. Returned as part of the
        tactic context so the vehicle layer executes what the network layer
        resolved, rather than reading element attributes itself.

        *distance_on_path* is the position that decides which element is
        active. The vehicle passes the same position it uses to choose
        between its corridor and vertiport tactics, so the rule it receives
        always belongs to the tactic that runs: with two different positions
        (true for the tactic, estimated here) the corridor tactic could be
        handed a vertiport terminal rule near a zone boundary, and the
        vertiport tactic could receive no active zone and fall back to the
        corridor rule. Without it, the flight's estimated position is used.
        """
        end_node = getattr(corridor, "end_node", None)
        zone_at = getattr(corridor, "terminal_zone_at", None)
        if distance_on_path is None:
            distance_on_path = _flight_distance_on_path(flight)
        distance_on_path = float(distance_on_path)
        active_terminal_zone = (
            zone_at(distance_on_path) if callable(zone_at) else None
        )
        terminal_payload = _terminal_zone_payload(active_terminal_zone)
        upcoming_terminal_zone = min(
            (
                zone
                for zone in (getattr(corridor, "terminal_zones", ()) or ())
                if float(getattr(zone, "start_dist", 0.0) or 0.0)
                > distance_on_path + 1e-9
            ),
            key=lambda zone: float(zone.start_dist),
            default=None,
        )
        upcoming_payload = _terminal_zone_payload(upcoming_terminal_zone)
        actionable_terminal_zone = active_terminal_zone or upcoming_terminal_zone
        actionable_payload = terminal_payload or upcoming_payload

        terminal_slot = "not_applicable"
        if actionable_terminal_zone is not None:
            terminal_node = actionable_terminal_zone.node
            if self.has_vertiport_slot(terminal_node, flight):
                terminal_slot = "granted"
            elif flight in getattr(terminal_node, "vertiport_queue", ()):
                terminal_slot = "queued"
            else:
                terminal_slot = "not_requested"

        # Access decision at the next controlled element (authoritative
        # node state: granted / queued / not requested).
        access = "not_applicable"
        if end_node is not None and end_node.requires_access_control():
            if getattr(end_node, "occupier", None) is flight or getattr(end_node, "reserved_by", None) is flight:
                access = "granted"
            elif flight in getattr(end_node, "queue", ()):
                access = "queued"
            else:
                access = "not_requested"

        return {
            # Assignment and active element.
            "assignment_route": tuple(
                getattr(c, "corridor_id", "") for c in getattr(flight, "path_corridors", ())
            ),
            "active_element_id": getattr(corridor, "corridor_id", None),
            "next_element_id": end_node.node_id if end_node is not None else None,
            # The active terminal zone is derived from route geometry and
            # resolves to the same vertiport pad resource used by tactical
            # admission, preflight reservations, and DCB.
            "active_terminal_zone": terminal_payload,
            "active_terminal_resource_id": (
                terminal_payload["resource_id"] if terminal_payload is not None else None
            ),
            "upcoming_terminal_zone": upcoming_payload,
            "upcoming_terminal_resource_id": (
                upcoming_payload["resource_id"] if upcoming_payload is not None else None
            ),
            "terminal_resource_id": (
                actionable_payload["resource_id"] if actionable_payload is not None else None
            ),
            "distance_to_terminal_zone_m": (
                max(0.0, float(actionable_terminal_zone.start_dist) - distance_on_path)
                if actionable_terminal_zone is not None
                else None
            ),
            "terminal_slot": terminal_slot,
            # Access decision and holding/routing instruction. Holds are
            # currently realized through access + pad-capacity decisions;
            # the explicit hold slot is reserved for strategic policies.
            "access": access,
            "hold": None,
            # Local operating rules of the active element.
            "control_rule": (
                getattr(active_terminal_zone.node, "terminal_control_rule", None)
                if active_terminal_zone is not None
                else getattr(corridor, "control_rule", None)
            ),
            "min_headway": getattr(corridor, "min_headway", None),
            "queue_gap": getattr(corridor, "queue_gap", None),
            "sequencing_rule": getattr(end_node, "priority_rule", None) if end_node is not None else None,
            "queue_capture_distance": (
                getattr(end_node, "queue_capture_distance", None) if end_node is not None else None
            ),
        }
