#!/usr/bin/env python3
"""Generate the W3C XML Schema for every configuration file LOFT-Sim defines.

Why XSD
-------

SUMO ships an XSD for every file type it reads, and that is the bar a
configuration format has to meet before third-party tooling can do anything
with it. Before this, the only schema artifact anywhere near LOFT-Sim was a
bespoke JSON shape generated on the editor side, which no XML tool can
consume: no editor completion, no ``xmllint``, no CI gate, and validation
hand-written twice -- once in the simulator loader and once in the editor
validator. That duplication is exactly the drift that produced several bugs.

XSD 1.0 was chosen over RELAX NG and Schematron because it is what every XML
editor, IDE and CI linter already supports without a plugin, and over JSON
Schema because these are XML documents. Its one relevant limitation is noted
under "Known limits" below.

Generated, not written
----------------------

Every element, attribute, type, enumeration and bound below is read out of the
code that already defines it. A hand-written XSD that drifts from the loader
is worse than none, so there is no second source of truth here:

===========================  ==============================================
Schema part                   Read from
===========================  ==============================================
simulation_config elements    ``loader.DEFAULT_SIMULATION_CONFIG``
  and attributes              (also the loader's closed-world unknown-key
                              check, so the two cannot disagree)
simulation_config bounds      ``loader.SIMULATION_EXCLUSIVE_MINIMUMS``,
                              ``loader.SIMULATION_NONNEGATIVE_KEYS``
simulation_config enums       ``loader.VISUALIZATION_COLOR_MODES``
<output> records              ``loader.OUTPUT_KINDS`` (the element NAME of
                              each record) and the per-kind attribute sets of
                              ``DEFAULT_SIMULATION_CONFIG``
demand_config singletons      ``loader.DEFAULT_DEMAND_CONFIG``
<flow> attributes             ``loader._FLOW_RESERVED_KEYS`` (exported as
                              ``FLOW_PATH_KEYS``) and the arrival/parameter key
                              sets beside it
arrival_model vocabulary      ``loft.core.arrival.ARRIVAL_MODELS``
<network_smoothing>           ``AirspaceNetwork.NETWORK_SMOOTHING_DEFAULTS``
smoothing vocabularies        ``loft.core.smoothing.CANONICAL_*``
<vType> rows                  ``loft.models.vehicle.VEHICLE_TYPE_RECORD_KEYS``
<corridor> rows               ``infrastructure.CORRIDOR_OVERRIDE_KEYS``
operation_strategy structure  ``operation_strategy._ROOT_KEYS`` and the
                              ``_*_MODULE_KEYS`` / ``*_RULE_ATTRS`` tables
operation_strategy bounds     ``operation_strategy._*_NUMERIC_RULES``
operation_strategy enums      ``operation_strategy.*_VOCAB``
===========================  ==============================================

Vocabulary rules encoded
------------------------

* **SI base units are implicit.** No attribute carries a unit suffix; only a
  non-SI unit is spelled out in full (``arrival_rate_per_hour``). The schema
  inherits this by taking attribute names verbatim from the code, and
  ``tools/check_conventions.py`` RULE-1 keeps it true at the source.
* **Every value lives in an attribute, never in element text.** Every
  generated complexType therefore has attributes and, where it nests,
  element-only content. No type permits mixed or simple content, so a value
  written as element text fails validation. ``simulation_config.xml`` is the
  one document whose settings are ``.sumocfg``-style OPTION elements
  (``<network_file value="..."/>``) rather than attributes of their record --
  a deliberate, scoped exception recorded in
  ``loader.load_simulation_document`` and enforced from both sides by
  ``tools/check_conventions.py`` RULE-10. The value still lives in an
  attribute (``@value``, ``use="required"``), so element text remains invalid
  there too.
* **Nesting is only for grouping.** A nested element exists only where the
  source structure nests (``<uncertainty><nav/></uncertainty>``), and every
  group is ``xs:all`` with each member optional and non-repeating -- grouping
  carries no order and no cardinality of its own. ``<flows><flow/></flows>``
  is the one genuine repeated-row container and is modelled as a sequence;
  ``<output>`` is an ``xs:all`` of at most one record per output kind, because
  the element name IS the kind.

Known limits
------------

There is no longer a conditional-attribute limit in ``<output>``: naming each
record after its kind means every kind declares exactly the parameters it
honours, so the sampling window a kind cannot honour is simply absent from its
type. (The previous ``<file kind="..."/>`` shape forced the union of every
kind's attributes onto one row, because XSD 1.0 has no conditional attribute
assignment.) The remaining conditional shapes -- the ``<flow>`` one-of groups,
the ``<class>`` rule tables, and whether a ``<vehicle>`` row must be complete
or may be a partial override -- are still loader-enforced and are called out
where they occur.

Conversely the schema is deliberately *stricter* than the loader in two
places, because the loader only runs its closed-world check for
``simulation_config``: unknown sections and attributes in ``demand_config``
and in ``additional.xml`` pass the loader silently and fail here. That is the
point.

Usage
-----

::

    python tools/generate_xsd.py            # write schema/*.xsd
    python tools/generate_xsd.py --check    # CI gate, writes nothing

``--check`` fails when a schema is stale with respect to the definitions it is
generated from, and when any shipped configuration file disagrees with its
schema. Validation needs ``xmlschema`` (``pip install -e ".[dev]"``).
"""

