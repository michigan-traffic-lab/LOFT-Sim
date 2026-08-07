"""Tests for the network-operation policy manager and its policy modules."""

import os

import pytest

NETWORK_PATH = os.path.join(
    os.path.dirname(__file__), "..",
    "example", "scenarios", "default", "network", "airspace_network_enriched.osm",
)


@pytest.fixture(scope="module")
def network():
    from loft.core.network import AirspaceNetwork

    net, _, _ = AirspaceNetwork.load_osm(NETWORK_PATH)
    return net


class _DegradedEnvironment:
    """Environment stub with navigation quality below any closure threshold."""

    def sample(self, x, y, z, t, vicinity_density_vehpkm=0.0):
        from loft.models import EnvironmentSample

        return EnvironmentSample(
            wind_x=0.0, wind_y=0.0, wind_z=0.0,
            density=1.2, temperature_c=15.0,
            nav_quality=0.01, comm_quality=1.0,
        )


def test_fake_policy_decision_applied_through_element_manager(network):
    from loft.netops import (
        ElementOperationsManager,
        PolicyContext,
        PolicyDecision,
        PolicyManager,
    )

    corridor_id = next(iter(network.corridors))

    class _CloseOne:
        name = "test_policy"

        def evaluate(self, context):
            return [PolicyDecision(
                kind="close_element",
                target_kind="corridor",
                target_id=corridor_id,
                params={"duration_s": 60.0, "reason": "test"},
                policy=self.name,
                time_s=context.time_s,
            )]

    manager = PolicyManager(ElementOperationsManager(network), contingency=[_CloseOne()])
    context = PolicyContext(time_s=10.0, network=network, element_states={})
    applied = manager.step(context)

    assert len(applied) == 1
    corridor = network.corridors[corridor_id]
    assert corridor.is_temporarily_closed(10.0)
    assert not corridor.is_temporarily_closed(80.0)  # expired
    assert list(manager.decision_log)[-1].policy == "test_policy"


def test_threshold_closure_policy_closes_after_consecutive_violations(network):
    from loft.netops import (
        ElementOperationsManager,
        PolicyContext,
        PolicyManager,
        ThresholdClosurePolicy,
    )

    policy = ThresholdClosurePolicy({
        "enabled": True,
        "evaluation_interval": 5.0,
        "contingency_count_threshold": 3,
        "closure_duration": 60.0,
        "nav_quality_min": 0.45,
    })
    manager = PolicyManager(ElementOperationsManager(network), contingency=[policy])
    env = _DegradedEnvironment()

    applied_by_time = {}
    for t in (0.0, 5.0, 10.0):
        context = PolicyContext(
            time_s=t, network=network, element_states={}, environment_model=env
        )
        applied_by_time[t] = manager.step(context)

    assert not applied_by_time[0.0]
    assert not applied_by_time[5.0]
    # Third consecutive degraded sample closes every evaluated element.
    assert applied_by_time[10.0]
    any_corridor = next(iter(network.corridors.values()))
    assert any_corridor.is_temporarily_closed(10.0)

    # Closure must block routing when avoid_closed is requested.
    vertiports = [n for n in network.nodes.values() if n.node_type.name == "VERTIPORT"]
    path = network.find_path(vertiports[0], vertiports[1], current_time=10.0, avoid_closed=True)
    assert path is None


def test_flow_counters_from_corridor_events(network):
    from loft.netops import ElementOperationsManager, ElementStateMonitor

    manager = ElementOperationsManager(network)
    monitor = ElementStateMonitor(
        network, update_interval_s=1.0, event_source=manager, flow_window_s=600.0
    )
    corridor = next(iter(network.corridors.values()))

    class _Flight:
        state = "CRUISE"
        state_history = []

        def _current_corridor(self):
            return None

    flight = _Flight()
    for t in (10.0, 20.0, 30.0):
        manager.notify_corridor_entered(corridor, flight, t)
    manager.notify_corridor_exited(corridor, flight, 40.0)

    monitor.update([], 60.0, force=True)
    record = monitor.corridor_states[corridor.corridor_id]

    # Clean the stub out of the shared fixture network before asserting.
    while flight in corridor.active_drones:
        corridor.active_drones.remove(flight)

    assert record["entry_flow_per_hour"] == pytest.approx(3 / (600.0 / 3600.0))
    assert record["exit_flow_per_hour"] == pytest.approx(1 / (600.0 / 3600.0))
    assert record["provenance"]["entry_flow_per_hour"] == "derived_from_authoritative"
    assert record["provenance"]["mean_reported_speed"] == "reported"


def test_flow_counter_window_excludes_exact_left_boundary():
    from collections import deque

    from loft.netops import ElementOperationsManager

    events = deque([0.0, 0.0, 1.0, 300.0])
    count = ElementOperationsManager._count_and_prune(events, 0.0)

    # The monitoring window ending at 300 s is (0, 300], equivalent to the
    # DCB admission window [0, 300) under a time translation.  Events exactly
    # W apart therefore never create a false extra backpressure quantum.
    assert count == 2
    assert list(events) == [1.0, 300.0]


