"""The launcher side of the contract with the JOSM plugin, and the shell
entry points behind it.

The preferences the launcher writes into the generated profile are what the
Java plugin reads with ``Config.getPref()``:

    loft.edit.python, loft.edit.repo, loft.edit.schema, loft.edit.icon,
    loft.edit.with_imagery

The plugin id is ``loft-edit`` and the jar lands at ``plugin/dist/loft-edit.jar``;
the JOSM version pin is read from ``plugin/josm_version.txt``.
"""

from __future__ import annotations

import importlib.util
import json
import queue
import re
import subprocess
import sys
import types
import venv
from pathlib import Path

import pytest

from loft_edit import paths
from loft_edit.launcher import josm as launcher
from loft_edit.launcher import plugin_build, python_envs
from tests.conftest import REPO_ROOT, SAMPLE

LAUNCHER_SOURCE = (REPO_ROOT / "src" / "loft_edit" / "launcher" / "josm.py").read_text(encoding="utf-8")
DESKTOP_SOURCE = (REPO_ROOT / "src" / "loft_edit" / "launcher" / "desktop.py").read_text(encoding="utf-8")
ENTRY_SOURCE = (REPO_ROOT / "src" / "loft_edit" / "launcher" / "entry.py").read_text(encoding="utf-8")
BUILD_SCRIPT = REPO_ROOT / "plugin" / "build_plugin.py"

# Names retired with the predecessor editor. The regression guards below
# assert they never come back; each is spelled in pieces so the guards
# themselves stay out of the repository-wide grep for retired names, which
# has to come up empty. The joined strings are exactly the old names.
RETIRED_PREF_PREFIX = "loft" + ".airspace."
RETIRED_PLUGIN_ID = "loft" + "-airspace"
RETIRED_DESKTOP_NAMES = (
    "airspace" + "_ide.py",
    "airspace" + "_josm" + "_launcher.py",
    "IDE" + "_ROOT",
    "LOFT_" + "AIRSPACE" + "_UI_FONT",
)


def _load_build_script():
    """``plugin/build_plugin.py`` by path, shared with test_josm_plugin_runtime.

    Only the TEST imports it: the launcher keeps its own copy of the search
    order, and these tests are what keeps the two copies equal.
    """
    name = "loft_edit_plugin_build_script"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, BUILD_SCRIPT)
    assert spec and spec.loader, BUILD_SCRIPT
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _pref(prefs: str, key: str) -> str:
    match = re.search(rf"<tag key='{re.escape(key)}' value='([^']*)'/>", prefs)
    assert match, f"{key} missing from the profile"
    return match.group(1)


def test_the_profile_writes_exactly_the_preference_keys_the_plugin_reads(tmp_path, monkeypatch) -> None:
    runtime = tmp_path / "runtime"
    monkeypatch.setattr(launcher, "RUNTIME_ROOT", runtime)
    monkeypatch.setattr(launcher, "RUNTIME_PRESET", runtime / "loft_airspace_presets.runtime.xml")
    monkeypatch.setattr(launcher, "RUNTIME_STYLE", runtime / "loft_airspace.runtime.mapcss")
    monkeypatch.setattr(launcher, "RUNTIME_SCHEMA", runtime / "airspace_schema.json")
    monkeypatch.setattr(launcher, "RUNTIME_ICON", runtime / "loft-edit-256.png")
    launcher.write_runtime_resources()

    prefs = launcher.preferences_xml(with_imagery=True)
    assert Path(_pref(prefs, "loft.edit.repo")) == REPO_ROOT.resolve()
    assert Path(_pref(prefs, "loft.edit.python")).is_file()
    schema = Path(_pref(prefs, "loft.edit.schema"))
    icon = Path(_pref(prefs, "loft.edit.icon"))
    assert schema == (runtime / "airspace_schema.json").resolve() and schema.is_file()
    assert icon == (runtime / "loft-edit-256.png").resolve() and icon.is_file()
    assert schema.read_bytes() == paths.SCHEMA_JSON.read_bytes(), "the runtime schema is a copy of the package data"
    assert icon.read_bytes() == paths.EDITOR_ICON_PNG.read_bytes()
    assert _pref(prefs, "loft.edit.with_imagery") == "true"
    assert _pref(launcher.preferences_xml(with_imagery=False), "loft.edit.with_imagery") == "false"
    for path in (schema, icon):
        assert path.is_absolute()
    # The old key family is gone.
    assert RETIRED_PREF_PREFIX not in prefs
    # The runtime preset and style point at the real icon directory.
    runtime_preset = (runtime / "loft_airspace_presets.runtime.xml").read_text(encoding="utf-8")
    assert "../icons/" not in runtime_preset
    assert paths.JOSM_ICONS_DIR.resolve().as_posix() in runtime_preset


