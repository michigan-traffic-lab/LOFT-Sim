"""Tests for operation-strategy input validation and demand service_class."""

import os
import textwrap
from types import SimpleNamespace

import pytest


def _write(tmp_path, name, text):
    path = os.path.join(tmp_path, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(textwrap.dedent(text))
    return path


def test_unsupported_strategy_schema_version_rejected(tmp_path):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        """\
        <?xml version="1.0" encoding="utf-8"?>
        <operation_strategy>
          <strategy_id>test</strategy_id>
          <schema_version>9.9</schema_version>
          <tactical></tactical>
        </operation_strategy>
        """,
    )
    with pytest.raises(ValueError, match="schema_version"):
        load_operation_strategy(path)


def test_strategy_id_and_supported_version_accepted(tmp_path):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        """\
        <?xml version="1.0" encoding="utf-8"?>
        <operation_strategy>
          <strategy_id>test_profile_v2</strategy_id>
          <schema_version>2.0</schema_version>
          <tactical></tactical>
        </operation_strategy>
        """,
    )
    strategy = load_operation_strategy(path)
    assert str(strategy["strategy_id"]) == "test_profile_v2"


def test_strategic_model_and_parameters_resolve_from_v2_file(tmp_path):
    from loft.config.operation_strategy import resolve_operation_strategy_configs

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        """\
        <?xml version="1.0" encoding="utf-8"?>
        <operation_strategy>
          <strategy_id>four_d_test</strategy_id>
          <schema_version>2.0</schema_version>
          <strategic>
            <model>4d_volume</model>
            <parameters><planning_horizon>600</planning_horizon></parameters>
          </strategic>
        </operation_strategy>
        """,
    )
    strategic, tactical, contingency = resolve_operation_strategy_configs(
        {"input": {"operation_strategy_file": path}}
    )
    assert strategic["model"] == "4d_volume"
    assert strategic["strategy_id"] == "four_d_test"
    assert strategic["planning_horizon"] == 600
    assert tactical["corridor_model"] == "newell"
    assert contingency["model"] == "disabled"


@pytest.mark.parametrize(
    ("parameter", "value"),
    [
        ("queue_policy", "not_a_queue"),
        ("capacity_scope", "not_a_scope"),
    ],
)
def test_capacity_strategy_enums_are_strict(tmp_path, parameter, value):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        f"""\
        <?xml version="1.0" encoding="utf-8"?>
        <operation_strategy>
          <strategy_id>strict_capacity_enum</strategy_id>
          <schema_version>2.0</schema_version>
          <strategic>
            <model>capacity_limited_departure</model>
            <parameters><{parameter}>{value}</{parameter}></parameters>
          </strategic>
        </operation_strategy>
        """,
    )
    with pytest.raises(ValueError, match=parameter):
        load_operation_strategy(path)


@pytest.mark.parametrize("capacity", ["auto", "120", "x0.5", "svc1.0"])
def test_dcb_capacity_accepts_canonical_rate_and_scale_forms(tmp_path, capacity):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        f"""\
        <?xml version="1.0" encoding="utf-8"?>
        <operation_strategy>
          <strategy_id>dcb_capacity_form</strategy_id>
          <schema_version>2.0</schema_version>
          <strategic>
            <model>element_centric_dcb</model>
            <parameters>
              <dcb_capacity_per_hour>{capacity}</dcb_capacity_per_hour>
            </parameters>
          </strategic>
        </operation_strategy>
        """,
    )
    assert load_operation_strategy(path)["strategic"]["parameters"][
        "dcb_capacity_per_hour"
    ] in {capacity, float(capacity) if capacity.replace(".", "", 1).isdigit() else capacity}


@pytest.mark.parametrize("capacity", ["x0", "svc-1", "xnan", "scaled"])
def test_dcb_capacity_rejects_invalid_scale_forms(tmp_path, capacity):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        f"""\
        <operation_strategy>
          <strategy_id>bad_dcb_capacity</strategy_id>
          <schema_version>2.0</schema_version>
          <strategic><model>element_centric_dcb</model><parameters>
            <dcb_capacity_per_hour>{capacity}</dcb_capacity_per_hour>
          </parameters></strategic>
        </operation_strategy>
        """,
    )
    with pytest.raises(ValueError, match="dcb_capacity_per_hour"):
        load_operation_strategy(path)


