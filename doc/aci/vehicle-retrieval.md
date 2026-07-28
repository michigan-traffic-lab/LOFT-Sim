---
layout: page
title: Vehicle Domain — Retrieve Information
permalink: /aci/vehicle-retrieval/
---

[Vehicle domain overview](../vehicle-domain/) · [Change vehicle state](../vehicle-state/)

## Lists and General State

| Information | Python method |
| --- | --- |
| Vehicle IDs, optionally filtered by state | `aci.vehicle.getIDList(state=None)` |
| Vehicle count, optionally filtered by state | `aci.vehicle.getCount(state=None)` |
| Complete JSON-compatible record | `aci.vehicle.getSnapshot(vehicleID)` |
| Source request ID | `aci.vehicle.getRequestID(vehicleID)` |
| Vehicle type | `aci.vehicle.getType(vehicleID)` |
| Execution state | `aci.vehicle.getState(vehicleID)` |
| Current flight phase | `aci.vehicle.getFlightPhase(vehicleID)` |
| Active control source | `aci.vehicle.getControlSource(vehicleID)` |
| Explicit ACI hold record | `aci.vehicle.getHold(vehicleID)` |
| Effective hold after combining ACI, tactical, resource, and closure constraints | `aci.vehicle.getEffectiveHold(vehicleID)` |
| Stopped state | `aci.vehicle.getStopped(vehicleID)` |

## Motion and Position

| Information | Python method |
| --- | --- |
| 3D position | `aci.vehicle.getPosition3D(vehicleID)` |
| Velocity vector | `aci.vehicle.getVelocity(vehicleID)` |
| Ground/path speed | `aci.vehicle.getSpeed(vehicleID)` |
| Estimated vertical speed | `aci.vehicle.getVerticalSpeed(vehicleID)` |
| Acceleration | `aci.vehicle.getAcceleration(vehicleID)` |
| Heading | `aci.vehicle.getHeading(vehicleID)` |
| Remaining route distance | `aci.vehicle.getRemainingDistance(vehicleID)` |
| Waiting time | `aci.vehicle.getWaitingTime(vehicleID)` |

## Route and Network Position

| Information | Python method |
| --- | --- |
| Current corridor | `aci.vehicle.getCurrentCorridorID(vehicleID)` |
| Next corridor | `aci.vehicle.getNextCorridorID(vehicleID)` |
| Distance along the current element | `aci.vehicle.getDistanceOnElement(vehicleID)` |
| Ordered corridor route | `aci.vehicle.getRoute(vehicleID)` |
| Current route index | `aci.vehicle.getRouteIndex(vehicleID)` |
| Route validity | `aci.vehicle.getRouteValid(vehicleID)` |
| Origin | `aci.vehicle.getOrigin(vehicleID)` |
| Destination | `aci.vehicle.getDestination(vehicleID)` |

## Timing and Nearby Traffic

| Information | Python method |
| --- | --- |
| Requested departure time | `aci.vehicle.getRequestedDepartureTime(vehicleID)` |
| Actual departure time | `aci.vehicle.getActualDepartureTime(vehicleID)` |
| Departure delay | `aci.vehicle.getDepartureDelay(vehicleID)` |
| Estimated arrival time | `aci.vehicle.getETA(vehicleID)` |
| Leader vehicle ID | `aci.vehicle.getLeaderID(vehicleID)` |
| Follower vehicle ID | `aci.vehicle.getFollowerID(vehicleID)` |
| Time headway | `aci.vehicle.getTimeHeadway(vehicleID)` |
| Space headway | `aci.vehicle.getSpaceHeadway(vehicleID)` |
| Safety-constrained allowed speed | `aci.vehicle.getAllowedSpeed(vehicleID)` |
| Effective target speed | `aci.vehicle.getTargetSpeed(vehicleID)` |
| Raw target requested through ACI, or `None` | `aci.vehicle.getRequestedTargetSpeed(vehicleID)` |
| Tactical baseline speed | `aci.vehicle.getBaselineSpeed(vehicleID)` |

`getTargetSpeed()` is the current effective **ground-speed** target after
tactical and safety constraints. It never echoes an infeasible raw request.
For example, after `setTargetSpeed(vehicleID, 999)`, the effective target still
respects the active corridor, resource, separation, and vehicle envelope. Use
`getRequestedTargetSpeed()` only when the unfiltered ACI request is needed for
diagnostics.

`getHold()` reports exactly the state installed by `aci.vehicle.hold()`, so it
changes immediately when `hold()` or `resume()` is called. In contrast,
`getEffectiveHold()` reports whether the vehicle is currently held for *any*
reason, including controlled-junction sequencing, vertiport capacity, and a
closed downstream element.

## Energy

| Information | Python method |
| --- | --- |
| Accumulated energy | `aci.vehicle.getEnergyConsumption(vehicleID)` |
| State of charge, when modelled | `aci.vehicle.getSOC(vehicleID)` |
| Current power, when modelled | `aci.vehicle.getPower(vehicleID)` |
