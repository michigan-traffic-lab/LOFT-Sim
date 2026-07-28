---
layout: page
title: Hello World Run
permalink: /tutorials/hello-world/
---

## Goal

This tutorial runs a complete LOFT-Sim scenario using the checked-in North
Campus files. It is the fastest way to verify that the simulator, runtime
configuration, visualization, and output writers are working. For the full
from-zero scenario-authoring workflow, see [Getting Started](../../getting-started/).

## 1. Install Dependencies

From the repository root:

```bash
pip install -e .
```

## 2. Run The Default Scenario

```bash
loft-sim run
```

By default, `loft-sim run` reads:

```text
example/scenarios/default/config/simulation_config.xml
```

If the configuration enables the viewer, the VisPy interface opens. To run without any visualization:

```bash
loft-sim run --nogui
```

## 3. Run The Browser Viewer

```bash
loft-sim run --webui
```

The browser viewer uses the same simulation core as headless and VisPy runs.
It exposes playback controls and shows run metrics and selected-vehicle details.
`--webui` is equivalent to
`--visualization web`.

## 4. Run The Strategic 4-D Example

The repository includes a strategic pre-flight configuration that builds a
bounded route and departure-time schedule before the simulation clock advances:

```bash
loft-sim run -c example/scenarios/default/config/sim_config_preflight.xml --nogui
```

This example writes XML outputs under:

```text
example/scenarios/default/outputs/preflight/
```

Typical output files include `summary.xml`, `fcd.xml`, `tripinfo.xml`, `corridor_output.xml`, `safety_metrics.xml`, and `preflight_schedule.xml`.

## 5. Run Parallel Batch Replication

```bash
loft-sim batch -c example/scenarios/default/config/sim_config_preflight.xml \
  --batch-runs 8 --batch-workers 4 \
  --batch-output-dir outputs/batch/tutorial_8x4
```

Batch replication runs independent random seeds in parallel worker processes. Each run writes its own `metrics.json`, and the batch root writes `summary.json` with aggregate statistics.
