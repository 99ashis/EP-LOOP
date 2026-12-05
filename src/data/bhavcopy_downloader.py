"""
Downloads and parses NSE's daily CM-UDiFF bhavcopy.

The raw CSV is saved untouched to data/raw_bhavcopy/<date>.csv — that folder
is the permanent price archive. Everything else (the price panel, features,
EP labels) is rebuilt from it.

A 404 is NOT assumed to be a holiday any more: the caller checks the NSE
holiday calendar (src/data/calendar.py). A 404 on an expected trading day
means "not published yet" and is reported as such, so the day is retried
instead of being skipped silently (the v1 cause of the missing 23 Nov,
30 Nov and 1 Dec 2026).
"""
from __future__ import annotations

import io
import logging
import time
import zipfile
from datetime import date
from pathlib import Path
from typing import Optional

import pandas as pd
import requests

from src import config

logger = logging.getLogger(__name__)

# Columns of interest in the UDiFF bhavcopy. NSE has renamed columns before;
# if parsing starts failing, check the raw CSV header first.
COLUMN_MAP = {
    "TckrSymb": "SYMBOL",
    "SctySrs": "SERIES",
    "ISIN": "ISIN",
    "OpnPric": "OPEN",
    "HghPric": "HIGH",
    "LwPric": "LOW",
    "ClsPric": "CLOSE",
    "PrvsClsgPric": "PREV_CLOSE",
    "TtlTradgVol": "VOLUME",
    "TtlTrfVal": "TURNOVER",   # traded value in rupees
}
PRICE_COLUMNS = ["SYMBOL", "ISIN", "DATE", "OPEN", "HIGH", "LOW", "CLOSE", "PREV_CLOSE", "VOLUME", "TURNOVER"]


class BhavcopyDownloadError(RuntimeError):
    pass


def _new_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(config.NSE_BASE_HEADERS)
    # Warm-up hit: NSE issues cookies here that the archive host will accept.
    session.get(config.NSE_LANDING_URL, timeout=30)
    return session


def _build_url(trade_date: date) -> str:
    return config.NSE_BHAVCOPY_URL_TEMPLATE.format(yyyymmdd=trade_date.strftime("%Y%m%d"))


def raw_path(trade_date: date) -> Path:
    return config.RAW_BHAVCOPY_DIR / f"{trade_date.isoformat()}.csv"


def download_raw_bhavcopy(
    trade_date: date,
    max_retries: int = 4,
    backoff_seconds: float = 5.0,
) -> Optional[Path]:
    """Downloads the raw CSV into the archive. Returns its path, or None if
    NSE answered 404 (no file for that date — holiday OR not published yet;
    the caller decides which). Raises BhavcopyDownloadError on repeated
    non-404 failures."""
    path = raw_path(trade_date)
    if path.exists():
        return path

    url = _build_url(trade_date)
    last_error: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            session = _new_session()
            resp = session.get(url, timeout=30)
            if resp.status_code == 404:
                logger.info("NSE has no bhavcopy for %s (404).", trade_date)
                return None
            resp.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
                if not csv_names:
                    raise BhavcopyDownloadError(f"No CSV found inside zip for {trade_date}")
                raw_bytes = zf.read(csv_names[0])
            config.RAW_BHAVCOPY_DIR.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw_bytes)
            return path
        except Exception as exc:  # noqa: BLE001 — retry on anything transient
            last_error = exc
            logger.warning("Bhavcopy download attempt %d/%d for %s failed: %s",
                           attempt, max_retries, trade_date, exc)
            if attempt < max_retries:
                time.sleep(backoff_seconds * attempt)

    raise BhavcopyDownloadError(
        f"Failed to download bhavcopy for {trade_date} after {max_retries} attempts: {last_error}"
    )


def parse_raw_bhavcopy(path: Path, trade_date: date) -> pd.DataFrame:
    """Raw archive CSV -> tidy EQ-series rows (no price or turnover filter)."""
    df = pd.read_csv(path)
    rename = {src: dst for src, dst in COLUMN_MAP.items() if src in df.columns}
    df = df.rename(columns=rename)
    missing = [c for c in ["SYMBOL", "SERIES", "CLOSE", "VOLUME"] if c not in df.columns]
    if missing:
        raise BhavcopyDownloadError(
            f"Bhavcopy for {trade_date} is missing expected columns {missing}. "
            f"NSE likely changed the file schema — inspect {path}"
        )
    if config.SERIES_FILTER:
        df = df[df["SERIES"].isin(config.SERIES_FILTER)]
    df = df.copy()
    df["DATE"] = pd.Timestamp(trade_date)
    for col in ["OPEN", "HIGH", "LOW", "CLOSE", "PREV_CLOSE", "VOLUME", "TURNOVER"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        else:
            df[col] = float("nan")
    if "ISIN" not in df.columns:
        df["ISIN"] = None
    df = df.dropna(subset=["CLOSE", "VOLUME"])
    df = df[df["CLOSE"] > 0]
    return df[PRICE_COLUMNS].reset_index(drop=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    import sys
    d = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else date.today()
    p = download_raw_bhavcopy(d)
    print(f"No data for {d}" if p is None else parse_raw_bhavcopy(p, d).head())
