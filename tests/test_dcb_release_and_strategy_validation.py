"""Demand-capacity balancing release and operation-strategy validation.

Covers: fractional DCB bucket-capacity rejection, closure re-check between
DCB acceptance and release, effective-model validation after the
operation-strategy merge, and service_class threading through the preflight
4D and capacity-metered strategic modes.
"""

import os

import pytest

NETWORK_PATH = os.path.join(
    os.path.dirname(__file__), "..",
    "example", "scenarios", "default", "network", "airspace_network_enriched.osm",
)

DEMAND_XML = """<?xml version="1.0" encoding="utf-8"?>
<demand_config>
  <flows>
    <flow origin="M-Air" destination="Michigan Medicine"
          arrival_rate_per_hour="120.0" service_class="medical"/>
  </flows>
</demand_config>
"""


@pytest.fixture(autouse=True)
def _seeded_rng():
    """Pin this run's random streams per test.

    These simulations are constructed directly rather than through
    ``start_simulation_session``, so nothing installs a per-run registry for
    them and they fall back to the process one. Without this the release-count
    assertions would depend on how many demand draws earlier test files
    consumed (order-dependent flakiness).
    """
    from loft.core.rng import seed_random_streams

    seed_random_streams(20260712)


@pytest.fixture()
def network():
    from loft.core.network import AirspaceNetwork

    net, _, _ = AirspaceNetwork.load_osm(NETWORK_PATH)
    return net


@pytest.fixture()
def demand_file(tmp_path):
    path = tmp_path / "demand_config.xml"
    path.write_text(DEMAND_XML, encoding="utf-8")
    return str(path)


# ----------------------------------------------------------------------
# CR-02 / R3-03: fractional per-bucket capacity must preserve the long-run
# rate exactly (fractional-credit quota calendar), for sub-1 and non-integer
# per-bucket rates alike.
# ----------------------------------------------------------------------

def _run_dcb_release_count(network, demand_file, capacity_per_hour, duration_s=900.0):
    from loft.runtime.simulation import AirspaceSimulation

    sim = AirspaceSimulation(
        network,
        demand_file=demand_file,
        strategic_planning_cfg={
            "model": "element_centric_dcb",
            "dcb_capacity_per_hour": capacity_per_hour,
            "dcb_bucket": 60.0,
            "max_departure_delay": 600.0,
        },
        total_duration_s=duration_s,
    )
    while sim.time < duration_s:
        sim.step(0.2)
    released = sim.dcb_controller.released_count
    sim.close()
    return released


def _window_policy(capacity_per_hour):
    from loft.netops.dcb import DemandCapacityBalancingPolicy

    policy = DemandCapacityBalancingPolicy({
        "dcb_capacity_per_hour": capacity_per_hour,
        "dcb_capacity_window": 300.0,
    })
    policy._capacity_cache = {"E1": float(capacity_per_hour), "E2": float(capacity_per_hour)}
    policy._element_windows = {
        "E1": policy._rolling_quota(capacity_per_hour),
        "E2": policy._rolling_quota(capacity_per_hour),
    }
    policy._max_window_s = max(window for _quota, window in policy._element_windows.values())
    return policy


def _greedy_admissions(policy, offset_s, horizon_s=900.0):
    """Greedy earliest-release admission over a two-element route."""
    from loft.netops.travel_time import ElementEta

    admitted = 0
    t = 0.0
    while t <= horizon_s:
        etas = [
            ElementEta("E1", "corridor", t, t + 30.0),
            ElementEta("E2", "corridor", t + offset_s, t + offset_s + 30.0),
        ]
        if policy._fits(etas, 0.0, {}):
            policy._commit({"_etas": etas}, [], t, 0.0)
            admitted += 1
        t += 1.0
    return admitted


def test_two_element_fractional_route_capacity_is_phase_free():
    # Round 4 phase-locking case: both elements constrained at 90/h, the
    # downstream ETA exactly one 60 s bucket later. A shared bucket-phase
    # quota would cap the route at 60/h. Independent rolling windows preserve
    # 90/h long-run capacity and allow an initial quota-sized burst.
    assert _greedy_admissions(_window_policy(90.0), offset_s=60.0) == 24
    # 30/h with a one-bucket offset was fully blocked (zero throughput)
    # under phase locking; rolling-count capacity admits 9 over [0, 900].
    assert _greedy_admissions(_window_policy(30.0), offset_s=60.0) == 9


