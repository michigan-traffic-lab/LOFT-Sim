"""CNS infrastructure-site models and support-condition derivation.

This module moves the Airspace Network Editor's export-time
"device parameters -> service quality" mapping into the simulator. It loads
the standalone infrastructure-sites document the editor writes next to an
exported simulation config (``infrastructure_support_points.json``)::

    {"sites": [{"coordinates": {"lat": ..., "lon": ..., "x_m": ..., "y_m": ...},
                "tags": {"object_type": "infrastructure", ...}}, ...]}

and derives the same aggregate support conditions the editor previously baked
into the exported ``<uncertainty>`` section: navigation error stds,
communication latency/loss/update-rate, and surveillance parameters with
per-corridor coverage ids.

The site models are faithful ports of the editor implementations
(``tools/airspace_ide.py``): radius_decay and rtk_single_base (navigation),
ppp_2d_sinr with the finite_blocklength_direct and cellular_c2_simplified
protocols (communication), and radius_decay and remote_id_network_receiver
(surveillance).

Support resolution is split into two channels (Stage 2):

- **Quality channel — corridor-resolved.** Every corridor gets its own
  comm/nav support record (``derive_infrastructure_support`` returns it under
  ``corridor_support``; :func:`corridor_support_map` turns it into the
  ``{corridor_id: {...}}`` mapping the runtime attaches to Corridor objects as
  ``corridor.infrastructure_support``). The environment model uses a
  corridor's ``comm_quality`` / ``nav_quality`` as the base quality for
  vehicles flying that corridor, so a corridor outside a device's coverage is
  NOT boosted by sites elsewhere. Environment modifiers (altitude, traffic
  density, wind) still degrade the base at runtime: infrastructure sets the
  baseline, the environment degrades it.
- **Error-std / latency parameter block — network aggregate.** The
  ``uncertainty.navigation.*`` error stds and ``uncertainty.communication.*``
  latency/loss/update-rate settings consumed deep in the estimator and
  communication laws remain ONE network-wide aggregate (the editor's
  export-time averaging, reproduced by :func:`derive_support_settings`).
  Making those per-corridor is deferred to Stage 3.

Precedence within a corridor (quality channel): measured
``corridor_overrides`` value > derived-from-sites value > global/base config.
Explicit ``uncertainty`` keys in ``simulation_config.xml`` keep winning over
anything derived (``explicit_uncertainty_paths``). The environment model's
base qualities (``base_nav_quality`` = 1.0; ``base_comm_quality`` derived from
the user's configured packet-loss) remain the no-coverage fallback: corridor
support replaces the base only where sites actually provide coverage (or a
measured override exists).

A sites document may also carry authored per-corridor measurements::

    {"sites": [...],
     "corridor_overrides": {"c3": {"comm_quality": 0.9, "nav_quality": 0.85}}}

Overrides take highest precedence for their corridor and are never degraded
by other sites' derivation; a document with only ``corridor_overrides`` and
no ``sites`` is valid (pure measured mode).

The :class:`InfrastructureSupportField` API exposes the underlying
per-position site models so a future step can move from per-corridor
averages to per-position runtime queries.
"""

from __future__ import annotations

import json
import math
from copy import deepcopy


# ---------------------------------------------------------------------------
# Tag parsing helpers (ported from the editor)
# ---------------------------------------------------------------------------

CNS_LEVEL_QUALITY = {
    "basic": 0.55,
    "medium": 0.70,
    "high": 0.85,
    "required": 0.95,
}

_SUPPORT_DIMENSIONS = ("comm", "nav", "surveillance")


def _float_tag(tags: dict, key: str, default: float) -> float:
    raw = tags.get(key)
    if raw is None or str(raw).strip() == "":
        return float(default)
    try:
        value = float(str(raw).strip())
    except ValueError:
        return float(default)
    return value if math.isfinite(value) else float(default)


def _quality_from_level(level: str, default: float = 0.85) -> float:
    return CNS_LEVEL_QUALITY.get(str(level or "").strip().lower(), default)


def _normalized_tag(tags: dict, key: str, default: str = "") -> str:
    return str(tags.get(key, default) or default).strip().lower()


# ---------------------------------------------------------------------------
# Generic radius-decay site model
# ---------------------------------------------------------------------------

def facility_quality_at_distance(tags: dict, distance_m: float) -> float:
    """Piecewise-linear radius-decay quality: max inside the core radius,
    linear falloff to min at the coverage edge, zero outside."""
    radius = max(0.0, _float_tag(tags, "coverage_radius_m", 0.0))
    if radius <= 0.0 or distance_m > radius:
        return 0.0
    core = min(radius, max(0.0, _float_tag(tags, "core_radius_m", 0.0)))
    max_quality = min(1.0, max(0.0, _float_tag(tags, "max_quality", _quality_from_level(tags.get("support_level", "")))))
    min_quality = min(max_quality, max(0.0, _float_tag(tags, "min_quality", 0.25)))
    if distance_m <= core or radius <= core:
        return max_quality
    fraction = (distance_m - core) / max(radius - core, 1e-9)
    return max_quality - (max_quality - min_quality) * fraction


def point_quality(point: tuple[float, float], facilities: list[tuple[tuple[float, float], dict]]) -> float:
    """Best radius-decay quality among *facilities* at *point*."""
    best = 0.0
    for facility_xy, tags in facilities:
        distance = math.hypot(point[0] - facility_xy[0], point[1] - facility_xy[1])
        best = max(best, facility_quality_at_distance(tags, distance))
    return best


def sigmoid_decay(distance_m: float, midpoint_m: float, transition_m: float) -> float:
    transition = max(1.0, transition_m)
    exponent = max(-60.0, min(60.0, (distance_m - midpoint_m) / transition))
    return 1.0 / (1.0 + math.exp(exponent))


# ---------------------------------------------------------------------------
# Navigation site models
# ---------------------------------------------------------------------------

