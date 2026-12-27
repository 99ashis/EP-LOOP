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


def test_short_term_states_and_movers(monkeypatch):
    from src.ep.regime import (MOVERS_STRENGTH, MOVERS_WEAKNESS, ST_CAUTION, ST_PHASE_RISING, ST_UPTREND)
    monkeypatch.setattr(config, "REGIME_BREADTH_MIN_STOCKS", 1)
    monkeypatch.setattr(config, "MOVERS_MIN_STOCKS", 1)
    days = weekdays(date(2026, 1, 5), 140)
    m = Market(days)
    # 6 winners (+50% over the period), 2 losers (-40%), 2 non-members that crash (must be ignored)
    for k in range(6):
        m.series(f"W{k}", list(np.linspace(50, 150, 140)))
    for k in range(2):
        m.series(f"L{k}", list(np.linspace(100, 40, 140)))
    for k in range(2):
        m.series(f"X{k}", list(np.linspace(100, 20, 140)))
    m.write(config.RAW_BHAVCOPY_DIR)
    config.INDEX_MEMBERS_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"Symbol": [f"W{k}" for k in range(6)] + ["L0", "L1"]}).to_csv(
        config.INDEX_MEMBERS_DIR / "nifty500_2026-12-01.csv", index=False)
    up_then_down = list(np.linspace(100, 160, 110)) + list(np.linspace(158, 130, 30))
    rising = list(np.linspace(100, 160, 140))
    pd.DataFrame({"DATE": pd.to_datetime(days), "NIFTY500": up_then_down, "MIDSMALL400": rising}).to_parquet(
        config.BENCHMARK_HISTORY_PATH, index=False)
    panel = build_panel(sessions=None)
    r = compute_regime(panel, load_benchmarks(panel.sessions))
    last = r.iloc[-1]
    assert last["MIDSMALL400_ST"] == ST_UPTREND
    assert last["NIFTY500_ST"] == ST_CAUTION
    assert r["ST_PHASE"].iloc[100] == ST_PHASE_RISING
    assert last["MOVERS_UP"] == 6 and last["MOVERS_DOWN"] == 2      # non-members X0/X1 excluded
    assert last["MOVERS_VERDICT"] == MOVERS_STRENGTH                # 6 > 1.5 x 2
    # with only losers as members, the verdict flips
    for f in config.INDEX_MEMBERS_DIR.glob("*.csv"):
        f.unlink()
    pd.DataFrame({"Symbol": ["L0", "L1", "W0"]}).to_csv(config.INDEX_MEMBERS_DIR / "nifty500_2026-12-01.csv", index=False)
    r2 = compute_regime(panel, load_benchmarks(panel.sessions))
    assert r2.iloc[-1]["MOVERS_VERDICT"] == MOVERS_WEAKNESS


def test_base_label_rules():
    from src.ep.features import base_label
    assert base_label(45.0, 80.0) == config.LABEL_EXTENDED
    assert base_label(-20.0, 30.0) == config.LABEL_BEATEN_DOWN
    assert base_label(5.0, 30.0) == config.LABEL_NEGLECTED
    assert base_label(5.0, 50.0) is None          # flat return but a wide 6-month range
    assert base_label(25.0, 30.0) is None         # up 25%: neither neglected nor extended
    assert base_label(float("nan"), 30.0) is None
