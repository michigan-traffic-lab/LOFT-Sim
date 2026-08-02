"""Serialize smoothed corridor geometry back into the network OSM document.

The web UI renders corridors from the OSM text served by ``/configs`` and is
deliberately variant-blind.  When network smoothing is enabled the drones fly
each corridor's smoothed ``path_points``, not the authored polylines, so the
webui serves the output of :func:`smoothed_network_osm` *as* the network
document: a densified variant of the authored file in which every smoothed
corridor way's ``<nd>`` chain is rebuilt from the exact points the simulation
flies.  With smoothing disabled it returns ``None`` and the authored file is
served unchanged.

The transform is surgical: authored nodes, tags, relations, and unsmoothed
ways are preserved, endpoints keep their original node ids (smoothing forces
corridor endpoints, so they are exact), and synthetic interior nodes carry
canonical ``node_id`` and ``altitude`` tags.  The output therefore remains a
schema-valid network file that reloads with the same corridor geometry —
which is exactly what the round-trip test asserts.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING

from loft.core.osm_schema import (
    AIRSPACE_WAY_GATE_TAGS,
    SEMANTIC_ID_TAGS,
    is_legacy_raw_derived_semantic_id,
)

if TYPE_CHECKING:
    from loft.core.network import AirspaceNetwork


def smoothed_network_osm(network: "AirspaceNetwork", raw_osm_text: str) -> str | None:
    """Return *raw_osm_text* rewritten with the network's smoothed geometry.

    Args:
        network: The loaded network whose corridors' ``path_points`` are
            authoritative — pass the live simulation's network object, never
            a re-load, so the served geometry cannot drift from the flown
            geometry.
        raw_osm_text: The exact OSM text *network* was loaded from.

    Returns:
        The rewritten OSM document, or ``None`` when no corridor's geometry
        differs from its authored polyline (smoothing disabled, or filtered
        to nothing) so callers can omit the smoothed variant entirely.

    Raises:
        ValueError: If the document and network disagree (a corridor chain
            cannot be tiled onto its way) or a synthetic node id would
            collide with an authored semantic id.
    """
    projection = getattr(network, "projection", None)
    if projection is None:
        return None
    if not any(_is_smoothed(corridor) for corridor in network.corridors.values()):
        return None

    root = ET.fromstring(raw_osm_text)
    corridors_by_start = _index_corridors_by_start_node(network)
    node_id_by_ref, original_nodes = _read_document_nodes(root)
    taken_ids = _collect_semantic_ids(root)

    synthetic_nodes: list[tuple[str, float, float, float]] = []
    changed = False

    for way_elem in root.findall("way"):
        way_tags = _tags(way_elem)
        if not any(gate_tag in way_tags for gate_tag in AIRSPACE_WAY_GATE_TAGS):
            continue

        refs = [str(nd.get("ref") or "") for nd in way_elem.findall("nd")]
        chain = tuple(node_id_by_ref.get(ref, "") for ref in refs)
        way_label = f"way corridor_id={way_tags.get('corridor_id')!r}"
        if "" in chain:
            raise ValueError(f"OSM {way_label} references a node with no node_id tag")

        segments = _tile_way_chain(chain, corridors_by_start)
        if segments is None:
            raise ValueError(
                f"OSM {way_label} does not tile onto the network's corridor chains; "
                "the document and the network object disagree"
            )
        if not any(_is_smoothed(corridor) for _, _, corridor in segments):
            continue

        new_refs: list[str] = []
        for start, end, corridor in segments:
            if _is_smoothed(corridor):
                slice_refs = [refs[start]]
                for index, (x, y, z) in enumerate(corridor.path_points[1:-1], start=1):
                    synthetic_id = f"{corridor.corridor_id}_sm{index}"
                    if synthetic_id in taken_ids or is_legacy_raw_derived_semantic_id(synthetic_id):
                        raise ValueError(
                            f"Synthetic node id {synthetic_id!r} collides with an "
                            "authored semantic id; rename the conflicting element"
                        )
                    taken_ids.add(synthetic_id)
                    synthetic_nodes.append((synthetic_id, x, y, z))
                    slice_refs.append(synthetic_id)
                slice_refs.append(refs[end])
            else:
                slice_refs = refs[start : end + 1]
            new_refs.extend(slice_refs if not new_refs else slice_refs[1:])

        _replace_nd_refs(way_elem, new_refs)
        changed = True

    if not changed:
        return None

    _append_synthetic_nodes(root, synthetic_nodes, projection)
    _ensure_bounds(root, original_nodes)
    ET.indent(root)
    return ET.tostring(root, encoding="unicode")


def _is_smoothed(corridor) -> bool:
    """A corridor is smoothed when its flown path left the authored polyline."""
    return list(corridor.path_points) != list(corridor.raw_waypoints)


def _index_corridors_by_start_node(network) -> dict[str, list[tuple[tuple[str, ...], object]]]:
    """Index corridors by start node id, longest node chain first.

    Only pure node chains participate: a corridor holding coordinate route
    points cannot have come from an OSM way, so it can never tile one.
    """
    index: dict[str, list[tuple[tuple[str, ...], object]]] = {}
    for corridor in network.corridors.values():
        if any(item.get("kind") != "node" for item in corridor.route_points):
            continue
        chain = tuple(str(item["node_id"]) for item in corridor.route_points)
        if len(chain) < 2:
            continue
        index.setdefault(chain[0], []).append((chain, corridor))
    for candidates in index.values():
        candidates.sort(key=lambda entry: len(entry[0]), reverse=True)
    return index


def _tile_way_chain(
    chain: tuple[str, ...],
    corridors_by_start: dict[str, list[tuple[tuple[str, ...], object]]],
    start: int = 0,
) -> list[tuple[int, int, object]] | None:
    """Partition a way's node-id chain into consecutive corridor segments.

    Adjacent segments share their boundary node (the loader splits ways in
    place), so each corridor covering ``chain[i..j]`` is followed by one
    starting at ``j``.  Backtracks on ambiguity; returns None if no tiling
    covers the whole chain.
    """
    if start == len(chain) - 1:
        return []
    for candidate_chain, corridor in corridors_by_start.get(chain[start], ()):
        end = start + len(candidate_chain) - 1
        if end >= len(chain) or chain[start : end + 1] != candidate_chain:
            continue
        rest = _tile_way_chain(chain, corridors_by_start, end)
        if rest is not None:
            return [(start, end, corridor), *rest]
    return None


def _read_document_nodes(root) -> tuple[dict[str, str], list[ET.Element]]:
    """Map raw node element ids to semantic node_id tags; keep the elements."""
    node_id_by_ref: dict[str, str] = {}
    original_nodes = root.findall("node")
    for node_elem in original_nodes:
        raw_id = str(node_elem.get("id") or "")
        node_id = _tags(node_elem).get("node_id", "")
        if raw_id and node_id:
            node_id_by_ref[raw_id] = node_id
    return node_id_by_ref, original_nodes


def _collect_semantic_ids(root) -> set[str]:
    """Every authored semantic id in the document, across all id kinds."""
    taken: set[str] = set()
    for tag_elem in root.iter("tag"):
        if str(tag_elem.get("k") or "") in SEMANTIC_ID_TAGS:
            value = str(tag_elem.get("v") or "").strip()
            if value:
                taken.add(value)
    return taken


def _tags(element) -> dict[str, str]:
    return {
        str(tag.get("k") or ""): str(tag.get("v") or "")
        for tag in element.findall("tag")
    }


def _replace_nd_refs(way_elem, refs: list[str]) -> None:
    """Swap a way's nd children for *refs*, keeping their position among tags."""
    children = list(way_elem)
    first_nd_index = next(
        index for index, child in enumerate(children) if child.tag == "nd"
    )
    for nd_elem in way_elem.findall("nd"):
        way_elem.remove(nd_elem)
    for offset, ref in enumerate(refs):
        way_elem.insert(first_nd_index + offset, ET.Element("nd", {"ref": ref}))


