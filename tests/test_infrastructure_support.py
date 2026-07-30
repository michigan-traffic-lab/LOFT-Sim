"""Infrastructure-site CNS support derivation.

Model unit tests are ported from the Airspace Network Editor
(``tests/test_semantic_id_interfaces.py``) so the simulator-side port of the
site models stays behaviorally identical to the editor's export-time math.
Integration tests cover the sites-document contract, the derived
``uncertainty.*`` mapping against the default example network, and the
precedence rule (explicit config keys always win over derived values).
"""

import json
import math
import os
from types import SimpleNamespace

import pytest

from loft.environment import infrastructure as infra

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


# ---------------------------------------------------------------------------
# Site-model unit tests (ported from the editor)
# ---------------------------------------------------------------------------

def test_ppp_2d_sinr_comm_model_treats_same_channel_sites_as_interference():
    def site(channel):
        return (
            (0.0, 0.0),
            {
                "comm_model": "ppp_2d_sinr",
                "transmit_power_dbm": "30",
                "path_loss_exponent": "3",
                "path_loss_constant_db": "30",
                "noise_power_dbm": "-100",
                "sinr_quality_min_db": "-5",
                "sinr_quality_max_db": "20",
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
        "coverage_radius_m": "50000",
        "max_quality": "0.95",
        "min_quality": "0.20",
        "rtk_baseline_midpoint_m": "16000",
        "rtk_baseline_transition_m": "4000",
        "rtk_correction_quality": "1.0",
        "rtk_correction_link_quality": "1.0",
        "rtk_fixed_horizontal_error_m": "0.05",
        "standalone_horizontal_error_m": "2.0",
        "rtk_fixed_vertical_error_m": "0.10",
        "standalone_vertical_error_m": "3.0",
        "rtk_fixed_velocity_error_mps": "0.05",
        "standalone_velocity_error_mps": "0.50",
    }
    weak_link = {**strong, "rtk_correction_link_quality": "0.25"}

    near = ((0.0, 0.0), strong)
    far = ((42_000.0, 0.0), strong)
    weak_near = ((0.0, 0.0), weak_link)
    point = (100.0, 0.0)

    best = infra.nav_point_metrics(point, [far, near])
    degraded = infra.nav_point_metrics(point, [weak_near])

    assert best["quality"] > degraded["quality"]
    assert best["position_error_std_m"] < degraded["position_error_std_m"]
    assert best["altitude_error_std_m"] < degraded["altitude_error_std_m"]
    assert best["velocity_error_std_mps"] < degraded["velocity_error_std_mps"]
    assert best["position_error_std_m"] < 0.20


def test_remote_id_surveillance_uses_distance_sigmoid_for_point_metrics():
    tags = {
        "surveillance_model": "remote_id_network_receiver",
        "coverage_radius_m": "5000",
        "remote_id_d50_m": "1000",
        "remote_id_transition_m": "250",
        "receiver_availability": "0.99",
        "backend_success_rate": "0.94",
        "remote_id_nominal_rate_hz": "2.36",
        "remote_id_min_update_rate_hz": "0.2",
        "remote_id_base_latency_s": "1.2",
        "remote_id_extra_gap_latency_s": "1.5",
        "remote_id_latency_std_s": "0.8",
        "source_position_error_std_m": "5.0",
        "source_velocity_error_std_mps": "1.0",
        "source_altitude_error_std_m": "10.0",
    }
    near = infra.surveillance_point_metrics((100.0, 0.0), [((0.0, 0.0), tags)])
    far = infra.surveillance_point_metrics((2500.0, 0.0), [((0.0, 0.0), tags)])

    assert near["reception_quality"] > far["reception_quality"]
    assert near["detection_probability"] > far["detection_probability"]
    assert near["update_rate_hz"] > far["update_rate_hz"]
    assert near["latency_mean_s"] < far["latency_mean_s"]
    assert near["position_error_std_m"] == far["position_error_std_m"] == 5.0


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
        "packet_size_bits": "512",
        "blocklength_symbols": "300",
        "status_link_bandwidth_hz": "20000",
        "target_packet_error_rate": "0.001",
        "base_latency_s": "0.08",
        "retransmission_delay_s": "0.05",
        "min_update_rate_hz": "1",
        "max_update_rate_hz": "20",
    }
    weak = infra.comm_metrics_from_sinr_db(-2.0, tags)
    strong = infra.comm_metrics_from_sinr_db(18.0, tags)

    assert weak["packet_loss_prob"] > strong["packet_loss_prob"]
    assert weak["latency_mean_s"] > strong["latency_mean_s"]
    assert weak["latency_std_s"] > strong["latency_std_s"]
    assert weak["update_rate_hz"] < strong["update_rate_hz"]
    assert strong["packet_loss_prob"] <= 0.01
    assert strong["update_rate_hz"] == 20.0