def test_dcb_sub_unit_bucket_capacity_has_nonzero_conforming_throughput(network, demand_file):
    # 30/h end to end: nonzero and rate-conforming
    # (<= 30/h * 0.25 h = 7.5 at the shared first corridor, +1 tolerance).
    released = _run_dcb_release_count(network, demand_file, 30.0)
    assert 0 < released <= 9


def test_dcb_90_per_hour_with_60s_buckets_preserves_long_run_capacity(network, demand_file):
    # 90/h = 1.5/bucket alternates 1 and 2 admissions. Over 900 s the
    # envelope allows ~22.5 entries at the binding element; the old integer
    # truncation would cap at 15 (60/h). Offered demand is 120/h (~30).
    released = _run_dcb_release_count(network, demand_file, 90.0)
    assert 16 <= released <= 24


def test_dcb_long_run_release_rate_conforms_to_envelope(network, demand_file):
    from loft.runtime.simulation import AirspaceSimulation

    sim = AirspaceSimulation(
        network,
        demand_file=demand_file,
        strategic_planning_cfg={
            "model": "element_centric_dcb",
            "dcb_capacity_per_hour": 60.0,
            "dcb_bucket": 60.0,
            "max_departure_delay": 600.0,
        },
        total_duration_s=900.0,
    )
    while sim.time < 900.0:
        sim.step(0.2)
    released = sim.dcb_controller.released_count
    sim.close()
    # A 300 s rolling count window allows an initial five-flight burst and
    # then at most five more per 300 s. The finite-horizon boundary permits
    # at most 20 releases over [0, 900].
    assert 0 < released <= 20


# ----------------------------------------------------------------------
# CR-03: a closure between acceptance and release must block the spawn,
# roll back the ledger, and release the flight after recovery.
# ----------------------------------------------------------------------

def test_dcb_closure_after_acceptance_blocks_release_until_recovery(network, demand_file):
    from loft.runtime.simulation import AirspaceSimulation

    sim = AirspaceSimulation(
        network,
        demand_file=demand_file,
        strategic_planning_cfg={
            "model": "element_centric_dcb",
            "dcb_capacity_per_hour": 60.0,
            "dcb_bucket": 60.0,
            "max_departure_delay": 900.0,
        },
        total_duration_s=900.0,
    )
    dcb = sim.dcb_controller

    def release_log_ids():
        return {
            d.params["request_id"]
            for d in sim.netops.policy_manager.decision_log
            if d.kind == "release_flight"
        }

    # Run until at least one accepted request waits for a future release.
    future = None
    while sim.time < 400.0 and future is None:
        sim.step(0.2)
        for request in dcb._accepted:
            if request["release_time_s"] > sim.time + 5.0:
                future = request
                break
    assert future is not None, "no accepted future release produced by the scenario"
    request_id = future["request_id"]

    # Close an element on its accepted path beyond the release time. The
    # duration is DERIVED from that release time rather than fixed at 120 s:
    # the fixed value only covered the release when the picked request
    # happened to be released soon, which made the test a hostage of the
    # traffic realization. When the realization moved the closure expired
    # first, the flight released legitimately, and the test read that as the
    # closure failing to block.
    release_time = future["release_time_s"]
    blocked_corridor = future["path_corridors"][0]
    blocked_corridor.close_temporarily(
        sim.time, max(120.0, release_time - sim.time + 60.0), "test closure"
    )
    reopen_time = float(blocked_corridor.closed_until_s)
    while sim.time < release_time + 5.0:
        sim.step(0.2)

    # While closed: no release decision for this request; it returned to
    # metering with its ledger commitment rolled back.
    assert request_id not in release_log_ids()
    assert future not in dcb._accepted
    assert future in dcb._pending or future.get("path_corridors") is None

    # After the closure expires, the request is eventually RELEASED (not
    # rejected): its release decision appears and its flight spawns.
    while sim.time < reopen_time + 300.0 and request_id not in release_log_ids():
        sim.step(0.2)
    released = request_id in release_log_ids()
    rejected = {
        d.params["request_id"]
        for d in sim.netops.policy_manager.decision_log
        if d.kind == "reject_flight"
    }
    sim.close()
    assert released, "request was not released after the closure recovered"
    assert request_id not in rejected


# ----------------------------------------------------------------------
# R3-01: a contingency closure issued in the SAME policy cycle must block
# a DCB release (contingency precedence over strategic release).
# ----------------------------------------------------------------------

