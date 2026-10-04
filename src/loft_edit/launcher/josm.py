"""Prepare an isolated JOSM profile under ``runtime/`` and launch JOSM with it.

THE CONTRACT WITH THE JAVA PLUGIN. The launcher writes these JOSM preferences
into the generated profile; the plugin reads them with ``Config.getPref()``:

    loft.edit.python        absolute interpreter path for the backend commands
    loft.edit.repo          absolute repository root (cwd for every subprocess)
    loft.edit.schema        absolute path to runtime/airspace_schema.json
    loft.edit.icon          absolute path to runtime/loft-edit-256.png
    loft.edit.with_imagery  "true" / "false"

The schema JSON and the icon are PACKAGE DATA (``loft_edit/resources``), so
the launcher copies them into ``runtime/`` at every launch and the plugin
never has to know where a Python package is installed. The plugin then runs
``[loft.edit.python, "-m", "loft_edit", <subcommand>, ...]`` with
``loft.edit.repo`` as the working directory.

The plugin id is ``loft-edit``: the jar is installed as
``<profile>/plugins/loft-edit.jar`` and the profile lists it under
``plugins``. The JOSM version the profile declares comes from
``plugin/josm_version.txt``, the same constant the plugin build pins.
"""

from __future__ import annotations

import argparse
import functools
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import xml.sax.saxutils as xml_escape
from pathlib import Path

from loft_edit.launcher.plugin_build import PLUGIN_ID, ensure_jar
from loft_edit.launcher.python_envs import (
    child_env,
    get_preferred_python,
    inspect_python,
    install_command,
    load_selected_python,
    missing_required_packages,
    python_override,
    simulator_install_warning,
)
from loft_edit.paths import (
    DEFAULT_BACKGROUND_OSM_NAME,
    DEFAULT_SAMPLE_NETWORK,
    EDITOR_ICON_PNG,
    JOSM_ICONS_DIR,
    JOSM_IGNORE_TAGS,
    JOSM_PRESET,
    JOSM_STYLE,
    JOSM_VALIDATOR,
    REPO_ROOT,
    RUNTIME_ROOT,
    SAMPLE_SCENARIO,
    SCHEMA_JSON,
    WORKSPACE_DIR,
    josm_version,
    repo_display_command,
    repo_display_path,
)

PREF_DIR = RUNTIME_ROOT / "josm-preferences"
USERDATA_DIR = RUNTIME_ROOT / "josm-userdata"
CACHE_DIR = RUNTIME_ROOT / "josm-cache"
PROFILE_XML = RUNTIME_ROOT / "loft_edit_josm_preferences.xml"
RUNTIME_PRESET = RUNTIME_ROOT / "loft_airspace_presets.runtime.xml"
RUNTIME_STYLE = RUNTIME_ROOT / "loft_airspace.runtime.mapcss"
#: The two package-data files the plugin reads, copied here so the profile
#: can point at them with an absolute path.
RUNTIME_SCHEMA = RUNTIME_ROOT / "airspace_schema.json"
RUNTIME_ICON = RUNTIME_ROOT / "loft-edit-256.png"

#: CNS sites are geographic objects on their own layer; JOSM opens it next to
#: the airspace network so device parameters are directly visible and editable.
INFRASTRUCTURE_OSM_NAME = "infrastructure.osm"

#: JOSM 19555 on Java 17+ warns on startup unless these module exports appear
#: before ``-jar``. They are the same arguments shown in JOSM's own warning
#: dialog; keeping them here avoids asking users to click through a harmless but
#: noisy "JOSM may work improperly" prompt on every LOFT-Edit launch.
JOSM_REQUIRED_JVM_ARGS = [
    "--add-exports=java.base/sun.security.action=ALL-UNNAMED",
    "--add-exports=java.desktop/com.sun.imageio.plugins.jpeg=ALL-UNNAMED",
    "--add-exports=java.desktop/com.sun.imageio.spi=ALL-UNNAMED",
]

#: The system property mirroring the ``loft.edit.with_imagery`` preference,
#: passed before ``-jar`` so the plugin can read it either way.
WITH_IMAGERY_PROPERTY = "loft.edit.with_imagery"


