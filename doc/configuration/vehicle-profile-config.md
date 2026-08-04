---
layout: page
title: Additional Configuration
permalink: /configuration/vehicle-profile-config/
---

## Purpose

`additional.xml` is the ONE optional file for scenario-level additions to a
network. A simulation configuration points at it through
`input.additional_file`:

```xml
<input>
  <network_file value="../network/airspace_network_enriched.osm"/>
  <demand_file value="demand_config.xml"/>
  <additional_file value="additional.xml"/>
</input>
```

`input.additional_file` accepts a **comma-separated list**, read left to right,
like SUMO's `additional-files`. Splitting the sections across files is the
normal way to keep each one readable — vehicle types in one file, smoothing in
another:

```xml
<additional_file value="vehicle_types.xml, smoothing.xml"/>
```

It carries three independent sections, all optional:

| Section | Shape | Carries |
| --- | --- | --- |
| `<network_smoothing .../>` | singleton, attribute-style | Corridor-geometry smoothing for the whole network |
| `<vehicle_types>` | container of `<vehicle .../>` rows | User-defined vehicle types |
| `<corridor_overrides>` | container of `<corridor .../>` rows | Measured per-corridor CNS support |

Every element is attribute-style: nesting only groups and a value is always an
XML attribute. Keys carry no unit suffix; SI base units are implicit and each
table below names the unit of every key.

There is no separate vehicle-profile file. The retired `vehicle.profile_file`
input and the `<vehicle_profiles>` XML/JSON format it expected are gone; a
configuration that still names them fails strict validation.

## Network smoothing

```xml
<network_smoothing enabled="true"
                   method="catmull_rom"
                   resolution="10.0"
                   chaikin_iterations="2"
                   tension="0.0"
                   parameterization="centripetal"
                   smooth_z="true"
                   clamp_smoothed_altitude="true"
                   way_types="all"
                   preserve_vertiport_interfaces="true"
                   blend_endpoint_tangents="false" />
```

Shape and resolution are separate concerns. `method`, `tension`,
`parameterization`, `chaikin_iterations`, and the per-node NURBS
`smoothing_weight` / `smoothing_anchor` tags choose the SHAPE of the curve.
`resolution` alone sets how finely that curve is sampled.

| Attribute | Unit | Default | Meaning |
| --- | --- | --- | --- |
| `enabled` | boolean | `false` | Run the smoothing pass at load time |
| `method` | name | `catmull_rom` | One of `catmull_rom`, `bspline`, `nurbs`, `chaikin`. Historical aliases are rejected |
| `resolution` | metres | `10.0` | Target spacing of the output polyline. The single resolution knob for every method |
| `chaikin_iterations` | count | `2` | Corner-cutting passes for `chaikin`. A shape knob: it sets how much the corners are cut, not the output spacing |
| `tension` | ratio | `0.0` | Catmull-Rom tension. Tangents scale with `1 - tension`, so a HIGHER value hugs the authored polyline and RAISES peak curvature |
| `parameterization` | name | `centripetal` | Catmull-Rom knot spacing: `centripetal` or `uniform`. `uniform` is legacy only |
| `smooth_z` | boolean | `false` | Smooth XYZ; otherwise smooth XY and restore altitude by source arc length |
| `clamp_smoothed_altitude` | boolean | `true` | With `smooth_z`, hold each altitude inside the band of its two bracketing authored waypoints |
| `way_types` | list | `all` | Restrict smoothing to these `way_type` structural classes (`corridor`, `vertiport_terminal`) |
| `preserve_vertiport_interfaces` | boolean | `true` | Skip ways whose `way_type` is `vertiport_terminal` |
| `blend_endpoint_tangents` | boolean | `false` | Take the Catmull-Rom endpoint tangent across a shared node from the neighbouring corridor |
| `legacy_samples_per_segment` | count | unset | LEGACY PIN, `catmull_rom` only. Reproduces the removed per-segment sample count and skips arc-length resampling |

### Removed attributes

`num_points`, `samples_per_segment`, and `corridor_types` no longer exist and
are rejected with a message naming the replacement. They were not renamed:

- `num_points` was an ABSOLUTE output-point count. Because it did not scale
  with corridor length, `bspline` abandoned everything past the budget and
  jumped straight to the corridor end, and `nurbs` silently downsampled. On a
  3.1 km, 120-waypoint corridor the B-spline output had a 1.6 km gap in it.
- `samples_per_segment` was a per-segment count, so the output spacing depended
  on how densely the corridor happened to be authored.
- `corridor_types` keyed a GEOMETRY decision on the retired `corridor_type`
  label, and a label must drive no behaviour. Use `way_types`.

### `resolution`

`resolution` is the target spacing in metres of the returned polyline. Internal
curve sampling is derived from it and the local segment length, and the result
is then resampled by ARC LENGTH, so:

- output spacing is bounded by `resolution` on every method;
- doubling a corridor's length doubles its point count instead of thinning it;
- corridor length, ETA, and the DCB capacity estimates that depend on them stop
  carrying the systematic bias that parameter-uniform sampling introduced.

