#!/usr/bin/env python3
"""Mechanical conformance checker for LOFT-Edit's authored vocabulary.

Why this file exists
====================
The simulator has ``tools/check_conventions.py``: nine machine-enforced rules
wired into pytest, so a retired name cannot come back silently. The editor had
no equivalent. Its only automated guard was the description-staleness auditor
inside ``dev-tools/generate_schema.py``, which catches "a schema description
mentions vocabulary the simulator removed" -- but not "a dead tag is still
authored in a preset, still matched by a MapCSS rule, still written into an
example scenario". Those are the places drift actually survives, because
nothing regenerates them from the simulator.

The Java plugin (``plugin/src/main/java``) is in scope too, through its
string literals and its ``put("key", "yes")``-shaped tag writes: no Java
harness checks the plugin's vocabulary, so without this scan a retired tag key
reintroduced in a Java string literal would go unnoticed. Comments are blanked
first, so a comment may still explain a retirement.

This checker closes that gap. Its retired vocabulary is IMPORTED from the
simulator's own registries through ``loft_edit.contract``; there is no
second hand-maintained list here, because a hand-maintained copy is exactly the
drift this project keeps paying for. When the simulator retires a tag, this
checker starts failing on every editor file that still authors or matches it.

Every exception below is recorded IN this file with a written reason, keyed by
the file (and where possible the term) it applies to. An exception with no
recorded justification is a bug in this checker.

Run standalone::

    python dev-tools/check_conventions.py            # human-readable report
    python dev-tools/check_conventions.py --quiet     # violations only

Exit code is 0 with no violations, 1 otherwise.
``tests/test_conventions.py`` runs the same entry point inside the
normal test suite, and proves each detector actually fires.
"""

from __future__ import annotations

import argparse
import ast
import glob
import os
import re
import sys
from dataclasses import dataclass

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from loft_edit.contract import (  # noqa: E402
    LEGACY_GEOMETRY_TAGS,
    LEGACY_NODE_TYPE_ALIASES,
    LEGACY_OBJECT_ID_TAG,
    LEGACY_ROUTE_RELATION_TYPE,
    LEGACY_STATIC_TAG_ALIASES,
    RETIRED_NETWORK_TAGS_BY_KIND,
    ROUTE_RELATION_TYPE,
)
from loft_edit.vocabulary import CNS_SUFFIX_RENAMED_KEYS  # noqa: E402


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    rule: str
    message: str

    def __str__(self) -> str:
        return f"{_relative(self.path)}:{self.line}: [{self.rule}] {self.message}"


def _relative(path: str) -> str:
    """Repository-relative POSIX path, or the path itself when it is outside.

    On Windows ``relpath`` raises for a path on another drive, which a test's
    temporary directory routinely is. A file outside the repository matches no
    recorded exception anyway, so returning it unchanged is the right answer.
    """
    try:
        return os.path.relpath(path, REPO_ROOT).replace("\\", "/")
    except ValueError:
        return path.replace("\\", "/")


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read()


# ---------------------------------------------------------------------------
# The retired vocabulary, imported from the simulator
# ---------------------------------------------------------------------------
#
# Nothing in this section is typed out by hand. Each name comes from a registry
# the simulator itself maintains in order to warn about, migrate, or reject the
# old spelling:
#
#   RETIRED_NETWORK_TAGS_BY_KIND  tags the loader ignores with one warning
#   LEGACY_STATIC_TAG_ALIASES     one-time spelling migrations (old -> new)
#   LEGACY_GEOMETRY_TAGS          geometry flags the loader rejects
#   LEGACY_NODE_TYPE_ALIASES      retired node_type VALUES
#   LEGACY_OBJECT_ID_TAG          the retired shared-identity tag

#: Retired tags that are retired for one element kind only.
RETIRED_TAGS_BY_KIND = {
    kind: frozenset(tags) for kind, tags in RETIRED_NETWORK_TAGS_BY_KIND.items()
}

#: Retired tags that are retired on every element kind.
KIND_AGNOSTIC_RETIRED_TAGS = frozenset(
    set(LEGACY_STATIC_TAG_ALIASES)
    | set(LEGACY_GEOMETRY_TAGS)
    | {LEGACY_OBJECT_ID_TAG}
)

#: Retired ``node_type`` VALUES. These are values, never keys, and several of
#: them ("merge", "diverge") are ordinary English and ordinary method
#: names, so they are only ever matched where a node_type value can appear.
RETIRED_NODE_TYPE_VALUES = frozenset(LEGACY_NODE_TYPE_ALIASES)

