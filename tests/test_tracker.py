"""Tests for notification tracker SQLite logic."""

import sqlite3
from pathlib import Path

from epic_games_notifier.tracker import NotificationTracker


def test_get_stats_empty_db(tmp_path: Path):
    db = tmp_path / 'n.db'
    t = NotificationTracker(str(db))
    stats = t.get_stats()
    assert stats['total_notifications'] == 0
    assert stats['successful_notifications'] == 0
    assert stats['failed_notifications'] == 0
    assert stats['notifications_by_status'] == {}
    assert stats['total_runs'] == 0
    assert stats['successful_runs'] == 0


def test_cleanup_deletes_old_notifications(tmp_path: Path):
    db = tmp_path / 'n.db'
    t = NotificationTracker(str(db))
    t.mark_notified(
        game_id='a',
        game_title='Old',
        status='current',
        start_date='2020-01-01T00:00:00.000Z',
        end_date='2020-01-08T00:00:00.000Z',
        success=True,
    )
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE notifications SET sent_at = datetime('now', '-200 days')"
        )
        conn.commit()

    t.cleanup_old_records(days=90)
    stats = t.get_stats()
    assert stats['total_notifications'] == 0


def test_was_notified_only_when_successful(tmp_path: Path):
    db = tmp_path / 'n.db'
    t = NotificationTracker(str(db))
    t.mark_notified(
        game_id='x',
        game_title='T',
        status='current',
        start_date='2030-01-01T00:00:00.000Z',
        end_date='2030-01-08T00:00:00.000Z',
        success=False,
    )
    assert not t.was_notified('x', 'current', '2030-01-01T00:00:00.000Z')


def test_cleanup_noop_when_days_non_positive(tmp_path: Path):
    db = tmp_path / 'n.db'
    t = NotificationTracker(str(db))
    t.mark_notified(
        game_id='a',
        game_title='X',
        status='current',
        start_date='2020-01-01T00:00:00.000Z',
        end_date='2020-01-08T00:00:00.000Z',
        success=True,
    )
    t.cleanup_old_records(days=0)
    assert t.get_stats()['total_notifications'] == 1
