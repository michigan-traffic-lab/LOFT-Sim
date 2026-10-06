"""Command-line paths the suite never ran in-process.

``loft-sim --help`` and the bare ``loft-sim`` (an implicit ``run``),
``loft-sim ui clear``, ``loft-sim validate --json`` and a batch with its XML
outputs left on (relocated into each ``run_NNN`` folder) are all documented in
doc/simulation/cli.md and doc/simulation/batch-replication.md. Every scenario
here is a few seconds long and every file it writes lands under ``tmp_path``.
"""

from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from loft import cli

ROOT = Path(__file__).resolve().parents[1]
NETWORK = ROOT / "example" / "scenarios" / "default" / "network" / "airspace_network_enriched.osm"
EMPTY_DEMAND = ROOT / "example" / "scenarios" / "default" / "config" / "demand_config_empty.xml"
# Two vertiports and two corridors. Each batch run loads its network again in a
# spawned worker, so the batch test uses this one to keep that work small.
SMALL_NETWORK = ROOT / "tests" / "data" / "cns_sites" / "airspace_network.osm"


def _write_config(
    directory: Path,
    *,
    duration: float = 2.0,
    demand: Path = EMPTY_DEMAND,
    network: Path = NETWORK,
    time_xml: str | None = None,
    output_xml: str = "",
) -> Path:
    time_xml = time_xml or (
        f'<time><begin value="0"/><step value="0.2"/><total_duration value="{duration}"/></time>'
    )
    config = directory / "simulation_config.xml"
    config.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<simulation_config>\n"
        "  <input>\n"
        f'    <network_file value="{Path(network).as_posix()}"/>\n'
        f'    <demand_file value="{Path(demand).as_posix()}"/>\n'
        "  </input>\n"
        '  <runtime><gui value="false"/><random_seed value="2002"/></runtime>\n'
        f"  {time_xml}\n"
        f"  {output_xml}\n"
        "</simulation_config>\n",
        encoding="utf-8",
    )
    return config


