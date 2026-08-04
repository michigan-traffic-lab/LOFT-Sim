"""The XSDs must describe the loader, and every shipped config must obey them.

Validation used to be hand-written twice -- once in the simulator loader and
once in the editor validator -- with no machine-readable schema between them.
That is the drift class that produced several bugs. ``tools/generate_xsd.py``
now derives the schemas from the loader's own definitions, and this file is
the gate that keeps the derivation honest:

* the checked-in schemas must match what the generator produces *today*, so a
  new key in the loader fails CI until the schema is regenerated;
* every shipped configuration file must validate;
* the schemas must actually reject the error classes they exist to catch --
  a schema that accepts everything passes the first two checks trivially;
* the one section that had no declarative source in the code
  (``<network_smoothing>``) must not drift from the table that now defines it.
"""

from __future__ import annotations

import ast
from pathlib import Path
import sys

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import generate_xsd  # noqa: E402

from loft.config import loader  # noqa: E402
from loft.core.network import AirspaceNetwork  # noqa: E402


SCHEMAS = generate_xsd.generate()
SHIPPED = generate_xsd.shipped_config_files()


# ---------------------------------------------------------------------------
# The schemas describe the code they are generated from
# ---------------------------------------------------------------------------


def test_checked_in_schemas_are_current():
    """A key added to the loader must not silently leave the schema behind."""
    outdated = generate_xsd.stale(SCHEMAS)
    if outdated:
        diffs = "\n\n".join(
            generate_xsd.diff_for(name, SCHEMAS[name]) for name in outdated
        )
        pytest.fail(
            "schema/ is stale with respect to the definitions it is generated "
            f"from. Run: python tools/generate_xsd.py\n\n{diffs}"
        )


def test_a_schema_exists_for_every_config_root_in_the_tree():
    for relative in SHIPPED:
        assert generate_xsd.schema_for(relative) is not None, relative
    assert set(SCHEMAS) == set(generate_xsd.ROOT_TO_SCHEMA.values())


def test_every_simulation_section_and_attribute_is_in_the_schema():
    """Guards the generator itself: a section it forgot would go unvalidated."""
    text = SCHEMAS["simulation_config.xsd"]
    for section, body in loader.DEFAULT_SIMULATION_CONFIG.items():
        assert f'name="{section}"' in text, section
        if section == "output":
            continue
        for key, value in body.items():
            if isinstance(value, dict):
                assert f'name="{key}"' in text, f"{section}.{key}"
            else:
                assert f'name="{key}"' in text, f"{section}.{key}"


def test_every_output_kind_is_its_own_declared_element():
    """The element NAME is the kind, so each kind is a declared element."""
    text = SCHEMAS["simulation_config.xsd"]
    for kind in loader.OUTPUT_KINDS:
        assert f'<xs:element name="{kind}" type="output_{kind}Row"' in text, kind


def test_each_output_kind_declares_exactly_the_window_it_honours():
    """Naming the record after its kind removed the XSD-1.0 union looseness."""
    text = SCHEMAS["simulation_config.xsd"]
    for kind, window in loader.OUTPUT_WINDOW_KEYS.items():
        start = text.index(f'<xs:complexType name="output_{kind}Row">')
        block = text[start:text.index("</xs:complexType>", start)]
        assert f'name="{loader.OUTPUT_PATH_KEY}"' in block, kind
        for parameter in ("begin", "end", "interval"):
            declared = f'name="{parameter}"' in block
            assert declared == (parameter in window), (kind, parameter)


# ---------------------------------------------------------------------------
# Every shipped configuration validates
# ---------------------------------------------------------------------------


def test_there_are_shipped_configs_to_validate():
    assert len(SHIPPED) >= 30, SHIPPED


@pytest.mark.parametrize("relative", SHIPPED, ids=SHIPPED)
def test_shipped_config_validates_against_its_schema(relative):
    xmlschema = pytest.importorskip(
        "xmlschema", reason='install with: pip install -e ".[dev]"'
    )
    name = generate_xsd.schema_for(relative)
    schema = xmlschema.XMLSchema(str(REPO_ROOT / "schema" / name))
    schema.validate(str(REPO_ROOT / relative))


