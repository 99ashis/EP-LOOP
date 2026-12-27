"""
EP engine — v2 (spec agreed 5 Dec 2026; see docs/METHODOLOGY.md).

NEW_EP (stock has no live anchor) — all on the same day:
  close >= +4% vs previous close; volume >= 5x the median volume of the
  previous 50 sessions; close in the top 60% of the day's range (high == low
  passes); traded value > Rs 50 cr; close > Rs 100.
  The NEW_EP becomes the stock's anchor: anchor price = NEW_EP close,
  floor = pre-anchor close (the close of the session before the NEW_EP).

While the anchor is alive, each day is checked in this order:
  1. FAILED        close < pre-anchor close  -> anchor ends.
  2. PERSISTENT_EP close >= +3% vs previous close, close > NEW_EP close,
                   traded value > Rs 20 cr (no volume check). A move that
                   meets the full NEW_EP rules also counts as a Persistent
                   (STRONG_PIVOT = True). Restarts the 50-session clock.
  3. SUSTAINED_EP  +1% <= move < +3%, close > NEW_EP close, traded value
                   > Rs 10 cr. Does NOT restart the clock.
  4. EXPIRED       50 sessions since the NEW_EP or the last Persistent with
                   no Persistent -> anchor ends.
Once an anchor ends the stock can fire a fresh NEW_EP straight away.

Tags on NEW_EP and PERSISTENT_EP (fresh each time): RS30 / RS60 vs Nifty
500 and above/below the 20/50/100 DMA, all as of the session BEFORE the
event; results within +/-3 trading sessions of the event date.
SUSTAINED_EP carries the light set only: count, sessions since NEW_EP,
% above NEW_EP close.
"""
from __future__ import annotations

import bisect
import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd

from src import config
from src.data.price_store import Panel
from src.ep.features import Features, base_label, tag_values

logger = logging.getLogger(__name__)

TAG_KEYS = (
    [f"RS{n}" for n in config.RS_WINDOWS]
    + [f"ABOVE_{n}DMA" for n in config.DMA_WINDOWS]
    + [f"DIST_{n}DMA" for n in config.DMA_WINDOWS]
)

ANCHOR_COLUMNS = [
    "SYMBOL", "NEW_EP_DATE", "NEW_EP_CLOSE", "PRE_ANCHOR_CLOSE",
    "PERSISTENT_COUNT", "SUSTAINED_COUNT", "LAST_PERSISTENT_DATE", "CLOCK_START_DATE",
    "NEP_RESULT_DATE", "NEP_RESULT_OFFSET", "NEP_PRIOR_60D_RET", "NEP_BASE_LABEL",
] + [f"NEP_{k}" for k in TAG_KEYS]

OUTPUT_COLUMNS = [
    "DATE", "SYMBOL", "LABEL", "CLOSE", "PREV_CLOSE", "PCT_MOVE", "TRADED_VALUE_CR",
    "VOLUME_MULTIPLE", "CLOSE_STRENGTH", "STRONG_PIVOT",
    "NEW_EP_DATE", "NEW_EP_CLOSE", "PRE_ANCHOR_CLOSE",
    "PERSISTENT_COUNT", "SUSTAINED_COUNT", "SESSIONS_SINCE_NEW_EP", "PCT_VS_NEW_EP_CLOSE",
    "RESULT_DATE", "RESULT_OFFSET", "PRIOR_60D_RET", "RANGE_6M", "BASE_LABEL",
] + TAG_KEYS

ACTIVE_COLUMNS = [
    "SYMBOL", "NEW_EP_DATE", "NEW_EP_CLOSE", "CLOSE", "PCT_VS_NEW_EP_CLOSE",
    "PERSISTENT_COUNT", "SUSTAINED_COUNT", "SESSIONS_SINCE_NEW_EP", "SESSIONS_LEFT",
    "NEP_PRIOR_60D_RET", "NEP_BASE_LABEL",
] + [f"NEP_{k}" for k in TAG_KEYS] + [f"NOW_{k}" for k in TAG_KEYS]

RS_LEADER_COLUMNS = [
    "SYMBOL", "CLOSE", "RS30", "RS60", "AVG_TRADED_VALUE_CR", "LIQUIDITY_TREND",
    "ABOVE_20DMA", "ABOVE_50DMA", "ABOVE_100DMA", "HAS_ACTIVE_EP",
]


