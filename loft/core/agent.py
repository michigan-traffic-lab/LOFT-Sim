import collections
import math

from loft.config import settings
from loft.core.cadence import is_due as cadence_is_due
from loft.core.infrastructure import AirspaceUnit, stop_line_distance
from loft.core.rng import COMM, CONTROL, NAV, ONBOARD, active_random_streams
from loft.dynamics import CorridorSixDofDynamics
from loft.environment import CorridorEnvironmentModel
from loft.estimation import VehicleEstimator
from loft.guidance import CorridorGuidanceModel
from loft.core.layer_palette import layer_color_name
from loft.mission import BehaviorIntentModel, MissionPlanner
from loft.netops.density import (
    configured_vicinity_radius_m,
    vicinity_window_km,
)
from loft.models import TacticDecision, VehicleState, normalize_vehicle_type
from loft.models.vehicle import FALLBACK_MAX_DECEL
from loft.performance import VehiclePerformanceModel
from loft.safety import ContingencyLayer
from loft.tactics import CorridorTactic, IntersectionTactic, VertiportTactic
from loft.vehicle.awareness import TrafficAwareness

# Traffic-track fusion tunables. The implementation lives in
# loft.vehicle.awareness, which reads these lazily each call; they stay here
# because experiment scripts override them at this import path (e.g.
# `import loft.core.agent as agent_mod; agent_mod.TRAFFIC_FUSION_MODE = ...`).
# Allowed values: "default" (inverse-variance) | "best" (single tightest) | "onboard_first".
TRAFFIC_FUSION_MODE = "default"

# Fusion uncertainty model (see TrafficAwareness.fuse_tracks):
#   sigma(track)^2 = position_error_std^2 + (vel_err*age)^2 + (0.5*a_max*age^2)^2
# The last (coast) term inflates a STALE track's variance to account for the unknown maneuver
# over the extrapolation horizon (e.g. a braking leader). This is what makes a latent, forward
# dead-reckoned communication track be correctly down-weighted instead of dominating the
# inverse-variance blend with an artificially tiny sigma (the cause of the L0>L1 nominal artifact).
FUSION_MANEUVER_ACCEL_MPS2 = 3.0       # a_max for coast-time covariance inflation
COMM_BROADCAST_POS_ERR_STD_M = 3.0     # base position error of a broadcast track (GPS/nav level)
COMM_BROADCAST_VEL_ERR_STD_MPS = 0.5


class DroneState:
    IDLE = "IDLE"
    TAKEOFF = "TAKEOFF"
    CRUISE = "CRUISE"
    LANDING = "LANDING"
    WAITING = "WAITING"
    COMPLETED = "COMPLETED"


