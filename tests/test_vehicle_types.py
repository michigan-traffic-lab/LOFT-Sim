"""User-defined vehicle types live in the demand configuration.

A type is defined beside the flows that reference it: attribute-style
``<vType vehicle_type="..." .../>`` rows in a ``<vTypes>`` container of
``demand_config.xml``. There is no separate profile file and no nested profile
XML format. The element is SUMO's ``<vType>``; the identity attribute is this
project's spelling, the same divergence ``<route route_id="r0"/>`` already
makes from SUMO's bare ``id``.
"""

from __future__ import annotations

import os
from copy import deepcopy

import pytest

from loft.config.loader import get_vehicle_types
from loft.models import VEHICLE_PROFILES, get_vehicle_profile, register_vehicle_types
from loft.models.vehicle import DYNAMICS_PROFILE_KEYS, PERFORMANCE_PROFILE_KEYS

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


COMPLETE_ROW = {
    "vehicle_type": "heavy_cargo",
    "label": "Heavy Cargo VTOL",
    "mass": "45",
    "payload": "12",
    "battery_capacity": "30000000",
    "min_airspeed": "0",
    "max_speed_factor": "1.6",
    "max_accel": "8",
    "max_decel": "8",
    "max_climb_rate": "3",
    "max_descent_rate": "2.5",
    "max_vertical_accel": "8",
    "max_turn_rate": "10",
    "speed_response_time_constant": "3",
    "vertical_speed_response_time_constant": "3",
    "hover_power": "4200",
    "quadratic_speed_power_coeff": "7",
    "cubic_speed_power_coeff": "0.8",
    "climb_power_coeff": "450",
    "turn_power_coeff": "60",
    "inertia_xx": "2.0",
    "inertia_yy": "2.6",
    "inertia_zz": "3.8",
    "reference_area": "1.1",
    "drag_coefficient_x": "0.4",
    "drag_coefficient_y": "0.8",
    "drag_coefficient_z": "0.95",
    "max_control_accel": "8",
    "attitude_time_constant": "0.8",
    "attitude_damping_ratio": "0.85",
    "max_roll": "25",
    "max_pitch": "18",
    "max_body_rate": "70",
}


@pytest.fixture(autouse=True)
def restore_profiles():
    snapshot = deepcopy(VEHICLE_PROFILES)
    yield
    VEHICLE_PROFILES.clear()
    VEHICLE_PROFILES.update(snapshot)


def _demand(tmp_path, body, name="demand_config.xml"):
    path = tmp_path / name
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        f"<demand_config>{body}</demand_config>",
        encoding="utf-8",
    )
    return str(path)


def _row_markup(row):
    attributes = " ".join(f'{key}="{value}"' for key, value in row.items())
    return f"<vType {attributes}/>"


def test_one_flat_row_defines_a_complete_new_vehicle_type(tmp_path):
    path = _demand(tmp_path, f"<vTypes>{_row_markup(COMPLETE_ROW)}</vTypes>")

    assert register_vehicle_types(get_vehicle_types(path), source=path) == ["heavy_cargo"]

    profile = get_vehicle_profile("heavy_cargo")
    assert profile["label"] == "Heavy Cargo VTOL"
    # The flat row is split back into the two profile blocks.
    assert set(profile["performance"]) == PERFORMANCE_PROFILE_KEYS
    assert set(profile["dynamics"]) == DYNAMICS_PROFILE_KEYS
    assert profile["performance"]["mass"] == pytest.approx(45.0)
    assert profile["dynamics"]["max_roll"] == pytest.approx(25.0)


def test_a_row_naming_a_builtin_overrides_only_the_listed_fields(tmp_path):
    path = _demand(
        tmp_path,
        '<vTypes><vType vehicle_type="quadrotor" mass="12"/></vTypes>',
    )
    register_vehicle_types(get_vehicle_types(path), source=path)

    profile = get_vehicle_profile("quadrotor")
    assert profile["performance"]["mass"] == pytest.approx(12.0)
    # Everything the row did not list keeps the built-in value.
    assert profile["performance"]["hover_power"] == pytest.approx(1800.0)


