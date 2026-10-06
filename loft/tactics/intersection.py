"""Intersection tactic: FCFS conflict control with stop-line queuing."""

from __future__ import annotations

import math

from loft.config import settings
from loft.core.infrastructure import AirspaceUnit, stop_line_distance
from loft.models import TacticDecision
from loft.models.vehicle import FALLBACK_MAX_DECEL

from .base import AirspaceUnitTactic


class IntersectionTactic(AirspaceUnitTactic):
    """
    Merging-point and intersection conflict control.

    Implements FCFS access control with stop-line queuing for access-controlled
    nodes (intersections and merging points).  Each drone carries one
    ``IntersectionTactic`` instance that owns all intersection-related state.

    The tactic coordinates directly with the
    :class:`~loft.core.infrastructure.Node` infrastructure to serialize drone
    movements through controlled nodes.

    **State owned here** (previously inline on the Drone object):

    * ``has_access`` — FCFS grant received for the current node.
    * ``is_queued_for_node`` — a queue entry has been submitted.
    * ``occupied_node`` — the node being actively occupied.
    * ``protected_node`` — the node whose downstream protected zone is active.
    * ``protected_exit_corridor_idx`` — corridor index at which the zone clears.
    * ``is_holding`` — convenience flag; ``True`` while waiting for access.
    """

    def __init__(self, model: str | None = None):
        self.model = str(
            model or settings.active.tactical.intersection_model or "fcfs"
        ).strip().lower()
        self.has_access: bool = False
        self.is_queued_for_node: bool = False
        self.occupied_node = None
        self.protected_node = None
        self.protected_exit_corridor_idx: int | None = None
        self.is_holding: bool = False

    # ------------------------------------------------------------------
    # Protected-zone lifecycle
    # ------------------------------------------------------------------

    def update_protected_zone(self, drone, current_corridor_idx: int, dist_on_path: float, current_time: float):
        """Advance the protected-zone state machine.

        Must be called **once per drone update step**, before context is built,
        so that ``has_access`` reflects the latest release decisions.
        """
        if self.protected_node is not None:
            protected_exit_distance = (
                self.protected_node.protected_exit_distance
                or settings.active.separation.protected_exit_distance
            )
            protected_timeout = (
                self.protected_node.protected_zone_timeout
                or settings.active.separation.protected_zone_timeout
            )
            cleared = False
            if self.protected_exit_corridor_idx is not None:
                if current_corridor_idx > self.protected_exit_corridor_idx:
                    # The drone advanced past the exit corridor entirely (it was
                    # shorter than the protected exit distance); the zone must
                    # still clear or the node stays occupied for the rest of the
                    # mission and this drone bypasses FCFS at every later node.
                    cleared = True
                elif current_corridor_idx == self.protected_exit_corridor_idx:
                    exit_distance = protected_exit_distance
                    if 0 <= current_corridor_idx < len(drone.path_corridors):
                        exit_corridor_len = float(drone.path_corridors[current_corridor_idx].length)
                        exit_distance = min(exit_distance, max(0.0, exit_corridor_len - 1e-6))
                    cleared = dist_on_path >= exit_distance
            if cleared:
                drone.ops.release_node_access(self.protected_node, drone, current_time, force=True)
                if self.protected_node.occupier is None:
                    self.protected_node = None
                    self.protected_exit_corridor_idx = None
            elif current_time >= self.protected_node.occupancy_until:
                # Occupancy extension is an element operation: route it
                # through the network layer's single mutation channel.
                drone.ops.extend_node_occupancy(
                    self.protected_node, current_time + protected_timeout
                )

        if self.occupied_node is not None and self.protected_node is None:
            if self.occupied_node.occupier is None:
                self.has_access = False
                self.occupied_node = None

    def on_corridor_advance(self):
        """Reset queuing state when the drone enters the next corridor."""
        self.is_queued_for_node = False

    def on_mission_complete(self, drone, current_time: float):
        """Release all node reservations when the drone finishes its route."""
        if self.occupied_node is not None:
            drone.ops.release_node_access(self.occupied_node, drone, current_time, force=True)
            self.occupied_node = None
        self.protected_node = None
        self.protected_exit_corridor_idx = None
        self.has_access = False
        self.is_holding = False
        self.is_queued_for_node = False

    # ------------------------------------------------------------------
    # FCFS access request
    # ------------------------------------------------------------------

    def _request_node_access(self, drone, current_corridor, estimated_state, corridor_len: float, current_time: float):
        """Attempt to claim FCFS access to the corridor's end node."""
        if self.has_access:
            return
        dist_remaining = max(0.0, corridor_len - estimated_state.dist_on_path)
        # clamp-ok: this is an ETA divisor for a vehicle that may currently be
        # stopped; a floor on the divisor, not on any configured speed.
        est_speed = max(
            self._progress_speed(estimated_state),
            0.1 * settings.active.vehicle.cruise_speed,
            1.0,
        )
        eta_to_node = dist_remaining / est_speed
        granted = drone.ops.request_node_access(current_corridor.end_node, drone, current_time, eta_to_node)
        if granted:
            self.has_access = True
            self.occupied_node = current_corridor.end_node
            self.protected_node = current_corridor.end_node
            next_idx = drone.current_corridor_idx + 1
            if next_idx < len(drone.path_corridors):
                self.protected_exit_corridor_idx = next_idx
            else:
                self.protected_exit_corridor_idx = drone.current_corridor_idx
            self.is_queued_for_node = False

    # ------------------------------------------------------------------
    # Stop-line helpers
    # ------------------------------------------------------------------

    def _stop_line_distance(self, corridor, corridor_len: float) -> float:
        """One shared definition with the agent's queue barrier.

        See :func:`loft.core.infrastructure.stop_line_distance`.
        """
        return stop_line_distance(corridor, corridor_len)

    @staticmethod
    def _vehicle_max_decel(drone) -> float:
        """The braking limit of THIS vehicle.

        A vehicle-dependent quantity is read from the vehicle, never from
        ``settings.active``. ``FALLBACK_MAX_DECEL`` (the value of the retired
        global ``performance.max_decel`` default this read used to name)
        applies only to an object with no performance model (a test stub) or a
        profile stating ``max_decel`` 0. The rest of the tactic layer
        (``base._hard_separation_speed_cap``, ``base._next_corridor_speed_cap``)
        already reads ``drone.performance.max_decel``; the intersection
        stop-line envelope was the one place that did not, so a heavy type with
        a 2 m/s^2 limit planned its stop as if it could brake at the global
        10 m/s^2 -- 2.24x short on braking distance.
        """
        # clamp-ok: the result is a divisor in v^2 / (2 * decel).
        return max(
            0.1,
            float(
                getattr(getattr(drone, "performance", None), "max_decel", 0.0)
                or FALLBACK_MAX_DECEL
            ),
        )

    def _required_stop_distance(self, drone, estimated_state, queue_gap: float) -> float:
        speed = self._progress_speed(estimated_state)
        braking_distance = (speed * speed) / (2.0 * self._vehicle_max_decel(drone))
        return max(
            settings.active.separation.stop_distance,
            braking_distance + queue_gap,
        )

    @staticmethod
    def _progress_speed(state) -> float:
        """Estimated forward rate in the corridor's 3-D distance frame."""
        return max(
            0.0,
            float(
                getattr(
                    state,
                    "along_path_speed",
                    getattr(state, "groundspeed", getattr(state, "speed", 0.0)),
                )
            ),
        )

    def _stop_line_speed_ref(self, drone, estimated_state, stop_line_dist: float) -> float:
        dist_to_stop = max(0.0, stop_line_dist - estimated_state.dist_on_path)
        return math.sqrt(2.0 * self._vehicle_max_decel(drone) * dist_to_stop)

    # ------------------------------------------------------------------
    # Main interface
    # ------------------------------------------------------------------

    def compute_speed_intent(
        self, command_hold_dt, drone, estimated_state, context, current_time
    ) -> TacticDecision:
        """Manage FCFS access and return a stop-line speed constraint.

        The stop line is placed at the boundary of the corridor's intersection
        airspace-unit zone (read from ``corridor.airspace_zones``), so it
        coincides with the physical edge of the intersection control region
        rather than a fixed offset from the node.

        Returns ``TacticDecision(along_speed_ref=inf)`` (no constraint) when
        the end node does not require access control or when access has already
        been granted.  When waiting for access it applies a braking profile and,
        once at the stop line, returns zero speed.
        """
        current_corridor = context["corridor"]
        corridor_len = context["corridor_length"]
        next_requires_access = context["next_node_requires_access_control"]
        end_node = getattr(current_corridor, "end_node", None)
        # Local operating rules delivered by the network operation layer;
        # element attributes remain the fallback for standalone use.
        rules = context.get("operational_input") or {}
        queue_capture_distance = (
            rules.get("queue_capture_distance")
            or getattr(end_node, "queue_capture_distance", None)
            or settings.active.separation.queue_capture_distance
        )
        queue_gap = (
            rules.get("queue_gap")
            or getattr(current_corridor, "queue_gap", None)
            or settings.active.separation.queue_gap
        )

        if not next_requires_access:
            self.is_holding = False
            return TacticDecision(along_speed_ref=float("inf"), hold_reason="")

        # A typed per-Junction Operation Strategy/ACI rule overrides the
        # module-level default model.
        node_rule = str(
            rules.get("sequencing_rule")
            or getattr(end_node, "priority_rule", "")
            or ""
        ).strip().lower()
        active_model = node_rule or self.model
        if active_model not in {"fcfs", "uncontrolled"}:
            raise ValueError(f"Unsupported intersection tactical model: {active_model}")
        hard_guard_only = active_model == "uncontrolled"

        # Stop line = spatial boundary between corridor zone and intersection zone.
        stop_line_dist = self._stop_line_distance(current_corridor, corridor_len)
        dist_to_stop_line = stop_line_dist - estimated_state.dist_on_path
        required_stop_dist = self._required_stop_distance(
            drone, estimated_state, queue_gap
        )

        # FCFS registers at the authored capture point. ``uncontrolled`` has
        # no ordinary sequencing policy, but it still invokes the protected
        # node reservation as a hard conflict guard once the vehicle
        # reaches its braking envelope. This keeps the model useful as a
        # low-fidelity operational baseline without disabling hard safety.
        capture_distance = required_stop_dist if hard_guard_only else queue_capture_distance
        if dist_to_stop_line <= capture_distance and not self.is_queued_for_node:
            self.is_queued_for_node = True

        # Attempt FCFS access while queued.
        if self.is_queued_for_node and not self.has_access:
            self._request_node_access(drone, current_corridor, estimated_state, corridor_len, current_time)

        # Access granted: no constraint from this tactic.
        if self.has_access:
            self.is_holding = False
            return TacticDecision(along_speed_ref=float("inf"), hold_reason="")

        if hard_guard_only and not self.is_queued_for_node:
            self.is_holding = False
            return TacticDecision(along_speed_ref=float("inf"), hold_reason="")

        # Within braking distance: apply deceleration profile or hard stop.
        # WAITING is an explicit queue/access-control state, not a low-speed
        # kinematic classification. Low speed caused by vehicle performance,
        # climb/descent, or corridor transitions should not be labeled waiting.
        if dist_to_stop_line <= required_stop_dist:
            if dist_to_stop_line <= queue_capture_distance:
                self.is_holding = True
                reason = (
                    "hard node-conflict guard"
                    if hard_guard_only
                    else "node reservation pending"
                )
                return TacticDecision(along_speed_ref=0.0, hold_reason=reason)
            stop_speed = self._stop_line_speed_ref(
                drone, estimated_state, stop_line_dist
            )
            self.is_holding = False
            return TacticDecision(along_speed_ref=stop_speed, hold_reason="approaching stop line")

        self.is_holding = False
        return TacticDecision(along_speed_ref=float("inf"), hold_reason="")