A `resolution` fine enough to push a corridor past the 20000-point ceiling is
coarsened, and the corridor is named in a warning. It is never clamped
silently.

### Interpolating versus approximating methods

`catmull_rom` passes through every authored waypoint. `nurbs` passes through
the waypoints tagged `smoothing_anchor` and is pulled toward the others by
`smoothing_weight`.

`bspline` and `chaikin` are APPROXIMATING: they pin the two endpoints but treat
interior waypoints as control points only. A uniform cubic B-spline misses an
interior waypoint by `|P[i-1] + P[i+1] - 2*P[i]| / 6`, which at a right-angle
corner with equal legs of length `L` is `0.236 * L` — 118 m on a 500 m leg,
far outside a 40 m geofence buffer. That is fine where the waypoint is only a
shape hint, and wrong where the author placed it to skirt an obstacle. The
loader computes this deviation and warns, naming the corridor, whenever it
exceeds that corridor's `geofencing_buffer`.

### `tension` direction

`tension = 0` gives the standard Catmull-Rom tangents. `tension = 1` zeroes
them, degenerating the curve back onto the authored polyline. Peak curvature
therefore RISES with tension: at `0.8` the minimum turn radius is roughly a
fifth of what it is at `0`. Values above about `0.2` produce a path that is
harder to fly, not smoother.

### Curvature feasibility

After smoothing, each corridor's maximum plan-view curvature is compared
against `max_turn_rate / v` at the corridor's nominal speed. Exceeding it warns
and names the corridor, the curvature, and the limit; it is never rejected. It
matters because guidance answers an unflyable curve by cutting the corner, so
the flown path leaves the centerline the geofence buffer is drawn around.

### Editor parity

`preserve_vertiport_interfaces` and `blend_endpoint_tangents` exist so the
Editor's preview geometry equals the flown geometry. Both defaults match what
the Editor writes.

**`preserve_vertiport_interfaces`** keeps a terminal way exactly as authored.
Terminal ways carry the vertical departure/arrival legs, and smoothing them
moves the vertical profile away from the pad.

**`blend_endpoint_tangents`** changes only where a Catmull-Rom curve's endpoint
tangent comes from, and therefore applies only to `method="catmull_rom"` (the
Hermite family is the only one whose endpoint tangent is a free parameter).
Off, each corridor fabricates its endpoint control point by mirroring its own
first/last segment, so both curves arrive straight at a shared node and the
joint shows a kink whenever the corridors meet at an angle. On, a corridor's
leading control point is the last interior waypoint of its unique upstream
neighbour and its trailing control point is the first interior waypoint of its
unique downstream neighbour — exactly the interior Catmull-Rom tangent, so the
curve is C1-continuous across the corridor boundary. A blend needs an
unambiguous neighbour: at a network end, or at a diverging/merging node with
several candidates, that endpoint keeps its mirrored control point. Endpoints
themselves stay pinned to the authored waypoints in both cases, and the
neighbour geometry is read before any corridor is rewritten, so the result does
not depend on corridor order.

## Vehicle types

A vehicle type is ONE attribute-style row. `vehicle_type` is the identity
attribute — the same name a demand `<flow vehicle_type="...">` or a corridor
`vehicle_access` tag uses to reference the type. Performance and dynamics fields
share one flat row because the two field sets are disjoint; the loader splits
them apart on registration.

The section does two different jobs, and which fields are REQUIRED depends on
which one you are doing.

### Overriding a built-in type: write only what changes

Naming a built-in type (`quadrotor`, `fixed_wing`, `hybrid`) — or any type
already registered — **overrides only the fields the row lists and inherits every
other parameter from that type's built-in profile.** This is the common case, and
it is why the row is usually one or two attributes long:

```xml
<vehicle_types>
  <!-- Every parameter this row does not name keeps its built-in hybrid value. -->
  <vehicle vehicle_type="hybrid" mass="32.0" hover_power="3100.0"/>
</vehicle_types>
```

That row changes `mass` from `25` to `32` and `hover_power` from `2600` to
`3100` W, and leaves the other 29 performance and dynamics parameters exactly as
the built-in defines them. It is the same relationship SUMO's `vType` has with
the `vType` it inherits from: state the difference, not the whole type.

Nothing is required beyond `vehicle_type` when overriding, so there is no minimum
row. A row is not additive across parameters it does not name and it never zeroes
an unnamed field.

### Defining a NEW type: the field set must be complete

A row naming a type that does not exist yet has nothing to inherit from, so it
must carry **every** performance and dynamics field, and a missing one is an error
naming the field. The simulator needs the complete set to construct three things:
the performance envelope, the energy model, and the 6-DOF true-state model. The
`Required for a new type` column of the tables below is the authoritative list.

`label` is optional in both cases, and `max_airspeed` is optional even for a new
type — see the table note.

XSD 1.0 cannot express "required only when the name is new", so the schema marks
only `vehicle_type` as required and the loader is the authority on the rest. The
rejection names every missing field at once.

### Registration rules

- A row naming a built-in or already-registered type overrides only the fields it
  lists; every other parameter is inherited.
- A row naming a NEW type must carry the complete performance and dynamics field
  sets. A missing field is an error naming the field.