# ---------------------------------------------------------------------------
# Java and JOSM discovery
#
# The SAME search order as plugin/build_plugin.py, which finds the JDK that
# COMPILES the plugin; this side finds the java that RUNS JOSM with it, so the
# editor starts on the Java it was built with. The order is deliberately kept
# as a second copy rather than imported: the launcher never imports from
# plugin/ (see plugin_build), and the list is short. Change both together;
# tests/test_launcher.py fails when the two candidate lists drift apart.
# ---------------------------------------------------------------------------

#: The oldest Java that can load the plugin: it is compiled with
#: ``--release 17`` and its manifest declares ``Plugin-Minimum-Java-Version: 17``.
MIN_JAVA_MAJOR = 17

#: Folder names of the common conda distributions, looked for under the home
#: directory and the platform's shared install roots.
CONDA_DIST_NAMES = ("anaconda3", "miniconda3", "miniforge3", "mambaforge", "micromamba")


def _path_from_env(name: str) -> Path | None:
    raw = str(os.environ.get(name, "") or "").strip().strip('"')
    if not raw:
        return None
    return Path(raw).expanduser()


def _path_key(path: Path | str) -> str:
    return str(path).lower() if sys.platform == "win32" else str(path)


def _dedupe(paths: list[Path]) -> list[Path]:
    seen: set[str] = set()
    result: list[Path] = []
    for path in paths:
        key = _path_key(path)
        if key in seen:
            continue
        seen.add(key)
        result.append(path)
    return result


def _exe(name: str) -> str:
    return f"{name}.exe" if sys.platform == "win32" else name


def _env_root_of(python: Path) -> Path:
    """The environment folder an interpreter belongs to: ``<env>/python.exe``
    (conda on Windows), ``<env>/Scripts/python.exe`` (a venv on Windows) or
    ``<env>/bin/python`` (everything else)."""
    parent = python.parent
    return parent.parent if parent.name.lower() in ("bin", "scripts") else parent


def _interpreter_prefixes() -> list[Path]:
    """Environment folders of the interpreters this editor is known to use:
    the active conda environment, the running interpreter and the installation
    it was created from, the ``LOFT_EDIT_PYTHON`` interpreter, and the one
    recorded in ``runtime/python_environment.json``."""
    prefixes: list[Path] = []
    conda = _path_from_env("CONDA_PREFIX")
    if conda:
        prefixes.append(conda)
    prefixes.append(Path(sys.prefix))
    if getattr(sys, "base_prefix", ""):
        prefixes.append(Path(sys.base_prefix))
    for raw in (python_override(), load_selected_python()):
        python = Path(raw).expanduser() if raw else None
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
    conda_exe = _path_from_env("CONDA_EXE")  # <root>/Scripts/conda.exe or <root>/bin/conda
    if conda_exe:
        roots.append(conda_exe.parent.parent)
    bases = [Path.home()]
    if sys.platform == "win32":
        bases += [p for p in (_path_from_env("LOCALAPPDATA"), _path_from_env("ProgramData")) if p]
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


def _system_java_bin_dirs() -> list[Path]:
    dirs: list[Path] = []
    if sys.platform == "darwin":
        dirs += [Path("/opt/homebrew/opt/openjdk/bin"), Path("/usr/local/opt/openjdk/bin")]
        dirs += sorted(Path("/Library/Java/JavaVirtualMachines").glob("*/Contents/Home/bin"))
    elif sys.platform == "win32":
        for root in (r for r in (_path_from_env("ProgramFiles"), _path_from_env("ProgramFiles(x86)")) if r):
            for vendor in ("Eclipse Adoptium", "Java", "Microsoft", "Zulu", "Amazon Corretto"):
                dirs += sorted((root / vendor).glob("*/bin"))
        dirs += sorted((Path.home() / "scoop" / "apps").glob("*/current/bin"))
    else:
        dirs += sorted(Path("/usr/lib/jvm").glob("*/bin"))
    return dirs


