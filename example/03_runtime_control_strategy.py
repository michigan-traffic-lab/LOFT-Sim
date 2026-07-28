"""Runtime control example: modify resources and environment through ACI."""

from __future__ import annotations

from common import aci, close, print_metrics, start_headless, submit_example_request


def main() -> None:
    start_headless()
    try:
        first = submit_example_request(priority_class="control_demo", priority_rank=2)
        second = submit_example_request(
            departure_time_s=5.0,
            priority_class="control_demo",
            priority_rank=1,
        )
        print(f"Submitted requests: {first['request_id']}, {second['request_id']}")
        aci.simulationStep()

        snapshot = aci.simulation.getSnapshot()
        vehicle_id = snapshot["vehicles"][0]["id"]
        route = snapshot["vehicles"][0]["route"]
        controlled_corridor = route[0]
        print(f"Controlling corridor: {controlled_corridor}")

        print(aci.vehicle.setTargetSpeed(vehicle_id, 8.0))
        print(aci.vehicle.setTargetHeadway(vehicle_id, 120.0))
        print(aci.corridor.setSpeedRestriction(controlled_corridor, 8.0))
        print(aci.corridor.close(controlled_corridor, duration_s=15.0, reason="example_capacity_drop"))
        print(
            aci.environment.setOverride(
                mean_wind_x_mps=5.0,
                mean_wind_y_mps=1.5,
                base_comm_quality=0.75,
            )
        )

        for step_index in range(90):
            aci.simulationStep()
            if step_index % 30 == 0:
                corridor = aci.corridor.getSnapshot(controlled_corridor)
                print_metrics(f"step {step_index:02d}")
                print(
                    f"  corridor closed={corridor['closed']} "
                    f"speed={corridor['speed_limit_mps']} "
                    f"rule={corridor['tactical_rule']}"
                )

        print("Latest intervention results:")
        for row in aci.simulation.getStatistics().items():
            print(f"  {row[0]}: {row[1]}")
    finally:
        close()


if __name__ == "__main__":
    main()

