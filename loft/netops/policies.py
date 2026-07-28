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

import math
from dataclasses import dataclass, field

from loft.config import settings
from loft.core.infrastructure import NodeType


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

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        model = str(cfg.get("model", "") or "").strip().lower()
        if model:
            enabled = self._cfg_bool(cfg.get("enabled"), True) and model not in {
                "disabled",
                "none",
                "off",
            }
        elif cfg.get("enabled") not in {None, ""}:
            enabled = self._cfg_bool(
                cfg.get("enabled"), settings.active.contingency.enabled
            )
        else:
            enabled = settings.active.contingency.enabled
        self.enabled = enabled
        self.evaluation_interval_s = max(
            0.1,
            self._cfg_float(
                cfg.get("evaluation_interval_s"),
                settings.active.contingency.evaluation_interval_s,
            ),
        )
        self.count_threshold = max(
            1,
            int(
                self._cfg_float(
                    cfg.get("contingency_count_threshold"),
                    settings.active.contingency.contingency_count_threshold,
                )
            ),
        )
        self.closure_duration_s = max(
            0.0,
            self._cfg_float(
                cfg.get("closure_duration_s"),
                settings.active.contingency.closure_duration_s,
            ),
        )
        self.nav_quality_min = self._cfg_float(
            cfg.get("nav_quality_min"), settings.active.contingency.nav_quality_min
        )
        self.comm_quality_min = self._cfg_float(
            cfg.get("comm_quality_min"), settings.active.contingency.comm_quality_min
        )
        self.wind_speed_max_mps = self._cfg_float(
            cfg.get("wind_speed_max_mps"),
            settings.active.contingency.wind_speed_max_mps,
        )
        self.vertical_wind_max_mps = self._cfg_float(
            cfg.get("vertical_wind_max_mps"),
            settings.active.contingency.vertical_wind_max_mps,
        )
        self.temperature_max_c = self._cfg_float(
            cfg.get("temperature_max_c"),
            settings.active.contingency.temperature_max_c,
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
            and current_time - self.last_evaluation_time < self.evaluation_interval_s
        ):
            return []
        self.last_evaluation_time = current_time

        network = context.network
        environment_model = context.environment_model
        decisions: list[PolicyDecision] = []

        for corridor in network.corridors.values():
            x, y, z = corridor.get_coords(0.5 * corridor.length)
            density = self._corridor_density(corridor)
            reasons = self._contingency_reasons(
                environment_model.sample(x, y, z, current_time, vicinity_density_vehpkm=density)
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
            density = self._node_density(node, network)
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
        if horizontal_wind > self.wind_speed_max_mps:
            reasons.append("high_horizontal_wind")
        if abs(env_sample.wind_z) > self.vertical_wind_max_mps:
            reasons.append("high_vertical_wind")
        if env_sample.temperature_c > self.temperature_max_c:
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
                    "duration_s": self.closure_duration_s,
                    "reason": ",".join(reasons),
                },
                policy=self.name,
                time_s=current_time,
            ))

    def _corridor_density(self, corridor) -> float:
        length_km = max(corridor.length / 1000.0, 1e-6)
        return len(getattr(corridor, "active_drones", [])) / length_km

    def _node_density(self, node, network) -> float:
        count = 0
        for corridor in network.corridors.values():
            if corridor.start_node is node or corridor.end_node is node:
                count += len(getattr(corridor, "active_drones", []))
        return float(count)


def _public_node_id(node) -> str:
    return str(node.node_id)
