"""Estimation/control update-interval scheduling in the Drone macro-step loop.

``Drone.update`` propagates dynamics in sub-steps (``dynamics.update_rate``)
inside each macro time step (``time.step_s``). Historically the estimator and
controller rate gates only ever saw macro-step boundary times, so cadences
configured FASTER than the macro rate were silently quantized down to the
macro rate. The fix introduces a sub-step local clock (``t_local``) that is
consulted ONLY when a cadence is configured faster than the macro step.

Three properties are pinned:

1. Default-rate invariance: with the default configuration (est/ctl period ==
   macro step) the estimator and controller fire exactly once per macro step,
   at macro-boundary times, before the first dynamics sub-step — and a
   behavioral fingerprint of the default scenario is BIT-IDENTICAL to the
   value recorded before the sub-step-clock change (RNG draw order included).
2. Faster-than-macro rates are honored: at 20 Hz estimation/control with a
   0.2 s macro step, four evaluations occur per macro step, their timestamps
   advancing by the 0.05 s sub-interval.
3. Slower-than-macro rates fire on schedule: 2.5 Hz estimation refreshes
   every other macro step, at macro-boundary times. (The float-exact
   macro-clock comparison this replaced occasionally slipped an extra macro
   step on accumulation error — 0.6 s gaps at a 0.4 s period. Both clocks now
   go through ``loft.core.cadence.is_due``, which carries a tolerance.)
"""

import collections
import math
import os

import pytest

# The case-study scenario. It is the study-scale network with the most
# junctions and holds, so it exercises the most gating decisions per second of
# simulated time.
CONFIG_PATH = os.path.join(
    os.path.dirname(__file__),
    "data",
    "case_study",
    "config",
    "simulation_config.xml",
)

MACRO_DT = 0.2
RANDOM_SEED = 4242

# Behavioral fingerprint of the case-study scenario at t=60 s with seed 4242:
# (active, completed, sum_x, sum_y, sum_z, sum_speed) over the active fleet,
# produced by running exactly the loop in _run_session below.
#
# What it guards, and what it does NOT. The sub-step clock must not perturb a
# run whose cadences all equal the macro step: with default rates, every
# gating decision, call argument and np.random draw has to come out the same
# as it would with the macro-clock gate alone. This tuple is the witness for
# that, at exact float equality, and it is the reason property 1 above is
# testable at all.
#
# It is NOT a claim about any older code. The value it originally carried was
# recorded before the sub-step clock existed, on a scenario that pinned nine
# now-removed reproduction pins; both of those are gone, so the tuple was
# re-recorded against the corrected simulator. Like the goldens in
# tests/golden/, it moves when a behaviour changes on purpose -- and a
# movement nobody can explain is a regression, not a re-baselining exercise.
#
# Re-recorded once more when the aggregate demand fallback was retired. The
# simulation used to build that fallback queue at construction, which drew
# arrival times from the global np.random stream and then never used them, so
# deleting it shifts every later draw. Same reason the two goldens in
# tests/golden/ moved in the same commit; no gating decision changed.
#
# Re-recorded a third time when randomness moved onto named per-subsystem
# streams (loft.core.rng). The two process-global streams became six derived
# from the same runtime.random_seed, so every draw in the run is a different
# variate: the demand realization at seed 4242 now offers 39 requests over
# 600 s instead of 34, and four vehicles are airborne at 60 s instead of
# three. No distribution parameter, gating rule or call argument changed --
# only which stream each draw comes from. That is exactly the class of
# movement the re-recording note above describes, and it is the LAST time it
# should be caused by a draw-order shift: the whole point of the named
# streams is that a change inside one subsystem can no longer move this
# tuple at all.
DEFAULT_FINGERPRINT = (
    4,                    # active drones at 60 s
    0,                    # completed
    6064.049140956156,    # sum x [m]
    5478.389094749775,    # sum y [m]
    119.86917078613894,   # sum z [m]
    10.281635133664613,   # sum speed [m/s]
)


def _write_config(tmp_path, overrides):
    """Copy of the default scenario config with section overrides applied.

    Input file paths are resolved to absolute so the config works from a tmp
    directory.
    """
    from loft.config.loader import (
        config_dir_for_path,
        load_simulation_config,
        resolve_path,
        save_xml,
    )

    cfg = load_simulation_config(CONFIG_PATH)
    base_dir = config_dir_for_path(CONFIG_PATH)
    for key, value in list(cfg.get("input", {}).items()):
        if value:
            cfg["input"][key] = resolve_path(value, base_dir=base_dir)
    for section, values in overrides.items():
        cfg.setdefault(section, {}).update(values)
    path = tmp_path / "simulation_config.xml"
    save_xml(str(path), cfg, root_tag="simulation_config")
    return str(path)