@pytest.mark.parametrize(
    ("fragment", "parameter"),
    [
        (
            "<tactical><defaults><idm_min_gap>-1</idm_min_gap>"
            "</defaults></tactical>",
            "idm_min_gap",
        ),
        (
            '<tactical><class_defaults>'
            '<class name="access_corridor" min_headway="nan"/>'
            "</class_defaults></tactical>",
            "min_headway",
        ),
        (
            '<tactical><class_defaults>'
            '<class name="intersection" protected_zone_timeout="0"/>'
            "</class_defaults></tactical>",
            "protected_zone_timeout",
        ),
        (
            "<contingency><model>threshold_closure</model><parameters>"
            "<nav_quality_min>1.5</nav_quality_min>"
            "</parameters></contingency>",
            "nav_quality_min",
        ),
    ],
)
def test_strategy_numeric_parameters_are_finite_and_in_range(
    tmp_path, fragment, parameter
):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        f"""\
        <?xml version="1.0" encoding="utf-8"?>
        <operation_strategy>
          <strategy_id>strict_numeric</strategy_id>
          <schema_version>2.0</schema_version>
          {fragment}
        </operation_strategy>
        """,
    )
    with pytest.raises(ValueError, match=parameter):
        load_operation_strategy(path)


def test_access_rule_is_not_part_of_operation_strategy_v2(tmp_path):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        """\
        <?xml version="1.0" encoding="utf-8"?>
        <operation_strategy>
          <strategy_id>no_dead_access_rule</strategy_id>
          <schema_version>2.0</schema_version>
          <tactical><class_defaults>
            <class name="vertiport" access_rule="public"/>
          </class_defaults></tactical>
        </operation_strategy>
        """,
    )
    with pytest.raises(ValueError, match="access_rule"):
        load_operation_strategy(path)


def test_legacy_capacity_per_hour_name_is_rejected(tmp_path):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        """\
        <operation_strategy>
          <strategy_id>canonical_capacity_name</strategy_id>
          <schema_version>2.0</schema_version>
          <strategic><model>capacity_limited_departure</model><parameters>
            <capacity_per_hour>12</capacity_per_hour>
          </parameters></strategic>
        </operation_strategy>
        """,
    )
    with pytest.raises(ValueError, match="capacity_per_hour"):
        load_operation_strategy(path)


@pytest.mark.parametrize(
    ("class_name", "field"),
    [
        ("intersection", "min_headway"),
        ("access_corridor", "sequencing_rule"),
    ],
)
def test_class_defaults_reject_fields_from_the_wrong_element_domain(
    tmp_path, class_name, field
):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        f"""\
        <operation_strategy>
          <strategy_id>wrong_class_domain</strategy_id>
          <schema_version>2.0</schema_version>
          <tactical><class_defaults>
            <class name="{class_name}" {field}="10"/>
          </class_defaults></tactical>
        </operation_strategy>
        """,
    )
    with pytest.raises(ValueError, match=field):
        load_operation_strategy(path)


def test_idm_uses_effective_operation_strategy_min_gap():
    from loft.tactics.corridor import CorridorTactic

    corridor = SimpleNamespace(
        speed_mps=15.0,
        min_headway=1.0,
        queue_gap=1.0,
        control_rule="idm",
        active_drones=[],
        length=1000.0,
    )
    own_state = SimpleNamespace(
        dist_on_path=0.0,
        along_path_speed=10.0,
        groundspeed=10.0,
        speed=10.0,
    )
    leader_state = SimpleNamespace(
        dist_on_path=40.0,
        along_path_speed=10.0,
        groundspeed=10.0,
        speed=10.0,
    )
    drone = SimpleNamespace(
        current_corridor_idx=0,
        path_corridors=[corridor],
        aci_target_headway_m=None,
        tactical_cfg={"idm_min_gap": 1.0},
        dynamics=SimpleNamespace(true_state=own_state),
    )
    estimated = SimpleNamespace(**vars(own_state))
    context = {
        "corridor": corridor,
        "intent": SimpleNamespace(nominal_ground_speed_ref=15.0),
        "operational_input": {},
    }
    tactic = CorridorTactic(model="idm")
    tactic._find_closest_leader = lambda *_args, **_kwargs: (
        object(),
        40.0,
        leader_state,
    )

    small_gap_speed = tactic.compute_speed_intent(
        1.0, drone, estimated, context, 0.0
    ).along_speed_ref
    drone.tactical_cfg["idm_min_gap"] = 35.0
    large_gap_speed = tactic.compute_speed_intent(
        1.0, drone, estimated, context, 0.0
    ).along_speed_ref

    assert large_gap_speed < small_gap_speed


