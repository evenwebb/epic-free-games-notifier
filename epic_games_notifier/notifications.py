"""Apprise-based notifications with optional cover image download."""

from __future__ import annotations

import logging
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests

try:
    import apprise
except ImportError:
    apprise = None  # type: ignore[misc, assignment]

logger = logging.getLogger(__name__)

_USER_AGENT = 'EpicGamesNotifier/1.0'

# Epic-related CDNs; warn if URL host is not listed (download still allowed for forward compatibility)
_ALLOWED_IMAGE_SUFFIXES = (
    'cdn1.epicgames.com',
    'cdn2.epicgames.com',
    'cdn.cloudflare.steamstatic.com',
    'static-assets-prod.epicgames.com',
)


class NotificationError(Exception):
    """Invalid Apprise configuration or missing dependency."""


class NotificationService:
    """Sends notifications via Apprise; optionally downloads cover images (HTTP session reused)."""

    IMAGE_TIMEOUT = 10
    DEFAULT_MAX_IMAGE_MB = 10.0

    def __init__(
        self,
        apprise_urls: List[str],
        download_images: bool = True,
        max_image_size_mb: Optional[float] = None,
    ) -> None:
        if apprise is None:
            raise NotificationError(
                "Apprise is not installed. Install it with: pip install apprise"
            )
        if not apprise_urls:
            raise NotificationError("No Apprise URLs provided")

        self.apprise_urls = apprise_urls
        self.download_images = download_images
        mb = float(max_image_size_mb if max_image_size_mb is not None else self.DEFAULT_MAX_IMAGE_MB)
        self._max_image_bytes = max(1, int(mb * 1024 * 1024))

        self._http = requests.Session()
        self._http.headers.update({'User-Agent': _USER_AGENT})

        self._apprise = apprise.Apprise()
        for url in apprise_urls:
            if not self._apprise.add(url):
                logger.warning("Failed to add Apprise URL: %s", url)

        if len(self._apprise) == 0:
            raise NotificationError("No valid Apprise URLs configured")

        logger.info("Initialized NotificationService with %s services", len(self._apprise))

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> NotificationService:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _download_image(self, image_url: str) -> Optional[Path]:
        if not image_url:
            return None
        if not image_url.startswith(('https://', 'http://')):
            logger.warning("Invalid URL scheme: %s", image_url)
            return None

        try:
            parsed = urlparse(image_url)
            host = parsed.netloc
            if host and not any(host.endswith(suffix) for suffix in _ALLOWED_IMAGE_SUFFIXES):
                logger.warning("URL not from known CDN host: %s", host)
        except Exception:
            logger.debug("URL parse failed for image host check", exc_info=True)

        try:
            response = self._http.get(
                image_url,
                stream=True,
                timeout=self.IMAGE_TIMEOUT,
            )
            response.raise_for_status()

            content_length = response.headers.get('content-length')
            if content_length:
                try:
                    size = int(content_length)
                    if size > self._max_image_bytes:
                        logger.warning("Image too large: %s bytes", size)
                        return None
                except (ValueError, TypeError):
                    logger.warning("Invalid content-length header: %s", content_length)

            content_type = response.headers.get('content-type', '')
            ct_lower = content_type.lower()
            if ct_lower.startswith('image/'):
                if 'jpeg' in ct_lower or 'jpg' in ct_lower:
                    suffix = '.jpg'
                elif 'png' in ct_lower:
                    suffix = '.png'
                elif 'webp' in ct_lower:
                    suffix = '.webp'
                else:
                    suffix = '.jpg'
            else:
                suffix = '.jpg'

            temp_file = tempfile.NamedTemporaryFile(
                delete=False,
                suffix=suffix,
                prefix='epic_game_',
            )
            downloaded_size = 0
            try:
                for chunk in response.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    downloaded_size += len(chunk)
                    if downloaded_size > self._max_image_bytes:
                        temp_file.close()
                        Path(temp_file.name).unlink(missing_ok=True)
                        logger.warning("Image exceeded size limit during download")
                        return None
                    temp_file.write(chunk)
                temp_file.close()
                return Path(temp_file.name)
            except OSError:
                try:
                    temp_file.close()
                    Path(temp_file.name).unlink(missing_ok=True)
                except OSError as cleanup_err:
                    logger.debug("Temp image cleanup: %s", cleanup_err)
                raise

        except requests.exceptions.Timeout:
            logger.warning("Timeout downloading image from %s", image_url)
            return None
        except requests.exceptions.RequestException as e:
            logger.warning("Failed to download image from %s: %s", image_url, e)
            return None
        except OSError as e:
            logger.error("File I/O error downloading image: %s", e)
            return None

    def send_notification(self, game: Dict[str, Any], *, notify_upcoming: bool = True) -> bool:
        try:
            title = game.get('title', 'Unknown Game')
            status = game.get('status', 'current')
            link = game.get('link', '')
            image_url = game.get('image_url')
            description = (game.get('description') or '').strip()
            desc_line = f"\n\n{description}" if description else ''

            if status == 'upcoming' and not notify_upcoming:
                logger.debug("Skipping upcoming game notification: %s", title)
                return False

            if status == 'current':
                subject = f"🎮 {title} is FREE NOW!"
                end_date = game.get('end_date_formatted', 'Unknown')
                body = (
                    f"{title} is currently free on Epic Games Store!\n\n"
                    f"Free until: {end_date}\n"
                    f"Claim it now: {link}"
                    f"{desc_line}"
                )
            else:
                subject = f"🔔 {title} will be FREE soon!"
                start_date = game.get('start_date_formatted', 'Unknown')
                end_date = game.get('end_date_formatted', 'Unknown')
                body = (
                    f"{title} will be free on Epic Games Store!\n\n"
                    f"Available: {start_date}\n"
                    f"Until: {end_date}\n"
                    f"Store link: {link}"
                    f"{desc_line}"
                )

            image_path: Optional[Path] = None
            if self.download_images and image_url:
                image_path = self._download_image(image_url)

            logger.info("Sending notification for %s (%s)", title, status)

            notify_params: Dict[str, Any] = {
                'title': subject,
                'body': body,
                'notify_type': apprise.NotifyType.INFO,
            }
            if image_path:
                notify_params['attach'] = str(image_path)
                logger.debug("Attaching image: %s", image_path)

            success = self._apprise.notify(**notify_params)

            if image_path:
                try:
                    image_path.unlink(missing_ok=True)
                except OSError as e:
                    logger.warning("Failed to clean up temporary image: %s", e)

            if success:
                logger.info("Successfully sent notification for %s", title)
            else:
                logger.error("Failed to send notification for %s", title)
            return success

        except Exception as e:
            logger.error("Error sending notification: %s", e)
            return False

    def send_test_notification(self) -> bool:
        try:
            logger.info("Sending test notification")
            success = self._apprise.notify(
                title="Epic Games Notifier - Test",
                body="This is a test notification. Your Epic Games notifier is working correctly!",
                notify_type=apprise.NotifyType.SUCCESS,
            )
            if success:
                logger.info("Test notification sent successfully")
            else:
                logger.error("Failed to send test notification")
            return success
        except Exception as e:
            logger.error("Error sending test notification: %s", e)
            return False

    def send_error_notification(self, error_message: str) -> bool:
        try:
            logger.info("Sending error notification")
            sanitized = str(error_message)[:500]
            sanitized = re.sub(r'/[Uu]sers?/[^/\s]+', '/Users/***', sanitized)
            sanitized = re.sub(r'C:\\[Uu]sers?\\[^\\]+', r'C:\\Users\\***', sanitized)

            success = self._apprise.notify(
                title="Epic Games Notifier - Error",
                body=f"An error occurred:\n\n{sanitized}",
                notify_type=apprise.NotifyType.FAILURE,
            )
            if success:
                logger.info("Error notification sent successfully")
            else:
                logger.error("Failed to send error notification")
            return success
        except Exception as e:
            logger.error("Error sending error notification: %s", e)
            return False

    def send_summary_notification(
        self,
        games_checked: int,
        notifications_sent: int,
        new_games: List[Any],
    ) -> bool:
        try:
            logger.info("Sending summary notification")
            if not isinstance(new_games, list):
                new_games = []
            new_games = new_games[:50]

            if new_games:
                game_list = "\n".join(f"• {str(game)[:100]}" for game in new_games)
                body = (
                    f"Epic Games Notifier Summary\n\n"
                    f"Games checked: {games_checked}\n"
                    f"Notifications sent: {notifications_sent}\n\n"
                    f"New free games:\n{game_list}"
                )
            else:
                body = (
                    f"Epic Games Notifier Summary\n\n"
                    f"Games checked: {games_checked}\n"
                    f"No new free games found."
                )

            success = self._apprise.notify(
                title="Epic Games Notifier - Summary",
                body=body,
                notify_type=apprise.NotifyType.INFO,
            )
            if success:
                logger.info("Summary notification sent successfully")
            else:
                logger.error("Failed to send summary notification")
            return success
        except Exception as e:
            logger.error("Error sending summary notification: %s", e)
            return False