#: Retired relation ``type`` VALUES, mapped to the canonical spelling.
#:
#: Why this class needed its own entry, and why nothing caught it: every rule
#: above -- and the simulator's own RULE-3, which this checker was modelled on
#: -- can only see a retired KEY. This gate KEPT its key (``type``, which is
#: upstream OSM relation grammar and is never going away) and changed only its
#: VALUE, so it was invisible to all of them. Six route relations went on
#: carrying ``type=route`` after the simulator started REJECTING it, and the
#: first symptom was a failing end-to-end run.
#:
#: Like RETIRED_NODE_TYPE_VALUES this is matched only where a relation ``type``
#: value can appear, because "route" is also an ordinary English word and a
#: live flow attribute name.
RETIRED_RELATION_TYPE_VALUES = {LEGACY_ROUTE_RELATION_TYPE: ROUTE_RELATION_TYPE}

#: The editor's own retired tag-stamping vocabulary: flow attributes used to be
#: stamped onto route relations as ``demand:<attribute>`` tags. Flow attributes
#: live in ``config/demand_config.xml`` and nowhere else now, so the whole
#: prefix is dead. This one is the editor's, not the simulator's -- the
#: simulator never saw these tags, it only ever ignored them.
RETIRED_TAG_PREFIXES = ("demand:",)

# The three tags retired outright in the batch that motivated this checker.
# They are NOT listed here as literals to check: they are asserted to still be
# present in the simulator's registry, so that this checker cannot keep
# claiming to cover them after the registry stops naming them.
_OUTRIGHT_RETIREMENTS = frozenset({"direction", "priority_corridor", "corridor_type"})
_missing_outright = _OUTRIGHT_RETIREMENTS - RETIRED_TAGS_BY_KIND.get("way", frozenset())
if _missing_outright:  # pragma: no cover - registry drift guard
    raise SystemExit(
        "error: dev-tools/check_conventions.py expects the simulator's "
        "RETIRED_NETWORK_TAGS_BY_KIND['way'] to still name the tags retired "
        f"outright, but these are missing: {sorted(_missing_outright)}.\n"
        "Either the simulator un-retired them (in which case delete them from "
        "_OUTRIGHT_RETIREMENTS here) or the registry moved (in which case point "
        "this checker at the new one). Do not add a local literal list."
    )


#: Every retired tag name, ignoring which element kind it was retired for.
#: Used for file formats that do not say which kind a key belongs to
#: (Python strings, JSON, presets, config XML).
_ALL_RETIRED_TAGS = frozenset(
    set(KIND_AGNOSTIC_RETIRED_TAGS).union(
        *[set(tags) for tags in RETIRED_TAGS_BY_KIND.values()]
    )
)

#: Retired names deliberately EXCLUDED from the kind-blind textual scan,
#: because outside an element they are ambiguous. Each is still enforced
#: structurally wherever the element kind is known (``.osm`` elements and
#: MapCSS selectors both carry it).
_TEXT_SCAN_EXCLUSIONS = {
    "name": (
        "retired as a RELATION tag only. It is also OSM's universal label key "
        "and an ordinary English word, so a kind-blind scan for it would flag "
        "every variable and dict key in the repository. Enforced "
        "structurally on relation elements and relation MapCSS selectors."
    ),
    "service_class": (
        "retired as a WAY tag only. It is LIVE as a demand-flow attribute -- "
        "the simulator's preflight scheduler and DCB both read flow "
        "service_class, and the simulator's own checker records the same "
        "way-tag/flow-field split. Enforced structurally on way elements and "
        "way MapCSS selectors."
    ),
    "direction": (
        "retired as a WAY tag only. As a bare word it is also ordinary prose "
        "and an upstream plotting/UI argument name, so a kind-blind scan would "
        "flag comments about the corridor drawing direction. Enforced "
        "structurally on way elements and way MapCSS selectors."
    ),
}

_TEXT_SCAN_RETIRED_TAGS = frozenset(_ALL_RETIRED_TAGS) - set(_TEXT_SCAN_EXCLUSIONS)


# ---------------------------------------------------------------------------
# Format rules: implicit SI units, CNS abbreviations, canonical booleans
# ---------------------------------------------------------------------------
#
# These are RULE DEFINITIONS, not registries -- the spelling of "seconds" does
# not drift the way a tag vocabulary does -- so they are stated here rather
# than imported. ``tests/test_conventions.py`` cross-checks them against
# the simulator's own checker whenever a LOFT-Sim checkout is available, so the
# two repositories cannot quietly disagree about what a unit suffix is.

#: SI unit suffixes. SI base units are implicit everywhere; a name spells out a
#: unit ONLY when the quantity is not in an SI base unit, and then it is spelled
#: out in full (``arrival_rate_per_hour``, not ``arrival_rate_hz``).
_SI_SUFFIXES = frozenset({
    "s", "m", "mps", "mps2", "deg", "rad", "radps", "j", "kg", "hz", "w",
    "db", "dbm", "bits", "symbols", "kgm2", "mj",
})

#: The same units spelled out. Spelling out is the required form for NON-SI
#: units, so spelling out an SI BASE unit is also a violation -- otherwise the
#: rule would be trivially evadable by writing ``_seconds`` for ``_s``.
_SI_WORDS = frozenset({
    "second", "seconds", "meter", "meters", "metre", "metres",
    "radian", "radians", "joule", "joules", "kilogram", "kilograms",
    "watt", "watts", "hertz", "degree", "degrees",
})

