"""``config/demand_config.xml``: one SUMO-style ``<flows>`` list.

Demand is ONE ``<flows>`` list of attribute-style ``<flow>`` rows. A flow
declares its path EITHER as origin + destination OR as ``route``, never both;
``flow_id`` is functional and several flows may share one route.

``route`` REFERENCES a route relation whose own identity tag is still
``route_id``: the flow says ``route="r0"`` and the relation says
``route_id="r0"``, which is the split SUMO draws between ``<route id="r0"/>``,
the definition, and ``<vehicle route="r0"/>``, the reference. ``routes`` is the
plural form, an OD flow's candidate set.

``route_id`` / ``route_ids`` ON A FLOW are the RETIRED spellings. They are the
compiled runtime view, not the authored one, and the simulator rejects them by
name (``loader._RETIRED_REFERENCE_ATTRIBUTES``). They must not reappear in
either key set below: writing one produces a demand document the simulator
refuses to load.

This module also owns the editor's IDENTITY RULE for everything it resolves: a
public id is a stable semantic string the author assigned, never a spelling
derived from an OSM primitive id (``node:-12``, ``osm_way_-9_0``, a bare
integer). Such a value is rejected without being echoed back, so a private
primitive id can never leak through an error message.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from loft_edit.contract import (
    FLOW_IDENTITY_KEY,
    ROUTE_RELATION_TYPE,
    SEMANTIC_ID_TAG_BY_KIND,
    is_route_relation,
)
from loft_edit.osm import is_corridor_way, tags_of, write_xml_tree
from loft_edit.vocabulary import DEMAND_RENAMED_KEYS

DEMAND_RESERVED_KEYS = {
    "flow_id",
    "origin",
    "destination",
    "routing_mode",
    "route",
    "routes",
    "route_distribution",
}
#: Per-flow demand parameters. ``service_class`` is a real mission/service
#: category the simulator carries onto the vehicle, distinct from the
#: allocation-rule ``priority_class`` - dropping it silently was the demand
#: writer's data-loss bug.
DEMAND_PARAMETER_KEYS = {
    "vehicle_type",
    "priority_class",
    "priority_rank",
    "service_class",
}
#: The COMPLETE set of ways a flow may express its arrival process; exactly
#: one is authored per flow and there are NO synonym spellings.
ARRIVAL_SOURCE_OPTION_KEYS = {
    "arrival_rate",
    "arrival_rate_per_hour",
    "period",
    "probability",
    "count",
}
ARRIVAL_CONTROL_KEYS = {"arrival_model", "begin", "end"}
DEMAND_OPTION_KEYS = (
    (DEMAND_RESERVED_KEYS - {"origin", "destination"})
    | DEMAND_PARAMETER_KEYS
    | ARRIVAL_SOURCE_OPTION_KEYS
    | ARRIVAL_CONTROL_KEYS
)
#: Attribute order of a written ``<flow>`` row, AFTER its identity and its
#: path. ``flow_id`` is not in this list because it is not ordered against the
#: rest: when a row authors it, it is the FIRST attribute, ahead of the path
#: keys, which is how the simulator's own documents read (identity leads).
DEMAND_OPTION_WRITE_ORDER = [
    "arrival_model",
    "arrival_rate",
    "arrival_rate_per_hour",
    "period",
    "probability",
    "count",
    "begin",
    "end",
    "routing_mode",
    "route",
    "routes",
    "route_distribution",
    "vehicle_type",
    "priority_class",
    "priority_rank",
    "service_class",
]


# ---------------------------------------------------------------------------
# Identity: semantic ids only, primitive-derived spellings rejected unechoed
# ---------------------------------------------------------------------------

LEGACY_AUTO_ID_PATTERNS = {
    "node": re.compile(
        r"^(?:[+-]?\d+|node:[+-]?\d+(?:[_:].*)?|osm_node_[+-]?\d+(?:_\d+)*)$",
        re.IGNORECASE,
    ),
    "way": re.compile(
        r"^(?:[+-]?\d+|way:[+-]?\d+(?:[_:].*)?|osm_way_[+-]?\d+(?:_\d+)*)$",
        re.IGNORECASE,
    ),
    "relation": re.compile(
        r"^(?:[+-]?\d+|route:[+-]?\d+(?:[_:].*)?|osm_relation_[+-]?\d+(?:_\d+)*)$",
        re.IGNORECASE,
    ),
}


def is_legacy_auto_id(kind: str, value: str) -> bool:
    """Whether *value* is a primitive-derived spelling the loader rejects.

    Identity is one shared semantic namespace. A primitive-derived spelling is
    invalid in every canonical ID field, even when its prefix names a different
    OSM primitive kind (for example ``corridor_id="node:-1"``).
    """
    if kind not in LEGACY_AUTO_ID_PATTERNS:
        raise KeyError(kind)
    text = str(value or "").strip()
    return any(pattern.fullmatch(text) for pattern in LEGACY_AUTO_ID_PATTERNS.values())


LEGACY_AUTO_ID_FRAGMENT_PATTERNS = {
    "node": re.compile(
        r"(?<![A-Za-z0-9_])(?:node:[+-]?\d+|osm_node_[+-]?\d+)"
        r"(?=$|[_:|,;\s]|->)",
        re.IGNORECASE,
    ),
    "relation": re.compile(
        r"(?<![A-Za-z0-9_])(?:route:[+-]?\d+|osm_relation_[+-]?\d+)"
        r"(?=$|[_:|,;\s]|->)",
        re.IGNORECASE,
    ),
    "way": re.compile(
        r"(?<![A-Za-z0-9_])(?:way:[+-]?\d+|osm_way_[+-]?\d+)"
        r"(?=$|[_:|,;\s]|->)",
        re.IGNORECASE,
    ),
}


def _reject_legacy_auto_id(kind: str, value: object, context: str) -> None:
    """Reject a primitive-derived public ID without reflecting it to the user."""
    if is_legacy_auto_id(kind, str(value or "")):
        field = SEMANTIC_ID_TAG_BY_KIND[kind]
        raise ValueError(
            f"{context} uses an unsupported primitive-derived {field}; "
            "assign a stable semantic ID in JOSM"
        )


def _reject_legacy_demand_fragments(raw: object, *, entry_kind: str) -> None:
    """Preflight demand text before a lower-level parser can echo bad input."""
    text = str(raw or "").strip()
    for kind, pattern in LEGACY_AUTO_ID_FRAGMENT_PATTERNS.items():
        if pattern.search(text):
            _reject_legacy_auto_id(
                kind,
                pattern.search(text).group(0),
                "demand entry",
            )

    base = text.split("|", 1)[0].strip()
    if entry_kind == "od":
        endpoint_text = base.rsplit(":", 1)[0] if ":" in base else base
        if "->" in endpoint_text:
            candidates = endpoint_text.split("->", 1)
        else:
            candidates = endpoint_text.split(":")
        for candidate in candidates:
            _reject_legacy_auto_id("node", candidate.strip(), "demand endpoint")
    elif entry_kind == "route":
        route_text = base.rsplit(":", 1)[0] if ":" in base else base
        _reject_legacy_auto_id("relation", route_text.strip(), "route demand entry")
    else:  # pragma: no cover - internal programming error
        raise ValueError("unsupported demand entry kind")


def _reject_legacy_demand_options(options: dict[str, str]) -> None:
    """Validate every option whose value carries one or more Route IDs."""
    if "route" in options:
        _reject_legacy_auto_id("relation", options["route"], "demand route option")
    if "routes" in options:
        for route_id in str(options["routes"] or "").split(","):
            _reject_legacy_auto_id(
                "relation", route_id.strip(), "demand routes option"
            )
    if "route_distribution" in options:
        for weighted_route in str(options["route_distribution"] or "").split(","):
            route_id = weighted_route.rsplit(":", 1)[0].strip()
            _reject_legacy_auto_id(
                "relation", route_id, "demand route_distribution option"
            )


# ---------------------------------------------------------------------------
# Parsing the --od / --route entry syntax
# ---------------------------------------------------------------------------


def normalize_demand_tag_key(key: object) -> str:
    """Canonical demand key, rewriting the retired spellings on the way in.

    ``id`` -> ``flow_id``, ``begin_s`` -> ``begin``, ``vehs_per_hour`` ->
    ``arrival_rate_per_hour`` and so on: SI base units are implicit, and each
    arrival parameter has exactly one name.
    """
    text = str(key or "").strip().lower().replace("-", "_")
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r"[^a-z0-9_]+", "_", text).strip("_")
    if not text:
        raise ValueError("demand tag key is blank")
    if not re.match(r"^[a-z_]", text):
        text = f"tag_{text}"
    return DEMAND_RENAMED_KEYS.get(text, text)


def parse_demand_entry_options(raw: str) -> tuple[str, dict[str, str]]:
    parts = str(raw or "").split("|")
    base = parts[0].strip()
    options: dict[str, str] = {}
    for part in parts[1:]:
        # Commas separate both option assignments and documented multi-route
        # values. Locate the key=value starts so a continuation such as
        # ``routes=r1,r2`` remains one value, while ``a=x,b=y`` is two.
        assignments = list(
            re.finditer(r"(?:^|[;,])\s*([^=;,]+?)\s*=", part)
        )
        if not assignments or part[: assignments[0].start()].strip(" ,;"):
            raise ValueError("invalid demand option; expected key=value")
        for index, assignment in enumerate(assignments):
            key = assignment.group(1).strip()
            value_end = (
                assignments[index + 1].start()
                if index + 1 < len(assignments)
                else len(part)
            )
            value = part[assignment.end() : value_end].strip().rstrip(" ,;").strip()
            normalized_key = normalize_demand_tag_key(key)
            if normalized_key not in DEMAND_OPTION_KEYS:
                allowed = ", ".join(sorted(DEMAND_OPTION_KEYS))
                raise ValueError(
                    f"unsupported demand option '{normalized_key}'. "
                    f"Use one of: {allowed}"
                )
            options[normalized_key] = value.strip()
    return base, options


def compact_id_text(value: str) -> str:
    return re.sub(r"[\s_-]+", "", str(value or "").strip()).lower()


def load_node_id_resolver(network_path: Path | None) -> dict | None:
    if not network_path:
        return None
    path = Path(network_path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"network file not found for demand ID resolution: {path}")

    root = ET.parse(path).getroot()
    aliases: dict[str, list[dict[str, str]]] = {}
    compact_aliases: dict[str, list[dict[str, str]]] = {}

    def add_alias(alias: str, record: dict[str, str]) -> None:
        alias = str(alias or "").strip()
        if not alias:
            return
        aliases.setdefault(alias, []).append(record)
        compact = compact_id_text(alias)
        if compact:
            compact_aliases.setdefault(compact, []).append(record)

    for node in root.findall("node"):
        raw_id = str(node.get("id", "") or "").strip()
        if not raw_id:
            continue
        tags = tags_of(node)
        node_id = str(tags.get("node_id", "") or "").strip()
        record = {
            "raw_id": raw_id,
            "node_id": node_id,
            "node_type": str(tags.get("node_type", "") or "").strip(),
        }
        add_alias(node_id, record)
    return {"path": str(path), "aliases": aliases, "compact_aliases": compact_aliases}


def _unique_records(records: list[dict[str, str]]) -> list[dict[str, str]]:
    by_raw: dict[str, dict[str, str]] = {}
    for record in records:
        by_raw[record["raw_id"]] = record
    return list(by_raw.values())


def resolve_demand_endpoint(token: str, resolver: dict | None) -> dict[str, str]:
    text = str(token or "").strip()
    if not text:
        raise ValueError("demand endpoint is blank")
    _reject_legacy_auto_id("node", text, "demand endpoint")
    if resolver is None:
        return {"raw_id": text, "node_id": text, "input": text}

    records = resolver["aliases"].get(text, [])
    if not records:
        records = resolver["compact_aliases"].get(compact_id_text(text), [])
    records = _unique_records(records)
    if not records:
        raise ValueError(
            f"unknown demand endpoint '{text}'. Use a vertiport node_id from {resolver['path']}."
        )
    if len(records) > 1:
        choices = [
            str(record.get("node_id") or "")
            for record in records
            if record.get("node_id")
            and not is_legacy_auto_id("node", str(record.get("node_id") or ""))
        ]
        suffix = f" matches {', '.join(choices)}" if choices else " matches multiple Node IDs"
        raise ValueError(f"ambiguous demand endpoint '{text}'{suffix}")

    record = records[0]
    node_id = str(record.get("node_id") or "").strip()
    if not node_id:
        raise ValueError("resolved demand endpoint is missing its Node ID")
    _reject_legacy_auto_id("node", node_id, "resolved demand endpoint")
    if record.get("node_type") and record["node_type"] != "vertiport":
        raise ValueError(
            f"demand endpoint '{text}' resolves to {record['node_type']} node {node_id}; "
            "demand endpoints must be vertiports"
        )
    return {
        "raw_id": record["raw_id"],
        "node_id": node_id,
        "input": text,
    }


def _can_resolve_endpoint(token: str, resolver: dict | None) -> bool:
    try:
        resolve_demand_endpoint(token, resolver)
        return True
    except ValueError:
        return False


def split_demand_od_entry(raw: str, resolver: dict | None) -> tuple[str, str, float]:
    _reject_legacy_demand_fragments(raw, entry_kind="od")
    text = str(raw or "").strip()
    try:
        endpoint_text, rate_text = text.rsplit(":", 1)
    except ValueError as exc:
        raise ValueError(
            f"invalid OD value '{raw}', expected ORIGIN->DESTINATION:RATE_PER_HOUR"
        ) from exc

    endpoint_text = endpoint_text.strip()
    if "->" in endpoint_text:
        origin_text, destination_text = endpoint_text.split("->", 1)
    elif resolver is not None:
        candidates: list[tuple[str, str]] = []
        for index, char in enumerate(endpoint_text):
            if char != ":":
                continue
            left = endpoint_text[:index]
            right = endpoint_text[index + 1:]
            if _can_resolve_endpoint(left, resolver) and _can_resolve_endpoint(right, resolver):
                candidates.append((left, right))
        if len(candidates) == 1:
            origin_text, destination_text = candidates[0]
        elif len(candidates) > 1:
            raise ValueError(
                f"ambiguous OD endpoints in '{raw}'. Use ORIGIN->DESTINATION:RATE_PER_HOUR."
            )
        else:
            parts = endpoint_text.split(":")
            if len(parts) != 2:
                raise ValueError(
                    f"invalid OD value '{raw}', expected ORIGIN->DESTINATION:RATE_PER_HOUR"
                )
            origin_text, destination_text = parts
    else:
        parts = endpoint_text.split(":")
        if len(parts) != 2:
            raise ValueError(
                f"invalid OD value '{raw}', expected ORIGIN:DESTINATION:RATE_PER_HOUR"
            )
        origin_text, destination_text = parts

    try:
        rate = float(rate_text)
    except ValueError as exc:
        raise ValueError(f"invalid demand rate in '{raw}': {rate_text!r}") from exc
    return origin_text.strip(), destination_text.strip(), rate


def resolve_demand_entry(raw: str, resolver: dict | None) -> dict[str, object]:
    _reject_legacy_demand_fragments(raw, entry_kind="od")
    base_raw, options = parse_demand_entry_options(raw)
    _reject_legacy_demand_options(options)
    origin_text, destination_text, rate = split_demand_od_entry(base_raw, resolver)
    origin = resolve_demand_endpoint(origin_text, resolver)
    destination = resolve_demand_endpoint(destination_text, resolver)
    if origin["raw_id"] == destination["raw_id"]:
        raise ValueError(f"demand OD '{raw}' uses the same origin and destination")
    return {
        "origin": origin["node_id"],
        "destination": destination["node_id"],
        "rate_per_hour": rate,
        "options": options,
        "input": raw,
    }


def load_route_resolver(network_path: Path | None) -> dict | None:
    """Index route relations (type=air_route) from the network OSM file.

    Each record keeps the internal relation id, its public route_id alias,
    ordered member way ids, and the way nd-ref lists needed to validate that
    the member ways chain head-to-tail.
    """
    if not network_path:
        return None
    path = Path(network_path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"network file not found for route resolution: {path}")

    root = ET.parse(path).getroot()
    corridor_way_refs: dict[str, list[str]] = {}
    for way in root.findall("way"):
        if not is_corridor_way(way):
            continue
        way_id = str(way.get("id", "") or "").strip()
        refs = [nd.get("ref") for nd in way.findall("nd") if nd.get("ref")]
        if way_id and len(refs) >= 2:
            corridor_way_refs[way_id] = refs

    node_records: dict[str, dict[str, str]] = {}
    for node in root.findall("node"):
        raw_id = str(node.get("id", "") or "").strip()
        if not raw_id:
            continue
        tags = tags_of(node)
        node_records[raw_id] = {
            "node_id": str(tags.get("node_id", "") or "").strip(),
            "node_type": str(tags.get("node_type", "") or "").strip(),
        }

    aliases: dict[str, list[dict[str, object]]] = {}
    compact_aliases: dict[str, list[dict[str, object]]] = {}
    route_records: list[dict[str, object]] = []

    def add_alias(alias: str, record: dict[str, object]) -> None:
        alias = str(alias or "").strip()
        if not alias:
            return
        aliases.setdefault(alias, []).append(record)
        compact = compact_id_text(alias)
        if compact:
            compact_aliases.setdefault(compact, []).append(record)

    for relation in root.findall("relation"):
        tags = tags_of(relation)
        if not is_route_relation(tags):
            continue
        rel_id = str(relation.get("id", "") or "").strip()
        record = {
            "rel_id": rel_id,
            "route_id": str(tags.get("route_id", "") or "").strip(),
            "name": str(tags.get("name", "") or "").strip(),
            "way_ids": [
                str(member.get("ref", "") or "").strip()
                for member in relation.findall("member")
                if member.get("type") == "way" and member.get("ref")
            ],
        }
        route_records.append(record)
        add_alias(record["route_id"], record)

    return {
        "path": str(path),
        "aliases": aliases,
        "compact_aliases": compact_aliases,
        "route_records": route_records,
        "corridor_way_refs": corridor_way_refs,
        "node_records": node_records,
    }


def _unique_route_records(records: list[dict[str, object]]) -> list[dict[str, object]]:
    by_rel_id: dict[str, dict[str, object]] = {}
    for record in records:
        by_rel_id[str(record["rel_id"])] = record
    return list(by_rel_id.values())


def _available_route_summary(resolver: dict) -> str:
    labels: list[str] = []
    for record in resolver.get("route_records", []):
        label = str(record.get("route_id") or "").strip()
        if label and not is_legacy_auto_id("relation", label):
            labels.append(label)
    if not labels:
        return "No route relations with route_id were found in the saved network file."
    unique_labels = sorted(dict.fromkeys(labels))
    return "Routes currently in the saved network file: " + ", ".join(unique_labels) + "."


def _validate_route_record(record: dict[str, object], resolver: dict) -> tuple[str, str]:
    """Check the route's member ways chain head-to-tail; return endpoint node refs."""
    route_id = str(record.get("route_id") or "").strip()
    if not route_id:
        raise ValueError("route relation is missing its Route ID")
    _reject_legacy_auto_id("relation", route_id, "route relation")
    label = route_id
    way_ids = list(record.get("way_ids", []))
    if not way_ids:
        raise ValueError(f"route '{label}' has no member ways")
    corridor_way_refs = resolver["corridor_way_refs"]
    missing = [way_id for way_id in way_ids if way_id not in corridor_way_refs]
    if missing:
        raise ValueError(
            f"route '{label}' has {len(missing)} member(s) that are not semantic corridors"
        )
    for member_index, (upstream_id, downstream_id) in enumerate(
        zip(way_ids, way_ids[1:]),
        start=1,
    ):
        if corridor_way_refs[upstream_id][-1] != corridor_way_refs[downstream_id][0]:
            raise ValueError(
                f"route '{label}' is not consecutive between corridor members "
                f"#{member_index} and #{member_index + 1}"
            )
    return corridor_way_refs[way_ids[0]][0], corridor_way_refs[way_ids[-1]][-1]


