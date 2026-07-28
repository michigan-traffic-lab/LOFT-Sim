---
layout: page
title: Vehicle Domain — Change State
permalink: /aci/vehicle-state/
---

[Vehicle domain overview](../vehicle-domain/) · [Retrieve vehicle information](../vehicle-retrieval/)

## Motion Commands

| Command | Python method |
| --- | --- |
| Hold an active vehicle | `aci.vehicle.hold(vehicleID, reason="aci")` |
| Resume from an ACI hold | `aci.vehicle.resume(vehicleID)` |
| Set a persistent target-speed override | `aci.vehicle.setTargetSpeed(vehicleID, speed_mps)` |
| Linearly transition from the current ground speed to a target, then restore tactical control | `aci.vehicle.slowDown(vehicleID, speed_mps, duration_s)` |
| Restore tactical-model speed selection | `aci.vehicle.clearTargetSpeed(vehicleID)` |
| Set a target distance headway | `aci.vehicle.setTargetHeadway(vehicleID, headway_m)` |
| Restore the tactical-model headway | `aci.vehicle.clearTargetHeadway(vehicleID)` |

Speed and headway targets remain subordinate to hard dynamic and safety
constraints. `resume()` clears an ACI hold; it does not confirm or release the
request that originally created the vehicle.

`slowDown()` requires a finite `duration_s > 0`. During that interval its raw
ACI request is linearly interpolated from the vehicle's ground speed when the
command is issued to `speed_mps`. Every point on the transition remains
subject to tactical/resource safety limits. At the end instant the temporary
command expires and the tactical model resumes speed selection; use
`setTargetSpeed()` when the final target should remain in force.

## Route Commands

| Command | Python method |
| --- | --- |
| Replace the remaining route with a supplied connected route | `aci.vehicle.setRoute(vehicleID, corridorIDs)` |
| Recalculate a valid route to the current destination | `aci.vehicle.reroute(vehicleID)` |
| Change destination and calculate a route | `aci.vehicle.changeDestination(vehicleID, destination)` |
| Divert to a specified vertiport | `aci.vehicle.divert(vehicleID, vertiportID)` |

Use `setRoute()` separately when a diversion requires an explicit route. The
current corridor must be the first supplied corridor, every future corridor
must be open and compatible with the Vehicle, and the route must end at the
current destination. Only `changeDestination()` or `divert()` changes that
destination. Invalid route commands fail explicitly rather than silently
moving the Vehicle or rewriting its position.

## Intentionally Unsupported Controls

ACI does not expose commands that teleport a vehicle, disable safety checking,
rewrite its previous speed, mutate physical vehicle properties, or set
arbitrary implementation parameters. New controls should be added as typed
methods with defined units, validation, lifetime, and clearing semantics.
