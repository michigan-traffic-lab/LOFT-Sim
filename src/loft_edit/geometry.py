"""Editor-local airspace geometry helpers.

This module parses the JOSM-authored OSM network directly, applies the same
editor-side corridor segmentation rules used by validation, and exports
preview geometry for JOSM overlay layers. Corridor smoothing and the strict
tag/parse vocabulary are consumed from the simulator package
(``loft.core.smoothing`` / ``loft.core.osm_schema``) so the preview matches
what actually flies.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from loft_edit.osm import (
    compute_shared_corridor_refs,
    is_corridor_way,
    node_type_index,
    resolve_way_type,
    tags_of,
    way_segments,
)
from loft_edit.contract import (
    CANONICAL_NODE_TYPES,
    CANONICAL_SMOOTHING_METHODS,
    DEFAULT_RESOLUTION,
    DEFAULT_TENSION,
    is_route_relation,
    load_additional_config,
    parse_canonical_bool,
    parse_finite_float,
    parse_measurement_m,
    projection_from_osm_root,
    smooth_path,
    split_input_file_list,
)


@dataclass(frozen=True)
class OsmRouteExport:
    text: str
    geometry_mode: str
    entity_mode: str
    entity_count: int
    node_count: int


def local_osm_root(generator: str) -> ET.Element:
    return ET.Element(
        "osm",
        {
            "version": "0.6",
            "generator": generator,
            "upload": "false",
        },
    )


def projection_of(root: ET.Element):
    """The projection the SIMULATOR will use for this OSM document.

    Imported, not written here. This module used to carry its own flat-earth
    projection anchored on ``<bounds>``, and the simulator's
    ``loft/core/projection.py`` explains at length why anchoring on the drawing
    extent is wrong: ``<bounds>`` is how much map an editor happened to be
    showing, so widening it translated every node in the simulation frame (538 m
    east, 492 m north on the case-study scenario, which moved completed flights
    from 20 to 19 and total energy by 8.0 %).

    The editor's copy inherited the same anchor, plus a reference latitude taken
    from the bounds midpoint rather than the node extent's -- a SCALE difference,
    4.1e-6 relative in metres-per-degree-longitude on the case-study network and
    7.9e-6 on the test fixtures (tests/fixtures/). That is invisible in a
    preview and not invisible in a curvature: it moved the turn-feasible speed
    the validator reports in the third decimal, and no editor-side number that
    predicts the simulator may be measured in a different frame from the
    simulator's.
    """
    return projection_from_osm_root(root)


@dataclass(frozen=True)
class NodeGeometry:
    raw_ref: str
    node_id: str
    node_type: str
    x: float
    y: float
    z: float
    smoothing_weight: float
    smoothing_anchor: bool


@dataclass
class CorridorGeometry:
    raw_way_id: str
    corridor_id: str
    base_corridor_id: str
    start_ref: str
    end_ref: str
    way_type: str
    segment_index: int
    follow_path_altitude: bool
    points: list[tuple[float, float, float]]
    smoothing_weights: list[float]
    smoothing_anchors: list[bool]
    tags: dict[str, str]


def projection_from_osm(path: str | Path) -> tuple[object, ET.Element]:
    root = ET.parse(path).getroot()
    return projection_of(root), root


def read_additional_config(option: str | Path | None) -> dict:
    """The additional configuration, read the way the SIMULATOR reads it.

    *option* is the ``input/additional_file`` OPTION VALUE, not necessarily one
    filename: like SUMO's ``--additional-files`` it may name several files
    separated by commas, and the simulator's own loader splits, reads and merges
    them (rejecting a section declared twice rather than letting one file win).
    So the whole value is handed to ``loft.config.loader.load_additional_config``
    and nothing about the document's shape is decided on this side.

    WHAT THIS REPLACES, AND WHAT IT COST. This function used to parse the
    document here, with a helper whose rule was "an element with no children IS
    its text". Every element of an additional document is ATTRIBUTE-style --
    ``<network_smoothing enabled="true" method="catmull_rom" .../>`` is the only
    form ``write_additional_config`` emits and the only form the simulator
    accepts, and it has no children -- so that rule read the whole block as the
    empty string. ``smoothing_enabled({"network_smoothing": ""})`` is False, so
    the editor evaluated EVERY corridor as the authored polyline and the smoothed
    branch below never once executed outside a unit test. A scenario that
    switched smoothing on got exactly the findings of a scenario that had not:
    silently, and with the "Soft geometry mode" line still reading like an
    answer.

    ATTRIBUTES, NEVER NESTED TEXT -- decided once, here, and it is the
    simulator's decision rather than a preference. ``_load_one_additional_config``
    calls ``_reject_child_element_values`` on every singleton section, so
    ``<network_smoothing><enabled>true</enabled></network_smoothing>`` is not an
    alternative spelling the editor gets to be lenient about: it is a document
    the simulator REFUSES to load. Accepting it here would put the editor's
    verdict on a file that cannot run, which is the opposite of this tool's job,
    so the rejection is inherited by delegating rather than re-decided.
    """
    files = split_input_file_list(str(option or ""))
    if not files:
        return {}
    # Not pre-checked for existence: a declared file that is missing is a
    # scenario the simulator refuses to start, and the caller turns the raised
    # message into a finding (LOFT-V-S16) that names it. Answering {} here would
    # report the same "authored geometry" a correctly-authored scenario reports.
    return load_additional_config(",".join(files))


def smoothing_enabled(additional_cfg: dict | None) -> bool:
    """Whether the simulator would smooth the network under this configuration.

    Mirrors ``AirspaceNetwork.apply_additional_config``: the section is
    ``network_smoothing``, absent means no smoothing, and ``enabled`` defaults
    to False.

    There is no ``<smoothing>`` fallback any more. The editor accepted that
    spelling as an alias and the simulator has never read it, so the one thing
    the alias could do was tell an author their corridors would be smoothed by a
    run that would leave them straight.
    """
    if not isinstance(additional_cfg, dict):
        return False
    smoothing = additional_cfg.get("network_smoothing") or {}
    if not isinstance(smoothing, dict):
        return False
    return _bool_value(smoothing.get("enabled"), default=False)


def smoothing_config(additional_cfg: dict | None) -> dict:
    """The ``<network_smoothing>`` block, or an empty one."""
    if not isinstance(additional_cfg, dict):
        return {}
    section = additional_cfg.get("network_smoothing") or {}
    return section if isinstance(section, dict) else {}


@dataclass(frozen=True)
class GeometryDecision:
    """Which corridor geometry the simulator would fly, and on what evidence.

    ``mode`` is the export vocabulary (``raw`` / ``smoothed``) that the JOSM
    overlay tags carry. ``reason`` is the sentence a report shows an author so
    that "why did the curvature check not warn on my smoothed corridor" is
    answerable without reading code -- it names the option and the attribute the
    verdict came from, not just the verdict.
    """

    mode: str
    reason: str

    @property
    def smoothed(self) -> bool:
        return self.mode == "smoothed"


def resolve_geometry_decision(
    option: str | Path | None,
    additional_cfg: dict | None = None,
) -> GeometryDecision:
    """Decide the geometry mode from the scenario's ``additional_file`` option.

    The rule is the simulator's, and it is short: ``runner.py`` and ``batch.py``
    both write ``if additional_file:`` before loading anything, and
    ``apply_additional_config`` then reads ``network_smoothing/@enabled`` with a
    default of False. So an option that is absent, or written explicitly empty,
    means the authored polyline -- the file on disk beside the config is not
    consulted, because the simulator does not consult it either.
    """
    files = split_input_file_list(str(option or ""))
    if not files:
        # Absent and explicitly empty are ONE state here, and the wording says
        # so rather than picking one: the simulator gates on `if
        # additional_file:` and cannot tell them apart either. (The difference
        # is not lost to the author -- the simulator's own loader warns about an
        # additional.xml that no option names, which is what distinguishes
        # "forgotten" from "deliberately not loaded".)
        return GeometryDecision(
            "raw",
            "the scenario loads no additional_file (the option is absent or "
            "declared empty), so the simulator flies the authored polyline",
        )
    named = ", ".join(Path(name).name for name in files)
    cfg = read_additional_config(option) if additional_cfg is None else additional_cfg
    if not smoothing_enabled(cfg):
        section = smoothing_config(cfg)
        detail = (
            "declares network_smoothing enabled=false"
            if section
            else "declares no network_smoothing section"
        )
        return GeometryDecision(
            "raw",
            f"the scenario loads {named}, which {detail}, so the simulator "
            "flies the authored polyline",
        )
    section = smoothing_config(cfg)
    method = str(section.get("method", "catmull_rom"))
    resolution = section.get("resolution", DEFAULT_RESOLUTION)
    return GeometryDecision(
        "smoothed",
        f"the scenario loads {named}, which enables network_smoothing "
        f"(method={method}, resolution={resolution} m), so the simulator flies "
        "the smoothed polyline",
    )


def load_corridor_geometries(
    network_file: str | Path,
    additional_file: str | Path | None = None,
) -> tuple[list[CorridorGeometry], GeometryDecision, ET.Element, object]:
    """Corridor polylines as the simulator would fly them, and why.

    The second element is the :class:`GeometryDecision`, not a bare mode string,
    so a caller that reports the mode reports the SAME decision that shaped the
    points it was handed. The two used to be derived separately, one call apart,
    which is a standing invitation for a report to describe geometry it is not
    looking at.
    """
    projection, root = projection_from_osm(network_file)
    nodes = _load_nodes(root, projection)
    shared_refs = compute_shared_corridor_refs(root)
    nt_index = node_type_index(root)
    entities: list[CorridorGeometry] = []

    for way_index, way in enumerate(root.findall("way")):
        if not is_corridor_way(way):
            continue
        tags = tags_of(way)
        refs = [nd.get("ref") for nd in way.findall("nd") if nd.get("ref") in nodes]
        if len(refs) < 2:
            continue
        way_id = way.get("id") or str(way_index)
        way_type = resolve_way_type(tags)
        altitude = _corridor_altitude(tags, refs, nodes, way_type=way_type)
        follow_path_altitude = _follow_path_altitude(refs, nodes, way_type=way_type)
        base_corridor_id = str(tags.get("corridor_id") or "").strip()
        if not base_corridor_id:
            raise ValueError("corridor is missing Corridor ID (corridor_id); assign it in JOSM")
        split_groups = [group for group in way_segments(refs, shared_refs, nt_index) if len(group) >= 2]
        if not split_groups:
            split_groups = [refs]

        for segment_index, segment_refs in enumerate(split_groups, start=1):
            corridor_id = (
                base_corridor_id
                if len(split_groups) <= 1
                else f"{base_corridor_id}_s{segment_index}"
            )
            start_ref = segment_refs[0]
            end_ref = segment_refs[-1]
            points = _points_for_refs(segment_refs, nodes, altitude, follow_path_altitude)
            smoothing_weights = [nodes[ref].smoothing_weight for ref in segment_refs]
            smoothing_anchors = [nodes[ref].smoothing_anchor for ref in segment_refs]
            entity_tags = {
                "corridor_id": corridor_id,
                "name": str(tags.get("name") or corridor_id),
                "from": nodes[start_ref].node_id or start_ref,
                "to": nodes[end_ref].node_id or end_ref,
                "source_corridor_id": corridor_id,
            }
            entities.append(
                CorridorGeometry(
                    raw_way_id=str(way_id),
                    corridor_id=corridor_id,
                    base_corridor_id=base_corridor_id,
                    start_ref=start_ref,
                    end_ref=end_ref,
                    way_type=way_type,
                    segment_index=segment_index,
                    follow_path_altitude=follow_path_altitude,
                    points=points,
                    smoothing_weights=smoothing_weights,
                    smoothing_anchors=smoothing_anchors,
                    tags=entity_tags,
                )
            )

    additional_cfg = read_additional_config(additional_file)
    decision = resolve_geometry_decision(additional_file, additional_cfg)
    if decision.smoothed:
        smoothing_cfg = smoothing_config(additional_cfg)
        for entity in entities:
            if _should_smooth(entity, smoothing_cfg):
                entity.points = _smooth_points(
                    entity.points,
                    entity.follow_path_altitude,
                    smoothing_cfg,
                    weights=entity.smoothing_weights,
                    anchors=entity.smoothing_anchors,
                )

    return entities, decision, root, projection


@dataclass(frozen=True)
class SmoothedGeometry:
    """Smoothed corridor polylines for validation, with the verdict behind them.

    ``mode``/``reason`` are carried even when ``by_way`` is empty, because
    "authored" is an ANSWER and the reports have to be able to state it and say
    where it came from. Reading an empty mapping as "nothing to see" is how the
    parse defect below stayed invisible: the validator saw {} on every scenario
    and had nothing to disagree with.
    """

    by_way: dict[str, dict]
    mode: str
    reason: str
    warning: str = ""


def smoothing_geometry_by_way(
    path: Path,
    additional_file: Path | str | None,
) -> SmoothedGeometry:
    try:
        entities, decision, _, _ = load_corridor_geometries(path, additional_file)
    except Exception as exc:  # noqa: BLE001 - validation should fall back to raw checks.
        # A scenario the simulator could not run either. Reported, never
        # swallowed: the caller turns this into LOFT-V-S16 naming the failure.
        return SmoothedGeometry({}, "raw", "", f"{type(exc).__name__}: {exc}")
    if not decision.smoothed:
        return SmoothedGeometry({}, "raw", decision.reason)

    geometry: dict[str, dict] = {}
    for entity in entities:
        points = _clean_points([(p[0], p[1]) for p in entity.points], tolerance=0.1)
        if len(points) < 2:
            continue
        record = geometry.setdefault(
            entity.raw_way_id,
            {"length": 0.0, "point_sets": [], "point_sets_3d": [], "corridor_ids": []},
        )
        record["length"] += _polyline_length_3d(entity.points)
        record["point_sets"].append(points)
        # The SAME polyline with its altitudes kept, and untrimmed.
        #
        # LOFT-V-S08 hands this to the simulator's own speed planner, which
        # walks a corridor by THREE-dimensional arc length; flattening to 2-D
        # first samples different points on any corridor that is not level and
        # reads corridor_016 of tests/fixtures/valid_airspace_network.osm 10.4 % fast.
        # The 0.1 m near-duplicate trim above is right for a drawn overlay and
        # wrong here for the same reason: the simulator does not do it.
        record["point_sets_3d"].append([
            (float(p[0]), float(p[1]), float(p[2])) for p in entity.points
        ])
        record["corridor_ids"].append(entity.corridor_id)
    return SmoothedGeometry(geometry, "smoothed", decision.reason)


def write_air_route_osm(
    output_path: str | Path,
    network_file: str | Path,
    additional_file: str | Path | None = None,
    *,
    prefer_routes: bool = False,
    generator: str = "LOFT-Sim air route export",
) -> OsmRouteExport:
    export = network_to_air_route_osm(
        network_file,
        additional_file,
        prefer_routes=prefer_routes,
        generator=generator,
    )
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(export.text, encoding="utf-8", newline="\n")
    return export


def network_to_air_route_osm(
    network_file: str | Path,
    additional_file: str | Path | None = None,
    *,
    prefer_routes: bool = False,
    generator: str = "LOFT-Sim air route export",
) -> OsmRouteExport:
    corridors, decision, source_root, projection = load_corridor_geometries(
        network_file,
        additional_file,
    )
    entities = _route_entities(source_root, corridors) if prefer_routes else []
    entity_mode = "routes" if entities else "corridors"
    if not entities:
        entities = [{"points": c.points, "tags": dict(c.tags)} for c in corridors]

    root = local_osm_root(generator)
    source_bounds = source_root.find("bounds")
    if source_bounds is not None:
        root.append(ET.Element("bounds", dict(source_bounds.attrib)))

    next_node_id = -1
    next_way_id = -1
    exported_nodes = 0
    exported_entities = 0

    for entity in entities:
        points = _clean_xyz_points(entity["points"])
        if len(points) < 2:
            continue

        refs: list[str] = []
        for point in points:
            node_id = str(next_node_id)
            next_node_id -= 1
            lat, lon = projection.to_latlon(point[0], point[1])
            node = ET.SubElement(
                root,
                "node",
                {
                    "id": node_id,
                    "lat": f"{lat:.10f}",
                    "lon": f"{lon:.10f}",
                    "version": "1",
                },
            )
            _tag(node, "altitude", f"{float(point[2]):.3f}".rstrip("0").rstrip("."))
            _tag(node, "loft_preview", decision.mode)
            refs.append(node_id)
            exported_nodes += 1

        way = ET.SubElement(root, "way", {"id": str(next_way_id), "version": "1"})
        next_way_id -= 1
        for ref in refs:
            ET.SubElement(way, "nd", {"ref": ref})
        _tag(way, "route", "air")
        _tag(way, "airspace", "yes")
        _tag(way, "loft_geometry_mode", decision.mode)
        _tag(way, "loft_entity_mode", entity_mode)
        for key, value in entity["tags"].items():
            _tag(way, key, value)
        exported_entities += 1

    ET.indent(root, space="  ")
    text = ET.tostring(root, encoding="unicode")
    return OsmRouteExport(
        text='<?xml version="1.0" encoding="utf-8"?>\n' + text + "\n",
        geometry_mode=decision.mode,
        entity_mode=entity_mode,
        entity_count=exported_entities,
        node_count=exported_nodes,
    )


# _element_to_value is GONE, not moved.
#
# It read a configuration element as "children, or else my text", which is the
# nested-text dialect of some other project: every element of an additional
# document carries its values in ATTRIBUTES, so the helper returned "" for the
# one block it was ever pointed at and the editor smoothed nothing for as long
# as it existed. read_additional_config now delegates the whole document to
# loft.config.loader, which is the only parser that has ever been right about
# this file. Nothing here should grow a second one.


def _bool_value(value: object, *, default: bool = False) -> bool:
    text = str(value).strip().lower()
    if not text:
        return default
    if text in {"true", "yes", "1", "on"}:
        return True
    if text in {"false", "no", "0", "off"}:
        return False
    return default


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    match = re.search(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", str(value).strip())
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


# Strict canonical parse helpers come from the simulator's shared vocabulary
# (loft.core.osm_schema): parse_finite_float, parse_measurement_m,
# parse_canonical_bool, CANONICAL_NODE_TYPES.


def _strict_smoothing_weight(tags: dict[str, str], node_id: str) -> float:
    raw = tags.get("smoothing_weight")
    if raw is None or not str(raw).strip():
        return 1.0
    value = parse_finite_float(raw)
    if value is None or value <= 0.0:
        raise ValueError(
            f"corridor node {node_id} smoothing_weight '{raw}' must be a "
            "complete finite number > 0"
        )
    return min(100.0, float(value))


def _strict_smoothing_anchor(tags: dict[str, str], node_id: str) -> bool:
    raw = tags.get("smoothing_anchor")
    if raw is None or not str(raw).strip():
        return False
    value = parse_canonical_bool(raw)
    if value is None:
        raise ValueError(
            f"corridor node {node_id} smoothing_anchor '{raw}' must be exactly "
            "'true' or 'false'"
        )
    return value


def _strict_altitude_m(tags: dict[str, str], node_id: str) -> float:
    raw = tags.get("altitude")
    if raw is None or not str(raw).strip():
        raise ValueError(
            f"corridor node {node_id} is missing required altitude "
            "(required on every corridor node, including vertiports)"
        )
    value = parse_measurement_m(raw)
    if value is None:
        raise ValueError(
            f"corridor node {node_id} altitude '{raw}' does not fully parse as "
            "a finite measurement (number with optional m/ft unit)"
        )
    return float(value)


def _measurement_to_m(value: object, default: float | None = None) -> float | None:
    number = _optional_float(value)
    if number is None:
        return default
    text = str(value).strip().lower()
    if "ft" in text or "feet" in text or "'" in text:
        return number * 0.3048
    return number


def _load_nodes(root: ET.Element, projection) -> dict[str, NodeGeometry]:
    used_refs = {
        nd.get("ref")
        for way in root.findall("way")
        if is_corridor_way(way)
        for nd in way.findall("nd")
        if nd.get("ref")
    }
    nodes: dict[str, NodeGeometry] = {}
    for node in root.findall("node"):
        node_id = node.get("id", "")
        if node_id not in used_refs:
            continue
        tags = tags_of(node)
        semantic_node_id = str(tags.get("node_id") or "").strip()
        if not semantic_node_id:
            raise ValueError("corridor node is missing Node ID (node_id); assign it in JOSM")
        node_type = _node_type(tags.get("node_type"), semantic_node_id)
        x, y = projection.to_xy(node.get("lat", "0.0"), node.get("lon", "0.0"))
        z = _strict_altitude_m(tags, semantic_node_id)
        nodes[node_id] = NodeGeometry(
            raw_ref=node_id,
            node_id=semantic_node_id,
            node_type=node_type,
            x=x,
            y=y,
            z=z,
            smoothing_weight=_strict_smoothing_weight(tags, semantic_node_id),
            smoothing_anchor=_strict_smoothing_anchor(tags, semantic_node_id),
        )
    return nodes


def _node_type(value: object, node_id: str) -> str:
    """Strict canonical node_type: absent/empty defaults to waypoint; anything
    else must be one of the four canonical values (no legacy aliases such as
    merge/merging_point/diverge/diverging, no case coercion)."""
    text = "" if value is None else str(value).strip()
    if not text:
        return "waypoint"
    if text not in CANONICAL_NODE_TYPES:
        raise ValueError(
            f"corridor node {node_id} has unknown node_type '{text}'; only "
            "waypoint|vertiport|intersection|diverging_point are valid"
        )
    return text


def _is_terminal_way(way_type: str) -> bool:
    """Terminal-way check on the canonical STRUCTURAL class only.

    The structural class is never derived from any other tag, and the preview
    filter must select exactly what the simulator selects.
    """
    return str(way_type or "").strip() == "vertiport_terminal"


def _corridor_altitude(
    tags: dict[str, str],
    refs: list[str],
    nodes: dict[str, NodeGeometry],
    *,
    way_type: str = "",
) -> float:
    explicit = _measurement_to_m(tags.get("altitude"), None)
    if explicit is not None:
        return float(explicit)
    node_altitudes = [float(nodes[ref].z) for ref in refs if ref in nodes]
    nonzero = [z for z in node_altitudes if abs(z) > 1e-6]
    if _is_terminal_way(way_type):
        return max(nonzero) if nonzero else 0.0
    if nonzero:
        return nonzero[0]
    return node_altitudes[0] if node_altitudes else 0.0


def _follow_path_altitude(
    refs: list[str],
    nodes: dict[str, NodeGeometry],
    *,
    way_type: str = "",
) -> bool:
    """Whether the path rides its waypoint altitudes rather than one constant.

    Derived from the geometry itself: a terminal way always rides its endpoints,
    and any way whose waypoints differ in altitude must too.
    """
    # The retired ``follow_path_altitude`` tag is NOT consulted. The simulator's
    # loader rejects it (LOFT-V-H39 rejects it too), so honouring it here would
    # make the smoothing preview show a shape the simulator will not fly.
    if _is_terminal_way(way_type):
        return True
    altitudes = [float(nodes[ref].z) for ref in refs if ref in nodes]
    return bool(altitudes and max(altitudes) - min(altitudes) > 1e-6)


def _points_for_refs(
    refs: list[str],
    nodes: dict[str, NodeGeometry],
    altitude: float,
    follow_path_altitude: bool,
) -> list[tuple[float, float, float]]:
    points = []
    for ref in refs:
        node = nodes[ref]
        z = node.z if follow_path_altitude else altitude
        points.append((node.x, node.y, z))
    return points


def _cfg_set(value: object) -> set[str]:
    if value is None:
        return set()
    tokens = {
        part.strip().lower()
        for part in str(value).split(",")
        if part.strip()
    }
    return tokens or {"all"}


def _should_smooth(entity: CorridorGeometry, cfg: dict) -> bool:
    if len(entity.points) < 3:
        return False
    preserve_vertiport = _bool_value(cfg.get("preserve_vertiport_interfaces"), default=True)
    if preserve_vertiport and _is_terminal_way(entity.way_type):
        return False
    if "corridor_types" in cfg:
        raise ValueError(
            "Removed <network_smoothing> attribute corridor_types: it keyed "
            "smoothing on the retired corridor_type label; use way_types "
            "(the canonical structural class)"
        )
    way_types = _cfg_set(cfg.get("way_types", "all"))
    if way_types and "all" not in way_types and entity.way_type.lower() not in way_types:
        return False
    return True


#: Editor-accepted spellings for smoothing methods, mapped to the simulator's
#: canonical vocabulary (loft.core.smoothing.CANONICAL_SMOOTHING_METHODS).
#: The simulator raises on non-canonical names, so the editor normalizes
#: BEFORE calling and stays lenient toward historical configs and the JOSM
#: plugin's `hermite` UI option.
SMOOTHING_METHOD_ALIASES = {
    # The "weighted" spellings historically selected the weighted (NURBS)
    # path, so they map to nurbs to preserve smoothing_weight/anchor behavior.
    "weighted_bspline": "nurbs",
    "weighted_b_spline": "nurbs",
    "weighted-b-spline": "nurbs",
    "b_spline": "bspline",
    "b-spline": "bspline",
    "corner_cutting": "chaikin",
    "hermite": "catmull_rom",
}

_NOTIFIED_METHOD_MAPPINGS: set[str] = set()


def canonical_smoothing_method(method: object) -> str:
    """Normalize an editor smoothing-method spelling to the canonical name.

    Unknown methods fall back to ``catmull_rom`` (the editor's historical
    lenient posture); every non-canonical mapping prints a one-line notice
    once per process.
    """
    text = str(method or "catmull_rom").strip().lower() or "catmull_rom"
    if text in CANONICAL_SMOOTHING_METHODS:
        return text
    canonical = SMOOTHING_METHOD_ALIASES.get(text)
    if canonical is None:
        canonical = "catmull_rom"
        note = f"unknown smoothing method '{text}'; using '{canonical}'"
    else:
        note = f"smoothing method '{text}' maps to canonical '{canonical}'"
    if text not in _NOTIFIED_METHOD_MAPPINGS:
        _NOTIFIED_METHOD_MAPPINGS.add(text)
        print(f"Notice: {note}")
    return canonical


def _smooth_points(
    points: list[tuple[float, float, float]],
    follow_path_altitude: bool,
    cfg: dict,
    *,
    weights: list[float] | None = None,
    anchors: list[bool] | None = None,
) -> list[tuple[float, float, float]]:
    """Smooth a corridor polyline with the simulator's smoothing kernel.

    The editor preview intentionally calls ``loft.core.smoothing.smooth_path``
    so the previewed geometry equals what actually flies. The editor-only
    ``follow_path_altitude`` behavior is already materialized in the source
    z values (per-node altitude when true, one corridor altitude when false);
    with ``smooth_z`` false the simulator kernel preserves that altitude
    profile by arc-length sampling, so no extra handling is needed here.
    """
    del follow_path_altitude  # baked into the z values of `points`
    if len(points) < 3:
        return list(points)
    method = canonical_smoothing_method(cfg.get("method", "catmull_rom"))
    for removed in ("num_points", "samples_per_segment"):
        if removed in cfg:
            raise ValueError(
                f"Removed <network_smoothing> attribute {removed}: an absolute "
                "point/sample count does not scale with corridor length; use "
                "resolution (target output spacing in metres)"
            )
    return smooth_path(
        points,
        method=method,
        smooth_z=_bool_value(cfg.get("smooth_z"), default=False),
        # ONE resolution knob, in metres of output spacing.
        resolution=max(1e-6, float(cfg.get("resolution", DEFAULT_RESOLUTION))),
        chaikin_iterations=max(1, int(float(cfg.get("chaikin_iterations", cfg.get("iterations", 2))))),
        # HIGHER tension = tighter corners, closer to the raw polyline.
        tension=min(1.0, max(0.0, float(cfg.get("tension", DEFAULT_TENSION)))),
        parameterization=str(cfg.get("parameterization") or "centripetal"),
        clamp_smoothed_altitude=_bool_value(
            cfg.get("clamp_smoothed_altitude"), default=True
        ),
        weights=weights,
        anchors=anchors,
    )


def _route_entities(root: ET.Element, corridors: list[CorridorGeometry]) -> list[dict]:
    by_way: dict[str, list[CorridorGeometry]] = {}
    for corridor in corridors:
        by_way.setdefault(corridor.raw_way_id, []).append(corridor)

    entities: list[dict] = []
    for relation in root.findall("relation"):
        tags = tags_of(relation)
        if not is_route_relation(tags):
            continue
        member_way_ids = [
            member.get("ref")
            for member in relation.findall("member")
            if member.get("type") == "way" and member.get("ref")
        ]
        chain: list[CorridorGeometry] = []
        for way_id in member_way_ids:
            chain.extend(by_way.get(str(way_id), []))
        if not chain:
            continue
        if any(upstream.end_ref != downstream.start_ref for upstream, downstream in zip(chain, chain[1:])):
            continue

        points: list[tuple[float, float, float]] = []
        for corridor in chain:
            if points and corridor.points and _same_xyz(points[-1], corridor.points[0]):
                points.extend(corridor.points[1:])
            else:
                points.extend(corridor.points)
        if len(points) < 2:
            continue
        label = str(tags.get("route_id") or "").strip()
        if not label:
            raise ValueError("route relation is missing Route ID (route_id); assign it in JOSM")
        entities.append({
            "points": points,
            "tags": {
                "route_id": label,
                "name": str(tags.get("name") or label),
                "from": chain[0].tags.get("from", chain[0].start_ref),
                "to": chain[-1].tags.get("to", chain[-1].end_ref),
            },
        })
    return entities


def _clean_points(points: list[tuple[float, ...]], *, tolerance: float) -> list[tuple[float, ...]]:
    clean: list[tuple[float, ...]] = []
    for point in points:
        if not clean or _distance(point, clean[-1]) > tolerance:
            clean.append(point)
    return clean


def _clean_xyz_points(points: Iterable[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    clean: list[tuple[float, float, float]] = []
    for point in points:
        p = (float(point[0]), float(point[1]), float(point[2]))
        if not clean or not _same_xyz(clean[-1], p):
            clean.append(p)
    return clean


def _same_xyz(a: tuple[float, float, float], b: tuple[float, float, float]) -> bool:
    return (
        abs(float(a[0]) - float(b[0])) < 1e-6
        and abs(float(a[1]) - float(b[1])) < 1e-6
        and abs(float(a[2]) - float(b[2])) < 1e-6
    )


def _distance(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return math.sqrt(sum((a[d] - b[d]) ** 2 for d in range(len(a))))


def _polyline_length_3d(points: list[tuple[float, float, float]]) -> float:
    return sum(_distance(a, b) for a, b in zip(points, points[1:]))


def _tag(parent: ET.Element, key: str, value: object) -> None:
    text = str(value or "").strip()
    if text:
        ET.SubElement(parent, "tag", {"k": str(key), "v": text})
