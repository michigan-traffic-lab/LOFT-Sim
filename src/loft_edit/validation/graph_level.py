"""Graph-level validation: the editor-local reconstruction of the corridor graph.

Uses the same local segmentation logic as the soft diagnostics; the
authoritative loadability check is the simulator loader dry-run in
:mod:`loft_edit.validation.scenario`.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from loft_edit.osm import (
    compute_shared_corridor_refs,
    corridor_node_refs,
    is_corridor_way,
    node_type_index,
    tags_of,
    way_segments,
)
from loft_edit.validation.tag_level import _public_identity_maps, _public_identity_value


def node_display_ids(path: Path) -> dict[str, str]:
    tree = ET.parse(path)
    root = tree.getroot()
    return {
        raw_id: record["value"]
        for raw_id, record in _public_identity_maps(root)["node"].items()
    }


def graph_level_report(path: Path, additional_file: Path | None) -> dict:
    import networkx as nx

    tree = ET.parse(path)
    root = tree.getroot()
    identity_maps = _public_identity_maps(root)
    node_tags = {node.get("id", ""): tags_of(node) for node in root.findall("node") if node.get("id")}
    corridor_refs = corridor_node_refs(root)
    nt_index = node_type_index(root)
    shared_refs = compute_shared_corridor_refs(root)
    display_by_node_id = node_display_ids(path)

    def display_node(node_id: str) -> str:
        return display_by_node_id.get(str(node_id), str(node_id))

    # Seeded in DOCUMENT order, never by iterating the set: string hashing is
    # randomised per process, and the graph's node order becomes the order of
    # the vertiports list and both vertiport-pair lists in every text, --json
    # and HTML report, which then differed from run to run. A ref with no
    # <node> element (a dangling nd) follows, sorted.
    graph = nx.MultiDiGraph()
    for node_id in [node.get("id", "") for node in root.findall("node")]:
        if node_id in corridor_refs:
            graph.add_node(node_id)
    for node_id in sorted(corridor_refs - set(graph.nodes)):
        graph.add_node(node_id)

    loaded_corridors = 0
    for way in root.findall("way"):
        if not is_corridor_way(way):
            continue
        way_id = way.get("id", "")
        tags = tags_of(way)
        usable = [nd.get("ref", "") for nd in way.findall("nd") if nd.get("ref") in node_tags]
        groups = way_segments(usable, shared_refs, nt_index)
        split_count = sum(1 for group in groups if len(group) >= 2)
        for idx, group in enumerate(groups):
            if len(group) < 2:
                continue
            start = group[0]
            end = group[-1]
            corridor_id = tags.get("corridor_id") or _public_identity_value(
                identity_maps, "way", way_id
            )
            if split_count > 1:
                corridor_id = f"{corridor_id}_s{idx + 1}"
            # The travel direction IS the authored nd order; the retired
            # direction tag never changes the graph.
            edge_data = {"corridor_id": corridor_id, "way_id": way_id}
            graph.add_edge(start, end, **edge_data)
            loaded_corridors += 1

    loaded_node_type_counts = Counter(
        node_tags.get(node_id, {}).get("node_type", "waypoint") or "waypoint"
        for node_id in graph.nodes
    )
    vertiports = [
        node_id
        for node_id in graph.nodes
        if node_tags.get(str(node_id), {}).get("node_type") == "vertiport"
    ]
    routable_pairs = []
    unroutable_pairs = []
    for start in vertiports:
        for end in vertiports:
            if start == end:
                continue
            if nx.has_path(graph, start, end):
                routable_pairs.append([display_node(start), display_node(end)])
            else:
                unroutable_pairs.append([display_node(start), display_node(end)])

    undirected = graph.to_undirected()
    vertiport_ids = set(vertiports)
    nodes_reaching_vertiport: set = set()
    for component in nx.connected_components(undirected):
        if component & vertiport_ids:
            nodes_reaching_vertiport |= component
    isolated_corridors = []
    for u, _v, data in graph.edges(data=True):
        cid = data.get("corridor_id") or f"{u}->{_v}"
        if u not in nodes_reaching_vertiport:
            isolated_corridors.append(cid)

    return {
        "loaded_nodes": graph.number_of_nodes(),
        "loaded_corridors": loaded_corridors,
        "graph_edges": graph.number_of_edges(),
        "loaded_node_type_counts": dict(sorted(loaded_node_type_counts.items())),
        "vertiports": [display_node(node_id) for node_id in vertiports],
        "routable_vertiport_pairs": routable_pairs,
        "unroutable_vertiport_pairs": unroutable_pairs,
        "isolated_corridors": sorted(set(isolated_corridors)),
    }
