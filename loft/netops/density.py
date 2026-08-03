"""The one definition of local traffic density.

There were three, and only one of them was right.

``policies._corridor_density`` divided the corridor's vehicle count by the
corridor's own length in km, so the same three vehicles read as 71 veh/km on a
42 m interface and 0.8 veh/km on a 3.6 km arterial -- the quantity the
environment model's ``comm_quality_density_penalty`` is tuned against changed
by two orders of magnitude with the length of the object it was measured over.

``policies._node_density`` returned a raw COUNT into the same
``vicinity_density_vehpkm`` parameter. Because the adjacent corridors are all
shorter than a kilometre it under-reported by roughly ``1000 / L``, which made
the node contingency trigger need 75 vehicles adjacent to one node; five times
the shipped demand peaked at 38, so that channel was effectively dead.

``agent._local_vicinity_density`` was already correct: it counts vehicles
within a FIXED radius and divides by a FIXED window length, so the value is a
density of the neighbourhood and not an artifact of how the network happens to
be cut into corridors. This module is that definition, extracted, and the other
two are now callers.
"""

from __future__ import annotations

from loft.config import settings


def vicinity_window_km(radius_m: float) -> float:
    """The along-track extent a vicinity of *radius_m* covers, in km."""
    return max(2.0 * float(radius_m) / 1000.0, 1e-6)


def local_density_vehpkm(centre, radius_m, vehicles, *, exclude=None) -> float:
    """Vehicles per km within *radius_m* of *centre*.

    *centre* is an ``(x, y, z)`` triple in the simulation frame and *vehicles*
    is any iterable of objects exposing ``x``/``y``/``z``. The denominator is
    the fixed length of the neighbourhood window, never the length of whatever
    object the vehicles happen to be attached to -- that is the whole point of
    the helper.
    """
    radius_m = max(1.0, float(radius_m))
    radius_sq = radius_m * radius_m
    cx, cy, cz = (float(value) for value in centre)
    count = 0
    for vehicle in vehicles:
        if vehicle is exclude:
            continue
        dx = float(vehicle.x) - cx
        dy = float(vehicle.y) - cy
        dz = float(vehicle.z) - cz
        if dx * dx + dy * dy + dz * dz <= radius_sq:
            count += 1
    return count / vicinity_window_km(radius_m)


def configured_vicinity_radius_m() -> float:
    """The neighbourhood radius every density in the simulator shares."""
    # clamp-ok: the radius is squared as a membership test and doubled as the
    # window divisor, so a zero radius has no neighbourhood at all.
    return max(1.0, float(settings.active.environment.vicinity_radius))


def _airborne_states(corridors, *, exclude=None):
    """True states of every non-completed vehicle on *corridors*, deduplicated."""
    seen: set[int] = set()
    for corridor in corridors:
        if corridor is None:
            continue
        for drone in getattr(corridor, "active_drones", ()):
            if drone is exclude or id(drone) in seen:
                continue
            if str(getattr(drone, "state", "")) == "COMPLETED":
                continue
            seen.add(id(drone))
            yield drone.dynamics.true_state


def corridor_vicinity_density_vehpkm(corridor, *, radius_m=None) -> float:
    """Density in the neighbourhood of a corridor's midpoint."""
    radius_m = configured_vicinity_radius_m() if radius_m is None else radius_m
    centre = corridor.get_coords(0.5 * float(corridor.length))
    return local_density_vehpkm(
        centre, radius_m, _airborne_states((corridor,))
    )


def node_vicinity_density_vehpkm(node, network, *, radius_m=None) -> float:
    """Density in the neighbourhood of a node.

    Only the corridors touching the node are searched, which is a spatial index
    over the network rather than part of the definition: a vehicle further than
    *radius_m* away is excluded by the radius test regardless.
    """
    radius_m = configured_vicinity_radius_m() if radius_m is None else radius_m
    adjacent = [
        corridor
        for corridor in network.corridors.values()
        if corridor.start_node is node or corridor.end_node is node
    ]
    return local_density_vehpkm(
        (node.x, node.y, node.z), radius_m, _airborne_states(adjacent)
    )


__all__ = [
    "configured_vicinity_radius_m",
    "corridor_vicinity_density_vehpkm",
    "local_density_vehpkm",
    "node_vicinity_density_vehpkm",
    "vicinity_window_km",
]
