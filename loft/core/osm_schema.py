"""Shared strict-network vocabulary for canonical OSM inputs.

The Simulation Core and the one-time legacy migration tool deliberately import
this same registry.  A tag the loader warns about and ignores therefore cannot
be omitted accidentally by a migration pass and survive into a purportedly
canonical network.
"""

from __future__ import annotations

import math
import re


_FINITE_NUMBER_PATTERN = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_MEASUREMENT_RE = re.compile(
    rf"({_FINITE_NUMBER_PATTERN})\s*(m|meter|meters|ft|feet|foot)?",
    re.IGNORECASE,
)
_FLOAT_RE = re.compile(_FINITE_NUMBER_PATTERN)
_POSITIVE_INTEGER_RE = re.compile(r"\+?\d+")


def parse_finite_float(value: object) -> float | None:
    """Parse one complete finite numeric token; return ``None`` when invalid."""

    text = "" if value is None else str(value).strip()
    if not text or _FLOAT_RE.fullmatch(text) is None:
        return None
    number = float(text)
    return number if math.isfinite(number) else None


def parse_measurement_m(value: object) -> float | None:
    """Parse a complete finite metric/feet measurement and return metres."""

    text = "" if value is None else str(value).strip()
    match = _MEASUREMENT_RE.fullmatch(text)
    if match is None:
        return None
    number = float(match.group(1))
    if not math.isfinite(number):
        return None
    unit = str(match.group(2) or "").lower()
    return number * 0.3048 if unit in {"ft", "feet", "foot"} else number


def parse_positive_integer(value: object) -> int | None:
    """Parse a canonical positive integer token without fractional coercion."""

    text = "" if value is None else str(value).strip()
    if not text or _POSITIVE_INTEGER_RE.fullmatch(text) is None:
        return None
    number = int(text)
    return number if number >= 1 else None


def parse_canonical_bool(value: object) -> bool | None:
    """Parse the two canonical XML boolean spellings."""

    text = "" if value is None else str(value).strip()
    if text == "true":
        return True
    if text == "false":
        return False
    return None


# Historical OSM spellings that the one-time migration tool can represent as
# node element overrides in operation_strategy.xml. The runtime warns and
# ignores them on ingested elements (their values are never honored).
NODE_STRATEGY_TAG_MAP = {
    "priority_rule": "sequencing_rule",
    "sequencing_rule": "sequencing_rule",
    "node_occupancy_time": "node_occupancy_time",
    "node_occupancy_time_s": "node_occupancy_time",
    "node_window": "node_window",
    "node_window_s": "node_window",
    "protected_exit_distance": "protected_exit_distance",
    "protected_exit_distance_m": "protected_exit_distance",
    "protected_zone_timeout": "protected_zone_timeout",
    "protected_zone_timeout_s": "protected_zone_timeout",
    "queue_capture_distance": "queue_capture_distance",
    "queue_capture_distance_m": "queue_capture_distance",
}


# Historical OSM spellings that can be migrated to Corridor strategy overrides.
CORRIDOR_STRATEGY_TAG_MAP = {
    "control_rule": "control_rule",
    "min_headway": "min_headway",
    "min_headway_m": "min_headway",
    "queue_gap": "queue_gap",
    "queue_gap_m": "queue_gap",
    "reservation_buffer": "reservation_buffer",
    "reservation_buffer_s": "reservation_buffer",
}


# These are operational inputs but have no exact element-override field in the
# current Operation Strategy schema. Migration requires explicit acknowledgement
# before removing them and records the decision in the migration audit comments.
UNMAPPED_STRATEGY_TAG_HINTS = {
    "access_rule": (
        "Operation Strategy schema 2.0 has no access_rule because the old tag "
        "had no runtime admission semantics; use corridor vehicle_access for "
        "vehicle eligibility"
    ),
    "contingency_rule": (
        "no per-corridor contingency_rule exists in Operation Strategy schema 2.0; "
        "configure the contingency module explicitly"
    ),
    "control_radius": (
        "configure separation.intersection_control_radius in the simulation "
        "configuration"
    ),
    "control_radius_m": (
        "configure separation.intersection_control_radius in the simulation "
        "configuration"
    ),
}


OPERATION_STRATEGY_TAGS = frozenset(
    set(NODE_STRATEGY_TAG_MAP)
    | set(CORRIDOR_STRATEGY_TAG_MAP)
    | set(UNMAPPED_STRATEGY_TAG_HINTS)
)

LEGACY_GEOMETRY_TAGS = frozenset(
    {
        "follow_path_altitude",
        "insert_endpoint_vertical_legs",
        "legacy_endpoint_interface",
    }
)

# Altitude belongs only on node waypoints in the canonical network contract.
WAY_ALTITUDE_TAGS = frozenset({"altitude", "corridor_altitude"})

