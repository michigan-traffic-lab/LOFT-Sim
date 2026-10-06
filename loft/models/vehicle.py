from __future__ import annotations

from copy import deepcopy


VEHICLE_TYPE_QUADROTOR = "quadrotor"
VEHICLE_TYPE_FIXED_WING = "fixed_wing"
VEHICLE_TYPE_HYBRID = "hybrid"


DEFAULT_VEHICLE_TYPE = VEHICLE_TYPE_HYBRID

PERFORMANCE_PROFILE_KEYS = {
    "mass",
    "payload",
    "battery_capacity",
    "min_airspeed",
    "max_speed_factor",
    "max_accel",
    "max_decel",
    "max_climb_rate",
    "max_descent_rate",
    "max_vertical_accel",
    "max_turn_rate",
    "speed_response_time_constant",
    "vertical_speed_response_time_constant",
    "hover_power",
    "quadratic_speed_power_coeff",
    "cubic_speed_power_coeff",
    "climb_power_coeff",
    "turn_power_coeff",
}

#: Recognised but not required. ``max_airspeed`` is the ABSOLUTE ceiling; a
#: profile that omits it falls back to ``max_speed_factor * cruise_speed``,
#: which is a ratio of a scenario knob and can therefore fall below the
#: profile's own ``min_airspeed``. Declaring it is how a profile states an
#: envelope that no scenario setting can invert.
OPTIONAL_PERFORMANCE_PROFILE_KEYS = {
    "max_airspeed",
}

DYNAMICS_PROFILE_KEYS = {
    "inertia_xx",
    "inertia_yy",
    "inertia_zz",
    "reference_area",
    "drag_coefficient_x",
    "drag_coefficient_y",
    "drag_coefficient_z",
    "max_control_accel",
    "attitude_time_constant",
    "attitude_damping_ratio",
    "max_roll",
    "max_pitch",
    "max_body_rate",
}


VEHICLE_PROFILES = {
    VEHICLE_TYPE_QUADROTOR: {
        "label": "Quadrotor",
        "performance": {
            "mass": 10.0,
            "payload": 0.0,
            "battery_capacity": 7.2e6,
            "min_airspeed": 0.0,
            "max_speed_factor": 1.2,
            "max_accel": 10.0,
            "max_decel": 10.0,
            "max_climb_rate": 4.0,
            "max_descent_rate": 3.0,
            "max_vertical_accel": 10.0,
            "max_turn_rate": 20.0,
            "speed_response_time_constant": 2.0,
            "vertical_speed_response_time_constant": 2.0,
            "hover_power": 1800.0,
            "quadratic_speed_power_coeff": 8.0,
            "cubic_speed_power_coeff": 1.2,
            "climb_power_coeff": 250.0,
            "turn_power_coeff": 35.0,
        },
        "dynamics": {
            "inertia_xx": 0.35,
            "inertia_yy": 0.35,
            "inertia_zz": 0.65,
            "reference_area": 0.18,
            "drag_coefficient_x": 0.9,
            "drag_coefficient_y": 0.9,
            "drag_coefficient_z": 1.1,
            "max_control_accel": 10.0,
            "attitude_time_constant": 0.45,
            "attitude_damping_ratio": 0.9,
            "max_roll": 25.0,
            "max_pitch": 25.0,
            "max_body_rate": 120.0,
        },
    },
    VEHICLE_TYPE_FIXED_WING: {
        "label": "Fixed-wing",
        "performance": {
            "mass": 18.0,
            "payload": 2.0,
            "battery_capacity": 12.0e6,
            "min_airspeed": 12.0,
            "max_speed_factor": 2.0,
            "max_accel": 10.0,
            "max_decel": 10.0,
            "max_climb_rate": 3.0,
            "max_descent_rate": 2.5,
            "max_vertical_accel": 10.0,
            "max_turn_rate": 10.0,
            "speed_response_time_constant": 3.0,
            "vertical_speed_response_time_constant": 3.0,
            "hover_power": 900.0,
            "quadratic_speed_power_coeff": 4.0,
            "cubic_speed_power_coeff": 0.35,
            "climb_power_coeff": 320.0,
            "turn_power_coeff": 55.0,
        },
        "dynamics": {
            "inertia_xx": 0.9,
            "inertia_yy": 1.4,
            "inertia_zz": 2.0,
            "reference_area": 0.75,
            "drag_coefficient_x": 0.18,
            "drag_coefficient_y": 0.8,
            "drag_coefficient_z": 0.9,
            "max_control_accel": 10.0,
            "attitude_time_constant": 0.8,
            "attitude_damping_ratio": 0.8,
            "max_roll": 35.0,
            "max_pitch": 15.0,
            "max_body_rate": 70.0,
        },
    },
    VEHICLE_TYPE_HYBRID: {
        "label": "Hybrid VTOL",
        "performance": {
            "mass": 25.0,
            "payload": 4.0,
            "battery_capacity": 18.0e6,
            "min_airspeed": 0.0,
            "max_speed_factor": 1.8,
            "max_accel": 10.0,
            "max_decel": 10.0,
            "max_climb_rate": 3.5,
            "max_descent_rate": 3.0,
            "max_vertical_accel": 10.0,
            "max_turn_rate": 14.0,
            "speed_response_time_constant": 2.5,
            "vertical_speed_response_time_constant": 2.5,
            "hover_power": 2600.0,
            "quadratic_speed_power_coeff": 5.5,
            "cubic_speed_power_coeff": 0.6,
            "climb_power_coeff": 380.0,
            "turn_power_coeff": 50.0,
        },
        "dynamics": {
            "inertia_xx": 1.2,
            "inertia_yy": 1.6,
            "inertia_zz": 2.4,
            "reference_area": 0.65,
            "drag_coefficient_x": 0.35,
            "drag_coefficient_y": 0.75,
            "drag_coefficient_z": 0.9,
            "max_control_accel": 10.0,
            "attitude_time_constant": 0.65,
            "attitude_damping_ratio": 0.85,
            "max_roll": 30.0,
            "max_pitch": 20.0,
            "max_body_rate": 90.0,
        },
    },
}


