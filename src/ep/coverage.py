"""
Coverage tab: Coverage Review (stocks the firm covers) + Potential Coverage
(strong stocks it does not cover). Uses the firm's PUBLISHED coverage list
and target prices (public information) and public market data. Analyst
names are never shown.

Coverage list: uploaded weekly as
data/coverage/<HOUSE>_Coverage_List_YYYY-MM-DD.csv (e.g. JEFFERIES_Coverage_List_2026-12-27.csv;
YYYY_MM_DD also accepted). The date in the file name is the list's "as of" date. For each processed
session the latest list dated on or before it is used, so history stays
point-in-time. Columns read: nse_symbol, company_name, rating, target_price,
rating_date, target_date, last_report_date (others, e.g. analyst, ignored).
Optional data/coverage/<HOUSE>_Rating_Bands.csv: rating, min_upside_pct, max_upside_pct.

Coverage Review — attention flags on each covered stock (neutral wording):
  P1  upside outside the rating's band · price through target ·
      NEW EP or EP failed today · day move of ±10% or more
  P2  Sell-rated stock is an RS Leader or fired a Persistent EP today ·
      Buy-rated stock's EP failed today or RS60 below −20% ·
      results within the next 5 sessions
  P3  no update for 90+ days while the price moved ±25% since

Potential Coverage — ALL must hold (agreed 27 Dec 2026), stock not covered:
  1. RS30 and RS60 vs Nifty 500 both above +20%
  2. liquidity improving: 50-session average traded value higher than
     60 sessions earlier
  3. 50-session average traded value ≥ ₹60 cr (and close > ₹100)
  4. an active EP with at least 2 EP events (its NEW EP and/or Persistent
     EPs) in the last 60 sessions
Ranked by RS60.
"""
from __future__ import annotations

import logging
import re
from datetime import date

import numpy as np
import pandas as pd

from src import config
from src.data.price_store import Panel
from src.ep.features import Features

logger = logging.getLogger(__name__)

REVIEW_COLUMNS = ["SYMBOL", "COMPANY", "RATING", "TARGET", "CLOSE", "UPSIDE_PCT", "BAND", "FLAGS",
                  "PRIORITY", "RESULTS_IN", "DAYS_SINCE_UPDATE", "RS30", "RS60", "ACTIVE_EP", "PERSISTENT_COUNT"]
POTENTIAL_COLUMNS = ["RANK", "SYMBOL", "CLOSE", "WHY", "RS30", "RS60", "AVG_TRADED_VALUE_CR", "LIQUIDITY_TREND",
                     "EP_EVENTS_60", "NEW_EP_DATE", "PERSISTENT_COUNT", "BASE_LABEL", "INDUSTRY",
                     "SECTOR_CLUSTER", "SINCE", "NEW"]


# --------------------------------------------------------------------------
# Coverage lists and rating bands
# --------------------------------------------------------------------------
def _date(v):
    try:
        if v is None or (not isinstance(v, str) and pd.isna(v)) or not str(v).strip():
            return None
        return pd.Timestamp(v).date()
    except (ValueError, TypeError):
        return None


LIST_NAME = re.compile(r"^(?P<house>[A-Za-z0-9&]+)_coverage_list_(?P<y>\d{4})[-_](?P<m>\d{2})[-_](?P<d>\d{2})$", re.I)


def list_files(house: str | None = None) -> list[tuple[date, "Path"]]:
    """(as-of date, path) of the house's coverage lists, oldest first."""
    house = (house or config.COVERAGE_HOUSE).upper()
    out = []
    if not config.COVERAGE_DIR.exists():
        return out
    for p in config.COVERAGE_DIR.glob("*.csv"):
        m = LIST_NAME.match(p.stem)
        if not m or m["house"].upper() != house:
            continue
        try:
            out.append((date(int(m["y"]), int(m["m"]), int(m["d"])), p))
        except ValueError:
            logger.warning("Coverage file %s has an invalid date — skipped.", p.name)
    return sorted(out)


