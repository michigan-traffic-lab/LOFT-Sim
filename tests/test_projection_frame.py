"""The simulation frame is a property of the network, not of the drawn map.

``<bounds>`` is a display extent: how much map to draw. An editor writes it
from whatever the user has panned to, and widening it is an editing action, not
a physical one. Anchoring the projection's ORIGIN to it made it physical --
every node moved in the simulation frame, and the wind and gust fields are
functions of absolute ``x`` and ``y``, so the whole fleet flew through a
different phase of the gust field. Measured on the frozen paper scenario,
translating only the origin (538 m east, 492 m north, every relative distance
identical) changed completed flights from 20 to 19 and energy by +8.0 %. The
``sample_demo_1`` fixture under ``tests/data`` is a real editor export that
carries a 59 x 75 km bounds box around a 2.6 x 2.1 km network, which is why it
is checked here alongside the two maintained scenarios.

The frame is now anchored to the network's own node extent. ``<bounds>`` keeps
its real job: it is projected into that frame and reported as the drawing
extent.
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
        "example/scenarios/paper_case_study",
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
