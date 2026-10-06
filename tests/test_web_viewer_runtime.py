"""The default GUI path, the browser web viewer, run headless.

A newcomer's first ``loft-sim run`` and ``aci.start(gui=True)`` both take this
path, yet the suite only ever drove ``TelemetryServer`` with a fake simulation
or replaced ``WebUIRuntime`` with a stub. These tests start the real runtime on
a real scenario, against a throwaway ``LOFT_UI_DIR`` so nothing is downloaded,
and never open a browser: ``webbrowser.open`` is intercepted and recorded.
"""

from __future__ import annotations

import asyncio
import json
import re
import socket
import struct
import threading
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

websockets = pytest.importorskip("websockets")
pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

from loft.telemetry import webui  # noqa: E402
from loft.telemetry.protocol import (  # noqa: E402
    HEADER_STRUCT,
    TELEMETRY_DRONE_RECORD_BYTES,
    TELEMETRY_HEADER_BYTES,
)
from loft.telemetry.server import TelemetryServer  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NETWORK = ROOT / "example" / "scenarios" / "default" / "network" / "airspace_network_enriched.osm"
INDEX_HTML = "<!doctype html><title>throwaway viewer</title>"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _http_get(url: str, *, timeout: float = 10.0) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.read().decode("utf-8")


def _write_scenario(tmp_path: Path, *, duration: float) -> Path:
    """Default network, two vehicles at t=0, no basemap (keeps start-up fast)."""
    demand = tmp_path / "demand_config.xml"
    demand.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<demand_config><flows>"
        '<flow flow_id="pair" origin="M-Air" destination="Michigan Medicine"'
        ' arrival_model="count" count="2" begin="0" end="1"/>'
        "</flows></demand_config>\n",
        encoding="utf-8",
    )
    config = tmp_path / "simulation_config.xml"
    config.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<simulation_config>\n"
        "  <input>\n"
        f'    <network_file value="{NETWORK.as_posix()}"/>\n'
        '    <demand_file value="demand_config.xml"/>\n'
        "  </input>\n"
        '  <runtime><gui value="false"/><random_seed value="2002"/></runtime>\n'
        f'  <time><begin value="0"/><step value="0.2"/><total_duration value="{duration}"/></time>\n'
        "</simulation_config>\n",
        encoding="utf-8",
    )
    return config


