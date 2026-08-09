from __future__ import annotations

import bisect
from dataclasses import dataclass
import time

# The proxy object itself, not the module: ``active`` is a stable proxy whose
# ROOT is swapped by ``activate_simulation_config``, so a module-level binding
# keeps observing later activations. It is only the fallback for a scheduler
# built without an explicit settings view.
from loft.config.settings import active as active_settings
from loft.core.arrival import generate_arrival_times
from loft.core.rng import DEMAND, active_random_streams, preflight_search_rng
from loft.models import (
    VEHICLE_TYPE_FIXED_WING,
    VEHICLE_TYPE_HYBRID,
    VEHICLE_TYPE_QUADROTOR,
    normalize_vehicle_type,
)
from loft.mission.speed_profile import RouteSpeedProfilePlanner
from loft.netops.travel_time import (
    endpoint_terminal_zone,
    interface_traversal_hold_s,
    terminal_resource_id,
)


BUILT_IN_VEHICLE_TYPES = (
    VEHICLE_TYPE_QUADROTOR,
    VEHICLE_TYPE_FIXED_WING,
    VEHICLE_TYPE_HYBRID,
)


@dataclass
class ScheduledFlight:
    """A pre-flight 4D plan generated before the simulation clock runs."""

    desired_departure_time_s: float
    departure_time_s: float
    start_node: object
    end_node: object
    path_corridors: list
    reservations: list[dict]
    speed_profile: list[dict]
    vehicle_type: str = "quadrotor"
    priority_class: str = "regular"
    priority_rank: int = 0
    service_class: str = ""
    route_id: str = ""
    # Identity of the demand flow that generated this flight, so schedule
    # output can be grouped by flow even when several flows share one route.
    demand_id: str = ""
    request_index: int = -1
    request_id: str = ""


