"""Focused checks for queue-filtered and all-pair safety metrics."""

import math
from types import SimpleNamespace
import xml.etree.ElementTree as ET

from loft.output.writers import SafetyMetricsWriter
from experiments import run_ops_mode_comparison as runner


def _drone(drone_id: str, dist_m: float, speed_mps: float, corridor):
    state = SimpleNamespace(
        flight_mode="cruise",
        corridor_id="priority-1",
        dist_on_path=dist_m,
        groundspeed=speed_mps,
    )
    return SimpleNamespace(
        drone_id=drone_id,
        dynamics=SimpleNamespace(true_state=state),
        path_corridors=[corridor],
        current_corridor_idx=0,
        depart_time=None,
        state="CRUISE",
        is_tactical_hold=False,
    )


def _sim(drones, time_s: float = 0.2):
    return SimpleNamespace(
        time=time_s,
        rejected_request_count=0,
        drones=drones,
        network=SimpleNamespace(nodes={}, corridors={}),
    )


def test_slow_queue_pair_is_visible_in_all_pair_sensitivity_once(tmp_path):
    corridor = SimpleNamespace(
        is_priority_corridor=True,
        geofencing_buffer_m=None,
    )
    sim = _sim([
        _drone("behind", 0.0, 4.0, corridor),
        _drone("ahead", 2.0, 3.0, corridor),
    ])
    output = tmp_path / "safety.xml"
    writer = SafetyMetricsWriter(str(output), separation_threshold_m=10.0)

    writer.step(sim)
    sim.time = 0.4
    writer.step(sim)
    writer.close()

    metrics = ET.parse(output).getroot().find("metrics")
    assert metrics is not None

    # The existing queue-filtered primary definition remains unchanged.
    assert metrics.get("minimum_observed_separation_m") == "0.0"
    assert metrics.get("separation_violation_count") == "0"
    assert metrics.get("gap_sample_count") == "0"
    assert metrics.get("drr_peak") == ""
    assert metrics.get("ttc_min_s") == ""

    # The sensitivity definition exposes the same slow pair and counts one
    # violation episode across both consecutive samples.
    assert metrics.get("all_pair_minimum_observed_separation_m") == "2.0"
    assert metrics.get("all_pair_separation_violation_count") == "1"
    assert metrics.get("all_pair_gap_sample_count") == "2"
    assert metrics.get("all_pair_gap_min_m") == "2.0"
    assert float(metrics.get("all_pair_drr_peak")) == 1.667
    assert float(metrics.get("all_pair_ttc_min_s")) == 0.1

    # Queue exposure is sampled once (in the all-corridor pair pass), not a
    # second time in the priority-corridor separation pass.
    assert metrics.get("queue_pair_samples") == "2"
    assert float(metrics.get("queue_pair_seconds")) == 0.4
    assert float(metrics.get("cruise_flight_seconds")) == 0.8
    assert float(metrics.get("queue_pair_seconds_per_cruise_flight_hour")) == 1800.0

    parsed = runner._parse_safety(str(output))
    assert parsed["all_pair_separation_violations"] == 1
    assert parsed["all_pair_min_separation_m"] == 2.0
    assert parsed["all_pair_gap_min_m"] == 2.0
    assert parsed["queue_pair_seconds"] == 0.4


def test_nonqueue_pair_has_matching_primary_and_sensitivity_metrics(tmp_path):
    corridor = SimpleNamespace(
        is_priority_corridor=True,
        geofencing_buffer_m=None,
    )
    sim = _sim([
        _drone("behind", 0.0, 6.0, corridor),
        _drone("ahead", 2.0, 4.0, corridor),
    ])
    output = tmp_path / "safety.xml"
    writer = SafetyMetricsWriter(str(output), separation_threshold_m=10.0)
    writer.step(sim)
    writer.close()

    metrics = ET.parse(output).getroot().find("metrics")
    assert metrics is not None
    assert metrics.get("queue_pair_samples") == "0"
    assert metrics.get("minimum_observed_separation_m") == "2.0"
    assert metrics.get("all_pair_minimum_observed_separation_m") == "2.0"
    assert metrics.get("separation_violation_count") == "1"
    assert metrics.get("all_pair_separation_violation_count") == "1"
    assert metrics.get("gap_min_m") == metrics.get("all_pair_gap_min_m") == "2.0"
    assert math.isclose(
        float(metrics.get("drr_peak")),
        float(metrics.get("all_pair_drr_peak")),
    )
    assert math.isclose(
        float(metrics.get("ttc_min_s")),
        float(metrics.get("all_pair_ttc_min_s")),
    )
