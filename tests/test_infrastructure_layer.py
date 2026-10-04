"""The CNS infrastructure layer: semantic ids only, minimal authoring, one
study-area extent, and the simulator reads it directly."""

from __future__ import annotations

import contextlib
import io
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from loft_edit.contract import ROUTE_RELATION_TYPE, SITE_NODE_TYPE_DIMENSIONS, airspace_network_class
from loft_edit.geometry import network_to_air_route_osm
from loft_edit.infrastructure import (
    NETWORK_FILE_NAME,
    derive_support_summary,
    normalize_site_tags,
    read_infrastructure_layer,
    resolve_layer_bounds,
    write_infrastructure_layer,
)
from loft_edit.writers import write_additional_config, write_simulation_config
from tests.conftest import SAMPLE, input_option

RAW_NODE_A = "-918273645"
RAW_NODE_B = "-918273646"
RAW_WAY = "-817263544"
RAW_ROUTE = "-716253443"
RAW_INFRASTRUCTURE = "-514233240"


def _tag(parent: ET.Element, key: str, value: str) -> None:
    ET.SubElement(parent, "tag", {"k": key, "v": value})


def _write_network(path: Path) -> None:
    root = ET.Element("osm", {"version": "0.6", "generator": "semantic-id-test"})
    ET.SubElement(root, "bounds", {"minlat": "42.27", "minlon": "-83.75", "maxlat": "42.30", "maxlon": "-83.71"})
    first = ET.SubElement(root, "node", {"id": RAW_NODE_A, "lat": "42.28", "lon": "-83.74", "version": "1"})
    for key, value in {"node_id": "VP-ALPHA", "node_type": "vertiport", "altitude": "0", "pad_count": "2"}.items():
        _tag(first, key, value)
    second = ET.SubElement(root, "node", {"id": RAW_NODE_B, "lat": "42.29", "lon": "-83.72", "version": "1"})
    for key, value in {"node_id": "VP-BRAVO", "node_type": "vertiport", "altitude": "0", "pad_count": "2"}.items():
        _tag(second, key, value)
    way = ET.SubElement(root, "way", {"id": RAW_WAY, "version": "1"})
    ET.SubElement(way, "nd", {"ref": RAW_NODE_A})
    ET.SubElement(way, "nd", {"ref": RAW_NODE_B})
    for key, value in {"corridor_id": "CORRIDOR-ALPHA", "way_type": "corridor", "nominal_speed": "9",
                       "geofencing_buffer": "40", "vehicle_access": "all"}.items():
        _tag(way, key, value)
    relation = ET.SubElement(root, "relation", {"id": RAW_ROUTE, "version": "1"})
    ET.SubElement(relation, "member", {"type": "way", "ref": RAW_WAY, "role": ""})
    for key, value in {"type": ROUTE_RELATION_TYPE, "route_id": "ROUTE-ALPHA"}.items():
        _tag(relation, key, value)
    ET.indent(root, space="  ")
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def _write_infrastructure_layer(network: Path, sites: list[dict[str, str]]) -> Path:
    layer = network.parent / "infrastructure.osm"
    root = ET.Element("osm", {"version": "0.6", "generator": "semantic-id-test"})
    for index, site in enumerate(sites):
        raw_id = str(site.pop("__raw_id__", -514233240 - index))
        node = ET.SubElement(root, "node", {"id": raw_id, "lat": site.pop("__lat__", "42.285"),
                                            "lon": site.pop("__lon__", "-83.730"), "version": "1"})
        for key, value in site.items():
            _tag(node, key, value)
    ET.indent(root, space="  ")
    ET.ElementTree(root).write(layer, encoding="utf-8", xml_declaration=True)
    return layer


def test_route_export_uses_only_semantic_ids(tmp_path: Path) -> None:
    network = tmp_path / "network.osm"
    _write_network(network)
    export = network_to_air_route_osm(network, prefer_routes=True)
    tags = {t.get("k"): t.get("v") for t in ET.fromstring(export.text).find("way").findall("tag")}
    assert tags["route_id"] == "ROUTE-ALPHA"
    assert RAW_ROUTE not in export.text


