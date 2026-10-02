---
layout: default
title: Installation
permalink: /installation/
---

# Installation

LOFT-Sim and LOFT-Edit are maintained as separate repositories but operate as
one platform. Install them into the same Python environment and keep their
checkouts side by side. This ensures that LOFT-Edit creates network, demand,
and configuration files using the exact schema understood by LOFT-Sim.

## Requirements

- **Python 3.12 or newer.** Python 3.12 and 3.13 are supported by the current
  LOFT-Sim package metadata.
- **Git** for cloning and updating both repositories.
- **Java/OpenJDK 17 or newer** for JOSM. A full JDK is only required when
  rebuilding the JOSM plugin; running LOFT-Edit only requires a compatible Java
  runtime.
- **JOSM**, installed from the [official JOSM website](https://josm.openstreetmap.de/).
- Internet access for cloning the repositories and downloading the browser Web
  UI bundle on its first use.

The Windows launcher provides the most complete guided workflow. The Python
launcher can also be used on macOS and Linux, and a macOS application bundle is
included.

## Clone the repositories

Clone LOFT-Sim and LOFT-Edit into the same parent folder:

```bash
git clone https://github.com/michigan-traffic-lab/LOFT-Sim.git
git clone https://github.com/cherryh2021/LOFT-Sim-Airspace-Editor.git
```

The resulting layout should be:

```text
your-workspace/
  LOFT-Sim/
  LOFT-Sim-Airspace-Editor/
```

LOFT-Edit looks for a sibling `LOFT-Sim` checkout automatically. Keeping this
layout avoids additional path configuration and makes simulator updates
immediately available to the editor.

## Create a Python environment

A dedicated virtual environment prevents unrelated Python packages from
changing the simulator or editor dependencies.

### Windows PowerShell

```powershell
cd LOFT-Sim-Airspace-Editor
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

### macOS or Linux

```bash
cd LOFT-Sim-Airspace-Editor
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

The Editor launcher detects the repository `.venv` automatically. If you use
Conda instead, activate the intended environment before installing both
repositories.

## Install LOFT-Sim

With the environment active and the two repositories side by side, install the
simulator in editable mode:

```bash
python -m pip install -e ../LOFT-Sim
```

The core installation provides the simulation engine, `loft-sim` command, and
default browser-based Web UI server. Editable installation is recommended
because updates pulled into the LOFT-Sim checkout become available without
reinstalling the package.

### Optional LOFT-Sim components

Run these commands from the `LOFT-Sim` repository when the additional features
are needed:

```bash
python -m pip install -e ".[experiments]"  # Experiment plotting tools
python -m pip install -e ".[all]"          # All optional and development tools
```

The browser viewer is the default interface and needs no optional extra.
Its frontend bundle is downloaded on first use. It can also be prepared
explicitly:

```bash
loft-sim ui fetch
loft-sim ui status
```

## Install LOFT-Edit

Return to the `LOFT-Sim-Airspace-Editor` repository and install its Python
dependencies:

```bash
python -m pip install -r requirements.txt
```

LOFT-Sim is intentionally installed as a separate step rather than listed in
`requirements.txt`. The editor imports the simulator's current tag vocabulary,
configuration definitions, and schema, so it cannot operate correctly without
a compatible simulator installation.

### How LOFT-Edit selects LOFT-Sim

The editor resolves the simulator in this order:

1. The checkout specified by `LOFT_SIM_PATH`.
2. A sibling `LOFT-Sim` checkout.
3. The installed `loft-sim` distribution.

Normally no variable is needed. To bind the editor to a specific checkout for
one PowerShell session:

```powershell
$env:LOFT_SIM_PATH = "C:\path\to\LOFT-Sim"
```

Use `LOFT_SIM_PATH=installed` only when the installed distribution is
intentionally preferred over any local checkout.

## Configure Java and JOSM

The launcher searches common Java and JOSM installation locations. If automatic
detection fails, set the paths explicitly before launching.

### Windows PowerShell

```powershell
$env:JAVA_HOME = "C:\Program Files\Eclipse Adoptium\jdk-21"
$env:JOSM_JAR = "C:\Users\you\AppData\Local\JOSM\app\josm-custom.jar"
```

Confirm that Java is available:

```bash
java -version
```

The launcher also recognizes `JAVA`, `JAVAC`, `JAR`, `JOSM_HOME`, and
`JOSM_APP`. Set these only when the normal installation cannot be detected.

## Verify the installation

First verify that the simulator command is available:

```bash
loft-sim --help
```

From the `LOFT-Sim` repository, validate and run a checked-in scenario without
the GUI:

```bash
loft-sim validate -c example/scenarios/default/config/simulation_config.xml
loft-sim run --nogui
```

Then run the Editor setup check from `LOFT-Sim-Airspace-Editor`:

```bash
python tools/check_setup.py
```

The final line should report:

```text
Setup is usable.
```

This check reports the exact LOFT-Sim checkout imported by Python and verifies
the shared contract names and generated schema. Do not continue by supplying
fallback tag names when this check fails; correct the environment or simulator
binding instead.

## Launch LOFT-Edit

### Windows

Double-click `launch_airspace_ide_windows.cmd`, or run:

```bat
launch_airspace_ide_windows.cmd
```

### macOS

```bash
open "LOFT-Edit.app"
```

### Cross-platform Python launcher

```bash
python launch_airspace_ide.py
```

The project launcher allows you to create a synthetic, real-world OSM, or Ann
Arbor sample project; open an existing project; select a Python interpreter;
check or install missing dependencies; and then open the project in JOSM.

To bypass the project launcher and open the maintained sample scenario directly
in JOSM:

```bash
python launch_airspace_ide.py --josm --scenario workspace/sample_demo
```

### Select a different Python interpreter

The launcher searches in this order:

1. `LOFT_AIRSPACE_PYTHON`
2. `runtime/python_environment.json`
3. The repository `.venv`
4. Common Conda/Miniconda and system `PATH` locations

For a temporary Windows override:

```powershell
$env:LOFT_AIRSPACE_PYTHON = "C:\Users\you\anaconda3\envs\uamsim\python.exe"
.\launch_airspace_ide_windows.cmd
```

The interpreter selected in the project launcher is saved for the checkout and
reused on later launches.

## Update both repositories

The editor and simulator share one vocabulary and should be updated together.
From `LOFT-Sim-Airspace-Editor`:

```bash
git -C ../LOFT-Sim pull
git pull
python tools/check_setup.py
```

If dependencies changed, rerun:

```bash
python -m pip install -e ../LOFT-Sim
python -m pip install -r requirements.txt
```

## Troubleshooting

| Symptom | Check | Resolution |
| --- | --- | --- |
| `loft-sim` is not recognized | `python -m pip show loft-sim` | Activate the intended environment and run `python -m pip install -e ../LOFT-Sim`. |
| `import loft` fails | `python -c "import loft; print(loft.__file__)"` | Install LOFT-Sim in the same environment used by LOFT-Edit. |
| The wrong simulator checkout is imported | `python -c "import loft; print(loft.__file__)"` | Remove a stale editable install or set `LOFT_SIM_PATH` to the intended checkout. |
| `Setup is usable.` is not reported | Read the complete `tools/check_setup.py` output | Update both repositories and correct the reported package, schema, or binding mismatch. |
| Java cannot be found | `java -version` | Install OpenJDK 17+ or set `JAVA_HOME`/`JAVA`. |
| JOSM cannot be found | Check the installed JOSM path | Set `JOSM_JAR`, `JOSM_HOME`, or `JOSM_APP`. |
| Browser viewer files are unavailable | `loft-sim ui status` | Run `loft-sim ui fetch` while online. Headless runs do not require the viewer bundle. |

## Next step

Continue to [Getting Started]({{ '/getting-started/' | relative_url }}) to
create an airspace network, configure a scenario, and run it in LOFT-Sim.
