---
layout: page
title: Demand Configuration
permalink: /configuration/demand-config/
---

## Purpose

`example/scenarios/default/config/demand_config.xml` defines the scenario demand
used by the simulator's flight generator. Demand is a list of **flows**. A flow
is one demand stream: an arrival process, a path definition, and the fixed
parameters of the flights it produces.

Every element of the document is attribute-style: the repeated `<flow>` rows
and the singleton `<traffic>` / `<demand_defaults>` blocks alike. Nesting only
groups; a value is never element text.

Keys carry no unit suffix. Seconds are the implicit time unit and per-second
the implicit rate unit; a key spells out its unit only when it is not the base
unit (`arrival_rate_per_hour`).

## Main Variables

| Variable | Unit | Default | Meaning |
| --- | --- | --- | --- |
| `traffic.arrival_rate` | 1/s | `0.2777777778` | Fallback aggregate arrival rate in flights per second, used only when no flows are configured |
| `demand_defaults.vehicle_type` | name | `hybrid` | Default vehicle type for flows that do not specify `vehicle_type` |
| `demand_defaults.priority_class` | label | `regular` | Default priority class for flows |
| `demand_defaults.priority_rank` | integer | `0` | Default priority rank for flows |
| `demand_defaults.begin` | s | `0` | Default flow start time |
| `demand_defaults.end` | s | *(omitted)* | Optional default flow end time; omitted means the simulation end time |
| `flow@flow_id` | name | `f0`, `f1`, ... | Flow identity, and the FIRST attribute of the row. Optional; a blank id takes the document-order auto name. Must be unique |
| `flow@origin` | `node_id` | OD flow only | Origin vertiport semantic `node_id` |
| `flow@destination` | `node_id` | OD flow only | Destination vertiport semantic `node_id` |
| `flow@route` | `route_id` | route flow only | The route relation the flow follows, referenced by its semantic `route_id` |
| `flow@routing_mode` | name | `shortest_path` | OD flows only: `shortest_path`, `route`, or `route_distribution` |
| `flow@routes` | list | optional | OD flows only: comma-separated route references; requests are distributed uniformly |
| `flow@route_distribution` | list | optional | OD flows only: weighted route list, e.g. `route_a:0.7,route_b:0.3` |
| `flow@arrival_model` | name | inferred | `poisson`, `uniform`, `probability`, or `count` |
| `flow@arrival_rate` | 1/s | one arrival source required | Expected arrivals per second |
| `flow@arrival_rate_per_hour` | 1/h | one arrival source required | The same rate expressed per hour |
| `flow@period` | s | one arrival source required | Deterministic headway between arrivals |
| `flow@probability` | probability | one arrival source required | Bernoulli probability of one request per second |
| `flow@count` | integer | one arrival source required | Fixed number of requests, evenly spaced over `begin` to `end` or simulation end |
| `flow@begin` / `flow@end` | s | `demand_defaults` | Active window of the flow |
| `flow@vehicle_type` | name | `demand_defaults.vehicle_type` | Vehicle type for this flow: `quadrotor`, `fixed_wing`, `hybrid`, or a user-defined type |
| `flow@priority_class` | label | `demand_defaults.priority_class` | Fixed priority class label |
| `flow@priority_rank` | integer | `demand_defaults.priority_rank` | Higher values are scheduled before lower values |
| `flow@service_class` | label | `""` | Mission/service category carried onto the generated flights |

## Arrival models and their parameters

There are exactly four arrival models and exactly five ways to parameterize
them. There are no synonym spellings.

| `arrival_model` | Process | Parameter |
| --- | --- | --- |
| `poisson` | Exponential headways | `arrival_rate` or `arrival_rate_per_hour` (or `period` as the mean headway) |
| `uniform` | Evenly spaced arrivals | `period`, or a rate that implies the headway |
| `probability` | Per-second Bernoulli trial | `probability` |
| `count` | A fixed number, evenly spaced over the flow window | `count` |

`uniform` is the model name for evenly spaced arrivals; `period` is a
parameter key. No word does double duty.

Arrival source fields are mutually exclusive: each flow defines exactly one of
`arrival_rate`, `arrival_rate_per_hour`, `period`, `probability`, or `count`.
Omitting `arrival_model` infers it from the source: a rate implies `poisson`, a
`period` implies `uniform`, and `probability`/`count` imply themselves.

## Identity leads, and a reference is not an `_id`

Two naming rules govern a `<flow>` row, and both match SUMO.

**`flow_id` is the FIRST attribute.** A reader scanning a demand file is looking
for WHICH flow a row is, not what it points at. `tools/check_conventions.py`
RULE-11 enforces the position in every authored document. The loader accepts any
order XML hands it, deliberately: XML attribute order is not semantic, and a
machine-written file must not be able to become unreadable-but-valid.

**An attribute that DEFINES an identity is `<thing>_id`; one that REFERENCES
another object is named after that object's TYPE, with no `_id` suffix.** This
is SUMO's own split — `<route id="r0">` defines a route and
`<vehicle route="r0">` references one — so a flow following an authored route
says `route="r0"` while the route relation itself carries `route_id="r0"`, and
the plural candidate list is `routes="r1,r2"`. The retired `route_id` /
`route_ids` spellings on a flow are rejected with the replacement named.