def _spy_estimator(monkeypatch):
    """Record every VehicleEstimator.estimate call: (id, time, refreshed)."""
    from loft.estimation.estimator import VehicleEstimator

    records = []
    original = VehicleEstimator.estimate

    def wrapper(self, true_state, env_sample, current_time, **kwargs):
        before = self.last_update_time
        result = original(self, true_state, env_sample, current_time, **kwargs)
        records.append((id(self), float(current_time), self.last_update_time != before))
        return result

    monkeypatch.setattr(VehicleEstimator, "estimate", wrapper)
    return records


def _spy_control(monkeypatch):
    """Record every control update via IntersectionTactic.compute_speed_intent.

    The intersection tactic is invoked exactly once per control update in
    Drone._prepare_motion (it is 'always applied'), so its call times are the
    controller's evaluation times.
    """
    from loft.tactics import IntersectionTactic

    records = []
    original = IntersectionTactic.compute_speed_intent

    def wrapper(self, dt, drone, estimated_state, context, current_time):
        records.append((id(drone), float(current_time)))
        return original(self, dt, drone, estimated_state, context, current_time)

    monkeypatch.setattr(IntersectionTactic, "compute_speed_intent", wrapper)
    return records


def _run_session(config_path, duration_s):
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


def _is_macro_multiple(t, macro_dt=MACRO_DT, tol=1e-6):
    ratio = t / macro_dt
    return abs(ratio - round(ratio)) < tol


def _times_by_vehicle(records, refreshed_only=False):
    per_vehicle = collections.defaultdict(list)
    for record in records:
        if refreshed_only and not record[2]:
            continue
        per_vehicle[record[0]].append(record[1])
    return per_vehicle


def _diffs(times):
    return [b - a for a, b in zip(times, times[1:])]


# ---------------------------------------------------------------------------
# 1. Default-rate invariance
# ---------------------------------------------------------------------------


def test_default_rates_macro_step_quantization_and_fingerprint(monkeypatch):
    est_records = _spy_estimator(monkeypatch)
    ctl_records = _spy_control(monkeypatch)

    sim = _run_session(CONFIG_PATH, 60.0)

    # --- default-rate invariance fingerprint (see header) -------------------
    fleet = list(sim.drones)
    fingerprint = (
        len(fleet),
        sim.completed_count,
        float(sum(d.x for d in fleet)),
        float(sum(d.y for d in fleet)),
        float(sum(d.z for d in fleet)),
        float(sum(d.speed for d in fleet)),
    )
    # The two counts are compared exactly. The four sums are compared to
    # 1e-6: the last digits of a sum differ between processor architectures
    # (x86-64 and arm64 round the math-library functions differently), while a
    # changed gating decision or random draw moves a sum by meters.
    assert fingerprint[:2] == DEFAULT_FINGERPRINT[:2] and fingerprint[2:] == pytest.approx(
        DEFAULT_FINGERPRINT[2:], rel=0.0, abs=1e-6
    ), (
        "Default-configuration run moved. With every cadence equal to the "
        "macro step the sub-step clock must not change a single gating "
        "decision or np.random draw, so this is either that invariance "
        "breaking or a deliberate behaviour change that has to be recorded "
        f"here on purpose. got={fingerprint!r}"
    )

    # --- estimator only ever sees macro-boundary times ----------------------
    assert est_records, "no estimator calls recorded"
    assert all(_is_macro_multiple(t) for _, t, _ in est_records)

    # --- refreshes: exactly once per macro step, never faster ---------------
    refresh_times = _times_by_vehicle(est_records, refreshed_only=True)
    assert refresh_times, "no estimator refreshes recorded"
    total_refreshes = sum(len(v) for v in refresh_times.values())
    assert total_refreshes > 100  # enough flight time to be meaningful
    for times in refresh_times.values():
        diffs = _diffs(times)
        # Never faster than the macro rate...
        assert all(d >= MACRO_DT - 1e-6 for d in diffs)
        # ...and (aside from rare float-accumulation skips that the legacy
        # macro-clock comparison already produced) exactly once per step.
        if len(diffs) >= 10:
            on_step = sum(1 for d in diffs if abs(d - MACRO_DT) < 1e-6)
            assert on_step >= 0.9 * len(diffs)

    # --- controller evaluations also stay on macro-boundary times -----------
    assert ctl_records, "no control updates recorded"
    assert all(_is_macro_multiple(t) for _, t in ctl_records)


# ---------------------------------------------------------------------------
# 2. Faster-than-macro rates are honored on the sub-step clock
# ---------------------------------------------------------------------------


