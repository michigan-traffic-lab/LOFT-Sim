# LOFT-Edit Architecture

How the pieces of LOFT-Edit fit together: what runs where, which files a
project consists of, what is generated from what, and the design rules the
code is built around. For contributors; the user manual is at
<https://michigan-traffic-lab.github.io/LOFT-Sim/airspace-editor/>.

## 1. Components and data flow

```text
launchers/*  or  loft-edit-launch
      |
      v
loft_edit.launcher          doctor check, project start screen, runtime/ JOSM
      |                     profile (plugin jar, presets, style, validator, prefs)
      v
JOSM  +  plugin/dist/loft-edit.jar      menus, panels, overlays, validator test
      |
      |  python -m loft_edit <subcommand> ...     (stdout line protocol back)
      v
loft_edit  (src/loft_edit)   writers, validation, geometry, export
      |
      |  import loft          (through loft_edit.contract)
      v
LOFT-Sim                     vocabulary, loader, smoothing kernel, CNS models
      |
      v
project folder               scenario.json, network/*.osm, config/*.xml, export/
```

### The launcher

`loft-edit-launch` (`loft_edit.launcher.entry`) is the one entry point; the
shell wrappers under `launchers/` only find an interpreter and exec it. Before
opening anything it runs `loft-edit doctor --quiet` and stops when the
simulator binding is broken (`--skip-setup-check` overrides, for diagnostics).

| Module | Role |
| --- | --- |
| `launcher/entry` | Argument parsing. The default opens the start screen; `--josm` hands the remaining arguments (`--scenario`, `--network`, `--prepare-only`, `--offline`, `--online`, `--with-imagery`, `--wait`) to `launcher/josm`. |
| `launcher/desktop` | The Tk project start screen: interpreter selection and dependency install, new project (synthetic blank canvas, real-world OSM background with a confirmed bounding box, or the Ann Arbor sample, created under `workspace/`), open project, open in JOSM. Scenario work belongs in JOSM. |
| `launcher/python_envs` | Chooses the interpreter for the editor side: `LOFT_EDIT_PYTHON` (`LOFT_AIRSPACE_PYTHON` as a deprecated fallback), then `runtime/python_environment.json`, then the running interpreter, then common Conda locations and `PATH`. Also discovers environments for the start screen. |
| `launcher/josm` | Finds Java and the JOSM jar (`JOSM_JAR`, `JOSM_HOME`, `JOSM_APP`, common install paths), writes the profile under `runtime/`, and starts JOSM against it. |
| `launcher/plugin_build` | Runs `plugin/build_plugin.py` as a subprocess (it rebuilds only when stale) and stops the launch, naming the build script and the jar path, when the build fails or no jar results. |

The profile under `runtime/` is a complete JOSM preferences set: the plugin
jar copied into the profile's plugin directories, runtime copies of the preset
and style with absolute icon paths, the validator rules and the TagChecker
ignore file registered, `validator.other` enabled so informational findings
reach the Validation Results window, uploads disabled, imagery copied from the
user's own JOSM preferences when present, and the preferences the plugin reads
at startup:

| Preference | Value |
| --- | --- |
| `loft.edit.python` | Interpreter to run `python -m loft_edit` with. |
| `loft.edit.repo` | Root of this checkout; the working directory of every subprocess. |
| `loft.edit.schema` | `runtime/airspace_schema.json`, copied from package data at every launch. |
| `loft.edit.icon` | `runtime/loft-edit-256.png`, the application icon. |
| `loft.edit.with_imagery` | `true` / `false`: add Esri World Imagery when a project opens. |

JOSM is started with `-Djosm.pref`, `-Djosm.userdata` and `-Djosm.cache`
under `runtime/`, `--load-preferences` pointing at the profile, and
`-Djosm.plugins=loft-edit`. The user's own JOSM preferences are only read, for
imagery. By default JOSM's website, data API and cache updates are offline
(`--offline` also blocks certificates and so imagery; `--online` leaves only
the data API offline).

### The plugin

