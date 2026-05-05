"""Command-line entrypoint and orchestration."""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Any, Dict, Optional, Tuple

from epic_games_notifier.config import (
    load_config,
    resolve_logging,
    setup_logging,
    validate_config,
)
from epic_games_notifier.epic_client import EpicGamesAPIError, EpicGamesClient
from epic_games_notifier.notifications import NotificationError, NotificationService
from epic_games_notifier.tracker import NotificationTracker

logger = logging.getLogger(__name__)


def _parse_api_timeout(advanced: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    if 'api_timeout' not in advanced:
        return None
    t = advanced['api_timeout']
    if isinstance(t, (list, tuple)) and len(t) == 2:
        return (int(t[0]), int(t[1]))
    return None


def run_notifier(
    config: Dict[str, Any],
    *,
    test_mode: bool = False,
    stats_only: bool = False,
) -> int:
    tracker_path = config.get('tracker', {}).get('db_path', 'data/notifications.db')
    tracker = NotificationTracker(tracker_path)

    if stats_only:
        stats = tracker.get_stats()
        print("\n=== Epic Games Notifier Statistics ===")
        print(f"Total notifications: {stats['total_notifications']}")
        print(f"Successful: {stats['successful_notifications']}")
        print(f"Failed: {stats['failed_notifications']}")
        print("\nNotifications by status:")
        for status, count in stats['notifications_by_status'].items():
            print(f"  {status}: {count}")
        print(f"\nTotal runs: {stats['total_runs']}")
        print(f"Successful runs: {stats['successful_runs']}")
        print("\n=== Recent Notifications ===")
        for record in tracker.get_notification_history(limit=10):
            status_str = "✓" if record['success'] else "✗"
            print(
                f"{status_str} {record['sent_at']} - {record['game_title']} ({record['status']})"
            )
        return 0

    adv = config.get('advanced', {})
    try:
        max_img = adv.get('max_image_size', NotificationService.DEFAULT_MAX_IMAGE_MB)
        notif = NotificationService(
            apprise_urls=config['apprise']['urls'],
            download_images=config.get('apprise', {}).get('download_images', True),
            max_image_size_mb=float(max_img),
        )
    except NotificationError as e:
        logger.error("Failed to initialize notification service: %s", e)
        return 1

    with notif:
        if test_mode:
            logger.info("Running in test mode")
            if notif.send_test_notification():
                print("✓ Test notification sent successfully!")
                return 0
            print("✗ Failed to send test notification")
            return 1

        notify_current = config.get('notifications', {}).get('notify_current', True)
        notify_upcoming = config.get('notifications', {}).get('notify_upcoming', False)
        send_summary = config.get('notifications', {}).get('send_summary', False)
        send_errors = config.get('notifications', {}).get('send_errors', True)

        try:
            logger.info("Starting Epic Games notifier")
            timeout = _parse_api_timeout(adv)
            epic_cfg = config.get('epic') or {}
            with EpicGamesClient(
                timeout=timeout,
                locale=epic_cfg.get('locale'),
                country=epic_cfg.get('country'),
                allow_countries=epic_cfg.get('allow_countries'),
            ) as client:
                games = client.fetch_free_games()

            logger.info("Found %s free games", len(games))
            notifications_sent = 0
            new_games: list[str] = []

            for game in games:
                try:
                    game_id = game['id']
                    game_title = game['title']
                    status = game['status']
                    start_date = game['start_date']
                    end_date = game['end_date']
                except KeyError as e:
                    logger.warning("Game missing required field %s, skipping", e)
                    continue

                if tracker.was_notified(game_id, status, start_date):
                    logger.debug("Already notified for %s (%s)", game_title, status)
                    continue

                if status == 'current' and not notify_current:
                    logger.debug("Skipping current game notification: %s", game_title)
                    continue
                if status == 'upcoming' and not notify_upcoming:
                    logger.debug("Skipping upcoming game notification: %s", game_title)
                    continue

                logger.info("Sending notification for %s (%s)", game_title, status)
                success = notif.send_notification(game, notify_upcoming=notify_upcoming)
                tracker.mark_notified(
                    game_id=game_id,
                    game_title=game_title,
                    status=status,
                    start_date=start_date,
                    end_date=end_date,
                    success=success,
                    error_message=None if success else "Failed to send notification",
                )
                if success:
                    notifications_sent += 1
                    new_games.append(game_title)

            if send_summary and (notifications_sent > 0 or len(games) > 0):
                notif.send_summary_notification(
                    games_checked=len(games),
                    notifications_sent=notifications_sent,
                    new_games=new_games,
                )

            tracker.record_run(
                games_checked=len(games),
                notifications_sent=notifications_sent,
                success=True,
            )

            cleanup_days = config.get('tracker', {}).get('cleanup_days', 90)
            if cleanup_days > 0:
                tracker.cleanup_old_records(days=cleanup_days)

            logger.info(
                "Notifier completed successfully. Sent %s notifications for %s games",
                notifications_sent,
                len(games),
            )
            return 0

        except EpicGamesAPIError as e:
            error_msg = f"Epic Games API error: {e}"
            logger.error(error_msg)
            if send_errors:
                notif.send_error_notification(error_msg)
            tracker.record_run(
                games_checked=0,
                notifications_sent=0,
                success=False,
                error_message=str(e),
            )
            return 1

        except Exception as e:
            error_msg = f"Unexpected error: {e}"
            logger.error(error_msg, exc_info=True)
            if send_errors:
                try:
                    notif.send_error_notification(error_msg)
                except Exception as notif_err:
                    logger.error("Failed to send error notification: %s", notif_err)
            try:
                tracker.record_run(
                    games_checked=0,
                    notifications_sent=0,
                    success=False,
                    error_message=str(e),
                )
            except Exception as track_err:
                logger.error("Failed to record failed run: %s", track_err)
            return 1


def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        description='Epic Games Free Games Notifier',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m epic_games_notifier
  epic-notifier --config my_config.yaml
  python -m epic_games_notifier --test
  python -m epic_games_notifier --stats
  python -m epic_games_notifier --log-level DEBUG
        """,
    )


def main(argv: Optional[list[str]] = None) -> None:
    parser = _build_parser()
    parser.add_argument(
        '-c', '--config',
        default='config.yaml',
        help='Path to config file (default: config.yaml)',
    )
    parser.add_argument(
        '-t', '--test',
        action='store_true',
        help='Send test notification and exit',
    )
    parser.add_argument(
        '-s', '--stats',
        action='store_true',
        help='Show statistics and exit',
    )
    parser.add_argument(
        '-l', '--log-level',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'],
        default=None,
        help='Logging level (overrides config logging.level; default from config or INFO)',
    )
    parser.add_argument(
        '-f', '--log-file',
        help='Log file path (overrides config logging.file if set)',
    )
    args = parser.parse_args(argv)

    log = logging.getLogger(__name__)
    try:
        cfg = load_config(args.config)
        validate_config(cfg)
        setup_logging(*resolve_logging(args, cfg))
        code = run_notifier(cfg, test_mode=args.test, stats_only=args.stats)
        raise SystemExit(code)
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        raise SystemExit(1) from e
    except ValueError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        raise SystemExit(1) from e
    except KeyboardInterrupt:
        log.info("Interrupted by user")
        raise SystemExit(0) from None
    except SystemExit:
        raise
    except Exception as e:
        log.error("Unexpected error: %s", e, exc_info=True)
        raise SystemExit(1) from e
