import json
import math
import os
import warnings
import xml.etree.ElementTree as ET
from copy import deepcopy

from loft.core.arrival import expected_rate_per_sec, normalize_arrival_model
from loft.core.osm_schema import is_legacy_raw_derived_semantic_id

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_SCENARIO_DIR = os.path.join(BASE_DIR, "example", "scenarios", "default")
CONFIG_DIR = os.path.join(DEFAULT_SCENARIO_DIR, "config")

# A demand document is a list of flows and nothing else.
#
# Two singleton blocks used to sit beside ``<flows>``, and both are retired.
#
# ``<traffic arrival_rate="...">`` fed an aggregate last resort that fired when
# a scenario resolved to no flows, synthesising demand over randomly chosen
# vertiport OD pairs. With its 1000 veh/h default that turned "you mistyped
# ``<flows>``" into "a run completed" on numbers nobody authored. A scenario
# with no flows now runs empty, which is what SUMO does and what a typo should
# look like; generating demand without authoring it belongs in a deliberate
# random-trip generator, not in a recovery path.
#
# ``<demand_defaults>`` restated the flow schema's own defaults once for the
# whole file. A schema attribute already has a default, so the element only
# ever expressed "the default is something else here" -- a second place to look
# when reading a flow row. A document that wants a different vehicle defines a
# vehicle type and references it, exactly as SUMO's ``vType`` works. The
# defaults themselves are ``FLOW_ATTRIBUTE_DEFAULTS``.
DEFAULT_DEMAND_CONFIG: dict = {}

# These two default input paths are repository-relative and therefore only
# meaningful from a source checkout. An installed wheel carries ``loft/`` and
# nothing else -- ``example/`` is not package data -- so running with no
# ``-c/--config`` from an installed copy cannot find them. That used to end in a
# bare ``FileNotFoundError`` naming a path built by joining a config directory
# onto a repo-relative path, which told the user nothing. ``_require_scenario``
# below turns that into an actionable message; keep the two in step if these
# paths change.
DEFAULT_SIMULATION_CONFIG = {
    "input": {
        "network_file": "example/scenarios/default/network/airspace_network_enriched.osm",
        "demand_file": "example/scenarios/default/config/demand_config.xml",
        "background_osm_file": "",
        "additional_file": "",
        "infrastructure_file": "",
        "operation_strategy_file": "",
    },
    "runtime": {
        "gui": True,
        "random_seed": 2002,
        "randomize_seed": False,
    },
    # Unit convention: SI base units are implicit and carry no key suffix
    # (seconds, metres, m/s, kg, Hz, W, J, degrees for angles).  A key only
    # carries a unit suffix when the value is NOT in the default unit, and
    # that suffix is spelled out in full (``arrival_rate_per_hour``).  The
    # documentation tables in doc/configuration carry the unit of every key.
    "time": {
        "begin": 0.0,
        "step": 0.2,
        "end": "",
        "total_duration": 3600,
    },
    "vehicle": {
        "vehicle_type": "hybrid",
        "cruise_speed": 17.0,
        "climb_rate_threshold": 0.5,
        "flight_mode_hysteresis": 0.1,
        "planned_vertical_slope_threshold": 0.01,
    },
    "separation": {
        "safe_headway": 90.0,
        "stop_distance": 15.0,
        "stop_line_offset": 40.0,
        "queue_capture_distance": 5.0,
        "protected_exit_distance": 25.0,
        "protected_zone_timeout": 20.0,
        "node_occupancy_time": 2.0,
        "queue_gap": 90.0,
        "geofencing_buffer": 40.0,
        # Spatial radius of each airspace-unit control zone around its node.
        # intersection_control_radius should equal stop_line_offset so that
        # the zone boundary coincides with the FCFS stop line.
        "intersection_control_radius": 40.0,
        "vertiport_terminal_distance": 50.0,
        "vertiport_terminal_time": 5.0,
        "vertiport_clearance_altitude": 30.0,
    },
    "estimation": {
        "update_rate": 5.0,
        "position_bias_std": 0.5,
        "altitude_bias_std": 0.2,
        # Complementary-filter time constants, in seconds. They were
        # per-SAMPLE blend weights, so the filter's response depended on
        # ``update_rate``: the same configuration smoothed over 0.74 s at 5 Hz
        # and 3.7 s at 1 Hz, and the heading estimate (the one state that is
        # not dead-reckoned) lagged 6.7 deg at 5 Hz and 32.9 deg at 1 Hz.
        # ``alpha = 1 - exp(-dt / tau)`` at use, which is the convention
        # ``corridor_six_dof``'s corridor-tracking blend already follows.
        # Defaults are the round-trip of the historical 0.45 / 0.35 / 0.30
        # per-sample gains at the 5 Hz default rate.
        "position_filter_time_constant": 0.3345393472588937,
        "speed_filter_time_constant": 0.4642709646291456,
        "heading_filter_time_constant": 0.5607346504114258,
    },
    "guidance": {
        "control_update_rate": 5.0,
        "lateral_error_gain": 0.06,
        "vertical_error_gain": 0.2,
        "heading_time_constant": 2.0,
        "newell_time_shift": 1.0,
    },
    # Scenario-global integration settings only. Every per-vehicle dynamics
    # parameter (inertia, drag, attitude limits, ...) is a field of the vehicle
    # type's profile and is set with a <vType> row in demand_config.xml; see
    # _RETIRED_VEHICLE_PROFILE_KEYS for why they are not accepted here.
    "dynamics": {
        "update_rate": 20.0,
        # Reaches every vehicle type's dynamics, where it cancels out of the
        # translational force balance and so shapes only the attitude response.
        "gravity": 9.80665,
    },
    "environment": {
        "mean_wind_x": 1.5,
        "mean_wind_y": 0.5,
        "base_density": 1.225,
        "base_temperature": 15.0,
        "density_scale_height": 8500.0,
        "temperature_lapse": 0.0065,
        "gust_amplitude_ratio": 0.35,
        "gust_frequency": 0.0083333333,
        "gust_spatial_frequency_xy": 0.001,
        "vertical_wind_amplitude": 0.1,
        "vertical_wind_spatial_frequency_xy": 0.0005,
        "vicinity_radius": 75.0,
        "nav_quality_altitude_slope": 0.0008,
        "nav_quality_density_penalty": 0.004,
        "min_nav_quality": 0.4,
        "comm_quality_wind_penalty": 0.15,
        "comm_quality_density_penalty": 0.006,
        "min_comm_quality": 0.3,
    },
    # Scenario-global rates only; none of them is a vehicle's envelope. Each
    # vehicle type's profile carries its own climb, descent and turn limits
    # (and every other performance parameter), set with a <vType> row in
    # demand_config.xml; see _RETIRED_VEHICLE_PROFILE_KEYS.
    "performance": {
        # The vertical rate of the strategic vertiport pad-hold estimate (the
        # smaller of the two), which the 4D pre-flight scheduler and DCB pad
        # capacity consume: netops.travel_time.interface_traversal_hold_s.
        "max_climb_rate": 4.0,
        "max_descent_rate": 3.0,
        # Read only by the load-time smoothing curvature warning,
        # network._warn_on_infeasible_curvature.
        "max_turn_rate": 20.0,
    },
    "uncertainty": {
        "nav": {
            "position_error_std": 2.0,
            "velocity_error_std": 0.5,
            "altitude_error_std": 3.0,
        },
        "control": {
            "speed_noise_std": 0.2,
            "vertical_speed_noise_std": 0.1,
        },
        "comm": {
            "latency_mean": 1.0,
            "latency_std": 0.2,
            "packet_loss_prob": 0.05,
            "update_rate": 5.0,
        },
        "surv": {
            "enabled": False,
            "coverage_corridor_ids": "",
            "update_rate": 5.0,
            "latency_mean": 0.5,
            "latency_std": 0.1,
            "detection_probability": 0.95,
            "position_error_std": 2.0,
            "velocity_error_std": 0.5,
            "altitude_error_std": 3.0,
        },
    },
    "visualization": {
        "color_mode": "flight_state",
    },
    "map_context": {
        "place_name": "North Campus, Ann Arbor, USA",
        "building_safe_buffer": 15.0,
        "building_path_buffer": 30.0,
        "default_building_height": 30.0,
    },
    # Every row's path attribute is ``file`` and its sampling window is
    # ``begin`` / ``end`` / ``interval``: SUMO's own per-output definition
    # shape (``<edgeData id="..." file="..." begin="..." end="..."
    # period="..."/>`` in an additional file).  ``interval`` is the owner's
    # spelling of what SUMO calls ``period``.
    "output": {
        "summary_output": {
            "file": "",
            "begin": "",
            "end": "",
            "interval": 60.0,
        },
        "fcd_output": {
            "file": "",
            "begin": "",
            "end": "",
            "interval": 1.0,
        },
        "tripinfo_output": {
            "file": "",
            "begin": "",
            "end": "",
        },
        "corridor_output": {
            "file": "",
            "begin": "",
            "end": "",
            "interval": 60.0,
        },
        "element_output": {
            "file": "",
            "begin": "",
            "end": "",
            "interval": 60.0,
        },
        "safety_metrics_output": {
            "file": "",
            "begin": "",
            "end": "",
            "separation_threshold": "",
        },
        "preflight_schedule": {
            "file": "",
        },
    },
}

#: The canonical ``<output>`` record kinds, in the order they are written to a
#: generated configuration.  The element NAME **is** the kind, SUMO-style
#: (``<summary-output .../>``, ``<fcd-output .../>``, ``<tripinfo-output .../>``
#: in a ``.sumocfg``); there is no ``kind`` attribute.  Each kind is named after
#: the ROOT TAG of the document it writes, which is the one rule that produces
#: all seven names — see ``loft/output/writers.py``.
OUTPUT_KINDS = tuple(DEFAULT_SIMULATION_CONFIG["output"])

#: The path attribute of an ``<output>`` row, matching SUMO's own per-output
#: definitions (``<edgeData file="..."/>``).  ``value`` is the ``.sumocfg``
#: OPTION spelling and is deliberately not used here: an output row carries
#: several parameters, so it is a record, not an option.
OUTPUT_PATH_KEY = "file"

#: The sampling-window parameters each output kind actually honours.  An output
#: that supports only some of them REJECTS the others by name rather than
#: accepting and ignoring them:
#:
#: * the four periodic writers sample the fleet, so all three apply;
#: * ``tripinfo_output`` writes one row per completed mission, so the window
#:   filters on completion time and there is no interval to set;
#: * ``safety_metrics_output`` accumulates every tick and writes ONE aggregate
#:   at close, so the window bounds what is accumulated and there is likewise
#:   no interval;
#: * ``preflight_schedule`` is resolved before the clock advances, so it has no
#:   window at all.
OUTPUT_WINDOW_KEYS = {
    "summary_output": ("begin", "end", "interval"),
    "fcd_output": ("begin", "end", "interval"),
    "tripinfo_output": ("begin", "end"),
    "corridor_output": ("begin", "end", "interval"),
    "element_output": ("begin", "end", "interval"),
    "safety_metrics_output": ("begin", "end"),
    "preflight_schedule": (),
}

#: Retired ``<output>`` kind names, mapped to their replacement element name.
#: The rename made the element name the kind, so the three that correspond to a
#: SUMO option took SUMO's own name and ``safety_metrics`` joined the ``_output``
#: family its own document root tag already used.
_RETIRED_OUTPUT_KINDS = {
    "summary": "summary_output",
    "fcd": "fcd_output",
    "tripinfo": "tripinfo_output",
    "safety_metrics": "safety_metrics_output",
}

