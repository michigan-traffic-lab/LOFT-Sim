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
| `loft-sim run` | Run one configured scenario with the web viewer (default GUI) or headless |
| `loft-sim batch` | Run independent random-seed replications in worker processes |
| `loft-sim validate` | Check config parseability, referenced files, numeric fields, and model selections |
| `loft-sim dump-effective-config` | Print the canonical config after built-in defaults are applied |
| `loft-sim ui fetch\|status\|clear` | Download the pinned browser-viewer build (`--version`, `--force`), show the installed location and version, or remove the downloaded assets |
| `loft-sim ui build` | Build the browser viewer from `ui/` of a source checkout with Node.js 20.19+ or 22.12+ (`--install`, `--source DIR` for another `ui/` folder, `--skip-npm-ci`) |

## Single Run

```bash
loft-sim run -c example/scenarios/default/config/simulation_config.xml --nogui
```

Visualization choices:

```bash
loft-sim run --visualization web    # browser viewer (default GUI)
loft-sim run --visualization none   # headless
```

`--webui` remains available as a compatibility alias for
`--visualization web`.

### `loft-sim run` options

| Option | Default | Effect |
| --- | --- | --- |
| `-c`, `--config FILE` | `example/scenarios/sample_demo/config/simulation_config.xml` | Simulation configuration to run |
| `--visualization web\|none\|vispy` | `web` when `runtime.gui` is true, else `none` | Viewer backend; `vispy` is the legacy desktop viewer and needs the `viz` extra. `--interface` is an alias |
| `--gui` / `--nogui` | from `runtime.gui` | Force the browser viewer on or off, whatever the configuration says |
| `--webui` | | Alias for `--visualization web` |
| `--webui-host HOST` | `127.0.0.1` | Address the viewer and telemetry server bind to |
| `--webui-port PORT` | `8888` | Port of the viewer; if it is taken, a free port above it is used |
| `--ws-path PATH` | `/ws` | Path of the telemetry websocket |
| `--no-browser` | | Serve the viewer without opening a browser tab |
| `--progress-interval-s S` | `100` | Headless progress interval in simulated seconds |
| `--progress-interval-steps N` | `1000` | Headless progress interval in simulation steps |
| `--no-progress` | | Print only the first and last progress lines |
| `--batch` and the `--batch-*` options | | Run a batch instead; the same as `loft-sim batch` (see [Batch Replication](../batch-replication/#arguments)) |

## Browser Viewer Files

The web viewer's built files are downloaded once from the pinned release and
cached; `loft-sim ui` manages them:

```bash
loft-sim ui fetch     # download the pinned build ahead of time
loft-sim ui status    # pinned version, installed version and location
loft-sim ui clear     # remove the managed install
```

In a source checkout with Node.js 20.19+ or 22.12+ (Node 22 LTS recommended),
`loft-sim ui build` builds the viewer from `ui/` instead:

```bash
loft-sim ui build             # npm ci and npm run build in ui/, prints ui/dist
loft-sim ui build --install   # also serve this build in place of the pinned release
```

Setting the `LOFT_UI_DIR` environment variable to a folder that contains a
built viewer (`index.html`) makes every run serve that folder. See
[Runtime and Viewer](../runtime/#web-viewer-files) for the resolution order,
offline use and the build options.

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
selected strategic/tactical/contingency models are available. It does not
load the network, so a network the loader rejects is reported only when a run
starts. It also warns about a recognized optional input file that sits next to
the configuration but is not referenced by it, and so is never read.

Use JSON output for automation:

```bash
loft-sim validate -c example/scenarios/default/config/simulation_config.xml --json
```

## Effective Config

```bash
loft-sim dump-effective-config -c example/scenarios/default/config/simulation_config.xml
```

The output is canonical JSON. It includes built-in defaults from
`loft/config/loader.py` and scenario overrides from the selected config. Retired
flat top-level keys such as `network_file`, `time_step`, or `drone_speed` are
not aliases: the loader rejects them as retired keys and points to the nested
schema, where they are `input.network_file`, `time.step` and
`vehicle.cruise_speed`.

Write the effective config to a file:

```bash
loft-sim dump-effective-config -c example/scenarios/default/config/simulation_config.xml \
  --output outputs/effective_config.json
```

## Errors

`loft-sim run`, `loft-sim batch` and `loft-sim dump-effective-config` report
a configuration they reject in one line on stderr and exit with status 1:

```text
loft-sim run: error: Retired simulation configuration key(s): network_file. Use the canonical nested configuration schema. (set LOFT_DEBUG=1 for a traceback)
```

For `run` and `dump-effective-config` this covers every `ValueError` raised
while the configuration is loaded and the session is built: a retired or
unknown key, a value out of range, a malformed `<vType>` row. `batch` checks
`simulation_config.xml` itself the same way before any run starts; a problem
that only shows up when a run builds its session, such as a malformed
`<vType>` row in the demand file, comes back from that run with its full
traceback. Building the session also runs code that does not
read input, such as the 4D or DCB preflight schedule, so a defect there would
be reported the same way. To see where an error comes from, set the
`LOFT_DEBUG` environment variable to `1`; the error is then raised with its
full Python traceback instead of the one line:

```bash
LOFT_DEBUG=1 loft-sim run -c my_scenario/config/simulation_config.xml --nogui
```

In PowerShell, run `$env:LOFT_DEBUG = "1"` first. A missing configuration or
input file is reported the same way, without the hint (for example
`loft-sim: error: Network file not found: ...`), and `LOFT_DEBUG=1` gives its
traceback too. An error raised once the simulation is running always prints
its traceback.
