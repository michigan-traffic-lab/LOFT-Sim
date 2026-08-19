---
layout: page
title: Runtime and Viewer
permalink: /simulation/runtime/
---

## Running the Simulator

The standard entry point is:

```bash
loft-sim run
```

The checked-in example uses `example/scenarios/default/config/simulation_config.xml`.
`python run_sim.py` remains a compatibility wrapper for the same command.

The repository also includes a strategic pre-flight example with the current
North Campus medical-priority route setup:

```bash
loft-sim run -c example/scenarios/default/config/sim_config_preflight.xml --visualization vispy
```

Use `--webui` or `--visualization web` to run the same scenario in the browser viewer, or
`--nogui` for reproducible headless output generation. This scenario writes XML
outputs to `example/scenarios/default/outputs/preflight/`.

For independent random-seed replications, use batch mode:

```bash
loft-sim batch -c example/scenarios/default/config/sim_config_preflight.xml \
  --batch-runs 100 --batch-workers 16
```

Batch mode is always headless and writes per-run metrics plus a top-level
`summary.json`. See [Batch Replication](../batch-replication/) for details.

An external real-time controller starts and advances its own session through
ACI; no special XML mode is required. See [ACI Runtime Control](../aci-runtime-control/).

## Execution Modes

| Mode | How to request it | Behavior |
| --- | --- | --- |
| Web UI mode | `--visualization web`, `--webui`, `--gui`, or `runtime.gui=true` | Opens the browser-based simulation viewer (default GUI) |
| Legacy VisPy UI mode | `--visualization vispy` (requires `pip install loft-sim[viz]`) | Opens the Qt/VisPy desktop viewer |
| Headless mode | `--visualization none`, `--nogui`, or `runtime.gui=false` | Runs without a visualization UI |
| Batch replication | `loft-sim batch --batch-runs N --batch-workers W` | Runs independent random seeds in parallel worker processes |

When a UI is enabled by the config and no backend is specified, the browser
web viewer is the default visualization backend. Both UI backends load the
same simulation config, network, demand file, random seed, and optional
`additional_file`, so the route geometry and vehicle dynamics are driven by
the same simulation core.

The compatibility flag `--webui` is equivalent to `--visualization web`.

## Headless Progress

Headless runs print a progress bar by default so long fast-time runs do not look
stalled. Progress is reported from 0 to 100%, followed by either `Complete` or
`Stopped`, and then the generated output-file list.

```bash
loft-sim run -c example/scenarios/default/config/sim_config_preflight.xml --nogui \
  --progress-interval-s 100 \
  --progress-interval-steps 1000
```

Use `--no-progress` to disable periodic progress output. The final completion
or stopped message is still printed.

## Shared Simulation Behavior

The visualization backend changes only the presentation layer. Standard web,
VisPy, and headless runs use the neutral runtime session created by
`loft.runtime.runner`. ACI owns stepping only when an external Python script
starts and advances a session through `aci.start(...)` and
`aci.simulationStep()`. A fixed configuration therefore produces the same
dynamics, trajectory geometry, departure schedule, and vehicle states at the same
simulation clock time across the standard backends. Viewer speed controls
adjust wall-clock playback pacing; they do not alter the underlying dynamics.

## Legacy VisPy Viewer Controls (optional `[viz]` extra)

| Control | Action |
| --- | --- |
| `Space` | Pause or resume |
| `R` | Toggle auto-rotate |
| `1` | Switch to oblique view |
| `2` | Switch to top view |
| `3` | Switch to side view |
| Mouse move | Show ground coordinates |
| Right click near vehicles | Select nearby vehicles |

## Legacy VisPy Panel Controls

| Control | Action |
| --- | --- |
| Pause button | Pause or resume the simulation |
| Playback speed | Adjust playback rate |
| Traffic demand scaling slider | Scale current traffic demand |
| Auto rotate camera | Turn auto-rotation on or off |
| Oblique / Top / Side | Set predefined camera views |

## Web Viewer Sidebar

The web viewer serves the static browser interface and displays live simulator
state. The sidebar contains:

| Section | Contents |
| --- | --- |
| Simulation Clock | Current simulator time from live telemetry |
| HUD — Sim | Play state, playback speed, and the simulator's running vehicle count |
| HUD — Selected | ID, vehicle type, route, corridor, flight state, origin → destination, speed, altitude, accumulated energy, and power draw |
| HUD — Fleet | Fleet energy, flight-state breakdown with tactical holds, and arrived / spawned counters (matching the summary output definitions) |

The web speed control updates playback pacing in the Python runtime. For
example, `100x` targets one hundred simulator seconds per wall
second, subject to local CPU and rendering limits.

The browser page defaults to `http://127.0.0.1:8888/`. If the port is already
occupied, the runtime searches nearby ports and opens the actual local URL.
The viewer is not a public control interface; ACI is the only supported
external real-time control surface.

## Web Viewer Controls

| Control | Action |
| --- | --- |
| Play toggle | Pause or resume the live simulation through telemetry |
| Speed selector | Set the backend playback multiplier |
| Camera selector | Switch between free camera and selected-vehicle follow mode |
| Layer toggles | Show or hide routes, envelopes, buildings, roads, trees, and labels |
| Left click on vehicle | Select or clear a vehicle and update the sidebar details |
| Reset simulation | Reset the browser-side camera/selection state |

![Simulation screenshot]({{ '/figures/simulation_screenshot.png' | relative_url }})

*Simulation viewer showing the airspace scene together with runtime controls and metrics.*

## Network Geometry In The Viewer

The viewer draws the same corridor `path_points` used by the simulation. With
an empty `input.additional_file`, corridors are shown as point-to-point line
segments through the authored OSM nodes in XYZ. Setting `input.additional_file`
to `example/scenarios/default/config/additional.xml` applies the example
`catmull_rom` pass. Supported method names are exactly `catmull_rom`,
`bspline`, `nurbs`, and `chaikin`; the Editor preview uses the same vocabulary
and geometry semantics.

## Computation Benchmark

Reproducibility runs should use the active CLI entry points above, especially
`loft-sim batch` for independent seed replications; the paper case-study
pipeline lives under `experiments/`. Generated timing and result files belong under `outputs/`, which
is ignored by Git.

The paper batch benchmark used the same pre-flight scenario on a Linux
workstation with an AMD Ryzen 9 9950X processor, 16 physical cores, 32 logical
CPUs, and 123.5 GiB of memory. It ran 100 random seeds on 16 worker processes
and completed \(100 \times 3600\) s of simulated time in 549.9 s of wall-clock
time, for an aggregate fast-time throughput of \(654.7\times\).
