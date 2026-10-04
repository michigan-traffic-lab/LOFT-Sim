"""Infrastructure-site CNS support derivation.

Model unit tests were ported from the original editor's test suite
(``tests/test_semantic_id_interfaces.py``, before the editor became LOFT-Edit)
so the simulator-side port of the site models stays behaviorally identical to
the export-time math the editor used to run. LOFT-Edit now calls these models
instead of carrying its own copy.
Integration tests cover the canonical input contract — one node per CNS site
in the ``input.infrastructure_file`` ``.osm`` layer, carrying its position and
every device parameter as node tags — the derived ``uncertainty.*`` mapping,
and the precedence rules (explicit config keys always win over derived values;
measured ``corridor_overrides`` from ``additional.xml`` win over site
derivation).
"""

import math
import os
from types import SimpleNamespace

import pytest

from loft.environment import infrastructure as infra

DATA_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "data", "cns_sites"))
FIXTURE_NETWORK = os.path.join(DATA_DIR, "airspace_network.osm")
FIXTURE_ADDITIONAL = os.path.join(DATA_DIR, "additional.xml")
FIXTURE_INFRASTRUCTURE = os.path.join(DATA_DIR, "infrastructure.osm")

EXAMPLE_NETWORK = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "example",
        "scenarios",
        "default",
        "network",
        "airspace_network_enriched.osm",
    )
)
EXAMPLE_DEMAND = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "example",
        "scenarios",
        "default",
        "config",
        "demand_config.xml",
    )
)


def _infrastructure_osm(sites, bounds=None):
    """Render a CNS infrastructure .osm layer from ``(lat, lon, tags)`` rows."""
    minlat, minlon, maxlat, maxlon = bounds or (42.357, -71.1005, 42.3645, -71.087)
    nodes = []
    for index, (lat, lon, tags) in enumerate(sites):
        rendered = "".join(
            f"<tag k='{key}' v='{value}' />" for key, value in tags.items()
        )
        nodes.append(
            f"<node id='-{9000 + index}' lat='{lat}' lon='{lon}'>{rendered}</node>"
        )
    return (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<osm version='0.6' generator='test'>"
        f"<bounds minlat='{minlat}' minlon='{minlon}' maxlat='{maxlat}' maxlon='{maxlon}' />"
        + "".join(nodes)
        + "</osm>"
    )


def _write_infrastructure_osm(path, sites):
    path.write_text(_infrastructure_osm(sites), encoding="utf-8")
    return str(path)


# ---------------------------------------------------------------------------
# Site-model unit tests (ported from the editor; canonical parameter names)
# ---------------------------------------------------------------------------

def test_ppp_2d_sinr_comm_model_treats_same_channel_sites_as_interference():
    def site(channel):
        return (
            (0.0, 0.0),
            {
                "comm_model": "ppp_2d_sinr",
                "transmit_power": "30",
                "path_loss_exponent": "3",
                "path_loss_constant": "30",
                "noise_power": "-100",
                "sinr_quality_min": "-5",
                "sinr_quality_max": "20",
                "channel_group": channel,
            },
        )

    point = (100.0, 0.0)
    same_channel = [site("A"), site("A")]
    split_channel = [site("A"), site("B")]

    same_sinr = infra.comm_ppp_2d_sinr_db(point, same_channel)
    split_sinr = infra.comm_ppp_2d_sinr_db(point, split_channel)
    assert same_sinr is not None and split_sinr is not None
    assert same_sinr < split_sinr

    same_quality = infra.comm_point_quality(point, same_channel)
    split_quality = infra.comm_point_quality(point, split_channel)
    assert same_quality < split_quality
    assert same_quality <= 0.25
    assert split_quality >= 0.70


def test_rtk_single_base_nav_model_uses_best_site_and_link_quality():
    strong = {
        "nav_model": "rtk_single_base",
        "coverage_radius": "50000",
        "max_quality": "0.95",
        "min_quality": "0.20",
        "rtk_baseline_midpoint": "16000",
        "rtk_baseline_transition": "4000",
        "rtk_correction_quality": "1.0",
        "rtk_correction_link_quality": "1.0",
        "rtk_fixed_horizontal_error": "0.05",
        "standalone_horizontal_error": "2.0",
        "rtk_fixed_vertical_error": "0.10",
        "standalone_vertical_error": "3.0",
    }
    weak_link = {**strong, "rtk_correction_link_quality": "0.25"}

    near = ((0.0, 0.0), strong)
    far = ((42_000.0, 0.0), strong)
    weak_near = ((0.0, 0.0), weak_link)
    point = (100.0, 0.0)

    best = infra.nav_point_metrics(point, [far, near])
    degraded = infra.nav_point_metrics(point, [weak_near])

    assert best["quality"] > degraded["quality"]
    assert best["position_error_std"] < degraded["position_error_std"]
    assert best["altitude_error_std"] < degraded["altitude_error_std"]
    # Velocity errors are not authorable; the built-in defaults still
    # interpolate with link quality.
    assert best["velocity_error_std"] < degraded["velocity_error_std"]
    assert best["position_error_std"] < 0.20


