"""The corridor along-track frame: one derivation, never degenerate, in-envelope.

Two independent copies of the corridor tangent used to exist -- one in the
dynamics module and one in the guidance model. Both estimated it from a
forward-only 1 m lookahead and both fell back to a hardcoded ``(1, 0, 0)``
when that lookahead had zero extent, which is exactly the state
``_hold_at_corridor_end`` writes (``dist_on_path == corridor.length``). A
due-North corridor therefore reported a due-East tangent, the guidance normal
rotated 90 deg with it, and a small lateral error became a several-hundred-metre
one.

Separately, ``dist_on_path`` is frame-local to the active corridor, but the
rate-limited estimator only re-anchored it on a refresh. A corridor advance
happens inside the dynamics sub-step loop, which runs several times per
refresh, so the guidance model kept receiving a held estimate that still lived
in the *previous* corridor's frame -- 928 m along a 548 m corridor, which pins
the frame at the corridor end and triggers the degenerate tangent above.

Together the two produced a 191.6 m/s airspeed command against a 30.6 m/s
vehicle envelope. These tests pin all three properties:

1. the tangent is the real direction of travel at every distance, including
   the corridor end;
2. the dynamics and the guidance model derive the same frame from the same
   corridor -- they cannot drift apart again;
3. no commanded airspeed produced by a real run exceeds the vehicle envelope
   by more than the small margin a lateral/wind correction legitimately needs.
"""

from __future__ import annotations

import math
import os

import pytest

from loft.core.corridor_frame import corridor_tangent
from loft.core.infrastructure import Corridor, Node, NodeType

SCENARIO_DIR = os.path.join(
    os.path.dirname(__file__), "..", "example", "scenarios"
)


def _scenario_root(scenario: str) -> str:
    """``default`` is a shipped example; ``case_study`` is a test fixture."""
    if scenario == "case_study":
        return os.path.join(os.path.dirname(__file__), "data", "case_study")
    return os.path.join(SCENARIO_DIR, scenario)
# The recommended-defaults showcase, deliberately: the frozen paper scenario
# pins the defect on purpose so its published numbers stay reproducible.
DEFAULT_CONFIG = os.path.join(
    SCENARIO_DIR, "default", "config", "simulation_config.xml"
)


def _straight_corridor(points, corridor_id="C1"):
    nodes = {
        f"n{i}": Node(
            f"n{i}", float(x), float(y),
            NodeType.VERTIPORT if i == 0 else NodeType.WAYPOINT,
            z=float(z),
        )
        for i, (x, y, z) in enumerate(points)
    }
    keys = list(nodes)
    return Corridor(
        corridor_id,
        nodes[keys[0]],
        nodes[keys[-1]],
        route_points=[{"kind": "node", "node_id": key} for key in keys],
        node_lookup=nodes,
    )


# ---------------------------------------------------------------------------
# 1. The tangent is never a fabricated direction
# ---------------------------------------------------------------------------


def test_tangent_at_corridor_end_is_the_direction_of_travel():
    # Due North, 800 m. The true tangent is (0, 1, 0) everywhere.
    corridor = _straight_corridor([(0.0, 0.0, 50.0), (0.0, 800.0, 50.0)])

    for dist in (0.0, 400.0, 799.0, 799.9999, 800.0, 900.0):
        tangent = corridor_tangent(corridor, dist)
        assert tangent[0] == pytest.approx(0.0, abs=1e-9), (
            f"tangent at dist={dist} has an East component: {tangent}"
        )
        assert tangent[1] == pytest.approx(1.0, abs=1e-9), (
            f"tangent at dist={dist} is not due North: {tangent}"
        )


def test_tangent_window_slides_back_instead_of_shrinking():
    # A corridor that turns 90 deg in its last 10 m. At the very end the
    # window has to look BACKWARD over a full baseline, so the reported
    # tangent is the final leg's direction, not a fabricated one.
    corridor = _straight_corridor(
        [(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 10.0, 0.0)]
    )
    tangent = corridor_tangent(corridor, corridor.length)
    assert tangent[1] == pytest.approx(1.0, abs=1e-9)
    assert tangent[0] == pytest.approx(0.0, abs=1e-9)


def test_shorter_than_the_lookahead_still_reports_its_own_direction():
    # A 0.4 m corridor is shorter than the 1 m baseline; the window collapses
    # onto the whole corridor rather than onto nothing.
    corridor = _straight_corridor([(0.0, 0.0, 0.0), (0.0, 0.0, 0.4)])
    assert corridor_tangent(corridor, 0.4) == pytest.approx((0.0, 0.0, 1.0), abs=1e-9)


def test_zero_length_corridor_has_no_direction_to_report():
    corridor = _straight_corridor([(5.0, 5.0, 5.0), (5.0, 5.0, 5.0)])
    assert corridor_tangent(corridor, 0.0) == (1.0, 0.0, 0.0)


# ---------------------------------------------------------------------------
# 2. Pattern-1 equivalence: the two consumers cannot drift apart
# ---------------------------------------------------------------------------


def _shipped_network(scenario: str):
    from loft.core.network import AirspaceNetwork

    path = os.path.join(
        _scenario_root(scenario), "network", "airspace_network_enriched.osm"
    )
    network, _buildings, _bounds = AirspaceNetwork.load_osm(path)
    return network


