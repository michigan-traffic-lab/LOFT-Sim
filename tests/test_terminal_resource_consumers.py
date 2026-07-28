"""Contract tests for consumers of geometry-derived terminal resources."""

from __future__ import annotations

from types import SimpleNamespace

import pytest


class _Node:
    def __init__(self, node_id: str, *, pads: int = 2):
        self.node_id = node_id
        self.node_type = SimpleNamespace(name="VERTIPORT")
        self.pad_counts = pads
        self.vertiport_queue = []
        self.vertiport_slots = []

    @staticmethod
    def requires_access_control():
        return False


class _Zone:
    def __init__(self, role: str, node, start_dist: float, end_dist: float):
        self.role = role
        self.node = node
        self.start_dist = start_dist
        self.end_dist = end_dist

    @property
    def length(self):
        return self.end_dist - self.start_dist


class _Corridor:
    def __init__(self, origin, destination):
        self.corridor_id = "C1"
        self.start_node = origin
        self.end_node = destination
        self.length = 1000.0
        self.speed_mps = 10.0
        self.altitude = 500.0  # must not become an extra climb-time term
        self.corridor_type = "access_corridor"
        self.min_headway_m = 50.0
        self.reservation_buffer_s = None
        self.control_rule = None
        self.queue_gap_m = None
        self.departure_terminal_zone = _Zone("departure", origin, 0.0, 100.0)
        self.arrival_terminal_zone = _Zone("arrival", destination, 800.0, 1000.0)
        self.terminal_zones = [
            self.departure_terminal_zone,
            self.arrival_terminal_zone,
        ]

    def terminal_zone_for_node(self, node):
        return next((zone for zone in self.terminal_zones if zone.node is node), None)

    def terminal_zone_at(self, distance):
        return next(
            (
                zone
                for zone in self.terminal_zones
                if zone.start_dist <= distance <= zone.end_dist
            ),
            None,
        )


@pytest.fixture()
def terminal_corridor():
    origin = _Node("VP-A")
    destination = _Node("VP-B")
    return _Corridor(origin, destination)


def test_travel_time_maps_terminal_resources_to_local_zone_intervals(terminal_corridor):
    from loft.netops.travel_time import estimate_element_etas

    etas = estimate_element_etas(
        [terminal_corridor],
        departure_time_s=50.0,
        speed_profile=[{"corridor_id": "C1", "duration_s": 100.0}],
        include_vertiports=True,
    )

    assert [(eta.element_kind, eta.element_id) for eta in etas] == [
        ("vertiport", "vertiport:VP-A:pads"),
        ("corridor", "C1"),
        ("vertiport", "vertiport:VP-B:pads"),
    ]
    assert (etas[0].entry_time_s, etas[0].exit_time_s) == pytest.approx((50.0, 60.0))
    assert (etas[2].entry_time_s, etas[2].exit_time_s) == pytest.approx((130.0, 150.0))

    accelerating = estimate_element_etas(
        [terminal_corridor],
        departure_time_s=50.0,
        speed_profile=[{
            "corridor_id": "C1",
            "duration_s": 110.0,
            "points": [(0.0, 0.0), (100.0, 10.0), (1000.0, 10.0)],
        }],
        include_vertiports=True,
    )
    assert (accelerating[0].entry_time_s, accelerating[0].exit_time_s) == pytest.approx(
        (50.0, 70.0)
    )
    assert (accelerating[2].entry_time_s, accelerating[2].exit_time_s) == pytest.approx(
        (140.0, 160.0)
    )

    # Resource timing is geometry-derived and independent of a corridor label.
    terminal_corridor.corridor_type = "vertiport_interface"
    relabeled = estimate_element_etas(
        [terminal_corridor],
        departure_time_s=50.0,
        speed_profile=[{"corridor_id": "C1", "duration_s": 100.0}],
        include_vertiports=True,
    )
    assert relabeled == etas

    # Consumers never reconstruct a resource from the historical label.
    terminal_corridor.departure_terminal_zone = None
    terminal_corridor.arrival_terminal_zone = None
    terminal_corridor.terminal_zones = []
    without_derived_zones = estimate_element_etas(
        [terminal_corridor], departure_time_s=50.0, include_vertiports=True
    )
    assert [eta.element_kind for eta in without_derived_zones] == ["corridor"]


