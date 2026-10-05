from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

from loft.config import settings
from loft.core.rng import seed_random_streams
from loft.safety.saturation import reset_saturation, saturation_registry
from loft.config.loader import (
    config_dir_for_path,
    explicit_uncertainty_paths,
    load_additional_config,
    load_simulation_config,
    resolve_output_cfg,
    resolve_path,
)


def apply_infrastructure_support(cfg, network, additional_cfg, *, config_file=None, config_base_dir=None):
    """Derive support conditions from the scenario's CNS infrastructure layer.

    The CNS sites come from ``input.infrastructure_file`` — a normal ``.osm``
    document with one node per site carrying its position and every device
    parameter as node tags — resolved here from *cfg* so every entry point
    reads the same input. ``additional_cfg`` is the loaded
    ``input.additional_file`` document (an empty mapping when the input is not
    configured); the only infrastructure content it still carries is the
    non-geographic ``corridor_overrides`` measurement table.

    The sites are evaluated against the loaded *network* and the derived values
    fill every ``uncertainty`` key the user did not explicitly set in their
    simulation config (explicit keys always win). The effective section is
    written back into ``cfg`` and installed into the active runtime settings,
    so it must run BEFORE the simulation is constructed.

    Additionally (Stage 2), the corridor-resolved comm/nav QUALITY records are
    attached to the loaded network's Corridor objects as
    ``corridor.infrastructure_support`` — the environment model uses them as
    per-corridor base qualities, so a corridor outside a device's coverage is
    not boosted by sites elsewhere. Uncovered corridors are pinned to the
    no-coverage baseline computed from the USER's uncertainty config (before
    the network-wide derived aggregate is merged), mirroring
    ``CorridorEnvironmentModel``'s base-quality initialization. Measured
    ``corridor_overrides`` in the sites document take highest precedence.

    Shared by every session constructor (runner/ACI and batch) so the
    derivation and precedence rules cannot drift between entry points.
    Returns the effective uncertainty section, or ``None`` when the scenario
    configures no infrastructure layer or the sites derive no network-wide
    support (corridor attachments may still be applied in that case, e.g. a
    pure ``corridor_overrides`` document).
    """
    from loft.environment.infrastructure import (
        corridor_support_map,
        derive_infrastructure_support,
        derive_support_settings,
        load_infrastructure_sites,
        merge_derived_uncertainty,
    )
    from loft.environment.model import base_comm_quality_from_packet_loss

    input_cfg = cfg.get("input", {}) if isinstance(cfg, dict) else {}
    input_cfg = input_cfg if isinstance(input_cfg, dict) else {}
    infrastructure_file = str(input_cfg.get("infrastructure_file", "") or "").strip()
    if infrastructure_file:
        infrastructure_file = resolve_path(infrastructure_file, base_dir=config_base_dir)
    additional_cfg = additional_cfg if isinstance(additional_cfg, dict) else {}
    sites_document = load_infrastructure_sites(
        infrastructure_file,
        network,
        corridor_overrides=additional_cfg.get("corridor_overrides", {}),
    )
    if not sites_document["sites"] and not sites_document["corridor_overrides"]:
        # No CNS infrastructure input: behavior stays bit-identical to a run
        # without any infrastructure support derivation.
        return None
    support = derive_infrastructure_support(sites_document, network)

    # No-coverage baseline for the corridor-resolved quality channel: the
    # environment model's base qualities as the USER configured them (the
    # derived network-wide aggregate must not leak into corridors the devices
    # do not reach). base_comm_quality mirrors CorridorEnvironmentModel's
    # initialization from the configured packet loss; base_nav_quality is the
    # model's constant baseline.
    uncertainty_cfg = cfg.get("uncertainty", {}) if isinstance(cfg, dict) else {}
    uncertainty_cfg = uncertainty_cfg if isinstance(uncertainty_cfg, dict) else {}
    comm_cfg = uncertainty_cfg.get("comm", {})
    comm_cfg = comm_cfg if isinstance(comm_cfg, dict) else {}
    try:
        configured_packet_loss = float(comm_cfg.get("packet_loss_prob", 0.05))
    except (TypeError, ValueError):
        configured_packet_loss = 0.05
    # One shared definition with the environment model's own baseline.
    no_coverage_comm_quality = base_comm_quality_from_packet_loss(
        configured_packet_loss
    )
    no_coverage_nav_quality = 1.0

    corridor_support = corridor_support_map(
        support,
        sites_document,
        network,
        no_coverage_comm_quality=no_coverage_comm_quality,
        no_coverage_nav_quality=no_coverage_nav_quality,
    )
    for corridor_id, entry in corridor_support.items():
        corridor = network.corridors.get(corridor_id)
        if corridor is not None:
            corridor.infrastructure_support = entry

    derived = derive_support_settings(sites_document, network, support=support)
    if not derived:
        return None
    effective = merge_derived_uncertainty(
        uncertainty_cfg,
        derived,
        explicit_uncertainty_paths(config_file, base_dir=config_base_dir),
    )
    cfg["uncertainty"] = effective
    settings.apply_derived_uncertainty(effective)
    return effective


