"""Unit tests for surrounding-traffic awareness channels and fusion.

Covers, at the lowest level that does not need a full simulation:

* onboard sensing (range gating by visibility, distance-scaled error),
* the communication channel (packet loss, latency, forward dead-reckoning of
  a stale broadcast),
* multi-channel inverse-variance fusion, and
* the infrastructure SurveillanceService (coverage gating, configured
  error/latency on produced tracks).
"""

from copy import deepcopy
import os
from types import SimpleNamespace

import numpy as np
import pytest

from loft.config import settings
from loft.config.loader import DEFAULT_SIMULATION_CONFIG, save_xml
from loft.models import EnvironmentSample, VehicleState
from loft.runtime.surveillance import SurveillanceService, TrafficTrack
from loft.vehicle.awareness import TrafficAwareness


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


class _EnvironmentModel:
    """Minimal environment stub: constant sample, communication available."""

    comm_available = True

    def __init__(self, sample):
        self._sample = sample

    def sample(self, *args, **kwargs):
        return self._sample


def _vehicle_stub(env_sample, *, x=0.0, history=None):
    state = VehicleState()
    state.x = float(x)
    vehicle = SimpleNamespace(
        environment_model=_EnvironmentModel(env_sample),
        dynamics=SimpleNamespace(true_state=state),
        estimator=SimpleNamespace(estimated_state=state),
        state_history=history if history is not None else [],
    )
    vehicle._current_corridor = lambda: None
    vehicle._local_vicinity_density = lambda corridor, t: 0.0
    return vehicle


# ----------------------------------------------------------------------
# Onboard sensing
# ----------------------------------------------------------------------

def test_onboard_sensing_range_gating(activate_test_settings):
    activate_test_settings({"uncertainty": {"enabled": True}})
    np.random.seed(7)
    env = EnvironmentSample(visibility_quality=1.0)
    ego = _vehicle_stub(env)
    awareness = TrafficAwareness(ego)

    beyond = _vehicle_stub(env, x=TrafficAwareness.ONBOARD_RANGE_M + 50.0)
    assert awareness.onboard_sensing_track(beyond, 0.0) is None

    within = _vehicle_stub(env, x=50.0)
    track = awareness.onboard_sensing_track(within, 0.0)
    assert track is not None
    assert track.source == "onboard"
    assert track.latency_s == 0.0


def test_onboard_range_shrinks_with_visibility(activate_test_settings):
    activate_test_settings({"uncertainty": {"enabled": True}})
    np.random.seed(7)
    # Usable range is ONBOARD_RANGE_M x visibility: at 0.4 visibility a target
    # 50 m away (well inside the clear-air 100 m range) is not resolvable.
    env = EnvironmentSample(visibility_quality=0.4)
    ego = _vehicle_stub(env)
    awareness = TrafficAwareness(ego)

    target = _vehicle_stub(env, x=50.0)
    assert awareness.onboard_sensing_track(target, 0.0) is None

    close = _vehicle_stub(env, x=30.0)
    assert awareness.onboard_sensing_track(close, 0.0) is not None


def test_onboard_position_error_grows_with_distance(activate_test_settings):
    activate_test_settings({"uncertainty": {"enabled": True}})
    np.random.seed(7)
    env = EnvironmentSample(visibility_quality=1.0)
    ego = _vehicle_stub(env)
    awareness = TrafficAwareness(ego)

    near = awareness.onboard_sensing_track(_vehicle_stub(env, x=20.0), 0.0)
    far = awareness.onboard_sensing_track(_vehicle_stub(env, x=80.0), 0.0)

    # The track carries its own error model: pos_err = 5 * (0.5 + dist/range).
    assert near.position_error_std_m == pytest.approx(5.0 * 0.7)
    assert far.position_error_std_m == pytest.approx(5.0 * 1.3)
    assert far.position_error_std_m > near.position_error_std_m


# ----------------------------------------------------------------------
# Communication channel
# ----------------------------------------------------------------------

def _history(speed_dist=8.0, along_path_speed=5.0, t_max=10):
    entries = []
    for t in range(t_max + 1):
        state = VehicleState()
        state.dist_on_path = speed_dist * t
        state.along_path_speed = along_path_speed
        state.groundspeed = speed_dist
        entries.append((float(t), state))
    return entries


def test_communication_packet_loss_with_low_comm_quality(
    activate_test_settings,
):
    activate_test_settings({"uncertainty": {"enabled": True}})
    np.random.seed(99)

    # comm_quality 0.4 -> packet_loss_prob = 0.5 * (1 - 0.4) = 0.3.
    degraded = TrafficAwareness(
        _vehicle_stub(EnvironmentSample(comm_quality=0.4), history=_history())
    )
    n_draws = 300
    lost = sum(
        1
        for k in range(n_draws)
        if degraded.communication_track(10.0 + 0.01 * k) is None
    )
    assert 0 < lost < n_draws
    assert abs(lost / n_draws - 0.3) < 0.1

    # Perfect comm quality -> zero packet loss.
    np.random.seed(99)
    perfect = TrafficAwareness(
        _vehicle_stub(EnvironmentSample(comm_quality=1.0), history=_history())
    )
    lost_perfect = sum(
        1
        for k in range(n_draws)
        if perfect.communication_track(10.0 + 0.01 * k) is None
    )
    assert lost_perfect == 0


