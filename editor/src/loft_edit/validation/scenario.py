"""Whole-report assembly and scenario-wide validation.

WHY SCENARIO-WIDE. The simulator does not load a layer, it loads a SCENARIO:
network + infrastructure + demand + config, connected by
config/simulation_config.xml. A cross-layer defect - a demand flow naming an
origin no node in the network carries - is invisible to any amount of
validating one file, because neither file is wrong on its own. What a
scenario comprises is DERIVED from the loader's own <input> section
(:func:`loft_edit.contract.scenario_input_keys`), and each input is resolved
by the loader's own resolve_path - so the editor opens exactly the files the
simulator would.
"""

from __future__ import annotations

import contextlib
import io
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from loft_edit.contract import (
    REQUIRED_SCENARIO_INPUT,
    airspace_network_class,
    is_route_relation,
    load_scenario_inputs,
    scenario_config_document,
    scenario_input_keys,
)
from loft_edit.osm import tags_of
from loft_edit.validation.graph_level import graph_level_report
from loft_edit.validation.soft import _corridor_proximity_messages, soft_check_report
from loft_edit.validation.tag_level import (
    CHECK_SEVERITY,
    _flow_attribute,
    _load_thresholds,
    _message,
    _public_identity_maps,
    _public_identity_value,
    _publicize_validation_sections,
    severity_disagreements,
    tag_level_report,
)


def _simulator_loader_dry_run(path: Path) -> tuple[str, list[str]]:
    """Dry-run the simulator's real network loader against the network file.

    Nothing is written; the loader's stdout (auto-split notices, warn+default
    lines, load summary) is captured. Returns ``(error_message, stdout_lines)``
    where ``error_message`` is empty on success.
    """
    airspace_network = airspace_network_class()
    buffer = io.StringIO()
    error = ""
    try:
        with contextlib.redirect_stdout(buffer):
            airspace_network.load_osm(str(path))
    except Exception as exc:  # noqa: BLE001 - every loader failure IS the check result
        error = f"{exc}"
    lines = [
        line.strip()
        for line in buffer.getvalue().splitlines()
        if line.strip() and not line.startswith("Loading network from ")
    ]
    return error, lines


