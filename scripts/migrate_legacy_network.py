#!/usr/bin/env python3
"""One-time migration of legacy LOFT-Sim OSM networks.

The current network contract stores three-dimensional geometry on every OSM
node referenced by a corridor. Operating rules live in a separate
``operation_strategy.xml``. This tool materializes missing node altitudes and
legacy level-flight/endpoint-vertical geometry, extracts supported operation-rule tags
as exact per-element overrides, and removes obsolete runtime geometry flags.

The command is a dry run unless ``--write`` is supplied. Writing additionally
requires either ``--output`` or ``--in-place``; an existing network output is
never overwritten without ``--force``. Existing scenario sidecars are merged
and committed with the network as one rollback-capable transaction.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from loft.core.osm_schema import (  # noqa: E402
    AIRSPACE_WAY_GATE_TAGS,
    CANONICAL_NODE_TYPES,
    CORRIDOR_STRATEGY_TAG_MAP as WAY_STRATEGY_TAGS,
    LEGACY_GEOMETRY_TAGS as LEGACY_GEOMETRY_FLAGS,
    RETIRED_NETWORK_TAGS_BY_KIND,
    LEGACY_NODE_TYPE_ALIASES,
    LEGACY_OBJECT_ID_TAG,
    LEGACY_ROUTE_RELATION_TYPE,
    LEGACY_STATIC_TAG_ALIASES,
    NODE_STRATEGY_TAG_MAP as NODE_STRATEGY_TAGS,
    OPERATION_STRATEGY_TAGS,
    ROUTE_RELATION_TYPE,
    SEMANTIC_ID_TAG_BY_KIND,
    UNMAPPED_STRATEGY_TAG_HINTS as UNMAPPED_STRATEGY_TAGS,
    WAY_ALTITUDE_TAGS,
    forbidden_network_tags,
    is_legacy_raw_derived_semantic_id,
    parse_canonical_bool,
    parse_finite_float,
    parse_measurement_m,
    parse_positive_integer,
)


_DOCUMENT_ELEMENT_LABELS: dict[ET.Element, str] = {}
_PUBLIC_ELEMENT_KIND = {"node": "node", "way": "corridor", "relation": "route"}


@dataclass
class StrategyOverride:
    element_id: str
    parameters: dict[str, str]


@dataclass
class MigrationReport:
    altitude_updates: list[tuple[str, str, str]] = field(default_factory=list)
    vertical_waypoints_added: list[tuple[str, str, str]] = field(default_factory=list)
    strategy_tags_removed: list[tuple[str, str, str]] = field(default_factory=list)
    geometry_tags_removed: list[tuple[str, str, str]] = field(default_factory=list)
    way_altitude_tags_removed: list[tuple[str, str, str]] = field(default_factory=list)
    static_aliases_renamed: list[tuple[str, str, str, str]] = field(default_factory=list)
    retired_tags_dropped: list[tuple[str, str, str]] = field(default_factory=list)
    value_aliases_renamed: list[tuple[str, str, str, str]] = field(default_factory=list)
    identity_tags_renamed: list[tuple[str, str, str]] = field(default_factory=list)
    semantic_ids_generated: list[tuple[str, str, str]] = field(default_factory=list)
    ways_split: list[tuple[str, str, int]] = field(default_factory=list)
    way_classifications_authored: list[tuple[str, str, str]] = field(
        default_factory=list
    )
    _id_rewrites_by_kind: dict[str, dict[str, str]] = field(
        default_factory=lambda: {"node": {}, "way": {}, "relation": {}},
        repr=False,
    )
    _split_corridor_ids: dict[str, list[str]] = field(default_factory=dict, repr=False)
    unmapped_strategy_tags: list[tuple[str, str, str, str]] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    overrides: list[StrategyOverride] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return any(
            (
                self.altitude_updates,
                self.vertical_waypoints_added,
                self.strategy_tags_removed,
                self.geometry_tags_removed,
                self.way_altitude_tags_removed,
                self.static_aliases_renamed,
                self.retired_tags_dropped,
                self.value_aliases_renamed,
                self.identity_tags_renamed,
                self.semantic_ids_generated,
                self.ways_split,
                self.way_classifications_authored,
                self.unmapped_strategy_tags,
            )
        )


def _parse_osm(path: Path) -> ET.ElementTree:
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    return ET.parse(path, parser=parser)


def _tags(element: ET.Element) -> dict[str, str]:
    return {
        str(tag.get("k")): str(tag.get("v", ""))
        for tag in element.findall("tag")
        if tag.get("k")
    }


def _set_tag(element: ET.Element, key: str, value: str) -> None:
    for tag in element.findall("tag"):
        if tag.get("k") == key:
            tag.set("v", value)
            return
    ET.SubElement(element, "tag", {"k": key, "v": value})


def _is_corridor_way(way: ET.Element) -> bool:
    tags = _tags(way)
    return bool(
        str(tags.get("corridor_type") or "").strip()
        or str(tags.get("way_type") or "").strip()
    )


def _materialize_way_classification(
    root: ET.Element,
    report: MigrationReport,
) -> None:
    """Write the structural class legacy files only implied.

    Legacy networks encoded the structural class in the ``corridor_type``
    label: ``vertiport_interface`` meant a terminal way. The runtime no longer
    reads a label to decide the class — a label must not drive behaviour — so
    the one-time migration is where that meaning gets written down
    explicitly. ``corridor_type`` itself is RETIRED: after this pass has
    materialized its meaning, the registry-driven retired-tag pass drops the
    label (this function must therefore run BEFORE the drop pass).

    The label value ``priority`` derives nothing: the ``priority_corridor``
    flag it used to materialize is retired too (corridors are uniform).
    """

    for way in root.findall("way"):
        tags = _tags(way)
        if not _is_corridor_way(way):
            continue
        token = _element_token(way)
        corridor_type = str(tags.get("corridor_type") or "").strip().lower()
        if not str(tags.get("way_type") or "").strip():
            way_type = (
                "vertiport_terminal"
                if corridor_type == "vertiport_interface"
                else "corridor"
            )
            _set_tag(way, "way_type", way_type)
            report.way_classifications_authored.append(
                (token, "way_type", way_type)
            )


def _index_document_elements(root: ET.Element) -> None:
    """Build user-safe ordinal labels without persisting migration metadata."""

    _DOCUMENT_ELEMENT_LABELS.clear()
    for element_kind, public_kind in _PUBLIC_ELEMENT_KIND.items():
        for index, element in enumerate(root.findall(element_kind), start=1):
            _DOCUMENT_ELEMENT_LABELS[element] = f"{public_kind} #{index}"


def _element_token(element: ET.Element) -> str:
    kind = str(element.tag)
    id_tag = SEMANTIC_ID_TAG_BY_KIND.get(kind)
    semantic_id = str(_tags(element).get(id_tag) or "").strip() if id_tag else ""
    public_kind = _PUBLIC_ELEMENT_KIND.get(kind, kind or "element")
    if semantic_id and not is_legacy_raw_derived_semantic_id(semantic_id):
        return f"{public_kind} {semantic_id!r}"
    return _DOCUMENT_ELEMENT_LABELS.get(element, f"{public_kind} element")


def _node_token(nodes_by_id: dict[str, ET.Element], structural_ref: str) -> str:
    node = nodes_by_id.get(structural_ref)
    return _element_token(node) if node is not None else "missing node"


def _record_unresolved(report: MigrationReport, message: str) -> None:
    if message not in report.unresolved:
        report.unresolved.append(message)


def _rename_static_aliases(element: ET.Element, report: MigrationReport) -> None:
    expected_kind = {
        "pad_counts": "node",
        "nominal_speed_mps": "way",
        "geofencing_buffer_m": "way",
        "vehicle_class": "way",
    }
    token = _element_token(element)
    for tag in list(element.findall("tag")):
        alias = str(tag.get("k") or "")
        canonical = LEGACY_STATIC_TAG_ALIASES.get(alias)
        if canonical is None:
            continue
        value = str(tag.get("v") or "")
        if element.tag != expected_kind[alias]:
            _record_unresolved(
                report,
                f"{token} has static alias {alias!r} on {element.tag}; it can only "
                f"be migrated safely on a {expected_kind[alias]}",
            )
            continue

        canonical_tag = next(
            (
                candidate
                for candidate in element.findall("tag")
                if candidate is not tag and candidate.get("k") == canonical
            ),
            None,
        )
        if canonical_tag is not None:
            canonical_value = str(canonical_tag.get("v") or "")
            if canonical_value != value:
                _record_unresolved(
                    report,
                    f"{token} has conflicting {alias}={value!r} and "
                    f"{canonical}={canonical_value!r}",
                )
                continue
            element.remove(tag)
        else:
            tag.set("k", canonical)
        report.static_aliases_renamed.append((token, alias, canonical, value))


def _drop_retired_tags(element: ET.Element, report: MigrationReport) -> None:
    """Delete tags the runtime no longer reads from the network document.

    ``resource_type`` (node and way), way ``service_class`` / ``priority_level``
    and a route relation's display ``name`` had no runtime effect; the runtime
    ignores them silently, so a migrated document simply drops them.
    """
    retired = RETIRED_NETWORK_TAGS_BY_KIND.get(str(element.tag))
    if not retired:
        return
    token = _element_token(element)
    for tag in list(element.findall("tag")):
        key = str(tag.get("k") or "")
        if key not in retired:
            continue
        element.remove(tag)
        report.retired_tags_dropped.append((token, key, str(tag.get("v") or "")))


def _rename_static_value_aliases(element: ET.Element, report: MigrationReport) -> None:
    if element.tag == "node":
        alias_specs = (("node_type", LEGACY_NODE_TYPE_ALIASES),)
    else:
        # Way value aliases died with the corridor_type label: the retired-tag
        # pass drops the whole tag, so there is no value left to normalize.
        return
    for key, aliases in alias_specs:
        for tag in element.findall("tag"):
            if tag.get("k") != key:
                continue
            old_value = str(tag.get("v") or "").strip()
            canonical = aliases.get(old_value)
            if canonical is not None:
                tag.set("v", canonical)
                report.value_aliases_renamed.append(
                    (_element_token(element), key, old_value, canonical)
                )
            break


def _canonicalize_route_relation_type(
    element: ET.Element,
    report: MigrationReport,
) -> None:
    """Rewrite a route relation's gate tag to ``type=air_route``.

    Legacy documents spell the gate ``type=route`` -- OpenStreetMap's public
    relation type for real-world transport routes, which a UAM corridor
    sequence is not -- or carry only the retired ``object_type=route`` alias
    with no ``type`` tag at all. Both become the canonical ``type=air_route``
    so the migrated document loads and validates cleanly in JOSM.
    """
    if str(element.tag) != "relation" or not _is_route_relation(element):
        return
    type_tag = next(
        (tag for tag in element.findall("tag") if str(tag.get("k") or "") == "type"),
        None,
    )
    previous = str(type_tag.get("v") or "") if type_tag is not None else ""
    if previous == ROUTE_RELATION_TYPE:
        return
    if type_tag is None:
        type_tag = ET.SubElement(element, "tag")
        type_tag.set("k", "type")
    type_tag.set("v", ROUTE_RELATION_TYPE)
    report.value_aliases_renamed.append(
        (_element_token(element), "type", previous, ROUTE_RELATION_TYPE)
    )


def _rename_identity_tag(element: ET.Element, report: MigrationReport) -> None:
    """Rename a legacy ``object_id`` tag to the per-kind semantic id tag."""
    canonical = SEMANTIC_ID_TAG_BY_KIND.get(str(element.tag))
    if canonical is None:
        return
    token = _element_token(element)
    for tag in list(element.findall("tag")):
        if str(tag.get("k") or "") != LEGACY_OBJECT_ID_TAG:
            continue
        value = str(tag.get("v") or "")
        canonical_tag = next(
            (
                candidate
                for candidate in element.findall("tag")
                if candidate is not tag and candidate.get("k") == canonical
            ),
            None,
        )
        if canonical_tag is not None:
            canonical_value = str(canonical_tag.get("v") or "")
            if canonical_value != value:
                _record_unresolved(
                    report,
                    f"{token} has conflicting legacy shared-ID and canonical "
                    "identity values",
                )
                continue
            element.remove(tag)
        else:
            tag.set("k", canonical)
        report.identity_tags_renamed.append((token, LEGACY_OBJECT_ID_TAG, canonical))


def _semantic_id(element: ET.Element) -> str:
    """Return the authored/generated semantic id of an element."""
    id_tag = SEMANTIC_ID_TAG_BY_KIND.get(str(element.tag), "node_id")
    return str(_tags(element).get(id_tag) or "").strip()


def _is_route_relation(element: ET.Element) -> bool:
    """True for a route relation in EITHER the canonical or a legacy spelling.

    Migration inputs predate ``type=air_route``: they spell the gate with
    OpenStreetMap's public ``type=route`` or with the retired ``object_type``
    alias. Both are recognised here so the tool can rewrite them; only
    ``type=air_route`` survives into the migrated document.
    """
    tags = _tags(element)
    return (
        tags.get("type") in {ROUTE_RELATION_TYPE, LEGACY_ROUTE_RELATION_TYPE}
        or tags.get("object_type") == LEGACY_ROUTE_RELATION_TYPE
    )


def _network_identity_elements(
    root: ET.Element,
) -> list[tuple[ET.Element, str, str]]:
    """Return loadable network elements with their ID tag and generated prefix."""

    corridor_ways = [way for way in root.findall("way") if _is_corridor_way(way)]
    referenced_node_refs = {
        str(nd.get("ref") or "").strip()
        for way in corridor_ways
        for nd in way.findall("nd")
        if str(nd.get("ref") or "").strip()
    }
    elements: list[tuple[ET.Element, str, str]] = []
    for node in root.findall("node"):
        tags = _tags(node)
        is_authored_airspace_node = (
            str(node.get("id") or "") in referenced_node_refs
            or str(tags.get("airspace") or "").strip().lower() == "yes"
            or bool(str(tags.get("node_type") or "").strip())
        )
        if not is_authored_airspace_node and not str(tags.get("node_id") or "").strip():
            continue
        prefix = (
            "vertiport"
            if str(tags.get("node_type") or "").strip().lower() == "vertiport"
            else "node"
        )
        elements.append((node, "node_id", prefix))
    elements.extend(
        (way, "corridor_id", "corridor")
        for way in root.findall("way")
        if way in corridor_ways or str(_tags(way).get("corridor_id") or "").strip()
    )
    elements.extend(
        (relation, "route_id", "route")
        for relation in root.findall("relation")
        if _is_route_relation(relation)
        or str(_tags(relation).get("route_id") or "").strip()
    )
    return elements


def _ensure_semantic_ids(root: ET.Element, report: MigrationReport) -> None:
    """Generate deterministic globally unique IDs for missing/legacy identities."""

    identity_elements = _network_identity_elements(root)
    source_owners: dict[str, ET.Element] = {}
    duplicate_source_ids = False
    for element, id_tag, _prefix in identity_elements:
        current = str(_tags(element).get(id_tag) or "").strip()
        if not current:
            continue
        previous = source_owners.get(current)
        if previous is not None:
            duplicate_source_ids = True
            value_hint = (
                "legacy raw-derived semantic ID"
                if is_legacy_raw_derived_semantic_id(current)
                else f"semantic ID {current!r}"
            )
            _record_unresolved(
                report,
                f"duplicate source {value_hint} on {_element_token(previous)} and "
                f"{_element_token(element)}; resolve it before migration",
            )
        else:
            source_owners[current] = element
    if duplicate_source_ids:
        return

    ids_in_use = {
        value
        for element_kind, id_tag in SEMANTIC_ID_TAG_BY_KIND.items()
        for element in root.findall(element_kind)
        for value in [str(_tags(element).get(id_tag) or "").strip()]
        if value and not is_legacy_raw_derived_semantic_id(value)
    }
    next_index: dict[str, int] = defaultdict(lambda: 1)

    def generate(prefix: str) -> str:
        while True:
            candidate = f"{prefix}_{next_index[prefix]:03d}"
            next_index[prefix] += 1
            if candidate not in ids_in_use:
                ids_in_use.add(candidate)
                return candidate

    for element, id_tag, prefix in identity_elements:
        current = str(_tags(element).get(id_tag) or "").strip()
        if current and not is_legacy_raw_derived_semantic_id(current):
            continue
        generated = generate(prefix)
        element_kind = str(element.tag)
        raw_structural_id = str(element.get("id") or "").strip()
        rewrites = report._id_rewrites_by_kind[element_kind]
        if current:
            rewrites[current] = generated
        if raw_structural_id:
            raw_prefix = {"node": "node", "way": "way", "relation": "route"}[
                element_kind
            ]
            osm_kind = {"node": "node", "way": "way", "relation": "relation"}[
                element_kind
            ]
            rewrites.setdefault(f"{raw_prefix}:{raw_structural_id}", generated)
            rewrites.setdefault(f"osm_{osm_kind}_{raw_structural_id}_0", generated)
        identity_tag = next(
            (tag for tag in element.findall("tag") if tag.get("k") == id_tag),
            None,
        )
        if identity_tag is None:
            ET.SubElement(element, "tag", {"k": id_tag, "v": generated})
        else:
            identity_tag.set("v", generated)
        source = "legacy raw-derived" if current else "missing"
        report.semantic_ids_generated.append((_element_token(element), source, generated))


def _measurement_to_m(value: str | None) -> float | None:
    return parse_measurement_m(value)


def _format_number(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.12g}"


def _bool_value(value: object) -> bool | None:
    normalized = str(value or "").strip().lower()
    if normalized in {"true", "1", "yes", "on"}:
        return True
    if normalized in {"false", "0", "no", "off"}:
        return False
    return None


def _collect_incident_way_altitudes(
    corridor_ways: list[ET.Element],
) -> tuple[dict[str, list[tuple[str, float]]], set[str]]:
    by_node: dict[str, list[tuple[str, float]]] = defaultdict(list)
    referenced_nodes: set[str] = set()
    for way in corridor_ways:
        tags = _tags(way)
        raw_altitude = tags.get("altitude") or tags.get("corridor_altitude")
        altitude = _measurement_to_m(raw_altitude)
        token = _element_token(way)
        for nd in way.findall("nd"):
            ref = str(nd.get("ref") or "").strip()
            if not ref:
                continue
            referenced_nodes.add(ref)
            if altitude is not None:
                by_node[ref].append((token, altitude))
    return by_node, referenced_nodes


def _resolve_missing_altitude(
    node: ET.Element,
    incident_altitudes: list[tuple[str, float]],
    *,
    default_altitude_m: float | None,
    vertiport_altitude_m: float,
    report: MigrationReport,
) -> None:
    tags = _tags(node)
    if str(tags.get("altitude", "")).strip():
        if _measurement_to_m(tags.get("altitude")) is None:
            report.unresolved.append(
                f"{_element_token(node)} has invalid altitude={tags.get('altitude')!r}"
            )
        return

    node_type = str(tags.get("node_type", "waypoint")).strip().lower()
    source = ""
    altitude: float | None
    if node_type == "vertiport":
        altitude = float(vertiport_altitude_m)
        source = "vertiport default"
    else:
        unique = sorted({round(value, 9) for _, value in incident_altitudes})
        if len(unique) == 1:
            altitude = float(unique[0])
            source = "incident corridor altitude"
        elif len(unique) > 1:
            detail = ", ".join(f"{token}={value:g}" for token, value in incident_altitudes)
            report.unresolved.append(
                f"{_element_token(node)} has conflicting incident corridor altitudes: {detail}"
            )
            return
        elif default_altitude_m is not None:
            altitude = float(default_altitude_m)
            source = "--default-altitude-m"
        else:
            report.unresolved.append(
                f"{_element_token(node)} is missing altitude and has no unambiguous "
                "incident way altitude; provide --default-altitude-m or edit it manually"
            )
            return

    value = _format_number(altitude)
    _set_tag(node, "altitude", value)
    report.altitude_updates.append((_element_token(node), value, source))


def _node_altitude(node: ET.Element) -> float | None:
    return _measurement_to_m(_tags(node).get("altitude"))


def _legacy_way_geometry_mode(
    way: ET.Element,
    refs: list[str],
    nodes_by_id: dict[str, ET.Element],
    report: MigrationReport,
) -> tuple[bool, float] | None:
    """Return legacy ``(follow_node_z, level_altitude)`` semantics."""
    tags = _tags(way)
    token = _element_token(way)
    altitudes: list[float] = []
    for ref in refs:
        node = nodes_by_id.get(ref)
        altitude = _node_altitude(node) if node is not None else None
        if altitude is None:
            return None
        altitudes.append(float(altitude))

    explicit_follow = tags.get("follow_path_altitude")
    if explicit_follow not in {None, ""}:
        follow_node_z = _bool_value(explicit_follow)
        if follow_node_z is None:
            report.unresolved.append(
                f"{token} has invalid follow_path_altitude={explicit_follow!r}"
            )
            return None
    elif str(tags.get("way_type", "")).strip().lower() == "vertiport_terminal":
        # Materialized from the retired corridor_type=vertiport_interface
        # label before the retired-tag drop pass.
        follow_node_z = True
    else:
        follow_node_z = bool(
            altitudes and max(altitudes) - min(altitudes) > 1e-6
        )

    raw_level = tags.get("altitude") or tags.get("corridor_altitude")
    if raw_level not in {None, ""}:
        level_altitude = _measurement_to_m(raw_level)
        if level_altitude is None:
            report.unresolved.append(
                f"{token} has invalid way-level altitude={raw_level!r}"
            )
            return None
    else:
        nonzero = [value for value in altitudes if abs(value) > 1e-6]
        if str(tags.get("way_type", "")).strip().lower() == "vertiport_terminal":
            level_altitude = max(nonzero) if nonzero else 0.0
        elif nonzero:
            level_altitude = nonzero[0]
        else:
            level_altitude = altitudes[0] if altitudes else 0.0
    return bool(follow_node_z), float(level_altitude)


def _next_negative_node_id(root: ET.Element) -> int:
    ids: list[int] = []
    for node in root.findall("node"):
        try:
            ids.append(int(str(node.get("id") or "")))
        except ValueError:
            continue
    return min([0, *ids]) - 1


def _insert_vertical_waypoint(
    root: ET.Element,
    way: ET.Element,
    vertiport: ET.Element,
    *,
    node_id: str,
    altitude_m: float,
    role: str,
    root_insert_index: int,
) -> tuple[ET.Element, int]:
    attributes = {
        "id": node_id,
        "visible": str(vertiport.get("visible") or "true"),
        "lat": str(vertiport.get("lat")),
        "lon": str(vertiport.get("lon")),
    }
    if vertiport.get("action"):
        attributes["action"] = str(vertiport.get("action"))
    new_node = ET.Element("node", attributes)
    for key, value in (
        ("airspace", "yes"),
        ("altitude", _format_number(altitude_m)),
        ("node_type", "waypoint"),
    ):
        ET.SubElement(new_node, "tag", {"k": key, "v": value})
    root.insert(root_insert_index, new_node)

    children = list(way)
    nd_indices = [index for index, child in enumerate(children) if child.tag == "nd"]
    if role == "departure":
        insert_at = nd_indices[0] + 1
    else:
        insert_at = nd_indices[-1]
    way.insert(insert_at, ET.Element("nd", {"ref": node_id}))
    return new_node, root_insert_index + 1


def _materialize_legacy_level_geometry(
    root: ET.Element,
    corridor_ways: list[ET.Element],
    nodes_by_id: dict[str, ET.Element],
    report: MigrationReport,
) -> None:
    """Materialize level-flight overrides and endpoint vertical legs in OSM."""
    modes: list[tuple[ET.Element, list[str], bool, float]] = []
    follow_node_refs: set[str] = set()
    level_requirements: dict[str, list[tuple[str, float]]] = defaultdict(list)

    for way in corridor_ways:
        refs = [
            str(nd.get("ref") or "").strip()
            for nd in way.findall("nd")
            if str(nd.get("ref") or "").strip()
        ]
        if len(refs) < 2:
            continue
        mode = _legacy_way_geometry_mode(way, refs, nodes_by_id, report)
        if mode is None:
            continue
        follow_node_z, level_altitude = mode
        modes.append((way, refs, follow_node_z, level_altitude))
        if follow_node_z:
            follow_node_refs.update(refs)
            continue
        for ref in refs:
            node = nodes_by_id.get(ref)
            if node is None or _tags(node).get("node_type", "").strip().lower() == "vertiport":
                continue
            level_requirements[ref].append((_element_token(way), level_altitude))

    for ref, requirements in level_requirements.items():
        desired_values = sorted({round(value, 9) for _, value in requirements})
        if len(desired_values) > 1:
            detail = ", ".join(f"{token}={value:g}" for token, value in requirements)
            report.unresolved.append(
                f"{_node_token(nodes_by_id, ref)} has conflicting legacy "
                f"level-flight altitudes: {detail}"
            )
            continue
        node = nodes_by_id[ref]
        current = _node_altitude(node)
        desired = float(desired_values[0])
        if current is None:
            continue
        if ref in follow_node_refs and abs(current - desired) > 1e-6:
            report.unresolved.append(
                f"{_node_token(nodes_by_id, ref)} must remain at {current:g} m for a "
                "node-following corridor "
                f"but a level-flight corridor requires {desired:g} m; split/migrate the "
                "shared geometry manually"
            )
            continue
        if abs(current - desired) > 1e-6:
            value = _format_number(desired)
            _set_tag(node, "altitude", value)
            report.altitude_updates.append(
                (_node_token(nodes_by_id, ref), value, "legacy level-flight way altitude")
            )

    if report.unresolved:
        return

    next_node_id = _next_negative_node_id(root)
    first_way = next(
        (index for index, child in enumerate(list(root)) if child.tag == "way"),
        len(list(root)),
    )
    root_insert_index = first_way
    for way, refs, follow_node_z, level_altitude in modes:
        if follow_node_z:
            continue
        endpoint_specs = (
            (refs[0], "departure"),
            (refs[-1], "arrival"),
        )
        for ref, role in endpoint_specs:
            vertiport = nodes_by_id.get(ref)
            if vertiport is None:
                continue
            if _tags(vertiport).get("node_type", "").strip().lower() != "vertiport":
                continue
            ground_altitude = _node_altitude(vertiport)
            if ground_altitude is None or abs(ground_altitude - level_altitude) <= 1e-6:
                continue
            node_id = str(next_node_id)
            next_node_id -= 1
            new_node, root_insert_index = _insert_vertical_waypoint(
                root,
                way,
                vertiport,
                node_id=node_id,
                altitude_m=level_altitude,
                role=role,
                root_insert_index=root_insert_index,
            )
            nodes_by_id[node_id] = new_node
            node_ordinal = root.findall("node").index(new_node) + 1
            report.vertical_waypoints_added.append(
                (_element_token(way), f"node #{node_ordinal}", role)
            )


def _extract_strategy_tags(
    element: ET.Element,
    mapping: dict[str, str],
    report: MigrationReport,
) -> None:
    parameters: dict[str, str] = {}
    token = _element_token(element)
    element_id = _semantic_id(element)

    for tag in list(element.findall("tag")):
        key = str(tag.get("k") or "")
        value = str(tag.get("v") or "")
        target = mapping.get(key)
        if target is not None:
            previous = parameters.get(target)
            if previous is not None and previous != value:
                report.unresolved.append(
                    f"{token} has conflicting aliases for {target}: {previous!r} and {value!r}"
                )
            else:
                parameters[target] = value
            element.remove(tag)
            report.strategy_tags_removed.append((token, key, value))
        elif key in UNMAPPED_STRATEGY_TAGS:
            element.remove(tag)
            report.unmapped_strategy_tags.append(
                (token, key, value, UNMAPPED_STRATEGY_TAGS[key])
            )
        elif key in OPERATION_STRATEGY_TAGS:
            _record_unresolved(
                report,
                f"{token} operation-strategy tag {key!r} cannot be mapped safely "
                f"on a {element.tag} element",
            )

    if parameters:
        if not element_id:
            report.unresolved.append(
                f"{token} has operation-rule tags but no semantic ID for an override"
            )
        else:
            report.overrides.append(StrategyOverride(element_id, parameters))


def _next_negative_way_id(root: ET.Element) -> int:
    ids: list[int] = []
    for way in root.findall("way"):
        try:
            ids.append(int(str(way.get("id") or "")))
        except ValueError:
            continue
    return min([0, *ids]) - 1


def _split_way_refs(
    refs: list[str],
    nodes_by_id: dict[str, ET.Element],
    ref_use_counts: dict[str, int],
) -> list[list[str]]:
    """Group a corridor way's nd refs at every topology split boundary.

    Mirrors the split rule the simulator loader used to apply at load time:
    a group ends at the last ref, at a node shared with another corridor way,
    at an access-controlled (intersection) node, at a diverging point, or at
    a vertiport.
    """
    split_groups: list[list[str]] = []
    current = [refs[0]]
    for ref in refs[1:]:
        current.append(ref)
        node = nodes_by_id.get(ref)
        node_type = (
            str(_tags(node).get("node_type", "")).strip().lower()
            if node is not None
            else ""
        )
        is_last = ref == refs[-1]
        is_shared = ref_use_counts.get(ref, 0) > 1
        is_boundary = node_type in {"intersection", "diverging_point", "vertiport"}
        if is_last or is_shared or is_boundary:
            split_groups.append(current)
            current = [ref]
    return split_groups


def _materialize_way_splits(root: ET.Element, report: MigrationReport) -> None:
    """Split corridor ways at interior topology boundaries into new ways.

    The simulator loader no longer splits ways at load time; each authored
    way must be exactly one corridor. When a way splits into N>1 segments the
    first segment retains the authored/generated base ``corridor_id`` and each
    later segment receives a fresh deterministic ``corridor_NNN`` ID. Route
    relations that referenced the original way are rewritten to reference the
    ordered segment sequence, and extracted element overrides are cloned so no
    migrated rule points at an element that disappeared during the split.
    """
    nodes_by_id = {
        str(node.get("id")): node
        for node in root.findall("node")
        if node.get("id") not in {None, ""}
    }
    corridor_ways = [way for way in root.findall("way") if _is_corridor_way(way)]
    ref_use_counts: dict[str, int] = defaultdict(int)
    refs_by_way: dict[ET.Element, list[str]] = {}
    for way in corridor_ways:
        refs = [
            str(nd.get("ref") or "").strip()
            for nd in way.findall("nd")
            if str(nd.get("ref") or "").strip()
        ]
        refs_by_way[way] = refs
        for ref in refs:
            ref_use_counts[ref] += 1

    next_way_id = _next_negative_way_id(root)
    semantic_ids_in_use = {
        value
        for element_kind, id_tag in SEMANTIC_ID_TAG_BY_KIND.items()
        for element in root.findall(element_kind)
        for value in [str(_tags(element).get(id_tag) or "").strip()]
        if value
    }
    next_corridor_index = 1

    def next_corridor_id() -> str:
        nonlocal next_corridor_index
        while True:
            candidate = f"corridor_{next_corridor_index:03d}"
            next_corridor_index += 1
            if candidate not in semantic_ids_in_use:
                semantic_ids_in_use.add(candidate)
                return candidate

    children = list(root)
    for way in corridor_ways:
        refs = refs_by_way[way]
        if len(refs) < 2:
            continue
        split_groups = _split_way_refs(refs, nodes_by_id, ref_use_counts)
        if len(split_groups) <= 1:
            continue
        token = _element_token(way)
        base_id = str(_tags(way).get("corridor_id") or "").strip()
        if not base_id:
            _record_unresolved(report, f"{token} has no corridor_id before splitting")
            continue
        segment_corridor_ids = [base_id] + [
            next_corridor_id() for _ in split_groups[1:]
        ]
        source_tags = [
            (str(tag.get("k") or ""), str(tag.get("v") or ""))
            for tag in way.findall("tag")
            if tag.get("k")
        ]
        way_index = children.index(way)
        new_way_ids: list[str] = []
        for segment_idx, segment_refs in enumerate(split_groups):
            new_id = str(next_way_id)
            next_way_id -= 1
            new_way_ids.append(new_id)
            attributes = {"id": new_id, "visible": str(way.get("visible") or "true")}
            if way.get("action"):
                attributes["action"] = str(way.get("action"))
            new_way = ET.Element("way", attributes)
            for ref in segment_refs:
                ET.SubElement(new_way, "nd", {"ref": ref})
            segment_corridor_id = segment_corridor_ids[segment_idx]
            wrote_corridor_id = False
            for key, value in source_tags:
                if key == "corridor_id":
                    value = segment_corridor_id
                    wrote_corridor_id = True
                ET.SubElement(new_way, "tag", {"k": key, "v": value})
            if not wrote_corridor_id:
                ET.SubElement(new_way, "tag", {"k": "corridor_id", "v": segment_corridor_id})
            root.insert(way_index + segment_idx, new_way)
            children.insert(way_index + segment_idx, new_way)
        root.remove(way)
        children.remove(way)
        report.ways_split.append((token, base_id, len(split_groups)))
        report._split_corridor_ids[base_id] = list(segment_corridor_ids)

        base_overrides = [
            override for override in report.overrides if override.element_id == base_id
        ]
        for segment_corridor_id in segment_corridor_ids[1:]:
            report.overrides.extend(
                StrategyOverride(segment_corridor_id, dict(override.parameters))
                for override in base_overrides
            )

        old_ref = str(way.get("id") or "")
        for relation in root.findall("relation"):
            members = list(relation.findall("member"))
            for member in members:
                if str(member.get("type") or "") != "way":
                    continue
                if str(member.get("ref") or "") != old_ref:
                    continue
                member_index = list(relation).index(member)
                role = str(member.get("role") or "")
                relation.remove(member)
                for offset, new_id in enumerate(new_way_ids):
                    attributes = {"type": "way", "ref": new_id}
                    if role:
                        attributes["role"] = role
                    relation.insert(member_index + offset, ET.Element("member", attributes))


def _reject_strategy_tags_on_unloaded_element(
    element: ET.Element,
    report: MigrationReport,
) -> None:
    strategy_tags = sorted(set(_tags(element)) & OPERATION_STRATEGY_TAGS)
    if strategy_tags:
        _record_unresolved(
            report,
            f"{_element_token(element)} is not a Simulation Core network element; "
            f"cannot safely migrate operation-strategy tag(s): {', '.join(strategy_tags)}",
        )


def _validate_strict_output_contract(root: ET.Element, report: MigrationReport) -> None:
    """Ensure a reported-success tree satisfies the strict loader boundary."""

    semantic_id_owners: dict[str, str] = {}
    required_identity_elements = {
        element for element, _id_tag, _prefix in _network_identity_elements(root)
    }
    for element_kind in ("node", "way", "relation"):
        id_tag = SEMANTIC_ID_TAG_BY_KIND[element_kind]
        structural_id_owners: dict[str, str] = {}
        for element in root.findall(element_kind):
            raw_id = str(element.get("id") or "").strip()
            previous_owner = structural_id_owners.get(raw_id) if raw_id else None
            if previous_owner is not None:
                _record_unresolved(
                    report,
                    f"duplicate OSM {element_kind} structural ID on {previous_owner} "
                    f"and {_element_token(element)}",
                )
            if raw_id:
                structural_id_owners[raw_id] = _element_token(element)
            identity_tags = [
                tag
                for tag in element.findall("tag")
                if str(tag.get("k") or "") in set(SEMANTIC_ID_TAG_BY_KIND.values())
            ]
            misplaced = sorted(
                {
                    str(tag.get("k") or "")
                    for tag in identity_tags
                    if str(tag.get("k") or "") != id_tag
                }
            )
            if misplaced:
                _record_unresolved(
                    report,
                    f"{_element_token(element)} carries identity tag(s) for another "
                    f"element kind: {misplaced}; expected only {id_tag}",
                )
            if sum(1 for tag in identity_tags if tag.get("k") == id_tag) > 1:
                _record_unresolved(
                    report,
                    f"{_element_token(element)} carries duplicate {id_tag} tags",
                )
            semantic_id = str(_tags(element).get(id_tag) or "").strip()
            if element in required_identity_elements and not semantic_id:
                _record_unresolved(
                    report,
                    f"{_element_token(element)} requires semantic {id_tag}",
                )
            if semantic_id and is_legacy_raw_derived_semantic_id(semantic_id):
                _record_unresolved(
                    report,
                    f"{_element_token(element)} retains a legacy raw-derived {id_tag}",
                )
            if semantic_id:
                owner = _element_token(element)
                previous = semantic_id_owners.get(semantic_id)
                if previous is not None:
                    id_description = (
                        "legacy raw-derived semantic ID"
                        if is_legacy_raw_derived_semantic_id(semantic_id)
                        else f"semantic ID {semantic_id!r}"
                    )
                    _record_unresolved(
                        report,
                        f"duplicate OSM {id_description}: {previous} and {owner}",
                    )
                else:
                    semantic_id_owners[semantic_id] = owner

            element_tags = _tags(element)
            if element_kind == "node" and element_tags.get("node_type"):
                node_type = str(element_tags["node_type"]).strip()
                if node_type not in CANONICAL_NODE_TYPES:
                    _record_unresolved(
                        report,
                        f"{_element_token(element)} has unsupported node_type {node_type!r}",
                    )
            (
                strategy_tags,
                geometry_tags,
                static_alias_tags,
                retired_tags,
                legacy_id_target,
            ) = forbidden_network_tags(
                _tags(element),
                element_kind=element_kind,
            )
            if (
                strategy_tags
                or geometry_tags
                or static_alias_tags
                or retired_tags
                or legacy_id_target
            ):
                details = []
                if strategy_tags:
                    details.append(f"operation_strategy={strategy_tags}")
                if geometry_tags:
                    details.append(f"legacy_geometry={geometry_tags}")
                if static_alias_tags:
                    details.append(f"static_aliases={static_alias_tags}")
                if retired_tags:
                    details.append(f"retired_tags={retired_tags}")
                if legacy_id_target:
                    details.append(f"legacy shared-ID tag (rename to {legacy_id_target})")
                _record_unresolved(
                    report,
                    f"{_element_token(element)} still contains strict-loader-rejected "
                    + ", ".join(details),
                )

    nodes_by_id = {
        str(node.get("id")): node
        for node in root.findall("node")
        if node.get("id") not in {None, ""}
    }
    corridor_refs_by_way: dict[str, list[str]] = {}
    for index, way in enumerate(root.findall("way")):
        tags = _tags(way)
        # Mirror the strict loader's ingestion gate on the migrated output.
        if not any(gate in tags for gate in AIRSPACE_WAY_GATE_TAGS):
            continue
        token = _element_token(way)
        nd_elements = list(way.findall("nd"))
        if len(nd_elements) < 2:
            _record_unresolved(
                report,
                f"{token} must contain at least two nd refs",
            )
            continue

        refs = []
        for position, nd in enumerate(nd_elements):
            ref = str(nd.get("ref") or "").strip()
            if not ref:
                _record_unresolved(
                    report,
                    f"{token} waypoint #{position + 1} has no structural reference",
                )
            else:
                refs.append(ref)
        missing_positions = [
            position + 1
            for position, ref in enumerate(refs)
            if ref not in nodes_by_id
        ]
        if missing_positions:
            _record_unresolved(
                report,
                f"{token} references missing node(s) at waypoint position(s) "
                + ", ".join(str(position) for position in missing_positions),
            )
        way_id = str(way.get("id") or "").strip()
        if way_id and len(refs) == len(nd_elements) and not missing_positions:
            corridor_refs_by_way[way_id] = refs

        nominal_speed = tags.get("nominal_speed")
        if nominal_speed not in {None, ""}:
            speed = parse_measurement_m(nominal_speed)
            if speed is None or speed <= 0.0:
                _record_unresolved(
                    report,
                    f"{token} requires nominal_speed to be a complete finite value > 0",
                )
        geofencing_buffer = tags.get("geofencing_buffer")
        if geofencing_buffer not in {None, ""}:
            buffer_m = parse_measurement_m(geofencing_buffer)
            if buffer_m is None or buffer_m < 0.0:
                _record_unresolved(
                    report,
                    f"{token} requires geofencing_buffer to be a complete finite value >= 0",
                )

        for ref in refs:
            node = nodes_by_id.get(ref)
            if node is None:
                continue
            for coordinate in ("lat", "lon"):
                raw_value = node.get(coordinate)
                try:
                    value = float(raw_value) if raw_value is not None and str(raw_value).strip() else None
                except (TypeError, ValueError):
                    value = None
                if value is None or not math.isfinite(value):
                    _record_unresolved(
                        report,
                        f"{_element_token(node)} requires a finite explicit {coordinate}",
                    )
            altitude = _node_altitude(node)
            if altitude is None or not math.isfinite(altitude):
                _record_unresolved(
                    report,
                    f"{_element_token(node)} requires a finite explicit altitude",
                )
            node_tags = _tags(node)
            pad_count = node_tags.get("pad_count")
            if pad_count not in {None, ""} and parse_positive_integer(pad_count) is None:
                _record_unresolved(
                    report,
                    f"{_element_token(node)} requires pad_count to be a positive integer",
                )
            smoothing_weight = node_tags.get("smoothing_weight")
            if smoothing_weight not in {None, ""}:
                weight = parse_finite_float(smoothing_weight)
                if weight is None or weight <= 0.0:
                    _record_unresolved(
                        report,
                        f"{_element_token(node)} requires smoothing_weight to be finite and > 0",
                    )
            smoothing_anchor = node_tags.get("smoothing_anchor")
            if (
                smoothing_anchor not in {None, ""}
                and parse_canonical_bool(smoothing_anchor) is None
            ):
                _record_unresolved(
                    report,
                    f"{_element_token(node)} requires smoothing_anchor to be exactly "
                    "'true' or 'false'",
                )

    route_labels: set[str] = set()
    for relation in root.findall("relation"):
        tags = _tags(relation)
        # The OUTPUT contract is canonical-only: the rewrite pass has already
        # turned every recognised legacy gate into type=air_route, so a relation
        # still spelling the retired public OSM type is a migration failure
        # rather than a route to validate.
        if tags.get("type") == LEGACY_ROUTE_RELATION_TYPE:
            _record_unresolved(
                report,
                f"{_element_token(relation)} retains the retired "
                f"'type={LEGACY_ROUTE_RELATION_TYPE}' gate; the canonical "
                f"route relation type is '{ROUTE_RELATION_TYPE}'",
            )
            continue
        if tags.get("type") != ROUTE_RELATION_TYPE:
            continue
        label = str(tags.get("route_id") or "").strip()
        route_token = _element_token(relation)
        if not label:
            _record_unresolved(report, f"{route_token} requires route_id")
            continue
        if label in route_labels:
            _record_unresolved(
                report,
                f"duplicate route_id across route relations, including {route_token}",
            )
        route_labels.add(label)

        members = list(relation.findall("member"))
        if not members:
            _record_unresolved(report, f"{route_token} has no corridor members")
            continue
        member_way_ids = []
        for position, member in enumerate(members):
            member_type = str(member.get("type") or "").strip()
            member_ref = str(member.get("ref") or "").strip()
            if member_type != "way" or not member_ref:
                _record_unresolved(
                    report,
                    f"{route_token} member #{position + 1} must reference a corridor way",
                )
                continue
            member_way_ids.append(member_ref)
        missing_member_positions = [
            position + 1
            for position, way_id in enumerate(member_way_ids)
            if way_id not in corridor_refs_by_way
        ]
        if missing_member_positions:
            _record_unresolved(
                report,
                f"{route_token} references missing or non-corridor member(s) at "
                "position(s) "
                + ", ".join(str(position) for position in missing_member_positions),
            )
            continue
        connected = all(
            corridor_refs_by_way[upstream][-1] == corridor_refs_by_way[downstream][0]
            for upstream, downstream in zip(member_way_ids, member_way_ids[1:])
        )
        if not member_way_ids or not connected:
            _record_unresolved(
                report,
                f"{route_token} is not a consecutive corridor chain",
            )
            continue
        route_node_refs = list(corridor_refs_by_way[member_way_ids[0]])
        for way_id in member_way_ids[1:]:
            route_node_refs.extend(corridor_refs_by_way[way_id][1:])
        interior_vertiports = [
            _element_token(nodes_by_id[ref])
            for ref in route_node_refs[1:-1]
            if str(_tags(nodes_by_id[ref]).get("node_type") or "").strip().lower()
            == "vertiport"
        ]
        if interior_vertiports:
            _record_unresolved(
                report,
                f"{route_token} contains interior vertiport(s) "
                f"{interior_vertiports}; split it into route legs",
            )


def migrate_tree(
    tree: ET.ElementTree,
    *,
    default_altitude_m: float | None = None,
    vertiport_altitude_m: float = 0.0,
) -> MigrationReport:
    """Migrate an already-parsed OSM tree and return a detailed report."""
    root = tree.getroot()
    if root.tag != "osm":
        raise ValueError(f"expected <osm> root, found <{root.tag}>")

    _index_document_elements(root)
    report = MigrationReport()

    # The structural class is authored explicitly from here on. This must run
    # BEFORE the retired-tag drop pass: it is the last reader of the retired
    # corridor_type label, whose vertiport_interface value it materializes as
    # way_type=vertiport_terminal.
    _materialize_way_classification(root, report)

    for element_kind in ("node", "way", "relation"):
        for element in root.findall(element_kind):
            _rename_identity_tag(element, report)
            _rename_static_aliases(element, report)
            _rename_static_value_aliases(element, report)
            _canonicalize_route_relation_type(element, report)
            _drop_retired_tags(element, report)

    # Establish stable domain identities before any strategy extraction or
    # topology rewrite.  Legacy raw-derived values are migration inputs, not
    # canonical semantic IDs.
    _ensure_semantic_ids(root, report)

    nodes_by_id = {
        str(node.get("id")): node
        for node in root.findall("node")
        if node.get("id") is not None
    }
    corridor_ways = [way for way in root.findall("way") if _is_corridor_way(way)]
    incident_altitudes, referenced_nodes = _collect_incident_way_altitudes(corridor_ways)

    for ref in sorted(referenced_nodes):
        node = nodes_by_id.get(ref)
        if node is None:
            _record_unresolved(
                report,
                "corridor geometry contains a structural link to a missing node",
            )
            continue
        _resolve_missing_altitude(
            node,
            incident_altitudes.get(ref, []),
            default_altitude_m=default_altitude_m,
            vertiport_altitude_m=vertiport_altitude_m,
            report=report,
        )

    _materialize_legacy_level_geometry(root, corridor_ways, nodes_by_id, report)
    # The level-flight migration may insert new vertical waypoint nodes.
    _ensure_semantic_ids(root, report)

    loadable_corridor_ways = {
        way
        for way in root.findall("way")
        if any(gate in _tags(way) for gate in AIRSPACE_WAY_GATE_TAGS)
    }
    loadable_node_refs = {
        str(nd.get("ref") or "").strip()
        for way in loadable_corridor_ways
        for nd in way.findall("nd")
        if str(nd.get("ref") or "").strip()
    }
    for node in root.findall("node"):
        if str(node.get("id") or "") in loadable_node_refs:
            _extract_strategy_tags(node, NODE_STRATEGY_TAGS, report)
        else:
            _reject_strategy_tags_on_unloaded_element(node, report)

    for way in root.findall("way"):
        if way in loadable_corridor_ways:
            _extract_strategy_tags(way, WAY_STRATEGY_TAGS, report)
        else:
            _reject_strategy_tags_on_unloaded_element(way, report)

    for relation in root.findall("relation"):
        _reject_strategy_tags_on_unloaded_element(relation, report)

    for way in corridor_ways:
        token = _element_token(way)
        for tag in list(way.findall("tag")):
            key = str(tag.get("k") or "")
            value = str(tag.get("v") or "")
            if key in LEGACY_GEOMETRY_FLAGS:
                way.remove(tag)
                report.geometry_tags_removed.append((token, key, value))
            elif key in WAY_ALTITUDE_TAGS:
                way.remove(tag)
                report.way_altitude_tags_removed.append((token, key, value))

    if not report.unresolved:
        _materialize_way_splits(root, report)

    _validate_strict_output_contract(root, report)
    return report


def _local_name(tag: object) -> str:
    return str(tag or "").rsplit("}", 1)[-1]


def _with_local_name(tag: object, local_name: str) -> str:
    text = str(tag or "")
    if text.startswith("{") and "}" in text:
        return text.split("}", 1)[0] + "}" + local_name
    return local_name


def _combined_rewrites(
    report: MigrationReport,
    *element_kinds: str,
) -> dict[str, str]:
    combined: dict[str, str] = {}
    for element_kind in element_kinds:
        for old_id, new_id in report._id_rewrites_by_kind[element_kind].items():
            previous = combined.get(old_id)
            if previous is not None and previous != new_id:
                raise ValueError(
                    "a legacy ID maps to multiple domain elements; resolve the source "
                    "identity collision before rewriting sidecars"
                )
            combined[old_id] = new_id
    return combined


def _rewrite_scalar_text(element: ET.Element, rewrites: dict[str, str]) -> int:
    current = str(element.text or "").strip()
    replacement = rewrites.get(current)
    if replacement is None or replacement == current:
        return 0
    leading = str(element.text or "")[: len(str(element.text or "")) - len(str(element.text or "").lstrip())]
    trailing = str(element.text or "")[len(str(element.text or "").rstrip()) :]
    element.text = f"{leading}{replacement}{trailing}"
    return 1


def _rewrite_delimited_text(element: ET.Element, rewrites: dict[str, str]) -> int:
    text = str(element.text or "")
    parts = re.split(r"([,;])", text)
    changes = 0
    for index in range(0, len(parts), 2):
        token = parts[index]
        stripped = token.strip()
        replacement = rewrites.get(stripped)
        if replacement is None or replacement == stripped:
            continue
        leading = token[: len(token) - len(token.lstrip())]
        trailing = token[len(token.rstrip()) :]
        parts[index] = f"{leading}{replacement}{trailing}"
        changes += 1
    if changes:
        element.text = "".join(parts)
    return changes


# Legacy demand sections and the record element they contained. Demand is now
# authored as ONE <flows> list of attribute-style <flow> rows.
_LEGACY_DEMAND_SECTIONS = {
    "od_demand": "od_pair",
    "route_demand": "route",
}
_LEGACY_DEMAND_FIELD_RENAMES = {
    "origin_object_id": "origin",
    "destination_object_id": "destination",
    "route_object_id": "route_id",
}


def _canonical_demand_fields(fields: dict[str, str]) -> dict[str, str]:
    """Apply the retired shared-ID renames to one demand record's fields."""

    canonical: dict[str, str] = {}
    for key, value in fields.items():
        target = _LEGACY_DEMAND_FIELD_RENAMES.get(key, key)
        previous = canonical.get(target)
        if previous is not None and previous.strip() != str(value).strip():
            raise ValueError(
                f"demand entry has conflicting legacy shared-ID and {target} values"
            )
        canonical[target] = str(value)
    return canonical