def nav_rtk_single_base_metrics(
    point: tuple[float, float],
    facilities: list[tuple[tuple[float, float], dict]],
) -> dict | None:
    """Single-base RTK model: quality decays with baseline length through a
    sigmoid, blended with correction stream and correction link quality; error
    stds interpolate between RTK-fixed and standalone GNSS levels."""
    best: dict | None = None
    for facility_xy, tags in facilities:
        distance = math.hypot(point[0] - facility_xy[0], point[1] - facility_xy[1])
        radius = max(0.0, _float_tag(tags, "coverage_radius_m", 0.0))
        if radius > 0.0 and distance > radius:
            continue
        midpoint = _float_tag(tags, "rtk_baseline_midpoint_m", 16_000.0)
        transition = _float_tag(tags, "rtk_baseline_transition_m", 4_000.0)
        distance_quality = sigmoid_decay(distance, midpoint, transition)
        correction_quality = min(1.0, max(0.0, _float_tag(tags, "rtk_correction_quality", _float_tag(tags, "max_quality", 0.95))))
        link_quality = min(1.0, max(0.0, _float_tag(tags, "rtk_correction_link_quality", 1.0)))
        max_quality = min(1.0, max(0.0, _float_tag(tags, "max_quality", 0.95)))
        min_quality = min(max_quality, max(0.0, _float_tag(tags, "min_quality", 0.20)))
        raw_quality = distance_quality * correction_quality * link_quality
        nav_quality = min_quality + (max_quality - min_quality) * raw_quality

        fixed_h = max(0.0, _float_tag(tags, "rtk_fixed_horizontal_error_m", 0.05))
        standalone_h = max(fixed_h, _float_tag(tags, "standalone_horizontal_error_m", 2.0))
        fixed_v = max(0.0, _float_tag(tags, "rtk_fixed_vertical_error_m", 0.10))
        standalone_v = max(fixed_v, _float_tag(tags, "standalone_vertical_error_m", 3.0))
        fixed_vel = max(0.0, _float_tag(tags, "rtk_fixed_velocity_error_mps", 0.05))
        standalone_vel = max(fixed_vel, _float_tag(tags, "standalone_velocity_error_mps", 0.50))
        metrics = {
            "quality": nav_quality,
            "distance_quality": distance_quality,
            "baseline_m": distance,
            "position_error_std_m": standalone_h - raw_quality * (standalone_h - fixed_h),
            "velocity_error_std_mps": standalone_vel - raw_quality * (standalone_vel - fixed_vel),
            "altitude_error_std_m": standalone_v - raw_quality * (standalone_v - fixed_v),
        }
        if best is None or metrics["quality"] > best["quality"]:
            best = metrics
    return best


def nav_point_metrics(point: tuple[float, float], facilities: list[tuple[tuple[float, float], dict]]) -> dict:
    radius_facilities: list[tuple[tuple[float, float], dict]] = []
    rtk_facilities: list[tuple[tuple[float, float], dict]] = []
    for facility in facilities:
        model = _normalized_tag(facility[1], "nav_model", "radius_decay")
        if model in {"rtk_single_base", "single_base_rtk"}:
            rtk_facilities.append(facility)
        else:
            radius_facilities.append(facility)
    best_radius_quality = point_quality(point, radius_facilities) if radius_facilities else 0.0
    best = {
        "quality": best_radius_quality,
        "position_error_std_m": max(0.5, 2.0 / max(best_radius_quality, 0.2)),
        "velocity_error_std_mps": max(0.15, 0.5 / max(best_radius_quality, 0.2)),
        "altitude_error_std_m": max(0.8, 3.0 / max(best_radius_quality, 0.2)),
    }
    rtk = nav_rtk_single_base_metrics(point, rtk_facilities) if rtk_facilities else None
    if rtk is not None and rtk["quality"] >= best["quality"]:
        best = rtk
    return best


# ---------------------------------------------------------------------------
# Communication site models
# ---------------------------------------------------------------------------

def _dbm_to_mw(dbm: float) -> float:
    return 10.0 ** (dbm / 10.0)


def _mw_to_db(mw: float) -> float:
    if mw <= 0.0:
        return -300.0
    return 10.0 * math.log10(mw)


def comm_ppp_2d_sinr_db(point: tuple[float, float], facilities: list[tuple[tuple[float, float], dict]]) -> float | None:
    """2-D deployment SINR: log-distance path loss from every site, strongest
    site serves, co-channel sites contribute interference."""
    links: list[dict] = []
    for facility_xy, tags in facilities:
        distance = max(_float_tag(tags, "min_link_distance_m", 10.0), math.hypot(point[0] - facility_xy[0], point[1] - facility_xy[1]))
        max_range = _float_tag(tags, "max_interference_range_m", _float_tag(tags, "coverage_radius_m", 0.0))
        if max_range > 0.0 and distance > max_range:
            continue
        tx_power_dbm = _float_tag(tags, "transmit_power_dbm", 30.0)
        path_loss_constant_db = _float_tag(tags, "path_loss_constant_db", 30.0)
        path_loss_exponent = max(0.1, _float_tag(tags, "path_loss_exponent", 3.0))
        received_dbm = tx_power_dbm - path_loss_constant_db - 10.0 * path_loss_exponent * math.log10(distance)
        links.append({
            "tags": tags,
            "received_dbm": received_dbm,
            "received_mw": _dbm_to_mw(received_dbm),
            "channel_group": str(tags.get("channel_group", "default") or "default").strip() or "default",
        })
    if not links:
        return None

    serving = max(links, key=lambda item: float(item["received_dbm"]))
    serving_tags = serving["tags"]
    serving_channel = str(serving["channel_group"])
    signal_mw = float(serving["received_mw"])
    interference_mw = 0.0
    for link in links:
        if link is serving:
            continue
        if str(link["channel_group"]) == serving_channel:
            interference_mw += float(link["received_mw"])
    noise_mw = _dbm_to_mw(_float_tag(serving_tags, "noise_power_dbm", -100.0))
    return _mw_to_db(signal_mw / max(interference_mw + noise_mw, 1e-300))


def comm_quality_from_sinr_db(sinr_db: float, low_db: float = -5.0, high_db: float = 20.0) -> float:
    if high_db <= low_db:
        high_db = low_db + 1.0
    quality = (sinr_db - low_db) / (high_db - low_db)
    return min(1.0, max(0.0, quality))


def comm_ppp_2d_quality(point: tuple[float, float], facilities: list[tuple[tuple[float, float], dict]]) -> float:
    sinr_db = comm_ppp_2d_sinr_db(point, facilities)
    if sinr_db is None:
        return 0.0
    low_db = _float_tag(facilities[0][1], "sinr_quality_min_db", -5.0)
    high_db = _float_tag(facilities[0][1], "sinr_quality_max_db", 20.0)
    return comm_quality_from_sinr_db(sinr_db, low_db, high_db)


def _q_function(x: float) -> float:
    return 0.5 * math.erfc(x / math.sqrt(2.0))


def _inverse_q(probability: float) -> float:
    p = min(1.0 - 1e-12, max(1e-12, probability))
    lo, hi = -10.0, 10.0
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if _q_function(mid) > p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _finite_blocklength_dispersion(gamma: float) -> float:
    gamma = max(0.0, gamma)
    return (1.0 - (1.0 + gamma) ** -2.0) * (math.log2(math.e) ** 2.0)


def finite_blocklength_packet_error(
    sinr_db: float,
    packet_size_bits: float = 512.0,
    blocklength_symbols: float = 300.0,
) -> float:
    """Normal-approximation finite-blocklength packet error probability."""
    gamma = 10.0 ** (sinr_db / 10.0)
    n = max(1.0, blocklength_symbols)
    rate_bpcu = max(0.0, packet_size_bits) / n
    capacity = math.log2(1.0 + gamma)
    dispersion = max(_finite_blocklength_dispersion(gamma), 1e-12)
    argument = (capacity - rate_bpcu) / math.sqrt(dispersion / n)
    return min(0.95, max(0.001, _q_function(argument)))


