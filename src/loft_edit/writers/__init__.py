"""The scenario-file writers: ONE writer per artifact.

- :mod:`loft_edit.writers.demand`      ``config/demand_config.xml``
- :mod:`loft_edit.writers.additional`  ``config/additional.xml``
- :mod:`loft_edit.writers.sim_config`  ``config/simulation_config.xml`` and
  ``config/operation_strategy.xml``
- :mod:`loft_edit.writers.package`     the exported scenario package
- :mod:`loft_edit.writers.scenario`    ``init-scenario`` and ``import-osm``

The JOSM plugin, the sample builder and the tests all go through these; the
demo used to emit its own XML and the three copies drifted.
"""

from loft_edit.writers.additional import read_corridor_overrides, write_additional_config
from loft_edit.writers.demand import (
    DEMAND_OPTION_KEYS,
    DEMAND_RESERVED_KEYS,
    is_legacy_auto_id,
    load_node_id_resolver,
    load_route_resolver,
    normalize_demand_tag_key,
    parse_demand_entry_options,
    read_vehicle_types,
    resolve_demand_endpoint,
    resolve_demand_entry,
    resolve_route_demand_entry,
    write_demand_config,
)
from loft_edit.writers.package import export_package, write_manifest
from loft_edit.writers.scenario import (
    create_template,
    default_sample_network,
    import_osm,
    init_scenario,
    stamp_default_tags,
)
from loft_edit.writers.sim_config import (
    OUTPUT_SECTION_DEFAULTS,
    default_background_osm_for_network,
    output_file_name,
    write_simulation_config,
)

__all__ = [
    "DEMAND_OPTION_KEYS",
    "DEMAND_RESERVED_KEYS",
    "OUTPUT_SECTION_DEFAULTS",
    "create_template",
    "default_background_osm_for_network",
    "default_sample_network",
    "export_package",
    "import_osm",
    "init_scenario",
    "is_legacy_auto_id",
    "load_node_id_resolver",
    "load_route_resolver",
    "normalize_demand_tag_key",
    "output_file_name",
    "parse_demand_entry_options",
    "read_corridor_overrides",
    "read_vehicle_types",
    "resolve_demand_endpoint",
    "resolve_demand_entry",
    "resolve_route_demand_entry",
    "stamp_default_tags",
    "write_additional_config",
    "write_demand_config",
    "write_manifest",
    "write_simulation_config",
]
