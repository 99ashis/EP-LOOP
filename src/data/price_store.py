"""
Price panel built from the raw bhavcopy archive (data/raw_bhavcopy/).

v1 kept a 100-session rolling parquet in git, rewritten every day. v2 reads
the archive directly — it's already committed, append-only, and the single
source of truth — and keeps only a local, git-ignored parse cache.

The panel is "wide": one row per trading session, one column per symbol.
Closes, highs, lows and volumes are also provided back-adjusted for
corporate actions (splits, bonuses, rights), detected from NSE's own
PREV_CLOSE: when a day's PREV_CLOSE differs from the previous session's
CLOSE by more than config.CORP_ACTION_ADJUST_THRESHOLD, every earlier price
is scaled by that ratio (and volume by its inverse). Day-of rules (the +4%
move, Rs 100 floor, traded value) always use the raw, unadjusted figures.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from src import config
from src.data import calendar
from src.data.bhavcopy_downloader import PRICE_COLUMNS, parse_raw_bhavcopy, raw_path

logger = logging.getLogger(__name__)


@dataclass
class Panel:
    sessions: list[pd.Timestamp]
    close: pd.DataFrame
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    prev_close: pd.DataFrame
    volume: pd.DataFrame
    turnover: pd.DataFrame
    ca_factor: pd.DataFrame          # per-day corporate-action ratio (1.0 = none)
    adj_close: pd.DataFrame
    adj_high: pd.DataFrame
    adj_low: pd.DataFrame
    adj_volume: pd.DataFrame
    pos: dict = field(default_factory=dict)  # Timestamp -> row position

    def __post_init__(self):
        self.pos = {d: i for i, d in enumerate(self.sessions)}


def _load_long(dates: list[date]) -> pd.DataFrame:
    """Parsed EQ rows for the given dates, using the local parse cache."""
    cache = pd.DataFrame(columns=PRICE_COLUMNS)
    if config.PRICE_PANEL_CACHE_PATH.exists():
        try:
            cache = pd.read_parquet(config.PRICE_PANEL_CACHE_PATH)
        except Exception:  # noqa: BLE001 — a corrupt cache is just rebuilt
            cache = pd.DataFrame(columns=PRICE_COLUMNS)
    cached_dates = set(pd.to_datetime(cache["DATE"]).dt.date) if not cache.empty else set()
    missing = [d for d in dates if d not in cached_dates and raw_path(d).exists()]
    if missing:
        parts = [parse_raw_bhavcopy(raw_path(d), d) for d in missing]
        cache = pd.concat([cache] + parts, ignore_index=True) if not cache.empty else pd.concat(parts, ignore_index=True)
        cache = cache.drop_duplicates(subset=["SYMBOL", "DATE"], keep="last")
        try:
            config.PRICE_DIR.mkdir(parents=True, exist_ok=True)
            cache.to_parquet(config.PRICE_PANEL_CACHE_PATH, index=False)
        except Exception:  # noqa: BLE001 — cache is optional
            logger.warning("Could not write price cache; continuing without it.")
    wanted = pd.to_datetime(pd.Series(dates))
    return cache[pd.to_datetime(cache["DATE"]).isin(wanted)]


def build_panel(end_date: date | None = None, sessions: int | None = config.PANEL_SESSIONS) -> Panel:
    """Panel of the last `sessions` archived sessions up to and including
    `end_date` (default: latest archived session). sessions=None loads the
    whole archive."""
    all_sessions = calendar.archived_sessions()
    if end_date is not None:
        all_sessions = [d for d in all_sessions if d <= end_date]
    if sessions is not None:
        all_sessions = all_sessions[-sessions:]
    if not all_sessions:
        raise RuntimeError("No raw bhavcopy files found in the archive.")

    long = _load_long(all_sessions)
    long = long.copy()
    long["DATE"] = pd.to_datetime(long["DATE"])
    idx = pd.DatetimeIndex(pd.to_datetime(all_sessions))

    def wide(col: str) -> pd.DataFrame:
        w = long.pivot_table(index="DATE", columns="SYMBOL", values=col, aggfunc="last")
        return w.reindex(idx).astype(float)

    close = wide("CLOSE")
    cols = close.columns
    frames = {c: wide(c).reindex(columns=cols) for c in ["OPEN", "HIGH", "LOW", "PREV_CLOSE", "VOLUME", "TURNOVER"]}

    # --- corporate-action factors from NSE's own PREV_CLOSE ---
    last_close = close.ffill().shift(1)
    ratio = frames["PREV_CLOSE"] / last_close
    dev = (ratio - 1).abs()
    # A session missing from the archive (e.g. a Sunday special session, or
    # a day the daily run never fetched) makes PREV_CLOSE differ from our
    # previous close for most stocks at once. On such dates only a split /
    # bonus-sized jump counts as a corporate action.
    share_off = (dev > config.CORP_ACTION_ADJUST_THRESHOLD).sum(axis=1) / ratio.notna().sum(axis=1).clip(lower=1)
    gap_day = share_off > config.CORP_ACTION_GAP_DAY_SHARE
    strict = (ratio < config.CORP_ACTION_GAP_MIN_RATIO) | (ratio > config.CORP_ACTION_GAP_MAX_RATIO)
    # Same for a stock that didn't trade (in EQ) on the previous session —
    # e.g. moving back from the BE series — its last close is stale.
    traded_prev = close.shift(1).notna()
    normal = (dev > config.CORP_ACTION_ADJUST_THRESHOLD) & traded_prev & ~gap_day.values[:, None]
    is_ca = normal | (strict & (gap_day.values[:, None] | ~traded_prev))
    factor = ratio.where(is_ca & ratio.notna() & (ratio > 0), 1.0)
    # multiplier for row t = product of factors strictly after t
    rev = factor.iloc[::-1]
    mult = rev.cumprod().iloc[::-1].shift(-1).fillna(1.0)

    return Panel(
        sessions=list(idx),
        close=close,
        open=frames["OPEN"],
        high=frames["HIGH"],
        low=frames["LOW"],
        prev_close=frames["PREV_CLOSE"],
        volume=frames["VOLUME"],
        turnover=frames["TURNOVER"],
        ca_factor=factor,
        adj_close=close * mult,
        adj_high=frames["HIGH"] * mult,
        adj_low=frames["LOW"] * mult,
        adj_volume=frames["VOLUME"] / mult,
    )


def load_benchmarks(sessions: list[pd.Timestamp]) -> pd.DataFrame:
    """Benchmark closes aligned to the panel's sessions (no forward-fill:
    a missing index close stays missing)."""
    cols = list(config.BENCHMARK_INDICES.keys())
    if not config.BENCHMARK_HISTORY_PATH.exists():
        return pd.DataFrame(index=pd.DatetimeIndex(sessions), columns=cols, dtype=float)
    b = pd.read_parquet(config.BENCHMARK_HISTORY_PATH)
    b["DATE"] = pd.to_datetime(b["DATE"])
    b = b.drop_duplicates(subset=["DATE"], keep="last").set_index("DATE")
    for c in cols:
        if c not in b.columns:
            b[c] = np.nan
    return b[cols].astype(float).reindex(pd.DatetimeIndex(sessions))
