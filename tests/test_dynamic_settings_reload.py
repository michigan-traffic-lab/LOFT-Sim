"""Runtime modules must observe repeated config activation in one process."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from loft.config import settings
from loft.config.loader import DEFAULT_SIMULATION_CONFIG, save_xml
from loft.core.agent import Drone
from loft.core.network import AirspaceNetwork


def _write_simulation_config(
    path,
    *,
    terminal_distance_m: float,
    flight_mode_hysteresis_mps: float,
):
    cfg = deepcopy(DEFAULT_SIMULATION_CONFIG)
    cfg["input"]["demand_file"] = ""
    cfg["separation"]["vertiport_terminal_distance_m"] = terminal_distance_m
    cfg["separation"]["vertiport_terminal_time_s"] = 0.0
    cfg["separation"]["vertiport_clearance_altitude_m"] = 0.0
    cfg["vehicle"]["climb_rate_threshold_mps"] = 0.5
    cfg["vehicle"]["flight_mode_hysteresis_mps"] = flight_mode_hysteresis_mps
    save_xml(str(path), cfg, root_tag="simulation_config")


def _write_network(path):
    path.write_text(
        """<?xml version="1.0"?>
<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.002" maxlon="-82.998"/>
  <node id="1" lat="42" lon="-83">
    <tag k="node_type" v="vertiport"/><tag k="altitude" v="0"/>
    <tag k="node_id" v="origin"/>
  </node>
  <node id="2" lat="42.002" lon="-82.998">
    <tag k="node_type" v="waypoint"/><tag k="altitude" v="100"/>
    <tag k="node_id" v="climb_waypoint"/>
  </node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="access_corridor"/>
    <tag k="corridor_id" v="departure_corridor"/>
  </way>
</osm>
""",
        encoding="utf-8",
    )


def _departure_zone_extent(network_path):
    network, _buildings, _bounds = AirspaceNetwork.load_osm(network_path)
    corridor = next(iter(network.corridors.values()))
    zone = corridor.departure_terminal_zone
    assert zone is not None
    return zone.end_dist - zone.start_dist


def test_second_activation_refreshes_already_imported_network_and_drone_modules(tmp_path):
    first_config = tmp_path / "first.xml"
    second_config = tmp_path / "second.xml"
    network_path = tmp_path / "network.osm"
    _write_simulation_config(
        first_config,
        terminal_distance_m=15.0,
        flight_mode_hysteresis_mps=0.1,
    )
    _write_simulation_config(
        second_config,
        terminal_distance_m=60.0,
        flight_mode_hysteresis_mps=0.3,
    )
    _write_network(network_path)

    probe = Drone.__new__(Drone)
    probe.dynamics = SimpleNamespace(
        true_state=SimpleNamespace(flight_mode="cruise")
    )
    runtime_view = settings.active
    try:
        settings.activate_simulation_config(str(first_config))
        assert settings.active is runtime_view
        assert settings.active.separation.vertiport_terminal_distance_m == 15.0
        first_extent = _departure_zone_extent(network_path)
        probe._actual_flight_phase = "climb"
        first_phase = probe.determine_kinematic_state(0.0, 0.3)

        settings.activate_simulation_config(str(second_config))
        assert settings.active is runtime_view
        assert settings.active.separation.vertiport_terminal_distance_m == 60.0
        second_extent = _departure_zone_extent(network_path)
        probe._actual_flight_phase = "climb"
        second_phase = probe.determine_kinematic_state(0.0, 0.3)
    finally:
        settings.activate_simulation_config(None)

    assert first_extent == pytest.approx(15.0)
    assert second_extent == pytest.approx(60.0)
    assert first_phase == "CRUISE"
    assert second_phase == "TAKEOFF"


def test_runtime_settings_expose_only_the_canonical_nested_view():
    assert settings.active.vehicle.cruise_speed_mps > 0.0
    assert settings.active.uncertainty.communication.update_rate_hz > 0.0
    for legacy_name in (
        "DRONE_SPEED",
        "VEHICLE_TYPE",
        "QUEUE_GAP",
        "GUIDANCE_UPDATE_RATE",
        "UNCERTAINTY_ENABLED",
    ):
        assert not hasattr(settings, legacy_name)

    with pytest.raises(AttributeError, match="read-only"):
        settings.active.vehicle.cruise_speed_mps = 1.0