from __future__ import annotations

import argparse
import difflib
import os
import sys


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

SCHEMA_DIR = os.path.join(REPO_ROOT, "schema")

from loft.config import loader  # noqa: E402
from loft.config import operation_strategy as strategy  # noqa: E402
from loft.core import smoothing  # noqa: E402
from loft.core.arrival import ARRIVAL_MODELS  # noqa: E402
from loft.core.network import AirspaceNetwork  # noqa: E402
from loft.environment.infrastructure import CORRIDOR_OVERRIDE_KEYS  # noqa: E402
from loft.models.vehicle import (  # noqa: E402
    VEHICLE_TYPE_IDENTITY_KEY,
    VEHICLE_TYPE_RECORD_KEYS,
)


XS = "http://www.w3.org/2001/XMLSchema"
GENERATED_BY = "tools/generate_xsd.py"

#: Which schema validates which shipped file, decided by root element.
ROOT_TO_SCHEMA = {
    "simulation_config": "simulation_config.xsd",
    "demand_config": "demand_config.xsd",
    "additional": "additional.xsd",
    "additional_config": "additional.xsd",
    "operation_strategy": "operation_strategy.xsd",
}

_SKIP_DIRS = {
    ".git", ".venv", "venv", "__pycache__", "node_modules", "outputs",
    "dist", "build",
}
#: Roots scanned for shipped configuration files.
CONFIG_ROOTS = ("example", "tests/data")


# ---------------------------------------------------------------------------
# Emission primitives
# ---------------------------------------------------------------------------


def _escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


class Xsd:
    """A tiny deterministic XSD writer.

    Deterministic output matters more than elegance here: ``--check`` diffs the
    generated text against the checked-in file, so identical inputs must give
    byte-identical output.
    """

    def __init__(self, title: str, source: str):
        self.lines: list[str] = []
        self.depth = 0
        self.lines.append('<?xml version="1.0" encoding="utf-8"?>')
        self.lines.append(f"<!-- {title} -->")
        self.lines.append(
            f"<!-- GENERATED by {GENERATED_BY} from {source}. Do not edit by "
            "hand: regenerate, and CI fails when this file is stale. -->"
        )
        self.open("xs:schema", {
            "xmlns:xs": XS,
            "elementFormDefault": "qualified",
            "attributeFormDefault": "unqualified",
        })

    # -- structure ----------------------------------------------------------

    def _indent(self) -> str:
        return "  " * self.depth

    def open(self, tag: str, attrs: dict | None = None) -> None:
        self.lines.append(f"{self._indent()}<{tag}{self._attrs(attrs)}>")
        self.depth += 1

    def close(self, tag: str) -> None:
        self.depth -= 1
        self.lines.append(f"{self._indent()}</{tag}>")

    def empty(self, tag: str, attrs: dict | None = None) -> None:
        self.lines.append(f"{self._indent()}<{tag}{self._attrs(attrs)}/>")

    def comment(self, text: str) -> None:
        self.lines.append(f"{self._indent()}<!-- {text} -->")

    @staticmethod
    def _attrs(attrs: dict | None) -> str:
        if not attrs:
            return ""
        return "".join(f' {key}="{_escape(value)}"' for key, value in attrs.items())

    def finish(self) -> str:
        self.close("xs:schema")
        return "\n".join(self.lines) + "\n"

    # -- reusable simple types ---------------------------------------------

    def base_types(self) -> None:
        self.comment(
            "true/false, matched case-insensitively exactly as the loader's "
            "_coerce_atomic() does. xs:boolean is deliberately not used: it "
            "would also accept 1 and 0, which the loader coerces to int."
        )
        self.open("xs:simpleType", {"name": "loftBoolean"})
        self.open("xs:restriction", {"base": "xs:string"})
        self.empty("xs:pattern", {
            "value": "[Tt][Rr][Uu][Ee]|[Ff][Aa][Ll][Ss][Ee]",
        })
        self.close("xs:restriction")
        self.close("xs:simpleType")

        self.comment(
            'The empty string is the loader\'s "unset" sentinel: _dict_to_xml '
            "omits empty leaves on write and _deep_update skips them on read, "
            "so an attr=\"\" set in the file means the default applies."
        )
        self.open("xs:simpleType", {"name": "loftEmpty"})
        self.open("xs:restriction", {"base": "xs:string"})
        self.empty("xs:length", {"value": "0"})
        self.close("xs:restriction")
        self.close("xs:simpleType")

        self.comment(
            "Any number, or unset. Deliberately not xs:integer even where a "
            "default happens to be an int: _coerce_atomic decides int vs "
            "float from the text in the file, so total_duration defaults to 3600 "
            "and is written 120.0. Integer-only types are emitted per key, "
            "from the integer_only column of the numeric-rule tables."
        )
        self.open("xs:simpleType", {"name": "loftNumber"})
        self.empty("xs:union", {"memberTypes": "xs:double loftEmpty"})
        self.close("xs:simpleType")

    def bounded_number(
        self,
        name: str,
        *,
        minimum=None,
        minimum_inclusive: bool = True,
        maximum=None,
        integer_only: bool = False,
    ) -> None:
        """A named numeric type carrying the loader's own bound as a facet."""
        base = "xs:integer" if integer_only else "xs:double"
        self.open("xs:simpleType", {"name": name})
        self.open("xs:union")
        self.open("xs:simpleType")
        self.open("xs:restriction", {"base": base})
        if minimum is not None:
            facet = "xs:minInclusive" if minimum_inclusive else "xs:minExclusive"
            self.empty(facet, {"value": _number(minimum, integer_only)})
        if maximum is not None:
            self.empty("xs:maxInclusive", {"value": _number(maximum, integer_only)})
        self.close("xs:restriction")
        self.close("xs:simpleType")
        self.open("xs:simpleType")
        self.open("xs:restriction", {"base": "xs:string"})
        self.empty("xs:length", {"value": "0"})
        self.close("xs:restriction")
        self.close("xs:simpleType")
        self.close("xs:union")
        self.close("xs:simpleType")

    def enumeration(self, name: str, values, allow_empty: bool = True) -> None:
        self.open("xs:simpleType", {"name": name})
        self.open("xs:restriction", {"base": "xs:string"})
        for value in sorted(values):
            self.empty("xs:enumeration", {"value": value})
        if allow_empty:
            self.empty("xs:enumeration", {"value": ""})
        self.close("xs:restriction")
        self.close("xs:simpleType")

    def attribute(self, name: str, type_name: str) -> None:
        self.empty("xs:attribute", {
            "name": name, "type": type_name, "use": "optional",
        })


