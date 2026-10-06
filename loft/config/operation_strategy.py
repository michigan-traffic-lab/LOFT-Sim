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
import warnings
import xml.etree.ElementTree as ET
from copy import deepcopy

from loft.config.loader import _xml_element_to_dict, resolve_path
from loft.core.osm_schema import is_legacy_raw_derived_semantic_id


DEFAULT_STRATEGIC_CONFIG = {
    "model": "",
    "planning_horizon": "",
    "separation_time": 45.0,
    "node_separation_time": 10.0,
    "departure_search_step": 1.0,
    "max_departure_delay": 900.0,
    "max_flights": "",
    "vehicle_type": "",
    "regular_vehicle_type": "",
    "priority_vehicle_type": "",
    "capacity_scope": "route_bottleneck",
    "queue_policy": "priority_fifo",
    "default_capacity_per_hour": 60.0,
    # The width of the release BURST this controller permits, in seconds; it
    # is not an evaluation cadence. ``step()`` runs on every simulation step
    # and has no interval gate, and the value is read in exactly two places,
    # both burst-related: the token bucket's window and its initial fill. It
    # was named ``metering_interval`` and documented as "interval between
    # release evaluations", so raising it from 60 to 600 on a 60/h route took
    # the burst cap from 1 token to 10 -- the operator asked for smoother
    # releases and got a 10-flight burst. The name now says what the value
    # does.
    "burst_window": 60.0,
    "max_ground_delay": 600.0,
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
    "fourd_replan_interval": 60.0,
    "fourd_announce_lead": 300.0,
    "fourd_commit_horizon": 0.0,
    "fourd_optimize_iterations": 240,
    "fourd_optimize_patience": 60,
    "dcb_capacity_per_hour": "auto",
    "dcb_capacity_window": 300.0,
    "dcb_horizon": 900.0,
    "dcb_release_step": 1.0,
    "dcb_metering_interval": 5.0,
    "dcb_default_speed": 10.0,
    # Batch element-centric DCB with order optimization (``dcb_heur``/
    # ``dcb_opt``). All three are read by
    # AirspaceSimulation._build_preflight_dcb_schedule and were reachable ONLY
    # by handing the simulation a strategic_planning_cfg dict in-process, which
    # is what the published sweep does. Authoring any of them in
    # operation_strategy.xml was rejected as an unknown key, so a 1.0 user
    # could not write down the DCB Heur. configuration the paper reports. That
    # is also why nobody noticed: the one caller that uses them never crosses
    # the input boundary.
    #
    # Both spreading keys default to the values that leave the run identical to
    # one that never mentions them: the target is the switch, and 0 disables
    # spreading outright (_spread_release returns the earliest quota-feasible
    # release when either the target or the budget is 0).
    "dcb_opt_smoothing_weight": 0.0,
    "dcb_opt_spread_target": 0.0,
    # 240 s is the live default, and it is a budget rather than a threshold:
    # the delay the spreading rule may ADD on top of what the quota already
    # requires. A request that exhausts it is still admitted, just less evenly
    # spaced. Returns saturate there -- 480 s moves the resulting
    # fifth-percentile gap by under 2 % at every beta -- and it sits well
    # inside the 900 s max_departure_delay, which is the constraint that
    # actually decides whether a flight is served. See commit 66d8b2a.
    #
    # It has no effect at all unless dcb_opt_spread_target is positive, so this
    # non-zero default cannot move a run that does not ask for spreading.
    "dcb_opt_spread_tolerance": 240.0,
}

DEFAULT_TACTICAL_CONFIG = {
    "corridor_model": "newell",
    "vertiport_model": "newell",
    "intersection_model": "fcfs",
    "idm_time_headway": 1.5,
    "idm_min_gap": 25.0,
    "idm_accel": 2.0,
    "idm_decel": 3.0,
    "idm_delta": 4.0,
}

DEFAULT_CONTINGENCY_CONFIG = {
    "model": "disabled",
    "enabled": False,
    "evaluation_interval": 5.0,
    "contingency_count_threshold": 3,
    "closure_duration": 60.0,
    "nav_quality_min": 0.45,
    "comm_quality_min": 0.45,
    "wind_speed_max": 15.0,
    "vertical_wind_max": 2.0,
    "temperature_max": 45.0,
}

# Strategy key -> (element attribute, coercion) for corridor-like elements.
# Authored key and runtime attribute share ONE canonical spelling; the only
# pair that still differs is sequencing_rule -> priority_rule below.
CORRIDOR_RULE_ATTRS = {
    "control_rule": ("control_rule", str),
    "min_headway": ("min_headway", float),
    "queue_gap": ("queue_gap", float),
    "reservation_buffer": ("reservation_buffer", float),
}

