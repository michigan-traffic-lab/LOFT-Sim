"""Patterns 2 and 6: a count is not a rate, and an average is not a threshold.

Pattern 2 -- an absolute count standing in for a rate, a density or a duration.
The count is always a derived quantity: it is the physical thing divided by a
cadence or a spacing, and both of those are configurable. So the physical thing
is what is configured and the count is derived from it, never the reverse. The
test that catches the whole family is a scale-invariance test: run the same
computation at 1x, 4x and 16x the geometric or temporal scale and assert the
DERIVED quantity -- spacing, buffer span, covered fraction -- is unchanged.

Pattern 6 -- a threshold or aggregate applied to a whole variable-length
object. Same failure seen from the other side: the answer depends on how the
object happens to be cut up. The test is to split a corridor into k pieces and
assert every derived quantity is unchanged.
"""

from __future__ import annotations


import os

import pytest

from loft.core.corridor_frame import resample_along_path
from loft.core.infrastructure import Corridor, Node, NodeType

SCENARIO_DIR = os.path.join(
    os.path.dirname(__file__), "..", "example", "scenarios"
)


def _scenario_root(scenario: str) -> str:
    """``default`` is a shipped example; ``case_study`` is a test fixture."""
    if scenario == "case_study":
        return os.path.join(os.path.dirname(__file__), "data", "case_study")
    return os.path.join(SCENARIO_DIR, scenario)


def _straight(length_m, waypoint_count=2, corridor_id="C"):
    """A straight corridor of *length_m* drawn with *waypoint_count* points."""
    nodes = {
        f"{corridor_id}n{i}": Node(
            f"{corridor_id}n{i}",
            length_m * i / (waypoint_count - 1),
            0.0,
            NodeType.WAYPOINT,
            z=100.0,
        )
        for i in range(waypoint_count)
    }
    keys = list(nodes)
    return Corridor(
        corridor_id,
        nodes[keys[0]],
        nodes[keys[-1]],
        route_points=[{"kind": "node", "node_id": key} for key in keys],
        node_lookup=nodes,
    )


# ---------------------------------------------------------------------------
# The resampler itself
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("scale", [1, 4, 16])
def test_sample_spacing_is_invariant_to_corridor_length(scale):
    """1x / 4x / 16x geometric scale: the SPACING is what stays fixed."""
    spacing_m = 20.0
    corridor = _straight(500.0 * scale)
    intervals = resample_along_path(corridor, spacing_m)

    widths = [end - start for start, end, _point in intervals]
    assert max(widths) - min(widths) < 1e-9, "intervals are not equal length"
    assert widths[0] == pytest.approx(spacing_m, rel=0.05), (
        f"a {corridor.length:g} m corridor was sampled at {widths[0]:.2f} m"
    )
    # The count follows the length, which is the direction that is allowed.
    assert len(intervals) == pytest.approx(corridor.length / spacing_m, rel=0.05)
    # And the intervals tile the corridor exactly.
    assert intervals[0][0] == pytest.approx(0.0)
    assert intervals[-1][1] == pytest.approx(corridor.length)


@pytest.mark.parametrize("waypoint_count", [2, 3, 7, 21])
def test_sampling_does_not_depend_on_how_densely_the_corridor_was_drawn(
    waypoint_count,
):
    """The A5 defect, directly: 2n-1 samples for any length.

    A 3.6 km corridor drawn with two waypoints got three samples and one drawn
    with seven got thirteen, so the same geometry produced comm quality 0.2833
    and 0.1408 against a true length-weighted 0.1528.
    """
    corridor = _straight(3600.0, waypoint_count=waypoint_count)
    intervals = resample_along_path(corridor, 20.0)
    assert len(intervals) == 180
    widths = [end - start for start, end, _point in intervals]
    assert max(widths) == pytest.approx(20.0)


