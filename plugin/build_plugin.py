#!/usr/bin/env python3
"""Build the LOFT-Edit JOSM plugin jar: ``plugin/dist/loft-edit.jar``.

No Gradle, no Maven: ``javac`` against the JOSM jar, the panel icons staged in,
and the jar assembled by Python's ``zipfile`` with a fixed entry order and fixed
timestamps so two builds of the same sources are byte-identical.

    python plugin/build_plugin.py             build if stale
    python plugin/build_plugin.py --force     rebuild
    python plugin/build_plugin.py --test      also compile and run the runtime harnesses
    python plugin/build_plugin.py --josm-jar PATH

The JDK (17 or newer) is found in this order: ``JAVAC``, ``JAVA_HOME``, a JDK
under ``runtime/jdk*``, the environments of the interpreters the editor uses
(the running one, ``CONDA_PREFIX``, ``LOFT_EDIT_PYTHON`` and the one recorded in
``runtime/python_environment.json``), ``javac`` on ``PATH``, every conda
installation's environments, and the usual system JDK folders. See
:func:`javac_candidates`.

The JOSM jar is found in this order: ``--josm-jar``, the ``JOSM_JAR`` environment
variable, a local JOSM install, ``runtime/josm/``, and finally a download of the
pinned revision (``plugin/josm_version.txt``) from josm.openstreetmap.de.

Exit codes: 0 ok, 2 usage, 3 no JDK, 4 no JOSM jar, 5 compile error, 6 harness
failure, 7 the jar is locked by a running JOSM.

This file is also imported by path from ``tests/test_josm_plugin_runtime.py``,
which reuses the discovery, compile and harness helpers below.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent
REPO_ROOT = PLUGIN_DIR.parent
SRC_MAIN = PLUGIN_DIR / "src" / "main" / "java"
SRC_TEST = PLUGIN_DIR / "src" / "test" / "java"
BUILD_DIR = PLUGIN_DIR / "build"
CLASSES_DIR = BUILD_DIR / "classes"
TEST_CLASSES_DIR = BUILD_DIR / "test-classes"
CLASSPATH_DIR = BUILD_DIR / "classpath"
DIST_DIR = PLUGIN_DIR / "dist"
PLUGIN_ID = "loft-edit"
PLUGIN_JAR = DIST_DIR / f"{PLUGIN_ID}.jar"
MANIFEST = PLUGIN_DIR / "MANIFEST.MF"
JOSM_VERSION_FILE = PLUGIN_DIR / "josm_version.txt"
RUNTIME_JOSM_DIR = REPO_ROOT / "runtime" / "josm"
ICONS_DIR = REPO_ROOT / "josm" / "icons"

JOSM_DOWNLOAD_BASE = "https://josm.openstreetmap.de/download/"

EXIT_USAGE = 2
EXIT_NO_JDK = 3
EXIT_NO_JOSM = 4
EXIT_COMPILE = 5
EXIT_HARNESS = 6
EXIT_LOCKED = 7

#: Icons for the plugin's dockable panels and sidebar buttons, bundled into the
#: jar at ``images/dialogs/<name>`` so JOSM's ``ImageProvider("dialogs", name)``
#: resolves them through the plugin class loader. ``SideButton(Action)`` refuses
#: to build without an icon, so the report glyph is load-bearing.
PANEL_ICONS = (
    "loft_schema.svg",
    "loft_demand.svg",
    "loft_locate.svg",
    "loft_auto_split.svg",
    "loft_validation_report.svg",
)
PANEL_ICON_JAR_DIR = "images/dialogs"

#: The runtime harnesses, by main class. Each prints PASS/FAIL lines, ``ALL
#: PASS`` on success, and exits non-zero on any failure.
HARNESSES = (
    "org.loftsim.edit.NativeValidationHarness",
    "org.loftsim.edit.DemandMirrorHarness",
    "org.loftsim.edit.PresetValueProbe",
    "org.loftsim.edit.PanelIconHarness",
)

#: Fixed timestamp for every jar entry (the ZIP epoch), so the jar is reproducible.
ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


class BuildError(SystemExit):
    def __init__(self, code: int, message: str) -> None:
        print(f"error: {message}", file=sys.stderr)
        self.message = message
        super().__init__(code)


# ---------------------------------------------------------------------------
# Toolchain discovery
# ---------------------------------------------------------------------------

#: The oldest JDK whose javac accepts ``--release 17``.
MIN_JDK_MAJOR = 17

#: The interpreter the desktop launcher recorded for the editor (key
#: ``python``). Read as JSON, never by importing ``loft_edit``: the build must
#: work in a checkout whose package is not installed.
SELECTED_PYTHON_FILE = REPO_ROOT / "runtime" / "python_environment.json"

#: Folder names of the common conda distributions, looked for under the home
#: directory and the platform's shared install roots.
CONDA_DIST_NAMES = ("anaconda3", "miniconda3", "miniforge3", "mambaforge", "micromamba")


def _env_path(name: str) -> Path | None:
    raw = (os.environ.get(name) or "").strip().strip('"')
    return Path(raw).expanduser() if raw else None


def _path_key(path) -> str:
    return str(path).lower() if sys.platform == "win32" else str(path)


def _dedupe(paths):
    seen = set()
    out = []
    for path in paths:
        key = _path_key(path)
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out


def _exe(name: str) -> str:
    return f"{name}.exe" if sys.platform == "win32" else name


def _env_root_of(python: Path) -> Path:
    """The environment folder an interpreter belongs to: ``<env>/python.exe``
    (conda on Windows), ``<env>/Scripts/python.exe`` (a venv on Windows) or
    ``<env>/bin/python`` (everything else)."""
    parent = python.parent
    return parent.parent if parent.name.lower() in ("bin", "scripts") else parent


def _selected_python() -> Path | None:
    """The interpreter recorded in ``runtime/python_environment.json``, if any."""
    try:
        data = json.loads(SELECTED_PYTHON_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    raw = str(data.get("python", "") or "").strip() if isinstance(data, dict) else ""
    return Path(raw).expanduser() if raw else None


def _interpreter_prefixes() -> list[Path]:
    """Environment folders of the interpreters this editor is known to use:
    the active conda environment, the running interpreter and the installation
    it was created from, the ``LOFT_EDIT_PYTHON`` interpreter, and the one
    recorded in ``runtime/python_environment.json``."""
    prefixes: list[Path] = []
    conda = _env_path("CONDA_PREFIX")
    if conda:
        prefixes.append(conda)
    prefixes.append(Path(sys.prefix))
    if getattr(sys, "base_prefix", ""):
        prefixes.append(Path(sys.base_prefix))
    for python in (_env_path("LOFT_EDIT_PYTHON"), _selected_python()):
        if python is not None and python.is_absolute():
            prefixes.append(_env_root_of(python))
    return _dedupe(prefixes)


def _prefix_bin_dirs(prefix: Path) -> list[Path]:
    """Where an environment keeps a JDK: conda-forge's ``openjdk`` installs into
    ``Library/bin`` on Windows and ``bin`` (linked from ``lib/jvm/bin``) elsewhere."""
    dirs = [prefix / "bin"]
    if sys.platform == "win32":
        dirs += [prefix / "Library" / "bin", prefix / "Library" / "lib" / "jvm" / "bin"]
    else:
        dirs.append(prefix / "lib" / "jvm" / "bin")
    return dirs


def _conda_roots(prefixes: list[Path]) -> list[Path]:
    """Conda installations on this machine: the ones the known interpreters live
    in, the one ``CONDA_EXE`` names, and the standard install folders."""
    roots: list[Path] = []
    for prefix in prefixes:
        if prefix.parent.name.lower() == "envs":
            roots.append(prefix.parent.parent)
        elif (prefix / "conda-meta").is_dir():
            roots.append(prefix)
    conda_exe = _env_path("CONDA_EXE")  # <root>/Scripts/conda.exe or <root>/bin/conda
    if conda_exe:
        roots.append(conda_exe.parent.parent)
    bases = [Path.home()]
    if sys.platform == "win32":
        bases += [p for p in (_env_path("LOCALAPPDATA"), _env_path("ProgramData")) if p]
    else:
        bases += [Path("/opt"), Path("/usr/local")]
    for base in bases:
        roots.extend(base / name for name in CONDA_DIST_NAMES)
    # `conda create -n` puts environments here when the installation itself is
    # not writable; the folder holds envs/ and no base environment.
    roots.append(Path.home() / ".conda")
    return [root for root in _dedupe(roots) if root.is_dir()]


def _conda_bin_dirs(root: Path) -> list[Path]:
    """The base environment's JDK folders, then every ``envs/*`` environment's."""
    dirs = _prefix_bin_dirs(root)
    envs = root / "envs"
    if envs.is_dir():
        for env in sorted((p for p in envs.iterdir() if p.is_dir()), key=_path_key):
            dirs += _prefix_bin_dirs(env)
    return dirs


def _system_jdk_bin_dirs() -> list[Path]:
    dirs: list[Path] = []
    if sys.platform == "darwin":
        dirs += [Path("/opt/homebrew/opt/openjdk/bin"), Path("/usr/local/opt/openjdk/bin")]
        dirs += sorted(Path("/Library/Java/JavaVirtualMachines").glob("*/Contents/Home/bin"))
    elif sys.platform == "win32":
        for root in (r for r in (_env_path("ProgramFiles"), _env_path("ProgramFiles(x86)")) if r):
            for vendor in ("Eclipse Adoptium", "Java", "Microsoft", "Zulu", "Amazon Corretto"):
                dirs += sorted((root / vendor).glob("*/bin"))
        dirs += sorted((Path.home() / "scoop" / "apps").glob("*/current/bin"))
    else:
        dirs += sorted(Path("/usr/lib/jvm").glob("*/bin"))
    return dirs


def javac_candidates() -> list[tuple[Path, str]]:
    """Every ``javac`` the build would try, with where it came from, in order:

    1. ``JAVAC``, then ``JAVA_HOME/bin``;
    2. a JDK unpacked under ``runtime/jdk*``;
    3. the environments of the known interpreters (``CONDA_PREFIX``, the running
       interpreter and its base installation, ``LOFT_EDIT_PYTHON``, and the
       interpreter recorded in ``runtime/python_environment.json``);
    4. ``javac`` on ``PATH``;
    5. every conda installation's base and ``envs/*`` environments
       (``Library/bin`` and ``bin``): the installations those interpreters belong
       to, ``CONDA_EXE``'s, and ``anaconda3`` / ``miniconda3`` / ``miniforge3`` /
       ``mambaforge`` / ``micromamba`` under the home directory and under
       ``%LOCALAPPDATA%`` / ``%ProgramData%`` (Windows) or ``/opt`` /
       ``/usr/local`` (elsewhere), plus ``~/.conda``;
    6. system JDK folders (Adoptium, Microsoft, Zulu, Corretto, Homebrew,
       ``/Library/Java``, ``/usr/lib/jvm``).

    A candidate older than JDK 17 is skipped with a note, so an old JDK early in
    the list cannot hide a usable one later in it.
    """
    javac = _exe("javac")
    found: list[tuple[Path, str]] = []
    explicit = _env_path("JAVAC")
    if explicit:
        found.append((explicit, "JAVAC"))
    java_home = _env_path("JAVA_HOME")
    if java_home:
        found.append((java_home / "bin" / javac, "JAVA_HOME"))
    found += [(d / javac, "runtime/") for d in sorted((REPO_ROOT / "runtime").glob("jdk*/bin"))]
    prefixes = _interpreter_prefixes()
    for prefix in prefixes:
        found += [(d / javac, "Python environment") for d in _prefix_bin_dirs(prefix)]
    on_path = shutil.which("javac")
    if on_path:
        found.append((Path(on_path), "PATH"))
    for root in _conda_roots(prefixes):
        found += [(d / javac, f"conda installation {root}") for d in _conda_bin_dirs(root)]
    found += [(d / javac, "system JDK") for d in _system_jdk_bin_dirs()]
    unique: dict[str, tuple[Path, str]] = {}
    for path, origin in found:
        unique.setdefault(_path_key(path), (path, origin))
    return list(unique.values())


@functools.lru_cache(maxsize=None)
def jdk_major_version(javac: str) -> int | None:
    """The major version ``javac -version`` reports, or None if it does not run."""
    try:
        completed = subprocess.run([javac, "-version"], capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"javac\s+(\d+)(?:\.(\d+))?", completed.stdout + completed.stderr)
    if not match:
        return None
    major = int(match.group(1))
    return int(match.group(2)) if major == 1 and match.group(2) else major  # 1.8 -> 8


@functools.lru_cache(maxsize=None)
def find_jdk() -> Path | None:
    """The ``javac`` of the first JDK 17+ in :func:`javac_candidates` order, or None."""
    for path, origin in javac_candidates():
        if not path.is_file():
            continue
        major = jdk_major_version(str(path))
        if major is not None and major >= MIN_JDK_MAJOR:
            return path.resolve()
        why = "it does not run" if major is None else f"it is JDK {major}"
        print(f"note: skipping {path} ({origin}): {why}; JDK {MIN_JDK_MAJOR}+ is required.",
              file=sys.stderr)
    return None


def find_java_tool(name: str) -> str | None:
    """Absolute path of ``javac``/``java``/``jar``, or None when no JDK 17+ is found.

    Every tool comes from the SAME JDK as ``javac``, so the harnesses never run on
    a different Java than the one that compiled them. ``JAVA`` (or ``JAR``) still
    overrides that one tool.
    """
    javac = find_jdk()
    if name == "javac":
        return str(javac) if javac else None
    override = _env_path(name.upper())
    if override and override.is_file():
        return str(override.resolve())
    if javac is None:
        return None
    sibling = javac.parent / _exe(name)
    return str(sibling) if sibling.is_file() else None


def _josm_jar_names() -> list[str]:
    return ["josm-custom.jar", "josm-tested.jar", "josm-latest.jar", "josm.jar"]


def _local_josm_candidates() -> list[Path]:
    candidates: list[Path] = []
    roots: list[Path] = []
    for name in ("JOSM_HOME", "JOSM_APP"):
        value = _env_path(name)
        if value:
            roots.append(value)
    if sys.platform == "darwin":
        roots.extend([Path("/Applications/JOSM_24_arm64.app"), Path("/Applications/JOSM.app")])
        for root in roots:
            candidates.append(root / "Contents" / "app" / "josm-custom.jar")
            candidates.extend(root / n for n in _josm_jar_names())
    elif sys.platform == "win32":
        roots.append(REPO_ROOT / "runtime" / "JOSM")
        for env, sub in (("ProgramFiles", "JOSM"), ("ProgramFiles(x86)", "JOSM"),
                         ("LOCALAPPDATA", "Programs/JOSM"), ("LOCALAPPDATA", "JOSM")):
            base = _env_path(env)
            if base:
                roots.append(base.joinpath(*sub.split("/")))
        for root in roots:
            for n in _josm_jar_names():
                candidates.extend([root / n, root / "app" / n, root / "lib" / n])
    else:
        roots.extend([Path("/usr/share/josm"), Path("/usr/local/share/josm"),
                      Path.home() / ".local" / "share" / "josm"])
        for root in roots:
            candidates.extend(root / n for n in _josm_jar_names())
    return _dedupe(candidates)


def pinned_josm_revision() -> str:
    try:
        text = JOSM_VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise BuildError(EXIT_USAGE, f"cannot read {JOSM_VERSION_FILE}: {exc}") from exc
    if not text.isdigit():
        raise BuildError(EXIT_USAGE, f"{JOSM_VERSION_FILE} must hold one JOSM revision number, got {text!r}")
    return text


def _is_jar(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as zf:
            return "META-INF/MANIFEST.MF" in zf.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


def _download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    print(f"Downloading {url} -> {target}")
    request = urllib.request.Request(url, headers={"User-Agent": "LOFT-Edit build_plugin"})
    with urllib.request.urlopen(request, timeout=120) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out)
    if not _is_jar(partial):
        partial.unlink(missing_ok=True)
        raise BuildError(EXIT_NO_JOSM, f"the download from {url} is not a jar")
    partial.replace(target)


def download_josm_jar(revision: str) -> Path:
    """Fetch the pinned snapshot into runtime/josm/, falling back to josm-tested.jar."""
    snapshot = RUNTIME_JOSM_DIR / f"josm-snapshot-{revision}.jar"
    if snapshot.is_file() and _is_jar(snapshot):
        return snapshot
    try:
        _download(f"{JOSM_DOWNLOAD_BASE}josm-snapshot-{revision}.jar", snapshot)
        return snapshot
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise BuildError(EXIT_NO_JOSM, f"could not download JOSM r{revision}: {exc}") from exc
        print(f"warning: josm-snapshot-{revision}.jar is not published (404); "
              "falling back to josm-tested.jar, which may be a different revision than the "
              f"plugin is pinned to ({revision}).", file=sys.stderr)
    except urllib.error.URLError as exc:
        raise BuildError(EXIT_NO_JOSM, f"could not download JOSM r{revision}: {exc}") from exc
    tested = RUNTIME_JOSM_DIR / "josm-tested.jar"
    if tested.is_file() and _is_jar(tested):
        return tested
    try:
        _download(f"{JOSM_DOWNLOAD_BASE}josm-tested.jar", tested)
    except urllib.error.URLError as exc:
        raise BuildError(EXIT_NO_JOSM, f"could not download josm-tested.jar: {exc}") from exc
    return tested


def find_josm_jar(explicit: Path | None = None, download: bool = True) -> Path:
    """The JOSM jar to compile against; see the module docstring for the order."""
    if explicit is not None:
        if explicit.is_file() and _is_jar(explicit):
            return explicit.resolve()
        raise BuildError(EXIT_NO_JOSM, f"--josm-jar {explicit} is not a jar")
    env_jar = _env_path("JOSM_JAR")
    if env_jar is not None:
        if env_jar.is_file() and _is_jar(env_jar):
            return env_jar.resolve()
        raise BuildError(EXIT_NO_JOSM, f"JOSM_JAR={env_jar} is not a jar")
    for candidate in _local_josm_candidates():
        if candidate.is_file() and _is_jar(candidate):
            return candidate.resolve()
    revision = pinned_josm_revision()
    for name in (f"josm-snapshot-{revision}.jar", "josm-tested.jar"):
        candidate = RUNTIME_JOSM_DIR / name
        if candidate.is_file() and _is_jar(candidate):
            return candidate.resolve()
    if not download:
        raise BuildError(EXIT_NO_JOSM, "JOSM jar not found and downloading is disabled; set JOSM_JAR")
    return download_josm_jar(revision).resolve()


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------

def source_files() -> list[Path]:
    """The shipped sources: everything under src/main/java, never the harnesses."""
    return sorted(SRC_MAIN.rglob("*.java"))


def test_source_files() -> list[Path]:
    return sorted(SRC_TEST.rglob("*.java"))


def panel_icon_files() -> list[Path]:
    return [ICONS_DIR / name for name in PANEL_ICONS]


def jar_is_fresh() -> bool:
    if not PLUGIN_JAR.exists():
        return False
    jar_mtime = PLUGIN_JAR.stat().st_mtime
    inputs = source_files() + panel_icon_files() + [MANIFEST, JOSM_VERSION_FILE, Path(__file__)]
    return all(path.exists() and path.stat().st_mtime <= jar_mtime for path in inputs)


def local_classpath_jar(josm_jar: Path, directory: Path = CLASSPATH_DIR) -> Path:
    """A copy of the JOSM jar in ``directory`` (the build tree by default), so javac
    never holds an installed jar open (Windows zipfs locks it, and a running JOSM
    cannot then be updated)."""
    directory.mkdir(parents=True, exist_ok=True)
    local = directory / josm_jar.name
    if (not local.exists() or local.stat().st_size != josm_jar.stat().st_size
            or local.stat().st_mtime < josm_jar.stat().st_mtime):
        shutil.copyfile(josm_jar, local)
    return local


# ---------------------------------------------------------------------------
# Build steps
# ---------------------------------------------------------------------------

def compile_sources(javac: str, classpath: list[Path], sources: list[Path], out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    if not sources:
        raise BuildError(EXIT_COMPILE, "no Java sources to compile")
    cmd = [javac, "-encoding", "UTF-8", "--release", "17", "-Xlint:deprecation",
           "-cp", os.pathsep.join(str(p) for p in classpath), "-d", str(out),
           *[str(p) for p in sources]]
    print("$ " + " ".join(_display(part) for part in cmd[:10]) + (" ..." if len(cmd) > 10 else ""))
    completed = subprocess.run(cmd, cwd=REPO_ROOT, check=False)
    if completed.returncode != 0:
        raise BuildError(EXIT_COMPILE, f"javac failed with exit code {completed.returncode}")


def stage_panel_icons(classes_dir: Path) -> None:
    target = classes_dir / PANEL_ICON_JAR_DIR
    target.mkdir(parents=True, exist_ok=True)
    for icon in panel_icon_files():
        if not icon.is_file():
            raise BuildError(EXIT_COMPILE, f"missing panel icon {icon}")
        shutil.copyfile(icon, target / icon.name)


#: The jar specification's limit on one manifest line, in bytes.
MANIFEST_LINE_BYTES = 72


def _manifest_header(key: str, value: str) -> str:
    """One ``key: value`` header, wrapped at 72 bytes as the jar specification
    requires: each continuation line starts with a single space."""
    lines: list[str] = []
    current, size = "", 0
    for char in f"{key}: {value}":
        width = len(char.encode("utf-8"))
        if size + width > MANIFEST_LINE_BYTES:
            lines.append(current)
            current, size = " ", 1
        current += char
        size += width
    lines.append(current)
    return "\n".join(lines)


def manifest_text(build_date: str) -> str:
    """The manifest with ``Plugin-Date`` set; ``Plugin-Mainversion`` must match the pin.

    ``plugin/MANIFEST.MF`` is written one header per line, however long; the
    lines are wrapped here."""
    revision = pinned_josm_revision()
    lines = []
    seen_date = False
    for raw in MANIFEST.read_text(encoding="utf-8").splitlines():
        line = raw.rstrip()
        if not line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if key == "Plugin-Date":
            lines.append(_manifest_header("Plugin-Date", build_date))
            seen_date = True
            continue
        if key == "Plugin-Mainversion" and value != revision:
            raise BuildError(EXIT_USAGE, f"{MANIFEST.name} says Plugin-Mainversion {value} but "
                                         f"{JOSM_VERSION_FILE.name} pins {revision}")
        lines.append(_manifest_header(key, value))
    if not seen_date:
        lines.append(_manifest_header("Plugin-Date", build_date))
    return "\n".join(lines) + "\n"


def build_date() -> str:
    """Today's date, or the one SOURCE_DATE_EPOCH names for a reproducible release build."""
    epoch = (os.environ.get("SOURCE_DATE_EPOCH") or "").strip()
    if epoch.isdigit():
        return _dt.datetime.fromtimestamp(int(epoch), tz=_dt.timezone.utc).strftime("%Y-%m-%d")
    return _dt.date.today().isoformat()


