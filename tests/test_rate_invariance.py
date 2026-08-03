"""Pattern 4: a fixed constant must never stand in for the interval it governs.

Three cadences are configurable and independent: ``time.step`` (the macro
step), ``guidance.control_update_rate`` (how often a command is recomputed) and
``dynamics.update_rate`` (how finely the integrator advances between commands).
Changing the integration rate must change integration accuracy and nothing
else -- it is not a control-law knob.

It was one. ``Drone.update`` handed the dynamics sub-step to the tactic layer
as its ``dt`` while the command that came back was held for the whole control
period, so at shipped defaults (0.05 s sub-step, 0.2 s control period) a
following model advanced its speed reference over a quarter of the interval the
command actually governed, and a twentieth of it at 100 Hz dynamics. Every
tactic call in the frozen 600 s run -- 38 846 of 38 846 -- was made that way.

The convention that replaces it: any interval handed across a layer boundary is
named for the interval it represents. The integrator keeps ``sub_dt``; the
tactic layer receives ``command_hold_dt``, the interval its command will be
held for. These tests assert the property that convention buys -- the control
law is invariant to the integration rate -- rather than the naming.
"""

from __future__ import annotations

import collections
import os
import types

import pytest

SCENARIO_DIR = os.path.join(
    os.path.dirname(__file__), "..", "example", "scenarios"
)
# The recommended-defaults showcase: the frozen paper scenario pins the defect
# on purpose so its published numbers stay reproducible.
BASE_CONFIG = os.path.join(
    SCENARIO_DIR, "default", "config", "simulation_config.xml"
)

RANDOM_SEED = 4242
DYNAMICS_RATES_HZ = (5.0, 20.0, 100.0)
CONTROL_PERIOD_S = 0.2  # 1 / guidance.control_update_rate default


def _config_with(tmp_path, overrides, name="simulation_config.xml"):
    """The showcase config with section overrides, written to *tmp_path*."""
    from loft.config.loader import (
        config_dir_for_path,
        load_simulation_config,
        resolve_path,
        save_xml,
    )

    cfg = load_simulation_config(BASE_CONFIG)
    base_dir = config_dir_for_path(BASE_CONFIG)
    for key, value in list(cfg.get("input", {}).items()):
        if value:
            cfg["input"][key] = resolve_path(value, base_dir=base_dir)
    for section, values in overrides.items():
        cfg.setdefault(section, {}).update(values)
    path = tmp_path / name
    save_xml(str(path), cfg, root_tag="simulation_config")
    return str(path)


def _run(config_path, duration_s):
    from loft.runtime.runner import start_simulation_session

    session = start_simulation_session(
        config_file=config_path,
        gui=False,
        total_duration=duration_s,
        random_seed=RANDOM_SEED,
    )
    sim = session.sim
    try:
        while session.time < session.total_duration:
            session.step()
    finally:
        session.close()
    return sim


@pytest.fixture(scope="module")
def runs_by_dynamics_rate(tmp_path_factory):
    """One 180 s run per integration rate, with the tactic intervals seen."""
    from loft.tactics import IntersectionTactic

    tmp_path = tmp_path_factory.mktemp("rate_invariance")
    original = IntersectionTactic.compute_speed_intent
    results = {}
    for rate in DYNAMICS_RATES_HZ:
        seen: collections.Counter = collections.Counter()

        def wrapper(self, command_hold_dt, drone, estimated_state, context,
                    current_time, _seen=seen):
            _seen[round(float(command_hold_dt), 9)] += 1
            return original(
                self, command_hold_dt, drone, estimated_state, context, current_time
            )

        IntersectionTactic.compute_speed_intent = wrapper
        try:
            sim = _run(
                _config_with(
                    tmp_path,
                    {"dynamics": {"update_rate": rate}},
                    name=f"dynamics_{rate:g}.xml",
                ),
                180.0,
            )
            fleet = list(sim.drones)
            results[rate] = {
                "intervals": dict(seen),
                "completed": sim.completed_count,
                "active": len(fleet),
                "mean_speed": (
                    sum(d.speed for d in fleet) / len(fleet) if fleet else 0.0
                ),
            }
        finally:
            IntersectionTactic.compute_speed_intent = original
    return results


# ---------------------------------------------------------------------------
# The tactic layer is handed the interval its command is held for
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("dynamics_rate", DYNAMICS_RATES_HZ)
def test_tactic_interval_is_the_control_period_not_the_substep(
    runs_by_dynamics_rate, dynamics_rate
):
    intervals = runs_by_dynamics_rate[dynamics_rate]["intervals"]
    assert intervals, "no tactic calls recorded"
    assert set(intervals) == {round(CONTROL_PERIOD_S, 9)}, (
        f"at {dynamics_rate:g} Hz dynamics the tactic layer saw intervals "
        f"{sorted(intervals)}; every call must receive the "
        f"{CONTROL_PERIOD_S:g} s interval its command is held for"
    )


