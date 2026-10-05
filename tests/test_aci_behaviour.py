"""Behavioural regressions for the ACI domains, run against the runtime.

Each test pins a defect found by exercising the ACI reference pages against
the simulator. The tests drive :class:`AirspaceSimulation` on small synthetic
networks so that every assertion names one mechanism.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from loft.config.operation_strategy import resolve_operation_strategy_configs
from loft.core.infrastructure import Corridor, Node, NodeType
from loft.core.network import AirspaceNetwork
from loft.environment.model import CorridorEnvironmentModel
from loft.netops import (
    ElementOperationsManager,
    OperationToExecutionInterface,
    PolicyContext,
    ThresholdClosurePolicy,
)
from loft.runtime.request_ledger import RequestLedger
from loft.runtime.simulation import AirspaceSimulation


# --------------------------------------------------------------------------
# Synthetic networks
# --------------------------------------------------------------------------

def _line_network(*, pad_count=2):
    """VP A -> controlled junction J -> waypoint W -> VP B, 10 m/s corridors."""
    network = AirspaceNetwork()
    nodes = {
        "A": Node("A", 0.0, 0.0, NodeType.VERTIPORT, z=0.0, pad_count=pad_count),
        "J": Node("J", 300.0, 0.0, NodeType.INTERSECTION, z=50.0, access_controlled=True),
        "W": Node("W", 600.0, 0.0, NodeType.WAYPOINT, z=50.0),
        "B": Node("B", 900.0, 0.0, NodeType.VERTIPORT, z=0.0, pad_count=2),
    }
    for node in nodes.values():
        network._register_node(node)
    corridors = {
        "C1": Corridor(
            "C1", nodes["A"], nodes["J"],
            waypoints=[(0.0, 0.0, 0.0), (80.0, 0.0, 50.0), (300.0, 0.0, 50.0)],
            speed_mps=10.0, min_headway=90.0, control_rule="newell",
        ),
        "C2": Corridor(
            "C2", nodes["J"], nodes["W"],
            waypoints=[(300.0, 0.0, 50.0), (600.0, 0.0, 50.0)],
            speed_mps=10.0, min_headway=90.0, control_rule="newell",
        ),
        "C3": Corridor(
            "C3", nodes["W"], nodes["B"],
            waypoints=[(600.0, 0.0, 50.0), (820.0, 0.0, 50.0), (900.0, 0.0, 0.0)],
            speed_mps=10.0, min_headway=90.0, control_rule="newell",
        ),
    }
    for corridor in corridors.values():
        network._register_corridor(corridor)
    # A second J -> B path for reroute/divert commands.
    alternate = Node("W_ALT", 600.0, 120.0, NodeType.WAYPOINT, z=60.0)
    network._register_node(alternate)
    for corridor in (
        Corridor(
            "C_ALT_2", nodes["J"], alternate,
            waypoints=[(300.0, 0.0, 50.0), (600.0, 120.0, 60.0)],
            speed_mps=8.0, min_headway=90.0,
        ),
        Corridor(
            "C_ALT_3", alternate, nodes["B"],
            waypoints=[(600.0, 120.0, 60.0), (900.0, 0.0, 0.0)],
            speed_mps=8.0, min_headway=90.0,
        ),
    ):
        network._register_corridor(corridor)
        corridors[corridor.corridor_id] = corridor
    network.compute_airspace_zones()
    return network, nodes, corridors


def _slow_terminals_network():
    """Slow climb-out and approach legs around a long, fast cruise leg."""
    network = AirspaceNetwork()
    nodes = {
        "A": Node("A", 0.0, 0.0, NodeType.VERTIPORT, z=0.0, pad_count=2),
        "W1": Node("W1", 150.0, 0.0, NodeType.WAYPOINT, z=60.0),
        "W2": Node("W2", 2150.0, 0.0, NodeType.WAYPOINT, z=60.0),
        "B": Node("B", 2300.0, 0.0, NodeType.VERTIPORT, z=0.0, pad_count=2),
    }
    for node in nodes.values():
        network._register_node(node)
    corridors = {
        "UP": Corridor("UP", nodes["A"], nodes["W1"],
                       waypoints=[(0.0, 0.0, 0.0), (150.0, 0.0, 60.0)], speed_mps=6.0),
        "CRUISE": Corridor("CRUISE", nodes["W1"], nodes["W2"],
                           waypoints=[(150.0, 0.0, 60.0), (2150.0, 0.0, 60.0)], speed_mps=25.0),
        "DOWN": Corridor("DOWN", nodes["W2"], nodes["B"],
                         waypoints=[(2150.0, 0.0, 60.0), (2300.0, 0.0, 0.0)], speed_mps=6.0),
    }
    for corridor in corridors.values():
        network._register_corridor(corridor)
    network.compute_airspace_zones()
    return network, nodes, corridors


def _simulation(network, *, strategic=None, total_duration_s=100.0):
    if strategic is None:
        strategic, tactical, contingency = resolve_operation_strategy_configs(
            {"input": {"operation_strategy_file": ""}}
        )
    else:
        tactical, contingency = {}, {"model": "disabled"}
    return AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg=strategic,
        tactical_cfg=tactical,
        contingency_cfg=contingency,
        total_duration_s=total_duration_s,
    )


def _submit(sim, **overrides):
    values = {"origin": "A", "destination": "B", "vehicle_type": "hybrid"}
    values.update(overrides)
    return sim.request_submit(**values)["request_id"]


def _step_until(sim, predicate, *, dt=0.2, limit_s=600.0):
    end = sim.time + limit_s
    while sim.time < end - 1e-9:
        sim.step(dt)
        if predicate():
            return True
    return False


# --------------------------------------------------------------------------
# Request domain
# --------------------------------------------------------------------------

def test_internal_schedule_key_is_normalised_in_every_decision():
    """Internal models wrote ``scheduled_departure_time_s``; nothing read it."""
    network, nodes, _corridors = _line_network()
    ledger = RequestLedger()
    record = ledger.create(
        origin_node=nodes["A"],
        destination_node=nodes["B"],
        requested_departure_time_s=10.0,
        current_time_s=0.0,
        current_step=0,
        source="demand",
        default_action=None,
    )
    ledger.set_default(
        record.request_id,
        "confirm",
        current_time_s=0.0,
        source="internal:4d_volume",
        scheduled_departure_time_s=42.5,
    )
    decision = ledger.require(record.request_id).default_decision
    assert decision["scheduled_departure_time"] == pytest.approx(42.5)
    assert "scheduled_departure_time_s" not in decision
    assert record.scheduled_departure_time_s == pytest.approx(42.5)


def _make_dcb_simulation():
    network, nodes, corridors = _line_network()
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "element_centric_dcb",
            "strategy_id": "aci-behaviour-dcb",
            "dcb_capacity_per_hour": 3600.0,
            "dcb_capacity_window": 1.0,
            "dcb_metering_interval": 0.5,
            "max_departure_delay": 60.0,
        },
        tactical_cfg={},
        contingency_cfg={"model": "disabled"},
        total_duration_s=30.0,
    )
    return sim, nodes, corridors


def test_dcb_release_time_becomes_the_scheduled_departure_time():
    sim, _nodes, corridors = _make_dcb_simulation()
    try:
        request_id = sim.request_submit(
            origin="A", destination="B", vehicle_type="hybrid",
            route=["C1", "C2", "C3"],
        )["request_id"]
        # Seed one accepted DCB proposal released (delayed) at 5 s, the way
        # the DCB policy queues it after metering.
        payload = sim._strategic_request_payloads[request_id]
        payload["_submitted_to_internal"] = True
        accepted = dict(payload)
        accepted["path_corridors"] = [corridors["C1"], corridors["C2"], corridors["C3"]]
        accepted["release_time_s"] = 5.0
        accepted["desired_departure_s"] = 0.0
        ledger_key = f"behaviour:{request_id}"
        accepted["_committed_entries"] = [(ledger_key, 5.0)]
        sim.dcb_controller._ledger[ledger_key] = [5.0]
        sim.dcb_controller._accepted.append(accepted)

        assert _step_until(sim, lambda: sim.drone_counter == 1, limit_s=10.0)
        snapshot = sim.request_get_snapshot(request_id)
        assert snapshot["requested_departure_time"] == pytest.approx(0.0)
        assert snapshot["scheduled_departure_time"] == pytest.approx(5.0)
        default = snapshot["default_decision"]
        assert default["source"] == "internal:element_centric_dcb"
        assert default["scheduled_departure_time"] == pytest.approx(5.0)
        assert "scheduled_departure_time_s" not in default
    finally:
        sim.close()


def test_capacity_meter_keeps_a_future_runtime_request_until_its_time():
    network, _nodes, _corridors = _line_network()
    sim = _simulation(
        network,
        strategic={
            "model": "capacity_limited_departure",
            "strategy_id": "aci-behaviour-meter",
            "capacity_scope": "route_bottleneck",
            "default_capacity_per_hour": 60.0,
        },
        total_duration_s=60.0,
    )
    try:
        request_id = _submit(sim, requested_departure_time=30.0)
        while sim.time < 29.8 - 1e-9:
            sim.step(0.2)
            assert sim.drone_counter == 0, f"released early at t={sim.time}"
            assert sim.request_get_snapshot(request_id)["state"] == "HELD"
        assert _step_until(sim, lambda: sim.drone_counter == 1, limit_s=1.0)
        vehicle = sim.drones[0]
        assert vehicle.depart_time is not None
        assert vehicle.depart_time >= 30.0 - 1e-6
        snapshot = sim.request_get_snapshot(request_id)
        assert snapshot["state"] == "ACTIVE"
        assert snapshot["default_decision"]["source"] == "internal:capacity_limited_departure"
        assert snapshot["scheduled_departure_time"] == pytest.approx(sim.time)
        assert sim.capacity_departure_controller.released_count == 1
    finally:
        sim.close()


# --------------------------------------------------------------------------
# Vehicle domain
# --------------------------------------------------------------------------

def test_eta_follows_the_planned_speed_profile():
    network, _nodes, _corridors = _slow_terminals_network()
    sim = _simulation(network, total_duration_s=600.0)
    try:
        _submit(sim, route=["UP", "CRUISE", "DOWN"])
        assert _step_until(sim, lambda: bool(sim.drones) and sim.drones[0].depart_time is not None)
        vehicle = sim.drones[0]
        samples = [(sim.time, sim.vehicle_get_snapshot(vehicle.drone_id)["eta"])]
        while vehicle in sim.drones and sim.time < 600.0 - 1e-9:
            sim.step(0.2)
            if vehicle in sim.drones:
                samples.append((sim.time, sim.vehicle_get_snapshot(vehicle.drone_id)["eta"]))
        assert vehicle.arrive_time is not None
        arrival = float(vehicle.arrive_time)
        trip = arrival - float(vehicle.depart_time)
        errors = [abs(eta - arrival) for _time, eta in samples]
        # At departure the old estimate divided the whole 2.3 km by the slow
        # climb-out speed: several minutes late on a ~2 minute trip.
        assert errors[0] < max(15.0, 0.15 * trip), (errors[0], trip)
        assert sum(errors) / len(errors) < max(10.0, 0.1 * trip)
    finally:
        sim.close()


def test_hold_keeps_an_idle_vehicle_on_the_ground_and_off_the_pad():
    network, nodes, _corridors = _line_network(pad_count=1)
    sim = _simulation(network, total_duration_s=120.0)
    try:
        _submit(sim, route=["C1", "C2", "C3"])
        _submit(sim, route=["C1", "C2", "C3"])
        assert _step_until(sim, lambda: len(sim.drones) == 2, limit_s=2.0)
        sim.step(0.2)
        waiting = [vehicle for vehicle in sim.drones if vehicle.state == "IDLE"]
        assert len(waiting) == 1, [(v.drone_id, v.state) for v in sim.drones]
        held = waiting[0]
        assert held in nodes["A"].vertiport_queue

        sim.vehicle_hold(held.drone_id, reason="ground hold")
        for _ in range(250):  # 50 s: the first vehicle clears the pad meanwhile
            sim.step(0.2)
            snapshot = sim.vehicle_get_snapshot(held.drone_id)
            assert snapshot["state"] == "IDLE"
            assert snapshot["actual_departure_time"] is None
            assert snapshot["effective_hold_active"]
            assert held not in nodes["A"].vertiport_slots
        assert held not in nodes["A"].vertiport_queue
        assert len(nodes["A"].vertiport_slots) == 0

        sim.vehicle_resume(held.drone_id)
        assert _step_until(sim, lambda: held.depart_time is not None, limit_s=5.0)
        assert held.depart_time >= 50.0
    finally:
        sim.close()


def _vehicle_on(sim, vehicle, corridor_id):
    current = vehicle._current_corridor()
    return current is not None and current.corridor_id == corridor_id


def test_reroute_keeps_the_flown_corridors_in_trip_accounting():
    network, _nodes, corridors = _line_network()
    sim = _simulation(network, total_duration_s=300.0)
    try:
        _submit(sim, route=["C1", "C2", "C3"])
        assert _step_until(sim, lambda: bool(sim.drones))
        vehicle = sim.drones[0]
        full_length = sum(corridors[name].length for name in ("C1", "C2", "C3"))
        unimpeded = vehicle.unimpeded_duration_s
        assert vehicle.route_length_m == pytest.approx(full_length)
        assert _step_until(sim, lambda: _vehicle_on(sim, vehicle, "C2"))

        result = sim.vehicle_reroute(vehicle.drone_id)
        assert result["route"] == ["C2", "C3"]
        assert sim.vehicle_get_snapshot(vehicle.drone_id)["route_index"] == 0
        assert vehicle.route_length_m == pytest.approx(full_length)
        assert vehicle.unimpeded_duration_s == pytest.approx(unimpeded, abs=1.0)
    finally:
        sim.close()


def test_divert_is_logged_as_a_divert():
    network, _nodes, _corridors = _line_network()
    sim = _simulation(network, total_duration_s=300.0)
    try:
        _submit(sim, route=["C1", "C2", "C3"])
        assert _step_until(sim, lambda: bool(sim.drones))
        vehicle_id = sim.vehicle_get_ids()[0]
        result = sim.vehicle_divert(vehicle_id, vertiport_id="B")
        assert result["action"] == "vehicle_divert"
        assert sim.intervention_log[-1]["action"] == "vehicle_divert"
        changed = sim.vehicle_change_destination(vehicle_id, destination="B")
        assert changed["action"] == "vehicle_change_destination"
    finally:
        sim.close()


def test_follower_queued_behind_a_held_leader_reports_an_effective_hold():
    network, _nodes, _corridors = _line_network()
    sim = _simulation(network, total_duration_s=200.0)
    try:
        _submit(sim, route=["C1", "C2", "C3"])
        assert _step_until(sim, lambda: bool(sim.drones))
        leader = sim.drones[0]
        for _ in range(100):
            sim.step(0.2)
        _submit(sim, route=["C1", "C2", "C3"])
        for _ in range(20):
            sim.step(0.2)
        sim.vehicle_hold(leader.drone_id)
        follower = None
        held_samples = 0
        for _ in range(500):
            sim.step(0.2)
            others = [vehicle for vehicle in sim.drones if vehicle is not leader]
            if not others:
                continue
            follower = others[0]
            snapshot = sim.vehicle_get_snapshot(follower.drone_id)
            if snapshot["space_headway"] is not None and snapshot["speed"] < 0.3:
                # Stopped in the queue: held for as long as the leader is.
                assert snapshot["effective_hold_active"], snapshot
                assert snapshot["effective_hold_reason"]
                assert snapshot["stopped"]
                held_samples += 1
        assert follower is not None
        assert held_samples > 100
        sim.vehicle_resume(leader.drone_id)
        assert _step_until(
            sim,
            lambda: not sim.vehicle_get_snapshot(follower.drone_id)["effective_hold_active"],
            limit_s=30.0,
        )
        assert sim.vehicle_get_snapshot(follower.drone_id)["effective_hold_reason"] == ""
    finally:
        sim.close()


def test_a_braked_held_vehicle_stays_stopped_for_the_whole_hold():
    network, _nodes, _corridors = _line_network()
    sim = _simulation(network, total_duration_s=200.0)
    try:
        _submit(sim, route=["C1", "C2", "C3"])
        assert _step_until(sim, lambda: bool(sim.drones))
        vehicle = sim.drones[0]
        assert _step_until(sim, lambda: _vehicle_on(sim, vehicle, "C2"))
        sim.vehicle_hold(vehicle.drone_id)
        assert _step_until(
            sim, lambda: sim.vehicle_get_snapshot(vehicle.drone_id)["speed"] < 0.1, limit_s=30.0
        )
        for _ in range(250):
            sim.step(0.2)
            assert sim.vehicle_get_snapshot(vehicle.drone_id)["stopped"]
    finally:
        sim.close()


# --------------------------------------------------------------------------
# Corridor, junction and vertiport domains
# --------------------------------------------------------------------------

def test_corridor_occupancy_matches_the_live_vehicle_list():
    network, _nodes, _corridors = _line_network()
    sim = _simulation(network, total_duration_s=150.0)
    try:
        for offset in (0.0, 12.0, 24.0, 36.0):
            _submit(sim, route=["C1", "C2", "C3"], requested_departure_time=offset)
        checked = 0
        while sim.time < 150.0 - 1e-9:
            sim.step(0.2)
            for corridor_id in sim.corridor_get_ids():
                snapshot = sim.corridor_get_snapshot(corridor_id)
                assert snapshot["occupancy"] == len(snapshot["active_vehicles"]), (
                    sim.time, corridor_id
                )
                checked += snapshot["occupancy"]
        assert checked > 0
    finally:
        sim.close()


def test_capacity_override_reports_whether_any_model_consumes_it():
    network, _nodes, _corridors = _line_network()
    sim = _simulation(network)
    try:
        result = sim.corridor_set_capacity("C2", capacity_veh_per_hour=6.0)
        assert result["consumed"] is False
        snapshot = sim.corridor_get_snapshot("C2")
        assert snapshot["capacity_veh_per_hour"] == pytest.approx(6.0)
        assert snapshot["capacity_source"] == "aci"
        assert snapshot["capacity_consumed"] is False
    finally:
        sim.close()

    sim, _nodes, _corridors = _make_dcb_simulation()
    try:
        assert sim.corridor_set_capacity("C2", capacity_veh_per_hour=6.0)["consumed"] is True
    finally:
        sim.close()

    for scope, consumed in (("route", False), ("origin", False), ("route_bottleneck", True), ("resource_path", True)):
        network, _nodes, _corridors = _line_network()
        sim = _simulation(
            network,
            strategic={"model": "capacity_limited_departure", "capacity_scope": scope},
        )
        try:
            assert sim.corridor_set_capacity("C2", capacity_veh_per_hour=6.0)["consumed"] is consumed
        finally:
            sim.close()


def test_open_ended_closure_lasts_through_the_final_step_and_expiry_is_not_an_intervention():
    network, _nodes, corridors = _line_network()
    sim = _simulation(network, total_duration_s=20.0)
    try:
        sim.corridor_close("C2", reason="rest of run")
        sim.corridor_close("C3", duration=5.0, reason="short")
        assert sim.get_metrics()["aci_interventions"] == 2
        while sim.time < 20.0 - 1e-9:
            sim.step(0.2)
            assert sim.corridor_get_snapshot("C2")["closed"], sim.time
        assert sim.time == 20.0
        snapshot = sim.corridor_get_snapshot("C2")
        assert snapshot["closed"] is True
        assert snapshot["closed_until"] == pytest.approx(20.0)
        assert corridors["C2"].is_temporarily_closed(sim.time)
        # The finite closure expired on its own: not a controller command.
        assert sim.corridor_get_snapshot("C3")["closed"] is False
        assert sim.get_metrics()["aci_interventions"] == 2
        sim.corridor_clear_closure_override("C2")
        assert sim.get_metrics()["aci_interventions"] == 3
        assert sim.corridor_get_snapshot("C2")["closed"] is False
    finally:
        sim.close()


def test_operational_rule_follows_the_position_that_selects_the_tactic(monkeypatch):
    network, nodes, corridors = _line_network()
    corridor = corridors["C1"]
    zone = corridor.terminal_zone_at(1.0)
    assert zone is not None and zone.node is nodes["A"]
    nodes["A"].terminal_control_rule = "idm"
    ops = OperationToExecutionInterface(ElementOperationsManager(None))

    class _Flight:  # hashable, as element resources keep flights in sets
        path_corridors = [corridor]
        estimator = SimpleNamespace(estimated_state=SimpleNamespace(dist_on_path=250.0))
        dynamics = SimpleNamespace(true_state=SimpleNamespace(dist_on_path=1.0))

    flight = _Flight()
    # Default: the estimated position (outside the terminal zone).
    estimated = ops.operational_input(flight, corridor)
    assert estimated["active_terminal_zone"] is None
    assert estimated["control_rule"] == "newell"
    # The vehicle passes the position its tactic selection uses.
    selected = ops.operational_input(flight, corridor, distance_on_path=1.0)
    assert selected["active_terminal_zone"]["node_id"] == "A"
    assert selected["control_rule"] == "idm"

    sim = _simulation(network, total_duration_s=20.0)
    try:
        seen = []
        original = OperationToExecutionInterface.operational_input

        def spy(self, flight_arg, corridor_arg, **kwargs):
            seen.append(kwargs.get("distance_on_path"))
            return original(self, flight_arg, corridor_arg, **kwargs)

        monkeypatch.setattr(OperationToExecutionInterface, "operational_input", spy)
        _submit(sim, route=["C1", "C2", "C3"])
        for _ in range(10):
            sim.step(0.2)
        assert seen and all(value is not None for value in seen)
    finally:
        sim.close()


# --------------------------------------------------------------------------
# Environment domain
# --------------------------------------------------------------------------

def test_base_quality_override_reaches_corridors_with_infrastructure_support():
    network, _nodes, corridors = _line_network()
    corridors["C2"].infrastructure_support = {"nav_quality": 0.95, "comm_quality": 0.97}
    sim = _simulation(network)
    try:
        x, y, z = corridors["C2"].get_coords(150.0)
        before = sim.environment_get_sample(x, y, z, corridor_id="C2")
        assert before["comm_quality"] > 0.9

        sim.environment_set_override(base_comm_quality=0.5, base_nav_quality=0.6)
        vehicle_sample = sim.environment_model.sample(x, y, z, sim.time, corridor=corridors["C2"])
        assert vehicle_sample.comm_quality <= 0.5 + 1e-9
        assert vehicle_sample.nav_quality <= 0.6 + 1e-9
        assert sim.environment_get_sample(x, y, z, corridor_id="C2")["comm_quality"] <= 0.5 + 1e-9

        sim.environment_clear_override(parameter_names=["base_comm_quality"])
        restored = sim.environment_model.sample(x, y, z, sim.time, corridor=corridors["C2"])
        assert restored.comm_quality == pytest.approx(before["comm_quality"])
        assert restored.nav_quality <= 0.6 + 1e-9
        with pytest.raises(ValueError, match="Unknown corridor_id"):
            sim.environment_get_sample(x, y, z, corridor_id="NOPE")
    finally:
        sim.close()


def test_contingency_policy_samples_the_corridor_vehicles_fly_in():
    network, _nodes, corridors = _line_network()
    corridors["C2"].infrastructure_support = {"nav_quality": 1.0, "comm_quality": 0.32}
    policy = ThresholdClosurePolicy(
        {
            "model": "threshold_closure",
            "evaluation_interval": 1.0,
            "contingency_count_threshold": 1,
            "comm_quality_min": 0.45,
        }
    )
    decisions = policy.evaluate(
        PolicyContext(
            time_s=10.0,
            network=network,
            element_states={},
            environment_model=CorridorEnvironmentModel(),
        )
    )
    closed = {
        decision.target_id
        for decision in decisions
        if decision.kind == "close_element" and decision.target_kind == "corridor"
    }
    assert "C2" in closed
    assert "C1" not in closed and "C3" not in closed
