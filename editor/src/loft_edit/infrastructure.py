"""The CNS infrastructure OSM layer (``network/infrastructure.osm``).

A CNS site is a GEOGRAPHIC OBJECT, so its position and its vendor-level device
parameters live together on one element of one file. That file is an ordinary
``.osm`` document - JOSM opens it as a second layer next to the airspace
network - with one ``<node>`` per site carrying

- ``lat``/``lon`` for the position,
- a ``node_id`` tag naming the site,
- a ``node_type`` tag in ``comm_site`` / ``nav_site`` / ``surv_site``
  selecting the support dimension,
- a model key (``comm_model`` / ``nav_model`` / ``surv_model``) selecting the
  propagation model, and
- the device parameters the author actually set
  (``coverage_radius``, ``transmit_power``, ``rtk_baseline_midpoint``, ...).

``airspace_network.osm`` carries ZERO infrastructure content and there is no
join with any other file: the scenario wires the layer up through
``input.infrastructure_file`` and the simulator reads it with
``loft.environment.infrastructure.parse_infrastructure_osm``.

WRITE RULE - the same minimal-authoring contract the airspace network follows.
A site is written with the class discriminator, its model key, the required
parameters and whatever else the author set; an untouched parameter is NOT
written, and the simulator supplies it silently (it reads every device value
as ``_float_tag(tags, key, <built-in>)``, so an absent tag is a default, never
a warning). A value the user DID set is written even when it equals the
default, because an OSM tag carries no "explicitly set" bit.

Nothing here re-stamps a parameter the author deleted: :func:`normalize_site_tags`
only ever removes keys (retired ones, and the block of a model that is not in
force) and never fills one in.

A contingency landing site (``node_type=cont_site``) is NOT a CNS site. It is
an airspace node that happens to end in ``_site``; it belongs on the network
layer and is never relocated here. The predicate is membership in the
simulator's ``INFRASTRUCTURE_SITE_NODE_TYPES``, never a suffix match.
"""

from __future__ import annotations

import contextlib
import io
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from loft_edit.contract import (
    INFRASTRUCTURE_SITE_NODE_TYPES,
    airspace_network_class,
    derive_infrastructure_support,
    load_additional_config,
    load_infrastructure_sites,
)
from loft_edit.osm import bounds_of, tags_of, write_xml_tree
from loft_edit.vocabulary import (
    CNS_RETIRED_SITE_KEYS,
    CNS_SITE_MODEL_KEYS,
    CNS_SITE_MODELS,
    CNS_SITE_NODE_TYPE_RENAMES,
    CNS_SUFFIX_RENAMED_KEYS,
    cns_site_model_for,
    cns_site_parameter_keys,
)

#: File name of the infrastructure layer inside a scenario's ``network/``
#: directory, and the value written to ``input.infrastructure_file``.
INFRASTRUCTURE_FILE_NAME = "infrastructure.osm"

#: The airspace network layer this one sits beside. Named here because the CNS
#: layer takes its ``<bounds>`` from it; see :func:`resolve_layer_bounds`.
NETWORK_FILE_NAME = "airspace_network.osm"

#: Generator string stamped on the layer so JOSM shows where it came from.
GENERATOR = "LOFT-Edit (CNS infrastructure layer)"

#: Structural OSM ids of generated site nodes start here and count DOWN, the
#: JOSM convention for not-yet-uploaded objects. They are structural only; the
#: semantic identity of a site is its ``node_id`` tag.
_FIRST_RAW_ID = -29001


def infrastructure_path_for_network(network_file: Path | str) -> Path:
    """The infrastructure layer that belongs beside *network_file*."""
    return Path(network_file).resolve().parent / INFRASTRUCTURE_FILE_NAME


def canonical_site_node_type(value: object) -> str:
    """Canonical site ``node_type``, or ``""`` when *value* names no site.

    Accepts the retired long spellings (``communication_site`` and friends)
    so a workspace authored before the CNS abbreviation still round-trips.
    """
    text = str(value or "").strip()
    text = CNS_SITE_NODE_TYPE_RENAMES.get(text, text)
    return text if text in INFRASTRUCTURE_SITE_NODE_TYPES else ""


def is_site_node(node: ET.Element) -> bool:
    """Whether *node* is a CNS infrastructure site node.

    Site nodes belong on ``network/infrastructure.osm``; finding one on an
    airspace network layer means it must be relocated, not trimmed.
    """
    return bool(canonical_site_node_type(tags_of(node).get("node_type", "")))