# Strategy key -> (element attribute, coercion) for node elements.
NODE_RULE_ATTRS = {
    "sequencing_rule": ("priority_rule", str),
    "node_occupancy_time": ("node_occupancy_time", float),
    "node_window": ("node_window", float),
    "protected_exit_distance": ("protected_exit_distance", float),
    "protected_zone_timeout": ("protected_zone_timeout", float),
    "queue_capture_distance": ("queue_capture_distance", float),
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
    "idm_time_headway",
    "idm_min_gap",
    "idm_accel",
    "idm_decel",
    "idm_delta",
}
_CONTINGENCY_MODULE_KEYS = {
    "model",
    "enabled",
    "evaluation_interval",
    "contingency_count_threshold",
    "closure_duration",
    "nav_quality_min",
    "comm_quality_min",
    "wind_speed_max",
    "vertical_wind_max",
    "temperature_max",
}
_STRATEGIC_MODULE_KEYS = {
    "model",
    "planning_horizon",
    "separation_time",
    "node_separation_time",
    "departure_search_step",
    "max_departure_delay",
    "max_flights",
    "vehicle_type",
    "regular_vehicle_type",
    "priority_vehicle_type",
    "priority_node_ids",
    "medical_priority_od_node_ids",
    "queue_policy",
    "capacity_scope",
    "default_capacity_per_hour",
    "burst_window",
    "max_ground_delay",
    "reject_after_max_delay",
    "initial_bucket_fill",
    "route_capacity_per_hour",
    "origin_capacity_per_hour",
    "destination_capacity_per_hour",
    "corridor_capacity_per_hour",
    "node_capacity_per_hour",
    "dcb_capacity_per_hour",
    "dcb_capacity_window",
    "dcb_horizon",
    "dcb_release_step",
    "dcb_metering_interval",
    "dcb_default_speed",
    "dcb_opt_smoothing_weight",
    "dcb_opt_spread_target",
    "dcb_opt_spread_tolerance",
    "fourd_optimize_iterations",
    "fourd_optimize_patience",
    "fourd_rolling",
    "fourd_replan_interval",
    "fourd_announce_lead",
    "fourd_commit_horizon",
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
    "min_headway",
    "queue_gap",
    "node_occupancy_time",
    "node_window",
    "protected_exit_distance",
    "protected_zone_timeout",
    "queue_capture_distance",
}
_LOCAL_NONNEGATIVE_PARAMETERS = {"reservation_buffer"}