def test_dcb_same_cycle_contingency_closure_blocks_release_and_requeues(network, demand_file):
    from loft.netops.policies import PolicyDecision
    from loft.runtime.simulation import AirspaceSimulation

    sim = AirspaceSimulation(
        network,
        demand_file=demand_file,
        strategic_planning_cfg={
            "model": "element_centric_dcb",
            "dcb_capacity_per_hour": 120.0,
            "dcb_bucket": 60.0,
        },
        total_duration_s=600.0,
    )
    dcb = sim.dcb_controller

    # Warm the simulation, then INJECT an accepted request whose release is
    # due on the next step: v10 rolling-count admission rarely ground-holds
    # at this load, so an imminent future release cannot be fished out of
    # the organic scenario; the executor path under test is identical.
    while sim.time < 30.0:
        sim.step(0.2)
    vertiports = [n for n in network.nodes.values() if n.node_type.name == "VERTIPORT"]
    origin, destination = vertiports[0], vertiports[1]
    path_nodes = network.find_path(origin, destination, vehicle_type="hybrid")
    path = network.nodes_to_corridors(path_nodes)
    assert path, "test route unavailable"
    sim._demand_request_counter += 1
    target = {
        "request_id": f"Q{sim._demand_request_counter}",
        "start_node": origin,
        "end_node": destination,
        "vehicle_type": "hybrid",
        "priority_class": "regular",
        "priority_rank": 0,
        "service_class": "",
        "route_id": "",
        "path_corridors": path,
        "desired_departure_s": sim.time,
        "release_time_s": sim.time + 0.2,
        "_committed_entries": [],
    }
    sim.request_ledger.create(
        request_id=target["request_id"],
        origin_node=origin,
        destination_node=destination,
        requested_departure_time_s=sim.time,
        scheduled_departure_time_s=target["release_time_s"],
        current_time_s=sim.time,
        current_step=sim._step_index,
        source="test",
        vehicle_type="hybrid",
        priority_class="regular",
        path_corridors=path,
        default_action=None,
    )
    dcb._accepted.append(target)

    # Contingency policy that closes the request's first path corridor:
    # evaluated AFTER the strategic DCB in the same policy cycle.
    corridor = target["path_corridors"][0]

    class _CloseTargetPath:
        name = "test_same_cycle_closure"

        def evaluate(self, context):
            return [PolicyDecision(
                kind="close_element",
                target_kind="corridor",
                target_id=corridor.corridor_id,
                params={"duration_s": 60.0, "reason": "same-cycle test"},
                policy=self.name,
                time_s=context.time_s,
            )]

    sim.netops.policy_manager.contingency.append(_CloseTargetPath())
    drones_before = sim.drone_counter
    released_before = dcb.released_count
    # One step: closure decision and release proposal in the same cycle.
    sim.step(0.2)
    sim.netops.policy_manager.contingency.pop()

    # The closure was applied in the same cycle, so the release must NOT
    # spawn through the now-closed path; the request returns to metering.
    assert corridor.is_temporarily_closed(sim.time)
    assert sim.drone_counter == drones_before
    assert dcb.released_count == released_before
    assert target in dcb._pending

    # Applied-decision lifecycle (R4): the log must NOT contain an executed
    # release for this request, and must contain the same-cycle superseding
    # hold with an explicit status.
    request_id = target["request_id"]
    log = list(sim.netops.policy_manager.decision_log)
    releases = [d for d in log if d.kind == "release_flight" and d.params["request_id"] == request_id]
    holds = [d for d in log if d.kind == "hold_flight" and d.params["request_id"] == request_id]
    assert not releases
    assert holds and holds[-1].params.get("status") == "superseded_release"
    sim.close()


# ----------------------------------------------------------------------
# R3-02: policy decisions must be JSON-serializable and mutation-isolated
# in external snapshots.
# ----------------------------------------------------------------------

def test_dcb_decision_snapshot_is_json_serializable_and_isolated(network, demand_file):
    import json

    from loft.runtime.simulation import AirspaceSimulation

    sim = AirspaceSimulation(
        network,
        demand_file=demand_file,
        strategic_planning_cfg={
            "model": "element_centric_dcb",
            "dcb_capacity_per_hour": 120.0,
            "dcb_bucket": 60.0,
        },
        total_duration_s=300.0,
    )
    while sim.time < 300.0 and not sim.drones:
        sim.step(0.2)
    assert sim.drones, "no DCB release happened"

    snapshot = sim.get_snapshot()
    json.dumps(snapshot)  # must not raise

    releases = [d for d in snapshot["decision_history"] if d["kind"] == "release_flight"]
    assert releases and releases[0]["params"]["request_id"].startswith("Q")

    # Mutating the returned snapshot must not leak into internal state.
    snapshot["element_states"]["corridors"].clear()
    releases[0]["params"]["request_id"] = "tampered"
    assert sim.netops.element_states["corridors"], "internal monitored state was mutated"
    internal = [
        d for d in sim.netops.policy_manager.decision_log if d.kind == "release_flight"
    ]
    assert internal[0].params["request_id"] != "tampered"
    sim.close()


