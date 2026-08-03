---
layout: page
title: Request Domain
permalink: /aci/request-domain/
---

Demand in LOFT-Sim is a collection of flight requests. The request domain
therefore provides both per-request decisions and aggregate demand queries;
there is no separate demand domain.

## Request Lifecycle

A request is submitted before a vehicle exists. The internal strategic model
may propose confirmation, holding, delay, or decline. An ACI decision on that
request overrides the internal proposal until the override is cleared.

The public state values are `PENDING`, `HELD`, `CONFIRMED`, `DELAYED`,
`DECLINED`, `CANCELLED`, `ACTIVE`, and `COMPLETED`. Not every request visits
every state. During the ACI decision window, the state reflects the effective
decision even if that decision has not yet been finalized.

`released` is an internal transition from an accepted/scheduled request to its
vehicle execution. A controller does not release a request or a vehicle
directly.

## Decision Vocabulary

| Decision | Meaning |
| --- | --- |
| `confirm` | The operator/ACI accepts the request for scheduling and release, subject to hard feasibility and safety constraints |
| `hold` | Keep the request pending without changing its requested departure time |
| `delay` | Set a later scheduled departure time |
| `decline` | The operator rejects the request |
| `cancel` | Withdraw a request originally submitted through ACI; this is distinct from an operator decline |
| `clearDecisionOverride` | Remove the ACI decision and return to the current internal/XML result |

## Reference Pages

- [Retrieve request information](../request-retrieval/)
- [Submit requests and change decisions](../request-state/)

## Minimal Example

This is the body of a control loop, not a whole program; it assumes a session
started as shown in [Session lifecycle](../lifecycle/).

<!-- loft-example: skip - control-loop body, assumes an open session -->
```python
for request_id in aci.request.getPendingIDList():
    priority = aci.request.getPriority(request_id)
    if priority["rank"] > 0:
        aci.request.confirm(request_id)
    else:
        aci.request.delay(
            request_id,
            scheduled_departure_time=aci.simulation.getTime() + 30,
        )
```
