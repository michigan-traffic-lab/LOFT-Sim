"""ACI read paths on a real session with traffic in the air.

One ``aci.start()`` session on the bundled default scenario carries two flying
vehicles, a confirmed future request and a declined one. The tests below only
read it, which is why it is shared: they check that the request summaries agree
with the per-request records, that default, override and effective decisions
stay apart, that every documented vehicle getter returns the snapshot field it
wraps (a wrong key name would otherwise go unnoticed), and that corridor
density is live occupancy per kilometre.
"""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "example" / "scenarios" / "default" / "config"
EMPTY_DEMAND = CONFIG_DIR / "demand_config_empty.xml"


#: Each documented vehicle getter and the snapshot field it reads.
VEHICLE_GETTERS = {
    "getRequestID": "request_id",
    "getType": "vehicle_type",
    "getState": "state",
    "getFlightPhase": "flight_phase",
    "getPosition3D": "position",
    "getVelocity": "velocity",
    "getSpeed": "speed",
    "getVerticalSpeed": "vertical_speed",
    "getAcceleration": "acceleration",
    "getHeading": "heading",
    "getCurrentCorridorID": "current_corridor_id",
    "getNextCorridorID": "next_corridor_id",
    "getDistanceOnElement": "distance_on_element",
    "getRoute": "route",
    "getRouteIndex": "route_index",
    "getRouteValid": "route_valid",
    "getOrigin": "origin",
    "getDestination": "destination",
    "getRemainingDistance": "remaining_distance",
    "getRequestedDepartureTime": "requested_departure_time",
    "getActualDepartureTime": "actual_departure_time",
    "getDepartureDelay": "departure_delay",
    "getETA": "eta",
    "getLeaderID": "leader_id",
    "getFollowerID": "follower_id",
    "getTimeHeadway": "time_headway",
    "getSpaceHeadway": "space_headway",
    "getAllowedSpeed": "allowed_speed",
    "getTargetSpeed": "target_speed",
    "getRequestedTargetSpeed": "requested_target_speed",
    "getBaselineSpeed": "baseline_speed",
    "getControlSource": "control_source",
    "getStopped": "stopped",
    "getWaitingTime": "waiting_time",
    "getEnergyConsumption": "energy_consumed",
    "getSOC": "soc",
    "getPower": "current_power",
}


@pytest.fixture(scope="module")
def traffic(hermetic_default_config):
    from loft import aci
    from loft.config import settings

    # The conftest restores the active settings around each test; this
    # session outlives one test, so it restores them itself on the way out.
    saved_root = settings.active._root
    saved_config = os.environ.get("LOFT_SIM_CONFIG")
    aci.start(
        config_file=str(hermetic_default_config),
        gui=False,
        demand_file=str(EMPTY_DEMAND),
        total_duration=60.0,
    )
    try:
        submit = aci.request.submit
        flying = [
            submit(origin="M-Air", destination="Michigan Medicine", requested_departure_time=0.0),
            submit(origin="Michigan Medicine", destination="M-Air", requested_departure_time=0.0),
        ]
        later = submit(origin="North Campus", destination="Central Campus", requested_departure_time=50.0)
        refused = submit(origin="Central Campus", destination="North Campus", requested_departure_time=10.0)
        aci.request.decline(refused["request_id"], reason="declined by test")
        for _ in range(100):  # 20 s: both vehicles airborne, nothing else released
            aci.simulationStep()
        yield aci, {
            "flying": [row["request_id"] for row in flying],
            "later": later["request_id"],
            "refused": refused["request_id"],
        }
    finally:
        aci.close()
        settings.active._replace(saved_root)
        if saved_config is None:
            os.environ.pop("LOFT_SIM_CONFIG", None)
        else:
            os.environ["LOFT_SIM_CONFIG"] = saved_config


def test_request_summaries_agree_with_the_request_records(traffic):
    aci, _requests = traffic
    ids = aci.request.getIDList()
    states = Counter(aci.request.getState(rid).lower() for rid in ids)
    assert states == Counter({"active": 2, "confirmed": 1, "declined": 1})

    summary = aci.request.getSummary()
    assert summary == {"total": len(ids), **states}
    assert aci.request.getCount() == summary["total"] == 4

    od_rows = aci.request.getODSummary()
    assert sum(row["count"] for row in od_rows) == 4
    for row in od_rows:
        matching = [
            rid for rid in ids
            if (aci.request.getOrigin(rid), aci.request.getDestination(rid))
            == (row["origin"], row["destination"])
        ]
        assert row["count"] == len(matching)
        assert row["states"] == dict(Counter(aci.request.getState(r).lower() for r in matching))


