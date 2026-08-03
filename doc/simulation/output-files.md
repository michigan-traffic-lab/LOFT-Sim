---
layout: page
title: Output Files
permalink: /simulation/output-files/
---

## Overview

LOFT-Sim can emit optional XML output files configured through the `output`
block in `simulation_config.xml`. A file is generated only when its `<path>` is
set. Batch replication additionally writes JSON metrics files under the selected
batch output directory.

## Supported Outputs

| Output block | Purpose | Typical XML element |
| --- | --- | --- |
| `summary` | Simulation-wide aggregate statistics | `<step ... />` |
| `fcd` | Per-vehicle kinematic and energy snapshots | `<vehicle ... />` |
| `tripinfo` | Completed-mission summaries | `<tripinfo ... />` |
| `preflight_schedule` | Strategic 4-D reservation plan and request admission metadata | `<flight ... />` |
| `corridor_output` | Per-corridor traffic snapshots | `<corridor ... />` |
| `element_output` | Monitored corridor/node state from the network operation layer | `<corridor ... />`, `<node ... />` |
| `safety_metrics` | Aggregate separation, risk-precursor, geofence, queueing, and holding diagnostics | `<metrics ... />` |

The `fcd` vehicle rows include the active `vehicle_type` and the 6-DOF shell state exposed by the true-state model: position, ground speed, heading/yaw, roll, pitch, body rates, air-relative horizontal and vertical speeds, along-corridor progress, realized acceleration magnitude, energy, state of charge, power, flight mode, corridor ID, and runtime state.

The `safety_metrics` separation count is a same-corridor longitudinal metric. It compares vehicles on the same directed corridor using along-corridor progress; conflicts between different corridors are reported through controlled-node diagnostics rather than global Euclidean pair checks.

The same file now reports lower-tail gap, required-deceleration ratio (DRR),
and time-to-conflict (TTC) precursors over consecutive same-corridor cruise
pairs: `gap_p05`, `gap_min`, `drr_peak`, `drr_p95`, `ttc_min`, and
`ttc_p05`, together with sample counts and the reference gap/deceleration
constants. These are simulation-based comparative precursors, not regulatory
separation or certification criteria.

**Vertiport measurement scope.** The vertiport model is deliberately
simplified: all of a vertiport's pads share one modeled coordinate, and the
pad count (`pad_count`) — not geometric spacing — is what limits concurrent
use (see [Traffic Model](traffic-model.md#vertiport-pad-model)). Vehicles
legally parked or climbing on separate pads of the same vertiport therefore
register near-zero mutual distances that are an artifact of the shared
coordinate, not proximity events. Every gap/DRR/TTC statistic accordingly
excludes pairs whose members are both inside a derived vertiport terminal
zone — and so do `minimum_observed_separation`,
`separation_violation_count` and their `all_pair_*` twins, which ask the same
one predicate; the excluded exposure is reported as
`terminal_zone_pair_samples` / `terminal_zone_pair_seconds`. Note that the
`cruise` flight mode does not by itself exclude those vehicles: `flight_mode`
classifies vertical speed only, so a vehicle parked on a pad reads `cruise`.
Neither does `queue_speed_threshold`, which is airborne arrival-queue exposure
accounting (both vehicles crawling while waiting for a pad or node slot) and
overlaps the pad case only by accident. The correct safety check inside that region is
pad concurrency: `pad_overcapacity_seconds` (time any vertiport's concurrent
resource holders exceeded its `pad_count`) and
`max_pad_concurrency_excess` — both must be zero in a healthy run. Do not
apply coordinate-distance collision checks to vehicles inside vertiport
terminal zones.

`element_output` records occupancy, reported count/speed, density, entry/exit
flow, queue/pad use, closure status, and closure reason. It is the element-side
history complement to vehicle-side FCD/trip outputs.

`corridor_output` uses `vehicle_count` for instantaneous occupancy. The Editor
analysis pipeline derives `avg_vehicle_count` and `peak_vehicle_count` in
`corridor_metrics.csv` and exposes the same values as
`result:avg_vehicle_count` and `result:peak_vehicle_count` in its OSM overlay.
The former drone-named fields are not part of the current output schema.

When a named operation-strategy file is loaded, runtime snapshots and supporting
outputs carry its `strategy_id`. ACI request snapshots expose the internal
default decision, active ACI override, effective decision, and decision history
separately for runtime inspection.

## Example

`<output>` is a container of attribute-style rows; one `<file>` row per
output kind, and the row's `interval` is in seconds.

```xml
<output>
  <file kind="summary" path="../outputs/preflight/summary.xml" interval="60.0"/>
  <file kind="tripinfo" path="../outputs/preflight/tripinfo.xml"/>
  <file kind="element_output" path="../outputs/preflight/elements.xml" interval="10.0"/>
</output>
```

## Unit Convention

Result-file column names follow the same rule as configuration keys: SI base
units are implicit and carry **no** unit suffix (`time`, `x`, `speed`,
`energy`, `power`, `altitude`, `minimum_observed_separation`). Only a value in
a **non-SI** unit names that unit, spelled out in full — `density_per_km`,
`entry_flow_per_hour`, `queue_pair_seconds_per_cruise_flight_hour`, and the
batch metrics' `*_megajoules`. The per-column unit of every output is
documented in the writer tables in `loft/output/writers.py`.

## Storage Behavior

- Output paths are resolved relative to the selected `simulation_config.xml`
  unless they start with legacy `outputs/` or `output/`.
- Legacy `outputs/...` and `output/...` paths are resolved from the project root.
- Absolute paths are used as-is.
- Disabled outputs are omitted entirely.
- Output files are flushed incrementally during the run.
- The checked-in strategic pre-flight example writes to
  `example/scenarios/default/outputs/preflight/`.

## Batch Metrics

When `loft-sim batch` is launched, each worker writes a per-run
`metrics.json` containing its random seed, workload counts, timing breakdown,
operation-strategy identity, capacity-meter/DCB metrics when active, intervention
count, and fast-time factor. The batch root
writes `summary.json` with all per-run records plus aggregate mean, standard
deviation, minimum, and maximum for numeric metrics.

Per-run activity metrics use the `vehicle` vocabulary:
`peak_active_vehicles_sampled_1hz`, `mean_active_vehicles_sampled_1hz`,
`peak_active_vehicles_step`, `mean_active_vehicles_step`, and
`vehicle_step_updates`.

For timing-focused studies, `--batch-disable-xml-outputs` disables XML writers
inside each replication while preserving JSON metrics:

```bash
loft-sim batch -c example/scenarios/default/config/sim_config_preflight.xml \
  --batch-runs 100 --batch-workers 16 \
  --batch-disable-xml-outputs \
  --batch-output-dir outputs/batch/preflight_100x16_timing
```

## Output Analysis

Analysis/editor tooling can post-process a run into three common files under
`analysis/`:

| File | Purpose |
| --- | --- |
| `results_summary.json` | Paths, run-level summary values, matched corridor count, and batch summary metadata when available |
| `corridor_metrics.csv` | Table with per-corridor average speed, active/all speed, density, vehicle count, power, length, altitude, and source corridor ids |
| `corridor_metrics_layer.osm` | JOSM-loadable overlay with one result way per matched network corridor |

The `.osm` layer carries the same metrics as `result:*` tags and can be loaded
as a network overlay. The CSV and JSON files are fuller table-oriented outputs
for downstream analysis.
