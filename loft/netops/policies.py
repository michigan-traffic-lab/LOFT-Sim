"""Operation-management modules evaluated by the network operation layer.

Policies consume a read-only :class:`PolicyContext` (the paper's
``pi(A, s_E(t), D(t), Xi(t))`` inputs: network definition, monitored element
states, demand information, and environment/support fields) and return
:class:`PolicyDecision` records. They never mutate simulation state
themselves; the element operations manager applies the returned decisions.

Three module families mirror the paper's layered operation-management split:

- strategic: admission, assignment, metering, reservations;
- tactical (network side): element-local rule changes;
- contingency: closures and restrictions under degraded conditions.
"""

from __future__ import annotations

import inspect
import math
from dataclasses import dataclass, field

# The proxy object itself, not the module: ``active`` is a stable proxy whose
# ROOT is swapped by ``activate_simulation_config``, so a module-level binding
# keeps observing later activations. It is only the fallback here -- a policy
# handed a settings view uses that view instead.
from loft.config.settings import active as active_settings
from loft.core.infrastructure import NodeType
from loft.netops.density import (
    corridor_vicinity_density_vehpkm,
    node_vicinity_density_vehpkm,
)


@dataclass
class PolicyContext:
    """Read-only inputs for one policy evaluation at time ``time_s``.

    ``element_states`` is the state monitor's latest published snapshot
    (monitored at its own interval, so it may lag ``time_s`` by up to one
    monitoring period — the deliberate reporting lag documented in the
    paper's step semantics). ``demand`` is a summary of released/active
    demand; ``environment_model`` supports per-element sampling.
    """

    time_s: float
    network: object
    element_states: dict
    demand: dict = field(default_factory=dict)
    environment_model: object = None


@dataclass
class PolicyDecision:
    """One operational decision issued by a policy module.

    ``kind`` names the operation the decision targets. Element-level
    decisions are applied by the element operations manager; the only
    element operation is ``close_element``. Flight-level kinds
    (``release_flight``, ``reject_flight``, ``hold_flight``) are logged for
    provenance and realized by the simulation's demand executor.
    """

    kind: str
    target_kind: str          # corridor | node | vertiport
    target_id: str
    params: dict
    policy: str               # issuing policy name (provenance)
    time_s: float


class ContingencyPolicy:
    """Interface for contingency policies: evaluate(context) -> decisions."""

    name = "contingency"

    def evaluate(self, context: PolicyContext) -> list[PolicyDecision]:  # pragma: no cover
        raise NotImplementedError


