#!/usr/bin/env python3
"""Execute every example script and every runnable documentation code block.

Two real bugs shipped because nothing ran this code. ``aci.vehicle.getSpeed()``
read ``speed_mps`` and ``aci.corridor.getLength()`` read ``length_m`` while the
builders emit ``speed`` and ``length``; both raised ``ACIException`` against a
real simulation, and the unit suite stayed green because its fake simulation
had drifted to the same stale keys. The same drift had reached two of the
example scripts. A fake cannot catch that. Only running the real thing can.

What is executed
----------------

* **Example scripts** -- every ``.py`` under ``example/`` that has an
  ``if __name__ == "__main__":`` entry point. Files without one are helper
  modules (``example/tutorials/aci/common.py``) and are imported by the scripts anyway.

* **Documentation blocks** -- every ```` ```python ```` fenced block in
  ``README.md`` and in every ``.md`` file under ``doc/`` and ``example/``.
  Blocks in other languages are never executed: ```` ```bash ```` blocks are
  illustrative and have no runner, and ```` ```xml ```` blocks are validated
  against their schema by ``tests/test_doc_xml_blocks.py`` instead.

Marking a block
---------------

Executable is the default, so a block that references an API which no longer
exists fails CI. Two directives, written as an HTML comment on the line
immediately before the opening fence, change that::

    <!-- loft-example: skip - reason the block cannot run standalone -->
    <!-- loft-example: continue -->

``skip`` excludes the block. A reason is mandatory: it is what stops the
directive from becoming a way to silence a genuine failure.

``continue`` appends the block to the previous executable block *in the same
file*, so a page that develops one script across several fences runs as the
single script the reader is meant to end up with.

Usage
-----

::

    python tools/run_doc_examples.py            # everything
    python tools/run_doc_examples.py --list     # what would run, and why not
    python tools/run_doc_examples.py --scripts  # example scripts only
    python tools/run_doc_examples.py --docs     # documentation blocks only
    python tools/run_doc_examples.py -k toy     # only units matching a substring

The pytest wrapper in ``tests/test_doc_examples.py`` reports one test per unit
and calls straight into this module, so a CI failure reproduces locally with
the same command.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import os
import re
import subprocess
import sys
import tempfile


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS_DIR = os.path.join(REPO_ROOT, "tools")

#: Markdown roots scanned for runnable blocks, relative to the repository root.
DOC_ROOTS = ("doc", "example")
#: Individual markdown files scanned in addition to DOC_ROOTS.
DOC_FILES = ("README.md",)
#: Directory to scan for example scripts.
SCRIPT_ROOT = "example"

#: Fence languages we know how to execute. Everything else is prose.
EXECUTABLE_LANGUAGES = {"python"}

_FENCE_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,})[ \t]*([A-Za-z0-9_+-]*)[ \t]*$")
_DIRECTIVE_RE = re.compile(
    r"<!--\s*loft-example:\s*(?P<action>skip|continue)\b(?P<rest>[^>]*?)-->",
    re.IGNORECASE,
)
_MAIN_GUARD_RE = re.compile(r"^if\s+__name__\s*==", re.MULTILINE)

_SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "outputs",
    "dist",
    "build",
}

DEFAULT_TIMEOUT_S = 300


class DirectiveError(Exception):
    """A ``loft-example`` directive is malformed."""


@dataclass
class Unit:
    """One thing to execute."""

    unit_id: str
    kind: str  # "script" or "doc-block"
    path: str  # repo-relative
    line: int  # 1-based line of the opening fence, or 1 for a script
    source: str = ""
    #: Extra (path, line) pairs folded in by ``continue`` directives.
    continued_from: list[tuple[str, int]] = field(default_factory=list)


@dataclass
class SkippedBlock:
    unit_id: str
    path: str
    line: int
    reason: str


def _walk(root: str, suffix: str) -> list[str]:
    found = []
    for dirpath, dirnames, filenames in os.walk(os.path.join(REPO_ROOT, root)):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for name in sorted(filenames):
            if name.endswith(suffix):
                found.append(
                    os.path.relpath(os.path.join(dirpath, name), REPO_ROOT).replace(
                        os.sep, "/"
                    )
                )
    return found


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def discover_scripts() -> list[Unit]:
    """Every example script, identified by its ``__main__`` entry point."""
    units = []
    for relative in _walk(SCRIPT_ROOT, ".py"):
        with open(os.path.join(REPO_ROOT, relative), encoding="utf-8") as handle:
            text = handle.read()
        if not _MAIN_GUARD_RE.search(text):
            continue  # a helper module, not a script
        units.append(Unit(unit_id=relative, kind="script", path=relative, line=1))
    return units


def _markdown_files() -> list[str]:
    files = []
    for root in DOC_ROOTS:
        files.extend(_walk(root, ".md"))
    for name in DOC_FILES:
        if os.path.exists(os.path.join(REPO_ROOT, name)):
            files.append(name)
    return sorted(set(files))


def _directive_for(lines: list[str], fence_index: int) -> tuple[str, str] | None:
    """The ``loft-example`` directive attached to the fence, if any.

    The directive is the HTML comment on the last non-blank line before the
    opening fence, so it reads as part of the block in the source.
    """
    index = fence_index - 1
    while index >= 0 and not lines[index].strip():
        index -= 1
    if index < 0:
        return None
    match = _DIRECTIVE_RE.search(lines[index])
    if not match:
        return None
    action = match.group("action").lower()
    reason = match.group("rest").strip().lstrip("-–—:").strip()
    return action, reason


def _iter_fenced_blocks(text: str):
    """Yield ``(language, body, opening_fence_line, fence_index)``."""
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        match = _FENCE_RE.match(lines[index])
        if not match:
            index += 1
            continue
        indent, ticks, language = match.groups()
        marker = ticks[0] * len(ticks)
        close = index + 1
        while close < len(lines):
            stripped = lines[close].strip()
            if stripped.startswith(marker) and set(stripped) == {ticks[0]}:
                break
            close += 1
        body = "\n".join(
            line[len(indent):] if line.startswith(indent) else line
            for line in lines[index + 1 : close]
        )
        yield language.lower(), body, index + 1, index
        index = close + 1


def discover_doc_blocks() -> tuple[list[Unit], list[SkippedBlock]]:
    """Runnable documentation blocks, plus the ones a directive excluded."""
    units: list[Unit] = []
    skipped: list[SkippedBlock] = []
    for relative in _markdown_files():
        with open(os.path.join(REPO_ROOT, relative), encoding="utf-8") as handle:
            text = handle.read()
        lines = text.splitlines()
        previous: Unit | None = None
        for language, body, fence_line, fence_index in _iter_fenced_blocks(text):
            if language not in EXECUTABLE_LANGUAGES:
                continue
            directive = _directive_for(lines, fence_index)
            unit_id = f"{relative}:{fence_line}"
            if directive is None:
                unit = Unit(
                    unit_id=unit_id,
                    kind="doc-block",
                    path=relative,
                    line=fence_line,
                    source=body,
                )
                units.append(unit)
                previous = unit
                continue
            action, reason = directive
            if action == "skip":
                if not reason:
                    raise DirectiveError(
                        f"{unit_id}: 'loft-example: skip' needs a reason, as in "
                        "<!-- loft-example: skip - fragment, no session -->"
                    )
                skipped.append(
                    SkippedBlock(
                        unit_id=unit_id, path=relative, line=fence_line, reason=reason
                    )
                )
                # A skipped block breaks the chain: nothing may continue it.
                previous = None
                continue
            # action == "continue"
            if previous is None:
                raise DirectiveError(
                    f"{unit_id}: 'loft-example: continue' has no preceding "
                    "executable block in this file to continue."
                )
            previous.source = f"{previous.source}\n\n{body}"
            previous.continued_from.append((relative, fence_line))
    return units, skipped


def discover() -> tuple[list[Unit], list[SkippedBlock]]:
    blocks, skipped = discover_doc_blocks()
    return discover_scripts() + blocks, skipped


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def _environment() -> dict[str, str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        TOOLS_DIR + (os.pathsep + existing if existing else "")
    )
    # Never let a snippet open a browser tab, even if the guard is bypassed.
    env["BROWSER"] = "true"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


#: Prepended to every generated doc script. Exactly one line, so a traceback
#: line number maps to the markdown by subtracting it.
_PRELUDE = "import _loft_example_harness  # noqa: F401\n"
_PRELUDE_LINES = 1


def run_unit(unit: Unit, timeout: float = DEFAULT_TIMEOUT_S) -> tuple[bool, str]:
    """Execute one unit. Returns ``(ok, combined output)``."""
    if unit.kind == "script":
        # Reproduce `python example/foo.py`: the script's own directory leads
        # sys.path so its `from common import ...` resolves, and the harness
        # is imported first so the headless guard is in place.
        launcher = (
            "import os, sys, runpy\n"
            "target = sys.argv[1]\n"
            "sys.path.insert(0, os.path.dirname(os.path.abspath(target)))\n"
            "import _loft_example_harness  # noqa: F401\n"
            "runpy.run_path(target, run_name='__main__')\n"
        )
        argv = [sys.executable, "-c", launcher, unit.path]
        return _spawn(argv, timeout)

    with tempfile.TemporaryDirectory(prefix="loft-doc-") as tmpdir:
        script = os.path.join(tmpdir, "doc_block.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(_PRELUDE)
            handle.write(unit.source)
            if not unit.source.endswith("\n"):
                handle.write("\n")
        return _spawn([sys.executable, script], timeout)


def _spawn(argv: list[str], timeout: float) -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            argv,
            cwd=REPO_ROOT,
            env=_environment(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout:g}s"
    output = (completed.stdout or "") + (completed.stderr or "")
    return completed.returncode == 0, output


def describe_failure(unit: Unit, output: str) -> str:
    """A failure message that points at the markdown, not the temp file."""
    location = f"{unit.path}:{unit.line}"
    if unit.continued_from:
        joined = ", ".join(f"{p}:{line}" for p, line in unit.continued_from)
        location += f" (continued at {joined})"
    hint = ""
    if unit.kind == "doc-block":
        hint = (
            f"\nLine N of the generated script is line N + {unit.line - _PRELUDE_LINES}"
            f" of {unit.path}.\n"
        )
    tail = output.strip() or "(no output)"
    if len(tail) > 8000:
        tail = tail[:4000] + "\n...\n" + tail[-4000:]
    return f"{unit.kind} {location} failed.{hint}\n{tail}"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--scripts", action="store_true", help="Example scripts only.")
    parser.add_argument("--docs", action="store_true", help="Documentation blocks only.")
    parser.add_argument(
        "--list", action="store_true", help="List units without executing them."
    )
    parser.add_argument("-k", dest="filter", default="", help="Substring filter on unit id.")
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="Per-unit timeout in seconds."
    )
    args = parser.parse_args(argv)

    try:
        units, skipped = discover()
    except DirectiveError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2

    if args.scripts and not args.docs:
        units = [u for u in units if u.kind == "script"]
    if args.docs and not args.scripts:
        units = [u for u in units if u.kind == "doc-block"]
    if args.filter:
        units = [u for u in units if args.filter in u.unit_id]

    if args.list:
        for unit in units:
            print(f"RUN  {unit.kind:10s} {unit.unit_id}")
        for block in skipped:
            print(f"SKIP doc-block  {block.unit_id}  -- {block.reason}")
        print(f"\n{len(units)} to run, {len(skipped)} skipped by directive.")
        return 0

    failures = []
    for unit in units:
        ok, output = run_unit(unit, timeout=args.timeout)
        print(f"{'ok  ' if ok else 'FAIL'} {unit.kind:10s} {unit.unit_id}", flush=True)
        if not ok:
            failures.append(describe_failure(unit, output))

    print()
    for message in failures:
        print("-" * 72)
        print(message)
    print("-" * 72)
    print(
        f"{len(units) - len(failures)}/{len(units)} passed, "
        f"{len(skipped)} skipped by directive."
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
