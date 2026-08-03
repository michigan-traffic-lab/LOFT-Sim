"""The simulation frame is a property of the network, not of the drawn map.

``<bounds>`` is a display extent: how much map to draw. An editor writes it
from whatever the user has panned to, and widening it is an editing action, not
a physical one. Anchoring the projection's ORIGIN to it made it physical --
every node moved in the simulation frame, and the wind and gust fields are
functions of absolute ``x`` and ``y``, so the whole fleet flew through a
different phase of the gust field. Measured on the case-study scenario,
translating only the origin (538 m east, 492 m north, every relative distance
identical) changed completed flights from 20 to 19 and energy by +8.0 %. The
``sample_demo_1`` fixture under ``tests/data`` is a real editor export that
carries a 59 x 75 km bounds box around a 2.6 x 2.1 km network, which is why it
is checked here alongside the two maintained scenarios.

The frame is now anchored to the network's own node extent. ``<bounds>`` keeps
its real job: it is projected into that frame and reported as the drawing
extent.

That fixes the display extent but not the shape of the problem: the NODE extent
floats too, so adding a node outside it still translates every other node. The
second half of this file pins the consequence away -- the environmental fields
are read at a geodetically anchored position, so editing the network cannot
change the weather at a node that did not move.
"""

from __future__ import annotations

import os
import re


import pytest

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..")
#: The two maintained scenarios plus the ``sample_demo_1`` editor-export
#: fixture, which is the only network in the tree with a wildly oversized
#: ``<bounds>`` box and therefore the one that would catch a regression.
SHIPPED_NETWORKS = [
    os.path.join(REPO_ROOT, relative, "network", "airspace_network_enriched.osm")
    for relative in (
        "example/scenarios/default",
        "example/scenarios/case_study",
        "tests/data/sample_demo_1",
    )
]

_BOUNDS_RE = re.compile(r"<bounds[^>]*/>")


def _with_bounds(source_path, destination_path, minlat, minlon, maxlat, maxlon):
    """A copy of *source_path* whose ``<bounds>`` is replaced."""
    with open(source_path, "r", encoding="utf-8") as handle:
        text = handle.read()
    replacement = (
        f'<bounds minlat="{minlat}" minlon="{minlon}" '
        f'maxlat="{maxlat}" maxlon="{maxlon}"/>'
    )
    patched, count = _BOUNDS_RE.subn(replacement, text, count=1)
    assert count == 1, f"{source_path} has no <bounds> element to replace"
    with open(destination_path, "w", encoding="utf-8") as handle:
        handle.write(patched)
    return destination_path


def _load(path):
    from loft.core.network import AirspaceNetwork

    network, _buildings, map_bounds = AirspaceNetwork.load_osm(path)
    return network, map_bounds


def test_widening_the_display_bounds_does_not_move_the_network(tmp_path):
    source = SHIPPED_NETWORKS[0]
    tight = _with_bounds(
        source, str(tmp_path / "tight.osm"),
        42.285421, -83.728467, 42.304099, -83.696252,
    )
    wide = _with_bounds(
        source, str(tmp_path / "wide.osm"),
        41.0, -85.0, 43.5, -82.0,
    )

    tight_network, tight_bounds = _load(tight)
    wide_network, wide_bounds = _load(wide)

    assert tight_network.nodes, "no nodes loaded"
    for node_id, node in tight_network.nodes.items():
        other = wide_network.nodes[node_id]
        assert (node.x, node.y) == pytest.approx((other.x, other.y), abs=1e-6), (
            f"node {node_id} moved from ({node.x:.3f}, {node.y:.3f}) to "
            f"({other.x:.3f}, {other.y:.3f}) purely by editing <bounds>"
        )

    # The bounds keep their real job: they are the drawing extent, they are
    # projected into the same frame, and a wider box really is wider.
    assert wide_bounds != tight_bounds
    assert (wide_bounds[1] - wide_bounds[0]) > (tight_bounds[1] - tight_bounds[0])
    assert (wide_bounds[3] - wide_bounds[2]) > (tight_bounds[3] - tight_bounds[2])
    # A display box larger than the network puts the network's origin inside
    # it, so the extent starts at a negative frame coordinate.
    assert wide_bounds[0] < 0.0 and wide_bounds[2] < 0.0


def test_display_bounds_do_not_change_the_reference_latitude(tmp_path):
    source = SHIPPED_NETWORKS[0]
    tight = _with_bounds(
        source, str(tmp_path / "ref_tight.osm"),
        42.285421, -83.728467, 42.304099, -83.696252,
    )
    skewed = _with_bounds(
        source, str(tmp_path / "ref_skewed.osm"),
        30.0, -83.728467, 42.304099, -83.696252,
    )
    tight_network, _ = _load(tight)
    skewed_network, _ = _load(skewed)
    assert tight_network.projection.m_per_deg_lon == pytest.approx(
        skewed_network.projection.m_per_deg_lon, rel=1e-12
    )


def test_a_network_without_bounds_still_projects(tmp_path):
    source = SHIPPED_NETWORKS[0]
    with open(source, "r", encoding="utf-8") as handle:
        text = handle.read()
    stripped, count = _BOUNDS_RE.subn("", text, count=1)
    assert count == 1
    path = str(tmp_path / "no_bounds.osm")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(stripped)

    without, bounds_without = _load(path)
    tight = _with_bounds(
        source, str(tmp_path / "exact.osm"),
        42.285421, -83.728467, 42.304099, -83.696252,
    )
    with_bounds, _ = _load(tight)
    for node_id, node in without.nodes.items():
        other = with_bounds.nodes[node_id]
        assert (node.x, node.y) == pytest.approx((other.x, other.y), abs=1e-6)
    # With no display extent authored, the network's own extent is the extent.
    assert bounds_without[0] == pytest.approx(0.0, abs=1e-9)
    assert bounds_without[2] == pytest.approx(0.0, abs=1e-9)


