"""`loft-sim ui build`: building ui/ from source with a fake npm (no Node.js, no network)."""

from __future__ import annotations

import json
import os
import stat
import sys
import textwrap
from pathlib import Path

import pytest

from loft import cli
from loft.telemetry import build, fetch, web_ui_pin

# Stands in for npm: logs each call, and `npm run build` writes a minimal dist/.
FAKE_NPM = textwrap.dedent(
    """
    import json, os, sys
    from pathlib import Path

    args = sys.argv[1:]
    with open(os.environ["FAKE_NPM_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps({"args": args, "cwd": os.getcwd()}) + "\\n")
    if os.environ.get("FAKE_NPM_FAIL") == " ".join(args):
        print("fake npm: failing on purpose", file=sys.stderr)
        sys.exit(3)
    if args == ["run", "build"]:
        dist = Path("dist")
        (dist / "assets").mkdir(parents=True, exist_ok=True)
        (dist / "index.html").write_text("<html>local build</html>", encoding="utf-8")
        (dist / "assets" / "index.js").write_text("//js", encoding="utf-8")
    """
)


@pytest.fixture
def fake_npm(tmp_path, monkeypatch):
    """Install a fake npm executable, point $NPM at it, and return its call log."""
    script = tmp_path / "fake_npm.py"
    script.write_text(FAKE_NPM, encoding="utf-8")
    if sys.platform == "win32":
        npm = tmp_path / "npm.cmd"
        npm.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        npm = tmp_path / "npm"
        npm.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        npm.chmod(npm.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "npm_calls.jsonl"
    monkeypatch.setenv(build.NPM_ENV, str(npm))
    monkeypatch.setenv("FAKE_NPM_LOG", str(log))
    monkeypatch.delenv("FAKE_NPM_FAIL", raising=False)
    monkeypatch.delenv(fetch.ENV_OVERRIDE, raising=False)

    def calls():
        if not log.is_file():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    return calls


@pytest.fixture
def ui_source(tmp_path):
    source = tmp_path / "checkout" / "ui"
    source.mkdir(parents=True)
    (source / "package.json").write_text(
        json.dumps({"name": "loft-sim-ui", "version": "1.2.3"}), encoding="utf-8"
    )
    return source


@pytest.fixture
def managed_dirs(tmp_path, monkeypatch):
    """Redirect the managed UI locations away from the real loft/web_ui and user cache."""
    packaged = tmp_path / "pkg" / "web_ui"
    monkeypatch.setattr(fetch, "_packaged_dir", lambda: packaged)
    monkeypatch.setattr(fetch, "_user_cache_root", lambda: tmp_path / "cache")

    def no_download(url):
        raise AssertionError(f"unexpected download of {url}")

    monkeypatch.setattr(fetch, "_http_get", no_download)
    return packaged


def test_build_runs_npm_ci_then_build_in_ui_and_reports_dist(fake_npm, ui_source):
    result = build.build_ui(ui_source)

    calls = fake_npm()
    assert [call["args"] for call in calls] == [["ci"], ["run", "build"]]
    assert all(Path(call["cwd"]).resolve() == ui_source.resolve() for call in calls)
    assert result.source == ui_source.resolve()
    assert result.dist == ui_source.resolve() / "dist"
    assert (result.dist / "index.html").is_file()
    assert result.version == "1.2.3"
    assert result.label.startswith("v1.2.3")


def test_skip_npm_ci_skips_npm_ci(fake_npm, ui_source):
    (ui_source / "node_modules").mkdir()

    build.build_ui(ui_source, install_dependencies=False)

    assert [call["args"] for call in fake_npm()] == [["run", "build"]]


def test_skip_npm_ci_without_node_modules_is_refused(fake_npm, ui_source):
    with pytest.raises(build.UIBuildError, match="--skip-npm-ci"):
        build.build_ui(ui_source, install_dependencies=False)
    assert fake_npm() == []


def test_failing_npm_step_stops_the_build(fake_npm, ui_source, monkeypatch):
    monkeypatch.setenv("FAKE_NPM_FAIL", "ci")

    with pytest.raises(build.UIBuildError, match=r"`npm ci` failed .*exit code 3"):
        build.build_ui(ui_source)
    assert [call["args"] for call in fake_npm()] == [["ci"]]
    assert not (ui_source / "dist").exists()


def test_missing_npm_is_actionable(monkeypatch, tmp_path):
    monkeypatch.delenv(build.NPM_ENV, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))

    with pytest.raises(build.UIBuildError, match="Node.js") as excinfo:
        build.find_npm()
    assert build.NPM_ENV in str(excinfo.value)