class Preflight4DScheduler:
    """Greedy space-time scheduler for FAA UAM ConOps-aligned pre-flight deconfliction.

    This is intentionally lightweight: it does not solve a global MILP, but it
    converts a batch of route requests into departure times that avoid corridor
    and controlled-node time-window conflicts. It is a useful bridge between
    the current responsive traffic logic and a future full strategic optimizer.
    """

    def __init__(
        self,
        network,
        od_pairs,
        *,
        separation_time: float = 20.0,
        node_separation_time: float = 10.0,
        departure_search_step: float = 1.0,
        max_departure_delay: float = 900.0,
        vehicle_type: str = "quadrotor",
        vehicle_types=None,
        priority_vehicle_type: str | None = None,
        priority_node_ids=None,
        medical_priority_od_node_ids=None,
        settings=None,
        random_streams=None,
    ):
        self.network = network
        self.od_pairs = list(od_pairs)
        # The run's named random streams. The scheduler draws only from
        # ``demand`` (arrival times and route choice); its booking-order search
        # deliberately keeps a separate seed, see ``preflight_search_rng``.
        # Passed rather than reached for, on the same argument as ``settings``
        # below: two schedulers in one process must not share one stream.
        self.random_streams = (
            active_random_streams() if random_streams is None else random_streams
        )
        # The runtime configuration view this scheduler reads. It supplies the
        # nominal cruise speed used when a corridor carries no speed of its
        # own; that used to be read from the process-global ``settings.active``
        # at estimate time, which made a scheduler's traversal estimates depend
        # on whichever scenario was activated last rather than on the
        # simulation that built it. Store the VIEW, not the extracted number:
        # the previous read was late-bound, so a config activated between
        # construction and use was observed, and freezing the value here would
        # be a behaviour change.
        self.settings = active_settings if settings is None else settings
        self.separation_time = max(0.0, float(separation_time))
        self.node_separation_time = max(0.0, float(node_separation_time))
        # The floor this line was silently rewriting to is now the authored
        # minimum as well -- _STRATEGIC_NUMERIC_RULES["departure_search_step"]
        # is 0.1, where the validator used to accept anything positive and let
        # 0.05 through to be run as 0.1. So the clamp can bind only for a caller
        # that constructs the scheduler directly, never passing through the
        # input boundary. It stays because of what it prevents there: the value
        # is a loop increment (``candidate += self.departure_search_step`` in
        # the departure search, and the release advance in the DCB-opt path).
        # clamp-ok: a non-positive step does not schedule differently, it never
        # returns.
        self.departure_search_step = max(0.1, float(departure_search_step))
        self.max_departure_delay = max(0.0, float(max_departure_delay))
        self.vehicle_type = normalize_vehicle_type(vehicle_type)
        self.vehicle_types = tuple(
            normalize_vehicle_type(vehicle_type)
            for vehicle_type in (vehicle_types or BUILT_IN_VEHICLE_TYPES)
        )
        self.regular_vehicle_type = self.vehicle_type
        self.priority_vehicle_type = normalize_vehicle_type(priority_vehicle_type or VEHICLE_TYPE_HYBRID)
        self.priority_node_ids = {
            str(node_id).strip()
            for node_id in (priority_node_ids or [])
            if str(node_id).strip()
        }
        self.medical_priority_od_node_ids = {
            str(node_id).strip()
            for node_id in (medical_priority_od_node_ids or [])
            if str(node_id).strip()
        }
        self.reservations_by_resource: dict[str, list[tuple[float, float]]] = {}
        self.speed_profile_planner = RouteSpeedProfilePlanner()
        self._path_cache: dict[tuple[str, str, str], tuple] = {}
        self._speed_profile_cache: dict[tuple[str, tuple[str, ...]], list[dict]] = {}
        self.last_request_count = 0
        self.last_scheduled_count = 0
        self.last_rejected_count = 0
        self.last_priority_request_count = 0
        self.last_priority_scheduled_count = 0
        self.last_generation_time_s = 0.0
        self.last_compute_time_s = 0.0
        self.last_total_ground_delay_s = 0.0
        # Optimizer budget accounting, reported into the result row so a
        # fixed iteration budget against an N-growing search space cannot
        # silently bind at one demand tier and not another.
        self.last_optimize_iterations_used = 0
        self.last_optimize_terminated_by = "not_optimized"
        # The simulation runtime consumes this immutable demand view after
        # booking so every generated request (including rejected ones) can be
        # represented by a stable RequestLedger record.
        self.last_generated_requests: list[dict] = []
        # Final default-decline reason per generated request index.  Keeping
        # this separate from demand generation makes strategic admission caps
        # and planning-window decisions observable in RequestLedger.
        self.last_decline_reasons: dict[int, str] = {}
        self._last_booking_decline_reasons: dict[int, str] = {}

    def build_schedule(
        self,
        *,
        arrival_rate_per_sec: float,
        od_arrival_rates: dict[tuple[str, str], float] | None = None,
        od_demand_streams: list[dict] | None = None,
        route_demand_streams: list[dict] | None = None,
        planning_horizon: float,
        demand_horizon_s: float | None = None,
        simulation_begin_s: float = 0.0,
        max_flights: int | None = None,
        optimize: bool = False,
        optimize_iterations: int = 240,
        optimize_patience: int = 60,
        optimize_seed: int = 20260712,
    ) -> list[ScheduledFlight]:
        """Build the pre-flight 4D schedule.

        ``optimize=False`` books requests in first-come-first-served order
        (priority first, then desired departure): each flight books the
        earliest conflict-free slot given all earlier bookings.

        ``optimize=True`` searches over the BOOKING ORDER with a seeded
        local search (reinsertion moves within equal-priority blocks),
        minimizing (rejected flights, total ground delay) lexicographically.
        The booking rule for a given order is unchanged, so the optimized
        schedule is still conflict-free by construction. The search uses its
        own private RNG and does not touch the global demand streams.
        """
        demand_horizon = (
            float(planning_horizon)
            if demand_horizon_s in {None, ""}
            else float(demand_horizon_s)
        )
        requests = self.generate_requests(
            arrival_rate_per_sec=arrival_rate_per_sec,
            od_arrival_rates=od_arrival_rates,
            od_demand_streams=od_demand_streams,
            route_demand_streams=route_demand_streams,
            planning_horizon=demand_horizon,
            simulation_begin_s=simulation_begin_s,
            # max_flights is an operation decision, never a demand-generation
            # limit.  Every demand instance must remain observable.
            max_flights=None,
        )
        if not requests:
            self.last_compute_time_s = 0.0
            self.last_decline_reasons = {}
            return []

        planning_end = float(planning_horizon)
        requests_in_window = [
            request
            for request in requests
            if float(request["desired_departure"]) < planning_end - 1e-9
        ]
        outside_window = [
            request
            for request in requests
            if float(request["desired_departure"]) >= planning_end - 1e-9
        ]
        outside_reasons = {
            int(request.get("index", -1)):
            "Request lies outside the configured 4D planning horizon"
            for request in outside_window
        }

        requests_in_window.sort(
            key=lambda req: (
                -req["priority_rank"],
                req["desired_departure"],
                req["index"],
            )
        )
        admission_limit = _optional_admission_limit(max_flights)

        compute_started = time.perf_counter()
        scheduled, total_delay, rejected = self._book_in_order(
            requests_in_window,
            max_scheduled=admission_limit,
        )
        final_booking_reasons = dict(self._last_booking_decline_reasons)

        # A fixed iteration budget against a search space that grows with the
        # request count is a silent quality knob unless the run says what it
        # spent. Both counters are reported so a sweep cannot hide a search
        # that ran out of budget at one demand tier and not another.
        self.last_optimize_iterations_used = 0
        self.last_optimize_terminated_by = "not_optimized"
        if optimize and len(requests_in_window) > 1:
            budget = max(0, int(optimize_iterations))
            rng = preflight_search_rng(optimize_seed, len(requests_in_window))
            best_order = list(requests_in_window)
            best_score = self._booking_score(rejected, total_delay)
            no_improvement = 0
            self.last_optimize_terminated_by = "budget" if budget else "patience"
            for iteration in range(budget):
                self.last_optimize_iterations_used = iteration + 1
                candidate_order = self._perturb_order(best_order, rng)
                candidate_sched, candidate_delay, candidate_rejected = self._book_in_order(
                    candidate_order,
                    max_scheduled=admission_limit,
                )
                candidate_score = self._booking_score(candidate_rejected, candidate_delay)
                if candidate_score < best_score:
                    best_order = candidate_order
                    best_score = candidate_score
                    scheduled = candidate_sched
                    no_improvement = 0
                else:
                    no_improvement += 1
                    if no_improvement >= max(1, int(optimize_patience)):
                        self.last_optimize_terminated_by = "patience"
                        break
            # Re-book the winning order so reservations_by_resource reflects
            # the returned schedule (the last trial may have lost).
            scheduled, total_delay, rejected = self._book_in_order(
                best_order,
                max_scheduled=admission_limit,
            )
            final_booking_reasons = dict(self._last_booking_decline_reasons)
        self.last_compute_time_s = time.perf_counter() - compute_started

        scheduled.sort(key=lambda flight: (flight.departure_time_s, -flight.priority_rank, flight.desired_departure_time_s))
        self.last_scheduled_count = len(scheduled)
        self.last_priority_scheduled_count = sum(1 for flight in scheduled if flight.priority_rank > 0)
        self.last_rejected_count = max(0, self.last_request_count - len(scheduled))
        self.last_decline_reasons = {**outside_reasons, **final_booking_reasons}
        self.last_total_ground_delay_s = total_delay
        return scheduled

    def generate_requests(
        self,
        *,
        arrival_rate_per_sec: float,
        od_arrival_rates: dict[tuple[str, str], float] | None = None,
        od_demand_streams: list[dict] | None = None,
        route_demand_streams: list[dict] | None = None,
        planning_horizon: float,
        simulation_begin_s: float = 0.0,
        max_flights: int | None = None,
    ) -> list[dict]:
        """Generate the demand request list without booking anything.

        Shared by the pre-flight batch scheduler and the rolling-horizon
        online variant so both consume identical demand instances.

        ``max_flights`` is accepted for call-site compatibility but is
        intentionally ignored here.  It is a strategic admission cap applied
        during booking, not permission to delete demand before RequestLedger
        can observe it.
        """
        generation_started = time.perf_counter()
        route_requests = self._route_stream_requests(route_demand_streams or [], planning_horizon, simulation_begin_s)
        od_requests: list[dict] = []
        if self.od_pairs:
            od_requests = self._od_stream_requests(od_demand_streams or [], planning_horizon, simulation_begin_s, None)
            if not od_requests:
                od_requests = self._od_rate_requests(od_arrival_rates or {}, planning_horizon, simulation_begin_s, None)
            if not od_requests and not route_requests:
                od_requests = self._aggregate_uniform_requests(
                    arrival_rate_per_sec,
                    planning_horizon,
                    simulation_begin_s,
                    None,
                )

        requests = route_requests + od_requests
        if not requests:
            self.last_generated_requests = []
            self.last_request_count = 0
            self.last_priority_request_count = 0
            self.last_generation_time_s = time.perf_counter() - generation_started
            return []
        for index, request in enumerate(requests):
            request["index"] = index
            request["request_id"] = f"Q4D{index + 1}"
        # Keep the generated order independent from the booking-order sort in
        # build_schedule().  The request dictionaries intentionally retain
        # their node/corridor references for runtime execution.
        self.last_generated_requests = list(requests)
        self.last_request_count = len(requests)
        self.last_priority_request_count = sum(1 for req in requests if req["priority_rank"] > 0)
        self.last_generation_time_s = time.perf_counter() - generation_started
        return requests

    def _book_in_order(
        self,
        requests: list[dict],
        *,
        base_reservations: dict[str, list[tuple[float, float]]] | None = None,
        floor_s: float | None = None,
        max_scheduled: int | None = None,
    ):
        """Book *requests* in list order against a fresh reservation ledger.

        ``base_reservations`` seeds the ledger with immutable committed
        reservations (rolling-horizon replans); ``floor_s`` forbids planned
        departures before the current simulation time.

        Returns ``(scheduled, total_ground_delay_s, rejected_count)``.
        """
        self.reservations_by_resource = (
            {resource: list(windows) for resource, windows in base_reservations.items()}
            if base_reservations
            else {}
        )
        scheduled: list[ScheduledFlight] = []
        total_delay = 0.0
        rejected = 0
        decline_reasons: dict[int, str] = {}

        for request in requests:
            request_index = int(request.get("index", -1))
            if max_scheduled is not None and len(scheduled) >= max_scheduled:
                rejected += 1
                decline_reasons[request_index] = (
                    f"Strategic admission cap max_flights={max_scheduled} reached"
                )
                continue
            desired_departure = request["desired_departure"]
            start_node = request["start_node"]
            end_node = request["end_node"]
            vehicle_type = request["vehicle_type"]
            path_corridors = request.get("path_corridors") or self._path_corridors(
                start_node, end_node, vehicle_type
            )
            if not path_corridors:
                rejected += 1
                decline_reasons[request_index] = "No routable 4D path"
                continue
            speed_profile = self._speed_profile(path_corridors, vehicle_type)

            planned_departure, reservations = self._earliest_feasible_departure(
                desired_departure,
                path_corridors,
                speed_profile,
                floor_s=floor_s,
            )
            if planned_departure is None:
                rejected += 1
                decline_reasons[request_index] = (
                    "No conflict-free 4D plan within the configured delay budget"
                )
                continue

            self._reserve(reservations)
            total_delay += max(0.0, planned_departure - desired_departure)
            scheduled.append(
                ScheduledFlight(
                    desired_departure_time_s=desired_departure,
                    departure_time_s=planned_departure,
                    start_node=start_node,
                    end_node=end_node,
                    path_corridors=path_corridors,
                    reservations=reservations,
                    speed_profile=speed_profile,
                    vehicle_type=vehicle_type,
                    priority_class=request["priority_class"],
                    priority_rank=request["priority_rank"],
                    service_class=request.get("service_class", ""),
                    route_id=request.get("route_id", ""),
                    demand_id=str(request.get("demand_id", "") or ""),
                    request_index=int(request.get("index", -1)),
                    request_id=str(request.get("request_id", "") or ""),
                )
            )

        self._last_booking_decline_reasons = decline_reasons
        return scheduled, total_delay, rejected

    def _booking_score(self, rejected: int, total_delay_s: float):
        """Comparable objective for one booking pass (lower is better).

        The base 4D engine minimizes rejections lexicographically before
        total ground delay. Subclasses may extend the second component (the
        booking state from the just-completed ``_book_in_order`` pass is
        available on ``self`` when this is called).
        """
        return (rejected, total_delay_s)

    @staticmethod
    def _perturb_order(order: list[dict], rng) -> list[dict]:
        """Reinsertion move constrained to the request's equal-priority block."""
        candidate = list(order)
        source = rng.randrange(len(candidate))
        priority = candidate[source]["priority_rank"]
        block = [i for i, req in enumerate(candidate) if req["priority_rank"] == priority]
        if len(block) < 2:
            return candidate
        request = candidate.pop(source)
        block_positions = [i for i in block if i != source]
        target = rng.choice(block_positions)
        if target > source:
            target -= 1
        candidate.insert(target, request)
        return candidate

    def _aggregate_uniform_requests(
        self,
        arrival_rate_per_sec: float,
        planning_horizon: float,
        simulation_begin_s: float,
        max_flights: int | None,
    ) -> list[dict]:
        if arrival_rate_per_sec <= 0.0:
            return []

        request_count = self._request_count(arrival_rate_per_sec, planning_horizon, max_flights)
        request_interval_s = 1.0 / float(arrival_rate_per_sec)
        requests = []
        for index in range(request_count):
            desired_departure = float(simulation_begin_s) + index * request_interval_s
            if desired_departure >= planning_horizon:
                break
            start_node, end_node = self.od_pairs[index % len(self.od_pairs)]
            requests.append(self._request(index, desired_departure, start_node, end_node))
        return requests

    def _od_rate_requests(
        self,
        od_arrival_rates: dict[tuple[str, str], float],
        planning_horizon: float,
        simulation_begin_s: float,
        max_flights: int | None,
    ) -> list[dict]:
        if not od_arrival_rates:
            return []

        node_by_id = {_public_node_id(node): node for pair in self.od_pairs for node in pair}
        requests = []
        request_index = 0
        for (origin_id, destination_id), arrival_rate_per_sec in od_arrival_rates.items():
            if float(arrival_rate_per_sec) <= 0.0:
                continue
            start_node = node_by_id.get(str(origin_id))
            end_node = node_by_id.get(str(destination_id))
            if start_node is None or end_node is None or (start_node, end_node) not in self.od_pairs:
                continue
            stream = {
                "arrival_model": "poisson",
                "arrival_rate": float(arrival_rate_per_sec),
                "begin": float(simulation_begin_s),
                "end": planning_horizon,
            }
            for departure_time in generate_arrival_times(
                stream,
                planning_horizon,
                simulation_begin_s=simulation_begin_s,
                rng=self.random_streams.numpy(DEMAND),
            ):
                requests.append(self._request(request_index, departure_time, start_node, end_node))
                request_index += 1
        if max_flights is not None and int(max_flights) > 0:
            requests.sort(key=lambda req: (req["desired_departure"], req["index"]))
            return requests[: int(max_flights)]
        return requests

    def _od_stream_requests(
        self,
        od_demand_streams: list[dict],
        planning_horizon: float,
        simulation_begin_s: float,
        max_flights: int | None,
    ) -> list[dict]:
        if not od_demand_streams:
            return []

        node_by_id = {_public_node_id(node): node for pair in self.od_pairs for node in pair}
        requests = []
        request_index = 0
        for stream in od_demand_streams:
            start_node = node_by_id.get(str(stream.get("origin", "")))
            end_node = node_by_id.get(str(stream.get("destination", "")))
            if start_node is None or end_node is None or (start_node, end_node) not in self.od_pairs:
                continue

            priority_rank = self._stream_priority_rank(stream, start_node, end_node)
            raw_vehicle_type = str(stream.get("vehicle_type", "") or "").strip()
            vehicle_type = normalize_vehicle_type(raw_vehicle_type) if raw_vehicle_type else None
            priority_class = str(stream.get("priority_class", "") or "").strip() or None
            service_class = str(stream.get("service_class", "") or "").strip()
            demand_id = str(stream.get("flow_id", "") or "").strip()
            for departure_time in generate_arrival_times(
                stream,
                planning_horizon,
                simulation_begin_s=simulation_begin_s,
                rng=self.random_streams.numpy(DEMAND),
            ):
                request = self._request(
                    request_index,
                    departure_time,
                    start_node,
                    end_node,
                    vehicle_type=vehicle_type,
                    priority_rank=priority_rank,
                    priority_class=priority_class,
                    service_class=service_class,
                    demand_id=demand_id,
                )
                route = self._choose_stream_route(stream)
                if route is not None:
                    request["path_corridors"] = list(route.corridors)
                    request["route_id"] = str(getattr(route, "route_id", "") or "")
                requests.append(request)
                request_index += 1
        if max_flights is not None and int(max_flights) > 0:
            requests.sort(key=lambda req: (req["desired_departure"], req["index"]))
            return requests[: int(max_flights)]
        return requests

    def _route_stream_requests(
        self,
        route_demand_streams: list[dict],
        planning_horizon: float,
        simulation_begin_s: float,
    ) -> list[dict]:
        """Generate flight requests that follow user-defined routes.

        Unlike OD streams, each request carries the route's explicit corridor
        chain, so the scheduler skips shortest-path routing for it.
        """
        if not route_demand_streams:
            return []

        requests = []
        request_index = 0
        for stream in route_demand_streams:
            route = stream.get("route")
            if route is None or not getattr(route, "corridors", None):
                continue
            start_node = route.start_node
            end_node = route.end_node

            priority_rank = self._stream_priority_rank(stream, start_node, end_node)
            raw_vehicle_type = str(stream.get("vehicle_type", "") or "").strip()
            vehicle_type = normalize_vehicle_type(raw_vehicle_type) if raw_vehicle_type else None
            priority_class = str(stream.get("priority_class", "") or "").strip() or None
            service_class = str(stream.get("service_class", "") or "").strip()
            demand_id = str(stream.get("flow_id", "") or "").strip()

            for departure_time in generate_arrival_times(
                stream,
                planning_horizon,
                simulation_begin_s=simulation_begin_s,
                rng=self.random_streams.numpy(DEMAND),
            ):
                request = self._request(
                    request_index,
                    departure_time,
                    start_node,
                    end_node,
                    vehicle_type=vehicle_type,
                    priority_rank=priority_rank,
                    priority_class=priority_class,
                    service_class=service_class,
                    demand_id=demand_id,
                )
                request["path_corridors"] = list(route.corridors)
                request["route_id"] = str(getattr(route, "route_id", "") or "")
                requests.append(request)
                request_index += 1
        return requests

    def _choose_stream_route(self, stream):
        """Weighted route draw for a multi-route demand flow.

        No longer a ``staticmethod``: route choice is part of the demand
        process and must draw from this scheduler's ``demand`` stream, which
        only the instance knows.
        """
        choices = list(stream.get("_route_choices", []) or [])
        if not choices:
            return None
        routes = [route for route, _weight in choices]
        weights = [max(0.0, float(weight)) for _route, weight in choices]
        if sum(weights) <= 0.0:
            weights = [1.0 for _route in routes]
        return self.random_streams.python(DEMAND).choices(routes, weights=weights, k=1)[0]

    def _request(
        self,
        index: int,
        desired_departure: float,
        start_node,
        end_node,
        *,
        vehicle_type: str | None = None,
        priority_rank: int | None = None,
        priority_class: str | None = None,
        service_class: str = "",
        demand_id: str = "",
    ) -> dict:
        if priority_rank is None:
            priority_rank = self._request_priority_rank(start_node, end_node)
        vehicle_type = normalize_vehicle_type(vehicle_type) if vehicle_type else self._select_vehicle_type(priority_rank)
        return {
            "index": index,
            "desired_departure": desired_departure,
            "start_node": start_node,
            "end_node": end_node,
            "vehicle_type": vehicle_type,
            "priority_rank": priority_rank,
            "priority_class": priority_class or ("medical" if priority_rank > 0 else "regular"),
            "service_class": str(service_class or ""),
            # Originating demand flow (blank for the aggregate fallback demand).
            "demand_id": str(demand_id or ""),
        }

    def _stream_priority_rank(self, stream: dict, start_node, end_node) -> int:
        raw_rank = stream.get("priority_rank", "")
        if raw_rank not in {"", None}:
            try:
                return max(0, int(float(raw_rank)))
            except (TypeError, ValueError):
                return 0
        return self._request_priority_rank(start_node, end_node)

    def _select_vehicle_type(self, priority_rank: int) -> str:
        return self.priority_vehicle_type if priority_rank > 0 else self.regular_vehicle_type

    def _request_priority_rank(self, start_node, end_node) -> int:
        endpoints = {_public_node_id(start_node), _public_node_id(end_node)}
        if self.medical_priority_od_node_ids:
            return 1 if endpoints == self.medical_priority_od_node_ids else 0
        if not self.priority_node_ids:
            return 0
        return 1 if endpoints & self.priority_node_ids else 0

    def _request_count(
        self,
        arrival_rate_per_sec: float,
        planning_horizon: float,
        max_flights: int | None,
    ) -> int:
        if max_flights is not None and int(max_flights) > 0:
            return int(max_flights)
        return max(0, int(float(arrival_rate_per_sec) * float(planning_horizon)))

    def _path_corridors(self, start_node, end_node, vehicle_type=None) -> list:
        effective_vehicle_type = vehicle_type or self.vehicle_type
        key = (
            _public_node_id(start_node),
            _public_node_id(end_node),
            normalize_vehicle_type(effective_vehicle_type),
        )
        cached = self._path_cache.get(key)
        if cached is not None:
            return list(cached)

        path_nodes = self.network.find_path(
            start_node,
            end_node,
            vehicle_type=effective_vehicle_type,
        )
        if not path_nodes:
            return []
        corridors = tuple(self.network.nodes_to_corridors(path_nodes))
        self._path_cache[key] = corridors
        return list(corridors)

    def _speed_profile(self, path_corridors: list, vehicle_type: str) -> list[dict]:
        key = (
            normalize_vehicle_type(vehicle_type),
            tuple(str(getattr(corridor, "corridor_id", "")) for corridor in path_corridors),
        )
        cached = self._speed_profile_cache.get(key)
        if cached is None:
            cached = self.speed_profile_planner.plan(path_corridors, vehicle_type)
            self._speed_profile_cache[key] = cached
        return self._copy_speed_profile(cached)

    @staticmethod
    def _copy_speed_profile(speed_profile: list[dict]) -> list[dict]:
        rows = []
        for row in speed_profile:
            copied = dict(row)
            if "points" in copied:
                copied["points"] = list(copied["points"])
            rows.append(copied)
        return rows

    def _earliest_feasible_departure(
        self,
        desired_departure: float,
        path_corridors: list,
        speed_profile: list[dict],
        floor_s: float | None = None,
    ):
        candidate = max(0.0, float(desired_departure))
        # The ground-delay budget always counts from the desired departure,
        # even when the search floor (current time in a rolling replan) is later.
        deadline = candidate + self.max_departure_delay
        if floor_s is not None:
            candidate = max(candidate, float(floor_s))

        while candidate <= deadline + 1e-9:
            reservations = self._route_reservations(path_corridors, candidate, speed_profile)
            if self._is_feasible(reservations):
                return candidate, reservations
            candidate += self.departure_search_step

        return None, []

    def _route_reservations(
        self,
        path_corridors: list,
        departure_time_s: float,
        speed_profile: list[dict] | None = None,
    ) -> list[dict]:
        reservations = []
        cursor = float(departure_time_s)
        profile_by_corridor = {
            row.get("corridor_id"): row
            for row in (speed_profile or [])
            if row.get("corridor_id")
        }

        last_index = len(path_corridors) - 1
        for corridor_index, corridor in enumerate(path_corridors):
            plan = profile_by_corridor.get(corridor.corridor_id, {})
            duration_s = float(plan.get("duration_s", 0.0))
            if duration_s <= 0.0:
                # clamp-ok: a divisor for a fallback duration when the profile
                # produced none; a corridor with no positive speed has no
                # traversal time to estimate.
                speed_mps = max(
                    0.1,
                    float(
                        getattr(corridor, "speed_mps", None)
                        or self.settings.vehicle.cruise_speed
                    ),
                )
                duration_s = float(corridor.length) / speed_mps
            start_s = cursor
            end_s = cursor + duration_s
            entry_headway_s = self._corridor_entry_headway(corridor, plan, duration_s)
            reservations.append(
                {
                    "resource": f"corridor:{corridor.corridor_id}",
                    "start_s": start_s,
                    "end_s": end_s,
                    "protected_start_s": start_s,
                    "protected_end_s": start_s + entry_headway_s,
                    "corridor_id": corridor.corridor_id,
                }
            )

            endpoint_zones = []
            if corridor_index == 0:
                departure_zone = endpoint_terminal_zone(corridor, "departure")
                if departure_zone is not None:
                    endpoint_zones.append(departure_zone)
            if corridor_index == last_index:
                arrival_zone = endpoint_terminal_zone(corridor, "arrival")
                if arrival_zone is not None:
                    endpoint_zones.append(arrival_zone)

            for terminal_zone in endpoint_zones:
                vertiport_node = terminal_zone.node
                # One movement occupies a pad slot for the climb-limited
                # traversal of the whole interface corridor -- the same hold
                # estimate that calibrates the DCB pad envelope. The plan's
                # nominal-speed duration underestimates steep interfaces, so
                # the realistic corridor clearance time is at least the hold.
                # Departures occupy from corridor entry; arrivals occupy the
                # tail of the traversal, ending at the realistic landing.
                hold_s = interface_traversal_hold_s(corridor, vertiport_node)
                clearance_s = start_s + max(duration_s, hold_s)
                if getattr(terminal_zone, "role", None) == "arrival":
                    occupied = (clearance_s - hold_s, clearance_s)
                else:
                    occupied = (start_s, start_s + hold_s)
                half_window = 0.5 * self._node_window(vertiport_node)
                reservations.append(
                    {
                        "resource": terminal_resource_id(vertiport_node),
                        "start_s": occupied[0],
                        "end_s": occupied[1],
                        "protected_start_s": max(0.0, occupied[0] - half_window),
                        "protected_end_s": occupied[1] + half_window,
                        "node_id": _public_node_id(vertiport_node),
                        "capacity": max(1, int(getattr(vertiport_node, "pad_count", 3) or 3)),
                        "terminal_role": getattr(terminal_zone, "role", None),
                    }
                )

            if corridor.end_node.requires_access_control():
                half_window = 0.5 * self._node_window(corridor.end_node)
                crossing_time_s = end_s
                node_start_s = max(0.0, crossing_time_s - half_window)
                node_end_s = crossing_time_s + half_window
                reservations.append(
                    {
                        "resource": f"node:{_public_node_id(corridor.end_node)}",
                        "start_s": crossing_time_s,
                        "end_s": crossing_time_s,
                        "protected_start_s": node_start_s,
                        "protected_end_s": node_end_s,
                        "node_id": _public_node_id(corridor.end_node),
                    }
                )

            cursor = end_s

        return self._merge_same_flight_terminal_reservations(reservations)

    @staticmethod
    def _merge_same_flight_terminal_reservations(reservations: list[dict]) -> list[dict]:
        """Coalesce touching pad intervals owned by one flight.

        A same-origin/destination loop can have overlapping departure and
        arrival zones for the same node resource. Runtime holds one pad
        continuously through that handoff; the strategic scheduler must not
        count the two role labels as two simultaneous aircraft.
        """
        merged: list[dict] = []
        terminal_by_resource: dict[str, list[dict]] = {}
        for reservation in reservations:
            resource = str(reservation.get("resource", ""))
            if not resource.startswith("vertiport:"):
                merged.append(reservation)
                continue

            start = float(
                reservation.get("protected_start_s", reservation["start_s"])
            )
            end = float(
                reservation.get("protected_end_s", reservation["end_s"])
            )
            candidates = terminal_by_resource.setdefault(resource, [])
            prior = next(
                (
                    item
                    for item in reversed(candidates)
                    if start
                    <= float(item.get("protected_end_s", item["end_s"])) + 1e-9
                    and end
                    >= float(item.get("protected_start_s", item["start_s"])) - 1e-9
                ),
                None,
            )
            if prior is None:
                copy = dict(reservation)
                candidates.append(copy)
                merged.append(copy)
                continue

            prior["start_s"] = min(float(prior["start_s"]), float(reservation["start_s"]))
            prior["end_s"] = max(float(prior["end_s"]), float(reservation["end_s"]))
            prior["protected_start_s"] = min(
                float(prior.get("protected_start_s", prior["start_s"])),
                start,
            )
            prior["protected_end_s"] = max(
                float(prior.get("protected_end_s", prior["end_s"])),
                end,
            )
            roles = {
                role
                for role in (
                    str(prior.get("terminal_role", "") or ""),
                    str(reservation.get("terminal_role", "") or ""),
                )
                if role
            }
            prior["terminal_role"] = "+".join(sorted(roles))

        return merged

    def _corridor_reservation_buffer(self, corridor) -> float:
        tagged_value = getattr(corridor, "reservation_buffer", None)
        if tagged_value is not None:
            return max(0.0, float(tagged_value))
        return self.separation_time

    def _corridor_entry_headway(self, corridor, plan: dict, duration_s: float) -> float:
        """Minimum time spacing between entries to the same directed corridor.

        Corridor occupancy is not exclusive: multiple drones may be inside the
        same corridor when their entries are separated by the configured time
        buffer/headway. Tactical same-corridor following still handles realized
        spacing during execution.
        """
        buffer_s = self._corridor_reservation_buffer(corridor)
        min_headway = getattr(corridor, "min_headway", None)
        if min_headway in {None, ""}:
            return buffer_s

        cruise_speed = float(plan.get("cruise_speed", 0.0) or 0.0)
        if cruise_speed <= 0.0 and duration_s > 1e-9:
            cruise_speed = float(corridor.length) / float(duration_s)
        if cruise_speed <= 0.0:
            # clamp-ok: a divisor; see above.
            cruise_speed = max(
                0.1,
                float(
                    getattr(corridor, "speed_mps", None)
                    or self.settings.vehicle.cruise_speed
                ),
            )
        # clamp-ok: a divisor, the same one guarded four lines above. Newly
        # visible to RULE-9 only because ``cruise_speed`` is a local that
        # reaches the configured cruise speed, which the rule now follows.
        return max(buffer_s, float(min_headway) / max(cruise_speed, 0.1))

    def _node_window(self, node) -> float:
        tagged_value = getattr(node, "node_window", None)
        if tagged_value is not None:
            return max(0.0, float(tagged_value))
        return self.node_separation_time

    def _is_feasible(self, reservations: list[dict]) -> bool:
        # Keep a provisional ledger so two reservations from the same flight
        # cannot overbook one resource before `_reserve` is called.
        provisional: dict[str, list[tuple[float, float]]] = {}
        for reservation in reservations:
            resource = reservation["resource"]
            existing = provisional.setdefault(
                resource, list(self.reservations_by_resource.get(resource, ()))
            )
            start_s = reservation.get("protected_start_s", reservation["start_s"])
            end_s = reservation.get("protected_end_s", reservation["end_s"])
            capacity = max(1, int(reservation.get("capacity", 1) or 1))
            if not self._interval_capacity_available(existing, start_s, end_s, capacity):
                return False
            existing.append((start_s, end_s))
        return True

    @staticmethod
    def _interval_capacity_available(existing, start_s, end_s, capacity) -> bool:
        """Check peak concurrency, not the number of pairwise overlaps.

        With capacity > 1, two disjoint existing intervals can both overlap a
        long candidate without ever being simultaneous.  Counting both would
        reject a feasible pad slot; a small endpoint sweep gives the exact
        maximum concurrency over the candidate interval.
        """
        start_s = float(start_s)
        end_s = float(end_s)
        if end_s <= start_s + 1e-9:
            return True
        events = []
        for other_start_s, other_end_s in existing:
            if start_s < other_end_s and end_s > other_start_s:
                events.append((max(start_s, other_start_s), 1))
                events.append((min(end_s, other_end_s), -1))
        active = 0
        for _time_s, delta in sorted(events, key=lambda item: (item[0], item[1])):
            active += delta
            if active >= capacity:
                return False
        return True

    def _reserve(self, reservations: list[dict]) -> None:
        for reservation in reservations:
            resource = reservation["resource"]
            self.reservations_by_resource.setdefault(resource, []).append(
                (
                    reservation.get("protected_start_s", reservation["start_s"]),
                    reservation.get("protected_end_s", reservation["end_s"]),
                )
            )
            self.reservations_by_resource[resource].sort()


