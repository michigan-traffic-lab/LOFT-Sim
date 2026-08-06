"""RequestLedger integration contracts for static and rolling 4-D models."""

from __future__ import annotations

from pathlib import Path

import pytest

from loft.core.network import AirspaceNetwork
from loft.mission.preflight_scheduler import Preflight4DScheduler
from loft.runtime.simulation import AirspaceSimulation


NETWORK_PATH = (
    Path(__file__).parents[1]
    / "example"
    / "scenarios"
    / "default"
    / "network"
    / "airspace_network_enriched.osm"
)


@pytest.fixture
def network():
    value, _, _ = AirspaceNetwork.load_osm(str(NETWORK_PATH))
    return value


def _fixed_request_generator(monkeypatch, *, count: int, same_endpoint=False):
    """Replace stochastic demand with stable simultaneous request instances."""

    def generate(self, **_kwargs):
        requests = []
        if count:
            start_node, end_node = self.od_pairs[0]
            if same_endpoint:
                end_node = start_node
            for index in range(count):
                request = self._request(
                    index,
                    0.0,
                    start_node,
                    end_node,
                    vehicle_type="quadrotor",
                )
                request["request_id"] = f"Q4D{index + 1}"
                requests.append(request)
        self.last_generated_requests = list(requests)
        self.last_request_count = len(requests)
        self.last_priority_request_count = sum(
            1 for request in requests if request["priority_rank"] > 0
        )
        self.last_generation_time_s = 0.0
        return requests

    monkeypatch.setattr(Preflight4DScheduler, "generate_requests", generate)


def _node_id(node):
    return str(node.node_id)


def _two_nodes(sim):
    """A real OD pair of the loaded network, for injecting an OD arrival."""
    return sim.vertiport_od_pairs[0]


def test_static_4d_registers_scheduled_and_rejected_requests(monkeypatch, network):
    _fixed_request_generator(monkeypatch, count=2)
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "4d_volume",
            "planning_horizon": 60.0,
            "max_departure_delay": 0.0,
        },
        total_duration_s=60.0,
    )
    try:
        assert sim.requested_count == 2
        assert sim.request_get_ids() == ["Q4D1", "Q4D2"]
        snapshots = sim.request_get_snapshot()
        scheduled = next(row for row in snapshots if row["state"] == "CONFIRMED")
        rejected = next(row for row in snapshots if row["state"] == "DECLINED")

        assert scheduled["route"]
        assert scheduled["reservations"]
        assert scheduled["effective_decision"]["source"] == "internal:4d_volume"
        assert rejected["vehicle_id"] == ""
        assert sim.get_min_expected_number() == 1

        # Both defaults remain overrideable before the first execution step.
        sim.request_set_override(scheduled["id"], "hold", reason="ACI review")
        sim.request_set_override(rejected["id"], "confirm")
        assert sim.get_min_expected_number() == 2
        sim.step(0.2)

        assert sim.request_get_snapshot(scheduled["id"])["state"] == "HELD"
        assert sim.request_get_snapshot(rejected["id"])["state"] == "ACTIVE"
        assert [vehicle.request_id for vehicle in sim.drones] == [rejected["id"]]
        # The internal rejection was counted once at planning time, not again
        # when the ledger executed the overridden request.
        assert sim.rejected_request_count == 1
    finally:
        sim.close()


