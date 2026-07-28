import json
import struct
import tempfile
import unittest
from pathlib import Path

from loft.telemetry.protocol import (
    DRONE_RECORD_STRUCT,
    HEADER_STRUCT,
    TELEMETRY_DRONE_RECORD_BYTES,
    TELEMETRY_HEADER_BYTES,
    TelemetryCodec,
    projection_from_network_file,
)


class _Object:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class TelemetryProtocolTest(unittest.TestCase):
    def test_encodes_frontend_binary_snapshot(self):
        corridor = _Object(corridor_id="C2")
        state = _Object(
            x=10.0,
            y=20.0,
            z=30.0,
            vx=1.0,
            vy=2.0,
            vz=3.0,
            yaw=0.5,
            pitch=0.25,
            roll=0.125,
            speed=42.0,
        )
        drone = _Object(
            drone_id="D0",
            vehicle_type="hybrid",
            state="CRUISE",
            current_corridor_idx=0,
            path_corridors=[corridor],
            dynamics=_Object(true_state=state),
        )
        sim = _Object(time=12.5, drones=[drone])

        registry_json, frame = TelemetryCodec().encode_snapshot(sim)

        self.assertIsNotNone(registry_json)
        self.assertEqual(len(frame), TELEMETRY_HEADER_BYTES + TELEMETRY_DRONE_RECORD_BYTES)
        self.assertEqual(struct.unpack_from(HEADER_STRUCT, frame, 0), (1, 12.5, 1))

        record = struct.unpack_from(DRONE_RECORD_STRUCT, frame, TELEMETRY_HEADER_BYTES)
        # handle, state, vehicle_type, corridor_handle (current corridor "C2"), route_handle.
        self.assertEqual(record[:5], (1, 2, 3, 3, 1))
        self.assertEqual(
            record[5:],
            (10.0, 20.0, 30.0, 1.0, 2.0, 3.0, 0.5, 0.25, 0.125, 42.0, 0.0, 0.0),
        )

        registry = json.loads(registry_json)
        self.assertEqual(
            registry["drones"],
            [{"handle": 1, "id": "D0", "vehicleType": "hybrid", "destination": ""}],
        )
        # The current corridor is reported as the corridor; the flight path is the route.
        self.assertEqual(registry["corridors"], [{"handle": 3, "id": "C2"}])
        self.assertEqual(registry["routes"], [{"handle": 1, "id": "od:->:C2"}])

    def test_splits_current_corridor_from_authored_route(self):
        corridors = [
            _Object(corridor_id="north_connector"),
            _Object(corridor_id="hospital_approach"),
        ]
        state = _Object(x=0, y=0, z=0, vx=0, vy=0, vz=0, yaw=0, pitch=0, roll=0, speed=0)
        drone = _Object(
            drone_id="D5",
            vehicle_type="quadrotor",
            state="CRUISE",
            route_id="route1",
            current_corridor_idx=1,
            path_corridors=corridors,
            dynamics=_Object(true_state=state),
        )
        sim = _Object(time=0.0, drones=[drone])

        registry_json, frame = TelemetryCodec().encode_snapshot(sim)
        record = struct.unpack_from(DRONE_RECORD_STRUCT, frame, TELEMETRY_HEADER_BYTES)
        registry = json.loads(registry_json)

        corridor_handle, route_handle = record[3], record[4]
        corridor_id = next(c["id"] for c in registry["corridors"] if c["handle"] == corridor_handle)
        route_id = next(r["id"] for r in registry["routes"] if r["handle"] == route_handle)

        # corridor_handle tracks the drone's CURRENT corridor (index 1), not the first one.
        self.assertEqual(corridor_id, "hospital_approach")
        # route_handle carries the authored route_id the frontend keys routes by.
        self.assertEqual(route_id, "route1")

    def test_maps_idle_state_to_hidden_state_code(self):
        corridor = _Object(corridor_id="C0")
        state = _Object(x=0, y=0, z=0, vx=0, vy=0, vz=0, yaw=0, pitch=0, roll=0, speed=0)
        drone = _Object(
            drone_id="D1",
            vehicle_type="quadrotor",
            state="IDLE",
            current_corridor_idx=-1,
            path_corridors=[corridor],
            dynamics=_Object(true_state=state),
        )
        sim = _Object(time=0.0, drones=[drone])

        _, frame = TelemetryCodec().encode_snapshot(sim)
        record = struct.unpack_from(DRONE_RECORD_STRUCT, frame, TELEMETRY_HEADER_BYTES)

        self.assertEqual(record[1], 0)

    def test_reads_osm_projection_metadata(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "network.osm"
            path.write_text(
                """<?xml version="1.0" encoding="utf-8"?>
<osm version="0.6">
  <bounds minlat="42.0" minlon="-83.0" maxlat="43.0" maxlon="-82.0" />
</osm>
""",
                encoding="utf-8",
            )

            projection = projection_from_network_file(str(path))

        self.assertEqual(projection["originLat"], 42.0)
        self.assertEqual(projection["originLon"], -83.0)
        self.assertEqual(projection["metersPerDegreeLat"], 111_320.0)
        self.assertGreater(projection["metersPerDegreeLon"], 0)


if __name__ == "__main__":
    unittest.main()
