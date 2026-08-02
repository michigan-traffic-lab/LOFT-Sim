import json
import inspect
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from loft.config.loader import (
    get_od_demand_streams,
    load_demand_config,
    load_simulation_config,
    save_xml,
    validate_simulation_config,
)
from loft.core.arrival import due_arrival_times, generate_arrival_times
from loft.integration.aci_api import aci as aci_api
from loft.runtime.runner import start_simulation_session
from loft.runtime.simulation import AirspaceSimulation


ROOT = Path(__file__).resolve().parents[1]
SMOKE_CONFIG = "example/cases/config_aci_smoke.xml"


def run_cli(*args, timeout=90):
    return subprocess.run(
        [sys.executable, "-m", "loft.cli", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def test_validate_default_config():
    result = run_cli("validate", "-c", "example/scenarios/default/config/simulation_config.xml")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Validation OK" in result.stdout


LEGACY_SIMULATION_ALIAS_KEYS = {
    "network_file",
    "demand_file",
    "additional_file",
    "gui",
    "random_seed",
    "time_step",
    "total_duration",
    "drone_speed",
    "vehicle_type",
    "waiting_speed_threshold",
    "climb_rate_threshold",
    "safe_headway_dist",
    "stop_distance",
    "stop_line_offset",
    "queue_capture_distance",
    "protected_exit_distance",
    "protected_zone_timeout",
    "node_occupancy_time",
    "queue_gap",
    "estimation_update_rate",
    "guidance_update_rate",
    "dynamics_update_rate",
    "env_mean_wind_x",
    "env_mean_wind_y",
    "env_vicinity_radius",
    "uncertainty_enabled",
    "nav_pos_error_std",
    "nav_vel_error_std",
    "nav_alt_error_std",
    "ctrl_speed_noise_std",
    "ctrl_vertical_speed_noise_std",
    "comm_latency_mean",
    "comm_latency_std",
    "comm_packet_loss_prob",
    "comm_update_rate",
    "vis_cat",
}


def test_simulation_loader_returns_only_canonical_nested_config():
    config_path = ROOT / "example/scenarios/default/config/simulation_config.xml"
    cfg = load_simulation_config(str(config_path))

    assert not LEGACY_SIMULATION_ALIAS_KEYS.intersection(cfg)
    assert "include_legacy_aliases" not in inspect.signature(load_simulation_config).parameters
    assert cfg["input"]["network_file"] == "../network/airspace_network_enriched.osm"
    assert cfg["runtime"]["random_seed"] == 2002
    assert cfg["time"]["step_s"] == pytest.approx(0.2)
    assert cfg["vehicle"]["cruise_speed_mps"] == pytest.approx(17.0)
    assert cfg["separation"]["safe_headway_m"] == pytest.approx(90.0)


def test_demand_loader_returns_only_canonical_nested_config():
    cfg = load_demand_config(
        str(ROOT / "example/scenarios/default/config/demand_config.xml")
    )

    assert "include_legacy_aliases" not in inspect.signature(load_demand_config).parameters
    assert {
        "arrival_rate_per_sec",
        "od_arrival_rates",
        "od_demand_streams",
        "route_demand_streams",
    }.isdisjoint(cfg)
    assert "traffic" in cfg


@pytest.mark.parametrize(
    "body, retired_key",
    [
        ("<time_step>0.2</time_step>", "time_step"),
        (
            "<guidance><vertiport_interface_speed_mps>9</vertiport_interface_speed_mps></guidance>",
            "guidance.vertiport_interface_speed_mps",
        ),
        (
            "<separation><vertiport_control_radius_m>50</vertiport_control_radius_m></separation>",
            "separation.vertiport_control_radius_m",
        ),
        (
            "<vehicle><waiting_speed_threshold_mps>0.1</waiting_speed_threshold_mps></vehicle>",
            "vehicle.waiting_speed_threshold_mps",
        ),
    ],
)
def test_retired_simulation_config_names_fail_loudly(tmp_path, body, retired_key):
    path = tmp_path / "retired.xml"
    path.write_text(
        f"<?xml version='1.0'?><simulation_config>{body}</simulation_config>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=retired_key.replace(".", r"\.")):
        load_simulation_config(str(path))


def test_unknown_nested_simulation_config_key_fails_loudly(tmp_path):
    path = tmp_path / "unknown.xml"
    path.write_text(
        "<?xml version='1.0'?><simulation_config>"
        "<vehicle><cruize_speed_mps>17</cruize_speed_mps></vehicle>"
        "</simulation_config>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=r"vehicle\.cruize_speed_mps"):
        load_simulation_config(str(path))


@pytest.mark.parametrize(
    "section,key,value,error_key",
    [
        ("vehicle", "climb_rate_threshold_mps", 0.0, "vehicle.climb_rate_threshold_mps"),
        ("vehicle", "flight_mode_hysteresis_mps", -0.1, "vehicle.flight_mode_hysteresis_mps"),
        ("vehicle", "flight_mode_hysteresis_mps", 0.5, "vehicle.flight_mode_hysteresis_mps"),
        ("vehicle", "flight_mode_hysteresis_mps", 0.6, "vehicle.flight_mode_hysteresis_mps"),
        ("vehicle", "planned_vertical_slope_threshold", -0.1, "vehicle.planned_vertical_slope_threshold"),
        ("separation", "vertiport_terminal_distance_m", -1.0, "separation.vertiport_terminal_distance_m"),
        ("separation", "vertiport_terminal_time_s", float("nan"), "separation.vertiport_terminal_time_s"),
        ("separation", "vertiport_clearance_altitude_m", float("inf"), "separation.vertiport_clearance_altitude_m"),
        (
            "guidance",
            "vertiport_interface_override_speed_mps",
            0.0,
            "guidance.vertiport_interface_override_speed_mps",
        ),
    ],
)
def test_vertical_and_terminal_parameters_have_finite_ranges(
    tmp_path, section, key, value, error_key
):
    cfg = load_simulation_config(
        str(ROOT / "example/scenarios/default/config/simulation_config.xml")
    )
    cfg["input"].update(
        {
            "network_file": str(
                ROOT / "example/scenarios/default/network/airspace_network_enriched.osm"
            ),
            "demand_file": str(
                ROOT / "example/scenarios/default/config/demand_config.xml"
            ),
            "background_osm_file": "",
            "additional_file": "",
            "operation_strategy_file": "",
        }
    )
    cfg["vehicle"]["profile_file"] = ""
    cfg[section][key] = value
    path = tmp_path / "invalid_parameter.xml"
    save_xml(str(path), cfg, root_tag="simulation_config")

    result = validate_simulation_config(str(path))

    assert not result["ok"]
    assert any(error_key in error for error in result["errors"])


def test_dump_effective_config_uses_canonical_nested_schema():
    result = run_cli("dump-effective-config", "-c", "example/scenarios/default/config/simulation_config.xml")
    assert result.returncode == 0, result.stderr
    cfg = json.loads(result.stdout)
    assert cfg["input"]["network_file"].endswith("airspace_network_enriched.osm")
    assert cfg["input"]["background_osm_file"].endswith("ann_arbor_north_campus.osm")
    assert cfg["vehicle"]["type"] == "hybrid"
    assert not LEGACY_SIMULATION_ALIAS_KEYS.intersection(cfg)


def test_headless_config_only_run_completes():
    result = run_cli("run", "-c", SMOKE_CONFIG, "--nogui", "--no-progress")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Complete" in result.stdout


class _FakeSimWithNetwork:
    def __init__(self):
        self.network = object()


class _FakeUISession:
    def __init__(self):
        self.time = 0.0
        self.time_step = 0.2
        self.total_duration = 0.4
        self.sim = _FakeSimWithNetwork()
        self.closed = False

    def step(self):
        self.time = min(self.total_duration, self.time + self.time_step)

    def close(self):
        self.closed = True


def test_vispy_entry_uses_canonical_config(monkeypatch):
    import loft.cli as cli

    observed = {}
    session = _FakeUISession()

    def fake_start_simulation_session(**kwargs):
        observed.update(kwargs)
        return session

    monkeypatch.setattr(cli, "start_simulation_session", fake_start_simulation_session)

    result = cli.main(
        ["run", "-c", SMOKE_CONFIG, "--visualization", "vispy"],
        prog="loft-sim",
    )

    assert result == 0
    assert observed == {
        "config_file": SMOKE_CONFIG,
        "visualization_backend": "vispy",
    }
    assert session.closed


def test_web_ui_entry_uses_canonical_config(monkeypatch, tmp_path):
    import loft.cli as cli
    from loft.telemetry import fetch

    observed = {}
    session = _FakeUISession()

    def fake_start_simulation_session(**kwargs):
        observed["session"] = kwargs
        return session

    class FakeWebRuntime:
        def start(self):
            observed["started"] = True

        def run_until_complete(self, *, total_duration, get_time, get_delta_t, step, get_sim):
            observed["total_duration"] = total_duration
            observed["delta_t"] = get_delta_t()
            observed["sim"] = get_sim()
            while get_time() < total_duration:
                step()

        def stop(self):
            observed["stopped"] = True

    def fake_from_args(args, **kwargs):
        observed["web_runtime"] = kwargs
        return FakeWebRuntime()

    monkeypatch.setattr(cli, "start_simulation_session", fake_start_simulation_session)
    monkeypatch.setattr(cli.WebUIRuntime, "from_args", fake_from_args)
    monkeypatch.setattr(fetch, "resolve_web_ui_dir", lambda: tmp_path)

    result = cli.main(
        ["run", "-c", SMOKE_CONFIG, "--visualization", "web"],
        prog="loft-sim",
    )

    assert result == 0
    assert observed["session"] == {
        "config_file": SMOKE_CONFIG,
        "visualization_backend": "none",
    }
    # The webui is fed the session's own network object — the single source of
    # the served corridor geometry — never a file path to re-load.
    assert observed["web_runtime"]["network"] is session.sim.network
    assert observed["started"] and observed["stopped"]
    assert observed["delta_t"] == pytest.approx(0.2)
    assert observed["sim"] is session.sim
    assert session.closed


def test_config_relative_paths_validate_and_run(tmp_path):
    scenario_dir = tmp_path / "scenario"
    config_dir = scenario_dir / "config"
    network_dir = scenario_dir / "network"
    config_dir.mkdir(parents=True)
    network_dir.mkdir()
    config_file = config_dir / "simulation_config.xml"

    shutil.copy2(
        ROOT / "example/scenarios/default/network/airspace_network_enriched.osm",
        network_dir / "airspace_network_enriched.osm",
    )
    shutil.copy2(
        ROOT / "example/scenarios/default/config/demand_config.xml",
        config_dir / "demand_config.xml",
    )
    shutil.copy2(
        ROOT / "example/scenarios/default/network/airspace_network_enriched.osm",
        network_dir / "background.osm",
    )

    config_file.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<simulation_config>
  <input>
    <network_file>../network/airspace_network_enriched.osm</network_file>
    <demand_file>demand_config.xml</demand_file>
    <background_osm_file>../network/background.osm</background_osm_file>
    <additional_file></additional_file>
  </input>
  <runtime>
    <gui>false</gui>
    <random_seed>2002</random_seed>
    <randomize_seed>false</randomize_seed>
  </runtime>
  <time>
    <begin_s>0</begin_s>
    <total_duration_s>2</total_duration_s>
  </time>
  <output>
    <summary>
      <path>../outputs/summary.xml</path>
      <interval_s>1</interval_s>
    </summary>
  </output>
</simulation_config>
""",
        encoding="utf-8",
    )

    validate_result = run_cli("validate", "-c", str(config_file))
    assert validate_result.returncode == 0, validate_result.stdout + validate_result.stderr
    assert "Validation OK" in validate_result.stdout

    run_result = run_cli("run", "-c", str(config_file), "--nogui", "--no-progress")
    assert run_result.returncode == 0, run_result.stdout + run_result.stderr
    assert "Complete" in run_result.stdout
    assert (scenario_dir / "outputs" / "summary.xml").exists()


def test_aci_accepts_long_config_flag():
    code = (
        "import aci; "
        f"aci.start(['loft', '--config', '{SMOKE_CONFIG}', '--nogui']); "
        "aci.simulationStep(); "
        "assert aci.simulation.getTime() > 0.0; "
        "aci.close()"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_legacy_policy_hook_interfaces_are_not_exposed():
    import aci

    assert not hasattr(aci, "addHook")
    assert not hasattr(aci, "loadPolicy")
    assert not hasattr(aci_api, "addHook")
    assert not hasattr(aci_api, "loadPolicy")
    for legacy_domain in ("demand", "drone", "network", "node", "metrics", "model"):
        assert not hasattr(aci, legacy_domain)
    for generic_entry_point in ("applyAction", "getSnapshot", "getModelConfig"):
        assert not hasattr(aci, generic_entry_point)
    assert not hasattr(AirspaceSimulation, "apply_action")
    assert not hasattr(AirspaceSimulation, "apply_actions")
    assert "hooks" not in inspect.signature(AirspaceSimulation).parameters
    session_parameters = inspect.signature(start_simulation_session).parameters
    assert "hooks" not in session_parameters
    assert "policy_file" not in session_parameters

    result = run_cli("run", "--policy", "removed.py")
    assert result.returncode == 2
    assert "unrecognized arguments: --policy" in result.stderr


def test_aci_uses_semantic_network_ids():
    code = (
        "import aci; from loft.core.osm_schema import is_legacy_raw_derived_semantic_id; "
        f"aci.start(['loft', '--config', '{SMOKE_CONFIG}', '--nogui']); "
        "corridor_ids = aci.corridor.getIDList(); "
        "assert corridor_ids and all(not is_legacy_raw_derived_semantic_id(cid) for cid in corridor_ids); "
        "cid = corridor_ids[0]; "
        "row = aci.corridor.getSnapshot(cid); "
        "assert row['id'] == cid and 'object_id' not in row; "
        "assert 'M-Air' in aci.vertiport.getIDList(); "
        "request = aci.request.submit('M-Air', 'Michigan Medicine', vehicle_type='hybrid'); "
        "request_id = request['request_id']; "
        "assert request_id in aci.request.getIDList(); "
        "aci.request.confirm(request_id); "
        "aci.simulationStep(); "
        "aci.simulationStep(); "
        "snapshot = aci.simulation.getSnapshot(); "
        "assert snapshot['vehicles']; "
        "assert not is_legacy_raw_derived_semantic_id(snapshot['vehicles'][0]['current_corridor_id']); "
        "aci.close()"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_aci_typed_runtime_overrides_have_effective_state_and_clear_semantics():
    code = (
        "import aci; "
        f"aci.start(['loft', '--config', '{SMOKE_CONFIG}', '--nogui']); "
        "request = aci.request.submit('M-Air', 'Michigan Medicine', vehicle_type='hybrid'); "
        "aci.request.confirm(request['request_id']); "
        "aci.simulationStep(); aci.simulationStep(); "
        "vehicle_id = aci.vehicle.getIDList()[0]; "
        "corridor_id = aci.corridor.getIDList()[0]; "
        "junction_id = aci.junction.getIDList()[0]; "
        "vertiport_id = aci.vertiport.getIDList()[0]; "
        "aci.vehicle.hold(vehicle_id, reason='test'); "
        "assert aci.vehicle.getHold(vehicle_id)['active']; "
        "aci.vehicle.resume(vehicle_id); "
        "aci.vehicle.setTargetSpeed(vehicle_id, 3.0); "
        "assert aci.vehicle.getTargetSpeed(vehicle_id) == 3.0; "
        "aci.vehicle.clearTargetSpeed(vehicle_id); "
        "aci.corridor.setSpeedRestriction(corridor_id, 6.0); "
        "assert aci.corridor.getSpeedLimit(corridor_id) == 6.0; "
        "aci.corridor.clearSpeedRestriction(corridor_id); "
        "aci.corridor.setCapacity(corridor_id, 123.0); "
        "assert aci.corridor.getCapacity(corridor_id) == 123.0; "
        "aci.corridor.clearCapacity(corridor_id); "
        "aci.corridor.setTacticalRule(corridor_id, 'constant_speed'); "
        "assert aci.corridor.getTacticalRule(corridor_id) == 'constant_speed'; "
        "aci.corridor.clearTacticalRule(corridor_id); "
        "aci.corridor.close(corridor_id, duration_s=1.0, reason='test'); "
        "assert aci.corridor.getClosure(corridor_id)['closed']; "
        "aci.corridor.open(corridor_id); "
        "assert not aci.corridor.getClosure(corridor_id)['closed']; "
        "aci.corridor.clearClosureOverride(corridor_id); "
        "aci.junction.setTacticalRule(junction_id, 'uncontrolled'); "
        "assert aci.junction.getTacticalRule(junction_id) == 'uncontrolled'; "
        "aci.junction.clearTacticalRule(junction_id); "
        "aci.vertiport.setPadCapacity(vertiport_id, 4); "
        "assert aci.vertiport.getPadCapacity(vertiport_id) == 4; "
        "aci.vertiport.clearPadCapacity(vertiport_id); "
        "aci.vertiport.setTacticalRule(vertiport_id, 'constant_speed'); "
        "assert aci.vertiport.getTacticalRule(vertiport_id) == 'constant_speed'; "
        "aci.vertiport.clearTacticalRule(vertiport_id); "
        "aci.environment.setOverride(mean_wind_x_mps=2.5); "
        "assert aci.environment.getSnapshot()['mean_wind_x_mps'] == 2.5; "
        "aci.environment.clearOverride('mean_wind_x_mps'); "
        "assert aci.environment.getSnapshot()['control_source'] != 'aci'; "
        "aci.close()"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_aci_request_override_precedes_default_release():
    code = (
        "import aci; "
        f"aci.start(['loft', '--config', '{SMOKE_CONFIG}', '--nogui']); "
        "submitted = aci.request.submit('M-Air', 'Michigan Medicine', vehicle_type='hybrid'); "
        "request_id = submitted['request_id']; "
        "assert request_id in aci.request.getPendingIDList(); "
        "assert aci.vehicle.getCount() == 0; "
        "aci.request.hold(request_id, reason='review'); "
        "aci.simulationStep(); "
        "assert aci.vehicle.getCount() == 0; "
        "assert aci.request.getState(request_id) == 'HELD'; "
        "assert aci.request.getDecisionOverride(request_id)['action'] == 'hold'; "
        "aci.request.clearDecisionOverride(request_id); "
        "aci.simulationStep(); "
        "assert aci.vehicle.getCount() == 1; "
        "assert aci.vehicle.getRequestID(aci.vehicle.getIDList()[0]) == request_id; "
        "assert aci.request.getEffectiveDecision(request_id)['source'] == 'internal:none'; "
        "aci.close()"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_arrival_generator_supports_uniform_and_number_models():
    uniform = {
        "arrival_model": "uniform",
        "vehs_per_hour": 3600,
        "arrival_rate_per_sec": 1.0,
        "begin_s": 0,
        "end_s": 3,
    }
    assert generate_arrival_times(uniform, 3) == [0.0, 1.0, 2.0]

    fixed_number = {
        "arrival_model": "number",
        "number": 3,
        "begin_s": 0,
        "end_s": 60,
    }
    assert generate_arrival_times(fixed_number, 60) == [0.0, 20.0, 40.0]


def test_due_arrivals_preserve_exact_event_times():
    state = {"times": [0.0, 0.13, 0.2, 0.29, 0.4, 0.41], "index": 0}
    assert due_arrival_times(state, 0.0, 0.2) == [0.0, 0.13, 0.2]
    assert state["index"] == 3
    # Adjacent polling windows neither duplicate their shared boundary nor
    # lose the next exact end-boundary event.
    assert due_arrival_times(state, 0.2, 0.4) == [0.29, 0.4]
    assert due_arrival_times(state, 0.4, 0.5) == [0.41]

def test_dcb_new_request_preserves_timestamp_and_triggers_immediate_metering():
    from loft.netops.dcb import DemandCapacityBalancingPolicy

    policy = DemandCapacityBalancingPolicy({"dcb_metering_interval_s": 5.0})
    policy._last_metering_time = 9.0
    metered = []
    policy._meter = lambda context, now, decisions: metered.append(
        (now, policy._pending[0]["desired_departure_s"])
    )

    context = type("Context", (), {
        "time_s": 10.0,
        "demand": {"due_requests": [{"desired_departure_s": 9.87}]},
        "element_states": {"corridors": {}, "nodes": {}},
    })()
    assert policy.evaluate(context) == []
    # A newly arrived request must not wait for the old 5 s periodic cycle,
    # and its exact event time must not be overwritten by the 10.0 s tick.
    assert metered == [(10.0, 9.87)]


def test_demand_loader_rejects_unknown_row_parameters(tmp_path):
    demand = tmp_path / "bad_demand.xml"
    demand.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<demand_config>
  <od_demand>
    <od_pair>
      <origin>M-Air</origin>
      <destination>Michigan Medicine</destination>
      <arrival_rate_per_hour>10</arrival_rate_per_hour>
      <cargo_mass_kg>25</cargo_mass_kg>
    </od_pair>
  </od_demand>
</demand_config>
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unsupported demand parameter"):
        load_demand_config(str(demand))


def test_demand_loader_uses_fixed_arrival_options(tmp_path):
    demand = tmp_path / "demand.xml"
    demand.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<demand_config>
  <od_demand>
    <od_pair>
      <origin>M-Air</origin>
      <destination>Michigan Medicine</destination>
      <arrival_model>number</arrival_model>
      <number>2</number>
      <end_s>10</end_s>
    </od_pair>
  </od_demand>
</demand_config>
""",
        encoding="utf-8",
    )
    cfg = load_demand_config(str(demand))
    streams = get_od_demand_streams(str(demand))
    assert "od_demand_streams" not in cfg
    assert cfg["od_demand"]["od_pair"]["number"] == 2
    assert streams[0]["arrival_model"] == "number"
    assert streams[0]["number"] == 2


def test_batch_writes_canonical_run_config(tmp_path):
    output_dir = tmp_path / "batch"
    result = run_cli(
        "batch",
        "-c",
        "example/cases/config_batch_smoke.xml",
        "--batch-runs",
        "1",
        "--batch-workers",
        "1",
        "--batch-output-dir",
        str(output_dir),
        "--batch-disable-xml-outputs",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    run_config = output_dir / "run_001" / "simulation_config.xml"
    assert run_config.exists()
    root = ET.parse(run_config).getroot()
    top_level_tags = {child.tag for child in root}
    assert "input" in top_level_tags
    assert "network_file" not in top_level_tags
    assert "time_step" not in top_level_tags

    metrics = json.loads((output_dir / "run_001" / "metrics.json").read_text(encoding="utf-8"))
    assert "peak_active_vehicles_sampled_1hz" in metrics
    assert "mean_active_vehicles_sampled_1hz" in metrics
    assert "peak_active_vehicles_step" in metrics
    assert "mean_active_vehicles_step" in metrics
    assert "vehicle_step_updates" in metrics
    assert not any("drone" in key for key in metrics)