def _reshape_demand_flows(root: ET.Element) -> int:
    """Convert legacy ``<od_demand>``/``<route_demand>`` sections into ``<flows>``.

    A flow declares its path exactly one way, so a converted route record drops
    its ``origin``/``destination``: the route already carries its endpoints.
    """

    sections = [
        (index, element)
        for index, element in enumerate(list(root))
        if _local_name(element.tag) in _LEGACY_DEMAND_SECTIONS
    ]
    if not sections:
        # Already flow-shaped: only the retired field spellings need renaming.
        changes = 0
        for flow in _demand_flow_elements(root):
            fields = {_local_name(key): value for key, value in flow.attrib.items()}
            canonical = _canonical_demand_fields(fields)
            if canonical != fields:
                flow.attrib.clear()
                flow.attrib.update(canonical)
                changes += 1
        return changes

    flows = next(
        (element for element in list(root) if _local_name(element.tag) == "flows"),
        None,
    )
    if flows is None:
        flows = ET.Element(_with_local_name(root.tag, "flows"))
        root.insert(sections[0][0], flows)

    changes = 0
    for _index, section in sections:
        record_tag = _LEGACY_DEMAND_SECTIONS[_local_name(section.tag)]
        is_route_section = record_tag == "route"
        for record in list(section):
            if _local_name(record.tag) != record_tag:
                continue
            fields = {_local_name(key): value for key, value in record.attrib.items()}
            for child in list(record):
                fields[_local_name(child.tag)] = str(child.text or "").strip()
            fields = _canonical_demand_fields(fields)
            if is_route_section:
                # The route defines the endpoints; a route flow never repeats
                # them (origin/destination alongside route_id is ambiguous).
                fields.pop("origin", None)
                fields.pop("destination", None)
            flow = ET.SubElement(flows, _with_local_name(root.tag, "flow"))
            for key, value in fields.items():
                flow.set(key, value)
            changes += 1
        root.remove(section)
        changes += 1
    return changes


