---
layout: page
title: Demand Configuration
permalink: /configuration/demand-config/
---

## Purpose

`example/scenarios/default/config/demand_config.xml` defines the scenario demand rates used by the simulator's flight generator.

## Main Variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `traffic.arrival_rate_per_sec` | `0.2777777778` | Fallback aggregate arrival rate in flights per second when no OD-specific rates are provided |
| `demand_defaults.vehicle_type` | `hybrid` | Default vehicle profile for OD rows that do not specify `vehicle_type` |
| `demand_defaults.priority_class` | `regular` | Default priority class for OD rows |
| `demand_defaults.priority_rank` | `0` | Default priority rank for OD rows |
| `demand_defaults.begin_s` | `0` | Default stream start time |
| `demand_defaults.end_s` | `""` | Optional default stream end time; blank means the simulation end time |
| `od_demand.od_pair.id` | generated | Optional stream ID used for review and tooling |
| `od_demand.od_pair.origin` | required | Origin vertiport semantic `node_id` for one directed OD stream |
| `od_demand.od_pair.destination` | required | Destination vertiport semantic `node_id` for one directed OD stream |
| `od_demand.od_pair.arrival_model` | inferred | `poisson`, `uniform`, `period`, `probability`, or `number` |
| `od_demand.od_pair.arrival_rate_per_hour` | one arrival source required | Poisson rate by default; with `arrival_model=uniform`, evenly spaced flights/hour |
| `od_demand.od_pair.arrival_rate_per_sec` | one arrival source required | Same as above in flights/second |
| `od_demand.od_pair.vehs_per_hour` / `volume_per_hour` | one arrival source required | SUMO-style evenly spaced volume per hour |
| `od_demand.od_pair.period_s` | one arrival source required | Deterministic spacing in seconds |
| `od_demand.od_pair.period` | one arrival source required | SUMO-style period; `exp(X)` means Poisson exponential headway with mean `X` seconds |
| `od_demand.od_pair.probability_per_second` | one arrival source required | Bernoulli probability of one request per second |
| `od_demand.od_pair.number` | one arrival source required | Fixed number of requests, evenly spaced over `begin_s` to `end_s` or simulation end |
| `od_demand.od_pair.routing_mode` | `shortest_path` | `shortest_path`, `route`, or `route_distribution` |
| `od_demand.od_pair.route_id` | optional | One semantic route ID to use for this OD stream |
| `od_demand.od_pair.route_ids` | optional | Comma-separated route IDs; requests are distributed uniformly |
| `od_demand.od_pair.route_distribution` | optional | Weighted route list, e.g. `route_a:0.7,route_b:0.3` |
| `od_demand.od_pair.vehicle_type` | `demand_defaults.vehicle_type` | Optional vehicle profile for this stream, such as `quadrotor`, `fixed_wing`, or `hybrid` |
| `od_demand.od_pair.priority_class` | `demand_defaults.priority_class` | Fixed priority class label |
| `od_demand.od_pair.priority_rank` | `demand_defaults.priority_rank` | Higher values are scheduled before lower values |
| `route_demand.route.route_id` | required | Semantic `route_id` of a route relation |
| `route_demand.route.origin` | required | Semantic origin vertiport `node_id`; must match the route start |
| `route_demand.route.destination` | required | Semantic destination vertiport `node_id`; must match the route end |
| `route_demand.route.*arrival fields*` | one required | Same mutually exclusive arrival fields as OD streams |
| `route_demand.route.vehicle_type` | `demand_defaults.vehicle_type` | Optional vehicle profile for this stream |

Arrival source fields are mutually exclusive. Each OD or route stream must define exactly one of: `arrival_rate_per_hour`, `arrival_rate_per_sec`, `vehs_per_hour`, `volume_per_hour`, `period_s`, `period`, `poisson_period_s`, `probability_per_second`, or `number`.

## Typical Example

```xml
<demand_config>
  <traffic>
    <!-- Fallback aggregate rate if od_demand is omitted. -->
    <arrival_rate_per_sec>0.2777777778</arrival_rate_per_sec>
  </traffic>
  <demand_defaults>
    <vehicle_type>quadrotor</vehicle_type>
    <priority_class>regular</priority_class>
    <priority_rank>0</priority_rank>
    <begin_s>0</begin_s>
    <end_s></end_s>
  </demand_defaults>
  <od_demand>
    <od_pair>
      <id>mair_to_mm_shortest</id>
      <origin>M-Air</origin>
      <destination>Michigan Medicine</destination>
      <arrival_model>poisson</arrival_model>
      <arrival_rate_per_hour>140</arrival_rate_per_hour>
    </od_pair>
    <od_pair>
      <origin>North Campus</origin>
      <destination>Central Campus</destination>
      <arrival_model>uniform</arrival_model>
      <vehs_per_hour>220</vehs_per_hour>
      <vehicle_type>hybrid</vehicle_type>
      <routing_mode>route_distribution</routing_mode>
      <route_distribution>nc_to_cc_main:0.8,nc_to_cc_alt:0.2</route_distribution>
    </od_pair>
  </od_demand>
  <route_demand>
    <route>
      <route_id>mair_to_mm_express</route_id>
      <origin>M-Air</origin>
      <destination>Michigan Medicine</destination>
      <arrival_model>period</arrival_model>
      <period_s>120</period_s>
      <vehicle_type>quadrotor</vehicle_type>
    </route>
  </route_demand>
</demand_config>
```

## Notes

- When `od_demand` is present, each directed OD pair is generated as an independent demand stream using its own arrival model.
- Multiple rows with the same origin and destination stack additively. Two identical `20` flights/hour rows load as `40` flights/hour for that OD.
- Rows with the same OD but different fixed parameters remain distinct streams. For example, one `quadrotor` row and one `hybrid` row generate both vehicle types on that OD.
- The aggregate scenario rate is the sum of all configured OD-stream rates.
- The fallback `traffic.arrival_rate_per_sec` is retained for older configs and quick aggregate-demand experiments.
- Unknown demand parameters are rejected. Use the documented fixed fields rather than ad hoc tags.
- Retired shared-ID demand fields are rejected with a rename hint to `origin`,
  `destination`, or `route_id`. Values are the semantic node/route IDs from the
  network file.

## OD Streams vs Route Streams

- **OD stream** (`od_demand.od_pair`): flights are routed automatically along the
  shortest travel-time path from origin to destination at request time unless
  `routing_mode` names one or more route IDs.
- **Route stream** (`route_demand.route`): flights follow the exact corridor
  sequence of a user-defined route. A route is an OSM relation with `type=route`
  whose ordered members are corridor ways; each member way must start at the node
  where the previous one ends (head-to-tail, in the way drawing direction). The
  route must start and end at vertiports.
- For OD streams with `routing_mode=route` or `route_distribution`, every
  referenced route must connect the configured origin and destination directly
  through the airborne corridor network.
- If no airborne corridor path exists between two configured vertiports, the
  simulator prints a warning and skips that stream. Intermediate vertiport
  land-and-relaunch transfers are not considered a connected OD path.
- Both kinds of stream can be mixed in one demand file. Their arrival processes
  remain independent of whether the operation strategy selects `4d_volume`,
  `4d_volume_opt`, `capacity_limited_departure`, `element_centric_dcb`, or no
  strategic model.
- Routes are created in the Airspace Network Editor: select consecutive corridor ways, then
  **LOFT-Sim Airspace → Network Editing → Create Route from Selected Corridors**.
