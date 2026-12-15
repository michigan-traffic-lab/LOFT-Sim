"""Single guarded import gate for the loft-sim simulator package.

The editor consumes the simulator's canonical kernels directly — the strict
tag/parse vocabulary (``loft.core.osm_schema``), the corridor smoothing kernel
(``loft.core.smoothing``), the real network loader
(``loft.core.network.AirspaceNetwork``), and the CNS infrastructure-site
models (``loft.environment.infrastructure``, whose site node types are
``comm_site`` / ``nav_site`` / ``surv_site`` and whose CNS dimensions are
``comm`` / ``nav`` / ``surv``) — instead of maintaining forked copies. Editor
modules import that vocabulary through this module so a missing simulator
package fails at startup with one actionable message instead of a raw
traceback per tool.

The gate also decides *which* simulator checkout is imported, and says so out
loud. ``import loft`` is easy to satisfy from the wrong place — a stale
``pip install -e`` registers a ``sys.meta_path`` finder that keeps answering
for ``loft`` long after the checkout it points at has been superseded — and an
editor silently authoring against a superseded tag vocabulary is worse than an
editor that refuses to start. So the pin is explicit (``LOFT_SIM_PATH``, else
a sibling ``LOFT-Sim`` checkout next to this repository) and the resolved
package is verified against it at import time.
"""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

from loft_edit.paths import REPO_ROOT as _REPO_ROOT

#: Environment variable naming the LOFT-Sim checkout the editor must import.
#: Set it to a path to pin that checkout, or to ``installed`` to accept
#: whatever ``loft-sim`` distribution the Python environment provides.
SIMULATOR_PATH_ENV_VAR = "LOFT_SIM_PATH"

_USE_INSTALLED = "installed"

_INSTALL_HINT = (
    "error: the LOFT-Sim simulator package ('loft-sim') is required by the "
    "LOFT-Edit tools but is not importable in this Python environment.\n"
    "Install it from the sibling checkout:\n"
    "  pip install -e ../LOFT-Sim\n"
    "then install this editor:\n"
    "  pip install -e .\n"
    f"or point {SIMULATOR_PATH_ENV_VAR} at a LOFT-Sim checkout.\n"
    "See README.md (Build and installation) for details."
)


def _pinned_simulator_root() -> Path | None:
    """Return the LOFT-Sim checkout this editor is pinned to, if any.

    ``LOFT_SIM_PATH`` wins; otherwise a sibling ``LOFT-Sim`` checkout beside
    this repository is treated as the intended simulator, which is the normal
    "clone both repos side by side" layout. ``None`` means no pin is in force
    and the installed distribution is accepted as-is.
    """
    override = os.environ.get(SIMULATOR_PATH_ENV_VAR, "").strip().strip('"')
    if override:
        if override.lower() == _USE_INSTALLED:
            return None
        root = Path(override).expanduser()
        # Tolerate being pointed at the package rather than the checkout.
        if root.name == "loft" and (root / "__init__.py").is_file():
            root = root.parent
        if not (root / "loft" / "__init__.py").is_file():
            raise SystemExit(
                f"error: {SIMULATOR_PATH_ENV_VAR} is set to\n"
                f"  {root}\n"
                "but no 'loft' package was found there. Point it at a LOFT-Sim "
                f"checkout (the directory containing 'loft/'), or set "
                f"{SIMULATOR_PATH_ENV_VAR}={_USE_INSTALLED} to use the installed "
                "loft-sim distribution instead."
            )
        return root.resolve()
    sibling = _REPO_ROOT.parent / "LOFT-Sim"
    if (sibling / "loft" / "__init__.py").is_file():
        return sibling.resolve()
    return None


#: The LOFT-Sim checkout this process is pinned to, or ``None`` when the editor
#: is running against an installed ``loft-sim`` distribution.
SIMULATOR_ROOT = _pinned_simulator_root()

# Prefer the pinned checkout for the *initial* ``import loft`` only. Once the
# package object exists, its submodules resolve through ``loft.__path__``, so
# the entry is removed again immediately rather than left to shadow top-level
# names the checkout happens to share with this repository ('tests', 'doc').
#
# The entry goes to the front even when it is already on ``sys.path``: what
# matters is beating any *earlier* entry that also holds a 'loft' directory,
# such as a working directory inside an older simulator checkout. Only the copy
# added here is removed afterwards, so a pre-existing entry survives.
_pin_entry = str(SIMULATOR_ROOT) if SIMULATOR_ROOT is not None else None
_added_pin = False
if _pin_entry is not None and "loft" not in sys.modules:
    sys.path.insert(0, _pin_entry)
    _added_pin = True