def test_real_corridor_terminal_zone_boundary_and_overlap_handoff():
    from loft.core.infrastructure import Corridor, Node, NodeType, TerminalZone

    origin = Node("VP-A", 0.0, 0.0, NodeType.VERTIPORT, z=0.0)
    destination = Node("VP-B", 1000.0, 0.0, NodeType.VERTIPORT, z=0.0)
    corridor = Corridor(
        "C-real",
        origin,
        destination,
        waypoints=[(0.0, 0.0, 0.0), (1000.0, 0.0, 0.0)],
        speed_mps=10.0,
    )
    departure = TerminalZone("departure", origin, 0.0, 600.0)
    arrival = TerminalZone("arrival", destination, 400.0, 1000.0)
    corridor.terminal_zones = [departure, arrival]

    assert corridor.terminal_zone_at(399.999) is departure
    assert corridor.terminal_zone_at(450.0) is departure
    assert corridor.terminal_zone_at(550.0) is arrival
    assert corridor.terminal_zone_at(600.0) is arrival
    assert corridor.terminal_zone_at(corridor.length) is arrival


def test_overlapping_terminal_zones_release_each_pad_resource_independently():
    from loft.core.agent import Drone
    from loft.core.infrastructure import Corridor, Node, NodeType, TerminalZone

    origin = Node("VP-A", 0.0, 0.0, NodeType.VERTIPORT, z=0.0)
    destination = Node("VP-B", 100.0, 0.0, NodeType.VERTIPORT, z=0.0)
    corridor = Corridor(
        "C-short",
        origin,
        destination,
        waypoints=[(0.0, 0.0, 0.0), (100.0, 0.0, 0.0)],
    )
    corridor.terminal_zones = [
        TerminalZone("departure", origin, 0.0, 70.0),
        TerminalZone("arrival", destination, 30.0, 100.0),
    ]

    class _Ops:
        def __init__(self):
            self.held = set()

        def request_vertiport_slot(self, node, _flight):
            self.held.add(node)
            return True

        def release_vertiport_slot(self, node, _flight):
            self.held.discard(node)

    drone = Drone.__new__(Drone)
    drone.ops = _Ops()
    drone._held_terminal_slots = {}
    drone.vertiport_hold = False
    drone.hold_reason = ""

    assert drone._request_vertiport_slot(origin, terminal_role="departure")
    assert drone._request_vertiport_slot(destination, terminal_role="arrival")
    assert drone._held_terminal_slots == {
        origin: "departure",
        destination: "arrival",
    }

    drone._release_terminal_slots_if_clear(corridor, 70.0)
    assert drone._held_terminal_slots == {destination: "arrival"}
    assert drone.ops.held == {destination}

    drone._release_terminal_slots_if_clear(corridor, 100.0, corridor_exited=True)
    assert not drone._held_terminal_slots
    assert not drone.ops.held


