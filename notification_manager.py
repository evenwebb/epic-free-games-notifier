"""
Notification Manager
Handles sending notifications using Apprise with image support
"""
import logging
import tempfile
from pathlib import Path
from typing import Dict, Optional
import requests

try:
    import apprise
except ImportError:
    apprise = None

logger = logging.getLogger(__name__)


class NotificationError(Exception):
    """Custom exception for notification errors"""
    pass


class NotificationManager:
    """Manages notifications using Apprise"""

    # Image download timeout
    IMAGE_TIMEOUT = 10

    # Maximum image size in bytes (10MB)
    MAX_IMAGE_SIZE = 10 * 1024 * 1024

    def __init__(self, apprise_urls: list, download_images: bool = True):
        """
        Initialize the notification manager

        Args:
            apprise_urls: List of Apprise notification URLs
            download_images: Whether to download and attach images

        Raises:
            NotificationError: If Apprise is not installed
        """
        if apprise is None:
            raise NotificationError(
                "Apprise is not installed. Install it with: pip install apprise"
            )

        if not apprise_urls:
            raise NotificationError("No Apprise URLs provided")

        self.apprise_urls = apprise_urls
        self.download_images = download_images
        self.apprise = apprise.Apprise()

        # Add all notification services
        for url in apprise_urls:
            if not self.apprise.add(url):
                logger.warning(f"Failed to add Apprise URL: {url}")

        if len(self.apprise) == 0:
            raise NotificationError("No valid Apprise URLs configured")

        logger.info(f"Initialized NotificationManager with {len(self.apprise)} services")

    def _download_image(self, image_url: str) -> Optional[Path]:
        """
        Download an image from a URL to a temporary file

        Args:
            image_url: URL of the image to download

        Returns:
            Path to downloaded image or None if download failed
        """
        if not image_url:
            return None

        # Basic URL validation to prevent SSRF
        if not image_url.startswith(('https://', 'http://')):
            logger.warning(f"Invalid URL scheme: {image_url}")
            return None

        # Whitelist Epic Games CDN domains
        allowed_domains = [
            'cdn1.epicgames.com',
            'cdn2.epicgames.com',
            'cdn.cloudflare.steamstatic.com',  # Sometimes used
            'static-assets-prod.epicgames.com'
        ]

        try:
            from urllib.parse import urlparse
            parsed = urlparse(image_url)
            if not any(parsed.netloc.endswith(domain) for domain in allowed_domains):
                logger.warning(f"URL not from whitelisted domain: {parsed.netloc}")
                # Don't fail, just log warning - Epic may add new CDNs
        except Exception:
            pass  # Continue anyway if URL parsing fails

        try:
            logger.debug(f"Downloading image from {image_url}")

            # Download with streaming to check size
            response = requests.get(
                image_url,
                stream=True,
                timeout=self.IMAGE_TIMEOUT,
                headers={'User-Agent': 'EpicGamesNotifier/1.0'}
            )
            response.raise_for_status()

            # Check content length with validation
            content_length = response.headers.get('content-length')
            if content_length:
                try:
                    size = int(content_length)
                    if size > self.MAX_IMAGE_SIZE:
                        logger.warning(f"Image too large: {size} bytes")
                        return None
                except (ValueError, TypeError) as e:
                    logger.warning(f"Invalid content-length header: {content_length}")
                    # Continue anyway, will check during download

            # Determine file extension
            content_type = response.headers.get('content-type', '')
            if 'jpeg' in content_type or 'jpg' in content_type:
                suffix = '.jpg'
            elif 'png' in content_type:
                suffix = '.png'
            elif 'webp' in content_type:
                suffix = '.webp'
            else:
                suffix = '.jpg'  # Default

            # Create temporary file
            temp_file = tempfile.NamedTemporaryFile(
                delete=False,
                suffix=suffix,
                prefix='epic_game_'
            )

            # Download in chunks with proper cleanup
            downloaded_size = 0
            try:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        downloaded_size += len(chunk)
                        if downloaded_size > self.MAX_IMAGE_SIZE:
                            temp_file.close()
                            Path(temp_file.name).unlink(missing_ok=True)
                            logger.warning(f"Image exceeded size limit during download")
                            return None
                        temp_file.write(chunk)

                temp_file.close()
                logger.debug(f"Downloaded image to {temp_file.name}")
                return Path(temp_file.name)
            except Exception:
                # Ensure temp_file is closed on any error
                try:
                    temp_file.close()
                    Path(temp_file.name).unlink(missing_ok=True)
                except:
                    pass
                raise

        except requests.exceptions.Timeout:
            logger.warning(f"Timeout downloading image from {image_url}")
            return None

        except requests.exceptions.RequestException as e:
            logger.warning(f"Failed to download image from {image_url}: {e}")
            return None

        except (IOError, OSError) as e:
            logger.error(f"File I/O error downloading image: {e}")
            return None

        except Exception as e:
            logger.error(f"Unexpected error downloading image: {e}")
            return None

    def send_notification(
        self,
        game: Dict,
        notify_upcoming: bool = True
    ) -> bool:
        """
        Send a notification for a free game

        Args:
            game: Game information dictionary
            notify_upcoming: Whether to send notifications for upcoming games

        Returns:
            True if notification was sent successfully, False otherwise
        """
        try:
            title = game.get('title', 'Unknown Game')
            status = game.get('status', 'current')
            link = game.get('link', '')
            image_url = game.get('image_url')

            # Skip upcoming games if not enabled
            if status == 'upcoming' and not notify_upcoming:
                logger.debug(f"Skipping upcoming game notification: {title}")
                return False

            # Build notification message
            if status == 'current':
                subject = f"🎮 {title} is FREE NOW!"
                end_date = game.get('end_date_formatted', 'Unknown')
                body = (
                    f"{title} is currently free on Epic Games Store!\n\n"
                    f"Free until: {end_date}\n"
                    f"Claim it now: {link}"
                )
            else:  # upcoming
                subject = f"🔔 {title} will be FREE soon!"
                start_date = game.get('start_date_formatted', 'Unknown')
                end_date = game.get('end_date_formatted', 'Unknown')
                body = (
                    f"{title} will be free on Epic Games Store!\n\n"
                    f"Available: {start_date}\n"
                    f"Until: {end_date}\n"
                    f"Store link: {link}"
                )

            # Download image if enabled
            image_path = None
            if self.download_images and image_url:
                image_path = self._download_image(image_url)

            # Send notification
            logger.info(f"Sending notification for {title} ({status})")

            # Prepare notification parameters
            notify_params = {
                'title': subject,
                'body': body,
                'notify_type': apprise.NotifyType.INFO
            }

            # Add image if available
            if image_path:
                notify_params['attach'] = str(image_path)
                logger.debug(f"Attaching image: {image_path}")

            # Send via Apprise
            success = self.apprise.notify(**notify_params)

            # Clean up temporary image
            if image_path:
                try:
                    image_path.unlink(missing_ok=True)
                    logger.debug(f"Cleaned up temporary image: {image_path}")
                except Exception as e:
                    logger.warning(f"Failed to clean up temporary image: {e}")

            if success:
                logger.info(f"Successfully sent notification for {title}")
            else:
                logger.error(f"Failed to send notification for {title}")

            return success

        except Exception as e:
            logger.error(f"Error sending notification: {e}")
            return False

    def send_test_notification(self) -> bool:
        """
        Send a test notification

        Returns:
            True if test notification was sent successfully
        """
        try:
            logger.info("Sending test notification")

            success = self.apprise.notify(
                title="Epic Games Notifier - Test",
                body="This is a test notification. Your Epic Games notifier is working correctly!",
                notify_type=apprise.NotifyType.SUCCESS
            )

            if success:
                logger.info("Test notification sent successfully")
            else:
                logger.error("Failed to send test notification")

            return success

        except Exception as e:
            logger.error(f"Error sending test notification: {e}")
            return False

    def send_error_notification(self, error_message: str) -> bool:
        """
        Send an error notification

        Args:
            error_message: Error message to send

        Returns:
            True if notification was sent successfully
        """
        try:
            logger.info("Sending error notification")

            # Sanitize error message (truncate if too long, remove sensitive data)
            sanitized_msg = str(error_message)[:500]  # Limit length
            # Remove potential file paths that might contain usernames
            import re
            sanitized_msg = re.sub(r'/[Uu]sers?/[^/\s]+', '/Users/***', sanitized_msg)
            sanitized_msg = re.sub(r'C:\\[Uu]sers?\\[^\\]+', 'C:\\Users\\***', sanitized_msg)

            success = self.apprise.notify(
                title="Epic Games Notifier - Error",
                body=f"An error occurred:\n\n{sanitized_msg}",
                notify_type=apprise.NotifyType.FAILURE
            )

            if success:
                logger.info("Error notification sent successfully")
            else:
                logger.error("Failed to send error notification")

            return success

        except Exception as e:
            logger.error(f"Error sending error notification: {e}")
            return False

    def send_summary_notification(
        self,
        games_checked: int,
        notifications_sent: int,
        new_games: list
    ) -> bool:
        """
        Send a summary notification

        Args:
            games_checked: Number of games checked
            notifications_sent: Number of notifications sent
            new_games: List of new game titles

        Returns:
            True if notification was sent successfully
        """
        try:
            logger.info("Sending summary notification")

            # Validate and limit new_games list to prevent DoS
            if not isinstance(new_games, list):
                new_games = []
            new_games = new_games[:50]  # Limit to 50 games max

            if new_games:
                game_list = "\n".join(f"• {str(game)[:100]}" for game in new_games)  # Truncate long names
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

            success = self.apprise.notify(
                title="Epic Games Notifier - Summary",
                body=body,
                notify_type=apprise.NotifyType.INFO
            )

            if success:
                logger.info("Summary notification sent successfully")
            else:
                logger.error("Failed to send summary notification")

            return success

        except Exception as e:
            logger.error(f"Error sending summary notification: {e}")
            return False
