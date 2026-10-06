from copy import deepcopy
import os
from types import SimpleNamespace

import pytest

from loft.config import settings
from loft.config.loader import DEFAULT_SIMULATION_CONFIG, save_xml
from loft.core.agent import Drone, DroneState
from loft.estimation import VehicleEstimator
from loft.models import EnvironmentSample, VehicleState
from loft.tactics import CorridorTactic, IntersectionTactic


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


def _classifier():
    drone = Drone.__new__(Drone)
    drone._actual_flight_phase = "cruise"
    drone.dynamics = SimpleNamespace(
        true_state=SimpleNamespace(flight_mode="cruise")
    )
    return drone


def test_actual_vertical_phase_uses_estimated_vz_with_hysteresis(
    activate_test_settings,
):
    activate_test_settings(
        {
            "vehicle": {
                "climb_rate_threshold": 0.5,
                "flight_mode_hysteresis": 0.1,
            }
        }
    )
    drone = _classifier()

    assert drone.determine_kinematic_state(12.0, 0.51) == DroneState.TAKEOFF
    assert drone.dynamics.true_state.flight_mode == "climb"

    # The threshold is 0.5 m/s and hysteresis is 0.1 m/s: do not chatter out
    # of climb until the estimate falls below 0.4 m/s.
    assert drone.determine_kinematic_state(12.0, 0.45) == DroneState.TAKEOFF
    assert drone.determine_kinematic_state(12.0, 0.39) == DroneState.CRUISE

    assert drone.determine_kinematic_state(12.0, -0.51) == DroneState.LANDING
    assert drone.determine_kinematic_state(12.0, -0.45) == DroneState.LANDING
    assert drone.determine_kinematic_state(12.0, -0.39) == DroneState.CRUISE


def test_planned_target_label_does_not_drive_actual_phase():
    drone = _classifier()
    # A planned climb label is intentionally absent from this API: only the
    # estimated vertical speed determines the recorded actual phase.
    assert drone.determine_kinematic_state(12.0, 0.0) == DroneState.CRUISE
    assert drone.dynamics.true_state.flight_mode == "cruise"


def test_estimator_dead_reckons_with_3d_along_path_speed(activate_test_settings):
    activate_test_settings(
        {
            # Exact dead-reckoning arithmetic, so every noise source that
            # reaches the measurement is zeroed by name. Sensing is always
            # modelled; there is no single switch that silences it.
            "uncertainty": {
                "control": {"speed_noise_std": 0.0, "vertical_speed_noise_std": 0.0},
                "nav": {
                    "position_error_std": 0.0,
                    "velocity_error_std": 0.0,
                    "altitude_error_std": 0.0,
                },
            },
            # A time constant whose blend weight over the 1.0 s interval
            # below is 0.4: alpha = 1 - exp(-dt / tau).
            "estimation": {
                "position_filter_time_constant": 1.9576151889712174,
                "position_bias_std": 0.0,
                "altitude_bias_std": 0.0,
            },
        }
    )
    estimator = VehicleEstimator()
    estimator.last_update_time = 0.0
    estimator.estimated_state = VehicleState(
        corridor_id="vertical",
        groundspeed=0.0,
        along_path_speed=5.0,
        dist_on_path=0.0,
    )
    truth = estimator.estimated_state.copy()

    estimate = estimator.estimate(truth, EnvironmentSample(), 1.0)

    # Horizontal groundspeed is zero, but the vertical path advances 5 m/s.
    assert estimate.dist_on_path == 3.0


def test_following_uses_along_path_speed_on_vertical_segments(
    activate_test_settings,
):
    activate_test_settings({"guidance": {"newell_time_shift": 1.0}})
    tactic = CorridorTactic(model="newell")
    ego = VehicleState(dist_on_path=0.0, groundspeed=0.0, along_path_speed=5.0)
    leader = VehicleState(dist_on_path=16.0, groundspeed=0.0, along_path_speed=5.0)

    speed_ref = tactic._newell_speed_ref(
        1.0,
        ego,
        10.0,
        leader,
        queue_gap=5.0,
    )

    assert speed_ref == 6.0  # min(desired 10, delayed leader 16 - 5 - 5)


def test_intersection_eta_and_braking_use_3d_progress_speed(
    activate_test_settings,
):
    # The braking limit is the vehicle's own (its profile's max_decel), so it
    # rides on the stub; simulation_config no longer accepts the retired
    # performance.max_decel.
    activate_test_settings(
        {
            "vehicle": {"cruise_speed": 10.0},
            "separation": {"stop_distance": 0.0},
        }
    )
    tactic = IntersectionTactic()
    estimate = VehicleState(
        dist_on_path=0.0,
        groundspeed=0.0,
        speed=0.0,
        along_path_speed=5.0,
    )
    captured = {}

    class _Ops:
        @staticmethod
        def request_node_access(node, _drone, _time, eta_to_node):
            captured["node"] = node
            captured["eta"] = eta_to_node
            return True

    end_node = object()
    corridor = SimpleNamespace(end_node=end_node)
    drone = SimpleNamespace(
        ops=_Ops(),
        current_corridor_idx=0,
        path_corridors=[corridor],
        performance=SimpleNamespace(max_decel=2.0),
    )

    tactic._request_node_access(drone, corridor, estimate, 100.0, 0.0)

    assert captured == {"node": end_node, "eta": 20.0}
    # The braking envelope is the VEHICLE's, so the vehicle is an argument.
    assert tactic._required_stop_distance(drone, estimate, queue_gap=0.0) == 6.25
