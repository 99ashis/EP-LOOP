"""Market regime phases from index vs 50-DMA and breadth direction."""
from datetime import date

import numpy as np
import pandas as pd

from src import config
from src.data.price_store import build_panel, load_benchmarks
from src.ep.regime import (PHASE_FALLING_DETERIORATING, PHASE_FALLING_IMPROVING, PHASE_RISING,
                           compute_regime)
from tests.conftest import Market, weekdays


def test_phases(monkeypatch):
    monkeypatch.setattr(config, "REGIME_BREADTH_MIN_STOCKS", 1)
    days = weekdays(date(2026, 1, 5), 100)
    m = Market(days)
    index_path = list(np.linspace(100, 160, 60)) + list(np.linspace(158, 115, 40))
    for k in range(5):                       # followers: track the index down
        m.series(f"F{k}", [p * (1 + k / 100) for p in index_path])
    leader = [100.0] * 92 + list(np.linspace(105, 140, 8))
    for k in range(5):                       # leaders: break out while the index is still falling
        m.series(f"L{k}", [p * (1 + k / 100) for p in leader])
    m.write(config.RAW_BHAVCOPY_DIR)
    idx = pd.Series(index_path, index=pd.to_datetime(days)) * 100
    pd.DataFrame({"DATE": idx.index, "NIFTY500": idx.values, "MIDSMALL400": idx.values}).to_parquet(
        config.BENCHMARK_HISTORY_PATH, index=False)
    panel = build_panel(sessions=None)
    r = compute_regime(panel, load_benchmarks(panel.sessions))
    assert r["PHASE"].iloc[60] == PHASE_RISING
    assert r["PHASE"].iloc[85] == PHASE_FALLING_DETERIORATING
    assert r["PHASE"].iloc[-1] == PHASE_FALLING_IMPROVING      # index below MA, breadth recovering
