"""Demand flows: one ``<flows>`` list of attribute-style ``<flow>`` records.

A flow is one demand stream with its own arrival process and its own identity.
It declares its path in exactly ONE of two ways: an OD pair (origin +
destination, the system derives the path) or a route (route, the flow
follows that authored route). A route is a standalone path concept and carries
no flow information, so SEVERAL flows may share one route — which is why the
flow id, not the route id, is the demand identity in diagnostics and outputs.
"""

import os
import xml.etree.ElementTree as ET

import pytest

from loft.config.loader import (
    get_od_demand_streams,
    get_route_demand_streams,
    load_demand_config,
)

FIXTURE_NETWORK = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "data", "cns_sites", "airspace_network.osm")
)


def _demand_file(tmp_path, body, name="demand_config.xml"):
    path = tmp_path / name
    path.write_text(
        f'<?xml version="1.0" encoding="utf-8"?><demand_config>{body}</demand_config>',
        encoding="utf-8",
    )
    return str(path)


def _load_fixture_network():
    from loft.core.network import AirspaceNetwork

    network, _, _ = AirspaceNetwork.load_osm(FIXTURE_NETWORK)
    return network


# ---------------------------------------------------------------------------
# Document shape
# ---------------------------------------------------------------------------

def test_flow_records_are_attribute_style(tmp_path):
    path = _demand_file(
        tmp_path,
        "<flows>"
        '<flow flow_id="morning" origin="n0" destination="n1" arrival_model="poisson"'
        ' arrival_rate_per_hour="24" begin="0" vehicle_type="hybrid"'
        ' priority_class="medical" priority_rank="10" service_class="medical_delivery"/>'
        "</flows>",
    )
    streams = get_od_demand_streams(path)

    assert len(streams) == 1
    stream = streams[0]
    assert stream["flow_id"] == "morning"
    assert stream["origin"] == "n0"
    assert stream["destination"] == "n1"
    assert stream["routing_mode"] == "shortest_path"
    assert stream["arrival_model"] == "poisson"
    assert stream["arrival_rate_per_hour"] == pytest.approx(24.0)
    assert stream["priority_class"] == "medical"
    assert stream["priority_rank"] == 10
    assert stream["service_class"] == "medical_delivery"


def test_child_element_flow_record_is_rejected(tmp_path):
    path = _demand_file(
        tmp_path,
        "<flows><flow><origin>n0</origin><destination>n1</destination>"
        "<arrival_rate_per_hour>10</arrival_rate_per_hour></flow></flows>",
    )
    with pytest.raises(ValueError, match="Values are XML attributes"):
        load_demand_config(path)


@pytest.mark.parametrize(
    "body",
    [
        '<od_demand><od_pair origin="n0" destination="n1"'
        ' arrival_rate_per_hour="10"/></od_demand>',
        '<route_demand><route route_id="r0" arrival_rate_per_hour="10"/></route_demand>',
    ],
)
def test_retired_demand_sections_are_rejected(tmp_path, body):
    path = _demand_file(tmp_path, body)
    with pytest.raises(ValueError, match="Retired demand section"):
        load_demand_config(path)


def test_the_two_retired_singleton_blocks_are_rejected(tmp_path):
    """``<traffic>`` and ``<demand_defaults>`` are gone, and say what replaced them.

    ``<traffic>`` fed an aggregate last resort that fired when a scenario
    resolved to no flows, so a mistyped ``<flows>`` produced a completed run on
    demand nobody authored. ``<demand_defaults>`` restated the flow schema's own
    defaults, which put a second layer between a row and its value. A document
    is a list of flows now; the defaults live in ``FLOW_ATTRIBUTE_DEFAULTS`` and
    a document that wants a different vehicle defines a type and references it.
    """
    flows = '<flows><flow origin="n0" destination="n1" arrival_rate_per_hour="10"/></flows>'
    for block, expected_hint in [
        ('<traffic arrival_rate="0.25"/>', "no aggregate last resort"),
        ('<demand_defaults vehicle_type="quadrotor"/>', "schema default"),
    ]:
        path = _demand_file(tmp_path, block + flows)
        with pytest.raises(ValueError) as excinfo:
            load_demand_config(path)
        message = str(excinfo.value)
        assert "Retired demand section" in message, message
        assert expected_hint in message, (
            f"the rejection must say what to write instead, got: {message}"
        )


def test_flow_rows_take_the_schema_defaults(tmp_path):
    """A row that omits an attribute gets the schema default, with no middle layer."""
    from loft.config.loader import FLOW_ATTRIBUTE_DEFAULTS

    path = _demand_file(
        tmp_path,
        '<flows><flow origin="n0" destination="n1" arrival_rate_per_hour="10"/></flows>',
    )
    stream = get_od_demand_streams(path)[0]
    assert stream["vehicle_type"] == FLOW_ATTRIBUTE_DEFAULTS["vehicle_type"]
    assert stream["priority_rank"] == FLOW_ATTRIBUTE_DEFAULTS["priority_rank"]