#: One tolerance for "the clock has reached the end time", shared with
#: :meth:`AirspaceSimulation.step` and the request-horizon checks.
END_TIME_TOLERANCE_S = 1e-9


class SimulationClosed(RuntimeError):
    """Raised when a UI-backed simulation session closes before completion."""


def resolve_time_window(cfg, *, time_step=None, total_duration=None, begin_time=None):
    """Resolve (step_s, begin_s, end_s) from config with explicit overrides.

    Shared by every session constructor (runner, batch, ACI) so the
    begin/end/duration precedence rules cannot drift between entry points.
    """
    step_s = float(time_step if time_step is not None else cfg["time"]["step"])
    begin_s = float(begin_time if begin_time is not None else cfg["time"].get("begin", 0.0) or 0.0)
    if total_duration is not None:
        end_s = begin_s + float(total_duration)
    else:
        raw_end = cfg["time"].get("end", "")
        end_s = (
            float(raw_end)
            if raw_end not in {"", None}
            else begin_s + float(cfg["time"]["total_duration"])
        )
    if not math.isfinite(step_s) or step_s <= 0.0:
        raise ValueError("Simulation time step must be a finite number greater than zero.")
    if not math.isfinite(begin_s) or not math.isfinite(end_s):
        raise ValueError("Simulation begin and end times must be finite numbers.")
    if end_s <= begin_s:
        raise ValueError(
            f"Simulation end time {end_s:g}s must be greater than begin time {begin_s:g}s."
        )
    return step_s, begin_s, end_s


@dataclass
class SimulationSession:
    """A configured simulator instance independent of ACI or CLI ownership."""

    config_path: str | None
    config: dict
    network: Any
    buildings: Any
    map_bounds: Any
    sim: Any
    time_step: float
    total_duration: float
    begin_time: float = 0.0
    visualization_backend: str = "none"
    app: Any = None
    visualizer: Any = None
    web_runtime: Any = None

    @property
    def time(self) -> float:
        """Current simulation time in seconds."""
        return float(self.sim.time)

    def step(self, step: float | None = None) -> None:
        """Advance the simulation by one configured or explicit time step."""
        dt = self.time_step if step is None else float(step)
        if not math.isfinite(dt) or dt <= 0.0:
            raise ValueError("Simulation step must be a finite number greater than zero.")
        remaining = float(self.total_duration) - float(self.sim.time)
        if remaining <= END_TIME_TOLERANCE_S:
            # The accumulated clock (``time += dt``) falls short of the end by
            # a few 1e-12 s after N configured steps. Snap instead of running a
            # whole policy/ledger/vehicle cycle with dt ~ 1e-11 s, and avoid a
            # floating-point livelock in callers using
            # ``while session.time < session.total_duration``.
            self.sim.time = float(self.total_duration)
            return
        # The configured end time is a hard run boundary.  A final partial
        # step is preferable to silently running the physics and demand model
        # beyond the declared horizon.
        dt = min(dt, remaining)
        if self.visualizer is None:
            self.sim.step(dt)
            if self.web_runtime is not None:
                # Session-owned web viewer: publish the fresh frame. The
                # caller (e.g. an ACI script) owns pacing, so browser-side
                # pause/speed controls are display-only in this mode.
                self.web_runtime.server.publish(self.sim)
            return

        while True:
            if self.visualizer is None or getattr(self.visualizer, "_aci_closed", False):
                raise SimulationClosed("Simulation GUI was closed.")

            step_started = time.monotonic()
            self.app.processEvents()
            if self.visualizer.advance_exact_step(dt):
                playback_rate = max(float(getattr(self.visualizer, "playback_rate", 1.0)), 1e-9)
                target_wall_dt = dt / playback_rate
                remaining = target_wall_dt - (time.monotonic() - step_started)
                if remaining > 0.0:
                    time.sleep(remaining)
                return

            if self.sim.time >= self.total_duration:
                return

            time.sleep(0.005)

    def saturation_report(self) -> list[dict]:
        """Every silently clamped quantity observed so far, by channel.

        The clamp/saturation channel (:mod:`loft.safety.saturation`) is owned
        by the contingency layer and is purely observational: it records that
        a floor, ceiling, fallback, overflow bin or integer quantization
        altered a configured value, and never alters one itself.
        """
        return saturation_registry().records()

    def close(self) -> None:
        """Flush outputs and close any visualization resources."""
        if self.sim is not None:
            self.sim.close()
        lines = saturation_registry().summary_lines()
        if lines:
            print(
                f"Saturation report (informational): {len(lines)} "
                "quantity/quantities were clamped to a model limit in this run."
            )
            for line in lines:
                print(f"  {line}")
        if self.web_runtime is not None:
            self.web_runtime.stop()
        if self.visualizer is not None:
            self.visualizer.close()
        if self.app is not None:
            self.app.processEvents()


