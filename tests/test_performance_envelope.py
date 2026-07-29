"""Unit tests for the performance-aware reference safety filter.

``VehiclePerformanceModel.filter_reference`` clips raw guidance/tactic motion
intents to the vehicle profile envelope before the low-level tracking dynamics
consume them. These tests pin the clipping semantics and the envelope data
carried on the returned ``FeasibleMotion``.
"""

from copy import deepcopy
import math
import os

import numpy as np
import pytest

from loft.config import settings
from loft.config.loader import DEFAULT_SIMULATION_CONFIG, save_xml
from loft.models import EnvironmentSample, MotionTarget, VehicleState
from loft.performance.model import VehiclePerformanceModel


@pytest.fixture
def activate_test_settings(tmp_path):
    previous = os.environ.get("LOFT_SIM_CONFIG")

    def activate(updates):
        config = deepcopy(DEFAULT_SIMULATION_CONFIG)
        for section, values in updates.items():
            config[section].update(values)
        path = tmp_path / "simulation_config.xml"
        save_xml(str(path), config, root_tag="simulation_config")
        settings.activate_simulation_config(str(path))

    try:
        yield activate
    finally:
        settings.activate_simulation_config(previous)


def _filter(model, target):
    return model.filter_reference(target, VehicleState(), EnvironmentSample())


def test_command_above_profile_max_is_clipped(activate_test_settings):
    activate_test_settings({"vehicle": {"cruise_speed_mps": 17.0}})
    model = VehiclePerformanceModel(vehicle_type="quadrotor")
    # Quadrotor profile: max_speed_factor 1.2 x cruise 17.0 = 20.4 m/s max
    # airspeed; max climb 4.0 m/s; max turn rate 20 deg/s.
    feasible = _filter(
        model,
        MotionTarget(
            target_airspeed=60.0,
            target_vertical_speed=50.0,
            target_heading_rate=10.0,
        ),
    )

    assert feasible.commanded_airspeed == pytest.approx(1.2 * 17.0)
    assert feasible.commanded_vertical_speed == pytest.approx(4.0)
    assert feasible.commanded_heading_rate == pytest.approx(np.deg2rad(20.0))


def test_command_below_profile_min_is_raised(activate_test_settings):
    activate_test_settings({"vehicle": {"cruise_speed_mps": 17.0}})
    # Fixed-wing profile has a meaningful stall floor: min_airspeed 12 m/s,
    # max descent 2.5 m/s, max turn rate 10 deg/s.
    model = VehiclePerformanceModel(vehicle_type="fixed_wing")
    feasible = _filter(
        model,
        MotionTarget(
            target_airspeed=3.0,
            target_vertical_speed=-50.0,
            target_heading_rate=-10.0,
        ),
    )

    assert feasible.commanded_airspeed == pytest.approx(12.0)
    assert feasible.commanded_vertical_speed == pytest.approx(-2.5)
    assert feasible.commanded_heading_rate == pytest.approx(-np.deg2rad(10.0))


def test_in_envelope_command_passes_through_unchanged(activate_test_settings):
    activate_test_settings({"vehicle": {"cruise_speed_mps": 17.0}})
    model = VehiclePerformanceModel(vehicle_type="quadrotor")
    feasible = _filter(
        model,
        MotionTarget(
            target_airspeed=15.0,
            target_vertical_speed=1.5,
            target_heading_rate=0.1,
        ),
    )

    assert feasible.commanded_airspeed == 15.0
    assert feasible.commanded_vertical_speed == 1.5
    assert feasible.commanded_heading_rate == 0.1


def test_feasible_motion_carries_envelope_and_finite_power(
    activate_test_settings,
):
    activate_test_settings({"vehicle": {"cruise_speed_mps": 17.0}})
    model = VehiclePerformanceModel(vehicle_type="quadrotor")
    feasible = _filter(
        model,
        MotionTarget(target_airspeed=15.0, target_vertical_speed=1.0),
    )

    assert feasible.max_accel > 0.0
    assert feasible.max_decel > 0.0
    assert feasible.max_vertical_accel_up > 0.0
    assert feasible.max_vertical_accel_down > 0.0
    assert math.isfinite(feasible.power_required)
    assert feasible.power_required > 0.0
    # Envelope bounds are consistent (a feasible band exists).
    assert feasible.min_airspeed < feasible.max_airspeed
    assert feasible.min_vertical_speed < feasible.max_vertical_speed


def test_heading_rate_limit_populated_from_profile(activate_test_settings):
    activate_test_settings({"vehicle": {"cruise_speed_mps": 17.0}})
    quad = _filter(
        VehiclePerformanceModel(vehicle_type="quadrotor"), MotionTarget()
    )
    fixed = _filter(
        VehiclePerformanceModel(vehicle_type="fixed_wing"), MotionTarget()
    )

    assert quad.max_turn_rate == pytest.approx(np.deg2rad(20.0))
    assert fixed.max_turn_rate == pytest.approx(np.deg2rad(10.0))