def test_unknown_flow_attribute_is_rejected(tmp_path):
    path = _demand_file(
        tmp_path,
        '<flows><flow origin="n0" destination="n1" arrival_rate_per_hour="10"'
        ' cargo_mass_kg="25"/></flows>',
    )
    with pytest.raises(ValueError, match="unsupported demand parameter"):
        load_demand_config(path)


# ---------------------------------------------------------------------------
# Path definition: exactly one of OD pair / route
# ---------------------------------------------------------------------------

def test_od_flow_and_route_flow_both_compile(tmp_path):
    path = _demand_file(
        tmp_path,
        "<flows>"
        '<flow flow_id="od" origin="n0" destination="n1" arrival_rate_per_hour="10"/>'
        '<flow flow_id="via_route" route="r0" arrival_rate_per_hour="12"/>'
        "</flows>",
    )
    od_streams = get_od_demand_streams(path)
    route_streams = get_route_demand_streams(path)

    assert [stream["flow_id"] for stream in od_streams] == ["od"]
    assert [stream["flow_id"] for stream in route_streams] == ["via_route"]
    assert route_streams[0]["route_id"] == "r0"
    # A route flow carries no endpoints: the route defines them.
    assert "origin" not in route_streams[0]
    assert "destination" not in route_streams[0]


def test_flow_without_a_path_definition_is_rejected(tmp_path):
    path = _demand_file(
        tmp_path, '<flows><flow flow_id="nowhere" arrival_rate_per_hour="10"/></flows>'
    )
    with pytest.raises(ValueError, match="'nowhere' declares no path"):
        load_demand_config(path)


def test_flow_with_both_path_definitions_is_rejected(tmp_path):
    path = _demand_file(
        tmp_path,
        '<flows><flow flow_id="ambiguous" origin="n0" destination="n1" route="r0"'
        ' arrival_rate_per_hour="10"/></flows>',
    )
    with pytest.raises(ValueError, match="'ambiguous' defines both"):
        load_demand_config(path)


def test_half_specified_od_flow_is_rejected(tmp_path):
    path = _demand_file(
        tmp_path,
        '<flows><flow flow_id="half" origin="n0" arrival_rate_per_hour="10"/></flows>',
    )
    with pytest.raises(ValueError, match="'half' is missing destination"):
        load_demand_config(path)


def test_routing_mode_on_a_route_flow_warns_and_is_ignored(tmp_path, capsys):
    path = _demand_file(
        tmp_path,
        '<flows><flow flow_id="fixed" route="r0" routing_mode="shortest_path"'
        ' arrival_rate_per_hour="10"/></flows>',
    )
    streams = get_route_demand_streams(path)
    out = capsys.readouterr().out

    assert [stream["flow_id"] for stream in streams] == ["fixed"]
    assert "routing_mode" not in streams[0]
    assert "routing_mode is meaningless on a route flow" in out
    assert "'fixed'" in out


# ---------------------------------------------------------------------------
# Flow identity
# ---------------------------------------------------------------------------

def test_flow_ids_auto_generate_in_document_order(tmp_path):
    path = _demand_file(
        tmp_path,
        "<flows>"
        '<flow origin="n0" destination="n1" arrival_rate_per_hour="10"/>'
        '<flow route="r0" arrival_rate_per_hour="11"/>'
        '<flow origin="n1" destination="n0" arrival_rate_per_hour="12"/>'
        "</flows>",
    )
    # One numbering space over the single <flows> list, in document order.
    assert [stream["flow_id"] for stream in get_od_demand_streams(path)] == ["f0", "f2"]
    assert [stream["flow_id"] for stream in get_route_demand_streams(path)] == ["f1"]


def test_authored_and_auto_flow_ids_mix(tmp_path):
    path = _demand_file(
        tmp_path,
        "<flows>"
        '<flow flow_id="peak" origin="n0" destination="n1" arrival_rate_per_hour="10"/>'
        '<flow origin="n1" destination="n0" arrival_rate_per_hour="12"/>'
        "</flows>",
    )
    assert [stream["flow_id"] for stream in get_od_demand_streams(path)] == ["peak", "f1"]


def test_duplicate_authored_flow_ids_are_rejected(tmp_path):
    path = _demand_file(
        tmp_path,
        "<flows>"
        '<flow flow_id="same" origin="n0" destination="n1" arrival_rate_per_hour="10"/>'
        '<flow flow_id="same" route="r0" arrival_rate_per_hour="12"/>'
        "</flows>",
    )
    with pytest.raises(ValueError, match="Duplicate demand flow id 'same'"):
        load_demand_config(path)


