"""Regression tests for the canonical corridor smoothing API."""

from __future__ import annotations

import math
import types

import pytest

from loft.core.smoothing import (
    APPROXIMATING_METHODS,
    CANONICAL_SMOOTHING_METHODS,
    DEFAULT_RESOLUTION,
    MAX_OUTPUT_POINTS,
    interior_waypoint_deviation,
    max_plan_curvature,
    smooth_path,
)


SOURCE = [
    (0.0, 0.0, 0.0),
    (10.0, 10.0, 5.0),
    (20.0, 0.0, 10.0),
    (30.0, 10.0, 0.0),
]


def _assert_points(actual, expected) -> None:
    assert len(actual) == len(expected)
    for actual_point, expected_point in zip(actual, expected):
        assert actual_point == pytest.approx(expected_point, abs=1e-9)


def _gaps(points):
    return [math.dist(a, b) for a, b in zip(points, points[1:])]


def _length(points):
    return sum(_gaps(points))


def _semicircle(count: int, radius: float = 1000.0):
    """A long, smooth, evenly spaced corridor: the shape that exposed the bug."""
    return [
        (
            radius * math.cos(math.pi * index / (count - 1)),
            radius * math.sin(math.pi * index / (count - 1)),
            0.0,
        )
        for index in range(count)
    ]


def test_only_four_canonical_method_names_are_supported() -> None:
    assert CANONICAL_SMOOTHING_METHODS == (
        "catmull_rom",
        "bspline",
        "nurbs",
        "chaikin",
    )
    for method in CANONICAL_SMOOTHING_METHODS:
        assert smooth_path(SOURCE, method=method)


@pytest.mark.parametrize(
    "alias",
    [
        "hermite",
        "catmull-rom",
        "b_spline",
        "b-spline",
        "legacy_bspline",
        "weighted_bspline",
        "weighted_b_spline",
        "weighted-b-spline",
        "corner_cutting",
        "Catmull_Rom",
        " catmull_rom ",
        "unknown",
    ],
)
def test_historical_aliases_and_noncanonical_spellings_are_rejected(alias) -> None:
    with pytest.raises(ValueError, match="Unsupported smoothing method"):
        smooth_path(SOURCE, method=alias)


# ---------------------------------------------------------------------------
# Resolution is one scale-free knob
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("removed", ["num_points", "samples_per_segment"])
def test_absolute_point_counts_are_gone_from_the_public_signature(removed) -> None:
    with pytest.raises(TypeError):
        smooth_path(SOURCE, method="bspline", **{removed: 8})


@pytest.mark.parametrize("resolution", [0.0, -1.0, float("nan"), float("inf")])
def test_resolution_must_be_a_positive_distance(resolution) -> None:
    with pytest.raises(ValueError, match="resolution"):
        smooth_path(SOURCE, method="catmull_rom", resolution=resolution)


@pytest.mark.parametrize("method", CANONICAL_SMOOTHING_METHODS)
@pytest.mark.parametrize("resolution", [5.0, 10.0, 40.0])
def test_output_spacing_is_bounded_by_the_requested_resolution(
    method, resolution
) -> None:
    actual = smooth_path(_semicircle(240), method=method, resolution=resolution)
    assert max(_gaps(actual)) <= resolution * (1.0 + 1e-9)


@pytest.mark.parametrize("method", CANONICAL_SMOOTHING_METHODS)
def test_long_corridor_keeps_its_length_through_every_method(method) -> None:
    """The regression guard for the truncation bug.

    A 240-waypoint, 3.1 km arc used to come out of ``bspline`` as 50 points
    covering the first ~40% of the corridor plus one straight-line shortcut to
    the end: an 1850 m gap and a 9% length error, silently. Every method must
    now trace the whole corridor at the requested spacing.
    """
    source = _semicircle(240)
    source_length = _length(source)
    actual = smooth_path(source, method=method, resolution=10.0)

    assert _length(actual) == pytest.approx(source_length, rel=0.01)
    assert max(_gaps(actual)) <= 10.0 * (1.0 + 1e-9)
    # No abandoned geometry: every authored waypoint has output nearby. The
    # bound is the cubic B-spline interior deviation (0.236 * leg) plus one
    # output step, so it also holds for the approximating methods.
    tolerance = 0.24 * max(_gaps(source)) + 10.0
    for waypoint in source:
        assert min(math.dist(waypoint, point) for point in actual) <= tolerance