def test_remote_id_surv_uses_distance_sigmoid_for_point_metrics():
    tags = {
        "surv_model": "remote_id_network_receiver",
        "coverage_radius": "5000",
        "remote_id_d50": "1000",
        "remote_id_transition": "250",
        "receiver_availability": "0.99",
        "backend_success_rate": "0.94",
        "remote_id_nominal_rate": "2.36",
        "remote_id_min_update_rate": "0.2",
        "remote_id_base_latency": "1.2",
        "remote_id_extra_gap_latency": "1.5",
        "remote_id_latency_std": "0.8",
        "source_position_error_std": "5.0",
        "source_altitude_error_std": "10.0",
    }
    near = infra.surv_point_metrics((100.0, 0.0), [((0.0, 0.0), tags)])
    far = infra.surv_point_metrics((2500.0, 0.0), [((0.0, 0.0), tags)])

    assert near["reception_quality"] > far["reception_quality"]
    assert near["detection_probability"] > far["detection_probability"]
    assert near["update_rate"] > far["update_rate"]
    assert near["latency_mean"] < far["latency_mean"]
    assert near["position_error_std"] == far["position_error_std"] == 5.0
    # Source velocity error uses the built-in default.
    assert near["velocity_error_std"] == infra.SOURCE_VELOCITY_ERROR_STD


def test_comm_quality_maps_to_distinct_latency_loss_and_update_functions():
    low_q, mid_q, high_q = 0.25, 0.60, 0.92

    low_loss = infra.comm_packet_loss_from_quality(low_q)
    mid_loss = infra.comm_packet_loss_from_quality(mid_q)
    high_loss = infra.comm_packet_loss_from_quality(high_q)
    assert low_loss > mid_loss > high_loss

    assert infra.comm_update_rate_from_quality(low_q) == 1.0
    assert infra.comm_update_rate_from_quality(mid_q) == 5.0
    assert infra.comm_update_rate_from_quality(high_q) == 20.0

    low_latency, low_jitter = infra.comm_latency_from_quality(low_q)
    mid_latency, mid_jitter = infra.comm_latency_from_quality(mid_q)
    high_latency, high_jitter = infra.comm_latency_from_quality(high_q)
    assert low_latency > mid_latency > high_latency
    assert low_jitter > mid_jitter > high_jitter
    assert high_loss < 0.02


def test_finite_blocklength_sinr_metrics_drive_comm_outputs():
    tags = {
        "packet_size": "512",
        "blocklength": "300",
        "status_link_bandwidth": "20000",
        "target_packet_error_rate": "0.001",
        "base_latency": "0.08",
        "retransmission_delay": "0.05",
        "min_update_rate": "1",
        "max_update_rate": "20",
    }
    weak = infra.comm_metrics_from_sinr_db(-2.0, tags)
    strong = infra.comm_metrics_from_sinr_db(18.0, tags)

    assert weak["packet_loss_prob"] > strong["packet_loss_prob"]
    assert weak["latency_mean"] > strong["latency_mean"]
    assert weak["latency_std"] > strong["latency_std"]
    assert weak["update_rate"] < strong["update_rate"]
    assert strong["packet_loss_prob"] <= 0.01
    assert strong["update_rate"] == 20.0


def test_cellular_c2_protocol_adds_scheduler_retransmission_and_load_effects():
    base_tags = {
        "comm_protocol": "cellular_c2_simplified",
        "packet_size": "512",
        "blocklength": "300",
        "status_link_bandwidth": "20000",
        "target_packet_error_rate": "0.001",
        "base_latency": "0.08",
        "scheduler_interval": "0.02",
        "channel_load": "0.30",
        "desired_update_rate": "10",
        "min_update_rate": "1",
        "max_update_rate": "20",
    }
    no_retry = infra.comm_metrics_from_sinr_db(4.0, {**base_tags, "max_retransmissions": "0"})
    one_retry = infra.comm_metrics_from_sinr_db(4.0, {**base_tags, "max_retransmissions": "1"})
    loaded = infra.comm_metrics_from_sinr_db(
        18.0, {**base_tags, "max_retransmissions": "1", "channel_load": "0.85"}
    )
    unloaded = infra.comm_metrics_from_sinr_db(
        18.0, {**base_tags, "max_retransmissions": "1", "channel_load": "0.05"}
    )

    assert one_retry["packet_loss_prob"] < no_retry["packet_loss_prob"]
    assert one_retry["latency_mean"] > no_retry["latency_mean"]
    assert one_retry["update_rate"] <= 10.0
    assert loaded["latency_mean"] > unloaded["latency_mean"]
    assert loaded["update_rate"] <= unloaded["update_rate"]


# ---------------------------------------------------------------------------
# Canonical input contract: one node per CNS site in the infrastructure .osm
# ---------------------------------------------------------------------------

def _load_fixture_network():
    from loft.core.network import AirspaceNetwork

    network, _, _ = AirspaceNetwork.load_osm(FIXTURE_NETWORK)
    return network


