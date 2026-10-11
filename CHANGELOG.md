# Changelog

## Unreleased

- **Docs use plain words, and the network pages moved.**
  - The documentation says "editing", "drawn", "set" and "created" where it
    said "authoring" and "authored".
  - Airspace Objects, formerly a Network authoring page, is now
    `/airspace-editor/network-editing/objects/`. The former overview pages
    (`/airspace-editor/network-authoring/` and
    `/airspace-editor/network-editing/`) redirect to it, and Routes and
    Smoothing (under either folder) redirects to Create Routes,
    `/airspace-editor/user-guide/create-routes/`. The redirects keep the
    `#section` part, so a LOFT-Edit help button that opens an old address
    still lands on the right section.
  - Every documentation page now shows its title.

- **Documentation reorganized.**
  - New pages: Glossary, Troubleshooting & FAQ, Upgrading Older Scenarios
    (every retired key, tag and spelling with its replacement) and CNS
    Infrastructure File.
  - The LOFT-Edit manual is grouped into Get started, How-to and Reference.
    The two validation pages are merged into one Validation page, the Object
    Schema panel is described on one page, and new Create a Project and
    Workflow Checklist pages describe the launcher and the checklist dialog.
  - The Simulation section groups its pages under Running simulations and
    Concepts, and the Command Line page lists every `loft-sim run` option in
    one table.
  - Additional Configuration is at `/configuration/additional-config/`.
  - Every old URL redirects to the page that now holds its content; Upgrading
    Older Scenarios lists them.

- **"Drawn" instead of "authored" in messages.** Error and warning messages,
  command-line help and the comments of the shipped example configurations
  say "drawn", "written" or "created" where they said "authored". In
  LOFT-Edit, the soft-check report of `loft-edit validate --json` now gives
  `geometry_mode` as `drawn` where it gave `authored`; update a script that
  compares that value. The paper's results and the golden fingerprints do not
  change.

- **Clearer rejection of bad input.**
  - A `<vType>` row named after an alias of a built-in type (`quad`,
    `multirotor`, `multi_rotor`, `fixedwing`, `passenger_evtol`,
    `hybrid_vtol`, `vtol`, `emergency`) is now a load error. Such a row used
    to change the built-in type for every flow instead of defining a new
    type. Name the row `quadrotor`, `fixed_wing` or `hybrid` to override a
    built-in, or choose another name for a new type.
  - `loft-sim validate` and `schema/simulation_config.xsd` reject a negative
    `time.begin`; they used to accept values down to just above -1 s.
  - `loft-sim run` and `dump-effective-config` report a rejected
    configuration in one line (`batch` does so for `simulation_config.xml`
    itself), such as
    `loft-sim run: error: ... (set LOFT_DEBUG=1 for a traceback)`, and exit
    with status 1 instead of printing a traceback. Set the environment
    variable `LOFT_DEBUG=1` to get the full traceback (see
    `doc/simulation/cli.md`, "Errors").
  - A network element without its `node_id`, `corridor_id` or `route_id` is
    rejected with a message that points at the LOFT-V-H01 Fix in LOFT-Edit
    (Validation > Validate), where the message appears under LOFT-V-H27. It
    used to name the editor's retired Enrich action.

- **ACI and viewer.**
  - `aci.start()` lists under `session_overrides` only the input files the
    caller passed; a network or demand file read from the configuration is
    no longer reported as an override.
  - The browser viewer's tab is titled "LOFT-Sim Viewer" instead of "UAM
    Simulator", from the next viewer release (`ui-v*`) that `loft-sim` pins.

- **The paper's results do not change.** None of these changes touches what
  `experiments/run_ops_mode_comparison.py` runs on `case_study`, and the
  golden fingerprints did not move.

- **Interval outputs stay on their sampling grid in long runs.** The sample
  times used to drift one step late after about 3509 s at the default 0.2 s
  step (earlier at smaller steps): fcd rows landed on x.2 s instead of x.0 s,
  and summary, corridor and element rows on 3540.2 s instead of 3540.0 s. They
  now land on the grid; rows before that point are unchanged. Interval outputs
  also no longer write on every step when `time.begin` is past the first sample
  time. Because `loft-sim batch` reads summary and corridor outputs back,
  `avg_active_mean_speed`, `min_active_mean_speed` and
  `peak_observed_corridor_density_veh_per_km` in `metrics.json` can shift
  slightly for runs longer than about 3509 s.

- **Configuration checks match what the code accepts.**
  - `visualization.color_mode` accepts only `flight_state` or `layer`. Any
    other value used to be accepted and is now a load error, also in
    `loft-sim validate` and the schema, so a config that sets one no longer
    loads.
  - An operation strategy written in the retired element-text form
    (`<model>4d_volume</model>`) still loads with the same values, but prints
    one `RetiredStrategyFormWarning` per file.
  - `operation_strategy.xsd` no longer declares `<metadata>` or a contingency
    `<parameters enabled=...>`, which the loader never accepted.

- **ACI, capacity meter and viewer fixes.**
  - `environment.clearOverride()` lists in `cleared` only the names that had an
    override.
  - After `open(reason=...)` on a junction, vertiport or corridor,
    `getClosure()` and snapshots report that reason instead of an empty one.
  - `node_capacity_per_hour` is honoured under
    `capacity_scope="resource_path"`, as documented; it was ignored there.
    Under `route_bottleneck`, a mapped node that two consecutive corridors
    share now takes one token per departure instead of two.
  - The web viewer no longer reports a port it failed to bind. When the
    requested port was taken, start-up could print a URL that pointed at
    whatever held it; it now waits for the bind and falls back to a free port.

- **The paper's results do not change.** The case-study experiment
  (`experiments/run_ops_mode_comparison.py`) reads only tripinfo and
  safety-metrics outputs; its metrics are identical before and after the three
  changes above, and the golden fingerprints did not move.

- **Vehicle parameters are set only per vehicle type, with `<vType>`.**
  - `simulation_config.xml` no longer accepts the 28 per-vehicle
    `performance.*` and `dynamics.*` keys (`mass`, `battery_capacity`,
    `max_accel`, `max_decel`, `hover_power`, `max_roll` and the rest; the full
    list is in `doc/configuration/upgrading.md`). They never took
    effect: every vehicle type's profile defines each of them and the profile
    always won, so a value set there was loaded and ignored. A configuration
    that sets one now fails to load, and fails `loft-sim validate` and the
    schema, with a message that shows the replacement row for
    `demand_config.xml`, e.g.
    `<vTypes><vType vehicle_type="hybrid" max_accel="3"/></vTypes>`.
    `performance.min_ground_speed` becomes the attribute `min_airspeed`.
  - The scenario-global keys stay, with the same names, defaults and effect:
    `performance.max_climb_rate` and `max_descent_rate` (the vertical rate of
    the strategic vertiport pad-hold estimate), `performance.max_turn_rate`
    (the smoothing curvature warning only), `dynamics.update_rate` and
    `dynamics.gravity`.
  - Loading a scenario now starts from the built-in vehicle types, so a
    `<vType>` override no longer carries over to the next scenario loaded in
    the same process (an ACI session or a notebook). For the same reason, a
    type registered by hand with `register_vehicle_types` or
    `register_vehicle_profile` is gone after the next scenario is activated;
    put it in that scenario's `<vTypes>` instead.
  - `VehiclePerformanceModel` no longer takes `mass=` or `payload=`; neither
    argument ever had an effect.
  - The docs now say that `mass`, `payload`, `inertia_*`,
    `drag_coefficient_*` and `reference_area` do not change motion or energy
    yet, even per type; the vehicle-type override tutorial implied that its
    `mass` override raised energy use, which only `hover_power` does.
  - No shipped configuration set a retired key and the models read the same
    values as before, so the paper's results and the golden fingerprints do
    not change.
  - The `sample_demo` example now overrides the `hybrid` type's
    `hover_power` (3000 W) and `climb_power_coeff` (440) instead of `mass` and
    `payload`, which change neither motion nor energy, so the example shows a
    run effect: the same trajectories at higher energy use. Its golden
    fingerprint was regenerated (energy sums only); the `case_study` and
    `default` fingerprints and the paper's results are unchanged.

- **The browser viewer's source lives in this repository, under `ui/`.** The
  TypeScript/Vite/three.js viewer that `loft-sim run` serves was developed and
  released on its own; its history up to v0.10.0, the build `loft-sim` pins,
  is now imported into `ui/`, with its working docs in `ui/docs/` and its
  development, test and release guide in `ui/README.md`. The project now has
  two parts: LOFT-Sim (simulator and viewer) and LOFT-Edit (editor). Nothing
  changes for users: `loft/telemetry/web_ui_pin.py` still pins the published
  v0.10.0 archive with the same SHA-256 and the same download URL, so a GUI
  run installs exactly the files it did before. CI now builds and unit-tests
  `ui/` on pushes to main and on every pull request.

- **`loft-sim ui build` builds the viewer from source.** In a source checkout
  with Node.js 20.19+ or 22.12+ (Node 22 LTS recommended) it runs `npm ci`
  and `npm run build` in `ui/` and prints the `ui/dist` folder to point
  `LOFT_UI_DIR` at. `--install` instead serves the build in place of the
  pinned release until `loft-sim ui fetch` or a pin change replaces it;
  `loft-sim ui status` labels such an install with its version and source
  commit. `--source DIR` builds the given `ui/` folder (for example
  `--source ../other-checkout/ui`), and `--skip-npm-ci` skips `npm ci`.

