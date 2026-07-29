"""Load and resolve the optional operation-strategy input.

The network input owns static geometry and resources, while the demand input
owns request-arrival processes.  This module owns the independent operation
strategy referenced by ``input.operation_strategy_file``.  When that input is
omitted, LOFT uses no strategic model, simple Newell following in corridors
and terminal zones, FCFS at controlled junctions, and no network-level
contingency strategy.

The v2 XML root is ``<operation_strategy>``.  Strategic and contingency model
parameters live under ``<parameters>``; tactical module defaults live under
``<defaults>``.  Per-element resolution is: element override, class default,
then the operation-strategy/built-in default.
"""

from __future__ import annotations

import json
import math
import os
import xml.etree.ElementTree as ET
from copy import deepcopy

from loft.config.loader import _xml_element_to_dict, resolve_path
from loft.core.osm_schema import is_legacy_raw_derived_semantic_id


DEFAULT_STRATEGIC_CONFIG = {
    "model": "",
    "planning_horizon_s": "",
    "separation_time_s": 45.0,
    "node_separation_time_s": 10.0,
    "departure_search_step_s": 1.0,
    "max_departure_delay_s": 900.0,
    "max_flights": "",
    "vehicle_type": "",
    "regular_vehicle_type": "",
    "priority_vehicle_type": "",
    "capacity_scope": "route_bottleneck",
    "queue_policy": "priority_fifo",
    "default_capacity_per_hour": 60.0,
    "metering_interval_s": 60.0,
    "max_ground_delay_s": 600.0,
    "reject_after_max_delay": True,
    "initial_bucket_fill": True,
    "route_capacity_per_hour": "",
    "origin_capacity_per_hour": "",
    "destination_capacity_per_hour": "",
    "corridor_capacity_per_hour": "",
    "node_capacity_per_hour": "",
    "priority_node_ids": "",
    "medical_priority_od_node_ids": "",
    "fourd_rolling": True,
    "fourd_replan_interval_s": 60.0,
    "fourd_announce_lead_s": 300.0,
    "fourd_commit_horizon_s": 0.0,
    "fourd_optimize_iterations": 240,
    "fourd_optimize_patience": 60,
    "dcb_capacity_per_hour": "auto",
    "dcb_bucket_s": 60.0,
    "dcb_capacity_window_s": 300.0,
    "dcb_horizon_s": 900.0,
    "dcb_release_step_s": 1.0,
    "dcb_metering_interval_s": 5.0,
    "dcb_default_speed_mps": 10.0,
}

DEFAULT_TACTICAL_CONFIG = {
    "corridor_model": "newell",
    "vertiport_model": "newell",
    "intersection_model": "fcfs",
    "idm_time_headway_s": 1.5,
    "idm_min_gap_m": 25.0,
    "idm_accel_mps2": 2.0,
    "idm_decel_mps2": 3.0,
    "idm_delta": 4.0,
}

DEFAULT_CONTINGENCY_CONFIG = {
    "model": "disabled",
    "enabled": False,
    "evaluation_interval_s": 5.0,
    "contingency_count_threshold": 3,
    "closure_duration_s": 60.0,
    "nav_quality_min": 0.45,
    "comm_quality_min": 0.45,
    "wind_speed_max_mps": 15.0,
    "vertical_wind_max_mps": 2.0,
    "temperature_max_c": 45.0,
}

# Strategy key -> (element attribute, coercion) for corridor-like elements.
CORRIDOR_RULE_ATTRS = {
    "control_rule": ("control_rule", str),
    "min_headway_m": ("min_headway_m", float),
    "queue_gap_m": ("queue_gap_m", float),
    "reservation_buffer_s": ("reservation_buffer_s", float),
}

# Strategy key -> (element attribute, coercion) for node elements.
NODE_RULE_ATTRS = {
    "sequencing_rule": ("priority_rule", str),
    "node_occupancy_time_s": ("node_occupancy_time_s", float),
    "node_window_s": ("node_window_s", float),
    "protected_exit_distance_m": ("protected_exit_distance_m", float),
    "protected_zone_timeout_s": ("protected_zone_timeout_s", float),
    "queue_capture_distance_m": ("queue_capture_distance_m", float),
}

