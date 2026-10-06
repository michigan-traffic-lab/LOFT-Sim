---
layout: default
title: Project Structure
permalink: /airspace-editor/reference/project-structure/
---

# Project Structure

A project folder must contain `scenario.json` and
`network/airspace_network.osm`. New projects also receive the current config and
infrastructure files.

The project launcher creates new projects under `workspace/` in the LOFT-Edit
checkout, a folder git ignores. Any other folder with this layout can be opened
with **Open Existing Project**. The maintained sample project is
`examples/sample_demo/` in the LOFT-Edit repository.

```text
project-name/
|-- scenario.json
|-- network/
|   |-- airspace_network.osm
|   |-- infrastructure.osm
|   `-- ann_arbor_north_campus.osm  # optional background; the editor always uses this name
|-- config/
|   |-- additional.xml
|   |-- demand_config.xml
|   |-- operation_strategy.xml      # optional
|   `-- simulation_config.xml
`-- export/
    |-- smoothing/
    |-- validation/
    `-- sim_outputs/
```

## File Roles

| Path | Role |
| --- | --- |
| `scenario.json` | Project identity and paths used by the launcher. |
| `network/airspace_network.osm` | Airspace nodes, corridor ways, route relations, and the optional attributes you set on them. |
| `network/infrastructure.osm` | Communication, navigation, and surveillance site nodes and model parameters. |
| `network/ann_arbor_north_campus.osm` | Optional background map for geographic context. The editor uses this file name whatever the study area. Export generates `empty_map.osm` when no background exists. |
| `config/demand_config.xml` | Vehicle types plus route and OD flow rows. |
| `config/additional.xml` | Global network smoothing and other supported additional records; not CNS site storage. |
| `config/operation_strategy.xml` | Optional operation-strategy settings. |
| `config/simulation_config.xml` | Input references, strategic layer, runtime, and outputs. |
| `export/` | Smoothing previews, validation reports, and simulator outputs. |

There is no generated `infrastructure_support_points.json`, and current projects
do not use `vehicle_profiles.json`. Vehicle types are declared under `<vTypes>`
in `demand_config.xml`.

## Open Existing Project

Choose the project folder, not an individual file. The launcher rejects folders
without `scenario.json` or `network/airspace_network.osm`. Use JOSM's normal
**File > Open** when you only want to inspect a standalone OSM file.

## Export Package

**Configuration > Export Package** asks for a destination parent and creates one
project-named package folder. It adds `package_manifest.json`, copies the active
network/config inputs, rewrites paths for the package, and guarantees a
background OSM file.