def _demand_flow_elements(root: ET.Element) -> list[ET.Element]:
    return [
        record
        for section in list(root)
        if _local_name(section.tag) == "flows"
        for record in list(section)
        if _local_name(record.tag) == "flow"
    ]


def _rewrite_demand_flow_attribute(
    flow: ET.Element,
    name: str,
    rewrites: dict[str, str],
    *,
    delimited: bool = False,
) -> int:
    key = next((key for key in flow.attrib if _local_name(key) == name), None)
    if key is None:
        return 0
    text = str(flow.get(key) or "")
    if not delimited:
        replacement = rewrites.get(text.strip())
        if replacement is None or replacement == text.strip():
            return 0
        flow.set(key, replacement)
        return 1
    parts = re.split(r"([,;])", text)
    changes = 0
    for index in range(0, len(parts), 2):
        token = parts[index]
        stripped = token.strip()
        replacement = rewrites.get(stripped)
        if replacement is None or replacement == stripped:
            continue
        leading = token[: len(token) - len(token.lstrip())]
        trailing = token[len(token.rstrip()) :]
        parts[index] = f"{leading}{replacement}{trailing}"
        changes += 1
    if changes:
        flow.set(key, "".join(parts))
    return changes


def rewrite_demand_sidecar(
    tree: ET.ElementTree,
    report: MigrationReport,
) -> int:
    """Migrate a demand sidecar to the canonical ``<flows>`` shape and rewrite
    the Editor-approved demand identity fields."""

    node_rewrites = _combined_rewrites(report, "node")
    route_rewrites = _combined_rewrites(report, "relation")
    root = tree.getroot()
    if _local_name(root.tag) != "demand_config":
        raise ValueError("demand sidecar root must be <demand_config>")

    changes = _reshape_demand_flows(root)
    for flow in _demand_flow_elements(root):
        changes += _rewrite_demand_flow_attribute(flow, "origin", node_rewrites)
        changes += _rewrite_demand_flow_attribute(flow, "destination", node_rewrites)
        changes += _rewrite_demand_flow_attribute(flow, "route_id", route_rewrites)
        changes += _rewrite_demand_flow_attribute(
            flow, "route_ids", route_rewrites, delimited=True
        )

    for flow in _demand_flow_elements(root):
        for key, value in flow.attrib.items():
            name = _local_name(key)
            if name in {"origin", "destination", "route_id"}:
                if is_legacy_raw_derived_semantic_id(str(value).strip()):
                    raise ValueError(
                        f"demand {name} retains a legacy raw-derived ID after rewrite"
                    )
            elif name == "route_ids":
                for token in re.split(r"[,;]", str(value)):
                    if is_legacy_raw_derived_semantic_id(token.strip()):
                        raise ValueError(
                            "demand route_ids retains a legacy raw-derived ID after rewrite"
                        )
    return changes


