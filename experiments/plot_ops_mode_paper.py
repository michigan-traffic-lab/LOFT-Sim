"""Final paper figures for the operation-management case study.

Fixed-horizon protocol (v15 data): every run covers a fixed 3,600-s
observation window with demand active throughout and no drain phase, so the
strategy comparison reads on finite-horizon productivity and burden:

(a) completed requests within the observation window vs. offered demand
    (paired-bootstrap 95% CIs, evaluation seeds);
(b) accrued delay burden per generated request -- ground-hold exposure and
    accrued airborne delay side by side (unfinished requests included);
(c) end-of-window system state at the highest demand: stacked counts of
    completed / airborne / ground-held / rejected (conserves N_req);
(d) strategic computation time per request (log scale).

Usage: python scripts/plot_ops_mode_paper.py [--in outputs/ops_mode_comparison_v15.json]
"""

from __future__ import annotations

import argparse
import json
import os
import statistics

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

# Figures are sized at their FINAL print dimensions (IEEE column 3.5 in,
# two-column span ~6.6 in) so fonts render 1:1 at the sizes set here,
# matching the 9-10 pt body text instead of being scaled down.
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

RATES = [120.0, 160.0, 200.0, 240.0, 280.0]
SVC_PARAMS = ["svc0.2", "svc0.4", "svc0.6", "svc0.8", "svc1.0"]

STRATEGY_STYLE = {
    "4d": dict(label="4-D FCFS", color="#1f77b4", marker="o", ls="-"),
    "4d_opt": dict(label="4-D Opt.", color="#9467bd", marker="s", ls="-"),
    "dcb": dict(label="DCB FCFS", color="#d62728", marker="^", ls="-"),
    "dcb_heur": dict(label="DCB Heur.", color="#e8880c", marker="D", ls="-"),
}


def _rows(data, strategy, parameter, rate):
    for row in data["results"]:
        if "error" in row:
            continue
        if (row["strategy"] == strategy and str(row["parameter"]) == str(parameter)
                and float(row["rate_per_hour"]) == float(rate)):
            yield row


def _med(data, strategy, parameter, rate, key):
    values = []
    for row in _rows(data, strategy, parameter, rate):
        value = row.get(key)
        if value in (None, ""):
            continue
        values.append(float(value))
    return statistics.median(values) if values else float("nan")


def _total_delay(data, strategy, parameter, rate):
    values = []
    for row in _rows(data, strategy, parameter, rate):
        values.append(float(row.get("mean_ground_delay_s") or 0.0)
                      + float(row.get("mean_airborne_delay_s") or 0.0))
    return statistics.median(values) if values else float("nan")


def figure_frontier(data, out_dir):
    fig, ax = plt.subplots(figsize=(3.5, 3.0))
    rate_colors = plt.cm.viridis([i / (len(RATES) - 1) for i in range(len(RATES))])

    for rate, color in zip(RATES, rate_colors):
        throughput, separation = [], []
        for parameter in SVC_PARAMS:
            throughput.append(_med(data, "dcb", parameter, rate, "completed"))
            separation.append(_med(data, "dcb", parameter, rate, "min_separation_m"))
        ax.plot(throughput, separation, marker="o", ms=4.5, lw=1.4, color=color,
                label=f"{rate:g} req/h demand")
        # Mark the physical-capacity end point of each frontier.
        ax.plot(throughput[-1], separation[-1], marker="o", ms=9, mfc="none",
                mec=color, mew=1.3)

    ax.axhline(10.0, color="#d62728", lw=1.1, ls="--")
    ax.text(ax.get_xlim()[0], 14, " 10 m breach threshold", color="#d62728",
            fontsize=8.5, va="bottom")
    ax.set_ylim(bottom=0)
    ax.set_xlabel("served operations [ops/h]")
    ax.set_ylabel("minimum separation [m]")
    ax.legend(frameon=False, loc="upper right", handlelength=1.6,
              borderaxespad=0.1)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(out_dir, f"case_ops_dcb_frontier.{ext}"), dpi=200)
    plt.close(fig)


def _boot_ci(values, n_boot=2000, seed=7):
    import random as _random
    rng = _random.Random(seed)
    n = len(values)
    medians = sorted(
        statistics.median(rng.choices(values, k=n)) for _ in range(n_boot)
    )
    return medians[int(0.025 * n_boot)], medians[int(0.975 * n_boot)]


