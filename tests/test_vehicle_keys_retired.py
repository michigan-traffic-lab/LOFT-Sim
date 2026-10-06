"""Vehicle parameters have one home: the vehicle type's profile.

``simulation_config.xml`` used to accept 28 per-vehicle ``performance.*`` and
``dynamics.*`` keys that never took effect. The models read
``profile.get(key, settings...)`` and every registered profile is complete, so
the settings fallback could not be reached for any vehicle type: a value set
there loaded, validated and was ignored. Those keys are retired and rejected
with the ``<vType>`` row that replaces them, and the models read the profile
directly. These tests pin:

* (a) each retired key is rejected by name, pointing at ``<vType``;
* (b) a ``<vType>`` override reaches both vehicle models, for that type only;
* (c) the scenario-global keys that remain still act;
* (d) a scenario's overrides do not leak into the next scenario loaded in the
  same process.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from loft.config import settings
from loft.config import loader
from loft.config.loader import (
    DEFAULT_SIMULATION_CONFIG,
    load_simulation_config,
    validate_simulation_config,
)
from loft.dynamics.corridor_six_dof import CorridorSixDofDynamics
from loft.models import get_vehicle_profile, normalize_vehicle_type
from loft.models.vehicle import (
    BUILTIN_VEHICLE_PROFILES,
    DYNAMICS_PROFILE_KEYS,
    OPTIONAL_PERFORMANCE_PROFILE_KEYS,
    PERFORMANCE_PROFILE_KEYS,
)
from loft.performance.model import VehiclePerformanceModel

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_NETWORK = (
    REPO_ROOT / "example" / "scenarios" / "default" / "network"
    / "airspace_network_enriched.osm"
)

#: The 28 retired keys and the <vType> attribute each one became. Written out
#: rather than read from the loader so that a key quietly dropped from (or
#: added to) the retirement fails here.
RETIRED = {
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

#: The scenario-global keys these two sections keep, with their defaults.
#: max_climb_rate / max_descent_rate feed the strategic vertiport pad hold and
#: are in the paper's numbers at these values.
KEPT = {
    ("performance", "max_climb_rate"): 4.0,
    ("performance", "max_descent_rate"): 3.0,
    ("performance", "max_turn_rate"): 20.0,
    ("dynamics", "update_rate"): 20.0,
    ("dynamics", "gravity"): 9.80665,
}


@pytest.fixture
def restore_active_settings():
    previous = os.environ.get("LOFT_SIM_CONFIG")
    try:
        yield
    finally:
        settings.activate_simulation_config(previous)


def _write_scenario(directory: Path, *, vtypes: str = "", sections: str = "") -> Path:
    """A self-contained scenario: the default network, a demand file holding
    only *vtypes*, no optional inputs, and *sections* in the simulation config."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "demand_config.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f"<demand_config>{vtypes}<flows/></demand_config>\n",
        encoding="utf-8",
    )
    path = directory / "simulation_config.xml"
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<simulation_config>"
        "<input>"
        f'<network_file value="{DEFAULT_NETWORK.as_posix()}"/>'
        '<demand_file value="demand_config.xml"/>'
        '<additional_file value=""/>'
        '<infrastructure_file value=""/>'
        '<operation_strategy_file value=""/>'
        "</input>"
        f"{sections}"
        "</simulation_config>\n",
        encoding="utf-8",
    )
    return path


def _builtin(vehicle_type: str, block: str, field: str) -> float:
    return float(BUILTIN_VEHICLE_PROFILES[vehicle_type][block][field])


# ---------------------------------------------------------------------------
# (a) every retired key is rejected by name, with its <vType> replacement
# ---------------------------------------------------------------------------


