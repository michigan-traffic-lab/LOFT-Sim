"""Surrounding-traffic awareness for the vehicle execution layer.

Estimates the states of nearby vehicles by fusing up to three independent
channels:

(1) ``onboard`` — the ego vehicle's own DAA/visual sensor; range-limited and
    degraded by visibility; works with NO communication.
(2) ``comm``    — the target broadcasts its own (lossy, latent) estimate.
(3) ``surv``    — infrastructure ground track over covered corridors; robust
    to visibility and independent of communication.

They are complementary: if one degrades (comm packet loss, or onboard blinded
by fog), the others still contribute.

The tunable fusion constants (``TRAFFIC_FUSION_MODE`` and friends) remain in
:mod:`loft.core.agent` because experiment scripts override them there at
import time; this module reads them lazily each call.
"""

from __future__ import annotations

import math

from loft.config import settings
from loft.core.rng import COMM, ONBOARD, active_random_streams
from loft.runtime.surv import TrafficTrack


def _fusion_constants():
    """Read the fusion tunables from their compatibility home lazily.

    Experiment scripts set ``loft.core.agent.TRAFFIC_FUSION_MODE`` (and the
    related constants) before a run; reading at call time honors that.
    """
    from loft.core import agent as _agent_mod

    return (
        _agent_mod.TRAFFIC_FUSION_MODE,
        _agent_mod.FUSION_MANEUVER_ACCEL_MPS2,
        _agent_mod.COMM_BROADCAST_POS_ERR_STD_M,
        _agent_mod.COMM_BROADCAST_VEL_ERR_STD_MPS,
    )


