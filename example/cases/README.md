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

## Batch smoke case

```bash
loft-sim batch -c example/cases/config_batch_smoke.xml \
  --batch-runs 4 --batch-workers 2 \
  --batch-output-dir outputs/examples/batch_smoke
```

Runs short independent replications for regression checks and workflow demos.
