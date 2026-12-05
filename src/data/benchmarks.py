"""
Benchmark index closes (Nifty 500, NIFTY MIDSML 400) from NSE's daily
market activity report (MA<ddmmyy>.csv), stored in
data/benchmarks/benchmark_history.parquet.

Used for RS30/RS60 (vs Nifty 500) and for excess returns in the Track
Record. The parser is unchanged from v1 (it was confirmed against real
reports); what's new is a 404 is reported back to the caller instead of
being assumed to be a holiday, and a date-range backfill.
"""
from __future__ import annotations

import logging
import time
from datetime import date

import pandas as pd
import requests

from src import config

logger = logging.getLogger(__name__)


class BenchmarkDownloadError(RuntimeError):
    pass


def _nse_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(config.NSE_BASE_HEADERS)
    session.get(config.NSE_LANDING_URL, timeout=15)
    return session


def parse_index_closes(report_text: str, index_names: list[str]) -> dict[str, float]:
    lines = report_text.splitlines()
    header_idx = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(",INDEX,") and "CLOSE" in stripped:
            header_idx = i
            break
    if header_idx is None:
        return {}
    header_fields = [f.strip() for f in lines[header_idx].split(",")]
    try:
        name_col = header_fields.index("INDEX")
        close_col = header_fields.index("CLOSE")
    except ValueError:
        return {}
    wanted = {name.strip().lower(): name for name in index_names}
    found: dict[str, float] = {}
    for line in lines[header_idx + 1:]:
        if not line.strip():
            break
        fields = line.split(",")
        if len(fields) <= max(name_col, close_col):
            continue
        key = fields[name_col].strip().lower()
        if key in wanted:
            try:
                found[wanted[key]] = float(fields[close_col].strip())
            except ValueError:
                continue
    return found


def download_closes(trade_date: date, max_retries: int = 4, backoff_seconds: float = 5.0) -> dict[str, float] | None:
    """{short_key: close} for config.BENCHMARK_INDICES, or None on 404."""
    url = config.NSE_MARKET_REPORT_URL_TEMPLATE.format(ddmmyy=trade_date.strftime("%d%m%y"))
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = _nse_session().get(url, timeout=20)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            found = parse_index_closes(resp.text, list(config.BENCHMARK_INDICES.values()))
            return {k: found.get(name) for k, name in config.BENCHMARK_INDICES.items()}
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            logger.warning("Benchmark download attempt %d/%d for %s failed: %s", attempt, max_retries, trade_date, exc)
            if attempt < max_retries:
                time.sleep(backoff_seconds * attempt)
    raise BenchmarkDownloadError(f"Benchmark download failed for {trade_date}: {last_error}")


def load_history() -> pd.DataFrame:
    cols = ["DATE"] + list(config.BENCHMARK_INDICES.keys())
    if not config.BENCHMARK_HISTORY_PATH.exists():
        return pd.DataFrame(columns=cols)
    df = pd.read_parquet(config.BENCHMARK_HISTORY_PATH)
    for c in cols:
        if c not in df.columns:
            df[c] = None
    df["DATE"] = pd.to_datetime(df["DATE"])
    return df[cols]


def has_date(trade_date: date) -> bool:
    h = load_history()
    row = h[h["DATE"] == pd.Timestamp(trade_date)]
    return not row.empty and row[list(config.BENCHMARK_INDICES.keys())].notna().all(axis=1).any()


def append_closes(trade_date: date, closes: dict[str, float]) -> None:
    history = load_history()
    row = {"DATE": pd.Timestamp(trade_date), **closes}
    combined = pd.concat([history, pd.DataFrame([row])], ignore_index=True) if not history.empty else pd.DataFrame([row])
    combined = combined.drop_duplicates(subset=["DATE"], keep="last").sort_values("DATE")
    config.BENCHMARK_DIR.mkdir(parents=True, exist_ok=True)
    combined.to_parquet(config.BENCHMARK_HISTORY_PATH, index=False)


def ensure_date(trade_date: date) -> bool:
    """Download and store closes for trade_date if missing. Never raises."""
    if has_date(trade_date):
        return True
    try:
        closes = download_closes(trade_date)
    except BenchmarkDownloadError as exc:
        logger.error("%s", exc)
        return False
    if closes is None:
        logger.warning("No market activity report for %s (404).", trade_date)
        return False
    append_closes(trade_date, closes)
    return True
