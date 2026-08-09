"""Element-centric demand-capacity balancing (DCB) strategic policy.

The second operation-management mode of the case study. Unlike 4D
volume-based operation (flight-level deconfliction: buffered per-flight ETA
windows that must never overlap), DCB does not deconflict individual
flights. It shifts each requested flight's demand along its path by the
shared element-ETA estimate (:mod:`loft.netops.travel_time`) and admits the
flight only if, over the planning horizon, the resulting entry flow into
every airspace element stays inside that element's capacity envelope.
Flights that would exceed an envelope are ground-held in release-step
increments until they fit or exceed the maximum ground delay (rejected).

Capacity is a rolling-window COUNT, not an inter-flight time buffer.  ETA is
used only to translate one request to its predicted entry time at each
element.  For element ``e``, every rolling window then satisfies
``N_e(window) <= quota_e``; multiple entries may share the same timestamp as
long as the window quota is respected.  Tactical following, node FCFS, and
pad allocation remain responsible for instantaneous separation/concurrency.

Closed-loop couplings to the network operation layer:

- monitored element closures block release along the path;
- the admission test reads the element's MEASURED entry flow as well as the
  planned ledger, so an element already over its envelope defers admissions
  that would enter it. This is the same demand-capacity test with a different
  input signal, not a second mechanism, and it applies to every element on the
  request's path regardless of how far along the path that element sits.

Capacity envelopes (per element, flights/hour):

- ``auto``: derived from static element attributes — corridors from the
  spacing-time formula ``3600 * v / h_min`` (nominal speed over minimum
  headway); controlled nodes from the strategic reservation window
  ``3600 / node_window``.
- ``x<scale>`` (e.g. ``x0.3``): the ``auto`` CORRIDOR capacities scaled by a
  common factor — the calibration sweep that respects corridor heterogeneity
  (a fast wide-headway arterial keeps being worth more than a short access
  corridor at every setting). Controlled-node windows and vertiport pads are physical
  attributes and are never scaled. Preferred over a uniform number, which
  forces the strongest element down to the weakest element's rate.
- ``svc<scale>`` (e.g. ``svc0.6``): SERVICE-SIDE margin sweep — scales
  controlled-node windows and vertiport pad envelopes while leaving corridor
  envelopes at their analytic values. Terminal service is represented by a
  shared endpoint-zone/node resource, not by assigning a special type to an
  entire corridor.
- a positive number: an explicit fixed corridor-capacity setting. Controlled
  nodes and vertiports still retain their own physical capacities, so this
  setting never makes all airspace-element types uniform.
- vertiports: terminals are airspace elements too. Every vertiport always
  carries a pad-capacity envelope ``pads * 3600 / hold_s`` (hold time of one
  movement, estimated from the adjacent 3-D terminal zones; see
  :func:`vertiport_capacity_per_hour`), with departures
  and arrivals sharing one entry ledger per vertiport. The uniform
  calibration sweep never overrides it — pad capacity is a physical
  attribute, not a calibration parameter. The tactical pad-FCFS queue
  remains the physical enforcement underneath.

Tactical separation (in-trail following, FCFS crossing) remains active
underneath: DCB only shapes the demand entering the network.
"""

from __future__ import annotations

import math
import time
from bisect import bisect_left, insort

from loft.mission.speed_profile import RouteSpeedProfilePlanner
from loft.models import normalize_vehicle_type
from loft.netops.policies import PolicyDecision
from loft.safety.saturation import KIND_FLOOR, report_saturation
from loft.netops.travel_time import (
    ElementEta,
    estimate_element_etas,
    interface_traversal_hold_s,
    terminal_resource_id,
)

DCB_STRATEGIC_MODES = {"element_centric_dcb"}

def vertiport_movement_hold_s(node, network) -> float | None:
    """Estimated pad-slot hold time of one movement at *node*, seconds.

    A movement holds a pad slot while the vehicle traverses one of this
    vertiport's interface corridors. The interface climbs between the pad and
    the corridor altitude along a steep slanted path, so traversal is limited
    by the vertical-rate envelope rather than the nominal corridor speed (see
    :func:`loft.netops.travel_time.interface_traversal_hold_s`, shared with
    the 4D scheduler's pad reservations).

    Returns ``None`` for nodes without an adjacent interface corridor.
    """
    holds = []
    for corridor in network.corridors.values():
        terminal_zones = [
            zone
            for zone in (getattr(corridor, "terminal_zones", ()) or ())
            if getattr(zone, "node", None) is node
        ]
        if not terminal_zones:
            zone_for_node = getattr(corridor, "terminal_zone_for_node", None)
            fallback_zone = zone_for_node(node) if callable(zone_for_node) else None
            if fallback_zone is not None:
                terminal_zones = [fallback_zone]
        if not terminal_zones:
            continue
        holds.append(interface_traversal_hold_s(corridor, node))
    if not holds:
        return None
    # The aggregate pad envelope serves the mixed departure/arrival flow, so
    # the expected hold is the mean over the adjacent interfaces (uniform OD
    # demand spreads movements across them); per-flight 4D reservations use
    # each flight's actual interface and stay exact for skewed mixes.
    return max(1.0, sum(holds) / len(holds))