_TRAILING_DIGITS = re.compile(r"^\d+")

#: Authored keys that carry a unit-looking suffix for a recorded reason.
_UNIT_WHITELIST = {
    # OSM's own upstream key for a linear dimension, used by the background
    # extract and by JOSM itself. Not our vocabulary.
    "width": "upstream OSM key, not an editor-authored quantity",
}


def _unit_suffix_violation(name: str) -> str | None:
    """Return the offending unit token in *name*, or None."""
    if name in _UNIT_WHITELIST or "_" not in name:
        return None
    tail = name.rsplit("_", 1)[1]
    stripped = _TRAILING_DIGITS.sub("", tail)
    if stripped and stripped in _SI_SUFFIXES:
        return tail
    if tail in _SI_WORDS:
        return tail
    return None


#: CNS dimensions abbreviate everywhere: comm / nav / surv. Prose in comments,
#: docstrings and UI labels may use the full English word; that is what prose
#: is for.
_CNS_RE = re.compile(r"(?i)(communication|navigation|surveillance)")
_CNS_SHORT = {"communication": "comm", "navigation": "nav", "surveillance": "surv"}

#: The one recorded yes/no exception. ``airspace=yes`` is OSM's presence-marker
#: idiom, not a LOFT boolean attribute: it is stamped on the smoothing PREVIEW
#: layer (``loft_edit/geometry.py``) and read as a legacy "the author
#: meant this to be airspace" marker. It carries no value the simulator reads,
#: and it never reaches the simulator's tag vocabulary at all.
_CANONICAL_BOOL_EXCEPTIONS = {
    ("airspace", "yes"): (
        "OSM presence-marker idiom on the smoothing preview layer and as a "
        "legacy authoring-intent marker; never part of the simulator's "
        "vocabulary"
    ),
}
_YES_NO = frozenset({"yes", "no"})


# ---------------------------------------------------------------------------
# Recorded exceptions
# ---------------------------------------------------------------------------

#: Whole files exempt from the retired-vocabulary rule, each with its reason.
_RETIRED_VOCAB_FILE_EXCEPTIONS = {
    "dev-tools/check_conventions.py":
        "this checker; naming the retired vocabulary is its entire job",
    "src/loft_edit/validation/tag_level.py":
        "the retired-tag validator. Checks LOFT-V-H35/H36/H39 and friends exist "
        "in order to REJECT these tags, so they must name every one of them",
    "src/loft_edit/vocabulary.py":
        "holds the editor's own retirement registries (RETIRED_NETWORK_TAGS, "
        "NETWORK_RENAMED_KEYS, CNS_*_RENAMES, DEMAND_RENAMED_KEYS); the "
        "description prose beside them names what each one replaced",
    "tests/fixtures/broken_airspace_network.osm":
        "deliberately invalid fixture; it carries retired tags so the "
        "validator can be proven to reject them",
}

#: (file, term) pairs exempt from a rule, each with its reason. Narrower than a
#: whole-file waiver: only the named term is excused in the named file.
_TERM_EXCEPTIONS = {
    # The MapCSS validator's deliberate retired-tag warnings. Naming the dead
    # tag is how the user is told to stop authoring it.
    ("josm/validator/loft_airspace.validator.mapcss", "surveillance"):
        "the validator's deliberate warning about the retired "
        "surveillance_model key and the dead surveillance_level tag",
    # The three preset ITEM LABELS - "Communication Site", "Navigation Site",
    # "Surveillance Site" - are human-readable UI text, which the CNS rule
    # explicitly allows to use the full word. They are string literals in the
    # generator because the preset is generated, so the rule cannot tell them
    # from an identifier without this record.
    ("dev-tools/generate_schema.py", "communication"):
        "the human label of the Communication Site preset item; UI labels may "
        "use the full word",
    ("dev-tools/generate_schema.py", "navigation"):
        "the human label of the Navigation Site preset item",
    ("dev-tools/generate_schema.py", "surveillance"):
        "the human label of the Surveillance Site preset item",
    # The plugin spells the CNS dimensions out in two places, neither of which
    # is a key or an identifier it authors: the site-type schema accepts the
    # retired long spellings as INPUT and rewrites them (the surveillance_model
    # key, the legacy support_dimension values), and the dialogs show the
    # human labels "Communication Site" / "Navigation Site" /
    # "Surveillance Site".
    ("plugin/src/main/java/org/loftsim/edit/schema/CnsSiteTagSchema.java", "communication"):
        "reads the retired long CNS spellings as input when normalising a "
        "pre-migration site, and returns the human label \"Communication Site\"",
    ("plugin/src/main/java/org/loftsim/edit/schema/CnsSiteTagSchema.java", "navigation"):
        "same legacy reader and the \"Navigation Site\" human label",
    ("plugin/src/main/java/org/loftsim/edit/schema/CnsSiteTagSchema.java", "surveillance"):
        "same legacy reader, the \"Surveillance Site\" human label, and the "
        "normaliser that accepts the retired surveillance_model key once and "
        "rewrites it to surv_model",
    ("plugin/src/main/java/org/loftsim/edit/menu/RoutePopup.java", "communication"):
        "the context menu offers the CNS preset items by their human item name "
        "(\"Communication Site\", the preset's own UI label); UI labels may use "
        "the full word",
    ("plugin/src/main/java/org/loftsim/edit/menu/RoutePopup.java", "navigation"):
        "the \"Navigation Site\" preset item name in the context menu",
    ("plugin/src/main/java/org/loftsim/edit/menu/RoutePopup.java", "surveillance"):
        "the \"Surveillance Site\" preset item name in the context menu",
}

