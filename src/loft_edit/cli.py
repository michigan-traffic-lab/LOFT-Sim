"""The LOFT-Edit command line: ``loft-edit <subcommand>`` / ``python -m loft_edit``.

The JOSM plugin runs ``[loft.edit.python, "-m", "loft_edit", <subcommand>,
args...]`` with the repository root as its working directory. The subcommand
names and every flag the plugin uses are a CONTRACT with the Java side and do
not change:

    validate <network> [--lines] [--html-report PATH] ...
    write-demand --output --network [--od=...] [--route=...]
    write-additional --output --network --smoothing-*
    export-smoothing-preview --network --additional --output
    write-sim-config --output --network --demand --additional --output-dir ...
    export-package --network --demand --sim-config --output-dir
    init-scenario DIRECTORY [...]

The stdout protocol lines ``LOFTMSG\\t...`` and ``AIRSPACE_VALIDATION_REPORT\\t<path>``
come from :mod:`loft_edit.validation.report` and stay byte-identical.
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from loft_edit.contract import (
    DEFAULT_RESOLUTION,
    DEFAULT_TENSION,
    ROUTE_RELATION_TYPE,
    split_input_file_list,
)
from loft_edit.paths import (
    DEFAULT_SAMPLE_NETWORK,
    JOSM_ICONS_DIR,
    JOSM_PRESET,
    JOSM_STYLE,
    JOSM_VALIDATOR,
    REPO_ROOT,
    SCHEMA_JSON,
    VALIDATION_THRESHOLDS_JSON,
    repo_display_path,
)
from loft_edit.writers import (
    OUTPUT_SECTION_DEFAULTS,
    export_package,
    import_osm,
    init_scenario,
    write_additional_config,
    write_simulation_config,
)
from loft_edit.writers.demand import write_demand_from_entries
from loft_edit.writers.scenario import DEFAULT_BOUNDS


def load_schema(path: Path = SCHEMA_JSON) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def command_paths(_: argparse.Namespace) -> int:
    print("JOSM resources:")
    print(f"  Preset:    {repo_display_path(JOSM_PRESET)}")
    print(f"  Style:     {repo_display_path(JOSM_STYLE)}")
    print(f"  Validator: {repo_display_path(JOSM_VALIDATOR)}")
    print(f"  Icons:     {repo_display_path(JOSM_ICONS_DIR)}")
    print("")
    print("Package data:")
    print(f"  Schema:     {repo_display_path(SCHEMA_JSON)}")
    print(f"  Thresholds: {repo_display_path(VALIDATION_THRESHOLDS_JSON)}")
    print("")
    print("Examples:")
    print(f"  Sample network: {repo_display_path(DEFAULT_SAMPLE_NETWORK)}")
    print(f"  Repository:     {REPO_ROOT}")
    return 0


def command_profiles(_: argparse.Namespace) -> int:
    schema = load_schema()
    print("Vehicle access values:")
    for profile in schema.get("vehicle_profiles", []):
        print(f"  - {profile}")
    return 0


def command_init_scenario(args: argparse.Namespace) -> int:
    return init_scenario(
        args.directory,
        with_sample=args.with_sample,
        input_osm=args.input_osm,
        input_bounds=args.input_bounds,
        overwrite=args.overwrite,
        south=args.south,
        west=args.west,
        north=args.north,
        east=args.east,
        priority_od=args.priority_od,
        priority_node_ids=args.priority_node_ids,
    )


def command_validate(args: argparse.Namespace) -> int:
    from loft_edit.validation import (  # noqa: PLC0415 - networkx and the loader
        resolve_scenario_root,
        run,
    )

    network = Path(args.network).resolve()
    additional = Path(args.additional_file).resolve() if args.additional_file else None
    demand = Path(args.demand_file).resolve() if getattr(args, "demand_file", "") else None
    thresholds = Path(args.thresholds).resolve() if getattr(args, "thresholds", "") else None
    scenario_wide = not getattr(args, "no_scenario", False)

    # A file the caller NAMED must exist. Without these guards a missing
    # network was a FileNotFoundError traceback, and a missing --demand-file
    # or --additional-file validated as if it had not been given at all and
    # exited 0 - a clean bill of health for a file nobody read. The one
    # exception is a network path inside a scenario in scenario-wide mode:
    # the scenario is what gets validated, and a scenario that has no
    # network yet is reported as such (LOFT-V-H44) rather than refused.
    if not network.is_file():
        inside_scenario = (
            scenario_wide
            and additional is None
            and demand is None
            and resolve_scenario_root(network) is not None
        )
        if not inside_scenario:
            print(f"error: network file not found: {network}", file=sys.stderr)
            return 2
    for label, named in (
        ("additional", additional),
        ("demand", demand),
        ("thresholds", thresholds),
    ):
        if named is not None and not named.is_file():
            print(f"error: {label} file not found: {named}", file=sys.stderr)
            return 2
    return run(
        network,
        additional,
        demand_file=demand,
        json_output=args.json,
        lines=getattr(args, "lines", False),
        html_report=Path(args.html_report).resolve() if getattr(args, "html_report", "") else None,
        thresholds=thresholds,
        scenario_wide=scenario_wide,
    )


def command_demand(args: argparse.Namespace) -> int:
    output = Path(args.output).resolve()
    try:
        od_pairs, route_entries = write_demand_from_entries(
            output,
            Path(args.network).resolve() if args.network else None,
            list(args.od),
            list(args.route),
        )
    except (FileNotFoundError, ET.ParseError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote demand config: {repo_display_path(output)}")
    print(f"OD pairs: {len(od_pairs)}")
    for entry in od_pairs:
        print(
            "  "
            f"{entry['origin']} -> {entry['destination']}: {entry['rate_per_hour']:g}/h"
        )
    print(f"Route streams: {len(route_entries)}")
    for entry in route_entries:
        endpoints = ""
        if entry.get("origin") or entry.get("destination"):
            endpoints = (
                f" [{entry.get('origin', '?')} -> "
                f"{entry.get('destination', '?')}]"
            )
        print(
            "  "
            f"{entry['route']}: {entry['rate_per_hour']:g}/h{endpoints}"
        )
    return 0


def _parse_outputs_arg(values: list[str]) -> set[str] | None:
    if not values:
        return None
    parsed: set[str] = set()
    for raw in values:
        for token in raw.split(","):
            token = token.strip()
            if token:
                parsed.add(token)
    unknown = parsed - set(OUTPUT_SECTION_DEFAULTS.keys())
    if unknown:
        raise SystemExit(f"error: unknown output sections {sorted(unknown)}")
    return parsed


def _parse_additional_arg(values: list[str] | str) -> list[Path]:
    """The ``--additional`` files, in the ORDER the user named them.

    ``input.additional_file`` takes a list, so this does too: repeat the flag
    or give one comma-separated value. Order is meaningful - the simulator
    merges the documents left to right and reports a key two of them both
    define by naming both files - so the list is never sorted or deduplicated
    behind the user's back.
    """
    raw_values = [values] if isinstance(values, str) else list(values or [])
    files: list[Path] = []
    for raw in raw_values:
        for token in split_input_file_list(raw):
            files.append(Path(token).resolve())
    if not files:
        raise SystemExit("error: --additional needs at least one file")
    return files


def command_sim_config(args: argparse.Namespace) -> int:
    from loft_edit.infrastructure import derive_support_summary  # noqa: PLC0415

    outputs = _parse_outputs_arg(args.outputs)
    additional_files = _parse_additional_arg(args.additional)
    write_simulation_config(
        Path(args.output).resolve(),
        network_file=Path(args.network).resolve(),
        demand_file=Path(args.demand).resolve(),
        background_osm_file=Path(args.background_osm).resolve() if args.background_osm else None,
        additional_file=additional_files,
        output_dir=Path(args.output_dir).resolve(),
        priority_od=args.priority_od,
        priority_node_ids=args.priority_node_ids,
        mode=args.mode,
        planning_horizon_s=args.planning_horizon_s,
        total_duration_s=args.total_duration_s,
        step_s=args.step_s,
        random_seed=args.random_seed,
        regular_vehicle_type=args.regular_vehicle_type,
        priority_vehicle_type=args.priority_vehicle_type,
        separation_time_s=args.separation_time_s,
        node_separation_time_s=args.node_separation_time_s,
        departure_search_step_s=args.departure_search_step_s,
        max_departure_delay_s=args.max_departure_delay_s,
        max_flights=args.max_flights,
        fourd_rolling=not args.fourd_batch,
        fourd_replan_interval_s=args.fourd_replan_interval_s,
        fourd_announce_lead_s=args.fourd_announce_lead_s,
        fourd_commit_horizon_s=args.fourd_commit_horizon_s,
        fourd_optimize_iterations=args.fourd_optimize_iterations,
        fourd_optimize_patience=args.fourd_optimize_patience,
        capacity_scope=args.capacity_scope,
        default_capacity_per_hour=args.default_capacity_per_hour,
        burst_window_s=args.burst_window_s,
        max_ground_delay_s=args.max_ground_delay_s,
        reject_after_max_delay=not args.keep_holding_after_max_delay,
        dcb_capacity_per_hour=args.dcb_capacity_per_hour,
        dcb_capacity_window_s=args.dcb_capacity_window_s,
        dcb_horizon_s=args.dcb_horizon_s,
        dcb_release_step_s=args.dcb_release_step_s,
        dcb_metering_interval_s=args.dcb_metering_interval_s,
        dcb_default_speed_mps=args.dcb_default_speed_mps,
        dcb_opt_smoothing_weight=args.dcb_opt_smoothing_weight,
        dcb_opt_spread_target=args.dcb_opt_spread_target,
        dcb_opt_spread_tolerance=args.dcb_opt_spread_tolerance,
        outputs=outputs,
        safety_threshold_m=args.safety_threshold_m,
        fcd_interval_s=args.fcd_interval_s,
        summary_interval_s=args.summary_interval_s,
        corridor_interval_s=args.corridor_interval_s,
    )
    print(f"Wrote simulation config: {Path(args.output).resolve()}")
    # The support summary reads ONE additional document; the first one named is
    # the scenario's own, and any later file layers onto it.
    support = derive_support_summary(
        Path(args.network).resolve(),
        additional_files[0] if additional_files else None,
    )
    if support:
        facilities = support.get("facilities", {})
        print(
            "Infrastructure support: "
            f"comm={facilities.get('comm', 0)}, "
            f"nav={facilities.get('nav', 0)}, "
            f"surv={facilities.get('surv', 0)}"
        )
        covered = support.get("corridor_support", {})
        if covered:
            print(f"Corridors with derived CNS support: {len(covered)}")
    return 0


def command_write_additional(args: argparse.Namespace) -> int:
    from loft_edit.geometry import canonical_smoothing_method  # noqa: PLC0415
    from loft_edit.infrastructure import (  # noqa: PLC0415
        infrastructure_path_for_network,
        read_infrastructure_layer,
    )

    network = Path(args.network).resolve() if getattr(args, "network", "") else None
    write_additional_config(
        Path(args.output).resolve(),
        smoothing_enabled=bool(args.smoothing_enabled),
        smoothing_method=args.smoothing_method,
        resolution=args.smoothing_resolution,
        chaikin_iterations=args.smoothing_chaikin_iterations,
        tension=args.smoothing_tension,
        parameterization=args.smoothing_parameterization,
        smooth_z=args.smoothing_smooth_z,
        clamp_smoothed_altitude=not args.smoothing_no_clamp_altitude,
        preserve_vertiport_interfaces=not args.smoothing_include_vertiport_interfaces,
        blend_endpoint_tangents=not args.smoothing_no_blend_endpoint_tangents,
        way_types=args.smoothing_way_types,
        network_file=network,
    )
    print(f"Wrote additional config: {Path(args.output).resolve()}")
    if network is not None:
        layer = infrastructure_path_for_network(network)
        print(
            f"CNS infrastructure layer: {len(read_infrastructure_layer(layer))} "
            f"site(s) in {layer}"
        )
    print(f"Network smoothing: {'enabled' if args.smoothing_enabled else 'disabled'}")
    print(f"Method: {canonical_smoothing_method(args.smoothing_method)}")
    print(f"Resolution: {args.smoothing_resolution:g} m (output point spacing)")
    print(f"Chaikin iterations: {args.smoothing_chaikin_iterations}")
    print(
        f"Tension: {args.smoothing_tension:g} "
        "(higher = tighter corners, closer to the raw polyline)"
    )
    print(f"Parameterization: {args.smoothing_parameterization}")
    print(f"Way types: {args.smoothing_way_types}")
    return 0


def command_export_smoothing_preview(args: argparse.Namespace) -> int:
    from loft_edit.geometry import write_air_route_osm  # noqa: PLC0415

    additional = Path(args.additional).resolve() if args.additional else None
    export = write_air_route_osm(
        Path(args.output).resolve(),
        Path(args.network).resolve(),
        additional,
        prefer_routes=bool(args.prefer_routes),
        generator="LOFT-Edit smoothing preview",
    )
    print(f"Wrote smoothing preview: {Path(args.output).resolve()}")
    print(f"Geometry mode: {export.geometry_mode}")
    print(f"Entity mode: {export.entity_mode}")
    print(f"Entities: {export.entity_count}")
    print(f"Preview nodes: {export.node_count}")
    return 0


def command_package(args: argparse.Namespace) -> int:
    export_package(
        Path(args.network),
        Path(args.output_dir),
        demand=Path(args.demand) if args.demand else None,
        sim_config=Path(args.sim_config) if args.sim_config else None,
    )
    return 0


def command_import_osm(args: argparse.Namespace) -> int:
    import_osm(Path(args.input), Path(args.output))
    return 0


def command_self_test(_: argparse.Namespace) -> int:
    """Cheap local checks: resources parse, the package compiles, the sample validates.

    This does NOT build the plugin jar; the launcher does that, with the Java
    toolchain it has to find anyway.
    """
    from loft_edit.validation import run  # noqa: PLC0415

    print("Checking XML/SVG resources...")
    # The JOSM resources and the package data, plus the shipped example
    # configurations and the test fixtures when this is a checkout.
    resource_files: list[Path] = []
    for root in (REPO_ROOT / "josm", SCHEMA_JSON.parent.parent):
        resource_files += sorted(root.rglob("*.xml")) + sorted(root.rglob("*.svg"))
    resource_files += sorted((REPO_ROOT / "examples").glob("*/config/*.xml"))
    resource_files += sorted((REPO_ROOT / "tests" / "fixtures").glob("*.osm"))
    for path in resource_files:
        try:
            ET.parse(path)
        except ET.ParseError as exc:
            print(f"error: {path} does not parse: {exc}", file=sys.stderr)
            return 1
    print("  ok")

    print("Checking the Python package compiles...")
    # Compiled IN MEMORY. compileall would write .pyc files into the package
    # directory, and on a read-only install it reports that OSError as a
    # compile failure; a check needs no write permission and writes nothing.
    package_dir = Path(__file__).resolve().parent
    for source in sorted(package_dir.rglob("*.py")):
        try:
            compile(source.read_text(encoding="utf-8"), str(source), "exec")
        except (SyntaxError, ValueError, UnicodeDecodeError) as exc:
            print(
                f"error: the loft_edit package does not compile: {source}: {exc}",
                file=sys.stderr,
            )
            return 1
    print("  ok")

    print("Validating the sample network...")
    good_rc = run(DEFAULT_SAMPLE_NETWORK.resolve(), None, json_output=False)
    if good_rc != 0:
        print("error: the sample scenario should pass validation", file=sys.stderr)
        return 1

    broken = REPO_ROOT / "tests" / "fixtures" / "broken_airspace_network.osm"
    if broken.is_file():
        print("Validating the broken fixture...")
        broken_rc = run(broken.resolve(), None, json_output=True)
        if broken_rc == 0:
            print("error: the broken fixture should fail validation", file=sys.stderr)
            return 1
    print("Self-test passed.")
    return 0


def command_doctor(args: argparse.Namespace) -> int:
    from loft_edit.doctor import run_doctor  # noqa: PLC0415

    return run_doctor(quiet=args.quiet)


# ---------------------------------------------------------------------------
# argparse wiring
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="loft-edit",
        description="LOFT-Edit command-line tools.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    paths = sub.add_parser("paths", help="Print JOSM resource and package data paths.")
    paths.set_defaults(func=command_paths)

    profiles = sub.add_parser("profiles", help="Print known vehicle profile values.")
    profiles.set_defaults(func=command_profiles)

    doctor = sub.add_parser(
        "doctor",
        help="Diagnose the editor/simulator binding and the generated artifacts.",
    )
    doctor.add_argument("--quiet", action="store_true",
                        help="print nothing when the setup is usable")
    doctor.set_defaults(func=command_doctor)

    scenario = sub.add_parser("init-scenario", help="Create an editor-managed scenario folder.")
    scenario.add_argument("directory")
    scenario.add_argument("--with-sample", action="store_true",
                          help="Use the examples/sample_demo network instead of a blank template.")
    scenario.add_argument("--input-osm", default="",
                          help="Use an existing .osm file as a separate background layer and copy its bounds into the blank raw network.")
    scenario.add_argument("--input-bounds", default="",
                          help="Optional south,west,north,east bounds for --input-osm. The background OSM is clipped to this box.")
    scenario.add_argument("--overwrite", action="store_true",
                          help="Allow init-scenario to rewrite files in an existing non-empty scenario directory.")
    scenario.add_argument("--south", type=float, default=DEFAULT_BOUNDS["south"])
    scenario.add_argument("--west", type=float, default=DEFAULT_BOUNDS["west"])
    scenario.add_argument("--north", type=float, default=DEFAULT_BOUNDS["north"])
    scenario.add_argument("--east", type=float, default=DEFAULT_BOUNDS["east"])
    scenario.add_argument("--priority-od", default="",
                          help="Priority OD node ids as ORIGIN,DESTINATION for operation_strategy.xml.")
    scenario.add_argument("--priority-node-ids", default="",
                          help="Comma-separated priority node ids for operation_strategy.xml.")
    scenario.set_defaults(func=command_init_scenario)

    validate = sub.add_parser("validate", help="Run tag-level and graph-level validation.")
    validate.add_argument("network")
    validate.add_argument("--additional-file", default="")
    validate.add_argument("--demand-file", default="",
                          help="Optional demand_config.xml used for strict route-demand capacity checks.")
    validate.add_argument("--json", action="store_true")
    validate.add_argument("--lines", action="store_true",
                          help="Append LOFTMSG result lines for the JOSM panel to parse.")
    validate.add_argument("--thresholds", default="",
                          help="Optional validation threshold JSON. Defaults to the packaged validation_thresholds.json.")
    validate.add_argument("--html-report", default="",
                          help="Write a standalone HTML validation report to this path.")
    validate.add_argument("--no-scenario", action="store_true",
                          help="Validate ONLY the given .osm (plus any file named with "
                               "--additional-file / --demand-file), even when it sits "
                               "inside a scenario. The default is scenario-wide, because "
                               "that is what the simulator loads.")
    validate.set_defaults(func=command_validate)

    additional = sub.add_parser("write-additional", help="Write a LOFT additional_config.xml file.")
    additional.add_argument("--output", required=True)
    additional.add_argument(
        "--network",
        default="",
        help="Scenario network .osm. Any stray CNS site node found on it is "
             "relocated to the sibling network/infrastructure.osm layer.",
    )
    smoothing_state = additional.add_mutually_exclusive_group()
    smoothing_state.add_argument("--smoothing-enabled", dest="smoothing_enabled", action="store_true")
    smoothing_state.add_argument("--smoothing-disabled", dest="smoothing_enabled", action="store_false")
    additional.set_defaults(smoothing_enabled=False)
    additional.add_argument(
        "--smoothing-method",
        default="catmull_rom",
        # Canonical simulator methods plus editor-accepted aliases; aliases
        # are normalized to the canonical spelling before writing.
        choices=(
            "catmull_rom",
            "bspline",
            "nurbs",
            "chaikin",
            "hermite",
            "corner_cutting",
            "weighted_bspline",
            "weighted_b_spline",
            "weighted-b-spline",
            "b_spline",
            "b-spline",
        ),
    )
    additional.add_argument(
        "--smoothing-resolution",
        type=float,
        default=DEFAULT_RESOLUTION,
        help="The ONE resolution knob: target spacing in metres of the "
             "smoothed output polyline. Replaces the removed num_points and "
             "samples_per_segment, which the simulator now rejects.",
    )
    additional.add_argument("--smoothing-chaikin-iterations", type=int, default=2)
    additional.add_argument(
        "--smoothing-tension",
        type=float,
        default=DEFAULT_TENSION,
        help="Hermite tangent scale (1 - tension). COUNTER-INTUITIVE: a "
             "HIGHER tension TIGHTENS corners and hugs the raw polyline; 0 is "
             "the loosest, smoothest curve.",
    )
    additional.add_argument(
        "--smoothing-parameterization",
        default="centripetal",
        choices=("centripetal", "uniform"),
    )
    additional.add_argument("--smoothing-smooth-z", action="store_true")
    additional.add_argument("--smoothing-no-clamp-altitude", action="store_true")
    additional.add_argument(
        "--smoothing-include-vertiport-interfaces",
        action="store_true",
        help="Also smooth way_type=vertiport_terminal ways. Default preserves "
             "the drawn takeoff/landing interfaces.",
    )
    additional.add_argument("--smoothing-no-blend-endpoint-tangents", action="store_true")
    additional.add_argument(
        "--smoothing-way-types",
        default="all",
        help="Comma-separated structural way_type filter (corridor, "
             "vertiport_terminal), or 'all'. Replaces the rejected "
             "corridor_types filter.",
    )
    additional.set_defaults(func=command_write_additional)

    smoothing_preview = sub.add_parser(
        "export-smoothing-preview",
        help="Export editor-local raw/smoothed geometry as a visual OSM route layer.",
    )
    smoothing_preview.add_argument("--network", required=True)
    smoothing_preview.add_argument("--additional", default="")
    smoothing_preview.add_argument("--output", required=True)
    smoothing_preview.add_argument(
        "--prefer-routes",
        action="store_true",
        help="Export route relations when available instead of individual corridor curves.",
    )
    smoothing_preview.set_defaults(func=command_export_smoothing_preview)

    demand = sub.add_parser("write-demand", help="Write a LOFT demand_config.xml file.")
    demand.add_argument("--output", required=True)
    demand.add_argument("--network", default="",
                        help="Optional OSM network used to resolve vertiport node_id demand endpoints.")
    demand.add_argument("--od", action="append", default=[],
                        help="OD entry as ORIGIN_NODE_ID->DESTINATION_NODE_ID:RATE_PER_HOUR"
                             "[|vehicle_type=hybrid][|arrival_model=poisson|period=60|count=10]"
                             "[|routing_mode=route_distribution|route_distribution=route1:0.7,route2:0.3]. "
                             "Only documented demand option keys are accepted. Repeatable.")
    demand.add_argument("--route", action="append", default=[],
                        help="Route entry as ROUTE_ID:RATE_PER_HOUR"
                             "[|vehicle_type=hybrid][|arrival_model=uniform|arrival_rate_per_hour=60]. "
                             "Only documented demand option keys are accepted. The route must exist as a "
                             f"type={ROUTE_RELATION_TYPE} relation over consecutive corridor ways in the network "
                             "file. Repeatable.")
    demand.set_defaults(func=command_demand)

    sim_config = sub.add_parser("write-sim-config", help="Write a LOFT simulation_config.xml.")
    sim_config.add_argument("--output", required=True)
    sim_config.add_argument("--network", required=True)
    sim_config.add_argument("--demand", required=True)
    sim_config.add_argument(
        "--background-osm",
        default="",
        help="Optional OSM context/background file for buildings, roads, trees, and downstream map data.",
    )
    sim_config.add_argument(
        "--additional",
        required=True,
        action="append",
        help="Additional config file. Repeat, or give a comma-separated list, "
             "to load several: they are merged in the order named, and a key "
             "two of them both define is reported as a collision rather than "
             "silently won by the last file.",
    )
    sim_config.add_argument("--output-dir", required=True)
    sim_config.add_argument("--priority-od", default="", help=argparse.SUPPRESS)
    sim_config.add_argument("--priority-node-ids", default="", help=argparse.SUPPRESS)
    sim_config.add_argument("--mode", default="poisson",
                            choices=(
                                # Canonical Operation Strategy v2 model names.
                                "4d_volume",
                                "4d_volume_opt",
                                "capacity_limited_departure",
                                "element_centric_dcb",
                                "element_centric_dcb_opt",
                                # No strategic layer: the arrival process lives
                                # in demand_config.xml, so there is nothing for
                                # the strategic model to be. This is what the
                                # editor's `Strategic layer = None` writes.
                                "none",
                                # Historical spellings, mapped onto the models above
                                # (poisson/external map to no strategic model).
                                "poisson",
                                "preflight_4d",
                                "strategic_4d",
                                "capacity_metered_departure",
                                "capacity_meter_departure",
                                "external_policy",
                                "external_aci",
                            ))
    sim_config.add_argument("--planning-horizon", dest="planning_horizon_s", type=float, default=3600.0)
    sim_config.add_argument("--separation-time", dest="separation_time_s", type=float, default=45.0)
    sim_config.add_argument("--node-separation-time", dest="node_separation_time_s", type=float, default=10.0)
    sim_config.add_argument("--departure-search-step", dest="departure_search_step_s", type=float, default=1.0)
    sim_config.add_argument("--max-departure-delay", dest="max_departure_delay_s", type=float, default=900.0)
    sim_config.add_argument("--max-flights", default="")
    sim_config.add_argument("--fourd-batch", action="store_true",
                            help="Disable rolling 4D optimization and build a batch schedule.")
    sim_config.add_argument("--fourd-replan-interval", dest="fourd_replan_interval_s", type=float, default=60.0)
    sim_config.add_argument("--fourd-announce-lead", dest="fourd_announce_lead_s", type=float, default=300.0)
    sim_config.add_argument("--fourd-commit-horizon", dest="fourd_commit_horizon_s", type=float, default=0.0)
    sim_config.add_argument("--fourd-optimize-iterations", type=int, default=240)
    sim_config.add_argument("--fourd-optimize-patience", type=int, default=60)
    sim_config.add_argument("--capacity-scope", default="route_bottleneck",
                            choices=("origin", "route", "route_bottleneck", "resource_path"))
    sim_config.add_argument("--default-capacity-per-hour", type=float, default=60.0)
    sim_config.add_argument("--burst-window", dest="burst_window_s", type=float, default=60.0)
    sim_config.add_argument("--metering-interval", dest="burst_window_s", type=float,
                            help=argparse.SUPPRESS)
    sim_config.add_argument("--max-ground-delay", dest="max_ground_delay_s", type=float, default=600.0)
    sim_config.add_argument("--keep-holding-after-max-delay", action="store_true")
    sim_config.add_argument("--dcb-capacity-per-hour", default="auto")
    sim_config.add_argument("--dcb-capacity-window", dest="dcb_capacity_window_s", type=float, default=300.0)
    sim_config.add_argument("--dcb-horizon", dest="dcb_horizon_s", type=float, default=900.0)
    sim_config.add_argument("--dcb-release-step", dest="dcb_release_step_s", type=float, default=1.0)
    sim_config.add_argument("--dcb-metering-interval", dest="dcb_metering_interval_s", type=float, default=5.0)
    sim_config.add_argument("--dcb-default-speed", dest="dcb_default_speed_mps", type=float, default=10.0)
    sim_config.add_argument("--dcb-opt-smoothing-weight", type=float, default=0.0)
    sim_config.add_argument("--dcb-opt-spread-target", type=float, default=0.0)
    sim_config.add_argument("--dcb-opt-spread-tolerance", type=float, default=240.0)
    sim_config.add_argument("--total-duration", dest="total_duration_s", type=float, default=3600.0)
    sim_config.add_argument("--step", dest="step_s", type=float, default=None)
    sim_config.add_argument("--random-seed", type=int, default=2002)
    sim_config.add_argument("--regular-vehicle-type", default="hybrid",
                            help=argparse.SUPPRESS,
                            choices=("quadrotor", "fixed_wing", "hybrid"))
    sim_config.add_argument("--priority-vehicle-type", default="hybrid",
                            help=argparse.SUPPRESS,
                            choices=("quadrotor", "fixed_wing", "hybrid"))
    sim_config.add_argument("--outputs", action="append", default=[],
                            help="Comma-separated subset of "
                                 + ",".join(sorted(OUTPUT_SECTION_DEFAULTS.keys())))
    sim_config.add_argument("--safety-threshold", dest="safety_threshold_m", type=float, default=10.0)
    sim_config.add_argument("--summary-interval", dest="summary_interval_s", type=float, default=60.0)
    sim_config.add_argument("--fcd-interval", dest="fcd_interval_s", type=float, default=1.0)
    sim_config.add_argument("--corridor-interval", dest="corridor_interval_s", type=float, default=60.0)
    sim_config.set_defaults(func=command_sim_config)

    package = sub.add_parser("export-package", help="Create a scenario package folder.")
    package.add_argument("--network", required=True)
    package.add_argument("--output-dir", required=True)
    package.add_argument("--demand", default="")
    package.add_argument("--sim-config", default="")
    package.set_defaults(func=command_package)

    importer = sub.add_parser("import-osm", help="Heuristically tag a plain .osm as a LOFT airspace skeleton.")
    importer.add_argument("--input", required=True)
    importer.add_argument("--output", required=True)
    importer.set_defaults(func=command_import_osm)

    self_test = sub.add_parser("self-test", help="Run cheap local checks for the editor kit.")
    self_test.set_defaults(func=command_self_test)

    return parser


def _use_utf8_stdio() -> None:
    """Write stdout/stderr as UTF-8, whatever the platform's default is.

    The JOSM plugin starts this process with neither PYTHONIOENCODING nor
    PYTHONUTF8 and decodes its output as UTF-8. A piped stream on Windows
    defaults to the ANSI code page (cp1252), so a project path with a
    character outside it (a CJK user or folder name) crashed every command on
    its first print with UnicodeEncodeError - for validate an exit code 1 that
    the plugin reads as "errors found" with zero findings - and a non-ASCII
    cp1252 letter (an accented e, say) reached the plugin mis-decoded, so the
    report link pointed at a file that does not exist.
    """
    for stream, errors in ((sys.stdout, "replace"), (sys.stderr, "backslashreplace")):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        encoding = str(getattr(stream, "encoding", "") or "").lower().replace("-", "")
        if encoding == "utf8":
            continue
        try:
            reconfigure(encoding="utf-8", errors=errors)
        except (OSError, ValueError):  # pragma: no cover - a stream that refuses
            pass


def main(argv: list[str] | None = None) -> int:
    _use_utf8_stdio()
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
