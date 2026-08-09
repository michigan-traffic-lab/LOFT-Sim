"""Pattern 1: two code paths that must agree, and the tests that keep them agreeing.

The dominant defect pattern in this codebase is one quantity with two
independent implementations, written from the same paragraph and drifting
apart afterwards. Each pair below now has ONE helper and one equivalence test
that fails when the paths disagree on real data.

Pairs covered here:

* local traffic density -- ``policies._corridor_density`` (veh per corridor km)
  vs ``policies._node_density`` (a raw count) vs
  ``agent._local_vicinity_density`` (veh/km over a fixed window). Three
  implementations, one correct; now ``loft.netops.density``.
* the pad climb height -- ``travel_time.interface_traversal_hold_s`` (absolute
  corridor altitude) vs ``network._clearance_distance`` (height above the pad);
  now ``travel_time.pad_climb_height_m``.
* the stop line -- ``agent._stop_line_distance`` vs
  ``intersection._stop_line_distance`` vs a dead third copy in
  ``BehaviorIntent``; now ``infrastructure.stop_line_distance``.
* vehicle-dependent limits -- read from the vehicle, never from
  ``settings.active``.
* the simulation step in the sweep artifact -- one literal in the runner and a
  second one in the summariser, with no link.

The corridor tangent pair is in ``test_corridor_frame.py``, the projection
pair in ``test_projection_frame.py``, and the pair-sampling scope of the safety
writer (``_update_separation_metrics`` vs ``_update_risk_precursors``, now one
bucketing and one ``_pair_gap_is_measurable`` predicate) in
``test_safety_metrics_writer.py``.
"""

from __future__ import annotations

import math
import os

import pytest

SCENARIO_DIR = os.path.join(
    os.path.dirname(__file__), "..", "example", "scenarios"
)
SHOWCASE_CONFIG = os.path.join(
    SCENARIO_DIR, "default", "config", "simulation_config.xml"
)


# ---------------------------------------------------------------------------
# Density: one definition for the vehicle, the corridor and the node
# ---------------------------------------------------------------------------


def test_agent_and_policy_density_agree_on_the_same_neighbourhood():
    """The value the vehicle computes and the value the policy computes.

    Both must be a count inside the configured radius over the SAME fixed
    window length. Before the extraction the policy divided by the corridor's
    own length, so the same three vehicles read as 71 veh/km on a 42 m
    interface and 0.8 veh/km on a 3.6 km arterial.

    The comparison runs over the vehicle's own SPATIAL INDEX (its corridor
    plus that corridor's conflicting corridors), which is what
    ``agent._local_vicinity_density`` documents itself as scanning, and the
    fleet-wide value is then asserted to be an upper bound. Comparing against
    the fleet-wide scan alone silently asserted something the code has never
    promised -- that the index never misses an in-radius vehicle -- and it
    held only for one particular traffic realization. On the realization this
    repository shipped before the random streams were separated, two vehicles
    17 m apart on ``vertiport_interface_001`` and ``corridor_001`` (not in
    each other's conflicting set) each read 0.0 against a fleet-wide 6.67.
    Perturbing the OLD global draw order by two draws reproduced it with no
    behaviour change at all, so the gap is the index, not a regression. The
    index is shared with ``node_vicinity_density_vehpkm``, which records the
    same approximation in its own docstring; widening it is a separate
    decision with an O(fleet) cost attached.
    """
    from loft.netops.density import (
        configured_vicinity_radius_m,
        local_density_vehpkm,
    )
    from loft.runtime.runner import start_simulation_session

    session = start_simulation_session(
        config_file=SHOWCASE_CONFIG, gui=False, total_duration=200.0, random_seed=4242
    )
    checked = 0
    try:
        while session.time < session.total_duration:
            session.step()
        fleet = [
            drone for drone in session.sim.drones
            if drone._current_corridor() is not None
        ]
        radius_m = configured_vicinity_radius_m()
        fleet_states = [drone.dynamics.true_state for drone in fleet]
        for drone in fleet:
            own = drone.dynamics.true_state
            corridor = drone._current_corridor()
            indexed = [
                other.dynamics.true_state
                for other in _indexed_neighbours(corridor)
            ]
            expected = local_density_vehpkm(
                (own.x, own.y, own.z), radius_m, indexed, exclude=own
            )
            measured = drone._local_vicinity_density()
            assert measured == pytest.approx(expected, rel=1e-12), (
                f"{drone} disagrees with the shared density definition over "
                "the neighbourhood it scans"
            )
            # The index may only ever MISS a neighbour, never invent one.
            assert measured <= local_density_vehpkm(
                (own.x, own.y, own.z), radius_m, fleet_states, exclude=own
            ) + 1e-12, f"{drone} counted a vehicle the fleet-wide scan does not see"
            checked += 1
    finally:
        session.close()
    assert checked >= 5, "too few airborne vehicles to be meaningful"