# The unit AND the datum of every altitude in this contract, declared together.
#
# The unit was always written down; the datum never was, and it is invisible
# today because there is no terrain model anywhere in ``loft/``. Ground is
# implicitly a flat plane at 0, so AGL and MSL coincide and nothing in the
# simulator can tell them apart. The moment a terrain model is added they stop
# coinciding, and the convention would then be decided by whoever happens to
# write the terrain lookup. It is decided here instead, before that:
#
#   altitude is the height above the ground DIRECTLY BELOW the point.
#
# That is above ground level (AGL), and it is chosen to match the two things
# this contract already composes with. OSM's own ``height`` is a height above
# the ground at the object, not an elevation, and this network is authored in
# OSM. And a building's clearance is ``building height + ground elevation`` --
# with an AGL altitude, comparing a flight to a building is one subtraction in
# the same datum, whereas an MSL altitude would need the ground elevation under
# every waypoint before any comparison could be made at all.
#
# The consequence, stated so it is not a surprise later: over sloping ground a
# constant-``altitude`` corridor is not level. It follows the terrain. A corridor
# that must be level has to be authored with per-waypoint altitudes once terrain
# exists.
#
# Nothing here implements terrain. This is the semantics, fixed in advance.
ALTITUDE_UNIT = "m"
ALTITUDE_DATUM = "AGL"
ALTITUDE_DATUM_DESCRIPTION = (
    "height above the ground directly below the point (above ground level). "
    "No terrain model exists yet, so ground is a flat plane at 0 and AGL "
    "coincides with MSL; the datum is declared now so that adding terrain "
    "later does not silently decide it."
)

#: The ``altitude`` declaration as one record, for a documentation or schema
#: generator that reads the vocabulary out of this module (the Airspace Network
#: Editor's ``schema/airspace_schema.json`` names this module as its source of
#: truth). ``unit`` and ``datum`` travel together: an altitude with a unit and
#: no datum is not a position.
ALTITUDE_DECLARATION = {
    "unit": ALTITUDE_UNIT,
    "datum": ALTITUDE_DATUM,
    "datum_description": ALTITUDE_DATUM_DESCRIPTION,
}

# ``way_type`` is the canonical STRUCTURAL classification of an airspace way,
# and the ONLY way classification any behaviour keys on: the smoothing filter,
# operation-strategy class defaults, and terminal-zone handling all read it.
# Exported for the Airspace Network Editor.
#
# - absent way_type  -> "corridor" (silent default)
# - unknown way_type -> one warning, treated as "corridor"
#
CANONICAL_WAY_TYPES = ("corridor", "vertiport_terminal")

# Ingestion gate: a way belongs to the airspace network iff it carries ANY of
# these tags. Ways with none of them are silently ignored context (background
# geometry, editor infrastructure), exactly like unused nodes. This is a
# PRESENCE test, not a value branch. The retired corridor_type label is no
# longer a gate tag: a loadable network always carries corridor_id on every
# airspace way (the loader requires the semantic id), so the label gated
# nothing that could actually load.
AIRSPACE_WAY_GATE_TAGS = ("way_type", "corridor_id")

# Ingestion gate for a route: a relation belongs to the airspace network iff its
# OSM ``type`` tag carries this value. Unlike the way gate this IS a value
# branch, because ``type`` is OSM's own relation-kind discriminator and every
# relation in a document carries one.
#
# The value is ``air_route`` and deliberately not ``route``. In OpenStreetMap,
# ``type=route`` is a PUBLIC relation type with a defined meaning — a real-world
# transport route (bus, hiking, bicycle, railway) — and it requires a
# ``route=<mode>`` subtag naming that mode. Our relations are UAM corridor
# sequences: claiming ``type=route`` asserts a public type we do not satisfy,
# and JOSM reports it on every one of them. ``air_route`` reads as an aerial
# route, is not taken upstream, and is ours to define. It is also not
# LOFT-prefixed: a product name has no business in a public namespace either.
ROUTE_RELATION_TYPE = "air_route"

# The retired route-relation type. Previously generated networks spelled the
# gate ``type=route``; the loader REJECTS that spelling and names the
# replacement. There is no alias and no back-compat acceptance -- a document
# asserting a public OSM relation type it does not satisfy is wrong input, not
# an older dialect. The one-time migration tool rewrites the value.
LEGACY_ROUTE_RELATION_TYPE = "route"

# One-time spelling migrations for static network attributes. Runtime loading
# accepts only the values on the right-hand side.
LEGACY_STATIC_TAG_ALIASES = {
    "pad_counts": "pad_count",
    "nominal_speed_mps": "nominal_speed",
    "geofencing_buffer_m": "geofencing_buffer",
    "vehicle_class": "vehicle_access",
}

# The retired shared-identity tag. Every element kind now carries exactly one
# semantic id tag named after the kind; the loader rejects the legacy spelling
# with the per-kind rename target below.
LEGACY_OBJECT_ID_TAG = "object_id"
SEMANTIC_ID_TAG_BY_KIND = {
    "node": "node_id",
    "way": "corridor_id",
    "relation": "route_id",
}
SEMANTIC_ID_TAGS = frozenset(SEMANTIC_ID_TAG_BY_KIND.values())