def test_rolling_4d_overrides_and_commits_update_records_in_place(
    monkeypatch, network
):
    _fixed_request_generator(monkeypatch, count=3)
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "4d_volume_opt",
            "planning_horizon": 30.0,
            "fourd_replan_interval": 1.0,
            "fourd_announce_lead": 30.0,
            "fourd_commit_horizon": 1000.0,
            "fourd_optimize_iterations": 1,
            "fourd_optimize_patience": 1,
        },
        total_duration_s=30.0,
    )
    try:
        assert sim.request_get_ids() == ["Q4D1", "Q4D2", "Q4D3"]
        assert all(
            sim.request_get_snapshot(request_id)["state"] == "PENDING"
            for request_id in sim.request_get_ids()
        )
        # All rolling requests are already represented by the ledger; they
        # must not also be counted from the scheduler's private pending list.
        assert sim.get_min_expected_number() == 3

        sim.request_set_override("Q4D1", "hold", reason="manual review")
        sim.request_set_override("Q4D2", "decline", reason="operator decision")
        assert sim.get_min_expected_number() == 2
        sim.step(0.2)

        assert sim.request_get_snapshot("Q4D1")["state"] == "HELD"
        assert sim.request_get_snapshot("Q4D2")["state"] == "DECLINED"
        assert sim.request_get_snapshot("Q4D3")["state"] == "ACTIVE"
        assert len(sim.request_get_ids()) == 3
        assert len(sim._scheduled_flights) == 1
        assert sim._scheduled_flights[0].request_id == "Q4D3"

        # Replacing hold with delay keeps Q4D1 outside the internal optimizer;
        # it is released exactly once by the ACI override at the requested time.
        sim.request_clear_override("Q4D1")
        sim.request_set_override("Q4D1", "delay", departure_time=2.0)
        while sim.time < 3.2:
            sim.step(0.2)

        active_request_ids = [vehicle.request_id for vehicle in sim.drones]
        assert sorted(active_request_ids) == ["Q4D1", "Q4D3"]
        assert len(active_request_ids) == len(set(active_request_ids))
        assert len(sim.request_get_ids()) == sim.requested_count == 3
        assert sim.planned_count == 2
        assert sim._rolling_4d._pending == []
    finally:
        sim.close()


def test_rolling_4d_marks_unroutable_request_as_internal_decline(
    monkeypatch, network
):
    _fixed_request_generator(monkeypatch, count=1, same_endpoint=True)
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "4d_volume_opt",
            "planning_horizon": 30.0,
            "fourd_replan_interval": 1.0,
            "fourd_announce_lead": 30.0,
            "fourd_optimize_iterations": 1,
        },
        total_duration_s=30.0,
    )
    try:
        sim.step(0.2)
        request = sim.request_get_snapshot("Q4D1")
        assert request["state"] == "DECLINED"
        assert request["effective_decision"]["source"] == "internal:4d_volume_opt"
        assert sim.rejected_request_count == 1
        assert sim._rolling_4d.rejected_count == 1
        assert sim._rolling_4d._pending == []
        assert sim.get_min_expected_number() == 0
    finally:
        sim.close()


def test_aci_submit_joins_rolling_4d_without_duplicate_request(
    monkeypatch, network
):
    _fixed_request_generator(monkeypatch, count=0)
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "4d_volume_opt",
            "planning_horizon": 30.0,
            "fourd_replan_interval": 1.0,
            "fourd_announce_lead": 30.0,
            "fourd_commit_horizon": 1000.0,
            "fourd_optimize_iterations": 1,
        },
        total_duration_s=30.0,
    )
    try:
        start_node, end_node = sim.vertiport_od_pairs[0]
        request_id = sim.request_submit(
            origin=_node_id(start_node),
            destination=_node_id(end_node),
        )["request_id"]
        assert sim.request_get_snapshot(request_id)["state"] == "PENDING"
        assert len(sim._rolling_4d._pending) == 1

        sim.step(0.2)

        assert sim.request_get_ids() == [request_id]
        assert sim.request_get_snapshot(request_id)["state"] == "ACTIVE"
        assert sim._scheduled_flights[0].request_id == request_id
        assert sim.requested_count == sim.planned_count == 1
    finally:
        sim.close()