def _strategy_override_id(element: ET.Element) -> str:
    values = [
        str(value or "").strip()
        for key, value in element.attrib.items()
        if _local_name(key) == "element_id"
    ]
    values.extend(
        str(child.text or "").strip()
        for child in list(element)
        if _local_name(child.tag) == "element_id"
    )
    nonempty = {value for value in values if value}
    if len(nonempty) > 1:
        raise ValueError(
            "operation-strategy override has conflicting element_id attribute/child values"
        )
    return next(iter(nonempty), "")


def _normalize_legacy_strategy_override_ids(root: ET.Element) -> int:
    """Rename retired shared-ID override fields without exposing their values."""

    changes = 0
    for element in root.iter():
        if _local_name(element.tag) != "element":
            continue
        canonical_attributes = [
            (key, str(value or "").strip())
            for key, value in element.attrib.items()
            if _local_name(key) == "element_id"
        ]
        legacy_attributes = [
            (key, str(value or "").strip())
            for key, value in element.attrib.items()
            if _local_name(key) == "object_id"
        ]
        canonical_children = [
            child for child in list(element) if _local_name(child.tag) == "element_id"
        ]
        legacy_children = [
            child for child in list(element) if _local_name(child.tag) == "object_id"
        ]
        if not legacy_attributes and not legacy_children:
            continue
        values = {
            value for _key, value in [*canonical_attributes, *legacy_attributes] if value
        }
        values.update(
            str(child.text or "").strip()
            for child in [*canonical_children, *legacy_children]
            if str(child.text or "").strip()
        )
        if len(values) > 1:
            raise ValueError(
                "operation-strategy override has conflicting legacy shared-ID and "
                "element_id values"
            )
        resolved = next(iter(values), "")

        for key, _value in legacy_attributes:
            del element.attrib[key]
            if not canonical_attributes:
                element.set(_with_local_name(key, "element_id"), resolved)
                canonical_attributes.append((_with_local_name(key, "element_id"), resolved))
            changes += 1
        for child in legacy_children:
            if canonical_children:
                element.remove(child)
            else:
                child.tag = _with_local_name(child.tag, "element_id")
                child.text = resolved
                canonical_children.append(child)
            changes += 1
    return changes