def _route_endpoint_label(node_ref: str, resolver: dict) -> str:
    record = resolver["node_records"].get(str(node_ref), {})
    return str(record.get("node_id") or "").strip()


def resolve_route_demand_entry(raw: str, resolver: dict | None) -> dict[str, object]:
    _reject_legacy_demand_fragments(raw, entry_kind="route")
    base_raw, options = parse_demand_entry_options(raw)
    _reject_legacy_demand_options(options)
    text = str(base_raw or "").strip()
    try:
        route_text, rate_text = text.rsplit(":", 1)
    except ValueError as exc:
        raise ValueError(
            f"invalid route demand value '{raw}', expected ROUTE_ID:RATE_PER_HOUR"
        ) from exc
    route_text = route_text.strip()
    if not route_text:
        raise ValueError(f"route demand entry '{raw}' has a blank route id")
    _reject_legacy_auto_id("relation", route_text, "route demand entry")
    try:
        rate = float(rate_text)
    except ValueError as exc:
        raise ValueError(f"invalid demand rate in '{raw}': {rate_text!r}") from exc

    if resolver is None:
        return {
            "route": route_text,
            "rate_per_hour": rate,
            "options": options,
            "input": raw,
        }

    records = resolver["aliases"].get(route_text, [])
    if not records:
        records = resolver["compact_aliases"].get(compact_id_text(route_text), [])
    records = _unique_route_records(records)
    if not records:
        raise ValueError(
            f"unknown route '{route_text}'. Create a route relation "
            f"(type={ROUTE_RELATION_TYPE}) in "
            f"{resolver['path']} first, or save the JOSM layer if you just created it. "
            + _available_route_summary(resolver)
        )
    if len(records) > 1:
        choices = [
            str(record.get("route_id") or "")
            for record in records
            if record.get("route_id")
            and not is_legacy_auto_id(
                "relation", str(record.get("route_id") or "")
            )
        ]
        suffix = f" matches {', '.join(choices)}" if choices else " matches multiple Route IDs"
        raise ValueError(f"ambiguous route '{route_text}'{suffix}")

    record = records[0]
    resolved_route_id = str(record.get("route_id") or "").strip()
    if not resolved_route_id:
        raise ValueError("resolved route is missing its Route ID")
    _reject_legacy_auto_id("relation", resolved_route_id, "resolved route")
    origin_id, destination_id = _validate_route_record(record, resolver)
    for endpoint_id, side in ((origin_id, "origin"), (destination_id, "destination")):
        node_type = resolver["node_records"].get(str(endpoint_id), {}).get("node_type", "")
        if node_type and node_type != "vertiport":
            endpoint_label = _route_endpoint_label(endpoint_id, resolver)
            raise ValueError(
                f"route '{route_text}' {side} resolves to {node_type} node {endpoint_label}; "
                "routes used for demand must start and end at vertiports"
            )
    origin_label = _route_endpoint_label(origin_id, resolver)
    destination_label = _route_endpoint_label(destination_id, resolver)
    if not origin_label or not destination_label:
        raise ValueError("resolved route demand endpoints must each have a Node ID")
    _reject_legacy_auto_id("node", origin_label, "resolved route origin")
    _reject_legacy_auto_id("node", destination_label, "resolved route destination")
    return {
        "route": resolved_route_id,
        "origin": origin_label,
        "destination": destination_label,
        "rate_per_hour": rate,
        "options": options,
        "input": raw,
    }


