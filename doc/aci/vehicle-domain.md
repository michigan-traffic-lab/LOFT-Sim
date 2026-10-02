---
layout: page
title: Vehicle Domain
permalink: /aci/vehicle-domain/
---

The vehicle domain represents each active execution instance. Public ACI uses
the general term **vehicle**, not the legacy term **drone**. A vehicle is
created from one confirmed request and reports that relationship through
`getRequestID()`.

## Command Scope

Vehicle commands are runtime overrides layered on top of the active tactical
model. They are constrained by vehicle dynamics, valid 3D routes, separation
logic, closures, and hard safety rules. A target-speed command therefore asks
the tactical executor to use that target when feasible; it is not permission
to violate a safety constraint.

There is no `vehicle.release()` command. Request confirmation controls
admission; the simulator performs release when the accepted request and its
resources are ready. `vehicle.resume(vehicleID)` means resume a vehicle that
ACI previously held.

## Retrieve Information

### Lists and General State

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

### Motion and Position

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

### Route and Network Position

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

### Timing and Nearby Traffic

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

### Energy

| Information | Python method |
| --- | --- |
| Accumulated energy | `aci.vehicle.getEnergyConsumption(vehicleID)` |
| State of charge, when modelled | `aci.vehicle.getSOC(vehicleID)` |
| Current power, when modelled | `aci.vehicle.getPower(vehicleID)` |

## Change State

### Motion Commands

| Command | Python method |
| --- | --- |
| Hold an active vehicle | `aci.vehicle.hold(vehicleID, reason="aci")` |
| Resume from an ACI hold | `aci.vehicle.resume(vehicleID)` |
| Set a persistent target-speed override | `aci.vehicle.setTargetSpeed(vehicleID, speed)` |
| Linearly transition from the current ground speed to a target, then restore tactical control | `aci.vehicle.slowDown(vehicleID, speed, duration)` |
| Restore tactical-model speed selection | `aci.vehicle.clearTargetSpeed(vehicleID)` |
| Set a target distance headway | `aci.vehicle.setTargetHeadway(vehicleID, headway)` |
| Restore the tactical-model headway | `aci.vehicle.clearTargetHeadway(vehicleID)` |

Speed and headway targets remain subordinate to hard dynamic and safety
constraints. `resume()` clears an ACI hold; it does not confirm or release the
request that originally created the vehicle.

`slowDown()` requires a finite `duration > 0`. During that interval its raw
ACI request is linearly interpolated from the vehicle's ground speed when the
command is issued to `speed`. Every point on the transition remains subject to
tactical/resource safety limits. At the end instant the temporary command
expires and the tactical model resumes speed selection; use
`setTargetSpeed()` when the final target should remain in force.

### Route Commands

| Command | Python method |
| --- | --- |
| Replace the remaining route with a supplied connected route | `aci.vehicle.setRoute(vehicleID, corridorIDs)` |
| Recalculate a valid route to the current destination | `aci.vehicle.reroute(vehicleID)` |
| Change destination and calculate a route | `aci.vehicle.changeDestination(vehicleID, destination)` |
| Divert to a specified vertiport | `aci.vehicle.divert(vehicleID, vertiportID)` |

Use `setRoute()` separately when a diversion requires an explicit route. The
current corridor must be the first supplied corridor, every future corridor
must be open and compatible with the vehicle, and the route must end at the
current destination. Only `changeDestination()` or `divert()` changes that
destination. Every route command is validated and planned before the vehicle
is touched: an invalid or unroutable `setRoute()`, `reroute()`,
`changeDestination()`, or `divert()` raises `ACIException` and leaves the
vehicle's route, destination, and held resources exactly as they were, so
`getRoute()` and `getDestination()` still report the previous route.

### Intentionally Unsupported Controls

ACI does not expose commands that teleport a vehicle, disable safety checking,
rewrite its previous speed, mutate physical vehicle properties, or set
arbitrary implementation parameters. New controls should be added as typed
methods with defined units, validation, lifetime, and clearing semantics.
