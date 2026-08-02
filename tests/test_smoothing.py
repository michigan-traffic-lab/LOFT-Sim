"""Regression tests for the canonical corridor smoothing API."""

from __future__ import annotations

import math

import pytest

from loft.core.smoothing import CANONICAL_SMOOTHING_METHODS, smooth_path


SOURCE = [
    (0.0, 0.0, 0.0),
    (10.0, 10.0, 5.0),
    (20.0, 0.0, 10.0),
    (30.0, 10.0, 0.0),
]


def _assert_points(actual, expected) -> None:
    assert len(actual) == len(expected)
    for actual_point, expected_point in zip(actual, expected):
        assert actual_point == pytest.approx(expected_point, abs=1e-12)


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


def test_catmull_rom_golden_geometry() -> None:
    actual = smooth_path(
        SOURCE,
        method="catmull_rom",
        smooth_z=True,
        samples_per_segment=3,
        tension=0.5,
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


def test_editor_style_bspline_golden_geometry() -> None:
    actual = smooth_path(
        SOURCE,
        method="bspline",
        smooth_z=True,
        num_points=8,
    )
    _assert_points(
        actual,
        [
            (0.0, 0.0, 0.0),
            (0.0, 0.0, 0.0),
            (1.6666666666666665, 1.6666666666666665, 0.8333333333333333),
            (10.0, 6.666666666666666, 5.0),
            (20.0, 3.333333333333333, 7.499999999999999),
            (28.333333333333332, 8.333333333333332, 1.6666666666666665),
            (30.0, 9.999999999999998, 0.0),
            (30.0, 10.0, 0.0),
        ],
    )


def test_chaikin_golden_geometry() -> None:
    actual = smooth_path(
        SOURCE,
        method="chaikin",
        smooth_z=True,
        chaikin_iterations=1,
    )
    _assert_points(
        actual,
        [
            (0.0, 0.0, 0.0),
            (2.5, 2.5, 1.25),
            (7.5, 7.5, 3.75),
            (12.5, 7.5, 6.25),
            (17.5, 2.5, 8.75),
            (22.5, 2.5, 7.5),
            (27.5, 7.5, 2.5),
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
    unweighted = smooth_path(
        points,
        method="nurbs",
        smooth_z=True,
        num_points=21,
    )
    weighted = smooth_path(
        points,
        method="nurbs",
        smooth_z=True,
        num_points=21,
        weights=[1.0, 10.0, 1.0, 1.0],
    )

    assert max(point[1] for point in unweighted) == pytest.approx(15.866666666666667)
    assert max(point[1] for point in weighted) == pytest.approx(19.34308116126298)


def test_nurbs_hard_anchor_is_present_on_output_path() -> None:
    anchor = SOURCE[1]
    actual = smooth_path(
        SOURCE,
        method="nurbs",
        smooth_z=True,
        num_points=20,
        anchors=[False, True, False, False],
    )
    assert any(point == pytest.approx(anchor) for point in actual)
    assert actual[0] == SOURCE[0]
    assert actual[-1] == SOURCE[-1]


@pytest.mark.parametrize(
    ("method", "options"),
    [
        ("catmull_rom", {"samples_per_segment": 4}),
        ("bspline", {"num_points": 12}),
        ("nurbs", {"num_points": 12}),
        ("chaikin", {"chaikin_iterations": 1}),
    ],
)
def test_smooth_z_false_preserves_local_climb_level_descent_profile(
    method, options
) -> None:
    profile = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 10.0),
        (20.0, 0.0, 10.0),
        (30.0, 0.0, 0.0),
    ]
    actual = smooth_path(
        profile,
        method=method,
        smooth_z=False,
        **options,
    )
    altitudes = [point[2] for point in actual]

    assert actual[0] == profile[0]
    assert actual[-1] == profile[-1]
    # Sampling density need not land exactly on the start/end of a level
    # segment (the Editor-style B-spline is the sparsest case here).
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
    # sampling would already be at z=25 for x=0.25. Normalized 3-D arc-length
    # sampling instead preserves a gradual climb and symmetric descent.
    assert actual[1][2] == pytest.approx(0.7352818636641392)
    assert actual[3][2] == pytest.approx(76.46931382107047)
    assert actual[-2][2] == pytest.approx(0.7352818636641274)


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


@pytest.mark.parametrize("method", ["B-Spline", "BSPLine", " bspline "])
def test_network_smoothing_rejects_noncanonical_spellings(method) -> None:
    from loft.core.network import AirspaceNetwork

    with pytest.raises(ValueError, match="Unsupported network smoothing method"):
        AirspaceNetwork().apply_network_smoothing({"method": method})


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
# The two Editor-parity smoothing options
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

_SMOOTHING_BASE = {"enabled": "true", "method": "catmull_rom", "samples_per_segment": 6}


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
    # Same sampling, different endpoint tangent at the shared node B.
    assert len(plain_main) == len(blended_main)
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