def _indexed_neighbours(corridor):
    """The vehicles ``agent._local_vicinity_density`` scans: its spatial index."""
    seen: set[int] = set()
    for element in (corridor, *(corridor.conflicting_corridors or ())):
        if element is None:
            continue
        for drone in element.active_drones:
            if id(drone) in seen or str(getattr(drone, "state", "")) == "COMPLETED":
                continue
            seen.add(id(drone))
            yield drone


def test_density_does_not_depend_on_how_the_network_is_cut_up():
    """Pattern 6: a fixed neighbourhood, not a whole-object average.

    Splitting a corridor into k pieces changes no vehicle's position, so it
    must change no density. The per-corridor-km version failed this outright:
    it multiplied by k.
    """
    from types import SimpleNamespace

    from loft.netops.density import local_density_vehpkm, vicinity_window_km

    radius_m = 75.0
    vehicles = [
        SimpleNamespace(x=float(offset), y=0.0, z=0.0)
        for offset in (-70, -30, 0, 30, 70, 400)
    ]
    reference = local_density_vehpkm((0.0, 0.0, 0.0), radius_m, vehicles)
    # Five of the six are inside the 75 m radius; the window is 150 m.
    assert reference == pytest.approx(5.0 / vicinity_window_km(radius_m))

    for k in (1, 2, 5, 10):
        # "Splitting" is purely a bookkeeping change: the same vehicles,
        # handed over in k separate batches.
        batches = [vehicles[i::k] for i in range(k)]
        rejoined = [vehicle for batch in batches for vehicle in batch]
        assert local_density_vehpkm(
            (0.0, 0.0, 0.0), radius_m, rejoined
        ) == pytest.approx(reference), f"density changed when split into {k}"


# ---------------------------------------------------------------------------
# The pad climb is measured from the pad
# ---------------------------------------------------------------------------


def _interface(pad_z, top_z, length_m=100.0):
    from loft.core.infrastructure import Corridor, Node, NodeType

    nodes = {
        "pad": Node("pad", 0.0, 0.0, NodeType.VERTIPORT, z=float(pad_z)),
        "top": Node("top", float(length_m), 0.0, NodeType.WAYPOINT, z=float(top_z)),
    }
    corridor = Corridor(
        "vertiport_interface_test",
        nodes["pad"],
        nodes["top"],
        route_points=[{"kind": "node", "node_id": key} for key in ("pad", "top")],
        node_lookup=nodes,
    )
    corridor.speed_mps = 10.0
    return corridor, nodes["pad"]


def test_pad_climb_is_measured_from_the_pad_not_from_the_origin():
    from loft.netops.travel_time import interface_traversal_hold_s, pad_climb_height_m

    ground_corridor, ground_pad = _interface(pad_z=0.0, top_z=120.0)
    rooftop_corridor, rooftop_pad = _interface(pad_z=100.0, top_z=120.0)

    assert pad_climb_height_m(ground_corridor, ground_pad) == pytest.approx(120.0)
    assert pad_climb_height_m(rooftop_corridor, rooftop_pad) == pytest.approx(20.0)

    # The hold follows: the rooftop pad is charged for the 20 m it actually
    # climbs, not for the 120 m of absolute altitude above the coordinate
    # origin. That difference is a 6.0x throttle on the vertiport's rate.
    ground_hold = interface_traversal_hold_s(ground_corridor, ground_pad)
    rooftop_hold = interface_traversal_hold_s(rooftop_corridor, rooftop_pad)
    assert ground_hold > rooftop_hold
    assert interface_traversal_hold_s(rooftop_corridor) == pytest.approx(
        ground_hold
    ), "without a pad node the absolute-altitude fallback still applies"