The Java plugin (Java 17, package `org.loftsim.edit`, compiled against JOSM
revision 19481 from `plugin/josm_version.txt`, which `MANIFEST.MF` declares as
`Plugin-Mainversion`) adds to JOSM:

- Four top-level menus: `Workflow Checklist`, `Validation` (`Validate`,
  `Open Validation Report`), `Visualization` (overlay checkboxes
  `Altitude Coloring`, `Demand Flow`, `CNS Infrastructure Coverage`,
  `Smoothing Preview`) and `Configuration` (`Configure Corridor Smoothing`,
  `Write Simulation Config`, `Export Package`).
- Three dockable panels: `Demand Panel`, `Object Schema`, `Locate Object`.
- A left-sidebar `Auto-Split Corridors` button, and an `Open Report` button in
  JOSM's Validation Results window.
- Right-click map items: `Create from LOFT Preset` (one entry per object
  class that fits the selection), `Create Route` over selected corridor ways,
  `Split at Selected Node` and `Combine Ways`.
- A LOFT validator test, `LoftValidationTest`, run on demand (section 5).

The plugin stays thin on purpose. It owns UI state (selection, layers,
undoable commands) and nothing about the vocabulary: it reads
`airspace_schema.json` at run time and keeps no defaults table of its own.
Everything that writes a project file is delegated to Python.

### The Python package

`loft_edit` is both a library and a CLI. `python -m loft_edit <subcommand>`
(equivalently the `loft-edit` console script) exposes:

| Subcommand | Effect |
| --- | --- |
| `validate` | Validate a network (by default the whole scenario around it); `--lines` adds the line protocol, `--html-report` writes the HTML report, `--json` prints the report as JSON. |
| `write-demand` | Write `config/demand_config.xml` from `--od=` / `--route=` entries. |
| `write-additional` | Write `config/additional.xml` (`<network_smoothing>`, keeping existing corridor overrides). |
| `export-smoothing-preview` | Export the smoothed corridor geometry as an `.osm` overlay. |
| `write-sim-config` | Write `config/simulation_config.xml` and its `operation_strategy.xml` sidecar. |
| `export-package` | Create a self-contained scenario package folder. |
| `init-scenario` | Create a new project folder, optionally from the sample or an OSM extract. |
| `import-osm` | Heuristically tag a plain `.osm` as a LOFT airspace skeleton. |
| `doctor` | Verify the simulator binding, the contract names and the generated artifacts; prints `Setup is usable.` on success. |
| `paths`, `profiles`, `self-test` | Print resource paths, print vehicle profiles, run cheap local checks. |

`write-additional --network`, `write-sim-config` and `export-package` also move
any stray CNS site node off the network onto `network/infrastructure.osm`.

| Module | Role |
| --- | --- |
| `cli`, `__main__` | Argument parsing and the subcommands; the flags the plugin uses are a contract with the Java side. |
| `contract` | The import gate for `loft` (section 8). Nothing else imports `loft` directly. |
| `doctor` | `loft-edit doctor`. |
| `paths` | Repository root, `runtime/`, `workspace/`, JOSM resources, package data, the pinned JOSM version. |
| `vocabulary` | The editor's own tables (retired spellings it rewrites on read, CNS device-parameter tables mirroring the simulator, demand key renames) and tables derived from `loft` at import time. Shared by the runtime and the schema generator. |
| `osm` | OSM reading and the way gate, shared by validation and preview. |
| `geometry` | Corridor segmentation and the smoothing preview export, on the simulator's kernel. |
| `infrastructure` | The CNS layer: reading, normalizing site tags, relocating stray sites, support summary. |
| `writers/` | One writer per document: `demand`, `additional`, `sim_config` (with the strategy sidecar), `package`, `scenario` (`init-scenario`, `import-osm`). |
| `validation/` | `tag_level`, `graph_level`, `soft` (LOFT-V-S diagnostics), `scenario` (whole-scenario assembly), `report` (line protocol, text, HTML). |
| `launcher/` | Above. |
| `resources/` | `schema/airspace_schema.json` (generated), `schema/validation_thresholds.json`, icons. |

## 2. Project and scenario file model

A project is a folder. The launcher requires `scenario.json` and
`network/airspace_network.osm`; new projects also receive the config and
infrastructure files.