def finite_blocklength_rate_bpcu(
    sinr_db: float,
    target_packet_error: float = 1e-3,
    blocklength_symbols: float = 300.0,
) -> float:
    """Achievable coding rate (bits per channel use) at a target error rate."""
    gamma = 10.0 ** (sinr_db / 10.0)
    n = max(1.0, blocklength_symbols)
    capacity = math.log2(1.0 + gamma)
    dispersion = max(_finite_blocklength_dispersion(gamma), 0.0)
    backoff = math.sqrt(dispersion / n) * _inverse_q(target_packet_error)
    return max(0.0, capacity - backoff)


def comm_point_quality(point: tuple[float, float], facilities: list[tuple[tuple[float, float], dict]]) -> float:
    radius_facilities: list[tuple[tuple[float, float], dict]] = []
    ppp_facilities: list[tuple[tuple[float, float], dict]] = []
    for facility in facilities:
        model = _normalized_tag(facility[1], "comm_model", "radius_decay")
        if model == "ppp_2d_sinr":
            ppp_facilities.append(facility)
        else:
            radius_facilities.append(facility)
    return max(
        point_quality(point, radius_facilities) if radius_facilities else 0.0,
        comm_ppp_2d_quality(point, ppp_facilities) if ppp_facilities else 0.0,
    )


def comm_packet_loss_from_quality(comm_quality: float) -> float:
    q = min(1.0, max(0.0, comm_quality))
    return min(0.65, max(0.005, 0.005 + 0.58 * ((1.0 - q) ** 2.25)))


def comm_update_rate_from_quality(comm_quality: float) -> float:
    q = min(1.0, max(0.0, comm_quality))
    if q >= 0.90:
        return 20.0
    if q >= 0.75:
        return 10.0
    if q >= 0.50:
        return 5.0
    if q >= 0.30:
        return 2.0
    return 1.0


def comm_latency_from_quality(comm_quality: float) -> tuple[float, float]:
    q = min(1.0, max(0.0, comm_quality))
    packet_loss = comm_packet_loss_from_quality(q)
    mean_s = 0.10 + 0.85 * ((1.0 - q) ** 1.35) + 0.75 * packet_loss
    std_s = 0.03 + 0.22 * ((1.0 - q) ** 1.20) + 0.25 * packet_loss
    return max(0.08, mean_s), max(0.02, std_s)


def comm_metrics_from_quality(comm_quality: float) -> dict:
    latency_mean_s, latency_std_s = comm_latency_from_quality(comm_quality)
    return {
        "latency_mean_s": latency_mean_s,
        "latency_std_s": latency_std_s,
        "packet_loss_prob": comm_packet_loss_from_quality(comm_quality),
        "update_rate_hz": comm_update_rate_from_quality(comm_quality),
    }


def comm_metrics_from_sinr_db(sinr_db: float, tags: dict | None = None) -> dict:
    """Comm service metrics from a link SINR through the selected protocol."""
    tags = tags or {}
    protocol = _normalized_tag(tags, "comm_protocol", "finite_blocklength_direct")
    if protocol in {"cellular_c2_simplified", "simplified_5g", "5g_c2_simplified"}:
        return comm_metrics_from_cellular_c2_simplified(sinr_db, tags)

    packet_size_bits = max(1.0, _float_tag(tags, "packet_size_bits", 512.0))
    blocklength_symbols = max(1.0, _float_tag(tags, "blocklength_symbols", 300.0))
    bandwidth_hz = max(1.0, _float_tag(tags, "status_link_bandwidth_hz", 20_000.0))
    target_error = min(0.49, max(1e-6, _float_tag(tags, "target_packet_error_rate", 1e-3)))
    base_latency_s = max(0.0, _float_tag(tags, "base_latency_s", 0.08))
    retransmission_delay_s = max(0.0, _float_tag(tags, "retransmission_delay_s", 0.05))
    max_update_rate_hz = max(0.1, _float_tag(tags, "max_update_rate_hz", 20.0))
    min_update_rate_hz = max(0.0, _float_tag(tags, "min_update_rate_hz", 1.0))

    packet_loss = finite_blocklength_packet_error(sinr_db, packet_size_bits, blocklength_symbols)
    rate_bpcu = finite_blocklength_rate_bpcu(sinr_db, target_error, blocklength_symbols)
    effective_rate_bps = max(1.0, bandwidth_hz * rate_bpcu * max(0.0, 1.0 - packet_loss))
    raw_update_rate = effective_rate_bps / packet_size_bits
    update_rate_hz = min(max_update_rate_hz, max(min_update_rate_hz, raw_update_rate))

    tx_time_s = packet_size_bits / effective_rate_bps
    expected_retx = retransmission_delay_s * packet_loss / max(1e-3, 1.0 - packet_loss)
    latency_mean_s = base_latency_s + tx_time_s + expected_retx
    latency_std_s = max(0.02, 0.20 * latency_mean_s + 0.5 * expected_retx)
    return {
        "latency_mean_s": latency_mean_s,
        "latency_std_s": latency_std_s,
        "packet_loss_prob": packet_loss,
        "update_rate_hz": update_rate_hz,
    }


def comm_metrics_from_cellular_c2_simplified(sinr_db: float, tags: dict | None = None) -> dict:
    """Simplified cellular C2 protocol with scheduler wait, queueing under
    load, and HARQ-style retransmissions on top of the PHY error model."""
    tags = tags or {}
    packet_size_bits = max(1.0, _float_tag(tags, "packet_size_bits", 512.0))
    blocklength_symbols = max(1.0, _float_tag(tags, "blocklength_symbols", 300.0))
    bandwidth_hz = max(1.0, _float_tag(tags, "status_link_bandwidth_hz", 20_000.0))
    target_error = min(0.49, max(1e-6, _float_tag(tags, "target_packet_error_rate", 1e-3)))
    base_latency_s = max(0.0, _float_tag(tags, "base_latency_s", 0.08))
    retransmission_delay_s = max(0.0, _float_tag(tags, "retransmission_delay_s", 0.05))
    scheduler_interval_s = max(0.001, _float_tag(tags, "scheduler_interval_s", 0.02))
    max_retransmissions = max(0, int(round(_float_tag(tags, "max_retransmissions", 1.0))))
    channel_load = min(0.95, max(0.0, _float_tag(tags, "channel_load", 0.30)))
    desired_update_rate_hz = max(0.1, _float_tag(tags, "desired_update_rate_hz", 10.0))
    max_update_rate_hz = max(0.1, _float_tag(tags, "max_update_rate_hz", 20.0))
    min_update_rate_hz = max(0.0, _float_tag(tags, "min_update_rate_hz", 1.0))

    phy_packet_error = finite_blocklength_packet_error(sinr_db, packet_size_bits, blocklength_symbols)
    final_packet_loss = min(0.95, max(0.001, phy_packet_error ** (max_retransmissions + 1)))
    rate_bpcu = finite_blocklength_rate_bpcu(sinr_db, target_error, blocklength_symbols)
    available_fraction = max(0.05, 1.0 - channel_load)
    effective_rate_bps = max(1.0, bandwidth_hz * rate_bpcu * available_fraction * (1.0 - final_packet_loss))
    raw_update_rate = effective_rate_bps / packet_size_bits
    update_rate_hz = min(max_update_rate_hz, desired_update_rate_hz, max(min_update_rate_hz, raw_update_rate))

    tx_time_s = packet_size_bits / effective_rate_bps
    scheduler_wait_s = 0.5 * scheduler_interval_s
    queue_delay_s = scheduler_interval_s * channel_load / max(0.05, 1.0 - channel_load)
    if phy_packet_error >= 0.999:
        expected_extra_attempts = float(max_retransmissions)
    elif max_retransmissions <= 0:
        expected_extra_attempts = 0.0
    else:
        expected_extra_attempts = phy_packet_error * (1.0 - phy_packet_error ** max_retransmissions) / (1.0 - phy_packet_error)
    retry_delay_s = expected_extra_attempts * (scheduler_interval_s + tx_time_s + retransmission_delay_s)
    latency_mean_s = base_latency_s + scheduler_wait_s + queue_delay_s + tx_time_s + retry_delay_s
    latency_std_s = max(
        0.02,
        0.25 * scheduler_interval_s
        + 0.5 * queue_delay_s
        + retry_delay_s
        + 0.15 * latency_mean_s * channel_load,
    )
    return {
        "latency_mean_s": latency_mean_s,
        "latency_std_s": latency_std_s,
        "packet_loss_prob": final_packet_loss,
        "update_rate_hz": update_rate_hz,
    }