def test_same_vertiport_loop_promotes_departure_slot_to_arrival_role():
    from loft.core.agent import Drone
    from loft.core.infrastructure import Corridor, Node, NodeType, TerminalZone

    vertiport = Node("VP-loop", 0.0, 0.0, NodeType.VERTIPORT, z=0.0)
    midpoint = (100.0, 0.0, 20.0)
    corridor = Corridor(
        "C-loop",
        vertiport,
        vertiport,
        waypoints=[(0.0, 0.0, 0.0), midpoint, (0.0, 0.0, 0.0)],
    )
    corridor.terminal_zones = [
        TerminalZone("departure", vertiport, 0.0, 120.0),
        TerminalZone("arrival", vertiport, 80.0, corridor.length),
    ]

    class _Ops:
        def __init__(self):
            self.held = set()

        def request_vertiport_slot(self, node, _flight):
            self.held.add(node)
            return True

        def has_vertiport_slot(self, node, _flight):
            return node in self.held

        def release_vertiport_slot(self, node, _flight):
            self.held.discard(node)

    drone = Drone.__new__(Drone)
    drone.ops = _Ops()
    drone._held_terminal_slots = {}
    drone.vertiport_hold = False
    drone.hold_reason = ""

    assert drone._request_vertiport_slot(vertiport, terminal_role="departure")
    assert drone._request_vertiport_slot(vertiport, terminal_role="arrival")
    assert drone._held_terminal_slots[vertiport] == "arrival"

    # Clearing the departure interval must not release the promoted arrival
    # reservation merely because both zones reference the same node.
    drone._release_terminal_slots_if_clear(corridor, 120.0)
    assert drone._held_terminal_slots == {vertiport: "arrival"}

    drone._release_terminal_slots_if_clear(
        corridor,
        corridor.length,
        corridor_exited=True,
    )
    assert not drone._held_terminal_slots
    assert not drone.ops.held


def test_same_vertiport_disjoint_zones_release_then_reacquire():
    from loft.core.agent import Drone
    from loft.core.infrastructure import Corridor, Node, NodeType, TerminalZone

    vertiport = Node("VP-loop", 0.0, 0.0, NodeType.VERTIPORT, z=0.0)
    corridor = Corridor(
        "C-loop-long",
        vertiport,
        vertiport,
        waypoints=[
            (0.0, 0.0, 0.0),
            (100.0, 0.0, 20.0),
            (0.0, 0.0, 0.0),
        ],
    )
    corridor.terminal_zones = [
        TerminalZone("departure", vertiport, 0.0, 20.0),
        TerminalZone("arrival", vertiport, 180.0, corridor.length),
    ]

    class _Ops:
        def __init__(self):
            self.held = set()

        def request_vertiport_slot(self, node, _flight):
            self.held.add(node)
            return True

        def has_vertiport_slot(self, node, _flight):
            return node in self.held

        def release_vertiport_slot(self, node, _flight):
            self.held.discard(node)

    drone = Drone.__new__(Drone)
    drone.ops = _Ops()
    drone.path_corridors = [corridor]
    drone.current_corridor_idx = 0
    drone.dynamics = SimpleNamespace(
        true_state=SimpleNamespace(dist_on_path=0.0),
    )
    drone.performance = SimpleNamespace(max_decel=3.0)
    drone._held_terminal_slots = {}
    drone.vertiport_hold = False
    drone.hold_reason = ""

    assert drone._request_vertiport_slot(vertiport, terminal_role="departure")
    estimate = SimpleNamespace(dist_on_path=0.0, along_path_speed=5.0)
    drone._terminal_capacity_decision(estimate, corridor)
    assert drone._held_terminal_slots[vertiport] == "departure"

    drone._release_terminal_slots_if_clear(corridor, 20.0)
    assert not drone._held_terminal_slots
    assert not drone.ops.held

    drone.dynamics.true_state.dist_on_path = 175.0
    estimate.dist_on_path = 175.0
    drone._terminal_capacity_decision(estimate, corridor)
    assert drone._held_terminal_slots == {vertiport: "arrival"}
    assert drone.ops.held == {vertiport}


def test_route_rejects_interior_vertiport_instead_of_disagreeing_on_resources():
    from loft.core.infrastructure import Corridor, Node, NodeType
    from loft.core.network import Route
    from loft.mission.planner import MissionPlanner

    origin = Node("VP-A", 0.0, 0.0, NodeType.VERTIPORT, z=0.0)
    stop = Node("VP-stop", 100.0, 0.0, NodeType.VERTIPORT, z=0.0)
    destination = Node("VP-B", 200.0, 0.0, NodeType.VERTIPORT, z=0.0)
    first = Corridor("C1", origin, stop)
    second = Corridor("C2", stop, destination)

    with pytest.raises(ValueError, match="interior vertiport"):
        Route("multi-stop", [first, second])
    with pytest.raises(ValueError, match="interior vertiport"):
        MissionPlanner().build_plan(origin, destination, [first, second])


