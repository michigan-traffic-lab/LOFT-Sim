---
layout: page
title: ACI Runtime Control Tutorial
permalink: /tutorials/aci-runtime-control/
---

## Goal

This tutorial attaches a Python controller to a normal scenario, observes
demand requests, applies strategic decisions, and advances the simulation. No
special ACI value is needed in either configuration XML.

## 1. Start a Normal Scenario

```python
from loft import aci

aci.start(
    config_file="example/scenarios/default/config/simulation_config.xml",
    gui=False,
)
```

If the configuration references `operation_strategy.xml`, its internal models
form the baseline. If that optional input is absent, LOFT-Sim uses no strategic
model, Newell corridor/terminal following, FCFS controlled-junction sequencing,
and no network-level contingency model.

## 2. Submit or Observe Requests

Demand-file requests and requests submitted through ACI share one domain.
Each step below continues the same session started above.

<!-- loft-example: continue -->
```python
vertiport_ids = aci.vertiport.getIDList()
origin, destination = vertiport_ids[:2]

result = aci.request.submit(
    origin=origin,
    destination=destination,
    requested_departure_time=aci.simulation.getTime() + 60,
    vehicle_type="hybrid",
    service_class="passenger",
    priority_class="regular",
    priority_rank=0,
    max_delay=120,
    route=None,
)
request_id = result["request_id"]

for pending_id in aci.request.getPendingIDList():
    print(aci.request.getSnapshot(pending_id))
```

Submitting a request does not insert a vehicle directly. The request remains
observable while the effective strategic decision is resolved.

## 3. Override a Strategic Decision

`should_accept` below stands in for your policy. Anything that reads the
request and returns a bool will do; this one meters everything the internal
model was not already going to confirm. `getDefaultDecision()` returns `None`
while the internal model has not decided yet (the DCB and batch 4-D
strategies), so the policy must tolerate a missing decision.

<!-- loft-example: continue -->
```python
def should_accept(request_id, default_decision):
    """Your policy. Replace it; the loop below is what matters."""
    return (default_decision or {}).get("action") == "confirm"


for pending_id in aci.request.getPendingIDList():
    default = aci.request.getDefaultDecision(pending_id)
    if should_accept(pending_id, default):
        aci.request.confirm(pending_id)
    else:
        aci.request.delay(
            pending_id,
            scheduled_departure_time=aci.simulation.getTime() + 30,
            reason="controller_metering",
        )
```

`confirm` is an operator/ACI acceptance. `decline` is an operator rejection,
while `cancel` represents demand-owner withdrawal. Request release is an
internal transition after confirmation and feasibility checks; it is not an
ACI method.

Use `clearDecisionOverride(requestID)` to return a request to the current
internal result.

## 4. Apply Element or Vehicle Overrides

<!-- loft-example: continue -->
```python
corridor_id = aci.corridor.getIDList()[0]
aci.corridor.close(corridor_id, duration=60, reason="weather")

for vehicle_id in aci.vehicle.getIDList():
    if aci.vehicle.getCurrentCorridorID(vehicle_id) == corridor_id:
        aci.vehicle.reroute(vehicle_id)
```

An ACI `open()` command is an explicit open override. To stop overriding the
internal/XML closure state, call `clearClosureOverride()` instead. Vehicle
commands remain constrained by valid 3D routes, dynamics, and hard safety
logic.

## 5. Step and Close

<!-- loft-example: continue -->
```python
try:
    for _ in range(500):
        # Observe and act here.
        aci.simulationStep()
finally:
    aci.close()
```

Read [ACI Runtime Control](../../simulation/aci-runtime-control/) for the
architecture and [ACI Reference](../../aci/) for every domain.
