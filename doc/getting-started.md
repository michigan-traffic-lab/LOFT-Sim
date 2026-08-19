---
layout: page
title: Getting Started
permalink: /getting-started/
---

Build a scenario in the Airspace Network Editor, move it into the simulation
repository, and run it with the LOFT-Sim fast-time simulator.

## Workflow Overview

This guide walks through a complete LOFT-Sim workflow, starting from a blank
airspace design and ending with a running fast-time simulation in the browser.
The workflow uses two repositories:

| Repository | Role |
| --- | --- |
| `LOFT-Sim-Airspace-Editor` | JOSM-based editor for airspace element authoring, schema-based static-attribute completion, geometry smoothing, validation and diagnostics, scenario configuration, and package export |
| `LOFT-Sim` simulation repository | Python fast-time simulator that runs the generated scenario with VisPy, Web UI, headless, or batch execution |

The Editor prepares scenario inputs. The simulator consumes those inputs. Keep
that boundary in mind: network drawing, schema-based static-attribute editing,
validation and diagnostics, demand writing, and
config writing happen in the Editor; simulation execution happens with
`loft-sim` from this simulation repository.

<figure>
  <img src="{{ '/figures/airspace-ide/network-editor-workflow.svg' | relative_url }}" alt="Airspace Network Editor workflow from base map to separate strategy and simulation-ready package">
  <figcaption>The Editor workflow starts from a base map and study area, authors airspace elements, completes static network attributes, conditions geometry, runs validation and diagnostics, and writes scenario configuration. Operating rules are maintained in the scenario's separate operation-strategy file.</figcaption>
</figure>

## 1. Install The Simulation Repository

From the simulation repository root:

```bash
pip install -e .
```

This installs the `loft-sim` command and the runtime dependencies: `numpy`,
`networkx`, `shapely`, plus `fastapi`, `uvicorn`, and `websockets` for the
default browser web viewer. The legacy VisPy desktop viewer needs the
optional extra `pip install -e .[viz]`.

You can verify the checked-in default scenario before building your own:

```bash
loft-sim validate -c example/scenarios/default/config/simulation_config.xml
loft-sim run -c example/scenarios/default/config/simulation_config.xml --nogui
```

For the browser viewer, use:

```bash
loft-sim run -c example/scenarios/default/config/simulation_config.xml --webui
```

The first web run may need to download the pinned Web UI build. To prepare the
assets explicitly:

```bash
loft-sim ui fetch
loft-sim ui status
```

## 2. Install And Launch The Airspace Network Editor

Install the Editor dependencies from the `LOFT-Sim-Airspace-Editor` repository:

```bash
python -m pip install -r requirements.txt
```

The Editor also needs a local JOSM installation and Java/OpenJDK 17 or newer.
On Windows, the launcher chooses the Python interpreter in this order:
`LOFT_AIRSPACE_PYTHON`, `runtime/python_environment.json`, `.venv`, common
Conda locations, then `python` or `py` on `PATH`.

If you want to pin a specific Python environment for the Editor, set:

```powershell
$env:LOFT_AIRSPACE_PYTHON = "C:\Users\you\anaconda3\envs\uamsim\python.exe"
```

Launch the Editor:

| Platform | Launcher |
| --- | --- |
| Windows | Double-click `launch_airspace_ide_windows.cmd` |
| macOS | Open `LOFT-Sim Airspace Network Editor.app` |
| Cross-platform terminal | `python launch_airspace_ide.py` |

The launcher opens JOSM with the LOFT-Sim plugin, presets, map style,
validator, and the default sample scenario.

<figure>
  <img src="{{ '/figures/getting-started/02-default-editor-network.png' | relative_url }}" alt="Default Airspace Network Editor view in JOSM">
  <figcaption>The Editor opens in JOSM with the LOFT-Sim menu, styled corridors, vertiport icons, direction arrows, and the right-side layer/tag panels.</figcaption>
</figure>

## 3. Export A Background OSM Region

Before building a new airspace network, export the OpenStreetMap region that
covers your study area. On the OpenStreetMap website, use **Export** and choose
the bounding box for the future airspace network.

<figure>
  <img src="{{ '/figures/getting-started/01-osm-export.png' | relative_url }}" alt="OpenStreetMap export bounding box">
  <figcaption>The exported OSM file supplies the map extent and optional context such as roads, buildings, and trees.</figcaption>
</figure>

