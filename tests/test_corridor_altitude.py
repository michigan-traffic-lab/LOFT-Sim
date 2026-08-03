"""The runtime consumes explicit 3-D waypoint geometry without compatibility inference."""

from __future__ import annotations

from pathlib import Path

import pytest

from loft.core.infrastructure import AirspaceUnit, Corridor, Node, NodeType
from loft.core.network import AirspaceNetwork


def _corridor(*altitudes, corridor_type="access_corridor"):
    nodes = {
        f"n{i}": Node(
            f"n{i}",
            float(i) * 100.0,
            0.0,
            NodeType.VERTIPORT if i == 0 else NodeType.WAYPOINT,
            z=float(z),
        )
        for i, z in enumerate(altitudes)
    }
    return Corridor(
        "C1",
        nodes["n0"],
        nodes[f"n{len(nodes) - 1}"],
        route_points=[{"kind": "node", "node_id": key} for key in nodes],
        node_lookup=nodes,
        corridor_type=corridor_type,
    )


def _osm(
    *,
    waypoint_tag='<tag k="altitude" v="100"/>',
    way_extra="",
    corridor_type="access_corridor",
):
    return f"""<?xml version="1.0"?>
<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83">
    <tag k="node_type" v="vertiport"/><tag k="altitude" v="0"/>
    <tag k="node_id" v="N1"/>
  </node>
  <node id="2" lat="42.001" lon="-82.999">
    <tag k="node_type" v="waypoint"/>{waypoint_tag}<tag k="node_id" v="N2"/>
  </node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="{corridor_type}"/><tag k="corridor_id" v="C1"/>{way_extra}
  </way>
</osm>
"""


def _route_osm(*, relation_markup, second_way_refs=('2', '3')):
    second_nds = "".join(f'<nd ref="{ref}"/>' for ref in second_way_refs)
    return f"""<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="0"/><tag k="node_id" v="N1"/></node>
  <node id="2" lat="42.001" lon="-82.999"><tag k="altitude" v="50"/><tag k="node_id" v="N2"/></node>
  <node id="3" lat="42.002" lon="-82.998"><tag k="altitude" v="100"/><tag k="node_id" v="N3"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="access_corridor"/><tag k="corridor_id" v="C1"/>
  </way>
  <way id="11">{second_nds}
    <tag k="corridor_type" v="access_corridor"/><tag k="corridor_id" v="C2"/>
  </way>
  {relation_markup}
</osm>"""


def test_corridor_always_uses_authored_3d_waypoint_profile():
    corridor = _corridor(0, 30, 90)
    assert [point[2] for point in corridor.path_points] == [0.0, 30.0, 90.0]
    assert corridor.planned_flight_phase_at(10.0, 0.01) == "climb"


def test_corridor_convenience_constructor_uses_endpoint_xyz_without_lookup():
    start = Node("start", 1.0, 2.0, NodeType.WAYPOINT, z=3.0)
    end = Node("end", 4.0, 5.0, NodeType.WAYPOINT, z=6.0)

    corridor = Corridor("C-direct", start, end)

    assert corridor.path_points == [(1.0, 2.0, 3.0), (4.0, 5.0, 6.0)]


@pytest.mark.parametrize(
    "geometry",
    [
        {"waypoints": [(0.0, 0.0), (100.0, 0.0)]},
        {
            "route_points": [
                {"kind": "coord", "x": 0.0, "y": 0.0},
                {"kind": "coord", "x": 100.0, "y": 0.0, "z": 0.0},
            ]
        },
    ],
)
def test_corridor_rejects_two_dimensional_geometry(geometry):
    start = Node("start", 0.0, 0.0, NodeType.WAYPOINT, z=0.0)
    end = Node("end", 100.0, 0.0, NodeType.WAYPOINT, z=0.0)

    with pytest.raises(ValueError, match="three coordinates|explicit x, y, and z"):
        Corridor("C-2d", start, end, **geometry)