def canonical_site_tags(node_type: str, tags: dict[str, str]) -> dict[str, str]:
    """Normalize one site's tag mapping onto the canonical vocabulary.

    Retired keys are dropped, retired suffixed spellings are renamed (values
    preserved), and anything outside the site's canonical parameter vocabulary
    is skipped. ``node_id``/``node_type`` are carried through.
    """
    canonical_type = canonical_site_node_type(node_type)
    if not canonical_type:
        return {}
    allowed = cns_site_parameter_keys(canonical_type)
    entry: dict[str, str] = {
        "node_id": str(tags.get("node_id", "") or "").strip(),
        "node_type": canonical_type,
    }
    for key in sorted(tags):
        if key in {"node_id", "node_type"} or key in CNS_RETIRED_SITE_KEYS:
            continue
        canonical_key = CNS_SUFFIX_RENAMED_KEYS.get(key, key)
        if canonical_key in CNS_RETIRED_SITE_KEYS:
            continue
        value = str(tags[key]).strip()
        if canonical_key in allowed and canonical_key not in entry and value:
            entry[canonical_key] = value
    return entry


def normalize_site_tags(entry: dict[str, str]) -> dict[str, str]:
    """Bring one site's authored tags onto the canonical form.

    This ONLY removes and canonicalizes; it never fills a parameter in. The
    class discriminator is normalized to its canonical spelling, and the
    parameter block of whichever model is NOT in force is dropped, because a
    stale block from a previous model choice is inert noise the simulator
    would never read.

    Everything else is passed through exactly as authored. That is what makes
    a deleted optional parameter STAY deleted: the older version of this
    function rebuilt the site from the full default set on every write, so
    removing a tag in JOSM was silently undone on the next save. The
    parameters the author did not set are discovered in the preset dialog and
    the Schema panel instead, and the simulator supplies their values.
    """
    node_type = canonical_site_node_type(entry.get("node_type"))
    if not node_type:
        return dict(entry)
    normalized = {
        key: value
        for key, value in entry.items()
        if str(value).strip() and key != "node_type"
    }
    normalized["node_type"] = node_type
    # The model in force is the authored one, or the simulator's own fallback
    # when the key is absent - so the editor prunes against the block the
    # simulator will actually evaluate.
    model_key = CNS_SITE_MODEL_KEYS[node_type]
    selected = cns_site_model_for(node_type, str(normalized.get(model_key, "") or "").strip())
    stale: set[str] = set()
    for name, parameters in CNS_SITE_MODELS[node_type].items():
        if name != selected:
            stale |= set(parameters)
    stale -= set(CNS_SITE_MODELS[node_type][selected])
    for key in stale:
        normalized.pop(key, None)
    return normalized


def _site_records(root: ET.Element) -> list[dict[str, object]]:
    """Canonical site records for every CNS site node in a parsed document."""
    sites: list[dict[str, object]] = []
    for node in root.findall("node"):
        tags = tags_of(node)
        node_type = canonical_site_node_type(tags.get("node_type"))
        if not node_type:
            continue
        entry = canonical_site_tags(node_type, tags)
        sites.append({
            "raw_id": str(node.get("id") or ""),
            "lat": str(node.get("lat") or ""),
            "lon": str(node.get("lon") or ""),
            "node_id": entry.get("node_id", ""),
            "node_type": node_type,
            "tags": entry,
        })
    return sites


def read_infrastructure_layer(path: Path | str | None) -> list[dict[str, object]]:
    """Read the infrastructure layer into canonical site records.

    Returns ``[{"raw_id", "lat", "lon", "node_id", "node_type", "tags"}]`` in
    document order. Missing files read as an empty layer, which is exactly
    what a scenario with no CNS infrastructure looks like.
    """
    if path is None:
        return []
    layer = Path(path)
    if not layer.exists():
        return []
    return _site_records(ET.parse(layer).getroot())


def _site_bounding_box(sites: list[dict[str, object]]) -> dict[str, str] | None:
    lats = [float(site["lat"]) for site in sites if str(site.get("lat") or "").strip()]
    lons = [float(site["lon"]) for site in sites if str(site.get("lon") or "").strip()]
    if not lats or not lons:
        return None
    # A degenerate bounds box (one site) confuses JOSM's zoom-to-layer, so the
    # box is padded to a visible extent.
    pad = 0.002
    return {
        "minlat": f"{min(lats) - pad:.7f}",
        "minlon": f"{min(lons) - pad:.7f}",
        "maxlat": f"{max(lats) + pad:.7f}",
        "maxlon": f"{max(lons) + pad:.7f}",
    }


