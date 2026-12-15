"""``loft-edit doctor``: diagnose this machine's editor setup, and say how to fix it.

WHY THIS EXISTS
---------------
The editor does not carry its own copy of the simulator's vocabulary. It
imports ``loft`` -- the LOFT-Sim Python package -- and authors network, demand
and configuration documents against whatever that package says the vocabulary
is. Which copy of ``loft`` a given machine imports is therefore not a detail:
it decides whether the files this editor writes will load in the simulator at
all.

Call that the BINDING. It has nothing to do with git: a checkout can be fully
up to date and pushed, and the binding still be wrong, because the binding is
about which directory ``import loft`` resolves to in THIS Python environment.

Three ways it goes wrong, in increasing order of nastiness:

1. ``loft`` is not installed. ``import loft`` raises, every tool fails at
   startup, and the cause is at least obvious.
2. ``loft`` is installed but STALE -- an old release, or an old checkout. The
   import succeeds and hands back an older vocabulary. Names that exist
   upstream appear to be missing.
3. ``loft`` is installed and points somewhere ELSE -- a leftover
   ``pip install -e`` still answering for a checkout that has since been
   superseded. The import succeeds, from a directory nobody is looking at.

Cases 2 and 3 are why this command exists. They present as "the simulator
removed that constant" when the truth is "your Python is reading a different
simulator", and acting on the first reading is how retired vocabulary gets
written back into the editor. Guessing a value to route around a failed import
is never the fix; repairing the binding is.

USAGE
-----
    loft-edit doctor            report, exit 0 only if usable
    loft-edit doctor --quiet    print only when something is wrong

Exit codes: 0 = usable, 1 = broken (each finding names its own fix).

STALE GENERATED ARTIFACTS are reported by regenerating them IN MEMORY through
``dev-tools/generate_schema.py`` and comparing - never by running the
generator, which used to be shelled out to with a flag it did not have and
rewrote the tracked files on every launch.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

from loft_edit import __version__
from loft_edit.paths import PLUGIN_JAR, REPO_ROOT

#: Names the editor imports through loft_edit/contract.py. If the binding is
#: stale, these are what go missing -- so the check is "can we actually read
#: every name we depend on", not merely "does import loft succeed".
#:
#: Keep this list honest: it is the contract, and a name that stops being
#: imported by the gate should stop being probed here.
REQUIRED_SIMULATOR_NAMES = {
    "loft.core.osm_schema": (
        "CANONICAL_NODE_TYPES",
        "CANONICAL_WAY_TYPES",
        "ROUTE_RELATION_TYPE",
        "LEGACY_ROUTE_RELATION_TYPE",
        "RETIRED_NETWORK_TAGS_BY_KIND",
        "SEMANTIC_ID_TAG_BY_KIND",
    ),
    "loft.core.smoothing": (
        "CANONICAL_SMOOTHING_METHODS",
        "DEFAULT_RESOLUTION",
        "smooth_path",
    ),
    # The frame every editor-side distance is measured in. One projection, the
    # simulator's; the editor's own <bounds>-anchored copy is gone, because a
    # number that predicts the simulator cannot be measured in another frame.
    "loft.core.projection": ("projection_from_osm_root",),
    # LOFT-V-S08 predicts what the planner will DO, by calling the planner.
    # Corridor/Node carry the 3-D arc-length parameterisation its curvature
    # sampling walks; a stand-in for them reads a slanted corridor 10 % fast.
    "loft.core.infrastructure": ("Corridor", "Node", "NodeType"),
    "loft.mission.speed_profile": ("RouteSpeedProfilePlanner",),
    "loft.config.loader": (
        "DEFAULT_DEMAND_CONFIG",
        "DEFAULT_SIMULATION_CONFIG",
        "FLOW_IDENTITY_KEY",
        "FLOW_PATH_KEYS",
        "INPUT_FILE_LIST_SEPARATOR",
        "OUTPUT_KINDS",
        "OUTPUT_PATH_KEY",
        "OUTPUT_WINDOW_KEYS",
        "flow_defaults",
        "get_vehicle_types",
        "split_input_file_list",
    ),
    "loft.environment.infrastructure": (
        "SITE_NODE_TYPE_DIMENSIONS",
        "derive_infrastructure_support",
    ),
    "loft.models.vehicle": ("BUILTIN_VEHICLE_PROFILES",),
}

#: Values whose SPELLING the editor writes into every file it emits. A binding
#: that resolves but disagrees here produces documents the simulator rejects,
#: so they are asserted rather than merely read. Each entry is
#: ``(module, name, expected)``.
#:
#: These are the exact values a past revision of the import gate guessed --
#: two of them swapped -- when it replaced hard imports with getattr defaults.
PINNED_VOCABULARY = (
    ("loft.core.osm_schema", "ROUTE_RELATION_TYPE", "air_route"),
    ("loft.core.osm_schema", "LEGACY_ROUTE_RELATION_TYPE", "route"),
    ("loft.config.loader", "INPUT_FILE_LIST_SEPARATOR", ","),
    ("loft.config.loader", "OUTPUT_PATH_KEY", "file"),
    ("loft.config.loader", "FLOW_IDENTITY_KEY", "flow_id"),
)

#: Flow path keys the simulator must expose. ``route``/``routes`` are the
#: AUTHORED reference spelling; ``route_id``/``route_ids`` are the retired one
#: and must not appear.
EXPECTED_FLOW_PATH_KEYS = {
    "flow_id", "origin", "destination", "routing_mode",
    "route", "routes", "route_distribution",
}

#: The third-party packages the editor itself imports (the simulator pulls in
#: its own). Checked separately from the simulator so that "networkx is
#: missing" and "loft-sim is missing" are two findings, not one.
THIRD_PARTY_PACKAGES = ("networkx", "numpy", "shapely")


class Report:
    """Findings, each carrying its own remedy.

    Two severities, and the line between them is narrow on purpose. A PROBLEM
    is something that makes this editor write files the simulator will not
    read: no binding, a stale binding, a vocabulary mismatch, stale generated
    artifacts. Only those stop the editor from opening, because only those
    corrupt its output.

    Everything else is a WARNING. It is reported, it is not a gate. An
    environment that is unusual but produces correct files is not a reason to
    refuse to open -- a check that blocks on those trains people to bypass it,
    and then it is not protecting anything.
    """

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.problems: list[tuple[str, str]] = []
        self.warnings: list[tuple[str, str]] = []

    def info(self, label: str, value: str) -> None:
        self.lines.append(f"  {label:<22} {value}")

    def ok(self, message: str) -> None:
        self.lines.append(f"  OK    {message}")

    def fail(self, message: str, fix: str) -> None:
        self.lines.append(f"  FAIL  {message}")
        self.problems.append((message, fix))

    def warn(self, message: str, fix: str) -> None:
        self.lines.append(f"  WARN  {message}")
        self.warnings.append((message, fix))


def _declared_python_floor() -> tuple[int, int] | None:
    """The simulator's own ``requires-python`` floor, or None if unreadable.

    Read rather than hard-coded: a copy of the number here is a second place
    to update, and the two would disagree the first time the floor moves.
    Installed metadata first, then the pinned checkout's pyproject.toml, which
    covers the normal layout (the editor inside the simulator repository).
    """
    raw = ""
    try:
        from importlib.metadata import metadata  # noqa: PLC0415

        raw = metadata("loft-sim").get("Requires-Python", "") or ""
    except Exception:  # noqa: BLE001 - absent distribution is the normal case
        raw = ""
    if not raw:
        try:
            from loft_edit import contract  # noqa: PLC0415

            root = contract.SIMULATOR_ROOT
        except Exception:  # noqa: BLE001
            root = None
        if root is not None:
            try:
                raw = (root / "pyproject.toml").read_text(encoding="utf-8")
                match = re.search(r'requires-python\s*=\s*"([^"]+)"', raw)
                raw = match.group(1) if match else ""
            except OSError:
                raw = ""
    match = re.search(r">=\s*(\d+)\.(\d+)", raw)
    return (int(match.group(1)), int(match.group(2))) if match else None


def _python_version(report: Report) -> None:
    version = ".".join(str(part) for part in sys.version_info[:3])
    report.info("Python", f"{version}  ({sys.executable})")
    report.info("loft-edit", f"{__version__}  (repository {REPO_ROOT})")
    floor = _declared_python_floor()
    if floor is None or sys.version_info[:2] >= floor:
        return
    # A WARNING, not a gate. Running under the declared floor is unsupported
    # and worth saying out loud, but it does not by itself make the editor
    # write anything wrong -- the vocabulary checks below are what decide
    # that. Blocking here once refused to open an editor whose binding and
    # vocabulary were both correct.
    report.warn(
        f"Python {version} is below the simulator's declared floor "
        f"({floor[0]}.{floor[1]}+); this combination is untested",
        "The editor still opens, and the vocabulary checks below are what\n"
        "  decide whether its output is correct. To move to a supported\n"
        "  interpreter, create a 3.12+ environment and point\n"
        "  LOFT_EDIT_PYTHON at it.",
    )


def _third_party(report: Report) -> None:
    missing = [
        name for name in THIRD_PARTY_PACKAGES
        if importlib.util.find_spec(name) is None
    ]
    if missing:
        report.fail(
            "missing Python packages: " + ", ".join(missing),
            "  python -m pip install -e .. -e .   (from the editor/ folder)",
        )
    else:
        report.ok("third-party packages present")


def _pip_record() -> str:
    """What pip thinks loft-sim is, for the report. Never fatal on its own."""
    try:
        out = subprocess.run(
            [sys.executable, "-m", "pip", "show", "loft-sim"],
            capture_output=True, text=True, timeout=60,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return "<pip unavailable>"
    fields = {}
    for line in out.splitlines():
        if ": " in line:
            key, _, value = line.partition(": ")
            fields[key.strip()] = value.strip()
    if not fields:
        # Legitimate whenever the binding comes from the containing-repository
        # rule or LOFT_SIM_PATH: the package is imported by path, never installed.
        return "not installed (the binding is by path; see below)"
    editable = fields.get("Editable project location")
    where = editable or fields.get("Location", "?")
    kind = "editable ->" if editable else "site-packages"
    return f"{fields.get('Version', '?')}  ({kind} {where})"


def _binding(report: Report) -> bool:
    """Resolve the binding through the real gate and report what it found."""
    try:
        from loft_edit import contract  # noqa: PLC0415
    except SystemExit as exc:
        # The gate's own message is the actionable one; it already names the
        # pinned checkout, the resolved package and every way to reconcile.
        report.fail("the simulator import gate refused to start", str(exc))
        return False
    except Exception as exc:  # pragma: no cover - unexpected import failure
        report.fail(
            f"loft_edit/contract.py failed to import: {exc!r}",
            "This is not a configuration problem. Report the traceback.",
        )
        return False

    root = contract.SIMULATOR_ROOT
    package = contract.SIMULATOR_PACKAGE
    report.info("pip record", _pip_record())
    report.info("pinned checkout", str(root) if root else "<none: using installed>")
    report.info("imported from", str(package or "<unknown>"))
    if os.environ.get("LOFT_SIM_PATH"):
        report.info("LOFT_SIM_PATH", os.environ["LOFT_SIM_PATH"])

    import loft  # noqa: PLC0415

    report.info("loft version", getattr(loft, "__version__", "<unset>"))
    report.ok("the editor and the simulator are bound to one checkout")
    return True


STALE_FIX = (
    "The binding resolves but the simulator behind it is STALE: it does not\n"
    "  carry names this editor depends on. Update the checkout it points at:\n"
    "    git pull   (the editor and the simulator are one repository)\n"
    "  or re-install from the lab repository (see README, Build and installation).\n"
    "  Do NOT work around a missing name with a default value: the editor\n"
    "  writes these spellings into every file it emits, so a guess becomes a\n"
    "  document the simulator refuses to load."
)


def _vocabulary(report: Report) -> None:
    """Read every name the gate depends on, then assert the written spellings.

    A stale binding usually imports fine and fails HERE, which is the whole
    point: "import loft succeeded" is not evidence that the vocabulary matches.
    """
    missing: list[str] = []
    for module_name, names in REQUIRED_SIMULATOR_NAMES.items():
        try:
            module = importlib.import_module(module_name)
        except ImportError as exc:
            missing.append(f"{module_name} ({exc})")
            continue
        for name in names:
            if not hasattr(module, name):
                missing.append(f"{module_name}.{name}")

    if missing:
        report.fail(
            f"{len(missing)} simulator name(s) the editor needs are missing: "
            + ", ".join(missing[:6])
            + (" ..." if len(missing) > 6 else ""),
            STALE_FIX,
        )
        return
    report.ok(f"all {sum(len(v) for v in REQUIRED_SIMULATOR_NAMES.values())} contract names resolve")

    wrong: list[str] = []
    for module_name, name, expected in PINNED_VOCABULARY:
        actual = getattr(importlib.import_module(module_name), name, "<missing>")
        if actual != expected:
            wrong.append(f"{name}={actual!r} (expected {expected!r})")

    flow_keys = set(getattr(importlib.import_module("loft.config.loader"), "FLOW_PATH_KEYS", ()))
    if flow_keys != EXPECTED_FLOW_PATH_KEYS:
        wrong.append(
            "FLOW_PATH_KEYS="
            + repr(sorted(flow_keys))
            + f" (expected {sorted(EXPECTED_FLOW_PATH_KEYS)})"
        )

    if wrong:
        report.fail(
            "the bound simulator disagrees on written vocabulary: " + "; ".join(wrong),
            STALE_FIX,
        )
    else:
        report.ok("written vocabulary matches (route relation type, flow path keys, separators)")


#: How to rebuild the generated files.
GENERATOR_FIX = (
    "  python dev-tools/generate_schema.py\n"
    "  python dev-tools/build_sample_demo.py\n"
    "  then review and commit the regenerated files."
)

#: When the generator cannot even run. The usual cause is a damaged committed
#: schema (the generator reads it to carry the vehicle_profiles list forward),
#: so it has to be restored before it can be regenerated.
GENERATOR_ERROR_FIX = (
    "  If src/loft_edit/resources/schema/airspace_schema.json is damaged (for\n"
    "  example left with merge-conflict markers), restore it first:\n"
    "    git checkout -- src/loft_edit/resources/schema/airspace_schema.json\n"
    "  then regenerate:\n"
    "  " + GENERATOR_FIX.replace("\n", "\n  ")
)


def _load_generator():
    """Import ``dev-tools/generate_schema.py`` as a module, or None if absent.

    dev-tools/ is not part of the installed package, so it is loaded by path.
    Nothing in it runs on import; only :func:`drift` is called, and that writes
    nothing.
    """
    generator = REPO_ROOT / "dev-tools" / "generate_schema.py"
    if not generator.is_file():
        return None
    spec = importlib.util.spec_from_file_location("loft_edit_generate_schema", generator)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _generated_artifacts(report: Report) -> None:
    """The schema, the preset and the ignore file are GENERATED from the bound
    simulator.

    A correct binding with stale generated files still ships the old
    vocabulary to JOSM, because the tagging preset IS the attribute panel. The
    comparison is in memory: regenerate, compare, report. Nothing is written.
    """
    # The generator runs IN THIS PROCESS, so anything it raises - a corrupt or
    # merge-conflicted airspace_schema.json is a JSONDecodeError - would
    # otherwise end the doctor (and the launcher's `doctor --quiet` gate) with
    # a raw traceback instead of a numbered problem and its fix.
    try:
        generator = _load_generator()
    except SystemExit as exc:
        report.fail("the schema generator refused to run", str(exc))
        return
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed
        report.fail(
            f"the schema generator could not run: {type(exc).__name__}: {exc}",
            GENERATOR_ERROR_FIX,
        )
        return
    if generator is None:
        report.info("generated files", "not checked (no dev-tools/ in this install)")
        return
    try:
        stale = generator.drift()
    except SystemExit as exc:
        report.fail("the schema generator refused to run", str(exc))
        return
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed
        report.fail(
            f"the schema generator could not run: {type(exc).__name__}: {exc}",
            GENERATOR_ERROR_FIX,
        )
        return
    if not stale:
        report.ok("the generated schema, JOSM preset and ignore file are current for this simulator")
        return
    report.fail(
        "the generated schema and JOSM preset are stale for this simulator: "
        + ", ".join(str(Path(path).name) for path in stale),
        GENERATOR_FIX,
    )


def _plugin_jar(report: Report) -> None:
    if PLUGIN_JAR.is_file():
        report.ok(f"plugin jar present ({PLUGIN_JAR.relative_to(REPO_ROOT).as_posix()})")
        return
    # A WARNING: the launcher builds the jar on first launch when a JDK is
    # available, and a missing jar does not make the editor write anything
    # wrong - it only means JOSM has no LOFT menu yet.
    report.warn(
        "the JOSM plugin jar has not been built yet",
        "  The launcher builds it on first launch when a JDK is available, or run\n"
        "  python plugin/build_plugin.py\n"
        "  Without a JDK, save the loft-edit.jar of a release as plugin/dist/loft-edit.jar.",
    )


def run_doctor(*, quiet: bool = False) -> int:
    report = Report()
    report.lines.append("LOFT-Edit -- doctor")
    report.lines.append("")
    _python_version(report)
    _third_party(report)
    report.lines.append("")
    if _binding(report):
        _vocabulary(report)
        if not report.problems:
            _generated_artifacts(report)
    _plugin_jar(report)

    if report.problems and quiet:
        print("\n".join(report.lines))
    elif not quiet:
        print("\n".join(report.lines))

    if report.warnings and not (quiet and not report.problems):
        for message, fix in report.warnings:
            print("")
            print(f"warning: {message}")
            print(fix if fix.startswith(" ") or "\n" in fix else f"  {fix}")

    if report.problems:
        print("")
        print(f"{len(report.problems)} problem(s) found.")
        for index, (message, fix) in enumerate(report.problems, start=1):
            print("")
            print(f"[{index}] {message}")
            print(fix if fix.startswith(" ") or "\n" in fix else f"  {fix}")
        print("")
        print(
            "Until these are resolved, files this editor writes may not load in\n"
            "the simulator. Fix the setup rather than adjusting the editor to\n"
            "match a broken one."
        )
        return 1

    if not quiet:
        print("")
        print(
            "Setup is usable."
            + (f"  ({len(report.warnings)} warning(s) above.)" if report.warnings else "")
        )
    return 0
