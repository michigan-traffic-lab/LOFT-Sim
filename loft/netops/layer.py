"""Network operation layer facade.

Couples the network-side components from the simulation architecture:
state monitoring, the airspace elements as managed resources, and the
policy manager (strategic/tactical/contingency policy evaluation, the
element operations manager, and the operation-to-execution interface).

Per fast-time step, the simulation loop calls :meth:`step_begin` before
vehicle updates (policy evaluation on the monitored network) and
:meth:`step_end` after them (refresh monitored element states from reported
vehicle states). Policy evaluation therefore consumes the snapshot published
at the previous monitoring update — the deliberate one-cycle reporting lag
of the step semantics.
"""

from __future__ import annotations

from .element_manager import ElementOperationsManager
from .ops_interface import OperationToExecutionInterface
from .policies import PolicyContext
from .policy_manager import PolicyManager
from .state_monitor import ElementStateMonitor


class NetworkOperationLayer:
    def __init__(
        self,
        network,
        *,
        strategic_policies=None,
        tactical_policies=None,
        contingency_policies=None,
    ):
        self.network = network
        self.element_manager = ElementOperationsManager(network)
        self.state_monitor = ElementStateMonitor(network, event_source=self.element_manager)
        self.ops_interface = OperationToExecutionInterface(self.element_manager)
        self.policy_manager = PolicyManager(
            self.element_manager,
            strategic=strategic_policies,
            tactical=tactical_policies,
            contingency=contingency_policies,
        )

    def step_begin(self, environment_model, current_time: float, demand: dict | None = None):
        """Network-side policy cycle before vehicle updates.

        Builds the read-only policy context (network definition, latest
        monitored element states, demand summary, environment fields) and
        lets the policy manager evaluate and apply module decisions.
        """
        context = PolicyContext(
            time_s=float(current_time),
            network=self.network,
            element_states=self.element_states,
            demand=dict(demand or {}),
            environment_model=environment_model,
        )
        return self.policy_manager.step(context)

    def step_end(self, flights, current_time: float) -> None:
        """Aggregate reported vehicle states into element states."""
        self.state_monitor.update(flights, current_time)

    @property
    def element_states(self) -> dict:
        """Monitored element states s_e(t) for policy modules and outputs."""
        return {
            "corridors": self.state_monitor.corridor_states,
            "nodes": self.state_monitor.node_states,
            "time_s": self.state_monitor.last_update_time,
        }
