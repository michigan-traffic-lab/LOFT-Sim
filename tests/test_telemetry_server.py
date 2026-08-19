import asyncio
import json
import tempfile
import unittest
import urllib.request
from pathlib import Path

try:
    import uvicorn  # noqa: F401
    import websockets  # noqa: F401
    import fastapi  # noqa: F401

    HAS_DEPS = True
except Exception:  # pragma: no cover - dependency guard
    HAS_DEPS = False

from loft.telemetry.protocol import TELEMETRY_DRONE_RECORD_BYTES, TELEMETRY_HEADER_BYTES
from loft.telemetry.server import TelemetryServer


class _Object:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


def _fake_sim():
    corridor = _Object(corridor_id="C2")
    state = _Object(
        x=10.0, y=20.0, z=30.0, vx=1.0, vy=2.0, vz=3.0, yaw=0.5, pitch=0.25, roll=0.125, speed=42.0
    )
    drone = _Object(
        drone_id="D0",
        vehicle_type="hybrid",
        state="CRUISE",
        current_corridor_idx=0,
        path_corridors=[corridor],
        dynamics=_Object(true_state=state),
    )
    return _Object(time=12.5, drones=[drone])


@unittest.skipUnless(HAS_DEPS, "fastapi/uvicorn/websockets not installed")
class TelemetryServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        (Path(tmp) / "index.html").write_text("<html>ui</html>", encoding="utf-8")
        self.server = TelemetryServer(
            host="127.0.0.1",
            port=8911,
            ui_dir=Path(tmp),
            corridor_osm="<corridor/>",
            building_osm="<building/>",
        )
        self.server.start()

    def tearDown(self):
        self.server.stop()

    def test_configs_returns_corridor_and_building_osm(self):
        with urllib.request.urlopen(self.server.http_url + "configs") as response:
            payload = json.loads(response.read())
        self.assertEqual(payload, {"corridorOsm": "<corridor/>", "buildingOsm": "<building/>"})

    def test_serves_static_index(self):
        with urllib.request.urlopen(self.server.http_url) as response:
            body = response.read().decode()
        self.assertIn("ui", body)

    def test_websocket_streams_registry_then_snapshot(self):
        async def scenario():
            async with websockets.connect(self.server.ws_url) as ws:
                registry = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                self.assertEqual(registry["type"], "registry")

                self.server.publish(_fake_sim())

                snapshot = None
                for _ in range(3):
                    message = await asyncio.wait_for(ws.recv(), timeout=5.0)
                    if isinstance(message, (bytes, bytearray)):
                        snapshot = message
                        break
                self.assertIsNotNone(snapshot)
                self.assertEqual(len(snapshot), TELEMETRY_HEADER_BYTES + TELEMETRY_DRONE_RECORD_BYTES)

        asyncio.run(scenario())

    def test_websocket_pause_resume_control(self):
        async def scenario():
            async with websockets.connect(self.server.ws_url) as ws:
                json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))  # initial registry

                await ws.send(json.dumps({"type": "pause", "id": 1}))
                response = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                self.assertTrue(response["ok"])
                self.assertTrue(self.server.paused)

                await ws.send(json.dumps({"type": "resume", "id": 2}))
                response = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                self.assertTrue(response["ok"])
                self.assertFalse(self.server.paused)

        asyncio.run(scenario())

    def test_websocket_ignores_external_policy_messages(self):
        async def scenario():
            async with websockets.connect(self.server.ws_url) as ws:
                json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))  # initial registry

                for message_type in ("query", "command", "step"):
                    await ws.send(json.dumps({"type": message_type, "id": message_type}))
                    with self.assertRaises(asyncio.TimeoutError):
                        await asyncio.wait_for(ws.recv(), timeout=0.1)

                self.assertFalse(hasattr(self.server, "request_handler"))

        asyncio.run(scenario())


@unittest.skipUnless(HAS_DEPS, "fastapi/uvicorn/websockets not installed")
class MergedCorridorOsmGuardTest(unittest.TestCase):
    """A bad infrastructure layer degrades to the unmerged document — the UI
    then simply shows no sites, exactly as if the layer were absent — rather
    than failing the run."""

    def test_unparseable_layer_degrades_to_none(self):
        from loft.telemetry.webui import _merged_corridor_osm

        self.assertIsNone(_merged_corridor_osm("<osm/>", "not xml"))

    def test_colliding_element_id_degrades_to_none(self):
        from loft.telemetry.webui import _merged_corridor_osm

        document = "<osm><node id='1' lat='0' lon='0'/></osm>"
        self.assertIsNone(_merged_corridor_osm(document, document))


if __name__ == "__main__":
    unittest.main()
