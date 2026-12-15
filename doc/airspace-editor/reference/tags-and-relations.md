---
layout: default
title: Tags and Relations
permalink: /airspace-editor/reference/tags-and-relations/
---

# Tags and Relations

This page is a lookup table for the current schema, based on the generated schema and the code that writes and exports the files.

## File Ownership

| File | Owns | Does not own |
| --- | --- | --- |
| `network/airspace_network.osm` | Airspace nodes, corridor ways, and route relations. | CNS infrastructure site nodes, demand streams, smoothing configuration, operation strategy. |
| `network/infrastructure.osm` | CNS service sites as OSM nodes with `node_id`, `node_type`, model key, position, and the model parameters set on each site. | Corridors, vertiports, route relations, sampled support points. |
| `config/demand_config.xml` | Vehicle-type definitions plus route and OD flows. | Route relation geometry. |
| `config/additional.xml` | Network smoothing settings and supported additional records. | CNS sites and vehicle-type definitions. |
| `config/operation_strategy.xml` | Tactical/strategic element defaults and overrides such as headway and node sequencing, when used by the simulator scenario. | Ordinary OSM tags on nodes or ways. |
| `config/simulation_config.xml` | Runtime duration, inputs, outputs, and strategic-layer selection. | The actual network geometry or site records. |

## Typed Identifiers

The old shared `object_id` is not current schema. The current schema uses one semantic ID tag per OSM element kind.

| OSM entity | Classifier | Semantic ID | File |
| --- | --- | --- | --- |
| Airspace node | `node_type` | `node_id` | `network/airspace_network.osm` |
| Corridor way | `way_type` | `corridor_id` | `network/airspace_network.osm` |
| Route relation | `type=air_route` | `route_id` | `network/airspace_network.osm` |
| CNS site node | `node_type` | `node_id` | `network/infrastructure.osm` |

Semantic IDs share one uniqueness namespace across the network: do not reuse the same text as both a `node_id` and a `corridor_id`.

## Airspace Node Tags

Airspace nodes live in `network/airspace_network.osm`. They are OSM `<node>` elements.

| Tag | Required | Values / type | Meaning |
| --- | --- | --- | --- |
| `node_id` | yes | string | Semantic node ID, minted as `n0`, `n1`, ... when created by the editor. |
| `node_type` | yes | `vertiport`, `cont_site`, `intersection`, `diverging_point`, `waypoint` | Airspace node class. |
| `altitude` | yes | float, meters by default | Node altitude. Corridors do not carry altitude; they inherit altitude from their nodes. |
| `pad_count` | optional | positive integer | Vertiport pad capacity. If absent, the simulator default `1` applies. |
| `vehicle_access` | required on contingency landing site | `all` or comma-separated profile names | Vehicle profiles allowed to use the contingency landing site. |
| `max_landing_rate_per_hour` | required on contingency landing site | positive float, 1/h | Emergency landing acceptance rate. This is not a departure capacity. |
| `emergency_only` | optional on contingency landing site | `true` / `false` | Documents that the node is reserved for contingency recovery rather than ordinary OD-flow origins or destinations. |
| `smoothing_weight` | optional | positive float | NURBS/weighted smoothing influence. If absent, default behavior is weight `1.0`. |
| `smoothing_anchor` | optional | `true` / `false` | If `true`, NURBS smoothing must pass through this node. |

`pad_count` is only meaningful on `node_type=vertiport`. A
`node_type=cont_site` is landing-only: it should not be used as
an ordinary OD origin, and route and demand editing still treats regular
vertiports as the normal terminals. `smoothing_weight` and `smoothing_anchor`
are ordinary node tags because they control how the selected geometry node
participates in smoothing.

## Corridor Way Tags

Corridors live in `network/airspace_network.osm` as OSM `<way>` elements.

