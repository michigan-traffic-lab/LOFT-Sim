"""Route speed planning: the turn cap belongs to the vehicle and to the turn.

Two defects in ``_turn_boundary_caps``, both from the same missing step.

The cap was ``max_turn_rate * 15.0`` -- one global radius for every vehicle
type, so a multirotor, a VTOL and a fixed-wing were all told to fly the same
15 m arc and only their turn rates differed. And it applied as a binary cliff
at 15 deg: every shipped junction from 41.1 deg to 104.0 deg received the
identical 3.665 m/s cap, a gentle bend treated exactly like a hairpin, with a
discontinuity that a network authored near 15 deg would straddle.

A turn of ``theta`` flown over an arc of ``L`` has radius ``L / theta``, and a
vehicle limited to ``omega`` rad/s can fly it at ``omega * L / theta``. That is
continuous in the angle and carries the vehicle's own turn rate.
"""

from __future__ import annotations

import math

import pytest

from loft.core.infrastructure import Corridor, Node, NodeType
from loft.mission.speed_profile import RouteSpeedProfilePlanner


def _corridor(corridor_id, points, speed_mps=45.0):
    nodes = {
        f"{corridor_id}n{i}": Node(
            f"{corridor_id}n{i}", float(x), float(y),
            NodeType.WAYPOINT, z=float(z),
        )
        for i, (x, y, z) in enumerate(points)
    }
    keys = list(nodes)
    corridor = Corridor(
        corridor_id,
        nodes[keys[0]],
        nodes[keys[-1]],
        route_points=[{"kind": "node", "node_id": key} for key in keys],
        node_lookup=nodes,
    )
    corridor.speed_mps = speed_mps
    return corridor


def _bend(angle_deg, leg_m=1000.0):
    """Two straight corridors meeting at *angle_deg*."""
    theta = math.radians(angle_deg)
    first = _corridor("in", [(0.0, 0.0, 100.0), (leg_m, 0.0, 100.0)])
    second = _corridor(
        "out",
        [
            (leg_m, 0.0, 100.0),
            (leg_m + leg_m * math.cos(theta), leg_m * math.sin(theta), 100.0),
        ],
    )
    return [first, second]


def _turn_cap(planner, angle_deg, max_turn_rate_deg_s=20.0):
    corridors = _bend(angle_deg)
    caps = [float("inf")] * len(corridors)
    turn_caps = planner._turn_boundary_caps(
        corridors, caps, math.radians(max_turn_rate_deg_s)
    )
    return turn_caps[1]


# ---------------------------------------------------------------------------
# Continuous in the angle
# ---------------------------------------------------------------------------


def test_turn_cap_is_continuous_in_the_turn_angle():
    planner = RouteSpeedProfilePlanner()
    angles = [5.0, 10.0, 14.9, 15.1, 20.0, 45.0, 90.0, 104.0]
    caps = [_turn_cap(planner, angle) for angle in angles]

    # Monotone: a sharper bend never permits a higher speed.
    for earlier, later in zip(caps, caps[1:]):
        assert later <= earlier + 1e-9, f"cap rose with the angle: {caps}"

    # No cliff at 15 deg. The old rule jumped from unlimited to 5.24 m/s there.
    below, above = _turn_cap(planner, 14.9), _turn_cap(planner, 15.1)
    assert above == pytest.approx(below, rel=0.05), (
        f"the cap jumps across 15 deg: {below:.3f} -> {above:.3f} m/s"
    )


def test_a_gentle_bend_is_not_capped_like_a_hairpin():
    planner = RouteSpeedProfilePlanner()
    gentle = _turn_cap(planner, 41.1)
    hairpin = _turn_cap(planner, 104.0)
    # These are the two extremes of the shipped network's junction angles, and
    # they used to receive the identical 3.665 m/s cap.
    assert gentle > 2.0 * hairpin, (
        f"a 41 deg bend ({gentle:.3f} m/s) is treated like a 104 deg hairpin "
        f"({hairpin:.3f} m/s)"
    )


def test_turn_cap_matches_omega_times_the_turn_radius():
    planner = RouteSpeedProfilePlanner()
    for angle_deg in (20.0, 45.0, 90.0):
        theta = math.radians(angle_deg)
        expected = math.radians(20.0) * planner.NODE_TURN_ARC_M / theta
        assert _turn_cap(planner, angle_deg) == pytest.approx(expected, rel=1e-9)


# ---------------------------------------------------------------------------
# The vehicle's own turn rate, not a module constant
# ---------------------------------------------------------------------------


