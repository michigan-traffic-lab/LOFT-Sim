# Contributing to LOFT-Edit

This page is for people changing the editor. For how the parts fit together,
read [`ARCHITECTURE.md`](ARCHITECTURE.md) first. For how the editor is used,
read the manual on the LOFT-Sim site:
<https://michigan-traffic-lab.github.io/LOFT-Sim/airspace-editor/>.

## Development setup

Install the prerequisites listed in the [README](../README.md#build-and-installation)
(Python 3.12+, a JDK 17+, JOSM). Then clone the repository, install the
simulator and the editor in editable mode into one Python environment, add the
test runner, and verify the binding:

```bash
git clone https://github.com/michigan-traffic-lab/LOFT-Sim.git
cd LOFT-Sim
python3.13 -m venv .venv               # or python3.12; Windows: py -3.13 -m venv .venv
source .venv/bin/activate              # Windows: .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m pip install -e editor
cd editor
loft-edit doctor
```

The commands in the rest of this page are run from the `editor/` folder.

`loft-edit doctor` must end with `Setup is usable.` before you change
anything. It names the `loft` checkout that is imported; if that is not
the repository this folder is in, fix the environment (a stale `pip install -e` is the usual
cause) rather than the code.

The plugin build and the headless harnesses need a JDK 17+ and a JOSM jar.
`python plugin/build_plugin.py` takes the JOSM jar from `--josm-jar`, then
`JOSM_JAR`, then a local JOSM install (`JOSM_HOME`, `JOSM_APP` and the common
install paths), then `runtime/josm/`, and finally downloads the revision
pinned in `plugin/josm_version.txt` into `runtime/josm/` (`--no-download`
turns that last step into an error). There is no Gradle or Maven: the build is
`javac --release 17` against that one jar, and the jar is assembled by Python
with fixed entry order and timestamps, so two builds of the same sources on
the same `Plugin-Date` are byte-identical. `--force` rebuilds a fresh jar.

The editor imports the simulator's vocabulary, so an editor that is bound to
an older simulator (through `LOFT_SIM_PATH` or a stale install) fails at
import with the missing names listed. That failure is correct; fix the
binding.

## What to rerun after a change

| You changed | Rerun |
| --- | --- |
| Python under `src/loft_edit/` | `python -m pytest -q`. If a writer changed, also `python dev-tools/build_sample_demo.py` and commit the regenerated sample with the code. |
| A JOSM style, preset label or icon under `josm/` | Restart JOSM through the launcher; it copies the resources into `runtime/` on every launch, and JOSM reads them only at startup. `loft-edit-launch --josm --prepare-only` refreshes the profile without starting JOSM. Panel icons are bundled into the jar, which the launcher rebuilds when they change. |
| The vocabulary, in the simulator or in `loft_edit/vocabulary.py` or `dev-tools/generate_schema.py` | `python dev-tools/generate_schema.py` (rewrites the schema JSON, the preset and the ignore file), then `python dev-tools/build_sample_demo.py`, then `python dev-tools/check_conventions.py` and the tests. Never edit the preset, the ignore file or `airspace_schema.json` by hand. |
| Java under `plugin/src/` | `python plugin/build_plugin.py --test` (rebuilds the jar and runs the harnesses), then `python -m pytest -q`, then restart JOSM through the launcher. |
| The simulator itself (pulled a new LOFT-Sim) | `loft-edit doctor`, then everything in the vocabulary row. |
| A panel, menu, popup item or dialog users see | Update the matching page under `LOFT-Sim/doc/airspace-editor/` as well; the panels' help buttons link to it. |

The Validation menu's entries are pinned by `NativeValidationHarness`. If you
add, remove or rename a menu entry, a panel or a popup item, update that
harness where it applies and the manual page that describes it in the same
change, and say why in the commit.

## Test layers

**pytest** (`tests/`, run with `python -m pytest -q`) covers the Python
package and the contracts: the import gate and `doctor`, the writers and CLI
round trips, the validator and its line protocol, the infrastructure layer,
the launcher and its entry points, the JOSM resource files, schema generation,
the convention checker, and the sample project's content.
`[tool.pytest.ini_options]` in `pyproject.toml` sets `-ra`, so every skip
prints its reason; a skipped test is not a passed test. `tests/conftest.py`
hashes every file under `examples/` and `tests/fixtures/` before and after the
run and fails the session if any changed, even when every test passed. Tests
that need to mutate a scenario copy it to `tmp_path` first.

**JOSM headless harnesses** (`plugin/src/test/java/`) run against the real
JOSM jar without a window: the native validator integration and the
Validation menu (`NativeValidationHarness`), the demand mirror layer
(`DemandMirrorHarness`), preset values against JOSM's TagChecker
(`PresetValueProbe`) and panel icon rendering (`PanelIconHarness`).
`python plugin/build_plugin.py --test` runs them directly, and
`tests/test_josm_plugin_runtime.py` compiles and drives them from pytest.
They skip when no JOSM jar or JDK is found; set
`LOFT_EDIT_REQUIRE_JOSM_HARNESS=1` on a machine that is supposed to have the
toolchain so a missing jar fails instead of skipping. The harnesses are never
packaged into `loft-edit.jar`, and a test checks that.

**Convention checker** (`python dev-tools/check_conventions.py`, `--quiet` for
violations only) is a mechanical gate over the presets, MapCSS, Python, the
Java plugin sources (string literals and tag writes), generated schema and
example files: no retired network tag is written or matched, no key the
editor writes carries an SI unit suffix, CNS dimensions abbreviate as `comm` /
`nav` / `surv`, and booleans are `true` / `false`. Comments in the Java sources are
excluded, so a comment may still explain a retirement. The retired vocabulary
is imported from the simulator's registries through `loft_edit.contract`,
never copied. Every exception is recorded in the checker with a reason, and
`tests/test_conventions.py` proves each exception still suppresses something.

**Manual verification in JOSM** is still required for anything that needs a
booted window: a `ToggleDialog` cannot be constructed outside one. Open
`examples/sample_demo` through the launcher and exercise the change.

CI (`.github/workflows/tests.yml`) runs `loft-edit doctor`,
`generate_schema.py --check`, the sample freshness diff, the convention
checker, the plugin build with its harnesses and the pytest suite on every
push to `main` and every pull request.

## Version-control rules

- No generated artifacts, with three gated exceptions: `airspace_schema.json`,
  the JOSM preset and the validator ignore file (regenerated and diffed in
  CI), and `examples/sample_demo` (regenerated and diffed in CI). Commit the
  regenerated files together with the change that caused them.
- The plugin jar is not committed. `plugin/dist/` and `plugin/build/` are
  ignored; the launcher builds the jar, and a release attaches it as an asset
  (see the release checklist).
- No ad-hoc projects in the tree. `examples/sample_demo` is the one maintained
  project. Create scratch projects with the start screen (they go to the
  ignored `workspace/`) or with `loft-edit init-scenario <dir>` outside the
  repository, and do not promote one to `examples/` without a review of its
  content.
- No outputs. `export/`, `outputs/`, `sim_outputs/`, `batch_runs/` and
  `network/backups/` under any example, and `runtime/` and `workspace/`, are
  ignored and stay that way.
- Images only compressed. Screenshots for the manual belong in the LOFT-Sim
  repository, as WebP or optimized PNG. Icons in `josm/icons/` are SVG.
- Line endings. `.gitattributes` stores text files with LF. The Windows
  launcher `loft-edit.cmd` is the one CRLF file. The POSIX launchers
  (`loft-edit.sh`, the `.desktop` entry, and every file under
  `launchers/LOFT-Edit.app/Contents/MacOS/`) must stay LF and keep their
  executable bit: a CR after `#!/bin/sh` makes the kernel look for an
  interpreter named `sh\r`, and the macOS bundle fails silently.
- Commit messages say what changed and why. When a change exists because of
  a simulator change, name the simulator commit or the vocabulary that moved.

## Release checklist

1. The checkout on the commit you intend to release; `loft-edit doctor`
   prints `Setup is usable.`; `python -m pytest -q` is green with
   `LOFT_EDIT_REQUIRE_JOSM_HARNESS=1`, so the harnesses ran rather than
   skipped.
2. Set `version` in `pyproject.toml` and `Plugin-Version` in
   `plugin/MANIFEST.MF` to the same value. `Plugin-Mainversion` must equal
   `plugin/josm_version.txt` (the build refuses a mismatch); raise both only
   after testing against the newer JOSM. Update `version` and `date-released`
   in `../CITATION.cff`.
3. `python dev-tools/generate_schema.py --check` passes and
   `python dev-tools/build_sample_demo.py` leaves the tree clean.
4. Build the release jar from a clean tree:
   `python plugin/build_plugin.py --force --test`, with
   `SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)` set so that `Plugin-Date`,
   and with it the jar, is reproducible. Record the jar's SHA-256 in the
   release notes.
5. Commit, tag `vX.Y.Z`, push the tag.
6. Create the GitHub release for the tag and attach
   `plugin/dist/loft-edit.jar` as `loft-edit.jar`. No release has carried the
   jar yet, so the README and the LOFT-Sim installation page say a JDK is
   required. With the first release that has the asset, add download steps
   for users without a JDK to both pages.
7. Update the manual on the LOFT-Sim site (`../doc/airspace-editor/`
   and `../doc/installation.md`) for anything the release changed for users, and
   publish the site.
8. If the release depends on a simulator change, say in the release notes
   which LOFT-Sim version or commit it requires.
