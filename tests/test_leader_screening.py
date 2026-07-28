"""Unit tests for leader-candidate pre-screening in AirspaceUnitTactic.

The screening is a performance mechanism: it must never change WHICH vehicle
is selected as the immediate leader when perception is clean. These tests use
perfect-perception stubs so the screened search must agree with an exhaustive
search over all corridor-mates.
"""

import types

from loft.tactics.corridor import CorridorTactic


class _State:
    def __init__(self, dist):
        self.dist_on_path = float(dist)
        self.groundspeed = 10.0
        self.speed = 10.0


class _StubDrone:
    def __init__(self, dist):
        self.dynamics = types.SimpleNamespace(true_state=_State(dist))
        self.estimator = types.SimpleNamespace(estimated_state=_State(dist))
        self.state = "CRUISE"

    def get_traffic_awareness_state(self, target, query_time, current_corridor=None):
        # Perfect perception: perceived state == true state.
        return target.dynamics.true_state


class _StubCorridor:
    def __init__(self, drones):
        self.active_drones = list(drones)


def _leader_of(ego, others):
    corridor = _StubCorridor([ego, *others])
    tactic = CorridorTactic(model="newell")
    leader, gap, state = tactic._find_closest_leader(ego, corridor, query_time=100.0)
    return leader, gap


def test_finds_immediate_leader_among_many_ahead():
    ego = _StubDrone(1000.0)
    others = [_StubDrone(d) for d in (1500.0, 1200.0, 1050.0, 1300.0, 2000.0)]
    leader, gap = _leader_of(ego, others)
    assert leader is others[2]
    assert abs(gap - 50.0) < 1e-9


def test_followers_behind_do_not_displace_the_leader():
    # Several vehicles close behind must not crowd the true leader out of
    # the candidate set (the original screening-defect scenario).
    ego = _StubDrone(1000.0)
    behind = [_StubDrone(d) for d in (990.0, 980.0, 970.0, 960.0)]
    leader_drone = _StubDrone(1080.0)
    leader, gap = _leader_of(ego, [*behind, leader_drone])
    assert leader is leader_drone
    assert abs(gap - 80.0) < 1e-9


def test_no_leader_when_alone_or_all_behind():
    ego = _StubDrone(1000.0)
    leader, gap = _leader_of(ego, [])
    assert leader is None and gap == float("inf")

    behind = [_StubDrone(d) for d in (900.0, 800.0)]
    leader, gap = _leader_of(ego, behind)
    assert leader is None


def test_completed_vehicles_are_ignored():
    ego = _StubDrone(1000.0)
    done = _StubDrone(1010.0)
    done.state = "COMPLETED"
    ahead = _StubDrone(1100.0)
    leader, gap = _leader_of(ego, [done, ahead])
    assert leader is ahead
