"""``export-package``: one complete, simulation-ready scenario folder.

Export is also a contract boundary: any stray CNS site node is relocated onto
the infrastructure layer before the delivered network is produced, so direct
Export stays equivalent to Write Simulation Config then Export.

The delivered network copy keeps EVERY authored tag, including ones whose
value equals a simulator default: the user set them, and OSM tags carry no
"explicitly set" bit to distinguish a deliberate 17 from an inherited one.
Delivery never re-adds an attribute the author left unset.
"""

from __future__ import annotations

import json
import shutil
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from loft_edit.contract import INPUT_FILE_LIST_SEPARATOR, OUTPUT_PATH_KEY
from loft_edit.infrastructure import (
    INFRASTRUCTURE_FILE_NAME,
    read_infrastructure_layer,
    strip_sites_from_network,
    sync_infrastructure_layer,
)
from loft_edit.osm import write_xml_tree
from loft_edit.paths import SCHEMA_JSON, package_data_reference, repo_display_path
from loft_edit.writers.sim_config import (
    additional_file_text,
    config_relative_text,
    default_background_osm_for_network,
    input_path_from_sim_config,
    input_paths_from_sim_config,
    output_file_name,
    set_input_value,
)


def write_manifest(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)


def copy_network_for_delivery(network_src: Path, network_dst: Path) -> None:
    """Copy a network file for delivery, preserving every authored tag.

    Only stray CNS site nodes are dropped, because infrastructure lives on its
    own layer.
    """
    tree = ET.parse(Path(network_src).resolve())
    strip_sites_from_network(tree.getroot())
    write_xml_tree(tree, network_dst)


def write_empty_background_osm(network_file: Path, output_path: Path) -> None:
    """Write a bounds-only OSM context file for a synthetic scenario."""
    network_root = ET.parse(network_file).getroot()
    bounds = network_root.find("bounds")
    if bounds is not None:
        bounds_attrs = {
            key: str(bounds.get(key) or "")
            for key in ("minlat", "minlon", "maxlat", "maxlon")
        }
        if any(not value for value in bounds_attrs.values()):
            raise ValueError(f"network has incomplete bounds: {network_file}")
    else:
        coordinates: list[tuple[float, float]] = []
        for node in network_root.findall("node"):
            try:
                coordinates.append((
                    float(node.get("lat", "")),
                    float(node.get("lon", "")),
                ))
            except (TypeError, ValueError):
                continue
        if not coordinates:
            raise ValueError(
                f"cannot create empty background OSM without bounds or nodes: {network_file}"
            )
        lats = [lat for lat, _ in coordinates]
        lons = [lon for _, lon in coordinates]
        bounds_attrs = {
            "minlat": f"{min(lats):.12g}",
            "minlon": f"{min(lons):.12g}",
            "maxlat": f"{max(lats):.12g}",
            "maxlon": f"{max(lons):.12g}",
        }

    root = ET.Element("osm", {
        "version": "0.6",
        "upload": "false",
        "generator": "LOFT-Edit",
    })
    ET.SubElement(root, "bounds", bounds_attrs)
    write_xml_tree(ET.ElementTree(root), output_path)


def copy_sim_config_for_package(
    config_src: Path,
    config_dst: Path,
    *,
    network_dst: Path,
    demand_dst: Path | None,
    background_dst: Path | None,
    additional_dst: Path | list[Path] | None,
    strategy_dst: Path | None = None,
    infrastructure_dst: Path | None = None,
    output_dir: Path | None = None,
) -> None:
    tree = ET.parse(config_src)
    root = tree.getroot()
    input_elem = root.find("input")
    if input_elem is None:
        input_elem = ET.SubElement(root, "input")
    set_input_value(input_elem, "network_file", config_relative_text(network_dst, config_dst))
    if demand_dst is not None:
        set_input_value(input_elem, "demand_file", config_relative_text(demand_dst, config_dst))
    set_input_value(
        input_elem,
        "background_osm_file",
        config_relative_text(background_dst, config_dst) if background_dst is not None else "",
    )
    # additional_file is a LIST option, so a package that layered several
    # documents keeps all of them, in the order they were merged.
    set_input_value(
        input_elem,
        "additional_file",
        additional_file_text(additional_dst, config_dst) if additional_dst else "",
    )
    set_input_value(
        input_elem,
        "infrastructure_file",
        config_relative_text(infrastructure_dst, config_dst)
        if infrastructure_dst is not None
        else "",
    )
    if strategy_dst is not None:
        set_input_value(
            input_elem,
            "operation_strategy_file",
            config_relative_text(strategy_dst, config_dst),
        )
    # input.infrastructure_support_file is retired; strict simulator config
    # validation rejects it, so drop a stale element instead of copying it.
    for stale in input_elem.findall("infrastructure_support_file"):
        input_elem.remove(stale)
    input_elem.attrib.pop("infrastructure_support_file", None)

    output_elem = root.find("output")
    if output_elem is not None:
        packaged_output_dir = output_dir if output_dir is not None else config_dst.parent / "sim_outputs"
        # The element NAME is the kind, so a row needs no `kind` attribute to
        # identify itself, and its path attribute is `file`. Only the directory
        # is repointed: whatever basename the scenario chose is what the package
        # keeps writing.
        for row in output_elem:
            kind = str(row.tag)
            filename = Path(str(row.get(OUTPUT_PATH_KEY) or "").strip()).name
            row.set(
                OUTPUT_PATH_KEY,
                config_relative_text(
                    packaged_output_dir / (filename or output_file_name(kind)), config_dst
                ),
            )

    write_xml_tree(tree, config_dst)


