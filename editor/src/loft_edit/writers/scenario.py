"""``init-scenario`` and ``import-osm``: creating a scenario folder.

A scenario is ``scenario.json`` + ``network/`` + ``config/`` + ``export/``.
Every scenario ships the CNS infrastructure layer, empty or not: it is where
the user authors sites, and JOSM opens it alongside the network.

Creation is a MINIMAL-AUTHORING path. It stamps ONLY what is genuinely
required - ``way_type`` on ways and ``node_type`` on nodes - because an absent
optional attribute is a silent simulator default and the plugin's Schema
panel is where the full attribute list is discovered.
"""

from __future__ import annotations

import shutil
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from loft_edit.contract import NODE_TAG_DEFAULTS, WAY_TAG_DEFAULTS, default_tag_text
from loft_edit.infrastructure import (
    INFRASTRUCTURE_FILE_NAME,
    ensure_infrastructure_layer,
    infrastructure_path_for_network,
    is_site_node,
)
from loft_edit.osm import set_tag, tags_of, write_xml_tree
from loft_edit.paths import (
    DEFAULT_BACKGROUND_OSM_NAME,
    DEFAULT_SAMPLE_NETWORK,
    JOSM_PRESET,
    JOSM_STYLE,
    JOSM_VALIDATOR,
    SCHEMA_JSON,
    package_data_reference,
    repo_display_path,
    repo_relative,
)
from loft_edit.writers.additional import write_additional_config
from loft_edit.writers.demand import write_demand_config
from loft_edit.writers.package import write_manifest
from loft_edit.writers.sim_config import write_simulation_config

#: The default design-box frame for a synthetic scenario (Ann Arbor).
DEFAULT_BOUNDS = {"south": 42.2800, "west": -83.7400, "north": 42.2860, "east": -83.7320}


def default_sample_network() -> Path:
    """The raw network used when creating a sample scenario."""
    return DEFAULT_SAMPLE_NETWORK


def local_osm_root_attributes(generator: str) -> dict[str, str]:
    return {
        "version": "0.6",
        "generator": generator,
        "upload": "false",
    }


def create_template(output_path: Path, *, south: float, west: float, north: float, east: float) -> None:
    root = ET.Element("osm", local_osm_root_attributes("LOFT-Edit"))
    ET.SubElement(
        root,
        "bounds",
        {
            "minlat": f"{south:.7f}",
            "minlon": f"{west:.7f}",
            "maxlat": f"{north:.7f}",
            "maxlon": f"{east:.7f}",
            "origin": "LOFT-Edit",
        },
    )
    write_xml_tree(ET.ElementTree(root), output_path)


def stamp_default_tags(root: ET.Element, node_refs: set[str] | None = None) -> int:
    """Stamp the class discriminator onto nodes and ways.

    Creation-path helper. It writes ONLY what is genuinely required -
    ``way_type`` on ways and ``node_type`` on nodes. Authored values are never
    overwritten and CNS site nodes are never stamped. When *node_refs* is
    given, only nodes with those raw OSM ids (plus nodes that already carry a
    ``node_type``) are stamped. Returns the number of added tags.

    ``way_type`` is stamped as the plain ``corridor`` default and is NEVER
    derived from any other tag.
    """
    added = 0
    for way in root.findall("way"):
        tags = tags_of(way)
        for key, value in WAY_TAG_DEFAULTS.items():
            if str(tags.get(key, "") or "").strip():
                continue
            set_tag(way, key, default_tag_text(value), overwrite=False)
            added += 1
    for node in root.findall("node"):
        if is_site_node(node):
            continue
        tags = tags_of(node)
        if node_refs is not None and node.get("id", "") not in node_refs and not tags.get("node_type"):
            continue
        if not str(tags.get("node_type", "") or "").strip():
            set_tag(node, "node_type", NODE_TAG_DEFAULTS["node_type"], overwrite=False)
            added += 1
    return added