@pytest.mark.parametrize("k", [1, 2, 5, 10])
def test_aggregates_are_unchanged_when_a_corridor_is_split_into_k_pieces(k):
    """Pattern 6: split the object, keep the answer.

    A quantity that varies along the corridor is averaged, and a threshold on
    it is taken as a covered fraction. Both must be identical whether the
    corridor is one object or k.
    """
    total_length = 4000.0
    spacing_m = 20.0

    def quantity(point):
        # Anything with structure along the corridor: a site at x = 1000 m
        # with a 500 m reach.
        return 1.0 if abs(point[0] - 1000.0) <= 500.0 else 0.0

    whole = resample_along_path(_straight(total_length), spacing_m)
    whole_mean = sum(quantity(p) for _s, _e, p in whole) / len(whole)
    whole_covered = sum(
        1 for _s, _e, p in whole if quantity(p) >= 0.5
    ) / len(whole)

    pieces = []
    for index in range(k):
        piece_length = total_length / k
        offset = index * piece_length
        nodes = {
            "a": Node("a", offset, 0.0, NodeType.WAYPOINT, z=100.0),
            "b": Node("b", offset + piece_length, 0.0, NodeType.WAYPOINT, z=100.0),
        }
        pieces.append(
            Corridor(
                f"piece{index}",
                nodes["a"],
                nodes["b"],
                route_points=[{"kind": "node", "node_id": key} for key in ("a", "b")],
                node_lookup=nodes,
            )
        )
    split = [
        interval for piece in pieces for interval in resample_along_path(piece, spacing_m)
    ]
    split_mean = sum(quantity(p) for _s, _e, p in split) / len(split)
    split_covered = sum(1 for _s, _e, p in split if quantity(p) >= 0.5) / len(split)

    assert split_mean == pytest.approx(whole_mean, abs=1e-9), (
        f"the length-weighted mean moved when split into {k}"
    )
    assert split_covered == pytest.approx(whole_covered, abs=1e-9), (
        f"the covered fraction moved when split into {k}"
    )


# ---------------------------------------------------------------------------
# CNS coverage rides on the resampler
# ---------------------------------------------------------------------------


def test_cns_corridor_coverage_is_length_weighted():
    """Identical geometry, different authoring density, same answer."""
    from loft.environment.infrastructure import (
        _corridor_sample_points,
        comm_point_quality,
    )

    # Facilities are (xy, tags) pairs.
    site = [((1800.0, 0.0), {"coverage_radius": "500", "comm_quality": "1.0"})]
    qualities = []
    for waypoint_count in (2, 3, 7, 21):
        corridor = _straight(3600.0, waypoint_count=waypoint_count)
        samples = _corridor_sample_points(corridor)
        qualities.append(
            sum(comm_point_quality(point, site) for point in samples) / len(samples)
        )
    assert max(qualities) - min(qualities) < 1e-9, (
        f"sampled comm quality depends on authoring density: {qualities}"
    )


def test_surveillance_coverage_thresholds_a_fraction_not_an_average():
    from loft.environment import infrastructure as infra

    assert hasattr(infra, "SURV_COVERED_FRACTION_MIN")
    assert hasattr(infra, "SURV_DETECTION_MIN")

    # A 3.6 km corridor with a site reaching 1 km of it: the whole-corridor
    # AVERAGE detection probability is far below 0.5 and the corridor used to
    # be dropped outright, while the covered fraction says what is true --
    # part of it is surveilled.
    detections = [1.0] * 50 + [0.0] * 130
    average = sum(detections) / len(detections)
    covered = sum(1 for value in detections if value >= infra.SURV_DETECTION_MIN) / len(
        detections
    )
    assert average < infra.SURV_COVERED_FRACTION_MIN
    assert covered == pytest.approx(50 / 180)