class PreflightDCBScheduler(Preflight4DScheduler):
    """Batch element-centric DCB booking with the shared order optimizer.

    Same announced-ahead framing, demand generation, and seeded local-search
    order optimization as the 4D scheduler; only the admission engine
    differs. A request booked at release ``tau`` contributes one ENTRY at
    ``tau + o_e`` to every capacity-constrained element ``e`` on its path
    (offsets from the shared ETA service), and the booking is feasible iff
    every element's rolling entry-count quota stays satisfied:
    ``N_e([a, a + W_e)) <= q_e`` for all ``a``. No flight-level
    deconfliction, no reservations: residual contention is tactical, exactly
    as in the online DCB. The optimized variant differs from FCFS DCB only
    in the ORDER in which requests commit to the shared entry ledgers.
    """

    def __init__(
        self,
        network,
        od_pairs,
        *,
        element_windows: dict[str, tuple[int, float]],
        smoothing_weight: float = 0.0,
        spread_target_fraction: float = 0.0,
        spread_delay_tolerance_s: float = 0.0,
        **kwargs,
    ):
        super().__init__(network, od_pairs, **kwargs)
        # {element_id: (integer quota, effective window seconds)} exactly as
        # calibrated by DemandCapacityBalancingPolicy.bind_network, so batch
        # and online DCB share one capacity envelope definition.
        self.element_windows = {
            str(element_id): (max(1, int(quota)), max(1e-6, float(window_s)))
            for element_id, (quota, window_s) in dict(element_windows).items()
        }
        # Flow-smoothing objective weight [delay-seconds per unit of squared
        # window utilization]. Zero keeps the objective identical to the 4D
        # optimizer (rejections, then total ground delay). Positive values
        # additionally reward entry patterns that keep each element's rolling
        # window occupancy BELOW its quota: legality is unchanged (the quota
        # stays a hard admission constraint), but among near-equal-delay
        # orders the search prefers the one with fewer quota-saturated
        # windows, i.e. less phase-clustered burst load handed to the
        # tactical layer.
        self.smoothing_weight = max(0.0, float(smoothing_weight or 0.0))
        # Bounded-delay flow spreading (burst smoothing). The ideal uniform
        # headway of an element is W_e / q_e; a request may be held up to
        # ``spread_delay_tolerance_s`` PAST its earliest quota-feasible
        # release to place its entries at least
        # ``spread_target_fraction * (W_e / q_e)`` away from every committed
        # neighbor. Requests in sparse traffic meet the target at zero cost
        # (only bursts pay), the per-request cost is capped by the
        # tolerance, and the quota stays the only hard constraint -- no
        # flight-level reservation is created. Both zero disables spreading.
        self.spread_target_fraction = max(0.0, float(spread_target_fraction or 0.0))
        self.spread_delay_tolerance_s = max(0.0, float(spread_delay_tolerance_s or 0.0))
        self.last_burstiness = 0.0
        self._entry_ledgers: dict[str, list[float]] = {}
        self._offset_cache: dict[tuple[str, ...], list[tuple[str, float, int, float]]] = {}

    # -- admission engine -------------------------------------------------

    def _element_offsets(self, path_corridors, speed_profile):
        """[(element_id, entry offset s, quota, window s)] for constrained elements."""
        from loft.netops.travel_time import estimate_element_etas

        key = tuple(str(getattr(c, "corridor_id", "")) for c in path_corridors)
        cached = self._offset_cache.get(key)
        if cached is not None:
            return cached
        offsets = []
        for eta in estimate_element_etas(path_corridors, 0.0, speed_profile=speed_profile):
            constraint = self.element_windows.get(str(eta.element_id))
            if constraint is None:
                continue
            quota, window_s = constraint
            offsets.append((str(eta.element_id), float(eta.entry_time_s), quota, window_s))
        self._offset_cache[key] = offsets
        return offsets

    @staticmethod
    def _next_fitting_entry(times: list[float], entry_s: float, quota: int, window_s: float) -> float:
        """Smallest ``t >= entry_s`` whose insertion keeps every rolling
        window of ``window_s`` seconds at or below ``quota`` entries."""
        t = float(entry_s)
        eps = 1e-9
        while True:
            i = bisect.bisect_left(times, t)
            # Anchored windows [x, x + W) of committed entries that contain t.
            j = bisect.bisect_right(times, t)
            blocked_until = None
            k = j - 1
            while k >= 0 and times[k] > t - window_s + eps:
                # committed entries in [times[k], times[k] + W), plus t
                span_end = bisect.bisect_left(times, times[k] + window_s - eps)
                if span_end - k >= quota:
                    candidate = times[k] + window_s
                    if blocked_until is None or candidate > blocked_until:
                        blocked_until = candidate
                k -= 1
            if blocked_until is not None:
                t = blocked_until
                continue
            # Window anchored at t itself: committed entries in [t, t + W).
            ahead_end = bisect.bisect_left(times, t + window_s - eps)
            if ahead_end - i >= quota:
                # Too dense ahead of t; the earliest start admitting t must
                # leave fewer than ``quota`` committed entries in its window.
                t = times[i + (ahead_end - i) - quota] + eps
                continue
            return t

    def _booking_burstiness(self) -> float:
        """Sum of squared rolling-window utilizations over all entries.

        For every committed entry, the occupancy of the window it anchors is
        divided by the element quota; squaring emphasizes quota-saturated
        windows (bursts at the capacity limit) over evenly spread flow. This
        is the flow-smoothing surrogate for tactical burden: lower values
        mean lower peak flow-to-capacity ratios at every airspace element.
        """
        total = 0.0
        for element_id, times in self._entry_ledgers.items():
            quota, window_s = self.element_windows[element_id]
            for index, entry in enumerate(times):
                occupancy = bisect.bisect_left(times, entry + window_s - 1e-9) - index
                utilization = occupancy / quota
                total += utilization * utilization
        return total

    def _booking_score(self, rejected: int, total_delay_s: float):
        self.last_burstiness = self._booking_burstiness()
        if self.smoothing_weight <= 0.0:
            return (rejected, total_delay_s)
        return (rejected, total_delay_s + self.smoothing_weight * self.last_burstiness)

    def _earliest_dcb_release(self, desired_departure: float, offsets) -> float | None:
        latest = desired_departure + self.max_departure_delay
        release = float(desired_departure)
        while release <= latest + 1e-9:
            blocked_until = None
            for element_id, offset, quota, window_s in offsets:
                times = self._entry_ledgers.get(element_id)
                if not times:
                    continue
                entry = release + offset
                fitting = self._next_fitting_entry(times, entry, quota, window_s)
                if fitting > entry + 1e-9:
                    candidate = fitting - offset
                    if blocked_until is None or candidate > blocked_until:
                        blocked_until = candidate
            if blocked_until is None:
                return release
            release = max(blocked_until, release + self.departure_search_step)
        return None

    def _quota_feasible(self, release: float, offsets) -> bool:
        for element_id, offset, quota, window_s in offsets:
            times = self._entry_ledgers.get(element_id)
            if not times:
                continue
            entry = release + offset
            if self._next_fitting_entry(times, entry, quota, window_s) > entry + 1e-9:
                return False
        return True

    def _spacing_margin(self, release: float, offsets) -> float:
        """Worst normalized nearest-neighbor spacing across elements.

        1.0 means every entry sits at least one ideal uniform headway
        (W_e / q_e, scaled by the target fraction) from its closest
        committed neighbor; empty ledgers contribute no restriction.
        """
        margin = float("inf")
        for element_id, offset, quota, window_s in offsets:
            times = self._entry_ledgers.get(element_id)
            if not times:
                continue
            target = self.spread_target_fraction * (window_s / quota)
            if target <= 0.0:
                continue
            entry = release + offset
            i = bisect.bisect_left(times, entry)
            spacing = min(
                entry - times[i - 1] if i > 0 else float("inf"),
                times[i] - entry if i < len(times) else float("inf"),
            )
            margin = min(margin, spacing / target)
        return margin

    def _next_quota_release(self, release: float, offsets, latest: float) -> float | None:
        """Smallest quota-feasible release ``>= release`` (None past ``latest``).

        Exact jump search: every blocked element reports when its rolling
        window clears (via ``_next_fitting_entry``), and the release jumps to
        the latest such clearance across elements. No step size involved.
        """
        eps = 1e-9
        release = float(release)
        guard = 0
        while release <= latest + eps:
            guard += 1
            if guard > 100_000:
                return None
            blocked_until = None
            for element_id, offset, quota, window_s in offsets:
                times = self._entry_ledgers.get(element_id)
                if not times:
                    continue
                entry = release + offset
                fitting = self._next_fitting_entry(times, entry, quota, window_s)
                if fitting > entry + eps:
                    candidate = fitting - offset
                    if blocked_until is None or candidate > blocked_until:
                        blocked_until = candidate
            if blocked_until is None:
                return release
            release = blocked_until
        return None

    def _margin_forbidden_intervals(self, offsets, lo: float, hi: float):
        """Margin constraint as release-axis exclusions.

        The entry into element ``e_i`` (at ``release + o_i``) violates the
        spacing target ``g_i = fraction * W_i / q_i`` against a committed
        entry ``s`` iff ``|release + o_i - s| < g_i``, i.e. iff the release
        lies inside the open interval ``(s - o_i - g_i, s - o_i + g_i)``.
        Returns every such interval intersecting ``[lo, hi]`` as
        ``(a, b, center, target)`` with ``center = s - o_i``.
        """
        intervals = []
        for element_id, offset, quota, window_s in offsets:
            times = self._entry_ledgers.get(element_id)
            if not times:
                continue
            target = self.spread_target_fraction * (window_s / quota)
            if target <= 0.0:
                continue
            i0 = bisect.bisect_left(times, lo + offset - target)
            i1 = bisect.bisect_right(times, hi + offset + target)
            for s in times[i0:i1]:
                center = s - offset
                intervals.append((center - target, center + target, center, target))
        return intervals

    def _quota_forbidden_intervals(self, offsets, lo: float, hi: float):
        """Quota constraint as release-axis exclusions.

        Inserting an entry at time ``t`` into an element violates the rolling
        quota iff some window of ``W`` seconds contains ``t`` together with
        ``q`` committed entries, i.e. iff ``t`` lies inside the open interval
        ``(s_last - W, s_first + W)`` spanned by ``q`` consecutive committed
        entries closer than ``W`` apart. Returns the release-axis projections
        intersecting ``[lo, hi]``.
        """
        eps = 1e-9
        out = []
        for element_id, offset, quota, window_s in offsets:
            times = self._entry_ledgers.get(element_id)
            if not times or len(times) < quota:
                continue
            for j in range(len(times) - quota + 1):
                first, last = times[j], times[j + quota - 1]
                if last - first >= window_s - eps:
                    continue
                a = last - window_s - offset
                b = first + window_s - offset
                if b < lo - eps or a > hi + eps:
                    continue
                out.append((a, b))
        return out

    def _spread_release(self, earliest: float, desired_departure: float, offsets) -> float:
        """Burst smoothing: hold a request (within the tolerance) until its
        entries reach the uniform-headway spacing target on every element.

        Exact interval-sweep solver (no search step). The margin constraint
        excludes a known open interval of releases around every committed
        entry (``_margin_forbidden_intervals``); the earliest release outside
        the merged exclusions that is also quota-feasible solves
        ``min { tau : m(tau) >= 1 }`` exactly. When the exclusions cover the
        whole tolerance window, the fallback maximizes the piecewise-linear
        margin ``m`` over quota-feasible candidates: exclusion endpoints,
        crossing points of adjacent margin cones, and quota window-clearance
        times -- the only points where a piecewise-linear min can peak.
        Sparse traffic meets the target immediately (zero added delay); the
        quota remains the hard admission constraint.
        """
        if self.spread_target_fraction <= 0.0 or self.spread_delay_tolerance_s <= 0.0:
            return earliest
        eps = 1e-9
        limit = min(
            earliest + self.spread_delay_tolerance_s,
            desired_departure + self.max_departure_delay,
        )
        if limit < earliest - eps:
            return earliest
        if self._spacing_margin(earliest, offsets) >= 1.0 - eps:
            return earliest

        raw = self._margin_forbidden_intervals(offsets, earliest, limit)
        merged: list[list[float]] = []
        for a, b, _center, _target in sorted(raw):
            if merged and a <= merged[-1][1] + eps:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])

        # Phase 1: earliest quota-feasible release outside every exclusion.
        tau = earliest
        index = 0
        guard = 0
        while tau <= limit + eps and guard < 100_000:
            guard += 1
            while index < len(merged) and merged[index][1] <= tau + eps:
                index += 1
            if index < len(merged) and merged[index][0] < tau - eps:
                tau = merged[index][1]
                continue
            feasible = self._next_quota_release(tau, offsets, limit)
            if feasible is None:
                break
            if feasible > tau + eps:
                tau = feasible
                continue
            if self._spacing_margin(tau, offsets) >= 1.0 - eps:
                return tau
            # Unreachable unless a float boundary disagrees with the interval
            # geometry; the fallback below still returns a valid release.
            break

        # Phase 2 fallback: maximize the margin over candidate releases. The
        # margin is a piecewise-linear min of cones, so over the quota-feasible
        # subset of [earliest, limit] its maximum sits at a cone-pair crossing,
        # a margin-exclusion endpoint, a quota-feasibility boundary, or an
        # endpoint of the tolerance window -- all enumerable.
        candidates = {earliest, limit}
        cones = sorted((center, target) for _a, _b, center, target in raw)
        for a, b, _center, _target in raw:
            candidates.add(a)
            candidates.add(b)
        for p, (c1, g1) in enumerate(cones):
            for c2, g2 in cones[p + 1:]:
                # Peak of min((tau - c1)/g1, (c2 - tau)/g2) between two cones.
                candidates.add((g2 * c1 + g1 * c2) / (g1 + g2))
        for a, b in self._quota_forbidden_intervals(offsets, earliest, limit):
            candidates.add(a)  # right end of a feasible segment
            candidates.add(b)  # left end of the next feasible segment
        best_release = earliest
        best_margin = self._spacing_margin(earliest, offsets)
        for candidate in sorted(candidates):
            if candidate < earliest - eps or candidate > limit + eps:
                continue
            candidate = min(max(candidate, earliest), limit)
            if not self._quota_feasible(candidate, offsets):
                candidate = self._next_quota_release(candidate, offsets, limit)
                if candidate is None:
                    continue
            margin = self._spacing_margin(candidate, offsets)
            if margin > best_margin + 1e-9:
                best_margin = margin
                best_release = candidate
        return best_release

    # -- booking (same loop contract as the 4D engine) ---------------------

    def _book_in_order(
        self,
        requests: list[dict],
        *,
        base_reservations=None,
        floor_s: float | None = None,
        max_scheduled: int | None = None,
    ):
        del base_reservations  # rolling-horizon replans do not apply to batch DCB
        self.reservations_by_resource = {}
        self._entry_ledgers = {}
        scheduled: list[ScheduledFlight] = []
        total_delay = 0.0
        rejected = 0
        decline_reasons: dict[int, str] = {}

        for request in requests:
            request_index = int(request.get("index", -1))
            if max_scheduled is not None and len(scheduled) >= max_scheduled:
                rejected += 1
                decline_reasons[request_index] = (
                    f"Strategic admission cap max_flights={max_scheduled} reached"
                )
                continue
            desired_departure = float(request["desired_departure"])
            if floor_s is not None:
                desired_departure = max(desired_departure, float(floor_s))
            start_node = request["start_node"]
            end_node = request["end_node"]
            vehicle_type = request["vehicle_type"]
            path_corridors = request.get("path_corridors") or self._path_corridors(
                start_node, end_node, vehicle_type
            )
            if not path_corridors:
                rejected += 1
                decline_reasons[request_index] = "No routable path"
                continue
            speed_profile = self._speed_profile(path_corridors, vehicle_type)

            offsets = self._element_offsets(path_corridors, speed_profile)
            release = self._earliest_dcb_release(desired_departure, offsets)
            if release is None:
                rejected += 1
                decline_reasons[request_index] = (
                    "No capacity-feasible release within the configured delay budget"
                )
                continue
            release = self._spread_release(release, desired_departure, offsets)

            for element_id, offset, _quota, _window_s in offsets:
                bisect.insort(
                    self._entry_ledgers.setdefault(element_id, []), release + offset
                )
            total_delay += max(0.0, release - float(request["desired_departure"]))
            scheduled.append(
                ScheduledFlight(
                    desired_departure_time_s=float(request["desired_departure"]),
                    departure_time_s=release,
                    start_node=start_node,
                    end_node=end_node,
                    path_corridors=path_corridors,
                    # Element-centric semantics: no flight-level reservations;
                    # residual contention is handled tactically.
                    reservations=[],
                    speed_profile=speed_profile,
                    vehicle_type=vehicle_type,
                    priority_class=request["priority_class"],
                    priority_rank=request["priority_rank"],
                    service_class=request.get("service_class", ""),
                    route_id=request.get("route_id", ""),
                    demand_id=str(request.get("demand_id", "") or ""),
                    request_index=request_index,
                    request_id=str(request.get("request_id", "") or ""),
                )
            )

        self._last_booking_decline_reasons = decline_reasons
        return scheduled, total_delay, rejected


