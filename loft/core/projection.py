"""The one local flat-earth projection between OSM lat/lon and the sim frame.

Two independent implementations of this used to exist: the network loader's
``_OsmProjection`` and ``telemetry.protocol.projection_from_network_file``.
They agreed only by being written from the same paragraph, and any change to
one silently offset the viewer from the simulation. There is now one class,
and the telemetry payload is derived from it.

Why the frame origin is not the map bounds
------------------------------------------
Both implementations anchored the frame at ``<bounds>``' south-west corner and
took the reference latitude from the bounds midpoint. ``<bounds>`` is a DISPLAY
extent -- how much map to draw -- and an editor writes it from whatever the
user has panned to. Anchoring the frame to it makes an editing action a
physical one: widening the drawn area translated every node in the simulation
frame. Measured on the case-study scenario, translating ONLY the origin (538 m
east, 492 m north, with every relative distance identical) changed completed
flights from 20 to 19 and total energy by +8.0 %.

The frame is therefore anchored to the network's own geometry -- the extent of
its nodes -- which is a property of the airspace and not of the view.
``<bounds>`` keeps its real job: it is projected into this frame like any other
coordinate pair and reported as the drawing extent.

The node extent still FLOATS: adding a node south or west of every existing one
moves the origin and renumbers every node's ``(x, y)``. That is fine for
geometry, because only differences matter, but a field defined on ``x`` and
``y`` would move with it. So no environmental field may read frame coordinates
directly -- see :mod:`loft.environment.model`, which anchors the gust field's
spatial phase to this projection's geodetic origin instead.
"""

from __future__ import annotations

import math

#: Metres per degree of latitude in the local flat-earth approximation.
METERS_PER_DEGREE_LAT = 111_320.0


class OsmProjection:
    """Flat-earth lat/lon -> local metres for one loaded OSM document."""

    def __init__(
        self,
        origin_lat: float,
        origin_lon: float,
        reference_lat: float,
        display_extent: tuple[float, float, float, float],
    ):
        self.origin_lat = float(origin_lat)
        self.origin_lon = float(origin_lon)
        self.reference_lat = float(reference_lat)
        #: (min_lat, min_lon, max_lat, max_lon) of the drawing extent.
        self.display_extent = tuple(float(v) for v in display_extent)
        self.m_per_deg_lat = METERS_PER_DEGREE_LAT
        self.m_per_deg_lon = METERS_PER_DEGREE_LAT * max(
            math.cos(math.radians(self.reference_lat)), 1e-6
        )

    @classmethod
    def for_document(
        cls,
        *,
        node_extent: tuple[float, float, float, float] | None,
        bounds_extent: tuple[float, float, float, float] | None,
    ) -> "OsmProjection":
        """Build the projection for one OSM document.

        *node_extent* and *bounds_extent* are ``(min_lat, min_lon, max_lat,
        max_lon)``; either may be None when the document does not supply it.
        """
        if node_extent is None and bounds_extent is None:
            raise ValueError("OSM file has no <bounds> and no node coordinates.")

        display = bounds_extent or node_extent
        anchor = node_extent or bounds_extent

        min_lat, min_lon, max_lat, max_lon = anchor
        return cls(
            origin_lat=min_lat,
            origin_lon=min_lon,
            reference_lat=(min_lat + max_lat) / 2.0,
            display_extent=display,
        )

    def to_xy(self, lat, lon) -> tuple[float, float]:
        x = (float(lon) - self.origin_lon) * self.m_per_deg_lon
        y = (float(lat) - self.origin_lat) * self.m_per_deg_lat
        return x, y

    def to_latlon(self, x, y) -> tuple[float, float]:
        """Inverse of :meth:`to_xy`."""
        lon = float(x) / self.m_per_deg_lon + self.origin_lon
        lat = float(y) / self.m_per_deg_lat + self.origin_lat
        return lat, lon

    def to_geodetic_field_xy(self, x, y) -> tuple[float, float]:
        """Frame metres -> metres from the fixed geodetic anchor.

        The frame origin FLOATS with the network's node extent, so a field
        defined on frame ``x`` and ``y`` moves whenever a node is added outside
        the current extent -- an editing action would change the physics for
        nodes that did not move. Every node's latitude and longitude are
        absolute, so a field evaluated here instead is a function of geography
        alone and is invariant to the extent.

        The anchor is the equator and the prime meridian, and BOTH axes use the
        single constant :data:`METERS_PER_DEGREE_LAT`. That is deliberate: any
        per-scenario scale (the local metres-per-degree-longitude, which depends
        on the extent's midpoint latitude) would float with the extent again and
        defeat the point. The consequence is that a spatial wavelength given in
        metres is a wavelength along a meridian, and one degree of longitude
        counts as the same distance at every latitude -- for the sinusoidal
        gust field this is a choice of reference frame, not a physical claim.
        """
        lat, lon = self.to_latlon(x, y)
        return lon * METERS_PER_DEGREE_LAT, lat * METERS_PER_DEGREE_LAT

    def map_bounds(self) -> tuple[float, float, float, float]:
        """The drawing extent in frame metres: ``(x_min, x_max, y_min, y_max)``."""
        min_lat, min_lon, max_lat, max_lon = self.display_extent
        x_min, y_min = self.to_xy(min_lat, min_lon)
        x_max, y_max = self.to_xy(max_lat, max_lon)
        return (x_min, x_max, y_min, y_max)

    def as_payload(self) -> dict[str, float]:
        """The projection as the telemetry registry publishes it."""
        return {
            "originLat": self.origin_lat,
            "originLon": self.origin_lon,
            "metersPerDegreeLat": self.m_per_deg_lat,
            "metersPerDegreeLon": self.m_per_deg_lon,
        }


def _extent(values_lat, values_lon):
    if not values_lat or not values_lon:
        return None
    return (min(values_lat), min(values_lon), max(values_lat), max(values_lon))


def projection_from_osm_root(root) -> OsmProjection:
    """The projection of an already-parsed OSM document root."""
    bounds = root.find("bounds")
    bounds_extent = None
    if bounds is not None:
        bounds_extent = (
            float(bounds.get("minlat", "0.0")),
            float(bounds.get("minlon", "0.0")),
            float(bounds.get("maxlat", "0.0")),
            float(bounds.get("maxlon", "0.0")),
        )
    nodes = root.findall("node")
    node_extent = _extent(
        [float(n.get("lat", "0.0")) for n in nodes],
        [float(n.get("lon", "0.0")) for n in nodes],
    )
    return OsmProjection.for_document(
        node_extent=node_extent, bounds_extent=bounds_extent
    )