@pytest.mark.parametrize("scenario", ["default", "case_study"])
def test_dynamics_and_guidance_derive_the_same_frame(scenario):
    """The tracked tangent and the commanded tangent must be one quantity."""
    from loft.dynamics.corridor_six_dof import CorridorSixDofDynamics
    from loft.guidance.corridor_guidance import CorridorGuidanceModel

    network = _shipped_network(scenario)
    dynamics = CorridorSixDofDynamics()
    guidance = CorridorGuidanceModel()

    checked = 0
    for corridor in network.corridors.values():
        length = float(corridor.length)
        distances = [0.0, length * 0.25, length * 0.5, length - 0.5, length, length + 5.0]
        for dist in distances:
            tx, ty, tz = dynamics._corridor_tangent(corridor, dist)
            _, tangent, normal, _, tangent_z = guidance._corridor_frame(corridor, dist)
            # The guidance model's horizontal tangent is the 3-D tangent's
            # horizontal projection; its normal is that projection rotated 90 deg.
            assert tangent[0] == pytest.approx(tx, abs=1e-12)
            assert tangent[1] == pytest.approx(ty, abs=1e-12)
            assert tangent_z == pytest.approx(tz, abs=1e-12)
            horizontal = math.hypot(tx, ty)
            if horizontal > 1e-9:
                assert normal[0] == pytest.approx(-ty / horizontal, abs=1e-12)
                assert normal[1] == pytest.approx(tx / horizontal, abs=1e-12)
            checked += 1
    assert checked > 50, f"{scenario}: too few samples to be meaningful"


@pytest.mark.parametrize("scenario", ["default", "case_study"])
def test_no_shipped_corridor_reports_a_fabricated_tangent(scenario):
    """The ``(1, 0, 0)`` fallback must be unreachable on real geometry."""
    for corridor in _shipped_network(scenario).corridors.values():
        end_tangent = corridor_tangent(corridor, corridor.length)
        interior = corridor_tangent(corridor, max(0.0, corridor.length - 2.0))
        # Every shipped corridor is smooth over its last two metres, so the
        # end tangent must agree with the one just before it.
        assert end_tangent == pytest.approx(interior, abs=1e-6), (
            f"{corridor.corridor_id}: tangent jumps at the corridor end "
            f"({interior} -> {end_tangent})"
        )


# ---------------------------------------------------------------------------
# 3. End-to-end: no command escapes the vehicle envelope
# ---------------------------------------------------------------------------


# The raw guidance request is a ground-track command plus a lateral-error
# correction plus a wind feed-forward, so it legitimately sits a little above
# the airspeed envelope; the performance filter then clamps it. This bound is
# what separates "a correction" from "the frame is wrong": the defect this
# test guards produced 191.6 m/s against a 30.6 m/s envelope, 6.3x.
MAX_ENVELOPE_OVERSHOOT_RATIO = 1.25


def test_no_run_commands_a_speed_outside_the_vehicle_envelope(monkeypatch):
    from loft.guidance import corridor_guidance as guidance_module
    from loft.models import get_vehicle_profile
    from loft.runtime.runner import start_simulation_session

    worst = {"target": 0.0, "detail": ""}
    original = guidance_module.CorridorGuidanceModel.compute_target

    def spy(self, tactic_decision, est_state, context):
        target = original(self, tactic_decision, est_state, context)
        request = float(target.target_airspeed or 0.0)
        if request > worst["target"]:
            corridor = context.get("corridor")
            worst["target"] = request
            worst["detail"] = (
                f"corridor={getattr(corridor, 'corridor_id', '?')} "
                f"length={getattr(corridor, 'length', 0.0):.1f} "
                f"estimated_dist_on_path={est_state.dist_on_path:.1f} "
                f"estimated_corridor={est_state.corridor_id}"
            )
        return target

    monkeypatch.setattr(
        guidance_module.CorridorGuidanceModel, "compute_target", spy
    )

    frames = {"total": 0, "stale_frame": 0}
    from loft.core import agent as agent_module

    original_prepare = agent_module.Drone._prepare_motion

    def prepare_spy(self, current_corridor, corridor_len, control_dt,
                   current_time, t_local=None):
        result = original_prepare(
            self, current_corridor, corridor_len, control_dt, current_time, t_local
        )
        frames["total"] += 1
        held = self.estimator.estimated_state
        if held.corridor_id != current_corridor.corridor_id:
            frames["stale_frame"] += 1
        return result

    monkeypatch.setattr(agent_module.Drone, "_prepare_motion", prepare_spy)

    session = start_simulation_session(
        config_file=DEFAULT_CONFIG,
        gui=False,
        total_duration=240.0,
        random_seed=4242,
    )
    try:
        while session.time < session.total_duration:
            session.step()
    finally:
        session.close()

    from loft.config import settings

    profile = get_vehicle_profile(settings.active.vehicle.vehicle_type)["performance"]
    max_airspeed = (
        float(profile["max_speed_factor"]) * settings.active.vehicle.cruise_speed
    )
    assert frames["total"] > 1000, "run was too short to be meaningful"

    # (a) The held estimate is never in a corridor the vehicle has left.
    assert frames["stale_frame"] == 0, (
        f"{frames['stale_frame']} of {frames['total']} guidance frames used a "
        "held estimate anchored in the previous corridor's frame"
    )

    # (b) No commanded speed escapes the envelope by more than a correction.
    limit = MAX_ENVELOPE_OVERSHOOT_RATIO * max_airspeed
    assert worst["target"] <= limit, (
        f"worst commanded airspeed {worst['target']:.2f} m/s exceeds "
        f"{MAX_ENVELOPE_OVERSHOOT_RATIO:g}x the {max_airspeed:.2f} m/s vehicle "
        f"envelope ({worst['detail']})"
    )
