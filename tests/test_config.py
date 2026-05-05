"""Config validation tests."""

import pytest

from epic_games_notifier.config import validate_config


def _base_config():
    return {
        'apprise': {'urls': ['discord://a/b']},
    }


def test_validate_accepts_epic_section():
    c = _base_config()
    c['epic'] = {'locale': 'en-GB', 'country': 'GB', 'allow_countries': 'GB'}
    validate_config(c)


def test_validate_rejects_empty_epic_locale():
    c = _base_config()
    c['epic'] = {'locale': '  '}
    with pytest.raises(ValueError, match='epic.locale'):
        validate_config(c)


def test_validate_max_image_size():
    c = _base_config()
    c['advanced'] = {'max_image_size': 5}
    validate_config(c)


def test_validate_rejects_bad_max_image_size():
    c = _base_config()
    c['advanced'] = {'max_image_size': -1}
    with pytest.raises(ValueError, match='max_image_size'):
        validate_config(c)
