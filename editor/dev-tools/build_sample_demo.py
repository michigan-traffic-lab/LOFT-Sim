#!/usr/bin/env python3
"""Regenerate the maintained ``examples/sample_demo`` scenario.

This script owns the sample's CONTENT (which corridors, which routes, which
demand flows, which CNS sites, which contingency landing sites) and nothing
else. The configuration documents are written by the same functions the
editor itself calls:

- ``loft_edit.writers.write_demand_config``     ``config/demand_config.xml``
- ``loft_edit.writers.write_additional_config`` ``config/additional.xml``
- ``loft_edit.writers.write_simulation_config`` ``config/simulation_config.xml``
  and ``config/operation_strategy.xml``

The two OSM layers are different. ``network/airspace_network.osm`` and
``network/infrastructure.osm`` are documents JOSM saved - JOSM is the editor,
and the sample is what a user authored in it - so they carry JOSM's own
serialisation (single-quoted attributes, ``action='modify'``, tags in key
order). The builder refreshes their TAGS and re-serialises them in exactly that
format (:func:`write_josm_osm`), so the committed bytes are what a JOSM save
produces and regenerating is a byte no-op. Geometry (node positions, way node
lists) is never touched; the site tags go through the editor's own
:func:`loft_edit.infrastructure.normalize_site_tags`, which is the contract the
CNS layer follows everywhere.

The committed sample is the truth. The simulator's
``example/scenarios/sample_demo`` (in the repository root above this folder)
is its import, and the simulator's golden tests fingerprint the run it produces, so
this file reproduces the committed content byte for byte.
``tests/test_sample_demo_story.py`` asserts exactly that.

Run from the ``editor/`` folder::

    python dev-tools/build_sample_demo.py           rewrite the sample in place
    python dev-tools/build_sample_demo.py --check   build a temporary copy and
                                                    exit 1 if the committed
                                                    sample differs; writes
                                                    nothing in the repository
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from loft_edit.contract import (  # noqa: E402
    INFRASTRUCTURE_SITE_NODE_TYPES,
    LEGACY_ROUTE_RELATION_TYPE,
    ROUTE_RELATION_TYPE,
)
from loft_edit.infrastructure import (  # noqa: E402
    GENERATOR as INFRASTRUCTURE_GENERATOR,
    infrastructure_path_for_network,
    normalize_site_tags,
)
from loft_edit.osm import bounds_of, tags_of  # noqa: E402
from loft_edit.paths import (  # noqa: E402
    JOSM_PRESET,
    JOSM_STYLE,
    JOSM_VALIDATOR,
    SAMPLE_SCENARIO,
    SCHEMA_JSON,
    package_data_reference,
    repo_relative,
)
from loft_edit.writers import (  # noqa: E402
    write_additional_config,
    write_demand_config,
    write_simulation_config,
)

SAMPLE = SAMPLE_SCENARIO


class Paths:
    """Where one build writes, derived from the scenario root.

    The root is an argument with the real sample as its default, so the
    freshness and determinism checks can run against a copy in ``tmp_path``
    (``tests/conftest.py`` fails a session that rewrites the tracked sample).

    Every path a written document contains is relative to the document, so the
    same root produces the same bytes wherever the root happens to be. That is
    what lets a temp-copy regeneration be compared byte-for-byte with the
    committed files. The one thing that leaks in is the folder NAME:
    ``operation_strategy.xml`` names its ``strategy_id`` after it, so a copy
    must be called ``sample_demo`` too.
    """

    def __init__(self, sample: Path | str = SAMPLE) -> None:
        self.sample = Path(sample)
        self.network = self.sample / "network" / "airspace_network.osm"
        self.config = self.sample / "config"
        self.export_outputs = self.sample / "export" / "sim_outputs"


ROUTES = (
    {
        "route_id": "route_medical_um_to_ncrc",
        "corridors": ("corridor_016", "corridor_014", "corridor_012"),
    },
    {
        "route_id": "route_medical_ncrc_to_um",
        "corridors": ("corridor_013", "corridor_011", "corridor_017"),
    },
    {
        "route_id": "route_ncrc_east_to_west",
        "corridors": ("corridor_015", "corridor_001", "corridor_002", "corridor_004"),
    },
    {
        "route_id": "route_ncrc_west_to_east",
        "corridors": ("corridor_005", "corridor_006", "corridor_007", "corridor_018"),
    },
    {
        "route_id": "route_ncrc_central_to_west",
        "corridors": ("corridor_010", "corridor_008", "corridor_002", "corridor_004"),
    },
    {
        "route_id": "route_ncrc_west_to_central",
        "corridors": ("corridor_005", "corridor_006", "corridor_003", "corridor_009"),
    },
)

#: The optional attributes this demo DELIBERATELY authors, and nothing else.
#:
#: Under the current contract an object carries only its required attributes
#: plus whatever the author actually chose; everything absent is supplied
#: silently by the simulator at load time. The demo therefore has to DECLARE
#: its content instead of re-reading it from its own previous output.
#:
#: An entry here is written verbatim even when it equals the simulator default,
#: because it is an authored choice. ``c0`` and ``c1`` - the two short ways a
#: user drew north of NCRC East - author nothing optional and are absent here.
AUTHORED_WAY_ATTRIBUTES = {
    "corridor_001": {"nominal_speed": "14", "vehicle_access": "hybrid,quadrotor"},
    "corridor_002": {"nominal_speed": "14"},
    "corridor_003": {"nominal_speed": "9"},
    "corridor_004": {"nominal_speed": "9"},
    "corridor_005": {"nominal_speed": "9"},
    "corridor_006": {"nominal_speed": "14", "vehicle_access": "hybrid,quadrotor"},
    "corridor_007": {"nominal_speed": "14", "vehicle_access": "hybrid,quadrotor"},
    "corridor_008": {"nominal_speed": "9"},
    "corridor_009": {"nominal_speed": "9"},
    "corridor_010": {"nominal_speed": "9"},
    "corridor_011": {"vehicle_access": "hybrid"},
    "corridor_012": {"nominal_speed": "9"},
    "corridor_013": {"nominal_speed": "9"},
    "corridor_014": {"vehicle_access": "hybrid"},
    "corridor_015": {"nominal_speed": "9"},
    "corridor_016": {"nominal_speed": "9"},
    "corridor_017": {"nominal_speed": "9"},
    "corridor_018": {"nominal_speed": "9"},
}

#: Every vertiport in this scenario is a three-pad site. Waypoints,
#: intersections and diverging points author nothing beyond the required set.
AUTHORED_VERTIPORT_ATTRIBUTES = {"pad_count": "3"}

#: A contingency landing site is an AIRSPACE node (``node_type=cont_site``),
#: not a CNS site: it stays on the network layer and carries the two attributes
#: the schema marks required for its class, exactly as authored. The four in
#: this sample all accept every vehicle type at ten landings an hour.
CONT_SITE_REQUIRED_ATTRIBUTES = ("vehicle_access", "max_landing_rate_per_hour")

#: One SUMO-style flow per demand stream, in the order the document carries
#: them. A route flow declares its path with ``route`` alone - the route
#: already carries its endpoints - so no origin/destination appears here.
#: ``route`` REFERENCES the route relation, whose own identity tag is still
#: ``route_id``. ``flow_id`` is functional and unique, and it leads the row.
FLOWS = (
    {
        "flow_id": "medical_return",
        "route": "route_medical_ncrc_to_um",
        "rate_per_hour": 12.0,
        "options": {
            "arrival_model": "poisson",
            "begin": "0",
            "vehicle_type": "hybrid",
            "priority_class": "medical",
            "priority_rank": "10",
        },
    },
    {
        "flow_id": "medical_outbound",
        "route": "route_medical_um_to_ncrc",
        "rate_per_hour": 24.0,
        "options": {
            "arrival_model": "poisson",
            "begin": "0",
            "vehicle_type": "hybrid",
            "priority_class": "medical",
            "priority_rank": "10",
        },
    },
    {
        # Evenly spaced arrivals: the model is `uniform`, and its spacing here
        # comes from a rate. There is no arrival model named `period` -
        # `period` is a parameter key, and no word does double duty.
        "flow_id": "scheduled_lab_cargo",
        "route": "route_ncrc_central_to_west",
        "rate_per_hour": 8.0,
        "options": {
            "arrival_model": "uniform",
            "begin": "0",
            "vehicle_type": "fixed_wing",
            "priority_class": "regular",
            "priority_rank": "0",
        },
    },
    {
        "flow_id": "research_east_to_west",
        "route": "route_ncrc_east_to_west",
        "rate_per_hour": 18.0,
        "options": {
            "arrival_model": "poisson",
            "begin": "0",
            "vehicle_type": "hybrid",
            "priority_class": "regular",
            "priority_rank": "0",
        },
    },
    {
        "flow_id": "campus_quadrotor_shuttle",
        "route": "route_ncrc_west_to_central",
        "rate_per_hour": 30.0,
        "options": {
            "arrival_model": "poisson",
            "begin": "0",
            "vehicle_type": "quadrotor",
            "priority_class": "regular",
            "priority_rank": "0",
        },
    },
    {
        "flow_id": "research_west_to_east",
        "route": "route_ncrc_west_to_east",
        "rate_per_hour": 18.0,
        "options": {
            "arrival_model": "poisson",
            "begin": "0",
            "vehicle_type": "hybrid",
            "priority_class": "regular",
            "priority_rank": "0",
        },
    },
)

#: CNS sites of the sample, with the vendor-level device parameters this
#: scenario actually authors. They live on ``network/infrastructure.osm``, and
#: like every other object the layer carries exactly this and nothing else: a
#: parameter that is not listed here is not written, and the simulator applies
#: its own value at load time. The coordinates are spelled as JOSM saved them.
SITES = (
    {
        "raw_id": "-29001",
        "lat": "42.29415",
        "lon": "-83.7139",
        "tags": {
            "node_id": "site_comm_ncrc",
            "node_type": "comm_site",
            "comm_model": "ppp_2d_sinr",
            "comm_protocol": "cellular_c2_simplified",
            "coverage_radius": "1300",
            "transmit_power": "33",
            "path_loss_exponent": "2.8",
            "channel_group": "medical_c2",
            "channel_load": "0.35",
        },
    },
    {
        "raw_id": "-29002",
        "lat": "42.2989",
        "lon": "-83.7128",
        "tags": {
            "node_id": "site_nav_rtk_ncrc",
            "node_type": "nav_site",
            "nav_model": "rtk_single_base",
            "coverage_radius": "1500",
            "rtk_baseline_midpoint": "1800",
            "rtk_baseline_transition": "500",
            "rtk_correction_quality": "0.98",
            "rtk_correction_link_quality": "0.97",
        },
    },
    {
        "raw_id": "-29003",
        "lat": "42.2896",
        "lon": "-83.7208",
        "tags": {
            "node_id": "site_surv_medical",
            "node_type": "surv_site",
            "surv_model": "remote_id_network_receiver",
            "coverage_radius": "1300",
            "remote_id_d50": "1400",
            "remote_id_transition": "300",
            "backend_success_rate": "0.96",
            "remote_id_base_latency": "1.0",
            "remote_id_latency_std": "0.6",
        },
    },
)

#: The ``<bounds origin>`` JOSM preserved on each layer when it saved them.
NETWORK_BOUNDS_ORIGIN = "LOFT-Sim GeoJSON template"
#: The CNS layer's origin is the one the editor's own infrastructure writer
#: stamps, so the sample says what a layer saved by LOFT-Edit says.
INFRASTRUCTURE_BOUNDS_ORIGIN = INFRASTRUCTURE_GENERATOR

#: ONE worked vehicle-type row, the case a scenario actually reaches for.
#:
#: It names an EXISTING built-in and lists only what changes, so it is one line
#: rather than thirty: every unnamed performance and dynamics field is inherited
#: from the built-in hybrid profile. hybrid is the type chosen because it is the
#: one this demo mostly flies -- four of its six flows reference it, including
#: both medical routes -- so the override is live rather than decorative.
#:
#: The edit is a coherent scenario change, not two arbitrary numbers: a hybrid
#: carrying a heavier cold-chain medical box needs more power to hold a hover
#: (hover_power 3000 W, built-in 2600 W) and more power per unit of climb rate
#: (climb_power_coeff 440, built-in 380). Both feed the simulator's energy
#: model, so the override is observable in a run: more energy over the same
#: missions, flown along the same trajectories.
#:
#: The heavier box is expressed through power, not through ``mass`` or
#: ``payload``: in the simulator neither changes motion nor energy yet (mass
#: cancels in the force balance), so overriding them would change nothing
#: in a run (LOFT-Sim's
#: doc/configuration/demand-config.md, "Fields with no effect on motion or
#: energy yet").
DEMO_VEHICLE_TYPES = [
    {"vehicle_type": "hybrid", "hover_power": "3000", "climb_power_coeff": "440"},
]


# ---------------------------------------------------------------------------
# JOSM's OSM serialisation
# ---------------------------------------------------------------------------


def _attr(key: str, value: str) -> str:
    return f"{key}='{escape(str(value), {chr(39): '&apos;', chr(34): '&quot;'})}'"


def _attrs(items) -> str:
    return " ".join(_attr(key, value) for key, value in items)


def _primitive_attribs(elem: ET.Element, *coordinate_keys: str) -> list[tuple[str, str]]:
    """``id``, ``action`` and (for nodes) ``lat``/``lon``, in JOSM's order.

    ``action='modify'`` is what JOSM writes on every primitive of a layer that
    has never been uploaded, and every primitive here is one.
    """
    attribs = [("id", str(elem.get("id") or "")), ("action", str(elem.get("action") or "modify"))]
    for key in coordinate_keys:
        attribs.append((key, str(elem.get(key) or "")))
    return attribs


def write_josm_osm(root: ET.Element, path: Path) -> None:
    """Serialise an OSM document exactly as JOSM's OsmWriter does.

    Single-quoted attributes, two-space indentation, ``<tag k v />`` rows in
    KEY order, ``<nd>`` and ``<member>`` rows in document order, and a trailing
    newline. Only the shapes the sample uses are handled (nodes with tags,
    ways, relations with way members) - this is a serialiser for the
    maintained example, not a general OSM writer.
    """
    lines = [
        "<?xml version='1.0' encoding='UTF-8'?>",
        f"<osm {_attrs([('version', '0.6'), ('upload', 'false'), ('generator', 'JOSM')])}>",
    ]
    bounds = root.find("bounds")
    if bounds is not None:
        lines.append(f"  <bounds {_attrs(bounds.attrib.items())} />")

    def tag_lines(elem: ET.Element) -> list[str]:
        tags = tags_of(elem)
        return [f"    <tag {_attrs([('k', key), ('v', tags[key])])} />" for key in sorted(tags)]

    for node in root.findall("node"):
        lines.append(f"  <node {_attrs(_primitive_attribs(node, 'lat', 'lon'))}>")
        lines.extend(tag_lines(node))
        lines.append("  </node>")
    for way in root.findall("way"):
        lines.append(f"  <way {_attrs(_primitive_attribs(way))}>")
        lines.extend(f"    <nd {_attr('ref', str(nd.get('ref')))} />" for nd in way.findall("nd"))
        lines.extend(tag_lines(way))
        lines.append("  </way>")
    for relation in root.findall("relation"):
        lines.append(f"  <relation {_attrs(_primitive_attribs(relation))}>")
        for member in relation.findall("member"):
            lines.append(
                "    <member "
                + _attrs([
                    ("type", str(member.get("type"))),
                    ("ref", str(member.get("ref"))),
                    ("role", str(member.get("role") or "")),
                ])
                + " />"
            )
        lines.extend(tag_lines(relation))
        lines.append("  </relation>")
    lines.append("</osm>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def replace_tags(element: ET.Element, values: dict[str, str]) -> None:
    for tag in list(element.findall("tag")):
        element.remove(tag)
    for key in sorted(values):
        if str(values[key]).strip():
            ET.SubElement(element, "tag", {"k": key, "v": str(values[key])})


# ---------------------------------------------------------------------------
# The five refresh steps
# ---------------------------------------------------------------------------


def refresh_network(paths: Paths) -> None:
    """Rebuild the network's tag sets and route relations in place.

    Geometry (node positions, way node lists) is never touched.

    Each element gets its required attributes plus the optional ones this demo
    declares in AUTHORED_WAY_ATTRIBUTES / AUTHORED_VERTIPORT_ATTRIBUTES. Every
    other optional attribute is left out and the simulator supplies it
    silently, which is the whole point of the current contract: the file shows
    what someone chose, not what the defaults happen to be.
    """
    tree = ET.parse(paths.network)
    root = tree.getroot()
    bounds = root.find("bounds")
    if bounds is not None:
        bounds.set("origin", NETWORK_BOUNDS_ORIGIN)

    for node in list(root.findall("node")):
        current = tags_of(node)
        node_type = current.get("node_type", "waypoint")
        if node_type in INFRASTRUCTURE_SITE_NODE_TYPES:
            # The airspace network carries ZERO infrastructure content; CNS
            # sites live on network/infrastructure.osm.
            root.remove(node)
            continue
        cleaned = {
            "node_id": current.get("node_id", ""),
            "node_type": node_type,
            "altitude": current.get("altitude", "0"),
        }
        if node_type == "vertiport":
            cleaned.update(AUTHORED_VERTIPORT_ATTRIBUTES)
        elif node_type == "cont_site":
            # A landing site, not a CNS site: it keeps the attributes its class
            # requires, as authored.
            for key in CONT_SITE_REQUIRED_ATTRIBUTES:
                cleaned[key] = current.get(key, "")
        replace_tags(node, cleaned)

    corridor_to_osm: dict[str, str] = {}
    for way in root.findall("way"):
        current = tags_of(way)
        corridor_id = current["corridor_id"]
        corridor_to_osm[corridor_id] = way.get("id", "")
        # way_type is authored explicitly: nothing derives it any more.
        way_type = current.get("way_type") or "corridor"
        cleaned = {
            "corridor_id": corridor_id,
            "way_type": way_type,
        }
        cleaned.update(AUTHORED_WAY_ATTRIBUTES.get(corridor_id, {}))
        # The retired way tags (priority_corridor, corridor_type, direction)
        # are neither carried forward nor re-authored: corridors are uniform,
        # and replace_tags drops anything not in the cleaned set.
        replace_tags(way, cleaned)

    # Both spellings are swept: rebuilding over a workspace authored before
    # the gate was renamed must not leave the old relations behind, and the
    # simulator REJECTS the legacy value rather than ignoring it.
    for relation in list(root.findall("relation")):
        if tags_of(relation).get("type") in {
            ROUTE_RELATION_TYPE,
            LEGACY_ROUTE_RELATION_TYPE,
        }:
            root.remove(relation)

    for offset, route in enumerate(ROUTES, start=1):
        relation = ET.SubElement(
            root,
            "relation",
            {"id": str(-30000 - offset), "action": "modify"},
        )
        for corridor_id in route["corridors"]:
            ET.SubElement(
                relation,
                "member",
                {"type": "way", "ref": corridor_to_osm[corridor_id], "role": ""},
            )
        replace_tags(
            relation,
            {"route_id": route["route_id"], "type": ROUTE_RELATION_TYPE},
        )

    write_josm_osm(root, paths.network)


def refresh_infrastructure(paths: Paths) -> Path:
    """Write network/infrastructure.osm: the CNS sites, as JOSM saved them.

    The tag mapping goes through the editor's own :func:`normalize_site_tags`
    - the same canonicalisation every CNS write performs - and the layer
    declares the NETWORK's extent, not its own (JOSM reads ``<bounds>`` as the
    downloaded area, and a smaller box hatches the corridors out as missing
    data). ``SITES`` is deep-copied on the way in so one build can never
    mutate the declaration the next build reads.
    """
    layer = infrastructure_path_for_network(paths.network)
    root = ET.Element("osm")
    box = bounds_of(paths.network) or {}
    ET.SubElement(root, "bounds", {**box, "origin": INFRASTRUCTURE_BOUNDS_ORIGIN})
    for site in SITES:
        node = ET.SubElement(
            root,
            "node",
            {"id": site["raw_id"], "action": "modify", "lat": site["lat"], "lon": site["lon"]},
        )
        replace_tags(node, normalize_site_tags(dict(site["tags"])))
    write_josm_osm(root, layer)
    return layer


def refresh_demand(paths: Paths) -> None:
    write_demand_config(
        paths.config / "demand_config.xml",
        [],
        route_entries=[dict(flow) for flow in FLOWS],
        vehicle_types=[dict(row) for row in DEMO_VEHICLE_TYPES],
    )


def refresh_additional(paths: Paths) -> None:
    write_additional_config(
        paths.config / "additional.xml",
        smoothing_enabled=True,
        # Weighted NURBS: the one method that honours smoothing_weight and
        # smoothing_anchor, which is what the sample demonstrates.
        smoothing_method="nurbs",
        # ONE resolution knob: 70 m of output point spacing.
        resolution=70.0,
        chaikin_iterations=2,
        # 0.0 is the cusp-free default; higher values TIGHTEN corners toward
        # the raw polyline.
        tension=0.0,
        parameterization="centripetal",
        smooth_z=True,
        clamp_smoothed_altitude=True,
        # The terminal legs are smoothed too, so the whole flown path is one
        # curve from pad to pad.
        preserve_vertiport_interfaces=False,
        blend_endpoint_tangents=False,
        way_types="all",
        corridor_overrides=[],
        network_file=paths.network,
    )


def refresh_simulation_config(paths: Paths) -> None:
    write_simulation_config(
        paths.config / "simulation_config.xml",
        network_file=paths.network,
        demand_file=paths.config / "demand_config.xml",
        additional_file=paths.config / "additional.xml",
        background_osm_file=paths.network.parent / "ann_arbor_north_campus.osm",
        output_dir=paths.export_outputs,
        total_duration_s=3600.0,
        random_seed=2002,
    )


def refresh_metadata(paths: Paths) -> None:
    scenario_path = paths.sample / "scenario.json"
    scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
    scenario["name"] = "sample_demo"
    scenario["title"] = "Michigan Medicine to NCRC Medical and Research Network"
    scenario["description"] = (
        "A compact multi-route example with merging, diverging, all built-in UAV "
        "profiles, four contingency landing sites, and a CNS infrastructure "
        "layer (comm / nav / surv sites)."
    )
    scenario["default_example"] = True
    scenario["map_mode"] = "real_world"
    scenario["map_reference"] = {
        "type": "osm_file",
        "file": "network/ann_arbor_north_campus.osm",
        "place_name": "Ann Arbor, Michigan",
    }
    # Repository-relative, never absolute and never a path from a previous
    # checkout layout: the schema is package data and the JOSM resources live
    # under josm/.
    scenario["schema"] = package_data_reference(SCHEMA_JSON)
    scenario["josm"] = {
        "preset": repo_relative(JOSM_PRESET),
        "style": repo_relative(JOSM_STYLE),
        "validator": repo_relative(JOSM_VALIDATOR),
    }
    scenario["files"]["background_osm"] = "network/ann_arbor_north_campus.osm"
    scenario["files"]["infrastructure"] = "network/infrastructure.osm"
    scenario["files"]["operation_strategy"] = "config/operation_strategy.xml"
    scenario["files"].pop("vehicle_profile_metadata", None)
    scenario_path.write_text(
        json.dumps(scenario, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def build(sample: Path | str = SAMPLE) -> Path:
    """Regenerate the scenario under *sample*; return its CNS layer.

    IDEMPOTENT AND BYTE-DETERMINISTIC by contract: the same inputs must produce
    the same bytes, including the same OSM ids, on every run and on any number of
    runs in one process. ``tests/test_sample_demo_story.py`` asserts exactly
    that by building a temp copy twice and comparing hashes, and by comparing the
    first build against the committed files.
    """
    paths = Paths(sample)
    refresh_network(paths)
    layer = refresh_infrastructure(paths)
    refresh_demand(paths)
    refresh_additional(paths)
    refresh_simulation_config(paths)
    refresh_metadata(paths)
    return layer


def _tree_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def drift(sample: Path | str = SAMPLE) -> list[str]:
    """The sample files a fresh build would change, built in a temporary copy.

    Nothing under *sample* is written.
    """
    sample = Path(sample)
    with tempfile.TemporaryDirectory(prefix="loft_sample_demo_") as scratch:
        copy = Path(scratch) / sample.name
        shutil.copytree(sample, copy)
        before = _tree_hashes(copy)
        build(copy)
        after = _tree_hashes(copy)
    return sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="build a temporary copy and exit 1 if the committed sample differs; "
             "writes nothing in the repository",
    )
    args = parser.parse_args(argv)
    if args.check:
        changed = drift()
        if changed:
            print("error: the committed sample differs from a fresh build:")
            for name in changed:
                print(f"  {name}")
            print("Regenerate with: python dev-tools/build_sample_demo.py")
            return 1
        print("The committed sample is what the builder emits.")
        return 0
    layer = build()
    print(f"Refreshed {SAMPLE}")
    print(f"CNS infrastructure layer: {layer}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
