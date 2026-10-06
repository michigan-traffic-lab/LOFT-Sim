from __future__ import annotations

from dataclasses import dataclass
import itertools

from loft.models import normalize_vehicle_type


CAPACITY_LIMITED_DEPARTURE_MODES = {"capacity_limited_departure"}


@dataclass
class MeteredDepartureRequest:
    index: int
    request_id: str
    desired_departure_time_s: float
    start_node: object
    end_node: object
    vehicle_type: str | None = None
    priority_class: str = "regular"
    priority_rank: int = 0
    service_class: str = ""
    path_corridors: list | None = None
    route_id: str = ""


@dataclass
class CapacityBucket:
    resource_id: str
    capacity_per_hour: float
    burst_window_s: float
    tokens: float

    @property
    def burst_cap(self) -> float:
        return max(1.0, self.capacity_per_hour * self.burst_window_s / 3600.0)

    def refresh(self, dt: float) -> None:
        if self.capacity_per_hour <= 0.0:
            self.tokens = 0.0
            return
        self.tokens = min(self.burst_cap, self.tokens + self.capacity_per_hour * max(0.0, dt) / 3600.0)

    def consume(self) -> None:
        self.tokens = max(0.0, self.tokens - 1.0)


class CapacityLimitedDepartureController:
    """Strategic ground-hold controller for capacity-limited departure metering."""

    def __init__(self, cfg: dict | None = None):
        cfg = cfg or {}
        self.capacity_scope = str(cfg.get("capacity_scope", "route_bottleneck") or "route_bottleneck").strip().lower()
        self.queue_policy = str(cfg.get("queue_policy", "priority_fifo") or "priority_fifo").strip().lower()
        self.default_capacity_per_hour = max(
            0.0,
            _float(cfg.get("default_capacity_per_hour", 60.0), 60.0),
        )
        # Named for what it governs: the width of the release burst this
        # controller permits. ``step()`` is invoked unconditionally on every
        # simulation step and contains no interval gate, so this was never a
        # cadence.
        #
        # The 0.2 floor that used to sit here was a seventh instance of the
        # escape found in loft/netops/dcb.py: a strategic key delivered as a
        # plain dict, silently clamped under a minimum the input validator
        # accepted, so ``burst_window = 0.1`` loaded and ran as 0.2. The floor
        # is now _STRATEGIC_NUMERIC_RULES["burst_window"], at the same value.
        # Nothing divides by this window -- the token count it feeds carries its
        # own ``max(1.0, ...)`` -- so there is nothing left here to guard.
        self.burst_window_s = _float(cfg.get("burst_window", 60.0), 60.0)
        self.max_ground_delay = max(
            0.0,
            _float(cfg.get("max_ground_delay", cfg.get("max_departure_delay", 600.0)), 600.0),
        )
        self.reject_after_max_delay = _as_bool(cfg.get("reject_after_max_delay", True))
        self.initial_bucket_fill = _as_bool(cfg.get("initial_bucket_fill", True))
        self.max_flights = _optional_int(cfg.get("max_flights", ""))
        self.admitted_count = 0
        self.admission_rejected_count = 0

        self.origin_capacity_per_hour = _parse_capacity_map(cfg.get("origin_capacity_per_hour", ""))
        self.destination_capacity_per_hour = _parse_capacity_map(cfg.get("destination_capacity_per_hour", ""))
        self.route_capacity_per_hour = _parse_capacity_map(cfg.get("route_capacity_per_hour", ""))
        self.corridor_capacity_per_hour = _parse_capacity_map(cfg.get("corridor_capacity_per_hour", ""))
        self.node_capacity_per_hour = _parse_capacity_map(cfg.get("node_capacity_per_hour", ""))

        self.pending: list[MeteredDepartureRequest] = []
        self.buckets: dict[str, CapacityBucket] = {}
        self._request_counter = itertools.count(1)
        self.released_count = 0
        self.held_count = 0
        self.expired_count = 0
        self.total_ground_delay_s = 0.0
        self.max_observed_ground_delay_s = 0.0

    def step(self, sim, dt: float) -> None:
        self._refresh_buckets(dt)
        self._generate_requests(sim, dt)
        self._release_ready_requests(sim)
        self._expire_old_requests(sim)
        self.held_count = len(self.pending)

    def get_metrics(self) -> dict:
        mean_delay = self.total_ground_delay_s / self.released_count if self.released_count else 0.0
        return {
            "capacity_meter_pending": len(self.pending),
            "capacity_meter_admitted": self.admitted_count,
            "capacity_meter_released": self.released_count,
            "capacity_meter_expired": self.expired_count,
            "capacity_meter_admission_rejected": self.admission_rejected_count,
            "capacity_meter_mean_ground_delay": round(mean_delay, 4),
            "capacity_meter_max_ground_delay": round(self.max_observed_ground_delay_s, 4),
            "capacity_meter_resource_count": len(self.buckets),
        }

    def _refresh_buckets(self, dt: float) -> None:
        for bucket in self.buckets.values():
            bucket.refresh(dt)

    def _generate_requests(self, sim, dt: float) -> None:
        previous_time = float(sim.time) - max(0.0, float(dt))
        for request in sim.pop_due_demand_requests(previous_time, sim.time):
            self._add_request(
                sim,
                request["start_node"],
                request["end_node"],
                desired_departure_time_s=request.get("desired_departure_s"),
                vehicle_type=request.get("vehicle_type"),
                priority_class=request.get("priority_class", "regular"),
                priority_rank=request.get("priority_rank", 0),
                service_class=request.get("service_class", ""),
                path_corridors=request.get("path_corridors"),
                route_id=request.get("route_id", ""),
            )

    def _add_request(
        self,
        sim,
        start_node,
        end_node,
        *,
        desired_departure_time_s=None,
        vehicle_type=None,
        priority_class: str = "regular",
        priority_rank: int = 0,
        service_class: str = "",
        path_corridors=None,
        route_id: str = "",
    ) -> None:
        if vehicle_type:
            vehicle_type = normalize_vehicle_type(vehicle_type)
        desired_departure = (
            float(sim.time)
            if desired_departure_time_s in {None, ""}
            else float(desired_departure_time_s)
        )
        payload = {
            "start_node": start_node,
            "end_node": end_node,
            "requested_departure_time_s": desired_departure,
            "departure_time_s": desired_departure,
            "vehicle_type": vehicle_type,
            "priority_class": str(priority_class or "regular"),
            "priority_rank": int(priority_rank or 0),
            "service_class": str(service_class or ""),
            "path_corridors": list(path_corridors) if path_corridors else None,
            "route_id": str(route_id or ""),
            "source": "demand",
        }
        record = sim._register_demand_request(
            payload,
            default_action="hold",
            default_source="internal:capacity_limited_departure",
        )
        if not self._admit_record(sim, record):
            return
        request = MeteredDepartureRequest(
            index=next(self._request_counter),
            request_id=record.request_id,
            desired_departure_time_s=desired_departure,
            start_node=start_node,
            end_node=end_node,
            vehicle_type=vehicle_type,
            priority_class=str(priority_class or "regular"),
            priority_rank=int(priority_rank or 0),
            service_class=str(service_class or ""),
            path_corridors=list(path_corridors) if path_corridors else None,
            route_id=str(route_id or ""),
        )
        self.pending.append(request)

    def add_request_record(self, record, *, sim) -> None:
        """Submit an already registered ACI request to the internal meter."""
        if not self._admit_record(sim, record):
            return
        self.pending.append(
            MeteredDepartureRequest(
                index=next(self._request_counter),
                request_id=record.request_id,
                desired_departure_time_s=record.requested_departure_time_s,
                start_node=record.origin_node,
                end_node=record.destination_node,
                vehicle_type=record.vehicle_type or None,
                priority_class=record.priority_class,
                priority_rank=record.priority_rank,
                service_class=record.service_class,
                path_corridors=list(record.path_corridors) if record.path_corridors else None,
                route_id=record.route_id,
            )
        )

    def _admit_record(self, sim, record) -> bool:
        """Apply max_flights as an observable strategic admission decision."""
        if self.max_flights is None or self.admitted_count < self.max_flights:
            self.admitted_count += 1
            return True

        sim.request_ledger.set_default(
            record.request_id,
            "decline",
            current_time_s=sim.time,
            source="internal:capacity_limited_departure",
            reason=f"Strategic admission cap max_flights={self.max_flights} reached",
        )
        self.admission_rejected_count += 1
        if record.request_id not in sim._counted_decline_request_ids:
            sim.rejected_request_count += 1
            sim._counted_decline_request_ids.add(record.request_id)
        return False

    def _release_ready_requests(self, sim) -> None:
        if not self.pending:
            return
        released_indexes: set[int] = set()
        for request in self._sorted_pending():
            record = sim.request_ledger.require(request.request_id)
            if record.execution_finalized:
                released_indexes.add(request.index)
                continue
            if record.created_step >= sim._step_index:
                continue
            override_action = (record.decision_override or {}).get("action", "")
            if override_action in {"decline", "cancel"}:
                released_indexes.add(request.index)
                continue
            if override_action == "hold":
                continue
            if override_action == "delay":
                continue
            if (
                override_action == "confirm"
                and record.scheduled_departure_time_s > sim.time + 1e-9
            ):
                continue
            path_corridors = self._path_for_request(sim, request)
            if not path_corridors or self._blocked(sim, request, path_corridors):
                continue
            resources = self._required_resources(request, path_corridors)
            buckets = [self._bucket_for(resource_id, capacity) for resource_id, capacity in resources]
            internally_ready = bool(buckets) and all(
                bucket.tokens + 1e-9 >= 1.0 for bucket in buckets
            )
            if not internally_ready and override_action not in {"confirm", "delay"}:
                continue

            speed_profile = sim.speed_profile_planner.plan(path_corridors, request.vehicle_type)
            record.path_corridors = list(path_corridors)
            record.speed_profile = speed_profile
            if not override_action:
                sim.request_ledger.set_default(
                    record.request_id,
                    "confirm",
                    current_time_s=sim.time,
                    source="internal:capacity_limited_departure",
                    scheduled_departure_time_s=sim.time,
                )
            drone = sim._release_request_record(record)
            if not drone:
                continue

            for bucket in buckets:
                if bucket.tokens + 1e-9 >= 1.0:
                    bucket.consume()
            delay = max(0.0, float(sim.time) - request.desired_departure_time_s)
            self.released_count += 1
            self.total_ground_delay_s += delay
            self.max_observed_ground_delay_s = max(self.max_observed_ground_delay_s, delay)
            released_indexes.add(request.index)

        if released_indexes:
            self.pending = [request for request in self.pending if request.index not in released_indexes]

    def _sorted_pending(self) -> list[MeteredDepartureRequest]:
        if self.queue_policy == "fifo":
            return sorted(self.pending, key=lambda req: (req.desired_departure_time_s, req.index))
        return sorted(
            self.pending,
            key=lambda req: (-req.priority_rank, req.desired_departure_time_s, req.index),
        )

    def _path_for_request(self, sim, request: MeteredDepartureRequest) -> list:
        if request.path_corridors:
            return list(request.path_corridors)
        path_nodes = sim.network.find_path(
            request.start_node,
            request.end_node,
            vehicle_type=request.vehicle_type,
            current_time=sim.time,
            avoid_closed=True,
        )
        return sim.network.nodes_to_corridors(path_nodes) if path_nodes else []

    def _blocked(self, sim, request: MeteredDepartureRequest, path_corridors: list) -> bool:
        if request.start_node.is_temporarily_closed(sim.time) or request.end_node.is_temporarily_closed(sim.time):
            return True
        return any(corridor.is_temporarily_closed(sim.time) for corridor in path_corridors)

    def _required_resources(self, request: MeteredDepartureRequest, path_corridors: list) -> list[tuple[str, float]]:
        scope = self.capacity_scope
        resources: list[tuple[str, float]] = []
        route_key = self._route_key(request)
        origin_key = request.start_node.node_id
        destination_key = request.end_node.node_id

        if scope == "origin":
            resources.append((f"origin:{origin_key}", self._origin_capacity(request.start_node)))
            return _positive_resources(resources)

        if scope == "route":
            resources.append((f"route:{route_key}", self._route_capacity(request)))
            return _positive_resources(resources)

        resources.append((f"route:{route_key}", self._route_capacity(request)))

        if scope == "resource_path":
            resources.append((f"origin:{origin_key}", self._origin_capacity(request.start_node)))
            resources.append((f"destination:{destination_key}", self._destination_capacity(request.end_node)))
            for corridor in path_corridors:
                resources.append((f"corridor:{corridor.corridor_id}", self._corridor_capacity(corridor)))
            resources.extend(self._explicit_path_node_resources(path_corridors))
            return _positive_resources(resources)

        explicit_origin = self._lookup_capacity(self.origin_capacity_per_hour, request.start_node, "node_id")
        if explicit_origin is not None:
            resources.append((f"origin:{origin_key}", explicit_origin))
        explicit_destination = self._lookup_capacity(self.destination_capacity_per_hour, request.end_node, "node_id")
        if explicit_destination is not None:
            resources.append((f"destination:{destination_key}", explicit_destination))
        for corridor in path_corridors:
            corridor_key = corridor.corridor_id
            explicit_corridor = self._lookup_capacity(self.corridor_capacity_per_hour, corridor, "corridor_id")
            runtime_corridor = getattr(corridor, "aci_capacity_per_hour", None)
            if runtime_corridor is not None:
                resources.append((f"corridor:{corridor_key}", float(runtime_corridor)))
            elif explicit_corridor is not None:
                resources.append((f"corridor:{corridor_key}", explicit_corridor))
        resources.extend(self._explicit_path_node_resources(path_corridors))
        return _positive_resources(resources)

    def _explicit_path_node_resources(self, path_corridors: list) -> list[tuple[str, float]]:
        """Node buckets for route_bottleneck and resource_path: only mapped nodes.

        Unlike origin, destination and corridors, nodes get no
        default_capacity_per_hour fallback: a node the map does not name adds
        no constraint, so leaving the map unset meters exactly as before.
        Consecutive corridors share their joining node; it is listed once so
        one departure takes one token from it, not one per corridor end.
        """
        resources: list[tuple[str, float]] = []
        seen: set[str] = set()
        for corridor in path_corridors:
            for node in (corridor.start_node, corridor.end_node):
                node_key = str(node.node_id)
                if node_key in seen:
                    continue
                seen.add(node_key)
                explicit_node = self._lookup_capacity(self.node_capacity_per_hour, node, "node_id")
                if explicit_node is not None:
                    resources.append((f"node:{node_key}", explicit_node))
        return resources

    def _route_key(self, request: MeteredDepartureRequest) -> str:
        return (
            request.route_id
            or f"{_public_node_id(request.start_node)}->{_public_node_id(request.end_node)}"
        )

    def _route_capacity(self, request: MeteredDepartureRequest) -> float:
        candidates = [
            request.route_id,
            f"{_public_node_id(request.start_node)}->{_public_node_id(request.end_node)}",
        ]
        for key in candidates:
            if key and str(key) in self.route_capacity_per_hour:
                return self.route_capacity_per_hour[str(key)]
        return self.default_capacity_per_hour

    def _origin_capacity(self, node) -> float:
        value = self._lookup_capacity(self.origin_capacity_per_hour, node, "node_id")
        return self.default_capacity_per_hour if value is None else value

    def _destination_capacity(self, node) -> float:
        value = self._lookup_capacity(self.destination_capacity_per_hour, node, "node_id")
        return self.default_capacity_per_hour if value is None else value

    def _corridor_capacity(self, corridor) -> float:
        runtime_value = getattr(corridor, "aci_capacity_per_hour", None)
        if runtime_value is not None:
            return float(runtime_value)
        value = self._lookup_capacity(self.corridor_capacity_per_hour, corridor, "corridor_id")
        return self.default_capacity_per_hour if value is None else value

    @staticmethod
    def _lookup_capacity(mapping: dict, obj, internal_attr: str):
        key = str(getattr(obj, internal_attr, obj) or "")
        if key and key in mapping:
            return mapping[key]
        return None

    def _bucket_for(self, resource_id: str, capacity_per_hour: float) -> CapacityBucket:
        resource_id = str(resource_id)
        capacity_per_hour = max(0.0, float(capacity_per_hour))
        bucket = self.buckets.get(resource_id)
        if bucket is None:
            initial_tokens = max(1.0, capacity_per_hour * self.burst_window_s / 3600.0) if self.initial_bucket_fill else 0.0
            bucket = CapacityBucket(
                resource_id=resource_id,
                capacity_per_hour=capacity_per_hour,
                burst_window_s=self.burst_window_s,
                tokens=initial_tokens,
            )
            self.buckets[resource_id] = bucket
            return bucket
        bucket.capacity_per_hour = capacity_per_hour
        bucket.burst_window_s = self.burst_window_s
        bucket.tokens = min(bucket.tokens, bucket.burst_cap)
        return bucket

    def _expire_old_requests(self, sim) -> None:
        if not self.reject_after_max_delay:
            return
        kept = []
        for request in self.pending:
            if float(sim.time) - request.desired_departure_time_s > self.max_ground_delay + 1e-9:
                record = sim.request_ledger.require(request.request_id)
                sim.request_ledger.set_default(
                    record.request_id,
                    "decline",
                    current_time_s=sim.time,
                    source="internal:capacity_limited_departure",
                    reason="ground-delay budget exhausted",
                )
                self.expired_count += 1
            else:
                kept.append(request)
        self.pending = kept


