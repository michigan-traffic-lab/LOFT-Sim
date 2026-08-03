"""Held-out evaluation summary for the fixed-horizon ops-mode case study
(paper Table V inputs).

Fixed-horizon protocol: demand is active throughout the full 3,600-s
observation window and every run stops at T = 3600 s without a drain phase.
Primary rows are finite-horizon productivity and burden over ALL generated
requests (unfinished requests included); completed-trip metrics are reported
only as conditional secondary outcomes.  Every run's conservation identity
(N_req = completed + airborne + ground-held + rejected [+ cancelled]) is
checked before anything is aggregated.

Usage: python experiments/summarize_ops_eval.py [--in outputs/ops_mode_comparison.json]
"""

from __future__ import annotations

import argparse
import os
import sys
import random
import statistics

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _results_io import load_results  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPS = [("4d", "20.0"), ("4d_opt", "20.0"), ("dcb", "20.0"), ("dcb_heur", "20.0")]


def step_seconds(rows):
    """The simulation step the rows were produced with.

    Exposure seconds are rebuilt from a SAMPLE COUNT, and a sample count is
    proportional to ``1/dt``: re-running the sweep at dt = 0.05 turns 10.5 s of
    real exposure into a reported 42.0 s. This used to be a second literal
    ``STEP_S = 0.2`` sitting here with no link to the one in
    ``run_ops_mode_comparison.py`` -- two copies of one number that agreed only
    by inspection. The step now travels in the row and is asserted here, so a
    merge across differing steps is rejected instead of silently averaged.
    """
    steps = {
        round(float(row["time_step_s"]), 9)
        for row in rows
        if "error" not in row and row.get("time_step_s") not in (None, "")
    }
    missing = [
        row for row in rows
        if "error" not in row and row.get("time_step_s") in (None, "")
    ]
    if missing:
        raise SystemExit(
            f"{len(missing)} result row(s) carry no time_step_s. Exposure "
            "seconds cannot be rebuilt from a sample count without the step "
            "the samples were taken at; re-run the sweep with a version of "
            "run_ops_mode_comparison.py that emits it."
        )
    if not steps:
        raise SystemExit("no usable result rows")
    if len(steps) > 1:
        raise SystemExit(
            "result rows mix simulation steps "
            f"{sorted(steps)}; a sample count means a different number of "
            "seconds at each one, so these runs cannot be summarised together."
        )
    return steps.pop()


def rows_of(data, strategy, parameter, rate=None, profile="uniform", role="evaluation"):
    out = []
    for row in data["results"]:
        if "error" in row:
            continue
        if row["strategy"] != strategy or str(row["parameter"]) != str(parameter):
            continue
        if rate is not None and float(row["rate_per_hour"]) != float(rate):
            continue
        if row.get("profile", "uniform") != profile:
            continue
        if role and row.get("role", "") != role:
            continue
        out.append(row)
    return out


def vals(rows, key, default=None):
    out = []
    for row in rows:
        value = row.get(key, default)
        if value in (None, ""):
            continue
        out.append(float(value))
    return out


def med_ci(values, n_boot=4000, seed=11):
    rng = random.Random(seed)
    n = len(values)
    m = statistics.median(values)
    boots = sorted(statistics.median(rng.choices(values, k=n)) for _ in range(n_boot))
    return m, boots[int(0.025 * n_boot)], boots[int(0.975 * n_boot)]


def fmt(values, digits=1):
    if not values:
        return "n/a"
    m, lo, hi = med_ci(values)
    return f"{m:.{digits}f} [{lo:.{digits}f}, {hi:.{digits}f}]"


