from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "migrate_legacy_network.py"

LEGACY_TAGS = {
    # operation-strategy rules that belong in operation_strategy.xml
    "access_rule",
    "priority_rule",
    "sequencing_rule",
    "control_radius",
    "control_radius_m",
    "queue_capture_distance",
    "queue_capture_distance_m",
    "protected_exit_distance",
    "protected_exit_distance_m",
    "protected_zone_timeout",
    "protected_zone_timeout_s",
    "node_occupancy_time",
    "node_occupancy_time_s",
    "node_window",
    "node_window_s",
    "control_rule",
    "min_headway",
    "min_headway_m",
    "queue_gap",
    "queue_gap_m",
    "reservation_buffer",
    "reservation_buffer_s",
    "contingency_rule",
    # retired geometry flags
    "follow_path_altitude",
    "insert_endpoint_vertical_legs",
    "legacy_endpoint_interface",
    # legacy static spellings (canonical: pad_count / nominal_speed /
    # geofencing_buffer / vehicle_access)
    "pad_counts",
    "nominal_speed_mps",
    "geofencing_buffer_m",
    "vehicle_class",
    # retired tags the runtime never reads
    "resource_type",
    "service_class",
    "priority_level",
}


LEGACY_OSM = """<?xml version="1.0" encoding="utf-8"?>
<osm version="0.6">
  <node id="1" lat="42" lon="-83">
    <tag k="airspace" v="yes"/>
    <tag k="node_type" v="vertiport"/>
    <tag k="object_id" v="origin"/>
    <tag k="access_rule" v="public"/>
    <tag k="pad_count" v="3"/>
  </node>
  <node id="2" lat="42.1" lon="-83.1">
    <tag k="airspace" v="yes"/>
    <tag k="node_type" v="intersection"/>
    <tag k="object_id" v="merge"/>
    <tag k="control_radius" v="40"/>
    <tag k="control_radius_m" v="40"/>
    <tag k="priority_rule" v="fcfs"/>
    <tag k="sequencing_rule" v="fcfs"/>
  </node>
  <way id="10">
    <nd ref="1"/><nd ref="2"/>
    <tag k="airspace" v="yes"/>
    <tag k="object_type" v="corridor"/>
    <tag k="object_id" v="departure"/>
    <tag k="corridor_type" v="vertiport_interface"/>
    <tag k="resource_type" v="vertiport_interface"/>
    <tag k="altitude" v="120"/>
    <tag k="follow_path_altitude" v="true"/>
    <tag k="min_headway" v="90"/>
    <tag k="queue_gap" v="90"/>
    <tag k="reservation_buffer" v="45"/>
    <tag k="nominal_speed_mps" v="9"/>
    <tag k="geofencing_buffer" v="40"/>
    <tag k="vehicle_class" v="all"/>
    <tag k="contingency_rule" v="threshold_closure"/>
  </way>
</osm>
"""


def _run(*args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *(str(arg) for arg in args)],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def _tags(element: ET.Element) -> dict[str, str]:
    return {tag.get("k", ""): tag.get("v", "") for tag in element.findall("tag")}


def test_migration_is_a_non_writing_dry_run_by_default(tmp_path: Path) -> None:
    source = tmp_path / "legacy.osm"
    source.write_text(LEGACY_OSM, encoding="utf-8")
    before = source.read_bytes()

    result = _run(source)

    assert result.returncode == 0, result.stderr
    assert "[DRY RUN] altitudes materialized: 2" in result.stdout
    assert "UNMAPPED corridor 'departure' contingency_rule='threshold_closure'" in result.stdout
    assert source.read_bytes() == before
    assert list(tmp_path.iterdir()) == [source]


