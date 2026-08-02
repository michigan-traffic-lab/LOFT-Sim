---
layout: page
title: Simulation Configuration
permalink: /configuration/simulation-config/
---

## Purpose

`simulation_config.xml` connects a scenario's inputs and defines execution,
vehicle, physical, environment, visualization, and output settings. Operational
model selection does not belong in this file; use the optional independent
`operation_strategy.xml` input.

## Inputs and Runtime

| Variable | Default | Meaning |
| --- | --- | --- |
| `input.network_file` | maintained scenario network | Simulation-ready 3D Digital Airspace Network |
| `input.demand_file` | maintained scenario demand | Demand-arrival and request configuration |
| `input.operation_strategy_file` | `""` | Optional V2 operation-strategy XML |
| `input.background_osm_file` | `""` | Optional map context used by Editor/viewer tooling, not Simulation Core |
| `input.additional_file` | `""` | Optional additional configuration: network smoothing and the measured `corridor_overrides` table |
| `input.infrastructure_file` | `""` | Optional CNS infrastructure `.osm` layer: one node per site, position and device parameters together |
| `runtime.gui` | `true` | Enable a viewer by default (the browser web viewer) |
| `runtime.random_seed` | `2002` | Repeatable stochastic seed |
| `runtime.randomize_seed` | `false` | Seed from system time unless an explicit seed is supplied |
| `time.begin_s` | `0` | Absolute simulation start time |
| `time.step_s` | `0.2` | Integration step duration |
| `time.total_duration_s` | `3600` | Duration when `time.end_s` is empty |
| `time.end_s` | `""` | Optional absolute end time |

Input paths are resolved relative to the selected simulation configuration.
Keep scenario packages self-contained with sibling `config/`, `network/`, and
`outputs/` directories.

An empty `operation_strategy_file` is valid. It selects no strategic model,
Newell corridor/terminal following, FCFS controlled-junction sequencing, and
no network-level contingency model. ACI also requires no declaration here.

## Vehicle and Separation

| Variable | Default | Meaning |
| --- | --- | --- |
| `vehicle.type` | `hybrid` | Active built-in or loaded vehicle profile |
| `vehicle.profile_file` | `""` | Optional XML/JSON profile definitions |
| `vehicle.cruise_speed_mps` | `17.0` | Nominal cruise fallback |
| `vehicle.climb_rate_threshold_mps` | `0.5` | Vertical-speed magnitude for realized climb/descent state |
| `vehicle.flight_mode_hysteresis_mps` | `0.1` | Return threshold offset that prevents phase chatter |
| `vehicle.planned_vertical_slope_threshold` | `0.01` | Local 3D path-slope threshold for planned climb/descent |
| `separation.safe_headway_m` | `90.0` | Global same-corridor safety fallback |
| `separation.stop_distance_m` | `15.0` | Braking look-ahead near controlled junctions |
| `separation.stop_line_offset_m` | `40.0` | Virtual stop-line offset |
| `separation.intersection_control_radius_m` | `40.0` | Controlled-junction execution-zone radius |
| `separation.vertiport_terminal_distance_m` | `50.0` | Minimum derived terminal-zone path extent |
| `separation.vertiport_terminal_time_s` | `5.0` | Minimum derived terminal-zone travel-time extent |
| `separation.vertiport_clearance_altitude_m` | `30.0` | Relative clearance criterion for terminal-zone extent |

The route's authored 3D waypoints define vertical motion. Planned phase uses
local path slope; actual climb/descent uses estimated vertical speed plus
threshold and hysteresis. Simulation Core does not insert endpoint vertical
legs or infer them from a special corridor label.

For every route that begins or ends at a vertiport, the simulator derives
departure/arrival terminal zones from path distance, nominal travel time, and
clearance altitude. Pad capacity, release, arrival sequencing, queues,
reservations, preflight scheduling, and DCB consume the same vertiport
resource/terminal-zone model. `corridor_type=vertiport_interface` is not
required.

See [Vehicle Profile Configuration](../vehicle-profile-config/) for built-in
`quadrotor`, `fixed_wing`, and `hybrid` behavior and custom profiles.

## Physical and Environment Blocks

The simulation configuration also contains these typed parameter groups:

- `estimation.*`: state-estimation rates, gains, and biases;
- `guidance.*`: control rate, path tracking, and nominal speed fallbacks;
- `dynamics.*`: reduced-order 6-DOF propagation and attitude limits;
- `performance.*`: mass, battery, speed/acceleration/rate limits, and power;
- `environment.*`: atmosphere, wind, gust, and CNS-quality models;
- `uncertainty.*`: navigation, control, communication, and surveillance noise;
- `visualization.*`: viewer presentation settings;
- `map_context.*`: background-map/building defaults for supporting tools.