# key -> (minimum, minimum_is_inclusive, maximum, integer_only)
#
# Seven minimums here -- departure_search_step, burst_window and the five
# dcb_* keys -- are the floor the RUNTIME was already enforcing with a silent
# ``max(floor, ...)`` while this table accepted anything positive, so
# authoring ``dcb_release_step = 0.25`` was accepted here
# and run as 1.0 -- the authored strategy was not the effective strategy, which
# is the one thing this table exists to guarantee.  The numbers are copied from
# those clamps rather than chosen: no configuration that loaded before this
# change loads differently after it, and no run moves.  The same argument as
# ``fourd_optimize_patience`` below, which has carried it since the day the
# search loop's ``max(1, patience)`` was found.
_STRATEGIC_NUMERIC_RULES = {
    "planning_horizon": (0.0, False, None, False),
    "separation_time": (0.0, True, None, False),
    "node_separation_time": (0.0, True, None, False),
    # PreflightScheduler: ``self.departure_search_step = max(0.1, ...)``.
    "departure_search_step": (0.1, True, None, False),
    "max_departure_delay": (0.0, True, None, False),
    "max_flights": (0.0, True, None, True),
    "default_capacity_per_hour": (0.0, True, None, False),
    # CapacityMeteringPolicy: ``self.burst_window_s = max(0.2, ...)``.
    "burst_window": (0.2, True, None, False),
    "max_ground_delay": (0.0, True, None, False),
    # DemandCapacityBalancingPolicy clamped all five of these in __init__.
    "dcb_capacity_window": (1.0, True, None, False),
    "dcb_horizon": (1.0, True, None, False),
    "dcb_release_step": (1.0, True, None, False),
    "dcb_metering_interval": (0.5, True, None, False),
    "dcb_default_speed": (0.5, True, None, False),
    # The batch DCB optimizer's three levers. 0 is meaningful and authorable
    # for all three -- it is how each is switched off -- so the minimum is
    # inclusive, as with fourd_optimize_iterations below.
    #
    # No maximum on the target. It is a fraction of an element's ideal uniform
    # headway W_e / q_e, and 1.0 is "one full headway from the nearest
    # committed neighbour", not a ceiling: a value above 1 asks for spacing
    # stricter than uniform, which the solver honours or gives up on within the
    # budget. Rejecting it would be inventing a bound the model does not have.
    "dcb_opt_smoothing_weight": (0.0, True, None, False),
    "dcb_opt_spread_target": (0.0, True, None, False),
    "dcb_opt_spread_tolerance": (0.0, True, None, False),
    # 0 is a meaningful, authorable value: "order search disabled, book in the
    # sequential FCFS order".  It used to be rejected here and silently
    # promoted to 240 by the runtime's ``or 240`` fallback; the runtime now
    # honours an explicit 0, so the input boundary must let it through.
    "fourd_optimize_iterations": (0.0, True, None, True),
    # Patience keeps its minimum of 1: the search loop clamps with
    # ``max(1, patience)``, so a 0 here would be silently clamped rather than
    # honoured.  Reject it instead.
    "fourd_optimize_patience": (1.0, True, None, True),
    "fourd_replan_interval": (0.0, False, None, False),
    "fourd_announce_lead": (0.0, True, None, False),
    "fourd_commit_horizon": (0.0, True, None, False),
}
_TACTICAL_NUMERIC_RULES = {
    "idm_time_headway": (0.0, False, None, False),
    "idm_min_gap": (0.0, True, None, False),
    "idm_accel": (0.0, False, None, False),
    "idm_decel": (0.0, False, None, False),
    "idm_delta": (1.0, True, None, False),
}
_CONTINGENCY_NUMERIC_RULES = {
    "evaluation_interval": (0.0, False, None, False),
    "contingency_count_threshold": (1.0, True, None, True),
    "closure_duration": (0.0, False, None, False),
    "nav_quality_min": (0.0, True, 1.0, False),
    "comm_quality_min": (0.0, True, 1.0, False),
    "wind_speed_max": (0.0, True, None, False),
    "vertical_wind_max": (0.0, True, None, False),
    "temperature_max": (None, True, None, False),
}


class RetiredStrategyFormWarning(UserWarning):
    """An operation-strategy XML file writes its values as element text.

    A ``UserWarning`` rather than a ``DeprecationWarning`` because Python hides
    the latter outside ``__main__``, and the reader is whoever runs
    ``loft-sim``, not a library caller.
    """


#: Files already warned about, so one run that loads the same strategy several
#: times (validate, resolve, bind) prints the warning once.
_ELEMENT_TEXT_FORM_WARNED: set[str] = set()


def _first_element_text_tag(root) -> str | None:
    for element in root.iter():
        if (element.text or "").strip():
            return str(element.tag)
    return None


def _warn_element_text_form(resolved, tag: str) -> None:
    key = os.path.normcase(os.path.abspath(str(resolved)))
    if key in _ELEMENT_TEXT_FORM_WARNED:
        return
    _ELEMENT_TEXT_FORM_WARNED.add(key)
    warnings.warn(
        f"{resolved} writes operation-strategy values as element text (first "
        f"at <{tag}>). That form is retired: schema/operation_strategy.xsd "
        "rejects it and a future release may stop loading it. The file still "
        "loads with the same values. Convert it to the attribute form: "
        '<operation_strategy strategy_id="..." schema_version="2.0"><strategic '
        'model="4d_volume"><parameters planning_horizon="600"/></strategic>'
        "</operation_strategy>.",
        RetiredStrategyFormWarning,
        stacklevel=3,
    )


def load_operation_strategy(path, *, base_dir=None) -> dict:
    """Load and strictly validate an operation-strategy XML or JSON file."""
    resolved = resolve_path(path, base_dir=base_dir)
    extension = os.path.splitext(str(resolved))[1].lower()
    element_text_tag = None
    if extension == ".xml":
        tree = ET.parse(resolved)
        root = tree.getroot()
        if root.tag != "operation_strategy":
            raise ValueError(
                "Operation-strategy XML root must be <operation_strategy>, "
                f"not <{root.tag}>: {resolved}"
            )
        # The element-text form (<strategy_id>x</strategy_id>,
        # <parameters><planning_horizon>600</planning_horizon></parameters>)
        # parses to the same dict as the attribute form, so it still loads; it
        # is only flagged, because rejecting it would break existing files.
        element_text_tag = _first_element_text_tag(root)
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
    if element_text_tag is not None:
        _warn_element_text_form(resolved, element_text_tag)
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


