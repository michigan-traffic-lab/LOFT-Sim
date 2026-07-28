"""Element state monitoring.

Aggregates flight states into per-element operating-condition records
``s_e(t)``: occupancy, queue length, entry/exit flow, mean reported speed,
closure status. Per the paper's monitoring definition, each record combines
the states vehicles report over their communication channel with the
element's own authoritative status fields (assignments, queues, grants,
closures) — the ``provenance`` map on every record says which is which.

Runs on its own monitoring interval (default 1 s): monitored states feed
the policy modules, snapshots, and the element-history output — none of
which need refreshing at the fast-time step rate.
"""

from __future__ import annotations

from loft.core.infrastructure import NodeType

# Field provenance per the truth/observation boundary:
# - "reported": aggregated from vehicle-broadcast estimated states;
# - "authoritative": the network layer's own resource records (assignments,
#   entry/exit events, queues, grants, closures);
# - "derived": computed from a mix of the two.
_CORRIDOR_PROVENANCE = {
    "occupancy": "authoritative",
    "reported_count": "reported",
    "mean_reported_speed_mps": "reported",
    "density_per_km": "derived_from_authoritative",
    "entry_flow_per_hour": "derived_from_authoritative",
    "exit_flow_per_hour": "derived_from_authoritative",
    "flow_window_s": "configuration",
    "closed": "authoritative",
    "closure_reason": "authoritative",
}
_NODE_PROVENANCE = {
    "queue_length": "authoritative",
    "occupied": "authoritative",
    "slots_in_use": "authoritative",
    "pad_counts": "authoritative",
    "closed": "authoritative",
    "closure_reason": "authoritative",
}


class ElementStateMonitor:
    DEFAULT_UPDATE_INTERVAL_S = 1.0
    DEFAULT_FLOW_WINDOW_S = 300.0

    def __init__(
        self,
        network,
        update_interval_s: float | None = None,
        *,
        event_source=None,
        flow_window_s: float | None = None,
    ):
        self.network = network
        self.update_interval_s = float(
            self.DEFAULT_UPDATE_INTERVAL_S if update_interval_s is None else update_interval_s
        )
        # Authoritative element-event source (the element operations manager).
        self.event_source = event_source
        self.flow_window_s = float(
            self.DEFAULT_FLOW_WINDOW_S if flow_window_s is None else flow_window_s
        )
        self.last_update_time: float | None = None
        self.corridor_states: dict[str, dict] = {}
        self.node_states: dict[str, dict] = {}

    def update(self, flights, current_time: float, *, force: bool = False) -> None:
        """Rebuild monitored element states from the active flight list."""
        if (
            not force
            and self.last_update_time is not None
            and current_time - self.last_update_time < self.update_interval_s - 1e-9
        ):
            return
        self.last_update_time = float(current_time)
        corridor_states: dict[str, dict] = {}

        reported_by_corridor: dict[str, list] = {}
        for flight in flights:
            corridor = flight._current_corridor()
            if corridor is None:
                continue
            reported = self._reported_state(flight)
            if reported is not None:
                reported_by_corridor.setdefault(corridor.corridor_id, []).append(reported)

        flow_window_start = float(current_time) - self.flow_window_s
        window_hours = max(self.flow_window_s / 3600.0, 1e-9)
        for corridor in self.network.corridors.values():
            reported = reported_by_corridor.get(corridor.corridor_id, [])
            occupancy = len(getattr(corridor, "active_drones", []))
            speeds = [
                float(
                    getattr(
                        state,
                        "along_path_speed",
                        getattr(state, "groundspeed", 0.0),
                    )
                )
                for state in reported
            ]
            if self.event_source is not None:
                entry_count, exit_count = self.event_source.flow_counts(
                    corridor.corridor_id, flow_window_start
                )
            else:
                entry_count = exit_count = 0
            corridor_states[corridor.corridor_id] = {
                "occupancy": occupancy,
                "reported_count": len(reported),
                # None (not 0.0) when no report is available: a missing
                # report is not a reported stationary vehicle.
                "mean_reported_speed_mps": (sum(speeds) / len(speeds)) if speeds else None,
                "density_per_km": occupancy / max(corridor.length / 1000.0, 1e-6),
                "entry_flow_per_hour": entry_count / window_hours,
                "exit_flow_per_hour": exit_count / window_hours,
                "flow_window_s": self.flow_window_s,
                "closed": corridor.is_temporarily_closed(current_time),
                "closure_reason": getattr(corridor, "closure_reason", ""),
                "provenance": _CORRIDOR_PROVENANCE,
            }

        node_states: dict[str, dict] = {}
        for node in self.network.nodes.values():
            record = {
                "closed": node.is_temporarily_closed(current_time),
                "closure_reason": getattr(node, "closure_reason", ""),
                "provenance": _NODE_PROVENANCE,
            }
            if node.node_type == NodeType.VERTIPORT:
                record["queue_length"] = node.vertiport_queue_length()
                record["slots_in_use"] = len(getattr(node, "vertiport_slots", ()))
                record["pad_counts"] = int(getattr(node, "pad_counts", 0) or 0)
            elif node.requires_access_control():
                record["queue_length"] = len(getattr(node, "queue", ()))
                record["occupied"] = getattr(node, "occupier", None) is not None
            else:
                continue
            node_states[node.node_id] = record

        self.corridor_states = corridor_states
        self.node_states = node_states

    @staticmethod
    def _reported_state(flight):
        """Latest state the flight broadcast over its comm channel, if any."""
        history = getattr(flight, "state_history", None)
        if history:
            return history[-1][1]
        return None
