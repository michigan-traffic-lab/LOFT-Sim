"""Execution-level coverage for tactical rule precedence.

The network objects in these tests intentionally omit local rules.  This is
the normal v2 input shape: Operation Strategy, not the static network, owns
operational policy.  The selected module default must therefore reach the
vehicle tactic unchanged.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from loft.core.infrastructure import Corridor, Node, NodeType
from loft.tactics.corridor import CorridorTactic
from loft.tactics.intersection import IntersectionTactic
from loft.tactics.vertiport import VertiportTactic


def _corridor(*, end_type=NodeType.WAYPOINT, control_rule=None):
    start = Node("S", 0.0, 0.0, NodeType.WAYPOINT, z=50.0)
    end = Node(
        "E",
        1000.0,
        0.0,
        end_type,
        z=50.0,
        access_controlled=end_type == NodeType.INTERSECTION,
    )
    corridor = Corridor(
        "C",
        start,
        end,
        waypoints=[(0.0, 0.0, 50.0), (1000.0, 0.0, 50.0)],
        speed_mps=12.0,
        control_rule=control_rule,
        min_headway_m=1.0,
        queue_gap_m=1.0,
    )
    return corridor, start, end


def _state(*, distance=0.0, speed=8.0):
    return SimpleNamespace(
        dist_on_path=float(distance),
        along_path_speed=float(speed),
        groundspeed=float(speed),
        speed=float(speed),
    )


def _vehicle(corridor, state):
    return SimpleNamespace(
        current_corridor_idx=0,
        path_corridors=[corridor],
        aci_target_headway_m=None,
        tactical_cfg={},
        dynamics=SimpleNamespace(true_state=state),
        performance=SimpleNamespace(max_decel=3.0),
    )


def _following_context(corridor, *, rules=None):
    return {
        "corridor": corridor,
        "intent": SimpleNamespace(nominal_ground_speed_ref=12.0),
        "operational_input": dict(rules or {}),
    }


def test_global_idm_executes_when_corridor_has_no_local_rule(monkeypatch):
    corridor, _start, _end = _corridor()
    assert corridor.control_rule is None
    state = _state()
    vehicle = _vehicle(corridor, state)
    tactic = CorridorTactic(model="idm")
    leader_state = _state(distance=500.0)
    selected = []

    monkeypatch.setattr(
        tactic,
        "_find_closest_leader",
        lambda *_args: (object(), 500.0, leader_state),
    )

    def idm(*_args, **_kwargs):
        selected.append("idm")
        return 7.5

    monkeypatch.setattr(tactic, "_idm_speed_ref", idm)
    decision = tactic.compute_speed_intent(
        1.0,
        vehicle,
        state,
        _following_context(corridor, rules={"control_rule": None}),
        0.0,
    )

    assert selected == ["idm"]
    assert decision.along_speed_ref == pytest.approx(7.5)


def test_global_constant_speed_executes_and_local_corridor_rule_still_wins(monkeypatch):
    corridor, _start, _end = _corridor()
    state = _state()
    vehicle = _vehicle(corridor, state)
    constant_speed = CorridorTactic(model="constant_speed")
    monkeypatch.setattr(
        constant_speed,
        "_find_closest_leader",
        lambda *_args: pytest.fail("constant_speed must not invoke a following model"),
    )
    decision = constant_speed.compute_speed_intent(
        1.0,
        vehicle,
        state,
        _following_context(corridor, rules={"control_rule": None}),
        0.0,
    )
    assert decision.along_speed_ref == pytest.approx(12.0)

    # Element/class defaults are represented by the same resolved local
    # attribute and take precedence over the tactical module default.
    corridor.control_rule = "newell"
    selected = []
    local_override = CorridorTactic(model="constant_speed")
    monkeypatch.setattr(
        local_override,
        "_find_closest_leader",
        lambda *_args: (object(), 500.0, _state(distance=500.0)),
    )

    def newell(*_args, **_kwargs):
        selected.append("newell")
        return 6.0

    monkeypatch.setattr(local_override, "_newell_speed_ref", newell)
    local_decision = local_override.compute_speed_intent(
        1.0,
        vehicle,
        state,
        _following_context(corridor, rules={"control_rule": corridor.control_rule}),
        0.0,
    )
    assert selected == ["newell"]
    assert local_decision.along_speed_ref == pytest.approx(6.0)


def test_global_uncontrolled_intersection_executes_until_local_fcfs_override():
    corridor, _start, junction = _corridor(end_type=NodeType.INTERSECTION)
    assert junction.priority_rule is None
    junction.queue_capture_distance_m = 500.0
    state = _state(speed=5.0)
    vehicle = _vehicle(corridor, state)
    access_requests = []
    vehicle.ops = SimpleNamespace(
        request_node_access=lambda *args: access_requests.append(args) or False
    )

    tactic = IntersectionTactic(model="uncontrolled")
    stop_line = tactic._stop_line_distance(corridor, corridor.length)
    required = tactic._required_stop_distance(state, 1.0)
    state.dist_on_path = stop_line - required - 25.0
    context = {
        "corridor": corridor,
        "corridor_length": corridor.length,
        "next_node_requires_access_control": True,
        "operational_input": {
            "sequencing_rule": None,
            "queue_capture_distance_m": junction.queue_capture_distance_m,
            "queue_gap_m": 1.0,
        },
    }

    tactic.compute_speed_intent(1.0, vehicle, state, context, 0.0)
    assert not tactic.is_queued_for_node
    assert access_requests == []

    junction.priority_rule = "fcfs"
    fcfs_context = dict(context)
    fcfs_context["operational_input"] = {
        **context["operational_input"],
        "sequencing_rule": junction.priority_rule,
    }
    local_tactic = IntersectionTactic(model="uncontrolled")
    local_tactic.compute_speed_intent(1.0, vehicle, state, fcfs_context, 0.0)
    assert local_tactic.is_queued_for_node
    assert len(access_requests) == 1


def test_vertiport_default_does_not_inherit_neighbouring_corridor_rule(monkeypatch):
    corridor, _start, _end = _corridor(control_rule="constant_speed")
    vertiport = Node("VP", 0.0, 0.0, NodeType.VERTIPORT, z=0.0)
    assert vertiport.terminal_control_rule is None
    state = _state()
    vehicle = _vehicle(corridor, state)
    tactic = VertiportTactic(model="idm")
    selected = []
    monkeypatch.setattr(
        tactic,
        "_find_closest_leader",
        lambda *_args: (object(), 500.0, _state(distance=500.0)),
    )

    def idm(*_args, **_kwargs):
        selected.append("idm")
        return 7.0

    monkeypatch.setattr(tactic, "_idm_speed_ref", idm)
    terminal_rules = {
        "active_terminal_zone": {"node_id": "VP", "role": "departure"},
        "control_rule": vertiport.terminal_control_rule,
    }
    decision = tactic.compute_speed_intent(
        1.0,
        vehicle,
        state,
        _following_context(corridor, rules=terminal_rules),
        0.0,
    )
    assert selected == ["idm"]
    assert decision.along_speed_ref == pytest.approx(7.0)

    # A rule explicitly bound to the Vertiport remains higher priority than
    # its module default.
    vertiport.terminal_control_rule = "constant_speed"
    local_rules = {**terminal_rules, "control_rule": vertiport.terminal_control_rule}
    local_decision = tactic.compute_speed_intent(
        1.0,
        vehicle,
        state,
        _following_context(corridor, rules=local_rules),
        0.0,
    )
    assert local_decision.along_speed_ref == pytest.approx(12.0)

