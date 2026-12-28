"""Every refused swing reaches the terminal log once."""

import logging

from openflight.iwr6843.near_miss import NearMissReport, parse_near_miss_reply
from openflight.iwr6843.near_miss_watch import NearMissWatcher


def report(count, *bins, still_open=False):
    """A board reply holding one record per bin, newest first."""
    lines = [f"nearmiss n={count} held={len(bins)}"]
    for i, club_bin in enumerate(bins):
        is_open = int(still_open and i == 0)
        lines += [
            f"nearmiss i={i} open={is_open} agems=1000 rule=range",
            f"nearrange i={i} why=few_points fit=ok points=3 bin={club_bin} snr=9.0 "
            "need=6.0 mps=30.0 offsetms=0.0",
            f"nearleave i={i} why=none points=0 hits=0 bin=0 snr=0 need=0 mps=0",
        ]
    return parse_near_miss_reply("\n".join(lines))


def bins(records):
    return [record.club_bin for record in records]


def test_logs_each_new_swing_once_oldest_first(caplog):
    watcher = NearMissWatcher(lambda _on_read: True)

    with caplog.at_level(logging.INFO):
        assert watcher.note(report(4, 40.0)) == []  # held from before the session
        assert bins(watcher.note(report(6, 42.0, 41.0, 40.0))) == [41.0, 42.0]
        assert watcher.note(report(6, 42.0, 41.0, 40.0)) == []

    assert caplog.text.count("Near miss at") == 2
    assert "3 club points at bin 41.0" in caplog.text


def test_a_replaced_weak_swing_does_not_repeat_the_ones_behind_it():
    watcher = NearMissWatcher(lambda _on_read: True)
    watcher.note(report(0))
    assert bins(watcher.note(report(2, 30.0, 42.0))) == [42.0, 30.0]

    # Two more weak swings, each in the newest slot: 42.0 is still held.
    assert bins(watcher.note(report(4, 31.0, 42.0))) == [31.0]


def test_waits_for_a_swing_to_finish():
    watcher = NearMissWatcher(lambda _on_read: True)
    watcher.note(report(0))

    assert watcher.note(report(0, 42.0, still_open=True)) == []
    assert bins(watcher.note(report(1, 42.0))) == [42.0]


def test_a_board_restart_starts_the_count_again():
    watcher = NearMissWatcher(lambda _on_read: True)
    watcher.note(report(9, 40.0))

    assert watcher.note(NearMissReport(count=0, records=())) == []
    assert bins(watcher.note(report(1, 41.0))) == [41.0]


def test_reads_on_a_timer_until_stopped():
    reads = []
    watcher = NearMissWatcher(lambda on_read: reads.append(on_read) or True, interval_s=0.01)
    watcher.start()
    while len(reads) < 3:
        pass
    watcher.stop()
    done = len(reads)

    assert len(reads) == done
    assert reads[0] == watcher.note
