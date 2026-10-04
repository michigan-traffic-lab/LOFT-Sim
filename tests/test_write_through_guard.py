"""The write-through guard in conftest.py, tested on its own terms.

The guard itself cannot be asserted from inside a test - it reports at session
finish, after the last test has run. What CAN be asserted, and is worth
asserting, is the two things that make it real rather than decorative: that it
watches the files that actually got polluted, and that its comparison notices a
change instead of quietly returning an empty list.
"""

from __future__ import annotations

from tests import conftest


def test_the_guard_watches_the_sample_demo_and_the_fixtures() -> None:
    """The guard must cover the files a write-through can actually hit.

    A guard over an empty set passes forever. This names the specific
    artifacts: the sample network a JOSM harness once rewrote on every run,
    the sample's config, and the validator fixtures.
    """
    watched = {path.as_posix() for path in conftest.guarded_files()}
    assert "examples/sample_demo/network/airspace_network.osm" in watched
    # The whole maintained scenario, not just its network: a config rewritten
    # by a test pollutes a commit exactly as much.
    assert "examples/sample_demo/config/simulation_config.xml" in watched
    assert "tests/fixtures/valid_airspace_network.osm" in watched
    assert "tests/fixtures/broken_airspace_network.osm" in watched
    assert len(watched) > 10, sorted(watched)


def test_the_guard_hashes_content_rather_than_listing_names() -> None:
    """Two snapshots of an unchanged tree agree, and every entry is a digest.

    Names alone would miss a rewrite, which is the only symptom the
    write-through ever had.
    """
    first = conftest.snapshot_tree()
    assert first
    assert first == conftest.snapshot_tree()
    for name, digest in first.items():
        assert len(digest) == 64, (name, digest)


def test_the_comparison_reports_every_way_a_guarded_file_can_change() -> None:
    """Rewrite, delete, create - each is reported, and named."""
    before = {"a.osm": "1" * 64, "b.xml": "2" * 64, "gone.xml": "3" * 64}
    after = {"a.osm": "1" * 64, "b.xml": "9" * 64}
    changes = conftest.diff_snapshots(before, after)
    assert len(changes) == 2, changes
    assert any(line.startswith("b.xml:") and "REWRITTEN" in line for line in changes)
    assert any(line.startswith("gone.xml:") and "DELETED" in line for line in changes)
    # An untouched file is never mentioned, or the report would bury its own
    # findings the way the old per-attribute validator messages did.
    assert not any("a.osm" in line for line in changes)

    created = conftest.diff_snapshots({}, {"new.xml": "4" * 64})
    assert created == ["new.xml: created by the test suite"]
    assert conftest.diff_snapshots(before, before) == []