#: Retired operation-strategy keys and what replaced them. Naming a dead key
#: in order to reject it is the point of this table.
_RENAMED_STRATEGY_KEYS = {
    # Both retired in the same change, for the same reason: a fixed distance
    # decided which elements got checked, and every fixed distance is wrong on
    # a long enough mission.
    "dcb_backpressure_horizon": (
        "nothing -- it is gone. It capped how far downstream a congested "
        "element could be and still defer an admission, first at one capacity "
        "bucket (60 s, which discarded 89 % of the congestion signal) and then "
        "at the projection horizon (900 s, which a 30-minute mission outruns). "
        "EVERY element on a request's path is checked now, however far along "
        "it sits: the path is finite, it is exactly the set of elements the "
        "flight enters, and it needs no tuning as missions get longer"
    ),
    "dcb_bucket": (
        "nothing -- it is gone. Capacity has been a rolling window "
        "(dcb_capacity_window, 300 s by default) since the count-based "
        "envelope replaced fixed buckets, and this key's only remaining "
        "effect was to floor dcb_horizon, which the shipped default never "
        "reached. Set dcb_capacity_window to size the envelope window and "
        "dcb_horizon to set how far ahead releases are searched"
    ),
    "metering_interval": (
        "burst_window -- it was never a cadence. step() runs every simulation "
        "step with no interval gate; the value is the token bucket's window "
        "and initial fill, so raising it permits BIGGER release bursts, not "
        "smoother ones"
    ),
}


def _reject_unknown(actual, allowed, context):
    unknown = sorted(set(actual) - set(allowed))
    if unknown:
        renamed = [key for key in unknown if key in _RENAMED_STRATEGY_KEYS]
        hint = "".join(
            f" '{key}' was renamed to {_RENAMED_STRATEGY_KEYS[key]}."
            for key in renamed
        )
        raise ValueError(
            f"Unknown operation-strategy {context} key(s): {', '.join(unknown)}"
            + hint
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

    class_defaults = _class_defaults_map(tactical.get("class_defaults"))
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
    class_defaults = _class_defaults_map(tactical.get("class_defaults"))
    overrides = _as_override_list(tactical.get("element_overrides"))

    applied_classes = 0
    if isinstance(class_defaults, dict):
        for class_key, params in class_defaults.items():
            if not isinstance(params, dict):
                raise ValueError(
                    f"operation-strategy tactical class '{class_key}' must be an object"
                )
            # A class default that matches no element in this network is
            # fully legal (e.g. a shared strategy naming vertiport_terminal
            # ways applied to a network without any): it simply binds to zero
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


def _class_defaults_map(raw):
    """Normalize ``<class_defaults>`` into ``{class_name: {key: value}}``.

    Canonical shape — repeated attribute-style rows, consistent with
    ``<element_overrides>``::

        <class_defaults>
          <class name="priority" control_rule="newell" min_headway="50"/>
          <class name="intersection" sequencing_rule="fcfs" node_window="10"/>
        </class_defaults>

    ``name`` selects either a corridor class -- the canonical structural
    ``way_type`` (``corridor`` / ``vertiport_terminal``) -- or a node class
    (vertiport / intersection / waypoint / diverging_point). Way classes are
    matched by ``way_type`` only; no label ever selects a class.
    """
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("operation-strategy tactical class_defaults must be an object")
    rows = raw.get("class")
    if rows in (None, ""):
        extra = sorted(key for key in raw if key != "class")
        if extra:
            raise ValueError(
                "operation-strategy <class_defaults> holds attribute-style rows: "
                '<class name="priority" control_rule="newell" .../>. Unexpected '
                f"child element(s)/attribute(s): {', '.join(extra)}"
            )
        return {}
    if sorted(key for key in raw if key != "class"):
        raise ValueError(
            "operation-strategy <class_defaults> only contains <class .../> rows"
        )
    classes: dict[str, dict] = {}
    for index, row in enumerate(rows if isinstance(rows, list) else [rows]):
        if not isinstance(row, dict):
            raise ValueError(
                f"operation-strategy tactical class row #{index + 1} is not an "
                'attribute-style row: <class name="priority" control_rule="newell"/>'
            )
        class_name = str(row.get("name", "") or "").strip()
        if not class_name:
            raise ValueError(
                f"operation-strategy tactical class row #{index + 1} requires a name"
            )
        if class_name in classes:
            raise ValueError(
                f"operation-strategy tactical class {class_name!r} is declared twice"
            )
        classes[class_name] = {
            str(key): value for key, value in row.items() if key != "name"
        }
    return classes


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
        if str(getattr(corridor, "way_type", "")).strip().lower() == normalized:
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
