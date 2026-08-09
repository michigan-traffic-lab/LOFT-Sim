from __future__ import annotations

import math

from loft.core.rng import DEMAND, active_random_streams


#: Arrival models whose process is described by a rate (``arrival_rate`` /
#: ``arrival_rate_per_hour``) or, equivalently, by a headway ``period``.
RATE_MODELS = {"poisson", "uniform"}
#: The canonical arrival-model vocabulary. ``uniform`` means evenly spaced
#: arrivals; the spacing comes from ``period`` or from a rate. There is no
#: ``period`` MODEL name: ``period`` is a parameter key and no word in the
#: demand vocabulary does double duty.
ARRIVAL_MODELS = RATE_MODELS | {"probability", "count"}


def normalize_arrival_model(value: object, *, default: str = "poisson") -> str:
    """Normalize a user-facing arrival model name."""
    text = str(value or default).strip().lower().replace("-", "_")
    if text not in ARRIVAL_MODELS:
        raise ValueError(
            f"Unsupported arrival_model '{value}'. "
            f"Use one of {', '.join(sorted(ARRIVAL_MODELS))}."
        )
    return text


def generate_arrival_times(
    stream: dict,
    horizon_s: float,
    *,
    simulation_begin_s: float = 0.0,
    rng=None,
) -> list[float]:
    """Generate departure request times for a normalized demand stream.

    ``rng`` is the caller's ``demand`` stream (:mod:`loft.core.rng`). It is an
    argument rather than a global because the demand process is the one every
    other subsystem's numbers used to hang off: this function draws a
    stream-length-dependent NUMBER of variates, so on the old shared global
    stream a single extra flow silently re-realized navigation, communication
    and actuator noise for the entire run.
    """
    horizon_s = float(horizon_s)
    if rng is None:
        rng = active_random_streams().numpy(DEMAND)
    begin_s, end_s = stream_time_window(
        stream,
        simulation_begin_s=simulation_begin_s,
        horizon_s=horizon_s,
    )
    if end_s <= begin_s:
        return []

    model = normalize_arrival_model(stream.get("arrival_model", "poisson"))
    if model == "poisson":
        rate = _positive_float(stream.get("arrival_rate", 0.0))
        if rate <= 0.0:
            return []
        times = []
        t = begin_s + float(rng.exponential(1.0 / rate))
        while t < end_s:
            times.append(float(t))
            t += float(rng.exponential(1.0 / rate))
        return times

    if model == "uniform":
        period = _period(stream)
        if period <= 0.0:
            return []
        return _periodic_times(begin_s, end_s, period)

    if model == "probability":
        probability = min(1.0, max(0.0, _positive_float(stream.get("probability", 0.0))))
        if probability <= 0.0:
            return []
        times = []
        second = math.ceil(begin_s - 1e-9)
        while second < end_s:
            if second >= begin_s - 1e-9 and rng.random() < probability:
                times.append(float(second))
            second += 1
        return times

    if model == "count":
        count = max(0, int(float(stream.get("count", 0) or 0)))
        if count <= 0:
            return []
        if count == 1:
            return [float(begin_s)]
        interval = (end_s - begin_s) / float(count)
        return [float(begin_s + i * interval) for i in range(count)]

    return []


def stream_time_window(
    stream: dict,
    *,
    simulation_begin_s: float = 0.0,
    horizon_s: float | None = None,
) -> tuple[float, float]:
    """Return the clipped absolute [begin, end) window for a stream."""
    begin_s = max(float(simulation_begin_s), _positive_float(stream.get("begin", simulation_begin_s)))
    raw_end = stream.get("end", "")
    if raw_end in {None, ""}:
        end_s = float("inf") if horizon_s is None else float(horizon_s)
    else:
        end_s = float(raw_end)
        if horizon_s is not None:
            end_s = min(end_s, float(horizon_s))
    return begin_s, end_s


def due_arrival_times(state: dict, start_s: float, end_s: float) -> list[float]:
    """Pop and return pre-generated arrival times due by ``end_s``.

    Returning the event timestamps lets online strategic policies retain the
    same desired-departure times consumed by pre-flight schedulers. The first
    stream event may lie on ``start_s``; after that, adjacent polling windows
    use ``(start_s, end_s]``.
    """
    times = state.get("times", [])
    index = int(state.get("index", 0))
    due = []
    start_s = float(start_s)
    end_s = float(end_s)
    while index < len(times) and float(times[index]) <= end_s + 1e-9:
        event_time = float(times[index])
        include_initial_boundary = index == 0 and event_time >= start_s - 1e-9
        if event_time > start_s + 1e-9 or include_initial_boundary:
            due.append(event_time)
        index += 1
    state["index"] = index
    return due


def expected_rate_per_sec(stream: dict, *, default_horizon_s: float = 3600.0) -> float:
    """Return a coarse expected rate used for compatibility metrics."""
    model = normalize_arrival_model(stream.get("arrival_model", "poisson"))
    if model in RATE_MODELS:
        rate = _positive_float(stream.get("arrival_rate", 0.0))
        if rate > 0.0:
            return rate
    period = _period(stream)
    if period > 0.0:
        return 1.0 / period
    if model == "probability":
        return min(1.0, max(0.0, _positive_float(stream.get("probability", 0.0))))
    if model == "count":
        count = max(0, int(float(stream.get("count", 0) or 0)))
        begin_s, end_s = stream_time_window(stream, horizon_s=default_horizon_s)
        if count > 0 and end_s > begin_s:
            return count / (end_s - begin_s)
    return 0.0


def _periodic_times(begin_s: float, end_s: float, period_s: float) -> list[float]:
    times = []
    t = float(begin_s)
    while t < end_s:
        times.append(float(t))
        t += float(period_s)
    return times


def _period(stream: dict) -> float:
    period = _positive_float(stream.get("period", 0.0))
    if period > 0.0:
        return period
    rate = _positive_float(stream.get("arrival_rate", 0.0))
    if rate > 0.0:
        return 1.0 / rate
    rate_per_hour = _positive_float(stream.get("arrival_rate_per_hour", 0.0))
    if rate_per_hour > 0.0:
        return 3600.0 / rate_per_hour
    return 0.0


def _positive_float(value: object) -> float:
    if value in {None, ""}:
        return 0.0
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0.0