def test_write_materializes_3d_geometry_and_extracts_strategy(tmp_path: Path) -> None:
    source = tmp_path / "legacy.osm"
    output = tmp_path / "migrated.osm"
    strategy = tmp_path / "config" / "operation_strategy.xml"
    config = tmp_path / "config" / "simulation_config.xml"
    source.write_text(LEGACY_OSM, encoding="utf-8")
    config.parent.mkdir()
    config.write_text(
        "<simulation_config><input><network_file>../legacy.osm</network_file>"
        "</input></simulation_config>",
        encoding="utf-8",
    )

    result = _run(
        source,
        "--write",
        "--output",
        output,
        "--operation-strategy-output",
        strategy,
        "--simulation-config",
        config,
        "--accept-unmapped-strategy-tags",
    )

    assert result.returncode == 0, result.stderr
    root = ET.parse(output).getroot()
    nodes = {node.get("id"): _tags(node) for node in root.findall("node")}
    way_tags = _tags(root.find("way"))
    assert nodes["1"]["altitude"] == "0"
    assert nodes["1"]["pad_count"] == "3"
    assert nodes["2"]["altitude"] == "120"
    assert not (LEGACY_TAGS & set(nodes["1"]))
    assert not (LEGACY_TAGS & set(nodes["2"]))
    assert "altitude" not in way_tags
    assert way_tags["nominal_speed"] == "9"
    assert way_tags["geofencing_buffer"] == "40"
    assert way_tags["vehicle_access"] == "all"
    assert "resource_type" not in way_tags
    assert not (LEGACY_TAGS & set(way_tags))

    strategy_root = ET.parse(strategy).getroot()
    # A freshly authored strategy document is attribute-form: every value is
    # an attribute and nesting only groups.
    overrides = {
        element.get("element_id"): {
            key: value
            for key, value in element.attrib.items()
            if key != "element_id"
        }
        for element in strategy_root.findall("./tactical/element_overrides/element")
    }
    assert "origin" not in overrides
    assert overrides["merge"] == {"sequencing_rule": "fcfs"}
    assert overrides["departure"] == {
        "min_headway": "90",
        "queue_gap": "90",
        "reservation_buffer": "45",
    }
    strategy_text = strategy.read_text(encoding="utf-8")
    assert "contingency_rule=threshold_closure" in strategy_text
    assert "access_rule=public" in strategy_text
    assert "control_radius=40" in strategy_text
    assert "control_radius_m=40" in strategy_text
    assert ET.parse(config).getroot().findtext("./input/operation_strategy_file") == (
        "operation_strategy.xml"
    )

    # Successful migration is a closed contract: the strict runtime loader
    # must accept the emitted network without another compatibility pass.
    from loft.core.network import AirspaceNetwork

    network, _, _ = AirspaceNetwork.load_osm(output)
    assert len(network.corridors) == 1


def test_migration_fails_for_operation_rules_on_unloaded_or_relation_elements(
    tmp_path: Path,
) -> None:
    cases = {
        "unused_node": (
            '<node id="99" lat="42.2" lon="-83.2">'
            '<tag k="access_rule" v="public"/></node>'
        ),
        "unused_way": (
            '<way id="99"><tag k="control_rule" v="drone_following"/></way>'
        ),
        "relation": (
            '<relation id="99"><tag k="sequencing_rule" v="fcfs"/></relation>'
        ),
    }
    canonical = """<osm version="0.6">
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="0"/></node>
  <node id="2" lat="42.1" lon="-83.1"><tag k="altitude" v="100"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="access_corridor"/>
  </way>
  {extra}
</osm>"""

    for name, extra in cases.items():
        source = tmp_path / f"{name}.osm"
        output = tmp_path / f"{name}_migrated.osm"
        source.write_text(canonical.format(extra=extra), encoding="utf-8")

        result = _run(source, "--write", "--output", output)

        assert result.returncode == 2
        assert "not a Simulation Core network element" in result.stdout
        assert "no files written" in result.stderr
        assert not output.exists()


