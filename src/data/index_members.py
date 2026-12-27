"""
Nifty 500 membership, used for the "3-month movers" market chip.

NSE publishes only the CURRENT member list. Each run downloads it and saves
a dated copy in data/index_members/ only when the membership has changed,
so a history of the index's composition builds up over time. For dates
before the first saved copy, the earliest copy is used (a small bias for
early 2026, exact from the first download onwards).
"""
from __future__ import annotations

import io
import logging
from datetime import date

import pandas as pd
import requests

from src import config

logger = logging.getLogger(__name__)
PREFIX = "nifty500_"


def _snapshots() -> list[tuple[date, set[str]]]:
    out = []
    for p in sorted(config.INDEX_MEMBERS_DIR.glob(f"{PREFIX}*.csv")):
        try:
            d = date.fromisoformat(p.stem.replace(PREFIX, ""))
            syms = set(pd.read_csv(p)["Symbol"].astype(str).str.strip())
        except Exception:  # noqa: BLE001
            continue
        if syms:
            out.append((d, syms))
    return out


def fetch_and_store(as_of: date) -> bool:
    """Download the current list; save a dated copy if it changed. Never raises."""
    session = requests.Session()
    session.headers.update(config.NSE_BASE_HEADERS)
    for url in config.NIFTY500_MEMBERS_URLS:
        try:
            if "nseindia" in url:
                session.get(config.NSE_LANDING_URL, timeout=15)
            resp = session.get(url, timeout=20)
            resp.raise_for_status()
            df = pd.read_csv(io.StringIO(resp.text))
            df.columns = [c.strip() for c in df.columns]
            if "Symbol" not in df.columns or len(df) < 400:
                raise ValueError(f"unexpected file: {len(df)} rows, columns {list(df.columns)[:6]}")
            syms = set(df["Symbol"].astype(str).str.strip())
            snaps = _snapshots()
            if snaps and snaps[-1][1] == syms:
                return True
            config.INDEX_MEMBERS_DIR.mkdir(parents=True, exist_ok=True)
            df.to_csv(config.INDEX_MEMBERS_DIR / f"{PREFIX}{as_of.isoformat()}.csv", index=False)
            logger.info("Saved Nifty 500 membership (%d stocks) from %s.", len(syms), url)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Nifty 500 list download failed from %s: %s", url, exc)
    logger.error("Could not download the Nifty 500 member list; the 3-month movers chip uses the last saved list.")
    return False


def members_mask(sessions: list, symbols: list[str]) -> pd.DataFrame | None:
    """Boolean frame (sessions x symbols): True where the symbol was a member
    on that session, using the latest snapshot on or before it (the earliest
    snapshot for earlier dates). None if no snapshot exists yet."""
    snaps = _snapshots()
    if not snaps:
        return None
    idx = pd.DatetimeIndex(sessions)
    mask = pd.DataFrame(False, index=idx, columns=symbols)
    for k, (d, syms) in enumerate(snaps):
        start = pd.Timestamp.min if k == 0 else pd.Timestamp(d)
        end = pd.Timestamp(snaps[k + 1][0]) if k + 1 < len(snaps) else pd.Timestamp.max
        rows = (idx >= start) & (idx < end)
        cols = [s for s in symbols if s in syms]
        mask.loc[rows, cols] = True
    return mask


def industries() -> dict[str, str]:
    """Symbol -> NSE industry, from the latest saved Nifty 500 list (members only)."""
    paths = sorted(config.INDEX_MEMBERS_DIR.glob(f"{PREFIX}*.csv"))
    if not paths:
        return {}
    try:
        df = pd.read_csv(paths[-1])
        df.columns = [c.strip() for c in df.columns]
        if "Industry" not in df.columns:
            return {}
        return dict(zip(df["Symbol"].astype(str).str.strip(), df["Industry"].astype(str).str.strip()))
    except Exception:  # noqa: BLE001
        return {}