# Vertiports use the node resource fields above and also own the following
# rule applied inside their automatically derived terminal zones.
VERTIPORT_RULE_ATTRS = {
    **NODE_RULE_ATTRS,
    "control_rule": ("terminal_control_rule", str),
}

# Per-domain tactical rule resolution used by both the execution layer (the
# tactic constructors + per-element rules) and the public read model
# (snapshots): element attribute first, then the module-level tactical key,
# then the built-in safety net.
TACTICAL_RULE_RESOLUTION = {
    "corridor": ("control_rule", "corridor_model", "newell"),
    "junction": ("priority_rule", "intersection_model", "fcfs"),
    "vertiport": ("terminal_control_rule", "vertiport_model", "newell"),
}

# Node-class keys accepted in <class_defaults>.
_NODE_CLASS_VALUES = {
    "vertiport": 1,
    "intersection": 2,
    "waypoint": 3,
    "diverging_point": 4,
}

# Module-level tactical keys merged into the tactical config section
# (everything in <tactical> except the two per-element subsections).
_ROOT_KEYS = {"strategy_id", "schema_version", "strategic", "tactical", "contingency"}
_TACTICAL_STRUCTURAL_KEYS = {"defaults", "class_defaults", "element_overrides"}

# Allowlists for module-level keys: unknown keys are rejected at merge time
# so a misspelling cannot silently leave the real key at its default.
_TACTICAL_MODULE_KEYS = {
    "corridor_model",
    "vertiport_model",
    "intersection_model",
    "idm_time_headway_s",
    "idm_min_gap_m",
    "idm_accel_mps2",
    "idm_decel_mps2",
    "idm_delta",
}
_CONTINGENCY_MODULE_KEYS = {
    "model",
    "enabled",
    "evaluation_interval_s",
    "contingency_count_threshold",
    "closure_duration_s",
    "nav_quality_min",
    "comm_quality_min",
    "wind_speed_max_mps",
    "vertical_wind_max_mps",
    "temperature_max_c",
}
_STRATEGIC_MODULE_KEYS = {
    "model",
    "planning_horizon_s",
    "separation_time_s",
    "node_separation_time_s",
    "departure_search_step_s",
    "max_departure_delay_s",
    "max_flights",
    "vehicle_type",
    "regular_vehicle_type",
    "priority_vehicle_type",
    "priority_node_ids",
    "medical_priority_od_node_ids",
    "queue_policy",
    "capacity_scope",
    "default_capacity_per_hour",
    "metering_interval_s",
    "max_ground_delay_s",
    "reject_after_max_delay",
    "initial_bucket_fill",
    "route_capacity_per_hour",
    "origin_capacity_per_hour",
    "destination_capacity_per_hour",
    "corridor_capacity_per_hour",
    "node_capacity_per_hour",
    "dcb_capacity_per_hour",
    "dcb_bucket_s",
    "dcb_capacity_window_s",
    "dcb_horizon_s",
    "dcb_release_step_s",
    "dcb_metering_interval_s",
    "dcb_default_speed_mps",
    "fourd_optimize_iterations",
    "fourd_optimize_patience",
    "fourd_rolling",
    "fourd_replan_interval_s",
    "fourd_announce_lead_s",
    "fourd_commit_horizon_s",
}


STRATEGIC_MODEL_VOCAB = {
    "4d_volume",
    "4d_volume_opt",
    "capacity_limited_departure",
    "element_centric_dcb",
    "element_centric_dcb_opt",
}
FOLLOWING_MODEL_VOCAB = {"newell", "idm", "constant_speed"}
INTERSECTION_MODEL_VOCAB = {"fcfs", "uncontrolled"}
CONTINGENCY_MODEL_VOCAB = {"threshold_closure", "disabled"}
CAPACITY_SCOPE_VOCAB = {"origin", "route", "route_bottleneck", "resource_path"}
QUEUE_POLICY_VOCAB = {"fifo", "priority_fifo"}
SUPPORTED_OPERATION_STRATEGY_SCHEMA_VERSIONS = {"2", "2.0"}