def test_airspace_network_carries_no_infrastructure_content():
    network = _load_fixture_network()

    assert set(network.nodes) == {f"n{i}" for i in range(11)}
    assert set(network.corridors) == {"c0", "c1"}
    # The airspace loader knows nothing about CNS sites any more.
    assert not hasattr(network, "infrastructure_site_nodes")


def test_stray_site_node_in_a_network_file_is_harmless(tmp_path):
    """An old network file may still carry a CNS node; no way references it,
    so it stays inert context exactly like any other unused node."""
    from loft.core.network import AirspaceNetwork

    text = open(FIXTURE_NETWORK, encoding="utf-8").read()
    stray = (
        "<node id='-26271' lat='42.36060207742' lon='-71.09550953816'>"
        "<tag k='node_id' v='site_26271' />"
        "<tag k='node_type' v='comm_site' />"
        "<tag k='coverage_radius' v='500' />"
        "</node>"
    )
    path = tmp_path / "airspace_network.osm"
    path.write_text(text.replace("<way id='-1797'", stray + "<way id='-1797'"), encoding="utf-8")

    network, _, _ = AirspaceNetwork.load_osm(str(path))
    assert set(network.nodes) == {f"n{i}" for i in range(11)}
    assert set(network.corridors) == {"c0", "c1"}


def test_infrastructure_osm_carries_position_and_parameters_on_one_node():
    network = _load_fixture_network()
    sites = infra.parse_infrastructure_osm(FIXTURE_INFRASTRUCTURE, network)

    by_id = {site["node_id"]: site for site in sites}
    assert set(by_id) == {"site_26271", "site_26272", "site_26273"}
    assert by_id["site_26271"]["dimension"] == "comm"
    assert by_id["site_26272"]["dimension"] == "nav"
    assert by_id["site_26273"]["dimension"] == "surv"
    # Position comes from the node's own lat/lon, projected into the loaded
    # network's frame; parameters are that same node's tags.
    assert by_id["site_26271"]["xy"] == pytest.approx(
        network.projection.to_xy(42.36060207742, -71.09550953816)
    )
    assert by_id["site_26272"]["tags"]["rtk_baseline_midpoint"] == "16000"
    assert by_id["site_26271"]["tags"]["status_link_bandwidth"] == "20000"
    # node_id / node_type are identity, not device parameters.
    assert "node_id" not in by_id["site_26271"]["tags"]
    assert "node_type" not in by_id["site_26271"]["tags"]

    document = infra.load_infrastructure_sites(FIXTURE_INFRASTRUCTURE, network)
    assert document["corridor_overrides"] == {}
    derived = infra.derive_support_settings(document, network)
    assert derived, "sites with usable support must derive something"
    assert derived["nav"]["position_error_std"] > 0.0
    assert 0.0 < derived["comm"]["packet_loss_prob"] < 1.0
    assert "surv" in derived

    support = infra.derive_infrastructure_support(document, network)
    assert support["facilities"] == {"comm": 1, "nav": 1, "surv": 1}


def test_no_infrastructure_file_derives_nothing():
    network = _load_fixture_network()
    document = infra.load_infrastructure_sites("", network)
    assert document == {"sites": [], "corridor_overrides": {}}
    assert infra.derive_infrastructure_support(document, network) == {}
    assert infra.derive_support_settings(document, network) == {}


def test_corridor_overrides_parse_from_additional_xml(tmp_path):
    from loft.config.loader import load_additional_config

    path = tmp_path / "additional.xml"
    path.write_text(
        "<additional_config><corridor_overrides>"
        '<corridor corridor_id="c3" comm_quality="0.9" nav_quality="0.85"/>'
        '<corridor comm_quality="0.1"/>'  # no corridor_id: dropped
        "</corridor_overrides></additional_config>",
        encoding="utf-8",
    )
    cfg = load_additional_config(str(path))
    assert cfg["corridor_overrides"] == {"c3": {"comm_quality": 0.9, "nav_quality": 0.85}}


def test_additional_config_no_longer_parses_site_sections():
    """CNS sites are geographic objects; the additional configuration keeps
    only the non-geographic corridor_overrides table."""
    from loft.config.loader import load_additional_config

    cfg = load_additional_config(FIXTURE_ADDITIONAL)
    assert "comm_sites" not in cfg
    assert "nav_sites" not in cfg
    assert "surv_sites" not in cfg
    assert cfg["network_smoothing"]["method"] == "catmull_rom"


def test_infrastructure_ways_and_foreign_nodes_are_ignored_with_warnings(tmp_path, capsys):
    network = _load_fixture_network()
    path = tmp_path / "infrastructure.osm"
    path.write_text(
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<osm version='0.6' generator='test'>"
        "<bounds minlat='42.357' minlon='-71.1005' maxlat='42.3645' maxlon='-71.087' />"
        "<node id='-1' lat='42.3600' lon='-71.0940'>"
        "<tag k='node_id' v='nav1' /><tag k='node_type' v='nav_site' />"
        "<tag k='nav_model' v='radius_decay' /><tag k='coverage_radius' v='800' />"
        "</node>"
        "<node id='-2' lat='42.3601' lon='-71.0941'>"
        "<tag k='node_id' v='not_a_site' /><tag k='node_type' v='vertiport' />"
        "</node>"
        "<way id='-3'><nd ref='-1' /><nd ref='-2' /></way>"
        "</osm>",
        encoding="utf-8",
    )
    sites = infra.parse_infrastructure_osm(str(path), network)
    out = capsys.readouterr().out

    assert [site["node_id"] for site in sites] == ["nav1"]
    assert "way/relation" in out
    assert "not_a_site" in out


