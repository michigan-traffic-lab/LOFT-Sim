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

The two singleton blocks (`<traffic>`, `<demand_defaults>`) keep the
child-element form. Repeated records — the flows — are attribute-style rows.

## Main Variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `traffic.arrival_rate_per_sec` | `0.2777777778` | Fallback aggregate arrival rate in flights per second, used only when no flows are configured |
| `demand_defaults.vehicle_type` | `hybrid` | Default vehicle profile for flows that do not specify `vehicle_type` |
| `demand_defaults.priority_class` | `regular` | Default priority class for flows |
| `demand_defaults.priority_rank` | `0` | Default priority rank for flows |
| `demand_defaults.begin_s` | `0` | Default flow start time |
| `demand_defaults.end_s` | `""` | Optional default flow end time; blank means the simulation end time |
| `flow@id` | `f0`, `f1`, ... | Flow identity. Optional; a blank id takes the document-order auto name. Must be unique |
| `flow@origin` | OD flow only | Origin vertiport semantic `node_id` |
| `flow@destination` | OD flow only | Destination vertiport semantic `node_id` |
| `flow@route_id` | route flow only | Semantic `route_id` of a route relation the flow follows |
| `flow@routing_mode` | `shortest_path` | OD flows only: `shortest_path`, `route`, or `route_distribution` |
| `flow@route_ids` | optional | OD flows only: comma-separated route IDs; requests are distributed uniformly |
| `flow@route_distribution` | optional | OD flows only: weighted route list, e.g. `route_a:0.7,route_b:0.3` |
| `flow@arrival_model` | inferred | `poisson`, `uniform`, `period`, `probability`, or `number` |
| `flow@arrival_rate_per_hour` | one arrival source required | Poisson rate by default; with `arrival_model=uniform`, evenly spaced flights/hour |
| `flow@arrival_rate_per_sec` | one arrival source required | Same as above in flights/second |
| `flow@vehs_per_hour` / `volume_per_hour` | one arrival source required | SUMO-style evenly spaced volume per hour |
| `flow@period_s` | one arrival source required | Deterministic spacing in seconds |
| `flow@period` | one arrival source required | SUMO-style period; `exp(X)` means Poisson exponential headway with mean `X` seconds |
| `flow@probability_per_second` | one arrival source required | Bernoulli probability of one request per second |
| `flow@number` | one arrival source required | Fixed number of requests, evenly spaced over `begin_s` to `end_s` or simulation end |
| `flow@begin_s` / `flow@end_s` | `demand_defaults` | Active window of the flow |
| `flow@vehicle_type` | `demand_defaults.vehicle_type` | Vehicle profile for this flow, such as `quadrotor`, `fixed_wing`, or `hybrid` |
| `flow@priority_class` | `demand_defaults.priority_class` | Fixed priority class label |
| `flow@priority_rank` | `demand_defaults.priority_rank` | Higher values are scheduled before lower values |
| `flow@service_class` | `""` | Mission/service category carried onto the generated flights |

Arrival source fields are mutually exclusive. Each flow must define exactly one
of: `arrival_rate_per_hour`, `arrival_rate_per_sec`, `vehs_per_hour`,
`volume_per_hour`, `period_s`, `period`, `poisson_period_s`,
`probability_per_second`, or `number`.

## How a flow declares its path

A flow declares its path in exactly ONE of two ways:

- **OD flow** — `origin` + `destination`. The simulator derives the path at
  request time (shortest travel time by default, or one of the route-choice
  modes through `routing_mode`).
- **Route flow** — `route_id`. The flow follows that authored route exactly.

Neither form, or both forms on the same flow, is a hard error naming the flow:
the path definition would be ambiguous and there is no sensible default. A
route flow must NOT carry `origin`/`destination` — a route already carries its
endpoints — and `routing_mode` on a route flow is meaningless (one warning, then
ignored).

## Typical Example

```xml
<demand_config>
  <traffic>
    <!-- Fallback aggregate rate, used only if <flows> is omitted. -->
    <arrival_rate_per_sec>0.2777777778</arrival_rate_per_sec>
  </traffic>
  <demand_defaults>
    <vehicle_type>quadrotor</vehicle_type>
    <priority_class>regular</priority_class>
    <priority_rank>0</priority_rank>
    <begin_s>0</begin_s>
    <end_s></end_s>
  </demand_defaults>
  <flows>
    <!-- OD flow: the simulator derives the path. -->
    <flow id="mair_to_mm_shortest" origin="M-Air" destination="Michigan Medicine"
          arrival_model="poisson" arrival_rate_per_hour="140"/>
    <!-- OD flow choosing between two authored routes. -->
    <flow origin="North Campus" destination="Central Campus"
          arrival_model="uniform" vehs_per_hour="220" vehicle_type="hybrid"
          routing_mode="route_distribution"
          route_distribution="nc_to_cc_main:0.8,nc_to_cc_alt:0.2"/>
    <!-- Route flow: follows the authored route, no origin/destination. -->
    <flow id="mm_express_shuttle" route_id="mair_to_mm_express"
          arrival_model="period" period_s="120" vehicle_type="quadrotor"/>
    <!-- A second flow over the SAME route, with its own arrival process. -->
    <flow id="mm_express_medical" route_id="mair_to_mm_express"
          arrival_model="poisson" arrival_rate_per_hour="6"
          priority_class="medical" priority_rank="10"
          service_class="medical_delivery"/>
  </flows>
</demand_config>
```

## Flow identity

- `id` is optional. Blank ids take the auto name `f0`, `f1`, ... assigned in
  document order over the single `<flows>` list.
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
- The fallback `traffic.arrival_rate_per_sec` covers quick aggregate-demand
  experiments with no flows configured.
- Unknown flow attributes are rejected. Use the documented fields rather than
  ad hoc attributes.
- Retired shared-ID demand fields are rejected with a rename hint to `origin`,
  `destination`, or `route_id`. Values are the semantic node/route IDs from the
  network file.
- The retired `<od_demand>`/`<od_pair>` and `<route_demand>`/`<route>` sections
  are rejected with a pointer to `<flows>`; child-element flow records are
  rejected with the attribute-style spelling of the same row.

## Routes are standalone paths

A route is a path, not demand: an OSM relation with `type=route` whose ordered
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
