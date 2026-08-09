"""The three properties the named random streams exist to provide.

1. Reproducible: one ``random_seed`` gives one answer, run to run and across
   process restarts.
2. Independent: adding or removing a draw in one subsystem does not move any
   other subsystem's numbers.
3. Single derivation: the map from (seed, stream name) to a generator lives in
   ``loft.core.rng`` and is the only one.

Property 2 is the whole point, and it did NOT hold before this module existed.
Every component drew from the two process-global streams (``np.random`` and
``random``), so the noise a vehicle's navigation filter saw depended on how
many arrival times demand generation had drawn first, on how many packets the
communication model had dropped, and on how many sub-steps the actuator model
had run. Removing a dead arrival queue that generated departure times and then
threw them away moved the case-study golden fingerprint by itself: nothing
about the modelled behaviour changed, only the draw count ahead of everything
else. That is the failure ``test_extra_demand_draws_do_not_move_other_streams``
reproduces at unit scale.
"""

import math
import os
import subprocess
import sys

import pytest

from loft.core.rng import (
    COMM,
    CONTROL,
    DEMAND,
    NAV,
    ONBOARD,
    STREAM_NAMES,
    SURV,
    RandomStreams,
    active_random_streams,
    preflight_search_rng,
    seed_random_streams,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ----------------------------------------------------------------------
# Independence -- the property that did not hold before
# ----------------------------------------------------------------------

def _draw(streams, *, extra_demand_draws=0):
    """One 'run': some demand draws, then one draw from each other stream."""
    demand = streams.numpy(DEMAND)
    for _ in range(extra_demand_draws):
        demand.exponential(1.0 / 0.01)
    demand.exponential(1.0 / 0.01)
    return {
        NAV: float(streams.numpy(NAV).normal(0.0, 1.0)),
        COMM: float(streams.numpy(COMM).normal(0.0, 1.0)),
        ONBOARD: float(streams.numpy(ONBOARD).normal(0.0, 1.0)),
        SURV: float(streams.numpy(SURV).normal(0.0, 1.0)),
        CONTROL: float(streams.numpy(CONTROL).normal(0.0, 1.0)),
    }


def test_extra_demand_draws_do_not_move_other_streams():
    """The regression that motivated the whole module.

    Under the old process-global stream this assertion fails on every field:
    the three extra demand variates shift the shared sequence, so the
    navigation, communication, onboard, surveillance and actuator draws that
    follow are all different numbers. Under named streams the demand stream
    advances alone.
    """
    baseline = _draw(RandomStreams(4242))
    with_extra = _draw(RandomStreams(4242), extra_demand_draws=3)

    assert with_extra == baseline, (
        "a change in how many draws the demand process takes moved another "
        "subsystem's numbers, which means the streams are not independent "
        "and every future golden movement is again ambiguous between 'a "
        "behaviour changed' and 'the draw order shifted'"
    )


def test_every_stream_is_independent_of_every_other():
    """Generalization of the above, one perturbed stream at a time."""
    for perturbed in sorted(STREAM_NAMES):
        streams = RandomStreams(4242)
        streams.numpy(perturbed).normal(0.0, 1.0)  # consume one draw
        for other in sorted(STREAM_NAMES - {perturbed}):
            assert float(streams.numpy(other).normal(0.0, 1.0)) == float(
                RandomStreams(4242).numpy(other).normal(0.0, 1.0)
            ), f"drawing from '{perturbed}' moved '{other}'"


def test_streams_are_not_the_same_sequence():
    """Independent must also mean different: two names, two sequences.

    Deriving both from the same seed without mixing the NAME in would produce
    identical sequences -- perfectly correlated channels that would silently
    cancel the whole point of modelling them separately.
    """
    values = {
        name: [float(RandomStreams(4242).numpy(name).normal(0.0, 1.0)) for _ in range(1)]
        for name in sorted(STREAM_NAMES)
    }
    assert len(set(tuple(v) for v in values.values())) == len(values)


def test_numpy_and_python_halves_of_one_stream_differ():
    """The two generators of one stream must not be the same sequence.

    Both are seeded from the same name and seed; without a role tag in the
    derivation they would be initialised from identical bytes, so the demand
    process's route choice would track its own arrival times.
    """
    streams = RandomStreams(4242)
    assert streams.numpy(DEMAND).random() != streams.python(DEMAND).random()


# ----------------------------------------------------------------------
# Reproducibility
# ----------------------------------------------------------------------

def test_same_seed_gives_the_same_stream_twice():
    for name in sorted(STREAM_NAMES):
        assert RandomStreams(7).numpy(name).normal(0.0, 1.0) == (
            RandomStreams(7).numpy(name).normal(0.0, 1.0)
        )
        assert RandomStreams(7).python(name).random() == (
            RandomStreams(7).python(name).random()
        )


def test_different_seeds_give_different_streams():
    assert RandomStreams(7).numpy(NAV).normal(0.0, 1.0) != (
        RandomStreams(8).numpy(NAV).normal(0.0, 1.0)
    )


def test_stream_is_stable_across_process_restarts():
    """Reproducibility across restarts, not merely within one process.

    The stream name is folded in with BLAKE2b rather than ``hash()`` precisely
    for this: Python salts string hashing per interpreter, so a ``hash()``-based
    derivation would give a different stream on every run of the same seed and
    the failure would only ever show up as an unreproducible experiment.
    """
    program = (
        "from loft.core.rng import RandomStreams, STREAM_NAMES;"
        "print([round(float(RandomStreams(4242).numpy(n).normal(0.0, 1.0)), 12)"
        " for n in sorted(STREAM_NAMES)])"
    )
    outputs = set()
    for hash_seed in ("0", "1", "12345"):
        env = dict(os.environ, PYTHONHASHSEED=hash_seed)
        result = subprocess.run(
            [sys.executable, "-c", program],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        outputs.add(result.stdout.strip())
    assert len(outputs) == 1, (
        f"the same seed produced different streams under different "
        f"PYTHONHASHSEED values: {outputs}"
    )


def test_a_stream_is_one_continuous_sequence_per_registry():
    """Asking twice for a name returns the same generator, not a fresh one.

    A fresh generator per request would restart the sequence, so a subsystem
    would draw the same number forever.
    """
    streams = RandomStreams(4242)
    assert streams.numpy(NAV) is streams.numpy(NAV)
    assert streams.python(DEMAND) is streams.python(DEMAND)
    first = float(streams.numpy(NAV).normal(0.0, 1.0))
    assert float(streams.numpy(NAV).normal(0.0, 1.0)) != first


# ----------------------------------------------------------------------
# Single derivation, closed vocabulary
# ----------------------------------------------------------------------

def test_an_unknown_stream_name_raises():
    """A typo must not silently open a forty-seventh private stream.

    Scattered private RNGs are the condition this module was written to end;
    a registry that answers any string would let them back in one typo at a
    time.
    """
    with pytest.raises(KeyError):
        RandomStreams(4242).numpy("navigation")
    with pytest.raises(KeyError):
        RandomStreams(4242).python("Demand")


def test_seeding_installs_a_fresh_registry():
    installed = seed_random_streams(4242)
    assert active_random_streams() is installed
    first = float(active_random_streams().numpy(NAV).normal(0.0, 1.0))

    # Re-seeding must RESET the streams, not continue them: a session starts
    # from its seed, it does not inherit the previous session's position.
    seed_random_streams(4242)
    assert float(active_random_streams().numpy(NAV).normal(0.0, 1.0)) == first


def test_negative_and_oversized_seeds_are_accepted():
    """A seed is an input, not a validated quantity.

    ``SeedSequence`` rejects negative entropy. Seeds reach the registry from a
    config file, from ``--seed`` and from a wall-clock value under
    ``randomize_seed``; refusing one at this depth would turn a harmless input
    into a crashed run.
    """
    for seed in (-1, 0, 2**70 + 3):
        assert math.isfinite(float(RandomStreams(seed).numpy(NAV).normal(0.0, 1.0)))


def test_preflight_search_rng_is_independent_of_the_run_seed():
    """The scheduler's order search keeps its own seed, on purpose.

    ``optimize_seed`` is held constant across replications so that a seed
    sweep varies the DEMAND while the strategic search explores identically.
    Folding it into the run seed would quietly make the optimizer a second
    source of replication variance.
    """
    seed_random_streams(1)
    first = preflight_search_rng(20260712, 12).random()
    seed_random_streams(999)
    assert preflight_search_rng(20260712, 12).random() == first
    assert preflight_search_rng(20260712, 13).random() != first
