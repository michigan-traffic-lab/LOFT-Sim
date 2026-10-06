---
layout: page
title: Traffic Model
permalink: /simulation/traffic-model/
---

## Core Assumptions

LOFT-Sim separates strategic planning from tactical execution. These two layers
correspond to the operational strategy being tested in a scenario. The strategic
layer assigns or schedules routes over the directed airspace graph, while the
tactical layer applies local airspace-unit rules and then passes the resulting
command through the contingency layer. This keeps network-level decisions,
corridor/intersection tactics, contingency overrides, and vehicle-level control
modular.

The declarative strategy is configured in `operation_strategy.xml`, independently
of the static OSM network. See
[Operation Strategy Configuration](../../configuration/operation-strategy/).

The current corridor-network implementation uses:

- shortest-travel-time routing on the directed corridor graph by default, using corridor `nominal_speed`
- optional explicit route assignment from demand streams, including weighted route distributions for an OD pair
- route filtering by corridor `vehicle_access` for the active built-in or custom vehicle profile
- route-level speed profile planning that respects corridor speeds, vehicle limits, acceleration/deceleration, vertical slopes, internal corridor curvature, and turn-speed caps
- optional strategic 4-D resource reservation for admitted flights
- optional optimized 4-D request ordering under the same reservation constraints
- optional element-centric DCB with monitored flow/closure feedback and ground-hold metering
- strategic vertiport pad-capacity reservation using `pad_count`
- selectable same-corridor longitudinal following: Newell-style, IDM-style, or constant-speed baseline
- selectable protected-node control: FCFS access control or uncontrolled baseline
- queueing at a virtual stop line before the conflict node
- downstream protected-exit release before the next queued vehicle is admitted
- selectable contingency behavior: threshold-based resource closure or disabled baseline

## Strategic 4-D Reservation Demonstration

The current reservation-based mode is a strategic-layer example of volume-style
structured operation. It assigns admitted requests to route and departure-time
plans, then protects the corresponding corridor and controlled-node time
intervals. Requests are shifted later until all protected corridor, controlled-node,
and vertiport pad-capacity intervals are conflict free or until the maximum
allowed strategic delay is reached.

This block is deliberately replaceable. The current library also implements
element-centric DCB and capacity-limited departure metering; future studies can
add rolling-horizon control, stochastic capacity, alternative priority rules,
or dynamic rerouting without changing the airspace-unit tactics or vehicle
execution model.

## Airspace-Unit Tactical Rules

Control logic is organized by airspace-unit type. Each unit type has a
dedicated module in `loft/tactics/` that implements the
`AirspaceUnitTactic` interface. See the [Architecture](../architecture/) page
for the full framework diagram.

The tactical layer produces behavioral intent such as speed, hold, yield, or
access decisions. The downstream guidance model converts this intent into a raw
motion target, and the performance-aware reference filter clips the result to
vehicle-level feasibility. Corridor speed limits and queueing behavior are
tactical decisions, not performance-filter rules.

The network-operation policy manager evaluates degraded-condition safeguards.
The current `ThresholdClosurePolicy` in `loft/netops/policies.py` returns closure
decisions when consecutive samples at a corridor, controlled node, or vertiport
show low navigation quality, low communication quality, excessive wind, or high
temperature. The element operations manager applies those decisions. Airborne
vehicles keep flying their assigned route; flights not yet released reroute,
re-meter, or remain in ground hold as their strategic mode allows.

### Corridor (`loft/tactics/corridor.py`)

Applies to standard cruise corridors.

- **Newell car-following**: the speed reference tracks the leader's delayed
  trajectory with a configurable time-shift (`guidance.newell_time_shift`,
  default `1.0` s).
- **IDM-style following**: an Intelligent Driver Model style alternative for
  sensitivity studies on longitudinal spacing behavior.
- **Constant-speed baseline**: follows the nominal corridor target without a
  nominal car-following model; the hard-separation guard remains active.
- **Safe-headway enforcement**: speed is scaled down when the gap falls below
  the active `min_headway`; the vehicle stops when the gap falls below the
  active `queue_gap`. Strategy class defaults and element overrides can change
  both values.

### Merging Point / Intersection (`loft/tactics/intersection.py`)

Applies at access-controlled intersection / merging-point nodes.

- **FCFS queue**: vehicles join the queue when they enter the configured
  `queue_capture_distance` band around the stop line.
- **Stop-line deceleration**: a braking profile based on current speed and
  the vehicle profile's `max_decel` (set per type with a `<vType>` row in
  `demand_config.xml`) is applied from the required-stop distance.
- **Protected-zone release**: after crossing a node the reservation is held
  until the vehicle travels the configured `protected_exit_distance` into the next corridor,
  preventing the next queued vehicle from entering prematurely.
