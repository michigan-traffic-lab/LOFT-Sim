#!/usr/bin/env python3
"""Mechanical conformance checker for LOFT-Sim's naming and format conventions.

Why this file exists
====================
A long series of review rounds settled a set of vocabulary and format rules
(see ``E:\\Project\\loft-sim_config_audit_decisions.md``,
``loft-sim_network_schema_decision.md``, ``loft-sim_release_note.md`` and the
editor handover documents). Those rules were previously enforced only by
prose claims in commit messages and review replies -- which is to say, not
enforced at all. This checker turns every one of them into a test that fails
loudly on regression.

Every rule below records, in this file, *what* it enforces, *where the
decision came from*, and *why each exception exists*. An exception with no
recorded justification is a bug in this checker.

Run standalone::

    python tools/check_conventions.py            # human-readable report
    python tools/check_conventions.py --quiet    # violations only

Exit code is 0 with no violations, 1 otherwise. ``tests/test_conventions.py``
runs the same entry point inside the normal test suite.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    rule: str
    message: str

    def __str__(self) -> str:
        rel = os.path.relpath(self.path, REPO_ROOT).replace("\\", "/")
        return f"{rel}:{self.line}: [{self.rule}] {self.message}"


# ---------------------------------------------------------------------------
# Repository scoping
# ---------------------------------------------------------------------------

# Directories that are never our authored source of truth.
_SKIP_DIRS = {
    ".git", ".venv", "venv", "__pycache__", "node_modules", ".pytest_cache",
    "dist", "build", "loft_sim.egg-info", "outputs", "Archive", ".idea",
    ".vscode", "_site", ".jekyll-cache",
}

# History files record what things used to be called. They must keep the old
# names or they stop being history.
_HISTORY_FILES = {"CHANGELOG.md"}

# Upstream OpenStreetMap extract used as visual background context. Its tags
# (``man_made=surveillance``, ``tower:type=communication``, ...) are authored
# by the OSM community, not by us, and must not be rewritten.
_UPSTREAM_OSM = {"ann_arbor_north_campus.osm"}

# The paper's case-study scenario. Its network file is kept as the paper
# authored it rather than being rewritten, so it is the one place a retired but
# inert tag is tolerated; see ``example/scenarios/case_study/README.md``.
_AS_AUTHORED_SCENARIO = os.path.join("example", "scenarios", "case_study")


def _walk(*relative_roots: str, suffixes: tuple[str, ...]) -> list[str]:
    out: list[str] = []
    for relative in relative_roots:
        root = os.path.join(REPO_ROOT, relative)
        if os.path.isfile(root):
            if root.endswith(suffixes):
                out.append(root)
            continue
        for directory, subdirs, files in os.walk(root):
            subdirs[:] = [d for d in subdirs if d not in _SKIP_DIRS]
            for name in files:
                if name.endswith(suffixes):
                    out.append(os.path.join(directory, name))
    return sorted(out)


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read()


def _is_as_authored(path: str) -> bool:
    return _AS_AUTHORED_SCENARIO in os.path.relpath(path, REPO_ROOT)


# ---------------------------------------------------------------------------
# RULE 1 / RULE 7 -- implicit SI units
# ---------------------------------------------------------------------------
#
# Decision: loft-sim_config_audit_decisions.md section F.1 ("我的建议是全剥,
# 之后我们可以在 documentation website 里面去标注它的单位") and F.2 ("我的建议
# 是都不要加入这个单位"). SI base units are implicit everywhere -- seconds,
# metres, m/s, m/s^2, radians, kilograms, hertz, watts, joules. A name spells
# out a unit ONLY when the quantity is not in an SI base unit, and then it is
# spelled out in full (``arrival_rate_per_hour``, ``energy_megajoules``,
# ``density_per_km``), never abbreviated into a suffix.
#
# RULE 7 is the same rule applied to the ACI read model. An earlier round
# exempted ``loft/runtime/snapshots.py`` on the grounds that its dicts are API
# responses rather than result files; that exemption was overruled -- a public
# API's field names need more consistency, not less.
#
# RULE 8 is the same rule applied to ACI METHOD ARGUMENTS. A later round
# exempted those too, on the grounds that an argument is read at the call site
# with no surrounding document to consult. That exemption was overruled as
# well: it made ``hold(requestID, until_s=30)`` produce a decision record whose
# field is ``until``, so one quantity had two spellings depending on which side
# of the call you stood on. One rule everywhere.

_SI_SUFFIXES = {
    "s", "m", "mps", "mps2", "deg", "rad", "radps", "j", "kg", "hz", "w",
    "db", "dbm", "bits", "symbols", "kgm2", "mj",
}
# The same units spelled out. Spelling out is the required form for NON-SI
# units, so spelling out an SI BASE unit is also a violation -- otherwise the
# rule would be trivially evadable by writing ``_seconds`` for ``_s``.
_SI_WORDS = {
    "second", "seconds", "meter", "meters", "metre", "metres",
    "radian", "radians", "joule", "joules", "kilogram", "kilograms",
    "watt", "watts", "hertz", "degree", "degrees",
}

# Deliberate exceptions, each with its recorded justification.
_UNIT_WHITELIST = {
    # The quantity really is pair-seconds (a count of pairs integrated over
    # time), not a duration, and each has a ``*_samples`` sibling that counts
    # the same pairs without integrating -- dropping "seconds" would collide
    # the two names.
    "queue_pair_seconds",
    "terminal_zone_pair_seconds",
    "pad_overcapacity_seconds",
    # Flight-seconds: vehicle-seconds of cruise, the denominator of every
    # "per cruise flight-hour" exposure rate. Same reasoning.
    "cruise_flight_seconds",
    # Composed forms of the above.
    "queue_pair_seconds_per_cruise_flight_hour",
    # The number 10 m and the rate 1 Hz are part of the metric's DEFINITION,
    # not the unit of the column's value: the column counts events below a
    # 10 m threshold / samples taken at 1 Hz, and its value is a count.
    "separation_violation_events_below_10m",
    "peak_active_vehicles_sampled_1hz",
    "mean_active_vehicles_sampled_1hz",
    "fcd_vehicle_snapshots_1hz",
}

_TRAILING_DIGITS = re.compile(r"^\d+")


def _unit_suffix_violation(name: str) -> str | None:
    """Return the offending unit token in *name*, or None."""
    if name in _UNIT_WHITELIST:
        return None
    if "_" not in name:
        return None
    tail = name.rsplit("_", 1)[1]
    # ``below_10m`` / ``sampled_1hz``: a digit-prefixed unit is still a unit.
    stripped = _TRAILING_DIGITS.sub("", tail)
    if stripped and stripped in _SI_SUFFIXES:
        return tail
    if tail in _SI_WORDS:
        return tail
    return None


# Python modules whose dict-literal string keys ARE field names of a document
# or of the public read model. Everything else in the repo may use whatever
# internal dict keys it likes.
_FIELD_NAME_MODULES = {
    # Output-file columns (rule 1).
    os.path.join("loft", "output", "writers.py"): "output column",
    # Public ACI read model (rule 7).
    os.path.join("loft", "runtime", "snapshots.py"): "ACI snapshot field",
    os.path.join("loft", "runtime", "request_ledger.py"): "ACI snapshot field",
    os.path.join("loft", "integration", "aci_api.py"): "ACI response field",
    # Config-key vocabulary and defaults (rule 1).
    os.path.join("loft", "config", "loader.py"): "config key",
    os.path.join("loft", "config", "operation_strategy.py"): "config key",
    # Network tag vocabulary (rule 1).
    os.path.join("loft", "core", "osm_schema.py"): "OSM tag",
}

# Dict keys inside these modules that are NOT field names: they are Python
# attribute names or internal bookkeeping. Each entry records why.
_FIELD_NAME_KEY_EXEMPTIONS = {
    # Internal scheduler reservation records, echoed by name into
    # ``_vertiport_reservations`` only after renaming.
    "start_s",
    "end_s",
    "protected_start_s",
    "protected_end_s",
    "departure_time_s",
    "desired_departure_s",
    "arrival_time_s",
    "scheduled_departure_time_s",
    "release_time_s",
    # Retired-key -> replacement maps and removed-attribute error tables:
    # naming the dead key is the whole point (see rule 3).
    "pad_counts",
    "num_points",
    "samples_per_segment",
    "corridor_types",
    "nominal_speed_mps",
    "geofencing_buffer_m",
    "coverage_radius_m",
    "min_link_distance_m",
    "max_interference_range_m",
}


# Module-level containers whose CONTENTS are, by name, the retired/legacy
# vocabulary: a migration map, an alias table, or a removed-key error table.
# Naming a dead spelling inside one of these is the whole point of the
# container, so their keys are not field names and are not checked.
_RETIRED_CONTAINER_NAME = re.compile(
    r"(RETIRED|REMOVED|LEGACY|DEPRECATED|RENAMED|ALIAS|HISTORIC|"
    r"_TAG_MAP|_HINTS|MIGRAT)"
)


def _retired_container_lines(tree: ast.AST) -> set[int]:
    """Line numbers spanned by retired-vocabulary containers."""
    spans: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        names = [t.id for t in targets if isinstance(t, ast.Name)]
        if not any(_RETIRED_CONTAINER_NAME.search(name) for name in names):
            continue
        start = node.lineno
        end = getattr(node, "end_lineno", start) or start
        spans.update(range(start, end + 1))
    return spans


# The two halves of the ACI surface (rule 8). ``aci_api.py`` is the public
# Python API a controller scripts against; the ``AirspaceSimulation`` methods
# named for an ACI domain are the simulator-side command/query contract that
# API forwards to, and tests drive them directly. Deliberately NOT in scope:
# the simulator's constructor, its private helpers, and every other module's
# functions -- those are Python plumbing, and the unit rule was agreed about
# names that appear in a document or in the public interface.
_ACI_API_MODULE = os.path.join("loft", "integration", "aci_api.py")
_ACI_CONTRACT_MODULE = os.path.join("loft", "runtime", "simulation.py")
_ACI_CONTRACT_CLASS = "AirspaceSimulation"
_ACI_DOMAIN_PREFIXES = (
    "simulation_", "request_", "vehicle_", "corridor_", "junction_",
    "vertiport_", "environment_",
)


def _declared_parameters(node: ast.AST):
    """Yield every declared parameter of *node* except ``self``."""
    args = node.args
    for arg in (
        list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
        + [a for a in (args.vararg, args.kwarg) if a]
    ):
        if arg.arg == "self":
            continue
        yield arg


def _aci_argument_violations(path: str, node: ast.AST) -> list[Violation]:
    """Rule-8 violations declared by one ACI method definition."""
    found: list[Violation] = []
    for arg in _declared_parameters(node):
        offender = _unit_suffix_violation(arg.arg)
        if offender:
            found.append(Violation(
                path, arg.lineno, "RULE-8",
                f"ACI method {node.name}() takes the argument {arg.arg!r}, "
                f"which carries the unit suffix '_{offender}'; an ACI argument "
                "follows the same rule as the field it produces -- drop the "
                "suffix, or spell a non-SI unit out in full",
            ))
    return found


def _aci_method_definitions():
    """Yield (path, FunctionDef) for every method on the ACI surface."""
    api_path = os.path.join(REPO_ROOT, _ACI_API_MODULE)
    if os.path.exists(api_path):
        tree = ast.parse(_read(api_path), api_path)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield api_path, node

    contract_path = os.path.join(REPO_ROOT, _ACI_CONTRACT_MODULE)
    if not os.path.exists(contract_path):
        return
    tree = ast.parse(_read(contract_path), contract_path)
    for node in ast.walk(tree):
        if not (isinstance(node, ast.ClassDef) and node.name == _ACI_CONTRACT_CLASS):
            continue
        for stmt in node.body:
            if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if stmt.name.startswith(_ACI_DOMAIN_PREFIXES):
                yield contract_path, stmt


def _dict_key_nodes(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    yield key


def check_units(violations: list[Violation]) -> None:
    # (a) Python dict-literal keys in the field-name modules.
    for relative, kind in sorted(_FIELD_NAME_MODULES.items()):
        path = os.path.join(REPO_ROOT, relative)
        if not os.path.exists(path):
            continue
        tree = ast.parse(_read(path), path)
        retired_lines = _retired_container_lines(tree)
        for key in _dict_key_nodes(tree):
            name = key.value
            if name in _FIELD_NAME_KEY_EXEMPTIONS or key.lineno in retired_lines:
                continue
            offender = _unit_suffix_violation(name)
            if offender:
                violations.append(Violation(
                    path, key.lineno, "RULE-1",
                    f"{kind} {name!r} carries the unit suffix '_{offender}'; "
                    "SI base units are implicit -- drop it, or spell a non-SI "
                    "unit out in full (arrival_rate_per_hour, "
                    "energy_megajoules, density_per_km)",
                ))
        # (b) ACI command-result field names arrive as keyword arguments.
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            fname = getattr(func, "attr", None) or getattr(func, "id", None)
            if fname != "_aci_result":
                continue
            for keyword in node.keywords:
                if keyword.arg is None:
                    continue
                offender = _unit_suffix_violation(keyword.arg)
                if offender:
                    violations.append(Violation(
                        path, node.lineno, "RULE-7",
                        f"ACI response field {keyword.arg!r} carries the unit "
                        f"suffix '_{offender}'",
                    ))

    # (c) ACI method parameter names (rule 8).
    for path, node in _aci_method_definitions():
        violations.extend(_aci_argument_violations(path, node))

    # (d) XML attribute names in every document we author.
    for path in _authored_xml_files():
        for line, attr in _xml_attribute_names(path):
            offender = _unit_suffix_violation(attr)
            if offender:
                violations.append(Violation(
                    path, line, "RULE-1",
                    f"XML attribute {attr!r} carries the unit suffix "
                    f"'_{offender}'",
                ))

    # (e) OSM tag keys in the networks we author.
    for path in _authored_osm_files():
        for line, tag in _osm_tag_keys(path):
            offender = _unit_suffix_violation(tag)
            if offender:
                violations.append(Violation(
                    path, line, "RULE-1",
                    f"OSM tag {tag!r} carries the unit suffix '_{offender}'",
                ))


# ---------------------------------------------------------------------------
# RULE 2 -- CNS abbreviations
# ---------------------------------------------------------------------------
#
# Decision: loft-sim_config_audit_decisions.md section F, final paragraph
# ("communication 前缀不统一的问题，我们统一改成这种短的 COMM 形式").
# ``communication`` / ``navigation`` / ``surveillance`` never appear as an
# identifier, class name, config key, OSM tag or output column -- only
# ``comm`` / ``nav`` / ``surv``. Prose in docs, comments and docstrings may
# use the full English word; that is what prose is for.

_CNS_WORDS = ("communication", "navigation", "surveillance")
_CNS_RE = re.compile(r"(?i)(communication|navigation|surveillance)")


def check_cns_abbreviations(violations: list[Violation]) -> None:
    for path in _authored_python_files():
        tree = ast.parse(_read(path), path)
        for node in ast.walk(tree):
            names: list[tuple[str, int]] = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append((node.name, node.lineno))
                args = getattr(node, "args", None)
                if args is not None:
                    for arg in (
                        list(args.posonlyargs) + list(args.args)
                        + list(args.kwonlyargs)
                        + [a for a in (args.vararg, args.kwarg) if a]
                    ):
                        names.append((arg.arg, arg.lineno))
            elif isinstance(node, ast.Name):
                names.append((node.id, node.lineno))
            elif isinstance(node, ast.Attribute):
                names.append((node.attr, node.lineno))
            elif isinstance(node, ast.Dict):
                for key in node.keys:
                    if isinstance(key, ast.Constant) and isinstance(key.value, str):
                        names.append((key.value, key.lineno))
            for name, lineno in names:
                match = _CNS_RE.search(name)
                if match:
                    word = match.group(1).lower()
                    short = {"communication": "comm", "navigation": "nav",
                             "surveillance": "surv"}[word]
                    violations.append(Violation(
                        path, lineno, "RULE-2",
                        f"identifier {name!r} spells out {word!r}; "
                        f"use {short!r} (prose in comments and docs may use "
                        "the full word)",
                    ))

    for path in _authored_osm_files():
        for line, tag in _osm_tag_keys(path):
            match = _CNS_RE.search(tag)
            if match:
                violations.append(Violation(
                    path, line, "RULE-2",
                    f"OSM tag {tag!r} spells out {match.group(1)!r}",
                ))
    for path in _authored_xml_files():
        for line, attr in _xml_attribute_names(path):
            match = _CNS_RE.search(attr)
            if match:
                violations.append(Violation(
                    path, line, "RULE-2",
                    f"XML attribute {attr!r} spells out {match.group(1)!r}",
                ))


# ---------------------------------------------------------------------------
# RULE 3 -- deleted legacy fields have zero live occurrences
# ---------------------------------------------------------------------------
#
# Decision: loft-sim_network_schema_decision.md ("六个删除候选") and
# loft-sim_config_audit_decisions.md section C, which found the approved
# deletions still alive and asked for them to be removed for real.
#
# A rejection path that NAMES a removed key in order to reject it, migrate it,
# or explain its removal is allowed -- that is the opposite of the defect.
# The shape is detected specifically, not waved through per file.

_DELETED_FIELDS = {
    # (field, scope note)
    "object_type": "retired relation gate tag; the gate is type=air_route",
    "priority_level": "retired way tag; drove nothing",
    "resource_type": "retired node/way tag; drove nothing",
    "comm_level": "retired way tag; the simulator never read it",
    "nav_level": "retired way tag; the simulator never read it",
    "surveillance_level": "retired way tag; the simulator never read it",
    "surv_level": "retired way tag (abbreviated spelling); the simulator never read it",
    "pad_counts": "renamed to the singular pad_count",
    "num_points": "absolute point count, replaced by the scale-free resolution",
    "samples_per_segment": "per-segment count, replaced by resolution",
    "corridor_types": "keyed geometry on the free-form corridor_type label",
    "profile_file": "retired vehicle.profile_file input",
    "direction": (
        "retired way tag; its only legal value was 'forward', and the travel "
        "direction IS the authored OSM nd order"
    ),
    "priority_corridor": (
        "retired way tag; corridors are uniform, and the safety counters it "
        "used to scope are network-wide"
    ),
}

# Recorded exceptions for deleted-field NAMES that legitimately appear in code
# because an external API happens to use the same word. Keyed by
# (relative path, name); each entry records why the occurrence is not the
# retired vocabulary.
_DELETED_FIELD_CODE_EXCEPTIONS = {
    # plotly's Cone trace takes a ``direction`` kwarg ('+z'); that is the
    # upstream plotting API, not the retired corridor way tag.
    (os.path.join("loft", "ui", "visualization.py"), "direction"):
        "plotly Cone API keyword argument, not the retired way tag",
}

# ``service_class`` is DELIBERATELY NOT in the list above. The decision that
# removed it (config_audit_decisions.md section C) scoped it to the WAY tag --
# "``service_class`` / ``priority_level``（**走廊上的**，与 flow 的同名字段无
# 关）". The demand flow's ``service_class`` is a different, live field that
# the preflight scheduler and DCB both read, and section A-1 of the same
# document treats losing it as a bug. The way-tag form is covered because it
# can only appear as an OSM tag, which is checked below.
_DELETED_OSM_TAGS = {"service_class", "priority_level", "resource_type",
                     "comm_level", "nav_level", "surveillance_level",
                     "surv_level",
                     "object_type", "pad_counts", "direction",
                     "priority_corridor"}

# Retired tag VALUES. A retired spelling is not always a whole key: the route
# relation gate kept the key ``type`` and changed its value. ``type=route`` is
# OpenStreetMap's PUBLIC relation type for real-world transport routes and
# requires a ``route=<mode>`` subtag naming the mode; a UAM corridor sequence
# satisfies neither, so authoring it asserted a public type we do not meet and
# JOSM reported it on every relation. The gate is ``type=air_route``, and the
# retired value must not come back into a shipped network.
_DELETED_OSM_TAG_VALUES = {
    ("type", "route"): "retired route relation gate; the gate is type=air_route",
}

# Files that legitimately name removed keys.
_MIGRATION_FILES = {
    # The migration tool's entire job is to recognise and strip dead keys.
    os.path.join("scripts", "migrate_legacy_network.py"),
}

# Assignment targets whose contents are, by name, the retired vocabulary.
_RETIRED_CONTAINER_RE = re.compile(
    r"(RETIRED|REMOVED|LEGACY|DEPRECATED|RENAMED|_ALIASES)"
)

# Recorded exception: the paper's case-study network still carries six inert
# ``comm_level`` / ``nav_level`` / ``surv_level`` tags (two ways, three tags
# each). Nothing reads them, and the network is kept as the paper authored it
# (example/scenarios/case_study/README.md), so they are left in place and
# recorded here rather than silently deleted. Every other shipped network has
# been stripped. (``surv_level`` was missing from both this set and the
# retired-tag registry, which spelled only ``surveillance_level`` -- so the
# abbreviated form would have slipped into a NEW network unflagged.)
_AS_AUTHORED_TAG_EXCEPTION = {"comm_level", "nav_level", "surv_level"}


def _permitted_deleted_name_context(path: str, source: str, lineno: int) -> bool:
    """True when this occurrence is a rejection/migration/explanation."""
    relative = os.path.relpath(path, REPO_ROOT)
    if relative in _MIGRATION_FILES:
        return True
    lines = source.split("\n")
    # Scan a small window: the enclosing statement is what matters.
    window = "\n".join(lines[max(0, lineno - 12):lineno + 2])
    if _RETIRED_CONTAINER_RE.search(window):
        return True
    if re.search(r"\braise\b|Warning|warn|no longer|retired|removed|"
                 r"migrat|rename", window, re.I):
        return True
    return False


def _code_occurrences(source: str, names: set[str]):
    """Yield (line, name) for *names* appearing in CODE, not in prose.

    Comments and docstrings may explain that a field was removed -- rule 2
    grants prose the same latitude -- so only identifiers, arguments and
    non-docstring string literals are inspected.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr):
                value = body[0].value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    docstrings.add(id(value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in names:
            yield node.lineno, node.id
        elif isinstance(node, ast.Attribute) and node.attr in names:
            yield node.lineno, node.attr
        elif isinstance(node, ast.arg) and node.arg in names:
            yield node.lineno, node.arg
        elif isinstance(node, ast.keyword) and node.arg in names:
            yield node.lineno, node.arg
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in docstrings:
                continue
            if node.value in names:
                yield node.lineno, node.value


def check_deleted_fields(violations: list[Violation]) -> None:
    names = set(_DELETED_FIELDS)
    for path in _authored_python_files():
        source = _read(path)
        relative = os.path.relpath(path, REPO_ROOT)
        for lineno, name in _code_occurrences(source, names):
            if (relative, name) in _DELETED_FIELD_CODE_EXCEPTIONS:
                continue
            if _permitted_deleted_name_context(path, source, lineno):
                continue
            violations.append(Violation(
                path, lineno, "RULE-3",
                f"deleted field {name!r} is still referenced "
                f"({_DELETED_FIELDS[name]})",
            ))

    for path in _authored_osm_files():
        as_authored = _is_as_authored(path)
        for line, tag in _osm_tag_keys(path):
            if tag not in _DELETED_OSM_TAGS:
                continue
            if as_authored and tag in _AS_AUTHORED_TAG_EXCEPTION:
                continue
            violations.append(Violation(
                path, line, "RULE-3",
                f"deleted OSM tag {tag!r} is still authored in a shipped "
                "network",
            ))

    for path in _authored_osm_files():
        for line, key, value in _osm_tag_pairs(path):
            note = _DELETED_OSM_TAG_VALUES.get((key, value))
            if note is None:
                continue
            violations.append(Violation(
                path, line, "RULE-3",
                f"deleted OSM tag value {key}={value} is still authored in a "
                f"shipped network ({note})",
            ))

    for path in _authored_xml_files():
        for line, attr in _xml_attribute_names(path):
            if attr in _DELETED_FIELDS:
                violations.append(Violation(
                    path, line, "RULE-3",
                    f"deleted field {attr!r} is still authored as an XML "
                    "attribute",
                ))


# ---------------------------------------------------------------------------
# RULE 4 -- corridor_type does not appear at all
# ---------------------------------------------------------------------------
#
# Decision history: loft-sim_config_audit_decisions.md section B-1 first
# demoted corridor_type to an inert free-form label ("no value-branching
# reader"); the schema-retirement batch then retired the FIELD itself. The
# rule is therefore no longer "drives nothing" but "does not exist": the name
# may appear only where retirements are recorded -- CHANGELOG/history files,
# retired-vocabulary registry containers (RETIRED/REMOVED/LEGACY/... named
# assignments), and the one-time migration tool, whose job is to recognise
# the dead label and drop it. Comments and docstrings keep the same prose
# latitude as rule 3: explaining a removal is not reviving it.

def check_corridor_type(violations: list[Violation]) -> None:
    name = "corridor_type"
    for path in _authored_python_files():
        if os.path.relpath(path, REPO_ROOT) in _MIGRATION_FILES:
            continue
        source = _read(path)
        if name not in source:
            continue
        tree = ast.parse(source, path)
        retired_lines = _retired_container_lines(tree)
        for lineno, _found in _code_occurrences(source, {name}):
            if lineno in retired_lines:
                continue
            violations.append(Violation(
                path, lineno, "RULE-4",
                "corridor_type is retired and must not appear in live code; "
                "only CHANGELOG/history, retired-vocabulary registries, and "
                "the migration tool may name it",
            ))

    for path in _authored_osm_files():
        for line, tag in _osm_tag_keys(path):
            if tag == name:
                violations.append(Violation(
                    path, line, "RULE-4",
                    "the retired corridor_type tag is still authored in a "
                    "shipped network",
                ))

    for path in _authored_xml_files():
        for line, attr in _xml_attribute_names(path):
            if attr == name or attr == "corridor_types":
                violations.append(Violation(
                    path, line, "RULE-4",
                    f"the retired {attr!r} attribute is still authored",
                ))


# ---------------------------------------------------------------------------
# RULE 5 -- uniform identity naming
# ---------------------------------------------------------------------------
#
# Decision: loft-sim_network_schema_decision.md, which fixes the semantic-ID
# vocabulary at ``node_id`` / ``corridor_id`` / ``route_id`` and the type
# vocabulary at ``node_type`` / ``way_type``; loft-sim_release_note.md section
# (1) confirms "每个对象只有一个语义 ID". A bare ``id`` or ``type`` in one of
# OUR file formats or dataclasses is the drift this rule exists to catch.
#
# Scope, deliberately: our own file formats (authored XML documents, authored
# OSM tags) and our own dataclasses. NOT every dict in the codebase -- the ACI
# read model, the SUMO-analogous output writers and the OSM ``<tag k=.../>``
# machinery all use ``id`` in a sense inherited from an external convention,
# and rule 5 was agreed about our schema, not about those.

_BARE_IDENTITY = {"id", "type"}

# Recorded exceptions.
_IDENTITY_EXEMPT_XML_TAGS = {
    # OSM's own document grammar: <node id=...>, <way id=...>, <nd ref=...>,
    # <member type=... ref=...>, <relation><tag k="type" v="air_route"/>. The
    # relation ``type`` KEY is upstream OSM vocabulary -- every relation in
    # every OSM document carries it, and it is what the loader keys on -- so the
    # key stays bare. Its VALUE is ours: see _DELETED_OSM_TAG_VALUES for why the
    # value is ``air_route`` and not OSM's public ``route``.
    "node", "way", "relation", "member", "nd", "tag", "bounds", "osm",
}


def check_identity_naming(violations: list[Violation]) -> None:
    for path in _authored_xml_files():
        for line, element, attr in _xml_attribute_names(path, with_element=True):
            if attr not in _BARE_IDENTITY:
                continue
            if element in _IDENTITY_EXEMPT_XML_TAGS:
                continue
            violations.append(Violation(
                path, line, "RULE-5",
                f"<{element}> uses the bare identity attribute {attr!r}; our "
                "formats name identities explicitly (node_id, corridor_id, "
                "route_id, flow_id, node_type, way_type)",
            ))

    for path in _authored_osm_files():
        for line, tag in _osm_tag_keys(path):
            # ``type`` is OSM's own relation-kind key (our value is
            # ``air_route``); everything else in our tag vocabulary must be
            # explicit.
            if tag == "type":
                continue
            if tag in _BARE_IDENTITY:
                violations.append(Violation(
                    path, line, "RULE-5",
                    f"OSM tag {tag!r} is a bare identity name",
                ))

    for path in _authored_python_files():
        tree = ast.parse(_read(path), path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if not any(
                (getattr(d, "id", "") == "dataclass")
                or (getattr(d, "attr", "") == "dataclass")
                or (getattr(getattr(d, "func", None), "id", "") == "dataclass")
                or (getattr(getattr(d, "func", None), "attr", "") == "dataclass")
                for d in node.decorator_list
            ):
                continue
            for stmt in node.body:
                if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                    if stmt.target.id in _BARE_IDENTITY:
                        violations.append(Violation(
                            path, stmt.lineno, "RULE-5",
                            f"dataclass {node.name} declares the bare field "
                            f"{stmt.target.id!r}",
                        ))


# ---------------------------------------------------------------------------
# RULE 6 -- no XML element text carries a value
# ---------------------------------------------------------------------------
#
# Decision: loft-sim_config_audit_decisions.md section D -- every value lives
# in an attribute and nesting is only for grouping. The shipped documents say
# so in their own header comments ("Values are XML attributes; nesting only
# groups"), and the loader actively rejects child-element values.

def check_xml_element_text(violations: list[Violation]) -> None:
    for path in _authored_xml_files():
        try:
            tree = ET.parse(path)
        except ET.ParseError:
            continue
        for element in tree.iter():
            text = (element.text or "").strip()
            if text:
                violations.append(Violation(
                    path, 0, "RULE-6",
                    f"<{element.tag}> carries the element text {text[:40]!r}; "
                    "every value belongs in an attribute and nesting is only "
                    "for grouping",
                ))
            tail = (element.tail or "").strip()
            if tail:
                violations.append(Violation(
                    path, 0, "RULE-6",
                    f"text {tail[:40]!r} follows <{element.tag}>",
                ))

    # Every XML writer we own must emit attributes only.
    for path in _authored_python_files():
        # Recorded exception: the legacy migration tool exists to READ and
        # REWRITE documents authored in the pre-attribute form, so
        # manipulating element text is intrinsic to its job. The one place it
        # authors a FRESH current-schema document
        # (``build_operation_strategy_tree``) emits attributes, and every
        # document it produces is checked as XML above.
        if os.path.relpath(path, REPO_ROOT) in _MIGRATION_FILES:
            continue
        source = _read(path)
        if "ET.SubElement" not in source and "_format_element" not in source:
            continue
        tree = ast.parse(source, path)
        for node in ast.walk(tree):
            # ``element.text = <something>`` on an ElementTree element.
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if not (isinstance(target, ast.Attribute)
                        and target.attr == "text"):
                    continue
                value = node.value
                # Whitespace-only text is indentation, not a value.
                if (isinstance(value, ast.Constant)
                        and isinstance(value.value, str)
                        and not value.value.strip()):
                    continue
                violations.append(Violation(
                    path, node.lineno, "RULE-6",
                    "an XML writer assigns element text; values must "
                    "be attributes",
                ))


# ---------------------------------------------------------------------------
# RULE 11 -- identity leads, and a reference is not an _id
# ---------------------------------------------------------------------------
#
# Decision: the owner's configuration-format review, on seeing
# ``<flow route_id="..." flow_id="..." .../>``: identity leads. A reader scanning
# a demand file is looking for WHICH flow a row is, not what it points at, so the
# row's own identity is its FIRST attribute.
#
# The second half of the same decision is the naming split, which matches SUMO
# exactly: ``<route id="r0">`` DEFINES a route and ``<vehicle route="r0">``
# REFERENCES one. An attribute that defines an object's identity is
# ``<thing>_id``; an attribute that points at another object is named after that
# object's TYPE with no ``_id`` suffix. So a flow says ``route="r0"`` and
# ``routes="r1,r2"`` while the route relation itself carries ``route_id``.
#
# A row that IS ABOUT an object is the recorded exception and stays keyed by that
# object's identity attribute -- ``<corridor corridor_id="c3">``,
# ``<element element_id="c3">`` -- because there the reference IS the row's
# identity. SUMO draws the same line: ``<edgeData id="...">`` is about an edge,
# ``<vehicle route="...">`` merely points at a route. RULE-5 forbids the bare
# ``id`` SUMO would use for the first case, which is why ours reads
# ``corridor_id`` rather than ``id``.
#
# The loader deliberately does NOT enforce attribute ORDER: XML attribute order
# is not semantic, and a machine-written file must not be able to become
# unreadable-but-valid. Order is a property of what WE author, so it is checked
# here, over the documents in the tree.

#: Record element -> the attribute that is its own identity and must come first.
#: Only elements whose identity is genuinely their own appear here; a row that is
#: about another object (``<corridor>``, ``<element>``) is keyed by that object's
#: id, which is also first, and is included for the same reason.
_ROW_IDENTITY_ATTRIBUTE = {
    "flow": "flow_id",
    # SUMO's element name, this project's identity spelling: a bare ``id``
    # would violate RULE-5, and routes already diverge the same way
    # (<route route_id="r0"/> where SUMO writes <route id="r0"/>).
    "vType": "vehicle_type",
    "corridor": "corridor_id",
    "element": "element_id",
    "class": "name",
    "operation_strategy": "strategy_id",
}

#: Flow attributes that were ``_id``-suffixed references and are now named after
#: the type they reference. Authoring the old spelling is a violation here and a
#: hard error in the loader.
_RETIRED_REFERENCE_ATTRIBUTES = {
    "route_id": ("flow", "route"),
    "route_ids": ("flow", "routes"),
}


#: Names that hold runtime configuration, for RULE-9's root test. Any NEW way
#: of naming the settings view belongs here the moment it is introduced, or the
#: rule stops seeing clamps reached through it.
_CONFIGURED_SETTINGS_NAMES = frozenset({"settings", "active_settings"})

#: The operation-strategy defaults, whose keys name the OTHER delivery form for
#: configuration: a plain ``dict``. Strategic, tactical and contingency
#: parameters do not reach their consumers through the ``settings`` view at all
#: -- they arrive as ``strategic_cfg`` / ``tactical_cfg`` / ``contingency_cfg``
#: dicts, or as constructor keyword arguments named for the key.
#:
#: Read out of the source rather than imported: this checker is a static
#: analyser with no runtime dependency on ``loft``, and adding one so a
#: convention rule can run would be a worse trade than parsing one dict
#: literal. Adding a key to those dicts extends this rule automatically, which
#: is the property that matters.
_CONFIG_DEFAULT_DICTS = (
    "DEFAULT_STRATEGIC_CONFIG",
    "DEFAULT_TACTICAL_CONFIG",
    "DEFAULT_CONTINGENCY_CONFIG",
)

# ``DEFAULT_SIMULATION_CONFIG`` is deliberately NOT in that list. Its keys are
# reached through the ``settings`` view, which the root test above already
# covers, and they are generic words (``step``, ``begin``, ``end``, ``gui``)
# that would match unrelated locals in every module in the tree.

#: Calls that hand a configured value straight back: coercions and the
#: call-spelled attribute read. Anything else is a barrier -- see
#: ``_propagates_configuration``.
_TAINT_PASSTHROUGH_CALLS = frozenset({
    "float", "int", "abs", "round", "min", "max", "getattr",
})

_CONFIGURED_KEY_CACHE: set[str] | None = None


def _configured_dict_keys() -> set[str]:
    """Every key name the operation-strategy configuration can carry."""
    global _CONFIGURED_KEY_CACHE
    if _CONFIGURED_KEY_CACHE is not None:
        return _CONFIGURED_KEY_CACHE
    keys: set[str] = set()
    source_path = os.path.join(REPO_ROOT, "loft", "config", "operation_strategy.py")
    tree = ast.parse(_read(source_path), source_path)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Dict):
            continue
        names = {
            target.id for target in node.targets if isinstance(target, ast.Name)
        }
        if not names & set(_CONFIG_DEFAULT_DICTS):
            continue
        for key in node.value.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                keys.add(key.value)
    if not keys:
        raise SystemExit(
            "RULE-9 could not read the configuration key names out of "
            f"{source_path}; the rule would silently stop seeing every clamp "
            "on a dict-delivered configured value"
        )
    _CONFIGURED_KEY_CACHE = keys
    return keys


def check_identity_leads(violations: list[Violation]) -> None:
    for path in _authored_xml_files():
        for line, element, attributes in _xml_row_attributes(path):
            for attribute, (owner, replacement) in _RETIRED_REFERENCE_ATTRIBUTES.items():
                if element == owner and attribute in attributes:
                    violations.append(Violation(
                        path, line, "RULE-11",
                        f"<{element}> uses {attribute!r}, which claims the row "
                        f"DEFINES that identity; a row that REFERENCES another "
                        f"object names the attribute after its type -- use "
                        f"{replacement!r} (SUMO: <route id=\"r0\"/> defines, "
                        "<vehicle route=\"r0\"/> references)",
                    ))
            identity = _ROW_IDENTITY_ATTRIBUTE.get(element)
            if identity is None or identity not in attributes:
                continue
            if attributes[0] != identity:
                violations.append(Violation(
                    path, line, "RULE-11",
                    f"<{element}> puts {attributes[0]!r} before its identity "
                    f"attribute {identity!r}; identity leads, so a reader sees "
                    "WHICH record a row is before what it points at",
                ))


# ---------------------------------------------------------------------------
# RULE 10 -- the .sumocfg exception is scoped to simulation_config.xml
# ---------------------------------------------------------------------------
#
# Decision: the owner's configuration-format review asked for
# ``simulation_config.xml`` to go back to nested child elements, one setting per
# line, matching a SUMO ``.sumocfg``::
#
#     <input>
#       <network_file value="../network/airspace_network.osm"/>
#     </input>
#
# That is a DELIBERATE, SCOPED exception to the project rule that one record is
# one element and its values are that element's attributes. The exception exists
# because this file is LOFT-Sim's ``.sumocfg``: a handful of top-level,
# frequently hand-edited settings that connect a scenario, where one setting per
# line diffs cleanly and comments attach to the setting they explain. The owner
# was explicit that the rule still governs ``additional.xml``,
# ``demand_config.xml`` and ``operation_strategy.xml`` --
# ``<network_smoothing enabled=... method=.../>`` is right as it is.
#
# This rule ENCODES that boundary instead of weakening RULE-6 to accommodate it,
# so it fails in BOTH directions:
#
#   (a) a ``simulation_config`` document whose section carries its settings as
#       attributes has not been converted;
#   (b) any OTHER authored configuration document that grows an option-style
#       ``<key value="..."/>`` leaf has let the exception leak.
#
# ``<output>`` is the recorded exception inside the exception: an output record
# carries several parameters (``file``, ``begin``, ``end``, ``interval``), so it
# is a record and not an option -- exactly the shape SUMO uses for its own
# richer per-output definitions in an additional file
# (``<edgeData id="..." file="..." begin="..." end="..." period="..."/>``).

#: The one document type in the ``.sumocfg`` option form.
_OPTION_FORM_ROOT = "simulation_config"

#: Sections of that document that are attribute-row records, not options.
_OPTION_FORM_RECORD_SECTIONS = {"output"}

#: The attribute an option element carries its value in.
_OPTION_VALUE_ATTR = "value"


def _option_form_violations(path: str, root) -> list[Violation]:
    found: list[Violation] = []

    def walk(element, label: str, *, depth: int) -> None:
        for child in element:
            tag = str(child.tag)
            child_label = f"{label}/<{tag}>"
            if depth == 0 and tag in _OPTION_FORM_RECORD_SECTIONS:
                continue
            if len(child):
                if child.attrib:
                    found.append(Violation(
                        path, 0, "RULE-10",
                        f"{child_label} groups sub-elements AND carries the "
                        f"attribute(s) {', '.join(sorted(child.attrib))}; in "
                        "simulation_config.xml a section GROUPS and only an "
                        'option element carries a value: <key value="..."/>',
                    ))
                walk(child, child_label, depth=depth + 1)
                continue
            if set(child.attrib) != {_OPTION_VALUE_ATTR}:
                found.append(Violation(
                    path, 0, "RULE-10",
                    f"{child_label} is not an option element; every setting in "
                    "simulation_config.xml carries its value in a single value "
                    f'attribute: <{tag} value="..."/>',
                ))

    if root.attrib:
        found.append(Violation(
            path, 0, "RULE-10",
            f"<{root.tag}> carries the attribute(s) "
            f"{', '.join(sorted(root.attrib))}; the document element groups "
            "sections and nothing else",
        ))
    walk(root, f"<{root.tag}>", depth=0)
    return found


def _attribute_row_leak_violations(path: str, root) -> list[Violation]:
    """An attribute-row document must not grow option-style leaves."""
    found: list[Violation] = []
    for element in root.iter():
        for child in element:
            if len(child):
                continue
            if set(child.attrib) == {_OPTION_VALUE_ATTR}:
                found.append(Violation(
                    path, 0, "RULE-10",
                    f"<{child.tag} value=\"...\"/> inside <{element.tag}> is the "
                    "option form, which is scoped to simulation_config.xml "
                    "alone. In this document one record is one element and its "
                    f"values are its own attributes: <{element.tag} "
                    f"{child.tag}=\"...\"/>",
                ))
    return found


def check_option_form_scope(violations: list[Violation]) -> None:
    for path in _authored_xml_files():
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            continue
        if str(root.tag) == _OPTION_FORM_ROOT:
            violations.extend(_option_form_violations(path, root))
        elif str(root.tag) in _AUTHORED_CONFIG_ROOTS:
            violations.extend(_attribute_row_leak_violations(path, root))


#: Root elements of the authored configuration documents that keep the
#: attribute-row form. Output documents are excluded: they are produced by
#: ``loft/output/writers.py``, not authored, and their shape is the SUMO output
#: analogue rather than a configuration record.
_AUTHORED_CONFIG_ROOTS = {
    "demand_config", "additional", "additional_config", "operation_strategy",
}


# ---------------------------------------------------------------------------
# RULE 9 -- a clamp on a configured value reports
# ---------------------------------------------------------------------------
#
# Decision: loft-sim_audit_verification.md, pattern 3 ("a silent clamp on a
# configured quantity", 6 instances). Commit 3e6fe09 built the reporting
# channel (``loft/safety/saturation.py``) and wired the first few call sites;
# this rule is the half that stops the pattern regrowing. It converts "someone
# must remember to report" into "CI says no".
#
# The rule: a ``min(`` or ``max(`` whose arguments include BOTH a literal
# number and an expression rooted at a CONFIGURED value is a clamp on a
# configured value, and the enclosing statement must either call
# ``report_saturation`` or carry an explicit waiver comment.
#
# "Rooted at a configured value" used to mean literally ``settings.active.*``.
# That spelling stopped being the only one when boundary components (the
# simulation, the policy and scheduler constructors) started receiving their
# configuration as an explicit ``settings`` argument instead of reaching the
# global proxy: the same clamps on the same configured quantities became
# ``settings.contingency.*`` and ``self.settings.vehicle.*``, and this rule
# silently stopped seeing them. A rule that is escaped by renaming the way you
# reach the value is not enforcing anything, so the root test now covers all
# three spellings: the global read, a ``settings`` name in scope (parameter or
# local), and a ``.settings`` attribute (``self.settings``).
#
# Then the same hole, one layer out. Every one of those spellings is an
# ATTRIBUTE chain, and the strategic/tactical/contingency configuration is not
# delivered that way at all: it reaches its consumers as a plain
# ``strategic_cfg`` dict, as a local pulled out of one, or as a constructor
# keyword named for the key. Seven clamps were sitting in that blind spot,
# every one of them under a minimum ``loft/config/operation_strategy.py``
# accepted:
#
#   dcb_release_step      = 0.25  accepted by the loader -> run as 1.0
#   dcb_horizon           = 0.5   accepted -> run as 1.0
#   dcb_capacity_window   = 0.5   accepted -> run as 1.0
#   dcb_metering_interval = 0.1   accepted -> run as 0.5
#   dcb_default_speed     = 0.2   accepted -> run as 0.5
#   departure_search_step = 0.05  accepted -> run as 0.1
#   burst_window          = 0.1   accepted -> run as 0.2
#
# So the root test also matches a string literal that names a configuration key
# (read out of the defaults, never transcribed), and follows such a value into
# the locals and parameters that carry it. It does NOT follow it through an
# ordinary function call: a configured value handed to a function does not come
# back out of it, and pretending otherwise turned five clamps on vehicle-model
# data into violations. See ``_propagates_configuration``.
#
# Why the statement and not the function: a clamp reports where it binds, and
# ``report_saturation`` is documented as returning None and never computing a
# value, so it is always a sibling statement or a guard immediately above.
# A small window around the clamp is therefore the right scope.
#
# Three shapes are deliberately NOT violations:
#   * a clamp with no literal (``max(a, b)`` of two configured values) -- that
#     is a choice between two configured things, not a hidden bound;
#   * a clamp whose literal is a numerical guard rather than a bound
#     (``max(1e-6, x)`` against division by zero) -- listed explicitly below;
#   * a clamp inside this checker or inside a test.

# Literals that are numerical hygiene, not a bound on the modelled quantity.
# Anything at or below this magnitude only prevents a division by zero or a
# domain error; it cannot change a value an operator would recognise.
_EPSILON_LITERAL_MAX = 1e-3

# The escape hatch, deliberately in-line rather than in a table here: a clamp
# that is a plausibility guard rather than a bound on a modelled quantity
# carries ``# clamp-ok: <reason>`` on or just above the clamp. The reason then
# sits where a reader needs it, and it cannot go stale the way a line- or
# symbol-keyed table in this file would. A new clamp fails CI until its author
# either reports it or writes down why it is a guard.
_CLAMP_WAIVER_MARKER = "clamp-ok:"

_REPORT_CALL = "report_saturation"


class _ClampVisitor(ast.NodeVisitor):
    """Find ``min``/``max`` clamps on configured values that do not report."""

    def __init__(self, path: str, violations: list[Violation]) -> None:
        self.path = path
        self.violations = violations
        self.function_stack: list[str] = []
        self.reporting_lines: set[int] = set()
        # Local names that hold a configured value, innermost scope last. A
        # closure reads its enclosing function's locals, so each frame starts
        # as a copy of the one outside it.
        self.configured_names: list[frozenset[str]] = [frozenset()]

    @staticmethod
    def _mentions_configured_settings(
        node: ast.AST, configured_names: frozenset[str] = frozenset()
    ) -> bool:
        """True if *node* reads configuration, however it reaches it."""
        keys = _configured_dict_keys()
        for child in ast.walk(node):
            # ``cfg.get("dcb_horizon", 900.0)``, ``cfg["dcb_horizon"]``,
            # ``strategic_cfg.setdefault("dcb_release_step", 1.0)`` -- the
            # strategic/tactical/contingency configuration does not travel
            # through the ``settings`` view at all. It is handed to its
            # consumers as a plain dict, and a clamp on a value pulled out of
            # one was invisible to this rule: seven of them sat under minimums
            # the input validator accepted, so an operator could author
            # ``dcb_release_step = 0.25`` and silently run at 1.0. The key name
            # is the tell, and it is read out of the defaults, so this cannot
            # drift from what is actually configurable.
            if (
                isinstance(child, ast.Constant)
                and isinstance(child.value, str)
                and child.value in keys
            ):
                return True
            # A local or parameter carrying a configured value. Third delivery
            # form: ``PreflightScheduler(..., departure_search_step=1.0)``
            # receives the strategic key as a keyword argument, and
            # ``release_step = cfg.get("dcb_release_step", 1.0)`` puts one in a
            # local before clamping it on the next line. Both were invisible
            # while the root test looked only at attribute chains.
            if isinstance(child, ast.Name) and child.id in configured_names:
                return True
            if not isinstance(child, ast.Attribute):
                continue
            # ``self.settings.<section>.<key>`` -- a stored explicit view.
            if child.attr == "settings":
                return True
            base = getattr(child.value, "id", "")
            # ``settings.active.<section>.<key>``  the global proxy read;
            # ``settings.<section>.<key>``          an explicit view in scope,
            #                                      the form a constructor's
            #                                      ``settings`` argument takes;
            # ``active_settings.<section>.<key>``   the alias this module uses
            #                                      for the proxy when the name
            #                                      ``settings`` is not free.
            #
            # The alias is in the list because leaving it out reopened the exact
            # hole this rule exists to close. Widening the rule from the single
            # literal ``settings.active.*`` and then introducing a fourth
            # spelling in the same change left ``active_settings.x = max(0.1,
            # ...)`` unenforced -- verified by planting one and watching the
            # checker pass. A rule escaped by renaming the way you reach the
            # value is not enforcing anything, which is the argument for
            # widening it in the first place.
            if base in _CONFIGURED_SETTINGS_NAMES:
                return True
        return False

    @classmethod
    def _propagates_configuration(
        cls, node: ast.AST, configured_names: frozenset[str], keys: set[str]
    ) -> bool:
        """True if *node* evaluates to a configured value, not merely mentions one.

        The difference is one barrier: a configured value handed to an ordinary
        function does not come back out of it. ``get_vehicle_profile(
        vehicle_type)`` returns a vehicle model, not the strategic key
        ``vehicle_type`` that selected it, and treating the result as
        configuration made every ``max(0.1, profile.get("max_accel", ...))`` in
        the speed profile a RULE-9 violation -- five of them, none of which is a
        clamp on anything an operator authored.

        Coercions and attribute reads DO pass the value through, so the barrier
        keeps ``float(release_step)`` and ``getattr(performance, "max_climb_
        rate")`` on the configured side of the line, which is where the clamps
        this rule exists for actually live.
        """
        if isinstance(node, ast.Call):
            function_name = getattr(node.func, "id", None)
            if function_name not in _TAINT_PASSTHROUGH_CALLS:
                # Still a configured read if the CALL ITSELF is the read:
                # ``cfg.get("dcb_release_step", 1.0)``.
                return any(
                    isinstance(argument, ast.Constant)
                    and isinstance(argument.value, str)
                    and argument.value in keys
                    for argument in node.args
                ) or (
                    isinstance(node.func, ast.Attribute)
                    and cls._propagates_configuration(
                        node.func.value, configured_names, keys
                    )
                )
        for child in ast.iter_child_nodes(node):
            if cls._propagates_configuration(child, configured_names, keys):
                return True
        if isinstance(node, ast.Name) and node.id in configured_names:
            return True
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value in keys
        ):
            return True
        if isinstance(node, ast.Attribute):
            if node.attr == "settings":
                return True
            if getattr(node.value, "id", "") in _CONFIGURED_SETTINGS_NAMES:
                return True
        return False

    def _configured_locals(self, node) -> frozenset[str]:
        """Names inside *node* that hold a configured value.

        Seeded with parameters named for a configuration key -- that IS how the
        key reaches a constructor -- then closed over assignments until it stops
        growing, so ``a = cfg.get("k"); b = float(a); max(1.0, b)`` is seen
        whatever order the walk happens to visit the statements in. The closure
        over-approximates on purpose: the cost of a false positive is one
        ``# clamp-ok:`` comment, and the cost of a false negative is a clamp
        nobody knows about.
        """
        keys = _configured_dict_keys()
        names = set(self.configured_names[-1])
        arguments = node.args
        for argument in (
            list(arguments.posonlyargs)
            + list(arguments.args)
            + list(arguments.kwonlyargs)
            + ([arguments.vararg] if arguments.vararg else [])
            + ([arguments.kwarg] if arguments.kwarg else [])
        ):
            if argument.arg in keys:
                names.add(argument.arg)
        assignments = [
            child for child in ast.walk(node)
            if isinstance(child, (ast.Assign, ast.AnnAssign, ast.AugAssign))
        ]
        for _ in range(len(assignments) + 1):
            grew = False
            for child in assignments:
                if child.value is None:
                    continue
                if not self._propagates_configuration(
                    child.value, frozenset(names), keys
                ):
                    continue
                targets = (
                    child.targets if isinstance(child, ast.Assign) else [child.target]
                )
                for target in targets:
                    if isinstance(target, ast.Name) and target.id not in names:
                        names.add(target.id)
                        grew = True
            if not grew:
                break
        return frozenset(names)

    @staticmethod
    def _bounding_literal(node: ast.AST):
        """A numeric literal argument that acts as a bound, or None."""
        for arg in getattr(node, "args", []):
            value = arg.value if isinstance(arg, ast.Constant) else None
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            if abs(float(value)) <= _EPSILON_LITERAL_MAX:
                continue
            return float(value)
        return None

    def visit_FunctionDef(self, node) -> None:
        self.function_stack.append(node.name)
        self.configured_names.append(self._configured_locals(node))
        self.generic_visit(node)
        self.configured_names.pop()
        self.function_stack.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node: ast.Call) -> None:
        name = getattr(node.func, "id", None)
        if name in {"min", "max"} and len(node.args) >= 2:
            literal = self._bounding_literal(node)
            if literal is not None and any(
                self._mentions_configured_settings(arg, self.configured_names[-1])
                for arg in node.args
            ):
                self.violations.append(Violation(
                    self.path, node.lineno, "RULE-9",
                    f"{name}({literal:g}, ...) clamps an expression rooted at "
                    "runtime settings; a clamp on a CONFIGURED value must call "
                    "report_saturation on the branch where it binds, be deleted "
                    "if it shadows a minimum the configuration already exposes, "
                    "or carry a '# clamp-ok: <reason>' comment saying why it is "
                    "a plausibility guard and not a bound",
                ))
        self.generic_visit(node)