# ---------------------------------------------------------------------------
# Root parser and the implicit run
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_root_help_lists_every_command_and_exits_zero(flag, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main([flag])
    assert stopped.value.code == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: loft-sim")
    for command in sorted(cli.COMMANDS):
        assert command in out


def test_module_entry_point_help_exits_zero():
    # The console script is loft.cli:main; this is the same function run as a
    # real process, so the exit status a shell sees is checked too.
    result = subprocess.run(
        [sys.executable, "-m", "loft.cli", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "usage: loft-sim" in result.stdout


def test_bare_invocation_dispatches_to_run(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "_run_command", lambda argv, *, prog: calls.append((argv, prog)) or 0)

    assert cli.main([]) == 0
    assert cli.main(["-c", "scenario.xml", "--nogui"]) == 0
    # run_sim.py: every argument belongs to run, even a command name.
    assert cli.main(["validate"], prog="run_sim.py", default_command="run") == 0
    assert calls == [
        ([], "loft-sim"),
        (["-c", "scenario.xml", "--nogui"], "loft-sim"),
        (["validate"], "run_sim.py"),
    ]


def test_bare_invocation_runs_a_scenario_headless(tmp_path, capsys):
    config = _write_config(tmp_path, duration=2.0)
    assert cli.main(["-c", str(config), "--nogui", "--no-progress"]) == 0
    out = capsys.readouterr().out
    assert "Complete: [" in out and "100.0%" in out


# ---------------------------------------------------------------------------
# loft-sim ui clear
# ---------------------------------------------------------------------------

def test_ui_clear_removes_the_managed_installs_and_nothing_else(tmp_path, monkeypatch, capsys):
    from loft.telemetry import fetch, web_ui_pin

    packaged = tmp_path / "package" / "web_ui"
    cache_root = tmp_path / "cache"
    cached = cache_root / "web_ui" / web_ui_pin.WEB_UI_VERSION
    local_build = tmp_path / "ui" / "dist"
    for directory in (packaged, cached, local_build):
        directory.mkdir(parents=True)
        (directory / "index.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.setattr(fetch, "_packaged_dir", lambda: packaged)
    monkeypatch.setattr(fetch, "_user_cache_root", lambda: cache_root)
    # A developer's LOFT_UI_DIR build is not a managed install.
    monkeypatch.setenv(fetch.ENV_OVERRIDE, str(local_build))

    assert cli.main(["ui", "clear"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [f"removed {packaged}", f"removed {cached}"]
    assert not packaged.exists() and not cached.exists()
    assert (local_build / "index.html").is_file()

    assert cli.main(["ui", "clear"]) == 0
    assert capsys.readouterr().out.strip() == "nothing to remove"


def test_user_cache_root_follows_the_platform_convention(tmp_path, monkeypatch):
    from loft.telemetry import fetch

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    root = fetch._user_cache_root()
    if sys.platform == "win32":
        assert root == tmp_path / "local" / "loft-sim" / "cache"
    elif sys.platform == "darwin":
        assert root == Path.home() / "Library" / "Caches" / "loft-sim"
    else:
        assert root == tmp_path / "xdg" / "loft-sim"


# ---------------------------------------------------------------------------
# loft-sim validate --json
# ---------------------------------------------------------------------------

def test_validate_json_reports_a_valid_config(tmp_path, capsys):
    config = _write_config(tmp_path)
    assert cli.main(["validate", "-c", str(config), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert set(report) == {"ok", "path", "errors", "warnings"}
    assert report["ok"] is True
    assert report["errors"] == []
    assert Path(report["path"]) == config


@pytest.mark.parametrize(
    "time_xml, message",
    [
        pytest.param(
            '<time><begin value="10"/><end value="5"/></time>',
            "time.end must be greater than time.begin.",
            id="end-before-begin",
        ),
        pytest.param(
            '<time><begin value="0"/><total_duration value="0"/></time>',
            "time.total_duration must be greater than 0.0.",
            id="zero-duration",
        ),
        pytest.param(
            '<time><begin value="0"/><total_duration value="nan"/></time>',
            "time.total_duration must be finite.",
            id="nan-duration",
        ),
        pytest.param(
            '<time><begin value="soon"/><total_duration value="60"/></time>',
            "time.begin must be numeric.",
            id="text-begin",
        ),
        # Every absolute time is nonnegative. The bound used to be an exclusive
        # -1.0, so a start time of -0.5 s validated.
        pytest.param(
            '<time><begin value="-0.5"/><total_duration value="60"/></time>',
            "time.begin must be greater than or equal to 0.0.",
            id="negative-begin",
        ),
    ],
)
def test_validate_json_reports_an_invalid_time_window(tmp_path, capsys, time_xml, message):
    config = _write_config(tmp_path, time_xml=time_xml)
    assert cli.main(["validate", "-c", str(config), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    assert message in report["errors"]


def test_validate_rejects_an_empty_demand_file_and_the_missing_file_message_agrees(tmp_path, capsys):
    """``input.demand_file`` is required; "no scripted demand" is a document with no flows.

    The missing-file message used to advise leaving ``input.demand_file`` empty
    to run with no scripted demand, which ``validate`` rejects and a run cannot
    load. The advice it gives now has to work.
    """
    from loft.config.loader import load_demand_config

    config = _write_config(tmp_path)
    text = config.read_text(encoding="utf-8")
    config.write_text(
        text.replace(f'<demand_file value="{EMPTY_DEMAND.as_posix()}"/>', '<demand_file value=""/>'),
        encoding="utf-8",
    )
    assert cli.main(["validate", "-c", str(config), "--json"]) == 1
    assert "input.demand_file is required." in json.loads(capsys.readouterr().out)["errors"]

    with pytest.raises(FileNotFoundError) as missing:
        load_demand_config(str(tmp_path / "no_such_demand.xml"))
    message = str(missing.value)
    assert "leave input.demand_file empty" not in message
    assert "no <flow> rows" in message
    # ...and a document with no <flow> rows is a valid, empty demand.
    config = _write_config(tmp_path, demand=EMPTY_DEMAND)
    assert cli.main(["validate", "-c", str(config), "--json"]) == 0
    capsys.readouterr()


# ---------------------------------------------------------------------------
# A rejected configuration is a one-line error, not a traceback
# ---------------------------------------------------------------------------

def _config_with_a_retired_key(tmp_path: Path) -> Path:
    config = _write_config(tmp_path)
    text = config.read_text(encoding="utf-8")
    config.write_text(
        text.replace("<simulation_config>", '<simulation_config><network_file value="x.osm"/>', 1),
        encoding="utf-8",
    )
    return config


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(["run", "--nogui", "--no-progress"], id="run"),
        pytest.param(["dump-effective-config"], id="dump-effective-config"),
        pytest.param(["batch", "--batch-runs", "1", "--batch-workers", "1"], id="batch"),
    ],
)
def test_a_rejected_config_is_reported_in_one_line(tmp_path, capsys, command):
    config = _config_with_a_retired_key(tmp_path)
    argv = [command[0], "-c", str(config), *command[1:]]
    if command[0] == "batch":
        argv += ["--batch-output-dir", str(tmp_path / "batch")]
    assert cli.main(argv) == 1
    err = capsys.readouterr().err
    assert f"loft-sim {command[0]}: error: Retired simulation configuration key(s): network_file" in err
    assert "Traceback" not in err
    assert not (tmp_path / "batch").exists()


def test_a_rejection_while_the_session_starts_is_reported_in_one_line(tmp_path, capsys):
    """A <vType> typo is only seen when the session registers the vehicle types."""
    demand = tmp_path / "demand_config.xml"
    demand.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<demand_config><vTypes><vType vehicle_type="hybrid" mas="3"/></vTypes></demand_config>',
        encoding="utf-8",
    )
    config = _write_config(tmp_path, demand=demand)
    assert cli.main(["run", "-c", str(config), "--nogui", "--no-progress"]) == 1
    err = capsys.readouterr().err
    assert "loft-sim run: error: Vehicle type 'hybrid' carries the unrecognised attribute(s) mas" in err


def test_a_value_error_inside_the_step_loop_still_raises(tmp_path, monkeypatch):
    """Only configuration rejections are shortened; a defect mid-run keeps its traceback."""

    class FailingSession:
        time = 0.0
        time_step = 0.2
        total_duration = 2.0
        closed = False

        def step(self):
            raise ValueError("a defect inside the step loop")

        def close(self):
            FailingSession.closed = True

    monkeypatch.setattr(cli, "start_simulation_session", lambda **_: FailingSession())
    config = _write_config(tmp_path)
    with pytest.raises(ValueError, match="a defect inside the step loop"):
        cli.main(["run", "-c", str(config), "--nogui", "--no-progress"])
    assert FailingSession.closed


# ---------------------------------------------------------------------------
# LOFT_DEBUG=1 turns the one-line error back into the full traceback
# ---------------------------------------------------------------------------

_ONE_LINE_COMMANDS = [
    pytest.param(["run", "--nogui", "--no-progress"], id="run"),
    pytest.param(["dump-effective-config"], id="dump-effective-config"),
    pytest.param(["batch", "--batch-runs", "1", "--batch-workers", "1"], id="batch"),
]


def _argv(command: list[str], config: Path, tmp_path: Path) -> list[str]:
    argv = [command[0], "-c", str(config), *command[1:]]
    if command[0] == "batch":
        argv += ["--batch-output-dir", str(tmp_path / "batch")]
    return argv


@pytest.mark.parametrize("command", _ONE_LINE_COMMANDS)
def test_the_one_line_error_says_how_to_get_the_traceback(tmp_path, capsys, monkeypatch, command):
    monkeypatch.delenv(cli.DEBUG_ENV, raising=False)
    config = _config_with_a_retired_key(tmp_path)
    assert cli.main(_argv(command, config, tmp_path)) == 1
    err = capsys.readouterr().err
    errors = [line for line in err.splitlines() if ": error: " in line]
    assert len(errors) == 1
    assert errors[0].startswith(f"loft-sim {command[0]}: error: Retired simulation configuration key(s)")
    assert errors[0].endswith(" (set LOFT_DEBUG=1 for a traceback)")
    assert "Traceback" not in err


@pytest.mark.parametrize("command", _ONE_LINE_COMMANDS)
def test_loft_debug_reraises_a_rejected_config_with_its_traceback(tmp_path, capsys, monkeypatch, command):
    import traceback

    monkeypatch.setenv(cli.DEBUG_ENV, "1")
    config = _config_with_a_retired_key(tmp_path)
    with pytest.raises(ValueError, match=r"Retired simulation configuration key\(s\): network_file") as raised:
        cli.main(_argv(command, config, tmp_path))
    # The traceback reaches down to the loader that rejected the file.
    frames = traceback.extract_tb(raised.value.__traceback__)
    assert any(Path(frame.filename).name == "loader.py" for frame in frames)
    assert ": error: " not in capsys.readouterr().err
    assert not (tmp_path / "batch").exists()


def _session_that_fails_to_build(**_):
    raise ValueError("a defect while building the session")


def test_a_value_error_while_the_session_builds_points_at_loft_debug(tmp_path, capsys, monkeypatch):
    """The case the switch exists for: a defect that would read as a rejected input."""
    monkeypatch.delenv(cli.DEBUG_ENV, raising=False)
    monkeypatch.setattr(cli, "start_simulation_session", _session_that_fails_to_build)
    config = _write_config(tmp_path)
    assert cli.main(["run", "-c", str(config), "--nogui", "--no-progress"]) == 1
    err = capsys.readouterr().err
    assert (
        "loft-sim run: error: a defect while building the session"
        " (set LOFT_DEBUG=1 for a traceback)"
    ) in err
    assert "Traceback" not in err

    monkeypatch.setenv(cli.DEBUG_ENV, "1")
    with pytest.raises(ValueError, match="a defect while building the session") as raised:
        cli.main(["run", "-c", str(config), "--nogui", "--no-progress"])
    import traceback

    names = [frame.name for frame in traceback.extract_tb(raised.value.__traceback__)]
    assert "_session_that_fails_to_build" in names


def test_loft_debug_other_values_keep_the_one_line_error(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv(cli.DEBUG_ENV, "0")
    config = _config_with_a_retired_key(tmp_path)
    assert cli.main(["dump-effective-config", "-c", str(config)]) == 1
    assert "(set LOFT_DEBUG=1 for a traceback)" in capsys.readouterr().err


def test_loft_debug_reraises_a_missing_config_file(monkeypatch, capsys):
    monkeypatch.setenv(cli.DEBUG_ENV, "1")
    with pytest.raises(FileNotFoundError, match="no/such/simulation_config.xml"):
        cli.main(["dump-effective-config", "-c", "no/such/simulation_config.xml"])
    assert ": error: " not in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Batch replications with their XML outputs
# ---------------------------------------------------------------------------

#: The base config's output paths; batch must move every one of them.
OUTPUTS = {
    "summary_output": 'file="base_outputs/summary.xml" interval="1"',
    "fcd_output": 'file="base_outputs/fcd.xml" interval="1"',
    "tripinfo_output": 'file="base_outputs/tripinfo.xml"',
    "corridor_output": 'file="base_outputs/corridors.xml" interval="5"',
    "safety_metrics_output": 'file="base_outputs/safety_metrics.xml"',
}


def test_batch_relocates_every_xml_output_into_its_run_folder(tmp_path, capsys):
    demand = tmp_path / "demand_config.xml"
    demand.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<demand_config><flows>"
        '<flow flow_id="pair" origin="n0" destination="n1"'
        ' arrival_model="count" count="2" begin="0" end="1"/>'
        "</flows></demand_config>\n",
        encoding="utf-8",
    )
    output_xml = "<output>" + "".join(
        f"<{name} {attributes}/>" for name, attributes in OUTPUTS.items()
    ) + "</output>"
    config = _write_config(
        tmp_path, duration=10.0, demand=demand, network=SMALL_NETWORK, output_xml=output_xml
    )
    batch_dir = tmp_path / "batch"

    rc = cli.main(
        [
            "batch",
            "-c",
            str(config),
            "--batch-runs",
            "2",
            "--batch-workers",
            "1",
            "--batch-seed-base",
            "41",
            "--batch-output-dir",
            str(batch_dir),
        ]
    )
    assert rc == 0
    assert "runs: 2" in capsys.readouterr().out

    # Nothing is written where the base config points.
    assert not (tmp_path / "base_outputs").exists()
    summary = json.loads((batch_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["run_count"] == 2
    for index, seed in ((1, 41), (2, 42)):
        run_dir = batch_dir / f"run_{index:03d}"
        run_config = ET.parse(run_dir / "simulation_config.xml").getroot()
        for name in OUTPUTS:
            produced = run_dir / f"{name}.xml"
            assert produced.is_file(), produced
            ET.parse(produced)  # a complete document
            written = run_config.find(f"output/{name}").get("file")
            assert Path(written) == produced
        rows = ET.parse(run_dir / "fcd_output.xml").getroot()
        assert len(rows) > 0
        metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
        assert metrics["random_seed"] == seed
        assert Path(metrics["run_output_dir"]) == run_dir
        # Operational metrics are read back from this run's own outputs.
        assert metrics["avg_active_mean_speed"] > 0.0
        assert "separation_violation_events_below_10m" in metrics


def test_batch_output_root_defaults_under_the_repository_outputs(monkeypatch, tmp_path):
    from loft.runtime import batch

    monkeypatch.setattr(batch, "BASE_DIR", str(tmp_path))
    default = batch._batch_root(None, "anywhere/my_case.xml")
    assert default.parent == tmp_path / "outputs" / "batch"
    assert default.name.startswith("my_case_")
    assert batch._batch_root("studies/sweep", "x.xml") == tmp_path / "studies" / "sweep"
    absolute = tmp_path / "elsewhere"
    assert batch._batch_root(str(absolute), "x.xml") == absolute
