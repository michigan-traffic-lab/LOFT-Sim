"""Element operations manager.

The single command channel for airspace-element operations: controlled-node
access sequencing, vertiport pad capacity, corridor occupancy transitions,
and applying operation-management decisions (closures today; metering, holds,
and local-rule updates as the policy catalog grows). Vehicles (through the
operation-to-execution interface) and policy modules (through the policy
manager) call this manager instead of mutating element state directly.

The FCFS/occupancy state machines still live on the element objects
(:class:`~loft.core.infrastructure.Node`); this manager owns *when* they are
invoked and is the seam where alternative sequencing or metering rules plug
in without touching the vehicle layer.

The manager also records authoritative element events (corridor entry/exit
timestamps) that state monitoring aggregates into flow observations.
"""

from __future__ import annotations

from collections import deque


class ElementOperationsManager:
    def __init__(self, network):
        self.network = network
        # Authoritative element events consumed by state monitoring:
        # corridor_id -> deque of event timestamps (bounded by pruning).
        self._entry_events: dict[str, deque] = {}
        self._exit_events: dict[str, deque] = {}

    # ------------------------------------------------------------------
    # Policy-decision application
    # ------------------------------------------------------------------

    def apply_decisions(self, decisions, current_time: float) -> list:
        """Apply policy decisions to element runtime state.

        Returns the successfully applied decisions. Unknown decision kinds
        or unresolvable targets are reported and skipped, never silently
        dropped.
        """
        applied = []
        for decision in decisions:
            if decision.kind == "close_element":
                if self._apply_closure(decision, current_time):
                    applied.append(decision)
            else:
                print(
                    f"Warning: element operations manager cannot apply unknown "
                    f"decision kind '{decision.kind}' from policy '{decision.policy}'."
                )
        return applied

    def _apply_closure(self, decision, current_time: float) -> bool:
        element = self._resolve_target(decision.target_kind, decision.target_id)
        if element is None:
            print(
                f"Warning: policy '{decision.policy}' closure targets unknown "
                f"{decision.target_kind} '{decision.target_id}'; skipping."
            )
            return False
        element.close_temporarily(
            current_time,
            float(decision.params.get("duration_s", 0.0)),
            str(decision.params.get("reason", decision.policy)),
        )
        return True

    def _resolve_target(self, target_kind: str, target_id: str):
        if target_kind == "corridor":
            return self.network.find_corridor(target_id)
        return self.network.find_node(target_id)

    # ------------------------------------------------------------------
    # Runtime element operations (single mutation channel)
    # ------------------------------------------------------------------
    # ACI actions, vehicle tactics, and internal policy
    # decisions all change element runtime state through these methods, so
    # every operational mutation is attributable to one channel.

    def close_element(self, element, current_time: float, duration_s: float, reason: str) -> None:
        element.close_temporarily(current_time, duration_s, reason)

    def open_element(self, element) -> None:
        element.closed_until_s = 0.0
        element.closure_reason = ""

    def set_corridor_speed(self, corridor, speed_mps: float) -> None:
        corridor.speed_mps = float(speed_mps)
        self.network.refresh_routing_weights()

    def set_corridor_headway(self, corridor, headway_m: float) -> None:
        corridor.min_headway_m = float(headway_m)

    def set_corridor_reservation_buffer(self, corridor, buffer_s: float) -> None:
        corridor.reservation_buffer_s = float(buffer_s)

    def extend_node_occupancy(self, node, until_s: float) -> None:
        """Extend a node's occupancy window (never shortens it)."""
        node.occupancy_until = max(float(getattr(node, "occupancy_until", 0.0)), float(until_s))

    def set_vertiport_capacity(self, node, pad_counts: int) -> None:
        node.pad_counts = max(1, int(pad_counts))

    # ------------------------------------------------------------------
    # Controlled-node access sequencing
    # ------------------------------------------------------------------

    def request_node_access(self, node, flight, current_time, eta_to_node=0.0) -> bool:
        """Ask for access through a controlled node under its active rule."""
        already_admitted = bool(
            getattr(node, "occupier", None) is flight
            or getattr(node, "reserved_by", None) is flight
        )
        current_idx = int(getattr(flight, "current_corridor_idx", -1))
        route = getattr(flight, "path_corridors", ()) or ()
        if not already_admitted and 0 <= current_idx < len(route) - 1:
            current_corridor = route[current_idx]
            next_corridor = route[current_idx + 1]
            if (
                getattr(current_corridor, "end_node", None) is node
                and next_corridor.is_temporarily_closed(current_time)
            ):
                # Do not consume a protected-node grant for a movement that
                # cannot exit into its assigned downstream corridor.
                if flight not in node.queue:
                    node.queue.append(flight)
                return False
        return node.request_access(flight, current_time, eta_to_node)

    def release_node_access(self, node, flight, current_time, force=False) -> None:
        node.release_access(flight, current_time, force=force)

    # ------------------------------------------------------------------
    # Vertiport pad capacity
    # ------------------------------------------------------------------

    def has_vertiport_slot(self, node, flight) -> bool:
        return node.has_vertiport_slot(flight)

    def request_vertiport_slot(self, node, flight) -> bool:
        current_time = getattr(flight, "_current_operation_time_s", None)
        return node.request_vertiport_slot(flight, current_time=current_time)

    def release_vertiport_slot(self, node, flight) -> None:
        node.release_vertiport_slot(flight)

    # ------------------------------------------------------------------
    # Corridor occupancy transitions (authoritative element events)
    # ------------------------------------------------------------------

    @staticmethod
    def _has_node_admission(node, flight) -> bool:
        if node is None:
            return True
        inside_resource = getattr(flight, "_inside_node_resource", None)
        return bool(
            getattr(node, "occupier", None) is flight
            or getattr(node, "reserved_by", None) is flight
            or flight in getattr(node, "vertiport_slots", ())
            or (callable(inside_resource) and inside_resource(node))
        )

    def can_enter_corridor(self, corridor, flight, current_time=None) -> bool:
        """Whether *flight* may make a new transition into *corridor*.

        A vehicle already registered in the corridor is inside the resource
        and may continue during a later closure.  For a new entry, both the
        corridor and its start-node boundary must be open unless the vehicle
        already owns that node's access/terminal admission.
        """
        if flight in getattr(corridor, "active_drones", ()):
            return True
        # Monitoring/unit-test event producers may emit authoritative entry
        # events without carrying a vehicle route.  Admission enforcement is
        # meaningful only for executable flights with an assigned path.
        if not hasattr(flight, "path_corridors"):
            return True
        if corridor.is_temporarily_closed(current_time):
            return False
        start_node = getattr(corridor, "start_node", None)
        if (
            start_node is not None
            and start_node.is_temporarily_closed(current_time)
            and not self._has_node_admission(start_node, flight)
        ):
            return False
        return True

    def notify_corridor_entered(self, corridor, flight, current_time=None) -> bool:
        if not self.can_enter_corridor(corridor, flight, current_time):
            return False
        already_inside = flight in getattr(corridor, "active_drones", ())
        if not already_inside:
            corridor.enter(flight)
        if current_time is not None:
            self._entry_events.setdefault(corridor.corridor_id, deque()).append(float(current_time))
        return True

    def notify_corridor_exited(self, corridor, flight, current_time=None) -> None:
        corridor.exit(flight)
        if current_time is not None:
            self._exit_events.setdefault(corridor.corridor_id, deque()).append(float(current_time))

    def flow_counts(self, corridor_id: str, window_start_s: float) -> tuple[int, int]:
        """Entry/exit counts in ``(window_start_s, current_time]``.

        The event deques contain only past events, so excluding the left
        boundary gives the same half-open rolling-window semantics used by
        strategic DCB.  In particular, events exactly one window apart must
        not be counted together.
        """
        entries = self._entry_events.get(corridor_id)
        exits = self._exit_events.get(corridor_id)
        return (
            self._count_and_prune(entries, window_start_s),
            self._count_and_prune(exits, window_start_s),
        )

    @staticmethod
    def _count_and_prune(events, window_start_s: float) -> int:
        if not events:
            return 0
        while events and events[0] <= window_start_s + 1e-9:
            events.popleft()
        return len(events)
