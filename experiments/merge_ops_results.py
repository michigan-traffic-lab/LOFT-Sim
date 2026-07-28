"""Merge corrected partial ops-mode results over a full-grid base artifact.

Rows are keyed by ``(profile, strategy, parameter, rate_per_hour, seed)``.
Every override row must replace an existing base row, keys must be unique,
and failed rows are rejected. The demand horizons must match. Different
post-demand observation horizons are allowed, but are recorded explicitly
because their completed-flight cohorts are not directly comparable.

Usage:
    python scripts/merge_ops_results.py base.json override.json merged.json
"""

from __future__ import annotations

import json
import os
import sys


def _key(row: dict):
    return (
        str(row.get("profile", "uniform")),
        str(row.get("strategy", "")),
        str(row.get("parameter", "")),
        float(row.get("rate_per_hour", 0.0)),
        int(row.get("seed", 0)),
    )


def _horizons(payload: dict) -> tuple[float, float]:
    demand = float(payload.get("demand_horizon_s", payload["duration_s"]))
    observation = float(payload.get("simulation_horizon_s", demand))
    return demand, observation


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    base_path, override_path, merged_path = sys.argv[1:4]
    with open(base_path, encoding="utf-8") as f:
        base = json.load(f)
    with open(override_path, encoding="utf-8") as f:
        override = json.load(f)

    base_demand_s, base_observation_s = _horizons(base)
    override_demand_s, override_observation_s = _horizons(override)
    if base_demand_s != override_demand_s:
        raise SystemExit(
            "demand_horizon_s mismatch between base and override files: "
            f"{base_demand_s:g} vs {override_demand_s:g}"
        )

    problems = []
    base_rows: dict = {}
    for row in base["results"]:
        key = _key(row)
        if key in base_rows:
            problems.append(f"duplicate base key {key}")
        base_rows[key] = row

    replaced = 0
    override_keys = set()
    override_strategies = set()
    for row in override["results"]:
        override_strategies.add(str(row.get("strategy", "")))
        if "error" in row:
            problems.append(f"override row failed: {_key(row)}: {row['error'][:120]}")
            continue
        key = _key(row)
        if key in override_keys:
            problems.append(f"duplicate override key {key}")
            continue
        override_keys.add(key)
        if key not in base_rows:
            problems.append(f"override key not present in base grid: {key}")
            continue
        base_rows[key] = row
        replaced += 1

    failed_base = [key for key, row in base_rows.items() if "error" in row]
    for key in failed_base:
        problems.append(f"failed row remains in merged artifact: {key}")

    if problems:
        for problem in problems:
            print(f"MERGE ERROR: {problem}")
        raise SystemExit(1)

    merged_rows = [base_rows[key] for key in sorted(base_rows)]
    payload = {
        key: value
        for key, value in base.items()
        if key not in {"results", "simulation_horizon_s"}
    }
    strategy_horizons = {
        strategy: (
            override_observation_s
            if strategy in override_strategies
            else base_observation_s
        )
        for strategy in sorted({str(row.get("strategy", "")) for row in merged_rows})
    }
    mixed_horizons = len(set(strategy_horizons.values())) > 1
    payload.update(
        {
            "duration_s": base_demand_s,
            "demand_horizon_s": base_demand_s,
            "simulation_horizon_s_by_strategy": strategy_horizons,
            "mixed_simulation_horizons": mixed_horizons,
            "dcb_method": override.get("dcb_method", "rolling_window_entry_count"),
            "dcb_capacity_window_nominal_s": override.get(
                "dcb_capacity_window_nominal_s", 300.0
            ),
            "merge_provenance": {
                "base_artifact": os.path.basename(base_path),
                "override_artifact": os.path.basename(override_path),
                "replacement_strategies": sorted(override_strategies),
                "replaced_rows": replaced,
                "base_simulation_horizon_s": base_observation_s,
                "override_simulation_horizon_s": override_observation_s,
            },
            "results": merged_rows,
        }
    )
    if mixed_horizons:
        payload["comparability_warning"] = (
            "Base and override strategies use different post-demand observation "
            "horizons. Completed-flight, conformance, and completed-cohort delay "
            "metrics must not be treated as a homogeneous cross-strategy comparison."
        )
    else:
        payload["simulation_horizon_s"] = base_observation_s

    tmp_path = merged_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1)
    os.replace(tmp_path, merged_path)
    print(f"merged: {len(merged_rows)} rows ({replaced} replaced) -> {merged_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
