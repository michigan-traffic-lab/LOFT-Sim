"""The right-click "Create from LOFT Preset" items name presets that exist.

``RoutePopup`` hard-codes each item's preset name and looks the preset up by
that name at run time. The preset file is generated (``dev-tools/
generate_schema.py``), so a rename there leaves the popup item greyed out with
"LOFT preset not loaded" and nothing else fails. This ties the two files
together, read the same way the plugin reads them: the item's name, its object
type, and the preset group it has to sit under.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from tests.conftest import REPO_ROOT

JAVA_SRC = REPO_ROOT / "plugin" / "src" / "main" / "java" / "org" / "loftsim" / "edit"
ROUTE_POPUP = JAVA_SRC / "menu" / "RoutePopup.java"
HELP_LINKS = JAVA_SRC / "HelpLinks.java"
PRESETS = REPO_ROOT / "josm" / "presets" / "loft_airspace_presets.xml"
PRESET_NS = "{http://josm.openstreetmap.de/tagging-preset-1.0}"

#: JOSM's TaggingPresetType constant -> the token a preset's ``type`` attribute uses.
_PRESET_TYPE_TOKEN = {"NODE": "node", "WAY": "way", "CLOSEDWAY": "closedway",
                      "RELATION": "relation", "MULTIPOLYGON": "multipolygon"}


def _popup_items() -> list[tuple[str, str]]:
    """(preset name, TaggingPresetType constant) for every popup item."""
    source = ROUTE_POPUP.read_text(encoding="utf-8")
    calls = re.findall(r'addPresetMenuItem\(\s*presetMenu\s*,\s*"([^"]+)"\s*,\s*TaggingPresetType\.(\w+)',
                       source)
    # Every call site must have matched, or an item could escape the check.
    assert len(calls) == source.count("addPresetMenuItem(presetMenu"), calls
    return calls


def _preset_group_name() -> str:
    match = re.search(r'ROUTE_PRESET_GROUP\s*=\s*"([^"]+)"', HELP_LINKS.read_text(encoding="utf-8"))
    assert match, "HelpLinks.ROUTE_PRESET_GROUP not found"
    return match.group(1)


def _items_under(group_name: str) -> list[ET.Element]:
    root = ET.parse(PRESETS).getroot()
    groups = [g for g in root.iter(f"{PRESET_NS}group") if g.get("name") == group_name]
    assert groups, f"no preset group named {group_name!r} in {PRESETS.name}"
    return [item for group in groups for item in group.iter(f"{PRESET_NS}item")]


def test_every_popup_preset_item_names_a_preset_in_the_loft_group() -> None:
    items = _popup_items()
    assert items, "no 'Create from LOFT Preset' items found in RoutePopup.java"
    group = _preset_group_name()
    presets = _items_under(group)
    missing = []
    for name, preset_type in items:
        token = _PRESET_TYPE_TOKEN.get(preset_type)
        assert token, f"unexpected TaggingPresetType.{preset_type} for {name!r}"
        # RoutePopup.presetTypeMatches: an item with no type matches any.
        found = [item for item in presets if item.get("name") == name
                 and (item.get("type") is None or token in item.get("type", "").split(","))]
        if not found:
            missing.append(f"{name} ({token})")
    assert not missing, f"popup items with no {group!r} preset in {PRESETS.name}: {missing}"
