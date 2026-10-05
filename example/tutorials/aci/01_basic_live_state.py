"""Minimal ACI example: submit a request, step, and query live state."""

from __future__ import annotations

from common import aci, close, print_metrics, start_headless, submit_example_request


def main() -> None:
    start_headless()
    try:
        print("Resolved configuration:")
        print(aci.simulation.getResolvedConfiguration()["operation_strategy"])

        result = submit_example_request(priority_class="basic_demo", priority_rank=1)
        request_id = result["request_id"]
        print(f"Submitted request: {request_id}")
        print(f"Effective decision: {aci.request.getEffectiveDecision(request_id)}")

        for step_index in range(30):
            aci.simulationStep()
            if step_index % 10 == 0:
                print_metrics(f"step {step_index:02d}")

        snapshot = aci.simulation.getSnapshot()
        print(f"Snapshot keys: {sorted(snapshot.keys())}")
        for vehicle in snapshot["vehicles"]:
            print(
                "Vehicle "
                f"{vehicle['id']}: request={vehicle['request_id']}, "
                f"state={vehicle['state']}, speed={vehicle['speed']:.2f} m/s, "
                f"corridor={vehicle['current_corridor_id']}"
            )

        # The same vehicle through the typed Vehicle domain.
        for vehicle_id in aci.vehicle.getIDList():
            print(
                f"aci.vehicle {vehicle_id}: "
                f"phase={aci.vehicle.getFlightPhase(vehicle_id)}, "
                f"speed={aci.vehicle.getSpeed(vehicle_id):.2f} m/s, "
                f"route={aci.vehicle.getRoute(vehicle_id)}"
            )
    finally:
        close()


if __name__ == "__main__":
    main()

