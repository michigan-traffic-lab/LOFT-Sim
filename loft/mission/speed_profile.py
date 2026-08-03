from __future__ import annotations

import math

import numpy as np

from loft.config import settings
from loft.models import get_vehicle_profile, normalize_vehicle_type
from loft.safety.saturation import KIND_CEILING, report_saturation


class RouteSpeedProfilePlanner:
    """Build a feasible route-level speed envelope for a corridor sequence."""

    def __init__(
        self,
        sample_spacing_m: float = 10.0,
        planned_accel_mps2: float = 2.0,
        planned_decel_mps2: float = 2.0,
        node_turn_radius_m: float = 15.0,
        curvature_window_m: float = 25.0,
    ):
        self.sample_spacing_m = max(1.0, float(sample_spacing_m))
        self.planned_accel_mps2 = max(0.1, float(planned_accel_mps2))
        self.planned_decel_mps2 = max(0.1, float(planned_decel_mps2))
        self.node_turn_radius_m = max(1.0, float(node_turn_radius_m))
        self.curvature_window_m = max(5.0, float(curvature_window_m))

    def plan(self, path_corridors: list, vehicle_type: str) -> list[dict]:
        if not path_corridors:
            return []

        vehicle_type = normalize_vehicle_type(vehicle_type)
        profile = get_vehicle_profile(vehicle_type)["performance"]
        max_speed = (
            float(profile.get("max_speed_factor", 1.0))
            * settings.active.vehicle.cruise_speed
        )
        accel = min(
            self.planned_accel_mps2,
            max(0.1, float(profile.get("max_accel", 1.0))),
        )
        decel = min(
            self.planned_decel_mps2,
            max(0.1, float(profile.get("max_decel", accel))),
        )
        climb_rate = max(0.1, float(profile.get("max_climb_rate", 1.0)))
        descent_rate = max(0.1, float(profile.get("max_descent_rate", climb_rate)))
        max_turn_rate = math.radians(max(0.1, float(profile.get("max_turn_rate", 10.0))))

        caps = [
            self._corridor_speed_cap(
                corridor,
                max_speed=max_speed,
                max_climb_rate=climb_rate,
                max_descent_rate=descent_rate,
                max_turn_rate=max_turn_rate,
            )
            for corridor in path_corridors
        ]
        lengths = [max(0.0, float(corridor.length)) for corridor in path_corridors]
        turn_caps = self._turn_boundary_caps(path_corridors, caps, max_turn_rate)
        boundary_speeds = self._boundary_speeds(lengths, caps, turn_caps, accel, decel)

        plans = []
        for idx, corridor in enumerate(path_corridors):
            entry_speed = boundary_speeds[idx]
            exit_speed = boundary_speeds[idx + 1]
            cap = caps[idx]
            length = lengths[idx]
            points = self._sample_points(length, entry_speed, exit_speed, cap, accel, decel)
            plans.append(
                {
                    "corridor_id": corridor.corridor_id,
                    "entry_speed_mps": entry_speed,
                    "exit_speed_mps": exit_speed,
                    "max_speed_mps": cap,
                    "duration_s": self._duration(length, entry_speed, exit_speed, cap, accel, decel),
                    "points": points,
                }
            )
        return plans

    def _corridor_speed_cap(self, corridor, *, max_speed, max_climb_rate, max_descent_rate, max_turn_rate) -> float:
        nominal = float(
            getattr(corridor, "speed_mps", None)
            or settings.active.vehicle.cruise_speed
        )
        cap = min(nominal, max_speed)

        vertical_fraction = self._max_vertical_fraction(corridor)
        if vertical_fraction > 1e-6:
            dz = float(corridor.path_points[-1][2] - corridor.path_points[0][2])
            vertical_cap = (max_climb_rate if dz >= 0.0 else max_descent_rate) / vertical_fraction
            cap = min(cap, vertical_cap)

        cap = min(cap, self._curvature_speed_cap(corridor, max_turn_rate))
        return max(0.1, cap)

    def _max_vertical_fraction(self, corridor) -> float:
        """The steepest segment's vertical fraction, applied corridor-wide.

        A single scalar cap per corridor cannot represent a corridor that
        mixes a steep leg with a level one: it is either conservative (this
        choice -- the whole corridor is planned at the steep leg's climb-limited
        speed) or unsafe. Conservative is the right side to be on, but it is
        also invisible, so the conservatism is REPORTED when the corridor's
        segments actually disagree.

        Measured on both shipped networks the report never fires: every
        ``vertiport_terminal`` is a uniformly slanted two-point path, for which
        the corridor-wide cap is exactly correct over its whole length, and
        every ``way_type=corridor`` is exactly level. Corridor-wide versus
        per-segment-integrated route total is 940.4 s vs 940.4 s (paper) and
        835.9 s vs 835.9 s (default) -- an error of exactly 0.0 s. A synthetic
        corridor that mixes a 200 m climb with a level run overstates its
        planned duration by 3.4x, which is what the report names.
        """
        fractions = []
        for p0, p1 in zip(corridor.path_points, corridor.path_points[1:]):
            delta = np.array(p1, dtype=float) - np.array(p0, dtype=float)
            length = float(np.linalg.norm(delta))
            if length > 1e-9:
                fractions.append(abs(float(delta[2])) / length)
        if not fractions:
            return 0.0
        max_fraction = max(fractions)
        if max_fraction - min(fractions) > 1e-6:
            report_saturation(
                "speed_profile.corridor_vertical_fraction",
                kind=KIND_CEILING,
                requested=sum(fractions) / len(fractions),
                effective=max_fraction,
                limit=max_fraction,
                detail=(
                    f"corridor {getattr(corridor, 'corridor_id', '?')} mixes "
                    "segment slopes; the steepest one's climb-limited speed is "
                    "planned over its whole length, so the planned duration is "
                    "conservative"
                ),
            )
        return max_fraction

    def _curvature_speed_cap(self, corridor, max_turn_rate: float) -> float:
        """Cap speed by the turn rate needed to follow smoothed corridor curvature."""
        if max_turn_rate <= 0.0 or getattr(corridor, "length", 0.0) <= 2.0 * self.curvature_window_m:
            return float("inf")

        caps = []
        step = max(self.sample_spacing_m, self.curvature_window_m / 2.0)
        dist = self.curvature_window_m
        while dist <= corridor.length - self.curvature_window_m:
            p0 = np.array(corridor.get_coords(dist - self.curvature_window_m), dtype=float)
            p1 = np.array(corridor.get_coords(dist), dtype=float)
            p2 = np.array(corridor.get_coords(dist + self.curvature_window_m), dtype=float)
            incoming = p1[:2] - p0[:2]
            outgoing = p2[:2] - p1[:2]
            in_norm = float(np.linalg.norm(incoming))
            out_norm = float(np.linalg.norm(outgoing))
            if in_norm > 1e-6 and out_norm > 1e-6:
                cos_angle = float(np.dot(incoming, outgoing) / (in_norm * out_norm))
                angle = math.acos(max(-1.0, min(1.0, cos_angle)))
                if angle > 1e-3:
                    curvature = self._curvature_from_chord_angle(angle)
                    caps.append(max_turn_rate / curvature)
            dist += step

        return min(caps) if caps else float("inf")

    #: Along-track distance over which a vehicle sweeps a node's turn.
    #: The turn cap is ``omega * R`` with ``R`` derived from this arc and the
    #: turn angle, so the radius follows the geometry of the actual turn
    #: instead of being one global constant for every vehicle and every bend.
    NODE_TURN_ARC_M = 30.0

    def _curvature_from_chord_angle(self, angle: float) -> float:
        """Plan-view curvature (1/m) implied by the inter-chord angle.

        The two chords span ``w`` metres of arc each and meet at the sample
        point, so their directions are the tangent directions ``w`` apart along
        the path. A tangent rotates by ``kappa * w`` over an arc of ``w``, so
        the angle BETWEEN the chords is ``kappa * w`` and the curvature is
        ``angle / w``.

        It was ``angle / (2 * w)``, taking the total span of the two chords for
        the separation of their midpoints. Curvature therefore came out at half
        its true value and every corridor was planned at twice the turn-feasible
        speed: a synthetic 60 m-radius arc was capped at 29.32 m/s where
        ``omega * R`` is 14.66, and on the shipped network the profile-implied
        radii disagreed with the project's own exact Menger curvature
        (``smoothing.max_plan_curvature``) by 1.96x to 3.02x -- on a corridor
        whose loader warning already named the correct 53.5 m radius.
        """
        if settings.active.legacy.half_window_curvature:
            return angle / (2.0 * self.curvature_window_m)
        return angle / self.curvature_window_m

    def _turn_boundary_caps(self, path_corridors, caps, max_turn_rate) -> list[float]:
        """Cap the speed at each node by the turn the vehicle has to fly.

        Two defects used to live here. The cap was ``max_turn_rate * 15.0`` --
        one global radius for every vehicle type, so a multirotor, a VTOL and a
        fixed-wing with turn rates of 20, 14 and 10 deg/s were all told to fly
        the same 15 m arc, and the module's own per-vehicle ``max_turn_rate``
        was the only thing that varied. And it applied as a binary cliff at
        15 deg: on the shipped network every junction from 41.1 deg to
        104.0 deg received the identical 3.665 m/s cap, a gentle bend treated
        exactly like a hairpin, with a discontinuity at 15 deg that a network
        authored near that angle would straddle.

        Both come from the same missing step. A turn of ``theta`` flown over an
        arc of ``L`` has radius ``L / theta``, and a vehicle limited to
        ``omega`` rad/s can fly it at ``omega * L / theta``. That is continuous
        in the angle, carries the vehicle's own turn rate, and reduces to the
        old constant at ``theta = L / 15``.
        """
        turn_caps = [float("inf")] * (len(path_corridors) + 1)
        legacy_turn_speed = max_turn_rate * self.node_turn_radius_m
        for idx in range(1, len(path_corridors)):
            prev_tangent = self._corridor_tangent(path_corridors[idx - 1], at_end=True)
            next_tangent = self._corridor_tangent(path_corridors[idx], at_end=False)
            angle = self._angle_between(prev_tangent, next_tangent)
            if settings.active.legacy.binary_node_turn_cap:
                if angle <= math.radians(15.0):
                    continue
            elif angle <= 1e-6:
                continue
            if settings.active.legacy.fixed_node_turn_radius:
                turn_speed = legacy_turn_speed
            else:
                radius = self.NODE_TURN_ARC_M / max(angle, 1e-6)
                turn_speed = max_turn_rate * radius
            turn_caps[idx] = min(caps[idx - 1], caps[idx], turn_speed)
        return turn_caps

    def _corridor_tangent(self, corridor, *, at_end: bool):
        dist = max(0.0, corridor.length - 1.0) if at_end else 0.0
        p0 = np.array(corridor.get_coords(dist), dtype=float)
        p1 = np.array(corridor.get_coords(min(corridor.length, dist + 1.0)), dtype=float)
        tangent = p1 - p0
        norm = np.linalg.norm(tangent)
        if norm < 1e-9:
            return np.array([1.0, 0.0, 0.0], dtype=float)
        return tangent / norm

    @staticmethod
    def _angle_between(first, second):
        dot = max(-1.0, min(1.0, float(np.dot(first, second))))
        return math.acos(dot)

    def _boundary_speeds(self, lengths, caps, turn_caps, accel, decel) -> list[float]:
        n = len(lengths)
        speeds = [0.0] * (n + 1)
        for idx in range(1, n):
            speeds[idx] = min(caps[idx - 1], caps[idx], turn_caps[idx])

        speeds[0] = 0.0
        speeds[n] = 0.0

        for idx in range(n - 1, -1, -1):
            reachable = math.sqrt(max(0.0, speeds[idx + 1] ** 2 + 2.0 * decel * lengths[idx]))
            speeds[idx] = min(speeds[idx], caps[idx], reachable)

        for idx in range(n):
            reachable = math.sqrt(max(0.0, speeds[idx] ** 2 + 2.0 * accel * lengths[idx]))
            speeds[idx + 1] = min(speeds[idx + 1], caps[idx], reachable)

        return speeds

    def _peak_speed(self, length, entry_speed, exit_speed, cap, accel, decel):
        accel_dist_to_cap = max(0.0, (cap * cap - entry_speed * entry_speed) / (2.0 * accel))
        decel_dist_from_cap = max(0.0, (cap * cap - exit_speed * exit_speed) / (2.0 * decel))
        if accel_dist_to_cap + decel_dist_from_cap <= length:
            return cap, accel_dist_to_cap, length - decel_dist_from_cap

        peak_sq = (
            2.0 * accel * decel * length
            + decel * entry_speed * entry_speed
            + accel * exit_speed * exit_speed
        ) / (accel + decel)
        peak = min(cap, math.sqrt(max(entry_speed * entry_speed, exit_speed * exit_speed, peak_sq)))
        accel_end = max(0.0, (peak * peak - entry_speed * entry_speed) / (2.0 * accel))
        return peak, min(length, accel_end), min(length, accel_end)

    def _speed_at(self, dist, length, entry_speed, exit_speed, cap, accel, decel):
        peak, accel_end, decel_start = self._peak_speed(length, entry_speed, exit_speed, cap, accel, decel)
        s = min(max(0.0, float(dist)), length)
        if s <= accel_end + 1e-9:
            return math.sqrt(max(0.0, entry_speed * entry_speed + 2.0 * accel * s))
        if s >= decel_start - 1e-9:
            remaining = max(0.0, length - s)
            return math.sqrt(max(0.0, exit_speed * exit_speed + 2.0 * decel * remaining))
        return peak

    def _sample_points(self, length, entry_speed, exit_speed, cap, accel, decel):
        if length <= 1e-9:
            return [(0.0, float(entry_speed))]

        sample_count = max(2, int(math.ceil(length / self.sample_spacing_m)) + 1)
        points = []
        for idx in range(sample_count):
            dist = length * idx / (sample_count - 1)
            speed = self._speed_at(dist, length, entry_speed, exit_speed, cap, accel, decel)
            points.append((round(dist, 3), round(speed, 4)))
        return points

    def _duration(self, length, entry_speed, exit_speed, cap, accel, decel):
        if length <= 1e-9:
            return 0.0

        peak, accel_end, decel_start = self._peak_speed(length, entry_speed, exit_speed, cap, accel, decel)
        accel_time = self._phase_time(accel_end, entry_speed, peak)
        cruise_dist = max(0.0, decel_start - accel_end)
        cruise_time = cruise_dist / max(peak, 0.1)
        decel_time = self._phase_time(max(0.0, length - decel_start), peak, exit_speed)
        return accel_time + cruise_time + decel_time

    @staticmethod
    def _phase_time(distance, start_speed, end_speed):
        if distance <= 1e-9:
            return 0.0
        return 2.0 * distance / max(0.1, start_speed + end_speed)
