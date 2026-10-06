"""Network-loader robustness: auto-splitting, lenient tags, parallel corridors.

The loader canonicalizes recoverable authoring shortfalls at load time instead
of rejecting the network: unsplit interior topology boundaries are split
automatically, malformed cosmetic tags fall back to safe defaults with a
warning, and parallel corridors between the same node pair stay independent
routing edges.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from loft.config.operation_strategy import bind_operation_strategy
from loft.core.infrastructure import NodeType
from loft.core.network import AirspaceNetwork
from loft.core.osm_schema import is_legacy_raw_derived_semantic_id
from loft.runtime.snapshots import build_node_snapshot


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
    <tag k="corridor_id" v="ew"/>
    <tag k="nominal_speed" v="9"/>
  </way>
  <way id="11"><nd ref="4"/><nd ref="2"/><nd ref="5"/>
    <tag k="corridor_id" v="ns"/>
  </way>
  <relation id="20"><member type="way" ref="10"/>
    <tag k="type" v="air_route"/><tag k="route_id" v="R1"/>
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
    <tag k="corridor_id" v="C"/>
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
    <tag k="corridor_id" v="C1"/>
  </way>
</osm>""",
    )

    # This network has no priority corridors: a shared strategy that binds
    # priority-class defaults is still fully legal and applies to nothing.
    summary = bind_operation_strategy(
        network,
        {"tactical": {"class_defaults": {"class": [{"name": "priority", "min_headway": 120}]}}},
    )

    assert summary["class_defaults"] == 0
    assert network.corridors["C1"].min_headway is None


def test_recoverable_tag_oddities_warn_but_load(tmp_path, capsys):
    network, _, _ = _load(
        tmp_path,
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83">
    <tag k="altitude" v="0"/><tag k="node_type" v="vertiport"/><tag k="node_id" v="VP"/>
    <tag k="pad_count" v="lots"/>
  </node>
  <node id="2" lat="42.005" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="medical_corridor"/><tag k="corridor_id" v="C1"/>
    <tag k="resource_type" v="vertiport_interface"/>
  </way>
</osm>""",
    )

    out = capsys.readouterr().out
    assert "invalid pad_count='lots'" in out
    assert network.nodes["VP"].pad_count == 1  # built-in default

    # corridor_type and resource_type are retired: warn-and-ignore in one
    # warning, and the attributes they used to populate no longer exist.
    assert (
        "retired network tag(s) ['corridor_type', 'resource_type'] are ignored"
        in out
    )
    assert not hasattr(network.corridors["C1"], "corridor_type")
    assert not hasattr(network.corridors["C1"], "resource_type")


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
    <tag k="corridor_id" v="C1"/>
  </way>
</osm>""",
    )

    # Unused nodes — even with a legacy node_type or without a node_id —
    # never reach the runtime network and never fail the load.
    assert set(network.nodes) == {"A", "B"}
    assert set(network.corridors) == {"C1"}


