---
layout: default
title: CNS Infrastructure
permalink: /airspace-editor/configuration/cns-infrastructure/
---

# CNS Infrastructure

CNS infrastructure is stored as ordinary OSM nodes in
`network/infrastructure.osm`. Each site has a position, a `node_id`, a
`node_type`, and the model-specific parameters needed by communication,
navigation, or surveillance support.

For the file-to-simulator data path, see the
[CNS Infrastructure Structure]({{ '/airspace-editor/cns-infrastructure-structure/' | relative_url }}).

## Storage Model

A site lives on one `<node>`:

```xml
<node id="-29001" lat="42.29415" lon="-83.7139">
  <tag k="node_id" v="site_comm_ncrc" />
  <tag k="node_type" v="comm_site" />
  <tag k="comm_model" v="ppp_2d_sinr" />
  <tag k="comm_protocol" v="cellular_c2_simplified" />
  <tag k="coverage_radius" v="1300" />
  <tag k="transmit_power" v="33" />
  <tag k="path_loss_exponent" v="2.8" />
  <tag k="channel_load" v="0.35" />
  <tag k="channel_group" v="medical_c2" />
</node>
```

This is the communication site of the sample project,
`examples/sample_demo/network/infrastructure.osm`.

JOSM opens the infrastructure file next to the airspace network, so the device
values are visible and editable in the standard Tags/Memberships panel, and the
`Object Schema` panel shows the parameters that are not in the file too. The
scenario points at it through `input.infrastructure_file` in
`simulation_config.xml`, and the simulator can read it directly.

The node above carries only what someone chose. A site is created with
`node_type`, its `node_id`, its model key and `coverage_radius`; every other
device parameter is absent until it is set, and the simulator applies its own
value at load time.

`airspace_network.osm` carries no infrastructure content. `additional.xml` does
not contain site sections; everything about a site is on the site's own node.

## Site Types

| `node_type` | Meaning |
| --- | --- |
| `comm_site` | Communication support site. |
| `nav_site` | Navigation correction/support site. |
| `surv_site` | Surveillance or tracking support site. |

## Units

SI base units are implicit, so parameter keys generally omit unit suffixes:
distances are metres, times seconds, rates hertz, powers dBm, and bandwidths
hertz. A key spells out its unit only when the value is not the base unit.

## Communication Site

`comm_model` selects the communication model. Current model families include
`radius_decay` and `ppp_2d_sinr`. Under `ppp_2d_sinr`, `comm_protocol` selects a
protocol model such as `finite_blocklength_direct` or
`cellular_c2_simplified`.

| Parameter group | Examples | Meaning |
| --- | --- | --- |
| Coverage geometry | `coverage_radius`, `core_radius`, `min_link_distance`, `max_interference_range` | Where the site has useful communication influence. |
| Propagation | `transmit_power`, `path_loss_exponent`, `path_loss_constant`, `noise_power` | Converts distance and site settings into received power and SINR. |
| SINR quality map | `sinr_quality_min`, `sinr_quality_max` | Maps signal quality into normalized communication quality. |
| Link budget | `packet_size`, `blocklength`, `status_link_bandwidth`, `target_packet_error_rate` | Parameters used by finite-blocklength and C2 link approximations. |
| Update limits | `min_update_rate`, `max_update_rate`, `desired_update_rate` | Bounds or targets for status-message update frequency. |
| Latency | `base_latency`, `retransmission_delay`, `scheduler_interval` | Delay components used by protocol approximations. |
| Interference | `channel_group`, `channel_load`, `max_retransmissions` | Same-channel grouping and simplified contention/retry behavior. |

Communication output can affect packet loss probability, effective update rate,
and latency through separate functions. The model does not apply one identical
quality multiplier to all three metrics.

## Navigation Site

`nav_model` selects the navigation-support model. Current model families include
`radius_decay` and `rtk_single_base`.

| Parameter group | Examples | Meaning |
| --- | --- | --- |
| Coverage geometry | `coverage_radius`, `core_radius` | Where the correction site is considered available. |
| RTK baseline decay | `rtk_baseline_midpoint`, `rtk_baseline_transition` | Shapes how correction quality changes with distance to the base. |
| Correction quality | `rtk_correction_quality`, `rtk_correction_link_quality` | Scales how much the RTK-like correction can improve positioning. |
| Error bounds | `rtk_fixed_horizontal_error`, `standalone_horizontal_error`, vertical-error counterparts | Bounds the best corrected error and the fallback standalone error. |

Navigation output mainly affects position, velocity, and altitude uncertainty.

## Surveillance Site

`surv_model` selects the surveillance model. Current model families include
`radius_decay` and `remote_id_network_receiver`.

| Parameter group | Examples | Meaning |
| --- | --- | --- |
| Reception decay | `remote_id_d50`, `remote_id_transition` | Shapes how reception quality changes with distance. |
| Availability | `receiver_availability`, `backend_success_rate` | Probability that received broadcasts become usable tracking data. |
| Update rate | `remote_id_nominal_rate`, `remote_id_min_update_rate` | Bounds the effective tracking update frequency. |
| Latency | `remote_id_base_latency`, `remote_id_extra_gap_latency`, `remote_id_latency_std` | Delay components for ground receiver and backend forwarding. |

Surveillance output mainly affects detection probability, tracking update rate,
tracking latency, and tracking-position quality.

## Point and Corridor Use

Detailed point evaluation varies by UAV position and distance to sites.
Corridor-level support is an aggregation used by LOFT-Sim interfaces that
consume corridor properties. Keep these concepts separate: a point model
describes local service quality; a corridor value is a summary for simulation
integration.

Measured per-corridor support is not geographic, so it stays in `additional.xml`
as `<corridor_overrides><corridor corridor_id="..." ... /></corridor_overrides>`
rows.

## Editing

Use **Presets > LOFT-Edit Objects > Infrastructure** to add a site node to the infrastructure
layer. The dialog lists every parameter of the selected model, each labelled
with the value the simulator will use if you leave it blank. Alternatively,
place an isolated node on the infrastructure layer, right-click the map, and
choose **Create from LOFT Preset > Communication Site**, **Navigation Site**,
or **Surveillance Site**; this opens the same preset form.

Only what you set is written. Creation stamps `node_type`, the generated `node_id`, the model key and `coverage_radius`; a device field you leave blank writes nothing and the simulator applies the value shown as `[unset = X]`. A value you do enter is written even when it equals that default. Open **Windows > Object Schema** to see the complete parameter set of a selected site, inherited values included, and to change any of them later. Changing the model tag prunes the parameters of the model that is no longer in force, because the simulator would not read them.

`coverage_radius` is the one device parameter that is required rather than optional. The simulator reads it with a built-in default of 0, and 0 means opposite things per model: under `radius_decay` the site has zero quality at every distance, and under the other models it has no range limit at all. Neither is a safe omission, so it is always written and the validator reports its absence as an error.

Airspace objects on `airspace_network.osm` follow exactly the same rule. See [Tags and Relations]({{ '/airspace-editor/reference/tags-and-relations/' | relative_url }}).