# ----------------------------------------------------------------------
# CR-04: unknown model IDs supplied only via operation_strategy.xml must
# fail before the session starts.
# ----------------------------------------------------------------------

def test_unknown_model_in_operation_strategy_fails_after_merge(network, tmp_path):
    from loft.config.operation_strategy import apply_operation_strategy

    strategy_path = tmp_path / "operation_strategy.xml"
    strategy_path.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<operation_strategy>
  <strategy_id>unknown_model_test</strategy_id>
  <schema_version>2.0</schema_version>
  <tactical>
    <defaults><corridor_model>newel_typo</corridor_model></defaults>
  </tactical>
</operation_strategy>
""",
        encoding="utf-8",
    )
    cfg = {"input": {"operation_strategy_file": str(strategy_path)}}
    with pytest.raises(ValueError, match="newel_typo"):
        apply_operation_strategy(cfg, network, config_base_dir=str(tmp_path))


def test_unknown_element_rule_value_fails(network, tmp_path):
    from loft.config.operation_strategy import apply_operation_strategy

    strategy_path = tmp_path / "operation_strategy.xml"
    strategy_path.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<operation_strategy>
  <strategy_id>unknown_rule_test</strategy_id>
  <schema_version>2.0</schema_version>
  <tactical>
    <class_defaults>
      <class name="corridor" control_rule="fancy_following"/>
    </class_defaults>
  </tactical>
</operation_strategy>
""",
        encoding="utf-8",
    )
    cfg = {"input": {"operation_strategy_file": str(strategy_path)}}
    with pytest.raises(ValueError, match="fancy_following"):
        apply_operation_strategy(cfg, network, config_base_dir=str(tmp_path))


# ----------------------------------------------------------------------
# CR-05: service_class must survive the preflight 4D and capacity-metered
# strategic modes end to end.
# ----------------------------------------------------------------------

# ----------------------------------------------------------------------
# CR-01: DCB decisions must flow through the PolicyManager decision log
# alongside contingency decisions.
# ----------------------------------------------------------------------

def test_dcb_decisions_appear_in_policy_manager_log(network, demand_file):
    from loft.runtime.simulation import AirspaceSimulation

    sim = AirspaceSimulation(
        network,
        demand_file=demand_file,
        strategic_planning_cfg={
            "model": "element_centric_dcb",
            "dcb_capacity_per_hour": 120.0,
            "dcb_bucket": 60.0,
        },
        total_duration_s=300.0,
    )
    while sim.time < 300.0 and not sim.drones:
        sim.step(0.2)
    log = list(sim.netops.policy_manager.decision_log)
    sim.close()

    release_decisions = [
        d for d in log
        if d.kind == "release_flight" and d.policy == "element_centric_dcb"
    ]
    assert release_decisions, "DCB release decisions missing from the policy log"
    assert release_decisions[0].target_kind == "flight"
    assert "ground_delay_s" in release_decisions[0].params


def test_service_class_survives_preflight_mode(network, demand_file):
    from loft.runtime.simulation import AirspaceSimulation

    sim = AirspaceSimulation(
        network,
        demand_file=demand_file,
        strategic_planning_cfg={"model": "4d_volume", "planning_horizon": 600.0},
        total_duration_s=600.0,
    )
    assert sim._scheduled_flights, "expected scheduled flights"
    assert all(f.service_class == "medical" for f in sim._scheduled_flights)

    while sim.time < 300.0 and not sim.drones:
        sim.step(0.2)
    assert sim.drones, "no flight spawned from the schedule"
    assert sim.drones[0].service_class == "medical"
    sim.close()


def test_service_class_survives_capacity_metered_mode(network, demand_file):
    from loft.runtime.simulation import AirspaceSimulation

    sim = AirspaceSimulation(
        network,
        demand_file=demand_file,
        strategic_planning_cfg={
            "model": "capacity_limited_departure",
            "default_capacity_per_hour": 600.0,
        },
        total_duration_s=600.0,
    )
    while sim.time < 400.0 and not sim.drones:
        sim.step(0.2)
    assert sim.drones, "no flight released by the capacity meter"
    assert sim.drones[0].service_class == "medical"
    sim.close()
