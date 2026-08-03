"""Local following tactic inside a derived vertiport terminal zone."""

from __future__ import annotations

from loft.config import settings
from loft.models import TacticDecision

from .base import AirspaceUnitTactic


class VertiportTactic(AirspaceUnitTactic):
    """
    Same-path following while the vehicle is inside an automatically derived
    departure or arrival terminal zone. Selection depends on route endpoint
    geometry, never on a ``vertiport_interface`` corridor label. Pad capacity,
    queues, preflight reservations, and DCB are handled by the shared
    Vertiport node resource; this tactic supplies only the local longitudinal
    constraint composed with those decisions.
    """

    def __init__(self, model: str | None = None):
        self.model = model or settings.active.tactical.vertiport_model

    def compute_speed_intent(
        self, command_hold_dt, drone, estimated_state, context, current_time
    ) -> TacticDecision:
        current_corridor = context["corridor"]
        intent = context["intent"]
        # Local operating rules delivered by the network operation layer;
        # element attributes remain the fallback for standalone use.
        rules = context.get("operational_input") or {}
        base_speed = (
            intent.nominal_ground_speed_ref
            if intent.nominal_ground_speed_ref > 0.0
            else settings.active.vehicle.cruise_speed
        )
        base_speed = self._current_corridor_speed_cap(current_corridor, base_speed)
        base_speed = self._next_corridor_speed_cap(drone, current_corridor, estimated_state, base_speed)
        min_headway = (
            rules.get("min_headway")
            or getattr(current_corridor, "min_headway", None)
            or settings.active.separation.safe_headway
        )
        if getattr(drone, "aci_target_headway_m", None) is not None:
            min_headway = max(float(min_headway), float(drone.aci_target_headway_m))
        queue_gap = (
            rules.get("queue_gap")
            or getattr(current_corridor, "queue_gap", None)
            or settings.active.separation.queue_gap
        )
        # Inside a derived terminal zone, the active element is the Vertiport
        # node resource.  Its local rule may override the module default, but
        # a Corridor-local rule must not leak into the Vertiport domain.  The
        # corridor fallback is retained only for standalone tactic calls that
        # do not carry the typed terminal-zone operational input.
        local_rule = rules.get("control_rule")
        if not rules.get("active_terminal_zone") and not local_rule:
            local_rule = getattr(current_corridor, "control_rule", None)
        model = self._select_following_model(self.model, local_rule)

        if model == "constant_speed":
            along_speed_ref = base_speed
            leader_gap = float("inf")
        else:
            # Same-direction car-following (same logic as corridor tactic).
            _, leader_gap, leader_state = self._find_closest_leader(
                drone, current_corridor, current_time
            )
            if model == "idm":
                along_speed_ref = self._idm_speed_ref(
                    command_hold_dt, estimated_state, base_speed, leader_state, leader_gap,
                    params=getattr(drone, "tactical_cfg", None),
                )
            else:
                along_speed_ref = self._newell_speed_ref(
                    command_hold_dt, estimated_state, base_speed, leader_state, queue_gap
                )

        hold_reason = ""
        if leader_gap < min_headway:
            along_speed_ref = min(
                along_speed_ref,
                max(0.0, leader_gap / max(min_headway, 1e-6) * base_speed),
            )
            if leader_gap < queue_gap:
                hold_reason = "leader queue spacing"

        along_speed_ref, hard_gap = self._hard_separation_speed_cap(
            command_hold_dt, drone, current_corridor, along_speed_ref
        )
        if hard_gap < settings.active.separation.safe_headway and along_speed_ref <= 0.1:
            hold_reason = hold_reason or "hard separation floor"

        return TacticDecision(along_speed_ref=along_speed_ref, hold_reason=hold_reason)
