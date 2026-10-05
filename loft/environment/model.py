from __future__ import annotations

import math

from loft.config import settings
from loft.models import EnvironmentSample
from loft.safety.saturation import KIND_FLOOR, report_saturation

#: Floor on the network-wide base communication quality. It is a hidden floor
#: on a CONFIGURED value (``uncertainty.comm.packet_loss_prob``), so it
#: reports: above 0.40 configured loss the base quality sticks here and every
#: higher setting realizes the same 0.35 link.
MIN_BASE_COMM_QUALITY = 0.2


def base_comm_quality_from_packet_loss(packet_loss_prob) -> float:
    """No-coverage base comm quality implied by a configured packet loss.

    One definition, shared with the session bootstrap's no-coverage baseline
    (``loft.runtime.runner``) -- two copies of this expression used to sit in
    the two files with nothing linking them.
    """
    loss = float(packet_loss_prob)
    quality = 1.0 - 2.0 * loss
    if quality < MIN_BASE_COMM_QUALITY:
        report_saturation(
            "environment.base_comm_quality",
            kind=KIND_FLOOR,
            requested=quality,
            effective=MIN_BASE_COMM_QUALITY,
            limit=MIN_BASE_COMM_QUALITY,
            detail=(
                "floor on the base comm quality implied by "
                f"uncertainty.comm.packet_loss_prob={loss:g}; every configured "
                "loss above 0.4 realizes the same link"
            ),
        )
        return MIN_BASE_COMM_QUALITY
    return quality