# The JOSM validator warns about every retired unit-suffixed CNS site key so an
# author who still has one is told the canonical spelling. Naming them is the
# point of that rule, so each is excused THERE and nowhere else. The list is
# ``generate_schema.CNS_SUFFIX_RENAMED_KEYS`` -- the editor's own migration
# registry -- not a copy of it.
_VALIDATOR_MAPCSS = "josm/validator/loft_airspace.validator.mapcss"
_validator_path = os.path.join(REPO_ROOT, _VALIDATOR_MAPCSS)
_validator_text = _read(_validator_path) if os.path.isfile(_validator_path) else ""
for _retired_cns_key in CNS_SUFFIX_RENAMED_KEYS:
    # Only the keys the validator actually names are excused, so the exception
    # table cannot accumulate waivers for rules that no longer exist.
    if f"[{_retired_cns_key}]" not in _validator_text:
        continue
    _TERM_EXCEPTIONS.setdefault(
        (_VALIDATOR_MAPCSS, _retired_cns_key),
        "the validator's deliberate retired-unit-suffixed-CNS-key warning "
        "(generate_schema.CNS_SUFFIX_RENAMED_KEYS)",
    )

#: Retired ``key=value`` pairs excused in ONE file, keyed by
#: ``(relative path, "key=value")``. Separate from ``_TERM_EXCEPTIONS`` because
#: a value waiver must not silently excuse the key everywhere it appears.
_VALUE_EXCEPTIONS: dict[tuple[str, str], str] = {}

# The JOSM validator warns about the retired route gate, so an author holding a
# pre-rename network is told in JOSM rather than by a load failure. Matching the
# dead value is the POINT of that rule, so it is excused there and nowhere else,
# and only while the rule is actually present.
if f"[type={LEGACY_ROUTE_RELATION_TYPE}]" in _validator_text:
    _VALUE_EXCEPTIONS[(_VALIDATOR_MAPCSS, f"type={LEGACY_ROUTE_RELATION_TYPE}")] = (
        "the validator's deliberate retired-route-gate error "
        "(loft_edit.contract.LEGACY_ROUTE_RELATION_TYPE)"
    )

#: JSON object keys whose CONTENTS are, by name, the retired vocabulary. These
#: mirror ``generate_schema._OBITUARY_BLOCKS``: a block whose whole job is to
#: list dead spellings is not authoring them.
_JSON_OBITUARY_KEYS = frozenset({
    "removed_keys", "unmapped_tags", "renamed_keys", "legacy_tag_aliases",
    "network_renamed_keys", "retired_keys", "renamed_node_types", "legacy",
    "retired_network_tags", "retired_site_keys",
    # The schema's mirror of the simulator's own retirement registry, emitted so
    # the plugin can tell an author which tags are dead. Listing them IS its job.
    "simulator_retired_tags_by_kind",
})

#: Python assignment targets whose CONTENTS are, by name, the retired
#: vocabulary (a migration map, an alias table, a removed-key error table).
_RETIRED_CONTAINER_NAME = re.compile(
    r"(RETIRED|REMOVED|LEGACY|DEPRECATED|RENAMED|ALIAS|HISTORIC|MIGRAT)"
)

#: Upstream OpenStreetMap background extracts. Their tags
#: (``man_made=surveillance``, ``tower:type=communication``, ...) are authored
#: by the OSM community, not by us, and must not be rewritten.
_UPSTREAM_OSM_BASENAMES = frozenset({
    "ann_arbor_north_campus.osm", "background_mit_cambridge.osm",
})


def _file_excused(path: str) -> bool:
    return _relative(path) in _RETIRED_VOCAB_FILE_EXCEPTIONS


def _term_excused(path: str, term: str) -> bool:
    return (_relative(path), term) in _TERM_EXCEPTIONS


def _value_excused(path: str, key: str, value: str) -> bool:
    return (_relative(path), f"{key}={value}") in _VALUE_EXCEPTIONS


# ---------------------------------------------------------------------------
# Scoped file enumeration
# ---------------------------------------------------------------------------

def _sorted_glob(*patterns: str) -> list[str]:
    found: set[str] = set()
    for pattern in patterns:
        for path in glob.glob(os.path.join(REPO_ROOT, pattern), recursive=True):
            if os.path.isfile(path):
                found.add(os.path.abspath(path))
    return sorted(found)


