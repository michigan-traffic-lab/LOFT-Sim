"""The setup story must stay usable for someone starting from nothing.

This file exists because of a concrete failure. A contributor's simulator
binding was broken; every ``from loft... import X`` raised; and rather than
repairing the binding, the missing names were replaced with
``getattr(module, "X", <guess>)`` defaults. The guesses were wrong -- two of
them exactly swapped -- and because a healthy checkout never reaches a fallback,
nothing tested them. The wrong vocabulary spread into the schema generator and
the demand writer, and out into files the simulator rejects.

``loft-edit doctor`` is the way to ASK whether the binding is sound, and it has
to keep working, keep reporting a stale simulator as stale, and keep its hands
off the tree: the previous setup check shelled out to the generator with a
``--check`` flag the generator did not have, and rewrote the tracked schema and
preset on every launch.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import REPO_ROOT, run_cli

DOCTOR_SOURCE = REPO_ROOT / "src" / "loft_edit" / "doctor.py"
CONTRACT_SOURCE = REPO_ROOT / "src" / "loft_edit" / "contract.py"
ENTRY_SOURCE = REPO_ROOT / "src" / "loft_edit" / "launcher" / "entry.py"
GENERATED = (
    REPO_ROOT / "src" / "loft_edit" / "resources" / "schema" / "airspace_schema.json",
    REPO_ROOT / "josm" / "presets" / "loft_airspace_presets.xml",
    REPO_ROOT / "josm" / "validator" / "loft_airspace.ignoretags.cfg",
)


def _digests() -> dict[str, str]:
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in GENERATED}


def test_the_doctor_passes_on_this_tree_and_writes_nothing():
    """The diagnosis a new contributor is told to run must pass here.

    If it does not, either the tree is genuinely misconfigured or the check
    has drifted; both are worth failing over, because this is the command the
    README makes the gate for everything else. And it must leave the generated
    files exactly as it found them: the stale-artifact check is an in-memory
    comparison now, not a regeneration.
    """
    before = _digests()
    result = run_cli("doctor")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Setup is usable." in result.stdout
    assert "the generated schema, JOSM preset and ignore file are current" in result.stdout
    assert _digests() == before, "doctor rewrote a generated artifact"


def test_a_warning_alone_leaves_the_setup_usable():
    """Exit code 0 with warnings, so the launcher opens and CI stays green."""
    result = run_cli("doctor")
    assert result.returncode == 0
    assert "Setup is usable." in result.stdout


def test_quiet_mode_prints_nothing_when_the_setup_is_sound():
    result = run_cli("doctor", "--quiet")
    assert result.returncode == 0
    assert result.stdout.strip() == "", result.stdout


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("LOFT_SIM_PATH", None)
    return env


def test_the_doctor_reports_a_stale_simulator_as_stale(tmp_path):
    """A simulator that imports but lacks the editor's names must be named.

    This is the failure mode that started the whole episode, and the one that
    is easiest to misread: the names look DELETED rather than missing, so the
    check has to say "older", say which directory it read, and say not to
    substitute a value.
    """
    # A 'loft' package that imports cleanly and provides nothing.
    package = tmp_path / "loft"
    package.mkdir()
    (package / "__init__.py").write_text("__version__ = '0.0.0-stale'\n", encoding="utf-8")
    core = package / "core"
    core.mkdir()
    (core / "__init__.py").write_text("", encoding="utf-8")
    (core / "osm_schema.py").write_text("", encoding="utf-8")

    result = run_cli("doctor", env={**_clean_env(), "LOFT_SIM_PATH": str(tmp_path)})
    assert result.returncode == 1
    output = result.stdout + result.stderr
    assert str(tmp_path) in output, "the report must name the checkout it read"
    assert "OLDER" in output or "older" in output
    assert "Do NOT substitute a default value" in output, (
        "the check has to refuse the repair that caused this, by name"
    )


@pytest.mark.parametrize(
    "name, expected",
    [
        ("ROUTE_RELATION_TYPE", "air_route"),
        ("LEGACY_ROUTE_RELATION_TYPE", "route"),
    ],
)
def test_the_route_relation_gate_is_not_swapped(name, expected):
    """Canonical and legacy were supplied to the import gate inverted.

    Pinned here as well as in the doctor because the consequence is silent:
    an inverted pair writes ``type=route`` onto every route relation, which is
    the public OSM type the loader rejects and JOSM flags.
    """
    from loft_edit import contract

    assert getattr(contract, name) == expected


def test_the_import_gate_has_no_fallback_defaults():
    """A default here is a guess written into every file the editor emits.

    The gate's value is that a broken binding fails LOUDLY, so the binding
    gets fixed. ``getattr(module, "X", <default>)`` converts that into a quiet
    guess on exactly the machines where it is wrong, and no test can see it.
    """
    source = CONTRACT_SOURCE.read_text(encoding="utf-8")
    offenders = [
        line.strip() for line in source.splitlines()
        if "getattr(" in line and ("_config_loader" in line or "_osm_schema" in line)
    ]
    assert not offenders, (
        "import these names directly so a stale simulator fails at startup: "
        + "; ".join(offenders)
    )
    # The containing-repository rule: the LOFT-Sim repository this editor
    # folder sits in is the intended simulator, so no environment variable is
    # needed in the normal layout.
    assert "containing = _REPO_ROOT.parent" in source


def test_only_output_corrupting_findings_stop_the_editor_from_opening():
    """A warning must not become a gate.

    The launcher refuses to open when the doctor fails, so what counts as a
    failure decides what can lock a working editor out. The rule is narrow on
    purpose: only a binding that makes the editor write files the simulator
    cannot read is a PROBLEM. Everything else is reported and does not block.

    This is pinned because it regressed once. An interpreter below the
    simulator's declared floor was treated as fatal, and it refused to open an
    editor whose binding, contract names and written vocabulary were all
    correct -- protecting nothing while blocking real work.
    """
    source = DOCTOR_SOURCE.read_text(encoding="utf-8")

    version_check = source[source.index("def _python_version("):]
    version_check = version_check[:version_check.index("\ndef ")]
    assert "report.warn(" in version_check
    assert "report.fail(" not in version_check, (
        "an unsupported interpreter that still produces correct files must "
        "warn, not block"
    )
    # And the floor is read from the simulator rather than duplicated here.
    assert "requires-python" in source
    assert "(3, 12)" not in source, "no hard-coded floor"

    # A missing plugin jar is a warning too: it means no LOFT menu, not wrong
    # files.
    jar_check = source[source.index("def _plugin_jar("):]
    jar_check = jar_check[:jar_check.index("\ndef ")]
    assert "report.warn(" in jar_check and "report.fail(" not in jar_check


def test_the_doctor_never_shells_out_to_the_generator():
    """The stale-artifact check is an in-memory comparison.

    The previous setup check ran ``generate_schema.py --check`` in a
    subprocess; the generator ignored the unknown flag and REWROTE the tracked
    files on every launch. The doctor now loads the generator by path and
    calls its ``drift()``, which has no code path to a file.
    """
    source = DOCTOR_SOURCE.read_text(encoding="utf-8")
    assert "generator.drift()" in source
    assert "spec_from_file_location" in source
    assert '"--check"' not in source
    # The one subprocess left is `pip show`, which reads.
    subprocess_lines = [
        line.strip() for line in source.splitlines() if "subprocess.run(" in line
    ]
    assert len(subprocess_lines) == 1, subprocess_lines
    pip_call = source[source.index("subprocess.run("):]
    assert '"pip", "show"' in pip_call[:200]


def test_the_launcher_entry_runs_the_doctor_before_opening_anything():
    source = ENTRY_SOURCE.read_text(encoding="utf-8")
    assert '[sys.executable, "-m", "loft_edit", "doctor", "--quiet"]' in source
    assert "--skip-setup-check" in source
    assert "check_setup" not in source


def test_the_console_scripts_are_installed():
    """``pip install -e .`` provides both entry points."""
    result = subprocess.run(
        [sys.executable, "-c", "from loft_edit.cli import main; from loft_edit.launcher.entry import main as m"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    scripts = Path(sys.executable).parent
    names = {path.stem.lower() for path in scripts.iterdir()}
    assert "loft-edit" in names, sorted(names)[:20]
    assert "loft-edit-launch" in names


@pytest.mark.parametrize("stage", ["load", "drift"])
def test_a_generator_that_raises_is_a_numbered_problem_not_a_traceback(monkeypatch, stage):
    """The generator runs in the doctor's own process, so whatever it raises
    must become a FAIL with a fix. A corrupt or merge-conflicted
    airspace_schema.json is the realistic case: json.load raises
    JSONDecodeError, which used to end ``doctor --quiet`` (the launcher's gate)
    with a raw traceback."""
    import json

    from loft_edit import doctor

    broken = json.JSONDecodeError("Expecting value", "<<<<<<< HEAD", 0)

    class _Generator:
        @staticmethod
        def drift():
            raise broken

    def _load():
        if stage == "load":
            raise broken
        return _Generator()

    monkeypatch.setattr(doctor, "_load_generator", _load)
    report = doctor.Report()
    doctor._generated_artifacts(report)
    assert len(report.problems) == 1, report.lines
    message, fix = report.problems[0]
    assert "could not run" in message and "JSONDecodeError" in message
    assert "git checkout -- src/loft_edit/resources/schema/airspace_schema.json" in fix
    assert "python dev-tools/generate_schema.py" in fix