def test_infrastructure_layer_uses_node_id_and_never_exports_private_ids(tmp_path: Path) -> None:
    network = tmp_path / "airspace_network.osm"
    _write_network(network)
    layer = _write_infrastructure_layer(network, [{
        "__raw_id__": RAW_INFRASTRUCTURE, "node_type": "surv_site", "node_id": "SURV-SITE",
        "surv_model": "radius_decay", "coverage_radius": "5000", "core_radius": "5000",
        "max_quality": "0.9", "min_quality": "0.5",
    }])
    assert RAW_INFRASTRUCTURE not in json.dumps([s["tags"] for s in read_infrastructure_layer(layer)], sort_keys=True)
    additional = tmp_path / "additional.xml"
    write_additional_config(additional, network_file=network)
    additional_text = additional.read_text(encoding="utf-8")
    assert RAW_INFRASTRUCTURE not in additional_text and "surveillance_sites" not in additional_text
    support = derive_support_summary(network, additional)
    serialized = json.dumps(support, sort_keys=True)
    assert RAW_INFRASTRUCTURE not in serialized and RAW_WAY not in serialized
    assert support["facilities"] == {"comm": 0, "nav": 0, "surv": 1}
    assert support["corridors"][0]["corridor_id"] == "CORRIDOR-ALPHA"


def test_ppp_2d_sinr_comm_model_treats_same_channel_sites_as_interference(tmp_path: Path) -> None:
    def write_with_channels(directory: Path, first_channel: str, second_channel: str):
        directory.mkdir()
        path = directory / "airspace_network.osm"
        _write_network(path)
        sites = []
        for index, channel in enumerate((first_channel, second_channel)):
            sites.append({
                "__raw_id__": str(-514233241 - index), "node_id": f"COMM-{channel}-{index}",
                "node_type": "comm_site", "comm_model": "ppp_2d_sinr", "transmit_power": "30",
                "path_loss_exponent": "3", "path_loss_constant": "30", "noise_power": "-100",
                "sinr_quality_min": "-5", "sinr_quality_max": "20", "channel_group": channel,
            })
        _write_infrastructure_layer(path, sites)
        additional = directory / "additional.xml"
        write_additional_config(additional, network_file=path)
        return derive_support_summary(path, additional)

    same = write_with_channels(tmp_path / "same", "A", "A")
    split = write_with_channels(tmp_path / "split", "A", "B")
    assert same["facilities"]["comm"] == 2 and split["facilities"]["comm"] == 2
    assert same["base_comm_quality"] < split["base_comm_quality"]
    assert same["base_comm_quality"] <= 0.25 and split["base_comm_quality"] >= 0.70


def test_infrastructure_layer_round_trips_and_normalizes_retired_keys(tmp_path: Path) -> None:
    network = tmp_path / "airspace_network.osm"
    _write_network(network)
    layer = _write_infrastructure_layer(network, [
        {"node_id": "COMM-POINT", "node_type": "communication_site", "comm_model": "ppp_2d_sinr",
         "comm_protocol": "cellular_c2_simplified", "coverage_radius_m": "50000", "transmit_power_dbm": "33",
         "status_link_bandwidth_hz": "20000", "base_latency_s": "0.09", "support_level": "high",
         "infrastructure_type": "communication_site", "support_dimension": "comm", "made_up_key": "42"},
        {"node_id": "NAV-POINT", "node_type": "nav_site", "nav_model": "rtk_single_base", "coverage_radius": "50000",
         "rtk_baseline_midpoint_m": "16000", "rtk_fixed_velocity_error_mps": "0.05", "standalone_velocity_error_mps": "0.50"},
        {"node_id": "SURV-POINT", "node_type": "surv_site", "surveillance_model": "remote_id_network_receiver",
         "coverage_radius": "50000", "remote_id_base_latency_s": "1.3", "source_velocity_error_std_mps": "1.0"},
    ])
    sites = {site["node_id"]: site for site in read_infrastructure_layer(layer)}
    assert set(sites) == {"COMM-POINT", "NAV-POINT", "SURV-POINT"}
    comm = sites["COMM-POINT"]["tags"]
    assert comm["coverage_radius"] == "50000" and comm["transmit_power"] == "33"
    for retired in ("coverage_radius_m", "transmit_power_dbm", "support_level", "infrastructure_type", "support_dimension", "made_up_key"):
        assert retired not in comm
    nav = sites["NAV-POINT"]["tags"]
    assert nav["rtk_baseline_midpoint"] == "16000" and "rtk_fixed_velocity_error" not in nav
    surv = sites["SURV-POINT"]["tags"]
    assert surv["surv_model"] == "remote_id_network_receiver" and "surveillance_model" not in surv

    write_infrastructure_layer(layer, list(sites.values()))
    reread = {site["node_id"]: site["tags"] for site in read_infrastructure_layer(layer)}
    assert reread["COMM-POINT"] == {
        "node_id": "COMM-POINT", "node_type": "comm_site", "comm_model": "ppp_2d_sinr",
        "comm_protocol": "cellular_c2_simplified", "coverage_radius": "50000", "transmit_power": "33",
        "status_link_bandwidth": "20000", "base_latency": "0.09",
    }
    assert "channel_group" not in reread["COMM-POINT"] and "remote_id_d50" not in reread["SURV-POINT"]
    assert reread == {site["node_id"]: site["tags"] for site in read_infrastructure_layer(layer)}


