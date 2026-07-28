"""Early-warning health check for an in-flight ops-comparison run.

Reads a runner artifact or its ``.partial`` checkpoint (written every 10
runs) and flags the failure signatures that last round only surfaced after
the full 15 h sweep: broken conservation, a physical-overlap safety breach
(all-pair min gap at/near 0 m), or airborne queueing appearing at light
demand (the tell-tale of a mis-estimated terminal-service rate letting the
strategic layer over-release).

Exit code is non-zero when any HARD signal fires, so a monitor/CI loop can
kill the remote sweep automatically.

Usage: python scripts/check_ops_partial.py outputs/ops_mode_comparison_v16.json.partial
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys

# Physical-overlap guardrail: last round's terminal bug drove all-pair min
# gap to 0 m. Anything below this at ANY demand is a hard failure.
MIN_GAP_HARD_M = 5.0
# Light-demand airborne queueing tell-tale: at 120 req/h a correctly
# calibrated terminal layer produces almost no airborne queue. Last round's
# broken run showed ~40 s/run here.
LIGHT_RATE = 120.0
LIGHT_QUEUE_WARN_S = 60.0


def _num(row, key, default=None):
    value = row.get(key, default)
    if value in (None, ""):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    args = parser.parse_args()

    with open(args.path) as handle:
        data = json.load(handle)
    rows = [r for r in data.get("results", []) if "error" not in r]
    errors = [r for r in data.get("results", []) if "error" in r]
    if not rows:
        print(f"no completed runs yet in {args.path}")
        return 0

    hard, warn = [], []

    # 1) Conservation identity.
    cons_fail = [r for r in rows if r.get("fh_conservation_ok") is False]
    if cons_fail:
        hard.append(f"conservation FAILED in {len(cons_fail)}/{len(rows)} runs")

    # 2) Runner-level failures.
    if errors:
        hard.append(f"{len(errors)} runs raised an exception (e.g. {errors[0].get('error','')[:80]})")

    # 3) Physical-overlap guardrail (all demand tiers). Terminal-zone pairs
    # (pad-shared coordinate, governed by pad concurrency) are excluded from
    # this metric at the writer, so any remaining near-zero gap is real.
    breached = [
        r for r in rows
        if (_num(r, "all_pair_gap_min_m") is not None
            and _num(r, "all_pair_gap_min_m") < MIN_GAP_HARD_M)
    ]
    if breached:
        worst = min(_num(r, "all_pair_gap_min_m") for r in breached)
        hard.append(
            f"all-pair min gap < {MIN_GAP_HARD_M:g} m in {len(breached)}/{len(rows)} runs "
            f"(worst {worst:.1f} m) -- physical-overlap regression"
        )

    # 3b) Pad-concurrency guardrail: the vertiport region's actual safety
    # criterion (concurrent holders of one vertiport resource <= pad_counts).
    over = [
        r for r in rows
        if _num(r, "pad_overcapacity_seconds", 0.0) and _num(r, "pad_overcapacity_seconds", 0.0) > 0.0
    ]
    if over:
        worst_excess = max(int(_num(r, "max_pad_concurrency_excess", 0) or 0) for r in over)
        hard.append(
            f"vertiport pad concurrency exceeded pad_counts in {len(over)}/{len(rows)} runs "
            f"(max excess {worst_excess}) -- terminal admission broken"
        )

    # 4) Light-demand airborne queueing (terminal mis-calibration tell-tale).
    light_q = [
        _num(r, "queue_pair_seconds", 0.0)
        for r in rows
        if _num(r, "rate_per_hour") == LIGHT_RATE and r.get("strategy") in {"4d", "4d_opt"}
    ]
    if light_q:
        median_q = statistics.median(light_q)
        if median_q > LIGHT_QUEUE_WARN_S:
            warn.append(
                f"4D airborne-queue exposure at {LIGHT_RATE:g} req/h median "
                f"{median_q:.1f} s/run (> {LIGHT_QUEUE_WARN_S:g}) -- terminal layer may be over-releasing"
            )

    # Progress snapshot by strategy/rate.
    by_key: dict[tuple, int] = {}
    for r in rows:
        by_key[(r.get("strategy"), _num(r, "rate_per_hour"))] = (
            by_key.get((r.get("strategy"), _num(r, "rate_per_hour")), 0) + 1
        )
    print(f"checked {len(rows)} completed runs from {args.path}")
    print("  demand tiers present:",
          sorted({_num(r, 'rate_per_hour') for r in rows}))
    print("  strategies present:", sorted({r.get('strategy') for r in rows}))

    if hard:
        print("\nHARD FAILURES (kill the sweep):")
        for item in hard:
            print("  x", item)
    if warn:
        print("\nWARNINGS (inspect before trusting results):")
        for item in warn:
            print("  !", item)
    if not hard and not warn:
        print("\nOK: no failure signatures in the completed runs so far.")

    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
