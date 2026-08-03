"""
Simulation output writers.

Each writer is activated only when its output path is non-empty in the
simulation configuration file. Writers keep the target XML document
well-formed after each write so partial output remains readable even if the
process exits without a clean shutdown.

Output types
------------
SummaryWriter
    One XML element per output interval. Simulation-wide aggregate statistics
    analogous to SUMO's --summary output.

FCDWriter
    One XML element per active vehicle per output interval. Full kinematic and
    energy snapshot analogous to SUMO's --fcd-output (Floating Car Data).

TripInfoWriter
    One XML element per vehicle written the moment the vehicle completes its
    mission. Analogous to SUMO's --tripinfo-output.

CorridorOutputWriter
    One XML element per corridor per output interval. Snapshot of traffic
    density, mean speed, and power demand on each corridor segment, analogous
    to SUMO's --edgedata-output.
"""

import os
import math
from xml.sax.saxutils import quoteattr

from loft.config import settings
from loft.core.infrastructure import NodeType
from loft.safety.saturation import KIND_OVERFLOW, report_saturation


def _ensure_dir(path: str) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)


class _XMLStreamWriter:
    """Append child elements while keeping the XML file valid after each write."""

    def __init__(self, path: str, root_tag: str) -> None:
        self._root_tag = root_tag
        _ensure_dir(path)
        # Binary mode: seek offsets are byte-based, so all bookkeeping below
        # must count encoded bytes (character counts diverge once any
        # attribute value contains non-ASCII text).
        self._fh = open(path, "w+b")
        header = f'<?xml version="1.0" encoding="utf-8"?>\n<{root_tag}>\n</{root_tag}>\n'.encode("utf-8")
        self._fh.write(header)
        self._insert_pos = len(header) - len(f"</{root_tag}>\n".encode("utf-8"))
        self._fh.flush()

    def _format_element(self, tag: str, attrs: dict) -> str:
        attr_text = "".join(
            f" {key}={quoteattr(str(value))}"
            for key, value in attrs.items()
        )
        return f"  <{tag}{attr_text} />\n"

    def write_element(self, tag: str, attrs: dict) -> None:
        self.write_elements(tag, [attrs])

    def write_elements(self, tag: str, rows: list[dict]) -> None:
        if not rows:
            return
        element_bytes = "".join(
            self._format_element(tag, attrs) for attrs in rows
        ).encode("utf-8")
        closing_bytes = f"</{self._root_tag}>\n".encode("utf-8")
        self._fh.seek(self._insert_pos)
        self._fh.write(element_bytes)
        self._fh.write(closing_bytes)
        self._fh.truncate()
        self._insert_pos += len(element_bytes)
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


class SummaryWriter:
    """Simulation-wide aggregate statistics at a configurable time interval.

    XML element attributes
    ----------------------
    time                  : simulation time at the end of the interval [s]
    loaded                : cumulative number of vehicles spawned
    running               : number of active vehicles this step
    waiting               : vehicles in explicit tactical hold / queue state
    arrived               : cumulative number of completed vehicles
    mean_speed            : mean ground speed over active vehicles [m/s]
    mean_soc              : mean battery state-of-charge over active vehicles [0-1]
    total_power           : total instantaneous power draw across all active vehicles [W]
    total_energy_consumed : total energy consumed by all active vehicles since spawn [J]
    """

    def __init__(self, path: str, interval_s: float = 60.0) -> None:
        self._interval = max(float(interval_s), 1e-6)
        self._next_write = 0.0
        self._xml = _XMLStreamWriter(path, "summary_output")

    def step(self, sim) -> None:
        if sim.time < self._next_write - 1e-9:
            return
        drones = sim.drones
        n = len(drones)
        waiting = sum(
            1 for d in drones
            if d.is_tactical_hold
        )
        mean_speed = (
            sum(
                getattr(d.dynamics.true_state, "along_path_speed", d.dynamics.true_state.groundspeed)
                for d in drones
            ) / n if n else 0.0
        )
        mean_soc = sum(d.soc for d in drones) / n if n else 0.0
        total_power = sum(d.current_power for d in drones)
        total_energy = sum(d.energy_consumed for d in drones)
        attrs = {
            "time": round(sim.time, 3),
            "strategy_id": str(getattr(sim, "strategy_id", "") or ""),
            "loaded": sim.drone_counter,
            "running": n,
            "waiting": waiting,
            "arrived": sim.completed_count,
            "mean_speed": round(mean_speed, 4),
            "mean_soc": round(mean_soc, 4),
            "total_power": round(total_power, 2),
            "total_energy_consumed": round(total_energy, 2),
        }
        controller = getattr(sim, "capacity_departure_controller", None)
        if controller is not None:
            metrics = controller.get_metrics()
            attrs.update({
                "capacity_meter_pending": metrics["capacity_meter_pending"],
                "capacity_meter_released": metrics["capacity_meter_released"],
                "capacity_meter_expired": metrics["capacity_meter_expired"],
                "capacity_meter_mean_ground_delay": metrics["capacity_meter_mean_ground_delay"],
                "capacity_meter_max_ground_delay": metrics["capacity_meter_max_ground_delay"],
            })
        self._xml.write_element("step", attrs)
        self._next_write += self._interval

    def close(self) -> None:
        self._xml.close()


