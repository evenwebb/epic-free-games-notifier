"""
Notification Tracker
Tracks which notifications have been sent to avoid duplicates
"""
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)


class NotificationTracker:
    """Tracks sent notifications in a SQLite database"""

    def __init__(self, db_path: str = 'data/notifications.db'):
        """
        Initialize the notification tracker

        Args:
            db_path: Path to SQLite database file
        """
        self.db_path = Path(db_path)

        # Create data directory if it doesn't exist
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        except (PermissionError, OSError) as e:
            raise RuntimeError(f"Failed to create database directory: {e}") from e

        # Initialize database
        self._init_database()

    @contextmanager
    def _get_connection(self):
        """
        Context manager for database connections

        Yields:
            sqlite3.Connection: Database connection
        """
        conn = None
        try:
            conn = sqlite3.connect(self.db_path, timeout=10.0)
            conn.row_factory = sqlite3.Row
            # Enable WAL mode for better concurrent access
            conn.execute("PRAGMA journal_mode=WAL")
            # Enable foreign keys
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn
            conn.commit()
        except sqlite3.OperationalError as e:
            if conn:
                conn.rollback()
            logger.error(f"Database operational error: {e}")
            raise RuntimeError(f"Database operation failed: {e}") from e
        except sqlite3.DatabaseError as e:
            if conn:
                conn.rollback()
            logger.error(f"Database error: {e}")
            raise
        except Exception:
            if conn:
                conn.rollback()
            raise
        finally:
            if conn:
                conn.close()

    def _init_database(self):
        """Create database tables if they don't exist"""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Notifications table
            cursor.execute("""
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

            # Create indexes for performance
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_notifications_game_id
                ON notifications(game_id)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_notifications_status
                ON notifications(status)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_notifications_sent_at
                ON notifications(sent_at DESC)
            """)

            # Runs table - tracks each execution of the notifier
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    games_checked INTEGER NOT NULL DEFAULT 0,
                    notifications_sent INTEGER NOT NULL DEFAULT 0,
                    success BOOLEAN NOT NULL DEFAULT 1,
                    error_message TEXT
                )
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_runs_run_at
                ON runs(run_at DESC)
            """)

            logger.debug(f"Database initialized at {self.db_path}")

    def was_notified(self, game_id: str, status: str, start_date: str) -> bool:
        """
        Check if a notification was already sent for this game promotion

        Args:
            game_id: Epic Games game ID
            status: Game status ('current' or 'upcoming')
            start_date: Promotion start date

        Returns:
            True if notification was already sent, False otherwise
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id FROM notifications
                WHERE game_id = ? AND status = ? AND start_date = ? AND success = 1
            """, (game_id, status, start_date))

            result = cursor.fetchone()
            return result is not None

    def mark_notified(
        self,
        game_id: str,
        game_title: str,
        status: str,
        start_date: str,
        end_date: str,
        success: bool = True,
        error_message: Optional[str] = None
    ):
        """
        Mark a game promotion as notified

        Args:
            game_id: Epic Games game ID
            game_title: Game title
            status: Game status ('current' or 'upcoming')
            start_date: Promotion start date
            end_date: Promotion end date
            success: Whether notification was sent successfully
            error_message: Optional error message if notification failed
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Use INSERT OR REPLACE to handle duplicates
            cursor.execute("""
                INSERT OR REPLACE INTO notifications
                (game_id, game_title, status, start_date, end_date, success, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (game_id, game_title, status, start_date, end_date, success, error_message))

            logger.debug(f"Marked notification for {game_title} ({status})")

    def get_notification_history(self, limit: int = 100) -> List[dict]:
        """
        Get notification history

        Args:
            limit: Maximum number of records to return

        Returns:
            List of notification records
        """
        # Validate and bound limit parameter
        if not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        limit = min(limit, 1000)  # Cap at 1000 to prevent resource exhaustion

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT
                    game_id,
                    game_title,
                    status,
                    start_date,
                    end_date,
                    sent_at,
                    success,
                    error_message
                FROM notifications
                ORDER BY sent_at DESC
                LIMIT ?
            """, (limit,))

            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    def record_run(
        self,
        games_checked: int,
        notifications_sent: int,
        success: bool = True,
        error_message: Optional[str] = None
    ):
        """
        Record a run of the notifier

        Args:
            games_checked: Number of games checked
            notifications_sent: Number of notifications sent
            success: Whether the run was successful
            error_message: Optional error message if run failed
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO runs (games_checked, notifications_sent, success, error_message)
                VALUES (?, ?, ?, ?)
            """, (games_checked, notifications_sent, success, error_message))

            logger.debug(f"Recorded run: {games_checked} games checked, {notifications_sent} notifications sent")

    def get_run_history(self, limit: int = 50) -> List[dict]:
        """
        Get run history

        Args:
            limit: Maximum number of records to return

        Returns:
            List of run records
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT
                    run_at,
                    games_checked,
                    notifications_sent,
                    success,
                    error_message
                FROM runs
                ORDER BY run_at DESC
                LIMIT ?
            """, (limit,))

            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    def cleanup_old_records(self, days: int = 90):
        """
        Clean up old notification records

        Args:
            days: Number of days to keep records
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Calculate cutoff date
            cutoff = datetime.now(timezone.utc).timestamp() - (days * 24 * 60 * 60)
            cutoff_str = datetime.fromtimestamp(cutoff).isoformat()

            # Delete old notifications
            cursor.execute("""
                DELETE FROM notifications
                WHERE sent_at < ?
            """, (cutoff_str,))

            deleted_notifications = cursor.rowcount

            # Delete old runs
            cursor.execute("""
                DELETE FROM runs
                WHERE run_at < ?
            """, (cutoff_str,))

            deleted_runs = cursor.rowcount

            logger.info(
                f"Cleaned up {deleted_notifications} notifications and {deleted_runs} runs older than {days} days"
            )

    def get_stats(self) -> dict:
        """
        Get statistics about notifications

        Returns:
            Dictionary containing statistics
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Optimized: Get notification stats in a single query
            cursor.execute("""
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) as successful,
                    SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END) as failed
                FROM notifications
            """)
            notif_stats = dict(cursor.fetchone())

            # Notifications by status (successful only)
            cursor.execute("""
                SELECT status, COUNT(*) as count
                FROM notifications
                WHERE success = 1
                GROUP BY status
            """)
            by_status = {row['status']: row['count'] for row in cursor.fetchall()}

            # Run statistics
            cursor.execute("""
                SELECT
                    COUNT(*) as total_runs,
                    SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) as successful_runs
                FROM runs
            """)
            runs_stats = dict(cursor.fetchone())

            return {
                'total_notifications': notif_stats.get('total', 0),
                'successful_notifications': notif_stats.get('successful', 0),
                'failed_notifications': notif_stats.get('failed', 0),
                'notifications_by_status': by_status,
                'total_runs': runs_stats.get('total_runs', 0),
                'successful_runs': runs_stats.get('successful_runs', 0)
            }