def build_report(
    path: Path,
    additional_file: Path | None,
    thresholds_path: Path | None = None,
    demand_file: Path | None = None,
) -> dict:
    thresholds = _load_thresholds(thresholds_path)
    identity_maps = _public_identity_maps(ET.parse(path).getroot())
    tag_report = tag_level_report(path, demand_file=demand_file)
    graph_report = graph_level_report(path, additional_file)
    soft_report = soft_check_report(
        path,
        thresholds,
        additional_file=additional_file,
    )
    proximity_hard, proximity_soft = _corridor_proximity_messages(path, thresholds, additional_file)
    tag_report["messages"].extend(proximity_hard)
    soft_report["messages"].extend(proximity_soft)
    soft_report["warnings"] = sum(1 for msg in soft_report["messages"] if msg["level"] == "warning")
    soft_report["info"] = sum(1 for msg in soft_report["messages"] if msg["level"] == "info")
    soft_report["by_check"] = dict(sorted(Counter(
        msg.get("check_id", "LOFT-V-S00") for msg in soft_report["messages"]
    ).items()))

    # Authoritative hard check: dry-run the simulator's actual network loader.
    # LOFT-V-H27 (error): the loader raised; its message uses semantic ids.
    # On success the loader's stdout lines (auto-split notices, warn+default
    # lines, load summary) are surfaced as info messages.
    loader_error, loader_stdout = _simulator_loader_dry_run(path)
    if loader_error:
        tag_report["messages"].append(_message(
            "error",
            "network",
            f"simulator loader rejected the network: {loader_error}",
            check_id="LOFT-V-H27",
        ))
    else:
        for line in loader_stdout:
            tag_report["messages"].append(_message(
                "info",
                "network",
                f"simulator loader: {line}",
                check_id="LOFT-V-H27",
            ))

    # LOFT-V-H28 (info): a corridor way crosses a topology boundary at an
    # interior node (shared ref / intersection / diverging point / vertiport).
    # The simulator splits such ways automatically at load time; Normalize
    # Corridor Topology materializes the split with stable authored ids.
    authored = tag_report["authored_corridor_ways"]
    loaded = graph_report["loaded_corridors"]
    for item in tag_report.get("split_summary", []):
        corridor_id = _public_identity_value(identity_maps, "way", item.get("way_id"))
        split_nodes = [
            _public_identity_value(identity_maps, "node", node_ref)
            for node_ref in item.get("split_at", [])
        ]
        tag_report["messages"].append(_message(
            "info",
            f"way:{item['way_id']}",
            f"corridor {corridor_id} crosses interior topology Node ID(s) {split_nodes}; "
            f"the simulator will split it automatically into {item['segments']} corridors "
            "at load time - run Auto-Split Corridors in JOSM to materialize the "
            "split with stable ids written into the file",
            check_id="LOFT-V-H28",
        ))
    # The editor-local graph reconstruction stays a soft diagnostic; the
    # simulator dry-run above is the authoritative loadability check.
    if graph_report.get("loader_error"):
        tag_report["messages"].append(_message(
            "warning",
            "graph",
            f"editor graph diagnostics could not load the network: {graph_report['loader_error']}",
            check_id="LOFT-V-H27",
        ))
    elif loaded < authored:
        tag_report["messages"].append(_message(
            "warning",
            "graph",
            f"editor graph loader produced only {loaded} corridor segments from {authored} corridor ways in the OSM file "
            "- some ways were dropped (missing node refs)",
            check_id="LOFT-V-H28",
        ))
    for cid in graph_report.get("isolated_corridors", []):
        tag_report["messages"].append(_message(
            "warning",
            f"corridor:{cid}",
            "corridor belongs to a component with no vertiport - unreachable in routing",
            check_id="LOFT-V-H29",
        ))

    _publicize_validation_sections(path, tag_report, graph_report, soft_report)
    errors = sum(1 for msg in tag_report["messages"] if msg["level"] == "error")
    warnings = sum(1 for msg in tag_report["messages"] if msg["level"] == "warning")
    return {
        "input": str(path),
        "additional_file": str(additional_file) if additional_file else "",
        "demand_file": str(demand_file) if demand_file else "",
        "errors": errors,
        "warnings": warnings,
        # The classification, and any message that disagrees with it. Both are
        # in every report so a misclassification is visible where the findings
        # are, not only in the test suite.
        "check_severity": dict(sorted(CHECK_SEVERITY.items())),
        "severity_disagreements": severity_disagreements(
            list(tag_report["messages"]) + list(soft_report["messages"])
        ),
        "diagnostic_warnings": soft_report["warnings"],
        "diagnostic_info": soft_report["info"],
        "tag_report": tag_report,
        "graph_report": graph_report,
        "soft_report": soft_report,
    }


# --- Scenario-wide validation ------------------------------------------------
#
# WHY THIS EXISTS. The simulator does not load a layer, it loads a SCENARIO:
# network + infrastructure + demand + config, connected by
# config/simulation_config.xml. A cross-layer defect - a demand flow naming an
# origin no node in the network carries - is invisible to any amount of
# validating one file, because neither file is wrong on its own. JOSM validates
# the ACTIVE data set, so left to itself the editor would ask the author to run
# validation once per layer and still never find those.
#
# What a scenario comprises is DERIVED, from the loader's own <input> section
# (loft_edit.contract.scenario_input_keys), and each input is resolved by the
# loader's own resolve_path - so the editor opens exactly the files the
# simulator would.


def _scenario_input_messages(inputs: dict[str, str]) -> list[dict[str, str]]:
    """LOFT-V-H44 (info): what the scenario has, and what it does without.

    An absent optional input is a NORMAL authored state - a project with no
    demand yet is a project being built - so this is information, never a
    defect, and it is stated EXPLICITLY rather than left as silence. Silence is
    what makes an incomplete scenario indistinguishable from a complete one
    that passed, which is the failure mode the owner asked about: "what happens
    when the scenario is incomplete".

    The missing NETWORK is the one exception, and it is an error: there is
    nothing to validate at all.
    """
    messages: list[dict[str, str]] = []
    present = [key for key in scenario_input_keys() if inputs.get(key)]
    absent = [key for key in scenario_input_keys() if not inputs.get(key)]
    messages.append(_message(
        "info",
        "scenario",
        "scenario inputs present: "
        + (", ".join(present) if present else "none")
        + ". Absent: "
        + (", ".join(absent) if absent else "none")
        + ". Every check below ran over the whole scenario, not over one layer: "
        "the simulator loads all of it at once, and a cross-layer defect is "
        "invisible in any single file",
        check_id="LOFT-V-H44",
    ))
    for key in absent:
        if key == REQUIRED_SCENARIO_INPUT:
            messages.append(_message(
                "error",
                "scenario",
                f"the scenario has no {key}: there is no airspace network to "
                "validate",
                check_id="LOFT-V-H44",
            ))
            continue
        messages.append(_message(
            "info",
            "scenario",
            f"the scenario has no {key}; the checks that need it did not run, "
            "and the simulator would run without it too",
            check_id="LOFT-V-H44",
        ))
    return messages