def _number(value, integer_only: bool) -> str:
    if integer_only:
        return str(int(value))
    text = repr(float(value))
    return text


def _type_for(value) -> str:
    """The type of a leaf, from the Python type of its default.

    int and float both map to ``loftNumber``. The default's Python type is a
    hint, not a contract: ``_coerce_atomic`` decides int vs float from the
    authored *text*, so ``total_duration`` defaults to ``3600`` yet every
    shipped config writes ``120.0``. Narrowing to xs:integer here would
    reject documents the loader accepts. Integer-only appears where the code
    genuinely enforces it -- the ``integer_only`` column of the
    operation-strategy numeric-rule tables.
    """
    if isinstance(value, bool):
        return "loftBoolean"
    if isinstance(value, (int, float)):
        return "loftNumber"
    return "xs:string"


# ---------------------------------------------------------------------------
# simulation_config.xsd
# ---------------------------------------------------------------------------


def _simulation_facet_types(xsd: Xsd) -> dict[str, str]:
    """Named types for the keys the loader's validator bounds. Returns a map
    of ``"section.key" -> type name``."""
    named: dict[str, str] = {}
    for dotted, minimum in sorted(loader.SIMULATION_EXCLUSIVE_MINIMUMS.items()):
        type_name = "sim_" + dotted.replace(".", "_")
        xsd.bounded_number(
            type_name, minimum=minimum, minimum_inclusive=False, integer_only=False
        )
        named[dotted] = type_name
    for dotted in sorted(loader.SIMULATION_NONNEGATIVE_KEYS):
        type_name = "sim_" + dotted.replace(".", "_")
        xsd.bounded_number(
            type_name, minimum=0.0, minimum_inclusive=True, integer_only=False
        )
        named[dotted] = type_name
    # No empty member: the loader merges an authored "" over the default and
    # then rejects it, so "unset" is spelled by omitting the option.
    xsd.enumeration(
        "sim_visualization_color_mode",
        loader.VISUALIZATION_COLOR_MODES,
        allow_empty=False,
    )
    named["visualization.color_mode"] = "sim_visualization_color_mode"
    return named


def build_simulation_config() -> str:
    xsd = Xsd(
        "LOFT-Sim simulation configuration (simulation_config.xml).",
        "loft.config.loader.DEFAULT_SIMULATION_CONFIG",
    )
    xsd.base_types()
    facets = _simulation_facet_types(xsd)

    defaults = loader.DEFAULT_SIMULATION_CONFIG

    # <output>: ONE element per output kind, the element name being the kind.
    # Because the kind is the element name rather than an attribute value, each
    # kind's attribute set is exact -- the XSD-1.0 "union of every kind's
    # attributes on one <file> row" looseness the old shape forced is gone.
    xsd.comment(
        "<output> is a container of one attribute-style record per output "
        "KIND, and the element name IS the kind (SUMO-style). Each kind "
        "therefore declares exactly the parameters it honours; the sampling "
        "window a kind does NOT honour is absent here and rejected by the "
        "loader (loader.OUTPUT_WINDOW_KEYS)."
    )
    for kind in loader.OUTPUT_KINDS:
        xsd.open("xs:complexType", {"name": f"output_{kind}Row"})
        xsd.empty("xs:attribute", {
            "name": loader.OUTPUT_PATH_KEY, "type": "xs:string", "use": "required",
        })
        for key in sorted(defaults["output"][kind]):
            if key == loader.OUTPUT_PATH_KEY:
                continue
            xsd.attribute(key, _type_for(defaults["output"][kind][key]))
        xsd.close("xs:complexType")

    xsd.open("xs:complexType", {"name": "outputSection"})
    xsd.open("xs:all")
    for kind in loader.OUTPUT_KINDS:
        xsd.empty("xs:element", {
            "name": kind, "type": f"output_{kind}Row", "minOccurs": "0",
        })
    xsd.close("xs:all")
    xsd.close("xs:complexType")

    xsd.comment(
        "Every other section is a GROUP of .sumocfg-style option elements: "
        "<key value=\"...\"/>, one setting per element, exactly as a .sumocfg "
        "writes <net-file value=\"net.net.xml\"/>. This is the one document in "
        "the tree with that shape; see loader.load_simulation_document for why. "
        "@value is required, so a bare <key/> fails validation."
    )
    for section in sorted(defaults):
        if section == "output":
            continue
        _emit_option_group_type(xsd, f"{section}Section", defaults[section],
                                prefix=section, facets=facets)

    xsd.open("xs:element", {"name": "simulation_config"})
    xsd.open("xs:complexType")
    xsd.open("xs:all")
    for section in sorted(defaults):
        type_name = "outputSection" if section == "output" else f"{section}Section"
        xsd.empty("xs:element", {
            "name": section, "type": type_name, "minOccurs": "0",
        })
    xsd.close("xs:all")
    xsd.close("xs:complexType")
    xsd.close("xs:element")
    return xsd.finish()


