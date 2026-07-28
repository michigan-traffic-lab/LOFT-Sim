---
layout: page
title: Operation Strategy Configuration
permalink: /configuration/operation-strategy/
---

## Purpose

The optional operation-strategy XML describes the built-in operational
baseline for one simulation run. It is separate from both the Digital Airspace
Network and demand:

| Input | Owns |
| --- | --- |
| Network (`.osm`) | Stable element identity, 3D geometry, topology, nominal physical/resource attributes, and vehicle eligibility |
| Demand (`.xml`) | Request-arrival processes and request attributes |
| Operation strategy (`.xml`) | Strategic model selection, element-local tactical rules, and contingency model selection |
| Simulation configuration | File references, time, random seed, vehicle/environment settings, physical constraints, and output paths |

This separation lets the same demand and network be evaluated under several
operation strategies without modifying Simulation Core or retagging the map.
The network must not contain operation-policy tags.

## Bind the Optional Input

Reference the file from `simulation_config.xml`:

```xml
<simulation_config>
  <input>
    <network_file>../network/airspace_network_enriched.osm</network_file>
    <demand_file>demand_config.xml</demand_file>
    <operation_strategy_file>operation_strategy.xml</operation_strategy_file>
  </input>
</simulation_config>
```

The path is resolved relative to the simulation configuration. An empty or
omitted `input.operation_strategy_file` is valid and means:

- no strategic operation model;
- Newell following for corridors and terminal paths;
- first-come, first-served (FCFS) sequencing at controlled junctions;
- no network-level contingency model.

Hard physical and safety constraints remain active even when no operation
strategy is supplied.

## Complete V2 Example

```xml
<?xml version="1.0" encoding="utf-8"?>
<operation_strategy>
  <strategy_id>dcb_fcfs_following_v2</strategy_id>
  <schema_version>2.0</schema_version>

  <strategic>
    <model>element_centric_dcb</model>
    <parameters>
      <dcb_capacity_per_hour>auto</dcb_capacity_per_hour>
      <dcb_bucket_s>60</dcb_bucket_s>
      <dcb_horizon_s>900</dcb_horizon_s>
      <max_departure_delay_s>900</max_departure_delay_s>
    </parameters>
  </strategic>

  <tactical>
    <defaults>
      <corridor_model>newell</corridor_model>
      <vertiport_model>newell</vertiport_model>
      <intersection_model>fcfs</intersection_model>
    </defaults>

    <class_defaults>
      <arterial_corridor>
        <control_rule>newell</control_rule>
        <min_headway_m>50</min_headway_m>
        <queue_gap_m>50</queue_gap_m>
        <reservation_buffer_s>45</reservation_buffer_s>
      </arterial_corridor>
      <intersection>
        <sequencing_rule>fcfs</sequencing_rule>
        <node_occupancy_time_s>2</node_occupancy_time_s>
        <node_window_s>10</node_window_s>
      </intersection>
    </class_defaults>

    <element_overrides>
      <element>
        <element_id>priority_corridor_001</element_id>
        <min_headway_m>80</min_headway_m>
      </element>
    </element_overrides>
  </tactical>

  <contingency>
    <model>threshold_closure</model>
    <parameters>
      <evaluation_interval_s>5</evaluation_interval_s>
      <contingency_count_threshold>3</contingency_count_threshold>
      <closure_duration_s>60</closure_duration_s>
      <nav_quality_min>0.45</nav_quality_min>
      <comm_quality_min>0.45</comm_quality_min>
      <wind_speed_max_mps>15</wind_speed_max_mps>
    </parameters>
  </contingency>
</operation_strategy>
```

Use `example/scenarios/default/config/operation_strategy.xml` as a starting
point and assign a distinct `strategy_id` for experiment provenance.

## Root Contract

| Field | Required | Meaning |
| --- | --- | --- |
| `strategy_id` | Yes | Non-empty identity propagated into runtime metadata and supporting outputs |
| `schema_version` | Yes | `2.0` (the short spelling `2` is also accepted) |
| `strategic` | No | One internal strategic model and its parameters; empty/omitted means no strategic model |
| `tactical` | No | Module defaults, class defaults, and exact element overrides |
| `contingency` | No | One contingency model and its parameters; empty/omitted means disabled |