def _cross_layer_messages(
    network_path: Path,
    inputs: dict[str, str],
) -> list[dict[str, str]]:
    """LOFT-V-H45 (error): a reference one file makes into another that is not there.

    The class of defect that gave this whole mode its reason to exist. A demand
    flow's origin/destination is a node_id, and the nodes live in the network;
    a flow's route is a route_id, and the routes live in the network too. Each
    file is well formed on its own, so no single-layer run can see it, and the
    simulator fails at load time with the author's editor already closed.

    (The route_id case is LOFT-V-H30's error branch, which has always needed
    --demand-file. This adds the origin/destination case and the CNS-site case,
    and gives both a layer so the host UI can resolve them in the file that
    holds the offending object.)
    """
    messages: list[dict[str, str]] = []
    demand_file = inputs.get("demand_file", "")
    if not demand_file or not Path(demand_file).is_file():
        return messages
    try:
        network_root = ET.parse(network_path).getroot()
    except ET.ParseError:
        return messages
    try:
        demand_root = ET.parse(demand_file).getroot()
    except ET.ParseError as exc:
        return [_message(
            "error",
            "demand",
            f"could not parse the scenario's demand file: {exc}",
            check_id="LOFT-V-H45",
            layer=Path(demand_file).name,
        )]

    node_ids = {
        str(tags_of(node).get("node_id", "") or "").strip()
        for node in network_root.findall("node")
    }
    node_ids.discard("")
    route_ids = {
        str(tags_of(relation).get("route_id", "") or "").strip()
        for relation in network_root.findall("relation")
        if is_route_relation(tags_of(relation))
    }
    route_ids.discard("")

    for index, flow_elem in enumerate(demand_root.findall("./flows/flow"), start=1):
        flow_id = str(flow_elem.get("flow_id") or "").strip()
        token = f"flow_id:{flow_id}" if flow_id else f"flow:#{index}"
        for key, known, kind in (
            ("origin", node_ids, "node_id"),
            ("destination", node_ids, "node_id"),
            ("route", route_ids, "route_id"),
            ("route_id", route_ids, "route_id"),
        ):
            value = str(_flow_attribute(flow_elem, key) or "").strip()
            if not value or value in known:
                continue
            messages.append(_message(
                "error",
                token,
                f"demand {key}={value!r} names a {kind} the airspace network "
                "does not contain; the simulator loads both files together and "
                "would reject this scenario. Nothing is wrong with either file "
                "on its own, which is why validating one layer cannot find it",
                check_id="LOFT-V-H45",
                layer=Path(demand_file).name,
            ))
    return messages