# ---------------------------------------------------------------------------
# The schemas actually reject things
# ---------------------------------------------------------------------------


_REJECTED = {
    "unknown option": (
        '<simulation_config><time><nonsense value="1"/></time></simulation_config>'
    ),
    "unknown section": (
        '<simulation_config><wibble><a value="1"/></wibble></simulation_config>'
    ),
    "value in element text": (
        "<simulation_config><time><step>0.2</step></time></simulation_config>"
    ),
    # The retired attribute-row form of a section: a section GROUPS.
    "settings as section attributes": (
        '<simulation_config><time step="0.2"/></simulation_config>'
    ),
    # An option carries its value in @value, so a bare element is not a value.
    "option without a value": (
        "<simulation_config><time><step/></time></simulation_config>"
    ),
    "SI unit suffix on a key": (
        '<simulation_config><separation><safe_headway_s value="90"/></separation>'
        "</simulation_config>"
    ),
    "unknown output kind": (
        '<simulation_config><output><nope file="x.xml"/></output>'
        "</simulation_config>"
    ),
    "retired output kind": (
        '<simulation_config><output><summary file="x.xml"/></output>'
        "</simulation_config>"
    ),
    # Each output kind now declares exactly the window it honours, so the
    # schema itself rejects a parameter the kind cannot honour.
    "sampling window the kind cannot honour": (
        '<simulation_config><output><preflight_schedule file="x.xml" interval="60"/>'
        "</output></simulation_config>"
    ),
    "bound violated": (
        '<simulation_config><time><step value="-1"/></time></simulation_config>'
    ),
    "1 for a boolean": (
        '<simulation_config><runtime><gui value="1"/></runtime></simulation_config>'
    ),
    "retired flat key": '<simulation_config gui="false"/>',
}


@pytest.mark.parametrize("label", sorted(_REJECTED), ids=sorted(_REJECTED))
def test_simulation_schema_rejects(label):
    xmlschema = pytest.importorskip("xmlschema")
    schema = xmlschema.XMLSchema(str(REPO_ROOT / "schema" / "simulation_config.xsd"))
    with pytest.raises(Exception):
        schema.validate(_REJECTED[label])


def test_simulation_schema_accepts_a_correct_document():
    """The rejection tests are worthless if the schema rejects everything."""
    xmlschema = pytest.importorskip("xmlschema")
    schema = xmlschema.XMLSchema(str(REPO_ROOT / "schema" / "simulation_config.xsd"))
    schema.validate(
        "<simulation_config>"
        '<input><network_file value="a.osm"/><demand_file value="d.xml"/></input>'
        '<runtime><gui value="false"/><random_seed value="2002"/></runtime>'
        '<time><step value="0.2"/><total_duration value="60.0"/><end value=""/></time>'
        '<uncertainty><enabled value="true"/>'
        '<nav><position_error_std value="2.0"/></nav></uncertainty>'
        '<output><summary_output file="s.xml" interval="60"/>'
        '<tripinfo_output file="t.xml" begin="10" end="50"/></output>'
        "</simulation_config>"
    )


def test_strategy_schema_rejects_an_unknown_model_and_a_missing_identity():
    xmlschema = pytest.importorskip("xmlschema")
    schema = xmlschema.XMLSchema(str(REPO_ROOT / "schema" / "operation_strategy.xsd"))
    with pytest.raises(Exception):
        schema.validate(
            '<operation_strategy strategy_id="x" schema_version="2.0">'
            '<strategic model="teleportation"/></operation_strategy>'
        )
    with pytest.raises(Exception):
        schema.validate('<operation_strategy schema_version="2.0"/>')
    schema.validate(
        '<operation_strategy strategy_id="x" schema_version="2.0">'
        '<strategic model="4d_volume"><parameters separation_time="45.0"/></strategic>'
        "</operation_strategy>"
    )