def resolve_layer_bounds(
    layer: Path,
    sites: list[dict[str, object]],
    explicit: dict[str, str] | None = None,
) -> dict[str, str] | None:
    """The ``<bounds>`` the CNS layer must declare, in order of authority.

    ``<bounds>`` is not decoration. JOSM reads it as the layer's DOWNLOADED
    AREA and hatches everything outside it as "not downloaded", so a layer
    whose box is its own content's bounding box declares the rest of the study
    area to be missing data. With the CNS sites in one corner of a corridor
    network, the two layers then hatch each other out and read as mutually
    exclusive views instead of one overlay - which is exactly what happened.

    The airspace network beside this layer is therefore the authority: the two
    files describe the SAME study area and must claim the same extent.

    1. *explicit* - a caller that knows the extent.
    2. The sibling airspace network's own ``<bounds>``.
    3. Whatever this file already declared. This is what stops the
       canonicalising round-trip from shrinking the box back on the next save:
       recomputing from content is the reflex that caused the problem, so it
       must never be reached while a previous answer exists.
    4. The padded bounding box of the sites, for a layer with no network beside
       it at all.
    """
    if explicit:
        return explicit
    network = bounds_of(layer.resolve().parent / NETWORK_FILE_NAME)
    if network:
        return network
    return bounds_of(layer) or _site_bounding_box(sites)


def write_infrastructure_layer(
    path: Path | str,
    sites: list[dict[str, object]],
    *,
    bounds: dict[str, str] | None = None,
) -> Path:
    """Write ``network/infrastructure.osm`` from canonical site records.

    Each site is written with exactly what it carries after
    :func:`normalize_site_tags` - the discriminator, the model key, the
    required parameters and whatever else the author set. Nothing is filled
    in from the defaults table.

    The layer's ``<bounds>`` comes from :func:`resolve_layer_bounds`, which
    prefers the airspace network's extent over this file's own content.
    """
    layer = Path(path)
    root = ET.Element(
        "osm",
        {"version": "0.6", "generator": GENERATOR, "upload": "false"},
    )
    box = resolve_layer_bounds(layer, sites, bounds)
    if box:
        ET.SubElement(root, "bounds", {**box, "origin": GENERATOR})
    # THE ID ALLOCATOR, and why it reserves before it mints.
    #
    # It used to grow ``used_raw_ids`` as it walked the list, so the set it
    # checked against held only the ids seen SO FAR. A site with no raw_id was
    # therefore free to take an id that a LATER site declares - two nodes with
    # the same id in the written file - and on the next read-and-write the later
    # site's id is now a duplicate, so IT gets minted instead and every
    # subsequent one shifts. That is a counter seeded from mutable state: the
    # output depends on the order the collision happened to be discovered, so
    # regenerating was not a no-op and the ids walked by one each time.
    #
    # Reserving every DECLARED id up front makes the mint deterministic: the ids
    # a build produces are a function of its input alone, so the second run of
    # any run is a byte no-op. Only sites that declare no id are minted, and they
    # are minted in document order from _FIRST_RAW_ID downwards.
    declared_raw_ids = {
        str(site.get("raw_id") or "").strip()
        for site in sites
        if str(site.get("raw_id") or "").strip()
    }
    next_raw_id = _FIRST_RAW_ID
    used_raw_ids: set[str] = set()
    for site in sites:
        raw_id = str(site.get("raw_id") or "").strip()
        if not raw_id or raw_id in used_raw_ids:
            while (
                str(next_raw_id) in used_raw_ids
                or str(next_raw_id) in declared_raw_ids
            ):
                next_raw_id -= 1
            raw_id = str(next_raw_id)
            next_raw_id -= 1
        used_raw_ids.add(raw_id)
        node = ET.SubElement(
            root,
            "node",
            {
                "id": raw_id,
                "action": "modify",
                "visible": "true",
                "lat": str(site.get("lat") or "0"),
                "lon": str(site.get("lon") or "0"),
            },
        )
        tags = normalize_site_tags(dict(site.get("tags") or {}))  # type: ignore[arg-type]
        tags.setdefault("node_id", str(site.get("node_id") or ""))
        tags["node_type"] = str(site.get("node_type") or tags.get("node_type", ""))
        ordered = ["node_id", "node_type"]
        ordered.extend(sorted(key for key in tags if key not in {"node_id", "node_type"}))
        for key in ordered:
            value = str(tags.get(key, "")).strip()
            if value:
                ET.SubElement(node, "tag", {"k": key, "v": value})
    write_xml_tree(ET.ElementTree(root), layer)
    return layer


def ensure_infrastructure_layer(network_file: Path | str) -> Path:
    """Create an empty infrastructure layer beside *network_file* if needed.

    The network is passed explicitly because it may not be named
    :data:`NETWORK_FILE_NAME` - a user can open any .osm as the network layer.
    """
    layer = infrastructure_path_for_network(network_file)
    if not layer.exists():
        write_infrastructure_layer(layer, [], bounds=bounds_of(network_file))
    return layer


def extract_sites_from_network(root: ET.Element) -> list[dict[str, object]]:
    """Harvest CNS site nodes out of a parsed airspace network.

    The network file used to carry minimal site nodes (and, before that, fully
    tagged ones), and a user can still create a site on the wrong layer. Both
    spellings and both tag vocabularies are accepted; the result is canonical
    site records ready for :func:`write_infrastructure_layer`.
    """
    return _site_records(root)


