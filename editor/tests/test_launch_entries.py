"""The desktop entry points stay launchable, as shipped.

Every property here has already rotted invisibly on Windows checkouts, where
nothing exercises the POSIX launchers:

* the original macOS launcher was committed with CRLF, so its shebang read
  ``#!/bin/zsh\\r`` and macOS reported "bad interpreter" for months;
* ``install_linux_desktop_entry.sh`` was committed with a UTF-8 byte-order
  mark ahead of its shebang, so the kernel saw ``\\xef\\xbb\\xbf#!/bin/sh`` and
  refused to run it;
* the rename to ``LOFT-Edit.app`` detached the ``.gitattributes`` eol=lf rule,
  which kept naming the old bundle path and silently matched nothing;
* a repository committed from Windows (``core.filemode=false``) records every
  file as 100644, so a Linux or macOS clone gets launchers that will not run
  and a bundle Finder refuses to open.

The checks read the working tree, which is all there is before the first
commit, and, whenever the checkout is a git work tree, the git index too: that
is what a clone receives, and on Windows it is the only place the executable
bit exists at all.
"""

from __future__ import annotations

import fnmatch
import json
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCHERS = REPO_ROOT / "launchers"
APP_BUNDLE = LAUNCHERS / "LOFT-Edit.app"
MACOS_DIR = APP_BUNDLE / "Contents" / "MacOS"

# Entry-point names retired with the predecessor editor. The guard below
# asserts they never come back; each is spelled in pieces so the guard
# itself stays out of the repository-wide grep for retired names, which has
# to come up empty. The joined strings are exactly the old names.
RETIRED_ENTRY_NAMES = (
    "launch_" + "airspace" + "_ide",
    "airspace" + "_ide.py",
)

#: Everything the desktop entries exec directly.
POSIX_LAUNCHERS = (
    LAUNCHERS / "loft-edit.sh",
    LAUNCHERS / "install_linux_desktop_entry.sh",
    MACOS_DIR / "LOFT-Edit",
)

UTF8_BOM = b"\xef\xbb\xbf"


def test_the_bundle_executable_exists_and_is_named_by_the_plist():
    with (APP_BUNDLE / "Contents" / "Info.plist").open("rb") as handle:
        info = plistlib.load(handle)
    executable = MACOS_DIR / info["CFBundleExecutable"]
    assert executable.is_file(), (
        f"Info.plist names CFBundleExecutable={info['CFBundleExecutable']!r} but no "
        f"such file exists under {MACOS_DIR} -- the bundle cannot launch."
    )
    icon = APP_BUNDLE / "Contents" / "Resources" / f"{info['CFBundleIconFile']}.icns"
    assert icon.is_file(), icon


@pytest.mark.parametrize("path", POSIX_LAUNCHERS, ids=lambda p: p.name)
def test_posix_launchers_start_with_a_clean_sh_shebang(path: Path):
    raw = path.read_bytes()
    assert not raw.startswith(UTF8_BOM), (
        f"{path.name} starts with a UTF-8 byte-order mark; the kernel would see "
        "'\\xef\\xbb\\xbf#!/bin/sh' and refuse to execute it. Save the file as "
        "UTF-8 without BOM."
    )
    assert raw.startswith(b"#!/bin/sh\n"), raw[:20]
    assert b"\r" not in raw, (
        f"{path.name} contains CRLF; the kernel would look for an interpreter "
        "literally named 'sh\\r' and macOS reports 'bad interpreter'."
    )


@pytest.mark.parametrize("path", POSIX_LAUNCHERS, ids=lambda p: p.name)
def test_posix_launchers_are_executable_where_the_filesystem_can_say(path: Path):
    if sys.platform == "win32":
        pytest.skip(
            "NTFS has no executable bit; "
            "test_posix_launchers_are_committed_executable checks the git index instead"
        )
    assert os.access(path, os.X_OK), f"chmod +x {path}"


def _git(*args: str) -> subprocess.CompletedProcess | None:
    git = shutil.which("git")
    if git is None:
        return None
    return subprocess.run(
        [git, *args],
        cwd=str(REPO_ROOT),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
    )


