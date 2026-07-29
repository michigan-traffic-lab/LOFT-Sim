"""Network-loader robustness: auto-splitting, lenient tags, parallel corridors.

The loader canonicalizes recoverable authoring shortfalls at load time instead
of rejecting the network: unsplit interior topology boundaries are split
automatically, malformed cosmetic tags fall back to safe defaults with a
warning, and parallel corridors between the same node pair stay independent
routing edges.
"""

from __future__ import annotations

import pytest

from loft.config.operation_strategy import bind_operation_strategy
from loft.core.infrastructure import NodeType
from loft.core.network import AirspaceNetwork
from loft.core.osm_schema import is_legacy_raw_derived_semantic_id


def _load(tmp_path, text, name="network.osm"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return AirspaceNetwork.load_osm(path)


_CROSSING_OSM = """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="W"/></node>
  <node id="2" lat="42.001" lon="-82.995">
    <tag k="altitude" v="50"/><tag k="node_type" v="intersection"/><tag k="node_id" v="X"/>
  </node>
  <node id="3" lat="42.002" lon="-82.99"><tag k="altitude" v="50"/><tag k="node_id" v="E"/></node>
  <node id="4" lat="42.005" lon="-82.996"><tag k="altitude" v="50"/><tag k="node_id" v="N"/></node>
  <node id="5" lat="42.0005" lon="-82.994"><tag k="altitude" v="50"/><tag k="node_id" v="S"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/><nd ref="3"/>
    <tag k="corridor_type" v="access_corridor"/><tag k="corridor_id" v="ew"/>
    <tag k="nominal_speed" v="9"/>
  </way>
  <way id="11"><nd ref="4"/><nd ref="2"/><nd ref="5"/>
    <tag k="corridor_type" v="arterial_corridor"/><tag k="corridor_id" v="ns"/>
  </way>
  <relation id="20"><member type="way" ref="10"/>
    <tag k="type" v="route"/><tag k="route_id" v="R1"/>
  </relation>
</osm>"""


def test_auto_split_at_shared_interior_intersection_node(tmp_path, capsys):
    network, _, _ = _load(tmp_path, _CROSSING_OSM)

    # Both ways were split at the shared intersection node; the first
    # segment keeps the authored id, later segments get derived __sN ids.
    assert set(network.corridors) == {"ew", "ew__s2", "ns", "ns__s2"}
    out = capsys.readouterr().out
    assert "Auto-split corridor 'ew' at 1 interior boundary node(s)" in out
    assert "Auto-split corridor 'ns' at 1 interior boundary node(s)" in out

    # The split node is the end node of one segment and the start node of
    # the next, so intersection access control is active at the boundary.
    crossing = network.nodes["X"]
    assert crossing.node_type == NodeType.INTERSECTION
    assert crossing.requires_access_control()
    assert network.corridors["ew"].end_node is crossing
    assert network.corridors["ew__s2"].start_node is crossing
    assert network.corridors["ns"].end_node is crossing
    assert network.corridors["ns__s2"].start_node is crossing

    # Derived ids are canonical semantic ids, never raw-derived spellings.
    assert not is_legacy_raw_derived_semantic_id("ew__s2")

    # Segments inherit ALL parent way tags.
    assert network.corridors["ew"].speed_mps == pytest.approx(9.0)
    assert network.corridors["ew__s2"].speed_mps == pytest.approx(9.0)
    assert network.corridors["ns__s2"].corridor_type == "arterial_corridor"


def test_route_relation_expands_split_member_way_in_order(tmp_path):
    network, _, _ = _load(tmp_path, _CROSSING_OSM)

    route = network.routes["R1"]
    assert [corridor.corridor_id for corridor in route.corridors] == ["ew", "ew__s2"]
    # Still a consecutive head-to-tail chain across the split boundary.
    assert all(
        upstream.end_node is downstream.start_node
        for upstream, downstream in zip(route.corridors, route.corridors[1:])
    )
    assert route.start_node is network.nodes["W"]
    assert route.end_node is network.nodes["E"]


def test_derived_split_id_collision_keeps_incrementing_suffix(tmp_path):
    # A pre-existing authored id equal to the first derived candidate forces
    # the suffix counter to keep incrementing.
    text = _CROSSING_OSM.replace('<tag k="node_id" v="W"/>', '<tag k="node_id" v="ew__s2"/>')
    network, _, _ = _load(tmp_path, text)

    assert "ew__s3" in network.corridors
    assert network.nodes["ew__s2"].node_id == "ew__s2"
    assert set(network.corridors) == {"ew", "ew__s3", "ns", "ns__s2"}


def test_auto_split_at_interior_vertiport_derives_terminal_zones(tmp_path):
    network, _, _ = _load(
        tmp_path,
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="N1"/></node>
  <node id="2" lat="42.004" lon="-82.995">
    <tag k="altitude" v="0"/><tag k="node_type" v="vertiport"/><tag k="node_id" v="VP"/>
  </node>
  <node id="3" lat="42.008" lon="-82.99"><tag k="altitude" v="50"/><tag k="node_id" v="N3"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/><nd ref="3"/>
    <tag k="corridor_type" v="access_corridor"/><tag k="corridor_id" v="C"/>
  </way>
</osm>""",
    )

    assert set(network.corridors) == {"C", "C__s2"}
    vertiport = network.nodes["VP"]
    first, second = network.corridors["C"], network.corridors["C__s2"]
    assert first.end_node is vertiport
    assert second.start_node is vertiport

    # Terminal zones are derived at the new vertiport boundary.
    arrival = first.arrival_terminal_zone
    assert arrival is not None and arrival.node is vertiport
    assert arrival.end_dist == pytest.approx(first.length)
    departure = second.departure_terminal_zone
    assert departure is not None and departure.node is vertiport
    assert departure.start_dist == pytest.approx(0.0)


def test_class_defaults_matching_zero_elements_bind_without_error(tmp_path):
    network, _, _ = _load(
        tmp_path,
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="2" lat="42.005" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="access_corridor"/><tag k="corridor_id" v="C1"/>
  </way>
</osm>""",
    )

    # This network has no priority corridors: a shared strategy that binds
    # priority-class defaults is still fully legal and applies to nothing.
    summary = bind_operation_strategy(
        network,
        {"tactical": {"class_defaults": {"priority": {"min_headway_m": 120}}}},
    )

    assert summary["class_defaults"] == 0
    assert network.corridors["C1"].min_headway_m is None


def test_recoverable_tag_oddities_warn_but_load(tmp_path, capsys):
    network, _, _ = _load(
        tmp_path,
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83">
    <tag k="altitude" v="0"/><tag k="node_type" v="vertiport"/><tag k="node_id" v="VP"/>
    <tag k="pad_counts" v="lots"/>
  </node>
  <node id="2" lat="42.005" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="medical_corridor"/><tag k="corridor_id" v="C1"/>
    <tag k="resource_type" v="vertiport_interface"/>
  </way>
</osm>""",
    )

    out = capsys.readouterr().out
    assert "invalid pad_counts='lots'" in out
    assert network.nodes["VP"].pad_counts == 3  # built-in default

    assert "legacy corridor_type 'medical_corridor'" in out
    assert network.corridors["C1"].corridor_type == "priority"

    assert "resource_type 'vertiport_interface'; treated as 'corridor'" in out
    assert network.corridors["C1"].resource_type == "corridor"


def test_stray_unused_nodes_do_not_fail_the_load(tmp_path):
    network, _, _ = _load(
        tmp_path,
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="2" lat="42.005" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <node id="90" lat="42.006" lon="-82.994"/>
  <node id="91" lat="42.007" lon="-82.993"><tag k="node_type" v="merging_point"/></node>
  <node id="92" lat="42.008" lon="-82.992"><tag k="airspace" v="yes"/><tag k="altitude" v="10"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="access_corridor"/><tag k="corridor_id" v="C1"/>
  </way>
</osm>""",
    )

    # Unused nodes — even with a legacy node_type or without a node_id —
    # never reach the runtime network and never fail the load.
    assert set(network.nodes) == {"A", "B"}
    assert set(network.corridors) == {"C1"}


def test_parallel_corridors_are_independent_edges_and_route_by_weight(tmp_path):
    network, _, _ = _load(
        tmp_path,
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.1" maxlon="-82.9"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="2" lat="42.01" lon="-82.99"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <node id="3" lat="42.05" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="detour"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="access_corridor"/><tag k="corridor_id" v="short"/>
  </way>
  <way id="11"><nd ref="1"/><nd ref="3"/><nd ref="2"/>
    <tag k="corridor_type" v="access_corridor"/><tag k="corridor_id" v="long"/>
  </way>
</osm>""",
    )

    # Both parallel corridors survive loading as separate graph edges.
    assert set(network.corridors) == {"short", "long"}
    assert network.graph.number_of_edges("A", "B") == 2
    assert network.corridors["long"].length > network.corridors["short"].length

    # Routing picks the cheaper parallel corridor.
    path_nodes = network.find_path(network.nodes["A"], network.nodes["B"])
    assert [node.node_id for node in path_nodes] == ["A", "B"]
    corridors = network.nodes_to_corridors(path_nodes)
    assert [corridor.corridor_id for corridor in corridors] == ["short"]