A row that IS ABOUT an object is the recorded exception and stays keyed by that
object's identity: `<corridor corridor_id="c3">` in `corridor_overrides` and
`<element element_id="c3">` in an operation strategy. There the reference IS the
row's identity, which is the same line SUMO draws between `<edgeData id="...">`
and `<vehicle route="...">`. `route_distribution` also keeps its name: it is a
weighted distribution literal (`r1:0.7,r2:0.3`), not a single reference.

## How a flow declares its path

A flow declares its path in exactly ONE of two ways:

- **OD flow** — `origin` + `destination`. The simulator derives the path at
  request time (shortest travel time by default, or one of the route-choice
  modes through `routing_mode`).
- **Route flow** — `route`. The flow follows that authored route exactly.

Neither form, or both forms on the same flow, is a hard error naming the flow:
the path definition would be ambiguous and there is no sensible default. A
route flow must NOT carry `origin`/`destination` — a route already carries its
endpoints — and `routing_mode` on a route flow is meaningless (one warning, then
ignored).

## Typical Example

```xml
<demand_config>
  <!-- Fallback aggregate rate, used only if <flows> is omitted. -->
  <traffic arrival_rate="0.2777777778" />
  <demand_defaults vehicle_type="quadrotor" priority_class="regular"
                   priority_rank="0" begin="0" />
  <flows>
    <!-- OD flow: the simulator derives the path. -->
    <flow flow_id="mair_to_mm_shortest" origin="M-Air" destination="Michigan Medicine"
          arrival_model="poisson" arrival_rate_per_hour="140"/>
    <!-- OD flow choosing between two authored routes. -->
    <flow flow_id="nc_to_cc_spread" origin="North Campus" destination="Central Campus"
          arrival_model="uniform" arrival_rate_per_hour="220" vehicle_type="hybrid"
          routing_mode="route_distribution"
          route_distribution="nc_to_cc_main:0.8,nc_to_cc_alt:0.2"/>
    <!-- Route flow: follows the authored route, no origin/destination. -->
    <flow flow_id="mm_express_shuttle" route="mair_to_mm_express"
          arrival_model="uniform" period="120" vehicle_type="quadrotor"/>
    <!-- A second flow over the SAME route, with its own arrival process. -->
    <flow flow_id="mm_express_medical" route="mair_to_mm_express"
          arrival_model="poisson" arrival_rate_per_hour="6"
          priority_class="medical" priority_rank="10"
          service_class="medical_delivery"/>
  </flows>
</demand_config>
```

## Flow identity

- `flow_id` is optional. Blank ids take the auto name `f0`, `f1`, ... assigned
  in document order over the single `<flows>` list. The OSM-format primitives
  (`id`, `lat`, `lon`, `k`, `v`, `ref`) keep their bare names in the network
  file; a demand flow is ours, so its identity attribute is `flow_id`.
- Ids must be unique. A duplicate — between two authored ids, or between an
  authored id and an auto-generated one — is a hard error.
- The id is functional, not decorative: it names the flow in every demand
  diagnostic, and every generated request carries it (`demand_id`). The
  preflight-schedule output writes it as the `demand_id` attribute of each
  `<flight>` row, so a schedule can be grouped by flow even when several flows
  share one route.

## Notes

- Each flow is an independent demand stream with its own arrival model.
- Flows over the same OD pair stack additively. Two identical `20` flights/hour
  OD flows load as `40` flights/hour for that OD.
- Flows with the same path but different fixed parameters remain distinct
  streams. For example one `quadrotor` flow and one `hybrid` flow generate both
  vehicle types on that path.
- The aggregate scenario rate is the sum of all configured flow rates.
- The fallback `traffic.arrival_rate` covers quick aggregate-demand
  experiments with no flows configured.
- Unknown flow attributes are rejected. Use the documented fields rather than
  ad hoc attributes.
- Retired demand fields are rejected with a rename hint naming the
  replacement: `origin_object_id` → `origin`, `destination_object_id` →
  `destination`, `route_object_id` / `route_id` → `route`, `route_ids` →
  `routes`. Values are the semantic node/route IDs from the network file.
- The retired `<od_demand>`/`<od_pair>` and `<route_demand>`/`<route>` sections
  are rejected with a pointer to `<flows>`; a child-element value anywhere in
  the document is rejected with the attribute-style spelling of the same
  element.

## Routes are standalone paths

A route is a path, not demand: an OSM relation with `type=air_route` whose ordered
members are corridor ways, each starting where the previous one ends
(head-to-tail, in the way drawing direction). It carries no arrival process, no
vehicle type, and no schedule — those belong to the flows that reference it, and
several flows may reference the same route.

- A route must start and end at vertiports.
- For OD flows with `routing_mode=route` or `route_distribution`, every
  referenced route must connect the configured origin and destination directly
  through the airborne corridor network.
- If no airborne corridor path exists between two configured vertiports, the
  simulator prints a warning naming the flow and skips it. Intermediate
  vertiport land-and-relaunch transfers are not considered a connected OD path.
- OD and route flows mix freely in one file. Their arrival processes stay
  independent of whether the operation strategy selects `4d_volume`,
  `4d_volume_opt`, `capacity_limited_departure`, `element_centric_dcb`, or no
  strategic model.
- Routes are created in the Airspace Network Editor: select consecutive corridor
  ways, then **LOFT-Sim Airspace → Network Editing → Create Route from Selected
  Corridors**.