def _git_index() -> dict[str, tuple[str, str]] | None:
    """``{repo-relative path: (mode, blob id)}`` for the POSIX launchers as the
    git index records them, or ``None`` when this folder is not inside a git
    work tree (no history yet, a source archive, or git not installed)."""
    top = _git("rev-parse", "--show-toplevel")
    if top is None or top.returncode != 0:
        return None
    toplevel = Path(top.stdout.decode("utf-8").strip()).resolve()
    here = REPO_ROOT.resolve()
    if toplevel != here and toplevel not in here.parents:
        return None
    relative = [path.relative_to(REPO_ROOT).as_posix() for path in POSIX_LAUNCHERS]
    listed = _git("ls-files", "-s", "--", *relative)
    assert listed is not None and listed.returncode == 0, listed
    index: dict[str, tuple[str, str]] = {}
    for line in listed.stdout.decode("utf-8").splitlines():
        meta, name = line.split("\t", 1)
        mode, blob, _stage = meta.split()
        index[name] = (mode, blob)
    return index


@pytest.mark.parametrize("path", POSIX_LAUNCHERS, ids=lambda p: p.name)
def test_posix_launchers_are_committed_executable(path: Path):
    """The mode a clone receives is the mode in the git index.

    A commit made on Windows records 100644 unless the bit is set explicitly,
    and nothing on Windows notices: the filesystem check above skips there.
    The previous repository had all three at 100755; this keeps it that way.
    """
    index = _git_index()
    if index is None:
        pytest.skip("not a git work tree yet; nothing records a mode to check")
    relative = path.relative_to(REPO_ROOT).as_posix()
    fix = f"git add --chmod=+x {relative}"
    assert relative in index, f"{relative} is not in the git index; run: {fix}"
    mode, blob = index[relative]
    assert mode == "100755", (
        f"{relative} is recorded as {mode}, so a Linux or macOS clone cannot "
        f"execute it. Run: {fix}  (or git update-index --chmod=+x {relative})"
    )
    committed = _git("cat-file", "blob", blob)
    assert committed is not None and committed.returncode == 0, committed
    assert not committed.stdout.startswith(UTF8_BOM), f"{relative} is staged with a UTF-8 BOM"
    assert b"\r" not in committed.stdout, f"{relative} is staged with CRLF line endings"


def test_every_launcher_execs_the_one_entry_module():
    """Both shells resolve an interpreter and run the same module.

    The macOS wrapper delegates to the POSIX script, so the search exists in
    exactly two places (sh and cmd), and neither grows into a second source of
    truth for the environment choice, which lives in loft_edit.launcher.
    """
    sh = (LAUNCHERS / "loft-edit.sh").read_text(encoding="utf-8")
    cmd = (LAUNCHERS / "loft-edit.cmd").read_text(encoding="utf-8")
    wrapper = (MACOS_DIR / "LOFT-Edit").read_text(encoding="utf-8")
    assert 'exec "$PYTHON" -m loft_edit.launcher.entry "$@"' in sh
    assert "-m loft_edit.launcher.entry %*" in cmd
    assert "/loft-edit.sh" in wrapper
    for text in (sh, cmd):
        assert "LOFT_EDIT_PYTHON" in text
        # The old name is still honoured, with a notice, so an existing shell
        # profile keeps working.
        assert "LOFT_AIRSPACE_PYTHON" in text
        assert "deprecated" in text
        for stale in RETIRED_ENTRY_NAMES:
            assert stale not in text, stale


def test_a_gitattributes_lf_rule_actually_matches_every_posix_launcher():
    """The protection has to track renames, not just exist.

    When the bundle was renamed, the eol=lf line kept naming the OLD path,
    matched nothing, and the pin silently ended. So do not just assert the
    file mentions eol=lf: assert some eol=lf pattern MATCHES each launcher.
    """
    attributes = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")
    patterns = [
        line.split()[0]
        for line in attributes.splitlines()
        if "eol=lf" in line and not line.lstrip().startswith("#")
    ]
    for path in POSIX_LAUNCHERS:
        relative = path.relative_to(REPO_ROOT).as_posix()
        assert any(
            fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(relative, f"**/{pattern}")
            for pattern in patterns
        ), (
            f"no eol=lf rule in .gitattributes matches {relative!r}; the LF pin "
            "has come loose."
        )
    # And the Windows launcher is pinned the other way.
    assert any(
        "*.cmd" in line and "eol=crlf" in line for line in attributes.splitlines()
    )


