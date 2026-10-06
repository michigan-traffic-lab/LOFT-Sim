"""Round-trip parity for the smoothed-network OSM serializer.

The whole /configs smoothed-geometry feature rests on one guarantee: the
document produced by ``smoothed_network_osm`` reloads into corridors whose
``path_points`` equal the geometry the original (smoothed) network flies.
These tests assert exactly that, across auto-split ways, route relations,
unsmoothed ways, and documents with and without an authored ``<bounds>``.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from loft.core.network import AirspaceNetwork
from loft.telemetry.network_export import (
    filter_background_osm,
    merge_infrastructure_osm,
    smoothed_network_osm,
)


# Two-way route with a bend in every segment. Way "beta" carries an interior
# node (b_mid) shared with way "spur", so the loader auto-splits it into
# beta + beta__s2 and the serializer must tile the way across both segments.
# Way "gamma" has only two nodes: smoothing leaves it unchanged, so its
# authored nd refs must survive the transform verbatim.
_NETWORK_OSM = """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.02" maxlon="-82.97"/>
  <node id="1" lat="42.000" lon="-83.000"><tag k="altitude" v="50"/><tag k="node_type" v="vertiport"/><tag k="node_id" v="W"/></node>
  <node id="2" lat="42.002" lon="-82.997"><tag k="altitude" v="60"/><tag k="node_id" v="A1"/></node>
  <node id="3" lat="42.001" lon="-82.994"><tag k="altitude" v="70"/><tag k="node_id" v="A2"/></node>
  <node id="4" lat="42.003" lon="-82.991"><tag k="altitude" v="60"/><tag k="node_id" v="X"/></node>
  <node id="5" lat="42.005" lon="-82.989"><tag k="altitude" v="65"/><tag k="node_id" v="B1"/></node>
  <node id="6" lat="42.004" lon="-82.986"><tag k="altitude" v="60"/><tag k="node_id" v="B_MID"/></node>
  <node id="7" lat="42.006" lon="-82.983"><tag k="altitude" v="55"/><tag k="node_id" v="B2"/></node>
  <node id="8" lat="42.005" lon="-82.980"><tag k="altitude" v="50"/><tag k="node_type" v="vertiport"/><tag k="node_id" v="E"/></node>
  <node id="9" lat="42.008" lon="-82.985"><tag k="altitude" v="60"/><tag k="node_id" v="SPUR_END"/></node>
  <node id="10" lat="42.007" lon="-82.979"><tag k="altitude" v="55"/><tag k="node_id" v="G_END"/></node>
  <node id="11" lat="42.006" lon="-82.990">
    <tag k="altitude" v="0"/><tag k="node_type" v="cont_site"/>
    <tag k="node_id" v="CLS"/><tag k="vehicle_access" v="all"/>
    <tag k="max_landing_rate_per_hour" v="10"/>
  </node>
  <way id="20"><nd ref="1"/><nd ref="2"/><nd ref="3"/><nd ref="4"/>
    <tag k="corridor_id" v="alpha"/>
    <tag k="nominal_speed" v="9"/>
  </way>
  <way id="21"><nd ref="4"/><nd ref="5"/><nd ref="6"/><nd ref="7"/><nd ref="8"/>
    <tag k="corridor_id" v="beta"/>
    <tag k="nominal_speed" v="9"/>
  </way>
  <way id="22"><nd ref="6"/><nd ref="9"/>
    <tag k="corridor_id" v="spur"/>
    <tag k="nominal_speed" v="9"/>
  </way>
  <way id="23"><nd ref="8"/><nd ref="10"/>
    <tag k="corridor_id" v="gamma"/>
    <tag k="nominal_speed" v="9"/>
  </way>
  <relation id="30"><member type="way" ref="20"/><member type="way" ref="21"/>
    <tag k="type" v="air_route"/><tag k="route_id" v="R1"/>
  </relation>
