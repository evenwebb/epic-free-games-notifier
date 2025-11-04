"""
Epic Games API Client
Handles fetching free games from the Epic Games Store API
"""
import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)


class EpicGamesAPIError(Exception):
    """Custom exception for Epic Games API errors"""
    pass


class EpicGamesClient:
    """Client for interacting with Epic Games Store API"""

    # API endpoint
    API_URL = 'https://store-site-backend-static-ipv4.ak.epicgames.com/freeGamesPromotions'

    # Default parameters
    DEFAULT_PARAMS = {
        'locale': 'en-US',
        'country': 'US',
        'allowCountries': 'US'
    }

    # Timeout settings (connection timeout, read timeout)
    TIMEOUT = (5, 30)

    # Retry strategy
    MAX_RETRIES = 3
    BACKOFF_FACTOR = 1

    def __init__(self, timeout: Optional[Tuple[int, int]] = None):
        """
        Initialize the Epic Games API client

        Args:
            timeout: Optional tuple of (connection_timeout, read_timeout)
        """
        self.timeout = timeout or self.TIMEOUT
        self.session = self._create_session()

    def _create_session(self) -> requests.Session:
        """
        Create a requests session with retry logic

        Returns:
            Configured requests session
        """
        session = requests.Session()

        # Configure retry strategy
        retry_strategy = Retry(
            total=self.MAX_RETRIES,
            backoff_factor=self.BACKOFF_FACTOR,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"]
        )

        adapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount("http://", adapter)
        session.mount("https://", adapter)

        # Set user agent
        session.headers.update({
            'User-Agent': 'EpicGamesNotifier/1.0'
        })

        return session

    def _get_game_link(self, game: Dict) -> Optional[str]:
        """
        Construct the store link for a game

        Args:
            game: Game data from API

        Returns:
            Store URL or None if not found
        """
        product_slug = game.get('productSlug')
        url_slug = game.get('urlSlug')

        if product_slug:
            return f"https://store.epicgames.com/en-US/p/{product_slug}"
        elif url_slug:
            return f"https://store.epicgames.com/en-US/p/{url_slug}"
        else:
            # Fallback to catalog namespace mapping if available
            mappings = game.get('catalogNs', {}).get('mappings', [])
            if mappings:
                page_slug = mappings[0].get('pageSlug')
                if page_slug:
                    return f"https://store.epicgames.com/en-US/p/{page_slug}"

        return None

    def _get_game_image_url(self, game: Dict) -> Optional[str]:
        """
        Get the best image URL for a game

        Args:
            game: Game data from API

        Returns:
            Image URL or None if not found
        """
        key_images = game.get('keyImages', [])

        # Prefer OfferImageWide, then OfferImageTall, then Thumbnail
        for image_type in ['OfferImageWide', 'OfferImageTall', 'Thumbnail']:
            for image in key_images:
                if image.get('type') == image_type:
                    url = image.get('url')
                    if url:
                        return url

        # If none of the preferred types found, return first image
        if key_images:
            return key_images[0].get('url')

        return None

    def _format_date(self, iso_date: str) -> str:
        """
        Format ISO date to human-readable format

        Args:
            iso_date: ISO 8601 date string

        Returns:
            Formatted date string
        """
        try:
            dt = datetime.fromisoformat(iso_date.replace('Z', '+00:00'))
            return dt.strftime('%b %d, %Y at %I:%M %p UTC')
        except (ValueError, TypeError) as e:
            logger.warning(f"Failed to parse date '{iso_date}': {e}")
            return iso_date

    def fetch_free_games(self) -> List[Dict]:
        """
        Fetch current and upcoming free games from Epic Games Store

        Returns:
            List of free games with their details

        Raises:
            EpicGamesAPIError: If API request fails
        """
        try:
            logger.info("Fetching free games from Epic Games Store API")

            response = self.session.get(
                self.API_URL,
                params=self.DEFAULT_PARAMS,
                timeout=self.timeout
            )
            response.raise_for_status()

            try:
                api_data = response.json()
            except ValueError as e:
                error_msg = f"Invalid JSON response from API: {e}"
                logger.error(error_msg)
                raise EpicGamesAPIError(error_msg) from e

            games_data = api_data.get('data', {}).get('Catalog', {}).get('searchStore', {}).get('elements', [])

            if not games_data:
                logger.warning("No games data found in API response")
                return []

            current_games = self._process_current_games(games_data)
            upcoming_games = self._process_upcoming_games(games_data)

            logger.info(f"Found {len(current_games)} current and {len(upcoming_games)} upcoming free games")

            return current_games + upcoming_games

        except requests.exceptions.Timeout as e:
            error_msg = f"Request timed out: {e}"
            logger.error(error_msg)
            raise EpicGamesAPIError(error_msg) from e

        except requests.exceptions.RequestException as e:
            error_msg = f"Request failed: {e}"
            logger.error(error_msg)
            raise EpicGamesAPIError(error_msg) from e

        except (KeyError, ValueError) as e:
            error_msg = f"Failed to parse API response: {e}"
            logger.error(error_msg)
            raise EpicGamesAPIError(error_msg) from e

    def _process_current_games(self, games_data: List[Dict]) -> List[Dict]:
        """
        Process currently free games from API data

        Args:
            games_data: Raw games data from API

        Returns:
            List of processed current free games
        """
        current_games = []
        now = datetime.now(timezone.utc)

        for game in games_data:
            # Skip games without promotions
            if not game.get('promotions'):
                continue

            promo_offers = game['promotions'].get('promotionalOffers', [])
            if not promo_offers:
                continue

            game_title = game.get('title', 'Unknown Game')
            game_link = self._get_game_link(game)

            if not game_link:
                logger.debug(f"Skipping {game_title}: no valid link found")
                continue

            # Process promotional offers
            for offer_group in promo_offers:
                for offer in offer_group.get('promotionalOffers', []):
                    # Check if game is currently free (100% discount)
                    discount = offer.get('discountSetting', {}).get('discountPercentage', 0)
                    if discount != 0:
                        continue

                    try:
                        start = datetime.fromisoformat(offer['startDate'].replace('Z', '+00:00'))
                        end = datetime.fromisoformat(offer['endDate'].replace('Z', '+00:00'))
                    except (KeyError, ValueError) as e:
                        logger.warning(f"Invalid dates for {game_title}: {e}")
                        continue

                    # Check if currently within the free period
                    if start <= now <= end:
                        image_url = self._get_game_image_url(game)
                        # Safely extract game_id from link with fallback
                        try:
                            game_id = game.get('id') or game_link.split('/')[-1]
                        except (IndexError, AttributeError):
                            game_id = game.get('id', 'unknown')

                        current_games.append({
                            'id': game_id,
                            'title': game_title,
                            'link': game_link,
                            'image_url': image_url,
                            'start_date': offer['startDate'],
                            'end_date': offer['endDate'],
                            'end_date_formatted': self._format_date(offer['endDate']),
                            'status': 'current',
                            'description': game.get('description', '')
                        })

                        logger.debug(f"Found current free game: {game_title}")

        return current_games

    def _process_upcoming_games(self, games_data: List[Dict]) -> List[Dict]:
        """
        Process upcoming free games from API data

        Args:
            games_data: Raw games data from API

        Returns:
            List of processed upcoming free games
        """
        upcoming_games = []

        for game in games_data:
            # Skip games without promotions
            if not game.get('promotions'):
                continue

            upcoming_offers = game['promotions'].get('upcomingPromotionalOffers', [])
            if not upcoming_offers:
                continue

            game_title = game.get('title', 'Unknown Game')
            game_link = self._get_game_link(game)

            if not game_link:
                logger.debug(f"Skipping {game_title}: no valid link found")
                continue

            # Process upcoming promotional offers
            for offer_group in upcoming_offers:
                for offer in offer_group.get('promotionalOffers', []):
                    # Check if game will be free (100% discount)
                    discount = offer.get('discountSetting', {}).get('discountPercentage', 0)
                    if discount != 0:
                        continue

                    try:
                        start_date = offer['startDate']
                        end_date = offer['endDate']
                    except KeyError as e:
                        logger.warning(f"Missing dates for {game_title}: {e}")
                        continue

                    image_url = self._get_game_image_url(game)
                    # Safely extract game_id from link with fallback
                    try:
                        game_id = game.get('id') or game_link.split('/')[-1]
                    except (IndexError, AttributeError):
                        game_id = game.get('id', 'unknown')

                    upcoming_games.append({
                        'id': game_id,
                        'title': game_title,
                        'link': game_link,
                        'image_url': image_url,
                        'start_date': start_date,
                        'end_date': end_date,
                        'start_date_formatted': self._format_date(start_date),
                        'end_date_formatted': self._format_date(end_date),
                        'status': 'upcoming',
                        'description': game.get('description', '')
                    })

                    logger.debug(f"Found upcoming free game: {game_title}")

        return upcoming_games

    def close(self):
        """Close the session"""
        if self.session:
            self.session.close()

    def __enter__(self):
        """Context manager entry"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit"""
        self.close()