def preset_files() -> list[str]:
    return _sorted_glob("josm/presets/*.xml")


def mapcss_files() -> list[str]:
    return _sorted_glob("josm/styles/*.mapcss", "josm/validator/*.mapcss")


def python_files() -> list[str]:
    return _sorted_glob("src/loft_edit/**/*.py", "dev-tools/*.py")


def java_files() -> list[str]:
    """The JOSM plugin's production sources (the harnesses are not authored
    vocabulary: they carry defects on purpose to prove the plugin rejects
    them)."""
    return _sorted_glob("plugin/src/main/java/**/*.java")


def schema_files() -> list[str]:
    return _sorted_glob("src/loft_edit/resources/schema/*.json")


def osm_files() -> list[str]:
    """Editor-authored networks: the shipped examples and the test fixtures.

    Upstream background extracts are excluded; their tags are the OSM
    community's vocabulary.
    """
    return [
        path
        for path in _sorted_glob("examples/*/network/*.osm", "tests/fixtures/*.osm")
        if os.path.basename(path) not in _UPSTREAM_OSM_BASENAMES
    ]


def config_xml_files() -> list[str]:
    return _sorted_glob("examples/*/config/*.xml")


# ---------------------------------------------------------------------------
# Token extraction
# ---------------------------------------------------------------------------

_OSM_ELEMENT_RE = re.compile(r"<\s*(node|way|relation)\b")
_OSM_TAG_RE = re.compile(r"""<tag\s+k=(['"])(.*?)\1\s+v=(['"])(.*?)\3""")
_XML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_LINE_COMMENT_RE = re.compile(r"//[^\n]*")
_STRING_LITERAL_RE = re.compile(r'"([^"\\\n]*)"')
_XML_ATTR_RE = re.compile(r"""([A-Za-z_][\w.:-]*)\s*=\s*['"]""")


def _blank_comments(text: str, *pattern: re.Pattern[str]) -> str:
    """Replace comment spans with blanks, preserving every line number."""
    def _blank(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    for regex in pattern:
        text = regex.sub(_blank, text)
    return text


def java_literals(path: str):
    """Yield ``(line, literal)`` for every Java string literal outside comments."""
    text = _blank_comments(_read(path), _BLOCK_COMMENT_RE, _LINE_COMMENT_RE)
    for lineno, line in enumerate(text.split("\n"), 1):
        for match in _STRING_LITERAL_RE.finditer(line):
            yield lineno, match.group(1)


_JAVA_TAG_WRITE_RE = re.compile(
    r"""["'](?P<key>[A-Za-z_][\w:.]*)["']\s*,\s*"(?P<value>yes|no)\""""
)


def java_tag_writes(path: str):
    """Yield ``(line, key, value)`` for Java ``put("k", "yes")``-shaped writes."""
    text = _blank_comments(_read(path), _BLOCK_COMMENT_RE, _LINE_COMMENT_RE)
    for lineno, line in enumerate(text.split("\n"), 1):
        for match in _JAVA_TAG_WRITE_RE.finditer(line):
            yield lineno, match.group("key"), match.group("value")


def osm_tags(path: str):
    """Yield ``(line, element_kind, key, value)`` for one authored network."""
    kind = ""
    text = _blank_comments(_read(path), _XML_COMMENT_RE)
    for lineno, line in enumerate(text.split("\n"), 1):
        element = _OSM_ELEMENT_RE.search(line)
        if element:
            kind = element.group(1)
        for match in _OSM_TAG_RE.finditer(line):
            yield lineno, kind, match.group(2), match.group(4)


_MAPCSS_SELECTOR_RE = re.compile(
    r"\b(node|way|relation|area|\*)((?:\s*\[[^\]]*\])+)"
)
_MAPCSS_CONDITION_RE = re.compile(
    r"""\[\s*!?\s*(?:(['"])(?P<quoted>[^'"]+)\1|(?P<bare>[A-Za-z_][\w:.]*))"""
    r"""(?:\s*(?:=|!=|=~|!~|<|>)\s*(?:(['"])(?P<qval>[^'"]*)\4|(?P<val>[^\]\s]*)))?"""
)
_MAPCSS_TAG_CALL_RE = re.compile(r"""tag\(\s*(['"])([^'"]+)\1\s*\)""")


def mapcss_conditions(path: str):
    """Yield ``(line, element_kind, key, value)`` for every MapCSS selector.

    MapCSS selectors carry the element kind, so a retired-for-ways-only tag can
    be judged exactly. ``tag("k")`` references yield an empty kind.
    """
    text = _blank_comments(_read(path), _BLOCK_COMMENT_RE)
    for lineno, line in enumerate(text.split("\n"), 1):
        for selector in _MAPCSS_SELECTOR_RE.finditer(line):
            kind = selector.group(1)
            for condition in _MAPCSS_CONDITION_RE.finditer(selector.group(2)):
                key = condition.group("quoted") or condition.group("bare") or ""
                value = condition.group("qval")
                if value is None:
                    value = condition.group("val") or ""
                yield lineno, ("" if kind == "*" else kind), key, value
        for call in _MAPCSS_TAG_CALL_RE.finditer(line):
            yield lineno, "", call.group(2), ""


_PRESET_KEY_RE = re.compile(r"""\bkey\s*=\s*(['"])(?P<key>[^'"]*)\1""")
_PRESET_VALUE_RE = re.compile(r"""\bvalue\s*=\s*(['"])(?P<value>[^'"]*)\1""")


def preset_keys(path: str):
    """Yield ``(line, key, value)`` for every preset field declaration."""
    text = _blank_comments(_read(path), _XML_COMMENT_RE)
    for lineno, line in enumerate(text.split("\n"), 1):
        key_match = _PRESET_KEY_RE.search(line)
        if not key_match:
            continue
        value_match = _PRESET_VALUE_RE.search(line)
        yield (
            lineno,
            key_match.group("key"),
            value_match.group("value") if value_match else "",
        )


def _retired_container_lines(tree: ast.AST) -> set[int]:
    spans: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        names = [t.id for t in targets if isinstance(t, ast.Name)]
        if not any(_RETIRED_CONTAINER_NAME.search(name) for name in names):
            continue
        start = node.lineno
        spans.update(range(start, (getattr(node, "end_lineno", start) or start) + 1))
    return spans


def python_strings(path: str):
    """Yield ``(line, literal)`` for authored Python string constants.

    Docstrings and retired-vocabulary containers are skipped: prose may explain
    that a tag was retired, and a migration map exists in order to name it.
    Comments never reach the AST at all.
    """
    source = _read(path)
    try:
        tree = ast.parse(source, path)
    except SyntaxError:  # pragma: no cover - a broken tool fails elsewhere
        return
    skip_lines = _retired_container_lines(tree)
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr):
                value = body[0].value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    docstrings.add(id(value))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        if id(node) in docstrings or node.lineno in skip_lines:
            continue
        yield node.lineno, node.value


