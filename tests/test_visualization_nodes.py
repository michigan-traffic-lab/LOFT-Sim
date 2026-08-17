"""Static network-node rendering in the optional VisPy viewer."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from loft.core.infrastructure import Node, NodeType

pytest.importorskip("PyQt5")
pytest.importorskip("vispy")

from loft.ui import visualization


def test_contingency_landing_site_gets_its_own_marker(monkeypatch):
    markers_created = []

    class FakeMarkers:
        def __init__(self, *, parent):
            self.parent = parent
            self.data = None
            markers_created.append(self)

        def set_data(self, **data):
            self.data = data

    monkeypatch.setattr(visualization.scene.visuals, "Markers", FakeMarkers)
    site = Node(
        "CLS",
        x=12.0,
        y=34.0,
        z=0.0,
        node_type=NodeType.CONTINGENCY_LANDING_SITE,
    )
    visualizer = SimpleNamespace(
        network=SimpleNamespace(nodes={site.node_id: site}),
        view=SimpleNamespace(scene=object()),
    )

    visualization.SimVisualizer._draw_network_nodes(visualizer)

    assert len(markers_created) == 1
    marker = markers_created[0]
    assert marker.data["symbol"] == "star"
    assert marker.data["size"] == 11
    np.testing.assert_allclose(marker.data["pos"], [[12.0, 34.0, 0.0]])
    np.testing.assert_allclose(marker.data["face_color"], [[0.98, 0.45, 0.09, 1.0]])