try:
    import loft
except ImportError as exc:  # pragma: no cover - environment guard
    raise SystemExit(_INSTALL_HINT) from exc
finally:
    if _added_pin:
        try:
            sys.path.remove(_pin_entry)
        except ValueError:  # pragma: no cover - someone else already removed it
            pass


def _resolved_simulator_package() -> Path | None:
    """Filesystem directory the imported ``loft`` package was loaded from."""
    package_file = getattr(loft, "__file__", None)
    if package_file:
        return Path(package_file).resolve().parent
    locations = list(getattr(loft, "__path__", ()) or ())
    return Path(locations[0]).resolve() if locations else None


#: Directory the ``loft`` package actually came from, for diagnostics.
SIMULATOR_PACKAGE = _resolved_simulator_package()

if SIMULATOR_ROOT is not None and SIMULATOR_PACKAGE != SIMULATOR_ROOT / "loft":
    raise SystemExit(
        "error: the LOFT-Edit imported the LOFT-Sim simulator from the "
        "wrong checkout.\n"
        f"  found:    {SIMULATOR_PACKAGE or '<unknown>'}\n"
        f"  expected: {SIMULATOR_ROOT / 'loft'}\n"
        "The editor writes network files against the simulator's tag "
        "vocabulary, so a stale simulator silently produces stale networks.\n"
        "The usual cause is an editable install left pointing at an old "
        "checkout; check it with:\n"
        "  python -m pip show loft-sim\n"
        "Resolve it by one of:\n"
        "  python -m pip uninstall loft-sim\n"
        f"  python -m pip install -e \"{SIMULATOR_ROOT}\"\n"
        f"  set {SIMULATOR_PATH_ENV_VAR} to the checkout the editor should use\n"
        f"  set {SIMULATOR_PATH_ENV_VAR}={_USE_INSTALLED} to accept the "
        "installed distribution"
    )