def test_site_writer_never_restamps_a_parameter_the_author_deleted(tmp_path: Path) -> None:
    network = tmp_path / "airspace_network.osm"
    _write_network(network)
    layer = _write_infrastructure_layer(network, [{
        "node_id": "COMM-DELETE", "node_type": "comm_site", "comm_model": "ppp_2d_sinr",
        "coverage_radius": "2600", "transmit_power": "33", "packet_size": "512",
    }])
    sites = read_infrastructure_layer(layer)
    assert sites[0]["tags"]["packet_size"] == "512"
    write_infrastructure_layer(layer, sites)
    assert read_infrastructure_layer(layer)[0]["tags"]["packet_size"] == "512"
    sites = read_infrastructure_layer(layer)
    del sites[0]["tags"]["packet_size"]
    write_infrastructure_layer(layer, sites)
    reread = read_infrastructure_layer(layer)[0]["tags"]
    assert "packet_size" not in reread
    minimal = {"node_id": "S", "node_type": "communication_site", "comm_model": "ppp_2d_sinr"}
    assert normalize_site_tags(minimal) == {"node_id": "S", "node_type": "comm_site", "comm_model": "ppp_2d_sinr"}
    stale = dict(minimal, core_radius="150", transmit_power="33")
    assert normalize_site_tags(stale) == {"node_id": "S", "node_type": "comm_site", "comm_model": "ppp_2d_sinr", "transmit_power": "33"}


def test_minimal_and_materialized_sites_derive_identical_support(tmp_path: Path) -> None:
    authored = [
        {"node_id": "COMM-1", "node_type": "comm_site", "comm_model": "ppp_2d_sinr", "comm_protocol": "cellular_c2_simplified",
         "coverage_radius": "2600", "transmit_power": "33", "path_loss_exponent": "2.8"},
        {"node_id": "NAV-1", "node_type": "nav_site", "nav_model": "rtk_single_base", "coverage_radius": "3000", "rtk_baseline_midpoint": "1800"},
        {"node_id": "SURV-1", "node_type": "surv_site", "surv_model": "remote_id_network_receiver", "coverage_radius": "2600", "remote_id_d50": "1400"},
    ]
    restated = {
        "COMM-1": {"base_latency": "0.08", "blocklength": "300", "channel_group": "default", "channel_load": "0.30",
                   "desired_update_rate": "10", "max_retransmissions": "1", "max_update_rate": "20", "min_link_distance": "10",
                   "min_update_rate": "1", "noise_power": "-100", "packet_size": "512", "path_loss_constant": "30",
                   "retransmission_delay": "0.05", "scheduler_interval": "0.02", "sinr_quality_max": "20",
                   "sinr_quality_min": "-5", "status_link_bandwidth": "20000", "target_packet_error_rate": "0.001"},
        "NAV-1": {"rtk_baseline_transition": "4000", "rtk_correction_quality": "0.95", "rtk_correction_link_quality": "1.0",
                  "rtk_fixed_horizontal_error": "0.05", "standalone_horizontal_error": "2.0", "rtk_fixed_vertical_error": "0.10",
                  "standalone_vertical_error": "3.0", "max_quality": "0.95", "min_quality": "0.20"},
        "SURV-1": {"remote_id_transition": "350", "receiver_availability": "0.99", "backend_success_rate": "0.94",
                   "remote_id_nominal_rate": "2.36", "remote_id_min_update_rate": "0.2", "remote_id_base_latency": "1.2",
                   "remote_id_extra_gap_latency": "1.5", "remote_id_latency_std": "0.8", "source_position_error_std": "5.0",
                   "source_altitude_error_std": "10.0"},
    }

    def build(directory: Path, materialize: bool):
        directory.mkdir()
        path = directory / "airspace_network.osm"
        _write_network(path)
        sites = []
        for index, site in enumerate(authored):
            tags = dict(site)
            if materialize:
                tags.update(restated[site["node_id"]])
            tags["__raw_id__"] = str(-514233251 - index)
            sites.append(tags)
        _write_infrastructure_layer(path, sites)
        additional = directory / "additional.xml"
        write_additional_config(additional, network_file=path)
        return derive_support_summary(path, additional)

    minimal_support = build(tmp_path / "minimal", False)
    full_support = build(tmp_path / "materialized", True)
    minimal_tags = minimal_support.pop("comm_model_tags")
    full_tags = full_support.pop("comm_model_tags")
    assert set(full_tags) - set(minimal_tags)
    assert minimal_support["corridors"]
    assert json.dumps(minimal_support, sort_keys=True) == json.dumps(full_support, sort_keys=True)
    from loft.environment.infrastructure import comm_metrics_from_sinr_db

    sinr = minimal_support["base_comm_sinr_db"]
    assert comm_metrics_from_sinr_db(sinr, minimal_tags) == comm_metrics_from_sinr_db(sinr, full_tags)


