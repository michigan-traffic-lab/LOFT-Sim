"""Suite-wide guard: running the tests must not modify a maintained file.

``examples/sample_demo`` is a MAINTAINED artifact, not a fixture. It is the
scenario the README walks a new user through, the network every shipped-file
test reads, and the folder ``dev-tools/build_sample_demo.py`` regenerates on
purpose. It is also, therefore, the easiest thing in this repository for a test
to write through to: a harness that opens the tracked network and lets its
framework save the layer back, or a writer handed the real path instead of a
temp copy, leaves the sample rewritten in somebody else's serialization.

That happened, and the cost was not the rewrite. It was that the rewrite is
INVISIBLE: the suite passes, the working tree is dirty, and the next commit
carries a sample_demo change nobody authored and nobody reviewed.

So the property is enforced, not remembered. Every file under ``examples/`` and
``tests/fixtures/`` is hashed before the first test and again after the last
one, and a difference FAILS THE SESSION even when every test passed - because a
green suite that dirties the tree is exactly the failure mode being closed.
Tests that need to mutate a scenario copy it to ``tmp_path`` first.

The guard walks the directories rather than asking git: this repository's
history starts fresh, and a tree that is maintained by hand or by a generator
is maintained whether or not it is committed yet.
"""

from __future__ import annotations

import hashlib
import importlib.util
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEV_TOOLS = REPO_ROOT / "dev-tools"
SAMPLE = REPO_ROOT / "examples" / "sample_demo"
FIXTURES = REPO_ROOT / "tests" / "fixtures"

#: The trees the guard watches. Everything under them is either maintained by
#: a generator or authored by hand; nothing under them is scratch space.
GUARDED_TREES = ("examples", "tests/fixtures")

_SNAPSHOT_KEY = "_loft_guarded_snapshot"


def guarded_files(trees: tuple[str, ...] = GUARDED_TREES) -> list[Path]:
    """Every file under the guarded trees, as repo-relative paths."""
    found: list[Path] = []
    for tree in trees:
        root = REPO_ROOT / tree
        if not root.is_dir():
            continue
        found.extend(
            path.relative_to(REPO_ROOT)
            for path in sorted(root.rglob("*"))
            if path.is_file()
        )
    return found


def snapshot_tree(trees: tuple[str, ...] = GUARDED_TREES) -> dict[str, str]:
    """Hash every guarded file.

    Raw bytes, so a rewrite that changes only line endings counts too: the
    committed file is what the next reader gets, and a serialization change is
    a change.
    """
    return {
        relative.as_posix(): hashlib.sha256((REPO_ROOT / relative).read_bytes()).hexdigest()
        for relative in guarded_files(trees)
    }


def diff_snapshots(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """One human-readable line per guarded file the suite changed."""
    changes: list[str] = []
    for name in sorted(set(before) | set(after)):
        was = before.get(name)
        now = after.get(name)
        if was == now:
            continue
        if was is None:
            changes.append(f"{name}: created by the test suite")
        elif now is None:
            changes.append(f"{name}: DELETED by the test suite")
        else:
            changes.append(f"{name}: REWRITTEN by the test suite")
    return changes


def input_option(config_root, key: str) -> str | None:
    """Read one ``input`` option of a simulation config, or None if unset.

    simulation_config.xml is the ONE option-style document in a scenario -
    LOFT-Sim's ``.sumocfg`` - so a setting is a child element carrying a
    ``value`` attribute: ``<input><network_file value="..."/></input>``. The
    other three config documents keep the attribute-row form, and that
    boundary is deliberate.
    """
    if config_root is None:
        return None
    section = config_root.find("input")
    if section is None:
        return None
    option = section.find(key)
    if option is None:
        return None
    return option.get("value")


def run_cli(*args: str, cwd: Path = REPO_ROOT, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run ``python -m loft_edit <args>`` exactly as the JOSM plugin does."""
    return subprocess.run(
        [sys.executable, "-m", "loft_edit", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        env=env,
    )


_DEV_TOOL_CACHE: dict[str, object] = {}


def dev_tool(name: str):
    """Import ``dev-tools/<name>.py`` as a module (cached per session).

    dev-tools/ is not a package and is not installed; the scripts are loaded
    by path, the way ``loft-edit doctor`` loads the generator.
    """
    if name in _DEV_TOOL_CACHE:
        return _DEV_TOOL_CACHE[name]
    path = DEV_TOOLS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"loft_edit_dev_tools_{name}", path)
    assert spec and spec.loader, path
    module = importlib.util.module_from_spec(spec)
    # Registered before exec: the modules define dataclasses, and dataclasses
    # resolves annotations through sys.modules[cls.__module__].
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    _DEV_TOOL_CACHE[name] = module
    return module


def pytest_sessionstart(session) -> None:
    setattr(session.config, _SNAPSHOT_KEY, snapshot_tree())


def pytest_sessionfinish(session, exitstatus) -> None:
    before = getattr(session.config, _SNAPSHOT_KEY, None)
    if before is None:
        return
    changes = diff_snapshots(before, snapshot_tree())
    if not changes:
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    lines = [
        "",
        "ERROR: the test suite modified maintained files under "
        + ", ".join(GUARDED_TREES)
        + ":",
        *(f"  {line}" for line in changes),
        "",
        "A test must copy a scenario to tmp_path before writing to it. Restore",
        "the tree from git.",
    ]
    message = "\n".join(lines)
    if reporter is not None:
        reporter.write_line(message, red=True)
    else:  # pragma: no cover - only when the terminal plugin is disabled
        print(message)
    # A green suite that dirties the tree is the failure being closed, so the
    # session fails even when every test passed.
    session.exitstatus = 1