class FCDWriter:
    """Per-vehicle floating car data snapshot at a configurable time interval.

    XML element attributes
    ----------------------
    time            : simulation time [s]
    id              : vehicle identifier
    vehicle_type    : vehicle profile name
    x, y, z         : true Cartesian position in the map frame [m]
    speed           : scalar ground speed [m/s]
    heading         : heading/yaw angle [rad]
    roll            : roll angle [rad]
    pitch           : pitch angle [rad]
    yaw             : yaw angle [rad]
    roll_rate       : body roll rate [rad/s]
    pitch_rate      : body pitch rate [rad/s]
    yaw_rate        : body yaw rate [rad/s]
    airspeed        : horizontal air-relative speed [m/s]
    vertical_speed  : vertical air-relative speed [m/s]
    dist_on_path    : along-corridor progress [m]
    accel           : realized acceleration magnitude [m/s^2]
    energy          : remaining battery energy [J]
    soc             : battery state of charge [0-1]
    power           : instantaneous power draw [W]
    flight_mode     : active flight mode label
    corridor_id     : current corridor identifier
    state           : state (TAKEOFF / CRUISE / LANDING, or WAITING during a tactical hold)
    """

    def __init__(self, path: str, interval_s: float = 1.0) -> None:
        self._interval = max(float(interval_s), 1e-6)
        self._next_write = 0.0
        self._xml = _XMLStreamWriter(path, "fcd_output")

    def step(self, sim) -> None:
        if sim.time < self._next_write - 1e-9:
            return
        t = round(sim.time, 3)
        rows = []
        for d in sim.drones:
            s = d.dynamics.true_state
            rows.append({
                "time": t,
                "id": d.drone_id,
                "vehicle_type": getattr(d, "vehicle_type", ""),
                "route_id": getattr(d, "route_id", ""),
                "route_key": getattr(d, "route_key", ""),
                "x": round(s.x, 3),
                "y": round(s.y, 3),
                "z": round(s.z, 3),
                "speed": round(s.speed, 4),
                "heading": round(s.heading, 5),
                "roll": round(s.roll, 5),
                "pitch": round(s.pitch, 5),
                "yaw": round(s.yaw, 5),
                "roll_rate": round(s.roll_rate, 5),
                "pitch_rate": round(s.pitch_rate, 5),
                "yaw_rate": round(s.yaw_rate, 5),
                "airspeed": round(s.airspeed, 4),
                "vertical_speed": round(s.vertical_speed_air, 4),
                "dist_on_path": round(s.dist_on_path, 3),
                "accel": round(s.accel, 5),
                "energy": round(s.energy_j, 2),
                "soc": round(d.soc, 5),
                "power": round(d.current_power, 2),
                "flight_mode": s.flight_mode,
                "corridor_id": s.corridor_id,
                "state": d.state,
            })
        self._xml.write_elements("vehicle", rows)
        self._next_write += self._interval

    def close(self) -> None:
        self._xml.close()


class TripInfoWriter:
    """Per-vehicle mission summary written when the vehicle completes its route.

    XML element attributes
    ----------------------
    id              : vehicle identifier
    vehicle_type    : vehicle profile name
    origin          : origin vertiport node ID
    destination     : destination vertiport node ID
    depart          : time the vehicle began flying (left IDLE) [s]
    arrive          : time the vehicle completed its route [s]
    duration        : total airborne duration (arrive - depart) [s]
    route_length    : total route length (sum of corridor lengths) [m]
    mean_speed      : route_length / duration [m/s]
    waiting_time    : cumulative time spent in explicit tactical hold / queue state [s]
    node_hold_count : number of distinct intersection hold events
    energy_consumed : total energy consumed from battery [J]
    soc_final       : battery state of charge at arrival [0-1]
    """

    def __init__(self, path: str) -> None:
        self._xml = _XMLStreamWriter(path, "tripinfo_output")

    def record(self, drone) -> None:
        depart = drone.depart_time or 0.0
        arrive = drone.arrive_time or 0.0
        duration = max(0.0, arrive - depart)
        dist = drone.route_length_m
        mean_speed = dist / duration if duration > 1e-9 else 0.0
        self._xml.write_element("tripinfo", {
            "id": drone.drone_id,
            "vehicle_type": getattr(drone, "vehicle_type", ""),
            "priority_class": getattr(drone, "priority_class", ""),
            "service_class": getattr(drone, "service_class", ""),
            "request_id": getattr(drone, "request_id", ""),
            "route_id": getattr(drone, "route_id", ""),
            "route_key": getattr(drone, "route_key", ""),
            "origin": drone.start_node.node_id,
            "destination": drone.end_node.node_id,
            "depart": round(depart, 3),
            "arrive": round(arrive, 3),
            "duration": round(duration, 3),
            "unimpeded": round(getattr(drone, "unimpeded_duration_s", 0.0), 3),
            "airborne_delay": round(
                max(0.0, duration - getattr(drone, "unimpeded_duration_s", 0.0)), 3
            ),
            "route_length": round(dist, 2),
            "mean_speed": round(mean_speed, 4),
            "waiting_time": round(drone.total_waiting_time_s, 3),
            "node_hold_count": drone.node_hold_count,
            "energy_consumed": round(drone.energy_consumed, 2),
            "soc_final": round(drone.soc, 5),
        })

    def close(self) -> None:
        self._xml.close()


