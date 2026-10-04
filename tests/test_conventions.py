"""The conventions checker, and proof that each detector can fail.

``dev-tools/check_conventions.py`` is only worth having if it actually fires.
A detector nobody proved can fail is decoration, and a checker that silently
matches nothing passes forever.

So this module does two things. It runs the checker over the real tree and
requires zero violations, and it feeds every detector a synthetic file
containing exactly the defect it is supposed to catch -- plus, for each one, the
near-miss that must NOT be caught (a comment, a docstring, a canonical
spelling, a retired name on the element kind it is still legal on).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from tests.conftest import REPO_ROOT, dev_tool

check = dev_tool("check_conventions")


# ---------------------------------------------------------------------------
# The real tree
# ---------------------------------------------------------------------------

def test_the_current_tree_has_no_violations() -> None:
    violations = check.run_checks()
    assert not violations, "\n".join(str(v) for v in violations)


def test_the_entry_point_exits_zero_on_a_clean_tree() -> None:
    assert check.main(["--quiet"]) == 0


def test_the_checker_scopes_every_place_a_tag_is_authored_or_matched() -> None:
    """Each scanned family must actually resolve to files in this repository.

    An empty scope is the silent failure mode: the checker would pass because
    it looked at nothing. The Java plugin IS a scope: no Java harness checks
    its vocabulary, so a retired tag key in a Java string literal would
    otherwise go unnoticed.
    """
    scopes = {
        "presets": check.preset_files(),
        "mapcss": check.mapcss_files(),
        "java": check.java_files(),
        "python": check.python_files(),
        "schema": check.schema_files(),
        "osm": check.osm_files(),
        "config xml": check.config_xml_files(),
    }
    empty = sorted(name for name, files in scopes.items() if not files)
    assert not empty, f"these scopes matched no files: {empty}"
    python_scanned = {os.path.relpath(path, REPO_ROOT).replace("\\", "/") for path in scopes["python"]}
    assert "src/loft_edit/writers/demand.py" in python_scanned
    assert "dev-tools/generate_schema.py" in python_scanned
    java_scanned = {os.path.relpath(path, REPO_ROOT).replace("\\", "/") for path in scopes["java"]}
    assert "plugin/src/main/java/org/loftsim/edit/bridge/PythonBridge.java" in java_scanned
    # Production sources only: the harnesses carry defects on purpose.
    assert not [path for path in java_scanned if path.startswith("plugin/src/test/")]


def test_the_upstream_osm_background_extract_is_out_of_scope() -> None:
    """man_made=surveillance and friends are the OSM community's vocabulary."""
    scanned = {os.path.basename(path) for path in check.osm_files()}
    assert scanned, "no authored networks found"
    assert not (scanned & check._UPSTREAM_OSM_BASENAMES)
    assert "airspace_network.osm" in scanned
    assert "broken_airspace_network.osm" in scanned


# ---------------------------------------------------------------------------
# Vocabulary provenance
# ---------------------------------------------------------------------------

def test_the_retired_vocabulary_comes_from_the_simulator() -> None:
    """The registries are imported, so these names appear without being typed."""
    assert {"corridor_type", "priority_corridor", "direction"} <= (
        check.RETIRED_TAGS_BY_KIND["way"]
    )
    assert "name" in check.RETIRED_TAGS_BY_KIND["relation"]
    assert "pad_counts" in check.KIND_AGNOSTIC_RETIRED_TAGS
    assert "object_id" in check.KIND_AGNOSTIC_RETIRED_TAGS
    assert "follow_path_altitude" in check.KIND_AGNOSTIC_RETIRED_TAGS
    assert "merge" in check.RETIRED_NODE_TYPE_VALUES


def test_every_declared_exception_records_a_reason() -> None:
    for relative, reason in check._RETIRED_VOCAB_FILE_EXCEPTIONS.items():
        assert reason.strip(), f"{relative} is excused without a reason"
        assert (REPO_ROOT / relative).exists(), f"stale exception: {relative}"
    for (relative, term), reason in check._TERM_EXCEPTIONS.items():
        assert reason.strip(), f"{relative}:{term} is excused without a reason"
        assert (REPO_ROOT / relative).exists(), f"stale exception: {relative}"
    for term, reason in check._TEXT_SCAN_EXCLUSIONS.items():
        assert reason.strip(), f"{term} is excluded without a reason"
    for key, reason in check._CANONICAL_BOOL_EXCEPTIONS.items():
        assert reason.strip(), f"{key} is excused without a reason"


