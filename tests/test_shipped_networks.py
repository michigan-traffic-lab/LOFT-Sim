"""The shipped networks and the old-editor fixture use only current tags."""

from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET


REPO_ROOT = Path(__file__).resolve().parents[1]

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


def _tags(element: ET.Element) -> dict[str, str]:
    return {tag.get("k", ""): tag.get("v", "") for tag in element.findall("tag")}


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
