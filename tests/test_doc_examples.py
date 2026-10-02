"""Every example script and every runnable documentation block must execute.

The unit suite mocks the simulation, and that is exactly how two shipped bugs
survived it: ``aci.vehicle.getSpeed()`` read ``speed_mps`` and
``aci.corridor.getLength()`` read ``length_m`` while the builders emit
``speed`` and ``length``. Both raised ``ACIException`` against a real
simulation. The fake had drifted to the same stale keys, so the suite agreed
with the bug. Two example scripts had drifted with it.

These tests run the real simulator. Discovery, execution and the marking
convention all live in ``tools/run_doc_examples.py``, which is also the local
CLI, so a failure here reproduces with::

    python tools/run_doc_examples.py -k <unit id>
"""

from __future__ import annotations

import os
from pathlib import Path
import sys

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import run_doc_examples as runner  # noqa: E402


_UNITS, _SKIPPED = runner.discover()
_SCRIPTS = [unit for unit in _UNITS if unit.kind == "script"]
_BLOCKS = [unit for unit in _UNITS if unit.kind == "doc-block"]


def _ids(units):
    return [unit.unit_id for unit in units]


# ---------------------------------------------------------------------------
# The real thing: run it all.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("unit", _SCRIPTS, ids=_ids(_SCRIPTS))
def test_example_script_runs_against_the_real_simulator(unit):
    ok, output = runner.run_unit(unit)
    assert ok, runner.describe_failure(unit, output)


@pytest.mark.parametrize("unit", _BLOCKS, ids=_ids(_BLOCKS))
def test_documentation_block_runs_against_the_real_simulator(unit):
    ok, output = runner.run_unit(unit)
    assert ok, runner.describe_failure(unit, output)


# ---------------------------------------------------------------------------
# Guarding the guard.
# ---------------------------------------------------------------------------


def test_there_is_something_to_run():
    """A discovery bug that silently found nothing would pass every test."""
    assert len(_SCRIPTS) >= 3, _ids(_SCRIPTS)
    assert len(_BLOCKS) >= 10, _ids(_BLOCKS)


def test_a_stale_api_reference_fails():
    """The point of the whole file: drift must not pass."""
    unit = runner.Unit(
        unit_id="synthetic",
        kind="doc-block",
        path="synthetic.md",
        line=1,
        source=(
            "import aci\n"
            'aci.start(config_file="example/tutorials/aci/config_aci.xml")\n'
            "try:\n"
            "    aci.vehicle.getSpeedInFurlongsPerFortnight('D0')\n"
            "finally:\n"
            "    aci.close()\n"
        ),
    )
    ok, output = runner.run_unit(unit, timeout=120)
    assert not ok, "a call to a method that does not exist was reported as passing"
    assert "getSpeedInFurlongsPerFortnight" in output


def test_the_headless_guard_keeps_a_default_gui_config_off_the_network():
    """Docs start the default scenario without ``gui=False`` on purpose.

    That config declares no ``<runtime>``, so ``runtime.gui`` defaults to True
    and an unguarded run would fetch the web-UI bundle and bind a port. The
    harness must neutralise that without the block being rewritten.
    """
    unit = runner.Unit(
        unit_id="synthetic-gui",
        kind="doc-block",
        path="synthetic.md",
        line=1,
        source=(
            "import aci\n"
            'aci.start(config_file='
            '"example/scenarios/default/config/simulation_config.xml")\n'
            "try:\n"
            "    assert aci.simulation.getTime() == 0.0\n"
            "finally:\n"
            "    aci.close()\n"
        ),
    )
    ok, output = runner.run_unit(unit, timeout=180)
    assert ok, output
    assert "8888" not in output


def test_the_headless_guard_covers_the_packaged_import_spelling():
    """``from loft import aci`` is what the docs show; it must be guarded too.

    The guard lives on the shared session factory, not on the root ``aci``
    shim alone, so a block that never imports the shim still runs headless.
    """
    unit = runner.Unit(
        unit_id="synthetic-gui-package",
        kind="doc-block",
        path="synthetic.md",
        line=1,
        source=(
            "from loft import aci\n"
            'aci.start(config_file='
            '"example/scenarios/default/config/simulation_config.xml")\n'
            "try:\n"
            "    assert aci.simulation.getPaused() is False\n"
            "    assert aci.simulation.getTime() == 0.0\n"
            "finally:\n"
            "    aci.close()\n"
        ),
    )
    ok, output = runner.run_unit(unit, timeout=180)
    assert ok, output
    assert "8888" not in output


def test_every_skip_directive_states_a_reason():
    """``skip`` without a reason is how a real failure gets silenced."""
    # discover() already raises DirectiveError on a bare skip; this asserts the
    # shipped tree is clean and that the reasons are legible.
    for block in _SKIPPED:
        assert block.reason.strip(), block.unit_id
        assert len(block.reason.strip()) >= 10, (block.unit_id, block.reason)


def test_directive_grammar():
    """The extractor's contract, so the convention cannot rot silently."""
    text = (
        "intro\n\n"
        "<!-- loft-example: skip - a stated reason -->\n"
        "```python\n"
        "raise SystemExit(1)\n"
        "```\n\n"
        "```python\n"
        "first = 1\n"
        "```\n\n"
        "<!-- loft-example: continue -->\n"
        "```python\n"
        "second = first + 1\n"
        "```\n\n"
        "```bash\n"
        "echo not python\n"
        "```\n"
    )
    languages = [lang for lang, _b, _l, _i in runner._iter_fenced_blocks(text)]
    assert languages == ["python", "python", "python", "bash"]

    lines = text.splitlines()
    fences = [i for i, line in enumerate(lines) if line.startswith("```python")]
    assert runner._directive_for(lines, fences[0]) == ("skip", "a stated reason")
    assert runner._directive_for(lines, fences[1]) is None
    assert runner._directive_for(lines, fences[2]) == ("continue", "")


def test_a_bare_skip_directive_is_rejected(tmp_path, monkeypatch):
    """A reason is mandatory, and discovery must refuse the file without one."""
    doc_root = tmp_path / "doc"
    doc_root.mkdir()
    (doc_root / "bad.md").write_text(
        "<!-- loft-example: skip -->\n```python\nraise SystemExit(1)\n```\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(runner, "REPO_ROOT", str(tmp_path))
    monkeypatch.setattr(runner, "DOC_ROOTS", ("doc",))
    monkeypatch.setattr(runner, "DOC_FILES", ())

    with pytest.raises(runner.DirectiveError, match="needs a reason"):
        runner.discover_doc_blocks()


def test_a_continue_with_nothing_to_continue_is_rejected(tmp_path, monkeypatch):
    doc_root = tmp_path / "doc"
    doc_root.mkdir()
    (doc_root / "bad.md").write_text(
        "<!-- loft-example: continue -->\n```python\nx = 1\n```\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(runner, "REPO_ROOT", str(tmp_path))
    monkeypatch.setattr(runner, "DOC_ROOTS", ("doc",))
    monkeypatch.setattr(runner, "DOC_FILES", ())

    with pytest.raises(runner.DirectiveError, match="no preceding"):
        runner.discover_doc_blocks()


def test_example_helper_modules_are_not_mistaken_for_scripts():
    """``example/tutorials/aci/common.py`` is imported by the scripts, not run as one."""
    assert os.path.exists(REPO_ROOT / "example" / "tutorials" / "aci" / "common.py")
    assert "example/tutorials/aci/common.py" not in _ids(_SCRIPTS)