# ---------------------------------------------------------------------------
# Surveillance site models
# ---------------------------------------------------------------------------

def surveillance_remote_id_metrics(
    point: tuple[float, float],
    facilities: list[tuple[tuple[float, float], dict]],
) -> dict | None:
    """Network Remote-ID receiver: sigmoid reception quality over distance,
    detection = receiver availability x backend success x reception."""
    best: dict | None = None
    for facility_xy, tags in facilities:
        distance = math.hypot(point[0] - facility_xy[0], point[1] - facility_xy[1])
        radius = max(0.0, _float_tag(tags, "coverage_radius_m", 0.0))
        if radius > 0.0 and distance > radius:
            continue
        d50 = _float_tag(tags, "remote_id_d50_m", max(1.0, radius * 0.5) if radius > 0.0 else 1000.0)
        transition = _float_tag(tags, "remote_id_transition_m", max(1.0, d50 * 0.25))
        q_rx = sigmoid_decay(distance, d50, transition)

        receiver_availability = min(1.0, max(0.0, _float_tag(tags, "receiver_availability", 0.99)))
        backend_success_rate = min(1.0, max(0.0, _float_tag(tags, "backend_success_rate", 0.94)))
        detection_probability = receiver_availability * backend_success_rate * q_rx

        nominal_rate = max(0.01, _float_tag(tags, "remote_id_nominal_rate_hz", _float_tag(tags, "nominal_remote_id_rate_hz", 2.36)))
        min_rate = min(nominal_rate, max(0.0, _float_tag(tags, "remote_id_min_update_rate_hz", 0.2)))
        update_rate_hz = min_rate + q_rx * (nominal_rate - min_rate)

        base_latency = max(0.0, _float_tag(tags, "remote_id_base_latency_s", _float_tag(tags, "surveillance_base_latency_s", 1.2)))
        extra_gap_latency = max(0.0, _float_tag(tags, "remote_id_extra_gap_latency_s", _float_tag(tags, "extra_gap_latency_s", 1.5)))
        latency_mean_s = base_latency + (1.0 - q_rx) * extra_gap_latency
        base_latency_std = max(0.0, _float_tag(tags, "remote_id_latency_std_s", _float_tag(tags, "latency_std_s", 0.8)))
        latency_std_s = base_latency_std + (1.0 - q_rx) * 0.5 * extra_gap_latency

        source_position_error = max(0.0, _float_tag(tags, "source_position_error_std_m", 5.0))
        source_velocity_error = max(0.0, _float_tag(tags, "source_velocity_error_std_mps", 1.0))
        source_altitude_error = max(0.0, _float_tag(tags, "source_altitude_error_std_m", 10.0))
        metrics = {
            "quality": q_rx,
            "reception_quality": q_rx,
            "distance_m": distance,
            "detection_probability": detection_probability,
            "update_rate_hz": update_rate_hz,
            "latency_mean_s": latency_mean_s,
            "latency_std_s": latency_std_s,
            "position_error_std_m": source_position_error,
            "velocity_error_std_mps": source_velocity_error,
            "altitude_error_std_m": source_altitude_error,
        }
        if best is None or metrics["detection_probability"] > best["detection_probability"]:
            best = metrics
    return best


def surveillance_metrics_from_quality(quality: float) -> dict:
    q = min(1.0, max(0.0, quality))
    return {
        "quality": q,
        "detection_probability": max(0.1, q),
        "position_error_std_m": max(0.5, 3.0 / max(q, 0.2)),
        "velocity_error_std_mps": max(0.15, 0.8 / max(q, 0.2)),
        "altitude_error_std_m": max(0.8, 4.0 / max(q, 0.2)),
        "latency_mean_s": max(0.1, 0.8 / max(q, 0.2)),
        "latency_std_s": max(0.03, 0.2 / max(q, 0.2)),
        "update_rate_hz": 10.0 if q >= 0.75 else 5.0,
    }


def surveillance_point_metrics(point: tuple[float, float], facilities: list[tuple[tuple[float, float], dict]]) -> dict:
    radius_facilities: list[tuple[tuple[float, float], dict]] = []
    remote_id_facilities: list[tuple[tuple[float, float], dict]] = []
    for facility in facilities:
        model = _normalized_tag(facility[1], "surveillance_model", "radius_decay")
        if model in {"remote_id_network_receiver", "remote_id_receiver", "network_remote_id"}:
            remote_id_facilities.append(facility)
        else:
            radius_facilities.append(facility)
    best_radius_quality = point_quality(point, radius_facilities) if radius_facilities else 0.0
    best = surveillance_metrics_from_quality(best_radius_quality)
    remote_id = surveillance_remote_id_metrics(point, remote_id_facilities) if remote_id_facilities else None
    if remote_id is not None and (
        not radius_facilities
        or remote_id["detection_probability"] >= best["detection_probability"]
    ):
        best = remote_id
    return best


# ---------------------------------------------------------------------------
# Sites document loading
# ---------------------------------------------------------------------------

