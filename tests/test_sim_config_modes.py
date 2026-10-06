"""Write Simulation Config, for every strategic layer the dialog offers.

The dialog (``SimConfigDialog``) offers six strategic layers; the CLI test in
test_cli_roundtrips.py writes only ``4d_volume``. Here every value the dialog's
combo box carries goes through ``write-sim-config``, and the result is handed to
the SIMULATOR's own config validator and strategy resolver: the editor writing a
file is only half the contract, the simulator accepting it with the values the
user chose is the other half.

The argument list is a hand-written copy of what ``WriteSimulationConfigAction``
sends when the dialog is accepted with its default values. The values are typed
here, not read from the Java side; the FLAGS are checked against
``WriteSimulationConfigAction.java``, so one added, dropped, renamed or moved
there fails here. The action sends four flags only for a non-default choice
(``--max-flights``, ``--fourd-batch``, ``--keep-holding-after-max-delay`` and
``--step``), so the default-valued list never carries them; they have cases of
their own.
"""

from __future__ import annotations

import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from loft_edit import contract  # noqa: F401 - binds `loft` to the pinned checkout first
from tests.conftest import REPO_ROOT, SAMPLE, run_cli

SIM_CONFIG_DIALOG = (REPO_ROOT / "plugin" / "src" / "main" / "java" / "org" / "loftsim" / "edit"
                     / "dialogs" / "SimConfigDialog.java")
WRITE_SIM_CONFIG_ACTION = (REPO_ROOT / "plugin" / "src" / "main" / "java" / "org" / "loftsim" / "edit"
                           / "menu" / "actions" / "WriteSimulationConfigAction.java")

#: The flags WriteSimulationConfigAction sends only for a non-default choice: a
#: flight cap typed in, batch rather than rolling 4D planning, holding a flight
#: past max_ground_delay rather than rejecting it, and a simulation step.
_CONDITIONAL_FLAGS = ("--max-flights", "--fourd-batch", "--keep-holding-after-max-delay", "--step")

#: The modes whose output list offers preflight_schedule (SimConfigDialog's
#: preflightOutputMode).
_PREFLIGHT_MODES = {"4d_volume", "4d_volume_opt", "element_centric_dcb_opt"}


def _dialog_modes() -> list[str]:
    source = SIM_CONFIG_DIALOG.read_text(encoding="utf-8")
    block = re.search(r"String\[\]\s+modeValues\s*=\s*\{(.*?)\};", source, re.S)
    assert block, "modeValues not found in SimConfigDialog.java"
    return re.findall(r'"([^"]+)"', block.group(1))


DIALOG_MODES = _dialog_modes()


def _dialog_argv(scenario: Path, mode: str, outputs: list[str]) -> list[str]:
    """What WriteSimulationConfigAction runs when the dialog is accepted with its defaults.

    Numbers are spelled the way Java's Double.toString spells them, which is
    what the plugin actually sends.
    """
    config = scenario / "config"
    return [
        "write-sim-config",
        "--output", str(config / "simulation_config.xml"),
        "--network", str(scenario / "network" / "airspace_network.osm"),
        "--demand", str(config / "demand_config.xml"),
        "--background-osm", str(scenario / "network" / "ann_arbor_north_campus.osm"),
        "--additional", str(config / "additional.xml"),
        "--output-dir", str(scenario / "export" / "sim_outputs"),
        "--mode", mode,
        "--planning-horizon", "3600.0",
        "--separation-time", "45.0",
        "--node-separation-time", "10.0",
        "--departure-search-step", "1.0",
        "--max-departure-delay", "900.0",
        "--fourd-replan-interval", "60.0",
        "--fourd-announce-lead", "300.0",
        "--fourd-commit-horizon", "0.0",
        "--fourd-optimize-iterations", "240",
        "--fourd-optimize-patience", "60",
        "--capacity-scope", "route_bottleneck",
        "--default-capacity-per-hour", "60.0",
        "--burst-window", "60.0",
        "--max-ground-delay", "600.0",
        "--dcb-capacity-per-hour", "auto",
        "--dcb-capacity-window", "300.0",
        "--dcb-horizon", "900.0",
        "--dcb-release-step", "1.0",
        "--dcb-metering-interval", "5.0",
        "--dcb-default-speed", "10.0",
        "--dcb-opt-smoothing-weight", "0.0",
        "--dcb-opt-spread-target", "0.0",
        "--dcb-opt-spread-tolerance", "240.0",
        "--total-duration", "3600.0",
        "--random-seed", "2002",
        "--outputs=" + ",".join(outputs),
        "--summary-interval", "60.0",
        "--fcd-interval", "1.0",
        "--corridor-interval", "60.0",
        "--safety-threshold", "10.0",
    ]