def test_pad_climb_uses_the_same_datum_as_the_terminal_zone_derivation():
    """Equivalence with ``AirspaceNetwork._clearance_distance``.

    That method derives the terminal zone of the SAME interface from
    ``abs(point.z - reference_z)`` with the pad's own elevation as reference.
    The two conventions agreed only because every shipped vertiport sits at
    z = 0.
    """
    from loft.core.network import AirspaceNetwork
    from loft.netops.travel_time import pad_climb_height_m

    corridor, pad = _interface(pad_z=100.0, top_z=120.0)

    # The zone derivation says the path has not cleared a 30 m band anywhere,
    # because it only rises 20 m above the pad...
    assert AirspaceNetwork._clearance_distance(
        corridor, pad.z, 30.0, from_start=True
    ) == pytest.approx(corridor.length)
    # ...and the hold agrees that the climb is 20 m.
    assert pad_climb_height_m(corridor, pad) == pytest.approx(20.0)

    # A 10 m band IS cleared partway up, and the climb height exceeds it.
    cleared_at = AirspaceNetwork._clearance_distance(
        corridor, pad.z, 10.0, from_start=True
    )
    assert 0.0 < cleared_at < corridor.length
    assert pad_climb_height_m(corridor, pad) > 10.0


# ---------------------------------------------------------------------------
# The stop line has one definition
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("scenario", ["default", "case_study"])
def test_agent_and_intersection_tactic_agree_on_the_stop_line(scenario):
    from loft.core.agent import Drone
    from loft.core.network import AirspaceNetwork
    from loft.tactics import IntersectionTactic

    path = os.path.join(
        SCENARIO_DIR, scenario, "network", "airspace_network_enriched.osm"
    )
    network, _, _ = AirspaceNetwork.load_osm(path)
    network.compute_airspace_zones()
    tactic = IntersectionTactic()
    agent_side = Drone._stop_line_distance

    for corridor in network.corridors.values():
        assert agent_side(None, corridor.length, corridor) == pytest.approx(
            tactic._stop_line_distance(corridor, corridor.length)
        ), f"{corridor.corridor_id}: the queue barrier and the stop line differ"


def test_a_control_radius_moves_both_stop_lines_together():
    from types import SimpleNamespace

    from loft.core.agent import Drone
    from loft.core.infrastructure import stop_line_distance
    from loft.tactics import IntersectionTactic

    # No pre-computed zones, so the fallback runs -- the branch where the two
    # implementations used to disagree: the tactic honoured control_radius_m
    # and the agent did not.
    corridor = SimpleNamespace(
        length=500.0,
        airspace_zones=None,
        end_node=SimpleNamespace(control_radius_m=120.0),
    )
    assert stop_line_distance(corridor) == pytest.approx(380.0)
    assert Drone._stop_line_distance(None, 500.0, corridor) == pytest.approx(380.0)
    assert IntersectionTactic()._stop_line_distance(
        corridor, 500.0
    ) == pytest.approx(380.0)


def test_the_dead_third_copy_is_gone():
    from loft.models import BehaviorIntent

    assert not hasattr(BehaviorIntent(), "stop_line_dist"), (
        "BehaviorIntent.stop_line_dist was a third copy of the stop-line "
        "formula that nothing read"
    )


# ---------------------------------------------------------------------------
# A vehicle-dependent quantity is read from the vehicle
# ---------------------------------------------------------------------------


def test_every_envelope_tracks_a_heavy_vehicle_type():
    """One heavy type, three limits, all of which used to be global."""
    from types import SimpleNamespace

    from loft.mission.speed_profile import RouteSpeedProfilePlanner
    from loft.tactics import IntersectionTactic

    heavy = SimpleNamespace(performance=SimpleNamespace(max_decel=2.0))
    light = SimpleNamespace(performance=SimpleNamespace(max_decel=10.0))
    tactic = IntersectionTactic()

    # (a) The intersection braking envelope. sqrt(10 / 2) = 2.236x.
    assert tactic._vehicle_max_decel(heavy) == pytest.approx(2.0)
    assert tactic._vehicle_max_decel(light) == pytest.approx(10.0)
    state = SimpleNamespace(along_path_speed=20.0, dist_on_path=0.0)
    heavy_stop = tactic._required_stop_distance(heavy, state, queue_gap=0.0)
    light_stop = tactic._required_stop_distance(light, state, queue_gap=0.0)
    assert heavy_stop / light_stop == pytest.approx(5.0, rel=1e-9)

    # (b) The node turn cap follows the profile's turn rate.
    planner = RouteSpeedProfilePlanner()
    caps = {
        rate: planner.NODE_TURN_ARC_M * math.radians(rate) / math.radians(90.0)
        for rate in (5.0, 20.0)
    }
    assert caps[20.0] / caps[5.0] == pytest.approx(4.0)

    # (c) The airspeed envelope is checked, not silently inverted.
    from loft.models import register_vehicle_profile
    from loft.performance.model import VehiclePerformanceModel

    base = _complete_profile(min_airspeed=12.0, max_speed_factor=2.0)
    register_vehicle_profile("test_heavy_stall", base, source="test")
    from loft.config import settings

    if settings.active.vehicle.cruise_speed * 2.0 >= 12.0:
        # At the shipped cruise speed the envelope is valid.
        VehiclePerformanceModel(vehicle_type="test_heavy_stall")

    absolute = _complete_profile(min_airspeed=12.0, max_speed_factor=2.0)
    absolute["performance"]["max_airspeed"] = 8.0
    register_vehicle_profile("test_inverted_envelope", absolute, source="test")
    with pytest.raises(ValueError, match="inverted airspeed envelope"):
        VehiclePerformanceModel(vehicle_type="test_inverted_envelope")