# Values that the runtime previously clamped or treated as falsey fallbacks
# are rejected at the input boundary.  This keeps the authored strategy equal
# to the effective strategy and prevents NaN/inf from reaching vehicle or
# resource-control math.
_LOCAL_POSITIVE_PARAMETERS = {
    "min_headway_m",
    "queue_gap_m",
    "node_occupancy_time_s",
    "node_window_s",
    "protected_exit_distance_m",
    "protected_zone_timeout_s",
    "queue_capture_distance_m",
}
_LOCAL_NONNEGATIVE_PARAMETERS = {"reservation_buffer_s"}

# key -> (minimum, minimum_is_inclusive, maximum, integer_only)
_STRATEGIC_NUMERIC_RULES = {
    "planning_horizon_s": (0.0, False, None, False),
    "separation_time_s": (0.0, True, None, False),
    "node_separation_time_s": (0.0, True, None, False),
    "departure_search_step_s": (0.0, False, None, False),
    "max_departure_delay_s": (0.0, True, None, False),
    "max_flights": (0.0, True, None, True),
    "default_capacity_per_hour": (0.0, True, None, False),
    "metering_interval_s": (0.0, False, None, False),
    "max_ground_delay_s": (0.0, True, None, False),
    "dcb_bucket_s": (0.0, False, None, False),
    "dcb_capacity_window_s": (0.0, False, None, False),
    "dcb_horizon_s": (0.0, False, None, False),
    "dcb_release_step_s": (0.0, False, None, False),
    "dcb_metering_interval_s": (0.0, False, None, False),
    "dcb_default_speed_mps": (0.0, False, None, False),
    "fourd_optimize_iterations": (1.0, True, None, True),
    "fourd_optimize_patience": (1.0, True, None, True),
    "fourd_replan_interval_s": (0.0, False, None, False),
    "fourd_announce_lead_s": (0.0, True, None, False),
    "fourd_commit_horizon_s": (0.0, True, None, False),
}
_TACTICAL_NUMERIC_RULES = {
    "idm_time_headway_s": (0.0, False, None, False),
    "idm_min_gap_m": (0.0, True, None, False),
    "idm_accel_mps2": (0.0, False, None, False),
    "idm_decel_mps2": (0.0, False, None, False),
    "idm_delta": (1.0, True, None, False),
}
_CONTINGENCY_NUMERIC_RULES = {
    "evaluation_interval_s": (0.0, False, None, False),
    "contingency_count_threshold": (1.0, True, None, True),
    "closure_duration_s": (0.0, False, None, False),
    "nav_quality_min": (0.0, True, 1.0, False),
    "comm_quality_min": (0.0, True, 1.0, False),
    "wind_speed_max_mps": (0.0, True, None, False),
    "vertical_wind_max_mps": (0.0, True, None, False),
    "temperature_max_c": (None, True, None, False),
}


def load_operation_strategy(path, *, base_dir=None) -> dict:
    """Load and strictly validate an operation-strategy XML or JSON file."""
    resolved = resolve_path(path, base_dir=base_dir)
    extension = os.path.splitext(str(resolved))[1].lower()
    if extension == ".xml":
        tree = ET.parse(resolved)
        root = tree.getroot()
        if root.tag != "operation_strategy":
            raise ValueError(
                "Operation-strategy XML root must be <operation_strategy>, "
                f"not <{root.tag}>: {resolved}"
            )
        strategy = _xml_element_to_dict(root)
    elif extension == ".json":
        with open(resolved, "r", encoding="utf-8") as stream:
            strategy = json.load(stream)
    else:
        raise ValueError(f"Unsupported operation-strategy format: {resolved}")

    if not isinstance(strategy, dict):
        raise ValueError(f"Operation-strategy file has no sections: {resolved}")
    unknown_root = sorted(set(strategy) - _ROOT_KEYS)
    if unknown_root:
        raise ValueError(
            f"Unknown operation-strategy root key(s): {', '.join(unknown_root)}"
        )
    schema_version = str(strategy.get("schema_version", "") or "").strip()
    if schema_version not in SUPPORTED_OPERATION_STRATEGY_SCHEMA_VERSIONS:
        raise ValueError(
            f"Operation-strategy file {resolved} declares unsupported "
            f"schema_version '{schema_version}' (supported: 2.0)."
        )
    if not str(strategy.get("strategy_id", "") or "").strip():
        raise ValueError("Operation-strategy file requires a non-empty strategy_id")
    _validate_strategy_structure(strategy)
    strategic_cfg, tactical_cfg, contingency_cfg = _default_operation_configs()
    merge_strategy_into_configs(strategy, strategic_cfg, tactical_cfg, contingency_cfg)
    validate_effective_models(strategic_cfg, tactical_cfg, contingency_cfg)
    return strategy