- **Viewer releases are cut from this repository with `ui-vX.Y.Z` tags.**
  `.github/workflows/ui-release.yml` checks the tag against `ui/package.json`,
  builds and tests `ui/`, and attaches `loft-ui-vX.Y.Z.tar.gz` and its
  `.sha256` to that tag's GitHub Release. Shipping a release to users is a
  change of the three constants in `web_ui_pin.py` (`WEB_UI_REPO`,
  `WEB_UI_VERSION`, `WEB_UI_SHA256`): the download URL follows the `ui-` tag
  prefix for this repository and keeps its old form for the v0.10.0 pin.
  Plain `v*` tags stay reserved for `loft-sim` package releases.

- **The airspace network editor is LOFT-Edit, at
  `michigan-traffic-lab/LOFT-Edit`.** It is an installable package cloned and
  installed next to this checkout (`loft-edit doctor` checks the binding;
  launchers live in its `launchers/` folder). The README, the installation
  guide, Getting Started, the LOFT-Edit manual and the product page point at
  the new repository.

- **ACI methods were verified one by one against running simulations, and
  the defects found are fixed.** 21 behaviour tests in
  `tests/test_aci_behaviour.py` and `tests/test_aci_behaviour_session.py` pin
  the results. The changes a controller can observe:
  - An `environment.setOverride()` of navigation or communication quality now
    takes precedence over a corridor's infrastructure support, so it works in
    scenarios with an `infrastructure_file`; `getSample()` accepts
    `corridor_id=`.
  - `getETA()` follows the vehicle's speed profile (mean error on the default
    scenario: 5 s, previously about 100 s).
  - Under DCB and the capacity meter, `getScheduledDepartureTime()` returns the
    release time, and a request submitted through ACI joins the meter only at
    its requested time instead of being released early.
  - `getResolvedConfiguration()` reports the overrides passed to `aci.start()`.
  - `hold()` on a vehicle still on the ground keeps it there until `resume()`;
    a vehicle stopped behind a held leader reports an active hold, and
    `getStopped()` no longer flickers during a hold.
  - Corridor occupancy and density are counted live; `corridor.setCapacity()`
    reports whether a strategic model consumes the value.
  - An open-ended closure stays closed through the final step, and automatic
    expiries are not counted as interventions.
  - After a reroute, `route_length_m` and `unimpeded_duration_s` keep the
    corridors already flown; `divert()` logs `vehicle_divert`.
  - The clock stops exactly at the configured end time.

  Three behaviours are documented rather than changed, because changing them
  moves every scenario's outputs and the golden fingerprints: queue time behind
  a held leader is not counted as waiting time, flight-phase labels can switch
  back and forth near a phase boundary, and generated demand depends on the
  run's end time (`doc/aci/lifecycle.md`, "Comparing Runs").

- **Fewer misleading console messages.** A simulation config that declares
  `operation_strategy_file` or `infrastructure_file`, even with an empty value,
  no longer triggers the "exists but is NOT loaded" warning. A mistyped `-c`
  path makes `loft-sim run`, `batch` and `dump-effective-config` print one
  `error:` line and exit 1 instead of a traceback. The headless progress bar
  prints each percentage once, `Generated output files:` lists only files the
  run wrote, and the saturation summary is labelled as informational.

- **Tutorials were run end to end in a clean environment.** Every command in
  Hello World, Configuration Files, Toy Simulation, ACI Runtime Control,
  Getting Started and Example Cases now runs as written, including in Windows
  PowerShell (no line continuations), and the pages state the Python 3.12+
  prerequisite, run times, output locations and expected console messages.

- **Contingency landing sites are accepted as passive airspace-network nodes.**
  The OSM contract and runtime now recognize
  `node_type=cont_site`, including standalone sites with no
  corridor references. They are exposed for visualization but deliberately do
  not participate in OD demand, pad/terminal behavior, or operation/ACI
  control. A standalone site has no routing edges; no rule prevents a future
  corridor from referencing it as passive topology.

- **Randomness goes through one seedable registry of named streams.**
  `loft.core.rng` derives an independent stream per subsystem — `demand`,
  `nav`, `comm`, `onboard`, `surv`, `control` — from the single
  `runtime.random_seed`. Components take their generator as a constructor
  argument (`AirspaceSimulation`, `Drone`, `Preflight4DScheduler`,
  `VehicleEstimator`, `TrafficAwareness`, `SurvService`,
  `CorridorSixDofDynamics`); `loft.core.rng.seed_random_streams(seed)`
  installs the process registry a component built outside a session falls
  back to.

  What this fixes: seeding was a process-global `np.random.seed(seed)` plus
  `random.seed(seed)`, and 47 call sites drew from those two shared streams.
  One shared stream makes every subsystem's numbers a function of how many
  draws every OTHER subsystem happened to take first, so an edit anywhere
  re-realizes the noise everywhere — and the diff that produces is
  indistinguishable, at review time, from a behaviour regression. That is not
  hypothetical: deleting a dead arrival queue that generated departure times
  and then discarded them moved the case-study golden by itself.

  How a stream is derived lives in exactly one place, `RandomStreams`:
  `SeedSequence(entropy=seed, spawn_key=(blake2b(name), role))`. BLAKE2b and
  not `hash()`, because string hashing is salted per interpreter and a
  `hash()`-derived stream would differ between two runs of the same seed. The
  stream vocabulary is closed, so a mistyped name raises instead of quietly
  opening a forty-eighth private stream. The pre-flight booking-order search
  keeps `optimize_seed` as its entropy on purpose — that seed is constant
  across replications so a seed sweep varies the demand and not the search —
  but the derivation it duplicated at two call sites is now one function.

  Both goldens and `DEFAULT_FINGERPRINT` moved, as expected: separating the
  streams re-realizes every variate. No distribution parameter, gating rule or
  call argument changed. At seed 4242 over 600 s the demand realization offers
  39 requests instead of 34; `completed` goes 15 -> 18 (case study) and
  20 -> 22 (defaults showcase).

  `tools/check_conventions.py` RULE-12 stops the pattern regrowing: an
  `np.random.*` access, or a call to a `random` module function, in authored
  simulator source is a violation. A private explicitly seeded
  `random.Random(...)` is not, and `loft/core/rng.py` is exempt because it is
  the facility.

- **Configuration reaches a component by argument, not by global reach-back.**
  `AirspaceSimulation`, `ThresholdClosurePolicy` and `Preflight4DScheduler`
  take a `settings=` argument carrying the runtime configuration view they
  read. `loft.config.settings.load_settings(path)` builds such a view without
  activating it.

  What this fixes: `settings.active` is a process-global proxy, so two
  simulations in one process shared one configuration. The instance fields
  each read at construction were fine, but every value read LATER — the
  scheduler's nominal cruise speed, for one — came from whichever scenario was
  activated last. Two differently-configured simulations compared in one
  process silently compared one configuration against itself. Constructing a
  contingency policy had the same shape: its `evaluate` was already free of
  global state, so the policy looked pure while ten of its thresholds
  defaulted from whatever was activated in the process rather than from what
  its caller asked for.

  `settings.active` remains the fallback when nothing is passed, so every
  existing call site resolves exactly the values it did before. Behaviour is
  unchanged: the two goldens and `DEFAULT_FINGERPRINT` did not move. The
  remaining global reads elsewhere in the codebase are untouched, and RNG
  seeding and draw order are deliberately not part of this change.

  `tools/check_conventions.py` RULE-9 (a clamp on a configured value must
  report) was widened at the same time. It matched the literal spelling
  `settings.active.*`, so the clamps that moved to `settings.contingency.*`
  and `self.settings.vehicle.*` would have escaped it — a rule you can escape
  by renaming the way you reach the value is not enforcing anything. It now
  matches all three spellings; the same two clamps per file are checked before
  and after.

- **Three demand-vocabulary blocks are retired, and vehicle types moved to the
  demand document.** Each was a way for a run to produce numbers nobody
  authored, or a value to be parsed and then ignored.

  `<traffic arrival_rate=>` was an aggregate last resort that fired whenever a
  scenario resolved to no flows — a mistyped `<flows>`, a demand file that
  failed to load, a flow whose origin left the network. The run completed, on
  demand nobody wrote, at a rate the result row then reported back as if it had
  been requested. A scenario with no flows runs empty now, which is what SUMO
  does. A demand file that is NAMED and missing is an error rather than an
  empty document, closing the input half of the same failure. Generating random
  trips to fill an empty network is a separate, explicit step.

  `<demand_defaults>` restated the flow schema's own defaults one layer above
  the rows, so a row's value depended on a block elsewhere in the document. The
  defaults live in `loader.FLOW_ATTRIBUTE_DEFAULTS`; a document that wants a
  different vehicle defines a type and references it.

  `<uncertainty enabled=>` was a master switch over the whole sensing chain.
  Turning it off did not produce a simpler simulation, it produced a different
  one: navigation error, actuator noise, communication latency and packet loss,
  and onboard sensing error all vanished together while every `uncertainty.*`
  value the config still carried was silently ignored. Eight branch sites are
  gone and the code below each runs unconditionally. To study a noiseless
  channel, set the standard deviations to `0.0` by name; each reads
  independently. Behaviour is unchanged — the flag defaulted to true and no
  shipped scenario overrode it, so the goldens did not move.

  **Vehicle types moved from `additional.xml` to `demand_config.xml`**, as
  `<vTypes><vType vehicle_type="..." .../></vTypes>`. A definition and its
  `<flow vehicle_type="...">` reference used to sit in two documents with
  different lifetimes — a scenario may legitimately not load an additional file
  at all. The element name is SUMO's `<vType>`; the identity attribute is not
  SUMO's bare `id`, the same divergence `<route route_id="r0"/>` already makes.
  `example/cases/additional_vehicle_types.xml` is now
  `example/cases/demand_vehicle_type_override.xml`, and
  `example/cases/additional_corridor_overrides.xml` takes over as the second
  file of the shipped multi-file demonstration.

  Every retired spelling is rejected with the replacement named. A demand
  document is closed-world: `<flows>`, `<vTypes>`, and nothing else.

  The two goldens and `DEFAULT_FINGERPRINT` were re-recorded for the `<traffic>`
  removal alone: the simulation built the aggregate fallback queue at
  construction, drawing arrival times from the global `np.random` stream and
  discarding them, so deleting it shifts every later draw (`case_study`
  completed 14 -> 15). No gating decision changed.