@pytest.mark.parametrize(
    ("fragment", "message"),
    [
        ("<unexpected>true</unexpected>", "root key"),
        ("<strategic><mode>poisson</mode></strategic>", "strategic key"),
        (
            "<strategic><model>external_policy</model></strategic>",
            "not a registered strategic model",
        ),
        (
            "<strategic><model>preflight_4d</model></strategic>",
            "not a registered strategic model",
        ),
    ],
)
def test_legacy_or_unknown_strategy_vocabulary_is_rejected(tmp_path, fragment, message):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        f"""\
        <?xml version="1.0" encoding="utf-8"?>
        <operation_strategy>
          <strategy_id>strict_test</strategy_id>
          <schema_version>2.0</schema_version>
          {fragment}
        </operation_strategy>
        """,
    )
    with pytest.raises(ValueError, match=message):
        load_operation_strategy(path)


def test_missing_operation_strategy_uses_safe_simple_defaults():
    from loft.config.operation_strategy import resolve_operation_strategy_configs

    strategic, tactical, contingency = resolve_operation_strategy_configs(
        {"input": {"operation_strategy_file": ""}}
    )
    assert strategic["model"] == ""
    assert strategic["strategy_id"] == ""
    assert tactical["corridor_model"] == "newell"
    assert tactical["vertiport_model"] == "newell"
    assert tactical["intersection_model"] == "fcfs"
    assert contingency["model"] == "disabled"
    assert contingency["enabled"] is False


def test_model_library_separates_demand_arrivals_from_operation_models():
    from loft.runtime.model_library import active_models, available_models

    strategic = available_models()["strategic"]
    assert set(strategic) == {
        "4d_volume",
        "4d_volume_opt",
        "capacity_limited_departure",
        "element_centric_dcb",
    }
    assert "poisson" not in strategic
    assert "external_policy" not in strategic
    assert "preflight_4d" not in strategic
    assert active_models({"input": {"operation_strategy_file": ""}})["strategic"] is None


def test_wrong_xml_root_is_rejected(tmp_path):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        """\
        <?xml version="1.0" encoding="utf-8"?>
        <operating_policy>
          <strategy_id>wrong_root</strategy_id>
          <schema_version>2.0</schema_version>
        </operating_policy>
        """,
    )
    with pytest.raises(ValueError, match="root must be <operation_strategy>"):
        load_operation_strategy(path)


def test_operation_sections_are_rejected_in_simulation_config(tmp_path):
    from loft.config.loader import load_simulation_config

    path = _write(
        str(tmp_path),
        "simulation_config.xml",
        """\
        <?xml version="1.0" encoding="utf-8"?>
        <simulation_config>
          <strategic_planning><model>4d_volume</model></strategic_planning>
        </simulation_config>
        """,
    )
    with pytest.raises(ValueError, match="Operation layers belong"):
        load_simulation_config(path)


def test_zero_match_class_key_binds_to_zero_elements():
    # A network without e.g. priority corridors is completely legal: a class
    # default that matches nothing binds to zero elements, with no error.
    from loft.config.operation_strategy import bind_operation_strategy
    from loft.core.network import AirspaceNetwork

    network, _, _ = AirspaceNetwork.load_osm(
        os.path.join(
            os.path.dirname(__file__), "..",
            "example", "scenarios", "default", "network", "airspace_network_enriched.osm",
        )
    )
    strategy = {
        "tactical": {
            "class_defaults": {
                "class": [{"name": "no_such_corridor_class", "min_headway": 10}],
            },
        },
    }
    summary = bind_operation_strategy(network, strategy)
    assert summary["class_defaults"] == 0