def test_every_declared_exception_is_load_bearing(monkeypatch) -> None:
    """No exception may outlive the violation it was written for.

    An exception that no longer suppresses anything is a hole: it reads as a
    justified waiver while silently covering whatever lands in that file next.
    Every declared exception is checked by running the whole checker with the
    exception tables EMPTY and requiring that the finding it excuses is really
    there.
    """
    declared_files = dict(check._RETIRED_VOCAB_FILE_EXCEPTIONS)
    declared_terms = dict(check._TERM_EXCEPTIONS)
    monkeypatch.setattr(check, "_RETIRED_VOCAB_FILE_EXCEPTIONS", {})
    monkeypatch.setattr(check, "_TERM_EXCEPTIONS", {})
    unexcused = check.run_checks()

    by_file: dict[str, list] = {}
    for violation in unexcused:
        by_file.setdefault(check._relative(violation.path), []).append(violation)

    for relative in declared_files:
        assert by_file.get(relative), (
            f"dead exception: {relative} is excused as a whole but has no "
            "violation to excuse"
        )
    for relative, term in declared_terms:
        assert any(term in v.message for v in by_file.get(relative, [])), (
            f"dead exception: {relative} is excused for {term!r} but nothing "
            "in it reports that term"
        )


def test_the_unit_rule_matches_the_simulators_unit_rule() -> None:
    """The two repositories must not disagree about what a unit suffix is."""
    import importlib.util

    from loft_edit.contract import SIMULATOR_ROOT

    if SIMULATOR_ROOT is None:
        pytest.skip("running against an installed loft-sim; no tools/ to compare")
    simulator_checker = SIMULATOR_ROOT / "tools" / "check_conventions.py"
    if not simulator_checker.is_file():
        pytest.skip(f"no simulator checker at {simulator_checker}")

    spec = importlib.util.spec_from_file_location(
        "loft_sim_check_conventions", simulator_checker
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    assert set(check._SI_SUFFIXES) == set(module._SI_SUFFIXES)
    assert set(check._SI_WORDS) == set(module._SI_WORDS)
    assert check._CNS_RE.pattern == module._CNS_RE.pattern


# ---------------------------------------------------------------------------
# Detector harness
# ---------------------------------------------------------------------------

SCOPES = ("preset_files", "mapcss_files", "java_files", "python_files", "schema_files",
          "osm_files", "config_xml_files")


def _fires(monkeypatch, tmp_path: Path, scope: str, name: str, content: str) -> list:
    """Run the checker with one synthetic file standing in for *scope*."""
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    for attribute in SCOPES:
        monkeypatch.setattr(check, attribute, (lambda: []))
    monkeypatch.setattr(check, scope, lambda: [str(path)])
    return check.run_checks()


def _rules(violations) -> set[str]:
    return {v.rule for v in violations}


def _osm(*elements: str) -> str:
    return "<?xml version='1.0'?>\n<osm version='0.6'>\n" + "\n".join(elements) + "\n</osm>\n"


def _element(kind: str, *tags: str) -> str:
    body = "\n".join(f"    <tag k='{k}' v='{v}' />" for k, v in (t.split("=", 1) for t in tags))
    return f"  <{kind} id='-1'>\n{body}\n  </{kind}>"


# ---------------------------------------------------------------------------
# RETIRED-VOCAB
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("tag", [
    "corridor_type=arterial",
    "direction=forward",
    "priority_corridor=true",
    "service_class=medical",
    "priority_level=1",
    "resource_type=corridor",
])
def test_a_retired_way_tag_in_an_authored_network_fires(monkeypatch, tmp_path, tag):
    found = _fires(monkeypatch, tmp_path, "osm_files", "net.osm",
                   _osm(_element("way", tag)))
    assert _rules(found) == {"RETIRED-VOCAB"}, found
    assert found[0].line == 4
    assert tag.split("=")[0] in found[0].message


@pytest.mark.parametrize(("tag", "hint"), [
    ("pad_counts=3", "pad_count"),
    ("nominal_speed_mps=17", "nominal_speed"),
    ("geofencing_buffer_m=40", "geofencing_buffer"),
    ("vehicle_class=all", "vehicle_access"),
])
def test_a_retired_spelling_reports_its_replacement(monkeypatch, tmp_path, tag, hint):
    found = _fires(monkeypatch, tmp_path, "osm_files", "net.osm",
                   _osm(_element("node", tag)))
    assert [v.rule for v in found].count("RETIRED-VOCAB") == 1, found
    assert hint in next(v for v in found if v.rule == "RETIRED-VOCAB").message


@pytest.mark.parametrize("tag", [
    "follow_path_altitude=true",
    "insert_endpoint_vertical_legs=true",
    "legacy_endpoint_interface=true",
    "object_id=node:-1",
])
def test_a_kind_agnostic_retired_tag_fires_on_any_element(monkeypatch, tmp_path, tag):
    for kind in ("node", "way", "relation"):
        found = _fires(monkeypatch, tmp_path, "osm_files", f"{kind}.osm",
                       _osm(_element(kind, tag)))
        assert _rules(found) == {"RETIRED-VOCAB"}, (kind, found)


def test_the_retired_relation_name_tag_fires_only_on_a_relation(monkeypatch, tmp_path):
    """``name`` is retired as a relation tag and live everywhere else."""
    assert _fires(monkeypatch, tmp_path, "osm_files", "rel.osm",
                  _osm(_element("relation", "name=Route A")))
    assert not _fires(monkeypatch, tmp_path, "osm_files", "way.osm",
                      _osm(_element("way", "name=Main")))


def test_the_retired_way_service_class_fires_only_on_a_way(monkeypatch, tmp_path):
    """A demand flow's service_class is live; a corridor's is retired."""
    assert _fires(monkeypatch, tmp_path, "osm_files", "way.osm",
                  _osm(_element("way", "service_class=medical")))
    assert not _fires(monkeypatch, tmp_path, "osm_files", "node.osm",
                      _osm(_element("node", "service_class=medical")))


def test_a_retired_node_type_value_fires(monkeypatch, tmp_path):
    found = _fires(monkeypatch, tmp_path, "osm_files", "net.osm",
                   _osm(_element("node", "node_type=merging_point")))
    assert _rules(found) == {"RETIRED-VOCAB"}, found
    assert "intersection" in found[0].message
    assert not _fires(monkeypatch, tmp_path, "osm_files", "ok.osm",
                      _osm(_element("node", "node_type=intersection")))


def test_the_retired_demand_stamping_prefix_fires(monkeypatch, tmp_path):
    found = _fires(monkeypatch, tmp_path, "osm_files", "net.osm",
                   _osm(_element("relation", "demand:arrival_rate=0.2")))
    assert _rules(found) == {"RETIRED-VOCAB"}, found
    assert "demand:" in found[0].message


def test_a_commented_out_osm_tag_is_not_authored(monkeypatch, tmp_path):
    document = ("<?xml version='1.0'?>\n<osm version='0.6'>\n  <way id='-1'>\n"
                "    <!-- <tag k='corridor_type' v='arterial' /> -->\n"
                "  </way>\n</osm>\n")
    assert not _fires(monkeypatch, tmp_path, "osm_files", "net.osm", document)


def test_a_retired_tag_matched_by_a_mapcss_rule_fires(monkeypatch, tmp_path):
    found = _fires(monkeypatch, tmp_path, "mapcss_files", "style.mapcss",
                   "way[corridor_type] {\n  width: 3;\n}\n")
    assert _rules(found) == {"RETIRED-VOCAB"}, found
    assert found[0].line == 1


def test_mapcss_kind_scoping_matches_the_registry(monkeypatch, tmp_path):
    assert _fires(monkeypatch, tmp_path, "mapcss_files", "a.mapcss",
                  "relation[name] {\n  text: auto;\n}\n")
    assert not _fires(monkeypatch, tmp_path, "mapcss_files", "b.mapcss",
                      "node[name] {\n  text: auto;\n}\n")


def test_a_retired_tag_read_by_a_mapcss_eval_fires(monkeypatch, tmp_path):
    found = _fires(monkeypatch, tmp_path, "mapcss_files", "style.mapcss",
                   'way[way_type] {\n  text: eval(tag("pad_counts"));\n}\n')
    assert _rules(found) == {"RETIRED-VOCAB"}, found
    assert found[0].line == 2


def test_a_mapcss_comment_may_explain_a_retirement(monkeypatch, tmp_path):
    assert not _fires(monkeypatch, tmp_path, "mapcss_files", "style.mapcss",
                      "/* corridor_type is retired and no rule keys on it. */\n"
                      "way[way_type] {\n  width: 3;\n}\n")


def test_a_retired_tag_authored_by_a_preset_fires(monkeypatch, tmp_path):
    found = _fires(monkeypatch, tmp_path, "preset_files", "p.xml",
                   '<presets>\n  <item name="Corridor" type="way">\n'
                   '    <text key="pad_counts" text="Pads"/>\n'
                   "  </item>\n</presets>\n")
    assert _rules(found) == {"RETIRED-VOCAB"}, found
    assert found[0].line == 3


def test_a_preset_comment_may_name_what_presets_never_add(monkeypatch, tmp_path):
    assert not _fires(monkeypatch, tmp_path, "preset_files", "p.xml",
                      "<presets>\n  <!-- Presets never add pad_counts. -->\n"
                      '  <item name="Corridor" type="way">\n'
                      '    <text key="pad_count" text="Pads"/>\n'
                      "  </item>\n</presets>\n")


def test_a_retired_tag_read_by_a_java_string_fires(monkeypatch, tmp_path):
    found = _fires(monkeypatch, tmp_path, "java_files", "P.java",
                   "class P {\n  String id() {\n"
                   '    return relation.get("object_id");\n  }\n}\n')
    assert _rules(found) == {"RETIRED-VOCAB"}, found
    assert found[0].line == 3


def test_java_comments_may_explain_a_retirement(monkeypatch, tmp_path):
    assert not _fires(monkeypatch, tmp_path, "java_files", "P.java",
                      "class P {\n  /** object_id is retired; use route_id. */\n"
                      "  // pad_counts became pad_count\n"
                      '  String id() { return relation.get("route_id"); }\n}\n')


def test_a_retired_tag_in_a_python_tool_fires(monkeypatch, tmp_path):
    found = _fires(monkeypatch, tmp_path, "python_files", "t.py",
                   'def read(tags):\n    return tags.get("pad_counts")\n')
    assert _rules(found) == {"RETIRED-VOCAB"}, found
    assert found[0].line == 2


def test_a_python_docstring_or_retirement_registry_may_name_a_dead_tag(monkeypatch, tmp_path):
    assert not _fires(monkeypatch, tmp_path, "python_files", "t.py",
                      '"""pad_counts was renamed to pad_count."""\n'
                      'LEGACY_ALIASES = {"pad_counts": "pad_count"}\n'
                      '# object_id is gone\n'
                      'def read(tags):\n    return tags.get("pad_count")\n')


def test_a_retired_tag_in_the_generated_schema_fires(monkeypatch, tmp_path):
    found = _fires(monkeypatch, tmp_path, "schema_files", "s.json",
                   '{\n  "way_attributes": {\n    "corridor_type": {\n'
                   '      "required": false\n    }\n  }\n}\n')
    assert _rules(found) == {"RETIRED-VOCAB"}, found
    assert found[0].line == 3


def test_a_schema_obituary_block_may_list_dead_spellings(monkeypatch, tmp_path):
    assert not _fires(monkeypatch, tmp_path, "schema_files", "s.json",
                      '{\n  "network_renamed_keys": {\n'
                      '    "pad_counts": "pad_count"\n  },\n'
                      '  "retired_network_tags": ["corridor_type"],\n'
                      '  "way_attributes": {\n    "way_type": {}\n  }\n}\n')


def test_a_retired_tag_in_an_example_config_fires(monkeypatch, tmp_path):
    found = _fires(monkeypatch, tmp_path, "config_xml_files", "c.xml",
                   '<additional>\n  <corridor corridor_id="c1" '
                   'priority_corridor="true"/>\n</additional>\n')
    assert _rules(found) == {"RETIRED-VOCAB"}, found
    assert found[0].line == 2


# ---------------------------------------------------------------------------
# IMPLICIT-SI
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("key", [
    "queue_gap_s", "control_radius_m", "cruise_speed_mps", "bandwidth_hz",
    "transmit_power_dbm", "hold_duration_seconds", "buffer_metres",
])
def test_a_unit_suffixed_authored_key_fires(monkeypatch, tmp_path, key):
    found = _fires(monkeypatch, tmp_path, "osm_files", "net.osm",
                   _osm(_element("way", f"{key}=1")))
    assert "IMPLICIT-SI" in _rules(found), found


@pytest.mark.parametrize("key", [
    "arrival_rate_per_hour", "avg_density_per_km", "nominal_speed",
    "geofencing_buffer", "altitude", "pad_count", "max_landing_rate_per_hour",
])
def test_a_canonical_key_does_not_fire_the_unit_rule(monkeypatch, tmp_path, key):
    found = _fires(monkeypatch, tmp_path, "osm_files", "net.osm",
                   _osm(_element("way", f"{key}=1")))
    assert "IMPLICIT-SI" not in _rules(found), found


def test_a_unit_suffixed_key_fires_in_every_authored_format(monkeypatch, tmp_path):
    cases = {
        "mapcss_files": ("s.mapcss", "way[queue_gap_s] {\n  width: 3;\n}\n"),
        "preset_files": ("p.xml", '<presets>\n  <text key="queue_gap_s" '
                                  'text="Gap"/>\n</presets>\n'),
        "config_xml_files": ("c.xml", '<additional>\n'
                                      '  <corridor queue_gap_s="1"/>\n</additional>\n'),
    }
    for scope, (name, content) in cases.items():
        found = _fires(monkeypatch, tmp_path, scope, name, content)
        assert "IMPLICIT-SI" in _rules(found), (scope, found)


# ---------------------------------------------------------------------------
# CNS-ABBREV
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("term", "short"), [
    ("communication", "comm"), ("navigation", "nav"), ("surveillance", "surv"),
])
def test_a_spelled_out_cns_key_fires(monkeypatch, tmp_path, term, short):
    found = _fires(monkeypatch, tmp_path, "osm_files", "net.osm",
                   _osm(_element("node", f"{term}_model=radius_decay")))
    assert "CNS-ABBREV" in _rules(found), found
    assert short in next(v for v in found if v.rule == "CNS-ABBREV").message
    assert not _fires(monkeypatch, tmp_path, "osm_files", "ok.osm",
                      _osm(_element("node", f"{short}_model=radius_decay")))


