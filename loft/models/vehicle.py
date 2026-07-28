from __future__ import annotations

from copy import deepcopy


VEHICLE_TYPE_QUADROTOR = "quadrotor"
VEHICLE_TYPE_FIXED_WING = "fixed_wing"
VEHICLE_TYPE_HYBRID = "hybrid"


DEFAULT_VEHICLE_TYPE = VEHICLE_TYPE_HYBRID

PERFORMANCE_PROFILE_KEYS = {
    "mass_kg",
    "payload_kg",
    "battery_capacity_j",
    "min_airspeed_mps",
    "max_speed_factor",
    "max_accel_mps2",
    "max_decel_mps2",
    "max_climb_rate_mps",
    "max_descent_rate_mps",
    "max_vertical_accel_mps2",
    "max_turn_rate_degps",
    "speed_response_time_constant_s",
    "vertical_speed_response_time_constant_s",
    "hover_power_w",
    "quadratic_speed_power_coeff",
    "cubic_speed_power_coeff",
    "climb_power_coeff",
    "turn_power_coeff",
}

DYNAMICS_PROFILE_KEYS = {
    "inertia_xx_kgm2",
    "inertia_yy_kgm2",
    "inertia_zz_kgm2",
    "reference_area_m2",
    "drag_coefficient_x",
    "drag_coefficient_y",
    "drag_coefficient_z",
    "max_control_accel_mps2",
    "attitude_time_constant_s",
    "attitude_damping_ratio",
    "max_roll_deg",
    "max_pitch_deg",
    "max_body_rate_degps",
}