def merge_strategy_into_configs(strategy, strategic_cfg, tactical_cfg, contingency_cfg):
    """Merge v2 strategy sections into the runtime's flat layer configs."""
    if not strategy:
        return strategic_cfg, tactical_cfg, contingency_cfg

    strategic = _section(strategy, "strategic")
    if strategic:
        strategic_cfg["model"] = str(strategic.get("model", "") or "").strip().lower()
        strategic_cfg.update(_section(strategic, "parameters"))
        for key in ("capacity_scope", "queue_policy"):
            if key in strategic_cfg:
                strategic_cfg[key] = str(strategic_cfg[key] or "").strip().lower()

    tactical = _section(strategy, "tactical")
    tactical_cfg.update(_section(tactical, "defaults"))
    for key in ("corridor_model", "vertiport_model", "intersection_model"):
        tactical_cfg[key] = str(tactical_cfg.get(key, "") or "").strip().lower()

    contingency = _section(strategy, "contingency")
    if contingency:
        contingency_cfg["model"] = str(
            contingency.get("model", "disabled") or "disabled"
        ).strip().lower()
        contingency_cfg.update(_section(contingency, "parameters"))
    contingency_cfg["enabled"] = contingency_cfg.get("model") != "disabled"
    return strategic_cfg, tactical_cfg, contingency_cfg


def _section(container: dict, key: str) -> dict:
    value = container.get(key, {})
    if value is None or value == "":
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"operation-strategy section '{key}' must be an object")
    return value


def _default_operation_configs():
    return (
        deepcopy(DEFAULT_STRATEGIC_CONFIG),
        deepcopy(DEFAULT_TACTICAL_CONFIG),
        deepcopy(DEFAULT_CONTINGENCY_CONFIG),
    )


def _reject_unknown(actual, allowed, context):
    unknown = sorted(set(actual) - set(allowed))
    if unknown:
        raise ValueError(
            f"Unknown operation-strategy {context} key(s): {', '.join(unknown)}"
        )