def strip_sites_from_network(root: ET.Element) -> int:
    """Remove every CNS site node from a parsed airspace network.

    The airspace network file carries ZERO infrastructure content. Returns the
    number of removed nodes. Nodes referenced by a way are never removed - a
    site node is never part of a corridor, so this only guards against a
    hand-edited file.
    """
    referenced = {
        str(nd.get("ref"))
        for way in root.findall("way")
        for nd in way.findall("nd")
        if nd.get("ref")
    }
    removed = 0
    for node in list(root.findall("node")):
        if not is_site_node(node):
            continue
        if str(node.get("id") or "") in referenced:
            continue
        root.remove(node)
        removed += 1
    return removed


def merge_site_records(
    existing: list[dict[str, object]],
    updates: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Merge harvested *updates* over *existing* records, keyed by node_id."""
    by_id = {str(site.get("node_id") or ""): dict(site) for site in existing}
    merged: list[dict[str, object]] = []
    seen: set[str] = set()
    for update in updates:
        node_id = str(update.get("node_id") or "")
        base = by_id.get(node_id, {})
        record = dict(base)
        record.update({key: value for key, value in update.items() if key != "tags"})
        tags = dict(base.get("tags") or {})  # type: ignore[arg-type]
        tags.update(dict(update.get("tags") or {}))  # type: ignore[arg-type]
        record["tags"] = tags
        merged.append(record)
        seen.add(node_id)
    for node_id, site in by_id.items():
        if node_id not in seen:
            merged.append(site)
    return merged


# ---------------------------------------------------------------------------
# The scenario's CNS layer, as the writers see it
# ---------------------------------------------------------------------------


def scenario_infrastructure_file(network_file: Path | None) -> Path | None:
    """The infrastructure layer belonging to *network_file*, if it exists."""
    if network_file is None:
        return None
    layer = infrastructure_path_for_network(network_file)
    return layer if layer.exists() else None


def infrastructure_sites(network_file: Path | None) -> list[dict[str, object]]:
    """Canonical CNS site records of the scenario owning *network_file*."""
    return read_infrastructure_layer(scenario_infrastructure_file(network_file))


def sync_infrastructure_layer(network_file: Path) -> Path:
    """Move any CNS site nodes out of the network and into the CNS layer.

    The airspace network file carries ZERO infrastructure content. A site node
    found there is a leftover from the retired single-layer workspaces (or a
    site the user created on the wrong layer): it is harvested with its full
    parameter set, merged into ``network/infrastructure.osm``, and removed
    from the network. The layer is created if it does not exist yet, so every
    scenario has somewhere to author CNS sites.
    """
    network_path = Path(network_file).resolve()
    layer_path = infrastructure_path_for_network(network_path)
    existing = read_infrastructure_layer(layer_path)
    harvested: list[dict[str, object]] = []
    if network_path.exists():
        tree = ET.parse(network_path)
        root = tree.getroot()
        harvested = extract_sites_from_network(root)
        if strip_sites_from_network(root):
            write_xml_tree(tree, network_path)
    if harvested or not layer_path.exists():
        # The network's own <bounds>, passed explicitly because the network
        # layer need not be named airspace_network.osm: the CNS layer never
        # declares a smaller downloaded area than the corridors it belongs to.
        write_infrastructure_layer(
            layer_path,
            merge_site_records(existing, harvested),
            bounds=bounds_of(network_path),
        )
    return layer_path


def derive_support_summary(network_file: Path, additional_file: Path | None) -> dict:
    """Console-only support summary via the simulator's own machinery.

    Loads the real network (loader dry-run), reads the CNS layer through the
    simulator's own infrastructure parser, and runs the simulator's
    ``derive_infrastructure_support``. Returns ``{}`` when there are no usable
    sites or the inputs cannot be processed.
    """
    network_path = Path(network_file).resolve()
    if not network_path.exists():
        return {}
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            network, _buildings, _bounds = airspace_network_class().load_osm(str(network_path))
            corridor_overrides = {}
            if additional_file is not None and Path(additional_file).exists():
                additional_cfg = load_additional_config(
                    str(Path(additional_file).resolve())
                )
                corridor_overrides = additional_cfg.get("corridor_overrides") or {}
            layer = scenario_infrastructure_file(network_path)
            sites_document = load_infrastructure_sites(
                str(layer) if layer else "",
                network,
                corridor_overrides=corridor_overrides,
            )
            return derive_infrastructure_support(sites_document, network)
    except Exception as exc:  # noqa: BLE001 - summary is advisory only
        print(f"Warning: could not derive the CNS support summary: {exc}", file=sys.stderr)
        return {}