def test_turn_cap_tracks_the_vehicle_turn_rate():
    planner = RouteSpeedProfilePlanner()
    # The three built-in profiles' max_turn_rate values.
    slow = _turn_cap(planner, 90.0, max_turn_rate_deg_s=10.0)
    medium = _turn_cap(planner, 90.0, max_turn_rate_deg_s=14.0)
    fast = _turn_cap(planner, 90.0, max_turn_rate_deg_s=20.0)
    assert slow < medium < fast
    assert medium / slow == pytest.approx(1.4, rel=1e-9)
    assert fast / slow == pytest.approx(2.0, rel=1e-9)


# ---------------------------------------------------------------------------
# Corridor curvature: the inter-chord angle is kappa * w, not kappa * 2w
# ---------------------------------------------------------------------------
#
# ``_curvature_speed_cap`` samples three points ``w`` apart in arc length and
# measures the angle between the two chords. A tangent rotates by ``kappa * w``
# over an arc of ``w``, so that angle IS ``kappa * w``. The code divided by
# ``2 * w``, halving every curvature, so every corridor was planned at twice
# the turn-feasible speed.


def _circular_arc(radius_m, sweep_deg, point_count=400, speed_mps=100.0):
    """A polyline sampling a circular arc of known radius."""
    sweep = math.radians(sweep_deg)
    points = []
    for index in range(point_count + 1):
        theta = sweep * index / point_count
        points.append(
            (radius_m * math.sin(theta), radius_m * (1.0 - math.cos(theta)), 100.0)
        )
    return _corridor("arc", points, speed_mps=speed_mps)


@pytest.mark.parametrize("radius_m", [60.0, 150.0, 400.0])
def test_curvature_cap_is_omega_times_the_true_arc_radius(radius_m):
    planner = RouteSpeedProfilePlanner()
    max_turn_rate = math.radians(14.0)
    corridor = _circular_arc(radius_m, 120.0)

    cap = planner._curvature_speed_cap(corridor, max_turn_rate)
    assert cap == pytest.approx(max_turn_rate * radius_m, rel=0.02), (
        f"a {radius_m:g} m arc is capped at {cap:.3f} m/s where omega * R is "
        f"{max_turn_rate * radius_m:.3f} m/s"
    )


#: Bound on ``menger / windowed`` -- the planner reading LOW.
#:
#: Measured maximum on both shipped networks: 0.863 (access_corridor_001), so
#: the planner never reads below Menger anywhere today.  The historical
#: ``angle / (2 * w)`` bug halved the windowed estimate, which puts this
#: statistic at 1.73; 1.6 is between the two, so the bug is caught and the
#: correct code passes with room.
_MENGER_OVER_WINDOWED_MAX = 1.6

#: Bound on ``windowed / menger`` -- the planner reading HIGH.
#:
#: Measured maximum on both shipped networks: 13.006 (corridor_002).  That is
#: not a defect; see the test docstring.  A formula error that DOUBLED the
#: windowed estimate would put it at 26.0, so 20.0 catches a 2x error while
#: leaving the legitimate 13.006 a 1.5x margin.  This bound is loose in
#: absolute terms and the docstring says what that costs.
_WINDOWED_OVER_MENGER_MAX = 20.0