class CorridorOutputWriter:
    """Per-corridor traffic statistics snapshot at a configurable time interval.

    Metrics are computed from the set of vehicles currently occupying each
    corridor at the moment of writing (instantaneous snapshot).

    XML element attributes
    ----------------------
    time            : simulation time [s]
    corridor_id     : corridor identifier
    from_node       : upstream node ID
    to_node         : downstream node ID
    length          : corridor geometric length [m]
    altitude        : corridor altitude [m]
    vehicle_count   : number of vehicles currently in the corridor
    density_per_km  : vehicle density (vehicle_count / length_km) [veh/km]
    mean_speed      : mean ground speed of vehicles in the corridor [m/s]
    mean_power      : mean instantaneous power draw of vehicles in the corridor [W]
    """

    def __init__(self, path: str, interval_s: float = 60.0, network=None) -> None:
        self._interval = max(float(interval_s), 1e-6)
        self._next_write = 0.0
        self._network = network
        self._xml = _XMLStreamWriter(path, "corridor_output")

    def step(self, sim) -> None:
        if sim.time < self._next_write - 1e-9:
            return
        t = round(sim.time, 3)
        network = self._network or sim.network
        rows = []
        for cid, corridor in network.corridors.items():
            active = list(corridor.active_drones)
            n = len(active)
            mean_speed = (
                sum(
                    getattr(d.dynamics.true_state, "along_path_speed", d.dynamics.true_state.groundspeed)
                    for d in active
                ) / n if n else 0.0
            )
            mean_power = sum(d.current_power for d in active) / n if n else 0.0
            length_km = corridor.length / 1000.0
            density = n / length_km if length_km > 1e-9 else 0.0
            rows.append({
                "time": t,
                "corridor_id": cid,
                "from_node": corridor.start_node.node_id,
                "to_node": corridor.end_node.node_id,
                "length": round(corridor.length, 2),
                "altitude": round(getattr(corridor, "altitude", 0.0), 2),
                "vehicle_count": n,
                "density_per_km": round(density, 4),
                "mean_speed": round(mean_speed, 4),
                "mean_power": round(mean_power, 2),
            })
        self._xml.write_elements("corridor", rows)
        self._next_write += self._interval

    def close(self) -> None:
        self._xml.close()


class ElementOutputWriter:
    """Monitored element-state history at a configurable time interval.

    Writes the network operation layer's monitored states s_e(t): per-corridor
    occupancy and reported speed, per controlled-node queue length and
    occupancy, per-vertiport pad usage, and closure status — the element-side
    history complementing the vehicle-side FCD/tripinfo outputs.

    XML rows
    --------
    <corridor .../> : corridor_id, occupancy, reported_count,
                      mean_reported_speed, density_per_km, closed, closure_reason
    <node .../>     : node_id, queue_length, occupied or pad usage, closed, closure_reason
    """

    def __init__(self, path: str, interval_s: float = 60.0) -> None:
        self._interval = max(float(interval_s), 1e-6)
        self._next_write = 0.0
        self._xml = _XMLStreamWriter(path, "element_output")

    def step(self, sim) -> None:
        if sim.time < self._next_write - 1e-9:
            return
        states = sim.netops.element_states
        t = round(sim.time, 3)

        corridor_rows = []
        for corridor_id, record in states["corridors"].items():
            corridor_rows.append({
                "time": t,
                "corridor_id": corridor_id,
                "occupancy": record.get("occupancy", 0),
                "reported_count": record.get("reported_count", 0),
                "mean_reported_speed": (
                    ""
                    if record.get("mean_reported_speed") is None
                    else round(float(record["mean_reported_speed"]), 4)
                ),
                "density_per_km": round(float(record.get("density_per_km", 0.0)), 4),
                "entry_flow_per_hour": round(float(record.get("entry_flow_per_hour", 0.0)), 4),
                "exit_flow_per_hour": round(float(record.get("exit_flow_per_hour", 0.0)), 4),
                "closed": str(bool(record.get("closed", False))).lower(),
                "closure_reason": record.get("closure_reason", ""),
            })
        self._xml.write_elements("corridor", corridor_rows)

        node_rows = []
        for node_id, record in states["nodes"].items():
            row = {
                "time": t,
                "node_id": node_id,
                "queue_length": record.get("queue_length", 0),
                "closed": str(bool(record.get("closed", False))).lower(),
                "closure_reason": record.get("closure_reason", ""),
            }
            if "pad_count" in record:
                row["slots_in_use"] = record.get("slots_in_use", 0)
                row["pad_count"] = record.get("pad_count", 0)
            else:
                row["occupied"] = str(bool(record.get("occupied", False))).lower()
            node_rows.append(row)
        self._xml.write_elements("node", node_rows)
        self._next_write += self._interval

    def close(self) -> None:
        self._xml.close()


