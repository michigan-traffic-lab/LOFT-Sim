---
layout: page
title: Request Domain — Submit and Change State
permalink: /aci/request-state/
---

[Request domain overview](../request-domain/) · [Retrieve request information](../request-retrieval/)

## Submit Demand

<!-- loft-example: skip - one call in isolation, assumes an open session -->
```python
result = aci.request.submit(
    origin="M-Air",
    destination="Michigan Medicine",
    requested_departure_time=aci.simulation.getTime() + 60,
    vehicle_type="hybrid",
    service_class="passenger",
    priority_class="regular",
    priority_rank=0,
    max_delay=120,
    route=None,
)
request_id = result["request_id"]
```

`M-Air` and `Michigan Medicine` are vertiports of the bundled `default`
scenario. For any other network, take IDs from `aci.vertiport.getIDList()`.

`submit(...)` adds one demand request to the same ledger used by file-based
demand and never creates a vehicle immediately. The new request becomes
observable before release. Its internal handling depends on the active
strategic baseline:

- with no strategic model, the default decision is confirmation at the
  requested time;
- with `capacity_limited_departure` or `element_centric_dcb`, it enters that
  internal controller;
- with rolling `4d_volume_opt`, it enters the same rolling planner as
  file-based demand;
- with static/batch `4d_volume` (including `4d_volume_opt` configured with
  `fourd_rolling=false`), the preflight plan is already frozen, so a newly
  submitted request remains `PENDING` until ACI explicitly confirms, delays,
  holds, or declines it.

The static-4D behavior is explicit: a runtime submission is never silently
confirmed outside the frozen 4-D plan.

The request source is recorded as `aci` automatically; callers cannot spoof a
file or internal-model source label.

Departure times use absolute simulation seconds. A submitted departure cannot
be earlier than the current simulation time and must fall before the configured
end time. `max_delay` and priority ranks are validated rather than silently
clamped or truncated.

## Decision Overrides

| Command | Python method |
| --- | --- |
| Accept a request, optionally scheduling/routing it | `aci.request.confirm(requestID, scheduled_departure_time=None, route=None, reason="aci")` |
| Hold a request in the pending set | `aci.request.hold(requestID, until=None, reason="aci")` |
| Delay relative to the current schedule or set an absolute time | `aci.request.delay(requestID, delay=None, scheduled_departure_time=None, reason="aci")` |
| Reject a request as an operator decision | `aci.request.decline(requestID, reason="aci")` |
| Withdraw an ACI-submitted request as its demand owner | `aci.request.cancel(requestID, reason="aci")` |
| Return to the internal/default decision | `aci.request.clearDecisionOverride(requestID)` |

State-changing methods return a structured result dictionary. These commands
set typed request decisions. They do not directly mutate an
arbitrary status string. Route connectivity, vehicle compatibility, resource
availability, and hard safety checks still apply when the simulator executes a
confirmed request.

`cancel()` is valid only when the request source is `aci`. Use `decline()` for
an operator decision on demand loaded from a file or generated internally.

## Override Timing

Apply an override while the request appears in `getPendingIDList()`. Once the
simulator has finalized a decline/cancellation or released/completed the
request, its strategic decision cannot be rewritten. To introduce new demand,
submit a new request.

An absolute `confirm()` time cannot precede the current/requested time. A
`delay()` must move the request later than its current schedule, and a finite
`hold(..., until=...)` must name a future instant. All three times must remain
inside the run horizon. Omitting `until` creates an indefinite hold that is
released only by another ACI decision or `clearDecisionOverride()`.
