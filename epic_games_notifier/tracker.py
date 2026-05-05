"""SQLite-backed deduplication of sent notifications."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class NotificationTracker:
    """Tracks sent notifications to avoid duplicate alerts for the same offer window."""

    def __init__(self, db_path: str = 'data/notifications.db') -> None:
        self.db_path = Path(db_path)
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        except (PermissionError, OSError) as e:
            raise RuntimeError(f"Failed to create database directory: {e}") from e
        self._init_database()

    @contextmanager
    def _connection(self):
        conn: Optional[sqlite3.Connection] = None
        try:
            conn = sqlite3.connect(self.db_path, timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn
            conn.commit()
        except sqlite3.OperationalError as e:
            if conn:
                conn.rollback()
            logger.error("Database operational error: %s", e)
            raise RuntimeError(f"Database operation failed: {e}") from e
        except sqlite3.DatabaseError:
            if conn:
                conn.rollback()
            raise
        except BaseException:
            if conn:
                conn.rollback()
            raise
        finally:
            if conn:
                conn.close()

    def _init_database(self) -> None:
        with self._connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    game_id TEXT NOT NULL,
                    game_title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    success BOOLEAN NOT NULL DEFAULT 1,
                    error_message TEXT,
                    UNIQUE(game_id, status, start_date)
                )
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_notifications_game_id
                ON notifications(game_id)
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_notifications_status
                ON notifications(status)
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_notifications_sent_at
                ON notifications(sent_at DESC)
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    games_checked INTEGER NOT NULL DEFAULT 0,
                    notifications_sent INTEGER NOT NULL DEFAULT 0,
                    success BOOLEAN NOT NULL DEFAULT 1,
                    error_message TEXT
                )
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_runs_run_at
                ON runs(run_at DESC)
            """)
            logger.debug("Database initialized at %s", self.db_path)

    def was_notified(self, game_id: str, status: str, start_date: str) -> bool:
        with self._connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT 1 FROM notifications
                WHERE game_id = ? AND status = ? AND start_date = ? AND success = 1
                LIMIT 1
            """, (game_id, status, start_date))
            return cur.fetchone() is not None

    def mark_notified(
        self,
        game_id: str,
        game_title: str,
        status: str,
        start_date: str,
        end_date: str,
        success: bool = True,
        error_message: Optional[str] = None,
    ) -> None:
        with self._connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                INSERT OR REPLACE INTO notifications
                (game_id, game_title, status, start_date, end_date, success, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (game_id, game_title, status, start_date, end_date, success, error_message))
            logger.debug("Marked notification for %s (%s)", game_title, status)

    def get_notification_history(self, limit: int = 100) -> List[Dict[str, Any]]:
        if not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        limit = min(limit, 1000)

        with self._connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT
                    game_id, game_title, status, start_date, end_date,
                    sent_at, success, error_message
                FROM notifications
                ORDER BY sent_at DESC
                LIMIT ?
            """, (limit,))
            return [dict(row) for row in cur.fetchall()]

    def record_run(
        self,
        games_checked: int,
        notifications_sent: int,
        success: bool = True,
        error_message: Optional[str] = None,
    ) -> None:
        with self._connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO runs (games_checked, notifications_sent, success, error_message)
                VALUES (?, ?, ?, ?)
            """, (games_checked, notifications_sent, success, error_message))
            logger.debug(
                "Recorded run: %s games checked, %s notifications sent",
                games_checked,
                notifications_sent,
            )

    def get_run_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT run_at, games_checked, notifications_sent, success, error_message
                FROM runs
                ORDER BY run_at DESC
                LIMIT ?
            """, (limit,))
            return [dict(row) for row in cur.fetchall()]

    def cleanup_old_records(self, days: int = 90) -> None:
        if days <= 0:
            return
        days_str = str(int(days))
        with self._connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                DELETE FROM notifications
                WHERE datetime(sent_at) < datetime('now', '-' || ? || ' days')
            """, (days_str,))
            deleted_notifications = cur.rowcount
            cur.execute("""
                DELETE FROM runs
                WHERE datetime(run_at) < datetime('now', '-' || ? || ' days')
            """, (days_str,))
            deleted_runs = cur.rowcount
            logger.info(
                "Cleaned up %s notifications and %s runs older than %s days",
                deleted_notifications,
                deleted_runs,
                days,
            )

    def get_stats(self) -> Dict[str, Any]:
        with self._connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT
                    COUNT(*) as total,
                    COALESCE(SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END), 0) as successful,
                    COALESCE(SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END), 0) as failed
                FROM notifications
            """)
            notif_stats = dict(cur.fetchone())

            cur.execute("""
                SELECT status, COUNT(*) as count
                FROM notifications
                WHERE success = 1
                GROUP BY status
            """)
            by_status = {row['status']: row['count'] for row in cur.fetchall()}

            cur.execute("""
                SELECT
                    COUNT(*) as total_runs,
                    COALESCE(SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END), 0) as successful_runs
                FROM runs
            """)
            runs_stats = dict(cur.fetchone())

        return {
            'total_notifications': notif_stats.get('total', 0),
            'successful_notifications': notif_stats.get('successful', 0),
            'failed_notifications': notif_stats.get('failed', 0),
            'notifications_by_status': by_status,
            'total_runs': runs_stats.get('total_runs', 0),
            'successful_runs': runs_stats.get('successful_runs', 0),
        }