@dataclass
class DayResult:
    anchors: pd.DataFrame
    output: pd.DataFrame
    active: pd.DataFrame
    rs_leaders: pd.DataFrame


class SessionIndex:
    """Session positions over the whole archive (anchors can outlive the panel)."""

    def __init__(self, sessions: list):
        self.sessions = [pd.Timestamp(s) for s in sessions]

    def between(self, a, b) -> int:
        """Sessions from a to b (0 if same session)."""
        a, b = pd.Timestamp(a), pd.Timestamp(b)
        return bisect.bisect_left(self.sessions, b) - bisect.bisect_left(self.sessions, a)


def _num(df: pd.DataFrame, i: int, sym: str) -> float:
    if i < 0 or sym not in df.columns:
        return np.nan
    return df.iat[i, df.columns.get_loc(sym)]


def _ok(x) -> bool:
    return x is not None and not (isinstance(x, float) and np.isnan(x))


def _meets_new_ep(feats: Features, panel: Panel, i: int, sym: str) -> bool:
    move = _num(feats.move_pct, i, sym)
    vm = _num(feats.volume_multiple, i, sym)
    cs = _num(feats.close_strength, i, sym)
    tv = _num(feats.traded_value_cr, i, sym)
    close = _num(panel.close, i, sym)
    return (
        _ok(move) and move >= config.NEW_EP_MIN_MOVE_PCT
        and _ok(vm) and vm >= config.NEW_EP_VOLUME_MULTIPLE
        and _ok(cs) and cs >= config.NEW_EP_MIN_CLOSE_STRENGTH
        and _ok(tv) and tv > config.NEW_EP_MIN_TRADED_VALUE_CR
        and _ok(close) and close > config.NEW_EP_MIN_CLOSE
    )


def _r(x, nd=2):
    return None if not _ok(x) else round(float(x), nd)