@pytest.mark.parametrize("method", CANONICAL_SMOOTHING_METHODS)
def test_resolution_is_scale_free_across_corridor_lengths(method) -> None:
    """Doubling the corridor doubles the point count instead of thinning it."""
    short = smooth_path(_semicircle(120, radius=500.0), method=method, resolution=10.0)
    long = smooth_path(_semicircle(240, radius=1000.0), method=method, resolution=10.0)
    assert len(long) == pytest.approx(2 * len(short), rel=0.05)


def test_a_resolution_finer_than_the_ceiling_warns_and_names_the_corridor(
    capsys,
) -> None:
    actual = smooth_path(
        _semicircle(240),
        method="catmull_rom",
        resolution=0.01,
        label="north_leg",
    )
    captured = capsys.readouterr().out
    assert "Warning" in captured
    assert "north_leg" in captured
    assert str(MAX_OUTPUT_POINTS) in captured
    assert len(actual) <= MAX_OUTPUT_POINTS + 1


def test_bspline_no_longer_truncates_at_an_absolute_point_budget() -> None:
    """The exact failure mode: a straight-line shortcut across the tail."""
    source = _semicircle(120)
    actual = smooth_path(source, method="bspline", resolution=10.0)
    # The old implementation stopped emitting after 50 points and then let
    # _force_endpoints jump to the corridor end.
    assert len(actual) > 50
    assert max(_gaps(actual)) < 11.0
    assert _length(actual) == pytest.approx(_length(source), rel=0.01)


def test_arc_length_resampling_makes_spacing_uniform() -> None:
    """Parameter-uniform sampling bunches points where the curve is slow."""
    actual = smooth_path(_semicircle(120), method="catmull_rom", resolution=10.0)
    gaps = _gaps(actual)
    assert max(gaps) / min(gaps) < 1.001


# ---------------------------------------------------------------------------
# Shape
# ---------------------------------------------------------------------------


def test_catmull_rom_golden_geometry() -> None:
    actual = smooth_path(
        SOURCE,
        method="catmull_rom",
        smooth_z=True,
        resolution=10.0,
        tension=0.5,
    )
    _assert_points(
        actual,
        [
            (0.0, 0.0, 0.0),
            (6.035101013680, 6.732165008303, 3.017550506840),
            (12.745526443998, 7.671050268294, 6.598509172087),
            (18.696370068867, 0.928302450169, 9.731410661942),
            (24.915661057750, 4.211484178379, 5.612471601778),
            (30.0, 10.0, 0.0),
        ],
    )


def test_uniform_parameterization_pin_reproduces_the_published_geometry() -> None:
    """The legacy pins exist only to keep published results reproducible."""
    actual = smooth_path(
        SOURCE,
        method="catmull_rom",
        smooth_z=True,
        tension=0.5,
        parameterization="uniform",
        legacy_samples_per_segment=3,
    )
    _assert_points(
        actual,
        [
            (0.0, 0.0, 0.0),
            (5.0, 5.625, 2.5),
            (10.0, 10.0, 5.0),
            (15.0, 5.0, 7.96875),
            (20.0, 0.0, 10.0),
            (25.0, 4.375, 5.46875),
            (30.0, 10.0, 0.0),
        ],
    )


def test_parameterization_must_be_canonical() -> None:
    with pytest.raises(ValueError, match="parameterization"):
        smooth_path(SOURCE, method="catmull_rom", parameterization="chordal")