def test_a_spelled_out_cns_tag_value_fires(monkeypatch, tmp_path):
    found = _fires(monkeypatch, tmp_path, "osm_files", "net.osm",
                   _osm(_element("node", "site_role=surveillance_site")))
    assert "CNS-ABBREV" in _rules(found), found


def test_a_spelled_out_cns_identifier_fires_in_code(monkeypatch, tmp_path):
    python = _fires(monkeypatch, tmp_path, "python_files", "t.py",
                    'def read(support):\n    return support["surveillance"]\n')
    assert "CNS-ABBREV" in _rules(python), python
    java = _fires(monkeypatch, tmp_path, "java_files", "P.java",
                  'class P {\n  String d() { return "navigation"; }\n}\n')
    assert "CNS-ABBREV" in _rules(java), java


def test_prose_may_use_the_full_cns_words(monkeypatch, tmp_path):
    assert not _fires(monkeypatch, tmp_path, "python_files", "t.py",
                      '"""Communication, navigation and surveillance support."""\n'
                      '# surveillance quality is derived, never authored\n'
                      'def read(support):\n    return support["surv"]\n')


# ---------------------------------------------------------------------------
# CANONICAL-BOOL
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("value", "canonical"), [("yes", "true"), ("no", "false")])
def test_an_osm_yes_no_boolean_fires(monkeypatch, tmp_path, value, canonical):
    found = _fires(monkeypatch, tmp_path, "osm_files", "net.osm",
                   _osm(_element("node", f"smoothing_anchor={value}")))
    assert _rules(found) == {"CANONICAL-BOOL"}, found
    assert canonical in found[0].message