def _append_synthetic_nodes(root, synthetic_nodes, projection) -> None:
    """Insert synthetic nodes (inverse-projected to lat/lon) after the last node.

    ``str(float)`` prints the shortest representation that round-trips
    exactly, so a reload recovers bit-identical lat/lon inputs.
    """
    children = list(root)
    insert_at = max(
        (index for index, child in enumerate(children) if child.tag == "node"),
        default=len(children) - 1,
    ) + 1
    for offset, (synthetic_id, x, y, z) in enumerate(synthetic_nodes):
        lat = projection.min_lat + y / projection.m_per_deg_lat
        lon = projection.min_lon + x / projection.m_per_deg_lon
        node_elem = ET.Element("node", {"id": synthetic_id, "lat": str(lat), "lon": str(lon)})
        ET.SubElement(node_elem, "tag", {"k": "node_id", "v": synthetic_id})
        ET.SubElement(node_elem, "tag", {"k": "altitude", "v": str(z)})
        root.insert(insert_at + offset, node_elem)


def _ensure_bounds(root, original_nodes) -> None:
    """Pin the projection origin by writing explicit bounds when absent.

    Both the loader's and the telemetry codec's projections prefer the
    ``<bounds>`` element and fall back to the node extent.  Synthetic nodes
    can overshoot the authored extent (splines bulge outward at corners), so
    without explicit bounds a reload of the smoothed document would derive a
    shifted origin.  The written bounds reproduce the fallback the original
    document produced: the extent of its authored nodes.
    """
    if root.find("bounds") is not None:
        return
    lats = [float(node.get("lat", "0.0")) for node in original_nodes]
    lons = [float(node.get("lon", "0.0")) for node in original_nodes]
    if not lats or not lons:
        return
    root.insert(0, ET.Element("bounds", {
        "minlat": str(min(lats)),
        "minlon": str(min(lons)),
        "maxlat": str(max(lats)),
        "maxlon": str(max(lons)),
    }))