def test_standalone_cont_site_is_a_passive_network_node(tmp_path):
    network, _, _ = _load(
        tmp_path,
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="2" lat="42.005" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <node id="90" lat="42.003" lon="-82.997">
    <tag k="node_type" v="cont_site"/>
    <tag k="node_id" v="CLS"/>
    <tag k="altitude" v="0"/>
    <tag k="vehicle_access" v="all"/>
    <tag k="max_landing_rate_per_hour" v="10"/>
    <tag k="emergency_only" v="true"/>
  </node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_id" v="C1"/>
  </way>
</osm>""",
    )

    assert set(network.nodes) == {"A", "B", "CLS"}
    site = network.nodes["CLS"]
    assert site.node_type == NodeType.CONT_SITE
    assert site.pad_count == 0
    assert not site.requires_access_control()
    assert network.graph.degree[site.node_id] == 0
    assert network.find_path(network.nodes["A"], network.nodes["B"]) == [
        network.nodes["A"],
        network.nodes["B"],
    ]
    assert network.find_path(network.nodes["A"], site) is None
    assert set(network.corridors) == {"C1"}

    snapshot = build_node_snapshot(
        SimpleNamespace(network=network, time=0.0),
        site,
    )
    assert snapshot["node_type"] == "cont_site"
    assert snapshot["element_kind"] == "waypoint"  # passive; not a new ACI domain
    assert snapshot["incoming_corridor_ids"] == []
    assert snapshot["outgoing_corridor_ids"] == []
    assert "pad_capacity" not in snapshot


@pytest.mark.parametrize(
    ("site_tags", "error"),
    [
        (
            '<tag k="node_type" v="cont_site"/>'
            '<tag k="altitude" v="0"/>',
            "missing required semantic node_id",
        ),
        (
            '<tag k="node_type" v="cont_site"/>'
            '<tag k="node_id" v="CLS"/>',
            "explicit 3-D waypoint",
        ),
    ],
)
def test_standalone_cont_site_keeps_network_validation(
    tmp_path, site_tags, error
):
    with pytest.raises(ValueError, match=error):
        _load(
            tmp_path,
            f"""<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="2" lat="42.005" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <node id="90" lat="42.003" lon="-82.997">{site_tags}</node>
  <way id="10"><nd ref="1"/><nd ref="2"/><tag k="corridor_id" v="C1"/></way>
</osm>""",
        )


def test_a_missing_semantic_id_names_a_fix_that_exists(tmp_path):
    """The rejection must point at a repair the user can actually run.

    It used to say "run Editor Enrich", a LOFT-Edit step that no longer exists.
    LOFT-Edit reports this rejection as LOFT-V-H27 beside the LOFT-V-H01 finding
    whose Fix mints the missing ID.
    """
    with pytest.raises(ValueError) as rejected:
        _load(
            tmp_path,
            """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="2" lat="42.005" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/><tag k="way_type" v="corridor"/></way>
</osm>""",
        )
    message = str(rejected.value)
    assert "missing required semantic corridor_id" in message
    assert "Enrich" not in message
    assert "LOFT-V-H01" in message
    assert "scripts/migrate_legacy_network.py" in message


def test_standalone_cont_site_requires_structural_id(tmp_path):
    with pytest.raises(ValueError, match="has no structural id"):
        _load(
            tmp_path,
            """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="2" lat="42.005" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <node lat="42.003" lon="-82.997">
    <tag k="node_type" v="cont_site"/>
    <tag k="node_id" v="CLS"/><tag k="altitude" v="0"/>
  </node>
  <way id="10"><nd ref="1"/><nd ref="2"/><tag k="corridor_id" v="C1"/></way>
</osm>""",
        )


def test_corridor_may_reference_contingency_site_without_terminal_semantics(tmp_path):
    network, _, _ = _load(
        tmp_path,
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83">
    <tag k="node_type" v="cont_site"/>
    <tag k="node_id" v="CLS"/><tag k="altitude" v="0"/>
  </node>
  <node id="2" lat="42.005" lon="-82.995">
    <tag k="node_id" v="B"/><tag k="altitude" v="50"/>
  </node>
  <way id="10"><nd ref="1"/><nd ref="2"/><tag k="corridor_id" v="C1"/></way>
</osm>""",
    )

    site = network.nodes["CLS"]
    corridor = network.corridors["C1"]
    assert corridor.start_node is site
    assert network.graph.out_degree[site.node_id] == 1
    assert site.pad_count == 0
    assert not site.requires_access_control()
    assert corridor.departure_terminal_zone is None
    assert corridor.arrival_terminal_zone is None


_WAY_TYPE_OSM_TEMPLATE = """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83">
    <tag k="altitude" v="0"/><tag k="node_type" v="vertiport"/><tag k="node_id" v="VP"/>
  </node>
  <node id="2" lat="42.005" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    {way_tags}
  </way>
</osm>"""


def test_way_with_corridor_id_but_no_type_is_ingested_as_corridor(tmp_path, capsys):
    # The historical hazard: forgetting the type tag made the way silently
    # vanish. corridor_id alone opens the ingestion gate; the way_type
    # defaults to 'corridor' SILENTLY and no semantic label is invented.
    network, _, _ = _load(
        tmp_path,
        _WAY_TYPE_OSM_TEMPLATE.format(way_tags='<tag k="corridor_id" v="C1"/>'),
    )

    assert set(network.corridors) == {"C1"}
    corridor = network.corridors["C1"]
    assert corridor.way_type == "corridor"
    assert "Warning" not in capsys.readouterr().out


def test_way_type_vertiport_terminal_gets_terminal_zone_relabel(tmp_path):
    network, _, _ = _load(
        tmp_path,
        _WAY_TYPE_OSM_TEMPLATE.format(
            way_tags='<tag k="corridor_id" v="C1"/>'
            '<tag k="way_type" v="vertiport_terminal"/>'
        ),
    )

    corridor = network.corridors["C1"]
    assert corridor.way_type == "vertiport_terminal"
    zone = corridor.departure_terminal_zone
    assert zone is not None
    assert zone.source == "derived+explicit-corridor-override"