def _emit_option_group_type(xsd: Xsd, type_name: str, mapping: dict, *, prefix: str,
                            facets: dict[str, str] | None = None) -> None:
    """A complexType for one ``.sumocfg``-style grouping element.

    Scalars become ``<key value="..."/>`` option elements with an inline
    complexType; nested dicts become nested grouping elements. Grouping
    elements carry no attributes of their own -- nesting groups, and only an
    option carries a value.
    """
    facets = facets or {}
    scalars = {k: v for k, v in mapping.items() if not isinstance(v, dict)}
    groups = {k: v for k, v in mapping.items() if isinstance(v, dict)}

    for key in sorted(groups):
        _emit_option_group_type(
            xsd, f"{prefix}_{key}Group", groups[key], prefix=f"{prefix}_{key}",
            facets=facets,
        )

    xsd.open("xs:complexType", {"name": type_name})
    xsd.open("xs:all")
    for key in sorted(groups):
        xsd.empty("xs:element", {
            "name": key, "type": f"{prefix}_{key}Group", "minOccurs": "0",
        })
    for key in sorted(scalars):
        dotted = f"{prefix}.{key}"
        xsd.open("xs:element", {"name": key, "minOccurs": "0"})
        xsd.open("xs:complexType")
        xsd.empty("xs:attribute", {
            "name": loader.OPTION_VALUE_KEY,
            "type": facets.get(dotted) or _type_for(scalars[key]),
            "use": "required",
        })
        xsd.close("xs:complexType")
        xsd.close("xs:element")
    xsd.close("xs:all")
    xsd.close("xs:complexType")


def _emit_group_type(xsd: Xsd, type_name: str, mapping: dict, *, prefix: str,
                     facets: dict[str, str] | None = None) -> None:
    """A complexType for one grouping element: scalars become attributes,
    nested dicts become nested elements."""
    facets = facets or {}
    scalars = {k: v for k, v in mapping.items() if not isinstance(v, dict)}
    groups = {k: v for k, v in mapping.items() if isinstance(v, dict)}

    for key in sorted(groups):
        _emit_group_type(
            xsd, f"{prefix}_{key}Group", groups[key], prefix=f"{prefix}_{key}",
            facets=facets,
        )

    xsd.open("xs:complexType", {"name": type_name})
    if groups:
        xsd.open("xs:all")
        for key in sorted(groups):
            xsd.empty("xs:element", {
                "name": key, "type": f"{prefix}_{key}Group", "minOccurs": "0",
            })
        xsd.close("xs:all")
    for key in sorted(scalars):
        dotted = f"{prefix}.{key}"
        xsd.attribute(key, facets.get(dotted) or _type_for(scalars[key]))
    xsd.close("xs:complexType")


# ---------------------------------------------------------------------------
# demand_config.xsd
# ---------------------------------------------------------------------------


