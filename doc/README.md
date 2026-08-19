# Documentation Site

This folder contains the GitHub Pages source for the LOFT-Sim documentation
website. The site should stay consistent with `README.md`, `paper/paper.tex`,
the runnable examples under `example/`, and the
implementation under `loft/`.

## Structure

- `_config.yml`: Jekyll site configuration
- `_data/docs_nav.yml`: source data for the homepage documentation map
- `index.md`: site landing page, workflow overview, and complete documentation map
- `getting-started.md`: installation and execution guide
- `airspace-network.md`: standardized OSM/JOSM airspace-network authoring guide
- `simulation.md`: simulation run guide and section index
- `simulation/model-library.md`: default operational model library and ACI override positioning
- `simulation/aci-runtime-control.md`: runtime control through ACI
- `tutorials/`: tutorial pages for first runs, configuration files, toy simulations, and ACI runtime control
- `simulation/batch-replication.md`: headless parallel random-seed replication guide
- `configuration.md`: configuration reference
- `configuration/operation-strategy.md`: declarative strategic/tactical/contingency strategy schema, examples, precedence, and legacy OSM-tag migration
- `aci.md`: public ACI guide and domain reference index
- `../example/`: runnable ACI examples for live state queries, external
  operational strategies, and runtime interventions
- `assets/css/style.scss`: light visual customization for the site theme
- `assets/img/loft-sim-icon.png` and `assets/img/loft-sim-icon-256.png`: selected LOFT-Sim icon used by the website, favicon, and repository README
- `_includes/custom-head.html`: MathJax loader and math-rendering configuration used by the Jekyll theme

The layout follows a SUMO-style navigation pattern: the homepage lists all
documentation pages, while each interior page's left rail shows only the local
page outline generated from headings.

## Runnable ACI Controller Examples

The repository-level `example/` folder is a companion learning resource for
the documentation website. It gives users concrete, executable scripts that
show how to use LOFT-Sim's programmable runtime override interface without
editing simulator internals. The Airspace Control Interface (ACI) is the sole
public interface for external real-time control. The examples use a normal
scenario configuration; ACI is not selected in XML and does not disable demand
generation.

| File | Purpose | Main interface concepts |
| --- | --- | --- |
| `../example/README.md` | User-facing overview of all examples and commands | ACI lifecycle, request ledger, vehicle and element overrides |
| `../example/tutorials/aci/common.py` | Shared helper functions for the example scripts | Session startup, preferred OD selection, compact state printing |
| `../example/tutorials/aci/01_basic_live_state.py` | Minimal session that submits a request, steps, and reads live state | `aci.start`, `aci.request`, `aci.simulationStep`, snapshots/statistics |
| `../example/tutorials/aci/02_request_override_strategy.py` | Toy runtime traffic manager that overrides request decisions | Request priority, confirm/delay/decline, decision provenance |
| `../example/tutorials/aci/03_runtime_control_strategy.py` | Runtime intervention example for corridors, vehicles, and environment | Typed overrides, clearing to baseline, live element state |

## Executable Documentation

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
  point. Helper modules such as `example/tutorials/aci/common.py` have none and are imported
  by the scripts anyway.
- Every ```` ```python ```` block in `README.md` and in every `.md` file under
  `doc/` and `example/`. Blocks in other languages are never executed:
  ```` ```bash ````, ```` ```xml ```` and ```` ```text ```` blocks are
  illustrative by nature and have no runner.

### Marking a block

Executable is the default — that is what makes drift fail. Two directives,
written as an HTML comment on the line immediately before the opening fence,
change it:

```text
<!-- loft-example: skip - reason the block cannot run standalone -->
<!-- loft-example: continue -->
```

`skip` excludes the block, and **the reason is mandatory**: without that rule
the directive becomes a way to silence a real failure. Use it for fragments
that are deliberately incomplete — a control-loop body, a single call shown
in isolation.

`continue` appends the block to the previous executable block in the same
file. A tutorial that develops one script across several fences then runs as
the single script the reader is meant to end up with, instead of needing every
fence to repeat the imports.

### One deliberate difference from the page

Documentation legitimately writes `aci.start(config_file=...)` without
`gui=False`, because a reader following the page interactively wants the
viewer. `tools/_loft_example_harness.py` forces those sessions headless so CI
does not download the web-UI bundle, bind a port and open a browser. It
changes how the snippet is displayed, never which API it calls — a renamed
key or a removed method still raises.

When updating ACI behavior, keep the example scripts, `../README.md`, and the
website pages for [ACI Runtime Control](simulation/aci-runtime-control.md) and
[ACI Reference](aci.md) aligned. The examples should remain short enough to
teach one concept at a time, but complete enough that users can run them
directly from the repository root.

## Publishing

The repository includes `.github/workflows/docs.yml` to deploy this folder through GitHub Pages using GitHub Actions.

## Math Rendering

The documentation renders math in the browser through MathJax in
`doc/_includes/custom-head.html`. The paper source in `../paper/` is now the
canonical home for the longer formulation material.

## Maintenance Checklist

When the paper or simulator changes, update:

- `../README.md` for the public project overview and quick-start workflow
- `../example/README.md` and the scripts under `../example/` when shared
  ACI actions, model metadata, or runtime-control behavior change
- `getting-started.md`, `simulation/runtime.md`,
  `simulation/model-library.md`, `simulation/aci-runtime-control.md`, and
  `simulation/batch-replication.md` for execution commands, visualization
  backends, default models, ACI control, batch replication, viewer controls,
  and live web-telemetry behavior
- `index.md` for the website landing page and current case-study summary
- `airspace-network.md` when OSM tags, corridor types, node types, or smoothing behavior change
- `simulation/architecture.md` when module boundaries or data flow change
- `configuration/*.md` when XML schema or defaults change
- `configuration/operation-strategy.md` (and the editor repository's
  tag-reference and validation pages) together when the
  static-network/strategy boundary or strategy schema changes