# ---------------------------------------------------------------------------
# Reading attribute-row sections (shared with the additional writer)
# ---------------------------------------------------------------------------


def read_xml_rows(
    path: Path | None, section: str, record: str, key: str
) -> list[dict[str, str]]:
    """The attribute rows ``<section><record key=.../></section>`` of a file."""
    if path is None or not Path(path).exists():
        return []
    try:
        root = ET.parse(Path(path)).getroot()
    except ET.ParseError:
        return []
    rows: list[dict[str, str]] = []
    for container in root.findall(section):
        for row in container.findall(record):
            attributes = {str(k): str(v) for k, v in row.attrib.items()}
            if attributes.get(key):
                rows.append(attributes)
    return rows


def read_vehicle_types(path: Path | None) -> list[dict[str, str]]:
    """Read the ``<vTypes>`` rows of a DEMAND configuration.

    User-defined vehicle types are attribute-style
    ``<vType vehicle_type="..." .../>`` rows keyed on the name a
    ``<flow vehicle_type="...">`` in the same document references. The element
    name is SUMO's; the identity attribute is this project's spelling, the same
    divergence ``<route route_id="r0"/>`` already makes from SUMO's bare id.
    """
    return read_xml_rows(path, "vTypes", "vType", "vehicle_type")


def _vehicle_type_attributes(attributes: dict[str, str]) -> dict[str, str]:
    """``vehicle_type`` first, then the remaining fields alphabetically."""
    ordered = {"vehicle_type": attributes["vehicle_type"]}
    for key in sorted(attributes):
        if key != "vehicle_type":
            ordered[key] = attributes[key]
    return ordered