def test_aci_submit_to_frozen_batch_4d_requires_explicit_decision(
    monkeypatch, network
):
    _fixed_request_generator(monkeypatch, count=0)
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={"model": "4d_volume", "planning_horizon": 30.0},
        total_duration_s=30.0,
    )
    try:
        start_node, end_node = sim.vertiport_od_pairs[0]
        request_id = sim.request_submit(
            origin=_node_id(start_node),
            destination=_node_id(end_node),
        )["request_id"]
        sim.step(0.2)
        assert sim.request_get_snapshot(request_id)["state"] == "PENDING"
        assert sim.drones == []

        sim.request_set_override(request_id, "confirm")
        sim.step(0.2)
        assert sim.request_get_snapshot(request_id)["state"] == "ACTIVE"
        assert [vehicle.request_id for vehicle in sim.drones] == [request_id]
    finally:
        sim.close()


def test_demand_payload_preserves_desired_departure_time(network):
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={},
        total_duration_s=30.0,
    )
    try:
        start_node, end_node = sim.vertiport_od_pairs[0]
        record = sim._register_demand_request(
            {
                "start_node": start_node,
                "end_node": end_node,
                "desired_departure_s": 17.5,
                "source": "demand",
            },
            count_request=False,
        )
        assert record.requested_departure_time_s == 17.5
        assert record.scheduled_departure_time_s == 17.5
    finally:
        sim.close()


def test_capacity_meter_preserves_due_event_departure_time(network):
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "capacity_limited_departure",
            "default_capacity_per_hour": 3600.0,
            "burst_window": 1.0,
        },
        total_duration_s=30.0,
    )
    try:
        # The aggregate fallback queue this used to poke is gone. An OD arrival
        # queue is the lightest surviving injection point: two nodes of the
        # loaded network and a single due time.
        origin, destination = _two_nodes(sim)
        sim._od_arrival_queues = [
            {
                "stream": {
                    "id": "fractional-demand",
                    "arrival_model": "number",
                    "_start_node": origin,
                    "_end_node": destination,
                },
                "times": [0.25],
                "index": 0,
            }
        ]
        sim.time = 1.0
        sim.capacity_departure_controller._generate_requests(sim, dt=1.0)

        request_id = sim.request_get_ids()[0]
        snapshot = sim.request_get_snapshot(request_id)
        pending = sim.capacity_departure_controller.pending[0]
        assert snapshot["requested_departure_time"] == pytest.approx(0.25)
        assert snapshot["scheduled_departure_time"] == pytest.approx(0.25)
        assert pending.desired_departure_time_s == pytest.approx(0.25)
    finally:
        sim.close()


def test_static_4d_max_flights_is_observable_admission_cap(monkeypatch, network):
    _fixed_request_generator(monkeypatch, count=3)
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "4d_volume",
            "planning_horizon": 60.0,
            "max_departure_delay": 300.0,
            "max_flights": 1,
        },
        total_duration_s=60.0,
    )
    try:
        assert sim.requested_count == len(sim.request_get_ids()) == 3
        assert sim.planned_count == 1
        assert sim.rejected_request_count == 2
        declined = [
            row for row in sim.request_get_snapshot() if row["state"] == "DECLINED"
        ]
        assert len(declined) == 2
        assert all(
            "admission cap max_flights=1" in row["effective_decision"]["reason"]
            for row in declined
        )
    finally:
        sim.close()


def test_static_4d_planning_window_does_not_truncate_demand(
    monkeypatch, network
):
    observed_generation_horizons = []

    def generate(self, **kwargs):
        observed_generation_horizons.append(kwargs["planning_horizon"])
        start_node, end_node = self.od_pairs[0]
        requests = []
        for index, desired_departure in enumerate((1.0, 20.0)):
            request = self._request(
                index,
                desired_departure,
                start_node,
                end_node,
                vehicle_type="quadrotor",
            )
            request["request_id"] = f"Q4D{index + 1}"
            requests.append(request)
        self.last_generated_requests = list(requests)
        self.last_request_count = len(requests)
        self.last_priority_request_count = 0
        self.last_generation_time_s = 0.0
        return requests

    monkeypatch.setattr(Preflight4DScheduler, "generate_requests", generate)
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "4d_volume",
            "planning_horizon": 10.0,
            "max_departure_delay": 300.0,
        },
        total_duration_s=30.0,
    )
    try:
        assert observed_generation_horizons == [30.0]
        assert sim.requested_count == len(sim.request_get_ids()) == 2
        outside = sim.request_get_snapshot("Q4D2")
        assert outside["state"] == "DECLINED"
        assert "outside the configured 4D planning horizon" in (
            outside["effective_decision"]["reason"]
        )
    finally:
        sim.close()