def test_unknown_way_type_warns_and_is_treated_as_corridor(tmp_path, capsys):
    network, _, _ = _load(
        tmp_path,
        _WAY_TYPE_OSM_TEMPLATE.format(
            way_tags='<tag k="corridor_id" v="C1"/><tag k="way_type" v="skyway"/>'
        ),
    )

    assert "unknown way_type 'skyway'; treated as 'corridor'" in capsys.readouterr().out
    assert network.corridors["C1"].way_type == "corridor"


def test_retired_corridor_type_neither_gates_nor_derives_anything(tmp_path, capsys):
    # corridor_type is retired. On an ingested way it is warn-and-ignore and
    # derives nothing: a way carrying corridor_type="vertiport_interface" is
    # an ordinary corridor. A way whose ONLY tag is corridor_type is not an
    # airspace way at all any more (the gate is way_type / corridor_id) --
    # such a file could never load anyway, because the loader has always
    # required corridor_id on every ingested way.
    network, _, _ = _load(
        tmp_path,
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83">
    <tag k="altitude" v="0"/><tag k="node_type" v="vertiport"/><tag k="node_id" v="VP"/>
  </node>
  <node id="2" lat="42.005" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <node id="3" lat="42.008" lon="-82.992"><tag k="altitude" v="50"/><tag k="node_id" v="C"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="vertiport_interface"/><tag k="corridor_id" v="iface"/>
  </way>
  <way id="11"><nd ref="2"/><nd ref="3"/>
    <tag k="corridor_type" v="only_a_label"/>
  </way>
</osm>""",
    )

    out = capsys.readouterr().out
    assert "retired network tag(s) ['corridor_type'] are ignored" in out
    iface = network.corridors["iface"]
    assert iface.way_type == "corridor"
    assert not hasattr(iface, "corridor_type")
    # The label-only way is silently ignored context, like any non-gate way.
    assert set(network.corridors) == {"iface"}
    # With no authored nominal_speed the corridor speed stays unset and the
    # ONE fallback (the vehicle cruise speed) applies downstream.
    assert iface.speed_mps is None


def test_priority_corridor_is_retired_warn_and_ignore(tmp_path, capsys):
    """priority_corridor is retired: corridors are uniform.

    An old file carrying the flag still loads — one warning, value ignored —
    and Corridor no longer has the attribute at all.
    """
    network, _, _ = _load(
        tmp_path,
        _WAY_TYPE_OSM_TEMPLATE.format(
            way_tags='<tag k="corridor_id" v="C1"/>'
            '<tag k="priority_corridor" v="true"/>'
        ),
    )
    out = capsys.readouterr().out
    assert "retired network tag(s) ['priority_corridor'] are ignored" in out
    corridor = network.corridors["C1"]
    assert not hasattr(corridor, "priority_corridor")
    assert not hasattr(corridor, "is_priority_corridor")


def test_way_without_any_gate_tag_is_silently_ignored(tmp_path, capsys):
    # A way with neither way_type nor corridor_id is inert
    # context (background geometry, editor infrastructure), like unused nodes.
    network, _, _ = _load(
        tmp_path,
        _WAY_TYPE_OSM_TEMPLATE.format(
            way_tags='<tag k="corridor_id" v="C1"/>'
        ).replace(
            "</osm>",
            '<node id="90" lat="42.006" lon="-82.994"/>'
            '<node id="91" lat="42.007" lon="-82.993"/>'
            '<way id="20"><nd ref="90"/><nd ref="91"/>'
            '<tag k="highway" v="footway"/><tag k="name" v="context"/></way></osm>',
        ),
    )

    assert set(network.corridors) == {"C1"}
    assert set(network.nodes) == {"VP", "B"}
    assert "Warning" not in capsys.readouterr().out


def test_infrastructure_node_may_reuse_an_ingested_semantic_id(tmp_path, capsys):
    # An editor infrastructure site (never referenced by an airspace way)
    # whose node_id collides with a vertiport's node_id is tolerated: only
    # ingested elements share the runtime identity namespace.
    network, _, _ = _load(
        tmp_path,
        _WAY_TYPE_OSM_TEMPLATE.format(
            way_tags='<tag k="corridor_id" v="C1"/>'
        ).replace(
            "</osm>",
            '<node id="80" lat="42.009" lon="-82.991">'
            '<tag k="object_type" v="infrastructure"/><tag k="node_id" v="VP"/>'
            '<tag k="site_model" v="radius_decay"/></node></osm>',
        ),
    )

    assert set(network.nodes) == {"VP", "B"}
    # The runtime vertiport is the airspace node, not the infrastructure site.
    assert network.nodes["VP"].pad_count >= 1
    assert "Warning" not in capsys.readouterr().out


def test_loop_route_relation_with_same_start_and_end_vertiport_loads(tmp_path):
    # A loop itinerary (depart and land at the SAME vertiport) is not a
    # multi-stop route: only interior stops are unsupported.
    network, _, _ = _load(
        tmp_path,
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83">
    <tag k="altitude" v="0"/><tag k="node_type" v="vertiport"/><tag k="node_id" v="VP"/>
  </node>
  <node id="2" lat="42.005" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="X"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_id" v="out"/>
  </way>
  <way id="11"><nd ref="2"/><nd ref="1"/>
    <tag k="corridor_id" v="back"/>
  </way>
  <relation id="20"><member type="way" ref="10"/><member type="way" ref="11"/>
    <tag k="type" v="air_route"/><tag k="route_id" v="loop"/>
  </relation>
</osm>""",
    )

    route = network.routes["loop"]
    assert route.start_node is network.nodes["VP"]
    assert route.end_node is network.nodes["VP"]
    assert [corridor.corridor_id for corridor in route.corridors] == ["out", "back"]


