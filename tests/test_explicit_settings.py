"""Configuration must reach a component by argument, not by global reach-back.

What was wrong
==============
``loft.config.settings.active`` is a process-global proxy. Every component
that needed a configured value reached it through that one object, which made
two facts true at once:

* a component's construction depended on which scenario happened to be
  activated in the process, not on what its caller asked for -- so the same
  constructor call produced different objects depending on test ordering; and
* two simulations could not coexist in one process. Building the second one
  did not corrupt the first one's fields (they were read at construction), but
  every value either instance read LATER came from whichever configuration was
  activated last. A comparison between two configurations, run in one process,
  silently compared one configuration against itself.

These tests pin the fix: boundary objects (``AirspaceSimulation``, the
contingency policy, the pre-flight scheduler) accept an explicit settings view
and use it; ``settings.active`` remains only as the fallback for callers that
pass nothing, which is why no existing call site had to change.

What these tests deliberately do NOT claim
==========================================
Isolation reaches as far as the boundary constructors carry it. The per-drone
dynamics, guidance, estimation, environment and tactical modules still read
``settings.active`` directly (roughly 157 sites), so two simulations STEPPED
in one process still share those values. Threading the view down to objects
created inside the step loop is a separate change; asserting more than the
boundary here would be asserting something that is not true yet.

RNG unification is deliberately NOT part of this either: these tests must not,
and do not, depend on any random draw.
"""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from loft.config import settings
from loft.config.loader import DEFAULT_SIMULATION_CONFIG, save_xml
from loft.config.settings import SettingsNode, load_settings
from loft.core.network import AirspaceNetwork
from loft.mission import Preflight4DScheduler
from loft.netops import ThresholdClosurePolicy
from loft.runtime.simulation import AirspaceSimulation


def _write_simulation_config(path, *, vehicle_type: str, cruise_speed: float):
    cfg = deepcopy(DEFAULT_SIMULATION_CONFIG)
    # No demand document: these tests never generate traffic, and an empty
    # demand file also keeps the process-global vehicle-type registry out of
    # the picture (registration is still global; only SELECTION is per-view).
    cfg["input"]["demand_file"] = ""
    cfg["vehicle"]["vehicle_type"] = vehicle_type
    cfg["vehicle"]["cruise_speed"] = cruise_speed
    save_xml(str(path), cfg, root_tag="simulation_config")
    return str(path)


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
    <tag k="node_type" v="vertiport"/><tag k="altitude" v="0"/>
    <tag k="node_id" v="destination"/>
  </node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_id" v="link"/>
  </way>
