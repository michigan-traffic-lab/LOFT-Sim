"""examples/sample_demo: the one maintained scenario, and its builder."""

from __future__ import annotations

import hashlib
import json
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from loft_edit.contract import INFRASTRUCTURE_SITE_NODE_TYPES, ROUTE_RELATION_TYPE
from loft_edit.paths import DEFAULT_SAMPLE_NETWORK
from tests.conftest import REPO_ROOT, SAMPLE, dev_tool, input_option


def _tags(element: ET.Element) -> dict[str, str]:
    return {tag.get("k", ""): tag.get("v", "") for tag in element.findall("tag")}


def _hash_tree(root: Path) -> dict[str, str]:
    """Every file under *root*, by relative path, hashed on bytes.

    Bytes, not parsed content: a serialization change, a line-ending change and
    an id change are all changes, and the committed file is what the next reader
    gets.
    """
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _node_ids(network: Path) -> list[str]:
    return [
        str(node.get("id"))
        for node in ET.parse(network).getroot().findall("node")
    ]


def _sample_copy(tmp_path: Path) -> Path:
    """A private copy of the sample to regenerate into.

    NEVER the tracked one. ``tests/conftest.py`` fails the whole session if a
    test rewrites anything under ``examples/``, and it is right to: a green
    suite that leaves the sample rewritten in somebody else's serialization is
    how an unreviewed change reaches a commit. The copy keeps the folder name,
    because ``operation_strategy.xml`` names its ``strategy_id`` after it.
    """
    destination = tmp_path / "sample_demo"
    shutil.copytree(SAMPLE, destination)
    return destination


def test_regenerating_the_sample_twice_in_one_process_is_byte_identical(
    tmp_path: Path,
) -> None:
    """Two builds, one process, identical bytes - ids included.

    An id that walks is the signature of an allocator seeded from state the
    previous run left behind. Running TWICE IN ONE PROCESS is the part that
    matters: a fresh interpreter per run re-imports the module and resets every
    module-level default, so cross-process runs cannot see in-process
    carry-over at all.
    """
    build_sample_demo = dev_tool("build_sample_demo")

    sample = _sample_copy(tmp_path)

    build_sample_demo.build(sample)
    first = _hash_tree(sample)
    first_ids = _node_ids(sample / "network" / "airspace_network.osm")

    build_sample_demo.build(sample)
    second = _hash_tree(sample)
    second_ids = _node_ids(sample / "network" / "airspace_network.osm")

    changed = sorted(name for name in first if first[name] != second.get(name))
    assert not changed, f"the second build rewrote: {changed}"
    assert set(first) == set(second)
    assert first_ids == second_ids
    # 54 waypoints, 4 vertiports, 1 intersection, 1 diverging point and 4
    # contingency landing sites. The CNS sites are NOT here: they live on
    # network/infrastructure.osm.
    assert len(first_ids) == 64
    assert len(set(first_ids)) == 64, "duplicate OSM node ids"

    # And a THIRD build, because a drift of one per run is invisible to any check
    # that only ever compares two.
    build_sample_demo.build(sample)
    assert _hash_tree(sample) == second
    assert _node_ids(sample / "network" / "airspace_network.osm") == first_ids


def test_the_committed_sample_is_exactly_what_the_builder_emits(
    tmp_path: Path,
) -> None:
    """The freshness gate, as a test that always runs.

    The committed sample is the truth: the simulator's own
    ``example/scenarios/sample_demo`` is its import, and the simulator's golden
    tests fingerprint the run it produces. So the builder has to reproduce it
    byte for byte - the JOSM-saved layers in JOSM's serialization, the config
    documents through the editor writers - and this names the file that
    drifted instead of printing a diff.
    """
    build_sample_demo = dev_tool("build_sample_demo")

    sample = _sample_copy(tmp_path)
    committed = _hash_tree(sample)
    build_sample_demo.build(sample)
    regenerated = _hash_tree(sample)

    stale = sorted(
        name for name in committed if committed[name] != regenerated.get(name)
    )
    assert not stale, (
        "the committed sample is not what the builder emits; regenerate with "
        f"'python dev-tools/build_sample_demo.py': {stale}"
    )
    # The guard cannot pass by comparing nothing: these are the files the builder
    # actually writes, and every one of them must have been present to compare.
    for written in (
        "network/airspace_network.osm",
        "network/infrastructure.osm",
        "config/demand_config.xml",
        "config/additional.xml",
        "config/simulation_config.xml",
        "config/operation_strategy.xml",
        "scenario.json",
    ):
        assert written in committed, written
        assert written in regenerated, written


