from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from loft.config.loader import (
    OUTPUT_PATH_KEY,
    config_dir_for_path,
    load_simulation_config,
    resolve_output_cfg,
    resolve_path,
    validate_simulation_config,
)
from loft.integration.aci_api import ACIException
from loft.runtime.runner import (
    SimulationClosed,
    SimulationProgressReporter,
    resolve_time_window,
    start_simulation_session,
)
from loft.telemetry.webui import WebUIRuntime, add_webui_arguments


COMMANDS = {"run", "batch", "validate", "dump-effective-config", "ui"}

#: Environment variable that turns the one-line input errors back into full
#: tracebacks: set it to 1 when a "<prog>: error: ..." line may hide a defect
#: rather than report a rejected input (doc/simulation/cli.md, "Errors").
DEBUG_ENV = "LOFT_DEBUG"


def main(argv=None, *, prog: str | None = None, default_command: str | None = None) -> int:
    """Dispatch the LOFT-Sim command line interface."""
    argv = list(sys.argv[1:] if argv is None else argv)
    prog = prog or "loft-sim"
    try:
        return _dispatch(argv, prog=prog, default_command=default_command)
    except FileNotFoundError as exc:
        # A mistyped -c path (or a config that names a missing input file) is a
        # user error, not a crash: one line on stderr instead of a traceback.
        return _report_config_error(prog, exc)


def _report_config_error(prog: str, exc: Exception) -> int:
    """Print a rejected input as one ``prog: error: ...`` line; exit status 1.

    Must be called from the ``except`` block that caught ``exc``. Used for
    FileNotFoundError anywhere, and for the ValueError the loaders raise when
    they reject a configuration (a retired or unknown key, a bad value, a
    malformed <vType>). Building the session also runs code that is not a
    loader, so a ValueError from a defect there would look like a rejected
    input: the line therefore says how to get the traceback, and with
    ``LOFT_DEBUG=1`` the exception is re-raised with its full traceback instead.
    A ValueError raised once the simulation is stepping is never caught here
    and always keeps its traceback.
    """
    if os.environ.get(DEBUG_ENV, "").strip() == "1":
        raise exc
    # A missing file is fully described by its path; the hint is for the
    # ValueError rejections, where a traceback can tell a defect apart.
    hint = "" if isinstance(exc, FileNotFoundError) else f" (set {DEBUG_ENV}=1 for a traceback)"
    print(f"{prog}: error: {exc}{hint}", file=sys.stderr)
    return 1


def _dispatch(argv: list[str], *, prog: str, default_command: str | None) -> int:
    if default_command == "run":
        return _run_command(argv, prog=prog)

    if argv and argv[0] in COMMANDS:
        command = argv.pop(0)
        if command == "run":
            return _run_command(argv, prog=f"{prog} run")
        if command == "batch":
            return _batch_command(argv, prog=f"{prog} batch")
        if command == "validate":
            return _validate_command(argv, prog=f"{prog} validate")
        if command == "dump-effective-config":
            return _dump_effective_config_command(argv, prog=f"{prog} dump-effective-config")
        if command == "ui":
            return _ui_command(argv, prog=f"{prog} ui")

    if argv and argv[0] in {"-h", "--help"}:
        _build_root_parser(prog).parse_args(argv)
        return 0

    return _run_command(argv, prog=prog)


def _build_root_parser(prog: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="LOFT-Sim command line interface.",
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=sorted(COMMANDS),
        help=(
            "Command to run. Omit the command for backwards-compatible single-run "
            "execution, equivalent to 'run'."
        ),
    )
    return parser


def _build_run_parser(prog: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description="Run a LOFT-Sim scenario.")
    _add_config_argument(parser)
    _add_visualization_arguments(parser)
    _add_progress_arguments(parser)
    add_webui_arguments(parser)
    _add_legacy_batch_arguments(parser)
    parser.set_defaults(gui=None)
    return parser


def _build_batch_parser(prog: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Run independent LOFT-Sim replications in parallel.",
    )
    _add_config_argument(parser)
    _add_batch_arguments(parser)
    return parser


def _build_validate_parser(prog: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description="Validate a LOFT-Sim simulation config.")
    _add_config_argument(parser)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable validation results.",
    )
    return parser


def _build_dump_effective_parser(prog: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Print the effective simulation config after defaults are applied.",
    )
    _add_config_argument(parser)
    parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Optional output path. Defaults to stdout.",
    )
    return parser


def _add_config_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-c",
        "--config",
        # A bare `loft-sim run` executes the actively maintained flagship
        # scenario. scenarios/default/ remains the recommended-defaults
        # showcase that the tutorials and tests draw inputs from, but it is
        # the older exemplar; sample_demo is the one being maintained as THE
        # sample, so it is what a newcomer's first command should run.
        default="example/scenarios/sample_demo/config/simulation_config.xml",
        help="Path to the simulation configuration file.",
    )


