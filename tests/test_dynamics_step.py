"""Unit tests for the corridor-constrained reduced-order dynamics.

``CorridorSixDofDynamics.step`` (formerly point_mass.py) tracks a
performance-filtered airspeed command with a first-order response, maps air
speed to ground speed through the wind sample, and projects the written state
onto the vehicle envelope. Uncertainty is disabled throughout so every check
is deterministic.
"""

from copy import deepcopy
import math
import os
from types import SimpleNamespace

import pytest

from loft.config import settings
from loft.config.loader import DEFAULT_SIMULATION_CONFIG, save_xml
from loft.dynamics.corridor_six_dof import CorridorSixDofDynamics
from loft.models import EnvironmentSample, FeasibleMotion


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


# These tests read the deterministic part of the step -- envelope projection,
# acceleration bounds, wind triangle -- so they zero the actuator noise that
# would otherwise sit on top of it. Sensing is always modelled now, so a test
# that wants a noiseless channel names the standard deviations it zeroes; the
# retired ``uncertainty.enabled`` switch used to silence the whole chain at
# once, including the parts these tests do not touch.
_NOISELESS_ACTUATOR = {
    "uncertainty": {
        "control": {"speed_noise_std": 0.0, "vertical_speed_noise_std": 0.0}
    }
}


class _StraightCorridor:
    """Minimal corridor stub: a straight line along +x at z = 0."""

    def __init__(self, length=100000.0):
        self.length = float(length)
        self.corridor_id = "test_corridor"

    def get_coords(self, dist):
        return (min(max(0.0, float(dist)), self.length), 0.0, 0.0)


def _feasible(
    commanded_airspeed,
    *,
    max_airspeed=20.0,
    max_accel=10.0,
    max_decel=10.0,
):
    return FeasibleMotion(
        min_airspeed=0.0,
        max_airspeed=max_airspeed,
        min_vertical_speed=-3.0,
        max_vertical_speed=4.0,
        max_accel=max_accel,
        max_decel=max_decel,
        max_vertical_accel_up=10.0,
        max_vertical_accel_down=10.0,
        max_turn_rate=math.radians(20.0),
        commanded_airspeed=commanded_airspeed,
        commanded_heading_rate=0.0,
        commanded_vertical_speed=0.0,
        speed_response_time_constant=2.0,
        vertical_speed_response_time_constant=2.0,
    )


def _run(dynamics, feasible, env, *, dt=0.05, steps=1200):
    corridor = _StraightCorridor()
    target = SimpleNamespace(target_heading=0.0)
    history = []
    for _ in range(steps):
        state = dynamics.step(dt, target, feasible, env, corridor)
        history.append(
            (state.groundspeed, state.airspeed, state.vx, state.vy, state.vz)
        )
    return history


def test_zero_wind_ground_speed_converges_to_commanded_airspeed(
    activate_test_settings,
):
    activate_test_settings(_NOISELESS_ACTUATOR)
    dynamics = CorridorSixDofDynamics(vehicle_type="quadrotor")
    history = _run(dynamics, _feasible(15.0), EnvironmentSample())

    groundspeed, airspeed = history[-1][0], history[-1][1]
    # 60 s of a 2 s first-order response: fully converged.
    assert groundspeed == pytest.approx(15.0, abs=0.15)
    assert airspeed == pytest.approx(15.0, abs=0.15)
    assert dynamics.true_state.dist_on_path > 0.0


def test_tail_wind_shifts_ground_speed_by_wind_component(
    activate_test_settings,
):
    activate_test_settings(_NOISELESS_ACTUATOR)
    dynamics = CorridorSixDofDynamics(vehicle_type="quadrotor")
    env = EnvironmentSample(wind_x=3.0)  # pure tail wind along the corridor
    history = _run(dynamics, _feasible(15.0), env)

    groundspeed, airspeed = history[-1][0], history[-1][1]
    # Ground speed converges to commanded airspeed + wind projection.
    assert groundspeed == pytest.approx(15.0 + 3.0, abs=0.15)
    # The air-relative speed still tracks the airspeed command.
    assert airspeed == pytest.approx(15.0, abs=0.15)


def test_acceleration_bounded_by_profile_max_accel(activate_test_settings):
    activate_test_settings(_NOISELESS_ACTUATOR)
    dynamics = CorridorSixDofDynamics(vehicle_type="quadrotor")
    max_accel = 2.0
    dt = 0.05
    feasible = _feasible(15.0, max_accel=max_accel, max_decel=max_accel)
    corridor = _StraightCorridor()
    target = SimpleNamespace(target_heading=0.0)
    env = EnvironmentSample()

    prev_v = (0.0, 0.0, 0.0)
    max_dv = 0.0
    for _ in range(400):
        state = dynamics.step(dt, target, feasible, env, corridor)
        dvx = state.vx - prev_v[0]
        dvy = state.vy - prev_v[1]
        dvz = state.vz - prev_v[2]
        max_dv = max(max_dv, math.sqrt(dvx * dvx + dvy * dvy + dvz * dvz))
        prev_v = (state.vx, state.vy, state.vz)

    assert max_dv <= max_accel * dt + 1e-9
    # The bound is actually exercised: the initial acceleration demand
    # (15 m/s error over a 2 s time constant = 7.5 m/s^2) exceeds the limit.
    assert max_dv == pytest.approx(max_accel * dt, rel=1e-6)


def test_envelope_projection_caps_speed_at_max_airspeed_plus_wind(
    activate_test_settings,
):
    activate_test_settings(_NOISELESS_ACTUATOR)
    dynamics = CorridorSixDofDynamics(vehicle_type="quadrotor")
    wind = 5.0
    feasible = _feasible(15.0, max_airspeed=15.0)
    env = EnvironmentSample(wind_x=wind)
    history = _run(dynamics, feasible, env)

    # The recorded air-relative speed never exceeds the envelope maximum, and
    # the recorded ground speed never exceeds max airspeed + wind allowance.
    for groundspeed, airspeed, _, _, _ in history:
        assert airspeed <= 15.0 + 1e-6
        assert groundspeed <= 15.0 + wind + 1e-6

    # And the command is fully used: ground speed converges to the cap.
    assert history[-1][0] == pytest.approx(15.0 + wind, abs=0.15)
