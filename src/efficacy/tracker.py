"""
Efficacy tracker — one row per NEW_EP, rebuilt from the events log each run
(so it can never accumulate duplicates, the v1 bug).

For each classification window W (5/10/15/20 sessions after the NEW_EP):
  * GROUP: FAILED if the anchor FAILED on or before the window's last
    session; otherwise by the number of PERSISTENT_EPs inside the window:
    NEW_ONLY (0), P1, P2, P3PLUS (3 or more).
  * Returns at 5/10/20/30 sessions are measured FROM THE END OF THE WINDOW
    — the first day the group is actually known — so there is no
    look-ahead (v1 measured from inside the window).
  * Excess return = stock return − benchmark return, for each benchmark.

Uses adjusted closes (forward-filled up to 5 sessions for halted days).
Rows whose NEW_EP is older than the loaded price panel are carried over
unchanged from the previous tracker file (their windows matured long ago).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config
from src.data.price_store import Panel

BASE_COLUMNS = ["SYMBOL", "NEW_EP_DATE", "NEW_EP_CLOSE", "STATUS", "END_DATE",
                "PERSISTENT_TOTAL", "SUSTAINED_TOTAL"]


def window_columns(w: str) -> list[str]:
    cols = [f"{w}__GROUP", f"{w}__PERSISTENT_IN_WINDOW", f"{w}__BASE_DATE", f"{w}__BASE_CLOSE"]
    for h in config.EFFICACY_RETURN_HORIZONS:
        cols.append(f"{w}__RETURN_{h}")
        for b in config.BENCHMARK_INDICES:
            cols.append(f"{w}__{b}_RETURN_{h}")
            cols.append(f"{w}__EXCESS_RETURN_{b}_{h}")
    return cols


def tracker_columns() -> list[str]:
    cols = list(BASE_COLUMNS)
    for w in config.EFFICACY_CLASSIFICATION_WINDOWS:
        cols += window_columns(w)
    return cols


def load_tracker() -> pd.DataFrame:
    if not config.EFFICACY_TRACKER_PATH.exists():
        return pd.DataFrame(columns=tracker_columns())
    df = pd.read_parquet(config.EFFICACY_TRACKER_PATH)
    if "STATUS" not in df.columns:          # a v1 file — discard
        return pd.DataFrame(columns=tracker_columns())
    for c in tracker_columns():
        if c not in df.columns:
            df[c] = None
    return df[tracker_columns()]


def build_tracker(events: pd.DataFrame, panel: Panel, bench: pd.DataFrame) -> pd.DataFrame:
    events = events.copy()
    events["DATE"] = pd.to_datetime(events["DATE"])
    events["NEW_EP_DATE"] = pd.to_datetime(events["NEW_EP_DATE"])
    news = events[events["LABEL"] == config.STATUS_NEW].drop_duplicates(["SYMBOL", "DATE"])
    if news.empty:
        return pd.DataFrame(columns=tracker_columns())

    by_key = {k: g for k, g in events[events["LABEL"] != config.STATUS_NEW].groupby(["SYMBOL", "NEW_EP_DATE"])}
    close_ff = panel.adj_close.ffill(limit=5)
    sessions = panel.sessions
    first_session = sessions[0]
    n_sessions = len(sessions)

    rows = []
    for _, ne in news.iterrows():
        sym, d0 = ne["SYMBOL"], pd.Timestamp(ne["DATE"])
        if d0 < first_session or d0 not in panel.pos:
            continue
        g = by_key.get((sym, d0))
        persist_dates = sorted(g.loc[g["LABEL"] == config.STATUS_PERSISTENT, "DATE"]) if g is not None else []
        sustained_n = int((g["LABEL"] == config.STATUS_SUSTAINED).sum()) if g is not None else 0
        failed = g.loc[g["LABEL"] == config.STATUS_FAILED, "DATE"] if g is not None else pd.Series(dtype="datetime64[ns]")
        expired = g.loc[g["LABEL"] == config.STATUS_EXPIRED, "DATE"] if g is not None else pd.Series(dtype="datetime64[ns]")
        failed_date = failed.min() if not failed.empty else pd.NaT
        if pd.notna(failed_date):
            status, end_date = config.STATUS_FAILED, failed_date
        elif not expired.empty:
            status, end_date = config.STATUS_EXPIRED, expired.min()
        else:
            status, end_date = "ACTIVE", pd.NaT

        row = {"SYMBOL": sym, "NEW_EP_DATE": d0, "NEW_EP_CLOSE": ne["CLOSE"], "STATUS": status,
               "END_DATE": end_date, "PERSISTENT_TOTAL": len(persist_dates), "SUSTAINED_TOTAL": sustained_n}

        i0 = panel.pos[d0]
        col = close_ff[sym] if sym in close_ff.columns else None
        for w, wn in config.EFFICACY_CLASSIFICATION_WINDOWS.items():
            iw = i0 + wn
            if iw >= n_sessions or col is None:
                continue
            end_w = sessions[iw]
            if pd.notna(failed_date) and failed_date <= end_w:
                group = config.GROUP_FAILED
            else:
                p = sum(1 for d in persist_dates if d <= end_w)
                group = (config.GROUP_NEW_ONLY, config.GROUP_P1, config.GROUP_P2)[p] if p < 3 else config.GROUP_P3PLUS
            row[f"{w}__GROUP"] = group
            row[f"{w}__PERSISTENT_IN_WINDOW"] = sum(1 for d in persist_dates if d <= end_w)
            row[f"{w}__BASE_DATE"] = end_w
            base = col.iat[iw]
            row[f"{w}__BASE_CLOSE"] = None if np.isnan(base) else round(float(base), 2)
            for h in config.EFFICACY_RETURN_HORIZONS:
                it = iw + h
                if it >= n_sessions or np.isnan(base):
                    continue
                target = col.iat[it]
                if np.isnan(target):
                    continue
                stock_ret = (target / base - 1) * 100
                row[f"{w}__RETURN_{h}"] = round(stock_ret, 2)
                # Excess only where both index closes exist (index history
                # starts 20 Aug 2026 until it is backfilled).
                for b in config.BENCHMARK_INDICES:
                    b0, b1 = bench[b].iat[iw], bench[b].iat[it]
                    if np.isnan(b0) or np.isnan(b1):
                        continue
                    br = (b1 / b0 - 1) * 100
                    row[f"{w}__{b}_RETURN_{h}"] = round(br, 2)
                    row[f"{w}__EXCESS_RETURN_{b}_{h}"] = round(stock_ret - br, 2)
        rows.append(row)

    fresh = pd.DataFrame(rows, columns=tracker_columns())
    previous = load_tracker()
    if not previous.empty:
        previous = previous[pd.to_datetime(previous["NEW_EP_DATE"]) < first_session]
        fresh = pd.concat([previous, fresh], ignore_index=True)
    return fresh.sort_values(["NEW_EP_DATE", "SYMBOL"]).reset_index(drop=True)


def save_tracker(df: pd.DataFrame) -> None:
    config.EFFICACY_DIR.mkdir(parents=True, exist_ok=True)
    df[tracker_columns()].to_parquet(config.EFFICACY_TRACKER_PATH, index=False)


def windows_resolved_on(tracker: pd.DataFrame, as_of) -> pd.DataFrame:
    """Windows whose last session is `as_of` (used by the research trigger)."""
    rows = []
    for w in config.EFFICACY_CLASSIFICATION_WINDOWS:
        base_col = f"{w}__BASE_DATE"
        if base_col not in tracker.columns:
            continue
        hit = tracker[pd.to_datetime(tracker[base_col]) == pd.Timestamp(as_of)]
        for _, r in hit.iterrows():
            rows.append({"SYMBOL": r["SYMBOL"], "WINDOW_KEY": w, "GROUP": r[f"{w}__GROUP"],
                         "NEW_EP_DATE": r["NEW_EP_DATE"], "NEW_EP_CLOSE": r["NEW_EP_CLOSE"]})
    return pd.DataFrame(rows, columns=["SYMBOL", "WINDOW_KEY", "GROUP", "NEW_EP_DATE", "NEW_EP_CLOSE"])
