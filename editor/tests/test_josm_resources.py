"""The JOSM-side resources the editor ships: MapCSS style and validator rules.

Two validation engines report into ONE JOSM window - the MapCSS rules and the
Python validator - so exactly one of them owns each condition. The Python
validator owns every condition it can report, because it dry-runs the
simulator's own loader; the MapCSS file keeps only what Python does not put in
the window.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from loft_edit import validation
from loft_edit.validation import tag_level
from tests.conftest import REPO_ROOT

STYLE = REPO_ROOT / "josm" / "styles" / "loft_airspace.mapcss"
VALIDATOR = REPO_ROOT / "josm" / "validator" / "loft_airspace.validator.mapcss"

#: A network carrying one instance of every condition the MapCSS validator ever
#: selected on, so the overlap between the two engines is MEASURED.
_OVERLAP_PROBE_OSM = """<?xml version='1.0' encoding='utf-8'?>
<osm version="0.6" upload="false" generator="engine overlap probe">
  <bounds minlat="42.28" minlon="-83.74" maxlat="42.31" maxlon="-83.69" />
  <node id="-1" lat="42.281" lon="-83.731"><tag k="airspace" v="yes"/></node>
  <node id="-2" lat="42.282" lon="-83.732"><tag k="node_type" v="waypoint"/><tag k="altitude" v="30"/></node>
  <node id="-4" lat="42.284" lon="-83.734"><tag k="node_id" v="n4"/><tag k="node_type" v="communication_site"/><tag k="altitude" v="30"/></node>
  <node id="-6" lat="42.286" lon="-83.736"><tag k="node_id" v="n6"/><tag k="node_type" v="vertiport"/><tag k="altitude" v="0"/></node>
  <node id="-7" lat="42.287" lon="-83.737"><tag k="node_id" v="n7"/><tag k="node_type" v="vertiport"/><tag k="altitude" v="0"/><tag k="pad_count" v="0"/></node>
  <node id="-9" lat="42.289" lon="-83.739"><tag k="node_id" v="n9"/><tag k="node_type" v="waypoint"/><tag k="altitude" v="30"/><tag k="object_id" v="legacy"/></node>
  <node id="-11" lat="42.291" lon="-83.741"><tag k="node_id" v="n11"/><tag k="node_type" v="vertiport"/><tag k="altitude" v="0"/><tag k="pad_counts" v="2"/></node>
  <node id="-12" lat="42.292" lon="-83.742"><tag k="node_id" v="n12"/><tag k="node_type" v="waypoint"/><tag k="altitude" v="30"/></node>
  <way id="-100"><nd ref="-2"/><nd ref="-6"/><tag k="airspace" v="yes"/></way>
  <way id="-101"><nd ref="-6"/><nd ref="-9"/><tag k="way_type" v="corridor"/></way>
  <way id="-102"><nd ref="-9"/><nd ref="-12"/><tag k="corridor_id" v="c102"/></way>
  <way id="-103"><nd ref="-12"/><nd ref="-7"/><tag k="corridor_id" v="c103"/><tag k="way_type" v="superhighway"/></way>
  <way id="-104"><nd ref="-7"/><nd ref="-11"/><tag k="corridor_id" v="c104"/><tag k="way_type" v="corridor"/><tag k="nominal_speed" v="0"/><tag k="geofencing_buffer" v="-5"/></way>
  <way id="-105"><nd ref="-11"/><nd ref="-4"/><tag k="corridor_id" v="c105"/><tag k="way_type" v="corridor"/><tag k="object_id" v="legacy"/><tag k="service_class" v="x"/><tag k="priority_level" v="1"/><tag k="resource_type" v="x"/><tag k="direction" v="forward"/><tag k="priority_corridor" v="true"/><tag k="corridor_type" v="x"/><tag k="comm_level" v="2"/></way>
  <relation id="-201"><member type="way" ref="-101" role=""/><tag k="type" v="air_route"/></relation>