SELL_RATINGS = {"SELL", "UNDERPERFORM", "REDUCE", "UNDERWEIGHT"}
BUY_RATINGS = {"BUY", "OUTPERFORM", "ADD", "OVERWEIGHT", "ACCUMULATE"}
RESTRICTED = "RESTRICTED"

_ALIASES = {
    "SYMBOL": ["nse_symbol", "symbol", "ticker", "nse symbol"],
    "COMPANY": ["company_name", "company", "company name", "name"],
    "RATING": ["rating", "recommendation", "reco"],
    "TARGET": ["target_price", "price target", "target", "tp", "target price"],
    "RATING_DATE": ["rating_date", "rating date"],
    "TARGET_DATE": ["target_date", "target date"],
    "LAST_REPORT_DATE": ["last_report_date", "last report date", "last update"],
}


def _price(v):
    """'INR1,340' / '₹ 1,340' / 1340 -> 1340.0"""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return np.nan
    t = re.sub(r"[^0-9.]", "", str(v))
    try:
        return float(t) if t else np.nan
    except ValueError:
        return np.nan


def load_symbol_map() -> dict[str, str]:
    """Other tickers (e.g. Bloomberg codes like HDFCB) -> NSE symbol, from data/coverage/symbol_map.csv."""
    p = config.COVERAGE_DIR / "symbol_map.csv"
    if not p.exists():
        return {}
    m = pd.read_csv(p)
    return {str(a).strip().upper(): str(n).strip().upper() for a, n in zip(m["alias"], m["nse_symbol"])
            if pd.notna(a) and pd.notna(n)}


def load_lists(house: str | None = None, known: set | None = None) -> list[tuple[date, pd.DataFrame]]:
    """Each list as (as_of, frame). Frame has SYMBOL (NSE) and SOURCE_SYMBOL (as uploaded);
    rows whose symbol is not an NSE symbol (after mapping) keep MATCHED=False."""
    smap = load_symbol_map()
    out = []
    for d, p in list_files(house):
        try:
            raw = pd.read_csv(p)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Skipping coverage file %s: %s", p.name, exc)
            continue
        cols = {c.lower().strip(): c for c in raw.columns}
        pick = {k: next((cols[a] for a in names if a in cols), None) for k, names in _ALIASES.items()}
        if not pick["SYMBOL"]:
            logger.warning("Coverage file %s has no symbol column — skipped.", p.name)
            continue

        def col(k):
            return raw[pick[k]] if pick[k] else pd.Series([None] * len(raw), index=raw.index)
        src = raw[pick["SYMBOL"]].astype(str).str.strip().str.upper()
        sym = src.map(lambda x: x if (known is not None and x in known) else smap.get(x, x))
        rating = col("RATING").map(lambda v: str(v).strip().upper() if pd.notna(v) and str(v).strip() else None)
        df = pd.DataFrame({
            "SYMBOL": sym, "SOURCE_SYMBOL": src,
            "COMPANY": col("COMPANY").map(lambda v: str(v).strip() if pd.notna(v) else None),
            "RATING": rating,
            "TARGET": col("TARGET").map(_price).astype(float),
            "RATING_DATE": col("RATING_DATE").map(_date),
            "TARGET_DATE": col("TARGET_DATE").map(_date),
            "LAST_REPORT_DATE": col("LAST_REPORT_DATE").map(_date),
        })
        df = df[df["SYMBOL"].str.len() > 0].drop_duplicates("SYMBOL", keep="last").reset_index(drop=True)
        df["MATCHED"] = df["SYMBOL"].isin(known) if known is not None else True
        if known is not None and (~df["MATCHED"]).any():
            logger.warning("%s: %d symbol(s) not matched to NSE: %s", p.name, (~df["MATCHED"]).sum(),
                           ", ".join(df.loc[~df["MATCHED"], "SOURCE_SYMBOL"]))
        out.append((d, df))
    return out


