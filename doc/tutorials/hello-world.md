---
layout: page
title: Hello World Run
permalink: /tutorials/hello-world/
---

## Goal

This tutorial runs a complete LOFT-Sim scenario using the checked-in North
Campus files. It is the fastest way to verify that the simulator, runtime
configuration, visualization, and output writers are working. For the full
from-zero scenario-creation workflow, see [Getting Started]({{ '/getting-started/' | relative_url }}).

## 1. Install Dependencies

From the repository root:

```bash
pip install -e .
```

## 2. Run The Default Scenario

```bash
loft-sim run
```

By default, `loft-sim run` executes the flagship `sample_demo` scenario:

```text
example/scenarios/sample_demo/config/simulation_config.xml
```

`example/scenarios/default/` is the recommended-defaults showcase that the
remaining steps use; pass its configs explicitly with `-c`.

If the configuration enables the viewer, the browser web viewer opens. To run
without any visualization:

```bash
loft-sim run --nogui
```

## 3. The Browser Viewer

The browser viewer is the default GUI, so `loft-sim run` (or explicitly
`loft-sim run --visualization web`) serves it locally and opens a browser
tab. It exposes playback controls and shows run metrics and selected-vehicle
details.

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