</osm>
"""


def _overlap_probe_findings(tmp_path: Path) -> list[dict]:
    network = tmp_path / "overlap_probe.osm"
    network.write_text(_OVERLAP_PROBE_OSM, encoding="utf-8")
    report = validation.tag_level_report(network)
    return [m for m in report["messages"] if not m.get("check_id", "").startswith("LOFT-V-S")]


def test_the_two_validation_engines_do_not_report_the_same_condition(tmp_path: Path) -> None:
    findings = _overlap_probe_findings(tmp_path)
    by_check: dict[str, list[str]] = {}
    for message in findings:
        by_check.setdefault(message["check_id"], []).append(message["message"])
    mapcss = VALIDATOR.read_text(encoding="utf-8")
    handovers = (
        ("missing per-kind semantic id", "LOFT-V-H01", "[!node_id]"),
        ("missing per-kind semantic id", "LOFT-V-H01", "[!corridor_id]"),
        ("missing per-kind semantic id", "LOFT-V-H01", "[!route_id]"),
        ("unknown node_type", "LOFT-V-H02", "vertiport|intersection"),
        ("airspace=yes way with no gate tag", "LOFT-V-H10", "[!way_type][!corridor_id]"),
        ("vertiport with no pad_count", "LOFT-V-H05", "[!pad_count]"),
        ("non-positive pad_count", "LOFT-V-H06", "pad_count =~"),
        ("non-positive nominal_speed", "LOFT-V-H13", "nominal_speed =~"),
        ("non-positive geofencing_buffer", "LOFT-V-H17", "geofencing_buffer =~"),
        ("missing altitude", "LOFT-V-H32", "[!altitude]"),
        ("legacy object_id / pad_counts", "LOFT-V-H35", "[object_id]"),
        ("retired network tags", "LOFT-V-H36", "[priority_corridor]"),
        ("unknown way_type", "LOFT-V-H41", "way_type !~"),
        ("gate-tagged way with no way_type", "LOFT-V-H42", "[corridor_id][!way_type]"),
        ("optional corridor attribute unset", "LOFT-V-H12", "[!nominal_speed]"),
        ("optional corridor attribute unset", "LOFT-V-H12", "[!vehicle_access]"),
    )
    for condition, check_id, selector in handovers:
        assert check_id in by_check, f"{condition} was handed to {check_id} but Python reports nothing under it"
        assert selector not in mapcss, f"{condition} is {check_id}'s; the MapCSS rule {selector!r} would report it twice"
    unset = by_check["LOFT-V-H12"]
    assert len(unset) == 1 and "nominal_speed on" in unset[0] and "corridor(s)" in unset[0]
    assert not [m for m in findings if "has no nominal_speed" in m["message"] or "has no vehicle_access" in m["message"]]


def test_the_mapcss_validator_keeps_only_what_python_does_not_report(tmp_path: Path) -> None:
    mapcss = VALIDATOR.read_text(encoding="utf-8")
    findings = _overlap_probe_findings(tmp_path)
    hard_text = "\n".join(m["message"] for m in findings)
    # 1. A node MEANT as airspace with no node_type: Python substitutes
    #    "waypoint" and says nothing.
    assert "node[airspace=yes][!node_type]" in mapcss
    assert "no node_type" not in hard_text
    assert any("no way_type" in m["message"] for m in findings)
    # 2. Dead CNS-level tags on a WAY: not in the simulator's retired registry.
    assert "way[comm_level]" in mapcss
    assert "comm_level" not in hard_text
    # 3. type=route: H27 is the loader's verdict on the whole network and
    #    cannot be clicked; the MapCSS rule puts the finding ON the relation.
    assert "relation[type=route]" in mapcss
    rules = [line for line in mapcss.splitlines() if line.startswith(("node[", "way[", "relation["))]
    assert 4 <= len(rules) <= 12, rules


def test_the_validator_rules_name_what_they_reject_and_add_nothing() -> None:
    rules = VALIDATOR.read_text(encoding="utf-8")
    # The legacy shared-ID warning is the Python validator's (LOFT-V-H35, with
    # a remove_tag Quick Fix a throwWarning cannot carry).
    assert "object_id" not in rules
    for dead in ("comm_level", "nav_level", "surveillance_level"):
        assert f'fixAdd: "{dead}' not in rules
    # Standalone site nodes are point assets, not corridor-topology nodes.
    for site in ("comm_site", "nav_site", "surv_site", "cont_site"):
        assert f"way > node[node_type={site}]" in rules, site
    assert "Isolated site node is connected to a way" in rules


def test_the_style_keys_on_no_retired_field_and_covers_every_class() -> None:
    style = STYLE.read_text(encoding="utf-8")
    for retired in ("priority_level", "service_class", "[corridor_type", "[priority_corridor"):
        assert retired not in style, retired
    for node_type in ("vertiport", "intersection", "waypoint", "cont_site", "comm_site", "nav_site", "surv_site"):
        assert f"node[node_type={node_type}]" in style, node_type
    assert 'icon-image: "../icons/vertiport.svg"' in style
    assert 'repeat-image: "../icons/corridor_arrow.svg"' in style
    # Every icon the style and the preset reference exists.
    preset = (REPO_ROOT / "josm" / "presets" / "loft_airspace_presets.xml").read_text(encoding="utf-8")
    for match in re.finditer(r'"\.\./icons/([^"]+)"', style + preset):
        assert (REPO_ROOT / "josm" / "icons" / match.group(1)).is_file(), match.group(1)


def test_the_base_style_draws_no_per_element_id_labels() -> None:
    style = STYLE.read_text(encoding="utf-8")
    declarations = re.sub(r"/\*.*?\*/", "", style, flags=re.DOTALL)
    for id_tag in ("corridor_id", "node_id", "route_id"):
        assert f'text: eval(tag("{id_tag}"))' not in declarations, id_tag
    assert "text: eval" in style
    assert 'casing-real-width: eval(2 * to_float(tag("geofencing_buffer")))' in style


def test_every_josm_resource_parses() -> None:
    for path in sorted((REPO_ROOT / "josm").rglob("*.xml")) + sorted((REPO_ROOT / "josm").rglob("*.svg")):
        ET.parse(path)
    ignore = (REPO_ROOT / "josm" / "validator" / "loft_airspace.ignoretags.cfg").read_text(encoding="utf-8")
    assert ignore.startswith("# JOSM IgnoreTags\n")
