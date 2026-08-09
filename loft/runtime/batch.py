from __future__ import annotations

import json
import os
import platform
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ProcessPoolExecutor, as_completed
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from statistics import mean, stdev

from loft.config.loader import (
    BASE_DIR,
    config_dir_for_path,
    load_additional_config,
    load_simulation_config,
    resolve_output_cfg,
    INPUT_FILE_LIST_SEPARATOR,
    OUTPUT_PATH_KEY,
    resolve_path,
    save_xml,
    split_input_file_list,
)
from loft.config import settings
from loft.core.rng import seed_random_streams


def _batch_root(output_dir: str | None, config_path: str) -> Path:
    if output_dir:
        root = Path(output_dir)
        if not root.is_absolute():
            root = Path(BASE_DIR) / root
        return root

    config_stem = Path(config_path).stem
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path(BASE_DIR) / "outputs" / "batch" / f"{config_stem}_{timestamp}"


def _disable_output_paths(cfg: dict) -> None:
    output_cfg = cfg.get("output", {})
    if not isinstance(output_cfg, dict):
        return
    for section_cfg in output_cfg.values():
        if isinstance(section_cfg, dict):
            section_cfg[OUTPUT_PATH_KEY] = ""


def _relocate_output_paths(cfg: dict, run_dir: Path) -> None:
    output_cfg = cfg.get("output", {})
    if not isinstance(output_cfg, dict):
        return
    for name, section_cfg in output_cfg.items():
        if not isinstance(section_cfg, dict):
            continue
        raw_path = str(section_cfg.get(OUTPUT_PATH_KEY, "") or "").strip()
        if not raw_path:
            continue
        suffix = Path(raw_path).suffix or ".xml"
        section_cfg[OUTPUT_PATH_KEY] = str(run_dir / f"{name}{suffix}")


def _resolve_input_paths(cfg: dict, *, base_dir: str) -> None:
    input_cfg = cfg.get("input", {})
    if isinstance(input_cfg, dict):
        for key in (
            "network_file",
            "demand_file",
            "background_osm_file",
            "infrastructure_file",
            "operation_strategy_file",
        ):
            raw_path = str(input_cfg.get(key, "") or "").strip()
            if raw_path:
                input_cfg[key] = resolve_path(raw_path, base_dir=base_dir)
        # additional_file is one file OR a comma-separated list, so it resolves
        # per file and is rewritten in the same list form.
        additional_files = split_input_file_list(input_cfg.get("additional_file", ""))
        if additional_files:
            input_cfg["additional_file"] = INPUT_FILE_LIST_SEPARATOR.join(
                resolve_path(name, base_dir=base_dir) for name in additional_files
            )


def _output_path(cfg: dict, name: str) -> Path | None:
    section_cfg = cfg.get("output", {}).get(name, {})
    if not isinstance(section_cfg, dict):
        return None
    raw_path = str(section_cfg.get(OUTPUT_PATH_KEY, "") or "").strip()
    return Path(raw_path) if raw_path else None


def _read_xml(path: Path | None):
    if path is None or not path.exists():
        return None
    return ET.parse(path).getroot()


def _float_attr(row, name: str, default: float = 0.0) -> float:
    return float(row.get(name, str(default)))


def _int_attr(row, name: str, default: int = 0) -> int:
    return int(float(row.get(name, str(default))))


def _mean_or_zero(values) -> float:
    values = list(values)
    return mean(values) if values else 0.0