def test_corridor_rejects_authored_path_that_disagrees_with_endpoint_nodes():
    start = Node("start", 0.0, 0.0, NodeType.WAYPOINT, z=0.0)
    end = Node("end", 100.0, 0.0, NodeType.WAYPOINT, z=20.0)

    with pytest.raises(ValueError, match="path end point.*does not match"):
        Corridor(
            "C-mismatch",
            start,
            end,
            waypoints=[(0.0, 0.0, 0.0), (100.0, 0.0, 80.0)],
        )


def test_smoothing_rejects_endpoint_rewrite_and_preserves_existing_path(monkeypatch):
    import loft.core.infrastructure as infrastructure

    corridor = _corridor(0, 20, 40)
    original_path = list(corridor.path_points)
    monkeypatch.setattr(
        infrastructure,
        "smooth_path",
        lambda *args, **kwargs: [(10.0, 0.0, 0.0), (200.0, 0.0, 40.0)],
    )

    with pytest.raises(ValueError, match="path start point.*does not match"):
        corridor.apply_smoothing(method="bspline", node_lookup={
            f"n{i}": node
            for i, node in enumerate(
                [corridor.start_node, Node("n1", 100.0, 0.0, NodeType.WAYPOINT, z=20.0), corridor.end_node]
            )
        })

    assert corridor.path_points == original_path


def test_terminal_zone_is_derived_without_interface_corridor_type():
    corridor = _corridor(0, 100, corridor_type="access_corridor")
    network = AirspaceNetwork()
    network._register_node(corridor.start_node)
    network._register_node(corridor.end_node)
    network._register_corridor(corridor)
    network.compute_airspace_zones(
        intersection_radius_m=40.0,
        terminal_distance_m=25.0,
        terminal_time_s=0.0,
        clearance_altitude_m=10.0,
    )
    zone = corridor.departure_terminal_zone
    assert zone is not None
    assert zone.node is corridor.start_node
    assert 0.0 < zone.end_dist < corridor.length
    assert corridor.airspace_unit_at(0.0) == AirspaceUnit.VERTIPORT_TERMINAL
    assert corridor.airspace_unit_at(corridor.length) == AirspaceUnit.CORRIDOR


def test_explicit_interface_type_is_only_an_accepted_override_label():
    ordinary = _corridor(0, 100, corridor_type="access_corridor")
    override = _corridor(0, 100, corridor_type="vertiport_interface")
    for corridor in (ordinary, override):
        network = AirspaceNetwork()
        network._register_node(corridor.start_node)
        network._register_node(corridor.end_node)
        network._register_corridor(corridor)
        network.compute_airspace_zones(40.0, 25.0, 0.0, 10.0)
    assert ordinary.departure_terminal_zone.end_dist == pytest.approx(
        override.departure_terminal_zone.end_dist
    )


def test_loader_warns_and_ignores_legacy_geometry_flag(tmp_path, capsys):
    path = tmp_path / "legacy.osm"
    path.write_text(
        _osm(way_extra='<tag k="follow_path_altitude" v="true"/>'),
        encoding="utf-8",
    )

    network, _, _ = AirspaceNetwork.load_osm(path)

    out = capsys.readouterr().out
    assert "legacy geometry flag(s) ['follow_path_altitude'] are ignored" in out
    # The flag's value is never honored: the authored node waypoints already
    # define the geometry.
    assert [point[2] for point in network.corridors["C1"].path_points] == [0.0, 100.0]


def test_loader_warns_and_ignores_way_level_altitude_tag(tmp_path, capsys):
    path = tmp_path / "way_altitude.osm"
    path.write_text(
        _osm(way_extra='<tag k="altitude" v="80"/>'),
        encoding="utf-8",
    )

    network, _, _ = AirspaceNetwork.load_osm(path)

    out = capsys.readouterr().out
    assert "way-level altitude tag(s) ['altitude'] are ignored" in out
    assert "altitude lives on the way's nodes" in out
    assert [point[2] for point in network.corridors["C1"].path_points] == [0.0, 100.0]


