"""Vehicle-level contingency safety guard.

The network-level contingency guard lives in
:class:`loft.netops.policies.ThresholdClosurePolicy`.
"""

from __future__ import annotations

from loft.models import MotionTarget, TacticDecision, VehicleState


class ContingencyLayer:
    """Evaluate contingency intervention logic and optionally override commands."""

    def __init__(self) -> None:
        self.override_active = False
        self.override_reason = ""

    def evaluate(
        self,
        motion_target: MotionTarget,
        tactic_decision: TacticDecision,
        estimated_state: VehicleState,
        context: dict,
        current_time: float,
    ) -> MotionTarget:
        """Return a motion target after contingency evaluation.

        The placeholder currently leaves ``motion_target`` unchanged. Future
        versions can inspect CNS quality, weather, separation margins, geofence
        state, or vehicle health and replace the command with a conservative
        action such as hold, slow down, reroute request, or contingency landing.
        """

        self.override_active = False
        self.override_reason = ""
        return motion_target
