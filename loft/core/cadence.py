"""The one place a periodic cadence decides that it is due.

Every rate in the vehicle loop -- estimation, control, communication -- is
gated by the same comparison: has at least ``period`` elapsed since the last
one? Written the obvious way,

    now - last >= period

that comparison is wrong, because ``now`` is not exact. The simulation clock is
advanced by repeated ``self.time += dt``, and for a 0.2 s step the accumulated
value's delta is ``0.19999999999999996`` for long stretches -- 131 of the first
300 steps of the frozen paper run. A gate whose period equals the step
therefore rejects a due update roughly every other step and silently realizes
HALF the configured rate: measured over a 300 s paper run, 4436 of 5773
communication appends were 0.4 s apart with ``uncertainty.comm.update_rate``
configured at 5.0 Hz, and estimation and control slipped identically.

Commit ``9acfac0`` fixed this for the sub-step clock by comparing against
``period - 1e-9``. It left the macro-clock paths alone for bit-identity. This
module is that same fix, applied once, for every caller -- so there is no
second place for the shape to come back.

``legacy.float_exact_rate_gates`` restores the exact comparison for the frozen
reproduction scenario; see that scenario's ``simulation_config.xml``.
"""

from __future__ import annotations

from loft.config import settings

#: One nanosecond of simulated time. Any accumulation error large enough to
#: matter is many orders of magnitude below a real cadence period, and any gap
#: this close to the period is a due update, not an early one.
CADENCE_TOLERANCE_S = 1e-9


def is_due(
    last_time: float | None,
    now: float,
    period: float,
    *,
    on_macro_clock: bool = False,
) -> bool:
    """Whether a cadence of *period* is due at *now*.

    A cadence that has never fired is always due.

    ``on_macro_clock`` marks the caller whose period equals the macro step and
    which therefore reads the macro clock. That is the only case
    ``legacy.float_exact_rate_gates`` restores: the sub-step clock has been
    compared with a tolerance since ``9acfac0`` and must stay that way, or a
    cadence configured FASTER than the macro step starts slipping instead.
    """
    if last_time is None:
        return True
    if on_macro_clock and settings.active.legacy.float_exact_rate_gates:
        return now - last_time >= period
    return now - last_time >= period - CADENCE_TOLERANCE_S
