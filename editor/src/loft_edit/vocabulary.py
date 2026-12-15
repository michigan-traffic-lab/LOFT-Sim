"""The editor's own vocabulary tables, shared by the runtime and the generator.

Everything here is EITHER a registry the editor maintains itself (retired
spellings it rewrites on read, the CNS device-parameter tables that mirror
``loft.environment.infrastructure``, the demand key renames) OR a table derived
at import time from the simulator through :mod:`loft_edit.contract` (the
per-kind ``<output>`` attributes).

It is a separate module so that the RUNTIME never imports the generator:
``dev-tools/generate_schema.py`` builds ``airspace_schema.json`` and the JOSM
preset from these tables, and the writers, the validator and the infrastructure
layer read the same tables from here. One definition, two consumers.

Unit convention (mirrors the simulator): SI base units are implicit and carry
NO key suffix. A key spells out its unit in full only when the value is NOT in
the base unit (``arrival_rate_per_hour``). Because the unit is therefore NOT
recoverable from the key, every attribute record declares its own ``unit`` and
``type``; see :func:`attribute`.
"""

from __future__ import annotations

from loft_edit.contract import (
    DEFAULT_SIMULATION_CONFIG as SIMULATOR_DEFAULT_SIMULATION_CONFIG,
    OUTPUT_PATH_KEY as SIMULATOR_OUTPUT_PATH_KEY,
    OUTPUT_WINDOW_KEYS as SIMULATOR_OUTPUT_WINDOW_KEYS,
)

# ---------------------------------------------------------------------------
# Value type and unit vocabulary
# ---------------------------------------------------------------------------
#
# Two facts every attribute must state, because neither is recoverable from
# anywhere else in the artifact:
#
# * TYPE - how the simulator parses the value. It is taken from the parse
#   expression, never from the spelling of the default: the simulator reads
#   ``pad_count`` with ``parse_positive_integer`` and ``smoothing_weight``
#   with a float parser, and a default written ``1`` says nothing about
#   either.
# * UNIT - the project's convention is that SI base units are implicit and a
#   key carries no unit suffix, so removing ``_m``/``_mps`` from the keys took
#   the unit out of the name without putting it anywhere machine-readable.
#   ``unit_convention`` at the top of the schema states the RULE; this states
#   the FACT for each attribute.

TYPE_INTEGER = "integer"
TYPE_FLOAT = "float"
TYPE_BOOLEAN = "boolean"
TYPE_STRING = "string"
TYPE_ENUM = "enum"

VALUE_TYPES = (TYPE_INTEGER, TYPE_FLOAT, TYPE_BOOLEAN, TYPE_STRING, TYPE_ENUM)

#: Types whose value is a magnitude, and so must carry a physical unit or be
#: explicitly marked dimensionless.
NUMERIC_TYPES = (TYPE_INTEGER, TYPE_FLOAT)

#: A NUMBER with no physical dimension: a ratio, a probability, an exponent, a
#: plain count. Declared explicitly so "no unit" can never be confused with
#: "unit not filled in yet".
DIMENSIONLESS = "dimensionless"

#: Not a magnitude at all: an identifier, a free-form label, an enum member, a
#: boolean. Kept distinct from ``dimensionless`` so a reader can tell a
#: unitless NUMBER from a value that has no magnitude to convert.
NOT_A_QUANTITY = "none"

#: The closed set of physical units. Spelled unambiguously in ASCII rather
#: than prose, so a documentation table can render or convert them
#: mechanically.
PHYSICAL_UNITS = (
    "m",
    "s",
    "m/s",
    "m/s^2",
    "deg",
    "rad",
    "Hz",
    "W",
    "dBm",
    "dB",
    "kg",
    "J",
    "bit",
    "1/s",
    "1/h",
)

UNITS = (*PHYSICAL_UNITS, DIMENSIONLESS, NOT_A_QUANTITY)

#: The two canonical boolean spellings. The simulator's OSM tag parser
#: (``loft.core.osm_schema.parse_canonical_bool``) accepts EXACTLY these two,
#: case-sensitively, and rejects OSM's ``yes``/``no`` idiom outright.
BOOLEAN_VALUES = ["true", "false"]

