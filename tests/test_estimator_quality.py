"""Navigation-quality behavior of the vehicle state estimator.

Two properties are pinned:

1. Degrading ``nav_quality`` on the :class:`EnvironmentSample` genuinely
   degrades the position estimate (larger mean error) — the measurement noise
   scales with 1/nav_quality.
2. The filter gains are FIXED constants and do NOT adapt to nav_quality.
   A real onboard estimator cannot observe the true noise level, and a
   quality-scheduled gain was found to self-cancel degradation (see the
   comment block in loft/estimation/estimator.py).
"""

from copy import deepcopy
import math
import os

import numpy as np
import pytest

from loft.config import settings
from loft.config.loader import DEFAULT_SIMULATION_CONFIG, save_xml
from loft.estimation.estimator import VehicleEstimator
from loft.models import EnvironmentSample, VehicleState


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


def _env(nav_quality):
    return EnvironmentSample(nav_quality=float(nav_quality), comm_quality=1.0)


def _truth():
    state = VehicleState()
    state.corridor_id = "A"
    return state


def _mean_position_error(nav_quality, n_updates=300, seed=1234):
    # Same seed for every quality level: the estimator consumes the identical
    # number of random draws per update regardless of nav_quality (quality
    # only scales the noise std), so the underlying noise realizations are
    # aligned between runs and the comparison is deterministic.
    np.random.seed(seed)
    estimator = VehicleEstimator()
    truth = _truth()
    errors = []
    for k in range(n_updates):
        t = 0.25 * (k + 1)  # > 1/update_rate_hz, so every call refreshes
        estimate = estimator.estimate(truth, _env(nav_quality), t)
        errors.append(math.hypot(estimate.x - truth.x, estimate.y - truth.y))
    return float(np.mean(errors))


def test_degraded_nav_quality_increases_position_error(activate_test_settings):
    activate_test_settings({"uncertainty": {"enabled": True}})

    error_nominal = _mean_position_error(nav_quality=1.0)
    error_degraded = _mean_position_error(nav_quality=0.4)

    # nav_scale = 1/nav_quality: 0.4 quality means 2.5x measurement noise.
    assert error_degraded > error_nominal, (
        f"degraded nav ({error_degraded:.2f} m) should be worse than nominal "
        f"({error_nominal:.2f} m)"
    )
    assert error_degraded > 1.3 * error_nominal


def _noise_free_estimates(nav_quality, monkeypatch):
    # Zero out every noise draw: what remains is the deterministic
    # prediction/measurement blend, i.e. the filter weights themselves.
    monkeypatch.setattr(np.random, "normal", lambda *args, **kwargs: 0.0)
    estimator = VehicleEstimator()
    estimator.last_update_time = 0.0
    estimator.estimated_state = VehicleState(corridor_id="A")

    truth = _truth()
    truth.x = 10.0
    truth.y = -4.0
    truth.groundspeed = 6.0

    estimate = estimator.estimate(truth, _env(nav_quality), 1.0)
    return estimate.x, estimate.y, estimate.groundspeed


def test_filter_gain_does_not_change_with_nav_quality(
    activate_test_settings, monkeypatch
):
    activate_test_settings({"uncertainty": {"enabled": True}})

    nominal = _noise_free_estimates(1.0, monkeypatch)
    degraded = _noise_free_estimates(0.4, monkeypatch)

    # Identical update weights under different nav quality: the gains are not
    # scheduled on nav_quality.
    assert nominal == degraded

    # And the effective position gain equals the configured constant: with a
    # zero prediction and a measurement of 10 m, the update moves alpha_p * 10.
    alpha_p = settings.active.estimation.position_filter_gain
    assert nominal[0] == pytest.approx(alpha_p * 10.0)