class ThresholdClosurePolicy(ContingencyPolicy):
    """Close degraded elements after consecutive threshold violations.

    Decision-returning port of the previous network contingency layer:
    identical thresholds, evaluation interval, consecutive-violation
    counting, and closure semantics, but the consecutive-violation counters
    are policy-owned memory (not element attributes) and closures are
    applied by the element operations manager from the returned decisions.
    """

    name = "threshold_closure"

    def __init__(self, config: dict | None = None, *, settings=None) -> None:
        """Resolve every threshold at construction from *config* and *settings*.

        ``config`` is the operation-strategy contingency section; *settings* is
        the runtime configuration view supplying the defaults for whatever
        ``config`` left unspecified. The runtime interface of a policy was
        already clean (``evaluate(context) -> decisions``, no global reads),
        but construction reached ``settings.active`` in ten places, so which
        policy you got depended on which scenario happened to be activated in
        the process rather than on what the caller asked for. The caller that
        builds the policy now supplies that view; ``settings.active`` remains
        only as the fallback for callers that pass nothing, so the resolved
        values are unchanged for every existing call site.
        """
        cfg = config or {}
        settings = active_settings if settings is None else settings
        model = str(cfg.get("model", "") or "").strip().lower()
        if model:
            enabled = self._cfg_bool(cfg.get("enabled"), True) and model not in {
                "disabled",
                "none",
                "off",
            }
        elif cfg.get("enabled") not in {None, ""}:
            enabled = self._cfg_bool(
                cfg.get("enabled"), settings.contingency.enabled
            )
        else:
            enabled = settings.contingency.enabled
        self.enabled = enabled
        # clamp-ok: an evaluation interval of zero would re-evaluate every
        # policy on every step of every sub-step; a domain guard, not a bound.
        self.evaluation_interval = max(
            0.1,
            self._cfg_float(
                cfg.get("evaluation_interval"),
                settings.contingency.evaluation_interval,
            ),
        )
        # clamp-ok: a consecutive-degradation count below one would close an
        # element before observing it once.
        self.count_threshold = max(
            1,
            int(
                self._cfg_float(
                    cfg.get("contingency_count_threshold"),
                    settings.contingency.contingency_count_threshold,
                )
            ),
        )
        self.closure_duration = max(
            0.0,
            self._cfg_float(
                cfg.get("closure_duration"),
                settings.contingency.closure_duration,
            ),
        )
        self.nav_quality_min = self._cfg_float(
            cfg.get("nav_quality_min"), settings.contingency.nav_quality_min
        )
        self.comm_quality_min = self._cfg_float(
            cfg.get("comm_quality_min"), settings.contingency.comm_quality_min
        )
        self.wind_speed_max = self._cfg_float(
            cfg.get("wind_speed_max"),
            settings.contingency.wind_speed_max,
        )
        self.vertical_wind_max = self._cfg_float(
            cfg.get("vertical_wind_max"),
            settings.contingency.vertical_wind_max,
        )
        self.temperature_max = self._cfg_float(
            cfg.get("temperature_max"),
            settings.contingency.temperature_max,
        )
        self.last_evaluation_time = None
        # Policy-owned algorithm memory: consecutive degraded samples per
        # element key. Never a copy of applied element state.
        self._contingency_counts: dict[str, int] = {}

    @staticmethod
    def _cfg_float(value, default) -> float:
        if value in {None, ""}:
            return float(default)
        return float(value)

    @staticmethod
    def _cfg_bool(value, default) -> bool:
        if value in {None, ""}:
            return bool(default)
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on"}

    def evaluate(self, context: PolicyContext) -> list[PolicyDecision]:
        if not self.enabled or context.environment_model is None:
            return []
        current_time = float(context.time_s)
        if (
            self.last_evaluation_time is not None
            and current_time - self.last_evaluation_time < self.evaluation_interval
        ):
            return []
        self.last_evaluation_time = current_time

        network = context.network
        environment_model = context.environment_model
        decisions: list[PolicyDecision] = []

        for corridor in network.corridors.values():
            x, y, z = corridor.get_coords(0.5 * corridor.length)
            density = corridor_vicinity_density_vehpkm(corridor)
            # corridor= gives the policy the corridor's infrastructure-support
            # qualities, i.e. the conditions vehicles on it actually fly in.
            reasons = self._contingency_reasons(
                _sample_on_corridor(
                    environment_model, x, y, z, current_time, density, corridor
                )
            )
            self._update_resource(
                f"corridor:{corridor.corridor_id}",
                "corridor",
                corridor.corridor_id,
                reasons,
                current_time,
                decisions,
            )

        for node in network.nodes.values():
            if node.node_type not in {NodeType.VERTIPORT, NodeType.INTERSECTION}:
                continue
            density = node_vicinity_density_vehpkm(node, network)
            reasons = self._contingency_reasons(
                environment_model.sample(node.x, node.y, node.z, current_time, vicinity_density_vehpkm=density)
            )
            kind = "vertiport" if node.node_type == NodeType.VERTIPORT else "node"
            self._update_resource(
                f"{kind}:{node.node_id}",
                kind,
                _public_node_id(node),
                reasons,
                current_time,
                decisions,
            )

        return decisions

    def _contingency_reasons(self, env_sample) -> list[str]:
        reasons = []
        horizontal_wind = math.hypot(env_sample.wind_x, env_sample.wind_y)
        if env_sample.nav_quality < self.nav_quality_min:
            reasons.append("low_nav_quality")
        if env_sample.comm_quality < self.comm_quality_min:
            reasons.append("low_comm_quality")
        if horizontal_wind > self.wind_speed_max:
            reasons.append("high_horizontal_wind")
        if abs(env_sample.wind_z) > self.vertical_wind_max:
            reasons.append("high_vertical_wind")
        if env_sample.temperature_c > self.temperature_max:
            reasons.append("high_temperature")
        return reasons

    def _update_resource(self, key, kind, resource_id, reasons, current_time, decisions) -> None:
        if reasons:
            self._contingency_counts[key] = self._contingency_counts.get(key, 0) + 1
        else:
            self._contingency_counts[key] = 0
            return

        if self._contingency_counts[key] >= self.count_threshold:
            decisions.append(PolicyDecision(
                kind="close_element",
                target_kind=kind,
                target_id=resource_id,
                params={
                    "duration_s": self.closure_duration,
                    "reason": ",".join(reasons),
                },
                policy=self.name,
                time_s=current_time,
            ))



def _accepts_corridor(sample) -> bool:
    try:
        parameters = inspect.signature(sample).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(
        parameter.name == "corridor" or parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters
    )


def _sample_on_corridor(environment_model, x, y, z, time_s, density, corridor):
    """Sample as a vehicle on *corridor* would, when the model supports it.

    :class:`loft.environment.model.CorridorEnvironmentModel` takes the corridor
    and applies its infrastructure-support qualities; a model whose ``sample``
    has no ``corridor`` parameter is sampled at the position alone.
    """
    if _accepts_corridor(environment_model.sample):
        return environment_model.sample(
            x, y, z, time_s, vicinity_density_vehpkm=density, corridor=corridor
        )
    return environment_model.sample(x, y, z, time_s, vicinity_density_vehpkm=density)


def _public_node_id(node) -> str:
    return str(node.node_id)