- **A route relation is gated by `type=air_route`; `type=route` is rejected.**
  `type=route` is a **public** OpenStreetMap relation type with a defined
  meaning — a real-world transport route (bus, hiking, bicycle, railway) — and
  it requires a `route=<mode>` subtag naming that mode. Our relations are UAM
  corridor sequences, so authoring `type=route` asserted a public type we do not
  satisfy, and JOSM reported it on every route relation the editor generated.

  The value is `air_route`. It is deliberately not `loft_route`: putting a
  product name in a public namespace is the same mistake one level down.
  `air_route` reads as an aerial route, is not taken upstream, and is ours to
  define. `ROUTE_RELATION_TYPE` and `LEGACY_ROUTE_RELATION_TYPE` are new exports
  of `loft.core.osm_schema`, the vocabulary the loader and the one-time
  migration tool both import, so the two cannot disagree about the gate.

  **The retired spelling is rejected, not accepted.** A relation carrying
  `type=route` fails the load with `type=air_route` and
  `scripts/migrate_legacy_network.py` named in the message. There is no alias
  and no warn-and-ignore: a document claiming a public relation type it does not
  meet is wrong input, not an older dialect. Every previously generated network
  must be migrated; the tool rewrites the value, and also materializes the gate
  for a legacy relation that carried only the retired `object_type=route` alias
  with no `type` tag. The migration tool's strict OUTPUT contract is
  canonical-only.

  Only the relation `type` VALUE changes. `route_id` is still the route's
  semantic identity, a flow still references a route as `route=`, `<member>`
  roles are untouched, and no shipped scenario network changed — neither
  `case_study` nor `default` authors a relation, and `example/basemap/` is an
  upstream OSM extract left exactly as downloaded. Both goldens are
  byte-unchanged.

  **RULE-3 now checks retired tag VALUES, not just keys.** The gate kept its key
  and changed its value, so the key-only walk could not have caught the public
  spelling returning to a shipped network — and `type` is exempt from RULE-5
  because the KEY is OSM's own, which meant nothing was watching it at all.
  `_DELETED_OSM_TAG_VALUES` closes that gap.

  **The editor must also declare the relation type in its generated JOSM
  preset.** Measured against the installed jar, the rename alone does not
  silence JOSM. `data/validator/relation.mapcss`'s `relation[type=route][!route]`
  rule ("`route` relation without `route` tag", group "missing tag") does
  disappear with the rename, but the owner's "Relation type is unknown" group is
  a different check: `RelationChecker.RELATION_UNKNOWN`, which fires when no
  loaded preset containing a `<roles>` block matches the relation's tags. The
  editor's generated preset declares `<key key="type" value="route"/>` but has no
  `<roles>` block anywhere, so the finding survives any value. Declaring roles
  on the Route preset item is editor-side work.

- **A `<flow>` row now leads with `flow_id`, and the flow's route reference is
  `route`, not `route_id`.** The editor wrote
  `<flow route_id="r0" flow_id="f0" .../>`, which puts what the row POINTS AT
  before what the row IS. Identity leads: a reader scanning a demand file is
  looking for which flow a row is.

  The naming half matches SUMO exactly. `<route id="r0">` DEFINES a route and
  `<vehicle route="r0">` REFERENCES one, so an attribute that defines an
  identity is `<thing>_id` and an attribute that points at another object is
  named after that object's TYPE with no `_id` suffix. A flow following an
  authored route therefore says `route="r0"` while the route relation itself
  still carries `route_id="r0"`. `route_ids` became `routes` for the same
  reason. Both retired spellings are rejected with the replacement named and the
  principle stated; there is no alias.

  **`FLOW_PATH_KEYS` changed, and the editor consumes it.** The export is now
  `{flow_id, origin, destination, routing_mode, route, routes,
  route_distribution}`, and the one-of path group is `route` XOR
  (`origin` + `destination`). `FLOW_IDENTITY_KEY` is a new export naming the
  attribute that must lead a row. The editor's schema generator builds its flow
  record from these sets and fails generation on disagreement, so its generated
  schema, its JOSM presets, its demand writer's attribute order and its
  validator all move with this.

  Deliberately NOT renamed, each for a recorded reason:

  | Kept | Why |
  | --- | --- |
  | `route_distribution` | A weighted distribution literal (`r1:0.7,r2:0.3`), not a single reference. SUMO calls the same construct a `routeDistribution` |
  | `corridor_overrides`' `<corridor corridor_id="...">` | The row IS ABOUT that corridor, so the reference is the row's own identity — SUMO's `<edgeData id="...">`. RULE-5 forbids the bare `id` SUMO uses there |
  | `element_overrides`' `<element element_id="...">` | Same: the row is about that element |
  | `origin` / `destination` | Already reference spellings; the `_object_id` forms were retired earlier |
  | `flow@vehicle_type` | A vehicle type's identity attribute IS `vehicle_type` (`<vehicle vehicle_type="...">`), and a bare `type` is exactly the drift RULE-5 removed. SUMO would write `type="..."` here, so this is the one place our rule and SUMO's disagree; the conflict is recorded rather than resolved silently |
  | output columns (`tripinfo@route_id`, `fcd@route_id`) | Output documents are the SUMO-output analogue, which uses `id` for the described object and carries no config-style reference vocabulary. RULE-5 already records outputs as a separate vocabulary |
  | the COMPILED demand stream's `route_id` / `route_ids` keys | Runtime objects, not authored records. `route_id` there is the id of the route the flow resolved to, which the runtime, the ACI read model and the output writers already publish. The authored-to-runtime translation happens once, in the flow compiler |

  `tools/check_conventions.py` RULE-11 encodes both halves over every authored
  document: the identity attribute must be the row's FIRST attribute, and an
  `_id`-suffixed reference on a `<flow>` is a violation naming its replacement.
  The loader deliberately does not enforce ORDER — XML attribute order is not
  semantic, and a machine-written file must not be able to become
  unreadable-but-valid — so order is checked on what we author. While adding
  RULE-11, the checker's XML comment stripping was fixed to span multiple lines;
  it was per-line, so a header comment that showed a retired spelling in order to
  name its replacement was reported as using it.

- **`input.additional_file` accepts several files, comma separated, like SUMO's
  `--additional-files`.** One `additional.xml` had to carry every scenario
  addition at once — smoothing, vehicle types and the measured
  `corridor_overrides` table — which is why the shipped ones are long files with
  most of their content commented out. Sections can now live in the files they
  belong to:

      <additional_file value="vehicle_types.xml, smoothing.xml"/>

  SUMO's documentation is explicit that a list option's "files must be divided
  using ','", so that is the separator; whitespace around it is trimmed so a list
  can be written readably. A single filename is unchanged.

  **Merge order** is document order, left to right, as SUMO reads the option.
  **Collision rule:** a collision is an ERROR naming both files, never
  last-one-wins. A SINGLETON section (`<network_smoothing>`) declared in two files
  is rejected, because last-wins silently discards a whole authored block and a
  field-by-field merge is not available either — an unset field in an additional
  document means "take the default", not "keep the other file's value", so merging
  field-wise would invent a configuration neither file describes. A ROW container
  (`<vehicle_types>`, `<corridor_overrides>`) is UNIONED, since splitting rows
  across files is the entire reason to accept several, but two rows claiming the
  same object (the same `vehicle_type`, the same `corridor_id`) are rejected: the
  premise of splitting the list is that the parts describe different objects.
  Repeating a row inside ONE file stays allowed — that is an authored sequence in
  one document, not two files disagreeing. Last-wins was rejected on the grounds
  that it is the specific failure this project keeps paying for: a value that is
  authored, loaded, and then quietly discarded.

  Every failure names the offending file — a parse error, a missing file, and the
  validator, which reports each missing entry of the list separately. With several
  files in play, an error that does not name one is nearly useless. The
  unreferenced-optional-input warning also got sharper: it now checks that the
  file is actually among the listed ones, not merely that the option exists, so
  listing `smoothing.xml` no longer suppresses the warning about an unread
  sibling `additional.xml`.

  `example/cases/config_vehicle_type_override.xml` is the shipped demonstration —
  vehicle types in `additional_vehicle_types.xml`, smoothing in
  `additional_smoothing.xml`, both listed and both measurably applied
  (`total_power` 30415.83 -> 52804.92 W once smoothing joins the merge).

