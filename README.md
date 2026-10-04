# LOFT-Edit

LOFT-Edit is the airspace network editor of the LOFT-Sim platform. It runs as a
plugin inside [JOSM](https://josm.openstreetmap.de/) and turns the map editor
into an authoring environment for structured low-altitude airspace: corridors,
vertiports, intersections and diverging points, route relations, demand flows,
CNS infrastructure sites and the simulation configuration that ties them
together. The result is a scenario package that
[LOFT-Sim](https://github.com/michigan-traffic-lab/LOFT-Sim), the fast-time UAM
traffic simulator, runs directly.

The editor keeps no copy of the simulator's vocabulary. It imports the `loft`
package and writes every network, demand and configuration file against what
that package says the tags, keys and defaults are. A Python package
(`loft_edit`) does the file work; a thin Java plugin provides the menus, panels
and overlays in JOSM and calls the Python side for anything that touches a
file.

User documentation lives on the LOFT-Sim site:
<https://michigan-traffic-lab.github.io/LOFT-Sim/>. The editor manual is under
[airspace-editor/](https://michigan-traffic-lab.github.io/LOFT-Sim/airspace-editor/).
This README covers installation and the repository itself; it does not repeat
the manual.

## Requirements

| Requirement | Version | Needed for |
| --- | --- | --- |
| Python | 3.12 or newer, with Tk | The editor's Python side, the launcher and its start screen |
| Java | 17 or newer; a JDK (with `javac`) to build the plugin | Running JOSM with the plugin; building `loft-edit.jar` |
| JOSM | revision 19481 or newer | The map editor the plugin runs in |
| Git | any recent version | Cloning and updating both repositories |
| LOFT-Sim checkout | the version matching this checkout | Not optional: the editor cannot start without `loft` |

### Python 3.12 or newer

- **Windows:** install Python 3.12 or 3.13 from <https://www.python.org/downloads/>.
  The installer includes Tk and the `py` launcher. Check with
  `py -3.12 --version`.
- **macOS:** the python.org installer includes Tk. With Homebrew, install Tk
  separately: `brew install python@3.12 python-tk@3.12`. Check with
  `python3.12 --version`.
- **Linux:** use your distribution's packages, for example on Debian or Ubuntu
  `sudo apt install python3.12 python3.12-venv python3-tk`. Check with
  `python3.12 --version`.
- **Conda** works too: `conda create -n loft python=3.12`, then
  `conda activate loft` and skip the `venv` step below.

Tk is only needed for the project start screen. Without it,
`loft-edit-launch --josm --scenario <folder>` still opens a project directly.

### Java 17 or newer

JOSM runs on Java, and the plugin is compiled for Java 17, so Java 17 or newer
must be installed even if your JOSM installer bundles its own runtime: the
launcher starts JOSM with the Java it finds, not with JOSM's bundled one. A full
JDK (one that includes `javac`) is needed to build the plugin jar, which the
launcher does on first launch. If you only have a Java runtime, see
[The plugin jar](#the-plugin-jar) for the prebuilt download.

Recommended: an Eclipse Temurin JDK, 17 or 21, from <https://adoptium.net/>.

- **Windows:** run the `.msi` and enable "Set JAVA_HOME variable" in the
  installer's feature list.
- **macOS:** run the `.pkg`. The system `java` and `javac` commands pick it up.
- **Linux:** use the distribution's OpenJDK package, for example
  `sudo apt install openjdk-17-jdk`, or the Temurin packages from Adoptium.
- **Conda:** `conda install -c conda-forge openjdk=17` inside the environment
  you use for the editor. The launcher and the build script look inside the
  active Python environment's prefix, so no `JAVA_HOME` is needed.

Check in a new terminal:

```bash
java -version     # must report 17 or newer
javac -version    # only needed to build the plugin jar
```

The launcher and `plugin/build_plugin.py` look for Java in this order and take
the first one that is 17 or newer, skipping older ones with a note:

1. the `JAVA` (for `java`) or `JAVAC` (for `javac`) environment variable, then
   `JAVA_HOME`;
2. a JDK unpacked under `runtime/jdk*/`;
3. the environments of the interpreters the editor uses: the active conda
   environment, the running interpreter and its base installation,
   `LOFT_EDIT_PYTHON`, and the interpreter recorded in
   `runtime/python_environment.json`;
4. `PATH`;
5. every conda installation's base and `envs/*` environments: the
   installations those interpreters and `CONDA_EXE` belong to, `anaconda3`,
   `miniconda3`, `miniforge3`, `mambaforge` and `micromamba` in the usual
   install folders, and `~/.conda`;
6. the system JDK folders: Homebrew's `openjdk` and
   `/Library/Java/JavaVirtualMachines` on macOS, the `Eclipse Adoptium`,
   `Java`, `Microsoft`, `Zulu` and `Amazon Corretto` folders under Program Files
   and Scoop on Windows, and `/usr/lib/jvm` on Linux.

So a Java 17+ on `PATH` is used before a JDK that is only installed under
Program Files or `/usr/lib/jvm`; set `JAVA_HOME` to pick a specific one.

### JOSM

Download JOSM from the official site, <https://josm.openstreetmap.de/>
(Download page):

- **Windows:** the Windows installer.
- **macOS:** the macOS application. Move `JOSM.app` to `/Applications`.
- **Linux:** the distribution package (`sudo apt install josm`), or the JOSM
  project's own package repository described on the Download page.
- **Any OS:** `josm-tested.jar`, saved anywhere, then point `JOSM_JAR` at it.

The plugin is compiled against JOSM revision 19481 (the number in
`plugin/josm_version.txt`) and requires that revision or newer, so the current
tested release from the Download page is fine. You do not need to start JOSM
yourself or install the plugin through JOSM's plugin manager; the launcher does
both with a separate profile.

The launcher finds the JOSM jar in this order:

| Where | Checked |
| --- | --- |
| Any OS | `JOSM_JAR` (the jar file itself), then the folders named by `JOSM_HOME` and `JOSM_APP` |
| Windows | `runtime\JOSM` in this checkout, `%ProgramFiles%\JOSM`, `%ProgramFiles(x86)%\JOSM`, `%LOCALAPPDATA%\Programs\JOSM`, `%LOCALAPPDATA%\JOSM`, each also in its `app\` and `lib\` subfolders |
| macOS | `/Applications/JOSM.app/Contents/app/josm-custom.jar` (and `JOSM_24_arm64.app`) |
| Linux | `/usr/share/josm`, `/usr/local/share/josm`, `~/.local/share/josm` |
| Any OS, last | The plugin build's download: `runtime/josm/josm-snapshot-19481.jar`, then `runtime/josm/josm-tested.jar` |

In each install folder it accepts `josm-custom.jar`, `josm-tested.jar`,
`josm-latest.jar` or `josm.jar`. If JOSM lives anywhere else, set `JOSM_JAR`.

If no JOSM is installed at all, you can skip installing one: on first launch
the plugin build downloads the pinned revision from josm.openstreetmap.de into
`runtime/josm/` to compile against (or `josm-tested.jar` if that revision is no
longer published), and the launcher then runs JOSM from that same jar (the last
row above), with no `JOSM_JAR` needed. This needs a JDK and network access the
first time; with the prebuilt plugin jar nothing is built, so nothing is
downloaded and JOSM must be installed.

## Install

### 1. Clone both repositories side by side

The simulator import gate looks for a sibling `LOFT-Sim` checkout, so this
layout needs no environment variable:

```bash
git clone https://github.com/michigan-traffic-lab/LOFT-Sim.git
git clone https://github.com/michigan-traffic-lab/LOFT-Edit.git
```

```text
your-workspace/
  LOFT-Sim/      the simulator
  LOFT-Edit/     this repository
```

### 2. Create a virtual environment

Create it inside `LOFT-Edit` as `.venv`: the launchers find that location
without any configuration.

Windows (PowerShell):

```powershell
cd LOFT-Edit
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

macOS or Linux:

```bash
cd LOFT-Edit
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

If PowerShell refuses to run `Activate.ps1`, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or use
`.venv\Scripts\activate.bat` from `cmd`.

### 3. Install the simulator, then the editor

Into the same environment, from inside `LOFT-Edit`:

```bash
python -m pip install -e ../LOFT-Sim
python -m pip install -e .
```

`-e` (editable) binds the editor to these checkouts, so pulling either
repository takes effect without a reinstall. This installs two console
scripts: `loft-edit` (the command-line backend the plugin calls) and
`loft-edit-launch` (the launcher).

### 4. Verify the setup

```bash
loft-edit doctor
```

`doctor` reports which `loft` the editor imports, checks every simulator name
the editor depends on and the generated JOSM resources, and names the fix for
anything wrong. On a fresh install the output looks like this (paths
shortened):

```text
LOFT-Edit -- doctor

  Python                 3.12.x  (.../LOFT-Edit/.venv/...)
  loft-edit              1.0.0rc1  (repository .../LOFT-Edit)
  OK    third-party packages present

  pip record             1.0.0rc1  (editable -> .../LOFT-Sim)
  pinned checkout        .../LOFT-Sim
  imported from          .../LOFT-Sim/loft
  loft version           1.0.0rc1
  OK    the editor and the simulator are bound to one checkout
  OK    all 28 contract names resolve
  OK    written vocabulary matches (route relation type, flow path keys, separators)
  OK    the generated schema, JOSM preset and ignore file are current for this simulator
  WARN  the JOSM plugin jar has not been built yet

warning: the JOSM plugin jar has not been built yet
  The launcher builds it on first launch when a JDK is available, or run
  python plugin/build_plugin.py

Setup is usable.  (1 warning(s) above.)
```

The last line must start with `Setup is usable.` The warning about the plugin
jar is expected until the first launch. Do not work around a missing simulator
name by supplying a default: if a name fails to import, the simulator is older
than the editor. Update the simulator.

### The plugin jar

The plugin jar, `plugin/dist/loft-edit.jar`, is not committed. There are two
ways to get it:

- **Build it (needs a JDK).** The launcher runs `plugin/build_plugin.py` on
  every launch; it builds the jar when it is missing or older than its sources
  and does nothing otherwise. To build it yourself:

  ```bash
  python plugin/build_plugin.py
  ```

- **Download it (no JDK).** Open the
  [releases page](https://github.com/michigan-traffic-lab/LOFT-Edit/releases),
  pick the release whose version matches `version` in `pyproject.toml`, download
  `loft-edit.jar` from its assets and save it as `plugin/dist/loft-edit.jar`
  (create the `dist` folder). The jar is judged stale by modification time, so
  download it after cloning, and again after any pull that changes
  `plugin/`; a jar older than the plugin sources makes the launcher try to
  rebuild it, which needs a JDK.

### Which simulator is imported

`loft_edit.contract` picks the simulator explicitly and verifies what it got:

1. `LOFT_SIM_PATH`, if set, must be the checkout that `import loft` resolves
   to; a mismatch is a startup error.
2. Otherwise a `LOFT-Sim` checkout beside this repository.
3. Otherwise the installed `loft-sim` distribution. Set
   `LOFT_SIM_PATH=installed` to choose this explicitly.

Keep the two checkouts in step. When you pull one, pull the other:

```bash
git -C ../LOFT-Sim pull && git pull && loft-edit doctor
```

### Environment variables

None is needed in the side-by-side layout. They exist for other layouts:

| Variable | Purpose |
| --- | --- |
| `LOFT_SIM_PATH` | LOFT-Sim checkout to import, or `installed` for the installed distribution. |
| `LOFT_EDIT_PYTHON` | Interpreter the launchers and the plugin use for the Python side. `LOFT_AIRSPACE_PYTHON` is still read as a deprecated fallback. |
| `LOFT_EDIT_REPO` | Repository root, only needed when the package is installed non-editable and run outside the checkout. |
| `JOSM_JAR` | The JOSM jar to run and to compile against. |
| `JOSM_HOME`, `JOSM_APP` | A JOSM install folder (or `.app` bundle) to search for the jar. |
| `JAVA_HOME`, `JAVA`, `JAVAC` | The JDK folder, or the `java` and `javac` executables. |

## Launch

| OS | Command |
| --- | --- |
| Windows | Double-click `launchers\loft-edit.cmd`, or run it from a terminal |
| macOS | `open launchers/LOFT-Edit.app`, or double-click it in Finder |
| Linux | `launchers/loft-edit.sh`; run `launchers/install_linux_desktop_entry.sh` once for an applications-menu entry (`--uninstall` removes it) |
| Any | `loft-edit-launch`, with the environment activated |

The shell launchers do not need an activated environment. They choose the
interpreter in this order: `LOFT_EDIT_PYTHON`, the interpreter last chosen on
the start screen (`runtime/python_environment.json`), `LOFT-Edit/.venv`,
`LOFT-Sim/.venv` beside it, common Anaconda and Miniconda locations, then
`python3` / `python` (on Windows the `py` launcher) from `PATH`.

Keep `LOFT-Edit.app` inside the checkout: it runs `launchers/loft-edit.sh`
relative to its own location. To start it from the Dock, drag it there; that
creates an alias and leaves the bundle in place.

Every launch first runs `loft-edit doctor --quiet` and refuses to open when the
simulator binding is broken, because an editor bound to the wrong simulator
writes files the simulator cannot read. It then opens the project start
screen:

- **Python Environment:** the interpreter the editor runs with, with `Check`
  and `Install Dependencies` (editable installs of `../LOFT-Sim` and this
  repository into that interpreter).
- **Projects:** `New Project` (a synthetic blank canvas, a real-world OSM
  background clipped to a bounding box you confirm, or the Ann Arbor sample's
  network, CNS sites and base map), `Open Existing Project` and
  `Open Project Folder`. New projects are created under `workspace/`, which
  git ignores.
- **Open Project:** opens the selected project in JOSM, optionally with Esri
  satellite imagery.

On the way, the launcher builds the plugin jar if needed and writes a
dedicated JOSM profile under `runtime/` that carries the plugin, the LOFT
presets, map style and validator rules. Your personal JOSM preferences are
never written; only their imagery entries are copied into the profile. Uploads
to OpenStreetMap are disabled in that profile.

To skip the start screen and open a project directly:

```bash
loft-edit-launch --josm --scenario examples/sample_demo
```

Other options after `--josm`: `--network FILE` (open one `.osm` file),
`--with-imagery`, `--offline` (no network access at all, no imagery),
`--online` (also refresh JOSM's imagery catalog and plugin list, slower),
`--wait` (block until JOSM exits) and `--prepare-only` (build the jar and the
profile without starting JOSM). `loft-edit-launch --help` lists the launcher's
own options.

## First steps

Open `examples/sample_demo`, the maintained Ann Arbor North Campus project
(`Open Existing Project` on the start screen, or the command above). It
contains a complete network, routes, demand flows, CNS sites and a base map.
Then follow the
[End-to-End Workflow](https://michigan-traffic-lab.github.io/LOFT-Sim/airspace-editor/user-guide/end-to-end/)
in the manual, which goes from a new project to an exported package and a
simulator run. The help buttons of the `Object Schema` and `Demand Panel`
panels open the matching manual pages.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `loft-edit: command not found` | The environment is not activated. Activate `.venv`, or run `python -m loft_edit` with its interpreter. |
| `doctor` names a different LOFT-Sim checkout than `../LOFT-Sim` | A stale editable install. Run `python -m pip install -e ../LOFT-Sim` again in this environment, or set `LOFT_SIM_PATH`. |
| `doctor` reports a contract name that does not resolve | The simulator is older than the editor. Pull LOFT-Sim, then rerun `loft-edit doctor`. |
| `The editor did not open: its simulator binding is not usable` | Run `loft-edit doctor` and follow what it names. `--skip-setup-check` opens anyway, for diagnostics only. |
| `Could not find Python` (`loft-edit.cmd`) or `Could not find a Python interpreter` (`loft-edit.sh`) | Install Python 3.12+, create `.venv` as above, or set `LOFT_EDIT_PYTHON` to the interpreter. |
| `No module named 'tkinter'` | Install Tk (see Python above), or open a project with `loft-edit-launch --josm --scenario <folder>`. |
| `error: could not find java` | Install Java 17+, or set `JAVA_HOME` or `JAVA`. |
| `error: no JDK 17+ found (javac and java)` or `the JOSM plugin build failed (exit 3)` | Install a JDK, or download `loft-edit.jar` from the release (see [The plugin jar](#the-plugin-jar)). |
| `the JOSM plugin build failed (exit 4)` | No JOSM jar was found and downloading the pinned revision failed. Install JOSM or set `JOSM_JAR`. |
| `the JOSM plugin build failed (exit 7)` | A running JOSM holds the jar open. Close JOSM and launch again. |
| `error: JOSM jar not found. Install JOSM or set JOSM_JAR.` | The launcher prints every path it checked. Install JOSM in one of them or set `JOSM_JAR`. |
| JOSM opens without the LOFT menus | Run `loft-edit-launch --josm --prepare-only` and read its output; check that `plugin/dist/loft-edit.jar` exists and that JOSM is revision 19481 or newer (Help > About). |
| macOS: `LOFT-Edit.app` does nothing | Keep the bundle inside the checkout. Run `chmod +x launchers/loft-edit.sh launchers/LOFT-Edit.app/Contents/MacOS/LOFT-Edit`; if the repository came as a downloaded archive, also `xattr -dr com.apple.quarantine launchers/LOFT-Edit.app`. |
| `Notice: LOFT_AIRSPACE_PYTHON is deprecated` | Rename the variable to `LOFT_EDIT_PYTHON`. |

The manual's
[Troubleshooting](https://michigan-traffic-lab.github.io/LOFT-Sim/airspace-editor/troubleshooting/)
page covers problems inside the editor.

## Repository layout

| Path | Contents |
| --- | --- |
| `pyproject.toml` | Package `loft-edit`. Console scripts `loft-edit` (the CLI the plugin calls) and `loft-edit-launch` (the launcher). |
| `src/loft_edit/` | Python package: `cli`, `contract` (import gate for `loft`), `doctor`, `paths`, `vocabulary`, `osm`, `geometry`, `infrastructure`, `writers/`, `validation/`, `launcher/`, `resources/`. |
| `src/loft_edit/resources/` | Package data: `schema/airspace_schema.json` (generated), `schema/validation_thresholds.json`, application icons. |
| `plugin/` | JOSM plugin, Java 17, package `org.loftsim.edit`: `build_plugin.py`, `MANIFEST.MF`, `josm_version.txt`, `src/main/java`, `src/test/java` (headless harnesses). The jar lands in `plugin/dist/` and is not committed. |
| `josm/` | JOSM resources: `presets/` (generated), `styles/` (MapCSS), `validator/` (MapCSS rules and the generated ignore file), `icons/`. |
| `launchers/` | `loft-edit.cmd`, `loft-edit.sh`, `LOFT-Edit.app`, `loft-edit.desktop` and `install_linux_desktop_entry.sh`. |
| `examples/sample_demo/` | The maintained sample project, regenerated by `dev-tools/build_sample_demo.py`. |
| `dev-tools/` | `generate_schema.py`, `build_sample_demo.py`, `check_conventions.py`. |
| `tests/` | pytest suite and `fixtures/`, including the driver for the JOSM headless harnesses. |
| `docs/` | `ARCHITECTURE.md`, `CONTRIBUTING.md`, `airspace_tag_schema.md`. |
| `runtime/`, `workspace/` | Generated JOSM profile, caches and downloads; projects created from the start screen. Both ignored by git. |

## Development quick reference

```bash
python -m pytest -q                              # Python tests and the JOSM harnesses
python dev-tools/generate_schema.py              # schema JSON, presets, ignore file
python dev-tools/generate_schema.py --check      # fail if they are stale (CI gate)
python plugin/build_plugin.py                    # build plugin/dist/loft-edit.jar if stale
python plugin/build_plugin.py --test             # also run the headless harnesses
python dev-tools/build_sample_demo.py            # regenerate examples/sample_demo
python dev-tools/check_conventions.py            # retired vocabulary, units, booleans
loft-edit --help                                 # the backend subcommands
```

The test suite needs `pytest` (`python -m pip install pytest`).
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) describes the components and
file model, [`docs/CONTRIBUTING.md`](docs/CONTRIBUTING.md) says what to rerun
after each kind of change and how a release is cut, and
[`docs/airspace_tag_schema.md`](docs/airspace_tag_schema.md) documents the
tag and attribute contract behind `airspace_schema.json`.

## Relationship to LOFT-Sim

LOFT-Sim and LOFT-Edit are separate repositories that operate as one platform.
The simulator owns the vocabulary: tag names, configuration keys, defaults and
the retired-name registries all live in `loft`. The editor imports them and
regenerates its schema, presets and validator ignore file from them. An editor
newer than its simulator fails at startup and names the missing pieces; that is
cheaper than an editor that quietly writes files the simulator cannot load.

The user manual is maintained in the LOFT-Sim repository under
`doc/airspace-editor/` and published with the rest of the site at
<https://michigan-traffic-lab.github.io/LOFT-Sim/airspace-editor/>. Changes to
editor behaviour that users see should be accompanied by a change to the
manual there.

## License and citation

The license is being finalized (expected BSD-3-Clause, matching LOFT-Sim); see
[`LICENSE`](LICENSE). JOSM is GPL-licensed and is not distributed with this
repository. The sample base map is OpenStreetMap data under the ODbL.

If you use LOFT-Edit in research, cite the LOFT-Sim platform. Citation metadata
is in [`CITATION.cff`](CITATION.cff).