try:
    from loft.core import osm_schema as _osm_schema  # noqa: F401

    AIRSPACE_WAY_GATE_TAGS = _osm_schema.AIRSPACE_WAY_GATE_TAGS
    CANONICAL_NODE_TYPES = _osm_schema.CANONICAL_NODE_TYPES
    CANONICAL_WAY_TYPES = _osm_schema.CANONICAL_WAY_TYPES
    INFRASTRUCTURE_SITE_NODE_TYPES = _osm_schema.INFRASTRUCTURE_SITE_NODE_TYPES
    LEGACY_GEOMETRY_TAGS = _osm_schema.LEGACY_GEOMETRY_TAGS
    LEGACY_NODE_TYPE_ALIASES = _osm_schema.LEGACY_NODE_TYPE_ALIASES
    LEGACY_OBJECT_ID_TAG = _osm_schema.LEGACY_OBJECT_ID_TAG
    LEGACY_STATIC_TAG_ALIASES = _osm_schema.LEGACY_STATIC_TAG_ALIASES
    OPERATION_STRATEGY_TAGS = _osm_schema.OPERATION_STRATEGY_TAGS
    RETIRED_NETWORK_TAGS_BY_KIND = _osm_schema.RETIRED_NETWORK_TAGS_BY_KIND
    SEMANTIC_ID_TAG_BY_KIND = _osm_schema.SEMANTIC_ID_TAG_BY_KIND
    WAY_ALTITUDE_TAGS = _osm_schema.WAY_ALTITUDE_TAGS
    parse_canonical_bool = _osm_schema.parse_canonical_bool
    parse_finite_float = _osm_schema.parse_finite_float
    parse_measurement_m = _osm_schema.parse_measurement_m
    parse_positive_integer = _osm_schema.parse_positive_integer

    ROUTE_RELATION_TYPE = _osm_schema.ROUTE_RELATION_TYPE
    LEGACY_ROUTE_RELATION_TYPE = _osm_schema.LEGACY_ROUTE_RELATION_TYPE
    from loft.core.smoothing import (  # noqa: F401
        APPROXIMATING_METHODS,
        CANONICAL_PARAMETERIZATIONS,
        CANONICAL_SMOOTHING_METHODS,
        DEFAULT_RESOLUTION,
        DEFAULT_TENSION,
        max_plan_curvature,
        smooth_path,
    )
    from loft.core.projection import projection_from_osm_root  # noqa: F401
    from loft.core.infrastructure import (  # noqa: F401
        Corridor as _SimulatorCorridor,
        Node as _SimulatorNode,
        NodeType as _SimulatorNodeType,
    )
    from loft.mission.speed_profile import (  # noqa: F401
        RouteSpeedProfilePlanner as _RouteSpeedProfilePlanner,
    )

    # Bound HERE, inside the guard, although it is a private method.
    #
    # It is the only entry point to the curvature estimate: the public
    # ``plan()`` wants a whole corridor sequence, a vehicle type and the active
    # settings, none of which an authoring-time check has. Resolving the
    # attribute at gate import means an upstream rename surfaces as the gate's
    # "the simulator does not provide the API the editor expects" message
    # instead of as an AttributeError in the middle of a validation run -- and
    # the alternative to reaching for it is a second copy of the estimator on
    # this side, which is the exact defect this binding exists to end (see
    # simulator_curvature_speed_cap_mps below).
    _CURVATURE_SPEED_CAP = _RouteSpeedProfilePlanner._curvature_speed_cap
    from loft.models import (  # noqa: F401
        VEHICLE_PROFILES,
        get_vehicle_profile,
        normalize_vehicle_type,
    )
    from loft.core.arrival import (  # noqa: F401
        ARRIVAL_MODELS,
        normalize_arrival_model,
    )
    from loft.config import loader as _config_loader  # noqa: F401

    DEFAULT_DEMAND_CONFIG = _config_loader.DEFAULT_DEMAND_CONFIG
    DEFAULT_SIMULATION_CONFIG = _config_loader.DEFAULT_SIMULATION_CONFIG
    OUTPUT_KINDS = _config_loader.OUTPUT_KINDS
    load_additional_config = _config_loader.load_additional_config

    # NO getattr FALLBACKS HERE, on purpose.
    #
    # This module is the ONE import gate between the editor and the simulator,
    # and its whole value is that a broken binding fails LOUDLY at import. A
    # ``getattr(loader, "X", <guess>)`` turns that into a silent guess, and the
    # guess is then written into every file the editor emits. That happened:
    # a revision of this file supplied ROUTE_RELATION_TYPE="route" /
    # LEGACY_ROUTE_RELATION_TYPE="air_route" (exactly swapped),
    # INPUT_FILE_LIST_SEPARATOR=os.pathsep (";" on Windows, where the real
    # value is ","), OUTPUT_PATH_KEY="path" (it is "file"), OUTPUT_WINDOW_KEYS
    # keyed "summary"/"fcd" (they are "summary_output"/"fcd_output"), and
    # FLOW_PATH_KEYS naming the RETIRED route_id/route_ids spelling. None of
    # those names had actually gone away -- every one is still exported -- so
    # the fallbacks were never reached by a healthy checkout and were never
    # checked by anything, while the wrong vocabulary spread from here into
    # the schema generator and the writers (then one flat script, now
    # loft_edit.writers) and out into written documents.
    #
    # If an import below fails, the fix is the binding (see the message above),
    # not a default value. A name that genuinely moves upstream is a deliberate
    # edit here, made once, with the real value.
    INPUT_FILE_LIST_SEPARATOR = _config_loader.INPUT_FILE_LIST_SEPARATOR
    OUTPUT_PATH_KEY = _config_loader.OUTPUT_PATH_KEY
    OUTPUT_WINDOW_KEYS = _config_loader.OUTPUT_WINDOW_KEYS
    FLOW_IDENTITY_KEY = _config_loader.FLOW_IDENTITY_KEY
    FLOW_PATH_KEYS = _config_loader.FLOW_PATH_KEYS
    FLOW_ARRIVAL_SOURCE_KEYS = _config_loader.FLOW_ARRIVAL_SOURCE_KEYS
    FLOW_ARRIVAL_CONTROL_KEYS = _config_loader.FLOW_ARRIVAL_CONTROL_KEYS
    FLOW_DEMAND_PARAMETER_KEYS = _config_loader.FLOW_DEMAND_PARAMETER_KEYS
    split_input_file_list = _config_loader.split_input_file_list
    flow_defaults = _config_loader.flow_defaults
    from loft.models.vehicle import BUILTIN_VEHICLE_PROFILES  # noqa: F401
    from loft.environment.infrastructure import (  # noqa: F401
        SITE_NODE_TYPE_DIMENSIONS,
        derive_infrastructure_support,
        load_infrastructure_sites,
        parse_infrastructure_osm,
    )
    try:
        from loft.environment.infrastructure import assemble_infrastructure_sites  # noqa: F401
    except ImportError:
        from loft.environment.infrastructure import load_infrastructure_sites  # noqa: F401
