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

#: How much history the applied-decision log keeps, in SECONDS. A time budget,
#: not a decision count: the decision rate is unbounded, so a count is a
#: duration only if you already know the rate.
DEFAULT_DECISION_LOG_SECONDS = 3600.0


class PolicyManager:
    def __init__(
        self,
        element_manager,
        *,
        strategic=None,
        tactical=None,
        contingency=None,
        decision_log_seconds: float = DEFAULT_DECISION_LOG_SECONDS,
    ) -> None:
        self.element_manager = element_manager
        self.strategic = list(strategic or [])
        self.tactical = list(tactical or [])
        self.contingency = list(contingency or [])
        # Applied-decision history for outputs and external inspection, kept
        # as a TIME budget rather than a decision count.
        #
        # It was ``deque(maxlen=2000)``. How long 2000 decisions covers depends
        # entirely on the decision rate, which is not bounded: with every
        # element degraded the contingency layer never resets its counters
        # after a closure and has no already-closed guard, so it emits 276
        # close_element decisions per minute and the cap is exhausted at
        # t = 440 s. An operator reading the log then finds the first seven
        # minutes of a run silently gone, which is the opposite of what a
        # provenance record is for. Eviction is by age, and evictions are
        # counted so the log can say what it dropped.
        self.decision_log_seconds = max(0.0, float(decision_log_seconds))
        self.decision_log = deque()
        self.decision_log_dropped_count = 0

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
        self._evict_expired_decisions(context.time_s)
        return applied

    def _evict_expired_decisions(self, now: float) -> None:
        """Drop decisions older than the log's time budget, counting them."""
        if self.decision_log_seconds <= 0.0:
            return
        horizon = float(now) - self.decision_log_seconds
        while self.decision_log:
            oldest = getattr(self.decision_log[0], "time_s", None)
            if oldest is None or float(oldest) >= horizon:
                break
            self.decision_log.popleft()
            self.decision_log_dropped_count += 1
