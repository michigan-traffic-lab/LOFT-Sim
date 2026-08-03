"""User-defined vehicle types live in the additional configuration.

``additional.xml`` is the ONE canonical place for scenario-level additions, so
new vehicle types are attribute-style ``<vehicle vehicle_type="..." .../>`` rows
in a ``<vehicle_types>`` container. There is no separate profile file and no
nested profile XML format.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from loft.config.loader import load_additional_config
from loft.models import VEHICLE_PROFILES, get_vehicle_profile, register_vehicle_types
from loft.models.vehicle import DYNAMICS_PROFILE_KEYS, PERFORMANCE_PROFILE_KEYS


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


def _additional(tmp_path, body, name="additional.xml"):
    path = tmp_path / name
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        f"<additional_config>{body}</additional_config>",
        encoding="utf-8",
    )
    return str(path)


def _row_markup(row):
    attributes = " ".join(f'{key}="{value}"' for key, value in row.items())
    return f"<vehicle {attributes}/>"


def test_one_flat_row_defines_a_complete_new_vehicle_type(tmp_path):
    path = _additional(tmp_path, f"<vehicle_types>{_row_markup(COMPLETE_ROW)}</vehicle_types>")

    cfg = load_additional_config(path)
    assert register_vehicle_types(cfg["vehicle_types"], source=path) == ["heavy_cargo"]

    profile = get_vehicle_profile("heavy_cargo")
    assert profile["label"] == "Heavy Cargo VTOL"
    # The flat row is split back into the two profile blocks.
    assert set(profile["performance"]) == PERFORMANCE_PROFILE_KEYS
    assert set(profile["dynamics"]) == DYNAMICS_PROFILE_KEYS
    assert profile["performance"]["mass"] == pytest.approx(45.0)
    assert profile["dynamics"]["max_roll"] == pytest.approx(25.0)


def test_a_row_naming_a_builtin_overrides_only_the_listed_fields(tmp_path):
    path = _additional(
        tmp_path,
        '<vehicle_types><vehicle vehicle_type="quadrotor" mass="12"/></vehicle_types>',
    )
    register_vehicle_types(load_additional_config(path)["vehicle_types"], source=path)

    profile = get_vehicle_profile("quadrotor")
    assert profile["performance"]["mass"] == pytest.approx(12.0)
    # Everything the row did not list keeps the built-in value.
    assert profile["performance"]["hover_power"] == pytest.approx(1800.0)


def test_an_incomplete_new_type_is_rejected(tmp_path):
    path = _additional(
        tmp_path,
        '<vehicle_types><vehicle vehicle_type="half_built" mass="20"/></vehicle_types>',
    )
    with pytest.raises(ValueError, match="missing required keys"):
        register_vehicle_types(load_additional_config(path)["vehicle_types"], source=path)


def test_a_row_without_a_vehicle_type_is_rejected(tmp_path):
    path = _additional(tmp_path, '<vehicle_types><vehicle mass="20"/></vehicle_types>')
    with pytest.raises(ValueError, match="requires a vehicle_type attribute"):
        register_vehicle_types(load_additional_config(path)["vehicle_types"], source=path)


def test_a_malformed_value_warns_once_and_keeps_the_builtin(tmp_path, capsys):
    path = _additional(
        tmp_path,
        '<vehicle_types><vehicle vehicle_type="quadrotor" mass="heavy"/></vehicle_types>',
    )
    register_vehicle_types(load_additional_config(path)["vehicle_types"], source=path)

    assert "non-numeric value(s) for mass" in capsys.readouterr().out
    assert get_vehicle_profile("quadrotor")["performance"]["mass"] == pytest.approx(10.0)


def test_an_unknown_attribute_is_silently_ignored(tmp_path):
    row = dict(COMPLETE_ROW, wingspan="4.2")
    path = _additional(tmp_path, f"<vehicle_types>{_row_markup(row)}</vehicle_types>")
    register_vehicle_types(load_additional_config(path)["vehicle_types"], source=path)

    profile = get_vehicle_profile("heavy_cargo")
    assert "wingspan" not in profile["performance"]
    assert "wingspan" not in profile["dynamics"]


def test_an_additional_config_without_vehicle_types_registers_nothing(tmp_path):
    path = _additional(tmp_path, '<network_smoothing enabled="false"/>')
    cfg = load_additional_config(path)
    assert cfg.get("vehicle_types", []) == []
    assert register_vehicle_types(cfg.get("vehicle_types", []), source=path) == []


def test_the_retired_vehicle_profile_file_input_is_gone():
    from loft.config.loader import DEFAULT_SIMULATION_CONFIG

    assert "profile_file" not in DEFAULT_SIMULATION_CONFIG["vehicle"]
    import loft.models as models

    assert not hasattr(models, "register_vehicle_profiles")


def test_a_flow_may_reference_a_registered_vehicle_type(tmp_path):
    from loft.models import normalize_vehicle_type

    path = _additional(tmp_path, f"<vehicle_types>{_row_markup(COMPLETE_ROW)}</vehicle_types>")
    register_vehicle_types(load_additional_config(path)["vehicle_types"], source=path)

    assert normalize_vehicle_type("heavy_cargo") == "heavy_cargo"