def test_fleet_outcome_is_invariant_to_the_integration_rate(runs_by_dynamics_rate):
    """A 20x change in integration rate must not change the operation."""
    completed = {r: v["completed"] for r, v in runs_by_dynamics_rate.items()}
    active = {r: v["active"] for r, v in runs_by_dynamics_rate.items()}
    speeds = [v["mean_speed"] for v in runs_by_dynamics_rate.values()]

    assert len(set(completed.values())) == 1, f"completed differs by rate: {completed}"
    assert len(set(active.values())) == 1, f"active fleet differs by rate: {active}"
    # Integration accuracy legitimately differs, so the fleet's mean speed is
    # compared with a tolerance rather than for equality.
    assert max(speeds) - min(speeds) <= 0.10 * max(speeds), (
        f"mean fleet speed spans {min(speeds):.3f}-{max(speeds):.3f} m/s "
        "across a 20x change in integration rate"
    )


# ---------------------------------------------------------------------------
# The transient, which is what the interval actually scales
# ---------------------------------------------------------------------------
#
# The equilibrium of a following model is a fixed point and is interval-free.
# What the interval scales is the approach to it: the reference advances by
# ``a * interval`` per command, so handing the model an interval four times
# shorter than the one its command governs makes the loop converge four times
# slower in wall-clock seconds. That is the defect's real signature, so it is
# what the property test measures.


def _seconds_to_close_a_gap(model, tactic_interval, integration_dt,
                            leader_speed=12.0, desired_speed=17.0,
                            start_gap=400.0, horizon_s=4000.0):
    """Simulated seconds for a follower to settle behind a steady leader.

    Three intervals, deliberately independent, mirroring the agent:
    the command is recomputed once per CONTROL_PERIOD_S and held in between;
    the kinematics advance at ``integration_dt``; and ``tactic_interval`` is
    what the following model is TOLD its command governs. Correct behaviour is
    ``tactic_interval == CONTROL_PERIOD_S``; the defect passed
    ``integration_dt`` instead.
    """
    from loft.tactics.corridor import CorridorTactic

    tactic = CorridorTactic(model=model)
    gap = start_gap
    speed = 0.0
    leader_dist = start_gap
    reference = 0.0
    since_command = CONTROL_PERIOD_S
    elapsed = 0.0
    settled_for = 0.0
    while elapsed < horizon_s:
        if since_command >= CONTROL_PERIOD_S - 1e-12:
            ego = types.SimpleNamespace(
                dist_on_path=leader_dist - gap,
                along_path_speed=speed,
                groundspeed=speed,
                speed=speed,
            )
            leader = types.SimpleNamespace(
                dist_on_path=leader_dist,
                along_path_speed=leader_speed,
                groundspeed=leader_speed,
                speed=leader_speed,
            )
            if model == "idm":
                reference = tactic._idm_speed_ref(
                    tactic_interval, ego, desired_speed, leader, gap
                )
            else:
                reference = tactic._newell_speed_ref(
                    tactic_interval, ego, desired_speed, leader
                )
            since_command = 0.0
        speed = reference
        leader_dist += leader_speed * integration_dt
        gap += (leader_speed - speed) * integration_dt
        elapsed += integration_dt
        since_command += integration_dt
        if abs(speed - leader_speed) < 0.05:
            settled_for += integration_dt
            if settled_for >= 5.0:
                return elapsed
        else:
            settled_for = 0.0
    return float("inf")


@pytest.mark.parametrize("model", ["idm", "newell"])
def test_following_transient_is_invariant_to_the_integration_rate(model):
    reference_s = _seconds_to_close_a_gap(model, CONTROL_PERIOD_S, CONTROL_PERIOD_S)
    assert reference_s < 1000.0, f"{model} never settled at the reference rate"

    for rate in DYNAMICS_RATES_HZ:
        integration_dt = 1.0 / rate
        settled_s = _seconds_to_close_a_gap(model, CONTROL_PERIOD_S, integration_dt)
        assert settled_s == pytest.approx(reference_s, rel=0.05), (
            f"{model} takes {settled_s:.1f} s to settle at a {rate:g} Hz "
            f"integrator versus {reference_s:.1f} s at the reference rate; "
            "the control law is following the integration rate"
        )


@pytest.mark.parametrize("model", ["idm", "newell"])
def test_the_substep_interval_would_slow_the_transient(model):
    """Guard against the invariance test above passing vacuously.

    Feeding the integrator's sub-step to the tactic layer -- the defect -- has
    to visibly slow the loop, otherwise the interval would not matter and the
    invariance assertion would prove nothing.
    """
    correct_s = _seconds_to_close_a_gap(model, CONTROL_PERIOD_S, 0.05)
    defective_s = _seconds_to_close_a_gap(model, 0.05, 0.05)
    assert defective_s > 1.5 * correct_s, (
        f"{model}: sub-step interval settled in {defective_s:.1f} s versus "
        f"{correct_s:.1f} s with the control period, so this fixture no "
        "longer exercises the defect"
    )
