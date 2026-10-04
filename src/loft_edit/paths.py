"""Where things are: the repository root, the runtime folder, the package data.

This module is deliberately free of project imports so that every other module
(including the simulator import gate, :mod:`loft_edit.contract`) can import it
without a cycle.

Two kinds of location are distinguished here, and the distinction is the whole
point of the module:

* **Package data** - files shipped INSIDE the ``loft_edit`` package
  (``resources/``): the generated schema JSON, the validation thresholds, the
  icons. They are reached through :mod:`importlib.resources`, so they are found
  wherever the package is installed.
* **Repository files** - everything that lives in the checkout beside the
  package rather than inside it: ``josm/`` (presets, styles, validator rules,
  icons), ``plugin/`` (the JOSM plugin and its jar), ``examples/``,
  ``launchers/`` and the git-ignored ``runtime/`` folder the launcher writes.
  These are reached through :data:`REPO_ROOT`.

The editor is normally installed editable from its checkout, so both resolve to
the same tree; the split matters when it is not.
"""

from __future__ import annotations

import os
from importlib import resources
from pathlib import Path

#: Environment variable that pins the repository root explicitly. Needed only
#: when the package is installed non-editable AND the process is not started
#: from the checkout (the JOSM plugin starts every subprocess with the checkout
#: as its working directory, which the discovery below honours).
REPO_ROOT_ENV_VAR = "LOFT_EDIT_REPO"


def _looks_like_repo_root(candidate: Path) -> bool:
    return (candidate / "pyproject.toml").is_file() and (candidate / "josm").is_dir()


def _discover_repo_root() -> Path:
    override = os.environ.get(REPO_ROOT_ENV_VAR, "").strip().strip('"')
    if override:
        return Path(override).expanduser().resolve()
    # src layout: <repo>/src/loft_edit/paths.py
    from_package = Path(__file__).resolve().parents[2]
    if _looks_like_repo_root(from_package):
        return from_package
    cwd = Path.cwd().resolve()
    for directory in (cwd, *cwd.parents):
        if _looks_like_repo_root(directory):
            return directory
    return from_package


#: The repository root: the directory holding ``josm/``, ``plugin/``,
#: ``examples/`` and the launcher-written ``runtime/``. Computed once.
REPO_ROOT: Path = _discover_repo_root()

RUNTIME_ROOT = REPO_ROOT / "runtime"
JOSM_DIR = REPO_ROOT / "josm"
JOSM_ICONS_DIR = JOSM_DIR / "icons"
JOSM_PRESET = JOSM_DIR / "presets" / "loft_airspace_presets.xml"
JOSM_STYLE = JOSM_DIR / "styles" / "loft_airspace.mapcss"
JOSM_VALIDATOR = JOSM_DIR / "validator" / "loft_airspace.validator.mapcss"
JOSM_IGNORE_TAGS = JOSM_DIR / "validator" / "loft_airspace.ignoretags.cfg"

PLUGIN_DIR = REPO_ROOT / "plugin"
#: Where the Java plugin build drops the jar. The plugin id is ``loft-edit``.
PLUGIN_JAR = PLUGIN_DIR / "dist" / "loft-edit.jar"
#: The JOSM version the plugin is built against and the launcher's generated
#: profile declares. ONE constant, read by both sides from this file.
JOSM_VERSION_FILE = PLUGIN_DIR / "josm_version.txt"
#: Used only when the file above has not been created yet.
DEFAULT_JOSM_VERSION = "19481"

EXAMPLES_DIR = REPO_ROOT / "examples"
SAMPLE_SCENARIO = EXAMPLES_DIR / "sample_demo"
DEFAULT_SAMPLE_NETWORK = SAMPLE_SCENARIO / "network" / "airspace_network.osm"
#: Where the desktop launcher creates new user projects. Git-ignored.
WORKSPACE_DIR = REPO_ROOT / "workspace"

DEFAULT_BACKGROUND_OSM_NAME = "ann_arbor_north_campus.osm"


def resource_path(*parts: str) -> Path:
    """A file under ``loft_edit/resources`` as a filesystem path.

    The package is installed as a regular directory (never a zip), so the
    traversable returned by :func:`importlib.resources.files` is a real path.
    """
    root = resources.files("loft_edit").joinpath("resources")
    return Path(str(root.joinpath(*parts)))


SCHEMA_JSON = resource_path("schema", "airspace_schema.json")
VALIDATION_THRESHOLDS_JSON = resource_path("schema", "validation_thresholds.json")
EDITOR_ICON_PNG = resource_path("icons", "loft-edit-256.png")
CONTROL_PANEL_ICON_ICO = resource_path("icons", "control-panel-icon.ico")
CONTROL_PANEL_ICON_PNG = resource_path("icons", "control-panel-icon.png")


def josm_version() -> str:
    """The pinned JOSM version, from ``plugin/josm_version.txt``."""
    try:
        text = JOSM_VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return DEFAULT_JOSM_VERSION
    return text or DEFAULT_JOSM_VERSION


def repo_display_path(value: object) -> str:
    """A path as the editor's logs SHOW it: relative to the repository when it
    is inside it, absolute when it is not.

    Every consumer of these logs runs its commands from the repository root --
    the project launcher's worker (``cwd=REPO_ROOT``), the JOSM plugin's
    ``ProcessBuilder`` (``cwd = loft.edit.repo``) and this repository's own
    JOSM launcher -- so the repository-relative spelling is the spelling the
    process that ran the command actually saw, and an echoed command line can
    be re-run by pasting it into a shell opened at the repository root.

    A path OUTSIDE the repository stays absolute instead of being climbed out
    of with ``..``: an interpreter in a Conda environment rendered as
    ``..\\..\\..\\anaconda3\\envs\\x\\python.exe`` is longer than its absolute
    path and anchored to a directory the reader cannot see.

    DISPLAY ONLY. Never hand the result to a subprocess, write it into a config
    file, or emit it on a machine-readable line.
    """
    text = str(value)
    try:
        path = Path(text)
        if not path.is_absolute():
            return text
        return str(path.resolve().relative_to(REPO_ROOT))
    except (ValueError, OSError):
        return text


def repo_display_command(cmd) -> str:
    """The ``$`` echo line for a command that is about to run.

    Only the DISPLAY is shortened; the argument list handed to the subprocess
    keeps its absolute paths.
    """
    return "$ " + " ".join(repo_display_path(part) for part in cmd)


def repo_relative(path: Path) -> str:
    """A repository-relative POSIX spelling for a scenario manifest.

    The counterpart of :func:`repo_display_path` that IS written into a file
    (``scenario.json``). Absolute when the path is outside the repository, so
    it is for REPOSITORY files only (``josm/...``); package data goes through
    :func:`package_data_reference`.
    """
    try:
        return Path(path).resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return Path(path).resolve().as_posix()


def package_data_reference(path: Path) -> str:
    """How a manifest names a file under ``loft_edit/resources``. Never absolute.

    Repository-relative (``src/loft_edit/resources/...``) when the package is
    installed editable from this checkout, which is the normal case. A
    non-editable install puts package data in site-packages, outside the
    repository, and :func:`repo_relative` would then write an absolute path -
    one that names the user's profile directory - into every scenario and
    exported package people share. The package-relative spelling
    (``loft_edit/resources/...``) is written instead.
    """
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        pass
    package_root = Path(str(resources.files("loft_edit"))).resolve()
    try:
        return (Path("loft_edit") / resolved.relative_to(package_root)).as_posix()
    except ValueError:
        return resolved.name
