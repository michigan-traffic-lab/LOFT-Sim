"""Session-level ACI behaviour: start-up inputs, resolved configuration, clock.

Each test pins one defect found by running the tutorials and the ACI
reference against the simulator:

* a mistyped ``config_file`` silently ran the built-in default scenario;
* ``getResolvedConfiguration()`` reported the file's step/horizon/seed even
  when ``aci.start()`` keyword overrides changed them;
* the accumulated clock ended a few 1e-12 s short of the end time, so one
  more full policy/ledger/vehicle cycle ran with a ~1e-11 s step;
* the headless progress bar printed the same percentage twice in a row.
"""

from __future__ import annotations

import io
import os
from contextlib import redirect_stdout
from types import SimpleNamespace

import pytest

from loft.runtime.runner import SimulationProgressReporter, SimulationSession

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG = os.path.join(
    REPO_ROOT, "example", "scenarios", "default", "config", "simulation_config.xml"
)
EMPTY_DEMAND = os.path.join(
    REPO_ROOT, "example", "scenarios", "default", "config", "demand_config_empty.xml"
)


def test_aci_start_rejects_a_mistyped_config_path():
    from loft import aci

    typo = DEFAULT_CONFIG.replace(
        os.sep + "default" + os.sep, os.sep + "defualt" + os.sep
    )
    assert not os.path.exists(typo)
    try:
        with pytest.raises(FileNotFoundError, match="simulation config"):
            aci.start(config_file=typo, gui=False)
        # Nothing was started.
        with pytest.raises(aci.ACIException, match="not started"):
            aci.simulation.getTime()
    finally:
        aci.close()


def test_load_simulation_config_rejects_an_explicit_missing_path(tmp_path):
    from loft.config.loader import load_simulation_config, validate_simulation_config

    missing = tmp_path / "nowhere" / "simulation_config.xml"
    with pytest.raises(FileNotFoundError):
        load_simulation_config(str(missing))
    report = validate_simulation_config(str(missing))
    assert report["ok"] is False
    assert any("Missing simulation config file" in error for error in report["errors"])


def test_resolved_configuration_reports_start_keyword_overrides():
    from loft import aci

    aci.start(
        config_file=DEFAULT_CONFIG,
        gui=False,
        time_step=0.5,
        begin_time=10.0,
        total_duration=100.0,
        random_seed=7,
        demand_file=EMPTY_DEMAND,
    )
    try:
        resolved = aci.simulation.getResolvedConfiguration()
        snapshot = aci.simulation.getSnapshot()
        assert aci.simulation.getDeltaT() == pytest.approx(0.5)
        assert resolved["time"]["step"] == pytest.approx(0.5)
        assert resolved["time"]["begin"] == pytest.approx(10.0)
        assert resolved["time"]["end"] == pytest.approx(110.0)
        assert resolved["time"]["total_duration"] == pytest.approx(100.0)
        assert resolved["runtime"]["random_seed"] == 7
        assert resolved["runtime"]["gui"] is False
        assert os.path.samefile(resolved["input"]["demand_file"], EMPTY_DEMAND)
        assert resolved["session_overrides"]["time_step"] == 0.5
        assert resolved["session_overrides"]["random_seed"] == 7
        # Only the keywords the caller passed are listed: the demand file was
        # given (and is recorded resolved), the network file was not.
        assert set(resolved["session_overrides"]) == {
            "time_step",
            "begin_time",
            "total_duration",
            "random_seed",
            "demand_file",
        }
        assert os.path.samefile(resolved["session_overrides"]["demand_file"], EMPTY_DEMAND)
        # The snapshot carries the same resolved configuration.
        assert snapshot["resolved_configuration"]["time"]["step"] == pytest.approx(0.5)
        assert snapshot["begin_time"] == pytest.approx(10.0)
        assert snapshot["end_time"] == pytest.approx(110.0)
    finally:
        aci.close()


def test_session_overrides_are_empty_when_start_is_given_only_a_config():
    """Input files read from the config are not keyword overrides.

    ``aci.start`` used to resolve both input files from the config and pass them
    on, so every session listed ``network_file`` and ``demand_file`` under
    ``session_overrides`` although the caller named neither.
    """
    from loft import aci

    aci.start(config_file=DEFAULT_CONFIG, gui=False, total_duration=1.0)
    try:
        resolved = aci.simulation.getResolvedConfiguration()
        assert resolved["session_overrides"] == {"total_duration": 1.0}
    finally:
        aci.close()


def test_session_snaps_an_accumulated_clock_without_another_cycle():
    calls = []
    fake_sim = SimpleNamespace(time=300.0 - 8.5e-12, step=lambda dt: calls.append(dt))
    session = SimulationSession(
        config_path=None,
        config={},
        network=None,
        buildings=None,
        map_bounds=None,
        sim=fake_sim,
        time_step=0.2,
        total_duration=300.0,
    )
    session.step()
    assert calls == []
    assert session.time == 300.0


def test_simulation_clock_lands_exactly_on_the_end_time():
    from loft.config.operation_strategy import resolve_operation_strategy_configs
    from loft.core.infrastructure import Corridor, Node, NodeType
    from loft.core.network import AirspaceNetwork
    from loft.runtime.simulation import AirspaceSimulation

    network = AirspaceNetwork()
    a = Node("A", 0.0, 0.0, NodeType.VERTIPORT, z=0.0, pad_count=1)
    b = Node("B", 500.0, 0.0, NodeType.VERTIPORT, z=0.0, pad_count=1)
    for node in (a, b):
        network._register_node(node)
    network._register_corridor(
        Corridor(
            "C",
            a,
            b,
            waypoints=[(0.0, 0.0, 0.0), (250.0, 0.0, 50.0), (500.0, 0.0, 0.0)],
            speed_mps=10.0,
        )
    )
    network.compute_airspace_zones()
    strategic, tactical, contingency = resolve_operation_strategy_configs(
        {"input": {"operation_strategy_file": ""}}
    )
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg=strategic,
        tactical_cfg=tactical,
        contingency_cfg=contingency,
        total_duration_s=300.0,
    )
    try:
        for _ in range(1500):
            sim.step(0.2)
        assert sim.time == 300.0
        steps = sim._step_index
        sim.step(0.2)  # at the end: no further cycle
        assert sim._step_index == steps
        assert sim.get_min_expected_number() == 0
    finally:
        sim.close()


def test_progress_bar_prints_each_percentage_once():
    reporter = SimulationProgressReporter(
        total_duration=3600.0,
        interval_s=100.0,
        interval_steps=1000,
        begin_time=0.0,
    )
    output = io.StringIO()
    with redirect_stdout(output):
        reporter.start(current_time=0.0, delta_t=0.2)
        time_s = 0.0
        for _ in range(18000):
            time_s += 0.2
            reporter.step(time_s)
        reporter.finish(current_time=3600.0, completed=True)
    lines = output.getvalue().splitlines()
    progress = [line for line in lines if line.startswith("Progress")]
    # No line is printed twice in a row: the 100 s time trigger and the
    # 1000-step trigger used to fire on adjacent steps at every 200 s mark.
    assert all(a != b for a, b in zip(progress, progress[1:])), progress
    # One line per 100 s mark (36, the last at 3600 s), plus the start line.
    assert len(progress) == 37
    # The bar no longer opens with a literal "0%" label.
    assert progress[0] == "Progress: [" + "-" * 36 + "]   0.0%"
    assert lines[-1] == "Complete: [" + "#" * 36 + "] 100.0%"
