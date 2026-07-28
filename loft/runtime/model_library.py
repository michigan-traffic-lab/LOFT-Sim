from __future__ import annotations

from copy import deepcopy


DEFAULT_MODEL_LIBRARY = {
    "strategic": {
        "4d_volume": {
            "label": "4D volume-based operation",
            "description": "Priority-aware route and departure scheduling using buffered 4D resource windows.",
        },
        "4d_volume_opt": {
            "label": "Optimized 4D volume-based operation",
            "description": "Rolling-horizon 4D scheduling with request-order optimization.",
        },
        "element_centric_dcb": {
            "label": "Element-centric demand-capacity balancing",
            "description": "Keep time-shifted request flow within each traversed element's capacity envelope.",
        },
        "capacity_limited_departure": {
            "label": "Capacity-limited departure",
            "description": "Strategic ground-hold and release metering that limits departures by route, origin, or network-resource capacity.",
        },
    },
    "tactical": {
        "corridor": {
            "newell": {
                "label": "Newell following",
                "description": "Same-corridor following with delayed leader progress and safe-headway scaling.",
            },
            "idm": {
                "label": "IDM following",
                "description": "Intelligent Driver Model style longitudinal following for sensitivity studies.",
            },
            "constant_speed": {
                "label": "Constant speed",
                "description": "Open-loop nominal corridor target with the non-bypassable hard-separation guard still active.",
            },
        },
        "vertiport": {
            "newell": {
                "label": "Newell terminal-zone following",
                "description": "Same-path following inside derived vertiport terminal zones.",
            },
            "idm": {
                "label": "IDM terminal-zone following",
                "description": "IDM-style longitudinal following inside derived vertiport terminal zones.",
            },
            "constant_speed": {
                "label": "Constant-speed terminal zone",
                "description": "Open-loop interface speed baseline; pad-capacity logic still applies.",
            },
        },
        "intersection": {
            "fcfs": {
                "label": "FCFS protected-node access",
                "description": "Stop-line queueing and first-come-first-served protected-node access.",
            },
            "uncontrolled": {
                "label": "Uncontrolled node",
                "description": "No ordinary sequencing policy; a last-moment hard conflict guard remains active.",
            },
        },
    },
    "contingency": {
        "threshold_closure": {
            "label": "Threshold resource closure",
            "description": "Close degraded corridors, nodes, or vertiports after consecutive environment/CNS threshold violations.",
        },
        "disabled": {
            "label": "Disabled",
            "description": "No network-level contingency resource closures.",
        },
    },
}


def available_models() -> dict:
    """Return metadata for built-in operational model choices."""
    return deepcopy(DEFAULT_MODEL_LIBRARY)


def active_models(config: dict | None = None) -> dict:
    """Return active model names from a loaded simulation config."""
    config = config or {}
    if not any(key in config for key in ("strategic_planning", "tactical", "contingency")):
        from loft.config.operation_strategy import resolve_operation_strategy_configs

        strategic_cfg, tactical_cfg, contingency_cfg = resolve_operation_strategy_configs(config)
    else:
        strategic_cfg = config.get("strategic_planning", {})
        tactical_cfg = config.get("tactical", {})
        contingency_cfg = config.get("contingency", {})
    contingency_enabled = _as_bool(contingency_cfg.get("enabled", False))
    contingency_model = (
        str(contingency_cfg.get("model", "disabled") or "disabled")
        .strip()
        .lower()
    )
    if not contingency_enabled:
        contingency_model = "disabled"

    strategic_model = str(strategic_cfg.get("model", "") or "").strip().lower() or None

    return {
        "strategic": strategic_model,
        "tactical": {
            "corridor": str(tactical_cfg.get("corridor_model", "newell") or "newell")
            .strip()
            .lower(),
            "vertiport": str(tactical_cfg.get("vertiport_model", "newell") or "newell")
            .strip()
            .lower(),
            "intersection": str(tactical_cfg.get("intersection_model", "fcfs") or "fcfs")
            .strip()
            .lower(),
        },
        "contingency": contingency_model,
    }


def _as_bool(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in {"false", "0", "no", "off", "disabled"}
    return bool(value)
