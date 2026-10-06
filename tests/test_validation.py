"""The validator: tag level, graph level, soft diagnostics, scenario-wide.

Runs the ``validate`` subcommand the way the JOSM plugin does where the
process boundary matters (LOFTMSG lines, exit codes), and the report builders
in-process where it does not.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from loft_edit import validation
from loft_edit.validation import scenario as scenario_module
from loft_edit.validation import soft as soft_module
from loft_edit.validation import tag_level
from tests.conftest import FIXTURES, REPO_ROOT, SAMPLE, guarded_files, run_cli

VALIDATION_SOURCES = sorted((REPO_ROOT / "src" / "loft_edit" / "validation").glob("*.py"))
CONTRACT_SOURCE = REPO_ROOT / "src" / "loft_edit" / "contract.py"


def _validation_source() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in VALIDATION_SOURCES)


def _osm_document(nodes, ways, relations=None) -> str:
    parts = [
        "<?xml version='1.0' encoding='UTF-8'?>",
        "<osm version='0.6' generator='contract-test'>",
        "  <bounds minlat='42.26' minlon='-83.76' maxlat='42.32' maxlon='-83.68'/>",
    ]
    parts.extend(nodes)
    parts.extend(ways)
    parts.extend(relations or [])
    parts.append("</osm>")
    return "\n".join(parts) + "\n"


def _node(osm_id: int, lat: float, lon: float, tags: dict[str, str]) -> str:
    tag_lines = "".join(f"    <tag k='{k}' v='{v}'/>\n" for k, v in tags.items())
    return f"  <node id='{osm_id}' lat='{lat}' lon='{lon}' version='1'>\n{tag_lines}  </node>"


def _way(osm_id: int, refs: list[int], tags: dict[str, str]) -> str:
    nd_lines = "".join(f"    <nd ref='{r}'/>\n" for r in refs)
    tag_lines = "".join(f"    <tag k='{k}' v='{v}'/>\n" for k, v in tags.items())
    return f"  <way id='{osm_id}' version='1'>\n{nd_lines}{tag_lines}  </way>"


def _run_validator_json(network_path: Path) -> tuple[int, dict]:
    result = run_cli("validate", str(network_path), "--json")
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as exc:  # pragma: no cover - diagnostic aid
        raise AssertionError(
            f"validator did not print JSON.\nreturncode={result.returncode}\n"
            f"stdout={result.stdout[:4000]}\nstderr={result.stderr[:4000]}"
        ) from exc
    return result.returncode, report


def _tag_check_ids(report: dict) -> set[str]:
    return {msg.get("check_id", "") for msg in report.get("tag_report", {}).get("messages", [])}


def _tag_messages_by_check(report: dict, check_id: str) -> list[dict]:
    return [msg for msg in report.get("tag_report", {}).get("messages", []) if msg.get("check_id") == check_id]


def _shipped_networks() -> list[Path]:
    return [REPO_ROOT / path for path in guarded_files() if path.suffix == ".osm"
            and path.name != "ann_arbor_north_campus.osm"]


# ---------------------------------------------------------------------------
# Tag-level behaviour
# ---------------------------------------------------------------------------


def test_editor_validator_warns_on_static_alias_and_retired_tags(tmp_path: Path) -> None:
    network = tmp_path / "bad_contract_network.osm"
    network.write_text(
        _osm_document(
            nodes=[
                _node(1, 42.28, -83.74, {"airspace": "yes", "node_id": "n1", "node_type": "waypoint", "altitude": "0"}),
                _node(2, 42.29, -83.73, {"airspace": "yes", "node_id": "n2", "node_type": "waypoint", "altitude": "100", "smoothing_anchor": "yes"}),
            ],
            ways=[_way(10, [1, 2], {"airspace": "yes", "corridor_id": "c1", "corridor_type": "access_corridor",
                                    "direction": "reverse", "resource_type": "vertiport_interface",
                                    "nominal_speed_mps": "9", "vehicle_access": "all"})],
        ),
        encoding="utf-8",
    )
    returncode, report = _run_validator_json(network)
    assert returncode == 0
    check_ids = _tag_check_ids(report)
    assert {"LOFT-V-H35", "LOFT-V-H36", "LOFT-V-H39"} <= check_ids, sorted(check_ids)
    retired_keys = set()
    for msg in _tag_messages_by_check(report, "LOFT-V-H36"):
        assert msg["level"] == "warning"
        assert msg["fix"].startswith("remove_tag:"), msg
        retired_keys.add(msg["fix"].split(":", 1)[1])
    assert {"direction", "corridor_type", "resource_type"} <= retired_keys
    for warn_check in ("LOFT-V-H35", "LOFT-V-H39"):
        messages = _tag_messages_by_check(report, warn_check)
        assert messages and all(msg["level"] == "warning" for msg in messages), warn_check


def _split_fixture_document() -> str:
    return _osm_document(
        nodes=[
            _node(1, 42.28, -83.74, {"node_id": "a", "node_type": "waypoint", "altitude": "50"}),
            _node(2, 42.29, -83.73, {"node_id": "mid", "node_type": "intersection", "altitude": "50"}),
            _node(3, 42.30, -83.72, {"node_id": "b", "node_type": "waypoint", "altitude": "50"}),
        ],
        ways=[_way(10, [1, 2, 3], {"corridor_id": "c_main", "way_type": "corridor", "nominal_speed": "9"})],
    )


def test_validator_reports_unsplit_corridor_as_info(tmp_path: Path) -> None:
    network = tmp_path / "unsplit_network.osm"
    network.write_text(_split_fixture_document(), encoding="utf-8")
    returncode, report = _run_validator_json(network)
    assert returncode == 0
    h28 = _tag_messages_by_check(report, "LOFT-V-H28")
    assert h28 and all(msg["level"] == "info" for msg in h28)
    assert any("split it automatically" in msg["message"] for msg in h28)
    h27 = _tag_messages_by_check(report, "LOFT-V-H27")
    assert h27 and all(msg["level"] == "info" for msg in h27)
    assert any("Auto-split corridor" in msg["message"] for msg in h27)


def test_validator_dry_runs_simulator_loader_as_hard_check(tmp_path: Path) -> None:
    network = tmp_path / "loader_reject_network.osm"
    network.write_text(
        _osm_document(
            nodes=[
                _node(1, 42.28, -83.74, {"node_id": "n1", "node_type": "waypoint", "altitude": "0"}),
                _node(2, 42.29, -83.73, {"node_type": "waypoint", "altitude": "100"}),
            ],
            ways=[_way(10, [1, 2], {"corridor_id": "c1", "way_type": "corridor", "nominal_speed": "9"})],
        ),
        encoding="utf-8",
    )
    returncode, report = _run_validator_json(network)
    assert returncode == 1
    h27_errors = [m for m in _tag_messages_by_check(report, "LOFT-V-H27") if m["level"] == "error"]
    assert h27_errors
    assert any("simulator loader rejected the network" in m["message"] for m in h27_errors)


def test_validator_warns_and_ignores_object_id_tag(tmp_path: Path) -> None:
    network = tmp_path / "legacy_object_id_network.osm"
    network.write_text(
        _osm_document(
            nodes=[
                _node(1, 42.28, -83.74, {"node_id": "n1", "node_type": "waypoint", "altitude": "0"}),
                _node(2, 42.29, -83.73, {"node_id": "n2", "node_type": "waypoint", "altitude": "100"}),
            ],
            ways=[_way(10, [1, 2], {"corridor_id": "c1", "way_type": "corridor", "object_id": "legacy_name", "nominal_speed": "9"})],
        ),
        encoding="utf-8",
    )
    returncode, report = _run_validator_json(network)
    assert returncode == 0
    h35 = [m for m in _tag_messages_by_check(report, "LOFT-V-H35") if "legacy shared-ID" in m["message"]]
    assert h35 and all(m["level"] == "warning" for m in h35)


def test_validator_flags_restated_defaults_with_a_removal_quick_fix(tmp_path: Path) -> None:
    network = tmp_path / "stale_default_network.osm"
    network.write_text(
        _osm_document(
            nodes=[
                _node(1, 42.28, -83.74, {"node_id": "n1", "node_type": "vertiport", "altitude": "0", "pad_count": "1", "smoothing_weight": "1"}),
                _node(2, 42.29, -83.73, {"node_id": "n2", "node_type": "waypoint", "altitude": "30", "smoothing_weight": "2.5"}),
            ],
            ways=[_way(10, [1, 2], {"way_type": "corridor", "corridor_id": "c1", "vehicle_access": "all",
                                    "nominal_speed": "17.0", "geofencing_buffer": "55"})],
        ),
        encoding="utf-8",
    )
    returncode, report = _run_validator_json(network)
    assert returncode == 0
    s33 = _tag_messages_by_check(report, "LOFT-V-S33")
    assert s33 and all(msg["level"] == "info" for msg in s33)
    by_object = {msg["object"]: msg for msg in s33}
    assert set(by_object) == {"node_id:n1", "corridor_id:c1"}
    assert set(by_object["node_id:n1"]["fix"].split(":", 1)[1].split(",")) == {"pad_count", "smoothing_weight"}
    assert set(by_object["corridor_id:c1"]["fix"].split(":", 1)[1].split(",")) == {"vehicle_access", "nominal_speed"}
    assert "geofencing_buffer" not in by_object["corridor_id:c1"]["message"]

    # The host-UI line protocol carries the fix as a fifth column.
    lines_run = run_cli("validate", str(network), "--lines")
    fix_lines = [line.split("\t") for line in lines_run.stdout.splitlines()
                 if line.startswith("LOFTMSG\t") and "restate the simulator default" in line]
    assert fix_lines, lines_run.stdout
    assert all(len(parts) == 5 and parts[4].startswith("remove_tag:") for parts in fix_lines)


def test_the_loftmsg_wire_format_is_unchanged(tmp_path: Path) -> None:
    """``LOFTMSG\\t<level>\\t<object>\\t<message>[\\t<fix>]`` plus the report line."""
    network = tmp_path / "ok.osm"
    network.write_text(_split_fixture_document(), encoding="utf-8")
    report_path = tmp_path / "report.html"
    result = run_cli("validate", str(network), "--lines", "--html-report", str(report_path))
    assert result.returncode == 0, result.stderr
    loftmsg = [line for line in result.stdout.splitlines() if line.startswith("LOFTMSG\t")]
    assert loftmsg
    for line in loftmsg:
        parts = line.split("\t")
        assert 4 <= len(parts) <= 5, line
        assert parts[1] in {"error", "warning", "info"}, line
        assert re.match(r"LOFT-V-[HS]\d+ ", parts[3]), line
    assert f"AIRSPACE_VALIDATION_REPORT\t{report_path}" in result.stdout.splitlines()
    assert report_path.is_file()
    assert validation.LINE_MESSAGE_PREFIX == "LOFTMSG"


def _line_text(msg: dict) -> str:
    return f"{msg['check_id']} {msg['message']}" if msg.get("check_id") else msg["message"]


def test_the_lines_carry_every_soft_diagnostic_the_report_holds(tmp_path: Path) -> None:
    """The plugin's one "see the report" row counts the LOFT-V-S* lines.

    It keeps every soft finding out of JOSM's window and states how many the
    HTML report holds instead. ``--lines`` used to print the hard messages only,
    so that count was always zero and the row the user guide promises never
    appeared. The valid fixture has soft findings in both report tables: the
    soft diagnostics, and LOFT-V-S33 rows that the report lists with the hard
    messages.
    """
    network = Path(shutil.copy(FIXTURES / "valid_airspace_network.osm", tmp_path / "valid.osm"))
    report_path = tmp_path / "report.html"
    result = run_cli("validate", str(network), "--lines", "--html-report", str(report_path))
    assert result.returncode == 0, result.stderr
    lines = [line.split("\t") for line in result.stdout.splitlines() if line.startswith("LOFTMSG\t")]

    report = validation.build_report(network, None)
    hard = report["tag_report"]["messages"]
    soft = report["soft_report"]["messages"]
    assert soft, "the fixture no longer has soft diagnostics to stream"
    # One line per finding: the hard ones first, unchanged, then every soft one.
    assert [parts[3] for parts in lines] == [_line_text(msg) for msg in [*hard, *soft]]
    # The plugin tells the families apart by the check id alone.
    assert all(msg["check_id"].startswith("LOFT-V-S") for msg in soft)

    # ...so the number the plugin states is the number of LOFT-V-S* rows the
    # report it points at lists, whichever of its two tables a row is in.
    soft_lines = [parts for parts in lines if parts[3].startswith("LOFT-V-S")]
    html = report_path.read_text(encoding="utf-8")
    assert len(soft_lines) == html.count("<td><code>LOFT-V-S")
    assert len(soft_lines) > len(soft), "the S33 rows in the hard table count too"


def test_a_soft_message_without_a_check_id_still_reads_as_soft(capsys) -> None:
    # The plugin shows a line with no check id as a HARD finding; a soft one
    # must stay out of the window, so it is filed under the report's own
    # fallback id instead.
    validation.print_lines_report({
        "tag_report": {"messages": []},
        "soft_report": {"messages": [{"level": "info", "object": "network", "message": "x", "check_id": ""}]},
    })
    assert capsys.readouterr().out.splitlines() == ["LOFTMSG\tinfo\tnetwork\tLOFT-V-S00 x"]


def test_validator_offers_mint_ids_quick_fix_for_missing_and_duplicate_ids(tmp_path: Path) -> None:
    missing = tmp_path / "missing_id_network.osm"
    missing.write_text(
        _osm_document(
            nodes=[_node(1, 42.28, -83.74, {"node_type": "waypoint", "altitude": "0"}),
                   _node(2, 42.29, -83.73, {"node_id": "n2", "node_type": "waypoint", "altitude": "0"})],
            ways=[_way(10, [1, 2], {"way_type": "corridor"})],
        ),
        encoding="utf-8",
    )
    _rc, report = _run_validator_json(missing)
    h01 = _tag_messages_by_check(report, "LOFT-V-H01")
    assert h01 and all(msg["fix"] == "mint_ids" for msg in h01)

    duplicate = tmp_path / "duplicate_id_network.osm"
    duplicate.write_text(
        _osm_document(
            nodes=[_node(1, 42.28, -83.74, {"node_id": "n0", "node_type": "vertiport", "altitude": "0"}),
                   _node(2, 42.29, -83.73, {"node_id": "n0", "node_type": "vertiport", "altitude": "0"})],
            ways=[_way(10, [1, 2], {"corridor_id": "c0", "way_type": "corridor"})],
        ),
        encoding="utf-8",
    )
    _rc, report = _run_validator_json(duplicate)
    h26 = _tag_messages_by_check(report, "LOFT-V-H26")
    assert h26 and all(msg["fix"] == "mint_ids" for msg in h26)


def test_validator_accepts_way_type_only_network(tmp_path: Path) -> None:
    network = tmp_path / "way_type_network.osm"
    network.write_text(
        _osm_document(
            nodes=[_node(1, 42.28, -83.74, {"node_id": "vp1", "node_type": "vertiport", "altitude": "0"}),
                   _node(2, 42.29, -83.73, {"node_id": "n2", "node_type": "waypoint", "altitude": "100"})],
            ways=[_way(10, [1, 2], {"way_type": "corridor", "corridor_id": "c1"})],
        ),
        encoding="utf-8",
    )
    returncode, report = _run_validator_json(network)
    assert returncode == 0
    assert report["tag_report"]["authored_corridor_ways"] == 1
    assert report["tag_report"]["way_type_counts"] == {"corridor": 1}
    for retired_check in ("LOFT-V-H10", "LOFT-V-H19", "LOFT-V-H03"):
        assert retired_check not in _tag_check_ids(report)


def test_validator_flags_retired_corridor_type_with_remove_tag_fix(tmp_path: Path) -> None:
    network = tmp_path / "retired_label_network.osm"
    network.write_text(
        _osm_document(
            nodes=[_node(1, 42.28, -83.74, {"node_id": "n1", "node_type": "waypoint", "altitude": "0"}),
                   _node(2, 42.29, -83.73, {"node_id": "n2", "node_type": "waypoint", "altitude": "0"})],
            ways=[_way(10, [1, 2], {"way_type": "corridor", "corridor_id": "c1", "corridor_type": "sightseeing_loop"})],
        ),
        encoding="utf-8",
    )
    returncode, report = _run_validator_json(network)
    assert returncode == 0
    h36 = _tag_messages_by_check(report, "LOFT-V-H36")
    assert h36 and all(msg["level"] == "warning" for msg in h36)
    assert any(msg["fix"] == "remove_tag:corridor_type" for msg in h36)
    assert not _tag_messages_by_check(report, "LOFT-V-H11")


def test_validator_summarises_unset_optional_attributes_instead_of_listing_them() -> None:
    result = run_cli("validate", str(SAMPLE / "network" / "airspace_network.osm"))
    assert result.returncode == 0, result.stderr
    h12 = [line for line in result.stdout.splitlines() if "LOFT-V-H12" in line]
    assert len(h12) == 1, h12
    assert "corridor(s)" in h12[0] and "network:" in h12[0] and "[info]" in h12[0]


def test_validator_treats_a_site_without_coverage_radius_as_an_error(tmp_path: Path) -> None:
    network = tmp_path / "airspace_network.osm"
    network.write_text(
        _osm_document(
            nodes=[
                _node(1, 42.29, -83.73, {"node_id": "vp1", "node_type": "vertiport", "altitude": "0"}),
                _node(2, 42.30, -83.72, {"node_id": "wp1", "node_type": "waypoint", "altitude": "30"}),
                _node(3, 42.295, -83.725, {"node_id": "comm1", "node_type": "comm_site", "comm_model": "radius_decay"}),
            ],
            ways=[_way(10, [1, 2], {"way_type": "corridor", "corridor_id": "c1"})],
        ),
        encoding="utf-8",
    )
    returncode, report = _run_validator_json(network)
    assert returncode == 1
    radius_messages = _tag_messages_by_check(report, "LOFT-V-H40")
    assert radius_messages and all(msg["level"] == "error" for msg in radius_messages)
    assert any("coverage_radius" in msg["message"] for msg in radius_messages)


def test_a_landing_site_is_validated_as_an_airspace_node(tmp_path: Path) -> None:
    """``cont_site`` carries its own required attributes (LOFT-V-H07) and is
    never mistaken for a CNS site or an orphaned corridor node (LOFT-V-H04)."""
    network = tmp_path / "landing.osm"
    network.write_text(
        _osm_document(
            nodes=[
                _node(1, 42.28, -83.74, {"node_id": "vp1", "node_type": "vertiport", "altitude": "0"}),
                _node(2, 42.29, -83.73, {"node_id": "vp2", "node_type": "vertiport", "altitude": "0"}),
                _node(3, 42.285, -83.735, {"node_id": "ls1", "node_type": "cont_site", "altitude": "0",
                                           "vehicle_access": "all", "max_landing_rate_per_hour": "10"}),
                _node(4, 42.286, -83.736, {"node_id": "ls2", "node_type": "cont_site", "altitude": "0"}),
            ],
            ways=[_way(10, [1, 2], {"way_type": "corridor", "corridor_id": "c1"})],
        ),
        encoding="utf-8",
    )
    returncode, report = _run_validator_json(network)
    assert returncode == 1
    h07 = _tag_messages_by_check(report, "LOFT-V-H07")
    assert {msg["object"] for msg in h07} == {"node_id:ls2"}
    assert not _tag_messages_by_check(report, "LOFT-V-H04")
    assert not _tag_messages_by_check(report, "LOFT-V-H40")


def test_validator_enforces_the_flow_one_of_groups(tmp_path: Path) -> None:
    network = tmp_path / "flow_network.osm"
    network.write_text(
        _osm_document(
            nodes=[_node(1, 42.28, -83.74, {"node_id": "vp1", "node_type": "vertiport", "altitude": "0"}),
                   _node(2, 42.29, -83.73, {"node_id": "vp2", "node_type": "vertiport", "altitude": "0"})],
            ways=[_way(10, [1, 2], {"way_type": "corridor", "corridor_id": "c1"})],
        ),
        encoding="utf-8",
    )
    demand = tmp_path / "demand_config.xml"
    demand.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<demand_config>\n  <flows>\n'
        '    <flow flow_id="ok" origin="vp1" destination="vp2" arrival_rate_per_hour="24"/>\n'
        '    <flow origin="vp1" destination="vp2" arrival_rate_per_hour="8"/>\n'
        '    <flow flow_id="ok" origin="vp2" destination="vp1" arrival_rate_per_hour="9"/>\n'
        '    <flow flow_id="mixed_path" route="r1" origin="vp1" destination="vp2" period="60"/>\n'
        '    <flow flow_id="two_rates" origin="vp1" destination="vp2" arrival_rate="0.1" count="5"/>\n'
        '    <flow flow_id="no_rate" origin="vp1" destination="vp2"/>\n'
        '    <flow flow_id="half_od" origin="vp1" period="60"/>\n'
        '    <flow flow_id="stray" route="r1" period="60" cruise_speed="17"/>\n'
        "  </flows>\n</demand_config>\n",
        encoding="utf-8",
    )
    result = run_cli("validate", str(network), "--json", "--demand-file", str(demand))
    report = json.loads(result.stdout)
    h43 = _tag_messages_by_check(report, "LOFT-V-H43")
    by_flow: dict = {}
    for msg in h43:
        by_flow.setdefault(msg["object"], []).append(msg)
        assert msg["level"] == "error", msg
    assert any("missing required flow_id" in m["message"] for m in by_flow["flow:#2"])
    assert any("duplicate flow_id" in m["message"] for m in by_flow["flow_id:ok"])
    assert any("mixes" in m["message"] for m in by_flow["flow_id:mixed_path"])
    assert any("'arrival' choice must be made exactly one way" in m["message"] for m in by_flow["flow_id:two_rates"])
    assert any("no 'arrival' choice made" in m["message"] for m in by_flow["flow_id:no_rate"])
    assert any("incomplete 'path' choice" in m["message"] and "destination" in m["message"] for m in by_flow["flow_id:half_od"])
    stray = [m for m in by_flow["flow_id:stray"] if "unknown flow attribute" in m["message"]]
    assert stray and stray[0]["fix"] == "remove_tag:cruise_speed"


def test_h04_only_reports_isolated_corridor_topology_nodes(tmp_path: Path) -> None:
    root = ET.Element("osm", {"version": "0.6", "upload": "false"})
    ET.SubElement(root, "bounds", {"minlat": "42.0", "minlon": "-83.0", "maxlat": "42.1", "maxlon": "-82.9"})
    waypoint = ET.SubElement(root, "node", {"id": "-1", "lat": "42.01", "lon": "-82.99"})
    for key, value in {"node_id": "n_waypoint", "node_type": "waypoint", "altitude": "120"}.items():
        ET.SubElement(waypoint, "tag", {"k": key, "v": value})
    landing = ET.SubElement(root, "node", {"id": "-2", "lat": "42.02", "lon": "-82.98"})
    for key, value in {"node_id": "n_landing", "node_type": "cont_site", "altitude": "0", "vehicle_access": "all"}.items():
        ET.SubElement(landing, "tag", {"k": key, "v": value})
    path = tmp_path / "isolated_nodes.osm"
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)

    messages = validation.tag_level_report(path)["messages"]
    h04 = [m for m in messages if m.get("check_id") == "LOFT-V-H04"]
    assert len(h04) == 1
    assert h04[0]["object"] == "node:-1"
    assert "n_landing" not in json.dumps(h04)


def test_fixtures_carry_no_forbidden_corridor_tags() -> None:
    """The valid fixture and the sample are canonical; the broken one is not."""
    forbidden = {"pad_counts", "nominal_speed_mps", "geofencing_buffer_m", "vehicle_class",
                 "object_id", "altitude", "corridor_altitude", "follow_path_altitude",
                 "min_headway", "node_window", "corridor_type", "direction", "priority_corridor"}
    for network_path in (FIXTURES / "valid_airspace_network.osm", SAMPLE / "network" / "airspace_network.osm"):
        root = ET.parse(network_path).getroot()
        corridor_ways = [w for w in root.findall("way")
                         if {"way_type", "corridor_id"} & {t.get("k") for t in w.findall("tag")}]
        assert corridor_ways, network_path
        for way in corridor_ways:
            present = forbidden & {t.get("k") for t in way.findall("tag")}
            assert not present, (network_path.name, present)
    broken = ET.parse(FIXTURES / "broken_airspace_network.osm").getroot()
    assert any(forbidden & {t.get("k") for t in elem.findall("tag")} for elem in broken.iter())


# ---------------------------------------------------------------------------
# The curvature-versus-speed check is the simulator's own number
# ---------------------------------------------------------------------------


def test_curvature_versus_speed_comes_from_the_simulators_own_numbers(tmp_path: Path) -> None:
    from loft_edit.contract import (
        simulator_curvature_speed_cap_mps,
        simulator_plan_curvature,
        vehicle_max_turn_rate_deg,
    )

    turn_rates = vehicle_max_turn_rate_deg()
    assert turn_rates
    network = tmp_path / "tight_corner.osm"
    network.write_text(
        _osm_document(
            [_node(1, 42.2800, -83.7400, {"node_type": "vertiport", "node_id": "v1", "altitude": "0"}),
             _node(2, 42.2818, -83.7400, {"node_type": "waypoint", "node_id": "w1", "altitude": "0"}),
             _node(3, 42.2818, -83.7376, {"node_type": "vertiport", "node_id": "v2", "altitude": "0"})],
            [_way(10, [1, 2, 3], {"way_type": "corridor", "corridor_id": "c_tight", "nominal_speed": "25", "vehicle_access": "fixed_wing"})],
        ),
        encoding="utf-8",
    )
    _returncode, report = _run_validator_json(network)
    soft = [m for m in report.get("soft_report", {}).get("messages", []) if m.get("check_id") == "LOFT-V-S08"]
    assert soft
    finding = soft[0]
    assert finding["level"] == "warning"
    assert "turn radius" in finding["message"]
    assert "cap the planned speed at" in finding["message"]
    assert "for fixed_wing" in finding["message"]

    straight = [(0.0, 0.0, 0.0), (500.0, 0.0, 0.0), (1000.0, 0.0, 0.0)]
    assert simulator_curvature_speed_cap_mps(straight, turn_rates["fixed_wing"]) == float("inf")
    assert simulator_plan_curvature(straight) == 0.0
    radius_m = 100.0
    arc = [(radius_m * math.cos(math.radians(a)), radius_m * math.sin(math.radians(a)), 0.0) for a in range(0, 121, 2)]
    assert simulator_curvature_speed_cap_mps(arc, turn_rates["fixed_wing"]) == pytest.approx(
        math.radians(turn_rates["fixed_wing"]) * radius_m, rel=0.02)
    assert simulator_plan_curvature(arc) == pytest.approx(1.0 / radius_m, rel=0.02)


def test_no_second_copy_of_the_simulators_turn_rates_or_curvature() -> None:
    thresholds = json.loads((REPO_ROOT / "src" / "loft_edit" / "resources" / "schema" / "validation_thresholds.json").read_text(encoding="utf-8"))
    assert "vehicle_profile_max_turn_rate" not in thresholds
    source = _validation_source()
    assert "vehicle_turn_rates = vehicle_max_turn_rate_deg()" in source
    assert "_sampled_curve_radius" not in source
    assert "_available_turn_radius(" not in source
    assert "max_plan_curvature(" not in source
    assert "simulator_curvature_speed_cap_mps(" in source
    contract = CONTRACT_SOURCE.read_text(encoding="utf-8")
    assert "def vehicle_max_turn_rate_deg()" in contract
    assert "def simulator_curvature_speed_cap_mps(" in contract
    assert "_RouteSpeedProfilePlanner._curvature_speed_cap" in contract
    assert "def turn_feasible_speed_mps(" not in contract


def test_the_editor_predicts_the_speed_cap_the_simulator_will_actually_apply() -> None:
    from loft.mission.speed_profile import RouteSpeedProfilePlanner

    from loft_edit.contract import (
        SIMULATOR_ROOT,
        airspace_network_class,
        simulator_curvature_speed_cap_mps,
        vehicle_max_turn_rate_deg,
    )

    networks = [FIXTURES / "valid_airspace_network.osm", SAMPLE / "network" / "airspace_network.osm"]
    if SIMULATOR_ROOT is not None:
        case_study = SIMULATOR_ROOT / "example" / "scenarios" / "case_study" / "network"
        networks += [case_study / "airspace_network.osm", case_study / "airspace_network_enriched.osm"]
    networks = [path for path in networks if path.is_file()]
    assert networks

    turn_rates = vehicle_max_turn_rate_deg()
    assert len(turn_rates) >= 3
    planner = RouteSpeedProfilePlanner()
    compared = capped = 0
    for path in networks:
        network, _buildings, _bounds = airspace_network_class().load_osm(str(path))
        root = ET.parse(path).getroot()
        xyz = soft_module._node_xyz_index(root)
        authored = {}
        for way in root.findall("way"):
            corridor_id = tag_level.tags_of(way).get("corridor_id")
            if corridor_id:
                authored[corridor_id] = [xyz[nd.get("ref")] for nd in way.findall("nd") if nd.get("ref") in xyz]
        for corridor_id, corridor in sorted(network.corridors.items()):
            points = authored.get(corridor_id)
            assert points is not None, (path.name, corridor_id)
            for vehicle_type, turn_rate in sorted(turn_rates.items()):
                expected = float(planner._curvature_speed_cap(corridor, math.radians(turn_rate)))
                actual = simulator_curvature_speed_cap_mps(points, turn_rate)
                compared += 1
                if math.isinf(expected):
                    assert math.isinf(actual), (path.name, corridor_id, vehicle_type)
                    continue
                capped += 1
                assert actual == expected, (path.name, corridor_id, vehicle_type, actual, expected)
    assert compared >= 100
    assert capped >= 20


# ---------------------------------------------------------------------------
# Corridor proximity (LOFT-V-H34 / LOFT-V-S19) reads the NODE altitudes
# ---------------------------------------------------------------------------

#: Metres north per degree of latitude, close enough to place corridors a
#: chosen distance apart; the assertions allow for the projection's rounding.
_M_PER_DEG_LAT = 111_000.0


def _proximity_network(path: Path, corridors: list[list[tuple[float, float, str]]], buffer_m: str = "15") -> Path:
    """Corridors given as (metres north of 42.28 N, longitude, node altitude) waypoints.

    Altitude is authored on the nodes only, as the schema requires; no way
    carries an altitude tag. Every corridor gets the same geofencing_buffer.
    """
    nodes, ways, next_id = [], [], 1
    for index, waypoints in enumerate(corridors):
        refs = []
        for north_m, lon, altitude in waypoints:
            nodes.append(_node(next_id, 42.28 + north_m / _M_PER_DEG_LAT, lon,
                               {"node_id": f"n{next_id}", "node_type": "waypoint", "altitude": altitude}))
            refs.append(next_id)
            next_id += 1
        ways.append(_way(100 + index, refs, {"way_type": "corridor", "corridor_id": f"c{index}",
                                             "geofencing_buffer": buffer_m}))
    path.write_text(_osm_document(nodes, ways), encoding="utf-8")
    return path


def _proximity_findings(network: Path) -> tuple[list[dict], list[dict]]:
    report = validation.build_report(network, None)
    hard = [m for m in report["tag_report"]["messages"] if m.get("check_id") == "LOFT-V-H34"]
    soft = [m for m in report["soft_report"]["messages"] if m.get("check_id") == "LOFT-V-S19"]
    return hard, soft


def _level_pair(north_m: float, altitude_a: str = "100", altitude_b: str = "100") -> list[list[tuple[float, float, str]]]:
    """Two parallel east-west corridors about 820 m long, *north_m* apart."""
    return [
        [(0.0, -83.740, altitude_a), (0.0, -83.730, altitude_a)],
        [(north_m, -83.740, altitude_b), (north_m, -83.730, altitude_b)],
    ]


def test_corridors_closer_than_their_buffers_at_one_altitude_raise_h34(tmp_path: Path) -> None:
    # 20 m apart, 15 m buffers each: the buffers overlap by 10 m. The check used
    # to read altitude from the WAY's tags, which the schema forbids, so on a
    # correctly authored network like this one it never ran at all.
    network = _proximity_network(tmp_path / "close.osm", _level_pair(20.0))
    hard, soft = _proximity_findings(network)
    assert len(hard) == 1 and not soft, (hard, soft)
    finding = hard[0]
    assert finding["level"] == "warning"
    assert "c0 vs c1" in finding["message"]
    distance = float(re.search(r"horizontal distance ([\d.]+) m", finding["message"]).group(1))
    assert distance == pytest.approx(20.0, abs=0.5)
    assert "buffer sum 30.0 m" in finding["message"]
    assert "altitude gap 0.0 m" in finding["message"]
    # ...and it reaches the plugin's window: the hard family is what --lines emits.
    result = run_cli("validate", str(network), "--no-scenario", "--lines")
    assert any(line.startswith("LOFTMSG\twarning\t") and "LOFT-V-H34" in line
               for line in result.stdout.splitlines()), result.stdout[-3000:]


def test_corridors_inside_the_review_margin_raise_s19(tmp_path: Path) -> None:
    # 35 m apart: clear of the 30 m buffer sum, inside it plus the 10 m margin.
    hard, soft = _proximity_findings(_proximity_network(tmp_path / "margin.osm", _level_pair(35.0)))
    assert not hard and len(soft) == 1, (hard, soft)
    assert soft[0]["level"] == "warning"
    assert "buffer sum 30.0 m" in soft[0]["message"]


@pytest.mark.parametrize(("label", "corridors"), [
    ("well separated", _level_pair(200.0)),
    ("vertically separated", _level_pair(20.0, altitude_b="150")),
    ("vertically separated in feet", _level_pair(20.0, altitude_b="500 ft")),
    # The second corridor climbs to 200 m while still 300 m away and only then
    # closes to 20 m. Judged per segment it never comes near the first one at a
    # similar altitude; judged by its whole 100-200 m band it would.
    ("climbs before it closes in", [
        [(0.0, -83.740, "100"), (0.0, -83.735, "100"), (0.0, -83.730, "100")],
        [(300.0, -83.740, "100"), (300.0, -83.737, "200"), (20.0, -83.735, "200"), (20.0, -83.730, "200")],
    ]),
])
def test_separated_corridors_raise_neither_h34_nor_s19(tmp_path: Path, label: str, corridors) -> None:
    hard, soft = _proximity_findings(_proximity_network(tmp_path / "separated.osm", corridors))
    assert not hard and not soft, (label, hard, soft)


def test_a_feet_altitude_is_converted_before_the_vertical_rule(tmp_path: Path) -> None:
    # 300 ft is 91.44 m: 8.6 m below the corridor at 100 m, well inside the 30 m
    # vertical threshold. The 500 ft case above passes even if feet were read as
    # 0 m (a 100 m gap); this one passes only if they are converted.
    hard, soft = _proximity_findings(
        _proximity_network(tmp_path / "feet.osm", _level_pair(20.0, altitude_b="300 ft")))
    assert len(hard) == 1 and not soft, (hard, soft)
    assert "altitude gap 8.6 m" in hard[0]["message"]


def test_a_corridor_that_descends_into_another_is_judged_where_it_arrives(tmp_path: Path) -> None:
    # Level at 110 m for its second half, 20 m from a corridor at 100 m: the
    # 10 m gap there is below the 30 m vertical threshold, whatever the first
    # half's 200 m start says.
    corridors = [
        [(0.0, -83.740, "100"), (0.0, -83.735, "100"), (0.0, -83.730, "100")],
        [(20.0, -83.740, "200"), (20.0, -83.735, "110"), (20.0, -83.730, "110")],
    ]
    hard, _soft = _proximity_findings(_proximity_network(tmp_path / "descends.osm", corridors))
    assert len(hard) == 1, hard
    assert "altitude gap 10.0 m" in hard[0]["message"]


def test_a_corridor_with_an_unreadable_altitude_is_not_judged_for_proximity(tmp_path: Path) -> None:
    # A missing altitude is LOFT-V-H32 (the loader rejects it); reading it as
    # 0 m here would invent a vertical conflict with the corridor at ground level.
    network = _proximity_network(tmp_path / "unknown.osm", _level_pair(20.0, altitude_a="100", altitude_b="0"))
    text = network.read_text(encoding="utf-8").replace("<tag k='altitude' v='100'/>", "", 1)
    network.write_text(text, encoding="utf-8")
    report = validation.build_report(network, None)
    assert any(m.get("check_id") == "LOFT-V-H32" for m in report["tag_report"]["messages"])
    hard, soft = _proximity_findings(network)
    assert not hard and not soft, (hard, soft)


# ---------------------------------------------------------------------------
# Severity classification
# ---------------------------------------------------------------------------


def test_every_check_the_validator_can_emit_is_classified() -> None:
    emitted = set(re.findall(r'check_id="(LOFT-V-[HS]\d+)"', _validation_source()))
    assert len(emitted) > 30, sorted(emitted)
    classified = set(validation.CHECK_SEVERITY)
    assert emitted == classified, {
        "emitted but unclassified": sorted(emitted - classified),
        "classified but never emitted": sorted(classified - emitted),
    }
    assert set(validation.CHECK_SEVERITY.values()) <= {"error", "warning", "info"}


def test_no_soft_warning_asks_for_a_tag_value_that_cannot_exist(tmp_path) -> None:
    """A warning the user cannot clear is noise, so LOFT-V-S15 is retired.

    It warned on every vertiport tagged ``emergency_landing=yes`` (a tag in
    neither the schema nor the simulator) unless an incident way had
    ``way_type=priority``, which is not a valid way_type (LOFT-V-H41 warns on
    it). The fix it prescribed could not be applied.
    """
    network = tmp_path / "emergency_vertiport.osm"
    network.write_text(
        _osm_document(
            [_node(1, 42.2800, -83.7400, {"node_type": "vertiport", "node_id": "v1", "altitude": "0",
                                          "emergency_landing": "yes"}),
             _node(2, 42.2900, -83.7400, {"node_type": "vertiport", "node_id": "v2", "altitude": "0"})],
            [_way(10, [1, 2], {"way_type": "corridor", "corridor_id": "c1"})],
        ),
        encoding="utf-8",
    )
    report = soft_module.soft_check_report(network)
    assert not [m for m in report["messages"] if m.get("check_id") == "LOFT-V-S15"]
    assert "LOFT-V-S15" not in validation.CHECK_SEVERITY
    assert "emergency_landing" not in _validation_source()


def test_a_soft_diagnostic_may_never_claim_the_loader_rejects() -> None:
    soft_errors = [cid for cid, sev in validation.CHECK_SEVERITY.items() if cid.startswith("LOFT-V-S") and sev == "error"]
    assert not soft_errors, soft_errors


def test_no_capacity_judgement_is_classified_as_a_loader_rejection() -> None:
    for check_id in ("LOFT-V-H30", "LOFT-V-H31", "LOFT-V-H34"):
        assert validation.CHECK_SEVERITY[check_id] == "warning", check_id
    assert validation.PER_MESSAGE_SEVERITY_CHECKS == frozenset({"LOFT-V-H27", "LOFT-V-H30", "LOFT-V-H44"})
    source = _validation_source()
    for text in ("route demand references unknown route", "route demand {flow:.1f}/h exceeds route bottleneck"):
        assert text in source, text

    def level_before(message_text: str) -> str:
        call = source.split(message_text)[0].rsplit("_message(", 1)[-1]
        literals = re.findall(r'"(error|warning|info)"', call)
        assert literals, message_text
        return literals[0]

    assert level_before("route demand references unknown route") == "error"
    assert level_before("route demand {flow:.1f}/h exceeds route bottleneck") == "warning"
    assert level_before("aggregated route flow") == "warning"
    assert level_before("corridor geofencing buffers overlap") == "warning"


def test_the_classification_and_the_call_sites_agree_on_every_shipped_network() -> None:
    networks = _shipped_networks()
    assert len(networks) >= 3, networks
    levels: set[str] = set()
    for path in networks:
        report = validation.tag_level_report(path)
        disagreements = validation.severity_disagreements(report["messages"])
        assert not disagreements, (path.name, disagreements)
        levels.update(message["level"] for message in report["messages"])
    assert {"error", "warning", "info"} <= levels, levels

    broken = FIXTURES / "broken_airspace_network.osm"
    report = validation.build_report(broken, None)
    assert not report["severity_disagreements"]
    assert report["errors"] > 0 and report["warnings"] > 0
    assert report["check_severity"] == dict(sorted(validation.CHECK_SEVERITY.items()))


def test_a_misclassification_is_actually_detected() -> None:
    wrong_level = validation.severity_disagreements([{"check_id": "LOFT-V-H12", "level": "error", "object": "network"}])
    assert len(wrong_level) == 1 and wrong_level[0]["classified"] == "info"
    unclassified = validation.severity_disagreements([{"check_id": "LOFT-V-H99", "level": "error", "object": "network"}])
    assert len(unclassified) == 1 and unclassified[0]["classified"] == "<unclassified>"
    assert not validation.severity_disagreements([
        {"check_id": "LOFT-V-H27", "level": "info", "object": "network"},
        {"check_id": "LOFT-V-H27", "level": "error", "object": "network"},
        {"check_id": "LOFT-V-H30", "level": "error", "object": "route:r1"},
        {"check_id": "LOFT-V-H30", "level": "warning", "object": "relation:1"},
    ])


# ---------------------------------------------------------------------------
# Scenario-wide validation
# ---------------------------------------------------------------------------


def _make_scenario(root: Path, *, demand: str | None = None, network: bool = True, infrastructure: bool = False) -> Path:
    (root / "network").mkdir(parents=True, exist_ok=True)
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "scenario.json").write_text('{"name": "probe"}', encoding="utf-8")
    if network:
        shutil.copyfile(SAMPLE / "network" / "airspace_network.osm", root / "network" / "airspace_network.osm")
    if infrastructure:
        shutil.copyfile(SAMPLE / "network" / "infrastructure.osm", root / "network" / "infrastructure.osm")
    if demand is not None:
        (root / "config" / "demand_config.xml").write_text(demand, encoding="utf-8")
    return root


def test_what_a_scenario_comprises_is_derived_from_the_simulators_loader() -> None:
    from loft.config.loader import DEFAULT_SIMULATION_CONFIG

    from loft_edit import contract

    keys = contract.scenario_input_keys()
    assert keys == tuple(DEFAULT_SIMULATION_CONFIG["input"]), keys
    assert {"network_file", "demand_file", "infrastructure_file"} <= set(keys)
    assert contract.REQUIRED_SCENARIO_INPUT in keys
    resolved = contract.load_scenario_inputs(SAMPLE)
    for key in ("network_file", "demand_file", "infrastructure_file", "additional_file"):
        assert resolved[key] and Path(resolved[key]).is_file(), key


def test_a_cross_layer_reference_is_only_findable_scenario_wide(tmp_path: Path) -> None:
    demand = """<?xml version='1.0' encoding='utf-8'?>
