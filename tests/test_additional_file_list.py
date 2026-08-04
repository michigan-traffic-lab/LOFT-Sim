"""``input.additional_file`` accepts several files, SUMO-style.

SUMO's ``--additional-files`` takes a comma-separated list ("the files must be
divided using ','"), and so does ``input.additional_file``:

    <additional_file value="vehicle_types.xml, smoothing.xml"/>

MERGE ORDER is document order -- left to right, exactly as SUMO reads the option.

COLLISION RULE is an ERROR naming both files, never last-one-wins:

* a SINGLETON section (``<network_smoothing>``) in two files has no defensible
  resolution. Last-wins silently discards a whole authored block, and a
  field-wise merge is not available either, because an unset field in an
  additional document means "take the default" rather than "keep the other
  file's value" -- merging field-wise would invent a configuration neither file
  describes;
* a ROW container (``<vehicle_types>``, ``<corridor_overrides>``) is UNIONED,
  since splitting rows across files is the whole point of accepting several, but
  two rows claiming the same object are an error.

A parse failure names the offending file, because with several files in play an
error that does not is nearly useless.
"""

from __future__ import annotations

import os

import pytest

from loft.config.loader import (
    load_additional_config,
    split_input_file_list,
    validate_simulation_config,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASE_DIR = os.path.join(REPO_ROOT, "example", "cases")


def _write(tmp_path, name, body):
    path = tmp_path / name
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>' f"<additional>{body}</additional>",
        encoding="utf-8",
    )
    return str(path)


# ---------------------------------------------------------------------------
# The separator
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "value,expected",
    [
        ("", []),
        ("a.xml", ["a.xml"]),
        ("a.xml,b.xml", ["a.xml", "b.xml"]),
        # Whitespace around the separator is for readability.
        ("a.xml, b.xml ,c.xml", ["a.xml", "b.xml", "c.xml"]),
        # A trailing separator is not an empty filename.
        ("a.xml,", ["a.xml"]),
    ],
)
def test_the_separator_is_a_comma(value, expected):
    assert split_input_file_list(value) == expected


def test_a_single_filename_still_works(tmp_path):
    path = _write(tmp_path, "additional.xml", '<network_smoothing enabled="true"/>')
    assert load_additional_config(path)["network_smoothing"]["enabled"] is True


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------

def test_sections_split_across_files_are_all_read(tmp_path):
    types = _write(
        tmp_path,
        "types.xml",
        '<vehicle_types><vehicle vehicle_type="hybrid" mass="32"/></vehicle_types>',
    )
    smoothing = _write(
        tmp_path, "smoothing.xml", '<network_smoothing enabled="true" tension="0.4"/>'
    )

    cfg = load_additional_config(f"{types},{smoothing}")

    assert cfg["network_smoothing"]["tension"] == pytest.approx(0.4)
    assert cfg["vehicle_types"] == [{"vehicle_type": "hybrid", "mass": 32}]


def test_row_containers_are_unioned_in_document_order(tmp_path):
    first = _write(
        tmp_path,
        "a.xml",
        '<vehicle_types><vehicle vehicle_type="hybrid" mass="32"/></vehicle_types>',
    )
    second = _write(
        tmp_path,
        "b.xml",
        '<vehicle_types><vehicle vehicle_type="quadrotor" mass="12"/></vehicle_types>'
        '<corridor_overrides><corridor corridor_id="c3" comm_quality="0.9"/>'
        "</corridor_overrides>",
    )

    cfg = load_additional_config(f"{first},{second}")

    # Left to right, like SUMO reads --additional-files.
    assert [row["vehicle_type"] for row in cfg["vehicle_types"]] == [
        "hybrid",
        "quadrotor",
    ]
    assert set(cfg["corridor_overrides"]) == {"c3"}


def test_reversing_the_order_reverses_the_rows(tmp_path):
    first = _write(
        tmp_path, "a.xml", '<vehicle_types><vehicle vehicle_type="hybrid"/></vehicle_types>'
    )
    second = _write(
        tmp_path, "b.xml", '<vehicle_types><vehicle vehicle_type="quadrotor"/></vehicle_types>'
    )
    assert [
        row["vehicle_type"]
        for row in load_additional_config(f"{second},{first}")["vehicle_types"]
    ] == ["quadrotor", "hybrid"]


# ---------------------------------------------------------------------------
# Collisions
# ---------------------------------------------------------------------------