- **The vehicle-type section now ships a worked PARTIAL-OVERRIDE example, the
  complete parameter list is generated into the docs, and an unrecognised
  parameter name is an error instead of being ignored.** The dead
  `vehicle_profiles.json` sidecar is gone from the editor's samples (the
  simulator never had one: `grep -rn "vehicle_profiles\|profile_file" loft/`
  returns nothing, and `vehicle.profile_file` has been in
  `check_conventions.py`'s deleted-field registry since it was retired). Its only
  real content was the ability to define a vehicle type, and that already lives
  in `additional.xml` — but the shipped example of it was a 30-attribute invented
  `heavy_cargo` type, which is not the thing a user usually wants.

  What a user usually wants is to change one parameter of a type that already
  exists, and the loader already supported exactly that — **verified, not
  assumed**: a row naming an existing type overrides only the fields it lists and
  INHERITS every other parameter (`register_vehicle_profile` deep-merges over the
  built-in; `_vehicle_type_record_blocks` only emits the fields the row carries).
  That is the same relationship SUMO's `vType` has with the `vType` it inherits
  from. The two cases are now documented as the two cases they are: overriding an
  existing type requires nothing beyond `vehicle_type`, while defining a NEW type
  has nothing to inherit from and must carry the complete performance and
  dynamics field set, with a missing field named in the error.

  `example/cases/additional_vehicle_types.xml` is the live worked example, and it
  is deliberately two attributes long: it names the built-in `hybrid` — the type
  that actually flies, since both shipped scenarios set
  `demand_defaults vehicle_type="hybrid"` and no flow overrides it — and sets
  `mass="32.0" hover_power="3100.0"`, inheriting the other 29 parameters.
  `example/cases/config_vehicle_type_override.xml` runs it. The override is
  measured rather than asserted: over the same 120 s of traffic (9 vehicles, seed
  2002), `total_power` 26665.83 -> 30415.83 W and `total_energy_consumed`
  1479118.17 -> 1672848.17 J. A test pins that the shipped example stays a
  partial override of a built-in, stays at most two attributes, differs from the
  built-in defaults it overrides, and takes effect when its scenario is loaded —
  the failure mode that keeps recurring here is a value that is parsed and then
  ignored.

  The complete parameter list, with every built-in's default and every unit, is
  now GENERATED from the new frozen `BUILTIN_VEHICLE_PROFILES` snapshot in
  `loft.models.vehicle` into
  `doc/configuration/demand-config.md` (Vehicle types) by the new
  `tools/generate_doc_tables.py` (`--check` is a CI gate and runs in the suite),
  so it cannot drift from the registry. The snapshot exists because
  `VEHICLE_PROFILES` is a mutable process-global that any loaded scenario's
  `<vehicle_types>` row rewrites in place, so "what is registered right now" and
  "what does the built-in `hybrid` weigh" are two different questions and the
  table must ask the second. Because the unit convention keeps SI base
  units out of key names on purpose, the documentation is the only place a reader
  learns them; the generator therefore FAILS when a registry field has no
  declared unit, rather than shipping a blank cell. The two shipped scenarios'
  `additional.xml` comments shrank from the 30-attribute invented type to the
  two-attribute override plus a pointer to that generated table.

  Finally, an attribute on a `<vehicle>` row that is not a profile field is now
  an error naming the attribute. It used to be ignored in silence, which is the
  worst available answer: a typo in a parameter name produced a type that looked
  configured, silently inherited the built-in value for the field the author
  meant to change, and ran without a word.

- **`simulation_config.xml` is now a `.sumocfg`: a section groups, and every
  setting is its own option element carrying a `value` attribute.** The file had
  drifted to one attribute row per section
  (`<input network_file="..." demand_file="..." additional_file="..."/>`), which
  put five unrelated settings on one line, gave a comment nowhere to attach, and
  made every diff a whole-section diff. SUMO's own configuration is written the
  other way — `<configuration><input><net-file value="net.net.xml"/></input>
  </configuration>`, one option per line, sections grouping and nothing more —
  and this file is LOFT-Sim's `.sumocfg`, so it now matches:

      <input>
        <network_file value="../network/airspace_network.osm"/>
        <demand_file value="demand_config.xml"/>
      </input>

  This is a **deliberate, scoped exception** to the project rule that one record
  is one element and its values are that element's own attributes. The exception
  is scoped to this ONE document, because it is the one document that is a small
  set of frequently hand-edited top-level settings; `additional.xml`,
  `demand_config.xml` and `operation_strategy.xml` keep the attribute-row form
  (`<network_smoothing enabled="true" method="catmull_rom"/>` is right as it is).
  The boundary is not enforced by prose: `tools/check_conventions.py` RULE-10
  ENCODES it and fails in both directions — an unconverted section in
  `simulation_config.xml`, or an option-style `<key value="..."/>` leaf leaking
  into any other authored configuration document. RULE-6 was not weakened; the
  value still lives in an attribute, and element text is still rejected
  everywhere.

  The retired spellings are rejected with the replacement, not silently
  accepted: an attribute-row section is rejected with the option spelling of
  every value it carried (`<time begin="5" step="0.5"/>` names
  `<begin value="5"/> <step value="0.5"/>`), a bare `<step/>` is rejected for
  carrying no `value`, and an option with a second attribute is rejected by
  attribute name. Retired top-level keys keep their own messages — the `<legacy>`
  block still names the `archive/paper-reproduction` branch rather than being
  shadowed by a structural complaint. There is no back-compat shim.

- **`<output>` is one element per output KIND, and the element name IS the
  kind.** `<file kind="summary" path="..." interval="60"/>` is gone. SUMO names
  its outputs `--summary-output`, `--fcd-output` and `--tripinfo-output`, so the
  three that correspond took SUMO's own names, and the remaining four follow the
  one rule that produces all seven: **each kind is named after the root tag of
  the document it writes** (`loft/output/writers.py` already emitted
  `<summary_output>`, `<fcd_output>`, `<tripinfo_output>`, `<corridor_output>`,
  `<element_output>`, `<safety_metrics_output>` and `<preflight_schedule>`).

  | Retired | Replacement |
  | --- | --- |
  | `<file kind="summary"/>` | `<summary_output/>` |
  | `<file kind="fcd"/>` | `<fcd_output/>` |
  | `<file kind="tripinfo"/>` | `<tripinfo_output/>` |
  | `<file kind="safety_metrics"/>` | `<safety_metrics_output/>` |
  | `<file kind="corridor_output"/>` | `<corridor_output/>` |
  | `<file kind="element_output"/>` | `<element_output/>` |
  | `<file kind="preflight_schedule"/>` | `<preflight_schedule/>` |
  | `path="..."` | `file="..."` |

  An output row carries several parameters, so it stays a RECORD in the
  attribute-row form — the same shape SUMO uses for its own richer per-output
  definitions in an additional file (`<edgeData id="..." file="..."
  begin="..." end="..." period="..."/>`). The path attribute is therefore `file`,
  which is what SUMO calls it there, not the `.sumocfg` option spelling `value`.

  **The sampling window `begin` / `end` / `interval` is now implemented, not just
  accepted.** `begin`/`end` were previously not read at all by any writer.
  `begin` and `end` are absolute simulation times, both optional, per output and
  independent of `time.begin` / `time.end`. `interval` is what SUMO spells
  `period`. An output honours only the parameters it can, and **rejects the
  others by name with the reason** instead of accepting and ignoring them:
  `tripinfo_output` writes one row per completed mission, so `begin`/`end` select
  which completions are recorded and there is no interval; `safety_metrics_output`
  accumulates every tick into one aggregate written at close, so `begin`/`end`
  bound what is accumulated and there is likewise no interval;
  `preflight_schedule` is resolved before the clock advances, so no part of a
  window applies to it. `loader.OUTPUT_WINDOW_KEYS` is the single declaration,
  read by the loader, the generated XSD and the tests.

  Naming the record after its kind also removed a real schema limitation: the
  generated `simulation_config.xsd` now declares exactly the parameters each kind
  honours, where the old `<file kind="..."/>` row had to allow the union of every
  kind's attributes because XSD 1.0 cannot make an attribute conditional on
  another attribute's value.

  Both golden fingerprints are UNAFFECTED (verified): this is a format change,
  and no shipped scenario's behaviour moved.

- **The two safety pair samplers now share one measurability predicate; the
  `all_pair_*` separation fields lose a pad-shared measurement artifact.**
  `SafetyMetricsWriter` reads one quantity twice — the along-track gap between
  consecutive same-corridor cruise pairs — and the two independently written
  methods disagreed: `_update_risk_precursors` excluded pairs with BOTH
  members inside a derived vertiport terminal zone, `_update_separation_metrics`
  did not, so one output element carried `all_pair_gap_min = 50.54` next to
  `all_pair_minimum_observed_separation = 1.047`. The 1.047 m sample was two
  vehicles on two DIFFERENT physical pads of one vertiport, which the model
  collapses to a single coordinate (trailing vehicle parked with commanded
  speed 0, leader 1.05 m along and climbing out, 2 of 3 pads used, gap opening
  monotonically to 4.64 m in 4 s). Distance is not separation inside the
  pad-shared terminal region; pad concurrency vs `pad_count` is, and that
  guardrail already reported zero excess. The queue/holding logic itself was
  verified clean: across 2 scenarios x 5 seeds every sub-50 m consecutive
  cruise pair was a terminal-zone pair with a stationary member, the
  non-terminal-zone residual was 0, and the tightest genuine gap equals the
  commanded `queue_gap = min_headway = 50 m`. The fix is one decision point,
  not two patched sites: `_cruise_pair_members` buckets the fleet per corridor
  once (carrying the terminal-zone flag) and `_pair_gap_is_measurable` is the
  single predicate both samplers ask; pairs straddling the zone boundary are
  still measured, and `terminal_zone_pair_*` exposure is still counted once.
  Two comments that claimed protection which did not exist were corrected:
  held-at-pad vehicles are `cruise`, not `hover` (`flight_mode` classifies
  vertical speed only, so the cruise-only filter never excluded them), and
  `queue_speed_threshold` is airborne arrival-queue exposure accounting whose
  immunity to the pad artifact was coincidence — on the same run the leader
  reached 5.03 m/s inside the terminal zone while still `cruise`. On
  `example/scenarios/case_study` (600 s, seed 4242, threshold 90 m):
  `all_pair_minimum_observed_separation` 1.047 -> 50.538 m and
  `all_pair_separation_violation_count` 7 -> 6, while the PRIMARY fields
  `minimum_observed_separation` (50.538 m) and `separation_violation_count`
  (6) are unchanged — measured unchanged across all 10 runs of the audit,
  because the queue-speed filter had been catching the same pairs by accident.
  Both golden fingerprints are unaffected (verified): they record
  demand/motion aggregates and the safety writer is a passive observer.
  **Sweep validity:** the 160-run Table V sweep deployed from `491ae43`
  predates this change, so its `all_pair_minimum_observed_separation` /
  `all_pair_separation_violation_count` columns still carry the artifact and
  are not comparable with post-fix runs (and were never comparable across
  seeds: pollution ranged 15 % to 100 %). Its primary separation fields
  — `minimum_observed_separation`, `separation_violation_count` — are
  bit-identical under this fix, so the sweep remains valid for the Table V
  comparison, which gates on those.