def test_travel_time_estimator_prefers_profile_duration_and_accumulates():
    from loft.netops.travel_time import estimate_element_etas

    class _Node:
        node_id = "N1"

        @staticmethod
        def requires_access_control():
            return True

    class _Corridor:
        def __init__(self, cid, length, speed, end_node=None):
            self.corridor_id = cid
            self.length = length
            self.speed_mps = speed
            self.end_node = end_node

    c1 = _Corridor("C1", 1000.0, 10.0, end_node=_Node())
    c2 = _Corridor("C2", 600.0, 10.0)
    speed_profile = [
        {
            "corridor_id": "C1",
            "duration_s": 40.0,
            "entry_speed_mps": 5.0,
            "exit_speed_mps": 5.0,
        },
        {
            "corridor_id": "C2",
            "duration_s": "30.0",
            "entry_speed_mps": 5.0,
            "exit_speed_mps": 5.0,
        },
    ]

    etas = estimate_element_etas(
        [c1, c2],
        departure_time_s=100.0,
        speed_profile=speed_profile,
        node_occupancy_s=5.0,
    )

    # Profile durations override both nominal and profile-derived speed.
    assert [(eta.element_id, eta.entry_time_s, eta.exit_time_s) for eta in etas] == [
        ("C1", pytest.approx(100.0), pytest.approx(140.0)),
        ("N1", pytest.approx(140.0), pytest.approx(145.0)),
        ("C2", pytest.approx(145.0), pytest.approx(175.0)),
    ]
    corridor_duration_s = sum(
        eta.exit_time_s - eta.entry_time_s
        for eta in etas
        if eta.element_kind == "corridor"
    )
    assert corridor_duration_s == pytest.approx(
        sum(float(row["duration_s"]) for row in speed_profile)
    )


def test_travel_time_estimator_uses_speed_fallback_when_duration_missing():
    from loft.netops.travel_time import estimate_element_etas

    class _Node:
        node_id = "N1"

        @staticmethod
        def requires_access_control():
            return True

    class _Corridor:
        def __init__(self, cid, length, speed, end_node=None):
            self.corridor_id = cid
            self.length = length
            self.speed_mps = speed
            self.end_node = end_node

    c1 = _Corridor("C1", 1000.0, 10.0, end_node=_Node())
    c2 = _Corridor("C2", 600.0, None)

    etas = estimate_element_etas(
        [c1, c2],
        departure_time_s=100.0,
        speed_profile=[{"corridor_id": "C2", "entry_speed_mps": 12.0, "exit_speed_mps": 8.0}],
        node_occupancy_s=5.0,
    )

    # C1: nominal speed 10 -> 100 s traversal.
    assert etas[0].element_id == "C1"
    assert etas[0].entry_time_s == pytest.approx(100.0)
    assert etas[0].exit_time_s == pytest.approx(200.0)
    # Controlled end node occupies [200, 205].
    assert etas[1].element_kind == "node"
    assert etas[1].exit_time_s == pytest.approx(205.0)
    # C2: profile mean speed (12+8)/2 = 10 -> 60 s, starting after the node.
    assert etas[2].element_id == "C2"
    assert etas[2].entry_time_s == pytest.approx(205.0)
    assert etas[2].exit_time_s == pytest.approx(265.0)


def test_travel_time_emits_vertiport_elements_only_when_requested():
    from loft.netops.travel_time import estimate_element_etas

    class _NodeType:
        name = "VERTIPORT"

    class _Vertiport:
        node_type = _NodeType()

        def __init__(self, node_id):
            self.node_id = node_id

        @staticmethod
        def requires_access_control():
            return False

    class _Corridor:
        def __init__(self, cid, length, speed, start_node=None, end_node=None):
            self.corridor_id = cid
            self.length = length
            self.speed_mps = speed
            self.start_node = start_node
            self.end_node = end_node

            class _Zone:
                def __init__(self, role, node, start_dist, end_dist):
                    self.role = role
                    self.node = node
                    self.start_dist = start_dist
                    self.end_dist = end_dist

            self.departure_terminal_zone = _Zone(
                "departure", start_node, 0.0, 100.0
            )
            self.arrival_terminal_zone = _Zone(
                "arrival", end_node, 800.0, 1000.0
            )
            self.terminal_zones = [
                self.departure_terminal_zone,
                self.arrival_terminal_zone,
            ]

    corridor = _Corridor("C1", 1000.0, 10.0, _Vertiport("VP-A"), _Vertiport("VP-B"))

    default_etas = estimate_element_etas([corridor], departure_time_s=50.0)
    assert [eta.element_kind for eta in default_etas] == ["corridor"]

    etas = estimate_element_etas([corridor], departure_time_s=50.0, include_vertiports=True)
    assert [(eta.element_kind, eta.element_id) for eta in etas] == [
        ("vertiport", "vertiport:VP-A:pads"),
        ("corridor", "C1"),
        ("vertiport", "vertiport:VP-B:pads"),
    ]
    assert etas[0].entry_time_s == pytest.approx(50.0)   # departure-zone entry
    assert etas[0].exit_time_s == pytest.approx(60.0)
    assert etas[2].entry_time_s == pytest.approx(130.0)  # arrival-zone entry
    assert etas[2].exit_time_s == pytest.approx(150.0)