#: Attribute record fields that were removed and must never come back. They
#: died with the switch to minimal writes: ``authoring_default`` recorded what
#: creation would stamp, and creation now stamps nothing optional, so it was
#: ``None`` on every attribute; ``default_owner`` was the constant
#: ``"simulator"``. ``simulator_default`` - the EFFECTIVE value when the
#: attribute is unset - is the one that carries meaning and is kept.
#: :func:`attribute` rejects the dead names so a copy-paste cannot revive them.
REMOVED_ATTRIBUTE_FIELDS = ("authoring_default", "default_owner")


def attribute(description: str, *, type: str, unit: str, **extra) -> dict:  # noqa: A002
    """One attribute record, with its value type and unit declared.

    ``type`` and ``unit`` are keyword-only and mandatory: an attribute added
    without them is a ``TypeError`` at generation time rather than a hole a
    documentation table silently renders as blank.
    """
    if type not in VALUE_TYPES:
        raise ValueError(f"unknown value type {type!r}; expected one of {VALUE_TYPES}")
    if unit not in UNITS:
        raise ValueError(f"unknown unit {unit!r}; expected one of {UNITS}")
    if type in NUMERIC_TYPES:
        if unit == NOT_A_QUANTITY:
            raise ValueError(
                f"a {type} attribute is a magnitude: give it a physical unit or "
                f"mark it {DIMENSIONLESS!r}, not {NOT_A_QUANTITY!r}"
            )
    elif unit != NOT_A_QUANTITY:
        raise ValueError(
            f"a {type} attribute has no magnitude, so its unit must be "
            f"{NOT_A_QUANTITY!r}, not {unit!r}"
        )
    for dead in REMOVED_ATTRIBUTE_FIELDS:
        if dead in extra:
            raise ValueError(f"{dead!r} was removed from the attribute record")
    values = extra.get("values")
    if type == TYPE_ENUM and not values:
        raise ValueError("an enum attribute must list its allowed values")
    if type == TYPE_BOOLEAN and list(values or ()) != BOOLEAN_VALUES:
        raise ValueError(
            f"a boolean attribute must offer exactly {BOOLEAN_VALUES}; the "
            "simulator rejects OSM's yes/no idiom"
        )
    # A value list is a CLOSED list, and the JOSM preset renders it as one.
    # JOSM then reports every authored value outside it as "Presets do not
    # contain property value", so listing values for a magnitude would turn
    # every number the list does not happen to name into a validator finding.
    # A number's constraint is its type and unit, never an enumeration.
    if values and type in NUMERIC_TYPES:
        raise ValueError(
            f"a {type} attribute must not enumerate values: a magnitude is "
            "constrained by its type and unit, and a preset value list would "
            "make every other number a JOSM 'not in presets' finding"
        )
    if extra.get("multi_value") and not values:
        raise ValueError("a multi_value attribute must list the values it accepts")
    return {"description": description, "type": type, "unit": unit, **extra}


def _scalar_text(value) -> str:
    """Render a simulator default as the text an authored attribute carries.

    A whole float is written without its fractional part (``60.0`` is authored
    ``60``), which is what keeps a generated document from differing from a
    hand-written one by nothing but a trailing zero.
    """
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


#: Retired demand spellings, mapped to the canonical key. The editor rewrites
#: them on read; the simulator rejects several of them outright.
DEMAND_RENAMED_KEYS = {
    "id": "flow_id",
    "begin_s": "begin",
    "end_s": "end",
    "period_s": "period",
    "poisson_period_s": "period",
    "arrival_rate_per_sec": "arrival_rate",
    "vehs_per_hour": "arrival_rate_per_hour",
    "volume_per_hour": "arrival_rate_per_hour",
    "probability_per_second": "probability",
    "number": "count",
    "origin_object_id": "origin",
    "destination_object_id": "destination",
    "route_object_id": "route",
    # The flow's path REFERENCE took the reference spelling: a flow says
    # route=/routes=, and only the route relation itself still says route_id.
    # These migrate FORWARD. Inverting them makes the editor write the retired
    # spelling, which the simulator rejects by name.
    "route_id": "route",
    "route_ids": "routes",
}


# ---------------------------------------------------------------------------
# Simulation-config output vocabulary (<output><summary_output file=.../></...>)
# ---------------------------------------------------------------------------