def test_authored_id_colliding_with_an_auto_id_is_rejected(tmp_path):
    path = _demand_file(
        tmp_path,
        "<flows>"
        '<flow flow_id="f1" origin="n0" destination="n1" arrival_rate_per_hour="10"/>'
        '<flow origin="n1" destination="n0" arrival_rate_per_hour="12"/>'
        "</flows>",
    )
    with pytest.raises(ValueError, match="Duplicate demand flow id 'f1'"):
        load_demand_config(path)


# ---------------------------------------------------------------------------
# Several flows over one route
# ---------------------------------------------------------------------------

def test_several_flows_share_one_route_and_stay_distinguishable(tmp_path):
    from loft.runtime.simulation import AirspaceSimulation

    path = _demand_file(
        tmp_path,
        "<flows>"
        '<flow flow_id="scheduled_cargo" route="r0" arrival_model="count" count="3"'
        ' begin="0" end="200" vehicle_type="hybrid"/>'
        '<flow flow_id="on_demand_medical" route="r0" arrival_model="count" count="2"'
        ' begin="0" end="200" vehicle_type="hybrid" priority_class="medical"'
        ' priority_rank="10"/>'
        "</flows>",
    )
    sim = AirspaceSimulation(
        _load_fixture_network(),
        demand_file=path,
        total_duration_s=600.0,
    )
    try:
        # Both flows survive validation as separate arrival streams over the
        # same route: nothing dedupes them by route_id.
        assert [stream["flow_id"] for stream in sim.route_arrival_streams] == [
            "scheduled_cargo",
            "on_demand_medical",
        ]
        assert {stream["route_id"] for stream in sim.route_arrival_streams} == {"r0"}

        requests = sim.pop_due_demand_requests(0.0, 600.0)
        by_flow: dict[str, int] = {}
        for request in requests:
            by_flow[request["demand_id"]] = by_flow.get(request["demand_id"], 0) + 1
        assert by_flow == {"scheduled_cargo": 3, "on_demand_medical": 2}
        # Attribution is per flow, not per route.
        assert {request["route_id"] for request in requests} == {"r0"}

        # The flow identity reaches the request ledger, so runtime records
        # stay groupable by demand stream.
        for request in requests:
            record = sim._register_demand_request(request)
            assert record.demand_id == request["demand_id"]
            assert record.snapshot()["demand_id"] == request["demand_id"]
    finally:
        sim.close()


def test_route_flow_diagnostics_name_the_flow(tmp_path, capsys):
    from loft.runtime.simulation import AirspaceSimulation

    path = _demand_file(
        tmp_path,
        "<flows>"
        '<flow flow_id="ghost_a" route="no_such_route" arrival_rate_per_hour="10"/>'
        '<flow flow_id="ghost_b" route="no_such_route" arrival_rate_per_hour="12"/>'
        "</flows>",
    )
    sim = AirspaceSimulation(
        _load_fixture_network(),
        demand_file=path,
        total_duration_s=60.0,
    )
    try:
        out = capsys.readouterr().out
        # Two flows over the same (missing) route are separately identifiable.
        assert "flow 'ghost_a' (route 'no_such_route')" in out
        assert "flow 'ghost_b' (route 'no_such_route')" in out
        assert sim.route_arrival_streams == []
    finally:
        sim.close()


def test_preflight_schedule_rows_carry_the_originating_flow(tmp_path):
    from loft.runtime.simulation import AirspaceSimulation

    path = _demand_file(
        tmp_path,
        "<flows>"
        '<flow flow_id="outbound" origin="n0" destination="n1" arrival_model="count"'
        ' count="3" begin="0" end="200"/>'
        '<flow flow_id="inbound" origin="n1" destination="n0" arrival_model="count"'
        ' count="3" begin="0" end="200"/>'
        "</flows>",
    )
    schedule_path = tmp_path / "preflight_schedule.xml"
    sim = AirspaceSimulation(
        _load_fixture_network(),
        demand_file=path,
        strategic_planning_cfg={"model": "4d_volume", "planning_horizon": 300.0},
        output_cfg={"preflight_schedule": {"file": str(schedule_path)}},
        total_duration_s=300.0,
    )
    try:
        rows = ET.parse(schedule_path).getroot().findall("flight")
        assert rows
        # The positional id stays positional; the flow identity is its own
        # attribute, so the schedule can be grouped by flow.
        assert [row.get("id") for row in rows] == [f"D{i}" for i in range(len(rows))]
        assert {row.get("demand_id") for row in rows} == {"outbound", "inbound"}
    finally:
        sim.close()