def test_the_legacy_sample_pin_is_rejected_for_methods_it_cannot_reproduce() -> None:
    for method in ("bspline", "nurbs", "chaikin"):
        with pytest.raises(ValueError, match="legacy_samples_per_segment"):
            smooth_path(SOURCE, method=method, legacy_samples_per_segment=30)


def test_centripetal_parameterization_curbs_overshoot_on_uneven_waypoints() -> None:
    """A short stub next to a long leg -- the normal shape after auto-split.

    Uniform parameterization takes its tangent from the chord spanning both
    legs, so the short side receives a tangent far longer than its own segment
    and the curve bulges well outside the control polygon.
    """
    corner_x = 505.0
    waypoints = [
        (0.0, 0.0, 0.0),
        (500.0, 0.0, 0.0),
        (corner_x, 0.0, 0.0),
        (corner_x, 500.0, 0.0),
    ]
    uniform = smooth_path(
        waypoints, method="catmull_rom", parameterization="uniform", tension=0.0
    )
    centripetal = smooth_path(
        waypoints, method="catmull_rom", parameterization="centripetal", tension=0.0
    )
    uniform_overshoot = max(point[0] for point in uniform) - corner_x
    centripetal_overshoot = max(point[0] for point in centripetal) - corner_x

    assert uniform_overshoot > 25.0
    assert centripetal_overshoot < uniform_overshoot / 3.0


def test_higher_tension_gives_a_tighter_turn_not_a_smoother_one() -> None:
    """``tension`` scales tangents by ``1 - tension``: it is not smoothness."""
    corner = [(0.0, 0.0, 0.0), (200.0, 0.0, 0.0), (200.0, 200.0, 0.0)]
    slack = max_plan_curvature(smooth_path(corner, method="catmull_rom", tension=0.0))
    taut = max_plan_curvature(smooth_path(corner, method="catmull_rom", tension=0.8))
    assert taut > slack


def test_editor_style_bspline_golden_geometry() -> None:
    actual = smooth_path(
        SOURCE,
        method="bspline",
        smooth_z=True,
        resolution=10.0,
    )
    _assert_points(
        actual,
        [
            (0.0, 0.0, 0.0),
            (6.922371488673, 5.817129632221, 3.461185744337),
            (15.348485972465, 4.829387075981, 7.278705313106),
            (23.997483838663, 4.693373286357, 5.480599075567),
            (30.0, 10.0, 0.0),
        ],
    )


def test_chaikin_golden_geometry() -> None:
    actual = smooth_path(
        SOURCE,
        method="chaikin",
        smooth_z=True,
        resolution=10.0,
        chaikin_iterations=1,
    )
    _assert_points(
        actual,
        [
            (0.0, 0.0, 0.0),
            (5.664591071005, 5.664591071005, 2.832295535503),
            (12.602402179511, 7.397597820489, 6.301201089755),
            (18.616139124475, 2.5, 8.470965218881),
            (25.094320230459, 5.094320230459, 4.905679769541),
            (30.0, 10.0, 0.0),
        ],
    )


def test_nurbs_weight_pulls_curve_toward_authored_waypoint() -> None:
    points = [
        (0.0, 0.0, 0.0),
        (10.0, 20.0, 0.0),
        (20.0, 0.0, 0.0),
        (30.0, 0.0, 0.0),
    ]
    unweighted = smooth_path(points, method="nurbs", smooth_z=True, resolution=2.0)
    weighted = smooth_path(
        points,
        method="nurbs",
        smooth_z=True,
        resolution=2.0,
        weights=[1.0, 10.0, 1.0, 1.0],
    )

    assert max(point[1] for point in unweighted) == pytest.approx(15.927693168545886)
    assert max(point[1] for point in weighted) == pytest.approx(19.036708934209386)