def _set_strategy_override_id(element: ET.Element, element_id: str) -> None:
    found = False
    for key in list(element.attrib):
        if _local_name(key) == "element_id":
            element.set(key, element_id)
            found = True
    for child in list(element):
        if _local_name(child.tag) == "element_id":
            child.text = element_id
            found = True
    if not found:
        child = ET.Element(_with_local_name(element.tag, "element_id"))
        element.insert(0, child)
        child.text = element_id


def _strategy_override_elements(root: ET.Element) -> list[ET.Element]:
    return [
        element
        for element in root.iter()
        if _local_name(element.tag) == "element" and _strategy_override_id(element)
    ]


def _ensure_strategy_override_container(root: ET.Element) -> ET.Element:
    tactical = next(
        (element for element in root.iter() if _local_name(element.tag) == "tactical"),
        None,
    )
    if tactical is None:
        tactical = ET.SubElement(root, _with_local_name(root.tag, "tactical"))
    container = next(
        (
            child
            for child in list(tactical)
            if _local_name(child.tag) == "element_overrides"
        ),
        None,
    )
    if container is None:
        container = ET.SubElement(
            tactical,
            _with_local_name(tactical.tag, "element_overrides"),
        )
    return container


def rewrite_operation_strategy_sidecar(
    tree: ET.ElementTree,
    report: MigrationReport,
) -> int:
    """Rewrite/clone IDs without discarding any existing strategy content."""

    root = tree.getroot()
    if _local_name(root.tag) != "operation_strategy":
        raise ValueError("operation-strategy sidecar root must be <operation_strategy>")
    element_rewrites = _combined_rewrites(report, "node", "way", "relation")
    node_rewrites = _combined_rewrites(report, "node")
    route_rewrites = _combined_rewrites(report, "relation")
    changes = _normalize_legacy_strategy_override_ids(root)

    for override in _strategy_override_elements(root):
        current = _strategy_override_id(override)
        replacement = element_rewrites.get(current)
        if replacement is not None and replacement != current:
            _set_strategy_override_id(override, replacement)
            changes += 1

    for element in root.iter():
        local_name = _local_name(element.tag)
        if local_name in {"origin", "destination"}:
            changes += _rewrite_scalar_text(element, node_rewrites)
        elif local_name == "route_id":
            changes += _rewrite_scalar_text(element, route_rewrites)
        elif local_name in {"priority_node_ids", "medical_priority_od_node_ids"}:
            changes += _rewrite_delimited_text(element, node_rewrites)

    parent_by_child = {
        child: parent for parent in root.iter() for child in list(parent)
    }
    existing_ids = {
        _strategy_override_id(element) for element in _strategy_override_elements(root)
    }
    for override in list(_strategy_override_elements(root)):
        base_id = _strategy_override_id(override)
        segment_ids = report._split_corridor_ids.get(base_id, [])
        parent = parent_by_child.get(override)
        if parent is None:
            continue
        insertion_index = list(parent).index(override) + 1
        for segment_id in segment_ids[1:]:
            if segment_id in existing_ids:
                continue
            clone = deepcopy(override)
            _set_strategy_override_id(clone, segment_id)
            parent.insert(insertion_index, clone)
            insertion_index += 1
            existing_ids.add(segment_id)
            changes += 1

    overrides_by_id: dict[str, ET.Element] = {}
    for element in _strategy_override_elements(root):
        element_id = _strategy_override_id(element)
        if element_id in overrides_by_id:
            raise ValueError(
                "operation strategy contains duplicate overrides for one semantic ID"
            )
        overrides_by_id[element_id] = element

    container = _ensure_strategy_override_container(root)
    for extracted in report.overrides:
        target = overrides_by_id.get(extracted.element_id)
        if target is None:
            target = ET.SubElement(container, _with_local_name(container.tag, "element"))
            _set_strategy_override_id(target, extracted.element_id)
            overrides_by_id[extracted.element_id] = target
            changes += 1
        existing_parameters = {
            _local_name(child.tag): child for child in list(target)
            if _local_name(child.tag) != "element_id"
        }
        for key, value in sorted(extracted.parameters.items()):
            current = existing_parameters.get(key)
            if current is not None:
                if str(current.text or "").strip() != str(value).strip():
                    raise ValueError(
                        f"operation strategy override {extracted.element_id!r} has a "
                        f"conflicting {key} value; no file was overwritten"
                    )
                continue
            child = ET.SubElement(target, _with_local_name(target.tag, key))
            child.text = str(value)
            changes += 1

    for override in _strategy_override_elements(root):
        if is_legacy_raw_derived_semantic_id(_strategy_override_id(override)):
            raise ValueError(
                "operation strategy retains a legacy raw-derived element_id after rewrite"
            )
    for element in root.iter():
        local_name = _local_name(element.tag)
        if local_name in {"origin", "destination", "route_id"}:
            if is_legacy_raw_derived_semantic_id(str(element.text or "").strip()):
                raise ValueError(
                    f"operation strategy {local_name} retains a legacy raw-derived ID "
                    "after rewrite"
                )
        elif local_name in {"priority_node_ids", "medical_priority_od_node_ids"}:
            for token in re.split(r"[,;]", str(element.text or "")):
                if is_legacy_raw_derived_semantic_id(token.strip()):
                    raise ValueError(
                        f"operation strategy {local_name} retains a legacy raw-derived "
                        "ID after rewrite"
                    )
    return changes