def test_the_builder_treats_a_landing_site_as_an_airspace_node(tmp_path: Path) -> None:
    """``cont_site`` ends in ``_site`` and is NOT a CNS site.

    The builder used to decide "CNS site" by suffix, so a rebuild deleted the
    four contingency landing sites from the network (and the test suite
    asserted that nothing ending in ``_site`` may be on the network layer -
    the same wrong rule). The predicate is the simulator's own
    INFRASTRUCTURE_SITE_NODE_TYPES.
    """
    build_sample_demo = dev_tool("build_sample_demo")
    sample = _sample_copy(tmp_path)
    build_sample_demo.build(sample)
    network = ET.parse(sample / "network" / "airspace_network.osm").getroot()
    landing_sites = [
        _tags(node) for node in network.findall("node")
        if _tags(node).get("node_type") == "cont_site"
    ]
    assert len(landing_sites) == 4
    for tags in landing_sites:
        assert tags["vehicle_access"] == "all"
        assert tags["max_landing_rate_per_hour"] == "10"
        assert tags["altitude"]
    assert "cont_site" not in INFRASTRUCTURE_SITE_NODE_TYPES


def test_sample_demo_is_the_editor_default() -> None:
    assert DEFAULT_SAMPLE_NETWORK == SAMPLE / "network" / "airspace_network.osm"
    scenario = json.loads((SAMPLE / "scenario.json").read_text(encoding="utf-8"))
    assert scenario["default_example"] is True
    assert scenario["map_mode"] == "real_world"
    assert scenario["files"]["infrastructure"] == "network/infrastructure.osm"
    # No path from a previous checkout layout, and nothing absolute.
    text = (SAMPLE / "scenario.json").read_text(encoding="utf-8")
    assert "airspace_editor_ide" not in text
    assert "workspace/" not in text
    for value in (scenario["schema"], *scenario["josm"].values()):
        assert not Path(value).is_absolute(), value
        assert (REPO_ROOT / value).is_file(), value


def test_sample_demo_preserves_compact_topology_and_uses_current_ids() -> None:
    root = ET.parse(SAMPLE / "network" / "airspace_network.osm").getroot()
    nodes = root.findall("node")
    ways = root.findall("way")
    relations = root.findall("relation")
    node_tags = [_tags(node) for node in nodes]

    assert len(ways) == 18
    assert sum(tags.get("node_type") == "vertiport" for tags in node_tags) == 4
    assert sum(tags.get("node_type") == "intersection" for tags in node_tags) == 1
    assert sum(tags.get("node_type") == "diverging_point" for tags in node_tags) == 1
    assert sum(tags.get("node_type") == "cont_site" for tags in node_tags) == 4
    assert len(relations) == 6

    for element in [*nodes, *ways, *relations]:
        assert not (
            {"name", "object_id", "object_type", "resource_type", "airspace"}
            & _tags(element).keys()
        )


