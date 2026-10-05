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
`loft/config/loader.py` and scenario overrides from the selected config. Retired
flat top-level keys such as `network_file`, `time_step`, or `drone_speed` are
not aliases: the loader rejects them with a message naming the nested
replacement.

Write the effective config to a file:

```bash
loft-sim dump-effective-config -c example/scenarios/default/config/simulation_config.xml \
  --output outputs/effective_config.json
```
