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
<input network_file="../network/airspace_network_enriched.osm"
       demand_file="demand_config.xml"
       additional_file="additional.xml" />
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
                   samples_per_segment="30"
                   num_points="50"
                   chaikin_iterations="2"
                   tension="0.8"
                   smooth_z="true"
                   corridor_types="all"
                   preserve_vertiport_interfaces="true"
                   blend_endpoint_tangents="false" />
```

| Attribute | Unit | Default | Meaning |
| --- | --- | --- | --- |
| `enabled` | boolean | `false` | Run the smoothing pass at load time |
| `method` | name | `catmull_rom` | One of `catmull_rom`, `bspline`, `nurbs`, `chaikin`. Historical aliases are rejected |
| `samples_per_segment` | count | `12` | Catmull-Rom samples per authored segment |
| `num_points` | count | `50` | Target sampling density for `bspline` and `nurbs` |
| `chaikin_iterations` | count | `2` | Corner-cutting passes for `chaikin` |
| `tension` | ratio | `0.8` | Catmull-Rom tension; higher keeps the curve closer to the authored polyline |
| `smooth_z` | boolean | `false` | Smooth XYZ; otherwise smooth XY and restore altitude by source arc length |
| `corridor_types` | list | `all` | Restrict smoothing to these `corridor_type` labels |
| `preserve_vertiport_interfaces` | boolean | `true` | Skip ways whose `way_type` is `vertiport_terminal` |
| `blend_endpoint_tangents` | boolean | `false` | Take the Catmull-Rom endpoint tangent across a shared node from the neighbouring corridor |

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

## User-defined vehicle types

A vehicle type is ONE attribute-style row. `vehicle_type` is the identity
attribute — the same name a demand `<flow vehicle_type="...">` or a corridor
`vehicle_access` tag uses to reference the type. Performance and dynamics
fields share one flat row because the two field sets are disjoint; the loader
splits them apart on registration.

```xml
<vehicle_types>
  <vehicle vehicle_type="heavy_cargo" label="Heavy Cargo VTOL"
           mass="45" payload="12" battery_capacity="30000000" min_airspeed="0"
           max_speed_factor="1.6" max_accel="8" max_decel="8"
           max_climb_rate="3" max_descent_rate="2.5" max_vertical_accel="8"
           max_turn_rate="10" speed_response_time_constant="3"
           vertical_speed_response_time_constant="3" hover_power="4200"
           quadratic_speed_power_coeff="7" cubic_speed_power_coeff="0.8"
           climb_power_coeff="450" turn_power_coeff="60"
           inertia_xx="2.0" inertia_yy="2.6" inertia_zz="3.8"
           reference_area="1.1" drag_coefficient_x="0.4"
           drag_coefficient_y="0.8" drag_coefficient_z="0.95"
           max_control_accel="8" attitude_time_constant="0.8"
           attitude_damping_ratio="0.85" max_roll="25" max_pitch="18"
           max_body_rate="70" />
  <!-- A row naming a built-in type overrides only the fields it lists. -->
  <vehicle vehicle_type="quadrotor" mass="12" />
</vehicle_types>
```

Registered types are available alongside the built-in `quadrotor`,
`fixed_wing`, and `hybrid`. Absent the section, nothing changes.

### Identity attributes

| Attribute | Unit | Required | Meaning |
| --- | --- | --- | --- |
| `vehicle_type` | name | yes | The type name flows and `vehicle_access` reference |
| `label` | text | no | Display name; defaults to a title-cased `vehicle_type` |

### Performance fields

| Field | Unit | Meaning |
| --- | --- | --- |
| `mass` | kg | Empty mass |
| `payload` | kg | Carried payload mass |
| `battery_capacity` | J | Usable energy capacity |
| `min_airspeed` | m/s | Stall / minimum sustainable airspeed |
| `max_speed_factor` | ratio | Multiple of the nominal speed the type may fly |
| `max_accel` | m/s^2 | Longitudinal acceleration limit |
| `max_decel` | m/s^2 | Longitudinal deceleration limit |
| `max_climb_rate` | m/s | Climb-rate limit |
| `max_descent_rate` | m/s | Descent-rate limit |
| `max_vertical_accel` | m/s^2 | Vertical acceleration limit |
| `max_turn_rate` | deg/s | Heading-rate limit |
| `speed_response_time_constant` | s | First-order speed-response time constant |
| `vertical_speed_response_time_constant` | s | First-order vertical-speed response time constant |
| `hover_power` | W | Power draw in hover |
| `quadratic_speed_power_coeff` | ratio | Quadratic speed term of the power model |
| `cubic_speed_power_coeff` | ratio | Cubic speed term of the power model |
| `climb_power_coeff` | ratio | Climb term of the power model |
| `turn_power_coeff` | ratio | Turn term of the power model |

### Dynamics fields

| Field | Unit | Meaning |
| --- | --- | --- |
| `inertia_xx`, `inertia_yy`, `inertia_zz` | kg*m^2 | Principal moments of inertia |
| `reference_area` | m^2 | Aerodynamic reference area |
| `drag_coefficient_x`, `drag_coefficient_y`, `drag_coefficient_z` | ratio | Body-axis drag coefficients |
| `max_control_accel` | m/s^2 | Control-authority acceleration limit |
| `attitude_time_constant` | s | Attitude-loop time constant |
| `attitude_damping_ratio` | ratio | Attitude-loop damping ratio |
| `max_roll`, `max_pitch` | deg | Attitude limits |
| `max_body_rate` | deg/s | Body-rate limit |

### Registration rules

- A row naming a built-in type (`quadrotor`, `fixed_wing`, `hybrid`) or a type
  already registered overrides only the fields it lists; everything else keeps
  its previous value.
- A row naming a NEW type must carry the complete performance and dynamics
  field sets, so the simulator can construct the performance envelope, the
  energy model, and the 6-DOF true-state model. A missing field is an error
  naming the field.
- A row without `vehicle_type` is an error.
- A non-numeric value produces one warning and the field is dropped: a built-in
  override keeps the built-in value, and a new type reports the field as
  missing.
- An unknown attribute is silently ignored.

Corridor-level `vehicle_access` tags reference built-in or user-defined type
names:

```text
vehicle_access=quadrotor,heavy_cargo
```

## Measured corridor overrides

See
[Simulation Configuration](../simulation-config/#measured-corridor-overrides)
for the `<corridor_overrides>` table, its recognized metric keys, and its
precedence against infrastructure-derived support.
