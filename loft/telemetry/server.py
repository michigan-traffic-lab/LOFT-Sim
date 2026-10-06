import asyncio
import contextlib
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .protocol import TelemetryCodec


@dataclass
class _ClientState:
    """Per-connection send state used to coalesce snapshots under backpressure."""

    event: asyncio.Event = field(default_factory=asyncio.Event)
    last_registry: str = ""
    last_snapshot: bytes | None = None


class TelemetryServer:
    """Single FastAPI server: telemetry websocket, /configs, and the static web UI.

    The simulation drives the main thread and calls :meth:`publish` for each step; the
    FastAPI app runs on its own event loop in a background thread. Snapshots are handed to
    the loop via ``call_soon_threadsafe`` and delivered per-client with latest-frame
    coalescing so a slow client (or a high speed multiplier) can never build a backlog.
    """

    def __init__(
        self,
        *,
        host: str,
        port: int,
        ui_dir: Path | None = None,
        ws_path: str = "/ws",
        codec: TelemetryCodec | None = None,
        corridor_osm: str | None = None,
        building_osm: str | None = None,
        port_search_count: int = 20,
    ):
        self.host = host
        self.port = int(port)
        self.port_search_count = max(1, int(port_search_count))
        self.ws_path = ws_path if ws_path.startswith("/") else f"/{ws_path}"
        self.ui_dir = Path(ui_dir) if ui_dir is not None else None
        self.codec = codec or TelemetryCodec()
        self._corridor_osm = corridor_osm
        self._building_osm = building_osm

        self._paused = threading.Event()
        self._speed_multiplier = 1.0
        self._control_lock = threading.Lock()

        self._message_lock = threading.Lock()
        # Loop-thread-only state: the connected clients and the most recent frame.
        self._clients: dict[Any, _ClientState] = {}
        self._latest_registry = self.codec.latest_registry_json()
        self._latest_snapshot: bytes | None = None

        self._loop: asyncio.AbstractEventLoop | None = None
        self._startup_error: BaseException | None = None
        self._server = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ properties
    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    @property
    def speed_multiplier(self) -> float:
        with self._control_lock:
            return self._speed_multiplier

    @property
    def ws_url(self) -> str:
        return f"ws://{self.host}:{self.port}{self.ws_path}"

    @property
    def http_url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self._thread is not None:
            return

        try:
            import uvicorn
        except ModuleNotFoundError as exc:  # pragma: no cover - dependency guard
            raise RuntimeError(
                "The web UI server requires 'fastapi' and 'uvicorn'. "
                "Install the package dependencies with `pip install -e .` "
                "(or `pip install loft-sim`)."
            ) from exc

        last_error: BaseException | None = None
        for offset in range(self.port_search_count):
            port = self.port + offset
            self._loop = None
            self._startup_error = None

            config = uvicorn.Config(
                self._build_app(),
                host=self.host,
                port=port,
                log_level="warning",
                lifespan="on",
            )
            server = uvicorn.Server(config)
            thread = threading.Thread(target=self._serve, args=(server,), name="loft-webui", daemon=True)
            thread.start()

            # Wait for uvicorn's own ``started`` flag: it is set only once the
            # listening socket is bound. The FastAPI lifespan hook runs BEFORE
            # the bind, so treating it as ready let a port held by another
            # process (Jupyter on 8888, say) be reported as ours just before
            # the bind failed. A failed bind ends the thread, so one of the two
            # conditions always arrives and the outcome never depends on timing.
            while not server.started and thread.is_alive():
                thread.join(timeout=0.02)

            if (
                server.started
                and thread.is_alive()
                and self._startup_error is None
                and self._loop is not None
            ):
                self._server = server
                self._thread = thread
                self.port = port
                return

            server.should_exit = True
            thread.join(timeout=2.0)
            last_error = self._startup_error

        raise RuntimeError(f"Could not bind web UI server near port {self.port}") from last_error

    def stop(self) -> None:
        server = self._server
        if server is not None:
            server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        self._server = None
        self._loop = None

    def _serve(self, server) -> None:
        try:
            server.run()
        except BaseException as exc:  # noqa: BLE001 - surface bind failures to start()
            self._startup_error = exc

    # ------------------------------------------------------------------ publishing
    def publish(self, sim) -> None:
        with self._message_lock:
            _, snapshot = self.codec.encode_snapshot(sim)
            registry = self.codec.latest_registry_json()

        loop = self._loop
        if loop is None or not loop.is_running():
            return
        loop.call_soon_threadsafe(self._set_latest_frame, registry, snapshot)

    def _set_latest_frame(self, registry: str, snapshot: bytes) -> None:
        """Runs on the event-loop thread: store the latest frame and wake every client."""

        self._latest_registry = registry
        self._latest_snapshot = snapshot
        for state in self._clients.values():
            state.event.set()

    async def _client_sender(self, websocket, state: _ClientState) -> None:
        """Per-client loop that always sends the newest frame, dropping any it skipped past."""

        try:
            while True:
                await state.event.wait()
                state.event.clear()

                registry = self._latest_registry
                snapshot = self._latest_snapshot
                if registry and registry != state.last_registry:
                    await websocket.send_text(registry)
                    state.last_registry = registry
                if snapshot is not None and snapshot is not state.last_snapshot:
                    await websocket.send_bytes(snapshot)
                    state.last_snapshot = snapshot
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a dead socket just ends this sender
            return

    # ------------------------------------------------------------------ app wiring
    def _build_app(self):
        from fastapi import FastAPI, WebSocket, WebSocketDisconnect
        from fastapi.responses import JSONResponse
        from fastapi.staticfiles import StaticFiles

        @contextlib.asynccontextmanager
        async def lifespan(_app: FastAPI):
            # Only the loop is published here; start() waits for the bind.
            self._loop = asyncio.get_running_loop()
            try:
                yield
            finally:
                self._loop = None

        app = FastAPI(lifespan=lifespan)

        @app.get("/configs")
        async def get_configs():
            return JSONResponse(
                {
                    "corridorOsm": self._corridor_osm or "",
                    "buildingOsm": self._building_osm or "",
                }
            )

        @app.websocket(self.ws_path)
        async def telemetry_socket(websocket: WebSocket):
            await websocket.accept()
            state = _ClientState()
            self._clients[websocket] = state
            state.event.set()  # deliver the current registry + latest snapshot immediately
            sender = asyncio.create_task(self._client_sender(websocket, state))
            try:
                while True:
                    message = await websocket.receive_text()
                    await self._apply_playback_message(websocket, message)
            except WebSocketDisconnect:
                pass
            except Exception:  # noqa: BLE001 - clean up on any transport error
                pass
            finally:
                self._clients.pop(websocket, None)
                sender.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await sender

        if self.ui_dir is not None:
            if not (self.ui_dir / "index.html").exists():
                raise FileNotFoundError(f"Web UI index.html not found in {self.ui_dir}")
            # Mounted last so /configs and the websocket route take precedence.
            app.mount("/", StaticFiles(directory=str(self.ui_dir), html=True), name="static")

        return app

    # ------------------------------------------------------------------ Web UI playback protocol
    async def _apply_playback_message(self, websocket, message) -> None:
        """Handle the Web UI's local playback controls.

        This socket is a telemetry transport, not an external-policy API.  Inbound
        messages are deliberately limited to pause/resume and display-speed control;
        simulation queries, arbitrary actions, and manual stepping belong to ACI.
        """

        if not isinstance(message, str):
            return
        try:
            payload = json.loads(message)
        except json.JSONDecodeError:
            return
        if not isinstance(payload, dict):
            return

        message_type = payload.get("type")
        if message_type == "pause":
            self._paused.set()
            await self._send_playback_response(websocket, payload, {"paused": True})
        elif message_type == "resume":
            self._paused.clear()
            await self._send_playback_response(websocket, payload, {"paused": False})
        elif message_type == "speed":
            self._set_speed_multiplier(payload.get("speed"))
            await self._send_playback_response(websocket, payload, {"speed": self.speed_multiplier})

    async def _send_playback_response(self, websocket, payload: dict, result) -> None:
        if "id" not in payload:
            return
        response = {
            "type": "response",
            "id": payload.get("id"),
            "ok": True,
            "result": result,
        }
        await websocket.send_text(json.dumps(response))

    def _set_speed_multiplier(self, value) -> None:
        try:
            speed = float(value)
        except (TypeError, ValueError):
            return
        if speed <= 0.0:
            return
        with self._control_lock:
            self._speed_multiplier = min(speed, 1000.0)
