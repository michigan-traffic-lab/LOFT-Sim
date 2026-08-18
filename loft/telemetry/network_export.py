"""Prepare the network OSM document the web UI is served over ``/configs``.

The web UI renders corridors from the OSM text served by ``/configs`` and is
deliberately variant-blind.  When network smoothing is enabled the drones fly
each corridor's smoothed ``path_points``, not the authored polylines, so the
webui serves the output of :func:`smoothed_network_osm` *as* the network
document.  With smoothing disabled it returns ``None`` and the authored file
is served unchanged.

The UI also reads CNS sites from that same document, while the scenario
authors them in their own ``.osm`` layer (``input.infrastructure_file``);
:func:`merge_infrastructure_osm` appends the layer's site nodes so one
document carries both.

The transform edits the authored text rather than regenerating it.  For each
smoothed corridor, its authored node chain appears as one contiguous run of
``<nd>`` refs inside exactly one way — the way carrying its ``corridor_id``
(or, for a loader auto-split segment, its parent's) — and that run is spliced
with synthetic nodes sampled from the exact geometry the simulation flies.
Corridor endpoints are forced by the smoothing itself, so the run's first and
last refs survive verbatim.  Beyond the splices, the only changes are the
appended synthetic ``<node>`` elements and an explicit ``<bounds>`` element
when the document has none; every other node, tag, way, and relation passes
through untouched.  The output therefore remains a schema-valid network file
that reloads with the same corridor geometry — which is exactly what the
round-trip test asserts.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING

from loft.core.osm_schema import SEMANTIC_ID_TAGS, is_legacy_raw_derived_semantic_id

if TYPE_CHECKING:
    from loft.core.network import AirspaceNetwork

# The loader derives `{parent}__s{n}` corridor ids when it auto-splits a way at
# interior boundary nodes (AirspaceNetwork._derive_segment_corridor_ids), so
# stripping the suffix recovers the way's authored corridor_id.
_SPLIT_SEGMENT_SUFFIX = re.compile(r"__s\d+$")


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
        to nothing) so callers can serve the authored file unchanged.

    Raises:
        ValueError: If the document and network disagree (a smoothed
            corridor's node chain cannot be found in its way) or a synthetic
            node id would collide with an authored semantic id.
    """
    projection = getattr(network, "projection", None)
    if projection is None:
        return None
    smoothed = [c for c in network.corridors.values() if _is_smoothed(c)]
    if not smoothed:
        return None

    root = ET.fromstring(raw_osm_text)
    original_nodes = root.findall("node")
    ref_by_node_id = {
        _tags(node)["node_id"]: str(node.get("id"))
        for node in original_nodes
        if "node_id" in _tags(node)
    }
    way_by_corridor_id = {
        _tags(way)["corridor_id"]: way
        for way in root.findall("way")
        if "corridor_id" in _tags(way)
    }
    taken_ids = _semantic_ids(root)

    synthetic_nodes: list[tuple[str, float, float, float]] = []
    for corridor in smoothed:
        label = f"smoothed corridor {corridor.corridor_id!r}"
        if any(item.get("kind") != "node" for item in corridor.route_points):
            # Coordinate route points cannot have come from an OSM way, so
            # this corridor is not part of the document.
            continue

        chain = [str(item["node_id"]) for item in corridor.route_points]
        way_elem = way_by_corridor_id.get(corridor.corridor_id) or way_by_corridor_id.get(
            _SPLIT_SEGMENT_SUFFIX.sub("", corridor.corridor_id)
        )
        if way_elem is None or any(node_id not in ref_by_node_id for node_id in chain):
            raise ValueError(
                f"{label} is not present in the document; "
                "the document and the network object disagree"
            )

        densified = [ref_by_node_id[chain[0]]]
        for index, (x, y, z) in enumerate(corridor.path_points[1:-1], start=1):
            synthetic_id = f"{corridor.corridor_id}_sm{index}"
            if synthetic_id in taken_ids or is_legacy_raw_derived_semantic_id(synthetic_id):
                raise ValueError(
                    f"Synthetic node id {synthetic_id!r} collides with an "
                    "authored semantic id; rename the conflicting element"
                )
            taken_ids.add(synthetic_id)
            synthetic_nodes.append((synthetic_id, x, y, z))
            densified.append(synthetic_id)
        densified.append(ref_by_node_id[chain[-1]])

        _splice_way_refs(way_elem, [ref_by_node_id[nid] for nid in chain], densified, label)

    if not synthetic_nodes:
        return None

    _append_synthetic_nodes(root, synthetic_nodes, projection)
    _ensure_bounds(root, original_nodes)
    ET.indent(root)
    return ET.tostring(root, encoding="unicode")


