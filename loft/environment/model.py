from __future__ import annotations

import math

from loft.config import settings
from loft.models import EnvironmentSample


class CorridorEnvironmentModel:
    """
    Lightweight environment model for a corridor-based UAM simulator.

    The current implementation keeps the airspace reduced to corridor motion, but
    exposes a full environment sampling interface so richer field data can be
    plugged in later without changing the vehicle update loop.
    """

    def __init__(self):
        self.base_density = settings.active.environment.base_density_kgpm3
        self.base_temperature_c = settings.active.environment.base_temperature_c
        self.density_scale_height_m = settings.active.environment.density_scale_height_m
        self.temperature_lapse_c_per_m = settings.active.environment.temperature_lapse_c_per_m
        self.mean_wind_x = settings.active.environment.mean_wind_x_mps
        self.mean_wind_y = settings.active.environment.mean_wind_y_mps
        self.gust_amplitude_x = settings.active.environment.gust_amplitude_ratio * self.mean_wind_x
        self.gust_amplitude_y = settings.active.environment.gust_amplitude_ratio * self.mean_wind_y
        self.gust_frequency_hz = settings.active.environment.gust_frequency_hz
        self.base_nav_quality = 1.0
        self.base_comm_quality = max(
            0.2,
            1.0
            - 2.0 * settings.active.uncertainty.communication.packet_loss_prob,
        )
        # Onboard-sensing (visual / DAA) channel quality: degraded by fog / rain / snow /
        # night / glare. Driven at runtime via this knob (1.0 = clear). Independent of comm.
        self.base_visibility_quality = 1.0
        # Whether the cooperative communication channel exists at all. False = no comm module
        # (e.g. onboard-only support level): traffic awareness then relies on onboard sensing
        # (+ surveillance if present). base_comm_quality only matters when this is True.
        self.comm_available = True

    def sample(self, x: float, y: float, z: float, t: float, vicinity_density_vehpkm: float = 0.0) -> EnvironmentSample:
        gust_phase = 2.0 * math.pi * self.gust_frequency_hz * t
        wind_x = self.mean_wind_x + self.gust_amplitude_x * math.sin(
            gust_phase + settings.active.environment.gust_spatial_frequency_xy * y
        )
        wind_y = self.mean_wind_y + self.gust_amplitude_y * math.cos(
            gust_phase + settings.active.environment.gust_spatial_frequency_xy * x
        )
        wind_z = settings.active.environment.vertical_wind_amplitude_mps * math.sin(
            gust_phase
            + settings.active.environment.vertical_wind_spatial_frequency_xy * (x + y)
        )

        density = self.base_density * math.exp(-max(0.0, z) / self.density_scale_height_m)
        temperature_c = self.base_temperature_c - self.temperature_lapse_c_per_m * max(0.0, z)

        local_density = max(0.0, vicinity_density_vehpkm)
        nav_quality = max(
            settings.active.environment.min_nav_quality,
            self.base_nav_quality
            - settings.active.environment.nav_quality_altitude_slope * max(0.0, z)
            - settings.active.environment.nav_quality_density_penalty_per_vehpkm
            * local_density,
        )
        comm_quality = max(
            settings.active.environment.min_comm_quality,
            self.base_comm_quality
            - settings.active.environment.comm_quality_wind_penalty * abs(wind_z)
            - settings.active.environment.comm_quality_density_penalty_per_vehpkm
            * local_density,
        )

        return EnvironmentSample(
            wind_x=wind_x,
            wind_y=wind_y,
            wind_z=wind_z,
            density=density,
            temperature_c=temperature_c,
            nav_quality=nav_quality,
            comm_quality=comm_quality,
            visibility_quality=max(0.05, min(1.0, self.base_visibility_quality)),
        )
