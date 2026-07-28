from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from loft.models.vehicle import normalize_vehicle_type
from loft.output.writers import CorridorOutputWriter


def test_corridor_output_uses_vehicle_count_public_field(tmp_path):
    start = SimpleNamespace(node_id="N1")
    end = SimpleNamespace(node_id="N2")
    true_state = SimpleNamespace(along_path_speed=12.5, groundspeed=12.5)
    vehicle = SimpleNamespace(
        dynamics=SimpleNamespace(true_state=true_state),
        current_power=900.0,
    )
    corridor = SimpleNamespace(
        corridor_id="C1",
        start_node=start,
        end_node=end,
        length=500.0,
        altitude=60.0,
        active_drones=[vehicle],
    )
    sim = SimpleNamespace(
        time=0.0,
        network=SimpleNamespace(corridors={"C1": corridor}),
    )
    output_path = tmp_path / "corridors.xml"

    writer = CorridorOutputWriter(str(output_path), interval_s=60.0)
    writer.step(sim)
    writer.close()

    row = ET.parse(output_path).getroot().find("corridor")
    assert row is not None
    assert row.get("corridor_id") == "C1"
    assert row.get("from_node") == "N1"
    assert row.get("to_node") == "N2"
    assert row.get("vehicle_count") == "1"
    assert "object_id" not in row.attrib
    assert "osm_id" not in row.attrib
    assert "drone_count" not in row.attrib


def test_legacy_delivery_drone_vehicle_type_is_rejected():
    with pytest.raises(ValueError, match="Unsupported vehicle type 'delivery_drone'"):
        normalize_vehicle_type("delivery_drone")
