from __future__ import annotations

import math

import numpy as np

from loft.config import settings
from loft.safety.saturation import (
    KIND_CEILING,
    KIND_FLOOR,
    report_saturation,
)
from loft.models import (
    EnvironmentSample,
    FeasibleMotion,
    MotionTarget,
    VehiclePerformanceState,
    VehicleState,
    get_vehicle_profile,
    normalize_vehicle_type,
)


class VehiclePerformanceModel:
    """
    Reduced-order drone performance model.

    The same profile data supports two model interfaces:

    * reference safety filtering before low-level control, where raw
      intent/guidance targets are clipped to an operationally admissible and
      nominally feasible command; and
    * reduced-order dynamics and energy accounting, where profile envelope
      parameters shape the simulated response and achieved air-relative speed,
      vertical speed, turn rate, and energy use are evaluated.

    Corridor speeds are operational ground-track references. Vehicle speed
    limits here are air-relative physical envelope values, so wind changes the
    relationship between a corridor speed intent and the airspeed command that
    reaches this filter.
    """

    def __init__(self, mass=None, payload=None, vehicle_type="quadrotor"):
        self.vehicle_type = normalize_vehicle_type(vehicle_type)
        profile = get_vehicle_profile(self.vehicle_type)
        perf = profile["performance"]
        mass = settings.active.performance.mass if mass is None else mass
        payload = (
            settings.active.performance.payload
            if payload is None
            else payload
        )

        self.state = VehiclePerformanceState(
            vehicle_type=self.vehicle_type,
            mass=float(perf.get("mass", mass)),
            payload=float(perf.get("payload", payload)),
        )
        self.state.battery_capacity = float(
            perf.get(
                "battery_capacity",
                settings.active.performance.battery_capacity,
            )
        )

        self.min_airspeed = float(
            perf.get(
                "min_airspeed",
                settings.active.performance.min_ground_speed,
            )
        )
        # A vehicle-dependent quantity is read from the vehicle. ``max_airspeed``
        # is an absolute profile key; ``max_speed_factor * cruise_speed`` is the
        # fallback for a profile that does not state one, and it is a RATIO of a
        # scenario knob, so lowering the scenario's cruise speed used to drag
        # the ceiling below the profile's own stall floor: at cruise_speed 5.0
        # the fixed_wing profile got max_airspeed 10.0 against min_airspeed
        # 12.0, and the reference filter then returned 10.0 for every request,
        # permanently below stall. The envelope is checked at construction so
        # that configuration is rejected instead of flown.
        declared_max = perf.get("max_airspeed", None)
        if declared_max in {None, ""}:
            self.max_airspeed = (
                float(
                    perf.get(
                        "max_speed_factor",
                        settings.active.performance.max_speed_factor,
                    )
                )
                * settings.active.vehicle.cruise_speed
            )
        else:
            self.max_airspeed = float(declared_max)
        if self.max_airspeed < self.min_airspeed:
            raise ValueError(
                f"vehicle type {self.vehicle_type!r} has an inverted airspeed "
                f"envelope: max_airspeed {self.max_airspeed:g} m/s is below "
                f"min_airspeed {self.min_airspeed:g} m/s. "
                + (
                    "max_airspeed is declared on the profile."
                    if declared_max not in {None, ""}
                    else "max_airspeed is derived as max_speed_factor "
                    f"({float(perf.get('max_speed_factor', settings.active.performance.max_speed_factor)):g}) "
                    f"x vehicle.cruise_speed "
                    f"({settings.active.vehicle.cruise_speed:g} m/s); raise "
                    "cruise_speed, raise max_speed_factor, or declare an "
                    "absolute max_airspeed on the profile."
                )
            )
        self.max_accel = float(
            perf.get("max_accel", settings.active.performance.max_accel)
        )
        self.max_decel = float(
            perf.get("max_decel", settings.active.performance.max_decel)
        )
        self.max_climb_rate = float(
            perf.get(
                "max_climb_rate",
                settings.active.performance.max_climb_rate,
            )
        )
        self.max_descent_rate = float(
            perf.get(
                "max_descent_rate",
                settings.active.performance.max_descent_rate,
            )
        )
        self.max_vertical_accel = float(
            perf.get(
                "max_vertical_accel",
                settings.active.performance.max_vertical_accel,
            )
        )
        self.max_turn_rate = np.deg2rad(
            float(
                perf.get(
                    "max_turn_rate",
                    settings.active.performance.max_turn_rate,
                )
            )
        )
        self.tau_speed_s = float(perf.get("speed_response_time_constant", 2.0))
        self.tau_vertical_s = float(perf.get("vertical_speed_response_time_constant", 2.0))
        self.hover_power = float(
            perf.get("hover_power", settings.active.performance.hover_power)
        )
        self.speed_power_c2 = float(
            perf.get(
                "quadratic_speed_power_coeff",
                settings.active.performance.quadratic_speed_power_coeff,
            )
        )
        self.speed_power_c3 = float(
            perf.get(
                "cubic_speed_power_coeff",
                settings.active.performance.cubic_speed_power_coeff,
            )
        )
        self.climb_power_coeff = float(
            perf.get(
                "climb_power_coeff",
                settings.active.performance.climb_power_coeff,
            )
        )
        self.turn_power_coeff = float(
            perf.get(
                "turn_power_coeff",
                settings.active.performance.turn_power_coeff,
            )
        )

    @property
    def total_energy_consumed(self):
        return self.state.total_energy_consumed

    @property
    def current_power(self):
        return self.state.current_power

    @property
    def soc(self):
        return self.state.soc

    def _surrogate_power(self, airspeed, vertical_speed, heading_rate, mode):
        mode_hover_power = self.hover_power
        if mode == "cruise":
            mode_hover_power *= 0.9
        elif mode == "descend":
            mode_hover_power *= 0.95

        return (
            mode_hover_power
            + self.speed_power_c2 * airspeed * airspeed
            + self.speed_power_c3 * airspeed * airspeed * airspeed
            + self.climb_power_coeff * max(vertical_speed, 0.0)
            + self.turn_power_coeff * abs(heading_rate) * airspeed
        )

    def filter_reference(
        self,
        target: MotionTarget,
        est_state: VehicleState,
        env_sample: EnvironmentSample,
    ) -> FeasibleMotion:
        """Apply the performance-aware safety/reference filter.

        The input ``target`` is a raw motion intent from strategic/tactical/
        contingency logic and guidance. This method constrains it with nominal
        vehicle-envelope parameters before the low-level tracking controller
        attempts to follow it. It answers: what command is the drone allowed to
        try to track?

        TODO: separate explicit operational ground-speed caps from
        air-relative vehicle speed limits. At present, the guidance layer
        converts corridor ground-track speed intent into an airspeed target
        using estimated wind, then this filter clips the air-relative command.
        """
        commanded_airspeed = min(self.max_airspeed, max(self.min_airspeed, target.target_airspeed))
        # The most consequential silent vehicle-command clamp in the stack.
        # ``min_airspeed`` overrides every zero-speed hold: a fixed-wing
        # profile (12 m/s) turns every FCFS stop-line, hard-separation and
        # queue hold into a 12 m/s command while the tactic layer, the waiting
        # accumulator and the FCFS invariant all still assume the hold took
        # effect.  ``max_airspeed`` is derived as a ratio of the scenario
        # cruise speed, so a slow-survey scenario can invert the envelope
        # (max < min) and the vehicle then cruises below its own stall speed.
        # Reported, not changed.
        if commanded_airspeed != target.target_airspeed:
            floored = target.target_airspeed < self.min_airspeed
            report_saturation(
                "performance.commanded_airspeed",
                kind=KIND_FLOOR if floored else KIND_CEILING,
                requested=target.target_airspeed,
                effective=commanded_airspeed,
                limit=self.min_airspeed if floored else self.max_airspeed,
                detail=(
                    "airspeed command raised to the profile's min_airspeed "
                    "(a commanded hold is not flown as a hold)"
                    if floored
                    else "airspeed command capped at the profile's max_airspeed"
                ),
            )
        commanded_vertical_speed = min(self.max_climb_rate, max(-self.max_descent_rate, target.target_vertical_speed))
        commanded_heading_rate = min(self.max_turn_rate, max(-self.max_turn_rate, target.target_heading_rate))

        power_required = self._surrogate_power(
            commanded_airspeed,
            commanded_vertical_speed,
            commanded_heading_rate,
            target.target_segment,
        )

        return FeasibleMotion(
            min_airspeed=self.min_airspeed,
            max_airspeed=self.max_airspeed,
            min_vertical_speed=-self.max_descent_rate,
            max_vertical_speed=self.max_climb_rate,
            max_accel=self.max_accel,
            max_decel=self.max_decel,
            max_vertical_accel_up=self.max_vertical_accel,
            max_vertical_accel_down=self.max_vertical_accel,
            max_turn_rate=self.max_turn_rate,
            commanded_airspeed=commanded_airspeed,
            commanded_heading_rate=commanded_heading_rate,
            commanded_vertical_speed=commanded_vertical_speed,
            speed_response_time_constant=self.tau_speed_s,
            vertical_speed_response_time_constant=self.tau_vertical_s,
            power_required=power_required,
        )

    def instantaneous_power(self, true_state: VehicleState) -> float:
        """
        Evaluate surrogate power from the realized motion state.

        Energy bookkeeping is based on the realized airspeed, vertical
        airspeed, and applied heading rate achieved after actuator uncertainty,
        tracking lag, wind, and dynamics integration. This is the
        dynamics/energy-accounting interface of the performance model,
        distinct from the upstream reference safety filter.
        """
        return self._surrogate_power(
            max(0.0, true_state.airspeed),
            true_state.vertical_speed_air,
            true_state.heading_rate,
            true_state.flight_mode,
        )

    def update_energy(self, dt: float, true_state: VehicleState, feasible_motion: FeasibleMotion):
        self.state.current_power = self.instantaneous_power(true_state)
        self.state.total_energy_consumed += self.state.current_power * dt
        usable_capacity = max(1.0, self.state.battery_capacity)
        self.state.soc = max(0.0, 1.0 - self.state.total_energy_consumed / usable_capacity)
        true_state.energy_j = max(0.0, usable_capacity - self.state.total_energy_consumed)
        return self.state.current_power