def build_demand_config() -> str:
    xsd = Xsd(
        "LOFT-Sim demand configuration (demand_config.xml).",
        "loft.config.loader.DEFAULT_DEMAND_CONFIG, the flow key sets beside it, "
        "and loft.models.vehicle.VEHICLE_TYPE_RECORD_KEYS",
    )
    xsd.base_types()
    xsd.enumeration("arrivalModel", ARRIVAL_MODELS)

    defaults = loader.DEFAULT_DEMAND_CONFIG
    for section in sorted(defaults):
        _emit_group_type(xsd, f"{section}Section", defaults[section], prefix=section)

    # A <flow> row's complete attribute set, straight out of the four key sets
    # the loader rejects unknown attributes against (_fixed_parameters).
    typed: dict[str, str] = {}
    for key in loader._FLOW_RESERVED_KEYS:
        typed[key] = "xs:string"
    for key in loader._ARRIVAL_SOURCE_KEYS:
        typed[key] = "loftNumber"
    for key in loader._ARRIVAL_CONTROL_KEYS:
        typed[key] = "loftNumber"
    typed["arrival_model"] = "arrivalModel"
    for key in loader._DEMAND_PARAMETER_KEYS:
        typed[key] = "xs:string"

    xsd.comment(
        "Exactly one arrival source (arrival_rate / arrival_rate_per_hour / "
        "period / probability / count) and exactly one path form "
        "(origin+destination XOR route) are required. XSD 1.0 cannot "
        "express either; loader._arrival_spec and _flow_path_form enforce them. "
        "@route REFERENCES a route relation, whose own identity attribute is "
        "route_id. That is SUMO's split between <route id=\"r0\"/>, which "
        "defines, and <vehicle route=\"r0\"/>, which references. Attribute "
        "ORDER is not expressible in XSD either; loader.FLOW_IDENTITY_KEY must "
        "lead the row and check_conventions.py RULE-11 enforces it."
    )
    xsd.open("xs:complexType", {"name": "flowRow"})
    for key in sorted(typed):
        xsd.attribute(key, typed[key])
    xsd.close("xs:complexType")

    xsd.open("xs:complexType", {"name": "flowsSection"})
    xsd.open("xs:sequence")
    xsd.empty("xs:element", {
        "name": "flow", "type": "flowRow", "minOccurs": "0",
        "maxOccurs": "unbounded",
    })
    xsd.close("xs:sequence")
    xsd.close("xs:complexType")

    xsd.comment(
        "A user vehicle type. vehicle_type is the identity; every other "
        "attribute is a performance or dynamics profile field. A "
        "<flow vehicle_type=\"...\"> in the same document REFERENCES it. The "
        "element is SUMO's <vType>; the identity attribute is not SUMO's bare "
        "id, the same divergence <route route_id=\"r0\"/> already makes."
    )
    xsd.open("xs:complexType", {"name": "vTypeRow"})
    xsd.empty("xs:attribute", {
        "name": VEHICLE_TYPE_IDENTITY_KEY, "type": "xs:string", "use": "required",
    })
    for key in sorted(VEHICLE_TYPE_RECORD_KEYS - {VEHICLE_TYPE_IDENTITY_KEY}):
        xsd.attribute(key, "xs:string" if key == "label" else "loftNumber")
    xsd.close("xs:complexType")

    xsd.open("xs:complexType", {"name": "vTypesSection"})
    xsd.open("xs:sequence")
    xsd.empty("xs:element", {
        "name": "vType", "type": "vTypeRow", "minOccurs": "0",
        "maxOccurs": "unbounded",
    })
    xsd.close("xs:sequence")
    xsd.close("xs:complexType")

    xsd.open("xs:element", {"name": "demand_config"})
    xsd.open("xs:complexType")
    xsd.open("xs:all")
    for section in sorted(defaults):
        xsd.empty("xs:element", {
            "name": section, "type": f"{section}Section", "minOccurs": "0",
        })
    xsd.empty("xs:element", {
        "name": "flows", "type": "flowsSection", "minOccurs": "0",
    })
    xsd.empty("xs:element", {
        "name": "vTypes", "type": "vTypesSection", "minOccurs": "0",
    })
    xsd.close("xs:all")
    xsd.close("xs:complexType")
    xsd.close("xs:element")
    return xsd.finish()


# ---------------------------------------------------------------------------
# additional.xsd
# ---------------------------------------------------------------------------


def build_additional() -> str:
    xsd = Xsd(
        "LOFT-Sim optional network post-processing (additional.xml).",
        "AirspaceNetwork.NETWORK_SMOOTHING_DEFAULTS and CORRIDOR_OVERRIDE_KEYS",
    )
    xsd.base_types()
    xsd.enumeration("smoothingMethod", smoothing.CANONICAL_SMOOTHING_METHODS)
    xsd.enumeration("smoothingParameterization", smoothing.CANONICAL_PARAMETERIZATIONS)

    smoothing_defaults = dict(AirspaceNetwork.NETWORK_SMOOTHING_DEFAULTS)
    overrides = {
        "method": "smoothingMethod",
        "parameterization": "smoothingParameterization",
        # int(float(...)) at use, so an authored 30.0 is accepted.
        "legacy_samples_per_segment": "loftNumber",
        # A comma-separated way_type list, or the literal "all".
        "way_types": "xs:string",
    }
    xsd.open("xs:complexType", {"name": "networkSmoothing"})
    for key in sorted(smoothing_defaults):
        xsd.attribute(key, overrides.get(key) or _type_for(smoothing_defaults[key]))
    xsd.close("xs:complexType")

    xsd.open("xs:complexType", {"name": "corridorOverrideRow"})
    xsd.empty("xs:attribute", {
        "name": "corridor_id", "type": "xs:string", "use": "required",
    })
    for key in sorted(CORRIDOR_OVERRIDE_KEYS):
        xsd.attribute(key, "loftNumber")
    xsd.close("xs:complexType")

    xsd.open("xs:complexType", {"name": "corridorOverridesSection"})
    xsd.open("xs:sequence")
    xsd.empty("xs:element", {
        "name": "corridor", "type": "corridorOverrideRow", "minOccurs": "0",
        "maxOccurs": "unbounded",
    })
    xsd.close("xs:sequence")
    xsd.close("xs:complexType")

    xsd.open("xs:complexType", {"name": "additionalDocument"})
    xsd.open("xs:all")
    xsd.empty("xs:element", {
        "name": "network_smoothing", "type": "networkSmoothing", "minOccurs": "0",
    })
    xsd.empty("xs:element", {
        "name": "corridor_overrides", "type": "corridorOverridesSection",
        "minOccurs": "0",
    })
    xsd.close("xs:all")
    xsd.close("xs:complexType")

    xsd.comment(
        "The loader does not check this document's root tag, and the tree "
        "ships both spellings. Both are declared rather than silently "
        "blessing one, because the schema documents what the loader accepts."
    )
    xsd.empty("xs:element", {"name": "additional", "type": "additionalDocument"})
    xsd.empty("xs:element", {
        "name": "additional_config", "type": "additionalDocument",
    })
    return xsd.finish()