def _extract_operational_metrics(cfg: dict) -> dict:
    """Extract table-oriented operational metrics from XML outputs."""
    schedule = _read_xml(_output_path(cfg, "preflight_schedule"))
    tripinfo = _read_xml(_output_path(cfg, "tripinfo_output"))
    corridor_output = _read_xml(_output_path(cfg, "corridor_output"))
    safety_metrics = _read_xml(_output_path(cfg, "safety_metrics_output"))
    summary_output = _read_xml(_output_path(cfg, "summary_output"))

    rows: dict[str, float | int] = {}

    flights = schedule.findall("flight") if schedule is not None else []
    if flights:
        priority_flights = [
            flight
            for flight in flights
            if flight.get("priority_class", "regular") != "regular"
        ]
        requested = _int_attr(schedule, "requested_count", len(flights))
        priority_requested = _int_attr(schedule, "priority_requested_count", len(priority_flights))
        rows.update(
            {
                "requested_flights": requested,
                "planned_flights": len(flights),
                "rejected_requests": max(0, requested - len(flights)),
                "medical_priority_requests": priority_requested,
                "medical_priority_plans": len(priority_flights),
                "medical_priority_rejected_requests": max(
                    0,
                    priority_requested - len(priority_flights),
                ),
                "avg_strategic_ground_delay": _mean_or_zero(
                    _float_attr(flight, "ground_delay") for flight in flights
                ),
                "avg_priority_ground_delay": _mean_or_zero(
                    _float_attr(flight, "ground_delay") for flight in priority_flights
                ),
            }
        )
    else:
        priority_flights = []

    summary_steps = summary_output.findall("step") if summary_output is not None else []
    active_summary_steps = [
        step for step in summary_steps
        if _int_attr(step, "running", 0) > 0
    ]
    if active_summary_steps:
        rows.update(
            {
                "avg_active_mean_speed": _mean_or_zero(
                    _float_attr(step, "mean_speed")
                    for step in active_summary_steps
                ),
                "min_active_mean_speed": min(
                    _float_attr(step, "mean_speed")
                    for step in active_summary_steps
                ),
            }
        )

    trips = tripinfo.findall("tripinfo") if tripinfo is not None else []
    if trips:
        priority_ids = {flight.get("id") for flight in priority_flights}
        priority_trips = [trip for trip in trips if trip.get("id") in priority_ids]
        rows.update(
            {
                "completed_deliveries": len(trips),
                "medical_priority_completed_deliveries": len(priority_trips),
                "avg_completed_trip_travel_time": _mean_or_zero(
                    _float_attr(trip, "duration") for trip in trips
                ),
                "avg_completed_trip_operational_delay": _mean_or_zero(
                    _float_attr(trip, "waiting_time") for trip in trips
                ),
                "avg_priority_completed_trip_operational_delay": _mean_or_zero(
                    _float_attr(trip, "waiting_time") for trip in priority_trips
                ),
                "avg_completed_trip_route_length": _mean_or_zero(
                    _float_attr(trip, "route_length") for trip in trips
                ),
                "avg_completed_trip_mean_speed": _mean_or_zero(
                    _float_attr(trip, "mean_speed") for trip in trips
                ),
                "avg_completed_trip_energy_megajoules": _mean_or_zero(
                    _float_attr(trip, "energy_consumed") for trip in trips
                )
                / 1e6,
                "avg_priority_completed_trip_energy_megajoules": _mean_or_zero(
                    _float_attr(trip, "energy_consumed") for trip in priority_trips
                )
                / 1e6,
                "total_completed_trip_energy_megajoules": sum(
                    _float_attr(trip, "energy_consumed") for trip in trips
                )
                / 1e6,
            }
        )

    corridors = corridor_output.findall("corridor") if corridor_output is not None else []
    if corridors:
        rows["peak_observed_corridor_density_veh_per_km"] = max(
            _float_attr(corridor, "density_per_km") for corridor in corridors
        )

    safety_row = safety_metrics.find("metrics") if safety_metrics is not None else None
    if safety_row is not None:
        rows.update(
            {
                "separation_violation_events_below_10m": _int_attr(
                    safety_row,
                    "separation_violation_count",
                ),
                "minimum_observed_separation": _float_attr(
                    safety_row,
                    "minimum_observed_separation",
                ),
                "geofence_violation_events": _int_attr(
                    safety_row,
                    "geofence_violation_count",
                ),
                "maximum_geofence_deviation": _float_attr(
                    safety_row,
                    "maximum_geofence_deviation",
                ),
                "maximum_geofence_excess": _float_attr(
                    safety_row,
                    "maximum_geofence_excess",
                ),
                "controlled_node_conflicts": _int_attr(
                    safety_row,
                    "controlled_node_conflict_count",
                ),
                "maximum_queue_length": _int_attr(safety_row, "maximum_queue_length"),
                "airborne_holding_events": _int_attr(
                    safety_row,
                    "airborne_holding_event_count",
                ),
                "maximum_holding_duration": _float_attr(
                    safety_row,
                    "maximum_holding_duration",
                ),
            }
        )

    return rows


def _write_run_config(base_config_path: str, run_dir: Path, seed: int, disable_xml_outputs: bool) -> Path:
    cfg = load_simulation_config(base_config_path)
    cfg = deepcopy(cfg)
    _resolve_input_paths(cfg, base_dir=config_dir_for_path(base_config_path))
    cfg.setdefault("runtime", {})["random_seed"] = int(seed)
    cfg.setdefault("runtime", {})["gui"] = False

    if disable_xml_outputs:
        _disable_output_paths(cfg)
    else:
        _relocate_output_paths(cfg, run_dir)

    run_dir.mkdir(parents=True, exist_ok=True)
    config_path = run_dir / "simulation_config.xml"
    save_xml(str(config_path), cfg, root_tag="simulation_config")
    return config_path