class Drone:
    def __init__(
        self,
        drone_id,
        start_node,
        end_node,
        path_corridors,
        start_time=0.0,
        environment_model=None,
        vehicle_type=None,
        speed_profile=None,
        priority_class="regular",
        priority_rank=0,
        service_class="",
        request_id="",
        route_id="",
        traffic_awareness_provider=None,
        tactical_cfg=None,
        ops=None,
        random_streams=None,
    ):
        # The run's named random streams, handed down to the three vehicle
        # components that draw: the estimator (nav), traffic awareness (comm
        # and onboard) and the dynamics (control). Passed rather than reached
        # for, on the same argument as ``settings`` -- see
        # ``loft.config.settings.load_settings``. Standalone construction
        # falls back to the process registry.
        self.random_streams = (
            active_random_streams() if random_streams is None else random_streams
        )
        self.drone_id = drone_id
        self.vehicle_type = normalize_vehicle_type(vehicle_type or settings.active.vehicle.vehicle_type)
        self.start_node = start_node
        self.end_node = end_node
        self.path_corridors = path_corridors
        self.start_time = start_time
        self.route_id = str(route_id or "")
        self.route_key = self.route_id or self._path_route_key()

        self.state = DroneState.IDLE
        self.current_corridor_idx = -1

        self.mission_planner = MissionPlanner()
        self.behavior_model = BehaviorIntentModel()
        self.speed_profile = list(speed_profile or [])
        self.mission_plan = self.mission_planner.build_plan(
            start_node,
            end_node,
            path_corridors,
            speed_profile=self.speed_profile,
        )
        self.environment_model = environment_model or CorridorEnvironmentModel()
        self.traffic_awareness_provider = traffic_awareness_provider
        # Operation-to-execution interface: all element interactions (node
        # access, pad capacity, corridor transitions) go through the network
        # operation layer. Standalone construction gets a local pass-through.
        if ops is None:
            from loft.netops import ElementOperationsManager, OperationToExecutionInterface

            ops = OperationToExecutionInterface(ElementOperationsManager(None))
        self.ops = ops
        self.awareness = TrafficAwareness(
            self,
            comm_rng=self.random_streams.numpy(COMM),
            onboard_rng=self.random_streams.numpy(ONBOARD),
        )
        self.estimator = VehicleEstimator(rng=self.random_streams.numpy(NAV))
        self.intent_guidance = CorridorGuidanceModel()
        self.contingency_layer = ContingencyLayer()
        self.performance = VehiclePerformanceModel(vehicle_type=self.vehicle_type)
        self.dynamics = CorridorSixDofDynamics(
            vehicle_type=self.vehicle_type,
            rng=self.random_streams.numpy(CONTROL),
        )

        # Airspace-unit local tactical rule instances.
        # The intersection tactic is stateful (owns FCFS / protected-zone state).
        # Default models come from the effective Operation Strategy; typed
        # per-element strategy/ACI rules may override them.
        self.tactical_cfg = dict(tactical_cfg or {})
        self.corridor_tactic = CorridorTactic(model=self.tactical_cfg.get("corridor_model"))
        self.vertiport_tactic = VertiportTactic(model=self.tactical_cfg.get("vertiport_model"))
        self.intersection_tactic = IntersectionTactic(model=self.tactical_cfg.get("intersection_model"))
        self.departure_node = start_node if start_node.requires_access_control() else None
        self.departure_node_reserved = False

        # Trip statistics (populated during simulation, consumed by TripInfoWriter)
        self.depart_time: float = None          # wall-clock sim time when IDLE → active
        self.arrive_time: float = None          # sim time when mission completes
        self.total_waiting_time_s: float = 0.0  # cumulative tactical hold / queue time
        self.node_hold_count: int = 0           # number of distinct intersection holds
        self.route_length_m: float = sum(c.length for c in path_corridors)
        self.priority_class: str = str(priority_class or "regular")
        self.priority_rank: int = int(priority_rank or 0)
        self.service_class: str = str(service_class or "")
        # Strategic demand-request identity (policy-log traceability).
        self.request_id: str = str(request_id or "")
        # Unimpeded (free-flow) route duration from the shared element-ETA
        # estimate: the airborne-delay baseline (realized duration minus this)
        # isolates tactical interaction delay from route length differences.
        self.unimpeded_duration_s: float = self._unimpeded_duration()
        self._was_holding: bool = False         # previous-step hold state for edge detection

        # clamp-ok: a rate is inverted into a period, so zero or negative is
        # a domain error, not a slower cadence. 0.1 Hz is already a 10 s period.
        self.comm_update_period = 1.0 / max(
            0.1, settings.active.uncertainty.comm.update_rate
        )
        self.last_comm_update_time = None

        self.manual_speed_command = None
        self.manual_speed_until_s = None
        self.manual_speed_transition_start_s = None
        self.manual_speed_transition_start_mps = None
        self.last_allowed_ground_speed_mps = None
        self.last_effective_ground_speed_target_mps = None
        self.aci_hold_active = False
        self.aci_hold_reason = ""
        self.aci_target_headway_m = None
        self.aci_route_override = False
        self.hold_reason = ""
        self.closure_hold = False
        self._closure_constraint_signature = None
        self._current_operation_time_s = float(start_time or 0.0)
        self.safety_override_active = False
        self.safety_override_reason = ""
        self.vertiport_hold = False
        # A short vertiport-to-vertiport corridor can overlap its departure
        # and arrival terminal zones.  Track each held node resource
        # independently so acquiring the destination pad cannot overwrite and
        # leak the origin pad reservation.
        self._held_terminal_slots = {}
        self._actual_flight_phase = "cruise"
        self.last_motion_target = None
        # clamp-ok: rate inverted into a period; zero is a domain error.
        self.control_update_period = 1.0 / max(
            0.1, settings.active.guidance.control_update_rate
        )
        self.last_control_update_time = None
        # clamp-ok: rate inverted into a period; zero is a domain error.
        self.dynamics_update_period = 1.0 / max(
            0.1, settings.active.dynamics.update_rate
        )

        # History buffers are sized in SECONDS, not in samples. A sample count
        # is a duration divided by a cadence, and both cadences here are
        # configurable: at shipped defaults ``maxlen=100`` comm samples spanned
        # 39.6 s and ``maxlen=1000`` true-state samples spanned 49.8 s, but
        # raising ``uncertainty.comm.update_rate`` or ``dynamics.update_rate``
        # would silently shorten the window a consumer can look back over --
        # and the requirement is a lookback DURATION: the surveillance and
        # awareness channels ask for the state at ``now - latency``.
        self.state_history = collections.deque(
            maxlen=_history_capacity(self.comm_update_period)
        )
        self.true_state_history = collections.deque(
            maxlen=_history_capacity(self.dynamics_update_period)
        )
        # Sub-step scheduling state for estimation/control/communication
        # cadences whose period DIFFERS from the macro time step (faster
        # cadences fire inside the dynamics sub-step loop; slower ones follow
        # an explicit due-time schedule immune to float-comparison drift).
        # With the default configuration (periods equal to the macro step)
        # the ``*_on_subgrid`` flags stay False and every gating below follows
        # the legacy macro-clock code path bit-for-bit, including the order of
        # the estimator's draws on its ``nav`` stream (loft.core.rng).
        self._next_estimation_due = None
        self._est_on_subgrid = False
        self._ctl_on_subgrid = False
        self._comm_on_subgrid = False
        self._mission_segment_cache_idx = None
        self._mission_segment_cache = None
        self._vicinity_density_cache_key = None
        self._vicinity_density_cache = 0.0

        first_corridor = self.path_corridors[0]
        x0, y0, z0 = first_corridor.get_coords(0.0)
        self.dynamics.true_state.x = x0
        self.dynamics.true_state.vehicle_type = self.vehicle_type
        self.dynamics.true_state.y = y0
        self.dynamics.true_state.z = z0
        self.dynamics.true_state.heading = 0.0
        self.dynamics.true_state.yaw = 0.0
        self.dynamics.true_state.airspeed = 0.0
        self.dynamics.true_state.vertical_speed_air = 0.0
        self.dynamics.true_state.energy_j = self.performance.state.battery_capacity
        self.dynamics.true_state.flight_mode = "hover"
        self.dynamics.true_state.corridor_id = first_corridor.corridor_id

        self._layer_color = layer_color_name(first_corridor.altitude)

    def _unimpeded_duration(self) -> float:
        from loft.netops.travel_time import estimate_element_etas

        try:
            etas = estimate_element_etas(
                self.path_corridors,
                0.0,
                speed_profile=self.speed_profile,
            )
        except Exception:
            return 0.0
        corridor_etas = [eta for eta in etas if eta.element_kind == "corridor"]
        return float(corridor_etas[-1].exit_time_s) if corridor_etas else 0.0

    def _path_route_key(self) -> str:
        corridor_ids = [str(getattr(corridor, "corridor_id", "")) for corridor in self.path_corridors]
        corridor_text = ",".join(corridor_id for corridor_id in corridor_ids if corridor_id)
        origin = _public_node_id(self.start_node)
        destination = _public_node_id(self.end_node)
        return f"od:{origin}->{destination}:{corridor_text}" if corridor_text else f"od:{origin}->{destination}"

    # ------------------------------------------------------------------
    # Public properties
    # ------------------------------------------------------------------

    @property
    def x(self):
        return self.dynamics.true_state.x

    @property
    def y(self):
        return self.dynamics.true_state.y

    @property
    def z(self):
        return self.dynamics.true_state.z

    @property
    def speed(self):
        return self.dynamics.true_state.speed

    @property
    def energy_consumed(self):
        return self.performance.total_energy_consumed

    @property
    def current_power(self):
        return self.performance.current_power

    @property
    def soc(self):
        return self.performance.soc

    @property
    def is_intersection_hold(self) -> bool:
        """True while the drone is waiting for FCFS node access."""
        return self.intersection_tactic.is_holding

    @property
    def is_vertiport_hold(self) -> bool:
        """True while the drone is queued for vertiport pad capacity."""
        return self.vertiport_hold

    @property
    def is_tactical_hold(self) -> bool:
        return (
            self.is_intersection_hold
            or self.is_vertiport_hold
            or self.closure_hold
            or self.aci_hold_active
        )

    @property
    def color(self):
        if settings.active.visualization.color_mode == "layer":
            return self._layer_color
        if settings.active.visualization.color_mode == "flight_state":
            if self.state == DroneState.TAKEOFF:
                return "orange"
            if self.state == DroneState.LANDING:
                return "magenta"
            if self.is_tactical_hold:
                return "red"
            if self.state == DroneState.CRUISE:
                return "cyan"
            if self.state == DroneState.WAITING:
                return "cyan"
            if self.state == DroneState.IDLE:
                return "lightgray"
            return "black"
        return "blue"

    # ------------------------------------------------------------------
    # Typed ACI speed-command state
    # ------------------------------------------------------------------

    def clear_manual_speed_command(self) -> None:
        """Return longitudinal speed selection to the tactical layer."""

        self.manual_speed_command = None
        self.manual_speed_until_s = None
        self.manual_speed_transition_start_s = None
        self.manual_speed_transition_start_mps = None

    def set_manual_speed_command(self, speed_mps: float) -> None:
        """Install a persistent ACI target-speed request."""

        self.clear_manual_speed_command()
        self.manual_speed_command = float(speed_mps)

    def start_manual_speed_transition(
        self,
        *,
        current_time_s: float,
        start_speed_mps: float,
        target_speed_mps: float,
        duration_s: float,
    ) -> None:
        """Linearly transition an ACI speed request, then relinquish control."""

        self.clear_manual_speed_command()
        self.manual_speed_command = float(target_speed_mps)
        self.manual_speed_transition_start_s = float(current_time_s)
        self.manual_speed_transition_start_mps = max(0.0, float(start_speed_mps))
        self.manual_speed_until_s = float(current_time_s) + float(duration_s)

    def current_manual_speed_command(
        self,
        current_time_s: float,
        *,
        clear_expired: bool = False,
    ):
        """Return the current requested speed on a persistent/ramped command.

        A ``slowDown`` command interpolates from the ground speed measured when
        it was issued to its requested target.  At the end instant it no
        longer owns speed selection: the tactical layer resumes immediately.
        """

        if self.manual_speed_command is None:
            return None
        if self.manual_speed_transition_start_s is None:
            return float(self.manual_speed_command)

        start_s = float(self.manual_speed_transition_start_s)
        end_s = float(self.manual_speed_until_s)
        now_s = float(current_time_s)
        if now_s >= end_s - 1e-9:
            if clear_expired:
                self.clear_manual_speed_command()
            return None
        duration_s = max(end_s - start_s, 1e-9)
        progress = min(1.0, max(0.0, (now_s - start_s) / duration_s))
        start_speed = float(self.manual_speed_transition_start_mps)
        target_speed = float(self.manual_speed_command)
        return start_speed + progress * (target_speed - start_speed)

    def requested_manual_speed_target(self, current_time_s: float):
        """Return the raw ACI target for diagnostics, not vehicle control."""

        if self.current_manual_speed_command(current_time_s) is None:
            return None
        return float(self.manual_speed_command)

    # ------------------------------------------------------------------
    # Kinematic state helpers
    # ------------------------------------------------------------------

    def determine_operational_state(self, active_segment):
        if active_segment == "climb":
            return DroneState.TAKEOFF
        if active_segment == "descend":
            return DroneState.LANDING
        return DroneState.CRUISE

    def determine_kinematic_state(self, speed, vz):
        """Classify actual climb/descent from estimated vertical speed.

        The hysteresis band prevents noisy estimates from chattering between
        climb/cruise/descent near the configured threshold.
        """
        del speed  # waiting/holding is determined by tactical state, not mode
        threshold = max(
            0.0, float(settings.active.vehicle.climb_rate_threshold)
        )
        hysteresis = min(
            threshold,
            max(0.0, float(settings.active.vehicle.flight_mode_hysteresis)),
        )
        phase = self._actual_flight_phase
        vertical_speed = float(vz)

        if phase == "climb":
            if vertical_speed <= -threshold:
                phase = "descend"
            elif vertical_speed < threshold - hysteresis:
                phase = "cruise"
        elif phase == "descend":
            if vertical_speed >= threshold:
                phase = "climb"
            elif vertical_speed > -threshold + hysteresis:
                phase = "cruise"
        elif vertical_speed >= threshold:
            phase = "climb"
        elif vertical_speed <= -threshold:
            phase = "descend"
        else:
            phase = "cruise"

        self._actual_flight_phase = phase
        self.dynamics.true_state.flight_mode = phase
        return self.determine_operational_state(phase)

    def _current_corridor(self):
        if 0 <= self.current_corridor_idx < len(self.path_corridors):
            return self.path_corridors[self.current_corridor_idx]
        return None

    # ------------------------------------------------------------------
    # Environment / communication helpers
    # ------------------------------------------------------------------

    def _local_vicinity_density(self, current_corridor=None, query_time=None):
        """Vehicles per km within the vicinity radius around this vehicle.

        One definition, shared with the contingency layer's corridor and node
        densities: a count inside a fixed radius over a FIXED window length
        (``loft.netops.density``). The scan below is this call site's spatial
        index -- the active corridor plus its conflicting corridors -- and the
        radius test, not the corridor length, decides membership.

        A slowly-varying aggregate: within one fast-time instant the value is
        cached, so per-sub-step and per-observer recomputation collapses to
        one neighborhood scan per vehicle per step.
        """
        current_corridor = current_corridor or self._current_corridor()
        if current_corridor is None:
            return 0.0

        if query_time is not None:
            cache_key = (id(current_corridor), float(query_time))
            if self._vicinity_density_cache_key == cache_key:
                return self._vicinity_density_cache
        else:
            cache_key = None

        radius_m = configured_vicinity_radius_m()
        radius_sq = radius_m * radius_m
        my_state = self.dynamics.true_state
        my_x = float(my_state.x)
        my_y = float(my_state.y)
        my_z = float(my_state.z)
        nearby_vehicle_count = 0

        conflicting_corridors = current_corridor.conflicting_corridors
        if not conflicting_corridors:
            search_corridors = (current_corridor,)
        else:
            search_corridors = []
            seen_corridors = set()
            for corridor in (current_corridor, *conflicting_corridors):
                if corridor is None or id(corridor) in seen_corridors:
                    continue
                seen_corridors.add(id(corridor))
                search_corridors.append(corridor)

        for corridor in search_corridors:
            for other in corridor.active_drones:
                if other is self or other.state == DroneState.COMPLETED:
                    continue
                other_state = other.dynamics.true_state
                dx = float(other_state.x) - my_x
                dy = float(other_state.y) - my_y
                dz = float(other_state.z) - my_z
                if dx * dx + dy * dy + dz * dz <= radius_sq:
                    nearby_vehicle_count += 1

        density = nearby_vehicle_count / vicinity_window_km(radius_m)
        if cache_key is not None:
            self._vicinity_density_cache_key = cache_key
            self._vicinity_density_cache = density
        return density

    def get_traffic_awareness_state(self, target_drone, query_time, current_corridor=None):
        """Fused surrounding-traffic estimate; see loft.vehicle.awareness."""
        return self.awareness.traffic_awareness_state(
            target_drone,
            query_time,
            current_corridor=current_corridor,
        )

    # ------------------------------------------------------------------
    # Queue barrier (for stop-line dist override when drones queue ahead)
    # ------------------------------------------------------------------

    # Leaders slower than this are treated as (part of) a standing queue and
    # always project a mechanism-level barrier, regardless of the follower's
    # own hold state. Matches the airborne-queue speed classification used by
    # the safety-metrics writer.
    QUEUE_BARRIER_SPEED_MPS = 5.0

    def _same_corridor_queue_barrier(self, current_corridor, slow_only: bool = False):
        """Return the position of the nearest ahead drone minus QUEUE_GAP, or None.

        With ``slow_only`` the barrier considers only leaders below
        ``QUEUE_BARRIER_SPEED_MPS``: outside an explicit hold, following keeps
        normal in-corridor separation via (imperfect) perception, but a
        standing queue tail still gets a hard true-position floor so a stale
        dead-reckoned track can never carry a follower into the queue.
        """
        if current_corridor is None:
            return None

        my_dist = self.dynamics.true_state.dist_on_path
        nearest_barrier = None
        for other in current_corridor.active_drones:
            if other is self or other.state == DroneState.COMPLETED:
                continue
            other_state = other.dynamics.true_state
            other_dist = other_state.dist_on_path
            if other_dist <= my_dist:
                continue
            if (
                slow_only
                and getattr(other_state, "along_path_speed", other_state.groundspeed)
                >= self.QUEUE_BARRIER_SPEED_MPS
            ):
                continue

            queue_gap = (
                getattr(current_corridor, "queue_gap", None)
                or settings.active.separation.queue_gap
            )
            candidate = max(0.0, other_dist - queue_gap)
            if nearest_barrier is None or candidate < nearest_barrier:
                nearest_barrier = candidate

        return nearest_barrier

    def _upcoming_arrival_terminal_zone(self):
        """Return ``(corridor, zone, route_distance_to_entry)`` for arrival."""
        if not self.path_corridors:
            return None
        start_idx = max(0, int(self.current_corridor_idx))
        last_idx = len(self.path_corridors) - 1
        if start_idx > last_idx:
            return None
        route_distance = 0.0
        for idx in range(start_idx, last_idx + 1):
            corridor = self.path_corridors[idx]
            local_start = (
                float(self.dynamics.true_state.dist_on_path)
                if idx == self.current_corridor_idx
                else 0.0
            )
            if idx == last_idx and corridor.arrival_terminal_zone is not None:
                zone = corridor.arrival_terminal_zone
                return corridor, zone, max(
                    0.0,
                    route_distance + float(zone.start_dist) - local_start,
                )
            route_distance += max(0.0, float(corridor.length) - local_start)
        return None

    def _distance_to_terminal_resource(self, node):
        upcoming = self._upcoming_arrival_terminal_zone()
        if upcoming is None:
            return None
        _corridor, zone, distance = upcoming
        return distance if zone.node is node else None

    def _request_vertiport_slot(
        self,
        node,
        mark_hold: bool = True,
        *,
        terminal_role: str,
    ) -> bool:
        if node is None:
            return True
        granted = self.ops.request_vertiport_slot(node, self)
        if granted:
            # For a loop route whose departure and arrival use the same node
            # resource, promoting departure -> arrival keeps the single pad
            # slot continuously held through overlapping terminal zones.
            self._held_terminal_slots[node] = str(terminal_role)
            self.vertiport_hold = False
            return True
        if mark_hold:
            self.vertiport_hold = True
            if node.is_temporarily_closed(
                getattr(self, "_current_operation_time_s", None)
            ):
                self.hold_reason = "vertiport closed"
            else:
                self.hold_reason = "vertiport pad capacity"
        return False

    def _yield_departure_resources(self, current_time) -> None:
        """Give back the pad queue entry/slot and node grant of a held IDLE vehicle."""
        departure_zone = (
            self.path_corridors[0].departure_terminal_zone if self.path_corridors else None
        )
        node = departure_zone.node if departure_zone is not None else None
        if node is not None and (
            self in getattr(node, "vertiport_queue", ())
            or self in getattr(node, "vertiport_slots", ())
        ):
            self.ops.release_vertiport_slot(node, self)
            self._held_terminal_slots.pop(node, None)
        self.vertiport_hold = False
        node = self.departure_node
        if node is not None:
            # Leave the stop-line FCFS queue as well: a held vehicle at its
            # head would otherwise block every later departure through it.
            queue = getattr(node, "queue", None)
            if queue is not None and self in queue:
                queue.remove(self)
            if self.departure_node_reserved:
                self.ops.release_node_access(node, self, current_time, force=True)
                self.departure_node_reserved = False

    def _forget_vertiport_slot(self, node) -> None:
        """Synchronize local ownership when a node releases/reclaims a slot."""
        self._held_terminal_slots.pop(node, None)

    def _release_terminal_slots_if_clear(self, corridor, dist_on_path, *, corridor_exited=False):
        if corridor is None:
            return
        released_any = False
        for node, role in tuple(self._held_terminal_slots.items()):
            zone = corridor.terminal_zone_for_node(node, role=role)
            if zone is None:
                continue
            cleared = (
                zone.role == "departure" and float(dist_on_path) >= zone.end_dist - 1e-6
            ) or (
                zone.role == "arrival"
                and corridor_exited
                and float(dist_on_path) >= zone.end_dist - 1e-6
            )
            if cleared:
                self.ops.release_vertiport_slot(node, self)
                self._forget_vertiport_slot(node)
                released_any = True
        if released_any:
            self.vertiport_hold = False

    def _terminal_capacity_decision(self, estimated_state, current_corridor):
        upcoming = self._upcoming_arrival_terminal_zone()
        if upcoming is None:
            self.vertiport_hold = False
            return TacticDecision(along_speed_ref=float("inf"), hold_reason="")
        _terminal_corridor, zone, distance_to_entry = upcoming
        node = zone.node
        held_role = self._held_terminal_slots.get(node)
        if held_role == zone.role:
            self.vertiport_hold = False
            return TacticDecision(along_speed_ref=float("inf"), hold_reason="")
        if held_role is not None:
            held_zone = _terminal_corridor.terminal_zone_for_node(node, role=held_role)
            zones_touch = bool(
                held_zone is not None
                and held_zone.end_dist >= zone.start_dist - 1e-6
            )
            at_arrival_handoff = bool(
                _terminal_corridor is current_corridor
                and float(estimated_state.dist_on_path) >= zone.start_dist - 1e-6
            )
            if zones_touch and at_arrival_handoff:
                self._held_terminal_slots[node] = zone.role
            # A held departure slot already occupies this same physical node
            # resource.  Keep its role until a touching arrival-zone handoff;
            # for disjoint zones it is released normally and reacquired later.
            self.vertiport_hold = False
            return TacticDecision(along_speed_ref=float("inf"), hold_reason="")
        if self.ops.has_vertiport_slot(node, self):
            self._held_terminal_slots[node] = zone.role
            self.vertiport_hold = False
            return TacticDecision(along_speed_ref=float("inf"), hold_reason="")

        queue_capture_distance = (
            getattr(node, "queue_capture_distance", None)
            or settings.active.separation.queue_capture_distance
        )
        queue_gap = (
            getattr(current_corridor, "queue_gap", None)
            or settings.active.separation.queue_gap
        )
        approach_speed = float(
            getattr(
                estimated_state,
                "along_path_speed",
                getattr(estimated_state, "speed", 0.0),
            )
        )
        # A built vehicle always carries a performance model with its profile's
        # max_decel; the fallback is the retired global default's value, kept
        # so an object without one (a test stub) brakes as it always did.
        # clamp-ok: the result is a divisor in v^2 / (2 * decel).
        braking_distance = (approach_speed * approach_speed) / (
            2.0
            * max(
                0.1,
                float(
                    getattr(
                        self.performance,
                        "max_decel",
                        FALLBACK_MAX_DECEL,
                    )
                ),
            )
        )
        required_stop_dist = max(
            settings.active.separation.stop_distance,
            braking_distance + queue_gap,
        )

        if distance_to_entry <= max(queue_capture_distance, required_stop_dist):
            mark_hold = distance_to_entry <= queue_capture_distance
            if self._request_vertiport_slot(
                node,
                mark_hold=mark_hold,
                terminal_role=zone.role,
            ):
                return TacticDecision(along_speed_ref=float("inf"), hold_reason="")

        if distance_to_entry <= required_stop_dist:
            if distance_to_entry <= queue_capture_distance:
                self.vertiport_hold = True
                return TacticDecision(along_speed_ref=0.0, hold_reason="vertiport pad capacity")
            stop_speed = math.sqrt(
                2.0
                # clamp-ok: a zero deceleration limit makes the braking profile
                # sqrt(0), i.e. an instantaneous stop, not a gentler one.
                * max(
                    0.1,
                    float(
                        getattr(
                            self.performance,
                            "max_decel",
                            FALLBACK_MAX_DECEL,
                        )
                    ),
                )
                * distance_to_entry
            )
            return TacticDecision(along_speed_ref=stop_speed, hold_reason="approaching vertiport pad queue")

        return TacticDecision(along_speed_ref=float("inf"), hold_reason="")

    def _has_node_admission(self, node) -> bool:
        if node is None:
            return True
        return bool(
            getattr(node, "occupier", None) is self
            or getattr(node, "reserved_by", None) is self
            or self.ops.has_vertiport_slot(node, self)
        )

    def _inside_node_resource(self, node) -> bool:
        """Whether the vehicle has already crossed into *node*'s local zone."""
        current_corridor = self._current_corridor()
        if current_corridor is None or current_corridor.end_node is not node:
            return False
        if current_corridor.airspace_unit_at(
            self.dynamics.true_state.dist_on_path
        ) == AirspaceUnit.INTERSECTION:
            return True
        terminal_zone = current_corridor.terminal_zone_for_node(node, role="arrival")
        return bool(
            terminal_zone is not None
            and terminal_zone.contains(
                self.dynamics.true_state.dist_on_path,
                include_end=True,
            )
        )

    def _closure_entry_constraint(
        self,
        current_corridor,
        current_time,
        *,
        dist_on_path=None,
    ):
        """Return the nearest closed downstream entry boundary, if any.

        Closing the active corridor is deliberately ignored: the vehicle is
        already inside and must be allowed to clear it.  Only admission to a
        downstream corridor/node/terminal resource is constrained.
        """
        if current_corridor is None:
            return None
        distance = float(
            self.dynamics.true_state.dist_on_path
            if dist_on_path is None
            else dist_on_path
        )
        candidates = []

        upcoming_terminal = self._upcoming_arrival_terminal_zone()
        if upcoming_terminal is not None:
            terminal_corridor, zone, _distance_to_zone = upcoming_terminal
            node = zone.node
            if (
                terminal_corridor is current_corridor
                and distance < float(zone.start_dist) - 1e-9
                and node.is_temporarily_closed(current_time)
                and not self._has_node_admission(node)
            ):
                candidates.append(
                    (
                        float(zone.start_dist),
                        f"vertiport {_public_node_id(node)} closed",
                        ("vertiport", _public_node_id(node), float(node.closed_until_s)),
                    )
                )

        end_node = current_corridor.end_node
        if (
            end_node is not None
            and end_node.is_temporarily_closed(current_time)
            and not self._has_node_admission(end_node)
            and not self._inside_node_resource(end_node)
        ):
            node_boundary = (
                self._stop_line_distance(current_corridor.length, current_corridor)
                if end_node.requires_access_control()
                else float(current_corridor.length)
            )
            candidates.append(
                (
                    node_boundary,
                    f"node {_public_node_id(end_node)} closed",
                    ("node", _public_node_id(end_node), float(end_node.closed_until_s)),
                )
            )

        next_idx = self.current_corridor_idx + 1
        if next_idx < len(self.path_corridors):
            next_corridor = self.path_corridors[next_idx]
            if next_corridor.is_temporarily_closed(current_time):
                corridor_boundary = (
                    self._stop_line_distance(
                        current_corridor.length,
                        current_corridor,
                    )
                    if current_corridor.end_node.requires_access_control()
                    and not self._has_node_admission(current_corridor.end_node)
                    else float(current_corridor.length)
                )
                candidates.append(
                    (
                        corridor_boundary,
                        f"corridor {next_corridor.corridor_id} closed",
                        (
                            "corridor",
                            next_corridor.corridor_id,
                            float(next_corridor.closed_until_s),
                        ),
                    )
                )

        if not candidates:
            return None
        boundary, reason, signature = min(candidates, key=lambda item: item[0])
        return {
            "boundary_dist": float(boundary),
            "reason": reason,
            "signature": signature,
        }

    # ------------------------------------------------------------------
    # Mission helpers
    # ------------------------------------------------------------------

    def _current_mission_segment(self):
        if self.current_corridor_idx < 0:
            return self.mission_plan.current_segment()
        if self._mission_segment_cache_idx == self.current_corridor_idx:
            return self._mission_segment_cache
        segment = self.mission_plan.advance_to_corridor_index(self.current_corridor_idx)
        self._mission_segment_cache_idx = self.current_corridor_idx
        self._mission_segment_cache = segment
        return segment

    def _stop_line_distance(self, corridor_len, corridor=None):
        """Stop-line distance for queue-barrier purposes.

        One shared definition with the intersection tactic's braking envelope;
        see :func:`loft.core.infrastructure.stop_line_distance`.
        """
        return stop_line_distance(corridor, corridor_len)

    # ------------------------------------------------------------------
    # Tactic selection
    # ------------------------------------------------------------------

    def _current_airspace_unit(self, current_corridor) -> str:
        """Return the airspace unit active at the drone's current path position.

        Reads the pre-computed ``airspace_zones`` on the corridor (set by
        ``AirspaceNetwork.compute_airspace_zones()`` after network load).
        """
        if current_corridor is None:
            return AirspaceUnit.CORRIDOR
        return current_corridor.airspace_unit_at(self.dynamics.true_state.dist_on_path)

    def _select_primary_tactic(self, current_corridor, active_airspace_unit=None):
        """Choose the primary tactic for the drone's current airspace unit.

        ``IntersectionTactic`` is always composed on top of the primary tactic
        by the caller; this method returns only the *primary* rule.

        Unit → primary tactic mapping:
        - ``vertiport_terminal`` → :class:`VertiportTactic`
        - ``corridor``, ``intersection`` → :class:`CorridorTactic`
          (car-following applies in corridor-like regions; IntersectionTactic
          adds its overlay for intersection zones)
        """
        unit = active_airspace_unit or self._current_airspace_unit(current_corridor)
        if unit == AirspaceUnit.VERTIPORT_TERMINAL:
            return self.vertiport_tactic
        return self.corridor_tactic

    def _release_departure_node_if_clear(self, current_time):
        if self.departure_node is None or not self.departure_node_reserved:
            return
        cleared_first_corridor = (
            self.current_corridor_idx > 0
            or (
                self.current_corridor_idx == 0
                and self.dynamics.true_state.dist_on_path >= (
                    self.departure_node.protected_exit_distance
                    or settings.active.separation.protected_exit_distance
                )
            )
        )
        if cleared_first_corridor:
            self.ops.release_node_access(self.departure_node, self, current_time, force=True)
            self.departure_node_reserved = False

    def _prepare_motion(
        self,
        current_corridor,
        corridor_len,
        command_hold_dt,
        current_time,
        t_local=None,
    ):
        # ``current_time`` is the macro-step clock (frozen across the dynamics
        # sub-steps of one macro step, exactly as before). ``t_local`` is the
        # sub-step local clock advanced by the caller's sub-step loop; on the
        # FIRST sub-step of a macro step it equals ``current_time`` exactly.
        # Only estimation/control/communication cadences configured faster
        # than the macro step read ``t_local``; everything else stays on the
        # macro clock so default-rate runs are bit-identical to the legacy
        # behavior.
        if t_local is None:
            t_local = current_time
        next_requires_access_control = current_corridor.end_node.requires_access_control()

        vicinity_density = self._local_vicinity_density(current_corridor, current_time)
        # ``corridor`` routes the corridor-resolved infrastructure support
        # (nav/comm base quality) into the sample the estimator consumes; a
        # corridor without an attachment behaves exactly as before.
        env_sample = self.environment_model.sample(
            self.dynamics.true_state.x,
            self.dynamics.true_state.y,
            self.dynamics.true_state.z,
            current_time,
            vicinity_density_vehpkm=vicinity_density,
            corridor=current_corridor,
        )
        if self._est_on_subgrid:
            # Estimation period differs from the macro step: the agent owns
            # the due schedule on the sub-step clock and forces the refresh
            # (the estimator's internal ``>= period`` gate is float-exact and
            # would spuriously reject a due refresh by ~1e-16 s accumulation
            # error). Between due times the last estimate is held, which is
            # exactly how the rate-limited estimator already behaves between
            # refreshes.
            est_due = (
                self._next_estimation_due is None
                or t_local >= self._next_estimation_due - 1e-9
            )
            if est_due:
                estimated_state = self.estimator.estimate(
                    self.dynamics.true_state,
                    env_sample,
                    t_local,
                    force_refresh=True,
                )
                est_period = self.estimator.update_period
                if self._next_estimation_due is None:
                    self._next_estimation_due = t_local + est_period
                else:
                    self._next_estimation_due += est_period
                    if self._next_estimation_due < t_local + 1e-9:
                        # Fell behind (e.g. an idle gap before departure):
                        # re-anchor the schedule at the current sub-step.
                        self._next_estimation_due = t_local + est_period
            else:
                estimated_state = self.estimator.estimated_state
        else:
            # Default path (period == macro step): macro-clock gating inside
            # the estimator, bit-identical to the legacy behavior (RNG draw
            # order included).
            estimated_state = self.estimator.estimate(
                self.dynamics.true_state, env_sample, current_time
            )
        self.determine_kinematic_state(estimated_state.speed, estimated_state.vz)
        # ``t_local``, not the macro clock. The macro clock is frozen across
        # the dynamics sub-steps of one macro step, so every sub-step appended
        # a distinct STATE under an identical TIMESTAMP: measured at shipped
        # defaults, every duplicate group was exactly size 4 and a 1000-slot
        # buffer held 250 distinct instants. Raising dynamics.update_rate then
        # bought finer integration and no finer track-time resolution, which
        # is not what a rate knob is supposed to do.
        self.true_state_history.append(
            (t_local, self.dynamics.true_state.copy())
        )
        comm_time = t_local if self._comm_on_subgrid else current_time
        comm_due = cadence_is_due(
            self.last_comm_update_time,
            comm_time,
            self.comm_update_period,
        )
        if comm_due:
            self.state_history.append((comm_time, estimated_state.copy()))
            self.last_comm_update_time = comm_time

        stop_line_dist = self._stop_line_distance(corridor_len, current_corridor)
        closure_constraint = self._closure_entry_constraint(
            current_corridor,
            current_time,
            dist_on_path=estimated_state.dist_on_path,
        )
        closure_signature = (
            closure_constraint["signature"] if closure_constraint is not None else None
        )

        # A cadence configured faster than the macro step is gated on the
        # sub-step clock; everything else stays on the macro clock. Both go
        # through one due test, so neither can be the one that compares
        # float-exactly against an accumulated clock.
        control_time = t_local if self._ctl_on_subgrid else current_time
        control_rate_due = cadence_is_due(
            self.last_control_update_time,
            control_time,
            self.control_update_period,
        )
        control_due = (
            control_rate_due
            or self.last_motion_target is None
            or getattr(self.last_motion_target, "corridor_id", None) != current_corridor.corridor_id
            or closure_signature != self._closure_constraint_signature
            # A ramp is time-varying, so sample it on every dynamics update.
            or self.manual_speed_transition_start_s is not None
        )

        if control_due:
            # Context (tactic inputs) is only needed on control updates;
            # in-between dynamics sub-steps reuse the last motion target.
            context = {
                "corridor": current_corridor,
                "corridor_length": corridor_len,
                "stop_line_dist": stop_line_dist,
                "next_node_requires_access_control": next_requires_access_control,
                "has_access": self.intersection_tactic.has_access,
                "mission_segment": self._current_mission_segment(),
                # Active airspace unit at the drone's current position.
                # Tactics read this to adapt their behaviour to the local rule.
                "active_airspace_unit": self._current_airspace_unit(current_corridor),
                # Per-flight operational input from the network operation
                # layer: the local operating rules of the active element,
                # resolved at the same position that selects the primary
                # tactic below (_current_airspace_unit), so the rule always
                # belongs to the tactic that consumes it.
                "operational_input": self.ops.operational_input(
                    self,
                    current_corridor,
                    distance_on_path=self.dynamics.true_state.dist_on_path,
                ),
                "environment": env_sample,
                # Controller uses the estimator's IMPERFECT wind estimate
                # (shared belief), not true wind.
                "wind_estimate": getattr(self.estimator, "estimated_wind", None),
            }
            context["intent"] = self.behavior_model.current_intent(
                mission_segment=context["mission_segment"],
                current_corridor=current_corridor,
                corridor_len=corridor_len,
                has_access=self.intersection_tactic.has_access,
                dist_on_path=estimated_state.dist_on_path,
            )

            # 1. Primary tactic (corridor car-following OR vertiport control).
            primary_tactic = self._select_primary_tactic(
                current_corridor,
                context["active_airspace_unit"],
            )
            primary_decision = primary_tactic.compute_speed_intent(
                command_hold_dt, self, estimated_state, context, control_time
            )

            # 2. Intersection tactic (FCFS access + stop-line decel, always applied).
            intersection_decision = self.intersection_tactic.compute_speed_intent(
                command_hold_dt, self, estimated_state, context, control_time
            )

            # 3. Vertiport pad capacity at the derived arrival terminal zone.
            terminal_decision = self._terminal_capacity_decision(
                estimated_state,
                current_corridor,
            )

            # 4. A closed downstream element is an admission constraint, not
            # an emergency stop for traffic already inside the active
            # corridor.  Apply a normal braking envelope to its entry boundary.
            closure_speed_ref = float("inf")
            closure_reason = ""
            if closure_constraint is not None:
                distance_to_boundary = max(
                    0.0,
                    float(closure_constraint["boundary_dist"])
                    - float(estimated_state.dist_on_path),
                )
                if distance_to_boundary <= settings.active.separation.stop_distance:
                    closure_speed_ref = 0.0
                    self.closure_hold = True
                    closure_reason = closure_constraint["reason"]
                else:
                    closure_speed_ref = math.sqrt(
                        2.0
                        * max(0.1, float(self.performance.max_decel))
                        * distance_to_boundary
                    )
                    self.closure_hold = False
                    closure_reason = f"approaching {closure_constraint['reason']}"
            else:
                self.closure_hold = False
            self._closure_constraint_signature = closure_signature

            # ACI may replace the local corridor speed intent, but it does not
            # bypass controlled-node/vertiport constraints or the downstream
            # contingency and vehicle-performance safety filters.
            requested_speed_ref = self.current_manual_speed_command(
                control_time,
                clear_expired=True,
            )

            # 5. Combine: most restrictive tactical/resource constraint wins.
            # Keep this pre-ACI value so ACI reads can distinguish the allowed
            # safety envelope from the user's raw requested target.
            allowed_speed_ref = min(
                primary_decision.along_speed_ref,
                intersection_decision.along_speed_ref,
                terminal_decision.along_speed_ref,
                closure_speed_ref,
            )
            self.last_allowed_ground_speed_mps = max(0.0, float(allowed_speed_ref))
            along_speed_ref = (
                min(float(requested_speed_ref), allowed_speed_ref)
                if requested_speed_ref is not None
                else allowed_speed_ref
            )
            hold_reason = (
                closure_reason
                or terminal_decision.hold_reason
                or intersection_decision.hold_reason
                or primary_decision.hold_reason
            )
            if self.aci_hold_active:
                along_speed_ref = 0.0
                hold_reason = self.aci_hold_reason or "ACI hold"
            combined_decision = TacticDecision(along_speed_ref=along_speed_ref, hold_reason=hold_reason)
            # Observation only, for the contingency layer's clamp channel: the
            # raw ACI/manual request before the safety envelope capped it, and
            # the envelope itself.  Neither key is read by any tactic or by
            # guidance, and neither changes a command.
            context["requested_ground_speed_mps"] = requested_speed_ref
            context["allowed_ground_speed_mps"] = allowed_speed_ref

            # 6. Intent/guidance model: geometric conversion from local
            # ground-track intent to a raw air-relative MotionTarget.
            motion_target = self.intent_guidance.compute_target(combined_decision, estimated_state, context)

            # 7. Per-drone contingency extension point for vehicle-level overrides.
            motion_target = self.contingency_layer.evaluate(
                motion_target,
                combined_decision,
                estimated_state,
                context,
                control_time,
            )
            motion_target.corridor_id = current_corridor.corridor_id
            self.safety_override_active = self.contingency_layer.override_active
            self.safety_override_reason = self.contingency_layer.override_reason
            self.last_effective_ground_speed_target_mps = max(
                0.0,
                float(motion_target.nominal_ground_speed_ref),
            )
            self.last_motion_target = motion_target
            self.last_control_update_time = control_time
        else:
            motion_target = self.last_motion_target

        feasible_motion = self.performance.filter_reference(motion_target, estimated_state, env_sample)
        self.hold_reason = motion_target.hold_reason

        # Override stop-line dist when other drones are queued ahead.
        # The same-corridor queue barrier is the mechanism-level separation
        # floor for airborne queues: perception-driven following can overshoot
        # when a leader decelerates hard (stale broadcast + dead-reckoning
        # overestimates the gap), so any queue-forming hold — node access OR
        # vertiport pad capacity — must pin the braking envelope to the true
        # position of the vehicle ahead.
        node_queue_pending = next_requires_access_control and not self.intersection_tactic.has_access
        upcoming_terminal = self._upcoming_arrival_terminal_zone()
        pad_node = upcoming_terminal[1].node if upcoming_terminal is not None else None
        pad_queue_pending = (
            pad_node is not None
            and self._held_terminal_slots.get(pad_node) != upcoming_terminal[1].role
            and not self.ops.has_vertiport_slot(pad_node, self)
        )
        queue_barrier = self._same_corridor_queue_barrier(
            current_corridor,
            slow_only=not (node_queue_pending or pad_queue_pending),
        )
        if node_queue_pending:
            feasible_motion.stop_line_dist = stop_line_dist
        if pad_queue_pending and upcoming_terminal[0] is current_corridor:
            terminal_boundary = float(upcoming_terminal[1].start_dist)
            existing = feasible_motion.stop_line_dist
            feasible_motion.stop_line_dist = (
                terminal_boundary if existing is None else min(existing, terminal_boundary)
            )
        if closure_constraint is not None:
            closure_boundary = float(closure_constraint["boundary_dist"])
            existing = feasible_motion.stop_line_dist
            feasible_motion.stop_line_dist = (
                closure_boundary
                if existing is None
                else min(existing, closure_boundary)
            )
        if queue_barrier is not None:
            existing = feasible_motion.stop_line_dist
            feasible_motion.stop_line_dist = (
                queue_barrier if existing is None else min(existing, queue_barrier)
            )

        return motion_target, feasible_motion, env_sample

    # ------------------------------------------------------------------
    # Main update loop
    # ------------------------------------------------------------------

    def _hold_at_corridor_end(self, corridor_len, reason, *, closure=False) -> None:
        """Pin the vehicle to its current resource without crossing boundary."""
        self.dynamics.true_state.dist_on_path = float(corridor_len)
        self.dynamics.true_state.vx = 0.0
        self.dynamics.true_state.vy = 0.0
        self.dynamics.true_state.vz = 0.0
        self.dynamics.true_state.groundspeed = 0.0
        self.dynamics.true_state.along_path_speed = 0.0
        self.dynamics.true_state.speed = 0.0
        self.closure_hold = bool(closure)
        self.hold_reason = str(reason or "downstream entry blocked")
        self.last_effective_ground_speed_target_mps = 0.0
        self.state = DroneState.WAITING
        self.last_motion_target = None

    def update(self, dt, current_time):
        if self.state == DroneState.COMPLETED:
            return
        self._current_operation_time_s = float(current_time)

        # Accumulate only explicit tactical holds. Low speed during normal
        # acceleration, climb, or landing is not queueing delay.
        if self.depart_time is not None:
            actively_waiting = self.state == DroneState.WAITING and self.is_tactical_hold
            if actively_waiting:
                self.total_waiting_time_s += dt
            if actively_waiting and not self._was_holding:
                self.node_hold_count += 1
            self._was_holding = actively_waiting

        # Advance protected-zone state machine before building context.
        self.intersection_tactic.update_protected_zone(
            self,
            self.current_corridor_idx,
            self.dynamics.true_state.dist_on_path,
            current_time,
        )

        if self.state == DroneState.IDLE:
            if current_time >= self.start_time:
                if self.aci_hold_active:
                    # An ACI hold on a vehicle still at its origin keeps it on
                    # the ground: it neither queues for nor occupies a pad,
                    # holds no departure-node grant, and does not record a
                    # departure until resume(). The IDLE branch used to ignore
                    # the hold, so the vehicle took its pad and corridor entry
                    # as if released and then hovered at the pad, with its
                    # spawn time reported as the actual departure.
                    self._yield_departure_resources(current_time)
                    self.hold_reason = str(self.aci_hold_reason or "ACI hold")
                    return
                first_corridor = self.path_corridors[0]
                if not self.ops.can_enter_corridor(first_corridor, self, current_time):
                    self.closure_hold = True
                    if first_corridor.is_temporarily_closed(current_time):
                        self.hold_reason = f"corridor {first_corridor.corridor_id} closed"
                    else:
                        self.hold_reason = (
                            f"node {_public_node_id(first_corridor.start_node)} closed"
                        )
                    return
                self.closure_hold = False
                departure_zone = self.path_corridors[0].departure_terminal_zone
                first_vertiport_node = departure_zone.node if departure_zone is not None else None
                if first_vertiport_node is not None and not self._request_vertiport_slot(
                    first_vertiport_node,
                    terminal_role="departure",
                ):
                    return

                if self.departure_node is not None and not self.departure_node_reserved:
                    granted = self.ops.request_node_access(self.departure_node, self, current_time, eta_to_node=0.0)
                    if not granted:
                        return
                    self.departure_node_reserved = True

                self.state = DroneState.CRUISE
                self.current_corridor_idx = 0
                self.depart_time = current_time
                if self.path_corridors:
                    if not self.ops.notify_corridor_entered(
                        self.path_corridors[0], self, current_time
                    ):
                        # A final authoritative admission check failed.  Keep
                        # the vehicle at its origin and retry after reopening.
                        self.state = DroneState.IDLE
                        self.current_corridor_idx = -1
                        self.depart_time = None
                        self.closure_hold = True
                        self.hold_reason = "departure corridor entry closed"
                        return
            else:
                return

        # -----------------------------------------------------------------
        # Low-level tracking and dynamics loop (sub-steps at
        # DYNAMICS_UPDATE_RATE). The dynamics module injects actuator/control
        # uncertainty and propagates the true state under wind. The reduced-
        # order dynamics keep the written state within the configured vehicle
        # envelope as an implementation guard, not as a separate controller
        # stage.
        # -----------------------------------------------------------------
        # Estimation/control/communication cadences whose period differs from
        # this macro step are honored on a local sub-step clock (t_local):
        # faster cadences fire inside the dynamics sub-step loop; slower ones
        # get a due-time schedule with a small tolerance, so e.g. a 0.4 s
        # period reliably fires every other 0.2 s macro step instead of
        # occasionally slipping a step on float accumulation error. With the
        # default configuration (periods EQUAL to the macro step) the flags
        # stay False and _prepare_motion follows the legacy macro-clock
        # gating bit-for-bit (draw order on each subsystem's stream included).
        self._est_on_subgrid = abs(self.estimator.update_period - dt) > 1e-9
        self._ctl_on_subgrid = abs(self.control_update_period - dt) > 1e-9
        self._comm_on_subgrid = abs(self.comm_update_period - dt) > 1e-9
        elapsed_dt = 0.0
        remaining_dt = dt
        while remaining_dt > 1e-9 and self.state != DroneState.COMPLETED:
            if self.current_corridor_idx >= len(self.path_corridors):
                break

            current_corridor = self.path_corridors[self.current_corridor_idx]
            corridor_len = current_corridor.length
            sub_dt = min(remaining_dt, self.dynamics_update_period)
            # ``sub_dt`` is the INTEGRATOR's step and belongs to the dynamics
            # alone. The tactic layer is handed the interval its command will
            # be HELD for -- the control period -- because a following model
            # returns ``v + a * dt`` and the command it produces is reused by
            # every dynamics sub-step until the next control update. Handing it
            # ``sub_dt`` made every car-following speed increment realize a
            # quarter of the interval it was integrated over at shipped
            # defaults (0.05 s sub-step, 0.2 s control period).
            command_hold_dt = self.control_update_period
            # Local clock within this macro step. On the first sub-step
            # elapsed_dt == 0.0, so t_local equals current_time EXACTLY and
            # boundary-due updates fire before the first dynamics sub-step,
            # just as they always have.
            t_local = current_time + elapsed_dt
            motion_target, feasible_motion, env_sample = self._prepare_motion(
                current_corridor,
                corridor_len,
                command_hold_dt,
                current_time,
                t_local,
            )

            self.dynamics.step(
                sub_dt,
                motion_target,
                feasible_motion,
                env_sample,
                current_corridor,
            )
            self.performance.update_energy(sub_dt, self.dynamics.true_state, feasible_motion)
            self.dynamics.true_state.corridor_id = current_corridor.corridor_id
            if self.is_tactical_hold:
                self.state = DroneState.WAITING
            else:
                self.state = self.determine_operational_state(self._actual_flight_phase)

            self._release_terminal_slots_if_clear(
                current_corridor,
                self.dynamics.true_state.dist_on_path,
            )

            if self.dynamics.true_state.dist_on_path >= corridor_len:
                # Handoff backpressure: when the downstream queue has spilled
                # back to the next corridor's entry, hold at the current
                # corridor's end instead of stacking on top of the spilled
                # vehicles at dist 0.  The queue tail then extends naturally
                # into this corridor and its queue barrier keeps the spacing.
                next_idx = self.current_corridor_idx + 1
                if next_idx < len(self.path_corridors):
                    next_corridor = self.path_corridors[next_idx]
                    if not self.ops.can_enter_corridor(
                        next_corridor, self, current_time
                    ):
                        reason = (
                            f"corridor {next_corridor.corridor_id} closed"
                            if next_corridor.is_temporarily_closed(current_time)
                            else f"node {_public_node_id(next_corridor.start_node)} closed"
                        )
                        self._hold_at_corridor_end(
                            corridor_len,
                            reason,
                            closure=True,
                        )
                        break
                    entry_gap = (
                        getattr(next_corridor, "queue_gap", None)
                        or settings.active.separation.queue_gap
                    )
                    entry_blocked = any(
                        other.state != DroneState.COMPLETED
                        and other.dynamics.true_state.dist_on_path < entry_gap
                        for other in next_corridor.active_drones
                    )
                    if entry_blocked:
                        self._hold_at_corridor_end(
                            corridor_len,
                            "downstream queue blocks corridor entry",
                        )
                        break
                else:
                    final_constraint = self._closure_entry_constraint(
                        current_corridor,
                        current_time,
                    )
                    if final_constraint is not None:
                        self._hold_at_corridor_end(
                            corridor_len,
                            final_constraint["reason"],
                            closure=True,
                        )
                        break

                self._release_departure_node_if_clear(current_time)
                self.ops.notify_corridor_exited(current_corridor, self, current_time)
                self._release_terminal_slots_if_clear(
                    current_corridor,
                    corridor_len,
                    corridor_exited=True,
                )
                self.current_corridor_idx += 1
                self.dynamics.true_state.dist_on_path = 0.0

                if self.current_corridor_idx >= len(self.path_corridors):
                    self.intersection_tactic.on_mission_complete(self, current_time)
                    if self.departure_node is not None and self.departure_node_reserved:
                        self.ops.release_node_access(self.departure_node, self, current_time, force=True)
                        self.departure_node_reserved = False
                    self.hold_reason = ""
                    self.last_motion_target = None
                    self.state = DroneState.COMPLETED
                    self.arrive_time = current_time
                    break

                next_corridor = self.path_corridors[self.current_corridor_idx]
                self.ops.notify_corridor_entered(next_corridor, self, current_time)
                nx, ny, nz = next_corridor.get_coords(0.0)
                self.dynamics.true_state.x = nx
                self.dynamics.true_state.y = ny
                self.dynamics.true_state.z = nz
                self.dynamics.true_state.corridor_id = next_corridor.corridor_id
                # ``dist_on_path`` is frame-local to the corridor, so the held
                # estimate is invalid the moment the index advances. The
                # estimator only re-anchors on a refresh, which is up to a full
                # estimation period away; re-anchor here, at the mutator, so no
                # sub-step consumes the old frame.
                self.estimator.reanchor_corridor(next_corridor.corridor_id, 0.0)
                self.intersection_tactic.on_corridor_advance()
                self.last_motion_target = None

            self._release_departure_node_if_clear(current_time)
            elapsed_dt += sub_dt
            remaining_dt -= sub_dt



#: How far back any perception channel may look, in SECONDS. The surveillance
#: and comm channels request a state at ``now - latency`` and dead-reckon from
#: the nearest entry, so the buffer has to span the worst latency plus a margin
#: for a vehicle that has just been idle; 60 s is roughly 30x the measured p99
#: lookback of 1.633 s. The sample capacity is DERIVED from it and the cadence,
#: never the reverse.
STATE_HISTORY_SECONDS = 60.0


def _history_capacity(update_period: float) -> int:
    """Samples needed to span :data:`STATE_HISTORY_SECONDS` at *update_period*."""
    period = max(1e-6, float(update_period))
    return max(2, int(math.ceil(STATE_HISTORY_SECONDS / period)) + 1)


def _public_node_id(node) -> str:
    return str(node.node_id)