def test_an_incomplete_new_type_is_rejected(tmp_path):
    path = _demand(
        tmp_path,
        '<vTypes><vType vehicle_type="half_built" mass="20"/></vTypes>',
    )
    with pytest.raises(ValueError, match="missing required keys"):
        register_vehicle_types(get_vehicle_types(path), source=path)


def test_a_row_without_a_vehicle_type_is_rejected(tmp_path):
    path = _demand(tmp_path, '<vTypes><vType mass="20"/></vTypes>')
    with pytest.raises(ValueError, match="requires a vehicle_type attribute"):
        register_vehicle_types(get_vehicle_types(path), source=path)


def test_a_malformed_value_warns_once_and_keeps_the_builtin(tmp_path, capsys):
    path = _demand(
        tmp_path,
        '<vTypes><vType vehicle_type="quadrotor" mass="heavy"/></vTypes>',
    )
    register_vehicle_types(get_vehicle_types(path), source=path)

    assert "non-numeric value(s) for mass" in capsys.readouterr().out
    assert get_vehicle_profile("quadrotor")["performance"]["mass"] == pytest.approx(10.0)


def test_an_unknown_attribute_is_rejected_by_name(tmp_path):
    """A typo in a parameter name must not produce a type that looks configured."""
    row = dict(COMPLETE_ROW, wingspan="4.2")
    path = _demand(tmp_path, f"<vTypes>{_row_markup(row)}</vTypes>")
    with pytest.raises(ValueError, match="unrecognised attribute"):
        register_vehicle_types(get_vehicle_types(path), source=path)


@pytest.mark.parametrize(
    ("name", "builtin"),
    [
        ("emergency", "hybrid"),
        ("VTOL", "hybrid"),
        ("passenger_evtol", "hybrid"),
        ("quad", "quadrotor"),
        ("multi-rotor", "quadrotor"),
        ("fixedwing", "fixed_wing"),
    ],
)
def test_a_row_named_after_a_builtin_alias_is_rejected(tmp_path, name, builtin):
    """An alias name must not silently rewrite the built-in it stands for.

    ``emergency`` (like ``vtol`` or ``quad``) is accepted on a FLOW as another
    spelling of a built-in. As a ``<vType>`` name it used to register onto that
    built-in, so a row meant to define an "emergency" type changed ``hybrid``
    for every flow and defined nothing.
    """
    before = deepcopy(VEHICLE_PROFILES)
    row = dict(COMPLETE_ROW, vehicle_type=name, hover_power="9999")
    path = _demand(tmp_path, f"<vTypes>{_row_markup(row)}</vTypes>")
    with pytest.raises(ValueError, match=rf"alias of the built-in type '{builtin}'"):
        register_vehicle_types(get_vehicle_types(path), source=path)
    assert VEHICLE_PROFILES == before


@pytest.mark.parametrize("name", ["hybrid", "Hybrid", "fixed-wing", "FIXED_WING"])
def test_a_builtin_name_in_another_case_or_dash_spelling_still_overrides(tmp_path, name):
    """Case and the dash/underscore spelling are not aliases: the row overrides."""
    path = _demand(tmp_path, f'<vTypes><vType vehicle_type="{name}" hover_power="3100"/></vTypes>')
    registered = register_vehicle_types(get_vehicle_types(path), source=path)
    assert registered[0] in {"hybrid", "fixed_wing"}
    assert get_vehicle_profile(registered[0])["performance"]["hover_power"] == pytest.approx(3100.0)


# ---------------------------------------------------------------------------
# Partial override with inheritance: the common case, and what is required
# ---------------------------------------------------------------------------

def test_a_partial_override_inherits_every_unset_parameter(tmp_path):
    """Overriding one field leaves the whole rest of the profile intact.

    This is the semantics the shipped example demonstrates: to change a built-in
    type's mass you write only mass, and the other 30 parameters are inherited.
    """
    path = _demand(
        tmp_path,
        '<vTypes><vType vehicle_type="hybrid" mass="32.0" '
        'hover_power="3100.0"/></vTypes>',
    )
    builtin = deepcopy(get_vehicle_profile("hybrid"))
    register_vehicle_types(get_vehicle_types(path), source=path)

    profile = get_vehicle_profile("hybrid")
    assert profile["performance"]["mass"] == pytest.approx(32.0)
    assert profile["performance"]["hover_power"] == pytest.approx(3100.0)
    # The field SET is unchanged -- nothing was dropped and nothing was zeroed.
    assert set(profile["performance"]) == set(builtin["performance"])
    assert set(profile["dynamics"]) == set(builtin["dynamics"])
    for field, value in builtin["performance"].items():
        if field in {"mass", "hover_power"}:
            continue
        assert profile["performance"][field] == pytest.approx(value), field
    assert profile["dynamics"] == builtin["dynamics"]
    assert profile["label"] == builtin["label"]