def python_tag_writes(path: str):
    """Yield ``(line, key, value)`` for every ``_tag``/``set_tag`` write.

    Only WRITES are inspected. A lenient reader that also accepts ``yes`` on
    input (``{"true", "yes", "1", "on"}``) is tolerance for hand-authored data,
    not the editor authoring a non-canonical boolean.
    """
    source = _read(path)
    try:
        tree = ast.parse(source, path)
    except SyntaxError:  # pragma: no cover
        return
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
        if name not in {"_tag", "set_tag", "_set_tag", "add_tag"}:
            continue
        constants = [
            arg.value for arg in node.args
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
        ]
        if len(constants) >= 2:
            yield node.lineno, constants[0], constants[1]


def xml_attribute_names(path: str):
    """Yield ``(line, attribute)`` for one authored XML document."""
    text = _blank_comments(_read(path), _XML_COMMENT_RE)
    for lineno, line in enumerate(text.split("\n"), 1):
        for match in _XML_ATTR_RE.finditer(line):
            yield lineno, match.group(1)


_JSON_KEY_RE = re.compile(r'"((?:[^"\\]|\\.)*)"\s*:')
_JSON_STRING_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')


def json_tokens(path: str):
    """Yield ``(line, token)`` for every non-obituary key/value in a JSON file.

    A line scanner rather than ``json.loads`` because a decoded document has no
    line numbers, and a finding without a line number is a finding nobody acts
    on. Obituary blocks are suppressed by brace depth: a table whose whole job
    is to list dead spellings is not authoring them.
    """
    depth = 0
    suppress_depth: int | None = None
    for lineno, line in enumerate(_read(path).split("\n"), 1):
        opened = line.count("{") + line.count("[")
        closed = line.count("}") + line.count("]")
        key = _JSON_KEY_RE.search(line)
        if suppress_depth is None and key and key.group(1) in _JSON_OBITUARY_KEYS:
            suppress_depth = depth
        elif suppress_depth is None:
            for match in _JSON_STRING_RE.finditer(line):
                yield lineno, match.group(1)
        depth += opened - closed
        if suppress_depth is not None and depth <= suppress_depth:
            suppress_depth = None


# ---------------------------------------------------------------------------
# RULE retired-vocab
# ---------------------------------------------------------------------------

def _retired_reason(key: str) -> str:
    if key in LEGACY_STATIC_TAG_ALIASES:
        return f"renamed to {LEGACY_STATIC_TAG_ALIASES[key]!r}"
    if key in LEGACY_GEOMETRY_TAGS:
        return "retired geometry flag; the loader rejects it"
    if key == LEGACY_OBJECT_ID_TAG:
        return "retired shared-identity tag; use node_id / corridor_id / route_id"
    return "retired network tag; the simulator ignores it with a warning"


