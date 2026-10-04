#!/usr/bin/env python3
"""Regenerate the editor schema, the JOSM preset and the TagChecker ignore file.

The simulator (``loft.core.osm_schema``, imported through
``loft_edit.contract``) is the single source of truth for the canonical
node/way vocabulary; the editor's own tables live in ``loft_edit.vocabulary``.
This script rebuilds three GENERATED artifacts from them::

    src/loft_edit/resources/schema/airspace_schema.json   (package data)
    josm/presets/loft_airspace_presets.xml                (the JOSM forms)
    josm/validator/loft_airspace.ignoretags.cfg           (TagChecker exemptions)

Usage::

    python dev-tools/generate_schema.py            regenerate the three files
    python dev-tools/generate_schema.py --check    regenerate IN MEMORY, compare
                                                   to the committed files, exit 1
                                                   on drift, write nothing

``--check`` is what ``loft-edit doctor`` and CI run. It used to not exist: the
setup check invoked it anyway, the generator ignored the unknown flag and
REWROTE the tracked files on every launch, so a stale-artifact check was in
fact a silent regeneration. The check writes nothing, by construction - see
:func:`drift`.

The generated schema is the ONE defaults table the whole editor reads: the
Python writers import the vocabulary from ``loft_edit.vocabulary``, and the JOSM
plugin loads the schema JSON (copied into ``runtime/`` by the launcher) instead
of carrying its own hardcoded copy.

One block is editor-owned and carried forward from the existing file rather
than derived from the simulator: the ``vehicle_profiles`` list.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from loft_edit.contract import (  # noqa: E402
    AIRSPACE_WAY_GATE_TAGS,
    ARRIVAL_MODELS as SIMULATOR_ARRIVAL_MODELS,
    CANONICAL_NODE_TYPES,
    CANONICAL_SMOOTHING_METHODS,
    CANONICAL_WAY_TYPES,
    DEFAULT_RESOLUTION,
    DEFAULT_TENSION,
    FLOW_ARRIVAL_CONTROL_KEYS as SIMULATOR_FLOW_ARRIVAL_CONTROL_KEYS,
    FLOW_ARRIVAL_SOURCE_KEYS as SIMULATOR_FLOW_ARRIVAL_SOURCE_KEYS,
    FLOW_DEMAND_PARAMETER_KEYS as SIMULATOR_FLOW_DEMAND_PARAMETER_KEYS,
    FLOW_IDENTITY_KEY as SIMULATOR_FLOW_IDENTITY_KEY,
    FLOW_PATH_KEYS as SIMULATOR_FLOW_PATH_KEYS,
    RETIRED_NETWORK_TAGS_BY_KIND,
    ROUTE_RELATION_TYPE,
    SITE_NODE_TYPE_DIMENSIONS,
    flow_defaults as SIMULATOR_FLOW_DEFAULTS,
)
from loft_edit.paths import (  # noqa: E402
    JOSM_IGNORE_TAGS as IGNORE_TAGS_PATH,
    JOSM_PRESET as PRESET_PATH,
    SCHEMA_JSON as SCHEMA_PATH,
)
from loft_edit.vocabulary import (  # noqa: E402,F401 - re-exported for the tests
    BOOLEAN_VALUES,
    CNS_COMM_CELLULAR_PARAMETERS,
    CNS_COMM_PPP_PARAMETERS,
    CNS_DEFAULT_SITE_MODEL,
    CNS_NAV_RTK_PARAMETERS,
    CNS_RADIUS_DECAY_PARAMETERS,
    CNS_REQUIRED_PARAMETERS,
    CNS_RETIRED_SITE_KEYS,
    CNS_SITE_MODEL_ATTRIBUTE_DESCRIPTION,
    CNS_SITE_MODEL_KEYS,
    CNS_SITE_MODELS,
    CNS_SITE_NODE_TYPE_RENAMES,
    CNS_SUFFIX_RENAMED_KEYS,
    CNS_SURV_REMOTE_ID_PARAMETERS,
    DEMAND_RENAMED_KEYS,
    DIMENSIONLESS,
    NETWORK_RENAMED_KEYS,
    NOT_A_QUANTITY,
    NUMERIC_TYPES,
    OUTPUT_KIND_ATTRIBUTES,
    OUTPUT_KIND_EDITOR_DEFAULTS,
    PHYSICAL_UNITS,
    REMOVED_ATTRIBUTE_FIELDS,
    RETIRED_NETWORK_TAGS,
    TYPE_BOOLEAN,
    TYPE_ENUM,
    TYPE_FLOAT,
    TYPE_INTEGER,
    TYPE_STRING,
    UNITS,
    VALUE_TYPES,
    _scalar_text,
    attribute,
    cns_site_creation_defaults,
    cns_site_model_for,
    cns_site_parameter_keys,
)

SCHEMA_VERSION = "1.0.0"

DEFAULT_VEHICLE_PROFILES = ["all", "quadrotor", "fixed_wing", "hybrid"]

NODE_TYPE_DESCRIPTIONS = {
    "vertiport": "Ground or rooftop terminal node with pad capacity.",
    "cont_site": (
        "Emergency-only landing node. It may be used by contingency logic as "
        "a recovery destination, but it is not an ordinary OD origin."
    ),
    "intersection": "Network intersection node with protected-node access logic.",
    "diverging_point": "Network branch point without protected-node access logic.",
    "waypoint": "Geometric waypoint used to shape a corridor centerline.",
}

WAY_TYPE_DESCRIPTIONS = {
    "corridor": (
        "Default airspace way class. A way with any gate tag but no way_type "
        "is a corridor silently, but every authored way spells way_type out: "
        "the simulator no longer derives it from any other tag."
    ),
    "vertiport_terminal": (
        "Explicit vertiport terminal way. It must be authored as "
        "way_type=vertiport_terminal; the structural class is never derived "
        "from any other tag."
    ),
}

#: Optional way attributes. NONE of these is stamped at creation: an absent
#: attribute is a silent simulator default (verified against
#: ``AirspaceNetwork.load_osm`` - a network carrying only the required tags
#: loads warning-free and is behaviourally identical). ``simulator_default`` is
#: the EFFECTIVE value when the attribute is unset, which the plugin's Schema
#: panel renders as inherited. Once the user sets a value in that panel it is
#: written out verbatim, even when it equals the default.
WAY_SHARED_OPTIONAL_ATTRIBUTES = {
    "nominal_speed": attribute(
        "Cruise speed target (positive). Absent DELEGATES to the scenario's "
        "vehicle.cruise_speed, so an unset corridor follows a retuned "
        "scenario; an authored value pins this corridor.",
        type=TYPE_FLOAT,
        unit="m/s",
        positive=True,
        simulator_default="17",
        default_source="simulation_config vehicle.cruise_speed",
    ),
    "geofencing_buffer": attribute(
        # The loader reads this one with nonnegative=True, not positive=True:
        # a zero buffer is accepted and means no lateral tolerance at all.
        "Corridor-centerline containment buffer (non-negative). Absent "
        "delegates to the scenario's separation.geofencing_buffer.",
        type=TYPE_FLOAT,
        unit="m",
        nonnegative=True,
        simulator_default="40",
        default_source="simulation_config separation.geofencing_buffer",
    ),
    # A delimiter-separated LIST of profile names rather than a single choice,
    # so it is a string whose allowed tokens are enumerated, not an enum.
    "vehicle_access": attribute(
        "'all' or comma-separated vehicle profile names. Absent and 'all' "
        "both allow every registered vehicle profile.",
        type=TYPE_STRING,
        unit=NOT_A_QUANTITY,
        values=DEFAULT_VEHICLE_PROFILES,
        # A SET of the listed values, comma-separated, not one of them:
        # vehicle_access="hybrid,quadrotor" is ordinary authoring. This is what
        # earns the JOSM <multiselect>; a <combo> could never express it.
        multi_value=True,
        simulator_default="all",
        default_source="simulator built-in",
    ),
}


#: The attributes that are ALWAYS written, so they never appear in an
#: ``optional`` block and would otherwise be the only ones in the artifact
#: without a declared type and unit. ``altitude`` in particular is the most
#: unit-bearing attribute in the vocabulary.
REQUIRED_ATTRIBUTES = {
    "node_id": attribute(
        "Semantic node identifier, unique across every element of the "
        "network. Minted as n0, n1, ... in creation order when left blank.",
        type=TYPE_STRING,
        unit=NOT_A_QUANTITY,
    ),
    "node_type": attribute(
        "Node class discriminator. See node_types for the airspace classes "
        "and infrastructure_sites.site_types for the CNS site classes.",
        type=TYPE_ENUM,
        unit=NOT_A_QUANTITY,
        values=[
            *sorted(CANONICAL_NODE_TYPES - set(SITE_NODE_TYPE_DIMENSIONS)),
            *sorted(SITE_NODE_TYPE_DIMENSIONS),
        ],
    ),
    "altitude": attribute(
        "Node altitude, on the scenario's local vertical axis. Required on "
        "every airspace node; a way has no altitude of its own.",
        type=TYPE_FLOAT,
        unit="m",
    ),
    "max_landing_rate_per_hour": attribute(
        "Emergency landing acceptance rate for a contingency landing site. "
        "This is not a departure capacity and does not make the node a normal "
        "OD origin.",
        type=TYPE_FLOAT,
        unit="1/h",
        positive=True,
    ),
    "vehicle_access": WAY_SHARED_OPTIONAL_ATTRIBUTES["vehicle_access"],
    "corridor_id": attribute(
        "Semantic way identifier, unique across every element of the "
        "network. Minted as c0, c1, ... in creation order when left blank.",
        type=TYPE_STRING,
        unit=NOT_A_QUANTITY,
    ),
    "way_type": attribute(
        "Way class discriminator, and the only way classification any "
        "simulator behaviour keys on.",
        type=TYPE_ENUM,
        unit=NOT_A_QUANTITY,
        values=list(CANONICAL_WAY_TYPES),
    ),
}


# ---------------------------------------------------------------------------
# Corridor smoothing vocabulary (<network_smoothing> in additional.xml)
# ---------------------------------------------------------------------------
#
# Shape and resolution are SEPARATE concerns in the simulator kernel:
#
# * shape comes from ``method`` plus its per-method parameters, and
# * resolution is ONE scale-free knob, ``resolution``, the target spacing in
#   metres of the output polyline.
#
# The old ``num_points`` (absolute output-point count) and
# ``samples_per_segment`` (per-segment curve samples) are GONE from the
# simulator and are rejected outright, so the editor must not author them.

#: Smoothing parameters are the one block whose values the editor DOES author
#: wholesale, so their default is the value written out rather than an
#: unset-equivalent; the field is named ``default`` for that reason.
_S = lambda type_, unit, default, description, **extra: attribute(  # noqa: E731
    description,
    type=type_,
    unit=unit,
    default=default,
    **extra,
)

SMOOTHING_PARAMETERS = {
    "enabled": _S(
        TYPE_BOOLEAN, NOT_A_QUANTITY, "false",
        "Whether the simulator smooths corridor geometry at load time.",
        values=BOOLEAN_VALUES,
    ),
    "method": _S(
        TYPE_ENUM, NOT_A_QUANTITY, "catmull_rom",
        "Curve family. catmull_rom and nurbs INTERPOLATE the authored "
        "waypoints; bspline and chaikin only APPROXIMATE them.",
        values=list(CANONICAL_SMOOTHING_METHODS),
    ),
    "resolution": _S(
        TYPE_FLOAT, "m", f"{DEFAULT_RESOLUTION:g}",
        "The ONE resolution knob: target spacing of the output polyline. The "
        "result is resampled by arc length, so the spacing does not depend "
        "on how many waypoints a corridor carries.",
        positive=True,
    ),
    "tension": _S(
        TYPE_FLOAT, DIMENSIONLESS, f"{DEFAULT_TENSION:g}",
        "Hermite tangent scale (1 - tension). COUNTER-INTUITIVE: a HIGHER "
        "tension hugs the authored polyline more tightly and RAISES peak "
        "curvature, i.e. tightens corners. 0 is the loosest, smoothest "
        "curve; values above ~0.2 make the path harder to fly.",
    ),
    "parameterization": _S(
        TYPE_ENUM, NOT_A_QUANTITY, "centripetal",
        "catmull_rom knot spacing. centripetal is cusp-free on unevenly "
        "spaced waypoints; uniform is legacy only.",
        values=["centripetal", "uniform"],
    ),
    "chaikin_iterations": _S(
        TYPE_INTEGER, DIMENSIONLESS, "2",
        "Corner-cutting rounds for method=chaikin.",
    ),
    "smooth_z": _S(
        TYPE_BOOLEAN, NOT_A_QUANTITY, "false",
        "Smooth altitude as well as the horizontal path.",
        values=BOOLEAN_VALUES,
    ),
    "clamp_smoothed_altitude": _S(
        TYPE_BOOLEAN, NOT_A_QUANTITY, "true",
        "Hold each smoothed altitude inside the band of its two bracketing "
        "authored waypoints.",
        values=BOOLEAN_VALUES,
    ),
    "preserve_vertiport_interfaces": _S(
        TYPE_BOOLEAN, NOT_A_QUANTITY, "true",
        "Skip way_type=vertiport_terminal ways so terminal legs keep their "
        "authored vertical geometry.",
        values=BOOLEAN_VALUES,
    ),
    "blend_endpoint_tangents": _S(
        TYPE_BOOLEAN, NOT_A_QUANTITY, "false",
        "Take the catmull_rom endpoint tangent across a shared node from the "
        "neighbouring corridor (C1 across the boundary).",
        values=BOOLEAN_VALUES,
    ),
    "way_types": _S(
        TYPE_STRING, NOT_A_QUANTITY, "all",
        "Restrict smoothing to structural way classes (corridor, "
        "vertiport_terminal); 'all' smooths every selected way. This "
        "replaces the retired corridor_types filter: a label must never "
        "decide geometry.",
    ),
}

#: Smoothing keys the simulator REMOVED. Authoring them is a hard load error,
#: so the editor rewrites them on read and never writes them.
SMOOTHING_REMOVED_KEYS = {
    "num_points": (
        "an absolute output-point count that truncated long corridors; use "
        "resolution (target output spacing in metres)"
    ),
    "samples_per_segment": (
        "a per-segment curve-sample count; use resolution (target output "
        "spacing in metres)"
    ),
    "corridor_types": (
        "a filter keyed on the retired corridor_type label; use way_types "
        "(the canonical structural class)"
    ),
}


# ---------------------------------------------------------------------------
# Demand vocabulary (SUMO-style <flows> in demand_config.xml)
# ---------------------------------------------------------------------------
#
# The flow record is DERIVED from the simulator loader, not hand-listed: the
# loader exports its four flow key sets (FLOW_PATH_KEYS,
# FLOW_ARRIVAL_SOURCE_KEYS, FLOW_ARRIVAL_CONTROL_KEYS,
# FLOW_DEMAND_PARAMETER_KEYS) and its effective per-flow defaults
# (flow_defaults()), and :func:`_verify_flow_record` fails generation when the
# records below and those sets disagree. A hand-made list already shipped once
# without ``end``; this is what makes that impossible to repeat.

#: The four arrival PROCESS models, imported from the simulator
#: (``loft.core.arrival.ARRIVAL_MODELS`` via loft_edit.contract). ``uniform`` means
#: evenly spaced arrivals; there is deliberately no model named ``period``
#: because ``period`` is a parameter key and no word in the demand vocabulary
#: does double duty.
ARRIVAL_MODELS = tuple(sorted(SIMULATOR_ARRIVAL_MODELS))


#: The flow attribute that NAMES the process. It was missing from this table
#: until the description auditor noticed that the ``period`` description
#: referred to an ``arrival_model=uniform`` the schema never declared.
ARRIVAL_MODEL_ATTRIBUTE = attribute(
    "Which arrival PROCESS consumes the flow's arrival parameter. Unset is "
    "implied by the parameter: a rate implies poisson, period implies "
    "uniform, probability and count imply themselves.",
    type=TYPE_ENUM,
    unit=NOT_A_QUANTITY,
    values=list(ARRIVAL_MODELS),
    simulator_default="poisson",
    default_source="simulator built-in",
)

#: The five arrival-process parameters. Exactly ONE is authored per flow, and
#: there are no synonym spellings. This is the pair the unit convention exists
#: for: ``arrival_rate`` is in the SI base unit and says so by carrying no
#: suffix, ``arrival_rate_per_hour`` is not and spells its unit out.
ARRIVAL_SOURCE_KEYS = {
    "arrival_rate": attribute(
        "Expected arrivals per second.",
        type=TYPE_FLOAT,
        unit="1/s",
    ),
    "arrival_rate_per_hour": attribute(
        "The same rate expressed per hour.",
        type=TYPE_FLOAT,
        unit="1/h",
    ),
    "period": attribute(
        "Deterministic headway (implies arrival_model=uniform).",
        type=TYPE_FLOAT,
        unit="s",
    ),
    "probability": attribute(
        "Per-second Bernoulli arrival probability.",
        type=TYPE_FLOAT,
        unit=DIMENSIONLESS,
    ),
    "count": attribute(
        "A fixed number of arrivals spread over the flow window.",
        type=TYPE_INTEGER,
        unit=DIMENSIONLESS,
    ),
}

#: The flow identity. Required in the same sense node_id/corridor_id are:
#: always present on a compiled flow, minted in document order when the
#: author leaves it blank. When it IS authored it leads the row: identity
#: first, then the path, then the arrival process.
FLOW_REQUIRED_ATTRIBUTES = {
    SIMULATOR_FLOW_IDENTITY_KEY: attribute(
        "Semantic flow identifier, unique across the <flows> list. Several "
        "flows may share one route or OD pair; the flow_id, not the route, "
        "is the demand identity in diagnostics and outputs. Blank takes the "
        "document-order name f0, f1, ...",
        type=TYPE_STRING,
        unit=NOT_A_QUANTITY,
    ),
}

#: Path-definition attributes of one ``<flow>`` row. A flow declares its path
#: EITHER as origin+destination OR as ``route`` — never both, never neither
#: (the ``path`` one-of group below is the machine-readable statement).
#: ``routing_mode`` / ``routes`` / ``route_distribution`` are current
#: loader vocabulary that refines an OD flow only.
#:
#: ``route`` REFERENCES a route relation whose own identity attribute stays
#: ``route_id``: the flow says ``route="r0"`` and the route says
#: ``route_id="r0"``, the same split SUMO draws between ``<route id="r0"/>``,
#: which defines, and ``<vehicle route="r0"/>``, which references.
FLOW_PATH_ATTRIBUTES = {
    "origin": attribute(
        "Semantic node_id the OD flow departs from. Authored together with "
        "destination; meaningless on a route flow.",
        type=TYPE_STRING,
        unit=NOT_A_QUANTITY,
    ),
    "destination": attribute(
        "Semantic node_id the OD flow arrives at (must differ from origin).",
        type=TYPE_STRING,
        unit=NOT_A_QUANTITY,
    ),
    "route": attribute(
        "Reference to the route the flow follows, naming that route's own "
        "route_id. A route already carries its endpoints, so a route flow "
        "authors no origin/destination.",
        type=TYPE_STRING,
        unit=NOT_A_QUANTITY,
    ),
    "routing_mode": attribute(
        "How an OD flow resolves its path. Unset picks shortest_path, or is "
        "implied by routes / route_distribution when they are authored. "
        "Meaningless on a route flow (the route defines the path); the "
        "simulator warns and ignores it there.",
        type=TYPE_ENUM,
        unit=NOT_A_QUANTITY,
        values=["shortest_path", "route", "route_distribution"],
        simulator_default="shortest_path",
        default_source="simulator built-in",
    ),
    "routes": attribute(
        "Comma-separated route references an OD flow samples between, each "
        "naming a route's own route_id (routing_mode=route).",
        type=TYPE_STRING,
        unit=NOT_A_QUANTITY,
    ),
    "route_distribution": attribute(
        "Name of a weighted route distribution an OD flow samples from "
        "(routing_mode=route_distribution).",
        type=TYPE_STRING,
        unit=NOT_A_QUANTITY,
    ),
}

#: Optional per-flow attributes: the arrival window/model controls and the
#: demand parameters carried through to the vehicle. ``simulator_default`` is
#: filled from the loader's flow_defaults() by :func:`_flow_optional_records`
#: where a static default exists, so the numbers can never be transcribed.
def _flow_optional_records() -> dict:
    defaults = SIMULATOR_FLOW_DEFAULTS()

    def default_text(key: str) -> str:
        return _scalar_text(defaults.get(key, ""))

    return {
        "arrival_model": ARRIVAL_MODEL_ATTRIBUTE,
        "begin": attribute(
            "Start of the flow window, in simulation time.",
            type=TYPE_FLOAT,
            unit="s",
            nonnegative=True,
            simulator_default=default_text("begin"),
            default_source="simulator built-in (demand_defaults)",
        ),
        "end": attribute(
            "End of the flow window, in simulation time. Unset (empty) means "
            "the end of the simulation.",
            type=TYPE_FLOAT,
            unit="s",
            nonnegative=True,
            simulator_default=default_text("end"),
            default_source="simulator built-in (empty = simulation end)",
        ),
        "vehicle_type": attribute(
            "Vehicle type name this flow's vehicles use: a built-in profile "
            "or a <vTypes> row from demand_config.xml.",
            type=TYPE_STRING,
            unit=NOT_A_QUANTITY,
            simulator_default=default_text("vehicle_type"),
            default_source="simulator built-in (demand_defaults)",
        ),
        "priority_class": attribute(
            "Allocation-rule input class (e.g. regular, medical).",
            type=TYPE_STRING,
            unit=NOT_A_QUANTITY,
            simulator_default=default_text("priority_class"),
            default_source="simulator built-in (demand_defaults)",
        ),
        "priority_rank": attribute(
            "Numeric priority rank; higher wins in rank-ordered release.",
            type=TYPE_INTEGER,
            unit=DIMENSIONLESS,
            simulator_default=default_text("priority_rank"),
            default_source="simulator built-in (demand_defaults)",
        ),
        "service_class": attribute(
            "Mission/service category carried through to outputs and DCB. "
            "Distinct from priority_class, which is an allocation rule input.",
            type=TYPE_STRING,
            unit=NOT_A_QUANTITY,
            simulator_default="",
            default_source="simulator built-in (unset)",
        ),
    }


#: The two ONE-OF groups of a flow record, as first-class machine-readable
#: structure (a renderer shows a "choose one" group; a validator enforces
#: exactly one choice). Mirrors loader._flow_path_form and
#: loader._arrival_spec.
def _flow_one_of_groups() -> dict:
    return {
        "path": {
            "description": (
                "A flow declares its path exactly one way: route (route "
                "flow) or origin + destination (OD flow). Neither, or both, "
                "is a load error."
            ),
            "required": True,
            "choices": [
                {"name": "route flow", "keys": ["route"]},
                {"name": "od flow", "keys": ["origin", "destination"]},
            ],
        },
        "arrival": {
            "description": (
                "Exactly one arrival-process parameter is authored per flow; "
                "there are no synonym spellings. arrival_model names the "
                "process that consumes it and is implied when unset."
            ),
            "required": True,
            "choices": [
                {"name": key, "keys": [key]}
                for key in (
                    "arrival_rate_per_hour",
                    "arrival_rate",
                    "period",
                    "probability",
                    "count",
                )
            ],
        },
    }


def _verify_flow_record(flow_block: dict) -> None:
    """Fail generation when the flow records drift from the simulator loader.

    The loader's exported key sets are the source of truth. Every key must be
    covered by exactly one record table, and no record may name a key the
    loader does not read.
    """
    if SIMULATOR_FLOW_IDENTITY_KEY not in flow_block["required"]:
        raise SystemExit(
            "error: flow identity record drifts from the simulator: "
            f"missing {SIMULATOR_FLOW_IDENTITY_KEY!r}"
        )
    # The identity key is declared in the REQUIRED table and the path keys in
    # the path table, but the simulator's FLOW_PATH_KEYS covers both, so the
    # union is what the drift guard compares.
    declared_path = set(flow_block["required"]) | set(flow_block["path_attributes"])
    if declared_path != set(SIMULATOR_FLOW_PATH_KEYS):
        raise SystemExit(
            "error: flow path/identity records drift from the simulator: "
            f"schema={sorted(declared_path)} "
            f"loader={sorted(SIMULATOR_FLOW_PATH_KEYS)}"
        )
    declared_arrival = set(flow_block["arrival_parameters"])
    if declared_arrival != set(SIMULATOR_FLOW_ARRIVAL_SOURCE_KEYS):
        raise SystemExit(
            "error: flow arrival-parameter records drift from the simulator: "
            f"schema={sorted(declared_arrival)} "
            f"loader={sorted(SIMULATOR_FLOW_ARRIVAL_SOURCE_KEYS)}"
        )
    declared_optional = set(flow_block["optional"])
    loader_optional = set(SIMULATOR_FLOW_ARRIVAL_CONTROL_KEYS) | set(
        SIMULATOR_FLOW_DEMAND_PARAMETER_KEYS
    )
    if declared_optional != loader_optional:
        raise SystemExit(
            "error: flow optional records drift from the simulator: "
            f"schema={sorted(declared_optional)} "
            f"loader={sorted(loader_optional)}"
        )
    one_of = flow_block["one_of_groups"]
    arrival_choice_keys = {
        key for choice in one_of["arrival"]["choices"] for key in choice["keys"]
    }
    if arrival_choice_keys != set(SIMULATOR_FLOW_ARRIVAL_SOURCE_KEYS):
        raise SystemExit(
            "error: the arrival one-of group drifts from the simulator: "
            f"schema={sorted(arrival_choice_keys)} "
            f"loader={sorted(SIMULATOR_FLOW_ARRIVAL_SOURCE_KEYS)}"
        )
    path_choice_keys = {
        key for choice in one_of["path"]["choices"] for key in choice["keys"]
    }
    if not path_choice_keys <= set(SIMULATOR_FLOW_PATH_KEYS):
        raise SystemExit(
            "error: the path one-of group names keys the loader does not "
            f"read: {sorted(path_choice_keys - set(SIMULATOR_FLOW_PATH_KEYS))}"
        )


def _shared_site_unset_text(key: str, site: dict, models: list[str]) -> str | None:
    """The "[unset = ...]" text of a site field several models share, or None.

    A site item offers ONE field per parameter, yet some parameters are read
    by more than one model with a different built-in each: an unset
    max_quality is 0.85 under nav_model=radius_decay and 0.95 under
    rtk_single_base. Labelling the field with the first model's value told a
    user who picked the other model the wrong number. When the inherited
    values differ, the label names the default model's value first and then
    each other model's, e.g. ``0.85; rtk_single_base: 0.95``. None when every
    model that reads *key* inherits the same value (the ordinary label).
    """
    per_model = [
        (model, default_with_unit(site["models"][model][key]))
        for model in models
        if key in site["models"][model]
    ]
    if len({value for _model, value in per_model}) <= 1:
        return None
    default_model = str(site.get("default_model", models[0]))
    per_model.sort(key=lambda item: (item[0] != default_model, item[0]))
    first_model, first_value = per_model[0]
    rest = "; ".join(f"{model}: {value or 'none'}" for model, value in per_model[1:])
    if first_model == default_model:
        return f"{first_value or 'none'}; {rest}"
    return f"{first_model}: {first_value or 'none'}; {rest}"


def _infrastructure_sites_block() -> dict:
    return {
        "description": (
            "CNS sites are geographic objects: position and parameters live "
            "together on one <node> of the scenario's infrastructure .osm "
            "layer (network/infrastructure.osm, wired up as "
            "input.infrastructure_file). JOSM opens it as an ordinary layer "
            "next to the airspace network. airspace_network.osm carries no "
            "infrastructure content and there is no join with any other file."
        ),
        "source_of_truth": (
            "parameter names/defaults mirror loft.environment.infrastructure"
        ),
        "layer_file": "network/infrastructure.osm",
        "simulation_config_input": "infrastructure_file",
        "authoring_contract": (
            "Sites follow the same minimal-authoring contract as the airspace "
            "network. Creation stamps the class discriminator (node_type), "
            "the model key that selects the parameter block, and the required "
            "parameters; the semantic id is minted in creation order. Every "
            "other device parameter is left unwritten and the simulator "
            "supplies it silently - it reads each one as _float_tag(tags, "
            "key, <built-in>), so an absent tag is a silent default, never a "
            "warning or an error. An attribute the user sets IS written, "
            "including when the value equals the default. The preset dialog "
            "and the Schema panel list the complete parameter set of the "
            "selected site, which is what makes omitting defaults safe for "
            "discoverability."
        ),
        "required": ["node_id", "node_type", *sorted(CNS_REQUIRED_PARAMETERS)],
        "generated_at_creation": {"node_id": "auto-generated by the plugin"},
        "required_parameters": CNS_REQUIRED_PARAMETERS,
        "default_model": CNS_DEFAULT_SITE_MODEL,
        "site_types": {
            node_type: {
                "dimension": SITE_NODE_TYPE_DIMENSIONS[node_type],
                "model_key": CNS_SITE_MODEL_KEYS[node_type],
                "default_model": cns_site_model_for(node_type),
                "model_attribute": attribute(
                    CNS_SITE_MODEL_ATTRIBUTE_DESCRIPTION,
                    type=TYPE_ENUM,
                    unit=NOT_A_QUANTITY,
                    values=sorted(CNS_SITE_MODELS[node_type]),
                    simulator_default=CNS_DEFAULT_SITE_MODEL,
                    default_source="simulator built-in",
                ),
                "creation_defaults": cns_site_creation_defaults(node_type),
                "models": CNS_SITE_MODELS[node_type],
            }
            for node_type in sorted(CNS_SITE_MODEL_KEYS)
        },
        "retired_keys": sorted(CNS_RETIRED_SITE_KEYS),
        "renamed_keys": dict(sorted(CNS_SUFFIX_RENAMED_KEYS.items())),
        "renamed_node_types": dict(sorted(CNS_SITE_NODE_TYPE_RENAMES.items())),
    }


def _node_type_entry(node_type: str) -> dict:
    """One node class.

    ``creation_defaults`` is the ENTIRE tag set stamped when the object is
    created: the class discriminator plus a seed for each required attribute
    that has one. ``node_id`` is required but carries no static default - the
    plugin mints it in creation order (n0, n1, ...) against the IDs already in
    the layer. Everything in ``optional`` is left unwritten so the simulator
    supplies it silently; the Schema panel is where it is discovered and set.
    """
    entry: dict = {
        "description": NODE_TYPE_DESCRIPTIONS.get(node_type, ""),
        "required": ["node_id", "altitude"],
        "creation_defaults": {
            "node_type": node_type,
            "altitude": "0",
        },
        "generated_at_creation": {"node_id": "n<n> in creation order"},
        "optional": {
            "smoothing_weight": attribute(
                "NURBS attraction weight (positive finite number).",
                type=TYPE_FLOAT,
                unit=DIMENSIONLESS,
                positive=True,
                simulator_default="1.0",
                default_source="simulator built-in",
            ),
            "smoothing_anchor": attribute(
                "Whether NURBS must pass through this node.",
                type=TYPE_BOOLEAN,
                unit=NOT_A_QUANTITY,
                values=BOOLEAN_VALUES,
                simulator_default="false",
                default_source="simulator built-in",
            ),
        },
    }
    if node_type == "vertiport":
        # Read with parse_positive_integer, which rejects '3.0' outright: this
        # is a whole number of pads, not a rounded float.
        entry["optional"]["pad_count"] = attribute(
            "Vertiport pad capacity (positive integer). Absent means the "
            "simulator default (1) applies.",
            type=TYPE_INTEGER,
            unit=DIMENSIONLESS,
            positive=True,
            simulator_default="1",
            default_source="simulator built-in",
        )
    elif node_type == "cont_site":
        entry["required"].extend(["vehicle_access", "max_landing_rate_per_hour"])
        entry["creation_defaults"].update({
            "vehicle_access": "all",
            "max_landing_rate_per_hour": "10",
        })
        entry["optional"]["emergency_only"] = attribute(
            "Marks that this node is reserved for contingency landing rather "
            "than ordinary departure or OD-demand origin use.",
            type=TYPE_BOOLEAN,
            unit=NOT_A_QUANTITY,
            values=BOOLEAN_VALUES,
            simulator_default="true",
            default_source="contingency landing site contract",
        )
    return entry


def _way_type_entry(way_type: str) -> dict:
    """One way class. See :func:`_node_type_entry` for the creation contract.

    ``corridor_id`` is required and minted as c0, c1, ... at creation. A way
    has no altitude attribute: altitude lives on the way's nodes.
    """
    return {
        "description": WAY_TYPE_DESCRIPTIONS.get(way_type, ""),
        "required": ["corridor_id"],
        "creation_defaults": {"way_type": way_type},
        "generated_at_creation": {"corridor_id": "c<n> in creation order"},
        "optional": dict(WAY_SHARED_OPTIONAL_ATTRIBUTES),
    }


def _demand_block() -> dict:
    flow_block = {
        "description": (
            "One <flow> row: an identity, a path declaration (the 'path' "
            "one-of group), an arrival process (the 'arrival' one-of group "
            "plus the optional arrival_model), and the optional demand "
            "parameters. Everything below is verified against the simulator "
            "loader's exported flow key sets at generation time."
        ),
        "required": dict(FLOW_REQUIRED_ATTRIBUTES),
        "generated_at_creation": {
            "flow_id": "f<n> in document order when left blank"
        },
        "one_of_groups": _flow_one_of_groups(),
        "path_attributes": dict(FLOW_PATH_ATTRIBUTES),
        "arrival_parameters": dict(ARRIVAL_SOURCE_KEYS),
        "optional": _flow_optional_records(),
    }
    _verify_flow_record(flow_block)
    return {
        "description": (
            "Demand is ONE <flows> list of attribute-style <flow> rows, one "
            "flow per line (SUMO style). A flow declares its path EITHER as "
            "origin + destination OR as route (the route_id of a route "
            "relation), never both and never neither. flow_id is functional "
            "and several flows may share one "
            "route; omit it to take the document-order name f0, f1, ..."
        ),
        "container": "flows",
        "record": "flow",
        "source_of_truth": (
            "loft.config.loader FLOW_PATH_KEYS / FLOW_ARRIVAL_SOURCE_KEYS / "
            "FLOW_ARRIVAL_CONTROL_KEYS / FLOW_DEMAND_PARAMETER_KEYS and "
            "flow_defaults(); generation fails on any drift"
        ),
        "arrival_models": list(ARRIVAL_MODELS),
        "flow": flow_block,
        "renamed_keys": dict(sorted(DEMAND_RENAMED_KEYS.items())),
        "singleton_blocks": {
            "traffic": {"arrival_rate": "0"},
            "demand_defaults": {
                "vehicle_type": "hybrid",
                "priority_class": "regular",
                "priority_rank": "0",
                "begin": "0",
            },
        },
    }


def _route_block() -> dict:
    """The route relation record (one entry, like a way class).

    A route is standalone network structure: an ordered chain of consecutive
    corridors with its own semantic identity, and NO demand information -
    several flows may reference one route by route_id.
    """
    return {
        "description": (
            f"A route is an OSM relation of type={ROUTE_RELATION_TYPE} whose "
            "ordered way members form one consecutive directed corridor "
            "chain: each member way starts at the node where the previous one "
            "ends, in authored nd order. A member way the simulator "
            "auto-splits expands in place into its ordered segments. A route "
            "carries no demand information; demand references it by route_id."
        ),
        "element": "relation",
        # The relation gate the simulator loader keys on. 'type' is upstream
        # OSM relation grammar, not our identity vocabulary -- which is exactly
        # why the VALUE is not 'route': that spelling is a public OSM relation
        # type for real-world transport routes and carries obligations (a
        # route=<mode> subtag) a UAM corridor chain does not satisfy. The value
        # is DERIVED from the simulator so the two cannot drift.
        "discriminator": {"type": ROUTE_RELATION_TYPE},
        "members": (
            "ordered <member type='way' ref='...'/> rows; every member is an "
            "airspace corridor way, head-to-tail in travel order"
        ),
        "required": ["route_id"],
        "creation_defaults": {},
        "generated_at_creation": {"route_id": "auto-generated by the plugin"},
        "attributes": {
            "route_id": attribute(
                "Semantic route identifier, unique across every element of "
                "the network (one namespace with node_id and corridor_id). "
                "Minted at creation when left blank.",
                type=TYPE_STRING,
                unit=NOT_A_QUANTITY,
            ),
        },
    }


#: Every place in the emitted schema that holds attribute records, as JSON
#: pointer-ish paths with ``*`` standing for "each key at this level". A
#: documentation generator walks these instead of hardcoding the shape, so a
#: new attribute block reaches the parameter table by being listed here.
ATTRIBUTE_TABLE_PATHS = (
    "required_attributes",
    "node_types/*/optional",
    "way_types/*/optional",
    "way_shared_optional_attributes",
    "routes/attributes",
    "network_smoothing/parameters",
    "demand/flow/required",
    "demand/flow/path_attributes",
    "demand/flow/arrival_parameters",
    "demand/flow/optional",
    "infrastructure_sites/required_parameters",
    "infrastructure_sites/site_types/*/model_attribute",
    "infrastructure_sites/site_types/*/models/*",
)


def _attribute_record_contract() -> dict:
    """How to read one attribute record, stated in the artifact itself.

    The documentation site builds a large parameter table from this file. It
    should not have to know which key holds the unit, nor which blocks hold
    attributes: both are declared here so the table is generated rather than
    transcribed.
    """
    return {
        "description": (
            "Every attribute record in the blocks listed under 'tables' has "
            "the same shape. A documentation generator reads name from the "
            "record's key and the rest from the fields named below."
        ),
        "fields": {
            "name": "the record's key in its containing table",
            "type": f"'type': one of {', '.join(VALUE_TYPES)}",
            "unit": (
                "'unit': a physical unit, or 'dimensionless' for a unitless "
                "number, or 'none' for a value that is not a magnitude"
            ),
            "default": (
                "'simulator_default': the EFFECTIVE value when the attribute "
                "is unset. 'creation_default' instead on a required "
                "attribute, which is always written and so is never unset; "
                "'default' instead in network_smoothing, whose values the "
                "editor authors wholesale rather than leaving to a fallback"
            ),
            "default_source": (
                "'default_source': where that value comes from, for the "
                "records that delegate to a configuration key"
            ),
            "description": "'description'",
            "constraints": (
                "'values' (allowed members), 'positive' and 'nonnegative'. "
                "Only bounds the simulator genuinely enforces are stated; the "
                "absence of a bound means none is enforced, not that none was "
                "looked up"
            ),
            "authored_in": (
                "'authored_in': the file that owns the attribute, present "
                "only on records that are NOT network tags"
            ),
        },
        "value_types": list(VALUE_TYPES),
        "units": list(UNITS),
        "dimensionless_marker": DIMENSIONLESS,
        "not_a_quantity_marker": NOT_A_QUANTITY,
        "tables": list(ATTRIBUTE_TABLE_PATHS),
    }


def iter_attribute_records(schema: dict):
    """Yield ``(path, key, record)`` for every attribute the schema declares.

    Walks :data:`ATTRIBUTE_TABLE_PATHS` so callers - the coverage tests, the
    documentation generator - agree with the artifact about where attributes
    live.
    """
    for pattern in ATTRIBUTE_TABLE_PATHS:
        for path, table in _resolve_table_path(schema, pattern.split("/"), ()):
            if not isinstance(table, dict):
                continue
            if _is_attribute_record(table):
                # A path may name one record directly rather than a table of
                # them (a site's model key is a single attribute).
                yield "/".join(path), path[-1], table
                continue
            for key, record in table.items():
                if _is_attribute_record(record):
                    yield "/".join((*path, key)), key, record


def _is_attribute_record(value) -> bool:
    return (
        isinstance(value, dict)
        and "description" in value
        and "type" in value
        and "unit" in value
    )


def _resolve_table_path(node, parts, path):
    if not parts:
        yield path, node
        return
    if not isinstance(node, dict):
        return
    head, rest = parts[0], parts[1:]
    keys = list(node) if head == "*" else [head]
    for key in keys:
        if key in node:
            yield from _resolve_table_path(node[key], rest, (*path, key))


# ---------------------------------------------------------------------------
# Description staleness detector
# ---------------------------------------------------------------------------
#
# The descriptions are authored HERE, not imported, so they can outlive the
# simulator behaviour they describe and nothing notices. That is not
# hypothetical: the vertiport_terminal description claimed
#
#     "Legacy corridor_type=vertiport_interface derives this way_type
#      silently"
#
# for a long time after the derive-way_type-from-corridor_type shim was
# deleted from the simulator, and after the label vertiport_interface stopped
# existing anywhere in the vocabulary.
#
# Two closed-world rules catch that class of drift. Both work on
# IDENTIFIER-SHAPED tokens only - lower-case words containing an underscore -
# because those are what vocabulary looks like and ordinary English prose is
# not. ("names", "period", "direction" are words; "vertiport_interface" is a
# claim about the vocabulary.)
#
#   1. UNKNOWN TERM. Every identifier-shaped token in a description must be a
#      term the simulator still exposes, a key/value this schema itself
#      defines, or a term one of the retired-vocabulary registries records.
#      `vertiport_interface` was none of those, so this rule alone would have
#      failed the build the day the shim was deleted.
#
#   2. RETIRED TERM OUTSIDE ITS OBITUARY. A term the simulator has retired -
#      taken from the simulator's OWN registries, not from a list copied here
#      - may only be named by the blocks whose job is to explain the
#      retirement (removed_keys, unmapped_tags, renamed_keys, legacy), or by
#      an attribute that is granted a written exemption below. Marker words
#      like "legacy" do NOT excuse it: the stale sentence above began with the
#      word "Legacy".
#
# Rule 1 is a ratchet: new prose that names something genuinely new has to say
# where the term comes from. That is the cost of the guarantee, and it is paid
# once per new word.

#: Identifier-shaped token: lower-case, digits allowed, at least one
#: underscore. Anchored on non-word boundaries so ``way_type=corridor``,
#: ``(min_headway)`` and ``min_headway.`` all yield the bare identifier.
_VOCABULARY_TOKEN_RE = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+")

#: Words that look like vocabulary but are the editor's own file and element
#: names rather than simulator terms. Each is a name a description legitimately
#: has to say out loud.
AUTHORING_VOCABULARY = frozenset({
    # Configuration and network file basenames.
    "simulation_config",
    "demand_config",
    "airspace_network",
    "network_smoothing",
    "infrastructure_file",
    "loft_sim",
    # Editor-side concepts named in the contract prose.
    "creation_defaults",
    "way_types",
    "node_types",
    "site_types",
    "vehicle_profiles",
    # The demand_config.xml element that defines user vehicle types, named by
    # the flow vehicle_type description.
    "vTypes",
})

#: Retired terms a specific attribute is allowed to name, because naming the
#: dead thing IS the point of that sentence. Recorded per attribute rather
#: than waived globally, so the exemption is auditable.
RETIRED_TERM_EXEMPTIONS = {
    # The smoothing filter was renamed when a free-form label stopped being
    # allowed to decide geometry; the description has to say which key it
    # replaced or the reader will keep authoring the old one.
    "way_types": frozenset({"corridor_types"}),
}

#: Blocks whose entire job is to explain retired vocabulary. Rule 2 does not
#: apply inside them; rule 1 still does.
_OBITUARY_BLOCKS = frozenset({
    "removed_keys",
    "unmapped_tags",
    "renamed_keys",
    "legacy_tag_aliases",
    "network_renamed_keys",
    "retired_keys",
    "renamed_node_types",
    "legacy",
})


def _simulator_live_terms() -> set[str]:
    """Vocabulary the simulator currently exposes, imported not transcribed."""
    from loft.config.loader import (  # noqa: PLC0415
        DEFAULT_DEMAND_CONFIG,
        DEFAULT_SIMULATION_CONFIG,
        OUTPUT_KINDS,
    )
    from loft.core.osm_schema import (  # noqa: PLC0415
        INFRASTRUCTURE_SITE_NODE_TYPES,
        SEMANTIC_ID_TAGS,
    )
    from loft.core.smoothing import CANONICAL_PARAMETERIZATIONS  # noqa: PLC0415

    terms: set[str] = set()
    terms |= set(CANONICAL_NODE_TYPES)
    terms |= set(CANONICAL_WAY_TYPES)
    terms |= set(INFRASTRUCTURE_SITE_NODE_TYPES)
    terms |= set(CANONICAL_SMOOTHING_METHODS)
    terms |= set(CANONICAL_PARAMETERIZATIONS)
    terms |= set(SEMANTIC_ID_TAGS)
    terms |= set(AIRSPACE_WAY_GATE_TAGS)
    # The route relation's ingestion gate VALUE, the counterpart of the way
    # gate above. It is a value and not a key, which is why it needs naming
    # here explicitly: the harvest below reads config keys, and no key spells
    # it.
    terms.add(ROUTE_RELATION_TYPE)
    terms |= set(SITE_NODE_TYPE_DIMENSIONS)
    terms |= set(ARRIVAL_MODELS)
    terms |= set(OUTPUT_KINDS)
    # Configuration keys, both section names and leaf keys, so a description
    # may point at separation.geofencing_buffer or vehicle.cruise_speed.
    for config in (DEFAULT_SIMULATION_CONFIG, DEFAULT_DEMAND_CONFIG):
        for section, value in config.items():
            terms.add(str(section))
            if isinstance(value, dict):
                terms.update(str(key) for key in value)
    return terms


def simulator_retired_terms() -> set[str]:
    """Vocabulary the simulator has RETIRED, from its own registries.

    Nothing here is a list maintained in this file: each entry is a registry
    the simulator itself keeps in order to migrate, warn about, or reject the
    old spelling. When the simulator retires a term, this set grows and rule 2
    starts failing every live description that still names it.
    """
    from loft.core.network import AirspaceNetwork  # noqa: PLC0415
    from loft.core.osm_schema import (  # noqa: PLC0415
        LEGACY_GEOMETRY_TAGS,
        LEGACY_NODE_TYPE_ALIASES,
        LEGACY_OBJECT_ID_TAG,
        LEGACY_STATIC_TAG_ALIASES,
        OPERATION_STRATEGY_TAGS,
        RETIRED_NETWORK_TAGS_BY_KIND,
    )

    retired: set[str] = set()
    retired |= set(LEGACY_STATIC_TAG_ALIASES)
    retired |= set(LEGACY_GEOMETRY_TAGS)
    retired |= set(LEGACY_NODE_TYPE_ALIASES)
    retired.add(LEGACY_OBJECT_ID_TAG)
    for tags in RETIRED_NETWORK_TAGS_BY_KIND.values():
        retired |= set(tags)
    # Operation strategy is NOT the editor's business: it is authored outside
    # the network, and this editor no longer carries its vocabulary in any
    # form. OPERATION_STRATEGY_TAGS is the simulator's own registry of the
    # tags its network loader warns about and ignores, so listing it here is
    # what stops a description from quietly re-introducing min_headway,
    # node_window and friends as if they were network attributes.
    retired |= set(OPERATION_STRATEGY_TAGS)
    # Smoothing keys the loader rejects outright.
    retired |= set(getattr(AirspaceNetwork, "_REMOVED_SMOOTHING_KEYS", {}))
    # The editor's own retirement registries, for the terms it dropped ahead
    # of or alongside the simulator.
    retired |= set(SMOOTHING_REMOVED_KEYS)
    retired |= set(DEMAND_RENAMED_KEYS)
    retired |= set(CNS_RETIRED_SITE_KEYS)
    retired |= set(CNS_SUFFIX_RENAMED_KEYS)
    retired |= set(CNS_SITE_NODE_TYPE_RENAMES)
    retired |= set(RETIRED_NETWORK_TAGS)
    retired |= set(NETWORK_RENAMED_KEYS)
    return retired


def _schema_declared_terms(schema: dict) -> set[str]:
    """Every key and enumerated value the schema itself defines as CURRENT.

    The obituary blocks are skipped deliberately. They are keyed BY the dead
    spellings, so harvesting them would file every retired term as live
    vocabulary and neuter rule 2.
    """
    terms: set[str] = set()

    def walk(node) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in _OBITUARY_BLOCKS:
                    continue
                terms.add(str(key))
                if key in {"values", "arrival_models", "path_keys", "parameter_keys"}:
                    if isinstance(value, list):
                        terms.update(str(item) for item in value)
                if key in {"runtime_attribute", "default_model", "model_key", "dimension"}:
                    terms.add(str(value))
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(schema)
    return terms


def _iter_descriptions(schema: dict):
    """Yield ``(path, text, is_obituary)`` for every authored prose string.

    Descriptions everywhere, plus the explanation strings inside the blocks
    that exist to document retired vocabulary - those are prose authored here
    too, and just as able to go stale.
    """

    def walk(node, path, obituary):
        if isinstance(node, dict):
            for key, value in node.items():
                here = (*path, str(key))
                in_obituary = obituary or str(key) in _OBITUARY_BLOCKS
                if isinstance(value, str):
                    if key == "description" or in_obituary:
                        yield "/".join(here), value, in_obituary
                else:
                    yield from walk(value, here, in_obituary)
        elif isinstance(node, list):
            for index, item in enumerate(node):
                yield from walk(item, (*path, str(index)), obituary)

    yield from walk(schema, (), False)


def audit_descriptions(schema: dict) -> list[str]:
    """Return one message per description that names stale vocabulary.

    An empty list means every identifier a description mentions is either
    current simulator vocabulary, something this schema defines, or a term
    named inside the block that documents its retirement.
    """
    live = _simulator_live_terms() | _schema_declared_terms(schema) | AUTHORING_VOCABULARY
    retired = simulator_retired_terms() - live
    problems: list[str] = []
    for path, text, is_obituary in _iter_descriptions(schema):
        owner = path.split("/")[-2] if "/" in path else path
        exempt = RETIRED_TERM_EXEMPTIONS.get(owner, frozenset())
        for token in dict.fromkeys(_VOCABULARY_TOKEN_RE.findall(text)):
            if token in live or token in AUTHORING_VOCABULARY:
                continue
            if token in retired:
                if is_obituary or token in exempt:
                    continue
                problems.append(
                    f"{path}: names the retired term '{token}'. The simulator "
                    "keeps it only in a migration/rejection registry, so a "
                    "live description must not present it as vocabulary. "
                    "Rewrite the sentence, or record the mention in "
                    "RETIRED_TERM_EXEMPTIONS with a reason."
                )
                continue
            problems.append(
                f"{path}: names '{token}', which the simulator does not "
                "expose and which no retired-vocabulary registry records. "
                "Either the term was removed and this sentence went stale, or "
                "it is new and belongs in AUTHORING_VOCABULARY."
            )
    return problems


def _carry_forward_editor_blocks(existing: dict) -> list:
    """Extract the editor-owned blocks from the previous schema file."""
    return list(existing.get("vehicle_profiles", DEFAULT_VEHICLE_PROFILES))


def build_schema(existing: dict | None = None) -> dict:
    existing = existing or {}
    vehicle_profiles = _carry_forward_editor_blocks(existing)
    schema: dict = {
        "schema_version": SCHEMA_VERSION,
        "generated_by": (
            "dev-tools/generate_schema.py - do not edit by hand; regenerate with "
            "'python dev-tools/generate_schema.py'"
        ),
        "source_of_truth": "loft.core.osm_schema (loft-sim simulator package)",
        "unit_convention": (
            "SI base units are implicit and carry no key suffix (seconds, "
            "metres, m/s, kg, Hz, W, J, dB/dBm, degrees). A key spells out "
            "its unit in full only when the value is NOT in the base unit, "
            "for example arrival_rate_per_hour. Because the unit is therefore "
            "NOT recoverable from the key, every attribute record below "
            "declares its own 'unit' field; this sentence states the naming "
            "rule, the per-attribute field states the fact. 'dimensionless' "
            "marks a number with no physical unit (a ratio, a probability, a "
            "count) and 'none' marks a value that is not a magnitude at all "
            "(an identifier, a label, an enum member, a boolean), so a "
            "missing unit can never be mistaken for an unfilled one."
        ),
        "attribute_record": _attribute_record_contract(),
        "required_attributes": REQUIRED_ATTRIBUTES,
        "authoring_contract": (
            "Creation stamps ONLY the class discriminator (node_type/way_type) "
            "plus the required attributes; the semantic id is minted in "
            "creation order. Optional attributes are left unwritten and the "
            "simulator supplies them silently at load time - a network "
            "carrying only the required tags loads warning-free and behaves "
            "identically. An attribute the user sets IS written, including "
            "when the value equals the simulator default: OSM tags carry no "
            "'explicitly set' bit, so intent is never inferred. The plugin's "
            "Schema panel lists every attribute of the selected element and "
            "labels each one 'required', 'set by you' or 'simulator default', "
            "which is what makes omitting defaults safe for discoverability."
        ),
        "airspace_way_gate_tags": list(AIRSPACE_WAY_GATE_TAGS),
        "vehicle_profiles": vehicle_profiles,
        "node_types": {
            node_type: _node_type_entry(node_type)
            for node_type in sorted(CANONICAL_NODE_TYPES)
            if node_type not in SITE_NODE_TYPE_DIMENSIONS
        },
        "way_types": {
            way_type: _way_type_entry(way_type) for way_type in CANONICAL_WAY_TYPES
        },
        "way_shared_optional_attributes": WAY_SHARED_OPTIONAL_ATTRIBUTES,
        "routes": _route_block(),
        "network_smoothing": {
            "description": (
                "Corridor smoothing, configured in additional.xml as one "
                "attribute-style <network_smoothing .../> element. Shape and "
                "resolution are separate concerns: the method and its shape "
                "parameters choose the curve, and resolution alone sets the "
                "output spacing."
            ),
            "element": "network_smoothing",
            "parameters": SMOOTHING_PARAMETERS,
            "removed_keys": dict(sorted(SMOOTHING_REMOVED_KEYS.items())),
        },
        "demand": _demand_block(),
        "output_kinds": {
            kind: {"attributes": attributes}
            for kind, attributes in OUTPUT_KIND_ATTRIBUTES.items()
        },
        "infrastructure_sites": _infrastructure_sites_block(),
        "retired_network_tags": list(RETIRED_NETWORK_TAGS),
        # The simulator's own retired-tag registry, per element kind. The
        # loader warns and ignores these on old files; the editor's LOFT-V
        # retired-tag rule and its remove_tag Quick Fix are driven by this
        # block, so a simulator-side retirement reaches the editor by
        # regenerating. Includes direction, priority_corridor and
        # corridor_type, all retired from the way vocabulary outright.
        "simulator_retired_tags_by_kind": {
            kind: list(tags)
            for kind, tags in sorted(RETIRED_NETWORK_TAGS_BY_KIND.items())
        },
        "network_renamed_keys": dict(sorted(NETWORK_RENAMED_KEYS.items())),
    }
    return schema


# ---------------------------------------------------------------------------
# The JOSM tagging preset, generated from the same schema
# ---------------------------------------------------------------------------
#
# JOSM's Tags/Memberships panel IS the attribute panel for nodes and ways, and
# it is driven by this preset file. Generating it here is the other half of
# "one defaults table": a simulator-side vocabulary change reaches the JOSM
# forms by regenerating, not by hand-editing XML.


#: The JOSM TagChecker ignore file that goes with the preset above. Generated
#: FROM the preset text, for the reason spelled out in
#: :func:`build_ignore_tags`.

#: The preset item kinds whose legal values are NOT the list they declare.
#:
#: * ``text`` - a free value. JOSM's ``items.Text.getValues()`` returns
#:   ``Collections.singleton(default_)`` when the item carries ``default=``, so
#:   a required field's pre-fill IS its complete declared vocabulary.
#: * ``multiselect`` - a delimiter-separated SET of the listed values. TagChecker
#:   compares the RAW tag value against the individual entries with no delimiter
#:   awareness, so a legal combination can never be "in presets".
#:
#: ``combo`` and ``check`` are deliberately absent: there the declared list IS
#: the vocabulary and JOSM's value check is doing real work.
FREE_VALUE_PRESET_ITEMS = ("text", "multiselect")

#: The airspace node classes the OBJECT PALETTE offers.
#:
#: ``waypoint`` is deliberately ABSENT, and this is the one entry whose absence
#: is a decision rather than an omission. A waypoint is not an object anyone
#: authors: it is a corridor's GEOMETRY. You draw a corridor, and its
#: intermediate nodes ARE its waypoints - so "create a Waypoint" invites the
#: user to place a node that means nothing on its own, and the palette should
#: not offer it.
#:
#: What stays, everywhere else:
#:
#: * ``waypoint`` remains in ``CANONICAL_NODE_TYPES`` and in this schema's
#:   ``node_types`` block, because it is the simulator's DEFAULT node type -
#:   a node with no ``node_type`` is read as a waypoint - and because the
#:   plugin's Schema panel renders its attribute table from that block whenever
#:   the user selects one of a corridor's intermediate nodes.
#: * the ``E:<key>`` lines of the generated TagChecker ignore file are scraped
#:   from the preset TEXT, so dropping an item can silently drop its keys and
#:   bring the "Presets do not contain property value" findings back. It does
#:   not here, and that is verified rather than assumed: every key the Waypoint
#:   item declared (``node_id``, ``altitude``, ``smoothing_weight``) is also
#:   declared by the three items that remain, so the derived key set is
#:   unchanged. :func:`build_ignore_tags` asserts exactly that, so removing a
#:   FUTURE item whose keys are unique fails generation instead of quietly
#:   regressing the finding count.
#:
#: The other three are authored DESIGNATIONS, not geometry: a junction exists
#: geometrically as soon as two corridors share a node, but whether it is a
#: controlled node (protected-node access logic) or a plain diverging point is
#: a choice only the author can make, and a vertiport is a terminal facility
#: with pad capacity. Those are objects; a waypoint is a bend in a line.
_NODE_TYPE_PRESETS = (
    ("vertiport", "Vertiport", "vertiport.svg"),
    ("cont_site", "Contingency Landing Site", "cont_site.svg"),
    ("intersection", "Controlled Node", "intersection.svg"),
    ("diverging_point", "Diverging Point", "diverging_point.svg"),
)

_WAY_TYPE_PRESETS = (
    ("corridor", "Corridor", "arterial_corridor.svg"),
    ("vertiport_terminal", "Vertiport Terminal", "interface_corridor.svg"),
)

_SITE_TYPE_PRESETS = (
    ("comm_site", "Communication Site", "comm_site.svg"),
    ("nav_site", "Navigation Site", "nav_site.svg"),
    ("surv_site", "Surveillance Site", "surv_site.svg"),
)

#: The icon on the preset GROUPS and on the Route item - everything that is not
#: one specific airspace object with a glyph of its own.
#:
#: It is the LOFT-Sim product icon, scaled to 64 px from
#: ``loft_edit/resources/icons/loft-edit-256.png`` (the same file the docs site serves as
#: ``doc/assets/img/loft-sim-editor-icon.png`` and the plugin sets as the JOSM
#: window and taskbar icon). It replaces ``airspace.svg``, a generic triangle
#: that said nothing about what the palette contains. 64 px because JOSM renders
#: a preset icon through ``ImageResource.attachImageIcon``, which scales to
#: SMALLICON (16) for the menu row and LARGEICON (24) for the dialog, doubled
#: under a HiDPI GUI scale.
_PRESET_GROUP_ICON = "../icons/loft_sim_object.png"

#: Prettier wording for the handful of keys whose humanised spelling reads
#: badly. The UNIT is deliberately NOT written here: it comes from the
#: attribute's own ``unit`` field, so the form and the schema cannot disagree
#: about what a number means.
_ATTRIBUTE_LABELS = {
    "altitude": "Altitude",
    "max_landing_rate_per_hour": "Max landing rate",
    "pad_count": "Pad count",
    "smoothing_weight": "Smoothing weight (NURBS)",
    "smoothing_anchor": "Smoothing anchor (NURBS must pass through)",
    "nominal_speed": "Nominal speed",
    "geofencing_buffer": "Geofencing buffer",
    "vehicle_access": "Vehicle access",
    "coverage_radius": "Coverage radius",
}


def _xml_escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def unit_suffix(spec) -> str:
    """`` m`` for a metre-valued attribute, empty for anything unitless.

    One helper for both places a unit is surfaced - the field label and the
    inherited-value hint - so a physical unit is never spelled by hand.
    """
    if not isinstance(spec, dict):
        return ""
    unit = spec.get("unit", "")
    return f" {unit}" if unit in PHYSICAL_UNITS else ""


def _preset_label(key: str, spec=None) -> str:
    """The visible field label, with the attribute's unit in brackets."""
    label = _ATTRIBUTE_LABELS.get(key, key.replace("_", " ").capitalize())
    suffix = unit_suffix(spec).strip()
    return f"{label} ({suffix})" if suffix else label