def test_coverage_radius_is_required_because_the_simulator_zeroes_the_site(tmp_path: Path) -> None:
    def support_for(directory: Path, tags: dict[str, str]):
        directory.mkdir()
        path = directory / "airspace_network.osm"
        _write_network(path)
        _write_infrastructure_layer(path, [dict(tags)])
        additional = directory / "additional.xml"
        write_additional_config(additional, network_file=path)
        return derive_support_summary(path, additional)

    base = {"node_id": "COMM-RADIUS", "node_type": "comm_site", "comm_model": "radius_decay"}
    without = support_for(tmp_path / "without", base)
    with_radius = support_for(tmp_path / "with", dict(base, coverage_radius="5000"))
    assert without["facilities"]["comm"] == 1 and with_radius["facilities"]["comm"] == 1
    assert without.get("base_comm_quality", 0.0) == 0.0
    assert with_radius["base_comm_quality"] > 0.0


def test_site_node_on_the_network_layer_is_relocated_not_trimmed(tmp_path: Path) -> None:
    network = tmp_path / "airspace_network.osm"
    _write_network(network)
    root = ET.parse(network).getroot()
    site = ET.SubElement(root, "node", {"id": RAW_INFRASTRUCTURE, "lat": "42.285", "lon": "-83.730", "version": "1"})
    for key, value in {"node_id": "STRAY-COMM", "node_type": "comm_site", "comm_model": "ppp_2d_sinr",
                       "coverage_radius": "2600", "transmit_power": "33"}.items():
        _tag(site, key, value)
    ET.indent(root, space="  ")
    ET.ElementTree(root).write(network, encoding="utf-8", xml_declaration=True)

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    additional = config_dir / "additional.xml"
    write_additional_config(additional, network_file=network)
    reread = ET.parse(network).getroot()
    assert not [n for n in reread.findall("node")
                if {t.get("k"): t.get("v") for t in n.findall("tag")}.get("node_type") in SITE_NODE_TYPE_DIMENSIONS]
    layer = network.parent / "infrastructure.osm"
    sites = {s["node_id"]: s["tags"] for s in read_infrastructure_layer(layer)}
    assert sites["STRAY-COMM"]["transmit_power"] == "33"

    config_path = config_dir / "simulation_config.xml"
    write_simulation_config(config_path, network_file=network, demand_file=config_dir / "demand_config.xml",
                            additional_file=additional, output_dir=tmp_path / "export")
    config_root = ET.parse(config_path).getroot()
    assert (input_option(config_root, "infrastructure_file") or "").endswith("infrastructure.osm")
    assert config_root.find("uncertainty") is None