except (ImportError, AttributeError) as exc:  # pragma: no cover - environment guard
    # ``loft`` itself imported, so this is never a missing install - it is a
    # simulator whose API has moved out from under the editor. Report it as
    # such, naming the checkout that was actually imported: the alternative
    # ("install loft-sim") sends the reader off to fix a problem they do not
    # have.
    #
    # AttributeError is caught alongside ImportError because the names above
    # are read as attributes of an already-imported module, so a STALE
    # simulator surfaces as "module 'loft.core.osm_schema' has no attribute
    # ..." rather than as a failed import. That is the single most common way
    # this goes wrong, and it must not escape as a bare traceback: read
    # without this message it looks like the simulator DELETED the name, and
    # the tempting repair - supply a default and carry on - writes a guessed
    # vocabulary into every file the editor emits.
    raise SystemExit(
        "error: the LOFT-Sim simulator imported by the LOFT-Edit does "
        "not provide the API the editor expects.\n"
        f"  imported from: {SIMULATOR_PACKAGE or '<unknown>'}\n"
        f"  missing:       {exc}\n"
        "\n"
        "This almost always means the simulator checkout is OLDER than this "
        "editor, not that the name was removed. The editor and the simulator "
        "share one vocabulary, so the two must move together.\n"
        "\n"
        "Fix it by updating the simulator, not by working around the name:\n"
        f"  cd {SIMULATOR_ROOT or 'path/to/LOFT-Sim'} && git pull\n"
        f"  or point {SIMULATOR_PATH_ENV_VAR} at the checkout that matches "
        "this editor\n"
        "\n"
        "Run 'loft-edit doctor' for the full diagnosis.\n"
        "\n"
        "Do NOT substitute a default value for a name that fails here. The "
        "editor writes these spellings into every document it emits, so a "
        "guess becomes a file the simulator refuses to load."
    ) from exc

if "assemble_infrastructure_sites" not in globals():
    def assemble_infrastructure_sites(additional_cfg: dict, network) -> dict:
        """Adapt the current simulator site loader to the editor import gate."""
        input_cfg = additional_cfg.get("input", {}) if isinstance(additional_cfg, dict) else {}
        infrastructure_file = input_cfg.get("infrastructure_file", "")
        corridor_overrides = (
            additional_cfg.get("corridor_overrides", {})
            if isinstance(additional_cfg, dict)
            else {}
        )
        return load_infrastructure_sites(
            infrastructure_file,
            network,
            corridor_overrides=corridor_overrides,
        )
else:
    # Backward-compatible name for older editor helpers that still ask the
    # import gate for the previous simulator API.
    load_infrastructure_sites = assemble_infrastructure_sites


def is_route_relation(tags) -> bool:
    """Whether an OSM relation's tags make it one of our route relations.

    This mirrors the simulator's own gate, ``tags.get("type") ==
    ROUTE_RELATION_TYPE``, and deliberately nothing else. The editor used to
    spell the gate ``type == "route" or object_type == "route"`` in six places;
    the ``object_type`` half was never a thing the simulator accepted, so a
    relation carrying only ``object_type=route`` read as a route here and was
    invisible to the loader. One predicate, one spelling, imported.
    """
    return tags.get("type") == ROUTE_RELATION_TYPE


