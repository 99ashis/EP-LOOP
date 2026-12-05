"""
Research queue: which symbols get fundamental + news research today.

Rule 1 (same day): the 1st PERSISTENT_EP of an anchor, or its 3rd
SUSTAINED_EP.
Rule 2 (lagging): a 5D or 10D Track Record window resolved today to
Persistent x2 or Persistent x3+ — the re-confirmation groups.

A symbol queued by both rules appears once (Rule 1's row is kept).
NEW_EP, FAILED and EXPIRED never trigger research.
"""
from __future__ import annotations

import logging
from datetime import date

import pandas as pd

from src import config

logger = logging.getLogger(__name__)

QUEUE_COLUMNS = ["SYMBOL", "TRIGGER_REASON_FOR_RESEARCH", "LABEL", "NEW_EP_DATE", "NEW_EP_CLOSE",
                 "SESSIONS_SINCE_NEW_EP", "CLOSE", "PCT_MOVE"]

PERSISTENT_TRIGGER_COUNT = 1
SUSTAINED_TRIGGER_COUNT = 3
WINDOW_TRIGGER_WINDOWS = {"5D", "10D"}
WINDOW_TRIGGER_GROUPS = {config.GROUP_P2: "Persistent ×2", config.GROUP_P3PLUS: "Persistent ×3+"}


def _rule1(output: pd.DataFrame) -> pd.DataFrame:
    if output.empty:
        return pd.DataFrame(columns=QUEUE_COLUMNS)
    hit = output[
        ((output["LABEL"] == config.STATUS_PERSISTENT) & (output["PERSISTENT_COUNT"] == PERSISTENT_TRIGGER_COUNT))
        | ((output["LABEL"] == config.STATUS_SUSTAINED) & (output["SUSTAINED_COUNT"] == SUSTAINED_TRIGGER_COUNT))
    ]
    rows = []
    for _, r in hit.iterrows():
        reason = ("1st Persistent pivot for this NEW_EP — check if fundamentals support continued conviction"
                  if r["LABEL"] == config.STATUS_PERSISTENT
                  else "3rd Sustained day for this NEW_EP — check if fundamentals confirm the move is holding")
        rows.append({"SYMBOL": r["SYMBOL"], "TRIGGER_REASON_FOR_RESEARCH": reason, "LABEL": r["LABEL"],
                     "NEW_EP_DATE": r["NEW_EP_DATE"], "NEW_EP_CLOSE": r["NEW_EP_CLOSE"],
                     "SESSIONS_SINCE_NEW_EP": r["SESSIONS_SINCE_NEW_EP"], "CLOSE": r["CLOSE"],
                     "PCT_MOVE": r["PCT_MOVE"]})
    return pd.DataFrame(rows, columns=QUEUE_COLUMNS)


def _rule2(resolved: pd.DataFrame | None) -> pd.DataFrame:
    if resolved is None or resolved.empty:
        return pd.DataFrame(columns=QUEUE_COLUMNS)
    hit = resolved[resolved["WINDOW_KEY"].isin(WINDOW_TRIGGER_WINDOWS) & resolved["GROUP"].isin(WINDOW_TRIGGER_GROUPS)]
    rows = []
    for _, r in hit.iterrows():
        rows.append({"SYMBOL": r["SYMBOL"],
                     "TRIGGER_REASON_FOR_RESEARCH": f"{r['WINDOW_KEY']} window resolved to {WINDOW_TRIGGER_GROUPS[r['GROUP']]}",
                     "LABEL": config.STATUS_PERSISTENT, "NEW_EP_DATE": r["NEW_EP_DATE"],
                     "NEW_EP_CLOSE": r["NEW_EP_CLOSE"], "SESSIONS_SINCE_NEW_EP": None, "CLOSE": None, "PCT_MOVE": None})
    return pd.DataFrame(rows, columns=QUEUE_COLUMNS)


def build_research_queue(output: pd.DataFrame, as_of: date, resolved_windows: pd.DataFrame | None = None) -> pd.DataFrame:
    parts = [p for p in (_rule1(output), _rule2(resolved_windows)) if not p.empty]
    if not parts:
        return pd.DataFrame(columns=QUEUE_COLUMNS)
    queue = pd.concat(parts, ignore_index=True).drop_duplicates(subset="SYMBOL", keep="first").reset_index(drop=True)
    logger.info("Research queue for %s: %d symbol(s).", as_of, len(queue))
    return queue


def save_research_queue(queue: pd.DataFrame, as_of: date) -> None:
    path = config.RESEARCH_QUEUE_DIR / f"research_queue_{as_of.isoformat()}.csv"
    queue.to_csv(path, index=False)
