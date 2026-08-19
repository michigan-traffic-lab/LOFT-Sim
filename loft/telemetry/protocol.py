from __future__ import annotations

import json
import math
import re
import struct
from dataclasses import dataclass
from typing import Any

from loft.models import (
    VEHICLE_TYPE_FIXED_WING,
    VEHICLE_TYPE_HYBRID,
    VEHICLE_TYPE_QUADROTOR,
    normalize_vehicle_type,
)

TELEMETRY_HEADER_BYTES = 52
TELEMETRY_DRONE_RECORD_BYTES = 64

# sequence, sim_time, drone_count, then the fleet stats block: takeoff, cruise,
# landing, waiting, hold, arrived, spawned counts and total_energy_joules.
# Counts follow SummaryWriter's definitions (loft/output/writers.py) so the web
# HUD shows the same numbers the summary output file records.
HEADER_STRUCT = "<IdI7Id"
# handle, state, vehicle_type, corridor_handle, route_handle, then 12 floats
# (x, y, z, vx, vy, vz, yaw, pitch, roll, speed, energy, power).
DRONE_RECORD_STRUCT = "<IHHIIffffffffffff"

STATE_CODES = {
    "IDLE": 0,
    "COMPLETED": 0,
    "TAKEOFF": 1,
    "CRUISE": 2,
    "LANDING": 3,
    "WAITING": 4,
}

VEHICLE_TYPE_CODES = {
    VEHICLE_TYPE_QUADROTOR: 1,
    VEHICLE_TYPE_FIXED_WING: 2,
    VEHICLE_TYPE_HYBRID: 3,
}


@dataclass(frozen=True)
class _DroneRecord:
    handle: int
    state_code: int
    vehicle_type_code: int
    corridor_handle: int
    route_handle: int
    x: float
    y: float
    z: float
    vx: float
    vy: float
    vz: float
    yaw: float
    pitch: float
    roll: float
    speed_mps: float
    energy_joules: float
    power_watts: float