# ---------------------------------------------------------------------------
# The writer
# ---------------------------------------------------------------------------


def _od_route_option_as_routes(
    options: dict[str, object], context: str
) -> dict[str, object]:
    """Carry a ``route=`` option on an OD flow over to ``routes``.

    An OD flow names its candidate routes in ``routes`` (or
    ``route_distribution``); ``route`` is the PATH attribute of a route flow,
    and the simulator rejects a flow that has both origin/destination and
    ``route``. The JOSM Demand Matrix dialog and hand-typed ``--od`` entries
    still say ``route=<id>`` when one explicit route is meant, and dropping it
    wrote ``routing_mode="route"`` with no route, a flow the simulator then
    discards at run time. A single ``route`` on an OD entry therefore becomes
    ``routes``; combined with ``routes`` or ``route_distribution`` it is
    ambiguous and is rejected.
    """
    canonical = {normalize_demand_tag_key(key): key for key in options}
    route_key = canonical.get("route")
    if route_key is None:
        return options
    route_value = str(options.get(route_key) or "").strip()
    converted = {key: value for key, value in options.items() if key != route_key}
    if not route_value:
        return converted
    for other in ("routes", "route_distribution"):
        other_key = canonical.get(other)
        if other_key is not None and str(options.get(other_key) or "").strip():
            raise ValueError(
                f"{context} gives both route and {other}. An OD flow lists its "
                "candidate routes in routes (or route_distribution); use one "
                "of them, not route."
            )
    converted["routes"] = route_value
    return converted