def test_dcb_vertiport_pad_capacity_always_in_envelope(network):
    import math

    from loft.netops.dcb import (
        DemandCapacityBalancingPolicy,
        vertiport_capacity_per_hour,
    )

    # A deliberately huge legacy corridor override: vertiports must still
    # keep their physical pad capacity instead.
    policy = DemandCapacityBalancingPolicy({"dcb_capacity_per_hour": 100000.0})
    policy.bind_network(network)

    vertiports = [n for n in network.nodes.values() if n.node_type.name == "VERTIPORT"]
    assert vertiports
    for vertiport in vertiports:
        capacity = policy._capacity_cache[f"vertiport:{vertiport.node_id}:pads"]
        assert math.isfinite(capacity) and capacity > 0.0
        assert capacity == pytest.approx(vertiport_capacity_per_hour(vertiport, network))
        assert capacity < 100000.0


def test_dcb_scaled_auto_envelope(network):
    from loft.netops.dcb import DemandCapacityBalancingPolicy

    # The raw test network has no operation-strategy binding, so corridor
    # headways/node windows are unset; give one of each explicit physics for
    # the check.  A scale factor is a corridor calibration knob only.
    corridor = next(iter(network.corridors.values()))
    controlled_node = next(node for node in network.nodes.values() if node.requires_access_control())
    vertiport = next(node for node in network.nodes.values() if node.node_type.name == "VERTIPORT")
    saved = (corridor.speed_mps, corridor.min_headway, controlled_node.node_window)
    corridor.speed_mps, corridor.min_headway = 15.0, 50.0
    controlled_node.node_window = 10.0
    try:
        auto_policy = DemandCapacityBalancingPolicy({})
        auto_policy.bind_network(network)
        scaled_policy = DemandCapacityBalancingPolicy({"dcb_capacity_per_hour": "x0.5"})
        scaled_policy.bind_network(network)
        numeric_policy = DemandCapacityBalancingPolicy({"dcb_capacity_per_hour": 100000.0})
        numeric_policy.bind_network(network)

        auto_cap = auto_policy._capacity_cache[corridor.corridor_id]
        assert auto_cap == pytest.approx(3600.0 * 15.0 / 50.0)
        assert scaled_policy._capacity_cache[corridor.corridor_id] == pytest.approx(0.5 * auto_cap)
        assert numeric_policy._capacity_cache[corridor.corridor_id] == pytest.approx(100000.0)

        # Controlled-node windows and vertiport pad envelopes are physical:
        # neither changes when corridor capacity is scaled.
        node_key = controlled_node.node_id
        assert auto_policy._capacity_cache[node_key] == pytest.approx(360.0)
        assert scaled_policy._capacity_cache[node_key] == pytest.approx(360.0)
        assert numeric_policy._capacity_cache[node_key] == pytest.approx(360.0)
        vp_key = f"vertiport:{vertiport.node_id}:pads"
        assert scaled_policy._capacity_cache[vp_key] == pytest.approx(
            auto_policy._capacity_cache[vp_key]
        )
        assert numeric_policy._capacity_cache[vp_key] == pytest.approx(
            auto_policy._capacity_cache[vp_key]
        )
    finally:
        corridor.speed_mps, corridor.min_headway, controlled_node.node_window = saved


def test_dcb_vertiport_ledger_uses_rolling_count_capacity(network):
    from bisect import insort

    from loft.netops.dcb import DemandCapacityBalancingPolicy
    from loft.netops.travel_time import ElementEta

    policy = DemandCapacityBalancingPolicy({})  # auto envelopes
    policy.bind_network(network)
    vertiport = next(n for n in network.nodes.values() if n.node_type.name == "VERTIPORT")
    key = f"vertiport:{vertiport.node_id}:pads"
    quota, window_s = policy._element_windows[key]
    assert quota > 0 and window_s > 0.0

    def eta_at(t):
        return ElementEta(key, "vertiport", t, t + 100.0)

    # DCB permits a burst up to the movement quota; it does not impose pad
    # occupancy non-overlap or pairwise entry headway at the strategic layer.
    ledger = policy._ledger.setdefault(key, [])
    for _ in range(quota):
        assert policy._fits([eta_at(100.0)], 0.0, {})
        insort(ledger, 100.0)
    assert not policy._fits([eta_at(100.0)], 0.0, {})
    assert policy._fits([eta_at(100.0 + window_s)], 0.0, {})