def run_day(
    as_of: pd.Timestamp,
    panel: Panel,
    feats: Features,
    prior_anchors: pd.DataFrame,
    results_lookup,
    session_index: SessionIndex,
) -> DayResult:
    as_of = pd.Timestamp(as_of)
    i = panel.pos[as_of]
    traded_today = set(panel.close.columns[panel.close.iloc[i].notna()])

    out_rows: list[dict] = []
    live: list[dict] = []

    def base_row(sym: str, label: str, anchor: dict | None) -> dict:
        close = _num(panel.close, i, sym)
        row = {
            "DATE": as_of, "SYMBOL": sym, "LABEL": label,
            "CLOSE": _r(close), "PREV_CLOSE": _r(_num(panel.prev_close, i, sym)),
            "PCT_MOVE": _r(_num(feats.move_pct, i, sym)),
            "TRADED_VALUE_CR": _r(_num(feats.traded_value_cr, i, sym)),
            "VOLUME_MULTIPLE": _r(_num(feats.volume_multiple, i, sym)),
            "CLOSE_STRENGTH": _r(_num(feats.close_strength, i, sym)),
            "STRONG_PIVOT": None,
        }
        if anchor is not None:
            row.update({
                "NEW_EP_DATE": anchor["NEW_EP_DATE"], "NEW_EP_CLOSE": _r(anchor["NEW_EP_CLOSE"]),
                "PRE_ANCHOR_CLOSE": _r(anchor["PRE_ANCHOR_CLOSE"]),
                "PERSISTENT_COUNT": int(anchor["PERSISTENT_COUNT"]),
                "SUSTAINED_COUNT": int(anchor["SUSTAINED_COUNT"]),
                "SESSIONS_SINCE_NEW_EP": session_index.between(anchor["NEW_EP_DATE"], as_of),
                "PCT_VS_NEW_EP_CLOSE": _r((close / anchor["NEW_EP_CLOSE"] - 1) * 100) if _ok(close) else None,
            })
        return row

    def full_tags(sym: str, row: dict) -> None:
        row.update(tag_values(feats, i - 1, sym))
        rd, off = results_lookup.tag(sym, as_of.date())
        row["RESULT_DATE"] = pd.Timestamp(rd) if rd else None
        row["RESULT_OFFSET"] = off

    # ---------------- live anchors ----------------
    for _, a in prior_anchors.iterrows():
        anchor = a.to_dict()
        sym = anchor["SYMBOL"]

        if sym in traded_today:
            # keep anchor prices comparable across a split/bonus on this day
            f = _num(panel.ca_factor, i, sym)
            if _ok(f) and f != 1.0:
                anchor["NEW_EP_CLOSE"] *= f
                anchor["PRE_ANCHOR_CLOSE"] *= f

            close = _num(panel.close, i, sym)
            move = _num(feats.move_pct, i, sym)
            tv = _num(feats.traded_value_cr, i, sym)

            if close < anchor["PRE_ANCHOR_CLOSE"]:
                out_rows.append(base_row(sym, config.STATUS_FAILED, anchor))
                continue

            strong = _meets_new_ep(feats, panel, i, sym)
            persistent = strong or (
                _ok(move) and move >= config.PERSISTENT_MIN_MOVE_PCT
                and close > anchor["NEW_EP_CLOSE"]
                and _ok(tv) and tv > config.PERSISTENT_MIN_TRADED_VALUE_CR
            )
            if persistent:
                anchor["PERSISTENT_COUNT"] = int(anchor["PERSISTENT_COUNT"]) + 1
                anchor["LAST_PERSISTENT_DATE"] = as_of
                anchor["CLOCK_START_DATE"] = as_of
                row = base_row(sym, config.STATUS_PERSISTENT, anchor)
                row["STRONG_PIVOT"] = bool(strong)
                full_tags(sym, row)
                out_rows.append(row)
                live.append(anchor)
                continue

            sustained = (
                _ok(move) and config.SUSTAINED_MIN_MOVE_PCT <= move < config.SUSTAINED_MAX_MOVE_PCT
                and close > anchor["NEW_EP_CLOSE"]
                and _ok(tv) and tv > config.SUSTAINED_MIN_TRADED_VALUE_CR
            )
            if sustained:
                anchor["SUSTAINED_COUNT"] = int(anchor["SUSTAINED_COUNT"]) + 1
                out_rows.append(base_row(sym, config.STATUS_SUSTAINED, anchor))

        if session_index.between(anchor["CLOCK_START_DATE"], as_of) >= config.EXPIRY_SESSIONS:
            out_rows.append(base_row(sym, config.STATUS_EXPIRED, anchor))
            continue
        live.append(anchor)

    # ---------------- NEW_EP scan ----------------
    anchored = {a["SYMBOL"] for a in live}
    for sym in sorted(traded_today - anchored):
        if not _meets_new_ep(feats, panel, i, sym):
            continue
        close = float(_num(panel.close, i, sym))
        prev = _num(panel.prev_close, i, sym)
        anchor = {
            "SYMBOL": sym, "NEW_EP_DATE": as_of, "NEW_EP_CLOSE": close,
            "PRE_ANCHOR_CLOSE": float(prev), "PERSISTENT_COUNT": 0, "SUSTAINED_COUNT": 0,
            "LAST_PERSISTENT_DATE": pd.NaT, "CLOCK_START_DATE": as_of,
        }
        row = base_row(sym, config.STATUS_NEW, anchor)
        full_tags(sym, row)
        r60, rng = _num(feats.ret60, i - 1, sym), _num(feats.range6m, i - 1, sym)
        row["PRIOR_60D_RET"], row["RANGE_6M"] = _r(r60), _r(rng)
        row["BASE_LABEL"] = base_label(r60, rng)
        anchor["NEP_PRIOR_60D_RET"], anchor["NEP_BASE_LABEL"] = row["PRIOR_60D_RET"], row["BASE_LABEL"]
        for k in TAG_KEYS:
            anchor[f"NEP_{k}"] = row.get(k)
        anchor["NEP_RESULT_DATE"] = row["RESULT_DATE"]
        anchor["NEP_RESULT_OFFSET"] = row["RESULT_OFFSET"]
        out_rows.append(row)
        live.append(anchor)

    anchors = pd.DataFrame(live, columns=ANCHOR_COLUMNS)
    anchors = anchors.sort_values("SYMBOL").reset_index(drop=True)
    output = pd.DataFrame(out_rows, columns=OUTPUT_COLUMNS)
    order = {config.STATUS_NEW: 0, config.STATUS_PERSISTENT: 1, config.STATUS_SUSTAINED: 2,
             config.STATUS_FAILED: 3, config.STATUS_EXPIRED: 4}
    if not output.empty:
        output["_o"] = output["LABEL"].map(order)
        output = output.sort_values(["_o", "PCT_MOVE", "SYMBOL"], ascending=[True, False, True]).drop(columns="_o").reset_index(drop=True)

    active = _active_snapshot(anchors, panel, feats, i, as_of, session_index)
    leaders = _rs_leaders(panel, feats, i, set(anchors["SYMBOL"]))
    return DayResult(anchors=anchors, output=output, active=active, rs_leaders=leaders)


