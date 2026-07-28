from __future__ import annotations

import importlib

import pytest

from loft.integration.aci_api import ACIException, _ACIAPI


class _FakeSimulation:
    time = 12.5

    def __init__(self):
        self.calls = []
        self._request = {
            "id": "R1",
            "state": "pending",
            "origin": "V-A",
            "destination": "V-B",
            "requested_departure_time_s": 20.0,
            "scheduled_departure_time_s": None,
            "vehicle_type": "multirotor",
            "service_class": "passenger",
            "priority_class": "regular",
            "priority_rank": 2,
            "route": ["C1"],
            "default_decision": {"action": "confirm"},
            "decision_override": None,
            "effective_decision": {"action": "confirm"},
            "decision_history": [],
        }
        self._vehicle = {
            "id": "V1",
            "request_id": "R1",
            "vehicle_type": "multirotor",
            "state": "ACTIVE",
            "flight_phase": "cruise",
            "position_m": [1.0, 2.0, 3.0],
            "velocity_mps": [4.0, 0.0, 0.5],
            "speed_mps": 4.0,
            "vertical_speed_mps": 0.5,
            "acceleration_mps2": 0.1,
            "heading_rad": 0.0,
            "current_corridor_id": "C1",
            "next_corridor_id": "",
            "distance_on_element_m": 10.0,
            "route": ["C1"],
            "route_index": 0,
            "route_valid": True,
            "origin": "V-A",
            "destination": "V-B",
            "remaining_distance_m": 90.0,
            "requested_departure_time_s": 10.0,
            "actual_departure_time_s": 11.0,
            "departure_delay_s": 1.0,
            "eta_s": 40.0,
            "leader_id": "",
            "follower_id": "",
            "time_headway_s": None,
            "space_headway_m": None,
            "allowed_speed_mps": 12.0,
            "target_speed_mps": 10.0,
            "requested_target_speed_mps": 11.0,
            "baseline_speed_mps": 10.0,
            "control_source": "internal",
            "aci_hold_active": False,
            "aci_hold_reason": "",
            "effective_hold_active": True,
            "effective_hold_reason": "junction queue",
            "is_tactical_hold": False,
            "hold_reason": "",
            "stopped": False,
            "waiting_time_s": 0.0,
            "energy_consumed_j": 100.0,
            "soc": 0.9,
            "current_power_w": 20.0,
        }

    def get_min_expected_number(self):
        return 2

    def get_snapshot(self):
        return {
            "time_s": self.time,
            "vehicles": [dict(self._vehicle)],
            "corridors": [
                {
                    "id": "C1",
                    "start_node": "V-A",
                    "end_node": "V-B",
                    "length_m": 100.0,
                    "shape_3d_m": [[0, 0, 0], [100, 0, 10]],
                    "active_vehicles": ["V1"],
                    "occupancy": 1,
                    "density_veh_per_km": 10.0,
                    "flow_veh_per_hour": 20.0,
                    "speed_limit_mps": 12.0,
                    "speed_limit_source": "network_representation",
                    "effective_restriction": {"capacity": 30.0},
                    "capacity_veh_per_hour": 30.0,
                    "capacity_source": "aci",
                    "closed": False,
                    "closed_until_s": 0.0,
                    "closure_reason": "",
                    "closure_source": "default",
                    "tactical_rule": {"model": "vehicle_following"},
                    "tactical_rule_source": "operation_strategy",
                    "control_sources": {
                        "closure": "default",
                        "speed_limit": "network_representation",
                        "capacity": "aci",
                        "tactical_rule": "operation_strategy",
                    },
                    "control_source": "mixed",
                }
            ],
            "nodes": [
                {
                    "id": "J1",
                    "element_kind": "junction",
                    "node_type": "intersection",
                    "position_m": [50, 0, 5],
                    "incoming_corridor_ids": ["C1"],
                    "outgoing_corridor_ids": [],
                    "active_vehicles": [],
                    "queue": [],
                    "occupancy": None,
                    "closed": False,
                    "closed_until_s": 0.0,
                    "closure_reason": "",
                    "closure_source": "default",
                    "tactical_rule": {"model": "fcfs"},
                    "tactical_rule_source": "default",
                    "control_sources": {
                        "closure": "default",
                        "tactical_rule": "default",
                    },
                    "control_source": "default",
                },
                {
                    "id": "V-A",
                    "element_kind": "vertiport",
                    "node_type": "vertiport",
                    "position_m": [0, 0, 0],
                    "pad_capacity": 3,
                    "pad_capacity_source": "aci",
                    "occupied_pads": 1,
                    "arrival_queue": [],
                    "departure_queue": ["V1"],
                    "reservations": [],
                    "available_slots": 2,
                    "terminal_zones": [],
                    "closed": False,
                    "closed_until_s": 0.0,
                    "closure_reason": "",
                    "closure_source": "default",
                    "tactical_rule": {"model": "fcfs"},
                    "tactical_rule_source": "default",
                    "control_sources": {
                        "closure": "default",
                        "tactical_rule": "default",
                        "pad_capacity": "aci",
                    },
                    "control_source": "mixed",
                },
            ],
        }

    def get_metrics(self):
        return {"active_vehicles": 1}

    def get_model_config(self):
        return {"strategic": None}

    def get_resolved_configuration(self):
        return {"simulation": {}, "operation_strategy": {"strategic": {"model": ""}}}

    def corridor_get_ids(self):
        return ["C1"]

    def corridor_get_snapshot(self, corridor_id):
        return next(row for row in self.get_snapshot()["corridors"] if row["id"] == corridor_id)

    def junction_get_ids(self):
        return ["J1"]

    def junction_get_snapshot(self, junction_id):
        return next(row for row in self.get_snapshot()["nodes"] if row["id"] == junction_id)

    def vertiport_get_ids(self):
        return ["V-A"]

    def vertiport_get_snapshot(self, vertiport_id):
        return next(row for row in self.get_snapshot()["nodes"] if row["id"] == vertiport_id)

    def request_get_ids(self, status=None, source=None):
        if status is None or status == "pending":
            return ["R1"]
        if isinstance(status, tuple) and "pending" in status:
            return ["R1"]
        return []

    def request_get_snapshot(self, request_id):
        if request_id != "R1":
            raise KeyError(request_id)
        return dict(self._request)

    def request_get_pending_ids(self):
        return ["R1"]

    def request_get_summary(self, **filters):
        return {"count": 1, "filters": filters}

    def request_get_od_summary(self, **filters):
        return [{"origin": "V-A", "destination": "V-B", "count": 1}]

    def vehicle_get_ids(self, state=None):
        return ["V1"] if state in {None, "ACTIVE"} else []

    def vehicle_get_snapshot(self, vehicle_id):
        if vehicle_id != "V1":
            raise KeyError(vehicle_id)
        return dict(self._vehicle)

    def environment_get_snapshot(self):
        return {"overrides": {}}

    def environment_get_sample(self, x, y, z, **kwargs):
        return {"position_m": [x, y, z], **kwargs}

    def __getattr__(self, name):
        command_prefixes = (
            "request_",
            "vehicle_",
            "corridor_",
            "junction_",
            "vertiport_",
            "environment_",
        )
        if name.startswith(command_prefixes):
            def command(*args, **kwargs):
                self.calls.append((name, args, kwargs))
                return {"ok": True, "command": name}

            return command
        raise AttributeError(name)