- **The `corridor_type` field is retired outright.** It had already been
  demoted to an inert free-form label (parse/store/write-back, no behaviour);
  the owner now removed the field itself. `Corridor` no longer carries a
  `corridor_type` attribute, the loader no longer parses the tag, the
  ingestion gate is `way_type` / `corridor_id` presence (a way whose only tag
  was `corridor_type` could never load anyway, since `corridor_id` was always
  required — such ways are now silently ignored context instead of a load
  error), and the `LEGACY_CORRIDOR_TYPE_ALIASES` value-normalization table is
  gone. Old files carrying the tag load with the retired-tag warn-and-ignore
  treatment. The one-time migration tool still recognises the label as LEGACY
  INPUT — it materializes `corridor_type=vertiport_interface` as
  `way_type=vertiport_terminal` — and then drops the tag.
  `tools/check_conventions.py` RULE-4 changed from "corridor_type has no
  value-branching reader" to "corridor_type does not appear at all" outside
  CHANGELOG/history, retired-vocabulary registries, and the migration tool.
  The shipped networks are stripped of the label (84 tags across 6 files);
  the golden fingerprints are unchanged.
- **The `priority_corridor` way tag is retired; the per-episode separation
  safety counters are now NETWORK-WIDE.** The owner ruled all corridors
  uniform, so the flag no longer exists: not on `Corridor` (no
  `priority_corridor` attribute, no `is_priority_corridor` property), not in
  the loader, not in the shipped networks. The load-bearing consequence is in
  `safety_metrics`: `minimum_observed_separation` /
  `separation_violation_count` (and their `all_pair_*` sensitivity twins) were
  measured only on corridors carrying `priority_corridor=true`; they now
  measure every corridor (still cruise-only, still queue-filtered). On the
  case-study scenario (600 s, seed 4242, threshold 90 m) that moves
  `minimum_observed_separation` 177.407 -> 50.538 m,
  `separation_violation_count` 0 -> 6, `all_pair_minimum_observed_separation`
  177.407 -> 50.538 m, and `all_pair_separation_violation_count` 0 -> 6 (the
  `all_pair_*` pair as corrected by the terminal-zone scope fix above; this
  entry originally recorded 1.047 m and 7, the artifact values). The
  golden fingerprints do NOT move: they record demand/motion aggregates and
  the safety writer is a passive observer. Old files carrying the tag load
  with the retired-tag warn-and-ignore treatment, and the migration tool
  drops it (it no longer derives it from `corridor_type=priority` either).
- **The `direction` way tag is retired.** Its only legal value was `forward` —
  a one-member enum carries no information, and the travel direction of a
  corridor IS the authored OSM `nd` order. The tag is removed from the network
  vocabulary, from `Corridor` (no `direction` attribute), and from the shipped
  example networks. Old files carrying it (with any value) still load: the
  loader now treats every tag in `RETIRED_NETWORK_TAGS_BY_KIND` as
  known-but-retired — one warning per ingested element, value ignored — where
  retired tags were previously ignored silently. The one-time migration tool
  drops them, as before.

- **The nine `<legacy>` reproduction pins are removed; `main` carries only the
  corrected simulator.** Each pin restored a measured defect so that
  `example/scenarios/paper_case_study` kept reproducing the published numbers
  bit-for-bit — verified: a 160-run sweep of the paper's Table V came out
  160/160 bit-identical to the archived artifact. Carrying known-wrong code on
  `main` to preserve that is the wrong trade, so the reproduction point is
  preserved as a branch instead: **`archive/paper-reproduction`**, frozen at the
  last commit that has the pins. Every branch site now has one path, the
  `legacy` section is gone from the configuration schema and the generated XSD,
  and a config that still carries a `<legacy>` element is rejected with a
  message naming that branch. `settings.active.legacy` no longer exists.
  Along with it went the plumbing that existed only to select between the two
  paths: `is_due`'s `on_macro_clock` parameter and
  `RouteSpeedProfilePlanner(node_turn_radius_m=...)`.
- **`example/scenarios/paper_case_study` is renamed to
  `example/scenarios/case_study`,** because the old name promised something it
  no longer delivers. The scenario *definition* is still the paper's — network,
  demand, operation strategy, unchanged — but it runs the corrected simulator,
  so its numbers are not the published ones and are not expected to be. Its
  README says so plainly and points at `archive/paper-reproduction`. Neither
  golden is frozen any more: `tests/golden/default_600s.json` is renamed to
  `tests/golden/case_study_600s.json` (the old name was the path the scenario
  lived at years ago) and both goldens are expected to move when a behaviour
  changes on purpose. Same for the hardcoded fingerprint in
  `tests/test_update_intervals.py`, which claimed bit-identity with pre-sub-step
  -clock code that now lives only on the archive branch.
  - `tests/golden/case_study_600s.json`: completed flights **20 -> 14** over
    600 s, and total energy at t=600 s 10,866,347 J -> 13,979,391 J. Caused by
    the nine pin removals (20 -> 14 and 10,866,347 -> 13,973,357 J), plus a
    further +0.04 % of energy from the gust-field anchoring below.
  - `tests/golden/defaults_showcase_600s.json`: completed flights unchanged at
    **19**; energy at t=600 s 13,475,890 J -> 13,520,945 J (+0.33 %). Caused
    **entirely** by the gust-field anchoring — this scenario never set a pin, so
    removing them is provably a no-op for it (verified fingerprint-identical).
- **The wind and gust fields are anchored to geography, not to the frame
  origin.** The frame origin is derived from the network's own node extent, and
  the fields were functions of frame-local `x` and `y`. So adding one node south
  or west of every existing node moved the origin, renumbered every other node's
  `(x, y)`, and changed which phase of the gust field existing flights flew
  through — editing the network changed the physics, for nodes that did not
  move. This is the same defect `bounds_anchored_projection` described, one
  level down: anchoring to the node extent fixed the *display* extent without
  fixing the shape. Every node's latitude and longitude are absolute, so the
  fields are now read at a position anchored to a fixed geodetic reference
  (`OsmProjection.to_geodetic_field_xy`: the equator and prime meridian, one
  degrees-to-metres constant for both axes so no per-scenario scale can float
  with the extent). **The gust model itself is unchanged** — the same two lines
  of trigonometry, a different reference point. Consequence to know: because the
  longitude axis is scaled at the anchor latitude rather than locally, a spatial
  wavelength given in metres is a wavelength along a meridian. A test proves
  that adding a node outside the existing extent leaves the wind at every
  existing node's position bit-unchanged.
- **The altitude datum is written down: `altitude` is height above the ground
  directly below the point (AGL).** It was documented with `unit: m` and no
  datum, and the ambiguity was invisible because there is no terrain model in
  `loft/` — ground is implicitly a flat plane at 0, so AGL and MSL coincide and
  no output can tell them apart. They stop coinciding the moment terrain is
  added, at which point the convention would be decided by whoever writes the
  terrain lookup. It is decided now instead: AGL, matching OSM's own `height`
  convention and the way building clearance composes (`building height + ground
  elevation`, so one subtraction in one datum). Recorded as a `datum` field
  beside the unit in `loft.core.osm_schema.ALTITUDE_DECLARATION`, as a `Datum`
  column in the network tag table, and in the configuration docs. **No terrain
  is implemented** — this is the semantics, fixed in advance. The consequence to
  expect: over sloping ground a constant-`altitude` corridor follows the terrain
  instead of being level.