def write_jar(classes_dir: Path, manifest: str, jar_path: Path) -> None:
    """Assemble the jar deterministically: manifest first, then every file sorted,
    all entries stamped with the ZIP epoch."""
    jar_path.parent.mkdir(parents=True, exist_ok=True)
    if jar_path.exists():
        try:
            jar_path.unlink()
        except PermissionError as exc:
            raise BuildError(EXIT_LOCKED, f"could not replace {jar_path}: it is locked. "
                                          "Close the running JOSM/LOFT-Edit window and retry.") from exc
    entries = sorted(p for p in classes_dir.rglob("*") if p.is_file())
    partial = jar_path.with_suffix(".jar.part")
    with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        info = zipfile.ZipInfo("META-INF/MANIFEST.MF", date_time=ZIP_EPOCH)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        zf.writestr(info, manifest.encode("utf-8"))
        for path in entries:
            name = path.relative_to(classes_dir).as_posix()
            info = zipfile.ZipInfo(name, date_time=ZIP_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, path.read_bytes())
    partial.replace(jar_path)


def _display(part: str) -> str:
    try:
        return str(Path(part).resolve().relative_to(REPO_ROOT))
    except (ValueError, OSError):
        return part


def require_jdk() -> tuple[str, str]:
    """(javac, java) of the discovered JDK, or exit 3 naming what was searched."""
    javac = find_java_tool("javac")
    java = find_java_tool("java")
    if not javac or not java:
        raise BuildError(EXIT_NO_JDK, "no JDK 17+ found (javac and java). Install one, or set "
                                      "JAVA_HOME; see javac_candidates() for where it is looked for.")
    return javac, java