def export_package(
    network: Path,
    output_dir: Path,
    demand: Path | None = None,
    sim_config: Path | None = None,
) -> Path:
    """Create a scenario package folder under *output_dir*; return it."""
    package_dir = Path(output_dir).resolve()
    network_src = Path(network).resolve()
    demand_src = Path(demand).resolve() if demand else None
    config_src = Path(sim_config).resolve() if sim_config else None
    additional_srcs = input_paths_from_sim_config(config_src, "additional_file")
    background_src = (
        input_path_from_sim_config(config_src, "background_osm_file")
        or default_background_osm_for_network(network_src)
    )
    config_dir = package_dir / "config"
    network_dir = package_dir / "network"
    sim_output_dir = package_dir / "export" / "sim_outputs"
    config_dir.mkdir(parents=True, exist_ok=True)
    network_dir.mkdir(parents=True, exist_ok=True)
    sim_output_dir.mkdir(parents=True, exist_ok=True)

    infrastructure_src = input_path_from_sim_config(config_src, "infrastructure_file")
    if infrastructure_src is None or not infrastructure_src.exists():
        infrastructure_src = sync_infrastructure_layer(network_src)
    else:
        sync_infrastructure_layer(network_src)

    network_dst = network_dir / "airspace_network.osm"
    copy_network_for_delivery(network_src, network_dst)
    infrastructure_dst = None
    if infrastructure_src and read_infrastructure_layer(infrastructure_src):
        infrastructure_dst = network_dir / INFRASTRUCTURE_FILE_NAME
        if infrastructure_src.resolve() != infrastructure_dst.resolve():
            shutil.copyfile(infrastructure_src, infrastructure_dst)
    manifest = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "network": "network/airspace_network.osm",
        "background_osm": "",
        "demand": "",
        "simulation_config": "",
        "additional_config": "",
        "infrastructure": (
            f"network/{INFRASTRUCTURE_FILE_NAME}" if infrastructure_dst else ""
        ),
        "output_dir": "export/sim_outputs",
        "schema": package_data_reference(SCHEMA_JSON),
        "notes": "Simulation-ready package generated by LOFT-Edit.",
    }
    background_dst = None
    if background_src and background_src.exists():
        background_dst = network_dir / background_src.name
        if background_src.resolve() != background_dst.resolve():
            shutil.copyfile(background_src, background_dst)
        manifest["background_osm"] = "network/" + background_dst.name
    else:
        background_dst = network_dir / "empty_map.osm"
        write_empty_background_osm(network_src, background_dst)
        manifest["background_osm"] = "network/empty_map.osm"
    demand_dst = None
    if demand_src:
        demand_dst = config_dir / "demand_config.xml"
        shutil.copyfile(demand_src, demand_dst)
        manifest["demand"] = "config/demand_config.xml"
    # Every additional document the scenario named is packaged, in the order
    # it was merged: dropping all but the first would silently change what the
    # delivered run loads.
    additional_dsts: list[Path] = []
    for additional_src in additional_srcs:
        if not additional_src.exists():
            continue
        additional_dst = config_dir / additional_src.name
        if additional_src.resolve() != additional_dst.resolve():
            shutil.copyfile(additional_src, additional_dst)
        additional_dsts.append(additional_dst)
    if additional_dsts:
        manifest["additional_config"] = INPUT_FILE_LIST_SEPARATOR.join(
            "config/" + path.name for path in additional_dsts
        )
    strategy_src = input_path_from_sim_config(config_src, "operation_strategy_file")
    strategy_dst = None
    if strategy_src and strategy_src.exists():
        strategy_dst = config_dir / strategy_src.name
        if strategy_src.resolve() != strategy_dst.resolve():
            shutil.copyfile(strategy_src, strategy_dst)
        manifest["operation_strategy"] = "config/" + strategy_dst.name
    if config_src:
        config_dst = config_dir / "simulation_config.xml"
        copy_sim_config_for_package(
            config_src,
            config_dst,
            network_dst=network_dst,
            demand_dst=demand_dst,
            background_dst=background_dst,
            additional_dst=additional_dsts,
            strategy_dst=strategy_dst,
            infrastructure_dst=infrastructure_dst,
            output_dir=sim_output_dir,
        )
        manifest["simulation_config"] = "config/simulation_config.xml"
    write_manifest(package_dir / "package_manifest.json", manifest)
    print(f"Exported package: {repo_display_path(package_dir)}")
    return package_dir