# The tags to STAMP onto a newly created network object: the class
# discriminator and nothing else. Everything optional is left out, and the
# simulator supplies it silently at load time.
#
# These used to be the FULL default set, on the reasoning that JOSM's
# Tags/Memberships panel can only show tags that exist, so an object with a
# near-empty tag list reads as "nothing is editable here". The plugin's Schema
# panel now lists every attribute of the selected object - required, optional
# and inherited - straight from the generated airspace_schema.json, so discoverability
# no longer has to be bought by writing values nobody chose.
#
# These mirror the ``creation_defaults`` blocks of the generated schema, and
# tests/test_schema_generation.py (test_python_creation_defaults_match_the_
# generated_schema) asserts they stay equal to it: the generated schema is the
# one table, this is a checked copy for the Python writers.
#
# altitude is not here because it is per-caller: it is required on nodes and
# the writers stamp it explicitly (0 is an authored value, not an omission).
#
# CNS infrastructure site nodes never appear in an airspace network file at
# all: they are geographic objects of their OWN layer,
# `network/infrastructure.osm`, where each site node carries its position, its
# model key and the device parameters the author set (see
# loft_edit/infrastructure.py). Sites follow the SAME minimal rule; their
# creation set lives in the schema's `infrastructure_sites` block.
NODE_TAG_DEFAULTS = {
    "node_type": "waypoint",
}
def _config_default(section: str, key: str) -> object:
    """Read a simulator config default, failing with the mismatch message.

    A renamed config key raises ``KeyError`` rather than ``ImportError``, so it
    would otherwise escape the guard above as a bare traceback at gate import
    — i.e. every editor tool dying with no hint about which simulator it read.
    """
    try:
        return DEFAULT_SIMULATION_CONFIG[section][key]
    except KeyError as exc:  # pragma: no cover - environment guard
        raise SystemExit(
            "error: the LOFT-Sim simulator imported by the LOFT-Edit is "
            f"missing the configuration default '{section}.{key}'.\n"
            f"  imported from: {SIMULATOR_PACKAGE or '<unknown>'}\n"
            "The editor stamps simulator defaults onto new network objects, so "
            "this means the two checkouts are out of step. Update them to "
            f"matching revisions, or point {SIMULATOR_PATH_ENV_VAR} at the "
            "LOFT-Sim checkout that matches this editor."
        ) from exc


WAY_TAG_DEFAULTS = {
    "way_type": CANONICAL_WAY_TYPES[0],
}

# The optional way attributes and the value the simulator uses when they are
# absent. Nothing stamps these: they are here so the one-time migration can
# DROP a legacy tag that merely restates the default, and so the editor can
# report what an unset attribute resolves to.
#
# Configuration keys carry no unit suffix (SI base units are implicit), so the
# lookups below read `cruise_speed` / `geofencing_buffer`, not the retired
# `*_mps` / `*_m` spellings.
WAY_OPTIONAL_SIMULATOR_DEFAULTS = {
    "vehicle_access": "all",
    # vehicle.cruise_speed is the way-type default corridor speed.
    "nominal_speed": _config_default("vehicle", "cruise_speed"),
    "geofencing_buffer": _config_default("separation", "geofencing_buffer"),
}

# The optional node attributes and their unset-value equivalents. Spelled as
# the tag text the schema records, so a comparison against an authored tag is
# a plain string match (1.0, not 1).
NODE_OPTIONAL_SIMULATOR_DEFAULTS = {
    "smoothing_anchor": "false",
    "smoothing_weight": "1.0",
    "pad_count": "1",
}


def default_tag_text(value: object) -> str:
    """Render a default value as the tag text an author would have typed.

    The simulator config stores speeds/distances as floats (``17.0``), but the
    authoring defaults users see in JOSM are written plainly (``17``), so an
    integral float loses its trailing ``.0``.
    """
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def scenario_input_keys() -> tuple[str, ...]:
    """The input files a LOFT-Sim scenario comprises, from the simulator.

    ``DEFAULT_SIMULATION_CONFIG["input"]`` is the loader's own ``<input>``
    section, so this list cannot go stale the way a hand-written one would: a
    simulator that grows a seventh input grows it here too, and the editor's
    scenario validation covers it without a change on this side.

    Order is the loader's, which is also the reading order a human expects
    (network first).
    """
    section = DEFAULT_SIMULATION_CONFIG.get("input")
    if not isinstance(section, dict) or not section:
        raise SystemExit(
            "error: the LOFT-Sim simulator imported by the LOFT-Edit has "
            "no configuration 'input' section, so what a scenario comprises "
            "cannot be derived.\n"
            f"  imported from: {SIMULATOR_PACKAGE or '<unknown>'}"
        )
    return tuple(str(key) for key in section)


