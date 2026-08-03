from __future__ import annotations

import numpy as np

from loft.config import settings
from loft.core.cadence import is_due
from loft.models import EnvironmentSample, VehicleState
from loft.safety.saturation import KIND_FLOOR, report_saturation


class VehicleEstimator:
    """
    Lightweight state estimator with environment-scaled sensor uncertainty.

    The implementation is intentionally simple at this stage: it is an
    update-rate-limited noisy estimate rather than a full Kalman filter.
    """

    def __init__(self):
        self.estimated_state = VehicleState()
        self.bias_x = (
            np.random.normal(0, settings.active.estimation.position_bias_std)
            if settings.active.uncertainty.enabled
            else 0.0
        )
        self.bias_y = (
            np.random.normal(0, settings.active.estimation.position_bias_std)
            if settings.active.uncertainty.enabled
            else 0.0
        )
        self.bias_z = (
            np.random.normal(0, settings.active.estimation.altitude_bias_std)
            if settings.active.uncertainty.enabled
            else 0.0
        )
        self.update_period = 1.0 / max(
            0.1, settings.active.estimation.update_rate
        )
        self.last_update_time = None
        # Vehicle's IMPERFECT estimate of the local wind (true wind + estimation error). The SAME
        # estimate is consumed by the controller's ground->air feed-forward (via the agent), so
        # wind compensation is imperfect and strong/gusty wind leaves a residual control error.
        self.estimated_wind = (0.0, 0.0)

    def _wrap_angle(self, angle):
        return np.arctan2(np.sin(angle), np.cos(angle))

    def reanchor_corridor(self, corridor_id, dist_on_path: float) -> None:
        """Move the HELD estimate into a new corridor's along-track frame.

        ``dist_on_path`` is frame-local to the active corridor, so a corridor
        change invalidates the held value outright: 136 m along the corridor
        just left is not 136 m along the corridor just entered, and on a
        shorter corridor it is not even on the corridor.

        :meth:`estimate` already re-anchors across a corridor change, but it
        only runs when a refresh is due.  The estimator is rate-limited, so
        between refreshes the agent keeps consuming a held estimate -- and the
        corridor advance happens inside the dynamics sub-step loop, which runs
        four times per refresh at shipped defaults.  Measured over the frozen
        600 s paper run, 196 guidance frames were computed against a held
        estimate still carrying the previous corridor's along-track distance
        (worst: 928.1 m on a 547.9 m corridor while the truth was 0.00 m).
        That is what drove the corridor frame off the end of the corridor and
        produced a 191.6 m/s airspeed command.

        The agent owns the corridor index, so the agent is the mutator that
        must call this -- the same "invalidate where the input changes" rule
        the element-capacity envelope follows.
        """
        state = self.estimated_state
        state.corridor_id = corridor_id
        state.dist_on_path = float(dist_on_path)

    def estimate(
        self,
        true_state: VehicleState,
        env_sample: EnvironmentSample,
        current_time: float,
        *,
        force_refresh: bool = False,
    ) -> VehicleState:
        # ``force_refresh`` lets a caller that owns its own due schedule (the
        # agent's sub-macro-step estimation cadence) bypass the internal
        # macro-clock rate gate, which is float-exact and would otherwise
        # spuriously reject a due refresh by ~1e-16 s of accumulation error.
        # Callers that do not pass it get the legacy gating bit-for-bit.
        # The agent forces the refresh whenever this cadence runs on the
        # sub-step clock, so this internal gate is always the macro-clock one.
        should_refresh = force_refresh or is_due(
            self.last_update_time,
            current_time,
            self.update_period,
            on_macro_clock=True,
        )

        if not should_refresh:
            return self.estimated_state

        # Imperfect local-wind estimate: true wind + estimation error that grows with wind
        # magnitude (~25% relative, floored). Used BOTH here (prediction dead-reckoning) and by
        # the controller (ground->air feed-forward) so the two share one wind belief. A strong or
        # gusty wind is therefore only partially compensated, leaving a real residual control error.
        if settings.active.uncertainty.enabled:
            w_err = max(0.5, 0.25 * float(np.hypot(env_sample.wind_x, env_sample.wind_y)))
            self.estimated_wind = (
                float(env_sample.wind_x + np.random.normal(0.0, w_err)),
                float(env_sample.wind_y + np.random.normal(0.0, w_err)),
            )
        else:
            self.estimated_wind = (float(env_sample.wind_x), float(env_sample.wind_y))

        predicted_state = self.estimated_state.copy()
        if self.last_update_time is None:
            predicted_state = true_state.copy()
        else:
            dt = current_time - self.last_update_time
            # Dead-reckon with the onboard motion model + the ESTIMATED wind (not the true wind:
            # using true wind here would perfectly cancel wind drift and hide it from conformance).
            we_x, we_y = self.estimated_wind
            predicted_state.x += dt * (predicted_state.airspeed * np.cos(predicted_state.heading) + we_x)
            predicted_state.y += dt * (predicted_state.airspeed * np.sin(predicted_state.heading) + we_y)
            predicted_state.z += dt * (predicted_state.vertical_speed_air)
            predicted_state.dist_on_path += dt * max(0.0, predicted_state.along_path_speed)

        measurement_state = true_state.copy()
        self.last_update_time = current_time

        # dist_on_path is frame-local to the active corridor. When the vehicle
        # crossed into a new corridor since the last update, the dead-reckoned
        # prediction still lives in the OLD corridor's frame; blending the two
        # frames produces a meaningless along-track estimate (hundreds of
        # meters off for several updates). The onboard estimator knows its
        # active corridor, so re-anchor the along-track prediction in the new
        # frame before filtering.
        if predicted_state.corridor_id != measurement_state.corridor_id:
            predicted_state.dist_on_path = measurement_state.dist_on_path

        if settings.active.uncertainty.enabled:
            # Hidden 0.2 floor beneath the configured ``min_nav_quality``
            # (default 0.4) and beneath any corridor-level ``nav_quality``,
            # which the environment model applies unfloored.  A GNSS-denial
            # study at 0.05 expects a 20x noise multiplier and silently gets
            # 5x.  Reported, not changed.
            if env_sample.nav_quality < 0.2:
                report_saturation(
                    "estimator.nav_quality",
                    kind=KIND_FLOOR,
                    requested=env_sample.nav_quality,
                    effective=0.2,
                    limit=0.2,
                    detail=(
                        "hidden code floor below environment.min_nav_quality; "
                        "the navigation noise multiplier saturates at 5x"
                    ),
                )
            nav_scale = 1.0 / max(0.2, env_sample.nav_quality)

            measurement_state.x += self.bias_x + np.random.normal(
                0,
                settings.active.uncertainty.nav.position_error_std
                * nav_scale,
            )
            measurement_state.y += self.bias_y + np.random.normal(
                0,
                settings.active.uncertainty.nav.position_error_std
                * nav_scale,
            )
            measurement_state.z += self.bias_z + np.random.normal(
                0,
                settings.active.uncertainty.nav.altitude_error_std
                * nav_scale,
            )

            measurement_state.airspeed = max(
                0.0,
                measurement_state.airspeed
                + np.random.normal(
                    0,
                    0.35
                    * settings.active.uncertainty.nav.velocity_error_std
                    * nav_scale,
                ),
            )
            measurement_state.vertical_speed_air += np.random.normal(
                0,
                settings.active.uncertainty.nav.velocity_error_std
                * nav_scale,
            )
            measurement_state.heading = self._wrap_angle(
                measurement_state.heading + np.random.normal(0, 0.05 * nav_scale)
            )
            # Kinematic quantities consumed by following / separation must also carry the nav
            # error, otherwise nav degradation cannot affect along-track tracking. dist_on_path
            # is the projection of the (noisy) position estimate onto the corridor, so it inherits
            # a position-scale error; groundspeed/vx/vy/vz inherit a velocity-scale error.
            measurement_state.dist_on_path += np.random.normal(
                0,
                settings.active.uncertainty.nav.position_error_std
                * nav_scale,
            )
            measurement_state.groundspeed = max(
                0.0,
                measurement_state.groundspeed
                + np.random.normal(
                    0,
                    settings.active.uncertainty.nav.velocity_error_std
                    * nav_scale,
                ),
            )
            measurement_state.along_path_speed = max(
                0.0,
                measurement_state.along_path_speed
                + np.random.normal(
                    0,
                    settings.active.uncertainty.nav.velocity_error_std
                    * nav_scale,
                ),
            )
            velocity_error_std = (
                settings.active.uncertainty.nav.velocity_error_std
            )
            measurement_state.vx += np.random.normal(0, velocity_error_std * nav_scale)
            measurement_state.vy += np.random.normal(0, velocity_error_std * nav_scale)
            measurement_state.vz += np.random.normal(0, velocity_error_std * nav_scale)

        # Filter gains are FIXED constants, NOT scheduled on nav_quality. A real onboard
        # estimator does not know the true navigation error/quality, so it cannot adapt its
        # gain to it. Scheduling alpha on nav_quality let the filter "peek" at the true noise
        # level and self-cancel degradation (worse nav -> more smoothing), which made nav
        # quality have almost no net effect on the estimate. With a fixed gain, worse nav
        # (larger measurement noise below) genuinely degrades the estimate.
        alpha_p = min(1.0, settings.active.estimation.position_filter_gain)
        alpha_v = min(1.0, settings.active.estimation.speed_filter_gain)
        alpha_psi = min(1.0, settings.active.estimation.heading_filter_gain)

        predicted_state.x = (1.0 - alpha_p) * predicted_state.x + alpha_p * measurement_state.x
        predicted_state.y = (1.0 - alpha_p) * predicted_state.y + alpha_p * measurement_state.y
        predicted_state.z = (1.0 - alpha_p) * predicted_state.z + alpha_p * measurement_state.z
        predicted_state.airspeed = max(
            0.0,
            (1.0 - alpha_v) * predicted_state.airspeed + alpha_v * measurement_state.airspeed,
        )
        predicted_state.vertical_speed_air = (
            (1.0 - alpha_v) * predicted_state.vertical_speed_air + alpha_v * measurement_state.vertical_speed_air
        )
        heading_error = self._wrap_angle(measurement_state.heading - predicted_state.heading)
        predicted_state.heading = self._wrap_angle(predicted_state.heading + alpha_psi * heading_error)
        predicted_state.yaw = predicted_state.heading

        predicted_state.vx = (1.0 - alpha_v) * predicted_state.vx + alpha_v * measurement_state.vx
        predicted_state.vy = (1.0 - alpha_v) * predicted_state.vy + alpha_v * measurement_state.vy
        predicted_state.vz = (1.0 - alpha_v) * predicted_state.vz + alpha_v * measurement_state.vz
        predicted_state.roll = measurement_state.roll
        predicted_state.pitch = measurement_state.pitch
        predicted_state.roll_rate = measurement_state.roll_rate
        predicted_state.pitch_rate = measurement_state.pitch_rate
        predicted_state.yaw_rate = measurement_state.yaw_rate
        predicted_state.heading_rate = measurement_state.heading_rate
        predicted_state.groundspeed = max(
            0.0, (1.0 - alpha_v) * predicted_state.groundspeed + alpha_v * measurement_state.groundspeed
        )
        predicted_state.along_path_speed = max(
            0.0,
            (1.0 - alpha_v) * predicted_state.along_path_speed
            + alpha_v * measurement_state.along_path_speed,
        )
        predicted_state.speed = predicted_state.groundspeed
        # Filtered (prediction advanced by 3-D along-path speed above), so worse nav -> noisier
        # along-track estimate that the follower acts on, instead of the exact truth.
        predicted_state.dist_on_path = (1.0 - alpha_p) * predicted_state.dist_on_path + alpha_p * measurement_state.dist_on_path
        predicted_state.energy_j = measurement_state.energy_j
        predicted_state.flight_mode = measurement_state.flight_mode
        predicted_state.corridor_id = measurement_state.corridor_id

        self.estimated_state = predicted_state
        return self.estimated_state