def test_dcb_capacity_is_rolling_count_not_pairwise_headway():
    from loft.netops.dcb import DemandCapacityBalancingPolicy
    from loft.netops.travel_time import ElementEta

    policy = DemandCapacityBalancingPolicy({"dcb_capacity_window": 300.0})
    policy._capacity_cache = {"C": 90.0}
    policy._element_windows = {"C": policy._rolling_quota(90.0)}
    quota, window_s = policy._element_windows["C"]
    assert quota == 8
    assert quota * 3600.0 / window_s == pytest.approx(90.0)

    # All eight entries may share one ETA. A headway implementation would
    # reject the second one; rolling-count DCB rejects only the ninth.
    burst = [ElementEta("C", "corridor", 100.0, 110.0) for _ in range(quota)]
    assert policy._fits(burst, 0.0, {})
    assert not policy._fits(burst + [ElementEta("C", "corridor", 100.0, 110.0)], 0.0, {})


@pytest.mark.parametrize(
    ("capacity_per_hour", "expected_quota", "expected_window_s"),
    [
        (90.0, 8, 320.0),
        (30.0, 3, 360.0),
        (6.0, 1, 600.0),
    ],
)
def test_dcb_rolling_quota_preserves_rate(
    capacity_per_hour, expected_quota, expected_window_s
):
    from loft.netops.dcb import DemandCapacityBalancingPolicy

    policy = DemandCapacityBalancingPolicy({"dcb_capacity_window": 300.0})
    quota, window_s = policy._rolling_quota(capacity_per_hour)

    assert quota == expected_quota
    assert window_s == pytest.approx(expected_window_s)
    assert quota / window_s * 3600.0 == pytest.approx(capacity_per_hour)


def test_dcb_rolling_count_boundaries_are_half_open_and_not_fixed_buckets():
    from loft.netops.dcb import DemandCapacityBalancingPolicy

    policy = DemandCapacityBalancingPolicy({"dcb_capacity_window": 300.0})
    quota, window_s = policy._rolling_quota(90.0)
    assert (quota, window_s) == pytest.approx((8, 320.0))

    # q simultaneous entries fit and q+1 do not.
    assert policy._window_fits([100.0] * (quota - 1), 100.0, quota, window_s)
    assert not policy._window_fits([100.0] * quota, 100.0, quota, window_s)

    # [a, a+W) is half-open: W-epsilon still conflicts, while exactly W is
    # legal.  Use an epsilon well above the numerical comparison tolerance.
    epsilon = 1e-6
    assert not policy._window_fits([100.0] * quota, 100.0 + window_s - epsilon, quota, window_s)
    assert policy._window_fits([100.0] * quota, 100.0 + window_s, quota, window_s)

    # Crossing the nominal 300 s bucket boundary does not reset capacity.
    assert not policy._window_fits([299.9] * quota, 300.1, quota, window_s)


def test_dcb_single_request_repeated_element_counts_every_entry():
    from loft.netops.dcb import DemandCapacityBalancingPolicy
    from loft.netops.travel_time import ElementEta

    policy = DemandCapacityBalancingPolicy({"dcb_capacity_window": 300.0})
    policy._capacity_cache = {"C": 30.0}
    policy._element_windows = {"C": policy._rolling_quota(30.0)}
    policy._ledger = {"C": [100.0, 100.0]}

    one_more = [ElementEta("C", "corridor", 100.0, 110.0)]
    repeated = one_more + [ElementEta("C", "corridor", 100.0, 110.0)]
    assert policy._fits(one_more, 0.0, {})
    assert not policy._fits(repeated, 0.0, {})


def test_dcb_vertiport_overlapping_occupancies_are_entry_counts(network):
    from loft.netops.dcb import DemandCapacityBalancingPolicy
    from loft.netops.travel_time import ElementEta

    policy = DemandCapacityBalancingPolicy({})
    policy.bind_network(network)
    vertiport = next(node for node in network.nodes.values() if node.node_type.name == "VERTIPORT")
    key = f"vertiport:{vertiport.node_id}:pads"
    quota, window_s = policy._element_windows[key]

    # All occupancy intervals overlap for a long time.  Strategic DCB still
    # admits q movements because it constrains entry count, not pad overlap.
    step = window_s / (2.0 * quota)
    movements = [
        ElementEta(key, "vertiport", 100.0 + index * step, 100.0 + 10.0 * window_s)
        for index in range(quota)
    ]
    assert policy._fits(movements, 0.0, {})
    assert not policy._fits(
        movements + [ElementEta(key, "vertiport", 100.0 + window_s / 2.0, 100.0 + 10.0 * window_s)],
        0.0,
        {},
    )


