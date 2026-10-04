"""CNS infrastructure-site models and support-condition derivation.

This module owns the "device parameters -> service quality" mapping the
airspace editor (now LOFT-Edit) used to run at export time. A CNS site is a
GEOGRAPHIC OBJECT, so its position and its parameters live together on one
element of one file: the ``input.infrastructure_file`` OSM document
(``network/infrastructure.osm``). It is a normal ``.osm`` layer — JOSM opens
it next to the airspace network — carrying one ``<node>`` per site with

- ``lat``/``lon`` attributes for the position,
- a ``node_id`` tag naming the site,
- a ``node_type`` tag in ``comm_site`` / ``nav_site`` /
  ``surv_site`` selecting the support dimension, and
- every canonical device parameter as an ordinary node tag
  (``coverage_radius``, ``comm_model``, ``rtk_baseline_midpoint``, ...).

There is no join with any other file. The airspace network ``.osm`` contains
zero infrastructure content, and ways/relations in the infrastructure document
are ignored.

:func:`load_infrastructure_sites` reads that document into the sites document
the derivation functions consume, projecting each site into the simulator's
network frame with the loaded network's projection. The derived support
conditions are the ones the editor previously baked into the exported
``<uncertainty>`` section: navigation error stds, communication
latency/loss/update-rate, and surveillance parameters with per-corridor
coverage ids. The support dimension of every site derives from its section /
``node_type`` (``comm_site`` -> comm, ``nav_site`` -> nav,
``surv_site`` -> surv).

The site models are faithful ports of the original editor implementations,
and this module is now their only copy: LOFT-Edit calls
:func:`derive_infrastructure_support` instead of carrying its own. They are
radius_decay and rtk_single_base (navigation),
ppp_2d_sinr with the finite_blocklength_direct and cellular_c2_simplified
protocols (communication), and radius_decay and remote_id_network_receiver
(surveillance). Vehicle-velocity error stds are not authorable site
parameters; the models use their built-in defaults.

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
  ``uncertainty.nav.*`` error stds and ``uncertainty.comm.*``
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

The additional configuration carries authored per-corridor measurements in its
``<corridor_overrides>`` section
(``<corridor corridor_id="c3" comm_quality="0.9" nav_quality="0.85"/>``). That
table is not geographic — it is keyed by corridor_id — so it stays in
``additional.xml`` rather than moving to the infrastructure layer. Overrides
take highest precedence for their corridor and are never degraded by other
sites' derivation; a scenario with only ``corridor_overrides`` and no
infrastructure file is valid (pure measured mode).

The :class:`InfrastructureSupportField` API exposes the underlying
per-position site models so a future step can move from per-corridor
averages to per-position runtime queries.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from copy import deepcopy

from loft.core.corridor_frame import resample_along_path


# ---------------------------------------------------------------------------
# Tag parsing helpers (ported from the editor)
# ---------------------------------------------------------------------------

_SUPPORT_DIMENSIONS = ("comm", "nav", "surv")

#: Spacing of the corridor coverage samples, in metres. A physical knob: the
#: number of samples follows from the corridor's length, never the reverse.
CORRIDOR_SAMPLE_SPACING_M = 20.0

#: A sampled interval counts as surveilled at or above this detection
#: probability...
SURV_DETECTION_MIN = 0.50

#: ...and a corridor counts as surveilled when at least this fraction of its
#: length is.
SURV_COVERED_FRACTION_MIN = 0.50

# Support dimension by infrastructure-site node_type.
SITE_NODE_TYPE_DIMENSIONS = {
    "comm_site": "comm",
    "nav_site": "nav",
    "surv_site": "surv",
}

# Vehicle-velocity error stds are not authorable site parameters; the models
# use these built-in defaults (the editor's historical default values).
RTK_FIXED_VELOCITY_ERROR = 0.05
STANDALONE_VELOCITY_ERROR = 0.50
SOURCE_VELOCITY_ERROR_STD = 1.0


def _float_tag(tags: dict, key: str, default: float) -> float:
    raw = tags.get(key)
    if raw is None or str(raw).strip() == "":
        return float(default)
    try:
        value = float(str(raw).strip())
    except ValueError:
        return float(default)
    return value if math.isfinite(value) else float(default)


def _normalized_tag(tags: dict, key: str, default: str = "") -> str:
    return str(tags.get(key, default) or default).strip().lower()


# ---------------------------------------------------------------------------
# Generic radius-decay site model
# ---------------------------------------------------------------------------

def facility_quality_at_distance(tags: dict, distance_m: float) -> float:
    """Piecewise-linear radius-decay quality: max inside the core radius,
    linear falloff to min at the coverage edge, zero outside."""
    radius = max(0.0, _float_tag(tags, "coverage_radius", 0.0))
    if radius <= 0.0 or distance_m > radius:
        return 0.0
    core = min(radius, max(0.0, _float_tag(tags, "core_radius", 0.0)))
    max_quality = min(1.0, max(0.0, _float_tag(tags, "max_quality", 0.85)))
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
        radius = max(0.0, _float_tag(tags, "coverage_radius", 0.0))
        if radius > 0.0 and distance > radius:
            continue
        midpoint = _float_tag(tags, "rtk_baseline_midpoint", 16_000.0)
        transition = _float_tag(tags, "rtk_baseline_transition", 4_000.0)
        distance_quality = sigmoid_decay(distance, midpoint, transition)
        correction_quality = min(1.0, max(0.0, _float_tag(tags, "rtk_correction_quality", _float_tag(tags, "max_quality", 0.95))))
        link_quality = min(1.0, max(0.0, _float_tag(tags, "rtk_correction_link_quality", 1.0)))
        max_quality = min(1.0, max(0.0, _float_tag(tags, "max_quality", 0.95)))
        min_quality = min(max_quality, max(0.0, _float_tag(tags, "min_quality", 0.20)))
        raw_quality = distance_quality * correction_quality * link_quality
        nav_quality = min_quality + (max_quality - min_quality) * raw_quality

        fixed_h = max(0.0, _float_tag(tags, "rtk_fixed_horizontal_error", 0.05))
        standalone_h = max(fixed_h, _float_tag(tags, "standalone_horizontal_error", 2.0))
        fixed_v = max(0.0, _float_tag(tags, "rtk_fixed_vertical_error", 0.10))
        standalone_v = max(fixed_v, _float_tag(tags, "standalone_vertical_error", 3.0))
        fixed_vel = RTK_FIXED_VELOCITY_ERROR
        standalone_vel = max(fixed_vel, STANDALONE_VELOCITY_ERROR)
        metrics = {
            "quality": nav_quality,
            "distance_quality": distance_quality,
            "baseline_m": distance,
            "position_error_std": standalone_h - raw_quality * (standalone_h - fixed_h),
            "velocity_error_std": standalone_vel - raw_quality * (standalone_vel - fixed_vel),
            "altitude_error_std": standalone_v - raw_quality * (standalone_v - fixed_v),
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
        "position_error_std": max(0.5, 2.0 / max(best_radius_quality, 0.2)),
        "velocity_error_std": max(0.15, 0.5 / max(best_radius_quality, 0.2)),
        "altitude_error_std": max(0.8, 3.0 / max(best_radius_quality, 0.2)),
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
        distance = max(_float_tag(tags, "min_link_distance", 10.0), math.hypot(point[0] - facility_xy[0], point[1] - facility_xy[1]))
        max_range = _float_tag(tags, "max_interference_range", _float_tag(tags, "coverage_radius", 0.0))
        if max_range > 0.0 and distance > max_range:
            continue
        tx_power_dbm = _float_tag(tags, "transmit_power", 30.0)
        path_loss_constant = _float_tag(tags, "path_loss_constant", 30.0)
        path_loss_exponent = max(0.1, _float_tag(tags, "path_loss_exponent", 3.0))
        received_dbm = tx_power_dbm - path_loss_constant - 10.0 * path_loss_exponent * math.log10(distance)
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
    noise_mw = _dbm_to_mw(_float_tag(serving_tags, "noise_power", -100.0))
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
    low_db = _float_tag(facilities[0][1], "sinr_quality_min", -5.0)
    high_db = _float_tag(facilities[0][1], "sinr_quality_max", 20.0)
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
    packet_size: float = 512.0,
    blocklength: float = 300.0,
) -> float:
    """Normal-approximation finite-blocklength packet error probability."""
    gamma = 10.0 ** (sinr_db / 10.0)
    n = max(1.0, blocklength)
    rate_bpcu = max(0.0, packet_size) / n
    capacity = math.log2(1.0 + gamma)
    dispersion = max(_finite_blocklength_dispersion(gamma), 1e-12)
    argument = (capacity - rate_bpcu) / math.sqrt(dispersion / n)
    return min(0.95, max(0.001, _q_function(argument)))


def finite_blocklength_rate_bpcu(
    sinr_db: float,
    target_packet_error: float = 1e-3,
    blocklength: float = 300.0,
) -> float:
    """Achievable coding rate (bits per channel use) at a target error rate."""
    gamma = 10.0 ** (sinr_db / 10.0)
    n = max(1.0, blocklength)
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
    latency_mean, latency_std = comm_latency_from_quality(comm_quality)
    return {
        "latency_mean": latency_mean,
        "latency_std": latency_std,
        "packet_loss_prob": comm_packet_loss_from_quality(comm_quality),
        "update_rate": comm_update_rate_from_quality(comm_quality),
    }


def comm_metrics_from_sinr_db(sinr_db: float, tags: dict | None = None) -> dict:
    """Comm service metrics from a link SINR through the selected protocol."""
    tags = tags or {}
    protocol = _normalized_tag(tags, "comm_protocol", "finite_blocklength_direct")
    if protocol in {"cellular_c2_simplified", "simplified_5g", "5g_c2_simplified"}:
        return comm_metrics_from_cellular_c2_simplified(sinr_db, tags)

    packet_size = max(1.0, _float_tag(tags, "packet_size", 512.0))
    blocklength = max(1.0, _float_tag(tags, "blocklength", 300.0))
    bandwidth_hz = max(1.0, _float_tag(tags, "status_link_bandwidth", 20_000.0))
    target_error = min(0.49, max(1e-6, _float_tag(tags, "target_packet_error_rate", 1e-3)))
    base_latency = max(0.0, _float_tag(tags, "base_latency", 0.08))
    retransmission_delay = max(0.0, _float_tag(tags, "retransmission_delay", 0.05))
    max_update_rate_hz = max(0.1, _float_tag(tags, "max_update_rate", 20.0))
    min_update_rate_hz = max(0.0, _float_tag(tags, "min_update_rate", 1.0))

    packet_loss = finite_blocklength_packet_error(sinr_db, packet_size, blocklength)
    rate_bpcu = finite_blocklength_rate_bpcu(sinr_db, target_error, blocklength)
    effective_rate_bps = max(1.0, bandwidth_hz * rate_bpcu * max(0.0, 1.0 - packet_loss))
    raw_update_rate = effective_rate_bps / packet_size
    update_rate = min(max_update_rate_hz, max(min_update_rate_hz, raw_update_rate))

    tx_time_s = packet_size / effective_rate_bps
    expected_retx = retransmission_delay * packet_loss / max(1e-3, 1.0 - packet_loss)
    latency_mean = base_latency + tx_time_s + expected_retx
    latency_std = max(0.02, 0.20 * latency_mean + 0.5 * expected_retx)
    return {
        "latency_mean": latency_mean,
        "latency_std": latency_std,
        "packet_loss_prob": packet_loss,
        "update_rate": update_rate,
    }


def comm_metrics_from_cellular_c2_simplified(sinr_db: float, tags: dict | None = None) -> dict:
    """Simplified cellular C2 protocol with scheduler wait, queueing under
    load, and HARQ-style retransmissions on top of the PHY error model."""
    tags = tags or {}
    packet_size = max(1.0, _float_tag(tags, "packet_size", 512.0))
    blocklength = max(1.0, _float_tag(tags, "blocklength", 300.0))
    bandwidth_hz = max(1.0, _float_tag(tags, "status_link_bandwidth", 20_000.0))
    target_error = min(0.49, max(1e-6, _float_tag(tags, "target_packet_error_rate", 1e-3)))
    base_latency = max(0.0, _float_tag(tags, "base_latency", 0.08))
    retransmission_delay = max(0.0, _float_tag(tags, "retransmission_delay", 0.05))
    scheduler_interval = max(0.001, _float_tag(tags, "scheduler_interval", 0.02))
    max_retransmissions = max(0, int(round(_float_tag(tags, "max_retransmissions", 1.0))))
    channel_load = min(0.95, max(0.0, _float_tag(tags, "channel_load", 0.30)))
    desired_update_rate_hz = max(0.1, _float_tag(tags, "desired_update_rate", 10.0))
    max_update_rate_hz = max(0.1, _float_tag(tags, "max_update_rate", 20.0))
    min_update_rate_hz = max(0.0, _float_tag(tags, "min_update_rate", 1.0))

    phy_packet_error = finite_blocklength_packet_error(sinr_db, packet_size, blocklength)
    final_packet_loss = min(0.95, max(0.001, phy_packet_error ** (max_retransmissions + 1)))
    rate_bpcu = finite_blocklength_rate_bpcu(sinr_db, target_error, blocklength)
    available_fraction = max(0.05, 1.0 - channel_load)
    effective_rate_bps = max(1.0, bandwidth_hz * rate_bpcu * available_fraction * (1.0 - final_packet_loss))
    raw_update_rate = effective_rate_bps / packet_size
    update_rate = min(max_update_rate_hz, desired_update_rate_hz, max(min_update_rate_hz, raw_update_rate))

    tx_time_s = packet_size / effective_rate_bps
    scheduler_wait_s = 0.5 * scheduler_interval
    queue_delay_s = scheduler_interval * channel_load / max(0.05, 1.0 - channel_load)
    if phy_packet_error >= 0.999:
        expected_extra_attempts = float(max_retransmissions)
    elif max_retransmissions <= 0:
        expected_extra_attempts = 0.0
    else:
        expected_extra_attempts = phy_packet_error * (1.0 - phy_packet_error ** max_retransmissions) / (1.0 - phy_packet_error)
    retry_delay_s = expected_extra_attempts * (scheduler_interval + tx_time_s + retransmission_delay)
    latency_mean = base_latency + scheduler_wait_s + queue_delay_s + tx_time_s + retry_delay_s
    latency_std = max(
        0.02,
        0.25 * scheduler_interval
        + 0.5 * queue_delay_s
        + retry_delay_s
        + 0.15 * latency_mean * channel_load,
    )
    return {
        "latency_mean": latency_mean,
        "latency_std": latency_std,
        "packet_loss_prob": final_packet_loss,
        "update_rate": update_rate,
    }


# ---------------------------------------------------------------------------
# Surveillance site models
# ---------------------------------------------------------------------------

def surv_remote_id_metrics(
    point: tuple[float, float],
    facilities: list[tuple[tuple[float, float], dict]],
) -> dict | None:
    """Network Remote-ID receiver: sigmoid reception quality over distance,
    detection = receiver availability x backend success x reception."""
    best: dict | None = None
    for facility_xy, tags in facilities:
        distance = math.hypot(point[0] - facility_xy[0], point[1] - facility_xy[1])
        radius = max(0.0, _float_tag(tags, "coverage_radius", 0.0))
        if radius > 0.0 and distance > radius:
            continue
        d50 = _float_tag(tags, "remote_id_d50", max(1.0, radius * 0.5) if radius > 0.0 else 1000.0)
        transition = _float_tag(tags, "remote_id_transition", max(1.0, d50 * 0.25))
        q_rx = sigmoid_decay(distance, d50, transition)

        receiver_availability = min(1.0, max(0.0, _float_tag(tags, "receiver_availability", 0.99)))
        backend_success_rate = min(1.0, max(0.0, _float_tag(tags, "backend_success_rate", 0.94)))
        detection_probability = receiver_availability * backend_success_rate * q_rx

        nominal_rate = max(0.01, _float_tag(tags, "remote_id_nominal_rate", 2.36))
        min_rate = min(nominal_rate, max(0.0, _float_tag(tags, "remote_id_min_update_rate", 0.2)))
        update_rate = min_rate + q_rx * (nominal_rate - min_rate)

        base_latency = max(0.0, _float_tag(tags, "remote_id_base_latency", 1.2))
        extra_gap_latency = max(0.0, _float_tag(tags, "remote_id_extra_gap_latency", 1.5))
        latency_mean = base_latency + (1.0 - q_rx) * extra_gap_latency
        base_latency_std = max(0.0, _float_tag(tags, "remote_id_latency_std", 0.8))
        latency_std = base_latency_std + (1.0 - q_rx) * 0.5 * extra_gap_latency

        source_position_error = max(0.0, _float_tag(tags, "source_position_error_std", 5.0))
        source_velocity_error = SOURCE_VELOCITY_ERROR_STD
        source_altitude_error = max(0.0, _float_tag(tags, "source_altitude_error_std", 10.0))
        metrics = {
            "quality": q_rx,
            "reception_quality": q_rx,
            "distance_m": distance,
            "detection_probability": detection_probability,
            "update_rate": update_rate,
            "latency_mean": latency_mean,
            "latency_std": latency_std,
            "position_error_std": source_position_error,
            "velocity_error_std": source_velocity_error,
            "altitude_error_std": source_altitude_error,
        }
        if best is None or metrics["detection_probability"] > best["detection_probability"]:
            best = metrics
    return best


def surv_metrics_from_quality(quality: float) -> dict:
    q = min(1.0, max(0.0, quality))
    return {
        "quality": q,
        "detection_probability": max(0.1, q),
        "position_error_std": max(0.5, 3.0 / max(q, 0.2)),
        "velocity_error_std": max(0.15, 0.8 / max(q, 0.2)),
        "altitude_error_std": max(0.8, 4.0 / max(q, 0.2)),
        "latency_mean": max(0.1, 0.8 / max(q, 0.2)),
        "latency_std": max(0.03, 0.2 / max(q, 0.2)),
        "update_rate": 10.0 if q >= 0.75 else 5.0,
    }


def surv_point_metrics(point: tuple[float, float], facilities: list[tuple[tuple[float, float], dict]]) -> dict:
    radius_facilities: list[tuple[tuple[float, float], dict]] = []
    remote_id_facilities: list[tuple[tuple[float, float], dict]] = []
    for facility in facilities:
        model = _normalized_tag(facility[1], "surv_model", "radius_decay")
        if model in {"remote_id_network_receiver", "remote_id_receiver", "network_remote_id"}:
            remote_id_facilities.append(facility)
        else:
            radius_facilities.append(facility)
    best_radius_quality = point_quality(point, radius_facilities) if radius_facilities else 0.0
    best = surv_metrics_from_quality(best_radius_quality)
    remote_id = surv_remote_id_metrics(point, remote_id_facilities) if remote_id_facilities else None
    if remote_id is not None and (
        not radius_facilities
        or remote_id["detection_probability"] >= best["detection_probability"]
    ):
        best = remote_id
    return best


# ---------------------------------------------------------------------------
# The infrastructure OSM layer: one node per CNS site, parameters as node tags
# ---------------------------------------------------------------------------

def parse_infrastructure_osm(path: str, network) -> list[dict]:
    """Read a CNS infrastructure ``.osm`` document into site records.

    Every ``<node>`` whose ``node_type`` tag names a support dimension
    (``comm_site`` / ``nav_site`` / ``surv_site``) is
    one CNS site: the element's ``lat``/``lon`` give the position and every
    other tag is a device parameter. Positions are projected into the
    simulator's network frame with the LOADED NETWORK's projection, so the two
    layers share one coordinate system.

    Returns ``[{"node_id": ..., "dimension": ..., "xy": (x, y),
    "tags": {...}}]``. Ways and relations are ignored (one warning). Nodes that
    are not CNS sites, and sites without a usable position, are skipped with
    one warning each.
    """
    root = ET.parse(path).getroot()
    if root.tag != "osm":
        raise ValueError(
            f"Infrastructure file root must be <osm>, found <{root.tag}> in {path}"
        )
    projection = getattr(network, "projection", None)
    if projection is None:
        print(
            "Warning: the loaded network has no projection; the infrastructure "
            f"sites in {path} cannot be placed and were ignored."
        )
        return []

    sites: list[dict] = []
    unresolved: list[str] = []
    non_sites: list[str] = []
    unnamed = 0
    for index, node_elem in enumerate(root.findall("node")):
        tags = {
            str(tag.get("k")): str(tag.get("v") or "")
            for tag in node_elem.findall("tag")
            if tag.get("k")
        }
        node_type = str(tags.get("node_type") or "").strip()
        dimension = SITE_NODE_TYPE_DIMENSIONS.get(node_type)
        node_id = str(tags.get("node_id") or "").strip()
        label = node_id or f"node #{index + 1}"
        if dimension is None:
            non_sites.append(label)
            continue
        if not node_id:
            unnamed += 1
        try:
            xy = projection.to_xy(node_elem.get("lat"), node_elem.get("lon"))
        except (TypeError, ValueError):
            unresolved.append(label)
            continue
        parameters = {
            key: value
            for key, value in tags.items()
            if key not in {"node_id", "node_type"}
        }
        sites.append({
            "node_id": node_id,
            "dimension": dimension,
            "xy": (float(xy[0]), float(xy[1])),
            "tags": parameters,
        })

    if root.find("way") is not None or root.find("relation") is not None:
        print(
            f"Warning: the infrastructure file {path} contains way/relation "
            "elements; only nodes describe CNS sites and the rest was ignored."
        )
    if non_sites:
        print(
            "Warning: infrastructure node(s) without a CNS node_type "
            "(comm_site / nav_site / surv_site) were "
            f"ignored: {', '.join(non_sites)}"
        )
    if unresolved:
        print(
            "Warning: infrastructure site(s) without a usable lat/lon were "
            f"skipped: {', '.join(unresolved)}"
        )
    if unnamed:
        print(
            f"Warning: {unnamed} infrastructure site(s) carry no node_id tag; "
            "they are still used but cannot be named in diagnostics."
        )
    return sites


def load_infrastructure_sites(
    infrastructure_file: str | None,
    network,
    *,
    corridor_overrides: dict | None = None,
) -> dict:
    """Build the CNS sites document consumed by the derivation functions.

    ``infrastructure_file`` is the resolved ``input.infrastructure_file`` path
    (empty/``None`` when the scenario configures no infrastructure layer).
    ``corridor_overrides`` is the measured per-corridor table from the
    additional configuration — a non-geographic table that stays there.

    Returns ``{"sites": [...], "corridor_overrides": {...}}``. With no
    infrastructure file and no overrides the document is empty and the runtime
    derives nothing at all.
    """
    path = str(infrastructure_file or "").strip()
    sites = parse_infrastructure_osm(path, network) if path else []
    overrides = corridor_overrides if isinstance(corridor_overrides, dict) else {}
    return {"sites": sites, "corridor_overrides": dict(overrides)}


class InfrastructureSupportField:
    """Per-position CNS support queries over a set of infrastructure sites.

    ``facilities`` maps each support dimension (``comm``/``nav``/
    ``surv``) to a list of ``((x_m, y_m), tags)`` site records in the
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
    def from_document(cls, sites_document: dict) -> "InfrastructureSupportField":
        """Build the field from a loaded sites document
        (:func:`load_infrastructure_sites`): every site record carries its
        network-frame ``xy``, its ``dimension``, and its parameter ``tags``."""
        facilities: dict[str, list[tuple[tuple[float, float], dict]]] = {
            dimension: [] for dimension in _SUPPORT_DIMENSIONS
        }
        for site in sites_document.get("sites", []):
            if not isinstance(site, dict):
                continue
            dimension = str(site.get("dimension", "") or "")
            tags = site.get("tags")
            xy = site.get("xy")
            if dimension not in _SUPPORT_DIMENSIONS or not isinstance(tags, dict) or xy is None:
                continue
            tags = {str(key): str(value) for key, value in tags.items()}
            facilities[dimension].append(((float(xy[0]), float(xy[1])), tags))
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

    def surv_metrics_at(self, x: float, y: float) -> dict:
        return surv_point_metrics((float(x), float(y)), self.facilities["surv"])

    def _ppp_comm_facilities(self) -> list[tuple[tuple[float, float], dict]]:
        return [
            facility
            for facility in self.facilities["comm"]
            if _normalized_tag(facility[1], "comm_model", "radius_decay") == "ppp_2d_sinr"
        ]