#: Dotted simulation-config keys that must be strictly greater than the given
#: bound, enforced by :func:`validate_simulation_config` and emitted as
#: ``xs:minExclusive`` facets by ``tools/generate_xsd.py``.
SIMULATION_EXCLUSIVE_MINIMUMS = {
    "time.step": 0.0,
    "vehicle.cruise_speed": 0.0,
    "vehicle.climb_rate_threshold": 0.0,
    "separation.safe_headway": 0.0,
    "separation.queue_gap": 0.0,
    "guidance.control_update_rate": 0.0,
    "dynamics.update_rate": 0.0,
}

#: Dotted simulation-config keys that must not be negative. ``time.begin`` is an
#: absolute simulation time, and no absolute time is negative (it used to carry
#: an exclusive minimum of -1.0, which let a start time of -0.5 s validate).
SIMULATION_NONNEGATIVE_KEYS = (
    "time.begin",
    "vehicle.flight_mode_hysteresis",
    "vehicle.planned_vertical_slope_threshold",
    "separation.vertiport_terminal_distance",
    "separation.vertiport_terminal_time",
    "separation.vertiport_clearance_altitude",
)

#: The values ``visualization.color_mode`` can take: the two branches
#: ``Drone.color`` in ``loft/core/agent.py`` implements. Any other string used
#: to load and then paint every vehicle the same fallback blue, so it is
#: rejected at load time, and ``tools/generate_xsd.py`` emits this set as the
#: schema's enumeration.
VISUALIZATION_COLOR_MODES = ("flight_state", "layer")

_RETIRED_SIMULATION_KEYS = {
    "network_file", "demand_file", "additional_file", "gui", "random_seed",
    "time_step", "total_duration", "drone_speed", "vehicle_type",
    "waiting_speed_threshold", "climb_rate_threshold", "safe_headway_dist",
    "stop_distance", "stop_line_offset", "queue_capture_distance",
    "protected_exit_distance", "protected_zone_timeout", "node_occupancy_time",
    "queue_gap", "estimation_update_rate", "guidance_update_rate",
    "dynamics_update_rate", "env_mean_wind_x", "env_mean_wind_y",
    "env_vicinity_radius", "uncertainty_enabled", "nav_pos_error_std",
    "nav_vel_error_std", "nav_alt_error_std", "ctrl_speed_noise_std",
    "ctrl_vertical_speed_noise_std", "comm_latency_mean", "comm_latency_std",
    "comm_packet_loss_prob", "comm_update_rate", "vis_cat", "last_resort",
    "strategic_planning", "tactical", "contingency",
    # The nine reproduction pins. Each restored a measured defect so that the
    # published case study kept reproducing the numbers it was printed with.
    # They are gone from this branch: only the corrected path exists now, so
    # there is nothing left for a pin to select. See _ARCHIVE_BRANCH_HINT.
    "legacy",
}

#: The branch that still carries the nine ``<legacy>`` reproduction pins, named
#: in the rejection message so a config that sets one has somewhere to go.
_ARCHIVE_BRANCH_HINT = (
    "The <legacy> reproduction pins are removed: this simulator has only the "
    "corrected behaviour, so no configuration can select the old one. To "
    "reproduce the numbers published in the paper, check out the branch "
    "'archive/paper-reproduction', which is frozen with the pins in place."
)

#: Per-vehicle parameters that simulation_config.xml used to accept, mapped to
#: the <vType> attribute that sets each one. They never took effect: the models
#: read ``profile.get(key, settings...)``, and register_vehicle_profile
#: guarantees every registered profile is complete (a built-in defines every
#: field, a new type must, an override merges onto a complete profile), so the
#: settings fallback could not be reached, for any vehicle type. A value set
#: here was loaded and then ignored in silence. Vehicle parameters now have ONE
#: home, the vehicle type's profile, and the loader names it when one of these
#: is set. ``min_ground_speed`` was the fallback for the profile field
#: ``min_airspeed``, hence the one rename. The scenario-global keys these
#: sections still carry are commented in DEFAULT_SIMULATION_CONFIG.
_RETIRED_VEHICLE_PROFILE_KEYS = {
    ("performance", "mass"): "mass",
    ("performance", "payload"): "payload",
    ("performance", "battery_capacity"): "battery_capacity",
    ("performance", "max_speed_factor"): "max_speed_factor",
    ("performance", "min_ground_speed"): "min_airspeed",
    ("performance", "max_accel"): "max_accel",
    ("performance", "max_decel"): "max_decel",
    ("performance", "max_vertical_accel"): "max_vertical_accel",
    ("performance", "speed_response_time_constant"): "speed_response_time_constant",
    (
        "performance",
        "vertical_speed_response_time_constant",
    ): "vertical_speed_response_time_constant",
    ("performance", "hover_power"): "hover_power",
    ("performance", "quadratic_speed_power_coeff"): "quadratic_speed_power_coeff",
    ("performance", "cubic_speed_power_coeff"): "cubic_speed_power_coeff",
    ("performance", "climb_power_coeff"): "climb_power_coeff",
    ("performance", "turn_power_coeff"): "turn_power_coeff",
    ("dynamics", "inertia_xx"): "inertia_xx",
    ("dynamics", "inertia_yy"): "inertia_yy",
    ("dynamics", "inertia_zz"): "inertia_zz",
    ("dynamics", "reference_area"): "reference_area",
    ("dynamics", "drag_coefficient_x"): "drag_coefficient_x",
    ("dynamics", "drag_coefficient_y"): "drag_coefficient_y",
    ("dynamics", "drag_coefficient_z"): "drag_coefficient_z",
    ("dynamics", "max_control_accel"): "max_control_accel",
    ("dynamics", "attitude_time_constant"): "attitude_time_constant",
    ("dynamics", "attitude_damping_ratio"): "attitude_damping_ratio",
    ("dynamics", "max_roll"): "max_roll",
    ("dynamics", "max_pitch"): "max_pitch",
    ("dynamics", "max_body_rate"): "max_body_rate",
}

_RETIRED_SIMULATION_NESTED_KEYS = {
    *_RETIRED_VEHICLE_PROFILE_KEYS,
    ("input", "operating_policy_file"),
    ("vehicle", "waiting_speed_threshold_mps"),
    # Per-SAMPLE complementary-filter blend weights, replaced by time
    # constants in seconds: a weight per sample makes the filter's response
    # depend on estimation.update_rate, which is the thing it is supposed to
    # be independent of.
    ("estimation", "position_filter_gain"),
    ("estimation", "speed_filter_gain"),
    ("estimation", "heading_filter_gain"),
    # Renamed to vehicle.vehicle_type: a bare ``type`` is the identity-naming
    # drift the schema decision removed everywhere else (node_type, way_type,
    # and additional.xml's own <vehicle vehicle_type="...">).
    ("vehicle", "type"),
    # A master switch over the whole sensing chain. Turning it off did not
    # produce a cleaner or simpler simulation: it produced a DIFFERENT one, in
    # which navigation error, actuator noise, communication latency and packet
    # loss, and onboard sensing error all vanished together, while every
    # ``uncertainty.*`` value the config still carried was silently ignored.
    # Nothing in the two-layer model is defined for a vehicle that knows its
    # own state exactly, so that branch was never a supported configuration --
    # it was a second, undocumented simulator reachable by one attribute.
    # Set the individual standard deviations to 0.0 to study a noiseless
    # channel; each one is independent and each one still reads.
    ("uncertainty", "enabled"),
    ("separation", "vertiport_control_radius_m"),
    ("guidance", "takeoff_landing_speed_factor"),
    ("guidance", "vertiport_interface_speed_mps"),
}

def _deep_update(base, updates):
    for key, value in updates.items():
        if isinstance(base.get(key), dict) and value == "":
            continue
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_update(base[key], value)
        else:
            base[key] = value
    return base


def _unknown_config_paths(updates, schema, prefix=""):
    """Return dotted paths not represented by the canonical default schema."""
    if not isinstance(updates, dict) or not isinstance(schema, dict):
        return []
    unknown = []
    for key, value in updates.items():
        dotted = f"{prefix}.{key}" if prefix else str(key)
        if key not in schema:
            unknown.append(dotted)
        elif isinstance(value, dict):
            if not isinstance(schema[key], dict):
                unknown.append(dotted)
            else:
                unknown.extend(_unknown_config_paths(value, schema[key], dotted))
        elif isinstance(schema[key], dict) and value != "":
            unknown.append(dotted)
    return unknown


def _coerce_atomic(text):
    lowered = text.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    try:
        if any(ch in text for ch in ".eE"):
            return float(text)
        return int(text)
    except ValueError:
        return text


def _coerce_scalar(text):
    text = text.strip()
    if text == "":
        return ""
    if "," in text:
        parts = [p.strip() for p in text.split(",")]
        if all(parts):
            coerced_parts = [_coerce_atomic(p) for p in parts]
            if all(not isinstance(part, str) for part in coerced_parts):
                return coerced_parts
    return _coerce_atomic(text)


def _xml_element_to_dict(elem):
    """Read one element of an ATTRIBUTE-ROW configuration document.

    Nesting is grouping and ATTRIBUTES are values.  This holds for repeated
    records (``<flow origin="..." .../>``, ``<class name="..." .../>``) and
    equally for singleton blocks (``<network_smoothing enabled="true"
    method="catmull_rom"/>``).  An element never carries a value as element
    text.

    ``simulation_config.xml`` is the ONE document that does not use this form;
    it is read by :func:`load_simulation_document`, which records why.
    """
    children = list(elem)
    if not children:
        if elem.attrib:
            return {str(key): _coerce_scalar(value) for key, value in elem.attrib.items()}
        return _coerce_scalar(elem.text or "")

    # A grouping element may carry its own attribute values alongside nested
    # sub-blocks (``<uncertainty enabled="true"><nav .../></uncertainty>``).
    result = {str(key): _coerce_scalar(value) for key, value in elem.attrib.items()}
    for child in children:
        value = _xml_element_to_dict(child)
        if child.tag in result:
            if not isinstance(result[child.tag], list):
                result[child.tag] = [result[child.tag]]
            result[child.tag].append(value)
        else:
            result[child.tag] = value
    return result


def load_xml(path):
    """Load an XML configuration file into nested dictionaries."""
    tree = ET.parse(path)
    root = tree.getroot()
    return _xml_element_to_dict(root)