def start_simulation_session(
    *,
    config_file: str | None = None,
    network_file: str | None = None,
    demand_file: str | None = None,
    visualization_backend: str | None = None,
    gui: bool | None = None,
    time_step: float | None = None,
    total_duration: float | None = None,
    begin_time: float | None = None,
    arrival_rate_per_sec: float | None = None,
    demand_rate_per_hour: float | None = None,
    random_seed: int | None = None,
) -> SimulationSession:
    """Create a configured simulation session without giving ACI loop ownership."""
    cfg = load_simulation_config(config_file)
    config_base_dir = config_dir_for_path(config_file)
    settings.activate_simulation_config(config_file)

    # Deferred imports keep the session bootstrap light. Production modules
    # read settings through the live module, so repeated in-process sessions
    # receive the newly activated configuration as well.
    from loft.config.operation_strategy import apply_operation_strategy
    from loft.core.network import AirspaceNetwork
    from loft.runtime.simulation import AirspaceSimulation

    # The clamp/saturation channel is process-wide, so a new session starts
    # from a clean slate rather than inheriting the previous run's records.
    reset_saturation()

    if visualization_backend is None:
        if gui is None:
            gui = bool(cfg["runtime"]["gui"])
        visualization_backend = "web" if gui else "none"
    visualization_backend = str(visualization_backend).strip().lower()
    if visualization_backend not in {"none", "vispy", "web"}:
        raise ValueError(f"Unsupported session visualization backend: {visualization_backend}")

    resolved_network_file = resolve_path(
        network_file or cfg["input"]["network_file"],
        base_dir=config_base_dir,
    )
    resolved_demand_file = resolve_path(
        demand_file or cfg["input"].get("demand_file"),
        base_dir=config_base_dir,
    )
    step_s, begin_s, duration_s = resolve_time_window(
        cfg,
        time_step=time_step,
        total_duration=total_duration,
        begin_time=begin_time,
    )
    randomize_seed = bool(cfg["runtime"].get("randomize_seed", False)) and random_seed is None
    seed = int(time.time_ns() % (2**32 - 1)) if randomize_seed else int(
        random_seed if random_seed is not None else cfg["runtime"]["random_seed"]
    )

    # One seed, one registry, independent streams per subsystem. This replaced
    # ``np.random.seed(seed); random.seed(seed)``, which gave the whole process
    # two shared streams and so made every subsystem's numbers depend on how
    # many draws every other subsystem happened to take first. See
    # loft.core.rng.
    random_streams = seed_random_streams(seed)

    background_osm_file = cfg["input"].get("background_osm_file", "")
    resolved_background_file = (
        resolve_path(background_osm_file, base_dir=config_base_dir)
        if background_osm_file
        else None
    )
    infrastructure_osm_file = cfg["input"].get("infrastructure_file", "")
    resolved_infrastructure_file = (
        resolve_path(infrastructure_osm_file, base_dir=config_base_dir)
        if infrastructure_osm_file
        else None
    )
    network, buildings, map_bounds = AirspaceNetwork.load_osm(
        resolved_network_file,
        context_osm_file=resolved_background_file,
    )
    additional_file = cfg["input"].get("additional_file", "")
    additional_cfg = (
        load_additional_config(additional_file, base_dir=config_base_dir)
        if additional_file
        else {}
    )
    if additional_file:
        network.apply_additional_config(additional_cfg)

    apply_infrastructure_support(
        cfg,
        network,
        additional_cfg,
        config_file=config_file,
        config_base_dir=config_base_dir,
    )

    strategic_cfg, tactical_cfg, contingency_cfg = apply_operation_strategy(
        cfg,
        network,
        config_base_dir=config_base_dir,
    )

    sim = AirspaceSimulation(
        network,
        demand_rate_per_hour=demand_rate_per_hour,
        arrival_rate_per_sec=arrival_rate_per_sec,
        demand_file=resolved_demand_file,
        output_cfg=resolve_output_cfg(cfg.get("output", {}), base_dir=config_base_dir),
        strategic_planning_cfg=strategic_cfg,
        tactical_cfg=tactical_cfg,
        contingency_cfg=contingency_cfg,
        uncertainty_cfg=cfg.get("uncertainty", {}),
        total_duration_s=duration_s,
        begin_time_s=begin_s,
        random_streams=random_streams,
    )

    _record_session_configuration(
        sim,
        step_s=step_s,
        begin_s=begin_s,
        end_s=duration_s,
        seed=seed,
        visualization_backend=visualization_backend,
        network_file=resolved_network_file if network_file else None,
        demand_file=resolved_demand_file if demand_file else None,
        overrides={
            "time_step": time_step,
            "begin_time": begin_time,
            "total_duration": total_duration,
            "random_seed": random_seed,
            "network_file": network_file,
            "demand_file": demand_file,
            "arrival_rate_per_sec": arrival_rate_per_sec,
            "demand_rate_per_hour": demand_rate_per_hour,
        },
    )

    app = None
    visualizer = None
    web_runtime = None
    if visualization_backend == "web":
        from loft.telemetry.fetch import resolve_web_ui_dir
        from loft.telemetry.webui import WebUIRuntime

        web_runtime = WebUIRuntime(
            ui_dir=resolve_web_ui_dir(),
            network=network,
            background_osm_file=resolved_background_file,
            infrastructure_osm_file=resolved_infrastructure_file,
            host="127.0.0.1",
            port=8888,
            ws_path="/ws",
            open_browser=True,
        )
        web_runtime.start()
        web_runtime.server.publish(sim)
    elif visualization_backend == "vispy":
        try:
            from PyQt5 import QtWidgets
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "The VisPy desktop viewer requires the optional GUI "
                "dependencies. Install them with: pip install loft-sim[viz] "
                "(or use the default web viewer / --nogui instead)."
            ) from exc
        from loft.ui.visualization import SimVisualizer

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        visualizer = SimVisualizer(
            network=network,
            buildings=buildings,
            map_bounds=map_bounds,
            sim=sim,
            total_duration=duration_s,
            time_step=step_s,
            auto_start_timer=False,
        )
        visualizer.show()
        visualizer.raise_()
        visualizer.activateWindow()
        visualizer.canvas.native.show()
        app.processEvents()
        app.processEvents()

    return SimulationSession(
        config_path=config_file,
        config=cfg,
        network=network,
        buildings=buildings,
        map_bounds=map_bounds,
        sim=sim,
        time_step=step_s,
        total_duration=duration_s,
        begin_time=begin_s,
        visualization_backend=visualization_backend,
        app=app,
        visualizer=visualizer,
        web_runtime=web_runtime,
    )


