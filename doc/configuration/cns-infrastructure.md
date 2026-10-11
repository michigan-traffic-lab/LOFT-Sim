---
layout: page
title: CNS Infrastructure File
permalink: /configuration/cns-infrastructure/
---

## Purpose

`network/infrastructure.osm` is the optional CNS infrastructure layer of a
scenario: one OSM node per communication, navigation or surveillance site. A
simulation configuration points at it through `input.infrastructure_file`:

<!-- loft-xml: inside <simulation_config> -->
```xml
<input>
  <network_file value="../network/airspace_network.osm"/>
  <demand_file value="demand_config.xml"/>
  <infrastructure_file value="../network/infrastructure.osm"/>
</input>
```

Sites are placed in LOFT-Edit. Its
[CNS Infrastructure]({{ '/airspace-editor/configuration/cns-infrastructure/' | relative_url }})
page describes the site presets and the parameter groups of each model, and
[CNS Site Tags]({{ '/airspace-editor/reference/tags-and-relations/' | relative_url }}#cns-site-tags)
lists the unit of every key. This page is the file contract the simulator
reads.

## Where CNS Support Lives

A scenario has up to three coordinated input files:

| File | Input key | Carries |
| --- | --- | --- |
| `network/airspace_network.osm` | `input.network_file` | The airspace network. ZERO infrastructure content |
| `network/infrastructure.osm` | `input.infrastructure_file` | The CNS sites: position AND device parameters, together on one node per site |
| `config/additional.xml` | `input.additional_file` | Network smoothing and the non-geographic `corridor_overrides` measurement table |

## File Format

A CNS site is a geographic object, so its position and its parameters live on
the same element of the same file. `infrastructure.osm` is a normal OSM
document — JOSM opens it as another layer next to the airspace network — with
one `<node>` per site carrying `lat`/`lon`, a `node_id` tag, a `node_type` tag
in `comm_site` / `nav_site` / `surv_site` (which
selects the support dimension), and every device parameter as an ordinary node
tag:

<!-- loft-xml: illustrative - OpenStreetMap data; no LOFT schema covers OSM files -->
```xml
<osm version='0.6'>
  <bounds minlat='42.281' minlon='-83.735' maxlat='42.308' maxlon='-83.695'/>
  <node id='-29001' lat='42.29415' lon='-83.7139'>
    <tag k='node_id' v='site_comm_ncrc'/>
    <tag k='node_type' v='comm_site'/>
    <tag k='comm_model' v='ppp_2d_sinr'/>
    <tag k='comm_protocol' v='cellular_c2_simplified'/>
    <tag k='coverage_radius' v='1300'/>
    <tag k='transmit_power' v='33'/>
    <tag k='path_loss_exponent' v='2.8'/>
    <tag k='channel_load' v='0.35'/>
    <tag k='channel_group' v='medical_c2'/>
  </node>
  <node id='-29002' lat='42.2989' lon='-83.7128'>
    <tag k='node_id' v='site_nav_rtk_ncrc'/>
    <tag k='node_type' v='nav_site'/>
    <tag k='nav_model' v='rtk_single_base'/>
    <tag k='coverage_radius' v='1500'/>
    <tag k='rtk_baseline_midpoint' v='1800'/>
    <tag k='rtk_baseline_transition' v='500'/>
    <tag k='rtk_correction_quality' v='0.98'/>
    <tag k='rtk_correction_link_quality' v='0.97'/>
  </node>
  <node id='-29003' lat='42.2896' lon='-83.7208'>
    <tag k='node_id' v='site_surv_medical'/>
    <tag k='node_type' v='surv_site'/>
    <tag k='surv_model' v='remote_id_network_receiver'/>
    <tag k='coverage_radius' v='1300'/>
    <tag k='remote_id_d50' v='1400'/>
    <tag k='remote_id_transition' v='300'/>
    <tag k='remote_id_base_latency' v='1.0'/>
    <tag k='remote_id_latency_std' v='0.6'/>
    <tag k='backend_success_rate' v='0.96'/>
  </node>
</osm>
```

These are the three sites of `example/scenarios/sample_demo/network/infrastructure.osm`.
Site positions are real coordinates: a site far from every corridor of the
network loads without a message but supports nothing.

## Loading Rules

There is no join with any other file. Site positions are projected into the
loaded network's frame, so the two layers share one coordinate system. Ways and
relations in the infrastructure file are ignored (one warning), as are nodes
whose `node_type` is not a CNS site type. Parameter names are the canonical
spellings without a unit suffix (`coverage_radius`, `core_radius`,
`max_update_rate`, `rtk_baseline_midpoint`, `remote_id_d50`,
`source_position_error_std`, `base_latency`, `remote_id_base_latency`, ...).
Unknown tags are ignored.
Vehicle-velocity error stds cannot be set; the models use built-in
defaults.

## How Sites Become Corridor Support

At session start the simulator evaluates every site's device model
(`radius_decay`, `rtk_single_base`, `ppp_2d_sinr` with
`finite_blocklength_direct`/`cellular_c2_simplified`, and
`remote_id_network_receiver`) along each corridor of the loaded network and
derives the resulting support conditions: navigation error stds, communication
latency/loss/update rate, and surveillance parameters including
`coverage_corridor_ids`.

Measured per-corridor values take precedence over what the sites derive: see
[Measured corridor overrides](../additional-config/#measured-corridor-overrides)
for the `<corridor_overrides>` table and
[Precedence](../additional-config/#precedence) for the full order, including
the rule for keys written in the `uncertainty` section.

### Corridor-resolved quality vs. network-aggregate error parameters

Support resolution is split into two channels:

- **Quality channel — corridor-resolved.** Each runtime corridor gets its own
  comm/nav support record, attached to the corridor at session start
  (`corridor.infrastructure_support` with `comm_quality`, `nav_quality`, and
  the per-corridor comm latency/loss/update-rate and nav error-std metrics).
  The environment model uses the corridor's `comm_quality` / `nav_quality` as
  the base quality for vehicles flying that corridor, so a corridor outside a
  device's coverage is NOT boosted by sites elsewhere — it keeps the
  no-coverage baseline (the environment model's base qualities as configured,
  i.e. `base_nav_quality = 1.0` and `base_comm_quality` from the configured
  `uncertainty.comm.packet_loss_prob`, before any derived aggregate).
  Environment modifiers (altitude, traffic density, wind) still degrade the
  corridor baseline at runtime: infrastructure sets the baseline, the
  environment degrades it.
- **Error-std / latency parameter block — network aggregate.** The
  `uncertainty.nav.*` error stds and the `uncertainty.comm.*`
  latency/loss/update-rate settings consumed inside the estimator and the
  communication laws remain ONE network-wide aggregate (averaged across
  covered corridors, exactly as the editor's export used to write them).
  Making these per-corridor is deferred to a later stage.

## The Network File Carries No Infrastructure

The airspace network file carries no infrastructure content. A stray CNS node
left in an old network file is harmless: no airspace way references it, so it
stays inert context like any other unused node. The former
`input.infrastructure_support_file` JSON sidecar input was removed;
configurations that still name it fail strict validation. The older CNS
layouts are described under
[CNS Infrastructure](../upgrading/#cns-infrastructure) in Upgrading Older
Scenarios.