def test_sample_demo_demand_is_one_flows_list_covering_all_builtin_uavs() -> None:
    """Demand is a single SUMO-style <flows> list of attribute rows.

    A route flow declares its path with `route` ALONE: the route already
    carries its endpoints, and the simulator rejects a flow that declares its
    path both ways. `route` REFERENCES the route relation, whose own identity
    tag is still route_id.
    """
    network = ET.parse(SAMPLE / "network" / "airspace_network.osm").getroot()
    route_ids = {
        _tags(relation)["route_id"]
        for relation in network.findall("relation")
        if _tags(relation).get("type") == ROUTE_RELATION_TYPE
    }
    demand = ET.parse(SAMPLE / "config" / "demand_config.xml").getroot()
    assert demand.find("od_demand") is None
    assert demand.find("route_demand") is None
    flows = demand.findall("./flows/flow")
    assert flows

    for flow in flows:
        assert not list(flow), "a flow row carries values as attributes only"
        assert flow.get("origin") is None
        assert flow.get("destination") is None

    assert {flow.get("route") for flow in flows} == route_ids
    # flow_id is functional and unique, and IDENTITY LEADS: when a row authors
    # a flow_id it is the row's first attribute, ahead of the path.
    flow_ids = [flow.get("flow_id") for flow in flows]
    assert all(flow_ids) and len(set(flow_ids)) == len(flow_ids)
    for flow in flows:
        assert next(iter(flow.attrib)) == "flow_id", flow.attrib
    assert {flow.get("vehicle_type") for flow in flows} == {
        "quadrotor",
        "fixed_wing",
        "hybrid",
    }
    assert {flow.get("priority_class") for flow in flows} >= {"regular", "medical"}
    # Evenly spaced arrivals are the `uniform` MODEL; `period` is a parameter
    # key, so no word does double duty.
    assert "uniform" in {flow.get("arrival_model") for flow in flows}
    assert "period" not in {flow.get("arrival_model") for flow in flows}
    for flow in flows:
        sources = {
            key
            for key in ("arrival_rate", "arrival_rate_per_hour", "period", "probability", "count")
            if flow.get(key)
        }
        assert len(sources) == 1, f"{flow.get('flow_id')} has {sources}"

    # The two singleton blocks the document used to open with are retired.
    assert demand.find("traffic") is None
    assert demand.find("demand_defaults") is None
    assert {child.tag for child in demand} <= {"flows", "vTypes"}


def test_sample_demo_cns_sites_live_on_the_infrastructure_layer() -> None:
    """CNS sites are geographic objects on their own .osm layer.

    The airspace network carries ZERO infrastructure content - judged by the
    simulator's site node types, not by a ``_site`` suffix, because a
    contingency landing site is an airspace node that legitimately ends in
    ``_site``.
    """
    network = ET.parse(SAMPLE / "network" / "airspace_network.osm").getroot()
    for tags in map(_tags, network.findall("node")):
        assert tags.get("node_type", "") not in INFRASTRUCTURE_SITE_NODE_TYPES, tags

    layer = SAMPLE / "network" / "infrastructure.osm"
    assert layer.is_file()
    sites = {
        tags["node_id"]: tags
        for tags in map(_tags, ET.parse(layer).getroot().findall("node"))
    }
    assert {tags["node_type"] for tags in sites.values()} == {
        "comm_site",
        "nav_site",
        "surv_site",
    }
    for tags in sites.values():
        assert len(tags) > 5, tags
        assert tags["coverage_radius"]
        for key in tags:
            assert not key.endswith(
                ("_m", "_s", "_hz", "_db", "_dbm", "_mps", "_bits", "_symbols")
            ), key

    additional = ET.parse(SAMPLE / "config" / "additional.xml").getroot()
    for retired in ("communication_sites", "navigation_sites", "surveillance_sites"):
        assert additional.find(retired) is None


def test_sample_demo_simulation_config_uses_current_sidecars() -> None:
    root = ET.parse(SAMPLE / "config" / "simulation_config.xml").getroot()
    assert root.find("strategic_planning") is None
    assert root.find("tactical") is None
    inputs = root.find("input")
    assert inputs is not None
    # simulation_config.xml is LOFT-Sim's .sumocfg, the ONE option-style
    # document: a section GROUPS and carries no attributes of its own, and each
    # setting is a child element with its value in a `value` attribute.
    assert list(inputs), "<input> is a section of option children"
    assert not inputs.attrib, inputs.attrib
    assert input_option(root, "network_file") == "../network/airspace_network.osm"
    assert input_option(root, "additional_file") == "additional.xml"
    assert input_option(root, "operation_strategy_file") == "operation_strategy.xml"
    assert input_option(root, "infrastructure_file") == "../network/infrastructure.osm"
    assert root.find("uncertainty") is None
    time_element = root.find("time")
    assert not time_element.attrib, time_element.attrib
    assert {option.tag for option in time_element} <= {
        "begin", "step", "end", "total_duration"
    }
    for option in time_element:
        assert option.get("value") is not None, option.tag

    rows = root.findall("./output/*")
    assert rows
    kinds = {row.tag for row in rows}
    assert {
        "summary_output", "fcd_output", "tripinfo_output", "corridor_output"
    } <= kinds
    assert not root.findall("./output/file")
    for row in rows:
        assert row.get("file")
        assert row.get("kind") is None
        assert row.get("path") is None
        assert "interval_s" not in row.attrib
        assert "separation_threshold_m" not in row.attrib
    assert root.find("./output/tripinfo_output").get("interval") is None
    assert root.find("./output/summary_output").get("interval")


