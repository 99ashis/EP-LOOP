"""Potential Coverage: sustained RS leaders qualify; illiquid names and covered stocks don't."""
import json
from datetime import date

import numpy as np
import pandas as pd

from src import config
from src.data import calendar
from src.data.price_store import build_panel
from src.pipeline import process_dates
from tests.conftest import Market, weekdays


def _run(market, covered=None):
    market.write(config.RAW_BHAVCOPY_DIR, config.BENCHMARK_HISTORY_PATH)
    if covered:
        config.COVERAGE_LIST_PATH.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame({"nse_symbol": covered}).to_csv(config.COVERAGE_LIST_PATH, index=False)
    sessions = calendar.archived_sessions()
    process_dates(sessions, panel=build_panel(sessions=None))
    last = sessions[-1].isoformat()
    return json.loads((config.SITE_COVERAGE_DIR / f"{last}.json").read_text())


def _market():
    days = weekdays(date(2026, 1, 5), 120)
    m = Market(days)
    climb = list(np.linspace(150, 150, 60)) + list(np.linspace(150, 300, 60))   # doubles in the last 60 sessions
    m.series("LEADER", climb, [3_000_000] * 120)                                  # ~Rs 45-90 cr a day
    m.series("THINLEAD", climb, [50_000] * 120)                                   # same move, illiquid
    m.series("FLAT", [200.0] * 120, [3_000_000] * 120)                            # liquid but not strong
    return m


def test_candidates_and_reasons():
    data = _run(_market())
    tickers = [r["ticker"] for r in data["rows"]]
    assert tickers == ["LEADER"]
    row = data["rows"][0]
    assert any(w.startswith("RS leader") for w in row["why"]) and row["rs_days20"] >= 10
    assert data["covered_excluded"] == 0


def test_covered_stocks_are_excluded():
    data = _run(_market(), covered=["LEADER"])
    assert data["rows"] == [] and data["covered_excluded"] == 1
