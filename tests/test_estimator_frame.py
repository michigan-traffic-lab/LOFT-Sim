"""Regression test: the estimator re-anchors dist_on_path on corridor change.

Before the fix, the dead-reckoned prediction stayed in the previous
corridor's frame after a transition, so the filtered along-track estimate
blended two frames and was hundreds of meters off for several updates —
corrupting the ego stop-line logic and every broadcast consumer.

That fix covered the REFRESH path only. The estimator is rate-limited, and a
corridor advance happens inside the dynamics sub-step loop, which runs several
times per refresh at shipped defaults — so between refreshes the agent kept
consuming a HELD estimate still anchored in the corridor it had left (measured:
196 guidance frames of the 600 s paper run, worst 928 m along a 548 m
corridor). The held estimate is derived state whose input is the corridor
index, so the agent invalidates it at the mutator via ``reanchor_corridor``.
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


def test_held_estimate_is_reanchored_without_waiting_for_a_refresh():
    """A rate-limited estimator must not hand out a stale corridor frame.

    ``estimate`` returns the held state verbatim when no refresh is due, so a
    corridor advance between refreshes has to be applied by the mutator.
    """
    estimator = VehicleEstimator()
    for step in range(5):
        estimator.estimate(_true_state("A", 780.0 + 10.0 * step, x=780.0), _env(), 0.5 * step)

    held_before = estimator.estimated_state
    assert held_before.corridor_id == "A"
    assert held_before.dist_on_path > 700.0

    estimator.reanchor_corridor("B", 0.0)

    # No refresh is due yet: a query at the same clock returns the held state,
    # and that held state must already be in corridor B's frame.
    held = estimator.estimate(_true_state("B", 0.0, x=822.0), _env(), 2.0)
    assert held.corridor_id == "B"
    assert held.dist_on_path == 0.0, (
        f"held estimate still carries {held.dist_on_path:.1f} m of the "
        "previous corridor's along-track distance"
    )