#: The dialog's defaults as the simulator should see them, per strategic model.
_EXPECTED_PARAMETERS = {
    "4d_volume": {"planning_horizon": 3600, "separation_time": 45, "node_separation_time": 10,
                  "departure_search_step": 1, "max_departure_delay": 900},
    "4d_volume_opt": {"planning_horizon": 3600, "separation_time": 45, "max_departure_delay": 900,
                      "fourd_rolling": "true", "fourd_replan_interval": 60, "fourd_announce_lead": 300,
                      "fourd_commit_horizon": 0, "fourd_optimize_iterations": 240,
                      "fourd_optimize_patience": 60},
    "capacity_limited_departure": {"capacity_scope": "route_bottleneck", "default_capacity_per_hour": 60,
                                   "burst_window": 60, "max_ground_delay": 600,
                                   "reject_after_max_delay": "true"},
    "element_centric_dcb": {"dcb_capacity_per_hour": "auto", "dcb_capacity_window": 300, "dcb_horizon": 900,
                            "dcb_release_step": 1, "dcb_metering_interval": 5, "dcb_default_speed": 10,
                            "max_departure_delay": 900},
    "element_centric_dcb_opt": {"dcb_capacity_per_hour": "auto", "dcb_horizon": 900,
                                "dcb_opt_smoothing_weight": 0, "dcb_opt_spread_target": 0,
                                "dcb_opt_spread_tolerance": 240, "fourd_optimize_iterations": 240,
                                "fourd_optimize_patience": 60},
}


def _same(actual, expected) -> bool:
    if isinstance(expected, str):
        return str(actual).strip().lower() == expected
    try:
        return float(actual) == float(expected)
    except (TypeError, ValueError):
        return False


def test_the_dialog_offers_the_strategic_layers_this_test_knows() -> None:
    assert DIALOG_MODES[0] == "none"
    assert set(DIALOG_MODES) - {"none"} == set(_EXPECTED_PARAMETERS), DIALOG_MODES


def _action_flags() -> list[str]:
    """Every flag WriteSimulationConfigAction adds to its argument list, in order."""
    source = WRITE_SIM_CONFIG_ACTION.read_text(encoding="utf-8")
    flags = re.findall(r'args\.add\("(--[a-z0-9-]+)', source)
    assert flags, "no args.add(\"--...\") call found in WriteSimulationConfigAction.java"
    return flags


def test_the_argument_list_here_is_the_one_the_action_builds(tmp_path: Path) -> None:
    action = _action_flags()
    assert set(_CONDITIONAL_FLAGS) <= set(action), action
    here = [arg.split("=", 1)[0] for arg in _dialog_argv(tmp_path, "4d_volume", ["tripinfo_output"])
            if arg.startswith("--")]
    assert here == [flag for flag in action if flag not in _CONDITIONAL_FLAGS]


@pytest.mark.parametrize("mode", DIALOG_MODES)
def test_every_dialog_mode_writes_a_config_the_simulator_accepts(tmp_path: Path, mode: str) -> None:
    from loft.config.loader import load_simulation_config, validate_simulation_config
    from loft.config.operation_strategy import resolve_operation_strategy_configs

    scenario = tmp_path / "sample_demo"
    shutil.copytree(SAMPLE, scenario)
    offered = ["summary_output", "fcd_output", "tripinfo_output"]
    if mode in _PREFLIGHT_MODES:
        offered.append("preflight_schedule")
    offered += ["corridor_output", "element_output", "safety_metrics_output"]

    result = run_cli(*_dialog_argv(scenario, mode, offered))
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    config = scenario / "config" / "simulation_config.xml"
    verdict = validate_simulation_config(str(config))
    assert verdict["ok"], verdict

    root = ET.parse(config).getroot()
    # The writer orders the sections its own way; what matters is that each one ticked is there.
    assert sorted(row.tag for row in root.findall("./output/*")) == sorted(offered)
    assert root.find("./time/total_duration").get("value") == "3600"
    assert root.find("./time/step") is None, "no step unless the user sets one"
    assert root.find("./runtime/random_seed").get("value") == "2002"

    strategic, _tactical, _contingency = resolve_operation_strategy_configs(
        load_simulation_config(str(config)), config_base_dir=str(config.parent))
    assert strategic["model"] == ("" if mode == "none" else mode)
    wrong = {key: (strategic.get(key), value)
             for key, value in _EXPECTED_PARAMETERS.get(mode, {}).items()
             if not _same(strategic.get(key), value)}
    assert not wrong, wrong


@pytest.mark.parametrize(("mode", "extra", "expected"), [
    ("4d_volume_opt", ["--max-flights", "25", "--fourd-batch", "--step", "0.5"],
     {"max_flights": 25, "fourd_rolling": "false"}),
    ("capacity_limited_departure", ["--keep-holding-after-max-delay"],
     {"reject_after_max_delay": "false"}),
])
def test_the_flags_sent_only_for_a_non_default_choice_reach_the_simulator(
        tmp_path: Path, mode: str, extra: list[str], expected: dict) -> None:
    from loft.config.loader import load_simulation_config, validate_simulation_config
    from loft.config.operation_strategy import resolve_operation_strategy_configs

    scenario = tmp_path / "sample_demo"
    shutil.copytree(SAMPLE, scenario)
    result = run_cli(*_dialog_argv(scenario, mode, ["tripinfo_output"]), *extra)
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]

    config = scenario / "config" / "simulation_config.xml"
    verdict = validate_simulation_config(str(config))
    assert verdict["ok"], verdict
    loaded = load_simulation_config(str(config))
    strategic, _tactical, _contingency = resolve_operation_strategy_configs(
        loaded, config_base_dir=str(config.parent))
    assert strategic["model"] == mode
    # The default-valued run above expects "true" for both switches, and a
    # flight cap is written only when one is typed in, so each value here is
    # one only its flag can produce.
    wrong = {key: (strategic.get(key), value)
             for key, value in expected.items()
             if not _same(strategic.get(key), value)}
    assert not wrong, wrong
    if "--step" in extra:
        assert loaded["time"]["step"] == 0.5