def test_npm_override_must_exist(monkeypatch, tmp_path):
    monkeypatch.setenv(build.NPM_ENV, str(tmp_path / "no-such-npm"))

    with pytest.raises(build.UIBuildError, match="not an npm executable"):
        build.find_npm()


def test_installed_package_without_ui_folder_points_at_a_source_checkout(monkeypatch, tmp_path):
    # A wheel install has no ui/ next to the loft package.
    monkeypatch.setattr(build, "default_source_dir", lambda: tmp_path / "site-packages" / "ui")

    with pytest.raises(build.UIBuildError) as excinfo:
        build.find_ui_source()
    message = str(excinfo.value)
    assert "source checkout" in message
    assert "--source" in message
    assert "loft-sim ui fetch" in message


def test_source_must_be_the_web_ui_package(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "package.json").write_text(json.dumps({"name": "something-else"}), encoding="utf-8")

    with pytest.raises(build.UIBuildError, match="not the LOFT-Sim web UI source folder"):
        build.find_ui_source(other)


def test_this_checkout_builds_its_own_ui_folder():
    checkout = Path(__file__).resolve().parents[1]
    if Path(build.__file__).resolve().parents[2] != checkout:
        pytest.skip("loft is not imported from this checkout (non-editable install)")

    assert build.find_ui_source() == (checkout / "ui").resolve()


def test_cli_build_reports_the_dist_folder_and_loft_ui_dir(fake_npm, ui_source, capsys):
    rc = cli.main(["ui", "build", "--source", str(ui_source)], prog="loft-sim")

    out = capsys.readouterr().out
    assert rc == 0
    assert str(ui_source.resolve() / "dist") in out
    assert fetch.ENV_OVERRIDE in out
    assert "--install" in out


def test_cli_skip_npm_ci_runs_only_the_build(fake_npm, ui_source):
    (ui_source / "node_modules").mkdir()

    rc = cli.main(["ui", "build", "--source", str(ui_source), "--skip-npm-ci"], prog="loft-sim")

    assert rc == 0
    assert [call["args"] for call in fake_npm()] == [["run", "build"]]


def test_cli_no_install_is_not_an_option(fake_npm, ui_source, capsys):
    # The old name read as the opposite of --install; it must not linger as an alias.
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["ui", "build", "--source", str(ui_source), "--no-install"], prog="loft-sim")
    assert excinfo.value.code == 2
    assert fake_npm() == []


def test_cli_build_failure_exits_nonzero(fake_npm, ui_source, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_NPM_FAIL", "run build")

    rc = cli.main(["ui", "build", "--source", str(ui_source)], prog="loft-sim")

    assert rc == 1
    assert "`npm run build` failed" in capsys.readouterr().err


def test_cli_build_install_stands_in_for_the_pin_until_fetch(
    fake_npm, ui_source, managed_dirs, capsys
):
    rc = cli.main(["ui", "build", "--source", str(ui_source), "--install"], prog="loft-sim")

    assert rc == 0
    assert (managed_dirs / "index.html").read_text(encoding="utf-8") == "<html>local build</html>"
    marker = fetch._installed_version(managed_dirs)
    assert marker != web_ui_pin.WEB_UI_VERSION
    assert fetch.parse_source_build_marker(marker)[0] == web_ui_pin.WEB_UI_VERSION
    # `loft-sim run` serves the local build without downloading anything.
    assert fetch.resolve_web_ui_dir(verbose=False) == managed_dirs

    capsys.readouterr()
    assert cli.main(["ui", "status"], prog="loft-sim") == 0
    status = capsys.readouterr().out
    assert f"pinned version: {web_ui_pin.WEB_UI_VERSION}" in status
    assert "local build v1.2.3" in status
    assert str(managed_dirs) in status


def test_the_viewer_page_is_titled_after_the_product():
    """The browser tab of `loft-sim run` reads LOFT-Sim, not the pre-release name.

    The page shipped as "UAM Simulator". Checked on the source in ``ui/``, which is
    what the next ``ui-v*`` release builds; the pinned release keeps its own title
    until the pin moves.
    """
    import re

    index = Path(__file__).resolve().parents[1] / "ui" / "index.html"
    titles = re.findall(r"<title>(.*?)</title>", index.read_text(encoding="utf-8"))
    assert titles == ["LOFT-Sim Viewer"]
