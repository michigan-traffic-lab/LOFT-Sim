"""Shared helpers for the LOFT-Sim ACI examples."""

from __future__ import annotations

from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import aci  # noqa: E402


# The tutorial's own config lives beside the scripts, so the folder moves as a
# unit; scenario inputs inside it are repo-root-relative like every case file.
EXAMPLE_CONFIG = Path(__file__).resolve().parent / "config_aci.xml"
PREFERRED_OD_PAIRS = [
    ("M-Air", "Michigan Medicine"),
    ("Michigan Medicine", "M-Air"),
    ("Central Campus", "North Campus"),
    ("North Campus", "Central Campus"),
]


def start_headless(config_path: Path = EXAMPLE_CONFIG) -> None:
    """Start a headless ACI session with a config file."""
    aci.start(["loft", "-c", str(config_path), "--nogui"])


def close() -> None:
    """Close the current ACI session."""
    aci.close()


def vertiport_ids(snapshot: dict | None = None) -> list[str]:
    """Return vertiport IDs from the current snapshot."""
    del snapshot
    return aci.vertiport.getIDList()


def choose_od_pair(snapshot: dict | None = None) -> tuple[str, str]:
    """Choose a likely routable OD pair for the bundled North Campus network."""
    ids = set(vertiport_ids(snapshot))
    for origin, destination in PREFERRED_OD_PAIRS:
        if origin in ids and destination in ids:
            return origin, destination
    ordered = sorted(ids)
    if len(ordered) < 2:
        raise RuntimeError("The active network must contain at least two vertiports.")
    return ordered[0], ordered[1]


def print_metrics(label: str) -> None:
    """Print a compact one-line metrics summary."""
    metrics = aci.simulation.getStatistics()
    print(
        f"{label}: "
        f"time={aci.simulation.getTime():.1f}s, "
        f"active={metrics['active_vehicles']}, "
        f"spawned={metrics['spawned_vehicles']}, "
        f"completed={metrics['completed_vehicles']}, "
        f"planned={metrics['planned_requests']}, "
        f"interventions={metrics['aci_interventions']}"
    )


def submit_example_request(
    *,
    departure_time: float | None = None,
    priority_class: str = "example",
    priority_rank: int = 0,
    vehicle_type: str | None = None,
) -> dict:
    """Submit one request; the default no-strategic decision confirms it."""
    origin, destination = choose_od_pair()
    result = aci.request.submit(
        origin,
        destination,
        requested_departure_time=departure_time,
        priority_class=priority_class,
        priority_rank=priority_rank,
        vehicle_type=vehicle_type,
    )
    if not result.get("ok"):
        raise RuntimeError(f"Could not submit example request: {result}")
    return result

