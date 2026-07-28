"""Regression test: the estimator re-anchors dist_on_path on corridor change.

Before the fix, the dead-reckoned prediction stayed in the previous
corridor's frame after a transition, so the filtered along-track estimate
blended two frames and was hundreds of meters off for several updates —
corrupting the ego stop-line logic and every broadcast consumer.
"""

from loft.estimation.estimator import VehicleEstimator
from loft.models import EnvironmentSample, VehicleState


def _env():
    return EnvironmentSample(
        wind_x=0.0, wind_y=0.0, wind_z=0.0,
        density=1.2, temperature_c=15.0,
        nav_quality=1.0, comm_quality=1.0,
    )


def _true_state(corridor_id, dist, x=0.0):
    state = VehicleState()
    state.corridor_id = corridor_id
    state.dist_on_path = float(dist)
    state.x = float(x)
    state.groundspeed = 15.0
    state.speed = 15.0
    return state


def test_dist_on_path_reanchors_on_corridor_change():
    estimator = VehicleEstimator()

    # Warm up in corridor A near its end.
    for step in range(5):
        t = 0.5 * step
        estimator.estimate(_true_state("A", 780.0 + 10.0 * step, x=780.0), _env(), t)

    # Cross into corridor B: true along-track distance resets to ~2 m.
    estimated = estimator.estimate(_true_state("B", 2.0, x=822.0), _env(), 3.0)

    # The estimate must live in corridor B's frame (near 2 m), not in a
    # blend with corridor A's ~800 m frame.
    assert estimated.dist_on_path < 60.0, (
        f"estimated dist_on_path {estimated.dist_on_path:.1f} m is not "
        "re-anchored to the new corridor frame"
    )