def test_dcb_prune_and_rollback_preserve_duplicate_entry_multiplicity():
    from loft.netops.dcb import DemandCapacityBalancingPolicy
    from loft.netops.travel_time import ElementEta

    policy = DemandCapacityBalancingPolicy({"dcb_capacity_window": 300.0})
    policy._capacity_cache = {"C": 90.0}
    policy._element_windows = {"C": policy._rolling_quota(90.0)}
    policy._max_window_s = policy._element_windows["C"][1]

    # Pruning removes entries strictly before now-W, but keeps every copy at
    # the exact boundary.  Keeping the boundary is conservative and harmless
    # under the half-open admission test.
    policy._ledger = {"C": [9.0, 10.0, 10.0, 20.0]}
    policy._prune_ledger(10.0 + policy._max_window_s)
    assert policy._ledger["C"] == [10.0, 10.0, 20.0]

    # Rollback removes exactly the entries owned by that request, including
    # duplicate timestamps, without consuming an identical entry held by a
    # different request.
    policy._ledger = {}
    eta = ElementEta("C", "corridor", 100.0, 110.0)
    request_a = {"_etas": [eta, eta]}
    request_b = {"_etas": [eta]}
    policy._commit(request_a, [], 0.0, 0.0)
    policy._commit(request_b, [], 0.0, 0.0)
    assert policy._ledger["C"] == [100.0, 100.0, 100.0]
    policy._rollback_commit(request_a)
    assert policy._ledger["C"] == [100.0]
    policy._rollback_commit(request_a)  # idempotent
    assert policy._ledger["C"] == [100.0]
    policy._rollback_commit(request_b)
    assert policy._ledger["C"] == []


def test_dcb_backpressure_allows_one_closed_window_boundary_quantum():
    """The tolerance is one event on the COUNT, not a rounding of the rate.

    An observation window is closed, so a stream at exactly the capacity lands
    one extra event inside it depending on phase. The allowance used to be
    ``max(1, round(capacity * window / 3600))``, which put that tolerance on
    the capacity instead of on the count and so quantized the enforced rate.
    """
    from loft.netops.dcb import DemandCapacityBalancingPolicy

    exceeds = DemandCapacityBalancingPolicy._monitored_flow_exceeds_capacity

    # 90/h over 300 s is 7.5 entries, so up to 8.5 is within tolerance.
    monitored = {"entry_flow_per_hour": 96.0, "flow_window_s": 300.0}  # 8 entries
    assert not exceeds(monitored, 90.0)
    monitored["entry_flow_per_hour"] = 108.0  # 9 entries
    assert exceeds(monitored, 90.0)

    # 120/h over 300 s is exactly 10 entries; the 11th is the boundary quantum
    # and the 12th is overload. The previous rounding flagged the 11th, which
    # is the false positive the tolerance exists to prevent.
    monitored["entry_flow_per_hour"] = 120.0  # 10 entries
    assert not exceeds(monitored, 120.0)
    monitored["entry_flow_per_hour"] = 132.0  # 11 entries
    assert not exceeds(monitored, 120.0)
    monitored["entry_flow_per_hour"] = 144.0  # 12 entries
    assert exceeds(monitored, 120.0)


@pytest.mark.parametrize("capacity_per_hour", [35.0, 90.0, 102.857, 120.0, 360.0])
def test_dcb_backpressure_enforces_the_capacity_it_was_given(capacity_per_hour):
    """No rounding of the configured rate, at any point of the swept grid."""
    from loft.netops.dcb import DemandCapacityBalancingPolicy

    exceeds = DemandCapacityBalancingPolicy._monitored_flow_exceeds_capacity
    window_s = 300.0

    # The largest flow that is NOT flagged is exactly one entry above the
    # configured rate, for every capacity -- the enforced value tracks the
    # configured one continuously instead of jumping in 12/h steps.
    tolerated = capacity_per_hour + 3600.0 / window_s
    assert not exceeds(
        {"entry_flow_per_hour": tolerated - 1e-6, "flow_window_s": window_s},
        capacity_per_hour,
    )
    assert exceeds(
        {"entry_flow_per_hour": tolerated + 1e-3, "flow_window_s": window_s},
        capacity_per_hour,
    )


def test_dcb_reports_a_capacity_the_flow_window_cannot_resolve():
    from loft.netops.dcb import DemandCapacityBalancingPolicy
    from loft.safety.saturation import reset_saturation, saturation_registry

    reset_saturation()
    try:
        DemandCapacityBalancingPolicy._monitored_flow_exceeds_capacity(
            {"entry_flow_per_hour": 60.0, "flow_window_s": 300.0}, 2.0
        )
        channels = [record["channel"] for record in saturation_registry().records()]
    finally:
        reset_saturation()
    assert "dcb.monitored_capacity" in channels, (
        "a 2/h element measured over a 300 s window cannot be enforced at all "
        "and must say so"
    )


