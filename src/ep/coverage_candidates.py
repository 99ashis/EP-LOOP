"""
Potential Coverage: strong, liquid stocks worth considering for research
coverage. Public data only — the firm's internal version additionally drops
stocks it already covers.

A stock is a candidate on a session if it is investable:
  close > Rs 100, 50-session average traded value >= Rs 25 cr, at least 30
  sessions of history;
and shows sustained interest (any of):
  (a) RS Leader on >= 10 of the last 20 sessions (same RS Leader rule as the
      RS Leaders tab: RS30 or RS60 vs Nifty 500 > +20%, average traded value
      > Rs 30 cr, close > Rs 100);
  (b) an active EP with >= 3 Persistent EPs, and still outperforming now
      (RS60 vs Nifty 500 > +20%);
  (c) a NEW_EP in the last 20 sessions from a Neglected base with a results
      date within +/-3 sessions.

Ranked by days as an RS Leader in the last 60 sessions, then RS60. Each row
carries the reasons it qualified, its industry (Nifty 500 members only, from
NSE's list), whether 3+ candidates share that industry (a sector cluster),
its liquidity trend (average traded value now vs ~6 months earlier) and the
date it first appeared on the list in its current run.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from src import config
from src.data.price_store import Panel
from src.ep.features import Features

COLUMNS = ["RANK", "SYMBOL", "CLOSE", "REASONS", "RS_DAYS_20", "RS_DAYS_60", "RS30", "RS60",
           "AVG_TRADED_VALUE_CR", "LIQUIDITY_TREND", "ACTIVE_EP", "PERSISTENT_COUNT", "NEW_EP_DATE",
           "BASE_LABEL", "INDUSTRY", "SECTOR_CLUSTER", "RECENT_LISTING", "SINCE", "NEW"]


@dataclass
class CoveragePre:
    rs_days_20: pd.DataFrame
    rs_days_60: pd.DataFrame
    liquidity_trend: pd.DataFrame
    history: pd.DataFrame
    first_pos: pd.Series


def precompute(panel: Panel, feats: Features) -> CoveragePre:
    close = panel.close
    leader = ((close > config.RS_LEADERS_MIN_CLOSE)
              & ((feats.rs[30] > config.RS_LEADERS_MIN_RS_PCT) | (feats.rs[60] > config.RS_LEADERS_MIN_RS_PCT))
              & (feats.avg_traded_value_cr > config.RS_LEADERS_MIN_AVG_TRADED_VALUE_CR)).astype(float)
    tv = feats.avg_traded_value_cr
    traded = close.notna()
    first_pos = traded.values.argmax(axis=0)
    first_pos = pd.Series(np.where(traded.any(axis=0).values, first_pos, -1), index=close.columns)
    return CoveragePre(
        rs_days_20=leader.rolling(config.COVERAGE_RS_DAYS_WINDOW, min_periods=1).sum(),
        rs_days_60=leader.rolling(config.COVERAGE_RANK_WINDOW, min_periods=1).sum(),
        liquidity_trend=tv / tv.shift(config.COVERAGE_LIQUIDITY_TREND_SESSIONS),
        history=traded.cumsum(),
        first_pos=first_pos,
    )


def _f(x, nd=2):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) or pd.isna(x) else round(float(x), nd)


def candidates(i: int, as_of: pd.Timestamp, panel: Panel, feats: Features, pre: CoveragePre,
               anchors: pd.DataFrame, industries: dict, prev_since: dict, session_index,
               covered: set | None = None) -> pd.DataFrame:
    covered = covered or set()
    close = panel.close.iloc[i]
    tv = feats.avg_traded_value_cr.iloc[i]
    hist = pre.history.iloc[i]
    investable = (close > config.COVERAGE_MIN_CLOSE) & (tv >= config.COVERAGE_MIN_AVG_TRADED_VALUE_CR) \
        & (hist >= config.COVERAGE_MIN_HISTORY_SESSIONS)
    rs20 = pre.rs_days_20.iloc[i]

    ep = {r["SYMBOL"]: r for _, r in anchors.iterrows()} if anchors is not None and not anchors.empty else {}
    rows = []
    for sym in close.index[investable.fillna(False)]:
        if sym in covered:
            continue
        reasons = []
        if rs20.get(sym, 0) >= config.COVERAGE_RS_DAYS_MIN:
            reasons.append(f"RS leader {int(rs20[sym])}/{config.COVERAGE_RS_DAYS_WINDOW} days")
        a = ep.get(sym)
        rs60_now = feats.rs[60].iloc[i].get(sym)
        if (a is not None and int(a["PERSISTENT_COUNT"]) >= config.COVERAGE_MIN_PERSISTENTS
                and rs60_now is not None and not np.isnan(rs60_now) and rs60_now > config.RS_LEADERS_MIN_RS_PCT):
            reasons.append(f"EP with {int(a['PERSISTENT_COUNT'])} Persistents")
        if (a is not None and a.get("NEP_BASE_LABEL") == config.LABEL_NEGLECTED
                and pd.notna(a.get("NEP_RESULT_DATE"))
                and session_index.between(a["NEW_EP_DATE"], as_of) <= config.COVERAGE_RECENT_EP_SESSIONS):
            reasons.append("Neglected-base EP on results")
        if not reasons:
            continue
        recent = (pre.first_pos.get(sym, 0) > 5) and (hist[sym] < config.COVERAGE_LIQUIDITY_TREND_SESSIONS)
        rows.append({
            "SYMBOL": sym, "CLOSE": _f(close[sym]), "REASONS": reasons,
            "RS_DAYS_20": int(rs20.get(sym, 0)), "RS_DAYS_60": int(pre.rs_days_60.iloc[i].get(sym, 0)),
            "RS30": _f(feats.rs[30].iloc[i].get(sym)), "RS60": _f(feats.rs[60].iloc[i].get(sym)),
            "AVG_TRADED_VALUE_CR": _f(tv[sym], 1), "LIQUIDITY_TREND": _f(pre.liquidity_trend.iloc[i].get(sym)),
            "ACTIVE_EP": a is not None, "PERSISTENT_COUNT": int(a["PERSISTENT_COUNT"]) if a is not None else None,
            "NEW_EP_DATE": a["NEW_EP_DATE"] if a is not None else None,
            "BASE_LABEL": a.get("NEP_BASE_LABEL") if a is not None else None,
            "INDUSTRY": industries.get(sym), "RECENT_LISTING": bool(recent),
        })
    df = pd.DataFrame(rows, columns=[c for c in COLUMNS if c not in ("RANK", "SECTOR_CLUSTER", "SINCE", "NEW")])
    if df.empty:
        return pd.DataFrame(columns=COLUMNS)
    counts = df["INDUSTRY"].value_counts()
    df["SECTOR_CLUSTER"] = df["INDUSTRY"].map(lambda x: bool(x) and counts.get(x, 0) >= config.COVERAGE_CLUSTER_MIN)
    df["SINCE"] = df["SYMBOL"].map(lambda s: prev_since.get(s, as_of.strftime("%Y-%m-%d")))
    df["NEW"] = df["SINCE"].map(lambda d: session_index.between(pd.Timestamp(d), as_of) < config.COVERAGE_NEW_SESSIONS)
    df = df.sort_values(["RS_DAYS_60", "RS60", "SYMBOL"], ascending=[False, False, True], na_position="last").reset_index(drop=True)
    df["RANK"] = np.arange(1, len(df) + 1)
    return df[COLUMNS]


def load_covered() -> set[str]:
    """NSE symbols in the firm's coverage list (empty if no list is present)."""
    path = config.COVERAGE_LIST_PATH
    if not path.exists():
        return set()
    try:
        df = pd.read_csv(path)
    except Exception:  # noqa: BLE001
        return set()
    cols = {c.lower().strip(): c for c in df.columns}
    col = cols.get("nse_symbol") or cols.get("symbol")
    return set(df[col].astype(str).str.strip().str.upper()) if col else set()