VEHICLE_PROFILES = {
    VEHICLE_TYPE_QUADROTOR: {
        "label": "Quadrotor",
        "performance": {
            "mass_kg": 10.0,
            "payload_kg": 0.0,
            "battery_capacity_j": 7.2e6,
            "min_airspeed_mps": 0.0,
            "max_speed_factor": 1.2,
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
        "dynamics": {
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
    },
    VEHICLE_TYPE_FIXED_WING: {
        "label": "Fixed-wing",
        "performance": {
            "mass_kg": 18.0,
            "payload_kg": 2.0,
            "battery_capacity_j": 12.0e6,
            "min_airspeed_mps": 12.0,
            "max_speed_factor": 2.0,
            "max_accel_mps2": 10.0,
            "max_decel_mps2": 10.0,
            "max_climb_rate_mps": 3.0,
            "max_descent_rate_mps": 2.5,
            "max_vertical_accel_mps2": 10.0,
            "max_turn_rate_degps": 10.0,
            "speed_response_time_constant_s": 3.0,
            "vertical_speed_response_time_constant_s": 3.0,
            "hover_power_w": 900.0,
            "quadratic_speed_power_coeff": 4.0,
            "cubic_speed_power_coeff": 0.35,
            "climb_power_coeff": 320.0,
            "turn_power_coeff": 55.0,
        },
        "dynamics": {
            "inertia_xx_kgm2": 0.9,
            "inertia_yy_kgm2": 1.4,
            "inertia_zz_kgm2": 2.0,
            "reference_area_m2": 0.75,
            "drag_coefficient_x": 0.18,
            "drag_coefficient_y": 0.8,
            "drag_coefficient_z": 0.9,
            "max_control_accel_mps2": 10.0,
            "attitude_time_constant_s": 0.8,
            "attitude_damping_ratio": 0.8,
            "max_roll_deg": 35.0,
            "max_pitch_deg": 15.0,
            "max_body_rate_degps": 70.0,
        },
    },
    VEHICLE_TYPE_HYBRID: {
        "label": "Hybrid VTOL",
        "performance": {
            "mass_kg": 25.0,
            "payload_kg": 4.0,
            "battery_capacity_j": 18.0e6,
            "min_airspeed_mps": 0.0,
            "max_speed_factor": 1.8,
            "max_accel_mps2": 10.0,
            "max_decel_mps2": 10.0,
            "max_climb_rate_mps": 3.5,
            "max_descent_rate_mps": 3.0,
            "max_vertical_accel_mps2": 10.0,
            "max_turn_rate_degps": 14.0,
            "speed_response_time_constant_s": 2.5,
            "vertical_speed_response_time_constant_s": 2.5,
            "hover_power_w": 2600.0,
            "quadratic_speed_power_coeff": 5.5,
            "cubic_speed_power_coeff": 0.6,
            "climb_power_coeff": 380.0,
            "turn_power_coeff": 50.0,
        },
        "dynamics": {
            "inertia_xx_kgm2": 1.2,
            "inertia_yy_kgm2": 1.6,
            "inertia_zz_kgm2": 2.4,
            "reference_area_m2": 0.65,
            "drag_coefficient_x": 0.35,
            "drag_coefficient_y": 0.75,
            "drag_coefficient_z": 0.9,
            "max_control_accel_mps2": 10.0,
            "attitude_time_constant_s": 0.65,
            "attitude_damping_ratio": 0.85,
            "max_roll_deg": 30.0,
            "max_pitch_deg": 20.0,
            "max_body_rate_degps": 90.0,
        },
    },
}


def canonicalize_vehicle_type(vehicle_type: str | None) -> str:
    normalized = str(vehicle_type or DEFAULT_VEHICLE_TYPE).strip().lower().replace("-", "_")
    aliases = {
        "quad": VEHICLE_TYPE_QUADROTOR,
        "multirotor": VEHICLE_TYPE_QUADROTOR,
        "multi_rotor": VEHICLE_TYPE_QUADROTOR,
        "fixedwing": VEHICLE_TYPE_FIXED_WING,
        "fixed_wing": VEHICLE_TYPE_FIXED_WING,
        "fixed-wing": VEHICLE_TYPE_FIXED_WING,
        "passenger_evtol": VEHICLE_TYPE_HYBRID,
        "hybrid_vtol": VEHICLE_TYPE_HYBRID,
        "vtol": VEHICLE_TYPE_HYBRID,
        "emergency": VEHICLE_TYPE_HYBRID,
    }
    return aliases.get(normalized, normalized)


def _deep_update(base: dict, updates: dict) -> dict:
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_update(base[key], value)
        else:
            base[key] = value
    return base


def _missing_profile_keys(profile: dict, block: str, required_keys: set[str]) -> set[str]:
    values = profile.get(block)
    if not isinstance(values, dict):
        return set(required_keys)
    return required_keys - set(values)


def _profile_label(vehicle_type: str) -> str:
    return vehicle_type.replace("_", " ").title()


def register_vehicle_profile(vehicle_type: str, profile: dict, source: str = "") -> str:
    """Register or override a vehicle profile.

    Existing built-in profiles may be partially overridden. New profile names
    must provide a complete performance and dynamics block so the simulation can
    construct both the performance and true-state models.
    """
    if not isinstance(profile, dict):
        raise ValueError(f"Vehicle profile '{vehicle_type}' must be a mapping")

    normalized = canonicalize_vehicle_type(vehicle_type)
    if normalized in VEHICLE_PROFILES:
        merged = deepcopy(VEHICLE_PROFILES[normalized])
        _deep_update(merged, profile)
        VEHICLE_PROFILES[normalized] = merged
        return normalized

    missing_performance = _missing_profile_keys(profile, "performance", PERFORMANCE_PROFILE_KEYS)
    missing_dynamics = _missing_profile_keys(profile, "dynamics", DYNAMICS_PROFILE_KEYS)
    if missing_performance or missing_dynamics:
        pieces = []
        if missing_performance:
            pieces.append("performance: " + ", ".join(sorted(missing_performance)))
        if missing_dynamics:
            pieces.append("dynamics: " + ", ".join(sorted(missing_dynamics)))
        source_text = f" in {source}" if source else ""
        raise ValueError(
            f"New vehicle profile '{vehicle_type}'{source_text} is missing required keys "
            + "; ".join(pieces)
        )

    VEHICLE_PROFILES[normalized] = {
        "label": profile.get("label", _profile_label(normalized)),
        "performance": dict(profile["performance"]),
        "dynamics": dict(profile["dynamics"]),
    }
    return normalized


def register_vehicle_profiles(profile_data: dict, source: str = "") -> list[str]:
    if not isinstance(profile_data, dict):
        raise ValueError(f"Vehicle profile config {source or ''} must contain a mapping")

    profiles = profile_data.get("vehicle_profiles", profile_data)
    profiles = profiles.get("profiles", profiles) if isinstance(profiles, dict) else profiles
    if not isinstance(profiles, dict):
        raise ValueError(f"Vehicle profile config {source or ''} must contain profile mappings")

    registered = []
    for vehicle_type, profile in profiles.items():
        registered.append(register_vehicle_profile(vehicle_type, profile, source=source))
    return registered


def normalize_vehicle_type(vehicle_type: str | None) -> str:
    normalized = canonicalize_vehicle_type(vehicle_type)
    if normalized not in VEHICLE_PROFILES:
        valid = ", ".join(sorted(VEHICLE_PROFILES))
        raise ValueError(f"Unsupported vehicle type '{vehicle_type}'. Valid values: {valid}")
    return normalized


def get_vehicle_profile(vehicle_type: str | None) -> dict:
    return deepcopy(VEHICLE_PROFILES[normalize_vehicle_type(vehicle_type)])


def parse_vehicle_access(value) -> set[str] | None:
    if value in {None, ""}:
        return None
    if isinstance(value, (list, tuple, set)):
        tokens = value
    else:
        tokens = str(value).replace(";", ",").replace("|", ",").split(",")
    allowed = {
        normalize_vehicle_type(token)
        for token in tokens
        if str(token).strip().lower() not in {"", "all", "any", "*", "yes"}
    }
    return allowed or None


def vehicle_access_to_text(vehicle_access: set[str] | None) -> str:
    if not vehicle_access:
        return "all"
    return ",".join(sorted(vehicle_access))
