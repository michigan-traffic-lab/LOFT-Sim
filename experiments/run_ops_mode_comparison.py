"""Case study: operation-management strategy comparison.

Strategies on the same network and request-level paired demand:

A 2x2 factorial of management concept x booking order, plus the online DCB:

- ``4d``      : 4D volume-based, FCFS booking (earliest conflict-free slot
                in priority/desired-time order);
- ``4d_opt``  : 4D volume-based with optimized booking order (seeded local
                search minimizing rejections then total ground delay).
                Presented as batch (announced-ahead) optimization: all
                requests are declared announced before the operating hour;
- ``dcb``     : element-centric demand-capacity balancing (online FCFS,
                uses no future demand information);
- ``dcb_opt`` : element-centric DCB with the SAME order optimizer over the
                announced demand (batch): rolling entry-count admission, no
                flight-level reservations -- isolates the ordering effect
                within the element-centric concept.

Unified parameterization (v16): every strategy sweeps ONE parameter, the
conflict-point buffer ``beta`` [s], equivalently the nominal rate
``C* = 3600 / beta`` [entries/h]. Element-by-element mapping:

- corridor entries (incl. en-route): 4D books a pairwise entry headway of
  ``beta``; DCB enforces a rolling entry-count quota at ``3600/beta``;
- crossing points: the runner writes ``node_window = beta`` on every
  access-controlled node, which BOTH strategic layers read (the 4D node
  window and the DCB node capacity ``3600/node_window``) -- tactical FCFS
  never reads it;
- vertiport terminals: fixed physical pad envelope on both sides (pad count
  x climb-limited interface traversal, shared single source of truth in
  ``loft.netops.travel_time.interface_traversal_hold_s``), never swept.

The two strategies therefore share one macroscopic rate parameter and
differ only in constraint semantics: pairwise spacing (no bursts) versus
windowed counting (rate-compliant bursts absorbed tactically).

Demand tiers are sized against the bottleneck vertiport (M-Air, ~259
movements/h pad capacity): {120, 160, 200, 240, 280} req/h span ~31-72%
utilization, so even the top tier stays below terminal capacity.

Observation protocol (fixed horizon): demand is generated throughout the
full [0, 3600) s window and the simulation stops at T = 3600 s without a
drain-to-completion phase.  At the cutoff every generated request is
classified as completed, airborne, ground-held, rejected, or cancelled
(``fh_*`` fields), the conservation identity is checked, and accrued
ground-hold / airborne burden is accumulated over ALL generated requests --
unfinished requests stay in the statistics.  Passing a larger
``--simulation-horizon-s`` re-enables the legacy drain continuation; the
fixed-horizon snapshot is still taken the moment the clock crosses T, so
the ``fh_*`` accounting is identical in both modes.

Collected per run: fixed-horizon productivity and burden (``fh_*``),
completed-trip efficiency (conditional secondary: trip time, delay vs
unimpeded, energy), safety (violation episodes, min separation, gap/DRR/TTC
precursors, node conflicts, queues, holds), and computation time (isolated
strategic demand-assignment time + fast-time step wall time).

Usage (from repo root):
    python experiments/run_ops_mode_comparison.py --out outputs/ops_mode_comparison.json
    python experiments/run_ops_mode_comparison.py --pilot
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ProcessPoolExecutor, as_completed

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

# The published comparison runs on the FROZEN paper reproduction artifact, not
# on the recommended-defaults showcase (``example/scenarios/default``). The two
# scenarios were split precisely so that improving the defaults cannot silently
# move published numbers.
DEFAULT_CONFIG = os.path.join(
    REPO_ROOT,
    "example",
    "scenarios",
    "case_study",
    "config",
    "simulation_config.xml",
)

# Demand is sampled for exactly one hour.  The fixed observation horizon
# equals the demand horizon: the run ends at T = 3600 s with the end-of-window
# backlog kept in the statistics.  Extending the simulation past T (legacy
# drain mode) must never create additional demand.
DEMAND_HORIZON_S = 3600.0
OBSERVATION_CUTOFF_S = DEMAND_HORIZON_S
MAX_DEPARTURE_DELAY_S = 900.0
# Legacy drain-mode allowance retained for compatibility runs: thirty minutes
# is a deliberately conservative fixed margin for the final accepted flight to
# clear the network after using its full strategic ground-delay budget.
DRAIN_TRAVEL_MARGIN_S = 1800.0
DRAIN_SIMULATION_HORIZON_S = (
    DEMAND_HORIZON_S + MAX_DEPARTURE_DELAY_S + DRAIN_TRAVEL_MARGIN_S
)
SIMULATION_HORIZON_S = OBSERVATION_CUTOFF_S
# Backward-compatible name and artifact field used by the existing plotting
# and merge scripts: ``duration_s`` continues to mean the demand horizon.
DURATION_S = DEMAND_HORIZON_S
STEP_S = 0.2

STRATEGY_MODES = {
    "4d": "4d_volume",
    "4d_opt": "4d_volume_opt",
    # Clairvoyant hour-ahead batch optimization (fourd_rolling=false): the
    # classical strategic-deconfliction presentation of optimized 4D booking.
    # The rolling variant stays available as the online counterpart.
    "4d_opt_batch": "4d_volume_opt",
    "dcb": "element_centric_dcb",
    # Batch element-centric DCB with the shared order optimizer: the 2x2
    # completion {flight-/element-centric} x {FCFS/optimized order}.
    "dcb_opt": "element_centric_dcb_opt",
    # The same batch DCB engine with the bounded-delay flow-spreading rule
    # active. "Heuristic" names that spreading rule; the seeded local search
    # over the announced request set is how the rule is solved, and it runs
    # here with a 240-iteration budget (see ``_run_one``). For the
    # spreading-only ablation with the order search genuinely off, pass
    # ``optimize_iterations=0`` in the task.
    "dcb_heur": "element_centric_dcb_opt",
}


def _demand_queues_exhausted(sim) -> bool:
    """Whether every online-demand event has been consumed.

    Pre-generated 4D modes have no online queues, so they are exhausted by
    construction.  DCB must consume the queues before a run may drain.
    """
    queues = list(getattr(sim, "_od_arrival_queues", ()) or ())
    queues.extend(getattr(sim, "_route_arrival_queues", ()) or ())
    fallback = getattr(sim, "_fallback_arrival_queue", None)
    # AirspaceSimulation uses the aggregate fallback only when no configured
    # OD/route queues exist; in an OD experiment it intentionally remains
    # untouched and must not prevent drain completion.
    if not queues and fallback is not None:
        queues.append(fallback)
    return all(int(state.get("index", 0)) >= len(state.get("times", ())) for state in queues)


def _drain_status(sim, strategy: str) -> dict:
    """Return comparable end-of-run cohort state without mutating *sim*."""
    unresolved_requests = 0
    if strategy == "dcb" and getattr(sim, "dcb_controller", None) is not None:
        unresolved_requests = int(sim.dcb_controller.get_metrics()["dcb_pending"])
        # Normally drained immediately by the demand executor in ``step``;
        # include it defensively so a future lifecycle change cannot report a
        # false clean drain between proposal and execution.
        unresolved_requests += len(getattr(sim.dcb_controller, "_released", ()) or ())
    rolling = getattr(sim, "_rolling_4d", None)
    if rolling is not None:
        unresolved_requests += len(getattr(rolling, "_pending", ()) or ())

    scheduled = getattr(sim, "_scheduled_flights", ()) or ()
    next_scheduled = int(getattr(sim, "_next_scheduled_flight_idx", 0) or 0)
    unspawned_accepted = max(0, len(scheduled) - next_scheduled)
    injected_pending = len(getattr(sim, "_injected_requests", ()) or ())
    still_held = unresolved_requests + unspawned_accepted + injected_pending

    requested = int(getattr(sim, "requested_count", 0) or 0)
    planned = int(getattr(sim, "planned_count", 0) or 0)
    rejected = int(getattr(sim, "rejected_request_count", 0) or 0)
    completed = int(getattr(sim, "completed_count", 0) or 0)
    after_demand_horizon = float(getattr(sim, "time", 0.0)) >= DEMAND_HORIZON_S - 1e-9
    accounting_complete = planned + rejected == requested
    all_served_completed = completed == planned and not getattr(sim, "drones", ())
    queues_exhausted = _demand_queues_exhausted(sim)
    drain_complete = (
        after_demand_horizon
        and queues_exhausted
        and accounting_complete
        and all_served_completed
        and still_held == 0
    )
    return {
        "drain_complete": bool(drain_complete),
        "queues_exhausted": bool(queues_exhausted),
        "accounting_complete": bool(accounting_complete),
        "all_served_completed": bool(all_served_completed),
        "unresolved_requests": unresolved_requests,
        "unspawned_accepted": unspawned_accepted,
        "still_held": still_held,
    }


def _unimpeded_time_to_progress(drone) -> float:
    """Nominal (unimpeded) time to reach the vehicle's current route progress.

    Mirrors the tripinfo ``unimpeded_s`` convention: the clock starts at the
    first corridor entry, so time spent in the vertical departure leg is not
    credited.  Linear interpolation inside the current corridor.
    """
    from loft.netops.travel_time import estimate_element_etas

    try:
        etas = estimate_element_etas(
            drone.path_corridors, 0.0, speed_profile=drone.speed_profile
        )
    except Exception:
        return 0.0
    corridor_etas = [eta for eta in etas if eta.element_kind == "corridor"]
    if not corridor_etas:
        return 0.0
    idx = int(getattr(drone, "current_corridor_idx", -1))
    if idx < 0:
        return 0.0
    if idx >= len(corridor_etas):
        return float(corridor_etas[-1].exit_time_s)
    eta = corridor_etas[idx]
    corridor = drone.path_corridors[idx]
    length = max(1e-9, float(getattr(corridor, "length", 0.0)))
    progress = float(drone.dynamics.true_state.dist_on_path)
    fraction = min(1.0, max(0.0, progress / length))
    return float(eta.entry_time_s) + fraction * (
        float(eta.exit_time_s) - float(eta.entry_time_s)
    )


def _cutoff_snapshot(sim) -> dict:
    """Request-ledger and active-vehicle state at the observation cutoff.

    Captured the moment the clock crosses the demand horizon so a drain
    continuation (if any) cannot contaminate fixed-horizon accounting.
    """
    active = {}
    for drone in sim.drones:
        request_id = str(getattr(drone, "request_id", "") or "")
        active[drone.drone_id] = {
            "request_id": request_id,
            "depart_time_s": drone.depart_time,
            "waiting_time_s": float(drone.total_waiting_time_s),
            "unimpeded_progress_s": _unimpeded_time_to_progress(drone),
        }
    records = []
    for request_id in sim.request_ledger.ids():
        record = sim.request_ledger.require(request_id)
        records.append({
            "request_id": request_id,
            "status": str(record.status),
            "desired_s": float(record.requested_departure_time_s),
            "updated_s": float(record.updated_time_s),
            "vehicle_id": str(record.vehicle_id or ""),
        })
    return {"time_s": float(sim.time), "records": records, "active": active}


def _fixed_horizon_metrics(snapshot: dict, trips: list[dict], cutoff_s: float) -> dict:
    """Classify every generated request at the cutoff and accrue burden.

    Every request with a desired departure inside [0, T) is exactly one of
    completed / airborne / ground-held / rejected (cancelled reported
    separately), and the accrued ground-hold and airborne burden aggregates
    use ALL generated requests as the denominator -- a request still held at
    T contributes T minus its desired departure.
    """
    trips_by_request = {
        str(t.get("request_id", "")): t for t in trips if t.get("request_id")
    }
    active_by_request = {
        veh["request_id"]: veh
        for veh in snapshot["active"].values()
        if veh["request_id"]
    }
    counts = {
        "completed": 0, "airborne": 0, "ground_held": 0,
        "rejected": 0, "cancelled": 0, "unmapped": 0,
    }
    ground_hold_s = 0.0
    airborne_delay_s = 0.0
    airborne_queue_s = 0.0

    for record in snapshot["records"]:
        desired = float(record["desired_s"])
        status = record["status"]
        veh = active_by_request.get(record["request_id"])
        if status == "COMPLETED":
            counts["completed"] += 1
            trip = trips_by_request.get(record["request_id"])
            if trip is not None:
                ground_hold_s += max(0.0, float(trip["depart_s"]) - desired)
                airborne_delay_s += max(0.0, float(trip["airborne_delay_s"]))
                airborne_queue_s += max(0.0, float(trip["waiting_time_s"]))
        elif status == "ACTIVE":
            if veh is not None and veh["depart_time_s"] is None:
                # Released vehicle that had not left the ground by the cutoff:
                # operationally still a ground hold, not airborne work.
                counts["ground_held"] += 1
                ground_hold_s += max(0.0, cutoff_s - desired)
            elif veh is not None:
                counts["airborne"] += 1
                depart = float(veh["depart_time_s"])
                ground_hold_s += max(0.0, depart - desired)
                airborne_delay_s += max(
                    0.0, (cutoff_s - depart) - float(veh["unimpeded_progress_s"])
                )
                airborne_queue_s += max(0.0, float(veh["waiting_time_s"]))
            else:
                # ACTIVE with no live vehicle at the snapshot should not
                # happen; count it so the conservation check exposes it.
                counts["unmapped"] += 1
        elif status == "DECLINED":
            counts["rejected"] += 1
            ground_hold_s += max(0.0, min(float(record["updated_s"]), cutoff_s) - desired)
        elif status == "CANCELLED":
            counts["cancelled"] += 1
        else:  # PENDING / HELD / CONFIRMED / DELAYED
            counts["ground_held"] += 1
            ground_hold_s += max(0.0, cutoff_s - desired)

    n_requests = len(snapshot["records"])
    classified = sum(counts.values())
    denominator = max(1, n_requests)
    completed = counts["completed"]
    return {
        "fh_cutoff_s": round(cutoff_s, 3),
        "fh_request_records": n_requests,
        "fh_completed": completed,
        "fh_airborne": counts["airborne"],
        "fh_ground_held": counts["ground_held"],
        "fh_rejected": counts["rejected"],
        "fh_cancelled": counts["cancelled"],
        "fh_unmapped": counts["unmapped"],
        "fh_departed": completed + counts["airborne"],
        "fh_unfinished": counts["airborne"] + counts["ground_held"],
        "fh_conservation_ok": bool(classified == n_requests and counts["unmapped"] == 0),
        "fh_completion_throughput_per_h": round(3600.0 * completed / cutoff_s, 3),
        "fh_completion_ratio": round(completed / denominator, 4),
        "fh_ground_hold_total_s": round(ground_hold_s, 3),
        "fh_ground_hold_per_request_s": round(ground_hold_s / denominator, 3),
        "fh_airborne_delay_total_s": round(airborne_delay_s, 3),
        "fh_airborne_delay_per_request_s": round(airborne_delay_s / denominator, 3),
        "fh_airborne_queue_total_s": round(airborne_queue_s, 3),
        "fh_airborne_queue_per_request_s": round(airborne_queue_s / denominator, 3),
        "fh_total_accrued_delay_per_request_s": round(
            (ground_hold_s + airborne_delay_s) / denominator, 3
        ),
    }


def _artifact_payload(results: list[dict]) -> dict:
    """Build a backward-compatible artifact with explicit horizon semantics."""
    simulation_horizon_s = (
        float(results[0].get("simulation_horizon_s", SIMULATION_HORIZON_S))
        if results else SIMULATION_HORIZON_S
    )
    return {
        "duration_s": DEMAND_HORIZON_S,
        "demand_horizon_s": DEMAND_HORIZON_S,
        "simulation_horizon_s": simulation_horizon_s,
        "max_departure_delay_s": MAX_DEPARTURE_DELAY_S,
        "drain_travel_margin_s": max(
            0.0,
            simulation_horizon_s - DEMAND_HORIZON_S - MAX_DEPARTURE_DELAY_S,
        ),
        "dcb_method": "rolling_window_entry_count",
        "dcb_capacity_window_nominal_s": 300.0,
        "strategic_timing_basis": "perf_counter_elapsed_inside_assignment",
        "results": results,
    }


def _run_one(task: dict) -> dict:
    """Worker: one (strategy, parameter, rate, seed) simulation run."""
    from loft.config import settings
    from loft.config.loader import load_simulation_config, config_dir_for_path
    from loft.core.rng import seed_random_streams

    settings.activate_simulation_config(DEFAULT_CONFIG)
    cfg = load_simulation_config(DEFAULT_CONFIG)
    config_base_dir = config_dir_for_path(DEFAULT_CONFIG)

    from loft.config.operation_strategy import apply_operation_strategy
    from loft.core.network import AirspaceNetwork
    from loft.runtime.simulation import AirspaceSimulation

    network, _, _ = AirspaceNetwork.load_osm(
        os.path.join(config_base_dir, "..", "network", "airspace_network_enriched.osm")
    )
    strategic_cfg, tactical_cfg, contingency_cfg = apply_operation_strategy(
        cfg, network, config_base_dir=config_base_dir
    )

    strategy = task["strategy"]
    simulation_horizon_s = float(
        task.get("simulation_horizon_s", SIMULATION_HORIZON_S)
    )
    if simulation_horizon_s < DEMAND_HORIZON_S:
        raise ValueError(
            "simulation_horizon_s must be at least the demand horizon "
            f"({DEMAND_HORIZON_S:g} s)"
        )
    strategic_cfg = dict(strategic_cfg)
    strategic_cfg["model"] = STRATEGY_MODES[strategy]
    strategic_cfg["planning_horizon"] = DEMAND_HORIZON_S
    strategic_cfg["max_departure_delay"] = MAX_DEPARTURE_DELAY_S

    # Unified conflict-point parameter beta [s] for every strategy.  The
    # crossing-node window is a shared STRATEGIC input: the 4D scheduler
    # reads it as its exclusive node window and DCB derives the node
    # capacity 3600/window from the same attribute.  Tactical intersection
    # FCFS does not consume it, so the execution layer stays identical.
    beta_s = float(task["parameter"])
    if beta_s <= 0.0:
        raise ValueError(f"beta must be positive: {task['parameter']!r}")
    for node in network.nodes.values():
        if node.requires_access_control():
            node.node_window = beta_s

    if strategy in {"4d", "4d_opt", "4d_opt_batch"}:
        # Pairwise semantics: corridor entry headway = beta at every
        # directed corridor entry (per-element reservation buffers override
        # the scheduler-level separation_time).
        strategic_cfg["separation_time"] = beta_s
        strategic_cfg["fourd_optimize_iterations"] = 150
        strategic_cfg["fourd_optimize_patience"] = 50
        if strategy == "4d_opt_batch" or task.get("fourd_optimizer") == "batch":
            # Batch (announced-ahead) optimization: the scenario declares
            # every request announced before the operating hour, so the
            # optimized family is classical pre-flight strategic
            # deconfliction over the announced demand. The rolling online
            # variant remains available without the flag.
            strategic_cfg["fourd_rolling"] = False
        for corridor in network.corridors.values():
            corridor.reservation_buffer = beta_s
    else:
        # Rolling-count semantics at the same nominal rate: every corridor
        # entry quota is 3600/beta entries/h (the numeric spec applies to
        # corridors only; crossing nodes follow node_window = beta above
        # and vertiports keep their physical pad envelope).
        strategic_cfg["dcb_capacity_per_hour"] = 3600.0 / beta_s
        # dcb_horizon is how far ahead a RELEASE is searched. It does not
        # decide which elements are checked -- every element on a request's
        # path is, however far along it sits. dcb_bucket is retired: capacity
        # has been a rolling window (dcb_capacity_window) since the
        # count-based envelope replaced fixed buckets.
        strategic_cfg["dcb_horizon"] = 900.0
        # Capacity means an entry-count quota in a rolling window.  The
        # controller rounds that quota to an integer and adjusts each
        # element's effective window so its long-run rate remains exact.
        strategic_cfg["dcb_capacity_window"] = 300.0
        # Exact parity with the 4D departure search step (1 s): do not hand
        # DCB a coarser ground-hold quantization than its competitor.
        strategic_cfg["dcb_release_step"] = 1.0
        if strategy in {"dcb_opt", "dcb_heur"}:
            # dcb_opt: same optimizer budget as the optimized-4D family for a
            # controlled comparison of the ordering effect.
            #
            # dcb_heur: 240 iterations, patience 50.  "Heuristic" names the
            # bounded-delay FLOW-SPREADING rule, not an absence of search --
            # the local search is simply how that spreading heuristic is
            # solved over the announced request set.  240 is the intended and
            # published setting and reproduces
            # ``outputs/ops_mode_comparison_paper.json``.
            #
            # It is written explicitly here because it used to be written as
            # ``iterations = 0`` and reached the scheduler as 240 only through
            # a falsey-zero fallback in ``loft/runtime/simulation.py``
            # (``int(cfg.get("fourd_optimize_iterations", 240) or 240)``, and
            # ``0 or 240`` is 240).  The two places expressed opposite intent
            # and the bug was what produced the correct behaviour.  The
            # fallback is now fixed -- an explicit 0 means zero iterations --
            # so the budget has to be stated for real.  Effective value before
            # and after: 240, unchanged.
            #
            # Pass ``optimize_iterations=0`` in a task to run the
            # spreading-only ablation with the order search genuinely off.
            iterations = 150 if strategy == "dcb_opt" else 240
            # Task-level override, following the same "task keys override for
            # variants" convention as spread_target/smoothing_weight below.
            # ``optimize_iterations=0`` runs the spreading-only ablation with
            # the order search off; anything else re-parameterizes the budget.
            iteration_override = task.get("optimize_iterations")
            if iteration_override not in {None, ""}:
                iterations = int(iteration_override)
            strategic_cfg["fourd_optimize_iterations"] = iterations
            strategic_cfg["fourd_optimize_patience"] = 50
            # Optional flow-smoothing objective term (delay-seconds per unit
            # of squared window utilization); 0 = pure ordering comparison.
            smoothing = task.get("smoothing_weight")
            if smoothing not in {None, ""}:
                strategic_cfg["dcb_opt_smoothing_weight"] = float(smoothing)
            # Bounded-delay flow spreading (burst smoothing) is part of the
            # official optimized-DCB recipe: each concept gets the optimizer
            # its own lever supports -- 4D optimizes booking order, DCB
            # optimizes flow uniformity. Local 3600 s validation @280:
            # airborne queue exposure -13..-33%, sub-90 m exposure -15..-30%,
            # DRR/T_gap improved, total delay ~unchanged (waiting moves from
            # air to bounded ground hold). Task keys override for variants.
            spread_target = task.get("spread_target", 1.0)
            # The spreading budget is how much delay the rule may ADD, on top
            # of whatever the quota already requires, to reach the uniform
            # spacing target. It is not a rejection threshold: a request that
            # exhausts it is still admitted, just less evenly spaced.
            #
            # 240 s. Returns saturate there -- 480 s changes the resulting
            # fifth-percentile gap by under 2 % at every beta -- so it is the
            # point where the rule stops being budget-limited rather than a
            # value picked for its outcome. It remains well inside the
            # max_departure_delay both families share (900 s), which is the
            # constraint that actually decides whether a flight is served.
            #
            # A wider budget also costs LESS compute, not more: _spread_release
            # solves an exact interval sweep, and a narrow window forces it into
            # the enumerate-every-cone-crossing fallback far more often
            # (measured: 10.7 -> 4.6 ms/request at beta = 40 s).
            spread_tolerance = task.get("spread_tolerance_s", 240.0)
            strategic_cfg["dcb_opt_spread_target"] = float(spread_target or 0.0)
            # These three keys are authorable in operation_strategy.xml as of
            # the commit that added them to DEFAULT_STRATEGIC_CONFIG. Until
            # then they existed only here: the simulation read them out of the
            # strategic_planning_cfg dict this script hands it in-process, and
            # the same names in an XML file were rejected as unknown keys. The
            # published DCB Heur. configuration could not be written down by
            # anyone who was not running this script.
            strategic_cfg["dcb_opt_spread_tolerance"] = float(spread_tolerance or 0.0)

    # Seed AFTER network load / strategy binding so every strategy consumes the
    # demand stream from an identical state (request-level paired demand).
    # Pairing used to rest on "nothing draws before this line"; with per-
    # subsystem streams the demand realization is paired across strategies by
    # construction, whatever else the run draws. See loft.core.rng.
    seed = int(task["seed"])
    random_streams = seed_random_streams(seed)

    with tempfile.TemporaryDirectory() as tmp:
        tripinfo_path = os.path.join(tmp, "tripinfo.xml")
        safety_path = os.path.join(tmp, "safety.xml")
        demand_path = _write_od_demand(
            tmp, network, task["rate_per_hour"], task.get("profile", "uniform")
        )
        sim = AirspaceSimulation(
            network,
            demand_file=demand_path,
            strategic_planning_cfg=strategic_cfg,
            tactical_cfg=tactical_cfg,
            contingency_cfg=contingency_cfg,
            output_cfg={
                "tripinfo_output": {"file": tripinfo_path},
                "safety_metrics_output": {"file": safety_path},
            },
            total_duration_s=simulation_horizon_s,
            random_streams=random_streams,
        )

        step_times = []
        drain_complete = False
        cutoff_snapshot = None
        while sim.time < simulation_horizon_s - 1e-9:
            step_started = time.perf_counter()
            sim.step(min(STEP_S, simulation_horizon_s - sim.time))
            step_times.append(time.perf_counter() - step_started)
            if cutoff_snapshot is None and sim.time >= OBSERVATION_CUTOFF_S - 1e-9:
                # Fixed-horizon accounting state, taken the moment the clock
                # crosses T so any drain continuation cannot contaminate it.
                cutoff_snapshot = _cutoff_snapshot(sim)
            if _drain_status(sim, strategy)["drain_complete"]:
                drain_complete = True
                break
        if cutoff_snapshot is None:
            cutoff_snapshot = _cutoff_snapshot(sim)

        drain = _drain_status(sim, strategy)
        drain_complete = drain_complete or drain["drain_complete"]

        result = {
            **{k: task[k] for k in ("strategy", "parameter", "rate_per_hour", "seed")},
            "beta_s": beta_s,
            "nominal_rate_per_hour": round(3600.0 / beta_s, 3),
            "profile": task.get("profile", "uniform"),
            "role": task.get("role", ""),
            "fourd_optimizer": (
                ("batch" if strategic_cfg.get("fourd_rolling") is False else "rolling")
                if strategy in {"4d_opt", "4d_opt_batch"} else ""
            ),
            "worker_pool_size": task.get("worker_pool_size"),
            "requested": sim.requested_count,
            "planned": sim.planned_count,
            "completed": sim.completed_count,
            "rejected": sim.rejected_request_count,
            "active_at_end": len(sim.drones),
            "demand_horizon_s": DEMAND_HORIZON_S,
            "simulation_horizon_s": simulation_horizon_s,
            "observation_horizon_semantics": (
                "fixed_horizon_no_drain"
                if simulation_horizon_s <= DEMAND_HORIZON_S + 1e-9
                else "drain_after_demand_horizon"
            ),
            "simulated_until_s": round(sim.time, 3),
            "drain_complete": drain_complete,
            "unresolved_requests": drain["unresolved_requests"],
            "unspawned_accepted": drain["unspawned_accepted"],
            # The simulation step is an INPUT to any count-to-seconds
            # conversion downstream (a sample count is proportional to 1/dt),
            # so it travels with the row rather than being re-declared as a
            # literal in the summariser.
            #
            # It is a property of the RUN, not of the strategy, and it belongs
            # in the unconditional part of the row for that reason. It used to
            # be written inside the ``else:`` arm below, which excluded every
            # ``dcb`` row: 590 of the 2950 rows in ops_mode_comparison_v20.json
            # carry no step, and they are exactly the dcb rows. That is enough
            # to make summarize_ops_eval.py refuse the sweep's own artifact --
            # it hard-requires the field on every non-error row and exits
            # before printing the table -- so the paper's table script could
            # not be run on the paper's own results.
            "time_step_s": float(STEP_S),
            # Fast-time loop cost.
            "step_wall_mean_ms": round(1000.0 * statistics.mean(step_times), 4),
            "step_wall_p95_ms": round(
                1000.0 * statistics.quantiles(step_times, n=20)[-1], 4
            ),
            "sim_wall_s": round(sum(step_times), 2),
        }

        # Strategy-level demand-assignment computation time and ground delay.
        if strategy == "dcb":
            controller = sim.dcb_controller
            metrics = controller.get_metrics()
            result["mean_ground_delay_s"] = metrics["dcb_mean_ground_delay_s"]
            result["total_ground_delay_s"] = metrics["dcb_total_ground_delay_s"]
            result["still_held"] = drain["still_held"]
            result["ground_delay_cohort_count"] = metrics["dcb_released"]
            result["strategic_compute_s"] = metrics["dcb_compute_time_s"]
            # Reproducibility for the heterogeneous envelope: retain the
            # actual C, integer quota, and effective rolling window of every
            # constrained element.  This makes it impossible to mistake the
            # scale parameter for one uniform network-wide capacity.
            result["dcb_capacity_window_nominal_s"] = controller.capacity_window_s
            result["dcb_element_capacity_windows"] = {
                element_id: {
                    "capacity_per_hour": round(
                        float(controller._capacity_cache[element_id]), 6
                    ),
                    "quota": int(quota),
                    "window_s": round(float(window_s), 6),
                }
                for element_id, (quota, window_s)
                in sorted(controller._element_windows.items())
            }
        else:
            # Use only flights that were actually released into the simulator,
            # matching DCB's confirmed-release cohort.  A normally drained
            # run has this cohort equal to both ``planned`` and ``completed``.
            released_flights = sim._scheduled_flights[: sim._next_scheduled_flight_idx]
            delays = [
                flight.departure_time_s - flight.desired_departure_time_s
                for flight in released_flights
            ]
            result["mean_ground_delay_s"] = (
                round(sum(delays) / len(delays), 3) if delays else 0.0
            )
            result["total_ground_delay_s"] = round(sum(delays), 3)
            result["still_held"] = drain["still_held"]
            result["ground_delay_cohort_count"] = len(released_flights)
            result["strategic_compute_s"] = round(sim.strategic_compute_time_s, 6)
            # The order-search budget is a fixed constant against a search
            # space that grows with the request count, so the row states what
            # the search actually spent and why it stopped.  A budget-limited
            # termination at one demand tier and a patience-limited one at
            # another is not a like-for-like comparison, and without these two
            # fields nothing in the artifact says which happened.
            result["optimizer_iteration_budget"] = int(
                strategic_cfg.get("fourd_optimize_iterations", 0) or 0
            )
            result["optimizer_iterations_used"] = int(
                getattr(sim, "strategic_optimize_iterations_used", 0)
            )
            result["optimizer_terminated_by"] = str(
                getattr(sim, "strategic_optimize_terminated_by", "not_optimized")
            )
            if strategy in {"dcb_opt", "dcb_heur"}:
                result["dcb_opt_smoothing_weight"] = float(
                    strategic_cfg.get("dcb_opt_smoothing_weight", 0.0) or 0.0
                )
                result["dcb_opt_spread_target"] = float(
                    strategic_cfg.get("dcb_opt_spread_target", 0.0) or 0.0
                )
                # The RESULT column keeps its ``_s``. It is an artifact column,
                # not a config key: ops_mode_comparison_v20.json already ships
                # with this name and the plotting/merge scripts outside this
                # repository read it. Renaming it would silently produce rows
                # those scripts cannot join against the published ones, which
                # costs more than the inconsistency with the config key it is
                # read from.
                result["dcb_opt_spread_tolerance_s"] = float(
                    strategic_cfg.get("dcb_opt_spread_tolerance", 0.0) or 0.0
                )
            reference = getattr(sim, "dcb_capacity_reference", None)
            if strategy in {"dcb_opt", "dcb_heur"} and reference is not None:
                # Same reproducibility record as the online DCB rows.
                result["dcb_capacity_window_nominal_s"] = reference.capacity_window_s
                result["dcb_element_capacity_windows"] = {
                    element_id: {
                        "capacity_per_hour": round(
                            float(reference._capacity_cache[element_id]), 6
                        ),
                        "quota": int(quota),
                        "window_s": round(float(window_s), 6),
                    }
                    for element_id, (quota, window_s)
                    in sorted(reference._element_windows.items())
                }
        result["strategic_compute_per_request_ms"] = round(
            1000.0 * result["strategic_compute_s"] / max(1, sim.requested_count), 4
        )
        rolling = getattr(sim, "_rolling_4d", None)
        if rolling is not None and getattr(rolling, "cycle_wall_times_s", None):
            cycles = sorted(rolling.cycle_wall_times_s)
            result["replan_cycle_count"] = len(cycles)
            result["replan_cycle_p50_ms"] = round(1000.0 * cycles[len(cycles) // 2], 3)
            result["replan_cycle_p95_ms"] = round(
                1000.0 * cycles[max(0, int(0.95 * len(cycles)) - 1)], 3
            )
            result["replan_cycle_max_ms"] = round(1000.0 * cycles[-1], 3)

        sim.close()
        result.update(_parse_tripinfo(tripinfo_path))
        result.update(_parse_safety(safety_path))
        result.update(
            _fixed_horizon_metrics(
                cutoff_snapshot,
                _parse_tripinfo_rows(tripinfo_path),
                OBSERVATION_CUTOFF_S,
            )
        )

    # Terminal-capacity context: static pad-capacity envelopes and realized
    # movements per vertiport, to verify demand stays below the bottleneck.
    from loft.core.infrastructure import NodeType
    from loft.netops.dcb import vertiport_capacity_per_hour

    vertiports = [n for n in network.nodes.values() if n.node_type == NodeType.VERTIPORT]
    result["vertiport_capacity_per_hour"] = {
        v.node_id: round(vertiport_capacity_per_hour(v, network), 1) for v in vertiports
    }

    return result


# Temporal demand profiles: 'uniform' is a homogeneous Poisson stream per OD
# pair; 'peak<k>' (e.g. peak2, peak4) concentrates the same hourly volume
# into a piecewise non-homogeneous Poisson with a 15-minute midday peak
# window whose rate is k times the off-peak rate (volume-preserving).
PEAK_WINDOW = (1350.0, 2250.0)


def _profile_windows(profile: str, duration_s: float):
    """[(begin_s, end_s, rate_multiplier)] with hourly volume preserved."""
    if profile in {"", "uniform"}:
        return [(0.0, duration_s, 1.0)]
    if profile.startswith("peak"):
        k = float(profile[4:])
        begin, end = PEAK_WINDOW
        window = end - begin
        # rate_off * (duration - window) + k * rate_off * window = R * duration
        off_scale = duration_s / (duration_s - window + k * window)
        return [
            (0.0, begin, off_scale),
            (begin, end, k * off_scale),
            (end, duration_s, off_scale),
        ]
    raise ValueError(f"Unknown demand profile: {profile!r}")


def _write_od_demand(
    tmp_dir: str, network, total_rate_per_hour: float, profile: str = "uniform"
) -> str:
    """Write an OD-stream demand config: Poisson per routable vertiport pair.

    All strategies generate arrivals from these streams with the same seeded
    RNG, so demand instances are request-level paired across strategies
    (within one demand profile).
    """
    from loft.core.infrastructure import NodeType

    vertiports = [n for n in network.nodes.values() if n.node_type == NodeType.VERTIPORT]
    pairs = []
    for origin in vertiports:
        for destination in vertiports:
            if origin is destination:
                continue
            path = network.find_path(origin, destination, vehicle_type="hybrid")
            if path and network.nodes_to_corridors(path):
                pairs.append((origin.node_id, destination.node_id))
    if not pairs:
        raise RuntimeError("No routable vertiport OD pairs in the network.")

    per_pair = total_rate_per_hour / len(pairs)
    rows = []
    for origin, destination in pairs:
        for begin_s, end_s, multiplier in _profile_windows(profile, DEMAND_HORIZON_S):
            rows.append(
                f'    <flow origin="{origin}" destination="{destination}"'
                f' arrival_rate_per_hour="{per_pair * multiplier:.6f}"'
                f' begin="{begin_s:.0f}" end="{end_s:.0f}"/>'
            )
    text = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<demand_config>\n  <flows>\n" + "\n".join(rows) + "\n  </flows>\n</demand_config>\n"
    )
    path = os.path.join(tmp_dir, "demand_config.xml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def _parse_tripinfo_rows(path: str) -> list[dict]:
    """Per-trip records for completed flights (request-ledger join keys)."""
    if not os.path.exists(path):
        return []
    root = ET.parse(path).getroot()
    return [
        {
            "request_id": r.get("request_id", ""),
            "depart_s": float(r.get("depart", "0")),
            "arrive_s": float(r.get("arrive", "0")),
            "waiting_time_s": float(r.get("waiting_time", "0")),
            "airborne_delay_s": float(r.get("airborne_delay", "0")),
        }
        for r in root.findall("tripinfo")
    ]


def _parse_tripinfo(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    root = ET.parse(path).getroot()
    rows = root.findall("tripinfo")
    if not rows:
        return {"trip_count": 0}
    durations = [float(r.get("duration", "0")) for r in rows]
    arrivals = [float(r.get("arrive", "0")) for r in rows]
    waits = [float(r.get("waiting_time", "0")) for r in rows]
    airborne_delays = [float(r.get("airborne_delay", "0")) for r in rows]
    energies = [float(r.get("energy_consumed", "0")) for r in rows]
    n = len(rows)
    airborne_sorted = sorted(airborne_delays)
    movements: dict[str, int] = {}
    for r in rows:
        for key in ("origin", "destination"):
            name = r.get(key, "")
            if name:
                movements[name] = movements.get(name, 0) + 1
    return {
        "vertiport_movements": movements,
        "trip_count": n,
        "mean_trip_duration_s": round(sum(durations) / n, 3),
        "mean_airborne_wait_s": round(sum(waits) / n, 3),
        "mean_airborne_delay_s": round(sum(airborne_delays) / n, 3),
        "p95_airborne_delay_s": round(airborne_sorted[max(0, int(0.95 * n) - 1)], 3),
        "mean_trip_energy_j": round(sum(energies) / n, 1),
        # Fixed-window and drain-tail views of the served cohort.
        "completions_within_demand_window": sum(
            1 for a in arrivals if a <= DEMAND_HORIZON_S + 1e-9
        ),
        "makespan_s": round(max(arrivals), 1) if arrivals else 0.0,
    }


def _parse_safety(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    root = ET.parse(path).getroot()
    metrics = root.find("metrics")
    if metrics is None:
        return {}

    # Percentile columns whose accumulator ran off the end of its binned range
    # emit ``saturated_above_<ceiling>`` instead of a fabricated bin edge (the
    # writer used to report exactly 1001.0 m / 120.25 s / 20.05, values that
    # read as real measurements).  Such a run has no measured value, only a
    # lower bound, so the metric itself becomes ``None`` and a companion
    # ``<field>_censored_above`` carries the bound.  ``saturated_metrics``
    # names every affected column so the loss is visible in the artifact
    # instead of showing up as a silently missing point.
    saturated: list[str] = []
    censored: dict[str, float] = {}

    def _f(name, default="0", output_name=None):
        raw = metrics.get(name, default)
        if raw in {"", None}:
            return None
        if isinstance(raw, str) and raw.startswith("saturated_"):
            saturated.append(f"{name}={raw}")
            if raw.startswith("saturated_above_"):
                try:
                    bound = float(raw[len("saturated_above_"):])
                except ValueError:
                    bound = None
                if bound is not None:
                    censored[f"{output_name or name}_censored_above"] = bound
            return None
        return float(raw)

    parsed = {
        "separation_violations": int(_f("separation_violation_count")),
        "min_separation_m": _f("minimum_observed_separation", "nan"),
        "node_conflicts": int(_f("controlled_node_conflict_count")),
        "max_queue_len": int(_f("maximum_queue_length")),
        "holding_events": int(_f("airborne_holding_event_count")),
        "max_holding_s": _f("maximum_holding_duration"),
        "geofence_violations": int(_f("geofence_violation_count")),
        "queue_pair_samples": int(_f("queue_pair_samples")),
        "gap_p05_m": _f("gap_p05", "", "gap_p05_m"),
        "gap_min_m": _f("gap_min", ""),
        "drr_peak": _f("drr_peak", ""),
        "drr_p95": _f("drr_p95", "", "drr_p95"),
        "ttc_min_s": _f("ttc_min", ""),
        "ttc_p05_s": _f("ttc_p05", "", "ttc_p05_s"),
    }
    # New sensitivity metrics are optional so a DCB-only replacement can use
    # the unchanged v9 writer without silently fabricating zero-valued fields.
    optional_float_attrs = {
        "queue_pair_seconds": "queue_pair_seconds",
        "cruise_flight_seconds": "cruise_flight_seconds",
        "queue_pair_seconds_per_cruise_flight_hour": (
            "queue_pair_seconds_per_cruise_flight_hour"
        ),
        "all_pair_min_separation_m": "all_pair_minimum_observed_separation",
        "all_pair_gap_p05_m": "all_pair_gap_p05",
        "all_pair_gap_min_m": "all_pair_gap_min",
        "all_pair_drr_peak": "all_pair_drr_peak",
        "all_pair_drr_p95": "all_pair_drr_p95",
        "all_pair_ttc_min_s": "all_pair_ttc_min",
        "all_pair_ttc_p05_s": "all_pair_ttc_p05",
        "gap_below_10_count": "gap_below_10_count",
        "gap_below_30_count": "gap_below_30_count",
        "gap_below_50_count": "gap_below_50_count",
        "gap_below_90_count": "gap_below_90_count",
        "all_pair_gap_below_10_count": "all_pair_gap_below_10_count",
        "all_pair_gap_below_30_count": "all_pair_gap_below_30_count",
        "all_pair_gap_below_50_count": "all_pair_gap_below_50_count",
        "all_pair_gap_below_90_count": "all_pair_gap_below_90_count",
        "terminal_zone_pair_seconds": "terminal_zone_pair_seconds",
        "pad_overcapacity_seconds": "pad_overcapacity_seconds",
        "max_pad_concurrency_excess": "max_pad_concurrency_excess",
    }
    for output_name, attribute_name in optional_float_attrs.items():
        if metrics.get(attribute_name) is not None:
            parsed[output_name] = _f(attribute_name, "", output_name)
    if metrics.get("all_pair_separation_violation_count") is not None:
        parsed["all_pair_separation_violations"] = int(
            _f("all_pair_separation_violation_count")
        )
    if saturated:
        parsed["saturated_metrics"] = sorted(saturated)
        parsed.update(censored)
    return parsed


# Unified conflict-point buffer sweep [s]; C* = 3600/beta [entries/h].
# 90 s is omitted: at beta = 90 the crossing-point rate cap (40/h) saturates
# far below the crossing demand at the upper demand tiers for every strategy.
# 35/40 densify the sweep across the crossing-point saturation
# (3600/beta falls below the through-crossing flow near beta=39 s
# at 280 requests/h), so the trade-space curves resolve the knee.
# Uniform 5 s steps through the operationally relevant range. 20 -> 30 used
# to be a single 10 s step, and it sat exactly where the two families part:
# one step there moves the 4-D margin from 75 to 249 m while the DCB curves do
# not move at all, a transition the coarse grid hid completely.
BETA_GRID = [10.0, 15.0, 20.0, 25.0, 30.0, 35.0, 40.0, 45.0, 60.0]
REP_BETA = 20.0


def build_grid(pilot: bool, profiles: list[str] | None = None) -> list[dict]:
    profiles = profiles or ["uniform"]
    if pilot:
        rates = [240.0]
        seeds = range(2)
        strategies = [
            ("4d", REP_BETA), ("4d_opt", REP_BETA),
            ("dcb", REP_BETA), ("dcb_opt", REP_BETA),
        ]
    else:
        # v14 layout, v16 parameterization: one shared beta grid for every
        # strategy family. Calibration/sensitivity sweep on seeds 0-9
        # (operating-point selection only, so half the replication of the
        # held-out set suffices), held-out evaluation of the representative
        # operating points on seeds 20-39, extra replications at the highest
        # demand (seeds 40-59), and a nonstationary-demand sensitivity case
        # (peak4). The optimized-4D family runs the batch (announced-ahead)
        # optimizer everywhere; see _with_batch_optimizer.
        rates = [120.0, 160.0, 200.0, 240.0, 280.0]
        sweep_seeds = range(10)
        eval_seeds = range(20, 40)
        dense_seeds = range(40, 60)
        sweep_strategies = [
            (strategy, beta)
            for strategy in ("dcb", "dcb_opt", "dcb_heur", "4d", "4d_opt")
            for beta in BETA_GRID
        ]
        rep_strategies = [
            ("4d", REP_BETA), ("4d_opt", REP_BETA),
            ("dcb", REP_BETA), ("dcb_opt", REP_BETA), ("dcb_heur", REP_BETA),
        ]

        grid = []
        for profile in profiles:
            for rate in rates:
                for seed in sweep_seeds:
                    for strategy, parameter in sweep_strategies:
                        grid.append({
                            "strategy": strategy, "parameter": parameter,
                            "rate_per_hour": rate, "seed": seed,
                            "profile": profile, "role": "calibration",
                        })
                for seed in eval_seeds:
                    for strategy, parameter in rep_strategies:
                        grid.append({
                            "strategy": strategy, "parameter": parameter,
                            "rate_per_hour": rate, "seed": seed,
                            "profile": profile, "role": "evaluation",
                        })
            for seed in dense_seeds:
                for strategy, parameter in rep_strategies:
                    grid.append({
                        "strategy": strategy, "parameter": parameter,
                        "rate_per_hour": 280.0, "seed": seed,
                        "profile": profile, "role": "evaluation",
                    })
            for seed in eval_seeds:
                for strategy, parameter in rep_strategies:
                    grid.append({
                        "strategy": strategy, "parameter": parameter,
                        "rate_per_hour": 240.0, "seed": seed,
                        "profile": "peak4", "role": "demand_sensitivity",
                    })
        return _with_batch_optimizer(grid)

    grid = []
    for profile in profiles:
        for rate in rates:
            for seed in seeds:
                for strategy, parameter in strategies:
                    grid.append({
                        "strategy": strategy,
                        "parameter": parameter,
                        "rate_per_hour": rate,
                        "seed": seed,
                        "profile": profile,
                    })
    return _with_batch_optimizer(grid)


def _with_batch_optimizer(grid: list[dict]) -> list[dict]:
    """Run the optimized-4D family with the batch (announced-ahead) optimizer.

    The scenario declares every request announced before the operating hour,
    so optimized booking is presented as classical pre-flight strategic
    deconfliction over the announced demand: one batch optimization, in
    calibration AND evaluation alike (methodological consistency; ~3x
    cheaper than the rolling variant). The online rolling optimizer remains
    available by clearing this flag for a variant study.
    """
    for task in grid:
        if task["strategy"] == "4d_opt":
            task["fourd_optimizer"] = "batch"
    return grid


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=os.path.join(REPO_ROOT, "outputs", "ops_mode_comparison.json"))
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    parser.add_argument(
        "--simulation-horizon-s",
        type=float,
        default=SIMULATION_HORIZON_S,
        help=(
            "Simulation horizon. Default is the fixed one-hour observation "
            "window (no drain phase); pass a larger value (e.g. "
            f"{DRAIN_SIMULATION_HORIZON_S:g}) for a legacy drain-to-completion "
            "compatibility run. Fixed-horizon fh_* accounting is captured at "
            "T = 3600 s in both modes."
        ),
    )
    parser.add_argument(
        "--strategies",
        default="",
        help="Comma-separated strategy filter (e.g. 'dcb' to re-run only DCB rows).",
    )
    parser.add_argument(
        "--configs",
        default="",
        help="Restrict to specific (strategy, parameter) configs, e.g. "
             "'4d:20,4d_opt:20,dcb:x0.3' (calibrated-point follow-up runs).",
    )
    parser.add_argument(
        "--profiles",
        default="uniform",
        help="Comma-separated temporal demand profiles: uniform, peak2, peak4, ... "
             "(peak<k> = 15-min midday window at k times the off-peak rate, "
             "volume-preserving).",
    )
    args = parser.parse_args()

    profiles = [token.strip() for token in args.profiles.split(",") if token.strip()]
    grid = build_grid(args.pilot, profiles)
    if args.simulation_horizon_s < DEMAND_HORIZON_S:
        parser.error(
            f"--simulation-horizon-s must be >= {DEMAND_HORIZON_S:g}"
        )
    for task in grid:
        task["simulation_horizon_s"] = float(args.simulation_horizon_s)
        task["worker_pool_size"] = int(args.workers)
    partial = False
    if args.strategies:
        wanted = {token.strip() for token in args.strategies.split(",") if token.strip()}
        grid = [task for task in grid if task["strategy"] in wanted]
        partial = True
    if args.configs:
        wanted_configs = set()
        for token in args.configs.split(","):
            token = token.strip()
            if not token:
                continue
            strategy, _, parameter = token.partition(":")
            try:
                parameter = float(parameter)
            except ValueError:
                pass  # 'auto' / 'x0.3' style parameters stay strings
            wanted_configs.add((strategy.strip(), str(parameter)))
        grid = [t for t in grid if (t["strategy"], str(t["parameter"])) in wanted_configs]
        partial = True
    if partial and args.out == parser.get_default("out"):
        parser.error(
            "--strategies/--configs produce a PARTIAL result set: pass an "
            "explicit --out so the full-grid artifact is never overwritten, "
            "then combine with scripts/merge_ops_results.py."
        )
    if not grid:
        parser.error("Empty grid after filtering; check --strategies/--configs.")
    print(f"grid: {len(grid)} runs, workers={args.workers}", flush=True)
    started = time.monotonic()
    results = []
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    checkpoint_path = args.out + ".partial"
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(_run_one, task): task for task in grid}
        for i, future in enumerate(as_completed(futures), 1):
            task = futures[future]
            try:
                results.append(future.result())
            except Exception as exc:  # keep the sweep alive, record the failure
                results.append({**task, "error": str(exc)})
                print(f"  FAILED {task}: {exc}", flush=True)
            if i % 10 == 0 or i == len(grid):
                elapsed = time.monotonic() - started
                print(f"  {i}/{len(grid)} done ({elapsed:.0f}s)", flush=True)
                # Checkpoint so a coordinator crash cannot discard hours of
                # completed runs.
                with open(checkpoint_path, "w", encoding="utf-8") as f:
                    json.dump(_artifact_payload(results), f)

    results.sort(key=_result_key)
    tmp_path = args.out + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(_artifact_payload(results), f, indent=1)
    os.replace(tmp_path, args.out)
    if os.path.exists(checkpoint_path):
        os.remove(checkpoint_path)
    print(f"wrote {args.out}", flush=True)


def _result_key(row: dict):
    return (
        str(row.get("profile", "uniform")),
        str(row.get("strategy", "")),
        str(row.get("parameter", "")),
        float(row.get("rate_per_hour", 0.0)),
        int(row.get("seed", 0)),
    )


if __name__ == "__main__":
    main()