@pytest.fixture
def api():
    value = _ACIAPI()
    value.sim = _FakeSimulation()
    value.time_step = 0.5
    value.is_started = True
    return value


def test_public_facade_has_only_lifecycle_and_seven_domains():
    public = importlib.import_module("aci")
    for name in (
        "simulation",
        "request",
        "vehicle",
        "corridor",
        "junction",
        "vertiport",
        "environment",
        "start",
        "simulationStep",
        "close",
    ):
        assert hasattr(public, name)

    for legacy in (
        "drone",
        "demand",
        "node",
        "network",
        "operation",
        "contingency",
        "metrics",
        "events",
        "model",
        "getSnapshot",
        "getModelConfig",
        "applyAction",
    ):
        assert not hasattr(public, legacy)
    for generic_method in ("step", "applyAction", "applyActions"):
        assert not hasattr(public.simulation, generic_method)
    for domain in (public.vehicle, public.corridor, public.junction, public.vertiport):
        assert not hasattr(domain, "setParameter")


def test_request_domain_merges_demand_queries_and_decision_commands(api):
    assert api.request.getIDList() == ["R1"]
    assert api.request.getPendingIDList() == ["R1"]
    assert api.request.getOrigin("R1") == "V-A"
    assert api.request.getPriority("R1") == {"class": "regular", "rank": 2}
    assert api.request.getEffectiveDecision("R1") == {"action": "confirm"}
    assert api.request.getODSummary()[0]["count"] == 1

    assert api.request.submit("V-A", "V-B")["ok"]
    assert api.request.confirm("R1")["ok"]
    assert api.request.hold("R1", until_s=30.0)["ok"]
    assert api.request.delay("R1", delay_s=10.0)["ok"]
    assert api.request.decline("R1")["ok"]
    assert api.request.cancel("R1")["ok"]
    assert api.request.clearDecisionOverride("R1")["ok"]

    called = [row[0] for row in api.sim.calls]
    assert called == [
        "request_submit",
        "request_set_override",
        "request_set_override",
        "request_set_override",
        "request_set_override",
        "request_cancel",
        "request_clear_override",
    ]


def test_public_command_validation_uses_aci_exception(api):
    with pytest.raises(ACIException, match="delay requires"):
        api.request.delay("R1")
    with pytest.raises(ACIException, match="either delay_s"):
        api.request.delay("R1", delay_s=1.0, scheduled_departure_time_s=2.0)
    with pytest.raises(ACIException, match="at least one environment parameter"):
        api.environment.setOverride()