</osm>"""

_NETWORK_OSM_NO_BOUNDS = "\n".join(
    line for line in _NETWORK_OSM.splitlines() if "<bounds" not in line
)


def _load(tmp_path, text, name="network.osm"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    network, _, _ = AirspaceNetwork.load_osm(path)
    return network


def _smoothed_network(tmp_path, text):
    network = _load(tmp_path, text)
    network.apply_network_smoothing({"method": "catmull_rom"})
    return network


@pytest.mark.parametrize("source_text", [_NETWORK_OSM, _NETWORK_OSM_NO_BOUNDS])
def test_smoothed_document_reloads_with_identical_geometry(tmp_path, source_text):
    network = _smoothed_network(tmp_path, source_text)

    smoothed_text = smoothed_network_osm(network, source_text)
    assert smoothed_text is not None
    reloaded = _load(tmp_path, smoothed_text, name="smoothed.osm")

    # Same corridors (auto-split ids included) and the same route chain.
    assert set(reloaded.corridors) == set(network.corridors)
    assert set(reloaded.routes) == set(network.routes)
    assert [c.corridor_id for c in reloaded.routes["R1"].corridors] == [
        c.corridor_id for c in network.routes["R1"].corridors
    ]

    # The reloaded polylines ARE the smoothed flight paths.
    for corridor_id, corridor in network.corridors.items():
        got = reloaded.corridors[corridor_id].path_points
        assert len(got) == len(corridor.path_points)
        for got_point, want_point in zip(got, corridor.path_points, strict=True):
            assert got_point == pytest.approx(want_point, abs=1e-6)


def test_unsmoothed_network_serializes_to_none(tmp_path):
    network = _load(tmp_path, _NETWORK_OSM)
    assert smoothed_network_osm(network, _NETWORK_OSM) is None


def test_network_carries_source_file_and_matching_projection(tmp_path):
    """The webui derives everything from the network object alone: the source
    document path for the raw text, and a codec projection equal to the
    loader's own (here, the fixture's authored bounds)."""
    from loft.telemetry.protocol import projection_from_network

    path = tmp_path / "network.osm"
    path.write_text(_NETWORK_OSM, encoding="utf-8")
    network, _, _ = AirspaceNetwork.load_osm(path)

    assert network.source_file == str(path)
    projection = projection_from_network(network)
    assert projection["originLat"] == 42.0
    assert projection["originLon"] == -83.0
    assert projection["metersPerDegreeLat"] == 111_320.0
    assert projection["metersPerDegreeLon"] == pytest.approx(111_320.0 * 0.7428, rel=1e-3)


def test_two_point_way_keeps_authored_refs(tmp_path):
    network = _smoothed_network(tmp_path, _NETWORK_OSM)

    smoothed_text = smoothed_network_osm(network, _NETWORK_OSM)
    root = ET.fromstring(smoothed_text)
    refs_by_corridor = {}
    for way in root.findall("way"):
        tags = {t.get("k"): t.get("v") for t in way.findall("tag")}
        refs_by_corridor[tags["corridor_id"]] = [nd.get("ref") for nd in way.findall("nd")]

    # gamma is a straight two-point way: smoothing cannot change it, so the
    # serializer must leave its authored refs alone.
    assert refs_by_corridor["gamma"] == ["8", "10"]
    # alpha was smoothed: original endpoints survive, interiors are synthetic.
    alpha_refs = refs_by_corridor["alpha"]
    assert alpha_refs[0] == "1"
    assert alpha_refs[-1] == "4"
    assert len(alpha_refs) > 4
    assert all(ref.startswith("alpha_sm") for ref in alpha_refs[1:-1])


def test_smoothing_preserves_standalone_contingency_site_and_tags(tmp_path):
    network = _smoothed_network(tmp_path, _NETWORK_OSM)

    smoothed_text = smoothed_network_osm(network, _NETWORK_OSM)
    root = ET.fromstring(smoothed_text)
    site = next(node for node in root.findall("node") if node.get("id") == "11")
    tags = {tag.get("k"): tag.get("v") for tag in site.findall("tag")}

    assert site.get("lat") == "42.006"
    assert site.get("lon") == "-82.990"
    assert tags == {
        "altitude": "0",
        "node_type": "cont_site",
        "node_id": "CLS",
        "vehicle_access": "all",
        "max_landing_rate_per_hour": "10",
    }
    assert network.graph.degree["CLS"] == 0


# CNS infrastructure layer for merge tests. Its bounds deliberately dwarf the
# network's: the merge must drop them, or a reload would derive a shifted
# projection origin. Element ids are disjoint from the network's, as one
# editor session authors both layers.
_INFRASTRUCTURE_OSM = """<osm version="0.6">
  <bounds minlat="41" minlon="-84" maxlat="43" maxlon="-82"/>
  <node id="-100" lat="42.001" lon="-82.995">
    <tag k="node_id" v="site_comm"/><tag k="node_type" v="comm_site"/>
    <tag k="coverage_radius" v="2600"/><tag k="transmit_power" v="33"/>
  </node>
  <node id="-101" lat="42.004" lon="-82.988">
    <tag k="node_id" v="site_nav"/><tag k="node_type" v="nav_site"/>
    <tag k="coverage_radius" v="3000"/>
  </node>