<demand_config>
  <flows>
    <flow flow_id="f_ok" route="route_medical_um_to_ncrc" arrival_rate_per_hour="6"/>
    <flow flow_id="f_bad_route" route="route_999" arrival_rate_per_hour="6"/>
    <flow flow_id="f_bad_od" origin="vertiport_001" destination="vertiport_404" arrival_rate_per_hour="6"/>
  </flows>
</demand_config>
"""
    scenario = _make_scenario(tmp_path / "cross", demand=demand)
    report = validation.scenario_report(scenario)
    findings = [m for m in report["tag_report"]["messages"] if m["check_id"] == "LOFT-V-H45"]
    assert len(findings) == 2, [m["message"] for m in findings]
    assert all(m["level"] == "error" for m in findings)
    assert {m["object"] for m in findings} == {"flow_id:f_bad_route", "flow_id:f_bad_od"}
    assert {m["layer"] for m in findings} == {"demand_config.xml"}
    single = validation.tag_level_report(scenario / "network" / "airspace_network.osm")
    assert not [m for m in single["messages"] if m["check_id"] == "LOFT-V-H45" or "route_999" in m["message"]]


def test_an_incomplete_scenario_is_an_explicit_state_never_a_crash(tmp_path: Path) -> None:
    bare = validation.scenario_report(_make_scenario(tmp_path / "bare"))
    inventory = [m for m in bare["tag_report"]["messages"] if m["check_id"] == "LOFT-V-H44"]
    assert inventory and all(m["level"] == "info" for m in inventory)
    named = " ".join(m["message"] for m in inventory)
    for key in ("demand_file", "infrastructure_file", "additional_file"):
        assert key in named, key
    assert bare["errors"] == 0

    empty_dir = tmp_path / "empty"
    (empty_dir / "config").mkdir(parents=True)
    (empty_dir / "scenario.json").write_text('{"name": "empty"}', encoding="utf-8")
    empty = validation.scenario_report(empty_dir)
    assert empty["errors"] == 1
    assert any("no network_file" in m["message"] for m in empty["tag_report"]["messages"])
    validation.print_text_report(empty)
    html = tmp_path / "empty.html"
    validation.write_html_report(empty, html)
    assert html.is_file() and html.stat().st_size > 0

    # The CLI agrees: exit 1, no traceback, the scenario found by walking up
    # from the (absent) network path to the folder's scenario.json.
    result = run_cli("validate", str(empty_dir / "network" / "airspace_network.osm"))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Traceback" not in (result.stdout + result.stderr)
    assert "LOFT-V-H44" in result.stdout


def test_the_infrastructure_layer_is_validated_as_part_of_the_scenario(tmp_path: Path) -> None:
    scenario = _make_scenario(tmp_path / "cns", infrastructure=True)
    infrastructure = scenario / "network" / "infrastructure.osm"
    tree = ET.parse(infrastructure)
    radius_tag = next((t for t in tree.getroot().iter("tag") if t.get("k") == "coverage_radius"), None)
    assert radius_tag is not None
    radius_tag.set("k", "coverage_radius_broken")
    tree.write(infrastructure, encoding="utf-8", xml_declaration=True)

    report = validation.scenario_report(scenario)
    radius = [m for m in report["tag_report"]["messages"] if m["check_id"] == "LOFT-V-H40"]
    assert len(radius) == 1 and radius[0]["level"] == "error"
    assert radius[0]["layer"] == "infrastructure.osm"
    assert "infrastructure.osm" in report["layer_reports"]
    single = validation.tag_level_report(scenario / "network" / "airspace_network.osm")
    assert not [m for m in single["messages"] if m["check_id"] == "LOFT-V-H40"]

    # The JOSM-facing wrapper must not fall back to one-file mode either.
    assert validation.run(scenario / "network" / "airspace_network.osm", None, lines=True) == 1


def test_a_network_path_inside_a_scenario_validates_the_whole_scenario() -> None:
    wide = run_cli("validate", str(SAMPLE / "network" / "airspace_network.osm"))
    assert wide.returncode == 0, wide.stdout + wide.stderr
    assert "LOFT-V-H44" in wide.stdout
    assert "LOFT-V-H27" in wide.stdout
    # Naming a file explicitly says which files you mean, and the single-file
    # report loses nothing but the scenario inventory.
    single = validation.build_report(SAMPLE / "network" / "airspace_network.osm", None)
    assert "LOFT-V-H44" not in _tag_check_ids(single)
    assert "LOFT-V-H27" in _tag_check_ids(single)


def test_the_scenario_declaration_decides_which_geometry_is_validated(tmp_path: Path) -> None:
    from loft_edit.writers import write_additional_config

    scenario = _make_scenario(tmp_path / "declaration")
    additional = scenario / "config" / "additional.xml"
    write_additional_config(additional, smoothing_enabled=True)
    config = scenario / "config" / "simulation_config.xml"
    document = (
        "<?xml version='1.0' encoding='utf-8'?>\n<simulation_config>\n  <input>\n"
        "    <network_file value=\"../network/airspace_network.osm\"/>\n"
        "    <additional_file value=\"{option}\"/>\n  </input>\n</simulation_config>\n"
    )

    def soft_report(option: str) -> dict:
        config.write_text(document.format(option=option), encoding="utf-8")
        return validation.scenario_report(scenario)["soft_report"]

    declared = soft_report("additional.xml")
    assert declared["geometry_mode"] == "smoothed"
    undeclared = soft_report("")
    assert undeclared["geometry_mode"] == "authored"
    for report, mode in ((declared, "smoothed"), (undeclared, "authored")):
        stated = [m for m in report["messages"] if m["check_id"] == "LOFT-V-S16"]
        assert len(stated) == 1 and stated[0]["level"] == "info" and mode in stated[0]["message"]
    lengths = {
        mode: {str(m["corridor_id"]): float(m["length"]) for m in report["corridor_metrics"] if isinstance(m.get("length"), (int, float))}
        for mode, report in (("smoothed", declared), ("authored", undeclared))
    }
    assert lengths["smoothed"] and lengths["smoothed"] != lengths["authored"]


def test_the_scenario_is_recognised_by_content_not_by_folder_name(tmp_path: Path) -> None:
    scenario = _make_scenario(tmp_path / "oddly-named-project")
    assert scenario_module.resolve_scenario_root(scenario / "network" / "airspace_network.osm") == scenario.resolve()
    assert scenario_module.resolve_scenario_root(scenario) == scenario.resolve()
    loose = tmp_path / "loose"
    loose.mkdir()
    shutil.copyfile(SAMPLE / "network" / "airspace_network.osm", loose / "airspace_network.osm")
    assert scenario_module.resolve_scenario_root(loose / "airspace_network.osm") is None


# ---------------------------------------------------------------------------
# Public reports never leak primitive ids
# ---------------------------------------------------------------------------

RAW_NODE_A, RAW_NODE_B, RAW_WAY, RAW_ROUTE, RAW_MISSING_MEMBER = (
    "-918273645", "-918273646", "-817263544", "-716253443", "-615243341",
)


def test_validator_public_outputs_do_not_leak_primitive_ids(tmp_path: Path, capsys) -> None:
    network = tmp_path / "validator.osm"
    root = ET.Element("osm", {"version": "0.6", "generator": "semantic-id-test"})
    ET.SubElement(root, "bounds", {"minlat": "42.27", "minlon": "-83.75", "maxlat": "42.30", "maxlon": "-83.71"})
    first = ET.SubElement(root, "node", {"id": RAW_NODE_A, "lat": "42.28", "lon": "-83.74", "version": "1"})
    for k, v in {"node_id": "VP-ALPHA", "node_type": "vertiport", "altitude": "0", "pad_count": "2"}.items():
        ET.SubElement(first, "tag", {"k": k, "v": v})
    second = ET.SubElement(root, "node", {"id": RAW_NODE_B, "lat": "42.29", "lon": "-83.72", "version": "1"})
    for k, v in {"node_type": "vertiport", "altitude": "0", "pad_count": "2", "name": "Name must not become an ID"}.items():
        ET.SubElement(second, "tag", {"k": k, "v": v})
    way = ET.SubElement(root, "way", {"id": RAW_WAY, "version": "1"})
    ET.SubElement(way, "nd", {"ref": RAW_NODE_A})
    ET.SubElement(way, "nd", {"ref": RAW_NODE_B})
    for k, v in {"corridor_id": "CORRIDOR-ALPHA", "way_type": "corridor", "nominal_speed": "9"}.items():
        ET.SubElement(way, "tag", {"k": k, "v": v})
    relation = ET.SubElement(root, "relation", {"id": RAW_ROUTE, "version": "1"})
    ET.SubElement(relation, "member", {"type": "way", "ref": RAW_WAY, "role": ""})
    ET.SubElement(relation, "member", {"type": "node", "ref": RAW_MISSING_MEMBER, "role": ""})
    from loft_edit.contract import ROUTE_RELATION_TYPE

    for k, v in {"type": ROUTE_RELATION_TYPE, "route_id": "ROUTE-ALPHA"}.items():
        ET.SubElement(relation, "tag", {"k": k, "v": v})
    ET.ElementTree(root).write(network, encoding="utf-8", xml_declaration=True)

    report = validation.build_report(network, None)
    serialized = json.dumps(report, sort_keys=True)
    for raw_id in (RAW_NODE_A, RAW_NODE_B, RAW_WAY, RAW_ROUTE, RAW_MISSING_MEMBER):
        assert raw_id not in serialized
    assert any("route member #2" in m["message"] for m in _tag_messages_by_check(report, "LOFT-V-H21"))

    validation.print_text_report(report)
    validation.print_lines_report(report)
    console = capsys.readouterr().out
    html_path = tmp_path / "validation.html"
    validation.write_html_report(report, html_path)
    html = html_path.read_text(encoding="utf-8")
    for raw_id in (RAW_NODE_A, RAW_NODE_B, RAW_WAY, RAW_ROUTE, RAW_MISSING_MEMBER):
        assert raw_id not in console
        assert raw_id not in html


# ---------------------------------------------------------------------------
# Lenient loader tags: the validator's severity is the loader's
# ---------------------------------------------------------------------------


def _lenient_tag_network(path: Path, *, vertiport: dict[str, str], corridor: dict[str, str]) -> Path:
    path.write_text(
        _osm_document(
            [_node(1, 42.2800, -83.7400, {"node_type": "vertiport", "node_id": "v1", "altitude": "0", **vertiport}),
             _node(2, 42.2830, -83.7380, {"node_type": "vertiport", "node_id": "v2", "altitude": "0"})],
            [_way(10, [1, 2], {"way_type": "corridor", "corridor_id": "c1", **corridor})],
        ),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(("check_id", "vertiport", "corridor", "loader_says"), [
    ("LOFT-V-H06", {"pad_count": "0"}, {}, "pad_count"),
    ("LOFT-V-H06", {"pad_count": "1.5"}, {}, "pad_count"),
    ("LOFT-V-H13", {}, {"nominal_speed": "-1"}, "nominal_speed"),
    ("LOFT-V-H13", {}, {"nominal_speed": "fast"}, "nominal_speed"),
    ("LOFT-V-H17", {}, {"geofencing_buffer": "-5"}, "geofencing_buffer"),
])
def test_a_tag_the_loader_ignores_with_a_warning_is_a_warning(tmp_path, check_id, vertiport, corridor, loader_says):
    """pad_count, nominal_speed and geofencing_buffer are parsed leniently by
    the simulator: a bad value is ignored with a warning and the network
    loads. "error" means the loader rejects, so these are warnings."""
    from loft_edit.contract import airspace_network_class
    import contextlib
    import io

    network = _lenient_tag_network(tmp_path / "lenient.osm", vertiport=vertiport, corridor=corridor)
    report = validation.tag_level_report(network)
    found = [m for m in report["messages"] if m["check_id"] == check_id]
    assert len(found) == 1, report["messages"]
    assert found[0]["level"] == "warning"
    assert validation.CHECK_SEVERITY[check_id] == "warning"
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        airspace_network_class().load_osm(str(network))
    assert loader_says in sink.getvalue() and "ignoring it" in sink.getvalue()


@pytest.mark.parametrize("corridor", [
    {"geofencing_buffer": "0"},
    {"geofencing_buffer": "40 m"},
    {"nominal_speed": "17"},
])
def test_a_value_the_loader_accepts_is_not_reported(tmp_path, corridor):
    """geofencing_buffer is non-negative (0 is legal) and both are measurements
    with an optional unit, exactly as the loader parses them."""
    network = _lenient_tag_network(tmp_path / "ok.osm", vertiport={"pad_count": "2"}, corridor=corridor)
    report = validation.tag_level_report(network)
    assert not [m for m in report["messages"] if m["check_id"] in {"LOFT-V-H06", "LOFT-V-H13", "LOFT-V-H17"}]


# ---------------------------------------------------------------------------
# The validate command line: named inputs, --no-scenario, output
# ---------------------------------------------------------------------------


def test_validate_refuses_a_named_file_that_does_not_exist(tmp_path: Path) -> None:
    network = SAMPLE / "network" / "airspace_network.osm"
    missing = tmp_path / "nowhere"
    cases = [
        (("validate", str(missing / "x.osm")), "network file not found"),
        (("validate", str(network), "--demand-file", str(missing / "d.xml")), "demand file not found"),
        (("validate", str(network), "--additional-file", str(missing / "a.xml")), "additional file not found"),
        (("validate", str(network), "--thresholds", str(missing / "t.json")), "thresholds file not found"),
        (("validate", str(missing / "x.osm"), "--no-scenario"), "network file not found"),
    ]
    for args, expected in cases:
        result = run_cli(*args)
        assert result.returncode == 2, (args, result.stdout, result.stderr)
        assert expected in result.stderr, (args, result.stderr)
        assert "Traceback" not in result.stderr, (args, result.stderr)


def test_no_scenario_validates_only_the_named_network() -> None:
    network = SAMPLE / "network" / "airspace_network.osm"
    result = run_cli("validate", str(network), "--no-scenario", "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert "LOFT-V-H44" not in _tag_check_ids(report), "no scenario inventory in single-file mode"
    assert "LOFT-V-H27" in _tag_check_ids(report)
    assert not report.get("additional_file") and not report.get("demand_file")
    wide = json.loads(run_cli("validate", str(network), "--json").stdout)
    assert "LOFT-V-H44" in _tag_check_ids(wide)


def test_the_report_order_does_not_depend_on_the_hash_seed() -> None:
    """The graph used to be seeded by iterating a set of string ids, and string
    hashing is randomised per process, so the vertiport lists of the text,
    --json and HTML reports changed order from run to run."""
    import os
    import subprocess
    import sys

    network = SAMPLE / "network" / "airspace_network.osm"
    outputs = []
    for seed in ("1", "2", "3"):
        completed = subprocess.run(
            [sys.executable, "-m", "loft_edit", "validate", str(network), "--json", "--no-scenario"],
            cwd=str(REPO_ROOT), capture_output=True, env={**os.environ, "PYTHONHASHSEED": seed},
        )
        assert completed.returncode == 0, completed.stderr
        report = json.loads(completed.stdout.decode("utf-8"))
        outputs.append(report["graph_report"])
    assert outputs[0] == outputs[1] == outputs[2]
    root = ET.parse(network).getroot()
    in_document = [
        tag.get("v") for node in root.findall("node")
        for tag in node.findall("tag")
        if tag.get("k") == "node_id"
        and any(t.get("k") == "node_type" and t.get("v") == "vertiport" for t in node.findall("tag"))
    ]
    assert outputs[0]["vertiports"] == in_document


def test_validate_output_is_utf8_whatever_the_console_code_page(tmp_path: Path) -> None:
    """The JOSM plugin runs validate with neither PYTHONIOENCODING nor
    PYTHONUTF8 and decodes stdout as UTF-8. A project path outside the
    Windows ANSI code page used to crash the first print (exit 1, zero
    findings: a silent false-clean), and an accented path came back
    mis-decoded so the report link pointed nowhere."""
    import os
    import subprocess
    import sys

    project = tmp_path / "enc_张三 spéce" / "s"
    shutil.copytree(SAMPLE, project)
    report_path = project / "export" / "validation" / "validation_report.html"
    env = {key: value for key, value in os.environ.items()
           if key not in {"PYTHONIOENCODING", "PYTHONUTF8"}}
    completed = subprocess.run(
        [sys.executable, "-m", "loft_edit", "validate",
         str(project / "network" / "airspace_network.osm"),
         "--lines", "--html-report", str(report_path)],
        cwd=str(REPO_ROOT), capture_output=True, env=env,
    )
    assert completed.returncode == 0, completed.stderr.decode("utf-8", "replace")
    stdout = completed.stdout.decode("utf-8")  # strict: must be valid UTF-8
    line = next(line for line in stdout.splitlines() if line.startswith("AIRSPACE_VALIDATION_REPORT\t"))
    assert Path(line.split("\t", 1)[1]).is_file()
    assert "张三" in line and "spéce" in line