def scenario_report(
    scenario_dir: Path,
    thresholds_path: Path | None = None,
) -> dict:
    """Validate a whole scenario: every input the simulator would load.

    The network goes through the full :func:`build_report`, unchanged, so
    nothing a single-file run reported is lost. On top of that:

    * the infrastructure layer is validated too, through the SAME
      :func:`tag_level_report` - its CNS-site branch (LOFT-V-H40, S30, S32) has
      always been there, and until now it only ran on sites that happened to sit
      in the network file, which is exactly where they must NOT be;
    * cross-layer references are checked (LOFT-V-H45);
    * every input is accounted for explicitly (LOFT-V-H44), present or absent.

    Every finding carries the ``layer`` it belongs to, so a host UI can resolve
    it against the file that holds the object rather than looking for it in the
    active layer and dropping it.
    """
    scenario_dir = Path(scenario_dir).resolve()
    inputs = load_scenario_inputs(scenario_dir)
    scenario_messages = _scenario_input_messages(inputs)

    network = inputs.get("network_file", "")
    if not network or not Path(network).is_file():
        # An explicit, complete report about a scenario with no network - never
        # a crash and never silence.
        return {
            "scenario": str(scenario_dir),
            "config_document": scenario_config_document(scenario_dir),
            "inputs": inputs,
            # The same keys every other report carries, so the text and HTML
            # writers render an incomplete scenario instead of dying on a
            # missing field. "Never a crash and never silence" is the owner's
            # requirement, and a KeyError in the printer is a crash.
            "input": inputs.get("network_file", "") or f"{scenario_dir} (no network_file)",
            "additional_file": inputs.get("additional_file", ""),
            "demand_file": inputs.get("demand_file", ""),
            "errors": sum(1 for m in scenario_messages if m["level"] == "error"),
            "warnings": 0,
            "diagnostic_warnings": 0,
            "diagnostic_info": 0,
            "check_severity": dict(sorted(CHECK_SEVERITY.items())),
            "severity_disagreements": severity_disagreements(scenario_messages),
            "tag_report": {
                "messages": scenario_messages,
                "airspace_nodes": 0,
                "authored_corridor_ways": 0,
                "route_relations": 0,
                "simulator_loader_segments_estimate": 0,
                "node_type_counts": {},
                "way_type_counts": {},
                "split_summary": [],
            },
            "graph_report": {
                "loaded_nodes": 0,
                "loaded_corridors": 0,
                "graph_edges": 0,
                "vertiports": [],
                "routable_vertiport_pairs": [],
                "unroutable_vertiport_pairs": [],
                "isolated_corridors": [],
            },
            "soft_report": {
                "messages": [],
                "warnings": 0,
                "info": 0,
                "by_check": {},
                "corridor_metrics": [],
                "thresholds": {},
                "geometry_mode": "drawn",
                "geometry_mode_reason": (
                    "the scenario has no network to check, smoothed or otherwise"
                ),
                "additional_file": "",
            },
            "layer_reports": {},
        }

    network_path = Path(network)
    additional = inputs.get("additional_file", "")
    demand = inputs.get("demand_file", "")
    report = build_report(
        network_path,
        Path(additional) if additional else None,
        thresholds_path,
        demand_file=Path(demand) if demand else None,
    )
    for message in report["tag_report"]["messages"]:
        message.setdefault("layer", "")
        if not message["layer"]:
            message["layer"] = network_path.name
    for message in report["soft_report"]["messages"]:
        message.setdefault("layer", "")
        if not message["layer"]:
            message["layer"] = network_path.name

    layer_reports: dict[str, dict] = {}
    infrastructure = inputs.get("infrastructure_file", "")
    if infrastructure and Path(infrastructure).is_file():
        infrastructure_path = Path(infrastructure)
        infrastructure_report = tag_level_report(infrastructure_path)
        for message in infrastructure_report["messages"]:
            message["layer"] = infrastructure_path.name
        # The infrastructure layer holds CNS sites and no corridors, so its
        # "no corridor touches this node" findings are structural noise here:
        # LOFT-V-H04 is about the NETWORK's loader dropping an unused airspace
        # node, and a CNS site is not one.
        infrastructure_report["messages"] = [
            message
            for message in infrastructure_report["messages"]
            if message.get("check_id") != "LOFT-V-H04"
        ]
        layer_reports[infrastructure_path.name] = infrastructure_report
        report["tag_report"]["messages"].extend(infrastructure_report["messages"])

    cross_layer = _cross_layer_messages(network_path, inputs)
    report["tag_report"]["messages"].extend(cross_layer)
    report["tag_report"]["messages"] = (
        scenario_messages + report["tag_report"]["messages"]
    )

    report["scenario"] = str(scenario_dir)
    report["config_document"] = scenario_config_document(scenario_dir)
    report["inputs"] = inputs
    report["layer_reports"] = layer_reports
    report["errors"] = sum(
        1 for m in report["tag_report"]["messages"] if m["level"] == "error"
    )
    report["warnings"] = sum(
        1 for m in report["tag_report"]["messages"] if m["level"] == "warning"
    )
    report["severity_disagreements"] = severity_disagreements(
        list(report["tag_report"]["messages"]) + list(report["soft_report"]["messages"])
    )
    return report


def resolve_scenario_root(path: Path) -> Path | None:
    """The scenario a file belongs to, or None.

    A scenario is recognised by its ``config/simulation_config.xml`` or its
    ``scenario.json``, walking up from *path*. Recognised by CONTENT and not by
    the folder's name, for the same reason the plugin recognises the network
    layer by content: a project may have been assembled by hand.
    """
    candidate = Path(path).resolve()
    if candidate.is_file():
        candidate = candidate.parent
    for directory in [candidate, *candidate.parents]:
        if (directory / "config" / scenario_config_document(directory)).is_file():
            return directory
        if (directory / "scenario.json").is_file():
            return directory
    return None
