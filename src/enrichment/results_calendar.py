"""
Results calendar: which trading session each company's quarterly results
fall on, stored permanently so any date can be re-tagged later.

Sources (fetched once per daily run, merged into data/results/results_calendar.parquet):
  * NSE event calendar — scheduled board meetings whose purpose mentions
    financial results (forward-looking).
  * NSE corporates-financial-results — results actually filed, queried for
    the last config.RESULTS_FILED_LOOKBACK_DAYS days (backward-looking).

Effective session: results filed after 15:30 count from the NEXT trading
session (the first session the market can react). Board-meeting dates have
no time, so the meeting date itself is used.

Tagging: an EP is tagged with the nearest results session within
+/- config.RESULTS_TAG_WINDOW_SESSIONS trading sessions. RESULT_OFFSET is
the signed session distance from the EP to the results session
(negative = results still to come, 0 = same session, positive = after).

v1 bug fixed here: v1's POST_RESULTS never fired because filing timestamps
such as "14-Nov-2026 19:45" didn't parse, and any error was swallowed. The
parser now accepts every format NSE uses, and fetch counts are logged.
"""
from __future__ import annotations

import bisect
import logging
from datetime import date, datetime, timedelta

import pandas as pd
import requests

from src import config
from src.data import calendar

logger = logging.getLogger(__name__)

STORE_COLUMNS = ["SYMBOL", "RESULT_DATE", "RAW_TIMESTAMP", "SOURCE", "FETCHED_ON"]

_DATE_FORMATS = [
    "%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y",
    "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y",
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d",
    "%d %b %Y %H:%M:%S", "%d %b %Y",
    "%d-%b-%y",
]


def parse_nse_datetime(value) -> datetime | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def effective_session(ts: datetime, has_time: bool, known_sessions: list[date]) -> date:
    d = ts.date()
    hh, mm = config.RESULTS_CUTOFF_HHMM
    after_cutoff = has_time and (ts.hour, ts.minute) > (hh, mm)
    if after_cutoff or not calendar.is_expected_trading_day(d):
        return calendar.next_session(d, known_sessions)
    return d


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------
def load_store() -> pd.DataFrame:
    if not config.RESULTS_CALENDAR_PATH.exists():
        return pd.DataFrame(columns=STORE_COLUMNS)
    return pd.read_parquet(config.RESULTS_CALENDAR_PATH)


def merge_into_store(rows: list[dict]) -> int:
    if not rows:
        return 0
    store = load_store()
    new = pd.DataFrame(rows, columns=STORE_COLUMNS)
    combined = pd.concat([store, new], ignore_index=True) if not store.empty else new
    combined["RESULT_DATE"] = pd.to_datetime(combined["RESULT_DATE"])
    # Filed results override a scheduled board meeting for the same symbol
    # within a few days; keep one row per (symbol, result session).
    combined = combined.sort_values(["SYMBOL", "RESULT_DATE", "SOURCE"])
    combined = combined.drop_duplicates(subset=["SYMBOL", "RESULT_DATE"], keep="first")
    config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    combined.to_parquet(config.RESULTS_CALENDAR_PATH, index=False)
    return len(new)


# ---------------------------------------------------------------------------
# Fetching (network; never raises)
# ---------------------------------------------------------------------------
def _nse_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(config.NSE_BASE_HEADERS)
    session.get(config.NSE_LANDING_URL, timeout=15)
    return session


def _rows_from(payload) -> list:
    if isinstance(payload, dict):
        for key in ("data", "rows", "results"):
            if isinstance(payload.get(key), list):
                return payload[key]
        return []
    return payload if isinstance(payload, list) else []


