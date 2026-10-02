"""Behavioral contract tests for the runtime behind the public ACI facade.

These tests intentionally exercise :class:`AirspaceSimulation` directly.  The
facade's naming/dispatch contract is covered separately; this module checks
that commands have real stateful effects and that clearing an ACI overlay
returns control to the operation strategy (or to the built-in baseline).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from loft.config import settings
from loft.config.operation_strategy import resolve_operation_strategy_configs
from loft.core.infrastructure import Corridor, Node, NodeType
from loft.core.network import AirspaceNetwork
from loft.runtime.runner import SimulationSession
from loft.runtime.simulation import AirspaceSimulation


def _minimal_network():
    """A small 3-D VP -> controlled junction -> waypoint -> VP network."""

    network = AirspaceNetwork()
    nodes = {
        "A": Node("A", 0.0, 0.0, NodeType.VERTIPORT, z=0.0, pad_count=2),
        "J": Node(
            "J",
            300.0,
            0.0,
            NodeType.INTERSECTION,
            z=50.0,
            access_controlled=True,
        ),
        "W": Node("W", 600.0, 0.0, NodeType.WAYPOINT, z=50.0),
        "B": Node("B", 900.0, 0.0, NodeType.VERTIPORT, z=0.0, pad_count=2),
    }
    for node in nodes.values():
        network._register_node(node)

    corridors = {
        "C1": Corridor(
            "C1",
            nodes["A"],
            nodes["J"],
            waypoints=[(0.0, 0.0, 0.0), (80.0, 0.0, 50.0), (300.0, 0.0, 50.0)],
            speed_mps=10.0,
            min_headway=90.0,
            control_rule="newell",
        ),
        "C2": Corridor(
            "C2",
            nodes["J"],
            nodes["W"],
            waypoints=[(300.0, 0.0, 50.0), (600.0, 0.0, 50.0)],
            speed_mps=10.0,
            min_headway=90.0,
            control_rule="newell",
        ),
        "C3": Corridor(
            "C3",
            nodes["W"],
            nodes["B"],
            waypoints=[(600.0, 0.0, 50.0), (820.0, 0.0, 50.0), (900.0, 0.0, 0.0)],
            speed_mps=10.0,
            min_headway=90.0,
            control_rule="newell",
        ),
    }
    for corridor in corridors.values():
        network._register_corridor(corridor)
    network.compute_airspace_zones()
    return network, nodes, corridors


def _add_alternate_route(network, nodes):
    """Add a second J -> VP-B path that shares the active first corridor."""
    waypoint = Node("W_ALT", 600.0, 120.0, NodeType.WAYPOINT, z=60.0)
    network._register_node(waypoint)
    corridors = {
        "C_ALT_2": Corridor(
            "C_ALT_2",
            nodes["J"],
            waypoint,
            waypoints=[(300.0, 0.0, 50.0), (600.0, 120.0, 60.0)],
            speed_mps=8.0,
            min_headway=90.0,
        ),
        "C_ALT_3": Corridor(
            "C_ALT_3",
            waypoint,
            nodes["B"],
            waypoints=[(600.0, 120.0, 60.0), (900.0, 0.0, 0.0)],
            speed_mps=8.0,
            min_headway=90.0,
        ),
    }
    for corridor in corridors.values():
        network._register_corridor(corridor)
    network.compute_airspace_zones()
    return corridors


def _make_simulation():
    network, nodes, corridors = _minimal_network()
    strategic, tactical, contingency = resolve_operation_strategy_configs(
        {"input": {"operation_strategy_file": ""}}
    )
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg=strategic,
        tactical_cfg=tactical,
        contingency_cfg=contingency,
        total_duration_s=100.0,
    )
    return sim, nodes, corridors


@pytest.fixture
def runtime():
    sim, nodes, corridors = _make_simulation()
    yield sim, nodes, corridors
    sim.close()


def _submit(sim, **overrides):
    values = {
        "origin": "A",
        "destination": "B",
        "vehicle_type": "hybrid",
    }
    values.update(overrides)
    return sim.request_submit(**values)["request_id"]


def _make_dcb_runtime():
    network, nodes, corridors = _minimal_network()
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "element_centric_dcb",
            "strategy_id": "aci-dcb-contract",
            "dcb_capacity_per_hour": 3600.0,
            "dcb_capacity_window": 1.0,
            "dcb_metering_interval": 0.5,
            "max_departure_delay": 20.0,
        },
        tactical_cfg={},
        contingency_cfg={"model": "disabled"},
        total_duration_s=20.0,
    )
    return sim, nodes, corridors


def _seed_accepted_dcb_request(sim, corridors, *, release_time_s=0.5):
    request_id = sim.request_submit(
        origin="A",
        destination="B",
        vehicle_type="hybrid",
        route=list(corridors),
    )["request_id"]
    payload = sim._strategic_request_payloads[request_id]
    payload["_submitted_to_internal"] = True
    accepted = dict(payload)
    accepted["path_corridors"] = list(corridors.values())
    accepted["release_time_s"] = float(release_time_s)
    accepted["desired_departure_s"] = 0.0
    ledger_key = f"review:{request_id}"
    accepted["_committed_entries"] = [(ledger_key, float(release_time_s))]
    sim.dcb_controller._ledger[ledger_key] = [float(release_time_s)]
    sim.dcb_controller._accepted.append(accepted)
    return request_id, accepted, ledger_key


def test_optional_strategy_defaults_and_due_demand_is_observable_for_a_step(runtime):
    sim, _nodes, _corridors = runtime

    assert sim.strategic_model == ""
    assert sim.model_config == {
        "strategic": None,
        "tactical": {
            "corridor": "newell",
            "vertiport": "newell",
            "intersection": "fcfs",
        },
        "contingency": "disabled",
        "strategy_id": "",
    }

    # A deterministic due event stands in for one event emitted by any demand
    # arrival model.  It is discovered during step 1, so it must remain a
    # request for that entire step instead of becoming a vehicle immediately.
    # The aggregate fallback queue this used to poke is gone. An OD arrival
    # queue is the lightest surviving injection point: it needs two node
    # names and nothing else, where a route queue needs a real Route.
    sim._od_arrival_queues = [{
        "stream": {
            "id": "unit-demand",
            "arrival_model": "number",
            "_start_node": _nodes["A"],
            "_end_node": _nodes["B"],
        },
        "times": [0.0],
        "index": 0,
    }]
    assert sim.get_min_expected_number() == 1

    sim.step(0.2)

    assert sim.vehicle_get_ids() == []
    assert sim.request_get_pending_ids() == ["Q1"]
    request = sim.request_get_snapshot("Q1")
    assert request["effective_decision"]["source"] == "internal:none"
    assert request["state"] == "CONFIRMED"
    assert sim.get_min_expected_number() == 1

    sim.step(0.2)

    vehicle_id = sim.vehicle_get_ids()[0]
    assert sim.vehicle_get_snapshot(vehicle_id)["request_id"] == "Q1"
    assert sim.request_get_snapshot("Q1")["vehicle_id"] == vehicle_id
    assert sim.request_get_snapshot("Q1")["state"] == "ACTIVE"


def test_request_override_precedence_clear_and_cancel_ownership(runtime):
    sim, nodes, corridors = runtime
    request_id = _submit(sim)

    assert sim.request_get_snapshot(request_id)["effective_decision"]["source"] == "internal:none"

    sim.request_set_override(request_id, "hold", reason="manual review")
    assert sim.request_get_snapshot(request_id)["state"] == "HELD"
    sim.request_set_override(request_id, "delay", delay=10.0)
    assert sim.request_get_snapshot(request_id)["state"] == "DELAYED"
    assert sim.request_get_snapshot(request_id)["scheduled_departure_time"] == 10.0
    sim.request_set_override(request_id, "decline", reason="operator")
    assert sim.request_get_snapshot(request_id)["effective_decision"]["action"] == "decline"
    sim.request_set_override(request_id, "confirm")
    assert sim.request_get_snapshot(request_id)["effective_decision"]["source"] == "aci"

    # Public route arguments are ordinary lists. A route supplied by ACI is
    # part of the override and must not leak into the internal baseline after
    # clearDecisionOverride().
    sim.request_set_override(request_id, "confirm", route=["C1", "C2", "C3"])
    assert sim.request_get_snapshot(request_id)["route"] == ["C1", "C2", "C3"]
    assert sim.request_get_snapshot(request_id)["decision_override"]["route"] == [
        "C1",
        "C2",
        "C3",
    ]

    sim.request_clear_override(request_id)
    reverted = sim.request_get_snapshot(request_id)
    assert reverted["route"] == []
    assert reverted["decision_override"] is None
    assert reverted["effective_decision"]["action"] == "confirm"
    assert reverted["effective_decision"]["source"] == "internal:none"

    sim.request_cancel(request_id, reason="request owner withdrew")
    assert sim.request_get_snapshot(request_id)["effective_decision"]["action"] == "cancel"

    demand_record = sim._register_demand_request(
        {
            "start_node": nodes["A"],
            "end_node": nodes["B"],
            "requested_departure_time": 0.0,
            "path_corridors": list(corridors.values()),
            "source": "demand",
        },
        request_id="DEMAND-1",
        default_action="decline",
        default_source="internal:test",
    )
    sim.request_set_override(demand_record.request_id, "confirm")
    assert sim.request_get_snapshot("DEMAND-1")["effective_decision"]["source"] == "aci"
    sim.request_clear_override("DEMAND-1")
    assert sim.request_get_snapshot("DEMAND-1")["effective_decision"] == {
        "action": "decline",
        "source": "internal:test",
        "time": 0.0,
        "scheduled_departure_time": 0.0,
    }
    with pytest.raises(ValueError, match="only valid for requests submitted through ACI"):
        sim.request_cancel("DEMAND-1")
    sim.request_set_override("DEMAND-1", "decline", reason="operator rejection")


def test_request_route_override_masks_internal_replans_and_replans_speed_profile(runtime):
    sim, nodes, corridors = runtime
    alternate = _add_alternate_route(sim.network, nodes)
    base_route = [corridors["C1"], corridors["C2"], corridors["C3"]]
    override_route = [corridors["C1"], alternate["C_ALT_2"], alternate["C_ALT_3"]]

    request_id = _submit(
        sim,
        route=[corridor.corridor_id for corridor in base_route],
        requested_departure_time=30.0,
    )
    record = sim.request_ledger.require(request_id)
    record.speed_profile = [{"corridor_id": "C1", "max_speed_mps": 10.0}]
    record.route_id = "BASE-INITIAL"

    sim.request_set_override(
        request_id,
        "confirm",
        route=[corridor.corridor_id for corridor in override_route],
    )
    assert record.route == ["C1", "C_ALT_2", "C_ALT_3"]
    assert record.speed_profile is None
    assert record.route_id == ""

    latest_profile = [
        {"corridor_id": corridor.corridor_id, "max_speed_mps": 7.0}
        for corridor in base_route
    ]
    sim._update_scheduled_flight_request(
        SimpleNamespace(
            request_id=request_id,
            request_index=-1,
            departure_time_s=35.0,
            path_corridors=base_route,
            speed_profile=latest_profile,
            vehicle_type="hybrid",
            route_id="BASE-LATEST",
            reservations=[],
        )
    )

    # The internal planner advanced its underlay, but ACI remains effective.
    effective = sim.request_get_snapshot(request_id)
    assert effective["route"] == ["C1", "C_ALT_2", "C_ALT_3"]
    assert effective["decision_override"]["route"] == effective["route"]
    assert record.speed_profile is None
    assert record.route_id == ""

    sim.request_clear_override(request_id)
    assert record.route == ["C1", "C2", "C3"]
    assert record.path_corridors == base_route
    assert record.speed_profile == latest_profile
    assert record.route_id == "BASE-LATEST"

    # A separate live override must not reuse a profile authored for the old
    # route when the request reaches the execution boundary.
    release_id = _submit(
        sim,
        route=[corridor.corridor_id for corridor in base_route],
    )
    release_record = sim.request_ledger.require(release_id)
    release_record.speed_profile = latest_profile
    sim.request_set_override(
        release_id,
        "confirm",
        route=[corridor.corridor_id for corridor in override_route],
    )
    sim.step(0.2)
    vehicle = next(item for item in sim.drones if item.request_id == release_id)
    assert [corridor.corridor_id for corridor in vehicle.path_corridors] == [
        "C1",
        "C_ALT_2",
        "C_ALT_3",
    ]
    assert [row["corridor_id"] for row in vehicle.speed_profile] == [
        "C1",
        "C_ALT_2",
        "C_ALT_3",
    ]


def test_min_expected_counts_only_requests_that_can_still_create_a_vehicle(runtime):
    sim, _nodes, _corridors = runtime
    # The aggregate fallback queue this used to poke is gone. An OD arrival
    # queue is the lightest surviving injection point: it needs two node
    # names and nothing else, where a route queue needs a real Route.
    sim._od_arrival_queues = [{
        "stream": {
            "id": "future-demand",
            "arrival_model": "number",
            "_start_node": _nodes["A"],
            "_end_node": _nodes["B"],
        },
        "times": [5.0, 9.0],
        "index": 0,
    }]
    assert sim.get_min_expected_number() == 2

    request_id = _submit(sim, requested_departure_time=20.0)
    assert sim.get_min_expected_number() == 3

    # A declined/cancelled effective decision cannot produce a future vehicle
    # and therefore is not a SUMO-style "minimum expected" object.
    sim.request_set_override(request_id, "decline")
    assert sim.get_min_expected_number() == 2


@pytest.mark.parametrize("action", ["confirm", "delay"])
def test_dcb_respects_future_aci_schedule_and_releases_exactly_once(action):
    sim, _nodes, corridors = _make_dcb_runtime()
    try:
        request_id, accepted, ledger_key = _seed_accepted_dcb_request(
            sim,
            corridors,
            release_time_s=0.5,
        )
        stale_release = dict(accepted)

        sim.request_set_override(
            request_id,
            action,
            departure_time=1.0,
        )

        assert sim.dcb_controller._accepted == []
        assert request_id in sim.dcb_controller._suspended_by_aci
        assert sim.dcb_controller._ledger[ledger_key] == []

        sim.step(0.5)
        assert sim.drone_counter == 0
        assert sim.request_get_snapshot(request_id)["state"] in {"CONFIRMED", "DELAYED"}

        sim.step(0.5)
        assert sim.drone_counter == 1
        assert [vehicle.request_id for vehicle in sim.drones] == [request_id]
        assert request_id not in sim.dcb_controller._suspended_by_aci

        # Even a stale proposal that escaped an internal queue snapshot cannot
        # cross the finalized RequestLedger release boundary a second time.
        stale_key = f"stale:{request_id}"
        stale_release["_committed_entries"] = [(stale_key, 1.0)]
        sim.dcb_controller._ledger[stale_key] = [1.0]
        sim.dcb_controller._released.append(stale_release)
        sim._execute_flight_decisions([])
        assert sim.drone_counter == 1
        assert sim.dcb_controller._ledger[stale_key] == []
    finally:
        sim.close()


def test_dcb_finite_aci_hold_expires_back_to_current_internal_underlay():
    sim, _nodes, corridors = _make_dcb_runtime()
    try:
        request_id, _accepted, ledger_key = _seed_accepted_dcb_request(
            sim,
            corridors,
            release_time_s=0.4,
        )
        sim.request_set_override(request_id, "hold", until=0.6)
        assert sim.dcb_controller._ledger[ledger_key] == []

        sim.step(0.4)
        assert sim.drone_counter == 0
        assert request_id in sim.dcb_controller._suspended_by_aci

        sim.step(0.2)
        assert sim.drone_counter == 0
        assert sim.request_get_snapshot(request_id)["decision_override"] is None
        assert request_id not in sim.dcb_controller._suspended_by_aci
        assert [row["request_id"] for row in sim.dcb_controller._pending] == [request_id]

        sim.step(0.5)
        assert sim.drone_counter == 1
        assert [vehicle.request_id for vehicle in sim.drones] == [request_id]
    finally:
        sim.close()


def test_dcb_clear_override_resumes_remetering_and_rolls_back_old_reservation():
    sim, _nodes, corridors = _make_dcb_runtime()
    try:
        request_id, _accepted, ledger_key = _seed_accepted_dcb_request(
            sim,
            corridors,
            release_time_s=5.0,
        )
        sim.request_set_override(request_id, "hold")
        assert sim.dcb_controller._ledger[ledger_key] == []
        assert request_id in sim.dcb_controller._suspended_by_aci

        sim.request_clear_override(request_id)
        assert request_id not in sim.dcb_controller._suspended_by_aci
        assert [row["request_id"] for row in sim.dcb_controller._pending] == [request_id]

        sim.step(0.5)
        assert sim.drone_counter == 1
        assert sim.request_get_snapshot(request_id)["effective_decision"]["source"] == (
            "internal:element_centric_dcb"
        )
    finally:
        sim.close()


@pytest.mark.parametrize("action", ["decline", "cancel"])
def test_dcb_terminal_aci_decision_discards_suspended_capacity(action):
    sim, _nodes, corridors = _make_dcb_runtime()
    try:
        request_id, _accepted, ledger_key = _seed_accepted_dcb_request(
            sim,
            corridors,
            release_time_s=5.0,
        )
        if action == "cancel":
            sim.request_cancel(request_id)
        else:
            sim.request_set_override(request_id, action)

        assert sim.dcb_controller._ledger[ledger_key] == []
        assert request_id in sim.dcb_controller._suspended_by_aci
        sim.step(0.2)

        record = sim.request_ledger.require(request_id)
        assert record.execution_finalized
        assert record.status == ("CANCELLED" if action == "cancel" else "DECLINED")
        assert request_id not in sim.dcb_controller._suspended_by_aci
        assert all(
            row["request_id"] != request_id
            for queue in (
                sim.dcb_controller._pending,
                sim.dcb_controller._accepted,
                sim.dcb_controller._released,
            )
            for row in queue
        )
        assert sim.drone_counter == 0
    finally:
        sim.close()


def test_runtime_horizon_and_typed_request_values_are_strict(runtime):
    sim, _nodes, _corridors = runtime

    # The aggregate fallback queue this used to poke is gone. An OD arrival
    # queue is the lightest surviving injection point: it needs two node
    # names and nothing else, where a route queue needs a real Route.
    sim._od_arrival_queues = [{
        "stream": {
            "id": "mixed-horizon",
            "arrival_model": "number",
            "_start_node": _nodes["A"],
            "_end_node": _nodes["B"],
        },
        "times": [99.0, 100.0, 101.0],
        "index": 0,
    }]
    assert sim.get_min_expected_number() == 1

    with pytest.raises(ValueError, match="before the simulation end"):
        _submit(sim, requested_departure_time=100.0)
    with pytest.raises(ValueError, match="finite"):
        _submit(sim, requested_departure_time=float("nan"))
    with pytest.raises(ValueError, match="current simulation time"):
        _submit(sim, requested_departure_time=-1.0)
    with pytest.raises(ValueError, match="Maximum delay"):
        _submit(sim, max_delay=-1.0)
    with pytest.raises(ValueError, match="whole number"):
        _submit(sim, priority_rank=1.5)

    request_id = _submit(sim, requested_departure_time=90.0)
    assert sim.request_get_ids(status=["confirmed", "held"], source=["aci"]) == [
        request_id
    ]
    with pytest.raises(ValueError, match="before the simulation end"):
        sim.request_set_override(
            request_id,
            "confirm",
            departure_time=100.0,
        )
    with pytest.raises(ValueError, match="before the simulation end"):
        sim.request_set_override(request_id, "delay", delay=20.0)
    with pytest.raises(ValueError, match="exactly one"):
        sim.request_set_override(
            request_id,
            "delay",
            delay=1.0,
            departure_time=95.0,
        )
    with pytest.raises(ValueError, match="later than"):
        sim.request_set_override(
            request_id,
            "delay",
            departure_time=80.0,
        )
    with pytest.raises(ValueError, match="greater than"):
        sim.request_set_override(request_id, "delay", delay=0.0)
    with pytest.raises(ValueError, match="later than"):
        sim.request_set_override(request_id, "hold", until=0.0)

    with pytest.raises(ValueError, match="greater than"):
        sim.step(0.0)
    with pytest.raises(ValueError, match="finite"):
        sim.step(float("nan"))

    sim.time = 99.8
    sim.step(1.0)
    assert sim.time == pytest.approx(100.0)
    assert sim.get_min_expected_number() == 0
    with pytest.raises(ValueError, match="after the simulation horizon"):
        _submit(sim)


def test_session_snaps_floating_point_remainder_to_exact_horizon():
    fake_sim = SimpleNamespace(time=2.0 - 1e-15)
    session = SimulationSession(
        config_path=None,
        config={},
        network=None,
        buildings=None,
        map_bounds=None,
        sim=fake_sim,
        time_step=0.2,
        total_duration=2.0,
    )
    session.step()
    assert session.time == 2.0


def test_request_vehicle_identity_and_vehicle_commands_remain_safety_constrained(
    runtime, monkeypatch
):
    sim, _nodes, _corridors = runtime
    request_id = _submit(sim)
    sim.step(0.2)
    vehicle_id = sim.vehicle_get_ids()[0]
    vehicle = sim._require_vehicle(vehicle_id)

    assert sim.vehicle_get_snapshot(vehicle_id)["request_id"] == request_id

    # A high requested speed replaces only the corridor intent.  It remains
    # below internal terminal/node constraints and the physical envelope.
    sim.vehicle_set_target_speed(vehicle_id, speed=999.0)
    requested = sim.vehicle_get_snapshot(vehicle_id)
    assert requested["requested_target_speed"] == pytest.approx(999.0)
    assert requested["target_speed"] <= requested["allowed_speed"]
    assert requested["target_speed"] < 999.0
    vehicle.last_control_update_time = None
    sim.step(0.2)
    assert (
        vehicle.last_motion_target.nominal_ground_speed_ref
        <= float(settings.active.vehicle.cruise_speed) + 1e-9
    )
    assert vehicle.dynamics.true_state.airspeed <= vehicle.performance.max_airspeed + 1e-9

    sim.vehicle_hold(vehicle_id, reason="ACI test hold")
    immediate_hold = sim.vehicle_get_snapshot(vehicle_id)
    assert immediate_hold["aci_hold_active"]
    assert immediate_hold["aci_hold_reason"] == "ACI test hold"
    assert immediate_hold["effective_hold_active"]
    assert immediate_hold["effective_hold_reason"] == "ACI test hold"
    assert immediate_hold["target_speed"] == pytest.approx(0.0)
    vehicle.last_control_update_time = None
    sim.step(0.2)
    held = sim.vehicle_get_snapshot(vehicle_id)
    assert held["is_tactical_hold"]
    assert vehicle.last_motion_target.nominal_ground_speed_ref == pytest.approx(0.0)
    assert vehicle.hold_reason == "ACI test hold"
    sim.vehicle_resume(vehicle_id)
    resumed = sim.vehicle_get_snapshot(vehicle_id)
    assert not resumed["aci_hold_active"]
    assert not sim.vehicle_get_snapshot(vehicle_id)["is_tactical_hold"]

    # An ACI headway smaller than the configured safety baseline cannot lower
    # that baseline.  Patch only the perception/Newell sub-result so this
    # assertion isolates the final headway safety floor.
    sim.vehicle_set_target_headway(vehicle_id, headway=1.0)
    tactic = vehicle.corridor_tactic
    monkeypatch.setattr(
        tactic,
        "_find_closest_leader",
        lambda *_args, **_kwargs: (object(), 45.0, object()),
    )
    monkeypatch.setattr(
        tactic,
        "_newell_speed_ref",
        lambda _dt, _state, base_speed, _leader, _queue_gap: base_speed,
    )
    current = vehicle._current_corridor()
    state = SimpleNamespace(dist_on_path=0.0)
    context = {
        "corridor": current,
        "intent": SimpleNamespace(nominal_ground_speed_ref=10.0),
        "operational_input": {},
    }
    constrained = tactic.compute_speed_intent(1.0, vehicle, state, context, sim.time)
    assert constrained.along_speed_ref == pytest.approx(5.0)
    sim.vehicle_set_target_headway(vehicle_id, headway=180.0)
    more_constrained = tactic.compute_speed_intent(1.0, vehicle, state, context, sim.time)
    assert more_constrained.along_speed_ref == pytest.approx(2.5)
    sim.vehicle_clear_target_headway(vehicle_id)


def test_vehicle_slow_down_is_linear_temporary_and_safety_constrained(runtime):
    sim, _nodes, _corridors = runtime
    _submit(sim)
    sim.step(0.2)
    vehicle_id = sim.vehicle_get_ids()[0]
    vehicle = sim._require_vehicle(vehicle_id)

    # Fix a deterministic longitudinal speed at the command instant.  The
    # ramp owns only the requested target; the normal tactical safety envelope
    # is still allowed to choose a lower effective speed.
    state = vehicle.dynamics.true_state
    state.speed = 8.0
    state.groundspeed = 8.0
    state.along_path_speed = 8.0
    started_at = sim.time
    result = sim.vehicle_slow_down(vehicle_id, speed=2.0, duration=4.0)
    assert result["start_speed"] == pytest.approx(8.0)
    assert result["until"] == pytest.approx(started_at + 4.0)
    assert vehicle.current_manual_speed_command(started_at) == pytest.approx(8.0)
    assert vehicle.current_manual_speed_command(started_at + 1.0) == pytest.approx(6.5)
    assert vehicle.current_manual_speed_command(started_at + 2.0) == pytest.approx(5.0)

    initial = sim.vehicle_get_snapshot(vehicle_id)
    assert initial["requested_target_speed"] == pytest.approx(2.0)
    assert initial["target_speed"] == pytest.approx(
        min(8.0, initial["allowed_speed"])
    )

    sim.step(1.0)
    transitioned = sim.vehicle_get_snapshot(vehicle_id)
    assert transitioned["target_speed"] <= 6.5 + 1e-9
    assert transitioned["target_speed"] <= transitioned["allowed_speed"] + 1e-9

    sim.step(3.0)
    expired = sim.vehicle_get_snapshot(vehicle_id)
    assert expired["requested_target_speed"] is None
    assert vehicle.manual_speed_command is None
    assert vehicle.manual_speed_until_s is None
    assert vehicle.manual_speed_transition_start_s is None

    with pytest.raises(ValueError, match="greater than"):
        sim.vehicle_slow_down(vehicle_id, speed=2.0, duration=0.0)
    with pytest.raises(ValueError, match="finite"):
        sim.vehicle_slow_down(vehicle_id, speed=2.0, duration=float("nan"))


def test_vehicle_set_route_preserves_destination_and_rejects_truncated_route(runtime):
    sim, nodes, corridors = runtime
    alternate = _add_alternate_route(sim.network, nodes)
    request_id = _submit(sim, route=["C1", "C2", "C3"])
    sim.step(0.2)
    vehicle_id = sim.vehicle_get_ids()[0]
    vehicle = sim._require_vehicle(vehicle_id)
    assert vehicle._current_corridor() is corridors["C1"]

    with pytest.raises(ValueError, match="current destination"):
        sim.vehicle_set_route(vehicle_id, corridor_ids=["C1"])

    assert vehicle.end_node is nodes["B"]
    assert sim.request_get_snapshot(request_id)["destination"] == "B"
    assert sim.vehicle_get_snapshot(vehicle_id)["destination"] == "B"

    sim.vehicle_set_route(
        vehicle_id,
        corridor_ids=["C1", "C_ALT_2", "C_ALT_3"],
    )
    assert vehicle.path_corridors == [
        corridors["C1"],
        alternate["C_ALT_2"],
        alternate["C_ALT_3"],
    ]
    assert vehicle.end_node is nodes["B"]
    assert sim.vehicle_get_snapshot(vehicle_id)["destination"] == "B"


def test_failed_divert_leaves_route_destination_and_resources_unchanged(runtime):
    """A route command the planner rejects must not half-rewrite the vehicle."""
    sim, nodes, corridors = runtime
    # A vertiport nothing connects to: find_path yields no suffix.
    island = Node("ISLAND", 1500.0, 0.0, NodeType.VERTIPORT, z=0.0, pad_count=1)
    sim.network._register_node(island)
    _submit(sim, route=["C1", "C2", "C3"])
    sim.step(0.2)
    vehicle_id = sim.vehicle_get_ids()[0]
    vehicle = sim._require_vehicle(vehicle_id)
    assert vehicle._current_corridor() is corridors["C1"]
    before = sim.vehicle_get_snapshot(vehicle_id)
    mission_plan = vehicle.mission_plan
    held_slots = dict(vehicle._held_terminal_slots)

    with pytest.raises(ValueError, match="No routable corridor path"):
        sim.vehicle_divert(vehicle_id, vertiport_id="ISLAND")
    with pytest.raises(ValueError, match="No routable corridor path"):
        sim.vehicle_change_destination(vehicle_id, destination="ISLAND")

    assert vehicle.path_corridors == [corridors["C1"], corridors["C2"], corridors["C3"]]
    assert vehicle.end_node is nodes["B"]
    assert vehicle.mission_plan is mission_plan
    assert vehicle._held_terminal_slots == held_slots
    assert vehicle.aci_route_override is False
    after = sim.vehicle_get_snapshot(vehicle_id)
    assert after["route"] == before["route"] == ["C1", "C2", "C3"]
    assert after["destination"] == before["destination"] == "B"
    assert after["route_valid"] is True

    # The vehicle is still fully controllable afterwards.
    result = sim.vehicle_reroute(vehicle_id)
    assert result["route"] == ["C1", "C2", "C3"]


def test_closure_duration_must_be_finite_and_positive(runtime):
    sim, _nodes, _corridors = runtime
    for domain, element_id, command in (
        ("corridor", "C2", sim.corridor_close),
        ("junction", "J", sim.junction_close),
        ("vertiport", "A", sim.vertiport_close),
    ):
        before = getattr(sim, f"{domain}_get_snapshot")(element_id)
        for bad in (0.0, -1.0, float("inf")):
            with pytest.raises(ValueError, match="Closure duration"):
                command(element_id, duration=bad)
        after = getattr(sim, f"{domain}_get_snapshot")(element_id)
        assert after["closed"] is before["closed"] is False
        assert after["closure_source"] == before["closure_source"] != "aci"
        assert after["control_sources"] == before["control_sources"]


def test_runtime_speed_limit_and_hard_separation_apply_to_constant_speed(runtime):
    sim, _nodes, _corridors = runtime
    request_id = _submit(sim)
    sim.step(0.2)
    vehicle = sim._require_vehicle(sim.vehicle_get_ids()[0])
    assert vehicle.request_id == request_id
    corridor = vehicle._current_corridor()
    tactic = vehicle.corridor_tactic
    estimated = SimpleNamespace(dist_on_path=0.0)
    context = {
        "corridor": corridor,
        "intent": SimpleNamespace(nominal_ground_speed_ref=12.0),
        "operational_input": {"control_rule": "constant_speed"},
    }

    sim.corridor_set_speed_restriction(corridor.corridor_id, speed=0.5)
    limited = tactic.compute_speed_intent(0.2, vehicle, estimated, context, sim.time)
    assert limited.along_speed_ref == pytest.approx(0.5)

    # The open-loop tactical baseline cannot disable the authoritative
    # same-corridor separation floor.
    sim.corridor_clear_speed_restriction(corridor.corridor_id)
    vehicle.dynamics.true_state.dist_on_path = 0.0
    stopped_leader = SimpleNamespace(
        state="CRUISE",
        dynamics=SimpleNamespace(
            true_state=SimpleNamespace(
                dist_on_path=45.0,
                along_path_speed=0.0,
                groundspeed=0.0,
                speed=0.0,
            )
        ),
    )
    corridor.active_drones = [vehicle, stopped_leader]
    guarded = tactic.compute_speed_intent(0.2, vehicle, estimated, context, sim.time)
    assert guarded.along_speed_ref == pytest.approx(0.0)
    assert guarded.hold_reason == "hard separation floor"


def test_corridor_overlays_clear_back_to_the_captured_baseline(runtime):
    sim, _nodes, corridors = runtime
    corridor = corridors["C2"]
    baseline = sim.corridor_get_snapshot("C2")

    sim.corridor_set_speed_restriction("C2", speed=6.0)
    assert sim.corridor_get_snapshot("C2")["speed_limit"] == 6.0
    sim.corridor_clear_speed_restriction("C2")
    assert sim.corridor_get_snapshot("C2")["speed_limit"] == baseline["speed_limit"]

    sim.corridor_set_capacity("C2", capacity_veh_per_hour=123.0)
    assert sim.corridor_get_snapshot("C2")["capacity_veh_per_hour"] == 123.0
    sim.corridor_clear_capacity("C2")
    assert sim.corridor_get_snapshot("C2")["capacity_veh_per_hour"] == baseline[
        "capacity_veh_per_hour"
    ]

    sim.corridor_set_tactical_rule("C2", rule="constant_speed")
    assert sim.corridor_get_snapshot("C2")["tactical_rule"] == "constant_speed"
    sim.corridor_clear_tactical_rule("C2")
    assert sim.corridor_get_snapshot("C2")["tactical_rule"] == "newell"

    # open() is an explicit ACI open override.  clearClosureOverride() must
    # restore the pre-ACI internal closure rather than silently keeping open.
    corridor.closed_until_s = 25.0
    corridor.closure_reason = "internal contingency"
    sim.corridor_open("C2", reason="ACI open")
    assert not sim.corridor_get_snapshot("C2")["closed"]
    sim.corridor_clear_closure_override("C2")
    restored = sim.corridor_get_snapshot("C2")
    assert restored["closed"]
    assert restored["closure_reason"] == "internal contingency"

    sim.corridor_close("C2", duration=5.0, reason="ACI close")
    assert sim.corridor_get_snapshot("C2")["closed"]
    sim.corridor_open("C2")
    assert not sim.corridor_get_snapshot("C2")["closed"]
    sim.corridor_clear_closure_override("C2")
    assert sim.corridor_get_snapshot("C2")["closure_reason"] == "internal contingency"

    # The internal underlay is dynamic.  A contingency decision made while
    # ACI is masking the corridor must become visible when ACI later clears.
    corridor.closed_until_s = 0.0
    corridor.closure_reason = ""
    sim.corridor_open("C2", reason="temporary ACI reopening")
    internal_close = SimpleNamespace(
        kind="close_element",
        target_kind="corridor",
        target_id="C2",
        params={"duration_s": 50.0, "reason": "new internal contingency"},
        policy="threshold_closure",
    )
    applied = sim.netops.element_manager.apply_decisions([internal_close], sim.time)
    sim._capture_internal_element_underlay(applied)
    sim._enforce_aci_element_overrides()
    assert not sim.corridor_get_snapshot("C2")["closed"]
    sim.corridor_clear_closure_override("C2")
    current_internal = sim.corridor_get_snapshot("C2")
    assert current_internal["closed_until"] == pytest.approx(50.0)
    assert current_internal["closure_reason"] == "new internal contingency"


def test_junction_vertiport_and_environment_overlays_clear_to_baseline(runtime):
    sim, _nodes, _corridors = runtime

    assert sim.junction_get_snapshot("J")["tactical_rule"] == "fcfs"
    sim.junction_set_tactical_rule("J", rule="uncontrolled")
    assert sim.junction_get_snapshot("J")["tactical_rule"] == "uncontrolled"
    sim.junction_clear_tactical_rule("J")
    assert sim.junction_get_snapshot("J")["tactical_rule"] == "fcfs"

    assert sim.vertiport_get_snapshot("A")["pad_capacity"] == 2
    assert sim.vertiport_get_snapshot("A")["tactical_rule"] == "newell"
    sim.vertiport_set_pad_capacity("A", capacity=4)
    sim.vertiport_set_tactical_rule("A", rule="constant_speed")
    assert sim.vertiport_get_snapshot("A")["pad_capacity"] == 4
    assert sim.vertiport_get_snapshot("A")["tactical_rule"] == "constant_speed"
    sim.vertiport_clear_pad_capacity("A")
    sim.vertiport_clear_tactical_rule("A")
    assert sim.vertiport_get_snapshot("A")["pad_capacity"] == 2
    assert sim.vertiport_get_snapshot("A")["tactical_rule"] == "newell"

    baseline = sim.environment_get_snapshot()
    sim.environment_set_override(mean_wind_x=3.0, base_visibility_quality=0.7)
    overridden = sim.environment_get_snapshot()
    assert overridden["mean_wind_x"] == 3.0
    assert overridden["base_visibility_quality"] == 0.7
    assert overridden["control_source"] == "aci"
    sim.environment_clear_override(parameter_names=["mean_wind_x"])
    partly_cleared = sim.environment_get_snapshot()
    assert partly_cleared["mean_wind_x"] == baseline["mean_wind_x"]
    assert partly_cleared["control_source"] == "aci"
    sim.environment_clear_override(parameter_names=["base_visibility_quality"])
    assert sim.environment_get_snapshot() == baseline


def test_invalid_element_and_environment_commands_are_atomic(runtime):
    sim, _nodes, _corridors = runtime
    original_corridor = sim.corridor_get_snapshot("C2")
    with pytest.raises(ValueError, match="finite"):
        sim.corridor_close("C2", duration=float("nan"))
    unchanged_corridor = sim.corridor_get_snapshot("C2")
    assert unchanged_corridor["closed"] == original_corridor["closed"]
    assert unchanged_corridor["effective_restriction"] == original_corridor[
        "effective_restriction"
    ]
    assert unchanged_corridor["closure_source"] == original_corridor["closure_source"]

    sim.environment_set_override(mean_wind_x=3.0, base_nav_quality=0.8)
    before_failed_clear = sim.environment_get_snapshot()
    with pytest.raises(ValueError, match="Unknown environment"):
        sim.environment_clear_override(
            parameter_names=["mean_wind_x", "not_a_parameter"]
        )
    assert sim.environment_get_snapshot() == before_failed_clear


def test_single_element_snapshots_resolved_config_and_waypoint_taxonomy(runtime):
    sim, _nodes, _corridors = runtime

    corridor = sim.corridor_get_snapshot("C1")
    junction = sim.junction_get_snapshot("J")
    vertiport = sim.vertiport_get_snapshot("A")
    assert corridor["id"] == "C1"
    assert corridor["shape_3d"][0] == [0.0, 0.0, 0.0]
    assert junction["id"] == "J" and junction["element_kind"] == "junction"
    assert vertiport["id"] == "A" and vertiport["element_kind"] == "vertiport"

    snapshot = sim.get_snapshot()
    waypoint = next(row for row in snapshot["nodes"] if row["id"] == "W")
    assert waypoint["node_type"] == "waypoint"
    assert waypoint["element_kind"] == "waypoint"
    assert "W" not in sim.junction_get_ids()
    assert "W" not in sim.vertiport_get_ids()
    # The retired corridor_type label never reached the read model, and no
    # behavior, so it is not exposed in the read model at all.
    assert all("corridor_type" not in row for row in snapshot["corridors"])

    resolved = sim.get_resolved_configuration()["operation_strategy"]
    assert resolved["strategy_id"] == ""
    assert resolved["strategic"]["model"] == ""
    assert resolved["tactical"]["corridor_model"] == "newell"
    assert resolved["tactical"]["intersection_model"] == "fcfs"
    assert resolved["contingency"]["model"] == "disabled"


def test_snapshots_resolve_module_tactical_defaults_and_aci_clear_reveals_them():
    network, nodes, corridors = _minimal_network()
    for corridor in corridors.values():
        corridor.control_rule = None
    nodes["J"].priority_rule = None
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={"model": ""},
        tactical_cfg={
            "corridor_model": "idm",
            "intersection_model": "uncontrolled",
            "vertiport_model": "constant_speed",
        },
        contingency_cfg={"model": "disabled"},
        total_duration_s=10.0,
    )
    try:
        assert sim.corridor_get_snapshot("C2")["tactical_rule"] == "idm"
        assert sim.junction_get_snapshot("J")["tactical_rule"] == "uncontrolled"
        assert sim.vertiport_get_snapshot("A")["tactical_rule"] == "constant_speed"

        sim.corridor_set_tactical_rule("C2", rule="newell")
        sim.junction_set_tactical_rule("J", rule="fcfs")
        sim.vertiport_set_tactical_rule("A", rule="idm")
        assert sim.corridor_get_snapshot("C2")["tactical_rule"] == "newell"
        assert sim.junction_get_snapshot("J")["tactical_rule"] == "fcfs"
        assert sim.vertiport_get_snapshot("A")["tactical_rule"] == "idm"

        sim.corridor_clear_tactical_rule("C2")
        sim.junction_clear_tactical_rule("J")
        sim.vertiport_clear_tactical_rule("A")
        assert corridors["C2"].control_rule is None
        assert nodes["J"].priority_rule is None
        assert nodes["A"].terminal_control_rule is None
        assert sim.corridor_get_snapshot("C2")["tactical_rule"] == "idm"
        assert sim.junction_get_snapshot("J")["tactical_rule"] == "uncontrolled"
        assert sim.vertiport_get_snapshot("A")["tactical_rule"] == "constant_speed"
    finally:
        sim.close()


def test_corridor_capacity_read_model_uses_active_strategic_envelope():
    network, _nodes, corridors = _minimal_network()
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "element_centric_dcb",
            "dcb_capacity_per_hour": "x0.5",
            "strategy_id": "capacity-read-model",
        },
        tactical_cfg={},
        contingency_cfg={"model": "disabled"},
        total_duration_s=10.0,
    )
    try:
        analytic = 3600.0 * corridors["C1"].speed_mps / corridors["C1"].min_headway
        snapshot = sim.corridor_get_snapshot("C1")
        assert snapshot["capacity_veh_per_hour"] == pytest.approx(0.5 * analytic)
        assert snapshot["capacity_source"] == "operation_strategy"
    finally:
        sim.close()
    json.dumps(snapshot)


def test_vertiport_snapshot_exposes_request_linked_reservations_when_present(runtime):
    sim, nodes, corridors = runtime
    record = sim._register_demand_request(
        {
            "start_node": nodes["A"],
            "end_node": nodes["B"],
            "requested_departure_time": 10.0,
            "path_corridors": list(corridors.values()),
            "source": "demand",
        },
        request_id="RESERVED-1",
        scheduled_departure_time_s=10.0,
    )
    sim._scheduled_flights.append(
        SimpleNamespace(
            request_id=record.request_id,
            reservations=[
                # Internal scheduler reservation shape (still unit-suffixed);
                # the ACI read model below is the renamed public form.
                {
                    "resource": "vertiport:A:pads",
                    "terminal_role": "departure",
                    "start_s": 8.0,
                    "end_s": 12.0,
                    "protected_start_s": 7.0,
                    "protected_end_s": 13.0,
                }
            ],
        )
    )

    vertiport = sim.vertiport_get_snapshot("A")
    assert vertiport["reservations"] == [
        {
            "request_id": "RESERVED-1",
            "vehicle_id": "",
            "resource_id": "vertiport:A:pads",
            "role": "departure",
            "start": 8.0,
            "end": 12.0,
            "protected_start": 7.0,
            "protected_end": 13.0,
        }
    ]
    assert any(
        zone["role"] == "departure" and zone["corridor_id"] == "C1"
        for zone in vertiport["terminal_zones"]
    )