def list_for(lists, as_of: date):
    """(list_date, list) in force on as_of. Dates before the first list use the
    first list (coverage changes slowly; the list's own date is still shown).
    (None, None) only when no list has been uploaded."""
    if not lists:
        return None, None
    best = lists[0]
    for d, df in lists:
        if d <= as_of:
            best = (d, df)
    return best


def excluded_symbols(lists, as_of: date) -> set[str]:
    """Covered symbols to leave out of Potential Coverage: the list in force,
    or the earliest list for dates before it (coverage changes slowly)."""
    if not lists:
        return set()
    return set(list_for(lists, as_of)[1]["SYMBOL"])


def load_bands(house: str | None = None) -> dict[str, tuple[float | None, float | None]]:
    house = (house or config.COVERAGE_HOUSE).upper()
    path = next((p for p in (config.COVERAGE_DIR.glob("*.csv") if config.COVERAGE_DIR.exists() else [])
                 if p.stem.upper() == f"{house}_RATING_BANDS"), None)
    if path is None:
        return {}
    try:
        b = pd.read_csv(path)
    except Exception:  # noqa: BLE001
        return {}
    cols = {c.lower().strip(): c for c in b.columns}
    out = {}
    for _, r in b.iterrows():
        lo = pd.to_numeric(r.get(cols.get("min_upside_pct")), errors="coerce")
        hi = pd.to_numeric(r.get(cols.get("max_upside_pct")), errors="coerce")
        out[str(r[cols["rating"]]).strip().upper()] = (None if pd.isna(lo) else float(lo), None if pd.isna(hi) else float(hi))
    return out


# --------------------------------------------------------------------------
# EP events per anchor (for the "2 EPs in 60 sessions" rule)
# --------------------------------------------------------------------------
class EpEvents:
    def __init__(self, events_log: pd.DataFrame):
        self.by_key: dict[tuple, list] = {}
        if events_log is not None and not events_log.empty:
            ev = events_log[events_log["LABEL"].isin([config.STATUS_NEW, config.STATUS_PERSISTENT])]
            for sym, ne, d in zip(ev["SYMBOL"], pd.to_datetime(ev["NEW_EP_DATE"]), pd.to_datetime(ev["DATE"])):
                self.by_key.setdefault((sym, ne), []).append(d)

    def add(self, output: pd.DataFrame) -> None:
        if output is None or output.empty:
            return
        ev = output[output["LABEL"].isin([config.STATUS_NEW, config.STATUS_PERSISTENT])]
        for sym, ne, d in zip(ev["SYMBOL"], pd.to_datetime(ev["NEW_EP_DATE"]), pd.to_datetime(ev["DATE"])):
            self.by_key.setdefault((sym, ne), []).append(d)

    def count(self, sym: str, new_ep_date, as_of, sidx) -> int:
        dates = self.by_key.get((sym, pd.Timestamp(new_ep_date)), [])
        return sum(1 for d in set(dates) if 0 <= sidx.between(d, as_of) < config.POTENTIAL_EP_WINDOW)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _f(x, nd=2):
    try:
        return None if x is None or pd.isna(x) else round(float(x), nd)
    except (TypeError, ValueError):
        return None


def _v(df: pd.DataFrame, i: int, sym: str):
    return df.iat[i, df.columns.get_loc(sym)] if sym in df.columns and i >= 0 else np.nan


