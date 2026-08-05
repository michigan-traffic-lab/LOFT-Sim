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
    INPUT_FILE_LIST_SEPARATOR,
    load_additional_config,
    split_input_file_list,
    load_simulation_config,
    resolve_path,
)
from loft.models import normalize_vehicle_type, register_vehicle_types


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
    config_base_dir = config_dir_for_path(path)

    # User-defined vehicle types live in the additional configuration, the one
    # canonical place for scenario-level additions. They must be registered
    # before anything normalizes a vehicle_type reference.
    # input.additional_file is one file or a comma-separated list of them, so it
    # is resolved per file rather than as a single path.
    additional_files = split_input_file_list(simulation["input"].get("additional_file", ""))
    if additional_files:
        resolved_files = [
            resolve_path(name, base_dir=config_base_dir) for name in additional_files
        ]
        register_vehicle_types(
            load_additional_config(
                INPUT_FILE_LIST_SEPARATOR.join(resolved_files)
            ).get("vehicle_types", []),
            source=INPUT_FILE_LIST_SEPARATOR.join(resolved_files),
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
]