def test_migration_blocks_invalid_route_relations_and_duplicate_raw_ids(
    tmp_path: Path,
) -> None:
    cases = {
        "missing_route_way": (
            '<relation id="20"><member type="way" ref="99"/>'
            '<tag k="type" v="air_route"/></relation>',
            "missing or non-corridor",
        ),
        "nonconsecutive_route": (
            '<relation id="20"><member type="way" ref="10"/>'
            '<member type="way" ref="11"/><tag k="type" v="air_route"/></relation>',
            "not a consecutive corridor chain",
        ),
        "duplicate_node_id": (
            '<node id="1" lat="42" lon="-83"><tag k="altitude" v="0"/></node>',
            "duplicate OSM node structural ID",
        ),
    }
    template = """<osm version="0.6">
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="0"/></node>
  <node id="2" lat="42.1" lon="-83.1"><tag k="altitude" v="50"/></node>
  <node id="3" lat="42.2" lon="-83.2"><tag k="altitude" v="100"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="access_corridor"/></way>
  <way id="11"><nd ref="1"/><nd ref="3"/>
    <tag k="corridor_type" v="access_corridor"/></way>
  {extra}
</osm>"""

    for name, (extra, expected) in cases.items():
        source = tmp_path / f"{name}.osm"
        output = tmp_path / f"{name}_migrated.osm"
        source.write_text(template.format(extra=extra), encoding="utf-8")

        result = _run(source, "--write", "--output", output)

        assert result.returncode == 2
        assert expected in result.stdout
        assert "no files written" in result.stderr
        assert not output.exists()


def test_write_refuses_to_drop_rules_without_strategy_output(tmp_path: Path) -> None:
    source = tmp_path / "legacy.osm"
    output = tmp_path / "migrated.osm"
    source.write_text(LEGACY_OSM, encoding="utf-8")

    result = _run(
        source,
        "--write",
        "--output",
        output,
        "--accept-unmapped-strategy-tags",
    )

    assert result.returncode == 2
    assert "no operation-strategy sidecar was provided or discovered" in result.stderr
    assert not output.exists()


def test_legacy_level_flight_materializes_endpoint_vertical_leg(tmp_path: Path) -> None:
    source = tmp_path / "legacy_level.osm"
    output = tmp_path / "migrated.osm"
    source.write_text(
        """<osm version="0.6">
  <node id="1" lat="42" lon="-83">
    <tag k="node_type" v="vertiport"/><tag k="altitude" v="0"/>
  </node>
  <node id="2" lat="42.1" lon="-83.1">
    <tag k="node_type" v="waypoint"/><tag k="altitude" v="50"/>
  </node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="airspace" v="yes"/><tag k="corridor_type" v="access_corridor"/>
    <tag k="altitude" v="120"/><tag k="follow_path_altitude" v="false"/>
  </way>
</osm>""",
        encoding="utf-8",
    )

    result = _run(source, "--write", "--output", output)

    assert result.returncode == 0, result.stderr
    assert "vertical waypoints inserted: 1" in result.stdout
    root = ET.parse(output).getroot()
    nodes = {node.get("id"): node for node in root.findall("node")}
    way = root.find("way")
    refs = [nd.get("ref") for nd in way.findall("nd")]
    assert refs[0] == "1"
    assert refs[-1] == "2"
    assert len(refs) == 3
    vertical = nodes[refs[1]]
    assert (vertical.get("lat"), vertical.get("lon")) == ("42", "-83")
    assert _tags(vertical)["altitude"] == "120"
    assert _tags(nodes["2"])["altitude"] == "120"
    assert "altitude" not in _tags(way)
    assert "follow_path_altitude" not in _tags(way)


