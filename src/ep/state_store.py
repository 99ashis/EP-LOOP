"""
Persistence of live anchors: one parquet snapshot per trading day in
data/ep_state/history/, plus ep_state_latest.parquet for a quick look.

load_state_as_of(d) returns the anchors as they stood immediately BEFORE
d (the latest snapshot strictly earlier than d), so a date can be re-run
safely even after later dates have been processed.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from src import config
from src.ep.engine import ANCHOR_COLUMNS

STATE_COLUMNS = ANCHOR_COLUMNS


def _history_paths():
    return sorted(config.EP_STATE_HISTORY_DIR.glob("*.parquet"))


def last_processed_date() -> date | None:
    paths = _history_paths()
    return date.fromisoformat(paths[-1].stem) if paths else None


def load_state_as_of(as_of: date) -> pd.DataFrame:
    candidates = [p for p in _history_paths() if p.stem < as_of.isoformat()]
    if not candidates:
        return pd.DataFrame(columns=ANCHOR_COLUMNS)
    df = pd.read_parquet(candidates[-1])
    for c in ANCHOR_COLUMNS:
        if c not in df.columns:
            df[c] = None
    return df[ANCHOR_COLUMNS]


def save_state(anchors: pd.DataFrame, as_of: date) -> None:
    anchors = anchors[ANCHOR_COLUMNS].copy() if not anchors.empty else pd.DataFrame(columns=ANCHOR_COLUMNS)
    for c in ["NEP_RESULT_DATE"]:
        anchors[c] = pd.to_datetime(anchors[c])
    config.EP_STATE_HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    anchors.to_parquet(config.EP_STATE_LATEST, index=False)
    anchors.to_parquet(config.EP_STATE_HISTORY_DIR / f"{as_of.isoformat()}.parquet", index=False)
