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
2. Open **Configuration > Export Package**. A folder chooser titled **Choose
   Where to Place the Export Package** opens in the project's `export` folder.
3. Choose the folder that should contain the package and click **Place Package
   Here**. The package is written into a new subfolder named after the
   project. The project folder itself, or its `network` or `config` folder,
   cannot be the target: choosing one shows an error and asks for another
   folder.
4. If the project has no `config/simulation_config.xml` yet, the export
   writes one first.
5. Open the exported folder and check that the expected files exist.

## Run in LOFT-Sim

LOFT-Sim has no project picker; it runs from the command line against the
package's `config/simulation_config.xml`.

1. Open a terminal in the LOFT-Sim repository root with its environment active.
2. Validate the package:
   `loft-sim validate -c <package>/config/simulation_config.xml`.
3. Run it: `loft-sim run -c <package>/config/simulation_config.xml --gui`
   opens the browser viewer. Without `--gui` the run is headless, because
   the editor writes `gui=false` into the `simulation_config.xml` it
   generates.
4. Inspect the viewer and the output files, which are written to the output
   paths in the config (`export/sim_outputs/` inside the package).

![Run simulation]({{ '/figures/editor/run-simulation.webp' | relative_url }})

After the run:

- [Output Files]({{ '/simulation/output-files/' | relative_url }}) describes
  each file written to `export/sim_outputs/`.
- [Batch Replication]({{ '/simulation/batch-replication/' | relative_url }})
  runs the package with several random seeds, for example
  `loft-sim batch -c <package>/config/simulation_config.xml --batch-runs 4 --batch-workers 2`.
- The [Build an ACI Controller]({{ '/tutorials/aci-runtime-control/' | relative_url }}) tutorial
  controls a running simulation from Python. Start the package with
  `aci.start(config_file="<package>/config/simulation_config.xml", gui=False)`.

## Expected Package Content

| Item | Purpose |
| --- | --- |
| `network/airspace_network.osm` | Main airspace network. |
| `network/infrastructure.osm` | CNS site layer when present. |
| Background OSM | Optional map context for the viewer; LOFT-Sim does not need it to run. |
| `config/demand_config.xml` | Route and OD flow streams. |
| `config/simulation_config.xml` | Runtime, inputs, outputs, and intervals. |
| `config/additional.xml` | Smoothing and supported additional settings. |
| `config/operation_strategy.xml` | Strategy input when the scenario references it. |
| `package_manifest.json` | Package inventory and provenance. |

## Exported Folder

After export, the package should appear as one scenario folder containing the
network, config, package metadata, and any required background or
infrastructure files. When the source project has no background, export writes
an empty `network/empty_map.osm`, so every package has the same layout.

```text
<package>/
|-- config/
|   |-- additional.xml
|   |-- demand_config.xml
|   |-- operation_strategy.xml      # when the scenario references one
|   `-- simulation_config.xml
|-- export/
|   `-- sim_outputs/                # LOFT-Sim run outputs
|-- network/
|   |-- airspace_network.osm
|   |-- <background>.osm            # empty_map.osm when the project has no background
|   `-- infrastructure.osm          # when the project has CNS sites
`-- package_manifest.json
```