def load_infrastructure_sites(path: str) -> dict:
    """Load and validate an infrastructure-sites document (the editor's
    ``infrastructure_support_points.json`` sidecar).

    The site-only format ``{"sites": [...]}`` is supported, optionally with a
    top-level ``corridor_overrides`` mapping of authored per-corridor
    measurements. A document with ONLY ``corridor_overrides`` (pure measured
    mode) is also valid. The retired point-sample export (per-corridor
    ``points`` records) is rejected with an explicit error.
    """
    with open(path, "r", encoding="utf-8") as f:
        document = json.load(f)
    if not isinstance(document, dict) or (
        "sites" not in document and "corridor_overrides" not in document
    ):
        raise ValueError(
            f"Infrastructure support file {path} is not a site-only document: "
            "expected a top-level 'sites' list "
            '({"sites": [{"coordinates": {...}, "tags": {...}}]}) and/or a '
            "'corridor_overrides' mapping. "
            "Legacy point-sample exports are not supported; re-export the "
            "scenario with a current Airspace Network Editor."
        )
    sites = document.get("sites", [])
    if not isinstance(sites, list):
        raise ValueError(
            f"Infrastructure support file {path} has an invalid 'sites' entry; "
            "expected a list of site records."
        )
    overrides = document.get("corridor_overrides", {})
    if not isinstance(overrides, dict) or any(
        not isinstance(metrics, dict) for metrics in overrides.values()
    ):
        raise ValueError(
            f"Infrastructure support file {path} has an invalid "
            "'corridor_overrides' entry; expected a mapping of corridor id -> "
            "metric mapping."
        )
    return document


def _site_xy(site: dict, projection) -> tuple[float, float] | None:
    """Resolve a site's position in the simulator's network frame.

    Prefers reprojecting the authored lat/lon through the network's own
    projection so site and corridor coordinates share one frame. The sidecar's
    ``x_m``/``y_m`` (editor-frame) values are only used when the network has no
    projection (e.g. programmatically built networks).
    """
    coordinates = site.get("coordinates")
    if not isinstance(coordinates, dict):
        return None
    lat = coordinates.get("lat")
    lon = coordinates.get("lon")
    if projection is not None and lat not in {None, ""} and lon not in {None, ""}:
        try:
            return projection.to_xy(float(lat), float(lon))
        except (TypeError, ValueError):
            return None
    x_m = coordinates.get("x_m")
    y_m = coordinates.get("y_m")
    if x_m not in {None, ""} and y_m not in {None, ""}:
        try:
            return float(x_m), float(y_m)
        except (TypeError, ValueError):
            return None
    return None


def _site_dimensions(tags: dict) -> list[str]:
    infra_type = str(tags.get("infrastructure_type", "")).strip().lower()
    object_type = str(tags.get("object_type", "")).strip().lower()
    if object_type != "infrastructure" and not infra_type:
        return []
    dimensions = [item.strip().lower() for item in str(tags.get("support_dimension", "")).replace(";", ",").split(",") if item.strip()]
    if not dimensions:
        if "communication" in infra_type or infra_type.startswith("comm"):
            dimensions = ["comm"]
        elif "navigation" in infra_type or infra_type.startswith("nav"):
            dimensions = ["nav"]
        elif "surveillance" in infra_type or infra_type.startswith("surv"):
            dimensions = ["surveillance"]
    return [dimension for dimension in dimensions if dimension in _SUPPORT_DIMENSIONS]


class InfrastructureSupportField:
    """Per-position CNS support queries over a set of infrastructure sites.

    ``facilities`` maps each support dimension (``comm``/``nav``/
    ``surveillance``) to a list of ``((x_m, y_m), tags)`` site records in the
    simulator's network frame. This is the building block for per-position
    runtime support queries; the network-wide aggregation in
    :func:`derive_support_settings` is built on the same queries.
    """

    def __init__(self, facilities: dict[str, list[tuple[tuple[float, float], dict]]]):
        self.facilities = {
            dimension: list(facilities.get(dimension, []))
            for dimension in _SUPPORT_DIMENSIONS
        }

    @classmethod
    def from_document(cls, sites_document: dict, network=None) -> "InfrastructureSupportField":
        """Build the field from a sites document, positioning every site in the
        frame of *network* (its OSM projection) when one is provided."""
        projection = getattr(network, "projection", None) if network is not None else None
        facilities: dict[str, list[tuple[tuple[float, float], dict]]] = {
            dimension: [] for dimension in _SUPPORT_DIMENSIONS
        }
        for site in sites_document.get("sites", []):
            if not isinstance(site, dict):
                continue
            tags = site.get("tags")
            if not isinstance(tags, dict):
                continue
            tags = {str(key): str(value) for key, value in tags.items()}
            dimensions = _site_dimensions(tags)
            if not dimensions:
                continue
            xy = _site_xy(site, projection)
            if xy is None:
                continue
            for dimension in dimensions:
                facilities[dimension].append((xy, tags))
        return cls(facilities)

    def __bool__(self) -> bool:
        return any(self.facilities.values())

    def nav_metrics_at(self, x: float, y: float) -> dict:
        return nav_point_metrics((float(x), float(y)), self.facilities["nav"])

    def comm_quality_at(self, x: float, y: float) -> float:
        return comm_point_quality((float(x), float(y)), self.facilities["comm"])

    def comm_sinr_db_at(self, x: float, y: float) -> float | None:
        ppp = self._ppp_comm_facilities()
        if not ppp:
            return None
        return comm_ppp_2d_sinr_db((float(x), float(y)), ppp)

    def comm_metrics_at(self, x: float, y: float) -> dict:
        ppp = self._ppp_comm_facilities()
        if ppp:
            sinr = comm_ppp_2d_sinr_db((float(x), float(y)), ppp)
            if sinr is not None:
                return comm_metrics_from_sinr_db(sinr, ppp[0][1])
        return comm_metrics_from_quality(self.comm_quality_at(x, y))

    def surveillance_metrics_at(self, x: float, y: float) -> dict:
        return surveillance_point_metrics((float(x), float(y)), self.facilities["surveillance"])

    def _ppp_comm_facilities(self) -> list[tuple[tuple[float, float], dict]]:
        return [
            facility
            for facility in self.facilities["comm"]
            if _normalized_tag(facility[1], "comm_model", "radius_decay") == "ppp_2d_sinr"
        ]


# ---------------------------------------------------------------------------
# Export-time aggregation, reproduced at load time
# ---------------------------------------------------------------------------