def test_element_override_retired_object_id_key_is_rejected(tmp_path):
    from loft.config.operation_strategy import load_operation_strategy

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        """\
        <?xml version="1.0" encoding="utf-8"?>
        <operation_strategy>
          <strategy_id>retired_override_key</strategy_id>
          <schema_version>2.0</schema_version>
          <tactical><element_overrides><element>
            <object_id>hospital_merge</object_id>
            <min_headway>90</min_headway>
          </element></element_overrides></tactical>
        </operation_strategy>
        """,
    )
    with pytest.raises(ValueError, match="retired shared-ID key.*element_id"):
        load_operation_strategy(path)


def test_element_override_rejects_raw_derived_id_without_echoing_it(tmp_path):
    from loft.config.operation_strategy import load_operation_strategy

    raw_reference = "way:-987654"
    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        f"""\
        <?xml version="1.0" encoding="utf-8"?>
        <operation_strategy>
          <strategy_id>raw_reference</strategy_id>
          <schema_version>2.0</schema_version>
          <tactical><element_overrides><element>
            <element_id>{raw_reference}</element_id>
            <min_headway>90</min_headway>
          </element></element_overrides></tactical>
        </operation_strategy>
        """,
    )

    with pytest.raises(ValueError, match="raw-derived structural reference") as exc_info:
        load_operation_strategy(path)
    assert raw_reference not in str(exc_info.value)


_PRESPLIT_NETWORK_OSM = """\
<?xml version="1.0"?>
<osm version="0.6">
  <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
  <node id="1" lat="42" lon="-83"><tag k="altitude" v="50"/><tag k="node_id" v="N1"/></node>
  <node id="2" lat="42.001" lon="-82.999"><tag k="altitude" v="50"/><tag k="node_id" v="N2"/></node>
  <node id="3" lat="42.002" lon="-82.998"><tag k="altitude" v="50"/><tag k="node_id" v="N3"/></node>
  <way id="10"><nd ref="1"/><nd ref="2"/>
    <tag k="corridor_id" v="west_leg"/>
  </way>
  <way id="11"><nd ref="2"/><nd ref="3"/>
    <tag k="corridor_id" v="east_leg"/>
  </way>
</osm>
"""


def test_element_override_targets_exactly_one_split_sibling(tmp_path):
    # Pre-split corridors are fully independent: an override addressed to one
    # segment id must not leak onto its former sibling.
    from loft.config.operation_strategy import bind_operation_strategy
    from loft.core.network import AirspaceNetwork

    path = _write(str(tmp_path), "presplit.osm", _PRESPLIT_NETWORK_OSM)
    network, _, _ = AirspaceNetwork.load_osm(path)
    assert set(network.corridors) == {"west_leg", "east_leg"}

    strategy = {
        "tactical": {
            "element_overrides": {
                "element": [{"element_id": "west_leg", "min_headway": 77.0}],
            },
        },
    }
    summary = bind_operation_strategy(network, strategy)

    assert summary["element_overrides"] == 1
    assert network.corridors["west_leg"].min_headway == 77.0
    assert network.corridors["east_leg"].min_headway != 77.0


def test_demand_loader_rejects_retired_object_id_keys(tmp_path):
    from loft.config.loader import get_od_demand_streams, get_route_demand_streams

    od_path = _write(
        str(tmp_path),
        "demand_od.xml",
        """\
        <?xml version="1.0" encoding="utf-8"?>
        <demand_config>
          <flows>
            <flow origin_object_id="A" destination="B" arrival_rate_per_hour="10"/>
          </flows>
        </demand_config>
        """,
    )
    with pytest.raises(ValueError, match="retired demand field.*origin_object_id -> origin"):
        get_od_demand_streams(od_path)

    route_path = _write(
        str(tmp_path),
        "demand_route.xml",
        """\
        <?xml version="1.0" encoding="utf-8"?>
        <demand_config>
          <flows>
            <flow route_object_id="mair_to_mm_express" arrival_rate_per_hour="10"/>
          </flows>
        </demand_config>
        """,
    )
    with pytest.raises(ValueError, match="retired demand field.*route_object_id -> route"):
        get_route_demand_streams(route_path)