def test_the_recorded_airspace_presence_marker_is_the_only_exception(monkeypatch, tmp_path):
    assert not _fires(monkeypatch, tmp_path, "osm_files", "net.osm",
                      _osm(_element("way", "airspace=yes")))
    assert ("airspace", "yes") in check._CANONICAL_BOOL_EXCEPTIONS


def test_a_canonical_boolean_does_not_fire(monkeypatch, tmp_path):
    assert not _fires(monkeypatch, tmp_path, "osm_files", "net.osm",
                      _osm(_element("node", "smoothing_anchor=true")))


def test_a_yes_no_boolean_fires_where_it_is_matched_or_written(monkeypatch, tmp_path):
    cases = {
        "mapcss_files": ("s.mapcss", 'way["result:has_metrics"=yes] {\n'
                                     "  width: 6;\n}\n"),
        "python_files": ("t.py", 'def stamp(way):\n'
                                 '    set_tag(way, "result:has_metrics", "yes")\n'),
        "java_files": ("P.java", "class P {\n"
                                 '  void stamp() { way.put("result:has_metrics", "yes"); }\n}\n'),
        "preset_files": ("p.xml", '<presets>\n  <check key="smoothing_anchor" '
                                  'value="yes"/>\n</presets>\n'),
    }
    for scope, (name, content) in cases.items():
        found = _fires(monkeypatch, tmp_path, scope, name, content)
        assert "CANONICAL-BOOL" in _rules(found), (scope, found)


def test_a_lenient_boolean_reader_is_not_a_violation(monkeypatch, tmp_path):
    """Accepting ``yes`` on input is tolerance, not the editor authoring it."""
    assert not _fires(monkeypatch, tmp_path, "python_files", "t.py",
                      'def parse(text):\n'
                      '    return text in {"true", "yes", "1", "on"}\n')