| Tag | Required | Values / type | Meaning |
| --- | --- | --- | --- |
| `corridor_id` | yes | string | Semantic corridor ID, minted as `c0`, `c1`, ... when created by the editor. |
| `way_type` | yes | `corridor`, `vertiport_terminal` | Structural way class. Simulator behavior keys on this tag. |
| `nominal_speed` | optional | positive float, m/s | Corridor cruise-speed target. If absent, the scenario vehicle cruise speed is used. |
| `geofencing_buffer` | optional | non-negative float, m | Lateral containment buffer around the corridor centerline. If absent, the scenario separation buffer is used. |
| `vehicle_access` | optional | `all` or comma-separated profile names | Vehicle profiles allowed to use the corridor. Known defaults include `quadrotor`, `fixed_wing`, and `hybrid`. |

Corridor direction comes only from OSM way node order. The retired
`corridor_type`, `priority_corridor`, and `direction` tags are no longer part of
the simulator contract.

## Route Relation Tags

Routes live in `network/airspace_network.osm` as OSM `<relation>` elements. Their members are corridor ways.

<!-- loft-xml: illustrative - OpenStreetMap data; no LOFT schema covers OSM files -->
```xml
<relation id="-75">
  <member type="way" ref="-1796" role="" />
  <tag k="route_id" v="r0" />
  <tag k="type" v="air_route" />
</relation>
```

| Tag / field | Required | Meaning |
| --- | --- | --- |
| `type=air_route` | yes | Marks the relation as a route relation. Deliberately not `type=route`: that is OpenStreetMap's PUBLIC relation type for real-world transport routes and obliges a `route=<mode>` subtag, which a UAM corridor chain does not satisfy. The simulator rejects the old spelling. |
| `route_id` | yes | Semantic route ID used by demand streams. |
| `<member type="way" ref="...">` | yes | Ordered corridor sequence. Member order and way direction must chain head-to-tail. |

Demand attributes do not belong on the route relation. Route flows and OD flows are written to `config/demand_config.xml`. The Demand Panel may temporarily select route members for highlighting, but that does not turn demand fields into corridor tags.

## CNS Site Tags

CNS service sites live in `network/infrastructure.osm`, not in `airspace_network.osm`. Each site is one OSM node with `lat` / `lon` position plus tags.

| Tag | Required | Values / type | Meaning |
| --- | --- | --- | --- |
| `node_id` | yes | string | Semantic site ID. It uses the same `node_id` key because a site is still an OSM node. |
| `node_type` | yes | `comm_site`, `nav_site`, `surv_site` | CNS service dimension. |
| `coverage_radius` | yes | positive float, m | Site coverage radius. This is required because a missing value would be read as `0`. |
| `comm_model` | yes on comm sites | `radius_decay`, `ppp_2d_sinr` | Communication model selector. Always written by the preset; the preset default is `radius_decay`. |
| `nav_model` | yes on nav sites | `radius_decay`, `rtk_single_base` | Navigation model selector. Always written by the preset; the preset default is `radius_decay`. |
| `surv_model` | yes on surveillance sites | `radius_decay`, `remote_id_network_receiver` | Surveillance model selector. Always written by the preset; the preset default is `radius_decay`. |

Retired CNS tags are stripped or warned about: `airspace`, `object_type`, `infrastructure_type`, `support_dimension`, and `support_level` should not be set on current CNS sites.

### Shared Radius-Decay Parameters

These optional tags apply to `radius_decay` sites. In this table and the three
below, *dimensionless* marks a ratio, probability or count, and *none (text)*
a name rather than a number.

| Tag | Unit | Default | Meaning |
| --- | --- | --- | --- |
| `core_radius` | m | `0` | Full-quality core radius. |
| `max_quality` | dimensionless | `0.85` | Quality inside the core radius. |
| `min_quality` | dimensionless | `0.25` | Quality at the coverage edge. |

### Communication Site Parameters

`node_type=comm_site` supports `comm_model=radius_decay` and `comm_model=ppp_2d_sinr`.

