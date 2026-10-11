"""Every ```xml block in the documentation must validate against its schema.

The configuration pages teach by example. An example the schema rejects
teaches a spelling the loader rejects too, and nothing else would notice:
``tools/run_doc_examples.py`` executes ```` ```python ```` blocks only. This
file does the same job for XML.

Which schema
------------

The block's root element picks it, with the table ``tools/generate_xsd.py``
uses for the shipped configuration files (``ROOT_TO_SCHEMA``).

Marking a block
---------------

A directive is an HTML comment on the last non-blank line before the opening
fence, where ``loft-example`` directives go too::

    <!-- loft-xml: inside <simulation_config> -->
    <!-- loft-xml: inside <demand_config><flows> -->
    <!-- loft-xml: inside <operation_strategy strategy_id="doc" schema_version="2.0"> -->
    <!-- loft-xml: illustrative - reason the block has no LOFT schema -->

``inside`` declares the block a fragment and names the element or elements it
sits in, outermost first. The block is wrapped in them, with any attributes the
directive gives (for a wrapper whose schema requires one), and validated
against the schema of the outermost element. ``illustrative`` skips the block,
and the reason is mandatory: use it for documents no LOFT schema covers, such
as OpenStreetMap data.

A block whose root has no schema and that carries no directive fails, so a new
example cannot go unvalidated by accident.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import generate_xsd  # noqa: E402
import run_doc_examples as runner  # noqa: E402


#: Markdown scanned: every page of the site, plus the project README.
DOC_ROOT = "doc"
DOC_FILES = ("README.md",)
_SKIP_DIRS = {"_site", ".jekyll-cache", "node_modules"}

_DIRECTIVE_RE = re.compile(
    r"<!--\s*loft-xml:\s*(?P<action>[A-Za-z-]+)(?P<rest>.*?)-->", re.IGNORECASE
)
_START_TAG_RE = re.compile(r"<([A-Za-z_][\w.-]*)([^<>]*)>")
_DECLARATION_RE = re.compile(r"^\s*<\?xml[^>]*\?>\s*")

_HOW_TO_MARK = (
    "Mark a fragment with <!-- loft-xml: inside <root> --> on the line before "
    "the fence, or a block no LOFT schema covers with "
    "<!-- loft-xml: illustrative - reason -->."
)


class DirectiveError(Exception):
    """A ``loft-xml`` directive is malformed."""


@dataclass
class XmlBlock:
    unit_id: str
    body: str
    #: ``None``, ``"inside"`` or ``"illustrative"``.
    action: str | None = None
    #: The wrapper start tags for ``inside``, the reason for ``illustrative``.
    argument: str = ""


def _markdown_files(repo_root: Path) -> list[Path]:
    files = [
        path
        for path in (repo_root / DOC_ROOT).rglob("*.md")
        if not _SKIP_DIRS.intersection(path.relative_to(repo_root).parts)
    ]
    files.extend(repo_root / name for name in DOC_FILES if (repo_root / name).is_file())
    return sorted(set(files))


def _directive_for(lines: list[str], fence_index: int) -> tuple[str, str] | None:
    index = fence_index - 1
    while index >= 0 and not lines[index].strip():
        index -= 1
    if index < 0:
        return None
    match = _DIRECTIVE_RE.search(lines[index])
    if not match:
        return None
    return match.group("action").lower(), match.group("rest").strip()


def _parse_directive(
    unit_id: str, directive: tuple[str, str] | None
) -> tuple[str | None, str]:
    if directive is None:
        return None, ""
    action, rest = directive
    if action == "inside":
        if not _START_TAG_RE.search(rest) or _START_TAG_RE.sub("", rest).strip():
            raise DirectiveError(
                f"{unit_id}: 'loft-xml: inside' must name the wrapper as start "
                "tags only, as in <!-- loft-xml: inside <simulation_config> -->"
            )
        return "inside", rest
    if action == "illustrative":
        reason = rest.lstrip("-–—:").strip()
        if len(reason) < 10:
            raise DirectiveError(
                f"{unit_id}: 'loft-xml: illustrative' needs a reason, as in "
                "<!-- loft-xml: illustrative - OpenStreetMap data, no LOFT schema -->"
            )
        return "illustrative", reason
    raise DirectiveError(
        f"{unit_id}: unknown directive 'loft-xml: {action}'; use 'inside' or "
        "'illustrative'"
    )


def discover(repo_root: Path = REPO_ROOT) -> list[XmlBlock]:
    """Every ```xml block under ``doc/`` and in ``README.md``, in file order."""
    blocks = []
    for path in _markdown_files(repo_root):
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        relative = path.relative_to(repo_root).as_posix()
        for language, body, fence_line, fence_index in runner._iter_fenced_blocks(text):
            if language != "xml":
                continue
            unit_id = f"{relative}:{fence_line}"
            action, argument = _parse_directive(
                unit_id, _directive_for(lines, fence_index)
            )
            blocks.append(XmlBlock(unit_id, body, action, argument))
    return blocks


def document_for(block: XmlBlock) -> tuple[str | None, ET.Element]:
    """The schema file that covers the block, and the element to validate."""
    text = block.body
    if block.action == "inside":
        tags = _START_TAG_RE.findall(block.argument)
        text = _DECLARATION_RE.sub("", text, count=1)
        opening = "".join(f"<{name}{attributes}>" for name, attributes in tags)
        closing = "".join(f"</{name}>" for name, _attributes in reversed(tags))
        text = f"{opening}\n{text}\n{closing}"
    root = ET.fromstring(text)
    return generate_xsd.ROOT_TO_SCHEMA.get(root.tag), root


_SCHEMA_CACHE: dict = {}


def _schema(name: str):
    xmlschema = pytest.importorskip(
        "xmlschema", reason='install with: pip install -e ".[dev]"'
    )
    if name not in _SCHEMA_CACHE:
        _SCHEMA_CACHE[name] = xmlschema.XMLSchema(str(REPO_ROOT / "schema" / name))
    return _SCHEMA_CACHE[name]


def validation_errors(block: XmlBlock) -> list[str]:
    """Why the block fails, or an empty list."""
    try:
        name, root = document_for(block)
    except ET.ParseError as exc:
        return [f"not well-formed XML: {exc}. {_HOW_TO_MARK}"]
    if name is None:
        return [f"no LOFT schema has the root <{root.tag}>. {_HOW_TO_MARK}"]
    return [f"schema/{name}: {error}" for error in _schema(name).iter_errors(root)]


_BLOCKS = discover()
_VALIDATED = [block for block in _BLOCKS if block.action != "illustrative"]
_ILLUSTRATIVE = [block for block in _BLOCKS if block.action == "illustrative"]


# ---------------------------------------------------------------------------
# The real thing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "block", _VALIDATED, ids=[block.unit_id for block in _VALIDATED]
)
def test_documentation_xml_block_validates_against_its_schema(block):
    errors = validation_errors(block)
    shown = "\n\n".join(error[:1500] for error in errors[:3])
    assert not errors, f"{block.unit_id}: {len(errors)} problem(s)\n{shown}"


# ---------------------------------------------------------------------------
# Guarding the guard
# ---------------------------------------------------------------------------


def test_there_are_xml_blocks_to_validate():
    """A discovery bug that silently found nothing would pass every test."""
    assert len(_VALIDATED) >= 20, [block.unit_id for block in _VALIDATED]
    # Skipping is the exception: most examples must actually be checked.
    assert len(_ILLUSTRATIVE) <= len(_VALIDATED) // 4, [
        block.unit_id for block in _ILLUSTRATIVE
    ]


def test_every_schema_is_exercised_by_the_documentation():
    pytest.importorskip("xmlschema")
    used = {
        document_for(block)[0] for block in _VALIDATED if not validation_errors(block)
    }
    assert set(generate_xsd.ROOT_TO_SCHEMA.values()) <= used, used


def test_a_block_the_schema_rejects_fails():
    """The point of the whole file: a wrong example must not pass."""
    pytest.importorskip("xmlschema")
    value_as_text = XmlBlock(
        "synthetic:1",
        "<simulation_config><time><step>0.2</step></time></simulation_config>",
    )
    unknown_key = XmlBlock(
        "synthetic:2",
        '<time><step value="0.2"/><stepp value="1"/></time>',
        "inside",
        "<simulation_config>",
    )
    assert validation_errors(value_as_text)
    assert validation_errors(unknown_key)


def test_a_fragment_is_validated_inside_its_wrapper():
    pytest.importorskip("xmlschema")
    fragment = '<flow flow_id="f0" route="r0" arrival_rate_per_hour="60"/>'
    wrapped = XmlBlock("synthetic:1", fragment, "inside", "<demand_config><flows>")
    assert validation_errors(wrapped) == []
    assert document_for(wrapped)[1].tag == "demand_config"

    bare = XmlBlock("synthetic:2", fragment)
    (problem,) = validation_errors(bare)
    assert "no LOFT schema has the root <flow>" in problem


def test_a_wrapper_can_carry_required_attributes():
    pytest.importorskip("xmlschema")
    tactical = '<tactical><defaults corridor_model="idm"/></tactical>'
    without = XmlBlock("synthetic:1", tactical, "inside", "<operation_strategy>")
    with_ids = XmlBlock(
        "synthetic:2",
        tactical,
        "inside",
        '<operation_strategy strategy_id="doc" schema_version="2.0">',
    )
    assert validation_errors(without), "strategy_id and schema_version are required"
    assert validation_errors(with_ids) == []


def test_an_xml_declaration_inside_a_wrapper_is_dropped():
    pytest.importorskip("xmlschema")
    block = XmlBlock(
        "synthetic:1",
        '<?xml version="1.0" encoding="utf-8"?>\n<time><step value="0.2"/></time>',
        "inside",
        "<simulation_config>",
    )
    assert validation_errors(block) == []


def test_directive_grammar():
    lines = [
        "<!-- loft-xml: inside <demand_config><flows> -->",
        "```xml",
        "<!-- loft-xml: illustrative - OpenStreetMap data, no LOFT schema -->",
        "",
        "```xml",
        "plain text",
        "```xml",
    ]
    assert _directive_for(lines, 1) == ("inside", "<demand_config><flows>")
    assert _directive_for(lines, 4) == (
        "illustrative",
        "- OpenStreetMap data, no LOFT schema",
    )
    assert _directive_for(lines, 6) is None
    assert _parse_directive("x", ("inside", "<demand_config><flows>")) == (
        "inside",
        "<demand_config><flows>",
    )
    assert _parse_directive(
        "x", ("illustrative", "- OpenStreetMap data, no LOFT schema")
    ) == ("illustrative", "OpenStreetMap data, no LOFT schema")


@pytest.mark.parametrize(
    "directive, message",
    [
        ("<!-- loft-xml: illustrative -->", "needs a reason"),
        ("<!-- loft-xml: inside -->", "start tags only"),
        ("<!-- loft-xml: inside simulation_config -->", "start tags only"),
        ("<!-- loft-xml: skip - not a loft-xml action -->", "unknown directive"),
    ],
)
def test_a_malformed_directive_is_rejected(tmp_path, directive, message):
    doc_root = tmp_path / DOC_ROOT
    doc_root.mkdir()
    (doc_root / "bad.md").write_text(
        f"{directive}\n```xml\n<osm/>\n```\n", encoding="utf-8"
    )
    with pytest.raises(DirectiveError, match=message):
        discover(tmp_path)


def test_every_illustrative_block_states_a_reason():
    for block in _ILLUSTRATIVE:
        assert len(block.argument) >= 10, (block.unit_id, block.argument)