def check_configured_clamps(violations: list[Violation]) -> None:
    keys = _configured_dict_keys()
    for path in _authored_python_files():
        source = _read(path)
        # Fast skip. It used to test for ``settings`` alone, which skipped every
        # module that receives its configuration as a dict -- loft/netops/dcb.py
        # among them, which holds five of the six clamps this widening found.
        if "settings" not in source and not any(key in source for key in keys):
            continue
        tree = ast.parse(source, path)
        found: list[Violation] = []
        _ClampVisitor(path, found).visit(tree)
        if not found:
            continue
        lines = source.split(chr(10))
        for violation in found:
            # The report is a sibling statement or a guard just above; scan a
            # small window rather than the whole function.
            start = max(0, violation.line - 12)
            end = min(len(lines), violation.line + 8)
            window = chr(10).join(lines[start:end])
            if _REPORT_CALL in window:
                continue
            # An in-line waiver applies to the clamp it annotates: on the same
            # line, or on one of the few lines around it (a clamp that spans
            # several lines carries the marker at its head).
            marker_start = max(0, violation.line - 4)
            marker_end = min(len(lines), violation.line + 3)
            if _CLAMP_WAIVER_MARKER in chr(10).join(lines[marker_start:marker_end]):
                continue
            violations.append(violation)