- A row without `vehicle_type` is an error.
- A row carrying an attribute that is not a profile field is an error naming the
  attribute. (It used to be ignored in silence, which meant a typo in a parameter
  name produced a type that looked configured and was not.)
- A non-numeric value produces one warning and the field is dropped: an override
  keeps the inherited value, and a new type reports the field as missing.

Registered types are available alongside the built-ins. Absent the section,
nothing changes. Corridor-level `vehicle_access` tags reference built-in or
user-defined type names:

```text
vehicle_access=quadrotor,heavy_cargo
```

### Identity fields

| Attribute | Unit | Required | Meaning |
| --- | --- | --- | --- |
| `vehicle_type` | name | always | The type name flows and `vehicle_access` reference |
| `label` | text | never | Display name; defaults to a title-cased `vehicle_type` |

### The complete parameter set, with every built-in default

The table below is GENERATED from `loft.models.vehicle` by
`tools/generate_doc_tables.py`, so it cannot drift from the registry the
simulator actually reads. Do not edit it by hand; CI fails when it is stale.

`max_airspeed` is recognised but not required even for a new type: it is the
ABSOLUTE speed ceiling, and a profile that omits it falls back to
`max_speed_factor * cruise_speed`, which is a ratio of a scenario knob and can
therefore fall below the profile's own `min_airspeed`. Declaring it is how a
profile states an envelope no scenario setting can invert. No built-in declares
one.

<!-- BEGIN GENERATED: builtin-vehicle-profiles (tools/generate_doc_tables.py) -->
`label` is the only non-numeric field and the only one with a fallback (a title-cased `vehicle_type`); the built-ins carry `quadrotor` = `Quadrotor`, `fixed_wing` = `Fixed-wing`, `hybrid` = `Hybrid VTOL`.

#### Performance fields

| Field | Unit | Required for a new type | `quadrotor` | `fixed_wing` | `hybrid` |
| --- | --- | --- | --- | --- | --- |
| `battery_capacity` | J | yes | `7200000` | `12000000` | `18000000` |
| `climb_power_coeff` | ratio | yes | `250` | `320` | `380` |
| `cubic_speed_power_coeff` | ratio | yes | `1.2` | `0.35` | `0.6` |
| `hover_power` | W | yes | `1800` | `900` | `2600` |
| `mass` | kg | yes | `10` | `18` | `25` |
| `max_accel` | m/s^2 | yes | `10` | `10` | `10` |
| `max_climb_rate` | m/s | yes | `4` | `3` | `3.5` |
| `max_decel` | m/s^2 | yes | `10` | `10` | `10` |
| `max_descent_rate` | m/s | yes | `3` | `2.5` | `3` |
| `max_speed_factor` | ratio | yes | `1.2` | `2` | `1.8` |
| `max_turn_rate` | deg/s | yes | `20` | `10` | `14` |
| `max_vertical_accel` | m/s^2 | yes | `10` | `10` | `10` |
| `min_airspeed` | m/s | yes | `0` | `12` | `0` |
| `payload` | kg | yes | `0` | `2` | `4` |
| `quadratic_speed_power_coeff` | ratio | yes | `8` | `4` | `5.5` |
| `speed_response_time_constant` | s | yes | `2` | `3` | `2.5` |
| `turn_power_coeff` | ratio | yes | `35` | `55` | `50` |
| `vertical_speed_response_time_constant` | s | yes | `2` | `3` | `2.5` |
| `max_airspeed` | m/s | no | *(unset)* | *(unset)* | *(unset)* |

#### Dynamics fields

| Field | Unit | Required for a new type | `quadrotor` | `fixed_wing` | `hybrid` |
| --- | --- | --- | --- | --- | --- |
| `attitude_damping_ratio` | ratio | yes | `0.9` | `0.8` | `0.85` |
| `attitude_time_constant` | s | yes | `0.45` | `0.8` | `0.65` |
| `drag_coefficient_x` | ratio | yes | `0.9` | `0.18` | `0.35` |
| `drag_coefficient_y` | ratio | yes | `0.9` | `0.8` | `0.75` |
| `drag_coefficient_z` | ratio | yes | `1.1` | `0.9` | `0.9` |
| `inertia_xx` | kg*m^2 | yes | `0.35` | `0.9` | `1.2` |
| `inertia_yy` | kg*m^2 | yes | `0.35` | `1.4` | `1.6` |
| `inertia_zz` | kg*m^2 | yes | `0.65` | `2` | `2.4` |
| `max_body_rate` | deg/s | yes | `120` | `70` | `90` |
| `max_control_accel` | m/s^2 | yes | `10` | `10` | `10` |
| `max_pitch` | deg | yes | `25` | `15` | `20` |
| `max_roll` | deg | yes | `25` | `35` | `30` |
| `reference_area` | m^2 | yes | `0.18` | `0.75` | `0.65` |
<!-- END GENERATED: builtin-vehicle-profiles -->

## Measured corridor overrides

See
[Simulation Configuration](../simulation-config/#measured-corridor-overrides)
for the `<corridor_overrides>` table, its recognized metric keys, and its
precedence against infrastructure-derived support.