def test_request_decisions_keep_default_override_and_history_apart(traffic):
    aci, requests = traffic
    refused = requests["refused"]
    default = aci.request.getDefaultDecision(refused)
    override = aci.request.getDecisionOverride(refused)
    assert default["action"] == "confirm" and default["source"] == "internal:none"
    assert override["action"] == "decline" and override["source"] == "aci"
    assert aci.request.getEffectiveDecision(refused) == override
    history = aci.request.getDecisionHistory(refused)
    assert [(e["kind"], e["action"]) for e in history] == [("default", "confirm"), ("override", "decline")]

    for request_id in requests["flying"]:
        snapshot = aci.request.getSnapshot(request_id)
        assert aci.request.getDefaultDecision(request_id) == snapshot["default_decision"]
        assert aci.request.getDecisionOverride(request_id) is None
        assert aci.request.getEffectiveDecision(request_id) == snapshot["default_decision"]
        history = aci.request.getDecisionHistory(request_id)
        assert history[0]["kind"] == "default"
        release = [e for e in history if e["action"] == "release"]
        assert len(release) == 1 and release[0]["vehicle_id"] == snapshot["vehicle_id"]
        assert aci.request.getRoute(request_id) == snapshot["route"]
        assert aci.request.getRequestedDepartureTime(request_id) == 0.0
        assert aci.request.getScheduledDepartureTime(request_id) == 0.0
        assert aci.request.getServiceClass(request_id) == snapshot["service_class"]
        assert aci.request.getVehicleType(request_id) == snapshot["vehicle_type"]

    assert aci.request.getScheduledDepartureTime(requests["later"]) == 50.0
    assert aci.request.getRoute(requests["later"]) == []


def test_every_vehicle_getter_returns_its_snapshot_field(traffic):
    aci, _requests = traffic
    vehicle_ids = aci.vehicle.getIDList()
    assert len(vehicle_ids) == 2
    for vehicle_id in vehicle_ids:
        snapshot = aci.vehicle.getSnapshot(vehicle_id)
        for getter, field in VEHICLE_GETTERS.items():
            value = getattr(aci.vehicle, getter)(vehicle_id)
            expected = snapshot[field]
            if isinstance(expected, list) and getter != "getRoute":
                expected = tuple(expected)
            assert value == expected, (vehicle_id, getter)

        # The getters describe one coherent vehicle.
        route = aci.vehicle.getRoute(vehicle_id)
        assert route[aci.vehicle.getRouteIndex(vehicle_id)] == aci.vehicle.getCurrentCorridorID(vehicle_id)
        request_id = aci.vehicle.getRequestID(vehicle_id)
        assert aci.request.getSnapshot(request_id)["vehicle_id"] == vehicle_id
        assert aci.request.getRoute(request_id) == route
        assert aci.vehicle.getOrigin(vehicle_id) == aci.request.getOrigin(request_id)
        assert aci.vehicle.getState(vehicle_id) in {"TAKEOFF", "CRUISE", "LANDING", "WAITING"}
        assert aci.vehicle.getDepartureDelay(vehicle_id) == pytest.approx(
            aci.vehicle.getActualDepartureTime(vehicle_id)
            - aci.vehicle.getRequestedDepartureTime(vehicle_id)
        )
        assert vehicle_id in aci.corridor.getVehicleIDs(aci.vehicle.getCurrentCorridorID(vehicle_id))


def test_corridor_density_is_live_occupancy_per_kilometre(traffic):
    aci, _requests = traffic
    occupied = 0
    for corridor_id in aci.corridor.getIDList():
        occupancy = aci.corridor.getOccupancy(corridor_id)
        assert occupancy == len(aci.corridor.getVehicleIDs(corridor_id))
        length_km = aci.corridor.getLength(corridor_id) / 1000.0
        assert aci.corridor.getDensity(corridor_id) == pytest.approx(occupancy / length_km)
        occupied += occupancy
    assert occupied == aci.vehicle.getCount() == 2


def test_junction_and_vertiport_reads_are_consistent(traffic):
    aci, _requests = traffic
    corridors = set(aci.corridor.getIDList())
    for junction in aci.junction.getIDList():
        assert aci.junction.getType(junction) == "intersection"
        assert len(aci.junction.getPosition3D(junction)) == 3
        incoming = aci.junction.getIncomingCorridorIDs(junction)
        outgoing = aci.junction.getOutgoingCorridorIDs(junction)
        assert incoming and outgoing and set(incoming + outgoing) <= corridors
        assert all(aci.corridor.getToElementID(c) == junction for c in incoming)
        assert all(aci.corridor.getFromElementID(c) == junction for c in outgoing)
        holder = aci.junction.getVehicleIDs(junction)
        assert len(holder) <= 1
        assert aci.junction.getOccupancy(junction) is bool(holder)
        assert set(aci.junction.getQueue(junction)) <= set(aci.vehicle.getIDList())
    for vertiport in aci.vertiport.getIDList():
        pads = aci.vertiport.getPadCapacity(vertiport)
        assert pads > 0
        assert aci.vertiport.getAvailableSlots(vertiport) == pads - aci.vertiport.getOccupiedPads(vertiport)
        queued = aci.vertiport.getArrivalQueue(vertiport) + aci.vertiport.getDepartureQueue(vertiport)
        assert set(queued) <= set(aci.vehicle.getIDList())
        assert isinstance(aci.vertiport.getReservations(vertiport), list)
        zones = aci.vertiport.getTerminalZones(vertiport)
        assert zones and {zone["role"] for zone in zones} <= {"arrival", "departure"}
        assert all(zone["corridor_id"] in corridors for zone in zones)
