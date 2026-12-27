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
  docs/data/regime.json         {date: market phase + indicators} (badge)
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
        e["base"] = {"ret60": _clean(row.get("PRIOR_60D_RET")), "label": _clean(row.get("BASE_LABEL"))}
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
            "base": {"ret60": _clean(r.get("NEP_PRIOR_60D_RET")), "label": _clean(r.get("NEP_BASE_LABEL"))},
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


PHASE_TEXT = {
    "RISING": "Rising market",
    "FALLING_IMPROVING": "Falling market · breadth improving",
    "FALLING_DETERIORATING": "Falling market · breadth deteriorating",
    "FALLING": "Falling market",
}


def regime_entry(row: pd.Series) -> dict:
    def idx(key):
        return {"close": _clean(row.get(f"{key}_CLOSE")), "ma50": _clean(row.get(f"{key}_MA50")),
                "above": _clean(row.get(f"{key}_ABOVE_MA50")), "ma_rising": _clean(row.get(f"{key}_MA50_RISING"))}
    above = row.get("BREADTH_ABOVE_50")
    return {
        "phase": _clean(row.get("PHASE")),
        "n500": idx("NIFTY500"),
        "ms400": idx("MIDSMALL400"),
        "breadth": {"pct": _clean(row.get("BREADTH_PCT")), "chg10": _clean(row.get("BREADTH_CHANGE_10")),
                    "above50": None if above is None or pd.isna(above) else bool(above)},
        "st": {"phase": _clean(row.get("ST_PHASE")), "n500": _clean(row.get("NIFTY500_ST")),
               "ms400": _clean(row.get("MIDSMALL400_ST"))},
        "movers": {"up": _int(row.get("MOVERS_UP")), "down": _int(row.get("MOVERS_DOWN")),
                   "n": _int(row.get("MOVERS_N")), "verdict": _clean(row.get("MOVERS_VERDICT")),
                   "net_chg10": _int(row.get("MOVERS_NET_CHANGE_10"))},
    }


def _int(v):
    v = _clean(v)
    return None if v is None else int(round(float(v)))


ST_TEXT = {"RISING": "Rising", "CAUTION": "Caution", "MIXED": "Mixed",
           "UPTREND": "Uptrend", "NEUTRAL": "Neutral"}
MOVERS_TEXT = {"BROAD_STRENGTH": "broad strength", "MIXED": "mixed", "BROAD_WEAKNESS": "broad weakness"}


def regime_line(row: pd.Series | None) -> str:
    if row is None or pd.isna(row.get("PHASE")):
        return "Market: not enough history yet"
    b, c = row.get("BREADTH_PCT"), row.get("BREADTH_CHANGE_10")
    ms = "above" if bool(row.get("MIDSMALL400_ABOVE_MA50")) else "below"
    n5 = row.get("NIFTY500_ABOVE_MA50")
    n5s = "" if pd.isna(n5) else f", Nifty 500 {'above' if bool(n5) else 'below'} 50-DMA"
    br = "" if pd.isna(b) else f", breadth {b:.0f}% ({'+' if c >= 0 else ''}{c:.1f} pts in 10 sessions)" if not pd.isna(c) else f", breadth {b:.0f}%"
    line = f"Market: {PHASE_TEXT.get(row['PHASE'], row['PHASE'])} (MIDSML 400 {ms} 50-DMA{n5s}{br})"
    if not pd.isna(row.get("MOVERS_UP")):
        line += (f"\n3-month movers (Nifty 500): {int(row['MOVERS_UP'])} up 25%+ / {int(row['MOVERS_DOWN'])} down 25%+"
                 f" — {MOVERS_TEXT.get(row['MOVERS_VERDICT'], '')}")
    if isinstance(row.get("ST_PHASE"), str):
        line += (f"\nVery short term (10/20-day): {ST_TEXT[row['ST_PHASE']]}"
                 f" (Nifty 500 {ST_TEXT.get(row.get('NIFTY500_ST'), '-')}, MIDSML 400 {ST_TEXT.get(row.get('MIDSMALL400_ST'), '-')})")
    return line


def save_regime(regime: pd.DataFrame, dates: list[date]) -> None:
    path = config.SITE_REGIME_PATH
    data = json.loads(path.read_text()) if path.exists() else {}
    for d in dates:
        ts = pd.Timestamp(d)
        if ts in regime.index:
            data[d.isoformat()] = regime_entry(regime.loc[ts])
    path.write_text(json.dumps(dict(sorted(data.items())), separators=(",", ":")))


def save_coverage(as_of: date, list_date, list_size: int, review: pd.DataFrame, potential: pd.DataFrame,
                  unmatched: list | None = None) -> dict:
    """Coverage tab data. Returns {symbol: since} for Potential Coverage on the next day."""
    key = as_of.isoformat()
    rev = []
    if review is not None:
        for _, r in review.iterrows():
            rev.append({
                "ticker": r["SYMBOL"], "company": _clean(r["COMPANY"]), "rating": _clean(r["RATING"]),
                "target": _clean(r["TARGET"]), "close": _clean(r["CLOSE"]), "upside": _clean(r["UPSIDE_PCT"]),
                "band": r["BAND"], "flags": list(r["FLAGS"]), "priority": _int(r["PRIORITY"]),
                "results_in": _int(r["RESULTS_IN"]), "days_since_update": _int(r["DAYS_SINCE_UPDATE"]),
                "rs30": _clean(r["RS30"]), "rs60": _clean(r["RS60"]), "ep": bool(r["ACTIVE_EP"]),
                "p": _int(r["PERSISTENT_COUNT"]),
            })
    pot = []
    for _, r in potential.iterrows():
        pot.append({
            "rank": int(r["RANK"]), "ticker": r["SYMBOL"], "close": _clean(r["CLOSE"]), "why": list(r["WHY"]),
            "rs30": _clean(r["RS30"]), "rs60": _clean(r["RS60"]), "avg_tv_cr": _clean(r["AVG_TRADED_VALUE_CR"]),
            "liq_trend": _clean(r["LIQUIDITY_TREND"]), "ep_events": int(r["EP_EVENTS_60"]),
            "new_ep_date": _clean(pd.Timestamp(r["NEW_EP_DATE"])), "p": int(r["PERSISTENT_COUNT"]),
            "base": _clean(r["BASE_LABEL"]), "industry": _clean(r["INDUSTRY"]), "cluster": bool(r["SECTOR_CLUSTER"]),
            "since": r["SINCE"], "new": bool(r["NEW"]),
        })
    attention = sum(1 for r in rev if r["priority"] is not None)
    _write(config.SITE_COVERAGE_DIR / f"{key}.json", {
        "date": key, "house": config.COVERAGE_HOUSE, "list_date": list_date.isoformat() if list_date else None,
        "list_size": list_size, "unmatched": unmatched or [],
        "review": rev, "potential": pot})
    _update_index("coverage_index.json", key, {"a": attention if list_date else None, "p": len(pot)})
    return {r["ticker"]: r["since"] for r in pot}


def load_coverage_since(before: date) -> dict:
    """{symbol: since} from the latest Potential Coverage file before `before`."""
    files = sorted(p for p in config.SITE_COVERAGE_DIR.glob("*.json") if p.stem < before.isoformat())
    if not files:
        return {}
    try:
        return {r["ticker"]: r["since"] for r in json.loads(files[-1].read_text()).get("potential", [])}
    except Exception:  # noqa: BLE001
        return {}