def test_the_desktop_entry_template_points_at_files_that_exist():
    desktop = (LAUNCHERS / "loft-edit.desktop").read_text(encoding="utf-8")
    entries = dict(
        line.split("=", 1)
        for line in desktop.splitlines()
        if "=" in line and not line.startswith(("#", "["))
    )
    assert (LAUNCHERS / entries["Exec"]).is_file(), entries["Exec"]
    assert (LAUNCHERS / entries["Icon"]).is_file(), entries["Icon"]
    installer = (LAUNCHERS / "install_linux_desktop_entry.sh").read_text(encoding="utf-8")
    assert 'LAUNCHER="$LAUNCHERS/loft-edit.sh"' in installer
    assert "ControlPanelIcon.png" in installer
    assert (APP_BUNDLE / "Contents" / "Resources" / "ControlPanelIcon.png").is_file()


# ---------------------------------------------------------------------------
# The wrappers actually start, and pick the interpreter in the documented
# order: LOFT_EDIT_PYTHON > LOFT_AIRSPACE_PYTHON (deprecated) >
# runtime/python_environment.json > .venv > PATH.
# ---------------------------------------------------------------------------

#: A POSIX sh, when this machine has one (Git for Windows ships one too).
SH = shutil.which("sh")


def _clean_env(**extra: str) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in ("LOFT_EDIT_PYTHON", "LOFT_AIRSPACE_PYTHON")
    }
    env.update(extra)
    return env