Unknown sections, parameters, models, and legacy names are rejected. New files
must use the V2 hierarchy rather than flat aliases.

## Strategic Layer

The strategic layer decides how requests are admitted, delayed, assigned, or
scheduled. It does not generate demand. Arrival processes belong exclusively
to the demand input.

Canonical built-in models are:

| Model | Behavior |
| --- | --- |
| `4d_volume` | Build a conflict-free route/departure schedule with 4D reservations |
| `4d_volume_opt` | Use the same reservation constraints while optimizing request order with seeded local search |
| `capacity_limited_departure` | Hold and release requests under route/origin/resource capacity meters |
| `element_centric_dcb` | Admit requests only when projected element/time-bucket capacity envelopes remain feasible |

There is no `none` model name. Omit `<strategic>` (or leave it empty) to select
no strategic operation. `poisson` is a demand-arrival model, not a strategic
model. ACI is a runtime interface and is not a strategic model either.

Model parameters belong below `<strategic><parameters>`. Only the keys listed
in the [Strategic Parameter Reference](#strategic-parameter-reference) below
are accepted; anything else is rejected while loading the file. Behavioral
descriptions of each model live in the
[Default Model Library](../../simulation/model-library/).

`max_flights` is a strategic **admission cap**, not a demand-generation limit.
Every request from the demand input is still created in the request ledger;
requests beyond the cap receive an explicit internal `decline` decision that
ACI can inspect or override. Likewise, `planning_horizon_s` controls which
requests the 4D planner can consider, but never deletes future demand. The
preflight model records out-of-window requests as explicit declines, while the
rolling model keeps them pending until they enter its visibility window.

For `element_centric_dcb`, `dcb_capacity_per_hour` accepts a positive fixed
rate, `auto`, `x<positive-scale>` for an analytic corridor-capacity scale, or
`svc<positive-scale>` for a service-resource scale. Invalid, zero, negative,
NaN, and infinite values are rejected.

For `capacity_limited_departure`, `queue_policy` is either `fifo` or
`priority_fifo`. `capacity_scope` is one of `origin`, `route`,
`route_bottleneck`, or `resource_path`. Other spellings are rejected rather
than silently falling back to another policy or scope.

### Strategic Parameter Reference

All keys accepted below `<strategic><parameters>`, grouped by scope. Values
must be finite; the loader rejects out-of-range, NaN, and infinite values with
an explicit message.

General admission and scheduling (all strategic models):

| Key | Default | Meaning |
| --- | --- | --- |
| `planning_horizon_s` | unset | How far ahead of its scheduled departure a request becomes visible to the planner; positive |
| `separation_time_s` | `45` | Required time separation between scheduled flights sharing a volume |
| `node_separation_time_s` | `10` | Required time separation at shared nodes |
| `departure_search_step_s` | `1` | Search step when sliding a departure to a feasible time; positive |
| `max_departure_delay_s` | `900` | Maximum scheduled ground delay before a request is declined |
| `max_flights` | unset | Strategic admission cap (see below); positive integer |
| `priority_node_ids` | unset | Comma-separated node `node_id` list; requests touching any of them rank as priority in scheduling |
| `medical_priority_od_node_ids` | unset | Comma-separated origin/destination pair; requests matching exactly this OD rank as medical priority (takes precedence over `priority_node_ids`) |
| `vehicle_type` | simulation `vehicle.type` | Vehicle profile assumed by strategic planning (`quadrotor`, `fixed_wing`, `hybrid`, or a registered custom profile) |
| `regular_vehicle_type` | `vehicle_type` | Profile assigned to regular missions |
| `priority_vehicle_type` | `hybrid` | Profile assigned to priority missions |

Capacity metering (`capacity_limited_departure`):

| Key | Default | Meaning |
| --- | --- | --- |
| `capacity_scope` | `route_bottleneck` | `origin`, `route`, `route_bottleneck`, or `resource_path` |
| `queue_policy` | `priority_fifo` | `fifo` or `priority_fifo` |
| `default_capacity_per_hour` | `60` | Capacity rate applied where no explicit per-scope rate is given |
| `metering_interval_s` | `60` | Interval between release evaluations; positive |
| `max_ground_delay_s` | `600` | Maximum time a request may wait in the meter queue |
| `reject_after_max_delay` | `true` | Decline requests that exceed `max_ground_delay_s` instead of holding them forever |
| `initial_bucket_fill` | `true` | Start capacity buckets full so the first flights release immediately |
| `route_capacity_per_hour` | unset | Per-route rate map, e.g. `route_a:30,route_b:45` |
| `origin_capacity_per_hour` | unset | Per-origin-vertiport rate map |
| `destination_capacity_per_hour` | unset | Per-destination-vertiport rate map |
| `corridor_capacity_per_hour` | unset | Per-corridor rate map (used by `resource_path` scope) |
| `node_capacity_per_hour` | unset | Per-node rate map (used by `resource_path` scope) |

Demand-capacity balancing (`element_centric_dcb`):

| Key | Default | Meaning |
| --- | --- | --- |
| `dcb_capacity_per_hour` | `auto` | Positive fixed rate, `auto`, `x<scale>` (analytic corridor-capacity scale), or `svc<scale>` (service-resource scale) |
| `dcb_bucket_s` | `60` | Width of each element/time capacity bucket |
| `dcb_horizon_s` | `900` | Projection horizon over which envelopes are checked |
| `dcb_capacity_window_s` | `300` | Sliding window used to estimate realized element throughput |
| `dcb_release_step_s` | `1` | Step when searching for the next feasible release time |
| `dcb_metering_interval_s` | `5` | Interval between DCB metering evaluations |
| `dcb_default_speed_mps` | `10` | Speed assumed for element transit-time projection when no corridor speed applies |

4D volume scheduling (`4d_volume`, `4d_volume_opt`):

| Key | Default | Meaning |
| --- | --- | --- |
| `fourd_rolling` | `true` | `true` runs the rolling-horizon planner that replans in flight; `false` builds one preflight schedule before the run |
| `fourd_replan_interval_s` | `60` | Rolling planner replan interval |
| `fourd_announce_lead_s` | `300` | How far before departure a request is announced to the rolling planner |
| `fourd_commit_horizon_s` | `0` | Once scheduled within this horizon a departure is frozen; `0` disables freezing |
| `fourd_optimize_iterations` | `240` | (`4d_volume_opt`) local-search iteration budget |
| `fourd_optimize_patience` | `60` | (`4d_volume_opt`) iterations without improvement before stopping early |

## Tactical Layer

Tactical behavior is resolved locally for each airspace element.

### Module Defaults

Place module-wide choices below `<tactical><defaults>`:

| Key | Supported values |
| --- | --- |
| `corridor_model` | `newell`, `idm`, `constant_speed` |
| `vertiport_model` | `newell`, `idm`, `constant_speed` |
| `intersection_model` | `fcfs`, `uncontrolled` |
| `idm_time_headway_s` | Positive IDM desired time headway |
| `idm_min_gap_m` | Nonnegative IDM minimum gap; consumed directly by the IDM model |
| `idm_accel_mps2` | Positive IDM comfortable acceleration |
| `idm_decel_mps2` | Positive IDM comfortable deceleration |
| `idm_delta` | IDM acceleration exponent, at least `1` |

### Class Defaults and Element Overrides

`class_defaults` targets authored element classes. Corridor keys match
`corridor_type`; controlled-node keys include `intersection`, `vertiport`,
`diverging_point`, and `waypoint`. `element_overrides` targets exactly one
element by its semantic ID — an `element_id` whose value is the element's
`node_id` or `corridor_id` from the network file (an `element_id="..."`
attribute on `<element>` is also accepted). The retired shared-ID spelling is
rejected with a rename hint. Because corridors are pre-split and fully
independent, an override on one split segment (for example `corridor_001`) never
affects another segment (`corridor_002`). The IDs do not encode a parent/sibling
relationship.

```xml
<tactical>
  <class_defaults>
    <access_corridor>
      <min_headway_m>60</min_headway_m>
    </access_corridor>
  </class_defaults>
  <element_overrides>
    <element>
      <element_id>hospital_merge</element_id>
      <sequencing_rule>fcfs</sequencing_rule>
    </element>
  </element_overrides>
</tactical>
```

Supported local fields are:

| Target | Fields |
| --- | --- |
| Corridor-like element | `control_rule`, `min_headway_m`, `queue_gap_m`, `reservation_buffer_s` |
| Controlled node | `sequencing_rule`, `node_occupancy_time_s`, `node_window_s`, `protected_exit_distance_m`, `protected_zone_timeout_s`, `queue_capture_distance_m` |
| Vertiport | The node fields above plus `control_rule` for its derived terminal zones |

All distances, durations, rates, and thresholds must be finite. Local
headways, queue gaps, node windows, occupancy times, capture distances, and
protected-zone timeouts must be positive; `reservation_buffer_s` may be zero.
Quality thresholds such as `nav_quality_min` and `comm_quality_min` must be in
`[0, 1]`. Invalid values are rejected while loading the strategy instead of
being clamped at runtime.

Resolution order is:

```text
ACI runtime override
  -> exact element override
  -> class default
  -> tactical module default
  -> built-in default
```

An ACI override is temporary runtime state; it does not modify this XML file.

## Contingency Layer

`threshold_closure` is the built-in network contingency model. At its
evaluation interval it observes environmental/CNS conditions and can close
affected resources after a configured number of degraded samples. Its
parameters belong below `<contingency><parameters>`.

| Parameter | Meaning |
| --- | --- |
| `evaluation_interval_s` | Time between checks |
| `contingency_count_threshold` | Consecutive degraded samples required |
| `closure_duration_s` | Temporary closure duration |
| `nav_quality_min`, `comm_quality_min` | Minimum acceptable CNS quality |
| `wind_speed_max_mps`, `vertical_wind_max_mps` | Wind limits |
| `temperature_max_c` | Temperature limit |

Use `<model>disabled</model>` or omit the contingency section for no
network-level contingency strategy. Hard vehicle and separation safety remains
active.

## ACI Relationship

Do not add an ACI declaration to this file. A controller attaches later from a
Python run script. It can inspect an internal model's default decision and
apply a request, vehicle, or element override. When no ACI command is active,
the XML/internal result remains in force. See the [ACI Reference](../../aci/).

## Migrating Old Files

Old `operating_policy.xml` files must be converted once:

| Old | V2 |
| --- | --- |
| `<operating_policy>` | `<operation_strategy>` |
| `<strategy_id>` | `<strategy_id>` |
| `input.operating_policy_file` | `input.operation_strategy_file` |
| `<strategic><mode>` | `<strategic><model>` |
| `capacity_per_hour` | `default_capacity_per_hour` |
| Strategic/contingency values beside the model | Move them into `<parameters>` |
| Tactical module values directly below `<tactical>` | Move them into `<defaults>` |
| `preflight_4d` | `4d_volume` |
| `poisson` strategic mode | Configure the arrival process in the demand file; omit `<strategic>` |
| `external_policy` / `external_aci` | Remove; ACI requires no XML selection |
| Retired shared-ID field in `element_overrides` | `<element_id>` (value is the element's semantic `node_id` or `corridor_id`) |

The network loader also rejects legacy operation tags in OSM. Use the one-time
network migration tool to extract valid local rules into the operation-strategy
file and to materialize explicit 3D paths for old two-dimensional networks.
Simulation Core does not infer an operation strategy or silently insert vertical
geometry at runtime.

## Validate

```bash
loft-sim validate -c example/scenarios/default/config/simulation_config.xml
loft-sim run -c example/scenarios/default/config/simulation_config.xml --nogui
```

Validation rejects unsupported schema versions, unknown keys, legacy model
aliases, and model parameters placed at the wrong hierarchy. Binding reports
class names or `element_id` overrides that do not match the loaded network.

See [Simulation Configuration](../simulation-config/) for runtime settings and
the [LOFT-Sim Airspace Network Editor repository](https://github.com/cherryh2021/LOFT-Sim-Airspace-Editor)
for the static network tag reference.