def _run_single_replication(args: tuple) -> dict:
    (
        base_config_path,
        batch_root,
        run_index,
        seed,
        disable_xml_outputs,
    ) = args
    run_dir = Path(batch_root) / f"run_{run_index:03d}"
    config_path = _write_run_config(
        base_config_path,
        run_dir,
        seed,
        disable_xml_outputs,
    )

    cfg = load_simulation_config(str(config_path))
    config_base_dir = config_dir_for_path(str(config_path))
    settings.activate_simulation_config(str(config_path))

    from loft.config.operation_strategy import apply_operation_strategy
    from loft.core.network import AirspaceNetwork
    from loft.runtime.simulation import AirspaceSimulation

    # One seed, one registry, independent streams per subsystem -- the same
    # replacement for ``np.random.seed`` / ``random.seed`` made in
    # ``loft.runtime.runner``. A replication sweep is exactly the setting the
    # old shared streams hurt most: two seeds could differ in their noise
    # realizations for reasons that had nothing to do with the seed.
    random_streams = seed_random_streams(int(seed))

    from loft.runtime.runner import resolve_time_window

    step_s, begin_s, total_duration_s = resolve_time_window(cfg)
    fcd_interval_s = float(
        cfg.get("output", {}).get("fcd_output", {}).get("interval", 1.0) or 1.0
    )

    start = time.perf_counter()
    network, _, _ = AirspaceNetwork.load_osm(
        resolve_path(cfg["input"]["network_file"], base_dir=config_base_dir)
    )
    additional_file = cfg["input"].get("additional_file", "")
    additional_cfg = (
        load_additional_config(additional_file, base_dir=config_base_dir)
        if additional_file
        else {}
    )
    if additional_file:
        network.apply_additional_config(additional_cfg)
    # Derived support must respect what the USER wrote, and the rewritten
    # per-run config contains every merged default, so explicit-key tracking
    # reads the original base config instead.
    from loft.runtime.runner import apply_infrastructure_support

    apply_infrastructure_support(
        cfg,
        network,
        additional_cfg,
        config_file=base_config_path,
        config_base_dir=config_base_dir,
    )
    strategic_cfg, tactical_cfg, contingency_cfg = apply_operation_strategy(
        cfg,
        network,
        config_base_dir=config_base_dir,
    )
    network_time_s = time.perf_counter() - start

    start = time.perf_counter()
    sim = AirspaceSimulation(
        network,
        demand_file=resolve_path(cfg["input"]["demand_file"], base_dir=config_base_dir),
        output_cfg=resolve_output_cfg(cfg.get("output", {}), base_dir=config_base_dir),
        strategic_planning_cfg=strategic_cfg,
        tactical_cfg=tactical_cfg,
        contingency_cfg=contingency_cfg,
        uncertainty_cfg=cfg.get("uncertainty", {}),
        total_duration_s=total_duration_s,
        begin_time_s=begin_s,
        random_streams=random_streams,
    )
    planning_time_s = time.perf_counter() - start

    start = time.perf_counter()
    active_drone_step_sum = 0
    peak_active_drones = 0
    sampled_active_drone_sum = 0
    sampled_active_drone_count = 0
    peak_active_drones_sampled_1hz = 0
    fcd_vehicle_snapshots_1hz = 0
    next_fcd_sample_s = begin_s
    steps = 0
    while sim.time < total_duration_s:
        sim.step(step_s)
        active_count = len(sim.drones)
        active_drone_step_sum += active_count
        peak_active_drones = max(peak_active_drones, active_count)
        if sim.time >= next_fcd_sample_s - 1e-9:
            fcd_vehicle_snapshots_1hz += active_count
            if active_count:
                sampled_active_drone_sum += active_count
                sampled_active_drone_count += 1
                peak_active_drones_sampled_1hz = max(
                    peak_active_drones_sampled_1hz,
                    active_count,
                )
            next_fcd_sample_s += fcd_interval_s
        steps += 1
    execution_time_s = time.perf_counter() - start
    sim.close()

    total_wall_time_s = network_time_s + planning_time_s + execution_time_s
    metrics = {
        "run_index": int(run_index),
        "random_seed": int(seed),
        "run_output_dir": str(run_dir),
        "run_config": str(config_path),
        "platform": platform.platform(),
        "processor": platform.processor(),
        "python_version": platform.python_version(),
        "simulation_horizon": total_duration_s,
        "simulation_begin": begin_s,
        "simulation_duration": total_duration_s - begin_s,
        "simulation_step": step_s,
        "simulation_steps": steps,
        "model_config": sim.model_config,
        "planned_flights": sim.planned_count,
        "requested_flights": sim.requested_count,
        "rejected_requests": sim.rejected_request_count,
        "completed_deliveries": sim.completed_count,
        "intervention_count": len(sim.intervention_log),
        "peak_active_vehicles_sampled_1hz": peak_active_drones_sampled_1hz,
        "mean_active_vehicles_sampled_1hz": (
            sampled_active_drone_sum / sampled_active_drone_count
            if sampled_active_drone_count
            else 0.0
        ),
        "fcd_vehicle_snapshots_1hz": fcd_vehicle_snapshots_1hz,
        "peak_active_vehicles_step": peak_active_drones,
        "mean_active_vehicles_step": active_drone_step_sum / steps if steps else 0.0,
        "vehicle_step_updates": active_drone_step_sum,
        "network_load_and_smoothing_wall": network_time_s,
        "strategic_planning_wall": planning_time_s,
        "fast_time_execution_wall": execution_time_s,
        "total_wall": total_wall_time_s,
        "execution_fast_time_factor": (
            (total_duration_s - begin_s) / execution_time_s if execution_time_s > 0.0 else 0.0
        ),
        "end_to_end_fast_time_factor": (
            (total_duration_s - begin_s) / total_wall_time_s if total_wall_time_s > 0.0 else 0.0
        ),
    }
    metrics.update(_extract_operational_metrics(cfg))

    metrics_path = run_dir / "metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    return metrics