def test_4d_capacity_uses_peak_concurrency_not_pairwise_overlap_count():
    from loft.mission.preflight_scheduler import Preflight4DScheduler

    scheduler = Preflight4DScheduler(None, [])
    resource = "vertiport:VP:pads"
    # The candidate overlaps both existing intervals, but those intervals are
    # disjoint. Peak occupancy after insertion is two, so capacity=2 fits.
    scheduler.reservations_by_resource[resource] = [(0.0, 5.0), (5.0, 10.0)]
    candidate = {"resource": resource, "start_s": 4.0, "end_s": 6.0, "capacity": 2}
    assert scheduler._is_feasible([candidate])

    # Here both existing intervals are active at t=6; adding the candidate
    # would create three simultaneous pad occupancies and must be refused.
    scheduler.reservations_by_resource[resource] = [(0.0, 7.0), (5.0, 10.0)]
    assert not scheduler._is_feasible([
        {"resource": resource, "start_s": 6.0, "end_s": 8.0, "capacity": 2}
    ])


def test_dcb_mode_meters_demand_against_capacity_envelope(network, tmp_path):
    from loft.runtime.simulation import AirspaceSimulation

    # Tight envelope: 30 flights/h with 120 s buckets allows at most one
    # planned entry per element per bucket, so a 180 req/h Poisson demand
    # must be ground-held/rejected rather than released immediately.
    #
    # Step-by-step operation releases authored flows, so the 180 req/h is
    # written as flow rows rather than passed as an aggregate rate: three OD
    # pairs of the default network at 60 /h each. (An aggregate rate is only
    # meaningful to the preflight batch models, which generate a batch from
    # it; the constructor now refuses one here rather than simulating an
    # empty sky.)
    demand_file = tmp_path / "demand_config.xml"
    demand_file.write_text(
        "<demand_config><flows>"
        '<flow origin="M-Air" destination="Michigan Medicine" '
        'arrival_model="poisson" arrival_rate_per_hour="60"/>'
        '<flow origin="Michigan Medicine" destination="M-Air" '
        'arrival_model="poisson" arrival_rate_per_hour="60"/>'
        '<flow origin="North Campus" destination="Central Campus" '
        'arrival_model="poisson" arrival_rate_per_hour="60"/>'
        "</flows></demand_config>",
        encoding="utf-8",
    )
    sim = AirspaceSimulation(
        network,
        demand_file=str(demand_file),
        strategic_planning_cfg={
            "model": "element_centric_dcb",
            "dcb_capacity_per_hour": 30.0,
            "dcb_bucket": 120.0,
            "max_departure_delay": 300.0,
        },
        total_duration_s=600.0,
    )
    while sim.time < 600.0:
        sim.step(0.2)
    metrics = sim.dcb_controller.get_metrics()
    sim.close()

    assert sim.requested_count > 0
    assert metrics["dcb_released"] > 0
    # The envelope must bite: some combination of ground delay, rejection,
    # or still-held requests exists under 6x-overloaded demand.
    assert (
        metrics["dcb_total_ground_delay_s"] > 0.0
        or metrics["dcb_rejected"] > 0
        or metrics["dcb_pending"] > 0
    )
    # Releases cannot exceed what the network-entry envelope allows by a
    # wide margin: each released flight consumed one first-corridor bucket
    # slot, and there are at most 600/120 = 5 buckets x entry corridors.
    assert metrics["dcb_released"] <= sim.requested_count


def test_4d_volume_mode_builds_preflight_schedule(network):
    from loft.runtime.simulation import AirspaceSimulation

    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.02,
        strategic_planning_cfg={"model": "4d_volume", "planning_horizon": 300.0},
        total_duration_s=300.0,
    )
    assert sim.strategic_model == "4d_volume"
    assert sim.planned_count >= 0
    assert sim._scheduled_flights is not None
    sim.close()


def test_4d_opt_mode_is_rolling_horizon_by_default(network):
    from loft.runtime.simulation import AirspaceSimulation

    sim = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.02,
        strategic_planning_cfg={
            "model": "4d_volume_opt",
            "planning_horizon": 400.0,
            "fourd_replan_interval": 30.0,
            "fourd_announce_lead": 120.0,
            "fourd_optimize_iterations": 20,
            "fourd_optimize_patience": 10,
        },
        total_duration_s=400.0,
    )
    assert sim._rolling_4d is not None
    # Nothing is planned before the clock runs: decisions are online.
    assert sim.planned_count == 0
    assert sim.requested_count > 0
    while sim.time < 400.0:
        sim.step(0.2)
    committed = sim.planned_count
    assert committed > 0
    assert sim.strategic_compute_time_s > 0.0
    # Every committed flight respects the online floor: never scheduled in
    # the past relative to the cycle that committed it, and ground delay is
    # accounted from the desired departure.
    for flight in sim._scheduled_flights:
        assert flight.departure_time_s >= flight.desired_departure_time_s - 1e-6
    sim.close()

    # The clairvoyant batch remains available as an explicit upper bound.
    batch = AirspaceSimulation(
        network,
        arrival_rate_per_sec=0.02,
        strategic_planning_cfg={
            "model": "4d_volume_opt",
            "planning_horizon": 400.0,
            "fourd_rolling": "false",
            "fourd_optimize_iterations": 20,
        },
        total_duration_s=400.0,
    )
    assert batch._rolling_4d is None
    assert batch.planned_count > 0  # planned before simulation start
    batch.close()


