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
| `input.additional_file` | `""` | Optional canonical network-smoothing configuration |
| `input.infrastructure_support_file` | `""` | Optional CNS infrastructure-sites JSON (Editor sidecar); derives uncertainty support conditions at load time |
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

`input.infrastructure_support_file` names a standalone CNS infrastructure-sites
document (the `infrastructure_support_points.json` sidecar the Airspace Network
Editor writes next to exported configs):

```json
{"sites": [{"coordinates": {"lat": 42.28, "lon": -83.73},
            "tags": {"object_type": "infrastructure",
                     "infrastructure_type": "communication_site",
                     "support_dimension": "comm", "coverage_radius_m": "500"}}]}
```

At session start the simulator evaluates every site's device model
(`radius_decay`, `rtk_single_base`, `ppp_2d_sinr` with
`finite_blocklength_direct`/`cellular_c2_simplified`, and
`remote_id_network_receiver`) along each corridor of the loaded network and
derives the resulting support conditions: navigation error stds, communication
latency/loss/update rate, and surveillance parameters including
`coverage_corridor_ids`.

Precedence: any `uncertainty` key explicitly written in `simulation_config.xml`
always keeps its authored value; derived values only fill keys left unset.
With no file configured, behavior is unchanged. Only the site-only document
format above is accepted; legacy point-sample exports are rejected.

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
