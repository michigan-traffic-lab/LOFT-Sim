"""Runtime checks of the JOSM plugin, run against the real JOSM jar.

Source-level tests can answer "does the code say what we decided", but not
"does JOSM actually behave that way". Several invariants the plugin depends on
are only observable at run time, and they bit during development:

* ``TestError.Builder.build()`` REJECTS a null primitives collection outright,
  so a whole-network finding must pass an empty list rather than skip the call;
* ``Layer.isMergable`` is asymmetric, and ``getPossibleMergeTargets`` requires
  MUTUAL mergability, so the demand mirror's merge refusal has to be measured;
* the demand mirror IS the active data set while a flow is selected, so "does
  validation still resolve the network layer" is a question only a live layer
  manager can answer;
* what JOSM's OWN validator and preset checks say about our data is a
  measurement, not a reading of the source.

So the harnesses under ``plugin/src/test/java`` are compiled together with the
plugin sources against the JOSM jar and run headless, with the repository root
as their working directory and ``LOFT_EDIT_PYTHON`` set to this interpreter
(the plugin runs ``python -m loft_edit``). Discovery, compilation and the
harness runner are imported from ``plugin/build_plugin.py`` by path, so this
test and ``python plugin/build_plugin.py --test`` cannot drift apart.

The classes are compiled into a temporary directory, never into
``plugin/build`` or ``plugin/dist``: running the suite must not touch the
build tree a developer may be using.

The tests SKIP when no JOSM jar or JDK 17+ is found. That skip is deliberately
LOUD: these are the ONLY checks that measure what JOSM's own validator says
about our data, so a moved jar would quietly retire them. Two things stop that
being invisible:

* ``pyproject.toml`` sets ``-ra``, so the skip reason prints on every run;
* setting ``LOFT_EDIT_REQUIRE_JOSM_HARNESS=1`` turns the skip into a FAILURE,
  which is what CI and a developer machine that is supposed to have the
  toolchain should do.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = REPO_ROOT / "plugin" / "build_plugin.py"

#: Set this to 1 on a machine that IS supposed to have the JOSM/JDK toolchain,
#: and an absent tool becomes a failure instead of a skip. See the module
#: docstring for why a quiet skip here is worse than a quiet skip elsewhere.
REQUIRE_ENV_VAR = "LOFT_EDIT_REQUIRE_JOSM_HARNESS"


def _load_build_script():
    """Import ``plugin/build_plugin.py`` by path (``plugin/`` is not a package)."""
    name = "loft_edit_plugin_build_script"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, BUILD_SCRIPT)
    assert spec and spec.loader, BUILD_SCRIPT
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


build_plugin = _load_build_script()


def _absent(what: str) -> None:
    """Skip loudly, or fail, when the Java toolchain is missing. Never returns."""
    detail = (
        f"{what}. These are the only checks that MEASURE JOSM's own validator "
        "findings on our data - notably that RELATION_UNKNOWN no longer fires "
        "on a route relation. The source-level tests still apply, but that "
        "measurement is not being taken."
    )
    if os.environ.get(REQUIRE_ENV_VAR, "").strip().lower() in {"1", "true", "yes"}:
        pytest.fail(f"{detail} {REQUIRE_ENV_VAR} is set, so this is a failure.")
    pytest.skip(f"{detail} Set {REQUIRE_ENV_VAR}=1 to make this a failure.")


@pytest.fixture(scope="module")
def toolchain(tmp_path_factory) -> tuple[str, str, Path]:
    """(javac, java, a private copy of the JOSM jar), or a loud skip."""
    try:
        josm = build_plugin.find_josm_jar(download=False)
    except SystemExit:
        _absent("no JOSM jar installed (set JOSM_JAR, or run plugin/build_plugin.py once to download it)")
    javac = build_plugin.find_java_tool("javac")
    java = build_plugin.find_java_tool("java")
    if not javac or not java:
        _absent("no JDK 17+ found on this machine")
    classpath_dir = tmp_path_factory.mktemp("josm-classpath")
    return javac, java, build_plugin.local_classpath_jar(josm, classpath_dir)


def _compile(javac: str, josm: Path, sources: list[Path], out: Path) -> None:
    try:
        build_plugin.compile_sources(javac, [josm], sources, out)
    except SystemExit as exc:
        pytest.fail(f"javac failed (exit {exc.code}); see the captured output above")


@pytest.fixture(scope="module")
def compiled_harness(toolchain, tmp_path_factory) -> tuple[str, list[Path]]:
    """Compile the plugin AND the harnesses; return (java, classpath)."""
    javac, java, josm = toolchain
    out = tmp_path_factory.mktemp("harness-classes")
    sources = build_plugin.source_files() + build_plugin.test_source_files()
    _compile(javac, josm, sources, out)
    return java, [josm, out]


@pytest.mark.parametrize("main_class", build_plugin.HARNESSES)
def test_josm_plugin_runtime_harness(compiled_harness, main_class: str, tmp_path) -> None:
    java, classpath = compiled_harness
    ok, output = build_plugin.run_harness(java, classpath, main_class, tmpdir=tmp_path, timeout=600)
    assert ok, output
    # A harness that silently stopped asserting would also "pass", so require it
    # to have actually reported checks.
    passed = sum(1 for line in output.splitlines() if line.startswith("PASS "))
    assert passed >= 10, output


def test_harness_sources_live_outside_the_shipped_sources() -> None:
    """The jar build compiles ``src/main/java`` only; the harnesses live beside it."""
    main = build_plugin.SRC_MAIN
    test = build_plugin.SRC_TEST
    assert main.is_dir() and test.is_dir()
    assert main not in test.parents and test not in main.parents
    shipped = {path.name for path in build_plugin.source_files()}
    harness_files = build_plugin.test_source_files()
    assert harness_files
    for harness in harness_files:
        assert harness.name not in shipped, harness.name
    # Every harness the runner names has a source file.
    stems = {path.stem for path in harness_files}
    for main_class in build_plugin.HARNESSES:
        assert main_class.rsplit(".", 1)[-1] in stems, main_class


def _harness_class_prefixes() -> list[str]:
    """Jar entry names a harness class (or one of its inner classes) would have."""
    prefixes = []
    for path in build_plugin.test_source_files():
        relative = path.relative_to(build_plugin.SRC_TEST).with_suffix("").as_posix()
        prefixes += [f"{relative}.class", f"{relative}$"]
    return prefixes


def _assert_no_harness_in(jar: Path) -> None:
    with zipfile.ZipFile(jar) as zf:
        names = zf.namelist()
        manifest = zf.read("META-INF/MANIFEST.MF").decode("utf-8")
    leaked = [name for name in names
              if any(name.startswith(prefix) for prefix in _harness_class_prefixes())]
    assert not leaked, f"{jar} ships harness classes: {leaked}"
    assert "org/loftsim/edit/LoftEditPlugin.class" in names, jar
    assert "Plugin-Class: org.loftsim.edit.LoftEditPlugin" in manifest.splitlines(), manifest


def test_the_harnesses_are_not_shipped_in_the_plugin_jar(toolchain, tmp_path) -> None:
    """Build the jar exactly as ``build_plugin.build`` does, into tmp_path, and
    check no harness class is in it; check ``plugin/dist/loft-edit.jar`` too
    when one has been built."""
    javac, _java, josm = toolchain
    classes = tmp_path / "classes"
    _compile(javac, josm, build_plugin.source_files(), classes)
    build_plugin.stage_panel_icons(classes)
    jar = tmp_path / f"{build_plugin.PLUGIN_ID}.jar"
    build_plugin.write_jar(classes, build_plugin.manifest_text(build_plugin.build_date()), jar)
    _assert_no_harness_in(jar)
    if build_plugin.PLUGIN_JAR.is_file():
        _assert_no_harness_in(build_plugin.PLUGIN_JAR)


def test_manifest_names_the_plugin_class_and_the_pinned_josm() -> None:
    manifest = dict(
        line.split(": ", 1)
        for line in build_plugin.manifest_text("2000-01-01").splitlines()
        if ": " in line
    )
    plugin_class = manifest["Plugin-Class"]
    source = build_plugin.SRC_MAIN.joinpath(*plugin_class.split(".")).with_suffix(".java")
    assert source.is_file(), plugin_class
    assert manifest["Plugin-Mainversion"] == build_plugin.pinned_josm_revision()
    assert manifest["Plugin-Date"] == "2000-01-01"
    assert manifest["Plugin-Link"] == "https://github.com/michigan-traffic-lab/LOFT-Edit"
    assert build_plugin.PLUGIN_JAR.name == "loft-edit.jar"


def test_jdk_discovery_searches_the_recorded_interpreter_and_its_conda_installation(
    tmp_path, monkeypatch
) -> None:
    """A JDK inside a conda environment the build is NOT running from is found:
    the environment of the interpreter recorded in runtime/python_environment.json,
    and every sibling environment of the same conda installation."""
    conda = tmp_path / "anaconda3"
    chosen = conda / "envs" / "chosen"
    sibling = conda / "envs" / "sibling"
    if sys.platform == "win32":
        python = chosen / "python.exe"
        jdk_dir = ("Library", "bin")
    else:
        python = chosen / "bin" / "python"
        jdk_dir = ("bin",)
    for env in (chosen, sibling):
        env.joinpath(*jdk_dir).mkdir(parents=True)
    python.parent.mkdir(parents=True, exist_ok=True)
    python.write_text("")
    recorded = tmp_path / "python_environment.json"
    recorded.write_text(json.dumps({"python": str(python)}), encoding="utf-8")
    monkeypatch.setattr(build_plugin, "SELECTED_PYTHON_FILE", recorded)

    javac = "javac.exe" if sys.platform == "win32" else "javac"
    candidates = {str(path): origin for path, origin in build_plugin.javac_candidates()}
    assert candidates.get(str(chosen.joinpath(*jdk_dir, javac))) == "Python environment"
    assert candidates.get(str(sibling.joinpath(*jdk_dir, javac)), "").startswith("conda installation")