@pytest.fixture
def ui_dir(tmp_path, monkeypatch):
    directory = tmp_path / "web_ui"
    directory.mkdir()
    (directory / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    monkeypatch.setenv("LOFT_UI_DIR", str(directory))
    return directory


@pytest.fixture
def opened_urls(monkeypatch):
    urls: list[str] = []
    monkeypatch.setattr(webui.webbrowser, "open", lambda url, *_a, **_k: urls.append(url) or True)
    return urls


def _frame_header(frame: bytes) -> tuple:
    return struct.unpack_from(HEADER_STRUCT, frame)


async def _next_message(ws, sink: dict, *, timeout: float = 10.0):
    """Receive one message, remembering the latest registry seen on the way."""
    message = await asyncio.wait_for(ws.recv(), timeout=timeout)
    if isinstance(message, str):
        payload = json.loads(message)
        if payload.get("type") == "registry":
            sink["registry"] = payload
        return payload
    return bytes(message)


async def _next_binary(ws, sink: dict, *, timeout: float = 10.0) -> bytes:
    deadline = time.monotonic() + timeout
    while True:
        message = await _next_message(ws, sink, timeout=max(0.1, deadline - time.monotonic()))
        if isinstance(message, bytes):
            return message


def test_session_web_backend_serves_the_ui_and_streams_registry_then_frames(
    tmp_path, ui_dir, opened_urls, monkeypatch
):
    from loft.runtime.runner import start_simulation_session

    port = _free_port()
    requested: dict = {}

    class _EphemeralPortRuntime(webui.WebUIRuntime):
        # The session hard-codes its port; move it off 8888 so a local
        # Jupyter (or a parallel test run) cannot collide with this test.
        def __init__(self, **kwargs):
            requested.update(kwargs)
            super().__init__(**{**kwargs, "port": port})

    monkeypatch.setattr(webui, "WebUIRuntime", _EphemeralPortRuntime)
    config = _write_scenario(tmp_path, duration=30.0)

    session = start_simulation_session(config_file=str(config), visualization_backend="web")
    server = session.web_runtime.server
    server_thread = server._thread
    try:
        # aci.start(gui=True) asks for the documented page and a browser tab.
        # Pins a known limitation, not a contract: runner.py hard-codes port 8888 and the tab.
        assert requested["port"] == 8888
        assert requested["open_browser"] is True
        assert Path(requested["ui_dir"]) == ui_dir
        assert opened_urls == [server.http_url]

        assert _http_get(server.http_url) == INDEX_HTML
        configs = json.loads(_http_get(server.http_url + "configs"))
        assert "<osm" in configs["corridorOsm"]

        async def scenario():
            sink: dict = {}
            async with websockets.connect(server.ws_url) as ws:
                first = await _next_message(ws, sink)
                # Registry first, then the frame published at session start.
                assert isinstance(first, dict) and first["type"] == "registry"
                frames = [await _next_binary(ws, sink)]
                for _ in range(5):
                    session.step()
                while _frame_header(frames[-1])[1] < session.time - 1e-9:
                    frames.append(await _next_binary(ws, sink))
            return sink["registry"], frames

        registry, frames = asyncio.run(scenario())
    finally:
        session.close()

    assert session.time == pytest.approx(1.0)
    times = [_frame_header(frame)[1] for frame in frames]
    assert times[0] == pytest.approx(0.0)
    assert times[-1] == pytest.approx(session.time)
    assert times == sorted(times)
    last = frames[-1]
    drone_count = _frame_header(last)[2]
    assert len(last) == TELEMETRY_HEADER_BYTES + drone_count * TELEMETRY_DRONE_RECORD_BYTES
    live_ids = {str(vehicle.drone_id) for vehicle in session.sim.drones}
    assert drone_count == len(live_ids) > 0
    assert live_ids <= {entry["id"] for entry in registry["drones"]}
    assert "projection" in registry

    # Closing the session stops the server thread.
    assert server_thread is not None and not server_thread.is_alive()
    assert server._thread is None


def test_cli_web_run_without_a_browser_serves_and_honours_the_speed_control(
    tmp_path, ui_dir, opened_urls, capsys
):
    from loft import cli

    port = _free_port()
    config = _write_scenario(tmp_path, duration=60.0)
    result: dict = {}

    def run():
        result["rc"] = cli.main(
            [
                "run",
                "-c",
                str(config),
                "--visualization",
                "web",
                "--no-browser",
                "--webui-port",
                str(port),
            ]
        )

    worker = threading.Thread(target=run, name="cli-web-run", daemon=True)
    worker.start()

    # The runtime prints the URL it actually bound (it may have moved off the
    # requested port), so read that rather than assuming.
    output = ""
    deadline = time.monotonic() + 90.0
    match = None
    while match is None:
        assert worker.is_alive(), output
        assert time.monotonic() < deadline, output
        output += capsys.readouterr().out
        match = re.search(r"serving at (http://\S+) \(websocket (ws://\S+)\)", output)
        if match is None:
            time.sleep(0.05)
    http_url, ws_url = match.group(1), match.group(2)
    assert _http_get(http_url) == INDEX_HTML

    async def control():
        sink: dict = {}
        async with websockets.connect(ws_url) as ws:
            first = await _next_message(ws, sink)
            assert isinstance(first, dict) and first["type"] == "registry"
            before = _frame_header(await _next_binary(ws, sink))[1]
            # Over the 1000x ceiling: clamped, and the 60 s run then
            # finishes in well under a second of wall time.
            await ws.send(json.dumps({"type": "speed", "speed": 5000, "id": 7}))
            while True:
                message = await _next_message(ws, sink)
                if isinstance(message, dict) and message.get("id") == 7:
                    break
            assert message == {"type": "response", "id": 7, "ok": True, "result": {"speed": 1000.0}}
            after = _frame_header(await _next_binary(ws, sink))[1]
            assert after > before

    asyncio.run(control())
    worker.join(timeout=60.0)
    assert not worker.is_alive()
    output += capsys.readouterr().out

    assert result["rc"] == 0
    assert "Simulation complete: sim_time=60.0/60.0s" in output
    assert opened_urls == []


def test_speed_control_clamps_and_ignores_invalid_values(tmp_path):
    (tmp_path / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    server = TelemetryServer(host="127.0.0.1", port=_free_port(), ui_dir=tmp_path)
    server.start()
    try:

        async def scenario():
            async with websockets.connect(server.ws_url) as ws:
                json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))  # registry
                reported = []
                for index, speed in enumerate((4, 5000, "fast", 0, -3, None)):
                    await ws.send(json.dumps({"type": "speed", "speed": speed, "id": index}))
                    response = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                    assert response["id"] == index and response["ok"] is True
                    reported.append(response["result"]["speed"])
                return reported

        reported = asyncio.run(scenario())
    finally:
        server.stop()

    # Valid values apply (capped at 1000x); invalid ones leave the last value.
    assert reported == [4.0, 1000.0, 1000.0, 1000.0, 1000.0, 1000.0]
    assert server.speed_multiplier == 1000.0