# Historical loaders and Editor enrichment passes derived public-looking IDs
# from JOSM's structural integer IDs.  Those spellings are not semantic and
# must never cross the canonical network boundary again.  Bare integers are
# included because copying ``id=-123`` into ``node_id`` is the same leak with
# less decoration.
_LEGACY_RAW_DERIVED_SEMANTIC_ID_RE = re.compile(
    r"(?:"
    r"[+-]?\d+"
    r"|(?:node|way|route):[+-]?\d+(?:[_:].*)?"
    r"|osm_(?:node|way|relation)_[+-]?\d+(?:_\d+)*"
    r")",
    re.IGNORECASE,
)


def is_legacy_raw_derived_semantic_id(value: object) -> bool:
    """Return whether *value* encodes a raw OSM structural ID.

    Canonical IDs are authored/generated domain identifiers.  Values such as
    ``node:-12``, ``way:17_s2``, ``osm_way_-9_0``, and bare integers are legacy
    compatibility artifacts and are rejected by the runtime loader.
    """

    text = "" if value is None else str(value).strip()
    return bool(text and _LEGACY_RAW_DERIVED_SEMANTIC_ID_RE.fullmatch(text))

CANONICAL_NODE_TYPES = frozenset(
    {
        "waypoint",
        "vertiport",
        "intersection",
        "diverging_point",
        "contingency_landing_site",
    }
)

# Canonical network-node types that remain meaningful before a corridor
# references them. Other unreferenced OSM nodes stay inert editor/context data.
STANDALONE_NETWORK_NODE_TYPES = frozenset({"contingency_landing_site"})

# CNS infrastructure-site node types. Site nodes live in their OWN .osm layer
# (``input.infrastructure_file``), one node per site carrying its position and
# every device parameter as node tags; the node_type value classifies the
# support dimension (communication/navigation/surveillance). The airspace
# network file contains no infrastructure content — a stray site node left in
# an old network file is simply a node no way references, and is ignored.
INFRASTRUCTURE_SITE_NODE_TYPES = frozenset(
    {"comm_site", "nav_site", "surv_site"}
)
LEGACY_NODE_TYPE_ALIASES = {
    "merge": "intersection",
    "merging_point": "intersection",
    "diverge": "diverging_point",
    "diverging": "diverging_point",
}

# Retired network tags: the runtime never reads them, the loader warns once
# per ingested element and ignores them, and the one-time migration tool
# DROPS them. Corridor resources are always canonical ``corridor`` resources
# and node resources derive from node_type; way service/priority labels had
# no runtime meaning; a route relation's display ``name`` was write-only.
#
# ``direction`` is retired because its only legal value was ``forward``: a
# one-member enum carries no information -- the travel direction IS the
# authored OSM nd order, and reverse/bidirectional execution is not
# implemented by the Core.
#
# ``priority_corridor`` is retired because all corridors are uniform: no
# runtime behaviour keys on it any more, and the safety metrics that used to
# single out priority corridors are network-wide.
#
# ``corridor_type`` is retired outright. It spent its last era as an inert
# free-form label (parse/store/write-back, no behaviour); a field that can
# never mean anything is not worth carrying, authoring, or explaining.
RETIRED_NETWORK_TAGS_BY_KIND = {
    "node": ("resource_type",),
    "way": (
        "resource_type",
        "service_class",
        "priority_level",
        "direction",
        "priority_corridor",
        "corridor_type",
    ),
    "relation": ("name",),
}


def forbidden_network_tags(
    tags: dict[str, str],
    *,
    element_kind: str,
) -> tuple[list[str], list[str], list[str], list[str], str | None]:
    """Return strategy, geometry, static-alias, retired, and identity tags known to be non-network input.

    The runtime loader IGNORES these tags with one warning per ingested
    element (their values are never honored); the one-time migration tool
    uses the same registry to rename/relocate/drop them so a migrated network
    is warning-free. The fifth item is the per-kind rename target for a legacy
    ``object_id`` tag (``node_id`` / ``corridor_id`` / ``route_id``), or
    ``None`` when the element carries no ``object_id`` tag.
    """

    strategy_tags = sorted(set(tags) & OPERATION_STRATEGY_TAGS)
    geometry_tags = set(tags) & LEGACY_GEOMETRY_TAGS
    if element_kind == "way":
        geometry_tags |= set(tags) & WAY_ALTITUDE_TAGS
    static_alias_tags = sorted(set(tags) & set(LEGACY_STATIC_TAG_ALIASES))
    retired_tags = sorted(
        set(tags) & set(RETIRED_NETWORK_TAGS_BY_KIND.get(element_kind, ()))
    )
    legacy_id_target = (
        SEMANTIC_ID_TAG_BY_KIND.get(element_kind, "node_id")
        if LEGACY_OBJECT_ID_TAG in tags
        else None
    )
    return (
        strategy_tags,
        sorted(geometry_tags),
        static_alias_tags,
        retired_tags,
        legacy_id_target,
    )
