"""
Permanent log of every labelled day (NEW_EP, PERSISTENT_EP, SUSTAINED_EP,
FAILED, EXPIRED), keyed by (SYMBOL, DATE, LABEL) so re-running a date never
duplicates rows. Each row carries its parent NEW_EP_DATE, which is how the
Track Record links Persistents and failures back to their NEW_EP.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from src import config

EVENTS_LOG_COLUMNS = ["SYMBOL", "DATE", "LABEL", "CLOSE", "NEW_EP_DATE", "NEW_EP_CLOSE",
                      "PERSISTENT_COUNT", "SUSTAINED_COUNT"]


def load_events_log() -> pd.DataFrame:
    if not config.EFFICACY_EVENTS_LOG_PATH.exists():
        return pd.DataFrame(columns=EVENTS_LOG_COLUMNS)
    return pd.read_parquet(config.EFFICACY_EVENTS_LOG_PATH)


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    df = df[EVENTS_LOG_COLUMNS].copy()
    df["DATE"] = pd.to_datetime(df["DATE"])
    df["NEW_EP_DATE"] = pd.to_datetime(df["NEW_EP_DATE"])
    for c in ["CLOSE", "NEW_EP_CLOSE"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    for c in ["PERSISTENT_COUNT", "SUSTAINED_COUNT"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("Int64")
    return df


def append_events(frames: list[pd.DataFrame]) -> None:
    frames = [f for f in frames if f is not None and not f.empty]
    if not frames:
        return
    new = _normalise(pd.concat(frames, ignore_index=True))
    existing = load_events_log()
    combined = pd.concat([_normalise(existing), new], ignore_index=True) if not existing.empty else new
    combined = combined.drop_duplicates(subset=["SYMBOL", "DATE", "LABEL"], keep="last")
    combined = combined.sort_values(["DATE", "SYMBOL", "LABEL"]).reset_index(drop=True)
    config.EFFICACY_DIR.mkdir(parents=True, exist_ok=True)
    combined.to_parquet(config.EFFICACY_EVENTS_LOG_PATH, index=False)


def drop_from(start: date) -> None:
    """Remove events on/after `start` (used before re-processing those dates)."""
    log = load_events_log()
    if log.empty:
        return
    log = log[pd.to_datetime(log["DATE"]) < pd.Timestamp(start)]
    log.to_parquet(config.EFFICACY_EVENTS_LOG_PATH, index=False)