def test_capacity_meter_max_flights_declines_all_excess_due_requests(
    network,
):
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "capacity_limited_departure",
            "max_flights": 1,
            "default_capacity_per_hour": 3600.0,
            "burst_window": 1.0,
        },
        total_duration_s=30.0,
    )
    try:
        origin, destination = _two_nodes(sim)
        sim._od_arrival_queues = [
            {
                "stream": {
                    "id": "same-step-demand",
                    "arrival_model": "number",
                    "_start_node": origin,
                    "_end_node": destination,
                },
                "times": [0.1, 0.2, 0.3],
                "index": 0,
            }
        ]
        sim.time = 1.0
        sim.capacity_departure_controller._generate_requests(sim, dt=1.0)

        assert sim.requested_count == len(sim.request_get_ids()) == 3
        assert len(sim.capacity_departure_controller.pending) == 1
        assert sim.rejected_request_count == 2
        declined = [
            row for row in sim.request_get_snapshot() if row["state"] == "DECLINED"
        ]
        assert len(declined) == 2
        assert all(
            "admission cap max_flights=1" in row["effective_decision"]["reason"]
            for row in declined
        )
        assert sim._od_arrival_queues[0]["index"] == 3
    finally:
        sim.close()


def test_dcb_max_flights_declines_all_excess_due_requests(network):
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "element_centric_dcb",
            "max_flights": 1,
            "dcb_capacity_per_hour": 100000.0,
            "dcb_metering_interval": 1.0,
        },
        total_duration_s=30.0,
    )
    try:
        origin, destination = _two_nodes(sim)
        sim._od_arrival_queues = [
            {
                "stream": {
                    "id": "same-step-dcb-demand",
                    "arrival_model": "number",
                    "_start_node": origin,
                    "_end_node": destination,
                },
                "times": [0.1, 0.2, 0.3],
                "index": 0,
            }
        ]

        # The first step registers every due demand instance.  The next
        # policy cycle submits all three to DCB, where only one is admitted.
        sim.step(1.0)
        assert sim.requested_count == len(sim.request_get_ids()) == 3
        sim.step(0.2)

        declined = [
            row for row in sim.request_get_snapshot() if row["state"] == "DECLINED"
        ]
        assert len(declined) == 2
        assert all(
            "admission cap max_flights=1" in row["effective_decision"]["reason"]
            for row in declined
        )
        assert sim.dcb_controller.admitted_count == 1
        assert sim.dcb_controller.admission_rejected_count == 2
        assert sim.rejected_request_count == 2
        assert sim._od_arrival_queues[0]["index"] == 3
    finally:
        sim.close()


def test_rolling_4d_max_flights_declines_visible_excess(monkeypatch, network):
    _fixed_request_generator(monkeypatch, count=3)
    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.0,
        strategic_planning_cfg={
            "model": "4d_volume_opt",
            "planning_horizon": 30.0,
            "max_flights": 1,
            "fourd_replan_interval": 1.0,
            "fourd_announce_lead": 30.0,
            "fourd_commit_horizon": 1000.0,
            "fourd_optimize_iterations": 1,
            "fourd_optimize_patience": 1,
        },
        total_duration_s=30.0,
    )
    try:
        assert sim.requested_count == len(sim.request_get_ids()) == 3
        sim.step(0.2)

        states = [row["state"] for row in sim.request_get_snapshot()]
        assert states.count("ACTIVE") == 1
        assert states.count("DECLINED") == 2
        assert sim.planned_count == 1
        assert sim.rejected_request_count == 2
        assert sim._rolling_4d._pending == []
    finally:
        sim.close()
