"""The plugin's pointers to its own help: title-bar help buttons and the route hint.

Both are strings a user reads at the moment they are stuck, and both had gone
wrong without any check failing:

* the Locate Object panel's title-bar help button was never redirected, so it
  opened JOSM's help browser on a wiki topic that does not exist;
* the route hint named ``Presets > LOFT-Edit Objects > Route``, one level short
  of the item (it sits in a ``Route`` group), and left out the right-click
  command the manual calls the shorter workflow.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from tests.conftest import REPO_ROOT

JAVA_SRC = REPO_ROOT / "plugin" / "src" / "main" / "java" / "org" / "loftsim" / "edit"
HELP_LINKS = JAVA_SRC / "HelpLinks.java"
ROUTE_POPUP = JAVA_SRC / "menu" / "RoutePopup.java"
PRESETS = REPO_ROOT / "josm" / "presets" / "loft_airspace_presets.xml"
PRESET_NS = "{http://josm.openstreetmap.de/tagging-preset-1.0}"


def _java(path) -> str:
    return path.read_text(encoding="utf-8")


def _constant_expression(source: str, pattern: str) -> str:
    match = re.search(rf"static final String ({pattern})\s*=\s*(.*?);", source, re.S)
    assert match, f"no constant matching {pattern} in {HELP_LINKS.name}"
    return match.group(2)


def test_every_dockable_redirects_its_title_bar_help_button() -> None:
    panels = [path for path in sorted(JAVA_SRC.rglob("*.java"))
              if re.search(r"\bextends\s+ToggleDialog\b", _java(path))]
    assert len(panels) >= 3, panels
    missing = [path.name for path in panels
               if not re.search(r"HelpLinks\.redirectHelpButton\(\s*this\s*,", _java(path))]
    assert not missing, f"title-bar help button still opens JOSM's wiki: {missing}"


def test_every_panel_page_is_on_the_documentation_site() -> None:
    source = _java(HELP_LINKS)
    for name in re.findall(r"static final String (\w+_PANEL_DOC_URL)\s*=", source):
        expression = _constant_expression(source, name)
        assert expression.lstrip().startswith("DOC_SITE_URL +"), (name, expression)
    assert "LOCATE_PANEL_DOC_URL" in source


def test_the_route_hint_names_the_full_preset_path_and_the_right_click_command() -> None:
    source = _java(HELP_LINKS)
    constants = dict(re.findall(r'static final String (ROUTE_PRESET_\w+)\s*=\s*"([^"]*)";', source))
    chain_names = ["ROUTE_PRESET_GROUP", "ROUTE_PRESET_SUBGROUP", "ROUTE_PRESET_ITEM"]
    chain = [constants.get(name) for name in chain_names]
    assert None not in chain, constants

    # The chain is the real nesting of the generated preset file: group, group, relation item.
    def nested(element, names) -> bool:
        if len(names) == 1:
            return any(item.get("name") == names[0] and "relation" in item.get("type", "").split(",")
                       for item in element.findall(f"{PRESET_NS}item"))
        return any(nested(group, names[1:]) for group in element.findall(f"{PRESET_NS}group")
                   if group.get("name") == names[0])

    assert nested(ET.parse(PRESETS).getroot(), chain), chain
    path_expression = _constant_expression(source, "ROUTE_PRESET_PATH")
    assert re.findall(r"ROUTE_PRESET_\w+", path_expression) == chain_names, path_expression

    hint_expression = _constant_expression(source, r"ROUTE_\w*HINT")
    assert "ROUTE_PRESET_PATH" in hint_expression, hint_expression
    popup = _java(ROUTE_POPUP)
    for label in ("Create Route", "Create Route from Selection"):
        assert f'tr("{label}")' in popup, label
        assert label in hint_expression, (label, hint_expression)