#: Longest time the slow-bind hook holds one bind. Far longer than a start()
#: that mistook the lifespan hook for readiness needs to return, so such a
#: start() always returns first; a correct start() waits the hold out, so it
#: is kept short.
BIND_HOLD_S = 0.5


@pytest.fixture
def slow_bind(monkeypatch):
    """Make uvicorn bind only after start() has had every chance to return.

    uvicorn runs the lifespan hook first and binds the socket afterwards; on a
    loaded machine the gap can be long. This forces that worst case on every
    run, so the port tests below have the same outcome whatever the thread
    scheduling: a correct start() waits for the bind and always passes them,
    and one that reports a port before binding it returns while the bind is
    still held and fails them. Binds on ``hold.ports`` (every port when None)
    wait until ``hold.start_returned`` is set, at most BIND_HOLD_S.
    """
    import uvicorn.lifespan.on as lifespan_on

    original_startup = lifespan_on.LifespanOn.startup
    hold = SimpleNamespace(ports=None, start_returned=threading.Event())

    async def startup_then_slow_bind(self):
        await original_startup(self)
        if hold.ports is not None and self.config.port not in hold.ports:
            return
        deadline = time.monotonic() + BIND_HOLD_S
        while not hold.start_returned.is_set() and time.monotonic() < deadline:
            await asyncio.sleep(0.01)

    monkeypatch.setattr(lifespan_on.LifespanOn, "startup", startup_then_slow_bind)
    return hold


def _start(server: TelemetryServer, hold) -> bool:
    """Start the server; True if its socket was bound when start() returned.

    Read before the hold is released, so a start() that returned early is
    seen as unbound rather than catching up a moment later.
    """
    try:
        server.start()
        return bool(server._server.started)
    finally:
        hold.start_returned.set()


# The fallback searches upward from the occupied port, so it needs free
# numbers above it; an ephemeral port drawn near 65535 would leave none.
_PORT_HEADROOM = 16


def _occupied_port(blocker: socket.socket) -> int:
    for _ in range(50):
        candidate = _free_port()
        if candidate > 65535 - _PORT_HEADROOM:
            continue
        try:
            blocker.bind(("127.0.0.1", candidate))
        except OSError:
            continue  # taken between the probe and the bind; draw again
        blocker.listen(1)
        return candidate
    pytest.skip("no ephemeral port with room above it for the fallback search")


def test_an_occupied_port_falls_back_to_a_nearby_free_port(tmp_path, slow_bind):
    (tmp_path / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
        occupied = _occupied_port(blocker)
        slow_bind.ports = {occupied}
        server = TelemetryServer(host="127.0.0.1", port=occupied, ui_dir=tmp_path, port_search_count=8)
        try:
            assert _start(server, slow_bind) is True
            assert occupied < server.port < occupied + 8
            assert _http_get(server.http_url) == INDEX_HTML
        finally:
            server.stop()


def test_no_free_port_in_the_search_window_is_a_clear_error(tmp_path, slow_bind):
    (tmp_path / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
        occupied = _occupied_port(blocker)
        slow_bind.ports = {occupied}
        server = TelemetryServer(host="127.0.0.1", port=occupied, ui_dir=tmp_path, port_search_count=1)
        with pytest.raises(RuntimeError, match="Could not bind web UI server"):
            _start(server, slow_bind)
        assert server._thread is None
        server.stop()


def test_start_does_not_report_a_port_it_failed_to_bind(tmp_path, slow_bind):
    # Every bind is slow here, the fallback's included: start() must neither
    # report the occupied port (e.g. 8888 held by Jupyter, so the URL it
    # prints would be someone else's server) nor return before the free port
    # it moved to is bound.
    (tmp_path / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
        occupied = _occupied_port(blocker)
        server = TelemetryServer(host="127.0.0.1", port=occupied, ui_dir=tmp_path, port_search_count=8)
        try:
            assert _start(server, slow_bind) is True
            assert server.port != occupied
            assert _http_get(server.http_url) == INDEX_HTML
        finally:
            server.stop()
