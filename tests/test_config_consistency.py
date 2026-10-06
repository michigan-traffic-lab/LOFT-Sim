"""The schemas, the loader and the docs must describe the same configuration.

These four places had drifted apart, and each is pinned below:

* ``operation_strategy.xsd`` declared a ``<metadata>`` section and a
  contingency ``enabled`` parameter that the loader rejects, so a
  schema-valid file failed to load;
* the loader still accepts the retired element-text strategy form that the
  schema rejects. It keeps loading (existing files must not break) but now
  warns once per file;
* ``visualization.color_mode`` accepted any string, and every value other than
  the two the code branches on silently colored all vehicles blue;
* several doc statements had drifted from the code (the
  ``priority_vehicle_type`` fallback, the saturation-report prefix, the batch
  run-folder contents, where ``outputs/`` paths land).

None of these touch simulation dynamics: the tests below load, validate and
resolve paths, and the one simulation they build is never stepped.
"""

from __future__ import annotations

import ast
import functools
import os
import sys
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import generate_xsd  # noqa: E402

from loft.config import loader  # noqa: E402
from loft.config import operation_strategy as strategy  # noqa: E402
from loft.config.operation_strategy import (  # noqa: E402
    RetiredStrategyFormWarning,
    load_operation_strategy,
    resolve_operation_strategy_configs,
)


XS = "{http://www.w3.org/2001/XMLSchema}"
STRATEGY_XSD = ET.fromstring(generate_xsd.build_operation_strategy())
STRATEGY_SCHEMA_PATH = REPO_ROOT / "schema" / "operation_strategy.xsd"
SIMULATION_SCHEMA_PATH = REPO_ROOT / "schema" / "simulation_config.xsd"


def _declared_attributes(type_name: str) -> list[str]:
    for complex_type in STRATEGY_XSD.iter(f"{XS}complexType"):
        if complex_type.get("name") == type_name:
            return [
                attribute.get("name")
                for attribute in complex_type.iter(f"{XS}attribute")
            ]
    raise AssertionError(f"operation_strategy.xsd has no complexType {type_name}")


def _root_element():
    for element in STRATEGY_XSD.findall(f"{XS}element"):
        if element.get("name") == "operation_strategy":
            return element
    raise AssertionError("operation_strategy.xsd declares no root element")


def _write(directory: Path, name: str, text: str) -> str:
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def _xml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _retired_form_warnings(caught) -> list[str]:
    return [
        str(w.message) for w in caught
        if issubclass(w.category, RetiredStrategyFormWarning)
    ]


