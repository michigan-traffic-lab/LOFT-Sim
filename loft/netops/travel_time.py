"""Shared element-ETA estimation for strategic operating policies.

Both operation-management modes compared in the case study consume the same
estimate of when a flight reaches each airspace element along its path:

- 4D volume-based operation wraps each element ETA in a buffer window and
  requires the resulting per-flight 4D volumes to never overlap;
- element-centric demand-capacity balancing shifts requested demand by the
  same ETAs and requires the resulting per-element flow over a time horizon
  to stay inside each element's capacity envelope.

Keeping the estimator in one place guarantees that the two modes disagree
only in their operating logic, never in their travel-time assumptions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class ElementEta:
    """Estimated occupancy interval of one element along a flight's path."""

    element_id: str          # corridor/node id, or namespaced terminal resource id
    element_kind: str        # "corridor" | "node" | "vertiport"
    entry_time_s: float
    exit_time_s: float


def terminal_resource_id(node) -> str:
    """Stable identifier shared by every consumer of a vertiport pad resource."""
    return f"vertiport:{node.node_id}:pads"


def pad_climb_height_m(corridor, node=None) -> float:
    """How far a movement climbs above the PAD along *corridor* [m].

    The one definition of "climb out of the pad", shared with
    :meth:`loft.core.network.AirspaceNetwork._clearance_distance`, which
    derives the same interface's terminal zone from ``abs(point.z -
    reference_z)``. This function used to use ``corridor.altitude``, which is
    ``max(z)`` in ABSOLUTE frame terms, so the two conventions agreed only
    because every shipped vertiport sits at ``z = 0``. On a rooftop pad at
    100 m under a corridor topping out at 120 m, the absolute reading charges
    the pad for a 120 m climb instead of the 20 m actually flown -- a 6.0x
    throttle on that vertiport's movement rate, with nothing validating that a
    vertiport endpoint's z is the pad elevation.

    Falls back to the absolute altitude only when no pad node is supplied.
    """
    points = getattr(corridor, "path_points", None) or ()
    if node is None or not points:
        return max(0.0, float(getattr(corridor, "altitude", 0.0) or 0.0))
    reference_z = float(getattr(node, "z", 0.0) or 0.0)
    return max(
        (abs(float(point[2]) - reference_z) for point in points),
        default=0.0,
    )


def interface_traversal_hold_s(corridor, node=None) -> float:
    """Climb-limited traversal time of a vertiport interface corridor [s].

    The interface climbs from the pad to the corridor's flight altitude along
    a steep slanted path, so its traversal is limited by whichever is slower:
    covering the path length at the corridor's nominal speed, or gaining the
    altitude at the vertical-rate limit. The vertical rate uses the slower of
    the modeled climb and descent limits so one shared estimate stays safe for
    any departure/arrival mix. This is the single source of truth for how long
    one movement occupies the vertiport's pad resource; both strategic modes
    (4D pad reservations and the DCB pad envelope) must consume it.

    *node* is the pad the movement occupies. The climb it is charged for is
    measured from that pad, not from the coordinate origin; see
    :func:`pad_climb_height_m`.
    """
    from loft.config import settings

    speed = float(getattr(corridor, "speed_mps", 0.0) or 0.0)
    if speed <= 0.0:
        speed = 10.0
    length = max(0.0, float(getattr(corridor, "length", 0.0) or 0.0))
    horizontal_s = length / max(speed, 0.1)

    try:
        performance = settings.active.performance
        climb = float(getattr(performance, "max_climb_rate", 0.0) or 0.0)
        descent = float(getattr(performance, "max_descent_rate", 0.0) or 0.0)
    except Exception:
        climb = descent = 0.0
    vertical_rate = min(rate for rate in (climb or 4.0, descent or 3.0))
    # clamp-ok: a divisor. A configured climb or descent rate of zero is not a
    # slower climb, it is one that never finishes.
    vertical_s = pad_climb_height_m(corridor, node) / max(vertical_rate, 0.1)

    # One second is a floor on a DERIVED duration, not on anything an operator
    # authored, and it is load-bearing: this hold is itself the divisor in
    # vertiport_capacity_per_hour (``pads * 3600 / hold_s``).
    # clamp-ok: a degenerate interface -- zero length and zero climb -- would
    # otherwise report a vertiport of unbounded capacity, the one value that
    # removes the terminal constraint from both strategic modes at once.
    return max(1.0, horizontal_s, vertical_s)


def endpoint_terminal_zone(corridor, role: str):
    """Return the derived endpoint zone for ``role``, without topology inference."""
    zone = getattr(corridor, f"{role}_terminal_zone", None)
    if callable(zone):
        zone = zone()
    if zone is not None:
        return zone
    return next(
        (
            candidate
            for candidate in (getattr(corridor, "terminal_zones", ()) or ())
            if getattr(candidate, "role", None) == role
        ),
        None,
    )