def merge_infrastructure_osm(
    network_osm_text: str, infrastructure_osm_text: str | None
) -> str | None:
    """Return *network_osm_text* with the infrastructure layer's nodes appended.

    Only ``<node>`` elements are merged — the schema defines infrastructure as
    site nodes — and the layer's ``<bounds>`` is dropped so the network
    document's bounds keep pinning the projection origin.  The appended nodes
    keep their authored element ids: both layers come from one editor session,
    so their ids are disjoint, and the collision check below turns any
    violation of that assumption into an error rather than silent corruption.

    Args:
        network_osm_text: The network document to serve (authored or smoothed).
        infrastructure_osm_text: The infrastructure layer's text, or ``None``.

    Returns:
        The merged document, or ``None`` when there is nothing to merge (no
        layer text, or a layer with no nodes) so callers can serve the
        network document unchanged.

    Raises:
        ValueError: If an infrastructure node's element id already names a
            network node — OSM consumers key nodes by that id, so appending
            the duplicate would silently fuse two elements into one.
    """
    if not (infrastructure_osm_text or "").strip():
        return None
    infra_nodes = ET.fromstring(infrastructure_osm_text).findall("node")
    if not infra_nodes:
        return None

    root = ET.fromstring(network_osm_text)
    network_node_ids = {str(node.get("id")) for node in root.findall("node")}
    collisions = sorted(
        str(node.get("id"))
        for node in infra_nodes
        if str(node.get("id")) in network_node_ids
    )
    if collisions:
        raise ValueError(
            "infrastructure node id(s) already used by the network document: "
            + ", ".join(collisions)
        )

    insert_at = max(
        (index for index, child in enumerate(root) if child.tag == "node"),
        default=len(list(root)) - 1,
    ) + 1
    for offset, node in enumerate(infra_nodes):
        root.insert(insert_at + offset, node)
    ET.indent(root)
    return ET.tostring(root, encoding="unicode")


def _is_smoothed(corridor) -> bool:
    """A corridor is smoothed when its flown path left the authored polyline."""
    return list(corridor.path_points) != list(corridor.raw_waypoints)


def _tags(element) -> dict[str, str]:
    return {
        str(tag.get("k") or ""): str(tag.get("v") or "")
        for tag in element.findall("tag")
    }


def _semantic_ids(root) -> set[str]:
    """Every authored semantic id in the document, across all id kinds."""
    return {
        value
        for tag_elem in root.iter("tag")
        if str(tag_elem.get("k") or "") in SEMANTIC_ID_TAGS
        and (value := str(tag_elem.get("v") or "").strip())
    }


def _splice_way_refs(way_elem, authored: list[str], densified: list[str], label: str) -> None:
    """Replace the contiguous run *authored* in the way's nd refs with *densified*.

    The nd elements keep their position among the way's tag children.  Raises
    when the run is absent — the document then disagrees with the network.
    """
    nd_elems = way_elem.findall("nd")
    refs = [str(nd.get("ref") or "") for nd in nd_elems]
    start = next(
        (
            index
            for index in range(len(refs) - len(authored) + 1)
            if refs[index : index + len(authored)] == authored
        ),
        None,
    )
    if start is None:
        raise ValueError(
            f"{label}: authored node run not found in its way; "
            "the document and the network object disagree"
        )

    new_refs = [*refs[:start], *densified, *refs[start + len(authored):]]
    first_nd_index = list(way_elem).index(nd_elems[0])
    for nd_elem in nd_elems:
        way_elem.remove(nd_elem)
    for offset, ref in enumerate(new_refs):
        way_elem.insert(first_nd_index + offset, ET.Element("nd", {"ref": ref}))


def _append_synthetic_nodes(root, synthetic_nodes, projection) -> None:
    """Insert synthetic nodes (inverse-projected to lat/lon) after the last node.

    ``str(float)`` prints the shortest representation that round-trips
    exactly, so a reload recovers bit-identical lat/lon inputs.
    """
    insert_at = max(
        (index for index, child in enumerate(root) if child.tag == "node"),
        default=len(list(root)) - 1,
    ) + 1
    for offset, (synthetic_id, x, y, z) in enumerate(synthetic_nodes):
        lat, lon = projection.to_latlon(x, y)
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
