"""Demand route choice, the probability arrival model, and capacity rate maps.

Each documented option below was loaded by the config tests but never run:
``routing_mode`` ``route`` / ``route_distribution`` (``_parse_route_choices``,
``_validated_od_route_choices``), ``arrival_model="probability"``, and the
``*_capacity_per_hour`` maps of ``capacity_limited_departure``. The scenarios
are tiny, so every case can afford a real session.

The network is the CNS fixture with corridor ``c1`` turned around, so both
fixture routes connect the same pair: ``r0`` = [c0] and ``r1`` = [c1], both
``n0 -> n1``, with ``c1`` the shorter (shortest-path) corridor.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pytest

from loft.runtime.runner import start_simulation_session

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_NETWORK = ROOT / "tests" / "data" / "cns_sites" / "airspace_network.osm"


def _write_parallel_network(directory: Path) -> Path:
    tree = ET.parse(FIXTURE_NETWORK)
    for way in tree.getroot().iter("way"):
        if any(tag.get("k") == "corridor_id" and tag.get("v") == "c1" for tag in way.iter("tag")):
            nodes = [child for child in way if child.tag == "nd"]
            for node in nodes:
                way.remove(node)
            for index, node in enumerate(reversed(nodes)):
                way.insert(index, node)
    path = directory / "airspace_network.osm"
    tree.write(path, encoding="utf-8", xml_declaration=True)
    return path


def _write_scenario(
    directory: Path,
    flows: str,
    *,
    duration: float,
    strategic: str = "",
    seed: int = 2002,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    network = _write_parallel_network(directory)
    (directory / "demand_config.xml").write_text(
        f'<?xml version="1.0" encoding="utf-8"?>\n<demand_config><flows>{flows}</flows></demand_config>\n',
        encoding="utf-8",
    )
    strategy_input = ""
    if strategic:
        (directory / "operation_strategy.xml").write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<operation_strategy strategy_id="demand_routing_and_capacity" schema_version="2.0">\n'
            f"  {strategic}\n"
            "</operation_strategy>\n",
            encoding="utf-8",
        )
        strategy_input = '    <operation_strategy_file value="operation_strategy.xml"/>\n'
    config = directory / "simulation_config.xml"
    config.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<simulation_config>\n"
        "  <input>\n"
        f'    <network_file value="{network.name}"/>\n'
        '    <demand_file value="demand_config.xml"/>\n'
        f"{strategy_input}"
        "  </input>\n"
        f'  <runtime><gui value="false"/><random_seed value="{seed}"/></runtime>\n'
        f'  <time><begin value="0"/><step value="0.5"/><total_duration value="{duration}"/></time>\n'
        "</simulation_config>\n",
        encoding="utf-8",
    )
    return config


def _session(config: Path, **overrides):
    return start_simulation_session(config_file=str(config), visualization_backend="none", **overrides)


def _drain_requests(config: Path, **overrides) -> list[dict]:
    """Every demand request the run would generate, in arrival order."""
    session = _session(config, **overrides)
    try:
        return session.sim.pop_due_demand_requests(0.0, session.total_duration)
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Route choice
# ---------------------------------------------------------------------------

DISTRIBUTION_FLOW = (
    '<flow flow_id="split" origin="n0" destination="n1" arrival_model="count"'
    ' count="500" begin="0" end="500" routing_mode="route_distribution"'
    ' route_distribution="r0:0.8,r1:0.2"/>'
)


def test_route_distribution_shares_follow_the_weights_with_a_fixed_seed(tmp_path):
    config = _write_scenario(tmp_path, DISTRIBUTION_FLOW, duration=600.0)

    first = [request["route_id"] for request in _drain_requests(config)]
    again = [request["route_id"] for request in _drain_requests(config)]

    assert len(first) == 500
    assert first == again  # one seed, one realization
    shares = Counter(first)
    assert set(shares) == {"r0", "r1"}
    assert shares["r0"] / 500 == pytest.approx(0.8, abs=0.06)


def test_vehicles_fly_the_route_their_request_drew(tmp_path):
    config = _write_scenario(tmp_path, DISTRIBUTION_FLOW, duration=600.0)
    session = _session(config)
    try:
        corridors = {
            route_id: [corridor.corridor_id for corridor in route.corridors]
            for route_id, route in session.sim.network.routes.items()
        }
        for _ in range(20):
            session.step()
        vehicles = [session.sim.vehicle_get_snapshot(v) for v in session.sim.vehicle_get_ids()]
        assert vehicles
        for vehicle in vehicles:
            assert vehicle["route_id"] in {"r0", "r1"}
            assert vehicle["route"] == corridors[vehicle["route_id"]]
    finally:
        session.close()


def test_route_mode_spreads_evenly_and_unusable_choices_warn(tmp_path, capsys):
    flows = (
        '<flow flow_id="even" origin="n0" destination="n1" arrival_model="count"'
        ' count="400" begin="0" end="400" routes="r0,r1"/>'
        '<flow flow_id="partial" origin="n0" destination="n1" arrival_model="count"'
        ' count="20" begin="0" end="400" routes="r1,ghost"/>'
        '<flow flow_id="lost" origin="n0" destination="n1" arrival_model="count"'
        ' count="5" begin="0" end="400" routes="ghost"/>'
    )
    config = _write_scenario(tmp_path, flows, duration=500.0)
    capsys.readouterr()
    requests = _drain_requests(config)
    out = capsys.readouterr().out

    # An unknown choice is named and skipped; a flow left with none is dropped.
    assert "flow 'partial' route choice 'ghost' references an unknown route relation" in out
    assert "flow 'lost' has no valid route choices" in out
    by_flow: dict[str, Counter] = {}
    for request in requests:
        by_flow.setdefault(request["demand_id"], Counter())[request["route_id"]] += 1
    assert set(by_flow) == {"even", "partial"}
    assert by_flow["partial"] == Counter({"r1": 20})
    assert sum(by_flow["even"].values()) == 400
    assert by_flow["even"]["r0"] / 400 == pytest.approx(0.5, abs=0.08)


# ---------------------------------------------------------------------------
# Probability arrivals
# ---------------------------------------------------------------------------

PROBABILITY_FLOW = (
    '<flow flow_id="trickle" origin="n0" destination="n1" arrival_model="probability"'
    ' probability="0.25" begin="0" end="400"/>'
)


def test_probability_arrivals_are_seeded_whole_second_bernoulli_trials(tmp_path):
    config = _write_scenario(tmp_path, PROBABILITY_FLOW, duration=500.0)

    times = [request["desired_departure_s"] for request in _drain_requests(config)]
    again = [request["desired_departure_s"] for request in _drain_requests(config)]
    other_seed = [
        request["desired_departure_s"] for request in _drain_requests(config, random_seed=7)
    ]

    assert times == again
    assert times != other_seed
    assert all(float(t).is_integer() and 0.0 <= t < 400.0 for t in times)
    assert times == sorted(set(times))  # at most one request per second
    # 400 trials at p = 0.25: mean 100, standard deviation about 8.7.
    assert abs(len(times) - 100) <= 4 * math.sqrt(400 * 0.25 * 0.75)


def test_probability_flow_requests_reach_the_ledger_during_a_run(tmp_path):
    config = _write_scenario(tmp_path, PROBABILITY_FLOW, duration=500.0)
    expected = [t for t in (r["desired_departure_s"] for r in _drain_requests(config)) if t <= 20.0]

    session = _session(config)
    try:
        while session.time < 20.0 - 1e-9:
            session.step()
        requested = sorted(
            session.sim.request_get_snapshot(rid)["requested_departure_time"]
            for rid in session.sim.request_get_ids()
        )
    finally:
        session.close()
    assert requested == expected


# ---------------------------------------------------------------------------
# Capacity-limited departure rate maps
# ---------------------------------------------------------------------------

#: 36/h is one release per 100 s; with a 60 s burst window the bucket holds a
#: single token. Every resource not named in the map gets 3600/h, so the map
#: is the only constraint that can bind.
MAPPED_RATE = 36.0
SPACING_S = 3600.0 / MAPPED_RATE
OD_FLOW = 'origin="n0" destination="n1"'
ROUTE_FLOW = 'route="r1"'


def _release_times(sim) -> list[float]:
    times = []
    for request_id in sim.request_get_ids():
        for entry in sim.request_get_snapshot(request_id)["decision_history"]:
            if entry.get("action") == "release":
                times.append(float(entry["time"]))
    return sorted(times)


@pytest.mark.parametrize(
    "scope, key, rate_map, bucket, flow_path",
    [
        pytest.param("origin", "origin_capacity_per_hour", "n0:36", "origin:n0", OD_FLOW, id="origin"),
        pytest.param("route", "route_capacity_per_hour", "r1:36", "route:r1", ROUTE_FLOW, id="route"),
        pytest.param(
            "resource_path", "destination_capacity_per_hour", "n1:36", "destination:n1", OD_FLOW,
            id="destination-resource_path",
        ),
        pytest.param(
            "resource_path", "corridor_capacity_per_hour", "c0:36,c1:36", "corridor:c1", OD_FLOW,
            id="corridor-resource_path",
        ),
        pytest.param(
            "route_bottleneck", "node_capacity_per_hour", "n0:36", "node:n0", OD_FLOW,
            id="node-route_bottleneck",
        ),
        pytest.param(
            "resource_path", "node_capacity_per_hour", "n0:36", "node:n0", OD_FLOW,
            id="node-resource_path",
        ),
    ],
)
def test_capacity_rate_map_meters_departures(tmp_path, scope, key, rate_map, bucket, flow_path):
    flows = (
        f'<flow flow_id="pair" {flow_path} arrival_model="count" count="2" begin="0" end="2"/>'
    )
    strategic = (
        '<strategic model="capacity_limited_departure">'
        f'<parameters capacity_scope="{scope}" default_capacity_per_hour="3600"'
        f' burst_window="60" {key}="{rate_map}"/>'
        "</strategic>"
    )
    config = _write_scenario(tmp_path, flows, duration=110.0, strategic=strategic)
    session = _session(config)
    try:
        while session.time < session.total_duration:
            session.step()
        controller = session.sim.capacity_departure_controller
        releases = _release_times(session.sim)
        metrics = controller.get_metrics()
    finally:
        session.close()

    assert controller.buckets[bucket].capacity_per_hour == MAPPED_RATE
    if key == "node_capacity_per_hour":
        # Nodes have no default rate: n1, on the path but not in the map,
        # must not get a bucket of its own.
        assert {name for name in controller.buckets if name.startswith("node:")} == {bucket}
    assert len(releases) == 2
    # Never sooner than the mapped rate allows, and released as soon as it does.
    assert SPACING_S - 0.5 - 1e-6 <= releases[1] - releases[0] <= SPACING_S + 1.0, releases
    assert metrics["capacity_meter_released"] == 2
    assert metrics["capacity_meter_pending"] == 0
    assert metrics["capacity_meter_max_ground_delay"] == pytest.approx(SPACING_S - 1.0, abs=2.0)


@pytest.mark.parametrize("scope", ["route_bottleneck", "resource_path"])
def test_a_node_shared_by_consecutive_corridors_is_one_bucket(scope):
    # Path a -> b -> c: both corridors end or start at b. Listing b once per
    # corridor end would make a single departure take two tokens from it.
    from types import SimpleNamespace

    from loft.mission.capacity_meter import CapacityLimitedDepartureController

    a, b, c = (SimpleNamespace(node_id=name) for name in "abc")
    path = [
        SimpleNamespace(corridor_id="ab", start_node=a, end_node=b),
        SimpleNamespace(corridor_id="bc", start_node=b, end_node=c),
    ]
    request = SimpleNamespace(route_id="", start_node=a, end_node=c)
    controller = CapacityLimitedDepartureController(
        {"capacity_scope": scope, "node_capacity_per_hour": "b:120"}
    )
    assert controller.node_capacity_per_hour == {"b": 120.0}

    resource_ids = [rid for rid, _ in controller._required_resources(request, path)]

    assert resource_ids.count("node:b") == 1
    assert not any(rid in {"node:a", "node:c"} for rid in resource_ids)