def test_the_retired_set_is_exactly_the_loaders():
    assert loader._RETIRED_VEHICLE_PROFILE_KEYS == RETIRED
    assert set(RETIRED) <= loader._RETIRED_SIMULATION_NESTED_KEYS
    for section, key in RETIRED:
        assert key not in DEFAULT_SIMULATION_CONFIG[section], f"{section}.{key}"
    # Each replacement is a real <vType> attribute.
    assert set(RETIRED.values()) <= PERFORMANCE_PROFILE_KEYS | DYNAMICS_PROFILE_KEYS


@pytest.mark.parametrize(
    "section,key", sorted(RETIRED), ids=[f"{s}.{k}" for s, k in sorted(RETIRED)]
)
def test_a_retired_vehicle_key_fails_loading_and_names_its_vtype(
    tmp_path, section, key
):
    path = _write_scenario(
        tmp_path, sections=f'<{section}><{key} value="1.5"/></{section}>'
    )

    with pytest.raises(ValueError) as excinfo:
        load_simulation_config(str(path))
    message = str(excinfo.value)
    assert f"{section}.{key}" in message
    assert "<vType" in message
    assert "demand_config.xml" in message
    # The replacement row carries the value the file set, under the attribute
    # name the profile uses (min_ground_speed -> min_airspeed).
    assert f'{RETIRED[(section, key)]}="1.5"' in message

    # ``loft-sim validate`` reports the same message instead of passing.
    result = validate_simulation_config(str(path))
    assert not result["ok"]
    assert any(
        f"{section}.{key}" in error and "<vType" in error
        for error in result["errors"]
    ), result["errors"]


def test_several_retired_keys_are_named_together_in_one_row(tmp_path):
    path = _write_scenario(
        tmp_path,
        sections=(
            '<performance><max_accel value="3"/><max_climb_rate value="4.0"/>'
            "</performance>"
            '<dynamics><max_roll value="12"/></dynamics>'
        ),
    )
    with pytest.raises(ValueError) as excinfo:
        load_simulation_config(str(path))
    message = str(excinfo.value)
    assert "dynamics.max_roll" in message and "performance.max_accel" in message
    # A kept key in the same section is not reported.
    assert "max_climb_rate" not in message
    assert 'max_roll="12"' in message and 'max_accel="3"' in message
    # Every retired key here moved to another file, so the generic "renamed
    # key" lead would only mislead.
    assert "canonical nested configuration schema" not in message


def test_the_schema_rejects_a_retired_key_and_accepts_a_kept_one():
    xmlschema = pytest.importorskip("xmlschema")
    schema = xmlschema.XMLSchema(str(REPO_ROOT / "schema" / "simulation_config.xsd"))
    for section, key in RETIRED:
        with pytest.raises(Exception):
            schema.validate(
                f'<simulation_config><{section}><{key} value="1"/></{section}>'
                "</simulation_config>"
            )
    for (section, key), value in KEPT.items():
        schema.validate(
            f'<simulation_config><{section}><{key} value="{value}"/></{section}>'
            "</simulation_config>"
        )


def test_no_simulation_config_key_shadows_a_vehicle_profile_field():
    """Guard against growing a new unreachable fallback.

    A simulation_config key spelled like a profile field reads as a vehicle
    parameter, and that is exactly how the 28 retired keys misled. The three
    that remain share a field's name but are scenario-global quantities with
    their own consumers (the pad-hold estimate, the curvature warning); a
    vehicle's own envelope is its profile's field of the same name.
    """
    assert set(KEPT) == {
        (section, key)
        for section in ("performance", "dynamics")
        for key in DEFAULT_SIMULATION_CONFIG[section]
    }
    for (section, key), value in KEPT.items():
        assert DEFAULT_SIMULATION_CONFIG[section][key] == value
    profile_fields = (
        PERFORMANCE_PROFILE_KEYS
        | OPTIONAL_PERFORMANCE_PROFILE_KEYS
        | DYNAMICS_PROFILE_KEYS
    )
    shadowing = {
        f"{section}.{key}"
        for section in ("performance", "dynamics")
        for key in DEFAULT_SIMULATION_CONFIG[section]
        if key in profile_fields
    }
    assert shadowing == {
        "performance.max_climb_rate",
        "performance.max_descent_rate",
        "performance.max_turn_rate",
    }


