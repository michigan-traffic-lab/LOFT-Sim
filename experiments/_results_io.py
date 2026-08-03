"""Shared results-file loading for the paper analysis scripts.

Result artifacts are developer-local by policy: `.gitignore` excludes
`outputs/`, `experiments/*.json` and `*.jsonl`, so a fresh clone has the
pipeline and none of its data. The analysis scripts therefore have to fail
with an explanation rather than a bare `FileNotFoundError` traceback, or a
reader's first encounter with that policy is a stack trace.
"""

from __future__ import annotations

import json
import os
import sys


def load_results(path: str):
    """Load a results artifact, or exit with the reason it is not there."""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)

    partial = f"{path}.partial"
    hint = ""
    if os.path.exists(partial):
        hint = (
            f"\nA partial file exists at {partial} -- the grid is still "
            "running, or it stopped early.\n"
            f"Inspect it with: python experiments/check_ops_partial.py {partial}"
        )

    print(
        f"No results artifact at {path}.\n"
        "\n"
        "Result artifacts are not distributed with this repository: they are\n"
        "git-ignored, so a fresh clone has the pipeline and none of its data.\n"
        "The artifact behind the published Table V and Figures 4-5 exists\n"
        "only on the machine that produced it. See the 'Getting the results\n"
        "artifact' section of experiments/README.md.\n"
        "\n"
        "Generate one with:\n"
        f"    python experiments/run_ops_mode_comparison.py --workers 28 --out {path}\n"
        "\n"
        "Or point this script at an artifact you already have:\n"
        f"    {os.path.basename(sys.argv[0])} --in <path-to-results.json>"
        f"{hint}",
        file=sys.stderr,
    )
    raise SystemExit(2)