def _public_node_id(node) -> str:
    return str(node.node_id)


def _positive_resources(resources: list[tuple[str, float]]) -> list[tuple[str, float]]:
    return [(resource_id, capacity) for resource_id, capacity in resources if float(capacity) > 0.0]


def _float(value, default: float) -> float:
    if value is None or value == "":
        return float(default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _optional_int(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"0", "false", "no", "off"}:
        return False
    if text in {"1", "true", "yes", "on"}:
        return True
    return bool(value)


def _parse_capacity_map(raw) -> dict[str, float]:
    if raw is None:
        return {}
    if isinstance(raw, str) and not raw.strip():
        return {}
    if isinstance(raw, dict):
        return {
            str(key).strip(): float(value)
            for key, value in raw.items()
            if str(key).strip() and value is not None and value != ""
        }
    if isinstance(raw, (list, tuple, set)):
        result: dict[str, float] = {}
        for item in raw:
            result.update(_parse_capacity_map(item))
        return result

    result: dict[str, float] = {}
    for token in str(raw).replace(";", ",").split(","):
        token = token.strip()
        if not token:
            continue
        if "=" in token:
            key, value = token.split("=", 1)
        elif ":" in token:
            key, value = token.split(":", 1)
        else:
            continue
        key = key.strip()
        try:
            result[key] = float(value.strip())
        except ValueError:
            continue
    return result
