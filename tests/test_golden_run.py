"""Golden-run regression test.

Runs an example scenario headless with a fixed seed and compares a behavioral
fingerprint (sampled fleet aggregates + final counters) against a stored golden
file. Any unintended behavior change shows up as a fingerprint mismatch.

Two golden cases, with deliberately different jobs:

``paper_case_study``
    The frozen reproduction artifact behind the published results. Its config
    and geometry never change, and its fingerprint must NEVER be re-baselined.
``default``
    The recommended-defaults showcase. It adopts every quality improvement, so
    its fingerprint is expected to move when a default changes -- it exists to
    make that movement deliberate rather than accidental.

To regenerate a golden file after an *intentional* behavior change:

    LOFT_UPDATE_GOLDEN=1 python -m pytest tests/test_golden_run.py
"""

import json
import os

import pytest

GOLDEN_DIR = os.path.join(os.path.dirname(__file__), "golden")
SCENARIO_DIR = os.path.join(
    os.path.dirname(__file__), "..", "example", "scenarios"
)


def _config_path(scenario: str) -> str:
    return os.path.join(SCENARIO_DIR, scenario, "config", "simulation_config.xml")


# scenario folder -> (golden file, ``config`` provenance string)
#
# The provenance string is the ``config`` field written into the fingerprint.
# It is metadata, not a lookup key: each entry names the config the scenario
# is actually run from.
#
# ``default_600s.json`` used to carry ``example/scenarios/default/...`` for the
# ``paper_case_study`` case -- the path the scenario lived at when the baseline
# was captured. It was left stale on purpose so that splitting the paper
# artifact out of ``default`` would not rewrite a published golden file. That
# byte-identity has served its purpose (it proved the smoothing and
# ``corridor_type`` work was behaviour-preserving), and misleading text in a
# reproduction artifact is worse than a documented metadata edit, so the string
# now names the config that actually runs. Only that one field changed in the
# golden file; every behavioural value is untouched.
GOLDEN_CASES = {
    "paper_case_study": (
        "default_600s.json",
        "example/scenarios/paper_case_study/config/simulation_config.xml",
    ),
    "default": (
        "defaults_showcase_600s.json",
        "example/scenarios/default/config/simulation_config.xml",
    ),
}

RUN_DURATION_S = 600.0
SAMPLE_INTERVAL_S = 60.0
RANDOM_SEED = 4242


def _run_fingerprint(scenario: str, provenance: str) -> dict:
    from loft.runtime.runner import start_simulation_session

    session = start_simulation_session(
        config_file=_config_path(scenario),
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
        "config": provenance,
        "duration_s": RUN_DURATION_S,
        "seed": RANDOM_SEED,
        "requested": sim.requested_count,
        "planned": sim.planned_count,
        "completed": sim.completed_count,
        "rejected": sim.rejected_request_count,
        "samples": samples,
    }


#: Fingerprint fields that are counts of discrete events. A difference in one
#: of these is a different sequence of decisions, not arithmetic noise.
_DISCRETE_FIELDS = frozenset(
    {"requested", "planned", "completed", "rejected", "active", "waiting"}
)