#: The BUILT-IN profiles, frozen at import.
#:
#: ``VEHICLE_PROFILES`` is a mutable process-global registry: loading a scenario
#: whose demand configuration carries a ``<vType>`` row REWRITES the entry it
#: names, in place, until the next scenario is loaded (which starts again from
#: these built-ins; see reset_vehicle_profiles). So "what is registered right
#: now" and "what does the built-in `hybrid` weigh" are two different
#: questions, and code that means the second one must not ask the first.
#:
#: The documentation table of built-in defaults is generated from THIS, so the
#: table describes the simulator rather than whichever scenario happened to be
#: loaded last.
BUILTIN_VEHICLE_PROFILES = deepcopy(VEHICLE_PROFILES)


#: The braking limit the tactic layer uses where a vehicle object carries no
#: performance model (a test stub) or, at the intersection stop line, where its
#: profile states ``max_decel`` 0. It is the value of the retired
#: ``simulation_config`` ``performance.max_decel`` default those reads used to
#: name, so they behave exactly as before; it is not a vehicle parameter.
FALLBACK_MAX_DECEL = 10.0


def restore_vehicle_profiles(profiles: dict) -> None:
    """Replace the registry's contents with *profiles*, in place.

    In place because ``VEHICLE_PROFILES`` is imported by name elsewhere
    (``loft.models`` re-exports it); rebinding the module attribute would leave
    those aliases on the old dict. The profiles are copied, so the caller's
    mapping (``BUILTIN_VEHICLE_PROFILES`` in particular) is never aliased into
    the mutable registry.
    """
    replacement = deepcopy(profiles)
    VEHICLE_PROFILES.clear()
    VEHICLE_PROFILES.update(replacement)


def reset_vehicle_profiles() -> None:
    """Return the registry to the built-in profiles, in place.

    Loading a scenario applies its <vType> rows onto the built-ins, never onto
    what the previous scenario in the same process left behind. Without this,
    a scenario that overrides ``hybrid`` changed ``hybrid`` for every scenario
    loaded after it in that interpreter (an ACI session or a notebook that runs
    several scenarios).
    """
    restore_vehicle_profiles(BUILTIN_VEHICLE_PROFILES)


