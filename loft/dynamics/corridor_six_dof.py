from __future__ import annotations

import math

import numpy as np

from loft.config import settings
from loft.core.corridor_frame import corridor_tangent
from loft.core.rng import CONTROL, active_random_streams
from loft.models import EnvironmentSample, FeasibleMotion, VehicleState, get_vehicle_profile, normalize_vehicle_type


class CorridorSixDofDynamics:
    """
    Corridor-constrained 6-DOF rigid-body dynamics shell.

    The model consumes the performance-filtered reference command and acts as
    the simplified low-level tracking controller plus true-state propagator.
    Actuator/control uncertainty is inserted here. The reduced-order dynamics
    also project the written true-state update onto the configured vehicle
    envelope so wind, noise, and corridor blending do not create impossible
    recorded motion. This projection is an implementation guard inside the
    dynamics model, not a separate controller stage.

    Wind enters through the air-to-ground velocity mapping: the tracked
    command is an airspeed target, so the realized ground velocity shifts
    with the local wind sample. The autopilot response is modeled as a
    closed-loop *net* acceleration toward that target (a first-order speed
    response), which subsumes the thrust-drag balance; the surrogate drag
    term is therefore computed for diagnostics but deliberately does not
    enter the force balance (see the comment in ``step``). Vehicle-specific
    aerodynamic, inertia, and control parameters are exposed through
    configuration so higher-fidelity models can be calibrated in when
    flight data is available.
    """

    def __init__(self, vehicle_type="quadrotor", rng=None):
        # The actuator-uncertainty stream. It is the highest-frequency draw in
        # the simulator (twice per sub-step per vehicle), so on the old shared
        # global stream it dominated the draw ORDER: any change to how many
        # sub-steps ran re-realized demand, navigation and every channel's
        # noise as a side effect. See loft.core.rng.
        self._rng = active_random_streams().numpy(CONTROL) if rng is None else rng
        self.vehicle_type = normalize_vehicle_type(vehicle_type)
        profile = get_vehicle_profile(self.vehicle_type)
        dynamics = profile["dynamics"]
        performance = profile["performance"]
        self.true_state = VehicleState(vehicle_type=self.vehicle_type)
        self.mass = max(
            float(performance.get("mass", settings.active.performance.mass)),
            1e-6,
        )
        self.inertia = np.array(
            [
                max(float(dynamics.get("inertia_xx", settings.active.dynamics.inertia_xx)), 1e-6),
                max(float(dynamics.get("inertia_yy", settings.active.dynamics.inertia_yy)), 1e-6),
                max(float(dynamics.get("inertia_zz", settings.active.dynamics.inertia_zz)), 1e-6),
            ],
            dtype=float,
        )
        self.drag_coeff_x = float(dynamics.get("drag_coefficient_x", settings.active.dynamics.drag_coefficient_x))
        self.drag_coeff_y = float(dynamics.get("drag_coefficient_y", settings.active.dynamics.drag_coefficient_y))
        self.drag_coeff_z = float(dynamics.get("drag_coefficient_z", settings.active.dynamics.drag_coefficient_z))
        self.drag_coeff = np.array(
            [self.drag_coeff_x, self.drag_coeff_y, self.drag_coeff_z], dtype=float
        )
        self.reference_area = max(float(dynamics.get("reference_area", settings.active.dynamics.reference_area)), 0.0)
        self.gravity_z = -settings.active.dynamics.gravity
        self.gravity = np.array([0.0, 0.0, self.gravity_z], dtype=float)
        self.max_control_accel = max(float(dynamics.get("max_control_accel", settings.active.dynamics.max_control_accel)), 0.0)
        self.max_roll = math.radians(max(float(dynamics.get("max_roll", settings.active.dynamics.max_roll)), 0.0))
        self.max_pitch = math.radians(max(float(dynamics.get("max_pitch", settings.active.dynamics.max_pitch)), 0.0))
        self.max_body_rate = math.radians(max(float(dynamics.get("max_body_rate", settings.active.dynamics.max_body_rate)), 0.0))
        self.attitude_tc = max(float(dynamics.get("attitude_time_constant", settings.active.dynamics.attitude_time_constant)), 1e-6)
        self.attitude_damping = max(float(dynamics.get("attitude_damping_ratio", settings.active.dynamics.attitude_damping_ratio)), 0.0)

    def _wrap_angle(self, angle):
        return math.atan2(math.sin(angle), math.cos(angle))

    # The per-sub-step numeric path below works on scalar float triples
    # instead of numpy arrays: at 3 elements, array allocation and ufunc
    # dispatch dominate the arithmetic itself. Operation order matches the
    # previous numpy formulation so results stay bit-identical.

    def _corridor_tangent(self, current_corridor, dist_on_path):
        # One shared derivation with the guidance model's corridor frame, so
        # the tracked tangent and the commanded tangent cannot disagree.
        return corridor_tangent(current_corridor, dist_on_path)

    def _clip_ground_accel(self, ax, ay, az, vx, vy, vz, feasible_motion):
        """Clip the 3D ground-velocity acceleration vector to the profile envelope."""
        speed = math.sqrt(vx * vx + vy * vy + vz * vz)
        if speed > 1e-9 and (ax * vx + ay * vy + az * vz) < 0.0:
            limit = feasible_motion.max_decel
        else:
            limit = feasible_motion.max_accel
        norm = math.sqrt(ax * ax + ay * ay + az * az)
        if limit <= 0.0 or norm <= limit or norm < 1e-9:
            return ax, ay, az
        scale = limit / norm
        return ax * scale, ay * scale, az * scale

    def _drag_force(self, rel_x, rel_y, rel_z, density):
        speed = math.sqrt(rel_x * rel_x + rel_y * rel_y + rel_z * rel_z)
        if speed < 1e-9 or self.reference_area <= 0.0:
            return 0.0, 0.0, 0.0
        scalar = -0.5 * max(density, 0.0) * self.reference_area * speed
        return (
            scalar * self.drag_coeff_x * rel_x,
            scalar * self.drag_coeff_y * rel_y,
            scalar * self.drag_coeff_z * rel_z,
        )

    def _apply_actuator_uncertainty_and_bounds(self, feasible_motion):
        """Return noisy low-level commands bounded by the vehicle envelope.

        The upstream safety filter has already selected a nominally feasible
        reference. This method adds low-level actuator uncertainty and keeps
        the attempted command within the profile bounds before integration.
        """
        commanded_airspeed = feasible_motion.commanded_airspeed
        commanded_vertical_speed = feasible_motion.commanded_vertical_speed
        commanded_airspeed += self._rng.normal(
            0, settings.active.uncertainty.control.speed_noise_std
        )
        commanded_vertical_speed += self._rng.normal(
            0,
            settings.active.uncertainty.control.vertical_speed_noise_std,
        )

        commanded_airspeed = min(
            feasible_motion.max_airspeed,
            max(feasible_motion.min_airspeed, commanded_airspeed),
        )
        commanded_vertical_speed = min(
            feasible_motion.max_vertical_speed,
            max(feasible_motion.min_vertical_speed, commanded_vertical_speed),
        )
        return commanded_airspeed, commanded_vertical_speed

    def _project_realized_motion_to_envelope(
        self,
        px, py, pz,
        nx, ny, nz,
        pvx, pvy, pvz,
        wx, wy, wz,
        dt,
        feasible_motion,
    ):
        """Project the integrated state increment onto the vehicle envelope.

        This is an implementation guard inside the reduced-order true-state
        propagator, not a separate controller layer. It keeps the written
        displacement consistent with the configured air-relative speed, rate,
        and acceleration envelope while preserving the distinction between
        map-relative ground speed and air-relative vehicle speed.

        Takes and returns scalar triples: previous coords, integrated coords,
        previous ground velocity, and wind; returns
        ``(next_xyz, realized_ground_velocity, realized_air_velocity)``.
        """
        dt_safe = max(dt, 1e-9)
        air_x = (nx - px) / dt_safe - wx
        air_y = (ny - py) / dt_safe - wy
        air_z = (nz - pz) / dt_safe - wz

        horizontal_air_norm = math.hypot(air_x, air_y)
        if (
            feasible_motion.max_airspeed > 0.0
            and horizontal_air_norm > feasible_motion.max_airspeed
            and horizontal_air_norm > 1e-9
        ):
            scale = feasible_motion.max_airspeed / horizontal_air_norm
            air_x = air_x * scale
            air_y = air_y * scale

        air_z = min(
            feasible_motion.max_vertical_speed,
            max(feasible_motion.min_vertical_speed, air_z),
        )

        # Corridor centerline blending and corridor-boundary bookkeeping are
        # geometric corrections. Treat their implied velocity as a desired
        # realized motion, then enforce the same acceleration/deceleration
        # envelope to the full 3D ground-velocity vector before writing state.
        ax = (air_x + wx - pvx) / dt_safe
        ay = (air_y + wy - pvy) / dt_safe
        az = (air_z + wz - pvz) / dt_safe
        ax, ay, az = self._clip_ground_accel(ax, ay, az, pvx, pvy, pvz, feasible_motion)
        rvx = pvx + ax * dt
        rvy = pvy + ay * dt
        rvz = pvz + az * dt
        return (
            (px + rvx * dt, py + rvy * dt, pz + rvz * dt),
            (rvx, rvy, rvz),
            (rvx - wx, rvy - wy, rvz - wz),
        )

    def _integrate_attitude(self, dt, command_accel, feasible_motion):
        true_state = self.true_state
        g = max(settings.active.dynamics.gravity, 1e-6)
        # command_accel is in world axes; rotate it into the heading frame so
        # forward acceleration maps to pitch and lateral acceleration to roll
        # for any yaw (the raw world-axis mapping is only valid at yaw = 0).
        yaw = float(true_state.yaw)
        cos_yaw = math.cos(yaw)
        sin_yaw = math.sin(yaw)
        accel_forward = command_accel[0] * cos_yaw + command_accel[1] * sin_yaw
        accel_lateral = -command_accel[0] * sin_yaw + command_accel[1] * cos_yaw
        desired_roll = min(self.max_roll, max(-self.max_roll, accel_lateral / g))
        desired_pitch = min(self.max_pitch, max(-self.max_pitch, -accel_forward / g))
        desired_yaw_rate = min(
            feasible_motion.max_turn_rate,
            max(-feasible_motion.max_turn_rate, feasible_motion.commanded_heading_rate),
        )
        desired_yaw = self._wrap_angle(true_state.yaw + desired_yaw_rate * dt)

        omega_n = 1.0 / self.attitude_tc
        accel_gain = omega_n * omega_n
        damping_gain = 2.0 * self.attitude_damping * omega_n

        roll_rate = true_state.roll_rate + (
            accel_gain * self._wrap_angle(desired_roll - true_state.roll)
            + damping_gain * (0.0 - true_state.roll_rate)
        ) * dt
        pitch_rate = true_state.pitch_rate + (
            accel_gain * self._wrap_angle(desired_pitch - true_state.pitch)
            + damping_gain * (0.0 - true_state.pitch_rate)
        ) * dt
        yaw_rate = true_state.yaw_rate + (
            accel_gain * self._wrap_angle(desired_yaw - true_state.yaw)
            + damping_gain * (desired_yaw_rate - true_state.yaw_rate)
        ) * dt

        roll_rate = min(self.max_body_rate, max(-self.max_body_rate, roll_rate))
        pitch_rate = min(self.max_body_rate, max(-self.max_body_rate, pitch_rate))
        yaw_rate = min(self.max_body_rate, max(-self.max_body_rate, yaw_rate))

        true_state.roll = min(self.max_roll, max(-self.max_roll, true_state.roll + roll_rate * dt))
        true_state.pitch = min(self.max_pitch, max(-self.max_pitch, true_state.pitch + pitch_rate * dt))
        true_state.yaw = self._wrap_angle(true_state.yaw + yaw_rate * dt)
        true_state.roll_rate = roll_rate
        true_state.pitch_rate = pitch_rate
        true_state.yaw_rate = yaw_rate
        true_state.heading = true_state.yaw
        true_state.heading_rate = true_state.yaw_rate

    def step(self, dt, target, feasible_motion: FeasibleMotion, env_sample: EnvironmentSample, current_corridor):
        true_state = self.true_state

        if current_corridor is None:
            return true_state

        commanded_airspeed, commanded_vertical_speed = self._apply_actuator_uncertainty_and_bounds(
            feasible_motion
        )

        px, py, pz = true_state.x, true_state.y, true_state.z
        gvx, gvy, gvz = true_state.vx, true_state.vy, true_state.vz
        wx, wy, wz = env_sample.wind_x, env_sample.wind_y, env_sample.wind_z

        target_heading = getattr(target, "target_heading", true_state.heading)
        speed_tc = max(feasible_motion.speed_response_time_constant, 1e-6)
        vertical_tc = max(feasible_motion.vertical_speed_response_time_constant, 1e-6)
        cax = (commanded_airspeed * math.cos(target_heading) + wx - gvx) / speed_tc
        cay = (commanded_airspeed * math.sin(target_heading) + wy - gvy) / speed_tc
        caz = (commanded_vertical_speed + wz - gvz) / vertical_tc
        # Envelope-bounded response: the profile acceleration/deceleration
        # limits constrain the full 3D derivative of ground-relative velocity.
        cax, cay, caz = self._clip_ground_accel(cax, cay, caz, gvx, gvy, gvz, feasible_motion)
        ca_norm = math.sqrt(cax * cax + cay * cay + caz * caz)
        if self.max_control_accel > 0.0 and ca_norm > self.max_control_accel and ca_norm >= 1e-9:
            scale = self.max_control_accel / ca_norm
            cax, cay, caz = cax * scale, cay * scale, caz * scale

        drag_x, drag_y, drag_z = self._drag_force(gvx - wx, gvy - wy, gvz - wz, env_sample.density)
        # DELIBERATE NO-OP, not a bug: the autopilot command above is already
        # a closed-loop *net* acceleration (the first-order speed response
        # subsumes the thrust-drag balance), so subtracting surrogate drag
        # here would double-count it and make profile speed limits
        # unattainable. The "- drag + drag" force form is kept so the term
        # cancels with the exact floating-point rounding of the earlier
        # formulation, preserving bit-identical regression baselines. A
        # future explicit thrust-drag model should replace this whole block.
        tax = (self.mass * (cax - 0.0) - drag_x + drag_x) / self.mass + 0.0
        tay = (self.mass * (cay - 0.0) - drag_y + drag_y) / self.mass + 0.0
        taz = (self.mass * (caz - self.gravity_z) - drag_z + drag_z) / self.mass + self.gravity_z

        nvx = gvx + tax * dt
        nvy = gvy + tay * dt
        nvz = gvz + taz * dt
        nx = px + nvx * dt
        ny = py + nvy * dt
        nz = pz + nvz * dt

        self._integrate_attitude(dt, (cax, cay, caz), feasible_motion)

        tx, ty, tz = self._corridor_tangent(current_corridor, true_state.dist_on_path)
        ground_along = max(0.0, nvx * tx + nvy * ty + nvz * tz)
        next_dist = min(current_corridor.length, true_state.dist_on_path + ground_along * dt)
        if hasattr(current_corridor, "project_distance"):
            next_dist = min(
                current_corridor.length,
                max(
                    true_state.dist_on_path,
                    next_dist,
                    current_corridor.project_distance((nx, ny, nz), hint_dist=true_state.dist_on_path),
                ),
            )

        stop_line_dist = feasible_motion.stop_line_dist
        if stop_line_dist is not None:
            # Clamp forward progress only: a barrier that materializes behind
            # the current position (e.g. a queue barrier that just activated)
            # must not teleport the vehicle backwards.
            next_dist = min(next_dist, max(stop_line_dist, true_state.dist_on_path))

        corridor_coords = current_corridor.get_coords(next_dist)
        # Apply corridor centering as a mild first-order correction. The
        # correction is projected onto the cross-track plane so geometry
        # centering cannot subtract along-corridor progress from the commanded
        # speed.
        corridor_tracking_tau_s = 2.0
        blend = 1.0 - math.exp(-dt / max(corridor_tracking_tau_s, 1e-6))
        ccx = corridor_coords[0] - nx
        ccy = corridor_coords[1] - ny
        ccz = corridor_coords[2] - nz
        longitudinal = ccx * tx + ccy * ty + ccz * tz
        cross_x = ccx - longitudinal * tx
        cross_y = ccy - longitudinal * ty
        cross_z = ccz - longitudinal * tz
        buffer_m = getattr(current_corridor, "geofencing_buffer", None)
        cross_track_error = math.sqrt(cross_x * cross_x + cross_y * cross_y + cross_z * cross_z)
        if buffer_m and cross_track_error > float(buffer_m):
            excess_ratio = (cross_track_error - float(buffer_m)) / max(float(buffer_m), 1.0)
            blend = min(0.95, blend * (1.0 + min(5.0, 2.0 * excess_ratio)))
        nx = nx + blend * cross_x
        ny = ny + blend * cross_y
        nz = nz + blend * cross_z

        (nx, ny, nz), (rvx, rvy, rvz), (rax, ray, raz) = self._project_realized_motion_to_envelope(
            px, py, pz,
            nx, ny, nz,
            gvx, gvy, gvz,
            wx, wy, wz,
            dt,
            feasible_motion,
        )

        final_ground_along = max(0.0, rvx * tx + rvy * ty + rvz * tz)
        next_dist = min(
            current_corridor.length,
            true_state.dist_on_path + final_ground_along * dt,
        )
        if hasattr(current_corridor, "project_distance"):
            next_dist = min(
                current_corridor.length,
                max(
                    true_state.dist_on_path,
                    next_dist,
                    current_corridor.project_distance((nx, ny, nz), hint_dist=true_state.dist_on_path),
                ),
            )
        if stop_line_dist is not None:
            limit = max(stop_line_dist, true_state.dist_on_path)
            if next_dist > limit:
                # The stop-line/queue-barrier clamp must keep the WHOLE state
                # consistent, not just the along-track coordinate: pull the
                # position back along the corridor tangent by the overshoot
                # and cancel forward along-track velocity, so a pinned
                # vehicle reports zero progress rate (its true kinematics)
                # instead of a phantom groundspeed while standing still.
                overshoot = next_dist - limit
                next_dist = limit
                nx -= overshoot * tx
                ny -= overshoot * ty
                nz -= overshoot * tz
                along_v = rvx * tx + rvy * ty + rvz * tz
                if along_v > 0.0:
                    rvx -= along_v * tx
                    rvy -= along_v * ty
                    rvz -= along_v * tz

        true_state.dist_on_path = next_dist
        true_state.x = nx
        true_state.y = ny
        true_state.z = nz
        true_state.vx = rvx
        true_state.vy = rvy
        true_state.vz = rvz
        # ``groundspeed`` is the map-relative horizontal speed reported to
        # traffic outputs. ``airspeed`` is the horizontal air-relative speed
        # governed by the vehicle physical envelope. Wind links the two.
        # TODO: add an optional explicit operational ground-speed projection if
        # a future scenario requires ground speed to be capped after dynamics.
        dt_safe = max(dt, 1e-9)
        acc_x = (rvx - gvx) / dt_safe
        acc_y = (rvy - gvy) / dt_safe
        acc_z = (rvz - gvz) / dt_safe
        true_state.accel = math.sqrt(acc_x * acc_x + acc_y * acc_y + acc_z * acc_z)
        true_state.airspeed = math.hypot(rax, ray)
        true_state.vertical_speed_air = raz
        true_state.groundspeed = math.sqrt(rvx * rvx + rvy * rvy)
        true_state.along_path_speed = max(0.0, rvx * tx + rvy * ty + rvz * tz)
        true_state.speed = true_state.groundspeed

        return true_state