class TelemetryCodec:
    """Encode simulator state into the frontend telemetry wire format."""

    def __init__(self, projection: dict[str, float] | None = None):
        self.projection = projection
        self.sequence = 0
        self._next_drone_handle = 1
        self._next_corridor_handle = 1
        self._next_route_handle = 1
        self._drone_handles: dict[str, int] = {}
        self._corridor_handles: dict[str, int] = {}
        self._route_handles: dict[str, int] = {}
        self._drone_registry: dict[int, dict[str, Any]] = {}
        self._corridor_registry: dict[int, dict[str, Any]] = {}
        self._route_registry: dict[int, dict[str, Any]] = {}
        self._last_registry_json = ""

    def encode_snapshot(self, sim) -> tuple[str | None, bytes]:
        """Return an optional registry JSON message and a binary snapshot."""

        drones = list(sim.drones)
        records = [self._record_for_drone(drone) for drone in drones]
        registry_json = self._registry_json()
        registry_message = registry_json if registry_json != self._last_registry_json else None
        self._last_registry_json = registry_json

        self.sequence += 1
        payload = bytearray(TELEMETRY_HEADER_BYTES + len(records) * TELEMETRY_DRONE_RECORD_BYTES)
        struct.pack_into(
            HEADER_STRUCT,
            payload,
            0,
            self.sequence,
            float(sim.time),
            len(records),
            *self._fleet_stats(sim, drones, records),
        )

        for index, record in enumerate(records):
            struct.pack_into(
                DRONE_RECORD_STRUCT,
                payload,
                TELEMETRY_HEADER_BYTES + index * TELEMETRY_DRONE_RECORD_BYTES,
                record.handle,
                record.state_code,
                record.vehicle_type_code,
                record.corridor_handle,
                record.route_handle,
                record.x,
                record.y,
                record.z,
                record.vx,
                record.vy,
                record.vz,
                record.yaw,
                record.pitch,
                record.roll,
                record.speed_mps,
                record.energy_joules,
                record.power_watts,
            )

        return registry_message, bytes(payload)

    def latest_registry_json(self) -> str:
        return self._last_registry_json or self._registry_json()

    @staticmethod
    def _fleet_stats(sim, drones, records) -> tuple:
        """Header stats block, matching SummaryWriter: state counts over the current
        drones, tactical holds ("waiting" in the summary file), cumulative arrived and
        spawned counters, and total energy of the drones currently in the run."""
        state_counts = {1: 0, 2: 0, 3: 0, 4: 0}
        for record in records:
            if record.state_code in state_counts:
                state_counts[record.state_code] += 1
        holds = sum(1 for drone in drones if bool(getattr(drone, "is_tactical_hold", False)))
        return (
            state_counts[STATE_CODES["TAKEOFF"]],
            state_counts[STATE_CODES["CRUISE"]],
            state_counts[STATE_CODES["LANDING"]],
            state_counts[STATE_CODES["WAITING"]],
            holds,
            int(getattr(sim, "completed_count", 0)),
            int(getattr(sim, "drone_counter", 0)),
            sum(record.energy_joules for record in records),
        )

    def _record_for_drone(self, drone) -> _DroneRecord:
        drone_id = str(getattr(drone, "drone_id", ""))
        vehicle_type = normalize_vehicle_type(getattr(drone, "vehicle_type", VEHICLE_TYPE_QUADROTOR))
        origin = _public_node_id(getattr(drone, "start_node", None))
        destination = _public_node_id(getattr(drone, "end_node", None))
        handle = self._handle_for_drone(drone_id, vehicle_type, origin, destination)
        route_key = self._route_key_for_drone(drone)
        route_handle = self._handle_for_route(route_key) if route_key else 0
        corridor_id = self._current_corridor_id(drone)
        corridor_handle = self._handle_for_corridor(corridor_id) if corridor_id else 0
        state = getattr(drone, "state", "IDLE")
        state_code = STATE_CODES.get(str(state), 1)
        s = drone.dynamics.true_state

        return _DroneRecord(
            handle=handle,
            state_code=state_code,
            vehicle_type_code=VEHICLE_TYPE_CODES.get(vehicle_type, 0),
            corridor_handle=corridor_handle,
            route_handle=route_handle,
            x=_finite(s.x),
            y=_finite(s.y),
            z=_finite(s.z),
            vx=_finite(s.vx),
            vy=_finite(s.vy),
            vz=_finite(s.vz),
            yaw=_finite(s.yaw),
            pitch=_finite(s.pitch),
            roll=_finite(s.roll),
            speed_mps=_finite(getattr(s, "speed", 0.0)),
            energy_joules=_finite(getattr(drone, "energy_consumed", 0.0)),
            power_watts=_finite(getattr(drone, "current_power", 0.0)),
        )

    def _handle_for_drone(self, drone_id: str, vehicle_type: str, origin: str, destination: str) -> int:
        if drone_id in self._drone_handles:
            return self._drone_handles[drone_id]

        handle = self._natural_handle(drone_id, self._drone_registry) or self._next_available_drone_handle()
        self._drone_handles[drone_id] = handle
        self._next_drone_handle = max(self._next_drone_handle, handle + 1)
        self._drone_registry[handle] = {
            "handle": handle,
            "id": drone_id or f"D{handle}",
            "vehicleType": vehicle_type,
            "origin": origin,
            "destination": destination,
        }
        return handle

    def _next_available_drone_handle(self) -> int:
        while self._next_drone_handle in self._drone_registry:
            self._next_drone_handle += 1
        return self._next_drone_handle

    def _handle_for_corridor(self, corridor_id: str) -> int:
        if corridor_id in self._corridor_handles:
            return self._corridor_handles[corridor_id]

        handle = self._natural_handle(corridor_id, self._corridor_registry) or self._next_available_corridor_handle()
        self._corridor_handles[corridor_id] = handle
        self._next_corridor_handle = max(self._next_corridor_handle, handle + 1)
        self._corridor_registry[handle] = {"handle": handle, "id": corridor_id}
        return handle

    def _next_available_corridor_handle(self) -> int:
        while self._next_corridor_handle in self._corridor_registry:
            self._next_corridor_handle += 1
        return self._next_corridor_handle

    def _handle_for_route(self, route_id: str) -> int:
        if route_id in self._route_handles:
            return self._route_handles[route_id]

        handle = self._natural_handle(route_id, self._route_registry) or self._next_available_route_handle()
        self._route_handles[route_id] = handle
        self._next_route_handle = max(self._next_route_handle, handle + 1)
        self._route_registry[handle] = {"handle": handle, "id": route_id}
        return handle

    def _next_available_route_handle(self) -> int:
        while self._next_route_handle in self._route_registry:
            self._next_route_handle += 1
        return self._next_route_handle

    @staticmethod
    def _natural_handle(identifier: str, registry: dict[int, dict[str, Any]]) -> int | None:
        match = re.fullmatch(r"[A-Za-z]?(\d+)", identifier or "")
        if not match:
            return None
        handle = int(match.group(1)) + 1
        return handle if handle > 0 and handle not in registry else None

    @staticmethod
    def _current_corridor_id(drone) -> str:
        corridors = list(getattr(drone, "path_corridors", []) or [])
        index = int(getattr(drone, "current_corridor_idx", -1))
        if 0 <= index < len(corridors):
            return str(getattr(corridors[index], "corridor_id", ""))
        if corridors:
            return str(getattr(corridors[0], "corridor_id", ""))
        return ""

    @staticmethod
    def _route_key_for_drone(drone) -> str:
        route_id = str(getattr(drone, "route_id", "") or "").strip()
        if route_id:
            return route_id
        return TelemetryCodec._path_route_key(drone)

    @staticmethod
    def _path_route_key(drone) -> str:
        corridors = list(getattr(drone, "path_corridors", []) or [])
        corridor_ids = [
            str(getattr(corridor, "corridor_id", ""))
            for corridor in corridors
            if str(getattr(corridor, "corridor_id", ""))
        ]
        corridor_text = ",".join(corridor_ids)
        origin = _public_node_id(getattr(drone, "start_node", None))
        destination = _public_node_id(getattr(drone, "end_node", None))
        return f"od:{origin}->{destination}:{corridor_text}" if corridor_text else f"od:{origin}->{destination}"

    def _registry_json(self) -> str:
        payload = {
            "type": "registry",
            "corridors": [self._corridor_registry[h] for h in sorted(self._corridor_registry)],
            "routes": [self._route_registry[h] for h in sorted(self._route_registry)],
            "drones": [self._drone_registry[h] for h in sorted(self._drone_registry)],
        }
        if self.projection is not None:
            payload["projection"] = self.projection
        return json.dumps(payload, separators=(",", ":"))


def projection_from_network(network) -> dict[str, float] | None:
    projection = getattr(network, "projection", None)
    if projection is None:
        return None
    return projection.as_payload()


def _finite(value, default: float = 0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if math.isfinite(result) else default


def _public_node_id(node) -> str:
    return str(node.node_id) if node is not None else ""


assert struct.calcsize(HEADER_STRUCT) == TELEMETRY_HEADER_BYTES
assert struct.calcsize(DRONE_RECORD_STRUCT) == TELEMETRY_DRONE_RECORD_BYTES
