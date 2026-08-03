# Paper case-study experiments

This directory contains the exact pipeline behind the case study in the
LOFT-Sim paper ("Case Study: Trajectory-Based versus Aggregate-Based
Operation Management"): four policy implementations — 4-D reservation
(FCFS / optimized booking) and demand-capacity balancing (FCFS /
heuristic release with flow spreading) — compared on the Ann Arbor
corridor network in `example/scenarios/case_study/`.

The scenario definition is the paper's, but the simulator underneath it has
since been corrected in nine places, so **the numbers this pipeline produces
are not the published ones**. To reproduce those, use the
`archive/paper-reproduction` branch. Do not repoint this pipeline at
`example/scenarios/default/` either: that scenario is a different network and
demand.

Requires the `experiments` extra for plotting:

```bash
pip install -e .[experiments]
```

## Pipeline

| Script | Role |
| --- | --- |
| `run_ops_mode_comparison.py` | Experiment driver. Runs the full grid: calibration sweep (5 strategy variants x 8 conflict-point buffer values x 5 demand rates x seeds 0-9), held-out evaluation at the shared operating point (beta = 20 s, seeds 20-39, plus seeds 40-59 at 280 req/h), and a nonstationary-demand sensitivity case. 2,700 runs total. |
| `check_ops_partial.py` | Mid-run guardrail checker. Point it at a partial results file while the grid is running; it flags conservation violations, physical-overlap regressions, and terminal-service anomalies so a bad run can be killed early. |
| `merge_ops_results.py` | Key-checked merge of partial result files (e.g. a re-run strategy subset) into one artifact. |
| `summarize_ops_eval.py` | Held-out evaluation summary over the fixed-horizon metrics — the inputs behind the paper's Table V. Verifies each run's conservation identity before aggregating. |
| `plot_ops_tradespace.py` | Safety-efficiency trade-space figure (paper Fig. 4). |
| `plot_ops_mode_paper.py` | Three-panel strategy-comparison figure over demand (paper Fig. 5). |

## Getting the results artifact

**The results artifact behind the published numbers is not in this
repository, and never has been.** `.gitignore` excludes `outputs/`,
`experiments/*.json` and `*.jsonl` as a deliberate policy — this is the clean
release tree and result artifacts are developer-local — but that policy was
never paired with a distribution channel. So a fresh clone gets the six
scripts above and no data:

| | |
| --- | --- |
| Artifact | `outputs/ops_mode_comparison_paper.json`, ~11 MB |
| In git | No. Ignored by three separate rules, and never committed in any revision. |
| Distributed elsewhere | No. No release asset, no DOI, no download script. |
| Consequence | Paper Table V and Figures 4–5 cannot be verified or re-plotted without re-running the 2,700-run grid (hours to overnight). |

Nothing in the test suite depends on it, so CI and the golden runs are
unaffected; the gap is confined to re-deriving the published tables and
figures. The scripts now say so when the file is missing instead of raising a
bare `FileNotFoundError`.

Closing it properly means publishing the artifact rather than committing it.
In preference order:

1. **Attach it to the tagged GitHub release.** Release assets are not part of
   the clone, so the release tree stays clean, and the tag pins the artifact
   to the exact code that produced it. Add a `--fetch-paper-artifact` step or
   a one-line `curl` to this README.
2. **Deposit it in Zenodo and cite the DOI** from `CITATION.cff` and the
   paper. Best for archival citation; slowest to set up.
3. **Commit a reduced artifact.** The 11 MB is per-run detail; the aggregate
   rows behind Table V are a few hundred kB and would make the tables
   verifiable from a clone alone. This is the only option that changes what
   is committed, and it should not happen without an explicit decision.

Committing the full 11 MB file into the release tree is deliberately *not*
recommended, and has not been done.

## Reproducing the paper results

```bash
# 1. Quick pilot (8 runs) to validate the setup:
python experiments/run_ops_mode_comparison.py --pilot --workers 4 \
    --out outputs/ops_pilot.json

# 2. Full grid (2,700 runs). The optimized 4-D booking family dominates the
#    cost; expect several hours to overnight with ~28 workers on a 32-core
#    machine. Individual runs are seeded and deterministic.
python experiments/run_ops_mode_comparison.py --workers 28 \
    --out outputs/ops_mode_comparison.json

# 3. (Optional, while step 2 runs) check the partial file for early failures:
python experiments/check_ops_partial.py outputs/ops_mode_comparison.json.partial

# 4. Table V numbers:
python experiments/summarize_ops_eval.py --in outputs/ops_mode_comparison.json

# 5. Paper figures (written to outputs/figures/):
python experiments/plot_ops_tradespace.py --in outputs/ops_mode_comparison.json
python experiments/plot_ops_mode_paper.py --in outputs/ops_mode_comparison.json
```

Partial re-runs (e.g. one strategy) must use a separate `--out` file and be
merged with `merge_ops_results.py`, which refuses mismatched grid keys.

Runs are paired: every policy sees the same demand realization for a given
(rate, seed), so between-policy differences can be evaluated on paired
per-seed differences. Results in the paper are medians over replications
with bootstrap 95% confidence intervals.