# ---------------------------------------------------------------------------
# RULE 12 -- randomness goes through the named-stream registry
# ---------------------------------------------------------------------------
#
# Decision: the unify-rng round. Randomness was process-global -- one
# ``np.random.seed`` plus one ``random.seed`` at session start, and forty-six
# call sites drawing from those two shared streams. That made every
# subsystem's numbers a function of how many draws every other subsystem
# happened to take first, so an edit anywhere re-realized the noise
# everywhere. It cost a golden-fingerprint movement that had no behaviour
# change behind it at all: a dead arrival queue that generated departure times
# and discarded them was deleted, and the case-study fingerprint moved.
#
# ``loft.core.rng`` replaced them with independent streams named per
# subsystem. This rule is the half that stops the pattern regrowing, on the
# same argument as RULE 9: without it, "remember not to call np.random" is a
# convention nobody can enforce at review time, because a single new
# ``np.random.normal`` looks exactly like the forty-six that were there
# before.
#
# What is a violation:
#   * any ``np.random.*`` / ``numpy.random.*`` access -- the legacy global
#     Mersenne Twister, including its seeding functions;
#   * a call to a ``random`` MODULE function (``random.random()``,
#     ``random.shuffle(...)``, ``random.seed(...)``, ...), which is the same
#     shared stream by another name.
#
# What is deliberately NOT a violation:
#   * ``random.Random(...)`` -- constructing a private, explicitly seeded
#     generator. The post-processing scripts bootstrap-resample with one, and
#     the pre-flight order search keeps one on purpose (its entropy is
#     ``optimize_seed``, held constant across replications so a seed sweep
#     varies demand and not the search). Both derive it through
#     ``loft.core.rng``.
#   * ``loft/core/rng.py`` itself. It IS the facility: it is where
#     ``default_rng`` and ``SeedSequence`` are supposed to be called, and
#     exempting it is what makes "derived in exactly one place" checkable.