def test_the_plugin_id_and_jar_location_are_the_contract() -> None:
    assert plugin_build.PLUGIN_ID == "loft-edit"
    assert paths.PLUGIN_JAR == REPO_ROOT / "plugin" / "dist" / "loft-edit.jar"
    assert plugin_build.BUILD_SCRIPT == REPO_ROOT / "plugin" / "build_plugin.py"
    prefs = launcher.preferences_xml()
    assert "<list key='plugins'>\n    <entry value='loft-edit'/>" in prefs
    assert RETIRED_PLUGIN_ID not in prefs
    assert '"-Djosm.plugins={PLUGIN_ID}"' in LAUNCHER_SOURCE
    assert 'f"{PLUGIN_ID}.jar"' in LAUNCHER_SOURCE


def test_the_josm_version_pin_is_read_from_the_shared_file() -> None:
    version_file = REPO_ROOT / "plugin" / "josm_version.txt"
    assert version_file.is_file()
    pinned = version_file.read_text(encoding="utf-8").strip()
    assert pinned.isdigit(), pinned
    assert paths.josm_version() == pinned
    prefs = launcher.preferences_xml()
    assert f"<preferences xmlns='http://josm.openstreetmap.de/preferences-1.0' version='{pinned}'>" in prefs
    assert "19481" not in LAUNCHER_SOURCE, "the pin lives in plugin/josm_version.txt, not in the launcher"


def test_ensure_jar_fails_loudly_when_there_is_nothing_to_install(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(plugin_build, "BUILD_SCRIPT", tmp_path / "missing_build.py")
    monkeypatch.setattr(plugin_build, "PLUGIN_JAR", tmp_path / "dist" / "loft-edit.jar")
    with pytest.raises(SystemExit) as excinfo:
        plugin_build.ensure_jar()
    message = str(excinfo.value)
    assert "loft-edit.jar" in message and "missing_build.py" in message
    # A prebuilt jar with no build script is accepted as-is.
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "loft-edit.jar").write_bytes(b"PK")
    assert plugin_build.ensure_jar() == tmp_path / "dist" / "loft-edit.jar"