#: The one input a scenario cannot do without: the airspace network. Everything
#: else is optional, and an absent optional input is a normal authored state
#: that the validator reports as information rather than as a defect.
REQUIRED_SCENARIO_INPUT = "network_file"

#: The input options the simulator reads as a LIST of files rather than one,
#: SUMO-style (``--additional-files a.add.xml,b.add.xml``).
#:
#: One entry, and it is not a guess. ``loft.config.loader`` is the authority and
#: says so three times: ``validate_simulation_config`` calls
#: ``_validate_referenced_file_list`` on ``input.additional_file`` and
#: ``_validate_referenced_file`` (singular) on every other input;
#: ``unreferenced_optional_config_files`` splits only that option; and
#: ``runner.py`` / ``batch.py`` hand ``additional_file`` -- and nothing else --
#: to ``load_additional_config``, which splits it with
#: :func:`split_input_file_list`.
#:
#: The editor USED to have no such list at all, which is the same statement made
#: silently and wrongly: ``<additional_file value="a.xml, b.xml"/>`` was resolved
#: as ONE path named ``a.xml, b.xml``, which exists nowhere, so a scenario that
#: declared two additional files read as a scenario that declared none -- and the
#: geometry it flies read as authored no matter what the second file enabled.
MULTI_VALUED_SCENARIO_INPUTS = frozenset({"additional_file"})


def scenario_config_document(path) -> str:
    """The scenario's own config document name, as the simulator names it.

    Taken from the loader's module docstring vocabulary rather than typed: the
    document is ``simulation_config.xml`` and the loader is the authority on
    that. Kept as a function so the caller reads it from one place.
    """
    return "simulation_config.xml"


def load_scenario_inputs(scenario_dir) -> dict[str, str]:
    """Resolve a scenario's input files, using the SIMULATOR's own loader.

    ``scenario_dir/config/simulation_config.xml`` is read by
    ``loft.config.loader``, and each ``<input>`` value is resolved by the
    loader's own ``resolve_path`` against the config directory - so the editor
    resolves exactly the files the simulator would open, including the
    ``../network/`` relative form the document uses.

    Returns ``{input_key: absolute path or ""}`` for every key
    :func:`scenario_input_keys` names. An input the document does not set is
    "", and so is one it sets to blank: both mean "the scenario has no such
    file", which is a state the caller must report rather than crash on.

    THAT EQUIVALENCE IS LOAD-BEARING, not incidental. ``runner.py`` and
    ``batch.py`` both gate on ``if additional_file:`` -- an option written
    ``<additional_file value=""/>`` is never opened, so
    the simulator's ``tests/data/case_study`` flies the AUTHORED polyline even though a
    fully populated ``additional.xml`` with ``network_smoothing enabled="true"``
    sits beside its config. Everything the editor predicts about that scenario
    has to be predicted about the authored geometry, so "declared" here means
    declared NON-EMPTY, exactly as the simulator means it. The presence of the
    file on disk is not the signal and must never be used as one.

    A :data:`MULTI_VALUED_SCENARIO_INPUTS` option is resolved file by file and
    rejoined with the loader's own separator, so the value handed back is one
    the simulator's ``load_additional_config`` can split again unchanged.

    When the scenario has no ``simulation_config.xml`` at all, the conventional
    layout is used instead (``network/airspace_network.osm``,
    ``network/infrastructure.osm``, ``config/demand_config.xml``,
    ``config/additional.xml``) - a JOSM project assembled by hand is a real
    case, and the editor's own launcher creates exactly that layout.
    """
    from pathlib import Path as _Path  # noqa: PLC0415

    scenario = _Path(scenario_dir).resolve()
    keys = scenario_input_keys()
    resolved: dict[str, str] = {key: "" for key in keys}
    config_path = scenario / "config" / scenario_config_document(scenario)

    if config_path.is_file():
        from loft.config import loader as _loader  # noqa: PLC0415

        document = _loader.load_simulation_document(str(config_path))
        section = document.get("input") if isinstance(document, dict) else None
        base_dir = str(config_path.parent)
        for key in keys:
            value = str((section or {}).get(key, "") or "").strip()
            if not value:
                continue
            names = (
                split_input_file_list(value)
                if key in MULTI_VALUED_SCENARIO_INPUTS
                else [value]
            )
            # The loader's own resolver, so a "../network/x.osm" resolves the
            # way the simulator resolves it and not the way we would guess.
            resolved[key] = INPUT_FILE_LIST_SEPARATOR.join(
                str(_Path(_loader.resolve_path(name, base_dir=base_dir)).resolve())
                for name in names
            )
        return resolved

    conventional = {
        "network_file": scenario / "network" / "airspace_network.osm",
        "infrastructure_file": scenario / "network" / "infrastructure.osm",
        "demand_file": scenario / "config" / "demand_config.xml",
        "additional_file": scenario / "config" / "additional.xml",
        "operation_strategy_file": scenario / "config" / "operation_strategy.xml",
        "background_osm_file": scenario / "network" / "background.osm",
    }
    for key in keys:
        candidate = conventional.get(key)
        if candidate is not None and candidate.is_file():
            resolved[key] = str(candidate)
    return resolved