def _record_session_configuration(
    sim,
    *,
    step_s,
    begin_s,
    end_s,
    seed,
    visualization_backend,
    network_file=None,
    demand_file=None,
    overrides=None,
) -> None:
    """Write the session's effective values into the resolved configuration.

    ``AirspaceSimulation`` builds ``resolved_configuration`` from the
    configuration file, but a session constructor may override the step, the
    time window, the seed and the input files. Without this, a controller
    reading ``getResolvedConfiguration()`` saw the file's 0.2 s step while
    ``getDeltaT()`` reported the 0.5 s it was actually running.
    """
    resolved = getattr(sim, "resolved_configuration", None)
    if not isinstance(resolved, dict):
        return
    time_cfg = resolved.setdefault("time", {})
    time_cfg["step"] = float(step_s)
    time_cfg["begin"] = float(begin_s)
    time_cfg["end"] = float(end_s)
    time_cfg["total_duration"] = float(end_s) - float(begin_s)
    runtime_cfg = resolved.setdefault("runtime", {})
    runtime_cfg["random_seed"] = int(seed)
    runtime_cfg["gui"] = str(visualization_backend) != "none"
    input_cfg = resolved.setdefault("input", {})
    if network_file:
        input_cfg["network_file"] = str(network_file)
    if demand_file:
        input_cfg["demand_file"] = str(demand_file)
    applied = {
        key: value
        for key, value in (overrides or {}).items()
        if value is not None
    }
    # Keyword overrides given to the session constructor (aci.start(...)),
    # recorded as given; their effect is already folded into the sections
    # above. An empty mapping means the file's values were used unchanged.
    resolved["session_overrides"] = applied