def test_a_singleton_section_in_two_files_is_an_error_naming_both(tmp_path):
    first = _write(tmp_path, "a.xml", '<network_smoothing enabled="true"/>')
    second = _write(tmp_path, "b.xml", '<network_smoothing enabled="false"/>')

    with pytest.raises(ValueError) as excinfo:
        load_additional_config(f"{first},{second}")

    message = str(excinfo.value)
    assert "network_smoothing" in message
    assert os.path.basename(first) in message
    assert os.path.basename(second) in message
    assert "last-one-wins" in message


def test_two_files_claiming_the_same_vehicle_type_is_an_error(tmp_path):
    first = _write(
        tmp_path,
        "a.xml",
        '<vehicle_types><vehicle vehicle_type="hybrid" mass="32"/></vehicle_types>',
    )
    second = _write(
        tmp_path,
        "b.xml",
        '<vehicle_types><vehicle vehicle_type="hybrid" mass="40"/></vehicle_types>',
    )

    with pytest.raises(ValueError) as excinfo:
        load_additional_config(f"{first},{second}")

    message = str(excinfo.value)
    assert "vehicle_type='hybrid'" in message
    assert os.path.basename(first) in message
    assert os.path.basename(second) in message


def test_two_files_claiming_the_same_corridor_override_is_an_error(tmp_path):
    first = _write(
        tmp_path,
        "a.xml",
        '<corridor_overrides><corridor corridor_id="c3" comm_quality="0.9"/>'
        "</corridor_overrides>",
    )
    second = _write(
        tmp_path,
        "b.xml",
        '<corridor_overrides><corridor corridor_id="c3" nav_quality="0.5"/>'
        "</corridor_overrides>",
    )
    with pytest.raises(ValueError, match="corridor_id='c3'"):
        load_additional_config(f"{first},{second}")


def test_repeating_a_row_within_ONE_file_stays_allowed(tmp_path):
    """One document is an authored sequence, not two files disagreeing."""
    path = _write(
        tmp_path,
        "a.xml",
        '<vehicle_types><vehicle vehicle_type="hybrid" mass="32"/>'
        '<vehicle vehicle_type="hybrid" mass="40"/></vehicle_types>',
    )
    rows = load_additional_config(path)["vehicle_types"]
    assert [row["mass"] for row in rows] == [32, 40]


# ---------------------------------------------------------------------------
# Failures name the file
# ---------------------------------------------------------------------------

def test_a_malformed_file_is_named(tmp_path):
    good = _write(tmp_path, "good.xml", '<network_smoothing enabled="true"/>')
    bad = tmp_path / "broken.xml"
    bad.write_text("<additional><vehicle_types>", encoding="utf-8")

    with pytest.raises(ValueError) as excinfo:
        load_additional_config(f"{good},{bad}")
    assert "broken.xml" in str(excinfo.value)


def test_a_missing_file_is_named(tmp_path):
    good = _write(tmp_path, "good.xml", '<network_smoothing enabled="true"/>')
    missing = tmp_path / "absent.xml"
    with pytest.raises(FileNotFoundError, match="absent.xml"):
        load_additional_config(f"{good},{missing}")


def test_the_validator_reports_each_missing_file_of_the_list(tmp_path):
    config = tmp_path / "simulation_config.xml"
    config.write_text(
        "<simulation_config><input>"
        f'<network_file value="{os.path.join(REPO_ROOT, "example/scenarios/default/network/airspace_network_enriched.osm")}"/>'
        f'<demand_file value="{os.path.join(REPO_ROOT, "example/scenarios/default/config/demand_config.xml")}"/>'
        '<additional_file value="absent_one.xml, absent_two.xml"/>'
        "</input></simulation_config>",
        encoding="utf-8",
    )
    result = validate_simulation_config(str(config))
    assert not result["ok"]
    joined = " ".join(result["errors"])
    assert "absent_one.xml" in joined
    assert "absent_two.xml" in joined


# ---------------------------------------------------------------------------
# The shipped demonstration
# ---------------------------------------------------------------------------

def test_the_shipped_case_lists_two_additional_files_and_both_take_effect():
    import xml.etree.ElementTree as ET

    config = os.path.join(CASE_DIR, "config_vehicle_type_override.xml")
    declared = (
        ET.parse(config).getroot().find("./input/additional_file").get("value")
    )
    files = split_input_file_list(declared)
    assert len(files) == 2, declared

    cfg = load_additional_config(
        declared, base_dir=os.path.dirname(config)
    )
    # One section came from each file, and both are present in the merge.
    assert cfg["network_smoothing"]["enabled"] is True
    assert [row["vehicle_type"] for row in cfg["vehicle_types"]] == ["hybrid"]

    assert validate_simulation_config(config)["ok"]