class TrafficAwareness:
    """Per-vehicle traffic-awareness component.

    Owns the communication-track generation for the ego vehicle (what this
    vehicle broadcasts, as perceived by others), the onboard sensing channel,
    and the multi-channel fusion that produces the traffic-awareness state
    the controller consumes.
    """

    # Onboard DAA / visual sensing (baseline channel every vehicle has even
    # with zero infrastructure). Weak close-range baseline by design: short
    # range so comm/surveillance dominate the normal operating regime, and
    # onboard layer acts mainly as a contingency close-range defense (and the
    # channel that visibility stress blinds).
    ONBOARD_RANGE_M = 100.0       # detection range at full visibility
    ONBOARD_POS_ERR_STD_M = 5.0   # base sensing error (grows with range and low visibility)
    ONBOARD_VEL_ERR_STD = 1.5

    def __init__(self, vehicle, comm_rng=None, onboard_rng=None):
        self.vehicle = vehicle
        # Two channels, two streams. The module docstring above calls the
        # channels complementary and INDEPENDENT; drawing both from one
        # sequence made that claim false in the numbers -- a packet-loss draw
        # decided which noise realization the next onboard detection got. It
        # also meant a comm-side edit re-realized every onboard measurement in
        # the run. See loft.core.rng.
        self._comm_rng = (
            active_random_streams().numpy(COMM) if comm_rng is None else comm_rng
        )
        self._onboard_rng = (
            active_random_streams().numpy(ONBOARD) if onboard_rng is None else onboard_rng
        )
        self._visibility_cache_key = None
        self._visibility_cache = None
        self._conditions_cache_key = None
        self._conditions_cache = None

    # ------------------------------------------------------------------
    # Communication channel (ego broadcast)
    # ------------------------------------------------------------------

    def _comm_conditions(self, query_time):
        # Deterministic per (vehicle, time): every observer perceiving this
        # vehicle within the same fast-time instant sees the same broadcast
        # conditions, so compute them once per instant. Per-link randomness
        # (packet loss, latency draws) stays in comm_track.
        cache_key = float(query_time)
        if self._conditions_cache_key == cache_key:
            return self._conditions_cache

        vehicle = self.vehicle
        current_corridor = vehicle._current_corridor()
        vicinity_density = vehicle._local_vicinity_density(current_corridor, query_time)
        # ``corridor`` routes the corridor-resolved infrastructure support
        # (comm base quality) into the broadcast conditions; a corridor
        # without an attachment behaves exactly as before.
        env_sample = vehicle.environment_model.sample(
            vehicle.dynamics.true_state.x,
            vehicle.dynamics.true_state.y,
            vehicle.dynamics.true_state.z,
            query_time,
            vicinity_density_vehpkm=vicinity_density,
            corridor=current_corridor,
        )
        # A second, LOWER, hidden floor under a minimum the configuration
        # already exposes makes the configured one unreachable, which is never
        # the intent: ``environment.min_comm_quality`` (default 0.3) is the
        # floor. The code floor here was ``max(0.2, ...)``, so lowering the
        # config below 0.2 had no effect and a comm-denial study above 35 %
        # configured packet loss was silently simulated as a 35 % link.
        # Deleted, not reported.
        #
        # Bit-identical at shipped defaults: measured comm quality never went
        # below 0.671 over 136 047 samples.
        comm_quality = max(1e-6, env_sample.comm_quality)
        # ``0.5 * (1 - q)`` has supremum 0.5 for any q >= 0, so the 0.95 cap
        # was unreachable dead defensive code and is gone with it.
        packet_loss_prob = max(0.0, 0.5 * (1.0 - comm_quality))
        latency_scale = 1.0 / comm_quality
        latency_mean = (
            settings.active.uncertainty.comm.latency_mean
            * latency_scale
        )
        latency_std = (
            settings.active.uncertainty.comm.latency_std
            * latency_scale
        )
        conditions = (packet_loss_prob, latency_mean, latency_std)
        self._conditions_cache_key = cache_key
        self._conditions_cache = conditions
        return conditions

    def comm_track(self, query_time):
        """The ego vehicle's broadcast track as received at *query_time*."""
        vehicle = self.vehicle
        if not getattr(vehicle.environment_model, "comm_available", True):
            return None  # no cooperative communication module (e.g. onboard-only support level)
        _, _, comm_pos_err, comm_vel_err = _fusion_constants()
        packet_loss_prob, latency_mean, latency_std = self._comm_conditions(query_time)

        if self._comm_rng.random() < packet_loss_prob:
            return None

        latency = self._comm_rng.normal(latency_mean, latency_std)
        target_time = query_time - max(0.0, latency)

        best_state = None
        best_time = target_time

        history_entry = _nearest_history_entry(vehicle.state_history, target_time)
        if history_entry is not None:
            best_time, best_state = history_entry

        if best_state is not None:
            # Forward dead-reckoning of a LATENT track: a follower must predict the leader's
            # CURRENT along-path position from the (stale) reported position + reported
            # 3-D along-path speed. When the leader has since decelerated, the constant-speed prediction
            # OVERSHOOTS -> the follower perceives a larger gap than the truth and closes in,
            # which can cause genuine separation loss. Prediction error grows with comm latency
            # (and is resampled under packet loss), so worse communication -> more separation
            # risk -- the safety-relevant direction that a pure stale-position model misses.
            age = max(0.0, float(query_time) - float(best_time))
            predicted = best_state.copy()
            predicted.dist_on_path = (
                float(best_state.dist_on_path)
                + float(
                    getattr(
                        best_state,
                        "along_path_speed",
                        getattr(best_state, "groundspeed", 0.0),
                    )
                ) * age
            )
            state = predicted
            track_time = float(best_time)
        else:
            state = vehicle.estimator.estimated_state
            track_time = float(query_time) - max(0.0, float(latency))
        return TrafficTrack(
            source="comm",
            state=state,
            track_time_s=track_time,
            latency_s=max(0.0, float(latency)),
            # Broadcast carries the leader's own (nav-grade) position estimate; staleness is
            # handled by the coast term in the fusion sigma.
            position_error_std=comm_pos_err,
            velocity_error_std=comm_vel_err,
        )

    # ------------------------------------------------------------------
    # Onboard sensing channel
    # ------------------------------------------------------------------

    def onboard_sensing_track(self, target, query_time):
        """Onboard DAA / visual sensing of a nearby vehicle — independent of communication.

        Range-limited and visibility-degraded (poor visibility shrinks usable
        range AND adds noise); real-time (no latency).
        """
        vehicle = self.vehicle
        me = vehicle.dynamics.true_state
        tgt = target.dynamics.true_state
        dx = float(tgt.x) - float(me.x)
        dy = float(tgt.y) - float(me.y)
        dz = float(tgt.z) - float(me.z)
        dist_sq = dx * dx + dy * dy + dz * dz
        sensor_key = (float(me.x), float(me.y), float(me.z), float(query_time))
        if self._visibility_cache_key == sensor_key:
            vis, max_range_sq = self._visibility_cache
        else:
            env = vehicle.environment_model.sample(sensor_key[0], sensor_key[1], sensor_key[2], sensor_key[3])
            vis = max(0.05, float(getattr(env, "visibility_quality", 1.0)))
            max_range = self.ONBOARD_RANGE_M * vis
            max_range_sq = max_range * max_range
            self._visibility_cache_key = sensor_key
            self._visibility_cache = (vis, max_range_sq)
        if dist_sq > max_range_sq:
            return None  # beyond what onboard sensors can resolve under this visibility
        dist = dist_sq ** 0.5
        max_range = self.ONBOARD_RANGE_M * vis

        state = tgt.copy()
        vel_err = self.ONBOARD_VEL_ERR_STD / vis
        rel = dist / max(max_range, 1e-6)
        pos_err = self.ONBOARD_POS_ERR_STD_M * (1.0 / vis) * (0.5 + rel)
        state.dist_on_path = float(tgt.dist_on_path) + self._onboard_rng.normal(0.0, pos_err)
        state.x += self._onboard_rng.normal(0.0, pos_err)
        state.y += self._onboard_rng.normal(0.0, pos_err)
        state.groundspeed = max(
            0.0, float(tgt.groundspeed) + self._onboard_rng.normal(0.0, vel_err)
        )
        state.along_path_speed = max(
            0.0,
            float(tgt.along_path_speed) + self._onboard_rng.normal(0.0, vel_err),
        )
        state.speed = state.groundspeed
        return TrafficTrack(
            source="onboard",
            state=state,
            track_time_s=float(query_time),
            latency_s=0.0,
            position_error_std=pos_err,
            velocity_error_std=vel_err,
        )

    # ------------------------------------------------------------------
    # Multi-channel fusion
    # ------------------------------------------------------------------

    def traffic_awareness_state(self, target, query_time, current_corridor=None):
        """Fused estimate of a surrounding vehicle's state, or None.

        When ``current_corridor`` is given, only tracks whose along-track
        state is expressed in that corridor's frame are fused: dist_on_path
        is frame-local, so a track still carrying a previous corridor's frame
        (e.g. a stale broadcast issued just before the target crossed a node)
        cannot be compared against the observer's own along-track position.
        """
        vehicle = self.vehicle
        frame_id = getattr(current_corridor, "corridor_id", None)

        def in_frame(track):
            if frame_id is None:
                return True
            track_frame = getattr(track.state, "corridor_id", "")
            return not track_frame or track_frame == frame_id

        tracks = []
        onboard_track = self.onboard_sensing_track(target, query_time)
        if onboard_track is not None and in_frame(onboard_track):
            tracks.append(onboard_track)

        target_awareness = getattr(target, "awareness", None)
        if target_awareness is not None:
            comm_track = target_awareness.comm_track(query_time)
            if comm_track is not None and in_frame(comm_track):
                tracks.append(comm_track)

        provider = getattr(vehicle, "traffic_awareness_provider", None)
        if provider is not None and getattr(provider, "enabled", True):
            surv_track = provider.get_track(
                observer=vehicle,
                target=target,
                current_corridor=current_corridor,
                query_time=query_time,
            )
            if surv_track is not None and in_frame(surv_track):
                tracks.append(surv_track)

        if not tracks:
            return None
        return self.fuse_tracks(tracks, query_time)

    @staticmethod
    def fuse_tracks(tracks, query_time):
        """Combine 1..3 channel tracks into one traffic-awareness state.

        ``TRAFFIC_FUSION_MODE`` (in :mod:`loft.core.agent`) selects the
        strategy. The default is inverse-variance fusion, which is
        information-theoretically optimal when channels are independent
        UNBIASED Gaussian estimators. In practice the communication channel
        is NOT unbiased (dead-reckoned forward from a stale broadcast), so
        inverse-variance fusion at nominal can be NOISIER than the cleanest
        single channel.
            'default'        : inverse-variance weighted average of dist_on_path.
            'best'           : pick the single track with the smallest sigma.
            'onboard_first'  : onboard if present, else best of the rest —
                               treats comm/surveillance as failover, not
                               fusion partners (cf. ADS-B vs DAA hierarchies).
        """
        mode, maneuver_accel, _, _ = _fusion_constants()
        if len(tracks) == 1:
            return tracks[0].state

        def sigma(track):
            # sigma^2 = base_pos_err^2 + (vel_err*age)^2 + (0.5*a_max*age^2)^2
            # base: the channel's intrinsic position error; coast terms:
            # uncertainty accrued by extrapolating a stale track over `age`,
            # dominated by the unknown maneuver -> stale/biased channels are
            # down-weighted, not over-trusted.
            age = max(0.0, float(query_time) - float(track.track_time_s))
            base = float(getattr(track, "position_error_std", 0.0))
            vel_unc = float(getattr(track, "velocity_error_std", 0.0))
            coast_var = (vel_unc * age) ** 2 + (0.5 * maneuver_accel * age * age) ** 2
            return max(0.5, math.sqrt(base * base + coast_var))

        if mode == "onboard_first":
            for t in tracks:
                if getattr(t, "source", None) == "onboard":
                    return t.state
            sigmas = [sigma(t) for t in tracks]
            return tracks[min(range(len(tracks)), key=sigmas.__getitem__)].state
        if mode == "best":
            sigmas = [sigma(t) for t in tracks]
            return tracks[min(range(len(tracks)), key=sigmas.__getitem__)].state

        # mode == 'default' -- inverse-variance fusion
        sigmas = [sigma(t) for t in tracks]
        weights = [1.0 / (value ** 2) for value in sigmas]
        wsum = sum(weights) or 1.0
        fused_dist = sum(w * float(t.state.dist_on_path) for w, t in zip(weights, tracks)) / wsum
        best = tracks[min(range(len(tracks)), key=sigmas.__getitem__)]
        fused = best.state.copy()
        fused.dist_on_path = fused_dist
        return fused


def _nearest_history_entry(history, target_time):
    """Binary search for the nearest-time entry in a sorted history."""
    size = len(history)
    if size == 0:
        return None

    target_time = float(target_time)
    lo = 0
    hi = size
    while lo < hi:
        mid = (lo + hi) // 2
        if float(history[mid][0]) < target_time:
            lo = mid + 1
        else:
            hi = mid

    if lo == 0:
        return history[0]
    if lo >= size:
        return history[size - 1]

    prev_entry = history[lo - 1]
    next_entry = history[lo]
    prev_diff = abs(float(prev_entry[0]) - target_time)
    next_diff = abs(float(next_entry[0]) - target_time)
    return next_entry if next_diff < prev_diff else prev_entry