_NUMBER_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")


def default_with_unit(spec) -> str:
    """The inherited value as the form should show it, unit included.

    A few defaults are not numbers but SYMBOLIC: an unset
    ``max_interference_range`` resolves to this site's ``coverage_radius``,
    and an unset ``remote_id_d50`` to ``coverage_radius / 2``. Those are
    already expressed in the attribute's own unit, so appending it again
    ("coverage_radius m") would be nonsense - the unit rides only on a
    literal number.
    """
    if not isinstance(spec, dict):
        return ""
    text = str(spec.get("simulator_default", ""))
    if _NUMBER_RE.fullmatch(text.strip()):
        return f"{text}{unit_suffix(spec)}"
    return text


#: The value types a JOSM preset may render as a CLOSED value list. Nothing
#: else may, and the choice is made from the type rather than from whether the
#: record happens to carry a ``values`` key.
_ENUMERABLE_PRESET_TYPES = (TYPE_ENUM, TYPE_BOOLEAN)


def _preset_value_list(key: str, spec) -> list | None:
    """The closed value list for one preset field, or None for a free text box.

    DRIVEN BY THE DECLARED TYPE. Only an enum, a boolean, or a string that
    declares itself ``multi_value`` may render as ``<combo>`` / ``<multiselect>``
    with a ``values=`` list; everything else gets ``<text>``.

    This used to branch on whether the attribute record carried a ``values``
    key at all, which made a whole class of defect reachable: adding ``values``
    to a magnitude - as documentation of typical settings, say - would silently
    turn its preset field into a closed list, and JOSM reports every authored
    value outside such a list as "Presets do not contain property value". A
    corridor with nominal_speed=9 would then be flagged for holding a perfectly
    legal number. So a magnitude cannot reach a value list from here, and
    :func:`attribute` refuses to declare one in the first place.

    A plain string with no ``multi_value`` marker keeps its list too: a name
    drawn from a known set is a real closed list (the CNS model keys), and
    ``vehicle_access`` is the one key whose value is a comma-separated SET.
    """
    if not isinstance(spec, dict):
        return None
    values = spec.get("values")
    if not values:
        return None
    declared = spec.get("type")
    if declared in NUMERIC_TYPES:
        raise SystemExit(
            f"error: preset field '{key}' is a {declared} carrying a value "
            "list. A magnitude is constrained by its type and unit; a closed "
            "preset list would make every number outside it a JOSM 'not in "
            "presets' finding."
        )
    if declared not in _ENUMERABLE_PRESET_TYPES and declared != TYPE_STRING:
        raise SystemExit(
            f"error: preset field '{key}' has type {declared!r}, which may not "
            f"render as a closed value list (allowed: "
            f"{_ENUMERABLE_PRESET_TYPES + (TYPE_STRING,)})."
        )
    return list(values)


