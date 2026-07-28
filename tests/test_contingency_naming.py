import json

import pytest

from loft.config.loader import load_simulation_config
from loft.runtime.model_library import active_models, available_models
from loft.safety import ContingencyLayer


def test_contingency_is_the_canonical_model_library_category():
    library = available_models()
    active = active_models({"contingency": {"enabled": False}})

    assert "contingency" in library
    assert "last_resort" not in library
    assert active["contingency"] == "disabled"
    assert "last_resort" not in active


def test_legacy_last_resort_config_is_rejected(tmp_path):
    config_path = tmp_path / "simulation_config.json"
    config_path.write_text(
        json.dumps({"last_resort": {"enabled": False}}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="rename it to 'contingency'"):
        load_simulation_config(str(config_path))


def test_vehicle_contingency_layer_is_public():
    layer = ContingencyLayer()

    assert layer.override_active is False
    assert layer.override_reason == ""
