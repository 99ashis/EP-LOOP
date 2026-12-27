"""Coverage tab: Potential Coverage needs all four rules; covered stocks get
neutral review flags from the list in force on each date."""
import json
from datetime import date

import numpy as np
import pandas as pd

from src import config
from src.data import calendar
from src.data.price_store import build_panel
from src.pipeline import process_dates
from tests.conftest import Market, weekdays

EP_VOL, BASE_VOL = 20_000_000, 3_000_000


def _market():
    """140 sessions. LEADER: NEW EP at session 100, then climbs with Persistents and
    rising volume. THIN: same pattern but traded value too low. FADER: NEW EP, then flat."""
    days = weekdays(date(2026, 1, 5), 140)
    m = Market(days)
    base = [200.0] * 100
    climb, px = [212.0], 212.0                                  # +4% every 4th day, +0.5% otherwise
    for k in range(1, 40):
        px *= 1.04 if k % 4 == 0 else 1.005
        climb.append(round(px, 2))
    m.series("LEADER", base + climb, [BASE_VOL] * 100 + [EP_VOL] + [BASE_VOL * 2] * 39)
    m.series("THIN", base + climb, [200_000] * 100 + [EP_VOL] + [300_000] * 39)
    m.series("FADER", base + [212.0] * 40, [BASE_VOL] * 100 + [EP_VOL] + [BASE_VOL] * 39)
    return m, days


def _run(cov_rows=None, list_date=None, bands=None):
    m, days = _market()
    m.write(config.RAW_BHAVCOPY_DIR, config.BENCHMARK_HISTORY_PATH)
    if cov_rows is not None:
        config.COVERAGE_DIR.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(cov_rows).to_csv(config.COVERAGE_DIR / f"JEFFERIES_Coverage_List_{list_date}.csv", index=False)
        # another house's list is ignored by this tab
        pd.DataFrame([{"nse_symbol": "FADER"}]).to_csv(config.COVERAGE_DIR / f"OTHERHOUSE_Coverage_List_{list_date}.csv", index=False)
    if bands is not None:
        pd.DataFrame(bands).to_csv(config.COVERAGE_DIR / "JEFFERIES_Rating_Bands.csv", index=False)
    sessions = calendar.archived_sessions()
    process_dates(sessions, panel=build_panel(sessions=None))
    return json.loads((config.SITE_COVERAGE_DIR / f"{sessions[-1].isoformat()}.json").read_text()), days


def test_potential_requires_all_rules():
    data, _ = _run()
    assert [r["ticker"] for r in data["potential"]] == ["LEADER"]
    assert data["list_date"] is None and data["review"] == []
    assert data["potential"][0]["ep_events"] >= 2


def test_covered_stock_leaves_potential_and_gets_review_flags():
    days = weekdays(date(2026, 1, 5), 140)
    data, _ = _run(
        cov_rows=[{"nse_symbol": "LEADER", "company_name": "Leader Ltd", "analyst": "Hidden", "rating": "BUY",
                   "target_price": 300, "rating_date": "2026-03-01", "target_date": "2026-03-01",
                   "last_report_date": "2026-03-01"},
                  {"nse_symbol": "FADER", "company_name": "Fader Ltd", "rating": "SELL", "target_price": 150,
                   "last_report_date": days[-5].isoformat()}],
        list_date=days[90].isoformat(),
        bands=[{"rating": "BUY", "min_upside_pct": 15, "max_upside_pct": None},
               {"rating": "SELL", "min_upside_pct": None, "max_upside_pct": -5}])
    assert data["list_date"] == days[90].isoformat() and data["list_size"] == 2 and data["house"] == "JEFFERIES"
    assert data["potential"] == []                                       # LEADER is covered now
    rev = {r["ticker"]: r for r in data["review"]}
    assert "Hidden" not in json.dumps(data)                              # analyst never published
    leader = rev["LEADER"]
    assert leader["priority"] == 1
    assert any("Price at or above target" in f for f in leader["flags"])
    assert any("outside Buy band" in f for f in leader["flags"])
    assert any(f.startswith("No update for") for f in leader["flags"])   # stale: >90 days, price +50%+
    assert rev["FADER"]["priority"] is None                              # Sell, -29% upside, recent update


def test_file_name_formats(tmp_path):
    from src.ep import coverage
    config.COVERAGE_DIR.mkdir(parents=True, exist_ok=True)
    for name in ["JEFFERIES_Coverage_List_2026-12-27.csv", "Jefferies_Coverage_List_2027_01_03.csv",
                 "OTHER_Coverage_List_2026-12-27.csv", "coverage_list_2026-12-20.csv"]:
        pd.DataFrame([{"nse_symbol": "ABC"}]).to_csv(config.COVERAGE_DIR / name, index=False)
    assert [d.isoformat() for d, _ in coverage.list_files()] == ["2026-12-27", "2027-01-03"]


def test_list_dated_after_latest_session_still_applies():
    days = weekdays(date(2026, 1, 5), 140)
    later = date(days[-1].year, days[-1].month, days[-1].day).toordinal() + 3
    data, _ = _run(cov_rows=[{"nse_symbol": "LEADER", "rating": "BUY", "target_price": 300}],
                   list_date=date.fromordinal(later).isoformat())
    assert data["list_date"] == date.fromordinal(later).isoformat()
    assert [r["ticker"] for r in data["review"]] == ["LEADER"] and data["potential"] == []