def test_demand_loader_rejects_raw_derived_ids_without_echoing_them(tmp_path):
    from loft.config.loader import get_od_demand_streams, get_route_demand_streams

    raw_node_reference = "node:-7654321"
    od_path = _write(
        str(tmp_path),
        "demand_od_raw.xml",
        f"""\
        <?xml version="1.0" encoding="utf-8"?>
        <demand_config>
          <flows>
            <flow origin="{raw_node_reference}" destination="destination_node"
                  arrival_rate_per_hour="10"/>
          </flows>
        </demand_config>
        """,
    )
    with pytest.raises(ValueError, match="raw-derived structural reference") as exc_info:
        get_od_demand_streams(od_path)
    assert raw_node_reference not in str(exc_info.value)

    raw_route_reference = "route:-246810"
    route_path = _write(
        str(tmp_path),
        "demand_route_raw.xml",
        f"""\
        <?xml version="1.0" encoding="utf-8"?>
        <demand_config>
          <flows>
            <flow route="{raw_route_reference}" arrival_rate_per_hour="10"/>
          </flows>
        </demand_config>
        """,
    )
    with pytest.raises(ValueError, match="raw-derived structural reference") as exc_info:
        get_route_demand_streams(route_path)
    assert raw_route_reference not in str(exc_info.value)


def test_demand_service_class_accepted_and_threaded(tmp_path):
    from loft.config.loader import get_od_demand_streams, load_demand_config

    path = _write(
        str(tmp_path),
        "demand.xml",
        """\
        <?xml version="1.0" encoding="utf-8"?>
        <demand_config>
          <flows>
            <flow origin="A" destination="B" arrival_rate_per_hour="10"
                  service_class="medical" priority_class="medical"/>
          </flows>
        </demand_config>
        """,
    )
    demand = load_demand_config(path)
    streams = get_od_demand_streams(path)
    assert "od_demand_streams" not in demand
    assert len(streams) == 1
    assert streams[0]["service_class"] == "medical"


def test_osm_loader_warns_and_ignores_embedded_operation_strategy_tags(
    tmp_path, capsys
):
    # Operation-strategy rules embedded in the network are ignored with a
    # warning: they belong in operation_strategy.xml, and the network value
    # must never become an element override behind the strategy's back.
    from loft.core.network import AirspaceNetwork

    path = _write(
        str(tmp_path),
        "strategy_rules_in_network.osm",
        """\
        <?xml version="1.0"?>
        <osm version="0.6">
          <bounds minlat="42" minlon="-83" maxlat="42.01" maxlon="-82.99"/>
          <node id="1" lat="42" lon="-83">
            <tag k="node_type" v="vertiport"/><tag k="altitude" v="0"/>
            <tag k="node_id" v="VP"/>
          </node>
          <node id="2" lat="42.001" lon="-82.999">
            <tag k="node_type" v="waypoint"/><tag k="altitude" v="100"/>
            <tag k="node_id" v="B"/>
          </node>
          <way id="10"><nd ref="1"/><nd ref="2"/>
            
            <tag k="corridor_id" v="C1"/>
            <tag k="min_headway" v="90"/>
          </way>
        </osm>
        """,
    )

    network, _, _ = AirspaceNetwork.load_osm(path)

    out = capsys.readouterr().out
    assert "operation-strategy tag(s) ['min_headway'] are ignored" in out
    assert "operation_strategy.xml" in out
    assert network.corridors["C1"].min_headway is None


# ---------------------------------------------------------------------------
# The authored strategy must equal the effective strategy
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "rejected", "accepted"),
    [
        # Each pair is (the value the runtime silently rewrote, the value it
        # rewrote it to). The loader used to accept the left column and run the
        # right one; both columns now say so out loud.
        ("dcb_release_step", "0.25", "1.0"),
        ("dcb_horizon", "0.5", "1.0"),
        ("dcb_capacity_window", "0.5", "1.0"),
        ("dcb_metering_interval", "0.1", "0.5"),
        ("dcb_default_speed", "0.2", "0.5"),
        ("departure_search_step", "0.05", "0.1"),
        ("burst_window", "0.1", "0.2"),
    ],
)
def test_a_value_the_runtime_cannot_honour_is_rejected_not_clamped(
    tmp_path, key, rejected, accepted
):
    """RULE-9's escape route, closed at the input boundary.

    Every one of these sat under a silent ``max(floor, ...)`` in a policy or
    scheduler constructor while this loader accepted anything positive, so
    ``dcb_release_step = 0.25`` loaded without complaint and ran as 1.0.  The
    clamps were invisible to the convention checker because the value arrives
    as a plain cfg dict rather than through the ``settings`` view.

    The minimums are the clamp values, copied rather than chosen: nothing that
    loaded before this changed loads differently after it.
    """
    from loft.config.operation_strategy import load_operation_strategy

    def _load(value):
        return load_operation_strategy(_write(
            str(tmp_path),
            "operation_strategy.xml",
            f"""\
            <?xml version="1.0" encoding="utf-8"?>
            <operation_strategy strategy_id="floors" schema_version="2.0">
              <strategic model="element_centric_dcb">
                <parameters {key}="{value}"/>
              </strategic>
            </operation_strategy>
            """,
        ))

    with pytest.raises(ValueError, match=key):
        _load(rejected)
    _load(accepted)  # the floor itself is authorable