# --------------------------------------------------------------------------
# Coverage Review
# --------------------------------------------------------------------------
def review(i: int, as_of: pd.Timestamp, cov: pd.DataFrame, bands: dict, panel: Panel, feats: Features,
           output_today: pd.DataFrame, rs_leaders: set, anchors: pd.DataFrame, lookup, sidx) -> pd.DataFrame:
    labels = {}
    if output_today is not None and not output_today.empty:
        for sym, lab in zip(output_today["SYMBOL"], output_today["LABEL"]):
            labels.setdefault(sym, set()).add(lab)
    ep = {r["SYMBOL"]: r for _, r in anchors.iterrows()} if anchors is not None and not anchors.empty else {}
    rows = []
    for _, c in cov[cov["MATCHED"]].iterrows():
        sym = c["SYMBOL"]
        close = _v(panel.close, i, sym)
        if np.isnan(close):  # not traded today: use last close
            col = panel.close[sym].iloc[: i + 1].dropna() if sym in panel.close.columns else pd.Series(dtype=float)
            close = col.iloc[-1] if not col.empty else np.nan
        rating, target = c["RATING"], c["TARGET"]
        restricted = rating == RESTRICTED
        if restricted:
            target = np.nan
        flags = []  # (priority, text)

        upside = (target / close - 1) * 100 if pd.notna(target) and pd.notna(close) and close > 0 else np.nan
        band = bands.get(rating) if rating else None
        if band and not np.isnan(upside):
            lo, hi = band
            if (lo is not None and upside < lo) or (hi is not None and upside > hi):
                flags.append((1, f"Upside {upside:+.1f}% outside {rating.title()} band"))
        if rating in BUY_RATINGS and not np.isnan(upside) and upside <= 0:
            flags.append((1, "Price at or above target"))
        if rating in SELL_RATINGS and not np.isnan(upside) and upside >= 0:
            flags.append((1, "Price at or below target"))

        today = labels.get(sym, set())
        move = _v(feats.move_pct, i, sym)
        if config.STATUS_NEW in today:
            flags.append((1, "NEW EP today"))
        if config.STATUS_FAILED in today:
            flags.append((1, "EP failed today"))
        if not np.isnan(move) and abs(move) >= config.REVIEW_BIG_MOVE_PCT:
            flags.append((1, f"Move {move:+.1f}% today"))

        rs30, rs60 = _v(feats.rs[30], i, sym), _v(feats.rs[60], i, sym)
        rname = rating.title() if rating else ""
        if rating in SELL_RATINGS:
            if sym in rs_leaders:
                flags.append((2, f"{rname}-rated, RS Leader"))
            if config.STATUS_PERSISTENT in today:
                flags.append((2, f"{rname}-rated, Persistent EP today"))
        if rating in BUY_RATINGS and not np.isnan(rs60) and rs60 < config.REVIEW_RS_WEAK_PCT:
            flags.append((2, f"{rname}-rated, RS60 {rs60:+.1f}%"))

        rd, off = lookup.next_within(sym, as_of.date(), config.REVIEW_RESULTS_AHEAD_SESSIONS)
        if rd is not None:
            flags.append((2, "Results today" if off == 0 else f"Results in {off} session{'s' if off != 1 else ''}"))

        days_since = None
        lr = c["LAST_REPORT_DATE"]
        if isinstance(lr, date):
            days_since = (as_of.date() - lr).days
            if days_since >= config.REVIEW_STALE_DAYS and sym in panel.close.columns:
                hist = panel.close[sym].loc[: pd.Timestamp(lr)].dropna()
                if not hist.empty and not np.isnan(close):
                    since_move = (close / hist.iloc[-1] - 1) * 100
                    if abs(since_move) >= config.REVIEW_STALE_MOVE_PCT:
                        flags.append((3, f"No update for {days_since} days, price {since_move:+.0f}% since"))

        if restricted:
            flags = []  # no commentary on restricted stocks
        a = ep.get(sym)
        rows.append({
            "SYMBOL": sym, "COMPANY": c["COMPANY"] if pd.notna(c["COMPANY"]) else None, "RATING": rating,
            "TARGET": _f(target), "CLOSE": _f(close), "UPSIDE_PCT": _f(upside, 1),
            "BAND": None if not band else [band[0], band[1]],
            "FLAGS": [t for _, t in sorted(flags)], "PRIORITY": min(p for p, _ in flags) if flags else None,
            "RESULTS_IN": off if rd is not None else None, "DAYS_SINCE_UPDATE": days_since,
            "RS30": _f(rs30), "RS60": _f(rs60), "ACTIVE_EP": a is not None,
            "PERSISTENT_COUNT": int(a["PERSISTENT_COUNT"]) if a is not None else None,
        })
    df = pd.DataFrame(rows, columns=REVIEW_COLUMNS)
    if df.empty:
        return df
    df["_p"] = df["PRIORITY"].fillna(9)
    return df.sort_values(["_p", "SYMBOL"]).drop(columns="_p").reset_index(drop=True)


