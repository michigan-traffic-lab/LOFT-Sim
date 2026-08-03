"""The canonical XML shape of every configuration document.

One rule everywhere (the SUMO principle): nesting GROUPS, attributes carry
VALUES. Repeated records and singleton configuration blocks alike are
attribute-style; no element ever holds a value as element text.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from loft.config.loader import (
    DEFAULT_SIMULATION_CONFIG,
    OUTPUT_KINDS,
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
# <output> is a container of attribute-style rows
# ---------------------------------------------------------------------------

def test_every_output_kind_is_reachable_as_a_file_row(tmp_path):
    rows = "".join(f'<file kind="{kind}" path="out/{kind}.xml"/>' for kind in OUTPUT_KINDS)
    cfg = load_simulation_config(_config(tmp_path, f"<output>{rows}</output>"))

    assert set(OUTPUT_KINDS) == set(DEFAULT_SIMULATION_CONFIG["output"])
    # element_output is enumerated with the rest, so it is configurable.
    assert "element_output" in OUTPUT_KINDS
    for kind in OUTPUT_KINDS:
        assert cfg["output"][kind]["path"] == f"out/{kind}.xml"


def test_output_row_attributes_land_on_the_kind(tmp_path):
    cfg = load_simulation_config(
        _config(
            tmp_path,
            '<output><file kind="summary" path="out/s.xml" interval="30"/>'
            '<file kind="safety_metrics" path="out/m.xml" separation_threshold="10"/>'
            "</output>",
        )
    )
    assert cfg["output"]["summary"]["interval"] == pytest.approx(30.0)
    assert cfg["output"]["safety_metrics"]["separation_threshold"] == pytest.approx(10.0)
    # Kinds the document does not mention keep their disabled default.
    assert cfg["output"]["fcd"]["path"] == ""


def test_output_row_without_a_kind_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="has no kind attribute"):
        load_simulation_config(_config(tmp_path, '<output><file path="out/s.xml"/></output>'))


def test_duplicate_output_kind_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="more than once"):
        load_simulation_config(
            _config(
                tmp_path,
                '<output><file kind="summary" path="a.xml"/>'
                '<file kind="summary" path="b.xml"/></output>',
            )
        )


def test_unknown_output_kind_is_reported_as_an_unknown_key(tmp_path):
    with pytest.raises(ValueError, match="output.telemetry"):
        load_simulation_config(
            _config(tmp_path, '<output><file kind="telemetry" path="a.xml"/></output>')
        )


# ---------------------------------------------------------------------------
# Singleton blocks are attribute-style
# ---------------------------------------------------------------------------

def test_singleton_simulation_blocks_are_attribute_style(tmp_path):
    cfg = load_simulation_config(
        _config(
            tmp_path,
            '<time begin="5" step="0.5" total_duration="60"/>'
            '<separation safe_headway="120" queue_gap="120"/>'
            '<uncertainty enabled="true"><nav position_error_std="4"/></uncertainty>',
        )
    )
    assert cfg["time"] == {"begin": 5, "step": 0.5, "end": "", "total_duration": 60}
    assert cfg["separation"]["safe_headway"] == pytest.approx(120.0)
    assert cfg["uncertainty"]["nav"]["position_error_std"] == pytest.approx(4.0)


def test_additional_singleton_block_child_elements_are_rejected(tmp_path):
    path = tmp_path / "additional.xml"
    path.write_text(
        "<additional_config><network_smoothing><enabled>true</enabled>"
        "</network_smoothing></additional_config>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Values are XML attributes"):
        load_additional_config(str(path))


# ---------------------------------------------------------------------------
# Generated documents round-trip through the same shape
# ---------------------------------------------------------------------------

def test_generated_config_is_attribute_style_and_round_trips(tmp_path):
    path = tmp_path / "generated.xml"
    save_xml(str(path), DEFAULT_SIMULATION_CONFIG, root_tag="simulation_config")
    root = ET.parse(path).getroot()

    time_block = root.find("time")
    assert time_block is not None and len(list(time_block)) == 0
    assert time_block.get("step") == "0.2"
    # An empty optional value is omitted rather than written as a placeholder:
    # time.end is mutually exclusive with time.total_duration.
    assert time_block.get("end") is None
    assert root.find("time/end_s") is None

    assert load_simulation_config(str(path))["time"] == DEFAULT_SIMULATION_CONFIG["time"]


def test_generated_config_writes_output_rows_not_nested_blocks(tmp_path):
    from copy import deepcopy

    cfg = deepcopy(DEFAULT_SIMULATION_CONFIG)
    cfg["output"]["summary"]["path"] = "out/summary.xml"
    cfg["output"]["element_output"]["path"] = "out/element_output.xml"
    path = tmp_path / "generated.xml"
    save_xml(str(path), cfg, root_tag="simulation_config")

    root = ET.parse(path).getroot()
    rows = root.findall("output/file")
    assert [row.get("kind") for row in rows] == ["summary", "element_output"]
    # Disabled kinds are simply absent.
    assert root.find("output/summary") is None
    assert load_simulation_config(str(path))["output"]["summary"]["path"] == "out/summary.xml"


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
