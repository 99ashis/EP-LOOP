"""
NSE trading calendar.

Past sessions are taken from the raw bhavcopy archive (a day with a file is
a day that traded). For dates without a file — today before NSE publishes,
or future dates used for "results in N sessions" — a weekday that is not in
data/nse_holidays.csv is assumed to be a trading day.

Keep data/nse_holidays.csv up to date each December when NSE publishes the
next year's list: without it, the daily run cannot tell a holiday from a
bhavcopy that simply hasn't been published yet.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

import pandas as pd

from src import config


@lru_cache(maxsize=1)
def holidays() -> frozenset[date]:
    if not config.NSE_HOLIDAYS_PATH.exists():
        return frozenset()
    df = pd.read_csv(config.NSE_HOLIDAYS_PATH)
    return frozenset(pd.to_datetime(df["date"]).dt.date)


def holiday_years() -> set[int]:
    return {d.year for d in holidays()}


def is_expected_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays()


def archived_sessions() -> list[date]:
    """Every date with a raw bhavcopy file, ascending."""
    out = []
    for p in config.RAW_BHAVCOPY_DIR.glob("*.csv"):
        try:
            out.append(date.fromisoformat(p.stem[:10]))
        except ValueError:
            continue
    return sorted(out)


def expected_sessions(start: date, end: date) -> list[date]:
    """Weekdays between start and end (inclusive) that are not NSE holidays."""
    days, d = [], start
    while d <= end:
        if is_expected_trading_day(d):
            days.append(d)
        d += timedelta(days=1)
    return days


def session_offset(base: date, other: date, known_sessions: list[date]) -> int:
    """Signed number of trading sessions from `base` to `other`
    (0 = same session, +1 = next session, -1 = previous session).
    Uses archived sessions where available and the holiday calendar beyond."""
    if other == base:
        return 0
    lo, hi = (base, other) if other > base else (other, base)
    known = set(known_sessions)
    last_known = known_sessions[-1] if known_sessions else None
    count = 0
    d = lo + timedelta(days=1)
    while d <= hi:
        if last_known is not None and d <= last_known:
            if d in known:
                count += 1
        elif is_expected_trading_day(d):
            count += 1
        d += timedelta(days=1)
    # If `other` itself is not a session, counting stops one short going forward.
    return count if other > base else -count


def next_session(d: date, known_sessions: list[date]) -> date:
    known = set(known_sessions)
    last_known = known_sessions[-1] if known_sessions else None
    n = d + timedelta(days=1)
    while True:
        if last_known is not None and n <= last_known:
            if n in known:
                return n
        elif is_expected_trading_day(n):
            return n
        n += timedelta(days=1)