def default_manifest(name: str, *, map_mode: str = "unspecified", map_reference: dict | None = None) -> dict:
    manifest = {
        "name": name,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "map_mode": map_mode,
        "schema": package_data_reference(SCHEMA_JSON),
        "josm": {
            "preset": repo_relative(JOSM_PRESET),
            "style": repo_relative(JOSM_STYLE),
            "validator": repo_relative(JOSM_VALIDATOR),
        },
        "files": {
            "network": "network/airspace_network.osm",
            "background_osm": f"network/{DEFAULT_BACKGROUND_OSM_NAME}",
            "infrastructure": f"network/{INFRASTRUCTURE_FILE_NAME}",
            "demand": "config/demand_config.xml",
            "simulation_config": "config/simulation_config.xml",
            "additional_config": "config/additional.xml",
            "export_manifest": "export/package_manifest.json",
        },
    }
    if map_reference:
        manifest["map_reference"] = map_reference
        if map_reference.get("type") == "none":
            manifest["files"]["background_osm"] = ""
        elif map_reference.get("file"):
            manifest["files"]["background_osm"] = map_reference["file"]
    return manifest


def directory_has_content(path: Path) -> bool:
    if not path.exists():
        return False
    if not path.is_dir():
        return True
    try:
        return any(path.iterdir())
    except OSError:
        return True


# ---------------------------------------------------------------------------
# Background OSM input
# ---------------------------------------------------------------------------


def osm_bounds(root: ET.Element) -> tuple[float, float, float, float]:
    bounds = root.find("bounds")
    if bounds is not None:
        try:
            return (
                float(bounds.get("minlat", "")),
                float(bounds.get("minlon", "")),
                float(bounds.get("maxlat", "")),
                float(bounds.get("maxlon", "")),
            )
        except ValueError:
            pass

    lats: list[float] = []
    lons: list[float] = []
    for node in root.findall("node"):
        try:
            lats.append(float(node.get("lat", "")))
            lons.append(float(node.get("lon", "")))
        except ValueError:
            continue
    if not lats or not lons:
        raise ValueError("input OSM has no usable bounds or node coordinates")
    return min(lats), min(lons), max(lats), max(lons)


def resolve_osm_input(input_path: Path) -> tuple[Path, tuple[float, float, float, float]]:
    source = Path(input_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"input OSM file not found: {source}")
    if not source.is_file():
        raise ValueError(f"input OSM path is not a file: {source}")
    root = ET.parse(source).getroot()
    if root.tag.rsplit("}", 1)[-1] != "osm":
        raise ValueError(f"input file is not an OSM XML document: {source}")
    return source, osm_bounds(root)


def parse_bounds_text(raw: str) -> tuple[float, float, float, float]:
    parts = [part.strip() for part in raw.split(",")]
    if len(parts) != 4:
        raise ValueError("bounds must be four comma-separated values: south,west,north,east")
    south, west, north, east = (float(part) for part in parts)
    if south >= north or west >= east:
        raise ValueError("bounds must satisfy south < north and west < east")
    if not (-90 <= south <= 90 and -90 <= north <= 90 and -180 <= west <= 180 and -180 <= east <= 180):
        raise ValueError("bounds are outside valid latitude/longitude ranges")
    return south, west, north, east


def has_positive_osm_id(elem: ET.Element) -> bool:
    raw_id = elem.get("id", "")
    try:
        return int(raw_id) > 0
    except ValueError:
        return False


def normalize_josm_osm_versions_in_root(root: ET.Element) -> int:
    """Add the version attribute JOSM requires on positive-id OSM primitives."""
    changed = 0
    for elem in root:
        if elem.tag.rsplit("}", 1)[-1] not in {"node", "way", "relation"}:
            continue
        if has_positive_osm_id(elem) and not elem.get("version"):
            elem.set("version", "1")
            changed += 1
    return changed


def normalize_josm_osm_versions(path: Path) -> int:
    tree = ET.parse(path)
    root = tree.getroot()
    changed = normalize_josm_osm_versions_in_root(root)
    if changed:
        write_xml_tree(tree, path)
    return changed


def copy_osm_input(input_path: Path, output_path: Path) -> None:
    source = Path(input_path).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if source == output_path.resolve():
        normalize_josm_osm_versions(output_path)
        return
    tree = ET.parse(source)
    root = tree.getroot()
    if root.tag.rsplit("}", 1)[-1] != "osm":
        raise ValueError(f"input file is not an OSM XML document: {source}")
    normalize_josm_osm_versions_in_root(root)
    write_xml_tree(tree, output_path)


