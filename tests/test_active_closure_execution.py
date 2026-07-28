"""Execution-layer contracts for corridor/node/vertiport closures."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from loft.core.agent import Drone, DroneState
from loft.core.infrastructure import Corridor, Node, NodeType
from loft.core.network import AirspaceNetwork
from loft.netops.element_manager import ElementOperationsManager
from loft.netops.ops_interface import OperationToExecutionInterface


def _route_runtime():
    network = AirspaceNetwork()
    origin = Node("A", 0.0, 0.0, NodeType.VERTIPORT, z=0.0)
    handoff = Node("M", 20.0, 0.0, NodeType.WAYPOINT, z=0.0)
    destination = Node("B", 40.0, 0.0, NodeType.VERTIPORT, z=0.0)
    for node in (origin, handoff, destination):
        network._register_node(node)
    first = Corridor(
        "C1",
        origin,
        handoff,
        waypoints=[(0.0, 0.0, 0.0), (20.0, 0.0, 0.0)],
        speed_mps=10.0,
        control_rule="constant_speed",
    )
    second = Corridor(
        "C2",
        handoff,
        destination,
        waypoints=[(20.0, 0.0, 0.0), (40.0, 0.0, 0.0)],
        speed_mps=10.0,
        control_rule="constant_speed",
    )
    for corridor in (first, second):
        network._register_corridor(corridor)
    manager = ElementOperationsManager(network)
    ops = OperationToExecutionInterface(manager)
    vehicle = Drone(
        "V1",
        origin,
        destination,
        [first, second],
        start_time=0.0,
        ops=ops,
        tactical_cfg={"corridor_model": "constant_speed"},
    )
    return network, manager, vehicle, first, second, handoff, destination


def _activate_on(vehicle, manager, corridor, *, index=0, distance=0.0):
    vehicle.state = DroneState.CRUISE
    vehicle.current_corridor_idx = index
    vehicle.depart_time = 0.0
    assert manager.notify_corridor_entered(corridor, vehicle, 0.0)
    vehicle.dynamics.true_state.dist_on_path = float(distance)
    x, y, z = corridor.get_coords(distance)
    vehicle.dynamics.true_state.x = x
    vehicle.dynamics.true_state.y = y
    vehicle.dynamics.true_state.z = z
    vehicle.dynamics.true_state.corridor_id = corridor.corridor_id


@pytest.mark.parametrize("closure_channel", ["aci", "internal_policy"])
def test_closed_next_corridor_holds_upstream_until_reopen(closure_channel):
    network, manager, vehicle, first, second, _handoff, _destination = (
        _route_runtime()
    )
    _activate_on(vehicle, manager, first, distance=first.length)

    if closure_channel == "aci":
        # ACI typed commands route through this manager method.
        manager.close_element(second, 1.0, 100.0, "ACI closure")
    else:
        # Internal contingency policy decisions use apply_decisions().
        decision = SimpleNamespace(
            kind="close_element",
            target_kind="corridor",
            target_id=second.corridor_id,
            params={"duration_s": 100.0, "reason": "contingency"},
            policy="test_contingency",
        )
        assert manager.apply_decisions([decision], 1.0) == [decision]

    vehicle.update(0.2, 1.2)

    assert vehicle.current_corridor_idx == 0
    assert vehicle in first.active_drones
    assert vehicle not in second.active_drones
    assert vehicle.state == DroneState.WAITING
    assert vehicle.closure_hold
    assert vehicle.dynamics.true_state.dist_on_path <= first.length

    manager.open_element(second)
    vehicle.update(0.2, 1.4)

    assert vehicle.current_corridor_idx == 1
    assert vehicle not in first.active_drones
    assert vehicle in second.active_drones
    assert not vehicle.closure_hold


def test_active_corridor_closure_does_not_revoke_existing_occupancy():
    _network, manager, vehicle, first, _second, _handoff, _destination = (
        _route_runtime()
    )
    _activate_on(vehicle, manager, first, distance=5.0)
    manager.close_element(first, 1.0, 100.0, "closure after entry")

    assert manager.can_enter_corridor(first, vehicle, 1.0)
    assert vehicle._closure_entry_constraint(first, 1.0, dist_on_path=5.0) is None
    vehicle.update(0.2, 1.2)

    assert vehicle in first.active_drones
    assert vehicle.current_corridor_idx == 0
    assert not vehicle.closure_hold
    assert "closed" not in vehicle.hold_reason.lower()


def test_closed_departure_corridor_blocks_release_then_retries():
    _network, manager, vehicle, first, _second, _handoff, _destination = (
        _route_runtime()
    )
    manager.close_element(first, 0.0, 100.0, "departure closure")

    vehicle.update(0.2, 0.2)
    assert vehicle.state == DroneState.IDLE
    assert vehicle.current_corridor_idx == -1
    assert vehicle not in first.active_drones
    assert vehicle.closure_hold

    manager.open_element(first)
    vehicle.update(0.2, 0.4)
    assert vehicle.current_corridor_idx == 0
    assert vehicle in first.active_drones
    assert not vehicle.closure_hold


def test_closed_destination_holds_before_completion_until_reopen():
    _network, manager, vehicle, first, second, _handoff, destination = (
        _route_runtime()
    )
    _activate_on(vehicle, manager, second, index=1, distance=second.length)
    manager.close_element(destination, 1.0, 100.0, "terminal closed")

    vehicle.update(0.2, 1.2)
    assert vehicle.state == DroneState.WAITING
    assert vehicle.current_corridor_idx == 1
    assert vehicle in second.active_drones
    assert vehicle.closure_hold

    manager.open_element(destination)
    vehicle.update(0.2, 1.4)
    assert vehicle.state == DroneState.COMPLETED
    assert vehicle not in second.active_drones


def test_node_and_vertiport_closure_blocks_only_new_admission():
    network = AirspaceNetwork()
    controlled = Node(
        "J",
        0.0,
        0.0,
        NodeType.INTERSECTION,
        access_controlled=True,
    )
    vertiport = Node("VP", 10.0, 0.0, NodeType.VERTIPORT, pad_counts=1)
    network._register_node(controlled)
    network._register_node(vertiport)
    manager = ElementOperationsManager(network)

    class _Flight:
        def __init__(self, time_s):
            self._current_operation_time_s = time_s

    admitted = _Flight(0.0)
    newcomer = _Flight(1.0)

    assert manager.request_node_access(controlled, admitted, 0.0)
    manager.close_element(controlled, 1.0, 100.0, "node closed")
    assert manager.request_node_access(controlled, admitted, 1.0)
    assert not manager.request_node_access(controlled, newcomer, 1.0)
    assert newcomer in controlled.queue

    assert manager.request_vertiport_slot(vertiport, admitted)
    manager.close_element(vertiport, 1.0, 100.0, "vertiport closed")
    assert manager.request_vertiport_slot(vertiport, admitted)
    assert not manager.request_vertiport_slot(vertiport, newcomer)
    assert newcomer in vertiport.vertiport_queue
