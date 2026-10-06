"""Public Python API for the Airspace Control Interface (ACI).

ACI is an in-process, runtime override interface.  It is deliberately not a
second operation-strategy model and therefore is not selected in the operation
strategy XML.  Read operations consume the simulator's authoritative read
models; write operations call explicit simulator commands.  There is no
generic action or parameter escape hatch in the public API.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Optional

from loft.config.loader import config_dir_for_path, load_simulation_config, resolve_path
from loft.runtime.runner import SimulationClosed, start_simulation_session

if TYPE_CHECKING:
    from loft.runtime.simulation import AirspaceSimulation


class ACIException(Exception):
    """Raised for invalid ACI lifecycle, lookup, or command operations."""


def _required_field(snapshot: Mapping[str, Any], key: str, *, subject: str) -> Any:
    if key not in snapshot:
        raise ACIException(f"The {subject} snapshot does not expose '{key}'.")
    return snapshot[key]


def _as_float(value: Any) -> float:
    return float(value)


def _as_optional_float(value: Any) -> float | None:
    return None if value is None else float(value)


def _id_list(value: Any, *, subject: str) -> list[str]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ACIException(f"The simulation core returned an invalid {subject} ID list.")
    return [str(item) for item in value]


def _route_ids(value: Sequence[str] | None) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, (str, bytes)):
        raise ACIException("A route must be a sequence of corridor IDs, not one string.")
    route = [str(corridor_id) for corridor_id in value]
    if not route:
        raise ACIException("A route must contain at least one corridor ID.")
    return route


class _SimulationDomain:
    def __init__(self, api: "_ACIAPI"):
        self._api = api

    def getTime(self) -> float:
        return float(self._api._require_sim().time)

    def getDeltaT(self) -> float:
        if self._api.time_step is None:
            raise ACIException("Simulation time step is not available.")
        return float(self._api.time_step)

    def getMinExpectedNumber(self) -> int:
        return int(self._api._call_sim("get_min_expected_number"))

    def getPaused(self) -> bool:
        visualizer = self._api.visualizer
        return bool(visualizer.is_paused) if visualizer is not None else False

    def getSnapshot(self) -> dict:
        return self._api._require_mapping(self._api._call_sim("get_snapshot"), "simulation")

    def getStatistics(self) -> dict:
        return self._api._require_mapping(self._api._call_sim("get_metrics"), "statistics")

    def getResolvedConfiguration(self) -> dict:
        return self._api._require_mapping(
            self._api._call_sim("get_resolved_configuration"),
            "resolved configuration",
        )


class _RequestDomain:
    def __init__(self, api: "_ACIAPI"):
        self._api = api

    def getIDList(
        self,
        status: str | Sequence[str] | None = None,
        source: str | Sequence[str] | None = None,
    ) -> list[str]:
        ids = self._api._call_sim("request_get_ids", status=status, source=source)
        return _id_list(ids, subject="request")

    def getCount(
        self,
        status: str | Sequence[str] | None = None,
        source: str | Sequence[str] | None = None,
    ) -> int:
        return len(self.getIDList(status=status, source=source))

    def getPendingIDList(self) -> list[str]:
        ids = self._api._call_sim("request_get_pending_ids")
        return _id_list(ids, subject="pending request")

    def getSnapshot(self, requestID: str) -> dict:
        return self._api._request_snapshot(requestID)

    def getState(self, requestID: str) -> str:
        return str(self._field(requestID, "state"))

    def getOrigin(self, requestID: str) -> str:
        return str(self._field(requestID, "origin"))

    def getDestination(self, requestID: str) -> str:
        return str(self._field(requestID, "destination"))

    def getRequestedDepartureTime(self, requestID: str) -> float:
        return _as_float(self._field(requestID, "requested_departure_time"))

    def getScheduledDepartureTime(self, requestID: str) -> float | None:
        return _as_optional_float(self._field(requestID, "scheduled_departure_time"))

    def getVehicleType(self, requestID: str) -> str:
        return str(self._field(requestID, "vehicle_type"))

    def getServiceClass(self, requestID: str) -> str:
        return str(self._field(requestID, "service_class"))

    def getPriority(self, requestID: str) -> Any:
        snapshot = self.getSnapshot(requestID)
        return {
            "class": str(
                _required_field(snapshot, "priority_class", subject=f"request {requestID!r}")
            ),
            "rank": int(
                _required_field(snapshot, "priority_rank", subject=f"request {requestID!r}")
            ),
        }

    def getRoute(self, requestID: str) -> list[str]:
        return list(self._field(requestID, "route"))

    def getDefaultDecision(self, requestID: str) -> Any:
        return self._field(requestID, "default_decision")

    def getDecisionOverride(self, requestID: str) -> Any:
        return self._field(requestID, "decision_override")

    def getEffectiveDecision(self, requestID: str) -> Any:
        return self._field(requestID, "effective_decision")

    def getDecisionHistory(self, requestID: str) -> list[dict]:
        return list(self._field(requestID, "decision_history"))

    def getSummary(self) -> dict:
        return self._api._require_mapping(
            self._api._call_sim("request_get_summary"),
            "request summary",
        )

    def getODSummary(self) -> list[dict]:
        value = self._api._call_sim("request_get_od_summary")
        if not isinstance(value, list) or any(not isinstance(row, Mapping) for row in value):
            raise ACIException("The simulation core returned an invalid request OD summary.")
        return [dict(row) for row in value]

    def submit(
        self,
        origin: str,
        destination: str,
        *,
        requested_departure_time: float | None = None,
        vehicle_type: str | None = None,
        service_class: str = "",
        priority_class: str = "regular",
        priority_rank: int = 0,
        max_delay: float = 0.0,
        route: Sequence[str] | None = None,
    ) -> dict:
        return self._api._command(
            "request_submit",
            origin=origin,
            destination=destination,
            requested_departure_time=requested_departure_time,
            vehicle_type=vehicle_type,
            service_class=service_class,
            priority_class=priority_class,
            priority_rank=priority_rank,
            max_delay=max_delay,
            route=_route_ids(route),
            source="aci",
        )

    def confirm(
        self,
        requestID: str,
        *,
        scheduled_departure_time: float | None = None,
        route: Sequence[str] | None = None,
        reason: str = "aci",
    ) -> dict:
        return self._set_override(
            requestID,
            "confirm",
            departure_time=scheduled_departure_time,
            route=_route_ids(route),
            reason=reason,
        )

    def hold(
        self,
        requestID: str,
        *,
        until: float | None = None,
        reason: str = "aci",
    ) -> dict:
        return self._set_override(requestID, "hold", until=until, reason=reason)

    def delay(
        self,
        requestID: str,
        *,
        delay: float | None = None,
        scheduled_departure_time: float | None = None,
        reason: str = "aci",
    ) -> dict:
        if delay is None and scheduled_departure_time is None:
            raise ACIException("delay requires delay or scheduled_departure_time")
        if delay is not None and scheduled_departure_time is not None:
            raise ACIException(
                "delay accepts either delay or scheduled_departure_time, not both"
            )
        return self._set_override(
            requestID,
            "delay",
            delay=delay,
            departure_time=scheduled_departure_time,
            reason=reason,
        )

    def decline(self, requestID: str, *, reason: str = "aci") -> dict:
        return self._set_override(requestID, "decline", reason=reason)

    def cancel(self, requestID: str, *, reason: str = "aci") -> dict:
        return self._api._command("request_cancel", requestID, reason=reason)

    def clearDecisionOverride(self, requestID: str) -> dict:
        return self._api._command("request_clear_override", requestID)

    def _field(self, requestID: str, key: str) -> Any:
        return _required_field(self.getSnapshot(requestID), key, subject=f"request {requestID!r}")

    def _set_override(self, requestID: str, decision: str, **parameters: Any) -> dict:
        return self._api._command(
            "request_set_override",
            requestID,
            action=decision,
            **parameters,
        )


class _VehicleDomain:
    def __init__(self, api: "_ACIAPI"):
        self._api = api

    def getIDList(self, state: str | None = None) -> list[str]:
        ids = self._api._call_sim("vehicle_get_ids", state=state)
        return _id_list(ids, subject="vehicle")

    def getCount(self, state: str | None = None) -> int:
        return len(self.getIDList(state=state))

    def getSnapshot(self, vehicleID: str) -> dict:
        return self._api._vehicle_snapshot(vehicleID)

    def getRequestID(self, vehicleID: str) -> str:
        return str(self._field(vehicleID, "request_id"))

    def getType(self, vehicleID: str) -> str:
        return str(self._field(vehicleID, "vehicle_type"))

    def getState(self, vehicleID: str) -> str:
        return str(self._field(vehicleID, "state"))

    def getFlightPhase(self, vehicleID: str) -> str:
        return str(self._field(vehicleID, "flight_phase"))

    def getPosition3D(self, vehicleID: str) -> tuple[float, float, float]:
        return tuple(map(float, self._field(vehicleID, "position")))

    def getVelocity(self, vehicleID: str) -> tuple[float, float, float]:
        return tuple(map(float, self._field(vehicleID, "velocity")))

    def getSpeed(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "speed"))

    def getVerticalSpeed(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "vertical_speed"))

    def getAcceleration(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "acceleration"))

    def getHeading(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "heading"))

    def getCurrentCorridorID(self, vehicleID: str) -> str:
        return str(self._field(vehicleID, "current_corridor_id"))

    def getNextCorridorID(self, vehicleID: str) -> str:
        return str(self._field(vehicleID, "next_corridor_id"))

    def getDistanceOnElement(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "distance_on_element"))

    def getRoute(self, vehicleID: str) -> list[str]:
        return list(self._field(vehicleID, "route"))

    def getRouteIndex(self, vehicleID: str) -> int:
        return int(self._field(vehicleID, "route_index"))

    def getRouteValid(self, vehicleID: str) -> bool:
        return bool(self._field(vehicleID, "route_valid"))

    def getOrigin(self, vehicleID: str) -> str:
        return str(self._field(vehicleID, "origin"))

    def getDestination(self, vehicleID: str) -> str:
        return str(self._field(vehicleID, "destination"))

    def getRemainingDistance(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "remaining_distance"))

    def getRequestedDepartureTime(self, vehicleID: str) -> float | None:
        return _as_optional_float(self._field(vehicleID, "requested_departure_time"))

    def getActualDepartureTime(self, vehicleID: str) -> float | None:
        return _as_optional_float(self._field(vehicleID, "actual_departure_time"))

    def getDepartureDelay(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "departure_delay"))

    def getETA(self, vehicleID: str) -> float | None:
        return _as_optional_float(self._field(vehicleID, "eta"))

    def getLeaderID(self, vehicleID: str) -> str:
        return str(self._field(vehicleID, "leader_id") or "")

    def getFollowerID(self, vehicleID: str) -> str:
        return str(self._field(vehicleID, "follower_id") or "")

    def getTimeHeadway(self, vehicleID: str) -> float | None:
        return _as_optional_float(self._field(vehicleID, "time_headway"))

    def getSpaceHeadway(self, vehicleID: str) -> float | None:
        return _as_optional_float(self._field(vehicleID, "space_headway"))

    def getAllowedSpeed(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "allowed_speed"))

    def getTargetSpeed(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "target_speed"))

    def getRequestedTargetSpeed(self, vehicleID: str) -> float | None:
        """Return the raw ACI target, before tactical and safety constraints."""

        return _as_optional_float(self._field(vehicleID, "requested_target_speed"))

    def getBaselineSpeed(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "baseline_speed"))

    def getControlSource(self, vehicleID: str) -> str:
        return str(self._field(vehicleID, "control_source"))

    def getHold(self, vehicleID: str) -> dict:
        """Return only the hold explicitly installed through ACI."""

        return {
            "active": bool(self._field(vehicleID, "aci_hold_active")),
            "reason": str(self._field(vehicleID, "aci_hold_reason")),
        }

    def getEffectiveHold(self, vehicleID: str) -> dict:
        """Return the combined ACI, tactical, resource, and closure hold."""

        return {
            "active": bool(self._field(vehicleID, "effective_hold_active")),
            "reason": str(self._field(vehicleID, "effective_hold_reason")),
        }

    def getStopped(self, vehicleID: str) -> bool:
        return bool(self._field(vehicleID, "stopped"))

    def getWaitingTime(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "waiting_time"))

    def getEnergyConsumption(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "energy_consumed"))

    def getSOC(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "soc"))

    def getPower(self, vehicleID: str) -> float:
        return _as_float(self._field(vehicleID, "current_power"))

    def hold(self, vehicleID: str, *, reason: str = "aci") -> dict:
        return self._api._command("vehicle_hold", vehicleID, reason=reason)

    def resume(self, vehicleID: str) -> dict:
        return self._api._command("vehicle_resume", vehicleID)

    def setTargetSpeed(self, vehicleID: str, speed: float) -> dict:
        return self._api._command("vehicle_set_target_speed", vehicleID, speed=speed)

    def slowDown(self, vehicleID: str, speed: float, duration: float) -> dict:
        return self._api._command(
            "vehicle_slow_down",
            vehicleID,
            speed=speed,
            duration=duration,
        )

    def clearTargetSpeed(self, vehicleID: str) -> dict:
        return self._api._command("vehicle_clear_target_speed", vehicleID)

    def setRoute(self, vehicleID: str, corridorIDs: Sequence[str]) -> dict:
        return self._api._command(
            "vehicle_set_route",
            vehicleID,
            corridor_ids=_route_ids(corridorIDs),
        )

    def reroute(self, vehicleID: str) -> dict:
        return self._api._command("vehicle_reroute", vehicleID)

    def changeDestination(self, vehicleID: str, destination: str) -> dict:
        return self._api._command("vehicle_change_destination", vehicleID, destination=destination)

    def divert(self, vehicleID: str, vertiportID: str) -> dict:
        return self._api._command("vehicle_divert", vehicleID, vertiport_id=vertiportID)

    def setTargetHeadway(self, vehicleID: str, headway: float) -> dict:
        return self._api._command("vehicle_set_target_headway", vehicleID, headway=headway)

    def clearTargetHeadway(self, vehicleID: str) -> dict:
        return self._api._command("vehicle_clear_target_headway", vehicleID)

    def _field(self, vehicleID: str, key: str) -> Any:
        return _required_field(self.getSnapshot(vehicleID), key, subject=f"vehicle {vehicleID!r}")


class _CorridorDomain:
    def __init__(self, api: "_ACIAPI"):
        self._api = api

    def getIDList(self) -> list[str]:
        return self._api._element_ids("corridor")

    def getCount(self) -> int:
        return len(self.getIDList())

    def getSnapshot(self, corridorID: str) -> dict:
        return self._api._element_snapshot("corridor", corridorID)

    def getLength(self, corridorID: str) -> float:
        return _as_float(self._field(corridorID, "length"))

    def getShape3D(self, corridorID: str) -> list[tuple[float, float, float]]:
        return [tuple(map(float, point)) for point in self._field(corridorID, "shape_3d")]

    def getFromElementID(self, corridorID: str) -> str:
        return str(self._field(corridorID, "start_node"))

    def getToElementID(self, corridorID: str) -> str:
        return str(self._field(corridorID, "end_node"))

    def getVehicleIDs(self, corridorID: str) -> list[str]:
        return [str(value) for value in self._field(corridorID, "active_vehicles")]

    def getOccupancy(self, corridorID: str) -> int:
        return int(self._field(corridorID, "occupancy"))

    def getDensity(self, corridorID: str) -> float:
        return _as_float(self._field(corridorID, "density_veh_per_km"))

    def getFlow(self, corridorID: str) -> float:
        return _as_float(self._field(corridorID, "flow_veh_per_hour"))

    def getSpeedLimit(self, corridorID: str) -> float | None:
        return _as_optional_float(self._field(corridorID, "speed_limit"))

    def getSpeedLimitSource(self, corridorID: str) -> str:
        return str(self._field(corridorID, "speed_limit_source"))

    def getEffectiveRestriction(self, corridorID: str) -> dict:
        return dict(self._field(corridorID, "effective_restriction"))

    def getCapacity(self, corridorID: str) -> float | None:
        return _as_optional_float(self._field(corridorID, "capacity_veh_per_hour"))

    def getCapacitySource(self, corridorID: str) -> str:
        return str(self._field(corridorID, "capacity_source"))

    def getClosure(self, corridorID: str) -> dict:
        row = self.getSnapshot(corridorID)
        return {
            "closed": bool(_required_field(row, "closed", subject=f"corridor {corridorID!r}")),
            "closed_until": _required_field(row, "closed_until", subject=f"corridor {corridorID!r}"),
            "reason": _required_field(row, "closure_reason", subject=f"corridor {corridorID!r}"),
            "source": str(
                _required_field(row, "closure_source", subject=f"corridor {corridorID!r}")
            ),
        }

    def getClosureSource(self, corridorID: str) -> str:
        return str(self._field(corridorID, "closure_source"))

    def getTacticalRule(self, corridorID: str) -> Any:
        return self._field(corridorID, "tactical_rule")

    def getTacticalRuleSource(self, corridorID: str) -> str:
        return str(self._field(corridorID, "tactical_rule_source"))

    def getControlSources(self, corridorID: str) -> dict[str, str]:
        return {
            str(property_name): str(source)
            for property_name, source in dict(
                self._field(corridorID, "control_sources")
            ).items()
        }

    def getControlSource(self, corridorID: str) -> str:
        return str(self._field(corridorID, "control_source"))

    def close(self, corridorID: str, *, duration: float | None = None, reason: str = "aci") -> dict:
        return self._api._command("corridor_close", corridorID, duration=duration, reason=reason)

    def open(self, corridorID: str, *, reason: str = "aci") -> dict:
        return self._api._command("corridor_open", corridorID, reason=reason)

    def clearClosureOverride(self, corridorID: str) -> dict:
        return self._api._command("corridor_clear_closure_override", corridorID)

    def setSpeedRestriction(self, corridorID: str, speed: float) -> dict:
        return self._api._command("corridor_set_speed_restriction", corridorID, speed=speed)

    def clearSpeedRestriction(self, corridorID: str) -> dict:
        return self._api._command("corridor_clear_speed_restriction", corridorID)

    def setCapacity(self, corridorID: str, capacity_veh_per_hour: float) -> dict:
        return self._api._command(
            "corridor_set_capacity",
            corridorID,
            capacity_veh_per_hour=capacity_veh_per_hour,
        )

    def clearCapacity(self, corridorID: str) -> dict:
        return self._api._command("corridor_clear_capacity", corridorID)

    def setTacticalRule(self, corridorID: str, rule: str) -> dict:
        return self._api._command("corridor_set_tactical_rule", corridorID, rule=rule)

    def clearTacticalRule(self, corridorID: str) -> dict:
        return self._api._command("corridor_clear_tactical_rule", corridorID)

    def _field(self, corridorID: str, key: str) -> Any:
        return _required_field(self.getSnapshot(corridorID), key, subject=f"corridor {corridorID!r}")


class _JunctionDomain:
    def __init__(self, api: "_ACIAPI"):
        self._api = api

    def getIDList(self) -> list[str]:
        return self._api._element_ids("junction")

    def getCount(self) -> int:
        return len(self.getIDList())

    def getSnapshot(self, junctionID: str) -> dict:
        return self._api._element_snapshot("junction", junctionID)

    def getType(self, junctionID: str) -> str:
        return str(self._field(junctionID, "node_type"))

    def getPosition3D(self, junctionID: str) -> tuple[float, float, float]:
        return tuple(map(float, self._field(junctionID, "position")))

    def getIncomingCorridorIDs(self, junctionID: str) -> list[str]:
        return list(self._field(junctionID, "incoming_corridor_ids"))

    def getOutgoingCorridorIDs(self, junctionID: str) -> list[str]:
        return list(self._field(junctionID, "outgoing_corridor_ids"))

    def getVehicleIDs(self, junctionID: str) -> list[str]:
        return list(self._field(junctionID, "active_vehicles"))

    def getQueue(self, junctionID: str) -> list[str]:
        return list(self._field(junctionID, "queue"))

    def getOccupancy(self, junctionID: str) -> Any:
        return self._field(junctionID, "occupancy")

    def getClosure(self, junctionID: str) -> dict:
        row = self.getSnapshot(junctionID)
        return {
            "closed": bool(_required_field(row, "closed", subject=f"junction {junctionID!r}")),
            "closed_until": _required_field(row, "closed_until", subject=f"junction {junctionID!r}"),
            "reason": _required_field(row, "closure_reason", subject=f"junction {junctionID!r}"),
            "source": str(
                _required_field(row, "closure_source", subject=f"junction {junctionID!r}")
            ),
        }

    def getClosureSource(self, junctionID: str) -> str:
        return str(self._field(junctionID, "closure_source"))

    def getTacticalRule(self, junctionID: str) -> Any:
        return self._field(junctionID, "tactical_rule")

    def getTacticalRuleSource(self, junctionID: str) -> str:
        return str(self._field(junctionID, "tactical_rule_source"))

    def getControlSources(self, junctionID: str) -> dict[str, str]:
        return {
            str(property_name): str(source)
            for property_name, source in dict(
                self._field(junctionID, "control_sources")
            ).items()
        }

    def getControlSource(self, junctionID: str) -> str:
        return str(self._field(junctionID, "control_source"))

    def close(self, junctionID: str, *, duration: float | None = None, reason: str = "aci") -> dict:
        return self._api._command("junction_close", junctionID, duration=duration, reason=reason)

    def open(self, junctionID: str, *, reason: str = "aci") -> dict:
        return self._api._command("junction_open", junctionID, reason=reason)

    def clearClosureOverride(self, junctionID: str) -> dict:
        return self._api._command("junction_clear_closure_override", junctionID)

    def setTacticalRule(self, junctionID: str, rule: str) -> dict:
        return self._api._command("junction_set_tactical_rule", junctionID, rule=rule)

    def clearTacticalRule(self, junctionID: str) -> dict:
        return self._api._command("junction_clear_tactical_rule", junctionID)

    def _field(self, junctionID: str, key: str) -> Any:
        return _required_field(self.getSnapshot(junctionID), key, subject=f"junction {junctionID!r}")


class _VertiportDomain:
    def __init__(self, api: "_ACIAPI"):
        self._api = api

    def getIDList(self) -> list[str]:
        return self._api._element_ids("vertiport")

    def getCount(self) -> int:
        return len(self.getIDList())

    def getSnapshot(self, vertiportID: str) -> dict:
        return self._api._element_snapshot("vertiport", vertiportID)

    def getPosition3D(self, vertiportID: str) -> tuple[float, float, float]:
        return tuple(map(float, self._field(vertiportID, "position")))

    def getPadCapacity(self, vertiportID: str) -> int:
        return int(self._field(vertiportID, "pad_capacity"))

    def getPadCapacitySource(self, vertiportID: str) -> str:
        return str(self._field(vertiportID, "pad_capacity_source"))

    def getOccupiedPads(self, vertiportID: str) -> int:
        return int(self._field(vertiportID, "occupied_pads"))

    def getArrivalQueue(self, vertiportID: str) -> list[str]:
        return list(self._field(vertiportID, "arrival_queue"))

    def getDepartureQueue(self, vertiportID: str) -> list[str]:
        return list(self._field(vertiportID, "departure_queue"))

    def getReservations(self, vertiportID: str) -> list[dict]:
        return list(self._field(vertiportID, "reservations"))

    def getAvailableSlots(self, vertiportID: str) -> int:
        return int(self._field(vertiportID, "available_slots"))

    def getTerminalZones(self, vertiportID: str) -> list[dict]:
        return list(self._field(vertiportID, "terminal_zones"))

    def getClosure(self, vertiportID: str) -> dict:
        row = self.getSnapshot(vertiportID)
        return {
            "closed": bool(_required_field(row, "closed", subject=f"vertiport {vertiportID!r}")),
            "closed_until": _required_field(row, "closed_until", subject=f"vertiport {vertiportID!r}"),
            "reason": _required_field(row, "closure_reason", subject=f"vertiport {vertiportID!r}"),
            "source": str(
                _required_field(row, "closure_source", subject=f"vertiport {vertiportID!r}")
            ),
        }

    def getClosureSource(self, vertiportID: str) -> str:
        return str(self._field(vertiportID, "closure_source"))

    def getTacticalRule(self, vertiportID: str) -> Any:
        return self._field(vertiportID, "tactical_rule")

    def getTacticalRuleSource(self, vertiportID: str) -> str:
        return str(self._field(vertiportID, "tactical_rule_source"))

    def getControlSources(self, vertiportID: str) -> dict[str, str]:
        return {
            str(property_name): str(source)
            for property_name, source in dict(
                self._field(vertiportID, "control_sources")
            ).items()
        }

    def getControlSource(self, vertiportID: str) -> str:
        return str(self._field(vertiportID, "control_source"))

    def close(self, vertiportID: str, *, duration: float | None = None, reason: str = "aci") -> dict:
        return self._api._command("vertiport_close", vertiportID, duration=duration, reason=reason)

    def open(self, vertiportID: str, *, reason: str = "aci") -> dict:
        return self._api._command("vertiport_open", vertiportID, reason=reason)

    def clearClosureOverride(self, vertiportID: str) -> dict:
        return self._api._command("vertiport_clear_closure_override", vertiportID)

    def setPadCapacity(self, vertiportID: str, capacity: int) -> dict:
        return self._api._command("vertiport_set_pad_capacity", vertiportID, capacity=capacity)

    def clearPadCapacity(self, vertiportID: str) -> dict:
        return self._api._command("vertiport_clear_pad_capacity", vertiportID)

    def setTacticalRule(self, vertiportID: str, rule: str) -> dict:
        return self._api._command("vertiport_set_tactical_rule", vertiportID, rule=rule)

    def clearTacticalRule(self, vertiportID: str) -> dict:
        return self._api._command("vertiport_clear_tactical_rule", vertiportID)

    def _field(self, vertiportID: str, key: str) -> Any:
        return _required_field(self.getSnapshot(vertiportID), key, subject=f"vertiport {vertiportID!r}")


class _EnvironmentDomain:
    def __init__(self, api: "_ACIAPI"):
        self._api = api

    def getSnapshot(self) -> dict:
        return self._api._require_mapping(
            self._api._call_sim("environment_get_snapshot"),
            "environment",
        )

    def getSample(
        self,
        x: float,
        y: float,
        z: float,
        *,
        time: float | None = None,
        vicinity_density_veh_per_km: float = 0.0,
        corridor_id: str | None = None,
    ) -> dict:
        return self._api._require_mapping(
            self._api._call_sim(
                "environment_get_sample",
                x,
                y,
                z,
                time=time,
                vicinity_density_veh_per_km=vicinity_density_veh_per_km,
                corridor_id=corridor_id,
            ),
            "environment sample",
        )

    def setOverride(
        self,
        *,
        mean_wind_x: float | None = None,
        mean_wind_y: float | None = None,
        gust_amplitude_x: float | None = None,
        gust_amplitude_y: float | None = None,
        gust_frequency: float | None = None,
        base_temperature: float | None = None,
        base_density: float | None = None,
        base_nav_quality: float | None = None,
        base_comm_quality: float | None = None,
        base_visibility_quality: float | None = None,
    ) -> dict:
        parameters = {
            name: value
            for name, value in {
                "mean_wind_x": mean_wind_x,
                "mean_wind_y": mean_wind_y,
                "gust_amplitude_x": gust_amplitude_x,
                "gust_amplitude_y": gust_amplitude_y,
                "gust_frequency": gust_frequency,
                "base_temperature": base_temperature,
                "base_density": base_density,
                "base_nav_quality": base_nav_quality,
                "base_comm_quality": base_comm_quality,
                "base_visibility_quality": base_visibility_quality,
            }.items()
            if value is not None
        }
        if not parameters:
            raise ACIException("setOverride requires at least one environment parameter")
        return self._api._command("environment_set_override", **parameters)

    def clearOverride(self, *parameter_names: str) -> dict:
        return self._api._command("environment_clear_override", parameter_names=list(parameter_names))


class _ACIAPI:
    def __init__(self):
        self.reset()
        self.simulation = _SimulationDomain(self)
        self.request = _RequestDomain(self)
        self.vehicle = _VehicleDomain(self)
        self.corridor = _CorridorDomain(self)
        self.junction = _JunctionDomain(self)
        self.vertiport = _VertiportDomain(self)
        self.environment = _EnvironmentDomain(self)

    def reset(self) -> None:
        self.app = None
        self.airspace_network = None
        self.buildings = None
        self.map_bounds = None
        self.sim: Optional["AirspaceSimulation"] = None
        self.session = None
        self.visualizer = None
        self.time_step = None
        self.total_duration = None
        self.begin_time = None
        self.gui_enabled = False
        self.is_started = False
        self.loaded_config = None

    def start(
        self,
        cmd=None,
        *,
        config_file=None,
        network_file=None,
        demand_file=None,
        gui=None,
        time_step=None,
        total_duration=None,
        begin_time=None,
        arrival_rate_per_sec=None,
        demand_rate_per_hour=None,
        random_seed=None,
    ) -> None:
        """Start a simulator session for in-process ACI control."""
        if self.is_started:
            raise ACIException("Simulation already started. Call aci.close() first.")

        cmd = list(cmd or [])
        parsed_config_file = config_file
        for flag in ("-c", "--config"):
            if flag in cmd:
                index = cmd.index(flag)
                if index + 1 >= len(cmd):
                    raise ACIException(f"'{flag}' provided without a config file path.")
                parsed_config_file = cmd[index + 1]
                break

        cfg = load_simulation_config(parsed_config_file)
        config_base_dir = config_dir_for_path(parsed_config_file)

        if gui is None:
            if "--nogui" in cmd:
                gui = False
            elif "--gui" in cmd:
                gui = True
            else:
                gui = bool(cfg["runtime"]["gui"])

        # ``gui`` accepts a bool (True -> the default web viewer) or an
        # explicit backend name ("web", "vispy", "none").
        if isinstance(gui, str):
            visualization_backend = gui.strip().lower()
            if visualization_backend not in {"web", "vispy", "none"}:
                raise ACIException(
                    f"Unsupported gui backend '{gui}'. Use True/False, "
                    "'web', 'vispy', or 'none'."
                )
        else:
            visualization_backend = "web" if gui else "none"

        # Only the files the caller named are passed on as overrides: the
        # session reads the others from the config itself, and an input file
        # the caller did not give is not a keyword override (it would be
        # listed under session_overrides).
        network_override = (
            resolve_path(network_file, base_dir=config_base_dir) if network_file else None
        )
        demand_override = (
            resolve_path(demand_file, base_dir=config_base_dir) if demand_file else None
        )
        resolved_network_file = network_override or resolve_path(
            cfg["input"]["network_file"],
            base_dir=config_base_dir,
        )
        self.gui_enabled = visualization_backend != "none"
        seed = None if random_seed is None else int(random_seed)

        if not os.path.exists(resolved_network_file):
            raise FileNotFoundError(f"Missing network file: {resolved_network_file}")

        self.session = start_simulation_session(
            config_file=parsed_config_file,
            network_file=network_override,
            demand_rate_per_hour=demand_rate_per_hour,
            arrival_rate_per_sec=arrival_rate_per_sec,
            demand_file=demand_override,
            visualization_backend=visualization_backend,
            time_step=time_step,
            total_duration=total_duration,
            begin_time=begin_time,
            random_seed=seed,
        )
        self.time_step = self.session.time_step
        self.begin_time = self.session.begin_time
        self.total_duration = self.session.total_duration
        self.airspace_network = self.session.network
        self.buildings = self.session.buildings
        self.map_bounds = self.session.map_bounds
        self.sim = self.session.sim
        self.app = self.session.app
        self.visualizer = self.session.visualizer
        self.loaded_config = cfg
        self.is_started = True

    def simulationStep(self, step=None) -> None:
        """Advance the ACI-owned session by one configured or explicit step."""
        self._require_sim()
        try:
            self.session.step(step)
        except SimulationClosed as exc:
            raise ACIException(str(exc)) from exc
        except (OverflowError, TypeError, ValueError) as exc:
            raise ACIException(str(exc)) from exc

    def close(self) -> None:
        """Close the current ACI session and reset lifecycle state."""
        if self.session is not None:
            self.session.close()
        self.reset()

    def _require_sim(self) -> "AirspaceSimulation":
        if self.sim is None:
            raise ACIException("Simulation not started. Call aci.start() first.")
        return self.sim

    def _call_sim(self, method_name: str, *args: Any, **kwargs: Any) -> Any:
        sim = self._require_sim()
        method = getattr(sim, method_name, None)
        if not callable(method):
            raise ACIException(
                f"The simulation core does not implement the ACI contract '{method_name}()'."
            )
        try:
            return method(*args, **kwargs)
        except ACIException:
            raise
        except (KeyError, LookupError, OverflowError, TypeError, ValueError) as exc:
            raise ACIException(str(exc)) from exc

    def _command(self, method_name: str, *args: Any, **kwargs: Any) -> dict:
        result = self._call_sim(method_name, *args, **kwargs)
        return self._require_mapping(result, f"command {method_name}")

    @staticmethod
    def _require_mapping(value: Any, subject: str) -> dict:
        if not isinstance(value, Mapping):
            raise ACIException(f"The simulation core returned an invalid {subject} payload.")
        return dict(value)

    def _request_snapshot(self, request_id: str) -> dict:
        value = self._call_sim("request_get_snapshot", str(request_id))
        return self._require_mapping(value, f"request {request_id!r}")

    def _vehicle_snapshot(self, vehicle_id: str) -> dict:
        value = self._call_sim("vehicle_get_snapshot", str(vehicle_id))
        return self._require_mapping(value, f"vehicle {vehicle_id!r}")

    def _element_ids(self, domain: str) -> list[str]:
        value = self._call_sim(f"{domain}_get_ids")
        return _id_list(value, subject=domain)

    def _element_snapshot(self, domain: str, element_id: str) -> dict:
        value = self._call_sim(f"{domain}_get_snapshot", str(element_id))
        return self._require_mapping(value, f"{domain} {element_id!r}")


aci = _ACIAPI()
