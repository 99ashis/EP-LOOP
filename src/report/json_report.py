"""
JSON files for the GitHub Pages site (docs/index.html):

  docs/data/<date>.json         Calendar tab: that day's NEW / PERSISTENT /
                                SUSTAINED EPs with tags (FAILED/EXPIRED are
                                never shown — requirement R3)
  docs/data/index.json          {date: {new, persistent, sustained}} counts
  docs/data/active/<date>.json  Active EPs tab: every live anchor that day
  docs/data/active_index.json   {date: count}
  docs/data/rs/<date>.json      RS Leaders tab: that day's list
  docs/data/rs_index.json       {date: count}
"""
from __future__ import annotations

import json
import math
from datetime import date

import pandas as pd

from src import config

SECTION_KEYS = {config.STATUS_NEW: "new", config.STATUS_PERSISTENT: "persistent", config.STATUS_SUSTAINED: "sustained"}


def _clean(v):
    if v is None:
        return None
    if isinstance(v, pd.Timestamp):
        return None if pd.isna(v) else v.strftime("%Y-%m-%d")
    if isinstance(v, float):
        return None if math.isnan(v) else round(v, 2)
    if hasattr(v, "item"):          # numpy scalar
        return _clean(v.item())
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def _dma(row, prefix=""):
    return {str(n): _clean(row.get(f"{prefix}ABOVE_{n}DMA")) for n in config.DMA_WINDOWS}


def _dist(row, prefix=""):
    return {str(n): _clean(row.get(f"{prefix}DIST_{n}DMA")) for n in config.DMA_WINDOWS}


def _entry(row: pd.Series) -> dict:
    label = row["LABEL"]
    e = {
        "ticker": row["SYMBOL"], "pct": _clean(row["PCT_MOVE"]), "close": _clean(row["CLOSE"]),
        "new_ep_date": _clean(pd.Timestamp(row["NEW_EP_DATE"])) if pd.notna(row.get("NEW_EP_DATE")) else None,
        "tv_cr": _clean(row.get("TRADED_VALUE_CR")),
    }
    if label == config.STATUS_NEW:
        e["vol_x"] = _clean(row.get("VOLUME_MULTIPLE"))
        e["cs"] = _clean(row.get("CLOSE_STRENGTH"))
    if label in (config.STATUS_PERSISTENT, config.STATUS_SUSTAINED):
        e["count"] = int(row["PERSISTENT_COUNT"] if label == config.STATUS_PERSISTENT else row["SUSTAINED_COUNT"])
        e["sessions"] = _clean(row.get("SESSIONS_SINCE_NEW_EP"))
        e["vs_new_ep"] = _clean(row.get("PCT_VS_NEW_EP_CLOSE"))
    if label in (config.STATUS_NEW, config.STATUS_PERSISTENT):
        e["rs30"], e["rs60"] = _clean(row.get("RS30")), _clean(row.get("RS60"))
        e["dma"], e["dma_dist"] = _dma(row), _dist(row)
        if pd.notna(row.get("RESULT_DATE")):
            e["results"] = {"date": _clean(pd.Timestamp(row["RESULT_DATE"])), "offset": _clean(row.get("RESULT_OFFSET"))}
        if label == config.STATUS_PERSISTENT and bool(row.get("STRONG_PIVOT")):
            e["strong"] = True
    return e


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":")))


def _update_index(name: str, key: str, value) -> None:
    path = config.SITE_DATA_DIR / name
    idx = json.loads(path.read_text()) if path.exists() else {}
    idx[key] = value
    path.write_text(json.dumps(dict(sorted(idx.items())), separators=(",", ":")))


def save_day(output: pd.DataFrame, active: pd.DataFrame, leaders: pd.DataFrame, as_of: date) -> None:
    key = as_of.isoformat()
    sections = {k: [] for k in SECTION_KEYS.values()}
    for _, row in output.iterrows():
        k = SECTION_KEYS.get(row["LABEL"])
        if k:
            sections[k].append(_entry(row))
    _write(config.SITE_DATA_DIR / f"{key}.json", {"date": key, "sections": sections})
    _update_index("index.json", key, {k: len(v) for k, v in sections.items()})

    act = []
    for _, r in active.iterrows():
        act.append({
            "ticker": r["SYMBOL"], "new_ep_date": _clean(pd.Timestamp(r["NEW_EP_DATE"])),
            "new_ep_close": _clean(r["NEW_EP_CLOSE"]), "close": _clean(r["CLOSE"]),
            "vs_new_ep": _clean(r["PCT_VS_NEW_EP_CLOSE"]),
            "p": int(r["PERSISTENT_COUNT"]), "s": int(r["SUSTAINED_COUNT"]),
            "sessions": _clean(r["SESSIONS_SINCE_NEW_EP"]), "left": _clean(r["SESSIONS_LEFT"]),
            "at": {"rs30": _clean(r.get("NEP_RS30")), "rs60": _clean(r.get("NEP_RS60")), "dma": _dma(r, "NEP_")},
            "now": {"rs30": _clean(r.get("NOW_RS30")), "rs60": _clean(r.get("NOW_RS60")), "dma": _dma(r, "NOW_")},
        })
    _write(config.SITE_ACTIVE_DIR / f"{key}.json", {"date": key, "rows": act})
    _update_index("active_index.json", key, len(act))

    rs = []
    for _, r in leaders.iterrows():
        rs.append({
            "ticker": r["SYMBOL"], "close": _clean(r["CLOSE"]), "rs30": _clean(r["RS30"]), "rs60": _clean(r["RS60"]),
            "avg_tv_cr": _clean(r["AVG_TRADED_VALUE_CR"]), "from_high": _clean(r["PCT_FROM_52W_HIGH"]),
            "dma": _dma(r), "active_ep": bool(r["HAS_ACTIVE_EP"]),
        })
    _write(config.SITE_RS_DIR / f"{key}.json", {"date": key, "rows": rs})
    _update_index("rs_index.json", key, len(rs))