def test_loader_rejects_missing_non_vertiport_altitude(tmp_path):
    path = tmp_path / "two_dimensional.osm"
    path.write_text(_osm(waypoint_tag='<tag k="name" v="missing"/>'), encoding="utf-8")
    with pytest.raises(ValueError, match="explicit 3-D waypoint"):
        AirspaceNetwork.load_osm(path)


def test_loader_rejects_missing_vertiport_altitude(tmp_path):
    path = tmp_path / "vertiport_without_altitude.osm"
    path.write_text(
        _osm().replace('<tag k="node_type" v="vertiport"/><tag k="altitude" v="0"/>',
                       '<tag k="node_type" v="vertiport"/>'),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="including vertiports"):
        AirspaceNetwork.load_osm(path)


def test_loader_rejects_non_osm_document_root(tmp_path):
    path = tmp_path / "wrong_root.osm"
    path.write_text(
        _osm().replace('<osm version="0.6">', '<network version="0.6">')
        .replace("</osm>", "</network>"),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="root must be <osm>"):
        AirspaceNetwork.load_osm(path)


@pytest.mark.parametrize(
    ("way_markup", "message"),
    [
        ('<nd ref="1"/><nd ref="404"/>', "references missing node"),
        ('<nd ref="1"/>', "at least two authored nd refs"),
        ('<nd ref="1"/><nd/>', "has no structural ref"),
    ],
)
def test_loader_rejects_incomplete_authored_corridor_ref_chain(
    tmp_path, way_markup, message
):
    path = tmp_path / "invalid_refs.osm"
    path.write_text(
        _osm().replace('<nd ref="1"/><nd ref="2"/>', way_markup),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=message):
        AirspaceNetwork.load_osm(path)


@pytest.mark.parametrize("coordinate", ["lat", "lon"])
def test_loader_rejects_missing_horizontal_coordinate_on_used_node(tmp_path, coordinate):
    path = tmp_path / f"missing_{coordinate}.osm"
    original = f' {coordinate}="42"' if coordinate == "lat" else f' {coordinate}="-83"'
    path.write_text(_osm().replace(original, "", 1), encoding="utf-8")

    with pytest.raises(ValueError, match=rf"has no {coordinate}"):
        AirspaceNetwork.load_osm(path)


@pytest.mark.parametrize("direction", ["forward", "reverse", "both"])
def test_loader_warns_and_ignores_retired_direction_tag(tmp_path, capsys, direction):
    """``direction`` is a retired way tag: warn-and-ignore, never reject.

    Its only legal value was ever ``forward`` — the travel direction IS the
    authored nd order — so the tag carries no information and was retired.
    Old files carrying it (with any value) still load.
    """
    path = tmp_path / "retired_direction.osm"
    path.write_text(
        _osm(way_extra=f'<tag k="direction" v="{direction}"/>'),
        encoding="utf-8",
    )

    network, _, _ = AirspaceNetwork.load_osm(path)

    out = capsys.readouterr().out
    assert "retired network tag(s) ['direction'] are ignored" in out
    corridor = next(iter(network.corridors.values()))
    assert not hasattr(corridor, "direction")


@pytest.mark.parametrize(
    ("legacy_tag", "alias", "canonical"),
    [
        ('<tag k="pad_counts" v="3"/>', "pad_counts", "pad_count"),
        ('<tag k="nominal_speed_mps" v="99"/>', "nominal_speed_mps", "nominal_speed"),
        ('<tag k="geofencing_buffer_m" v="40"/>', "geofencing_buffer_m", "geofencing_buffer"),
        ('<tag k="vehicle_class" v="all"/>', "vehicle_class", "vehicle_access"),
    ],
)
def test_loader_warns_and_ignores_legacy_static_tag_aliases(
    tmp_path, capsys, legacy_tag, alias, canonical
):
    path = tmp_path / "legacy_static_alias.osm"
    path.write_text(_osm(way_extra=legacy_tag), encoding="utf-8")

    network, _, _ = AirspaceNetwork.load_osm(path)

    out = capsys.readouterr().out
    assert "legacy static tag alias(es) are ignored" in out
    assert f"{alias} -> {canonical}" in out
    # The alias value is never honored: nominal_speed_mps=99 must not become
    # the corridor speed. Without a canonical nominal_speed the corridor speed
    # stays unset and the ONE fallback (the vehicle cruise speed) applies.
    assert network.corridors["C1"].speed_mps is None