# ---------------------------------------------------------------------------
# The environment is a function of geography, not of the frame
# ---------------------------------------------------------------------------
#
# Anchoring the frame to the node extent fixes the <bounds> problem but leaves
# a second one of exactly the same shape. The node extent FLOATS: adding one
# node south or west of every existing node moves the origin and renumbers
# every other node's (x, y), even though no existing node moved. The wind and
# gust fields were functions of frame x and y, so adding that node changed the
# phase of the gust field every existing flight flew through -- editing the
# network changed the physics, for nodes that did not move.
#
# Every node's latitude and longitude are absolute, so the fields are read at a
# geodetically anchored position instead. Same field, same two lines of
# trigonometry, different reference point.

_NODE_RE = re.compile(r"(\s*)<node id=['\"](-?\d+)['\"][^>]*?/?>")


def _with_extra_node(source_path, destination_path, lat, lon):
    """A copy of *source_path* with one extra, unreferenced node at lat/lon.

    The node is not referenced by any way, so it changes nothing the runtime
    ingests -- except the node extent the projection is anchored to.
    """
    with open(source_path, "r", encoding="utf-8") as handle:
        text = handle.read()
    match = _NODE_RE.search(text)
    assert match is not None, f"{source_path} has no <node> to insert before"
    extra = (
        f'{match.group(1)}<node id="-999999001" lat="{lat}" lon="{lon}" '
        f'visible="true"/>'
    )
    patched = text[: match.start()] + extra + text[match.start():]
    with open(destination_path, "w", encoding="utf-8") as handle:
        handle.write(patched)
    return destination_path


def _sampled_wind(network, node):
    """The wind an existing node's position sees, through the shipped model."""
    from loft.environment import CorridorEnvironmentModel

    model = CorridorEnvironmentModel(projection=network.projection)
    sample = model.sample(node.x, node.y, node.z, 137.0)
    return (sample.wind_x, sample.wind_y, sample.wind_z)


def test_adding_a_node_outside_the_extent_does_not_change_the_wind(tmp_path):
    """Editing the network must not change the weather where nobody moved."""
    source = SHIPPED_NETWORKS[1]
    baseline_path = str(tmp_path / "baseline.osm")
    with open(source, "r", encoding="utf-8") as src, \
            open(baseline_path, "w", encoding="utf-8") as dst:
        dst.write(src.read())

    baseline, _ = _load(baseline_path)
    # South-west of every existing node, so BOTH origin_lat and origin_lon move.
    latlons = {
        node_id: baseline.projection.to_latlon(node.x, node.y)
        for node_id, node in baseline.nodes.items()
    }
    extended_path = _with_extra_node(
        source, str(tmp_path / "extended.osm"),
        min(lat for lat, _ in latlons.values()) - 0.01,
        min(lon for _, lon in latlons.values()) - 0.01,
    )
    extended, _ = _load(extended_path)

    # The frame really did move: that is the premise, not an accident.
    moved = [
        node_id for node_id, node in baseline.nodes.items()
        if abs(node.x - extended.nodes[node_id].x) > 100.0
        or abs(node.y - extended.nodes[node_id].y) > 100.0
    ]
    assert moved, (
        "this fixture no longer moves the frame, so it cannot prove the "
        "environment is independent of it"
    )

    checked = 0
    for node_id, node in baseline.nodes.items():
        other = extended.nodes[node_id]
        lat, lon = latlons[node_id]
        # The node's authored geodetic position is unchanged...
        assert extended.projection.to_latlon(other.x, other.y) == pytest.approx(
            (lat, lon), abs=1e-9
        )
        # ...therefore the same wind, even though (x, y) differs.
        before = _sampled_wind(baseline, node)
        after = _sampled_wind(extended, other)
        assert before == pytest.approx(after, abs=1e-9), (
            f"node {node_id} did not move (lat {lat}, lon {lon}) but its wind "
            f"changed from {before} to {after} because another node was added "
            f"outside the extent"
        )
        checked += 1
    assert checked > 10


def test_the_gust_field_still_varies_over_the_network(tmp_path):
    """Anchoring must not flatten the field into a constant."""
    network, _ = _load(SHIPPED_NETWORKS[1])
    winds = {
        _sampled_wind(network, node)[:2] for node in network.nodes.values()
    }
    assert len(winds) > 1, "the gust field no longer varies with position"


# ---------------------------------------------------------------------------
# Pattern-1 equivalence: the viewer and the simulator share one projection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", SHIPPED_NETWORKS, ids=lambda p: os.path.basename(
    os.path.dirname(os.path.dirname(p))
))
def test_telemetry_projection_matches_the_loaded_network(path):
    """A viewer whose projection disagrees draws every vehicle misplaced."""
    from loft.telemetry.protocol import projection_from_network

    network, _ = _load(path)
    payload = projection_from_network(network)
    assert payload is not None
    assert payload == network.projection.as_payload()

    # And the payload really does reproduce the simulator's coordinates:
    # re-project every authored lat/lon with the published constants.
    import xml.etree.ElementTree as ET

    checked = 0
    for element in ET.parse(path).getroot().findall("node"):
        lat = float(element.get("lat"))
        lon = float(element.get("lon"))
        x = (lon - payload["originLon"]) * payload["metersPerDegreeLon"]
        y = (lat - payload["originLat"]) * payload["metersPerDegreeLat"]
        assert (x, y) == pytest.approx(
            network.projection.to_xy(lat, lon), abs=1e-9
        )
        checked += 1
    assert checked > 5
