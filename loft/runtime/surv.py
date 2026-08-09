from __future__ import annotations

from dataclasses import dataclass
import math

from loft.core.rng import SURV, active_random_streams


@dataclass(slots=True)
class TrafficTrack:
    """A received traffic-state track used by tactical traffic awareness."""

    source: str
    state: object
    track_time_s: float
    latency_s: float
    position_error_std: float = 0.0
    velocity_error_std: float = 0.0

    def score(self, query_time: float) -> float:
        age_s = max(0.0, float(query_time) - float(self.track_time_s))
        return age_s + 0.02 * self.position_error_std + 0.1 * self.velocity_error_std


def _as_bool(value, default=False) -> bool:
    if value in {None, ""}:
        return bool(default)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _as_float(value, default=0.0) -> float:
    if value in {None, ""}:
        return float(default)
    return float(value)


def _as_list(value, default=()):
    if value in {None, ""}:
        return list(default)
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value).replace(";", ",").split(",") if item.strip()]


class SurvService:
    """Infrastructure-provided traffic-state tracks for covered corridors.

    This module is intentionally lightweight: it models coverage, update rate,
    latency, detection probability, and track noise, but does not attempt
    sensor-specific radar processing or multi-target data association.
    """

    def __init__(self, config=None, rng=None):
        cfg = config or {}
        # The surveillance stream: detection outcome, latency and track noise
        # for every covered vehicle. Independent of the onboard and comm
        # channels on purpose -- the three channels are modelled as independent
        # sources, so their noise must be drawn independently too, and a
        # channel that gains or loses a draw must not re-realize the others.
        self._rng = active_random_streams().numpy(SURV) if rng is None else rng
        self.enabled = _as_bool(cfg.get("enabled", False), False)
        self.coverage_corridor_ids = set(_as_list(cfg.get("coverage_corridor_ids", "")))
        self.update_rate = max(0.1, _as_float(cfg.get("update_rate", 1.0), 1.0))
        self.latency_mean = max(0.0, _as_float(cfg.get("latency_mean", 0.5), 0.5))
        self.latency_std = max(0.0, _as_float(cfg.get("latency_std", 0.1), 0.1))
        self.detection_probability = min(
            1.0,
            max(0.0, _as_float(cfg.get("detection_probability", 0.95), 0.95)),
        )
        self.position_error_std = max(0.0, _as_float(cfg.get("position_error_std", 2.0), 2.0))
        self.velocity_error_std = max(0.0, _as_float(cfg.get("velocity_error_std", 0.5), 0.5))
        self.altitude_error_std = max(0.0, _as_float(cfg.get("altitude_error_std", 3.0), 3.0))

    def covers_corridor(self, corridor) -> bool:
        if not self.enabled or corridor is None:
            return False
        if not self.coverage_corridor_ids:
            return True
        return str(getattr(corridor, "corridor_id", "")) in self.coverage_corridor_ids

    def get_track(self, *, observer, target, current_corridor, query_time: float) -> TrafficTrack | None:
        if not self.enabled or target is observer:
            return None
        if not self.covers_corridor(current_corridor):
            return None
        target_corridor = target._current_corridor()
        if target_corridor is not current_corridor:
            return None
        if self._rng.random() > self.detection_probability:
            return None

        latency_s = max(0.0, float(self._rng.normal(self.latency_mean, self.latency_std)))
        raw_track_time = max(0.0, float(query_time) - latency_s)
        period_s = 1.0 / self.update_rate
        track_time_s = math.floor(raw_track_time / period_s) * period_s
        state = _history_state(target.true_state_history, track_time_s)
        if state is None:
            state = target.dynamics.true_state.copy()
            track_time_s = float(query_time)
            latency_s = 0.0

        state.x += self._rng.normal(0.0, self.position_error_std)
        state.y += self._rng.normal(0.0, self.position_error_std)
        state.z += self._rng.normal(0.0, self.altitude_error_std)
        # Consumers (leader-gap logic, track fusion) read dist_on_path, not x/y,
        # so the along-track coordinate must carry the same position error.
        state.dist_on_path = float(state.dist_on_path) + self._rng.normal(0.0, self.position_error_std)
        state.vx += self._rng.normal(0.0, self.velocity_error_std)
        state.vy += self._rng.normal(0.0, self.velocity_error_std)
        state.vz += self._rng.normal(0.0, self.velocity_error_std)
        state.groundspeed = max(
            0.0,
            state.groundspeed + self._rng.normal(0.0, self.velocity_error_std),
        )
        state.along_path_speed = max(
            0.0,
            state.along_path_speed
            + self._rng.normal(0.0, self.velocity_error_std),
        )
        state.speed = state.groundspeed

        return TrafficTrack(
            source="surv",
            state=state,
            track_time_s=track_time_s,
            latency_s=latency_s,
            position_error_std=self.position_error_std,
            velocity_error_std=self.velocity_error_std,
        )


def _history_state(history, target_time_s: float):
    entry = _nearest_history_entry(history, target_time_s)
    return entry[1].copy() if entry is not None else None


def _nearest_history_entry(history, target_time_s: float):
    size = len(history)
    if size == 0:
        return None

    target_time_s = float(target_time_s)
    lo = 0
    hi = size
    while lo < hi:
        mid = (lo + hi) // 2
        if float(history[mid][0]) < target_time_s:
            lo = mid + 1
        else:
            hi = mid

    if lo == 0:
        return history[0]
    if lo >= size:
        return history[size - 1]

    prev_entry = history[lo - 1]
    next_entry = history[lo]
    prev_diff = abs(float(prev_entry[0]) - target_time_s)
    next_diff = abs(float(next_entry[0]) - target_time_s)
    return next_entry if next_diff < prev_diff else prev_entry