</osm>"""

_BOUNDS_ONLY_INFRASTRUCTURE_OSM = """<osm version="0.6">
  <bounds minlat="41" minlon="-84" maxlat="43" maxlon="-82"/>
</osm>"""


def test_merged_document_carries_site_nodes_and_keeps_network_bounds():
    merged = merge_infrastructure_osm(_NETWORK_OSM, _INFRASTRUCTURE_OSM)
    root = ET.fromstring(merged)

    sites = {
        tags["node_id"]: tags
        for node in root.findall("node")
        if (tags := {t.get("k"): t.get("v") for t in node.findall("tag")}).get("node_type")
        in {"comm_site", "nav_site", "surv_site"}
    }
    assert set(sites) == {"site_comm", "site_nav"}
    # Every authored device parameter rides along on the node.
    assert sites["site_comm"]["coverage_radius"] == "2600"
    assert sites["site_comm"]["transmit_power"] == "33"

    bounds = root.findall("bounds")
    assert len(bounds) == 1
    assert bounds[0].get("minlat") == "42"
    assert bounds[0].get("maxlon") == "-82.97"

    original = ET.fromstring(_NETWORK_OSM)
    assert len(root.findall("node")) == len(original.findall("node")) + 2
    assert len(root.findall("way")) == len(original.findall("way"))
    assert len(root.findall("relation")) == len(original.findall("relation"))


def test_merged_document_reloads_with_identical_network(tmp_path):
    network = _load(tmp_path, _NETWORK_OSM)
    merged = merge_infrastructure_osm(_NETWORK_OSM, _INFRASTRUCTURE_OSM)
    reloaded = _load(tmp_path, merged, name="merged.osm")

    assert set(reloaded.corridors) == set(network.corridors)
    assert set(reloaded.routes) == set(network.routes)
    # The dropped infrastructure bounds mean the projection origin is intact.
    assert reloaded.projection.to_latlon(0.0, 0.0) == network.projection.to_latlon(0.0, 0.0)


def test_merge_composes_with_the_smoothed_document(tmp_path):
    network = _smoothed_network(tmp_path, _NETWORK_OSM)
    smoothed_text = smoothed_network_osm(network, _NETWORK_OSM)

    merged = merge_infrastructure_osm(smoothed_text, _INFRASTRUCTURE_OSM)
    node_ids = {
        tags.get("node_id")
        for node in ET.fromstring(merged).findall("node")
        if (tags := {t.get("k"): t.get("v") for t in node.findall("tag")})
    }
    assert "site_comm" in node_ids and "site_nav" in node_ids
    assert any(str(node_id).startswith("alpha_sm") for node_id in node_ids)


def test_nothing_to_merge_returns_none():
    assert merge_infrastructure_osm(_NETWORK_OSM, None) is None
    assert merge_infrastructure_osm(_NETWORK_OSM, "") is None
    assert merge_infrastructure_osm(_NETWORK_OSM, _BOUNDS_ONLY_INFRASTRUCTURE_OSM) is None


def test_colliding_element_id_raises():
    colliding = _INFRASTRUCTURE_OSM.replace('id="-100"', 'id="1"')
    with pytest.raises(ValueError, match="already used"):
        merge_infrastructure_osm(_NETWORK_OSM, colliding)


def test_missing_bounds_are_pinned_to_the_authored_extent(tmp_path):
    network = _smoothed_network(tmp_path, _NETWORK_OSM_NO_BOUNDS)

    smoothed_text = smoothed_network_osm(network, _NETWORK_OSM_NO_BOUNDS)
    bounds = ET.fromstring(smoothed_text).find("bounds")
    assert bounds is not None
    # The written extent reproduces the original document's node extent, so a
    # reload derives the same projection origin even though synthetic nodes
    # may overshoot the authored bounding box.
    assert float(bounds.get("minlat")) == pytest.approx(42.000)
    assert float(bounds.get("minlon")) == pytest.approx(-83.000)
    assert float(bounds.get("maxlat")) == pytest.approx(42.008)
    assert float(bounds.get("maxlon")) == pytest.approx(-82.979)


# Background map fixture around the _NETWORK_OSM extent (lat 42.000-42.008,
# lon -83.000..-82.979; the 1 km crop padding reaches roughly 0.009 deg lat
# and 0.012 deg lon beyond it). Way 201 (highway) and tree 107 sit inside the
# box; way 204 (building) straddles it with node 111 outside; way 202
# (highway) lies far north of it; way 203 (railway) is inside the box but is
# not an element class the UI renders; node 109 is referenced by nothing.
_BACKGROUND_OSM = """<osm version="0.6">
  <bounds minlat="41" minlon="-84" maxlat="43" maxlon="-82"/>
  <node id="101" lat="42.003" lon="-82.992"/>
  <node id="102" lat="42.004" lon="-82.990"/>
  <node id="103" lat="42.200" lon="-82.992"/>
  <node id="104" lat="42.210" lon="-82.990"/>
  <node id="105" lat="42.002" lon="-82.993"/>
  <node id="106" lat="42.003" lon="-82.991"/>
  <node id="107" lat="42.005" lon="-82.989"><tag k="natural" v="tree"/></node>
  <node id="108" lat="42.300" lon="-82.989"><tag k="natural" v="tree"/></node>
  <node id="109" lat="42.004" lon="-82.988"/>
  <node id="110" lat="42.004" lon="-82.995"/>
  <node id="111" lat="42.200" lon="-82.995"/>
  <way id="201"><nd ref="101"/><nd ref="102"/><tag k="highway" v="residential"/></way>
  <way id="202"><nd ref="103"/><nd ref="104"/><tag k="highway" v="primary"/></way>
  <way id="203"><nd ref="105"/><nd ref="106"/><tag k="railway" v="rail"/></way>
  <way id="204"><nd ref="110"/><nd ref="111"/><tag k="building" v="yes"/></way>
  <relation id="301"><member type="way" ref="201" role=""/><tag k="type" v="multipolygon"/></relation>
