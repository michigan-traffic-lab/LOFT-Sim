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

## Add a Site

Use **Presets > LOFT-Edit Objects > Infrastructure** to add a site node to the infrastructure
layer. The dialog lists every parameter of the selected model, each labelled
with the value the simulator will use if you leave it blank. Alternatively,
place an isolated node on the infrastructure layer, right-click the map, and
choose **Create from LOFT Preset > Communication Site**, **Navigation Site**,
or **Surveillance Site**; this opens the same preset form.

Only what you set is written. Creation stamps `node_type`, the generated `node_id`, the model key and `coverage_radius`; a device field you leave blank writes nothing and the simulator applies the value shown as `[unset = X]`. A value you do enter is written even when it equals that default. Open **Windows > Object Schema** to see the complete parameter set of a selected site, inherited values included, and to change any of them later. Changing the model tag prunes the parameters of the model that is no longer in force, because the simulator would not read them.

`coverage_radius` is the one device parameter that is required rather than optional. The simulator reads it with a built-in default of 0, and 0 means opposite things per model: under `radius_decay` the site has zero quality at every distance, and under the other models it has no range limit at all. Neither is a safe omission, so it is always written and the validator reports its absence as an error.

Airspace objects on `airspace_network.osm` follow exactly the same rule. See [Tags and Relations]({{ '/airspace-editor/reference/tags-and-relations/' | relative_url }}).

## Storage Model

Each site is one `<node>` of `network/infrastructure.osm`: its position, its
`node_id` and `node_type`, and every device parameter you set, as ordinary node
tags. Nothing about a site is stored in `airspace_network.osm` or
`additional.xml`. JOSM opens the infrastructure file as a layer next to the
airspace network, so a site's values are editable in the standard
Tags/Memberships panel, and the `Object Schema` panel also shows the
parameters that are not in the file. The scenario's `simulation_config.xml`
names the file in `input.infrastructure_file`.

[CNS Infrastructure File]({{ '/configuration/cns-infrastructure/' | relative_url }})
shows the three sites of the `sample_demo` scenario as they are stored, and the
rules the simulator follows when it reads the file.

## From Site to Simulation Effect

1. **Place a site in LOFT-Edit** with one of the three site presets:
   Communication Site (`node_type=comm_site`), Navigation Site
   (`node_type=nav_site`) or Surveillance Site (`node_type=surv_site`).
2. **The site is stored on `network/infrastructure.osm`** (one JOSM layer):
   one node per site with lat/lon, `node_id`, and `node_type`, plus every
   device parameter as an ordinary node tag.
3. **LOFT-Sim reads the layer at session start** through
   `input.infrastructure_file`, directly and with no join against any other
   file, and derives the support conditions (`loft.environment.infrastructure`).
4. **The site's model evaluates it**, which produces the simulation effect:

| Site | Main question | Model | Simulation effect |
| --- | --- | --- | --- |
| Communication (`comm_site`) | Are messages transmitted well? | PPP 2D SINR + simplified cellular C2 | Message delay, message loss, state update frequency |
| Navigation (`nav_site`) | Is ownship positioning accurate? | Single-base RTK-like correction | Ownship position, velocity, and altitude uncertainty |
| Surveillance (`surv_site`) | Can other UAV tracks be observed? | Remote ID receiver + UTM forwarding | Traffic track availability, track delay, track uncertainty |

```text
LOFT-Edit site (node on network/infrastructure.osm, canonical SI-implicit keys)
  -> simulation_config.xml input.infrastructure_file
  -> LOFT-Sim derives support at session start (per-corridor quality +
     network-aggregate uncertainty)
  -> LOFT-Sim uncertainty effects
```

## Site Types

| `node_type` | Meaning |
| --- | --- |
| `comm_site` | Communication support site. |
| `nav_site` | Navigation correction/support site. |
| `surv_site` | Surveillance or tracking support site. |

## Units

SI base units are implicit, so parameter keys generally omit unit suffixes:
distances are metres, times seconds, rates hertz, powers dBm, and bandwidths
hertz. A key spells out its unit only when the value is not the base unit. The
unit of every key is listed under
[CNS Site Tags]({{ '/airspace-editor/reference/tags-and-relations/' | relative_url }}#cns-site-tags).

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

A site's model describes local service quality at a point. The simulator
evaluates every site along each corridor and turns the result into
per-corridor quality and network-wide error parameters; see
[How Sites Become Corridor Support]({{ '/configuration/cns-infrastructure/' | relative_url }}#how-sites-become-corridor-support).
Measured per-corridor values are not geographic, so they are not sites: they
are `<corridor_overrides>` rows in `additional.xml`.

## Older Projects

The former two-file layout (minimal site nodes in the network plus
`<communication_sites>` / `<navigation_sites>` / `<surveillance_sites>`
sections in `additional.xml`) is retired, as are the point-level
`infrastructure_support_points.json` sidecar and
`input.infrastructure_support_file`. Strict simulator config validation
rejects `input.infrastructure_support_file`; the simulator does not read the
old site sections or the sidecar, so a project in that layout runs without its
sites. LOFT-Edit does not convert a project written in that layout:
re-create its sites in `network/infrastructure.osm` with
**Presets > LOFT-Edit Objects > Infrastructure** and remove the retired site
sections and keys.
[Upgrading Older Scenarios]({{ '/configuration/upgrading/' | relative_url }}#cns-infrastructure)
lists the retired CNS keys.