```text
project/
  scenario.json                 project identity and paths
  network/
    airspace_network.osm        the editable, simulator-facing network
    infrastructure.osm          CNS sites (one node per site)
    <background>.osm            optional geographic context
  config/
    demand_config.xml           <vTypes> and <flows>
    additional.xml              <network_smoothing> and corridor overrides
    simulation_config.xml       inputs, runtime, time, outputs
    operation_strategy.xml      strategic model chosen in Write Simulation Config
  export/                       smoothing preview, validation report, package,
                                simulator outputs (ignored by git)
```

`network/airspace_network.osm` is the one network. The launcher, validator,
smoothing preview, demand tools, overlays, config writer and package exporter
all read the same file. `network/infrastructure.osm` is a second ordinary
`.osm` layer that JOSM opens beside it; `simulation_config.xml` references it
as `input.infrastructure_file` and the simulator reads it directly. The
network carries no infrastructure content and `additional.xml` has no site
sections.

`demand_config.xml`, `additional.xml` and `operation_strategy.xml` are
attribute-style documents: elements nest to group, attributes carry values,
one record is one element, element text is never a value. Demand is one
`<flows>` list of `<flow .../>` rows; each row names its path as either
`origin` + `destination` or `route` (the value of a route relation's
`route_id`), and may carry a `flow_id` (the writer names rows `f0`, `f1`, ...
when absent). Vehicle types the flows reference are `<vType>` rows in the same
document.

`simulation_config.xml` is the deliberate exception: it is LOFT-Sim's
equivalent of a `.sumocfg`, so every setting is its own element with the value
in a `value` attribute. Its `<output>` rows are records named after the
document they write (`summary_output`, ...) with a `file` attribute; the
per-kind window parameters come from the simulator's own export.

Operation strategy beyond the strategic model is out of scope: the editor has
no vocabulary for per-element strategy attributes and does not validate them.
`write-sim-config` writes the strategic model chosen in the dialog plus the
module-level tactical defaults, and `export-package` carries along whatever
`operation_strategy_file` a config references.

## 3. Element identity and the minimal-tagging rule

Each airspace object has exactly one editable semantic ID tag:

| Element | Tag | Minted as |
| --- | --- | --- |
| node (every node type, vertiports included) | `node_id` | `n0`, `n1`, ... |
| corridor way | `corridor_id` | `c0`, `c1`, ... |
| route relation (`type=air_route`) | `route_id` | `r0`, `r1`, ... |
| CNS site node | `node_id` | `site_<n>` |

The semantic ID is the only public identity of an element. Demand configs
(`origin`, `destination`, `route`), the Locate panel, validator messages, the
HTML report and simulator outputs all use it. JOSM's internal numeric IDs stay
private plumbing for `<nd>` and `<member>` references. Users may rename an ID
to something readable; the tags share one uniqueness namespace, which the
validator enforces.

The minimal-tagging rule: creating an object writes the class discriminator
and the schema's required attributes, and nothing else. A vertiport gets
`node_type=vertiport`, a minted `node_id` and `altitude=0`; a corridor gets
`way_type=corridor` and a minted `corridor_id`; a CNS site gets `node_type`,
`node_id`, its model key and `coverage_radius`. Every optional attribute is
left unwritten and the simulator supplies its default at load time. A value
the user sets is written even when it equals the default, because an OSM tag
carries no "explicitly set" bit. The full contract is in
[`airspace_tag_schema.md`](airspace_tag_schema.md).

What makes this safe is the `Object Schema` panel. It follows the selection and
lists the complete attribute set of the selected object's class, read from
`airspace_schema.json`, with each row marked `required`, `set by you` or
`simulator default` (not in the file; the grey italic value is what the
simulator will use). Editing a row writes the tag as an undoable command;
blanking a row deletes it. Writers follow the same rule: they canonicalize and
prune, and never fill a default in.

