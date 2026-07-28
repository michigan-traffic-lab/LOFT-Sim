"""Batch element-centric DCB booking: rolling-quota invariants and ordering."""

import random

import pytest

from loft.mission.preflight_scheduler import PreflightDCBScheduler


def brute_force_fits(times, t, quota, window_s):
    """Reference oracle: inserting t keeps every window <= quota entries."""
    merged = sorted(times + [t])
    for start in range(len(merged)):
        end = start + quota
        if end < len(merged) and merged[end] - merged[start] < window_s - 1e-9:
            return False
    return True


def test_next_fitting_entry_matches_brute_force():
    rng = random.Random(7)
    for _ in range(300):
        quota = rng.randint(1, 4)
        window_s = rng.choice([50.0, 100.0, 300.0])
        times = sorted(round(rng.uniform(0, 600), 1) for _ in range(rng.randint(0, 12)))
        # Keep the committed ledger itself feasible (as booking guarantees).
        feasible = []
        for value in times:
            if brute_force_fits(feasible, value, quota, window_s):
                feasible.append(value)
        t = round(rng.uniform(0, 700), 1)
        fitting = PreflightDCBScheduler._next_fitting_entry(
            feasible, t, quota, window_s
        )
        assert fitting >= t - 1e-9
        assert brute_force_fits(feasible, fitting, quota, window_s), (
            feasible, t, quota, window_s, fitting,
        )
        # Minimality on the scan grid: nothing earlier fits (probe 1 s steps).
        probe = t
        while probe < fitting - 1e-6:
            assert not brute_force_fits(feasible, probe, quota, window_s), (
                feasible, t, quota, window_s, fitting, probe,
            )
            probe += 1.0


class _StubScheduler(PreflightDCBScheduler):
    """Booking-level tests with synthetic offsets, no network dependency."""

    def __init__(self, element_windows, offsets_by_route):
        # Bypass Preflight4DScheduler.__init__ (needs a real network); set
        # only what _book_in_order consumes.
        self.element_windows = {
            key: (int(q), float(w)) for key, (q, w) in element_windows.items()
        }
        self._entry_ledgers = {}
        self._offset_cache = {}
        self._offsets_by_route = offsets_by_route
        self.departure_search_step_s = 1.0
        self.max_departure_delay_s = 900.0
        self.smoothing_weight = 0.0
        self.last_burstiness = 0.0
        self.reservations_by_resource = {}
        self._last_booking_decline_reasons = {}

    def _speed_profile(self, path_corridors, vehicle_type):
        return None

    def _element_offsets(self, path_corridors, speed_profile):
        return self._offsets_by_route[path_corridors]


# Spreading defaults for the stub (off unless a test enables them).
_StubScheduler.spread_target_fraction = 0.0
_StubScheduler.spread_delay_tolerance_s = 0.0


def _request(index, desired, route="R1"):
    return {
        "index": index,
        "desired_departure": float(desired),
        "start_node": object(),
        "end_node": object(),
        "vehicle_type": "quadrotor",
        "path_corridors": route,
        "priority_class": "regular",
        "priority_rank": 0,
        "service_class": "",
    }


def test_booking_respects_rolling_quota_and_allows_bursts():
    # One element, quota 2 per 100 s: two simultaneous entries are a legal
    # burst; the third must shift by a full window, never by a pairwise
    # headway.
    scheduler = _StubScheduler(
        {"E": (2, 100.0)},
        {"R1": [("E", 10.0, 2, 100.0)]},
    )
    scheduled, total_delay, rejected = scheduler._book_in_order(
        [_request(0, 0.0), _request(1, 0.0), _request(2, 0.0)]
    )
    assert rejected == 0
    departures = [flight.departure_time_s for flight in scheduled]
    assert departures[0] == pytest.approx(0.0)
    assert departures[1] == pytest.approx(0.0)      # burst within quota
    assert departures[2] == pytest.approx(100.0)    # window, not headway
    assert total_delay == pytest.approx(100.0)


def test_booking_rejects_beyond_delay_budget():
    scheduler = _StubScheduler(
        {"E": (1, 1000.0)},
        {"R1": [("E", 0.0, 1, 1000.0)]},
    )
    scheduler.max_departure_delay_s = 500.0
    scheduled, _delay, rejected = scheduler._book_in_order(
        [_request(0, 0.0), _request(1, 0.0)]
    )
    assert len(scheduled) == 1
    assert rejected == 1
    assert 1 in scheduler._last_booking_decline_reasons


