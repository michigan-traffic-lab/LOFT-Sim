---
layout: page
title: Environment Domain
permalink: /aci/environment-domain/
---

The environment domain provides the environmental and CNS conditions needed by
a runtime controller. It does not replace the configured environment model.

## Retrieve Information

| Information | Python method |
| --- | --- |
| Effective runtime environment state | `aci.environment.getSnapshot()` |
| Conditions at a 3D location and time | `aci.environment.getSample(x, y, z, time_s=None, vicinity_density_veh_per_km=0.0)` |

Samples may include wind, air density, temperature, navigation quality, and
communication quality, depending on the active environment model.

## Change State

| Command | Python method |
| --- | --- |
| Override supported runtime environment/CNS inputs | `aci.environment.setOverride(...)` |
| Return selected or all values to the configured model | `aci.environment.clearOverride(*parameter_names)` |

`setOverride()` accepts only these explicit keyword arguments:

| Keyword | Unit/range |
| --- | --- |
| `mean_wind_x`, `mean_wind_y` | m/s |
| `gust_amplitude_x`, `gust_amplitude_y` | nonnegative m/s |
| `gust_frequency` | nonnegative Hz |
| `base_temperature` | degrees Celsius, not below absolute zero |
| `base_density` | positive kg/m3 |
| `base_nav_quality`, `base_comm_quality`, `base_visibility_quality` | dimensionless quality in `[0, 1]` |

At least one keyword is required. Unknown keys are rejected by the Python
signature rather than stored as arbitrary parameters. Physical and safety
constraints continue to use the resulting effective conditions.