def test_the_shipped_override_example_is_a_partial_override_that_takes_effect():
    """The shipped example must stay minimal AND stay live.

    ``example/tutorials/cases/demand_vehicle_type_override.xml`` is the worked example the
    documentation points at. It is checked here rather than only described,
    because the failure mode this project keeps hitting is a value that is parsed
    and then ignored.
    """
    import os

    from loft.config import settings

    path = os.path.join(
        REPO_ROOT, "example", "tutorials", "cases", "demand_vehicle_type_override.xml"
    )
    rows = get_vehicle_types(path)
    assert len(rows) == 1, "the example is deliberately ONE row"
    row = rows[0]
    # A partial override of a BUILT-IN, not an invented type: that is the point.
    assert row["vehicle_type"] in VEHICLE_PROFILES
    overridden = set(row) - {"vehicle_type", "label"}
    assert overridden, "an example that overrides nothing demonstrates nothing"
    assert len(overridden) <= 2, "short is the point; the full set lives in the docs"

    builtin = deepcopy(get_vehicle_profile(row["vehicle_type"]))
    for field in overridden:
        assert float(row[field]) != pytest.approx(
            builtin["performance"].get(field, builtin["dynamics"].get(field))
        ), f"{field} equals the built-in default, so the example proves nothing"

    # Loading the scenario that references it applies the override for real.
    config = os.path.join(
        REPO_ROOT, "example", "tutorials", "cases", "config_vehicle_type_override.xml"
    )
    settings.activate_simulation_config(config)
    active = get_vehicle_profile(row["vehicle_type"])
    for field in overridden:
        assert active["performance"][field] == pytest.approx(float(row[field]))
    # ... and inherits the rest.
    assert set(active["dynamics"]) == set(builtin["dynamics"])
    assert active["dynamics"] == builtin["dynamics"]


def test_the_generated_builtin_profile_table_is_current():
    """The complete parameter list lives in the docs and is generated.

    It is generated from ``BUILTIN_VEHICLE_PROFILES``, not from the live
    ``VEHICLE_PROFILES`` registry, so a scenario loaded earlier in the process
    cannot rewrite the table that describes the simulator's own defaults. This
    test asserts exactly that: it registers an override FIRST and the table must
    still be current.
    """
    from loft.models.vehicle import BUILTIN_VEHICLE_PROFILES
    from tools import generate_doc_tables

    register_vehicle_types([{"vehicle_type": "hybrid", "mass": "999"}], source="test")
    assert get_vehicle_profile("hybrid")["performance"]["mass"] == pytest.approx(999.0)
    assert BUILTIN_VEHICLE_PROFILES["hybrid"]["performance"]["mass"] == pytest.approx(25.0)

    assert generate_doc_tables.main(["--check"]) == 0


def test_a_demand_config_without_vtypes_registers_nothing(tmp_path):
    path = _demand(tmp_path, "<flows />")
    assert get_vehicle_types(path) == []
    assert register_vehicle_types(get_vehicle_types(path), source=path) == []


def test_the_retired_vehicle_profile_file_input_is_gone():
    from loft.config.loader import DEFAULT_SIMULATION_CONFIG

    assert "profile_file" not in DEFAULT_SIMULATION_CONFIG["vehicle"]
    import loft.models as models

    assert not hasattr(models, "register_vehicle_profiles")


def test_a_flow_may_reference_a_registered_vehicle_type(tmp_path):
    from loft.models import normalize_vehicle_type

    path = _demand(tmp_path, f"<vTypes>{_row_markup(COMPLETE_ROW)}</vTypes>")
    register_vehicle_types(get_vehicle_types(path), source=path)

    assert normalize_vehicle_type("heavy_cargo") == "heavy_cargo"