def _describe_divergence(fingerprint: dict, golden: dict) -> str:
    """A readable account of the first differences, and what they imply.

    The fingerprint is ten samples of eight fields plus five counters. Dumping
    two of them side by side is unreadable, and the question you actually need
    answered on a cross-platform failure is one thing: did a *decision* change,
    or did a float move in its last digits? Those have completely different
    causes -- a behaviour regression versus libm/BLAS differing between
    platforms -- so the message names which it is.
    """
    discrete: list[str] = []
    continuous: list[tuple[str, float, float]] = []
    other: list[str] = []

    def compare(label, new, old):
        if new == old:
            return
        field = label.rsplit(".", 1)[-1]
        if isinstance(new, (int, float)) and isinstance(old, (int, float)):
            if field in _DISCRETE_FIELDS:
                discrete.append(f"{label}: {old} -> {new}")
            else:
                continuous.append((label, float(old), float(new)))
        else:
            other.append(f"{label}: {old!r} -> {new!r}")

    for key in sorted(set(fingerprint) | set(golden)):
        if key == "samples":
            continue
        compare(key, fingerprint.get(key), golden.get(key))

    new_samples = fingerprint.get("samples", [])
    old_samples = golden.get("samples", [])
    if len(new_samples) != len(old_samples):
        other.append(f"samples: {len(old_samples)} rows -> {len(new_samples)} rows")
    for index, (new_row, old_row) in enumerate(zip(new_samples, old_samples)):
        for key in sorted(set(new_row) | set(old_row)):
            compare(f"samples[{index}].{key}", new_row.get(key), old_row.get(key))

    lines = []
    if discrete:
        lines.append(
            f"{len(discrete)} DISCRETE field(s) differ -- the run made "
            "different decisions, which is a behaviour change, not "
            "floating-point noise:"
        )
        lines += [f"    {item}" for item in discrete[:8]]
    if other:
        lines.append("Structural differences:")
        lines += [f"    {item}" for item in other[:8]]
    if continuous:
        worst = max(
            continuous,
            key=lambda row: abs(row[2] - row[1]) / max(abs(row[1]), 1e-9),
        )
        label, old, new = worst
        relative = abs(new - old) / max(abs(old), 1e-9)
        lines.append(
            f"{len(continuous)} continuous field(s) differ; largest relative "
            f"change {relative:.3e} at {label} ({old} -> {new}):"
        )
        lines += [
            f"    {lbl}: {o} -> {n}  (delta {n - o:+.6g})"
            for lbl, o, n in continuous[:8]
        ]
        if not discrete and not other and relative < 1e-6:
            lines.append(
                "    Only continuous fields moved, all by a tiny relative "
                "amount. On a cross-platform CI job this is the signature of "
                "libm/BLAS differing between operating systems rather than a "
                "code change. Do NOT add a tolerance or skip the platform: "
                "identify the operation whose result differs and make it "
                "platform-stable."
            )
    return "\n".join(lines) or "(no field-level difference found)"


@pytest.mark.parametrize("scenario", sorted(GOLDEN_CASES))
def test_golden_run(scenario):
    golden_name, provenance = GOLDEN_CASES[scenario]
    golden_path = os.path.join(GOLDEN_DIR, golden_name)
    fingerprint = _run_fingerprint(scenario, provenance)

    if os.environ.get("LOFT_UPDATE_GOLDEN") == "1" or not os.path.exists(golden_path):
        os.makedirs(GOLDEN_DIR, exist_ok=True)
        with open(golden_path, "w", encoding="utf-8") as f:
            json.dump(fingerprint, f, indent=2)
        if os.environ.get("LOFT_UPDATE_GOLDEN") == "1":
            pytest.skip("Golden file regenerated (LOFT_UPDATE_GOLDEN=1).")
        pytest.skip("Golden file created on first run; re-run to compare.")

    with open(golden_path, "r", encoding="utf-8") as f:
        golden = json.load(f)

    import platform

    assert fingerprint == golden, (
        f"Behavioral fingerprint for {scenario!r} differs from {golden_name} "
        f"on {platform.system()} {platform.machine()} "
        f"(python {platform.python_version()}).\n\n"
        f"{_describe_divergence(fingerprint, golden)}\n\n"
        "For 'default' a difference is expected after an intentional default "
        "change: regenerate with LOFT_UPDATE_GOLDEN=1. For 'paper_case_study' "
        "it is NEVER expected -- the published results moved, so fix the cause "
        "instead of re-baselining. If this passes on one operating system and "
        "fails on another, the fingerprints are the determinism guarantee and "
        "the divergence is the bug: neither re-baselining nor skipping the "
        "platform is an acceptable fix."
    )
