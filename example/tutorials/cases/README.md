# Canonical Fast-Time Simulator Cases

These cases focus on the simulator deliverable itself. They use the checked-in
North Campus digital airspace network and can be run without LOFT-Edit.

## Config-only stochastic demand

```bash
loft-sim run -c example/tutorials/cases/config_poisson.xml --nogui
```

Runs internal Poisson OD demand from `example/scenarios/default/config/demand_config.xml`.

## Strategic 4D volume reservation

```bash
loft-sim run -c example/tutorials/cases/config_4d_volume.xml --nogui
```

Builds a bounded route/departure schedule before the simulation clock advances.

## Capacity-limited departure

```bash
loft-sim run -c example/tutorials/cases/config_capacity_limited_departure.xml --nogui
```

Uses strategic ground-hold metering instead of immediate stochastic release.

## CNS-degraded environment

```bash
loft-sim run -c example/tutorials/cases/config_cns_degraded.xml --nogui
```

Stochastic demand under degraded communication/navigation/surveillance
conditions: larger navigation errors, higher communication latency and packet
loss, and infrastructure surveillance enabled over `corridor_001` and
`arterial_corridor_001`.

## ACI-controlled demand and runtime overrides

```python
import aci

aci.start(["loft", "-c", "example/tutorials/aci/config_aci.xml", "--nogui"])
result = aci.request.submit("M-Air", "Michigan Medicine")
aci.request.confirm(result["request_id"])
aci.simulationStep()
aci.close()
```

The demand file is intentionally empty and the optional Operation Strategy XML
is omitted. ACI is a runtime override API; it is not a strategic model and does
not need to be declared in configuration.

## Vehicle-type override

```bash
loft-sim run -c example/tutorials/cases/config_vehicle_type_override.xml --nogui
```

Demonstrates the common vehicle-type edit: the `<vTypes>` block of
`demand_vehicle_type_override.xml` names the EXISTING `hybrid` type and lists
only `mass` and `hover_power`, so those two parameters are overridden and the
other 29 are inherited from the built-in profile. The definition sits in the
demand file, beside the flows that reference it: `<vType vehicle_type="hybrid">` defines,
`<flow vehicle_type="hybrid">` references. `hybrid` is the type that actually
flies here — it is the schema default for a flow's `vehicle_type` and no flow
overrides it.

The override is observable rather than merely parsed. Over the same 120 s of
traffic (6 vehicles, seed 2002, no additional files), with and without the
`<vTypes>` block, the summary row at t = 120 s reads:

| | `total_power` (W) | `total_energy_consumed` (J) |
| --- | --- | --- |
| built-in `hybrid` | 23250.44 | 1862897.06 |
| overridden | 26100.44 | 2011607.06 |

The difference comes from `hover_power` alone. `mass` is stored on the profile
but does not change motion or energy in this release, because it cancels out of
the force balance; see [Fields with no effect on motion or energy
yet](../../../doc/configuration/demand-config.md#fields-with-no-effect-on-motion-or-energy-yet).

Defining a brand-new type instead requires the complete field set; see
[Vehicle types](../../../doc/configuration/demand-config.md#vehicle-types).

The same case doubles as the multi-file demonstration. Its `<input>` lists TWO
additional files, comma separated as SUMO's `additional-files` option is:

```xml
<additional_file value="additional_smoothing.xml, additional_corridor_overrides.xml"/>
```

Both are applied — corridor smoothing and the measured per-corridor CNS
support — and the shipped case as configured runs at `total_power` 45553.37 W
and `total_energy_consumed` 2258029.4 J. Files are read left to right, and a
section
declared in two of them, or two rows claiming the same object, is an error naming
both files rather than one silently winning.

## Batch smoke case

```bash
loft-sim batch -c example/tutorials/cases/config_batch_smoke.xml --batch-runs 4 --batch-workers 2 --batch-output-dir outputs/examples/batch_smoke
```

Runs short independent replications for regression checks and workflow demos.
