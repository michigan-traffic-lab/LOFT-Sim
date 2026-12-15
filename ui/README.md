# LOFT-Sim browser viewer

The browser viewer of [LOFT-Sim](../README.md): a Vite + TypeScript + three.js app that renders the airspace network and the live vehicle fleet of a running simulation in a 3D urban scene, with playback and layer controls. The simulator owns the airspace network and vehicle state; this app renders them and sends play/pause and speed commands back over the telemetry websocket.

The viewer has its own version (`version` in `package.json`) and its own release tags (`ui-vX.Y.Z`), separate from the `loft-sim` Python package. Paths in this README are relative to this `ui/` folder unless they start with `../`.

## How loft-sim uses it

`loft-sim run` (the web viewer is the default GUI) serves a *built* copy of this app, the contents of `dist/`, from its own server, together with the scene (`/configs`) and the telemetry websocket (`/ws`). Built files are never committed. The runtime uses the first of these that holds a build:

1. the folder named by the `LOFT_UI_DIR` environment variable;
2. a managed install of the pinned version (`../loft/web_ui/`, or the per-user cache);
3. otherwise the release pinned in [`../loft/telemetry/web_ui_pin.py`](../loft/telemetry/web_ui_pin.py), downloaded once and checked against its SHA-256.

Users therefore get exactly the pinned release, whatever the state of this folder. To run the simulator with the viewer built from this folder instead (Node.js 20.19+ or 22.12+, Node 22 LTS recommended), from the repository root:

```sh
loft-sim ui build             # npm ci + npm run build in ui/, prints the ui/dist path
loft-sim ui build --install   # also serve that build in place of the pinned release
loft-sim ui fetch             # go back to the pinned release
loft-sim ui status            # which build is installed
```

