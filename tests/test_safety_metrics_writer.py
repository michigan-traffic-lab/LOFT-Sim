"""Focused checks for queue-filtered and all-pair safety metrics.

Includes the pattern-1 equivalence test for the pair-sampling scope: the
separation sampler and the risk-precursor sampler are two readings of one
quantity (the along-track gap between same-corridor cruise pairs) and must
never disagree about which pairs are measurable. See
``tests/test_shared_quantities.py`` for the other pairs in this family.
"""

import math
from types import SimpleNamespace
import xml.etree.ElementTree as ET

from loft.output.writers import QUEUE_SPEED_MPS, SafetyMetricsWriter
from experiments import run_ops_mode_comparison as runner


def _drone(
    drone_id: str,
    dist_m: float,
    speed_mps: float,
    corridor,
    corridor_id: str = "priority-1",
):
    state = SimpleNamespace(
        flight_mode="cruise",
        corridor_id=corridor_id,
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


def _sim(drones, time_s: float = 0.2, corridors=()):
    return SimpleNamespace(
        time=time_s,
        rejected_request_count=0,
        drones=drones,
        network=SimpleNamespace(
            nodes={},
            corridors={corridor.corridor_id: corridor for corridor in corridors},
        ),
    )


def _corridor(corridor_id: str, terminal_zone=None):
    """A corridor as the safety writer reads it, with an optional pad zone."""
    node = SimpleNamespace(node_id=f"{corridor_id}-node")
    zones = []
    if terminal_zone is not None:
        start, end = terminal_zone
        zones.append(SimpleNamespace(start_dist=start, end_dist=end))
    return SimpleNamespace(
        corridor_id=corridor_id,
        terminal_zones=zones,
        start_node=node,
        end_node=node,
        geofencing_buffer=None,
    )


# The observed artifact, from example/scenarios/case_study seed 4242 at
# t = 452.4 s: two vehicles on two different physical pads of vertiport M-Air,
# which the model collapses to one coordinate at dist_on_path = 0. The trailing
# vehicle is parked (commanded speed 0, held by the separation floor); the
# leader has just started to climb out. Both read flight_mode "cruise", because
# that field only classifies vertical speed.
_PAD_ZONE = (0.0, 63.059)


def _pad_pair_fleet(leader_dist=1.0466, leader_speed=0.6589):
    corridor = _corridor("vertiport_interface_006", terminal_zone=_PAD_ZONE)
    return corridor, [
        _drone("D24", 0.0, 0.0, corridor, corridor_id=corridor.corridor_id),
        _drone(
            "D23",
            leader_dist,
            leader_speed,
            corridor,
            corridor_id=corridor.corridor_id,
        ),
    ]


def test_slow_queue_pair_is_visible_in_all_pair_sensitivity_once(tmp_path):
    corridor = SimpleNamespace(
        geofencing_buffer=None,
    )
    sim = _sim([
        _drone("behind", 0.0, 4.0, corridor),
        _drone("ahead", 2.0, 3.0, corridor),
    ])
    output = tmp_path / "safety.xml"
    writer = SafetyMetricsWriter(str(output), separation_threshold=10.0)

    writer.step(sim)
    sim.time = 0.4
    writer.step(sim)
    writer.close()

    metrics = ET.parse(output).getroot().find("metrics")
    assert metrics is not None

    # The existing queue-filtered primary definition remains unchanged.
    assert metrics.get("minimum_observed_separation") == "0.0"
    assert metrics.get("separation_violation_count") == "0"
    assert metrics.get("gap_sample_count") == "0"
    assert metrics.get("drr_peak") == ""
    assert metrics.get("ttc_min") == ""

    # The sensitivity definition exposes the same slow pair and counts one
    # violation episode across both consecutive samples.
    assert metrics.get("all_pair_minimum_observed_separation") == "2.0"
    assert metrics.get("all_pair_separation_violation_count") == "1"
    assert metrics.get("all_pair_gap_sample_count") == "2"
    assert metrics.get("all_pair_gap_min") == "2.0"
    assert float(metrics.get("all_pair_drr_peak")) == 1.667
    assert float(metrics.get("all_pair_ttc_min")) == 0.1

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
        geofencing_buffer=None,
    )
    sim = _sim([
        _drone("behind", 0.0, 6.0, corridor),
        _drone("ahead", 2.0, 4.0, corridor),
    ])
    output = tmp_path / "safety.xml"
    writer = SafetyMetricsWriter(str(output), separation_threshold=10.0)
    writer.step(sim)
    writer.close()

    metrics = ET.parse(output).getroot().find("metrics")
    assert metrics is not None
    assert metrics.get("queue_pair_samples") == "0"
    assert metrics.get("minimum_observed_separation") == "2.0"
    assert metrics.get("all_pair_minimum_observed_separation") == "2.0"
    assert metrics.get("separation_violation_count") == "1"
    assert metrics.get("all_pair_separation_violation_count") == "1"
    assert metrics.get("gap_min") == metrics.get("all_pair_gap_min") == "2.0"
    assert math.isclose(
        float(metrics.get("drr_peak")),
        float(metrics.get("all_pair_drr_peak")),
    )
    assert math.isclose(
        float(metrics.get("ttc_min")),
        float(metrics.get("all_pair_ttc_min")),
    )


