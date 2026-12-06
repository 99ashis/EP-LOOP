"""
Market regime, recorded for every session (shown on the site as a badge).

Indicators, each measured at that session's close:
  * Nifty 500 above / below its 50-day moving average
  * NIFTY MIDSML 400 above / below its 50-day moving average
  * Breadth: % of NSE EQ stocks above their own 50-day moving average
    (above 50% = rising), and its change over the last 10 sessions
  * Slope: each index's 50-day average higher than 10 sessions ago

Headline phase (MIDSML 400 is the main definition, being closest to where
most EPs come from):
  RISING                  MIDSML 400 above its 50-DMA
  FALLING_IMPROVING       below, but breadth up over the last 10 sessions
  FALLING_DETERIORATING   below, and breadth down over the last 10 sessions
  FALLING                 below, breadth direction not available yet (early history)

Why breadth direction matters (2026 test, NEW_EPs, excess vs Nifty 500 at
+20 sessions): falling + breadth improving +2.9% (52% beat the index);
falling + breadth deteriorating −6.3% (26%); rising +1.8% (50%).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config
from src.data.price_store import Panel

MA = config.REGIME_MA_SESSIONS
LOOKBACK = config.REGIME_CHANGE_SESSIONS

PHASE_RISING = "RISING"
PHASE_FALLING_IMPROVING = "FALLING_IMPROVING"
PHASE_FALLING_DETERIORATING = "FALLING_DETERIORATING"
PHASE_FALLING = "FALLING"   # below the 50-DMA, breadth direction not yet available


def compute_regime(panel: Panel, bench: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=pd.DatetimeIndex(panel.sessions))
    for key in config.BENCHMARK_INDICES:
        s = bench[key]
        ma = s.rolling(MA, min_periods=MA).mean()
        out[f"{key}_CLOSE"] = s
        out[f"{key}_MA50"] = ma
        out[f"{key}_ABOVE_MA50"] = (s > ma).where(ma.notna() & s.notna())
        out[f"{key}_MA50_RISING"] = (ma > ma.shift(LOOKBACK)).where(ma.shift(LOOKBACK).notna())

    close = panel.adj_close.ffill(limit=5)
    sma = close.rolling(MA, min_periods=MA).mean()
    valid = sma.notna() & close.notna()
    n_valid = valid.sum(axis=1)
    breadth = ((close > sma) & valid).sum(axis=1) / n_valid.replace(0, np.nan) * 100
    breadth = breadth.where(n_valid >= config.REGIME_BREADTH_MIN_STOCKS)
    out["BREADTH_PCT"] = breadth
    out["BREADTH_CHANGE_10"] = breadth - breadth.shift(LOOKBACK)
    out["BREADTH_ABOVE_50"] = (breadth > 50).where(breadth.notna())

    main = out[f"{config.REGIME_MAIN_INDEX}_ABOVE_MA50"]
    phase = pd.Series(None, index=out.index, dtype=object)
    phase[main == True] = PHASE_RISING  # noqa: E712
    falling = main == False  # noqa: E712
    phase[falling & (out["BREADTH_CHANGE_10"] > 0)] = PHASE_FALLING_IMPROVING
    phase[falling & (out["BREADTH_CHANGE_10"] <= 0)] = PHASE_FALLING_DETERIORATING
    phase[falling & out["BREADTH_CHANGE_10"].isna()] = PHASE_FALLING
    out["PHASE"] = phase
    return out
