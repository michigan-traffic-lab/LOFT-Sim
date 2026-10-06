"""Interval outputs sample on their grid, however long the run.

The simulation clock advances by ``time += dt``, so it drifts: after 17545
steps of 0.2 s it reads 3508.9999999989996. The writers used to compare it with
the sample time under a fixed 1e-9 s tolerance, so from about 3509 s on every
interval output sampled one step late -- fcd at 3509.2, 3510.2, ... and summary
and corridor output at 3540.2. These tests drive the writers with that same
accumulated clock, and pin that every sample before the drift is taken at
exactly the step the old gate took it, which is what keeps earlier output
byte-identical.
"""

import xml.etree.ElementTree as ET
from fractions import Fraction
from types import SimpleNamespace

import pytest

from loft.output.writers import (
    CorridorOutputWriter,
    ElementOutputWriter,
    FCDWriter,
    SummaryWriter,
    _SampleGrid,
)

STEP_S = 0.2
RUN_S = 3600.0


def _accumulated_clock(step_s, steps, begin_s=0.0):
    """The clock exactly as the simulation builds it: one addition per step."""
    time_s = begin_s
    for _ in range(steps):
        time_s += step_s
        yield time_s


def _legacy_due_steps(step_s, steps, interval_s, begin_s=0.0):
    """Step indices the pre-fix gate wrote at (fixed 1e-9 s, added-up sample time)."""
    next_write = 0.0
    due = []
    for index, time_s in enumerate(_accumulated_clock(step_s, steps, begin_s), start=1):
        if time_s < next_write - 1e-9:
            continue
        due.append(index)
        next_write += interval_s
    return due


def _exact_due_steps(step_s, steps, interval_s):
    """Step indices the old gate would write at on a clock with no rounding."""
    step, interval = Fraction(str(step_s)), Fraction(str(interval_s))
    next_write = Fraction(0)
    due = []
    for index in range(1, steps + 1):
        if index * step < next_write:
            continue
        due.append(index)
        next_write += interval
    return due


def _grid_due_steps(step_s, steps, interval_s, begin_s=0.0):
    grid = _SampleGrid(interval_s)
    return [
        index
        for index, time_s in enumerate(_accumulated_clock(step_s, steps, begin_s), start=1)
        if grid.step(time_s)
    ]


def test_the_accumulated_clock_really_drifts_past_the_old_tolerance():
    # The premise of this module: without it the tests below prove nothing.
    clock = list(_accumulated_clock(STEP_S, 17545))
    assert 3509.0 - clock[-1] > 1e-9


@pytest.mark.parametrize(
    "step_s, interval_s",
    [(0.2, 1.0), (0.2, 60.0), (0.1, 1.0), (0.2, 0.2), (0.3, 1.0), (0.2, 0.1)],
)
def test_samples_land_on_the_grid_and_match_the_old_gate_before_the_drift(step_s, interval_s):
    steps = round(RUN_S / step_s)
    clock = list(_accumulated_clock(step_s, steps))
    legacy = _legacy_due_steps(step_s, steps, interval_s)
    fixed = _grid_due_steps(step_s, steps, interval_s)

    # Every step until the clock first drifts past 1e-9 s decides exactly as
    # before, so output written before then cannot change.
    drift_index = next(
        (i for i, t in enumerate(clock, start=1) if abs(t - i * step_s) > 1e-9),
        steps + 1,
    )
    assert [i for i in fixed if i < drift_index] == [i for i in legacy if i < drift_index]

    # Over the whole run, the drifting clock now samples at exactly the steps
    # an exact clock would: never late, and never a step early.
    assert fixed == _exact_due_steps(step_s, steps, interval_s)


def _vehicle():
    state = SimpleNamespace(
        x=1.0, y=2.0, z=3.0, speed=4.0, heading=0.0, roll=0.0, pitch=0.0, yaw=0.0,
        roll_rate=0.0, pitch_rate=0.0, yaw_rate=0.0, airspeed=4.0,
        vertical_speed_air=0.0, dist_on_path=5.0, accel=0.0, energy_j=1.0,
        flight_mode="cruise", corridor_id="C1", along_path_speed=4.0, groundspeed=4.0,
    )
    return SimpleNamespace(
        drone_id="V1", vehicle_type="hybrid", route_id="R1", route_key="A->B",
        dynamics=SimpleNamespace(true_state=state), soc=0.5, current_power=10.0,
        energy_consumed=1.0, state="CRUISE", is_tactical_hold=False,
    )


def _fake_sim(vehicle):
    node = SimpleNamespace(node_id="N")
    corridor = SimpleNamespace(
        active_drones=[vehicle], length=1000.0, altitude=50.0,
        start_node=node, end_node=node,
    )
    return SimpleNamespace(
        time=0.0, drones=[vehicle], drone_counter=1, completed_count=0,
        strategy_id="", network=SimpleNamespace(corridors={"C1": corridor}),
        netops=SimpleNamespace(element_states={
            "corridors": {"C1": {"occupancy": 1}}, "nodes": {}, "time_s": 0.0,
        }),
    )


def _times(path, tag):
    return [float(row.get("time")) for row in ET.parse(path).getroot().iter(tag)]


def test_writers_sample_on_the_grid_past_3509_s(tmp_path):
    vehicle = _vehicle()
    sim = _fake_sim(vehicle)
    writers = {
        "summary": (SummaryWriter(str(tmp_path / "summary.xml"), 60.0), "step"),
        "fcd": (FCDWriter(str(tmp_path / "fcd.xml"), 1.0), "vehicle"),
        "corridor": (CorridorOutputWriter(str(tmp_path / "corridor.xml"), 60.0), "corridor"),
        "element": (ElementOutputWriter(str(tmp_path / "element.xml"), 60.0), "corridor"),
    }
    for sim.time in _accumulated_clock(STEP_S, round(RUN_S / STEP_S)):
        for writer, _tag in writers.values():
            writer.step(sim)
    for writer, _tag in writers.values():
        writer.close()

    # The first sample is the first step, as it always was; every later one is
    # on the grid, through the end of the run.
    minute_grid = [0.2] + [60.0 * k for k in range(1, 61)]
    for name in ("summary", "corridor", "element"):
        assert _times(tmp_path / f"{name}.xml", writers[name][1]) == minute_grid, name
    fcd_times = _times(tmp_path / "fcd.xml", "vehicle")
    assert fcd_times == [0.2] + [float(k) for k in range(1, 3601)]


def test_a_window_bound_past_the_drift_is_met_on_its_own_step(tmp_path):
    sim = _fake_sim(_vehicle())
    writer = SummaryWriter(str(tmp_path / "summary.xml"), 60.0, begin_s=3540.0, end_s=3600.0)
    for sim.time in _accumulated_clock(STEP_S, round(RUN_S / STEP_S)):
        writer.step(sim)
    writer.close()
    assert _times(tmp_path / "summary.xml", "step") == [3540.0, 3600.0]


def test_a_run_beginning_past_the_first_sample_time_does_not_write_every_step(tmp_path):
    # With time.begin = 3600 and no output begin, the first sample time (0)
    # lies an hour behind the clock. The grid moves to the first sample time
    # after each sample instead of one interval at a time.
    sim = _fake_sim(_vehicle())
    writer = SummaryWriter(str(tmp_path / "summary.xml"), 60.0)
    for sim.time in _accumulated_clock(STEP_S, 600, begin_s=3600.0):
        writer.step(sim)
    writer.close()
    assert _times(tmp_path / "summary.xml", "step") == [3600.2, 3660.0, 3720.0]