</osm>
""",
        encoding="utf-8",
    )
    network, _buildings, _bounds = AirspaceNetwork.load_osm(str(path))
    return network


def test_two_simulations_with_different_configurations_coexist(tmp_path):
    """Two differently-configured simulations in one process stay separate.

    This is the observable property the explicit settings argument buys. On
    the previous code both instances read one global proxy, so the second
    construction (and any later activation) redefined the first instance's
    configuration.
    """
    network = _write_network(tmp_path / "network.osm")
    slow = load_settings(_write_simulation_config(
        tmp_path / "slow.xml", vehicle_type="quadrotor", cruise_speed=12.0
    ))
    fast = load_settings(_write_simulation_config(
        tmp_path / "fast.xml", vehicle_type="fixed_wing", cruise_speed=25.0
    ))

    slow_sim = AirspaceSimulation(network, settings=slow)
    assert slow_sim.vehicle_type == "quadrotor"
    assert slow_sim.resolved_configuration["vehicle"]["cruise_speed"] == 12.0

    # Building the second simulation must not reach into the first one.
    fast_sim = AirspaceSimulation(network, settings=fast)
    assert fast_sim.vehicle_type == "fixed_wing"
    assert fast_sim.resolved_configuration["vehicle"]["cruise_speed"] == 25.0
    assert slow_sim.vehicle_type == "quadrotor"
    assert slow_sim.resolved_configuration["vehicle"]["cruise_speed"] == 12.0

    # Nor may a THIRD configuration activated globally afterwards: neither
    # instance was built from the global proxy, so neither observes it.
    settings.activate_simulation_config(_write_simulation_config(
        tmp_path / "other.xml", vehicle_type="hybrid", cruise_speed=40.0
    ))
    assert slow_sim.settings.vehicle.cruise_speed == 12.0
    assert fast_sim.settings.vehicle.cruise_speed == 25.0

    # The value has to reach the components the simulation builds, not just
    # sit on the simulation: each scheduler must estimate with its own speed.
    corridor = SimpleNamespace(
        corridor_id="link", length=1000.0, speed_mps=None,
        min_headway=600.0, reservation_buffer=0.0,
    )
    slow_headway = slow_sim._make_4d_scheduler({})._corridor_entry_headway(
        corridor, {}, 0.0
    )
    fast_headway = fast_sim._make_4d_scheduler({})._corridor_entry_headway(
        corridor, {}, 0.0
    )
    assert slow_headway == pytest.approx(600.0 / 12.0)
    assert fast_headway == pytest.approx(600.0 / 25.0)


def _contingency_view(**overrides) -> SettingsNode:
    """A minimal settings view carrying only the contingency section."""
    section = {
        "enabled": True,
        "evaluation_interval": 30.0,
        "contingency_count_threshold": 3,
        "closure_duration": 300.0,
        "nav_quality_min": 0.2,
        "comm_quality_min": 0.2,
        "wind_speed_max": 20.0,
        "vertical_wind_max": 5.0,
        "temperature_max": 45.0,
    }
    section.update(overrides)
    return SettingsNode({"contingency": section})


def test_contingency_policy_defaults_come_from_the_supplied_view():
    """Unspecified thresholds resolve from the caller's view, not the global.

    ``ThresholdClosurePolicy.__init__`` read ``settings.active.contingency``
    in ten places. Its ``evaluate`` was already free of global state, so the
    policy LOOKED pure while the object you got still depended on process
    state settled elsewhere.
    """
    strict = ThresholdClosurePolicy({}, settings=_contingency_view(
        nav_quality_min=0.9, closure_duration=111.0, contingency_count_threshold=7
    ))
    lenient = ThresholdClosurePolicy({}, settings=_contingency_view(
        nav_quality_min=0.05, closure_duration=222.0, contingency_count_threshold=2
    ))

    assert strict.nav_quality_min == 0.9
    assert strict.closure_duration == 111.0
    assert strict.count_threshold == 7
    assert lenient.nav_quality_min == 0.05
    assert lenient.closure_duration == 222.0
    assert lenient.count_threshold == 2

    # And the supplied view wins over the global one, which is what makes the
    # two policies above independent of activation order.
    assert settings.active.contingency.nav_quality_min not in {0.9, 0.05}


def test_explicit_config_still_overrides_the_supplied_view():
    """The precedence order is unchanged: config first, then the view.

    The view only supplies defaults for keys the operation-strategy
    contingency section left unspecified; it never overrides an explicit one.
    """
    policy = ThresholdClosurePolicy(
        {"nav_quality_min": 0.42, "closure_duration": 60.0},
        settings=_contingency_view(nav_quality_min=0.9, closure_duration=111.0),
    )
    assert policy.nav_quality_min == 0.42
    assert policy.closure_duration == 60.0
    # Untouched keys still come from the view.
    assert policy.wind_speed_max == 20.0


def test_omitting_the_settings_argument_keeps_reading_the_active_configuration():
    """Every existing call site passes nothing and must be unaffected.

    This is the compatibility half of the change: ``settings.active`` stays as
    the fallback, so the ~161 remaining global reads elsewhere in the codebase
    and every current caller keep resolving exactly the values they did.
    """
    policy = ThresholdClosurePolicy({})
    assert policy.nav_quality_min == settings.active.contingency.nav_quality_min
    assert policy.closure_duration == settings.active.contingency.closure_duration

    scheduler = Preflight4DScheduler(None, [])
    assert scheduler.settings is settings.active


def test_load_settings_does_not_activate_the_loaded_configuration(tmp_path):
    """Loading a view is not a side effect on the rest of the process."""
    before = settings.active.vehicle.cruise_speed
    view = load_settings(_write_simulation_config(
        tmp_path / "isolated.xml", vehicle_type="quadrotor", cruise_speed=7.5
    ))
    assert view.vehicle.cruise_speed == 7.5
    assert settings.active.vehicle.cruise_speed == before
    assert view is not settings.active