def test_sample_demo_operation_strategy_is_attribute_style() -> None:
    root = ET.parse(SAMPLE / "config" / "operation_strategy.xml").getroot()
    assert root.get("schema_version") == "2.0"
    assert root.get("strategy_id")
    defaults = root.find("./tactical/defaults")
    assert defaults is not None
    assert not list(defaults)
    assert defaults.get("corridor_model") == "newell"
    for row in root.findall("./tactical/class_defaults/class"):
        assert row.get("name")
        assert not list(row)


def test_sample_demo_carries_one_live_vehicle_type_override() -> None:
    """The demo shows the vehicle-type case a scenario actually reaches for.

    "Live" is the part worth testing. The failure mode this project keeps
    hitting is a value that is parsed and then ignored, so this checks that the
    row reaches the simulator's registry, changes exactly what it names, leaves
    every other field of the profile alone, and that what it names is READ by
    a model. Reaching the registry is not enough: the row used to set ``mass``
    and ``payload``, which change neither motion nor energy in the simulator
    yet, so the example changed nothing a run could show. ``hover_power`` and
    ``climb_power_coeff`` are inputs to the energy model: a hybrid carrying the
    heavier cold-chain box draws more power to hover and to climb.
    """
    from copy import deepcopy

    from loft.config.loader import get_vehicle_types
    from loft.models import (
        PERFORMANCE_PROFILE_KEYS,
        VehicleState,
        get_vehicle_profile,
        register_vehicle_types,
    )
    from loft.models.vehicle import BUILTIN_VEHICLE_PROFILES
    from loft.performance import VehiclePerformanceModel

    demand = SAMPLE / "config" / "demand_config.xml"
    rows = get_vehicle_types(str(demand))
    assert len(rows) == 1, "one row: the point is that the short case is short"
    row = rows[0]

    assert row["vehicle_type"] == "hybrid"
    assert row["vehicle_type"] in BUILTIN_VEHICLE_PROFILES
    overridden = set(row) - {"vehicle_type", "label"}
    # Two energy-model fields and nothing else; the full set lives in the docs.
    assert overridden == {"hover_power", "climb_power_coeff"}
    assert overridden <= PERFORMANCE_PROFILE_KEYS
    assert float(row["hover_power"]) == 3000.0
    assert float(row["climb_power_coeff"]) == 440.0

    document = ET.parse(demand).getroot()
    flown = {flow.get("vehicle_type") for flow in document.iter("flow")}
    assert row["vehicle_type"] in flown

    builtin = deepcopy(BUILTIN_VEHICLE_PROFILES[row["vehicle_type"]])
    for field in overridden:
        # Raised, not merely changed: the box is heavier than the built-in's.
        assert float(row[field]) > builtin["performance"][field]

    # A hybrid hovering, and one climbing at 2 m/s with no forward airspeed.
    hover = VehicleState(vehicle_type="hybrid", flight_mode="hover")
    climb = VehicleState(
        vehicle_type="hybrid", flight_mode="climb", vertical_speed_air=2.0
    )
    builtin_hover_w = builtin["performance"]["hover_power"]
    builtin_climb_w = builtin_hover_w + builtin["performance"]["climb_power_coeff"] * 2.0

    snapshot = deepcopy(BUILTIN_VEHICLE_PROFILES)
    try:
        register_vehicle_types(rows, source=str(demand))
        active = get_vehicle_profile(row["vehicle_type"])
        for field in overridden:
            assert active["performance"][field] == pytest.approx(float(row[field]))
        assert set(active["performance"]) == set(builtin["performance"])
        for field in set(builtin["performance"]) - overridden:
            assert active["performance"][field] == builtin["performance"][field], field
        assert active["dynamics"] == builtin["dynamics"]

        # And it takes effect: the energy model a hybrid flies with reads both
        # values, so the same hover and the same climb cost more power.
        model = VehiclePerformanceModel(vehicle_type="hybrid")
        assert model.hover_power == 3000.0
        assert model.climb_power_coeff == 440.0
        assert model.instantaneous_power(hover) == pytest.approx(3000.0)
        assert model.instantaneous_power(climb) == pytest.approx(3000.0 + 440.0 * 2.0)
        assert model.instantaneous_power(hover) > builtin_hover_w
        assert model.instantaneous_power(climb) > builtin_climb_w
    finally:
        # The registry is process-global; leave it as found for later tests.
        from loft.models import vehicle

        vehicle.VEHICLE_PROFILES.clear()
        vehicle.VEHICLE_PROFILES.update(snapshot)