Stable per-element physical values belong in the network. For example,
`nominal_speed`, `capacity`, `vehicle_access`, geometry, and containment are
network properties. Local operational rules such as `min_headway_m`,
`queue_gap_m`, sequencing, and reservation buffers belong in the operation
strategy.

The current simulation schema is strict: unknown sections and keys are errors.
Legacy flat aliases and old `strategic_planning`, `tactical`, or `contingency`
sections in `simulation_config.xml` must be migrated to the appropriate demand
or operation-strategy file.

## Optional Infrastructure Support

A scenario has up to three coordinated input files:

| File | Input key | Carries |
| --- | --- | --- |
| `network/airspace_network.osm` | `input.network_file` | The airspace network. ZERO infrastructure content |
| `network/infrastructure.osm` | `input.infrastructure_file` | The CNS sites: position AND device parameters, together on one node per site |
| `config/additional.xml` | `input.additional_file` | Network smoothing and the non-geographic `corridor_overrides` measurement table |

A CNS site is a geographic object, so its position and its parameters live on
the same element of the same file. `infrastructure.osm` is a normal OSM
document — JOSM opens it as another layer next to the airspace network — with
one `<node>` per site carrying `lat`/`lon`, a `node_id` tag, a `node_type` tag
in `communication_site` / `navigation_site` / `surveillance_site` (which
selects the support dimension), and every device parameter as an ordinary node
tag:

```xml
<osm version='0.6'>
  <bounds minlat='42.357' minlon='-71.1005' maxlat='42.3645' maxlon='-71.087'/>
  <node id='-26271' lat='42.36060207742' lon='-71.09550953816'>
    <tag k='node_id' v='site_26271'/>
    <tag k='node_type' v='communication_site'/>
    <tag k='comm_model' v='ppp_2d_sinr'/>
    <tag k='comm_protocol' v='cellular_c2_simplified'/>
    <tag k='coverage_radius' v='500'/>
    <tag k='transmit_power_dbm' v='30'/>
    <tag k='status_link_bandwidth' v='20000'/>
    <tag k='max_update_rate' v='20'/>
  </node>
  <node id='-26272' lat='42.36037336968' lon='-71.09132001578'>
    <tag k='node_id' v='site_26272'/>
    <tag k='node_type' v='navigation_site'/>
    <tag k='nav_model' v='rtk_single_base'/>
    <tag k='coverage_radius' v='500'/>
    <tag k='rtk_baseline_midpoint' v='16000'/>
    <tag k='rtk_fixed_horizontal_error' v='0.05'/>
    <tag k='standalone_horizontal_error' v='2.0'/>
  </node>
  <node id='-26273' lat='42.35867437184' lon='-71.09447044818'>
    <tag k='node_id' v='site_26273'/>
    <tag k='node_type' v='surveillance_site'/>
    <tag k='surveillance_model' v='remote_id_network_receiver'/>
    <tag k='coverage_radius' v='500'/>
    <tag k='remote_id_d50' v='1000'/>
    <tag k='remote_id_nominal_rate' v='2.36'/>
    <tag k='source_position_error_std' v='5.0'/>
  </node>
</osm>
```

There is no join with any other file. Site positions are projected into the
loaded network's frame, so the two layers share one coordinate system. Ways and
relations in the infrastructure file are ignored (one warning), as are nodes
whose `node_type` is not a CNS site type. Parameter names are the canonical
suffix-stripped spellings shown above (`coverage_radius`, `core_radius`,
`max_update_rate`, `rtk_baseline_midpoint`, `remote_id_d50`,
`source_position_error_std`, ...); time-valued keys keep their `_s` suffix
(`base_latency_s`, `remote_id_base_latency_s`). Unknown tags are ignored.
Vehicle-velocity error stds are not authorable; the models use built-in
defaults.

At session start the simulator evaluates every site's device model
(`radius_decay`, `rtk_single_base`, `ppp_2d_sinr` with
`finite_blocklength_direct`/`cellular_c2_simplified`, and
`remote_id_network_receiver`) along each corridor of the loaded network and
derives the resulting support conditions: navigation error stds, communication
latency/loss/update rate, and surveillance parameters including
`coverage_corridor_ids`.

The airspace network file carries no infrastructure content. A stray CNS node
left in an old network file is harmless: no airspace way references it, so it
stays inert context like any other unused node. The former
`input.infrastructure_support_file` JSON sidecar input was removed;
configurations that still name it fail strict validation.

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
  `uncertainty.communication.packet_loss_prob`, before any derived aggregate).
  Environment modifiers (altitude, traffic density, wind) still degrade the
  corridor baseline at runtime: infrastructure sets the baseline, the
  environment degrades it.