def test_fast_rates_fire_per_substep(tmp_path, monkeypatch):
    config_path = _write_config(
        tmp_path,
        {
            "estimation": {"update_rate": 20.0},
            "guidance": {"control_update_rate": 20.0},
        },
    )
    est_records = _spy_estimator(monkeypatch)
    ctl_records = _spy_control(monkeypatch)

    _run_session(config_path, 40.0)

    sub_dt = 0.05  # 20 Hz within a 0.2 s macro step -> 4 evaluations per step

    # --- estimator refresh timestamps advance by the sub-interval -----------
    refresh_times = _times_by_vehicle(est_records, refreshed_only=True)
    assert refresh_times, "no estimator refreshes recorded"
    checked = 0
    for times in refresh_times.values():
        if len(times) < 40:
            continue
        checked += 1
        diffs = _diffs(times)
        assert all(abs(d - sub_dt) < 1e-6 for d in diffs), (
            "20 Hz estimation must refresh every 0.05 s dynamics sub-step; "
            f"got interval range [{min(diffs)}, {max(diffs)}]"
        )
        # Sub-boundary firing times actually occur (not macro-quantized).
        assert any(not _is_macro_multiple(t) for t in times)
        # Exactly rate/macro_rate = 4 refreshes in every interior macro step.
        buckets = collections.Counter(
            int(math.floor(t / MACRO_DT + 1e-6)) for t in times
        )
        interior = sorted(buckets)[1:-1]
        assert interior and all(buckets[b] == 4 for b in interior)
    assert checked >= 1, "no vehicle flew long enough to evaluate"

    # --- control updates at 20 Hz: never slower than the sub-interval -------
    ctl_times = collections.defaultdict(list)
    for drone_id, t in ctl_records:
        ctl_times[drone_id].append(t)
    checked = 0
    for times in ctl_times.values():
        if len(times) < 40:
            continue
        checked += 1
        diffs = _diffs(times)
        # The rate gate guarantees an update at least every sub_dt; event
        # triggers (corridor advance, closure signature) may add extra ones,
        # which show up as SHORTER intervals only.
        assert all(d <= sub_dt + 1e-6 for d in diffs)
        on_grid = sum(1 for d in diffs if abs(d - sub_dt) < 1e-6)
        assert on_grid >= 0.5 * len(diffs)
        assert any(not _is_macro_multiple(t) for t in times)
    assert checked >= 1, "no vehicle flew long enough to evaluate"


# ---------------------------------------------------------------------------
# 3. Slower-than-macro rates did not regress
# ---------------------------------------------------------------------------


def test_slow_estimation_rate_fires_every_other_macro_step(tmp_path, monkeypatch):
    config_path = _write_config(
        tmp_path,
        {"estimation": {"update_rate": 2.5}},  # period 0.4 s = 2 macro steps
    )
    est_records = _spy_estimator(monkeypatch)

    # 90 s, not 40 s. At 2.5 Hz a vehicle needs 8 s of flight to reach the 20
    # refreshes the interval check below requires, and whether ANY vehicle is
    # airborne that long inside the window is a property of the demand
    # realization, not of the cadence being tested. A 40 s window happened to
    # contain one; when the demand stream was separated from the other
    # subsystems and re-realized, it did not, and the test failed with "no
    # vehicle flew long enough" rather than on anything it pins.
    _run_session(config_path, 90.0)

    period = 0.4
    # Slow cadences stay on the macro clock: only boundary times are seen.
    assert est_records, "no estimator calls recorded"
    assert all(_is_macro_multiple(t) for _, t, _ in est_records)

    refresh_times = _times_by_vehicle(est_records, refreshed_only=True)
    assert refresh_times, "no estimator refreshes recorded"
    checked = 0
    for times in refresh_times.values():
        if len(times) < 20:
            continue
        checked += 1
        diffs = _diffs(times)
        # Exactly every other macro step: never faster than 2.5 Hz, and no
        # slipped steps from float accumulation error either.
        assert all(abs(d - period) < 1e-6 for d in diffs), (
            "2.5 Hz estimation must refresh every other 0.2 s macro step; "
            f"got interval range [{min(diffs)}, {max(diffs)}]"
        )
    assert checked >= 1, "no vehicle flew long enough to evaluate"


# ---------------------------------------------------------------------------
# 4. A cadence realizes the rate it was configured with
# ---------------------------------------------------------------------------
#
# All three gates asked ``now - last >= period`` against a clock advanced by
# repeated ``self.time += dt``, whose delta is 0.19999999999999996 for long
# stretches. A cadence whose period equals the macro step therefore had its
# due update rejected roughly every other step and silently ran at HALF the
# configured rate: measured over 300 s of the case-study scenario, 4436 of 5773
# communication appends were 0.4 s apart with ``uncertainty.comm.update_rate``
# configured at 5.0 Hz, and estimation and control slipped identically.
# ``9acfac0`` fixed the shape for the sub-step clock only;
# ``loft/core/cadence.is_due`` is now the single gate for both.

