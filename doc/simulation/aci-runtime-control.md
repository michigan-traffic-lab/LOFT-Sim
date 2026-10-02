---
layout: page
title: ACI Runtime Control
permalink: /simulation/aci-runtime-control/
---

## Purpose

ACI (Airspace Control Interface) is the only public interface for an external
Python controller to observe and intervene in a running LOFT-Sim simulation.
It supports strategic request decisions, tactical vehicle/element overrides,
and contingency-style interventions such as closures without requiring changes
to Simulation Core.

ACI is a runtime override layer, not a model selected in configuration. Do not
declare ACI in `operation_strategy.xml`. The same scenario configuration can
run unattended or under an ACI controller.

## Control Loop

```python
from loft import aci

aci.start(
    config_file="example/scenarios/default/config/simulation_config.xml",
    gui=False,
)
try:
    for _ in range(500):
        now = aci.simulation.getTime()

        for request_id in aci.request.getPendingIDList():
            if aci.request.getDecisionOverride(request_id) is not None:
                continue
            priority = aci.request.getPriority(request_id)
            if priority["rank"] > 0:
                aci.request.confirm(request_id)
            else:
                aci.request.delay(request_id, scheduled_departure_time=now + 30)

        aci.simulationStep()
finally:
    aci.close()
```

The controller reads one consistent simulation instant, applies typed
overrides, and then advances the clock. File-based and ACI-submitted demand use
the same request ledger. A new request is observable before vehicle creation,
which gives the controller a decision opportunity.

## Baseline and Override

The optional operation-strategy file defines the internal baseline:

- an internal strategic model can propose admission, delay, or decline;
- tactical defaults and per-element rules govern local movement;
- an optional contingency model can change resource state.

ACI can override those ordinary operational decisions at runtime. Clearing an
override returns control to the current internal/XML decision. Hard route,
vehicle-dynamics, resource-compatibility, and separation-safety constraints
remain authoritative.

## Domains

| Domain | Responsibility |
| --- | --- |
| `aci.simulation` | Time, run state, consistent snapshots, compact statistics, and resolved configuration |
| `aci.request` | Demand submission, request queries, and strategic decision overrides |
| `aci.vehicle` | Per-vehicle execution state and supported motion/route overrides |
| `aci.corridor` | Corridor state, closures, restrictions, capacity, and local tactical rules |
| `aci.junction` | Controlled crossing/merge state and local sequencing rules |
| `aci.vertiport` | Pads, queues, reservations, terminal zones, and resource rules |
| `aci.environment` | Environmental/CNS samples and supported input overrides |

There is no public network, operation, contingency, metrics, events, model, or
generic parameter domain. Their useful behavior is available through the
typed domains above, the simulation snapshot, and configured output files.

See the complete [ACI Reference](../../aci/) and the runnable
[ACI Runtime Control tutorial](../../tutorials/aci-runtime-control/).

## Interface Boundary

The browser viewer is a visualization client, not a control API. External
controller code communicates through Python ACI only.
