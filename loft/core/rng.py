"""One seedable facility that every random draw in the simulator goes through.

Why this module exists
=====================
Randomness used to be process-global.  ``loft.runtime.runner`` (and
``loft.runtime.batch``) called ``np.random.seed(seed)`` plus
``random.seed(seed)`` once per session, and then forty-six call sites across
demand generation, the navigation estimator, the communication and
surveillance channels and the actuator model drew from those two SHARED
streams.

A shared stream makes every subsystem's numbers a function of how many draws
every OTHER subsystem happened to take first.  An edit anywhere therefore
re-realizes the noise everywhere, and the resulting diff is
indistinguishable, at review time, from a genuine behaviour regression.

That is not a theoretical hazard, it is the repository's history: removing a
dead arrival queue that generated departure times and then discarded them
moved the case-study golden fingerprint on its own.  No modelled behaviour
changed; only the number of draws taken ahead of everything else did.  The
cost was a golden movement that had to be investigated before it could be
explained away.

The fix is this registry.  One ``runtime.random_seed`` derives one
INDEPENDENT stream per subsystem, so adding or removing a draw inside one
subsystem moves that subsystem's numbers and nothing else.
``tests/test_random_streams.py`` pins that property.

How a stream is derived, and where that decision lives
======================================================
Here, in :meth:`RandomStreams._seed_sequence`, and deliberately nowhere else.
Two sites deriving "the seed for X" independently is the defect class this
repository keeps re-hitting, so the derivation is a private method with a
single implementation and the stream vocabulary is a closed set
(:data:`STREAM_NAMES`) -- a mistyped name raises instead of silently opening
a forty-seventh private stream.

The derivation is::

    SeedSequence(entropy=seed, spawn_key=(name_key(name), role))

* ``name_key`` is a BLAKE2b digest of the stream name.  Python's built-in
  ``hash()`` of a string is randomized per process (PYTHONHASHSEED), so using
  it here would silently break run-to-run reproducibility across process
  restarts -- one of the two properties this module exists to provide.
* ``role`` separates the NumPy generator from the :class:`random.Random` of
  the same stream.  Without it both would be initialised from the same
  ``generate_state`` bytes and the "two" streams would be correlated.

Naming a stream after the subsystem, not after the component class, is
intentional: several classes share one channel (the estimator IS the ``nav``
channel; ``TrafficAwareness`` spans ``comm`` and ``onboard``), and a channel
is the unit at which independence is worth guaranteeing.

Reaching a stream
=================
Components take their generator (or the whole registry) as a constructor
argument, exactly as they take their ``settings`` view -- see
``loft.config.settings.load_settings`` for the same argument-not-reach-back
decision on configuration.  :func:`active_random_streams` is the fallback for
a component built outside a session (unit tests, notebooks): it is
deterministic rather than OS-seeded, so such a component is reproducible
instead of accidentally random, but a real session always installs its own
registry through :func:`seed_random_streams`.
"""

from __future__ import annotations

import hashlib
import random

import numpy as np

#: Departure request times and route choice -- the demand process.
DEMAND = "demand"
#: Onboard navigation / state estimation error (``loft.estimation``).
NAV = "nav"
#: Vehicle-to-vehicle broadcast: packet loss and latency.
COMM = "comm"
#: Onboard DAA / visual sensing of surrounding traffic.
ONBOARD = "onboard"
#: Infrastructure surveillance service tracks (``loft.runtime.surv``).
SURV = "surv"
#: Low-level actuator uncertainty on the commanded motion.
CONTROL = "control"

#: The closed stream vocabulary.  A name outside this set is a typo, and a
#: typo that silently produced a working private stream would reintroduce
#: exactly the scattering this module removes.
STREAM_NAMES = frozenset({DEMAND, NAV, COMM, ONBOARD, SURV, CONTROL})

# Role tags inside the derivation.  They exist only to keep the NumPy
# generator and the ``random.Random`` of one stream independent of each other.
_ROLE_NUMPY = 0
_ROLE_PYTHON = 1

#: Seed of the registry that is installed before any session runs.  Its only
#: job is to make a component built outside a session reproducible; every real
#: run replaces it via :func:`seed_random_streams`.
FALLBACK_SEED = 0