# ---------------------------------------------------------------------------
# simulation_config.xml -- the ONE document in the .sumocfg OPTION form
# ---------------------------------------------------------------------------
#
# THE SCOPED EXCEPTION TO "VALUES LIVE IN ATTRIBUTES"
# ===================================================
# Every other document LOFT-Sim reads is an attribute-row document: one record
# is one element and its values are that element's attributes
# (``<network_smoothing enabled="true" method="catmull_rom"/>``,
# ``<flow origin="..." destination="..."/>``).  ``simulation_config.xml`` is the
# single deliberate exception: each setting is its own element carrying its
# value in a ``value`` attribute, one per line.
#
#     <input>
#       <network_file value="../network/airspace_network.osm"/>
#       <demand_file value="demand_config.xml"/>
#     </input>
#
# WHY.  This file is LOFT-Sim's ``.sumocfg``, and a ``.sumocfg`` is written
# exactly this way -- ``<configuration><input><net-file value="net.net.xml"/>
# </input></configuration>`` -- with the sections (``<input>``, ``<output>``,
# ``<time>``, ``<processing>``, ``<report>``) grouping and nothing more.  These
# are the few, top-level, frequently hand-edited settings that connect a
# scenario; one setting per line diffs cleanly, comments attach to the setting
# they explain, and anyone who has edited a ``.sumocfg`` already knows the form.
# The exception is scoped to THIS document: it does not reach
# ``additional.xml``, ``demand_config.xml`` or ``operation_strategy.xml``, whose
# records stay attribute rows.  ``tools/check_conventions.py`` RULE-10 encodes
# both halves of that boundary so neither side can drift.
#
# ``<output>`` is the one section of this document that is NOT option-style: an
# output row carries several parameters (``file``, ``begin``, ``end``,
# ``interval``), so it is a record, exactly as SUMO's own richer per-output
# definitions are records in an additional file (``<edgeData id="..."
# file="..." begin="..." end="..." period="..."/>``).

#: The attribute a ``simulation_config.xml`` option carries its value in, as in
#: a ``.sumocfg``.
OPTION_VALUE_KEY = "value"


def _option_form_hint(elem) -> str:
    """The option-element spelling of an attribute-row element, for an error."""
    return " ".join(f'<{key} value="{value}"/>' for key, value in elem.attrib.items())


def _reject_attribute_row_section(elem, label: str) -> None:
    """Reject the retired attribute-row form of a simulation-config section."""
    if not elem.attrib:
        return
    raise ValueError(
        f"{label} carries the value(s) "
        + ", ".join(sorted(elem.attrib))
        + " as XML attributes. simulation_config.xml is LOFT-Sim's .sumocfg: a "
        "section GROUPS and every setting is its own option element carrying a "
        f"value attribute. Write: <{elem.tag}> {_option_form_hint(elem)} "
        f"</{elem.tag}>."
    )


def _simulation_group_to_dict(elem, label: str, *, root: bool = False) -> dict:
    """Read one grouping element of the ``.sumocfg``-style simulation config.

    A child is an OPTION when it carries a ``value`` attribute and no children
    of its own, and a nested GROUP when it has children.  Anything else -- a
    bare ``<key/>``, an option with extra attributes, a value written as element
    text -- is rejected by name, because each is a plausible mis-spelling of an
    option and none of them has a silent default worth guessing.

    ``root=True`` reads the document element, where ``<output>`` is the one
    section that is a container of attribute-row records rather than options.
    """
    _reject_attribute_row_section(elem, label)
    text = (elem.text or "").strip()
    if text:
        raise ValueError(
            f"{label} carries the element text {text[:40]!r}. A value belongs in "
            "a value attribute: <key value=\"...\"/>."
        )
    result: dict = {}
    for child in elem:
        tag = str(child.tag)
        child_label = f"{label}/<{tag}>"
        if tag in result:
            raise ValueError(f"{child_label} is declared more than once.")
        if root and tag == "output":
            result[tag] = _output_section_to_dict(child)
            continue
        if root and tag in _RETIRED_SIMULATION_KEYS:
            # A retired top-level key has its OWN rejection message, naming the
            # rename target or the archive branch. Structural validation would
            # shadow it with a generic "that is not an option element", so the
            # element is carried through unread for the retired-key check to
            # report. See _load_config.
            result[tag] = {} if len(child) else dict(child.attrib)
            continue
        if len(child):
            result[tag] = _simulation_group_to_dict(child, child_label)
            continue
        child_text = (child.text or "").strip()
        if child_text:
            raise ValueError(
                f"{child_label} carries the element text {child_text[:40]!r}. An "
                f"option's value is an attribute: <{tag} value=\"{child_text}\"/>."
            )
        if OPTION_VALUE_KEY not in child.attrib:
            # Attributes but no ``value``: this is the retired attribute-row
            # form of a section, so name the option form it becomes.
            _reject_attribute_row_section(child, child_label)
            raise ValueError(
                f"{child_label} has no value attribute. Every setting in "
                f"simulation_config.xml is an option element: <{tag} "
                'value="..."/>.'
            )
        extra = sorted(set(child.attrib) - {OPTION_VALUE_KEY})
        if extra:
            raise ValueError(
                f"{child_label} carries the unexpected attribute(s) "
                + ", ".join(extra)
                + f". A simulation_config.xml option carries exactly one "
                f"attribute, value: <{tag} value=\"...\"/>."
            )
        result[tag] = _coerce_scalar(child.attrib[OPTION_VALUE_KEY])
    return result


def _output_section_to_dict(elem) -> dict:
    """Read ``<output>``: one attribute-row record per output KIND.

    The element name IS the kind, so there is no ``kind`` attribute to read and
    no way to declare a kind twice without declaring the element twice.
    """
    normalized: dict = {}
    _reject_attribute_row_section(elem, "<output>")
    for index, row in enumerate(elem):
        tag = str(row.tag)
        label = f"<output> record #{index + 1} <{tag}>"
        if len(row):
            raise ValueError(
                f"{label} has child element(s); an output row is one attribute "
                f'row: <{tag} file="..." interval="60"/>.'
            )
        if tag == "file":
            raise ValueError(
                '<output> uses the retired <file kind="..." path="..."/> row. '
                "The element name is now the kind and there is no kind "
                "attribute: use one of "
                + ", ".join(f"<{kind}/>" for kind in OUTPUT_KINDS)
                + ', each with a file="..." attribute.'
            )
        if tag in _RETIRED_OUTPUT_KINDS:
            raise ValueError(
                f"<output> declares the retired output kind <{tag}>; rename it "
                f"to <{_RETIRED_OUTPUT_KINDS[tag]}>."
            )
        if tag in normalized:
            raise ValueError(f"<output> declares <{tag}> more than once.")
        attributes = {str(key): _coerce_scalar(value) for key, value in row.attrib.items()}
        if "kind" in attributes:
            raise ValueError(
                f"{label} carries a kind attribute. The element name is the "
                "kind now; drop it."
            )
        if "path" in attributes:
            raise ValueError(
                f"{label} uses the retired path attribute; rename it to "
                f"{OUTPUT_PATH_KEY!r}, which is what SUMO calls the path of an "
                "output definition."
            )
        supported = OUTPUT_WINDOW_KEYS.get(tag)
        if supported is not None:
            allowed = {OUTPUT_PATH_KEY, *supported, *DEFAULT_SIMULATION_CONFIG["output"][tag]}
            unsupported = sorted(set(attributes) - allowed)
            if unsupported:
                window = ", ".join(supported) if supported else "no sampling window"
                raise ValueError(
                    f"<{tag}> does not support " + ", ".join(unsupported)
                    + f"; it honours {window}. "
                    + _OUTPUT_WINDOW_REASONS[tag]
                )
        normalized[tag] = attributes
    return normalized


#: Why each output kind honours only part of the sampling window. Quoted into
#: the rejection message so the reader is told the reason, not just the rule.
_OUTPUT_WINDOW_REASONS = {
    "summary_output": "",
    "fcd_output": "",
    "corridor_output": "",
    "element_output": "",
    "tripinfo_output": (
        "One row is written per completed mission, so begin/end select which "
        "completions are recorded and there is no interval to sample on."
    ),
    "safety_metrics_output": (
        "Every tick is accumulated into ONE aggregate written at close, so "
        "begin/end bound what is accumulated and there is no interval to "
        "sample on."
    ),
    "preflight_schedule": (
        "The schedule is resolved before the simulation clock advances, so no "
        "part of a sampling window applies to it."
    ),
}


def load_simulation_document(path):
    """Load a ``simulation_config.xml`` in the ``.sumocfg`` option form."""
    if os.path.splitext(str(path))[1].lower() == ".json":
        return load_json(path)
    root = ET.parse(path).getroot()
    return _simulation_group_to_dict(root, f"<{root.tag}>", root=True)


def _attribute_text(value):
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return str(value)


def _dict_to_xml(parent, data):
    """Write one element of an ATTRIBUTE-ROW configuration document.

    Scalar leaves become XML attributes of *parent*; nested mappings become
    child elements.  A leaf whose value is the empty string is OMITTED: an
    absent optional value takes its silent default, so an empty placeholder
    attribute carries no information.
    """
    for key, value in data.items():
        if isinstance(value, dict):
            continue
        if value == "" and not isinstance(value, bool):
            continue
        parent.set(str(key), _attribute_text(value))
    for key, value in data.items():
        if not isinstance(value, dict):
            continue
        _dict_to_xml(ET.SubElement(parent, str(key)), value)


def _simulation_config_to_xml(parent, data):
    """Write one grouping element of the ``.sumocfg``-style simulation config.

    Scalar leaves become ``<key value="..."/>`` option elements; nested mappings
    become grouping elements. A leaf whose value is the empty string is OMITTED:
    an absent optional value takes its silent default, so an empty placeholder
    carries no information and only invites the mutually-exclusive
    ``end``/``total_duration`` confusion.
    """
    for key, value in data.items():
        if isinstance(value, dict):
            continue
        if value == "" and not isinstance(value, bool):
            continue
        ET.SubElement(parent, str(key), {OPTION_VALUE_KEY: _attribute_text(value)})
    for key, value in data.items():
        if not isinstance(value, dict):
            continue
        if key == "output":
            _output_to_xml(ET.SubElement(parent, "output"), value)
            continue
        _simulation_config_to_xml(ET.SubElement(parent, str(key)), value)


def _output_to_xml(parent, output_cfg):
    """Write ``<output>`` as one attribute-style row per output KIND."""
    for kind in OUTPUT_KINDS:
        section = output_cfg.get(kind)
        if not isinstance(section, dict) or not str(section.get(OUTPUT_PATH_KEY, "") or ""):
            continue
        row = ET.SubElement(parent, str(kind))
        for key, value in section.items():
            if value == "" and not isinstance(value, bool):
                continue
            row.set(str(key), _attribute_text(value))


def save_xml(path, data, root_tag="config"):
    """Write nested dictionaries as a canonical XML configuration document.

    ``root_tag`` selects the FORM, because the form is a property of the
    document type: ``simulation_config`` is written in the ``.sumocfg`` option
    form (``<key value="..."/>``, see ``load_simulation_document``) and every
    other document in the attribute-row form.
    """
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    root = ET.Element(root_tag)
    if root_tag == "simulation_config":
        _simulation_config_to_xml(root, data)
    else:
        _dict_to_xml(root, data)
    ET.indent(root)
    tree = ET.ElementTree(root)
    tree.write(path, encoding="utf-8", xml_declaration=True)


def load_json(path):
    """Load a JSON configuration file."""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def config_dir_for_path(config_path=None):
    """Return the directory used to resolve paths inside a simulation config."""
    if config_path in {None, ""}:
        return CONFIG_DIR
    resolved = resolve_path(config_path)
    return os.path.dirname(os.path.abspath(resolved))


def _normalize_relative_path(path):
    # Configs authored on Windows may use backslash separators; normalize so they
    # resolve on POSIX as well. This is a no-op on Windows (os.sep is "\\").
    return str(path).replace("\\", os.sep)