def _append_unmapped_strategy_audit(
    tree: ET.ElementTree,
    report: MigrationReport,
) -> int:
    if not report.unmapped_strategy_tags:
        return 0
    root = tree.getroot()
    root.append(
        ET.Comment(
            " Unmapped legacy tags are recorded below for migration audit only; "
            "they are not active operation-strategy fields. "
        )
    )
    for token, key, value, hint in report.unmapped_strategy_tags:
        audit = f" {token}: {key}={value}; {hint}. ".replace("--", "—")
        root.append(ET.Comment(audit))
    return len(report.unmapped_strategy_tags) + 1


def build_operation_strategy_tree(
    report: MigrationReport,
    *,
    strategy_id: str,
) -> ET.ElementTree:
    # A FRESH document is authored in the current schema: every value is an
    # attribute and nesting only groups (see the format decision recorded in
    # tools/check_conventions.py, RULE-6).  The other branch of the migration
    # -- normalizing a document that already exists in the pre-attribute form
    # -- necessarily still manipulates element text, and is exempted there.
    root = ET.Element("operation_strategy")
    root.set("strategy_id", strategy_id)
    root.set("schema_version", "2.0")
    tree = ET.ElementTree(root)
    _append_unmapped_strategy_audit(tree, report)

    tactical = ET.SubElement(root, "tactical")
    overrides_elem = ET.SubElement(tactical, "element_overrides")
    for override in report.overrides:
        element = ET.SubElement(overrides_elem, "element")
        element.set("element_id", override.element_id)
        for key, value in sorted(override.parameters.items()):
            element.set(key, value)
    return tree