Without `--install`, point `LOFT_UI_DIR` at the build: `export LOFT_UI_DIR="$PWD/ui/dist"` (PowerShell: `$env:LOFT_UI_DIR = "$PWD\ui\dist"`), then `loft-sim run`. The [Runtime and Viewer](../doc/simulation/runtime.md#web-viewer-files) page has the full resolution order and the options.

## Modes

The app picks a data source at startup:

- **Telemetry-backed (default).** It fetches the scene network from the simulator's `/configs` endpoint and streams live UAV state over a `/ws` websocket. This is what you get when LOFT-Sim serves the UI (`loft-sim run --visualization web`).
- **Standalone demo.** When `/configs` is absent (e.g. under `npm run dev`), it reads the scene from `public/data/`. The **Demo** presets in the control panel schedule UAV departures in the browser from a demand-flow file, and custom files can be uploaded.

## Stack

- **Build/runtime:** Vite + TypeScript (native ES modules)
- **Rendering:** three.js (`manifold-3d` for build-time CSG)
- **UI:** Tweakpane (control panel), `stats.js` (FPS overlay)
- **Tests:** Vitest

## Develop

Requirements: Node.js 20.19+ or 22.12+ with npm (the range the locked Vite supports); Node 22 LTS is recommended and is what CI uses. `npm run verify:render` and `npm run perf` drive Chrome through puppeteer-core, which needs Node.js 22.12+. Work inside this folder:

```sh
cd ui
npm ci           # install the locked dependencies
npm run dev      # Vite dev server at http://localhost:5173
```

Under `npm run dev` there is no `/configs` backend, so the scene comes from `public/data/`, and UAV state is read from a websocket at `ws://127.0.0.1:8765/ws`. The scene files are not committed (only the UAV models are); put them in place first, for example from the sample scenario:

```sh
cp ../example/scenarios/sample_demo/network/airspace_network.osm public/data/network/airspace_network.osm
cp ../example/basemap/ann_arbor_north_campus.osm public/data/network/map.osm   # optional base map
echo "[]" > public/data/demand/flow.json
```

`flow.json` is a JSON array of `{"flow_id", "air_route_id", "uav_per_hour"}` records used only by in-browser scheduling; an empty array is enough when the UAVs come from telemetry. See [Scene inputs](#scene-inputs) for the demo-preset files.

Then feed the websocket from one of two sources:

- **The real simulator.** In a second terminal, from the repository root, run the scenario whose network you copied, serving telemetry on the port the dev build expects:

  ```sh
  loft-sim run -c example/scenarios/sample_demo/config/simulation_config.xml \
    --visualization web --webui-port 8765 --no-browser
  ```

  The simulator still serves its own installed viewer at `http://127.0.0.1:8765/`; the dev server at port 5173 shows your working copy against the same stream. If port 8765 is taken, the simulator moves to a nearby port and the dev build cannot reach it.

- **The mock telemetry server**, without running the simulator:

  ```sh
  npm run mock:data   # generate mock/mock_telemetry.json (1000 drones) from public/data/network/airspace_network.osm
  npm run mock:ws     # serve it at ws://127.0.0.1:8765/ws (--hz 30|60|120)
  ```

  `mock:data` runs `python3 scripts/gen_mock_data.py`; where Python 3 is installed as `python`, run that script with `python` and the same arguments.

To check a change exactly as `loft-sim` serves it (same origin for `/configs` and `/ws`, no `public/data/` files needed), build it and run the simulator with it: `loft-sim ui build --install`, or `npm run build` and `LOFT_UI_DIR` as above.

## Build

```sh
npm run build    # type-check (tsc) and write the production build to dist/
npm run preview  # serve dist/ locally
```

`dist/` is what a release archives and what `loft-sim` serves. `loft-sim ui build` runs `npm ci` and `npm run build` here for you.

## Test

```sh
npm test         # Vitest suite (src/**/*.test.ts)
```

CI (`../.github/workflows/tests.yml`, job "Browser viewer (ui/)") runs `npm ci`, `npm run build` and `npm test` on Node 22 on pushes to main and on every pull request.

### Render smoke test (manual)

`npm run verify:render` drives the real app in a system Chrome (headless, WebGL via SwiftShader) to confirm the per-type UAV models render and that selecting a drone turns it solid red. It starts its own mock WS + Vite, captures `mock/render-check/{fleet,selected}.png`, and exits non-zero on failure.

It needs a system Chrome/Chromium (`puppeteer-core` downloads no browser); set `CHROME_PATH` to override auto-detection. If no Chrome is found it **skips** (exit 0). This is an opt-in local check — it is not part of `npm test` and not a CI gate.

### Performance benchmark (manual)

`npm run perf` measures per-frame CPU cost in a system Chrome against a recorded telemetry workload and compares it with a committed baseline; `npm run perf:record` re-captures the workload, and `npm run perf:diff` measures your working tree against `HEAD` (or two given commits). The method and its environment variables are documented at the top of `scripts/perf/perf-bench.mjs`.

## Documentation

The working docs in [`docs/`](docs/) describe the code as it is:

- [`docs/CONTEXT.md`](docs/CONTEXT.md) — architecture, data sources, scene layers, controls, known debt and open questions.
- [`docs/RENDER.md`](docs/RENDER.md) — the rendering pipeline: load-time scene assembly and the per-frame render loop, with where each piece of data lives.

`npm run docs` renders both to HTML next to the sources (`docs/*.html`, gitignored), with source-code links pinned to the current commit of the LOFT-Sim repository.

## Releases

A viewer release is a checksummed archive of `dist/` attached to a GitHub Release of the LOFT-Sim repository. Releasing does not change what users get; changing the pin does.

1. Set the new version in `package.json` and `package-lock.json` (`npm version X.Y.Z --no-git-tag-version` updates both without creating a commit or a tag) and merge the change to `main`.
2. Tag that commit `ui-vX.Y.Z` and push the tag:

   ```sh
   git tag ui-vX.Y.Z
   git push origin ui-vX.Y.Z
   ```

   [`../.github/workflows/ui-release.yml`](../.github/workflows/ui-release.yml) checks that the tag matches `package.json`, runs `npm ci`, `npm run build` and `npm test`, packages `dist/` as `loft-ui-vX.Y.Z.tar.gz` (the archive root holds `index.html`) with its `loft-ui-vX.Y.Z.tar.gz.sha256`, and attaches both to the `ui-vX.Y.Z` release. The run summary prints the values for the next step. Plain `v*` tags are reserved for `loft-sim` package releases and never trigger this workflow.
3. Adopt the release by changing the three constants in [`../loft/telemetry/web_ui_pin.py`](../loft/telemetry/web_ui_pin.py) together:

   ```python
   WEB_UI_REPO = "michigan-traffic-lab/LOFT-Sim"
   WEB_UI_VERSION = "vX.Y.Z"   # without the ui- tag prefix
   WEB_UI_SHA256 = "<contents of loft-ui-vX.Y.Z.tar.gz.sha256>"
   ```

   Verify with `loft-sim ui fetch --force` and a GUI run, and record the change in `../CHANGELOG.md`. Users receive the new viewer with the commit or `loft-sim` release that carries this pin.

The current pin, v0.10.0, is the build of the source imported into this folder; it was published before the source moved here, so its download URL still points at its original release location (`web_ui_pin.py` keeps that URL form for it). The first release built from this folder is `ui-v0.10.1`; `web_ui_pin.py` records its SHA-256 and says when to pin it.

## Project layout

```
public/
  data/
    network/  air-corridor + map OSM files (default and demo presets; not committed)
    demand/   demand-flow JSON (not committed)
    model/    per-type drone glTF models and their shadow profiles (committed)
  icons/      ground-marker SVG artwork (vertiport, contingency site, and CNS site badges)
src/
  data/       OSM/flow parsing, corridors, routes, projection
  geometry/   coordinate, corridor centerline/envelope, drone, ground icon, map geometry
  layer/      scene layer builders (map, environment, corridor, drone, ground icon)
  fleet/      fleet sources — frontend demo scheduling and telemetry-backed state
  telemetry/  websocket client and binary telemetry protocol
  scene/      FleetScene orchestration, camera rig, control panel, labels, HUD readouts
  main.ts     entry point: selects data source and mounts FleetScene
  constant.ts shared tunables; types.ts core scene/UAV types
scripts/      mock telemetry, glTF/shadow generators, docs, render and perf checks
docs/         working docs (CONTEXT.md, RENDER.md)
```

## Scene inputs

Files under `public/data/` are served by Vite at `/data/...` and copied into `dist/data/` during production builds. Only the UAV models and their shadow profiles are committed; the network, map and demand files are local (see [Develop](#develop)). In telemetry-backed runs under `loft-sim` the network, map and demand files are not used: the network and map come from `/configs`. The standalone scene loads:

- `data/network/airspace_network.osm` — default air-corridor network (also defines the scene bounds, ground size, and initial camera)
- `data/network/map.osm` — buildings, roads, trees (optional; the scene renders from the airspace network alone when it is absent)
- `data/demand/flow.json` — default flow demand (in-browser scheduling only)
- `data/model/quadrotor.gltf` — quadrotor UAV model (the default type; the demo fleet is all quadrotor)
- `data/model/fixedwing.gltf` — fixed-wing cargo UAV model
- `data/model/hybrid.gltf` — hybrid tilt-rotor VTOL cargo UAV model

Telemetry renders each drone as its vehicle type's model at that type's own physical size; unknown types and the demo fleet fall back to the quadrotor.

Ground markers are drawn from SVG artwork under `public/icons/`, rasterized once at startup into a shared texture and laid flat on the map as camera-oriented decals. `vertiport.svg` marks vertiport terminals; `cont_site.svg` marks contingency landing sites — optional standalone emergency-landing nodes tagged `node_type=cont_site`, rendered like vertiports (sim-side tags such as `max_landing_rate_per_hour` and `vehicle_access` are ignored by the UI); `nav_site.svg`, `comm_site.svg`, and `surv_site.svg` mark CNS sites — optional navigation / communication / surveillance ground stations tagged `node_type=nav_site|comm_site|surv_site` in the airspace network, whose `coverage_radius` tag (meters) additionally draws a translucent coverage dome and a ground ring at the exact extent. Because the artwork is mapped onto a disc whose rim is the viewBox's inscribed circle, **each icon must be a circular badge that fills its viewBox** — and since an SVG stroke straddles its path, the outer circle's radius is `half-viewBox − stroke-width / 2`.

Demo presets read `network/two_air_corridor.osm` / `demand/two_flow.json` and `network/stress_air_corridor.osm` / `demand/stress_flow.json` from the same folder.

## Controls

The Tweakpane panel has three sections:

- **Config Files** — upload a custom map, air-corridor, or demand file and **Reload scene**.
- **Controls** — Play/Pause, a discrete speed-multiplier slider, Camera mode (`Free` / `Follow selected UAV`), visibility toggles (vertiports, contingency sites, CNS sites, corridors, routes, flight envelopes, buildings, roads, trees, ground grid, labels), a **Grid Size** slider (reference-grid line spacing, its initial value sized to the scene), a **Shadows** on/off toggle (building/tree shadows plus drones' altitude-faded ground shadows), a **Reset view** button (animated fly-back to the initial camera framing), and **Reset simulation**.
- **Demo** — a preset dropdown (**None** / **Two Corridors** / **Stress Test**) that loads a frontend-only demo scene; **None** restores the default telemetry-backed scene.

Camera and selection:

- **Free mode:** right-drag to rotate, left-drag to pan, scroll to zoom, WASD/arrow keys to pan on the ground plane.
- **Follow mode:** chases the selected UAV from behind and above; requires a selection.
- **Selection:** left-click a UAV to select it; the HUD shows its ID, type, and corridor.

## Coordinate system

City-scale flat-earth projection: latitude → `x`, altitude → `y`, longitude → `z`. The shared origin is computed from the airspace network's nodes alone, so all geometry aligns and scene coordinates do not depend on the background map. The scene bounds and initial camera are derived from the airspace network — its node extent padded by 500 m on each side — and any base map is clipped to those bounds. The ground plane extends a further 150 m (`GROUND_PADDING_METERS`) so the clipped map sits inside a margin of bare ground. Helpers live in `src/data/osm.ts` and `src/geometry/coordinates.ts`.
