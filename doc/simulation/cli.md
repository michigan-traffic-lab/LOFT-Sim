---
layout: page
title: Simulation CLI
permalink: /simulation/cli/
---

## Purpose

`loft-sim` is the stable command-line interface for running the fast-time
simulator, validating configs, printing effective configs, and launching batch
replications. The repository-level `python run_sim.py` entry point remains as a
compatibility wrapper for `loft-sim run`.

## Commands

| Command | Purpose |
| --- | --- |
| `loft-sim run` | Run one configured scenario with the web viewer (default GUI), the legacy VisPy viewer, or headless execution |
| `loft-sim batch` | Run independent random-seed replications in worker processes |
| `loft-sim validate` | Check config parseability, referenced files, numeric fields, and model selections |
| `loft-sim dump-effective-config` | Print the canonical config after built-in defaults are applied |

## Single Run

```bash
loft-sim run -c example/scenarios/default/config/simulation_config.xml --nogui
```

Visualization choices:

```bash
loft-sim run --visualization web    # browser viewer (default GUI)
loft-sim run --visualization none   # headless
loft-sim run --visualization vispy  # legacy desktop viewer, needs loft-sim[viz]
```

`--webui` remains available as a compatibility alias for
`--visualization web`.

## Batch

```bash
loft-sim batch -c example/scenarios/default/config/sim_config_preflight.xml \
  --batch-runs 100 \
  --batch-workers 16 \
  --batch-output-dir outputs/batch/preflight_100x16_operational
```

Batch mode is always headless. Each worker receives a canonical per-run
`simulation_config.xml`, a separate seed, and a `metrics.json` file. The batch
root writes an aggregate `summary.json`.

## Config Validation

```bash
loft-sim validate -c example/scenarios/default/config/simulation_config.xml
```

Validation checks that the XML/JSON can be parsed, referenced input files
exist, key numeric fields are positive, demand configuration can be loaded, and
selected strategic/tactical/contingency models are available.

Use JSON output for automation:

```bash
loft-sim validate -c example/scenarios/default/config/simulation_config.xml --json
```

## Effective Config

```bash
loft-sim dump-effective-config -c example/scenarios/default/config/simulation_config.xml
```

The output is canonical JSON. It includes built-in defaults from
`loft/config/loader.py` and scenario overrides from the selected config, but it
does not include compatibility-only top-level aliases such as `network_file`,
`time_step`, or `drone_speed`.

Write the effective config to a file:

```bash
loft-sim dump-effective-config -c example/scenarios/default/config/simulation_config.xml \
  --output outputs/effective_config.json
```