class _BinnedSamples:
    """Bounded-memory sample accumulator with percentile readout.

    Fixed-width bins covering ``[0, ceiling)`` plus an underflow bin (values
    below 0) and an overflow bin (values at or above ``ceiling``); exact
    min/max are tracked separately so tail extremes are never lost to binning.

    **Saturation is reported, never fabricated.** A percentile that resolves
    inside the binned range is returned as that bin's upper edge, as before.
    A percentile that resolves in the overflow bin is known only to be
    ``>= ceiling`` -- the exact value was discarded when the sample was
    binned. Returning the overflow bin's nominal upper edge (the historical
    behaviour: ``(bins + 1) * width``, e.g. exactly ``1001.0`` m for gaps,
    ``120.25`` s for TTC, ``20.05`` for DRR) produced a constant that is
    indistinguishable from a real measurement. Such a percentile now returns
    ``math.inf`` (underflow returns ``-math.inf``): a value that is not a
    plausible measurement in any of these units, that orders correctly
    against real samples, and that propagates visibly through arithmetic
    instead of masquerading as a plausible number. Use :attr:`ceiling` and
    the exact :attr:`min` / :attr:`max` to describe the bound. Writers turn
    it into an explicit ``saturated_above_<ceiling>`` token; see
    :func:`_percentile_attribute`.
    """

    def __init__(self, bin_width: float, max_value: float) -> None:
        self._width = float(bin_width)
        self._bins = int(max_value / bin_width)
        self._counts = [0] * self._bins
        self._underflow = 0
        self._overflow = 0
        # Top of the binned range: samples at or above it land in the
        # overflow bin and keep only their contribution to ``max``.
        self.ceiling = self._bins * self._width
        self.total = 0
        self.min = math.inf
        self.max = -math.inf

    def add(self, value: float) -> None:
        self.total += 1
        if value < self.min:
            self.min = value
        if value > self.max:
            self.max = value
        index = int(value / self._width)
        if index < 0:
            self._underflow += 1
        elif index >= self._bins:
            self._overflow += 1
        else:
            self._counts[index] += 1

    def count_below(self, value: float) -> int:
        """Number of samples strictly below *value* (bin-resolution exact).

        A threshold at or above :attr:`ceiling` includes the overflow bin --
        every overflow sample is genuinely below such a threshold only when
        the threshold exceeds :attr:`max`, so the honest answer for a
        threshold inside the overflow range is unavailable and the caller is
        told so rather than silently handed an undercount.
        """
        index = int(value / self._width)
        if index >= self._bins:
            if value > self.max:
                # Every sample, overflow included, is strictly below *value*.
                return self.total
            # The threshold lands inside the overflow bin, whose members were
            # not resolved.  The historical answer silently dropped the whole
            # overflow bin (returning 0 where the truth was ``total``).
            raise ValueError(
                f"count_below({value!r}) falls inside the overflow bin "
                f"[{self.ceiling}, {self.max}]: those samples were not "
                "resolved, so no exact count exists. Widen the accumulator."
            )
        return self._underflow + sum(self._counts[: max(0, index)])

    def percentile(self, fraction: float):
        """Value below which *fraction* of samples fall (bin upper edge).

        Returns ``None`` when there are no samples, ``-math.inf`` when the
        percentile resolves in the underflow bin and ``math.inf`` when it
        resolves in the overflow bin (see the class docstring).
        """
        if self.total == 0:
            return None
        target = fraction * self.total
        running = self._underflow
        if running >= target:
            return -math.inf
        for index, count in enumerate(self._counts):
            running += count
            if running >= target:
                return (index + 1) * self._width
        return math.inf


# Risk-precursor constants: soft reference separation and comfortable
# deceleration for the required-deceleration ratio (DRR) and time-to-conflict
# (TTC) precursors, computed over consecutive same-corridor cruise pairs on
# ALL corridors (the per-episode violation counters keep their original
# priority-corridor scope).
RISK_D_REF_M = 10.0
RISK_A_COMFORT_MPS2 = 3.0
# Below this 3-D along-path speed a consecutive pair is airborne-queue stacking
# (waiting for a pad/node slot), not an en-route proximity event: it is
# reported as queue exposure, never as separation loss. Cruise speeds in the
# default network are 10-15+ m/s; observed queue crawl is 1.5-4 m/s.
QUEUE_SPEED_MPS = 5.0