def _run(cmd: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        env=env,
        cwd=str(REPO_ROOT),
        stdin=subprocess.DEVNULL,  # a failing .cmd ends in `pause`
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


@pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe is Windows-only")
def test_the_windows_launcher_starts_the_entry_module():
    result = _run(
        ["cmd.exe", "/d", "/c", str(LAUNCHERS / "loft-edit.cmd"), "--josm", "--help"],
        _clean_env(LOFT_EDIT_PYTHON=sys.executable),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "usage: loft-edit-launch --josm" in result.stdout
    assert "--prepare-only" in result.stdout


@pytest.mark.skipif(SH is None, reason="no POSIX sh on PATH")
def test_the_posix_launcher_starts_the_entry_module():
    result = _run(
        [SH, (LAUNCHERS / "loft-edit.sh").as_posix(), "--josm", "--help"],
        _clean_env(LOFT_EDIT_PYTHON=sys.executable),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "usage: loft-edit-launch --josm" in result.stdout
    assert "--prepare-only" in result.stdout


def _checkout_copy(tmp_path: Path, launcher: str) -> Path:
    """The launcher copied into a bare checkout of its own, so REPO_ROOT (and
    with it runtime/ and .venv/) resolves inside tmp_path."""
    target = tmp_path / "repo" / "launchers" / launcher
    target.parent.mkdir(parents=True)
    target.write_bytes((LAUNCHERS / launcher).read_bytes())
    return target


def _record(repo: Path, python: Path) -> None:
    (repo / "runtime").mkdir(parents=True, exist_ok=True)
    (repo / "runtime" / "python_environment.json").write_text(
        json.dumps({"python": str(python)}), encoding="utf-8"
    )


def _fake_sh_python(path: Path, name: str) -> Path:
    """An "interpreter" that names itself on stderr, then runs this Python."""
    path.parent.mkdir(parents=True, exist_ok=True)
    real = Path(sys.executable).as_posix()
    path.write_text(f'#!/bin/sh\necho "LAUNCHED:{name}" >&2\nexec "{real}" "$@"\n', encoding="utf-8", newline="\n")
    path.chmod(0o755)
    return path


@pytest.mark.skipif(SH is None, reason="no POSIX sh on PATH")
@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("everything", "env"),
        ("legacy", "legacy"),
        ("missing-override", "json"),
        ("recorded", "json"),
        ("venv", "venv"),
        ("path", "path"),
    ],
)
def test_the_posix_launcher_picks_the_interpreter_in_order(tmp_path, case, expected):
    if case == "path" and any(
        Path(p).exists()
        for p in ("/opt/anaconda3/bin/python3", "/opt/anaconda3/bin/python", "/opt/miniconda3/bin/python3")
    ):
        pytest.skip("a conda install under /opt is searched before PATH on this machine")
    script = _checkout_copy(tmp_path, "loft-edit.sh")
    repo = script.parents[1]
    path_dir = tmp_path / "path-bin"
    # python3 on PATH is also what the script uses to read the JSON record.
    _fake_sh_python(path_dir / "python3", "path")
    env = _clean_env(
        PATH=f"{path_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        HOME=str(tmp_path / "home"),
    )
    if case == "everything":
        env["LOFT_EDIT_PYTHON"] = str(_fake_sh_python(tmp_path / "env" / "python", "env"))
        env["LOFT_AIRSPACE_PYTHON"] = str(_fake_sh_python(tmp_path / "legacy" / "python", "legacy"))
    if case == "legacy":
        env["LOFT_AIRSPACE_PYTHON"] = str(_fake_sh_python(tmp_path / "legacy" / "python", "legacy"))
    if case == "missing-override":
        env["LOFT_EDIT_PYTHON"] = str(tmp_path / "no-such-python")
    if case in ("everything", "legacy", "missing-override", "recorded"):
        _record(repo, _fake_sh_python(tmp_path / "recorded" / "bin" / "python", "json"))
    if case in ("everything", "legacy", "missing-override", "recorded", "venv"):
        _fake_sh_python(repo / ".venv" / "bin" / "python", "venv")

    result = _run([SH, script.as_posix(), "--help"], env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "usage: loft-edit-launch" in result.stdout
    launched = [line for line in result.stderr.splitlines() if line.startswith("LAUNCHED:")]
    assert launched == [f"LAUNCHED:{expected}"], result.stderr
    if case == "legacy":
        assert "LOFT_AIRSPACE_PYTHON is deprecated" in result.stderr
    if case == "missing-override":
        assert "LOFT_EDIT_PYTHON=" in result.stderr and "ignoring it" in result.stderr


def _fake_bat_python(path: Path, name: str) -> Path:
    """The Windows counterpart: a batch file the launcher runs as the interpreter."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'@echo LAUNCHED:{name} 1>&2\r\n@"{sys.executable}" %*\r\n', encoding="ascii", newline="")
    return path


@pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe is Windows-only")
@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("everything", "env"),
        ("legacy", "legacy"),
        ("missing-override", "json"),
        ("recorded", "json"),
    ],
)
def test_the_windows_launcher_picks_the_interpreter_in_order(tmp_path, case, expected):
    script = _checkout_copy(tmp_path, "loft-edit.cmd")
    repo = script.parents[1]
    env = _clean_env()
    if case == "everything":
        env["LOFT_EDIT_PYTHON"] = str(_fake_bat_python(tmp_path / "env" / "python.bat", "env"))
        env["LOFT_AIRSPACE_PYTHON"] = str(_fake_bat_python(tmp_path / "legacy" / "python.bat", "legacy"))
    if case == "legacy":
        env["LOFT_AIRSPACE_PYTHON"] = str(_fake_bat_python(tmp_path / "legacy" / "python.bat", "legacy"))
    if case == "missing-override":
        env["LOFT_EDIT_PYTHON"] = str(tmp_path / "no such python.exe")
    _record(repo, _fake_bat_python(tmp_path / "recorded" / "python.bat", "json"))

    result = _run(["cmd.exe", "/d", "/c", str(script), "--help"], env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "usage: loft-edit-launch" in result.stdout
    launched = [line.strip() for line in result.stderr.splitlines() if line.startswith("LAUNCHED:")]
    assert launched == [f"LAUNCHED:{expected}"], result.stderr
    if case == "legacy":
        assert "LOFT_AIRSPACE_PYTHON is deprecated" in result.stderr
    if case == "missing-override":
        assert "LOFT_EDIT_PYTHON=" in result.stderr and "ignoring it" in result.stderr