def _required_preset_field(key: str, spec: dict, indent: str = "        ") -> str:
    """A REQUIRED attribute, which keeps its ``default=`` pre-fill.

    ``default=`` both pre-fills the widget and writes the tag when the dialog
    is accepted. For a required attribute that is exactly what is wanted: it
    is written whether or not the user touches it.
    """
    label = _xml_escape(_preset_label(key, spec))
    default = _xml_escape(str(spec.get("creation_default", "")))
    values = _preset_value_list(key, spec)
    if values:
        joined = ",".join(str(value) for value in values)
        if spec.get("multi_value"):
            # A comma-separated SET (vehicle_access on a contingency landing
            # site): <combo> holds one value, so only <multiselect> can both
            # pre-fill the required default and accept "hybrid,quadrotor".
            return (
                f'{indent}<multiselect key="{key}" text="{label}" '
                f'values="{_xml_escape(joined)}" default="{default}" '
                'delimiter=","/>'
            )
        editable = "false" if len(values) == 1 else "true"
        return (
            f'{indent}<combo key="{key}" text="{label}" '
            f'values="{_xml_escape(joined)}" default="{default}" '
            f'editable="{editable}"/>'
        )
    return f'{indent}<text key="{key}" text="{label}" default="{default}"/>'


def _optional_preset_field(
    key: str,
    spec: dict,
    indent: str = "        ",
    *,
    unset_text: str | None = None,
) -> str:
    """An OPTIONAL attribute.

    The critical rule: NO ``default=`` attribute. A JOSM preset field with a
    ``default`` pre-fills the widget AND writes the tag when the dialog is
    accepted, which is precisely the materialize-everything behaviour being
    removed. The field starts empty, so accepting the dialog untouched writes
    nothing and the simulator supplies the value silently.

    The inherited value is surfaced in the visible LABEL instead, so it stays
    discoverable without being stamped. The label carries the attribute's
    unit, and so does the inherited value: with the unit suffixes gone from
    the keys, a bare "[unset = 40]" is the one place a user would otherwise
    have to guess between metres and feet.

    Optional booleans are rendered as a two-value combo rather than a
    ``<check>``: a checkbox has no honest "unset" state and JOSM writes one of
    its two values, which would re-materialize the default.

    *unset_text* replaces the bracketed inherited value when one field serves
    several models that inherit DIFFERENT values (see
    :func:`_shared_site_unset_text`).
    """
    label = _preset_label(key, spec)
    simulator_default = default_with_unit(spec)
    if unset_text:
        label = f"{label} [unset = {unset_text}]"
    elif simulator_default:
        label = f"{label} [unset = {simulator_default}]"
    else:
        label = f"{label} [unset = none]"
    escaped = _xml_escape(label)
    values = _preset_value_list(key, spec)
    if values:
        joined = ",".join(str(value) for value in values)
        if isinstance(spec, dict) and spec.get("multi_value"):
            # A delimiter-separated SET of the listed values. <combo> holds one
            # value, so it could never express vehicle_access="hybrid,quadrotor";
            # <multiselect> is the only element that can.
            return (
                f'{indent}<multiselect key="{key}" text="{escaped}" '
                f'values="{_xml_escape(joined)}" delimiter=","/>'
            )
        editable = "false" if len(values) == 1 else "true"
        return (
            f'{indent}<combo key="{key}" text="{escaped}" '
            f'values="{_xml_escape(joined)}" editable="{editable}"/>'
        )
    return f'{indent}<text key="{key}" text="{escaped}"/>'


