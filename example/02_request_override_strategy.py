"""Runtime strategic override example using the ACI Request domain."""

from __future__ import annotations

from dataclasses import dataclass

from common import aci, choose_od_pair, close, print_metrics, start_headless


@dataclass
class FlightRequest:
    request_id: str
    priority_class: str
    priority_rank: int
    desired_departure_s: float
    vehicle_type: str | None = None


class PriorityFirstAdmissionStrategy:
    """Toy strategic controller: confirm priority requests before regular ones."""

    def __init__(self, requests: list[FlightRequest]):
        self.requests = sorted(
            requests,
            key=lambda item: (-item.priority_rank, item.desired_departure_s, item.request_id),
        )

    def apply(self) -> list[str]:
        origin, destination = choose_od_pair()
        submitted = []
        for index, request in enumerate(self.requests):
            result = aci.request.submit(
                origin,
                destination,
                requested_departure_time_s=request.desired_departure_s,
                priority_class=request.priority_class,
                priority_rank=request.priority_rank,
                vehicle_type=request.vehicle_type,
            )
            request_id = result["request_id"]
            if request.priority_rank > 0:
                decision = aci.request.confirm(request_id)
            else:
                decision = aci.request.delay(request_id, delay_s=10.0 + 5.0 * index)
            submitted.append(request_id)
            print(
                f"decide {request.request_id}: request={request_id} "
                f"action={decision['request']['effective_decision']['action']}"
            )
        return submitted


def main() -> None:
    start_headless()
    try:
        requests = [
            FlightRequest("regular-1", "regular", 0, 0.0, "quadrotor"),
            FlightRequest("medical-1", "medical", 10, 2.0, "hybrid"),
            FlightRequest("regular-2", "regular", 0, 4.0, "quadrotor"),
            FlightRequest("priority-1", "inspection", 4, 6.0, "quadrotor"),
        ]
        PriorityFirstAdmissionStrategy(requests).apply()

        for step_index in range(80):
            aci.simulationStep()
            if step_index % 20 == 0:
                print_metrics(f"step {step_index:02d}")

        print("Final statistics:")
        print(aci.simulation.getStatistics())
    finally:
        close()


if __name__ == "__main__":
    main()
