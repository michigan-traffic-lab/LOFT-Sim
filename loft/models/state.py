from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence


@dataclass(slots=True)
class VehicleState:
    vehicle_type: str = "quadrotor"
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    vz: float = 0.0
    speed: float = 0.0
    dist_on_path: float = 0.0
    accel: float = 0.0
    airspeed: float = 0.0
    groundspeed: float = 0.0
    # Forward progress rate in the active corridor's 3-D path frame. This is
    # distinct from map-horizontal ``groundspeed`` so vertical segments remain
    # visible to following, braking, and flow logic.
    along_path_speed: float = 0.0
    heading: float = 0.0
    heading_rate: float = 0.0
    roll: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0
    roll_rate: float = 0.0
    pitch_rate: float = 0.0
    yaw_rate: float = 0.0
    vertical_speed_air: float = 0.0
    energy_j: float = 0.0
    flight_mode: str = "hover"
    corridor_id: str = ""

    def copy(self) -> "VehicleState":
        return VehicleState(
            self.vehicle_type,
            self.x,
            self.y,
            self.z,
            self.vx,
            self.vy,
            self.vz,
            self.speed,
            self.dist_on_path,
            self.accel,
            self.airspeed,
            self.groundspeed,
            self.along_path_speed,
            self.heading,
            self.heading_rate,
            self.roll,
            self.pitch,
            self.yaw,
            self.roll_rate,
            self.pitch_rate,
            self.yaw_rate,
            self.vertical_speed_air,
            self.energy_j,
            self.flight_mode,
            self.corridor_id,
        )


@dataclass(slots=True)
class EnvironmentSample:
    wind_x: float = 0.0
    wind_y: float = 0.0
    wind_z: float = 0.0
    density: float = 1.225
    temperature_c: float = 15.0
    nav_quality: float = 1.0
    comm_quality: float = 1.0
    visibility_quality: float = 1.0


@dataclass(slots=True)
class MotionTarget:
    """Raw guidance output before performance-aware reference filtering.

    ``nominal_ground_speed_ref`` records the corridor/tactic ground-track
    intent. ``target_airspeed`` is the air-relative command required to pursue
    that intent under the estimated wind. The performance model clips this raw
    target before the low-level tracking dynamics consume it.
    """

    target_airspeed: float = 0.0
    target_heading: float = 0.0
    target_heading_rate: float = 0.0
    target_vertical_speed: float = 0.0
    target_segment: str = "cruise"
    nominal_ground_speed_ref: float = 0.0
    target_altitude_m: float = 0.0
    hold_reason: str = ""
    corridor_id: str = ""


@dataclass(slots=True)
class FeasibleMotion:
    """Filtered reference command and physical envelope for dynamics tracking.

    Instances are produced by the performance-aware safety filter. They carry
    both the command that the low-level controller should try to track and the
    envelope parameters used by the reduced-order dynamics for actuator-noise
    bounds, acceleration limits, turn-rate limits, and energy accounting.
    """

    min_airspeed: float
    max_airspeed: float
    min_vertical_speed: float
    max_vertical_speed: float
    max_accel: float
    max_decel: float
    max_vertical_accel_up: float
    max_vertical_accel_down: float
    max_turn_rate: float
    commanded_airspeed: float
    commanded_heading_rate: float
    commanded_vertical_speed: float
    speed_response_time_constant_s: float = 2.0
    vertical_speed_response_time_constant_s: float = 2.0
    power_required: float = 0.0
    stop_line_dist: float | None = None


@dataclass(slots=True)
class VehiclePerformanceState:
    vehicle_type: str = "quadrotor"
    mass_kg: float = 10.0
    payload_kg: float = 0.0
    soc: float = 1.0
    battery_capacity_j: float = 7.2e6
    total_energy_consumed: float = 0.0
    current_power: float = 0.0


@dataclass(slots=True)
class MissionSegment:
    segment_type: str
    corridor_id: Optional[str] = None
    start_node_id: Optional[str] = None
    end_node_id: Optional[str] = None
    target_altitude_m: float = 0.0
    nominal_ground_speed_mps: float = 0.0
    speed_profile_points: Sequence[tuple[float, float]] = field(default_factory=tuple)
    description: str = ""


@dataclass(slots=True)
class BehaviorIntent:
    corridor_id: str = ""
    nominal_ground_speed_ref: float = 0.0
    target_altitude_m: float = 0.0
    active_segment: str = "cruise"
    has_access: bool = False
    stop_line_dist: float = 0.0


@dataclass(slots=True)
class TacticDecision:
    """
    Output of an airspace-unit local tactical rule.

    Produced by each :class:`~loft.tactics.base.AirspaceUnitTactic` and
    consumed by the guidance layer. The guidance model translates the
    longitudinal ground-track speed reference into a raw 3-D motion target
    (heading, air-relative speed, vertical speed), which is then filtered by
    the performance-aware safety layer before low-level tracking.
    """

    along_speed_ref: float = 0.0
    """Target along-corridor speed (m/s).  Use ``float('inf')`` to signal
    no constraint from this tactic; the performance-aware safety filter clips
    downstream raw guidance targets to feasible limits."""

    hold_reason: str = ""
    """Human-readable reason if the vehicle is being held (empty when moving)."""


@dataclass(slots=True)
class MissionPlan:
    segments: List[MissionSegment] = field(default_factory=list)
    active_index: int = 0
    corridor_segment_indices: List[int] = field(default_factory=list, repr=False)

    def current_segment(self) -> MissionSegment:
        if not self.segments:
            return MissionSegment(segment_type="idle", description="No mission segments")
        idx = min(max(self.active_index, 0), len(self.segments) - 1)
        return self.segments[idx]

    def advance_to_corridor_index(self, corridor_idx: int) -> MissionSegment:
        if not self.segments:
            return self.current_segment()

        if not self.corridor_segment_indices:
            self.corridor_segment_indices = [
                i for i, segment in enumerate(self.segments)
                if segment.corridor_id is not None
                and segment.segment_type in {"climb", "cruise", "descend"}
            ]
        if self.corridor_segment_indices:
            mapped_idx = self.corridor_segment_indices[
                min(max(corridor_idx, 0), len(self.corridor_segment_indices) - 1)
            ]
            self.active_index = mapped_idx
        return self.current_segment()