def check_conservation(data):
    """Every non-error run must satisfy the request conservation identity."""
    bad = []
    for row in data["results"]:
        if "error" in row:
            continue
        if "fh_conservation_ok" not in row:
            bad.append((row.get("strategy"), row.get("parameter"),
                        row.get("rate_per_hour"), row.get("seed"), "missing fh_*"))
            continue
        if not row["fh_conservation_ok"]:
            bad.append((row.get("strategy"), row.get("parameter"),
                        row.get("rate_per_hour"), row.get("seed"), "identity failed"))
    return bad


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--in", dest="inp",
                        default=os.path.join(REPO_ROOT, "outputs", "ops_mode_comparison.json"))
    parser.add_argument("--rate", type=float, default=280.0)
    args = parser.parse_args()
    data = load_results(args.inp)

    bad = check_conservation(data)
    n_rows = sum(1 for r in data["results"] if "error" not in r)
    print(f"conservation check: {n_rows - len(bad)}/{n_rows} runs pass "
          f"(N_req = completed + airborne + ground-held + rejected [+ cancelled])")
    for item in bad[:10]:
        print("  FAIL:", item)
    if bad:
        raise SystemExit("conservation identity failed; do not aggregate this artifact")

    # One simulation step for the whole artifact, read from the rows.
    step_s = step_seconds(data["results"])
    print(f"simulation step: {step_s:g} s (read from the result rows)")

    print(f"\n=== held-out evaluation @ {args.rate:g} req/h, fixed T = 3600 s ===")
    table = {}
    for strategy, parameter in REPS:
        rs = rows_of(data, strategy, parameter, args.rate)
        table[strategy] = rs
        print(f"\n--- {strategy}@{parameter}  n={len(rs)} ---")
        print("[fixed-horizon productivity]")
        print("requests generated  :", fmt(vals(rs, "requested"), 1))
        print("departed by T       :", fmt(vals(rs, "fh_departed"), 1))
        print("completed by T      :", fmt(vals(rs, "fh_completed"), 1))
        print("completion throughput [trips/h]:",
              fmt(vals(rs, "fh_completion_throughput_per_h"), 1))
        print("completion ratio    :", fmt(vals(rs, "fh_completion_ratio"), 3))
        print("[end-of-window work in process]")
        print("ground-held at T    :", fmt(vals(rs, "fh_ground_held"), 1))
        print("airborne at T       :", fmt(vals(rs, "fh_airborne"), 1))
        print("rejected by T       :", fmt(vals(rs, "fh_rejected"), 1))
        cancelled = vals(rs, "fh_cancelled")
        if any(cancelled):
            print("cancelled by T      :", fmt(cancelled, 1))
        print("unfinished at T     :", fmt(vals(rs, "fh_unfinished"), 1))
        print("[accrued burden over ALL generated requests]")
        print("ground-hold exposure [s/request]:",
              fmt(vals(rs, "fh_ground_hold_per_request_s"), 1))
        print("accrued airborne delay [s/request]:",
              fmt(vals(rs, "fh_airborne_delay_per_request_s"), 1))
        print("airborne queue/hold exposure [s/request]:",
              fmt(vals(rs, "fh_airborne_queue_per_request_s"), 1))
        print("total accrued delay [s/request]:",
              fmt(vals(rs, "fh_total_accrued_delay_per_request_s"), 1))
        print("[computation]")
        print("strategic-policy CPU [ms/request]:",
              fmt(vals(rs, "strategic_compute_per_request_ms"), 2))
        cyc = vals(rs, "replan_cycle_p95_ms")
        if cyc:
            print("replan P50/P95/max [ms]:",
                  f"{statistics.median(vals(rs, 'replan_cycle_p50_ms')):.0f} / "
                  f"{statistics.median(cyc):.0f} / "
                  f"{statistics.median(vals(rs, 'replan_cycle_max_ms')):.0f}")
        print("[completed-trip metrics -- conditional on completion by T]")
        print("flight time [s]     :", fmt(vals(rs, "mean_trip_duration_s"), 1))
        print("airborne delay [s]  :", fmt(vals(rs, "mean_airborne_delay_s"), 1))
        print("ground delay, released cohort [s]:",
              fmt(vals(rs, "mean_ground_delay_s"), 1))
        print("energy [kWh/flight] :",
              fmt([e / 3.6e6 for e in vals(rs, "mean_trip_energy_j")], 3))
        print("[spacing margin and conflict precursors]")
        # Spacing tiers, all-pair scope; exposure normalized by cruise
        # flight-hours because strategies keep different airborne WIP.
        flight_hours = [c / 3600.0 for c in vals(rs, "cruise_flight_seconds", 0.0)]
        for tier in (10, 30, 50, 90):
            counts = vals(rs, f"all_pair_gap_below_{tier}_count", 0.0)
            runs_with = sum(1 for c in counts if c > 0)
            exposure = statistics.median(counts) * step_s if counts else 0.0
            per_fh = (statistics.median(
                [c * step_s / max(1e-9, fh) for c, fh in zip(counts, flight_hours)])
                if counts and flight_hours else 0.0)
            print(f"gap<{tier:2d} m: runs {runs_with}/{len(rs)}, "
                  f"median exposure {exposure:.1f} s/run "
                  f"({per_fh:.1f} s per cruise flight-hour)")
        print("run-min gap [m]     :", fmt(vals(rs, "all_pair_gap_min_m"), 1))
        print("P05 gap [m]         :", fmt(vals(rs, "all_pair_gap_p05_m"), 0))
        print("peak DRR            :", fmt(vals(rs, "drr_peak"), 2))
        print("min T_gap [s]       :", fmt(vals(rs, "ttc_min_s"), 1))
        qexp = [q / max(1e-9, fh) for q, fh in zip(
            vals(rs, "queue_pair_seconds", 0.0), flight_hours)]
        print("queue exposure [s per cruise flight-hour]:", fmt(qexp, 1))
        print("node conflicts      :", fmt(vals(rs, "node_conflicts", 0.0), 1))
        print("geofence events     :",
              f"{sum(1 for v in vals(rs, 'geofence_violations', 0.0) if v > 0)}/{len(rs)} runs")
        # Vertiport pad region (pads share one modeled coordinate): distance
        # metrics do not apply there; the guardrail is pad concurrency.
        pad_over = vals(rs, "pad_overcapacity_seconds", 0.0)
        print("pad-concurrency guardrail:",
              f"{sum(1 for v in pad_over if v > 0)}/{len(rs)} runs exceeded pad_count")
        tz = vals(rs, "terminal_zone_pair_seconds", 0.0)
        if tz:
            print("terminal-zone pair exposure [s/run, excluded from gaps]:",
                  fmt(tz, 0))

    print("\n=== paired differences @", f"{args.rate:g}",
          "req/h (DCB minus X, run-level) ===")
    def paired(metric, a_rows, b_rows):
        a = {int(r["seed"]): float(r.get(metric) or 0.0) for r in a_rows}
        b = {int(r["seed"]): float(r.get(metric) or 0.0) for r in b_rows}
        return [a[s] - b[s] for s in sorted(set(a) & set(b))]
    for metric, label, digits in [
        ("fh_completed", "completed by T", 1),
        ("fh_total_accrued_delay_per_request_s", "total accrued delay [s/req]", 1),
        ("fh_ground_hold_per_request_s", "ground-hold exposure [s/req]", 1),
        ("fh_unfinished", "unfinished at T", 1),
    ]:
        for base, other in [
            ("dcb", "4d"), ("dcb", "4d_opt"),
            ("dcb_heur", "dcb"), ("4d_opt", "4d"), ("dcb_heur", "4d_opt"),
        ]:
            if base not in table or other not in table:
                continue
            diffs = paired(metric, table[base], table[other])
            if diffs:
                print(f"{label}: {base} - {other}: {fmt(diffs, digits)} (n={len(diffs)})")

    print("\n=== peak4 demand sensitivity @240 req/h ===")
    for strategy, parameter in REPS:
        rs = rows_of(data, strategy, parameter, 240.0, profile="peak4",
                     role="demand_sensitivity")
        if not rs:
            continue
        counts10 = vals(rs, "all_pair_gap_below_10_count", 0.0)
        print(f"{strategy}: n={len(rs)} "
              f"completed {fmt(vals(rs, 'fh_completed'), 1)}, "
              f"total accrued delay {fmt(vals(rs, 'fh_total_accrued_delay_per_request_s'), 1)} s/req, "
              f"gap<10 runs {sum(1 for c in counts10 if c > 0)}/{len(rs)}, "
              f"run-min gap {fmt(vals(rs, 'all_pair_gap_min_m'), 1)}")


if __name__ == "__main__":
    main()