#: Default text for a per-kind output attribute the simulator leaves blank.
#: A blank simulator default means "unset"; where the editor nevertheless has
#: to write a number, this is the number it writes.
OUTPUT_KIND_EDITOR_DEFAULTS = {
    # Blank means "use the configured safe headway". The editor authors an
    # explicit threshold so the metric a package reports is stated in it.
    "separation_threshold": "10",
}


def _output_kind_attributes() -> dict:
    """The non-path attributes of one ``<output>`` row, per output kind.

    DERIVED from the simulator rather than hand-listed. The element NAME is
    the kind, its path attribute is ``file``, and everything else is the
    sampling window that kind actually honours plus any per-kind parameter.
    An earlier hand-written copy of this table is exactly what let the editor
    keep authoring ``<file kind="summary" path=.../>`` for a release after the
    simulator stopped reading it, so the table is now computed and there is
    nothing left to transcribe.

    ``interval`` and ``separation_threshold`` are SI seconds/metres, so they
    carry no unit suffix.
    """
    table: dict[str, dict[str, str]] = {}
    for kind, row in SIMULATOR_DEFAULT_SIMULATION_CONFIG["output"].items():
        window = SIMULATOR_OUTPUT_WINDOW_KEYS[kind]
        attributes = {key: _scalar_text(row.get(key, "")) for key in window}
        for key, value in row.items():
            if key == SIMULATOR_OUTPUT_PATH_KEY or key in window:
                continue
            attributes[key] = _scalar_text(value) or OUTPUT_KIND_EDITOR_DEFAULTS.get(
                key, ""
            )
        table[kind] = attributes
    return table


OUTPUT_KIND_ATTRIBUTES = _output_kind_attributes()


# ---------------------------------------------------------------------------
# CNS infrastructure-site vocabulary (canonical suffix-stripped keys)
# ---------------------------------------------------------------------------
#
# CNS sites are GEOGRAPHIC OBJECTS, so their position and their parameters
# live together on one element of one file: ``network/infrastructure.osm``,
# the scenario's ``input.infrastructure_file``. It is an ordinary .osm layer
# that JOSM opens next to the airspace network, carrying one <node> per site:
#
#   * lat/lon for the position,
#   * a ``node_id`` tag naming the site,
#   * a ``node_type`` tag in comm_site / nav_site / surv_site,
#   * a model key (comm_model / nav_model / surv_model) selecting the
#     propagation model, and
#   * the device parameters the author actually set.
#
# ``airspace_network.osm`` carries ZERO infrastructure content, and there is
# no join with any other file.
#
# Sites follow the SAME minimal-authoring contract as the airspace network:
# creation stamps the class discriminator, the minted node_id, the model key
# and the genuinely required parameters, and nothing else. Everything below
# marked optional is left unwritten and the simulator supplies it silently.
#
# Which parameters are REQUIRED was determined from the simulator, not
# assumed. ``loft.environment.infrastructure`` reads every device parameter
# through ``_float_tag(tags, key, <literal>)`` / ``_normalized_tag(...)``, so
# an absent tag takes a built-in default with no warning and no error - every
# one of them is genuinely optional. The single exception is
# ``coverage_radius``; see ``CNS_REQUIRED_PARAMETERS``.
#
# ``simulator_default`` is the EFFECTIVE value when the attribute is unset,
# which the plugin's Schema panel renders as inherited. Parameter names mirror
# the simulator's own spellings 1:1. SI base units are implicit: no key
# carries a unit suffix. Vehicle-velocity error stds are not authorable — the
# simulator models use built-in constants.

#: Every CNS device parameter is read through ``_float_tag(tags, key,
#: <literal>)``, so the parsed type is float unless the model explicitly
#: rounds it to an integer (``max_retransmissions``) or reads it as text
#: (``_normalized_tag``). The type below records what the simulator PARSES,
#: not what a tidy author would type: ``packet_size`` is a bit count read as a
#: float, and 512.5 is accepted.
_P = lambda type_, unit, default, description, **extra: attribute(  # noqa: E731
    description,
    type=type_,
    unit=unit,
    simulator_default=default,
    default_source="simulator built-in",
    **extra,
)

#: The model every site falls back to when its model key is absent, verified
#: against the simulator: ``_normalized_tag(tags, "<dim>_model",
#: "radius_decay")`` in ``comm_point_quality`` / ``nav_point_metrics`` /
#: ``surv_point_metrics``.
CNS_DEFAULT_SITE_MODEL = "radius_decay"