def _add_visualization_arguments(parser: argparse.ArgumentParser) -> None:
    ui_group = parser.add_mutually_exclusive_group()
    ui_group.add_argument(
        "--visualization",
        "--interface",
        choices=("vispy", "web", "none"),
        default=None,
        help=(
            "Visualization backend to use. 'web' (default GUI) serves the "
            "browser UI, 'vispy' opens the legacy Qt/VisPy desktop viewer "
            "(requires 'pip install loft-sim[viz]'), and 'none' runs headless."
        ),
    )
    ui_group.add_argument(
        "--gui",
        dest="gui",
        action="store_true",
        help="Open the default GUI backend, the browser web viewer, regardless of the config file.",
    )
    ui_group.add_argument(
        "--nogui",
        dest="gui",
        action="store_false",
        help="Force headless mode without opening a UI.",
    )


def _add_progress_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--progress-interval-s",
        type=float,
        default=100.0,
        help="Headless progress print interval in simulation seconds. Default: 100.",
    )
    parser.add_argument(
        "--progress-interval-steps",
        type=int,
        default=1000,
        help="Headless progress print interval in simulation steps. Default: 1000.",
    )
    parser.add_argument(
        "--no-progress",
        action="store_true",
        help="Disable periodic headless progress output.",
    )


def _add_batch_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--batch-runs",
        type=int,
        default=1,
        help="Number of independent replications to run.",
    )
    parser.add_argument(
        "--batch-workers",
        type=int,
        default=None,
        help="Number of worker processes; defaults to min(runs, CPU count).",
    )
    parser.add_argument(
        "--batch-seed-base",
        type=int,
        default=None,
        help="First random seed; run i uses seed_base + i - 1.",
    )
    parser.add_argument(
        "--batch-output-dir",
        default=None,
        help="Directory for batch run configs, per-run outputs, and summary.json.",
    )
    parser.add_argument(
        "--batch-disable-xml-outputs",
        action="store_true",
        help="Disable XML output writers inside batch replications for timing-oriented studies.",
    )


def _add_legacy_batch_arguments(parser: argparse.ArgumentParser) -> None:
    batch_group = parser.add_argument_group("batch replication")
    batch_group.add_argument(
        "--batch",
        action="store_true",
        help="Run multiple independent headless replications in parallel.",
    )
    _add_batch_arguments(batch_group)


def _get_enabled_outputs(cfg: dict, *, base_dir: str | None = None) -> dict:
    enabled = {}
    for name, section in resolve_output_cfg(cfg.get("output", {}), base_dir=base_dir).items():
        if isinstance(section, dict) and section.get(OUTPUT_PATH_KEY):
            enabled[name] = section[OUTPUT_PATH_KEY]
    return enabled


def _resolve_visualization_backend(args, cfg: dict) -> str:
    if args.webui:
        return "web"
    if args.visualization is not None:
        return args.visualization
    if args.gui is True:
        return "web"
    if args.gui is False:
        return "none"
    return "web" if cfg["runtime"]["gui"] else "none"


