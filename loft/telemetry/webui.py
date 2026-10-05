from __future__ import annotations

import time
import webbrowser
from pathlib import Path
from typing import Callable

from xml.etree.ElementTree import ParseError

from .network_export import (
    filter_background_osm,
    merge_infrastructure_osm,
    smoothed_network_osm,
)
from .protocol import TelemetryCodec, projection_from_network
from .server import TelemetryServer


def add_webui_arguments(parser) -> None:
    parser.add_argument(
        "--webui",
        action="store_true",
        help=(
            "Run headless, serve the browser viewer, and stream telemetry to it "
            "(alias for --visualization web)."
        ),
    )
    parser.add_argument(
        "--webui-host",
        default="127.0.0.1",
        help="Web UI / telemetry bind host. Default: 127.0.0.1.",
    )
    parser.add_argument(
        "--webui-port",
        type=int,
        default=8888,
        help="Web UI / telemetry bind port. Default: 8888.",
    )
    parser.add_argument(
        "--ws-path",
        default="/ws",
        help="Telemetry websocket path. Default: /ws.",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Serve the web UI without opening a browser tab.",
    )


class WebUIRuntime:
    """Runs the simulation on the main thread while a single FastAPI server streams telemetry."""

    def __init__(
        self,
        *,
        ui_dir: Path,
        network,
        background_osm_file: str | None = None,
        infrastructure_osm_file: str | None = None,
        host: str,
        port: int,
        ws_path: str,
        open_browser: bool,
    ):
        """*network* is the live simulation's (possibly smoothed) network; it
        carries its projection and its source document path. The other
        scenario documents the UI renders — the background map and the CNS
        infrastructure layer — arrive as the ``*_osm_file`` arguments."""
        raw_corridor_osm = _read_text(network.source_file)
        smoothed_corridor_osm = _smoothed_corridor_osm(network, raw_corridor_osm)
        if smoothed_corridor_osm is not None:
            # The UI is variant-blind, so this log line is the only place an
            # operator can see which geometry variant is being served.
            print("Web UI: serving smoothed network geometry")
        corridor_osm = smoothed_corridor_osm or raw_corridor_osm
        merged_corridor_osm = _merged_corridor_osm(
            corridor_osm, _read_text(infrastructure_osm_file)
        )
        if merged_corridor_osm is not None:
            print("Web UI: serving the CNS infrastructure layer with the network")
        background_osm = _read_text(background_osm_file)
        filtered_background_osm = _filtered_background_osm(
            background_osm, merged_corridor_osm or corridor_osm
        )
        if filtered_background_osm is not None:
            print("Web UI: serving the background map cropped to the network extent")
        self.server = TelemetryServer(
            host=host,
            port=port,
            ui_dir=ui_dir,
            ws_path=ws_path,
            codec=TelemetryCodec(projection=projection_from_network(network)),
            # corridorOsm is what the drones fly plus what supports them: the
            # smoothed geometry variant when smoothing changed any corridor,
            # with the scenario's CNS site nodes appended when an
            # infrastructure layer is configured. The UI renders whichever
            # arrives.
            corridor_osm=merged_corridor_osm or corridor_osm,
            building_osm=filtered_background_osm or background_osm,
        )
        self.open_browser = bool(open_browser)

    @classmethod
    def from_args(
        cls,
        args,
        *,
        ui_dir: Path,
        network,
        background_osm_file: str | None = None,
        infrastructure_osm_file: str | None = None,
    ) -> "WebUIRuntime":
        return cls(
            ui_dir=ui_dir,
            network=network,
            background_osm_file=background_osm_file,
            infrastructure_osm_file=infrastructure_osm_file,
            host=args.webui_host,
            port=args.webui_port,
            ws_path=args.ws_path,
            open_browser=not args.no_browser,
        )

    def start(self) -> None:
        self.server.start()
        print(f"Web UI + telemetry serving at {self.server.http_url} (websocket {self.server.ws_url})")
        if self.open_browser:
            webbrowser.open(self.server.http_url, new=2)

    def stop(self) -> None:
        self.server.stop()

    def run_until_complete(
        self,
        *,
        total_duration: float,
        get_time: Callable[[], float],
        get_delta_t: Callable[[], float],
        step: Callable[[], None],
        get_sim: Callable[[], object],
    ) -> None:
        self.server.publish(get_sim())
        while get_time() < total_duration:
            if self.server.paused:
                time.sleep(0.05)
                continue

            step_started = time.monotonic()
            step()
            self.server.publish(get_sim())
            speed = max(self.server.speed_multiplier, 1e-9)
            target_wall_dt = float(get_delta_t()) / speed
            _sleep_realtime(target_wall_dt - (time.monotonic() - step_started), self.server)


def _sleep_realtime(delay_s: float, server: TelemetryServer) -> None:
    deadline = time.monotonic() + max(0.0, delay_s)
    while time.monotonic() < deadline and not server.paused:
        time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))


def _smoothed_corridor_osm(network, corridor_osm: str | None) -> str | None:
    """Serialize the live network's smoothed geometry; never fail the run over it."""
    if network is None or not corridor_osm:
        return None
    try:
        return smoothed_network_osm(network, corridor_osm)
    except ValueError as exc:
        print(f"Warning: could not serialize smoothed network geometry: {exc}")
        return None


def _merged_corridor_osm(
    corridor_osm: str | None, infrastructure_osm: str | None
) -> str | None:
    """Append the scenario's CNS site nodes to the served document; never fail the run over it."""
    if not corridor_osm or not infrastructure_osm:
        return None
    try:
        return merge_infrastructure_osm(corridor_osm, infrastructure_osm)
    except (ValueError, ParseError) as exc:
        print(f"Warning: could not merge the CNS infrastructure layer: {exc}")
        return None


def _filtered_background_osm(
    background_osm: str | None, corridor_osm: str | None
) -> str | None:
    """Crop the background map to what the UI renders; never fail the run over it."""
    if not background_osm or not corridor_osm:
        return None
    try:
        return filter_background_osm(background_osm, corridor_osm)
    except (ValueError, ParseError) as exc:
        print(f"Warning: could not filter the background map: {exc}")
        return None


def _read_text(path: str | None) -> str | None:
    if not path:
        return None
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError as exc:  # noqa: BLE001 - missing config asset shouldn't crash the run
        print(f"Warning: could not read {path}: {exc}")
        return None
