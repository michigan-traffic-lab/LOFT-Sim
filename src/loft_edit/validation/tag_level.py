"""Tag-level validation: the checks that mirror the simulator's loading contract.

Tag-level checks match the simulator's strict OSM loading contract: a way
belongs to the airspace network iff it carries any of the gate tags
(`way_type` / `corridor_id`); `way_type` is the canonical structural class
(corridor | vertiport_terminal). Every element kind carries exactly one
per-kind semantic id (`node_id` / `corridor_id` / `route_id`, one shared
uniqueness namespace). Formerly-forbidden tags (way-level altitude, legacy
static aliases, `object_id`) and the retired network tags (`direction`,
`priority_corridor`, `corridor_type`, ...) are warn-and-ignore in the
simulator and reported here as warnings with a remove-tag Quick Fix, not
errors. The tag vocabulary is imported from the simulator package
(`loft.core.osm_schema`) through :mod:`loft_edit.contract`.

This module also holds the pieces every other validation module shares: the
finding constructor (:func:`_message`), the severity classification
(:data:`CHECK_SEVERITY`), the public-identity maps that keep raw OSM ids out
of every report, and the threshold loader.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

from loft_edit.contract import (
    AIRSPACE_WAY_GATE_TAGS,
    INFRASTRUCTURE_SITE_NODE_TYPES,
    LEGACY_GEOMETRY_TAGS,
    LEGACY_OBJECT_ID_TAG,
    LEGACY_STATIC_TAG_ALIASES,
    RETIRED_NETWORK_TAGS_BY_KIND,
    SEMANTIC_ID_TAG_BY_KIND,
    WAY_ALTITUDE_TAGS,
    is_route_relation,
    parse_finite_float,
    parse_measurement_m,
    parse_positive_integer,
)
from loft_edit.osm import (
    NODE_TYPES,
    WAY_TYPES,
    authored_airspace_node_ids,
    compute_shared_corridor_refs,
    corridor_node_refs,
    is_corridor_way,
    node_type_index,
    resolve_way_type,
    tags_of,
    way_segments,
)
from loft_edit.paths import SCHEMA_JSON, VALIDATION_THRESHOLDS_JSON
from loft_edit.vocabulary import CNS_SITE_NODE_TYPE_RENAMES, cns_site_parameter_keys


DEFAULT_THRESHOLDS = {
    "capacity_per_hour_range": [50.0, 500.0],
    "spacing_time_range": [2.0, 120.0],
    "geofencing_buffer_range": [10.0, 200.0],
    "corridor_proximity_margin": 10.0,
    "corridor_vertical_separation": 30.0,
    "speed_ratio_warning_threshold": 2.0,
    "turn_radius_margin": 1.0,
    "turn_radius_min": 20.0,
    "node_window_to_headway_ratio_range": [0.5, 2.0],
    "corridor_length_range": [5.0, 50000.0],
    # Soft speed limits are keyed on the canonical STRUCTURAL class
    # (way_type); no label ever keys a check.
    "speed_limit_by_way_type": {
        "corridor": 60.0,
        "vertiport_terminal": 18.0,
    },
    "vehicle_profile_max_speeds": {
        "quadrotor": 25.0,
        "fixed_wing": 60.0,
        "hybrid": 60.0,
    },
}


# vehicle_profile_max_turn_rate is NOT here, and is no longer read from
# resources/schema/validation_thresholds.json either: LOFT-V-S08 takes it from the
# simulator's own VEHICLE_PROFILES through loft_edit.contract.
# vehicle_max_turn_rate_deg(), because that is the registry
# RouteSpeedProfilePlanner caps the planned speed by. A threshold the simulator
# owns must not have a second copy on this side.

CORRIDOR_TOPOLOGY_NODE_TYPES = frozenset({
    "vertiport",
    "waypoint",
    "intersection",
    "diverging_point",
})


# --- Canonical-contract vocabulary (mirrors the simulator loader) -----------

#: Editor built-in per-way_type headway assumptions for capacity-derived
#: checks. Keyed on the canonical structural class: a free-form label must
#: never drive a check.
BUILTIN_DEFAULT_HEADWAY_M = {
    "corridor": 120.0,
    "vertiport_terminal": 90.0,
}


#: Appended to every message whose number depends on the assumption above, so a
#: capacity figure is never mistaken for one the operational policy produced.
ASSUMED_HEADWAY_NOTE = " (assumed min_headway; in-trail spacing is not a network attribute)"


# The canonical-contract vocabulary (LEGACY_STATIC_TAG_ALIASES,
# LEGACY_OBJECT_ID_TAG, SEMANTIC_ID_TAG_BY_KIND, LEGACY_GEOMETRY_TAGS,
# WAY_ALTITUDE_TAGS, RETIRED_NETWORK_TAGS_BY_KIND) and the strict parse
# helpers (parse_finite_float, parse_measurement_m, parse_positive_integer)
# are imported from the simulator package via loft_edit.contract, so the
# validator can never drift from the loader it is predicting.


# --- Severity classification -------------------------------------------------
#
# WHY THIS TABLE EXISTS. The owner ran validation and every one of 91 findings
# sat under "Other (91)", so nothing said which of them mattered. Severity was
# being decided one message at a time by whichever level word the call site
# happened to pass, and three checks had it wrong in the direction that costs
# most: LOFT-V-H30, H31 and H34 were "error" on numbers derived from an ASSUMED
# in-trail headway that their own message disclaims.
#
# So the classification is a table, keyed on check id, and it is derived from
# ONE question: does the condition make the simulator's loader REJECT the
# network? That is a question about loft/core/network.py, not about the id's H
# or S prefix, and the rejection path is named per row below.
#
# "error"   - AirspaceNetwork.load_osm raises. The network does not load at all.
# "warning" - the network loads; something is probably not as intended, or the
#             finding is a plausibility judgement the author has to make.
# "info"    - purely informational: a default applying, a loader notice, an
#             auto-split the loader performs for you.
#
# The S family may never be "error": a soft diagnostic is a judgement, and a
# judgement cannot claim the loader rejects. That is asserted, not assumed.
CHECK_SEVERITY: dict[str, str] = {
    # --- the loader rejects (loft/core/network.py, on the LOFT-Sim side) -----
    "LOFT-V-H01": "error",    # missing required semantic {id_tag}
    "LOFT-V-H02": "error",    # unsupported node_type
    "LOFT-V-H07": "error",    # contingency landing site contract
    "LOFT-V-H26": "error",    # duplicate semantic id across kinds
    "LOFT-V-H32": "error",    # no altitude; unparsable altitude measurement
    "LOFT-V-H43": "error",    # the demand loader rejects a malformed <flow>
    # H27 is the loader's own verdict: "error" when load_osm raised, "info" for
    # the stdout notices of a successful load. The one check id whose severity
    # is per-message, and the only one that may be, because it IS the loader
    # speaking rather than a prediction of it.
    "LOFT-V-H27": "error",
    # NOT a rejection, and still an error. The simulator reads a missing
    # coverage_radius as 0.0, and under radius_decay
    # facility_quality_at_distance then returns 0.0 at every distance: the site
    # loads and silently provides no support at all. A warning would be a lie
    # about a CNS site that does nothing.
    "LOFT-V-H40": "error",
    # --- the network loads; advisory ----------------------------------------
    # pad_count, nominal_speed and geofencing_buffer are parsed LENIENTLY by
    # the loader (AirspaceNetwork._osm_lenient_element_tag): a malformed value
    # prints one warning and the element falls back to its default, so the
    # network still loads and these are warnings, not errors.
    "LOFT-V-H06": "warning",  # pad_count not a positive integer: default 1
    "LOFT-V-H13": "warning",  # nominal_speed not > 0: vehicle cruise speed
    "LOFT-V-H17": "warning",  # geofencing_buffer < 0: configured default
    "LOFT-V-H04": "warning",  # authored airspace node no corridor touches
    "LOFT-V-H10": "warning",  # airspace=yes way with no gate tag: ignored
    "LOFT-V-H18": "warning",  # unknown vehicle_access profile
    "LOFT-V-H21": "warning",  # non-way route member: ignored
    "LOFT-V-H22": "warning",  # route with no corridor members
    "LOFT-V-H23": "warning",  # route member is not a corridor way
    "LOFT-V-H24": "warning",  # route is not a consecutive chain
    "LOFT-V-H25": "warning",  # route endpoint is not a vertiport
    "LOFT-V-H29": "warning",  # corridor in a component with no vertiport
    "LOFT-V-H35": "warning",  # legacy alias / object_id: warn-and-ignore
    "LOFT-V-H36": "warning",  # retired network tag: warn-and-ignore
    "LOFT-V-H39": "warning",  # legacy geometry flag: warn-and-default
    "LOFT-V-H41": "warning",  # unknown way_type: warns, treats as corridor
    "LOFT-V-H42": "warning",  # no way_type: silently becomes a corridor
    # Capacity and clearance judgements. These used to be "error", which was
    # the single biggest misclassification here: every number in them is
    # divided by BUILTIN_DEFAULT_HEADWAY_M, an editor ASSUMPTION that the
    # message itself labels as one, and the loader has no opinion on any of
    # them. H30 keeps one error branch - a flow naming a route that does not
    # exist is a real hard failure, not a judgement - and that branch says so.
    "LOFT-V-H30": "warning",
    "LOFT-V-H31": "warning",
    "LOFT-V-H34": "warning",
    # Cross-layer reference into a file the scenario does not contain. The
    # simulator loads network + infrastructure + demand together and rejects
    # this; each file is well formed on its own, which is exactly why no
    # single-layer run can see it.
    "LOFT-V-H45": "error",
    # --- purely informational ------------------------------------------------
    # The scenario inventory, and one row per absent optional input. Absent is a
    # normal authored state, so it is information - but stated, never silence.
    # The one error branch is a scenario with no network at all, which is why
    # H44 is in PER_MESSAGE_SEVERITY_CHECKS.
    "LOFT-V-H44": "info",
    "LOFT-V-H05": "info",     # vertiport has no pad_count: default 1 applies
    "LOFT-V-H12": "info",     # optional corridor attributes unset: defaults
    "LOFT-V-H28": "info",     # the loader auto-splits this way for you
    # --- soft diagnostics: judgements, never rejections ---------------------
    "LOFT-V-S01": "warning",
    "LOFT-V-S02": "warning",
    "LOFT-V-S03": "warning",
    "LOFT-V-S04": "warning",
    "LOFT-V-S06": "warning",
    "LOFT-V-S07": "warning",
    "LOFT-V-S08": "warning",
    "LOFT-V-S12": "info",
    "LOFT-V-S13": "info",
    "LOFT-V-S15": "warning",
    "LOFT-V-S16": "info",
    "LOFT-V-S19": "warning",
    "LOFT-V-S30": "warning",
    "LOFT-V-S32": "warning",
    "LOFT-V-S33": "info",
}


#: The one check id whose severity is legitimately per-message; see H27 above.
PER_MESSAGE_SEVERITY_CHECKS = frozenset({"LOFT-V-H27", "LOFT-V-H30", "LOFT-V-H44"})


def severity_of_check(check_id: str) -> str:
    """The classified severity of one check id.

    An unknown id is "warning": a check nobody classified must not be able to
    claim the loader rejects, and must not be silenced either.
    """
    return CHECK_SEVERITY.get(str(check_id or "").strip(), "warning")


def severity_disagreements(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """Messages whose emitted level disagrees with CHECK_SEVERITY.

    The table above is only worth having if it is the same thing the call sites
    do. This is what makes it so, and it runs on every real report (its result
    is a section of the JSON) rather than only in the tests: a table that agreed
    with the code once is exactly how three checks came to be misclassified.

    PER_MESSAGE_SEVERITY_CHECKS are exempt BY ID and named there with the reason.
    An unclassified id is reported too - the table has to be complete to be a
    classification.
    """
    disagreements: list[dict[str, str]] = []
    for message in messages:
        check_id = str(message.get("check_id", "") or "").strip()
        if not check_id or check_id in PER_MESSAGE_SEVERITY_CHECKS:
            continue
        if check_id not in CHECK_SEVERITY:
            disagreements.append({
                "check_id": check_id,
                "emitted": str(message.get("level", "")),
                "classified": "<unclassified>",
                "object": str(message.get("object", "")),
            })
            continue
        classified = CHECK_SEVERITY[check_id]
        if str(message.get("level", "")) != classified:
            disagreements.append({
                "check_id": check_id,
                "emitted": str(message.get("level", "")),
                "classified": classified,
                "object": str(message.get("object", "")),
            })
    return disagreements


def _to_float(value: object) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _is_positive_number(value: str) -> bool:
    number = _to_float(value)
    return number is not None and number > 0.0


def _message(
    level: str,
    obj: str,
    text: str,
    *,
    check_id: str = "",
    category: str = "hard",
    fix: str = "",
    layer: str = "",
) -> dict[str, str]:
    """One validator finding.

    ``fix`` is an optional machine-readable quick-fix spec for host UIs
    (the JOSM plugin renders it as a Quick Fix button):

    * ``remove_tag:key1,key2`` - delete the named tag(s) from the object the
      finding points at;
    * ``mint_ids`` - mint the missing per-kind semantic ids layer-wide.
    """
    return {
        "level": level,
        "object": obj,
        "message": text,
        "check_id": check_id,
        "category": category,
        "fix": fix,
        # WHICH FILE holds the object this finding is about. Empty means "the
        # network", which is what every single-file run reports and what the
        # JOSM plugin already resolves against. A scenario-wide run fills it in
        # so a finding about a CNS site can be resolved in the infrastructure
        # layer rather than looked for in the network and dropped.
        "layer": layer,
    }


def _public_identity_maps(root: ET.Element) -> dict[str, dict[str, dict[str, str]]]:
    """Map internal OSM references to stable, user-facing semantic IDs.

    Primitive references remain necessary for XML topology, but validation
    reports are a public interface. Missing semantic IDs therefore receive
    deterministic ordinal labels that do not reveal the underlying primitive.
    """

    maps: dict[str, dict[str, dict[str, str]]] = {
        "node": {},
        "way": {},
        "relation": {},
    }
    for kind, id_tag in SEMANTIC_ID_TAG_BY_KIND.items():
        for ordinal, elem in enumerate(root.findall(kind), start=1):
            raw_id = str(elem.get("id", "") or "").strip()
            if not raw_id:
                continue
            semantic_id = str(tags_of(elem).get(id_tag, "") or "").strip()
            value = semantic_id or f"<missing-{id_tag.replace('_', '-')}-{ordinal}>"
            maps[kind][raw_id] = {
                "tag": id_tag,
                "value": value,
                "token": f"{id_tag}:{value}",
            }
    return maps


def _public_identity_value(
    identity_maps: dict[str, dict[str, dict[str, str]]],
    kind: str,
    raw_id: object,
) -> str:
    record = identity_maps.get(kind, {}).get(str(raw_id or ""))
    if record:
        return record["value"]
    id_tag = SEMANTIC_ID_TAG_BY_KIND.get(kind, "semantic_id")
    return f"<missing-{id_tag.replace('_', '-')}>"


def _public_object_token(
    obj: object,
    identity_maps: dict[str, dict[str, dict[str, str]]],
) -> str:
    text = str(obj or "")
    if "," in text:
        return ",".join(
            _public_object_token(part.strip(), identity_maps)
            for part in text.split(",")
        )
    if ":" not in text:
        return text
    prefix, value = text.split(":", 1)
    prefix = prefix.strip()
    value = value.strip()
    if prefix in {"node", "way", "relation"}:
        record = identity_maps.get(prefix, {}).get(value)
        if record:
            return record["token"]
        id_tag = SEMANTIC_ID_TAG_BY_KIND[prefix]
        return f"{id_tag}:<missing-{id_tag.replace('_', '-')}>"
    if prefix == "corridor":
        return f"corridor_id:{value}"
    if prefix == "route":
        return f"route_id:{value}"
    if prefix == "id":
        return f"semantic_id:{value}"
    return text


def _public_message_text(
    message: object,
    identity_maps: dict[str, dict[str, dict[str, str]]],
) -> str:
    text = str(message or "")
    for kind in ("relation", "node", "way"):
        records = identity_maps.get(kind, {})
        for raw_id in sorted(records, key=len, reverse=True):
            record = records[raw_id]
            text = text.replace(f"{kind}:{raw_id}", record["token"])
            text = text.replace(
                f"{kind} {raw_id}",
                f"{record['tag']} {record['value']}",
            )
    return text


def _publicize_validation_sections(
    path: Path,
    tag_report: dict,
    graph_report: dict,
    soft_report: dict,
) -> None:
    root = ET.parse(path).getroot()
    identity_maps = _public_identity_maps(root)
    for report in (tag_report, soft_report):
        for message in report.get("messages", []):
            message["object"] = _public_object_token(message.get("object", ""), identity_maps)
            message["message"] = _public_message_text(message.get("message", ""), identity_maps)

    public_splits = []
    for item in tag_report.get("split_summary", []):
        public_splits.append({
            "corridor_id": _public_identity_value(identity_maps, "way", item.get("way_id")),
            "segments": item.get("segments", 0),
            "split_at": [
                _public_identity_value(identity_maps, "node", node_ref)
                for node_ref in item.get("split_at", [])
            ],
        })
    tag_report["split_summary"] = public_splits

    if graph_report.get("loader_error"):
        graph_report["loader_error"] = _public_message_text(
            graph_report["loader_error"], identity_maps
        )

    for metric in soft_report.get("corridor_metrics", []):
        raw_object = metric.get("object", "")
        metric["object"] = _public_object_token(raw_object, identity_maps)
        if str(metric.get("corridor_id", "")) == str(raw_object):
            raw_way_id = str(raw_object).split(":", 1)[1] if ":" in str(raw_object) else ""
            metric["corridor_id"] = _public_identity_value(identity_maps, "way", raw_way_id)


def _load_thresholds(path: Path | None = None) -> dict:
    thresholds = json.loads(json.dumps(DEFAULT_THRESHOLDS))
    candidates = []
    if path:
        candidates.append(path)
    candidates.append(VALIDATION_THRESHOLDS_JSON)
    for candidate in candidates:
        if not candidate or not candidate.exists():
            continue
        try:
            with open(candidate, "r", encoding="utf-8") as f:
                override = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        _deep_update(thresholds, override)
        break
    return thresholds


def _deep_update(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_update(base[key], value)
        else:
            base[key] = value
    return base


def _range_contains(value: float, bounds: list[float]) -> bool:
    if len(bounds) != 2:
        return False
    return float(bounds[0]) <= value <= float(bounds[1])


def _display_check(msg: dict[str, str]) -> str:
    check_id = msg.get("check_id", "")
    return f"{check_id} " if check_id else ""


def _known_vehicle_profiles() -> set[str]:
    """Read the editor schema's `vehicle_profiles` list. Fallback to a permissive
    set if the schema is missing."""
    schema_path = SCHEMA_JSON
    try:
        with open(schema_path, "r", encoding="utf-8") as f:
            schema = json.load(f)
        return {str(p) for p in schema.get("vehicle_profiles", [])}
    except (OSError, json.JSONDecodeError):
        return {"all", "quadrotor", "fixed_wing", "hybrid"}


def _split_csv(value: str) -> list[str]:
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def _restates_simulator_default(current: str, default_text: str) -> bool:
    """Whether an authored tag merely repeats the simulator default.

    Numeric-aware, mirroring the one-time migration: ``1`` and ``1.0`` both
    restate a ``1.0`` default; anything else is a plain string match. A value
    that DIFFERS from the default is an authored choice and is never flagged.
    """
    text = str(current).strip()
    if text == default_text:
        return True
    try:
        return float(text) == float(default_text)
    except (TypeError, ValueError):
        return False


def _schema_optional_defaults() -> tuple[
    dict[str, dict[str, str]], dict[str, dict[str, str]]
]:
    """Per-class optional-attribute defaults from the generated schema.

    Returns ``(node_defaults, way_defaults)``, each mapping a class name to
    ``{attribute: simulator_default_text}``. Attributes without a recorded
    simulator default are omitted. Empty tables when the schema file is
    unreadable: the check silently stands down rather than guessing a
    vocabulary.
    """
    schema_path = SCHEMA_JSON
    try:
        with open(schema_path, "r", encoding="utf-8") as f:
            schema = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}, {}

    def defaults_of(section: object) -> dict[str, dict[str, str]]:
        table: dict[str, dict[str, str]] = {}
        if not isinstance(section, dict):
            return table
        for class_name, spec in section.items():
            row: dict[str, str] = {}
            optional = spec.get("optional") if isinstance(spec, dict) else None
            for key, attr in (optional or {}).items():
                if not isinstance(attr, dict):
                    continue
                default = str(attr.get("simulator_default", "") or "").strip()
                if default:
                    row[str(key)] = default
            table[str(class_name)] = row
        return table

    return (
        defaults_of(schema.get("node_types")),
        defaults_of(schema.get("way_types")),
    )


def _restated_default_messages(root: ET.Element) -> list[dict[str, str]]:
    """LOFT-V-S33: an optional tag that merely restates the simulator default.

    The old materialize-everything writers stamped every default as a tag
    (``smoothing_weight="1.0"``, ``pad_count="1"``, ...), so a
    network mixing tag eras shows the same attribute as "set by you" on some
    objects and "simulator default" on others. The value is not wrong - the
    simulator behaves identically either way - so the finding is
    informational, and it carries a quick fix that removes the tag(s). The
    comparison is numeric-aware, the same rule the one-time migration
    applies when it drops restated defaults.
    """
    node_defaults, way_defaults = _schema_optional_defaults()
    if not node_defaults and not way_defaults:
        return []
    messages: list[dict[str, str]] = []
    loader_node_refs = corridor_node_refs(root)

    def restated_pairs(
        tags: dict[str, str], defaults: dict[str, str]
    ) -> list[tuple[str, str]]:
        pairs: list[tuple[str, str]] = []
        for key, default_text in defaults.items():
            current = str(tags.get(key, "") or "").strip()
            if current and _restates_simulator_default(current, default_text):
                pairs.append((key, current))
        return pairs

    def restated_message(kind: str, elem_id: str, pairs: list[tuple[str, str]]) -> dict[str, str]:
        return _message(
            "info",
            f"{kind}:{elem_id}",
            "optional attribute(s) restate the simulator default and can be "
            "removed: " + ", ".join(f"{key}={value}" for key, value in pairs),
            check_id="LOFT-V-S33",
            category="soft",
            fix="remove_tag:" + ",".join(key for key, _ in pairs),
        )

    for node in root.findall("node"):
        tags = tags_of(node)
        node_type = str(tags.get("node_type", "") or "").strip()
        if node_type in INFRASTRUCTURE_SITE_NODE_TYPES:
            continue
        is_intended_airspace = (
            tags.get("airspace") == "yes" or tags.get("node_type") is not None
        )
        is_used_by_corridor = str(node.get("id", "") or "") in loader_node_refs
        if not (is_intended_airspace or is_used_by_corridor):
            continue
        defaults = node_defaults.get(node_type or "waypoint")
        if not defaults:
            continue
        pairs = restated_pairs(tags, defaults)
        if pairs:
            messages.append(restated_message("node", node.get("id", ""), pairs))

    for way in root.findall("way"):
        if not is_corridor_way(way):
            continue
        tags = tags_of(way)
        way_type = str(tags.get("way_type", "") or "").strip() or "corridor"
        defaults = way_defaults.get(way_type)
        if not defaults:
            continue
        pairs = restated_pairs(tags, defaults)
        if pairs:
            messages.append(restated_message("way", way.get("id", ""), pairs))

    return messages


def _flow_attribute(flow_elem: ET.Element, key: str) -> str:
    """One <flow> value, tolerating a legacy element-text demand document."""
    value = flow_elem.get(key)
    if value is not None:
        return str(value)
    return str(flow_elem.findtext(key) or "")


def _route_flow_rate_per_hour(flow_elem: ET.Element) -> float:
    """Expected arrivals per hour of one <flow> row.

    The five arrival parameters are mutually exclusive and have no synonyms:
    arrival_rate, arrival_rate_per_hour, period, probability, count.
    """
    value = _to_float(_flow_attribute(flow_elem, "arrival_rate_per_hour"))
    if value is not None and value >= 0.0:
        return value
    rate = _to_float(_flow_attribute(flow_elem, "arrival_rate"))
    if rate is not None and rate >= 0.0:
        return rate * 3600.0
    period = _to_float(_flow_attribute(flow_elem, "period"))
    if period is not None and period > 0.0:
        return 3600.0 / period
    probability = _to_float(_flow_attribute(flow_elem, "probability"))
    if probability is not None and probability >= 0.0:
        return probability * 3600.0
    count = _to_float(_flow_attribute(flow_elem, "count"))
    return max(count or 0.0, 0.0)


def _assumed_min_headway(tags: dict[str, str]) -> float | None:
    """The headway the editor ASSUMES for a corridor's capacity preview.

    In-trail spacing is an operational policy, not a network attribute: it is
    configured outside the network and this editor does not read it. The
    capacity numbers below are therefore an order-of-magnitude preview built on
    a fixed per-way_type assumption, and every message derived from one says so.
    """
    return BUILTIN_DEFAULT_HEADWAY_M.get(resolve_way_type(tags))


def _corridor_capacity_per_hour(
    tags: dict[str, str],
    headway_m: float | None,
) -> float | None:
    speed = _to_float(tags.get("nominal_speed"))
    if speed is None or speed <= 0.0 or headway_m is None or headway_m <= 0.0:
        return None
    return speed / headway_m * 3600.0


# _available_turn_radius is GONE, and must not come back.
#
# It fitted a fillet to each authored corner -- 0.5 * min(leg) / tan(theta / 2)
# -- and LOFT-V-S08 called the result "the radius the simulator will fly". The
# simulator measures nothing of the kind: RouteSpeedProfilePlanner samples the
# corridor at (d - w, d, d + w) over a fixed 25 m window and takes
# kappa = theta / w. The two answers are unrelated, and the fillet's was
# optimistic by 2.8x on priority_corridor_001 of the shipped case study while
# passing four more corridors the simulator flies 12-30 % below their authored
# nominal_speed. LOFT-V-S08 now calls the planner's estimator through
# loft_edit.contract.simulator_curvature_speed_cap_mps; there is no second
# implementation on this side to disagree with it.


def _flow_record_schema() -> dict:
    """The generated demand/flow record, or {} when the schema is unreadable."""
    schema_path = SCHEMA_JSON
    try:
        with open(schema_path, "r", encoding="utf-8") as f:
            schema = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    flow = schema.get("demand", {}).get("flow", {})
    return flow if isinstance(flow, dict) else {}


def _demand_flow_messages(demand_file: Path | None) -> list[dict[str, str]]:
    """LOFT-V-H43: validate <flow> rows against the generated flow record.

    The record (schema demand/flow) is generated from the simulator loader's
    exported key sets, and its two ONE-OF groups are first-class structure:
    path = route_id XOR (origin + destination), arrival = exactly one of the
    five arrival parameters. A violation here is a hard load error in the
    simulator, so the severity is error. Unknown attributes are rejected by
    the loader too. The check silently stands down when either the demand
    file or the generated schema is absent.
    """
    if demand_file is None or not demand_file.exists():
        return []
    flow_record = _flow_record_schema()
    if not flow_record:
        return []
    try:
        demand_root = ET.parse(demand_file).getroot()
    except ET.ParseError as exc:
        return [_message(
            "error",
            "demand",
            f"could not parse demand file for flow record validation: {exc}",
            check_id="LOFT-V-H43",
        )]

    known_keys = set(flow_record.get("required", {}))
    known_keys |= set(flow_record.get("path_attributes", {}))
    known_keys |= set(flow_record.get("arrival_parameters", {}))
    known_keys |= set(flow_record.get("optional", {}))
    one_of_groups = flow_record.get("one_of_groups", {})
    arrival_model_values = set(
        flow_record.get("optional", {})
        .get("arrival_model", {})
        .get("values", [])
    )

    messages: list[dict[str, str]] = []
    flow_id_owners: dict[str, list[str]] = defaultdict(list)
    for index, flow_elem in enumerate(demand_root.findall("./flows/flow"), start=1):
        flow_id = str(flow_elem.get("flow_id") or "").strip()
        token = f"flow_id:{flow_id}" if flow_id else f"flow:#{index}"
        authored = {
            key: str(value).strip()
            for key, value in flow_elem.attrib.items()
            if str(value).strip()
        }

        if not flow_id:
            messages.append(_message(
                "error",
                token,
                "missing required flow_id; the editor normally generates f0, f1, ... when a flow is created",
                check_id="LOFT-V-H43",
            ))
        else:
            flow_id_owners[flow_id].append(token)

        unknown = sorted(set(authored) - known_keys)
        if unknown:
            messages.append(_message(
                "error",
                token,
                "unknown flow attribute(s) rejected by the simulator loader: "
                + ", ".join(unknown),
                check_id="LOFT-V-H43",
                fix="remove_tag:" + ",".join(unknown),
            ))

        for group_name, group in one_of_groups.items():
            choices = group.get("choices", [])
            satisfied = [
                choice
                for choice in choices
                if all(authored.get(key) for key in choice.get("keys", []))
            ]
            touched = [
                choice
                for choice in choices
                if any(authored.get(key) for key in choice.get("keys", []))
            ]
            if len(touched) > 1:
                names = ", ".join(str(choice.get("name", "?")) for choice in touched)
                messages.append(_message(
                    "error",
                    token,
                    f"the '{group_name}' choice must be made exactly one way; "
                    f"this flow mixes: {names}",
                    check_id="LOFT-V-H43",
                ))
            elif not satisfied and group.get("required"):
                partial = touched[0] if touched else None
                if partial is not None:
                    missing = [
                        key
                        for key in partial.get("keys", [])
                        if not authored.get(key)
                    ]
                    messages.append(_message(
                        "error",
                        token,
                        f"incomplete '{group_name}' choice "
                        f"'{partial.get('name', '?')}': missing "
                        + ", ".join(missing),
                        check_id="LOFT-V-H43",
                    ))
                else:
                    options = " / ".join(
                        str(choice.get("name", "?")) for choice in choices
                    )
                    messages.append(_message(
                        "error",
                        token,
                        f"no '{group_name}' choice made; author exactly one "
                        f"of: {options}",
                        check_id="LOFT-V-H43",
                    ))

        model = authored.get("arrival_model", "")
        if model and arrival_model_values and model not in arrival_model_values:
            messages.append(_message(
                "error",
                token,
                f"unknown arrival_model '{model}'; one of: "
                + ", ".join(sorted(arrival_model_values)),
                check_id="LOFT-V-H43",
            ))
    for flow_id, owners in sorted(flow_id_owners.items()):
        if len(owners) > 1:
            messages.append(_message(
                "error",
                f"flow_id:{flow_id}",
                "duplicate flow_id used by " + ", ".join(owners),
                check_id="LOFT-V-H43",
            ))
    return messages


def _route_capacity_messages(
    root: ET.Element,
    demand_file: Path | None,
) -> list[dict[str, str]]:
    if demand_file is None or not demand_file.exists():
        return []
    try:
        demand_root = ET.parse(demand_file).getroot()
    except ET.ParseError as exc:
        return [_message(
            "error",
            "demand",
            f"could not parse demand file for route capacity validation: {exc}",
            check_id="LOFT-V-H30",
        )]

    route_flows: dict[str, float] = defaultdict(float)
    for flow_elem in demand_root.findall("./flows/flow"):
        route_id = str(
            flow_elem.get("route")
            or flow_elem.findtext("route")
            or flow_elem.get("route_id")
            or flow_elem.findtext("route_id")
            or ""
        ).strip()
        if route_id:
            route_flows[route_id] += _route_flow_rate_per_hour(flow_elem)
    if not route_flows:
        return []

    identity_maps = _public_identity_maps(root)
    way_tags = {
        way.get("id", ""): tags_of(way)
        for way in root.findall("way")
        if way.get("id")
    }
    # Capacity per way, derived from the ASSUMED per-way_type headway - see
    # _assumed_min_headway. Every message built from one says so.
    way_capacities: dict[str, float] = {}
    for way_id, tags in way_tags.items():
        capacity = _corridor_capacity_per_hour(tags, _assumed_min_headway(tags))
        if capacity is not None:
            way_capacities[way_id] = capacity

    route_records: dict[str, dict[str, object]] = {}
    route_aliases: dict[str, str] = {}
    for relation in root.findall("relation"):
        tags = tags_of(relation)
        if not is_route_relation(tags):
            continue
        rel_id = relation.get("id", "")
        if not rel_id:
            continue
        way_ids = [
            member.get("ref", "")
            for member in relation.findall("member")
            if member.get("type") == "way" and member.get("ref")
        ]
        route_id = str(tags.get("route_id", "") or "").strip()
        route_records[rel_id] = {
            "relation_id": rel_id,
            "label": route_id or "<missing-route-id>",
            "way_ids": way_ids,
        }
        if route_id:
            route_aliases[route_id] = rel_id

    messages: list[dict[str, str]] = []
    aggregate_flow_by_way: dict[str, float] = defaultdict(float)
    for route_id, flow in sorted(route_flows.items()):
        rel_id = route_aliases.get(route_id)
        if not rel_id:
            messages.append(_message(
                "error",
                f"route:{route_id}",
                f"route demand references unknown route '{route_id}'",
                check_id="LOFT-V-H30",
            ))
            continue
        record = route_records[rel_id]
        way_ids = [way_id for way_id in record["way_ids"] if way_id in way_tags]
        capacities = [way_capacities[way_id] for way_id in way_ids if way_id in way_capacities]
        for way_id in way_ids:
            aggregate_flow_by_way[way_id] += flow
        if not capacities:
            continue
        bottleneck = min(capacities)
        if flow > bottleneck:
            note = ASSUMED_HEADWAY_NOTE
            # WARNING: every number here is divided by the ASSUMED per-way_type
            # headway the note names. The unknown-route branch above stays an
            # error because a flow naming a route that does not exist is a real
            # hard failure, not a judgement - which is why H30 is in
            # PER_MESSAGE_SEVERITY_CHECKS.
            messages.append(_message(
                "warning",
                f"relation:{record['relation_id']}",
                f"route demand {flow:.1f}/h exceeds route bottleneck capacity {bottleneck:.1f}/h{note}",
                check_id="LOFT-V-H30",
            ))

    for way_id, flow in sorted(aggregate_flow_by_way.items()):
        capacity = way_capacities.get(way_id)
        if capacity is None:
            continue
        if flow > capacity:
            corridor_id = (
                way_tags.get(way_id, {}).get("corridor_id")
                or _public_identity_value(identity_maps, "way", way_id)
            )
            note = ASSUMED_HEADWAY_NOTE
            # WARNING, for the same reason as H30's capacity branch: the
            # capacity it is compared against comes from an assumed headway.
            messages.append(_message(
                "warning",
                f"way:{way_id}",
                f"aggregated route flow {flow:.1f}/h exceeds corridor capacity {capacity:.1f}/h on {corridor_id}{note}",
                check_id="LOFT-V-H31",
            ))
    return messages


def _contract_violation_messages(root: ET.Element) -> list[dict[str, str]]:
    """Canonical-contract messages mirroring the simulator loader.

    The loader WARNS AND IGNORES the formerly-forbidden and retired tags
    instead of rejecting the network, so these checks are warnings.

    LOFT-V-H35 (warning): legacy static tag aliases, and the retired
                `object_id` tag (ignored; rename to the per-kind
                node_id / corridor_id / route_id).
    LOFT-V-H36 (warning): retired network tags, per element kind, straight
                from the simulator's RETIRED_NETWORK_TAGS_BY_KIND registry
                (direction, priority_corridor, corridor_type, resource_type,
                service_class, priority_level, relation name). Also covers
                the editor's own retired `demand:*` tag-stamping vocabulary
                on relations. Warn-and-ignore in the loader; each finding
                carries a remove_tag Quick Fix.
    LOFT-V-H39 (warning): legacy geometry flags, way-level altitude tags,
                malformed smoothing_anchor / smoothing_weight values
                (ignored / defaulted with a warning).

    The tag scans run over ALL element kinds (node, way, relation) to mirror
    the loader's per-element warnings.
    """
    messages: list[dict[str, str]] = []
    airspace_node_refs = corridor_node_refs(root)
    for kind in ("node", "way", "relation"):
        id_tag = SEMANTIC_ID_TAG_BY_KIND[kind]
        for elem in root.findall(kind):
            elem_id = elem.get("id", "")
            token = f"{kind}:{elem_id}"
            tags = tags_of(elem)

            # Retired-tag rule, driven by the simulator's own registry so a
            # simulator-side retirement reaches this validator without a code
            # change here. Scoped to the elements the loader ingests (its
            # warnings are per ingested element); each finding carries a
            # remove_tag Quick Fix.
            ingested = (
                (kind == "way" and is_corridor_way(elem))
                or (kind == "relation" and is_route_relation(tags))
                or (
                    kind == "node"
                    and (elem_id in airspace_node_refs or "node_type" in tags)
                )
            )
            retired_hits = (
                sorted(set(tags) & set(RETIRED_NETWORK_TAGS_BY_KIND.get(kind, ())))
                if ingested
                else []
            )
            if kind == "relation":
                # The retired demand:* tag-stamping vocabulary (deleted from
                # the editor) may survive in old files on any relation.
                retired_hits += sorted(
                    key for key in tags if key.startswith("demand:")
                )
            for key in retired_hits:
                messages.append(_message(
                    "warning",
                    token,
                    f"retired tag '{key}' is ignored by the simulator loader "
                    "with a warning; nothing reads it - remove it",
                    check_id="LOFT-V-H36",
                    fix=f"remove_tag:{key}",
                ))

            alias_hits = sorted(set(tags) & set(LEGACY_STATIC_TAG_ALIASES))
            if alias_hits:
                renames = ", ".join(
                    f"{key} -> {LEGACY_STATIC_TAG_ALIASES[key]}" for key in alias_hits
                )
                messages.append(_message(
                    "warning",
                    token,
                    "legacy static tag alias(es) are ignored by the simulator loader "
                    f"with a warning; rename: {renames}",
                    check_id="LOFT-V-H35",
                ))

            if LEGACY_OBJECT_ID_TAG in tags:
                public_name = {
                    "node_id": "Node ID",
                    "corridor_id": "Corridor ID",
                    "route_id": "Route ID",
                }[id_tag]
                messages.append(_message(
                    "warning",
                    token,
                    "legacy shared-ID tag is ignored by the simulator loader; "
                    f"replace object_id with a unique {id_tag} ({public_name})",
                    check_id="LOFT-V-H35",
                ))

            for key in sorted(set(tags) & LEGACY_GEOMETRY_TAGS):
                messages.append(_message(
                    "warning",
                    token,
                    f"legacy geometry flag '{key}' is ignored by the simulator loader "
                    "with a warning; materialize altitude behavior as 3-D waypoints",
                    check_id="LOFT-V-H39",
                ))

            if kind == "way":
                for key in sorted(set(tags) & WAY_ALTITUDE_TAGS):
                    messages.append(_message(
                        "warning",
                        token,
                        f"'{key}' on a way is ignored by the simulator loader with a "
                        "warning; altitude lives only on nodes",
                        check_id="LOFT-V-H39",
                    ))

            anchor = tags.get("smoothing_anchor")
            if anchor is not None and str(anchor).strip() not in {"true", "false"}:
                messages.append(_message(
                    "warning",
                    token,
                    f"smoothing_anchor '{anchor}' is not exactly 'true' or 'false'; "
                    "the simulator loader warns and uses the default (false)",
                    check_id="LOFT-V-H39",
                ))

            weight = tags.get("smoothing_weight")
            if weight is not None:
                parsed_weight = parse_finite_float(weight)
                if parsed_weight is None or parsed_weight <= 0.0:
                    messages.append(_message(
                        "warning",
                        token,
                        f"smoothing_weight '{weight}' is not a complete finite number > 0; "
                        "the simulator loader warns and uses the default (1.0)",
                        check_id="LOFT-V-H39",
                    ))

    return messages


def tag_level_report(
    path: Path,
    demand_file: Path | None = None,
) -> dict:
    tree = ET.parse(path)
    root = tree.getroot()
    identity_maps = _public_identity_maps(root)

    messages: list[dict[str, str]] = []
    node_type_counts: Counter[str] = Counter()
    way_type_counts: Counter[str] = Counter()
    authored_corridor_ways = 0
    airspace_nodes = 0

    loader_node_refs = corridor_node_refs(root)
    intended_node_ids = authored_airspace_node_ids(root)
    nt_index = node_type_index(root)
    shared_refs = compute_shared_corridor_refs(root)
    vehicle_profiles = _known_vehicle_profiles()

    semantic_ids_seen: dict[str, list[str]] = defaultdict(list)

    def check_semantic_id(kind: str, elem_id: str, tags: dict[str, str]) -> None:
        """LOFT-V-H01: per-kind semantic id (node_id/corridor_id/route_id) must
        be present and non-blank. Ids share ONE namespace across kinds (H26)."""
        id_tag = SEMANTIC_ID_TAG_BY_KIND[kind]
        token = f"{kind}:{elem_id}"
        if id_tag in tags:
            semantic_id = str(tags.get(id_tag, "")).strip()
            if semantic_id:
                semantic_ids_seen[semantic_id].append(token)
            else:
                messages.append(_message(
                    "error", token, f"{id_tag} is blank",
                    check_id="LOFT-V-H01", fix="mint_ids"))
        else:
            messages.append(_message(
                "error", token, f"missing {id_tag}",
                check_id="LOFT-V-H01", fix="mint_ids"))

    # --- Node checks ---------------------------------------------------------
    for node in root.findall("node"):
        node_id = node.get("id", "")
        tags = tags_of(node)
        # CNS site predicate: node_type in the three canonical site values.
        # (Legacy markers such as infrastructure_type / object_type are
        # retired and no longer accepted.)
        is_infrastructure = (
            str(tags.get("node_type", "")).strip() in INFRASTRUCTURE_SITE_NODE_TYPES
        )
        is_intended_airspace = (
            tags.get("airspace") == "yes" or tags.get("node_type") is not None
        )
        is_used_by_corridor = node_id in loader_node_refs
        if not (is_intended_airspace or is_used_by_corridor):
            continue

        check_semantic_id("node", node_id, tags)

        if is_infrastructure and not is_used_by_corridor:
            node_type = str(tags.get("node_type", "")).strip()
            # A site carries the parameters its author set; anything outside
            # the canonical vocabulary is a value the simulator will never
            # read, so flag it here. An ABSENT canonical parameter is the
            # normal authored state and is never reported: the simulator reads
            # each one with a built-in default.
            allowed = cns_site_parameter_keys(node_type) | {
                "node_id",
                "node_type",
            }
            unknown_keys = sorted(set(tags) - allowed)
            if unknown_keys:
                messages.append(_message(
                    "warning",
                    f"node:{node_id}",
                    "CNS site carries non-canonical parameter tag(s) the "
                    "simulator does not read: "
                    + ", ".join(unknown_keys),
                    check_id="LOFT-V-S30",
                    category="soft",
                ))
            # coverage_radius is the one site parameter that is REQUIRED
            # rather than defaulted. The simulator reads it as
            # _float_tag(tags, "coverage_radius", 0.0), and under radius_decay
            # - the model in force whenever the model key is absent -
            # facility_quality_at_distance returns 0.0 for radius <= 0, so an
            # unset radius does not inherit a default, it silently switches
            # the site off. Missing and non-positive are the same error.
            radius = tags.get("coverage_radius")
            if not radius:
                messages.append(_message(
                    "error",
                    f"node:{node_id}",
                    "CNS site is missing the required coverage_radius; the "
                    "simulator would read it as 0 and the site would provide "
                    "no support at all",
                    check_id="LOFT-V-H40",
                ))
            elif not _is_positive_number(radius):
                messages.append(_message(
                    "error",
                    f"node:{node_id}",
                    "CNS site coverage_radius must be positive",
                    check_id="LOFT-V-H40",
                ))
            for quality_key in ("min_quality", "max_quality"):
                raw_quality = tags.get(quality_key)
                if raw_quality:
                    value = _to_float(raw_quality)
                    if value is None or value < 0.0 or value > 1.0:
                        messages.append(_message(
                            "warning",
                            f"node:{node_id}",
                            f"CNS site {quality_key} should be in [0, 1]",
                            check_id="LOFT-V-S32",
                            category="soft",
                        ))
            continue

        airspace_nodes += 1

        node_type = str(tags.get("node_type", "waypoint") or "waypoint").strip()
        node_type_counts[node_type] += 1

        if node_type not in NODE_TYPES:
            # The rename hint used to live in a separate MapCSS rule, which
            # double-reported with this one AND with the generic unknown-value
            # rule beside it - a retired CNS spelling drew three findings for
            # one tag. It is a clause of this message now.
            hint = ""
            if node_type in CNS_SITE_NODE_TYPE_RENAMES:
                hint = (
                    f"; the CNS dimensions abbreviate, so this is "
                    f"'{CNS_SITE_NODE_TYPE_RENAMES[node_type]}' and it belongs "
                    "on the infrastructure layer, not the network"
                )
            messages.append(_message(
                "error",
                f"node:{node_id}",
                f"unknown node_type '{node_type}' - the simulator loader rejects it "
                f"(only {'|'.join(sorted(NODE_TYPES))} are valid on the network, "
                f"and {'|'.join(sorted(INFRASTRUCTURE_SITE_NODE_TYPES))} on the "
                "infrastructure layer; legacy aliases like merge/diverge and "
                f"wrong case are not accepted){hint}",
                check_id="LOFT-V-H02",
            ))
        altitude_text = str(tags.get("altitude", "")).strip()
        if not altitude_text:
            messages.append(_message(
                "error",
                f"node:{node_id}",
                "airspace node missing required altitude (required on every corridor node, "
                "including vertiports - typically altitude=0)",
                check_id="LOFT-V-H32",
            ))
        elif parse_measurement_m(altitude_text) is None:
            messages.append(_message(
                "error",
                f"node:{node_id}",
                f"altitude '{altitude_text}' does not fully parse as a finite measurement "
                "(number with optional m/ft unit)",
                check_id="LOFT-V-H32",
            ))

        # Loader-drop warning: topology node but no corridor touches it.
        # Standalone point assets such as contingency landing sites and CNS
        # infrastructure sites are intentionally isolated, so they must not be
        # reported here.
        if node_type in CORRIDOR_TOPOLOGY_NODE_TYPES and not is_used_by_corridor:
            messages.append(_message(
                "warning",
                f"node:{node_id}",
                "airspace node has no incident corridor way and will be ignored by the editor loader",
                check_id="LOFT-V-H04",
            ))

        if node_type == "vertiport":
            pad_count = tags.get("pad_count")
            if not pad_count:
                messages.append(_message(
                    "info",
                    f"node:{node_id}",
                    "vertiport has no pad_count - the simulator default (1) applies",
                    check_id="LOFT-V-H05",
                    category="hard",
                ))
            elif parse_positive_integer(pad_count) is None:
                messages.append(_message(
                    "warning",
                    f"node:{node_id}",
                    "pad_count must be a positive integer; the simulator "
                    "ignores this value and uses the default (1)",
                    check_id="LOFT-V-H06",
                ))
        elif node_type == "cont_site":
            vehicle_access = str(tags.get("vehicle_access", "") or "").strip()
            if not vehicle_access:
                messages.append(_message(
                    "error",
                    f"node:{node_id}",
                    "contingency landing site missing required vehicle_access",
                    check_id="LOFT-V-H07",
                ))
            else:
                tokens = _split_csv(vehicle_access)
                unknown = [
                    token for token in tokens
                    if token != "all" and token not in vehicle_profiles
                ]
                if unknown:
                    messages.append(_message(
                        "warning",
                        f"node:{node_id}",
                        f"contingency landing site vehicle_access has unknown profile(s): "
                        f"{','.join(sorted(unknown))}",
                        check_id="LOFT-V-H18",
                    ))
            max_landing = str(tags.get("max_landing_rate_per_hour", "") or "").strip()
            if not max_landing:
                messages.append(_message(
                    "error",
                    f"node:{node_id}",
                    "contingency landing site missing required max_landing_rate_per_hour",
                    check_id="LOFT-V-H07",
                ))
            elif not _is_positive_number(max_landing):
                messages.append(_message(
                    "error",
                    f"node:{node_id}",
                    "contingency landing site max_landing_rate_per_hour must be positive",
                    check_id="LOFT-V-H07",
                ))

    # --- Way checks ----------------------------------------------------------
    authored_ways: list[tuple[str, list[str]]] = []  # (way_id, refs)
    #: key -> number of corridors leaving that optional attribute unset.
    inherited_attribute_counts: dict[str, int] = {}
    for way in root.findall("way"):
        way_id = way.get("id", "")
        tags = tags_of(way)
        is_gate_way = is_corridor_way(way)
        is_intended_airspace_way = tags.get("airspace") == "yes" or is_gate_way
        if not is_intended_airspace_way:
            continue

        refs = [nd.get("ref") for nd in way.findall("nd") if nd.get("ref")]
        if is_gate_way:
            authored_corridor_ways += 1
            way_type_counts[resolve_way_type(tags)] += 1
            authored_ways.append((way_id, refs))
        else:
            messages.append(_message(
                "warning",
                f"way:{way_id}",
                "airspace=yes way carries none of the gate tags "
                f"({', '.join(AIRSPACE_WAY_GATE_TAGS)}) and will be ignored by the simulator",
                check_id="LOFT-V-H10",
            ))

        check_semantic_id("way", way_id, tags)

        raw_way_type = str(tags.get("way_type", "") or "").strip()
        if raw_way_type and raw_way_type not in WAY_TYPES:
            messages.append(_message(
                "warning",
                f"way:{way_id}",
                f"unknown way_type '{raw_way_type}' - the simulator warns and treats "
                f"it as 'corridor' (canonical values: {', '.join(WAY_TYPES)})",
                check_id="LOFT-V-H41",
            ))
        if not str(tags.get("way_type", "") or "").strip():
            messages.append(_message(
                "warning",
                f"way:{way_id}",
                "no way_type: the structural class is never derived from "
                "another tag, so this way silently becomes a plain corridor. "
                f"Author way_type explicitly (one of: {', '.join(WAY_TYPES)})",
                check_id="LOFT-V-H42",
            ))
        if not is_gate_way:
            continue

        # An unset optional attribute is the NORMAL authored state now, not a
        # possible oversight: creation writes only the required set, and the
        # plugin's Schema panel shows the inherited value against the selected
        # object. Reporting it per element used to be one line per corridor
        # per attribute, which buried the real findings. Counted once and
        # summarised below instead.
        for key in ("nominal_speed", "vehicle_access"):
            if not tags.get(key):
                inherited_attribute_counts[key] = (
                    inherited_attribute_counts.get(key, 0) + 1
                )

        # Parsed exactly as the loader parses them (a finite number with an
        # optional m/ft unit), and with the loader's bounds: nominal_speed > 0,
        # geofencing_buffer >= 0. A value outside them is ignored with a
        # warning, so the finding is a warning too.
        speed_text = str(tags.get("nominal_speed") or "").strip()
        if speed_text:
            speed_value = parse_measurement_m(speed_text)
            if speed_value is None or speed_value <= 0.0:
                messages.append(_message(
                    "warning",
                    f"way:{way_id}",
                    "nominal_speed must be positive; the simulator ignores "
                    "this value and uses the vehicle cruise speed",
                    check_id="LOFT-V-H13",
                ))
        buffer_text = str(tags.get("geofencing_buffer") or "").strip()
        if buffer_text:
            buffer_value = parse_measurement_m(buffer_text)
            if buffer_value is None or buffer_value < 0.0:
                messages.append(_message(
                    "warning",
                    f"way:{way_id}",
                    "geofencing_buffer must be a non-negative distance; the "
                    "simulator ignores this value and uses the configured "
                    "separation.geofencing_buffer",
                    check_id="LOFT-V-H17",
                ))

        # Vehicle-access tokens must be either "all" or a known profile
        va = tags.get("vehicle_access", "")
        if va:
            tokens = _split_csv(va)
            unknown = [tok for tok in tokens if tok != "all" and tok not in vehicle_profiles]
            if unknown:
                messages.append(_message(
                    "warning",
                    f"way:{way_id}",
                    f"vehicle_access has unknown profile(s): {','.join(sorted(unknown))}",
                    check_id="LOFT-V-H18",
                ))

    if inherited_attribute_counts:
        summary = ", ".join(
            f"{key} on {count} corridor(s)"
            for key, count in sorted(inherited_attribute_counts.items())
        )
        messages.append(_message(
            "info",
            "network",
            "optional corridor attributes left unset, so the simulator "
            f"default applies: {summary}. This is the normal authored state - "
            "creation writes only the required attributes and the Schema "
            "panel shows what each unset attribute resolves to",
            check_id="LOFT-V-H12",
        ))

    # --- Route relation checks ------------------------------------------------
    route_relations = 0
    corridor_way_refs = {way_id: refs for way_id, refs in authored_ways}
    all_way_ids = {way.get("id", "") for way in root.findall("way")}
    for relation in root.findall("relation"):
        rel_id = relation.get("id", "")
        tags = tags_of(relation)
        if not is_route_relation(tags):
            continue
        route_relations += 1

        check_semantic_id("relation", rel_id, tags)

        member_way_ids = []
        for member_index, member in enumerate(relation.findall("member"), start=1):
            member_type = member.get("type", "")
            member_ref = member.get("ref", "")
            if member_type != "way":
                messages.append(_message(
                    "warning",
                    f"relation:{rel_id}",
                    f"route member #{member_index} is not a corridor way and will be ignored",
                    check_id="LOFT-V-H21",
                ))
                continue
            member_way_ids.append(member_ref)

        if not member_way_ids:
            messages.append(_message("warning", f"relation:{rel_id}", "route has no corridor way members - editor route resolver will skip this route", check_id="LOFT-V-H22"))
            continue

        invalid_members = []
        for way_id in member_way_ids:
            if way_id not in corridor_way_refs:
                public_corridor_id = _public_identity_value(identity_maps, "way", way_id)
                if way_id in all_way_ids:
                    invalid_members.append(f"corridor_id:{public_corridor_id} (not an airspace way)")
                else:
                    invalid_members.append("corridor_id:<missing-corridor-id> (missing)")
        if invalid_members:
            messages.append(_message(
                "warning",
                f"relation:{rel_id}",
                f"route members are not corridor ways: {', '.join(invalid_members)} - editor route resolver will skip this route",
                check_id="LOFT-V-H23",
            ))
            continue

        for upstream_id, downstream_id in zip(member_way_ids, member_way_ids[1:]):
            if corridor_way_refs[upstream_id][-1] != corridor_way_refs[downstream_id][0]:
                upstream_corridor = _public_identity_value(identity_maps, "way", upstream_id)
                downstream_corridor = _public_identity_value(identity_maps, "way", downstream_id)
                upstream_node = _public_identity_value(
                    identity_maps, "node", corridor_way_refs[upstream_id][-1]
                )
                downstream_node = _public_identity_value(
                    identity_maps, "node", corridor_way_refs[downstream_id][0]
                )
                messages.append(_message(
                    "warning",
                    f"relation:{rel_id}",
                    f"route is not consecutive: corridor_id {upstream_corridor} ends at "
                    f"node_id {upstream_node}, but corridor_id {downstream_corridor} starts at "
                    f"node_id {downstream_node} "
                    "(member order and way direction must chain head-to-tail)",
                    check_id="LOFT-V-H24",
                ))

        origin_ref = corridor_way_refs[member_way_ids[0]][0]
        destination_ref = corridor_way_refs[member_way_ids[-1]][-1]
        for endpoint_ref, side in ((origin_ref, "origin"), (destination_ref, "destination")):
            if nt_index.get(endpoint_ref, "") != "vertiport":
                endpoint_id = _public_identity_value(identity_maps, "node", endpoint_ref)
                messages.append(_message(
                    "warning",
                    f"relation:{rel_id}",
                    f"route {side} (node_id {endpoint_id}) is not a vertiport; "
                    "route demand requires vertiport endpoints",
                    check_id="LOFT-V-H25",
                ))

    # --- Duplicate semantic id check (one namespace across all kinds) --------
    for semantic_id, owners in semantic_ids_seen.items():
        if len(owners) > 1:
            messages.append(_message(
                "error",
                "id:" + semantic_id,
                f"duplicate semantic id used by {', '.join(owners)} "
                "(node_id/corridor_id/route_id share one uniqueness namespace)",
                check_id="LOFT-V-H26",
                fix="mint_ids",
            ))

    messages.extend(_contract_violation_messages(root))
    messages.extend(_restated_default_messages(root))
    messages.extend(_demand_flow_messages(demand_file))
    messages.extend(_route_capacity_messages(root, demand_file))

    # --- Way-split diff: replicate the editor's topology segmentation --------
    split_summary: list[dict] = []
    total_loader_segments = 0
    for way_id, refs in authored_ways:
        # Drop refs that the editor loader will not have (missing from node list).
        usable = [r for r in refs if r in nt_index]
        groups = way_segments(usable, shared_refs, nt_index)
        usable_groups = [g for g in groups if len(g) >= 2]
        total_loader_segments += len(usable_groups)
        if len(usable_groups) > 1:
            split_summary.append({
                "way_id": way_id,
                "segments": len(usable_groups),
                "split_at": [g[0] for g in usable_groups[1:]],
            })

    return {
        "airspace_nodes": airspace_nodes,
        "authored_corridor_ways": authored_corridor_ways,
        "route_relations": route_relations,
        "simulator_loader_segments_estimate": total_loader_segments,
        "node_type_counts": dict(sorted(node_type_counts.items())),
        "way_type_counts": dict(sorted(way_type_counts.items())),
        "split_summary": split_summary,
        "messages": messages,
    }