def _corridor_sample_points(corridor, node_lookup) -> list[tuple[float, float]]:
    """Sample a corridor at its authored waypoints plus every segment
    midpoint (the editor's export-time sampling scheme)."""
    points: list[tuple[float, float]] = []
    for item in getattr(corridor, "route_points", None) or []:
        if not isinstance(item, dict):
            continue
        if item.get("kind") == "node":
            node = node_lookup.get(str(item.get("node_id", "")))
            if node is not None:
                points.append((float(node.x), float(node.y)))
        elif item.get("kind") == "coord":
            points.append((float(item["x"]), float(item["y"])))
    if not points:
        points = [(float(p[0]), float(p[1])) for p in getattr(corridor, "raw_waypoints", [])]
    samples = list(points)
    for a, b in zip(points, points[1:]):
        samples.append(((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0))
    return samples


def derive_infrastructure_support(sites_document: dict, network) -> dict:
    """Aggregate infrastructure-site support over the loaded network.

    Reproduces the editor's export-time corridor sampling and aggregation:
    every corridor is sampled at its waypoints and segment midpoints, the
    per-point site-model metrics are averaged per corridor and then across
    corridors. Returns the editor's aggregate structure (``base_comm_quality``,
    ``base_nav_quality``, ``navigation``/``surveillance`` metric blocks,
    per-corridor records, surveillance coverage ids) plus ``corridor_support``:
    the corridor-resolved comm/nav quality records keyed by runtime
    corridor_id, containing only corridors the sites actually cover
    (see :func:`corridor_support_map`).

    Corridors are the simulator's runtime corridors, so a way the loader
    auto-split contributes one record per segment and coverage ids name the
    runtime segment ids consumed by the surveillance service.
    """
    field = InfrastructureSupportField.from_document(sites_document, network)
    facilities = field.facilities
    if not any(facilities.values()):
        return {}

    corridor_records: list[dict] = []
    corridor_support: dict[str, dict] = {}
    quality_values = {"comm": [], "nav": [], "surveillance": []}
    nav_position_errors: list[float] = []
    nav_velocity_errors: list[float] = []
    nav_altitude_errors: list[float] = []
    surveillance_detection_values: list[float] = []
    surveillance_update_values: list[float] = []
    surveillance_latency_mean_values: list[float] = []
    surveillance_latency_std_values: list[float] = []
    surveillance_position_errors: list[float] = []
    surveillance_velocity_errors: list[float] = []
    surveillance_altitude_errors: list[float] = []
    comm_sinr_values: list[float] = []
    comm_sinr_tags: dict | None = None
    covered_surveillance_corridors: list[str] = []

    node_lookup = getattr(network, "nodes", {}) or {}
    for corridor in getattr(network, "corridors", {}).values():
        samples = _corridor_sample_points(corridor, node_lookup)
        if not samples:
            continue
        record: dict = {"corridor_id": str(getattr(corridor, "corridor_id", "") or "")}
        for dimension in _SUPPORT_DIMENSIONS:
            if not facilities[dimension]:
                continue
            if dimension == "comm":
                point_qualities = [comm_point_quality(point, facilities[dimension]) for point in samples]
                ppp_facilities = field._ppp_comm_facilities()
                point_sinrs = [
                    sinr
                    for point in samples
                    for sinr in [comm_ppp_2d_sinr_db(point, ppp_facilities)]
                    if sinr is not None
                ] if ppp_facilities else []
                if point_sinrs:
                    avg_sinr = sum(point_sinrs) / len(point_sinrs)
                    record["comm_sinr_db_avg"] = avg_sinr
                    comm_sinr_values.append(avg_sinr)
                    if comm_sinr_tags is None:
                        comm_sinr_tags = dict(ppp_facilities[0][1])
            elif dimension == "nav":
                point_metrics = [nav_point_metrics(point, facilities[dimension]) for point in samples]
                point_qualities = [float(metrics["quality"]) for metrics in point_metrics]
                avg_position_error = sum(float(metrics["position_error_std_m"]) for metrics in point_metrics) / len(point_metrics)
                avg_velocity_error = sum(float(metrics["velocity_error_std_mps"]) for metrics in point_metrics) / len(point_metrics)
                avg_altitude_error = sum(float(metrics["altitude_error_std_m"]) for metrics in point_metrics) / len(point_metrics)
                record["nav_position_error_std_m"] = avg_position_error
                record["nav_velocity_error_std_mps"] = avg_velocity_error
                record["nav_altitude_error_std_m"] = avg_altitude_error
                nav_position_errors.append(avg_position_error)
                nav_velocity_errors.append(avg_velocity_error)
                nav_altitude_errors.append(avg_altitude_error)
            else:
                point_metrics = [surveillance_point_metrics(point, facilities[dimension]) for point in samples]
                point_qualities = [float(metrics["quality"]) for metrics in point_metrics]
                avg_detection = sum(float(metrics["detection_probability"]) for metrics in point_metrics) / len(point_metrics)
                avg_update = sum(float(metrics["update_rate_hz"]) for metrics in point_metrics) / len(point_metrics)
                avg_latency = sum(float(metrics["latency_mean_s"]) for metrics in point_metrics) / len(point_metrics)
                avg_latency_std = sum(float(metrics["latency_std_s"]) for metrics in point_metrics) / len(point_metrics)
                avg_position_error = sum(float(metrics["position_error_std_m"]) for metrics in point_metrics) / len(point_metrics)
                avg_velocity_error = sum(float(metrics["velocity_error_std_mps"]) for metrics in point_metrics) / len(point_metrics)
                avg_altitude_error = sum(float(metrics["altitude_error_std_m"]) for metrics in point_metrics) / len(point_metrics)
                record["surveillance_detection_probability_avg"] = avg_detection
                record["surveillance_update_rate_hz_avg"] = avg_update
                record["surveillance_latency_mean_s_avg"] = avg_latency
                record["surveillance_latency_std_s_avg"] = avg_latency_std
                record["surveillance_position_error_std_m"] = avg_position_error
                record["surveillance_velocity_error_std_mps"] = avg_velocity_error
                record["surveillance_altitude_error_std_m"] = avg_altitude_error
                surveillance_detection_values.append(avg_detection)
                surveillance_update_values.append(avg_update)
                surveillance_latency_mean_values.append(avg_latency)
                surveillance_latency_std_values.append(avg_latency_std)
                surveillance_position_errors.append(avg_position_error)
                surveillance_velocity_errors.append(avg_velocity_error)
                surveillance_altitude_errors.append(avg_altitude_error)
            min_quality = min(point_qualities)
            avg_quality = sum(point_qualities) / len(point_qualities)
            record[f"{dimension}_quality_min"] = min_quality
            record[f"{dimension}_quality_avg"] = avg_quality
            if avg_quality > 0.0:
                quality_values[dimension].append(avg_quality)
            if (
                dimension == "surveillance"
                and record.get("surveillance_detection_probability_avg", avg_quality) >= 0.50
                and record["corridor_id"]
            ):
                covered_surveillance_corridors.append(str(record["corridor_id"]))
        corridor_records.append(record)

        # Corridor-resolved comm/nav support (quality channel): a corridor is
        # covered when its sampled quality is above zero (or a PPP comm link
        # reaches it at all); uncovered corridors get NO entry so their
        # effective quality stays the no-coverage baseline.
        support_entry: dict = {}
        if facilities["comm"] and (
            record.get("comm_quality_avg", 0.0) > 0.0 or "comm_sinr_db_avg" in record
        ):
            comm_quality = float(record.get("comm_quality_avg", 0.0))
            if "comm_sinr_db_avg" in record:
                corridor_comm_metrics = comm_metrics_from_sinr_db(
                    float(record["comm_sinr_db_avg"]), comm_sinr_tags or {}
                )
            else:
                corridor_comm_metrics = comm_metrics_from_quality(comm_quality)
            support_entry.update({
                "comm_quality": comm_quality,
                "comm_latency_mean_s": float(corridor_comm_metrics["latency_mean_s"]),
                "comm_latency_std_s": float(corridor_comm_metrics["latency_std_s"]),
                "comm_packet_loss_prob": float(corridor_comm_metrics["packet_loss_prob"]),
                "comm_update_rate_hz": float(corridor_comm_metrics["update_rate_hz"]),
            })
        if facilities["nav"] and record.get("nav_quality_avg", 0.0) > 0.0:
            support_entry.update({
                "nav_quality": float(record["nav_quality_avg"]),
                "nav_position_error_std_m": float(record["nav_position_error_std_m"]),
                "nav_velocity_error_std_mps": float(record["nav_velocity_error_std_mps"]),
                "nav_altitude_error_std_m": float(record["nav_altitude_error_std_m"]),
            })
        if support_entry and record["corridor_id"]:
            corridor_support[str(record["corridor_id"])] = support_entry

    result: dict = {
        "facilities": {dimension: len(items) for dimension, items in facilities.items()},
        "corridors": corridor_records,
        "corridor_support": corridor_support,
    }
    if quality_values["comm"]:
        result["base_comm_quality"] = min(0.99, max(0.2, sum(quality_values["comm"]) / len(quality_values["comm"])))
    if comm_sinr_values:
        result["base_comm_sinr_db"] = sum(comm_sinr_values) / len(comm_sinr_values)
        result["comm_model"] = "ppp_2d_sinr"
        result["comm_model_tags"] = comm_sinr_tags or {}
    if quality_values["nav"]:
        result["base_nav_quality"] = min(0.99, max(0.2, sum(quality_values["nav"]) / len(quality_values["nav"])))
        if nav_position_errors:
            result["navigation"] = {
                "position_error_std_m": sum(nav_position_errors) / len(nav_position_errors),
                "velocity_error_std_mps": sum(nav_velocity_errors) / len(nav_velocity_errors),
                "altitude_error_std_m": sum(nav_altitude_errors) / len(nav_altitude_errors),
            }
    if quality_values["surveillance"]:
        avg_surv = min(0.995, max(0.0, sum(quality_values["surveillance"]) / len(quality_values["surveillance"])))
        avg_detection = (
            sum(surveillance_detection_values) / len(surveillance_detection_values)
            if surveillance_detection_values
            else max(0.1, avg_surv)
        )
        result["surveillance"] = {
            "enabled": bool(covered_surveillance_corridors),
            "coverage_corridor_ids": ",".join(sorted(set(covered_surveillance_corridors))),
            "detection_probability": min(0.995, max(0.1, avg_detection)),
            "position_error_std_m": (
                sum(surveillance_position_errors) / len(surveillance_position_errors)
                if surveillance_position_errors
                else max(0.5, 3.0 / max(avg_surv, 0.2))
            ),
            "velocity_error_std_mps": (
                sum(surveillance_velocity_errors) / len(surveillance_velocity_errors)
                if surveillance_velocity_errors
                else max(0.15, 0.8 / max(avg_surv, 0.2))
            ),
            "altitude_error_std_m": (
                sum(surveillance_altitude_errors) / len(surveillance_altitude_errors)
                if surveillance_altitude_errors
                else max(0.8, 4.0 / max(avg_surv, 0.2))
            ),
            "latency_mean_s": (
                sum(surveillance_latency_mean_values) / len(surveillance_latency_mean_values)
                if surveillance_latency_mean_values
                else max(0.1, 0.8 / max(avg_surv, 0.2))
            ),
            "latency_std_s": (
                sum(surveillance_latency_std_values) / len(surveillance_latency_std_values)
                if surveillance_latency_std_values
                else max(0.03, 0.2 / max(avg_surv, 0.2))
            ),
            "update_rate_hz": (
                sum(surveillance_update_values) / len(surveillance_update_values)
                if surveillance_update_values
                else (10.0 if avg_surv >= 0.75 else 5.0)
            ),
        }
    return result


def derive_support_settings(sites_document: dict, network, *, support: dict | None = None) -> dict:
    """Derive simulator support conditions from an infrastructure-sites
    document against the loaded network.

    ``support`` may carry a precomputed :func:`derive_infrastructure_support`
    result so callers that also need the corridor-resolved map do not sample
    the network twice.

    Returns a dict mirroring the ``uncertainty`` configuration structure with
    only the keys the sites determine (the same keys the editor's export used
    to write into ``<uncertainty>``; values are unrounded here):

    - ``enabled``
    - ``navigation``: position/velocity/altitude error stds
    - ``communication``: latency_mean_s, latency_std_s, packet_loss_prob,
      update_rate_hz
    - ``surveillance``: enabled, coverage_corridor_ids, update_rate_hz,
      latency_mean_s, latency_std_s, detection_probability, and
      position/velocity/altitude error stds

    Returns ``{}`` when the document contributes no support (no usable sites).
    """
    if support is None:
        support = derive_infrastructure_support(sites_document, network)
    if not support:
        return {}

    derived: dict = {"enabled": True}
    if "base_nav_quality" in support:
        nav_quality = max(0.2, float(support["base_nav_quality"]))
        nav_metrics = support.get("navigation")
        if not isinstance(nav_metrics, dict):
            nav_metrics = {}
        derived["navigation"] = {
            "position_error_std_m": float(nav_metrics.get("position_error_std_m", max(0.5, 2.0 / nav_quality))),
            "velocity_error_std_mps": float(nav_metrics.get("velocity_error_std_mps", max(0.15, 0.5 / nav_quality))),
            "altitude_error_std_m": float(nav_metrics.get("altitude_error_std_m", max(0.8, 3.0 / nav_quality))),
        }
    if "base_comm_quality" in support:
        comm_quality = min(1.0, max(0.0, float(support["base_comm_quality"])))
        if "base_comm_sinr_db" in support:
            comm_model_tags = support.get("comm_model_tags")
            comm_metrics = comm_metrics_from_sinr_db(
                float(support["base_comm_sinr_db"]),
                comm_model_tags if isinstance(comm_model_tags, dict) else {},
            )
        else:
            comm_metrics = comm_metrics_from_quality(comm_quality)
        derived["communication"] = {
            "latency_mean_s": float(comm_metrics["latency_mean_s"]),
            "latency_std_s": float(comm_metrics["latency_std_s"]),
            "packet_loss_prob": float(comm_metrics["packet_loss_prob"]),
            "update_rate_hz": float(comm_metrics["update_rate_hz"]),
        }
    surveillance_support = support.get("surveillance")
    if isinstance(surveillance_support, dict):
        derived["surveillance"] = {
            "enabled": bool(surveillance_support.get("enabled", False)),
            "coverage_corridor_ids": str(surveillance_support.get("coverage_corridor_ids", "")),
            "update_rate_hz": float(surveillance_support.get("update_rate_hz", 5.0)),
            "latency_mean_s": float(surveillance_support.get("latency_mean_s", 0.5)),
            "latency_std_s": float(surveillance_support.get("latency_std_s", 0.1)),
            "detection_probability": float(surveillance_support.get("detection_probability", 0.95)),
            "position_error_std_m": float(surveillance_support.get("position_error_std_m", 2.0)),
            "velocity_error_std_mps": float(surveillance_support.get("velocity_error_std_mps", 0.5)),
            "altitude_error_std_m": float(surveillance_support.get("altitude_error_std_m", 3.0)),
        }
    if len(derived) == 1:
        # Sites existed but produced no support on any corridor: derive nothing
        # rather than flipping uncertainty on with all-default values.
        return {}
    return derived


def merge_derived_uncertainty(uncertainty_cfg: dict, derived: dict, explicit_paths: set) -> dict:
    """Fill derived support values into an uncertainty config section.

    ``explicit_paths`` is the set of dotted uncertainty keys the user set in
    their simulation config (e.g. ``{"enabled",
    "navigation.position_error_std_m"}``); those keys always keep the user's
    value. Derived values only fill keys the user left unset.
    """
    effective = deepcopy(uncertainty_cfg) if isinstance(uncertainty_cfg, dict) else {}
    explicit_paths = set(explicit_paths or ())
    for key, value in derived.items():
        if isinstance(value, dict):
            section = effective.get(key)
            if not isinstance(section, dict):
                section = {}
                effective[key] = section
            for leaf, leaf_value in value.items():
                if f"{key}.{leaf}" not in explicit_paths:
                    section[leaf] = leaf_value
        elif key not in explicit_paths:
            effective[key] = value
    return effective


# ---------------------------------------------------------------------------
# Corridor-resolved support attachment (Stage 2)
# ---------------------------------------------------------------------------

# Metric keys a corridor_overrides record may author. Quality keys are the
# runtime-consumed channel; the remaining keys are carried on the attachment
# for instrumentation and Stage-3 consumers.
CORRIDOR_OVERRIDE_KEYS = frozenset({
    "comm_quality",
    "comm_latency_mean_s",
    "comm_latency_std_s",
    "comm_packet_loss_prob",
    "comm_update_rate_hz",
    "nav_quality",
    "nav_position_error_std_m",
    "nav_velocity_error_std_mps",
    "nav_altitude_error_std_m",
})

_QUALITY_OVERRIDE_KEYS = frozenset({"comm_quality", "nav_quality"})


def corridor_support_map(
    support: dict,
    sites_document: dict,
    network,
    *,
    no_coverage_comm_quality: float | None = None,
    no_coverage_nav_quality: float | None = None,
) -> dict[str, dict]:
    """Build the per-corridor support mapping the runtime attaches to
    ``Corridor.infrastructure_support``.

    ``support`` is a :func:`derive_infrastructure_support` result (``{}`` when
    the document has no usable sites). Precedence per corridor and key:
    measured ``corridor_overrides`` value > derived-from-sites value >
    no-coverage fallback. The fallbacks (the environment model's base
    qualities as configured, BEFORE any network-wide derived aggregate) are
    only pinned onto uncovered corridors for a dimension in which sites cover
    at least one corridor — that is exactly when the network-wide aggregate
    would otherwise leak coverage onto corridors the devices do not reach. A
    dimension with no coverage anywhere stays fully global.

    Unknown override corridor ids produce one warning (not an error); unknown
    metric keys produce one warning and are ignored. An override naming a
    corridor that the loader auto-split (``<id>__sN`` siblings exist) prints
    an informative note, because the authored id names segment 1 only.
    """
    support = support if isinstance(support, dict) else {}
    derived_map = support.get("corridor_support")
    derived_map = derived_map if isinstance(derived_map, dict) else {}
    corridor_ids = [str(cid) for cid in (getattr(network, "corridors", {}) or {})]
    corridor_id_set = set(corridor_ids)

    result: dict[str, dict] = {
        corridor_id: dict(entry)
        for corridor_id, entry in derived_map.items()
        if corridor_id in corridor_id_set
    }

    # No-coverage fallbacks: only for dimensions where sites cover at least
    # one corridor (otherwise the quality channel stays global for that
    # dimension and the base config applies uniformly).
    comm_covered_somewhere = any("comm_quality" in entry for entry in result.values())
    nav_covered_somewhere = any("nav_quality" in entry for entry in result.values())
    for corridor_id in corridor_ids:
        entry = result.get(corridor_id)
        if comm_covered_somewhere and no_coverage_comm_quality is not None:
            if entry is None:
                entry = result[corridor_id] = {}
            entry.setdefault("comm_quality", float(no_coverage_comm_quality))
        if nav_covered_somewhere and no_coverage_nav_quality is not None:
            if entry is None:
                entry = result[corridor_id] = {}
            entry.setdefault("nav_quality", float(no_coverage_nav_quality))

    # Measured corridor overrides: highest precedence, never degraded by the
    # site derivation. Environment modifiers still apply at runtime —
    # measurements are a baseline, not a hard pin.
    overrides = sites_document.get("corridor_overrides", {}) if isinstance(sites_document, dict) else {}
    unknown_ids: list[str] = []
    unknown_keys: set[str] = set()
    if isinstance(overrides, dict):
        for raw_id, metrics in overrides.items():
            corridor_id = str(raw_id)
            if not isinstance(metrics, dict):
                continue
            if corridor_id not in corridor_id_set:
                unknown_ids.append(corridor_id)
                continue
            split_siblings = sorted(
                other
                for other in corridor_ids
                if other.startswith(f"{corridor_id}__s")
            )
            if split_siblings:
                print(
                    f"Note: corridor_overrides entry {corridor_id!r} matches an "
                    "auto-split corridor; it applies to segment 1 only. Add "
                    "entries for the sibling segment id(s) "
                    f"{', '.join(split_siblings)} if the whole way was measured."
                )
            entry = result.setdefault(corridor_id, {})
            for key, value in metrics.items():
                key = str(key)
                if key not in CORRIDOR_OVERRIDE_KEYS:
                    unknown_keys.add(key)
                    continue
                try:
                    numeric = float(value)
                except (TypeError, ValueError):
                    unknown_keys.add(key)
                    continue
                if key in _QUALITY_OVERRIDE_KEYS:
                    numeric = min(1.0, max(0.0, numeric))
                entry[key] = numeric
    if unknown_ids:
        print(
            "Warning: corridor_overrides names corridor id(s) not present in "
            f"the loaded network (ignored): {', '.join(sorted(unknown_ids))}"
        )
    if unknown_keys:
        print(
            "Warning: corridor_overrides contains unknown metric key(s) "
            f"(ignored): {', '.join(sorted(unknown_keys))}"
        )

    return {corridor_id: entry for corridor_id, entry in result.items() if entry}