#: Parameters a site MUST carry. ``coverage_radius`` is the one device value
#: that cannot be delegated, and the reason is asymmetric rather than
#: cosmetic: the simulator reads it as ``_float_tag(tags, "coverage_radius",
#: 0.0)`` in all four models, and 0 means opposite things.
#:
#: * Under ``radius_decay`` - the model in force whenever the model key is
#:   absent - ``facility_quality_at_distance`` returns 0.0 for ``radius <=
#:   0.0``, so an unset radius does not inherit a sensible default, it turns
#:   the site OFF at every distance.
#: * Under ``ppp_2d_sinr`` / ``rtk_single_base`` /
#:   ``remote_id_network_receiver`` the guard is ``if radius > 0.0 and
#:   distance > radius: continue``, so an unset radius means NO range limit at
#:   all and the site covers the whole network.
#:
#: Neither reading is a safe omission, so this one is always written.
#: ``creation_default`` is the seed the editor stamps, exactly as ``altitude``
#: is seeded with 0 on an airspace node.
CNS_REQUIRED_PARAMETERS = {
    "coverage_radius": attribute(
        "Coverage radius (positive). REQUIRED: the simulator defaults it to "
        "0, which under radius_decay switches the site off entirely and "
        "under the other models removes the range limit altogether, so it is "
        "never safe to leave unwritten.",
        type=TYPE_FLOAT,
        unit="m",
        positive=True,
        creation_default="500",
        required_because=(
            "loft.environment.infrastructure.facility_quality_at_distance: "
            "'if radius <= 0.0 or distance_m > radius: return 0.0'"
        ),
    ),
}

CNS_RADIUS_DECAY_PARAMETERS = {
    "core_radius": _P(TYPE_FLOAT, "m", "0", "Full-quality core radius."),
    "max_quality": _P(TYPE_FLOAT, DIMENSIONLESS, "0.85", "Quality inside the core radius (0-1)."),
    "min_quality": _P(TYPE_FLOAT, DIMENSIONLESS, "0.25", "Quality at the coverage edge (0-1)."),
}

CNS_COMM_PPP_PARAMETERS = {
    "comm_protocol": _P(
        TYPE_ENUM, NOT_A_QUANTITY, "finite_blocklength_direct",
        "Protocol abstraction applied after SINR is computed.",
        values=["finite_blocklength_direct", "cellular_c2_simplified"],
    ),
    "transmit_power": _P(TYPE_FLOAT, "dBm", "30", "Site transmit power."),
    "path_loss_exponent": _P(TYPE_FLOAT, DIMENSIONLESS, "3.0", "2-D path-loss exponent."),
    "path_loss_constant": _P(TYPE_FLOAT, "dB", "30", "Constant path-loss term."),
    "noise_power": _P(TYPE_FLOAT, "dBm", "-100", "Receiver noise power."),
    "min_link_distance": _P(TYPE_FLOAT, "m", "10", "Path-loss near-field floor."),
    "max_interference_range": attribute(
        "Interference cut-off radius. Unset falls back to this site's "
        "coverage_radius.",
        type=TYPE_FLOAT,
        unit="m",
        simulator_default="coverage_radius",
        default_source="simulator built-in (this site's coverage_radius)",
    ),
    "sinr_quality_min": _P(TYPE_FLOAT, "dB", "-5", "SINR mapped to comm quality 0."),
    "sinr_quality_max": _P(TYPE_FLOAT, "dB", "20", "SINR mapped to comm quality 1."),
    "packet_size": _P(TYPE_FLOAT, "bit", "512", "Status/control packet payload."),
    "blocklength": _P(
        TYPE_FLOAT, DIMENSIONLESS, "300",
        "Finite-blocklength code length, counted in channel uses (symbols).",
    ),
    "status_link_bandwidth": _P(TYPE_FLOAT, "Hz", "20000", "Status-link bandwidth."),
    "target_packet_error_rate": _P(
        TYPE_FLOAT, DIMENSIONLESS, "0.001", "Reliability target for the rate backoff.",
    ),
    "base_latency": _P(TYPE_FLOAT, "s", "0.08", "Latency floor before transmission penalties."),
    "retransmission_delay": _P(TYPE_FLOAT, "s", "0.05", "Expected per-retry delay penalty."),
    "min_update_rate": _P(TYPE_FLOAT, "Hz", "1", "Lower bound for the derived update rate."),
    "max_update_rate": _P(TYPE_FLOAT, "Hz", "20", "Upper bound for the derived update rate."),
    "channel_group": _P(
        TYPE_STRING, NOT_A_QUANTITY, "default", "Only same-group comm sites interfere.",
    ),
}