#: Separator introducing the optional block. Everything below it is written
#: ONLY if the user fills it in.
_OPTIONAL_BANNER = (
    '        <space/>\n'
    '        <label text="Optional - blank means the simulator default in '
    'brackets; a value you enter is always written:"/>'
)


def build_preset(schema: dict) -> str:
    """Render the JOSM tagging preset from *schema*."""
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<presets xmlns="http://josm.openstreetmap.de/tagging-preset-1.0"',
        '         author="LOFT-Sim"',
        '         version="0.7"',
        '         shortdescription="LOFT-Edit"',
        '         description="LOFT-Sim structured UAM airspace objects">',
        "  <!-- GENERATED FILE - do not edit by hand.",
        "       Regenerate with 'python dev-tools/generate_schema.py', which builds",
        "       this preset and airspace_schema.json from one table so",
        "       the JOSM forms cannot drift from the simulator vocabulary.",
        "",
        "       Contract:",
        "       * Presets never add non-functional tags (name, airspace,",
        "         object_type, resource_type, service_class, priority_level,",
        "         comm_level/nav_level/surv_level). The simulator reads none of",
        "         them.",
        "       * ONLY WHAT THE USER TOUCHES IS WRITTEN. Creation stamps just",
        "         the class discriminator and the required attributes; every",
        "         optional field is listed but carries NO default= value, so",
        "         accepting the dialog untouched writes nothing for it and the",
        "         simulator supplies it silently at load time. The inherited",
        "         value is shown in each field's label as '[unset = X]'.",
        "         (This REVERSES the earlier materialize-at-creation rule. That",
        "         rule existed because JOSM's Tags/Memberships panel can only",
        "         show tags that exist, so omitting defaults destroyed",
        "         discoverability. The plugin's Schema panel now reads",
        "         airspace_schema.json at run time and lists every",
        "         attribute, labelled 'required' / 'set by you' /",
        "         'simulator default', for whatever",
        "         is selected, so that constraint is gone.)",
        "       * A value the user DOES set is written even when it equals the",
        "         simulator default. OSM tags carry no 'explicitly set' bit and",
        "         intent is never inferred.",
        "       * way_type is the canonical structural class and must be",
        "         authored explicitly; no label ever derives it.",
        "       * CNS sites belong on network/infrastructure.osm, not on the",
        "         airspace network layer, and they follow the SAME minimal",
        "         rule: node_type, the model key and coverage_radius are",
        "         written, every other device parameter only if the user fills",
        "         it in. coverage_radius is required rather than optional",
        "         because the simulator defaults it to 0, which under",
        "         radius_decay yields quality 0 at every distance - an unset",
        "         radius would switch the site off, not inherit a default. -->",
        # RECORDED EXCEPTION to "no product name on the editor's own surfaces"
        # (tests/test_schema_generation.py::
        # test_no_editor_facing_label_carries_the_product_name): the owner named
        # this root "LOFT-Edit Objects" in the UI-simplification round. The rule
        # is about the editor's OWN chrome - panel, menu, dialog, layer and
        # button names - and this group is not chrome, it is the PRODUCT'S
        # object palette: everything under it is a LOFT-Sim object with
        # LOFT-Sim semantics, and the user is picking from that vocabulary.
        # Do not "fix" this back to a de-branded name. The header's author=
        # above carries the product name for the separate reason that it IS
        # provenance and is what Preferences > Presets lists a source by.
        f'  <group name="LOFT-Edit Objects" icon="{_PRESET_GROUP_ICON}">',
        f'    <group name="Airspace" icon="{_PRESET_GROUP_ICON}">',
    ]

    for node_type, label, icon in _NODE_TYPE_PRESETS:
        entry = schema["node_types"].get(node_type)
        if entry is None:
            continue
        creation = entry["creation_defaults"]
        lines.append(
            f'      <item name="{label}" type="node" icon="../icons/{icon}">'
        )
        lines.append(f'        <key key="node_type" value="{node_type}"/>')
        lines.append('        <label text="Required (always written):"/>')
        lines.append(
            '        <text key="node_id" text="Node ID (blank = auto n0, n1, '
            '... in creation order)"/>'
        )
        altitude_label = _preset_label(
            "altitude", schema.get("required_attributes", {}).get("altitude")
        )
        lines.append(
            f'        <text key="altitude" text="{_xml_escape(altitude_label)}" '
            f'default="{creation.get("altitude", "0")}"/>'
        )
        # Every OTHER required attribute of the class, with its creation
        # default pre-filled so accepting the dialog writes it. The
        # contingency landing site is the class that has them
        # (vehicle_access, max_landing_rate_per_hour): the schema marked them
        # required, the preset used to omit them, and a site created from the
        # palette failed LOFT-V-H07 the moment it was validated.
        for key in entry.get("required", []):
            if key in ("node_id", "altitude"):
                continue
            spec = dict(schema.get("required_attributes", {}).get(key) or {})
            spec["creation_default"] = creation.get(key, "")
            lines.append(_required_preset_field(key, spec))
        lines.append(_OPTIONAL_BANNER)
        for key in sorted(entry.get("optional", {})):
            lines.append(_optional_preset_field(key, entry["optional"][key]))
        lines.append("      </item>")
        lines.append("")

    for way_type, label, icon in _WAY_TYPE_PRESETS:
        entry = schema["way_types"].get(way_type)
        if entry is None:
            continue
        lines.append(f'      <item name="{label}" type="way" icon="../icons/{icon}">')
        lines.append(f'        <key key="way_type" value="{way_type}"/>')
        lines.append(
            '        <label text="Altitude is set per waypoint node, not on '
            'the way."/>'
        )
        lines.append('        <label text="Required (always written):"/>')
        lines.append(
            '        <text key="corridor_id" text="Corridor ID (blank = auto '
            'c0, c1, ... in creation order)"/>'
        )
        lines.append(_OPTIONAL_BANNER)
        for key in sorted(entry.get("optional", {})):
            lines.append(_optional_preset_field(key, entry["optional"][key]))
        lines.append("      </item>")
        lines.append("")

    lines.append("    </group>")
    lines.append("")
    # "Infrastructure", not "CNS Infrastructure": the owner's UI-simplification
    # round. Infrastructure will not stay CNS-only - contingency landing sites
    # are coming - so the category is named for the class of object, and the CNS
    # dimensions stay where they belong, on the site types inside it.
    lines.append(
        f'    <group name="Infrastructure" icon="{_PRESET_GROUP_ICON}">'
    )
    lines.append(
        '      <label text="CNS sites live on network/infrastructure.osm. '
        'Select that layer before creating one; a site on the airspace '
        'network layer is relocated on the next write."/>'
    )
    infrastructure = schema["infrastructure_sites"]
    for node_type, label, icon in _SITE_TYPE_PRESETS:
        site = infrastructure["site_types"].get(node_type)
        if site is None:
            continue
        lines.append(f'      <item name="{label}" type="node" icon="../icons/{icon}">')
        lines.append(f'        <key key="node_type" value="{node_type}"/>')
        lines.append('        <label text="Required (always written):"/>')
        # node_id is minted by the plugin in creation order, exactly as n0/c0
        # are on the airspace network, so an empty field must be an acceptable
        # submission - required="true" would forbid it.
        lines.append(
            '        <text key="node_id" text="Site ID (blank = auto-generated '
            'by the plugin)"/>'
        )
        model_key = site["model_key"]
        models = sorted(site["models"])
        # The model key selects which parameter block the simulator evaluates,
        # so it is written like a class discriminator rather than left to the
        # silent fallback.
        model_label = _preset_label(model_key, site.get("model_attribute"))
        lines.append(
            f'        <combo key="{model_key}" text="{_xml_escape(model_label)}" '
            f'values="{",".join(models)}" '
            f'default="{_xml_escape(str(site.get("default_model", models[0])))}" '
            'editable="false"/>'
        )
        for key in sorted(infrastructure["required_parameters"]):
            lines.append(
                _required_preset_field(key, infrastructure["required_parameters"][key])
            )
        lines.append(_OPTIONAL_BANNER)
        # Every model's parameters are offered: the dialog is a discovery
        # surface, and a parameter that is not listed is a parameter the user
        # cannot find. None of them carries a default=, so accepting the
        # dialog untouched writes only the required set.
        seen: set[str] = set()
        for model in models:
            for key in sorted(site["models"][model]):
                if key in seen:
                    continue
                seen.add(key)
                lines.append(_optional_preset_field(
                    key,
                    site["models"][model][key],
                    unset_text=_shared_site_unset_text(key, site, models),
                ))
        lines.append("      </item>")
        lines.append("")

    lines.append("    </group>")
    lines.append("")
    # A CHILD of the object palette, and the third category beside Airspace and
    # Infrastructure. A route relation IS a LOFT-Sim object the user authors on
    # the map - select the corridors, pick the preset, name it - which is what
    # the deleted "Demand" group never was.
    lines.extend(_route_preset_group(schema))
    lines.append("  </group>")
    lines.append("</presets>")
    return "\n".join(lines) + "\n"