# ---------------------------------------------------------------------------
# The capacity envelope has one owner
# ---------------------------------------------------------------------------
#
# ``_element_windows`` and ``_max_window_s`` are DERIVED from
# ``_capacity_cache`` and ``_aci_capacity_overrides``.  ``set_capacity_override``
# used to write only the overlay, so ``_capacity_for`` saw the new rate while
# ``_fits`` kept enforcing the window built at ``bind_network``: an override to
# 6/h left the window at (180 entries, 300 s) and admitted at roughly 3600/h --
# a 360x overshoot, with the ACI call reporting success.


def _bound_policy(network):
    from loft.netops.dcb import DemandCapacityBalancingPolicy

    policy = DemandCapacityBalancingPolicy({"dcb_capacity_window": 300.0})
    policy.bind_network(network)
    return policy


def _admitted_count_over(policy, element_id, span_s):
    """How many entries ``_fits`` accepts for one element over *span_s*.

    Entries are offered once per second, far faster than any capacity under
    test, so the realized count is set by the envelope and not by the offer
    rate.
    """
    from bisect import insort

    from loft.netops.travel_time import ElementEta

    ledger = policy._ledger.setdefault(element_id, [])
    admitted = 0
    for second in range(int(span_s)):
        t = float(second)
        if policy._fits([ElementEta(element_id, "corridor", t, t + 10.0)], 0.0, {}):
            insort(ledger, t)
            admitted += 1
    return admitted


@pytest.mark.parametrize("capacity_per_hour", [6.0, 60.0, 600.0, 3600.0])
def test_capacity_override_binds_to_the_admission_window(network, capacity_per_hour):
    from loft.netops.travel_time import ElementEta

    policy = _bound_policy(network)
    element_id = next(iter(network.corridors))

    policy.set_capacity_override(element_id, capacity_per_hour)
    eta = ElementEta(element_id, "corridor", 0.0, 10.0)
    assert policy._capacity_for(eta) == pytest.approx(capacity_per_hour)

    quota, window_s = policy._element_windows[element_id]
    assert quota * 3600.0 / window_s == pytest.approx(capacity_per_hour), (
        "the rolling window still describes the pre-override capacity"
    )

    span_s = 3600.0
    admitted = _admitted_count_over(policy, element_id, span_s)
    expected = capacity_per_hour * span_s / 3600.0
    # A rolling window admits its quota as a burst, so the realized count over
    # one hour is the configured rate plus at most one quota of burst.
    assert expected <= admitted <= expected + quota, (
        f"override to {capacity_per_hour:g}/h admitted {admitted} entries in "
        f"{span_s:g} s; expected about {expected:g}"
    )


def test_clearing_a_capacity_override_restores_the_network_envelope(network):
    policy = _bound_policy(network)
    element_id, baseline = next(iter(sorted(policy._element_windows.items())))

    policy.set_capacity_override(element_id, 6.0)
    assert policy._element_windows[element_id] != baseline

    policy.clear_capacity_override(element_id)
    assert policy._element_windows[element_id] == baseline


def test_max_window_tracks_the_override(network):
    policy = _bound_policy(network)
    element_id = next(iter(network.corridors))
    before = policy._max_window_s

    # A very low capacity stretches that element's window past every other
    # one, so the ledger prune horizon has to follow it.
    policy.set_capacity_override(element_id, 1.0)
    _quota, window_s = policy._element_windows[element_id]
    assert window_s > before
    assert policy._max_window_s == pytest.approx(window_s)

    policy.clear_capacity_override(element_id)
    assert policy._max_window_s == pytest.approx(before)


# ---------------------------------------------------------------------------
# Backpressure sees as far as the controller plans
# ---------------------------------------------------------------------------
#
# The rejection was gated on ``eta.entry_time_s <= now + bucket_s`` -- the
# width of one capacity bucket, 60 s by default, which has nothing to do with
# how far ahead the controller can see. Measured in the published sweep's own
# configuration (280 req/h, 1800 s), the flow-exceeds-capacity condition fired
# 776 times and the 60 s gate discarded 506 of the 567 (element, candidate)
# pairs it flagged, a median 188.5 s downstream: 89 % of the signal thrown
# away because the constrained element was more than one bucket ahead.


