"""``config/simulation_config.xml`` and its ``operation_strategy.xml`` sidecar.

simulation_config.xml is THE ONE OPTION-STYLE DOCUMENT. It is LOFT-Sim's
``.sumocfg``, so it follows SUMO's configuration form: a section GROUPS, and
every setting is its own element carrying a ``value`` attribute
(``<network_file value="..."/>``), exactly as a .sumocfg writes
``<net-file value="net.net.xml"/>``. This is a DELIBERATE, SCOPED exception:
demand_config.xml, additional.xml and operation_strategy.xml keep the
attribute-row form.

``<output>`` is the exception inside the exception. An output row carries
several parameters, so it is a RECORD, not an option - the shape SUMO itself
uses for its richer per-output definitions - and the element NAME is the kind.
Keys carry no unit suffix because SI base units are implicit.
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from pathlib import Path

from loft_edit.contract import (
    INPUT_FILE_LIST_SEPARATOR,
    OUTPUT_KINDS,
    OUTPUT_PATH_KEY,
    split_input_file_list,
)
from loft_edit.infrastructure import read_infrastructure_layer, sync_infrastructure_layer
from loft_edit.osm import write_xml_tree
from loft_edit.paths import DEFAULT_BACKGROUND_OSM_NAME, REPO_ROOT
from loft_edit.vocabulary import OUTPUT_KIND_ATTRIBUTES

#: ``<output>`` is a container of attribute-style rows, one per output KIND,
#: where the element NAME is the kind (``<summary_output file=.../>``) and the
#: path attribute is ``file``. ``interval`` and ``separation_threshold`` are SI
#: seconds/metres and carry no unit suffix.
OUTPUT_SECTION_DEFAULTS = {
    kind: dict(attributes) for kind, attributes in OUTPUT_KIND_ATTRIBUTES.items()
}


def output_file_name(kind: str) -> str:
    """The file one output kind writes, named after the kind.

    The simulator names each kind after the ROOT TAG of the document it emits,
    so ``summary_output`` writes ``summary_output.xml`` whose root tag is
    ``<summary_output>``. Deriving the basename here is what keeps the config
    writer and the packager naming the same file without a second naming table
    between them.
    """
    return f"{kind}.xml"


def default_background_osm_for_network(network_file: Path) -> Path | None:
    """Return the colocated OSM context file when a scenario provides one."""
    candidate = Path(network_file).resolve().parent / DEFAULT_BACKGROUND_OSM_NAME
    return candidate if candidate.exists() else None


def config_relative_text(path: Path, config_path: Path) -> str:
    target = Path(path).resolve()
    base = Path(config_path).resolve().parent
    try:
        return os.path.relpath(target, base).replace(os.sep, "/")
    except ValueError:
        return target.as_posix()


def additional_file_text(additional_file, config_path: Path) -> str:
    """Render ``input.additional_file``, which accepts a LIST of files.

    One additional document or several, read left to right in the order given -
    SUMO's own ``additional-files`` option takes a comma-separated list the
    same way. Merge order is document order, and the simulator reports a
    collision by naming both files rather than letting the last one win, so the
    order this writes is the order that decides nothing silently.
    """
    if isinstance(additional_file, (str, Path)):
        paths = [additional_file]
    else:
        paths = list(additional_file)
    separator = f"{INPUT_FILE_LIST_SEPARATOR}"
    return separator.join(
        config_relative_text(Path(path), config_path) for path in paths if str(path).strip()
    )


def _write_option_section(root: ET.Element, name: str, options: dict[str, str]) -> ET.Element:
    """Append one ``.sumocfg``-style option SECTION to a simulation config.

    A section groups and carries no attributes of its own; each setting is a
    child element named for the key, with the value in a ``value`` attribute -
    ``<input><network_file value="..."/></input>``, the way a .sumocfg writes
    ``<net-file value="net.net.xml"/>``.
    """
    section = ET.SubElement(root, name)
    for key, value in options.items():
        ET.SubElement(section, str(key), {"value": str(value)})
    return section


def strategic_model_for_mode(mode: str) -> str:
    """Map historical editor mode names onto Operation Strategy v2 models.

    Returns the strategic model name, or "" for no strategic model. Arrival
    processes (``poisson``) belong to the demand input, and ACI attaches at
    runtime, so both map to no strategic model.
    """
    normalized = str(mode or "").strip().lower()
    if normalized in {"", "none", "poisson", "external_policy", "external_aci"}:
        return ""
    if normalized in {"preflight_4d", "4d_preflight", "strategic_4d", "4d_volume"}:
        return "4d_volume"
    if normalized == "4d_volume_opt":
        return "4d_volume_opt"
    if normalized in {
        "capacity_limited_departure",
        "capacity_metered_departure",
        "capacity_meter_departure",
    }:
        return "capacity_limited_departure"
    if normalized == "element_centric_dcb":
        return "element_centric_dcb"
    if normalized == "element_centric_dcb_opt":
        return "element_centric_dcb_opt"
    raise SystemExit(
        f"error: unknown strategic mode '{mode}'; use one of "
        "poisson (no strategic model), 4d_volume, 4d_volume_opt, "
        "capacity_limited_departure, element_centric_dcb, "
        "element_centric_dcb_opt"
    )


def _write_operation_strategy(
    output_path: Path,
    *,
    model: str,
    priority_od: str,
    priority_node_ids: str,
    planning_horizon_s: float,
    regular_vehicle_type: str,
    priority_vehicle_type: str,
    separation_time_s: float,
    node_separation_time_s: float,
    departure_search_step_s: float,
    max_departure_delay_s: float,
    max_flights: str,
    fourd_rolling: bool,
    fourd_replan_interval_s: float,
    fourd_announce_lead_s: float,
    fourd_commit_horizon_s: float,
    fourd_optimize_iterations: int,
    fourd_optimize_patience: int,
    capacity_scope: str,
    default_capacity_per_hour: float,
    burst_window_s: float,
    max_ground_delay_s: float,
    reject_after_max_delay: bool,
    dcb_capacity_per_hour: str,
    dcb_capacity_window_s: float,
    dcb_horizon_s: float,
    dcb_release_step_s: float,
    dcb_metering_interval_s: float,
    dcb_default_speed_mps: float,
    dcb_opt_smoothing_weight: float,
    dcb_opt_spread_target: float,
    dcb_opt_spread_tolerance: float,
) -> None:
    """Write the strategic sidecar a generated scenario points at.

    Attribute-style throughout, and keys carry no unit suffix. This writes only
    the SCENARIO-level strategic model the user picked in the Write Simulation
    Config dialog, plus the module-level tactical defaults. It writes no
    per-element rows: in-trail spacing, sequencing and the rest are not network
    attributes and this editor has no vocabulary for them.
    """
    scenario_label = output_path.resolve().parent.parent.name or "scenario"
    root = ET.Element(
        "operation_strategy",
        {"strategy_id": f"{scenario_label}_operation_v2", "schema_version": "2.0"},
    )

    strategic_attributes: dict[str, str] = {}
    parameter_attributes: dict[str, str] = {}
    if model:
        strategic_attributes["model"] = model
        parameter_attributes["regular_vehicle_type"] = str(regular_vehicle_type or "hybrid")
        parameter_attributes["priority_vehicle_type"] = str(priority_vehicle_type or "hybrid")
        if str(priority_node_ids or "").strip():
            parameter_attributes["priority_node_ids"] = str(priority_node_ids).strip()
        if str(priority_od or "").strip():
            parameter_attributes["medical_priority_od_node_ids"] = str(priority_od).strip()
        if model in {"4d_volume", "4d_volume_opt"}:
            parameter_attributes["planning_horizon"] = f"{float(planning_horizon_s):g}"
            parameter_attributes["separation_time"] = f"{float(separation_time_s):g}"
            parameter_attributes["node_separation_time"] = f"{float(node_separation_time_s):g}"
            parameter_attributes["departure_search_step"] = f"{float(departure_search_step_s):g}"
            parameter_attributes["max_departure_delay"] = f"{float(max_departure_delay_s):g}"
            if str(max_flights).strip():
                parameter_attributes["max_flights"] = str(max_flights).strip()
        if model == "4d_volume_opt":
            parameter_attributes["fourd_rolling"] = "true" if fourd_rolling else "false"
            parameter_attributes["fourd_replan_interval"] = f"{float(fourd_replan_interval_s):g}"
            parameter_attributes["fourd_announce_lead"] = f"{float(fourd_announce_lead_s):g}"
            parameter_attributes["fourd_commit_horizon"] = f"{float(fourd_commit_horizon_s):g}"
            parameter_attributes["fourd_optimize_iterations"] = str(int(fourd_optimize_iterations))
            parameter_attributes["fourd_optimize_patience"] = str(int(fourd_optimize_patience))
        if model == "capacity_limited_departure":
            parameter_attributes["capacity_scope"] = str(capacity_scope or "route_bottleneck")
            parameter_attributes["queue_policy"] = "priority_fifo"
            parameter_attributes["default_capacity_per_hour"] = f"{float(default_capacity_per_hour):g}"
            parameter_attributes["burst_window"] = f"{float(burst_window_s):g}"
            parameter_attributes["max_ground_delay"] = f"{float(max_ground_delay_s):g}"
            parameter_attributes["reject_after_max_delay"] = (
                "true" if reject_after_max_delay else "false"
            )
        if model in {"element_centric_dcb", "element_centric_dcb_opt"}:
            parameter_attributes["dcb_capacity_per_hour"] = str(dcb_capacity_per_hour or "auto")
            parameter_attributes["dcb_capacity_window"] = f"{float(dcb_capacity_window_s):g}"
            parameter_attributes["dcb_horizon"] = f"{float(dcb_horizon_s):g}"
            parameter_attributes["dcb_release_step"] = f"{float(dcb_release_step_s):g}"
            parameter_attributes["dcb_metering_interval"] = f"{float(dcb_metering_interval_s):g}"
            parameter_attributes["dcb_default_speed"] = f"{float(dcb_default_speed_mps):g}"
            parameter_attributes["max_departure_delay"] = f"{float(max_departure_delay_s):g}"
            if str(max_flights).strip():
                parameter_attributes["max_flights"] = str(max_flights).strip()
        if model == "element_centric_dcb_opt":
            parameter_attributes["dcb_opt_smoothing_weight"] = f"{float(dcb_opt_smoothing_weight):g}"
            parameter_attributes["dcb_opt_spread_target"] = f"{float(dcb_opt_spread_target):g}"
            parameter_attributes["dcb_opt_spread_tolerance"] = f"{float(dcb_opt_spread_tolerance):g}"
            parameter_attributes["fourd_optimize_iterations"] = str(int(fourd_optimize_iterations))
            parameter_attributes["fourd_optimize_patience"] = str(int(fourd_optimize_patience))
    strategic = ET.SubElement(root, "strategic", strategic_attributes)
    if parameter_attributes:
        ET.SubElement(strategic, "parameters", parameter_attributes)

    tactical = ET.SubElement(root, "tactical")
    ET.SubElement(
        tactical,
        "defaults",
        {
            "corridor_model": "newell",
            "vertiport_model": "newell",
            "intersection_model": "fcfs",
        },
    )
    ET.SubElement(root, "contingency")
    write_xml_tree(ET.ElementTree(root), output_path)


def write_simulation_config(
    output_path: Path,
    *,
    network_file: Path,
    demand_file: Path,
    additional_file,
    output_dir: Path,
    background_osm_file: Path | None = None,
    priority_od: str = "",
    priority_node_ids: str = "",
    mode: str = "poisson",
    planning_horizon_s: float = 3600.0,
    total_duration_s: float = 3600.0,
    step_s: float | None = None,
    random_seed: int = 2002,
    regular_vehicle_type: str = "hybrid",
    priority_vehicle_type: str = "hybrid",
    separation_time_s: float = 45.0,
    node_separation_time_s: float = 10.0,
    departure_search_step_s: float = 1.0,
    max_departure_delay_s: float = 900.0,
    max_flights: str = "",
    fourd_rolling: bool = True,
    fourd_replan_interval_s: float = 60.0,
    fourd_announce_lead_s: float = 300.0,
    fourd_commit_horizon_s: float = 0.0,
    fourd_optimize_iterations: int = 240,
    fourd_optimize_patience: int = 60,
    capacity_scope: str = "route_bottleneck",
    default_capacity_per_hour: float = 60.0,
    burst_window_s: float = 60.0,
    max_ground_delay_s: float = 600.0,
    reject_after_max_delay: bool = True,
    dcb_capacity_per_hour: str = "auto",
    dcb_capacity_window_s: float = 300.0,
    dcb_horizon_s: float = 900.0,
    dcb_release_step_s: float = 1.0,
    dcb_metering_interval_s: float = 5.0,
    dcb_default_speed_mps: float = 10.0,
    dcb_opt_smoothing_weight: float = 0.0,
    dcb_opt_spread_target: float = 0.0,
    dcb_opt_spread_tolerance: float = 240.0,
    outputs: set[str] | None = None,
    safety_threshold_m: float = 10.0,
    fcd_interval_s: float = 1.0,
    summary_interval_s: float = 60.0,
    corridor_interval_s: float = 60.0,
) -> None:
    # Relocate any stray CNS site node onto the infrastructure layer first, so
    # the layer this config points at is complete before it is referenced.
    infrastructure_file = sync_infrastructure_layer(Path(network_file).resolve())
    site_nodes = read_infrastructure_layer(infrastructure_file)
    model = strategic_model_for_mode(mode)
    enabled_outputs = set(outputs) if outputs is not None else set(OUTPUT_SECTION_DEFAULTS.keys())
    preflight_mode = model in {"4d_volume", "4d_volume_opt", "element_centric_dcb_opt"}
    if not preflight_mode:
        enabled_outputs.discard("preflight_schedule")

    config_path = Path(output_path).resolve()
    strategy_path = config_path.parent / "operation_strategy.xml"
    _write_operation_strategy(
        strategy_path,
        model=model,
        priority_od=priority_od,
        priority_node_ids=priority_node_ids,
        planning_horizon_s=planning_horizon_s,
        regular_vehicle_type=regular_vehicle_type,
        priority_vehicle_type=priority_vehicle_type,
        separation_time_s=separation_time_s,
        node_separation_time_s=node_separation_time_s,
        departure_search_step_s=departure_search_step_s,
        max_departure_delay_s=max_departure_delay_s,
        max_flights=max_flights,
        fourd_rolling=fourd_rolling,
        fourd_replan_interval_s=fourd_replan_interval_s,
        fourd_announce_lead_s=fourd_announce_lead_s,
        fourd_commit_horizon_s=fourd_commit_horizon_s,
        fourd_optimize_iterations=fourd_optimize_iterations,
        fourd_optimize_patience=fourd_optimize_patience,
        capacity_scope=capacity_scope,
        default_capacity_per_hour=default_capacity_per_hour,
        burst_window_s=burst_window_s,
        max_ground_delay_s=max_ground_delay_s,
        reject_after_max_delay=reject_after_max_delay,
        dcb_capacity_per_hour=dcb_capacity_per_hour,
        dcb_capacity_window_s=dcb_capacity_window_s,
        dcb_horizon_s=dcb_horizon_s,
        dcb_release_step_s=dcb_release_step_s,
        dcb_metering_interval_s=dcb_metering_interval_s,
        dcb_default_speed_mps=dcb_default_speed_mps,
        dcb_opt_smoothing_weight=dcb_opt_smoothing_weight,
        dcb_opt_spread_target=dcb_opt_spread_target,
        dcb_opt_spread_tolerance=dcb_opt_spread_tolerance,
    )

    root = ET.Element("simulation_config")
    resolved_background_osm = background_osm_file or default_background_osm_for_network(network_file)
    input_options = {
        "network_file": config_relative_text(network_file, config_path),
        "demand_file": config_relative_text(demand_file, config_path),
        "additional_file": additional_file_text(additional_file, config_path),
        "operation_strategy_file": config_relative_text(strategy_path, config_path),
    }
    if resolved_background_osm:
        input_options["background_osm_file"] = config_relative_text(
            resolved_background_osm, config_path
        )
    if site_nodes:
        # The CNS infrastructure layer: one .osm document of site nodes, read
        # directly by the simulator. No join with any other file.
        input_options["infrastructure_file"] = config_relative_text(
            infrastructure_file, config_path
        )
    _write_option_section(root, "input", input_options)

    _write_option_section(
        root,
        "runtime",
        {"gui": "false", "random_seed": str(int(random_seed)), "randomize_seed": "false"},
    )

    time_options = {"begin": "0", "total_duration": f"{float(total_duration_s):g}"}
    if step_s is not None:
        time_options["step"] = f"{float(step_s):g}"
    _write_option_section(root, "time", time_options)

    # No <uncertainty> section is written. Sensing is always modelled by the
    # simulator, and the comm/nav/surv values are derived at session start from
    # the infrastructure layer, so there is nothing here for the config to say.
    # The switch this used to write, uncertainty.enabled, is retired: the
    # simulator rejects it naming the per-channel standard deviations instead.

    output = ET.SubElement(root, "output")
    interval_overrides = {
        "summary_output": summary_interval_s,
        "fcd_output": fcd_interval_s,
        "corridor_output": corridor_interval_s,
    }
    for kind in OUTPUT_KINDS:
        if kind not in enabled_outputs:
            continue
        defaults = OUTPUT_SECTION_DEFAULTS.get(kind, {})
        # One file per kind, named after the kind. The simulator names each
        # kind after the ROOT TAG of the document it writes, so this is also
        # the root tag the file will carry.
        attributes = {
            OUTPUT_PATH_KEY: config_relative_text(
                output_dir / output_file_name(kind), config_path
            ),
        }
        # begin/end are left unset: the sampling window defaults to the whole
        # run, and an authored blank would be a value nobody chose. `interval`
        # is only written where the kind honours it - the simulator REJECTS a
        # window parameter its output does not support, by name.
        if "interval" in defaults:
            attributes["interval"] = (
                f"{float(interval_overrides.get(kind, defaults['interval'])):g}"
            )
        if "separation_threshold" in defaults:
            attributes["separation_threshold"] = f"{float(safety_threshold_m):g}"
        ET.SubElement(output, kind, attributes)

    write_xml_tree(ET.ElementTree(root), output_path)


# ---------------------------------------------------------------------------
# Reading an existing simulation config (the packager's view of a scenario)
# ---------------------------------------------------------------------------


def input_option_text(config_src: Path | None, key: str) -> str:
    """Read one ``input`` OPTION out of a simulation config.

    simulation_config.xml is the one option-style document, so a setting is a
    child element with the value in a ``value`` attribute:
    ``<input><network_file value="..."/></input>``. The two older shapes -
    an attribute on ``<input>`` itself, and element text - are still read,
    because opening an old workspace must not first require migrating it.
    """
    if config_src is None or not config_src.exists():
        return ""
    try:
        root = ET.parse(config_src).getroot()
    except ET.ParseError:
        return ""
    input_elem = root.find("input")
    if input_elem is None:
        return ""
    option = input_elem.find(key)
    if option is not None:
        value = str(option.get("value") or "").strip()
        if value:
            return value
        return str(option.text or "").strip()
    return str(input_elem.get(key) or "").strip()


def resolve_config_path(config_src: Path, raw: str) -> Path:
    path = Path(raw)
    if path.is_absolute():
        return path.resolve()
    config_relative = (config_src.resolve().parent / path).resolve()
    if config_relative.exists():
        return config_relative
    repo_relative = (REPO_ROOT / path).resolve()
    if repo_relative.exists():
        return repo_relative
    return config_relative


def input_path_from_sim_config(config_src: Path | None, key: str) -> Path | None:
    raw = input_option_text(config_src, key)
    if not raw:
        return None
    return resolve_config_path(config_src, raw)


def input_paths_from_sim_config(config_src: Path | None, key: str) -> list[Path]:
    """Resolve one ``input`` option that may name several files."""
    raw = input_option_text(config_src, key)
    return [resolve_config_path(config_src, part) for part in split_input_file_list(raw)]


def set_input_value(parent: ET.Element, key: str, value: str) -> None:
    """Set one ``<input>`` option, dropping the two older shapes of it.

    The canonical form is an option child carrying ``value``. A stale attribute
    on ``<input>`` itself, or an element with text and no ``value``, would be a
    second answer to the same question, so both are removed rather than left
    beside the one being written.
    """
    for stale in parent.findall(key):
        parent.remove(stale)
    parent.attrib.pop(key, None)
    if value:
        ET.SubElement(parent, key, {"value": value})