def test_the_generated_demand_document_explains_the_other_vtype_case() -> None:
    text = (SAMPLE / "config" / "demand_config.xml").read_text(encoding="utf-8")
    assert "<vTypes>" in text
    assert "EXISTING" in text and "NEW" in text
    assert "demand-config.md" in text


def test_the_sample_ships_its_basemap() -> None:
    """The Ann Arbor extract is part of the example, not a download step."""
    basemap = SAMPLE / "network" / "ann_arbor_north_campus.osm"
    assert basemap.is_file()
    assert basemap.stat().st_size > 1_000_000
    root = ET.parse(SAMPLE / "config" / "simulation_config.xml").getroot()
    assert input_option(root, "background_osm_file") == "../network/ann_arbor_north_campus.osm"


def test_the_sample_network_has_no_stray_geometry() -> None:
    """Every corridor of the default example reaches a vertiport.

    Stray test waypoints (n0, n1, n2) or bare corridors in the sample would
    make a new user's first validate report LOFT-V-H29 warnings, and the
    sample would stop matching the simulator's example/scenarios/sample_demo,
    which is its import.
    """
    from loft_edit import validation

    network = SAMPLE / "network" / "airspace_network.osm"
    report = validation.build_report(network, None)
    assert report["graph_report"]["isolated_corridors"] == []
    assert not [m for m in report["tag_report"]["messages"] if m["check_id"] == "LOFT-V-H29"]
    node_ids = {
        tag.get("v")
        for node in ET.parse(network).getroot().findall("node")
        for tag in node.findall("tag") if tag.get("k") == "node_id"
    }
    assert not {"n0", "n1", "n2"} & node_ids


def test_the_simulator_copy_of_the_sample_is_this_project() -> None:
    """``example/scenarios/sample_demo`` in the repository root is this project's import.

    The network, the CNS layer, the demand, the operation strategy and the
    additional file are the same documents in both places, and both use the
    same base map. Only ``simulation_config.xml`` differs, because the shipped
    scenario points at the shared base map and its own output folder.
    """
    from loft_edit.contract import SIMULATOR_ROOT

    if SIMULATOR_ROOT is None:
        pytest.skip("no simulator checkout is pinned")
    imported = SIMULATOR_ROOT / "example" / "scenarios" / "sample_demo"
    if not imported.is_dir():
        pytest.skip("the pinned simulator checkout does not ship the sample scenario")

    def text(path: Path) -> bytes:
        return path.read_bytes().replace(b"\r\n", b"\n")

    for relative in (
        "config/additional.xml",
        "config/demand_config.xml",
        "config/operation_strategy.xml",
        "network/airspace_network.osm",
        "network/infrastructure.osm",
    ):
        assert text(SAMPLE / relative) == text(imported / relative), relative
    assert text(SAMPLE / "network" / "ann_arbor_north_campus.osm") == text(
        SIMULATOR_ROOT / "example" / "basemap" / "ann_arbor_north_campus.osm"
    )