def airspace_network_class():
    """Return the simulator's ``AirspaceNetwork`` loader class (lazy import).

    ``loft.core.network`` pulls heavier dependencies (networkx, shapely), so
    it is imported only when a loader dry-run is actually requested.
    """
    try:
        from loft.core.network import AirspaceNetwork
    except ImportError as exc:  # pragma: no cover - environment guard
        raise SystemExit(
            "error: could not import the LOFT-Sim network loader "
            "(loft.core.network).\n"
            f"  imported from: {SIMULATOR_PACKAGE or '<unknown>'}\n"
            f"  import error:  {exc}\n"
            "Its optional dependencies (networkx, shapely) are installed "
            "with the simulator:\n"
            "  pip install -e ../LOFT-Sim"
        ) from exc
    return AirspaceNetwork


def vehicle_max_turn_rate_deg() -> dict[str, float]:
    """The simulator's own ``max_turn_rate`` per vehicle type, in deg/s.

    This is the number the curvature-versus-speed check has to be measured
    against, and it belongs to the simulator: ``RouteSpeedProfilePlanner`` reads
    ``profile["performance"]["max_turn_rate"]`` and caps the planned speed by it,
    so a corridor whose curvature needs more turn rate than the vehicle has is
    one the simulator will fly SLOWER than the authored nominal_speed.

    It used to be a hand-copied table in
    ``loft_edit/resources/schema/validation_thresholds.json``. The values happened to agree, which is
    exactly how such a copy survives long enough to go stale.
    """
    return {
        name: float(profile["performance"]["max_turn_rate"])
        for name, profile in VEHICLE_PROFILES.items()
    }


#: The planner whose curvature estimate the editor reports. Constructed once,
#: with no arguments, because that is how every caller in the simulator
#: constructs it (``runtime/simulation.py``, ``netops/dcb.py``,
#: ``mission/preflight_scheduler.py`` all say ``RouteSpeedProfilePlanner()``),
#: so its sample spacing and 25 m curvature window are the ones a run uses.
_SPEED_PROFILE_PLANNER = _RouteSpeedProfilePlanner()


def _simulator_corridor(points):
    """A real simulator ``Corridor`` over an editor polyline of ``(x, y, z)``.

    The estimator below needs ``length`` and ``get_coords(dist)``, and both are
    parameterised by THREE-dimensional arc length. Handing it the simulator's
    own class rather than a stand-in keeps that parameterisation out of this
    repository: a slanted corridor advanced by 2-D arc length samples different
    points, and on ``tests/fixtures/valid_airspace_network.osm`` the 2-D reading of
    corridor_016 is 5.32 m/s against the simulator's 5.86 m/s (10.4 % high) and
    corridor_015 8.13 against 7.96.

    ``points`` must already be in the simulator's own projected frame -- see
    ``projection_from_osm_root``, which the editor now shares. The editor used
    to project with a ``<bounds>``-anchored frame of its own whose
    metres-per-degree-longitude differs by 4.1e-6 relative on the case-study
    network; small, but it moved the reported cap in the third decimal and
    there is no reason for the editor to hold a second projection.
    """
    nodes = {}
    route_points = []
    for index, point in enumerate(points):
        key = f"p{index}"
        nodes[key] = _SimulatorNode(
            key,
            float(point[0]),
            float(point[1]),
            _SimulatorNodeType.WAYPOINT,
            z=float(point[2]),
        )
        route_points.append({"kind": "node", "node_id": key})
    return _SimulatorCorridor(
        "editor_curvature_probe",
        nodes[route_points[0]["node_id"]],
        nodes[route_points[-1]["node_id"]],
        route_points=route_points,
        node_lookup=nodes,
    )