def terminal_zone_time_interval(
    corridor,
    zone,
    corridor_entry_time_s: float,
    corridor_exit_time_s: float,
    *,
    speed_profile_row=None,
) -> tuple[float, float]:
    """Map a terminal-zone distance interval onto a corridor ETA interval.

    Strategic consumers intentionally use the same distance-to-time mapping:
    the zone bounds are clamped to the corridor's 3-D path length. When a
    sampled speed profile is available, its distance/speed points determine
    the elapsed-time fractions; otherwise constant mean traversal speed is
    assumed. No extra climb/descent time is added because vertical travel is
    already part of the 3-D path.
    """
    corridor_length = max(0.0, float(getattr(corridor, "length", 0.0) or 0.0))
    entry_s = float(corridor_entry_time_s)
    exit_s = max(entry_s, float(corridor_exit_time_s))
    if corridor_length <= 1e-9:
        return entry_s, entry_s

    start_dist = max(
        0.0,
        min(corridor_length, float(getattr(zone, "start_dist", 0.0) or 0.0)),
    )
    end_dist = max(
        start_dist,
        min(corridor_length, float(getattr(zone, "end_dist", start_dist) or start_dist)),
    )
    start_fraction = _elapsed_fraction_at_distance(
        speed_profile_row, start_dist, corridor_length
    )
    end_fraction = _elapsed_fraction_at_distance(
        speed_profile_row, end_dist, corridor_length
    )
    traversal_s = exit_s - entry_s
    return (
        entry_s + traversal_s * start_fraction,
        entry_s + traversal_s * end_fraction,
    )


def _elapsed_fraction_at_distance(profile_row, distance: float, corridor_length: float) -> float:
    points = (profile_row or {}).get("points") or ()
    samples = []
    for point in points:
        try:
            sample_dist, sample_speed = float(point[0]), float(point[1])
        except (IndexError, TypeError, ValueError):
            continue
        if math.isfinite(sample_dist) and math.isfinite(sample_speed):
            samples.append((sample_dist, max(0.0, sample_speed)))
    samples.sort(key=lambda sample: sample[0])
    if len(samples) < 2:
        return min(max(0.0, distance / corridor_length), 1.0)

    # Ensure the integration domain spans the complete corridor. Endpoint
    # speeds are extended only when a caller supplies a truncated sample set.
    if samples[0][0] > 0.0:
        samples.insert(0, (0.0, samples[0][1]))
    if samples[-1][0] < corridor_length:
        samples.append((corridor_length, samples[-1][1]))

    def elapsed_until(target_dist: float) -> float:
        target = min(max(0.0, target_dist), corridor_length)
        elapsed = 0.0
        for (d0, v0), (d1, v1) in zip(samples, samples[1:]):
            left = min(max(0.0, d0), corridor_length)
            right = min(max(left, d1), corridor_length)
            if target <= left + 1e-12:
                break
            covered = min(target, right) - left
            if covered <= 0.0:
                continue
            ratio = covered / max(right - left, 1e-12)
            covered_end_speed = v0 + ratio * (v1 - v0)
            elapsed += 2.0 * covered / max(0.1, v0 + covered_end_speed)
            if target <= right + 1e-12:
                break
        return elapsed

    total = elapsed_until(corridor_length)
    if total <= 1e-12:
        return min(max(0.0, distance / corridor_length), 1.0)
    return min(max(0.0, elapsed_until(distance) / total), 1.0)


def _terminal_resource_eta(
    corridor,
    zone,
    entry_s: float,
    exit_s: float,
    profile_row=None,
) -> ElementEta:
    zone_entry_s, zone_exit_s = terminal_zone_time_interval(
        corridor,
        zone,
        entry_s,
        exit_s,
        speed_profile_row=profile_row,
    )
    node = zone.node
    return ElementEta(
        element_id=terminal_resource_id(node),
        element_kind="vertiport",
        entry_time_s=zone_entry_s,
        exit_time_s=zone_exit_s,
    )