def test_public_flow_vocabulary_mirrors_the_compiler_key_sets():
    """The exported FLOW_* sets are the editor's source of truth.

    The Airspace Network Editor generates its per-attribute demand flow
    record from these public names and fails generation on any mismatch, so
    they must stay equal to the private sets the flow compiler actually
    reads. A drift here is a drift in every downstream editing surface.
    """
    from loft.config import loader

    assert loader.FLOW_ARRIVAL_SOURCE_KEYS == frozenset(loader._ARRIVAL_SOURCE_KEYS)
    assert loader.FLOW_ARRIVAL_CONTROL_KEYS == frozenset(loader._ARRIVAL_CONTROL_KEYS)
    assert loader.FLOW_DEMAND_PARAMETER_KEYS == frozenset(loader._DEMAND_PARAMETER_KEYS)
    assert loader.FLOW_PATH_KEYS == frozenset(loader._FLOW_RESERVED_KEYS)

    # The complete vocabulary is the union of the four sets, disjointly.
    groups = [
        loader.FLOW_PATH_KEYS,
        loader.FLOW_ARRIVAL_SOURCE_KEYS,
        loader.FLOW_ARRIVAL_CONTROL_KEYS,
        loader.FLOW_DEMAND_PARAMETER_KEYS,
    ]
    union = set().union(*groups)
    assert sum(len(group) for group in groups) == len(union)

    # flow_defaults() is what an empty <demand_defaults> resolves to: the
    # window keys plus the demand parameters that have static defaults.
    defaults = loader.flow_defaults()
    assert defaults["begin"] == 0.0
    assert defaults["end"] == ""
    assert defaults["vehicle_type"] == "hybrid"
    assert defaults["priority_class"] == "regular"
    assert defaults["priority_rank"] == 0


# ---------------------------------------------------------------------------
# The flow's route reference is `route`, and identity leads the row
# ---------------------------------------------------------------------------
#
# SUMO's split: <route id="r0"/> DEFINES a route's identity, <vehicle
# route="r0"/> REFERENCES one. A flow referencing an authored route therefore
# says route="r0" while the route relation carries route_id="r0". `route_ids`
# became `routes` for the same reason.


def test_a_route_flow_references_the_route_by_route(tmp_path):
    streams = get_route_demand_streams(
        _demand_file(tmp_path, '<flows><flow flow_id="shuttle" route="r0" '
                          'arrival_rate_per_hour="12"/></flows>')
    )
    assert len(streams) == 1
    # The AUTHORED attribute is `route`; the COMPILED stream keeps the runtime
    # spelling route_id, which is the id of the route the flow resolved to and
    # what the runtime, the ACI read model and the output writers publish.
    assert streams[0]["route_id"] == "r0"


@pytest.mark.parametrize(
    "retired,replacement",
    [("route_id", "route"), ("route_ids", "routes")],
)
def test_the_retired_id_suffixed_reference_names_its_replacement(
    tmp_path, retired, replacement
):
    path = _demand_file(
        tmp_path,
        f'<flows><flow flow_id="f0" {retired}="r0" '
        'arrival_rate_per_hour="10"/></flows>',
    )
    with pytest.raises(ValueError) as excinfo:
        get_route_demand_streams(path)
    message = str(excinfo.value)
    assert f"{retired} -> {replacement}" in message
    # The message explains the principle, not just the rename.
    assert "REFERENCES" in message


def test_an_od_flow_lists_candidate_routes_as_routes(tmp_path):
    streams = get_od_demand_streams(
        _demand_file(
            tmp_path,
            '<flows><flow flow_id="spread" origin="n0" destination="n1" '
            'routes="r1,r2" arrival_rate_per_hour="10"/></flows>',
        )
    )
    assert streams[0]["routing_mode"] == "route"
    assert streams[0]["route_ids"] == "r1,r2"


def test_the_exported_path_vocabulary_carries_the_reference_spellings():
    """The editor's schema generator builds its flow record from this export."""
    from loft.config import loader

    assert "route" in loader.FLOW_PATH_KEYS
    assert "routes" in loader.FLOW_PATH_KEYS
    # The _id spellings are gone from the vocabulary entirely, not aliased.
    assert "route_id" not in loader.FLOW_PATH_KEYS
    assert "route_ids" not in loader.FLOW_PATH_KEYS
    assert loader.FLOW_IDENTITY_KEY == "flow_id"
    assert loader.FLOW_IDENTITY_KEY in loader.FLOW_PATH_KEYS


def test_every_authored_flow_row_leads_with_its_identity():
    """RULE-11 over the real tree: identity leads wherever flow_id is authored."""
    from tools import check_conventions

    violations: list = []
    check_conventions.check_identity_leads(violations)
    assert violations == []