def test_migration_generates_stable_ids_and_clones_split_corridor_overrides(
    tmp_path: Path,
) -> None:
    source = tmp_path / "legacy_split.osm"
    source.write_text(
        """<osm version="0.6">
  <node id="1" lat="42" lon="-83">
    <tag k="node_type" v="vertiport"/><tag k="altitude" v="0"/>
  </node>
  <node id="2" lat="42.01" lon="-82.99">
    <tag k="node_id" v="node:-2"/><tag k="altitude" v="50"/>
  </node>
  <node id="3" lat="42.02" lon="-82.98"><tag k="altitude" v="50"/></node>
  <node id="4" lat="42.01" lon="-82.97"><tag k="altitude" v="50"/></node>
  <node id="99" lat="42.03" lon="-82.96">
    <tag k="airspace" v="yes"/><tag k="node_type" v="waypoint"/>
    <tag k="altitude" v="50"/>
  </node>
  <way id="10"><nd ref="1"/><nd ref="2"/><nd ref="3"/>
    <tag k="corridor_type" v="access_corridor"/>
    <tag k="corridor_id" v="way:10"/><tag k="min_headway" v="77"/>
  </way>
  <way id="11"><nd ref="2"/><nd ref="4"/>
    <tag k="corridor_type" v="access_corridor"/>
  </way>
  <relation id="20"><member type="way" ref="10"/>
    <tag k="type" v="air_route"/><tag k="route_id" v="route:20"/>
  </relation>
</osm>""",
        encoding="utf-8",
    )

    output = tmp_path / "migrated.osm"
    strategy = tmp_path / "operation_strategy.xml"
    result = _run(
        source,
        "--write",
        "--output",
        output,
        "--operation-strategy-output",
        strategy,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    root = ET.parse(output).getroot()
    node_ids = [_tags(node).get("node_id") for node in root.findall("node")]
    corridor_ids = [_tags(way).get("corridor_id") for way in root.findall("way")]
    route_ids = [_tags(relation).get("route_id") for relation in root.findall("relation")]
    assert node_ids == [
        "vertiport_001",
        "node_001",
        "node_002",
        "node_003",
        "node_004",
    ]
    assert corridor_ids == ["corridor_001", "corridor_003", "corridor_002"]
    assert route_ids == ["route_001"]
    assert len(set([*node_ids, *corridor_ids, *route_ids])) == 9

    relation = root.find("relation")
    assert relation is not None
    assert len(relation.findall("member")) == 2

    strategy_root = ET.parse(strategy).getroot()
    overrides = {
        element.get("element_id"): element.get("min_headway")
        for element in strategy_root.findall("./tactical/element_overrides/element")
    }
    assert overrides == {"corridor_001": "77", "corridor_003": "77"}

    # Both split siblings are now independent runtime objects; route parsing
    # resolves structural member refs locally and exposes only semantic IDs.
    from loft.core.network import AirspaceNetwork

    network, _, _ = AirspaceNetwork.load_osm(output)
    assert set(network.corridors) == {
        "corridor_001",
        "corridor_002",
        "corridor_003",
    }
    assert [corridor.corridor_id for corridor in network.routes["route_001"].corridors] == [
        "corridor_001",
        "corridor_003",
    ]
    assert not hasattr(network.routes["route_001"], "way_ids")


def test_migration_rewrites_namespaced_sidecars_without_losing_existing_strategy(
    tmp_path: Path,
) -> None:
    scenario = tmp_path / "scenario"
    network_dir = scenario / "network"
    config_dir = scenario / "config"
    network_dir.mkdir(parents=True)
    config_dir.mkdir()
    source = network_dir / "legacy.osm"
    output = network_dir / "migrated.osm"
    source.write_text(
        """<osm version="0.6">
  <node id="101" lat="42" lon="-83"><tag k="node_type" v="vertiport"/>
    <tag k="node_id" v="node:-101"/><tag k="altitude" v="0"/></node>
  <node id="102" lat="42.01" lon="-82.99">
    <tag k="node_id" v="osm_node_-102_0"/><tag k="altitude" v="50"/></node>
  <node id="103" lat="42.02" lon="-82.98">
    <tag k="node_id" v="destination"/><tag k="altitude" v="50"/></node>
  <node id="104" lat="42.01" lon="-82.97">
    <tag k="node_id" v="branch"/><tag k="altitude" v="50"/></node>
  <way id="201"><nd ref="101"/><nd ref="102"/><nd ref="103"/>
    <tag k="corridor_type" v="access_corridor"/>
    <tag k="corridor_id" v="way:-201"/><tag k="min_headway" v="77"/>
  </way>
  <way id="202"><nd ref="102"/><nd ref="104"/>
    <tag k="corridor_type" v="access_corridor"/>
    <tag k="corridor_id" v="branch_corridor"/>
  </way>
  <relation id="301"><member type="way" ref="201"/>
    <tag k="type" v="air_route"/><tag k="route_id" v="route:-301"/>
  </relation>
</osm>""",
        encoding="utf-8",
    )
    demand = config_dir / "demand_config.xml"
    demand.write_text(
        """<demand_config xmlns="urn:test-demand"><od_demand><od_pair>
  <origin_object_id>node:-101</origin_object_id><destination>destination</destination>
  <route_id>route:-301</route_id><route_ids> route:-301 ; stable_route </route_ids>
</od_pair></od_demand></demand_config>""",
        encoding="utf-8",
    )
    strategy = config_dir / "operation_strategy.xml"
    strategy.write_text(
        """<operation_strategy xmlns="urn:test-strategy">
  <strategy_id>keep_me</strategy_id><schema_version>2.0</schema_version>
  <metadata><custom_keep>yes</custom_keep></metadata>
  <strategic><model>4d_volume</model><origin>node:-101</origin>
    <route_id>route:-301</route_id>
    <priority_node_ids>node:-101, destination</priority_node_ids>
  </strategic>
  <tactical><defaults><corridor_model>newell</corridor_model></defaults>
    <element_overrides><element object_id="way:-201">
      <object_id>way:-201</object_id><queue_gap>88</queue_gap>
    </element></element_overrides>
  </tactical>
</operation_strategy>""",
        encoding="utf-8",
    )

    from scripts.migrate_legacy_network import migrate_tree

    audit_report = migrate_tree(ET.parse(source))
    for raw_legacy_id in ("node:-101", "osm_node_-102_0", "way:-201", "route:-301"):
        assert raw_legacy_id not in repr(audit_report)

    result = _run(source, "--write", "--output", output)

    assert result.returncode == 0, result.stdout + result.stderr
    for raw_legacy_id in ("node:-101", "osm_node_-102_0", "way:-201", "route:-301"):
        assert raw_legacy_id not in result.stdout + result.stderr

    demand_root = ET.parse(demand).getroot()
    # The legacy <od_demand>/<od_pair> section is migrated to the canonical
    # <flows> list of attribute-style <flow> rows.
    assert [element.tag.rsplit("}", 1)[-1] for element in demand_root] == ["flows"]
    flows = [
        {key.rsplit("}", 1)[-1]: value for key, value in element.attrib.items()}
        for element in demand_root[0]
    ]
    assert len(flows) == 1
    assert "origin_object_id" not in flows[0]
    assert flows[0]["origin"] == "vertiport_001"
    assert flows[0]["route_id"] == "route_001"
    assert flows[0]["route_ids"] == "route_001 ; stable_route"

    strategy_root = ET.parse(strategy).getroot()
    strategy_values = {
        element.tag.rsplit("}", 1)[-1]: (element.text or "").strip()
        for element in strategy_root.iter()
        if element.tag.rsplit("}", 1)[-1] not in {"element", "element_overrides"}
    }
    assert strategy_values["strategy_id"] == "keep_me"
    assert strategy_values["custom_keep"] == "yes"
    assert strategy_values["model"] == "4d_volume"
    assert strategy_values["origin"] == "vertiport_001"
    assert strategy_values["route_id"] == "route_001"
    assert strategy_values["priority_node_ids"] == "vertiport_001, destination"

    overrides = []
    for element in strategy_root.iter():
        if element.tag.rsplit("}", 1)[-1] != "element":
            continue
        child_values = {
            child.tag.rsplit("}", 1)[-1]: (child.text or "").strip()
            for child in list(element)
        }
        overrides.append((element.get("element_id"), child_values))
    assert {element_id for element_id, _values in overrides} == {
        "corridor_001",
        "corridor_002",
    }
    for element_id, values in overrides:
        assert values["element_id"] == element_id
        assert values["queue_gap"] == "88"
        assert values["min_headway"] == "77"
    strategy_text = strategy.read_text(encoding="utf-8")
    assert "way:-201" not in strategy_text
    assert "route:-301" not in strategy_text


def test_duplicate_legacy_source_id_fails_without_exposing_or_writing_it(
    tmp_path: Path,
) -> None:
    source = tmp_path / "duplicate_legacy.osm"
    output = tmp_path / "migrated.osm"
    source.write_text(
        """<osm version="0.6">
  <node id="1" lat="42" lon="-83"><tag k="node_id" v="node:-777"/>
    <tag k="altitude" v="0"/></node>
  <node id="2" lat="42.1" lon="-82.9"><tag k="node_id" v="node:-777"/>
    <tag k="altitude" v="50"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="access_corridor"/>
    <tag k="corridor_id" v="canonical_corridor"/></way>
</osm>""",
        encoding="utf-8",
    )

    result = _run(source, "--write", "--output", output)

    assert result.returncode == 2
    assert "duplicate source legacy raw-derived semantic ID" in result.stdout
    assert "node:-777" not in result.stdout + result.stderr
    assert not output.exists()


def test_airspace_only_support_way_does_not_consume_corridor_id_sequence() -> None:
    from scripts.migrate_legacy_network import migrate_tree

    root = ET.fromstring(
        """<osm version="0.6">
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="0"/></node>
  <node id="2" lat="42.1" lon="-82.9"><tag k="altitude" v="50"/></node>
  <way id="9"><nd ref="1"/><nd ref="2"/><tag k="airspace" v="yes"/></way>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_type" v="access_corridor"/></way>
</osm>"""
    )

    report = migrate_tree(ET.ElementTree(root))

    assert not report.unresolved
    ways = root.findall("way")
    assert "corridor_id" not in _tags(ways[0])
    assert _tags(ways[1])["corridor_id"] == "corridor_001"


def test_group_xml_transaction_rolls_back_every_file_on_late_replace_failure(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import scripts.migrate_legacy_network as migration

    targets = [
        tmp_path / "network.osm",
        tmp_path / "operation_strategy.xml",
        tmp_path / "demand_config.xml",
        tmp_path / "simulation_config.xml",
    ]
    originals = {}
    writes = []
    for index, target in enumerate(targets, start=1):
        target.write_text(f"<original index='{index}'/>", encoding="utf-8")
        originals[target] = target.read_bytes()
        writes.append((ET.ElementTree(ET.Element("replacement", index=str(index))), target))

    real_replace = migration.os.replace
    staged_replaces = 0

    def fail_on_third_staged_replace(source, destination):
        nonlocal staged_replaces
        if str(source).endswith(".stage"):
            staged_replaces += 1
            if staged_replaces == 3:
                raise OSError("injected transaction failure")
        return real_replace(source, destination)

    monkeypatch.setattr(migration.os, "replace", fail_on_third_staged_replace)

    with pytest.raises(OSError, match="injected transaction failure"):
        migration._atomic_write_xml_group(writes)

    assert {target: target.read_bytes() for target in targets} == originals
    assert not list(tmp_path.glob("*.stage"))
    assert not list(tmp_path.glob("*.backup"))


def test_group_xml_transaction_retains_backup_when_rollback_is_incomplete(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import scripts.migrate_legacy_network as migration

    targets = [tmp_path / "sidecar.xml", tmp_path / "network.osm"]
    originals = {}
    writes = []
    for index, target in enumerate(targets, start=1):
        target.write_text(f"<original index='{index}'/>", encoding="utf-8")
        originals[target] = target.read_bytes()
        writes.append((ET.ElementTree(ET.Element("replacement", index=str(index))), target))

    real_replace = migration.os.replace
    staged_replaces = 0

    def fail_commit_then_rollback(source, destination):
        nonlocal staged_replaces
        source_path = Path(source)
        if source_path.name.endswith(".stage"):
            staged_replaces += 1
            if staged_replaces == 2:
                raise OSError("injected commit failure")
        if source_path.name.endswith(".backup") and Path(destination) == targets[0]:
            raise OSError("injected rollback failure")
        return real_replace(source, destination)

    monkeypatch.setattr(migration.os, "replace", fail_commit_then_rollback)

    with pytest.raises(OSError, match="manual recovery backup.*retained at"):
        migration._atomic_write_xml_group(writes)

    retained = list(tmp_path.glob("*.backup"))
    assert len(retained) == 1
    assert retained[0].read_bytes() == originals[targets[0]]
    assert targets[1].read_bytes() == originals[targets[1]]
    assert not list(tmp_path.glob("*.stage"))


def test_main_commits_network_after_changed_sidecars(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import scripts.migrate_legacy_network as migration

    source = tmp_path / "legacy.osm"
    output = tmp_path / "migrated.osm"
    strategy = tmp_path / "config" / "operation_strategy.xml"
    config = tmp_path / "config" / "simulation_config.xml"
    source.write_text(LEGACY_OSM, encoding="utf-8")
    config.parent.mkdir()
    config.write_text(
        "<simulation_config><input><network_file>../legacy.osm</network_file>"
        "</input></simulation_config>",
        encoding="utf-8",
    )
    committed_targets = []

    def capture_transaction(writes):
        committed_targets.extend(path.resolve() for _tree, path in writes)

    monkeypatch.setattr(migration, "_atomic_write_xml_group", capture_transaction)

    result = migration.main(
        [
            str(source),
            "--write",
            "--output",
            str(output),
            "--operation-strategy-output",
            str(strategy),
            "--simulation-config",
            str(config),
            "--accept-unmapped-strategy-tags",
        ]
    )

    assert result == 0
    assert committed_targets[-1] == output.resolve()
    assert strategy.resolve() in committed_targets[:-1]
    assert config.resolve() in committed_targets[:-1]


def test_unresolved_altitude_blocks_write(tmp_path: Path) -> None:
    source = tmp_path / "legacy.osm"
    output = tmp_path / "migrated.osm"
    source.write_text(
        "<osm version='0.6'><node id='1' lat='42' lon='-83'/>"
        "<node id='2' lat='42.1' lon='-83.1'/>"
        "<way id='10'><nd ref='1'/><nd ref='2'/>"
        "<tag k='airspace' v='yes'/><tag k='corridor_type' v='access_corridor'/>"
        "</way></osm>",
        encoding="utf-8",
    )

    result = _run(source, "--write", "--output", output)

    assert result.returncode == 2
    assert "UNRESOLVED node 'node_001' is missing altitude" in result.stdout
    assert "no files written" in result.stderr
    assert not output.exists()


def test_active_example_networks_have_explicit_3d_nodes_and_no_legacy_tags() -> None:
    paths = [
        REPO_ROOT / "example/scenarios/default/network/airspace_network.osm",
        REPO_ROOT / "example/scenarios/default/network/airspace_network_enriched.osm",
        REPO_ROOT / "tests/data/sample_demo_1/network/airspace_network.osm",
        REPO_ROOT / "tests/data/sample_demo_1/network/airspace_network_enriched.osm",
    ]

    for path in paths:
        root = ET.parse(path).getroot()
        nodes = {node.get("id"): _tags(node) for node in root.findall("node")}
        corridor_ways = [
            way
            for way in root.findall("way")
            if _tags(way).get("airspace") == "yes"
            or _tags(way).get("corridor_type")
        ]
        for way in corridor_ways:
            assert not (LEGACY_TAGS & set(_tags(way))), path
            for nd in way.findall("nd"):
                assert nodes[nd.get("ref")].get("altitude", "").strip(), (
                    path,
                    nd.get("ref"),
                )
        for node_tags in nodes.values():
            assert not (LEGACY_TAGS & set(node_tags)), path


def test_sample_demo_1_references_the_migrated_strategy() -> None:
    config = ET.parse(
        REPO_ROOT / "tests/data/sample_demo_1/config/simulation_config.xml"
    ).getroot()
    assert (
        config.find("./input/operation_strategy_file").get("value")
        == "operation_strategy.xml"
    )
    strategy = REPO_ROOT / "tests/data/sample_demo_1/config/operation_strategy.xml"
    assert strategy.is_file()
    assert ET.parse(strategy).getroot().get("schema_version") == "2.0"


def test_sample_demo_1_strategy_preserves_spacing_without_dead_access_rule() -> None:
    from loft.config.operation_strategy import bind_operation_strategy, load_operation_strategy
    from loft.core.infrastructure import NodeType
    from loft.core.network import AirspaceNetwork

    scenario = REPO_ROOT / "tests/data/sample_demo_1"
    network, _, _ = AirspaceNetwork.load_osm(
        scenario / "network/airspace_network_enriched.osm"
    )
    strategy = load_operation_strategy(scenario / "config/operation_strategy.xml")
    bind_operation_strategy(network, strategy)

    for corridor in network.corridors.values():
        # Class defaults bind by the canonical structural way_type, never by
        # the free-form corridor_type label.
        if corridor.way_type == "corridor":
            assert (corridor.min_headway, corridor.queue_gap) == (150.0, 150.0)
        elif corridor.way_type == "vertiport_terminal":
            assert (corridor.min_headway, corridor.queue_gap) == (90.0, 90.0)
        assert corridor.reservation_buffer == 45.0
    vertiports = [
        node for node in network.nodes.values() if node.node_type == NodeType.VERTIPORT
    ]
    assert len(vertiports) == 2
    assert all(
        "access_rule" not in values
        for values in strategy["tactical"]["class_defaults"].values()
    )


def test_migration_rewrites_the_public_route_relation_type(tmp_path):
    """``type=route`` becomes ``type=air_route`` and the output then loads.

    Every network generated before the rename spells the route gate with
    OpenStreetMap's public ``type=route``. The runtime rejects that spelling, so
    the one-time migration tool is the supported way across, and the migrated
    document must satisfy the strict loader boundary.
    """
    source = tmp_path / "legacy.osm"
    source.write_text(
        """<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.1" maxlon="-82.9"/>
  <node id="1" lat="42" lon="-83">
    <tag k="node_id" v="A"/><tag k="node_type" v="vertiport"/>
    <tag k="altitude" v="50"/>
  </node>
  <node id="2" lat="42.01" lon="-82.99">
    <tag k="node_id" v="B"/><tag k="node_type" v="vertiport"/>
    <tag k="altitude" v="50"/>
  </node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_id" v="ab"/><tag k="way_type" v="corridor"/>
  </way>
  <relation id="20"><member type="way" ref="10"/>
    <tag k="type" v="route"/><tag k="route_id" v="R1"/>
  </relation>
</osm>""",
        encoding="utf-8",
    )

    output = tmp_path / "migrated.osm"
    result = _run(source, "--write", "--output", output)

    assert result.returncode == 0, result.stdout + result.stderr
    root = ET.parse(output).getroot()
    relation = root.find("relation")
    assert _tags(relation)["type"] == "air_route"
    assert "route" not in {
        value for key, value in _tags(relation).items() if key == "type"
    }

    # The migrated document is what the runtime accepts.
    from loft.core.network import AirspaceNetwork

    network, _, _ = AirspaceNetwork.load_osm(output)
    assert list(network.routes) == ["R1"]
