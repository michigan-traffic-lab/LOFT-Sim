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
