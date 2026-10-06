---
layout: default
title: End-to-End Workflow
nav_title: End-to-End Workflow
permalink: /airspace-editor/user-guide/end-to-end/
---

# End-to-End Workflow

This walkthrough follows the LOFT-Edit workflow from project creation to a runnable simulation package. Each step lists the UI action to perform.

## 1. Create or Open a Project

1. Run the launcher from the `LOFT-Edit` checkout: `launchers\loft-edit.cmd`
   on Windows, `open launchers/LOFT-Edit.app` on macOS,
   `launchers/loft-edit.sh` on Linux, or `loft-edit-launch` from any terminal
   where the editor's Python environment is active. See
   [Installation]({{ '/installation/' | relative_url }}#launch-loft-edit).
2. Click **New Project** and enter a project name. The project is created
   under `workspace/` in the LOFT-Edit checkout.
3. In **Project Map Mode**, choose **Synthetic blank canvas**, **Real-world OSM background**, or **Ann Arbor sample project**.

![Choose the project map mode]({{ '/figures/editor/launcher-project-mode.webp' | relative_url }})

### The Workflow Checklist

Once the project is open in JOSM, **Workflow Checklist > Workflow Checklist**
opens a window that tracks the steps on this page for the current project:
project setup, geometry, tags and IDs, smoothing, routes, demand, simulation
configuration, validation, and the exported package. Each item is marked from
the project's files; click **Refresh** after a change. Buttons beside the items
run **Auto-Split Corridors**, **Configure Smoothing**, **Smoothing Preview**,
**Add / Edit Demand**, **Write Simulation Config**, **Open Report** and
**Export Package**. The window can stay open while you edit.

## 2. Establish Geographic Context

### Prepare a study-area base map

A real-world project starts from an OpenStreetMap extract (`.osm` file) of the
study area. It is the map context shown under the network in JOSM and in the
browser viewer (buildings, roads and other features); the simulation never
reads it. To get one:

- For a small area, use [openstreetmap.org](https://www.openstreetmap.org/):
  zoom to the area, click **Export**, and save the `.osm` file. The site
  refuses areas that contain too many objects.
- For a larger area, download the data in JOSM (**File > Download data**) and
  save the layer with **File > Save As**, or download it from an Overpass API
  service.

The **Real-world Project Bounds** step below (step 4 of the next list) clips
the copy used by the project to the project bounds.

### Open it in a new project

For a real-world project:

1. Select **Real-world OSM background**.
2. In the file picker, select a background `.osm` file.
3. Click **Open**.
4. In **Real-world Project Bounds**, confirm or edit the bounding box
   (`south,west,north,east`). The design canvas and the copied background
   OSM are clipped to this box.
5. Click **Open Project**.

## 3. Draw the Raw Network

1. In JOSM, select the editable `airspace_network.osm` layer.
2. Use JOSM's **Draw nodes** tool on the left toolbar.
3. Click on the map to place each waypoint.
4. Double-click or press `Esc` to finish the line.
5. Save the layer.

The result is raw JOSM geometry. The next step classifies the ways and nodes as
LOFT-Edit airspace objects.

![Draw waypoint geometry]({{ '/figures/editor/draw-waypoints.webp' | relative_url }})

## 4. Create Corridors and Vertiports

1. Select a raw way and right-click the map.
2. Open **Create from LOFT Preset** and choose **Corridor** or **Vertiport
   Terminal**.
3. Fill or accept the corridor tags in the preset dialog.
4. Click **Apply Preset**.
5. Select each terminal node.
6. Right-click and choose **Create from LOFT Preset > Vertiport**.
7. Save the layer.

You can also apply the same object presets from
**Presets > LOFT-Edit Objects > Airspace** in the top menu.

![Create corridors and vertiports]({{ '/figures/editor/create-corridors.webp' | relative_url }})

## 5. Configure and Preview Smoothing

1. Open **Configuration > Configure Corridor Smoothing**.
2. Select the smoothing method.
3. Enter the smoothing parameters.
4. Click **OK**. LOFT-Edit writes `config/additional.xml` and opens the
   smoothing preview (the **Smoothed Corridor Overlay** layer); with **Enable
   smoothing** unticked it closes the preview instead.
5. Use **Visualization > Smoothing Preview** to close the preview or bring it
   back.
6. Check that the preview layer appears above the editable network layer.

![Configure Corridor Smoothing dialog with smoothing enabled, method catmull_rom, 10 m resolution, tension 0 and centripetal parameterization]({{ '/figures/editor/configure-smoothing-dialog.webp' | relative_url }})

![Open the smoothing preview]({{ '/figures/editor/smoothing-preview.webp' | relative_url }})

## 6. Create Routes

1. Select the corridor ways in travel order: click the first one, then
   Ctrl+click the rest. The members of the relation are the selection, in that
   order.
2. Right-click the selected corridor geometry. Choose **Create Route** for one
   corridor or **Create Route from Selection** for multiple corridors.
3. Enter or keep the generated `route_id`.
4. Click **OK**.
5. Confirm that the new relation appears in the JOSM **Relations** panel, and
   that its members are the corridors you selected, in order.

The same right-click menu also provides **Split at Selected Node** and
**Combine Ways** when the current JOSM selection supports those operations.

![Right-click menu over two selected corridors, with Create Route from Selection highlighted between Create from LOFT Preset and Combine Ways]({{ '/figures/editor/create-route-menu.webp' | relative_url }})

Select the completed relation in the **Relations** panel and confirm that the
highlighted preview follows the intended corridor sequence.

![Preview the selected route relation]({{ '/figures/editor/route-relation-selected.webp' | relative_url }})

## 7. Edit Demand

1. Open the **Demand Panel** from its sidebar button and click **Add**.
2. Choose how the demand flow should declare its path.
3. Click **OD flow (origin/destination)** when LOFT-Sim should resolve a path
   between origin and destination vertiports.
4. Click **Route flow (existing route)** when the flow should follow a route
   relation that already exists.

![Choose OD or route flow]({{ '/figures/editor/add-flow-dialog.png' | relative_url }})

For a route flow, select the route, choose the arrival model and source, and
enter its value. LOFT-Edit fills in the route list, supported choices, and
common defaults. Leave these values unchanged unless the scenario
needs an override; a blank Flow ID is generated automatically. Click **Save
Demand** when the row is ready.

![Edit route flow parameters]({{ '/figures/editor/edit-flow-panel.png' | relative_url }})

## 8. Write Simulation Config

This step needs at least one saved demand flow. Until then the action reports
`Add demand flows first; no OD or route flows were found.` and does not open
its dialog.

1. Open **Configuration > Write Simulation Config**.
2. Select the **Strategic layer**: **None**, **4D volume**, **4D volume
   optimized**, **Capacity-limited departure**, **Element-centric DCB**, or
   **Element-centric DCB optimized**.
3. Enter simulation duration.
4. Enter random seed.
5. Select the output sections to write.
6. Set output intervals.
7. Click **OK**.

![Write the simulation config]({{ '/figures/editor/write-simulation-config-dialog.png' | relative_url }})

## 9. Validate

1. Open **Validation > Validate**. It checks the whole project, whichever
   layer is active.
2. Read the airspace findings in JOSM's **Validation Results** window.
3. Select a finding and click **Fix** when the button is enabled. LOFT-Edit
   applies the supported repair through JOSM, so it remains undoable.
4. Run validation again, or click **Open Report** for the full scenario-wide
   HTML report. Findings that need design judgement must still be corrected
   manually.
5. Run JOSM's own validator as well (`Shift+V`), once with the airspace
   layer active and once with the infrastructure layer active: a few LOFT tag
   rules are checked only there (see
   [Validation]({{ '/airspace-editor/user-guide/validate/' | relative_url }}#rules-only-the-josm-validator-checks)).

![The top Validation menu open, showing Validate and Open Validation Report]({{ '/figures/editor/validation-menu.webp' | relative_url }})

![Open the validation report]({{ '/figures/editor/validation-report.webp' | relative_url }})

## 10. Export the Simulation Package

1. Open **Configuration > Export Package**.
2. In **Choose Where to Place the Export Package**, select a parent folder and
   click **Place Package Here**. The chooser starts in the project's `export/`
   folder.
3. The package is created as `<parent>/<project-name>/`. If
   `config/simulation_config.xml` does not exist yet, it is written first.
4. Open the package folder and check that it contains `network/`, `config/`,
   `export/sim_outputs/`, and `package_manifest.json`.

## 11. Run LOFT-Sim

LOFT-Sim has no project picker; it runs from the command line against the
exported `simulation_config.xml`.

1. Open a terminal in the LOFT-Sim repository root with its environment active.
2. Validate the package:
   `loft-sim validate -c <package>/config/simulation_config.xml`.
3. Run it: `loft-sim run -c <package>/config/simulation_config.xml --gui`
   opens the browser viewer. Without `--gui` the run is headless, because
   the editor writes `gui=false` into the `simulation_config.xml` it
   generates.
4. Outputs are written to the output paths in the config
   (`export/sim_outputs/` inside the package).

![Run the exported scenario in LOFT-Sim]({{ '/figures/editor/run-simulation.webp' | relative_url }})

## Next Steps

- [Output Files]({{ '/simulation/output-files/' | relative_url }}) describes
  each file written to `export/sim_outputs/`.
- [Batch Replication]({{ '/simulation/batch-replication/' | relative_url }})
  runs the package with several random seeds, for example
  `loft-sim batch -c <package>/config/simulation_config.xml --batch-runs 4 --batch-workers 2`.
- The [ACI Runtime Control tutorial]({{ '/tutorials/aci-runtime-control/' | relative_url }})
  controls a running simulation from Python. Start the package with
  `aci.start(config_file="<package>/config/simulation_config.xml", gui=False)`.