| Model | Tag | Unit |
| --- | --- | --- |
| `radius_decay` | `core_radius`, `max_quality`, `min_quality` | See [Shared Radius-Decay Parameters](#shared-radius-decay-parameters) |
| `ppp_2d_sinr` | `comm_protocol` | none (text) |
| `ppp_2d_sinr` | `transmit_power` | dBm |
| `ppp_2d_sinr` | `path_loss_exponent` | dimensionless |
| `ppp_2d_sinr` | `path_loss_constant` | dB |
| `ppp_2d_sinr` | `noise_power` | dBm |
| `ppp_2d_sinr` | `min_link_distance` | m |
| `ppp_2d_sinr` | `max_interference_range` | m |
| `ppp_2d_sinr` | `sinr_quality_min` | dB |
| `ppp_2d_sinr` | `sinr_quality_max` | dB |
| `ppp_2d_sinr` | `packet_size` | bit |
| `ppp_2d_sinr` | `blocklength` | dimensionless |
| `ppp_2d_sinr` | `status_link_bandwidth` | Hz |
| `ppp_2d_sinr` | `target_packet_error_rate` | dimensionless |
| `ppp_2d_sinr` | `base_latency` | s |
| `ppp_2d_sinr` | `retransmission_delay` | s |
| `ppp_2d_sinr` | `min_update_rate` | Hz |
| `ppp_2d_sinr` | `max_update_rate` | Hz |
| `ppp_2d_sinr` | `channel_group` | none (text) |
| `ppp_2d_sinr` | `scheduler_interval` | s |
| `ppp_2d_sinr` | `max_retransmissions` | dimensionless |
| `ppp_2d_sinr` | `channel_load` | dimensionless |
| `ppp_2d_sinr` | `desired_update_rate` | Hz |

`comm_protocol` can be `finite_blocklength_direct` or `cellular_c2_simplified`.

### Navigation Site Parameters

`node_type=nav_site` supports `nav_model=radius_decay` and `nav_model=rtk_single_base`.

| Model | Tag | Unit |
| --- | --- | --- |
| `radius_decay` | `core_radius`, `max_quality`, `min_quality` | See [Shared Radius-Decay Parameters](#shared-radius-decay-parameters) |
| `rtk_single_base` | `rtk_baseline_midpoint` | m |
| `rtk_single_base` | `rtk_baseline_transition` | m |
| `rtk_single_base` | `rtk_correction_quality` | dimensionless |
| `rtk_single_base` | `rtk_correction_link_quality` | dimensionless |
| `rtk_single_base` | `rtk_fixed_horizontal_error` | m |
| `rtk_single_base` | `standalone_horizontal_error` | m |
| `rtk_single_base` | `rtk_fixed_vertical_error` | m |
| `rtk_single_base` | `standalone_vertical_error` | m |
| `rtk_single_base` | `max_quality` | dimensionless |
| `rtk_single_base` | `min_quality` | dimensionless |

### Surveillance Site Parameters

`node_type=surv_site` supports `surv_model=radius_decay` and `surv_model=remote_id_network_receiver`.

| Model | Tag | Unit |
| --- | --- | --- |
| `radius_decay` | `core_radius`, `max_quality`, `min_quality` | See [Shared Radius-Decay Parameters](#shared-radius-decay-parameters) |
| `remote_id_network_receiver` | `remote_id_d50` | m |
| `remote_id_network_receiver` | `remote_id_transition` | m |
| `remote_id_network_receiver` | `receiver_availability` | dimensionless |
| `remote_id_network_receiver` | `backend_success_rate` | dimensionless |
| `remote_id_network_receiver` | `remote_id_nominal_rate` | Hz |
| `remote_id_network_receiver` | `remote_id_min_update_rate` | Hz |
| `remote_id_network_receiver` | `remote_id_base_latency` | s |
| `remote_id_network_receiver` | `remote_id_extra_gap_latency` | s |
| `remote_id_network_receiver` | `remote_id_latency_std` | s |
| `remote_id_network_receiver` | `source_position_error_std` | m |
| `remote_id_network_receiver` | `source_altitude_error_std` | m |

## Demand XML

`config/demand_config.xml` owns both `<vTypes>` and `<flows>`. A route relation
defines `route_id="r0"`; a route flow references it as `route="r0"`. OD flows
use `origin` and `destination`. The retired `<traffic>`, `<demand_defaults>`, and
flow-side `route_id` spellings are not current schema.

## Additional XML

`config/additional.xml` is configuration, not an OSM tag file. It currently owns:

| Block | Owns |
| --- | --- |
| `<network_smoothing>` | Smoothing enabled flag, method, resolution, and smoothing options. |
| `<corridor_overrides>` | Corridor-specific override rows keyed by `corridor_id`. |

CNS sites do not belong in `additional.xml`; they belong in `network/infrastructure.osm`.

## Operation Strategy Is Not an OSM Tag Layer

Operation strategy is not part of the airspace network. It lives in `config/operation_strategy.xml`, which **Configuration > Write Simulation Config** rewrites every time it runs; hand edits to that file are overwritten the next time the dialog is used, so a scenario that needs settings the dialog does not expose must maintain the file outside that workflow.

| Scope | Fields | Owner file |
| --- | --- | --- |
| Corridor | `control_rule`, `min_headway`, `queue_gap`, `reservation_buffer` | `config/operation_strategy.xml` |
| Node | `sequencing_rule`, `node_occupancy_time`, `node_window`, `protected_exit_distance`, `protected_zone_timeout`, `queue_capture_distance` | `config/operation_strategy.xml` |
| Vertiport extra | `control_rule` | `config/operation_strategy.xml` |

Do not write these fields as OSM node or way tags. If one appears in a hand-edited network file, validation reports it as known-but-ignored input.

## Minimal Tagging Rule

Creation writes required tags plus any value the user explicitly sets. Optional defaults are not materialized into OSM just to make the file look complete.

| Object | Written at creation |
| --- | --- |
| Airspace node | `node_id`, `node_type`, `altitude`; a `cont_site` node also receives `vehicle_access=all` and `max_landing_rate_per_hour=10` |
| Corridor way | `corridor_id`, `way_type` |
| Route relation | `route_id`, `type=air_route`, ordered way members |
| CNS site node | `node_id`, `node_type`, the model key (`comm_model` / `nav_model` / `surv_model`, default `radius_decay`), `coverage_radius` |

The Schema panel is the discoverability surface for inherited defaults. If an optional tag is absent, the simulator supplies its built-in or scenario-level value. If the user sets a value, it is written even when it equals the default.

## Retired Network Tags

Do not write these tags in current projects:

```text
airspace
name
object_id
object_type
resource_type
comm_level
nav_level
surv_level
surveillance_level
service_class
priority_level
direction
priority_corridor
corridor_type
pad_counts
```

Current equivalents include `node_id`, `corridor_id`, `route_id`, `node_type`,
`way_type`, `pad_count`, and CNS site tags in `network/infrastructure.osm`.
[Upgrading Older Scenarios]({{ '/configuration/upgrading/' | relative_url }}#airspace-network)
gives the replacement of each retired tag and how the simulator treats it.

## Units and Value Types

SI base units are implicit, so current keys usually do not carry suffixes such as `_m`, `_s`, `_hz`, `_db`, or `_dbm`. Examples:

| Tag | Unit |
| --- | --- |
| `altitude` | m |
| `nominal_speed` | m/s |
| `geofencing_buffer` | m |
| `coverage_radius` | m |
| `transmit_power` | dBm |
| `noise_power` | dBm |
| `remote_id_nominal_rate` | Hz |

The main exception is `arrival_rate_per_hour` in `demand_config.xml`, because it is not an SI base-unit rate.

Booleans are spelled `true` / `false`, not JOSM's `yes` / `no`.

## Source of Truth

The generated schema is `editor/src/loft_edit/resources/schema/airspace_schema.json`. It is produced by `python dev-tools/generate_schema.py` (run from `editor/`) from the simulator vocabulary, together with the JOSM presets and the validator ignore file; `python dev-tools/generate_schema.py --check` fails when they are stale, and `loft-edit doctor` reports it. The JOSM plugin reads the generated schema at runtime, so vocabulary changes should be regenerated rather than hand-edited in Java or presets.