def _name_key(name: str) -> int:
    """Process-stable integer identity of a stream name.

    BLAKE2b, not ``hash()``: string hashing is salted per interpreter, so a
    ``hash()``-derived stream would differ between two runs of the same seed.
    """
    return int.from_bytes(
        hashlib.blake2b(name.encode("utf-8"), digest_size=8).digest(), "big"
    )


class RandomStreams:
    """Independent, named random streams derived from one seed.

    Each name maps to one NumPy :class:`~numpy.random.Generator` and one
    :class:`random.Random`, created on first request and then reused, so a
    subsystem's draws form a single continuous sequence for the whole run.
    """

    __slots__ = ("seed", "_numpy_streams", "_python_streams")

    def __init__(self, seed):
        # Masked rather than validated: seeds arrive from a config file, from
        # ``--seed``, and from a wall-clock value under ``randomize_seed``.
        # ``SeedSequence`` rejects a negative entropy, and rejecting a seed at
        # this depth would turn a harmless input into a crashed run.
        self.seed = int(seed) & 0xFFFF_FFFF_FFFF_FFFF
        self._numpy_streams: dict[str, np.random.Generator] = {}
        self._python_streams: dict[str, random.Random] = {}

    def _seed_sequence(self, name: str, role: int) -> np.random.SeedSequence:
        """THE derivation.  Nothing else in the code base derives a stream."""
        if name not in STREAM_NAMES:
            raise KeyError(
                f"Unknown random stream '{name}'. "
                f"Known streams: {', '.join(sorted(STREAM_NAMES))}."
            )
        return np.random.SeedSequence(
            entropy=self.seed, spawn_key=(_name_key(name), role)
        )

    def numpy(self, name: str) -> np.random.Generator:
        """The NumPy generator of stream *name*."""
        generator = self._numpy_streams.get(name)
        if generator is None:
            generator = np.random.default_rng(self._seed_sequence(name, _ROLE_NUMPY))
            self._numpy_streams[name] = generator
        return generator

    def python(self, name: str) -> random.Random:
        """The :class:`random.Random` of stream *name*.

        Separate from :meth:`numpy` because ``random.Random`` owns the
        weighted-choice and shuffle helpers the demand process uses, and
        reimplementing those on a NumPy generator would change the numbers for
        no gain.
        """
        generator = self._python_streams.get(name)
        if generator is None:
            state = self._seed_sequence(name, _ROLE_PYTHON).generate_state(
                4, dtype=np.uint32
            )
            generator = random.Random(int.from_bytes(state.tobytes(), "little"))
            self._python_streams[name] = generator
        return generator

    def __repr__(self) -> str:
        return f"RandomStreams(seed={self.seed})"


def preflight_search_rng(optimize_seed, request_count: int) -> random.Random:
    """Private RNG for the pre-flight scheduler's booking-order search.

    Deliberately NOT a stream of :class:`RandomStreams`: its entropy is the
    scheduler's own ``optimize_seed``, which is held constant across
    replications on purpose so that a seed sweep varies the DEMAND while the
    strategic search explores identically.  Tying it to ``runtime.random_seed``
    would silently make the optimizer a second source of replication variance.

    It lives here anyway because the same expression was written out at two
    call sites in ``loft.mission.preflight_scheduler`` -- the batch scheduler
    and the rolling-horizon one -- and "the seed for X, derived in two places"
    is precisely the failure this module exists to end.
    """
    return random.Random(int(optimize_seed) + int(request_count))


# The registry the process falls back to.  Replaced wholesale by
# ``seed_random_streams``; never mutated in place, so a session cannot leave a
# half-advanced stream behind for the next one.
_active_streams = RandomStreams(FALLBACK_SEED)


def seed_random_streams(seed) -> RandomStreams:
    """Install a fresh registry for *seed* and return it.

    This replaces the ``np.random.seed(seed); random.seed(seed)`` pair that
    used to open every session.  Callers should hold on to the returned
    registry and pass it to the components they build; the installed copy is
    only the fallback for components constructed out of reach.
    """
    global _active_streams
    _active_streams = RandomStreams(seed)
    return _active_streams


def active_random_streams() -> RandomStreams:
    """The registry a component uses when it was not given one."""
    return _active_streams


__all__ = [
    "COMM",
    "CONTROL",
    "DEMAND",
    "FALLBACK_SEED",
    "NAV",
    "ONBOARD",
    "RandomStreams",
    "STREAM_NAMES",
    "SURV",
    "active_random_streams",
    "preflight_search_rng",
    "seed_random_streams",
]
