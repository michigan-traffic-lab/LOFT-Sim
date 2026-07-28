---
layout: page
title: Vehicle Profile Configuration
permalink: /configuration/vehicle-profile-config/
---

## Purpose

An optional vehicle profile configuration file defines the vehicle types available to a simulation. It is referenced from `example/scenarios/default/config/simulation_config.xml` through `vehicle.profile_file`:

```xml
<vehicle>
  <type>cargo_tiltrotor</type>
  <profile_file>example/scenarios/default/config/vehicle_profiles.example.xml</profile_file>
</vehicle>
```

The file can partially override built-in profiles or define new vehicle types. Built-in profiles are `quadrotor`, `fixed_wing`, and `hybrid`.

## File Structure

The XML form uses a `<vehicle_profiles>` root and one child element per profile name:

```xml
<vehicle_profiles>
  <quadrotor>
    <performance>
      <mass_kg>12.0</mass_kg>
      <payload_kg>1.5</payload_kg>
    </performance>
  </quadrotor>

  <cargo_tiltrotor>
    <label>Cargo Tiltrotor</label>
    <performance>
      <!-- complete performance block required for a new profile -->
    </performance>
    <dynamics>
      <!-- complete dynamics block required for a new profile -->
    </dynamics>
  </cargo_tiltrotor>
</vehicle_profiles>
```

The JSON form uses the same structure as a mapping from profile names to profile dictionaries.

## Override Rules

Existing profiles can be partially overridden. For example, defining only `quadrotor.performance.mass_kg` keeps every other quadrotor parameter at the built-in default.

New profile names must define complete `performance` and `dynamics` blocks. This ensures the simulator can construct the performance envelope, energy model, and 6-DOF true-state dynamics model for the new type.

## Required Performance Parameters

| Key group | Required keys |
| --- | --- |
| Mass and energy | `mass_kg`, `payload_kg`, `battery_capacity_j` |
| Speed envelope | `min_airspeed_mps`, `max_speed_factor`, `max_accel_mps2`, `max_decel_mps2`, `max_climb_rate_mps`, `max_descent_rate_mps`, `max_vertical_accel_mps2`, `max_turn_rate_degps` |
| Response and power | `speed_response_time_constant_s`, `vertical_speed_response_time_constant_s`, `hover_power_w`, `quadratic_speed_power_coeff`, `cubic_speed_power_coeff`, `climb_power_coeff`, `turn_power_coeff` |

## Required Dynamics Parameters

| Key group | Required keys |
| --- | --- |
| Rigid-body parameters | `inertia_xx_kgm2`, `inertia_yy_kgm2`, `inertia_zz_kgm2`, `reference_area_m2` |
| Aerodynamics and response | `drag_coefficient_x`, `drag_coefficient_y`, `drag_coefficient_z`, `max_control_accel_mps2`, `attitude_time_constant_s`, `attitude_damping_ratio`, `max_roll_deg`, `max_pitch_deg`, `max_body_rate_degps` |

## Complete Example

The repository includes `example/scenarios/default/config/vehicle_profiles.example.xml`, which demonstrates both a partial `quadrotor` override and a complete custom `cargo_tiltrotor` profile. To activate it, set:

```xml
<vehicle>
  <type>cargo_tiltrotor</type>
  <profile_file>example/scenarios/default/config/vehicle_profiles.example.xml</profile_file>
</vehicle>
```

Corridor-level `vehicle_access` tags can reference either built-in or custom profile names:

```text
vehicle_access=quadrotor,cargo_tiltrotor
```
