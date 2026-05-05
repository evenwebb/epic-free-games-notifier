"""YAML configuration loading and validation."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any, Optional, Tuple, Union

import yaml

_LOG_LEVELS = frozenset({'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'})


def setup_logging(log_level: str = 'INFO', log_file: Optional[str] = None) -> None:
    log_format = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    date_format = '%Y-%m-%d %H:%M:%S'
    level = getattr(logging, log_level.upper(), logging.INFO)

    logging.basicConfig(level=level, format=log_format, datefmt=date_format, force=True)

    if not log_file:
        return

    log_path = Path(log_file)
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
    except (PermissionError, OSError) as e:
        print(f"Warning: Could not create log directory: {e}", file=sys.stderr)
        return

    try:
        handler = logging.FileHandler(log_file)
        handler.setLevel(level)
        handler.setFormatter(logging.Formatter(log_format, datefmt=date_format))
        logging.getLogger().addHandler(handler)
    except OSError as e:
        print(f"Warning: Could not create log file: {e}", file=sys.stderr)


def load_config(config_path: str = 'config.yaml') -> dict[str, Any]:
    config_file = Path(config_path).resolve()

    try:
        config_file.relative_to(Path.cwd())
    except ValueError:
        if not Path(config_path).is_absolute():
            raise ValueError(f"Config path appears to use path traversal: {config_path}") from None

    if not config_file.exists():
        raise FileNotFoundError(
            f"Config file not found: {config_path}\n"
            f"Please create one based on config.example.yaml"
        )

    try:
        with open(config_file, encoding='utf-8') as f:
            config = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise ValueError(f"Invalid YAML in config file: {e}") from e
    except OSError as e:
        raise RuntimeError(f"Failed to read config file: {e}") from e

    if not config:
        raise ValueError("Config file is empty")

    if 'apprise' not in config or not config['apprise'].get('urls'):
        raise ValueError("No Apprise URLs configured in config file")

    return config


def validate_config(config: dict[str, Any]) -> None:
    if not isinstance(config.get('apprise', {}).get('urls'), list):
        raise ValueError("apprise.urls must be a list")

    if len(config['apprise']['urls']) == 0:
        raise ValueError("At least one Apprise URL must be configured")

    bool_fields = [
        ('apprise', 'download_images'),
        ('notifications', 'notify_current'),
        ('notifications', 'notify_upcoming'),
        ('notifications', 'send_summary'),
        ('notifications', 'send_errors'),
    ]

    for section, field in bool_fields:
        if section in config and field in config[section]:
            if not isinstance(config[section][field], bool):
                raise ValueError(f"{section}.{field} must be a boolean")

    if 'tracker' in config and 'cleanup_days' in config['tracker']:
        cleanup_days = config['tracker']['cleanup_days']
        if not isinstance(cleanup_days, int) or cleanup_days < 0:
            raise ValueError("tracker.cleanup_days must be a non-negative integer")

    if 'logging' in config:
        log_cfg = config['logging']
        if 'level' in log_cfg and log_cfg['level'] is not None:
            if not isinstance(log_cfg['level'], str):
                raise ValueError("logging.level must be a string")
            if log_cfg['level'].upper().strip() not in _LOG_LEVELS:
                raise ValueError(
                    "logging.level must be one of: DEBUG, INFO, WARNING, ERROR, CRITICAL"
                )
        if 'file' in log_cfg and log_cfg['file'] is not None:
            if not isinstance(log_cfg['file'], str):
                raise ValueError("logging.file must be a string (or empty)")

    if 'advanced' in config and 'api_timeout' in config['advanced']:
        t = config['advanced']['api_timeout']
        if not isinstance(t, (list, tuple)) or len(t) != 2:
            raise ValueError("advanced.api_timeout must be a two-element list, e.g. [5, 30]")
        try:
            int(t[0])
            int(t[1])
        except (TypeError, ValueError) as e:
            raise ValueError("advanced.api_timeout values must be integers") from e

    if 'advanced' in config and 'max_image_size' in config['advanced']:
        m = config['advanced']['max_image_size']
        if isinstance(m, bool) or not isinstance(m, (int, float)):
            raise ValueError("advanced.max_image_size must be a number (megabytes)")
        if m <= 0:
            raise ValueError("advanced.max_image_size must be positive")

    if config.get('epic'):
        ep = config['epic']
        if not isinstance(ep, dict):
            raise ValueError("epic must be a mapping")
        for key in ('locale', 'country', 'allow_countries'):
            if key not in ep or ep[key] is None:
                continue
            val = ep[key]
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"epic.{key} must be a non-empty string when set")


def resolve_logging(args: argparse.Namespace, config: dict[str, Any]) -> Tuple[str, Optional[str]]:
    level_raw: Union[str, None] = getattr(args, 'log_level', None)
    if level_raw is None:
        raw = config.get('logging', {}).get('level', 'INFO')
        level_raw = raw if isinstance(raw, str) else 'INFO'
    level = level_raw.upper().strip()
    if level not in _LOG_LEVELS:
        level = 'INFO'

    log_file: Optional[str] = getattr(args, 'log_file', None)
    if log_file is None:
        raw_file = config.get('logging', {}).get('file')
        log_file = raw_file if isinstance(raw_file, str) and raw_file.strip() else None
    elif isinstance(log_file, str) and not log_file.strip():
        log_file = None

    return level, log_file