# ---------------------------------------------------------------------------
# Buffers are durations
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("rate_scale", [1, 4, 16])
def test_history_buffer_spans_a_fixed_duration_at_any_cadence(rate_scale):
    from loft.core.agent import STATE_HISTORY_SECONDS, _history_capacity

    base_period = 0.2
    period = base_period / rate_scale
    capacity = _history_capacity(period)
    span_s = (capacity - 1) * period
    assert span_s >= STATE_HISTORY_SECONDS - 1e-9, (
        f"at {1 / period:g} Hz the buffer spans {span_s:.1f} s, short of the "
        f"required {STATE_HISTORY_SECONDS:g} s"
    )
    # And it does not grow without bound either: one sample of slack.
    assert span_s <= STATE_HISTORY_SECONDS + period + 1e-9


def test_decision_log_is_a_time_budget_not_a_decision_count():
    from types import SimpleNamespace

    from loft.netops.policy_manager import PolicyManager

    class _NoElements:
        def apply_decisions(self, decisions, time_s):
            return list(decisions)

    manager = PolicyManager(_NoElements(), decision_log_seconds=60.0)

    class _Flood:
        name = "flood"

        def __init__(self):
            self.time_s = 0.0

        def evaluate(self, context):
            from loft.netops import PolicyDecision

            return [
                PolicyDecision(
                    kind="close_element",
                    target_kind="corridor",
                    target_id=f"C{index}",
                    params={},
                    policy=self.name,
                    time_s=context.time_s,
                )
                for index in range(50)
            ]

    policy = _Flood()
    manager.contingency = [policy]
    for step in range(200):
        manager.step(SimpleNamespace(time_s=float(step)))

    times = [decision.time_s for decision in manager.decision_log]
    assert times, "the log evicted everything"
    # Everything kept is inside the budget...
    assert max(times) - min(times) <= 60.0 + 1e-9
    # ...the most recent decision is always kept, whatever the rate...
    assert max(times) == pytest.approx(199.0)
    # ...and what was dropped is counted rather than silently gone.
    assert manager.decision_log_dropped_count > 0


# ---------------------------------------------------------------------------
# The corridor-wide vertical cap discloses its conservatism
# ---------------------------------------------------------------------------


def test_a_mixed_slope_corridor_reports_its_conservative_cap():
    from loft.mission.speed_profile import RouteSpeedProfilePlanner
    from loft.safety.saturation import reset_saturation, saturation_registry

    planner = RouteSpeedProfilePlanner()
    nodes = {
        "a": Node("a", 0.0, 0.0, NodeType.WAYPOINT, z=0.0),
        "b": Node("b", 100.0, 0.0, NodeType.WAYPOINT, z=100.0),   # steep
        "c": Node("c", 1100.0, 0.0, NodeType.WAYPOINT, z=100.0),  # level
    }
    mixed = Corridor(
        "mixed_slope",
        nodes["a"],
        nodes["c"],
        route_points=[{"kind": "node", "node_id": key} for key in ("a", "b", "c")],
        node_lookup=nodes,
    )

    reset_saturation()
    try:
        planner._max_vertical_fraction(mixed)
        channels = [record["channel"] for record in saturation_registry().records()]
    finally:
        reset_saturation()
    assert "speed_profile.corridor_vertical_fraction" in channels


@pytest.mark.parametrize("scenario", ["default", "case_study"])
def test_no_shipped_corridor_mixes_segment_slopes(scenario):
    """Which is why the corridor-wide cap is exactly right on shipped data."""
    from loft.core.network import AirspaceNetwork
    from loft.safety.saturation import reset_saturation, saturation_registry
    from loft.mission.speed_profile import RouteSpeedProfilePlanner

    path = os.path.join(
        _scenario_root(scenario), "network", "airspace_network_enriched.osm"
    )
    network, _, _ = AirspaceNetwork.load_osm(path)
    planner = RouteSpeedProfilePlanner()
    reset_saturation()
    try:
        for corridor in network.corridors.values():
            planner._max_vertical_fraction(corridor)
        channels = [record["channel"] for record in saturation_registry().records()]
    finally:
        reset_saturation()
    assert "speed_profile.corridor_vertical_fraction" not in channels, (
        f"{scenario} now has a mixed-slope corridor; its planned duration is "
        "conservative and the per-segment integration is worth revisiting"
    )