def _check_retired_relation_type(
    violations: list[Violation],
    path: str,
    line: int,
    key: str,
    value: str,
    *,
    scope: str,
) -> None:
    """Record a violation when a relation ``type`` carries a retired VALUE.

    Keyed on the ``type`` key, so the ordinary English word "route" and the
    live ``route`` flow attribute are never matched.
    """
    if key != "type" or value not in RETIRED_RELATION_TYPE_VALUES:
        return
    if _value_excused(path, key, value):
        return
    violations.append(Violation(
        path, line, "RETIRED-VOCAB",
        f"{scope} {value!r} is retired; the simulator REJECTS "
        f"'type={value}' (a public OSM transport-route type) -- author "
        f"'type={RETIRED_RELATION_TYPE_VALUES[value]}'",
    ))


def _retired_prefix(key: str) -> str | None:
    for prefix in RETIRED_TAG_PREFIXES:
        if key.startswith(prefix):
            return prefix
    return None


def _check_retired_key(
    violations: list[Violation],
    path: str,
    line: int,
    key: str,
    *,
    kind: str,
    scope: str,
) -> None:
    """Record a violation when *key* is retired for *kind*.

    An empty *kind* means the format does not say which element the key belongs
    to, and the kind-blind vocabulary (minus the recorded exclusions) applies.
    """
    if not key or _term_excused(path, key):
        return
    prefix = _retired_prefix(key)
    if prefix:
        violations.append(Violation(
            path, line, "RETIRED-VOCAB",
            f"{scope} {key!r} uses the retired {prefix}* tag-stamping prefix; "
            "flow attributes live in config/demand_config.xml only",
        ))
        return
    if kind:
        retired = set(RETIRED_TAGS_BY_KIND.get(kind, ())) | set(KIND_AGNOSTIC_RETIRED_TAGS)
        where = f"on a {kind}"
    else:
        retired = _TEXT_SCAN_RETIRED_TAGS
        where = ""
    if key not in retired:
        return
    detail = f" {where}" if where else ""
    violations.append(Violation(
        path, line, "RETIRED-VOCAB",
        f"{scope} {key!r} is retired{detail} ({_retired_reason(key)})",
    ))


def check_retired_vocabulary(violations: list[Violation]) -> None:
    for path in osm_files():
        if _file_excused(path):
            continue
        for line, kind, key, value in osm_tags(path):
            _check_retired_key(violations, path, line, key,
                               kind=kind, scope="authored OSM tag")
            if key == "node_type" and value in RETIRED_NODE_TYPE_VALUES:
                violations.append(Violation(
                    path, line, "RETIRED-VOCAB",
                    f"authored node_type {value!r} is a retired alias; the "
                    f"canonical value is {LEGACY_NODE_TYPE_ALIASES[value]!r}",
                ))
            _check_retired_relation_type(
                violations, path, line, key, value,
                scope="authored relation type",
            )

    for path in mapcss_files():
        if _file_excused(path):
            continue
        for line, kind, key, value in mapcss_conditions(path):
            _check_retired_key(violations, path, line, key,
                               kind=kind, scope="MapCSS selector key")
            if key == "node_type" and value in RETIRED_NODE_TYPE_VALUES:
                violations.append(Violation(
                    path, line, "RETIRED-VOCAB",
                    f"MapCSS matches the retired node_type alias {value!r}",
                ))
            _check_retired_relation_type(
                violations, path, line, key, value,
                scope="MapCSS selector matching relation type",
            )

    for path in preset_files():
        if _file_excused(path):
            continue
        for line, key, value in preset_keys(path):
            _check_retired_key(violations, path, line, key,
                               kind="", scope="preset field key")
            if key == "node_type" and value in RETIRED_NODE_TYPE_VALUES:
                violations.append(Violation(
                    path, line, "RETIRED-VOCAB",
                    f"preset authors the retired node_type alias {value!r}",
                ))
            _check_retired_relation_type(
                violations, path, line, key, value,
                scope="preset authoring relation type",
            )

    for path in java_files():
        if _file_excused(path):
            continue
        for line, literal in java_literals(path):
            _check_retired_key(violations, path, line, literal,
                               kind="", scope="Java string literal")

    for path in python_files():
        if _file_excused(path):
            continue
        for line, literal in python_strings(path):
            _check_retired_key(violations, path, line, literal,
                               kind="", scope="Python string literal")

    for path in schema_files():
        if _file_excused(path):
            continue
        for line, token in json_tokens(path):
            _check_retired_key(violations, path, line, token,
                               kind="", scope="schema token")

    for path in config_xml_files():
        if _file_excused(path):
            continue
        for line, attribute in xml_attribute_names(path):
            _check_retired_key(violations, path, line, attribute,
                               kind="", scope="config XML attribute")


# ---------------------------------------------------------------------------
# RULE implicit-si
# ---------------------------------------------------------------------------