def crop_osm_input(input_path: Path, output_path: Path, bounds: tuple[float, float, float, float]) -> None:
    source = Path(input_path).expanduser().resolve()
    south, west, north, east = bounds
    tree = ET.parse(source)
    root = tree.getroot()
    if root.tag.rsplit("}", 1)[-1] != "osm":
        raise ValueError(f"input file is not an OSM XML document: {source}")

    kept_node_ids: set[str] = set()
    node_by_id: dict[str, ET.Element] = {}
    for node in root.findall("node"):
        node_id = node.get("id")
        if not node_id:
            continue
        node_by_id[node_id] = node
        try:
            lat = float(node.get("lat", ""))
            lon = float(node.get("lon", ""))
        except ValueError:
            continue
        if south <= lat <= north and west <= lon <= east:
            kept_node_ids.add(node_id)

    kept_ways: list[ET.Element] = []
    for way in root.findall("way"):
        kept_refs = [nd.get("ref") for nd in way.findall("nd") if nd.get("ref") in kept_node_ids]
        if len(kept_refs) < 2:
            continue
        clipped = ET.Element("way", way.attrib)
        for ref in kept_refs:
            ET.SubElement(clipped, "nd", {"ref": ref})
        for child in way:
            if child.tag.rsplit("}", 1)[-1] == "tag":
                clipped.append(child)
        kept_ways.append(clipped)

    output_root = ET.Element("osm", {
        "version": root.get("version", "0.6"),
        "generator": "LOFT-Edit bbox crop",
        "upload": "false",
    })
    ET.SubElement(output_root, "bounds", {
        "minlat": f"{south:.7f}",
        "minlon": f"{west:.7f}",
        "maxlat": f"{north:.7f}",
        "maxlon": f"{east:.7f}",
        "origin": "LOFT-Edit selected OSM background bounds",
    })
    for node_id in sorted(kept_node_ids, key=lambda value: int(value) if value.lstrip("-").isdigit() else value):
        node = node_by_id.get(node_id)
        if node is not None:
            if has_positive_osm_id(node) and not node.get("version"):
                node.set("version", "1")
            output_root.append(node)
    for way in kept_ways:
        if has_positive_osm_id(way) and not way.get("version"):
            way.set("version", "1")
        output_root.append(way)
    write_xml_tree(ET.ElementTree(output_root), output_path)


# ---------------------------------------------------------------------------
# init-scenario / import-osm
# ---------------------------------------------------------------------------