class SafetyMetricsWriter:
    """Scenario-level safety and queueing metrics written at simulation close.

    The writer is stepped every simulation tick so it can count event episodes
    rather than only reporting periodic snapshots.
    """

    def __init__(self, path: str, separation_threshold=None) -> None:
        self._xml = _XMLStreamWriter(path, "safety_metrics_output")
        self._separation_threshold_m = (
            float(separation_threshold)
            if separation_threshold not in {"", None}
            else float(settings.active.separation.safe_headway)
        )
        self._gap_samples = _BinnedSamples(1.0, 1000.0)
        # Queue-filtered metrics above remain the primary safety definition.
        # The all-pair accumulators below are a sensitivity view with the
        # speed-based queue exclusion disabled; their other scopes are kept
        # identical to the corresponding primary metrics.
        self._all_pair_gap_samples = _BinnedSamples(1.0, 1000.0)
        self._queue_pair_samples = 0
        self._queue_pair_seconds = 0.0
        # Pairs with BOTH members inside a derived vertiport terminal zone.
        # Pads share one modeled coordinate, so along-track gaps there are a
        # simplification artifact: separation inside the terminal region is
        # governed by pad concurrency (<= pad_count), never by distance.
        # These pairs are excluded from every gap/precursor statistic and
        # reported separately for transparency.
        self._terminal_zone_pair_samples = 0
        self._terminal_zone_pair_seconds = 0.0
        # Correct safety guardrail for the pad-shared region: concurrent
        # holders of one vertiport resource must never exceed pad_count.
        self._pad_overcapacity_seconds = 0.0
        self._max_pad_concurrency_excess = 0
        self._cruise_flight_seconds = 0.0
        self._drr_samples = _BinnedSamples(0.05, 20.0)
        self._ttc_samples = _BinnedSamples(0.25, 120.0)
        self._all_pair_drr_samples = _BinnedSamples(0.05, 20.0)
        self._all_pair_ttc_samples = _BinnedSamples(0.25, 120.0)
        self._min_observed_separation_m = math.inf
        self._all_pair_min_observed_separation_m = math.inf
        self._active_separation_violations: set[tuple[str, str]] = set()
        self._separation_violation_count = 0
        self._active_all_pair_separation_violations: set[tuple[str, str]] = set()
        self._all_pair_separation_violation_count = 0
        self._active_node_conflicts: set[str] = set()
        self._controlled_node_conflict_count = 0
        self._max_queue_length = 0
        self._rejected_request_count = 0
        self._active_holds: dict[str, float] = {}
        self._airborne_holding_events = 0
        self._max_holding_duration_s = 0.0
        self._active_geofence_violations: set[tuple[str, str]] = set()
        self._geofence_violation_count = 0
        self._max_geofence_deviation_m = 0.0
        self._max_geofence_excess_m = 0.0
        self._last_time_s = 0.0
        self._vertiport_nodes = None
        self._controlled_nodes = None

    def _ensure_node_cache(self, sim) -> None:
        if self._vertiport_nodes is not None and self._controlled_nodes is not None:
            return
        nodes = list(sim.network.nodes.values())
        self._vertiport_nodes = [
            node for node in nodes
            if getattr(node, "node_type", None) == NodeType.VERTIPORT
        ]
        self._controlled_nodes = [
            node for node in nodes
            if getattr(node, "node_type", None) != NodeType.VERTIPORT
            and node.requires_access_control()
        ]
        # Corridors incident to each controlled node: only their traffic can
        # be inside the node's control region, so the conflict scan checks
        # those vehicles instead of the whole fleet.
        self._node_incident_corridor_ids = {}
        for corridor in sim.network.corridors.values():
            for node in (corridor.start_node, corridor.end_node):
                self._node_incident_corridor_ids.setdefault(node.node_id, set()).add(
                    corridor.corridor_id
                )
        # Derived terminal-zone intervals per corridor, for the pad-shared
        # measurement-scope exclusion in the pair sampler.
        self._terminal_zone_bounds = {}
        for corridor in sim.network.corridors.values():
            bounds = [
                (float(zone.start_dist), float(zone.end_dist))
                for zone in (getattr(corridor, "terminal_zones", ()) or ())
            ]
            if bounds:
                self._terminal_zone_bounds[corridor.corridor_id] = bounds

    def _in_terminal_zone(self, corridor_id: str, dist: float) -> bool:
        return any(
            start - 1e-6 <= dist <= end + 1e-6
            for start, end in self._terminal_zone_bounds.get(corridor_id, ())
        )

    def step(self, sim) -> None:
        current_time_s = float(sim.time)
        sample_duration_s = max(0.0, current_time_s - self._last_time_s)
        self._last_time_s = current_time_s
        self._rejected_request_count = int(getattr(sim, "rejected_request_count", 0))
        self._update_separation_metrics(sim)
        self._update_risk_precursors(sim, sample_duration_s)
        self._update_pad_concurrency(sim, sample_duration_s)
        self._update_controlled_node_metrics(sim)
        self._update_holding_metrics(sim)
        self._update_geofence_metrics(sim)

    def _update_risk_precursors(self, sim, sample_duration_s: float) -> None:
        """Sample gap / DRR / TTC over consecutive cruise pairs, all corridors.

        Two measurement-scope rules keep the samples meaningful:

        - Pairs with BOTH members inside a derived vertiport terminal zone
          are excluded entirely. The vertiport model is simplified: several
          pads share one coordinate, so vehicles legally parked or climbing
          on separate pads register an along-track gap of ~0 m that is not a
          proximity event. Separation in that region is governed by the pad
          concurrency guardrail (:meth:`_update_pad_concurrency`), not by
          distance. The excluded exposure is reported separately.
        - Pairs where BOTH aircraft are below ``QUEUE_SPEED_MPS`` are an
          airborne arrival queue (designed close stacking while waiting for
          a pad or node slot), not an en-route proximity event; they are
          counted as queue exposure instead of entering the separation
          statistics. A fast aircraft closing on a slow queue tail still
          counts in full.
        """
        self._ensure_node_cache(sim)
        by_corridor: dict[str, list] = {}
        for drone in sim.drones:
            state = drone.dynamics.true_state
            if getattr(state, "flight_mode", "") != "cruise":
                continue
            corridor_id = getattr(state, "corridor_id", "")
            if corridor_id:
                dist = float(state.dist_on_path)
                by_corridor.setdefault(corridor_id, []).append(
                    (
                        dist,
                        float(getattr(state, "along_path_speed", state.groundspeed)),
                        self._in_terminal_zone(corridor_id, dist),
                    )
                )

        self._cruise_flight_seconds += sample_duration_s * sum(
            len(members) for members in by_corridor.values()
        )
        for members in by_corridor.values():
            if len(members) < 2:
                continue
            members.sort(key=lambda item: item[0])
            for (
                (dist_behind, speed_behind, zone_behind),
                (dist_ahead, speed_ahead, zone_ahead),
            ) in zip(members, members[1:]):
                if zone_behind and zone_ahead:
                    self._terminal_zone_pair_samples += 1
                    self._terminal_zone_pair_seconds += sample_duration_s
                    continue
                gap = dist_ahead - dist_behind
                is_queue_pair = max(speed_behind, speed_ahead) < QUEUE_SPEED_MPS
                self._all_pair_gap_samples.add(gap)
                closing_speed = speed_behind - speed_ahead
                if closing_speed > 1e-3:
                    net_gap = max(gap - RISK_D_REF_M, 0.1)
                    required_decel = (closing_speed * closing_speed) / (2.0 * net_gap)
                    drr = required_decel / RISK_A_COMFORT_MPS2
                    ttc = net_gap / closing_speed
                    self._all_pair_drr_samples.add(drr)
                    self._all_pair_ttc_samples.add(ttc)

                if is_queue_pair:
                    self._queue_pair_samples += 1
                    self._queue_pair_seconds += sample_duration_s
                    continue
                self._gap_samples.add(gap)
                if closing_speed <= 1e-3:
                    continue
                self._drr_samples.add(drr)
                self._ttc_samples.add(ttc)

    def _update_pad_concurrency(self, sim, sample_duration_s: float) -> None:
        """Correct safety check for the pad-shared terminal region.

        Inside a vertiport's terminal zones separation is not a distance:
        the model is safe exactly when the number of concurrent holders of
        one vertiport resource stays at or below its ``pad_count``.
        """
        self._ensure_node_cache(sim)
        for node in self._vertiport_nodes:
            pads = max(1, int(getattr(node, "pad_count", 1) or 1))
            holders = len(getattr(node, "vertiport_slots", ()) or ())
            excess = holders - pads
            if excess > 0:
                self._pad_overcapacity_seconds += sample_duration_s
                self._max_pad_concurrency_excess = max(
                    self._max_pad_concurrency_excess, excess
                )

    def _update_separation_metrics(self, sim) -> None:
        active_pairs = set()
        all_pair_active_pairs = set()
        drones_by_corridor = {}
        for drone in sim.drones:
            state = drone.dynamics.true_state
            # Measure separation only among steady en-route cruising drones. Pre-launch /
            # held-at-pad (hover) and terminal climb/descend phases stack many drones at the
            # same dist_on_path (origin pad, landing approach) and register as spurious
            # zero-separation "violations" that are really vertiport stacking, not in-flight
            # following loss. Restricting to cruise isolates genuine en-route following.
            if getattr(state, "flight_mode", "") != "cruise":
                continue
            # Count separation only on PRIORITY corridors (the long en-route segment). Vertiport
            # interface / access / arterial transitions and merge points introduce dist_on_path
            # resets and short-corridor bunching that are not genuine en-route following loss.
            corridors = getattr(drone, "path_corridors", [])
            idx = int(getattr(drone, "current_corridor_idx", -1))
            corridor_obj = corridors[idx] if 0 <= idx < len(corridors) else None
            if corridor_obj is None or not getattr(corridor_obj, "is_priority_corridor", False):
                continue
            if state.corridor_id:
                drones_by_corridor.setdefault(state.corridor_id, []).append(
                    (
                        float(state.dist_on_path),
                        float(getattr(state, "along_path_speed", state.groundspeed)),
                        drone,
                    )
                )

        for drones in drones_by_corridor.values():
            if len(drones) < 2:
                continue
            drones.sort(key=lambda item: item[0])

            for idx in range(len(drones) - 1):
                first_dist, first_speed, first = drones[idx]
                second_dist, second_speed, _ = drones[idx + 1]
                # Raw sensitivity: include slow/queued cruise pairs, while
                # retaining the primary metric's priority-corridor scope.
                self._all_pair_min_observed_separation_m = min(
                    self._all_pair_min_observed_separation_m,
                    second_dist - first_dist,
                )
                for raw_dist, _, raw_second in drones[idx + 1:]:
                    if raw_dist - first_dist >= self._separation_threshold_m:
                        break
                    raw_pair = tuple(sorted((first.drone_id, raw_second.drone_id)))
                    all_pair_active_pairs.add(raw_pair)
                    if raw_pair not in self._active_all_pair_separation_violations:
                        self._all_pair_separation_violation_count += 1

                # Both crawling => airborne arrival queue (designed close
                # stacking), reported as queue exposure, not separation loss.
                if max(first_speed, second_speed) < QUEUE_SPEED_MPS:
                    continue
                self._min_observed_separation_m = min(
                    self._min_observed_separation_m,
                    second_dist - first_dist,
                )

                for second_dist, second_speed, second in drones[idx + 1:]:
                    distance = second_dist - first_dist
                    if distance >= self._separation_threshold_m:
                        break
                    if max(first_speed, second_speed) < QUEUE_SPEED_MPS:
                        continue
                    pair = tuple(sorted((first.drone_id, second.drone_id)))
                    active_pairs.add(pair)
                    if pair not in self._active_separation_violations:
                        self._separation_violation_count += 1
        self._active_separation_violations = active_pairs
        self._active_all_pair_separation_violations = all_pair_active_pairs

    def _update_controlled_node_metrics(self, sim) -> None:
        self._ensure_node_cache(sim)
        active_conflicts = set()
        for node in self._vertiport_nodes:
            self._max_queue_length = max(self._max_queue_length, node.vertiport_queue_length())

        # A controlled-node conflict is a breach of FCFS serialization: two or
        # more distinct airborne drones simultaneously inside the node's
        # control region. Only vehicles on corridors incident to the node can
        # be inside its control region, so bucket the fleet by corridor once
        # and scan each node's incident traffic only.
        airborne_by_corridor: dict[str, list] = {}
        for drone in sim.drones:
            if getattr(drone, "depart_time", None) is None:
                continue
            corridor_id = getattr(drone.dynamics.true_state, "corridor_id", "")
            if corridor_id:
                airborne_by_corridor.setdefault(corridor_id, []).append(drone)

        for node in self._controlled_nodes:
            queue_len = len(node.queue)
            self._max_queue_length = max(self._max_queue_length, queue_len)

            control_radius = (
                getattr(node, "control_radius_m", None)
                or settings.active.separation.intersection_control_radius
            )
            radius_sq = float(control_radius) * float(control_radius)
            inside = 0
            incident_ids = self._node_incident_corridor_ids.get(node.node_id, ())
            for corridor_id in incident_ids:
                for drone in airborne_by_corridor.get(corridor_id, ()):
                    state = drone.dynamics.true_state
                    dx = float(state.x) - float(node.x)
                    dy = float(state.y) - float(node.y)
                    dz = float(state.z) - float(node.z)
                    if dx * dx + dy * dy + dz * dz <= radius_sq:
                        inside += 1
                        if inside > 1:
                            break
                if inside > 1:
                    break
            if inside > 1:
                node_key = str(node.node_id)
                active_conflicts.add(node_key)
                if node_key not in self._active_node_conflicts:
                    self._controlled_node_conflict_count += 1
        self._active_node_conflicts = active_conflicts

    def _update_holding_metrics(self, sim) -> None:
        currently_holding = {
            d.drone_id for d in sim.drones
            if getattr(d, "state", "") == "WAITING" and d.is_tactical_hold
        }

        for drone_id in currently_holding:
            if drone_id not in self._active_holds:
                self._active_holds[drone_id] = float(sim.time)
                self._airborne_holding_events += 1

        ended = [drone_id for drone_id in self._active_holds if drone_id not in currently_holding]
        for drone_id in ended:
            start_time = self._active_holds.pop(drone_id)
            self._max_holding_duration_s = max(
                self._max_holding_duration_s,
                float(sim.time) - start_time,
            )

        for start_time in self._active_holds.values():
            self._max_holding_duration_s = max(
                self._max_holding_duration_s,
                float(sim.time) - start_time,
            )

    def _corridor_deviation_m(self, drone, corridor) -> float:
        true_state = getattr(getattr(drone, "dynamics", None), "true_state", None)
        dist = min(max(0.0, float(getattr(true_state, "dist_on_path", 0.0))), corridor.length)
        p0 = corridor.get_coords(dist)
        p1 = corridor.get_coords(min(corridor.length, dist + 1.0))
        tangent = (
            p1[0] - p0[0],
            p1[1] - p0[1],
            p1[2] - p0[2],
        )
        norm = math.sqrt(tangent[0] * tangent[0] + tangent[1] * tangent[1] + tangent[2] * tangent[2])
        if norm < 1e-9:
            return math.dist((drone.x, drone.y, drone.z), p0)
        ux, uy, uz = tangent[0] / norm, tangent[1] / norm, tangent[2] / norm
        error = (drone.x - p0[0], drone.y - p0[1], drone.z - p0[2])
        along = error[0] * ux + error[1] * uy + error[2] * uz
        cross = (
            error[0] - along * ux,
            error[1] - along * uy,
            error[2] - along * uz,
        )
        return math.sqrt(cross[0] * cross[0] + cross[1] * cross[1] + cross[2] * cross[2])

    def _update_geofence_metrics(self, sim) -> None:
        active_violations = set()
        for drone in sim.drones:
            corridors = getattr(drone, "path_corridors", [])
            idx = int(getattr(drone, "current_corridor_idx", -1))
            if idx < 0 or idx >= len(corridors):
                continue
            corridor = corridors[idx]
            buffer_m = getattr(corridor, "geofencing_buffer", None)
            if buffer_m in {None, ""}:
                continue

            deviation = self._corridor_deviation_m(drone, corridor)
            self._max_geofence_deviation_m = max(self._max_geofence_deviation_m, deviation)
            excess = deviation - float(buffer_m)
            if excess > 0.0:
                self._max_geofence_excess_m = max(self._max_geofence_excess_m, excess)
                key = (drone.drone_id, corridor.corridor_id)
                active_violations.add(key)
                if key not in self._active_geofence_violations:
                    self._geofence_violation_count += 1
        self._active_geofence_violations = active_violations

    def close(self) -> None:
        min_sep = (
            self._min_observed_separation_m
            if math.isfinite(self._min_observed_separation_m)
            else 0.0
        )
        all_pair_min_sep = (
            self._all_pair_min_observed_separation_m
            if math.isfinite(self._all_pair_min_observed_separation_m)
            else 0.0
        )
        queue_exposure_per_flight_hour = (
            self._queue_pair_seconds / (self._cruise_flight_seconds / 3600.0)
            if self._cruise_flight_seconds > 0.0
            else None
        )
        self._xml.write_element("metrics", {
            "time": round(self._last_time_s, 3),
            "separation_threshold": round(self._separation_threshold_m, 3),
            "minimum_observed_separation": round(min_sep, 3),
            "separation_violation_count": self._separation_violation_count,
            # Sensitivity view: queue-speed exclusion disabled, with the same
            # priority-corridor/cruise scope as the two primary fields above.
            "all_pair_minimum_observed_separation": round(all_pair_min_sep, 3),
            "all_pair_separation_violation_count": (
                self._all_pair_separation_violation_count
            ),
            "controlled_node_conflict_count": self._controlled_node_conflict_count,
            "maximum_queue_length": self._max_queue_length,
            "rejected_request_count": self._rejected_request_count,
            "airborne_holding_event_count": self._airborne_holding_events,
            "maximum_holding_duration": round(self._max_holding_duration_s, 3),
            "geofence_violation_count": self._geofence_violation_count,
            "maximum_geofence_deviation": round(self._max_geofence_deviation_m, 3),
            "maximum_geofence_excess": round(self._max_geofence_excess_m, 3),
            # Airborne-queue exposure: consecutive-pair samples excluded from
            # the separation statistics because both aircraft were below
            # QUEUE_SPEED_MPS (designed arrival-queue stacking).
            "queue_pair_samples": self._queue_pair_samples,
            "queue_pair_seconds": round(self._queue_pair_seconds, 3),
            "cruise_flight_seconds": round(self._cruise_flight_seconds, 3),
            "queue_pair_seconds_per_cruise_flight_hour": _round_or_blank(
                queue_exposure_per_flight_hour, 3
            ),
            "queue_speed_threshold": QUEUE_SPEED_MPS,
            # Risk precursors over consecutive cruise pairs on all corridors.
            "risk_d_ref": RISK_D_REF_M,
            "risk_a_comfort": RISK_A_COMFORT_MPS2,
            "gap_sample_count": self._gap_samples.total,
            "gap_p05": _percentile_attribute(self._gap_samples, 0.05, 2),
            "gap_min": _round_or_blank(
                self._gap_samples.min if self._gap_samples.total else None, 2
            ),
            # Threshold-sensitivity view: pair-sample counts below the study
            # gap tiers (multiply by the step interval for exposure seconds).
            "gap_below_10_count": self._gap_samples.count_below(10.0),
            "gap_below_30_count": self._gap_samples.count_below(30.0),
            "gap_below_50_count": self._gap_samples.count_below(50.0),
            "gap_below_90_count": self._gap_samples.count_below(90.0),
            "drr_sample_count": self._drr_samples.total,
            "drr_peak": _round_or_blank(
                self._drr_samples.max if self._drr_samples.total else None, 3
            ),
            "drr_p95": _percentile_attribute(self._drr_samples, 0.95, 3),
            "ttc_min": _round_or_blank(
                self._ttc_samples.min if self._ttc_samples.total else None, 3
            ),
            "ttc_p05": _percentile_attribute(self._ttc_samples, 0.05, 3),
            # Sensitivity view of the same all-corridor consecutive-pair risk
            # precursors, including pairs excluded as slow queues above.
            "all_pair_gap_sample_count": self._all_pair_gap_samples.total,
            "all_pair_gap_p05": _percentile_attribute(
                self._all_pair_gap_samples, 0.05, 2
            ),
            "all_pair_gap_min": _round_or_blank(
                self._all_pair_gap_samples.min
                if self._all_pair_gap_samples.total else None,
                2,
            ),
            "all_pair_gap_below_10_count": self._all_pair_gap_samples.count_below(10.0),
            "all_pair_gap_below_30_count": self._all_pair_gap_samples.count_below(30.0),
            "all_pair_gap_below_50_count": self._all_pair_gap_samples.count_below(50.0),
            "all_pair_gap_below_90_count": self._all_pair_gap_samples.count_below(90.0),
            "all_pair_drr_sample_count": self._all_pair_drr_samples.total,
            "all_pair_drr_peak": _round_or_blank(
                self._all_pair_drr_samples.max
                if self._all_pair_drr_samples.total else None,
                3,
            ),
            "all_pair_drr_p95": _percentile_attribute(
                self._all_pair_drr_samples, 0.95, 3
            ),
            "all_pair_ttc_min": _round_or_blank(
                self._all_pair_ttc_samples.min
                if self._all_pair_ttc_samples.total else None,
                3,
            ),
            "all_pair_ttc_p05": _percentile_attribute(
                self._all_pair_ttc_samples, 0.05, 3
            ),
            # Pad-shared terminal region: pairs excluded from gap statistics
            # (simplified multi-pad vertiport shares one coordinate) and the
            # region's actual safety guardrail, pad concurrency vs pad_count.
            "terminal_zone_pair_samples": self._terminal_zone_pair_samples,
            "terminal_zone_pair_seconds": round(self._terminal_zone_pair_seconds, 2),
            "pad_overcapacity_seconds": round(self._pad_overcapacity_seconds, 2),
            "max_pad_concurrency_excess": self._max_pad_concurrency_excess,
        })
        self._xml.close()