def _authored_keys():
    """Yield ``(path, line, key, scope)`` for every key the editor authors."""
    for path in osm_files():
        for line, _kind, key, _value in osm_tags(path):
            yield path, line, key, "authored OSM tag"
    for path in mapcss_files():
        for line, _kind, key, _value in mapcss_conditions(path):
            yield path, line, key, "MapCSS selector key"
    for path in preset_files():
        for line, key, _value in preset_keys(path):
            yield path, line, key, "preset field key"
    for path in config_xml_files():
        for line, attribute in xml_attribute_names(path):
            yield path, line, attribute, "config XML attribute"


def check_implicit_si_units(violations: list[Violation]) -> None:
    for path, line, key, scope in _authored_keys():
        if _file_excused(path) or _term_excused(path, key):
            continue
        offender = _unit_suffix_violation(key)
        if offender:
            violations.append(Violation(
                path, line, "IMPLICIT-SI",
                f"{scope} {key!r} carries the unit suffix '_{offender}'; SI "
                "base units are implicit -- drop it, or spell a non-SI unit "
                "out in full (arrival_rate_per_hour, density_per_km)",
            ))


# ---------------------------------------------------------------------------
# RULE cns-abbrev
# ---------------------------------------------------------------------------

def _cns_violation(name: str) -> str | None:
    match = _CNS_RE.search(name)
    return match.group(1).lower() if match else None


def check_cns_abbreviations(violations: list[Violation]) -> None:
    def record(path: str, line: int, name: str, scope: str) -> None:
        word = _cns_violation(name)
        if word is None or _term_excused(path, word) or _file_excused(path):
            return
        violations.append(Violation(
            path, line, "CNS-ABBREV",
            f"{scope} {name!r} spells out {word!r}; use "
            f"{_CNS_SHORT[word]!r} (prose in comments, docstrings and UI "
            "labels may use the full word)",
        ))

    for path, line, key, scope in _authored_keys():
        record(path, line, key, scope)
    for path in osm_files():
        for line, _kind, _key, value in osm_tags(path):
            record(path, line, value, "authored OSM tag value")
    for path in mapcss_files():
        for line, _kind, _key, value in mapcss_conditions(path):
            record(path, line, value, "MapCSS selector value")
    for path in preset_files():
        for line, _key, value in preset_keys(path):
            record(path, line, value, "preset field value")
    for path in java_files():
        for line, literal in java_literals(path):
            record(path, line, literal, "Java string literal")
    for path in python_files():
        for line, literal in python_strings(path):
            record(path, line, literal, "Python string literal")


# ---------------------------------------------------------------------------
# RULE canonical-bool
# ---------------------------------------------------------------------------

def check_canonical_booleans(violations: list[Violation]) -> None:
    def record(path: str, line: int, key: str, value: str, scope: str) -> None:
        if value.lower() not in _YES_NO:
            return
        if (key, value.lower()) in _CANONICAL_BOOL_EXCEPTIONS:
            return
        canonical = "true" if value.lower() == "yes" else "false"
        violations.append(Violation(
            path, line, "CANONICAL-BOOL",
            f"{scope} {key}={value} uses an OSM yes/no boolean; LOFT booleans "
            f"are true/false (write {key}={canonical})",
        ))

    for path in osm_files():
        if _file_excused(path):
            continue
        for line, _kind, key, value in osm_tags(path):
            record(path, line, key, value, "authored OSM tag")
    for path in mapcss_files():
        for line, _kind, key, value in mapcss_conditions(path):
            record(path, line, key, value, "MapCSS selector")
    for path in preset_files():
        for line, key, value in preset_keys(path):
            record(path, line, key, value, "preset field")
    for path in python_files():
        for line, key, value in python_tag_writes(path):
            record(path, line, key, value, "Python tag write")
    for path in java_files():
        for line, key, value in java_tag_writes(path):
            record(path, line, key, value, "Java tag write")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

CHECKS = (
    ("RETIRED-VOCAB  retired network vocabulary is never authored or matched",
     check_retired_vocabulary),
    ("IMPLICIT-SI    authored keys carry no SI unit suffix",
     check_implicit_si_units),
    ("CNS-ABBREV     CNS dimensions abbreviate (comm / nav / surv)",
     check_cns_abbreviations),
    ("CANONICAL-BOOL booleans are true/false, never yes/no",
     check_canonical_booleans),
)


def run_checks() -> list[Violation]:
    violations: list[Violation] = []
    for _label, check in CHECKS:
        check(violations)
    unique = {(v.path, v.line, v.rule, v.message): v for v in violations}
    return sorted(unique.values(), key=lambda v: (v.rule, v.path, v.line))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quiet", action="store_true",
                        help="print violations only")
    args = parser.parse_args(argv)

    violations = run_checks()
    if not args.quiet:
        for label, _check in CHECKS:
            rule = label.split()[0]
            count = sum(1 for v in violations if v.rule == rule)
            status = "PASS" if count == 0 else f"FAIL ({count})"
            print(f"{status:12s} {label}")
        print()
    for violation in violations:
        print(violation)
    if violations:
        print(f"\n{len(violations)} editor convention violation(s).")
        return 1
    if not args.quiet:
        print("No editor convention violations.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