#: Flow keys JOSM already knows from another record, so listing them again would
#: say the same thing twice. ``route_id`` is declared by the Route item below,
#: which is where a user actually authors it.
_FLOW_KEYS_DECLARED_ELSEWHERE = ("route_id",)


def demand_flow_ignore_keys(schema: dict) -> list[str]:
    """The demand flow vocabulary, for the TagChecker ignore file.

    There used to be a ``Demand Flow Attributes (reference)`` preset item whose
    only job was to DECLARE these keys, because JOSM's ``TagChecker`` looks up
    every key of every tagged primitive in the loaded presets and raises
    "Presets do not contain property key" for each one it cannot find - measured
    against the installed jar, a selected flow drew one finding PER KEY.

    The owner's UI-simplification round deleted that item, and the whole
    ``Demand`` preset category with it: a flow is a row in
    ``config/demand_config.xml``, it is authored in the Demand panel's Add/Edit
    dialog, and a reference-only entry in the Presets menu is a menu entry that
    creates nothing. The finding it was answering is still real, so the answer
    moves to the other lever for exactly this situation, an ``E:<key>`` line in
    the ignore source. Verified in the jar rather than assumed:
    ``TagChecker.isTagIgnored`` calls ``isKeyIgnored`` FIRST and returns true on
    it, before ``isKeyInPresets`` is ever reached - so an ``E:`` key is exempt
    from the key check as well as the value check, which is what makes this a
    replacement for the declaration rather than half of one.

    Every flow key is listed, not just the free-value ones: with no preset item
    at all, an enum-valued flow key is no more "in presets" than a numeric one.

    The order follows the record's own tables so the generated file is stable.
    """
    flow = schema.get("demand", {}).get("flow", {})
    if not flow:
        return []
    keys: list[str] = []

    def _add(key: str) -> None:
        if key not in keys and key not in _FLOW_KEYS_DECLARED_ELSEWHERE:
            keys.append(key)

    for key in flow.get("required", []):
        _add(key)
    one_of = flow.get("one_of_groups", {})
    for group in sorted(one_of):
        for choice in one_of[group].get("choices", []):
            for key in choice.get("keys", []):
                _add(key)
    for key in flow.get("optional", []):
        _add(key)
    for key in flow.get("path_attributes", []):
        _add(key)
    return keys