def test_route_and_mission_reject_disconnected_corridor_chains():
    from loft.core.infrastructure import Corridor, Node, NodeType
    from loft.core.network import Route
    from loft.mission.planner import MissionPlanner

    a = Node("A", 0.0, 0.0, NodeType.VERTIPORT, z=0.0)
    b = Node("B", 100.0, 0.0, NodeType.WAYPOINT, z=0.0)
    c = Node("C", 200.0, 0.0, NodeType.WAYPOINT, z=0.0)
    d = Node("D", 300.0, 0.0, NodeType.VERTIPORT, z=0.0)
    first = Corridor("C1", a, b)
    disconnected = Corridor("C2", c, d)

    with pytest.raises(ValueError, match="consecutive head-to-tail"):
        Route("broken", [first, disconnected])
    with pytest.raises(ValueError, match="consecutive head-to-tail"):
        MissionPlanner().build_plan(a, d, [first, disconnected])


def test_preflight_reserves_climb_limited_interface_traversal(terminal_corridor):
    from loft.mission.preflight_scheduler import Preflight4DScheduler

    scheduler = Preflight4DScheduler(
        None,
        [],
        node_separation_time_s=0.0,
    )
    reservations = scheduler._route_reservations(
        [terminal_corridor],
        departure_time_s=0.0,
        speed_profile=[{"corridor_id": "C1", "duration_s": 100.0}],
    )
    pad_reservations = [
        reservation
        for reservation in reservations
        if reservation["resource"].startswith("vertiport:")
    ]

    assert [reservation["resource"] for reservation in pad_reservations] == [
        "vertiport:VP-A:pads",
        "vertiport:VP-B:pads",
    ]
    # The pad hold covers the climb-limited traversal of the whole interface
    # corridor: max(length/speed, altitude/vertical-rate) = max(1000/10,
    # 500/3) = 166.67 s, longer than the nominal-speed plan (100 s).
    # Departures occupy from corridor entry; arrivals occupy the traversal
    # tail, ending at the realistic (climb-limited) landing time.
    hold_s = 500.0 / 3.0
    assert [
        (reservation["start_s"], reservation["end_s"])
        for reservation in pad_reservations
    ] == pytest.approx([(0.0, hold_s), (0.0, hold_s)])
    assert [reservation["terminal_role"] for reservation in pad_reservations] == [
        "departure",
        "arrival",
    ]