CNS_COMM_CELLULAR_PARAMETERS = {
    "scheduler_interval": _P(TYPE_FLOAT, "s", "0.02", "Cellular scheduling interval."),
    # The one device parameter the simulator rounds to a whole number:
    # int(round(_float_tag(...))), floored at 0.
    "max_retransmissions": _P(
        TYPE_INTEGER, DIMENSIONLESS, "1", "Maximum link-layer retransmissions.",
    ),
    "channel_load": _P(
        TYPE_FLOAT, DIMENSIONLESS, "0.30",
        "Fraction of resources occupied by other traffic (0-1).",
    ),
    "desired_update_rate": _P(
        TYPE_FLOAT, "Hz", "10", "Application-desired status update rate.",
    ),
}

CNS_NAV_RTK_PARAMETERS = {
    "rtk_baseline_midpoint": _P(
        TYPE_FLOAT, "m", "16000", "Sigmoid midpoint of baseline-distance decay.",
    ),
    "rtk_baseline_transition": _P(TYPE_FLOAT, "m", "4000", "Sigmoid transition width."),
    "rtk_correction_quality": _P(
        TYPE_FLOAT, DIMENSIONLESS, "0.95", "Quality of the correction data (0-1).",
    ),
    "rtk_correction_link_quality": _P(
        TYPE_FLOAT, DIMENSIONLESS, "1.0", "Correction-link reliability multiplier (0-1).",
    ),
    "rtk_fixed_horizontal_error": _P(
        TYPE_FLOAT, "m", "0.05", "Horizontal error in the RTK-fixed case.",
    ),
    "standalone_horizontal_error": _P(
        TYPE_FLOAT, "m", "2.0", "Horizontal error at standalone GNSS.",
    ),
    "rtk_fixed_vertical_error": _P(
        TYPE_FLOAT, "m", "0.10", "Vertical error in the RTK-fixed case.",
    ),
    "standalone_vertical_error": _P(
        TYPE_FLOAT, "m", "3.0", "Vertical error at standalone GNSS.",
    ),
    # The RTK model reads the same two quality bounds as radius_decay, but
    # with DIFFERENT built-in defaults (0.95/0.20 against 0.85/0.25), so they
    # are listed again here rather than shared.
    "max_quality": _P(
        TYPE_FLOAT, DIMENSIONLESS, "0.95", "Upper bound of the RTK quality band (0-1).",
    ),
    "min_quality": _P(
        TYPE_FLOAT, DIMENSIONLESS, "0.20", "Lower bound of the RTK quality band (0-1).",
    ),
}

CNS_SURV_REMOTE_ID_PARAMETERS = {
    "remote_id_d50": attribute(
        "Distance of ~50% Remote ID reception. Unset is derived from this "
        "site's coverage_radius.",
        type=TYPE_FLOAT,
        unit="m",
        simulator_default="coverage_radius / 2",
        default_source="simulator built-in (derived from coverage_radius)",
    ),
    "remote_id_transition": attribute(
        "Sigmoid transition width for reception decay. Unset is derived from "
        "the reception midpoint.",
        type=TYPE_FLOAT,
        unit="m",
        simulator_default="remote_id_d50 / 4",
        default_source="simulator built-in (derived from remote_id_d50)",
    ),
    "receiver_availability": _P(
        TYPE_FLOAT, DIMENSIONLESS, "0.99", "Ground receiver availability (0-1).",
    ),
    "backend_success_rate": _P(
        TYPE_FLOAT, DIMENSIONLESS, "0.94", "UTM/backend success probability (0-1).",
    ),
    "remote_id_nominal_rate": _P(
        TYPE_FLOAT, "Hz", "2.36", "Nominal Remote ID report rate.",
    ),
    "remote_id_min_update_rate": _P(
        TYPE_FLOAT, "Hz", "0.2", "Lower bound for the derived update rate.",
    ),
    "remote_id_base_latency": _P(
        TYPE_FLOAT, "s", "1.2", "Base receiver/backend latency.",
    ),
    "remote_id_extra_gap_latency": _P(
        TYPE_FLOAT, "s", "1.5", "Extra latency as reception degrades.",
    ),
    "remote_id_latency_std": _P(
        TYPE_FLOAT, "s", "0.8", "Base latency standard deviation.",
    ),
    "source_position_error_std": _P(
        TYPE_FLOAT, "m", "5.0", "Broadcast source position error std.",
    ),
    "source_altitude_error_std": _P(
        TYPE_FLOAT, "m", "10.0", "Broadcast source altitude error std.",
    ),
}

