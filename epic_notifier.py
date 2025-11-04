#!/usr/bin/env python3
"""
Epic Games Free Games Notifier
Monitors Epic Games Store for free games and sends notifications via Apprise
"""
import argparse
import logging
import sys
from pathlib import Path
from typing import Optional

import yaml

from epic_games import EpicGamesClient, EpicGamesAPIError
from notification_manager import NotificationManager, NotificationError
from tracker import NotificationTracker


# Configure logging
def setup_logging(log_level: str = 'INFO', log_file: Optional[str] = None):
    """
    Configure logging for the application

    Args:
        log_level: Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
        log_file: Optional log file path
    """
    log_format = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    date_format = '%Y-%m-%d %H:%M:%S'

    # Configure root logger
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format=log_format,
        datefmt=date_format
    )

    # Add file handler if log file specified
    if log_file:
        log_path = Path(log_file)
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
        except (PermissionError, OSError) as e:
            print(f"Warning: Could not create log directory: {e}", file=sys.stderr)
            return

        try:
            file_handler = logging.FileHandler(log_file)
            file_handler.setLevel(getattr(logging, log_level.upper(), logging.INFO))
            file_handler.setFormatter(logging.Formatter(log_format, datefmt=date_format))
            logging.getLogger().addHandler(file_handler)
        except (IOError, OSError) as e:
            print(f"Warning: Could not create log file: {e}", file=sys.stderr)