Normalization happens on tag change. Applying a corridor preset stamps the
missing `corridor_id` and `way_type` and gives every node on the way its
missing `node_type`, `node_id` and `altitude`; changing a CNS site's
`node_type` or model key prunes the parameters of models no longer in force.
`Auto-Split Corridors` is a separate, explicit operation: it splits corridor
ways at shared nodes, intersections, diverging points, vertiports and
contingency landing sites, keeps the original `corridor_id` on the first
segment and mints new IDs for the rest, with JOSM's split command keeping
route members in order. Validation never rewrites the network.

## 4. The generated-artifact pipeline

The simulator is the single source of the vocabulary. Three editor artifacts
are derived from it by `dev-tools/generate_schema.py` and committed:

```text
loft (LOFT-Sim)  +  loft_edit.vocabulary
  osm_schema, config defaults, output window keys, retired-name
  registries, CNS site models
      |
      v  dev-tools/generate_schema.py
      |
      +--> src/loft_edit/resources/schema/airspace_schema.json
      |        read at run time by the plugin (Object Schema panel, forms,
      |        site normalizer) and by the Python writers and validator
      |
      +--> josm/presets/loft_airspace_presets.xml
      |        the JOSM tagging preset: object palette, per-field units,
      |        [unset = X] hints
      |
      +--> josm/validator/loft_airspace.ignoretags.cfg
               JOSM TagChecker ignore file, derived from the preset text so
               every free-text and multi-select key the presets declare is
               exempt from JOSM's "Presets do not contain property" findings
               (combo and check keys stay checked)
```

Each attribute the generator emits declares a `type` (from how the simulator
parses it) and a `unit`; the generator refuses an attribute that lacks
either, and it audits its descriptions against the vocabulary the simulator
still exposes. The three files are committed because the plugin and JOSM load
them from disk and a fresh clone must open the editor without running the
generator. The cost is drift, so `--check` regenerates in memory and compares
(`loft-edit doctor` and CI both run it); a difference means a hand edit or an
unregenerated simulator change, and both are rejected.

`examples/sample_demo` is generated the same way, by
`dev-tools/build_sample_demo.py`, which supplies content only and calls the
real editor writers for every config file. Regenerating it must be a no-op,
and CI checks that too. `tests/conftest.py` additionally hashes every file
under `examples/` and `tests/fixtures/` before and after a run and fails the
session if any changed.

`validation_thresholds.json` is not generated: it holds the soft-check
thresholds that are the editor's own diagnostics and have no simulator
counterpart.

## 5. Validation design

Each check's level answers one question: would the simulator's loader reject
this?

| Level | JOSM severity | Meaning |
| --- | --- | --- |
| error | Error | The loader rejects the network, or a CNS site would silently do nothing. Fix before export. |
| warning | Warning | Loads, but probably not as intended, or a judgement call. |
| info | Other | A default applying, a loader notice, an automatic split. |

Hard checks are shown in JOSM's own `Validation Results` window.
`Validation > Validate` runs `LoftValidationTest` directly through a JOSM
`ValidationTask`; the test is deliberately not registered with JOSM's global
validator, because JOSM's own tests would inspect the demand mirror layer and
misreport flow attributes as map tags. The plugin also rewires the window's
`Validate` button for LOFT runs. Findings carry the object's semantic ID, so
clicking one selects the element, and a finding with a fix spec can be applied
with JOSM's `Fix` button as an undoable command (`mint_ids` for a missing or
duplicate ID, `remove_tag:<keys>` for a retired or unknown tag).

Soft diagnostics (`LOFT-V-S*`: capacity previews, proximity, geometry notes)
go only to the standalone HTML report, `export/validation/validation_report.html`.
It opens from `Validation > Open Validation Report` or from the `Open Report`
button in the Validation Results window.

The plugin and Python talk over stdout. `python -m loft_edit validate --lines
--html-report <path>` announces the report path, prints the human report, and
then one machine-readable line per finding:

```text
AIRSPACE_VALIDATION_REPORT\t<path>
LOFTMSG\t<level>\t<object>\t<message>[\t<fix>]
```