class SimulationProgressReporter:
    """Print compact progress updates for headless CLI runs.

    A line is due when either the simulation-time interval or the step
    interval has elapsed. The clock accumulates ``time += dt``, so the two
    triggers can come due on adjacent steps (step 1000 lands at
    199.99999... s, the 200 s time mark one step later); a line whose
    rendered percentage equals the previous one is therefore not printed
    again.
    """

    #: Slack for the time trigger, in seconds: absorbs the floating-point
    #: shortfall of an accumulated clock against an exact interval mark.
    _TIME_TOLERANCE_S = 1e-6

    def __init__(self, *, total_duration: float, interval_s: float, interval_steps: int, begin_time: float = 0.0):
        self.begin_time = max(0.0, float(begin_time))
        self.total_duration = max(self.begin_time, float(total_duration))
        self.interval_s = max(0.0, float(interval_s))
        self.interval_steps = max(0, int(interval_steps))
        self.bar_width = 36
        self.step_count = 0
        self._next_time = (
            self.begin_time + self.interval_s if self.interval_s > 0.0 else None
        )
        self._next_step = self.interval_steps if self.interval_steps > 0 else None
        self._last_line: str | None = None

    def start(self, *, current_time: float, delta_t: float) -> None:
        """Print the initial progress line."""
        current_time = float(current_time)
        if self.interval_s > 0.0:
            self._next_time = current_time + self.interval_s
        self._print("Progress", current_time)

    def step(self, current_time: float) -> None:
        """Print progress when the configured interval has elapsed."""
        self.step_count += 1
        current_time = float(current_time)
        reached = current_time + self._TIME_TOLERANCE_S
        due_by_time = self._next_time is not None and reached >= self._next_time
        due_by_step = self._next_step is not None and self.step_count >= self._next_step
        if not (due_by_time or due_by_step):
            return

        self._print("Progress", current_time)
        if self._next_time is not None:
            while reached >= self._next_time:
                self._next_time += self.interval_s
        if self._next_step is not None:
            while self.step_count >= self._next_step:
                self._next_step += self.interval_steps

    def finish(self, *, current_time: float, completed: bool) -> None:
        """Print the final completion or stopped line."""
        label = "Complete" if completed else "Stopped"
        self._print(label, float(current_time), force=True)

    def _line(self, label: str, current_time: float) -> str:
        span = max(0.0, self.total_duration - self.begin_time)
        pct = 100.0 if span <= 0.0 else min(100.0, 100.0 * (current_time - self.begin_time) / span)
        pct = max(0.0, pct)
        filled = min(self.bar_width, max(0, round(self.bar_width * pct / 100.0)))
        bar = "#" * filled + "-" * (self.bar_width - filled)
        return f"{label}: [{bar}] {pct:5.1f}%"

    def _print(self, label: str, current_time: float, *, force: bool = False) -> None:
        line = self._line(label, current_time)
        if not force and line == self._last_line:
            return
        self._last_line = line
        print(line, flush=True)