The exported buildings and roads do not define the airspace network by
themselves. They are background context for editing and visualization. The
important information for the new scenario is the geographic coverage: the
longitude/latitude range and any context objects you want visible in the
viewer.

## 4. Create A Blank Scenario

In JOSM, open:

```text
LOFT-Sim Airspace -> Open Control Panel
```

The control panel lets you select a scenario folder, check the Python
environment, install Editor dependencies, create a new scenario, write scenario
files, and open the JOSM editor.

<figure>
  <img src="{{ '/figures/getting-started/03-editor-control-panel.png' | relative_url }}" alt="Airspace Network Editor control panel">
  <figcaption>Use the control panel to create or select a scenario workspace and then open it in Airspace JOSM.</figcaption>
</figure>

To start from zero:

1. Click **New Blank Scenario**.
2. Choose the new scenario workspace location.
3. Select the OSM file exported from OpenStreetMap as the background/context
   file.
4. Click **Open Airspace JOSM**.

A scenario workspace uses this layout:

```text
scenario_name/
  network/
    airspace_network.osm
    airspace_network_enriched.osm
    ann_arbor_north_campus.osm
  config/
    demand_config.xml
    operation_strategy.xml
    additional.xml
    simulation_config.xml
  export/
```

The exact background OSM filename may differ for your region. The simulator
uses `simulation_config.xml` to find the files.

## 5. Draw The Airspace Network

In the blank `airspace_network.osm` layer, build the airspace graph with normal
JOSM editing tools:

1. Create nodes for vertiports, contingency landing sites, intersections,
   diverging points, and route waypoints. A contingency landing site may remain
   standalone at this stage.
2. Drag between nodes to form directed corridor ways.
3. Tag each airspace node with at least `node_type` and `altitude`.
4. Tag each corridor way so the simulator ingests it: either of `way_type` or
   `corridor_id` marks the way as an airspace corridor (`way_type` defaults
   to `corridor`).
5. Save the layer before running backend actions.

Use the `Presets -> LOFT Airspace` forms or the right-side
**Tags/Memberships** panel. At this stage, the network can be rough: the next
step will add the required static network tags used by the simulator.

<figure>
  <img src="{{ '/figures/getting-started/04-blank-airspace-network-authoring.png' | relative_url }}" alt="Blank airspace network authoring in JOSM">
  <figcaption>A basic airspace skeleton drawn on top of the exported OSM context. The red ways are user-authored corridor geometry before schema-based attribute completion.</figcaption>
</figure>

## 6. Run Schema-Based Attribute Completion

Run:

```text
LOFT-Sim Airspace -> Network Editing -> Schema-Based Attribute Completion
```

Schema-based attribute completion converts the raw JOSM skeleton into an
airspace network with the tags required by LOFT-Sim. It writes or updates
`airspace_network_enriched.osm`, fills system-required tags and schema-defined
default values, preserves values you already authored, and assigns visible
semantic ID values (`node_id` / `corridor_id` / `route_id`) where they are
missing. It also automatically splits corridors at interior topology
boundaries. The first segment retains its `corridor_id`; every later segment
receives a new globally unique ID and becomes an independent corridor. No
separate split/materialization action is required.

Generated IDs use domain names such as `node_001`, `vertiport_001`,
`corridor_001`, and `route_001`; raw OSM/JOSM structural IDs are never exposed
as public IDs. Vertiports remain nodes and use `node_id`.

After completion, corridors and nodes receive LOFT-Sim styling, icons,
direction arrows, and the current static-network tag set. If an older network
still shows headway, queue, reservation, sequencing, or contingency tags, treat
them as migration inputs rather than fields to copy into a new network. Run the
one-time `scripts/migrate_legacy_network.py` converter from the Simulation
repository to materialize missing 3-D waypoint altitudes, extract supported
operation-rule values, remove obsolete tags, and safely rewrite referenced
demand/operation-strategy IDs before loading the map. Existing strategy content
is merged rather than overwritten; split-corridor overrides are cloned into
independent entries.

Every OSM node referenced by a corridor must carry an explicit altitude. Draw
climb, level, and descent geometry directly in this 3-D waypoint path; the
Simulator will not add endpoint vertical legs or infer them from Vertiport
topology.

## 7. Edit Static Attributes And Define The Strategy