_RNG_REGISTRY_MODULE = os.path.join("loft", "core", "rng.py")

# The ``random`` module's convenience functions are all bound methods of one
# hidden global ``Random`` instance. ``Random`` is the class, and constructing
# one is the sanctioned escape.
_RANDOM_MODULE_CLASSES = {"Random", "SystemRandom"}


def _attribute_root(node: ast.AST) -> str:
    """Dotted prefix of an attribute chain, e.g. ``np.random`` for np.random.x."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def check_global_rng(violations: list[Violation]) -> None:
    for path in _authored_python_files():
        if path.endswith(_RNG_REGISTRY_MODULE):
            continue
        source = _read(path)
        if "random" not in source:
            continue
        for node in ast.walk(ast.parse(source, path)):
            if not isinstance(node, ast.Attribute):
                continue
            root = _attribute_root(node.value)
            if root in {"np.random", "numpy.random"}:
                violations.append(Violation(
                    path, node.lineno, "RULE-12",
                    f"{root}.{node.attr} draws from the legacy process-global "
                    "NumPy stream; take a named stream from loft.core.rng "
                    "instead (the registry is the one place a stream is "
                    "derived from the run seed)",
                ))
            elif root == "random" and node.attr not in _RANDOM_MODULE_CLASSES:
                violations.append(Violation(
                    path, node.lineno, "RULE-12",
                    f"random.{node.attr} draws from the shared global stream "
                    "of the random module; take a named stream from "
                    "loft.core.rng instead",
                ))


# ---------------------------------------------------------------------------
# Source enumeration helpers
# ---------------------------------------------------------------------------

def _authored_python_files() -> list[str]:
    return [
        path
        for path in _walk("loft", "scripts", "experiments", "tools",
                          "aci.py", "run_sim.py", suffixes=(".py",))
        if os.path.basename(path) != "check_conventions.py"
    ]


def _authored_xml_files() -> list[str]:
    return [
        path
        for path in _walk("example", "tests/data", suffixes=(".xml",))
        if os.path.basename(path) not in _HISTORY_FILES
    ]


def _authored_osm_files() -> list[str]:
    return [
        path
        for path in _walk("example", "tests/data", suffixes=(".osm",))
        if os.path.basename(path) not in _UPSTREAM_OSM
    ]


_XML_ATTR_RE = re.compile(r'([A-Za-z_][\w.:-]*)\s*=\s*"')
_XML_ELEMENT_RE = re.compile(r"<\s*([A-Za-z_][\w.:-]*)")
_OSM_TAG_RE = re.compile(r'<tag\s+k="([^"]+)"')
_OSM_TAG_PAIR_RE = re.compile(r'<tag\s+k="([^"]*)"\s+v="([^"]*)"')


def _strip_xml_comments(source: str) -> str:
    """Blank every XML comment, keeping the line count so line numbers hold.

    A commented-out example is documentation, not authored configuration -- a
    header comment that shows the retired spelling in order to name the
    replacement must not be reported as using it. Comments span several lines
    routinely (every shipped config opens with one), so this cannot be a
    per-line strip.
    """
    def blank(match: re.Match) -> str:
        return "\n" * match.group(0).count("\n")

    return re.sub(r"<!--.*?-->", blank, source, flags=re.DOTALL)


def _xml_attribute_names(path: str, *, with_element: bool = False):
    """Yield (line, attribute) or (line, element, attribute) for one document.

    Regex rather than ElementTree because the checker must report a line
    number, and ElementTree discards them.
    """
    element = ""
    for lineno, line in enumerate(_strip_xml_comments(_read(path)).split("\n"), 1):
        stripped = line.strip()
        if stripped.startswith("<?"):
            continue
        match = _XML_ELEMENT_RE.search(line)
        if match:
            element = match.group(1)
        for attr_match in _XML_ATTR_RE.finditer(line):
            attr = attr_match.group(1)
            if with_element:
                yield lineno, element, attr
            else:
                yield lineno, attr


def _xml_row_attributes(path: str):
    """Yield ``(line, element, [attribute, ...])`` per authored element START tag.

    Attribute ORDER is what RULE-11 checks, and ElementTree throws it away (it
    stores attributes in a dict keyed by name), so the source text is what is
    read. One element start tag may span several lines; the tag is accumulated
    until its ``>`` so a multi-line row reports its attributes in order.
    """
    source = _strip_xml_comments(_read(path))
    for match in re.finditer(r"<\s*([A-Za-z_][\w.:-]*)((?:[^<>\"]|\"[^\"]*\")*)>", source):
        element = match.group(1)
        attributes = [m.group(1) for m in _XML_ATTR_RE.finditer(match.group(2))]
        if not attributes:
            continue
        line = source.count("\n", 0, match.start()) + 1
        yield line, element, attributes


def _osm_tag_keys(path: str):
    for lineno, line in enumerate(_read(path).split("\n"), 1):
        for match in _OSM_TAG_RE.finditer(line):
            yield lineno, match.group(1)


def _osm_tag_pairs(path: str):
    """Yield ``(line, key, value)`` for every authored OSM tag.

    Some retired vocabulary is a VALUE on a live key (the route relation gate),
    so the key-only walk above cannot see it.
    """
    for lineno, line in enumerate(_read(path).split("\n"), 1):
        for match in _OSM_TAG_PAIR_RE.finditer(line):
            yield lineno, match.group(1), match.group(2)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

CHECKS = (
    ("RULE-1/7/8 implicit SI units", check_units),
    ("RULE-2 CNS abbreviations", check_cns_abbreviations),
    ("RULE-3 deleted legacy fields", check_deleted_fields),
    ("RULE-4 corridor_type does not appear at all", check_corridor_type),
    ("RULE-5 uniform identity naming", check_identity_naming),
    ("RULE-6 no XML element text", check_xml_element_text),
    ("RULE-9 configured clamps report", check_configured_clamps),
    ("RULE-10 .sumocfg option form is scoped", check_option_form_scope),
    ("RULE-11 identity leads and a reference is not an _id", check_identity_leads),
    ("RULE-12 randomness goes through the named-stream registry", check_global_rng),
)


def run_checks() -> list[Violation]:
    violations: list[Violation] = []
    for _, check in CHECKS:
        check(violations)
    return sorted(violations, key=lambda v: (v.rule, v.path, v.line))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quiet", action="store_true",
                        help="print violations only")
    args = parser.parse_args(argv)

    violations = run_checks()
    if not args.quiet:
        for label, _ in CHECKS:
            rule = label.split()[0]
            count = sum(1 for v in violations if v.rule in rule.split("/")
                        or v.rule == rule
                        or v.rule.replace("RULE-", "") in rule)
            status = "PASS" if count == 0 else f"FAIL ({count})"
            print(f"{status:12s} {label}")
        print()
    for violation in violations:
        print(violation)
    if violations:
        print(f"\n{len(violations)} convention violation(s).")
        return 1
    if not args.quiet:
        print("No convention violations.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
