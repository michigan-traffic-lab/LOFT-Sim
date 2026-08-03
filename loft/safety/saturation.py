"""Clamp / saturation reporting channel.

Why this exists
---------------
The scale-fragility audit's central structural finding was not any single
clamp, but that **nothing in the simulator ever notices one**. A configured
quantity that is floored, capped, quantized or replaced by a fallback simply
produces a different number, with no error, no warning and no record. The
audit pinned that on :mod:`loft.safety.contingency` being a no-op -- the one
layer whose job would have been to notice.

Why the channel is not *inside* the contingency layer
-----------------------------------------------------
:meth:`loft.safety.contingency.ContingencyLayer.evaluate` runs per vehicle,
per control update, and sees exactly one thing: a
:class:`~loft.models.MotionTarget`. That is the last link of the chain. Most
of the consequential clamps happen nowhere near it -- a comm-quality floor in
the environment model, a nav-quality floor in the estimator, an integer
capacity quantization in DCB admission, a histogram overflow bin in the output
writers. None of those is reachable from a motion target, and several run in
code that must not import the vehicle stack.

So the *channel* is this module: a dependency-free, process-level registry
that any layer can report into (it imports nothing from ``loft``, so there is
no cycle to any subsystem). :class:`~loft.safety.contingency.ContingencyLayer`
remains its owner and its vehicle-command reporter: it is the safety layer the
audit named, it is where a silently altered *command* becomes observable per
vehicle, and it exposes the whole registry to the runtime and to the public
ACI read model.

Contract
--------
**Reporting never changes a value.** Every call site computes exactly what it
computed before and then, only when the clamp actually bound, describes what
happened. Removing every ``report_saturation`` call must leave every number
identical -- that property is what makes it safe to add these calls to hot
paths and to a frozen reproduction artifact.

Records are aggregated by ``(channel, kind)`` with a count and the most
extreme requested value, never appended one-per-event: an unbounded event log
is the failure mode of ``policy_manager.decision_log`` (audit C15), and a
per-step clamp would flood it within seconds.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Kinds of silent alteration.  The vocabulary is closed so a reader can group
# records without parsing prose.
KIND_FLOOR = "floor"
KIND_CEILING = "ceiling"
KIND_FALLBACK = "fallback"
KIND_OVERFLOW = "overflow"
KIND_QUANTIZATION = "quantization"
KINDS = frozenset(
    {KIND_FLOOR, KIND_CEILING, KIND_FALLBACK, KIND_OVERFLOW, KIND_QUANTIZATION}
)

# Defensive bound on distinct (channel, kind) pairs.  Channels are authored
# string literals, so this can only be reached by a bug that builds channel
# names dynamically; when it is, the registry says so rather than growing.
MAX_CHANNELS = 512


@dataclass
class SaturationRecord:
    """One ``(channel, kind)`` pair, aggregated over the whole run."""

    channel: str
    kind: str
    count: int = 0
    first_time: float | None = None
    last_time: float | None = None
    # The requested value furthest outside the limit, and what it became.
    extreme_requested: float | None = None
    extreme_effective: float | None = None
    limit: float | None = None
    detail: str = ""

    def as_dict(self) -> dict:
        return {
            "channel": self.channel,
            "kind": self.kind,
            "count": int(self.count),
            "first_time": self.first_time,
            "last_time": self.last_time,
            "extreme_requested": self.extreme_requested,
            "extreme_effective": self.extreme_effective,
            "limit": self.limit,
            "detail": self.detail,
        }


@dataclass
class SaturationRegistry:
    """Aggregated record of every silently clamped quantity in a run."""

    _records: dict[tuple[str, str], SaturationRecord] = field(default_factory=dict)
    _overflowed: bool = False

    def report(
        self,
        channel: str,
        *,
        kind: str,
        requested=None,
        effective=None,
        limit=None,
        detail: str = "",
        time_s=None,
    ) -> None:
        """Record that *channel* silently altered a value. Never mutates it."""
        key = (str(channel), str(kind))
        record = self._records.get(key)
        if record is None:
            if len(self._records) >= MAX_CHANNELS:
                self._overflowed = True
                return
            record = SaturationRecord(channel=key[0], kind=key[1], limit=limit,
                                      detail=detail)
            self._records[key] = record
            record.first_time = None if time_s is None else float(time_s)
        record.count += 1
        if time_s is not None:
            record.last_time = float(time_s)
            if record.first_time is None:
                record.first_time = float(time_s)
        if detail and not record.detail:
            record.detail = detail
        if limit is not None:
            record.limit = float(limit)
        if requested is not None:
            requested = float(requested)
            reference = record.extreme_effective
            if reference is None and limit is not None:
                reference = float(limit)
            previous = record.extreme_requested
            if previous is None or (
                reference is not None
                and abs(requested - reference) > abs(previous - reference)
            ):
                record.extreme_requested = requested
                if effective is not None:
                    record.extreme_effective = float(effective)
            elif reference is None and previous is None:
                record.extreme_requested = requested
        if effective is not None and record.extreme_effective is None:
            record.extreme_effective = float(effective)

    @property
    def total_events(self) -> int:
        return sum(record.count for record in self._records.values())

    @property
    def channel_limit_reached(self) -> bool:
        """True when distinct channels exceeded :data:`MAX_CHANNELS`."""
        return self._overflowed

    def records(self) -> list[dict]:
        """Every record, sorted by descending event count then channel name."""
        return [
            record.as_dict()
            for record in sorted(
                self._records.values(),
                key=lambda item: (-item.count, item.channel, item.kind),
            )
        ]

    def summary_lines(self) -> list[str]:
        """One human-readable line per record, for a run-end report."""
        lines = []
        for record in self.records():
            bound = "" if record["limit"] is None else f" limit={record['limit']:g}"
            worst = (
                ""
                if record["extreme_requested"] is None
                else f" worst={record['extreme_requested']:g}"
                f"->{record['extreme_effective']:g}"
                if record["extreme_effective"] is not None
                else f" worst={record['extreme_requested']:g}"
            )
            detail = f" -- {record['detail']}" if record["detail"] else ""
            lines.append(
                f"{record['channel']} [{record['kind']}] x{record['count']}"
                f"{bound}{worst}{detail}"
            )
        if self._overflowed:
            lines.append(
                f"(more than {MAX_CHANNELS} distinct saturation channels; "
                "further channels were not recorded)"
            )
        return lines

    def clear(self) -> None:
        self._records.clear()
        self._overflowed = False


_REGISTRY = SaturationRegistry()


def saturation_registry() -> SaturationRegistry:
    """The process-wide registry every layer reports into."""
    return _REGISTRY


def report_saturation(
    channel: str,
    *,
    kind: str,
    requested=None,
    effective=None,
    limit=None,
    detail: str = "",
    time_s=None,
) -> None:
    """Report one silent clamp to the process-wide registry.

    Call this only on the branch where the clamp actually bound, so the
    unclamped path stays free of bookkeeping. This function returns ``None``
    and must never be used to compute a value.
    """
    _REGISTRY.report(
        channel,
        kind=kind,
        requested=requested,
        effective=effective,
        limit=limit,
        detail=detail,
        time_s=time_s,
    )


def reset_saturation() -> None:
    """Clear the process-wide registry (start of a run, or between tests)."""
    _REGISTRY.clear()
