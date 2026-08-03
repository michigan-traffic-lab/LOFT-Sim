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
        corridor_type="arterial_corridor",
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
# The reproduction pin still restores the old rule exactly
# ---------------------------------------------------------------------------


def _with_legacy(**pins):
    """Activate a settings tree with the named legacy pins set."""
    from copy import deepcopy

    from loft.config import settings
    from loft.config.settings import SettingsNode

    tree = settings.active.as_dict()
    tree = deepcopy(tree)
    tree["legacy"].update(pins)
    settings.active._replace(SettingsNode(tree))


def test_legacy_pins_restore_the_global_radius_and_the_binary_cliff():
    planner = RouteSpeedProfilePlanner()
    _with_legacy(fixed_node_turn_radius=True, binary_node_turn_cap=True)

    # Below the cliff: no cap at all.
    assert _turn_cap(planner, 14.9) == float("inf")
    # Above it: one angle-independent value, omega * 15 m.
    expected = math.radians(20.0) * 15.0
    for angle in (15.1, 41.1, 90.0, 104.0):
        assert _turn_cap(planner, angle) == pytest.approx(expected, rel=1e-12)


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


def test_the_curvature_pin_still_doubles_the_feasible_speed():
    """The measured signature of the defect, kept reproducible."""
    planner = RouteSpeedProfilePlanner()
    max_turn_rate = math.radians(14.0)
    corridor = _circular_arc(60.0, 120.0)

    correct = planner._curvature_speed_cap(corridor, max_turn_rate)
    _with_legacy(half_window_curvature=True)
    pinned = planner._curvature_speed_cap(corridor, max_turn_rate)
    assert pinned == pytest.approx(2.0 * correct, rel=1e-9)


def test_planned_curvature_agrees_with_the_projects_own_menger_curvature():
    """Pattern 1: two curvature implementations that must not disagree 2x.

    ``smoothing.max_plan_curvature`` is the exact Menger curvature of the
    smoothed polyline and is what the loader's turn-radius warning prints. The
    speed profile's windowed finite difference is a different estimator -- it
    averages the turn over ``2 * w`` of arc, so on a short sharp corner it
    reads lower than a pointwise maximum -- but the two must agree in scale.
    Measured on the shipped smoothed network they disagreed by 1.96x to 3.02x,
    a factor of two plus estimator spread; they now agree to within 1.51x, and
    the residual is entirely the window average.
    """
    import numpy as np

    from loft.core.smoothing import max_plan_curvature
    from loft.core.network import AirspaceNetwork

    import os

    network_path = os.path.join(
        os.path.dirname(__file__), "..", "example", "scenarios", "default",
        "network", "airspace_network_enriched.osm",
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
            ratios.append((corridor.corridor_id, menger / best))

    assert len(ratios) >= 5, "too few curved corridors to be meaningful"
    worst_id, worst = max(ratios, key=lambda item: item[1])
    assert worst < 1.6, (
        f"{worst_id}: the planner reads curvature {worst:.2f}x lower than the "
        "project's own Menger curvature of the same geometry"
    )
