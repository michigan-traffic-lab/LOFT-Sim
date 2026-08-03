from __future__ import annotations

from loft.config import settings
from loft.models import BehaviorIntent


class BehaviorIntentModel:
    """
    Reduced-order behavior / intent model.

    At the current stage, the intent is corridor-level: active corridor,
    nominal ground-speed reference, target altitude, and whether the vehicle is
    allowed to cross the protected stop line.
    """

    def __init__(self):
        self._profile_cache = {}

    def current_intent(
        self,
        mission_segment,
        current_corridor,
        corridor_len,
        has_access,
        dist_on_path: float = 0.0,
    ) -> BehaviorIntent:
        corridor_id = current_corridor.corridor_id if current_corridor is not None else ""
        nominal_ground_speed = getattr(mission_segment, "nominal_ground_speed_mps", 0.0)
        nominal_ground_speed = self._profile_speed(
            getattr(mission_segment, "speed_profile_points", []),
            dist_on_path,
            nominal_ground_speed,
        )
        target_altitude = getattr(mission_segment, "target_altitude_m", 0.0)
        active_segment = getattr(mission_segment, "segment_type", "cruise")
        if current_corridor is not None:
            active_segment = current_corridor.planned_flight_phase_at(
                dist_on_path,
                settings.active.vehicle.planned_vertical_slope_threshold,
            )
        # No stop-line distance here. This used to compute a THIRD copy of
        # that formula into BehaviorIntent.stop_line_dist, which nothing ever
        # read: the live value comes from
        # loft.core.infrastructure.stop_line_distance, which the agent and the
        # intersection tactic now share.
        return BehaviorIntent(
            corridor_id=corridor_id,
            nominal_ground_speed_ref=nominal_ground_speed,
            target_altitude_m=target_altitude,
            active_segment=active_segment,
            has_access=has_access,
        )

    def _profile_speed(self, points, dist_on_path: float, fallback: float) -> float:
        if not points:
            return fallback
        dist = max(0.0, float(dist_on_path))
        cache_key = id(points)
        cached = self._profile_cache.get(cache_key)
        if cached is not None and cached[0] is points:
            ordered = cached[1]
        else:
            ordered = tuple(sorted((float(s), float(v)) for s, v in points))
            self._profile_cache[cache_key] = (points, ordered)
        if dist <= ordered[0][0]:
            return ordered[0][1]
        for (s0, v0), (s1, v1) in zip(ordered, ordered[1:]):
            if dist <= s1:
                if s1 <= s0:
                    return v1
                ratio = (dist - s0) / (s1 - s0)
                return v0 + ratio * (v1 - v0)
        return ordered[-1][1]
