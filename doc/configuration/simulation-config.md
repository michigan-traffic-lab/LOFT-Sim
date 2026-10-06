---
layout: page
title: Simulation Configuration
permalink: /configuration/simulation-config/
---

## Purpose

`simulation_config.xml` connects a scenario's inputs and defines execution,
vehicle, physical, environment, visualization, and output settings. Operational
model selection does not belong in this file; use the optional independent
`operation_strategy.xml` input. Vehicle parameters do not belong here either:
mass, battery, speed and acceleration limits, power and attitude limits are
fields of a vehicle type, set with a `<vType>` row in `demand_config.xml` (see
[Vehicle parameters are set per vehicle type](#vehicle-parameters-are-set-per-vehicle-type)).

## Document Shape and Units

This file is LOFT-Sim's `.sumocfg`, and it follows SUMO's configuration form: a
section **groups**, and every setting is **its own element on its own line**
carrying a `value` attribute.

```xml
<time>
  <begin value="0"/>
  <step value="0.2"/>
  <total_duration value="3600"/>
</time>
```

That is exactly how a `.sumocfg` writes `<net-file value="net.net.xml"/>` under
`<input>`, and it is a **deliberate, scoped exception** to the rule that governs
every other document in the tree, where one record is one element and its values
are that element's own attributes
(`<network_smoothing enabled="true" method="catmull_rom"/>`). The exception is
scoped to this file because these are the few, top-level, frequently hand-edited
settings that connect a scenario: one setting per line diffs cleanly, a comment
attaches to the setting it explains, and anyone who has edited a `.sumocfg`
already knows the shape. `additional.xml`, `demand_config.xml` and
`operation_strategy.xml` keep the attribute-row form, and
`tools/check_conventions.py` RULE-10 fails in **both** directions: an
unconverted section here, or an option-style leaf leaking into one of those.

`<output>` is the recorded exception inside the exception — see
[Optional Outputs](#optional-outputs).

Rejections name the replacement rather than only the rule. A section still
written in the attribute-row form is rejected with the option spelling of every
value it carried, a bare `<step/>` is rejected for having no `value`, and a value
written as element text is rejected too.

**Keys carry no unit suffix.** SI base units are implicit - seconds, metres,
metres per second, metres per second squared, kilograms, hertz, watts, joules,
and degrees for angles. A key spells out its unit only when the value is *not*
in the base unit, and then it spells it in full (`arrival_rate_per_hour`). The
unit of every key is documented in the tables below.

## Inputs and Runtime

| Variable | Unit | Default | Meaning |
| --- | --- | --- | --- |
| `input.network_file` | path | maintained scenario network | Simulation-ready 3D Digital Airspace Network |
| `input.demand_file` | path | maintained scenario demand | Demand-arrival and request configuration |
| `input.operation_strategy_file` | path | `""` | Optional V2 operation-strategy XML |
| `input.background_osm_file` | path | `""` | Optional map context for LOFT-Edit and the viewer; the simulation never reads it |
| `input.additional_file` | path | `""` | Optional additional configuration: network smoothing and the measured `corridor_overrides` table (vehicle types belong in `demand_config.xml` `<vTypes>`; a `<vehicle_types>` section here is rejected). Accepts a **comma-separated list**, read left to right, like SUMO's `additional-files` |
| `input.infrastructure_file` | path | `""` | Optional CNS infrastructure `.osm` layer: one node per site, position and device parameters together |
| `runtime.gui` | boolean | `true` | Enable a viewer by default (the browser web viewer) |
| `runtime.random_seed` | integer | `2002` | Repeatable stochastic seed |
| `runtime.randomize_seed` | boolean | `false` | `true` ignores `runtime.random_seed` and seeds from the wall clock, unless a seed is passed to the session or ACI API (`random_seed=`). `loft-sim run` has no seed option |
| `time.begin` | s | `0` | Absolute simulation start time |
| `time.step` | s | `0.2` | Integration step duration |
| `time.total_duration` | s | `3600` | Duration when `time.end` is omitted |
| `time.end` | s | *(omitted)* | Optional absolute end time. When both are set, `time.end` wins and `time.total_duration` is ignored |

Omit `time.end` entirely when `time.total_duration` should govern; an empty
placeholder element is not a canonical form.

Input paths are resolved relative to the selected simulation configuration.
Keep scenario packages self-contained with sibling `config/`, `network/`, and
`outputs/` directories.

### `input.additional_file` takes a list

`additional_file` accepts one filename or a **comma-separated list** of them,
matching SUMO's `--additional-files` (whose documentation is explicit that "the
files must be divided using ','"). Whitespace around the separator is trimmed, so
a list can be written for readability:

```xml
<additional_file value="smoothing.xml, corridor_overrides.xml"/>
```

**Merge order** is document order: the files are read left to right, exactly as
SUMO reads the option.

**Collision rule:** a collision is an **error naming both files**, never
last-one-wins.

- A **singleton** section (`<network_smoothing>`) declared in two files is
  rejected. Last-wins would silently discard a whole block you wrote, and a
  field-by-field merge is not available either: an unset field in an additional
  document means "take the default", not "keep the other file's value", so
  merging field-wise would invent a configuration neither file describes.
- A **row container** (`<corridor_overrides>`) is **unioned** —
  splitting rows across files is the entire reason to accept several. But two
  files with a row for the same `corridor_id` are rejected, because the premise
  of splitting the list is that the parts describe different objects.
  Repeating a row inside ONE file is still allowed: that is a deliberate
  sequence in one document, not two files disagreeing. The later row replaces
  the earlier one entirely; their fields are not merged.

Every failure names the offending file, including a parse error and a missing
file, because with several files in play an error that does not name one is
nearly useless. `example/tutorials/cases/config_vehicle_type_override.xml` is the shipped
demonstration: smoothing in `additional_smoothing.xml`, per-corridor CNS
support in `additional_corridor_overrides.xml`, both listed and both applied.

An empty `operation_strategy_file` is valid. It selects no strategic model,
Newell corridor/terminal following, FCFS controlled-junction sequencing, and
no network-level contingency model. ACI also requires no declaration here.

## Vehicle and Separation

| Variable | Unit | Default | Meaning |
| --- | --- | --- | --- |
| `vehicle.vehicle_type` | name | `hybrid` | Active built-in or user-defined vehicle type. It does not change demand-file flows: a `<flow>` row that sets no `vehicle_type` flies `hybrid` |
| `vehicle.cruise_speed` | m/s | `17.0` | The ONE nominal-speed fallback for a corridor without `nominal_speed`. It also sets each vehicle type's maximum airspeed, `max_speed_factor` x `cruise_speed`, unless the type's `<vType>` row sets `max_airspeed` (no built-in type does; see [Vehicle types](../demand-config/#vehicle-types)) |
| `vehicle.climb_rate_threshold` | m/s | `0.5` | Vertical-speed magnitude for realized climb/descent state |
| `vehicle.flight_mode_hysteresis` | m/s | `0.1` | Return threshold offset that prevents phase chatter |
| `vehicle.planned_vertical_slope_threshold` | ratio | `0.01` | Local 3D path-slope threshold for planned climb/descent |
| `separation.safe_headway` | m | `90.0` | Global same-corridor safety fallback |
| `separation.stop_distance` | m | `15.0` | Braking look-ahead near controlled junctions |
| `separation.stop_line_offset` | m | `40.0` | Virtual stop-line offset |
| `separation.queue_capture_distance` | m | `5.0` | Distance at which a vehicle joins a junction queue |
| `separation.protected_exit_distance` | m | `25.0` | Protected-exit distance past a controlled junction |
| `separation.protected_zone_timeout` | s | `20.0` | Protected-zone reservation timeout |
| `separation.node_occupancy_time` | s | `2.0` | Time a vehicle occupies a controlled node |
| `separation.queue_gap` | m | `90.0` | Standing gap between queued vehicles |
| `separation.geofencing_buffer` | m | `40.0` | Corridor-centerline containment radius fallback |
| `separation.intersection_control_radius` | m | `40.0` | Controlled-junction execution-zone radius |
| `separation.vertiport_terminal_distance` | m | `50.0` | Minimum derived terminal-zone path extent |
| `separation.vertiport_terminal_time` | s | `5.0` | Minimum derived terminal-zone travel-time extent |
| `separation.vertiport_clearance_altitude` | m | `30.0` | Relative clearance criterion for terminal-zone extent |

`separation.intersection_control_radius` should equal
`separation.stop_line_offset` so the execution-zone boundary coincides with the
FCFS stop line.

The route's 3D waypoints define vertical motion. Planned phase uses
local path slope; actual climb/descent uses estimated vertical speed plus
threshold and hysteresis. The simulator does not insert endpoint vertical
legs or infer them from a special corridor label.

**Altitude datum.** Every altitude in the simulator — the network's node
`altitude` tag, `separation.vertiport_clearance_altitude`, and the `z` of every
reported state — is a height above the ground directly below the point, i.e.
above ground level (AGL). See
[Tag Units](../../airspace-network/#tag-units) for why, and
`loft.core.osm_schema.ALTITUDE_DECLARATION` for the declaration the unit and
the datum are recorded in together. There is no terrain model, so ground is a
flat plane at 0 and AGL currently coincides with MSL; the convention is stated
in advance so that adding terrain does not silently decide it.

For every route that begins or ends at a vertiport, the simulator derives
departure/arrival terminal zones from path distance, nominal travel time, and
clearance altitude. Pad capacity, release, arrival sequencing, queues,
reservations, preflight scheduling, and DCB consume the same vertiport
resource/terminal-zone model. No special way tag is required for it; an
explicit terminal leg is tagged `way_type=vertiport_terminal`.

See [Vehicle types](../demand-config/#vehicle-types) for the built-in
`quadrotor`, `fixed_wing`, and `hybrid` profiles and user-defined types; every
vehicle parameter is set there, per type.

## Physical and Environment Blocks

The simulation configuration also contains these typed parameter groups. Every
key follows the unit convention above; the unit column names the unit each key
of the group uses.

| Group | Units | Contents |
| --- | --- | --- |
| `estimation.*` | Hz (`update_rate`); m (`position_bias_std`, `altitude_bias_std`); s (`*_filter_time_constant`) | State-estimation rate, filter time constants, and biases. The filter blends over the elapsed interval as `alpha = 1 - exp(-dt / tau)`, so its response is a property of the filter and not of `update_rate`. The retired per-sample `*_filter_gain` keys are rejected with a conversion hint |
| `guidance.*` | Hz (`control_update_rate`); s (`heading_time_constant`, `newell_time_shift`); 1/s (`lateral_error_gain`, `vertical_error_gain`: commanded correction speed per metre of tracking error) | Control rate and path tracking |
| `dynamics.*` | Hz (`update_rate`); m/s^2 (`gravity`) | Scenario-global integration settings, for every vehicle type. `update_rate` (default `20.0`) is the rate at which each vehicle's 6-DOF state is integrated. `gravity` (default `9.80665`) cancels out of the translational force balance, so it shapes only the reported attitude (roll, pitch and their rates) |
| `performance.*` | m/s (`max_climb_rate`, `max_descent_rate`); deg/s (`max_turn_rate`) | Scenario-global rates, not a vehicle's envelope. `max_climb_rate` and `max_descent_rate` (defaults `4.0` and `3.0`) give the vertical rate, the smaller of the two, of the strategic vertiport pad-hold estimate that the 4D pre-flight scheduler and the DCB pad capacity use. `max_turn_rate` (default `20.0`) is read only by the load-time warning about a smoothed curve tighter than a vehicle can fly. A vehicle's own climb, descent and turn limits are its type's `<vType>` fields of the same names |
| `environment.*` | m/s (`mean_wind_x`, `mean_wind_y`, `vertical_wind_amplitude`); kg/m^3 (`base_density`); degC (`base_temperature`); m (`density_scale_height`, `vicinity_radius`); degC/m (`temperature_lapse`); Hz (`gust_frequency`); 1/m (`gust_spatial_frequency_xy`, `vertical_wind_spatial_frequency_xy`, `nav_quality_altitude_slope`); per veh/km (`nav_quality_density_penalty`, `comm_quality_density_penalty`); s/m (`comm_quality_wind_penalty`: quality lost per m/s of vertical wind); ratio (`gust_amplitude_ratio`, `min_nav_quality`, `min_comm_quality`) | Atmosphere, wind, gust, and CNS-quality models |
| `uncertainty.*` | m (`position_error_std`, `altitude_error_std`); m/s (`velocity_error_std`, `speed_noise_std`, `vertical_speed_noise_std`); s (`latency_mean`, `latency_std`); Hz (`update_rate`); probability (`packet_loss_prob`, `detection_probability`); boolean (`surv.enabled`, default `false`); comma-separated corridor ids (`surv.coverage_corridor_ids`, default empty) | Noise sub-blocks `uncertainty.nav`, `uncertainty.control`, `uncertainty.comm`, and `uncertainty.surv`. `surv.enabled` switches the surveillance channel on, and `surv.coverage_corridor_ids` limits it to the listed corridors (empty means every corridor). A surveillance site in the infrastructure layer fills both when they are not set |
| `visualization.*` | name (`color_mode`) | Vehicle colors in the legacy VisPy viewer (`--visualization vispy`): `color_mode` is `flight_state` (default, color by flight phase) or `layer` (color by altitude layer). Any other value is rejected when the configuration loads. The browser viewer does not read it |
| `map_context.*` | m (`building_safe_buffer`, `building_path_buffer`, `default_building_height`); text (`place_name`) | Background-map/building defaults for supporting tools |

`loft-sim dump-effective-config` prints the default of every key in these
groups.

Stable per-element physical values belong in the network. For example,
`nominal_speed`, `capacity`, `vehicle_access`, geometry, and containment are
network properties. Local operational rules such as `min_headway`,
`queue_gap`, sequencing, and reservation buffers belong in the operation
strategy.

The current simulation schema is strict: unknown sections and keys are errors.
Legacy flat aliases and old `strategic_planning`, `tactical`, or `contingency`
sections in `simulation_config.xml` must be migrated to the appropriate demand
or operation-strategy file.

### Vehicle parameters are set per vehicle type

This file carries no per-vehicle parameter. Mass, battery capacity, speed and
acceleration limits, response time constants, power coefficients, inertia,
drag and attitude limits are fields of a vehicle type's profile, and the one
place to set them is a `<vType>` row in `demand_config.xml`; see
[Vehicle types](../demand-config/#vehicle-types). A row that names a built-in
type lists only the fields that change:

```xml
<vTypes>
  <vType vehicle_type="hybrid" max_accel="3"/>
</vTypes>
```

The 28 per-vehicle `performance.*` and `dynamics.*` keys this file used to
accept are retired. They never took effect: every vehicle type's profile defines
each of them and the models read the profile, so a value set here was loaded and
then ignored. A configuration that still sets one fails to load, and
`loft-sim validate` fails, with a message that names the key and shows the
`<vType>` row that replaces it. `performance.min_ground_speed` becomes the
`<vType>` attribute `min_airspeed`; every other key keeps its name.

| Section | Retired keys |
| --- | --- |
| `performance` | `mass`, `payload`, `battery_capacity`, `max_speed_factor`, `min_ground_speed`, `max_accel`, `max_decel`, `max_vertical_accel`, `speed_response_time_constant`, `vertical_speed_response_time_constant`, `hover_power`, `quadratic_speed_power_coeff`, `cubic_speed_power_coeff`, `climb_power_coeff`, `turn_power_coeff` |
| `dynamics` | `inertia_xx`, `inertia_yy`, `inertia_zz`, `reference_area`, `drag_coefficient_x`, `drag_coefficient_y`, `drag_coefficient_z`, `max_control_accel`, `attitude_time_constant`, `attitude_damping_ratio`, `max_roll`, `max_pitch`, `max_body_rate` |

## The Removed `legacy` Block

`<legacy>` used to hold nine boolean *reproduction pins*. Each restored a
measured defect so that the published case study kept reproducing the numbers it
was printed with, while the defect stayed corrected everywhere else.

**They are gone.** This simulator has only the corrected behaviour, so there is
nothing left for a pin to select, and a configuration carrying a `<legacy>`
element is rejected with a message naming the branch that still has them:

```
Retired simulation configuration key(s): legacy. Use the canonical nested
configuration schema. The <legacy> reproduction pins are removed: this
simulator has only the corrected behaviour, so no configuration can select the
old one. To reproduce the numbers published in the paper, check out the branch
'archive/paper-reproduction', which is frozen with the pins in place.
```

What each pin restored, and where the corrected behaviour now lives:

| Removed key | Restored | Corrected in |
| --- | --- | --- |
| `forward_only_corridor_tangent` | Corridor tangent from a forward-only 1 m lookahead, which has zero extent at the corridor end and falls back to a due-East direction | `loft/core/corridor_frame.py` |
| `stale_corridor_frame_estimate` | A held state estimate that keeps the previous corridor's along-track frame until the estimator's next refresh | `loft/core/agent.py` |
| `tactic_dt_is_dynamics_substep` | The tactic layer receiving the dynamics sub-step as its `dt` while the command it returns is held for the whole control period | `loft/core/agent.py` |
| `half_window_curvature` | Planned curvature computed as `angle / (2 * window)`, half the true value, so corridors plan at twice the turn-feasible speed | `loft/mission/speed_profile.py` |
| `fixed_node_turn_radius` | One global 15 m node turn radius for every vehicle type instead of the profile's own `v / omega` | `loft/mission/speed_profile.py` |
| `binary_node_turn_cap` | The node turn cap as a binary cliff at 15 deg instead of a cap continuous in the turn angle | `loft/mission/speed_profile.py` |
| `float_exact_rate_gates` | Estimation/control/comm rate gates compared float-exactly against an accumulated clock, halving every cadence whose period equals the macro step | `loft/core/cadence.py` |
| `bounds_anchored_projection` | The simulation frame anchored to the `<bounds>` display extent instead of the network's node extent | `loft/core/projection.py` |
| `per_sample_filter_gains` | Estimator blend weights applied per sample, so the filter's response followed `estimation.update_rate` | `loft/estimation/estimator.py` |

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
in `comm_site` / `nav_site` / `surv_site` (which
selects the support dimension), and every device parameter as an ordinary node
tag:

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

### Measured corridor overrides

Measured per-corridor support is a table keyed by `corridor_id`, not a
geographic object, so it stays in the additional configuration rather than
moving to the infrastructure layer. It may be used alongside (or instead
of) an infrastructure file:

```xml
<corridor_overrides>
  <corridor corridor_id="c3" comm_quality="0.9" nav_quality="0.85"/>
</corridor_overrides>
```

All keys are optional per corridor. Only `comm_quality` and `nav_quality`
change a run today: each sets the base quality of vehicles on that corridor
(values outside `[0, 1]` are clamped). The other recognized keys,
`comm_latency_mean`, `comm_latency_std`, `comm_packet_loss_prob`,
`comm_update_rate`, `nav_position_error_std`, `nav_velocity_error_std` and
`nav_altitude_error_std`, are accepted and stored on the corridor's support
record, but no model reads them yet. Quality values are measurements you
supply: they take highest precedence for that corridor and are never degraded
by other sites' derivation (environment modifiers still apply at runtime —
measurements are a baseline). A scenario with only
`corridor_overrides` and no infrastructure file is valid (pure measured mode).
Unknown corridor ids produce one warning and are skipped; unknown metric keys
produce one warning and are ignored.

Overrides key on **runtime** corridor ids. If the loader auto-split a way at
interior boundary nodes, the original id names segment 1 only; the simulator
prints an informative note listing the `__sN` sibling segment ids so you can
add entries for them if the whole way was measured.

### Precedence

Per corridor and key (quality channel): measured `corridor_overrides` value >
derived-from-sites value > global/base config (no-coverage fallback). For the
network-aggregate `uncertainty` section: any key explicitly written in
`simulation_config.xml` always keeps the value written there; derived values only
fill keys left unset. With no infrastructure file and no `corridor_overrides`
configured, nothing is derived and behavior is bit-identical to a run without
infrastructure support.

## Optional Smoothing

When `input.additional_file` enables `network_smoothing`, the canonical method
names are `catmull_rom`, `bspline`, `nurbs`, and `chaikin`. Historical aliases
such as `B_Spline` or `B-Spline` are rejected. See
[Additional Configuration](../vehicle-profile-config/#network-smoothing) for
the full attribute list, including `preserve_vertiport_interfaces` and
`blend_endpoint_tangents`.

Output spacing is set by one scale-free knob, `resolution`, in metres. The
absolute point counts `num_points` and `samples_per_segment` no longer exist
and are rejected with a message naming the replacement.

With `smooth_z=false`, smoothing changes XY and restores altitude by original
3D arc length. With `smooth_z=true`, it smooths XYZ and holds each altitude
inside the band of the two drawn waypoints on either side of it. NURBS may use
waypoint `smoothing_weight` and `smoothing_anchor` metadata.

## Optional Outputs

`<output>` holds **one element per output kind**, and the element **name is the
kind** — SUMO-style, the way a `.sumocfg` writes `<summary-output/>`,
`<fcd-output/>` and `<tripinfo-output/>`. There is no `kind` attribute. Each kind
is named after the root tag of the document it writes, which is the one rule that
produces all seven names. Omit an element to disable that output entirely.

An output row carries several parameters, so it is a **record** and keeps the
attribute-row form. Its path attribute is `file`, which is what SUMO calls the
path of an output definition (`<edgeData id="..." file="..." begin="..."
end="..." period="..."/>`), and its sampling window is `begin` / `end` /
`interval` — SUMO spells the last one `period`.

```xml
<output>
  <summary_output file="../outputs/summary.xml" interval="60"/>
  <element_output file="../outputs/element_output.xml" begin="600" end="1800" interval="60"/>
  <safety_metrics_output file="../outputs/safety_metrics.xml" separation_threshold="10"/>
</output>
```

| Element | Parameters (unit) | Meaning |
| --- | --- | --- |
| `summary_output` | `file`, `begin`, `end`, `interval` (s, default `60`) | Simulation-wide aggregate rows |
| `fcd_output` | `file`, `begin`, `end`, `interval` (s, default `1`) | Per-vehicle state rows |
| `tripinfo_output` | `file`, `begin`, `end` (s) | Completed-mission summaries |
| `preflight_schedule` | `file` | Strategic 4D schedule metadata |
| `corridor_output` | `file`, `begin`, `end`, `interval` (s, default `60`) | Per-corridor state rows |
| `element_output` | `file`, `begin`, `end`, `interval` (s, default `60`) | Monitored network-operation element state |
| `safety_metrics_output` | `file`, `begin`, `end` (s), `separation_threshold` (m) | Separation and queueing diagnostics; the threshold defaults to `separation.safe_headway` |

### Where output files are written

A relative `file` is resolved against the folder that holds this
`simulation_config.xml`, so `../outputs/summary.xml` lands in the scenario's own
`outputs/` folder. The exception is a path whose first folder is `outputs/` (or
`output/`): it is resolved against the folder that contains the `loft` package,
whatever the current working directory and wherever the configuration file sits.
In a source checkout with the editable install the guides use, that folder is the
repository root; after a regular, non-editable `pip install` it is the
environment's `site-packages` folder. The tutorial cases use that form, so
`example/tutorials/cases/config_poisson.xml` writes to `outputs/examples/poisson/`
at the repository root even when you run it from another directory or copy the
configuration elsewhere. To keep results next to a scenario, write
`../outputs/...` or an absolute path; absolute paths are used as given.

### The sampling window

`begin` and `end` are absolute simulation times and both are optional: an omitted
`begin` samples from the run's own start, an omitted `end` samples to its end. A
window is per-output and independent of `time.begin` / `time.end`, which bound
the run itself. `interval` is the sampling period.

**An output honours only the parameters listed for it above, and rejects the
others by name rather than accepting and ignoring them.** The reason differs per
kind, and the rejection says which:

- `tripinfo_output` writes one row per completed mission, so `begin`/`end` select
  which completions are recorded and there is no interval to sample on.
- `safety_metrics_output` accumulates every tick into one aggregate written at
  close, so `begin`/`end` bound what is accumulated and there is likewise no
  interval.
- `preflight_schedule` is resolved before the simulation clock advances, so no
  part of a window applies to it.

Because the kind is the element name, the generated XSD declares exactly the
parameters each kind honours — the previous `<file kind="..."/>` shape forced the
union of every kind's attributes onto one row, since XSD 1.0 cannot make an
attribute conditional on another attribute's value.

### Rejected spellings

| Retired | Replacement |
| --- | --- |
| `<file kind="..." path="..."/>` | the per-kind element, with `file="..."` |
| `<summary .../>` | `<summary_output .../>` |
| `<fcd .../>` | `<fcd_output .../>` |
| `<tripinfo .../>` | `<tripinfo_output .../>` |
| `<safety_metrics .../>` | `<safety_metrics_output .../>` |
| `path="..."` | `file="..."` |

A duplicate element, an unknown kind, and a parameter the kind cannot honour are
all hard errors.

Output *column* names follow the same unit convention as configuration keys:
SI base units are implicit and carry no suffix (`x`, `speed`, `energy`), and
only a non-SI unit is named, spelled out in full (`density_per_km`). See
[Output Files](../../simulation/output-files/).

## Example

```xml
<simulation_config>
  <input>
    <network_file value="../network/airspace_network_enriched.osm"/>
    <demand_file value="demand_config.xml"/>
    <operation_strategy_file value="operation_strategy.xml"/>
    <background_osm_file value="../../../basemap/ann_arbor_north_campus.osm"/>
  </input>
  <runtime>
    <gui value="false"/>
    <random_seed value="2002"/>
    <randomize_seed value="false"/>
  </runtime>
  <time>
    <begin value="0"/>
    <step value="0.2"/>
    <total_duration value="3600"/>
  </time>
  <vehicle>
    <vehicle_type value="hybrid"/>
    <climb_rate_threshold value="0.5"/>
    <flight_mode_hysteresis value="0.1"/>
    <planned_vertical_slope_threshold value="0.01"/>
  </vehicle>
  <output>
    <summary_output file="../outputs/summary.xml" interval="60"/>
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