SHOWCASE_CONFIG_PATH = os.path.join(
    os.path.dirname(__file__), "..", "example", "scenarios", "default",
    "config", "simulation_config.xml",
)


def test_cadence_gate_tolerates_clock_accumulation_error():
    from loft.core.cadence import is_due

    period = 0.2

    # The clock the vehicle loop actually runs on: repeated ``time += dt``.
    clock = 0.0
    accumulated = [clock]
    for _ in range(300):
        clock += period
        accumulated.append(clock)

    short = [
        (a, b)
        for a, b in zip(accumulated, accumulated[1:])
        if (b - a) < period
    ]
    assert short, (
        "this fixture no longer reproduces the accumulation error it guards"
    )
    # 131 of the first 300 steps, measured.
    assert len(short) > 100

    for last, now in short:
        assert is_due(last, now, period), (
            f"a due update {now - last!r} s after the last was rejected"
        )

    assert is_due(None, 0.0, period)
    assert not is_due(1.0, 1.0 + 0.5 * period, period)


def test_configured_cadences_are_realized_at_their_configured_rate():
    """Every append interval must be the period, never a multiple of it."""
    import collections

    from loft.core import agent as agent_module

    deltas = {
        "comm": collections.Counter(),
        "control": collections.Counter(),
        "estimation": collections.Counter(),
    }
    original = agent_module.Drone._prepare_motion

    def spy(self, current_corridor, corridor_len, command_hold_dt,
            current_time, t_local=None):
        before = (
            self.last_comm_update_time,
            self.last_control_update_time,
            self.estimator.last_update_time,
        )
        result = original(
            self, current_corridor, corridor_len, command_hold_dt,
            current_time, t_local,
        )
        after = (
            self.last_comm_update_time,
            self.last_control_update_time,
            self.estimator.last_update_time,
        )
        for name, was, now in zip(deltas, before, after):
            if was is not None and now != was:
                deltas[name][round(now - was, 6)] += 1
        return result

    agent_module.Drone._prepare_motion = spy
    try:
        _run_session(SHOWCASE_CONFIG_PATH, 180.0)
    finally:
        agent_module.Drone._prepare_motion = original

    period = 0.2  # every configured rate in the showcase is 5 Hz
    for name, histogram in deltas.items():
        assert histogram, f"no {name} updates recorded"
        slipped = sum(
            count for delta, count in histogram.items()
            if delta > period + 1e-6
        )
        assert slipped == 0, (
            f"{slipped} of {sum(histogram.values())} {name} updates were "
            f"slower than the configured {period:g} s period: "
            f"{dict(sorted(histogram.items()))}"
        )


# ---------------------------------------------------------------------------
# 5. A history entry is stamped with the instant it describes
# ---------------------------------------------------------------------------
#
# ``true_state_history`` was appended once per dynamics sub-step but stamped
# with the MACRO clock, which is frozen across those sub-steps. Every distinct
# state therefore shared a timestamp with three others at shipped defaults, so
# a 1000-slot buffer held 250 distinct instants and raising
# ``dynamics.update_rate`` bought finer integration and no finer track-time
# resolution -- a rate knob that did not change the rate of anything.


def test_true_state_history_timestamps_are_distinct_per_substep():
    import collections

    from loft.core import agent as agent_module

    histories = {}
    original = agent_module.Drone.update

    def spy(self, dt, current_time):
        original(self, dt, current_time)
        if len(self.true_state_history) > 20:
            histories.setdefault(id(self), list(self.true_state_history))

    agent_module.Drone.update = spy
    try:
        _run_session(SHOWCASE_CONFIG_PATH, 60.0)
    finally:
        agent_module.Drone.update = original

    assert histories, "no vehicle accumulated enough history"
    sub_dt = 0.05  # 20 Hz dynamics inside a 0.2 s macro step
    for entries in histories.values():
        times = [time_s for time_s, _state in entries]
        duplicates = collections.Counter(round(t, 9) for t in times)
        worst = max(duplicates.values())
        assert worst == 1, (
            f"{worst} history entries share one timestamp; the buffer holds "
            f"{len(duplicates)} distinct instants out of {len(times)} states"
        )
        diffs = [b - a for a, b in zip(times, times[1:])]
        assert all(d > 0 for d in diffs), "history timestamps are not increasing"
        on_grid = sum(1 for d in diffs if abs(d - sub_dt) < 1e-6)
        assert on_grid >= 0.9 * len(diffs), (
            "history should advance by the dynamics sub-step; got "
            f"{sorted(set(round(d, 6) for d in diffs))}"
        )