# ---------------------------------------------------------------------------
# (b) a <vType> override reaches both models, for that type only
# ---------------------------------------------------------------------------


_HYBRID_OVERRIDE = (
    "<vTypes>"
    '<vType vehicle_type="hybrid" max_accel="3" hover_power="3100" max_roll="12"/>'
    "</vTypes>"
)


def _tiny_route_drone(vehicle_type: str):
    """A standalone vehicle on a one-corridor route, for model wiring checks."""
    from loft.core.agent import Drone
    from loft.core.infrastructure import Corridor, Node, NodeType
    from loft.core.network import AirspaceNetwork
    from loft.netops.element_manager import ElementOperationsManager
    from loft.netops.ops_interface import OperationToExecutionInterface

    network = AirspaceNetwork()
    origin = Node("A", 0.0, 0.0, NodeType.VERTIPORT, z=0.0)
    destination = Node("B", 40.0, 0.0, NodeType.VERTIPORT, z=0.0)
    for node in (origin, destination):
        network._register_node(node)
    corridor = Corridor(
        "C1",
        origin,
        destination,
        waypoints=[(0.0, 0.0, 0.0), (40.0, 0.0, 0.0)],
        speed_mps=10.0,
        control_rule="constant_speed",
    )
    network._register_corridor(corridor)
    ops = OperationToExecutionInterface(ElementOperationsManager(network))
    return Drone(
        "V1",
        origin,
        destination,
        [corridor],
        vehicle_type=vehicle_type,
        ops=ops,
        tactical_cfg={"corridor_model": "constant_speed"},
    )


def test_a_vtype_override_reaches_both_vehicle_models(
    tmp_path, restore_active_settings
):
    settings.activate_simulation_config(
        str(_write_scenario(tmp_path, vtypes=_HYBRID_OVERRIDE))
    )

    performance = VehiclePerformanceModel(vehicle_type="hybrid")
    dynamics = CorridorSixDofDynamics(vehicle_type="hybrid")
    assert performance.max_accel == 3.0
    assert performance.hover_power == 3100.0
    assert dynamics.max_roll == pytest.approx(math.radians(12.0))
    # Fields the row does not name keep the built-in hybrid value.
    assert performance.max_decel == _builtin("hybrid", "performance", "max_decel")
    assert performance.max_climb_rate == _builtin(
        "hybrid", "performance", "max_climb_rate"
    )
    assert dynamics.max_pitch == pytest.approx(
        math.radians(_builtin("hybrid", "dynamics", "max_pitch"))
    )

    # A vehicle the simulation builds flies those models.
    drone = _tiny_route_drone("hybrid")
    assert drone.performance.max_accel == 3.0
    assert drone.performance.hover_power == 3100.0
    assert drone.dynamics.max_roll == pytest.approx(math.radians(12.0))

    # The other types are untouched.
    for vehicle_type in ("quadrotor", "fixed_wing"):
        other_performance = VehiclePerformanceModel(vehicle_type=vehicle_type)
        other_dynamics = CorridorSixDofDynamics(vehicle_type=vehicle_type)
        assert other_performance.max_accel == _builtin(
            vehicle_type, "performance", "max_accel"
        )
        assert other_performance.hover_power == _builtin(
            vehicle_type, "performance", "hover_power"
        )
        assert other_dynamics.max_roll == pytest.approx(
            math.radians(_builtin(vehicle_type, "dynamics", "max_roll"))
        )
        assert get_vehicle_profile(vehicle_type) == BUILTIN_VEHICLE_PROFILES[vehicle_type]