def test_ensure_jar_without_a_jdk_uses_the_jar_that_is_there(tmp_path, monkeypatch, capsys) -> None:
    """The build script exits 3 when it finds no JDK. A jar that is already in
    place (downloaded from a release) is then used; with no jar the message
    says where to get one."""
    assert plugin_build.NO_JDK_EXIT_CODE == _load_build_script().EXIT_NO_JDK
    script = tmp_path / "build_plugin.py"
    script.write_text(f"raise SystemExit({plugin_build.NO_JDK_EXIT_CODE})\n", encoding="utf-8")
    jar = tmp_path / "dist" / "loft-edit.jar"
    monkeypatch.setattr(plugin_build, "BUILD_SCRIPT", script)
    monkeypatch.setattr(plugin_build, "PLUGIN_JAR", jar)
    with pytest.raises(SystemExit) as excinfo:
        plugin_build.ensure_jar()
    message = str(excinfo.value)
    assert "no JDK was found" in message
    assert plugin_build.RELEASES_URL in message and str(jar) in message
    jar.parent.mkdir()
    jar.write_bytes(b"PK")
    assert plugin_build.ensure_jar() == jar
    assert "no JDK found" in capsys.readouterr().err
    # Any other build failure still stops the launch, jar or no jar.
    script.write_text("raise SystemExit(5)\n", encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo:
        plugin_build.ensure_jar()
    assert "build failed (exit 5)" in str(excinfo.value)


def test_launcher_rejects_invalid_explicit_scenario_and_accepts_a_valid_one(tmp_path) -> None:
    invalid = tmp_path / "not_a_project"
    invalid.mkdir()
    with pytest.raises(FileNotFoundError):
        launcher.choose_network(type("Args", (), {"scenario": str(invalid), "network": ""})())
    scenario = tmp_path / "project"
    (scenario / "network").mkdir(parents=True)
    (scenario / "scenario.json").write_text("{}", encoding="utf-8")
    raw = scenario / "network" / "airspace_network.osm"
    raw.write_text("<osm version='0.6'/>", encoding="utf-8")
    assert launcher.choose_network(type("Args", (), {"scenario": str(scenario), "network": ""})()) == raw.resolve()
    # No scenario named: the shipped example.
    assert launcher.choose_network(type("Args", (), {"scenario": "", "network": ""})()) == (SAMPLE / "network" / "airspace_network.osm").resolve()


def test_launcher_opens_the_network_last_so_it_is_the_active_layer() -> None:
    assert launcher.download_order("bg.osm", "infrastructure.osm", "network.osm") == ["bg.osm", "infrastructure.osm", "network.osm"]
    assert launcher.download_order(None, None, "network.osm") == ["network.osm"]
    assert launcher.download_order(None, "infra.osm", "n.osm")[-1] == "n.osm"


def test_launcher_profile_settings_josm_depends_on() -> None:
    prefs = launcher.preferences_xml()
    assert "<tag key='auto.filter.enabled' value='false'/>" in prefs
    # Every LOFT layer keeps its styling when it is not the active one.
    assert "<tag key='draw.data.inactive_color' value='false'/>" in prefs
    # LOFT info findings map onto JOSM's Other severity, which ships off.
    assert "<tag key='validator.other' value='true'/>" in prefs
    assert "<tag key='upload.enabled' value='false'/>" in prefs
    # The generated ignore file is registered LAST, after JOSM's own two.
    entries = [line.strip() for line in prefs.split("<list key='validator.TagChecker.source'>")[1].split("</list>")[0].splitlines() if line.strip()]
    assert len(entries) == 3
    assert "resource://data/validator/ignoretags.cfg" in entries[0]
    assert "resource://data/validator/words.cfg" in entries[1]
    assert "loft_airspace.ignoretags.cfg" in entries[2]
    assert "LOFT-Edit presets" in prefs and "LOFT-Edit style" in prefs and "LOFT-Edit validator" in prefs


def test_launcher_supplies_josm_java17_exports_and_the_imagery_property_before_jar() -> None:
    assert launcher.JOSM_REQUIRED_JVM_ARGS == [
        "--add-exports=java.base/sun.security.action=ALL-UNNAMED",
        "--add-exports=java.desktop/com.sun.imageio.plugins.jpeg=ALL-UNNAMED",
        "--add-exports=java.desktop/com.sun.imageio.spi=ALL-UNNAMED",
    ]
    assert LAUNCHER_SOURCE.index("*JOSM_REQUIRED_JVM_ARGS") < LAUNCHER_SOURCE.index('"-jar"')
    assert launcher.WITH_IMAGERY_PROPERTY == "loft.edit.with_imagery"
    assert LAUNCHER_SOURCE.index('f"-D{WITH_IMAGERY_PROPERTY}=') < LAUNCHER_SOURCE.index('"-jar"')
    assert "with_imagery = bool(args.with_imagery and not args.offline)" in LAUNCHER_SOURCE


def test_the_user_visible_profile_name_is_loft_edit() -> None:
    assert "Prepared LOFT-Edit JOSM profile" in LAUNCHER_SOURCE
    assert "Airspace JOSM profile" not in LAUNCHER_SOURCE
    assert "Opening LOFT-Edit..." in LAUNCHER_SOURCE


def test_startup_imagery_option_is_forwarded_by_all_launch_paths() -> None:
    assert "self.with_imagery = tk.BooleanVar(value=with_imagery)" in DESKTOP_SOURCE
    assert 'text="Load Esri satellite imagery"' in DESKTOP_SOURCE
    assert 'cmd.append("--with-imagery")' in DESKTOP_SOURCE
    assert '"-m",\n            "loft_edit.launcher.josm",' in DESKTOP_SOURCE
    assert 'cmd = [self.python_executable(), "-m", "loft_edit", *args]' in DESKTOP_SOURCE
    assert 'parser.add_argument(\n        "--with-imagery"' in ENTRY_SOURCE
    assert "return desktop_main(with_imagery=not args.without_imagery)" in ENTRY_SOURCE
    for stale in RETIRED_DESKTOP_NAMES:
        assert stale not in DESKTOP_SOURCE, stale


def test_python_override_prefers_the_new_variable_and_warns_on_the_old(monkeypatch, capsys) -> None:
    monkeypatch.delenv("LOFT_EDIT_PYTHON", raising=False)
    monkeypatch.delenv("LOFT_AIRSPACE_PYTHON", raising=False)
    monkeypatch.setattr(python_envs, "_legacy_notice_shown", False)
    assert python_envs.python_override() == ""
    monkeypatch.setenv("LOFT_AIRSPACE_PYTHON", "/old/python")
    assert python_envs.python_override() == "/old/python"
    assert "deprecated" in capsys.readouterr().err
    monkeypatch.setenv("LOFT_EDIT_PYTHON", "/new/python")
    assert python_envs.python_override() == "/new/python"
    assert capsys.readouterr().err == ""
    assert not hasattr(python_envs, "_python_bin"), "the dead helper is gone"


def test_the_interpreter_inspection_probes_the_binding_through_the_gate(tmp_path, monkeypatch) -> None:
    import sys

    info = python_envs.inspect_python(sys.executable)
    assert info["ok"], info
    assert info["packages"]["loft"] is True and info["packages"]["loft_edit"] is True
    assert info["loft_binding"]["simulator_package"].endswith("loft")
    assert python_envs.missing_required_packages(info) == []
    command = python_envs.install_command(sys.executable)
    assert command[:4] == [sys.executable, "-m", "pip", "install"]
    assert command[-2:] == ["-e", str(REPO_ROOT)]
    monkeypatch.setattr(python_envs, "RUNTIME_ROOT", tmp_path)
    monkeypatch.setattr(python_envs, "SELECTED_ENV", tmp_path / "python_environment.json")
    saved = python_envs.save_selected_python(sys.executable)
    assert saved == Path(python_envs.runnable_path(sys.executable))
    assert json.loads((tmp_path / "python_environment.json").read_text(encoding="utf-8"))["python"] == str(saved)
    assert python_envs.load_selected_python() == str(saved)


def _runs_loft_edit_like_the_plugin(python: str | Path) -> bool:
    """Ground truth: does ``[python, -m, loft_edit, --help]`` start from the
    repository root, the way the JOSM plugin and the control panel call it?"""
    completed = subprocess.run(
        [str(python), "-m", "loft_edit", "--help"],
        cwd=str(REPO_ROOT),
        env=python_envs.child_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    return completed.returncode == 0


def test_the_interpreter_inspection_agrees_with_how_the_plugin_runs_loft_edit(tmp_path) -> None:
    """An interpreter without the editor installed is reported as missing it.

    The checkout uses a src layout, so ``python -m loft_edit`` from the
    repository root (the plugin's exact call) cannot see ``src/``. The probe
    once put ``src/`` on its own path first, so it answered "installed" for an
    interpreter on which every plugin command then failed with "No module
    named loft_edit", and the launcher never offered the install command.
    A fresh virtual environment is that interpreter.
    """
    bare = tmp_path / "bare-env"
    venv.EnvBuilder(with_pip=False).create(bare)
    python = bare / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    assert python.is_file(), python

    info = python_envs.inspect_python(python)
    assert info["ok"], info
    assert info["packages"]["loft_edit"] is False, info
    assert "loft_edit" in python_envs.missing_required_packages(info)
    assert not _runs_loft_edit_like_the_plugin(python)

    # And the interpreter running this suite, which has the editor installed,
    # is accepted for the same reason it can actually run the commands.
    info = python_envs.inspect_python(sys.executable)
    assert info["packages"]["loft_edit"] is True
    assert _runs_loft_edit_like_the_plugin(sys.executable)


def _fake_checkout(root: Path) -> Path:
    (root / "loft").mkdir(parents=True)
    (root / "loft" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pyproject.toml").write_text("[project]\nname = 'loft-sim'\n", encoding="utf-8")
    return root


def test_the_install_command_takes_the_simulator_from_the_checkout_the_gate_binds_to(tmp_path, monkeypatch) -> None:
    """LOFT_SIM_PATH first, then the containing repository, as in loft_edit.contract.

    ``loft-edit`` depends on ``loft-sim``; installing the editor without a
    checkout to take the simulator from lets pip resolve that name on the
    package index, so the command never does it silently.
    """
    repo = tmp_path / "LOFT-Sim" / "editor"
    repo.mkdir(parents=True)
    monkeypatch.setattr(python_envs, "REPO_ROOT", repo)
    monkeypatch.delenv(python_envs.SIMULATOR_PATH_ENV_VAR, raising=False)

    # No checkout anywhere: the editor alone, and a warning naming the fix.
    assert python_envs.install_command("py") == ["py", "-m", "pip", "install", "-e", str(repo)]
    warning = python_envs.simulator_install_warning()
    assert "package index" in warning and "LOFT_SIM_PATH" in warning

    # The normal layout: the editor folder inside the simulator repository.
    containing = _fake_checkout(tmp_path / "LOFT-Sim")
    assert python_envs.install_command("py")[4:] == ["-e", str(containing.resolve()), "-e", str(repo)]
    assert python_envs.simulator_install_warning() == ""

    # LOFT_SIM_PATH wins over the containing repository, whether it names the checkout or
    # the package inside it.
    elsewhere = _fake_checkout(tmp_path / "elsewhere" / "sim")
    for value in (elsewhere, elsewhere / "loft"):
        monkeypatch.setenv(python_envs.SIMULATOR_PATH_ENV_VAR, str(value))
        assert python_envs.install_command("py")[4:] == ["-e", str(elsewhere.resolve()), "-e", str(repo)]
        assert python_envs.simulator_install_warning() == ""

    # A LOFT_SIM_PATH that is not an installable checkout is reported, not
    # quietly replaced by the containing repository.
    monkeypatch.setenv(python_envs.SIMULATOR_PATH_ENV_VAR, str(tmp_path / "nowhere"))
    assert python_envs.install_command("py")[4:] == ["-e", str(repo)]
    assert "LOFT_SIM_PATH=" in python_envs.simulator_install_warning()

    # "installed" accepts the installed distribution, as the gate does.
    monkeypatch.setenv(python_envs.SIMULATOR_PATH_ENV_VAR, "installed")
    assert python_envs.install_command("py")[4:] == ["-e", str(repo)]
    assert python_envs.simulator_install_warning() == ""


# ---------------------------------------------------------------------------
# Java and JOSM discovery. The launcher RUNS JOSM on the Java the build
# COMPILED the plugin with, so it searches in plugin/build_plugin.py's order.
# ---------------------------------------------------------------------------

_DISCOVERY_ENV_VARS = (
    "JAVA",
    "JAVAC",
    "JAVA_HOME",
    "CONDA_PREFIX",
    "CONDA_EXE",
    "LOFT_EDIT_PYTHON",
    "LOFT_AIRSPACE_PYTHON",
    "JOSM_JAR",
    "JOSM_HOME",
    "JOSM_APP",
)


def _clear_discovery_env(monkeypatch) -> None:
    for name in _DISCOVERY_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def _python_in(env: Path) -> Path:
    """A placeholder interpreter where a conda environment keeps it."""
    python = env / "python.exe" if sys.platform == "win32" else env / "bin" / "python"
    python.parent.mkdir(parents=True, exist_ok=True)
    python.write_text("", encoding="utf-8")
    return python


def _java_in(env: Path, name: str = "java") -> Path:
    """A placeholder tool where conda-forge's openjdk puts it in an environment."""
    bin_dir = env / "Library" / "bin" if sys.platform == "win32" else env / "bin"
    tool = bin_dir / launcher._exe(name)
    tool.parent.mkdir(parents=True, exist_ok=True)
    tool.write_text("", encoding="utf-8")
    return tool


def _record_python(monkeypatch, runtime: Path, python: Path) -> Path:
    """What the desktop launcher writes when a project is opened."""
    runtime.mkdir(parents=True, exist_ok=True)
    selected = runtime / "python_environment.json"
    selected.write_text(json.dumps({"python": str(python)}), encoding="utf-8")
    monkeypatch.setattr(python_envs, "SELECTED_ENV", selected)
    return selected


def _fake_versions(monkeypatch, versions: dict[Path, int]) -> None:
    """Pretend the given files are Java installs of the given major version.

    Every other candidate on this machine "does not run", so the outcome
    depends on the fake tree alone, whatever JDKs the machine really has.
    """
    known = {launcher._path_key(path): major for path, major in versions.items()}
    monkeypatch.setattr(launcher, "java_major_version", lambda tool: known.get(launcher._path_key(tool)))


def test_the_launcher_searches_for_java_in_the_build_scripts_order(tmp_path, monkeypatch) -> None:
    """The launcher keeps its own copy of the build's JDK search (it imports
    nothing from plugin/), so the two candidate lists are compared here, origins
    included, with every input the search reads pointed into a fake tree."""
    build_plugin = _load_build_script()
    base = tmp_path.resolve()
    _clear_discovery_env(monkeypatch)
    conda = base / "conda"
    (conda / "conda-meta").mkdir(parents=True)
    monkeypatch.setenv("JAVA_HOME", str(base / "jdk-home"))
    monkeypatch.setenv("CONDA_PREFIX", str(conda / "envs" / "active"))
    monkeypatch.setenv("LOFT_EDIT_PYTHON", str(_python_in(conda / "envs" / "override")))
    (conda / "envs" / "zz-scanned").mkdir(parents=True)
    repo = base / "repo"
    (repo / "runtime" / "jdk-17" / "bin").mkdir(parents=True)
    selected = _record_python(monkeypatch, repo / "runtime", _python_in(base / "other" / "envs" / "recorded"))
    monkeypatch.setattr(launcher, "RUNTIME_ROOT", repo / "runtime")
    monkeypatch.setattr(build_plugin, "REPO_ROOT", repo)
    monkeypatch.setattr(build_plugin, "SELECTED_PYTHON_FILE", selected)

    launcher_list = launcher.java_tool_candidates("javac")
    assert launcher_list == build_plugin.javac_candidates()

    # The fake inputs were all searched, in the documented order.
    folders = [path.parent for path, _ in launcher_list]
    expected = [
        base / "jdk-home" / "bin",                          # JAVA_HOME
        repo / "runtime" / "jdk-17" / "bin",                # runtime/jdk*
        conda / "envs" / "active" / "bin",                  # CONDA_PREFIX
        conda / "envs" / "override" / "bin",                # LOFT_EDIT_PYTHON
        base / "other" / "envs" / "recorded" / "bin",       # runtime/python_environment.json
        conda / "envs" / "zz-scanned" / "bin",              # every env of a known conda install
    ]
    positions = [folders.index(folder) for folder in expected]
    assert positions == sorted(positions), list(zip(expected, positions))


def test_java_is_found_in_the_recorded_interpreters_environment_without_java_home(tmp_path, monkeypatch) -> None:
    """The desktop launcher records the chosen interpreter; a JDK installed into
    that environment (conda-forge openjdk) runs JOSM with no JAVA_HOME set."""
    base = tmp_path.resolve()
    _clear_discovery_env(monkeypatch)
    monkeypatch.setattr(launcher, "RUNTIME_ROOT", base / "runtime")
    editor_env = base / "conda" / "envs" / "editor"
    _record_python(monkeypatch, base / "runtime", _python_in(editor_env))
    java = _java_in(editor_env)
    later = _java_in(base / "conda" / "envs" / "zz-later")
    _fake_versions(monkeypatch, {java: 17, later: 21})
    assert launcher.find_java_tool("java") == str(java.resolve())
    origins = {launcher._path_key(path): origin for path, origin in launcher.java_tool_candidates("java")}
    assert origins[launcher._path_key(java)] == "Python environment"


def test_java_is_found_in_any_conda_environment_and_an_old_one_is_skipped(tmp_path, monkeypatch, capsys) -> None:
    """With no JAVA_HOME and no recorded interpreter, every environment of a
    conda installation in the usual place is searched, and a Java older than 17
    is passed over with a note instead of being started."""
    base = tmp_path.resolve()
    _clear_discovery_env(monkeypatch)
    monkeypatch.setattr(launcher, "RUNTIME_ROOT", base / "runtime")
    monkeypatch.setattr(python_envs, "SELECTED_ENV", base / "runtime" / "python_environment.json")
    home = base / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    old = _java_in(home / "miniconda3" / "envs" / "a-old")
    new = _java_in(home / "miniconda3" / "envs" / "b-uamsim")
    _fake_versions(monkeypatch, {old: 11, new: 21})
    assert launcher.find_java_tool("java") == str(new.resolve())
    err = capsys.readouterr().err
    assert f"skipping {old}" in err and "it is Java 11" in err

    _fake_versions(monkeypatch, {old: 11})
    with pytest.raises(SystemExit) as excinfo:
        launcher.find_java_tool("java")
    assert "17 or newer" in str(excinfo.value) and "JAVA_HOME" in str(excinfo.value)


@pytest.mark.parametrize(
    ("output", "major"),
    [
        ('openjdk version "17.0.10" 2024-01-16\nOpenJDK Runtime Environment', 17),
        ('java version "1.8.0_281"\nJava(TM) SE Runtime Environment', 8),
        ('openjdk version "21-ea" 2023-09-19', 21),
        ("Picked up JAVA_TOOL_OPTIONS: -Dx=y\njavac 21.0.2", 21),
        ("not a java at all", None),
    ],
)
def test_the_java_version_is_read_from_its_version_banner(output: str, major: int | None) -> None:
    assert launcher.parse_java_major(output) == major


def test_the_launcher_looks_for_an_installed_josm_where_the_build_does(tmp_path, monkeypatch) -> None:
    build_plugin = _load_build_script()
    _clear_discovery_env(monkeypatch)
    monkeypatch.setenv("JOSM_HOME", str(tmp_path / "josm-home"))
    assert launcher._dedupe(launcher._local_josm_candidates()) == build_plugin._local_josm_candidates()
    assert launcher.downloaded_josm_candidates() == [
        build_plugin.RUNTIME_JOSM_DIR / f"josm-snapshot-{build_plugin.pinned_josm_revision()}.jar",
        build_plugin.RUNTIME_JOSM_DIR / "josm-tested.jar",
    ]


def test_the_launcher_runs_the_josm_jar_the_build_downloaded(tmp_path, monkeypatch) -> None:
    """With no JOSM installed, the build downloads the pinned revision into
    runtime/josm/ and compiles against it; the launcher then runs that jar
    instead of reporting that JOSM is missing."""
    _clear_discovery_env(monkeypatch)
    runtime = tmp_path / "runtime"
    installed = tmp_path / "not-installed" / "josm-tested.jar"
    monkeypatch.setattr(launcher, "RUNTIME_ROOT", runtime)
    monkeypatch.setattr(launcher, "_local_josm_candidates", lambda: [installed])
    with pytest.raises(SystemExit) as excinfo:
        launcher.find_josm_jar()
    assert "JOSM jar not found" in str(excinfo.value)

    tested = runtime / "josm" / "josm-tested.jar"
    tested.parent.mkdir(parents=True)
    tested.write_bytes(b"PK")
    assert launcher.find_josm_jar() == tested.resolve()
    snapshot = runtime / "josm" / f"josm-snapshot-{paths.josm_version()}.jar"
    snapshot.write_bytes(b"PK")
    assert launcher.find_josm_jar() == snapshot.resolve(), "the pinned revision comes first"
    candidates = launcher.josm_jar_candidates()
    assert candidates.index(installed) < candidates.index(snapshot), "an installed JOSM still wins"

    explicit = tmp_path / "custom-josm.jar"
    explicit.write_bytes(b"PK")
    monkeypatch.setenv("JOSM_JAR", str(explicit))
    assert launcher.find_josm_jar() == explicit.resolve()
    monkeypatch.setenv("JOSM_JAR", str(tmp_path / "missing.jar"))
    with pytest.raises(SystemExit) as excinfo:
        launcher.find_josm_jar()
    assert "JOSM_JAR=" in str(excinfo.value) and "missing.jar" in str(excinfo.value)


def test_prepare_only_reports_the_java_the_josm_and_the_layers(monkeypatch, capsys) -> None:
    monkeypatch.setattr(launcher, "find_java", lambda: "/jdk-17/bin/java")

    def no_josm() -> Path:
        raise SystemExit("error: JOSM jar not found. Install JOSM or set JOSM_JAR.")

    monkeypatch.setattr(launcher, "find_josm_jar", no_josm)
    args = launcher.build_parser().parse_args(["--scenario", str(SAMPLE), "--prepare-only"])
    assert launcher.report_launch_inputs(args) == 0, "a missing JOSM is a warning in prepare-only"
    out, err = capsys.readouterr()
    assert "Java: /jdk-17/bin/java" in out
    assert "warning: no JOSM for a launch" in err and "JOSM jar not found" in err
    layers = out.split("Layers: ", 1)[1].strip().split(", ")
    assert [Path(layer).name for layer in layers] == [
        paths.DEFAULT_BACKGROUND_OSM_NAME,
        "infrastructure.osm",
        "airspace_network.osm",
    ], "the network is opened last so it is the active layer"
    invalid = launcher.build_parser().parse_args(["--scenario", str(REPO_ROOT / "examples"), "--prepare-only"])
    assert launcher.report_launch_inputs(invalid) == 2
    assert "invalid LOFT-Sim project" in capsys.readouterr().err


def test_the_entry_point_describes_the_josm_options(capsys) -> None:
    from loft_edit.launcher import entry

    with pytest.raises(SystemExit) as excinfo:
        entry.main(["--josm", "--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: loft-edit-launch --josm")
    for option in ("--scenario", "--network", "--prepare-only", "--offline", "--with-imagery"):
        assert option in out, option
    with pytest.raises(SystemExit):
        entry.main(["--help"])
    assert "'loft-edit-launch --josm --help'" in " ".join(capsys.readouterr().out.split())


# ---------------------------------------------------------------------------
# The Tk control panel's commands, run for real without opening a window.
# ---------------------------------------------------------------------------


def _headless_control_panel(scenario: dict, captured: list):
    """A ProjectLauncher with its Tk state replaced by plain values.

    Only the command-building and command-running methods are exercised, and
    those read nothing from Tk but these variables. ``tk`` is set to None so a
    stray Tk lookup fails as an AttributeError instead of recursing through
    ``Tk.__getattr__``.
    """
    desktop = pytest.importorskip("loft_edit.launcher.desktop")
    app = desktop.ProjectLauncher.__new__(desktop.ProjectLauncher)
    app.tk = None
    app.python_path = types.SimpleNamespace(get=lambda: sys.executable)
    app.with_imagery = types.SimpleNamespace(get=lambda: True)
    app.scenario = types.SimpleNamespace(get=lambda: scenario["path"], set=lambda value: scenario.update(path=value))
    app.queue = queue.Queue()
    app.run_command_async = lambda cmd, title=None: captured.append(cmd)
    return desktop, app


def _run_like_the_panel(app, cmd: list[str]) -> list[str]:
    """Run *cmd* through the panel's own worker (cwd = repository root)."""
    app._worker(cmd)
    lines: list[str] = []
    while not app.queue.empty():
        lines.append(app.queue.get_nowait())
    return lines


def test_the_control_panel_creates_validates_and_opens_projects_with_python_m_loft_edit(tmp_path, monkeypatch) -> None:
    pytest.importorskip("tkinter")
    # The children get only what the panel gives them: a developer shell
    # that already exports these would hide a panel that forgets to.
    monkeypatch.delenv("PYTHONIOENCODING", raising=False)
    monkeypatch.delenv("PYTHONUTF8", raising=False)
    scenario: dict = {"path": ""}
    captured: list[list[str]] = []
    desktop, app = _headless_control_panel(scenario, captured)
    panel = desktop.ProjectLauncher
    background = SAMPLE / "network" / paths.DEFAULT_BACKGROUND_OSM_NAME
    bounds = ",".join(f"{value:.7f}" for value in panel.osm_bounds(background))
    assert panel.parse_bounds_text(bounds)
    modes = {
        "sample": {},
        "synthetic": {},
        "real_osm": {"input_osm": str(background), "bounds_text": bounds},
    }
    for mode, options in modes.items():
        project = tmp_path / f"project_{mode}"
        app.run_async(panel.init_scenario_args(project, mode, **options), mode)
        create = captured.pop()
        assert create[:4] == [sys.executable, "-m", "loft_edit", "init-scenario"], create
        lines = _run_like_the_panel(app, create)
        assert lines[-1] == "[exit 0]", lines[-15:]
        assert panel.validate_existing_project(project) == (True, "")

        scenario["path"] = str(project)
        app.validate()
        validate = captured.pop()
        assert validate[:4] == [sys.executable, "-m", "loft_edit", "validate"]
        assert Path(validate[4]) == project.resolve() / "network" / "airspace_network.osm"
        lines = _run_like_the_panel(app, validate)
        assert lines[-1] == "[exit 0]", lines[-15:]

    app._launch_josm_now()
    open_josm = captured.pop()
    assert open_josm[:3] == [sys.executable, "-m", "loft_edit.launcher.josm"]
    assert open_josm[3:] == ["--scenario", str((tmp_path / "project_real_osm").resolve()), "--with-imagery"]
    lines = _run_like_the_panel(app, [*open_josm, "--help"])
    assert lines[-1] == "[exit 0]" and any("--prepare-only" in line for line in lines)

    # A project folder outside the ANSI code page. The child once wrote its
    # output in that code page, created the project, then died with
    # UnicodeEncodeError printing the path, so the panel reported "[exit 1]"
    # for a project that existed.
    project = tmp_path / "\u5f20\u4e09_project"
    app.run_async(panel.init_scenario_args(project, "sample"), "sample")
    lines = _run_like_the_panel(app, captured.pop())
    assert lines[-1] == "[exit 0]", lines[-15:]
    assert any("\u5f20\u4e09_project" in line for line in lines), lines
    assert panel.validate_existing_project(project) == (True, "")

    with pytest.raises(ValueError):
        panel.init_scenario_args(tmp_path / "x", "real_osm")
    with pytest.raises(ValueError):
        panel.init_scenario_args(tmp_path / "x", "satellite")
    assert panel.next_available_scenario_path(tmp_path / "project_sample") == tmp_path / "project_sample_1"