def _numeric_error(
    key: str,
    value,
    *,
    minimum: float | None = None,
    minimum_inclusive: bool = True,
    maximum: float | None = None,
    integer: bool = False,
) -> str | None:
    """Return a concise validation error for one numeric parameter."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return f"'{key}' must be numeric, not boolean"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return f"'{key}' must be numeric"
    if not math.isfinite(number):
        return f"'{key}' must be finite"
    if integer and not number.is_integer():
        return f"'{key}' must be an integer"
    if minimum is not None:
        below = number < minimum if minimum_inclusive else number <= minimum
        if below:
            comparator = "at least" if minimum_inclusive else "greater than"
            return f"'{key}' must be {comparator} {minimum:g}"
    if maximum is not None and number > maximum:
        return f"'{key}' must be at most {maximum:g}"
    return None


def _validate_local_numeric_parameters(parameters: dict, context: str) -> None:
    for key in _LOCAL_POSITIVE_PARAMETERS:
        if key not in parameters:
            continue
        error = _numeric_error(
            key,
            parameters[key],
            minimum=0.0,
            minimum_inclusive=False,
        )
        if error:
            raise ValueError(f"operation-strategy {context} parameter {error}")
    for key in _LOCAL_NONNEGATIVE_PARAMETERS:
        if key not in parameters:
            continue
        error = _numeric_error(key, parameters[key], minimum=0.0)
        if error:
            raise ValueError(f"operation-strategy {context} parameter {error}")


def _validate_strategy_structure(strategy: dict) -> None:
    strategic = _section(strategy, "strategic")
    _reject_unknown(strategic, {"model", "parameters"}, "strategic")
    strategic_parameters = _section(strategic, "parameters")
    _reject_unknown(
        strategic_parameters,
        _STRATEGIC_MODULE_KEYS - {"model"},
        "strategic.parameters",
    )
    if strategic_parameters and not str(strategic.get("model", "") or "").strip():
        raise ValueError("operation-strategy strategic.parameters requires strategic.model")

    tactical = _section(strategy, "tactical")
    _reject_unknown(tactical, _TACTICAL_STRUCTURAL_KEYS, "tactical")
    tactical_defaults = _section(tactical, "defaults")
    _reject_unknown(tactical_defaults, _TACTICAL_MODULE_KEYS, "tactical.defaults")

    class_defaults = _section(tactical, "class_defaults")
    element_rule_keys = set(CORRIDOR_RULE_ATTRS) | set(NODE_RULE_ATTRS)
    for class_name, parameters in class_defaults.items():
        if not isinstance(parameters, dict):
            raise ValueError(
                f"operation-strategy tactical class '{class_name}' must be an object"
            )
        context = f"tactical class '{class_name}'"
        normalized_class = str(class_name).strip().lower()
        if normalized_class == "vertiport":
            allowed_keys = set(VERTIPORT_RULE_ATTRS)
        elif normalized_class in _NODE_CLASS_VALUES:
            allowed_keys = set(NODE_RULE_ATTRS)
        else:
            # All non-node class keys refer to authored Corridor classes.  A
            # misspelled/unknown class is rejected later when it matches zero
            # network elements, but node-only fields must not pass this
            # network-independent validation phase.
            allowed_keys = set(CORRIDOR_RULE_ATTRS)
        _reject_unknown(parameters, allowed_keys, context)
        _validate_local_numeric_parameters(parameters, context)

    for index, override in enumerate(
        _as_override_list(tactical.get("element_overrides"))
    ):
        if not isinstance(override, dict):
            raise ValueError(
                f"operation-strategy tactical element override #{index + 1} must be an object"
            )
        if "object_id" in override:
            raise ValueError(
                f"operation-strategy tactical element override #{index + 1} uses the "
                "retired shared-ID key; rename it to 'element_id' (the value is the "
                "element's semantic node_id or corridor_id)"
            )
        _reject_unknown(
            override,
            element_rule_keys | {"element_id"},
            f"tactical element override #{index + 1}",
        )
        element_id = str(override.get("element_id", "") or "").strip()
        if not element_id:
            raise ValueError(
                f"operation-strategy tactical element override #{index + 1} requires element_id"
            )
        if is_legacy_raw_derived_semantic_id(element_id):
            raise ValueError(
                f"operation-strategy tactical element override #{index + 1} uses a "
                "raw-derived structural reference; migrate it to the element's "
                "semantic node_id or corridor_id"
            )
        _validate_local_numeric_parameters(
            override,
            f"tactical element override #{index + 1}",
        )

    contingency = _section(strategy, "contingency")
    _reject_unknown(contingency, {"model", "parameters"}, "contingency")
    contingency_parameters = _section(contingency, "parameters")
    _reject_unknown(
        contingency_parameters,
        _CONTINGENCY_MODULE_KEYS - {"model", "enabled"},
        "contingency.parameters",
    )
    if contingency_parameters and not str(contingency.get("model", "") or "").strip():
        raise ValueError("operation-strategy contingency.parameters requires contingency.model")


def bind_operation_strategy(network, strategy) -> dict:
    """Apply per-element tactical rules from *strategy* onto network elements.

    Class defaults apply first, then element overrides. Only attributes the
    strategy explicitly names are written; everything else keeps its built-in
    default. Returns a summary dict for logging.
    """
    if not strategy:
        return {"class_defaults": 0, "element_overrides": 0}

    tactical = _section(strategy, "tactical")
    class_defaults = tactical.get("class_defaults") or {}
    overrides = _as_override_list(tactical.get("element_overrides"))

    applied_classes = 0
    if isinstance(class_defaults, dict):
        for class_key, params in class_defaults.items():
            if not isinstance(params, dict):
                raise ValueError(
                    f"operation-strategy tactical class '{class_key}' must be an object"
                )
            # A class default that matches no element in this network is
            # fully legal (e.g. a shared strategy naming priority corridors
            # applied to a network without any): it simply binds to zero
            # elements, with no error and no warning.
            applied_classes += _apply_class_defaults(network, str(class_key), params)

    applied_overrides = 0
    for override in overrides:
        if not isinstance(override, dict):
            raise ValueError("operation-strategy tactical element override must be an object")
        if "object_id" in override:
            raise ValueError(
                "operation-strategy tactical element override uses the retired "
                "shared-ID key; rename it to 'element_id'"
            )
        element_id = str(override.get("element_id", "") or "").strip()
        if not element_id:
            raise ValueError("operation-strategy tactical element override requires element_id")
        if is_legacy_raw_derived_semantic_id(element_id):
            raise ValueError(
                "operation-strategy tactical element override uses a raw-derived "
                "structural reference; migrate it to a semantic node_id or corridor_id"
            )
        if _apply_element_override(network, element_id, override):
            applied_overrides += 1
        else:
            raise ValueError(
                f"operation-strategy override references unknown element '{element_id}'"
            )

    _refresh_derived_access_control(network)
    return {"class_defaults": applied_classes, "element_overrides": applied_overrides}


def _as_override_list(raw):
    """Normalize the parsed <element_overrides> block to a list of dicts."""
    if raw in (None, ""):
        return []
    if isinstance(raw, dict):
        element = raw.get("element")
        if element in (None, ""):
            return []
        return element if isinstance(element, list) else [element]
    if isinstance(raw, list):
        return raw
    return []


def _apply_class_defaults(network, class_key, params) -> int:
    normalized = class_key.strip().lower()
    count = 0

    node_type_value = _NODE_CLASS_VALUES.get(normalized)
    if node_type_value is not None:
        attr_map = VERTIPORT_RULE_ATTRS if normalized == "vertiport" else NODE_RULE_ATTRS
        for node in network.nodes.values():
            if int(node.node_type) == node_type_value:
                _apply_params(node, params, attr_map)
                count += 1
        return count

    for corridor in network.corridors.values():
        if str(getattr(corridor, "corridor_type", "")).strip().lower() == normalized:
            _apply_params(corridor, params, CORRIDOR_RULE_ATTRS)
            count += 1
    return count


def _apply_element_override(network, element_id, params) -> bool:
    """Apply one override to EXACTLY one element (a corridor or a node)."""
    corridor = network.find_corridor(element_id)
    if corridor is not None:
        _apply_params(corridor, params, CORRIDOR_RULE_ATTRS)
        return True

    node = network.find_node(element_id)
    if node is not None:
        attr_map = (
            VERTIPORT_RULE_ATTRS
            if int(node.node_type) == _NODE_CLASS_VALUES["vertiport"]
            else NODE_RULE_ATTRS
        )
        _apply_params(node, params, attr_map)
        return True
    return False


def _element_label(element) -> str:
    return str(
        getattr(element, "corridor_id", "") or getattr(element, "node_id", "") or "?"
    )


def _apply_params(element, params, attr_map) -> None:
    for key, value in params.items():
        mapped = attr_map.get(str(key))
        if mapped is None:
            if key != "element_id":
                raise ValueError(
                    f"operation-strategy key '{key}' is not valid for element "
                    f"'{_element_label(element)}'"
                )
            continue
        _validate_rule_value(str(key), value, element)
        attr, coerce = mapped
        if value in (None, ""):
            continue
        if key in {"control_rule", "sequencing_rule"}:
            value = str(value).strip().lower()
        setattr(element, attr, coerce(value))


def _refresh_derived_access_control(network) -> None:
    """Re-derive access control for nodes whose sequencing rule changed.

    A node is access-controlled when its static class marks it a controlled
    element (intersection) or when strategy assigns it an active sequencing
    rule. Airspace zones depend on this flag, so recompute them when binding
    changes any node.
    """
    changed = False
    for node in network.nodes.values():
        rule = str(getattr(node, "priority_rule", "") or "").strip().lower()
        if not rule:
            continue
        controlled = rule not in {"none", "off", "uncontrolled", "disabled"}
        is_intersection = int(node.node_type) == _NODE_CLASS_VALUES["intersection"]
        desired = controlled or is_intersection
        if (
            bool(node.access_controlled) != desired
            and int(node.node_type) != _NODE_CLASS_VALUES["vertiport"]
        ):
            node.access_controlled = desired
            changed = True

    if changed:
        network.recompute_airspace_zones_from_settings()


def _validate_rule_value(key: str, value, element) -> None:
    """Reject per-element rule values that would silently fall back."""
    text = str(value or "").strip().lower()
    if key == "control_rule":
        if text not in FOLLOWING_MODEL_VOCAB:
            raise ValueError(
                f"operation-strategy control_rule '{value}' on element "
                f"'{_element_label(element)}' is not a registered "
                f"following model (known: {sorted(FOLLOWING_MODEL_VOCAB)})"
            )
    elif key == "sequencing_rule":
        if text not in INTERSECTION_MODEL_VOCAB:
            raise ValueError(
                f"operation-strategy sequencing_rule '{value}' on element "
                f"'{_element_label(element)}' is not a registered "
                f"sequencing model (known: {sorted(INTERSECTION_MODEL_VOCAB)})"
            )
    elif key in _LOCAL_POSITIVE_PARAMETERS | _LOCAL_NONNEGATIVE_PARAMETERS:
        _validate_local_numeric_parameters(
            {key: value},
            f"element '{_element_label(element)}'",
        )


def _append_numeric_errors(errors, layer: str, config: dict, rules: dict) -> None:
    for key, (minimum, inclusive, maximum, integer) in rules.items():
        if key not in config:
            continue
        error = _numeric_error(
            key,
            config[key],
            minimum=minimum,
            minimum_inclusive=inclusive,
            maximum=maximum,
            integer=integer,
        )
        if error:
            errors.append(f"{layer} parameter {error}")


def validate_effective_models(strategic_cfg, tactical_cfg, contingency_cfg) -> None:
    """Reject unknown model selections in the MERGED effective configuration."""
    errors = []
    model = str(strategic_cfg.get("model", "") or "").strip().lower()
    if model and model not in STRATEGIC_MODEL_VOCAB:
        errors.append(f"strategic model '{model}' is not a registered strategic model")

    capacity_scope = str(
        strategic_cfg.get("capacity_scope", "route_bottleneck") or ""
    ).strip().lower()
    if capacity_scope not in CAPACITY_SCOPE_VOCAB:
        errors.append(
            f"strategic capacity_scope '{capacity_scope}' is not registered "
            f"(known: {sorted(CAPACITY_SCOPE_VOCAB)})"
        )
    queue_policy = str(
        strategic_cfg.get("queue_policy", "priority_fifo") or ""
    ).strip().lower()
    if queue_policy not in QUEUE_POLICY_VOCAB:
        errors.append(
            f"strategic queue_policy '{queue_policy}' is not registered "
            f"(known: {sorted(QUEUE_POLICY_VOCAB)})"
        )
    _append_numeric_errors(errors, "strategic", strategic_cfg, _STRATEGIC_NUMERIC_RULES)

    from loft.models.vehicle import normalize_vehicle_type

    for key in ("vehicle_type", "regular_vehicle_type", "priority_vehicle_type"):
        value = str(strategic_cfg.get(key, "") or "").strip()
        if not value:
            continue
        try:
            normalize_vehicle_type(value)
        except ValueError as exc:
            errors.append(f"strategic {key}: {exc}")

    dcb_capacity = strategic_cfg.get("dcb_capacity_per_hour", "auto")
    dcb_capacity_text = str(dcb_capacity or "").strip().lower()
    if dcb_capacity_text != "auto":
        numeric_value = dcb_capacity_text
        for prefix in ("svc", "x"):
            if dcb_capacity_text.startswith(prefix):
                numeric_value = dcb_capacity_text[len(prefix) :]
                break
        error = _numeric_error(
            "dcb_capacity_per_hour",
            numeric_value,
            minimum=0.0,
            minimum_inclusive=False,
        )
        if error:
            errors.append(
                f"strategic parameter {error}; use a positive rate, 'auto', "
                "'x<positive-scale>', or 'svc<positive-scale>'"
            )

    for key in ("corridor_model", "vertiport_model"):
        value = str(tactical_cfg.get(key, "newell") or "newell").strip().lower()
        if value not in FOLLOWING_MODEL_VOCAB:
            errors.append(
                f"tactical {key} '{value}' is not a registered following model "
                f"(known: {sorted(FOLLOWING_MODEL_VOCAB)})"
            )
    intersection = str(tactical_cfg.get("intersection_model", "fcfs") or "fcfs").strip().lower()
    if intersection not in INTERSECTION_MODEL_VOCAB:
        errors.append(
            f"tactical intersection_model '{intersection}' is not a registered model "
            f"(known: {sorted(INTERSECTION_MODEL_VOCAB)})"
        )
    _append_numeric_errors(errors, "tactical", tactical_cfg, _TACTICAL_NUMERIC_RULES)
    contingency = str(contingency_cfg.get("model", "disabled") or "disabled").strip().lower()
    if contingency not in CONTINGENCY_MODEL_VOCAB:
        errors.append(
            f"contingency model '{contingency}' is not a registered model "
            f"(known: {sorted(CONTINGENCY_MODEL_VOCAB)})"
        )
    _append_numeric_errors(
        errors,
        "contingency",
        contingency_cfg,
        _CONTINGENCY_NUMERIC_RULES,
    )
    if errors:
        raise ValueError(
            "Invalid effective operation-strategy configuration: " + "; ".join(errors)
        )


def resolve_operation_strategy_configs(cfg, *, config_base_dir=None):
    """Return effective layer configs without requiring a loaded network."""
    strategic_cfg, tactical_cfg, contingency_cfg = _default_operation_configs()
    strategy_file = str(
        cfg.get("input", {}).get("operation_strategy_file", "") or ""
    ).strip()
    if not strategy_file:
        strategic_cfg["strategy_id"] = ""
        return strategic_cfg, tactical_cfg, contingency_cfg

    strategy = load_operation_strategy(strategy_file, base_dir=config_base_dir)
    merge_strategy_into_configs(strategy, strategic_cfg, tactical_cfg, contingency_cfg)
    validate_effective_models(strategic_cfg, tactical_cfg, contingency_cfg)
    strategic_cfg["strategy_id"] = str(strategy.get("strategy_id", "") or "").strip()
    return strategic_cfg, tactical_cfg, contingency_cfg


def apply_operation_strategy(cfg, network, *, config_base_dir=None):
    """Load, merge, and bind the configured optional operation strategy.

    Single entry point shared by all session constructors. Returns the
    ``(strategic_cfg, tactical_cfg, contingency_cfg)`` dicts to hand to
    :class:`~loft.runtime.simulation.AirspaceSimulation`.
    """
    strategic_cfg, tactical_cfg, contingency_cfg = resolve_operation_strategy_configs(
        cfg,
        config_base_dir=config_base_dir,
    )
    strategy_file = str(
        cfg.get("input", {}).get("operation_strategy_file", "") or ""
    ).strip()
    if not strategy_file:
        return strategic_cfg, tactical_cfg, contingency_cfg

    strategy = load_operation_strategy(strategy_file, base_dir=config_base_dir)
    summary = bind_operation_strategy(network, strategy)
    strategy_id = strategic_cfg["strategy_id"]
    identity = f" [strategy_id={strategy_id}]" if strategy_id else ""
    print(
        f"Operation strategy bound{identity}: "
        f"{summary['class_defaults']} elements via class defaults, "
        f"{summary['element_overrides']} element overrides."
    )
    return strategic_cfg, tactical_cfg, contingency_cfg
