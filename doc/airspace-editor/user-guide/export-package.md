---
layout: default
title: Export Package
permalink: /airspace-editor/user-guide/export-package/
---

# Export Package

Export creates a self-contained scenario package that can be moved to LOFT-Sim.
Run validation first when you want the package to represent a reviewed scenario.

## Export the Package

1. Save the project layers and configuration files.
2. Open **Configuration > Export Package**.
3. Choose the output folder for the package.
4. Confirm the export.
5. Open the exported folder and check that the expected files exist.

![Export package]({{ '/figures/editor/export-package-dialog.webp' | relative_url }})

## Run in LOFT-Sim

1. Open LOFT-Sim.
2. Select or point the simulator to the exported scenario package.
3. Run the simulation using the package's `simulation_config.xml`.
4. Inspect the viewer and output files.

![Run simulation]({{ '/figures/editor/run-simulation.webp' | relative_url }})

## Expected Package Content

| Item | Purpose |
| --- | --- |
| `network/airspace_network.osm` | Main airspace network. |
| `network/infrastructure.osm` | CNS site layer when present. |
| Background OSM | Map context required by some LOFT-Sim workflows. |
| `config/demand_config.xml` | Route and OD flow streams. |
| `config/simulation_config.xml` | Runtime, inputs, outputs, and intervals. |
| `config/additional.xml` | Smoothing and supported additional settings. |
| `config/operation_strategy.xml` | Strategy input when the scenario references it. |
| `package_manifest.json` | Package inventory and provenance. |

## Exported Folder

After export, the package should appear as one scenario folder containing the
network, config, package metadata, and any required background or
infrastructure files. When the source project has no background, export creates
`network/empty_map.osm` so LOFT-Sim still receives the required background
document.

![Exported package structure]({{ '/figures/editor/export-package-structure.png' | relative_url }})