def test_preflight_merges_same_node_overlapping_terminal_roles():
    from loft.core.infrastructure import Corridor, Node, NodeType, TerminalZone
    from loft.mission.preflight_scheduler import Preflight4DScheduler

    vertiport = Node(
        "VP-loop",
        0.0,
        0.0,
        NodeType.VERTIPORT,
        z=0.0,
        pad_counts=1,
    )
    corridor = Corridor(
        "C-loop",
        vertiport,
        vertiport,
        waypoints=[(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (0.0, 0.0, 0.0)],
        speed_mps=10.0,
    )
    corridor.terminal_zones = [
        TerminalZone("departure", vertiport, 0.0, 120.0),
        TerminalZone("arrival", vertiport, 80.0, 200.0),
    ]
    scheduler = Preflight4DScheduler(None, [], node_separation_time_s=0.0)

    reservations = scheduler._route_reservations(
        [corridor],
        departure_time_s=0.0,
        speed_profile=[{"corridor_id": "C-loop", "duration_s": 20.0}],
    )
    pad_reservations = [
        item for item in reservations if item["resource"] == "vertiport:VP-loop:pads"
    ]

    assert len(pad_reservations) == 1
    assert pad_reservations[0]["terminal_role"] == "arrival+departure"
    assert (pad_reservations[0]["start_s"], pad_reservations[0]["end_s"]) == (0.0, 20.0)
    assert scheduler._is_feasible(reservations)


def test_dcb_capacity_uses_climb_limited_interface_hold(terminal_corridor):
    from loft.netops.dcb import (
        DemandCapacityBalancingPolicy,
        vertiport_capacity_per_hour,
        vertiport_movement_hold_s,
    )

    network = SimpleNamespace(
        corridors={terminal_corridor.corridor_id: terminal_corridor},
        nodes={
            terminal_corridor.start_node.node_id: terminal_corridor.start_node,
            terminal_corridor.end_node.node_id: terminal_corridor.end_node,
        },
    )
    origin = terminal_corridor.start_node
    # Hold = climb-limited traversal of the adjacent interface corridor:
    # max(length/speed, altitude/vertical-rate) = max(100 s, 166.67 s).
    # This is the shared single source of truth with the 4D pad
    # reservations; zone sub-lengths no longer set the pad service time.
    hold_s = 500.0 / 3.0
    pads = origin.pad_counts
    assert vertiport_movement_hold_s(origin, network) == pytest.approx(hold_s)
    assert vertiport_capacity_per_hour(origin, network) == pytest.approx(
        pads * 3600.0 / hold_s
    )

    policy = DemandCapacityBalancingPolicy({"dcb_capacity_per_hour": "svc0.5"})
    policy.bind_network(network)
    # svc scales the terminal node resource but not the whole adjacent corridor.
    assert policy._capacity_cache["C1"] == pytest.approx(720.0)
    assert policy._capacity_cache["vertiport:VP-A:pads"] == pytest.approx(
        0.5 * pads * 3600.0 / hold_s
    )

    # The corridor type tag is irrelevant; zone-to-node linkage decides.
    terminal_corridor.corridor_type = "vertiport_interface"
    assert vertiport_movement_hold_s(origin, network) == pytest.approx(hold_s)

    # The aggregate envelope averages over the node's adjacent interfaces
    # (mixed departure/arrival flow); a second zone on the SAME corridor
    # contributes the same corridor-level hold, leaving the mean unchanged.
    terminal_corridor.terminal_zones.append(
        _Zone("arrival", origin, 500.0, 700.0)
    )
    assert vertiport_movement_hold_s(origin, network) == pytest.approx(hold_s)


def test_operational_input_reports_the_active_shared_terminal_resource(terminal_corridor):
    from loft.netops.ops_interface import OperationToExecutionInterface

    flight = SimpleNamespace(
        path_corridors=[terminal_corridor],
        estimator=SimpleNamespace(estimated_state=SimpleNamespace(dist_on_path=50.0)),
        dynamics=SimpleNamespace(true_state=SimpleNamespace(dist_on_path=50.0)),
    )
    terminal_corridor.start_node.vertiport_slots = [flight]

    class _Elements:
        @staticmethod
        def has_vertiport_slot(node, candidate):
            return candidate in node.vertiport_slots

    op_input = OperationToExecutionInterface(_Elements()).operational_input(
        flight, terminal_corridor
    )

    assert op_input["active_terminal_resource_id"] == "vertiport:VP-A:pads"
    assert op_input["terminal_slot"] == "granted"
    assert op_input["active_terminal_zone"] == {
        "role": "departure",
        "node_id": "VP-A",
        "resource_id": "vertiport:VP-A:pads",
        "start_dist_m": 0.0,
        "end_dist_m": 100.0,
        "capacity": 2,
    }

    flight.estimator.estimated_state.dist_on_path = 700.0
    terminal_corridor.start_node.vertiport_slots = []
    terminal_corridor.end_node.vertiport_queue = [flight]
    approaching = OperationToExecutionInterface(_Elements()).operational_input(
        flight, terminal_corridor
    )
    assert approaching["active_terminal_zone"] is None
    assert approaching["upcoming_terminal_resource_id"] == "vertiport:VP-B:pads"
    assert approaching["terminal_resource_id"] == "vertiport:VP-B:pads"
    assert approaching["distance_to_terminal_zone_m"] == pytest.approx(100.0)
    assert approaching["terminal_slot"] == "queued"