- **CI now executes every example script and every runnable documentation
  code block against the real simulator.** Nothing ran them, and two bugs
  shipped through the gap: `aci.vehicle.getSpeed()` read `speed_mps` and
  `aci.corridor.getLength()` read `length_m` while the builders emit `speed`
  and `length`. Both raised against a real simulation, and the suite stayed
  green because the fake simulation in the tests had drifted to the same
  stale keys. `tools/run_doc_examples.py` runs 13 units and is the same
  command locally and in CI; `tests/test_doc_examples.py` reports one test per
  unit. A ` ```python ` block is executable by default — that is what makes
  drift fail — and is excluded only by
  `<!-- loft-example: skip - reason -->`, where the reason is mandatory.
  `<!-- loft-example: continue -->` folds a block into the previous one so a
  tutorial spread over several fences runs as one script. It found two real
  doc bugs immediately: two pages submitted requests between `VERTIPORT_A`
  and `VERTIPORT_B`, which exist in no bundled network, and the ACI tutorial
  called a `should_accept()` that was never defined.
- **CI runs on Linux, Windows and macOS.** Development happens on Windows,
  the paper's experiments ran on Linux, and determinism is a headline property
  of the simulator — but cross-platform agreement had been verified once by
  hand and never in CI, so it could break silently and the first person to
  notice would be an external user on a Mac. The matrix is the full Python
  range on Linux and the newest Python on Windows and macOS; **every** OS runs
  the golden regression, as its own first step so a determinism break is named
  rather than buried. No tolerance was added and no platform is skipped: the
  fingerprints are compared for exact equality everywhere. A mismatch now
  reports which fields moved and classifies them, because "a discrete counter
  changed" (a behaviour regression) and "a float moved in its last digits"
  (libm or BLAS differing between platforms) have completely different causes
  and the message should not make you guess which one you are looking at.
- **Formal XSDs for every configuration file type**, under `schema/`:
  `simulation_config.xsd`, `demand_config.xsd`, `additional.xsd`,
  `operation_strategy.xsd`. Until now the only schema artifact was a bespoke
  JSON shape on the editor side that no XML tool can consume, and validation
  was hand-written twice. They are *generated* by `tools/generate_xsd.py`
  from the loader's own definitions — defaults tables, key sets, numeric-rule
  bounds and vocabularies — so there is no second source of truth to drift.
  CI fails when a schema falls behind the loader and when any of the 32
  shipped configs disagrees with its schema. The vocabulary rules are encoded
  structurally: no attribute name carries an SI unit suffix, no type permits
  element text, and grouping elements are unordered and non-repeating.
  `<network_smoothing>` was the one section defined only by inline
  `.get("key", literal)` calls; its keys now live in
  `AirspaceNetwork.NETWORK_SMOOTHING_DEFAULTS`, which the runtime reads and a
  test pins by AST.
- **The two 14 MB base maps are one shared file.**
  `example/basemap/ann_arbor_north_campus.osm` replaces byte-identical copies
  in the `default` and `paper_case_study` scenarios, saving 14 MB in every
  checkout. It is display data only — it reaches the viewers' building layer
  and nothing the simulation computes — so both golden fingerprints are
  unchanged.
- **`example/scenarios/` is now exactly the two maintained scenarios**,
  `default` (evolving) and `paper_case_study` (frozen). The `sample_demo_1`
  editor export beside them was a test fixture wearing an example's clothes;
  it moved to `tests/data/sample_demo_1/`, where the legacy-migration and
  projection-frame tests that are its only users can find it.
- **The paper results artifact is documented as absent.**
  `outputs/ops_mode_comparison_paper.json` is git-ignored and was never
  committed, so a fresh clone cannot re-derive Table V or Figures 4–5 without
  re-running the 2,700-run grid. No test depends on it. The analysis scripts
  now explain that instead of raising `FileNotFoundError`, and
  `experiments/README.md` states the gap and the options for closing it.

- **Correctness pass over the scale-fragility audit, and the six patterns
  behind it.** An independent verification of a 35-finding audit confirmed nine
  defects that fire at or near a configuration this project actually runs. All
  nine are fixed, and each of the six recurring patterns the verification
  identified now has one shared helper plus the equivalence, scale-invariance
  or rate-invariance test that makes divergence fail CI rather than accumulate.
  - *The 191.6 m/s command.* The corridor tangent had two independent
    implementations that both fell back to a hardcoded due-East direction at
    the corridor end, and the rate-limited estimator handed out a held estimate
    still anchored in the corridor the vehicle had left. Together they produced
    a 191.6 m/s airspeed command against a 30.6 m/s envelope on the frozen
    paper run; measured on the showcase, the worst command drops from 191.20 to
    34.09 m/s.
  - *Cadences ran at half their configured rate.* Estimation, control and
    communication all compared `now - last >= period` float-exactly against an
    accumulated clock, so `update_rate = 5.0` was realized at 2.5 Hz. One
    `loft/core/cadence.is_due` for all three.
  - *The tactic layer* is handed `command_hold_dt`, the interval its command is
    held for, instead of the dynamics integration sub-step.
  - *A 360x capacity overshoot*: `set_capacity_override` wrote the overlay and
    left the rolling admission window stale, while the ACI call returned
    success.
  - *The simulation frame* is anchored to the network's node extent, not to the
    `<bounds>` display extent an editor writes.
  - *Planned curvature* was `angle / (2 * window)` where the inter-chord angle
    is `curvature * window`, so every corridor was planned at twice the
    turn-feasible speed. The node turn cap is now `omega * L / theta` -- the
    vehicle's own turn rate, continuous in the angle -- instead of one global
    15 m radius applied as a binary cliff at 15 deg.
  - *DCB backpressure* looks as far downstream as the controller plans
    (`dcb_backpressure_horizon`, default `dcb_horizon`) instead of one 60 s
    bucket, which discarded 89 % of the congestion signal; and the enforced
    capacity is the configured capacity, with a one-event tolerance on the
    count rather than a rounding of the rate.
  - **Config changes.** New `<legacy>` block of reproduction pins, set only in
    `example/scenarios/paper_case_study` and documented there. New
    `strategic.dcb_backpressure_horizon`. `estimation.*_filter_gain` retired in
    favour of `estimation.*_filter_time_constant` (seconds), and
    `strategic.metering_interval` renamed to `strategic.burst_window`; both old
    spellings are rejected with a conversion hint. Optional absolute
    `max_airspeed` on a vehicle profile, with an envelope check that rejects
    `max_airspeed < min_airspeed` at construction.
  - **`tools/check_conventions.py` RULE-9**: a `min`/`max` clamp on an
    expression rooted at `settings.active` must report, be deleted, or carry a
    `# clamp-ok: <reason>` comment.
  - `tests/golden/default_600s.json` is byte-unchanged: every fix that moves
    the frozen scenario is gated by a pin.
    `tests/golden/defaults_showcase_600s.json` was regenerated six times, each
    with the single cause named in its commit; completed flights stayed at 20
    through five of them and moved to 19 on the curvature fix, which is the
    corridors now being planned at a turn-feasible speed.

- **No ACI name carries an SI unit suffix any more — fields OR arguments.**
  This is a BREAKING change to the public Python API with no compatibility
  aliases. 46 read-model field names lost their suffix first (`position_m` ->
  `position`, `speed_mps` -> `speed`, `eta_s` -> `eta`, `closed_until_s` ->
  `closed_until`, `energy_consumed_j` -> `energy_consumed`, ...), and 26 method
  parameters have now followed across 21 signatures:
  `slowDown(vehicleID, speed_mps, duration_s)` -> `slowDown(vehicleID, speed,
  duration)`, `hold(requestID, until_s=...)` -> `hold(requestID, until=...)`,
  `submit(requested_departure_time_s=..., max_delay_s=...)` ->
  `submit(requested_departure_time=..., max_delay=...)`,
  `delay(delay_s=...)` -> `delay(delay=...)`,
  `confirm(scheduled_departure_time_s=...)` ->
  `confirm(scheduled_departure_time=...)`,
  `setTargetSpeed(speed_mps)` -> `setTargetSpeed(speed)`,
  `setTargetHeadway(headway_m)` -> `setTargetHeadway(headway)`,
  `setSpeedRestriction(speed_mps)` -> `setSpeedRestriction(speed)`,
  `close(duration_s=...)` -> `close(duration=...)` on corridor/junction/
  vertiport, and `getSample(..., time_s=...)` -> `getSample(..., time=...)`.
  The argument you pass and the field you read back now share one spelling.
  Every ACI value is in SI base units; a name spells its unit out in full only
  when the quantity is NOT SI (`capacity_veh_per_hour`,
  `vicinity_density_veh_per_km`). `tools/check_conventions.py` enforces both
  halves. Two accessors that had been left reading the pre-rename fields,
  `aci.vehicle.getSpeed()` and `aci.corridor.getLength()`, are fixed.
- **The paper reproduction artifact is split from the defaults showcase.**
  `example/scenarios/default` carried two contradictory jobs: reproduce the
  published numbers bit-exactly and demonstrate the recommended defaults.
  `example/scenarios/paper_case_study` is a byte-for-byte copy that takes over
  the first job; the golden run, `experiments/run_ops_mode_comparison.py`, and
  the sub-step bit-identity fingerprint point at it, its README states the
  freeze, and `tests/golden/default_600s.json` is unchanged. Where a fix
  changes the math unconditionally, the fix ships with an explicit legacy pin
  set in that scenario only. `example/scenarios/default` is now free to adopt
  new defaults (it enables `additional_file` so it actually exercises them) and
  has its own baseline, `tests/golden/defaults_showcase_600s.json`.
- **Corridor smoothing resolution is one scale-free knob, `resolution`.**
  `num_points` and `samples_per_segment` are REMOVED from the configuration
  schema and from `smooth_path`; a document that still names them fails with
  the replacement named. `num_points` was an ABSOLUTE output-point count, so on
  a long corridor `bspline` stopped emitting partway through and jumped
  straight to the corridor end (on a 3.1 km, 120-waypoint arc: 50 points, a
  1.6 km straight-line gap, 9% length error) while `nurbs` silently
  downsampled to a 77 m point spacing. Internal sampling density is now derived
  from `resolution` and the local segment length, the `len(result) >=
  num_points` truncation is deleted outright, and a request finer than the
  20000-point ceiling is coarsened with a warning that names the corridor.