def _route_preset_group(schema: dict) -> list[str]:
    """The ``Route`` category: one creatable object, the route relation.

    Its own category rather than a member of ``Airspace``, because the owner
    asked for three: Airspace, Infrastructure, Route. A route is neither a piece
    of airspace geometry nor a piece of equipment - it is an ordered chain over
    corridors that already exist - so it groups with neither.

    The Route item is a real creatable object: Ctrl-select the corridor ways in
    travel order, pick this preset, name the route, and JOSM's New Relation
    dialog builds it from the selection. That is now the ONLY route-creation
    path; the ``Create Route from Selected Corridors`` menu item is gone.

    The item carries a ``<roles>`` block, and that is a SECOND
    mechanism answering a SECOND JOSM check - not decoration on the key
    declarations above. ``RelationChecker`` raises ``RELATION_UNKNOWN``
    ("Relation type is unknown") by this route: ``initializePresets()`` keeps
    only presets whose data contains a ``Roles`` item, ``buildAllRoles()``
    matches those presets' keyed items against the relation's tags, and if the
    resulting role map comes out empty the finding fires. It NEVER INSPECTS THE
    ``type`` VALUE. So a preset without ``<roles>`` is invisible to it whatever
    the discriminator says, and every one of our route relations drew the
    finding. Renaming the gate value silenced a different rule -
    ``relation[type=route][!route]`` in ``data/validator/relation.mapcss`` -
    and left this one firing.

    Shape, verified against JOSM's ``data/tagging-preset.xsd``: ``<roles>``
    must be the LAST child of ``<item>``, and ``<role>`` accepts
    key/text/requisite/type/count/member_expression/regexp. The role key must
    be EMPTY: the plugin adds members as ``new RelationMember("", way)``, so a
    named role here would trade ``RELATION_UNKNOWN`` for a ``ROLE_EMPTY``
    finding on every member. ``key=""`` is valid and used 29 times in JOSM's
    own shipped presets.

    Everything below is driven by the generated records, so the preset cannot
    drift from the vocabulary the simulator actually reads.
    """
    routes = schema.get("routes", {})
    if not routes:
        return []
    lines = [f'    <group name="Route" icon="{_PRESET_GROUP_ICON}">']
    lines.append(f'      <item name="Route" type="relation" '
                 f'icon="{_PRESET_GROUP_ICON}">')
    for key, value in sorted(routes.get("discriminator", {}).items()):
        lines.append(f'        <key key="{key}" value="{value}"/>')
    lines.append(
        '        <label text="Select the corridor ways in travel order '
        'first; the members are the route."/>'
    )
    lines.append('        <label text="Required (always written):"/>')
    for key in routes.get("required", []):
        spec = routes.get("attributes", {}).get(key, {})
        label = _preset_label(key, spec)
        lines.append(
            f'        <text key="{key}" '
            f'text="{_xml_escape(label)} (blank = auto-generated)"/>'
        )
    # LAST child of <item>, per JOSM's tagging-preset.xsd, and the whole
    # reason RelationChecker can see this preset at all. Empty role key:
    # the plugin creates members with no role, so naming one here would
    # only move the finding to ROLE_EMPTY. See the docstring.
    lines.append("        <roles>")
    lines.append('            <role key="" text="corridor (in travel '
                 'order)" requisite="required" type="way"/>')
    lines.append("        </roles>")
    lines.append("      </item>")
    lines.append("    </group>")
    return lines