def load_config(config_path: str = 'config.yaml') -> dict:
    """
    Load configuration from YAML file

    Args:
        config_path: Path to config file

    Returns:
        Configuration dictionary

    Raises:
        FileNotFoundError: If config file doesn't exist
        ValueError: If config is invalid
    """
    # Validate config path to prevent path traversal
    config_file = Path(config_path).resolve()

    # Basic path traversal check
    try:
        config_file.relative_to(Path.cwd())
    except ValueError:
        # File is outside current directory, only allow if absolute path is used explicitly
        if not Path(config_path).is_absolute():
            raise ValueError(f"Config path appears to use path traversal: {config_path}")

    if not config_file.exists():
        raise FileNotFoundError(
            f"Config file not found: {config_path}\n"
            f"Please create one based on config.example.yaml"
        )

    try:
        with open(config_file, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise ValueError(f"Invalid YAML in config file: {e}") from e
    except (IOError, OSError) as e:
        raise RuntimeError(f"Failed to read config file: {e}") from e

    # Validate required fields
    if not config:
        raise ValueError("Config file is empty")

    if 'apprise' not in config or not config['apprise'].get('urls'):
        raise ValueError("No Apprise URLs configured in config file")

    return config


def validate_config(config: dict) -> bool:
    """
    Validate configuration

    Args:
        config: Configuration dictionary

    Returns:
        True if valid, raises ValueError otherwise
    """
    # Check apprise configuration
    if not isinstance(config.get('apprise', {}).get('urls'), list):
        raise ValueError("apprise.urls must be a list")

    if len(config['apprise']['urls']) == 0:
        raise ValueError("At least one Apprise URL must be configured")

    # Validate boolean fields
    bool_fields = [
        ('apprise', 'download_images'),
        ('notifications', 'notify_current'),
        ('notifications', 'notify_upcoming'),
        ('notifications', 'send_summary'),
        ('notifications', 'send_errors')
    ]

    for section, field in bool_fields:
        if section in config and field in config[section]:
            if not isinstance(config[section][field], bool):
                raise ValueError(f"{section}.{field} must be a boolean")

    # Validate numeric fields
    if 'tracker' in config and 'cleanup_days' in config['tracker']:
        cleanup_days = config['tracker']['cleanup_days']
        if not isinstance(cleanup_days, int) or cleanup_days < 0:
            raise ValueError("tracker.cleanup_days must be a positive integer")

    return True


def run_notifier(config: dict, test_mode: bool = False, stats_only: bool = False):
    """
    Main notifier logic

    Args:
        config: Configuration dictionary
        test_mode: If True, send test notification and exit
        stats_only: If True, print stats and exit
    """
    logger = logging.getLogger(__name__)

    # Initialize components
    tracker_path = config.get('tracker', {}).get('db_path', 'data/notifications.db')
    tracker = NotificationTracker(tracker_path)

    # Stats only mode
    if stats_only:
        stats = tracker.get_stats()
        print("\n=== Epic Games Notifier Statistics ===")
        print(f"Total notifications: {stats['total_notifications']}")
        print(f"Successful: {stats['successful_notifications']}")
        print(f"Failed: {stats['failed_notifications']}")
        print(f"\nNotifications by status:")
        for status, count in stats['notifications_by_status'].items():
            print(f"  {status}: {count}")
        print(f"\nTotal runs: {stats['total_runs']}")
        print(f"Successful runs: {stats['successful_runs']}")
        print("\n=== Recent Notifications ===")
        history = tracker.get_notification_history(limit=10)
        for record in history:
            status_str = "✓" if record['success'] else "✗"
            print(
                f"{status_str} {record['sent_at']} - {record['game_title']} ({record['status']})"
            )
        return

    # Initialize notification manager
    try:
        notif_manager = NotificationManager(
            apprise_urls=config['apprise']['urls'],
            download_images=config.get('apprise', {}).get('download_images', True)
        )
    except NotificationError as e:
        logger.error(f"Failed to initialize notification manager: {e}")
        sys.exit(1)

    # Test mode
    if test_mode:
        logger.info("Running in test mode")
        success = notif_manager.send_test_notification()
        if success:
            print("✓ Test notification sent successfully!")
            sys.exit(0)
        else:
            print("✗ Failed to send test notification")
            sys.exit(1)

    # Get notification settings
    notify_current = config.get('notifications', {}).get('notify_current', True)
    notify_upcoming = config.get('notifications', {}).get('notify_upcoming', False)
    send_summary = config.get('notifications', {}).get('send_summary', False)
    send_errors = config.get('notifications', {}).get('send_errors', True)

    # Fetch free games
    try:
        logger.info("Starting Epic Games notifier")

        with EpicGamesClient() as client:
            games = client.fetch_free_games()

        logger.info(f"Found {len(games)} free games")

        # Process games and send notifications
        notifications_sent = 0
        new_games = []

        for game in games:
            # Safely extract game data with error handling
            try:
                game_id = game['id']
                game_title = game['title']
                status = game['status']
                start_date = game['start_date']
                end_date = game['end_date']
            except KeyError as e:
                logger.warning(f"Game missing required field {e}, skipping")
                continue

            # Check if already notified
            if tracker.was_notified(game_id, status, start_date):
                logger.debug(f"Already notified for {game_title} ({status})")
                continue

            # Check if we should notify for this status
            if status == 'current' and not notify_current:
                logger.debug(f"Skipping current game notification: {game_title}")
                continue

            if status == 'upcoming' and not notify_upcoming:
                logger.debug(f"Skipping upcoming game notification: {game_title}")
                continue

            # Send notification
            logger.info(f"Sending notification for {game_title} ({status})")

            success = notif_manager.send_notification(
                game,
                notify_upcoming=notify_upcoming
            )

            # Track notification
            tracker.mark_notified(
                game_id=game_id,
                game_title=game_title,
                status=status,
                start_date=start_date,
                end_date=end_date,
                success=success,
                error_message=None if success else "Failed to send notification"
            )

            if success:
                notifications_sent += 1
                new_games.append(game_title)

        # Send summary notification
        if send_summary and (notifications_sent > 0 or len(games) > 0):
            notif_manager.send_summary_notification(
                games_checked=len(games),
                notifications_sent=notifications_sent,
                new_games=new_games
            )

        # Record run
        tracker.record_run(
            games_checked=len(games),
            notifications_sent=notifications_sent,
            success=True
        )

        # Cleanup old records
        cleanup_days = config.get('tracker', {}).get('cleanup_days', 90)
        if cleanup_days > 0:
            tracker.cleanup_old_records(days=cleanup_days)

        logger.info(
            f"Notifier completed successfully. "
            f"Sent {notifications_sent} notifications for {len(games)} games"
        )

    except EpicGamesAPIError as e:
        error_msg = f"Epic Games API error: {e}"
        logger.error(error_msg)

        # Send error notification
        if send_errors:
            notif_manager.send_error_notification(error_msg)

        # Record failed run
        tracker.record_run(
            games_checked=0,
            notifications_sent=0,
            success=False,
            error_message=str(e)
        )

        sys.exit(1)

    except Exception as e:
        error_msg = f"Unexpected error: {e}"
        logger.error(error_msg, exc_info=True)

        # Send error notification
        if send_errors:
            try:
                notif_manager.send_error_notification(error_msg)
            except Exception as notif_err:
                logger.error(f"Failed to send error notification: {notif_err}")

        # Record failed run
        try:
            tracker.record_run(
                games_checked=0,
                notifications_sent=0,
                success=False,
                error_message=str(e)
            )
        except Exception as track_err:
            logger.error(f"Failed to record failed run: {track_err}")

        sys.exit(1)


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(
        description='Epic Games Free Games Notifier',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Run normally with config.yaml
  python epic_notifier.py

  # Use custom config file
  python epic_notifier.py --config my_config.yaml

  # Send test notification
  python epic_notifier.py --test

  # Show statistics
  python epic_notifier.py --stats

  # Enable debug logging
  python epic_notifier.py --log-level DEBUG

  # Save logs to file
  python epic_notifier.py --log-file logs/notifier.log
        """
    )

    parser.add_argument(
        '-c', '--config',
        default='config.yaml',
        help='Path to config file (default: config.yaml)'
    )

    parser.add_argument(
        '-t', '--test',
        action='store_true',
        help='Send test notification and exit'
    )

    parser.add_argument(
        '-s', '--stats',
        action='store_true',
        help='Show statistics and exit'
    )

    parser.add_argument(
        '-l', '--log-level',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'],
        default='INFO',
        help='Logging level (default: INFO)'
    )

    parser.add_argument(
        '-f', '--log-file',
        help='Log file path (optional)'
    )

    args = parser.parse_args()

    # Setup logging
    setup_logging(log_level=args.log_level, log_file=args.log_file)

    logger = logging.getLogger(__name__)

    try:
        # Load and validate config
        config = load_config(args.config)
        validate_config(config)

        # Run notifier
        run_notifier(config, test_mode=args.test, stats_only=args.stats)

    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    except ValueError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        sys.exit(1)

    except KeyboardInterrupt:
        logger.info("Interrupted by user")
        sys.exit(0)

    except Exception as e:
        logger.error(f"Unexpected error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == '__main__':
    main()