def test_pad_pair_is_excluded_from_every_separation_statistic(tmp_path):
    """The 1.047 m artifact: two vehicles on two pads of one vertiport.

    Pads share one modeled coordinate, so the along-track gap there is not a
    physical separation; the region's guardrail is pad concurrency. Every
    statistic must drop the pair, and the exposure must be booked once.
    """
    corridor, drones = _pad_pair_fleet()
    sim = _sim(drones, corridors=[corridor])
    output = tmp_path / "safety.xml"
    writer = SafetyMetricsWriter(str(output), separation_threshold=90.0)
    writer.step(sim)
    writer.close()

    # No sample reached either minimum accumulator (the XML renders an unset
    # minimum as 0.0, which is indistinguishable from a real zero gap).
    assert writer._min_observed_separation_m == math.inf
    assert writer._all_pair_min_observed_separation_m == math.inf

    metrics = ET.parse(output).getroot().find("metrics")
    assert metrics is not None
    assert metrics.get("separation_violation_count") == "0"
    assert metrics.get("all_pair_separation_violation_count") == "0"
    assert metrics.get("gap_sample_count") == "0"
    assert metrics.get("all_pair_gap_sample_count") == "0"
    # Counted once, by the precursor sampler only: the separation sampler
    # applies the same predicate but must not double-count the exposure.
    assert metrics.get("terminal_zone_pair_samples") == "1"
    assert float(metrics.get("terminal_zone_pair_seconds")) == 0.2


def test_pad_pair_survives_a_leader_faster_than_the_queue_threshold(tmp_path):
    """Regression: the queue-speed filter is NOT the pad-artifact guard.

    Before the terminal-zone rule reached the separation sampler, the primary
    metric's immunity to the pad artifact came from the both-crawling filter
    happening to catch a parked vehicle. That is not a design guarantee: a
    leader accelerating off a pad passes 5 m/s while still inside the terminal
    zone and still classified ``cruise`` (observed in the case study at
    t = 460.6 s, 5.03 m/s), which would have dragged a metres-scale gap into
    ``minimum_observed_separation``.
    """
    corridor, drones = _pad_pair_fleet(leader_dist=6.0, leader_speed=5.03)
    sim = _sim(drones, corridors=[corridor])
    output = tmp_path / "safety.xml"
    writer = SafetyMetricsWriter(str(output), separation_threshold=90.0)
    writer.step(sim)
    writer.close()

    # The pair is explicitly outside the queue-speed exclusion ...
    assert max(0.0, 5.03) >= QUEUE_SPEED_MPS
    # ... and is still excluded, by the terminal-zone rule alone.
    assert writer._min_observed_separation_m == math.inf
    assert writer._all_pair_min_observed_separation_m == math.inf

    metrics = ET.parse(output).getroot().find("metrics")
    assert metrics is not None
    assert metrics.get("minimum_observed_separation") == "0.0"  # unset
    assert metrics.get("separation_violation_count") == "0"
    assert metrics.get("all_pair_separation_violation_count") == "0"
    assert metrics.get("queue_pair_samples") == "0"
    assert metrics.get("terminal_zone_pair_samples") == "1"


def _mixed_fleet():
    """A pad pair plus a genuine en-route pair 50.538 m apart."""
    pad_corridor, drones = _pad_pair_fleet()
    cruise_corridor = _corridor("corridor_001")
    drones += [
        _drone("D01", 100.0, 12.0, cruise_corridor, corridor_id="corridor_001"),
        _drone("D02", 150.538, 12.0, cruise_corridor, corridor_id="corridor_001"),
    ]
    return [pad_corridor, cruise_corridor], drones


def _run_mixed_fleet(tmp_path, name, monkeypatch=None, measurable_override=None):
    corridors, drones = _mixed_fleet()
    if measurable_override is not None:
        monkeypatch.setattr(
            SafetyMetricsWriter,
            "_pair_gap_is_measurable",
            staticmethod(measurable_override),
        )
    output = tmp_path / name
    writer = SafetyMetricsWriter(str(output), separation_threshold=90.0)
    writer.step(_sim(drones, corridors=corridors))
    writer.close()
    metrics = ET.parse(output).getroot().find("metrics")
    assert metrics is not None
    return metrics


def test_separation_and_precursor_samplers_agree_on_terminal_zone_exclusion(
    tmp_path, monkeypatch
):
    """Pattern 1: two readings of one gap, one measurability predicate.

    ``_update_separation_metrics`` and ``_update_risk_precursors`` both report
    the smallest same-corridor along-track gap of a run. They were written
    independently, and on case_study seed 4242 the same output element carried
    ``all_pair_gap_min = 50.54`` (terminal zone excluded) next to
    ``all_pair_minimum_observed_separation = 1.047`` (not excluded). They now
    share ``_cruise_pair_members`` and ``_pair_gap_is_measurable``, so flipping
    that one predicate must move BOTH readings together.
    """
    metrics = _run_mixed_fleet(tmp_path, "shared.xml")
    # With the real predicate both paths report the en-route pair only.
    assert float(metrics.get("all_pair_gap_min")) == 50.54
    assert float(metrics.get("all_pair_minimum_observed_separation")) == 50.538
    assert round(float(metrics.get("all_pair_minimum_observed_separation")), 2) == float(
        metrics.get("all_pair_gap_min")
    )
    assert metrics.get("terminal_zone_pair_samples") == "1"

    # Force every pair measurable: both readings must fall to the pad gap
    # together. A path that decided for itself would stay put.
    permissive = _run_mixed_fleet(
        tmp_path,
        "permissive.xml",
        monkeypatch=monkeypatch,
        measurable_override=lambda behind, ahead: True,
    )
    assert float(permissive.get("all_pair_gap_min")) == 1.05
    assert float(permissive.get("all_pair_minimum_observed_separation")) == 1.047
    assert round(
        float(permissive.get("all_pair_minimum_observed_separation")), 2
    ) == float(permissive.get("all_pair_gap_min"))
    assert permissive.get("terminal_zone_pair_samples") == "0"