# ---------------------------------------------------------------------------
# Export-time aggregation, reproduced at load time
# ---------------------------------------------------------------------------

def _corridor_sample_points(corridor, node_lookup=None) -> list[tuple[float, float]]:
    """Sample a corridor at a FIXED spacing along its length.

    This used to reproduce the editor's export-time scheme: the authored
    waypoints plus one midpoint per segment, ``2n - 1`` samples for any
    corridor length. Every sample then carried an equal share of a plain
    ``sum / len`` average, so the answer depended on how densely the corridor
    had been drawn rather than on the corridor. Measured on identical 3.6 km
    geometry with a 500 m-radius site at the midpoint: comm quality 0.2833 from
    two authored waypoints and 0.1408 from seven, against a true length-
    weighted average of 0.1528. The shipped sample spacing ranged from 21.0 m
    to 304.2 m -- a 14.5x spread from authoring density alone.

    With equal-length intervals, the same ``sum / len`` IS the length-weighted
    mean and a fraction of samples above a threshold IS the covered fraction of
    the corridor, so every aggregate below became segmentation-invariant
    without changing how it is written.
    """
    return [
        (float(point[0]), float(point[1]))
        for _start, _end, point in resample_along_path(
            corridor, CORRIDOR_SAMPLE_SPACING_M
        )
    ]