# ---------------------------------------------------------------------------
# operation_strategy.xsd
# ---------------------------------------------------------------------------


def _emit_rule_attributes(xsd: Xsd, keys) -> None:
    for key in sorted(keys):
        if key in strategy._LOCAL_POSITIVE_PARAMETERS:
            xsd.attribute(key, f"strategyPositive_{key}")
        elif key in strategy._LOCAL_NONNEGATIVE_PARAMETERS:
            xsd.attribute(key, f"strategyNonNegative_{key}")
        else:
            xsd.attribute(key, "xs:string")


def build_operation_strategy() -> str:
    xsd = Xsd(
        "LOFT-Sim operation strategy (operation_strategy.xml).",
        "loft.config.operation_strategy key tables, numeric rules and vocabularies",
    )
    xsd.base_types()

    xsd.enumeration("strategicModel", strategy.STRATEGIC_MODEL_VOCAB)
    xsd.enumeration("followingModel", strategy.FOLLOWING_MODEL_VOCAB)
    xsd.enumeration("intersectionModel", strategy.INTERSECTION_MODEL_VOCAB)
    xsd.enumeration("contingencyModel", strategy.CONTINGENCY_MODEL_VOCAB)
    xsd.enumeration("capacityScope", strategy.CAPACITY_SCOPE_VOCAB)
    xsd.enumeration("queuePolicy", strategy.QUEUE_POLICY_VOCAB)
    xsd.enumeration(
        "schemaVersion",
        strategy.SUPPORTED_OPERATION_STRATEGY_SCHEMA_VERSIONS,
        allow_empty=False,
    )
    xsd.enumeration("nodeClass", strategy._NODE_CLASS_VALUES, allow_empty=False)

    for key in sorted(strategy._LOCAL_POSITIVE_PARAMETERS):
        xsd.bounded_number(f"strategyPositive_{key}", minimum=0.0,
                           minimum_inclusive=False)
    for key in sorted(strategy._LOCAL_NONNEGATIVE_PARAMETERS):
        xsd.bounded_number(f"strategyNonNegative_{key}", minimum=0.0,
                           minimum_inclusive=True)

    numeric_rules = {
        "strategic": strategy._STRATEGIC_NUMERIC_RULES,
        "tactical": strategy._TACTICAL_NUMERIC_RULES,
        "contingency": strategy._CONTINGENCY_NUMERIC_RULES,
    }
    for scope, rules in numeric_rules.items():
        for key in sorted(rules):
            minimum, inclusive, maximum, integer_only = rules[key]
            xsd.bounded_number(
                f"{scope}_{key}",
                minimum=minimum,
                minimum_inclusive=inclusive,
                maximum=maximum,
                integer_only=integer_only,
            )

    enum_types = {
        "model": None,  # scope-dependent, handled per section
        "corridor_model": "followingModel",
        "vertiport_model": "followingModel",
        "intersection_model": "intersectionModel",
        "capacity_scope": "capacityScope",
        "queue_policy": "queuePolicy",
    }

    def type_of(scope: str, key: str) -> str:
        if key in numeric_rules[scope]:
            return f"{scope}_{key}"
        named = enum_types.get(key)
        if named:
            return named
        default = {
            "strategic": strategy.DEFAULT_STRATEGIC_CONFIG,
            "tactical": strategy.DEFAULT_TACTICAL_CONFIG,
            "contingency": strategy.DEFAULT_CONTINGENCY_CONFIG,
        }[scope].get(key)
        if isinstance(default, bool):
            return "loftBoolean"
        return "xs:string"

    # <strategic model="..."><parameters .../></strategic>
    strategic_keys = sorted(strategy._STRATEGIC_MODULE_KEYS - {"model"})
    xsd.open("xs:complexType", {"name": "strategicParameters"})
    for key in strategic_keys:
        xsd.attribute(key, type_of("strategic", key))
    xsd.close("xs:complexType")

    xsd.open("xs:complexType", {"name": "strategicSection"})
    xsd.open("xs:all")
    xsd.empty("xs:element", {
        "name": "parameters", "type": "strategicParameters", "minOccurs": "0",
    })
    xsd.close("xs:all")
    xsd.attribute("model", "strategicModel")
    xsd.close("xs:complexType")

    # <tactical><defaults/><class_defaults/><element_overrides/></tactical>
    xsd.open("xs:complexType", {"name": "tacticalDefaults"})
    for key in sorted(strategy._TACTICAL_MODULE_KEYS):
        xsd.attribute(key, type_of("tactical", key))
    xsd.close("xs:complexType")

    xsd.comment(
        "A <class> row is keyed by the canonical structural class. Which "
        "attribute table applies depends on @name: vertiport rows take "
        "VERTIPORT_RULE_ATTRS, node classes NODE_RULE_ATTRS, everything else "
        "CORRIDOR_RULE_ATTRS. XSD 1.0 cannot switch on an attribute value, so "
        "the union is allowed here and _validate_strategy_structure narrows it."
    )
    class_attrs = (
        set(strategy.CORRIDOR_RULE_ATTRS)
        | set(strategy.NODE_RULE_ATTRS)
        | set(strategy.VERTIPORT_RULE_ATTRS)
    )
    xsd.open("xs:complexType", {"name": "classRow"})
    xsd.empty("xs:attribute", {
        "name": "name", "type": "nodeClassOrWayType", "use": "required",
    })
    _emit_rule_attributes(xsd, class_attrs)
    xsd.close("xs:complexType")

    xsd.comment(
        "@name is a node class or a structural way_type; the loader's node "
        "class list is closed, way types are not, so this stays a string."
    )
    xsd.open("xs:simpleType", {"name": "nodeClassOrWayType"})
    xsd.open("xs:restriction", {"base": "xs:string"})
    xsd.empty("xs:minLength", {"value": "1"})
    xsd.close("xs:restriction")
    xsd.close("xs:simpleType")

    xsd.open("xs:complexType", {"name": "classDefaultsSection"})
    xsd.open("xs:sequence")
    xsd.empty("xs:element", {
        "name": "class", "type": "classRow", "minOccurs": "0",
        "maxOccurs": "unbounded",
    })
    xsd.close("xs:sequence")
    xsd.close("xs:complexType")

    xsd.open("xs:complexType", {"name": "elementOverrideRow"})
    xsd.empty("xs:attribute", {
        "name": "element_id", "type": "xs:string", "use": "required",
    })
    _emit_rule_attributes(
        xsd, set(strategy.CORRIDOR_RULE_ATTRS) | set(strategy.NODE_RULE_ATTRS)
    )
    xsd.close("xs:complexType")

    xsd.open("xs:complexType", {"name": "elementOverridesSection"})
    xsd.open("xs:sequence")
    xsd.empty("xs:element", {
        "name": "element", "type": "elementOverrideRow", "minOccurs": "0",
        "maxOccurs": "unbounded",
    })
    xsd.close("xs:sequence")
    xsd.close("xs:complexType")

    xsd.open("xs:complexType", {"name": "tacticalSection"})
    xsd.open("xs:all")
    xsd.empty("xs:element", {
        "name": "defaults", "type": "tacticalDefaults", "minOccurs": "0",
    })
    xsd.empty("xs:element", {
        "name": "class_defaults", "type": "classDefaultsSection", "minOccurs": "0",
    })
    xsd.empty("xs:element", {
        "name": "element_overrides", "type": "elementOverridesSection",
        "minOccurs": "0",
    })
    xsd.close("xs:all")
    xsd.close("xs:complexType")

    # The same set _validate_strategy_structure accepts. ``enabled`` is not
    # authorable: merge_strategy_into_configs derives it from @model, and the
    # loader rejects it, so declaring it here blessed a file that cannot load.
    contingency_keys = sorted(
        strategy._CONTINGENCY_MODULE_KEYS - {"model", "enabled"}
    )
    xsd.open("xs:complexType", {"name": "contingencyParameters"})
    for key in contingency_keys:
        xsd.attribute(key, type_of("contingency", key))
    xsd.close("xs:complexType")

    xsd.open("xs:complexType", {"name": "contingencySection"})
    xsd.open("xs:all")
    xsd.empty("xs:element", {
        "name": "parameters", "type": "contingencyParameters", "minOccurs": "0",
    })
    xsd.close("xs:all")
    xsd.attribute("model", "contingencyModel")
    xsd.close("xs:complexType")

    # The child sections are exactly the loader's closed-world _ROOT_KEYS minus
    # the two root attributes. A <metadata> section used to be declared here
    # although the loader never accepted one, so a schema-valid file failed to
    # load; failing generation on any mismatch keeps the two from drifting.
    root_sections = {
        "strategic": "strategicSection",
        "tactical": "tacticalSection",
        "contingency": "contingencySection",
    }
    root_attributes = {"strategy_id", "schema_version"}
    if set(root_sections) != set(strategy._ROOT_KEYS) - root_attributes:
        raise SystemExit(
            "operation_strategy._ROOT_KEYS no longer matches the sections "
            "tools/generate_xsd.py emits; update build_operation_strategy."
        )
    xsd.open("xs:element", {"name": "operation_strategy"})
    xsd.open("xs:complexType")
    xsd.open("xs:all")
    for name, type_name in root_sections.items():
        xsd.empty("xs:element", {
            "name": name, "type": type_name, "minOccurs": "0",
        })
    xsd.close("xs:all")
    xsd.empty("xs:attribute", {
        "name": "strategy_id", "type": "xs:string", "use": "required",
    })
    xsd.empty("xs:attribute", {
        "name": "schema_version", "type": "schemaVersion", "use": "required",
    })
    xsd.close("xs:complexType")
    xsd.close("xs:element")
    return xsd.finish()


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