def _active_snapshot(anchors, panel, feats, i, as_of, session_index) -> pd.DataFrame:
    rows = []
    for _, a in anchors.iterrows():
        sym = a["SYMBOL"]
        raw_close = _num(panel.close, i, sym)
        if not _ok(raw_close):  # not traded today: last known raw close
            col = panel.close[sym].iloc[: i + 1].dropna() if sym in panel.close.columns else pd.Series(dtype=float)
            raw_close = col.iloc[-1] if not col.empty else np.nan
        row = {
            "SYMBOL": sym, "NEW_EP_DATE": a["NEW_EP_DATE"], "NEW_EP_CLOSE": _r(a["NEW_EP_CLOSE"]),
            "CLOSE": _r(raw_close),
            "PCT_VS_NEW_EP_CLOSE": _r((raw_close / a["NEW_EP_CLOSE"] - 1) * 100) if _ok(raw_close) else None,
            "PERSISTENT_COUNT": int(a["PERSISTENT_COUNT"]), "SUSTAINED_COUNT": int(a["SUSTAINED_COUNT"]),
            "SESSIONS_SINCE_NEW_EP": session_index.between(a["NEW_EP_DATE"], as_of),
            "SESSIONS_LEFT": config.EXPIRY_SESSIONS - session_index.between(a["CLOCK_START_DATE"], as_of),
            "NEP_PRIOR_60D_RET": a.get("NEP_PRIOR_60D_RET"), "NEP_BASE_LABEL": a.get("NEP_BASE_LABEL"),
        }
        for k in TAG_KEYS:
            row[f"NEP_{k}"] = a.get(f"NEP_{k}")
        now = tag_values(feats, i, sym)
        for k in TAG_KEYS:
            row[f"NOW_{k}"] = now.get(k)
        rows.append(row)
    df = pd.DataFrame(rows, columns=ACTIVE_COLUMNS)
    return df.sort_values(["PERSISTENT_COUNT", "SESSIONS_SINCE_NEW_EP", "SYMBOL"], ascending=[False, True, True]).reset_index(drop=True)


def _liq_trend(feats, i, sym):
    j = i - config.POTENTIAL_LIQUIDITY_LOOKBACK
    if j < 0:
        return None
    now, then = _num(feats.avg_traded_value_cr, i, sym), _num(feats.avg_traded_value_cr, j, sym)
    return now / then if _ok(now) and _ok(then) and then > 0 else None


def _rs_leaders(panel, feats, i, active_symbols: set) -> pd.DataFrame:
    close = panel.close.iloc[i]
    rs30 = feats.rs[30].iloc[i]
    rs60 = feats.rs[60].iloc[i]
    avg_tv = feats.avg_traded_value_cr.iloc[i]
    mask = (
        close.notna() & (close > config.RS_LEADERS_MIN_CLOSE)
        & ((rs30 > config.RS_LEADERS_MIN_RS_PCT) | (rs60 > config.RS_LEADERS_MIN_RS_PCT))
        & (avg_tv > config.RS_LEADERS_MIN_AVG_TRADED_VALUE_CR)
    )
    syms = list(close.index[mask.fillna(False)])
    rows = []
    for sym in syms:
        row = {
            "SYMBOL": sym, "CLOSE": _r(close[sym]), "RS30": _r(rs30[sym]), "RS60": _r(rs60[sym]),
            "AVG_TRADED_VALUE_CR": _r(avg_tv[sym], 1),
            # 50-session average traded value now vs 60 sessions earlier (as in Potential Coverage)
            "LIQUIDITY_TREND": _r(_liq_trend(feats, i, sym)),
            "HAS_ACTIVE_EP": sym in active_symbols,
        }
        for n in config.DMA_WINDOWS:
            v = _num(feats.above_dma[n], i, sym)
            row[f"ABOVE_{n}DMA"] = None if not _ok(v) else bool(v)
        rows.append(row)
    df = pd.DataFrame(rows, columns=RS_LEADER_COLUMNS)
    if df.empty:
        return df
    df["_best"] = df[["RS30", "RS60"]].max(axis=1)
    return df.sort_values(["_best", "SYMBOL"], ascending=[False, True]).drop(columns="_best").reset_index(drop=True)