def test_the_models_read_every_value_from_the_profile(restore_active_settings):
    """The built-in models carry their profiles' values, field for field."""
    settings.activate_simulation_config(None)
    for vehicle_type, profile in BUILTIN_VEHICLE_PROFILES.items():
        perf = profile["performance"]
        dyn = profile["dynamics"]
        performance = VehiclePerformanceModel(vehicle_type=vehicle_type)
        dynamics = CorridorSixDofDynamics(vehicle_type=vehicle_type)
        assert performance.state.mass == perf["mass"]
        assert performance.state.payload == perf["payload"]
        assert performance.state.battery_capacity == perf["battery_capacity"]
        assert performance.min_airspeed == perf["min_airspeed"]
        assert performance.max_airspeed == (
            perf["max_speed_factor"] * settings.active.vehicle.cruise_speed
        )
        for attribute, field in (
            ("max_accel", "max_accel"),
            ("max_decel", "max_decel"),
            ("max_climb_rate", "max_climb_rate"),
            ("max_descent_rate", "max_descent_rate"),
            ("max_vertical_accel", "max_vertical_accel"),
            ("tau_speed_s", "speed_response_time_constant"),
            ("tau_vertical_s", "vertical_speed_response_time_constant"),
            ("hover_power", "hover_power"),
            ("speed_power_c2", "quadratic_speed_power_coeff"),
            ("speed_power_c3", "cubic_speed_power_coeff"),
            ("climb_power_coeff", "climb_power_coeff"),
            ("turn_power_coeff", "turn_power_coeff"),
        ):
            assert getattr(performance, attribute) == perf[field], (vehicle_type, field)
        assert performance.max_turn_rate == pytest.approx(
            math.radians(perf["max_turn_rate"])
        )
        assert dynamics.mass == perf["mass"]
        assert list(dynamics.inertia) == [
            dyn["inertia_xx"], dyn["inertia_yy"], dyn["inertia_zz"]
        ]
        assert list(dynamics.drag_coeff) == [
            dyn["drag_coefficient_x"], dyn["drag_coefficient_y"], dyn["drag_coefficient_z"]
        ]
        assert dynamics.reference_area == dyn["reference_area"]
        assert dynamics.max_control_accel == dyn["max_control_accel"]
        assert dynamics.attitude_tc == dyn["attitude_time_constant"]
        assert dynamics.attitude_damping == dyn["attitude_damping_ratio"]
        for attribute in ("max_roll", "max_pitch", "max_body_rate"):
            assert getattr(dynamics, attribute) == math.radians(dyn[attribute])


# ---------------------------------------------------------------------------
# (c) the scenario-global keys that remain still act
# ---------------------------------------------------------------------------


def test_dynamics_update_rate_sets_the_vehicle_dynamics_period(
    tmp_path, restore_active_settings
):
    settings.activate_simulation_config(str(_write_scenario(tmp_path / "default")))
    assert _tiny_route_drone("hybrid").dynamics_update_period == pytest.approx(1.0 / 20.0)

    settings.activate_simulation_config(
        str(
            _write_scenario(
                tmp_path / "slow",
                sections='<dynamics><update_rate value="10"/></dynamics>',
            )
        )
    )
    assert _tiny_route_drone("hybrid").dynamics_update_period == pytest.approx(0.1)


def test_dynamics_gravity_reaches_every_vehicle_type(tmp_path, restore_active_settings):
    settings.activate_simulation_config(
        str(
            _write_scenario(
                tmp_path, sections='<dynamics><gravity value="9.0"/></dynamics>'
            )
        )
    )
    for vehicle_type in BUILTIN_VEHICLE_PROFILES:
        assert CorridorSixDofDynamics(vehicle_type=vehicle_type).gravity_z == -9.0


def _pad_hold_s() -> float:
    from loft.netops.travel_time import interface_traversal_hold_s

    # A 30 m climb out of a ground-level pad over a 10 m path at 50 m/s, so
    # the vertical rate, not the path length, sets the hold.
    corridor = SimpleNamespace(
        speed_mps=50.0,
        length=10.0,
        path_points=[(0.0, 0.0, 0.0), (10.0, 0.0, 30.0)],
    )
    return interface_traversal_hold_s(corridor, SimpleNamespace(z=0.0))