class CorridorEnvironmentModel:
    """
    Lightweight environment model for a corridor-based UAM simulator.

    The current implementation keeps the airspace reduced to corridor motion, but
    exposes a full environment sampling interface so richer field data can be
    plugged in later without changing the vehicle update loop.
    """

    def __init__(self, projection=None):
        #: The loaded network's lat/lon -> frame projection
        #: (:class:`loft.core.projection.OsmProjection`), used to anchor the
        #: wind and gust field to geography rather than to the frame origin.
        #: The frame origin is derived from the network's own node extent, so it
        #: MOVES when a node is added outside that extent; a field read at frame
        #: ``x`` and ``y`` would then change at nodes that did not move, which
        #: makes editing the network a physical act. ``None`` means there is no
        #: geography to anchor to (a synthetic corridor in a test, or the
        #: agent's own fallback model) and the frame is used directly.
        self.projection = projection
        self.base_density = settings.active.environment.base_density
        self.base_temperature = settings.active.environment.base_temperature
        self.density_scale_height = settings.active.environment.density_scale_height
        self.temperature_lapse = settings.active.environment.temperature_lapse
        self.mean_wind_x = settings.active.environment.mean_wind_x
        self.mean_wind_y = settings.active.environment.mean_wind_y
        self.gust_amplitude_x = settings.active.environment.gust_amplitude_ratio * self.mean_wind_x
        self.gust_amplitude_y = settings.active.environment.gust_amplitude_ratio * self.mean_wind_y
        self.gust_frequency = settings.active.environment.gust_frequency
        # Network-wide base qualities. When an infrastructure-support file is
        # active, corridors carry corridor-resolved baselines
        # (``corridor.infrastructure_support``) that replace these in
        # ``sample()``; the values here remain the no-coverage fallback (and
        # the only baseline when no support file is configured).
        self.base_nav_quality = 1.0
        # ``uncertainty.comm.packet_loss_prob`` is a configured value and this
        # is a hidden floor on it: above 0.40 configured loss the base quality
        # sticks at 0.2 and every higher setting realizes the same 0.35 link,
        # with the latency scale saturating at 3.333x. Unlike the floors in
        # the estimator and the awareness channel this one does NOT duplicate a
        # configured minimum, so it is reported rather than deleted -- a
        # negative base quality is not a meaningful link either.
        configured_loss = settings.active.uncertainty.comm.packet_loss_prob
        self.base_comm_quality = base_comm_quality_from_packet_loss(configured_loss)
        # Onboard-sensing (visual / DAA) channel quality: degraded by fog / rain / snow /
        # night / glare. Driven at runtime via this knob (1.0 = clear). Independent of comm.
        self.base_visibility_quality = 1.0
        # Base qualities set by an ACI override. Precedence for a vehicle's
        # sample is: ACI override > corridor infrastructure support >
        # configured base. Without this set the corridor support silently
        # replaced an overridden base quality in every vehicle sample, so
        # setOverride(base_comm_quality=...) changed getSample() but no
        # vehicle in a scenario with an infrastructure layer.
        self.overridden_qualities: set[str] = set()
        # Whether the cooperative communication channel exists at all. False = no comm module
        # (e.g. onboard-only support level): traffic awareness then relies on onboard sensing
        # (+ surveillance if present). base_comm_quality only matters when this is True.
        self.comm_available = True

    def field_position(self, x: float, y: float) -> tuple[float, float]:
        """Where to read a spatial field for a vehicle at frame *x*, *y*.

        The wind and gust fields are functions of position, and the frame the
        vehicle's position is expressed in has a FLOATING origin: it is derived
        from the network's node extent, so adding one node south or west of
        every existing node renumbers every other node's ``(x, y)``. Reading a
        field at frame coordinates therefore makes editing the network change
        the weather at nodes that did not move.

        Latitude and longitude do not float, so the field is read at the
        geodetically anchored position instead
        (:meth:`loft.core.projection.OsmProjection.to_geodetic_field_xy`).
        Without a projection there is no geography to anchor to and the frame is
        returned unchanged.
        """
        if self.projection is None:
            return float(x), float(y)
        return self.projection.to_geodetic_field_xy(x, y)

    def sample(
        self,
        x: float,
        y: float,
        z: float,
        t: float,
        vicinity_density_vehpkm: float = 0.0,
        corridor=None,
    ) -> EnvironmentSample:
        """Sample the environment at a position/time.

        When *corridor* is given and carries a corridor-resolved
        infrastructure-support record (``corridor.infrastructure_support``,
        attached at session start from the additional-config CNS site
        sections),
        its ``nav_quality`` / ``comm_quality`` replace the model's base
        qualities for this sample: infrastructure sets the baseline, the
        environment modifiers below still degrade it. Without an attachment
        (or with ``corridor=None``) behavior is unchanged. A base quality
        named in :attr:`overridden_qualities` (an ACI override) is not
        replaced: the override applies on every corridor.
        """
        field_x, field_y = self.field_position(x, y)
        gust_phase = 2.0 * math.pi * self.gust_frequency * t
        wind_x = self.mean_wind_x + self.gust_amplitude_x * math.sin(
            gust_phase + settings.active.environment.gust_spatial_frequency_xy * field_y
        )
        wind_y = self.mean_wind_y + self.gust_amplitude_y * math.cos(
            gust_phase + settings.active.environment.gust_spatial_frequency_xy * field_x
        )
        wind_z = settings.active.environment.vertical_wind_amplitude * math.sin(
            gust_phase
            + settings.active.environment.vertical_wind_spatial_frequency_xy
            * (field_x + field_y)
        )

        density = self.base_density * math.exp(-max(0.0, z) / self.density_scale_height)
        temperature_c = self.base_temperature - self.temperature_lapse * max(0.0, z)

        base_nav_quality = self.base_nav_quality
        base_comm_quality = self.base_comm_quality
        support = (
            getattr(corridor, "infrastructure_support", None)
            if corridor is not None
            else None
        )
        if support:
            corridor_nav_quality = support.get("nav_quality")
            if (
                corridor_nav_quality is not None
                and "base_nav_quality" not in self.overridden_qualities
            ):
                base_nav_quality = float(corridor_nav_quality)
            corridor_comm_quality = support.get("comm_quality")
            if (
                corridor_comm_quality is not None
                and "base_comm_quality" not in self.overridden_qualities
            ):
                base_comm_quality = float(corridor_comm_quality)

        local_density = max(0.0, vicinity_density_vehpkm)
        nav_quality = max(
            settings.active.environment.min_nav_quality,
            base_nav_quality
            - settings.active.environment.nav_quality_altitude_slope * max(0.0, z)
            - settings.active.environment.nav_quality_density_penalty
            * local_density,
        )
        comm_quality = max(
            settings.active.environment.min_comm_quality,
            base_comm_quality
            - settings.active.environment.comm_quality_wind_penalty * abs(wind_z)
            - settings.active.environment.comm_quality_density_penalty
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