def _atomic_write_xml_group(
    writes: list[tuple[ET.ElementTree, Path]],
) -> None:
    """Commit several XML files as one rollback-capable scenario transaction."""

    if not writes:
        return
    targets = [path.resolve() for _tree, path in writes]
    if len(set(targets)) != len(targets):
        raise ValueError("transaction XML targets must be distinct")

    staged: dict[Path, Path] = {}
    backups: dict[Path, Path | None] = {}
    committed: list[Path] = []
    retained_backups: set[Path] = set()
    try:
        for tree, target in zip((item[0] for item in writes), targets):
            target.parent.mkdir(parents=True, exist_ok=True)
            handle = tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=f".{target.name}.",
                suffix=".stage",
                dir=target.parent,
                delete=False,
            )
            stage = Path(handle.name)
            try:
                with handle:
                    tree.write(handle, encoding="utf-8", xml_declaration=True)
            except Exception:
                stage.unlink(missing_ok=True)
                raise
            staged[target] = stage

        for target in targets:
            if not target.exists():
                backups[target] = None
                continue
            handle = tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=f".{target.name}.",
                suffix=".backup",
                dir=target.parent,
                delete=False,
            )
            backup = Path(handle.name)
            handle.close()
            try:
                shutil.copy2(target, backup)
            except Exception:
                backup.unlink(missing_ok=True)
                raise
            backups[target] = backup

        for target in targets:
            os.replace(staged[target], target)
            committed.append(target)
    except Exception as exc:
        rollback_errors = []
        for target in reversed(committed):
            backup = backups.get(target)
            try:
                if backup is None:
                    target.unlink(missing_ok=True)
                else:
                    os.replace(backup, target)
                    backups[target] = None
            except Exception as rollback_exc:  # pragma: no cover - catastrophic FS failure
                rollback_errors.append(str(rollback_exc))
                if backup is not None and backup.exists():
                    retained_backups.add(backup)
        if rollback_errors:
            recovery_hint = ""
            if retained_backups:
                recovery_hint = "; manual recovery backup(s) retained at: " + ", ".join(
                    str(path) for path in sorted(retained_backups)
                )
            raise OSError(
                "scenario transaction failed and rollback was incomplete: "
                + "; ".join(rollback_errors)
                + recovery_hint
            ) from exc
        raise
    finally:
        for stage in staged.values():
            stage.unlink(missing_ok=True)
        for backup in backups.values():
            if backup is not None and backup not in retained_backups:
                backup.unlink(missing_ok=True)


def _parse_sidecar_xml(path: Path) -> ET.ElementTree:
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    return ET.parse(path, parser=parser)


def _config_input_element(root: ET.Element, *, create: bool) -> ET.Element | None:
    input_element = next(
        (child for child in list(root) if _local_name(child.tag) == "input"),
        None,
    )
    if input_element is None and create:
        input_element = ET.SubElement(root, _with_local_name(root.tag, "input"))
    return input_element


def _config_reference(tree: ET.ElementTree, field: str) -> str:
    input_element = _config_input_element(tree.getroot(), create=False)
    if input_element is None:
        return ""
    child = next(
        (candidate for candidate in list(input_element) if _local_name(candidate.tag) == field),
        None,
    )
    return str(child.text or "").strip() if child is not None else ""


def _set_config_reference(
    tree: ET.ElementTree,
    config_path: Path,
    field: str,
    sidecar_path: Path,
) -> bool:
    root = tree.getroot()
    if _local_name(root.tag) != "simulation_config":
        raise ValueError(
            f"{config_path} has <{root.tag}> root, expected <simulation_config>"
        )
    input_element = _config_input_element(root, create=True)
    child = next(
        (candidate for candidate in list(input_element) if _local_name(candidate.tag) == field),
        None,
    )
    if child is None:
        child = ET.SubElement(input_element, _with_local_name(input_element.tag, field))
    relative = Path(os.path.relpath(sidecar_path, config_path.parent)).as_posix()
    if str(child.text or "").strip() == relative:
        return False
    child.text = relative
    return True


def _referenced_path(config_path: Path, reference: str) -> Path | None:
    text = str(reference or "").strip()
    if not text:
        return None
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = config_path.parent / candidate
    return candidate.resolve()


def _automatic_config_sidecar(network: Path, filename: str) -> Path | None:
    if network.parent.name.lower() != "network":
        return None
    candidate = network.parent.parent / "config" / filename
    return candidate.resolve() if candidate.is_file() else None