def test_cns_layer_declares_the_network_extent_not_its_own(tmp_path: Path) -> None:
    network = tmp_path / NETWORK_FILE_NAME
    _write_network(network)
    network_box = {k: str(ET.parse(network).getroot().find("bounds").get(k)) for k in ("minlat", "minlon", "maxlat", "maxlon")}
    layer = write_infrastructure_layer(tmp_path / "infrastructure.osm", [{
        "raw_id": "-29001", "lat": "42.2755", "lon": "-83.7480", "node_id": "site_comm_a", "node_type": "comm_site",
        "tags": {"node_id": "site_comm_a", "node_type": "comm_site", "comm_model": "radius_decay", "coverage_radius": "1200"},
    }])
    written = ET.parse(layer).getroot().find("bounds")
    assert {k: str(written.get(k)) for k in network_box} == network_box
    sites = read_infrastructure_layer(layer)
    write_infrastructure_layer(layer, sites)
    assert {k: str(ET.parse(layer).getroot().find("bounds").get(k)) for k in network_box} == network_box
    network.unlink()
    write_infrastructure_layer(layer, read_infrastructure_layer(layer))
    assert {k: str(ET.parse(layer).getroot().find("bounds").get(k)) for k in network_box} == network_box
    fresh = resolve_layer_bounds(tmp_path / "nowhere" / "infrastructure.osm", sites)
    assert fresh is not None and set(fresh) == set(network_box)


def test_the_sample_follows_the_cns_layer_contract() -> None:
    from loft.config.loader import validate_simulation_config
    from loft.environment.infrastructure import load_infrastructure_sites

    network_path = SAMPLE / "network" / "airspace_network.osm"
    layer_path = SAMPLE / "network" / "infrastructure.osm"
    sim_root = ET.parse(SAMPLE / "config" / "simulation_config.xml").getroot()
    assert sim_root.find("./input/infrastructure_support_file") is None
    assert (input_option(sim_root, "infrastructure_file") or "").endswith("infrastructure.osm")

    for node in ET.parse(network_path).getroot().findall("node"):
        tags = {t.get("k"): t.get("v") for t in node.findall("tag")}
        assert tags.get("node_type", "") not in SITE_NODE_TYPE_DIMENSIONS, tags

    site_ids, dimensions = set(), set()
    for node in ET.parse(layer_path).getroot().findall("node"):
        tags = {t.get("k"): t.get("v") for t in node.findall("tag")}
        model_key = {"comm_site": "comm_model", "nav_site": "nav_model", "surv_site": "surv_model"}[tags["node_type"]]
        assert tags.get(model_key) and tags.get("coverage_radius"), tags
        for key, restated in (("packet_size", "512"), ("channel_group", "default"), ("receiver_availability", "0.99")):
            assert tags.get(key) != restated, (tags["node_id"], key)
        site_ids.add(tags["node_id"])
        dimensions.add(tags["node_type"])
    assert len(site_ids) == 3 and dimensions == {"comm_site", "nav_site", "surv_site"}

    report = validate_simulation_config(str(SAMPLE / "config" / "simulation_config.xml"))
    assert report["ok"], report
    network, _buildings, _bounds = airspace_network_class().load_osm(str(network_path))
    document = load_infrastructure_sites(str(layer_path), network)
    assert {site["node_id"] for site in document["sites"]} == site_ids


def test_shipped_networks_carry_only_required_and_authored_attributes_and_load_clean() -> None:
    network_path = SAMPLE / "network" / "airspace_network.osm"
    root = ET.parse(network_path).getroot()
    saw_authored_optional = False
    for way in root.findall("way"):
        tags = {t.get("k"): t.get("v") for t in way.findall("tag")}
        assert tags.get("way_type") and tags.get("corridor_id"), tags
        for retired in ("direction", "priority_corridor", "corridor_type"):
            assert retired not in tags
        assert tags.get("geofencing_buffer") != "40" and tags.get("vehicle_access") != "all"
        saw_authored_optional |= any(tags.get(k) for k in ("nominal_speed", "geofencing_buffer", "vehicle_access"))
    assert saw_authored_optional
    for node in root.findall("node"):
        tags = {t.get("k"): t.get("v") for t in node.findall("tag")}
        for key in ("node_type", "node_id", "altitude"):
            assert tags.get(key), tags
        assert tags.get("smoothing_weight") != "1.0" and tags.get("pad_count") != "1"

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
        loaded, _buildings, _bounds = airspace_network_class().load_osm(str(network_path))
    warnings = [line for line in buffer.getvalue().splitlines() if line.strip().lower().startswith("warning")]
    assert not warnings, warnings
    assert loaded.corridors
    assert all(getattr(c, "geofencing_buffer", None) for c in loaded.corridors.values())
