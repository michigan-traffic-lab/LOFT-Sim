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
normal way to keep each one readable — smoothing in one file, corridor
overrides in another:

```xml
<additional_file value="smoothing.xml, corridor_overrides.xml"/>
```

It carries two independent sections, both optional:

| Section | Shape | Carries |
| --- | --- | --- |
| `<network_smoothing .../>` | singleton, attribute-style | Corridor-geometry smoothing for the whole network |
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
| `tension` | ratio | `0.0` | Catmull-Rom tension. Tangents scale with `1 - tension`, so a HIGHER value hugs the drawn polyline and RAISES peak curvature |
| `parameterization` | name | `centripetal` | Catmull-Rom knot spacing: `centripetal` or `uniform`. `uniform` is legacy only |
| `smooth_z` | boolean | `false` | Smooth XYZ; otherwise smooth XY and restore altitude by source arc length |
| `clamp_smoothed_altitude` | boolean | `true` | With `smooth_z`, hold each altitude inside the band of the two drawn waypoints on either side of it |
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
  on how densely the corridor happened to be drawn.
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

`catmull_rom` passes through every drawn waypoint. `nurbs` passes through
the waypoints tagged `smoothing_anchor` and is pulled toward the others by
`smoothing_weight`.

`bspline` and `chaikin` are APPROXIMATING: they pin the two endpoints but treat
interior waypoints as control points only. A uniform cubic B-spline misses an
interior waypoint by `|P[i-1] + P[i+1] - 2*P[i]| / 6`, which at a right-angle
corner with equal legs of length `L` is `0.236 * L` — 118 m on a 500 m leg,
far outside a 40 m geofence buffer. That is fine where the waypoint is only a
shape hint, and wrong where the waypoint was placed to skirt an obstacle. The
loader computes this deviation and warns, naming the corridor, whenever it
exceeds that corridor's `geofencing_buffer`.

### `tension` direction

`tension = 0` gives the standard Catmull-Rom tangents. `tension = 1` zeroes
them, degenerating the curve back onto the drawn polyline. Peak curvature
therefore RISES with tension: at `0.8` the minimum turn radius is roughly a
fifth of what it is at `0`. Values above about `0.2` produce a path that is
harder to fly, not smoother.

### Curvature feasibility

After smoothing, each corridor's maximum plan-view curvature is compared
against `max_turn_rate / v` at the corridor's nominal speed. Exceeding it warns
and names the corridor, the curvature, and the limit; it is never rejected. It
matters because guidance answers an unflyable curve by cutting the corner, so
the flown path leaves the centerline the geofence buffer is drawn around.

### Parity with LOFT-Edit

`preserve_vertiport_interfaces` and `blend_endpoint_tangents` exist so
LOFT-Edit's smoothing preview equals the flown geometry. Both defaults match
what LOFT-Edit's **Configure Corridor Smoothing** dialog writes. The
`loft-edit write-additional` command-line writer differs: it turns
`blend_endpoint_tangents` on unless it is given
`--smoothing-no-blend-endpoint-tangents`.

**`preserve_vertiport_interfaces`** keeps a terminal way exactly as drawn.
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
themselves stay pinned to the drawn waypoints in both cases, and the
neighbour geometry is read before any corridor is rewritten, so the result does
not depend on corridor order.

## Vehicle types are not here

They live in the demand configuration, beside the flows that reference them:
`<vTypes><vType vehicle_type="..." .../></vTypes>` in `demand_config.xml`. See
[Demand Configuration](../demand-config/#vehicle-types).

A definition and its reference used to sit in two documents with different
lifetimes — a scenario may legitimately not load an additional file at all — so
the type moved to the file that names it.

## Measured corridor overrides

See
[Simulation Configuration](../simulation-config/#measured-corridor-overrides)
for the `<corridor_overrides>` table, its recognized metric keys, and its
precedence against infrastructure-derived support.