def fetch_and_store(as_of: date) -> dict:
    """Fetch both NSE feeds and merge them into the store. Returns counts
    for logging. Network failures are logged loudly but never raise."""
    known = calendar.archived_sessions()
    fetched_on = pd.Timestamp(as_of)
    out_rows: list[dict] = []
    stats = {"event_rows": 0, "event_kept": 0, "filed_rows": 0, "filed_kept": 0, "errors": []}

    try:
        session = _nse_session()
    except Exception as exc:  # noqa: BLE001
        logger.error("NSE session warm-up failed — results calendar not updated today: %s", exc)
        stats["errors"].append(f"session: {exc}")
        return stats

    # --- scheduled board meetings ---
    try:
        frm = (as_of - timedelta(days=7)).strftime("%d-%m-%Y")
        to = (as_of + timedelta(days=60)).strftime("%d-%m-%Y")
        resp = session.get(config.NSE_EVENT_CALENDAR_URL,
                           params={"index": "equities", "from_date": frm, "to_date": to}, timeout=20)
        resp.raise_for_status()
        rows = _rows_from(resp.json())
        stats["event_rows"] = len(rows)
        for row in rows:
            purpose = f"{row.get('purpose', '')} {row.get('bm_desc', '')}".lower()
            if "result" not in purpose:
                continue
            ts = parse_nse_datetime(row.get("date") or row.get("bm_date"))
            sym = row.get("symbol")
            if ts is None or not sym:
                continue
            out_rows.append({
                "SYMBOL": sym, "RESULT_DATE": pd.Timestamp(effective_session(ts, False, known)),
                "RAW_TIMESTAMP": str(row.get("date") or row.get("bm_date")),
                "SOURCE": "board_meeting", "FETCHED_ON": fetched_on,
            })
            stats["event_kept"] += 1
    except Exception as exc:  # noqa: BLE001
        logger.error("NSE event calendar fetch failed: %s", exc)
        stats["errors"].append(f"event_calendar: {exc}")

    # --- results actually filed ---
    try:
        frm = (as_of - timedelta(days=config.RESULTS_FILED_LOOKBACK_DAYS)).strftime("%d-%m-%Y")
        to = as_of.strftime("%d-%m-%Y")
        resp = session.get(config.NSE_FINANCIAL_RESULTS_URL,
                           params={"index": "equities", "period": "Quarterly",
                                   "from_date": frm, "to_date": to}, timeout=20)
        resp.raise_for_status()
        rows = _rows_from(resp.json())
        stats["filed_rows"] = len(rows)
        for row in rows:
            raw = (row.get("filingDate") or row.get("broadCastDate") or row.get("broadcastDate")
                   or row.get("exchdisstime") or row.get("an_dt") or row.get("date"))
            ts = parse_nse_datetime(raw)
            sym = row.get("symbol")
            if ts is None or not sym:
                continue
            has_time = ":" in str(raw)
            out_rows.append({
                "SYMBOL": sym, "RESULT_DATE": pd.Timestamp(effective_session(ts, has_time, known)),
                "RAW_TIMESTAMP": str(raw), "SOURCE": "filed", "FETCHED_ON": fetched_on,
            })
            stats["filed_kept"] += 1
    except Exception as exc:  # noqa: BLE001
        logger.error("NSE filed-results fetch failed: %s", exc)
        stats["errors"].append(f"filed_results: {exc}")

    merge_into_store(out_rows)
    logger.info("Results calendar: board meetings %d/%d kept, filed results %d/%d kept.",
                stats["event_kept"], stats["event_rows"], stats["filed_kept"], stats["filed_rows"])
    if stats["filed_rows"] and not stats["filed_kept"]:
        logger.error("Filed-results feed returned rows but none parsed — check field names/date format.")
    return stats


# ---------------------------------------------------------------------------
# Tagging
# ---------------------------------------------------------------------------
class ResultsLookup:
    """Fast nearest-results lookup, built once per run from the store."""

    def __init__(self, store: pd.DataFrame | None = None):
        store = load_store() if store is None else store
        self.by_symbol: dict[str, list[date]] = {}
        if not store.empty:
            for sym, grp in store.groupby("SYMBOL"):
                self.by_symbol[sym] = sorted(set(pd.to_datetime(grp["RESULT_DATE"]).dt.date))
        self.known = calendar.archived_sessions()

    def tag(self, symbol: str, ref: date) -> tuple[date | None, int | None]:
        dates = self.by_symbol.get(symbol)
        if not dates:
            return None, None
        w = config.RESULTS_TAG_WINDOW_SESSIONS
        lo = bisect.bisect_left(dates, ref - timedelta(days=w * 2 + 6))
        hi = bisect.bisect_right(dates, ref + timedelta(days=w * 2 + 6))
        best = None
        for d in dates[lo:hi]:
            off = calendar.session_offset(ref, d, self.known)
            if abs(off) <= w and (best is None or abs(off) < abs(best[1])):
                best = (d, off)
        if best is None:
            return None, None
        # Offset is reported from the EP's point of view: negative = results still to come.
        return best[0], -best[1]

    def next_within(self, symbol: str, ref: date, sessions: int) -> tuple[date | None, int | None]:
        """First results session on or after `ref`, if within `sessions` trading sessions."""
        dates = self.by_symbol.get(symbol)
        if not dates:
            return None, None
        i = bisect.bisect_left(dates, ref)
        if i >= len(dates):
            return None, None
        off = calendar.session_offset(ref, dates[i], self.known)
        return (dates[i], off) if off <= sessions else (None, None)