def _load_quietly(path: str) -> dict:
    """Load a strategy and fail if it raised the retired-form warning."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        loaded = load_operation_strategy(path)
    assert _retired_form_warnings(caught) == []
    return loaded


def _schema(path: Path):
    xmlschema = pytest.importorskip(
        "xmlschema", reason='install with: pip install -e ".[dev]"'
    )
    return _compiled_schema(xmlschema, str(path))


@functools.lru_cache(maxsize=None)
def _compiled_schema(xmlschema, path: str):
    # Compiling an XSD takes about a second; the parametrized cases share one.
    return xmlschema.XMLSchema(path)


# ---------------------------------------------------------------------------
# operation_strategy.xsd declares only what load_operation_strategy accepts
# ---------------------------------------------------------------------------


def test_strategy_schema_root_matches_the_loaders_closed_root():
    root = _root_element()
    sections = {
        element.get("name")
        for element in root.iter(f"{XS}element")
        if element is not root
    }
    attributes = {attribute.get("name") for attribute in root.iter(f"{XS}attribute")}
    assert attributes == {"strategy_id", "schema_version"}
    assert sections == set(strategy._ROOT_KEYS) - attributes
    assert "metadata" not in sections


# A value the loader accepts for a parameter whose default is the empty
# "unset" sentinel. Every other parameter is written with its own default.
_SAMPLE_FOR_UNSET = {
    "planning_horizon": "600",
    "max_flights": "10",
    "vehicle_type": "hybrid",
    "regular_vehicle_type": "hybrid",
    "priority_vehicle_type": "hybrid",
}

_SECTION_CASES = (
    ("strategicParameters", "strategic", "4d_volume", strategy.DEFAULT_STRATEGIC_CONFIG),
    (
        "contingencyParameters",
        "contingency",
        "threshold_closure",
        strategy.DEFAULT_CONTINGENCY_CONFIG,
    ),
)


def _parameter_cases():
    for type_name, section, model, defaults in _SECTION_CASES:
        for key in _declared_attributes(type_name):
            yield pytest.param(section, model, key, defaults, id=f"{section}.{key}")


@pytest.mark.parametrize(("section", "model", "key", "defaults"), list(_parameter_cases()))
def test_every_schema_declared_parameter_loads(tmp_path, section, model, key, defaults):
    """Parity: no parameter is schema-only."""
    value = _xml_value(defaults[key])
    if value == "":
        value = _SAMPLE_FOR_UNSET.get(key, "")
    path = _write(
        tmp_path,
        "operation_strategy.xml",
        '<operation_strategy strategy_id="parity" schema_version="2.0">'
        f'<{section} model="{model}"><parameters {key}="{value}"/></{section}>'
        "</operation_strategy>",
    )
    assert key in _load_quietly(path)[section]["parameters"]
    _schema(STRATEGY_SCHEMA_PATH).validate(path)


@pytest.mark.parametrize("key", _declared_attributes("tacticalDefaults"))
def test_every_schema_declared_tactical_default_loads(tmp_path, key):
    value = _xml_value(strategy.DEFAULT_TACTICAL_CONFIG[key])
    path = _write(
        tmp_path,
        "operation_strategy.xml",
        '<operation_strategy strategy_id="parity" schema_version="2.0">'
        f'<tactical><defaults {key}="{value}"/></tactical></operation_strategy>',
    )
    assert key in _load_quietly(path)["tactical"]["defaults"]
    _schema(STRATEGY_SCHEMA_PATH).validate(path)


def _rule_value(key: str) -> str:
    if key == "control_rule":
        return "newell"
    if key == "sequencing_rule":
        return "fcfs"
    return "1"


@pytest.mark.parametrize(
    "key",
    [key for key in _declared_attributes("elementOverrideRow") if key != "element_id"],
)
def test_every_schema_declared_override_attribute_loads(tmp_path, key):
    path = _write(
        tmp_path,
        "operation_strategy.xml",
        '<operation_strategy strategy_id="parity" schema_version="2.0"><tactical>'
        f'<element_overrides><element element_id="c1" {key}="{_rule_value(key)}"/>'
        "</element_overrides></tactical></operation_strategy>",
    )
    _load_quietly(path)
    _schema(STRATEGY_SCHEMA_PATH).validate(path)


@pytest.mark.parametrize(
    "key", [key for key in _declared_attributes("classRow") if key != "name"]
)
def test_every_schema_declared_class_attribute_loads_for_some_class(tmp_path, key):
    """XSD 1.0 cannot switch on @name, so <class> declares the union of the
    rule tables; each attribute must still be accepted for at least one class."""
    if key in strategy.CORRIDOR_RULE_ATTRS:
        class_name = "corridor"
    elif key in strategy.NODE_RULE_ATTRS:
        class_name = "intersection"
    else:
        assert key in strategy.VERTIPORT_RULE_ATTRS, key
        class_name = "vertiport"
    path = _write(
        tmp_path,
        "operation_strategy.xml",
        '<operation_strategy strategy_id="parity" schema_version="2.0"><tactical>'
        f'<class_defaults><class name="{class_name}" {key}="{_rule_value(key)}"/>'
        "</class_defaults></tactical></operation_strategy>",
    )
    _load_quietly(path)
    _schema(STRATEGY_SCHEMA_PATH).validate(path)


_REJECTED_BY_BOTH = {
    "metadata section": (
        '<operation_strategy strategy_id="x" schema_version="2.0">'
        '<metadata author="someone"/></operation_strategy>',
        "metadata",
    ),
    "contingency enabled": (
        '<operation_strategy strategy_id="x" schema_version="2.0">'
        '<contingency model="threshold_closure"><parameters enabled="true"/>'
        "</contingency></operation_strategy>",
        "enabled",
    ),
}


@pytest.mark.parametrize("label", sorted(_REJECTED_BY_BOTH))
def test_schema_and_loader_both_reject(tmp_path, label):
    text, named = _REJECTED_BY_BOTH[label]
    path = _write(tmp_path, "operation_strategy.xml", text)
    with pytest.raises(ValueError, match=named):
        load_operation_strategy(path)
    with pytest.raises(Exception):
        _schema(STRATEGY_SCHEMA_PATH).validate(path)


# ---------------------------------------------------------------------------
# The retired element-text form still loads, with one warning per file
# ---------------------------------------------------------------------------


_ELEMENT_TEXT = """<?xml version="1.0" encoding="utf-8"?>
<operation_strategy>
  <strategy_id>element_text</strategy_id>
  <schema_version>2.0</schema_version>
  <strategic>
    <model>4d_volume</model>
    <parameters><planning_horizon>600</planning_horizon></parameters>
  </strategic>
  <contingency>
    <model>threshold_closure</model>
    <parameters><closure_duration>90</closure_duration></parameters>
  </contingency>
