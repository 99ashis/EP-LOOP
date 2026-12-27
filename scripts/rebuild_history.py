"""
Rebuild every derived output from the raw bhavcopy archive with the v2
engine: anchor state, daily labels and reports, site JSON (Calendar, Active
EPs, RS Leaders), events log, Track Record and Audit.

Run this once after switching to v2, and again any time the rules change.

Usage:
    python -m scripts.rebuild_history                    # offline: archive as-is
    python -m scripts.rebuild_history --download-missing # first fetch missing
        bhavcopy files and benchmark closes from NSE (needs network — run it
        from GitHub Actions: "Rebuild history (v2)" workflow)

Optional: --start YYYY-MM-DD to fetch missing files from that date
(default: the first date in the archive).
"""
from __future__ import annotations

import argparse
import logging
import shutil
import time
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from src import config
from src.data import benchmarks, calendar, index_members
from src.data.bhavcopy_downloader import BhavcopyDownloadError, download_raw_bhavcopy, raw_path
from src.enrichment import results_calendar
from src.pipeline import process_dates
from src.data.price_store import build_panel

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


def seed_results_from_v1_snapshots() -> int:
    """v1 daily snapshots carried PRE_RESULTS tags (scheduled results dates
    from NSE's event calendar). Harvest them into the v2 results store once,
    before the v1 files are replaced."""
    rows = []
    known = calendar.archived_sessions()
    for p in sorted(config.EP_OUTPUT_DIR.glob("ep_snapshot_*.csv")):
        try:
            df = pd.read_csv(p)
        except Exception:  # noqa: BLE001
            continue
        if "CATALYST_CONTEXT" not in df.columns or "RESULT_DATE" not in df.columns:
            continue
        hit = df[df["CATALYST_CONTEXT"].isin(["PRE_RESULTS", "POST_RESULTS"]) & df["RESULT_DATE"].notna()]
        for _, r in hit.iterrows():
            ts = results_calendar.parse_nse_datetime(r["RESULT_DATE"])
            if ts is None:
                continue
            rows.append({"SYMBOL": r["SYMBOL"],
                         "RESULT_DATE": pd.Timestamp(results_calendar.effective_session(ts, False, known)),
                         "RAW_TIMESTAMP": str(r["RESULT_DATE"]), "SOURCE": "v1_snapshot",
                         "FETCHED_ON": pd.Timestamp(p.stem.replace("ep_snapshot_", ""))})
    n = results_calendar.merge_into_store(rows)
    logger.info("Seeded %d results dates from v1 snapshots.", n)
    return n


def download_missing(start: date, end: date) -> None:
    for d in calendar.expected_sessions(start, end):
        if not raw_path(d).exists():
            try:
                p = download_raw_bhavcopy(d)
                logger.info("Bhavcopy %s: %s", d, "downloaded" if p else "404 (no file)")
            except BhavcopyDownloadError as exc:
                logger.error("%s", exc)
            time.sleep(1.0)
    for d in calendar.archived_sessions():
        if d >= start and not benchmarks.has_date(d):
            ok = benchmarks.ensure_date(d)
            logger.info("Benchmarks %s: %s", d, "ok" if ok else "missing")
            time.sleep(1.0)


def clear_derived_outputs() -> None:
    for folder in [config.EP_STATE_HISTORY_DIR, config.EP_OUTPUT_DIR, config.RESEARCH_QUEUE_DIR,
                   config.SITE_ACTIVE_DIR, config.SITE_RS_DIR, config.SITE_COVERAGE_DIR]:
        folder.mkdir(parents=True, exist_ok=True)
        for f in folder.iterdir():
            if f.name.startswith(".telegram_sent_"):   # keep: they stop alerts being sent twice
                continue
            shutil.rmtree(f) if f.is_dir() else f.unlink()
    for p in config.SITE_DATA_DIR.glob("*.json"):
        p.unlink()
    for p in [config.EP_STATE_LATEST, config.EFFICACY_EVENTS_LOG_PATH, config.EFFICACY_TRACKER_PATH]:
        if p.exists():
            p.unlink()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--download-missing", action="store_true")
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    args = parser.parse_args()

    if not config.RESULTS_CALENDAR_PATH.exists():
        seed_results_from_v1_snapshots()

    end = date.fromisoformat(args.end) if args.end else datetime.now(IST).date()
    if args.download_missing:
        archive = calendar.archived_sessions()
        start = date.fromisoformat(args.start) if args.start else (archive[0] if archive else end)
        download_missing(start, end)
        results_calendar.fetch_and_store(end)
        index_members.fetch_and_store(end)

    sessions = [d for d in calendar.archived_sessions() if d <= end]
    clear_derived_outputs()
    panel = build_panel(end_date=sessions[-1], sessions=None)
    summary = process_dates(sessions, panel=panel)
    logger.info("Rebuild complete: %d sessions processed (%s → %s).",
                summary["processed"], sessions[0], sessions[-1])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    main()
