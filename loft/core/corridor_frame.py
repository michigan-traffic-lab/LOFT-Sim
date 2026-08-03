"""The one place a corridor's local along-track frame is derived.

Two independent copies of this geometry used to exist -- one in the dynamics
module (:mod:`loft.dynamics.corridor_six_dof`) and one in the guidance module
(:mod:`loft.guidance.corridor_guidance`).  Both built the tangent from a fixed
**forward** 1 m lookahead and both fell back to a hardcoded ``(1, 0, 0)`` when
that lookahead degenerated.  It degenerates for real: ``_hold_at_corridor_end``
writes ``dist_on_path = corridor.length`` exactly, so the forward window has
zero extent and a due-North corridor silently reported a due-East tangent.  The
guidance normal rotates with it, which turned a small lateral error into a
several-hundred-metre one and produced a 191.6 m/s airspeed command -- six times
the vehicle envelope -- on the frozen paper scenario.

Two fixes, both in this one helper so neither path can drift from the other:

* the lookahead window **slides back** instead of shrinking, so it always spans
  the same baseline and never has zero extent while the corridor has length;
* ``(1, 0, 0)`` is returned only for a corridor with no extent at all, where no
  direction exists to report.

``legacy.forward_only_corridor_tangent`` restores the old forward-only window
for the frozen reproduction scenario; see that scenario's
``simulation_config.xml``.
"""

from __future__ import annotations

import math

from loft.config import settings

#: Baseline of the finite-difference window used to estimate the tangent.
#: A corridor shorter than this uses its whole length instead.
DEFAULT_TANGENT_LOOKAHEAD_M = 1.0

#: Reported when a corridor has no extent, so no direction exists.
_DEGENERATE_TANGENT = (1.0, 0.0, 0.0)


def corridor_tangent(
    corridor,
    dist_on_path: float,
    *,
    lookahead_m: float = DEFAULT_TANGENT_LOOKAHEAD_M,
) -> tuple[float, float, float]:
    """Return the unit 3-D tangent of *corridor* at *dist_on_path*.

    The finite-difference window has a fixed ``lookahead_m`` baseline.  Near
    the corridor end the window slides backward rather than shrinking, so the
    tangent at ``dist_on_path == corridor.length`` is the direction of the last
    ``lookahead_m`` of the corridor -- the vehicle's actual heading there --
    instead of a degenerate fallback.
    """
    length = float(getattr(corridor, "length", 0.0) or 0.0)
    d0 = min(max(0.0, float(dist_on_path)), length)
    span = min(float(lookahead_m), length)
    if span <= 0.0:
        return _DEGENERATE_TANGENT

    if settings.active.legacy.forward_only_corridor_tangent:
        # Reproduction pin: the historical forward-only window, which has zero
        # extent at the corridor end and falls through to the fallback there.
        d_end = min(length, d0 + float(lookahead_m))
        d_start = d0
    else:
        d_end = min(length, d0 + span)
        d_start = d_end - span

    p0 = corridor.get_coords(d_start)
    p1 = corridor.get_coords(d_end)
    tx = p1[0] - p0[0]
    ty = p1[1] - p0[1]
    tz = p1[2] - p0[2]
    norm = math.sqrt(tx * tx + ty * ty + tz * tz)
    if norm < 1e-9:
        return _DEGENERATE_TANGENT
    return (tx / norm, ty / norm, tz / norm)