def _aggregate_metrics(rows: list[dict], *, wall_time_s: float, workers: int, output_dir: Path) -> dict:
    summary = {
        "run_count": len(rows),
        "workers": int(workers),
        "batch_wall": float(wall_time_s),
        "batch_output_dir": str(output_dir),
        "runs": rows,
    }
    if rows:
        simulation_horizon_s = float(
            rows[0].get("simulation_duration", rows[0].get("simulation_horizon", 0.0))
        )
        summary["batch_effective_fast_time_factor"] = (
            simulation_horizon_s * len(rows) / wall_time_s if wall_time_s > 0.0 else 0.0
        )

    numeric_keys = sorted(
        {
            key
            for row in rows
            for key, value in row.items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        }
    )
    aggregates = {}
    for key in numeric_keys:
        values = [float(row[key]) for row in rows if key in row]
        if not values:
            continue
        aggregates[key] = {
            "mean": mean(values),
            "std": stdev(values) if len(values) > 1 else 0.0,
            "min": min(values),
            "max": max(values),
            "values": values,
        }
    summary["aggregates"] = aggregates
    return summary


def run_batch_simulations(
    *,
    config_path: str,
    runs: int,
    workers: int | None = None,
    seed_base: int | None = None,
    output_dir: str | None = None,
    disable_xml_outputs: bool = False,
) -> dict:
    resolved_config_path = str(resolve_path(config_path))
    cfg = load_simulation_config(resolved_config_path)
    run_count = max(1, int(runs))
    worker_count = max(1, int(workers or min(run_count, os.cpu_count() or 1)))
    seed0 = int(seed_base if seed_base is not None else cfg["runtime"]["random_seed"])
    root = _batch_root(output_dir, resolved_config_path)
    root.mkdir(parents=True, exist_ok=True)

    jobs = [
        (
            resolved_config_path,
            str(root),
            run_index,
            seed0 + run_index - 1,
            bool(disable_xml_outputs),
        )
        for run_index in range(1, run_count + 1)
    ]

    started = time.perf_counter()
    rows = []
    with ProcessPoolExecutor(max_workers=worker_count) as executor:
        futures = [executor.submit(_run_single_replication, job) for job in jobs]
        for future in as_completed(futures):
            rows.append(future.result())
    wall_time_s = time.perf_counter() - started
    rows.sort(key=lambda row: row["run_index"])

    summary = _aggregate_metrics(
        rows,
        wall_time_s=wall_time_s,
        workers=worker_count,
        output_dir=root,
    )
    summary_path = root / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary
