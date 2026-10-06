"""Strategic model ``element_centric_dcb_opt`` end to end.

``tests/test_preflight_dcb_scheduler.py`` checks the booking engine through a
stub that bypasses ``PreflightDCBScheduler.__init__``, so the documented model
(``AirspaceSimulation._build_preflight_dcb_schedule`` -> the real scheduler ->
the request ledger -> release) never ran in the suite. This builds the schedule
from an authored operation strategy on the shipped default network and checks
the invariants the model promises: no release before the requested time, no
release beyond the delay budget, and every element's rolling entry quota held.
"""

from __future__ import annotations

import bisect
import os
from pathlib import Path

import pytest

from loft.mission.preflight_scheduler import PreflightDCBScheduler

ROOT = Path(__file__).resolve().parents[1]
NETWORK = ROOT / "example" / "scenarios" / "default" / "network" / "airspace_network_enriched.osm"

#: 12 vehicles/h over a 300 s window is an integer quota of one entry per
#: window on every corridor, so requests sharing a path must queue.
CAPACITY_PER_HOUR = 12
WINDOW_S = 300
MAX_DELAY_S = 400.0
DURATION_S = 60.0


def _write_scenario(tmp_path: Path) -> Path:
    (tmp_path / "operation_strategy.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<operation_strategy strategy_id="dcb_opt_end_to_end" schema_version="2.0">\n'
        '  <strategic model="element_centric_dcb_opt">\n'
        f'    <parameters dcb_capacity_per_hour="{CAPACITY_PER_HOUR}"'
        f' dcb_capacity_window="{WINDOW_S}" max_departure_delay="{MAX_DELAY_S}"'
        ' fourd_optimize_iterations="20"/>\n'
        "  </strategic>\n"
        "</operation_strategy>\n",
        encoding="utf-8",
    )
    (tmp_path / "demand_config.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<demand_config><flows>"
        # Four requests on one path inside 10 s: one entry per 300 s admits
        # two within the 400 s budget and must decline the other two.
        '<flow flow_id="outbound" origin="M-Air" destination="Michigan Medicine"'
        ' arrival_model="count" count="4" begin="0" end="10"/>'
        # One request on the opposite, disjoint path: never delayed.
        '<flow flow_id="inbound" origin="Michigan Medicine" destination="M-Air"'
        ' arrival_model="count" count="1" begin="5" end="10"/>'
        "</flows></demand_config>\n",
        encoding="utf-8",
    )
    config = tmp_path / "simulation_config.xml"
    config.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<simulation_config>\n"
        "  <input>\n"
        f'    <network_file value="{NETWORK.as_posix()}"/>\n'
        '    <demand_file value="demand_config.xml"/>\n'
        '    <operation_strategy_file value="operation_strategy.xml"/>\n'
        "  </input>\n"
        '  <runtime><gui value="false"/><random_seed value="2002"/></runtime>\n'
        f'  <time><begin value="0"/><step value="0.2"/><total_duration value="{DURATION_S}"/></time>\n'
        "</simulation_config>\n",
        encoding="utf-8",
    )
    return config


def _max_window_count(times: list[float], window_s: float) -> int:
    """Largest number of entries in any window [t, t + W) anchored at an entry."""
    ordered = sorted(times)
    return max(
        (bisect.bisect_left(ordered, start + window_s - 1e-9) - index
         for index, start in enumerate(ordered)),
        default=0,
    )


@pytest.fixture(scope="module")
def dcb_opt_run(tmp_path_factory):
    """One complete run shared by the tests below; they only read it."""
    from loft.config import settings
    from loft.runtime.runner import start_simulation_session

    # The conftest restores the active settings around each test; this
    # session outlives one test, so it restores them itself on the way out.
    saved_root = settings.active._root
    saved_config = os.environ.get("LOFT_SIM_CONFIG")

    # Record the scheduler the simulation builds; the class itself is untouched.
    built: list[PreflightDCBScheduler] = []
    original_init = PreflightDCBScheduler.__init__

    def recording_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        built.append(self)

    config = _write_scenario(tmp_path_factory.mktemp("dcb_opt"))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(PreflightDCBScheduler, "__init__", recording_init)
        session = start_simulation_session(config_file=str(config), visualization_backend="none")
    try:
        while session.time < session.total_duration:
            session.step()
        yield session, built
    finally:
        session.close()
        settings.active._replace(saved_root)
        if saved_config is None:
            os.environ.pop("LOFT_SIM_CONFIG", None)
        else:
            os.environ["LOFT_SIM_CONFIG"] = saved_config


def test_dcb_opt_builds_its_schedule_with_the_real_scheduler(dcb_opt_run):
    session, built = dcb_opt_run
    sim = session.sim

    assert sim.strategic_model == "element_centric_dcb_opt"
    assert len(built) == 1
    scheduler = built[0]
    # The same capacity envelope the online DCB calibrates.
    assert scheduler.element_windows == {
        key: (int(quota), float(window))
        for key, (quota, window) in sim.dcb_capacity_reference._element_windows.items()
    }
    outbound_path = [
        flight.path_corridors for flight in sim._scheduled_flights
        if flight.start_node.node_id == "M-Air"
    ][0]
    for corridor in outbound_path:
        assert scheduler.element_windows[corridor.corridor_id] == (1, float(WINDOW_S))

    assert sim.requested_count == 5
    assert sim.planned_count == 3
    assert sim.rejected_request_count == 2
    assert session.time == pytest.approx(DURATION_S)


def test_dcb_opt_releases_respect_request_time_delay_budget_and_quota(dcb_opt_run):
    session, built = dcb_opt_run
    sim = session.sim
    scheduler = built[0]

    flights = list(sim._scheduled_flights)
    delays = []
    for flight in flights:
        delay = flight.departure_time_s - flight.desired_departure_time_s
        assert delay >= -1e-9
        assert delay <= MAX_DELAY_S + 1e-9
        delays.append(delay)
    # The quota binds: one outbound flight waits a whole window.
    assert max(delays) >= WINDOW_S - 15.0
    inbound = [f for f in flights if f.start_node.node_id == "Michigan Medicine"]
    assert len(inbound) == 1 and inbound[0].departure_time_s == pytest.approx(
        inbound[0].desired_departure_time_s
    )

    # The committed entry ledgers are the returned schedule's, re-booked
    # after the order search; none exceeds its rolling quota.
    assert scheduler._entry_ledgers
    for element_id, times in scheduler._entry_ledgers.items():
        quota, window_s = scheduler.element_windows[element_id]
        assert _max_window_count(times, window_s) <= quota, element_id


def test_dcb_opt_ledger_and_released_vehicles_follow_the_schedule(dcb_opt_run):
    session, _built = dcb_opt_run
    sim = session.sim

    scheduled = {flight.request_id: flight for flight in sim._scheduled_flights}
    snapshots = [sim.request_get_snapshot(rid) for rid in sim.request_get_ids()]
    assert len(snapshots) == 5
    declined = [row for row in snapshots if row["state"] == "DECLINED"]
    assert len(declined) == 2
    for row in declined:
        assert row["default_decision"]["action"] == "decline"
        assert row["id"] not in scheduled
    for row in snapshots:
        if row["state"] == "DECLINED":
            continue
        flight = scheduled[row["id"]]
        assert row["scheduled_departure_time"] == pytest.approx(flight.departure_time_s)
        assert row["scheduled_departure_time"] >= row["requested_departure_time"] - 1e-9

    # Only releases due inside the 60 s run happened, none of them early.
    released = [row for row in snapshots if row["vehicle_id"]]
    assert released
    assert all(row["scheduled_departure_time"] < DURATION_S for row in released)
    for vehicle in sim.drones:
        record = sim.request_ledger.require(vehicle.request_id)
        assert vehicle.depart_time >= record.scheduled_departure_time_s - 1e-9
        assert vehicle.depart_time >= record.requested_departure_time_s - 1e-9