def resolve_path(path, *, base_dir=None):
    """Resolve a path relative to a config directory or repository root.

    Scenario packages are intended to be relocatable, so callers that know the
    simulation_config.xml path should pass ``base_dir``. Existing repo-relative
    configs remain supported because repository-root lookup is still used as a
    fallback.
    """
    if path is None:
        return None
    if os.path.isabs(path):
        return path
    path = _normalize_relative_path(path)
    if base_dir:
        candidate = os.path.normpath(os.path.join(base_dir, path))
        if os.path.exists(candidate):
            return candidate
    candidate = os.path.normpath(os.path.join(BASE_DIR, path))
    if os.path.exists(candidate):
        return candidate
    if base_dir:
        return os.path.normpath(os.path.join(base_dir, path))
    return path


def _is_repo_root_output_path(path: str) -> bool:
    normalized = os.path.normpath(_normalize_relative_path(path)).lstrip(os.sep)
    first = normalized.split(os.sep, 1)[0].lower()
    return first in {"output", "outputs"}


def resolve_output_path(path, *, base_dir=None):
    """Resolve an output path.

    Legacy configs that write to ``outputs/...`` or ``output/...`` keep writing
    under ``BASE_DIR``, the folder that contains the ``loft`` package (the
    repository root in a source checkout). Other relative output paths become
    relative to the config file directory when ``base_dir`` is supplied.
    """
    if path in {None, ""}:
        return path
    if os.path.isabs(str(path)):
        return str(path)
    path = _normalize_relative_path(path)
    if base_dir and not _is_repo_root_output_path(path):
        return os.path.normpath(os.path.join(base_dir, path))
    return os.path.normpath(os.path.join(BASE_DIR, path))


def resolve_output_cfg(output_cfg, *, base_dir=None):
    """Return a copy of the output config block with relative paths resolved
    according to simulator path rules. Sections with an empty path are left
    unchanged (they remain disabled).

    Returns an empty dict when output_cfg is not a dict (e.g. when all output
    sections are commented out in the XML config file, the XML parser produces
    an empty string instead of a dict).
    """
    if not isinstance(output_cfg, dict):
        return {}
    result = {}
    for section, section_cfg in output_cfg.items():
        if not isinstance(section_cfg, dict):
            result[section] = section_cfg
            continue
        resolved = dict(section_cfg)
        raw = resolved.get(OUTPUT_PATH_KEY, "")
        if raw:
            resolved[OUTPUT_PATH_KEY] = resolve_output_path(raw, base_dir=base_dir)
        result[section] = resolved
    return result