def _print_report(report: MigrationReport, *, dry_run: bool) -> None:
    prefix = "[DRY RUN] " if dry_run else ""
    print(f"{prefix}altitudes materialized: {len(report.altitude_updates)}")
    print(f"{prefix}vertical waypoints inserted: {len(report.vertical_waypoints_added)}")
    print(f"{prefix}operation-rule tags extracted: {len(report.strategy_tags_removed)}")
    print(f"{prefix}unmapped operation-rule tags found: {len(report.unmapped_strategy_tags)}")
    print(f"{prefix}legacy geometry flags removed: {len(report.geometry_tags_removed)}")
    print(f"{prefix}way-level altitude tags removed: {len(report.way_altitude_tags_removed)}")
    print(f"{prefix}static tag aliases renamed: {len(report.static_aliases_renamed)}")
    print(f"{prefix}retired tags dropped: {len(report.retired_tags_dropped)}")
    print(f"{prefix}static value aliases renamed: {len(report.value_aliases_renamed)}")
    print(
        f"{prefix}legacy shared-ID tags renamed to per-kind IDs: "
        f"{len(report.identity_tags_renamed)}"
    )
    print(f"{prefix}semantic IDs generated/replaced: {len(report.semantic_ids_generated)}")
    for token, source, generated in report.semantic_ids_generated:
        print(f"  ID {token}: {source} -> {generated}")
    print(
        f"{prefix}way classifications written explicitly: "
        f"{len(report.way_classifications_authored)}"
    )
    print(f"{prefix}corridors split at topology boundaries: {len(report.ways_split)}")
    for token, base_id, segment_count in report.ways_split:
        print(f"  SPLIT {token} ({base_id}) -> {segment_count} independent corridors")
    for token, key, value, hint in report.unmapped_strategy_tags:
        print(f"  UNMAPPED {token} {key}={value!r}: {hint}")
    for issue in report.unresolved:
        print(f"  UNRESOLVED {issue}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("network", type=Path, help="Legacy OSM network to inspect")
    parser.add_argument("--write", action="store_true", help="Write migrated files")
    destination = parser.add_mutually_exclusive_group()
    destination.add_argument("--output", type=Path, help="Migrated OSM output path")
    destination.add_argument(
        "--in-place", action="store_true", help="Replace the input OSM atomically"
    )
    parser.add_argument(
        "--operation-strategy-output",
        type=Path,
        help=(
            "Operation-strategy sidecar to create or safely update; existing content "
            "is preserved and split overrides are cloned"
        ),
    )
    parser.add_argument(
        "--demand-config",
        type=Path,
        help="Demand sidecar whose semantic node/route references must be rewritten",
    )
    parser.add_argument(
        "--simulation-config",
        type=Path,
        help="Simulation config to update with the operation-strategy reference",
    )
    parser.add_argument(
        "--default-altitude-m",
        type=float,
        default=None,
        help="Fallback altitude for non-vertiport nodes that cannot be inferred",
    )
    parser.add_argument(
        "--vertiport-altitude-m",
        type=float,
        default=0.0,
        help="Altitude assigned to legacy vertiports without one (default: 0)",
    )
    parser.add_argument(
        "--strategy-id",
        default="",
        help="Strategy provenance ID (default: migrated_<network stem>_v2)",
    )
    parser.add_argument(
        "--accept-unmapped-strategy-tags",
        action="store_true",
        help=(
            "Acknowledge removal of tags with no operation-strategy "
            "schema 2.0 equivalent"
        ),
    )
    parser.add_argument(
        "--force", action="store_true", help="Overwrite existing non-input outputs"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    network = args.network.resolve()
    if not network.is_file():
        print(f"error: network file does not exist: {network}", file=sys.stderr)
        return 2

    try:
        tree = _parse_osm(network)
        report = migrate_tree(
            tree,
            default_altitude_m=args.default_altitude_m,
            vertiport_altitude_m=args.vertiport_altitude_m,
        )
    except (ET.ParseError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if report.unresolved:
        _print_report(report, dry_run=not args.write)
        if args.write:
            print(
                "error: unresolved geometry/strategy conflicts; no files written",
                file=sys.stderr,
            )
        return 2

    config_path = args.simulation_config.resolve() if args.simulation_config else None
    requested_network_location = (
        args.output.resolve() if args.output is not None else network
    )
    config_tree = None
    try:
        if config_path is not None:
            if not config_path.is_file():
                raise ValueError(f"simulation config does not exist: {config_path}")
            config_tree = _parse_sidecar_xml(config_path)
            if _local_name(config_tree.getroot().tag) != "simulation_config":
                raise ValueError("simulation config root must be <simulation_config>")

        strategy_output = (
            args.operation_strategy_output.resolve()
            if args.operation_strategy_output
            else None
        )
        demand_output = args.demand_config.resolve() if args.demand_config else None
        if config_tree is not None:
            strategy_output = strategy_output or _referenced_path(
                config_path,
                _config_reference(config_tree, "operation_strategy_file"),
            )
            demand_output = demand_output or _referenced_path(
                config_path,
                _config_reference(config_tree, "demand_file"),
            )
        strategy_output = (
            strategy_output
            or _automatic_config_sidecar(
                requested_network_location, "operation_strategy.xml"
            )
            or _automatic_config_sidecar(network, "operation_strategy.xml")
        )
        demand_output = (
            demand_output
            or _automatic_config_sidecar(requested_network_location, "demand_config.xml")
            or _automatic_config_sidecar(network, "demand_config.xml")
        )

        strategy_id = str(args.strategy_id or "").strip()
        if not strategy_id:
            safe_stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", network.stem).strip("_")
            strategy_id = f"migrated_{safe_stem or 'network'}_v2"

        strategy_existed = bool(strategy_output and strategy_output.is_file())
        strategy_tree = None
        strategy_changes = 0
        if strategy_output is not None:
            if strategy_existed:
                strategy_tree = _parse_sidecar_xml(strategy_output)
                strategy_changes += rewrite_operation_strategy_sidecar(
                    strategy_tree, report
                )
                strategy_changes += _append_unmapped_strategy_audit(
                    strategy_tree, report
                )
            else:
                strategy_tree = build_operation_strategy_tree(
                    report,
                    strategy_id=strategy_id,
                )
                strategy_changes = len(report.overrides) + len(
                    report.unmapped_strategy_tags
                )

        demand_tree = None
        demand_changes = 0
        if demand_output is not None:
            if not demand_output.is_file():
                raise ValueError(f"demand sidecar does not exist: {demand_output}")
            demand_tree = _parse_sidecar_xml(demand_output)
            demand_changes = rewrite_demand_sidecar(demand_tree, report)

        config_changes = 0
        if config_tree is not None and strategy_output is not None:
            config_changes += int(
                _set_config_reference(
                    config_tree,
                    config_path,
                    "operation_strategy_file",
                    strategy_output,
                )
            )
        if config_tree is not None and demand_output is not None:
            config_changes += int(
                _set_config_reference(
                    config_tree,
                    config_path,
                    "demand_file",
                    demand_output,
                )
            )
    except (ET.ParseError, OSError, ValueError) as exc:
        print(f"error: cannot safely rewrite scenario sidecars: {exc}", file=sys.stderr)
        return 2

    _print_report(report, dry_run=not args.write)
    prefix = "[DRY RUN] " if not args.write else ""
    print(f"{prefix}demand sidecar ID references rewritten: {demand_changes}")
    print(f"{prefix}operation-strategy entries rewritten/merged: {strategy_changes}")

    if not args.write:
        return 0
    if not args.output and not args.in_place:
        print("error: --write requires --output or --in-place", file=sys.stderr)
        return 2
    if (
        report.strategy_tags_removed or report.unmapped_strategy_tags
    ) and strategy_output is None:
        print(
            "error: operation-rule tags were found but no operation-strategy sidecar "
            "was provided or discovered; no files written",
            file=sys.stderr,
        )
        return 2
    if report.unmapped_strategy_tags and not args.accept_unmapped_strategy_tags:
        print(
            "error: tags without a schema equivalent were found; review the report and "
            "rerun with --accept-unmapped-strategy-tags",
            file=sys.stderr,
        )
        return 2

    network_output = network if args.in_place else args.output.resolve()
    destinations = [network_output]
    destinations.extend(
        path
        for path in (strategy_output, demand_output, config_path)
        if path is not None
    )
    if len(set(destinations)) != len(destinations):
        print(
            "error: network and scenario sidecar destinations must be distinct",
            file=sys.stderr,
        )
        return 2
    if network_output != network and network_output.exists() and not args.force:
        print(f"error: output exists (use --force): {network_output}", file=sys.stderr)
        return 2

    try:
        ET.indent(tree, space="  ")
        transaction_writes: list[tuple[ET.ElementTree, Path]] = []
        if strategy_output is not None and strategy_tree is not None:
            if not strategy_existed or strategy_changes:
                ET.indent(strategy_tree, space="  ")
                transaction_writes.append((strategy_tree, strategy_output))
        if demand_output is not None and demand_tree is not None and demand_changes:
            ET.indent(demand_tree, space="  ")
            transaction_writes.append((demand_tree, demand_output))
        if config_path is not None and config_tree is not None and config_changes:
            ET.indent(config_tree, space="  ")
            transaction_writes.append((config_tree, config_path))
        # Commit the canonical network last. If the process is terminated between
        # atomic replaces, an old network may briefly coexist with already-migrated
        # sidecars, never a new network with stale raw-ID references.
        transaction_writes.append((tree, network_output))
        _atomic_write_xml_group(transaction_writes)
    except (OSError, ValueError, ET.ParseError) as exc:
        print(f"error while writing: {exc}", file=sys.stderr)
        return 2

    print(f"Wrote network: {network_output}")
    if strategy_output is not None and (not strategy_existed or strategy_changes):
        print(f"Safely updated operation strategy: {strategy_output}")
    if demand_output is not None and demand_changes:
        print(f"Updated demand ID references: {demand_output}")
    if config_path is not None and config_changes:
        print(f"Updated simulation config: {config_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