@pytest.mark.parametrize("resolution", [0.5, 1.0, 5.0])
def test_nurbs_hard_anchor_survives_the_arc_length_resample(resolution) -> None:
    """An anchor a chord merely passes near is not anchored at all."""
    anchor = SOURCE[1]
    actual = smooth_path(
        SOURCE,
        method="nurbs",
        smooth_z=True,
        resolution=resolution,
        anchors=[False, True, False, False],
    )
    assert any(point == pytest.approx(anchor) for point in actual)
    assert actual[0] == SOURCE[0]
    assert actual[-1] == SOURCE[-1]
    assert max(_gaps(actual)) <= resolution * (1.0 + 1e-9)


# ---------------------------------------------------------------------------
# Altitude
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method", CANONICAL_SMOOTHING_METHODS)
def test_smooth_z_false_preserves_local_climb_level_descent_profile(method) -> None:
    profile = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 10.0),
        (20.0, 0.0, 10.0),
        (30.0, 0.0, 0.0),
    ]
    actual = smooth_path(profile, method=method, smooth_z=False, resolution=2.0)
    altitudes = [point[2] for point in actual]

    assert actual[0] == profile[0]
    assert actual[-1] == profile[-1]
    assert max(altitudes) >= 9.0
    assert any(0.0 < altitude < 10.0 for altitude in altitudes)
    assert sum(altitude >= 9.0 for altitude in altitudes) >= 2


def test_smooth_z_false_uses_three_dimensional_source_arc_length() -> None:
    profile = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 100.0),
        (101.0, 0.0, 100.0),
        (102.0, 0.0, 0.0),
    ]
    actual = smooth_path(
        profile,
        method="chaikin",
        smooth_z=False,
        chaikin_iterations=1,
    )

    # The long vertical source legs account for most source arc length. A
    # start/end-only altitude ramp would be all zero, while XY-only source
    # sampling would already be near cruise altitude at x = 10. Normalized
    # 3-D arc-length sampling instead preserves a gradual, symmetric climb.
    assert actual[1][2] == pytest.approx(9.238095231261, abs=1e-9)
    assert actual[-2][2] == pytest.approx(9.238095231261, abs=1e-9)
    assert max(point[2] for point in actual) == pytest.approx(100.0)


def test_smooth_z_holds_altitude_inside_the_authored_vertical_band() -> None:
    """Level-climb-level overshoots the ceiling when z runs through Hermite."""
    profile = [
        (0.0, 0.0, 100.0),
        (200.0, 0.0, 100.0),
        (400.0, 0.0, 200.0),
        (600.0, 0.0, 200.0),
        (800.0, 0.0, 200.0),
    ]
    unclamped = smooth_path(
        profile,
        method="catmull_rom",
        smooth_z=True,
        resolution=5.0,
        clamp_smoothed_altitude=False,
    )
    clamped = smooth_path(
        profile,
        method="catmull_rom",
        smooth_z=True,
        resolution=5.0,
        clamp_smoothed_altitude=True,
    )

    assert max(point[2] for point in unclamped) > 200.0
    assert min(point[2] for point in unclamped) < 100.0
    assert max(point[2] for point in clamped) == pytest.approx(200.0)
    assert min(point[2] for point in clamped) == pytest.approx(100.0)
    # The clamp only touches altitude: the plan-view curve is the same one,
    # re-spaced because clamping altitude changes 3-D arc length.
    plan_length = sum(
        math.dist(a[:2], b[:2]) for a, b in zip(clamped, clamped[1:])
    )
    unclamped_plan_length = sum(
        math.dist(a[:2], b[:2]) for a, b in zip(unclamped, unclamped[1:])
    )
    assert plan_length == pytest.approx(unclamped_plan_length, rel=1e-4)