def _load_structured_file(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xml":
        return load_xml(path)
    if ext == ".json":
        return load_json(path)
    raise ValueError(f"Unsupported config format: {path}")


def load_structured_config_file(path, *, base_dir=None):
    """Load an XML or JSON configuration file after path resolution."""
    resolved = resolve_path(path, base_dir=base_dir)
    return _load_structured_file(resolved)


def _element_attributes(elem):
    return {str(key): _coerce_scalar(str(value)) for key, value in elem.attrib.items()}


def _parse_corridor_overrides(root):
    """Parse the measured per-corridor support table of an additional
    configuration document into ``{corridor_id: {metric: value}}``.

    Canonical shape — a repeated attribute-style record keyed by corridor_id:

        <corridor_overrides>
          <corridor corridor_id="c3" comm_quality="0.9" nav_quality="0.85"/>
        </corridor_overrides>

    This is a non-geographic measurement table, so it stays in the additional
    configuration; the CNS sites themselves are geographic objects and live in
    the ``input.infrastructure_file`` OSM document.
    """
    overrides_elem = root.find("corridor_overrides")
    if overrides_elem is None:
        return {}
    overrides = {}
    for corridor_elem in overrides_elem.findall("corridor"):
        attributes = _element_attributes(corridor_elem)
        corridor_id = str(attributes.pop("corridor_id", "") or "").strip()
        if corridor_id:
            overrides[corridor_id] = attributes
    return {"corridor_overrides": overrides}


def _parse_vehicle_types(root):
    """Parse the ``<vTypes>`` section of a demand configuration.

    Canonical shape — repeated attribute-style rows keyed by ``id``, the name a
    ``<flow vehicle_type="...">`` in the same document references::

        <vTypes>
          <vType vehicle_type="heavy_cargo" mass="45" hover_power="4200" .../>
        </vTypes>

    Performance and dynamics fields share one flat row (the two field sets are
    disjoint). A row naming a built-in type overrides only the fields it lists.

    A type definition sits beside the flows that reference it because that is
    the pair a reader needs together: which vehicles exist, and how many of
    each fly. It used to live in ``additional.xml``, a file a scenario may
    legitimately not load at all, which put the definition and its reference in
    two documents with different lifetimes.
    """
    section = root.find("vTypes")
    if section is None:
        return {}
    return {
        "vTypes": [
            _element_attributes(record) for record in section.findall("vType")
        ]
    }


# Singleton blocks of an additional configuration: attribute-style, never
# element text. ``corridor_overrides`` and ``vehicle_types`` are containers of
# repeated rows and are validated by their own parsers.
_ADDITIONAL_SINGLETON_SECTIONS = ("network_smoothing",)

#: Sections an additional document no longer carries, mapped to what replaced
#: them. A file that still declares one is an error naming the replacement.
_RETIRED_ADDITIONAL_SECTIONS = {
    "vehicle_types": (
        "vehicle types are defined in the demand configuration now, beside the "
        "flows that reference them: "
        '<vTypes><vType vehicle_type="heavy_cargo" mass="45" .../></vTypes>'
    ),
}


#: The separator of a multi-valued path option, matching SUMO's own list
#: options (``--additional-files a.add.xml,b.add.xml``: "the files must be
#: divided using ','"). Surrounding whitespace is trimmed, so a list may be
#: written with spaces for readability.
INPUT_FILE_LIST_SEPARATOR = ","

#: Row containers of an additional document, mapped to the attribute that is the
#: row's identity. Rows are UNIONED across files; two rows sharing an identity
#: are a collision.
_ADDITIONAL_ROW_CONTAINERS = {
    "corridor_overrides": "corridor_id",
}


def split_input_file_list(value) -> list[str]:
    """Split one ``input`` path option into its files, SUMO-style.

    ``<additional_file value="vehicle_types.xml, smoothing.xml"/>`` is two
    files, read left to right. A single filename keeps working unchanged.
    """
    if value in {None, ""}:
        return []
    if isinstance(value, (list, tuple)):
        # ``_coerce_scalar`` already split a comma-separated value whose parts
        # all parsed as numbers; a path list never does, but be exact.
        parts = [str(item) for item in value]
    else:
        parts = str(value).split(INPUT_FILE_LIST_SEPARATOR)
    return [part.strip() for part in parts if part.strip()]


def _load_one_additional_config(path, *, base_dir=None):
    """Load ONE additional document, naming the file in any parse failure."""
    resolved = resolve_path(path, base_dir=base_dir)
    if not os.path.exists(resolved):
        raise FileNotFoundError(f"Missing additional config file: {resolved}")
    is_xml = os.path.splitext(resolved)[1].lower() == ".xml"
    try:
        data = _load_structured_file(resolved)
        data = data if isinstance(data, dict) else {}
        if is_xml:
            root = ET.parse(resolved).getroot()
            retired = [
                tag for tag in _RETIRED_ADDITIONAL_SECTIONS if root.find(tag) is not None
            ]
            if retired:
                hints = "; ".join(
                    f"<{tag}> -> {_RETIRED_ADDITIONAL_SECTIONS[tag]}" for tag in retired
                )
                raise ValueError(
                    "Retired additional section(s) "
                    + ", ".join(f"<{tag}>" for tag in retired)
                    + f". {hints}."
                )
            for tag in _ADDITIONAL_SINGLETON_SECTIONS:
                for element in root.findall(tag):
                    _reject_child_element_values(element, f"<{tag}>")
            data.update(_parse_corridor_overrides(root))
    except (ET.ParseError, ValueError, json.JSONDecodeError) as exc:
        # With several additional files in play, an error that does not name the
        # file is nearly useless. Every failure names it.
        raise ValueError(f"Could not read additional config file {resolved}: {exc}") from exc
    return resolved, data


def _merge_additional_documents(loaded):
    """Merge the loaded additional documents into ONE configuration.

    MERGE ORDER is document order: the files are read left to right, exactly as
    SUMO reads ``--additional-files``.

    COLLISION RULE: a collision is an ERROR naming both files, not last-wins.

    * A SINGLETON section (``<network_smoothing>``) declared in two files has no
      defensible resolution. Last-wins would silently discard a whole authored
      block, and the two blocks are not mergeable field-by-field either, because
      an unset field in an additional document means "take the default", not
      "keep the other file's value" -- so a field-wise merge would invent a
      configuration neither file describes.
    * A ROW container (``<vehicle_types>``, ``<corridor_overrides>``) is UNIONED:
      splitting rows across files is the entire point of accepting several. But
      two rows sharing an identity (the same ``vehicle_type``, the same
      ``corridor_id``) is an error, because the whole reason to split the list is
      that the parts are about different objects. Within one document a later
      ``<vehicle>`` row overriding an earlier one is still meaningful and still
      allowed -- that is an authored sequence in one file, not two files
      disagreeing about the same object.

    Chosen over last-wins because last-wins is the failure this project keeps
    paying for: a value that is authored, loaded, and then quietly discarded.
    """
    merged: dict = {}
    section_source: dict[str, str] = {}
    row_source: dict[tuple[str, str], str] = {}
    for path, data in loaded:
        for section, value in data.items():
            container_key = _ADDITIONAL_ROW_CONTAINERS.get(section)
            if container_key is None or section not in merged:
                if section in section_source:
                    raise ValueError(
                        f"Additional configuration section <{section}> is declared "
                        f"in both {section_source[section]} and {path}. A section "
                        "belongs to exactly one additional file; there is no "
                        "last-one-wins."
                    )
                section_source[section] = path
                merged[section] = value
                if container_key is not None:
                    _claim_additional_rows(section, container_key, value, path, row_source)
                continue
            # Row containers union across files.
            _claim_additional_rows(section, container_key, value, path, row_source)
            existing = merged[section]
            if isinstance(existing, list) and isinstance(value, list):
                merged[section] = existing + value
            elif isinstance(existing, dict) and isinstance(value, dict):
                merged[section] = {**existing, **value}
            else:
                merged[section] = value
    return merged


def _claim_additional_rows(section, identity_key, value, path, row_source) -> None:
    """Record each row's identity, rejecting one claimed by another file."""
    if isinstance(value, dict):
        identities = [str(key) for key in value]
    elif isinstance(value, list):
        identities = [
            str(row.get(identity_key, "") or "")
            for row in value
            if isinstance(row, dict)
        ]
    else:
        return
    for identity in identities:
        if not identity:
            continue
        key = (section, identity)
        previous = row_source.get(key)
        if previous is not None and previous != path:
            raise ValueError(
                f"<{section}> declares {identity_key}={identity!r} in both "
                f"{previous} and {path}. Rows are unioned across additional "
                "files, so each object belongs to exactly one of them."
            )
        row_source[key] = path


def load_additional_config(path=None, *, base_dir=None):
    """Load the optional additional configuration input.

    *path* is one filename or, like SUMO's ``--additional-files``, a
    comma-separated list of them. The files are read left to right and merged by
    :func:`_merge_additional_documents`, which records the merge order and the
    collision rule.

    Every element of an additional document is attribute-style. Besides the
    generic nested-dict view, the two repeated-record containers are parsed into
    their runtime shapes: ``corridor_overrides`` into
    ``{corridor_id: {metric: ...}}`` and ``vehicle_types`` into a list of
    vehicle-type records.
    """
    files = split_input_file_list(path)
    if not files:
        return {}
    loaded = [_load_one_additional_config(name, base_dir=base_dir) for name in files]
    if len(loaded) == 1:
        return loaded[0][1]
    return _merge_additional_documents(loaded)


def _as_list(value):
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return value
    return [value]


# The COMPLETE set of ways a flow may express its arrival process. Exactly
# one of them is authored per flow; there are no synonym spellings.
#
#   arrival_rate           expected arrivals per second
#   arrival_rate_per_hour  the same rate in the per-hour unit
#   period                 deterministic headway in seconds
#   probability            per-second Bernoulli arrival probability
#   count                  a fixed number of arrivals over the flow window
_ARRIVAL_SOURCE_KEYS = {
    "arrival_rate",
    "arrival_rate_per_hour",
    "period",
    "probability",
    "count",
}

_ARRIVAL_CONTROL_KEYS = {
    "arrival_model",
    "begin",
    "end",
}

_DEMAND_PARAMETER_KEYS = {
    "vehicle_type",
    "priority_class",
    "priority_rank",
    "service_class",
}


def _nonblank(entry: dict, *keys):
    for key in keys:
        if key in entry and entry.get(key) not in {"", None}:
            return entry.get(key)
    return None


def _arrival_spec(entry: dict, defaults: dict, *, context: str) -> dict:
    """Compile the arrival process of one demand record.

    Exactly one arrival-source key is authored (see ``_ARRIVAL_SOURCE_KEYS``);
    the optional ``arrival_model`` names the process that consumes it. Without
    an explicit model the source implies it: a rate implies ``poisson``, a
    ``period`` implies ``uniform`` (evenly spaced), ``probability`` implies
    ``probability`` and ``count`` implies ``count``.
    """
    merged = dict(defaults)
    merged.update(entry)
    sources = []
    spec: dict[str, object] = {}

    if _nonblank(merged, "arrival_rate") is not None:
        rate = max(0.0, float(_nonblank(merged, "arrival_rate")))
        sources.append("arrival_rate")
        spec["arrival_rate"] = rate
        spec["arrival_rate_per_hour"] = rate * 3600.0
    elif _nonblank(merged, "arrival_rate_per_hour") is not None:
        rate_per_hour = max(0.0, float(_nonblank(merged, "arrival_rate_per_hour")))
        sources.append("arrival_rate_per_hour")
        spec["arrival_rate_per_hour"] = rate_per_hour
        spec["arrival_rate"] = rate_per_hour / 3600.0

    if _nonblank(merged, "period") is not None:
        sources.append("period")
        spec["period"] = max(0.0, float(_nonblank(merged, "period")))

    if _nonblank(merged, "probability") is not None:
        sources.append("probability")
        spec["probability"] = max(0.0, min(1.0, float(_nonblank(merged, "probability"))))

    if _nonblank(merged, "count") is not None:
        sources.append("count")
        spec["count"] = max(0, int(float(_nonblank(merged, "count"))))

    if not sources:
        raise ValueError(f"{context} must define exactly one arrival model parameter.")
    if len(sources) > 1:
        raise ValueError(
            f"{context} defines mutually exclusive arrival parameters: {', '.join(sources)}."
        )

    raw_model = str(merged.get("arrival_model", "") or "").strip()
    if raw_model:
        model = normalize_arrival_model(raw_model)
    elif sources[0] == "period":
        model = "uniform"
    elif sources[0] in {"probability", "count"}:
        model = sources[0]
    else:
        model = "poisson"

    if model in {"poisson", "uniform"}:
        rate = float(spec.get("arrival_rate", 0.0) or 0.0)
        period = float(spec.get("period", 0.0) or 0.0)
        if rate <= 0.0 and period <= 0.0:
            raise ValueError(
                f"{context} {model} arrival requires a positive arrival_rate, "
                "arrival_rate_per_hour, or period."
            )
    if model == "probability" and "probability" not in spec:
        raise ValueError(f"{context} probability arrival requires probability.")
    if model == "count" and "count" not in spec:
        raise ValueError(f"{context} count arrival requires count.")

    spec["arrival_model"] = model
    spec["begin"] = max(0.0, float(merged.get("begin", 0.0) or 0.0))
    raw_end = merged.get("end", "")
    spec["end"] = "" if raw_end in {"", None} else max(0.0, float(raw_end))
    spec["arrival_rate"] = expected_rate_per_sec(spec)
    spec["arrival_rate_per_hour"] = float(spec["arrival_rate"]) * 3600.0
    return spec


def _fixed_parameters(entry: dict, defaults: dict, reserved: set[str], *, context: str) -> dict:
    params = {
        "vehicle_type": str(defaults.get("vehicle_type", "hybrid") or "hybrid"),
        "priority_class": str(defaults.get("priority_class", "regular") or "regular"),
        "priority_rank": int(float(defaults.get("priority_rank", 0) or 0)),
        # Mission/service category (paper: demand carries service classes).
        # Distinct from priority_class, which is an allocation rule input.
        "service_class": str(defaults.get("service_class", "") or ""),
    }
    for key in _DEMAND_PARAMETER_KEYS:
        if entry.get(key, "") in {"", None}:
            continue
        if key == "priority_rank":
            params[key] = int(float(entry[key]))
        else:
            params[key] = entry[key]
    unknown = sorted(
        str(key)
        for key, value in entry.items()
        if value not in {"", None}
        and key not in reserved
        and key not in _ARRIVAL_SOURCE_KEYS
        and key not in _ARRIVAL_CONTROL_KEYS
        and key not in _DEMAND_PARAMETER_KEYS
    )
    if unknown:
        raise ValueError(
            f"{context} contains unsupported demand parameter(s): {', '.join(unknown)}."
        )
    return params


# Path-definition and identity attributes of a <flow> record. Everything else
# is an arrival-process key or a demand parameter (see the key sets above).
#
# NAMING: an attribute that DEFINES an object's identity is ``<thing>_id``; an
# attribute that REFERENCES another object is named after that object's TYPE,
# with no ``_id`` suffix. This is SUMO's own split -- ``<route id="r0">`` defines
# and ``<vehicle route="r0">`` references -- and it is why a flow says
# ``route="r0"`` while the route relation it points at carries ``route_id``.
# ``flow_id`` stays ``_id`` because it is the flow's OWN identity.
#
# A row that IS ABOUT an object stays keyed by that object's identity attribute
# instead (``<corridor corridor_id="c3">``, ``<element element_id="c3">``): there
# the reference is the row's identity, which is the same distinction SUMO draws
# between ``<edgeData id="...">`` and ``<vehicle route="...">``.
_FLOW_RESERVED_KEYS = {
    "flow_id",
    "origin",
    "destination",
    "routing_mode",
    "route",
    "routes",
    "route_distribution",
}

#: The FIRST attribute of a ``<flow>`` row. Identity leads: a reader scanning a
#: demand file is looking for which flow a row is, not what it points at.
#: ``tools/check_conventions.py`` RULE-11 enforces the position in every authored
#: document; the loader accepts any order XML gives it, because XML attribute
#: order is not semantic and a machine-written file must not be able to become
#: unreadable-but-valid.
FLOW_IDENTITY_KEY = "flow_id"


# ---------------------------------------------------------------------------
# The COMPLETE <flow> record vocabulary, exported publicly.
#
# The LOFT-Edit schema generator
# (dev-tools/generate_schema.py in that repository) builds its per-attribute
# demand flow record FROM these sets and fails generation when its records and
# these sets disagree, so the editor cannot hand-list the vocabulary and drift
# from the loader (the way a hand-made list once shipped without ``end``).
# The private spellings above remain what the flow compiler itself reads;
# these are the same objects under public names.
# ---------------------------------------------------------------------------

#: Exactly ONE of these is authored per flow (see :func:`_arrival_spec`).
FLOW_ARRIVAL_SOURCE_KEYS = frozenset(_ARRIVAL_SOURCE_KEYS)

#: Optional arrival-window/model keys (all defaulted; see the flow defaults).
FLOW_ARRIVAL_CONTROL_KEYS = frozenset(_ARRIVAL_CONTROL_KEYS)

#: Optional per-flow demand parameters carried through to the vehicle.
FLOW_DEMAND_PARAMETER_KEYS = frozenset(_DEMAND_PARAMETER_KEYS)

#: Path-definition and identity keys: ``flow_id`` plus the path vocabulary.
#: The path itself is a ONE-OF: ``route`` XOR (``origin`` + ``destination``)
#: (see :func:`_flow_path_form`); ``routing_mode`` / ``routes`` /
#: ``route_distribution`` refine an OD flow only.
#:
#: CHANGED: the one-of used to be ``route_id`` XOR (``origin`` + ``destination``)
#: and the candidate list used to be ``route_ids``. Both were renamed to the
#: reference spelling (see ``_FLOW_RESERVED_KEYS``). Every consumer of this
#: export -- including the editor's schema generator, its generated schema, its
#: JOSM presets and its demand writers -- has to move with it.
FLOW_PATH_KEYS = frozenset(_FLOW_RESERVED_KEYS)


def flow_defaults() -> dict:
    """The EFFECTIVE per-flow defaults when nothing is authored.

    Exactly what an empty ``<demand_defaults>`` resolves to: the values a
    flow record takes for every optional key it leaves unset. Exported for
    the editor's schema generator.
    """
    return _demand_defaults({})


# Retired demand keys are rejected loudly with their rename target so an old
# configuration cannot silently lose its routing/identity intent.
_RETIRED_DEMAND_KEY_HINTS = {
    "origin_object_id": "origin",
    "destination_object_id": "destination",
    "route_object_id": "route",
    # An ``_id`` suffix on a flow attribute claims the flow DEFINES the route's
    # identity. It references one, so it is named after the referenced type.
    "route_id": "route",
    "route_ids": "routes",
}


def _reject_retired_demand_keys(entry: dict, context: str) -> None:
    retired = sorted(set(entry) & set(_RETIRED_DEMAND_KEY_HINTS))
    if retired:
        renames = ", ".join(
            f"{key} -> {_RETIRED_DEMAND_KEY_HINTS[key]}" for key in retired
        )
        raise ValueError(
            f"{context} uses retired demand field(s): {renames}. An attribute that "
            "DEFINES an identity is <thing>_id; one that REFERENCES another object "
            "is named after that object's type, so a flow following an authored "
            'route says route="r0" while the route itself carries route_id="r0". '
            "Values are semantic node/route IDs from the network file."
        )


def _reject_raw_derived_demand_references(entry: dict, context: str) -> None:
    """Keep raw OSM structural IDs out of every canonical demand interface."""

    values = [
        str(entry.get(key, "") or "").strip()
        for key in ("origin", "destination", "route")
    ]
    routes = str(entry.get("routes", "") or "").strip()
    if routes:
        values.extend(token.strip() for token in routes.replace(";", ",").split(","))
    if any(is_legacy_raw_derived_semantic_id(value) for value in values if value):
        raise ValueError(
            f"{context} uses a raw-derived structural reference in a canonical demand "
            "ID field; migrate it to the network's semantic node_id or route_id"
        )


#: What a ``<flow>`` row means when it leaves an attribute out. These are the
#: flow schema's own defaults and the only layer there is; see the note on
#: ``DEFAULT_DEMAND_CONFIG`` for why ``<demand_defaults>`` no longer sits
#: between a row and these values.
FLOW_ATTRIBUTE_DEFAULTS = {
    "vehicle_type": "hybrid",
    "priority_class": "regular",
    "priority_rank": 0,
    "begin": 0.0,
    "end": "",
}


def _demand_defaults(cfg):
    return dict(FLOW_ATTRIBUTE_DEFAULTS)


def _assign_flow_ids(flows):
    """Resolve the flow identities in place.

    Every flow carries a ``flow_id`` that names it (SUMO-style: several flows may
    run over the same route or OD pair, each with its own arrival process).
    Authoring it is optional; a blank id takes the document-order auto name
    ``f0``, ``f1``, ... over the single ``<flows>`` list. Ids must be unique —
    a collision, whether between two authored ids or between an authored id and
    an auto-generated one, is an identity error and fails the load.
    """
    seen: dict[str, int] = {}
    for index, flow in enumerate(flows):
        flow_id = str(flow.get("flow_id", "") or "").strip() or f"f{index}"
        previous = seen.get(flow_id)
        if previous is not None:
            raise ValueError(
                f"Duplicate demand flow id {flow_id!r} on flow #{previous + 1} "
                f"and flow #{index + 1}. Flow ids must be unique; omit flow_id to "
                "take the auto-generated f0/f1/... name."
            )
        seen[flow_id] = index
        flow["flow_id"] = flow_id


def _flow_path_form(entry: dict, context: str) -> str:
    """Classify a flow record as an ``od`` or a ``route`` flow.

    A flow declares its path in exactly ONE of two ways: ``origin`` +
    ``destination`` (the system derives the path) or ``route`` (the flow follows
    that authored route). Neither form, or both, is a hard error: the path
    definition would be ambiguous and there is no sensible default.
    """
    origin = str(entry.get("origin", "") or "").strip()
    destination = str(entry.get("destination", "") or "").strip()
    route = str(entry.get("route", "") or "").strip()
    has_od = bool(origin or destination)
    if has_od and route:
        raise ValueError(
            f"{context} defines both an OD pair (origin/destination) and a "
            "route. A flow declares its path exactly one way: origin + "
            "destination, or route. A route already carries its endpoints."
        )
    if route:
        return "route"
    if origin and destination:
        if origin == destination:
            raise ValueError(
                f"{context} has origin == destination {origin!r}; an OD flow "
                "must connect two different nodes."
            )
        return "od"
    if has_od:
        missing = "destination" if origin else "origin"
        raise ValueError(
            f"{context} is missing {missing}. An OD flow needs both origin and "
            "destination; a route flow needs route instead."
        )
    raise ValueError(
        f"{context} declares no path. Give it either origin + destination "
        "(OD flow) or route (route flow)."
    )


def _configured_demand_streams(cfg):
    """Compile the ``<flows>`` records of a demand configuration.

    Returns ``(od_streams, route_streams)``: the two downstream resolution
    paths genuinely differ (OD pair routing vs route lookup), but they are one
    authored list sharing one flow-id numbering space.
    """
    flows_cfg = cfg.get("flows", {})
    if not isinstance(flows_cfg, dict):
        return [], []

    defaults = _demand_defaults(cfg)
    ordered: list[dict] = []
    od_streams: list[dict] = []
    route_streams: list[dict] = []
    routing_mode_on_route_flow: list[str] = []
    for index, entry in enumerate(_as_list(flows_cfg.get("flow", []))):
        if not isinstance(entry, dict):
            continue
        authored_id = str(entry.get("flow_id", "") or "").strip()
        context = f"flow {authored_id!r}" if authored_id else f"flow #{index + 1}"
        _reject_retired_demand_keys(entry, context)
        _reject_raw_derived_demand_references(entry, context)
        form = _flow_path_form(entry, context)
        arrival = _arrival_spec(entry, defaults, context=context)
        params = _fixed_parameters(entry, defaults, _FLOW_RESERVED_KEYS, context=context)
        # Blank means "auto-generate"; _assign_flow_ids fills the
        # document-order f0/f1/... name once every record is compiled.
        stream = {"flow_id": authored_id}
        # The AUTHORED attribute is the reference spelling (``route`` /
        # ``routes``); the COMPILED stream keeps the runtime spelling
        # (``route_id`` / ``route_ids``), which is the id of the route the flow
        # resolved to and is what the runtime, the ACI read model and the output
        # writers already publish. The translation happens here, once.
        if form == "route":
            if str(entry.get("routing_mode", "") or "").strip():
                routing_mode_on_route_flow.append(context)
            stream["route_id"] = str(entry.get("route", "")).strip()
        else:
            routing_mode = str(entry.get("routing_mode", "") or "").strip().lower().replace("-", "_")
            if not routing_mode:
                if str(entry.get("route_distribution", "") or "").strip():
                    routing_mode = "route_distribution"
                elif str(entry.get("routes", "") or "").strip():
                    routing_mode = "route"
                else:
                    routing_mode = "shortest_path"
            stream.update({
                "origin": str(entry.get("origin", "")).strip(),
                "destination": str(entry.get("destination", "")).strip(),
                "routing_mode": routing_mode,
                "route_id": "",
                "route_ids": str(entry.get("routes", "") or "").strip(),
                "route_distribution": str(entry.get("route_distribution", "") or "").strip(),
            })
        stream.update(arrival)
        stream.update(params)
        ordered.append(stream)
        (route_streams if form == "route" else od_streams).append(stream)

    if routing_mode_on_route_flow:
        print(
            "Warning: routing_mode is meaningless on a route flow (the route "
            "defines the path) and was ignored on "
            f"{', '.join(routing_mode_on_route_flow)}."
        )
    _assign_flow_ids(ordered)
    return od_streams, route_streams


def _configured_od_demand_streams(cfg):
    return _configured_demand_streams(cfg)[0]


def _configured_route_demand_streams(cfg):
    return _configured_demand_streams(cfg)[1]


def _configured_od_arrival_rates(cfg):
    rates = {}
    for stream in _configured_od_demand_streams(cfg):
        key = (stream["origin"], stream["destination"])
        rates[key] = rates.get(key, 0.0) + float(stream["arrival_rate"])
    return rates


def get_total_arrival_rate_from_config(cfg):
    """Compile the aggregate rate from a canonical nested demand tree."""
    od_rates = _configured_od_arrival_rates(cfg)
    route_streams = _configured_route_demand_streams(cfg)
    total = sum(float(rate) for rate in od_rates.values()) if od_rates else 0.0
    total += sum(expected_rate_per_sec(stream) for stream in route_streams)
    # No <traffic> fallback: a document with no flows has an aggregate rate of
    # zero, and a zero-rate scenario runs empty rather than being topped up
    # with demand nobody authored.
    return total


def ensure_default_config_files():
    """Materialise the default scenario's config files if they are missing.

    This is an EXPLICIT verb, never a side effect. It used to be called at
    import time from ``loft.config.settings`` and again from every
    ``_load_config``, which meant importing the package wrote XML into
    ``CONFIG_DIR`` -- and under a normal ``pip install`` that path resolves
    inside ``site-packages``, so importing the library either mutated the
    installation or crashed on a read-only one. The shipped repository already
    tracks every one of these files, so the only situation this helps is a
    checkout somebody has deleted them from.
    """
    os.makedirs(CONFIG_DIR, exist_ok=True)
    defaults = {
        os.path.join(CONFIG_DIR, "demand_config.xml"): (DEFAULT_DEMAND_CONFIG, "demand_config"),
        os.path.join(CONFIG_DIR, "simulation_config.xml"): (DEFAULT_SIMULATION_CONFIG, "simulation_config"),
    }
    for path, (data, root_tag) in defaults.items():
        if not os.path.exists(path):
            save_xml(path, data, root_tag=root_tag)


def _load_config(path, default_data, default_filename, kind, *, base_dir=None):
    # No ``ensure_default_config_files()`` here: loading a configuration must
    # not write one. See that function's docstring.
    cfg = deepcopy(default_data)
    path = resolve_path(path or os.path.join(CONFIG_DIR, default_filename), base_dir=base_dir)
    if os.path.exists(path):
        updates = (
            load_simulation_document(path)
            if kind == "simulation"
            else _load_structured_file(path)
        )
        if kind == "simulation" and isinstance(updates, dict):
            if not updates.get("output"):
                updates.pop("output", None)
            retired = sorted(set(updates) & _RETIRED_SIMULATION_KEYS)
            retired.extend(
                f"{section}.{key}"
                for section, key in sorted(_RETIRED_SIMULATION_NESTED_KEYS)
                if isinstance(updates.get(section), dict) and key in updates[section]
            )
            if retired:
                hints = []
                if "last_resort" in retired:
                    hints.append(
                        "The old name is no longer accepted; rename it to 'contingency' "
                        "in the operation-strategy input."
                    )
                if any(key.endswith("_filter_gain") for key in retired):
                    hints.append(
                        "A per-sample filter gain is now a time constant in "
                        "seconds: estimation.position_filter_time_constant, "
                        "speed_filter_time_constant, "
                        "heading_filter_time_constant. Convert with "
                        "tau = -1 / (rate * ln(1 - gain))."
                    )
                if "input.operating_policy_file" in retired:
                    hints.append("Rename it to input.operation_strategy_file and migrate the file to schema v2.")
                if any(key in retired for key in ("strategic_planning", "tactical", "contingency")):
                    hints.append("Operation layers belong in the optional operation_strategy.xml input.")
                if "uncertainty.enabled" in retired:
                    hints.append(
                        "Sensing is always modelled now. To study a noiseless "
                        "channel, set the relevant standard deviations to 0.0 "
                        "(uncertainty.nav.*, uncertainty.control.*, "
                        "uncertainty.comm.packet_loss_prob and latency_*); "
                        "each reads independently."
                    )
                if "legacy" in retired:
                    hints.append(_ARCHIVE_BRANCH_HINT)
                vehicle_fields = [
                    (dotted, _RETIRED_VEHICLE_PROFILE_KEYS[tuple(dotted.split(".", 1))])
                    for dotted in retired
                    if tuple(dotted.split(".", 1)) in _RETIRED_VEHICLE_PROFILE_KEYS
                ]
                if vehicle_fields:
                    hints.append(_vehicle_profile_key_hint(updates, vehicle_fields))
                migration_hint = (" " + " ".join(hints)) if hints else ""
                # The generic sentence points at a renamed key, which is the
                # wrong lead when every retired key is a vehicle parameter:
                # those moved to another FILE, and the hint says which.
                generic = (
                    ""
                    if len(vehicle_fields) == len(retired)
                    else " Use the canonical nested configuration schema."
                )
                raise ValueError(
                    "Retired simulation configuration key(s): "
                    + ", ".join(retired)
                    + "."
                    + generic
                    + migration_hint
                )
            unknown = sorted(_unknown_config_paths(updates, default_data))
            if unknown:
                raise ValueError(
                    "Unknown simulation configuration key(s): "
                    + ", ".join(unknown)
                    + ". Use the canonical nested configuration schema."
                )
        _deep_update(cfg, updates)
        if kind == "simulation":
            _reject_unsupported_color_mode(cfg)
            _warn_unreferenced_optional_inputs(path)
    return cfg


def _vehicle_profile_key_hint(updates: dict, fields: list[tuple[str, str]]) -> str:
    """Name the <vType> row that replaces retired simulation_config vehicle keys.

    The row is built from the values the file set, so it can be pasted as it
    stands. It names the type a flow flies when it names none
    (FLOW_ATTRIBUTE_DEFAULTS), because the row has to name SOME type and that
    is the one most scenarios fly.
    """
    attributes = []
    renamed = []
    for dotted, field in fields:
        section, key = dotted.split(".", 1)
        value = updates[section][key]
        text = "..." if isinstance(value, dict) else _attribute_text(value)
        attributes.append(f'{field}="{text}"')
        if field != key:
            renamed.append(f"{dotted} is the <vType> attribute {field}")
    vehicle_type = FLOW_ATTRIBUTE_DEFAULTS["vehicle_type"]
    return (
        "Vehicle parameters belong to a vehicle type and are set in "
        "demand_config.xml; a value here never took effect, because every "
        "type's profile defines the parameter and the profile always won. Set "
        "each one on the <vType> row of every type your flows fly, e.g. "
        f'<vTypes><vType vehicle_type="{vehicle_type}" '
        + " ".join(attributes)
        + "/></vTypes>"
        + ("; " + "; ".join(renamed) if renamed else "")
        + ". See doc/configuration/demand-config.md, 'Vehicle types'."
        + (_NO_EFFECT_NOTE if any(field in _NO_EFFECT_PROFILE_FIELDS for _, field in fields) else "")
    )


#: Profile fields a <vType> row accepts that do not change motion or energy
#: yet (mass and drag cancel in the force balance, inertia and payload are not
#: read), so moving one of them onto a <vType> row will not change a run.
_NO_EFFECT_PROFILE_FIELDS = frozenset({
    "mass", "payload", "inertia_xx", "inertia_yy", "inertia_zz",
    "drag_coefficient_x", "drag_coefficient_y", "drag_coefficient_z", "reference_area",
})
_NO_EFFECT_NOTE = (
    " Note: mass, payload, inertia_*, drag_coefficient_* and reference_area are "
    "accepted on <vType> but do not change motion or energy yet."
)


def _reject_unsupported_color_mode(cfg) -> None:
    visualization = cfg.get("visualization")
    if not isinstance(visualization, dict):
        return
    value = visualization.get("color_mode")
    if value in VISUALIZATION_COLOR_MODES:
        return
    raise ValueError(
        f"visualization.color_mode {value!r} is not supported; use one of: "
        + ", ".join(VISUALIZATION_COLOR_MODES)
        + ". 'flight_state' colors each vehicle by its flight phase and "
        "'layer' by its altitude layer."
    )


# Canonical filenames for each OPTIONAL input, as produced by the Airspace
# Network Editor and used throughout the docs and the shipped scenarios.
#
# A file with one of these names sitting in a scenario's config directory
# while the simulation config declares no matching ``input`` attribute has
# almost certainly been authored and then silently forgotten. That is exactly
# how ``example/scenarios/case_study/config/additional.xml`` -- a fully
# populated file including ``network_smoothing enabled="true"`` -- went unread
# by that scenario for the whole life of the published case study: no error, no
# warning, and a simulation that behaved as if the file did not exist.
#
# Writing the option explicitly empty (``<additional_file value=""/>``) is an
# explicit "present but deliberately not loaded" and silences the warning.
# Omitting the option entirely does not.
_OPTIONAL_INPUT_CONVENTIONS = {
    "additional.xml": "additional_file",
    "operation_strategy.xml": "operation_strategy_file",
    "infrastructure.osm": "infrastructure_file",
}

# Options that may name several files at once. Only for these can a declared
# option still leave the conventional file unread; a single-valued option that
# names another file (``operation_strategy_file`` set to
# ``operation_strategy_4d_volume.xml``) is a deliberate choice of input, not a
# forgotten one.
_MULTI_VALUED_OPTIONAL_INPUTS = frozenset({"additional_file"})


def unreferenced_optional_config_files(config_path, *, base_dir=None):
    """Optional config files next to *config_path* that it never references.

    Returns a list of ``(config_path, input_key, unreferenced_file_path)``
    triples, one per recognised optional input file that exists in the
    scenario's config directory while the simulation config omits its option
    entirely, or (for a multi-valued option such as ``additional_file``)
    lists other files but not this one. A single-valued option that is
    declared, whatever it names, is a deliberate choice and is not reported.
    """
    resolved = resolve_path(config_path, base_dir=base_dir)
    if not resolved or not os.path.exists(resolved):
        return []
    try:
        raw = load_simulation_document(resolved)
    except Exception:
        # Malformed files are reported by the real loader/validator; this
        # advisory check must never be the thing that raises.
        return []
    declared = raw.get("input") if isinstance(raw, dict) else None
    declared = declared if isinstance(declared, dict) else {}
    directory = os.path.dirname(os.path.abspath(str(resolved)))
    findings = []
    for filename, key in sorted(_OPTIONAL_INPUT_CONVENTIONS.items()):
        candidate = os.path.join(directory, filename)
        if not os.path.exists(candidate):
            continue
        if key not in declared:
            findings.append((os.path.abspath(str(resolved)), key, candidate))
            continue
        if key not in _MULTI_VALUED_OPTIONAL_INPUTS:
            # A declared single-valued option is a deliberate choice: naming
            # operation_strategy_4d_volume.xml means "load THAT strategy",
            # and the conventional operation_strategy.xml beside it is simply
            # another scenario variant, not a forgotten input.
            continue
        # A multi-valued option (additional_file) may name several files, so
        # "declared" is not enough: this particular file has to be among them.
        # An option declared EMPTY stays the explicit "deliberately not loaded".
        listed = split_input_file_list(declared[key])
        if listed and not any(
            os.path.basename(_normalize_relative_path(name)) == filename
            for name in listed
        ):
            findings.append((os.path.abspath(str(resolved)), key, candidate))
    return findings


def _option_is_declared(config, key) -> bool:
    try:
        raw = load_simulation_document(config)
    except Exception:
        return False
    declared = raw.get("input") if isinstance(raw, dict) else None
    return isinstance(declared, dict) and key in declared


def _unreferenced_reason(config, key) -> str:
    """Why an optional input is unread: the option is absent, or omits it."""
    if _option_is_declared(config, key):
        return f"{config} lists input.{key} without it"
    return f"{config} declares no input.{key} option"


def _warn_unreferenced_optional_inputs(config_path) -> None:
    for config, key, unreferenced in unreferenced_optional_config_files(config_path):
        name = os.path.basename(unreferenced)
        if _option_is_declared(config, key):
            remedy = (
                f"Add {name} to the comma-separated <{key}> value to load it"
            )
        else:
            remedy = (
                f"Add <{key} value=\"{name}\"/> to <input> to load it, or "
                f"<{key} value=\"\"/> to record that it is deliberately unused"
            )
        warnings.warn(
            f"{unreferenced} exists but is NOT loaded: "
            f"{_unreferenced_reason(config, key)}, so the simulation runs as "
            f"if that file were absent. {remedy}.",
            UserWarning,
            stacklevel=3,
        )


# Retired demand sections. Demand is authored as ONE <flows> list; a flow is
# an OD flow (origin + destination) or a route flow (route).
_RETIRED_DEMAND_SECTIONS = {
    "od_demand": "<flows><flow origin=\"...\" destination=\"...\" .../></flows>",
    "route_demand": "<flows><flow flow_id=\"...\" route=\"...\" .../></flows>",
    "traffic": (
        "author the demand you want as <flow> rows; there is no aggregate "
        "last resort, and a scenario with no flows runs empty"
    ),
    "demand_defaults": (
        "a <flow> attribute already has a schema default; define a vehicle "
        "type and reference it from the rows that need it"
    ),
}


def _reject_child_element_values(element, label):
    child_tags = sorted({str(child.tag) for child in element})
    if not child_tags:
        return
    rendered = " ".join(f'{tag}="..."' for tag in child_tags)
    raise ValueError(
        f"{label} uses child element(s) {', '.join(child_tags)}. "
        f"Values are XML attributes, never element text: <{element.tag} {rendered}/>."
    )


#: Row containers of a demand document, mapped to the row element each holds.
#: ``<vTypes>`` DEFINES the types; ``<flows>`` references them by name. Both are
#: attribute-style rows, and both are optional: a document may define types
#: without flows (a library file listed alongside another demand file) or fly
#: only built-in types.
_DEMAND_ROW_CONTAINERS = {"flows": "flow", "vTypes": "vType"}

# Every element a demand document may carry at top level. Derived from what the
# loader actually reads: whatever singleton blocks ``DEFAULT_DEMAND_CONFIG``
# declares, plus the row containers.
_DEMAND_DOCUMENT_SECTIONS = frozenset(DEFAULT_DEMAND_CONFIG) | set(_DEMAND_ROW_CONTAINERS)


def _validate_demand_document_shape(path):
    """Reject retired demand sections and child-element values.

    Every demand element is attribute-style: the repeated ``<flow>`` rows and
    the singleton ``<traffic>`` / ``<demand_defaults>`` blocks alike. ``<flows>``
    is the only container, and it groups rather than carrying a value.
    """
    root = ET.parse(path).getroot()
    retired = [tag for tag in _RETIRED_DEMAND_SECTIONS if root.find(tag) is not None]
    if retired:
        hints = "; ".join(f"<{tag}> -> {_RETIRED_DEMAND_SECTIONS[tag]}" for tag in retired)
        raise ValueError(
            "Retired demand section(s) "
            + ", ".join(f"<{tag}>" for tag in retired)
            + f". Demand is authored as one <flows> list: {hints}."
        )
    # Closed world. A demand document used to accept any element it did not
    # recognise, so <flow> misspelled as <flows><Flow/></flows>, or <flows>
    # written as <flow>, produced a document with zero flows and no complaint.
    # That is the input half of the failure the aggregate fallback used to
    # complete: an unnoticed typo, then a run.
    unknown_sections = sorted(
        {child.tag for child in root} - _DEMAND_DOCUMENT_SECTIONS
    )
    if unknown_sections:
        raise ValueError(
            "Unknown demand section(s) "
            + ", ".join(f"<{tag}>" for tag in unknown_sections)
            + ". A demand document carries "
            + ", ".join(f"<{tag}>" for tag in sorted(_DEMAND_DOCUMENT_SECTIONS))
            + " only, and every flow row is a <flow> inside <flows>."
        )
    for container, row in _DEMAND_ROW_CONTAINERS.items():
        for section in root.findall(container):
            unknown_rows = sorted({child.tag for child in section} - {row})
            if unknown_rows:
                raise ValueError(
                    f"Unknown element(s) inside <{container}>: "
                    + ", ".join(f"<{tag}>" for tag in unknown_rows)
                    + f". Every row of <{container}> is a <{row}>."
                )
            for index, record in enumerate(section.findall(row)):
                _reject_child_element_values(record, f"<{row}> #{index + 1}")


def load_demand_config(path=None, *, base_dir=None):
    """Load the canonical nested demand configuration with defaults applied."""
    resolved = resolve_path(
        path or os.path.join(CONFIG_DIR, "demand_config.xml"),
        base_dir=base_dir,
    )
    # A NAMED file that is not there is a typo, not an empty demand. Since a
    # document with no flows now runs empty by design, a silently missing file
    # would produce a completed run on no demand and no complaint -- the input
    # half of the failure the retired <traffic> block used to complete. The
    # default path staying absent is legitimate (an ACI session authors its
    # own requests), so only an explicit path is checked.
    if path and not os.path.exists(resolved):
        raise FileNotFoundError(
            f"Missing demand config file: {resolved}. A demand document is a "
            "list of <flow> rows; create one, and for a run with no scripted "
            "demand give it no <flow> rows (input.demand_file itself is required)."
        )
    if (
        resolved
        and os.path.splitext(str(resolved))[1].lower() == ".xml"
        and os.path.exists(resolved)
    ):
        _validate_demand_document_shape(resolved)
    cfg = _load_config(
        path,
        DEFAULT_DEMAND_CONFIG,
        "demand_config.xml",
        "demand",
        base_dir=base_dir,
    )
    # <vTypes> is a list of rows, not a keyed section, so it is parsed from the
    # document rather than merged out of the defaults tree.
    if (
        resolved
        and os.path.splitext(str(resolved))[1].lower() == ".xml"
        and os.path.exists(resolved)
    ):
        cfg.update(_parse_vehicle_types(ET.parse(resolved).getroot()))
    # Compile once for schema/row validation, but never inject the derived
    # runtime views back into the canonical user configuration tree.
    _configured_demand_streams(cfg)
    return cfg


def get_vehicle_types(demand_file=None, *, base_dir=None):
    """The ``<vTypes>`` rows of a demand configuration, in document order."""
    cfg = load_demand_config(demand_file, base_dir=base_dir)
    return list(cfg.get("vTypes", []))


def load_simulation_config(path=None):
    """Load the canonical nested simulation configuration with defaults applied.

    An explicitly named *path* must exist. Falling back to the built-in
    defaults for a mistyped path used to start a complete run on the default
    network with no operation strategy and no outputs, and no complaint.
    """
    if path not in {None, ""}:
        resolved = resolve_path(path)
        if not resolved or not os.path.exists(resolved):
            raise FileNotFoundError(
                f"Missing simulation config file: {resolved or path}"
            )
    return _load_config(
        path,
        DEFAULT_SIMULATION_CONFIG,
        "simulation_config.xml",
        "simulation",
    )


def explicit_uncertainty_paths(path=None, *, base_dir=None):
    """Return the dotted uncertainty keys explicitly present in a config file.

    The loader merges user files over ``DEFAULT_SIMULATION_CONFIG``, so the
    merged tree cannot distinguish "user set this" from "default filled this
    in". Infrastructure-derived support conditions must only fill keys the
    user left unset, so this helper re-reads the raw file and reports which
    ``uncertainty`` leaves the user actually wrote (empty-string values count
    as unset). Example result: ``{"enabled", "nav.position_error_std"}``.
    """
    resolved = resolve_path(
        path or os.path.join(CONFIG_DIR, "simulation_config.xml"),
        base_dir=base_dir,
    )
    if not resolved or not os.path.exists(resolved):
        return set()
    data = load_simulation_document(resolved)
    if not isinstance(data, dict):
        return set()
    uncertainty = data.get("uncertainty")
    paths: set[str] = set()

    def _walk(node, prefix):
        for key, value in node.items():
            dotted = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(value, dict):
                _walk(value, dotted)
            elif value != "":
                paths.add(dotted)

    if isinstance(uncertainty, dict):
        _walk(uncertainty, "")
    return paths


def validate_simulation_config(path=None) -> dict:
    """Validate a simulation config enough for CLI and CI smoke checks.

    The validator checks parseability, referenced files, basic positive numeric
    fields, and operational model names. It deliberately avoids loading the full
    OSM network so validation remains fast and useful before expensive runs.
    """
    errors: list[str] = []
    warnings: list[str] = []
    resolved_path = resolve_path(path or os.path.join(CONFIG_DIR, "simulation_config.xml"))
    config_base_dir = config_dir_for_path(resolved_path)
    try:
        cfg = load_simulation_config(resolved_path)
    except Exception as exc:
        return {
            "ok": False,
            "path": str(resolved_path),
            "errors": [f"Could not load simulation config: {exc}"],
            "warnings": [],
        }

    _validate_referenced_file(cfg, "input.network_file", required=True, errors=errors, warnings=warnings, base_dir=config_base_dir)
    _validate_referenced_file(cfg, "input.demand_file", required=True, errors=errors, warnings=warnings, base_dir=config_base_dir)
    _validate_referenced_file(cfg, "input.background_osm_file", required=False, errors=errors, warnings=warnings, base_dir=config_base_dir)
    _validate_referenced_file_list(cfg, "input.additional_file", errors=errors, base_dir=config_base_dir)
    _validate_referenced_file(cfg, "input.infrastructure_file", required=False, errors=errors, warnings=warnings, base_dir=config_base_dir)
    _validate_referenced_file(cfg, "input.operation_strategy_file", required=False, errors=errors, warnings=warnings, base_dir=config_base_dir)

    # Recognised optional inputs sitting unreferenced next to the config: a
    # file that exists, looks authored, and is never read.
    for config, key, unreferenced in unreferenced_optional_config_files(resolved_path):
        warnings.append(
            f"{unreferenced} exists but is NOT loaded: "
            f"{_unreferenced_reason(config, key)}."
        )

    for dotted, minimum in SIMULATION_EXCLUSIVE_MINIMUMS.items():
        _validate_positive_number(cfg, dotted, minimum=minimum, errors=errors)
    for dotted in SIMULATION_NONNEGATIVE_KEYS:
        _validate_nonnegative_number(cfg, dotted, errors=errors)
    _validate_flight_mode_hysteresis(cfg, errors)
    _validate_simulation_time_window(cfg, errors)

    try:
        demand_path = cfg.get("input", {}).get("demand_file", "")
        load_demand_config(demand_path, base_dir=config_base_dir)
    except Exception as exc:
        errors.append(f"input.demand_file could not be loaded: {exc}")

    # The operation strategy is an independent, optional input.  Its loader
    # validates the strict v2 shape and every model selection before runtime.
    strategy_file = str(
        cfg.get("input", {}).get("operation_strategy_file", "") or ""
    ).strip()
    if strategy_file:
        try:
            from loft.config.operation_strategy import load_operation_strategy

            load_operation_strategy(strategy_file, base_dir=config_base_dir)
        except Exception as exc:
            errors.append(f"input.operation_strategy_file validation failed: {exc}")

    return {
        "ok": not errors,
        "path": str(resolved_path),
        "errors": errors,
        "warnings": warnings,
    }


def _get_dotted(cfg: dict, dotted: str):
    value = cfg
    for part in dotted.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _validate_referenced_file(
    cfg: dict,
    dotted: str,
    *,
    required: bool,
    errors: list[str],
    warnings: list[str],
    base_dir: str | None = None,
) -> None:
    raw = _get_dotted(cfg, dotted)
    if raw in {None, ""}:
        if required:
            errors.append(f"{dotted} is required.")
        return
    resolved = resolve_path(str(raw), base_dir=base_dir)
    if not os.path.exists(resolved):
        errors.append(f"{dotted} does not exist: {resolved}")


def _validate_referenced_file_list(
    cfg: dict,
    dotted: str,
    *,
    errors: list[str],
    base_dir: str | None = None,
) -> None:
    """Check every file of a comma-separated path option, naming each offender."""
    for name in split_input_file_list(_get_dotted(cfg, dotted)):
        resolved = resolve_path(name, base_dir=base_dir)
        if not os.path.exists(resolved):
            errors.append(f"{dotted} does not exist: {resolved}")


def _validate_positive_number(cfg: dict, dotted: str, *, minimum: float, errors: list[str]) -> None:
    raw = _get_dotted(cfg, dotted)
    if raw in {None, ""}:
        errors.append(f"{dotted} is required.")
        return
    try:
        value = float(raw)
    except (TypeError, ValueError):
        errors.append(f"{dotted} must be numeric, got {raw!r}.")
        return
    if not math.isfinite(value):
        errors.append(f"{dotted} must be finite, got {raw!r}.")
        return
    if value <= minimum:
        errors.append(f"{dotted} must be greater than {minimum}.")


def _validate_nonnegative_number(cfg: dict, dotted: str, *, errors: list[str]) -> None:
    raw = _get_dotted(cfg, dotted)
    if raw in {None, ""}:
        errors.append(f"{dotted} is required.")
        return
    try:
        value = float(raw)
    except (TypeError, ValueError):
        errors.append(f"{dotted} must be numeric, got {raw!r}.")
        return
    if not math.isfinite(value):
        errors.append(f"{dotted} must be finite, got {raw!r}.")
        return
    if value < 0.0:
        errors.append(f"{dotted} must be greater than or equal to 0.0.")


def _validate_flight_mode_hysteresis(cfg: dict, errors: list[str]) -> None:
    raw_threshold = _get_dotted(cfg, "vehicle.climb_rate_threshold")
    raw_hysteresis = _get_dotted(cfg, "vehicle.flight_mode_hysteresis")
    try:
        threshold = float(raw_threshold)
        hysteresis = float(raw_hysteresis)
    except (TypeError, ValueError):
        return
    if not (math.isfinite(threshold) and math.isfinite(hysteresis)):
        return
    if threshold > 0.0 and hysteresis >= threshold:
        errors.append(
            "vehicle.flight_mode_hysteresis must be less than "
            "vehicle.climb_rate_threshold."
        )


def _validate_simulation_time_window(cfg: dict, errors: list[str]) -> None:
    time_cfg = cfg.get("time", {}) if isinstance(cfg, dict) else {}
    try:
        begin_s = float(time_cfg.get("begin", 0.0) or 0.0)
    except (TypeError, ValueError):
        errors.append("time.begin must be numeric.")
        return
    if not math.isfinite(begin_s):
        errors.append("time.begin must be finite.")
        return
    raw_end = time_cfg.get("end", "")
    if raw_end in {"", None}:
        try:
            duration_s = float(time_cfg.get("total_duration", 0.0) or 0.0)
        except (TypeError, ValueError):
            errors.append("time.total_duration must be numeric.")
            return
        if not math.isfinite(duration_s):
            errors.append("time.total_duration must be finite.")
            return
        if duration_s <= 0.0:
            errors.append("time.total_duration must be greater than 0.0.")
        return
    try:
        end_s = float(raw_end)
    except (TypeError, ValueError):
        errors.append("time.end must be numeric when provided.")
        return
    if not math.isfinite(end_s):
        errors.append("time.end must be finite when provided.")
        return
    if end_s <= begin_s:
        errors.append("time.end must be greater than time.begin.")


def get_arrival_rate_per_sec(demand_file=None, explicit_arrival_rate_per_sec=None, explicit_demand_rate_per_hour=None):
    if explicit_arrival_rate_per_sec is not None:
        return float(explicit_arrival_rate_per_sec)
    if explicit_demand_rate_per_hour is not None:
        return float(explicit_demand_rate_per_hour) / 3600.0
    cfg = load_demand_config(demand_file)
    return get_total_arrival_rate_from_config(cfg)


def get_od_arrival_rates(demand_file=None):
    cfg = load_demand_config(demand_file)
    return _configured_od_arrival_rates(cfg)


def get_od_demand_streams(demand_file=None):
    """The OD flows (origin + destination) of a demand configuration."""
    cfg = load_demand_config(demand_file)
    return _configured_od_demand_streams(cfg)


def get_route_demand_streams(demand_file=None):
    """The route flows (``route``) of a demand configuration."""
    cfg = load_demand_config(demand_file)
    return _configured_route_demand_streams(cfg)