def simulator_curvature_speed_cap_mps(points, max_turn_rate_deg: float) -> float:
    """The speed the SIMULATOR will cap this corridor to, in m/s.

    Not "a" turn-feasibility estimate -- THE one, computed by
    ``RouteSpeedProfilePlanner._curvature_speed_cap`` itself on the corridor
    geometry the editor is about to hand it. ``inf`` means the planner imposes
    no curvature cap here, which it does for any corridor shorter than twice
    its 25 m window.

    WHY THIS IS A CALL AND NOT A FORMULA. The editor used to pair the planner's
    RELATION (``v = omega / kappa``) with a curvature of its own: a fillet
    radius ``0.5 * min(leg) / tan(theta / 2)`` fitted to each authored corner.
    The relation was right and the curvature was not, so the advice was wrong
    in both directions at once. Measured on
    the simulator's ``tests/data/case_study/network/airspace_network_enriched.osm`` with
    the built-in ``hybrid`` profile (max_turn_rate 14 deg/s):

        corridor                 authored  editor said   simulator caps at
        arterial_corridor_001        30.0  ok                        24.9
        arterial_corridor_002        30.0  ok                        27.7
        corridor_001                 30.0  ok                        21.2
        corridor_002                 30.0  ok                        26.4
        priority_corridor_001        45.0  WARN "near 30.9"          11.1
        priority_corridor_002        45.0  WARN "near 12.4"          10.1

    Four corridors were told they were fine while the simulator flies them 12
    to 30 % below their authored nominal, and priority_corridor_001 -- whose
    number exists precisely to say what to lower ``nominal_speed`` TO -- was
    off by 2.8x, in the optimistic direction.

    The simulator is the reference here. Which curvature is physically the
    better one is a separate open question (its window is a fixed 25 m tied to
    no vehicle's turn dynamics, and disagrees with this project's own exact
    Menger curvature by 0.66x to 1.02x on the shipped smoothed networks). That
    question is the simulator's to settle; the editor's job is to predict what
    the simulator will actually do, so it asks the simulator.

    ``max_turn_rate_deg`` is clamped exactly as ``plan()`` clamps it
    (``max(0.1, ...)``), so a degenerate profile gets the same answer here as
    it would in a run.
    """
    path = [point for point in points]
    if len(path) < 2:
        return float("inf")
    # A non-finite coordinate makes the simulator's Corridor refuse to be
    # built, and this check runs on networks that are BROKEN -- that is the
    # point of it. The loader rejects such a network outright (reported here as
    # LOFT-V-H32 and friends), so there is no planned speed to predict and no
    # reason for a soft diagnostic to be the thing that crashes.
    if not all(math.isfinite(float(value)) for point in path for value in point[:3]):
        return float("inf")
    turn_rate = math.radians(max(0.1, float(max_turn_rate_deg)))
    return float(_CURVATURE_SPEED_CAP(_SPEED_PROFILE_PLANNER, _simulator_corridor(path), turn_rate))


def simulator_plan_curvature(points) -> float:
    """The plan-view curvature (1/m) the simulator's planner measures here.

    Recovered from the one estimator rather than measured a second time: the
    cap is ``omega / kappa`` at every sample and ``omega`` is a common factor,
    so evaluating it at ``omega = 1 rad/s`` returns ``1 / kappa_max`` directly.
    0.0 means the planner found no curvature to cap by.

    This is used ONLY for the radius a finding quotes to the author. The cap
    itself always comes from :func:`simulator_curvature_speed_cap_mps` at the
    real turn rate, so the number the editor promises is bit-for-bit the number
    the planner produces, not a round trip through a radius.
    """
    cap = simulator_curvature_speed_cap_mps(points, math.degrees(1.0))
    if not math.isfinite(cap) or cap <= 0.0:
        return 0.0
    return 1.0 / cap
