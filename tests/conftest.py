"""Shared fixtures: an isolated data directory and a synthetic raw-bhavcopy
writer, so tests exercise the real panel → features → engine path offline."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from src import config


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    mapping = {
        "DATA_DIR": tmp_path, "RAW_BHAVCOPY_DIR": tmp_path / "raw", "PRICE_DIR": tmp_path / "prices",
        "PRICE_PANEL_CACHE_PATH": tmp_path / "prices" / "cache.parquet",
        "EP_STATE_DIR": tmp_path / "state", "EP_STATE_LATEST": tmp_path / "state" / "latest.parquet",
        "EP_STATE_HISTORY_DIR": tmp_path / "state" / "history", "EP_OUTPUT_DIR": tmp_path / "out",
        "RESULTS_DIR": tmp_path / "results", "RESULTS_CALENDAR_PATH": tmp_path / "results" / "cal.parquet",
        "NSE_HOLIDAYS_PATH": tmp_path / "holidays.csv", "RESEARCH_QUEUE_DIR": tmp_path / "rq",
        "SITE_DATA_DIR": tmp_path / "site", "SITE_ACTIVE_DIR": tmp_path / "site" / "active",
        "SITE_RS_DIR": tmp_path / "site" / "rs", "SITE_COVERAGE_DIR": tmp_path / "site" / "coverage",
        "COVERAGE_DIR": tmp_path / "coverage", "RATING_BANDS_PATH": tmp_path / "coverage" / "rating_bands.csv", "BENCHMARK_DIR": tmp_path / "bench",
        "BENCHMARK_HISTORY_PATH": tmp_path / "bench" / "b.parquet", "EFFICACY_DIR": tmp_path / "eff",
        "EFFICACY_EVENTS_LOG_PATH": tmp_path / "eff" / "events.parquet",
        "EFFICACY_TRACKER_PATH": tmp_path / "eff" / "tracker.parquet",
        "INDEX_MEMBERS_DIR": tmp_path / "members",
    }
    for k, v in mapping.items():
        monkeypatch.setattr(config, k, v)
        if not v.suffix:
            v.mkdir(parents=True, exist_ok=True)
    (tmp_path / "holidays.csv").write_text("date,holiday\n")
    from src.data import calendar
    calendar.holidays.cache_clear()
    from src.efficacy import audit
    monkeypatch.setattr(audit, "AUDIT_OUTPUT_PATH", tmp_path / "site" / "efficacy_audit.json")
    yield tmp_path
    calendar.holidays.cache_clear()


def weekdays(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


class Market:
    """Builds synthetic daily bars per symbol and writes UDiFF-style raw CSVs."""

    def __init__(self, days: list[date]):
        self.days = days
        self.bars: dict[str, dict[date, dict]] = {}

    def series(self, sym: str, closes: list[float], volumes: list[float] | None = None,
               strength: float = 1.0, start: int = 0):
        volumes = volumes or [1_000_000] * len(closes)
        prev = None
        for k, (c, v) in enumerate(zip(closes, volumes)):
            d = self.days[start + k]
            rng = c * 0.05
            lo = c - strength * rng
            hi = lo + rng
            self.bars.setdefault(sym, {})[d] = {
                "OpnPric": prev or c, "HghPric": max(hi, c), "LwPric": min(lo, c), "ClsPric": c,
                "PrvsClsgPric": prev or c, "TtlTradgVol": v, "TtlTrfVal": c * v,
            }
            prev = c

    def write(self, raw_dir, bench_path=None):
        for d in self.days:
            rows = []
            for sym, by_day in self.bars.items():
                if d in by_day:
                    rows.append({"TckrSymb": sym, "SctySrs": "EQ", "ISIN": f"IN{sym}", **by_day[d]})
            if rows:
                pd.DataFrame(rows).to_csv(raw_dir / f"{d.isoformat()}.csv", index=False)
        if bench_path is not None:
            b = pd.DataFrame({"DATE": pd.to_datetime(self.days),
                              "NIFTY500": [20000.0] * len(self.days),
                              "MIDSMALL400": [18000.0] * len(self.days)})
            b.to_parquet(bench_path, index=False)