def _run_command(argv: list[str], *, prog: str) -> int:
    parser = _build_run_parser(prog)
    args = parser.parse_args(argv)
    if args.batch:
        if args.webui or args.visualization in {"vispy", "web"} or args.gui is True:
            parser.error("--batch runs headless and cannot be combined with GUI or web visualization.")
        return _run_batch_from_args(args, prog=prog)

    if args.webui and args.gui is not None:
        parser.error("--webui cannot be combined with --gui or --nogui; use --visualization web instead.")
    if args.webui and args.visualization not in {None, "web"}:
        parser.error("--webui cannot be combined with --visualization other than 'web'.")

    try:
        cfg = load_simulation_config(args.config)
        config_base_dir = config_dir_for_path(args.config)
        _, begin_s, configured_end_s = resolve_time_window(cfg)
        enabled_outputs = _get_enabled_outputs(cfg, base_dir=config_base_dir)
    except ValueError as exc:
        return _report_config_error(prog, exc)
    visualization_backend = _resolve_visualization_backend(args, cfg)
    session_backend = "vispy" if visualization_backend == "vispy" else "none"
    progress_reporter = None
    if visualization_backend == "none":
        progress_reporter = SimulationProgressReporter(
            total_duration=configured_end_s,
            interval_s=0.0 if args.no_progress else args.progress_interval_s,
            interval_steps=0 if args.no_progress else args.progress_interval_steps,
            begin_time=begin_s,
        )

    session = None
    webui_runtime = None
    final_time = 0.0
    completed = False
    stopped_early = False
    run_started_at = time.time()

    try:
        try:
            session = start_simulation_session(
                config_file=args.config,
                visualization_backend=session_backend,
            )
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        except ValueError as exc:
            # Building the session loads the network, the additional files,
            # the operation strategy and the <vType> rows: a ValueError here
            # is almost always one of those inputs being rejected. It also
            # builds the simulation (the 4D or DCB preflight schedule among
            # it), so LOFT_DEBUG=1 brings the traceback back when it is not.
            return _report_config_error(prog, exc)
        final_time = session.time

        if visualization_backend == "web":
            from loft.telemetry.fetch import WebUIError, resolve_web_ui_dir

            background_osm_file = (
                cfg["input"].get("background_osm_file")
                or cfg["input"].get("map_file")
                or ""
            )
            background_osm_file = (
                resolve_path(background_osm_file, base_dir=config_base_dir)
                if background_osm_file
                else None
            )
            try:
                ui_dir = resolve_web_ui_dir()
            except WebUIError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            infrastructure_osm_file = cfg["input"].get("infrastructure_file", "")
            infrastructure_osm_file = (
                resolve_path(infrastructure_osm_file, base_dir=config_base_dir)
                if infrastructure_osm_file
                else None
            )
            webui_runtime = WebUIRuntime.from_args(
                args,
                ui_dir=ui_dir,
                network=session.sim.network,
                background_osm_file=background_osm_file,
                infrastructure_osm_file=infrastructure_osm_file,
            )
            webui_runtime.start()

        try:
            if webui_runtime is not None:
                webui_runtime.run_until_complete(
                    total_duration=session.total_duration,
                    get_time=lambda: session.time,
                    get_delta_t=lambda: session.time_step,
                    step=session.step,
                    get_sim=lambda: session.sim,
                )
                final_time = session.time
            else:
                if progress_reporter is not None:
                    progress_reporter.start(
                        current_time=session.time,
                        delta_t=session.time_step,
                    )
                while session.time < session.total_duration:
                    session.step()
                    final_time = session.time
                    if progress_reporter is not None:
                        progress_reporter.step(final_time)
            completed = final_time >= session.total_duration
        except (ACIException, SimulationClosed):
            stopped_early = True
            final_time = session.time if session is not None else 0.0
    finally:
        if webui_runtime is not None:
            webui_runtime.stop()
        if session is not None:
            session.close()

    if progress_reporter is not None:
        progress_reporter.finish(current_time=final_time, completed=completed and not stopped_early)
    else:
        status = "Simulation complete" if completed and not stopped_early else "Simulation stopped before completion"
        total_duration = float(
            session.total_duration if session is not None else configured_end_s
        )
        print(f"{status}: sim_time={final_time:.1f}/{total_duration:.1f}s", flush=True)

    written_outputs = _outputs_written_since(enabled_outputs, run_started_at)
    if written_outputs:
        print("Generated output files:")
        for name, path in written_outputs.items():
            print(f"  {name}: {path}")

    return 0


def _outputs_written_since(outputs: dict, started_at: float) -> dict:
    """The configured outputs this run actually wrote.

    An output can be enabled and still not be written, e.g. the pre-flight
    schedule of a run without a 4-D strategy. A file left over from an earlier
    run is older than ``started_at`` (one second of slack for coarse
    file-system timestamps) and is not listed either.
    """
    written = {}
    for name, path in outputs.items():
        try:
            if os.path.getmtime(path) >= started_at - 1.0:
                written[name] = path
        except OSError:
            continue
    return written


def _batch_command(argv: list[str], *, prog: str) -> int:
    parser = _build_batch_parser(prog)
    args = parser.parse_args(argv)
    return _run_batch_from_args(args, prog=prog)


def _run_batch_from_args(args, *, prog: str) -> int:
    from loft.runtime.batch import run_batch_simulations

    # The configuration is checked here, before any worker starts, so a rejected
    # file is one line rather than a traceback relayed out of the process pool.
    try:
        load_simulation_config(args.config)
    except ValueError as exc:
        return _report_config_error(prog, exc)
    summary = run_batch_simulations(
        config_path=args.config,
        runs=args.batch_runs,
        workers=args.batch_workers,
        seed_base=args.batch_seed_base,
        output_dir=args.batch_output_dir,
        disable_xml_outputs=args.batch_disable_xml_outputs,
    )
    print("Batch simulation complete.")
    print(f"  runs: {summary['run_count']}")
    print(f"  workers: {summary['workers']}")
    print(f"  output_dir: {summary['batch_output_dir']}")
    print(f"  batch_wall: {summary['batch_wall']:.3f}")
    print(f"  batch_effective_fast_time_factor: {summary.get('batch_effective_fast_time_factor', 0.0):.3f}x")
    print(f"  summary: {Path(summary['batch_output_dir']) / 'summary.json'}")
    return 0