@pytest.mark.parametrize(
    "bad_point",
    [
        (0.0, 1.0),
        (0.0, 1.0, 2.0, 3.0),
        (0.0, math.nan, 2.0),
        (0.0, math.inf, 2.0),
    ],
)
def test_input_must_be_finite_three_dimensional_geometry(bad_point) -> None:
    with pytest.raises(ValueError):
        smooth_path([(0.0, 0.0, 0.0), bad_point, (1.0, 1.0, 1.0)], method="chaikin")


# ---------------------------------------------------------------------------
# Quality reporting: warn, never reject
# ---------------------------------------------------------------------------


def test_max_plan_curvature_measures_a_known_circle() -> None:
    circle = [
        (100.0 * math.cos(t / 200.0), 100.0 * math.sin(t / 200.0), 0.0)
        for t in range(0, 400)
    ]
    assert max_plan_curvature(circle) == pytest.approx(1.0 / 100.0, rel=1e-3)


def test_interior_waypoint_deviation_matches_the_right_angle_bound() -> None:
    """A right-angle corner with equal legs L deviates by 0.236 * L."""
    leg = 500.0
    corner = [(0.0, 0.0, 0.0), (leg, 0.0, 0.0), (leg, leg, 0.0)]
    assert interior_waypoint_deviation(corner) == pytest.approx(
        leg * math.sqrt(2.0) / 6.0
    )


def test_approximating_methods_are_named_as_such() -> None:
    assert APPROXIMATING_METHODS == ("bspline", "chaikin")


def _fake_corridor(**overrides):
    corridor = types.SimpleNamespace(
        corridor_id="north_leg",
        path_points=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0)],
        raw_waypoints=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0)],
        speed_mps=20.0,
        geofencing_buffer=40.0,
    )
    for key, value in overrides.items():
        setattr(corridor, key, value)
    return corridor


def test_unflyable_curvature_warns_and_names_the_corridor(capsys) -> None:
    from loft.core.network import AirspaceNetwork

    # A 20 m radius circle at 20 m/s needs a 57 deg/s turn rate.
    tight = [
        (20.0 * math.cos(t / 40.0), 20.0 * math.sin(t / 40.0), 0.0)
        for t in range(0, 80)
    ]
    AirspaceNetwork._report_smoothing_quality(
        _fake_corridor(path_points=tight), method="catmull_rom"
    )
    captured = capsys.readouterr().out
    assert "Warning" in captured
    assert "north_leg" in captured
    assert "turn radius" in captured


def test_flyable_curvature_stays_quiet(capsys) -> None:
    from loft.core.network import AirspaceNetwork

    gentle = [
        (400.0 * math.cos(t / 400.0), 400.0 * math.sin(t / 400.0), 0.0)
        for t in range(0, 200)
    ]
    AirspaceNetwork._report_smoothing_quality(
        _fake_corridor(path_points=gentle), method="catmull_rom"
    )
    assert capsys.readouterr().out == ""


def test_approximating_deviation_beyond_the_geofence_warns(capsys) -> None:
    from loft.core.network import AirspaceNetwork

    corner = [(0.0, 0.0, 0.0), (500.0, 0.0, 0.0), (500.0, 500.0, 0.0)]
    AirspaceNetwork._report_smoothing_quality(
        _fake_corridor(raw_waypoints=corner, path_points=corner, speed_mps=1.0),
        method="bspline",
    )
    captured = capsys.readouterr().out
    assert "approximating" in captured
    assert "north_leg" in captured
    assert "geofencing_buffer" in captured


def test_interpolating_methods_never_report_a_deviation(capsys) -> None:
    from loft.core.network import AirspaceNetwork

    corner = [(0.0, 0.0, 0.0), (500.0, 0.0, 0.0), (500.0, 500.0, 0.0)]
    AirspaceNetwork._report_smoothing_quality(
        _fake_corridor(raw_waypoints=corner, path_points=corner, speed_mps=1.0),
        method="catmull_rom",
    )
    assert "approximating" not in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Network-level configuration
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["B-Spline", "BSPLine", " bspline "])
def test_network_smoothing_rejects_noncanonical_spellings(method) -> None:
    from loft.core.network import AirspaceNetwork

    with pytest.raises(ValueError, match="Unsupported network smoothing method"):
        AirspaceNetwork().apply_network_smoothing({"method": method})