</operation_strategy>
"""

_ATTRIBUTE_FORM = """<?xml version="1.0" encoding="utf-8"?>
<operation_strategy strategy_id="element_text" schema_version="2.0">
  <strategic model="4d_volume"><parameters planning_horizon="600"/></strategic>
  <contingency model="threshold_closure">
    <parameters closure_duration="90"/>
  </contingency>
</operation_strategy>
"""


def test_the_retired_form_warning_is_shown_to_cli_users():
    # Python hides DeprecationWarning outside __main__, so a loft-sim user
    # would never see one; a UserWarning is shown by default.
    assert issubclass(RetiredStrategyFormWarning, UserWarning)
    assert not issubclass(RetiredStrategyFormWarning, DeprecationWarning)


def test_element_text_strategy_loads_and_warns_once_per_file(tmp_path):
    path = _write(tmp_path, "operation_strategy.xml", _ELEMENT_TEXT)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_operation_strategy(path)
        load_operation_strategy(path)
        strategic, _tactical, contingency = resolve_operation_strategy_configs(
            {"input": {"operation_strategy_file": path}}
        )
    messages = _retired_form_warnings(caught)
    assert len(messages) == 1, messages
    assert path in messages[0]
    assert "<strategy_id>" in messages[0]
    assert "operation_strategy.xsd" in messages[0]
    assert strategic["model"] == "4d_volume"
    assert strategic["planning_horizon"] == 600
    assert contingency["closure_duration"] == 90


def test_each_element_text_file_gets_its_own_warning(tmp_path):
    first = _write(tmp_path, "first.xml", _ELEMENT_TEXT)
    second = _write(tmp_path, "second.xml", _ELEMENT_TEXT)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_operation_strategy(first)
        load_operation_strategy(second)
    messages = _retired_form_warnings(caught)
    assert len(messages) == 2, messages
    assert first in messages[0]
    assert second in messages[1]


def test_element_text_and_attribute_forms_resolve_identically(tmp_path):
    """The warning is the only change: the values a run sees are the same."""
    text_dir = tmp_path / "text"
    attr_dir = tmp_path / "attr"
    text_dir.mkdir()
    attr_dir.mkdir()
    text_path = _write(text_dir, "operation_strategy.xml", _ELEMENT_TEXT)
    attr_path = _write(attr_dir, "operation_strategy.xml", _ATTRIBUTE_FORM)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RetiredStrategyFormWarning)
        from_text = resolve_operation_strategy_configs(
            {"input": {"operation_strategy_file": text_path}}
        )
    _load_quietly(attr_path)
    from_attributes = resolve_operation_strategy_configs(
        {"input": {"operation_strategy_file": attr_path}}
    )
    assert from_text == from_attributes


def test_a_rejected_element_text_file_raises_without_the_warning(tmp_path):
    """The error is what the reader must act on; the form note would be noise."""
    path = _write(
        tmp_path,
        "operation_strategy.xml",
        _ELEMENT_TEXT.replace("4d_volume", "teleportation"),
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(ValueError, match="teleportation"):
            load_operation_strategy(path)
    assert _retired_form_warnings(caught) == []


_SHIPPED_STRATEGIES = [
    relative for relative in generate_xsd.shipped_config_files()
    if generate_xsd.schema_for(relative) == "operation_strategy.xsd"
]


def test_there_are_shipped_strategies_to_check():
    assert len(_SHIPPED_STRATEGIES) >= 5, _SHIPPED_STRATEGIES


@pytest.mark.parametrize("relative", _SHIPPED_STRATEGIES, ids=_SHIPPED_STRATEGIES)
def test_shipped_strategies_use_the_attribute_form(relative):
    _load_quietly(str(REPO_ROOT / relative))


# ---------------------------------------------------------------------------
# visualization.color_mode is a closed vocabulary
# ---------------------------------------------------------------------------


def _color_modes_the_code_branches_on() -> set[str]:
    """Every string compared against ``....visualization.color_mode``."""
    found: set[str] = set()
    for path in sorted((REPO_ROOT / "loft").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            sides = [node.left, *node.comparators]
            if not any(
                isinstance(side, ast.Attribute) and side.attr == "color_mode"
                for side in sides
            ):
                continue
            for side in sides:
                if isinstance(side, ast.Constant) and isinstance(side.value, str):
                    found.add(side.value)
    return found


def test_color_mode_vocabulary_is_exactly_what_the_code_implements():
    assert _color_modes_the_code_branches_on() == set(loader.VISUALIZATION_COLOR_MODES)
    default = loader.DEFAULT_SIMULATION_CONFIG["visualization"]["color_mode"]
    assert default in loader.VISUALIZATION_COLOR_MODES


def _color_mode_config(directory: Path, value: str) -> str:
    return _write(
        directory,
        "simulation_config.xml",
        "<simulation_config><visualization>"
        f'<color_mode value="{value}"/>'
        "</visualization></simulation_config>",
    )


@pytest.mark.parametrize("value", loader.VISUALIZATION_COLOR_MODES)
def test_supported_color_modes_load_and_match_the_schema(tmp_path, value):
    path = _color_mode_config(tmp_path, value)
    assert loader.load_simulation_config(path)["visualization"]["color_mode"] == value
    _schema(SIMULATION_SCHEMA_PATH).validate(path)


@pytest.mark.parametrize("value", ["rainbow", "Layer", "flight-state", ""])
def test_unknown_color_mode_fails_loading_validate_and_the_schema(tmp_path, value, capsys):
    path = _color_mode_config(tmp_path, value)
    with pytest.raises(ValueError, match=r"visualization\.color_mode .*flight_state, layer"):
        loader.load_simulation_config(path)

    result = loader.validate_simulation_config(path)
    assert not result["ok"]
    assert any("visualization.color_mode" in error for error in result["errors"])

    from loft.cli import main

    assert main(["validate", "-c", path]) == 1
    assert "visualization.color_mode" in capsys.readouterr().out

    with pytest.raises(Exception):
        _schema(SIMULATION_SCHEMA_PATH).validate(path)


# ---------------------------------------------------------------------------
# Behaviour the corrected docs now describe
# ---------------------------------------------------------------------------


def test_priority_vehicle_type_falls_back_to_hybrid_not_vehicle_type(tmp_path):
    """doc/configuration/operation-strategy.md: an unset priority_vehicle_type
    is 'hybrid', while regular_vehicle_type follows vehicle_type."""
    from loft.core.network import AirspaceNetwork
    from loft.runtime.simulation import AirspaceSimulation

    network, _, _ = AirspaceNetwork.load_osm(
        str(REPO_ROOT / "tests" / "data" / "cns_sites" / "airspace_network.osm")
    )
    demand = _write(
        tmp_path,
        "demand_config.xml",
        '<?xml version="1.0" encoding="utf-8"?><demand_config><flows/></demand_config>',
    )
    sim = AirspaceSimulation(
        network,
        demand_file=demand,
        total_duration_s=60.0,
        strategic_planning_cfg={"vehicle_type": "quadrotor"},
    )
    try:
        assert sim.vehicle_type == "quadrotor"
        assert sim.regular_vehicle_type == "quadrotor"
        assert sim.priority_vehicle_type == "hybrid"
    finally:
        sim.close()


def test_docs_quote_the_saturation_report_prefix_the_runner_prints():
    prefix = "Saturation report (informational)"
    runner = (REPO_ROOT / "loft" / "runtime" / "runner.py").read_text(encoding="utf-8")
    assert f"{prefix}: " in runner
    for page in ("doc/tutorials/hello-world.md", "doc/tutorials/toy-simulation.md"):
        text = (REPO_ROOT / page).read_text(encoding="utf-8")
        assert prefix in text, page
        assert "`Saturation report:" not in text, page
        assert "`Saturation report`" not in text, page


def test_batch_run_folders_name_xml_outputs_after_their_kind(tmp_path):
    """doc/simulation/batch-replication.md lists <kind>.xml in every run_NNN/."""
    from loft.runtime.batch import _relocate_output_paths

    cfg = {"output": {
        "summary_output": {"file": "../outputs/preflight/summary.xml", "interval": 60.0},
        "fcd_output": {"file": "../outputs/preflight/fcd.xml"},
        "preflight_schedule": {"file": "../outputs/preflight/preflight_schedule.xml"},
        "element_output": {"file": ""},
    }}
    _relocate_output_paths(cfg, tmp_path)
    assert cfg["output"]["summary_output"]["file"] == str(tmp_path / "summary_output.xml")
    assert cfg["output"]["fcd_output"]["file"] == str(tmp_path / "fcd_output.xml")
    assert cfg["output"]["preflight_schedule"]["file"] == str(
        tmp_path / "preflight_schedule.xml"
    )
    assert cfg["output"]["element_output"]["file"] == ""


def test_outputs_paths_resolve_from_base_dir_whatever_the_cwd(
    tmp_path, monkeypatch
):
    """doc/configuration/simulation-config.md, 'Where output files are written'."""
    from loft.runtime.batch import _batch_root

    config_dir = tmp_path / "scenario" / "config"
    config_dir.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    # BASE_DIR is the folder holding the loft package: the repository root in
    # a source checkout, site-packages in a non-editable install.
    base_dir = os.path.normpath(loader.BASE_DIR)

    assert loader.resolve_output_path(
        "outputs/examples/poisson/summary.xml", base_dir=str(config_dir)
    ) == os.path.join(base_dir, "outputs", "examples", "poisson", "summary.xml")
    assert loader.resolve_output_path(
        "../outputs/summary.xml", base_dir=str(config_dir)
    ) == os.path.normpath(str(tmp_path / "scenario" / "outputs" / "summary.xml"))
    absolute = str(tmp_path / "elsewhere" / "summary.xml")
    assert loader.resolve_output_path(absolute, base_dir=str(config_dir)) == absolute
    assert _batch_root("outputs/batch/x", str(config_dir / "c.xml")) == (
        Path(base_dir) / "outputs" / "batch" / "x"
    )
