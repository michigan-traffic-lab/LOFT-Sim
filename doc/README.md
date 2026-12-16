# Documentation Site

This folder is the Jekyll source of the public LOFT-Sim website
(<https://michigan-traffic-lab.github.io/LOFT-Sim/>): the product landing page
and the documentation for LOFT-Sim and LOFT-Edit. `.github/workflows/docs.yml`
builds and deploys it with GitHub Pages on every push to `main` that touches
`doc/`.

The site must stay consistent with the root `README.md`, the runnable examples
under `example/`, the implementation under `loft/`, the browser viewer under
`ui/`, and the editor (LOFT-Edit) under `editor/`.

## Size discipline

This repository keeps its full history, so nothing large goes in here:

- Screenshots are re-encoded before they are added: at most ~1800 px wide,
  WebP for map/UI screenshots, optimised PNG for diagrams and small dialogs.
  A page figure should be well under 1 MB; the whole `figures/` tree is about
  9 MB.
- Videos are never committed. The landing-page demo is referenced by URL.
- Generated outputs, build products (`_site/`) and local tooling stay out.

## Structure

```text
doc/
  _config.yml            Jekyll settings; header_pages defines the top navigation
  _data/docs_nav.yml     full documentation map (sections and pages)
  _layouts/default.html  the base layout: landing page, docs pages, search modal, footer
  _layouts/page.html     docs pages without their own `# ` heading: shows `title` as the H1
  _includes/             MathJax include (currently unused by the layout)
  assets/css/style.scss  shared styling (minima base + docs), imports product styles
  _sass/_product.scss    all product-page styles, with a light and a dark color set
  assets/js/docs.js      navigation, theme switch, demo video, section numbers, TOC, search
  assets/img/            LOFT-Sim icons
  figures/landing/       landing-page diagrams, architecture figure and demo poster
  figures/simulator/     simulator screenshots
  figures/editor/        LOFT-Edit screenshots
  search-index.json      Liquid template that emits the search index at build time

  index.md               product landing page
  documentation.md       documentation home ("Introduction")
  getting-started.md     install, run the sample, understand a scenario, build your own
  installation.md        LOFT-Sim + LOFT-Edit installation and environment binding
  glossary.md            terms used across the site, linked from the pages that use them
  troubleshooting.md     Troubleshooting & FAQ for the simulator and the setup
  tutorials.md, tutorials/        simulator tutorials (first run, config files, ACI)
  airspace-editor.md, airspace-editor/   LOFT-Edit manual, grouped in docs_nav.yml as
                         Get started / How-to / Reference:
    user-guide/          the end-to-end workflow, workflow checklist, create a
                         project, drawing, presets, Object Schema panel, routes,
                         demand panel, validation, export, locate, filter
    configuration/       CNS infrastructure, smoothing, simulation configuration
                         and demand pages of the editor
    network-editing/objects.md   Airspace Objects (reference)
    reference/           tags and relations, project structure, validation rules
    tutorials/real-world-project.md, visualization.md, troubleshooting.md
  simulation.md, simulation/      simulator manual (Running simulations: CLI, viewer,
                         example cases, batch, outputs; Concepts: architecture,
                         traffic model, model library)
  configuration.md, configuration/ input-file reference (simulation, demand, operation
                         strategy, additional, CNS infrastructure file)
  airspace-network.md    the OSM network contract read by the loader
  aci.md, aci/           Airspace Control Interface reference
```

Every page carries `permalink:` front matter; internal links use
`{{ '/path/' | relative_url }}` (or `../path/` relative links), never raw
`.md` file names, so they resolve under the GitHub Pages base path.

When a page moves, keep its old file as a redirect stub: front matter
`layout: default`, the OLD `permalink`, `redirect_to:` the new URL and
`search: false`, plus one line linking the new page. Point `redirect_to` at a
real page, never at another stub, and link the new page directly everywhere
else (navigation, other pages, `HelpLinks.java`). Old bookmarks keep working,
and so do the panel help buttons of LOFT-Edit releases already installed,
which open fixed URLs (`HelpLinks.java` in the LOFT-Edit plugin).

The redirect script in `_layouts/default.html` appends the incoming
`#fragment` only when `redirect_to` has none, so an old deep link lands on the
same section of the new page. A `redirect_to` that names a section itself
(`.../cns-infrastructure/#from-site-to-simulation-effect`) is used as written
and the incoming `#fragment` is dropped: that stub stands for one section of
the new page, and the target URL never gets two fragments.

The stubs, and the page each one redirects to:

| Stub file | Redirects to |
| --- | --- |
| `airspace-editor/cns-infrastructure-structure.md` | `/airspace-editor/configuration/cns-infrastructure/#from-site-to-simulation-effect` |
| `airspace-editor/configuration.md` | `/airspace-editor/reference/project-structure/` |
| `airspace-editor/network-authoring.md` | `/airspace-editor/network-editing/objects/` |
| `airspace-editor/network-authoring/objects.md` | `/airspace-editor/network-editing/objects/` |
| `airspace-editor/network-authoring/routes-and-smoothing.md` | `/airspace-editor/user-guide/create-routes/` |
| `airspace-editor/network-editing.md` | `/airspace-editor/network-editing/objects/` |
| `airspace-editor/network-editing/routes-and-smoothing.md` | `/airspace-editor/user-guide/create-routes/` |
| `airspace-editor/reference.md` | `/airspace-editor/` |
| `airspace-editor/tutorials.md` | `/airspace-editor/tutorials/real-world-project/` |
| `airspace-editor/user-guide.md` | `/airspace-editor/` |
| `airspace-editor/validation.md` | `/airspace-editor/user-guide/validate/` |
| `configuration/vehicle-profile-config.md` | `/configuration/additional-config/` |
| `simulation/aci-runtime-control.md` | `/aci/` |
| `simulation/traffic-model-architecture.md` | `/simulation/architecture/` |

The product page uses small, editable SVG illustrations for airspace resources
and vehicle execution. Resource and vehicle readouts are labeled illustrative;
they are not live simulation telemetry. The original architecture diagram is
retained on the product page. Desktop browser use is the primary layout target.
The product page has a light and a dark theme: the layout sets
`<html data-theme>` from the visitor's saved choice or system setting, and
`_product.scss` defines one set of `--lp-*` color properties per theme. The
two-layer figure and the terminal panel keep a dark panel in both themes, and
the architecture card stays light, because their images are drawn for those
backgrounds.
Preserve the established project wording when refining visuals and typography;
do not rewrite technical claims or add explanatory copy without checking the
maintained project materials and the project owner's intended meaning.
Reuse the existing SVG icon symbols instead of adding raster icon packs.

## Local preview

GitHub Pages builds the site with Jekyll (Ruby). If Ruby is not available
locally, pushing a branch and reading the Actions log is the authoritative
check. A static link check that needs only Python is quick to write: collect
every `permalink`, then verify each `relative_url`, markdown and HTML link
resolves to a page or an asset.

## Executable documentation

CI runs every example script and every runnable ```` ```python ```` block on
this site against the real simulator, so a page that references an API which
no longer exists fails the build. Reproduce a CI failure locally with the same
command CI uses:

```bash
python tools/run_doc_examples.py            # everything
python tools/run_doc_examples.py --list     # what runs, and why anything does not
python tools/run_doc_examples.py --docs     # documentation blocks only
python tools/run_doc_examples.py --scripts  # example scripts only
python tools/run_doc_examples.py -k toy     # one unit, by substring
```

The same units are reported one-per-test by `tests/test_doc_examples.py`, so
`python -m pytest tests/test_doc_examples.py` works too.

### What runs

- Every `.py` under `example/` that has an `if __name__ == "__main__":` entry
  point. Helper modules such as `example/tutorials/aci/common.py` have none and
  are imported by the scripts anyway.
- Every ```` ```python ```` block in `README.md` and in every `.md` file under
  `doc/` and `example/`. Blocks in other languages are never executed:
  ```` ```bash ```` and ```` ```text ```` blocks are illustrative and have no
  runner. ```` ```xml ```` blocks are not executed either, but they are
  validated; see [XML blocks](#xml-blocks).

### Marking a block

Executable is the default. Two directives, written as an HTML comment on the
line immediately before the opening fence, change it:

```text
<!-- loft-example: skip - reason the block cannot run standalone -->
<!-- loft-example: continue -->
```

`skip` excludes the block, and **the reason is mandatory**. Use it for
fragments that are deliberately incomplete, such as a control-loop body.
`continue` appends the block to the previous executable block in the same
file, so a tutorial that develops one script across several fences runs as the
single script the reader ends up with.

Documentation blocks that start an ACI session pass `gui=False` explicitly so
that neither a reader nor CI opens the browser viewer by accident.

`tests/test_doc_examples.py` also guards the guard: it fails when fewer than
10 runnable documentation blocks are found. Keep complete, runnable sessions
on the pages (for example the Minimal Example of the request domain) rather
than marking them `skip`.

### XML blocks

`tests/test_doc_xml_blocks.py` validates every ```` ```xml ```` block under
`doc/` and in `README.md` against the XSD in `schema/` that its root element
selects (the table `ROOT_TO_SCHEMA` in `tools/generate_xsd.py`). A fragment or
an OpenStreetMap snippet needs a directive, written like the `loft-example`
ones on the line immediately before the opening fence:

```text
<!-- loft-xml: inside <simulation_config> -->
<!-- loft-xml: inside <demand_config><flows> -->
<!-- loft-xml: inside <operation_strategy strategy_id="example" schema_version="2.0"> -->
<!-- loft-xml: illustrative - reason the block has no LOFT schema -->
```

`inside` wraps the fragment in the named elements, outermost first and with
any attributes the schema requires, before validating it. `illustrative`
skips the block; the reason is mandatory, and it is meant for OpenStreetMap
data, which no LOFT schema covers. A block with no schema and no directive
fails. The schema accepts any string as an ID, so give an `element_id` in an
operation-strategy example a real value from a shipped network, such as
`example/scenarios/default/`: a run rejects an `element_id` that matches no
element.

## Maintenance checklist

When the simulator, the editor or the paper changes, update:

- `../README.md` for the public project overview and quick-start commands
- `index.md` (landing page) for scope, feature claims, the case-study
  summary and the citation
- `getting-started.md` and `installation.md` for commands, default scenario,
  and the install/binding procedure of the simulator and the editor
- `simulation/*.md` for the CLI, viewer, default models, batch replication,
  outputs and architecture
- `simulation/runtime.md`, `simulation/cli.md`, `installation.md` and
  `../ui/README.md` when the browser viewer in `../ui/`, the `loft-sim ui`
  commands or the pinned viewer release change
- `configuration/*.md` and `airspace-network.md` when an XML or OSM contract
  changes (keys, defaults, retired spellings)
- `aci.md` and `aci/*.md` together with `../example/tutorials/aci/` when ACI
  methods or semantics change
- `airspace-editor/**` when LOFT-Edit menus, dialogs, presets, validation
  rules or the exported package change (check the plugin's `tr("...")`
  labels under `editor/plugin/src/main/java/` and the launcher and
  command-line tools under `editor/src/loft_edit/`)
- `_data/docs_nav.yml` and `_config.yml` `header_pages` when pages are added,
  renamed or removed

## Browser viewer releases

The browser viewer's source is `../ui/` (see `../ui/README.md`). Its build is
not committed: `loft-sim` downloads the release pinned in
`loft/telemetry/web_ui_pin.py`. Viewer releases use `ui-vX.Y.Z` tags; plain
`v*` tags are reserved for `loft-sim` package releases. Paths below are from
the repository root.

1. Set the new version in `ui/package.json` and `ui/package-lock.json`
   (`npm version X.Y.Z --no-git-tag-version` inside `ui/` updates both
   without creating a commit or a `vX.Y.Z` tag) and merge the change to
   `main`.
2. Tag that commit `ui-vX.Y.Z` and push the tag.
   `.github/workflows/ui-release.yml` checks that the tag matches
   `ui/package.json`, builds and tests `ui/`, and attaches
   `loft-ui-vX.Y.Z.tar.gz` and `loft-ui-vX.Y.Z.tar.gz.sha256` to the
   `ui-vX.Y.Z` GitHub Release.
3. Users keep the previous viewer until the pin changes. To ship the new one,
   set the three constants in `loft/telemetry/web_ui_pin.py` together, as the
   workflow's run summary prints them:
   `WEB_UI_REPO = "michigan-traffic-lab/LOFT-Sim"`,
   `WEB_UI_VERSION = "vX.Y.Z"` (without the `ui-` prefix) and
   `WEB_UI_SHA256` (the published checksum). Check the pin with
   `loft-sim ui fetch --force`.
4. Record the change in `../CHANGELOG.md`, and update `simulation/runtime.md`
   when the viewer's panels or controls changed.
