"""Cross-strategy delay--spacing-margin trade space (review Option B).

At one demand level, every candidate parameter of every strategy family
becomes one point: x = accrued delay burden per generated request through
the fixed observation cutoff (ground-hold plus airborne, unfinished
requests included), y = P05 along-track gap (all-pair scope). Both axes are
medians across the calibration seeds with bootstrap 95% confidence
intervals; point labels give the parameter value. The operating points used
in the strategy comparison are highlighted.

Usage: python scripts/plot_ops_tradespace.py [--in outputs/ops_mode_comparison_v15.json] [--rate 280]
"""

from __future__ import annotations

import argparse
import os
import sys
import random
import statistics

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _results_io import load_results  # noqa: E402

plt.rcParams.update({
    "font.family": "Times New Roman",
    "mathtext.fontset": "stix",
    "font.size": 9.5,
    "axes.labelsize": 10,
    "xtick.labelsize": 9,
    "ytick.labelsize": 9,
    "legend.fontsize": 8.5,
})

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# One shared beta grid for every family (v16 unified parameterization).
BETAS = ["10.0", "15.0", "20.0", "30.0", "35.0", "40.0", "45.0", "60.0"]
FAMILIES = [
    ("4d", BETAS, dict(label="4-D FCFS", color="#1f77b4", marker="o",
                       tag_offset=(0, 8))),
    ("4d_opt", BETAS, dict(label="4-D Opt.", color="#9467bd", marker="s",
                           tag_offset=(-9, 5))),
    ("dcb", BETAS, dict(label="DCB FCFS", color="#d62728", marker="^",
                        tag_offset=(13, -3), labeled={"45", "60"})),
    ("dcb_heur", BETAS, dict(label="DCB Heur.", color="#e8880c", marker="D",
                            tag_offset=(-4, -14), labeled={"45", "60"})),
]
# Only cardinal betas get point labels; the grid is shared so intermediate
# points are self-evident from ordering along each curve. The DCB families
# skip labels in the compressed low-beta cluster (the open operating-point
# markers already locate beta=20 there).
LABELED_BETAS = {"10", "20", "45", "60"}
OPERATING_POINTS = {
    ("4d", "20.0"), ("4d_opt", "20.0"), ("dcb", "20.0"), ("dcb_heur", "20.0"),
}


def _runs(data, strategy, parameter, rate):
    out = []
    for row in data["results"]:
        if "error" in row:
            continue
        if (row["strategy"] == strategy and str(row["parameter"]) == str(parameter)
                and float(row["rate_per_hour"]) == float(rate)
                and row.get("profile", "uniform") == "uniform"
                and row.get("role", "calibration") in ("", "calibration")):
            out.append(row)
    return out


def _metric_pairs(rows):
    """(accrued delay burden, margin, censored) per run; margin = all-pair P05 gap.

    ``censored`` is True when the run's P05 gap fell above the safety
    accumulator's 1 km recording cap, so only a lower bound exists.  Those
    runs are plotted at the cap and flagged, never dropped: at wide beta the
    whole 4-D family sits there, and silently discarding them would delete a
    sweep point from the frontier.  Artifacts written before the saturation
    fix stored the overflow bin's edge (exactly 1001.0 m) as if it were a
    measurement; they are read here unchanged and simply appear uncensored.
    """
    pairs = []
    for row in rows:
        delay = row.get("fh_total_accrued_delay_per_request_s")
        margin = row.get("all_pair_gap_p05_m")
        censored = False
        if margin in (None, ""):
            margin = row.get("all_pair_gap_p05_m_censored_above")
            censored = True
        if delay in (None, "") or margin in (None, ""):
            continue
        pairs.append((float(delay), float(margin), censored))
    return pairs


def _boot_ci(values, n_boot=2000, seed=7):
    """Bootstrap 95% CI of the median."""
    rng = random.Random(seed)
    n = len(values)
    medians = sorted(
        statistics.median(rng.choices(values, k=n)) for _ in range(n_boot)
    )
    return medians[int(0.025 * n_boot)], medians[int(0.975 * n_boot)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--in", dest="inp",
                        default=os.path.join(REPO_ROOT, "outputs", "ops_mode_comparison.json"))
    parser.add_argument("--rate", type=float, default=280.0)
    parser.add_argument("--out-dir", default=os.path.join(REPO_ROOT, "outputs", "figures"))
    args = parser.parse_args()
    data = load_results(args.inp)
    os.makedirs(args.out_dir, exist_ok=True)

    fig, ax = plt.subplots(figsize=(3.5, 3.2))
    for strategy, parameters, style in FAMILIES:
        xs, ys, ylos, yhis, censored = [], [], [], [], []
        for parameter in parameters:
            rows = _runs(data, strategy, parameter, args.rate)
            pairs = _metric_pairs(rows)
            if len(pairs) < 10:
                continue
            delays = [p[0] for p in pairs]
            margins = [p[1] for p in pairs]
            xs.append(statistics.median(delays))
            ys.append(statistics.median(margins))
            lo, hi = _boot_ci(margins)
            ylos.append(lo)
            yhis.append(hi)
            point_censored = any(p[2] for p in pairs)
            censored.append(point_censored)
            if point_censored:
                n_censored = sum(1 for p in pairs if p[2])
                print(
                    f"  NOTE {style['label']} beta={parameter}: "
                    f"{n_censored}/{len(pairs)} runs have a P05 gap above the "
                    f"recording cap; the marker is a LOWER BOUND, not a "
                    f"measurement."
                )
        order = sorted(range(len(xs)), key=lambda i: float(parameters[i]))
        xs = [xs[i] for i in order]
        ys = [ys[i] for i in order]
        ylos = [ylos[i] for i in order]
        yhis = [yhis[i] for i in order]
        censored = [censored[i] for i in order]
        # Uncertainty as thin vertical whiskers (margin CI only); the delay
        # CI is omitted to keep the sweep structure readable.
        ax.errorbar(xs, ys, yerr=[[y - lo for y, lo in zip(ys, ylos)],
                                  [hi - y for y, hi in zip(ys, yhis)]],
                    color=style["color"], lw=0, elinewidth=0.8, capsize=0,
                    alpha=0.5, zorder=1)
        ax.plot(xs, ys, color=style["color"], lw=1.6, alpha=0.85, zorder=2,
                label=style["label"], marker=style["marker"], ms=4.8,
                markeredgecolor="white", markeredgewidth=0.4)
        # Right-censored margins (P05 gap above the recording cap) carry an
        # upward caret: the true value is at or above the plotted marker.
        cx = [x for x, flag in zip(xs, censored) if flag]
        cy = [y for y, flag in zip(ys, censored) if flag]
        if cx:
            ax.plot(cx, cy, linestyle="none", marker="^", ms=7.5,
                    markerfacecolor="none", markeredgecolor=style["color"],
                    markeredgewidth=1.0, zorder=3)
        # No point labels: the caption states that beta increases from
        # 10 s at the low-delay end of each curve to 60 s.

    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_ylim(bottom=42)
    ax.set_xticks([40, 100, 200, 400])
    ax.set_xticklabels(["40", "100", "200", "400"])
    ax.set_xlabel("total delay per generated request [s]")
    ax.set_ylabel("P05 along-track gap [m]")
    ax.legend(frameon=False, loc="upper left", handlelength=1.5,
              fontsize=8, borderaxespad=0.15, labelspacing=0.3)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(args.out_dir, f"case_ops_tradespace.{ext}"), dpi=200)
    plt.close(fig)
    print("trade-space figure written")


if __name__ == "__main__":
    main()