@pytest.mark.parametrize(
    "hidden_element",
    [
        '<node id="99" lat="42.005" lon="-82.995"><tag k="min_headway" v="90"/></node>',
        '<way id="99"><tag k="follow_path_altitude" v="true"/></way>',
        '<relation id="99"><tag k="queue_gap" v="100"/></relation>',
        '<relation id="99"><tag k="legacy_endpoint_interface" v="true"/></relation>',
    ],
)
def test_loader_silently_ignores_legacy_tags_on_non_ingested_elements(
    tmp_path, capsys, hidden_element
):
    # The unused node, gate-tag-less way, and non-route relations are never
    # ingested, so whatever tags they carry produce NO output at all.
    path = tmp_path / "hidden_legacy_tag.osm"
    path.write_text(_osm().replace("</osm>", f"{hidden_element}</osm>"), encoding="utf-8")

    network, _, _ = AirspaceNetwork.load_osm(path)

    assert set(network.corridors) == {"C1"}
    assert "Warning" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("ingested_extra", "tag_list"),
    [
        ('<tag k="min_headway" v="90"/>', "['min_headway']"),
        (
            '<tag k="min_headway" v="90"/><tag k="queue_gap" v="5"/>',
            "['min_headway', 'queue_gap']",
        ),
    ],
)
def test_loader_warns_and_ignores_strategy_tags_on_ingested_corridor(
    tmp_path, capsys, ingested_extra, tag_list
):
    path = tmp_path / "strategy_tag_on_corridor.osm"
    path.write_text(_osm(way_extra=ingested_extra), encoding="utf-8")

    network, _, _ = AirspaceNetwork.load_osm(path)

    out = capsys.readouterr().out
    assert f"operation-strategy tag(s) {tag_list} are ignored" in out
    assert "operation_strategy.xml" in out
    # The values are ignored, never honored as element overrides.
    corridor = network.corridors["C1"]
    assert corridor.min_headway is None
    assert corridor.queue_gap is None