def test_the_published_dcb_heuristic_configuration_can_be_authored(tmp_path):
    """A 1.0 user must be able to write down the DCB Heur. run the paper reports.

    ``_build_preflight_dcb_schedule`` reads three keys that were in no default
    table and no allowlist, so authoring them in operation_strategy.xml was
    rejected as unknown.  The published sweep sets them on an in-process
    strategic_planning_cfg dict, which never crosses the input boundary -- which
    is both why the configuration worked for the paper and why nobody noticed
    that nobody else could reproduce it.
    """
    from loft.config.operation_strategy import resolve_operation_strategy_configs

    path = _write(
        str(tmp_path),
        "operation_strategy.xml",
        """\
        <?xml version="1.0" encoding="utf-8"?>
        <operation_strategy strategy_id="published_dcb_heur" schema_version="2.0">
          <strategic model="element_centric_dcb_opt">
            <parameters dcb_opt_smoothing_weight="0.0"
                        dcb_opt_spread_target="1.0"
                        dcb_opt_spread_tolerance="240.0"/>
          </strategic>
        </operation_strategy>
        """,
    )
    strategic, _, _ = resolve_operation_strategy_configs(
        {"input": {"operation_strategy_file": path}}, config_base_dir=str(tmp_path)
    )
    assert strategic["dcb_opt_smoothing_weight"] == 0.0
    assert strategic["dcb_opt_spread_target"] == 1.0
    assert strategic["dcb_opt_spread_tolerance"] == 240.0


def test_the_spreading_budget_default_cannot_move_a_run_that_did_not_ask_for_it():
    """240 s is the budget's live default, and it is inert on its own.

    ``_spread_release`` returns the earliest quota-feasible release the moment
    either the target or the budget is 0, and the target defaults to 0.  So a
    strategy that never mentions spreading carries a 240 s budget it never
    spends -- which is what makes it safe to record the real default here
    instead of a 0 that no run has ever used.
    """
    from loft.config.operation_strategy import DEFAULT_STRATEGIC_CONFIG

    assert DEFAULT_STRATEGIC_CONFIG["dcb_opt_spread_target"] == 0.0
    assert DEFAULT_STRATEGIC_CONFIG["dcb_opt_spread_tolerance"] == 240.0


def test_the_spreading_budget_key_carries_no_unit_suffix():
    """RULE-1: SI base units are implicit in a config key.

    The runtime read ``dcb_opt_spread_tolerance_s`` for as long as the key was
    unauthorable, and therefore unchecked by the rule that governs the document
    it belongs to -- every other duration in this table (``separation_time``,
    ``dcb_horizon``, ``max_departure_delay``) carries no suffix.  Adding it to
    the defaults is what put it under the rule.
    """
    from loft.config.operation_strategy import (
        DEFAULT_STRATEGIC_CONFIG,
        _STRATEGIC_MODULE_KEYS,
    )

    assert "dcb_opt_spread_tolerance_s" not in DEFAULT_STRATEGIC_CONFIG
    assert "dcb_opt_spread_tolerance_s" not in _STRATEGIC_MODULE_KEYS
    # And the runtime reads the suffix-free spelling.
    import inspect

    from loft.runtime import simulation

    source = inspect.getsource(simulation.AirspaceSimulation._build_preflight_dcb_schedule)
    assert '"dcb_opt_spread_tolerance"' in source
    assert '"dcb_opt_spread_tolerance_s"' not in source