def test_site_without_usable_position_is_skipped_with_warning(tmp_path, capsys):
    network = _load_fixture_network()
    path = tmp_path / "infrastructure.osm"
    path.write_text(
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<osm version='0.6' generator='test'>"
        "<bounds minlat='42.357' minlon='-71.1005' maxlat='42.3645' maxlon='-71.087' />"
        "<node id='-1'>"
        "<tag k='node_id' v='no_position' />"
        "<tag k='node_type' v='comm_site' />"
        "</node>"
        "</osm>",
        encoding="utf-8",
    )
    sites = infra.parse_infrastructure_osm(str(path), network)
    out = capsys.readouterr().out

    assert sites == []
    assert "no_position" in out
    assert "skipped" in out


def test_unknown_site_tag_is_ignored(tmp_path):
    network = _load_fixture_network()
    path = _write_infrastructure_osm(
        tmp_path / "infrastructure.osm",
        [(
            42.36037336968,
            -71.09132001578,
            {
                "node_id": "site_26272",
                "node_type": "nav_site",
                "nav_model": "radius_decay",
                "coverage_radius": "100000",
                "max_quality": "0.9",
                "bogus_parameter": "123",
                "support_level": "high",  # retired key: plain unknown now
            },
        )],
    )
    document = infra.load_infrastructure_sites(path, network)
    derived = infra.derive_support_settings(document, network)
    assert derived, "sites with usable support must derive something"
    assert derived["nav"]["position_error_std"] > 0.0