- **Smoothed geometry is resampled by arc length.** Parameter-uniform samples
  bunch where the curve is slow, biasing corridor length and therefore ETA and
  the DCB capacity estimates. Output spacing is now bounded by `resolution` on
  every method and measured along the 3-D path. NURBS hard anchors survive the
  resample as output vertices.
- **`catmull_rom` uses centripetal parameterization and a `tension` default of
  `0.0`.** Uniform knot spacing overshoots and can cusp on unevenly spaced
  waypoints, which is the normal case after an auto-split; centripetal
  (`distance ** 0.5`) with the matching non-uniform Hermite tangents is
  provably free of both. `parameterization="uniform"` is retained as a legacy
  pin. `tension` scales tangents by `1 - tension`, so the previous default of
  `0.8` put the shipped scenario on the HIGHEST-curvature, hardest-to-fly side
  of the knob; the direction is now documented in the schema and the docs.
- **`smooth_z` altitude is clamped to the authored vertical band.** With
  `smooth_z=true`, each output altitude is held inside the `[min, max]` of the
  two authored waypoints bracketing it, so a smoothed climb cannot overshoot
  the corridor's authored floor or ceiling. Controlled by
  `clamp_smoothed_altitude` (default true).
- **Smoothing reports what it cannot fix.** Each smoothed corridor's maximum
  plan-view curvature is compared against `max_turn_rate / v` at its nominal
  speed, and `bspline` / `chaikin` — which pin endpoints but only APPROXIMATE
  interior waypoints, by up to `0.236 * L` at a right-angle corner — report
  their maximum interior deviation against the corridor's `geofencing_buffer`.
  Both WARN and name the corridor and the numbers; neither ever rejects.
- **The smoothing corridor filter is keyed on `way_type`.** `corridor_types`
  is renamed `way_types` and matches the canonical STRUCTURAL class. A
  free-form `corridor_type` label must never decide geometry.
- **`corridor_type` is now a free-form label that drives nothing at all.** The
  last value-branching readers are gone: `is_priority_corridor` reads a new
  explicit boolean way tag `priority_corridor`, and operation-strategy
  `class_defaults` match a corridor by `way_type`. The load-time derivation of
  `way_type` from `corridor_type` is deleted — every shipped network now
  authors `way_type` and `priority_corridor` explicitly, with identical
  behaviour, and `scripts/migrate_legacy_network.py` writes both for legacy
  files that only implied them. `corridor_type` is now only parsed, stored,
  and written back out unchanged; the ingestion gate still lists it, but as a
  presence test so a legacy way carrying nothing else is not silently dropped.

- **Every configuration value is an XML attribute.** One rule now holds across
  every input document (the SUMO principle): nesting GROUPS, attributes carry
  VALUES, and no element ever holds a value as element text. This was already
  true for repeated records; it now also holds for singleton configuration
  blocks (`<time begin="0" step="0.2" total_duration="3600"/>`,
  `<traffic arrival_rate="0.28"/>`, `<network_smoothing enabled="true" .../>`,
  `<operation_strategy strategy_id="..." schema_version="2.0">`). A
  child-element value in a demand or additional document is rejected with the
  attribute-style spelling of the same element. Generated configurations are
  written in this shape too, and an empty optional value is OMITTED rather
  than written as a placeholder (the `<end_s/>` pattern is gone).
- **Configuration keys carry no unit suffix.** SI base units are implicit
  (seconds, metres, m/s, m/s^2, kg, Hz, W, J, degrees); a key spells out its
  unit only when the value is NOT in the base unit, and then in full
  (`arrival_rate_per_hour`, `*_capacity_per_hour`). Every renamed key is a
  pure rename with identical numeric behavior. Examples:
  `separation.safe_headway_m` -> `separation.safe_headway`,
  `vehicle.cruise_speed_mps` -> `vehicle.cruise_speed`,
  `time.step_s` -> `time.step`, `time.total_duration_s` -> `time.total_duration`,
  `estimation.update_rate_hz` -> `estimation.update_rate`,
  `performance.mass_kg` -> `performance.mass`,
  `dynamics.inertia_xx_kgm2` -> `dynamics.inertia_xx`,
  `uncertainty.nav.position_error_std_m` ->
  `uncertainty.nav.position_error_std`,
  `output.*.interval_s` -> `interval`, and the CNS site tags
  `transmit_power_dbm` -> `transmit_power`, `packet_size_bits` ->
  `packet_size`, `blocklength_symbols` -> `blocklength`,
  `min_link_distance_m` -> `min_link_distance`, `base_latency_s` ->
  `base_latency`. The unit of every key is now documented in the configuration
  tables, which gained an explicit unit column.
- **Result-file column names follow the same unit rule as configuration
  keys.** The earlier carve-out that kept explicit suffixes in written output
  is withdrawn: an SI base unit is implicit and carries no suffix, and only a
  non-SI unit is named, spelled out in full. Every output writer is affected —
  `summary`, `fcd`, `tripinfo`, `preflight_schedule`, `corridor_output`,
  `element_output`, `safety_metrics`, and the batch `metrics.json` /
  `summary.json`. Examples: `time_s` -> `time`, `x_m`/`y_m`/`z_m` -> `x`/`y`/`z`,
  `speed_mps` -> `speed`, `heading_rad` -> `heading`, `accel_mps2` -> `accel`,
  `energy_j` -> `energy`, `power_w` -> `power`, `altitude_m` -> `altitude`,
  `route_length_m` -> `route_length`, `energy_consumed_j` -> `energy_consumed`,
  `ground_delay_s` -> `ground_delay`, `minimum_observed_separation_m` ->
  `minimum_observed_separation`, `ttc_p05_s` -> `ttc_p05`. Non-SI names are
  untouched (`density_per_km`, `entry_flow_per_hour`,
  `queue_pair_seconds_per_cruise_flight_hour`), and the batch energy metrics
  spell their unit out: `avg_completed_trip_energy_mj` ->
  `avg_completed_trip_energy_megajoules`. Two upstream keys that reach a file
  header were renamed at their source rather than mapped in the writer:
  `capacity_meter_{mean,max}_ground_delay_s` and the monitored element state's
  `mean_reported_speed_mps`. The simulator writers have NO back-compatibility
  for the old spellings; `experiments/` reads the new ones.
- **`corridor_type` no longer influences any parameter.** The per-label
  nominal-speed compatibility layer and its configuration keys
  (`guidance.priority_corridor_speed_mps`, `arterial_corridor_speed_mps`,
  `access_corridor_speed_mps`, `vertiport_interface_override_speed_mps`) are
  DELETED. A corridor without an authored `nominal_speed` has exactly ONE
  fallback: `vehicle.cruise_speed`. `corridor_type` survived this step as an
  optional semantic label with three consumers (operation-strategy
  `class_defaults` matching, `is_priority_corridor`, and the network-smoothing
  `corridor_types` filter); all three are removed by the entries at the top of
  this section. The two remaining incidental readers are now gone
  as well: the ACI read model no longer carries a `corridor_type` field on a
  corridor snapshot, and the VisPy viewer no longer picks a corridor colour
  from the label — every corridor renders in the altitude-layer colour that
  used to be the fallback.
- **Dead network reads removed.** Node and way `resource_type`, way
  `service_class` and `priority_level`, and a route relation's display `name`
  are no longer read from the network file (the derived `Node.resource_type`
  value stays, and `Route.name` is gone). The relation gate is `type=route`
  only; the `object_type=route` alias is removed. These tags are now silently
  ignored like any unknown tag, and `scripts/migrate_legacy_network.py` drops
  them. The flow-level `service_class` in demand is a DIFFERENT field and is
  unchanged.
- **Network node tag `pad_counts` renamed to `pad_count`.**
- **The CNS vocabulary is abbreviated everywhere: `communication` -> `comm`,
  `navigation` -> `nav`, `surveillance` -> `surv`.** The rule applies to every
  identifier and every file-facing key; documentation and comment prose keep
  the full English word where it reads as English. Config sections
  `uncertainty.navigation` / `uncertainty.communication` /
  `uncertainty.surveillance` become `uncertainty.nav` / `uncertainty.comm` /
  `uncertainty.surv`. CNS site node types are `comm_site` / `nav_site` /
  `surv_site`, and the site tag `surveillance_model` is `surv_model`
  (`comm_model`, `comm_protocol`, and `nav_model` were already abbreviated).
  Derived support blocks are keyed `nav` / `comm` / `surv`, the support
  dimensions are `("comm", "nav", "surv")`, traffic-track sources are
  `onboard` / `comm` / `surv`, `SurveillanceService` is `SurvService`, and
  `loft/runtime/surveillance.py` is `loft/runtime/surv.py`. The dead network
  way tag `surveillance_level` in the shipped scenarios is `surv_level`.
  `tools/loft_contract.py` in the Airspace Editor re-exports the new
  vocabulary.
- **Demand flow identity is `flow_id`.** The bare `id` attribute is renamed;
  the OSM-format primitives (`id`, `lat`, `lon`, `k`, `v`, `ref`) and the
  relation's `type=route` are not ours and stay bare.