def derive_infrastructure_support(sites_document: dict, network) -> dict:
    """Aggregate infrastructure-site support over the loaded network.

    Reproduces the editor's export-time corridor sampling and aggregation:
    every corridor is sampled at its waypoints and segment midpoints, the
    per-point site-model metrics are averaged per corridor and then across
    corridors. Returns the editor's aggregate structure (``base_comm_quality``,
    ``base_nav_quality``, ``nav``/``surv`` metric blocks,
    per-corridor records, surveillance coverage ids) plus ``corridor_support``:
    the corridor-resolved comm/nav quality records keyed by runtime
    corridor_id, containing only corridors the sites actually cover
    (see :func:`corridor_support_map`).

    Corridors are the simulator's runtime corridors, so a way the loader
    auto-split contributes one record per segment and coverage ids name the
    runtime segment ids consumed by the surveillance service.
    """
    field = InfrastructureSupportField.from_document(sites_document)
    facilities = field.facilities
    if not any(facilities.values()):
        return {}

    corridor_records: list[dict] = []
    corridor_support: dict[str, dict] = {}
    quality_values = {"comm": [], "nav": [], "surv": []}
    nav_position_errors: list[float] = []
    nav_velocity_errors: list[float] = []
    nav_altitude_errors: list[float] = []
    surv_detection_values: list[float] = []
    surv_update_values: list[float] = []
    surv_latency_mean_values: list[float] = []
    surv_latency_std_values: list[float] = []
    surv_position_errors: list[float] = []
    surv_velocity_errors: list[float] = []
    surv_altitude_errors: list[float] = []
    comm_sinr_values: list[float] = []
    comm_sinr_tags: dict | None = None
    covered_surv_corridors: list[str] = []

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
                avg_position_error = sum(float(metrics["position_error_std"]) for metrics in point_metrics) / len(point_metrics)
                avg_velocity_error = sum(float(metrics["velocity_error_std"]) for metrics in point_metrics) / len(point_metrics)
                avg_altitude_error = sum(float(metrics["altitude_error_std"]) for metrics in point_metrics) / len(point_metrics)
                record["nav_position_error_std"] = avg_position_error
                record["nav_velocity_error_std"] = avg_velocity_error
                record["nav_altitude_error_std"] = avg_altitude_error
                nav_position_errors.append(avg_position_error)
                nav_velocity_errors.append(avg_velocity_error)
                nav_altitude_errors.append(avg_altitude_error)
            else:
                point_metrics = [surv_point_metrics(point, facilities[dimension]) for point in samples]
                point_qualities = [float(metrics["quality"]) for metrics in point_metrics]
                avg_detection = sum(float(metrics["detection_probability"]) for metrics in point_metrics) / len(point_metrics)
                avg_update = sum(float(metrics["update_rate"]) for metrics in point_metrics) / len(point_metrics)
                avg_latency = sum(float(metrics["latency_mean"]) for metrics in point_metrics) / len(point_metrics)
                avg_latency_std = sum(float(metrics["latency_std"]) for metrics in point_metrics) / len(point_metrics)
                avg_position_error = sum(float(metrics["position_error_std"]) for metrics in point_metrics) / len(point_metrics)
                avg_velocity_error = sum(float(metrics["velocity_error_std"]) for metrics in point_metrics) / len(point_metrics)
                avg_altitude_error = sum(float(metrics["altitude_error_std"]) for metrics in point_metrics) / len(point_metrics)
                record["surv_detection_probability_avg"] = avg_detection
                record["surv_update_rate_avg"] = avg_update
                record["surv_latency_mean_avg"] = avg_latency
                record["surv_latency_std_avg"] = avg_latency_std
                record["surv_position_error_std"] = avg_position_error
                record["surv_velocity_error_std"] = avg_velocity_error
                record["surv_altitude_error_std"] = avg_altitude_error
                surv_detection_values.append(avg_detection)
                surv_update_values.append(avg_update)
                surv_latency_mean_values.append(avg_latency)
                surv_latency_std_values.append(avg_latency_std)
                surv_position_errors.append(avg_position_error)
                surv_velocity_errors.append(avg_velocity_error)
                surv_altitude_errors.append(avg_altitude_error)
            min_quality = min(point_qualities)
            avg_quality = sum(point_qualities) / len(point_qualities)
            record[f"{dimension}_quality_min"] = min_quality
            record[f"{dimension}_quality_avg"] = avg_quality
            if avg_quality > 0.0:
                quality_values[dimension].append(avg_quality)
            if dimension == "surv" and record["corridor_id"]:
                # Never threshold a whole-object average: a 3.6 km corridor
                # with a site at its exact midpoint averages 0.10 detection
                # probability and is dropped entirely, even though the
                # kilometre around the site is covered perfectly. Threshold a
                # per-interval quantity and take the covered FRACTION, which
                # is what "is this corridor under surveillance" means and is
                # invariant to how the corridor is cut up.
                detections = [
                    float(metrics["detection_probability"])
                    for metrics in point_metrics
                ]
                covered_fraction = (
                    sum(1 for value in detections if value >= SURV_DETECTION_MIN)
                    / len(detections)
                )
                record["surv_covered_fraction"] = covered_fraction
                if covered_fraction >= SURV_COVERED_FRACTION_MIN:
                    covered_surv_corridors.append(str(record["corridor_id"]))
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
                "comm_latency_mean": float(corridor_comm_metrics["latency_mean"]),
                "comm_latency_std": float(corridor_comm_metrics["latency_std"]),
                "comm_packet_loss_prob": float(corridor_comm_metrics["packet_loss_prob"]),
                "comm_update_rate": float(corridor_comm_metrics["update_rate"]),
            })
        if facilities["nav"] and record.get("nav_quality_avg", 0.0) > 0.0:
            support_entry.update({
                "nav_quality": float(record["nav_quality_avg"]),
                "nav_position_error_std": float(record["nav_position_error_std"]),
                "nav_velocity_error_std": float(record["nav_velocity_error_std"]),
                "nav_altitude_error_std": float(record["nav_altitude_error_std"]),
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
            result["nav"] = {
                "position_error_std": sum(nav_position_errors) / len(nav_position_errors),
                "velocity_error_std": sum(nav_velocity_errors) / len(nav_velocity_errors),
                "altitude_error_std": sum(nav_altitude_errors) / len(nav_altitude_errors),
            }
    if quality_values["surv"]:
        avg_surv = min(0.995, max(0.0, sum(quality_values["surv"]) / len(quality_values["surv"])))
        avg_detection = (
            sum(surv_detection_values) / len(surv_detection_values)
            if surv_detection_values
            else max(0.1, avg_surv)
        )
        result["surv"] = {
            "enabled": bool(covered_surv_corridors),
            "coverage_corridor_ids": ",".join(sorted(set(covered_surv_corridors))),
            "detection_probability": min(0.995, max(0.1, avg_detection)),
            "position_error_std": (
                sum(surv_position_errors) / len(surv_position_errors)
                if surv_position_errors
                else max(0.5, 3.0 / max(avg_surv, 0.2))
            ),
            "velocity_error_std": (
                sum(surv_velocity_errors) / len(surv_velocity_errors)
                if surv_velocity_errors
                else max(0.15, 0.8 / max(avg_surv, 0.2))
            ),
            "altitude_error_std": (
                sum(surv_altitude_errors) / len(surv_altitude_errors)
                if surv_altitude_errors
                else max(0.8, 4.0 / max(avg_surv, 0.2))
            ),
            "latency_mean": (
                sum(surv_latency_mean_values) / len(surv_latency_mean_values)
                if surv_latency_mean_values
                else max(0.1, 0.8 / max(avg_surv, 0.2))
            ),
            "latency_std": (
                sum(surv_latency_std_values) / len(surv_latency_std_values)
                if surv_latency_std_values
                else max(0.03, 0.2 / max(avg_surv, 0.2))
            ),
            "update_rate": (
                sum(surv_update_values) / len(surv_update_values)
                if surv_update_values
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
    - ``nav``: position/velocity/altitude error stds
    - ``comm``: latency_mean, latency_std, packet_loss_prob,
      update_rate
    - ``surv``: enabled, coverage_corridor_ids, update_rate,
      latency_mean, latency_std, detection_probability, and
      position/velocity/altitude error stds

    Returns ``{}`` when the document contributes no support (no usable sites).
    """
    if support is None:
        support = derive_infrastructure_support(sites_document, network)
    if not support:
        return {}

    derived: dict = {}
    if "base_nav_quality" in support:
        nav_quality = max(0.2, float(support["base_nav_quality"]))
        nav_metrics = support.get("nav")
        if not isinstance(nav_metrics, dict):
            nav_metrics = {}
        derived["nav"] = {
            "position_error_std": float(nav_metrics.get("position_error_std", max(0.5, 2.0 / nav_quality))),
            "velocity_error_std": float(nav_metrics.get("velocity_error_std", max(0.15, 0.5 / nav_quality))),
            "altitude_error_std": float(nav_metrics.get("altitude_error_std", max(0.8, 3.0 / nav_quality))),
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
        derived["comm"] = {
            "latency_mean": float(comm_metrics["latency_mean"]),
            "latency_std": float(comm_metrics["latency_std"]),
            "packet_loss_prob": float(comm_metrics["packet_loss_prob"]),
            "update_rate": float(comm_metrics["update_rate"]),
        }
    surv_support = support.get("surv")
    if isinstance(surv_support, dict):
        derived["surv"] = {
            "enabled": bool(surv_support.get("enabled", False)),
            "coverage_corridor_ids": str(surv_support.get("coverage_corridor_ids", "")),
            "update_rate": float(surv_support.get("update_rate", 5.0)),
            "latency_mean": float(surv_support.get("latency_mean", 0.5)),
            "latency_std": float(surv_support.get("latency_std", 0.1)),
            "detection_probability": float(surv_support.get("detection_probability", 0.95)),
            "position_error_std": float(surv_support.get("position_error_std", 2.0)),
            "velocity_error_std": float(surv_support.get("velocity_error_std", 0.5)),
            "altitude_error_std": float(surv_support.get("altitude_error_std", 3.0)),
        }
    if not derived:
        # Sites existed but produced no support on any corridor.
        return {}
    return derived


def merge_derived_uncertainty(uncertainty_cfg: dict, derived: dict, explicit_paths: set) -> dict:
    """Fill derived support values into an uncertainty config section.

    ``explicit_paths`` is the set of dotted uncertainty keys the user set in
    their simulation config (e.g. ``{"nav.position_error_std"}``);
    those keys always keep the user's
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
    "comm_latency_mean",
    "comm_latency_std",
    "comm_packet_loss_prob",
    "comm_update_rate",
    "nav_quality",
    "nav_position_error_std",
    "nav_velocity_error_std",
    "nav_altitude_error_std",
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