def test_demand_schema_rejects_an_unknown_flow_attribute():
    xmlschema = pytest.importorskip("xmlschema")
    schema = xmlschema.XMLSchema(str(REPO_ROOT / "schema" / "demand_config.xsd"))
    with pytest.raises(Exception):
        schema.validate(
            '<demand_config><flows><flow flow_id="f" origin="a" '
            'destination="b" arrival_rate_per_hour="30" wibble="1"/></flows>'
            "</demand_config>"
        )
    schema.validate(
        '<demand_config><flows><flow flow_id="f" origin="a" destination="b" '
        'arrival_rate_per_hour="30"/></flows></demand_config>'
    )


# ---------------------------------------------------------------------------
# Vocabulary rules the schemas must encode
# ---------------------------------------------------------------------------


def test_no_schema_permits_mixed_or_simple_content():
    """'Every value lives in an attribute, never in element text.'"""
    for name, text in SCHEMAS.items():
        assert "mixed=" not in text, name
        assert "xs:simpleContent" not in text, name


def test_no_generated_attribute_name_carries_an_si_unit_suffix():
    """'SI base units are implicit; only a non-SI unit is spelled out in full.'

    tools/check_conventions.py RULE-1 enforces this on authored XML. The
    schemas take their names from the code, so the same rule has to hold here
    or the schema would be blessing a name the convention checker rejects.
    """
    import re

    sys.path.insert(0, str(REPO_ROOT / "tools"))
    import check_conventions

    pattern = re.compile(r'<xs:attribute name="([^"]+)"')
    for name, text in SCHEMAS.items():
        for attribute in pattern.findall(text):
            offender = check_conventions._unit_suffix_violation(attribute)
            assert not offender, f"{name}: {attribute} carries '_{offender}'"


# ---------------------------------------------------------------------------
# The one section that had no declarative source
# ---------------------------------------------------------------------------


def _smoothing_keys_read_by_the_runtime() -> set[str]:
    """Every ``smoothing_cfg.get("literal")`` in the smoothing code path."""
    source = (REPO_ROOT / "loft" / "core" / "network.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    keys: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute) or func.attr != "get":
            continue
        target = func.value
        if not isinstance(target, ast.Name) or target.id != "smoothing_cfg":
            continue
        if node.args and isinstance(node.args[0], ast.Constant):
            if isinstance(node.args[0].value, str):
                keys.add(node.args[0].value)
    return keys


def test_network_smoothing_table_matches_what_the_runtime_reads():
    """The table is the source of truth for the schema; prove it is real.

    <network_smoothing> was the one config section defined only by inline
    ``.get("key", literal)`` calls, so an XSD for it could only ever have been
    hand-written -- the exact thing that drifts. The keys now live in
    NETWORK_SMOOTHING_DEFAULTS and this asserts, by AST, that the runtime
    reads that set and no other.
    """
    declared = set(AirspaceNetwork.NETWORK_SMOOTHING_DEFAULTS)
    read = _smoothing_keys_read_by_the_runtime()
    assert read == declared, (
        f"read but not declared: {sorted(read - declared)}; "
        f"declared but never read: {sorted(declared - read)}"
    )


def test_network_smoothing_defaults_are_the_documented_values():
    """A behaviour pin: the refactor to a table must not have moved a default."""
    assert AirspaceNetwork.NETWORK_SMOOTHING_DEFAULTS == {
        "enabled": False,
        "method": "catmull_rom",
        "resolution": 10.0,
        "tension": 0.0,
        "parameterization": "centripetal",
        "chaikin_iterations": 2,
        "smooth_z": False,
        "clamp_smoothed_altitude": True,
        "legacy_samples_per_segment": "",
        "way_types": "all",
        "preserve_vertiport_interfaces": True,
        "blend_endpoint_tangents": False,
    }


def test_removed_smoothing_keys_are_not_in_the_schema():
    text = SCHEMAS["additional.xsd"]
    for key in AirspaceNetwork._REMOVED_SMOOTHING_KEYS:
        assert f'name="{key}"' not in text, key