def test_smoothing_weight_prefers_spread_over_saturated_bursts():
    # Two bookings with EQUAL total delay but different burstiness: the
    # pure-delay score is indifferent; a positive smoothing weight must
    # prefer the spread pattern (lower squared window utilization).
    scheduler = _StubScheduler(
        {"E": (2, 100.0)},
        {"R1": [("E", 0.0, 2, 100.0)]},
    )
    # Burst: two entries at 0 (window saturated, u=1 twice).
    scheduler._book_in_order([_request(0, 0.0), _request(1, 0.0)])
    burst_score_flat = scheduler._booking_score(0, 0.0)
    burst_b = scheduler.last_burstiness
    # Spread: entries at 0 and 60 (each window holds... 0 sees 60 within
    # 100 -> occupancy 2? entries 0,60: window at 0 covers both). Use 0 and
    # 120 for a genuinely spread pattern.
    scheduler._book_in_order([_request(0, 0.0), _request(1, 120.0)])
    spread_score_flat = scheduler._booking_score(0, 0.0)
    spread_b = scheduler.last_burstiness
    assert spread_b < burst_b
    assert spread_score_flat == burst_score_flat  # weight 0: indifferent

    scheduler.smoothing_weight = 1.0
    scheduler._book_in_order([_request(0, 0.0), _request(1, 0.0)])
    burst_score = scheduler._booking_score(0, 0.0)
    scheduler._book_in_order([_request(0, 0.0), _request(1, 120.0)])
    spread_score = scheduler._booking_score(0, 0.0)
    assert spread_score < burst_score


def test_spread_release_uniformizes_bursts_within_tolerance():
    # Quota 2 per 100 s -> ideal uniform headway 50 s. Three simultaneous
    # requests: pure quota booking gives entries {0, 0, 100} (a legal burst
    # at the limit); with spreading (target 1.0, tolerance 100 s) the
    # entries become {0, 50, 100} -- same capacity serves the same volume,
    # but every inter-entry headway is maximized. Sparse traffic (request 3
    # at 400) pays nothing.
    scheduler = _StubScheduler(
        {"E": (2, 100.0)},
        {"R1": [("E", 0.0, 2, 100.0)]},
    )
    scheduler.spread_target_fraction = 1.0
    scheduler.spread_delay_tolerance_s = 100.0
    scheduled, total_delay, rejected = scheduler._book_in_order(
        [_request(0, 0.0), _request(1, 0.0), _request(2, 0.0), _request(3, 400.0)]
    )
    assert rejected == 0
    departures = [flight.departure_time_s for flight in scheduled]
    assert departures == pytest.approx([0.0, 50.0, 100.0, 400.0])
    # Burst spread cost: 50 (req 1) + 100 (req 2); sparse request 3 free.
    assert total_delay == pytest.approx(150.0)

    # Tolerance too small to reach the target: best-effort improvement only,
    # never exceeding earliest-feasible + tolerance.
    scheduler.spread_delay_tolerance_s = 20.0
    scheduled, _delay, _rej = scheduler._book_in_order(
        [_request(0, 0.0), _request(1, 0.0)]
    )
    departures = [flight.departure_time_s for flight in scheduled]
    assert departures[0] == pytest.approx(0.0)
    assert 0.0 < departures[1] <= 20.0 + 1e-9


def test_order_changes_outcome_and_better_order_wins():
    # Shared element E (quota 1 / 200 s) plus route-private elements. A and
    # B both want E early; C uses only its private element. Booking C first
    # never hurts; booking B (desired 0 on E) after A (desired 0 on E)
    # pushes B by 200 s. With the swapped order the pushed request is A --
    # total delay is symmetric here, so construct asymmetry via desired
    # times: A desired 0, B desired 150. FCFS (A then B): B enters E at 150
    # -> conflict (within 200 of A's 0) -> B released at 200, delay 50.
    # Order (B then A): B at 150; A wants 0 -> next fit at 350?? no: A can
    # enter E at 0 only if no entry within 200; B at 150 blocks [.. window],
    # A pushed to 350, delay 350. So FCFS is better here and the optimizer
    # must never return something worse than FCFS.
    element_windows = {"E": (1, 200.0)}
    offsets = {"RA": [("E", 0.0, 1, 200.0)], "RB": [("E", 0.0, 1, 200.0)]}
    scheduler = _StubScheduler(element_windows, offsets)

    fcfs = [_request(0, 0.0, "RA"), _request(1, 150.0, "RB")]
    _sched, fcfs_delay, _ = scheduler._book_in_order(fcfs)
    assert fcfs_delay == pytest.approx(50.0)

    swapped = [fcfs[1], fcfs[0]]
    _sched, swapped_delay, _ = scheduler._book_in_order(swapped)
    assert swapped_delay == pytest.approx(350.0)