def test_communication_track_is_delayed_and_dead_reckoned(
    activate_test_settings,
):
    # Deterministic latency: std 0 makes the normal draw collapse to the mean.
    activate_test_settings(
        {
            "uncertainty": {
                "enabled": True,
                "communication": {"latency_mean_s": 1.0, "latency_std_s": 0.0},
            }
        }
    )
    np.random.seed(5)
    history = _history(speed_dist=8.0, along_path_speed=5.0)
    vehicle = _vehicle_stub(
        EnvironmentSample(comm_quality=1.0), history=history
    )
    awareness = TrafficAwareness(vehicle)

    track = awareness.communication_track(10.0)

    assert track is not None
    assert track.source == "communication"
    # Delayed: the delivered snapshot is the t=9 history entry, not t=10.
    assert track.latency_s == pytest.approx(1.0)
    assert track.track_time_s == pytest.approx(9.0)
    # Dead-reckoned forward: stale raw dist_on_path at t=9 is 72 m; the
    # broadcast is extrapolated by along_path_speed (5 m/s) x age (1 s).
    stale_raw = history[9][1].dist_on_path
    assert stale_raw == pytest.approx(72.0)
    assert track.state.dist_on_path == pytest.approx(77.0)
    assert track.state.dist_on_path != pytest.approx(stale_raw)


# ----------------------------------------------------------------------
# Fusion
# ----------------------------------------------------------------------

def test_inverse_variance_fusion_weights_lower_sigma_track(
    activate_test_settings,
):
    activate_test_settings({"uncertainty": {"enabled": True}})

    def _track(dist, pos_err, source):
        state = VehicleState()
        state.dist_on_path = dist
        return TrafficTrack(
            source=source,
            state=state,
            track_time_s=100.0,  # age 0: no coast-term inflation
            latency_s=0.0,
            position_error_std_m=pos_err,
            velocity_error_std_mps=0.0,
        )

    precise = _track(100.0, 2.0, "surveillance")
    coarse = _track(110.0, 6.0, "onboard")

    fused = TrafficAwareness.fuse_tracks([precise, coarse], query_time=100.0)

    # Inverse-variance: weights 1/4 and 1/36 -> fused = 101.0.
    assert 100.0 < fused.dist_on_path < 110.0
    assert abs(fused.dist_on_path - 100.0) < abs(fused.dist_on_path - 110.0)
    assert fused.dist_on_path == pytest.approx(101.0)


def test_single_track_fusion_returns_that_track(activate_test_settings):
    activate_test_settings({"uncertainty": {"enabled": True}})
    state = VehicleState()
    state.dist_on_path = 42.0
    only = TrafficTrack(
        source="onboard",
        state=state,
        track_time_s=0.0,
        latency_s=0.0,
        position_error_std_m=3.0,
    )
    assert TrafficAwareness.fuse_tracks([only], query_time=0.0) is state


# ----------------------------------------------------------------------
# Surveillance service
# ----------------------------------------------------------------------

def _surveillance_target(corridor):
    history = []
    for t in range(21):
        state = VehicleState()
        state.dist_on_path = 10.0 * t
        state.groundspeed = 10.0
        state.along_path_speed = 10.0
        history.append((float(t), state))
    target = SimpleNamespace(
        true_state_history=history,
        dynamics=SimpleNamespace(true_state=history[-1][1]),
    )
    target._current_corridor = lambda: corridor
    return target


def test_surveillance_produces_configured_tracks_on_covered_corridor():
    np.random.seed(11)
    corridor = SimpleNamespace(corridor_id="corridor_A")
    service = SurveillanceService(
        {
            "enabled": "true",
            "coverage_corridor_ids": "corridor_A,corridor_B",
            "update_rate_hz": 1.0,
            "latency_mean_s": 0.5,
            "latency_std_s": 0.0,
            "detection_probability": 1.0,
            "position_error_std_m": 2.0,
            "velocity_error_std_mps": 0.5,
            "altitude_error_std_m": 3.0,
        }
    )
    target = _surveillance_target(corridor)
    observer = object()

    track = service.get_track(
        observer=observer,
        target=target,
        current_corridor=corridor,
        query_time=10.0,
    )

    assert track is not None
    assert track.source == "surveillance"
    # Configured latency and error model are carried on the track.
    assert track.latency_s == pytest.approx(0.5)
    assert track.position_error_std_m == pytest.approx(2.0)
    assert track.velocity_error_std_mps == pytest.approx(0.5)
    # Track time is quantized to the 1 Hz update grid: floor(10 - 0.5) = 9 s,
    # so the reported state is the (noisy) t=9 snapshot near 90 m.
    assert track.track_time_s == pytest.approx(9.0)
    assert abs(track.state.dist_on_path - 90.0) < 15.0


def test_surveillance_disabled_or_uncovered_produces_no_track():
    np.random.seed(11)
    covered = SimpleNamespace(corridor_id="corridor_A")
    uncovered = SimpleNamespace(corridor_id="corridor_Z")
    config = {
        "enabled": "true",
        "coverage_corridor_ids": "corridor_A",
        "detection_probability": 1.0,
    }
    observer = object()

    disabled = SurveillanceService({**config, "enabled": "false"})
    target = _surveillance_target(covered)
    assert (
        disabled.get_track(
            observer=observer,
            target=target,
            current_corridor=covered,
            query_time=10.0,
        )
        is None
    )

    enabled = SurveillanceService(config)
    off_coverage_target = _surveillance_target(uncovered)
    assert (
        enabled.get_track(
            observer=observer,
            target=off_coverage_target,
            current_corridor=uncovered,
            query_time=10.0,
        )
        is None
    )

    # Pin the coverage semantics too: an empty coverage list means
    # "covers everything" (current behavior, per covers_corridor).
    cover_all = SurveillanceService({"enabled": "true"})
    assert cover_all.covers_corridor(uncovered)