`<level>` is `error`, `warning` or `info`. `<object>` is a `node_id:`,
`corridor_id:` or `route_id:` token, a comma-separated list of such tokens for a
finding about a pair (`corridor_id:a,corridor_id:b` for LOFT-V-H34 and S19), or
`network` / `scenario` for a finding about the whole input. `<message>` leads
with the check ID (`LOFT-V-H26` and so on); the optional fifth column is the
quick-fix spec. The hard findings come first, then the soft (`LOFT-V-S*`) ones;
the plugin shows the hard ones and counts the soft ones for its single pointer
row. Tabs and newlines inside fields become spaces. The plugin parses only these
two kinds of line and logs the rest, so the Python side may print freely.

Tag-level checks read the OSM directly; loader checks dry-run the simulator's
real loader (`AirspaceNetwork.load_osm`), whose exception is an error and
whose notices are info; graph-level checks report connectivity and isolated
components. Without explicit inputs `validate` checks the whole scenario,
resolved through `config/simulation_config.xml` as the simulator resolves it.
The rule table is on the manual's
[Validation Rules](https://michigan-traffic-lab.github.io/LOFT-Sim/airspace-editor/reference/validation-rules/)
page. The MapCSS rules under `josm/validator/` are few; Python is
authoritative.

## 6. Smoothing preview and the CNS infrastructure layer

The drawn OSM geometry is waypoint-to-waypoint and stays editable. Corridor
smoothing is a derived layer: `Configuration > Configure Corridor Smoothing`
writes the `<network_smoothing .../>` record to `config/additional.xml` and
opens the preview; `Visualization > Smoothing Preview` switches it off and on,
re-exporting `export/smoothing/smoothing_preview.osm` from the current geometry
and config each time. The kernel is the simulator's own
`loft.core.smoothing.smooth_path`, so the preview is the geometry that flies.
`method` (`catmull_rom`, `bspline`, `nurbs`, `chaikin`) and its parameters set
the shape; `resolution` (target spacing in metres) is the one density knob.
For `nurbs`, the node tags `smoothing_weight` and `smoothing_anchor` pull the
curve toward or through a node.

A CNS site is one `<node>` of `network/infrastructure.osm` carrying its
position, `node_id`, `node_type`, model key, `coverage_radius` and any
parameter the user set. `coverage_radius` is required because the simulator's
built-in 0 means "switched off" under `radius_decay` and "no range limit"
under the other models (`LOFT-V-H40` reports its absence). The simulator reads
the layer directly and derives comm/nav/surv support at session start.
`Visualization > CNS Infrastructure Coverage` draws `coverage_radius` filled
and `core_radius` dashed.

## 7. Java plugin package map

`plugin/src/main/java/org/loftsim/edit/`:

| Package | Holds |
| --- | --- |
| (root) | `LoftEditPlugin` (entry point: installs menus, panels, sidebar and popup items, tag synchronizers, the upload guard, startup imagery), `PluginState` (shared mutable state), `HelpLinks` (documentation URLs, the route-creation hint, the panel help-button redirect). |
| `bridge/` | `PythonBridge` (runs `python -m loft_edit <subcommand>` from `loft.edit.repo` with `loft.edit.python`; holds the `loft.edit.*` preference keys and parses the sentinel lines), `NetworkLayers` (which open layer is the network, and its scenario folder), `LayerSnapshots` (saves layers before a subprocess reads them; finds reports and manifests), `DesktopOpener`, `Log`. |
| `menu/` | `Menus` (the four menus and overlay checkmark bookkeeping), `AirspaceAction`, `OverlayToggleAction` (Visualization checkboxes whose state is read from the layer manager), `RoutePopup` (map right-click items), `SidebarButtons`, `StartupImagery`. |
| `menu/actions/` | One class per action: `RunValidationAction`, `OpenValidationReportAction`, `WorkflowChecklistAction`, `ConfigureSmoothingAction`, `WriteSimulationConfigAction`, `ExportPackageAction`, `AutoSplitCorridorsAction`, `EditDemandAction`, and the overlay toggles `AltitudeColoringAction`, `DemandFlowAction`, `CnsInfrastructureCoverageAction`, `SmoothingPreviewAction`. |
| `dialogs/` | `SmoothingOptionsDialog`, `SimConfigDialog`, `WorkflowChecklistDialog`, and the demand tables `DemandMatrixDialog` (OD rows), `RouteDemandDialog` (route rows) with `DemandFormSupport`. |
| `config/` | Form models: `SmoothingOptions` (the `additional.xml` round trip), `SimConfigOptions`, `WorkflowState` (what the checklist reports). |
| `panels/` | The dockable `ToggleDialog`s: `DemandPanel` (select, add, delete a flow), `SchemaPanel` with `SchemaView` / `SchemaRow` (the Object Schema panel), `LocatePanel` with `Locator` (jump to any semantic ID or `flow_id`), `DemandEntryRenderer`. |
| `overlays/` | Derived map layers: `AltitudeColorLayer` (with its colour bar), `DemandFlowLayer` and `CorridorHeatmapStyle`, `CnsCoverageLayer`, `SmoothOverlayLayer` and `SmoothCurve`, managed by `OverlayManager`. |
| `demand/` | The in-memory `Demand (flows)` mirror: `DemandMirrorLayer` and `DemandMirrorService` mirror each flow as a node so JOSM's Tags/Memberships panel can edit it, and every edit is written back through `write-demand`; the layer is never saved. Also `DemandEntry`, `DemandWriter` (the entry grammar), `ProjectLoader`, `LocalUploadGuard`. |
| `schema/` | `AirspaceSchema` (loader for `airspace_schema.json`), `CnsSiteTagSchema` (site normalizer), `SemanticIds` (ID namespace and minting), `TagSynchronizers` (stamping on tag change, shared with validator fixes). |
| `validation/` | `LoftValidationTest`, `MessageEntry` (LOFTMSG line parser), `FindingFixes` (quick-fix commands), `ValidatorDialogIntegration` (`Open Report` button, rewired `Validate` button). |

`plugin/src/test/java/org/loftsim/edit/` holds the headless harnesses
(`NativeValidationHarness`, `DemandMirrorHarness`, `PresetValueProbe`,
`PanelIconHarness`, with `HarnessPaths`) that run against the real JOSM jar
without a window. `NativeValidationHarness` also pins the Validation menu's
entries. `python plugin/build_plugin.py --test` compiles and runs them, and
`tests/test_josm_plugin_runtime.py` drives them from pytest. They are never
packaged into `loft-edit.jar`. UI that needs a booted JOSM window (a
`ToggleDialog` cannot be constructed outside one) is verified by hand.

## 8. The binding and the contract

The editor imports the simulator through one module, `loft_edit.contract`.
Nothing else in the package imports `loft` directly. The gate does two jobs.

It decides which simulator is imported and says so. `import loft` is easy to
satisfy from the wrong place: a stale `pip install -e` registers a finder that
keeps answering for `loft` long after its checkout has been superseded. So the
pin is explicit: `LOFT_SIM_PATH` wins; otherwise the LOFT-Sim repository that
contains this `editor/` folder; with `LOFT_SIM_PATH=installed`, or with neither available,
the installed distribution is accepted as-is. The resolved package is compared
against the pin at import time, and a mismatch is a startup error.

It verifies every name the editor depends on, at import time, as one
actionable message: the strict tag vocabulary (`loft.core.osm_schema`), the
smoothing kernel, the network loader, the CNS site models, the configuration
defaults, the output window keys and the retired-name registries are all
re-exported from here. An editor running against an old `loft` would otherwise
see a needed name as missing, and the natural-looking repair, a local default,
would write files the simulator refuses to load. `loft-edit doctor` runs the
same checks on demand, reports the binding and names the fix.

The same principle governs `dev-tools/check_conventions.py`: it imports the
simulator's retirement registries to confirm that no retired tag is written
or matched in the presets, MapCSS, Python, the Java plugin, schema or
examples, that no key the editor writes carries an SI unit suffix, that CNS dimensions
abbreviate (`comm`, `nav`, `surv`), and that booleans are `true`/`false`. In
the Java plugin (`plugin/src/main/java`) it reads the string literals and the
`put("key", "yes")`-style tag writes, with comments excluded; no harness
checks the plugin's vocabulary, so this scan is what keeps a retired tag out
of it.