def test_vehicle_domain_uses_vehicle_vocabulary_and_explicit_commands(api):
    assert api.vehicle.getIDList() == ["V1"]
    assert api.vehicle.getRequestID("V1") == "R1"
    assert api.vehicle.getPosition3D("V1") == (1.0, 2.0, 3.0)
    assert api.vehicle.getFlightPhase("V1") == "cruise"
    assert api.vehicle.getSOC("V1") == pytest.approx(0.9)
    assert api.vehicle.getRequestedTargetSpeed("V1") == pytest.approx(11.0)
    assert api.vehicle.getHold("V1") == {"active": False, "reason": ""}
    assert api.vehicle.getEffectiveHold("V1") == {
        "active": True,
        "reason": "junction queue",
    }
    assert not hasattr(api.vehicle, "release")
    assert not hasattr(api.vehicle, "setParameter")

    api.vehicle.hold("V1")
    api.vehicle.resume("V1")
    api.vehicle.setTargetSpeed("V1", 8.0)
    api.vehicle.slowDown("V1", 5.0, 10.0)
    api.vehicle.clearTargetSpeed("V1")
    api.vehicle.setRoute("V1", ["C1"])
    api.vehicle.reroute("V1")
    api.vehicle.changeDestination("V1", "V-B")
    api.vehicle.divert("V1", "V-A")
    api.vehicle.setTargetHeadway("V1", 20.0)
    api.vehicle.clearTargetHeadway("V1")

    assert [row[0] for row in api.sim.calls] == [
        "vehicle_hold",
        "vehicle_resume",
        "vehicle_set_target_speed",
        "vehicle_slow_down",
        "vehicle_clear_target_speed",
        "vehicle_set_route",
        "vehicle_reroute",
        "vehicle_change_destination",
        "vehicle_divert",
        "vehicle_set_target_headway",
        "vehicle_clear_target_headway",
    ]


def test_element_and_environment_domains_are_direct_and_typed(api):
    assert api.corridor.getIDList() == ["C1"]
    assert api.corridor.getFromElementID("C1") == "V-A"
    assert api.corridor.getShape3D("C1")[-1] == (100.0, 0.0, 10.0)
    assert api.junction.getIDList() == ["J1"]
    assert api.vertiport.getIDList() == ["V-A"]
    assert api.vertiport.getPadCapacity("V-A") == 3
    assert api.environment.getSample(1, 2, 3)["position_m"] == [1.0, 2.0, 3.0]

    api.corridor.close("C1")
    api.corridor.setSpeedRestriction("C1", 7.0)
    api.junction.setTacticalRule("J1", "fcfs")
    api.vertiport.setPadCapacity("V-A", 4)
    api.environment.setOverride(mean_wind_x_mps=2.0)

    assert [row[0] for row in api.sim.calls] == [
        "corridor_close",
        "corridor_set_speed_restriction",
        "junction_set_tactical_rule",
        "vertiport_set_pad_capacity",
        "environment_set_override",
    ]


def test_element_control_provenance_is_property_specific(api):
    assert api.corridor.getClosure("C1") == {
        "closed": False,
        "closed_until_s": 0.0,
        "reason": "",
        "source": "default",
    }
    assert api.corridor.getClosureSource("C1") == "default"
    assert api.corridor.getSpeedLimitSource("C1") == "network_representation"
    assert api.corridor.getCapacitySource("C1") == "aci"
    assert api.corridor.getTacticalRule("C1") == {"model": "vehicle_following"}
    assert api.corridor.getTacticalRuleSource("C1") == "operation_strategy"
    assert api.corridor.getControlSources("C1") == {
        "closure": "default",
        "speed_limit": "network_representation",
        "capacity": "aci",
        "tactical_rule": "operation_strategy",
    }
    assert api.corridor.getControlSource("C1") == "mixed"

    assert api.junction.getClosure("J1")["source"] == "default"
    assert api.junction.getClosureSource("J1") == "default"
    assert api.junction.getTacticalRuleSource("J1") == "default"
    assert api.junction.getControlSources("J1") == {
        "closure": "default",
        "tactical_rule": "default",
    }
    assert api.junction.getControlSource("J1") == "default"

    assert api.vertiport.getClosure("V-A")["source"] == "default"
    assert api.vertiport.getClosureSource("V-A") == "default"
    assert api.vertiport.getPadCapacitySource("V-A") == "aci"
    assert api.vertiport.getTacticalRuleSource("V-A") == "default"
    assert api.vertiport.getControlSources("V-A") == {
        "closure": "default",
        "tactical_rule": "default",
        "pad_capacity": "aci",
    }
    assert api.vertiport.getControlSource("V-A") == "mixed"


def test_missing_core_contract_raises_instead_of_fabricating_data():
    api = _ACIAPI()
    api.sim = object()
    with pytest.raises(ACIException, match="vehicle_get_ids"):
        api.vehicle.getIDList()