@pytest.mark.parametrize(
    "sections,expected_hold_s",
    [
        # Defaults: min(4.0, 3.0) = 3.0 m/s.
        ("", 10.0),
        ('<performance><max_descent_rate value="1.5"/></performance>', 20.0),
        ('<performance><max_climb_rate value="1.0"/></performance>', 30.0),
    ],
    ids=["defaults", "descent", "climb"],
)
def test_global_climb_and_descent_rates_set_the_pad_hold(
    tmp_path, restore_active_settings, sections, expected_hold_s
):
    settings.activate_simulation_config(
        str(_write_scenario(tmp_path, sections=sections))
    )
    assert _pad_hold_s() == pytest.approx(expected_hold_s)
    # They are not the vehicle's climb envelope, which stays the profile's.
    performance = VehiclePerformanceModel(vehicle_type="hybrid")
    assert performance.max_climb_rate == _builtin(
        "hybrid", "performance", "max_climb_rate"
    )
    assert performance.max_descent_rate == _builtin(
        "hybrid", "performance", "max_descent_rate"
    )


def test_the_case_study_pad_holds_keep_their_paper_values(restore_active_settings):
    """The 4D scheduler and DCB consume these holds; they are in the paper."""
    from loft.core.network import AirspaceNetwork
    from loft.netops.dcb import vertiport_movement_hold_s

    scenario = REPO_ROOT / "example" / "scenarios" / "case_study"
    settings.activate_simulation_config(
        str(scenario / "config" / "simulation_config.xml")
    )
    network, _, _ = AirspaceNetwork.load_osm(
        str(scenario / "network" / "airspace_network_enriched.osm")
    )
    holds = {
        node_id: vertiport_movement_hold_s(node, network)
        for node_id, node in network.nodes.items()
        if node.pad_count
    }
    assert holds == pytest.approx(
        {
            "M-Air": 125.0 / 3.0,
            "Michigan Medicine": 60.0,
            "Central Campus": 70.0 / 3.0,
            "North Campus": 70.0 / 3.0,
        }
    )


def test_global_max_turn_rate_drives_the_curvature_warning(
    tmp_path, restore_active_settings, capsys
):
    from loft.core.network import AirspaceNetwork

    # A 20 m radius arc (curvature 0.05 1/m) flown at 10 m/s: a 20 deg/s turn
    # rate allows 0.0349 1/m, 60 deg/s allows 0.105 1/m.
    arc = [
        (20.0 * math.cos(math.radians(a)), 20.0 * math.sin(math.radians(a)), 30.0)
        for a in range(0, 91, 10)
    ]
    corridor = SimpleNamespace(corridor_id="arc", speed_mps=10.0, path_points=arc)

    settings.activate_simulation_config(str(_write_scenario(tmp_path / "default")))
    AirspaceNetwork._warn_on_infeasible_curvature(corridor)
    assert "20.0 deg/s turn rate" in capsys.readouterr().out

    settings.activate_simulation_config(
        str(
            _write_scenario(
                tmp_path / "agile",
                sections='<performance><max_turn_rate value="60"/></performance>',
            )
        )
    )
    AirspaceNetwork._warn_on_infeasible_curvature(corridor)
    assert "curvature" not in capsys.readouterr().out


# ---------------------------------------------------------------------------
# (d) one scenario's vehicle types do not leak into the next
# ---------------------------------------------------------------------------


