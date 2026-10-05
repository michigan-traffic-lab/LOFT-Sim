"""Request lifecycle and ACI strategic-decision overrides.

Demand is represented by individual request records.  A request exists before
its vehicle is created, which gives both an internal strategic model and ACI a
stable object on which to make decisions.  ACI never becomes a strategic model:
it contributes an optional override to the internal/default decision.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any


PENDING_STATES = {"SUBMITTED", "PENDING", "HELD", "CONFIRMED", "DELAYED"}
TERMINAL_STATES = {"DECLINED", "CANCELLED", "COMPLETED"}
OVERRIDE_ACTIONS = {"confirm", "hold", "delay", "decline", "cancel"}


@dataclass
class RequestRecord:
    request_id: str
    origin_id: str
    destination_id: str
    requested_departure_time_s: float
    scheduled_departure_time_s: float
    source: str
    created_time_s: float
    created_step: int
    vehicle_type: str = ""
    priority_class: str = "regular"
    priority_rank: int = 0
    service_class: str = ""
    max_delay_s: float = 0.0
    route: list[str] = field(default_factory=list)
    route_id: str = ""
    # Demand flow that generated this request (blank for ACI-submitted and
    # fallback-aggregate requests). Several flows may share one route, so this
    # is the identity that groups requests by demand stream.
    demand_id: str = ""
    status: str = "PENDING"
    default_decision: dict[str, Any] | None = None
    decision_override: dict[str, Any] | None = None
    decision_history: list[dict[str, Any]] = field(default_factory=list)
    vehicle_id: str = ""
    updated_time_s: float = 0.0
    execution_finalized: bool = False
    # Runtime-only references are intentionally excluded from snapshots.
    origin_node: Any = field(default=None, repr=False)
    destination_node: Any = field(default=None, repr=False)
    path_corridors: list[Any] | None = field(default=None, repr=False)
    speed_profile: Any = field(default=None, repr=False)
    _route_override_active: bool = field(default=False, repr=False)
    _route_baseline_ids: list[str] = field(default_factory=list, repr=False)
    _route_baseline_corridors: Any = field(default=None, repr=False)
    _route_baseline_speed_profile: Any = field(default=None, repr=False)
    _route_baseline_route_id: str = field(default="", repr=False)
    _schedule_override_active: bool = field(default=False, repr=False)
    _scheduled_departure_baseline_s: float = field(default=0.0, repr=False)

    @property
    def effective_decision(self) -> dict[str, Any] | None:
        decision = self.decision_override or self.default_decision
        return deepcopy(decision) if decision is not None else None

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.request_id,
            "source": self.source,
            "state": self.status,
            "origin": self.origin_id,
            "destination": self.destination_id,
            "requested_departure_time": float(self.requested_departure_time_s),
            "scheduled_departure_time": float(self.scheduled_departure_time_s),
            "vehicle_type": self.vehicle_type,
            "priority_class": self.priority_class,
            "priority_rank": int(self.priority_rank),
            "service_class": self.service_class,
            "max_delay": float(self.max_delay_s),
            "route": list(self.route),
            "route_id": self.route_id,
            "demand_id": self.demand_id,
            "default_decision": deepcopy(self.default_decision),
            "decision_override": deepcopy(self.decision_override),
            "effective_decision": self.effective_decision,
            "decision_history": deepcopy(self.decision_history),
            "vehicle_id": self.vehicle_id,
            "created_time": float(self.created_time_s),
            "updated_time": float(self.updated_time_s),
        }

    def apply_route_override(self, path_corridors) -> None:
        """Install an ACI route while retaining the internal/default route."""
        if not self._route_override_active:
            self._route_baseline_ids = list(self.route)
            self._route_baseline_corridors = (
                list(self.path_corridors) if self.path_corridors is not None else None
            )
            self._route_baseline_speed_profile = deepcopy(self.speed_profile)
            self._route_baseline_route_id = str(self.route_id or "")
            self._route_override_active = True
        self.path_corridors = list(path_corridors)
        self.route = [str(item.corridor_id) for item in self.path_corridors]
        # A profile and authored route identity belong to the route for which
        # they were produced.  Reusing either after ACI selects different
        # corridors can apply the wrong speed envelope or expose a false route
        # identity.  The simulator safely replans the profile at release.
        self.speed_profile = None
        self.route_id = ""

    def update_internal_route(
        self,
        path_corridors,
        *,
        speed_profile=None,
        route_id="",
    ) -> None:
        """Update the internal route without replacing an active ACI route.

        Rolling/static planners may refine their baseline while ACI is
        masking it.  Keep that newest internal result as the underlay so the
        effective route remains the ACI route until clearDecisionOverride(),
        after which the latest planner route is restored.
        """
        corridors = list(path_corridors) if path_corridors is not None else None
        route = [str(item.corridor_id) for item in (corridors or [])]
        profile = deepcopy(speed_profile)
        internal_route_id = str(route_id or "")
        if self._route_override_active:
            self._route_baseline_ids = route
            self._route_baseline_corridors = corridors
            self._route_baseline_speed_profile = profile
            self._route_baseline_route_id = internal_route_id
            return
        self.route = route
        self.path_corridors = corridors
        self.speed_profile = profile
        self.route_id = internal_route_id

    def clear_route_override(self) -> None:
        if not self._route_override_active:
            return
        self.route = list(self._route_baseline_ids)
        self.path_corridors = (
            list(self._route_baseline_corridors)
            if self._route_baseline_corridors is not None
            else None
        )
        self.speed_profile = deepcopy(self._route_baseline_speed_profile)
        self.route_id = self._route_baseline_route_id
        self._route_override_active = False
        self._route_baseline_ids = []
        self._route_baseline_corridors = None
        self._route_baseline_speed_profile = None
        self._route_baseline_route_id = ""

    def capture_schedule_override(self) -> None:
        if self._schedule_override_active:
            return
        self._scheduled_departure_baseline_s = float(self.scheduled_departure_time_s)
        self._schedule_override_active = True

    def clear_schedule_override(self) -> None:
        if not self._schedule_override_active:
            return
        self.scheduled_departure_time_s = float(self._scheduled_departure_baseline_s)
        self._schedule_override_active = False


class RequestLedger:
    """Ordered store for demand requests and their decision provenance."""

    def __init__(self):
        self._records: dict[str, RequestRecord] = {}
        self._counter = 0

    def __len__(self) -> int:
        return len(self._records)

    def create(
        self,
        *,
        origin_node,
        destination_node,
        requested_departure_time_s: float,
        current_time_s: float,
        current_step: int,
        source: str,
        request_id: str = "",
        vehicle_type: str = "",
        priority_class: str = "regular",
        priority_rank: int = 0,
        service_class: str = "",
        max_delay_s: float = 0.0,
        path_corridors=None,
        route_id: str = "",
        demand_id: str = "",
        speed_profile=None,
        default_action: str | None = "confirm",
        default_source: str = "internal:none",
        scheduled_departure_time_s: float | None = None,
    ) -> RequestRecord:
        if request_id:
            request_id = str(request_id)
            if request_id in self._records:
                raise ValueError(f"Request ID already exists: {request_id}")
        else:
            self._counter += 1
            request_id = f"R{self._counter}"
            while request_id in self._records:
                self._counter += 1
                request_id = f"R{self._counter}"

        requested = float(requested_departure_time_s)
        scheduled = requested if scheduled_departure_time_s is None else float(
            scheduled_departure_time_s
        )
        route = [str(corridor.corridor_id) for corridor in (path_corridors or [])]
        record = RequestRecord(
            request_id=request_id,
            origin_id=_public_node_id(origin_node),
            destination_id=_public_node_id(destination_node),
            requested_departure_time_s=requested,
            scheduled_departure_time_s=scheduled,
            source=str(source or "demand"),
            created_time_s=float(current_time_s),
            created_step=int(current_step),
            vehicle_type=str(vehicle_type or ""),
            priority_class=str(priority_class or "regular"),
            priority_rank=int(priority_rank or 0),
            service_class=str(service_class or ""),
            max_delay_s=max(0.0, float(max_delay_s or 0.0)),
            route=route,
            route_id=str(route_id or ""),
            demand_id=str(demand_id or ""),
            updated_time_s=float(current_time_s),
            origin_node=origin_node,
            destination_node=destination_node,
            path_corridors=list(path_corridors) if path_corridors else None,
            speed_profile=speed_profile,
        )
        self._records[request_id] = record
        if default_action:
            self.set_default(
                request_id,
                default_action,
                current_time_s=current_time_s,
                source=default_source,
                scheduled_departure_time=scheduled,
            )
        return record

    def require(self, request_id: str) -> RequestRecord:
        key = str(request_id)
        try:
            return self._records[key]
        except KeyError as exc:
            raise ValueError(f"Unknown request_id: {key}") from exc

    def ids(self, *, status=None, source=None) -> list[str]:
        statuses = _normalise_filter(status)
        sources = _normalise_filter(source)
        return [
            record.request_id
            for record in self._records.values()
            if (not statuses or record.status.lower() in statuses)
            and (not sources or record.source.lower() in sources)
        ]

    def snapshots(self, *, status=None, source=None) -> list[dict[str, Any]]:
        return [self._records[request_id].snapshot() for request_id in self.ids(status=status, source=source)]

    def set_default(
        self,
        request_id: str,
        action: str,
        *,
        current_time_s: float,
        source: str,
        **parameters,
    ) -> RequestRecord:
        record = self.require(request_id)
        decision = _decision(action, source, current_time_s, parameters)
        record.default_decision = decision
        record.decision_history.append({"kind": "default", **deepcopy(decision)})
        record.updated_time_s = float(current_time_s)
        self._refresh_status(record)
        return record

    def set_override(
        self,
        request_id: str,
        action: str,
        *,
        current_time_s: float,
        source: str = "aci",
        **parameters,
    ) -> RequestRecord:
        record = self.require(request_id)
        if record.execution_finalized:
            raise ValueError(
                f"Request {record.request_id} is already {record.status.lower()}; "
                "its strategic decision can no longer be changed."
            )
        normalized = str(action).strip().lower()
        if normalized not in OVERRIDE_ACTIONS:
            raise ValueError(f"Unsupported request decision: {action}")
        if normalized == "delay":
            record.capture_schedule_override()
            if parameters.get("departure_time") not in {None, ""}:
                scheduled = float(parameters["departure_time"])
            else:
                scheduled = max(float(current_time_s), record.scheduled_departure_time_s) + max(
                    0.0, float(parameters.get("delay", 0.0) or 0.0)
                )
            parameters["scheduled_departure_time"] = scheduled
        elif normalized == "confirm" and parameters.get("departure_time") not in {None, ""}:
            record.capture_schedule_override()
            parameters["scheduled_departure_time"] = float(parameters["departure_time"])
        decision = _decision(normalized, source, current_time_s, parameters)
        record.decision_override = decision
        record.decision_history.append({"kind": "override", **deepcopy(decision)})
        record.updated_time_s = float(current_time_s)
        self._refresh_status(record)
        return record

    def clear_override(self, request_id: str, *, current_time_s: float) -> RequestRecord:
        record = self.require(request_id)
        if record.execution_finalized:
            raise ValueError(
                f"Request {record.request_id} is already {record.status.lower()}; "
                "its strategic decision can no longer be changed."
            )
        previous = deepcopy(record.decision_override)
        record.decision_override = None
        record.clear_route_override()
        record.clear_schedule_override()
        record.decision_history.append(
            {
                "kind": "override_cleared",
                "source": "aci",
                "time": float(current_time_s),
                "previous": previous,
            }
        )
        record.updated_time_s = float(current_time_s)
        self._refresh_status(record)
        return record

    def executable(self, *, current_time_s: float, current_step: int) -> list[RequestRecord]:
        ready = []
        for record in self._records.values():
            if record.execution_finalized or record.created_step >= int(current_step):
                continue
            decision = record.effective_decision
            if not decision:
                continue
            action = decision["action"]
            if action in {"decline", "cancel"}:
                ready.append(record)
                continue
            if action == "hold":
                until_s = decision.get("until")
                if until_s in {None, ""} or float(current_time_s) < float(until_s):
                    continue
                # A finite hold expires back to the default decision.
                record.decision_override = None
                record.clear_route_override()
                record.clear_schedule_override()
                record.decision_history.append(
                    {
                        "kind": "override_expired",
                        "source": "aci",
                        "time": float(current_time_s),
                        "previous": decision,
                    }
                )
                self._refresh_status(record)
                decision = record.effective_decision
                if not decision:
                    continue
                action = decision["action"]
            if action not in {"confirm", "delay"}:
                continue
            departure = float(
                decision.get("scheduled_departure_time", record.scheduled_departure_time_s)
            )
            if departure <= float(current_time_s) + 1e-9:
                ready.append(record)
        return sorted(
            ready,
            key=lambda item: (
                item.scheduled_departure_time_s,
                -item.priority_rank,
                item.request_id,
            ),
        )

    def mark_released(self, request_id: str, *, vehicle_id: str, current_time_s: float) -> None:
        record = self.require(request_id)
        record.status = "ACTIVE"
        record.execution_finalized = True
        record.vehicle_id = str(vehicle_id)
        record.updated_time_s = float(current_time_s)
        record.decision_history.append(
            {
                "kind": "transition",
                "action": "release",
                "source": "simulation",
                "time": float(current_time_s),
                "vehicle_id": str(vehicle_id),
            }
        )

    def mark_declined(self, request_id: str, *, current_time_s: float) -> None:
        record = self.require(request_id)
        action = (record.effective_decision or {}).get("action", "decline")
        record.status = "CANCELLED" if action == "cancel" else "DECLINED"
        record.execution_finalized = True
        record.updated_time_s = float(current_time_s)

    def mark_completed(self, request_id: str, *, current_time_s: float) -> None:
        record = self.require(request_id)
        record.status = "COMPLETED"
        record.execution_finalized = True
        record.updated_time_s = float(current_time_s)

    def summary(self) -> dict[str, int]:
        summary: dict[str, int] = {"total": len(self._records)}
        for record in self._records.values():
            key = record.status.lower()
            summary[key] = summary.get(key, 0) + 1
        return summary

    def od_summary(self) -> list[dict[str, Any]]:
        counts: dict[tuple[str, str], dict[str, Any]] = {}
        for record in self._records.values():
            key = (record.origin_id, record.destination_id)
            row = counts.setdefault(
                key,
                {"origin": key[0], "destination": key[1], "count": 0, "states": {}},
            )
            row["count"] += 1
            state = record.status.lower()
            row["states"][state] = row["states"].get(state, 0) + 1
        return list(counts.values())

    @staticmethod
    def _refresh_status(record: RequestRecord) -> None:
        decision = record.decision_override or record.default_decision
        if not decision:
            record.status = "PENDING"
            return
        action = decision["action"]
        if action == "hold":
            record.status = "HELD"
        elif action == "delay":
            record.scheduled_departure_time_s = float(
                decision.get("scheduled_departure_time", record.scheduled_departure_time_s)
            )
            record.status = "DELAYED"
        elif action == "confirm":
            if decision.get("scheduled_departure_time") not in {None, ""}:
                record.scheduled_departure_time_s = float(decision["scheduled_departure_time"])
            record.status = "CONFIRMED"
        elif action == "decline":
            record.status = "DECLINED"
        elif action == "cancel":
            record.status = "CANCELLED"


#: Parameter spellings accepted from internal models, mapped to the one key
#: every public decision payload uses. The 4-D, DCB and capacity-meter models
#: once wrote ``scheduled_departure_time_s``, which the ledger never read: the
#: request kept its requested time as its schedule, and a controller reading
#: ``decision["scheduled_departure_time"]`` got a KeyError under those models.
_DECISION_KEY_ALIASES = {
    "scheduled_departure_time_s": "scheduled_departure_time",
}


def _decision(action: str, source: str, time_s: float, parameters: dict) -> dict[str, Any]:
    normalized = str(action).strip().lower()
    if normalized not in OVERRIDE_ACTIONS:
        raise ValueError(f"Unsupported request decision: {action}")
    decision = {
        "action": normalized,
        "source": str(source or "internal"),
        "time": float(time_s),
    }
    for key, value in parameters.items():
        if value is None:
            continue
        key = _DECISION_KEY_ALIASES.get(key, key)
        if key == "scheduled_departure_time":
            value = float(value)
        decision[key] = value
    return decision


def _normalise_filter(value) -> set[str]:
    if isinstance(value, (list, tuple, set)):
        return {str(item).strip().lower() for item in value if str(item).strip()}
    if value in {None, ""}:
        return set()
    return {str(value).strip().lower()}


def _public_node_id(node) -> str:
    return str(node.node_id)
