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

Very short term (10/20-day rule, per index): UPTREND = both averages rising
and the 10-day above the 20-day; CAUTION = 10-day below the 20-day;
NEUTRAL otherwise. Combined: RISING if both indices are in UPTREND, CAUTION
if both are in CAUTION, MIXED otherwise.

3-month movers: among Nifty 500 members, how many are up / down 25% or more
over the last 65 sessions. BROAD_STRENGTH if winners > 1.5x losers,
BROAD_WEAKNESS if losers > 1.5x winners, MIXED otherwise. Context, not
timing: slow to turn.

Why breadth direction matters (2026 test, NEW_EPs, excess vs Nifty 500 at
+20 sessions): falling + breadth improving +2.9% (52% beat the index);
falling + breadth deteriorating −6.3% (26%); rising +1.8% (50%).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config
from src.data.index_members import members_mask
from src.data.price_store import Panel

MA = config.REGIME_MA_SESSIONS
LOOKBACK = config.REGIME_CHANGE_SESSIONS

PHASE_RISING = "RISING"
PHASE_FALLING_IMPROVING = "FALLING_IMPROVING"
PHASE_FALLING_DETERIORATING = "FALLING_DETERIORATING"
PHASE_FALLING = "FALLING"   # below the 50-DMA, breadth direction not yet available

# Very short term (10/20-day rule), per index and combined
ST_UPTREND = "UPTREND"      # both averages rising and 10-day above 20-day
ST_CAUTION = "CAUTION"      # 10-day below 20-day
ST_NEUTRAL = "NEUTRAL"
ST_PHASE_RISING = "RISING"  # both indices in UPTREND
ST_PHASE_CAUTION = "CAUTION"  # both indices in CAUTION
ST_PHASE_MIXED = "MIXED"

MOVERS_STRENGTH = "BROAD_STRENGTH"
MOVERS_MIXED = "MIXED"
MOVERS_WEAKNESS = "BROAD_WEAKNESS"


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

    # --- very short term: 10/20-day rule on each index ---
    for key in config.BENCHMARK_INDICES:
        s = bench[key]
        m10 = s.rolling(config.REGIME_SHORT_MA, min_periods=config.REGIME_SHORT_MA).mean()
        m20 = s.rolling(config.REGIME_LONG_MA, min_periods=config.REGIME_LONG_MA).mean()
        ok = m20.shift(1).notna() & m10.shift(1).notna()
        up = (m10 > m10.shift(1)) & (m20 > m20.shift(1)) & (m10 > m20)
        st = pd.Series(None, index=out.index, dtype=object)
        st[ok & (m10 < m20)] = ST_CAUTION
        st[ok & up] = ST_UPTREND
        st[ok & st.isna()] = ST_NEUTRAL
        out[f"{key}_ST"] = st
    a, b = out["NIFTY500_ST"], out["MIDSMALL400_ST"]
    st_phase = pd.Series(None, index=out.index, dtype=object)
    both = a.notna() & b.notna()
    st_phase[both] = ST_PHASE_MIXED
    st_phase[both & (a == ST_UPTREND) & (b == ST_UPTREND)] = ST_PHASE_RISING
    st_phase[both & (a == ST_CAUTION) & (b == ST_CAUTION)] = ST_PHASE_CAUTION
    out["ST_PHASE"] = st_phase

    # --- 3-month movers among Nifty 500 members ---
    mask = members_mask(panel.sessions, list(close.columns))
    n = config.MOVERS_LOOKBACK_SESSIONS
    if mask is not None:
        q = (close / close.shift(n) - 1.0) * 100
        have = q.notna() & mask
        cnt = have.sum(axis=1)
        up_n = ((q >= config.MOVERS_THRESHOLD_PCT) & have).sum(axis=1).where(cnt >= config.MOVERS_MIN_STOCKS)
        dn_n = ((q <= -config.MOVERS_THRESHOLD_PCT) & have).sum(axis=1).where(cnt >= config.MOVERS_MIN_STOCKS)
        k = config.MOVERS_VERDICT_MULTIPLE
        verdict = pd.Series(None, index=out.index, dtype=object)
        valid_m = up_n.notna()
        verdict[valid_m] = MOVERS_MIXED
        verdict[valid_m & (up_n > k * dn_n)] = MOVERS_STRENGTH
        verdict[valid_m & (dn_n > k * up_n)] = MOVERS_WEAKNESS
        net = up_n - dn_n
        out["MOVERS_UP"], out["MOVERS_DOWN"], out["MOVERS_N"] = up_n, dn_n, cnt.where(valid_m)
        out["MOVERS_VERDICT"] = verdict
        out["MOVERS_NET_CHANGE_10"] = net - net.shift(LOOKBACK)
    else:
        for c in ["MOVERS_UP", "MOVERS_DOWN", "MOVERS_N", "MOVERS_VERDICT", "MOVERS_NET_CHANGE_10"]:
            out[c] = None

    main = out[f"{config.REGIME_MAIN_INDEX}_ABOVE_MA50"]
    phase = pd.Series(None, index=out.index, dtype=object)
    phase[main == True] = PHASE_RISING  # noqa: E712
    falling = main == False  # noqa: E712
    phase[falling & (out["BREADTH_CHANGE_10"] > 0)] = PHASE_FALLING_IMPROVING
    phase[falling & (out["BREADTH_CHANGE_10"] <= 0)] = PHASE_FALLING_DETERIORATING
    phase[falling & out["BREADTH_CHANGE_10"].isna()] = PHASE_FALLING
    out["PHASE"] = phase
    return out