def estimate_element_etas(
    path_corridors,
    departure_time_s: float,
    *,
    speed_profile=None,
    default_speed_mps: float = 10.0,
    node_occupancy_s: float = 0.0,
    include_vertiports: bool = False,
) -> list[ElementEta]:
    """Estimate entry/exit times for every element along a corridor path.

    Corridor traversal time first uses a positive, finite ``duration_s``
    from the flight's planned speed-profile row, matching the per-segment
    duration consumed by the 4D preflight scheduler. If that duration is
    missing or invalid, the estimator falls back to the row's mean positive
    entry/exit speed, the corridor's nominal speed, or
    ``default_speed_mps``. Controlled end nodes get a point interval widened
    by ``node_occupancy_s``.

    With ``include_vertiports``, the derived departure zone on the first
    corridor and arrival zone on the last corridor are emitted for their
    vertiport node resources as ``element_kind="vertiport"``. Their entry
    timestamps are the movement-service starts used by DCB's rolling-count
    ledger; their exit timestamps delimit only the local terminal zone, not
    the whole adjacent corridor. Off by default: existing consumers (4D
    scheduler parity and unimpeded-duration accounting) see an unchanged
    list.

    This is a kinematic estimate for strategic planning; realized times
    differ through tactical interaction, which is exactly what the two
    operation-management modes handle differently.
    """
    profile_by_corridor = {}
    for row in speed_profile or []:
        corridor_id = str(row.get("corridor_id", "") or "")
        if corridor_id:
            profile_by_corridor[corridor_id] = row

    etas: list[ElementEta] = []
    cursor_s = float(departure_time_s)

    last_index = len(path_corridors) - 1
    for corridor_index, corridor in enumerate(path_corridors):
        corridor_id = str(getattr(corridor, "corridor_id", "") or "")
        profile_row = profile_by_corridor.get(corridor_id)
        traversal_s = _profile_duration_s(profile_row)
        if traversal_s is None:
            speed = _corridor_speed(corridor, profile_row, default_speed_mps)
            traversal_s = float(corridor.length) / max(speed, 0.1)
        entry_s = cursor_s
        exit_s = cursor_s + traversal_s

        departure_zone = (
            endpoint_terminal_zone(corridor, "departure")
            if include_vertiports and corridor_index == 0
            else None
        )
        if departure_zone is not None:
            etas.append(_terminal_resource_eta(
                corridor, departure_zone, entry_s, exit_s, profile_row
            ))

        etas.append(ElementEta(
            element_id=corridor_id,
            element_kind="corridor",
            entry_time_s=entry_s,
            exit_time_s=exit_s,
        ))

        end_node = getattr(corridor, "end_node", None)
        arrival_zone = (
            endpoint_terminal_zone(corridor, "arrival")
            if include_vertiports and corridor_index == last_index
            else None
        )
        if arrival_zone is not None:
            etas.append(_terminal_resource_eta(
                corridor, arrival_zone, entry_s, exit_s, profile_row
            ))
        elif end_node is not None and end_node.requires_access_control():
            etas.append(ElementEta(
                element_id=str(end_node.node_id),
                element_kind="node",
                entry_time_s=exit_s,
                exit_time_s=exit_s + max(0.0, float(node_occupancy_s)),
            ))
            exit_s += max(0.0, float(node_occupancy_s))

        cursor_s = exit_s

    return etas


def corridor_traversal_s(corridor, profile_row=None, default_speed_mps: float = 10.0) -> float:
    """Planned traversal time of one corridor, as :func:`estimate_element_etas` uses it."""
    traversal_s = _profile_duration_s(profile_row)
    if traversal_s is None:
        speed = _corridor_speed(corridor, profile_row, default_speed_mps)
        traversal_s = float(corridor.length) / max(speed, 0.1)
    return float(traversal_s)


def remaining_traversal_s(
    corridor,
    profile_row,
    distance_on_corridor: float,
    default_speed_mps: float = 10.0,
) -> float:
    """Planned time still needed to leave *corridor* from *distance_on_corridor*.

    The elapsed share follows the profile's speed samples, so a vehicle part
    way through a corridor that accelerates or decelerates is charged for the
    slow part it still has to fly, not for an even share of the total.
    """
    total_s = corridor_traversal_s(corridor, profile_row, default_speed_mps)
    length = max(0.0, float(getattr(corridor, "length", 0.0) or 0.0))
    if length <= 1e-9:
        return 0.0
    fraction = _elapsed_fraction_at_distance(
        profile_row, max(0.0, float(distance_on_corridor)), length
    )
    return max(0.0, total_s * (1.0 - fraction))


def _profile_duration_s(profile_row) -> float | None:
    if profile_row is None:
        return None
    try:
        duration_s = float(profile_row.get("duration_s", 0.0) or 0.0)
    except (TypeError, ValueError):
        return None
    if math.isfinite(duration_s) and duration_s > 0.0:
        return duration_s
    return None


def _corridor_speed(corridor, profile_row, default_speed_mps: float) -> float:
    if profile_row is not None:
        entry = float(profile_row.get("entry_speed_mps", 0.0) or 0.0)
        exit_speed = float(profile_row.get("exit_speed_mps", 0.0) or 0.0)
        if entry > 0.0 or exit_speed > 0.0:
            values = [v for v in (entry, exit_speed) if v > 0.0]
            return sum(values) / len(values)
    nominal = getattr(corridor, "speed_mps", None)
    if nominal is not None and float(nominal) > 0.0:
        return float(nominal)
    return float(default_speed_mps)