BUILDERS = {
    "simulation_config.xsd": build_simulation_config,
    "demand_config.xsd": build_demand_config,
    "additional.xsd": build_additional,
    "operation_strategy.xsd": build_operation_strategy,
}


def generate() -> dict[str, str]:
    return {name: build() for name, build in sorted(BUILDERS.items())}


def _read(name: str) -> str | None:
    """The checked-in schema, line endings normalised.

    ``.gitattributes`` stores these with LF, but ``core.autocrlf=true`` on
    Windows checks them out with CRLF. Comparing raw bytes would report every
    schema stale on a fresh Windows clone, so content is what is compared.
    """
    path = os.path.join(SCHEMA_DIR, name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read().replace("\r\n", "\n").replace("\r", "\n")


def write(schemas: dict[str, str]) -> list[str]:
    os.makedirs(SCHEMA_DIR, exist_ok=True)
    written = []
    for name, text in schemas.items():
        if _read(name) == text:
            continue
        with open(
            os.path.join(SCHEMA_DIR, name), "w", encoding="utf-8", newline="\n"
        ) as handle:
            handle.write(text)
        written.append(name)
    return written


def stale(schemas: dict[str, str]) -> list[str]:
    """Names whose checked-in file differs from freshly generated output."""
    return [name for name, text in schemas.items() if _read(name) != text]


def diff_for(name: str, text: str) -> str:
    current = _read(name) or ""
    return "\n".join(
        difflib.unified_diff(
            current.splitlines(), text.splitlines(),
            fromfile=f"schema/{name} (checked in)",
            tofile=f"schema/{name} (generated)",
            lineterm="",
            n=2,
        )
    )


def shipped_config_files() -> list[str]:
    """Every authored configuration XML in the tree, repo-relative."""
    import xml.etree.ElementTree as ET

    found = []
    for root in CONFIG_ROOTS:
        for dirpath, dirnames, filenames in os.walk(os.path.join(REPO_ROOT, root)):
            dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
            for name in sorted(filenames):
                if not name.endswith(".xml"):
                    continue
                path = os.path.join(dirpath, name)
                relative = os.path.relpath(path, REPO_ROOT).replace(os.sep, "/")
                try:
                    tag = ET.parse(path).getroot().tag
                except ET.ParseError as exc:
                    # A file too broken to PARSE used to be skipped here, which
                    # made "N shipped configuration files validate" true while a
                    # shipped file was unreadable: the count was of files that
                    # passed, not of files that exist, so a malformed one simply
                    # left the population. That is how
                    # example/scenarios/case_study/config/additional.xml sat for
                    # 40+ commits with an illegal `--` inside an XML comment,
                    # unparseable by ElementTree and by the simulator's own
                    # load_additional_config, while this check reported success.
                    #
                    # An authored .xml under a config root is claimed to be a
                    # configuration. If it cannot be parsed, that is the loudest
                    # possible defect, not a reason to look away.
                    raise SystemExit(
                        f"error: shipped configuration file {relative} is not "
                        f"well-formed XML: {exc}\n"
                        "Every .xml under a configuration root is configuration "
                        "input and must parse. Fix the file; do not exclude it."
                    ) from exc
                if tag in ROOT_TO_SCHEMA:
                    found.append(relative)
    return sorted(found)


def schema_for(path: str) -> str | None:
    import xml.etree.ElementTree as ET

    tag = ET.parse(os.path.join(REPO_ROOT, path)).getroot().tag
    return ROOT_TO_SCHEMA.get(tag)


def validate_all() -> list[str]:
    """Validate every shipped config. Returns a list of failure messages."""
    import xmlschema

    cache: dict[str, "xmlschema.XMLSchema"] = {}
    failures = []
    for relative in shipped_config_files():
        name = schema_for(relative)
        if name is None:
            continue
        if name not in cache:
            cache[name] = xmlschema.XMLSchema(os.path.join(SCHEMA_DIR, name))
        try:
            cache[name].validate(os.path.join(REPO_ROOT, relative))
        except Exception as exc:  # xmlschema raises several validation types
            failures.append(f"{relative} (schema/{name}):\n    {exc}")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="Write nothing; fail if a schema is stale or a config disagrees.",
    )
    args = parser.parse_args(argv)

    schemas = generate()

    if not args.check:
        written = write(schemas)
        for name in sorted(schemas):
            print(f"{'wrote  ' if name in written else 'current'} schema/{name}")
        return 0

    outdated = stale(schemas)
    if outdated:
        print("Schemas are stale with respect to the code they are generated from:")
        for name in outdated:
            print(f"\n{diff_for(name, schemas[name])}")
        print("\nRun: python tools/generate_xsd.py")
        return 1
    print(f"{len(schemas)} schemas are current.")

    try:
        import xmlschema  # noqa: F401
    except ModuleNotFoundError:
        print(
            "xmlschema is not installed, so shipped configs were NOT validated.\n"
            'Install it with: pip install -e ".[dev]"',
            file=sys.stderr,
        )
        return 1

    failures = validate_all()
    checked = len(shipped_config_files())
    if failures:
        print(f"\n{len(failures)} of {checked} shipped configs failed validation:")
        for message in failures:
            print(f"\n  {message}")
        return 1
    print(f"{checked} shipped configuration files validate against their schema.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
