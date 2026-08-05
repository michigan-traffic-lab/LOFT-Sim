"""The canonical XML shape of every configuration document.

Two shapes, with a recorded boundary between them:

``simulation_config.xml``
    LOFT-Sim's ``.sumocfg``. A section GROUPS and every setting is its own
    option element carrying a ``value`` attribute
    (``<network_file value="..."/>``), exactly as a ``.sumocfg`` writes
    ``<net-file value="net.net.xml"/>``. ``<output>`` is the recorded exception
    inside the exception: one attribute-row record per output KIND, the element
    name being the kind, because a row carries several parameters.

everything else
    One record is one element and its values are that element's own attributes
    (``<network_smoothing enabled="true" method="catmull_rom"/>``). No element
    ever holds a value as element text.

``tools/check_conventions.py`` RULE-10 enforces the boundary from both sides.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from loft.config.loader import (
    DEFAULT_SIMULATION_CONFIG,
    OUTPUT_KINDS,
    OUTPUT_PATH_KEY,
    OUTPUT_WINDOW_KEYS,
    load_additional_config,
    load_simulation_config,
    save_xml,
)


def _config(tmp_path, body, name="simulation_config.xml"):
    path = tmp_path / name
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        f"<simulation_config>{body}</simulation_config>",
        encoding="utf-8",
    )
    return str(path)


# ---------------------------------------------------------------------------
# simulation_config.xml is the ONE option-form document
# ---------------------------------------------------------------------------

def test_settings_are_option_elements_with_a_value_attribute(tmp_path):
    cfg = load_simulation_config(
        _config(
            tmp_path,
            "<time>"
            '<begin value="5"/><step value="0.5"/><total_duration value="60"/>'
            "</time>"
            '<separation><safe_headway value="120"/><queue_gap value="120"/></separation>'
            '<uncertainty><enabled value="true"/>'
            '<nav><position_error_std value="4"/></nav></uncertainty>',
        )
    )
    assert cfg["time"] == {"begin": 5, "step": 0.5, "end": "", "total_duration": 60}
    assert cfg["separation"]["safe_headway"] == pytest.approx(120.0)
    assert cfg["uncertainty"]["enabled"] is True
    assert cfg["uncertainty"]["nav"]["position_error_std"] == pytest.approx(4.0)


def test_retired_attribute_row_section_names_the_option_form(tmp_path):
    with pytest.raises(ValueError) as excinfo:
        load_simulation_config(
            _config(tmp_path, '<time begin="5" step="0.5" total_duration="60"/>')
        )
    message = str(excinfo.value)
    assert "as XML attributes" in message
    # The rejection names the replacement rather than only the rule.
    assert '<begin value="5"/>' in message
    assert '<step value="0.5"/>' in message


def test_option_without_a_value_attribute_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="has no value attribute"):
        load_simulation_config(_config(tmp_path, "<time><step/></time>"))


def test_option_with_an_extra_attribute_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="unexpected attribute"):
        load_simulation_config(
            _config(tmp_path, '<time><step value="0.5" unit="s"/></time>')
        )


def test_option_value_as_element_text_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="element text"):
        load_simulation_config(_config(tmp_path, "<time><step>0.5</step></time>"))


def test_a_section_declared_twice_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="more than once"):
        load_simulation_config(
            _config(tmp_path, '<time><step value="0.5"/></time><time><step value="0.1"/></time>')
        )


# ---------------------------------------------------------------------------
# <output>: one attribute-row record per output KIND
# ---------------------------------------------------------------------------

def test_every_output_kind_is_reachable_as_its_own_element(tmp_path):
    rows = "".join(f'<{kind} file="out/{kind}.xml"/>' for kind in OUTPUT_KINDS)
    cfg = load_simulation_config(_config(tmp_path, f"<output>{rows}</output>"))

    assert set(OUTPUT_KINDS) == set(DEFAULT_SIMULATION_CONFIG["output"])
    # element_output is enumerated with the rest, so it is configurable.
    assert "element_output" in OUTPUT_KINDS
    for kind in OUTPUT_KINDS:
        assert cfg["output"][kind][OUTPUT_PATH_KEY] == f"out/{kind}.xml"


def test_output_row_attributes_land_on_the_kind(tmp_path):
    cfg = load_simulation_config(
        _config(
            tmp_path,
            '<output><summary_output file="out/s.xml" interval="30"/>'
            '<safety_metrics_output file="out/m.xml" separation_threshold="10"/>'
            "</output>",
        )
    )
    assert cfg["output"]["summary_output"]["interval"] == pytest.approx(30.0)
    assert cfg["output"]["safety_metrics_output"]["separation_threshold"] == pytest.approx(10.0)
    # Kinds the document does not mention keep their disabled default.
    assert cfg["output"]["fcd_output"][OUTPUT_PATH_KEY] == ""


def test_every_output_kind_declares_the_window_it_honours():
    """The declaration is complete and its keys are real row attributes."""
    assert set(OUTPUT_WINDOW_KEYS) == set(OUTPUT_KINDS)
    for kind, window in OUTPUT_WINDOW_KEYS.items():
        row = DEFAULT_SIMULATION_CONFIG["output"][kind]
        assert set(window) <= set(row), kind
        assert OUTPUT_PATH_KEY in row


@pytest.mark.parametrize(
    "kind,attribute",
    [
        ("tripinfo_output", "interval"),
        ("safety_metrics_output", "interval"),
        ("preflight_schedule", "interval"),
        ("preflight_schedule", "begin"),
    ],
)
def test_unsupported_sampling_window_parameter_is_rejected(tmp_path, kind, attribute):
    """An output that cannot honour a parameter says so instead of ignoring it."""
    with pytest.raises(ValueError) as excinfo:
        load_simulation_config(
            _config(
                tmp_path,
                f'<output><{kind} file="out/x.xml" {attribute}="10"/></output>',
            )
        )
    message = str(excinfo.value)
    assert attribute in message
    assert "does not support" in message


def test_supported_sampling_window_is_accepted(tmp_path):
    cfg = load_simulation_config(
        _config(
            tmp_path,
            '<output><fcd_output file="out/f.xml" begin="100" end="200" interval="2"/>'
            '<tripinfo_output file="out/t.xml" begin="100" end="200"/></output>',
        )
    )
    assert cfg["output"]["fcd_output"]["begin"] == 100
    assert cfg["output"]["fcd_output"]["end"] == 200
    assert cfg["output"]["tripinfo_output"]["end"] == 200


def test_retired_file_row_names_the_kind_elements(tmp_path):
    with pytest.raises(ValueError, match="retired <file"):
        load_simulation_config(
            _config(tmp_path, '<output><file kind="summary" path="out/s.xml"/></output>')
        )


@pytest.mark.parametrize(
    "retired,replacement",
    [
        ("summary", "summary_output"),
        ("fcd", "fcd_output"),
        ("tripinfo", "tripinfo_output"),
        ("safety_metrics", "safety_metrics_output"),
    ],
)
def test_retired_output_kind_names_its_replacement(tmp_path, retired, replacement):
    with pytest.raises(ValueError, match=f"rename it to <{replacement}>"):
        load_simulation_config(
            _config(tmp_path, f'<output><{retired} file="out/x.xml"/></output>')
        )


def test_retired_path_attribute_names_file(tmp_path):
    with pytest.raises(ValueError, match="retired path attribute"):
        load_simulation_config(
            _config(tmp_path, '<output><summary_output path="out/s.xml"/></output>')
        )


def test_duplicate_output_kind_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="more than once"):
        load_simulation_config(
            _config(
                tmp_path,
                '<output><summary_output file="a.xml"/>'
                '<summary_output file="b.xml"/></output>',
            )
        )


def test_unknown_output_kind_is_reported_as_an_unknown_key(tmp_path):
    with pytest.raises(ValueError, match="output.telemetry"):
        load_simulation_config(
            _config(tmp_path, '<output><telemetry file="a.xml"/></output>')
        )


# ---------------------------------------------------------------------------
# Every OTHER document keeps the attribute-row form
# ---------------------------------------------------------------------------

def test_additional_singleton_block_child_elements_are_rejected(tmp_path):
    path = tmp_path / "additional.xml"
    path.write_text(
        "<additional_config><network_smoothing><enabled>true</enabled>"
        "</network_smoothing></additional_config>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Values are XML attributes"):
        load_additional_config(str(path))


def test_option_form_does_not_leak_into_other_documents():
    """RULE-10 fails when an attribute-row document grows an option leaf."""
    from tools import check_conventions

    violations: list = []
    check_conventions.check_option_form_scope(violations)
    assert violations == []


# ---------------------------------------------------------------------------
# Generated documents round-trip through the same shape
# ---------------------------------------------------------------------------

def test_generated_config_is_option_style_and_round_trips(tmp_path):
    path = tmp_path / "generated.xml"
    save_xml(str(path), DEFAULT_SIMULATION_CONFIG, root_tag="simulation_config")
    root = ET.parse(path).getroot()

    time_block = root.find("time")
    assert time_block is not None
    assert not time_block.attrib, "a section groups; it carries no values"
    assert root.find("time/step").get("value") == "0.2"
    # An empty optional value is omitted rather than written as a placeholder:
    # time.end is mutually exclusive with time.total_duration.
    assert root.find("time/end") is None

    assert load_simulation_config(str(path))["time"] == DEFAULT_SIMULATION_CONFIG["time"]


def test_generated_config_writes_one_element_per_output_kind(tmp_path):
    from copy import deepcopy

    cfg = deepcopy(DEFAULT_SIMULATION_CONFIG)
    cfg["output"]["summary_output"][OUTPUT_PATH_KEY] = "out/summary.xml"
    cfg["output"]["element_output"][OUTPUT_PATH_KEY] = "out/element_output.xml"
    path = tmp_path / "generated.xml"
    save_xml(str(path), cfg, root_tag="simulation_config")

    root = ET.parse(path).getroot()
    rows = list(root.find("output"))
    assert [row.tag for row in rows] == ["summary_output", "element_output"]
    assert rows[0].get(OUTPUT_PATH_KEY) == "out/summary.xml"
    # There is no kind attribute any more: the element name is the kind.
    assert rows[0].get("kind") is None
    # Disabled kinds are simply absent.
    assert root.find("output/fcd_output") is None
    loaded = load_simulation_config(str(path))["output"]
    assert loaded["summary_output"][OUTPUT_PATH_KEY] == "out/summary.xml"


# ---------------------------------------------------------------------------
# The <legacy> reproduction pins are gone, and say where they went
# ---------------------------------------------------------------------------
#
# Nine boolean pins used to live in a <legacy> block. Each restored a measured
# defect so that the published case study kept reproducing the numbers it was
# printed with, while the defect stayed corrected everywhere else. This branch
# carries only the corrected code, so there is nothing left for a pin to
# select -- and a config that still sets one must not be quietly accepted and
# ignored, because that would silently run corrected physics under a name that
# promises the old one.


LEGACY_PIN_NAMES = (
    "forward_only_corridor_tangent",
    "stale_corridor_frame_estimate",
    "tactic_dt_is_dynamics_substep",
    "half_window_curvature",
    "fixed_node_turn_radius",
    "binary_node_turn_cap",
    "float_exact_rate_gates",
    "per_sample_filter_gains",
    "bounds_anchored_projection",
)


def test_the_legacy_section_is_not_in_the_configuration_schema():
    assert "legacy" not in DEFAULT_SIMULATION_CONFIG
    flattened = repr(DEFAULT_SIMULATION_CONFIG)
    for name in LEGACY_PIN_NAMES:
        assert name not in flattened, f"{name} survives in the config schema"


@pytest.mark.parametrize("pin", LEGACY_PIN_NAMES)
def test_a_legacy_pin_is_rejected_and_names_the_archive_branch(tmp_path, pin):
    cfg = _config(tmp_path, f'<legacy {pin}="true"/>', name=f"legacy_{pin}.xml")
    with pytest.raises(ValueError) as excinfo:
        load_simulation_config(cfg)
    message = str(excinfo.value)
    assert "legacy" in message
    assert "archive/paper-reproduction" in message, (
        "the rejection must point at the branch that still reproduces the "
        f"published numbers; got: {message}"
    )


def test_an_empty_legacy_element_is_rejected_too(tmp_path):
    """Not just a set pin: the element itself is retired vocabulary."""
    with pytest.raises(ValueError, match="archive/paper-reproduction"):
        load_simulation_config(_config(tmp_path, "<legacy/>", name="bare.xml"))


def test_no_shipped_configuration_carries_a_legacy_element():
    import os

    repo_root = os.path.join(os.path.dirname(__file__), "..")
    offenders = []
    for directory, subdirs, files in os.walk(repo_root):
        subdirs[:] = [
            d for d in subdirs
            if d not in {".git", ".venv", "__pycache__", ".pytest_cache", "dist"}
        ]
        for name in files:
            if not name.endswith(".xml"):
                continue
            path = os.path.join(directory, name)
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                if "<legacy" in handle.read():
                    offenders.append(os.path.relpath(path, repo_root))
    assert not offenders, f"configs still carry a <legacy> element: {offenders}"


def test_aggregate_demand_fallback_is_opt_in():
    """A scenario that resolves to no flows must produce no traffic.

    ``traffic.arrival_rate`` used to default to 1000 veh/h, and
    ``AirspaceSimulation._fallback_arrival_queue`` fires whenever a scenario
    resolves to no flows at all. Together they turned a mistyped ``<flows>``
    section into a completed run over synthetic demand on randomly chosen
    vertiport OD pairs -- plausible numbers instead of an error, which is the
    worst failure mode a simulator can have.

    The default is now zero, so the aggregate fallback is opt-in. This test
    pins the SEMANTICS, not the number: an absent ``<traffic>`` element must
    yield a rate that cannot start the fallback, while an explicit one must be
    honoured exactly.
    """
    from loft.config.loader import DEFAULT_DEMAND_CONFIG

    assert DEFAULT_DEMAND_CONFIG["traffic"]["arrival_rate"] == 0.0, (
        "the aggregate demand fallback must stay opt-in: a non-zero default "
        "makes a lost or mistyped <flows> section look like a successful run"
    )


def test_shipped_scenarios_declare_their_aggregate_rate_explicitly():
    """The shipped scenarios must not depend on the default either way."""
    import os
    import xml.etree.ElementTree as ET

    repo_root = os.path.join(os.path.dirname(__file__), "..")
    scenarios = os.path.join(repo_root, "example", "scenarios")
    checked = 0
    for name in sorted(os.listdir(scenarios)):
        path = os.path.join(scenarios, name, "config", "demand_config.xml")
        if not os.path.isfile(path):
            continue
        checked += 1
        traffic = ET.parse(path).getroot().find("traffic")
        assert traffic is not None and traffic.get("arrival_rate") is not None, (
            f"{name}/config/demand_config.xml relies on the implicit "
            "traffic.arrival_rate default; declare it explicitly"
        )
    assert checked, "no shipped demand_config.xml was found to check"


def test_demand_document_is_closed_world():
    """An unrecognised element in a demand document must be rejected.

    A demand document used to accept any element it did not recognise, so
    ``<flows>`` mistyped as ``<Flows>``, or a row mistyped as ``<Flow>``,
    produced a document with zero flows and no complaint. Together with the
    aggregate fallback that used to default to 1000 veh/h, an unnoticed typo
    became a completed run on synthetic demand.

    Each case below is a realistic typo, not a synthetic one.
    """
    import os
    import tempfile

    import pytest

    from loft.config import loader

    valid = (
        '<demand><traffic arrival_rate="0.1"/>'
        '<flows><flow flow_id="f1" route="r1" arrival_rate_per_hour="10"/></flows>'
        "</demand>"
    )

    def load(document):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "demand_config.xml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(document)
            return loader.load_demand_config(path)

    load(valid)  # the control: a conformant document still loads

    for label, document in [
        ("container mistyped", valid.replace("<flows>", "<Flows>").replace("</flows>", "</Flows>")),
        ("row mistyped", valid.replace("<flow ", "<Flow ")),
        ("singleton mistyped", valid.replace("<traffic", "<trafic")),
    ]:
        with pytest.raises(ValueError) as excinfo:
            load(document)
        message = str(excinfo.value)
        assert "Unknown" in message, f"{label}: unhelpful message {message!r}"