def build(force: bool = False, josm_jar: Path | None = None, download: bool = True) -> Path:
    if not force and jar_is_fresh():
        print(f"Plugin jar is up to date: {_display(str(PLUGIN_JAR))}")
        return PLUGIN_JAR
    javac, _java = require_jdk()
    josm = local_classpath_jar(find_josm_jar(josm_jar, download=download))
    compile_sources(javac, [josm], source_files(), CLASSES_DIR)
    stage_panel_icons(CLASSES_DIR)
    write_jar(CLASSES_DIR, manifest_text(build_date()), PLUGIN_JAR)
    print(f"Built plugin jar: {_display(str(PLUGIN_JAR))}")
    return PLUGIN_JAR


# ---------------------------------------------------------------------------
# Runtime harnesses
# ---------------------------------------------------------------------------

def harness_env() -> dict[str, str]:
    """The environment a harness runs in.

    The plugin runs ``python -m loft_edit``; hand it THIS interpreter through
    ``LOFT_EDIT_PYTHON`` and put ``src/`` on ``PYTHONPATH`` so the package
    imports from the checkout even when it is not installed.
    """
    env = dict(os.environ)
    env["LOFT_EDIT_PYTHON"] = sys.executable
    src = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def harness_command(java: str, classpath: list[Path], main_class: str,
                    tmpdir: Path | None = None) -> list[str]:
    cmd = [java, "-Djava.awt.headless=true"]
    if tmpdir is not None:
        cmd.append(f"-Djava.io.tmpdir={tmpdir}")
    return cmd + ["-cp", os.pathsep.join(str(p) for p in classpath), main_class]


