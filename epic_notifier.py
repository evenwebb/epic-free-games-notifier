#!/usr/bin/env python3
"""Backward-compatible launcher. Prefer: ``python -m epic_games_notifier`` or ``epic-notifier``."""

from epic_games_notifier.cli import main

if __name__ == "__main__":
    main()