- **Error-std / latency parameter block — network aggregate.** The
  `uncertainty.navigation.*` error stds and the `uncertainty.communication.*`
  latency/loss/update-rate settings consumed inside the estimator and the
  communication laws remain ONE network-wide aggregate (averaged across
  covered corridors, exactly as the editor's export used to write them).
  Making these per-corridor is deferred to a later stage.

### Measured corridor overrides

Measured per-corridor support is a table keyed by `corridor_id`, not a
geographic object, so it stays in the additional configuration rather than
moving to the infrastructure layer. It may be authored alongside (or instead
of) an infrastructure file:

```xml
<corridor_overrides>
  <corridor corridor_id="c3" comm_quality="0.9" comm_latency_mean_s="0.08"
            comm_packet_loss_prob="0.02"
            nav_quality="0.85" nav_position_error_std_m="1.2"/>
</corridor_overrides>
```

All keys are optional per corridor (recognized keys: `comm_quality`,
`comm_latency_mean_s`, `comm_latency_std_s`, `comm_packet_loss_prob`,
`comm_update_rate_hz`, `nav_quality`, `nav_position_error_std_m`,
`nav_velocity_error_std_mps`, `nav_altitude_error_std_m`). Values are authored
measurements: they take highest precedence for that corridor and are never
degraded by other sites' derivation (environment modifiers still apply at
runtime — measurements are a baseline). A scenario with only
`corridor_overrides` and no infrastructure file is valid (pure measured mode).
Unknown corridor ids produce one warning and are skipped; unknown metric keys
produce one warning and are ignored.

Overrides key on **runtime** corridor ids. If the loader auto-split a way at
interior boundary nodes, the authored id names segment 1 only; the simulator
prints an informative note listing the `__sN` sibling segment ids so you can
add entries for them if the whole way was measured.

### Precedence

Per corridor and key (quality channel): measured `corridor_overrides` value >
derived-from-sites value > global/base config (no-coverage fallback). For the
network-aggregate `uncertainty` section: any key explicitly written in
`simulation_config.xml` always keeps its authored value; derived values only
fill keys left unset. With no infrastructure file and no `corridor_overrides`
configured, nothing is derived and behavior is bit-identical to a run without
infrastructure support.

## Optional Smoothing

When `input.additional_file` enables `network_smoothing`, the canonical method
names are `catmull_rom`, `bspline`, `nurbs`, and `chaikin`. Historical aliases
such as `B_Spline` or `B-Spline` are rejected.

With `smooth_z=false`, smoothing changes XY and restores altitude by original
3D arc length. With `smooth_z=true`, it smooths XYZ. NURBS may use waypoint
`smoothing_weight` and `smoothing_anchor` metadata.

## Optional Outputs

Outputs are disabled when their path is empty.

| Variable | Meaning |
| --- | --- |
| `output.summary.path` / `interval_s` | Simulation-wide aggregate rows |
| `output.fcd.path` / `interval_s` | Per-vehicle state rows |
| `output.tripinfo.path` | Completed-mission summaries |
| `output.preflight_schedule.path` | Strategic 4D schedule metadata |
| `output.corridor_output.path` / `interval_s` | Per-corridor state rows |
| `output.element_output.path` / `interval_s` | Monitored network-operation element state |
| `output.safety_metrics.path` | Separation and queueing diagnostics |
| `output.safety_metrics.separation_threshold_m` | Optional metric threshold; otherwise `safe_headway_m` |

## Example

```xml
<simulation_config>
  <input>
    <network_file>../network/airspace_network_enriched.osm</network_file>
    <demand_file>demand_config.xml</demand_file>
    <operation_strategy_file>operation_strategy.xml</operation_strategy_file>
    <background_osm_file>../network/ann_arbor_north_campus.osm</background_osm_file>
    <additional_file></additional_file>
  </input>
  <runtime>
    <gui>false</gui>
    <random_seed>2002</random_seed>
    <randomize_seed>false</randomize_seed>
  </runtime>
  <time>
    <begin_s>0</begin_s>
    <step_s>0.2</step_s>
    <total_duration_s>3600</total_duration_s>
  </time>
  <vehicle>
    <type>hybrid</type>
    <climb_rate_threshold_mps>0.5</climb_rate_threshold_mps>
    <flight_mode_hysteresis_mps>0.1</flight_mode_hysteresis_mps>
    <planned_vertical_slope_threshold>0.01</planned_vertical_slope_threshold>
  </vehicle>
  <output>
    <summary>
      <path>../outputs/summary.xml</path>
      <interval_s>60</interval_s>
    </summary>
  </output>
</simulation_config>
```

## Validate and Inspect

```bash
loft-sim validate -c example/scenarios/default/config/simulation_config.xml
loft-sim dump-effective-config -c example/scenarios/default/config/simulation_config.xml
```

`dump-effective-config` expands the simulation configuration. During full run
construction the optional operation strategy is resolved and bound to the
loaded network. An attached controller can inspect the complete runtime result
with `aci.simulation.getResolvedConfiguration()`.

Continue with [Operation Strategy Configuration](../operation-strategy/) and
[Demand Configuration](../demand-config/).