#: The tag that selects a site's propagation model. It is a class
#: discriminator rather than a device parameter, but it is still an authored
#: attribute, so it declares its type and unit like everything else.
CNS_SITE_MODEL_ATTRIBUTE_DESCRIPTION = (
    "Selects which device-parameter block the simulator evaluates for this "
    "site. Absent falls back to radius_decay."
)

#: Site node_type -> the tag naming its propagation model. The CNS dimensions
#: abbreviate throughout: comm / nav / surv.
CNS_SITE_MODEL_KEYS = {
    "comm_site": "comm_model",
    "nav_site": "nav_model",
    "surv_site": "surv_model",
}

CNS_SITE_MODELS = {
    "comm_site": {
        "radius_decay": CNS_RADIUS_DECAY_PARAMETERS,
        "ppp_2d_sinr": {**CNS_COMM_PPP_PARAMETERS, **CNS_COMM_CELLULAR_PARAMETERS},
    },
    "nav_site": {
        "radius_decay": CNS_RADIUS_DECAY_PARAMETERS,
        "rtk_single_base": CNS_NAV_RTK_PARAMETERS,
    },
    "surv_site": {
        "radius_decay": CNS_RADIUS_DECAY_PARAMETERS,
        "remote_id_network_receiver": CNS_SURV_REMOTE_ID_PARAMETERS,
    },
}

# Retired site keys: never authored, never exported, stripped by the tag
# normalizer so re-opened old workspaces converge to the canonical form.
CNS_RETIRED_SITE_KEYS = frozenset({
    "airspace",
    "object_type",
    "infrastructure_type",
    "support_dimension",
    "support_level",
    "rtk_fixed_velocity_error_mps",
    "rtk_fixed_velocity_error",
    "standalone_velocity_error_mps",
    "standalone_velocity_error",
    "source_velocity_error_std_mps",
    "source_velocity_error_std",
})

# One-time spelling migrations from the retired suffixed keys to the canonical
# suffix-stripped spellings (values are preserved on rename). SI base units are
# implicit, so every _m / _s / _hz / _db / _dbm / _mps / _bits / _symbols
# suffix is dropped.
CNS_SUFFIX_RENAMED_KEYS = {
    "coverage_radius_m": "coverage_radius",
    "core_radius_m": "core_radius",
    "transmit_power_dbm": "transmit_power",
    "path_loss_constant_db": "path_loss_constant",
    "noise_power_dbm": "noise_power",
    "min_link_distance_m": "min_link_distance",
    "max_interference_range_m": "max_interference_range",
    "sinr_quality_min_db": "sinr_quality_min",
    "sinr_quality_max_db": "sinr_quality_max",
    "packet_size_bits": "packet_size",
    "blocklength_symbols": "blocklength",
    "status_link_bandwidth_hz": "status_link_bandwidth",
    "base_latency_s": "base_latency",
    "retransmission_delay_s": "retransmission_delay",
    "scheduler_interval_s": "scheduler_interval",
    "desired_update_rate_hz": "desired_update_rate",
    "max_update_rate_hz": "max_update_rate",
    "min_update_rate_hz": "min_update_rate",
    "rtk_baseline_midpoint_m": "rtk_baseline_midpoint",
    "rtk_baseline_transition_m": "rtk_baseline_transition",
    "rtk_fixed_horizontal_error_m": "rtk_fixed_horizontal_error",
    "rtk_fixed_vertical_error_m": "rtk_fixed_vertical_error",
    "standalone_horizontal_error_m": "standalone_horizontal_error",
    "standalone_vertical_error_m": "standalone_vertical_error",
    "remote_id_d50_m": "remote_id_d50",
    "remote_id_transition_m": "remote_id_transition",
    "remote_id_nominal_rate_hz": "remote_id_nominal_rate",
    "remote_id_min_update_rate_hz": "remote_id_min_update_rate",
    "remote_id_base_latency_s": "remote_id_base_latency",
    "remote_id_extra_gap_latency_s": "remote_id_extra_gap_latency",
    "remote_id_latency_std_s": "remote_id_latency_std",
    "source_position_error_std_m": "source_position_error_std",
    "source_altitude_error_std_m": "source_altitude_error_std",
    # The CNS dimensions abbreviate: communication -> comm, navigation -> nav,
    # surveillance -> surv, in every identifier and OSM tag.
    "surveillance_model": "surv_model",
    "communication_model": "comm_model",
    "navigation_model": "nav_model",
}