#: Other spellings a flow may use for a built-in type. They are names of the
#: built-in, not types of their own, so a ``<vType>`` row may not take one (see
#: :func:`register_vehicle_types`).
VEHICLE_TYPE_ALIASES = {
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


def _spelled_vehicle_type(vehicle_type: str | None) -> str:
    """A type name with case and the dash/underscore spelling normalized."""
    return str(vehicle_type or DEFAULT_VEHICLE_TYPE).strip().lower().replace("-", "_")


def canonicalize_vehicle_type(vehicle_type: str | None) -> str:
    normalized = _spelled_vehicle_type(vehicle_type)
    return VEHICLE_TYPE_ALIASES.get(normalized, normalized)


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

    Two cases, and which fields are REQUIRED differs between them:

    * **Overriding a type that already exists** (a built-in, or one an earlier
      row registered): the profile carries only the fields that CHANGE, and every
      parameter it does not name is INHERITED from the existing profile. This is
      the same relationship SUMO's ``vType`` has with the ``vType`` it inherits
      from -- state the difference, not the whole type. Nothing beyond the name is
      required.
    * **Defining a NEW type**: there is nothing to inherit from, so the complete
      ``PERFORMANCE_PROFILE_KEYS`` and ``DYNAMICS_PROFILE_KEYS`` sets must be
      present (``OPTIONAL_PERFORMANCE_PROFILE_KEYS`` stay optional). A missing
      field is an error naming every field that is missing, because the
      simulation builds three models out of the set: the performance envelope,
      the energy model, and the 6-DOF true state.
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


# One user-defined vehicle type is ONE attribute-style record. Performance
# and dynamics fields share a single flat row because the two key sets are
# disjoint; the loader splits them back apart on registration.
#
# The element is SUMO's ``<vType>``; the identity attribute is NOT SUMO's bare
# ``id``. This project spells identities after the thing they identify
# (node_id, corridor_id, route_id, flow_id), a decision RULE-5 of
# tools/check_conventions.py enforces, and it already diverges from SUMO the
# same way for routes: ``<route route_id="r0"/>`` where SUMO writes
# ``<route id="r0"/>``. A definition and its reference therefore share one
# spelling here -- ``<vType vehicle_type="hybrid">`` defines,
# ``<flow vehicle_type="hybrid">`` references -- rather than SUMO's id/type
# split.
VEHICLE_TYPE_IDENTITY_KEY = "vehicle_type"
VEHICLE_TYPE_RECORD_KEYS = (
    frozenset({VEHICLE_TYPE_IDENTITY_KEY, "label"})
    | PERFORMANCE_PROFILE_KEYS
    | OPTIONAL_PERFORMANCE_PROFILE_KEYS
    | DYNAMICS_PROFILE_KEYS
)


def _vehicle_type_record_blocks(record: dict, *, label: str) -> tuple[dict, dict, str]:
    """Split one flat ``<vehicle .../>`` row into performance/dynamics blocks.

    A malformed numeric value produces one warning and is dropped (so an
    override keeps the value it inherited and a brand-new type reports the field
    as missing).

    An attribute that is not a profile field is an ERROR naming the attribute.
    It used to be ignored in silence, which is the worst available answer: a
    typo in a parameter name produced a type that looked configured, inherited
    the built-in value for the field the author meant to change, and ran without
    a word.
    """
    performance: dict[str, float] = {}
    dynamics: dict[str, float] = {}
    display_label = str(record.get("label", "") or "")
    malformed: list[str] = []
    unknown: list[str] = []
    for key, value in record.items():
        key = str(key)
        if key in {VEHICLE_TYPE_IDENTITY_KEY, "label"}:
            continue
        if key in PERFORMANCE_PROFILE_KEYS or key in OPTIONAL_PERFORMANCE_PROFILE_KEYS:
            target = performance
        elif key in DYNAMICS_PROFILE_KEYS:
            target = dynamics
        else:
            unknown.append(key)
            continue
        if value in {None, ""}:
            continue
        try:
            target[key] = float(value)
        except (TypeError, ValueError):
            malformed.append(key)
    if unknown:
        raise ValueError(
            f"Vehicle type {label} carries the unrecognised attribute(s) "
            + ", ".join(sorted(unknown))
            + ". A <vType> row carries vehicle_type, an optional label, and "
            "performance/dynamics profile fields only; see "
            "doc/configuration/demand-config.md, 'Vehicle types', for the complete set."
        )
    if malformed:
        print(
            f"Warning: vehicle type {label} has non-numeric value(s) for "
            f"{', '.join(sorted(malformed))}; the field(s) were ignored."
        )
    return performance, dynamics, display_label


def register_vehicle_types(records, source: str = "") -> list[str]:
    """Register the ``<vTypes>`` records of a demand configuration.

    ``records`` is the list of attribute-style rows::

        <vTypes>
          <vType vehicle_type="heavy_cargo" mass="45" .../>
        </vTypes>

    A row naming a built-in type (``quadrotor`` / ``fixed_wing`` / ``hybrid``)
    overrides only the fields it lists; a row naming a new type must carry the
    complete performance and dynamics field set. A row may not take one of the
    :data:`VEHICLE_TYPE_ALIASES` names: an alias is another spelling of a
    built-in, so such a row used to change that built-in for every flow instead
    of defining the type its name suggests.
    """
    registered: list[str] = []
    for index, record in enumerate(records or []):
        if not isinstance(record, dict):
            raise ValueError(
                f"vehicle type record #{index + 1} is not an attribute-style row: "
                '<vType vehicle_type="..." mass="..." .../>.'
            )
        vehicle_type = str(record.get(VEHICLE_TYPE_IDENTITY_KEY, "") or "").strip()
        if not vehicle_type:
            raise ValueError(
                f"vehicle type record #{index + 1} requires a vehicle_type attribute "
                "naming the type a flow can reference."
            )
        canonical = canonicalize_vehicle_type(vehicle_type)
        if canonical != _spelled_vehicle_type(vehicle_type):
            reserved = sorted(
                {
                    _spelled_vehicle_type(alias)
                    for alias, builtin in VEHICLE_TYPE_ALIASES.items()
                    if _spelled_vehicle_type(alias) != builtin
                }
            )
            raise ValueError(
                f"<vType vehicle_type={vehicle_type!r}> is an alias of the built-in "
                f"type {canonical!r}, so the row would change {canonical!r} for every "
                f"flow instead of defining a new type. Name the row {canonical!r} to "
                "override the built-in, or choose a name that is not an alias "
                f"({', '.join(reserved)}) for a new type."
            )
        label = repr(vehicle_type)
        performance, dynamics, display_label = _vehicle_type_record_blocks(
            record, label=label
        )
        profile: dict = {"performance": performance, "dynamics": dynamics}
        if display_label:
            profile["label"] = display_label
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