def java_tool_candidates(name: str = "java") -> list[tuple[Path, str]]:
    """Every ``java`` (or ``javac``) the launcher would try, with where it came
    from, in the order ``plugin/build_plugin.py`` searches for ``javac``:

    1. ``JAVA`` (``JAVAC`` for ``javac``), then ``JAVA_HOME/bin``;
    2. a JDK unpacked under ``runtime/jdk*``;
    3. the environments of the known interpreters (``CONDA_PREFIX``, the running
       interpreter and its base installation, ``LOFT_EDIT_PYTHON``, and the
       interpreter recorded in ``runtime/python_environment.json``);
    4. the tool on ``PATH``;
    5. every conda installation's base and ``envs/*`` environments;
    6. system JDK folders (Adoptium, Microsoft, Zulu, Corretto, Homebrew,
       ``/Library/Java``, ``/usr/lib/jvm``).
    """
    tool = _exe(name)
    found: list[tuple[Path, str]] = []
    explicit = _path_from_env(name.upper())
    if explicit:
        found.append((explicit, name.upper()))
    java_home = _path_from_env("JAVA_HOME")
    if java_home:
        found.append((java_home / "bin" / tool, "JAVA_HOME"))
    found += [(d / tool, "runtime/") for d in sorted(RUNTIME_ROOT.glob("jdk*/bin"))]
    prefixes = _interpreter_prefixes()
    for prefix in prefixes:
        found += [(d / tool, "Python environment") for d in _prefix_bin_dirs(prefix)]
    on_path = shutil.which(name)
    if on_path:
        found.append((Path(on_path), "PATH"))
    for root in _conda_roots(prefixes):
        found += [(d / tool, f"conda installation {root}") for d in _conda_bin_dirs(root)]
    found += [(d / tool, "system JDK") for d in _system_java_bin_dirs()]
    unique: dict[str, tuple[Path, str]] = {}
    for path, origin in found:
        unique.setdefault(_path_key(path), (path, origin))
    return list(unique.values())


_JAVA_VERSION = re.compile(r'(?:version\s+"|javac\s+)(\d+)(?:\.(\d+))?')


def parse_java_major(output: str) -> int | None:
    """The major version in ``java -version`` / ``javac -version`` output:
    ``openjdk version "17.0.10"`` -> 17, ``java version "1.8.0_281"`` -> 8,
    ``javac 21.0.2`` -> 21."""
    match = _JAVA_VERSION.search(output)
    if not match:
        return None
    major = int(match.group(1))
    return int(match.group(2)) if major == 1 and match.group(2) else major  # 1.8 -> 8


