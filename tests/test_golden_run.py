"""Golden-run regression test.

Runs the default example scenario headless with a fixed seed and compares a
behavioral fingerprint (sampled fleet aggregates + final counters) against a
stored golden file. This guards the Phase 0-4 refactor: any unintended
behavior change shows up as a fingerprint mismatch.

To regenerate the golden file after an *intentional* behavior change:

    LOFT_UPDATE_GOLDEN=1 python -m pytest tests/test_golden_run.py
"""

import json
import os

import pytest

GOLDEN_PATH = os.path.join(os.path.dirname(__file__), "golden", "default_600s.json")
CONFIG_PATH = os.path.join(
    os.path.dirname(__file__),
    "..",
    "example",
    "scenarios",
    "default",
    "config",
    "simulation_config.xml",
)

RUN_DURATION_S = 600.0
SAMPLE_INTERVAL_S = 60.0
RANDOM_SEED = 4242


def _run_fingerprint() -> dict:
    from loft.runtime.runner import start_simulation_session

    session = start_simulation_session(
        config_file=CONFIG_PATH,
        gui=False,
        total_duration=RUN_DURATION_S,
        random_seed=RANDOM_SEED,
    )
    sim = session.sim
    samples = []
    next_sample = SAMPLE_INTERVAL_S
    try:
        while session.time < session.total_duration:
            session.step()
            if session.time >= next_sample - 1e-9:
                fleet = list(sim.drones)
                samples.append({
                    "time_s": round(session.time, 3),
                    "active": len(fleet),
                    "completed": sim.completed_count,
                    "sum_x_m": round(sum(d.x for d in fleet), 3),
                    "sum_y_m": round(sum(d.y for d in fleet), 3),
                    "sum_z_m": round(sum(d.z for d in fleet), 3),
                    "sum_speed_mps": round(sum(d.speed for d in fleet), 3),
                    "sum_energy_j": round(sum(d.energy_consumed for d in fleet), 1),
                    "waiting": sum(1 for d in fleet if d.state == "WAITING"),
                })
                next_sample += SAMPLE_INTERVAL_S
    finally:
        session.close()

    return {
        "config": "example/scenarios/default/config/simulation_config.xml",
        "duration_s": RUN_DURATION_S,
        "seed": RANDOM_SEED,
        "requested": sim.requested_count,
        "planned": sim.planned_count,
        "completed": sim.completed_count,
        "rejected": sim.rejected_request_count,
        "samples": samples,
    }


def test_golden_run_default_scenario():
    fingerprint = _run_fingerprint()

    if os.environ.get("LOFT_UPDATE_GOLDEN") == "1" or not os.path.exists(GOLDEN_PATH):
        os.makedirs(os.path.dirname(GOLDEN_PATH), exist_ok=True)
        with open(GOLDEN_PATH, "w", encoding="utf-8") as f:
            json.dump(fingerprint, f, indent=2)
        if os.environ.get("LOFT_UPDATE_GOLDEN") == "1":
            pytest.skip("Golden file regenerated (LOFT_UPDATE_GOLDEN=1).")
        pytest.skip("Golden file created on first run; re-run to compare.")

    with open(GOLDEN_PATH, "r", encoding="utf-8") as f:
        golden = json.load(f)

    assert fingerprint == golden, (
        "Behavioral fingerprint differs from golden run. If this change is "
        "intentional, regenerate with LOFT_UPDATE_GOLDEN=1."
    )
