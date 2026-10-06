import os
import math
import xml.etree.ElementTree as ET
from copy import deepcopy

# The proxy object itself, not the module: ``active`` is a stable proxy whose
# ROOT is swapped by ``activate_simulation_config``, so a module-level binding
# keeps observing later activations. It is only the fallback for a simulation
# built without an explicit settings view.
from loft.config.settings import active as active_settings
from loft.config.loader import (
    get_arrival_rate_per_sec,
    get_od_arrival_rates,
    get_od_demand_streams,
    get_route_demand_streams,
)
from loft.core.agent import Drone, DroneState
from loft.core.infrastructure import NodeType
from loft.environment import CorridorEnvironmentModel
from loft.mission import (
    CAPACITY_LIMITED_DEPARTURE_MODES,
    CapacityLimitedDepartureController,
    Preflight4DScheduler,
    PreflightDCBScheduler,
    RollingHorizon4DOptScheduler,
    RouteSpeedProfilePlanner,
)
from loft.core.arrival import due_arrival_times, generate_arrival_times
from loft.core.rng import DEMAND, SURV, active_random_streams
from loft.models import (
    VEHICLE_TYPE_HYBRID,
    VEHICLE_TYPE_QUADROTOR,
    normalize_vehicle_type,
)
from loft.runtime.request_ledger import OVERRIDE_ACTIONS, RequestLedger
from loft.runtime.snapshots import (
    build_corridor_snapshot,
    build_node_snapshot,
    build_simulation_snapshot,
    build_vehicle_snapshot,
    collect_simulation_metrics,
)
from loft.netops import NetworkOperationLayer, ThresholdClosurePolicy
from loft.netops.dcb import DCB_STRATEGIC_MODES, DemandCapacityBalancingPolicy
from loft.runtime.model_library import active_models, available_models
from loft.runtime.surv import SurvService


# Strategic operation-management modes.
#
# The two case-study modes share the element-ETA estimate in
# loft.netops.travel_time and differ in operating logic:
# - 4D volume-based operation (PREFLIGHT_4D_MODES): flight-level
#   deconfliction; every flight's element ETAs are wrapped in buffer windows
#   that must never overlap between flights. The current pre-flight 4D
#   scheduler (corridor/node/vertiport time-window reservations) is this
#   family's baseline implementation.
# - element-centric DCB (loft.netops.dcb): no full deconfliction; demand
#   shifted by element ETAs must keep every element's entry flow within its
#   capacity envelope over the planning horizon, using monitored element
#   states for closures and realized-flow corrections.
def _truthy(value, default: bool = True) -> bool:
    if value in {None, ""}:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


PREFLIGHT_4D_MODES = {"4d_volume"}
# Optimization-based 4D volume: same conflict-free booking rule, but the
# booking ORDER is optimized (seeded local search) instead of FCFS.
PREFLIGHT_4D_OPT_MODES = {"4d_volume_opt"}
PREFLIGHT_4D_MODES = PREFLIGHT_4D_MODES | PREFLIGHT_4D_OPT_MODES
# Batch element-centric DCB with the same order optimizer (announced-ahead
# demand): rolling entry-count admission, no flight-level reservations. The
# element-centric counterpart of 4d_volume_opt.
PREFLIGHT_DCB_OPT_MODES = {"element_centric_dcb_opt"}
# Every mode whose demand is generated and booked before the clock starts.
PREFLIGHT_BATCH_MODES = PREFLIGHT_4D_MODES | PREFLIGHT_DCB_OPT_MODES
_MISSING = object()
_NO_BASELINE = object()
# How far past the run end an open-ended ACI closure keeps its element closed
# internally. Any positive value works: no step ever reaches it.
_OPEN_ENDED_CLOSURE_MARGIN_S = 1.0

# Identity of the aggregate arrival process used when a scenario configures no
# demand flows at all.


def _demand_flow_id(stream) -> str:
    """The flow id of a demand stream (SUMO-style flow identity).

    Several flows may share one route or one OD pair, so every diagnostic and
    every generated request names the flow, not just its path.
    """
    return str((stream or {}).get("flow_id", "") or "").strip()


def _finite_float(value, name: str, *, minimum=None, inclusive=True) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number.") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number.")
    if minimum is not None:
        invalid = number < float(minimum) if inclusive else number <= float(minimum)
        if invalid:
            relation = "at least" if inclusive else "greater than"
            raise ValueError(f"{name} must be {relation} {minimum}.")
    return number


def _positive_integer(value, name: str) -> int:
    number = _finite_float(value, name, minimum=1.0)
    if not number.is_integer():
        raise ValueError(f"{name} must be a whole number.")
    return int(number)


def _configured(cfg, key, default):
    """Read a strategy key, distinguishing "absent" from "explicitly zero".

    The historical form was ``cfg.get(key, default) or default``.  That reads
    a configured ``0`` as falsey and silently substitutes the default, so
    ``fourd_optimize_iterations = 0`` ("order search off") reached the
    scheduler as 240 -- the largest budget in the sweep, and larger than the
    150 the optimized policies are given.  A caller who asks for zero
    iterations must get zero. Only an absent, ``None`` or blank value falls
    back now; an explicit ``0`` reaches the scheduler as ``0``.
    """
    value = cfg.get(key, None)
    if value is None:
        return default
    if isinstance(value, str) and not value.strip():
        return default
    return value


