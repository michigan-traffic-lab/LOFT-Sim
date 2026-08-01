import json
import math
import os
import xml.etree.ElementTree as ET
from copy import deepcopy

from loft.core.arrival import expected_rate_per_sec, normalize_arrival_model
from loft.core.osm_schema import is_legacy_raw_derived_semantic_id

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_SCENARIO_DIR = os.path.join(BASE_DIR, "example", "scenarios", "default")
CONFIG_DIR = os.path.join(DEFAULT_SCENARIO_DIR, "config")

DEFAULT_DEMAND_CONFIG = {
    "traffic": {
        "arrival_rate_per_sec": 1000.0 / 3600.0,
    },
    "demand_defaults": {
        "vehicle_type": "hybrid",
        "priority_class": "regular",
        "priority_rank": 0,
        "begin_s": 0.0,
        "end_s": "",
    },
}

DEFAULT_SIMULATION_CONFIG = {
    "input": {
        "network_file": "example/scenarios/default/network/airspace_network_enriched.osm",
        "demand_file": "example/scenarios/default/config/demand_config.xml",
        "background_osm_file": "",
        "additional_file": "",
        "operation_strategy_file": "",
    },
    "runtime": {
        "gui": True,
        "random_seed": 2002,
        "randomize_seed": False,
    },
    "time": {
        "begin_s": 0.0,
        "step_s": 0.2,
        "end_s": "",
        "total_duration_s": 3600,
    },
    "vehicle": {
        "type": "hybrid",
        "profile_file": "",
        "cruise_speed_mps": 17.0,
        "climb_rate_threshold_mps": 0.5,
        "flight_mode_hysteresis_mps": 0.1,
        "planned_vertical_slope_threshold": 0.01,
    },
    "separation": {
        "safe_headway_m": 90.0,
        "stop_distance_m": 15.0,
        "stop_line_offset_m": 40.0,
        "queue_capture_distance_m": 5.0,
        "protected_exit_distance_m": 25.0,
        "protected_zone_timeout_s": 20.0,
        "node_occupancy_time_s": 2.0,
        "queue_gap_m": 90.0,
        "geofencing_buffer_m": 40.0,
        # Spatial radius of each airspace-unit control zone around its node.
        # intersection_control_radius_m should equal stop_line_offset_m so
        # that the zone boundary coincides with the FCFS stop line.
        "intersection_control_radius_m": 40.0,
        "vertiport_terminal_distance_m": 50.0,
        "vertiport_terminal_time_s": 5.0,
        "vertiport_clearance_altitude_m": 30.0,
    },
    "estimation": {
        "update_rate_hz": 5.0,
        "position_bias_std_m": 0.5,
        "altitude_bias_std_m": 0.2,
        "position_filter_gain": 0.45,
        "speed_filter_gain": 0.35,
        "heading_filter_gain": 0.3,
    },
    "guidance": {
        "control_update_rate_hz": 5.0,
        "priority_corridor_speed_mps": 17.0,
        "arterial_corridor_speed_mps": 14.0,
        "access_corridor_speed_mps": 9.0,
        "vertiport_interface_override_speed_mps": 9.0,
        "lateral_error_gain": 0.06,
        "vertical_error_gain": 0.2,
        "heading_time_constant_s": 2.0,
        "newell_time_shift_s": 1.0,
    },
    "dynamics": {
        "update_rate_hz": 20.0,
        "gravity_mps2": 9.80665,
        "inertia_xx_kgm2": 0.35,
        "inertia_yy_kgm2": 0.35,
        "inertia_zz_kgm2": 0.65,
        "reference_area_m2": 0.18,
        "drag_coefficient_x": 0.9,
        "drag_coefficient_y": 0.9,
        "drag_coefficient_z": 1.1,
        "max_control_accel_mps2": 10.0,
        "attitude_time_constant_s": 0.45,
        "attitude_damping_ratio": 0.9,
        "max_roll_deg": 25.0,
        "max_pitch_deg": 25.0,
        "max_body_rate_degps": 120.0,
    },
    "environment": {
        "mean_wind_x_mps": 1.5,
        "mean_wind_y_mps": 0.5,
        "base_density_kgpm3": 1.225,
        "base_temperature_c": 15.0,
        "density_scale_height_m": 8500.0,
        "temperature_lapse_c_per_m": 0.0065,
        "gust_amplitude_ratio": 0.35,
        "gust_frequency_hz": 0.0083333333,
        "gust_spatial_frequency_xy": 0.001,
        "vertical_wind_amplitude_mps": 0.1,
        "vertical_wind_spatial_frequency_xy": 0.0005,
        "vicinity_radius_m": 75.0,
        "nav_quality_altitude_slope": 0.0008,
        "nav_quality_density_penalty_per_vehpkm": 0.004,
        "min_nav_quality": 0.4,
        "comm_quality_wind_penalty": 0.15,
        "comm_quality_density_penalty_per_vehpkm": 0.006,
        "min_comm_quality": 0.3,
    },
    "performance": {
        "mass_kg": 10.0,
        "payload_kg": 0.0,
        "battery_capacity_j": 7200000.0,
        "max_speed_factor": 1.2,
        "min_ground_speed_mps": 0.0,
        "max_accel_mps2": 10.0,
        "max_decel_mps2": 10.0,
        "max_climb_rate_mps": 4.0,
        "max_descent_rate_mps": 3.0,
        "max_vertical_accel_mps2": 10.0,
        "max_turn_rate_degps": 20.0,
        "speed_response_time_constant_s": 2.0,
        "vertical_speed_response_time_constant_s": 2.0,
        "hover_power_w": 1800.0,
        "quadratic_speed_power_coeff": 8.0,
        "cubic_speed_power_coeff": 1.2,
        "climb_power_coeff": 250.0,
        "turn_power_coeff": 35.0,
    },
    "uncertainty": {
        "enabled": True,
        "navigation": {
            "position_error_std_m": 2.0,
            "velocity_error_std_mps": 0.5,
            "altitude_error_std_m": 3.0,
        },
        "control": {
            "speed_noise_std_mps": 0.2,
            "vertical_speed_noise_std_mps": 0.1,
        },
        "communication": {
            "latency_mean_s": 1.0,
            "latency_std_s": 0.2,
            "packet_loss_prob": 0.05,
            "update_rate_hz": 5.0,
        },
        "surveillance": {
            "enabled": False,
            "coverage_corridor_ids": "",
            "update_rate_hz": 5.0,
            "latency_mean_s": 0.5,
            "latency_std_s": 0.1,
            "detection_probability": 0.95,
            "position_error_std_m": 2.0,
            "velocity_error_std_mps": 0.5,
            "altitude_error_std_m": 3.0,
        },
    },
    "visualization": {
        "color_mode": "flight_state",
    },
    "map_context": {
        "place_name": "North Campus, Ann Arbor, USA",
        "building_safe_buffer_m": 15.0,
        "building_path_buffer_m": 30.0,
        "default_building_height_m": 30.0,
    },
    "output": {
        "summary": {
            "path": "",
            "interval_s": 60.0,
        },
        "fcd": {
            "path": "",
            "interval_s": 1.0,
        },
        "tripinfo": {
            "path": "",
        },
        "corridor_output": {
            "path": "",
            "interval_s": 60.0,
        },
        "element_output": {
            "path": "",
            "interval_s": 60.0,
        },
        "safety_metrics": {
            "path": "",
            "separation_threshold_m": "",
        },
        "preflight_schedule": {
            "path": "",
        },
    },
}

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
}
_RETIRED_SIMULATION_NESTED_KEYS = {
    ("input", "operating_policy_file"),
    ("vehicle", "waiting_speed_threshold_mps"),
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
    children = list(elem)
    if not children:
        return _coerce_scalar(elem.text or "")

    # XML attributes participate as ordinary keys (e.g. an operation-strategy
    # override may spell its target as <element element_id="...">); an
    # explicit child element with the same name wins over an attribute.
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


def _dict_to_xml(parent, data):
    if isinstance(data, dict):
        for key, value in data.items():
            child = ET.SubElement(parent, key)
            _dict_to_xml(child, value)
    elif isinstance(data, list):
        parent.text = ", ".join(str(v) for v in data)
    else:
        parent.text = str(data).lower() if isinstance(data, bool) else str(data)


def save_xml(path, data, root_tag="config"):
    """Write nested dictionaries as a small XML configuration file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    root = ET.Element(root_tag)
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
    under the repository root. Other relative output paths become relative to
    the config file directory when ``base_dir`` is supplied.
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
        raw = resolved.get("path", "")
        if raw:
            resolved["path"] = resolve_output_path(raw, base_dir=base_dir)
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


# CNS infrastructure-site sections of an additional configuration file.
# Canonical shape: one child element per site whose XML ATTRIBUTES carry the
# parameters, joined to a network node by ``node_id`` (or standalone with
# explicit ``lat``/``lon`` attributes):
#
#     <communication_sites>
#       <communication_site node_id="s1" comm_model="ppp_2d_sinr"
#                           coverage_radius="500" transmit_power_dbm="30"/>
#     </communication_sites>
_INFRASTRUCTURE_SITE_SECTIONS = {
    "communication_sites": "communication_site",
    "navigation_sites": "navigation_site",
    "surveillance_sites": "surveillance_site",
}


def _element_attributes(elem):
    return {str(key): _coerce_scalar(str(value)) for key, value in elem.attrib.items()}


def _parse_infrastructure_sections(root):
    """Parse the CNS site sections and corridor overrides of an additional
    configuration document (canonical attribute-style elements)."""
    sections = {}
    for section_tag, site_tag in _INFRASTRUCTURE_SITE_SECTIONS.items():
        section_elem = root.find(section_tag)
        if section_elem is None:
            continue
        sections[section_tag] = [
            _element_attributes(site_elem)
            for site_elem in section_elem.findall(site_tag)
        ]
    overrides_elem = root.find("corridor_overrides")
    if overrides_elem is not None:
        overrides = {}
        for corridor_elem in overrides_elem.findall("corridor"):
            attributes = _element_attributes(corridor_elem)
            corridor_id = str(attributes.pop("corridor_id", "") or "").strip()
            if corridor_id:
                overrides[corridor_id] = attributes
        sections["corridor_overrides"] = overrides
    return sections


def load_additional_config(path=None, *, base_dir=None):
    """Load an optional post-processing configuration file.

    Besides the generic nested-dict view, the CNS infrastructure sections
    (``communication_sites`` / ``navigation_sites`` / ``surveillance_sites``
    and ``corridor_overrides``) are parsed from their canonical
    attribute-style elements: each returned site entry is the plain attribute
    mapping of one site element, and ``corridor_overrides`` maps corridor ids
    to their metric attributes.
    """
    if path in {None, ""}:
        return {}
    resolved = resolve_path(path, base_dir=base_dir)
    if not os.path.exists(resolved):
        raise FileNotFoundError(f"Missing additional config file: {resolved}")
    data = _load_structured_file(resolved)
    data = data if isinstance(data, dict) else {}
    if os.path.splitext(resolved)[1].lower() == ".xml":
        data.update(_parse_infrastructure_sections(ET.parse(resolved).getroot()))
    return data


def _as_list(value):
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return value
    return [value]


_ARRIVAL_SOURCE_KEYS = {
    "arrival_rate_per_sec",
    "arrival_rate_per_hour",
    "rate_per_sec",
    "rate_per_hour",
    "vehs_per_hour",
    "vehsPerHour",
    "volume_per_hour",
    "period",
    "period_s",
    "poisson_period_s",
    "probability",
    "probability_per_second",
    "number",
}

_ARRIVAL_CONTROL_KEYS = {
    "arrival_model",
    "begin_s",
    "end_s",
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


def _parse_period(value):
    text = str(value or "").strip()
    if not text:
        return None, None
    lowered = text.lower()
    if lowered.startswith("exp(") and lowered.endswith(")"):
        return "poisson", max(0.0, float(text[text.find("(") + 1 : -1]))
    return "period", max(0.0, float(text))


def _arrival_spec(entry: dict, defaults: dict, *, context: str) -> dict:
    merged = dict(defaults)
    merged.update(entry)
    sources = []
    spec: dict[str, object] = {}

    if _nonblank(merged, "arrival_rate_per_sec", "rate_per_sec") is not None:
        rate = max(0.0, float(_nonblank(merged, "arrival_rate_per_sec", "rate_per_sec")))
        sources.append("arrival_rate_per_sec")
        spec["arrival_rate_per_sec"] = rate
        spec["arrival_rate_per_hour"] = rate * 3600.0
    elif _nonblank(merged, "arrival_rate_per_hour", "rate_per_hour") is not None:
        rate_per_hour = max(0.0, float(_nonblank(merged, "arrival_rate_per_hour", "rate_per_hour")))
        sources.append("arrival_rate_per_hour")
        spec["arrival_rate_per_hour"] = rate_per_hour
        spec["arrival_rate_per_sec"] = rate_per_hour / 3600.0

    if _nonblank(merged, "vehs_per_hour", "vehsPerHour", "volume_per_hour") is not None:
        vehs_per_hour = max(0.0, float(_nonblank(merged, "vehs_per_hour", "vehsPerHour", "volume_per_hour")))
        sources.append("vehs_per_hour")
        spec["vehs_per_hour"] = vehs_per_hour
        spec["volume_per_hour"] = vehs_per_hour
        spec["arrival_rate_per_hour"] = vehs_per_hour
        spec["arrival_rate_per_sec"] = vehs_per_hour / 3600.0

    if _nonblank(merged, "period", "period_s") is not None:
        implied_model, period_s = _parse_period(_nonblank(merged, "period", "period_s"))
        sources.append("period")
        if implied_model == "poisson":
            spec["poisson_period_s"] = period_s
            spec["arrival_rate_per_sec"] = 1.0 / period_s if period_s and period_s > 0.0 else 0.0
            spec["arrival_rate_per_hour"] = float(spec["arrival_rate_per_sec"]) * 3600.0
        else:
            spec["period_s"] = period_s

    if _nonblank(merged, "poisson_period_s") is not None:
        period_s = max(0.0, float(_nonblank(merged, "poisson_period_s")))
        sources.append("poisson_period_s")
        spec["poisson_period_s"] = period_s
        spec["arrival_rate_per_sec"] = 1.0 / period_s if period_s > 0.0 else 0.0
        spec["arrival_rate_per_hour"] = float(spec["arrival_rate_per_sec"]) * 3600.0

    if _nonblank(merged, "probability", "probability_per_second") is not None:
        probability = max(0.0, min(1.0, float(_nonblank(merged, "probability", "probability_per_second"))))
        sources.append("probability")
        spec["probability_per_second"] = probability

    if _nonblank(merged, "number") is not None:
        number = max(0, int(float(_nonblank(merged, "number"))))
        sources.append("number")
        spec["number"] = number

    if not sources:
        raise ValueError(f"{context} must define exactly one arrival model parameter.")
    if len(sources) > 1:
        raise ValueError(
            f"{context} defines mutually exclusive arrival parameters: {', '.join(sources)}."
        )

    raw_model = str(merged.get("arrival_model", "") or "").strip()
    if raw_model:
        model = normalize_arrival_model(raw_model)
    elif sources[0] in {"vehs_per_hour"}:
        model = "uniform"
    elif sources[0] == "period":
        model = "poisson" if "poisson_period_s" in spec else "period"
    elif sources[0] == "poisson_period_s":
        model = "poisson"
    elif sources[0] == "probability":
        model = "probability"
    elif sources[0] == "number":
        model = "number"
    else:
        model = "poisson"

    if model == "uniform" and "period_s" not in spec:
        rate = float(spec.get("arrival_rate_per_sec", 0.0) or 0.0)
        if rate <= 0.0:
            raise ValueError(f"{context} uniform arrival requires a positive rate or period_s.")
    if model == "period" and "period_s" not in spec:
        raise ValueError(f"{context} period arrival requires period_s.")
    if model == "poisson" and float(spec.get("arrival_rate_per_sec", 0.0) or 0.0) <= 0.0:
        raise ValueError(f"{context} poisson arrival requires a positive rate or poisson_period_s.")
    if model == "probability" and "probability_per_second" not in spec:
        raise ValueError(f"{context} probability arrival requires probability_per_second.")
    if model == "number" and "number" not in spec:
        raise ValueError(f"{context} number arrival requires number.")

    spec["arrival_model"] = model
    spec["begin_s"] = max(0.0, float(merged.get("begin_s", 0.0) or 0.0))
    raw_end = merged.get("end_s", "")
    spec["end_s"] = "" if raw_end in {"", None} else max(0.0, float(raw_end))
    spec["arrival_rate_per_sec"] = expected_rate_per_sec(spec)
    spec["arrival_rate_per_hour"] = float(spec["arrival_rate_per_sec"]) * 3600.0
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


_OD_DEMAND_RESERVED_KEYS = {
    "id",
    "origin",
    "destination",
    "routing_mode",
    "route_id",
    "route_ids",
    "route_distribution",
}


# Retired demand keys are rejected loudly with their rename target so an old
# configuration cannot silently lose its routing/identity intent.
_RETIRED_DEMAND_KEY_HINTS = {
    "origin_object_id": "origin",
    "destination_object_id": "destination",
    "route_object_id": "route_id",
}


def _reject_retired_demand_keys(entry: dict, context: str) -> None:
    retired = sorted(set(entry) & set(_RETIRED_DEMAND_KEY_HINTS))
    if retired:
        targets = sorted({_RETIRED_DEMAND_KEY_HINTS[key] for key in retired})
        raise ValueError(
            f"{context} uses retired shared-ID demand field(s); rename them to the "
            f"canonical field(s) {', '.join(targets)}. Values are semantic node/route "
            "IDs from the network file."
        )


def _reject_raw_derived_demand_references(entry: dict, context: str) -> None:
    """Keep raw OSM structural IDs out of every canonical demand interface."""

    values = [
        str(entry.get(key, "") or "").strip()
        for key in ("origin", "destination", "route_id")
    ]
    route_ids = str(entry.get("route_ids", "") or "").strip()
    if route_ids:
        values.extend(token.strip() for token in route_ids.replace(";", ",").split(","))
    if any(is_legacy_raw_derived_semantic_id(value) for value in values if value):
        raise ValueError(
            f"{context} uses a raw-derived structural reference in a canonical demand "
            "ID field; migrate it to the network's semantic node_id or route_id"
        )


def _demand_defaults(cfg):
    defaults = cfg.get("demand_defaults", {})
    if not isinstance(defaults, dict):
        defaults = {}
    result = {
        "vehicle_type": "hybrid",
        "priority_class": "regular",
        "priority_rank": 0,
        "begin_s": 0.0,
        "end_s": "",
    }
    result.update({str(key): value for key, value in defaults.items()})
    return result


def _configured_od_demand_streams(cfg):
    od_cfg = cfg.get("od_demand", {})
    if not isinstance(od_cfg, dict):
        return []

    defaults = _demand_defaults(cfg)
    streams = []
    for index, entry in enumerate(_as_list(od_cfg.get("od_pair", []))):
        if not isinstance(entry, dict):
            continue
        entry_context = f"od_pair #{index + 1}"
        _reject_retired_demand_keys(entry, entry_context)
        _reject_raw_derived_demand_references(entry, entry_context)
        origin = str(entry.get("origin", "")).strip()
        destination = str(entry.get("destination", "")).strip()
        if origin and destination and origin != destination:
            context = f"od_pair {origin}->{destination}"
            arrival = _arrival_spec(entry, defaults, context=context)
            params = _fixed_parameters(entry, defaults, _OD_DEMAND_RESERVED_KEYS, context=context)
            routing_mode = str(entry.get("routing_mode", "") or "").strip().lower().replace("-", "_")
            if not routing_mode:
                if str(entry.get("route_distribution", "") or "").strip():
                    routing_mode = "route_distribution"
                elif str(entry.get("route_ids", "") or "").strip() or str(entry.get("route_id", "") or "").strip():
                    routing_mode = "route"
                else:
                    routing_mode = "shortest_path"
            stream = {
                "id": str(entry.get("id", "") or f"{origin}->{destination}").strip(),
                "origin": origin,
                "destination": destination,
                "routing_mode": routing_mode,
                "route_id": str(entry.get("route_id", "") or "").strip(),
                "route_ids": str(entry.get("route_ids", "") or "").strip(),
                "route_distribution": str(entry.get("route_distribution", "") or "").strip(),
            }
            stream.update(arrival)
            stream.update(params)
            streams.append(stream)
    return streams


_ROUTE_DEMAND_RESERVED_KEYS = {
    "id",
    "route",
    "route_id",
    "origin",
    "destination",
}


def _configured_route_demand_streams(cfg):
    route_cfg = cfg.get("route_demand", {})
    if not isinstance(route_cfg, dict):
        return []

    defaults = _demand_defaults(cfg)
    streams = []
    for index, entry in enumerate(_as_list(route_cfg.get("route", []))):
        if not isinstance(entry, dict):
            continue
        entry_context = f"route demand entry #{index + 1}"
        _reject_retired_demand_keys(entry, entry_context)
        _reject_raw_derived_demand_references(entry, entry_context)
        route_id = str(entry.get("route_id", "")).strip()
        origin = str(entry.get("origin", "")).strip()
        destination = str(entry.get("destination", "")).strip()
        if route_id:
            context = f"route demand {route_id}"
            if not origin or not destination:
                raise ValueError(f"{context} must define origin and destination.")
            arrival = _arrival_spec(entry, defaults, context=context)
            params = _fixed_parameters(entry, defaults, _ROUTE_DEMAND_RESERVED_KEYS, context=context)
            stream = {
                "id": str(entry.get("id", "") or route_id).strip(),
                "route_id": route_id,
                "origin": origin,
                "destination": destination,
            }
            stream.update(arrival)
            stream.update(params)
            streams.append(stream)
    return streams


def _configured_od_arrival_rates(cfg):
    rates = {}
    for stream in _configured_od_demand_streams(cfg):
        key = (stream["origin"], stream["destination"])
        rates[key] = rates.get(key, 0.0) + float(stream["arrival_rate_per_sec"])
    return rates


def get_total_arrival_rate_from_config(cfg):
    """Compile the aggregate rate from a canonical nested demand tree."""
    od_rates = _configured_od_arrival_rates(cfg)
    route_streams = _configured_route_demand_streams(cfg)
    total = sum(float(rate) for rate in od_rates.values()) if od_rates else 0.0
    total += sum(expected_rate_per_sec(stream) for stream in route_streams)
    if total > 0.0:
        return total
    return float(cfg["traffic"]["arrival_rate_per_sec"])


def ensure_default_config_files():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    defaults = {
        os.path.join(CONFIG_DIR, "demand_config.xml"): (DEFAULT_DEMAND_CONFIG, "demand_config"),
        os.path.join(CONFIG_DIR, "simulation_config.xml"): (DEFAULT_SIMULATION_CONFIG, "simulation_config"),
    }
    for path, (data, root_tag) in defaults.items():
        if not os.path.exists(path):
            save_xml(path, data, root_tag=root_tag)


def _load_config(path, default_data, default_filename, kind, *, base_dir=None):
    ensure_default_config_files()
    cfg = deepcopy(default_data)
    path = resolve_path(path or os.path.join(CONFIG_DIR, default_filename), base_dir=base_dir)
    if os.path.exists(path):
        updates = _load_structured_file(path)
        if kind == "simulation" and isinstance(updates, dict):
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
                if "input.operating_policy_file" in retired:
                    hints.append("Rename it to input.operation_strategy_file and migrate the file to schema v2.")
                if any(key in retired for key in ("strategic_planning", "tactical", "contingency")):
                    hints.append("Operation layers belong in the optional operation_strategy.xml input.")
                migration_hint = (" " + " ".join(hints)) if hints else ""
                raise ValueError(
                    "Retired simulation configuration key(s): "
                    + ", ".join(retired)
                    + ". Use the canonical nested configuration schema."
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
    return cfg


def load_demand_config(path=None, *, base_dir=None):
    """Load the canonical nested demand configuration with defaults applied."""
    cfg = _load_config(
        path,
        DEFAULT_DEMAND_CONFIG,
        "demand_config.xml",
        "demand",
        base_dir=base_dir,
    )
    # Compile once for schema/row validation, but never inject the derived
    # runtime views back into the canonical user configuration tree.
    _configured_od_demand_streams(cfg)
    _configured_route_demand_streams(cfg)
    return cfg


def load_simulation_config(path=None):
    """Load the canonical nested simulation configuration with defaults applied."""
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
    as unset). Example result: ``{"enabled", "navigation.position_error_std_m"}``.
    """
    resolved = resolve_path(
        path or os.path.join(CONFIG_DIR, "simulation_config.xml"),
        base_dir=base_dir,
    )
    if not resolved or not os.path.exists(resolved):
        return set()
    data = _load_structured_file(resolved)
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
    _validate_referenced_file(cfg, "input.additional_file", required=False, errors=errors, warnings=warnings, base_dir=config_base_dir)
    _validate_referenced_file(cfg, "input.operation_strategy_file", required=False, errors=errors, warnings=warnings, base_dir=config_base_dir)
    _validate_referenced_file(cfg, "vehicle.profile_file", required=False, errors=errors, warnings=warnings, base_dir=config_base_dir)

    for dotted, minimum in {
        "time.begin_s": -1.0,
        "time.step_s": 0.0,
        "vehicle.cruise_speed_mps": 0.0,
        "vehicle.climb_rate_threshold_mps": 0.0,
        "separation.safe_headway_m": 0.0,
        "separation.queue_gap_m": 0.0,
        "guidance.control_update_rate_hz": 0.0,
        "guidance.vertiport_interface_override_speed_mps": 0.0,
        "dynamics.update_rate_hz": 0.0,
    }.items():
        _validate_positive_number(cfg, dotted, minimum=minimum, errors=errors)
    for dotted in (
        "vehicle.flight_mode_hysteresis_mps",
        "vehicle.planned_vertical_slope_threshold",
        "separation.vertiport_terminal_distance_m",
        "separation.vertiport_terminal_time_s",
        "separation.vertiport_clearance_altitude_m",
    ):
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
    raw_threshold = _get_dotted(cfg, "vehicle.climb_rate_threshold_mps")
    raw_hysteresis = _get_dotted(cfg, "vehicle.flight_mode_hysteresis_mps")
    try:
        threshold = float(raw_threshold)
        hysteresis = float(raw_hysteresis)
    except (TypeError, ValueError):
        return
    if not (math.isfinite(threshold) and math.isfinite(hysteresis)):
        return
    if threshold > 0.0 and hysteresis >= threshold:
        errors.append(
            "vehicle.flight_mode_hysteresis_mps must be less than "
            "vehicle.climb_rate_threshold_mps."
        )


def _validate_simulation_time_window(cfg: dict, errors: list[str]) -> None:
    time_cfg = cfg.get("time", {}) if isinstance(cfg, dict) else {}
    try:
        begin_s = float(time_cfg.get("begin_s", 0.0) or 0.0)
    except (TypeError, ValueError):
        errors.append("time.begin_s must be numeric.")
        return
    if not math.isfinite(begin_s):
        errors.append("time.begin_s must be finite.")
        return
    raw_end = time_cfg.get("end_s", "")
    if raw_end in {"", None}:
        try:
            duration_s = float(time_cfg.get("total_duration_s", 0.0) or 0.0)
        except (TypeError, ValueError):
            errors.append("time.total_duration_s must be numeric.")
            return
        if not math.isfinite(duration_s):
            errors.append("time.total_duration_s must be finite.")
            return
        if duration_s <= 0.0:
            errors.append("time.total_duration_s must be greater than 0.0.")
        return
    try:
        end_s = float(raw_end)
    except (TypeError, ValueError):
        errors.append("time.end_s must be numeric when provided.")
        return
    if not math.isfinite(end_s):
        errors.append("time.end_s must be finite when provided.")
        return
    if end_s <= begin_s:
        errors.append("time.end_s must be greater than time.begin_s.")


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
    cfg = load_demand_config(demand_file)
    return _configured_od_demand_streams(cfg)


def get_route_demand_streams(demand_file=None):
    cfg = load_demand_config(demand_file)
    return _configured_route_demand_streams(cfg)