def test_parallel_corridors_are_independent_edges_and_route_by_weight(tmp_path):
    network, _, _ = _load(
        tmp_path,
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.1" maxlon="-82.9"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="2" lat="42.01" lon="-82.99"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <node id="3" lat="42.05" lon="-82.995"><tag k="altitude" v="50"/><tag k="node_id" v="detour"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_id" v="short"/>
  </way>
  <way id="11"><nd ref="1"/><nd ref="3"/><nd ref="2"/>
    <tag k="corridor_id" v="long"/>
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


def test_retired_public_route_relation_type_is_rejected(tmp_path):
    """``type=route`` is OSM's public relation type, and is not accepted.

    A UAM corridor sequence is not a real-world transport route, and OSM's
    ``type=route`` requires a ``route=<mode>`` subtag naming the mode. The
    loader therefore rejects the retired spelling outright -- no alias, no
    warn-and-ignore -- and the message names the replacement so the fix is
    obvious from the error alone.
    """
    document = """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.1" maxlon="-82.9"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="2" lat="42.01" lon="-82.99"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/><tag k="corridor_id" v="ab"/></way>
  <relation id="20"><member type="way" ref="10"/>
    <tag k="type" v="route"/><tag k="route_id" v="R1"/>
  </relation>
</osm>"""

    with pytest.raises(ValueError) as excinfo:
        _load(tmp_path, document)

    message = str(excinfo.value)
    assert "type=route" in message
    assert "type=air_route" in message


def test_air_route_relation_loads_as_a_route(tmp_path):
    """The canonical gate is the only spelling that ingests a relation."""
    document = """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.1" maxlon="-82.9"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="2" lat="42.01" lon="-82.99"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/><tag k="corridor_id" v="ab"/></way>
  <relation id="20"><member type="way" ref="10"/>
    <tag k="type" v="air_route"/><tag k="route_id" v="R1"/>
  </relation>
</osm>"""

    network, _, _ = _load(tmp_path, document)

    assert list(network.routes) == ["R1"]
    assert [c.corridor_id for c in network.routes["R1"].corridors] == ["ab"]


def test_a_foreign_relation_type_is_still_inert_context(tmp_path):
    """Only ``air_route`` is ingested; a genuine OSM relation is ignored.

    A study-area file traced over an OSM extract may hold a foreign relation:
    the loader ingests only ``air_route``, and everything else must stay silent
    context rather than becoming a route or an error. (An upstream extract's own
    ``type=route`` relations are a different matter: those are the community's
    and are only ever a ``background_osm_file``, never network input.)
    """
    document = """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.1" maxlon="-82.9"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="A"/></node>
  <node id="2" lat="42.01" lon="-82.99"><tag k="altitude" v="50"/><tag k="node_id" v="B"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/><tag k="corridor_id" v="ab"/></way>
  <relation id="20"><member type="way" ref="10"/>
    <tag k="type" v="multipolygon"/><tag k="landuse" v="grass"/>
  </relation>
</osm>"""

    network, _, _ = _load(tmp_path, document)

    assert network.routes == {}