@pytest.mark.parametrize(
    ("removed", "replacement"),
    [
        ("num_points", "resolution"),
        ("samples_per_segment", "resolution"),
        ("corridor_types", "way_types"),
    ],
)
def test_removed_smoothing_attributes_fail_loudly(removed, replacement) -> None:
    from loft.core.network import AirspaceNetwork

    with pytest.raises(ValueError, match="Removed <network_smoothing> attribute") as err:
        AirspaceNetwork().apply_network_smoothing(
            {"method": "catmull_rom", removed: "50"}
        )
    assert replacement in str(err.value)


def test_network_smoothing_rejects_noncanonical_parameterization() -> None:
    from loft.core.network import AirspaceNetwork

    with pytest.raises(ValueError, match="parameterization"):
        AirspaceNetwork().apply_network_smoothing(
            {"method": "catmull_rom", "parameterization": "chordal"}
        )


def test_additional_config_does_not_accept_historical_smoothing_section(monkeypatch) -> None:
    from loft.core.network import AirspaceNetwork

    network = AirspaceNetwork()
    called = []
    monkeypatch.setattr(network, "apply_network_smoothing", called.append)

    network.apply_additional_config(
        {"smoothing": {"enabled": True, "method": "catmull_rom"}}
    )

    assert called == []


# ---------------------------------------------------------------------------
# The Editor-parity smoothing options and the way_type filter
# ---------------------------------------------------------------------------

_TWO_CORRIDOR_OSM = """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.02" maxlon="-82.97"/>
  <node id="1" lat="42.000" lon="-83.000">
    <tag k="altitude" v="0"/><tag k="node_type" v="vertiport"/><tag k="node_id" v="VP"/>
  </node>
  <node id="2" lat="42.002" lon="-82.998"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="3" lat="42.006" lon="-82.994"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <node id="4" lat="42.010" lon="-82.994"><tag k="altitude" v="50"/><tag k="node_id" v="C"/></node>
  <node id="5" lat="42.014" lon="-82.990"><tag k="altitude" v="50"/><tag k="node_id" v="D"/></node>
  <node id="6" lat="42.018" lon="-82.980"><tag k="altitude" v="50"/><tag k="node_id" v="E"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/><nd ref="3"/>
    <tag k="way_type" v="vertiport_terminal"/><tag k="corridor_id" v="term"/>
  </way>
  <way id="11"><nd ref="3"/><nd ref="4"/><nd ref="5"/><nd ref="6"/>
    <tag k="way_type" v="corridor"/><tag k="corridor_id" v="main"/>
  </way>
</osm>"""

_SMOOTHING_BASE = {"enabled": "true", "method": "catmull_rom", "resolution": "25"}


def _smoothed_network(tmp_path, **options):
    from loft.core.network import AirspaceNetwork

    path = tmp_path / "network.osm"
    path.write_text(_TWO_CORRIDOR_OSM, encoding="utf-8")
    network, _, _ = AirspaceNetwork.load_osm(path)
    authored = {
        corridor.corridor_id: list(corridor.path_points)
        for corridor in network.corridors.values()
    }
    network.apply_additional_config(
        {"network_smoothing": {**_SMOOTHING_BASE, **options}}
    )
    return network, authored


def test_preserve_vertiport_interfaces_skips_terminal_ways(tmp_path) -> None:
    network, authored = _smoothed_network(tmp_path, preserve_vertiport_interfaces="true")

    # way_type=vertiport_terminal keeps its authored geometry ...
    assert network.corridors["term"].path_points == authored["term"]
    # ... while an ordinary corridor is still smoothed.
    assert network.corridors["main"].path_points != authored["main"]