def _round_or_blank(value, digits: int):
    return "" if value is None else round(float(value), digits)


def _percentile_attribute(sampler: "_BinnedSamples", fraction: float, digits: int):
    """Render one :meth:`_BinnedSamples.percentile` readout for an XML column.

    Three distinguishable outcomes, none of which can be mistaken for one of
    the others:

    ``""``
        No samples were accumulated.
    ``saturated_above_<ceiling>`` / ``saturated_below_0``
        The percentile fell outside the accumulator's binned range, so its
        exact value was discarded at ``add`` time. The token is deliberately
        non-numeric: a downstream reader that used to silently ingest the
        fabricated bin edge (``1001.0`` m, ``120.25`` s, ``20.05``) as a
        measurement now fails loudly instead. The companion ``*_min`` /
        ``*_peak`` columns carry the exact extreme.
    a number
        A real bin-resolution measurement.
    """
    value = sampler.percentile(fraction)
    if value is None:
        return ""
    if math.isinf(value):
        above = value > 0
        report_saturation(
            f"output.percentile_p{int(round(fraction * 100)):02d}",
            kind=KIND_OVERFLOW,
            requested=sampler.max if above else sampler.min,
            effective=sampler.ceiling if above else 0.0,
            limit=sampler.ceiling if above else 0.0,
            detail=(
                "a reported percentile fell outside the sample accumulator's "
                "binned range; only a bound exists, not a measurement"
            ),
        )
        if above:
            return f"saturated_above_{sampler.ceiling:g}"
        return "saturated_below_0"
    return round(float(value), digits)