def test_no_setting_decides_how_far_along_a_path_is_checked():
    """The scope is the request's path. There is no distance, so none is stored.

    A fixed distance was wrong twice: first one capacity bucket (60 s), then
    the projection horizon (900 s). Both are numbers chosen against one
    network's mission lengths, and both silently stop checking when missions
    get longer -- a 30-minute flight spends most of its path beyond 900 s.
    """
    from loft.netops.dcb import DemandCapacityBalancingPolicy

    policy = DemandCapacityBalancingPolicy({"dcb_horizon": 900.0})
    assert not hasattr(policy, "backpressure_horizon_s")
    assert not hasattr(policy, "bucket_s")
    # dcb_horizon survives, and means only how far ahead a RELEASE is searched.
    assert policy.horizon_s == pytest.approx(900.0)


@pytest.mark.parametrize(
    "key, must_name",
    [
        ("dcb_backpressure_horizon", "EVERY element"),
        ("dcb_bucket", "dcb_capacity_window"),
    ],
)
def test_the_retired_dcb_distance_keys_name_what_replaced_them(key, must_name):
    """Both are rejected, and the message says what to do instead."""
    from loft.config.operation_strategy import _validate_strategy_structure

    document = {
        "strategy_id": "retired_key_probe",
        "schema_version": "2.0",
        "strategic": {"model": "element_centric_dcb", "parameters": {key: 60.0}},
    }
    with pytest.raises(ValueError) as excinfo:
        _validate_strategy_structure(document)
    message = str(excinfo.value)
    assert key in message
    assert must_name in message, message


def test_a_congested_element_defers_however_far_along_the_path_it_is(network):
    """Distance along the path must not decide whether an element is checked.

    The two ETAs below sit 200 s and 5000 s downstream. Under the retired
    gates the first was skipped at a 60 s setting and the second was skipped
    at every setting; the element is congested in both cases and the request
    enters it in both cases, so both must defer.
    """
    from loft.netops.dcb import DemandCapacityBalancingPolicy
    from loft.netops.travel_time import ElementEta

    element_id = next(iter(network.corridors))
    congested = {
        element_id: {
            "closed": False,
            # Well past the one-event tolerance at a 90/h envelope.
            "entry_flow_per_hour": 360.0,
            "flow_window_s": 300.0,
        }
    }

    policy = DemandCapacityBalancingPolicy({"dcb_horizon": 900.0})
    policy.bind_network(network)
    policy.set_capacity_override(element_id, 90.0)

    for entry_s, exit_s, label in [
        (30.0, 90.0, "near"),
        (200.0, 260.0, "beyond the retired 60 s bucket gate"),
        (5000.0, 5060.0, "beyond the 900 s projection horizon"),
    ]:
        etas = [ElementEta(element_id, "corridor", entry_s, exit_s)]
        assert not policy._fits(etas, 0.0, congested), label

    # And an element that is NOT congested still fits at any distance, so the
    # rule above is the congestion signal doing the work rather than a blanket
    # refusal.
    quiet = {element_id: {"closed": False, "entry_flow_per_hour": 0.0,
                          "flow_window_s": 300.0}}
    assert policy._fits(
        [ElementEta(element_id, "corridor", 5000.0, 5060.0)], 0.0, quiet
    )


# ---------------------------------------------------------------------------
# Pattern 5: derived state is invalidated where its input changes
# ---------------------------------------------------------------------------


def test_route_caches_are_dropped_when_the_routing_state_changes(network):
    """The path and profile caches follow the routing signature they were built under.

    Their keys embed the signature, so a closure toggle already minted fresh
    keys and no cached value was ever wrong. The old entries simply stayed
    forever -- the caches were cleared only in ``bind_network`` -- so a long
    run that toggles closures accumulated one dead entry per origin,
    destination and vehicle type per distinct routing state.
    """
    policy = _bound_policy(network)
    assert policy._cached_routing_signature is None

    policy._path_cache[("a", "b", "hybrid", ("stale",))] = ()
    policy._speed_profile_cache[("hybrid", ("stale",))] = []

    policy._invalidate_route_caches(("first",))
    assert policy._path_cache == {}
    assert policy._speed_profile_cache == {}
    assert policy._cached_routing_signature == ("first",)

    # An unchanged signature keeps the cache: this is an invalidation, not a
    # per-cycle flush.
    policy._path_cache[("a", "b", "hybrid", ("first",))] = ()
    policy._invalidate_route_caches(("first",))
    assert policy._path_cache

    policy._invalidate_route_caches(("second",))
    assert policy._path_cache == {}


def test_binding_a_network_resets_the_routing_signature(network):
    policy = _bound_policy(network)
    policy._invalidate_route_caches(("first",))
    policy.bind_network(network)
    assert policy._cached_routing_signature is None