def test_a_scenario_without_vtypes_flies_the_builtins_after_one_with_them(
    tmp_path, restore_active_settings
):
    import loft.models as models
    from loft.models import vehicle

    overriding = _write_scenario(tmp_path / "overriding", vtypes=_HYBRID_OVERRIDE)
    plain = _write_scenario(tmp_path / "plain")

    settings.activate_simulation_config(str(overriding))
    assert get_vehicle_profile("hybrid")["performance"]["max_accel"] == 3.0

    settings.activate_simulation_config(str(plain))
    assert get_vehicle_profile("hybrid") == BUILTIN_VEHICLE_PROFILES["hybrid"]
    assert VehiclePerformanceModel(vehicle_type="hybrid").max_accel == _builtin(
        "hybrid", "performance", "max_accel"
    )
    assert CorridorSixDofDynamics(vehicle_type="hybrid").max_roll == pytest.approx(
        math.radians(_builtin("hybrid", "dynamics", "max_roll"))
    )
    # Reset in place: the re-exported alias is the same, reset, dict.
    assert models.VEHICLE_PROFILES is vehicle.VEHICLE_PROFILES
    assert models.VEHICLE_PROFILES == BUILTIN_VEHICLE_PROFILES
    # ... and the built-ins themselves were never written through.
    assert BUILTIN_VEHICLE_PROFILES["hybrid"]["performance"]["max_accel"] == 10.0

    # Loading a standalone view starts from the built-ins too.
    settings.activate_simulation_config(str(overriding))
    settings.load_settings(str(plain))
    assert get_vehicle_profile("hybrid") == BUILTIN_VEHICLE_PROFILES["hybrid"]


def test_a_new_type_from_one_scenario_is_not_registered_for_the_next(
    tmp_path, restore_active_settings
):
    complete = dict(BUILTIN_VEHICLE_PROFILES["hybrid"]["performance"])
    complete.update(BUILTIN_VEHICLE_PROFILES["hybrid"]["dynamics"])
    attributes = " ".join(
        f'{key}="{value}"' for key, value in sorted(complete.items())
    )
    settings.activate_simulation_config(
        str(
            _write_scenario(
                tmp_path / "with_cargo",
                vtypes=(
                    f'<vTypes><vType vehicle_type="heavy_cargo" {attributes}/>'
                    "</vTypes>"
                ),
            )
        )
    )
    assert normalize_vehicle_type("heavy_cargo") == "heavy_cargo"

    settings.activate_simulation_config(str(_write_scenario(tmp_path / "plain")))
    with pytest.raises(ValueError, match="heavy_cargo"):
        normalize_vehicle_type("heavy_cargo")


def test_a_scenario_that_fails_to_load_leaves_the_registry_as_it_was(
    tmp_path, restore_active_settings
):
    settings.activate_simulation_config(
        str(_write_scenario(tmp_path / "overriding", vtypes=_HYBRID_OVERRIDE))
    )
    broken = _write_scenario(
        tmp_path / "broken",
        vtypes='<vTypes><vType vehicle_type="hybrid" max_acel="3"/></vTypes>',
    )

    with pytest.raises(ValueError, match="max_acel"):
        settings.activate_simulation_config(str(broken))
    # The scenario still active is the overriding one, and so are its types.
    assert get_vehicle_profile("hybrid")["performance"]["max_accel"] == 3.0


def test_moving_a_no_effect_field_to_vtype_says_it_has_no_effect_yet(tmp_path):
    # mass and the like are accepted on <vType> but change nothing yet, so the
    # retirement message must not imply that moving them will change a run.
    from loft.config.loader import load_simulation_config

    path = tmp_path / "simulation_config.xml"
    path.write_text(
        '<simulation_config><performance><mass value="30"/></performance></simulation_config>',
        encoding="utf-8",
    )
    with pytest.raises(ValueError) as excinfo:
        load_simulation_config(str(path))
    message = str(excinfo.value)
    assert "<vType" in message and 'mass="30' in message
    assert "do not change motion or energy yet" in message

    effective = tmp_path / "effective.xml"
    effective.write_text(
        '<simulation_config><performance><max_accel value="3"/></performance></simulation_config>',
        encoding="utf-8",
    )
    with pytest.raises(ValueError) as excinfo:
        load_simulation_config(str(effective))
    assert "do not change motion or energy yet" not in str(excinfo.value)
