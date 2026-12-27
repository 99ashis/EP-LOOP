"""
Daily entry point (GitHub Actions runs this every weekday evening).

Catch-up by design: it processes EVERY trading session after the last one
processed, up to the target date — so a day that failed or wasn't
published in time is picked up automatically by the next run, instead of
being lost (the v1 bug behind the missing 23 Nov, 30 Nov and 1 Dec 2026).

Steps
  1. Work out pending sessions: expected trading days (NSE holiday list)
     after the last processed date, up to the target date.
  2. Download each missing raw bhavcopy and the benchmark closes.
     A 404 on the target date means "not published yet": stop there and let
     the later scheduled run (or tomorrow's) pick it up.
  3. Refresh the results calendar from NSE.
  4. Run the v2 engine over the pending sessions (src/pipeline.py).

Usage:
    python -m src.run_daily                    # up to today
    python -m src.run_daily --date 2026-12-04  # up to a given date
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime, timedelta, timezone

from src.data import benchmarks, calendar, index_members
from src.data.bhavcopy_downloader import BhavcopyDownloadError, download_raw_bhavcopy
from src.enrichment import results_calendar
from src.ep import state_store
from src.pipeline import process_dates

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


def run(target: date) -> int:
    last = state_store.last_processed_date()
    if last is None:
        logger.error("No processed history found. Run `python -m scripts.rebuild_history` first.")
        return 2
    if target.year not in calendar.holiday_years():
        logger.warning("data/nse_holidays.csv has no holidays for %s — add NSE's list for that year.", target.year)

    pending = calendar.expected_sessions(last + timedelta(days=1), target)
    ready: list[date] = []
    for d in pending:
        try:
            path = download_raw_bhavcopy(d)
        except BhavcopyDownloadError as exc:
            logger.error("%s — stopping here; the next run will retry from this date.", exc)
            break
        if path is None:
            if d == target:
                logger.warning("Bhavcopy for %s is not published yet — the next scheduled run will pick it up.", d)
                break
            logger.warning("NSE has no bhavcopy for %s and it is not in the holiday list — treated as a holiday. "
                           "If it was a holiday, add it to data/nse_holidays.csv.", d)
            continue
        benchmarks.ensure_date(d)
        ready.append(d)

    # Sessions already archived but not yet processed (e.g. downloaded by a backfill).
    for d in calendar.archived_sessions():
        if last < d <= target and d not in ready:
            benchmarks.ensure_date(d)
            ready.append(d)
    ready = sorted(set(ready))

    results_calendar.fetch_and_store(target)
    index_members.fetch_and_store(target)

    if not ready:
        logger.info("Nothing new to process (last processed: %s).", last)
        return 0
    summary = process_dates(ready)
    logger.info("Processed %d session(s): %s → %s.", summary["processed"], ready[0], ready[-1])
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", help="YYYY-MM-DD (default: today in IST)", default=None)
    args = parser.parse_args()
    target = date.fromisoformat(args.date) if args.date else datetime.now(IST).date()
    sys.exit(run(target))