@pytest.mark.parametrize("scenario", ["default", "case_study"])
def test_planned_curvature_stays_in_scale_with_the_projects_own_menger_curvature(
    scenario,
):
    """Pattern 1: two curvature implementations that must not disagree 2x.

    ``smoothing.max_plan_curvature`` is the exact Menger curvature of the
    smoothed polyline and is what the loader's turn-radius warning prints.  The
    speed profile's windowed finite difference is a different estimator.  Both
    average the turn over an arc, but over DIFFERENT arcs, and that is the whole
    story of the numbers below:

    * Menger averages over the polyline's own vertex spacing -- for a corner of
      angle ``theta`` between legs ``a`` and ``b`` it returns about
      ``2 * theta / (a + b)``;
    * the windowed estimator averages over the fixed ``w = 25 m`` chord pair and
      returns ``theta / w``.

    So wherever the authored vertices are far apart the windowed estimator
    legitimately reads HIGHER, by roughly the ratio of the two scales.  Measured
    on both shipped networks (their geometry is identical; they differ only in
    comm/nav tags), worst corridor first::

        corridor_002           w/m = 13.006   4 pts,  ~400 m vertex spacing
        priority_corridor_001  w/m =  7.596   7 pts,  up to 1486 m spacing
        corridor_001           w/m =  4.137   7 pts,  ~150 m spacing
        arterial_corridor_002  w/m =  2.974
        priority_corridor_002  w/m =  2.222
        access_corridor_002    w/m =  1.876
        access_corridor_001    w/m =  1.158  13 pts,  ~45 m spacing

    The ordering is the vertex-spacing ordering.  ``access_corridor_001``, whose
    45 m spacing is closest to the 25 m window, is the one where the two
    estimators nearly coincide.

    The docstring here used to claim the windowed estimator "reads lower than a
    pointwise maximum" and that the two "agree to within 1.51x".  Both are false
    in the measured direction, and the test asserted only ``menger / windowed``,
    whose maximum is 0.863 -- comfortably under its 1.6 bound and unable to
    move much, because it is bounded below by nothing the code does.  The
    estimator drifts UPWARD (that is where ``theta / w`` lives), and in that
    direction nothing was guarded at all.  This test exists to catch the class
    of defect that produced the ``angle / (2 * w)`` bug, so leaving the live
    direction unasserted made it inoperative for its own purpose.

    What the two-sided form catches: any change that scales the windowed
    estimator by 2x or more in either direction, which is the shape of every
    curvature-formula error this module has actually had (wrong denominator,
    half-angle vs full-angle, chord length vs arc length).

    What it CANNOT catch, and why the upper bound is 20 and not 2: the
    legitimate spread between the two estimators is already 13x on this network,
    set by how coarsely the corridors happen to be drawn rather than by either
    formula.  A defect that scales the estimator by less than about 1.5x
    upward, or that only affects corridors other than ``corridor_002``, passes.
    Tightening the bound would require normalising each corridor by its own
    vertex spacing -- a different, better test that nobody has written.  Until
    then this is a scale check, not an agreement check, and it is named that
    way so nobody re-reads it as one.
    """
    import numpy as np

    from loft.core.smoothing import max_plan_curvature
    from loft.core.network import AirspaceNetwork

    import os

    here = os.path.dirname(__file__)
    scenario_root = (
        os.path.join(here, "data", "case_study")
        if scenario == "case_study"
        else os.path.join(here, "..", "example", "scenarios", scenario)
    )
    network_path = os.path.join(
        scenario_root, "network", "airspace_network_enriched.osm"
    )
    network, _, _ = AirspaceNetwork.load_osm(network_path)
    planner = RouteSpeedProfilePlanner()
    window = planner.curvature_window_m

    ratios = []
    for corridor in network.corridors.values():
        if corridor.length <= 2.0 * window or len(corridor.path_points) < 4:
            continue
        step = max(planner.sample_spacing_m, window / 2.0)
        best = 0.0
        dist = window
        while dist <= corridor.length - window:
            p0 = np.array(corridor.get_coords(dist - window))
            p1 = np.array(corridor.get_coords(dist))
            p2 = np.array(corridor.get_coords(dist + window))
            incoming, outgoing = p1[:2] - p0[:2], p2[:2] - p1[:2]
            norms = (np.linalg.norm(incoming), np.linalg.norm(outgoing))
            if min(norms) > 1e-6:
                cosine = float(np.dot(incoming, outgoing) / (norms[0] * norms[1]))
                angle = math.acos(max(-1.0, min(1.0, cosine)))
                if angle > 1e-3:
                    best = max(best, planner._curvature_from_chord_angle(angle))
            dist += step
        menger = max_plan_curvature(corridor.path_points)
        if best > 0.0 and menger > 0.0:
            ratios.append((corridor.corridor_id, menger, best))

    assert len(ratios) >= 5, "too few curved corridors to be meaningful"

    low_id, low_menger, low_windowed = max(
        ratios, key=lambda item: item[1] / item[2]
    )
    assert low_menger / low_windowed < _MENGER_OVER_WINDOWED_MAX, (
        f"{low_id}: the planner reads curvature "
        f"{low_menger / low_windowed:.3f}x LOWER than the project's own Menger "
        "curvature of the same geometry, past what the window average explains"
    )

    high_id, high_menger, high_windowed = max(
        ratios, key=lambda item: item[2] / item[1]
    )
    assert high_windowed / high_menger < _WINDOWED_OVER_MENGER_MAX, (
        f"{high_id}: the planner reads curvature "
        f"{high_windowed / high_menger:.3f}x HIGHER than the project's own "
        "Menger curvature of the same geometry; the window-scale ratio on this "
        "network explains up to 13.0x, so this is a formula error, not spread"
    )
