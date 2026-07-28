---
layout: page
title: Request Domain — Retrieve Information
permalink: /aci/request-retrieval/
---

[Request domain overview](../request-domain/) · [Change request state](../request-state/)

## Lists and Counts

| Information | Python method |
| --- | --- |
| Request IDs, optionally filtered by status or source | `aci.request.getIDList(status=None, source=None)` |
| Number of requests matching optional filters | `aci.request.getCount(status=None, source=None)` |
| Decision-eligible request IDs | `aci.request.getPendingIDList()` |

Calling `getIDList()` without filters retrieves all requests and is the basic
aggregate-demand view. Use `getSummary()` or `getODSummary()` when a controller
needs grouped counts instead of individual records.

`getPendingIDList()` means requests whose execution is not finalized and whose
decision can still be overridden. It may therefore include a request for which
the internal model has already proposed confirmation, delay, or decline during
the ACI override window; it is not limited to records whose literal state text
is `pending`.

## Per-Request Information

| Information | Python method |
| --- | --- |
| Lifecycle state | `aci.request.getState(requestID)` |
| Complete JSON-compatible record | `aci.request.getSnapshot(requestID)` |
| Origin vertiport/node | `aci.request.getOrigin(requestID)` |
| Destination vertiport/node | `aci.request.getDestination(requestID)` |
| Requested departure time | `aci.request.getRequestedDepartureTime(requestID)` |
| Scheduled departure time | `aci.request.getScheduledDepartureTime(requestID)` |
| Requested vehicle type | `aci.request.getVehicleType(requestID)` |
| Service class | `aci.request.getServiceClass(requestID)` |
| Priority class and rank | `aci.request.getPriority(requestID)` |
| Selected route | `aci.request.getRoute(requestID)` |
| Internal/default model decision | `aci.request.getDefaultDecision(requestID)` |
| Active ACI override, if any | `aci.request.getDecisionOverride(requestID)` |
| Decision currently in force | `aci.request.getEffectiveDecision(requestID)` |
| Timestamped decision history | `aci.request.getDecisionHistory(requestID)` |

The default, override, and effective decision are reported separately so a
controller can distinguish its own intervention from the internal model's
latest result.

## Aggregate Information

| Information | Python method |
| --- | --- |
| Counts grouped by lifecycle state and decision | `aci.request.getSummary()` |
| Per-origin/destination summary records | `aci.request.getODSummary()` |
