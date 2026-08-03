"""Focused tests for ops-comparison demand/clearance bookkeeping."""

from types import SimpleNamespace

from experiments import run_ops_mode_comparison as runner


def _drained_sim(**overrides):
    values = {
        "time": runner.DEMAND_HORIZON_S,
        "requested_count": 3,
        "planned_count": 2,
        "rejected_request_count": 1,
        "completed_count": 2,
        "drones": [],
        "_scheduled_flights": [object(), object()],
        "_next_scheduled_flight_idx": 2,
        "_injected_requests": [],
        "_od_arrival_queues": [],
        "_route_arrival_queues": [],
        "_fallback_arrival_queue": None,
        "_rolling_4d": None,
        "dcb_controller": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_drain_requires_completed_service_and_resolved_rolling_requests():
    sim = _drained_sim()
    assert runner._drain_status(sim, "4d")["drain_complete"] is True

    sim._rolling_4d = SimpleNamespace(_pending=[{"index": 3}])
    sim.rejected_request_count = 0
    status = runner._drain_status(sim, "4d_opt")
    assert status["drain_complete"] is False
    assert status["still_held"] == 1

    sim = _drained_sim(completed_count=1, drones=[object()])
    assert runner._drain_status(sim, "4d")["drain_complete"] is False


def test_drain_requires_online_demand_queue_to_be_consumed():
    sim = _drained_sim(
        _od_arrival_queues=[{"times": [100.0, 200.0], "index": 1}],
    )
    status = runner._drain_status(sim, "dcb")
    assert status["queues_exhausted"] is False
    assert status["drain_complete"] is False

    # The aggregate fallback is disabled whenever configured OD queues are
    # present, so its untouched compatibility queue must not block draining.
    sim._od_arrival_queues[0]["index"] = 2
    sim._fallback_arrival_queue = {"times": [300.0], "index": 0}
    assert runner._drain_status(sim, "dcb")["drain_complete"] is True


def test_artifact_horizons_default_to_fixed_observation_window():
    # Fixed-horizon protocol: the default simulation horizon IS the demand
    # horizon (no drain phase), and duration_s keeps meaning the demand
    # horizon for the plotting/merge scripts.
    payload = runner._artifact_payload([])
    assert payload["duration_s"] == payload["demand_horizon_s"] == 3600.0
    assert payload["simulation_horizon_s"] == payload["demand_horizon_s"]
    assert payload["drain_travel_margin_s"] == 0.0

    drain = runner._artifact_payload(
        [{"simulation_horizon_s": runner.DRAIN_SIMULATION_HORIZON_S}]
    )
    assert drain["duration_s"] == 3600.0
    assert drain["simulation_horizon_s"] > drain["demand_horizon_s"]
    assert drain["drain_travel_margin_s"] == 1800.0


def test_grid_sweeps_one_unified_beta_for_every_strategy():
    # v16 parameterization: every strategy family shares the same
    # conflict-point buffer grid, so points are pairable across families.
    pilot = runner.build_grid(True)
    assert {task["parameter"] for task in pilot} == {runner.REP_BETA}

    full = runner.build_grid(False)
    calibration = [t for t in full if t.get("role") == "calibration"]
    by_strategy = {}
    for task in calibration:
        by_strategy.setdefault(task["strategy"], set()).add(task["parameter"])
    assert set(by_strategy) == {"4d", "4d_opt", "dcb", "dcb_opt", "dcb_heur"}
    for strategy, betas in by_strategy.items():
        assert betas == set(runner.BETA_GRID), strategy


# ---------------------------------------------------------------------------
# The optimizer budget is on the record
# ---------------------------------------------------------------------------
#
# The order search runs a fixed iteration budget (150 for the 4-D family and
# for dcb_opt, 240 for dcb_heur) against a search space that grows with the
# request count, and nothing in the artifact said what it spent. Measured
# seed-averaged at the top demand tier the budget costs 4d_opt about 2.7 pp and
# dcb_heur about 3.5 pp of achievable delay reduction, binding on 1 of 4 and
# 2 of 4 seeds -- so whether a point is budget-limited or patience-limited
# differs between rows of the same sweep. Reported, not silently retuned.


def test_scheduler_reports_the_budget_it_spent():
    from loft.mission.preflight_scheduler import Preflight4DScheduler

    scheduler = Preflight4DScheduler.__new__(Preflight4DScheduler)
    assert not hasattr(scheduler, "last_optimize_iterations_used")

    # A real scheduler starts with the counters present and neutral.
    from loft.core.network import AirspaceNetwork
    import os

    network_path = os.path.join(
        os.path.dirname(__file__), "..", "example", "scenarios", "default",
        "network", "airspace_network_enriched.osm",
    )
    network, _, _ = AirspaceNetwork.load_osm(network_path)
    vertiports = [
        node for node in network.nodes.values()
        if node.node_type.name == "VERTIPORT"
    ]
    pairs = [
        (origin, destination)
        for origin in vertiports
        for destination in vertiports
        if origin is not destination
        and network.find_path(origin, destination)
    ]
    assert pairs, "no routable vertiport pair in the shipped network"
    scheduler = Preflight4DScheduler(network, pairs)
    assert scheduler.last_optimize_iterations_used == 0
    assert scheduler.last_optimize_terminated_by == "not_optimized"

    scheduler.build_schedule(
        arrival_rate_per_sec=0.05,
        planning_horizon=600.0,
        demand_horizon_s=600.0,
        optimize=True,
        optimize_iterations=12,
        optimize_patience=4,
    )
    assert scheduler.last_optimize_terminated_by in {"budget", "patience"}
    assert 1 <= scheduler.last_optimize_iterations_used <= 12
    if scheduler.last_optimize_terminated_by == "budget":
        assert scheduler.last_optimize_iterations_used == 12


def test_result_row_records_the_optimizer_budget_and_why_it_stopped():
    import inspect

    source = inspect.getsource(runner._run_one)
    for field in (
        "optimizer_iteration_budget",
        "optimizer_iterations_used",
        "optimizer_terminated_by",
    ):
        assert f'result["{field}"]' in source, (
            f"the result row must carry {field}; a fixed budget against an "
            "N-growing search space is otherwise invisible in the artifact"
        )