| Object | Important fields to review |
| --- | --- |
| Nodes | `node_id`, `node_type`, `altitude` (m), `pad_count` (count) |
| Corridors | `corridor_id`, `way_type`, `nominal_speed` (m/s), `geofencing_buffer` (m), `vehicle_access` |

Use readable `node_id` / `route_id` values for vertiports and routes because demand files
and simulation outputs refer to these semantic IDs. A demand flow REFERENCES them
by the type it points at rather than by the `_id` name that defines them, so a
route relation carries `route_id="r0"` and the flow following it says
`route="r0"`. Review the completed
attribute list for each airspace element and edit values so corridors,
vertiports and controlled nodes carry the intended operating
structure and stable baseline assumptions for this scenario.

Define rules that may change between experiments in
`config/operation_strategy.xml`, not as OSM tags. This includes following models,
`min_headway`, `queue_gap`, `reservation_buffer`, node sequencing/timing,
strategic admission or DCB, and contingency thresholds. Use class defaults for
common behavior and `element_overrides` for exceptions identified by
`element_id` (the element's semantic `node_id` or `corridor_id`). See
[Operation Strategy Configuration](../configuration/operation-strategy/)
for a complete example.

## 8. Network Refinement And Validation

This step groups the Editor actions used to refine and validate a drafted
network before demand and simulation configuration. It covers topology
materialization, geometry smoothing and preview, validation and diagnostics,
and route relation creation. The main tools are under:

```text
LOFT-Sim Airspace -> Network Editing
```

<figure>
  <img src="{{ '/figures/getting-started/06-network-editing-menu.png' | relative_url }}" alt="Network editing menu and route relation in JOSM">
  <figcaption>Enrich has already materialized required corridor splits; the remaining Network Editing actions smooth geometry, run validation and diagnostics, and create route relations from selected corridor ways.</figcaption>
</figure>

Use the tools in this order when they apply. Required corridor splits were
already materialized by Enrich in step 6; the simulator loader deliberately
does not perform topology rewrites.

1. **Configure Corridor Smoothing** writes smoothing settings to
   `config/additional.xml`. The raw JOSM geometry is waypoint-to-waypoint and
   therefore piecewise linear; smoothing conditions drafted corridor polylines
   into smoother centerline geometry for a more realistic operating concept.
   Select exactly one shared method name: `catmull_rom`, `bspline`, `nurbs`, or
   `chaikin`.
2. **Open Smoothing Preview Layer** opens a non-editable preview layer so you
   can compare raw geometry with the smoothed path before running the
   simulation.
3. **Validation and Diagnostics** runs checks on the saved
   airspace network. Simulation-readiness checks catch missing required tags,
   invalid values, duplicate or blank semantic IDs, route/connectivity issues,
   and loader-level errors. Design diagnostics flag review items such as sharp
   turns, unusual speed/headway settings, limited buffers, weak connectivity, or
   other values outside the recommended modeling range.
4. **Open Validation Report** opens a browser-readable report with the latest
   validation results.
5. **Create Route from Selected Corridors** creates a route relation from an
   ordered chain of corridor ways. Select multiple corridor ways with
   Ctrl-click, run the action, enter a route ID, and confirm. Route demand can
   later refer to this route ID directly.

Run validation and diagnostics after major edits and before writing
demand/config files.

## 9. Write Demand

After the network has completed attributes and passed validation diagnostics,
write the demand file:

```text
LOFT-Sim Airspace -> Scenario Preparation -> Write Demand
```

<figure>
  <img src="{{ '/figures/getting-started/07-write-demand-entry.png' | relative_url }}" alt="Write Demand mode selector in the Airspace Network Editor">
  <figcaption>The Editor can write OD demand or route demand. OD demand lets the simulator choose routes; route demand follows route relations you created in JOSM.</figcaption>
</figure>

There are two common demand modes:

| Mode | Use when | Behavior |
| --- | --- | --- |
| OD demand | You want to specify origin, destination, and arrival rate | The simulator routes each flight between the selected vertiports, normally by shortest path |
| Route demand | You already created route relations in JOSM | Flights follow the selected route's corridor sequence exactly |

For OD demand, fill one row per demand stream. Choose an origin vertiport, a
destination vertiport, an arrival model/source/value, optional time window,
vehicle type, priority class, rank, routing behavior, and optional route
distribution. Each row is written as one `<flow>` record in the demand file's
single `<flows>` list; see
[Demand Configuration]({{ '/configuration/demand-config/' | relative_url }}).

<figure>
  <img src="{{ '/figures/getting-started/08-route-demand-dialog.png' | relative_url }}" alt="OD demand matrix dialog">
  <figcaption>A demand matrix with two uniform OD streams between <code>mair</code> and <code>michigan_medicine</code>. The same dialog can be extended with more rows or route distribution settings.</figcaption>
</figure>

Click **Write Demand** to save `config/demand_config.xml`.

## 10. Write Simulation Config

Next, write the simulation configuration:

```text
LOFT-Sim Airspace -> Scenario Preparation -> Write Simulation Config
```

<figure>
  <img src="{{ '/figures/getting-started/09-write-simulation-config.png' | relative_url }}" alt="Write Simulation Config dialog">
  <figcaption>The config dialog selects demand/planning mode, simulation duration, random seed, output files, and output intervals.</figcaption>
</figure>

In the dialog:

1. Choose a demand/planning mode, such as **Poisson demand** for a first run.
2. Set the simulation duration and optional step interval.
3. Set the random seed for reproducibility.
4. Enable the output files you want to inspect later, such as `summary`,
   `fcd`, `tripinfo`, `corridor_output`, and `safety_metrics`.
5. Click **OK**.

The Editor writes `config/simulation_config.xml` with the network, demand,
referenced `operation_strategy.xml`, optional background OSM, optional
`additional.xml`, and output paths. **Write Simulation Config** and its
`write-sim-config` CLI equivalent preserve the existing strategy reference; a new
Editor-managed scenario references the default strategy created by
`init-scenario`:

```xml
<operation_strategy_file>operation_strategy.xml</operation_strategy_file>
```

An intentionally empty value is valid. It means no strategic operation model,
Newell corridor/terminal following, FCFS controlled-junction sequencing, and
disabled network-level contingency operation.

## 11. Move The Scenario To The Simulation Repository

When the scenario is ready, copy the full scenario folder out of the Editor
workspace and into the simulation repository under `example/scenarios/`, using
your own scenario's name. For example, on Windows PowerShell:

```powershell
Copy-Item -Recurse -Force `
  <editor-repo>\workspace\my_scenario `
  <simulator-repo>\example\scenarios\my_scenario
```

Give it a name of your own. The scenarios `example/scenarios/` already ships
(see [Scenarios](#scenarios-shipped-with-the-simulator) below) are not copy
targets.

The copied scenario should contain at least:

```text
example/scenarios/my_scenario/
  network/
    airspace_network.osm
    airspace_network_enriched.osm
  config/
    demand_config.xml
    operation_strategy.xml
    additional.xml
    simulation_config.xml
```

A background OSM extract is optional. It is display data for the viewers, not
a simulation input, so `background_osm_file` may point anywhere or be omitted
entirely; the bundled scenarios share
[`example/basemap/ann_arbor_north_campus.osm`](https://github.com/michigan-traffic-lab/LOFT-Sim/tree/main/example/basemap)
rather than each carrying a 14 MB copy.

If you use **Scenario Preparation -> Export Package** instead, copy the exported
package folder into the simulation repository and run the `simulation_config.xml`
inside that package. The key rule is that the paths written in
`simulation_config.xml` must still resolve after copying.
The package exporter copies the referenced operation-strategy file into
`config/` and preserves its `operation_strategy_file` reference. Confirm the
reference as part of final package validation, especially when importing an
older Editor workspace.

## 12. Validate And Run The Scenario

From the simulation repository root, validate the copied config:

```bash
loft-sim validate -c example/scenarios/my_scenario/config/simulation_config.xml
```

Run the scenario in the browser viewer:

```bash
loft-sim run -c example/scenarios/my_scenario/config/simulation_config.xml --webui
```

<figure>
  <img src="{{ '/figures/getting-started/10-web-simulation-run.png' | relative_url }}" alt="LOFT-Sim Web UI running the generated scenario">
  <figcaption>The Web UI renders the generated airspace, background OSM context, buildings, roads, route envelopes, live telemetry, and simulation controls.</figcaption>
</figure>

For a reproducible output-only run, use headless mode:

```bash
loft-sim run -c example/scenarios/my_scenario/config/simulation_config.xml --nogui
```

Headless runs print progress and then list generated output files.

## Scenarios Shipped With The Simulator

`example/scenarios/` contains the maintained scenarios. Anything else under
`example/` is a tutorial (a case config or an ACI script), not a scenario.

| Scenario | Status | Use it for |
| --- | --- | --- |
| `example/scenarios/default/` | Evolving | The recommended-defaults showcase. Start here, copy it, change it. It tracks current best-practice settings, so its numbers move when the defaults move. |
| `example/scenarios/case_study/` | Evolving | The paper's case study — its network, demand and operation strategy — run by the corrected simulator, so its numbers differ from the published ones. To reproduce those, use the `archive/paper-reproduction` branch. |
| `example/scenarios/sample_demo/` | Evolving | The editor's flagship export: CNS infrastructure layer, contingency landing sites, all built-in UAV profiles, medical-priority flows. The most feature-complete input set. |
| `example/scenarios/m_air/` | Early | Long-corridor regional network (Ann Arbor → Willow Run → Dearborn → Detroit). Runs headless; inputs still being completed in the editor. |

Both are fingerprinted by `tests/golden/`, so an unintended change to either
fails the test suite.

The two share one background map,
[`example/basemap/ann_arbor_north_campus.osm`](https://github.com/michigan-traffic-lab/LOFT-Sim/tree/main/example/basemap).
It is viewer decoration only and is not read by the simulation.

## Quick Command Reference

| Task | Command |
| --- | --- |
| Run default scenario with the web viewer | `loft-sim run` |
| Run default scenario with the legacy VisPy viewer | `loft-sim run --visualization vispy` |
| Run default scenario headless | `loft-sim run --nogui` |
| Validate a config | `loft-sim validate -c example/scenarios/default/config/simulation_config.xml` |
| Print effective config | `loft-sim dump-effective-config -c example/scenarios/default/config/simulation_config.xml` |
| Run batch replications | `loft-sim batch -c example/scenarios/default/config/sim_config_preflight.xml --batch-runs 100 --batch-workers 16` |

## Batch Replication

Batch mode runs independent headless replications with different random seeds.
Use it for statistical analysis, sensitivity studies, and strategy comparisons:

```bash
loft-sim batch -c example/scenarios/default/config/sim_config_preflight.xml \
  --batch-runs 100 --batch-workers 16 \
  --batch-output-dir outputs/batch/preflight_100x16_operational
```

Each run gets a separate seed, writes per-run `metrics.json`, and the batch
root writes `summary.json` with aggregate means, standard deviations, min/max
values, and effective aggregate fast-time throughput.

## Configuration And Data Files

| File | Purpose |
| --- | --- |
| `network/airspace_network.osm` | JOSM-authored airspace skeleton |
| `network/airspace_network_enriched.osm` | Simulation-ready static network after schema-based attribute completion and baseline-attribute editing |
| `network/*.osm` background file | Optional OSM context for buildings, roads, trees, and viewer map extent |
| `network/infrastructure.osm` | Optional CNS infrastructure layer: one node per site, position and device parameters together |
| `config/demand_config.xml` | Demand flows (OD flows and route flows) |
| `config/operation_strategy.xml` | Strategic, tactical, and contingency modules plus class/element rule overrides |
| `config/simulation_config.xml` | Main runtime, model, input, visualization, and output settings |
| `config/additional.xml` | Optional post-load network processing (smoothing) and the measured `corridor_overrides` table |
| `export/` or configured output directory | Generated simulation outputs |

## Troubleshooting

- Run commands from the simulation repository root so relative paths resolve.
- If validation reports a missing file, open `simulation_config.xml` and check
  the paths under `<input>`.
- If a class or `element_id` strategy override has no effect, inspect the run's
  binding warning; full network matching occurs when a session is constructed,
  not during the lightweight config-only validation command.
- If the Web UI does not open on the first run, run `loft-sim ui fetch` and try
  again.
- If no flights appear, check that `demand_config.xml` contains `<flow>` records
  with positive arrival rates, valid time windows, and reachable
  origins/destinations.
- If a route flow fails, confirm the route relation contains consecutive
  directed corridor ways and starts/ends at vertiports.
- If smoothing should appear in the viewer, confirm
  `<input><additional_file>config/additional.xml</additional_file>` points to
  the smoothing file after copying the scenario.

## See Also

- [Airspace Network Editor](../airspace-network/)
- [Simulation Overview](../simulation/)
- [Simulation CLI](../simulation/cli/)
- [Runtime and Viewer](../simulation/runtime/)
- [ACI Runtime Control](../simulation/aci-runtime-control/)
- [Batch Replication](../simulation/batch-replication/)