def free_value_preset_keys(preset_text: str) -> list[str]:
    """Every key the preset declares through a free-value item kind.

    Read back out of the GENERATED preset text rather than out of the schema
    tables, so the answer is about the file JOSM actually loads. The two cannot
    drift: the caller passes the very text it is about to write.
    """
    pattern = re.compile(
        r"<(" + "|".join(FREE_VALUE_PRESET_ITEMS) + r")\s[^>]*?key=\"([^\"]+)\""
    )
    return sorted({match.group(2) for match in pattern.finditer(preset_text)})


#: The class discriminators. Their legal values are a CLOSED list and JOSM's
#: value check does real work on them, so they are never exempted by key. But
#: the list JOSM knows is the set of values the palette's items declare, which
#: is not the same thing as the set the simulator accepts - see
#: :func:`undeclared_discriminator_values`.
_DISCRIMINATOR_KEYS = ("node_type", "way_type")

_PRESET_KEY_VALUE_RE = re.compile(
    r'<key\s+key="([^"]+)"\s+value="([^"]*)"'
)
_PRESET_COMBO_VALUES_RE = re.compile(
    r'<(?:combo|multiselect)\s[^>]*?key="([^"]+)"[^>]*?values="([^"]*)"'
)


def undeclared_discriminator_values(
    preset_text: str, schema: dict
) -> list[tuple[str, str]]:
    """Legal discriminator values that no preset item declares, as (key, value).

    THE SECOND WAY a removed palette item brings JOSM findings back, and the one
    the ``E:``-line audit cannot see. A palette item stamps its class with
    ``<key key="node_type" value="vertiport"/>``, and
    ``TaggingPresets.cachePresetItem`` registers exactly that one value - so the
    set of node_type values JOSM considers legal IS the set of items the palette
    offers. Deleting the ``Waypoint`` item therefore made ``node_type=waypoint``
    "not in presets" on every intermediate corridor node: measured, 0 findings
    -> 54 on sample_demo, with nothing wrong in the data at all.

    ``node_type`` must NOT be exempted by key (``E:node_type``): there the
    closed list is doing real work, and it is what catches a mistyped
    ``Waypoint``. The lever that fits is JOSM's TAG-scoped ignore line,
    ``K:<key>=<value>``, which exempts that one combination and leaves every
    other value checked - and additionally seeds the spell-check dictionary, so
    the mistyped spelling is offered the correct one. All of that is measured in
    ``PresetValueProbe`` (the ``K:node_type=waypoint`` rows), including the fact
    that ``E:`` is key-scoped and does nothing with a ``key=value`` payload.

    Derived, never hand-listed: the legal set comes from the schema's own
    ``required_attributes`` value list, the declared set is scraped from the
    generated preset, and the difference is what gets exempted. Restoring a
    palette item automatically removes its line again.
    """
    declared: dict[str, set[str]] = {}
    for key, value in _PRESET_KEY_VALUE_RE.findall(preset_text):
        declared.setdefault(key, set()).add(value)
    for key, values in _PRESET_COMBO_VALUES_RE.findall(preset_text):
        declared.setdefault(key, set()).update(
            token.strip() for token in values.split(",") if token.strip()
        )
    required = schema.get("required_attributes", {})
    missing: list[tuple[str, str]] = []
    for key in _DISCRIMINATOR_KEYS:
        legal = (required.get(key) or {}).get("values") or []
        for value in legal:
            if value not in declared.get(key, set()):
                missing.append((key, value))
    return sorted(missing)