def test_preserve_vertiport_interfaces_defaults_to_the_editor_value(tmp_path) -> None:
    # The Editor writes preserve_vertiport_interfaces=true by default
    # (tools/airspace_geometry.py `_should_smooth`), so an additional config
    # that omits the key must behave the same way in the simulator.
    network, authored = _smoothed_network(tmp_path)
    assert network.corridors["term"].path_points == authored["term"]


def test_preserve_vertiport_interfaces_off_smooths_terminal_ways(tmp_path) -> None:
    network, authored = _smoothed_network(tmp_path, preserve_vertiport_interfaces="false")
    assert network.corridors["term"].path_points != authored["term"]


def test_way_types_filter_selects_the_structural_class(tmp_path) -> None:
    """The filter is keyed on way_type; corridor_type decides no geometry."""
    network, authored = _smoothed_network(
        tmp_path,
        preserve_vertiport_interfaces="false",
        way_types="vertiport_terminal",
    )
    assert network.corridors["term"].path_points != authored["term"]
    assert network.corridors["main"].path_points == authored["main"]


def test_way_types_all_smooths_every_selected_corridor(tmp_path) -> None:
    network, authored = _smoothed_network(
        tmp_path,
        preserve_vertiport_interfaces="false",
        way_types="all",
    )
    assert network.corridors["term"].path_points != authored["term"]
    assert network.corridors["main"].path_points != authored["main"]


def test_blend_endpoint_tangents_uses_the_neighbouring_corridor(tmp_path) -> None:
    plain, _ = _smoothed_network(
        tmp_path,
        preserve_vertiport_interfaces="false",
        blend_endpoint_tangents="false",
    )
    blended, _ = _smoothed_network(
        tmp_path,
        preserve_vertiport_interfaces="false",
        blend_endpoint_tangents="true",
    )

    plain_main = plain.corridors["main"].path_points
    blended_main = blended.corridors["main"].path_points
    # Same spacing, different endpoint tangent at the shared node B.
    assert plain_main[1] != blended_main[1]
    # Endpoints stay pinned to the authored waypoints in both cases.
    assert plain_main[0] == blended_main[0]
    assert plain_main[-1] == blended_main[-1]


def test_blend_endpoint_tangents_defaults_to_off(tmp_path) -> None:
    default, _ = _smoothed_network(tmp_path, preserve_vertiport_interfaces="false")
    explicit_off, _ = _smoothed_network(
        tmp_path,
        preserve_vertiport_interfaces="false",
        blend_endpoint_tangents="false",
    )
    assert default.corridors["main"].path_points == explicit_off.corridors["main"].path_points


def test_network_smoothing_defaults_to_the_library_resolution(tmp_path) -> None:
    from loft.core.network import AirspaceNetwork

    path = tmp_path / "network.osm"
    path.write_text(_TWO_CORRIDOR_OSM, encoding="utf-8")
    network, _, _ = AirspaceNetwork.load_osm(path)
    network.apply_additional_config(
        {
            "network_smoothing": {
                "enabled": "true",
                "method": "catmull_rom",
                "preserve_vertiport_interfaces": "false",
            }
        }
    )
    points = network.corridors["main"].path_points
    assert max(_gaps(points)) <= DEFAULT_RESOLUTION * (1.0 + 1e-9)


def test_smooth_path_tangent_references_only_affect_catmull_rom() -> None:
    reference = (-100.0, -100.0, 0.0)
    plain = smooth_path(SOURCE, method="catmull_rom")
    blended = smooth_path(SOURCE, method="catmull_rom", start_tangent_reference=reference)
    assert plain[1] != blended[1]
    assert plain[0] == blended[0]

    for method in ("bspline", "nurbs", "chaikin"):
        assert smooth_path(SOURCE, method=method) == smooth_path(
            SOURCE, method=method, start_tangent_reference=reference
        )
