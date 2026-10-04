"""The CLI the JOSM plugin drives, and the writers behind it.

Every subcommand here is run the way the plugin runs it -
``python -m loft_edit <subcommand> ...`` from the repository root - so the
contract under test is the real process boundary, not a Python call.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

from loft_edit import cli
from loft_edit.contract import ROUTE_RELATION_TYPE
from loft_edit.writers import (
    create_template,
    is_legacy_auto_id,
    load_route_resolver,
    resolve_demand_endpoint,
    resolve_demand_entry,
    resolve_route_demand_entry,
    write_additional_config,
    write_demand_config,
    write_simulation_config,
)
from tests.conftest import REPO_ROOT, input_option, run_cli


def _osm_document(nodes, ways, relations=None) -> str:
    parts = [
        "<?xml version='1.0' encoding='UTF-8'?>",
        "<osm version='0.6' generator='contract-test'>",
        "  <bounds minlat='42.26' minlon='-83.76' maxlat='42.32' maxlon='-83.68'/>",
    ]
    parts.extend(nodes)
    parts.extend(ways)
    parts.extend(relations or [])
    parts.append("</osm>")
    return "\n".join(parts) + "\n"


def _node(osm_id: int, lat: float, lon: float, tags: dict[str, str]) -> str:
    tag_lines = "".join(f"    <tag k='{k}' v='{v}'/>\n" for k, v in tags.items())
    return f"  <node id='{osm_id}' lat='{lat}' lon='{lon}' version='1'>\n{tag_lines}  </node>"


def _way(osm_id: int, refs: list[int], tags: dict[str, str]) -> str:
    nd_lines = "".join(f"    <nd ref='{r}'/>\n" for r in refs)
    tag_lines = "".join(f"    <tag k='{k}' v='{v}'/>\n" for k, v in tags.items())
    return f"  <way id='{osm_id}' version='1'>\n{nd_lines}{tag_lines}  </way>"


def _relation(osm_id: int, members, tags: dict[str, str]) -> str:
    member_lines = "".join(
        f"    <member type='{kind}' ref='{ref}' role='{role}'/>\n" for kind, ref, role in members
    )
    tag_lines = "".join(f"    <tag k='{k}' v='{v}'/>\n" for k, v in tags.items())
    return f"  <relation id='{osm_id}' version='1'>\n{member_lines}{tag_lines}  </relation>"


def _direct_tags(elem: ET.Element) -> dict[str, str]:
    return {str(tag.get("k")): str(tag.get("v") or "") for tag in elem.findall("tag") if tag.get("k")}


# ---------------------------------------------------------------------------
# The command surface the plugin depends on
# ---------------------------------------------------------------------------

#: Every argument list the Java plugin builds, with placeholder paths. Each one
#: must PARSE: a renamed flag here is a broken menu entry in JOSM.
PLUGIN_COMMAND_LINES = [
    ["validate", "net.osm", "--lines", "--html-report", "report.html"],
    ["write-demand", "--output", "d.xml", "--network", "net.osm",
     "--od=VP_A->VP_B:10|vehicle_type=hybrid", "--route=r0:5"],
    ["write-additional", "--output", "a.xml", "--network", "net.osm",
     "--smoothing-enabled", "--smoothing-method", "nurbs", "--smoothing-resolution", "10",
     "--smoothing-chaikin-iterations", "2", "--smoothing-tension", "0",
     "--smoothing-parameterization", "centripetal", "--smoothing-way-types", "all",
     "--smoothing-smooth-z", "--smoothing-no-clamp-altitude",
     "--smoothing-include-vertiport-interfaces", "--smoothing-no-blend-endpoint-tangents"],
    ["write-additional", "--output", "a.xml", "--smoothing-disabled"],
    ["export-smoothing-preview", "--network", "net.osm", "--additional", "a.xml", "--output", "p.osm"],
    ["write-sim-config", "--output", "s.xml", "--network", "net.osm", "--demand", "d.xml",
     "--additional", "a.xml", "--output-dir", "out", "--background-osm", "bg.osm",
     "--mode", "4d_volume_opt", "--planning-horizon", "3600", "--separation-time", "45",
     "--node-separation-time", "10", "--departure-search-step", "1", "--max-departure-delay", "900",
     "--max-flights", "", "--fourd-batch", "--fourd-replan-interval", "60",
     "--fourd-announce-lead", "300", "--fourd-commit-horizon", "0",
     "--fourd-optimize-iterations", "240", "--fourd-optimize-patience", "60",
     "--capacity-scope", "route_bottleneck", "--default-capacity-per-hour", "60",
     "--burst-window", "60", "--max-ground-delay", "600", "--keep-holding-after-max-delay",
     "--dcb-capacity-per-hour", "auto", "--dcb-capacity-window", "300", "--dcb-horizon", "900",
     "--dcb-release-step", "1", "--dcb-metering-interval", "5", "--dcb-default-speed", "10",
     "--dcb-opt-smoothing-weight", "0", "--dcb-opt-spread-target", "0",
     "--dcb-opt-spread-tolerance", "240", "--total-duration", "3600", "--step", "0.2",
     "--random-seed", "2002", "--summary-interval", "60", "--fcd-interval", "1",
     "--corridor-interval", "60", "--safety-threshold", "10",
     "--outputs", "summary_output,fcd_output"],
    ["export-package", "--network", "net.osm", "--demand", "d.xml", "--sim-config", "s.xml",
     "--output-dir", "pkg"],
    ["init-scenario", "scenario_dir", "--with-sample"],
    ["init-scenario", "scenario_dir", "--input-osm", "bg.osm", "--input-bounds", "42,-84,43,-83"],
]


@pytest.mark.parametrize("argv", PLUGIN_COMMAND_LINES, ids=lambda argv: argv[0])
def test_every_command_line_the_plugin_builds_still_parses(argv):
    args = cli.build_parser().parse_args(argv)
    assert args.command == argv[0]


def test_dropped_subcommands_are_rejected():
    """``template``, ``export-route-flow`` and ``open-ide`` are gone, and so are
    the two that were removed before them."""
    result = run_cli("--help")
    assert result.returncode == 0
    for gone in ("template", "export-route-flow", "open-ide", "enrich", "split-ways", "migrate"):
        assert f" {gone} " not in result.stdout and f"{gone}," not in result.stdout, gone
    for kept in ("validate", "write-demand", "write-additional", "export-smoothing-preview",
                 "write-sim-config", "export-package", "init-scenario", "doctor", "self-test"):
        assert kept in result.stdout, kept
    rejected = run_cli("open-ide")
    assert rejected.returncode == 2
    assert "invalid choice: 'open-ide'" in rejected.stderr


def test_python_m_loft_edit_is_the_entry_point():
    """The plugin runs ``-m loft_edit``; the console script is the same main."""
    result = run_cli("paths")
    assert result.returncode == 0, result.stderr
    assert "airspace_schema.json" in result.stdout
    assert str(REPO_ROOT) in result.stdout


# ---------------------------------------------------------------------------
# Scenario creation and export
# ---------------------------------------------------------------------------


def test_created_template_is_local_and_not_uploadable(tmp_path: Path) -> None:
    network = tmp_path / "airspace_network.osm"
    create_template(network, south=42.0, west=-83.0, north=42.1, east=-82.9)
    root = ET.parse(network).getroot()
    assert root.get("upload") == "false"


def test_scenario_creation_and_package_use_one_canonical_network(tmp_path: Path) -> None:
    scenario = tmp_path / "canonical_project"
    created = run_cli("init-scenario", str(scenario))
    assert created.returncode == 0, created.stderr

    manifest = json.loads((scenario / "scenario.json").read_text(encoding="utf-8"))
    assert manifest["files"]["network"] == "network/airspace_network.osm"
    assert "enriched_network" not in manifest["files"]
    assert not list(scenario.rglob("*enriched*"))
    # The manifest points at the shipped resources repository-relatively.
    assert manifest["schema"] == "src/loft_edit/resources/schema/airspace_schema.json"
    assert manifest["josm"]["preset"] == "josm/presets/loft_airspace_presets.xml"

    sim_config = scenario / "config" / "simulation_config.xml"
    sim_root = ET.parse(sim_config).getroot()
    sim_input = sim_root.find("input")
    assert sim_input is not None
    assert list(sim_input), ET.tostring(sim_input)
    assert not sim_input.attrib, sim_input.attrib
    assert input_option(sim_root, "network_file") == "../network/airspace_network.osm"
    assert sim_root.find("./input/infrastructure_support_file") is None
    assert not (scenario / "config" / "infrastructure_support_points.json").exists()
    # Every scenario ships the CNS infrastructure layer, empty or not.
    assert (scenario / "network" / "infrastructure.osm").is_file()

    package = scenario / "export" / "package"
    exported = run_cli(
        "export-package",
        "--network", str(scenario / "network" / "airspace_network.osm"),
        "--demand", str(scenario / "config" / "demand_config.xml"),
        "--sim-config", str(sim_config),
        "--output-dir", str(package),
    )
    assert exported.returncode == 0, exported.stderr
    assert (package / "network" / "airspace_network.osm").is_file()
    empty_background = package / "network" / "empty_map.osm"
    assert empty_background.is_file()
    empty_background_root = ET.parse(empty_background).getroot()
    assert empty_background_root.find("bounds") is not None
    assert not empty_background_root.findall("node")
    packaged_root = ET.parse(package / "config" / "simulation_config.xml").getroot()
    assert input_option(packaged_root, "network_file") == "../network/airspace_network.osm"
    assert input_option(packaged_root, "background_osm_file") == "../network/empty_map.osm"
    assert input_option(packaged_root, "infrastructure_support_file") is None
    package_manifest = json.loads((package / "package_manifest.json").read_text(encoding="utf-8"))
    assert package_manifest["background_osm"] == "network/empty_map.osm"


def test_init_scenario_with_sample_copies_the_whole_example(tmp_path: Path) -> None:
    scenario = tmp_path / "from_sample"
    created = run_cli("init-scenario", str(scenario), "--with-sample")
    assert created.returncode == 0, created.stderr
    assert (scenario / "network" / "airspace_network.osm").is_file()
    assert (scenario / "network" / "ann_arbor_north_campus.osm").is_file()
    # The sample's CNS sites travel with it: copying only the network would
    # hand the user a scenario with no infrastructure at all.
    layer = ET.parse(scenario / "network" / "infrastructure.osm").getroot()
    assert len(layer.findall("node")) == 3
    manifest = json.loads((scenario / "scenario.json").read_text(encoding="utf-8"))
    assert manifest["map_reference"]["source"] == "examples/sample_demo"


def test_init_scenario_refuses_a_non_empty_directory_without_overwrite(tmp_path: Path) -> None:
    scenario = tmp_path / "occupied"
    scenario.mkdir()
    (scenario / "notes.txt").write_text("x", encoding="utf-8")
    result = run_cli("init-scenario", str(scenario))
    assert result.returncode == 2
    assert "--overwrite" in result.stderr
    assert not (scenario / "scenario.json").exists()


def test_export_package_preserves_default_valued_tags(tmp_path: Path) -> None:
    """The delivered network copy keeps every attribute, even the ones left at
    the simulator default. Only CNS infrastructure site nodes are relocated."""
    network = tmp_path / "default_tags_network.osm"
    network.write_text(
        _osm_document(
            nodes=[
                _node(1, 42.28, -83.74, {
                    "node_id": "vp1", "node_type": "vertiport", "altitude": "0",
                    "pad_count": "1", "smoothing_weight": "1.0", "smoothing_anchor": "false",
                }),
                _node(2, 42.29, -83.73, {
                    "node_id": "n2", "node_type": "waypoint", "altitude": "100",
                    "smoothing_weight": "4", "pad_count": "3",
                }),
                _node(3, 42.285, -83.735, {
                    "node_id": "site_a", "node_type": "comm_site",
                    "comm_model": "radius_decay", "coverage_radius": "800",
                }),
            ],
            ways=[_way(10, [1, 2], {
                "way_type": "corridor", "corridor_id": "c1", "nominal_speed": "17",
                "geofencing_buffer": "40", "vehicle_access": "all",
            })],
        ),
        encoding="utf-8",
    )

    package = tmp_path / "package"
    result = run_cli("export-package", "--network", str(network), "--output-dir", str(package))
    assert result.returncode == 0, result.stderr

    delivered = ET.parse(package / "network" / "airspace_network.osm").getroot()
    nodes = {_direct_tags(n).get("node_id"): _direct_tags(n) for n in delivered.findall("node")}
    assert nodes["vp1"]["pad_count"] == "1"
    assert nodes["vp1"]["smoothing_weight"] == "1.0"
    assert nodes["n2"]["smoothing_weight"] == "4"
    way_tags = _direct_tags(delivered.find("way"))
    assert way_tags["nominal_speed"] == "17"
    assert way_tags["geofencing_buffer"] == "40"
    assert way_tags["vehicle_access"] == "all"

    assert "site_a" not in nodes
    from loft_edit.infrastructure import read_infrastructure_layer

    sites = {s["node_id"]: s["tags"] for s in read_infrastructure_layer(package / "network" / "infrastructure.osm")}
    assert sites["site_a"]["coverage_radius"] == "800"

    from loft_edit.contract import airspace_network_class

    loaded, _buildings, _bounds = airspace_network_class().load_osm(
        str(package / "network" / "airspace_network.osm")
    )
    assert set(loaded.corridors) == {"c1"}
    assert loaded.nodes["vp1"].pad_count == 1
    assert loaded.corridors["c1"].speed_mps == 17.0


# ---------------------------------------------------------------------------
# Identity: semantic ids only
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("node", "NODE:-12"), ("node", "node:-12_0"), ("way", "WAY:+7:s2"),
        ("relation", "route:5:old"), ("relation", "+7"), ("way", "OSM_WAY_-9_0"),
        ("node", "way:-12"), ("way", "route:+7:old"), ("relation", "osm_node_-9_0"),
    ],
)
def test_editor_rejects_every_raw_derived_id_rejected_by_loader(kind, value) -> None:
    assert is_legacy_auto_id(kind, value)


@pytest.mark.parametrize(
    "private_value",
    ["node:-918273", "-918273", "osm_node_-918273_0", "way:-918273",
     "osm_way_-918273_0", "route:-918273", "osm_relation_-918273_0"],
)
def test_demand_endpoint_rejects_all_raw_derived_spellings_without_echo(private_value) -> None:
    with pytest.raises(ValueError, match="primitive-derived") as exc_info:
        resolve_demand_endpoint(private_value, None)
    assert private_value not in str(exc_info.value)


@pytest.mark.parametrize("private_value", ["route:-918273", "-918273", "osm_relation_-918273_0", "way:-918273"])
def test_route_demand_rejects_raw_derived_ids_without_echo(private_value) -> None:
    with pytest.raises(ValueError, match="primitive-derived") as exc_info:
        resolve_route_demand_entry(f"{private_value}:10", None)
    assert private_value not in str(exc_info.value)


@pytest.mark.parametrize(
    "option",
    ["route_id=-918273", "route_ids=route_ok,-918273", "route_distribution=-918273:0.5,route_ok:0.5"],
)
def test_demand_route_options_reject_raw_derived_ids_without_echo(option) -> None:
    private_value = "-918273"
    with pytest.raises(ValueError, match="primitive-derived") as exc_info:
        resolve_demand_entry(f"VERTIPORT_A->VERTIPORT_B:10|{option}", None)
    assert private_value not in str(exc_info.value)


@pytest.mark.parametrize("private_value", ["node:-918273", "-918273", "osm_way_-918273_0"])
def test_write_demand_cli_without_network_rejects_private_ids_without_output(tmp_path, private_value) -> None:
    output = tmp_path / "must_not_exist.xml"
    result = run_cli("write-demand", "--output", str(output), f"--od={private_value}->VERTIPORT_B:10")
    assert result.returncode == 2
    assert not output.exists()
    assert private_value not in result.stdout
    assert private_value not in result.stderr


def test_write_demand_without_network_accepts_semantic_node_ids(tmp_path: Path) -> None:
    output = tmp_path / "demand.xml"
    result = run_cli("write-demand", "--output", str(output), "--od=VERTIPORT_A->VERTIPORT_B:10")
    assert result.returncode == 0, result.stderr
    root = ET.parse(output).getroot()
    flow = root.find("./flows/flow")
    assert flow is not None
    assert not list(flow), "a flow row carries values as attributes only"
    assert flow.get("origin") == "VERTIPORT_A"
    assert flow.get("destination") == "VERTIPORT_B"
    assert flow.get("arrival_rate_per_hour") == "10"
    assert flow.get("flow_id") == "f0"


def test_demand_writer_generates_missing_flow_ids(tmp_path: Path) -> None:
    output = tmp_path / "demand_config.xml"
    write_demand_config(
        output,
        [
            {"origin": "VERTIPORT_A", "destination": "VERTIPORT_B", "rate_per_hour": 10},
            {"origin": "VERTIPORT_B", "destination": "VERTIPORT_A", "rate_per_hour": 12, "flow_id": "return_flow"},
        ],
        [{"route": "ROUTE_A_B", "rate_per_hour": 20}],
    )
    flows = ET.parse(output).getroot().findall("./flows/flow")
    assert [flow.get("flow_id") for flow in flows] == ["f0", "return_flow", "f1"]
    assert all(next(iter(flow.attrib)) == "flow_id" for flow in flows)


def test_route_demand_accepts_way_type_only_corridor(tmp_path: Path) -> None:
    network = tmp_path / "way_type_route.osm"
    network.write_text(
        _osm_document(
            nodes=[
                _node(1, 42.28, -83.74, {"node_id": "VERTIPORT_A", "node_type": "vertiport", "altitude": "0"}),
                _node(2, 42.29, -83.73, {"node_id": "VERTIPORT_B", "node_type": "vertiport", "altitude": "0"}),
            ],
            ways=[_way(10, [1, 2], {"way_type": "corridor", "corridor_id": "CORRIDOR_A_B"})],
            relations=[_relation(20, [("way", 10, "")], {"type": ROUTE_RELATION_TYPE, "route_id": "ROUTE_A_B"})],
        ),
        encoding="utf-8",
    )
    resolver = load_route_resolver(network)
    entry = resolve_route_demand_entry("ROUTE_A_B:20", resolver)
    assert entry["route"] == "ROUTE_A_B"
    assert "route_id" not in entry
    assert entry["origin"] == "VERTIPORT_A"
    assert entry["destination"] == "VERTIPORT_B"
    assert entry["rate_per_hour"] == 20

    # And through the process boundary, with the route resolved from --network.
    output = tmp_path / "demand.xml"
    result = run_cli("write-demand", "--output", str(output), "--network", str(network), "--route=ROUTE_A_B:20")
    assert result.returncode == 0, result.stderr
    flow = ET.parse(output).getroot().find("./flows/flow")
    assert flow.get("route") == "ROUTE_A_B"
    assert flow.get("origin") is None


def test_demand_writer_rejects_private_ids_before_touching_output(tmp_path: Path) -> None:
    private_value = "osm_node_-918273_0"
    output = tmp_path / "must_not_exist.xml"
    with pytest.raises(ValueError, match="primitive-derived") as exc_info:
        write_demand_config(output, [(private_value, "VERTIPORT_B", 10.0)])
    assert private_value not in str(exc_info.value)
    assert not output.exists()


def test_write_demand_config_keeps_user_vehicle_types(tmp_path: Path) -> None:
    output = tmp_path / "demand_config.xml"
    write_demand_config(
        output,
        [{"origin": "vertiport_001", "destination": "vertiport_002", "rate_per_hour": 10}],
        vehicle_types=[{"vehicle_type": "heavy_cargo", "mass": "45", "hover_power": "4200"}],
    )
    root = ET.parse(output).getroot()
    vtype = root.find("./vTypes/vType")
    assert vtype is not None and not list(vtype)
    assert vtype.get("vehicle_type") == "heavy_cargo"

    write_demand_config(output, [{"origin": "vertiport_002", "destination": "vertiport_001", "rate_per_hour": 5}])
    root = ET.parse(output).getroot()
    assert root.find("./vTypes/vType").get("vehicle_type") == "heavy_cargo"
    assert root.find("./flows/flow").get("origin") == "vertiport_002"

    from loft.config.loader import get_vehicle_types

    assert get_vehicle_types(str(output))[0]["vehicle_type"] == "heavy_cargo"


# ---------------------------------------------------------------------------
# import-osm
# ---------------------------------------------------------------------------


def test_import_osm_preserves_existing_types_and_stamps_only_the_class(tmp_path: Path) -> None:
    source = tmp_path / "plain.osm"
    output = tmp_path / "imported.osm"
    source.write_text(
        _osm_document(
            nodes=[_node(1, 42.28, -83.74, {"node_type": "vertiport"}), _node(2, 42.29, -83.73, {}), _node(3, 42.30, -83.72, {})],
            ways=[_way(10, [1, 2], {}), _way(11, [2, 3], {})],
        ),
        encoding="utf-8",
    )
    result = run_cli("import-osm", "--input", str(source), "--output", str(output))
    assert result.returncode == 0, result.stderr
    root = ET.parse(output).getroot()
    node_types = [_direct_tags(node).get("node_type") for node in root.findall("node")]
    assert node_types == ["vertiport", "waypoint", "waypoint"]
    for way in root.findall("way"):
        way_tags = _direct_tags(way)
        assert way_tags["way_type"] == "corridor"
        for optional in ("nominal_speed", "geofencing_buffer", "vehicle_access", "direction", "priority_corridor", "corridor_type"):
            assert optional not in way_tags, optional
    for elem in list(root.findall("way")) + list(root.findall("node")):
        tags = _direct_tags(elem)
        for dead in ("airspace", "object_type", "name", "resource_type"):
            assert dead not in tags


# ---------------------------------------------------------------------------
# additional.xml and simulation_config.xml
# ---------------------------------------------------------------------------


def test_write_additional_config_writes_canonical_smoothing_method(tmp_path: Path) -> None:
    for alias, canonical in (("hermite", "catmull_rom"), ("corner_cutting", "chaikin"),
                             ("weighted_bspline", "nurbs"), ("b-spline", "bspline"), ("nurbs", "nurbs")):
        output = tmp_path / f"additional_{alias.replace('-', '_')}.xml"
        write_additional_config(output, smoothing_enabled=True, smoothing_method=alias)
        smoothing = ET.parse(output).getroot().find("network_smoothing")
        assert smoothing is not None
        assert not list(smoothing), "values are attributes, never element text"
        assert smoothing.get("method") == canonical, alias


def test_write_additional_cli_round_trips_every_smoothing_flag(tmp_path: Path) -> None:
    output = tmp_path / "additional.xml"
    result = run_cli(
        "write-additional", "--output", str(output), "--smoothing-enabled",
        "--smoothing-method", "nurbs", "--smoothing-resolution", "70",
        "--smoothing-chaikin-iterations", "3", "--smoothing-tension", "0.1",
        "--smoothing-parameterization", "uniform", "--smoothing-smooth-z",
        "--smoothing-no-clamp-altitude", "--smoothing-include-vertiport-interfaces",
        "--smoothing-no-blend-endpoint-tangents", "--smoothing-way-types", "corridor",
    )
    assert result.returncode == 0, result.stderr
    smoothing = ET.parse(output).getroot().find("network_smoothing")
    assert smoothing.attrib == {
        "enabled": "true", "method": "nurbs", "resolution": "70", "tension": "0.1",
        "parameterization": "uniform", "chaikin_iterations": "3", "smooth_z": "true",
        "clamp_smoothed_altitude": "false", "preserve_vertiport_interfaces": "false",
        "blend_endpoint_tangents": "false", "way_types": "corridor",
    }


def test_write_additional_config_keeps_user_corridor_overrides(tmp_path: Path) -> None:
    output = tmp_path / "additional.xml"
    write_additional_config(output, smoothing_enabled=True, corridor_overrides=[{"corridor_id": "c1", "comm_quality": "0.9"}])
    root = ET.parse(output).getroot()
    corridor = root.find("./corridor_overrides/corridor")
    assert corridor is not None and not list(corridor)
    assert corridor.get("corridor_id") == "c1"

    write_additional_config(output, smoothing_enabled=False)
    root = ET.parse(output).getroot()
    assert root.find("./corridor_overrides/corridor").get("corridor_id") == "c1"
    assert root.find("./vehicle_types") is None

    from loft.config.loader import load_additional_config

    cfg = load_additional_config(str(output))
    assert cfg["corridor_overrides"]["c1"]["comm_quality"] == 0.9


def test_write_simulation_config_relocates_sites_to_the_cns_layer(tmp_path: Path) -> None:
    from loft_edit.infrastructure import read_infrastructure_layer

    network = tmp_path / "refresh_network.osm"
    network.write_text(
        _osm_document(
            nodes=[
                _node(1, 42.28, -83.74, {"node_id": "n1", "node_type": "waypoint", "altitude": "0"}),
                _node(2, 42.29, -83.73, {"node_id": "n2", "node_type": "waypoint", "altitude": "0"}),
                _node(3, 42.285, -83.735, {"node_id": "site_a", "node_type": "comm_site",
                                           "comm_model": "radius_decay", "coverage_radius": "800", "core_radius": "150"}),
            ],
            ways=[_way(10, [1, 2], {"way_type": "corridor", "corridor_id": "c1"})],
        ),
        encoding="utf-8",
    )
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    additional = config_dir / "additional.xml"
    write_additional_config(additional, smoothing_enabled=True)

    write_simulation_config(
        config_dir / "simulation_config.xml",
        network_file=network,
        demand_file=config_dir / "demand_config.xml",
        additional_file=additional,
        output_dir=tmp_path / "export",
    )
    assert ET.parse(additional).getroot().find("network_smoothing").get("enabled") == "true"
    layer = tmp_path / "infrastructure.osm"
    sites = {s["node_id"]: s["tags"] for s in read_infrastructure_layer(layer)}
    assert sites["site_a"]["coverage_radius"] == "800"
    assert sites["site_a"]["core_radius"] == "150"
    assert not [n for n in ET.parse(network).getroot().findall("node") if _direct_tags(n).get("node_id") == "site_a"]

    write_simulation_config(
        config_dir / "simulation_config.xml",
        network_file=network,
        demand_file=config_dir / "demand_config.xml",
        additional_file=additional,
        output_dir=tmp_path / "export",
    )
    preserved = {s["node_id"]: s["tags"] for s in read_infrastructure_layer(layer)}
    assert preserved["site_a"]["core_radius"] == "150"
    config_root = ET.parse(config_dir / "simulation_config.xml").getroot()
    assert (input_option(config_root, "infrastructure_file") or "").endswith("infrastructure.osm")


def test_write_sim_config_cli_honours_the_mode_and_output_flags(tmp_path: Path) -> None:
    network = tmp_path / "net.osm"
    network.write_text(
        _osm_document(
            nodes=[
                _node(1, 42.28, -83.74, {"node_id": "vp1", "node_type": "vertiport", "altitude": "0"}),
                _node(2, 42.29, -83.73, {"node_id": "vp2", "node_type": "vertiport", "altitude": "0"}),
            ],
            ways=[_way(10, [1, 2], {"way_type": "corridor", "corridor_id": "c1"})],
        ),
        encoding="utf-8",
    )
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    additional = config_dir / "additional.xml"
    write_additional_config(additional)
    write_demand_config(config_dir / "demand_config.xml", [])
    result = run_cli(
        "write-sim-config", "--output", str(config_dir / "simulation_config.xml"),
        "--network", str(network), "--demand", str(config_dir / "demand_config.xml"),
        "--additional", str(additional), "--output-dir", str(tmp_path / "out"),
        "--mode", "4d_volume", "--total-duration", "1200", "--step", "0.5",
        "--outputs", "summary_output,preflight_schedule",
    )
    assert result.returncode == 0, result.stderr
    root = ET.parse(config_dir / "simulation_config.xml").getroot()
    assert root.find("./time/total_duration").get("value") == "1200"
    assert root.find("./time/step").get("value") == "0.5"
    assert {row.tag for row in root.findall("./output/*")} == {"summary_output", "preflight_schedule"}
    strategy = ET.parse(config_dir / "operation_strategy.xml").getroot()
    assert strategy.find("strategic").get("model") == "4d_volume"


# ---------------------------------------------------------------------------
# Geometry: the editor's preview is the simulator's kernel
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_tag",
    [("node_type", "merge"), ("altitude", "100garbage"), ("smoothing_weight", "-1"), ("smoothing_anchor", "yes")],
    ids=["node_type=merge", "altitude=100garbage", "smoothing_weight=-1", "smoothing_anchor=yes"],
)
def test_editor_geometry_uses_same_strict_node_contract(tmp_path: Path, bad_tag) -> None:
    from loft_edit.geometry import load_corridor_geometries

    key, value = bad_tag
    node2_tags = {"node_id": "n2", "node_type": "waypoint", "altitude": "100", key: value}
    network = tmp_path / f"bad_node_{key}.osm"
    network.write_text(
        _osm_document(
            nodes=[_node(1, 42.28, -83.74, {"node_id": "n1", "node_type": "waypoint", "altitude": "0"}), _node(2, 42.29, -83.73, node2_tags)],
            ways=[_way(10, [1, 2], {"corridor_id": "c1", "way_type": "corridor"})],
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_corridor_geometries(network)


def test_editor_smoothing_preview_uses_simulator_kernel() -> None:
    from loft.core.smoothing import smooth_path

    from loft_edit.geometry import _smooth_points

    points = [(0.0, 0.0, 10.0), (50.0, 10.0, 20.0), (100.0, 0.0, 30.0), (150.0, 40.0, 30.0)]
    cfg = {"method": "corner_cutting", "chaikin_iterations": 2, "resolution": 5.0}
    expected = smooth_path(points, method="chaikin", smooth_z=False, chaikin_iterations=2,
                           resolution=5.0, parameterization="centripetal", clamp_smoothed_altitude=True)
    assert _smooth_points(list(points), True, cfg) == expected


def test_smoothing_rejects_the_removed_resolution_knobs() -> None:
    from loft_edit.geometry import _should_smooth, _smooth_points

    points = [(0.0, 0.0, 10.0), (50.0, 10.0, 20.0), (100.0, 0.0, 30.0)]
    for removed in ("num_points", "samples_per_segment"):
        with pytest.raises(ValueError, match=removed):
            _smooth_points(list(points), True, {"method": "catmull_rom", removed: 40})
    entity = SimpleNamespace(points=list(points), way_type="corridor")
    with pytest.raises(ValueError, match="corridor_types"):
        _should_smooth(entity, {"corridor_types": "priority"})
    assert _should_smooth(entity, {"way_types": "corridor"})
    assert not _should_smooth(entity, {"way_types": "vertiport_terminal"})


def test_an_additional_config_is_read_as_attributes_never_as_element_text(tmp_path: Path) -> None:
    from loft_edit.geometry import read_additional_config, smoothing_enabled

    attribute_style = tmp_path / "additional.xml"
    write_additional_config(attribute_style, smoothing_enabled=True, resolution=12.5)
    cfg = read_additional_config(attribute_style)
    section = cfg["network_smoothing"]
    assert section["enabled"] is True
    assert section["resolution"] == 12.5
    assert smoothing_enabled(cfg) is True
    assert cfg != {"network_smoothing": ""}

    nested = tmp_path / "nested.xml"
    nested.write_text("<additional><network_smoothing><enabled>true</enabled></network_smoothing></additional>", encoding="utf-8")
    with pytest.raises(ValueError, match="attributes"):
        read_additional_config(nested)
    assert read_additional_config(None) == {}
    assert smoothing_enabled({}) is False


def test_export_smoothing_preview_cli_writes_a_preview_layer(tmp_path: Path) -> None:
    network = tmp_path / "net.osm"
    network.write_text(
        _osm_document(
            nodes=[
                _node(1, 42.28, -83.74, {"node_id": "vp1", "node_type": "vertiport", "altitude": "0"}),
                _node(2, 42.285, -83.735, {"node_id": "w1", "node_type": "waypoint", "altitude": "30"}),
                _node(3, 42.29, -83.72, {"node_id": "vp2", "node_type": "vertiport", "altitude": "0"}),
            ],
            ways=[_way(10, [1, 2, 3], {"way_type": "corridor", "corridor_id": "c1"})],
        ),
        encoding="utf-8",
    )
    additional = tmp_path / "additional.xml"
    write_additional_config(additional, smoothing_enabled=True)
    output = tmp_path / "preview.osm"
    result = run_cli("export-smoothing-preview", "--network", str(network), "--additional", str(additional), "--output", str(output))
    assert result.returncode == 0, result.stderr
    assert "Geometry mode: smoothed" in result.stdout
    preview = ET.parse(output).getroot()
    assert preview.findall("way")
    assert all(_direct_tags(w).get("loft_geometry_mode") == "smoothed" for w in preview.findall("way"))


# ---------------------------------------------------------------------------
# An OD flow's single explicit route
# ---------------------------------------------------------------------------


def _sample_route_with_endpoints() -> dict:
    network = REPO_ROOT / "examples" / "sample_demo" / "network" / "airspace_network.osm"
    resolver = load_route_resolver(network)
    record = next(r for r in resolver["route_records"] if r.get("route_id"))
    entry = resolve_route_demand_entry(f"{record['route_id']}:5", resolver)
    return {"network": network, **entry}


def test_an_od_entry_with_one_route_writes_it_as_routes(tmp_path: Path) -> None:
    """The JOSM Demand Matrix dialog emits ``route=<id>`` for a single route.

    ``route`` is the PATH attribute of a route flow, and a flow with both
    origin/destination and route is a load error, so the writer used to drop
    it - leaving routing_mode="route" with no candidate, a flow the simulator
    then discards at run time. It is carried over to ``routes`` instead.
    """
    from loft.config.loader import load_demand_config

    route = _sample_route_with_endpoints()
    output = tmp_path / "demand_config.xml"
    # Exactly the entry shape DemandMatrixDialog builds for one route.
    entry = (
        f"{route['origin']}->{route['destination']}:5|flow_id=od_route"
        f"|arrival_model=poisson|arrival_rate_per_hour=5"
        f"|routing_mode=route|route={route['route']}"
    )
    result = run_cli("write-demand", "--output", str(output),
                     "--network", str(route["network"]), f"--od={entry}")
    assert result.returncode == 0, result.stdout + result.stderr
    flow = ET.parse(output).getroot().find("./flows/flow")
    assert flow is not None
    assert flow.get("origin") == route["origin"]
    assert flow.get("destination") == route["destination"]
    assert flow.get("routing_mode") == "route"
    assert flow.get("routes") == route["route"]
    assert flow.get("route") is None, "route is the route-flow path attribute"
    # And the simulator's own loader reads it as an OD flow with that route.
    cfg = load_demand_config(str(output))
    rows = cfg["flows"]["flow"]
    rows = rows if isinstance(rows, list) else [rows]
    assert rows[0]["routes"] == route["route"]


def test_an_od_entry_naming_route_and_routes_is_refused(tmp_path: Path) -> None:
    output = tmp_path / "demand_config.xml"
    result = run_cli(
        "write-demand", "--output", str(output),
        "--od=VERTIPORT_A->VERTIPORT_B:5|routing_mode=route|route=R1|routes=R2,R3",
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert "both route and routes" in result.stderr
    assert not output.exists()
    with pytest.raises(ValueError, match="route_distribution"):
        write_demand_config(output, [{
            "origin": "VERTIPORT_A", "destination": "VERTIPORT_B", "rate_per_hour": 5,
            "options": {"route": "R1", "route_distribution": "R2:1"},
        }])
    assert not output.exists()


# ---------------------------------------------------------------------------
# Manifests never carry an absolute path
# ---------------------------------------------------------------------------


def test_a_manifest_names_the_schema_without_an_absolute_path(monkeypatch, tmp_path: Path) -> None:
    """A non-editable install keeps package data in site-packages, outside the
    repository. The manifest then names the package-relative resource, never
    an absolute path that would carry the user's profile directory into every
    exported package."""
    from loft_edit import paths

    assert paths.package_data_reference(paths.SCHEMA_JSON) == (
        "src/loft_edit/resources/schema/airspace_schema.json"
    )
    monkeypatch.setattr(paths, "REPO_ROOT", tmp_path / "elsewhere")
    value = paths.package_data_reference(paths.SCHEMA_JSON)
    assert value == "loft_edit/resources/schema/airspace_schema.json"
    assert not Path(value).is_absolute()


# ---------------------------------------------------------------------------
# self-test
# ---------------------------------------------------------------------------


def test_self_test_writes_nothing_into_the_package(tmp_path: Path) -> None:
    """The compile check runs in memory, so a read-only install passes it and
    no .pyc lands beside the sources."""
    import os

    package = REPO_ROOT / "src" / "loft_edit"

    def compiled() -> dict[str, int]:
        return {str(path): path.stat().st_mtime_ns for path in package.rglob("*.pyc")}

    before = compiled()
    result = run_cli("self-test", env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Self-test passed." in result.stdout
    assert compiled() == before
    source = (package / "cli.py").read_text(encoding="utf-8")
    body = source[source.index("def command_self_test("):]
    body = body[:body.index("\ndef ")]
    assert "import compileall" not in body and "compile_dir(" not in body
