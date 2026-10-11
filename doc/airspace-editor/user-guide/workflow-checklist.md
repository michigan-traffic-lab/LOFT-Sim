---
layout: default
title: Workflow Checklist
permalink: /airspace-editor/user-guide/workflow-checklist/
---

# Workflow Checklist

The **Workflow Checklist** menu tracks the
[End-to-End Workflow]({{ '/airspace-editor/user-guide/end-to-end/' | relative_url }})
for the open project. Choose **Workflow Checklist > Workflow Checklist** to
open its window. The window does not block the editor, so it can stay open
while you work.

## Read the Checklist

The line under the **Airspace Network Workflow** heading names the project,
counts its vertiports, corridors and routes, and says whether demand exists. Below it, nine numbered
sections each list one or more items with a mark:

| Mark | Meaning |
| --- | --- |
| ✓ | The item is done. |
| ○ | The item is not done yet. |
| - | An optional item that is not done; the workflow can continue without it. |

The marks are read from the project when the window opens. Click **Refresh**
after a change to read them again, and **Close** to close the window.

The project is the folder of the open `airspace_network.osm` layer. The
geometry, tag and route items count the objects of the **active** layer, so
make `airspace_network.osm` the active layer before you click **Refresh**.

## What Each Section Checks

| Section | Item is done when | Buttons |
| --- | --- | --- |
| 1. Project Setup | The network layer is open from a file inside a project's `network/` folder, and the project has `scenario.json` and `config/additional.xml`. | - |
| 2. Geometry | The layer has at least one vertiport node and at least one corridor. | - |
| 3. Tags / Attributes | No airspace node, corridor or route is missing its `node_id`, `corridor_id` or `route_id`; no node tagged `airspace=yes` is missing `node_type`; and no corridor still needs splitting at an interior node it shares with another corridor or at an intersection, diverging point, vertiport or contingency landing site inside it. | **Auto-Split Corridors** |
| 4. Smoothing | A smoothing preview (`export/smoothing/smoothing_preview.osm`) or a smoothed network (`network/airspace_network_smoothed.osm`) exists. | **Configure Smoothing**, **Smoothing Preview** |
| 5. Routes | Optional: at least one route relation exists. A project with OD flows only can skip it. The section also repeats how to create a route. | - |
| 6. Demand | `config/demand_config.xml` holds at least one OD or route flow. | **Add / Edit Demand** |
| 7. Simulation Config | `config/simulation_config.xml` exists, its `demand_file` input names `demand_config.xml`, and the demand has flows. Otherwise the item says which of these is missing. | **Write Simulation Config** |
| 8. Validation | Optional: the validation report `export/validation/validation_report.html` exists. **Validate** writes it. | **Open Report** |
| 9. Simulation Package | A `package_manifest.json` exists: from the last **Export Package** of this session, or else in `export/package/` or the newest package folder under `export/`. | **Export Package** |

## The Step Buttons

Each button runs the same action as the menu entry or sidebar button of the
same step:

| Button | Same as | Page |
| --- | --- | --- |
| **Auto-Split Corridors** | The **Auto-Split Corridors** sidebar button | [Drawing]({{ '/airspace-editor/user-guide/draw-network/' | relative_url }}) |
| **Configure Smoothing** | **Configuration > Configure Corridor Smoothing** | [Smoothing]({{ '/airspace-editor/configuration/smoothing/' | relative_url }}) |
| **Smoothing Preview** | **Visualization > Smoothing Preview** | [Visualization]({{ '/airspace-editor/visualization/' | relative_url }}) |
| **Add / Edit Demand** | **Add** in the Demand Panel | [Demand Panel]({{ '/airspace-editor/user-guide/edit-demand/' | relative_url }}) |
| **Write Simulation Config** | **Configuration > Write Simulation Config** | [Simulation Configuration]({{ '/airspace-editor/configuration/simulation-config/' | relative_url }}) |
| **Open Report** | **Validation > Open Validation Report** | [Validation]({{ '/airspace-editor/user-guide/validate/' | relative_url }}) |
| **Export Package** | **Configuration > Export Package** | [Export Package]({{ '/airspace-editor/user-guide/export-package/' | relative_url }}) |

The checklist does not change marks by itself after a button finishes; click
**Refresh** to see the new state.
