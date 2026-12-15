# LOFT-Edit JOSM plugin

The JOSM plugin behind LOFT-Edit (plugin id `loft-edit`). It adds the
airspace menus, the Object Schema, Demand and Locate panels, the overlays and
the validator integration to JOSM. It stays thin: every check and every file
writer is the Python package, which the plugin runs as
`python -m loft_edit <subcommand> ...` with the repository as working
directory. The launcher (`loft-edit-launch`) tells it where things are through
the JOSM preferences `loft.edit.python`, `loft.edit.repo`, `loft.edit.schema`,
`loft.edit.icon` and `loft.edit.with_imagery`.

## Layout

```text
plugin/
  MANIFEST.MF            plugin manifest (build_plugin.py stamps Plugin-Date)
  josm_version.txt       the JOSM revision the plugin is built and run against
  build_plugin.py        the build: javac + a reproducible jar, no Gradle/Maven
  src/main/java/         the shipped sources, package org.loftsim.edit
  src/test/java/         headless runtime harnesses (never packaged)
  build/, dist/          build output (git-ignored)
```

Packages under `org.loftsim.edit`:

| Package | Contents |
| --- | --- |
| `org.loftsim.edit` | `LoftEditPlugin` (entry point), shared plugin state, documentation links |
| `bridge` | runs the Python backend, snapshots unsaved layers, finds the network layer, logging |
| `schema` | reads the generated `airspace_schema.json`; semantic IDs; tag synchronizers; CNS site tags |
| `validation` | the LOFT test in JOSM's Validation Results window, its quick fixes and the report button |
| `panels` | the Object Schema, Demand and Locate dockable panels |
| `demand` | the demand mirror layer and `demand_config.xml` reading and writing |
| `dialogs` | workflow checklist, smoothing, simulation config and demand dialogs |
| `menu`, `menu.actions` | the Workflow, Validation, Visualization and Configuration menus, sidebar buttons, route popup |
| `overlays` | altitude coloring, demand flow, CNS coverage and smoothing preview layers |
| `config` | workflow state, smoothing and simulation config options |

## Build and test

```bash
python plugin/build_plugin.py            # build plugin/dist/loft-edit.jar if stale
python plugin/build_plugin.py --force    # rebuild
python plugin/build_plugin.py --test     # also compile and run the four harnesses
python -m pytest tests/test_josm_plugin_runtime.py   # the same harnesses from pytest
```

The jar lands at `plugin/dist/loft-edit.jar`; the launcher builds it on
first start when it is missing or older than its sources. It is not committed;
building it needs a JDK 17+. Each release carries the compiled jar, and the
launcher uses a jar that is already in place when it finds no JDK.
Two builds of the same sources are byte-identical (sorted entries, fixed
timestamps); set `SOURCE_DATE_EPOCH` to pin the manifest's `Plugin-Date` too.

The harnesses (`NativeValidationHarness`, `DemandMirrorHarness`,
`PresetValueProbe`, `PanelIconHarness`) run headless against the real JOSM
jar, with the repository root as working directory and `LOFT_EDIT_PYTHON` set
to the interpreter running the build. Each prints `PASS`/`FAIL` lines and
`ALL PASS`. The pytest wrapper skips loudly when no JDK or JOSM jar is found;
set `LOFT_EDIT_REQUIRE_JOSM_HARNESS=1` to make that a failure.

## Deliberate behaviour changes from the old plugin

Fixes made during the package split that change behaviour on purpose:

- **Route id normalization** (`TagSynchronizers.routeIdNormalizationCommands`,
  run before the demand editor opens). Every id on the layer is reserved
  before anything is minted, and of two routes sharing an auto id (`r<n>`) the
  first keeps it. The old version learned route ids while iterating, so which
  twin moved, and how many commands one duplicate produced, depended on
  `DataSet.getRelations()` order. A route whose auto id equals a `node_id` or
  `corridor_id` still moves to a free id, as before. `NativeValidationHarness`
  checks both cases.
- **A validator that did not run is a failure.** `validate` exits 1 for "hard
  errors found", but an interpreter without the `loft_edit` package exits 1
  too. Exit code 1 now counts as a result only when the run printed a
  `LOFTMSG` or `AIRSPACE_VALIDATION_REPORT` line. Otherwise the bridge
  reports the run as failed instead of showing "0 error(s)".
- **The Object Schema panel's "could not be read" message** names the file it
  read. That file is the copy the launcher stages (`loft.edit.schema`), so
  after `python dev-tools/generate_schema.py` restart with `loft-edit-launch`.

## JOSM revision

The plugin is pinned to JOSM r19481 (`josm_version.txt`, which must match
`Plugin-Mainversion` in `MANIFEST.MF`; the build checks). The JOSM jar to
compile against is found in this order: `--josm-jar`, `JOSM_JAR`, a local JOSM
installation, `runtime/josm/`, and finally a download of the pinned
`josm-snapshot-19481.jar` into `runtime/josm/`.

## JDK discovery

A JDK 17 or newer is required. `build_plugin.py` takes the first one it finds,
in this order, skipping (with a note) any that is older than 17:

1. `JAVAC`, then `JAVA_HOME`;
2. a JDK unpacked under `runtime/jdk*`;
3. the environments of the interpreters the editor uses: `CONDA_PREFIX`, the
   running interpreter and its base installation, `LOFT_EDIT_PYTHON`, and the
   interpreter recorded in `runtime/python_environment.json`;
4. `javac` on `PATH`;
5. every conda installation's base and `envs/*` environments
   (`Library/bin` on Windows, `bin` elsewhere): `anaconda3`, `miniconda3`,
   `miniforge3`, `mambaforge` and `micromamba` under the home directory and
   under `%LOCALAPPDATA%` / `%ProgramData%` (Windows) or `/opt` / `/usr/local`,
   plus `~/.conda`;
6. system JDK folders (Adoptium, Microsoft, Zulu, Corretto, Homebrew,
   `/usr/lib/jvm`).

`java` is always taken from the same JDK as `javac`. A conda environment can
provide one with `conda install -c conda-forge openjdk=17`.
