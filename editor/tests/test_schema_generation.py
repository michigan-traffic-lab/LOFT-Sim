"""The generated artifacts: schema JSON, JOSM preset, TagChecker ignore file.

``dev-tools/generate_schema.py`` builds all three from the simulator's
vocabulary and ``loft_edit.vocabulary``. These tests pin that the committed
files are what it emits, that ``--check`` is a real in-memory check, and the
properties of the attribute records a documentation generator depends on.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from loft_edit import vocabulary
from loft_edit.contract import LEGACY_ROUTE_RELATION_TYPE, ROUTE_RELATION_TYPE
from loft_edit.paths import JOSM_IGNORE_TAGS, JOSM_PRESET, SCHEMA_JSON
from tests.conftest import FIXTURES, REPO_ROOT, SAMPLE, dev_tool, guarded_files, run_cli

generate_schema = dev_tool("generate_schema")

_PRESET_NS = "{http://josm.openstreetmap.de/tagging-preset-1.0}"
_NS = {"p": "http://josm.openstreetmap.de/tagging-preset-1.0"}


def _schema_on_disk() -> dict:
    return json.loads(SCHEMA_JSON.read_text(encoding="utf-8"))


def _preset_text() -> str:
    return JOSM_PRESET.read_text(encoding="utf-8")


def _all_attribute_records() -> list[tuple[str, str, dict]]:
    return list(generate_schema.iter_attribute_records(_schema_on_disk()))


# ---------------------------------------------------------------------------
# The three files are what the generator emits, and --check is real
# ---------------------------------------------------------------------------


def test_the_committed_artifacts_are_exactly_what_the_generator_renders() -> None:
    rendered = generate_schema.render()
    assert set(rendered) == {SCHEMA_JSON, JOSM_PRESET, JOSM_IGNORE_TAGS}
    for path, text in rendered.items():
        assert path.read_text(encoding="utf-8").replace("\r\n", "\n") == text, (
            f"{path.name} is stale; run 'python dev-tools/generate_schema.py'"
        )
    assert generate_schema.drift() == []


def test_the_check_flag_passes_on_this_tree_and_writes_nothing() -> None:
    import subprocess
    import sys

    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in generate_schema.GENERATED_FILES}
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "dev-tools" / "generate_schema.py"), "--check"],
        capture_output=True, text=True, cwd=str(REPO_ROOT),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "current" in result.stdout
    after = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in generate_schema.GENERATED_FILES}
    assert after == before, "--check must never write"


def test_the_check_flag_detects_drift_and_still_writes_nothing(tmp_path: Path, monkeypatch) -> None:
    """A stale committed file is reported by name, not silently rewritten.

    The previous setup check ran the generator with a ``--check`` flag it did
    not have; the generator ignored the flag and REGENERATED the tracked
    files on every launch, so the "check" was a write. This pins the
    opposite: the comparison runs against copies, one of them edited, and the
    edited copy is still edited afterwards.
    """
    copies = {}
    for path in generate_schema.GENERATED_FILES:
        copy_path = tmp_path / path.name
        copy_path.write_bytes(path.read_bytes())
        copies[path] = copy_path
    stale_copy = copies[JOSM_IGNORE_TAGS]
    stale_copy.write_text(stale_copy.read_text(encoding="utf-8") + "E:not_a_real_key\n", encoding="utf-8")
    stale_digest = hashlib.sha256(stale_copy.read_bytes()).hexdigest()

    monkeypatch.setattr(generate_schema, "SCHEMA_PATH", copies[SCHEMA_JSON])
    monkeypatch.setattr(generate_schema, "PRESET_PATH", copies[JOSM_PRESET])
    monkeypatch.setattr(generate_schema, "IGNORE_TAGS_PATH", stale_copy)
    stale = generate_schema.drift()
    assert stale == [stale_copy], stale
    assert generate_schema.main(["--check"]) == 1
    assert hashlib.sha256(stale_copy.read_bytes()).hexdigest() == stale_digest


def test_regenerating_refuses_to_write_a_stale_description(monkeypatch) -> None:
    before = tuple(p.read_bytes() for p in generate_schema.GENERATED_FILES)
    build_schema = generate_schema.build_schema

    def stale_schema(existing=None):
        schema = build_schema(existing)
        schema["way_types"]["corridor"]["description"] = (
            "Default airspace way class, derived from an arterial_corridor label."
        )
        return schema

    monkeypatch.setattr(generate_schema, "build_schema", stale_schema)
    with pytest.raises(SystemExit) as excinfo:
        generate_schema.main([])
    assert "arterial_corridor" in str(excinfo.value)
    assert tuple(p.read_bytes() for p in generate_schema.GENERATED_FILES) == before


def test_the_runtime_never_imports_the_generator() -> None:
    """The vocabulary tables live in the package; dev-tools is not importable
    from it. A runtime module reaching for the generator would make the
    editor depend on a script that is not installed."""
    for path in (REPO_ROOT / "src" / "loft_edit").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "import generate_schema" not in text, path
        assert "from generate_schema" not in text, path
    # The generator re-exports the tables the tests reach through it.
    for name in ("DEMAND_RENAMED_KEYS", "OUTPUT_KIND_ATTRIBUTES", "CNS_SUFFIX_RENAMED_KEYS",
                 "cns_site_parameter_keys", "attribute", "VALUE_TYPES", "UNITS"):
        assert getattr(generate_schema, name) is getattr(vocabulary, name), name


# ---------------------------------------------------------------------------
# Schema content
# ---------------------------------------------------------------------------


def test_schema_json_is_generated_from_simulator_vocabulary() -> None:
    from loft.core.osm_schema import AIRSPACE_WAY_GATE_TAGS, CANONICAL_NODE_TYPES, CANONICAL_WAY_TYPES

    on_disk = _schema_on_disk()
    assert generate_schema.build_schema(on_disk) == on_disk
    assert on_disk["schema_version"] == "1.0.0"
    assert on_disk["airspace_way_gate_tags"] == list(AIRSPACE_WAY_GATE_TAGS)
    assert set(on_disk["node_types"]) == set(CANONICAL_NODE_TYPES)
    assert list(on_disk["way_types"]) == list(CANONICAL_WAY_TYPES)

    for node_type, entry in on_disk["node_types"].items():
        expected_required = ["node_id", "altitude"]
        expected_creation_defaults = {"node_type": node_type, "altitude": "0"}
        if node_type == "cont_site":
            expected_required += ["vehicle_access", "max_landing_rate_per_hour"]
            expected_creation_defaults.update({"vehicle_access": "all", "max_landing_rate_per_hour": "10"})
        assert entry["required"] == expected_required, node_type
        assert entry["creation_defaults"] == expected_creation_defaults, node_type
        assert not set(entry["optional"]) & set(entry["creation_defaults"]), node_type
    assert "pad_counts" not in on_disk["node_types"]["vertiport"]["optional"]
    assert on_disk["node_types"]["vertiport"]["optional"]["pad_count"]["simulator_default"] == "1"

    shared = on_disk["way_shared_optional_attributes"]
    assert set(shared) == {"nominal_speed", "geofencing_buffer", "vehicle_access"}
    for key, attribute in shared.items():
        assert "simulator_default" in attribute and attribute["default_source"], key
        assert "authoring_default" not in attribute and "default_owner" not in attribute
    for way_type, entry in on_disk["way_types"].items():
        assert set(entry["optional"]) == set(shared), way_type
        assert entry["creation_defaults"] == {"way_type": way_type}
        assert entry["required"] == ["corridor_id"]
    assert "derives" not in on_disk["way_types"]["vertiport_terminal"]["description"]

    infrastructure = on_disk["infrastructure_sites"]
    assert set(infrastructure["site_types"]) == {"comm_site", "nav_site", "surv_site"}
    assert infrastructure["layer_file"] == "network/infrastructure.osm"
    assert infrastructure["required"] == ["node_id", "node_type", "coverage_radius"]
    assert infrastructure["default_model"] == "radius_decay"
    for node_type, site in infrastructure["site_types"].items():
        assert site["creation_defaults"] == {"node_type": node_type, site["model_key"]: "radius_decay", "coverage_radius": "500"}
        for parameters in site["models"].values():
            for key, spec in parameters.items():
                assert "simulator_default" in spec and spec["default_source"], key
                assert "default" not in spec
                assert not key.endswith(("_m", "_s", "_hz", "_db", "_dbm", "_mps", "_bits", "_symbols")), key
    assert "facility_quality_at_distance" in infrastructure["required_parameters"]["coverage_radius"]["required_because"]

    smoothing = on_disk["network_smoothing"]["parameters"]
    assert smoothing["resolution"]["default"] == "10"
    assert set(on_disk["network_smoothing"]["removed_keys"]) == {"num_points", "samples_per_segment", "corridor_types"}

    demand = on_disk["demand"]
    assert set(demand["arrival_models"]) == {"poisson", "uniform", "probability", "count"}
    flow = demand["flow"]
    assert list(flow["required"]) == ["flow_id"]
    assert set(flow["optional"]) == {"arrival_model", "begin", "end", "vehicle_type", "priority_class", "priority_rank", "service_class"}
    assert [choice["keys"] for choice in flow["one_of_groups"]["path"]["choices"]] == [["route"], ["origin", "destination"]]

    assert on_disk["routes"]["discriminator"] == {"type": ROUTE_RELATION_TYPE}
    assert on_disk["output_kinds"]["summary_output"]["attributes"] == {"begin": "", "end": "", "interval": "60"}
    assert on_disk["output_kinds"]["tripinfo_output"]["attributes"] == {"begin": "", "end": ""}
    assert on_disk["output_kinds"]["preflight_schedule"]["attributes"] == {}
    assert {"direction", "priority_corridor", "corridor_type"} <= set(on_disk["simulator_retired_tags_by_kind"]["way"])


def test_creating_a_cns_site_stamps_only_the_required_attributes() -> None:
    assert vocabulary.cns_site_creation_defaults("comm_site", "ppp_2d_sinr") == {
        "node_type": "comm_site", "comm_model": "ppp_2d_sinr", "coverage_radius": "500",
    }
    assert vocabulary.cns_site_creation_defaults("nav_site") == {
        "node_type": "nav_site", "nav_model": "radius_decay", "coverage_radius": "500",
    }
    assert vocabulary.cns_site_creation_defaults("communication_site")["node_type"] == "comm_site"
    assert vocabulary.cns_site_model_for("surv_site", "nonsense") == "radius_decay"
    understood = vocabulary.cns_site_parameter_keys("comm_site")
    assert len(understood) == 27
    for node_type, models in vocabulary.CNS_SITE_MODELS.items():
        for model, parameters in models.items():
            leaked = set(parameters) & set(vocabulary.cns_site_creation_defaults(node_type, model))
            assert leaked <= {"coverage_radius"}, (node_type, model, leaked)


def test_python_creation_defaults_match_the_generated_schema() -> None:
    from loft_edit.contract import (
        NODE_OPTIONAL_SIMULATOR_DEFAULTS,
        NODE_TAG_DEFAULTS,
        WAY_OPTIONAL_SIMULATOR_DEFAULTS,
        WAY_TAG_DEFAULTS,
        default_tag_text,
    )

    on_disk = _schema_on_disk()
    assert set(NODE_TAG_DEFAULTS) == {"node_type"} and set(WAY_TAG_DEFAULTS) == {"way_type"}
    assert WAY_TAG_DEFAULTS["way_type"] in on_disk["way_types"]
    assert NODE_TAG_DEFAULTS["node_type"] in on_disk["node_types"]
    shared = on_disk["way_shared_optional_attributes"]
    for key, value in WAY_OPTIONAL_SIMULATOR_DEFAULTS.items():
        assert default_tag_text(value) == shared[key]["simulator_default"], key
    vertiport_optional = on_disk["node_types"]["vertiport"]["optional"]
    for key, value in NODE_OPTIONAL_SIMULATOR_DEFAULTS.items():
        assert default_tag_text(value) == vertiport_optional[key]["simulator_default"], key


def test_operation_strategy_is_absent_from_the_whole_editor() -> None:
    """This is an AIRSPACE NETWORK editor; it has no vocabulary for operation
    strategy. The family is enumerated FROM THE SIMULATOR."""
    from loft.core.osm_schema import OPERATION_STRATEGY_TAGS

    generated = {
        "schema": SCHEMA_JSON,
        "preset": JOSM_PRESET,
        "validator mapcss": REPO_ROOT / "josm" / "validator" / "loft_airspace.validator.mapcss",
        "style": REPO_ROOT / "josm" / "styles" / "loft_airspace.mapcss",
    }
    for label, path in generated.items():
        text = path.read_text(encoding="utf-8")
        hits = sorted(tag for tag in OPERATION_STRATEGY_TAGS if tag in text)
        assert not hits, f"{label} still names operation-strategy attributes: {hits}"
        assert "operation_strategy" not in text, label
    schema = _schema_on_disk()
    assert "operation_strategy_attributes" not in schema
    validation_source = "\n".join(p.read_text(encoding="utf-8") for p in (REPO_ROOT / "src" / "loft_edit" / "validation").glob("*.py"))
    assert "--operation-strategy" not in validation_source
    assert "LOFT-V-H37" not in validation_source
    assert "OPERATION_STRATEGY_TAGS" not in validation_source
    assert set(OPERATION_STRATEGY_TAGS) <= generate_schema.simulator_retired_terms()
    poisoned = copy.deepcopy(schema)
    poisoned["way_shared_optional_attributes"]["nominal_speed"]["description"] = "Cruise speed, paired with min_headway."
    assert any("min_headway" in problem for problem in generate_schema.audit_descriptions(poisoned))


# ---------------------------------------------------------------------------
# Attribute records: type, unit, defaults
# ---------------------------------------------------------------------------


def test_every_attribute_declares_a_value_type_and_a_unit() -> None:
    records = _all_attribute_records()
    assert len(records) > 100, len(records)
    for path, key, record in records:
        assert record.get("type") in generate_schema.VALUE_TYPES, path
        assert record.get("unit") in generate_schema.UNITS, path
        if record["type"] in generate_schema.NUMERIC_TYPES:
            assert record["unit"] != generate_schema.NOT_A_QUANTITY, path
        else:
            assert record["unit"] == generate_schema.NOT_A_QUANTITY, path
        if record["type"] == "enum":
            assert record.get("values"), path
        assert key


def test_the_removed_default_fields_are_absent_from_the_whole_artifact() -> None:
    dead = generate_schema.REMOVED_ATTRIBUTE_FIELDS
    assert set(dead) == {"authoring_default", "default_owner"}
    found: list[str] = []

    def walk(node, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in dead:
                    found.append(f"{path}/{key}")
                walk(value, f"{path}/{key}")
        elif isinstance(node, list):
            for index, item in enumerate(node):
                walk(item, f"{path}/{index}")

    walk(_schema_on_disk(), "")
    assert not found, found
    for field in dead:
        with pytest.raises(ValueError, match=field):
            generate_schema.attribute("x", type="float", unit="m", **{field: "anything"})


@pytest.mark.parametrize(
    ("path", "expected_type", "expected_unit"),
    [
        ("required_attributes/altitude", "float", "m"),
        ("required_attributes/max_landing_rate_per_hour", "float", "1/h"),
        ("way_shared_optional_attributes/nominal_speed", "float", "m/s"),
        ("way_shared_optional_attributes/geofencing_buffer", "float", "m"),
        ("node_types/vertiport/optional/pad_count", "integer", "dimensionless"),
        ("node_types/waypoint/optional/smoothing_weight", "float", "dimensionless"),
        ("node_types/waypoint/optional/smoothing_anchor", "boolean", "none"),
        ("network_smoothing/parameters/resolution", "float", "m"),
        ("infrastructure_sites/required_parameters/coverage_radius", "float", "m"),
        ("infrastructure_sites/site_types/comm_site/models/ppp_2d_sinr/transmit_power", "float", "dBm"),
        ("demand/flow/arrival_parameters/arrival_rate", "float", "1/s"),
        ("demand/flow/arrival_parameters/arrival_rate_per_hour", "float", "1/h"),
    ],
)
def test_spot_checked_units_and_types(path, expected_type, expected_unit) -> None:
    records = {record_path: record for record_path, _, record in _all_attribute_records()}
    assert path in records, sorted(records)[:10]
    assert records[path]["type"] == expected_type
    assert records[path]["unit"] == expected_unit


def test_value_types_match_how_the_simulator_actually_parses() -> None:
    from loft.core.osm_schema import parse_canonical_bool, parse_finite_float, parse_positive_integer

    schema = _schema_on_disk()
    assert schema["node_types"]["vertiport"]["optional"]["pad_count"]["type"] == "integer"
    assert parse_positive_integer("3") == 3 and parse_positive_integer("3.0") is None
    assert schema["node_types"]["waypoint"]["optional"]["smoothing_weight"]["type"] == "float"
    assert parse_finite_float("1.5") == 1.5
    for record in (schema["node_types"]["waypoint"]["optional"]["smoothing_anchor"], schema["network_smoothing"]["parameters"]["smooth_z"]):
        assert record["type"] == "boolean" and record["values"] == ["true", "false"]
        for text in record["values"]:
            assert parse_canonical_bool(text) is not None


def test_booleans_are_true_false_everywhere_and_never_osm_yes_no() -> None:
    from loft.core.osm_schema import parse_canonical_bool

    assert parse_canonical_bool("yes") is None and parse_canonical_bool("True") is None
    for path, _, record in _all_attribute_records():
        if record["type"] == "boolean":
            assert record["values"] == ["true", "false"], path
    preset = _preset_text()
    assert 'values="yes,no"' not in preset and 'values="true,false"' in preset
    for network in (SAMPLE / "network" / "airspace_network.osm", FIXTURES / "valid_airspace_network.osm"):
        root = ET.parse(network).getroot()
        for element in list(root.findall("node")) + list(root.findall("way")):
            tags = {t.get("k"): t.get("v") for t in element.findall("tag")}
            if "smoothing_anchor" in tags:
                assert tags["smoothing_anchor"] in {"true", "false"}


def test_declared_bounds_are_only_the_ones_the_simulator_enforces(tmp_path: Path) -> None:
    import contextlib
    import io

    from loft_edit.contract import airspace_network_class

    spec = _schema_on_disk()["way_shared_optional_attributes"]["geofencing_buffer"]
    assert spec.get("nonnegative") is True and "positive" not in spec
    network_path = tmp_path / "zero_buffer.osm"
    network_path.write_text(
        "<?xml version='1.0' encoding='UTF-8'?>\n<osm version='0.6'>\n"
        "  <bounds minlat='42.26' minlon='-83.76' maxlat='42.32' maxlon='-83.68'/>\n"
        "  <node id='1' lat='42.28' lon='-83.74' version='1'><tag k='node_id' v='n1'/><tag k='node_type' v='waypoint'/><tag k='altitude' v='0'/></node>\n"
        "  <node id='2' lat='42.29' lon='-83.73' version='1'><tag k='node_id' v='n2'/><tag k='node_type' v='waypoint'/><tag k='altitude' v='0'/></node>\n"
        "  <way id='10' version='1'><nd ref='1'/><nd ref='2'/><tag k='way_type' v='corridor'/><tag k='corridor_id' v='c1'/><tag k='geofencing_buffer' v='0'/></way>\n"
        "</osm>\n",
        encoding="utf-8",
    )
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        airspace_network_class().load_osm(str(network_path))
    assert "geofencing_buffer" not in sink.getvalue()


def test_the_documentation_parameter_table_can_be_generated_mechanically() -> None:
    schema = _schema_on_disk()
    contract = schema["attribute_record"]
    assert contract["tables"] == list(generate_schema.ATTRIBUTE_TABLE_PATHS)
    assert contract["value_types"] == list(generate_schema.VALUE_TYPES)
    assert contract["units"] == list(generate_schema.UNITS)
    records = list(generate_schema.iter_attribute_records(schema))
    for pattern in contract["tables"]:
        prefix = pattern.split("*")[0]
        assert any(path.startswith(prefix) for path, _, _ in records), pattern


# ---------------------------------------------------------------------------
# Description staleness auditor
# ---------------------------------------------------------------------------


def test_the_shipped_descriptions_name_only_current_vocabulary() -> None:
    assert generate_schema.audit_descriptions(_schema_on_disk()) == []


def test_the_auditor_fires_on_the_description_that_actually_went_stale() -> None:
    schema = copy.deepcopy(_schema_on_disk())
    schema["way_types"]["vertiport_terminal"]["description"] = (
        "Explicit vertiport terminal way. Legacy corridor_type=vertiport_interface derives this way_type silently."
    )
    problems = generate_schema.audit_descriptions(schema)
    assert len(problems) == 2, problems
    assert any("vertiport_interface" in p for p in problems)
    assert any("corridor_type" in p and "retired term" in p for p in problems)


def test_the_auditor_fires_on_a_tag_the_simulator_has_retired() -> None:
    assert {"pad_counts", "nominal_speed_mps", "object_id", "resource_type"} <= generate_schema.simulator_retired_terms()
    schema = copy.deepcopy(_schema_on_disk())
    schema["way_shared_optional_attributes"]["nominal_speed"]["description"] = "Cruise speed target; formerly spelled nominal_speed_mps."
    problems = generate_schema.audit_descriptions(schema)
    assert len(problems) == 1 and "nominal_speed_mps" in problems[0] and "retired term" in problems[0]


def test_the_auditor_fires_on_a_reference_to_a_key_that_does_not_exist() -> None:
    schema = copy.deepcopy(_schema_on_disk())
    schema["node_types"]["vertiport"]["optional"]["pad_count"]["description"] = "Vertiport pad capacity; see also the landing_pads attribute."
    problems = generate_schema.audit_descriptions(schema)
    assert len(problems) == 1 and "landing_pads" in problems[0]


def test_the_auditor_allows_a_retired_term_inside_the_block_that_buries_it() -> None:
    schema = _schema_on_disk()
    assert "num_points" in schema["network_smoothing"]["removed_keys"]
    assert generate_schema.RETIRED_TERM_EXEMPTIONS["way_types"] == frozenset({"corridor_types"})


# ---------------------------------------------------------------------------
# The JOSM preset
# ---------------------------------------------------------------------------


def _preset_closed_value_lists() -> tuple[dict, set]:
    root = ET.parse(JOSM_PRESET).getroot()
    assert root.tag == f"{_PRESET_NS}presets"
    closed: dict[str, set] = {}
    multi: set = set()
    for element_name in ("combo", "multiselect"):
        for element in root.iter(f"{_PRESET_NS}{element_name}"):
            key = str(element.get("key"))
            closed.setdefault(key, set()).update(v.strip() for v in str(element.get("values") or "").split(",") if v.strip())
            if element_name == "multiselect":
                multi.add(key)
    return closed, multi


def test_josm_preset_is_generated_from_the_schema() -> None:
    schema = _schema_on_disk()
    assert generate_schema.build_preset(schema) == _preset_text()
    root = ET.parse(JOSM_PRESET).getroot()

    vertiport = root.find(".//p:item[@name='Vertiport']", _NS)
    assert vertiport is not None
    id_field = vertiport.find("p:text[@key='node_id']", _NS)
    assert id_field is not None and id_field.get("required") != "true"
    assert vertiport.find("p:text[@key='altitude']", _NS).get("default") == "0"
    for key in ("pad_count", "smoothing_weight", "smoothing_anchor"):
        field = vertiport.find(f"*[@key='{key}']", _NS)
        assert field is not None and field.get("default") is None, key
        assert "unset =" in str(field.get("text", "")), key
    assert vertiport.find("p:check[@key='smoothing_anchor']", _NS) is None

    corridor_item = root.find(".//p:item[@name='Corridor']", _NS)
    terminal_item = root.find(".//p:item[@name='Vertiport Terminal']", _NS)
    for item, way_type in ((corridor_item, "corridor"), (terminal_item, "vertiport_terminal")):
        assert item.find("p:key[@key='way_type']", _NS).get("value") == way_type
        for key in ("nominal_speed", "geofencing_buffer", "vehicle_access"):
            field = item.find(f"*[@key='{key}']", _NS)
            assert field is not None and field.get("default") is None, key
        for retired in ("corridor_type", "direction", "priority_corridor"):
            assert item.find(f"*[@key='{retired}']", _NS) is None, retired

    # No node/way preset stamps anything beyond the discriminator + required.
    for item_name in ("Vertiport", "Corridor", "Controlled Node", "Diverging Point", "Vertiport Terminal"):
        item = root.find(f".//p:item[@name='{item_name}']", _NS)
        assert item is not None, item_name
        defaulted = {child.get("key") for child in item if child.get("default") is not None}
        assert defaulted <= {"altitude"}, f"{item_name} pre-fills {defaulted}"

    # CNS sites: the model key and coverage_radius are pre-filled, nothing else.
    for item_name, (model_key, a_model) in {
        "Communication Site": ("comm_model", "ppp_2d_sinr"),
        "Navigation Site": ("nav_model", "rtk_single_base"),
        "Surveillance Site": ("surv_model", "remote_id_network_receiver"),
    }.items():
        item = root.find(f".//p:item[@name='{item_name}']", _NS)
        assert item is not None, item_name
        defaulted = {child.get("key") for child in item if child.get("default") is not None}
        assert defaulted == {model_key, "coverage_radius"}, f"{item_name} pre-fills {defaulted}"
        model_field = item.find(f"p:combo[@key='{model_key}']", _NS)
        assert model_field.get("default") == "radius_decay" and a_model in str(model_field.get("values", ""))
        assert item.find("p:text[@key='node_id']", _NS).get("required") != "true"
    comm_item = root.find(".//p:item[@name='Communication Site']", _NS)
    for key in ("packet_size", "channel_group", "scheduler_interval", "noise_power"):
        field = comm_item.find(f"*[@key='{key}']", _NS)
        assert field is not None and field.get("default") is None and "unset =" in str(field.get("text", "")), key

    # Presets never author non-functional tags on airspace or CNS objects.
    assert root.findall(".//p:text[@key='name']", _NS) == []
    for dead in ("airspace", "resource_type", "service_class", "priority_level", "object_type", "comm_level", "nav_level", "surv_level"):
        for element in ("key", "text", "combo"):
            assert root.findall(f".//p:{element}[@key='{dead}']", _NS) == [], dead
    for legacy_name in ("Priority Corridor", "Arterial Corridor", "Access Corridor", "Vertiport Interface Corridor"):
        assert root.find(f".//p:item[@name='{legacy_name}']", _NS) is None


def test_the_contingency_landing_site_preset_pre_fills_its_required_attributes() -> None:
    """Bug fix, pinned. The schema marks ``vehicle_access`` and
    ``max_landing_rate_per_hour`` required for ``cont_site``, but the preset
    offered only ``node_id``/``altitude``, so a site created from the palette
    failed LOFT-V-H07 the moment it was validated. The required fields keep a
    ``default=`` pre-fill because required attributes are always written; the
    vehicle set is a <multiselect> because its value is a comma-separated SET."""
    root = ET.parse(JOSM_PRESET).getroot()
    item = root.find(".//p:item[@name='Contingency Landing Site']", _NS)
    assert item is not None
    assert item.find("p:key[@key='node_type']", _NS).get("value") == "cont_site"
    defaulted = {child.get("key"): child.get("default") for child in item if child.get("default") is not None}
    assert defaulted == {"altitude": "0", "vehicle_access": "all", "max_landing_rate_per_hour": "10"}
    access = item.find("p:multiselect[@key='vehicle_access']", _NS)
    assert access is not None and access.get("delimiter") == ","
    assert {"all", "quadrotor", "fixed_wing", "hybrid"} <= set(access.get("values").split(","))
    rate = item.find("p:text[@key='max_landing_rate_per_hour']", _NS)
    assert rate is not None and "(1/h)" in rate.get("text")
    # ... and the free-value key reaches the TagChecker ignore file, so JOSM
    # does not report the pre-fill as the only legal value.
    ignored = {line[2:] for line in JOSM_IGNORE_TAGS.read_text(encoding="utf-8").splitlines() if line.startswith("E:")}
    assert "max_landing_rate_per_hour" in ignored
    # The schema agrees about what is required, and so does the validator.
    schema = _schema_on_disk()
    assert schema["node_types"]["cont_site"]["required"] == ["node_id", "altitude", "vehicle_access", "max_landing_rate_per_hour"]


def test_the_palette_offers_no_waypoint_but_the_vocabulary_keeps_one() -> None:
    root = ET.fromstring(_preset_text())
    assert root.find(".//p:item[@name='Waypoint']", _NS) is None
    for key in root.findall(".//p:key[@key='node_type']", _NS):
        assert key.get("value") != "waypoint"
    assert "waypoint" not in {entry[0] for entry in generate_schema._NODE_TYPE_PRESETS}
    for item_name in ("Vertiport", "Contingency Landing Site", "Controlled Node", "Diverging Point"):
        assert root.find(f".//p:item[@name='{item_name}']", _NS) is not None
    schema = _schema_on_disk()
    assert schema["node_types"].get("waypoint") is not None
    assert "waypoint" in schema["required_attributes"]["node_type"]["values"]
    exempt = {line[2:].strip() for line in JOSM_IGNORE_TAGS.read_text(encoding="utf-8").splitlines() if line.startswith("E:")}
    assert set(generate_schema.free_value_vocabulary_keys(schema)) <= exempt


def test_no_magnitude_declares_a_closed_preset_value_list() -> None:
    closed, multi = _preset_closed_value_lists()
    assert closed
    types_by_key: dict = {}
    for _, key, record in _all_attribute_records():
        types_by_key.setdefault(key, set()).add(record["type"])
    for magnitude in ("nominal_speed", "geofencing_buffer", "coverage_radius", "pad_count", "smoothing_weight",
                      "altitude", "transmit_power", "path_loss_exponent", "max_landing_rate_per_hour"):
        assert types_by_key[magnitude] <= {"integer", "float"}, magnitude
        assert magnitude not in closed, magnitude
    for key, declared in types_by_key.items():
        if key in closed:
            assert not (declared & {"integer", "float"}), (key, declared)


def test_the_preset_field_type_gate_refuses_a_magnitude_with_values() -> None:
    for numeric in (generate_schema.TYPE_FLOAT, generate_schema.TYPE_INTEGER):
        with pytest.raises(ValueError, match="must not enumerate values"):
            generate_schema.attribute("probe", type=numeric, unit="m", values=["1", "2"])
    with pytest.raises(SystemExit, match="carrying a value list"):
        generate_schema._preset_value_list("nominal_speed", {"type": generate_schema.TYPE_FLOAT, "values": ["9"]})
    assert generate_schema._preset_value_list("way_type", {"type": generate_schema.TYPE_ENUM, "values": ["corridor"]}) == ["corridor"]


def test_vehicle_access_is_a_multiselect_because_its_value_is_a_set() -> None:
    closed, multi = _preset_closed_value_lists()
    assert "vehicle_access" in closed and "vehicle_access" in multi
    assert {"all", "quadrotor", "fixed_wing", "hybrid"} <= closed["vehicle_access"]
    spec = _schema_on_disk()["way_shared_optional_attributes"]["vehicle_access"]
    assert spec["type"] == "string" and spec["multi_value"] is True
    root = ET.parse(JOSM_PRESET).getroot()
    delimiters = {e.get("delimiter") for e in root.iter(f"{_PRESET_NS}multiselect") if e.get("key") == "vehicle_access"}
    assert delimiters == {","}


def test_shipped_documents_author_no_value_outside_a_preset_list() -> None:
    closed, multi = _preset_closed_value_lists()
    networks = [p for p in guarded_files() if p.suffix == ".osm" and p.name != "ann_arbor_north_campus.osm"]
    assert len(networks) >= 3, networks
    findings, broken_findings = [], []
    for relative in networks:
        root = ET.parse(REPO_ROOT / relative).getroot()
        for element in root.iter():
            for tag in element.findall("tag"):
                key = str(tag.get("k"))
                raw = str(tag.get("v") or "")
                if key not in closed:
                    continue
                for part in (raw.split(",") if key in multi else [raw]):
                    part = part.strip()
                    if part and part not in closed[key]:
                        (broken_findings if "broken" in relative.name else findings).append((relative.as_posix(), key, raw))
    assert not findings, findings
    assert broken_findings, "the broken fixture should still carry a bad value"


def test_a_free_value_preset_key_is_exempted_from_josms_value_check() -> None:
    preset_text = _preset_text()
    cfg = JOSM_IGNORE_TAGS.read_text(encoding="utf-8")
    assert cfg.startswith("# JOSM IgnoreTags\n")
    assert cfg == generate_schema.build_ignore_tags(preset_text)
    listed = {line[2:].strip() for line in cfg.splitlines() if line.startswith("E:")}
    schema = _schema_on_disk()
    declared = set(generate_schema.free_value_preset_keys(preset_text)) | set(generate_schema.demand_flow_ignore_keys(schema))
    assert listed == declared, listed ^ declared
    assert {"altitude", "vehicle_access", "max_landing_rate_per_hour"} <= listed
    closed, multi = _preset_closed_value_lists()
    for key in sorted(closed):
        if key not in multi:
            assert key not in listed, key
    assert "nav_model" in closed and "nav_model" not in listed
    tag_scoped = {line[2:].strip() for line in cfg.splitlines() if line.startswith("K:")}
    assert "node_type=waypoint" in tag_scoped and "node_type" not in listed
    expected = {f"{k}={v}" for k, v in generate_schema.undeclared_discriminator_values(preset_text, schema)}
    assert tag_scoped == expected


def test_the_route_preset_and_the_demand_flow_vocabulary_are_both_declared() -> None:
    preset = _preset_text()
    ignored = {line[2:].strip() for line in JOSM_IGNORE_TAGS.read_text(encoding="utf-8").splitlines() if line.startswith("E:")}
    flow = _schema_on_disk()["demand"]["flow"]
    for key in [*flow["required"], *flow["optional"], *flow["path_attributes"], *flow["arrival_parameters"]]:
        assert key in ignored, key
    assert "Demand Flow Attributes" not in preset and '<group name="Demand"' not in preset
    assert '<item name="Route" type="relation"' in preset
    assert f'<key key="type" value="{ROUTE_RELATION_TYPE}"/>' in preset
    assert f'<key key="type" value="{LEGACY_ROUTE_RELATION_TYPE}"/>' not in preset
    route_item = preset.split('<item name="Route" type="relation"', 1)[1].split("</item>", 1)[0]
    assert "<roles>" in route_item and '<role key=""' in route_item
    assert route_item.rstrip().endswith("</roles>")


def test_cns_site_preset_items_are_complete() -> None:
    preset = _preset_text()
    infrastructure = _schema_on_disk()["infrastructure_sites"]
    group = preset.split('<group name="Infrastructure"', 1)[1].split("</group>", 1)[0]
    assert "network/infrastructure.osm" in group
    for site_type, site in sorted(infrastructure["site_types"].items()):
        item = group.split(f'<key key="node_type" value="{site_type}"/>', 1)
        assert len(item) == 2, site_type
        item = item[1].split("</item>", 1)[0]
        assert 'key="node_id"' in item and f'<combo key="{site["model_key"]}"' in item
        for key in infrastructure["required_parameters"]:
            assert f'key="{key}"' in item, (site_type, key)


def test_no_editor_facing_label_carries_the_product_name() -> None:
    mapcss = (REPO_ROOT / "josm" / "validator" / "loft_airspace.validator.mapcss").read_text(encoding="utf-8")
    messages = re.findall(r'tr\("([^"]+)"\)', mapcss)
    assert messages
    for message in messages:
        assert not message.startswith("LOFT") and "LOFT-Sim" not in message, message
    for label in re.findall(r'\stext="([^"]*)"', _preset_text()):
        assert not label.startswith("LOFT "), label


def test_the_preset_labels_and_hints_carry_the_unit() -> None:
    """With the unit suffixes gone from the keys, [unset = 40 m] is the one
    place a JOSM user would otherwise have to guess metres against feet. The
    freshness check cannot catch a regression here: it only compares the
    committed preset with what the generator renders now."""
    preset = _preset_text()

    assert 'text="Altitude (m)"' in preset
    assert 'text="Geofencing buffer (m) [unset = 40 m]"' in preset
    assert 'text="Nominal speed (m/s) [unset = 17 m/s]"' in preset
    assert 'text="Transmit power (dBm) [unset = 30 dBm]"' in preset
    assert 'text="Coverage radius (m)"' in preset
    # A unitless attribute gets no bogus suffix...
    assert 'text="Max quality [unset = 0.85]"' in preset
    # ...and neither does a SYMBOLIC default, which already carries its unit.
    assert "unset = coverage_radius m" not in preset
    assert "unset = coverage_radius / 2 m" not in preset
    assert 'text="Max interference range (m) [unset = coverage_radius]"' in preset
    assert 'text="Remote id d50 (m) [unset = coverage_radius / 2]"' in preset


def test_a_site_field_shared_by_models_names_each_models_default() -> None:
    """One Navigation Site field serves both nav models, and an unset
    max_quality is 0.85 under radius_decay but 0.95 under rtk_single_base.
    The label names both, default model first, instead of telling an
    rtk_single_base user the radius_decay number."""
    schema = _schema_on_disk()
    nav = schema["infrastructure_sites"]["site_types"]["nav_site"]
    assert nav["default_model"] == "radius_decay"
    for key in ("max_quality", "min_quality"):
        assert (
            nav["models"]["radius_decay"][key]["simulator_default"]
            != nav["models"]["rtk_single_base"][key]["simulator_default"]
        ), key
    root = ET.parse(JOSM_PRESET).getroot()
    item = root.find(".//p:item[@name='Navigation Site']", _NS)
    assert item is not None
    labels = {field.get("key"): field.get("text") for field in item if field.get("key")}
    for key, label in (("max_quality", "Max quality"), ("min_quality", "Min quality")):
        radius = nav["models"]["radius_decay"][key]["simulator_default"]
        rtk = nav["models"]["rtk_single_base"][key]["simulator_default"]
        assert labels[key] == f"{label} [unset = {radius}; rtk_single_base: {rtk}]"
    # A field every model inherits identically keeps the ordinary label.
    comm = root.find(".//p:item[@name='Communication Site']", _NS)
    assert comm.find("p:text[@key='max_quality']", _NS).get("text") == "Max quality [unset = 0.85]"


def test_the_demand_description_names_the_authored_flow_attribute() -> None:
    """A flow's path attribute is ``route``; route_id is the RELATION's tag
    and a retired flow spelling the simulator rejects."""
    demand = _schema_on_disk()["demand"]
    assert "route" in demand["flow"]["path_attributes"]
    assert demand["renamed_keys"]["route_id"] == "route"
    description = demand["description"]
    assert "OR as route_id" not in description
    assert "OR as route (the route_id of a route relation)" in description
