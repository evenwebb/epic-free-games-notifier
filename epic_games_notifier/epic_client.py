"""Epic Games Store public API client (free promotions)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)


class EpicGamesAPIError(Exception):
    """Raised when the Epic store API request or payload handling fails."""


class EpicGamesTimeoutError(EpicGamesAPIError):
    """Request to the Epic API timed out."""


class EpicGamesRequestError(EpicGamesAPIError):
    """HTTP error from the Epic API."""


class EpicGamesParseError(EpicGamesAPIError):
    """Failed to parse the Epic API response."""


class EpicGamesClient:
    """Fetches free-game promotions from the Epic Games Store JSON endpoint."""

    API_URL = 'https://store-site-backend-static-ipv4.ak.epicgames.com/freeGamesPromotions'

    DEFAULT_PARAMS: Dict[str, str] = {
        'locale': 'en-US',
        'country': 'US',
        'allowCountries': 'US',
    }

    TIMEOUT: Tuple[int, int] = (5, 30)
    MAX_RETRIES = 3
    BACKOFF_FACTOR = 1

    _IMAGE_PREF_ORDER = ('OfferImageWide', 'OfferImageTall', 'Thumbnail')

    def __init__(
        self,
        timeout: Optional[Tuple[int, int]] = None,
        locale: Optional[str] = None,
        country: Optional[str] = None,
        allow_countries: Optional[str] = None,
    ) -> None:
        self.timeout = timeout or self.TIMEOUT
        self._params = dict(self.DEFAULT_PARAMS)
        if locale is not None:
            self._params['locale'] = locale
        if country is not None:
            self._params['country'] = country
        if allow_countries is not None:
            self._params['allowCountries'] = allow_countries
        elif country is not None:
            self._params['allowCountries'] = country
        self._store_locale = self._params.get('locale') or self.DEFAULT_PARAMS['locale']
        self.session = self._create_session()

    def _create_session(self) -> requests.Session:
        session = requests.Session()
        retry_strategy = Retry(
            total=self.MAX_RETRIES,
            backoff_factor=self.BACKOFF_FACTOR,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=frozenset({'GET'}),
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount('http://', adapter)
        session.mount('https://', adapter)
        session.headers.update({'User-Agent': 'EpicGamesNotifier/1.0'})
        return session

    def _store_product_url(self, slug: str) -> str:
        return f'https://store.epicgames.com/{self._store_locale}/p/{slug}'

    def _get_game_link(self, game: Dict[str, Any]) -> Optional[str]:
        product_slug = game.get('productSlug')
        if product_slug:
            return self._store_product_url(product_slug)
        url_slug = game.get('urlSlug')
        if url_slug:
            return self._store_product_url(url_slug)
        mappings = game.get('catalogNs', {}).get('mappings') or []
        if mappings:
            page_slug = mappings[0].get('pageSlug')
            if page_slug:
                return self._store_product_url(page_slug)
        return None

    def _get_game_image_url(self, game: Dict[str, Any]) -> Optional[str]:
        key_images = game.get('keyImages') or []
        by_type: Dict[str, str] = {}
        for img in key_images:
            if not isinstance(img, dict):
                continue
            t, url = img.get('type'), img.get('url')
            if t and url:
                by_type[t] = url
        for image_type in self._IMAGE_PREF_ORDER:
            url = by_type.get(image_type)
            if url:
                return url
        if key_images and isinstance(key_images[0], dict):
            return key_images[0].get('url')
        return None

    def _format_date(self, iso_date: str) -> str:
        try:
            dt = datetime.fromisoformat(iso_date.replace('Z', '+00:00'))
            return dt.strftime('%b %d, %Y at %I:%M %p UTC')
        except (ValueError, TypeError) as e:
            logger.warning("Failed to parse date '%s': %s", iso_date, e)
            return iso_date

    def fetch_free_games(self) -> List[Dict[str, Any]]:
        logger.info("Fetching free games from Epic Games Store API")
        try:
            response = self.session.get(
                self.API_URL,
                params=self._params,
                timeout=self.timeout,
            )
            response.raise_for_status()
        except requests.exceptions.Timeout as e:
            raise EpicGamesTimeoutError(f"Request timed out: {e}") from e
        except requests.exceptions.RequestException as e:
            raise EpicGamesRequestError(f"Request failed: {e}") from e

        try:
            api_data = response.json()
        except ValueError as e:
            raise EpicGamesParseError(f"Invalid JSON response from API: {e}") from e

        api_errors = api_data.get('errors')
        if api_errors:
            n = len(api_errors) if isinstance(api_errors, list) else 1
            first = (
                api_errors[0].get('message')
                if isinstance(api_errors, list) and api_errors and isinstance(api_errors[0], dict)
                else api_errors
            )
            logger.warning(
                "Epic API returned %s error(s) alongside data (partial response); "
                "continuing with fields that were returned. First: %s",
                n,
                first,
            )

        try:
            data = api_data.get('data') or {}
            catalog = data.get('Catalog') or {}
            search_store = catalog.get('searchStore') or {}
            raw_elements = search_store.get('elements')
        except (AttributeError, TypeError) as e:
            raise EpicGamesParseError(f"Failed to parse API response: {e}") from e

        if raw_elements is None:
            games_data: List[Dict[str, Any]] = []
        elif not isinstance(raw_elements, list):
            raise EpicGamesAPIError("API response elements is not a list")
        else:
            games_data = raw_elements

        if not games_data:
            logger.warning("No games data found in API response")
            return []

        current_games = self._process_current_games(games_data)
        upcoming_games = self._process_upcoming_games(games_data)
        logger.info(
            "Found %s current and %s upcoming free games",
            len(current_games),
            len(upcoming_games),
        )
        return current_games + upcoming_games

    def _process_current_games(self, games_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        current_games: List[Dict[str, Any]] = []
        now = datetime.now(timezone.utc)

        for game in games_data:
            promotions = game.get('promotions')
            if not promotions:
                continue
            promo_offers = promotions.get('promotionalOffers') or []
            if not promo_offers:
                continue

            game_title = game.get('title', 'Unknown Game')
            game_link = self._get_game_link(game)
            if not game_link:
                logger.debug("Skipping %s: no valid link found", game_title)
                continue

            for offer_group in promo_offers:
                for offer in offer_group.get('promotionalOffers') or []:
                    discount = (offer.get('discountSetting') or {}).get('discountPercentage', 0)
                    if discount != 0:
                        continue
                    try:
                        start = datetime.fromisoformat(offer['startDate'].replace('Z', '+00:00'))
                        end = datetime.fromisoformat(offer['endDate'].replace('Z', '+00:00'))
                    except (KeyError, ValueError) as e:
                        logger.warning("Invalid dates for %s: %s", game_title, e)
                        continue

                    if not (start <= now <= end):
                        continue

                    image_url = self._get_game_image_url(game)
                    game_id = game.get('id') or game_link.rsplit('/', 1)[-1]

                    current_games.append({
                        'id': game_id,
                        'title': game_title,
                        'link': game_link,
                        'image_url': image_url,
                        'start_date': offer['startDate'],
                        'end_date': offer['endDate'],
                        'end_date_formatted': self._format_date(offer['endDate']),
                        'status': 'current',
                        'description': game.get('description', ''),
                    })
                    logger.debug("Found current free game: %s", game_title)

        return current_games

    def _process_upcoming_games(self, games_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        upcoming_games: List[Dict[str, Any]] = []

        for game in games_data:
            promotions = game.get('promotions')
            if not promotions:
                continue
            upcoming_offers = promotions.get('upcomingPromotionalOffers') or []
            if not upcoming_offers:
                continue

            game_title = game.get('title', 'Unknown Game')
            game_link = self._get_game_link(game)
            if not game_link:
                logger.debug("Skipping %s: no valid link found", game_title)
                continue

            for offer_group in upcoming_offers:
                for offer in offer_group.get('promotionalOffers') or []:
                    discount = (offer.get('discountSetting') or {}).get('discountPercentage', 0)
                    if discount != 0:
                        continue
                    try:
                        start_date = offer['startDate']
                        end_date = offer['endDate']
                    except KeyError as e:
                        logger.warning("Missing dates for %s: %s", game_title, e)
                        continue

                    image_url = self._get_game_image_url(game)
                    game_id = game.get('id') or game_link.rsplit('/', 1)[-1]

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
                        'description': game.get('description', ''),
                    })
                    logger.debug("Found upcoming free game: %s", game_title)

        return upcoming_games

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> EpicGamesClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
