"""Abstract base class for airspace-unit local tactical rules."""

from __future__ import annotations

from abc import ABC, abstractmethod
import math

from loft.config import settings
from loft.config.operation_strategy import FOLLOWING_MODEL_VOCAB
from loft.models import TacticDecision


class AirspaceUnitTactic(ABC):
    """
    Unified interface for airspace-unit-level local tactical rules.

    Each concrete subclass encapsulates the longitudinal control logic for one
    airspace-unit type: corridor cruising, intersection conflict control,
    or derived vertiport-terminal-zone control. All tactics
    expose the same :meth:`compute_speed_intent` interface so the guidance
    layer can compose them into a raw motion intent before performance-aware
    reference filtering.

    Helper methods for leader detection and Newell car-following are provided
    here because they are shared across multiple concrete tactic types.

    Interval convention
    -------------------
    Every method here takes ``command_hold_dt``: the interval the command it
    returns will actually be HELD for, which is the agent's
    ``control_update_period``. It is deliberately not the dynamics integration
    sub-step. A following model returns a speed *reference* of the form
    ``v + a * dt``, so handing it the 0.05 s sub-step while the command is
    reused for the whole 0.2 s control period realizes a quarter of the
    configured acceleration per control interval and makes the closed-loop
    transient depend on ``dynamics.update_rate`` -- a knob that must change
    integration accuracy and nothing else.
    """

    # ------------------------------------------------------------------
    # Shared leader-following helpers
    # ------------------------------------------------------------------

    # Candidate pre-screening for leader search. Which corridor-mates are
    # perception CANDIDATES is simulation mechanics (spatial indexing over the
    # element's flight list); the perceived state used for control still comes
    # exclusively from the traffic-awareness channels. Screening keeps the
    # nearest few vehicles that are plausibly ahead instead of running the
    # full three-channel perception pipeline against every corridor-mate,
    # which made each control update O(k) heavy perceptions (O(k^2) per
    # corridor). The margin absorbs perception noise around the ego position
    # (onboard error <= ~15 m, comm dead-reckoning error ~ speed x latency).
    LEADER_SCREEN_MARGIN_M = 60.0
    LEADER_SCREEN_MAX_CANDIDATES = 3

    def _find_closest_leader(self, my_drone, current_corridor, query_time):
        """Return *(leader, gap_m, perceived_state)* of the nearest ahead drone.

        ``query_time`` must be the current simulation time: traffic-awareness
        channels use it to select and age their tracks, so a stale timestamp
        makes every perceived leader state stale as well.

        Returns ``(None, inf, None)`` when there is no leader or no corridor.
        """
        if current_corridor is None:
            return None, float("inf"), None

        # Ego knows only its OWN estimate of along-track position, not the ground truth.
        my_est = getattr(getattr(my_drone, "estimator", None), "estimated_state", None)
        my_dist = my_est.dist_on_path if my_est is not None else my_drone.dynamics.true_state.dist_on_path

        # Nearest vehicles ahead (by true along-track position) are the real
        # leader candidates; the nearest vehicle inside the behind-margin band
        # is kept as well because perception noise can flip its ordering.
        ahead = []
        behind_in_margin = []
        screen_floor = my_dist - self.LEADER_SCREEN_MARGIN_M
        for other_drone in current_corridor.active_drones:
            if other_drone is my_drone or other_drone.state == "COMPLETED":
                continue
            other_true_dist = float(other_drone.dynamics.true_state.dist_on_path)
            if other_true_dist >= my_dist:
                ahead.append((other_true_dist, other_drone))
            elif other_true_dist >= screen_floor:
                behind_in_margin.append((other_true_dist, other_drone))
        ahead.sort(key=lambda item: item[0])
        candidates = ahead[: self.LEADER_SCREEN_MAX_CANDIDATES - 1]
        if behind_in_margin:
            candidates.append(max(behind_in_margin, key=lambda item: item[0]))

        closest_leader = None
        closest_gap = float("inf")
        closest_state = None
        for _true_dist, other_drone in candidates:
            perceived_state = my_drone.get_traffic_awareness_state(
                other_drone,
                query_time,
                current_corridor=current_corridor,
            )
            if perceived_state is None:
                continue
            gap = perceived_state.dist_on_path - my_dist
            if 0.0 < gap < closest_gap:
                closest_gap = gap
                closest_leader = other_drone
                closest_state = perceived_state

        return closest_leader, closest_gap, closest_state

    @staticmethod
    def _current_corridor_speed_cap(current_corridor, requested_speed: float) -> float:
        """Apply the active element's effective speed limit immediately."""
        limit = getattr(current_corridor, "speed_mps", None)
        if limit in {None, ""}:
            return max(0.0, float(requested_speed))
        return min(max(0.0, float(requested_speed)), max(0.0, float(limit)))

    @staticmethod
    def _hard_separation_speed_cap(
        command_hold_dt,
        drone,
        current_corridor,
        requested_speed,
    ) -> tuple[float, float]:
        """Return a true-state non-bypassable separation cap and leader gap.

        Tactical following may deliberately use imperfect perceived tracks,
        and ``constant_speed`` is a useful open-loop baseline.  Neither is
        allowed to disable the simulator's hard same-corridor separation
        invariant.  This guard therefore uses authoritative simulator state
        after the selected tactical model has produced its ordinary command.
        """
        requested = max(0.0, float(requested_speed))
        if current_corridor is None:
            return requested, float("inf")

        own_state = drone.dynamics.true_state
        own_distance = float(own_state.dist_on_path)
        leader_state = None
        leader_gap = float("inf")
        for other in current_corridor.active_drones:
            if other is drone or getattr(other, "state", "") == "COMPLETED":
                continue
            state = other.dynamics.true_state
            gap = float(state.dist_on_path) - own_distance
            if 0.0 < gap < leader_gap:
                leader_gap = gap
                leader_state = state
        if leader_state is None:
            return requested, leader_gap

        hard_headway = max(0.0, float(settings.active.separation.safe_headway))
        if hard_headway <= 0.0:
            return requested, leader_gap
        leader_speed = max(
            0.0,
            float(
                getattr(
                    leader_state,
                    "along_path_speed",
                    getattr(leader_state, "groundspeed", getattr(leader_state, "speed", 0.0)),
                )
            ),
        )
        margin = leader_gap - hard_headway
        if margin >= 0.0:
            max_decel = max(
                0.1,
                float(getattr(getattr(drone, "performance", None), "max_decel", 0.0) or 0.0),
            )
            safe_speed = leader_speed + math.sqrt(2.0 * max_decel * margin)
        else:
            # Recover an already-eroded margin within one control interval,
            # without commanding reverse motion.
            safe_speed = max(0.0, leader_speed + margin / max(float(command_hold_dt), 1e-3))
        return min(requested, safe_speed), leader_gap

    def _newell_speed_ref(self, command_hold_dt, est_state, base_speed, leader_state, queue_gap=None):
        """Newell-style car-following speed reference (m/s).

        Returns *base_speed* when there is no leader.
        """
        if leader_state is None:
            return base_speed
        queue_gap = (
            settings.active.separation.queue_gap
            if queue_gap is None
            else queue_gap
        )
        desired_progress = est_state.dist_on_path + base_speed * command_hold_dt
        delayed_leader_progress = (
            leader_state.dist_on_path
            - float(
                getattr(
                    leader_state,
                    "along_path_speed",
                    getattr(leader_state, "groundspeed", getattr(leader_state, "speed", 0.0)),
                )
            ) * settings.active.guidance.newell_time_shift
            - queue_gap
        )
        desired_dist = min(desired_progress, delayed_leader_progress)
        return max(
            0.0,
            min(
                base_speed,
                (desired_dist - est_state.dist_on_path) / max(command_hold_dt, 1e-6),
            ),
        )

    def _idm_speed_ref(self, command_hold_dt, est_state, base_speed, leader_state, gap_m, min_gap=None, params=None):
        """Intelligent Driver Model speed reference for corridor following.

        ``params`` optionally carries merged tactical config overrides
        (``idm_accel`` etc.); flat settings constants are the fallback.
        """
        if leader_state is None or not math.isfinite(gap_m):
            return base_speed

        params = params or {}
        min_gap = (
            params.get(
                "idm_min_gap",
                settings.active.tactical.idm_min_gap,
            )
            if min_gap is None
            else min_gap
        )
        v = max(
            0.0,
            float(
                getattr(
                    est_state,
                    "along_path_speed",
                    getattr(est_state, "groundspeed", getattr(est_state, "speed", 0.0)),
                )
            ),
        )
        leader_v = max(
            0.0,
            float(
                getattr(
                    leader_state,
                    "along_path_speed",
                    getattr(leader_state, "groundspeed", getattr(leader_state, "speed", 0.0)),
                )
            ),
        )
        desired_speed = max(0.1, float(base_speed))
        # clamp-ok: IDM divides by sqrt(accel * decel) and by desired_speed,
        # so a zero or negative acceleration is a domain error.
        accel = max(
            0.1,
            float(
                params.get(
                    "idm_accel", settings.active.tactical.idm_accel
                )
            ),
        )
        # clamp-ok: see accel above; sqrt(accel * decel) is a divisor.
        decel = max(
            0.1,
            float(
                params.get(
                    "idm_decel", settings.active.tactical.idm_decel
                )
            ),
        )
        # clamp-ok: a zero desired time headway removes the model's only
        # speed-dependent spacing term rather than making it smaller.
        headway = max(
            0.1,
            float(
                params.get(
                    "idm_time_headway",
                    settings.active.tactical.idm_time_headway,
                )
            ),
        )
        # clamp-ok: IDM's free-flow exponent is defined for delta >= 1;
        # below that the free term stops being monotone in speed.
        delta = max(
            1.0,
            float(params.get("idm_delta", settings.active.tactical.idm_delta)),
        )
        net_gap = max(0.1, float(gap_m))
        closing_speed = v - leader_v
        desired_gap = max(
            float(min_gap),
            float(min_gap) + v * headway + (v * closing_speed) / (2.0 * math.sqrt(accel * decel)),
        )
        acceleration = accel * (
            1.0
            - (v / desired_speed) ** delta
            - (desired_gap / net_gap) ** 2
        )
        return max(0.0, min(desired_speed, v + acceleration * max(command_hold_dt, 1e-6)))

    @staticmethod
    def _select_following_model(default_model: str, control_rule: str | None = None) -> str:
        """Resolve a concrete following model from config and corridor tags."""
        rule = str(control_rule or "").strip().lower()
        if rule:
            if rule not in FOLLOWING_MODEL_VOCAB:
                raise ValueError(f"Unsupported tactical following model: {control_rule}")
            return rule
        model = str(default_model or "newell").strip().lower()
        if model not in FOLLOWING_MODEL_VOCAB:
            raise ValueError(f"Unsupported tactical following model: {default_model}")
        return model

    def _next_corridor_speed_cap(self, drone, current_corridor, estimated_state, base_speed):
        """Cap speed so the next corridor is entered near its nominal speed."""
        next_idx = getattr(drone, "current_corridor_idx", -1) + 1
        path_corridors = getattr(drone, "path_corridors", [])
        if next_idx <= 0 or next_idx >= len(path_corridors):
            return base_speed

        next_corridor = path_corridors[next_idx]
        next_speed = getattr(next_corridor, "speed_mps", None)
        if next_speed is None or float(next_speed) <= 0.0:
            return base_speed

        remaining = max(0.0, float(current_corridor.length) - float(estimated_state.dist_on_path))
        transition_buffer_m = max(50.0, 3.0 * float(base_speed))
        available_braking_distance = max(0.0, remaining - transition_buffer_m)
        max_decel = max(0.1, float(getattr(getattr(drone, "performance", None), "max_decel", 0.0) or 0.0))
        cap = math.sqrt(float(next_speed) * float(next_speed) + 2.0 * max_decel * available_braking_distance)
        return min(base_speed, cap)

    # ------------------------------------------------------------------
    # Interface
    # ------------------------------------------------------------------

    @abstractmethod
    def compute_speed_intent(
        self, command_hold_dt, drone, estimated_state, context, current_time
    ) -> TacticDecision:
        """Compute the desired longitudinal speed reference for this command.

        Parameters
        ----------
        command_hold_dt:
            The interval this command will be HELD for (s) -- the agent's
            ``control_update_period``, not the dynamics integration sub-step.
            A following model integrates over it, so it must be the interval
            it actually governs.
        drone:
            The vehicle being controlled.
        estimated_state:
            Current onboard estimated state (from the estimator).
        context:
            Simulation context dict.  Guaranteed keys: ``corridor``,
            ``corridor_length``, ``next_node_requires_access_control``,
            ``has_access``, ``intent``, ``environment``.
        current_time:
            Current simulation time (s).

        Returns
        -------
        TacticDecision
            Target along-corridor speed and optional hold reason.
            Use ``along_speed_ref = float('inf')`` to signal *no constraint*
            from this tactic; the caller clips to the other tactic's value.
        """
        ...