@functools.lru_cache(maxsize=None)
def java_major_version(tool: str) -> int | None:
    """The major version ``<tool> -version`` reports, or None if it does not run."""
    try:
        completed = subprocess.run(
            [tool, "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_java_major(completed.stdout + completed.stderr)


def find_java_tool(name: str = "java") -> str:
    """The first ``java`` (or ``javac``) of Java 17+ in :func:`java_tool_candidates`
    order. An older one is skipped with a note, so an old Java early in the list
    cannot hide a usable one later in it."""
    for path, origin in java_tool_candidates(name):
        if not path.is_file():
            continue
        major = java_major_version(str(path))
        if major is not None and major >= MIN_JAVA_MAJOR:
            return str(path.resolve())
        why = "it does not run" if major is None else f"it is Java {major}"
        print(
            f"note: skipping {path} ({origin}): {why}; Java {MIN_JAVA_MAJOR}+ is required.",
            file=sys.stderr,
        )
    raise SystemExit(
        f"error: could not find {name} {MIN_JAVA_MAJOR} or newer. Install a JDK "
        f"{MIN_JAVA_MAJOR}+ (for example `conda install -c conda-forge openjdk=17` in "
        f"the editor's environment), or set JAVA_HOME or {name.upper()}."
    )


def _josm_roots_from_env() -> list[Path]:
    roots: list[Path] = []
    for name in ("JOSM_HOME", "JOSM_APP"):
        value = _path_from_env(name)
        if value:
            roots.append(value)
    return roots


def _josm_jar_names() -> list[str]:
    return [
        "josm-custom.jar",
        "josm-tested.jar",
        "josm-latest.jar",
        "josm.jar",
    ]


def _local_josm_candidates() -> list[Path]:
    """A JOSM installed on this machine, in the platform's usual places."""
    candidates: list[Path] = []
    if sys.platform == "darwin":
        app_roots = [
            *_josm_roots_from_env(),
            Path("/Applications/JOSM_24_arm64.app"),
            Path("/Applications/JOSM.app"),
        ]
        for root in app_roots:
            candidates.append(root / "Contents" / "app" / "josm-custom.jar")
            for name in _josm_jar_names():
                candidates.append(root / name)
    elif sys.platform == "win32":
        roots = [
            *_josm_roots_from_env(),
            RUNTIME_ROOT / "JOSM",
            _path_from_env("ProgramFiles") / "JOSM" if _path_from_env("ProgramFiles") else None,
            _path_from_env("ProgramFiles(x86)") / "JOSM" if _path_from_env("ProgramFiles(x86)") else None,
            _path_from_env("LOCALAPPDATA") / "Programs" / "JOSM" if _path_from_env("LOCALAPPDATA") else None,
            _path_from_env("LOCALAPPDATA") / "JOSM" if _path_from_env("LOCALAPPDATA") else None,
        ]
        for root in (path for path in roots if path):
            for name in _josm_jar_names():
                candidates.append(root / name)
                candidates.append(root / "app" / name)
                candidates.append(root / "lib" / name)
    else:
        roots = [
            *_josm_roots_from_env(),
            Path("/usr/share/josm"),
            Path("/usr/local/share/josm"),
            Path.home() / ".local" / "share" / "josm",
        ]
        for root in roots:
            for name in _josm_jar_names():
                candidates.append(root / name)
    return candidates


def downloaded_josm_candidates() -> list[Path]:
    """Where ``plugin/build_plugin.py`` downloads JOSM when none is installed:
    the pinned snapshot, then the ``josm-tested.jar`` it falls back to. The
    build compiled the plugin against that jar, so running JOSM from it is the
    combination the plugin was built for."""
    josm_dir = RUNTIME_ROOT / "josm"
    return [josm_dir / f"josm-snapshot-{josm_version()}.jar", josm_dir / "josm-tested.jar"]


def josm_jar_candidates() -> list[Path]:
    """``JOSM_JAR``, then a local JOSM install, then the build's download: the
    order ``plugin/build_plugin.py`` uses to pick the jar it compiles against."""
    candidates: list[Path] = []
    env_jar = _path_from_env("JOSM_JAR")
    if env_jar:
        candidates.append(env_jar)
    candidates.extend(_local_josm_candidates())
    candidates.extend(downloaded_josm_candidates())
    return _dedupe(candidates)


def find_josm_jar() -> Path:
    env_jar = _path_from_env("JOSM_JAR")
    if env_jar is not None and not env_jar.is_file():
        # An explicit choice that is wrong is reported, not silently replaced
        # by whichever other JOSM happens to be installed.
        raise SystemExit(f"error: JOSM_JAR={env_jar} is not a file. Point it at a JOSM jar or unset it.")
    for candidate in josm_jar_candidates():
        if candidate.is_file():
            return candidate.resolve()
    checked = "\n  ".join(str(path) for path in josm_jar_candidates())
    raise SystemExit(
        "error: JOSM jar not found. Install JOSM or set JOSM_JAR.\n"
        f"Checked:\n  {checked}"
    )


def user_josm_preferences() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Preferences" / "JOSM" / "preferences.xml"
    if sys.platform == "win32":
        appdata = _path_from_env("APPDATA")
        if appdata:
            return appdata / "JOSM" / "preferences.xml"
    return Path.home() / ".josm" / "preferences.xml"


# ---------------------------------------------------------------------------
# The generated profile
# ---------------------------------------------------------------------------


def file_url(path: Path) -> str:
    return path.resolve().as_posix()


def xml_attr(value: str | Path) -> str:
    return xml_escape.escape(str(value), {"'": "&apos;", '"': "&quot;"})


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def preference_fragment(element: ET.Element, indent: str = "  ") -> str:
    name = local_name(element.tag)
    attrs = "".join(f" {key}='{xml_attr(value)}'" for key, value in element.attrib.items())
    children = list(element)
    text = (element.text or "").strip()
    if not children and not text:
        return f"{indent}<{name}{attrs}/>\n"
    if not children:
        return f"{indent}<{name}{attrs}>{xml_escape.escape(text)}</{name}>\n"
    lines = [f"{indent}<{name}{attrs}>\n"]
    for child in children:
        lines.append(preference_fragment(child, indent + "  "))
    lines.append(f"{indent}</{name}>\n")
    return "".join(lines)


def user_imagery_preferences() -> str:
    user_prefs = user_josm_preferences()
    if not user_prefs.exists():
        return ""
    try:
        root = ET.parse(user_prefs).getroot()
    except ET.ParseError:
        return ""

    fragments: list[str] = []
    has_imagery_entry = False
    wanted_blocks = {
        ("maps", "imagery.entries"),
        ("list", "imagery.layers.default"),
    }
    wanted_tags = {
        "cache.bing.attribution.xml",
        "message.imagery.nagPanel.https://www.bing.com/maps/",
    }
    for child in root:
        tag = local_name(child.tag)
        key = child.attrib.get("key", "")
        if (tag, key) in wanted_blocks or (tag == "tag" and key in wanted_tags):
            if (tag, key) == ("maps", "imagery.entries") and child.findall("./"):
                has_imagery_entry = True
            fragments.append(preference_fragment(child))
    return "".join(fragments) if has_imagery_entry else ""


def find_python() -> str:
    return get_preferred_python()


def warn_python_dependencies() -> None:
    python = find_python()
    try:
        info = inspect_python(python)
    except Exception as exc:  # noqa: BLE001
        print(f"WARNING: Could not inspect Python dependencies for {python}: {exc}", file=sys.stderr)
        return
    if not info.get("ok"):
        print(
            "WARNING: Selected Python could not run the dependency check: "
            f"{python}\n{info.get('error', '')}",
            file=sys.stderr,
        )
        return
    missing = missing_required_packages(info)
    if missing:
        print(
            "WARNING: Selected Python is missing LOFT-Edit dependencies: "
            + ", ".join(missing),
            file=sys.stderr,
        )
        print(
            "Install them with: " + " ".join(install_command(python)),
            file=sys.stderr,
        )
        warning = simulator_install_warning()
        if warning:
            print("WARNING: " + warning, file=sys.stderr)


def find_java() -> str:
    return find_java_tool("java")


def write_runtime_resources() -> None:
    """Materialise everything the profile points at under ``runtime/``.

    The preset and the style reference their icons as ``../icons/...``; JOSM
    resolves those against the file's own location, so the runtime copies get
    the absolute icon directory substituted in. The schema JSON and the editor
    icon are package data and are copied verbatim.
    """
    RUNTIME_ROOT.mkdir(parents=True, exist_ok=True)
    icons = JOSM_ICONS_DIR.resolve().as_posix() + "/"
    preset_text = JOSM_PRESET.read_text(encoding="utf-8").replace("../icons/", icons)
    RUNTIME_PRESET.write_text(preset_text, encoding="utf-8")

    style_text = JOSM_STYLE.read_text(encoding="utf-8").replace("../icons/", icons)
    RUNTIME_STYLE.write_text(style_text, encoding="utf-8")

    shutil.copyfile(SCHEMA_JSON, RUNTIME_SCHEMA)
    shutil.copyfile(EDITOR_ICON_PNG, RUNTIME_ICON)


def install_plugin_jar(jar: Path) -> None:
    """Install the plugin jar into both profile plugin directories.

    JOSM loads plugins from ``<userdata>/plugins``; the copy under the
    preferences directory is what older JOSM versions and the plugin manager
    look at. Both get the same file, under the plugin id.
    """
    for directory in (USERDATA_DIR / "plugins", PREF_DIR / "plugins"):
        directory.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(jar, directory / f"{PLUGIN_ID}.jar")


def prepare_profile(*, with_imagery: bool = False) -> Path:
    warn_python_dependencies()
    jar = ensure_jar()
    for directory in (PREF_DIR, USERDATA_DIR, CACHE_DIR, RUNTIME_ROOT):
        directory.mkdir(parents=True, exist_ok=True)
    install_plugin_jar(jar)
    write_runtime_resources()
    prefs = preferences_xml(with_imagery=with_imagery)
    PROFILE_XML.write_text(prefs, encoding="utf-8")
    (PREF_DIR / "preferences.xml").write_text(prefs, encoding="utf-8")
    return PROFILE_XML


def source_map(url: str, title: str, active: bool = True) -> str:
    return (
        "    <map>\n"
        f"      <tag key='url' value='{xml_attr(url)}'/>\n"
        f"      <tag key='title' value='{xml_attr(title)}'/>\n"
        f"      <tag key='active' value='{'true' if active else 'false'}'/>\n"
        "    </map>\n"
    )


def default_imagery_preferences() -> str:
    esri_url = (
        "tms[22]:https://services.arcgisonline.com/ArcGIS/rest/services/"
        "World_Imagery/MapServer/tile/{zoom}/{y}/{x}"
    )
    return (
        "  <maps key='imagery.entries'>\n"
        f"{source_map(esri_url, 'Esri World Imagery')}"
        "  </maps>\n"
        "  <list key='imagery.layers.default'>\n"
        "    <entry value='Esri World Imagery'/>\n"
        "  </list>\n"
    )


def scenario_network_candidates(scenario: Path) -> list[Path]:
    return [
        scenario / "network" / "airspace_network.osm",
    ]


def validate_scenario_dir(scenario: Path) -> tuple[bool, str]:
    scenario = Path(scenario).expanduser().resolve()
    missing: list[str] = []
    if not scenario.exists() or not scenario.is_dir():
        return False, f"not a folder: {scenario}"
    if not (scenario / "scenario.json").is_file():
        missing.append("scenario.json")
    if not any(candidate.is_file() for candidate in scenario_network_candidates(scenario)):
        missing.append("network/airspace_network.osm")
    if missing:
        return False, f"invalid LOFT-Sim project: {scenario}; missing " + ", ".join(missing)
    return True, ""


def preferences_xml(*, with_imagery: bool = False) -> str:
    preset = file_url(RUNTIME_PRESET)
    style = file_url(RUNTIME_STYLE)
    validator = file_url(JOSM_VALIDATOR)
    ignore_tags = file_url(JOSM_IGNORE_TAGS)
    repo = xml_attr(REPO_ROOT.resolve())
    python = xml_attr(find_python())
    schema = xml_attr(RUNTIME_SCHEMA.resolve())
    icon = xml_attr(RUNTIME_ICON.resolve())
    last_directory = xml_attr((WORKSPACE_DIR if WORKSPACE_DIR.is_dir() else SAMPLE_SCENARIO.parent).resolve())
    sample = xml_attr(DEFAULT_SAMPLE_NETWORK.resolve())
    imagery = user_imagery_preferences() or default_imagery_preferences()
    version = xml_attr(josm_version())
    return f"""<?xml version='1.0' encoding='UTF-8'?>
<preferences xmlns='http://josm.openstreetmap.de/preferences-1.0' version='{version}'>
  <tag key='loft.edit.repo' value='{repo}'/>
  <tag key='loft.edit.python' value='{python}'/>
  <tag key='loft.edit.schema' value='{schema}'/>
  <tag key='loft.edit.icon' value='{icon}'/>
  <tag key='{WITH_IMAGERY_PROPERTY}' value='{'true' if with_imagery else 'false'}'/>
  <tag key='lastDirectory' value='{last_directory}'/>
  <tag key='language' value='en'/>
  <tag key='auto.filter.enabled' value='false'/>
  <tag key='mappaint.renderer-class-name' value='org.openstreetmap.josm.data.osm.visitor.paint.StyledMapRenderer'/>
  <tag key='mappaint.useRealWidth' value='true'/>
  <!-- A LOFT project is ONE study area opened as several layers: the
       background extract, the airspace network, and the CNS infrastructure
       layer. JOSM's default is to paint every data layer except the active one
       in a single flat grey (OsmDataLayer reads draw.data.inactive_color,
       default true), which makes whichever layer you are not editing look
       absent - so selecting the CNS layer appeared to blank the corridors, and
       vice versa. Off, so all three keep their real LOFT styling and read as
       one overlay; the active layer is still the only editable one. -->
  <tag key='draw.data.inactive_color' value='false'/>
  <tag key='validator.auto_reload_local_rules' value='true'/>
  <!-- Show JOSM's "Other" severity. LOFT validation findings live in JOSM's OWN
       Validation Results window, and the informational half of them - restated
       simulator defaults, missing semantic ids, auto-split and loader notices -
       maps onto Severity.OTHER, exactly like the throwOther rules in
       loft_airspace.validator.mapcss. JOSM ships validator.other OFF and
       ValidationTask.finish() DISCARDS Severity.OTHER errors when it is off, so
       with the default those findings would never reach the window at all. -->
  <tag key='validator.other' value='true'/>
  <tag key='tls.add-missing-certificates' value='false'/>
  <tag key='upload.enabled' value='false'/>
  <tag key='pluginmanager.version-based-update.policy' value='never'/>
  <tag key='pluginmanager.warntime' value='-1'/>
  <list key='plugins'>
    <entry value='{PLUGIN_ID}'/>
  </list>
  <list key='file-open.history'>
    <entry value='{sample}'/>
  </list>
{imagery}  <list key='mappaint.style.known-defaults'>
    <entry value='resource://styles/standard/elemstyles.mapcss'/>
  </list>
  <maps key='taggingpreset.entries'>
{source_map('resource://data/defaultpresets.xml', 'JOSM default presets')}
{source_map(preset, 'LOFT-Edit presets')}
  </maps>
  <maps key='mappaint.style.entries'>
{source_map('resource://styles/standard/elemstyles.mapcss', 'JOSM standard style')}
{source_map(style, 'LOFT-Edit style')}
  </maps>
  <!-- TagChecker's ignore sources. JOSM reads this list INSTEAD of its
       defaults (TagChecker.initializeData does
       getList(PREF_SOURCES, DEFAULT_SOURCES)), so its own two files are
       repeated here and ours is appended. Ours exempts every free-value and
       delimiter-separated key the preset declares from the "Presets do not
       contain property value" check; see
       generate_schema.build_ignore_tags for the measurement, and the plugin's
       PresetValueProbe for the proof that it takes sample_demo from 62 such
       findings to 0. Order matters only in that our file must carry the
       "# JOSM IgnoreTags" header, which is what makes parseSource read it as
       an ignore file rather than feed it to the spellchecker. -->
  <list key='validator.TagChecker.source'>
    <entry value='resource://data/validator/ignoretags.cfg'/>
    <entry value='resource://data/validator/words.cfg'/>
    <entry value='{ignore_tags}'/>
  </list>
  <maps key='validator.org.openstreetmap.josm.data.validation.tests.MapCSSTagChecker.entries'>
{source_map('resource://data/validator/combinations.mapcss', 'JOSM combinations')}
{source_map('resource://data/validator/deprecated.mapcss', 'JOSM deprecated')}
{source_map('resource://data/validator/geometry.mapcss', 'JOSM geometry')}
{source_map(validator, 'LOFT-Edit validator')}
  </maps>
</preferences>
"""


# ---------------------------------------------------------------------------
# Choosing what to open
# ---------------------------------------------------------------------------


def choose_network(args: argparse.Namespace) -> Path:
    if args.network:
        network = Path(args.network).expanduser().resolve()
        if not network.is_file():
            raise FileNotFoundError(f"network file not found: {network}")
        return network
    if args.scenario:
        scenario = Path(args.scenario).expanduser().resolve()
        valid, message = validate_scenario_dir(scenario)
        if not valid:
            raise FileNotFoundError(message)
        candidates = scenario_network_candidates(scenario)
    else:
        candidates = scenario_network_candidates(SAMPLE_SCENARIO)
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    return DEFAULT_SAMPLE_NETWORK.resolve()


def choose_background(args: argparse.Namespace, network: Path) -> Path | None:
    candidates: list[Path] = []
    if args.scenario:
        scenario = Path(args.scenario).resolve()
        candidates.append(scenario / "network" / DEFAULT_BACKGROUND_OSM_NAME)
    candidates.append(network.parent / DEFAULT_BACKGROUND_OSM_NAME)
    network = network.resolve()
    for candidate in candidates:
        candidate = candidate.resolve()
        if candidate.exists() and candidate != network:
            return candidate
    return None


def choose_infrastructure(network: Path) -> Path | None:
    """The CNS infrastructure layer belonging beside *network*, if it exists."""
    candidate = (network.resolve().parent / INFRASTRUCTURE_OSM_NAME).resolve()
    if candidate.exists() and candidate != network.resolve():
        return candidate
    return None


def offline_modes(args: argparse.Namespace) -> str:
    # Default keeps JOSM from contacting josm.openstreetmap.de on startup. That
    # site serves the ~12 MB imagery-source catalog, the Geofabrik index, the
    # message-of-the-day and plugin-update checks - all re-fetched every launch
    # and the main cause of slow startup. Imagery tiles (Bing, Esri, ...) come
    # from their own hosts and still load with JOSM_WEBSITE offline.
    if args.offline:
        # Fully offline, including TLS certificate fetching (no imagery either).
        return "OSM_API,JOSM_WEBSITE,CACHE_UPDATES,CERTIFICATES"
    if args.online:
        # Allow the catalog/plugin refresh again (slower startup); only the OSM
        # data API stays offline so we never accidentally upload.
        return "OSM_API"
    return "OSM_API,JOSM_WEBSITE,CACHE_UPDATES"


def download_order(background, infrastructure, network) -> list:
    """The ``--download`` arguments, ordered so the NETWORK ends up ACTIVE.

    Layer order decides which layer JOSM activates, and the airspace network
    must be the one. Measured against the real jar rather than assumed - see
    the plugin's ``NativeValidationHarness``, "JOSM activates the LAST data
    layer opened" - so the network goes last.

    infrastructure.osm used to be opened last, deliberately, so that a newly
    created CNS site would land on the layer that owns it. That made the CNS
    layer ACTIVE on open, and because the plugin then treated the active layer
    as the network layer, every LOFT check silently found nothing until the
    user switched layers by hand. The plugin now resolves the network layer by
    CONTENT whatever is active, so this order is free to serve the common
    case, and the common case is validating and editing the network.
    """
    return [
        *([] if background is None else [background]),
        *([] if infrastructure is None else [infrastructure]),
        network,
    ]


def launch(args: argparse.Namespace) -> int:
    try:
        network = choose_network(args)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    with_imagery = bool(args.with_imagery and not args.offline)
    profile_xml = prepare_profile(with_imagery=with_imagery)
    java = find_java()
    josm_jar = find_josm_jar()
    background = choose_background(args, network)
    infrastructure = choose_infrastructure(network)
    downloads = download_order(background, infrastructure, network)
    cmd = [
        java,
        *JOSM_REQUIRED_JVM_ARGS,
        f"-D{WITH_IMAGERY_PROPERTY}={'true' if with_imagery else 'false'}",
        f"-Djosm.pref={PREF_DIR.resolve()}",
        f"-Djosm.userdata={USERDATA_DIR.resolve()}",
        f"-Djosm.cache={CACHE_DIR.resolve()}",
        "-Duser.language=en",
        "-Duser.country=US",
        f"-Djosm.plugins={PLUGIN_ID}",
        "-jar",
        str(josm_jar),
        f"--load-preferences={profile_xml.resolve()}",
        f"--offline={offline_modes(args)}",
        *(f"--download={path}" for path in downloads),
        "--maximize",
    ]
    # The plugin reads its Python children's output as UTF-8; they inherit
    # JOSM's environment, so JOSM is started with PYTHONIOENCODING=utf-8.
    if args.wait:
        print(repo_display_command(cmd))
        return subprocess.run(cmd, cwd=REPO_ROOT, env=child_env(), check=False).returncode
    print("Opening LOFT-Edit...")
    print(repo_display_command(cmd))
    subprocess.Popen(cmd, cwd=REPO_ROOT, env=child_env())
    return 0


def build_parser(prog: str | None = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description="Open the JOSM-based LOFT-Edit.")
    parser.add_argument("--scenario", help="Editor scenario directory to open.")
    parser.add_argument("--network", help="Specific OSM file to open.")
    parser.add_argument("--wait", action="store_true", help="Wait for JOSM to exit.")
    parser.add_argument(
        "--prepare-only",
        action="store_true",
        help=(
            "Build the plugin and the profile, report the Java, the JOSM jar and "
            "the layers a launch would use, but do not launch JOSM."
        ),
    )
    parser.add_argument("--offline", action="store_true", help="Fully disable JOSM website/API/cache/certificate access (no imagery).")
    parser.add_argument("--online", action="store_true", help="Refresh the JOSM imagery catalog / plugin list at startup (slower; only the OSM data API stays offline).")
    parser.add_argument("--with-imagery", action="store_true", help="Automatically add the Esri World Imagery layer when the project opens.")
    return parser


def report_launch_inputs(args: argparse.Namespace) -> int:
    """What ``--prepare-only`` prints after writing the profile: the Java and the
    JOSM jar a launch would start, and the layers it would open.

    A missing Java or JOSM is a WARNING here, not a failure: the profile is
    complete without them, and this is the command the troubleshooting guide
    sends people to when something is missing. An invalid ``--scenario`` or
    ``--network`` is an error (exit 2), exactly as it is for a real launch.
    """
    for label, finder in (("Java", find_java), ("JOSM", find_josm_jar)):
        try:
            found = finder()
        except SystemExit as exc:
            print(f"warning: no {label} for a launch:\n{exc}", file=sys.stderr)
        else:
            print(f"{label}: {found}")
    try:
        network = choose_network(args)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    layers = download_order(choose_background(args, network), choose_infrastructure(network), network)
    print("Layers: " + ", ".join(repo_display_path(path) for path in layers))
    return 0


def main(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    args = build_parser(prog).parse_args(argv)
    if args.prepare_only:
        prepare_profile(with_imagery=bool(args.with_imagery and not args.offline))
        print(f"Prepared LOFT-Edit JOSM profile: {repo_display_path(RUNTIME_ROOT)}")
        return report_launch_inputs(args)
    return launch(args)


if __name__ == "__main__":
    raise SystemExit(main())