def init_scenario(
    directory: Path | str,
    *,
    with_sample: bool = False,
    input_osm: str = "",
    input_bounds: str = "",
    overwrite: bool = False,
    south: float = DEFAULT_BOUNDS["south"],
    west: float = DEFAULT_BOUNDS["west"],
    north: float = DEFAULT_BOUNDS["north"],
    east: float = DEFAULT_BOUNDS["east"],
    priority_od: str = "",
    priority_node_ids: str = "",
) -> int:
    """Create an editor-managed scenario folder. Returns a process exit code."""
    scenario_dir = Path(directory).resolve()
    if directory_has_content(scenario_dir) and not overwrite:
        print(
            "error: scenario directory already exists and is not empty. "
            "Choose a new directory name, or pass --overwrite if you intentionally want to rewrite the scenario files.",
            file=sys.stderr,
        )
        print(f"Directory: {scenario_dir}", file=sys.stderr)
        return 2

    source_osm = None
    selected_input_bounds = None
    if input_osm:
        try:
            source_osm, source_bounds = resolve_osm_input(Path(input_osm))
            selected_input_bounds = parse_bounds_text(input_bounds) if input_bounds else source_bounds
        except (OSError, ET.ParseError, ValueError) as exc:
            print(f"error: could not use input OSM file: {exc}", file=sys.stderr)
            return 2
    if with_sample and source_osm:
        print("error: --with-sample and --input-osm cannot be used together.", file=sys.stderr)
        return 2

    network_dir = scenario_dir / "network"
    config_dir = scenario_dir / "config"
    export_dir = scenario_dir / "export"
    for folder in (network_dir, config_dir, export_dir):
        folder.mkdir(parents=True, exist_ok=True)

    skeleton = network_dir / "airspace_network.osm"
    demand = config_dir / "demand_config.xml"
    additional = config_dir / "additional.xml"
    sim_config = config_dir / "simulation_config.xml"
    background_osm = network_dir / DEFAULT_BACKGROUND_OSM_NAME
    map_mode = "synthetic"
    map_reference: dict = {
        "type": "none",
        "coordinate_frame": "latlon_design_box",
        "bounds": {"south": south, "west": west, "north": north, "east": east},
        "note": "Blank design canvas; coordinates are a default workspace frame, not a real-map commitment.",
    }
    if with_sample:
        sample_source = default_sample_network().resolve()
        if sample_source != skeleton.resolve():
            shutil.copyfile(sample_source, skeleton)
        else:
            print(f"Using existing sample source in place: {repo_display_path(sample_source)}")
        sample_background = sample_source.parent / DEFAULT_BACKGROUND_OSM_NAME
        if sample_background.exists() and sample_background.resolve() != background_osm.resolve():
            shutil.copyfile(sample_background, background_osm)
        # The sample's CNS sites live on their own layer, so copying only the
        # network would silently hand the user a scenario with no
        # infrastructure at all.
        sample_infrastructure = infrastructure_path_for_network(sample_source)
        target_infrastructure = infrastructure_path_for_network(skeleton)
        if (
            sample_infrastructure.exists()
            and sample_infrastructure.resolve() != target_infrastructure.resolve()
        ):
            shutil.copyfile(sample_infrastructure, target_infrastructure)
        map_mode = "real_world"
        map_reference = {
            "type": "osm_background",
            "file": f"network/{DEFAULT_BACKGROUND_OSM_NAME}",
            "place": "Ann Arbor North Campus",
            "source": "examples/sample_demo",
        }
    elif source_osm:
        try:
            assert selected_input_bounds is not None
            south, west, north, east = selected_input_bounds
            create_template(skeleton, south=south, west=west, north=north, east=east)
            if input_bounds:
                crop_osm_input(source_osm, background_osm, selected_input_bounds)
            else:
                copy_osm_input(source_osm, background_osm)
            map_mode = "real_world"
            map_reference = {
                "type": "osm_background",
                "file": f"network/{DEFAULT_BACKGROUND_OSM_NAME}",
                "source_file": str(source_osm),
                "cropped_to_bounds": bool(input_bounds),
                "bounds": {"south": south, "west": west, "north": north, "east": east},
            }
        except OSError as exc:
            print(f"error: could not use input OSM file: {exc}", file=sys.stderr)
            return 2
    else:
        create_template(skeleton, south=south, west=west, north=north, east=east)

    infrastructure = ensure_infrastructure_layer(skeleton)
    write_demand_config(demand, [])
    write_additional_config(additional, smoothing_enabled=False, network_file=skeleton)
    write_simulation_config(
        sim_config,
        network_file=skeleton,
        demand_file=demand,
        background_osm_file=background_osm if background_osm.exists() else None,
        additional_file=additional,
        output_dir=export_dir / "sim_outputs",
        priority_od=priority_od,
        priority_node_ids=priority_node_ids,
    )
    write_manifest(
        scenario_dir / "scenario.json",
        default_manifest(scenario_dir.name, map_mode=map_mode, map_reference=map_reference),
    )
    print(f"Created scenario: {repo_display_path(scenario_dir)}")
    print(f"Network: {repo_display_path(skeleton)}")
    print(f"CNS infrastructure layer: {repo_display_path(infrastructure)}")
    if source_osm:
        print(f"Input OSM: {repo_display_path(source_osm)}")
        print(f"Background OSM: {repo_display_path(background_osm)}")
    print(f"Demand: {repo_display_path(demand)}")
    print(f"Simulation config: {repo_display_path(sim_config)}")
    print(f"Manifest: {repo_display_path(scenario_dir / 'scenario.json')}")
    return 0


def import_osm(input_path: Path, output_path: Path) -> Path:
    """Heuristically promote a plain OSM file to a LOFT airspace skeleton.

    The result is a JOSM-loadable .osm with ``way_type`` filled in on every
    way (the simulator's way gate is way_type / corridor_id presence) and
    ``node_type`` on every node a promoted way references - and nothing else.
    Existing semantic node/way types are preserved; CNS site nodes are left
    alone; non-functional tags are never auto-added.
    """
    source = Path(input_path).resolve()
    destination = Path(output_path).resolve()
    tree = ET.parse(source)
    root = tree.getroot()

    touched_node_refs: set[str] = set()
    for way in root.findall("way"):
        for nd in way.findall("nd"):
            ref = nd.get("ref")
            if ref:
                touched_node_refs.add(ref)

    stamp_default_tags(root, node_refs=touched_node_refs)
    write_xml_tree(tree, destination)
    print(f"Imported airspace skeleton: {repo_display_path(destination)}")
    return destination