- **Arrival models reduced to one canonical spelling each.** There are exactly
  four models (`poisson`, `uniform`, `probability`, `count`) and exactly five
  parameters (`arrival_rate`, `arrival_rate_per_hour`, `period`,
  `probability`, `count`). The synonym spellings `rate_per_sec`,
  `rate_per_hour`, `vehs_per_hour`, `vehsPerHour`, `volume_per_hour`,
  `poisson_period_s`, `probability_per_second` and the `exp(X)` period value
  form are removed. `number` became `count` (both the model name and the
  parameter key). The `period` MODEL name is removed so no word does double
  duty: `uniform` is the model for evenly spaced arrivals and `period` is a
  parameter key.
- **`<output>` became a container of attribute-style rows**:
  `<file kind="summary" path="..." interval="60"/>`. Every output kind,
  including `element_output`, is reachable through the same enumeration. A row
  without a `kind`, a duplicate `kind`, and an unknown `kind` are hard errors.
- **`<class_defaults>` became attribute-style rows**
  (`<class name="priority" control_rule="newell" min_headway="50"/>`),
  consistent with `<element_overrides>`, whose `<element element_id="..."/>`
  rows are now the only accepted form.
- **User-defined vehicle types moved into `additional.xml`.** A new
  `<vehicle_types>` section holds one attribute-style
  `<vehicle vehicle_type="..." mass="45" .../>` row per type, with the
  performance and dynamics fields flat on the row. A row naming a built-in
  type overrides only the fields it lists; a new type needs the complete field
  set. The separate `vehicle.profile_file` input, the `<vehicle_profiles>`
  XML/JSON format, and the shipped `vehicle_profiles.example.xml` /
  `vehicle_profiles.json` files are RETIRED.
- **The two smoothing options the Editor writes are implemented**, so preview
  geometry equals flown geometry. `preserve_vertiport_interfaces` (default
  `true`, matching the Editor) skips ways whose `way_type` is
  `vertiport_terminal`. `blend_endpoint_tangents` (default `false`) takes a
  Catmull-Rom corridor's endpoint control point from its unique upstream /
  downstream neighbour's adjacent waypoint instead of mirroring its own first /
  last segment, making the curve C1-continuous across a shared node; at a
  network end or an ambiguous diverging/merging node the endpoint keeps its
  mirrored control point. It applies to `catmull_rom` only.

## Earlier unreleased work

- CNS infrastructure moved into its own OSM layer. A CNS site is a geographic
  object, so its position and its parameters now live together on ONE element
  of ONE file: the new optional `input.infrastructure_file` (for example
  `network/infrastructure.osm`), a normal `.osm` document JOSM opens as another
  layer. Each site is one `<node>` with `lat`/`lon`, a `node_id` tag, a
  `node_type` tag in `comm_site` / `navigation_site` /
  `surveillance_site` (which selects the support dimension), and every device
  parameter as an ordinary node tag. There is no join with any other file:
  the airspace network `.osm` carries ZERO infrastructure content (the loader's
  `network.infrastructure_site_nodes` collection is gone, and a stray site node
  left in an old network file is simply an unreferenced node the loader
  ignores), and the additional configuration's `<communication_sites>` /
  `<navigation_sites>` / `<surveillance_sites>` sections were REMOVED. Ways and
  relations in the infrastructure file are ignored with one warning. Parameter
  spellings are the suffix-stripped canonical names (`coverage_radius`,
  `core_radius`, `status_link_bandwidth`, `max_update_rate`,
  `rtk_baseline_midpoint`, `remote_id_d50`, `source_position_error_std`, ...);
  vehicle-velocity error stds are not authorable (models use built-in
  defaults). `corridor_overrides` STAYS in the additional configuration — it is
  a non-geographic table keyed by `corridor_id`. The
  `input.infrastructure_support_file` JSON sidecar input remains REMOVED.
  Without an infrastructure file and without overrides, nothing is derived and
  behavior is bit-identical.
- Demand is authored as SUMO-style FLOWS. `<od_demand>`/`<od_pair>` and
  `<route_demand>`/`<route>` are replaced by ONE `<flows>` section of
  attribute-style `<flow>` records. Both retired sections, and child elements
  inside a `<flow>`, are rejected with the canonical spelling. A flow declares its path in exactly one of two ways —
  `origin` + `destination` (OD flow, optional `routing_mode`) or `route_id`
  (route flow) — and neither form, or both, is a hard error naming the flow. A
  route is a standalone path and carries its own endpoints, so a route flow no
  longer authors `origin`/`destination`, and `routing_mode` on a route flow
  warns once and is ignored.
- Demand flow ids became functional. `flow_id` is an optional `<flow>` attribute
  that defaults to the document-order auto name `f0`, `f1`, ... over the single
  `<flows>` list; ids must be unique and a duplicate (authored or colliding
  with an auto name) fails the load. Several flows may share one `route_id`,
  each with its own arrival process, so every demand diagnostic now names the
  flow, every generated request carries its `demand_id` (also on the request
  ledger record and its ACI snapshot), and the preflight-schedule output writes
  it as the `demand_id` attribute of each `<flight>` row (the positional `id`
  attribute is unchanged).
- `scripts/migrate_legacy_network.py` migrates a legacy demand sidecar to the
  `<flows>` shape (records become attribute rows, route records drop their
  redundant `origin`/`destination`) in addition to rewriting its identity
  fields, and now rewrites those fields on attribute-style rows.
- Network schema minimization. `way_type` (`corridor` /
  `vertiport_terminal`) is the canonical structural classification of an
  airspace way; `corridor_type` remains supported as an optional semantic
  label and derives the way_type silently for legacy files
  (`vertiport_interface` -> `vertiport_terminal`). A way is ingested iff it
  carries any of `way_type`, `corridor_id`, or `corridor_type`, so a way
  with only a `corridor_id` no longer vanishes silently.
- Loader validation is scoped to ingested elements only (nodes referenced by
  an airspace way, airspace ways, route relations). Editor infrastructure
  sites and other inert elements may carry arbitrary ids and tags. Node and
  way structural-id duplicates stay document-wide hard errors because
  `<nd ref>`/`<member ref>` resolution is document-wide.
- Registered non-network tags (operation-strategy rules, way-level altitude,
  retired geometry flags, legacy static aliases, `object_id`) now produce
  one warning per ingested element and are ignored instead of failing the
  load. Genuinely unknown tags stay silently ignored.
- Malformed `nominal_speed` / `geofencing_buffer` values warn and fall back
  to the same default as an absent tag instead of failing the load.
- Vertiport `pad_count` default (absent tag) changed from 3 to 1. All
  shipped example networks author `pad_count` explicitly and are
  unaffected.
- Multi-stop route rejection message reworded: interior vertiport stops are
  not supported yet; split the itinerary into route legs (landing at
  intermediate vertiports is a planned feature). Loop routes (same start and
  end vertiport) remain supported.
- The CNS infrastructure "device parameters -> service quality" mapping moved
  from the Airspace Network Editor's export step into the simulator
  (`loft/environment/infrastructure.py`): at session start the simulator
  evaluates the site models (radius_decay, rtk_single_base, ppp_2d_sinr with
  finite_blocklength_direct/cellular_c2_simplified protocols,
  remote_id_network_receiver) along the loaded network's corridors and derives
  the effective `uncertainty` support conditions itself (sites are authored in
  the network + additional configuration; see the entry above). Uncertainty
  keys explicitly set in `simulation_config.xml` always win over derived
  values. Without the input, behavior is unchanged.
- Infrastructure support Stage 2: the comm/nav QUALITY channel is now
  corridor-resolved. Each runtime corridor gets its own support record
  (`corridor.infrastructure_support`, derived from the sites along that
  corridor) that the environment model uses as the base `comm_quality` /
  `nav_quality` for vehicles flying it — a corridor outside a device's
  coverage keeps the no-coverage baseline instead of being diluted into a
  network-wide average. Environment modifiers (altitude, traffic density,
  wind) still degrade the corridor baseline at runtime. The
  `uncertainty.navigation.*` error stds and `uncertainty.communication.*`
  latency/loss/update-rate parameter blocks remain ONE network-wide aggregate
  (per-corridor error parameters are deferred to Stage 3).
- The additional configuration accepts an optional `<corridor_overrides>`
  section of authored per-corridor measurements
  (`<corridor corridor_id="c3" comm_quality="0.9" .../>`). Overrides take
  highest precedence for their corridor and are never degraded by other
  sites' derivation; an additional configuration with only
  `corridor_overrides` and no site sections is valid (pure measured mode).
  Unknown corridor ids or metric keys warn and are ignored. Overrides key on
  runtime corridor ids: an override naming an auto-split way applies to
  segment 1 only and prints a note listing the `__sN` sibling ids.

## 1.0.0rc1 (2026-07-28)

First public release candidate.

- Two-layer fast-time simulation core: a network operation layer that manages
  airspace elements (corridors, vertiports, crossing/merging points) under
  configurable operating policies, and a vehicle execution layer with
  estimator, controller, performance-envelope filtering, and reduced-order
  rigid-body dynamics.
- Digital airspace network representation loaded from OSM-based scenario
  packages (`example/scenarios/`); networks are authored with the separate
  LOFT-Sim Airspace Network Editor.
- Strategic operating policies: 4-D volume reservation (FCFS and optimized
  booking) and element-centric demand-capacity balancing (FCFS and
  flow-spreading heuristic release).
- Airspace Control Interface (ACI) for runtime observation and control.
- Batch replication runner, XML output writers, safety metrics.
- Browser web viewer as the default GUI (server-side dependencies included
  in the core install; the viewer bundle is fetched once from the pinned
  LOFT-Sim-UI release). ACI sessions can open it via `aci.start(gui=True)`.
- Legacy VisPy desktop viewer available as the `[viz]` extra.
- Paper case-study experiment pipeline under `experiments/`.
