"""``environment.clearOverride`` reports only the overrides it cleared.

The result's ``cleared`` list used to echo the requested names, so clearing a
parameter that was never overridden reported it as cleared. A controller
reading the result (or the intervention log) could not tell a real hand-back
to the configured model from a no-op.
"""

import pytest

from loft.config.operation_strategy import resolve_operation_strategy_configs
from loft.core.infrastructure import Corridor, Node, NodeType
from loft.core.network import AirspaceNetwork
from loft.runtime.simulation import AirspaceSimulation


@pytest.fixture
def sim():
    network = AirspaceNetwork()
    origin = Node("A", 0.0, 0.0, NodeType.VERTIPORT, z=0.0, pad_count=1)
    destination = Node("B", 600.0, 0.0, NodeType.VERTIPORT, z=0.0, pad_count=1)
    for node in (origin, destination):
        network._register_node(node)
    network._register_corridor(
        Corridor(
            "C1",
            origin,
            destination,
            waypoints=[(0.0, 0.0, 0.0), (300.0, 0.0, 50.0), (600.0, 0.0, 0.0)],
            speed_mps=10.0,
        )
    )
    network.compute_airspace_zones()
    strategic, tactical, contingency = resolve_operation_strategy_configs(
        {"input": {"operation_strategy_file": ""}}
    )
    simulation = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg=strategic,
        tactical_cfg=tactical,
        contingency_cfg=contingency,
        total_duration_s=100.0,
    )
    yield simulation
    simulation.close()


def test_names_that_were_never_overridden_are_not_reported(sim):
    baseline = sim.environment_get_snapshot()
    sim.environment_set_override(mean_wind_x=3.0)

    result = sim.environment_clear_override(
        parameter_names=["mean_wind_x", "base_comm_quality"]
    )

    assert result["cleared"] == ["mean_wind_x"]
    assert sim.environment_get_snapshot() == baseline
    assert sim.intervention_log[-1]["cleared"] == ["mean_wind_x"]


def test_clearing_with_nothing_overridden_reports_nothing(sim):
    assert sim.environment_clear_override()["cleared"] == []
    assert sim.environment_clear_override(parameter_names=["gust_frequency"])["cleared"] == []


def test_clear_all_reports_every_active_override_once(sim):
    sim.environment_set_override(mean_wind_x=3.0, base_nav_quality=0.8)

    assert sim.environment_clear_override()["cleared"] == ["mean_wind_x", "base_nav_quality"]
    # Already handed back: a second clear of the same name is a no-op.
    assert sim.environment_clear_override(parameter_names=["mean_wind_x"])["cleared"] == []


def test_a_name_repeated_in_one_call_is_reported_once(sim):
    sim.environment_set_override(base_visibility_quality=0.7)

    result = sim.environment_clear_override(
        parameter_names=["base_visibility_quality", "base_visibility_quality"]
    )

    assert result["cleared"] == ["base_visibility_quality"]