def write_demand_config(
    output_path: Path,
    od_pairs: list[dict[str, object] | tuple[str, str, float]],
    route_entries: list[dict[str, object]] | None = None,
    vehicle_types: list[dict[str, str]] | None = None,
) -> None:
    # This writer is also a public boundary for library callers. Validate all
    # identity-bearing fields before constructing or touching the output file.
    for entry in od_pairs:
        if isinstance(entry, dict):
            _reject_legacy_auto_id("node", entry.get("origin"), "demand origin")
            _reject_legacy_auto_id(
                "node", entry.get("destination"), "demand destination"
            )
            _reject_legacy_demand_options(
                dict(entry.get("options", entry.get("tags", {})) or {})
            )
        else:
            origin, destination, _rate_per_hour = entry
            _reject_legacy_auto_id("node", origin, "demand origin")
            _reject_legacy_auto_id("node", destination, "demand destination")
    for entry in route_entries or []:
        _reject_legacy_auto_id("relation", entry.get("route"), "route demand")
        if entry.get("origin"):
            _reject_legacy_auto_id("node", entry.get("origin"), "route origin")
        if entry.get("destination"):
            _reject_legacy_auto_id(
                "node", entry.get("destination"), "route destination"
            )
        _reject_legacy_demand_options(
            dict(entry.get("options", entry.get("tags", {})) or {})
        )

    root = ET.Element("demand_config")
    # Every element is attribute-style: nesting groups, attributes carry
    # values. That holds for the rows as much as for anything else.
    #
    # The document used to open with two singleton blocks the simulator has
    # since retired. <traffic arrival_rate=> was an aggregate last resort that
    # fired when a scenario resolved to no flows, so an editor-written document
    # with an empty <flows> produced a completed run on demand nobody authored;
    # <demand_defaults> restated the flow schema's own defaults one layer above
    # the rows. A demand document is its flow list now, and a scenario with no
    # flows runs empty.
    # <vTypes> DEFINES the vehicle types this document's flows reference. It
    # lives here rather than in additional.xml because additional.xml is
    # optional -- a scenario may legitimately not load one -- which put a type
    # and its <flow vehicle_type="..."> reference in two documents with
    # different lifetimes. Existing rows are preserved when the caller passes
    # none, so rewriting the flows from the JOSM dialog never discards a
    # user-authored type.
    existing_types = vehicle_types
    if existing_types is None:
        existing_types = read_vehicle_types(output_path)
    if existing_types:
        # A generated file that a person is expected to read and copy earns one
        # comment. Which case a row is -- override or new type -- is not visible
        # from the row itself, and getting it wrong is the difference between a
        # two-attribute edit and a thirty-attribute one.
        root.append(ET.Comment(
            " Vehicle types this document's flows reference by name."
            " A row naming an EXISTING type (a built-in quadrotor / fixed_wing"
            " / hybrid, or one an earlier row registered) overrides ONLY the"
            " attributes it lists and inherits every other performance and"
            " dynamics field from that type's profile, which is why such a row"
            " is short. A row naming a NEW"
            " type has nothing to inherit, so it must carry the complete"
            " performance and dynamics field set; that full list, with every"
            " built-in default and unit, is generated into"
            " doc/configuration/demand-config.md. "
        ))
        section = ET.SubElement(root, "vTypes")
        for record in existing_types:
            attributes = {
                str(key): str(value)
                for key, value in record.items()
                if str(value).strip() != ""
            }
            if attributes.get("vehicle_type"):
                ET.SubElement(section, "vType", _vehicle_type_attributes(attributes))

    # ONE <flows> list: an OD flow and a route flow are the same kind of
    # record differing only in how they declare their path.
    flows = ET.SubElement(root, "flows")
    used_flow_ids: set[str] = set()

    def _next_flow_id() -> str:
        index = 0
        while True:
            candidate = f"f{index}"
            if candidate not in used_flow_ids:
                used_flow_ids.add(candidate)
                return candidate
            index += 1

    def _flow_attributes(
        path_attributes: dict[str, str],
        options: dict[str, object],
        rate_per_hour: float,
    ) -> dict[str, str]:
        normalized: dict[str, str] = {}
        for key, value in options.items():
            canonical = normalize_demand_tag_key(key)
            if canonical in {"origin", "destination", "route"}:
                continue
            if value is None or str(value).strip() == "":
                continue
            normalized[canonical] = str(value).strip()
        if not any(key in normalized for key in ARRIVAL_SOURCE_OPTION_KEYS):
            normalized["arrival_rate_per_hour"] = f"{max(0.0, float(rate_per_hour)):g}"
        # IDENTITY LEADS. An authored flow_id is the first attribute of the
        # row, ahead of the path keys, so a reader sees which demand stream a
        # row is before reading where it goes. Only then the path, then the
        # arrival process and the parameters.
        attributes: dict[str, str] = {}
        if FLOW_IDENTITY_KEY in normalized:
            flow_id = normalized.pop(FLOW_IDENTITY_KEY).strip()
            if flow_id:
                attributes[FLOW_IDENTITY_KEY] = flow_id
                used_flow_ids.add(flow_id)
        if FLOW_IDENTITY_KEY not in attributes:
            attributes[FLOW_IDENTITY_KEY] = _next_flow_id()
        attributes.update(path_attributes)
        for key in DEMAND_OPTION_WRITE_ORDER:
            if key in normalized:
                attributes[key] = normalized.pop(key)
        # Anything canonical but not in the preferred order still gets written:
        # silently dropping an authored demand parameter is the data-loss bug
        # that lost service_class.
        for key in sorted(normalized):
            attributes[key] = normalized[key]
        return attributes

    def _entry_options(entry: dict[str, object]) -> dict[str, object]:
        options = dict(entry.get("options", entry.get("tags", {})) or {})
        for key, value in entry.items():
            if key in {
                "origin",
                "destination",
                "route",
                "rate_per_hour",
                "tags",
                "options",
                "input",
            }:
                continue
            options.setdefault(str(key), value)
        return options

    for entry in od_pairs:
        if isinstance(entry, dict):
            origin = str(entry["origin"])
            destination = str(entry["destination"])
            rate_per_hour = float(entry["rate_per_hour"])
            options = _od_route_option_as_routes(
                _entry_options(entry), f"demand OD {origin}->{destination}"
            )
        else:
            origin, destination, rate_per_hour = entry
            options = {}
        ET.SubElement(
            flows,
            "flow",
            _flow_attributes(
                {"origin": str(origin), "destination": str(destination)},
                options,
                rate_per_hour,
            ),
        )
    for entry in route_entries or []:
        # A route already carries its endpoints, so a route flow must NOT also
        # declare origin/destination: the simulator rejects a flow that
        # defines its path both ways.
        ET.SubElement(
            flows,
            "flow",
            _flow_attributes(
                {"route": str(entry["route"])},
                _entry_options(entry),
                float(entry["rate_per_hour"]),
            ),
        )
    write_xml_tree(ET.ElementTree(root), Path(output_path))


def write_demand_from_entries(
    output: Path,
    network: Path | None,
    od_entries: list[str],
    route_entries_raw: list[str],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """The ``write-demand`` command body: resolve the raw entries and write.

    Raises ``ValueError`` / ``FileNotFoundError`` with a user-facing message;
    the CLI turns those into exit code 2 without touching the output.
    """
    resolver = load_node_id_resolver(Path(network).resolve()) if network else None
    route_resolver = load_route_resolver(Path(network).resolve()) if network else None

    od_pairs = [resolve_demand_entry(raw, resolver) for raw in od_entries]
    if route_entries_raw and route_resolver is None:
        raise ValueError(
            "--route demand entries require --network so route OD endpoints can be resolved."
        )
    route_entries = [resolve_route_demand_entry(raw, route_resolver) for raw in route_entries_raw]
    write_demand_config(Path(output).resolve(), od_pairs, route_entries=route_entries)
    return od_pairs, route_entries
