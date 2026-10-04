"""Shared OSM helpers for LOFT-Edit.

The editor mirrors the simulator's way ingestion gate: an OSM way belongs to
the airspace network iff it carries ANY of the gate tags (`way_type` /
`corridor_id`), and a node is a LOFT node only when it is referenced by such
a way. Validation, smoothing preview export, and route helpers share this
contract so their results stay consistent.

:func:`tags_of` is THE tag reader. It used to exist four times across the
tools, with two spellings; every module reads tags through this one.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from loft_edit.contract import (
    AIRSPACE_WAY_GATE_TAGS,
    CANONICAL_NODE_TYPES,
    CANONICAL_WAY_TYPES,
)


#: Canonical node/way vocabulary comes from the simulator package so the
#: editor can never drift from what the loader accepts.
NODE_TYPES = CANONICAL_NODE_TYPES
WAY_TYPES = CANONICAL_WAY_TYPES


def tags_of(elem: ET.Element) -> dict[str, str]:
    """The ``k -> v`` mapping of an OSM element's ``<tag>`` children."""
    return {
        str(tag.get("k")): str(tag.get("v") or "")
        for tag in elem.findall("tag")
        if tag.get("k")
    }


def set_tag(elem: ET.Element, key: str, value: str, *, overwrite: bool = False) -> bool:
    value = str(value)
    for tag in elem.findall("tag"):
        if tag.get("k") == key:
            if overwrite and tag.get("v") != value:
                tag.set("v", value)
                return True
            return False
    new = ET.SubElement(elem, "tag")
    new.set("k", key)
    new.set("v", value)
    return True


def load_osm(path: Path) -> ET.ElementTree:
    return ET.parse(path)


def is_corridor_way(elem: ET.Element) -> bool:
    """Match the simulator's ingestion gate: an OSM way belongs to the
    airspace network iff it carries ANY of the gate tags
    (`way_type` / `corridor_id`)."""
    tags = tags_of(elem)
    return any(key in tags for key in AIRSPACE_WAY_GATE_TAGS)


def resolve_way_type(tags: dict[str, str]) -> str:
    """Mirror the simulator's canonical `way_type` resolution.

    - explicit canonical ``way_type``: taken as authored
    - unknown ``way_type`` value: treated as ``corridor`` (loader warns once)
    - absent ``way_type``: ``corridor``

    The structural class is never derived from any other tag; a way the
    editor emits without ``way_type`` would silently become a plain corridor,
    so every writer here authors it explicitly.
    """
    raw = str(tags.get("way_type") or "").strip()
    if raw:
        return raw if raw in CANONICAL_WAY_TYPES else "corridor"
    return "corridor"


def corridor_node_refs(root: ET.Element) -> set[str]:
    """Set of node ids referenced by airspace ways (any gate tag) - these are
    the only nodes the editor loader will actually load."""
    refs = set()
    for way in root.findall("way"):
        if not is_corridor_way(way):
            continue
        refs.update(nd.get("ref") for nd in way.findall("nd") if nd.get("ref"))
    return refs


def authored_airspace_node_ids(root: ET.Element) -> set[str]:
    """Set of node ids the user *intended* as airspace nodes, even if not (yet)
    referenced by a corridor way. Used by the editor to detect orphans."""
    ids: set[str] = set()
    for node in root.findall("node"):
        nid = node.get("id")
        if not nid:
            continue
        t = tags_of(node)
        if t.get("airspace") == "yes" or t.get("node_type"):
            ids.add(nid)
    return ids


def way_segments(refs: list[str], shared_refs: set[str], node_types: dict[str, str]) -> list[list[str]]:
    """Split a way's ref list at topology boundaries: shared corridor refs,
    intersection nodes, diverging-point nodes, and vertiport nodes.

    These are exactly the interior-node conditions the simulator loader rejects
    on a single corridor way ("materialize splits"), so the editor uses this to
    materialize the same segmentation through Auto-Split Corridors.
    """
    if len(refs) < 2:
        return []
    groups: list[list[str]] = []
    current = [refs[0]]
    for ref in refs[1:]:
        current.append(ref)
        is_last = ref == refs[-1]
        is_shared = ref in shared_refs
        nt = node_types.get(ref, "")
        is_topology_node = nt in {"intersection", "diverging_point", "vertiport"}
        if is_last or is_shared or is_topology_node:
            groups.append(current)
            current = [ref]
    return groups


def compute_shared_corridor_refs(root: ET.Element) -> set[str]:
    """Node ids referenced by more than one airspace way (any gate tag) -
    these are 'shared' refs the editor uses as split points."""
    counts: dict[str, int] = {}
    for way in root.findall("way"):
        if not is_corridor_way(way):
            continue
        for nd in way.findall("nd"):
            ref = nd.get("ref")
            if ref:
                counts[ref] = counts.get(ref, 0) + 1
    return {ref for ref, n in counts.items() if n > 1}


def node_type_index(root: ET.Element) -> dict[str, str]:
    return {
        node.get("id", ""): tags_of(node).get("node_type", "")
        for node in root.findall("node")
        if node.get("id")
    }


def bounds_of(osm_file: Path | str) -> dict[str, str] | None:
    """The complete ``<bounds>`` box of an .osm document, or None."""
    path = Path(osm_file)
    if not path.exists():
        return None
    try:
        bounds = ET.parse(path).getroot().find("bounds")
    except ET.ParseError:
        return None
    if bounds is None:
        return None
    box = {
        key: str(bounds.get(key))
        for key in ("minlat", "minlon", "maxlat", "maxlon")
        if bounds.get(key)
    }
    return box if len(box) == 4 else None


def write_xml_tree(tree: ET.ElementTree, path: Path) -> None:
    """Write an XML document the way every editor writer does: indented, UTF-8,
    with an XML declaration, LF line endings, parent directory created on demand.

    The file is opened in BINARY mode on purpose. ``ElementTree.write`` given a
    file NAME opens it in text mode, and on Windows that turns every ``\\n``
    the serializer emits into ``\\r\\n`` - so the same writer produced different
    bytes on different machines, and the shipped example (LF, as git stores
    it) could never be reproduced byte for byte from a Windows checkout.
    """
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    ET.indent(tree, space="  ")
    with open(path, "wb") as handle:
        tree.write(handle, encoding="utf-8", xml_declaration=True)