class AirspaceSimulation:
    def __init__(
        self,
        network,
        demand_rate_per_hour=None,
        arrival_rate_per_sec=None,
        demand_file=None,
        output_cfg=None,
        strategic_planning_cfg=None,
        tactical_cfg=None,
        contingency_cfg=None,
        uncertainty_cfg=None,
        total_duration_s=None,
        begin_time_s=0.0,
        settings=None,
        random_streams=None,
    ):
        # The runtime configuration this simulation reads. Configuration used
        # to be reachable only through the process-global ``settings.active``
        # proxy, so building a second simulation in the same process meant the
        # two shared one configuration: whichever scenario was activated last
        # silently redefined the settings of every simulation already built.
        # A view passed here belongs to this instance alone (see
        # ``loft.config.settings.load_settings``); ``settings.active`` remains
        # the fallback, so callers that pass nothing behave exactly as before.
        self.settings = active_settings if settings is None else settings
        # The run's named random streams, on the same argument as ``settings``
        # above: randomness used to be reachable only as two process-global
        # streams (``np.random`` and ``random``), so every subsystem's numbers
        # were a function of how many draws every other subsystem took first.
        # This registry gives each subsystem an independent stream derived from
        # one ``runtime.random_seed``; see loft.core.rng for what that cost.
        self.random_streams = (
            active_random_streams() if random_streams is None else random_streams
        )
        self.network = network
        self.strategic_planning_cfg = strategic_planning_cfg or {}
        self.tactical_cfg = tactical_cfg or {}
        self.contingency_cfg = contingency_cfg or {}
        self.uncertainty_cfg = uncertainty_cfg or {}
        self.model_config = active_models(
            {
                "strategic_planning": self.strategic_planning_cfg,
                "tactical": self.tactical_cfg,
                "contingency": self.contingency_cfg,
            }
        )
        # Run provenance for the optional operation-strategy input.  ACI is a
        # runtime override channel and therefore never appears in this field.
        self.strategy_id = str(self.strategic_planning_cfg.get("strategy_id", "") or "")
        self.model_config["strategy_id"] = self.strategy_id
        self.resolved_configuration = self.settings.as_dict()
        self.resolved_configuration["operation_strategy"] = {
            "strategy_id": self.strategy_id,
            "strategic": deepcopy(self.strategic_planning_cfg),
            "tactical": deepcopy(self.tactical_cfg),
            "contingency": deepcopy(self.contingency_cfg),
        }
        self.vehicle_type = normalize_vehicle_type(
            self.strategic_planning_cfg.get("vehicle_type")
            or self.settings.vehicle.vehicle_type
        )
        self.regular_vehicle_type = normalize_vehicle_type(
            self.strategic_planning_cfg.get("regular_vehicle_type") or self.vehicle_type
        )
        self.priority_vehicle_type = normalize_vehicle_type(
            self.strategic_planning_cfg.get("priority_vehicle_type") or VEHICLE_TYPE_HYBRID
        )
        self.vehicle_types = (self.regular_vehicle_type, self.priority_vehicle_type)
        self.medical_priority_od_node_ids = self._medical_priority_od_node_ids()
        self.vertiports = [n for n in network.nodes.values() if n.node_type == NodeType.VERTIPORT]
        self.vertiport_od_pairs = self._routable_vertiport_pairs()
        # The projection is handed over so the wind and gust fields are read at
        # a geodetically anchored position: the frame origin follows the
        # network's node extent, so without this, adding a node outside the
        # extent would change the gust phase every existing flight flies
        # through.
        self.environment_model = CorridorEnvironmentModel(
            projection=getattr(network, "projection", None)
        )
        self.surv_service = SurvService(
            self.uncertainty_cfg.get("surv", {})
            if isinstance(self.uncertainty_cfg, dict)
            else {},
            rng=self.random_streams.numpy(SURV),
        )
        contingency_policy = ThresholdClosurePolicy(
            self.contingency_cfg, settings=self.settings
        )
        self.netops = NetworkOperationLayer(
            network,
            contingency_policies=[contingency_policy] if contingency_policy.enabled else [],
        )
        self.speed_profile_planner = RouteSpeedProfilePlanner()
        self.intervention_log = []
        self.request_ledger = RequestLedger()
        self._step_index = 0
        self._demand_request_counter = 0
        self._strategic_request_payloads = {}
        self._preplanned_request_ids = set()
        # Runtime (ACI) requests for the capacity-limited departure meter
        # whose requested time is still in the future. The meter treats every
        # queued request as due and releases it at the next token, so a
        # request joins it only once its requested departure time arrives,
        # exactly like a scripted demand request.
        self._deferred_capacity_records = []
        self._counted_decline_request_ids = set()
        self._aci_overrides = {
            "corridor": {},
            "junction": {},
            "vertiport": {},
            "environment": {},
        }
        self._aci_baselines = {
            "corridor": {},
            "junction": {},
            "vertiport": {},
            "environment": {},
        }
        # (domain, element_id) of closures set with duration=None. They last
        # for the rest of the run, so the run end must not expire them.
        self._aci_open_ended_closures = set()

        self.drones = []
        self.time = float(begin_time_s or 0.0)
        self.simulation_begin_s = float(begin_time_s or 0.0)
        self.simulation_end_s = float(
            total_duration_s
            if total_duration_s not in {None, ""}
            else self.simulation_begin_s + 3600.0
        )
        self.drone_counter = 0
        self.completed_count = 0
        self.requested_count = 0
        self.planned_count = 0
        self.rejected_request_count = 0
        self.priority_requested_count = 0
        self.priority_planned_count = 0
        self.arrival_rate_per_sec = get_arrival_rate_per_sec(
            demand_file=demand_file,
            explicit_arrival_rate_per_sec=arrival_rate_per_sec,
            explicit_demand_rate_per_hour=demand_rate_per_hour,
        )
        self.od_arrival_rates = (
            {}
            if arrival_rate_per_sec is not None or demand_rate_per_hour is not None
            else get_od_arrival_rates(demand_file)
        )
        self.od_demand_streams = (
            []
            if arrival_rate_per_sec is not None or demand_rate_per_hour is not None
            else get_od_demand_streams(demand_file)
        )
        self.route_demand_streams = (
            []
            if arrival_rate_per_sec is not None or demand_rate_per_hour is not None
            else get_route_demand_streams(demand_file)
        )
        self._validated_od_demand_streams = []
        self._validated_route_demand_streams = []
        self.od_arrival_pairs = self._configured_od_arrival_pairs(self.od_demand_streams)
        self.route_arrival_streams = self._configured_route_arrival_streams(self.route_demand_streams)
        self.strategic_model = str(self.strategic_planning_cfg.get("model", "") or "").lower()
        if self.strategic_model in PREFLIGHT_BATCH_MODES:
            self._od_arrival_queues = []
            self._route_arrival_queues = []
        else:
            # An aggregate rate names how many flights per second, and nothing
            # else -- no origin, no destination, no route. The preflight batch
            # modes above can still act on that, because their generator cycles
            # the network's own OD pairs to place the flights. Step-by-step
            # operation has no such generator: it releases the flows a demand
            # document authored. Accepting a rate here would simulate an empty
            # sky while reporting the rate back, which is the failure the
            # retired ``<traffic>`` block used to produce.
            explicit_aggregate = (
                arrival_rate_per_sec is not None or demand_rate_per_hour is not None
            )
            if explicit_aggregate and self.arrival_rate_per_sec > 0.0:
                raise ValueError(
                    "An aggregate arrival rate cannot drive step-by-step operation: "
                    f"strategic model {self.strategic_model or '(none)'} releases the "
                    "flows of a demand document, and a rate names no origin or "
                    "destination. Pass demand_file= with <flow> rows, or use one of "
                    f"the preflight batch models {sorted(PREFLIGHT_BATCH_MODES)}, "
                    "which generate a batch from an aggregate rate. Zero stays "
                    "legal: it means no scripted demand (an ACI session authors "
                    "its own requests)."
                )
            self._od_arrival_queues = self._arrival_queues(self._validated_od_demand_streams)
            self._route_arrival_queues = self._arrival_queues(self._validated_route_demand_streams)
        self.capacity_departure_controller = None
        self.dcb_controller = None
        self.strategic_compute_time_s = 0.0
        # Optimizer budget accounting for the run's result row.
        self.strategic_optimize_iterations_used = 0
        self.strategic_optimize_terminated_by = "not_optimized"
        self.strategic_generation_time_s = 0.0
        self.strategic_total_ground_delay_s = 0.0
        self._scheduled_flights = []
        # Retained as a compatibility progress counter for analysis scripts.
        # Scheduled flights are now executed exclusively through RequestLedger.
        self._next_scheduled_flight_idx = 0
        self._rolling_4d = None
        if self.strategic_model in PREFLIGHT_4D_OPT_MODES and _truthy(
            self.strategic_planning_cfg.get("fourd_rolling", True)
        ):
            # Optimized 4D runs as an ONLINE rolling-horizon planner by
            # default: requests are announced a lead time before departure
            # and the booking order is re-optimized each cycle. The
            # clairvoyant pre-flight batch (fourd_rolling=false) over-states
            # achievable performance and is kept only as an upper bound.
            self._rolling_4d = self._build_rolling_4d_scheduler(total_duration_s)
            print(
                "Strategic 4D rolling-horizon optimizer: "
                f"{self.requested_count} requests over the horizon, "
                f"replan every {self._rolling_4d.replan_interval_s:.0f}s, "
                f"announce lead {self._rolling_4d.announce_lead_s:.0f}s."
            )
        elif self.strategic_model in PREFLIGHT_4D_MODES:
            self._scheduled_flights = self._build_preflight_schedule(total_duration_s)
            print(
                "Strategic 4D schedule: "
                f"{len(self._scheduled_flights)} flights planned before simulation start."
            )
        elif self.strategic_model in PREFLIGHT_DCB_OPT_MODES:
            self._scheduled_flights = self._build_preflight_dcb_schedule(total_duration_s)
            print(
                "Strategic batch-DCB schedule: "
                f"{len(self._scheduled_flights)} flights released before simulation start."
            )
        elif self.strategic_model in CAPACITY_LIMITED_DEPARTURE_MODES:
            self.capacity_departure_controller = CapacityLimitedDepartureController(
                self.strategic_planning_cfg
            )
        elif self.strategic_model in DCB_STRATEGIC_MODES:
            self.dcb_controller = DemandCapacityBalancingPolicy(self.strategic_planning_cfg)
            self.dcb_controller.bind_network(network)
            # DCB runs as a strategic policy inside the policy manager: its
            # release/hold/reject decisions share the decision log with the
            # tactical/contingency modules (Figure 2 policy mapping).
            self.netops.policy_manager.strategic.append(self.dcb_controller)

        self._writers = []
        self._summary_writer = None
        self._fcd_writer = None
        self._tripinfo_writer = None
        self._corridor_writer = None
        self._element_writer = None
        self._safety_writer = None
        self._init_output_writers(output_cfg or {})

        if len(self.vertiports) >= 2 and not self.vertiport_od_pairs:
            print("Warning: no routable vertiport OD pairs found in the directed network.")

    def _routable_vertiport_pairs(self):
        pairs = []
        for start_vp in self.vertiports:
            for end_vp in self.vertiports:
                if start_vp == end_vp:
                    continue
                if self._has_routable_profile(start_vp, end_vp):
                    pairs.append((start_vp, end_vp))
        return pairs

    def _configured_od_arrival_pairs(self, od_demand_streams):
        self._validated_od_demand_streams = []
        if not od_demand_streams:
            return []

        pairs = []
        for stream in od_demand_streams:
            start_id = str(stream.get("origin", "")).strip()
            end_id = str(stream.get("destination", "")).strip()
            flow = f"flow '{_demand_flow_id(stream)}'"
            start_node = self.network.find_node(start_id)
            end_node = self.network.find_node(end_id)
            if start_node is None or end_node is None:
                print(f"Warning: demand {flow} ({start_id}->{end_id}) references a missing node.")
                continue
            if start_node.node_type != NodeType.VERTIPORT or end_node.node_type != NodeType.VERTIPORT:
                print(f"Warning: demand {flow} ({start_id}->{end_id}) is not a vertiport-to-vertiport pair.")
                continue
            raw_vehicle_type = str(stream.get("vehicle_type", "") or "").strip()
            vehicle_type = None
            if raw_vehicle_type:
                try:
                    vehicle_type = normalize_vehicle_type(raw_vehicle_type)
                except ValueError as exc:
                    print(f"Warning: demand {flow} ({start_id}->{end_id}) has invalid vehicle_type: {exc}")
                    continue
            if not self._has_routable_profile(start_node, end_node, vehicle_type=vehicle_type):
                vehicle_text = f" for {vehicle_type}" if vehicle_type else ""
                print(
                    f"Warning: demand {flow}: vertiports "
                    f"{_public_node_id(start_node)} and {_public_node_id(end_node)} "
                    f"do not have a connected airborne corridor path{vehicle_text}."
                )
                continue
            priority_rank = self._demand_priority_rank(stream, start_node, end_node)
            priority_class = str(stream.get("priority_class", "") or "").strip() or (
                "medical" if priority_rank > 0 else "regular"
            )
            validated_stream = dict(stream)
            validated_stream.update({
                "origin": start_node.node_id,
                "destination": end_node.node_id,
                "arrival_rate": float(stream["arrival_rate"]),
                "vehicle_type": vehicle_type or "",
                "priority_class": priority_class,
                "priority_rank": priority_rank,
            })
            route_choices = self._validated_od_route_choices(validated_stream, start_node, end_node, vehicle_type)
            if route_choices is None:
                continue
            validated_stream["_start_node"] = start_node
            validated_stream["_end_node"] = end_node
            validated_stream["_route_choices"] = route_choices
            pairs.append(validated_stream)
            self._validated_od_demand_streams.append(validated_stream)
        return pairs

    def _configured_route_arrival_streams(self, route_demand_streams):
        self._validated_route_demand_streams = []
        if not route_demand_streams:
            return []

        streams = []
        for stream in route_demand_streams:
            key = str(stream.get("route_id", "")).strip()
            # Several flows may share one route, so diagnostics name the flow
            # first and the route it follows second.
            flow = f"flow '{_demand_flow_id(stream)}' (route '{key}')"
            route = self.network.find_route(stream.get("route_id"))
            if route is None:
                print(f"Warning: demand {flow} references an unknown route relation.")
                continue
            if (
                route.start_node.node_type != NodeType.VERTIPORT
                or route.end_node.node_type != NodeType.VERTIPORT
            ):
                print(f"Warning: demand {flow} does not start and end at vertiports.")
                continue
            raw_vehicle_type = str(stream.get("vehicle_type", "") or "").strip()
            vehicle_type = None
            if raw_vehicle_type:
                try:
                    vehicle_type = normalize_vehicle_type(raw_vehicle_type)
                except ValueError as exc:
                    print(f"Warning: demand {flow} has invalid vehicle_type: {exc}")
                    continue
            priority_rank = self._demand_priority_rank(stream, route.start_node, route.end_node)
            priority_class = str(stream.get("priority_class", "") or "").strip() or (
                "medical" if priority_rank > 0 else "regular"
            )
            effective_vehicle_type = vehicle_type or (
                self.priority_vehicle_type if priority_rank > 0 else self.regular_vehicle_type
            )
            if not route.allows_vehicle(effective_vehicle_type):
                print(
                    f"Warning: demand {flow} is not accessible "
                    f"for vehicle type {effective_vehicle_type}."
                )
                continue
            # A route is a standalone path and carries its own endpoints, so a
            # route flow never authors origin/destination: they are read off
            # the route here.
            route_origin = _public_node_id(route.start_node)
            route_destination = _public_node_id(route.end_node)
            validated_stream = dict(stream)
            validated_stream.update({
                "route": route,
                "route_id": route.route_id,
                "origin": route_origin,
                "destination": route_destination,
                "arrival_rate": float(stream["arrival_rate"]),
                "vehicle_type": effective_vehicle_type,
                "priority_class": priority_class,
                "priority_rank": priority_rank,
            })
            streams.append(validated_stream)
            self._validated_route_demand_streams.append(validated_stream)
        return streams

    def _validated_od_route_choices(self, stream, start_node, end_node, vehicle_type):
        flow = f"flow '{_demand_flow_id(stream)}'"
        routing_mode = str(stream.get("routing_mode", "shortest_path") or "shortest_path").strip().lower()
        routing_mode = routing_mode.replace("-", "_")
        if routing_mode in {"", "shortest", "shortest_path", "fastest", "fastest_path"}:
            return []
        if routing_mode not in {"route", "explicit_route", "route_distribution"}:
            print(
                f"Warning: demand {flow} uses unsupported routing_mode '{routing_mode}'."
            )
            return None

        choices = self._parse_route_choices(stream)
        if not choices:
            print(
                f"Warning: demand {flow} requires routes or route_distribution "
                "for explicit routing (a flow that follows a single authored "
                "route is a route flow: give it route and no origin/destination)."
            )
            return None

        validated = []
        effective_vehicle_type = vehicle_type or self._select_vehicle_type(start_node, end_node)
        for route_id, weight in choices:
            route = self.network.find_route(route_id)
            if route is None:
                print(
                    f"Warning: demand {flow} route choice '{route_id}' references "
                    "an unknown route relation."
                )
                continue
            if route.start_node is not start_node or route.end_node is not end_node:
                print(
                    f"Warning: demand {flow} route choice '{route_id}' does not connect "
                    f"{_public_node_id(start_node)} -> {_public_node_id(end_node)}."
                )
                continue
            if not route.allows_vehicle(effective_vehicle_type):
                print(
                    f"Warning: demand {flow} route choice '{route_id}' is not accessible "
                    f"for vehicle type {effective_vehicle_type}."
                )
                continue
            validated.append((route, max(0.0, float(weight))))
        if not validated:
            print(f"Warning: demand {flow} has no valid route choices.")
            return None
        return validated

    @staticmethod
    def _parse_route_choices(stream) -> list[tuple[str, float]]:
        raw_distribution = str(stream.get("route_distribution", "") or "").strip()
        if raw_distribution:
            choices = []
            for token in raw_distribution.split(","):
                token = token.strip()
                if not token:
                    continue
                if ":" in token:
                    route_id, weight = token.split(":", 1)
                else:
                    route_id, weight = token, "1"
                if route_id.strip():
                    choices.append((route_id.strip(), float(weight)))
            return choices
        raw_ids = str(stream.get("route_ids", "") or "").strip()
        if raw_ids:
            return [(token.strip(), 1.0) for token in raw_ids.split(",") if token.strip()]
        route_id = str(stream.get("route_id", "") or "").strip()
        return [(route_id, 1.0)] if route_id else []

    def _arrival_queues(self, streams):
        queues = []
        for stream in streams or []:
            times = generate_arrival_times(
                stream,
                self.simulation_end_s,
                simulation_begin_s=self.simulation_begin_s,
                rng=self.random_streams.numpy(DEMAND),
            )
            queues.append({"stream": stream, "times": times, "index": 0})
        return queues

    def pop_due_demand_requests(self, start_s: float, end_s: float) -> list[dict]:
        """Pop demand requests whose arrival times fall in ``(start_s, end_s]``."""
        requests = []
        for state in self._od_arrival_queues:
            stream = state["stream"]
            for desired_departure_s in due_arrival_times(state, start_s, end_s):
                if desired_departure_s >= self.simulation_end_s - 1e-9:
                    continue
                request = self._request_from_od_stream(stream)
                request["desired_departure_s"] = desired_departure_s
                requests.append(request)
        for state in self._route_arrival_queues:
            stream = state["stream"]
            for desired_departure_s in due_arrival_times(state, start_s, end_s):
                if desired_departure_s >= self.simulation_end_s - 1e-9:
                    continue
                request = self._request_from_route_stream(stream)
                request["desired_departure_s"] = desired_departure_s
                requests.append(request)
        # No aggregate last resort. A scenario that resolves to no flows runs
        # empty -- the network and the clock, no traffic -- which is what SUMO
        # does and what a mistyped <flows> section should look like. The old
        # fallback synthesised demand over randomly chosen vertiport OD pairs
        # instead, so a typo produced a completed run on numbers nobody
        # authored. Generating demand without authoring it belongs in a
        # deliberate random-trip generator, not in a recovery path.
        return requests

    def _request_from_od_stream(self, stream) -> dict:
        start_node = stream["_start_node"]
        end_node = stream["_end_node"]
        vehicle_type = stream.get("vehicle_type") or None
        route = self._choose_stream_route(stream)
        return {
            "start_node": start_node,
            "end_node": end_node,
            "vehicle_type": vehicle_type,
            "priority_class": stream.get("priority_class", "regular"),
            "priority_rank": int(stream.get("priority_rank", 0) or 0),
            "service_class": str(stream.get("service_class", "") or ""),
            "path_corridors": list(route.corridors) if route is not None else None,
            "route_id": getattr(route, "route_id", "") if route is not None else "",
            "demand_id": _demand_flow_id(stream),
        }

    def _request_from_route_stream(self, stream) -> dict:
        route = stream["route"]
        return {
            "start_node": route.start_node,
            "end_node": route.end_node,
            "vehicle_type": stream.get("vehicle_type") or None,
            "priority_class": stream.get("priority_class", "regular"),
            "priority_rank": int(stream.get("priority_rank", 0) or 0),
            "service_class": str(stream.get("service_class", "") or ""),
            "path_corridors": list(route.corridors),
            "route_id": getattr(route, "route_id", ""),
            "demand_id": _demand_flow_id(stream),
        }

    def _choose_stream_route(self, stream):
        """Weighted route draw for a multi-route demand flow.

        No longer a ``staticmethod``: route choice is part of the demand
        process and must draw from this run's ``demand`` stream, which only
        the instance knows.
        """
        choices = list(stream.get("_route_choices", []) or [])
        if not choices:
            return None
        routes = [route for route, _weight in choices]
        weights = [max(0.0, float(weight)) for _route, weight in choices]
        if sum(weights) <= 0.0:
            weights = [1.0 for _route in routes]
        return self.random_streams.python(DEMAND).choices(routes, weights=weights, k=1)[0]

    def _routable_vehicle_types(self, start_node, end_node, *, current_time=None, avoid_closed=False):
        routable = []
        for vehicle_type in self.vehicle_types:
            path_nodes = self.network.find_path(
                start_node,
                end_node,
                vehicle_type=vehicle_type,
                current_time=current_time,
                avoid_closed=avoid_closed,
            )
            if path_nodes and self.network.nodes_to_corridors(path_nodes):
                routable.append(vehicle_type)
        return routable

    def _has_routable_profile(self, start_node, end_node, vehicle_type=None) -> bool:
        if vehicle_type:
            path_nodes = self.network.find_path(
                start_node,
                end_node,
                vehicle_type=vehicle_type,
            )
            return bool(path_nodes and self.network.nodes_to_corridors(path_nodes))
        return bool(self._routable_vehicle_types(start_node, end_node))

    def _demand_priority_rank(self, stream, start_node, end_node) -> int:
        raw_rank = stream.get("priority_rank", "")
        if raw_rank not in {"", None}:
            try:
                return max(0, int(float(raw_rank)))
            except (TypeError, ValueError):
                return 0
        return 1 if self._is_medical_priority_od(start_node, end_node) else 0

    def _select_vehicle_type(self, start_node, end_node, *, current_time=None, avoid_closed=False) -> str:
        if self._is_medical_priority_od(start_node, end_node):
            return self.priority_vehicle_type
        return self.regular_vehicle_type

    # ------------------------------------------------------------------
    # Output writer initialisation
    # ------------------------------------------------------------------

    def _init_output_writers(self, output_cfg: dict) -> None:
        from loft.output.writers import (
            CorridorOutputWriter,
            ElementOutputWriter,
            FCDWriter,
            SafetyMetricsWriter,
            SummaryWriter,
            TripInfoWriter,
        )

        def _window(cfg: dict) -> dict:
            """The per-output ``begin``/``end`` window, absent when unset."""
            return {
                "begin_s": cfg.get("begin", ""),
                "end_s": cfg.get("end", ""),
            }

        summary_cfg = output_cfg.get("summary_output", {})
        if summary_cfg.get("file", ""):
            w = SummaryWriter(
                summary_cfg["file"],
                float(summary_cfg.get("interval", 60.0)),
                **_window(summary_cfg),
            )
            self._summary_writer = w
            self._writers.append(w)

        fcd_cfg = output_cfg.get("fcd_output", {})
        if fcd_cfg.get("file", ""):
            w = FCDWriter(
                fcd_cfg["file"],
                float(fcd_cfg.get("interval", 1.0)),
                **_window(fcd_cfg),
            )
            self._fcd_writer = w
            self._writers.append(w)

        tripinfo_cfg = output_cfg.get("tripinfo_output", {})
        if tripinfo_cfg.get("file", ""):
            w = TripInfoWriter(tripinfo_cfg["file"], **_window(tripinfo_cfg))
            self._tripinfo_writer = w
            self._writers.append(w)

        schedule_cfg = output_cfg.get("preflight_schedule", {})
        if schedule_cfg.get("file", "") and self._scheduled_flights:
            self._write_preflight_schedule(schedule_cfg["file"])

        corridor_cfg = output_cfg.get("corridor_output", {})
        if corridor_cfg.get("file", ""):
            w = CorridorOutputWriter(
                corridor_cfg["file"],
                float(corridor_cfg.get("interval", 60.0)),
                network=self.network,
                **_window(corridor_cfg),
            )
            self._corridor_writer = w
            self._writers.append(w)

        element_cfg = output_cfg.get("element_output", {})
        if isinstance(element_cfg, dict) and element_cfg.get("file", ""):
            w = ElementOutputWriter(
                element_cfg["file"],
                float(element_cfg.get("interval", 60.0)),
                **_window(element_cfg),
            )
            self._element_writer = w
            self._writers.append(w)

        safety_cfg = output_cfg.get("safety_metrics_output", {})
        if safety_cfg.get("file", ""):
            w = SafetyMetricsWriter(
                safety_cfg["file"],
                safety_cfg.get("separation_threshold", None),
                **_window(safety_cfg),
            )
            self._safety_writer = w
            self._writers.append(w)

    def _write_preflight_schedule(self, path: str) -> None:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)

        root = ET.Element("preflight_schedule")
        root.set("requested_count", str(self.requested_count))
        root.set("planned_count", str(self.planned_count))
        root.set("rejected_request_count", str(self.rejected_request_count))
        root.set("priority_requested_count", str(self.priority_requested_count))
        root.set("priority_planned_count", str(self.priority_planned_count))
        root.set("priority_rejected_request_count", str(max(0, self.priority_requested_count - self.priority_planned_count)))
        for index, flight in enumerate(self._scheduled_flights):
            ET.SubElement(
                root,
                "flight",
                {
                    "id": f"D{index}",
                    # Demand flow that generated this flight: several flows may
                    # share one route, so the schedule stays groupable by flow.
                    "demand_id": str(getattr(flight, "demand_id", "") or ""),
                    "origin": flight.start_node.node_id,
                    "destination": flight.end_node.node_id,
                    "vehicle_type": flight.vehicle_type,
                    "priority_class": flight.priority_class,
                    "priority_rank": str(flight.priority_rank),
                    "route_id": getattr(flight, "route_id", ""),
                    "desired_departure": str(round(flight.desired_departure_time_s, 3)),
                    "scheduled_departure": str(round(flight.departure_time_s, 3)),
                    "ground_delay": str(round(flight.departure_time_s - flight.desired_departure_time_s, 3)),
                    "route": ",".join(c.corridor_id for c in flight.path_corridors),
                    "speed_profile": self._speed_profile_text(flight.speed_profile),
                },
            )

        ET.indent(root)
        ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)

    # ------------------------------------------------------------------
    # Simulation loop
    # ------------------------------------------------------------------

    def get_snapshot(self) -> dict:
        """Return a JSON-serializable view of the current simulation state."""
        return build_simulation_snapshot(self)

    def get_metrics(self) -> dict:
        """Return aggregate run counters exposed through ACI and runtime output."""
        return collect_simulation_metrics(self)

    def get_resolved_configuration(self) -> dict:
        return deepcopy(self.resolved_configuration)

    def get_min_expected_number(self) -> int:
        """Vehicles active now plus requests that may still create one."""
        if self.time >= self.simulation_end_s - 1e-9:
            return 0

        def _remaining_arrivals(state):
            times = state.get("times", [])
            index = max(0, int(state.get("index", 0)))
            return sum(
                1
                for event_time in times[index:]
                if float(event_time) < self.simulation_end_s - 1e-9
            )

        future_arrivals = sum(
            _remaining_arrivals(state)
            for state in (self._od_arrival_queues + self._route_arrival_queues)
        )
        releasable_pending = sum(
            1
            for request_id in self.request_get_pending_ids()
            if self._request_can_execute_within_horizon(
                self.request_ledger.require(request_id)
            )
        )
        return (
            len(self.drones)
            + releasable_pending
            + future_arrivals
        )

    def _request_can_execute_within_horizon(self, record) -> bool:
        decision = record.effective_decision or {}
        if decision.get("action") in {"decline", "cancel"}:
            return False
        if decision.get("action") == "hold":
            until_s = decision.get("until")
            return until_s in {None, ""} or float(until_s) < self.simulation_end_s - 1e-9
        departure_s = decision.get(
            "scheduled_departure_time", record.scheduled_departure_time_s
        )
        return float(departure_s) < self.simulation_end_s - 1e-9

    # ------------------------------------------------------------------
    # ACI vehicle domain
    # ------------------------------------------------------------------

    def vehicle_get_ids(self, state=None) -> list[str]:
        expected = str(state or "").strip().lower()
        return [
            vehicle.drone_id
            for vehicle in self.drones
            if not expected or str(vehicle.state).lower() == expected
        ]

    def vehicle_get_snapshot(self, vehicle_id) -> dict:
        return build_vehicle_snapshot(self, self._require_vehicle(vehicle_id))

    def vehicle_hold(self, vehicle_id, *, reason="aci") -> dict:
        vehicle = self._require_vehicle(vehicle_id)
        vehicle.aci_hold_active = True
        vehicle.aci_hold_reason = str(reason or "aci")
        # A command issued between regular controller ticks must take effect
        # on the very next integration update.
        vehicle.last_control_update_time = None
        return self._aci_result("vehicle_hold", vehicle_id, reason=vehicle.aci_hold_reason)

    def vehicle_resume(self, vehicle_id) -> dict:
        vehicle = self._require_vehicle(vehicle_id)
        vehicle.aci_hold_active = False
        vehicle.aci_hold_reason = ""
        vehicle.last_control_update_time = None
        return self._aci_result("vehicle_resume", vehicle_id)

    def vehicle_set_target_speed(self, vehicle_id, *, speed) -> dict:
        vehicle = self._require_vehicle(vehicle_id)
        speed = _finite_float(
            speed, "Vehicle target speed", minimum=0.0
        )
        vehicle.set_manual_speed_command(speed)
        vehicle.last_control_update_time = None
        return self._aci_result(
            "vehicle_set_target_speed",
            vehicle_id,
            speed=speed,
        )

    def vehicle_slow_down(self, vehicle_id, *, speed, duration) -> dict:
        vehicle = self._require_vehicle(vehicle_id)
        duration = _finite_float(
            duration,
            "Vehicle slow-down duration",
            minimum=0.0,
            inclusive=False,
        )
        target_speed = _finite_float(
            speed, "Vehicle target speed", minimum=0.0
        )
        state = vehicle.dynamics.true_state
        start_speed = max(
            0.0,
            float(
                getattr(
                    state,
                    "along_path_speed",
                    getattr(state, "groundspeed", getattr(state, "speed", 0.0)),
                )
            ),
        )
        vehicle.start_manual_speed_transition(
            current_time_s=self.time,
            start_speed_mps=start_speed,
            target_speed_mps=target_speed,
            duration_s=duration,
        )
        vehicle.last_control_update_time = None
        return self._aci_result(
            "vehicle_slow_down",
            vehicle_id,
            start_speed=start_speed,
            speed=target_speed,
            until=vehicle.manual_speed_until_s,
        )

    def vehicle_clear_target_speed(self, vehicle_id) -> dict:
        vehicle = self._require_vehicle(vehicle_id)
        vehicle.clear_manual_speed_command()
        vehicle.last_control_update_time = None
        return self._aci_result("vehicle_clear_target_speed", vehicle_id)

    def vehicle_set_target_headway(self, vehicle_id, *, headway) -> dict:
        vehicle = self._require_vehicle(vehicle_id)
        vehicle.aci_target_headway_m = _finite_float(
            headway, "Vehicle target headway", minimum=0.0
        )
        return self._aci_result(
            "vehicle_set_target_headway",
            vehicle_id,
            headway=vehicle.aci_target_headway_m,
        )

    def vehicle_clear_target_headway(self, vehicle_id) -> dict:
        vehicle = self._require_vehicle(vehicle_id)
        vehicle.aci_target_headway_m = None
        return self._aci_result("vehicle_clear_target_headway", vehicle_id)

    def vehicle_set_route(self, vehicle_id, *, corridor_ids) -> dict:
        vehicle = self._require_vehicle(vehicle_id)
        corridors = self._path_corridors_from_route(corridor_ids)
        current = vehicle._current_corridor()
        if current is not None and (not corridors or corridors[0] is not current):
            raise ValueError("An active vehicle's replacement route must start with its current corridor.")
        for index, corridor in enumerate(corridors):
            if not corridor.allows_vehicle(vehicle.vehicle_type):
                raise ValueError(
                    f"Corridor {corridor.corridor_id} does not allow vehicle type "
                    f"{vehicle.vehicle_type}."
                )
            if index > 0 and corridor.is_temporarily_closed(self.time):
                raise ValueError(f"Future route corridor {corridor.corridor_id} is closed.")
        if corridors[-1].end_node is not vehicle.end_node:
            raise ValueError(
                "A replacement route must end at the vehicle's current destination; "
                "use changeDestination() or divert() to change it."
            )
        start_node = current.start_node if current is not None else vehicle.start_node
        self._validate_route_path(corridors, start_node, vehicle.end_node)
        self._replace_vehicle_route(vehicle, corridors, vehicle.end_node)
        return self._aci_result(
            "vehicle_set_route",
            vehicle_id,
            route=[corridor.corridor_id for corridor in corridors],
        )

    def vehicle_reroute(self, vehicle_id) -> dict:
        vehicle = self._require_vehicle(vehicle_id)
        return self._reroute_vehicle(vehicle, vehicle.end_node, "vehicle_reroute")

    def vehicle_change_destination(self, vehicle_id, *, destination) -> dict:
        vehicle = self._require_vehicle(vehicle_id)
        destination_node = self.network.find_node(destination)
        if destination_node is None:
            raise ValueError(f"Unknown destination node: {destination}")
        if destination_node.node_type != NodeType.VERTIPORT:
            raise ValueError("A vehicle destination must be a vertiport.")
        return self._reroute_vehicle(vehicle, destination_node, "vehicle_change_destination")

    def vehicle_divert(self, vehicle_id, *, vertiport_id) -> dict:
        vehicle = self._require_vehicle(vehicle_id)
        destination_node = self.network.find_node(vertiport_id)
        if destination_node is None:
            raise ValueError(f"Unknown destination node: {vertiport_id}")
        if destination_node.node_type != NodeType.VERTIPORT:
            raise ValueError("A vehicle destination must be a vertiport.")
        # Same mechanics as changeDestination(), logged under its own action
        # so the intervention log can tell a diversion from a new destination.
        return self._reroute_vehicle(vehicle, destination_node, "vehicle_divert")

    def _reroute_vehicle(self, vehicle, destination_node, action) -> dict:
        current = vehicle._current_corridor()
        if current is None:
            route_start = vehicle.start_node
            prefix = []
        else:
            route_start = current.end_node
            prefix = [current]
        suffix_nodes = self.network.find_path(
            route_start,
            destination_node,
            vehicle_type=vehicle.vehicle_type,
            current_time=self.time,
            avoid_closed=True,
        )
        suffix = self.network.nodes_to_corridors(suffix_nodes) if suffix_nodes else []
        # An empty suffix is only a route when the vehicle's current corridor
        # already ends at the destination; otherwise nothing connects to it.
        if not suffix and (current is None or current.end_node is not destination_node):
            raise ValueError(
                f"No routable corridor path to vertiport {_public_node_id(destination_node)}."
            )
        corridors = prefix + suffix
        self._replace_vehicle_route(vehicle, corridors, destination_node)
        return self._aci_result(
            action,
            vehicle.drone_id,
            destination=_public_node_id(destination_node),
            route=[corridor.corridor_id for corridor in corridors],
        )

    def _replace_vehicle_route(self, vehicle, corridors, destination_node) -> None:
        # Plan first, mutate second: a replacement the mission planner rejects
        # raises here and leaves the vehicle's route, destination, and held
        # resources exactly as they were.
        corridors = list(corridors)
        speed_profile = self.speed_profile_planner.plan(corridors, vehicle.vehicle_type)
        mission_plan = vehicle.mission_planner.build_plan(
            corridors[0].start_node,
            destination_node,
            corridors,
            speed_profile=speed_profile,
        )
        was_active = vehicle._current_corridor() is not None
        # Trip accounting covers the whole trip, not only the replacement
        # route: corridors already flown stay in route_length and in the
        # unimpeded (free-flow) baseline. Both used to be reset to the new
        # route alone, so tripinfo route_length, mean_speed, unimpeded and
        # airborne_delay were wrong for every rerouted vehicle.
        flown_index = int(vehicle.current_corridor_idx) if was_active else 0
        flown_corridors = list(vehicle.path_corridors[:flown_index])
        kept_corridors = list(vehicle.path_corridors[: flown_index + 1]) if was_active else []
        unimpeded_s = _route_unimpeded_duration_s(
            kept_corridors,
            vehicle.speed_profile,
            corridors[1:] if was_active else corridors,
            speed_profile,
        )
        self._release_stale_route_resources(vehicle, corridors)
        vehicle.path_corridors = corridors
        vehicle.end_node = destination_node
        vehicle.current_corridor_idx = 0 if was_active else -1
        vehicle.speed_profile = speed_profile
        vehicle.mission_plan = mission_plan
        vehicle.route_length_m = sum(
            corridor.length for corridor in flown_corridors
        ) + sum(corridor.length for corridor in corridors)
        vehicle.unimpeded_duration_s = unimpeded_s
        vehicle.aci_route_override = True

    def _release_stale_route_resources(self, vehicle, new_corridors) -> None:
        """Release reservations that no longer belong to an active route.

        A terminal slot for the zone physically occupied at the instant of a
        diversion is preserved; all future old-route queues/reservations are
        released and will be reacquired from the new 3-D route as needed.
        """
        current = vehicle._current_corridor()
        current_dist = float(vehicle.dynamics.true_state.dist_on_path)
        preserved_terminal_nodes = set()
        if current is not None:
            for zone in getattr(current, "terminal_zones", ()) or ():
                if zone.contains(current_dist, include_end=True):
                    preserved_terminal_nodes.add(zone.node)
        for node in list(getattr(vehicle, "_held_terminal_slots", {})):
            if node in preserved_terminal_nodes:
                continue
            vehicle.ops.release_vertiport_slot(node, vehicle)
            vehicle._held_terminal_slots.pop(node, None)

        next_controlled_node = current.end_node if current is not None else None
        for node in self.network.nodes.values():
            if node not in preserved_terminal_nodes:
                queue = getattr(node, "vertiport_queue", None)
                if queue is not None and vehicle in queue:
                    queue.remove(vehicle)
            if node is next_controlled_node:
                continue
            queue = getattr(node, "queue", None)
            if queue is not None and vehicle in queue:
                queue.remove(vehicle)
            if (
                getattr(node, "occupier", None) is vehicle
                or getattr(node, "reserved_by", None) is vehicle
            ):
                vehicle.ops.release_node_access(node, vehicle, self.time, force=True)

    # ------------------------------------------------------------------
    # ACI airspace-element domains
    # ------------------------------------------------------------------

    def corridor_get_ids(self) -> list[str]:
        return [str(corridor.corridor_id) for corridor in self.network.corridors.values()]

    def corridor_get_snapshot(self, corridor_id) -> dict:
        return build_corridor_snapshot(self, self._require_corridor(corridor_id))

    def junction_get_ids(self) -> list[str]:
        return [
            _public_node_id(node)
            for node in self.network.nodes.values()
            if node.node_type != NodeType.VERTIPORT and node.requires_access_control()
        ]

    def junction_get_snapshot(self, junction_id) -> dict:
        return build_node_snapshot(self, self._require_junction(junction_id))

    def vertiport_get_ids(self) -> list[str]:
        return [_public_node_id(node) for node in self.vertiports]

    def vertiport_get_snapshot(self, vertiport_id) -> dict:
        return build_node_snapshot(self, self._require_vertiport(vertiport_id))

    def corridor_close(self, corridor_id, *, duration=None, reason="aci") -> dict:
        corridor = self._require_corridor(corridor_id)
        return self._set_closure_override(
            "corridor", corridor, True, duration=duration, reason=reason
        )

    def corridor_open(self, corridor_id, *, reason="aci") -> dict:
        return self._set_closure_override(
            "corridor", self._require_corridor(corridor_id), False, reason=reason
        )

    def corridor_clear_closure_override(self, corridor_id) -> dict:
        return self._clear_closure_override("corridor", self._require_corridor(corridor_id))

    def junction_close(self, junction_id, *, duration=None, reason="aci") -> dict:
        return self._set_closure_override(
            "junction", self._require_junction(junction_id), True, duration=duration, reason=reason
        )

    def junction_open(self, junction_id, *, reason="aci") -> dict:
        return self._set_closure_override(
            "junction", self._require_junction(junction_id), False, reason=reason
        )

    def junction_clear_closure_override(self, junction_id) -> dict:
        return self._clear_closure_override("junction", self._require_junction(junction_id))

    def vertiport_close(self, vertiport_id, *, duration=None, reason="aci") -> dict:
        return self._set_closure_override(
            "vertiport",
            self._require_vertiport(vertiport_id),
            True,
            duration=duration,
            reason=reason,
        )

    def vertiport_open(self, vertiport_id, *, reason="aci") -> dict:
        return self._set_closure_override(
            "vertiport", self._require_vertiport(vertiport_id), False, reason=reason
        )

    def vertiport_clear_closure_override(self, vertiport_id) -> dict:
        return self._clear_closure_override("vertiport", self._require_vertiport(vertiport_id))

    def corridor_set_speed_restriction(self, corridor_id, *, speed) -> dict:
        corridor = self._require_corridor(corridor_id)
        speed = _finite_float(
            speed,
            "Corridor speed restriction",
            minimum=0.0,
            inclusive=False,
        )
        self._remember_baseline("corridor", corridor, "speed_mps")
        self.netops.element_manager.set_corridor_speed(corridor, speed)
        self._element_override("corridor", corridor)["speed_limit"] = speed
        return self._aci_result("corridor_set_speed_restriction", corridor_id, speed=speed)

    def corridor_clear_speed_restriction(self, corridor_id) -> dict:
        corridor = self._require_corridor(corridor_id)
        baseline = self._restore_baseline("corridor", corridor, "speed_mps")
        if baseline is not _NO_BASELINE:
            corridor.speed_mps = None if baseline is _MISSING else baseline
            self.network.refresh_routing_weights()
        self._element_override("corridor", corridor).pop("speed_limit", None)
        return self._aci_result("corridor_clear_speed_restriction", corridor_id)

    def corridor_set_capacity(self, corridor_id, *, capacity_veh_per_hour) -> dict:
        corridor = self._require_corridor(corridor_id)
        value = _finite_float(
            capacity_veh_per_hour,
            "Corridor capacity",
            minimum=0.0,
            inclusive=False,
        )
        self._remember_baseline("corridor", corridor, "aci_capacity_per_hour")
        corridor.aci_capacity_per_hour = value
        self._element_override("corridor", corridor)["capacity"] = value
        if self.dcb_controller is not None:
            self.dcb_controller.set_capacity_override(corridor.corridor_id, value)
        return self._aci_result(
            "corridor_set_capacity",
            corridor_id,
            capacity=value,
            consumed=self.corridor_capacity_consumed(),
        )

    def corridor_capacity_consumed(self) -> bool:
        """Whether the active strategic model meters on corridor capacity.

        Only ``element_centric_dcb`` and ``capacity_limited_departure`` with
        ``capacity_scope`` ``route_bottleneck`` or ``resource_path`` read a
        corridor capacity. Under any other setup (no strategic model, the
        ``route``/``origin`` meter scopes, the 4-D and batch-DCB preflight
        models) a capacity override is recorded and reported but changes
        nothing, and ``corridor.setCapacity()`` says so through ``consumed``.
        """
        if self.dcb_controller is not None:
            return True
        meter = self.capacity_departure_controller
        if meter is None:
            return False
        scope = str(getattr(meter, "capacity_scope", "") or "").strip().lower()
        return scope in {"route_bottleneck", "resource_path"}

    def corridor_clear_capacity(self, corridor_id) -> dict:
        corridor = self._require_corridor(corridor_id)
        baseline = self._restore_baseline("corridor", corridor, "aci_capacity_per_hour")
        if baseline is _NO_BASELINE:
            pass
        elif baseline is _MISSING:
            if hasattr(corridor, "aci_capacity_per_hour"):
                delattr(corridor, "aci_capacity_per_hour")
        else:
            corridor.aci_capacity_per_hour = baseline
        self._element_override("corridor", corridor).pop("capacity", None)
        if self.dcb_controller is not None:
            self.dcb_controller.clear_capacity_override(corridor.corridor_id)
        return self._aci_result("corridor_clear_capacity", corridor_id)

    def corridor_set_tactical_rule(self, corridor_id, *, rule) -> dict:
        corridor = self._require_corridor(corridor_id)
        normalized = str(rule).strip().lower()
        allowed = available_models()["tactical"]["corridor"]
        if normalized not in allowed:
            raise ValueError(f"Unknown corridor tactical rule: {rule}")
        self._remember_baseline("corridor", corridor, "control_rule")
        corridor.control_rule = normalized
        self._element_override("corridor", corridor)["tactical_rule"] = normalized
        return self._aci_result("corridor_set_tactical_rule", corridor_id, rule=normalized)

    def corridor_clear_tactical_rule(self, corridor_id) -> dict:
        corridor = self._require_corridor(corridor_id)
        baseline = self._restore_baseline("corridor", corridor, "control_rule")
        if baseline is _MISSING:
            if hasattr(corridor, "control_rule"):
                delattr(corridor, "control_rule")
        elif baseline is not _NO_BASELINE:
            corridor.control_rule = baseline
        self._element_override("corridor", corridor).pop("tactical_rule", None)
        return self._aci_result("corridor_clear_tactical_rule", corridor_id)

    def junction_set_tactical_rule(self, junction_id, *, rule) -> dict:
        return self._set_node_tactical_rule(
            "junction", self._require_junction(junction_id), rule
        )

    def junction_clear_tactical_rule(self, junction_id) -> dict:
        return self._clear_node_tactical_rule("junction", self._require_junction(junction_id))

    def vertiport_set_tactical_rule(self, vertiport_id, *, rule) -> dict:
        return self._set_node_tactical_rule(
            "vertiport", self._require_vertiport(vertiport_id), rule
        )

    def vertiport_clear_tactical_rule(self, vertiport_id) -> dict:
        return self._clear_node_tactical_rule("vertiport", self._require_vertiport(vertiport_id))

    def vertiport_set_pad_capacity(self, vertiport_id, *, capacity) -> dict:
        node = self._require_vertiport(vertiport_id)
        value = _positive_integer(capacity, "Vertiport pad capacity")
        self._remember_baseline("vertiport", node, "pad_count")
        self.netops.element_manager.set_vertiport_capacity(node, value)
        self._element_override("vertiport", node)["pad_capacity"] = value
        return self._aci_result("vertiport_set_pad_capacity", vertiport_id, capacity=value)

    def vertiport_clear_pad_capacity(self, vertiport_id) -> dict:
        node = self._require_vertiport(vertiport_id)
        baseline = self._restore_baseline("vertiport", node, "pad_count")
        if baseline is not _NO_BASELINE:
            self.netops.element_manager.set_vertiport_capacity(node, baseline)
        self._element_override("vertiport", node).pop("pad_capacity", None)
        return self._aci_result("vertiport_clear_pad_capacity", vertiport_id)

    # ------------------------------------------------------------------
    # ACI environment domain
    # ------------------------------------------------------------------

    def environment_get_snapshot(self) -> dict:
        env = self.environment_model
        return {
            "mean_wind_x": float(env.mean_wind_x),
            "mean_wind_y": float(env.mean_wind_y),
            "gust_amplitude_x": float(env.gust_amplitude_x),
            "gust_amplitude_y": float(env.gust_amplitude_y),
            "gust_frequency": float(env.gust_frequency),
            "base_temperature": float(env.base_temperature),
            "base_density": float(env.base_density),
            "base_nav_quality": float(env.base_nav_quality),
            "base_comm_quality": float(env.base_comm_quality),
            "base_visibility_quality": float(env.base_visibility_quality),
            "control_source": (
                "aci" if self._aci_overrides["environment"] else "simulation_configuration"
            ),
            "overrides": dict(self._aci_overrides["environment"]),
        }

    def environment_get_sample(
        self,
        x,
        y,
        z,
        *,
        time=None,
        vicinity_density_veh_per_km=0.0,
        corridor_id=None,
    ) -> dict:
        sample_x = _finite_float(x, "Environment sample x")
        sample_y = _finite_float(y, "Environment sample y")
        sample_z = _finite_float(z, "Environment sample z")
        sample_time = (
            self.time
            if time is None
            else _finite_float(time, "Environment sample time")
        )
        density = _finite_float(
            vicinity_density_veh_per_km,
            "Vicinity density",
            minimum=0.0,
        )
        # With corridor_id the sample is what a vehicle on that corridor
        # experiences: its infrastructure-support qualities replace the base
        # nav/comm qualities, exactly as in the vehicle's own sample.
        corridor = (
            self._require_corridor(corridor_id)
            if corridor_id not in {None, ""}
            else None
        )
        sample = self.environment_model.sample(
            sample_x,
            sample_y,
            sample_z,
            sample_time,
            vicinity_density_vehpkm=density,
            corridor=corridor,
        )
        return {
            "wind_mps": [float(sample.wind_x), float(sample.wind_y), float(sample.wind_z)],
            "density_kgpm3": float(sample.density),
            "temperature_c": float(sample.temperature_c),
            "nav_quality": float(sample.nav_quality),
            "comm_quality": float(sample.comm_quality),
            "visibility_quality": float(sample.visibility_quality),
        }

    def environment_set_override(self, **parameters) -> dict:
        mapping = {
            "mean_wind_x": "mean_wind_x",
            "mean_wind_y": "mean_wind_y",
            "gust_amplitude_x": "gust_amplitude_x",
            "gust_amplitude_y": "gust_amplitude_y",
            "gust_frequency": "gust_frequency",
            "base_temperature": "base_temperature",
            "base_density": "base_density",
            "base_nav_quality": "base_nav_quality",
            "base_comm_quality": "base_comm_quality",
            "base_visibility_quality": "base_visibility_quality",
        }
        unknown = sorted(set(parameters) - set(mapping))
        if unknown:
            raise ValueError(f"Unknown environment override parameter(s): {', '.join(unknown)}")
        validated = {
            public_name: _finite_float(value, f"Environment parameter {public_name}")
            for public_name, value in parameters.items()
        }
        for name in ("gust_amplitude_x", "gust_amplitude_y", "gust_frequency"):
            if name in validated and validated[name] < 0.0:
                raise ValueError(f"Environment parameter {name} must be at least 0.0.")
        if "base_density" in validated and validated["base_density"] <= 0.0:
            raise ValueError("Environment parameter base_density must be greater than 0.0.")
        if "base_temperature" in validated and validated["base_temperature"] < -273.15:
            raise ValueError("Environment parameter base_temperature cannot be below absolute zero.")
        for name in ("base_nav_quality", "base_comm_quality", "base_visibility_quality"):
            if name in validated and not 0.0 <= validated[name] <= 1.0:
                raise ValueError(f"Environment parameter {name} must be between 0 and 1.")
        overridden = getattr(self.environment_model, "overridden_qualities", None)
        for public_name, numeric in validated.items():
            attr = mapping[public_name]
            if public_name not in self._aci_baselines["environment"]:
                self._aci_baselines["environment"][public_name] = getattr(self.environment_model, attr)
            setattr(self.environment_model, attr, numeric)
            self._aci_overrides["environment"][public_name] = numeric
            if overridden is not None and public_name in {"base_nav_quality", "base_comm_quality"}:
                overridden.add(public_name)
        return self._aci_result("environment_set_override", "environment", updated=validated)

    def environment_clear_override(self, *, parameter_names=None) -> dict:
        names = list(parameter_names or self._aci_overrides["environment"].keys())
        mapping = {
            "mean_wind_x": "mean_wind_x",
            "mean_wind_y": "mean_wind_y",
            "gust_amplitude_x": "gust_amplitude_x",
            "gust_amplitude_y": "gust_amplitude_y",
            "gust_frequency": "gust_frequency",
            "base_temperature": "base_temperature",
            "base_density": "base_density",
            "base_nav_quality": "base_nav_quality",
            "base_comm_quality": "base_comm_quality",
            "base_visibility_quality": "base_visibility_quality",
        }
        unknown = [name for name in names if name not in mapping]
        if unknown:
            raise ValueError(
                "Unknown environment override parameter(s): " + ", ".join(unknown)
            )
        # Report only what this call returned to the configured model: a name
        # with no active override had nothing to clear.
        cleared = [
            name for name in dict.fromkeys(names)
            if name in self._aci_overrides["environment"]
        ]
        overridden = getattr(self.environment_model, "overridden_qualities", None)
        for name in names:
            if name in self._aci_baselines["environment"]:
                setattr(
                    self.environment_model,
                    mapping[name],
                    self._aci_baselines["environment"].pop(name),
                )
            self._aci_overrides["environment"].pop(name, None)
            if overridden is not None:
                overridden.discard(name)
        return self._aci_result("environment_clear_override", "environment", cleared=cleared)

    def _require_vehicle(self, vehicle_id):
        key = str(vehicle_id)
        for vehicle in self.drones:
            if vehicle.drone_id == key:
                return vehicle
        raise ValueError(f"Unknown vehicle_id: {key}")

    def _require_corridor(self, corridor_id):
        corridor = self.network.find_corridor(corridor_id)
        if corridor is None:
            raise ValueError(f"Unknown corridor_id: {corridor_id}")
        return corridor

    def _require_junction(self, junction_id):
        node = self.network.find_node(junction_id)
        if (
            node is None
            or node.node_type == NodeType.VERTIPORT
            or not node.requires_access_control()
        ):
            raise ValueError(f"Unknown junction_id: {junction_id}")
        return node

    def _require_vertiport(self, vertiport_id):
        node = self.network.find_node(vertiport_id)
        if node is None or node.node_type != NodeType.VERTIPORT:
            raise ValueError(f"Unknown vertiport_id: {vertiport_id}")
        return node

    def _aci_result(self, action, target_id, *, log=True, **fields) -> dict:
        result = {
            "ok": True,
            "action": str(action),
            "target_id": str(target_id),
            "time": float(self.time),
            **fields,
        }
        # The intervention log (and getStatistics()["aci_interventions"])
        # counts controller commands only; an automatic expiry is not one.
        if log:
            self.intervention_log.append(dict(result))
        return result

    def _element_override(self, domain, element) -> dict:
        return self._aci_overrides[domain].setdefault(_public_element_id(element), {})

    def _remember_baseline(self, domain, element, attr) -> None:
        key = (_public_element_id(element), attr)
        baselines = self._aci_baselines[domain]
        if key not in baselines:
            baselines[key] = getattr(element, attr, _MISSING)

    def _restore_baseline(self, domain, element, attr):
        return self._aci_baselines[domain].pop(
            (_public_element_id(element), attr),
            _NO_BASELINE,
        )

    def _set_closure_override(
        self,
        domain,
        element,
        closed,
        *,
        duration=None,
        reason="aci",
    ) -> dict:
        effective_duration = None
        if closed:
            effective_duration = (
                max(0.0, self.simulation_end_s - self.time)
                if duration is None
                else _finite_float(
                    duration, "Closure duration", minimum=0.0, inclusive=False
                )
            )
        self._remember_baseline(domain, element, "closed_until_s")
        self._remember_baseline(domain, element, "closure_reason")
        entry = self._element_override(domain, element)
        entry["closure_state"] = "closed" if closed else "open"
        entry["closure_reason"] = str(reason or "aci")
        key = (domain, _public_element_id(element))
        if closed and duration is None:
            self._aci_open_ended_closures.add(key)
        else:
            self._aci_open_ended_closures.discard(key)
        if closed:
            until_s = self.time + effective_duration
            entry["closed_until"] = until_s
            # An open-ended closure is reported as lasting until the run end,
            # but the element itself stays closed past it: an element whose
            # closure ends exactly at the run end reopens on the final step,
            # so vehicles held behind it were released at t = end.
            element_duration = (
                effective_duration + _OPEN_ENDED_CLOSURE_MARGIN_S
                if duration is None
                else effective_duration
            )
            self.netops.element_manager.close_element(
                element, self.time, element_duration, entry["closure_reason"]
            )
        else:
            entry["closed_until"] = None
            self.netops.element_manager.open_element(element)
        return self._aci_result(
            f"{domain}_{'close' if closed else 'open'}",
            _public_element_id(element),
            closed=bool(closed),
            closed_until=entry["closed_until"],
            reason=entry["closure_reason"],
        )

    def _clear_closure_override(self, domain, element, *, log=True) -> dict:
        self._aci_open_ended_closures.discard((domain, _public_element_id(element)))
        entry = self._element_override(domain, element)
        entry.pop("closure_state", None)
        entry.pop("closed_until", None)
        entry.pop("closure_reason", None)
        baseline_until = self._restore_baseline(domain, element, "closed_until_s")
        baseline_reason = self._restore_baseline(domain, element, "closure_reason")
        if baseline_until is not _NO_BASELINE:
            element.closed_until_s = float(baseline_until)
        if baseline_reason is not _NO_BASELINE:
            element.closure_reason = str(baseline_reason)
        return self._aci_result(
            f"{domain}_clear_closure_override", _public_element_id(element), log=log
        )

    def _enforce_aci_element_overrides(self) -> None:
        """Apply the ACI overlay after internal policies on every operation cycle."""
        for domain in ("corridor", "junction", "vertiport"):
            for element_id, entry in list(self._aci_overrides[domain].items()):
                state = entry.get("closure_state")
                element = (
                    self.network.find_corridor(element_id)
                    if domain == "corridor"
                    else self.network.find_node(element_id)
                )
                if element is None:
                    continue
                if domain == "corridor":
                    if "speed_limit" in entry:
                        self.netops.element_manager.set_corridor_speed(
                            element, entry["speed_limit"]
                        )
                    if "capacity" in entry and self.dcb_controller is not None:
                        self.dcb_controller.set_capacity_override(
                            element.corridor_id, entry["capacity"]
                        )
                    if "tactical_rule" in entry:
                        element.control_rule = entry["tactical_rule"]
                elif domain == "junction" and "tactical_rule" in entry:
                    element.priority_rule = entry["tactical_rule"]
                elif domain == "vertiport":
                    if "pad_capacity" in entry:
                        self.netops.element_manager.set_vertiport_capacity(
                            element, entry["pad_capacity"]
                        )
                    if "tactical_rule" in entry:
                        element.terminal_control_rule = entry["tactical_rule"]
                if not state:
                    continue
                if state == "open":
                    self.netops.element_manager.open_element(element)
                    continue
                until_s = float(entry.get("closed_until", self.time))
                if (domain, element_id) in self._aci_open_ended_closures:
                    until_s = (
                        max(until_s, self.simulation_end_s)
                        + _OPEN_ENDED_CLOSURE_MARGIN_S
                    )
                elif self.time >= until_s - 1e-9:
                    self._clear_closure_override(domain, element, log=False)
                    continue
                element.closed_until_s = until_s
                element.closure_reason = str(entry.get("closure_reason", "aci"))

    def _capture_internal_element_underlay(self, applied_decisions) -> None:
        """Advance dynamic internal state hidden by an active ACI overlay.

        Element attributes hold the *effective* state, so an ACI open/close
        command temporarily masks contingency decisions.  For properties that
        an internal policy changed this cycle, update the saved underlay from
        the decision itself before re-applying ACI.  Clearing or expiring the
        override then reveals the latest internal state rather than the stale
        value captured when the override was first installed.
        """
        for decision in applied_decisions or ():
            if getattr(decision, "kind", "") != "close_element":
                continue
            target_kind = str(getattr(decision, "target_kind", "") or "")
            target_id = str(getattr(decision, "target_id", "") or "")
            if target_kind == "corridor":
                domain = "corridor"
                element = self.network.find_corridor(target_id)
            else:
                element = self.network.find_node(target_id)
                if element is None:
                    continue
                domain = (
                    "vertiport"
                    if element.node_type == NodeType.VERTIPORT
                    else "junction"
                )
            if element is None:
                continue
            entry = self._aci_overrides.get(domain, {}).get(
                _public_element_id(element), {}
            )
            if "closure_state" not in entry:
                continue

            until_key = (_public_element_id(element), "closed_until_s")
            reason_key = (_public_element_id(element), "closure_reason")
            baselines = self._aci_baselines[domain]
            prior_until = baselines.get(until_key, 0.0)
            if prior_until in {_MISSING, _NO_BASELINE, None}:
                prior_until = 0.0
            prior_until = float(prior_until)
            if prior_until <= self.time + 1e-9:
                prior_until = 0.0
            params = getattr(decision, "params", {}) or {}
            duration_s = _finite_float(
                params.get("duration_s", 0.0),
                "Internal closure duration",
                minimum=0.0,
            )
            baselines[until_key] = max(prior_until, self.time + duration_s)
            baselines[reason_key] = str(
                params.get("reason", getattr(decision, "policy", "internal"))
            )

    def _set_node_tactical_rule(self, domain, node, rule) -> dict:
        normalized = str(rule).strip().lower()
        category = "vertiport" if domain == "vertiport" else "intersection"
        if normalized not in available_models()["tactical"][category]:
            raise ValueError(f"Unknown {domain} tactical rule: {rule}")
        attr = "terminal_control_rule" if domain == "vertiport" else "priority_rule"
        self._remember_baseline(domain, node, attr)
        setattr(node, attr, normalized)
        self._element_override(domain, node)["tactical_rule"] = normalized
        return self._aci_result(
            f"{domain}_set_tactical_rule", _public_node_id(node), rule=normalized
        )

    def _clear_node_tactical_rule(self, domain, node) -> dict:
        attr = "terminal_control_rule" if domain == "vertiport" else "priority_rule"
        baseline = self._restore_baseline(domain, node, attr)
        if baseline is _NO_BASELINE:
            pass
        elif baseline is _MISSING:
            if hasattr(node, attr):
                delattr(node, attr)
        else:
            setattr(node, attr, baseline)
        self._element_override(domain, node).pop("tactical_rule", None)
        return self._aci_result(f"{domain}_clear_tactical_rule", _public_node_id(node))

    def _sync_dcb_request_state(self, record) -> None:
        """Keep the internal DCB queues subordinate to RequestLedger/ACI state."""

        controller = self.dcb_controller
        if controller is None:
            return
        if record.execution_finalized:
            controller.discard_request(record.request_id)
        elif record.decision_override is not None:
            controller.suspend_request_for_aci(record.request_id)
        else:
            controller.resume_request_from_aci(record.request_id)

    def _sync_all_dcb_request_states(self) -> None:
        if self.dcb_controller is None:
            return
        for request_id in self.request_ledger.ids():
            self._sync_dcb_request_state(self.request_ledger.require(request_id))

    def request_submit(
        self,
        *,
        origin,
        destination,
        requested_departure_time=None,
        vehicle_type=None,
        priority_class="regular",
        priority_rank=0,
        service_class="",
        max_delay=0.0,
        route=None,
        route_id="",
        request_id="",
        source="aci",
    ) -> dict:
        """Submit one demand request without creating a vehicle immediately.

        The request is visible through ACI before release.  With no internal
        strategic model, its default decision is confirmation at the requested
        departure time; ACI may override that decision before execution.
        Runtime requests join the rolling 4-D optimizer when it is active.  A
        frozen batch 4-D schedule cannot be reopened, so such a request remains
        pending until ACI explicitly confirms/delays/declines it.
        """
        if self.time >= self.simulation_end_s - 1e-9:
            raise ValueError("Cannot submit a request after the simulation horizon.")
        start_node = self.network.find_node(origin)
        end_node = self.network.find_node(destination)
        if start_node is None:
            raise ValueError(f"Unknown origin node: {origin}")
        if end_node is None:
            raise ValueError(f"Unknown destination node: {destination}")
        if start_node.node_type != NodeType.VERTIPORT or end_node.node_type != NodeType.VERTIPORT:
            raise ValueError("Requests must use vertiport origin and destination nodes.")
        path_corridors = self._path_corridors_from_route(route) if route else None
        if path_corridors is not None:
            self._validate_route_path(path_corridors, start_node, end_node)
            if vehicle_type:
                selected_type = normalize_vehicle_type(vehicle_type)
                incompatible = [
                    corridor.corridor_id
                    for corridor in path_corridors
                    if not corridor.allows_vehicle(selected_type)
                ]
                if incompatible:
                    raise ValueError(
                        f"Explicit route does not allow {selected_type}: "
                        + ", ".join(incompatible)
                    )
        requested_departure = (
            float(self.time)
            if requested_departure_time in {None, ""}
            else _finite_float(
                requested_departure_time,
                "Requested departure time",
            )
        )
        if requested_departure >= self.simulation_end_s - 1e-9:
            raise ValueError(
                "Requested departure time must be before the simulation end time."
            )
        if requested_departure < self.time - 1e-9:
            raise ValueError(
                "Requested departure time cannot be earlier than the current simulation time."
            )
        priority = _positive_integer(priority_rank, "Priority rank") if priority_rank else 0
        maximum_delay = _finite_float(max_delay or 0.0, "Maximum delay", minimum=0.0)
        record = self.request_ledger.create(
            request_id=str(request_id or ""),
            origin_node=start_node,
            destination_node=end_node,
            requested_departure_time_s=requested_departure,
            current_time_s=self.time,
            current_step=self._step_index,
            source=str(source or "aci"),
            vehicle_type=normalize_vehicle_type(vehicle_type) if vehicle_type else "",
            priority_class=str(priority_class or "regular"),
            priority_rank=priority,
            service_class=str(service_class or ""),
            max_delay_s=maximum_delay,
            path_corridors=path_corridors,
            route_id=str(route_id or ""),
            default_action=(
                None
                if (
                    self.strategic_model in DCB_STRATEGIC_MODES
                    or self.strategic_model in PREFLIGHT_BATCH_MODES
                )
                else (
                    "hold"
                    if self.strategic_model in CAPACITY_LIMITED_DEPARTURE_MODES
                    else "confirm"
                )
            ),
            default_source=(
                "internal:none" if not self.strategic_model else f"internal:{self.strategic_model}"
            ),
        )
        self.requested_count += 1
        if record.priority_rank > 0:
            self.priority_requested_count += 1
        if self.strategic_model in DCB_STRATEGIC_MODES:
            self._strategic_request_payloads[record.request_id] = {
                "request_id": record.request_id,
                "start_node": start_node,
                "end_node": end_node,
                "desired_departure_s": requested_departure,
                "departure_time_s": requested_departure,
                "vehicle_type": record.vehicle_type or None,
                "priority_class": record.priority_class,
                "priority_rank": record.priority_rank,
                "service_class": record.service_class,
                "path_corridors": path_corridors,
                "route_id": record.route_id,
                "source": "aci",
            }
        elif self._rolling_4d is not None:
            planning_vehicle_type = record.vehicle_type or self._select_vehicle_type(
                start_node,
                end_node,
                current_time=self.time,
                avoid_closed=True,
            )
            rolling_request = self._rolling_4d.add_request(
                {
                    "request_id": record.request_id,
                    "desired_departure": requested_departure,
                    "start_node": start_node,
                    "end_node": end_node,
                    "vehicle_type": planning_vehicle_type,
                    "priority_class": record.priority_class,
                    "priority_rank": record.priority_rank,
                    "service_class": record.service_class,
                    "path_corridors": path_corridors,
                    "route_id": record.route_id,
                }
            )
            record.vehicle_type = planning_vehicle_type
            self._strategic_request_payloads[record.request_id] = rolling_request
        elif self.strategic_model in CAPACITY_LIMITED_DEPARTURE_MODES:
            if requested_departure > self.time + 1e-9:
                self._deferred_capacity_records.append(record)
            else:
                self.capacity_departure_controller.add_request_record(record, sim=self)
        return self._aci_result(
            "request_submit",
            record.request_id,
            request_id=record.request_id,
            request=record.snapshot(),
        )

    def request_get_ids(self, status=None, source=None) -> list[str]:
        return self.request_ledger.ids(status=status, source=source)

    def request_get_pending_ids(self) -> list[str]:
        return [
            request_id
            for request_id in self.request_ledger.ids()
            if not self.request_ledger.require(request_id).execution_finalized
        ]

    def request_get_snapshot(self, request_id=None, *, status=None, source=None):
        if request_id not in {None, ""}:
            records = [self.request_ledger.require(str(request_id))]
        else:
            records = [
                self.request_ledger.require(item)
                for item in self.request_ledger.ids(status=status, source=source)
            ]
        snapshots = []
        for record in records:
            snapshot = record.snapshot()
            snapshot["reservations"] = deepcopy(
                getattr(record, "reservations", []) or []
            )
            snapshots.append(snapshot)
        return snapshots[0] if request_id not in {None, ""} else snapshots

    def request_get_summary(self) -> dict:
        return self.request_ledger.summary()

    def request_get_od_summary(self) -> list[dict]:
        return self.request_ledger.od_summary()

    def request_set_override(self, request_id, action, **parameters) -> dict:
        record = self.request_ledger.require(request_id)
        if record.execution_finalized:
            raise ValueError(
                f"Request {record.request_id} is already {record.status.lower()}; "
                "its strategic decision can no longer be changed."
            )
        normalized_action = str(action).strip().lower()
        if normalized_action not in OVERRIDE_ACTIONS:
            raise ValueError(f"Unsupported request decision: {action}")
        if normalized_action == "delay":
            has_delay = parameters.get("delay") not in {None, ""}
            has_departure = parameters.get("departure_time") not in {None, ""}
            if has_delay == has_departure:
                raise ValueError(
                    "delay requires exactly one of delay or departure_time."
                )
            if has_delay:
                parameters["delay"] = _finite_float(
                    parameters["delay"],
                    "Request delay",
                    minimum=0.0,
                    inclusive=False,
                )
                delayed_departure_s = (
                    max(float(self.time), float(record.scheduled_departure_time_s))
                    + parameters["delay"]
                )
                if delayed_departure_s >= self.simulation_end_s - 1e-9:
                    raise ValueError(
                        "Scheduled departure time must be before the simulation end time."
                    )
        if parameters.get("departure_time") not in {None, ""}:
            departure_s = _finite_float(
                parameters["departure_time"], "Scheduled departure time"
            )
            if departure_s >= self.simulation_end_s - 1e-9:
                raise ValueError(
                    "Scheduled departure time must be before the simulation end time."
                )
            earliest_s = max(float(self.time), float(record.requested_departure_time_s))
            if normalized_action == "delay":
                earliest_s = max(earliest_s, float(record.scheduled_departure_time_s))
                if departure_s <= earliest_s + 1e-9:
                    raise ValueError(
                        "A delayed departure time must be later than the current/requested schedule."
                    )
            elif departure_s < earliest_s - 1e-9:
                raise ValueError(
                    "Scheduled departure time cannot be earlier than the current/requested time."
                )
            parameters["departure_time"] = departure_s
        if parameters.get("until") not in {None, ""}:
            until_s = _finite_float(parameters["until"], "Hold-until time")
            if until_s >= self.simulation_end_s - 1e-9:
                raise ValueError("Hold-until time must be before the simulation end time.")
            if until_s <= self.time + 1e-9:
                raise ValueError("Hold-until time must be later than the current simulation time.")
            parameters["until"] = until_s
        route = parameters.pop("route", None)
        path_corridors = None
        if route is not None:
            path_corridors = self._path_corridors_from_route(route)
            self._validate_route_path(
                path_corridors,
                record.origin_node,
                record.destination_node,
            )
            if record.vehicle_type:
                incompatible = [
                    corridor.corridor_id
                    for corridor in path_corridors
                    if not corridor.allows_vehicle(record.vehicle_type)
                ]
                if incompatible:
                    raise ValueError(
                        f"Explicit route does not allow {record.vehicle_type}: "
                        + ", ".join(incompatible)
                    )
        if path_corridors is not None:
            parameters["route"] = [
                str(corridor.corridor_id) for corridor in path_corridors
            ]
        record = self.request_ledger.set_override(
            request_id,
            normalized_action,
            current_time_s=self.time,
            source="aci",
            **parameters,
        )
        if path_corridors is not None:
            record.apply_route_override(path_corridors)
        self._sync_dcb_request_state(record)
        return self._aci_result(
            f"request_{normalized_action}",
            record.request_id,
            request_id=record.request_id,
            request=record.snapshot(),
        )

    def request_clear_override(self, request_id) -> dict:
        record = self.request_ledger.clear_override(request_id, current_time_s=self.time)
        self._sync_dcb_request_state(record)
        return self._aci_result(
            "request_clear_decision_override",
            record.request_id,
            request_id=record.request_id,
            request=record.snapshot(),
        )

    def request_cancel(self, request_id, *, reason="aci") -> dict:
        record = self.request_ledger.require(request_id)
        if record.source != "aci":
            raise ValueError(
                "cancel represents demand-owner withdrawal and is only valid for "
                "requests submitted through ACI; use decline for an operator decision."
            )
        return self.request_set_override(request_id, "cancel", reason=reason)

    def _register_demand_request(
        self,
        request,
        *,
        default_action="confirm",
        default_source="internal:none",
        count_request=True,
        request_id="",
        scheduled_departure_time_s=None,
        speed_profile=None,
    ):
        """Convert a demand-generator payload into a stable request record."""
        start_node = request.get("start_node") or request.get("origin")
        end_node = request.get("end_node") or request.get("destination")
        if start_node is None or end_node is None:
            raise ValueError("Demand request is missing its origin or destination node.")
        if not request_id:
            self._demand_request_counter += 1
            request_id = f"Q{self._demand_request_counter}"
        requested_departure = float(
            request.get(
                "requested_departure_time_s",
                request.get(
                    "desired_departure_s",
                    request.get(
                        "desired_departure",
                        request.get(
                            "departure_time_s",
                            request.get("arrival_time_s", self.time),
                        ),
                    ),
                ),
            )
        )
        selected_vehicle_type = request.get("vehicle_type") or ""
        record = self.request_ledger.create(
            request_id=request_id,
            origin_node=start_node,
            destination_node=end_node,
            requested_departure_time_s=requested_departure,
            scheduled_departure_time_s=scheduled_departure_time_s,
            current_time_s=self.time,
            current_step=self._step_index,
            source=str(request.get("source", "demand") or "demand"),
            vehicle_type=selected_vehicle_type,
            priority_class=request.get("priority_class", "regular"),
            priority_rank=request.get("priority_rank", 0),
            service_class=request.get("service_class", ""),
            max_delay_s=request.get(
                "max_delay_s",
                self.strategic_planning_cfg.get("max_departure_delay", 0.0),
            ),
            path_corridors=request.get("path_corridors"),
            route_id=request.get("route_id", ""),
            demand_id=request.get("demand_id", ""),
            speed_profile=speed_profile or request.get("speed_profile"),
            default_action=default_action,
            default_source=default_source,
        )
        request["request_id"] = record.request_id
        self._strategic_request_payloads[record.request_id] = request
        if count_request:
            self.requested_count += 1
            if record.priority_rank > 0:
                self.priority_requested_count += 1
        return record

    def _release_request_record(self, record) -> bool:
        """Create the vehicle for an effective confirm/delay decision."""
        # The ledger is the authoritative exactly-once release boundary.  A
        # stale proposal retained by an internal strategic controller must
        # never be able to create a second vehicle for the same request.
        if record.execution_finalized:
            return False
        start_node = record.origin_node
        end_node = record.destination_node
        vehicle_type = record.vehicle_type or None
        if vehicle_type is None and record.priority_rank > 0:
            vehicle_type = self.priority_vehicle_type
        if vehicle_type is None:
            vehicle_type = self._select_vehicle_type(
                start_node,
                end_node,
                current_time=self.time,
                avoid_closed=True,
            )
        effective_decision = record.effective_decision or {}
        override_route = (
            effective_decision.get("route")
            if record.decision_override is not None
            else None
        )
        if override_route:
            # The ACI route is authoritative over any internal planner update.
            # Resolve it again at the execution boundary so an internal
            # capacity/4-D cycle cannot silently replace it just before spawn.
            path_corridors = self._path_corridors_from_route(override_route)
            self._validate_route_path(path_corridors, start_node, end_node)
            record.apply_route_override(path_corridors)
        else:
            path_corridors = list(record.path_corridors or [])
        if not path_corridors:
            path_nodes = self.network.find_path(
                start_node,
                end_node,
                vehicle_type=vehicle_type,
                current_time=self.time,
                avoid_closed=True,
            )
            path_corridors = self.network.nodes_to_corridors(path_nodes) if path_nodes else []
        if (
            not path_corridors
            or start_node.is_temporarily_closed(self.time)
            or end_node.is_temporarily_closed(self.time)
            or any(corridor.is_temporarily_closed(self.time) for corridor in path_corridors)
            or any(not corridor.allows_vehicle(vehicle_type) for corridor in path_corridors)
        ):
            latest = record.requested_departure_time_s + record.max_delay_s
            if record.max_delay_s > 0.0 and self.time <= latest + 1e-9:
                return False
            self.request_ledger.mark_declined(record.request_id, current_time_s=self.time)
            if record.request_id not in self._counted_decline_request_ids:
                self.rejected_request_count += 1
                self._counted_decline_request_ids.add(record.request_id)
            self._refresh_scheduled_flight_progress()
            return False
        speed_profile = (
            self.speed_profile_planner.plan(path_corridors, vehicle_type)
            if override_route
            else (
                record.speed_profile
                or self.speed_profile_planner.plan(path_corridors, vehicle_type)
            )
        )
        drone = self.spawn_drone(
            start_vp=start_node,
            end_vp=end_node,
            path_corridors=path_corridors,
            start_time=max(record.scheduled_departure_time_s, self.time),
            vehicle_type=vehicle_type,
            speed_profile=speed_profile,
            priority_class=record.priority_class,
            priority_rank=record.priority_rank,
            service_class=record.service_class,
            request_id=record.request_id,
            route_id=record.route_id,
            return_drone=True,
        )
        if drone is None:
            return False
        record.path_corridors = path_corridors
        record.route = [corridor.corridor_id for corridor in path_corridors]
        record.speed_profile = speed_profile
        record.vehicle_type = vehicle_type
        self.request_ledger.mark_released(
            record.request_id,
            vehicle_id=drone.drone_id,
            current_time_s=self.time,
        )
        if record.request_id not in self._preplanned_request_ids:
            self.planned_count += 1
            if record.priority_rank > 0:
                self.priority_planned_count += 1
        self._refresh_scheduled_flight_progress()
        return True

    def _execute_request_ledger(self) -> None:
        for record in self.request_ledger.executable(
            current_time_s=self.time,
            current_step=self._step_index,
        ):
            action = (record.effective_decision or {}).get("action", "")
            if action in {"decline", "cancel"}:
                self.request_ledger.mark_declined(record.request_id, current_time_s=self.time)
                if (
                    action == "decline"
                    and record.request_id not in self._counted_decline_request_ids
                ):
                    self.rejected_request_count += 1
                    self._counted_decline_request_ids.add(record.request_id)
                self._refresh_scheduled_flight_progress()
                continue
            self._release_request_record(record)

    def _path_corridors_from_route(self, route):
        if route is None or route == "":
            return None
        if isinstance(route, str):
            corridor_ids = [item.strip() for item in route.split(",") if item.strip()]
        else:
            corridor_ids = [str(item).strip() for item in route if str(item).strip()]
        corridors = []
        for corridor_id in corridor_ids:
            corridor = self.network.find_corridor(corridor_id)
            if corridor is None:
                raise ValueError(f"Unknown corridor_id in route: {corridor_id}")
            corridors.append(corridor)
        return corridors

    @staticmethod
    def _validate_route_path(path_corridors, start_node, end_node) -> None:
        if not path_corridors:
            raise ValueError("Explicit route must include at least one corridor.")
        if path_corridors[0].start_node is not start_node:
            raise ValueError("Explicit route does not start at the requested origin.")
        if path_corridors[-1].end_node is not end_node:
            raise ValueError("Explicit route does not end at the requested destination.")
        for upstream, downstream in zip(path_corridors, path_corridors[1:]):
            if upstream.end_node is not downstream.start_node:
                raise ValueError("Explicit route corridor sequence is not connected.")

    def _speed_profile_text(self, speed_profile) -> str:
        pieces = []
        for row in speed_profile or []:
            pieces.append(
                "{cid}:{entry:.2f}-{peak:.2f}-{exit:.2f}".format(
                    cid=row.get("corridor_id", ""),
                    entry=float(row.get("entry_speed_mps", 0.0)),
                    peak=float(row.get("max_speed_mps", 0.0)),
                    exit=float(row.get("exit_speed_mps", 0.0)),
                )
            )
        return ";".join(pieces)

    def spawn_drone(
        self,
        start_vp=None,
        end_vp=None,
        path_corridors=None,
        start_time=None,
        vehicle_type=None,
        speed_profile=None,
        priority_class="regular",
        priority_rank=0,
        service_class="",
        request_id="",
        route_id="",
        return_drone=False,
    ):
        if not self.vertiport_od_pairs and (start_vp is None or end_vp is None):
            return None if return_drone else False
        explicit_vehicle_type = normalize_vehicle_type(vehicle_type) if vehicle_type else None

        if start_vp is None or end_vp is None:
            candidates = list(self.vertiport_od_pairs)
            # Picking the OD pair is a demand decision, so it draws from the
            # demand stream like the arrival times and the route choice do.
            self.random_streams.python(DEMAND).shuffle(candidates)
        else:
            candidates = [(start_vp, end_vp)]

        for candidate_start, candidate_end in candidates:
            selected_vehicle_type = explicit_vehicle_type or self._select_vehicle_type(
                candidate_start,
                candidate_end,
                current_time=self.time,
                avoid_closed=True,
            )
            candidate_corridors = path_corridors
            if candidate_corridors is None:
                path_nodes = self.network.find_path(
                    candidate_start,
                    candidate_end,
                    vehicle_type=selected_vehicle_type,
                    current_time=self.time,
                    avoid_closed=True,
                )
                candidate_corridors = self.network.nodes_to_corridors(path_nodes) if path_nodes else []

            if not candidate_corridors:
                continue
            drone = Drone(
                drone_id=f"D{self.drone_counter}",
                start_node=candidate_start,
                end_node=candidate_end,
                path_corridors=candidate_corridors,
                start_time=self.time if start_time is None else float(start_time),
                environment_model=self.environment_model,
                vehicle_type=selected_vehicle_type,
                speed_profile=speed_profile,
                priority_class=priority_class,
                priority_rank=priority_rank,
                service_class=service_class,
                request_id=request_id,
                route_id=route_id,
                traffic_awareness_provider=self.surv_service,
                tactical_cfg=self.tactical_cfg,
                ops=self.netops.ops_interface,
                random_streams=self.random_streams,
            )
            self.drones.append(drone)
            self.drone_counter += 1
            return drone if return_drone else True

        return None if return_drone else False

    def _make_4d_scheduler(self, cfg):
        return Preflight4DScheduler(
            self.network,
            self.vertiport_od_pairs,
            separation_time=float(cfg.get("separation_time", 20.0)),
            node_separation_time=float(cfg.get("node_separation_time", 10.0)),
            departure_search_step=float(cfg.get("departure_search_step", 1.0)),
            max_departure_delay=float(cfg.get("max_departure_delay", 900.0)),
            vehicle_type=self.vehicle_type,
            vehicle_types=self.vehicle_types,
            priority_vehicle_type=self.priority_vehicle_type,
            priority_node_ids=self._priority_node_ids(),
            medical_priority_od_node_ids=self.medical_priority_od_node_ids,
            settings=self.settings,
            random_streams=self.random_streams,
        )

    def _build_rolling_4d_scheduler(self, total_duration_s=None):
        cfg = self.strategic_planning_cfg
        planning_horizon = float(
            cfg.get("planning_horizon")
            or max(0.0, self.simulation_end_s - self.simulation_begin_s)
            or 3600.0
        )
        max_flights = cfg.get("max_flights", "")
        max_flights = None if max_flights in {"", None} else int(max_flights)

        scheduler = self._make_4d_scheduler(cfg)
        requests = scheduler.generate_requests(
            arrival_rate_per_sec=self.arrival_rate_per_sec,
            od_arrival_rates=self.od_arrival_rates,
            od_demand_streams=self._validated_od_demand_streams,
            route_demand_streams=self._validated_route_demand_streams,
            # Generate the complete demand input through the simulation end.
            # planning_horizon controls rolling visibility, not existence.
            planning_horizon=self.simulation_end_s,
            simulation_begin_s=self.simulation_begin_s,
            max_flights=None,
        )
        self.requested_count = scheduler.last_request_count
        self.priority_requested_count = scheduler.last_priority_request_count
        self.strategic_generation_time_s = scheduler.last_generation_time_s
        # Rolling-horizon demand exists before the first optimizer cycle.  Put
        # every generated request in the ledger now, with no internal decision
        # yet, so ACI can inspect or override future demand immediately.
        self._register_generated_4d_requests(requests)

        rolling = RollingHorizon4DOptScheduler(
            scheduler,
            replan_interval_s=float(cfg.get("fourd_replan_interval", 60.0) or 60.0),
            announce_lead_s=float(_configured(cfg, "fourd_announce_lead", 300.0)),
            commit_horizon_s=float(cfg.get("fourd_commit_horizon", 0.0) or 0.0) or None,
            optimize_iterations=int(_configured(cfg, "fourd_optimize_iterations", 240)),
            optimize_patience=int(_configured(cfg, "fourd_optimize_patience", 60)),
            planning_horizon=planning_horizon,
            max_flights=max_flights,
        )
        rolling.load_requests(requests)
        return rolling

    def _commit_rolling_4d_flights(self, newly_committed) -> None:
        """Apply one rolling optimizer cycle to existing ledger records."""
        rolling = self._rolling_4d

        # Expired or permanently unroutable requests are internal declines.
        # They were generated and registered earlier, so update in place rather
        # than creating a second request object.
        for request_id in rolling.last_declined_request_ids:
            if not request_id or request_id not in self.request_ledger.ids():
                continue
            record = self.request_ledger.require(request_id)
            if record.execution_finalized or record.decision_override is not None:
                continue
            self.request_ledger.set_default(
                request_id,
                "decline",
                current_time_s=self.time,
                source=f"internal:{self.strategic_model}",
                reason=rolling.last_decline_reasons.get(
                    request_id,
                    "4D request expired or has no routable path",
                ),
            )
            if request_id not in self._counted_decline_request_ids:
                self.rejected_request_count += 1
                self._counted_decline_request_ids.add(request_id)

        if newly_committed:
            newly_planned_ids = self._register_scheduled_flight_requests(
                newly_committed
            )
            self._scheduled_flights.extend(newly_committed)
            self._scheduled_flights.sort(key=lambda flight: flight.departure_time_s)
            self.planned_count += len(newly_planned_ids)
            self.priority_planned_count += sum(
                1
                for request_id in newly_planned_ids
                if self.request_ledger.require(request_id).priority_rank > 0
            )
            self._refresh_scheduled_flight_progress()
        self.strategic_compute_time_s = rolling.compute_time_s
        self.strategic_total_ground_delay_s = rolling.total_ground_delay_s
        self.strategic_optimize_iterations_used = getattr(
            rolling, "last_optimize_iterations_used", 0
        )
        self.strategic_optimize_terminated_by = getattr(
            rolling, "last_optimize_terminated_by", "not_optimized"
        )

    def _build_preflight_schedule(self, total_duration_s=None):
        cfg = self.strategic_planning_cfg
        planning_window_s = float(
            cfg.get("planning_horizon")
            or max(0.0, self.simulation_end_s - self.simulation_begin_s)
            or 3600.0
        )
        planning_end_s = min(
            self.simulation_end_s,
            self.simulation_begin_s + planning_window_s,
        )
        max_flights = cfg.get("max_flights", "")
        max_flights = None if max_flights in {"", None} else int(max_flights)

        scheduler = self._make_4d_scheduler(cfg)
        schedule = scheduler.build_schedule(
            arrival_rate_per_sec=self.arrival_rate_per_sec,
            od_arrival_rates=self.od_arrival_rates,
            od_demand_streams=self._validated_od_demand_streams,
            route_demand_streams=self._validated_route_demand_streams,
            planning_horizon=planning_end_s,
            demand_horizon_s=self.simulation_end_s,
            simulation_begin_s=self.simulation_begin_s,
            max_flights=max_flights,
            optimize=self.strategic_model in PREFLIGHT_4D_OPT_MODES,
            optimize_iterations=int(_configured(cfg, "fourd_optimize_iterations", 240)),
            optimize_patience=int(_configured(cfg, "fourd_optimize_patience", 60)),
        )
        self.requested_count = scheduler.last_request_count
        self.planned_count = scheduler.last_scheduled_count
        self.rejected_request_count = scheduler.last_rejected_count
        self.priority_requested_count = scheduler.last_priority_request_count
        self.priority_planned_count = scheduler.last_priority_scheduled_count
        # System-level demand-assignment computation time (isolated from
        # demand generation and from the fast-time vehicle loop).
        self.strategic_compute_time_s = scheduler.last_compute_time_s
        self.strategic_generation_time_s = scheduler.last_generation_time_s
        self.strategic_total_ground_delay_s = scheduler.last_total_ground_delay_s
        # A fixed iteration budget against a search space that grows with the
        # request count is a silent quality knob unless the run reports what it
        # spent and why it stopped.
        self.strategic_optimize_iterations_used = (
            scheduler.last_optimize_iterations_used
        )
        self.strategic_optimize_terminated_by = (
            scheduler.last_optimize_terminated_by
        )
        self._register_generated_4d_requests(
            scheduler.last_generated_requests,
            scheduled_flights=schedule,
            unscheduled_action="decline",
            unscheduled_reasons=scheduler.last_decline_reasons,
        )
        return schedule

    def _build_preflight_dcb_schedule(self, total_duration_s=None):
        """Batch element-centric DCB with order optimization (announced-ahead).

        The capacity envelope comes from the SAME calibration as the online
        DCB controller (DemandCapacityBalancingPolicy.bind_network), so the
        batch and online variants can never drift in capacity semantics; the
        demand generation, order optimizer, and lifecycle plumbing are shared
        with the 4D preflight path.
        """
        cfg = self.strategic_planning_cfg
        planning_window_s = float(
            cfg.get("planning_horizon")
            or max(0.0, self.simulation_end_s - self.simulation_begin_s)
            or 3600.0
        )
        planning_end_s = min(
            self.simulation_end_s,
            self.simulation_begin_s + planning_window_s,
        )
        max_flights = cfg.get("max_flights", "")
        max_flights = None if max_flights in {"", None} else int(max_flights)

        # Capacity reference: bind once, expose for run-level reproducibility
        # records (element capacities, integer quotas, effective windows).
        capacity_reference = DemandCapacityBalancingPolicy(cfg)
        capacity_reference.bind_network(self.network)
        self.dcb_capacity_reference = capacity_reference

        scheduler = PreflightDCBScheduler(
            self.network,
            self.vertiport_od_pairs,
            element_windows=capacity_reference._element_windows,
            smoothing_weight=float(cfg.get("dcb_opt_smoothing_weight", 0.0) or 0.0),
            spread_target_fraction=float(cfg.get("dcb_opt_spread_target", 0.0) or 0.0),
            # ``dcb_opt_spread_tolerance``, no ``_s``: RULE-1 makes SI base
            # units implicit in a config key, which is why every other duration
            # in this table -- separation_time, dcb_horizon,
            # max_departure_delay -- carries no suffix either. The key kept the
            # suffix for as long as it was unauthorable, and therefore
            # unchecked by the rule that governs the document it belongs to.
            spread_delay_tolerance_s=float(
                cfg.get("dcb_opt_spread_tolerance", 0.0) or 0.0
            ),
            separation_time=float(cfg.get("separation_time", 20.0)),
            node_separation_time=float(cfg.get("node_separation_time", 10.0)),
            departure_search_step=float(cfg.get("dcb_release_step", 1.0) or 1.0),
            max_departure_delay=float(cfg.get("max_departure_delay", 900.0)),
            vehicle_type=self.vehicle_type,
            vehicle_types=self.vehicle_types,
            priority_vehicle_type=self.priority_vehicle_type,
            priority_node_ids=self._priority_node_ids(),
            medical_priority_od_node_ids=self.medical_priority_od_node_ids,
            settings=self.settings,
            random_streams=self.random_streams,
        )
        schedule = scheduler.build_schedule(
            arrival_rate_per_sec=self.arrival_rate_per_sec,
            od_arrival_rates=self.od_arrival_rates,
            od_demand_streams=self._validated_od_demand_streams,
            route_demand_streams=self._validated_route_demand_streams,
            planning_horizon=planning_end_s,
            demand_horizon_s=self.simulation_end_s,
            simulation_begin_s=self.simulation_begin_s,
            max_flights=max_flights,
            optimize=True,
            optimize_iterations=int(_configured(cfg, "fourd_optimize_iterations", 240)),
            optimize_patience=int(_configured(cfg, "fourd_optimize_patience", 60)),
        )
        self.requested_count = scheduler.last_request_count
        self.planned_count = scheduler.last_scheduled_count
        self.rejected_request_count = scheduler.last_rejected_count
        self.priority_requested_count = scheduler.last_priority_request_count
        self.priority_planned_count = scheduler.last_priority_scheduled_count
        self.strategic_compute_time_s = scheduler.last_compute_time_s
        self.strategic_generation_time_s = scheduler.last_generation_time_s
        self.strategic_total_ground_delay_s = scheduler.last_total_ground_delay_s
        # A fixed iteration budget against a search space that grows with the
        # request count is a silent quality knob unless the run reports what it
        # spent and why it stopped.
        self.strategic_optimize_iterations_used = (
            scheduler.last_optimize_iterations_used
        )
        self.strategic_optimize_terminated_by = (
            scheduler.last_optimize_terminated_by
        )
        self._register_generated_4d_requests(
            scheduler.last_generated_requests,
            scheduled_flights=schedule,
            unscheduled_action="decline",
            unscheduled_reasons=scheduler.last_decline_reasons,
        )
        return schedule

    def _register_generated_4d_requests(
        self,
        requests,
        *,
        scheduled_flights=None,
        unscheduled_action=None,
        unscheduled_reasons=None,
    ) -> None:
        """Create exactly one ledger record per generated 4-D request."""
        flights_by_index = {
            int(flight.request_index): flight for flight in (scheduled_flights or [])
        }
        for request in requests or []:
            request_index = int(request.get("index", -1))
            request_id = str(
                request.get("request_id", "")
                or (f"Q4D{request_index + 1}" if request_index >= 0 else "")
            )
            if request_id in self.request_ledger.ids():
                raise ValueError(f"Duplicate generated 4-D request ID: {request_id}")
            payload = {
                "start_node": request["start_node"],
                "end_node": request["end_node"],
                "requested_departure_time_s": float(request["desired_departure"]),
                "desired_departure_s": float(request["desired_departure"]),
                "vehicle_type": request.get("vehicle_type", ""),
                "priority_class": request.get("priority_class", "regular"),
                "priority_rank": request.get("priority_rank", 0),
                "service_class": request.get("service_class", ""),
                "path_corridors": request.get("path_corridors"),
                "route_id": request.get("route_id", ""),
                "source": "demand",
            }
            record = self._register_demand_request(
                payload,
                request_id=request_id,
                default_action=None,
                default_source=f"internal:{self.strategic_model}",
                count_request=False,
            )
            request["request_id"] = record.request_id
            flight = flights_by_index.get(request_index)
            if flight is not None:
                self._update_scheduled_flight_request(flight)
            elif unscheduled_action:
                decline_reason = (unscheduled_reasons or {}).get(
                    request_index,
                    "No conflict-free 4D plan within the configured delay budget",
                )
                self.request_ledger.set_default(
                    record.request_id,
                    unscheduled_action,
                    current_time_s=self.time,
                    source=f"internal:{self.strategic_model}",
                    reason=decline_reason,
                )
                if unscheduled_action == "decline":
                    self._counted_decline_request_ids.add(record.request_id)

    def _register_scheduled_flight_requests(self, flights) -> list[str]:
        """Update rolling-horizon ledger records with committed 4-D plans."""
        newly_planned_ids = []
        for flight in flights or []:
            request_id = str(getattr(flight, "request_id", "") or "")
            if not request_id:
                request_index = int(getattr(flight, "request_index", -1))
                request_id = f"Q4D{request_index + 1}" if request_index >= 0 else ""
            if request_id not in self.request_ledger.ids():
                raise ValueError(
                    f"Committed 4-D flight has no generated request record: {request_id}"
                )
            was_preplanned = request_id in self._preplanned_request_ids
            self._update_scheduled_flight_request(flight)
            if not was_preplanned:
                newly_planned_ids.append(request_id)
        return newly_planned_ids

    def _update_scheduled_flight_request(self, flight) -> None:
        """Attach an internal 4-D decision to an existing request record."""
        request_id = str(getattr(flight, "request_id", "") or "")
        if not request_id:
            request_index = int(getattr(flight, "request_index", -1))
            request_id = f"Q4D{request_index + 1}" if request_index >= 0 else ""
        record = self.request_ledger.require(request_id)
        flight.request_id = record.request_id
        record.scheduled_departure_time_s = float(flight.departure_time_s)
        record.update_internal_route(
            flight.path_corridors,
            speed_profile=flight.speed_profile,
            route_id=getattr(flight, "route_id", ""),
        )
        record.vehicle_type = flight.vehicle_type
        # Reservations are runtime planning data.  Request snapshots expose a
        # defensive copy without leaking mutable scheduler state.
        record.reservations = deepcopy(flight.reservations)
        self.request_ledger.set_default(
            record.request_id,
            "confirm",
            current_time_s=self.time,
            source=f"internal:{self.strategic_model}",
            scheduled_departure_time=float(flight.departure_time_s),
        )
        payload = self._strategic_request_payloads.get(record.request_id)
        if payload is not None:
            payload["path_corridors"] = list(flight.path_corridors)
            payload["speed_profile"] = flight.speed_profile
            payload["reservations"] = deepcopy(flight.reservations)
            payload["scheduled_departure_time_s"] = float(
                flight.departure_time_s
            )
        self._preplanned_request_ids.add(record.request_id)

    def _priority_node_ids(self):
        raw = self.strategic_planning_cfg.get("priority_node_ids", "")
        if raw is None or raw == "":
            return []
        if isinstance(raw, (list, tuple, set)):
            tokens = [str(item).strip() for item in raw if str(item).strip()]
        else:
            tokens = [item.strip() for item in str(raw).split(",") if item.strip()]
        return [
            getattr(self.network.find_node(token), "node_id", token)
            for token in tokens
        ]

    def _medical_priority_od_node_ids(self):
        raw = self.strategic_planning_cfg.get("medical_priority_od_node_ids", "")
        if raw is None or raw == "":
            return set()
        if isinstance(raw, (list, tuple, set)):
            tokens = [str(item).strip() for item in raw if str(item).strip()]
        else:
            tokens = [item.strip() for item in str(raw).split(",") if item.strip()]
        return {
            getattr(self.network.find_node(token), "node_id", token)
            for token in tokens
        }

    def _is_medical_priority_od(self, start_node, end_node) -> bool:
        if not self.medical_priority_od_node_ids:
            priority_ids = set(self._priority_node_ids())
            if not priority_ids:
                return False
            return bool({_public_node_id(start_node), _public_node_id(end_node)} & priority_ids)
        return {_public_node_id(start_node), _public_node_id(end_node)} == self.medical_priority_od_node_ids

    def _refresh_scheduled_flight_progress(self) -> None:
        """Maintain the legacy analysis progress counter without spawning."""
        self._next_scheduled_flight_idx = 0
        for flight in self._scheduled_flights:
            request_id = str(getattr(flight, "request_id", "") or "")
            if not request_id or request_id not in self.request_ledger.ids():
                break
            if not self.request_ledger.require(request_id).execution_finalized:
                break
            self._next_scheduled_flight_idx += 1

    def _execute_flight_decisions(self, applied_decisions) -> None:
        """Realize flight-level policy decisions (the demand executor role).

        Decision records in the policy log are normalized (identifiers and
        scalars only); the executable request payloads are drained from the
        issuing policy. Each release is validated against the FINAL
        authoritative element state — a closure applied by a later policy in
        the same cycle (contingency precedence) must block the spawn.
        """
        for decision in applied_decisions or []:
            kind = getattr(decision, "kind", "")
            request_id = str(getattr(decision, "target_id", "") or "")
            if not request_id or request_id not in self.request_ledger.ids():
                continue
            record = self.request_ledger.require(request_id)
            if record.execution_finalized:
                # A stale internal decision cannot rewrite a released,
                # declined, cancelled, or completed request.
                if self.dcb_controller is not None:
                    self.dcb_controller.discard_request(request_id)
                continue
            if kind == "hold_flight":
                self.request_ledger.set_default(
                    request_id,
                    "hold",
                    current_time_s=self.time,
                    source=f"internal:{getattr(decision, 'policy', self.strategic_model)}",
                    reason=getattr(decision, "params", {}).get("reason", ""),
                )
            elif kind == "reject_flight":
                self.request_ledger.set_default(
                    request_id,
                    "decline",
                    current_time_s=self.time,
                    source=f"internal:{getattr(decision, 'policy', self.strategic_model)}",
                    reason=getattr(decision, "params", {}).get("reason", ""),
                )

        if self.dcb_controller is None:
            return
        for request in self.dcb_controller.take_released():
            request_id = str(request.get("request_id", "") or "")
            record = self.request_ledger.require(request_id)
            if record.execution_finalized:
                self.dcb_controller.abandon_release(request)
                self.dcb_controller.discard_request(request_id)
                continue
            if record.decision_override is not None:
                # ACI owns every overridden request decision, including an
                # immediate/future confirmation.  DCB must neither spawn it
                # early nor retain the capacity reservation hidden underneath
                # a hold, delay, decline, or cancellation.
                self.dcb_controller.suspend_release_for_aci(request)
                continue
            record.update_internal_route(
                list(request.get("path_corridors") or []) or None,
                speed_profile=request.get("_speed_profile"),
                route_id=request.get("route_id", ""),
            )
            # Applied-decision lifecycle: a release proposal is logged only
            # after it actually executes; a proposal superseded by a
            # same-cycle closure logs a hold decision in the SAME cycle.
            if self.dcb_controller._path_blocked(request.get("path_corridors"), self.time):
                hold = self.dcb_controller.return_blocked_release(request, self.time)
                self.request_ledger.set_default(
                    request_id,
                    "hold",
                    current_time_s=self.time,
                    source=f"internal:{self.strategic_model}",
                    reason=hold.params.get("reason", "DCB release path blocked"),
                )
                self.netops.policy_manager.decision_log.append(hold)
                continue
            self.request_ledger.set_default(
                request_id,
                "confirm",
                current_time_s=self.time,
                source=f"internal:{self.strategic_model}",
                scheduled_departure_time=float(request.get("release_time_s", self.time)),
            )
            spawned = self._release_request_record(record)
            if spawned:
                executed = self.dcb_controller.confirm_release(request, self.time)
                self.netops.policy_manager.decision_log.append(executed)
            else:
                self.dcb_controller.requeue_release(request)

    def _submit_due_capacity_records(self) -> None:
        """Hand runtime requests to the departure meter at their requested time."""
        if not self._deferred_capacity_records:
            return
        waiting = []
        for record in self._deferred_capacity_records:
            if record.execution_finalized:
                continue
            if record.requested_departure_time_s > self.time + 1e-9:
                waiting.append(record)
                continue
            self.capacity_departure_controller.add_request_record(record, sim=self)
        self._deferred_capacity_records = waiting

    def _demand_snapshot(self) -> dict:
        """Demand information D(t) exposed to the policy modules."""
        return {
            "active_flights": len(self.drones),
            "requested": self.requested_count,
            "planned": self.planned_count,
            "completed": self.completed_count,
            "rejected": self.rejected_request_count,
            "pending_requests": len(
                self.request_ledger.ids(
                    status={"submitted", "pending", "held", "confirmed", "delayed"}
                )
            ),
            "strategic_model": self.strategic_model,
        }

    def step(self, dt):
        dt = _finite_float(dt, "Simulation step", minimum=0.0, inclusive=False)
        # Same 1e-9 s end-time tolerance as get_min_expected_number and the
        # request-horizon checks: a clock that is short of the end only by
        # accumulated rounding has reached it, and must not run one more
        # policy/ledger/vehicle cycle with a ~1e-11 s step.
        if self.time >= self.simulation_end_s - 1e-9:
            self.time = self.simulation_end_s
            return
        dt = min(dt, self.simulation_end_s - self.time)
        self._step_index += 1
        self.time += dt
        if abs(self.simulation_end_s - self.time) <= 1e-9:
            self.time = self.simulation_end_s
        # Public commands synchronize immediately, and this sweep also covers
        # finite holds that expired inside the previous ledger execution.
        self._sync_all_dcb_request_states()
        # Network operation layer: policy cycle on the monitored network.
        # In DCB mode the due demand requests ride in the policy context's
        # demand payload; the returned flight decisions are executed below.
        if self.strategic_model in DCB_STRATEGIC_MODES or not self.strategic_model:
            for request in self.pop_due_demand_requests(self.time - dt, self.time):
                if not request.get("vehicle_type"):
                    request["vehicle_type"] = self._select_vehicle_type(
                        request["start_node"],
                        request["end_node"],
                        current_time=self.time,
                        avoid_closed=True,
                    )
                self._register_demand_request(
                    request,
                    default_action=(None if self.strategic_model else "confirm"),
                    default_source=(
                        f"internal:{self.strategic_model}"
                        if self.strategic_model
                        else "internal:none"
                    ),
                )

        demand_payload = self._demand_snapshot()
        if self.strategic_model in DCB_STRATEGIC_MODES:
            due_requests = []
            for request_id, request in self._strategic_request_payloads.items():
                if request.get("_submitted_to_internal"):
                    continue
                record = self.request_ledger.require(request_id)
                if record.execution_finalized or record.created_step >= self._step_index:
                    continue
                # An explicit ACI decision is authoritative; requests without
                # an override enter the internal DCB model on the next cycle.
                if record.decision_override is not None:
                    continue
                request["_submitted_to_internal"] = True
                due_requests.append(request)
            demand_payload["due_requests"] = due_requests
        applied_decisions = self.netops.step_begin(
            self.environment_model,
            self.time,
            demand=demand_payload,
        )
        self._capture_internal_element_underlay(applied_decisions)
        self._enforce_aci_element_overrides()
        self._execute_flight_decisions(applied_decisions)

        if self.strategic_model in PREFLIGHT_4D_MODES:
            if self._rolling_4d is not None and self._rolling_4d.due_for_replan(self.time):
                excluded_request_ids = []
                discarded_request_ids = []
                for request_id in self.request_ledger.ids():
                    record = self.request_ledger.require(request_id)
                    if record.execution_finalized:
                        discarded_request_ids.append(request_id)
                    elif record.decision_override is not None:
                        # Any explicit ACI decision supersedes the internal 4-D
                        # optimizer.  Held/delayed requests stay pending so
                        # clearing the override can return them to the model.
                        excluded_request_ids.append(request_id)
                self._commit_rolling_4d_flights(
                    self._rolling_4d.replan(
                        self.time,
                        excluded_request_ids=excluded_request_ids,
                        discarded_request_ids=discarded_request_ids,
                    )
                )
        elif self.strategic_model in CAPACITY_LIMITED_DEPARTURE_MODES:
            self._submit_due_capacity_records()
            self.capacity_departure_controller.step(self, dt)
        elif self.strategic_model in DCB_STRATEGIC_MODES:
            pass  # handled by the policy cycle above
        self._execute_request_ledger()
        self._sync_all_dcb_request_states()

        # Filter drones that were already completed before this step
        active_drones = [d for d in self.drones if d.state != DroneState.COMPLETED]
        for drone in active_drones:
            drone.update(dt, self.time)

        # Detect drones that completed during this step
        remaining_drones = []
        for drone in active_drones:
            if drone.state == DroneState.COMPLETED:
                self.completed_count += 1
                if getattr(drone, "request_id", ""):
                    self.request_ledger.mark_completed(
                        drone.request_id,
                        current_time_s=self.time,
                    )
                if self._tripinfo_writer is not None:
                    self._tripinfo_writer.record(drone)
            else:
                remaining_drones.append(drone)

        self.drones = remaining_drones
        # Network operation layer: refresh monitored element states from
        # reported vehicle states.
        self.netops.step_end(self.drones, self.time)

        # Periodic outputs
        if self._summary_writer is not None:
            self._summary_writer.step(self)
        if self._fcd_writer is not None:
            self._fcd_writer.step(self)
        if self._corridor_writer is not None:
            self._corridor_writer.step(self)
        if self._element_writer is not None:
            self._element_writer.step(self)
        if self._safety_writer is not None:
            self._safety_writer.step(self)

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def close(self) -> None:
        """Flush and close all open output files."""
        for w in self._writers:
            w.close()
        self._writers.clear()


def _route_unimpeded_duration_s(
    kept_corridors, kept_profile, new_corridors, new_profile
) -> float:
    """Free-flow duration of a trip whose route was replaced in flight.

    ``kept_corridors`` (flown, plus the corridor being flown) keep the speed
    profile they were planned with; ``new_corridors`` (the replacement after
    the current corridor) use the replacement profile.
    """
    from loft.netops.travel_time import estimate_element_etas

    total = 0.0
    for corridors, profile in (
        (kept_corridors, kept_profile),
        (new_corridors, new_profile),
    ):
        if not corridors:
            continue
        etas = [
            eta
            for eta in estimate_element_etas(
                list(corridors), 0.0, speed_profile=profile
            )
            if eta.element_kind == "corridor"
        ]
        if etas:
            total += float(etas[-1].exit_time_s)
    return total


def _public_node_id(node) -> str:
    return str(node.node_id)


def _public_element_id(element) -> str:
    return str(
        getattr(element, "corridor_id", "") or getattr(element, "node_id", "")
    )