@pytest.mark.parametrize(
    ("relation_markup", "second_way_refs", "message"),
    [
        (
            '<relation id="20"><tag k="type" v="route"/>'
            '<tag k="route_id" v="R1"/></relation>',
            ("2", "3"),
            "has no corridor members",
        ),
        (
            '<relation id="20"><member type="way" ref="99"/>'
            '<tag k="type" v="route"/><tag k="route_id" v="R1"/></relation>',
            ("2", "3"),
            "missing or non-corridor",
        ),
        (
            '<relation id="20"><member type="node" ref="2"/>'
            '<tag k="type" v="route"/><tag k="route_id" v="R1"/></relation>',
            ("2", "3"),
            "must reference a corridor way",
        ),
        (
            '<relation id="20"><member type="way" ref="10"/>'
            '<member type="way" ref="11"/><tag k="type" v="route"/>'
            '<tag k="route_id" v="R1"/></relation>',
            ("1", "3"),
            "not a consecutive corridor chain",
        ),
    ],
)
def test_loader_rejects_invalid_route_relations(
    tmp_path, relation_markup, second_way_refs, message
):
    path = tmp_path / "invalid_route.osm"
    path.write_text(
        _route_osm(
            relation_markup=relation_markup,
            second_way_refs=second_way_refs,
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=message):
        AirspaceNetwork.load_osm(path)


def test_loader_requires_route_id_instead_of_deriving_it_from_osm(tmp_path):
    path = tmp_path / "missing_route_id.osm"
    relation = (
        '<relation id="20"><member type="way" ref="10"/>'
        '<tag k="type" v="route"/></relation>'
    )
    path.write_text(_route_osm(relation_markup=relation), encoding="utf-8")

    with pytest.raises(ValueError, match="missing required semantic route_id"):
        AirspaceNetwork.load_osm(path)


@pytest.mark.parametrize(
    ("network_text", "id_tag"),
    [
        (_osm().replace('<tag k="node_id" v="N2"/>', ""), "node_id"),
        (_osm().replace('<tag k="corridor_id" v="C1"/>', ""), "corridor_id"),
    ],
)
def test_loader_requires_domain_ids_for_used_network_elements(
    tmp_path, network_text, id_tag
):
    path = tmp_path / f"missing_{id_tag}.osm"
    path.write_text(network_text, encoding="utf-8")

    with pytest.raises(ValueError, match=rf"missing required semantic {id_tag}"):
        AirspaceNetwork.load_osm(path)


def test_loader_ignores_disconnected_airspace_node_without_node_id(tmp_path):
    # A node no corridor references is inert context: it must not fail
    # identity validation and never reaches the runtime network.
    path = tmp_path / "disconnected_airspace_node.osm"
    extra = (
        '<node id="99" lat="42.005" lon="-82.995">'
        '<tag k="airspace" v="yes"/><tag k="node_type" v="waypoint"/>'
        '<tag k="altitude" v="50"/></node>'
    )
    path.write_text(_osm().replace("</osm>", f"{extra}</osm>"), encoding="utf-8")

    network, _, _ = AirspaceNetwork.load_osm(path)

    assert set(network.nodes) == {"N1", "N2"}


@pytest.mark.parametrize(
    ("network_text", "id_tag", "legacy_value"),
    [
        (
            _osm().replace('node_id" v="N2', 'node_id" v="node:-26808'),
            "node_id",
            "node:-26808",
        ),
        (
            _osm().replace('corridor_id" v="C1', 'corridor_id" v="osm_way_-42_0'),
            "corridor_id",
            "osm_way_-42_0",
        ),
        (
            _route_osm(
                relation_markup=(
                    '<relation id="20"><member type="way" ref="10"/>'
                    '<tag k="type" v="route"/><tag k="route_id" v="route:20"/>'
                    "</relation>"
                )
            ),
            "route_id",
            "route:20",
        ),
    ],
)
def test_loader_rejects_raw_derived_domain_ids_without_echoing_them(
    tmp_path, network_text, id_tag, legacy_value
):
    path = tmp_path / f"raw_derived_{id_tag}.osm"
    path.write_text(network_text, encoding="utf-8")

    with pytest.raises(ValueError, match=rf"legacy raw-derived {id_tag}") as exc_info:
        AirspaceNetwork.load_osm(path)
    assert legacy_value not in str(exc_info.value)


def test_loader_enforces_one_global_domain_id_namespace(tmp_path):
    path = tmp_path / "duplicate_domain_id.osm"
    path.write_text(_osm().replace('node_id" v="N1', 'node_id" v="C1'), encoding="utf-8")

    with pytest.raises(ValueError, match="used more than once across network elements"):
        AirspaceNetwork.load_osm(path)


def test_loaded_route_exposes_only_semantic_route_and_corridor_ids(tmp_path):
    path = tmp_path / "route.osm"
    relation = (
        '<relation id="20"><member type="way" ref="10"/>'
        '<member type="way" ref="11"/><tag k="type" v="route"/>'
        '<tag k="route_id" v="R1"/></relation>'
    )
    path.write_text(_route_osm(relation_markup=relation), encoding="utf-8")

    network, _, _ = AirspaceNetwork.load_osm(path)

    route = network.routes["R1"]
    assert [corridor.corridor_id for corridor in route.corridors] == ["C1", "C2"]
    assert not hasattr(route, "way_ids")


@pytest.mark.parametrize(
    ("duplicate_markup", "message"),
    [
        # Node and way structural ids form the document-wide <nd ref> /
        # <member ref> resolution namespace: duplicates are broken structure
        # even when one of the colliding elements is never ingested.
        (
            '<node id="1" lat="42" lon="-83"><tag k="altitude" v="0"/></node>',
            "Duplicate OSM node structural id",
        ),
        (
            '<way id="10"><nd ref="1"/><nd ref="2"/></way>',
            "Duplicate OSM way structural id",
        ),
        # Relation structural ids are never a resolution target, so only
        # ingested route relations participate in the uniqueness check.
        (
            '<relation id="30"><tag k="type" v="route"/><tag k="route_id" v="RA"/>'
            '<member type="way" ref="10"/></relation>'
            '<relation id="30"><tag k="type" v="route"/><tag k="route_id" v="RB"/>'
            '<member type="way" ref="11"/></relation>',
            "Duplicate OSM relation structural id",
        ),
    ],
)
def test_loader_rejects_duplicate_raw_osm_ids(tmp_path, duplicate_markup, message):
    path = tmp_path / "duplicate_raw_id.osm"
    base = _route_osm(relation_markup='<relation id="20"/>')
    path.write_text(base.replace("</osm>", f"{duplicate_markup}</osm>"), encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        AirspaceNetwork.load_osm(path)


def test_loader_tolerates_duplicate_structural_ids_on_non_route_relations(tmp_path):
    # Two non-route relations (editor infrastructure groupings, for example)
    # sharing one structural id never reach the runtime and never fail the
    # load: relation ids resolve nothing.
    path = tmp_path / "duplicate_inert_relation_id.osm"
    base = _route_osm(relation_markup='<relation id="20"/>')
    path.write_text(base.replace("</osm>", '<relation id="20"/></osm>'), encoding="utf-8")

    network, _, _ = AirspaceNetwork.load_osm(path)

    assert set(network.corridors) == {"C1", "C2"}


def test_loader_auto_splits_unsplit_interior_vertiport_way(tmp_path):
    # A way whose interior node is a vertiport is auto-split at load time:
    # the vertiport becomes a segment boundary, exactly the canonical form
    # the editor's Enrich action would have produced.
    path = tmp_path / "interior_vertiport.osm"
    path.write_text(
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="N1"/></node>
  <node id="2" lat="42.001" lon="-82.999">
    <tag k="altitude" v="0"/><tag k="node_type" v="vertiport"/><tag k="node_id" v="VP"/>
  </node>
  <node id="3" lat="42.002" lon="-82.998"><tag k="altitude" v="50"/><tag k="node_id" v="N3"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/><nd ref="3"/>
    <tag k="corridor_type" v="access_corridor"/><tag k="corridor_id" v="C"/>
  </way>
</osm>""",
        encoding="utf-8",
    )

    network, _, _ = AirspaceNetwork.load_osm(path)

    assert set(network.corridors) == {"C", "C__s2"}
    assert network.corridors["C"].end_node is network.nodes["VP"]
    assert network.corridors["C__s2"].start_node is network.nodes["VP"]
    # The vertiport still cannot act as a transit node between the segments.
    assert network.find_path(network.nodes["N1"], network.nodes["N3"]) is None


def test_presplit_interior_vertiport_cannot_be_used_as_transit(tmp_path):
    # The pre-split (canonical) form of the fixture above: two independent
    # corridors meeting at the vertiport.  The vertiport must not act as a
    # transit node between them.
    path = tmp_path / "presplit_vertiport.osm"
    path.write_text(
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="N1"/></node>
  <node id="2" lat="42.001" lon="-82.999">
    <tag k="altitude" v="0"/><tag k="node_type" v="vertiport"/><tag k="node_id" v="VP"/>
  </node>
  <node id="3" lat="42.002" lon="-82.998"><tag k="altitude" v="50"/><tag k="node_id" v="N3"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="access_corridor"/><tag k="corridor_id" v="west_leg"/>
  </way>
  <way id="11"><nd ref="2"/><nd ref="3"/>
    <tag k="corridor_type" v="access_corridor"/><tag k="corridor_id" v="east_leg"/>
  </way>
</osm>""",
        encoding="utf-8",
    )

    network, _, _ = AirspaceNetwork.load_osm(path)

    assert set(network.corridors) == {"west_leg", "east_leg"}
    assert network.find_path(network.nodes["N1"], network.nodes["N3"]) is None


@pytest.mark.parametrize(
    ("markup", "rename_target"),
    [
        (
            # object_id on an INGESTED node (referenced by the corridor).
            "node",
            "node_id",
        ),
        (None, "corridor_id"),  # way markup handled via way_extra below
        (
            '<relation id="99"><member type="way" ref="10"/>'
            '<tag k="type" v="route"/><tag k="route_id" v="R9"/>'
            '<tag k="object_id" v="legacy"/></relation>',
            "route_id",
        ),
    ],
)
def test_loader_warns_and_ignores_legacy_object_id_on_ingested_elements(
    tmp_path, capsys, markup, rename_target
):
    path = tmp_path / "legacy_object_id.osm"
    if markup is None:
        text = _osm(way_extra='<tag k="object_id" v="legacy"/>')
    elif markup == "node":
        text = _osm(
            waypoint_tag='<tag k="altitude" v="100"/><tag k="object_id" v="legacy"/>'
        )
    else:
        text = _osm().replace("</osm>", f"{markup}</osm>")
    path.write_text(text, encoding="utf-8")

    network, _, _ = AirspaceNetwork.load_osm(path)

    out = capsys.readouterr().out
    assert "legacy object_id tag is ignored" in out
    assert f"the semantic {rename_target} is authoritative" in out
    # The semantic ids stay the authored ones; 'legacy' never becomes one.
    assert set(network.nodes) == {"N1", "N2"}
    assert set(network.corridors) == {"C1"}


def test_loader_silently_ignores_object_id_on_non_ingested_node(tmp_path, capsys):
    path = tmp_path / "inert_object_id.osm"
    extra = (
        '<node id="99" lat="42.005" lon="-82.995">'
        '<tag k="altitude" v="10"/><tag k="object_id" v="legacy"/></node>'
    )
    path.write_text(_osm().replace("</osm>", f"{extra}</osm>"), encoding="utf-8")

    network, _, _ = AirspaceNetwork.load_osm(path)

    assert set(network.nodes) == {"N1", "N2"}
    assert "Warning" not in capsys.readouterr().out


@pytest.mark.parametrize("altitude", ["100garbage", "NaN"])
def test_loader_rejects_invalid_explicit_altitude_tokens(tmp_path, altitude):
    path = tmp_path / "invalid_altitude.osm"
    path.write_text(
        _osm(waypoint_tag=f'<tag k="altitude" v="{altitude}"/>'),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="invalid altitude"):
        AirspaceNetwork.load_osm(path)


def test_loader_accepts_complete_altitude_unit(tmp_path):
    path = tmp_path / "feet_altitude.osm"
    path.write_text(_osm(waypoint_tag='<tag k="altitude" v="100 ft"/>'), encoding="utf-8")
    network, _, _ = AirspaceNetwork.load_osm(path)
    assert network.nodes["N2"].z == pytest.approx(30.48)


@pytest.mark.parametrize("speed", ["9mph", "-1", "NaN"])
def test_loader_warns_and_defaults_invalid_or_nonpositive_nominal_speed(
    tmp_path, capsys, speed
):
    from loft.config import settings

    path = tmp_path / "invalid_speed.osm"
    path.write_text(
        _osm(way_extra=f'<tag k="nominal_speed" v="{speed}"/>'),
        encoding="utf-8",
    )

    network, _, _ = AirspaceNetwork.load_osm(path)

    assert f"invalid nominal_speed='{speed}'" in capsys.readouterr().out
    # The malformed value degrades to the same default as an absent tag: the
    # corridor speed stays unset and the vehicle cruise speed applies.
    assert network.corridors["C1"].speed_mps is None


@pytest.mark.parametrize("buffer_value", ["-1", "NaN", "40garbage"])
def test_loader_warns_and_defaults_invalid_or_negative_geofencing_buffer(
    tmp_path, capsys, buffer_value
):
    from loft.config import settings

    path = tmp_path / "invalid_geofence.osm"
    path.write_text(
        _osm(way_extra=f'<tag k="geofencing_buffer" v="{buffer_value}"/>'),
        encoding="utf-8",
    )

    network, _, _ = AirspaceNetwork.load_osm(path)

    assert f"invalid geofencing_buffer='{buffer_value}'" in capsys.readouterr().out
    assert network.corridors["C1"].geofencing_buffer == pytest.approx(
        settings.active.separation.geofencing_buffer
    )


@pytest.mark.parametrize(
    ("tag_markup", "field"),
    [
        ('<tag k="pad_count" v="3.7"/>', "pad_count"),
        ('<tag k="pad_count" v="0"/>', "pad_count"),
        ('<tag k="smoothing_weight" v="-1"/>', "smoothing_weight"),
        ('<tag k="smoothing_weight" v="NaN"/>', "smoothing_weight"),
        ('<tag k="smoothing_anchor" v="yes"/>', "smoothing_anchor"),
    ],
)
def test_loader_warns_and_defaults_invalid_node_numeric_and_boolean_values(
    tmp_path, capsys, tag_markup, field
):
    # Malformed cosmetic/capacity node tags degrade to the built-in default
    # with a warning instead of failing the load.
    path = tmp_path / "invalid_node_value.osm"
    path.write_text(
        _osm(waypoint_tag='<tag k="altitude" v="100"/>' + tag_markup),
        encoding="utf-8",
    )

    network, _, _ = AirspaceNetwork.load_osm(path)

    assert f"invalid {field}" in capsys.readouterr().out
    node = network.nodes["N2"]
    assert node.smoothing_weight == 1.0
    assert node.smoothing_anchor is False
    assert node.pad_count == 0  # non-vertiport nodes normalize to 0 pads


@pytest.mark.parametrize(
    "node_type",
    ["merge", "merging_point", "diverge", "diverging", "junction", "Waypoint"],
)
def test_loader_rejects_legacy_or_unknown_node_type_values(tmp_path, node_type):
    path = tmp_path / "invalid_node_type.osm"
    path.write_text(
        _osm(
            waypoint_tag='<tag k="altitude" v="100"/>'
            f'<tag k="node_type" v="{node_type}"/>'
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unsupported node_type"):
        AirspaceNetwork.load_osm(path)


@pytest.mark.parametrize("corridor_type", ["priority_corridor", "medical_corridor"])
def test_loader_normalizes_legacy_corridor_type_values_with_warning(
    tmp_path, capsys, corridor_type
):
    path = tmp_path / "legacy_corridor_type.osm"
    path.write_text(_osm(corridor_type=corridor_type), encoding="utf-8")

    network, _, _ = AirspaceNetwork.load_osm(path)

    assert network.corridors["C1"].corridor_type == "priority"
    assert "legacy corridor_type" in capsys.readouterr().out


def test_loader_warns_and_ignores_retired_resource_type_on_corridor(tmp_path, capsys):
    # resource_type is a retired network tag: warn-and-ignore on load, and
    # the attribute it used to populate no longer exists on Corridor.
    path = tmp_path / "retired_resource_type.osm"
    path.write_text(
        _osm(way_extra='<tag k="resource_type" v="vertiport_interface"/>'),
        encoding="utf-8",
    )

    network, _, _ = AirspaceNetwork.load_osm(path)

    assert not hasattr(network.corridors["C1"], "resource_type")
    assert (
        "retired network tag(s) ['resource_type'] are ignored"
        in capsys.readouterr().out
    )


def test_old_generic_network_loader_is_removed():
    assert not hasattr(AirspaceNetwork, "load_from_file")
    assert not hasattr(AirspaceNetwork, "save_to_file")
    assert not hasattr(AirspaceNetwork, "auto_configure_access_control")