class RollingHorizon4DOptScheduler:
    """Online rolling-horizon wrapper around the optimized 4D scheduler.

    Realism contract (vs the clairvoyant pre-flight batch, which sees the
    whole hour's demand and over-states achievable performance):

    - a request is *announced* (filed with the central manager) only
      ``announce_lead_s`` before its desired departure;
    - every ``replan_interval_s`` the manager re-optimizes the booking order
      of all announced, uncommitted requests against the committed
      reservation ledger (seeded local search, same booking rule);
    - only flights whose planned departure falls within ``commit_horizon_s``
      are committed; the rest are re-planned in later cycles;
    - committed flights and their reservations are immutable.
    """

    def __init__(
        self,
        core: Preflight4DScheduler,
        *,
        replan_interval_s: float = 60.0,
        announce_lead_s: float = 300.0,
        commit_horizon_s: float | None = None,
        optimize_iterations: int = 150,
        optimize_patience: int = 50,
        optimize_seed: int = 20260712,
        planning_horizon: float | None = None,
        max_flights: int | None = None,
    ):
        self.core = core
        self.replan_interval_s = max(1.0, float(replan_interval_s))
        self.announce_lead_s = max(0.0, float(announce_lead_s))
        self.commit_horizon_s = (
            float(commit_horizon_s) if commit_horizon_s else 2.0 * self.replan_interval_s
        )
        self.optimize_iterations = max(0, int(optimize_iterations))
        self.optimize_patience = max(1, int(optimize_patience))
        self.optimize_seed = int(optimize_seed)
        self.last_optimize_iterations_used = 0
        self.last_optimize_terminated_by = "not_optimized"
        self.planning_horizon = (
            None
            if planning_horizon in {None, ""}
            else max(0.0, float(planning_horizon))
        )
        self.max_flights = _optional_admission_limit(max_flights)

        self._pending: list[dict] = []
        self._next_request_index = 0
        self._committed_reservations: dict[str, list[tuple[float, float]]] = {}
        self._next_replan_s: float | None = None
        self.committed_count = 0
        self.rejected_count = 0
        self.total_ground_delay_s = 0.0
        self.compute_time_s = 0.0
        # Wall-clock latency of each non-empty replanning cycle, for
        # P50/P95/max cycle-latency reporting alongside the total.
        self.cycle_wall_times_s: list[float] = []
        # IDs rejected by the most recent cycle because the request expired or
        # had no routable path.  The runtime turns these into internal decline
        # decisions on the corresponding RequestLedger records.
        self.last_declined_request_ids: list[str] = []
        self.last_decline_reasons: dict[str, str] = {}

    def load_requests(self, requests: list[dict]) -> None:
        self._pending = sorted(requests, key=lambda r: (r["desired_departure"], r["index"]))
        self._next_request_index = 1 + max(
            (int(request.get("index", -1)) for request in self._pending),
            default=-1,
        )

    def add_request(self, request: dict) -> dict:
        """Add a runtime request to the same rolling planning population."""
        item = dict(request)
        item["index"] = self._next_request_index
        self._next_request_index += 1
        request_id = str(item.get("request_id", "") or "")
        if not request_id:
            raise ValueError("Rolling 4-D requests require a stable request_id.")
        if any(
            str(existing.get("request_id", "") or "") == request_id
            for existing in self._pending
        ):
            raise ValueError(f"Duplicate rolling 4-D request ID: {request_id}")
        self._pending.append(item)
        self._pending.sort(key=lambda r: (r["desired_departure"], r["index"]))
        return item

    def due_for_replan(self, now: float) -> bool:
        return self._next_replan_s is None or now >= self._next_replan_s - 1e-9

    def replan(
        self,
        now: float,
        *,
        excluded_request_ids=None,
        discarded_request_ids=None,
    ) -> list[ScheduledFlight]:
        """One replan cycle; return newly committed flights.

        ``excluded_request_ids`` remain pending but are not considered by the
        internal optimizer during this cycle.  The runtime uses this for every
        request carrying an ACI decision override.  ``discarded_request_ids``
        removes already-finalized requests so an ACI-confirmed release cannot
        later be committed a second time by the internal model.
        """
        self._next_replan_s = float(now) + self.replan_interval_s
        self.last_declined_request_ids = []
        self.last_decline_reasons = {}
        excluded_ids = {str(item) for item in (excluded_request_ids or [])}
        discarded_ids = {str(item) for item in (discarded_request_ids or [])}

        known, unannounced, excluded = [], [], []
        for request in self._pending:
            request_id = str(request.get("request_id", "") or "")
            if request_id in discarded_ids:
                continue
            if request_id in excluded_ids:
                excluded.append(request)
                continue
            outside_visible_horizon = (
                self.planning_horizon is not None
                and request["desired_departure"] > now + self.planning_horizon + 1e-9
            )
            if (
                request["desired_departure"] - self.announce_lead_s > now + 1e-9
                or outside_visible_horizon
            ):
                unannounced.append(request)
            elif request["desired_departure"] + self.core.max_departure_delay < now - 1e-9:
                self.rejected_count += 1  # ground-delay budget exhausted unbooked
                self.last_declined_request_ids.append(request_id)
                self.last_decline_reasons[request_id] = (
                    "4D request expired before a feasible rolling-horizon plan was committed"
                )
            else:
                path_corridors = request.get("path_corridors") or self.core._path_corridors(
                    request["start_node"],
                    request["end_node"],
                    request["vehicle_type"],
                )
                if not path_corridors:
                    self.rejected_count += 1
                    self.last_declined_request_ids.append(request_id)
                    self.last_decline_reasons[request_id] = "No routable 4D path"
                else:
                    # Cache the validated path so all optimization trials and
                    # the eventual ledger record use the same geometry.
                    request["path_corridors"] = path_corridors
                    known.append(request)
        remaining_admissions = (
            None
            if self.max_flights is None
            else max(0, self.max_flights - self.committed_count)
        )
        if remaining_admissions == 0:
            cap_requests = known + unannounced
            for request in cap_requests:
                request_id = str(request.get("request_id", "") or "")
                if not request_id:
                    continue
                self.last_declined_request_ids.append(request_id)
                self.last_decline_reasons[request_id] = (
                    f"Strategic admission cap max_flights={self.max_flights} reached"
                )
            self.rejected_count += len(cap_requests)
            self._pending = excluded
            return []

        if not known:
            self._pending = unannounced + excluded
            return []

        started = time.perf_counter()
        order = sorted(known, key=lambda r: (-r["priority_rank"], r["desired_departure"], r["index"]))
        best_order = order
        scheduled, delay, rejected = self._book(
            best_order,
            now,
            max_scheduled=remaining_admissions,
        )
        best_score = (rejected, delay)
        rng = preflight_search_rng(self.optimize_seed, len(order))
        no_improvement = 0
        # See Preflight4DScheduler.schedule: the budget spent and the reason
        # the search stopped are reported, never inferred.
        self.last_optimize_iterations_used = 0
        self.last_optimize_terminated_by = (
            "budget" if self.optimize_iterations and len(order) > 1 else "not_optimized"
        )
        for iteration in range(self.optimize_iterations):
            if len(order) < 2:
                break
            self.last_optimize_iterations_used = iteration + 1
            candidate_order = Preflight4DScheduler._perturb_order(best_order, rng)
            _, candidate_delay, candidate_rejected = self._book(
                candidate_order,
                now,
                max_scheduled=remaining_admissions,
            )
            candidate_score = (candidate_rejected, candidate_delay)
            if candidate_score < best_score:
                best_order, best_score = candidate_order, candidate_score
                no_improvement = 0
            else:
                no_improvement += 1
                if no_improvement >= self.optimize_patience:
                    self.last_optimize_terminated_by = "patience"
                    break
        scheduled, _, _ = self._book(
            best_order,
            now,
            max_scheduled=remaining_admissions,
        )

        committed = [
            flight for flight in scheduled
            if flight.departure_time_s <= now + self.commit_horizon_s + 1e-9
        ]
        committed_indices = {flight.request_index for flight in committed}
        for flight in committed:
            for reservation in flight.reservations:
                windows = self._committed_reservations.setdefault(reservation["resource"], [])
                windows.append((
                    reservation.get("protected_start_s", reservation["start_s"]),
                    reservation.get("protected_end_s", reservation["end_s"]),
                ))
                windows.sort()
            self.total_ground_delay_s += max(
                0.0, flight.departure_time_s - flight.desired_departure_time_s
            )
        self.committed_count += len(committed)
        remaining_known = [
            request for request in known if request["index"] not in committed_indices
        ]
        if self.max_flights is not None and self.committed_count >= self.max_flights:
            cap_requests = remaining_known + unannounced
            for request in cap_requests:
                request_id = str(request.get("request_id", "") or "")
                if not request_id:
                    continue
                self.last_declined_request_ids.append(request_id)
                self.last_decline_reasons[request_id] = (
                    f"Strategic admission cap max_flights={self.max_flights} reached"
                )
            self.rejected_count += len(cap_requests)
            self._pending = excluded
        else:
            self._pending = remaining_known + unannounced + excluded
        cycle_elapsed = time.perf_counter() - started
        self.compute_time_s += cycle_elapsed
        self.cycle_wall_times_s.append(cycle_elapsed)

        committed.sort(key=lambda flight: flight.departure_time_s)
        return committed

    def _book(
        self,
        order: list[dict],
        now: float,
        *,
        max_scheduled: int | None = None,
    ):
        return self.core._book_in_order(
            order,
            base_reservations=self._committed_reservations,
            floor_s=float(now),
            max_scheduled=max_scheduled,
        )


def _public_node_id(node) -> str:
    return str(node.node_id)


def _optional_admission_limit(value) -> int | None:
    """Return an explicit nonnegative cap; blank means no admission cap."""
    if value in {None, ""}:
        return None
    return max(0, int(value))
