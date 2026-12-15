"""``config/additional.xml``: corridor smoothing and corridor overrides.

Every element is attribute-style; nesting only groups. CNS sites are NOT here
- they are geographic objects on ``network/infrastructure.osm`` - and vehicle
types are NOT here either - they are ``<vTypes>`` in the demand document,
beside the flows that reference them.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from loft_edit.contract import DEFAULT_RESOLUTION, DEFAULT_TENSION
from loft_edit.geometry import canonical_smoothing_method
from loft_edit.infrastructure import sync_infrastructure_layer
from loft_edit.osm import write_xml_tree
from loft_edit.writers.demand import read_xml_rows


def read_corridor_overrides(path: Path | None) -> list[dict[str, str]]:
    """Read the measured ``<corridor_overrides>`` rows, keyed by corridor_id."""
    return read_xml_rows(path, "corridor_overrides", "corridor", "corridor_id")


def write_additional_config(
    output_path: Path,
    *,
    smoothing_enabled: bool = False,
    smoothing_method: str = "catmull_rom",
    resolution: float = DEFAULT_RESOLUTION,
    chaikin_iterations: int = 2,
    tension: float = DEFAULT_TENSION,
    parameterization: str = "centripetal",
    smooth_z: bool = False,
    clamp_smoothed_altitude: bool = True,
    preserve_vertiport_interfaces: bool = True,
    blend_endpoint_tangents: bool = False,
    way_types: str = "all",
    corridor_overrides: list[dict[str, str]] | None = None,
    network_file: Path | None = None,
) -> None:
    """Write additional.xml: smoothing and corridor overrides.

    Existing ``<corridor_overrides>`` rows are preserved when the caller passes
    none, so rewriting the smoothing block from the JOSM dialog never discards
    user-authored overrides.

    When *network_file* is given, any stray CNS site node found on it is
    relocated to the sibling ``network/infrastructure.osm`` layer afterwards,
    so the network stays free of infrastructure content.
    """
    existing_overrides = corridor_overrides
    if existing_overrides is None:
        existing_overrides = read_corridor_overrides(output_path)

    root = ET.Element("additional_config")
    ET.SubElement(
        root,
        "network_smoothing",
        {
            "enabled": "true" if smoothing_enabled else "false",
            # Always the canonical upstream spelling so the simulator's
            # smoothing kernel accepts the exported config as-is.
            "method": canonical_smoothing_method(smoothing_method),
            # ONE resolution knob: target output spacing in metres. The
            # removed num_points / samples_per_segment keys are hard errors in
            # the simulator, so they are never written.
            "resolution": f"{max(1e-6, float(resolution)):g}",
            # HIGHER tension = tighter corners, closer to the raw polyline.
            "tension": f"{float(tension):g}",
            "parameterization": str(parameterization or "centripetal"),
            "chaikin_iterations": str(max(1, int(chaikin_iterations))),
            "smooth_z": str(bool(smooth_z)).lower(),
            "clamp_smoothed_altitude": str(bool(clamp_smoothed_altitude)).lower(),
            "preserve_vertiport_interfaces": str(bool(preserve_vertiport_interfaces)).lower(),
            "blend_endpoint_tangents": str(bool(blend_endpoint_tangents)).lower(),
            # Structural class filter; the retired corridor_types spelling is
            # rejected by the simulator with a migration message.
            "way_types": str(way_types or "all"),
        },
    )
    if existing_overrides:
        section = ET.SubElement(root, "corridor_overrides")
        for record in existing_overrides:
            attributes = {
                str(key): str(value)
                for key, value in record.items()
                if str(value).strip() != ""
            }
            if attributes.get("corridor_id"):
                ET.SubElement(section, "corridor", attributes)
    write_xml_tree(ET.ElementTree(root), Path(output_path))
    if network_file is not None:
        sync_infrastructure_layer(Path(network_file).resolve())