def test_retired_infrastructure_support_file_key_is_rejected(tmp_path):
    from loft.config.loader import load_simulation_config

    config_path = tmp_path / "simulation_config.xml"
    config_path.write_text(
        "<simulation_config><input>"
        '<infrastructure_support_file value="sites.json"/>'
        "</input></simulation_config>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="infrastructure_support_file"):
        load_simulation_config(str(config_path))


# ---------------------------------------------------------------------------
# Derivation against the default example network
# ---------------------------------------------------------------------------

def _load_example_network():
    from loft.core.network import AirspaceNetwork

    network, _, _ = AirspaceNetwork.load_osm(EXAMPLE_NETWORK)
    return network


def _latlon_for_network_xy(network, x_m, y_m):
    return network.projection.to_latlon(x_m, y_m)


def _site(xy, dimension, tags):
    return {"node_id": "", "dimension": dimension, "xy": xy, "tags": dict(tags)}


def _example_sites_document(network):
    """Three sites (comm/nav/surveillance) at the network centroid with a
    coverage radius large enough to reach every corridor."""
    xs = [node.x for node in network.nodes.values()]
    ys = [node.y for node in network.nodes.values()]
    centroid = (sum(xs) / len(xs), sum(ys) / len(ys))
    radius = "100000"
    return {
        "sites": [
            _site(centroid, "comm", {
                "comm_model": "ppp_2d_sinr",
                "comm_protocol": "finite_blocklength_direct",
                "coverage_radius": radius,
                "transmit_power": "30",
                "path_loss_exponent": "3.0",
                "path_loss_constant": "30",
                "noise_power": "-100",
                "channel_group": "A",
            }),
            _site(centroid, "nav", {
                "nav_model": "radius_decay",
                "coverage_radius": radius,
                "core_radius": "150",
                "max_quality": "0.85",
                "min_quality": "0.25",
            }),
            _site(centroid, "surv", {
                "surv_model": "radius_decay",
                "coverage_radius": radius,
                "core_radius": "150",
                "max_quality": "0.85",
                "min_quality": "0.25",
            }),
        ],
        "corridor_overrides": {},
    }


def test_derive_support_settings_on_example_network():
    network = _load_example_network()
    sites_doc = _example_sites_document(network)
    derived = infra.derive_support_settings(sites_doc, network)

    assert derived, "sites with usable support must derive something"

    nav_block = derived["nav"]
    assert 0.0 < nav_block["position_error_std"] < 20.0
    assert 0.0 < nav_block["velocity_error_std"] < 5.0
    assert 0.0 < nav_block["altitude_error_std"] < 30.0

    comm_block = derived["comm"]
    assert comm_block["latency_mean"] > 0.0
    assert comm_block["latency_std"] > 0.0
    assert 0.0 < comm_block["packet_loss_prob"] < 1.0
    assert comm_block["update_rate"] > 0.0

    surv_block = derived["surv"]
    assert surv_block["enabled"] is True
    covered = {
        token.strip()
        for token in surv_block["coverage_corridor_ids"].split(",")
        if token.strip()
    }
    assert covered
    assert covered <= set(network.corridors)
    assert 0.1 <= surv_block["detection_probability"] <= 0.995
    assert surv_block["update_rate"] > 0.0

    # The aggregate view carries the editor's base-quality summary values.
    support = infra.derive_infrastructure_support(sites_doc, network)
    assert 0.2 <= support["base_nav_quality"] <= 0.99
    assert 0.2 <= support["base_comm_quality"] <= 0.99
    assert "base_comm_sinr_db" in support
    assert support["facilities"] == {"comm": 1, "nav": 1, "surv": 1}


def test_sites_without_reachable_corridors_derive_nothing():
    network = _load_example_network()
    sites_doc = {
        "sites": [
            _site((-500_000.0, -500_000.0), "nav", {
                "nav_model": "radius_decay",
                "coverage_radius": "10",
            })
        ],
        "corridor_overrides": {},
    }
    assert infra.derive_support_settings(sites_doc, network) == {}


# ---------------------------------------------------------------------------
# Precedence: explicit config keys always win over derived values
# ---------------------------------------------------------------------------

def test_merge_derived_uncertainty_prefers_explicit_keys():
    base = {
        "enabled": False,
        "nav": {
            "position_error_std": 6.0,
            "velocity_error_std": 0.5,
            "altitude_error_std": 3.0,
        },
        "comm": {"latency_mean": 1.0, "packet_loss_prob": 0.05},
    }
    derived = {
        "enabled": True,
        "nav": {
            "position_error_std": 1.1,
            "velocity_error_std": 0.2,
            "altitude_error_std": 1.5,
        },
        "comm": {"latency_mean": 0.3, "packet_loss_prob": 0.01},
    }
    explicit = {"nav.position_error_std", "comm.latency_mean"}
    effective = infra.merge_derived_uncertainty(base, derived, explicit)

    # Explicit keys keep the user's values.
    assert effective["nav"]["position_error_std"] == 6.0
    assert effective["comm"]["latency_mean"] == 1.0
    # Unset keys take the derived values.
    assert effective["enabled"] is True
    assert effective["nav"]["velocity_error_std"] == 0.2
    assert effective["comm"]["packet_loss_prob"] == 0.01
    # The input config is not mutated.
    assert base["enabled"] is False


def test_explicit_uncertainty_paths_reads_only_user_keys(tmp_path):
    from loft.config.loader import explicit_uncertainty_paths

    config_path = tmp_path / "simulation_config.xml"
    config_path.write_text(
        "<simulation_config><uncertainty>"
        '<enabled value="true"/>'
        '<comm><latency_mean value="2.5"/>'
        '<latency_std value=""/></comm>'
        "</uncertainty></simulation_config>",
        encoding="utf-8",
    )
    paths = explicit_uncertainty_paths(str(config_path))
    assert paths == {"enabled", "comm.latency_mean"}


def _write_example_additional_xml(path, overrides=None):
    override_elements = "".join(
        f"<corridor corridor_id=\"{corridor_id}\" "
        + " ".join(f"{key}=\"{value}\"" for key, value in metrics.items())
        + "/>"
        for corridor_id, metrics in (overrides or {}).items()
    )
    overrides_xml = (
        f"<corridor_overrides>{override_elements}</corridor_overrides>"
        if override_elements
        else ""
    )
    path.write_text(
        f"<additional_config>{overrides_xml}</additional_config>",
        encoding="utf-8",
    )


def _write_sites_document_as_osm(path, network, sites_document, node_ids):
    """Author a sites document as the canonical infrastructure .osm layer."""
    node_type_by_dimension = {
        dimension: node_type
        for node_type, dimension in infra.SITE_NODE_TYPE_DIMENSIONS.items()
    }
    rows = []
    for node_id, site in zip(node_ids, sites_document["sites"]):
        lat, lon = _latlon_for_network_xy(network, *site["xy"])
        tags = {
            "node_id": node_id,
            "node_type": node_type_by_dimension[site["dimension"]],
            **site["tags"],
        }
        rows.append((lat, lon, tags))
    return _write_infrastructure_osm(path, rows)


def test_session_derives_support_and_respects_explicit_uncertainty(tmp_path):
    from loft.config import settings
    from loft.runtime.runner import start_simulation_session

    network = _load_example_network()
    sites_doc = _example_sites_document(network)

    # The same three centroid sites authored the canonical way: one node per
    # site in the infrastructure .osm layer.
    _write_sites_document_as_osm(
        tmp_path / "infrastructure.osm", network, sites_doc, ["comm1", "nav1", "surv1"]
    )

    config_path = tmp_path / "simulation_config.xml"
    config_path.write_text(
        "<simulation_config>"
        "<input>"
        f'<network_file value="{EXAMPLE_NETWORK}"/>'
        f'<demand_file value="{EXAMPLE_DEMAND}"/>'
        '<infrastructure_file value="infrastructure.osm"/>'
        "</input>"
        '<runtime><gui value="false"/></runtime>'
        "<uncertainty><comm>"
        '<latency_mean value="9.9"/>'
        "</comm></uncertainty>"
        "</simulation_config>",
        encoding="utf-8",
    )

    previous_config = os.environ.get("LOFT_SIM_CONFIG")
    session = start_simulation_session(
        config_file=str(config_path),
        gui=False,
        total_duration=5.0,
    )
    try:
        # Explicit key survives derivation.
        assert settings.active.uncertainty.comm.latency_mean == 9.9
        # Unset keys were filled from the sites (defaults would be 0.05 / 5.0).
        derived = infra.derive_support_settings(sites_doc, network)
        assert (
            settings.active.uncertainty.comm.packet_loss_prob
            == pytest.approx(derived["comm"]["packet_loss_prob"])
        )
        assert settings.active.uncertainty.nav.position_error_std == pytest.approx(
            derived["nav"]["position_error_std"]
        )
        # The session config carries the same effective section the runtime saw.
        assert session.config["uncertainty"]["comm"]["latency_mean"] == 9.9

        # Surveillance coverage reached the surveillance service.
        service = session.sim.surv_service
        assert service.enabled
        assert service.coverage_corridor_ids
        assert service.coverage_corridor_ids <= set(network.corridors)
    finally:
        session.close()
        settings.activate_simulation_config(previous_config)


# ---------------------------------------------------------------------------
# Stage 2: corridor-resolved support attachment + measured corridor overrides
# ---------------------------------------------------------------------------

def _corridor_samples_by_id(network):
    samples = {}
    for corridor_id, corridor in network.corridors.items():
        points = infra._corridor_sample_points(corridor, network.nodes)
        if points:
            samples[str(corridor_id)] = points
    return samples


def _two_separated_corridors(network):
    """Return (near_id, far_id, samples) maximizing the gap between the two
    corridors so a small-radius site can cover one but not the other."""
    samples = _corridor_samples_by_id(network)
    ids = sorted(samples)
    best = None
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            gap = min(
                math.hypot(pa[0] - pb[0], pa[1] - pb[1])
                for pa in samples[a]
                for pb in samples[b]
            )
            if best is None or gap > best[0]:
                best = (gap, a, b)
    assert best is not None
    return best[1], best[2], samples


def _single_corridor_site_specs(near_points, cover_r):
    """Comm + nav radius-decay site parameters that fully cover a corridor
    whose sample points all lie within *cover_r* of their centroid."""
    radius = str(cover_r)
    comm_tags = {
        "comm_model": "radius_decay",
        "coverage_radius": radius,
        "core_radius": radius,
        "max_quality": "0.98",
        "min_quality": "0.90",
    }
    nav_tags = {
        "nav_model": "radius_decay",
        "coverage_radius": radius,
        "core_radius": radius,
        "max_quality": "0.85",
        "min_quality": "0.80",
    }
    return comm_tags, nav_tags


def _single_corridor_sites_document(network, near_id, far_id, samples):
    """Comm + nav sites whose coverage fully contains *near_id* (all points in
    the core radius) and reaches no sample point of *far_id*."""
    near_points = samples[near_id]
    cx = sum(p[0] for p in near_points) / len(near_points)
    cy = sum(p[1] for p in near_points) / len(near_points)
    cover_r = max(math.hypot(p[0] - cx, p[1] - cy) for p in near_points) * 1.05 + 1.0
    far_min = min(math.hypot(p[0] - cx, p[1] - cy) for p in samples[far_id])
    # Precondition of the scenario: the site can cover the near corridor
    # without touching the far one.
    assert cover_r < far_min
    comm_tags, nav_tags = _single_corridor_site_specs(near_points, cover_r)
    return {
        "sites": [
            _site((cx, cy), "comm", comm_tags),
            _site((cx, cy), "nav", nav_tags),
        ],
        "corridor_overrides": {},
    }


def test_corridor_support_is_corridor_resolved_not_averaged():
    network = _load_example_network()
    near_id, far_id, samples = _two_separated_corridors(network)
    doc = _single_corridor_sites_document(network, near_id, far_id, samples)

    support = infra.derive_infrastructure_support(doc, network)
    mapping = infra.corridor_support_map(
        support,
        doc,
        network,
        no_coverage_comm_quality=0.6,
        no_coverage_nav_quality=0.5,
    )

    # Near corridor: boosted to the site-derived quality (all points inside
    # the core radius -> max_quality).
    assert mapping[near_id]["comm_quality"] == pytest.approx(0.98)
    assert mapping[near_id]["nav_quality"] == pytest.approx(0.85)
    assert mapping[near_id]["comm_packet_loss_prob"] < 0.02
    assert mapping[near_id]["nav_position_error_std"] > 0.0

    # Far corridor: effective quality is exactly the no-coverage baseline —
    # neither boosted nor averaged up by the distant site.
    assert mapping[far_id]["comm_quality"] == pytest.approx(0.6)
    assert mapping[far_id]["nav_quality"] == pytest.approx(0.5)
    assert "comm_packet_loss_prob" not in mapping[far_id]
    assert "nav_position_error_std" not in mapping[far_id]


def test_environment_sample_uses_corridor_support_baseline():
    from loft.environment.model import CorridorEnvironmentModel

    model = CorridorEnvironmentModel()
    supported = SimpleNamespace(
        infrastructure_support={"nav_quality": 0.5, "comm_quality": 0.45}
    )
    unsupported = SimpleNamespace()

    base = model.sample(0.0, 0.0, 0.0, 0.0)
    boosted = model.sample(0.0, 0.0, 0.0, 0.0, corridor=supported)
    plain = model.sample(0.0, 0.0, 0.0, 0.0, corridor=unsupported)

    # No attachment -> bit-identical to no corridor argument at all.
    assert plain.nav_quality == base.nav_quality
    assert plain.comm_quality == base.comm_quality
    # Attachment replaces the base quality (no environment penalties active at
    # the origin at t=0, so the sample equals the corridor baseline).
    assert boosted.nav_quality == pytest.approx(0.5)
    assert boosted.comm_quality == pytest.approx(0.45)
    # Environment modifiers still degrade the corridor baseline (altitude
    # penalty applies on top of the infrastructure-set nav baseline).
    high = model.sample(0.0, 0.0, 100.0, 0.0, corridor=supported)
    assert high.nav_quality < boosted.nav_quality


def test_corridor_overrides_win_over_site_derivation():
    network = _load_example_network()
    near_id, far_id, samples = _two_separated_corridors(network)
    doc = _single_corridor_sites_document(network, near_id, far_id, samples)
    doc["corridor_overrides"] = {
        near_id: {"comm_quality": 0.33, "nav_position_error_std": 1.2},
    }

    support = infra.derive_infrastructure_support(doc, network)
    mapping = infra.corridor_support_map(
        support,
        doc,
        network,
        no_coverage_comm_quality=0.6,
        no_coverage_nav_quality=0.5,
    )

    # Measured override wins over site derivation for the keys it authors...
    assert mapping[near_id]["comm_quality"] == pytest.approx(0.33)
    assert mapping[near_id]["nav_position_error_std"] == pytest.approx(1.2)
    # ...while unauthored keys keep the derived values.
    assert mapping[near_id]["nav_quality"] == pytest.approx(0.85)
    # Other corridors are unaffected by the override.
    assert mapping[far_id]["comm_quality"] == pytest.approx(0.6)
    assert mapping[far_id]["nav_quality"] == pytest.approx(0.5)


def test_overrides_only_additional_config_works(tmp_path):
    from loft.config.loader import load_additional_config

    network = _load_example_network()
    corridor_id = sorted(network.corridors)[0]

    # Pure measured mode: no infrastructure layer, only corridor_overrides.
    path = tmp_path / "additional.xml"
    _write_example_additional_xml(
        path, overrides={corridor_id: {"comm_quality": 0.42, "nav_quality": 0.77}}
    )
    additional_cfg = load_additional_config(str(path))
    document = infra.load_infrastructure_sites(
        "", network, corridor_overrides=additional_cfg.get("corridor_overrides", {})
    )
    assert document["sites"] == []

    support = infra.derive_infrastructure_support(document, network)
    assert support == {}
    mapping = infra.corridor_support_map(
        support,
        document,
        network,
        no_coverage_comm_quality=0.9,
        no_coverage_nav_quality=1.0,
    )
    # Only the measured corridor is attached; no site derivation happened, so
    # every other corridor keeps the fully global baseline (no entry).
    assert set(mapping) == {corridor_id}
    assert mapping[corridor_id] == {"comm_quality": 0.42, "nav_quality": 0.77}


def test_unknown_override_corridor_and_metric_keys_warn(capsys):
    network = _load_example_network()
    corridor_id = sorted(network.corridors)[0]
    doc = {
        "corridor_overrides": {
            "no_such_corridor": {"comm_quality": 0.9},
            corridor_id: {"comm_quality": 0.8, "bogus_metric": 3.0},
        }
    }
    mapping = infra.corridor_support_map({}, doc, network)
    out = capsys.readouterr().out
    assert mapping[corridor_id] == {"comm_quality": 0.8}
    assert "no_such_corridor" not in mapping
    assert out.count("Warning: corridor_overrides names corridor id(s)") == 1
    assert "no_such_corridor" in out
    assert out.count("Warning: corridor_overrides contains unknown metric key(s)") == 1
    assert "bogus_metric" in out


def test_override_on_auto_split_parent_prints_segment_note(capsys):
    fake_network = SimpleNamespace(
        corridors={"w1": object(), "w1__s2": object(), "w1__s3": object()}
    )
    doc = {"corridor_overrides": {"w1": {"comm_quality": 0.7}}}
    mapping = infra.corridor_support_map({}, doc, fake_network)
    out = capsys.readouterr().out
    assert mapping == {"w1": {"comm_quality": 0.7}}
    assert "applies to segment 1 only" in out
    assert "w1__s2" in out and "w1__s3" in out


def test_session_attaches_corridor_resolved_support(tmp_path):
    from loft.config import settings
    from loft.runtime.runner import start_simulation_session

    network = _load_example_network()
    near_id, far_id, samples = _two_separated_corridors(network)
    doc = _single_corridor_sites_document(network, near_id, far_id, samples)

    # Author the same scenario the canonical way: the sites in the
    # infrastructure .osm layer, the measured override for the far corridor in
    # additional.xml.
    _write_sites_document_as_osm(
        tmp_path / "infrastructure.osm", network, doc, ["comm1", "nav1"]
    )
    additional_path = tmp_path / "additional.xml"
    _write_example_additional_xml(
        additional_path,
        overrides={far_id: {"comm_quality": 0.5, "nav_quality": 0.6}},
    )

    config_path = tmp_path / "simulation_config.xml"
    config_path.write_text(
        "<simulation_config>"
        "<input>"
        f'<network_file value="{EXAMPLE_NETWORK}"/>'
        f'<demand_file value="{EXAMPLE_DEMAND}"/>'
        '<additional_file value="additional.xml"/>'
        '<infrastructure_file value="infrastructure.osm"/>'
        "</input>"
        '<runtime><gui value="false"/></runtime>'
        "</simulation_config>",
        encoding="utf-8",
    )

    previous_config = os.environ.get("LOFT_SIM_CONFIG")
    session = start_simulation_session(
        config_file=str(config_path),
        gui=False,
        total_duration=5.0,
    )
    try:
        sim = session.sim
        near = sim.network.corridors[near_id]
        far = sim.network.corridors[far_id]

        # Site-covered corridor carries its derived baseline; the measured
        # override pins the far corridor.
        assert near.infrastructure_support["comm_quality"] == pytest.approx(0.98)
        assert near.infrastructure_support["nav_quality"] == pytest.approx(0.85)
        assert far.infrastructure_support["comm_quality"] == pytest.approx(0.5)
        assert far.infrastructure_support["nav_quality"] == pytest.approx(0.6)

        # Vehicles flying different corridors see different comm/nav
        # qualities through the environment model's corridor baseline.
        #
        # Both samples are taken at the SAME position and time, so every
        # environment modifier is identical between them and the only thing
        # that can differ is the corridor-resolved baseline. The comm modifier
        # is the vertical-wind penalty, which is not zero at an arbitrary
        # position: the gust field is anchored to geography, not to the frame
        # origin, so (0, 0) is not a zero of it. Its value is read back from
        # the sample rather than assumed.
        env = sim.environment_model
        sample_near = env.sample(0.0, 0.0, 0.0, 0.0, corridor=near)
        sample_far = env.sample(0.0, 0.0, 0.0, 0.0, corridor=far)
        assert sample_near.wind_z == pytest.approx(sample_far.wind_z)
        wind_penalty = (
            settings.active.environment.comm_quality_wind_penalty
            * abs(sample_near.wind_z)
        )
        assert sample_near.comm_quality == pytest.approx(0.98 - wind_penalty)
        assert sample_far.comm_quality == pytest.approx(0.5 - wind_penalty)
        # nav_quality has no wind term, so the baseline reaches it unmodified.
        assert sample_near.nav_quality == pytest.approx(0.85)
        assert sample_far.nav_quality == pytest.approx(0.6)
        # The two really are distinguished by the baseline, not by the field.
        assert sample_near.comm_quality > sample_far.comm_quality + 0.4

        # A short headless stretch exercises the runtime consumption path
        # (agent estimation + broadcast conditions) with attachments present.
        for _ in range(25):
            sim.step(0.2)
    finally:
        session.close()
        settings.activate_simulation_config(previous_config)


def test_session_with_owner_fixture_files_end_to_end(tmp_path):
    """The reference scenario: an airspace network with zero infrastructure
    content plus a separate infrastructure.osm layer carrying the CNS sites."""
    from loft.config import settings
    from loft.runtime.runner import start_simulation_session

    demand_path = tmp_path / "demand_config.xml"
    demand_path.write_text(
        "<demand_config><flows>"
        '<flow origin="n0" destination="n1" arrival_rate_per_hour="60"/>'
        "</flows></demand_config>",
        encoding="utf-8",
    )
    config_path = tmp_path / "simulation_config.xml"
    config_path.write_text(
        "<simulation_config>"
        "<input>"
        f'<network_file value="{FIXTURE_NETWORK}"/>'
        f'<demand_file value="{demand_path}"/>'
        f'<additional_file value="{FIXTURE_ADDITIONAL}"/>'
        f'<infrastructure_file value="{FIXTURE_INFRASTRUCTURE}"/>'
        "</input>"
        '<runtime><gui value="false"/></runtime>'
        "</simulation_config>",
        encoding="utf-8",
    )

    previous_config = os.environ.get("LOFT_SIM_CONFIG")
    session = start_simulation_session(
        config_file=str(config_path),
        gui=False,
        total_duration=5.0,
    )
    try:
        sim = session.sim
        network = sim.network
        # Derived support reached the runtime settings...
        # ...and the corridor-resolved quality channel is attached (site
        # coverage plus no-coverage pinning yields an entry per corridor).
        attached = {
            corridor_id: getattr(corridor, "infrastructure_support", None)
            for corridor_id, corridor in network.corridors.items()
        }
        assert any(entry for entry in attached.values())
        covered = [
            entry for entry in attached.values()
            if entry and "comm_quality" in entry
        ]
        assert covered
        for _ in range(10):
            sim.step(0.2)
    finally:
        session.close()
        settings.activate_simulation_config(previous_config)