# --------------------------------------------------------------------------
# Potential Coverage
# --------------------------------------------------------------------------
def potential(i: int, as_of: pd.Timestamp, panel: Panel, feats: Features, anchors: pd.DataFrame,
              ep_events: EpEvents, excluded: set, industries: dict, prev_since: dict, sidx) -> pd.DataFrame:
    if anchors is None or anchors.empty:
        return pd.DataFrame(columns=POTENTIAL_COLUMNS)
    tv = feats.avg_traded_value_cr
    lb = config.POTENTIAL_LIQUIDITY_LOOKBACK
    rows = []
    for _, a in anchors.iterrows():
        sym = a["SYMBOL"]
        if sym in excluded:
            continue
        close = _v(panel.close, i, sym)
        rs30, rs60 = _v(feats.rs[30], i, sym), _v(feats.rs[60], i, sym)
        tv_now, tv_then = _v(tv, i, sym), _v(tv, i - lb, sym)
        n_ep = ep_events.count(sym, a["NEW_EP_DATE"], as_of, sidx)
        ok = (
            not np.isnan(close) and close > config.POTENTIAL_MIN_CLOSE
            and not np.isnan(rs30) and rs30 > config.POTENTIAL_MIN_RS_PCT
            and not np.isnan(rs60) and rs60 > config.POTENTIAL_MIN_RS_PCT
            and not np.isnan(tv_now) and tv_now >= config.POTENTIAL_MIN_AVG_TRADED_VALUE_CR
            and not np.isnan(tv_then) and tv_then > 0 and tv_now > tv_then
            and n_ep >= config.POTENTIAL_MIN_EP_EVENTS
        )
        if not ok:
            continue
        trend = tv_now / tv_then
        rows.append({
            "SYMBOL": sym, "CLOSE": _f(close),
            "WHY": [f"RS30 {rs30:+.0f}% · RS60 {rs60:+.0f}%", f"Liquidity {trend:.1f}× vs 60 sessions ago",
                    f"₹{tv_now:.0f} cr/day", f"{n_ep} EPs in 60 sessions"],
            "RS30": _f(rs30), "RS60": _f(rs60), "AVG_TRADED_VALUE_CR": _f(tv_now, 1), "LIQUIDITY_TREND": _f(trend),
            "EP_EVENTS_60": n_ep, "NEW_EP_DATE": a["NEW_EP_DATE"], "PERSISTENT_COUNT": int(a["PERSISTENT_COUNT"]),
            "BASE_LABEL": a.get("NEP_BASE_LABEL"), "INDUSTRY": industries.get(sym),
        })
    df = pd.DataFrame(rows, columns=[c for c in POTENTIAL_COLUMNS if c not in ("RANK", "SECTOR_CLUSTER", "SINCE", "NEW")])
    if df.empty:
        return pd.DataFrame(columns=POTENTIAL_COLUMNS)
    counts = df["INDUSTRY"].value_counts()
    df["SECTOR_CLUSTER"] = df["INDUSTRY"].map(lambda x: bool(x) and counts.get(x, 0) >= config.COVERAGE_CLUSTER_MIN)
    df["SINCE"] = df["SYMBOL"].map(lambda s: prev_since.get(s, as_of.strftime("%Y-%m-%d")))
    df["NEW"] = df["SINCE"].map(lambda d: sidx.between(pd.Timestamp(d), as_of) < config.COVERAGE_NEW_SESSIONS)
    df = df.sort_values(["RS60", "SYMBOL"], ascending=[False, True]).reset_index(drop=True)
    df["RANK"] = np.arange(1, len(df) + 1)
    return df[POTENTIAL_COLUMNS]
