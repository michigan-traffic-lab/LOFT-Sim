"""Dynamic, hierarchical runtime view of the active simulation config.

The loader owns the canonical nested configuration schema.  Runtime code reads
the same hierarchy through ``settings.active``; no flattened compatibility
constants are exported.  ``active`` is a stable proxy, so importing the module
once remains safe when :func:`activate_simulation_config` selects another file
later in the same process.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from copy import deepcopy
import os
from typing import Any

from loft.config.loader import (
    config_dir_for_path,
    get_vehicle_types,
    load_simulation_config,
    resolve_path,
)
from loft.models import VEHICLE_PROFILES, normalize_vehicle_type, register_vehicle_types
from loft.models.vehicle import reset_vehicle_profiles, restore_vehicle_profiles


class SettingsNode(Mapping[str, Any]):
    """Read-only attribute and mapping view over one configuration section."""

    __slots__ = ("_values",)

    def __init__(self, values: Mapping[str, Any]):
        object.__setattr__(
            self,
            "_values",
            {str(key): _freeze(value) for key, value in values.items()},
        )

    def __getattr__(self, name: str) -> Any:
        try:
            return self._values[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("runtime settings are read-only; activate a config file instead")

    def __getitem__(self, key: str) -> Any:
        return self._values[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __repr__(self) -> str:
        return f"SettingsNode({self._values!r})"

    def as_dict(self) -> dict[str, Any]:
        """Return a detached mutable representation for diagnostics/tests."""
        return {key: _thaw(value) for key, value in self._values.items()}


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return SettingsNode(value)
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_freeze(item) for item in value)
    return value


def _thaw(value: Any) -> Any:
    if isinstance(value, SettingsNode):
        return value.as_dict()
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


class RuntimeSettings(Mapping[str, Any]):
    """Stable proxy whose root is atomically replaced after successful load."""

    __slots__ = ("_root",)

    def __init__(self) -> None:
        object.__setattr__(self, "_root", SettingsNode({}))

    def _replace(self, root: SettingsNode) -> None:
        object.__setattr__(self, "_root", root)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._root, name)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("runtime settings are read-only; activate a config file instead")

    def __getitem__(self, key: str) -> Any:
        return self._root[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._root)

    def __len__(self) -> int:
        return len(self._root)

    def __repr__(self) -> str:
        return f"RuntimeSettings({self._root!r})"

    def as_dict(self) -> dict[str, Any]:
        return self._root.as_dict()


def _load_runtime_tree(path: str | None = None) -> SettingsNode:
    simulation = load_simulation_config(path)
    # The vehicle registry is rebuilt for this scenario below. Keep the
    # current one so a scenario that fails to load leaves the registry as it
    # found it, the same all-or-nothing contract activation has for settings.
    previous_profiles = deepcopy(dict(VEHICLE_PROFILES))
    try:
        return _build_runtime_tree(simulation, path)
    except BaseException:
        restore_vehicle_profiles(previous_profiles)
        raise


def _build_runtime_tree(simulation: dict, path: str | None) -> SettingsNode:
    config_base_dir = config_dir_for_path(path)

    # A scenario's vehicle types are the built-ins plus ITS OWN <vType> rows.
    # The registry is process-global and register_vehicle_types merges onto
    # whatever is registered, so without this reset an override from a
    # scenario loaded earlier in the process (an ACI session, a notebook)
    # stayed in force for every later one. In place, so every alias of
    # VEHICLE_PROFILES sees it.
    reset_vehicle_profiles()

    # User-defined vehicle types live in the demand configuration, beside the
    # flows that reference them by name. They must be registered before
    # anything normalizes a vehicle_type reference.
    demand_file = str(simulation["input"].get("demand_file", "") or "").strip()
    if demand_file:
        resolved_demand = resolve_path(demand_file, base_dir=config_base_dir)
        # With no scenario selected (``path`` is None) the inputs are those of
        # the repository's default scenario. A copy installed from a wheel has
        # no ``example/`` folder, and importing the package must still work
        # there: the built-in vehicle types are then the whole registry, and a
        # run needs ``-c/--config``.
        if path is not None or os.path.exists(resolved_demand):
            register_vehicle_types(
                get_vehicle_types(resolved_demand), source=resolved_demand
            )

    # Preserve the loader's canonical hierarchy while applying the few
    # runtime normalizations previously hidden in flattened constants.
    runtime = deepcopy(simulation)
    runtime["vehicle"]["vehicle_type"] = normalize_vehicle_type(
        runtime["vehicle"].get("vehicle_type", "hybrid")
    )
    from loft.config.operation_strategy import resolve_operation_strategy_configs

    strategic, tactical, contingency = resolve_operation_strategy_configs(
        simulation,
        config_base_dir=config_base_dir,
    )
    # These are effective runtime views, not sections accepted in the
    # simulation-config input.  Their source remains operation_strategy.xml.
    runtime["strategic_planning"] = strategic
    runtime["tactical"] = tactical
    runtime["contingency"] = contingency
    return SettingsNode(runtime)


def load_settings(path: str | None = None) -> RuntimeSettings:
    """Load *path* into a standalone runtime view WITHOUT activating it.

    The configuration CONTENT was already centralised (one loader, one nested
    schema, closed-world validation); the remaining problem was that it could
    only be REACHED through the process-global ``active`` proxy, so two
    simulations in one process necessarily shared one configuration and the
    second one built silently redefined the first one's settings. Components
    that take an explicit ``settings`` argument (``AirspaceSimulation``, the
    policy and scheduler constructors) accept a view built here, which is what
    makes differently-configured instances able to coexist.

    Caveat, deliberately not papered over: vehicle-type REGISTRATION is a
    process-global registry (:func:`loft.models.register_vehicle_types`), so
    loading a view still sets the global registry to that scenario's vehicle
    types (the built-ins plus its own ``<vType>`` rows). Two views may
    therefore disagree about which type is selected but not about which types
    exist: the last scenario loaded decides.
    """
    resolved = resolve_path(path) if path else None
    view = RuntimeSettings()
    view._replace(_load_runtime_tree(resolved))
    return view


def activate_simulation_config(path: str | None = None) -> RuntimeSettings:
    """Atomically activate *path* and return the hierarchical runtime view."""
    resolved = resolve_path(path) if path else None
    replacement = _load_runtime_tree(resolved)
    active._replace(replacement)
    if resolved:
        os.environ["LOFT_SIM_CONFIG"] = resolved
    else:
        os.environ.pop("LOFT_SIM_CONFIG", None)
    return active


def apply_derived_uncertainty(uncertainty_cfg: Mapping[str, Any]) -> RuntimeSettings:
    """Install an effective uncertainty section into the active settings.

    Used by session bootstrap after deriving support conditions from the
    additional-config CNS site sections: derivation needs the loaded
    network, so it happens after :func:`activate_simulation_config`. The
    caller is responsible for precedence (user-explicit config keys win over
    derived values); this function only replaces the section atomically.
    """
    tree = active.as_dict()
    tree["uncertainty"] = deepcopy(dict(uncertainty_cfg))
    active._replace(SettingsNode(tree))
    return active


# Importing this module must not touch the filesystem. It used to call
# ``ensure_default_config_files()`` here, which writes XML into the default
# scenario's config directory -- a path that resolves inside ``site-packages``
# once the package is installed, so ``import loft`` either mutated the
# installation or raised on a read-only one. The files it would write are all
# tracked in the repository; materialising them is an explicit verb now.
active = RuntimeSettings()
active._replace(_load_runtime_tree(os.environ.get("LOFT_SIM_CONFIG")))


__all__ = [
    "RuntimeSettings",
    "SettingsNode",
    "active",
    "activate_simulation_config",
    "apply_derived_uncertainty",
    "load_settings",
]