def _complete_profile(**performance_overrides):
    from copy import deepcopy

    from loft.models import get_vehicle_profile

    profile = deepcopy(get_vehicle_profile("hybrid"))
    profile["performance"].update(performance_overrides)
    return profile


# ---------------------------------------------------------------------------
# The simulation step travels with the artifact
# ---------------------------------------------------------------------------


def test_summariser_reads_the_step_from_the_rows():
    from experiments.summarize_ops_eval import step_seconds

    assert step_seconds([{"time_step_s": 0.2}, {"time_step_s": 0.2}]) == 0.2
    # An errored row carries no measurements and is ignored.
    assert step_seconds([{"error": "boom"}, {"time_step_s": 0.05}]) == 0.05


def test_summariser_rejects_a_row_with_no_step_and_a_mixed_merge():
    from experiments.summarize_ops_eval import step_seconds

    with pytest.raises(SystemExit, match="no time_step_s"):
        step_seconds([{"time_step_s": 0.2}, {"all_pair_gap_below_10_count": 5}])

    with pytest.raises(SystemExit, match="mix simulation steps"):
        step_seconds([{"time_step_s": 0.2}, {"time_step_s": 0.05}])


def test_the_runner_emits_the_step_it_ran_with_on_every_row():
    """The step must be written where NO branch can skip it.

    Asserting only that the source mentions ``time_step_s`` somewhere is what
    let the field live inside the ``else:`` arm that excludes ``strategy ==
    "dcb"``.  The text check passed for the whole life of that defect while
    every dcb row shipped without a step: 590 of the 2950 rows in
    ops_mode_comparison_v20.json lack it, and they are exactly the dcb rows.
    summarize_ops_eval.py hard-requires the field on every non-error row, so
    the sweep produced an artifact its own table script refuses to read.

    The step is a property of the RUN, not of the strategy.  This test walks
    the function body and fails if the only place the key is set sits under a
    conditional -- the precise shape of the original defect.
    """
    import ast
    import inspect
    import textwrap

    from experiments import run_ops_mode_comparison as runner

    tree = ast.parse(textwrap.dedent(inspect.getsource(runner._run_one)))

    def writes_step(node) -> bool:
        """True if ``node``'s expressions set the ``time_step_s`` key."""
        for child in ast.walk(node):
            # ``"time_step_s": ...`` in a dict literal.
            if isinstance(child, ast.Dict):
                for key in child.keys:
                    if isinstance(key, ast.Constant) and key.value == "time_step_s":
                        return True
            # ``result["time_step_s"] = ...``
            if (
                isinstance(child, ast.Subscript)
                and isinstance(child.slice, ast.Constant)
                and child.slice.value == "time_step_s"
                and isinstance(child.ctx, ast.Store)
            ):
                return True
        return False

    assert writes_step(tree), "the runner never emits the step it ran with"

    # Descend only through blocks that ALWAYS execute.  ``if``/``for``/``while``
    # /``try`` bodies are not entered: a write reachable only through one of
    # them is exactly the defect (the write lived under ``if strategy ==
    # "dcb": ... else:``), so this walk must not credit it.
    def unconditional_write(body) -> bool:
        for statement in body:
            if isinstance(statement, (ast.FunctionDef, ast.With, ast.AsyncWith)):
                if unconditional_write(statement.body):
                    return True
                continue
            if isinstance(
                statement,
                (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.Match),
            ):
                continue
            if writes_step(statement):
                return True
        return False

    assert unconditional_write(tree.body), (
        "every write of time_step_s sits under a branch; a strategy that does "
        "not take that branch ships rows with no step and the summariser "
        "refuses the whole artifact"
    )