def vertiport_capacity_per_hour(node, network) -> float:
    """Static pad-capacity envelope of a vertiport element, flights/hour:
    ``pads * 3600 / hold_s`` (see :func:`vertiport_movement_hold_s`).

    Returns ``inf`` (unconstrained) for nodes without terminal zones.
    """
    hold_s = vertiport_movement_hold_s(node, network)
    if hold_s is None:
        return float("inf")
    pads = max(1, int(getattr(node, "pad_count", 0) or 0) or 1)
    return pads * 3600.0 / hold_s


class DemandCapacityBalancingPolicy:
    name = "element_centric_dcb"

    def __init__(self, strategic_cfg: dict | None = None):
        cfg = strategic_cfg or {}
        self.capacity_spec = cfg.get("dcb_capacity_per_hour", "auto")
        # Five of the reads in this constructor used to end in a silent
        # ``max(floor, ...)``: horizon and capacity window at 1.0, release step
        # at 1.0, metering interval at 0.5, default speed at 0.5. The input
        # validator accepted anything positive, so ``dcb_release_step = 0.25``
        # loaded without complaint and ran at 1.0 -- the authored strategy was
        # not the effective one, and nothing said so. RULE-9 did not see any of
        # them because the value arrives in a plain dict rather than through the
        # ``settings`` view, which is a hole in the rule, not a property of
        # these clamps; the rule now sees dict-delivered configuration too.
        #
        # Every one of those floors now lives in _STRATEGIC_NUMERIC_RULES, at
        # exactly the value it was clamped to, so a configuration that used to
        # be silently rewritten is rejected with a message naming the minimum.
        # The clamps that shadow a minimum the configuration now exposes are
        # gone. The two that survive are divisor/loop guards and say so.
        #
        # How far ahead a release is searched. Unrelated to which elements
        # get checked -- that is the request's whole path, always.
        self.horizon_s = float(cfg.get("dcb_horizon", 900.0) or 900.0)
        # NOTE: there is no "how far downstream may a congested element be"
        # setting, and there must not be one. EVERY element on a request's
        # path is checked against its own measured entry flow, however far
        # along the path it sits.
        #
        # This was a fixed distance twice over. It began as ``bucket_s`` -- the
        # width of one capacity bucket, 60 s -- which has nothing to do with
        # how far ahead the controller can see: measured in the published
        # sweep's own configuration (280 req/h, 1800 s), the
        # flow-exceeds-capacity condition fired 776 times and the 60 s gate
        # discarded 506 of the 567 (element, candidate) pairs it flagged, a
        # median 188.5 s downstream -- 89 % of the congestion signal thrown
        # away because the constrained element was more than one bucket ahead.
        # It then became the projection horizon (900 s), which is better but
        # still a fixed number: a 30-minute mission spends most of its path
        # beyond it, and the same class of silent omission returns for anyone
        # who builds a larger network than the one this default was chosen on.
        #
        # A request's own path is the correct scope. It is finite, it is
        # exactly the set of elements the flight will actually enter, and it
        # needs no tuning to stay correct as missions get longer.
        capacity_window = cfg.get("dcb_capacity_window", 300.0)
        if capacity_window in {None, ""}:
            capacity_window = 300.0
        self.capacity_window_s = float(capacity_window)
        release_step = cfg.get("dcb_release_step", 1.0)
        if release_step in {None, ""}:
            release_step = 1.0
        # The authored range is enforced at the input boundary now (minimum
        # 1.0), so this clamp can bind only for a caller that builds the cfg
        # dict in-process and never goes through the validator -- which is
        # every experiment script in experiments/. It stays for them:
        # clamp-ok: the increment of the release search loop, whose only other
        # exit is ``release <= latest``. A non-positive step does not produce a
        # different schedule, it never returns.
        self.release_step_s = max(1.0, float(release_step))
        self.metering_interval = float(cfg.get("dcb_metering_interval", 5.0) or 5.0)
        max_delay = cfg.get("max_departure_delay", 900.0)
        if max_delay in {None, ""}:
            max_delay = 900.0
        self.max_ground_delay = max(0.0, float(max_delay))
        # No guard needed here: this speed is only ever a divisor inside
        # travel_time._corridor_speed's caller, which already divides by
        # ``max(speed, 0.1)``. The 0.5 that used to sit here was a floor on a
        # modelled speed, not protection against anything, so it belongs in the
        # validator.
        self.default_speed_mps = float(cfg.get("dcb_default_speed", 10.0) or 10.0)
        raw_max_flights = cfg.get("max_flights", "")
        self.max_flights = (
            None
            if raw_max_flights in {None, ""}
            else max(0, int(raw_max_flights))
        )

        self._last_metering_time = None
        self._last_reconcile_closure_signature = None
        self.speed_profile_planner = RouteSpeedProfilePlanner()
        # Match the 4D schedulers' path/profile caching.  Route keys include
        # the current routing state, so closures or speed changes cannot
        # silently reuse a stale path.
        self._path_cache: dict[tuple, tuple] = {}
        self._speed_profile_cache: dict[tuple, list[dict]] = {}
        # The routing state the two caches above were populated under. Their
        # keys embed it, so a closure toggle already mints fresh keys and the
        # cached values were never WRONG -- but the old ones then stayed
        # forever, because the caches were cleared only in ``bind_network``.
        # A long run that toggles closures accumulates one dead path entry per
        # (origin, destination, vehicle type) per distinct routing state. The
        # signature is the caches' input, so the caches are invalidated where
        # it changes.
        self._cached_routing_signature = None
        # Pending: dicts with request payload + desired/accepted release times.
        self._pending: list[dict] = []
        self._accepted: list[dict] = []
        # Requests whose release was proposed this cycle; the simulation's
        # demand executor drains them via take_released(), validates against
        # the final authoritative element state, and only then confirms
        # (logging an executed release decision) or returns them blocked.
        self._released: list[dict] = []
        # Requests temporarily owned by an ACI decision override.  Suspending
        # a request removes it from every internal DCB queue and rolls back any
        # capacity reservation, but retains the demand payload so clearing the
        # override can return it to the *current* DCB underlay for re-metering.
        self._suspended_by_aci: dict[str, dict] = {}
        # Policy-owned ledger of committed element ENTRY TIMES.  Every finite
        # element capacity is converted to a rolling (quota, window_s) count;
        # this intentionally permits bursts up to quota and never imposes a
        # pairwise headway.  Each element uses its own ETA phase, avoiding the
        # cross-element locking caused by a shared fixed bucket grid.
        self._ledger: dict[str, list[float]] = {}
        self._capacity_cache: dict[str, float] = {}
        self._aci_capacity_overrides: dict[str, float] = {}
        self._element_windows: dict[str, tuple[int, float]] = {}
        # Prune horizon for the entry-time ledger (largest rolling window).
        self._max_window_s = self.capacity_window_s
        # Metrics.
        self.released_count = 0
        self.rejected_count = 0
        self.admitted_count = 0
        self.admission_rejected_count = 0
        self.total_ground_delay_s = 0.0
        # System-level demand-assignment computation time (metering only,
        # isolated from the fast-time vehicle loop).
        self.compute_time_s = 0.0
        self.metering_cycles = 0

    # ------------------------------------------------------------------
    # Strategic-policy entry point (called by the PolicyManager)
    # ------------------------------------------------------------------

    def evaluate(self, context) -> list:
        """One policy cycle: ingest due requests, meter, emit flight decisions.

        Consumes only the read-only :class:`PolicyContext` (monitored element
        states, demand payload with ``due_requests``, network definition) and
        returns ``release_flight`` / ``reject_flight`` / ``hold_flight``
        decisions; the simulation's demand executor performs the spawning.
        """
        now = float(context.time_s)
        decisions = []
        closure_signature = self._monitored_closure_signature(context.element_states)
        if closure_signature != self._last_reconcile_closure_signature:
            self._last_reconcile_closure_signature = closure_signature
            self._reconcile_accepted(now, decisions)
        due_requests = context.demand.get("due_requests", []) or []
        for request in due_requests:
            request = dict(request)
            # Preserve the exact pre-generated demand timestamp.  Falling
            # back to ``now`` keeps external/legacy request sources working.
            raw_desired = request.get("desired_departure_s", now)
            try:
                desired = float(raw_desired)
            except (TypeError, ValueError):
                desired = now
            if not math.isfinite(desired):
                desired = now
            request["desired_departure_s"] = desired
            if (
                self.max_flights is not None
                and self.admitted_count >= self.max_flights
            ):
                # max_flights is an operation decision, never permission to
                # discard demand.  The runtime has already registered this
                # request in RequestLedger; emit an explicit decline so ACI
                # can inspect or override the internal decision.
                self.rejected_count += 1
                self.admission_rejected_count += 1
                decisions.append(self._flight_decision(
                    "reject_flight",
                    request,
                    now,
                    reason=(
                        "Strategic admission cap "
                        f"max_flights={self.max_flights} reached"
                    ),
                ))
                continue
            self.admitted_count += 1
            self._pending.append(request)

        if (
            due_requests
            or self._last_metering_time is None
            or now - self._last_metering_time >= self.metering_interval - 1e-9
        ):
            self._last_metering_time = now
            started = time.perf_counter()
            self._meter(context, now, decisions)
            self.compute_time_s += time.perf_counter() - started
            self.metering_cycles += 1

        self._collect_due_releases(now, decisions)
        return decisions

    def _flight_decision(self, kind, request, now, **params):
        """Immutable, JSON-ready decision record (identifiers and scalars only).

        The full mutable request stays inside this policy's queues; external
        snapshot consumers get a normalized record keyed by the stable
        request_id assigned at demand ingestion.
        """
        origin = request.get("start_node")
        destination = request.get("end_node")
        return PolicyDecision(
            kind=kind,
            target_kind="flight",
            target_id=str(request.get("request_id", "") or ""),
            params={
                "request_id": str(request.get("request_id", "") or ""),
                "origin": str(getattr(origin, "node_id", "") or ""),
                "destination": str(getattr(destination, "node_id", "") or ""),
                "vehicle_type": str(request.get("vehicle_type") or ""),
                "priority_class": str(request.get("priority_class", "") or ""),
                "priority_rank": int(request.get("priority_rank", 0) or 0),
                "service_class": str(request.get("service_class", "") or ""),
                "route_id": str(request.get("route_id", "") or ""),
                "desired_departure_s": float(request.get("desired_departure_s", 0.0)),
                **params,
            },
            policy=self.name,
            time_s=now,
        )

    # ------------------------------------------------------------------
    # Metering: admit pending requests against the capacity envelopes
    # ------------------------------------------------------------------

    def _meter(self, context, now: float, decisions: list) -> None:
        if not self._pending:
            return
        monitored_corridors = (context.element_states or {}).get("corridors", {})
        routing_signature = self._routing_state_signature(context.network, now)
        self._invalidate_route_caches(routing_signature)

        still_pending = []
        order = sorted(
            self._pending,
            key=lambda r: (-int(r.get("priority_rank", 0) or 0), r["desired_departure_s"]),
        )
        for request in order:
            path_corridors = request.get("path_corridors")
            if not path_corridors:
                path_corridors = self._path_for_request(
                    request, context.network, now, routing_signature
                )
            if not path_corridors:
                still_pending.append(self._or_reject(request, now, decisions))
                continue
            request["path_corridors"] = path_corridors

            release_s = self._find_release_time(
                request, path_corridors, now, monitored_corridors
            )
            if release_s is None:
                still_pending.append(self._or_reject(request, now, decisions))
                continue

            self._commit(request, path_corridors, release_s, now)

        self._pending = [request for request in still_pending if request is not None]

    def _find_release_time(self, request, path_corridors, now, monitored_corridors):
        desired = float(request["desired_departure_s"])
        earliest = max(desired, now)
        latest = desired + self.max_ground_delay
        speed_profile = self._speed_profile(path_corridors, request.get("vehicle_type"))
        request["_speed_profile"] = speed_profile

        # Every release candidate is only a translation of the same kinematic
        # path.  Compute offsets once instead of rebuilding the full ETA path
        # up to 901 times per request/metering cycle.
        base_etas = estimate_element_etas(
            path_corridors,
            0.0,
            speed_profile=speed_profile,
            default_speed_mps=self.default_speed_mps,
            include_vertiports=True,
        )

        release = earliest
        while release <= latest + 1e-9:
            if release - now > self.horizon_s + 1e-9:
                break
            etas = [
                ElementEta(
                    eta.element_id,
                    eta.element_kind,
                    eta.entry_time_s + release,
                    eta.exit_time_s + release,
                )
                for eta in base_etas
            ]
            if self._fits(etas, now, monitored_corridors):
                request["_etas"] = etas
                return release
            release += self.release_step_s
        return None

    def _fits(self, etas, now, monitored_corridors) -> bool:
        prospective_entries: dict[str, list[float]] = {}
        for eta in etas:
            monitored = monitored_corridors.get(eta.element_id, {}) if eta.element_kind == "corridor" else {}
            # A closure blocks an element even when its static capacity is
            # unconstrained/missing.  Checking capacity first used to let a
            # closed-but-unconstrained corridor pass.
            if bool(monitored.get("closed", False)):
                return False

            capacity_per_hour = self._capacity_for(eta)
            if capacity_per_hour is None:
                continue
            if not math.isfinite(capacity_per_hour) or capacity_per_hour <= 0.0:
                return False

            # The same demand-capacity test, against the MEASURED entry flow
            # instead of the planned ledger above. Both ask whether this
            # element's demand exceeds its envelope; they differ only in which
            # signal answers, so neither needs a name of its own.
            #
            # No distance gate: an element is checked because it is on this
            # request's path, not because it is close. A direct ``flow > cap``
            # comparison falsely flags the one-event boundary quantum, which is
            # what _monitored_flow_exceeds_capacity exists to avoid.
            if eta.element_kind == "corridor" and self._monitored_flow_exceeds_capacity(
                monitored, capacity_per_hour
            ):
                return False

            entries = list(self._ledger.get(eta.element_id, ()))
            entries.extend(prospective_entries.get(eta.element_id, ()))
            entries.sort()
            # The derived envelope has one owner (``_invalidate_envelope``),
            # so this cannot describe a capacity that is no longer in force.
            window = self._element_windows.get(eta.element_id)
            if window is None:
                window = self._rolling_quota(capacity_per_hour)
            quota, window_s = window
            t = float(eta.entry_time_s)
            if entries and not self._window_fits(entries, t, quota, window_s):
                return False
            prospective_entries.setdefault(eta.element_id, []).append(t)
        return True

    def _rolling_quota(self, capacity_per_hour: float) -> tuple[int, float]:
        """Map a rate to an integer count window without changing long-run C.

        Counts are integers, so a fixed window can only under- or over-shoot a
        fractional quota.  Choose the nearest positive integer quota to the
        configured nominal window, then adjust that element's window slightly
        so ``quota / window_s == capacity_per_hour / 3600`` exactly.
        """
        raw_quota = capacity_per_hour * self.capacity_window_s / 3600.0
        quota = max(1, int(math.floor(raw_quota + 0.5)))
        return quota, quota * 3600.0 / capacity_per_hour

    @staticmethod
    def _window_fits(entries: list[float], t: float, quota: int, window_s: float) -> bool:
        """Whether inserting *t* keeps every half-open rolling window <= quota.

        Any violation introduced by the candidate must be one of the
        ``quota + 1`` consecutive groups containing its insertion position.
        A group spanning exactly ``window_s`` is legal under ``[a, a+W)``.
        """
        # Insert once, then inspect only the consecutive groups that contain
        # the candidate.  This is O(n + quota); constructing a fresh slice for
        # every offset made the old check O(quota**2), which is noticeable for
        # high-capacity corridors during a one-second release search.
        merged = list(entries)
        index = bisect_left(merged, t)
        merged.insert(index, t)
        start_min = max(0, index - quota)
        start_max = min(index, len(merged) - quota - 1)
        for start in range(start_min, start_max + 1):
            if merged[start + quota] - merged[start] < window_s - 1e-9:
                return False
        return True

    @staticmethod
    def _monitored_flow_exceeds_capacity(monitored: dict, capacity_per_hour: float) -> bool:
        observed_flow = float(monitored.get("entry_flow_per_hour", 0.0) or 0.0)
        try:
            window_s = float(monitored.get("flow_window_s", 0.0) or 0.0)
        except (TypeError, ValueError):
            window_s = 0.0
        if not math.isfinite(window_s) or window_s <= 0.0:
            return observed_flow > capacity_per_hour + 1e-9
        # The comparison is between two RATES and stays continuous. Rounding
        # the allowance to a whole entry count (``max(1, floor(x + 0.5))``)
        # quantized the ENFORCED capacity to multiples of 3600/window_s: at the
        # published beta grid the error was 0 % at five of eight points and
        # +5.0 / +6.7 / +5.0 % at beta = 35 / 40 / 45 s, which are exactly the
        # three points the sweep added to resolve the knee.
        #
        # The rounding was groping at something real: an observation window is
        # closed, so a stream at exactly the capacity lands one extra event
        # inside it depending on phase, and a bare ``flow > capacity`` flags
        # that as overload. That belongs on the COUNT, as an explicit one-event
        # tolerance, not on the capacity being tested.
        exact_count = capacity_per_hour * window_s / 3600.0
        if exact_count < 1.0:
            # The tolerance is larger than the capacity itself, so no observed
            # count can indicate overload: an element rated below one entry per
            # flow window cannot be resolved by a window of that length. The
            # measurement is the limit, not the capacity, so say so.
            report_saturation(
                "dcb.monitored_capacity",
                kind=KIND_FLOOR,
                requested=capacity_per_hour,
                effective=3600.0 / window_s,
                limit=3600.0 / window_s,
                detail=(
                    f"the {window_s:g} s flow window cannot resolve a rate "
                    "below one entry per window, so backpressure never fires "
                    "for this element"
                ),
            )
        observed_count = observed_flow * window_s / 3600.0
        return observed_count > exact_count + 1.0 + 1e-9

    def _commit(self, request, path_corridors, release_s, now) -> None:
        committed = []
        for eta in request.get("_etas", []):
            if self._capacity_for(eta) is None:
                continue
            entries = self._ledger.setdefault(eta.element_id, [])
            insort(entries, float(eta.entry_time_s))
            committed.append((eta.element_id, float(eta.entry_time_s)))
        request["_committed_entries"] = committed
        self._prune_ledger(now)
        # Ground delay is accounted at actual spawn time (a later closure can
        # roll an accepted request back to metering).
        request["release_time_s"] = release_s
        self._accepted.append(request)

    def _or_reject(self, request, now, decisions):
        """Keep a request pending until its ground-delay budget is exhausted."""
        latest = float(request["desired_departure_s"]) + self.max_ground_delay
        if now <= latest + 1e-9:
            return request
        self.rejected_count += 1
        decisions.append(self._flight_decision(
            "reject_flight", request, now,
            reason="ground-delay budget exhausted",
        ))
        return None

    def _rollback_commit(self, request) -> None:
        """Release the ledger capacity a previously accepted request holds."""
        for element_id, entry_time in request.pop("_committed_entries", []):
            entries = self._ledger.get(element_id)
            if not entries:
                continue
            index = bisect_left(entries, entry_time)
            if index < len(entries) and abs(entries[index] - entry_time) < 1e-6:
                del entries[index]

    def _reconcile_accepted(self, now: float, decisions: list) -> None:
        """Immediately release phantom reservations whose accepted path closed."""
        if not self._accepted:
            return
        remaining = []
        for request in self._accepted:
            if not self._path_blocked(request.get("path_corridors"), now):
                remaining.append(request)
                continue
            self._rollback_commit(request)
            request.pop("release_time_s", None)
            request.pop("_etas", None)
            request.pop("_speed_profile", None)
            request["path_corridors"] = None
            self._pending.append(request)
            decisions.append(self._flight_decision(
                "hold_flight", request, now,
                reason="accepted path closed before release; re-metering",
            ))
        self._accepted = remaining

    @staticmethod
    def _monitored_closure_signature(element_states) -> tuple[str, ...]:
        closed = []
        for kind in ("corridors", "nodes"):
            for element_id, record in (element_states or {}).get(kind, {}).items():
                if bool(record.get("closed", False)):
                    closed.append(f"{kind}:{element_id}")
        return tuple(sorted(closed))

    def _path_blocked(self, path_corridors, now: float) -> bool:
        for corridor in path_corridors or []:
            if corridor.is_temporarily_closed(now):
                return True
            if corridor.start_node.is_temporarily_closed(now) or corridor.end_node.is_temporarily_closed(now):
                return True
        return False

    def _collect_due_releases(self, now: float, decisions: list) -> None:
        remaining = []
        for request in self._accepted:
            if request["release_time_s"] > now + 1e-9:
                remaining.append(request)
                continue
            # An element on the accepted path may have closed between
            # acceptance and release: re-check authoritative closures, and
            # when blocked return the request to metering (ledger rolled
            # back, path cleared so a fresh route is searched).
            if self._path_blocked(request.get("path_corridors"), now):
                self._rollback_commit(request)
                request.pop("release_time_s", None)
                request.pop("_etas", None)
                request.pop("_speed_profile", None)
                request["path_corridors"] = None
                self._pending.append(request)
                decisions.append(self._flight_decision(
                    "hold_flight", request, now,
                    reason="accepted path closed before release; re-metering",
                ))
                continue
            self._released.append(request)
        self._accepted = remaining

    def take_released(self) -> list[dict]:
        '''Drain the release proposals of this cycle (demand-executor handoff).

        A proposal becomes an APPLIED release decision only when the executor
        confirms the spawn (confirm_release); until then it is not logged and
        not counted, so decision history never contains an unexecuted release.
        '''
        released, self._released = self._released, []
        return released

    def confirm_release(self, request: dict, now: float):
        '''Record a successfully executed release; returns its decision.'''
        ground_delay = max(
            0.0, request["release_time_s"] - float(request["desired_departure_s"])
        )
        self.released_count += 1
        self.total_ground_delay_s += ground_delay
        return self._flight_decision(
            "release_flight", request, now,
            release_time_s=request["release_time_s"],
            ground_delay_s=ground_delay,
            status="executed",
        )

    def return_blocked_release(self, request: dict, now: float):
        '''A release was blocked at spawn time (same-cycle closure): undo it.

        Rolls back the ledger commitment, returns the request to metering
        with a fresh route search, and returns a hold decision so the SAME
        cycle's applied history records why the flight did not depart.
        '''
        self._rollback_commit(request)
        request.pop("release_time_s", None)
        request.pop("_etas", None)
        request.pop("_speed_profile", None)
        request["path_corridors"] = None
        self._pending.append(request)
        return self._flight_decision(
            "hold_flight", request, now,
            reason="path closed by a same-cycle element decision; re-metering",
            status="superseded_release",
        )

    def requeue_release(self, request: dict) -> None:
        """Return a release proposal whose spawn failed to the accepted queue."""
        self._accepted.append(request)

    def abandon_release(self, request: dict) -> None:
        """Discard an internally accepted release superseded by an ACI decision."""
        self._rollback_commit(request)

    # ------------------------------------------------------------------
    # ACI request-override synchronization
    # ------------------------------------------------------------------

    @staticmethod
    def _request_id(request: dict) -> str:
        return str((request or {}).get("request_id", "") or "")

    @staticmethod
    def _prepare_for_remetering(request: dict) -> None:
        """Remove one accepted proposal's transient planning result.

        The requested OD, authored route (when present), service class, and
        original desired departure remain intact.  Release time, ETAs, and the
        cached profile belong to the rolled-back DCB commitment and must be
        recomputed when the ACI override is cleared.
        """

        request.pop("release_time_s", None)
        request.pop("_etas", None)
        request.pop("_speed_profile", None)
        request.pop("_committed_entries", None)

    def suspend_request_for_aci(self, request_id: str) -> bool:
        """Suspend a DCB request while an ACI decision is authoritative.

        This operation is idempotent.  In particular it removes accepted and
        just-released proposals immediately, rolling back their element-entry
        reservations so a future ACI confirmation/hold/delay cannot leave
        phantom DCB capacity behind.
        """

        key = str(request_id or "")
        if not key:
            return False

        candidate = self._suspended_by_aci.get(key)
        found = candidate is not None
        for attr in ("_pending", "_accepted", "_released"):
            queue = getattr(self, attr)
            retained = []
            for request in queue:
                if self._request_id(request) != key:
                    retained.append(request)
                    continue
                found = True
                # Pending requests normally own no commitment, but rollback is
                # deliberately idempotent and protects against a stale/partial
                # handoff between the accepted and released queues.
                self._rollback_commit(request)
                self._prepare_for_remetering(request)
                if candidate is None:
                    candidate = request
            setattr(self, attr, retained)

        if candidate is not None:
            self._suspended_by_aci[key] = candidate
        return found

    def suspend_release_for_aci(self, request: dict) -> None:
        """Roll back and retain a proposal drained just before ACI won."""

        key = self._request_id(request)
        if not key:
            self._rollback_commit(request)
            return
        self._rollback_commit(request)
        self._prepare_for_remetering(request)
        self._suspended_by_aci.setdefault(key, request)

    def resume_request_from_aci(self, request_id: str) -> bool:
        """Return a cleared ACI override to live DCB re-metering."""

        key = str(request_id or "")
        request = self._suspended_by_aci.pop(key, None)
        if request is None:
            return False
        if any(
            self._request_id(item) == key
            for item in (*self._pending, *self._accepted, *self._released)
        ):
            return True
        self._prepare_for_remetering(request)
        self._pending.append(request)
        # A resumed request should not wait for an old metering cadence.  It is
        # a newly visible DCB input at the current simulation instant.
        self._last_metering_time = None
        return True

    def discard_request(self, request_id: str) -> bool:
        """Remove a finalized request from all DCB queues and reservations."""

        key = str(request_id or "")
        if not key:
            return False
        found = False
        for attr in ("_pending", "_accepted", "_released"):
            queue = getattr(self, attr)
            retained = []
            for request in queue:
                if self._request_id(request) != key:
                    retained.append(request)
                    continue
                found = True
                self._rollback_commit(request)
            setattr(self, attr, retained)
        suspended = self._suspended_by_aci.pop(key, None)
        if suspended is not None:
            found = True
            self._rollback_commit(suspended)
        return found

    # ------------------------------------------------------------------
    # Capacity envelopes
    # ------------------------------------------------------------------

    def bind_network(self, network) -> None:
        """Pre-compute per-element capacity envelopes for *network*.

        Any fractional per-hour capacity is represented by an integer rolling
        quota with a slightly adjusted window, preserving its long-run rate
        without turning it into a pairwise time headway.
        """
        self._capacity_cache = {}
        self._cached_routing_signature = None
        self._path_cache.clear()
        self._speed_profile_cache.clear()
        spec = self.capacity_spec
        corridor_override = None
        corridor_scale = 1.0
        service_scale = 1.0
        if isinstance(spec, str) and spec.startswith("svc"):
            # Service-side margin sweep: scales controlled-node windows and
            # vertiport pad envelopes while leaving every corridor envelope
            # at its analytic value. The all-corridor "x" sweep tightens the
            # wrong lever:
            # en-route envelopes never bind at moderate scales, and at the
            # scales where they do bind they throttle the whole network.
            service_scale = float(spec[3:])
            if service_scale <= 0.0:
                raise ValueError(f"dcb_capacity_per_hour service scale must be positive: {spec!r}")
        elif isinstance(spec, str) and spec.startswith("x"):
            corridor_scale = float(spec[1:])
            if corridor_scale <= 0.0:
                raise ValueError(f"dcb_capacity_per_hour scale must be positive: {spec!r}")
        elif spec not in {None, "", "auto"}:
            corridor_override = float(spec)

        for corridor in network.corridors.values():
            if corridor_override is not None:
                self._capacity_cache[corridor.corridor_id] = corridor_override
                continue
            speed = float(getattr(corridor, "speed_mps", 0.0) or 0.0)
            headway = float(getattr(corridor, "min_headway", 0.0) or 0.0)
            if speed <= 0.0 or headway <= 0.0:
                self._capacity_cache[corridor.corridor_id] = float("inf")
                continue
            analytic = 3600.0 * speed / headway
            self._capacity_cache[corridor.corridor_id] = corridor_scale * analytic

        for node in network.nodes.values():
            if not node.requires_access_control():
                continue
            key = str(node.node_id)
            # The node window is a physical crossing constraint (shared with
            # the 4D scheduler's node reservations). The service-side margin
            # sweep may tighten it (below-window arrival pacing); the
            # corridor-only "x" sweep never touches it.
            window = float(getattr(node, "node_window", 0.0) or 0.0)
            capacity = 3600.0 / window if window > 0.0 else float("inf")
            self._capacity_cache[key] = service_scale * capacity

        # Vertiports are airspace elements with their own pad-service
        # capacity. The corridor-only sweep treats it as physical; the
        # service-side sweep applies its margin here too (arrival/departure
        # acceptance rate below raw pad service rate keeps airborne queues
        # short enough that fast arrivals never catch a slow queue tail).
        for node in network.nodes.values():
            if getattr(getattr(node, "node_type", None), "name", "") != "VERTIPORT":
                continue
            key = terminal_resource_id(node)
            self._capacity_cache[key] = service_scale * vertiport_capacity_per_hour(node, network)

        self._rebuild_element_windows()
        self._ledger.clear()

    # ------------------------------------------------------------------
    # The capacity envelope: one owner, one derivation, one invalidation
    # ------------------------------------------------------------------
    #
    # ``_capacity_cache`` (the network's analytic envelopes) and
    # ``_aci_capacity_overrides`` (the live control overlay) are the INPUTS.
    # ``_element_windows`` and ``_max_window_s`` are DERIVED from them and
    # from nothing else.  Every mutator of an input must route through
    # ``_invalidate_envelope``; nothing else may write the derived tables.
    #
    # Before this contract existed, ``set_capacity_override`` wrote the
    # overlay and stopped there.  ``_capacity_for`` honoured the override but
    # ``_fits`` read the rolling quota out of the stale ``_element_windows``,
    # so overriding a corridor to 6/h left the window at (180 entries, 300 s)
    # and admitted at roughly 3600/h -- a 360x overshoot, with the ACI call
    # returning success.

    def _effective_capacity(self, element_id: str):
        """Capacity in force for *element_id*, override first, or None."""
        capacity = self._aci_capacity_overrides.get(
            str(element_id),
            self._capacity_cache.get(str(element_id)),
        )
        if capacity is None or not math.isfinite(capacity):
            return None
        return capacity

    def _rebuild_element_windows(self) -> None:
        self._element_windows = {}
        for element_id in set(self._capacity_cache) | set(self._aci_capacity_overrides):
            capacity = self._effective_capacity(element_id)
            if capacity is not None and capacity > 0.0:
                self._element_windows[element_id] = self._rolling_quota(capacity)
        self._refresh_max_window()

    def _refresh_max_window(self) -> None:
        self._max_window_s = max(
            (window_s for _quota, window_s in self._element_windows.values()),
            default=self.capacity_window_s,
        )

    def _invalidate_envelope(self, element_id: str) -> None:
        """Recompute the derived envelope after an input capacity changed."""
        key = str(element_id)
        capacity = self._effective_capacity(key)
        if capacity is None or capacity <= 0.0:
            self._element_windows.pop(key, None)
        else:
            self._element_windows[key] = self._rolling_quota(capacity)
        self._refresh_max_window()

    def _capacity_for(self, eta):
        """Capacity envelope for an element, or None when unconstrained."""
        return self._effective_capacity(eta.element_id)

    def set_capacity_override(self, element_id: str, capacity_per_hour: float) -> None:
        value = float(capacity_per_hour)
        if value <= 0.0 or not math.isfinite(value):
            raise ValueError("Capacity override must be a finite positive rate.")
        self._aci_capacity_overrides[str(element_id)] = value
        self._invalidate_envelope(element_id)

    def clear_capacity_override(self, element_id: str) -> None:
        self._aci_capacity_overrides.pop(str(element_id), None)
        self._invalidate_envelope(element_id)

    # ------------------------------------------------------------------
    # Ledger helpers
    # ------------------------------------------------------------------

    def _prune_ledger(self, now: float) -> None:
        """Drop entries too old to constrain any future admission."""
        horizon = now - self._max_window_s
        for entries in self._ledger.values():
            index = bisect_left(entries, horizon)
            if index:
                del entries[:index]

    @staticmethod
    def _routing_state_signature(network, now: float) -> tuple:
        corridor_state = tuple(sorted(
            (
                str(getattr(corridor, "corridor_id", "")),
                float(getattr(corridor, "length", 0.0) or 0.0),
                float(getattr(corridor, "speed_mps", 0.0) or 0.0),
                bool(corridor.is_temporarily_closed(now)),
            )
            for corridor in network.corridors.values()
        ))
        node_state = tuple(sorted(
            (
                str(node.node_id),
                bool(node.is_temporarily_closed(now)),
            )
            for node in network.nodes.values()
        ))
        return corridor_state, node_state

    def _invalidate_route_caches(self, routing_signature: tuple) -> None:
        """Drop cached routes when the routing state they were built under changes."""
        if self._cached_routing_signature == routing_signature:
            return
        self._cached_routing_signature = routing_signature
        self._path_cache.clear()
        self._speed_profile_cache.clear()

    def _path_for_request(self, request, network, now: float, routing_signature: tuple) -> list:
        vehicle_type = normalize_vehicle_type(request.get("vehicle_type"))
        start_node = request["start_node"]
        end_node = request["end_node"]
        key = (
            str(start_node.node_id),
            str(end_node.node_id),
            vehicle_type,
            routing_signature,
        )
        cached = self._path_cache.get(key)
        if cached is not None:
            path = list(cached)
            if not self._path_blocked(path, now) and all(
                corridor.allows_vehicle(vehicle_type) for corridor in path
            ):
                return path

        path_nodes = network.find_path(
            start_node,
            end_node,
            vehicle_type=vehicle_type,
            current_time=now,
            avoid_closed=True,
        )
        path = network.nodes_to_corridors(path_nodes) if path_nodes else []
        self._path_cache[key] = tuple(path)
        return list(path)

    def _speed_profile(self, path_corridors, vehicle_type) -> list[dict]:
        vehicle_type = normalize_vehicle_type(vehicle_type)
        path_signature = tuple(
            (
                str(getattr(corridor, "corridor_id", "")),
                float(getattr(corridor, "length", 0.0) or 0.0),
                float(getattr(corridor, "speed_mps", 0.0) or 0.0),
            )
            for corridor in path_corridors
        )
        key = vehicle_type, path_signature
        cached = self._speed_profile_cache.get(key)
        if cached is None:
            cached = self.speed_profile_planner.plan(path_corridors, vehicle_type)
            self._speed_profile_cache[key] = cached
        copied = []
        for row in cached:
            item = dict(row)
            if "points" in item:
                item["points"] = list(item["points"])
            copied.append(item)
        return copied

    def get_metrics(self) -> dict:
        return {
            "dcb_admitted": self.admitted_count,
            "dcb_released": self.released_count,
            "dcb_rejected": self.rejected_count,
            "dcb_admission_rejected": self.admission_rejected_count,
            "dcb_pending": len(self._pending) + len(self._accepted),
            "dcb_total_ground_delay_s": round(self.total_ground_delay_s, 3),
            "dcb_mean_ground_delay_s": round(
                self.total_ground_delay_s / self.released_count, 3
            ) if self.released_count else 0.0,
            "dcb_compute_time_s": round(self.compute_time_s, 6),
            "dcb_metering_cycles": self.metering_cycles,
        }
