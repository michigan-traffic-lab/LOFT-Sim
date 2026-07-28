---
layout: page
title: Vehicle Domain
permalink: /aci/vehicle-domain/
---

The vehicle domain represents each active execution instance. Public ACI uses
the general term **vehicle**, not the legacy term **drone**. A vehicle is
created from one confirmed request and reports that relationship through
`getRequestID()`.

## Reference Pages

- [Retrieve vehicle information](../vehicle-retrieval/)
- [Change vehicle state](../vehicle-state/)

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
