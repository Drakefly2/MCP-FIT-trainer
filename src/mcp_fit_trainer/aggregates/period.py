"""Shared period-string resolution for every period-taking MCP tool."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Optional, Tuple

from .. import config

_PERIOD_RE = re.compile(r"^(\d+)([dwm])$")


def resolve_period(period: Optional[str], today: Optional[date] = None) -> Tuple[Optional[date], date]:
    """Resolve a period shorthand into (start_date, end_date).

    Supported: "<N>d"/"<N>w"/"<N>m" (N days/weeks/months back from today),
    "season" (from SEASON_START_MONTH of the current or previous year),
    "ytd" (Jan 1 to today), "all"/None (no lower bound).
    """
    today = today or date.today()

    if period in (None, "all"):
        return None, today

    if period == "ytd":
        return date(today.year, 1, 1), today

    if period == "season":
        start_year = today.year if today.month >= config.SEASON_START_MONTH else today.year - 1
        return date(start_year, config.SEASON_START_MONTH, 1), today

    match = _PERIOD_RE.match(period)
    if not match:
        raise ValueError(f"Unrecognized period '{period}'")

    n, unit = int(match.group(1)), match.group(2)
    if unit == "d":
        delta = timedelta(days=n)
    elif unit == "w":
        delta = timedelta(weeks=n)
    else:  # month, approximated as 30 days
        delta = timedelta(days=n * 30)

    return today - delta, today