- **Uncontrolled baseline**: disables ordinary FCFS sequencing for
  lower-fidelity comparisons, while retaining a last-moment hard node-conflict
  guard.

### Vertiport Terminal Zone (`loft/tactics/vertiport.py`)

Applies only while the vehicle is inside an automatically derived departure or
arrival interval at a corridor's Vertiport endpoint. The interval extent is the
maximum implied by configured distance, nominal travel time, and clearance
altitude on the authored 3-D path.

- **Same-direction car-following**: identical to the corridor tactic;
  Newell-style, IDM-style, or constant-speed behavior with safe-headway
  enforcement where applicable.
- **Pad-capacity admission**: vertiport nodes use `pad_count` to limit the
  combined number of vehicles holding that node's departure/arrival resource.
  Vehicles without an available slot queue before the terminal-zone boundary.
- **Shared resource intervals**: mission execution, preflight reservation, and
  DCB use the same terminal-zone distances and Vertiport node resource.
- **Geometry-independent classification**: the vehicle follows the OSM node
  sequence in 3-D. No way tag makes a whole corridor terminal space or
  controls climb/descent; terminal zones are derived from geometry.

#### Vertiport pad model

The vertiport is a deliberately simplified terminal model. A vertiport node
carries a single modeled coordinate and a pad count (`pad_count`); the
individual pads are **not** given separate coordinates or geometry. Capacity
and safety inside the terminal region are therefore expressed by one rule:

> At any instant, the number of vehicles concurrently holding a vertiport's
> resource (departing, arriving, or parked, in any mix) must not exceed its
> `pad_count`.

Every control layer applies this same rule to the same node resource:

| Layer | Mechanism | Constraint |
|---|---|---|
| Tactical execution | slot queue (`Node.request_vertiport_slot`) | concurrent slot holders ≤ `pad_count`; vehicles without a slot hold before the terminal-zone boundary |
| 4D preflight reservation | pad occupancy intervals on the `vertiport:<id>:pads` resource | peak concurrent reserved intervals ≤ `pad_count` |
| Element-centric DCB | aggregate service envelope | entry rate ≤ `pad_count × 3600 / hold_s` in a rolling window |

The per-movement occupancy time `hold_s` is shared by the strategic layers
through one estimator (`loft.netops.travel_time.interface_traversal_hold_s`):
the climb-limited traversal of the vertiport terminal way
(`way_type=vertiport_terminal`),
`max(length / nominal speed, altitude / vertical-rate limit)`. Terminal
ways climb steeply between the pad and the corridor altitude, so the
vertical-rate term usually dominates; estimating the traversal at nominal
cruise speed would overstate terminal capacity several-fold.

**Consequences for measurement.** Because all pads share one coordinate,
vehicles legally occupying different pads of the same vertiport overlap
visually and register near-zero mutual distances. This is a modeling
simplification, not a conflict: coordinate-distance and along-track-gap
checks are **not valid inside vertiport terminal zones**. Safety analyses
must instead verify pad concurrency (the `pad_overcapacity_seconds` /
`max_pad_concurrency_excess` guardrails in `safety_metrics`); the built-in
gap/DRR/TTC statistics already exclude pairs whose members are both inside a
terminal zone and report the excluded exposure separately (see
[Output Files](../output-files/)). Airspace-side separation applies from the
terminal-zone boundary outward.

LOFT-Sim's maintained tactical units are structured corridors, controlled
intersections, and derived vertiport terminal zones. The former placeholder free-flight
tactic has been removed because it supplied no collision-avoidance behavior.
Free-flight operations remain outside the implemented simulation scope.

---

## Flight-State Definitions

| State | Meaning |
| --- | --- |
| `IDLE` | Vehicle has not started moving yet |
| `TAKEOFF` | Vehicle is climbing |
| `CRUISE` | Vehicle is moving along a corridor |
| `LANDING` | Vehicle is descending |
| `WAITING` | Vehicle is stopped or queued |
| `COMPLETED` | Vehicle has finished its route |

The planned motion phase and realized state are not inferred from corridor
class. Mission intent labels the current plan from local 3-D path slope using
`vehicle.planned_vertical_slope_threshold`. Actual `TAKEOFF`/`LANDING` state is
classified from estimated vertical speed using
`vehicle.climb_rate_threshold` and
`vehicle.flight_mode_hysteresis`; hysteresis prevents rapid switching near
the threshold.

## Intended Use Cases

- comparing alternative airspace designs and airspace-unit operation concepts
- corridor-network traffic and route-access studies
- queueing, protected-node access, and vertiport terminal-resource studies
- synthetic wind, CNS-quality, and energy trend studies
- parameter sensitivity studies on spacing, demand, vehicle profiles, and contingency thresholds