</osm>"""


def test_background_filter_keeps_only_rendered_elements_near_the_network():
    filtered = filter_background_osm(_BACKGROUND_OSM, _NETWORK_OSM)
    root = ET.fromstring(filtered)

    assert {way.get("id") for way in root.findall("way")} == {"201", "204"}
    # The straddling building keeps its outside node 111: ways are kept whole.
    assert {node.get("id") for node in root.findall("node")} == {
        "101", "102", "107", "110", "111",
    }
    assert root.findall("relation") == []

    bounds = root.find("bounds")
    assert bounds is not None
    assert bounds.get("minlat") == "41" and bounds.get("maxlon") == "-82"


def test_background_filter_returns_none_when_nothing_would_be_dropped():
    already_minimal = """<osm version="0.6">
  <node id="101" lat="42.003" lon="-82.992"/>
  <node id="102" lat="42.004" lon="-82.990"/>
  <way id="201"><nd ref="101"/><nd ref="102"/><tag k="highway" v="residential"/></way>
</osm>"""
    assert filter_background_osm(already_minimal, _NETWORK_OSM) is None


def test_background_filter_without_crop_box_or_background_returns_none():
    assert filter_background_osm(_BACKGROUND_OSM, '<osm version="0.6"></osm>') is None
    assert filter_background_osm("", _NETWORK_OSM) is None


# ---------------------------------------------------------------------------
# The way lookup tests Elements with ``is None``, never by truth value
# ---------------------------------------------------------------------------


def test_way_lookup_keeps_a_childless_way_for_the_exact_corridor_id():
    """An Element with no children is falsy, so ``exact or parent`` would skip it."""
    from loft.telemetry.network_export import _way_for_corridor

    childless = ET.Element("way", {"id": "1"})
    parent = ET.Element("way", {"id": "2"})
    ET.SubElement(parent, "nd", {"ref": "9"})
    ways = {"beta__s2": childless, "beta": parent}

    assert len(childless) == 0
    assert _way_for_corridor(ways, "beta__s2") is childless
    # A derived segment id with no way of its own falls back to its parent's way.
    assert _way_for_corridor(ways, "beta__s3") is parent
    assert _way_for_corridor(ways, "alpha") is None


def test_smoothed_export_tests_no_element_truth_value(tmp_path):
    """The auto-split lookup used to warn "Testing an element's truth value"."""
    import warnings

    network = _smoothed_network(tmp_path, _NETWORK_OSM)
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        assert smoothed_network_osm(network, _NETWORK_OSM) is not None
