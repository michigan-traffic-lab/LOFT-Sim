"""Corridor-following intent/guidance conversion.

This module is intentionally above the low-level tracking controller. It turns
tactical airspace-unit decisions into a raw motion target. Vehicle performance
limits are applied afterward by the performance-aware safety filter, before the
dynamics module tracks the resulting feasible reference.
"""

from __future__ import annotations

import math

import numpy as np

from loft.config import settings
from loft.models import MotionTarget, TacticDecision


class CorridorGuidanceModel:
    """
    Reduced-order corridor-following intent/guidance model.

    Converts a longitudinal speed reference — produced by the airspace-unit
    tactic layer — into full 3-D motion commands: target heading, airspeed,
    and vertical speed.

    All tactical decisions (car-following gaps, stop-line holds, intersection
    conflict avoidance, vertiport vertical conflicts) are **delegated to the
    tactic layer** and arrive here as a :class:`~loft.models.TacticDecision`.
    This guidance model is responsible only for the geometric projection into
    the corridor frame and wind-relative heading computation. It does not
    enforce the final vehicle envelope; the performance model applies the
    performance-aware safety/reference filter before the low-level tracking
    dynamics consume the command.
    """

    def _wrap_angle(self, angle: float) -> float:
        return math.atan2(math.sin(angle), math.cos(angle))

    def _corridor_frame(self, corridor, dist_on_path: float):
        """Return *(p0, tangent, normal, z_ref, tangent_z)* at *dist_on_path*."""
        d0 = min(max(0.0, dist_on_path), corridor.length)
        d1 = min(corridor.length, d0 + 1.0)
        p0 = corridor.get_coords(d0)
        p1 = corridor.get_coords(d1)
        tangent_3d = np.array([p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]], dtype=float)
        norm = np.linalg.norm(tangent_3d)
        if norm < 1e-9:
            tangent_3d = np.array([1.0, 0.0, 0.0], dtype=float)
        else:
            tangent_3d /= norm

        horizontal_tangent = tangent_3d[:2]
        horizontal_norm = np.linalg.norm(horizontal_tangent)
        if horizontal_norm < 1e-9:
            tangent_unit = np.array([1.0, 0.0], dtype=float)
            horizontal_tangent = np.array([0.0, 0.0], dtype=float)
        else:
            tangent_unit = horizontal_tangent / horizontal_norm
        normal = np.array([-tangent_unit[1], tangent_unit[0]], dtype=float)
        return p0, horizontal_tangent, normal, p0[2], tangent_3d[2]

    def compute_target(self, tactic_decision: TacticDecision, est_state, context) -> MotionTarget:
        """Convert a tactic speed decision into a raw 3-D :class:`~loft.models.MotionTarget`.

        Parameters
        ----------
        tactic_decision:
            Longitudinal speed reference and optional hold reason, as returned
            by the active :class:`~loft.tactics.base.AirspaceUnitTactic`.
        est_state:
            Current onboard estimated state.
        context:
            Simulation context dict.  Required keys: ``corridor``, ``intent``,
            ``environment``.
        """
        current_corridor = context["corridor"]
        intent = context["intent"]

        if current_corridor is None:
            return MotionTarget(target_segment="hover")

        along_speed_ref = tactic_decision.along_speed_ref

        corridor_point, tangent, normal, z_ref, tangent_z = self._corridor_frame(
            current_corridor, est_state.dist_on_path
        )
        pos_error_xy = np.array(
            [est_state.x - corridor_point[0], est_state.y - corridor_point[1]], dtype=float
        )
        lateral_error = float(normal @ pos_error_xy)
        vertical_error = (
            est_state.z - intent.target_altitude_m
            if intent.target_altitude_m
            else est_state.z - z_ref
        )

        lateral_gain = settings.active.guidance.lateral_error_gain
        buffer_m = getattr(current_corridor, "geofencing_buffer_m", None)
        if buffer_m and abs(lateral_error) > buffer_m:
            excess_ratio = (abs(lateral_error) - float(buffer_m)) / max(float(buffer_m), 1.0)
            lateral_gain *= 1.0 + min(5.0, 2.0 * excess_ratio)

        # ``along_speed_ref`` is a corridor ground-track intent. The vehicle
        # speed envelope is mainly air-relative, so wind changes the airspeed
        # needed to realize the same ground-track command.
        vg_cmd = along_speed_ref * tangent - lateral_gain * lateral_error * normal
        # Use the vehicle's IMPERFECT wind ESTIMATE (shared with the estimator) for the
        # ground->air feed-forward, NOT the true wind. With perfect (true) wind the compensation
        # was exact and wind never perturbed the realized ground track; an imperfect estimate
        # leaves a residual error so wind genuinely affects conformance.
        wind_est = context.get("wind_estimate")
        if wind_est is None:
            wind_est = (context["environment"].wind_x, context["environment"].wind_y)
        wind_hat = np.array([float(wind_est[0]), float(wind_est[1])], dtype=float)
        va_cmd = vg_cmd - wind_hat
        target_airspeed = float(np.linalg.norm(va_cmd))
        target_heading = (
            math.atan2(va_cmd[1], va_cmd[0]) if target_airspeed > 1e-9 else est_state.heading
        )
        heading_error = self._wrap_angle(target_heading - est_state.heading)
        target_heading_rate = heading_error / max(
            settings.active.guidance.heading_time_constant_s, 1e-6
        )
        target_vertical_speed = (
            along_speed_ref * tangent_z
            - settings.active.guidance.vertical_error_gain * vertical_error
        )

        return MotionTarget(
            target_airspeed=max(0.0, target_airspeed),
            target_heading=target_heading,
            target_heading_rate=target_heading_rate,
            target_vertical_speed=target_vertical_speed,
            target_segment=intent.active_segment,
            nominal_ground_speed_ref=along_speed_ref,
            target_altitude_m=intent.target_altitude_m,
            hold_reason=tactic_decision.hold_reason,
        )