def _eval_rows(data, strategy, parameter, rate, profile="uniform"):
    out = []
    for row in data["results"]:
        if "error" in row:
            continue
        if (row["strategy"] == strategy and str(row["parameter"]) == str(parameter)
                and float(row["rate_per_hour"]) == float(rate)
                and row.get("profile", "uniform") == profile
                and row.get("role", "") == "evaluation"):
            out.append(row)
    return out


def _med_ci_arrays(rows_per_rate, value_of):
    """Median plus asymmetric bootstrap CI arrays across the rate axis."""
    med, lo, hi = [], [], []
    for rows in rows_per_rate:
        values = [value_of(r) for r in rows]
        values = [v for v in values if v == v]
        if not values:
            med.append(float("nan")); lo.append(0.0); hi.append(0.0)
            continue
        m = statistics.median(values)
        ci = _boot_ci(values)
        med.append(m)
        lo.append(m - ci[0])
        hi.append(ci[1] - m)
    return med, lo, hi


def figure_strategies(data, out_dir):
    """Three panels versus demand, one per evaluation dimension: total delay
    (efficiency, +CI), P05 along-track gap (safety, +CI), and strategic
    computation time (scalability). Completed-request counts and the
    end-of-window state four-tuple live in the results table."""
    reps = [("4d", "20.0"), ("4d_opt", "20.0"), ("dcb", "20.0"), ("dcb_heur", "20.0")]
    fig, (ax_delay, ax_gap, ax_cpu) = plt.subplots(1, 3, figsize=(7.0, 2.6))
    handles = []
    for strategy, parameter in reps:
        style = STRATEGY_STYLE[strategy]
        rows_per_rate = [_eval_rows(data, strategy, parameter, rate) for rate in RATES]

        med, lo, hi = _med_ci_arrays(
            rows_per_rate,
            lambda r: float(r.get("fh_total_accrued_delay_per_request_s") or 0.0))
        handle = ax_delay.errorbar(
            RATES, med, yerr=[lo, hi], ms=4.5, lw=1.4, elinewidth=0.9,
            capsize=2.0, label=style["label"], color=style["color"],
            marker=style["marker"], ls=style["ls"])
        handles.append(handle)

        med, lo, hi = _med_ci_arrays(
            rows_per_rate,
            lambda r: float(r.get("all_pair_gap_p05_m") or float("nan")))
        ax_gap.errorbar(
            RATES, med, yerr=[lo, hi], ms=4.5, lw=1.4, elinewidth=0.9,
            capsize=2.0, color=style["color"], marker=style["marker"],
            ls=style["ls"])

        med, _, _ = _med_ci_arrays(
            rows_per_rate,
            lambda r: float(r.get("strategic_compute_per_request_ms") or float("nan")))
        ax_cpu.plot(RATES, med, ms=4.5, lw=1.4, color=style["color"],
                    marker=style["marker"], ls=style["ls"])

    ax_delay.set_ylabel("total delay [s/request]")
    ax_gap.set_ylabel("P05 gap [m]")
    ax_cpu.set_ylabel("strategic comp. time [ms/request]")
    ax_cpu.set_yscale("log")
    for ax in (ax_delay, ax_gap, ax_cpu):
        ax.set_xlabel("demand [requests/h]")
        ax.set_xticks(RATES)
        ax.set_xticklabels([f"{r:g}" for r in RATES], fontsize=8.5)
        ax.spines[["top", "right"]].set_visible(False)
    fig.legend(handles=handles, frameon=False, ncols=4, loc="upper center",
               bbox_to_anchor=(0.5, 1.0), handlelength=1.8,
               columnspacing=1.2, fontsize=8.5)
    fig.tight_layout(rect=(0, 0, 1, 0.90), w_pad=1.2)
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(out_dir, f"case_ops_mode_comparison.{ext}"), dpi=200)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--in", dest="inp",
                        default=os.path.join(REPO_ROOT, "outputs", "ops_mode_comparison.json"))
    parser.add_argument("--out-dir",
                        default=os.path.join(REPO_ROOT, "outputs", "figures"))
    args = parser.parse_args()

    data = json.load(open(args.inp))
    os.makedirs(args.out_dir, exist_ok=True)
    figure_strategies(data, args.out_dir)
    print(f"figures written to {args.out_dir}")


if __name__ == "__main__":
    main()