def _ui_command(argv: list[str], *, prog: str) -> int:
    from loft.telemetry import fetch, web_ui_pin

    parser = argparse.ArgumentParser(
        prog=prog,
        description="Manage the browser UI assets: download the pinned build, or build ui/ from source.",
    )
    sub = parser.add_subparsers(dest="action")
    fetch_parser = sub.add_parser("fetch", help="Download the pinned web UI build.")
    fetch_parser.add_argument(
        "--version",
        default=None,
        help=f"UI version to fetch. Default: pinned {web_ui_pin.WEB_UI_VERSION}.",
    )
    fetch_parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download even if the version is already installed.",
    )
    sub.add_parser("status", help="Show the installed web UI location and version.")
    sub.add_parser("clear", help="Remove downloaded web UI assets.")
    build_parser = sub.add_parser(
        "build",
        help="Build the web UI from the ui/ folder of a source checkout (needs Node.js).",
        description=(
            "Run `npm ci` and `npm run build` in ui/ and report the build folder. "
            "Point LOFT_UI_DIR at it to run the simulator with it, or pass --install."
        ),
    )
    build_parser.add_argument(
        "--source",
        metavar="DIR",
        default=None,
        help="The ui/ folder to build. Default: ui/ of the checkout this loft package runs from.",
    )
    build_parser.add_argument(
        "--skip-npm-ci",
        dest="install_dependencies",
        action="store_false",
        help="Skip `npm ci` and build with the dependencies already in ui/node_modules.",
    )
    build_parser.add_argument(
        "--install",
        action="store_true",
        help=(
            "Also copy the build into the managed location, so `loft-sim run` serves it "
            f"in place of the pinned {web_ui_pin.WEB_UI_VERSION} until `loft-sim ui fetch` "
            "or a pin change replaces it."
        ),
    )
    args = parser.parse_args(argv)

    if args.action == "fetch":
        try:
            path = fetch.ensure_web_ui(version=args.version, force=args.force)
        except fetch.WebUIError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(f"Web UI ready at {path}")
        return 0

    if args.action == "status":
        path, version = fetch.current_install()
        print(f"pinned version: {web_ui_pin.WEB_UI_VERSION}")
        if path is not None and fetch._is_present(path):
            print(f"installed:      {fetch.describe_install(version)} at {path}")
        else:
            print("installed:      none (run `loft-sim ui fetch`)")
        return 0

    if args.action == "clear":
        removed = fetch.clear_web_ui()
        if removed:
            for directory in removed:
                print(f"removed {directory}")
        else:
            print("nothing to remove")
        return 0

    if args.action == "build":
        return _ui_build(args)

    parser.print_help()
    return 1


def _ui_build(args) -> int:
    from loft.telemetry import build, fetch, web_ui_pin

    try:
        result = build.build_ui(args.source, install_dependencies=args.install_dependencies)
    except build.UIBuildError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Web UI {result.label} built at {result.dist}")

    if args.install:
        try:
            target = fetch.install_local_build(result.dist, label=result.label)
        except (fetch.WebUIError, OSError) as exc:
            print(f"Could not install the build: {exc}", file=sys.stderr)
            return 1
        print(f"Installed at {target} in place of the pinned {web_ui_pin.WEB_UI_VERSION}.")
        print("`loft-sim ui fetch` restores the pinned release.")
        if os.environ.get(fetch.ENV_OVERRIDE):
            print(
                f"Note: {fetch.ENV_OVERRIDE} is set and takes precedence over the installed build.",
                file=sys.stderr,
            )
        return 0

    if sys.platform == "win32":
        how = f'$env:{fetch.ENV_OVERRIDE} = "{result.dist}"   (PowerShell)'
    else:
        how = f'export {fetch.ENV_OVERRIDE}="{result.dist}"'
    print("To run the simulator with this build, set:")
    print(f"  {how}")
    print("or run `loft-sim ui build --install` to use it in place of the pinned release.")
    return 0


def _validate_command(argv: list[str], *, prog: str) -> int:
    parser = _build_validate_parser(prog)
    args = parser.parse_args(argv)
    result = validate_simulation_config(args.config)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        status = "OK" if result["ok"] else "FAILED"
        print(f"Validation {status}: {result['path']}")
        for warning in result.get("warnings", []):
            print(f"  warning: {warning}")
        for error in result.get("errors", []):
            print(f"  error: {error}")
    return 0 if result["ok"] else 1


def _dump_effective_config_command(argv: list[str], *, prog: str) -> int:
    parser = _build_dump_effective_parser(prog)
    args = parser.parse_args(argv)
    try:
        cfg = load_simulation_config(args.config)
    except ValueError as exc:
        return _report_config_error(prog, exc)
    text = json.dumps(cfg, indent=2) + "\n"
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text, encoding="utf-8")
        print(f"Wrote effective config: {output_path}")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
