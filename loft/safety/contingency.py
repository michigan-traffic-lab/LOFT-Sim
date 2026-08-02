"""Vehicle-level contingency safety guard.

The network-level contingency guard lives in
:class:`loft.netops.policies.ThresholdClosurePolicy`.
"""

from __future__ import annotations

from loft.models import MotionTarget, TacticDecision, VehicleState
from loft.safety.saturation import (
    KIND_CEILING,
    KIND_FLOOR,
    report_saturation,
    saturation_registry,
)

# Commanded quantities are floating point; only differences above this are
# real clamps rather than representation noise.
_COMMAND_EPSILON = 1e-9


class ContingencyLayer:
    """Evaluate contingency intervention logic and optionally override commands.

    It also owns the simulator's clamp/saturation reporting channel
    (:mod:`loft.safety.saturation`). The scale-fragility audit's structural
    finding was that this class being a no-op is *why* the many silent clamps
    elsewhere in the codebase are never noticed: nothing observes that a
    configured quantity was floored, capped, quantized or replaced.

    The registry itself lives in a separate, dependency-free module because
    ``evaluate`` only ever sees one vehicle's motion target -- the last link
    of the chain -- while the consequential clamps happen in the environment
    model, the estimator, the DCB admission check and the output writers, none
    of which can reach a motion target. This class is the channel's owner and
    its *vehicle-command* reporter, and it exposes the whole registry to the
    runtime and to the public ACI read model.

    Reporting is strictly observational: :meth:`evaluate` still returns
    ``motion_target`` unchanged, and no reported value is ever used to compute
    anything.
    """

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

        The intervention logic is still a placeholder: ``motion_target`` is
        returned unchanged. Future versions can inspect CNS quality, weather,
        separation margins, geofence state, or vehicle health and replace the
        command with a conservative action such as hold, slow down, reroute
        request, or contingency landing.

        What is *not* a placeholder is the observation pass below: when the
        speed the tactics asked for is not the speed that will be flown, that
        difference is recorded instead of vanishing.
        """

        self.override_active = False
        self.override_reason = ""
        self._observe_command_clamp(tactic_decision, context, current_time)
        return motion_target

    # -- observation only; never alters a command -------------------------

    def _observe_command_clamp(
        self, tactic_decision: TacticDecision, context: dict, current_time: float
    ) -> None:
        """Record an external speed request the safety envelope did not honour.

        ``requested_ground_speed_mps`` is the raw ACI / manual command before
        the tactical and resource constraints capped it; the effective command
        is the ``min`` of the two. Until now the raw request was visible in the
        ACI read model but the *clamp event* was not recorded anywhere, so an
        operator whose command was silently overridden had no signal.
        """
        if not context:
            return
        requested = context.get("requested_ground_speed_mps")
        allowed = context.get("allowed_ground_speed_mps")
        if requested is None or allowed is None:
            return
        try:
            requested = float(requested)
            allowed = float(allowed)
        except (TypeError, ValueError):
            return
        if requested > allowed + _COMMAND_EPSILON:
            report_saturation(
                "vehicle.commanded_ground_speed",
                kind=KIND_CEILING,
                requested=requested,
                effective=allowed,
                limit=allowed,
                detail=(
                    "external speed command exceeded the tactical/resource "
                    "safety envelope and was capped"
                ),
                time_s=current_time,
            )
        elif requested < -_COMMAND_EPSILON:
            report_saturation(
                "vehicle.commanded_ground_speed",
                kind=KIND_FLOOR,
                requested=requested,
                effective=0.0,
                limit=0.0,
                detail="negative external speed command floored at zero",
                time_s=current_time,
            )

    @staticmethod
    def saturation_records() -> list[dict]:
        """Every clamp recorded so far, aggregated by channel and kind."""
        return saturation_registry().records()

    @staticmethod
    def saturation_summary_lines() -> list[str]:
        """Human-readable one-line-per-channel clamp report."""
        return saturation_registry().summary_lines()
