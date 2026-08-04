# Canonical Fast-Time Simulator Cases

These cases focus on the simulator deliverable itself. They use the checked-in
North Campus digital airspace network and can be run without the Airspace
Network IDE.

## Config-only stochastic demand

```bash
loft-sim run -c example/cases/config_poisson.xml --nogui
```

Runs internal Poisson OD demand from `example/scenarios/default/config/demand_config.xml`.

## Strategic 4D volume reservation

```bash
loft-sim run -c example/cases/config_4d_volume.xml --nogui
```

Builds a bounded route/departure schedule before the simulation clock advances.

## Capacity-limited departure

```bash
loft-sim run -c example/cases/config_capacity_limited_departure.xml --nogui
```

Uses strategic ground-hold metering instead of immediate stochastic release.

## CNS-degraded environment

```bash
loft-sim run -c example/cases/config_cns_degraded.xml --nogui
```

Stochastic demand under degraded communication/navigation/surveillance
conditions: larger navigation errors, higher communication latency and packet
loss, and infrastructure surveillance enabled over `corridor_001` and
`arterial_corridor_001`.

## ACI-controlled demand and runtime overrides

```python
import aci

aci.start(["loft", "-c", "example/cases/config_aci.xml", "--nogui"])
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
loft-sim run -c example/cases/config_vehicle_type_override.xml --nogui
```

Demonstrates the common vehicle-type edit: `additional_vehicle_types.xml` names
the EXISTING `hybrid` type and lists only `mass` and `hover_power`, so those two
parameters are overridden and the other 29 are inherited from the built-in
profile. `hybrid` is the type that actually flies here — both shipped scenarios
set `demand_defaults vehicle_type="hybrid"` and no flow overrides it.

The override is observable rather than merely parsed. Over the same 120 s of
traffic (9 vehicles, seed 2002), with and without the additional file:

| | `total_power` (W) | `total_energy_consumed` (J) |
| --- | --- | --- |
| built-in `hybrid` | 26665.83 | 1479118.17 |
| overridden | 30415.83 | 1672848.17 |

Defining a brand-new type instead requires the complete field set; see
[Additional Configuration](../../doc/configuration/vehicle-profile-config.md).

The same case doubles as the multi-file demonstration. Its `<input>` lists TWO
additional files, comma separated as SUMO's `additional-files` option is:

```xml
<additional_file value="additional_vehicle_types.xml, additional_smoothing.xml"/>
```

Both are applied — the vehicle-type override and corridor smoothing — and adding
smoothing moves the same run to `total_power` 52804.92 W and
`total_energy_consumed` 2824533.38 J. Files are read left to right; a section
declared in two of them, or two rows claiming the same object, is an error naming
both files rather than one silently winning.

## Batch smoke case

```bash
loft-sim batch -c example/cases/config_batch_smoke.xml \
  --batch-runs 4 --batch-workers 2 \
  --batch-output-dir outputs/examples/batch_smoke
```

Runs short independent replications for regression checks and workflow demos.
