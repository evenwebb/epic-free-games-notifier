"""Tests for Epic Games API client (HTTP mocked)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from epic_games_notifier.epic_client import EpicGamesAPIError, EpicGamesClient


def _iso_z(dt: datetime) -> str:
    return dt.strftime('%Y-%m-%dT%H:%M:%S.000Z')


def _minimal_payload_current(start, end) -> dict:
    return {
        'data': {
            'Catalog': {
                'searchStore': {
                    'elements': [
                        {
                            'title': 'Fixture Game',
                            'id': 'game-id-1',
                            'description': 'Test',
                            'productSlug': 'fixture-game',
                            'keyImages': [
                                {
                                    'type': 'OfferImageWide',
                                    'url': 'https://cdn1.epicgames.com/x.jpg',
                                }
                            ],
                            'promotions': {
                                'promotionalOffers': [
                                    {
                                        'promotionalOffers': [
                                            {
                                                'startDate': start,
                                                'endDate': end,
                                                'discountSetting': {
                                                    'discountPercentage': 0,
                                                },
                                            }
                                        ]
                                    }
                                ],
                                'upcomingPromotionalOffers': [],
                            },
                        }
                    ],
                }
            }
        }
    }


@patch('epic_games_notifier.epic_client.requests.Session.get')
def test_fetch_passes_store_params(mock_get):
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        'data': {'Catalog': {'searchStore': {'elements': []}}},
    }
    mock_resp.raise_for_status = MagicMock()
    mock_get.return_value = mock_resp

    with EpicGamesClient(
        locale='de-DE',
        country='DE',
        allow_countries='DE',
    ) as client:
        client.fetch_free_games()

    params = mock_get.call_args.kwargs['params']
    assert params['locale'] == 'de-DE'
    assert params['country'] == 'DE'
    assert params['allowCountries'] == 'DE'


@patch('epic_games_notifier.epic_client.requests.Session.get')
def test_fetch_parses_current_free_game(mock_get):
    now = datetime.now(timezone.utc)
    start = _iso_z(now - timedelta(hours=2))
    end = _iso_z(now + timedelta(days=5))
    mock_resp = MagicMock()
    mock_resp.json.return_value = _minimal_payload_current(start, end)
    mock_resp.raise_for_status = MagicMock()
    mock_get.return_value = mock_resp

    with EpicGamesClient() as client:
        games = client.fetch_free_games()

    assert len(games) == 1
    g = games[0]
    assert g['status'] == 'current'
    assert g['title'] == 'Fixture Game'
    assert g['link'].endswith('/fixture-game')
    assert '/en-US/' in g['link']


@patch('epic_games_notifier.epic_client.requests.Session.get')
def test_fetch_rejects_non_list_elements(mock_get):
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        'data': {'Catalog': {'searchStore': {'elements': {}}}},
    }
    mock_resp.raise_for_status = MagicMock()
    mock_get.return_value = mock_resp

    with EpicGamesClient() as client:
        with pytest.raises(EpicGamesAPIError, match='not a list'):
            client.fetch_free_games()


@patch('epic_games_notifier.epic_client.requests.Session.get')
def test_fetch_invalid_json_raises(mock_get):
    mock_resp = MagicMock()
    mock_resp.json.side_effect = ValueError('bad json')
    mock_resp.raise_for_status = MagicMock()
    mock_get.return_value = mock_resp

    with EpicGamesClient() as client:
        with pytest.raises(EpicGamesAPIError, match='Invalid JSON'):
            client.fetch_free_games()