def test_cellular_c2_protocol_adds_scheduler_retransmission_and_load_effects():
    base_tags = {
        "comm_protocol": "cellular_c2_simplified",
        "packet_size_bits": "512",
        "blocklength_symbols": "300",
        "status_link_bandwidth_hz": "20000",
        "target_packet_error_rate": "0.001",
        "base_latency_s": "0.08",
        "scheduler_interval_s": "0.02",
        "channel_load": "0.30",
        "desired_update_rate_hz": "10",
        "min_update_rate_hz": "1",
        "max_update_rate_hz": "20",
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
    assert one_retry["latency_mean_s"] > no_retry["latency_mean_s"]
    assert one_retry["update_rate_hz"] <= 10.0
    assert loaded["latency_mean_s"] > unloaded["latency_mean_s"]
    assert loaded["update_rate_hz"] <= unloaded["update_rate_hz"]


# ---------------------------------------------------------------------------
# Sites-document contract
# ---------------------------------------------------------------------------

def test_legacy_point_sample_document_is_rejected(tmp_path):
    legacy = tmp_path / "infrastructure_support_points.json"
    legacy.write_text(
        json.dumps({"corridors": [{"corridor_id": "C1", "points": []}]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="sites"):
        infra.load_infrastructure_sites(str(legacy))


def test_site_only_document_loads_and_builds_field(tmp_path):
    doc = {
        "sites": [
            {
                "coordinates": {"lat": 42.285, "lon": -83.730, "x_m": 10.0, "y_m": 20.0},
                "tags": {
                    "object_type": "infrastructure",
                    "infrastructure_type": "communication_site",
                    "support_dimension": "comm",
                    "coverage_radius_m": "500",
                },
            }
        ]
    }
    path = tmp_path / "sites.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    loaded = infra.load_infrastructure_sites(str(path))
    # Without a network projection the editor-frame x_m/y_m are used directly.
    field = infra.InfrastructureSupportField.from_document(loaded, network=None)
    assert bool(field)
    assert field.facilities["comm"][0][0] == (10.0, 20.0)
    assert field.facilities["nav"] == []


def test_config_with_infrastructure_support_file_key_is_accepted(tmp_path):
    from loft.config.loader import load_simulation_config

    config_path = tmp_path / "simulation_config.xml"
    config_path.write_text(
        "<simulation_config><input>"
        "<infrastructure_support_file>sites.json</infrastructure_support_file>"
        "</input></simulation_config>",
        encoding="utf-8",
    )
    cfg = load_simulation_config(str(config_path))
    assert cfg["input"]["infrastructure_support_file"] == "sites.json"


# ---------------------------------------------------------------------------
# Derivation against the default example network
# ---------------------------------------------------------------------------

def _load_example_network():
    from loft.core.network import AirspaceNetwork

    network, _, _ = AirspaceNetwork.load_osm(EXAMPLE_NETWORK)
    return network


def _latlon_for_network_xy(network, x_m, y_m):
    projection = network.projection
    lat = projection.min_lat + y_m / projection.m_per_deg_lat
    lon = projection.min_lon + x_m / projection.m_per_deg_lon
    return lat, lon


def _example_sites_document(network):
    """Three sites (comm/nav/surveillance) at the network centroid with a
    coverage radius large enough to reach every corridor."""
    xs = [node.x for node in network.nodes.values()]
    ys = [node.y for node in network.nodes.values()]
    cx = sum(xs) / len(xs)
    cy = sum(ys) / len(ys)
    lat, lon = _latlon_for_network_xy(network, cx, cy)
    radius = "100000"
    return {
        "sites": [
            {
                "coordinates": {"lat": lat, "lon": lon},
                "tags": {
                    "object_type": "infrastructure",
                    "infrastructure_type": "communication_site",
                    "support_dimension": "comm",
                    "comm_model": "ppp_2d_sinr",
                    "comm_protocol": "finite_blocklength_direct",
                    "coverage_radius_m": radius,
                    "transmit_power_dbm": "30",
                    "path_loss_exponent": "3.0",
                    "path_loss_constant_db": "30",
                    "noise_power_dbm": "-100",
                    "channel_group": "A",
                },
            },
            {
                "coordinates": {"lat": lat, "lon": lon},
                "tags": {
                    "object_type": "infrastructure",
                    "infrastructure_type": "navigation_site",
                    "support_dimension": "nav",
                    "nav_model": "radius_decay",
                    "coverage_radius_m": radius,
                    "core_radius_m": "150",
                    "max_quality": "0.85",
                    "min_quality": "0.25",
                },
            },
            {
                "coordinates": {"lat": lat, "lon": lon},
                "tags": {
                    "object_type": "infrastructure",
                    "infrastructure_type": "surveillance_site",
                    "support_dimension": "surveillance",
                    "surveillance_model": "radius_decay",
                    "coverage_radius_m": radius,
                    "core_radius_m": "150",
                    "max_quality": "0.85",
                    "min_quality": "0.25",
                },
            },
        ]
    }


def test_derive_support_settings_on_example_network():
    network = _load_example_network()
    sites_doc = _example_sites_document(network)
    derived = infra.derive_support_settings(sites_doc, network)

    assert derived["enabled"] is True

    navigation = derived["navigation"]
    assert 0.0 < navigation["position_error_std_m"] < 20.0
    assert 0.0 < navigation["velocity_error_std_mps"] < 5.0
    assert 0.0 < navigation["altitude_error_std_m"] < 30.0

    communication = derived["communication"]
    assert communication["latency_mean_s"] > 0.0
    assert communication["latency_std_s"] > 0.0
    assert 0.0 < communication["packet_loss_prob"] < 1.0
    assert communication["update_rate_hz"] > 0.0

    surveillance = derived["surveillance"]
    assert surveillance["enabled"] is True
    covered = {
        token.strip()
        for token in surveillance["coverage_corridor_ids"].split(",")
        if token.strip()
    }
    assert covered
    assert covered <= set(network.corridors)
    assert 0.1 <= surveillance["detection_probability"] <= 0.995
    assert surveillance["update_rate_hz"] > 0.0

    # The aggregate view carries the editor's base-quality summary values.
    support = infra.derive_infrastructure_support(sites_doc, network)
    assert 0.2 <= support["base_nav_quality"] <= 0.99
    assert 0.2 <= support["base_comm_quality"] <= 0.99
    assert "base_comm_sinr_db" in support
    assert support["facilities"] == {"comm": 1, "nav": 1, "surveillance": 1}


def test_sites_without_reachable_corridors_derive_nothing():
    network = _load_example_network()
    lat, lon = _latlon_for_network_xy(network, -500_000.0, -500_000.0)
    sites_doc = {
        "sites": [
            {
                "coordinates": {"lat": lat, "lon": lon},
                "tags": {
                    "object_type": "infrastructure",
                    "infrastructure_type": "navigation_site",
                    "support_dimension": "nav",
                    "coverage_radius_m": "10",
                },
            }
        ]
    }
    assert infra.derive_support_settings(sites_doc, network) == {}


# ---------------------------------------------------------------------------
# Precedence: explicit config keys always win over derived values
# ---------------------------------------------------------------------------

def test_merge_derived_uncertainty_prefers_explicit_keys():
    base = {
        "enabled": False,
        "navigation": {
            "position_error_std_m": 6.0,
            "velocity_error_std_mps": 0.5,
            "altitude_error_std_m": 3.0,
        },
        "communication": {"latency_mean_s": 1.0, "packet_loss_prob": 0.05},
    }
    derived = {
        "enabled": True,
        "navigation": {
            "position_error_std_m": 1.1,
            "velocity_error_std_mps": 0.2,
            "altitude_error_std_m": 1.5,
        },
        "communication": {"latency_mean_s": 0.3, "packet_loss_prob": 0.01},
    }
    explicit = {"navigation.position_error_std_m", "communication.latency_mean_s"}
    effective = infra.merge_derived_uncertainty(base, derived, explicit)

    # Explicit keys keep the user's values.
    assert effective["navigation"]["position_error_std_m"] == 6.0
    assert effective["communication"]["latency_mean_s"] == 1.0
    # Unset keys take the derived values.
    assert effective["enabled"] is True
    assert effective["navigation"]["velocity_error_std_mps"] == 0.2
    assert effective["communication"]["packet_loss_prob"] == 0.01
    # The input config is not mutated.
    assert base["enabled"] is False


def test_explicit_uncertainty_paths_reads_only_user_keys(tmp_path):
    from loft.config.loader import explicit_uncertainty_paths

    config_path = tmp_path / "simulation_config.xml"
    config_path.write_text(
        "<simulation_config><uncertainty>"
        "<enabled>true</enabled>"
        "<communication><latency_mean_s>2.5</latency_mean_s>"
        "<latency_std_s></latency_std_s></communication>"
        "</uncertainty></simulation_config>",
        encoding="utf-8",
    )
    paths = explicit_uncertainty_paths(str(config_path))
    assert paths == {"enabled", "communication.latency_mean_s"}


def test_session_derives_support_and_respects_explicit_uncertainty(tmp_path):
    from loft.config import settings
    from loft.runtime.runner import start_simulation_session

    network = _load_example_network()
    sites_doc = _example_sites_document(network)
    sites_path = tmp_path / "infrastructure_support_points.json"
    sites_path.write_text(json.dumps(sites_doc, indent=2), encoding="utf-8")

    config_path = tmp_path / "simulation_config.xml"
    config_path.write_text(
        "<simulation_config>"
        "<input>"
        f"<network_file>{EXAMPLE_NETWORK}</network_file>"
        f"<demand_file>{EXAMPLE_DEMAND}</demand_file>"
        "<infrastructure_support_file>infrastructure_support_points.json"
        "</infrastructure_support_file>"
        "</input>"
        "<runtime><gui>false</gui></runtime>"
        "<uncertainty><communication>"
        "<latency_mean_s>9.9</latency_mean_s>"
        "</communication></uncertainty>"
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
        assert settings.active.uncertainty.communication.latency_mean_s == 9.9
        # Unset keys were filled from the sites (defaults would be 0.05 / 5.0).
        derived = infra.derive_support_settings(sites_doc, network)
        assert (
            settings.active.uncertainty.communication.packet_loss_prob
            == pytest.approx(derived["communication"]["packet_loss_prob"])
        )
        assert settings.active.uncertainty.navigation.position_error_std_m == pytest.approx(
            derived["navigation"]["position_error_std_m"]
        )
        # The session config carries the same effective section the runtime saw.
        assert session.config["uncertainty"]["communication"]["latency_mean_s"] == 9.9

        # Surveillance coverage reached the surveillance service.
        service = session.sim.surveillance_service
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
    lat, lon = _latlon_for_network_xy(network, cx, cy)
    radius = str(cover_r)
    return {
        "sites": [
            {
                "coordinates": {"lat": lat, "lon": lon},
                "tags": {
                    "object_type": "infrastructure",
                    "infrastructure_type": "communication_site",
                    "support_dimension": "comm",
                    "comm_model": "radius_decay",
                    "coverage_radius_m": radius,
                    "core_radius_m": radius,
                    "max_quality": "0.98",
                    "min_quality": "0.90",
                },
            },
            {
                "coordinates": {"lat": lat, "lon": lon},
                "tags": {
                    "object_type": "infrastructure",
                    "infrastructure_type": "navigation_site",
                    "support_dimension": "nav",
                    "nav_model": "radius_decay",
                    "coverage_radius_m": radius,
                    "core_radius_m": radius,
                    "max_quality": "0.85",
                    "min_quality": "0.80",
                },
            },
        ]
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
    assert mapping[near_id]["nav_position_error_std_m"] > 0.0

    # Far corridor: effective quality is exactly the no-coverage baseline —
    # neither boosted nor averaged up by the distant site.
    assert mapping[far_id]["comm_quality"] == pytest.approx(0.6)
    assert mapping[far_id]["nav_quality"] == pytest.approx(0.5)
    assert "comm_packet_loss_prob" not in mapping[far_id]
    assert "nav_position_error_std_m" not in mapping[far_id]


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
        near_id: {"comm_quality": 0.33, "nav_position_error_std_m": 1.2},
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
    assert mapping[near_id]["nav_position_error_std_m"] == pytest.approx(1.2)
    # ...while unauthored keys keep the derived values.
    assert mapping[near_id]["nav_quality"] == pytest.approx(0.85)
    # Other corridors are unaffected by the override.
    assert mapping[far_id]["comm_quality"] == pytest.approx(0.6)
    assert mapping[far_id]["nav_quality"] == pytest.approx(0.5)


def test_overrides_only_document_works(tmp_path):
    network = _load_example_network()
    corridor_id = sorted(network.corridors)[0]
    doc = {"corridor_overrides": {corridor_id: {"comm_quality": 0.42, "nav_quality": 0.77}}}

    # Pure measured mode: the loader accepts a document with no sites.
    path = tmp_path / "overrides_only.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    loaded = infra.load_infrastructure_sites(str(path))

    support = infra.derive_infrastructure_support(loaded, network)
    assert support == {}
    mapping = infra.corridor_support_map(
        support,
        loaded,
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
    doc["corridor_overrides"] = {far_id: {"comm_quality": 0.5, "nav_quality": 0.6}}

    sites_path = tmp_path / "infrastructure_support_points.json"
    sites_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    config_path = tmp_path / "simulation_config.xml"
    config_path.write_text(
        "<simulation_config>"
        "<input>"
        f"<network_file>{EXAMPLE_NETWORK}</network_file>"
        f"<demand_file>{EXAMPLE_DEMAND}</demand_file>"
        "<infrastructure_support_file>infrastructure_support_points.json"
        "</infrastructure_support_file>"
        "</input>"
        "<runtime><gui>false</gui></runtime>"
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
        env = sim.environment_model
        sample_near = env.sample(0.0, 0.0, 0.0, 0.0, corridor=near)
        sample_far = env.sample(0.0, 0.0, 0.0, 0.0, corridor=far)
        assert sample_near.comm_quality == pytest.approx(0.98)
        assert sample_far.comm_quality == pytest.approx(0.5)
        assert sample_near.nav_quality == pytest.approx(0.85)
        assert sample_far.nav_quality == pytest.approx(0.6)

        # A short headless stretch exercises the runtime consumption path
        # (agent estimation + broadcast conditions) with attachments present.
        for _ in range(25):
            sim.step(0.2)
    finally:
        session.close()
        settings.activate_simulation_config(previous_config)