def free_value_vocabulary_keys(schema: dict) -> list[str]:
    """Every free-value key the VOCABULARY has, independent of the preset.

    The counterpart to :func:`free_value_preset_keys`, and the reason it
    exists: the ignore file is SCRAPED from the preset text, so an item removed
    from the palette silently removes its keys from the file, and any key that
    item alone declared starts drawing "Presets do not contain property value"
    again. That is not hypothetical - the palette lost its ``Waypoint`` item on
    purpose (see :data:`_NODE_TYPE_PRESETS`), and it was only safe because
    every key it declared is also declared by an item that stayed.

    So the vocabulary states the requirement independently, and
    :func:`build_ignore_tags` fails generation when the scrape does not meet
    it. ``waypoint`` is still in ``node_types`` here even though the palette no
    longer offers it, which is exactly the point: the Schema panel renders that
    block for a corridor's intermediate nodes, so its keys still reach a
    workspace and still need the exemption.

    "Free value" is decided the same way the preset renderer decides it -
    :func:`_preset_value_list` returning nothing, or a ``multi_value`` list -
    so the two answers cannot drift apart by construction.
    """
    keys: set[str] = set()

    def consider(key: str, spec) -> None:
        values = _preset_value_list(key, spec)
        if not values or (isinstance(spec, dict) and spec.get("multi_value")):
            keys.add(key)

    required = schema.get("required_attributes", {})
    # The three identity/altitude fields every node and way item writes. The
    # class discriminators (node_type, way_type) are <key>/<combo> and are
    # deliberately not exempt: there the declared list IS the vocabulary.
    for key in ("node_id", "altitude", "corridor_id"):
        if key in required:
            consider(key, required[key])
    for block in ("node_types", "way_types"):
        for entry in schema.get(block, {}).values():
            for key, spec in (entry.get("optional") or {}).items():
                consider(key, spec)
    infrastructure = schema.get("infrastructure_sites", {})
    for key, spec in (infrastructure.get("required_parameters") or {}).items():
        consider(key, spec)
    for site in (infrastructure.get("site_types") or {}).values():
        for parameters in (site.get("models") or {}).values():
            for key, spec in parameters.items():
                consider(key, spec)
    for key, spec in (schema.get("routes", {}).get("attributes") or {}).items():
        consider(key, spec)
    return sorted(keys)


def build_ignore_tags(preset_text: str, schema: dict | None = None) -> str:
    """The JOSM TagChecker ignore file belonging to *preset_text*.

    MEASURED, not assumed; the measurement is
    ``plugin/src/test/java/org/loftsim/edit/PresetValueProbe.java``, which runs JOSM's own
    TagChecker over controlled preset variants and over this file.

    The owner's screenshot had 59 ``Presets do not contain property value``
    findings on a network whose every value is legal, and no file anywhere
    declared a value list for ``altitude``. The mechanism turned out to be one
    line of JOSM: ``TaggingPresets.cachePresetItem`` puts every
    ``KeyedItem``'s ``getValues()`` into the global key/value cache through
    ``MultiMap.putAll``, which uses ``computeIfAbsent`` - so DECLARING a key
    registers it whatever its value list is - and ``items.Text.getValues()``
    returns ``Collections.singleton(default_)``. A required field's
    ``default="0"`` pre-fill therefore declares that ``0`` is the ONLY legal
    altitude, and ``altitude=30`` is "not in presets". Measured: 62 findings on
    sample_demo, 0 with this file.

    Three non-fixes, each measured and each rejected:

    * dropping the key from the preset - the finding becomes "Presets do not
      contain property KEY" instead, and the editing form loses the field;
    * dropping ``default=`` - an empty value set IS the safe state
      (``TagChecker.isTagIgnored`` returns true for it), but ``default=`` is
      what WRITES a required attribute when the creation dialog is accepted, so
      this would trade a cosmetic finding for a missing required tag;
    * ``values_searchable="false"`` - exists, and feeds the preset search index
      only; the finding count is unchanged.

    What works is an ``E:<key>`` line in a TagChecker ignore source. It makes
    ``isKeyIgnored`` true, so the key is exempt from the value check while
    keeping its pre-fill and its form field, and it is the ONLY lever for a
    ``<multiselect>`` key: a comma-separated set can never be "in presets"
    because TagChecker compares the raw value against the individual entries.
    ``E:`` also adds the key to the spell-check dictionary, so a mistyped
    ``altitud`` is still offered ``altitude``.

    The ``# JOSM IgnoreTags`` first line is LOAD-BEARING:
    ``TagChecker.parseSource`` switches parsing mode on it, and a file without
    it is fed to the spellchecker instead (measured: one "Invalid spellcheck
    line: E:altitude" per entry, and the findings still there).

    The file has a SECOND block, the demand flow vocabulary, which no preset
    declares any more. See :func:`demand_flow_ignore_keys`; *schema* is read
    from airspace_schema.json when the caller does not pass one.
    """
    keys = free_value_preset_keys(preset_text)
    if schema is None and SCHEMA_PATH.exists():
        with open(SCHEMA_PATH, "r", encoding="utf-8") as handle:
            schema = json.load(handle)
    # THE SCRAPE IS CHECKED AGAINST THE VOCABULARY. Deriving this file from the
    # preset text is right - it is the file JOSM loads - but it makes the key
    # set a side effect of which items the palette happens to offer. A key the
    # vocabulary has and no remaining item declares would drop out silently and
    # bring its findings straight back, which is the regression that took the
    # count from 0 to 62 the first time. See :func:`free_value_vocabulary_keys`.
    missing = sorted(set(free_value_vocabulary_keys(schema or {})) - set(keys))
    if missing:
        raise SystemExit(
            "error: the TagChecker ignore file is scraped from the preset, and "
            "the preset no longer declares these free-value keys:\n  "
            + ", ".join(missing)
            + "\nThey are still in the vocabulary, so a workspace can still "
            "carry them and JOSM would report every value as 'Presets do not "
            "contain property value'. Either keep a preset item that declares "
            "them, or stop scraping the preset and derive this file from the "
            "schema (free_value_vocabulary_keys already computes the set)."
        )
    lines = [
        "# JOSM IgnoreTags",
        "; GENERATED FILE - do not edit by hand.",
        "; Regenerate with 'python dev-tools/generate_schema.py', which derives it",
        "; from josm/presets/loft_airspace_presets.xml so the two cannot drift.",
        ";",
        "; Every key below is declared by a preset item whose legal values are",
        "; NOT the list it declares: a <text> field (free value, whose declared",
        "; vocabulary is just its default= pre-fill) or a <multiselect> (a",
        "; comma-separated SET, which TagChecker has no delimiter awareness for).",
        "; Without these lines JOSM reports every authored value as 'Presets do",
        "; not contain property value' at severity Other. See",
        "; generate_schema.build_ignore_tags for the measurement.",
        ";",
        "; <combo> and <check> keys are deliberately NOT listed: there the",
        "; declared list is the real vocabulary and JOSM's check does real work.",
        ";",
    ]
    lines.extend(f"E:{key}" for key in keys)
    undeclared = undeclared_discriminator_values(preset_text, schema or {})
    if undeclared:
        lines.extend([
            ";",
            "; Class-discriminator values the SIMULATOR accepts and the object",
            "; palette does not offer. A palette item registers exactly the one",
            "; value its <key> stamps, so the legal set JOSM knows is the set of",
            "; items the palette has - and node_type=waypoint is legal without",
            "; being an authored object: a waypoint is a corridor's geometry, so",
            "; there is no 'create a Waypoint' item, but every intermediate",
            "; corridor node carries the tag. Measured: 54 findings on",
            "; sample_demo without these lines.",
            ";",
            "; 'K:' is TAG-scoped (this key=value only) where 'E:' is KEY-scoped;",
            "; the discriminators are never exempted by key, because there the",
            "; closed list is real work and is what catches a mistyped value.",
            "; See generate_schema.undeclared_discriminator_values and the",
            "; K:node_type=waypoint rows of PresetValueProbe.",
            ";",
        ])
        lines.extend(f"K:{key}={value}" for key, value in undeclared)
    flow_keys = demand_flow_ignore_keys(schema or {})
    if flow_keys:
        lines.extend([
            ";",
            "; The demand flow vocabulary. No preset declares these keys: a flow",
            "; is a row in config/demand_config.xml, authored in the Demand",
            "; panel, and the reference-only preset item that used to declare",
            "; them was deleted with the Demand preset category. Without these",
            "; lines a selected flow draws one 'Presets do not contain property",
            "; key' per key. See generate_schema.demand_flow_ignore_keys.",
            ";",
        ])
        lines.extend(f"E:{key}" for key in flow_keys)
    return "\n".join(lines) + "\n"


#: The three generated artifacts, in the order they are written.
GENERATED_FILES = (SCHEMA_PATH, PRESET_PATH, IGNORE_TAGS_PATH)


def render() -> dict[Path, str]:
    """Build all three artifacts IN MEMORY and return ``{path: text}``.

    Nothing is written here. The description auditor runs first and refuses
    to render prose that describes vocabulary the simulator no longer has, so
    a stale sentence is caught by ``--check`` or by CI rather than shipped.
    """
    existing = {}
    if SCHEMA_PATH.exists():
        with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
            existing = json.load(f)
    schema = build_schema(existing)
    problems = audit_descriptions(schema)
    if problems:
        raise SystemExit(
            "error: the schema descriptions name vocabulary the simulator "
            "does not expose:\n  " + "\n  ".join(problems)
        )
    preset_text = build_preset(schema)
    return {
        SCHEMA_PATH: json.dumps(schema, indent=2) + "\n",
        PRESET_PATH: preset_text,
        IGNORE_TAGS_PATH: build_ignore_tags(preset_text, schema),
    }


def drift() -> list[Path]:
    """The generated files whose committed content differs from a fresh render.

    The in-memory check that ``--check`` and ``loft-edit doctor`` run. It
    compares text with line endings normalised, so a CRLF checkout is not
    reported as drift, and it writes nothing by construction: there is no code
    path from here to a file.
    """
    stale: list[Path] = []
    for path, text in render().items():
        try:
            current = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        except OSError:
            current = None
        if current != text:
            stale.append(path)
    return stale


def write_all() -> None:
    for path, text in render().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print(f"Wrote {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="regenerate in memory and exit 1 if any committed artifact differs; "
             "writes nothing",
    )
    args = parser.parse_args(argv)
    if args.check:
        stale = drift()
        if stale:
            print("error: generated artifacts are stale for this simulator:")
            for path in stale:
                print(f"  {path}")
            print("Regenerate with: python dev-tools/generate_schema.py")
            return 1
        print("Generated artifacts are current for this simulator.")
        return 0
    write_all()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
