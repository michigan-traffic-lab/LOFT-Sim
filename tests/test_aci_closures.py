"""ACI closure commands and the documented driving loop, on a real session.

Each test starts ``aci.start()`` on the bundled default scenario with the empty
demand file and checks what the corridor, junction and vertiport reference
pages promise: ``close``/``open``/``clearClosureOverride`` change the
observable state, including the reason each command was given, an
open-ended closure lasts to the run end, a finite one expires on its own
without counting as an intervention, and an invalid duration changes nothing.
The commands mutate the session, so every test owns a fresh one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "example" / "scenarios" / "default" / "config"
EMPTY_DEMAND = CONFIG_DIR / "demand_config_empty.xml"
DURATION_S = 60.0
BASELINE_CLOSURE = {"closed": False, "closed_until": 0.0, "reason": "", "source": "default"}


@pytest.fixture
def aci(hermetic_default_config):
    from loft import aci as facade

    facade.start(
        config_file=str(hermetic_default_config),
        gui=False,
        demand_file=str(EMPTY_DEMAND),
        total_duration=DURATION_S,
    )
    try:
        yield facade
    finally:
        facade.close()


def _interventions(aci) -> int:
    return int(aci.simulation.getStatistics()["aci_interventions"])


@pytest.mark.parametrize("domain_name", ["corridor", "junction", "vertiport"])
def test_closure_commands_change_state_restore_the_baseline_and_expire(aci, domain_name):
    domain = getattr(aci, domain_name)
    element = domain.getIDList()[0]
    assert domain.getClosure(element) == BASELINE_CLOSURE
    count = _interventions(aci)

    # An invalid duration is rejected and changes nothing.
    for duration in (0.0, -5.0, float("nan"), float("inf")):
        with pytest.raises(aci.ACIException):
            domain.close(element, duration=duration)
    assert domain.getClosure(element) == BASELINE_CLOSURE
    assert _interventions(aci) == count

    result = domain.close(element, reason="storm")
    assert result["ok"] is True
    assert (result["action"], result["target_id"]) == (f"{domain_name}_close", element)
    assert result["reason"] == "storm"
    # duration=None lasts through the final step: reported as the run end.
    closed = {"closed": True, "closed_until": DURATION_S, "reason": "storm", "source": "aci"}
    assert domain.getClosure(element) == closed
    assert domain.getClosureSource(element) == "aci"
    assert domain.getControlSources(element)["closure"] == "aci"
    for _ in range(5):
        aci.simulationStep()
    assert domain.getClosure(element) == closed

    # open() is an explicit open override, not a return to the baseline, and
    # the state reads back the reason it was given, exactly as close() does.
    result = domain.open(element, reason="cleared")
    assert result["reason"] == "cleared"
    reopened = {"closed": False, "closed_until": 0.0, "reason": "cleared", "source": "aci"}
    assert domain.getClosure(element) == reopened
    aci.simulationStep()
    assert domain.getClosure(element) == reopened
    assert domain.getSnapshot(element)["closure_reason"] == "cleared"

    domain.clearClosureOverride(element)
    assert domain.getClosure(element) == BASELINE_CLOSURE
    assert domain.getControlSources(element)["closure"] == "default"
    count += 3
    assert _interventions(aci) == count

    # A finite closure expires on its own; the expiry is not an intervention.
    start = aci.simulation.getTime()
    domain.close(element, duration=1.0, reason="short")
    count += 1
    assert domain.getClosure(element)["closed_until"] == pytest.approx(start + 1.0)
    assert domain.getClosure(element)["reason"] == "short"
    while aci.simulation.getTime() < start + 1.0 - 1e-9:
        assert domain.getClosure(element)["closed"] is True
        aci.simulationStep()
    for _ in range(10):
        if domain.getClosureSource(element) == "default":
            break
        aci.simulationStep()
    assert domain.getClosure(element) == BASELINE_CLOSURE
    assert _interventions(aci) == count


def test_min_expected_number_loop_runs_to_the_horizon_and_stops(aci):
    aci.request.submit(origin="M-Air", destination="Michigan Medicine", requested_departure_time=5.0)
    assert aci.simulation.getMinExpectedNumber() == 1
    assert aci.simulation.getPaused() is False

    steps = 0
    limit = round(DURATION_S / aci.simulation.getDeltaT()) + 1
    while aci.simulation.getMinExpectedNumber() > 0:
        aci.simulationStep()
        steps += 1
        assert steps <= limit
    # The trip outlasts the horizon, so the documented loop ends at the hard
    # run boundary rather than running on.
    assert aci.simulation.getTime() == DURATION_S
    statistics = aci.simulation.getStatistics()
    assert statistics["requests"] == 1
    assert statistics["spawned_vehicles"] == 1
    assert statistics["active_vehicles"] == 1
    assert statistics["aci_interventions"] == 1  # the submit
    assert statistics["strategy_id"] == "default_local_operation_v2"