def run_harness(java: str, classpath: list[Path], main_class: str,
                tmpdir: Path | None = None, timeout: float = 600) -> tuple[bool, str]:
    """Run one harness with the repository root as its working directory.

    Returns (passed, combined output). Passed means exit code 0, an ``ALL PASS``
    line, and no line starting with ``FAIL``.
    """
    completed = subprocess.run(harness_command(java, classpath, main_class, tmpdir),
                               cwd=REPO_ROOT, env=harness_env(), capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=timeout, check=False)
    output = completed.stdout + completed.stderr
    lines = output.splitlines()
    ok = (completed.returncode == 0 and any(line.strip() == "ALL PASS" for line in lines)
          and not any(line.startswith("FAIL ") for line in lines))
    return ok, output


def run_harnesses(josm_jar: Path | None = None, download: bool = True) -> None:
    """Compile the plugin WITH the harnesses into build/test-classes and run each one."""
    javac, java = require_jdk()
    josm = local_classpath_jar(find_josm_jar(josm_jar, download=download))
    compile_sources(javac, [josm], source_files() + test_source_files(), TEST_CLASSES_DIR)
    failures = []
    for main_class in HARNESSES:
        print(f"$ {main_class}")
        ok, output = run_harness(java, [josm, TEST_CLASSES_DIR], main_class)
        for line in output.splitlines():
            if line.startswith(("PASS ", "FAIL ")) or line.strip() == "ALL PASS" or line.endswith("FAILURES"):
                print("  " + line)
        passed = sum(1 for line in output.splitlines() if line.startswith("PASS "))
        print(f"  {main_class.rsplit('.', 1)[-1]}: {passed} checks passed")
        if not ok:
            failures.append(main_class)
            print(output[-4000:])
    if failures:
        raise BuildError(EXIT_HARNESS, "harness failure: " + ", ".join(failures))
    print("All harnesses passed.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--force", action="store_true", help="rebuild even when the jar is fresh")
    parser.add_argument("--josm-jar", type=Path, help="the JOSM jar to compile against")
    parser.add_argument("--test", action="store_true", help="also compile and run the runtime harnesses")
    parser.add_argument("--no-download", action="store_true", help="never download JOSM; fail instead")
    args = parser.parse_args(argv)
    try:
        build(force=args.force, josm_jar=args.josm_jar, download=not args.no_download)
        if args.test:
            run_harnesses(josm_jar=args.josm_jar, download=not args.no_download)
    except BuildError as exc:
        return int(exc.code)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