#: One-time site node_type spelling migrations (long CNS words -> abbreviated).
CNS_SITE_NODE_TYPE_RENAMES = {
    "communication_site": "comm_site",
    "navigation_site": "nav_site",
    "surveillance_site": "surv_site",
}

#: Legacy network tags the editor stops authoring entirely. They were never
#: read by the simulator; ``fixAdd``-ing them only made every object look like
#: it had CNS requirements to configure.
RETIRED_NETWORK_TAGS = (
    "comm_level",
    "nav_level",
    "surv_level",
    "surveillance_level",
    "service_class",
    "priority_level",
    "object_type",
    "resource_type",
    "airspace",
    "name",
    "pad_counts",
)

#: One-time static network-tag spelling migrations applied on read.
NETWORK_RENAMED_KEYS = {
    "pad_counts": "pad_count",
    "nominal_speed_mps": "nominal_speed",
    "geofencing_buffer_m": "geofencing_buffer",
    "vehicle_class": "vehicle_access",
}


def cns_site_parameter_keys(node_type: str) -> frozenset[str]:
    """All canonical authorable parameter keys for one site node_type.

    These are exactly the keys the infrastructure .osm layer may carry as node
    tags alongside ``node_id``/``node_type``; anything else is skipped. Being
    in this set says a tag is UNDERSTOOD, not that it is written - only the
    required set and what the author actually set are written.
    """
    canonical = CNS_SITE_NODE_TYPE_RENAMES.get(node_type, node_type)
    keys = set(CNS_REQUIRED_PARAMETERS)
    keys.add(CNS_SITE_MODEL_KEYS[canonical])
    for parameters in CNS_SITE_MODELS[canonical].values():
        keys.update(parameters)
    return frozenset(keys)


def cns_site_model_for(node_type: str, model: str | None = None) -> str:
    """The model in force for a site: the authored one, or the fallback.

    The fallback is the simulator's own (``radius_decay``), not merely the
    first entry of the table, so the editor's idea of which parameter block
    applies matches what the simulator will actually evaluate.
    """
    canonical = CNS_SITE_NODE_TYPE_RENAMES.get(node_type, node_type)
    models = CNS_SITE_MODELS[canonical]
    if model in models:
        return str(model)
    return CNS_DEFAULT_SITE_MODEL if CNS_DEFAULT_SITE_MODEL in models else next(iter(models))


def cns_site_creation_defaults(node_type: str, model: str | None = None) -> dict[str, str]:
    """The ENTIRE tag set stamped onto a newly created CNS site node.

    The class discriminator, the model key that selects the parameter block,
    and the required parameters - nothing else. ``node_id`` is required too
    but has no static default: it is minted in creation order against the IDs
    already on the layer.

    Every other device parameter is left unwritten and the simulator supplies
    it silently at load time; the preset dialog and the Schema panel are where
    they are discovered and set.
    """
    canonical = CNS_SITE_NODE_TYPE_RENAMES.get(node_type, node_type)
    model_key = CNS_SITE_MODEL_KEYS[canonical]
    defaults: dict[str, str] = {
        "node_type": canonical,
        model_key: cns_site_model_for(canonical, model),
    }
    for key, spec in CNS_REQUIRED_PARAMETERS.items():
        defaults[key] = str(spec["creation_default"])
    return defaults
