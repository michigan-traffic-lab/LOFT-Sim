"""Decision manager for internal operation modules and their provenance.

The runtime embodiment of the paper's policy mapping
``a(t) = pi(A, s_E(t), D(t), Xi(t))``: each policy cycle builds one
read-only :class:`~loft.netops.policies.PolicyContext` and passes it to the
registered strategic, tactical, and contingency policy modules. Modules
return :class:`~loft.netops.policies.PolicyDecision` records; the element
operations manager is the single place where those decisions are applied to
element runtime state.

Decision precedence (applied last wins on the same element operation)
follows the declared order: strategic, then network-tactical, then
contingency — so contingency safety restrictions take precedence over
routine operational decisions.
"""

from __future__ import annotations

from collections import deque

# Flight-level decision kinds: logged here for provenance, executed by the
# simulation's demand executor (spawning is not an element mutation).
FLIGHT_DECISION_KINDS = {"release_flight", "reject_flight", "hold_flight"}


class PolicyManager:
    def __init__(
        self,
        element_manager,
        *,
        strategic=None,
        tactical=None,
        contingency=None,
        decision_log_maxlen: int = 2000,
    ) -> None:
        self.element_manager = element_manager
        self.strategic = list(strategic or [])
        self.tactical = list(tactical or [])
        self.contingency = list(contingency or [])
        # Applied-decision history for outputs and external inspection.
        self.decision_log = deque(maxlen=decision_log_maxlen)

    def step(self, context) -> list:
        """Evaluate all policy modules and apply their decisions.

        Returns the list of applied decisions for this cycle.
        """
        decisions = []
        for policy in (*self.strategic, *self.tactical, *self.contingency):
            returned = policy.evaluate(context)
            if returned:
                decisions.extend(returned)

        if not decisions:
            return []

        element_decisions = [d for d in decisions if d.kind not in FLIGHT_DECISION_KINDS]
        flight_decisions = [d for d in decisions if d.kind in FLIGHT_DECISION_KINDS]

        applied = []
        if element_decisions:
            applied.extend(self.element_manager.apply_decisions(element_decisions, context.time_s))
        # Flight decisions are already final policy outputs; the caller's
        # demand executor realizes them (spawn / reject bookkeeping).
        applied.extend(flight_decisions)
        self.decision_log.extend(applied)
        return applied
