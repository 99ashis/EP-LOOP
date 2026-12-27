"""
Cross-sectional features for every symbol and session in a Panel, computed
once per run (vectorised) and then read row-by-row by the engine.

Conventions
-----------
* Day-of checks use RAW prices: move % (close vs NSE's PREV_CLOSE, which is
  already adjusted for that day's corporate action), close strength,
  traded value, the Rs 100 floor.
* Anything spanning several sessions uses ADJUSTED prices: RS30/RS60, the
  DMAs, the 52-week high, the 50-session median volume.
* RS_n = stock n-session return − Nifty 500 n-session return, in % points.
* Tags "as of the day before" an event are simply the previous row of these
  frames — the engine reads row t-1 for those.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from src import config
from src.data.price_store import Panel


@dataclass
class Features:
    move_pct: pd.DataFrame
    close_strength: pd.DataFrame
    traded_value_cr: pd.DataFrame
    volume_multiple: pd.DataFrame      # volume / median volume of previous 50 sessions
    rs: dict                            # {30: df, 60: df}
    above_dma: dict                     # {20: bool df, ...}
    dist_dma: dict                      # {20: % distance df, ...}
    avg_traded_value_cr: pd.DataFrame   # 50-session average, ending on the row's date
    pct_from_52w_high: pd.DataFrame
    close_ff: pd.DataFrame              # adjusted close, forward-filled up to 5 sessions
    ret60: pd.DataFrame                 # 60-session return, %
    range6m: pd.DataFrame               # 120-session high-low range, % of average price


def compute_features(panel: Panel, benchmarks: pd.DataFrame) -> Features:
    close, prev = panel.close, panel.prev_close
    move_pct = (close / prev - 1.0) * 100.0

    rng = panel.high - panel.low
    cs = (close - panel.low) / rng
    cs = cs.where(rng > 0, 1.0).where(close.notna())

    traded_value_cr = panel.turnover / 1e7

    med_prev = (
        panel.adj_volume.rolling(config.VOLUME_BASELINE_SESSIONS,
                                 min_periods=config.VOLUME_BASELINE_MIN_SESSIONS)
        .median().shift(1)
    )
    volume_multiple = panel.adj_volume / med_prev.where(med_prev > 0)

    close_ff = panel.adj_close.ffill(limit=5)
    idx = benchmarks[config.RS_BENCHMARK]

    rs = {}
    for n in config.RS_WINDOWS:
        stock_ret = close_ff / close_ff.shift(n) - 1.0
        idx_ret = idx / idx.shift(n) - 1.0
        rs[n] = (stock_ret.sub(idx_ret, axis=0)) * 100.0

    above, dist = {}, {}
    for n in config.DMA_WINDOWS:
        sma = close_ff.rolling(n, min_periods=n).mean()
        above[n] = (close_ff > sma).where(sma.notna() & close_ff.notna())
        dist[n] = (close_ff / sma - 1.0) * 100.0

    avg_tv = traded_value_cr.rolling(config.RS_LEADERS_AVG_SESSIONS, min_periods=40).mean()

    high = close_ff.rolling(config.HIGH_52W_SESSIONS, min_periods=config.HIGH_52W_SESSIONS).max()
    pct_from_high = (close_ff / high - 1.0) * 100.0

    nb, nr = config.BASE_RETURN_SESSIONS, config.BASE_RANGE_SESSIONS
    ret60 = (close_ff / close_ff.shift(nb) - 1.0) * 100.0
    roll = close_ff.rolling(nr, min_periods=nr - 10)
    range6m = (roll.max() - roll.min()) / roll.mean() * 100.0

    return Features(
        move_pct=move_pct,
        close_strength=cs,
        traded_value_cr=traded_value_cr,
        volume_multiple=volume_multiple,
        rs=rs,
        above_dma=above,
        dist_dma=dist,
        avg_traded_value_cr=avg_tv,
        pct_from_52w_high=pct_from_high,
        close_ff=close_ff,
        ret60=ret60,
        range6m=range6m,
    )


def _v(df: pd.DataFrame, i: int, sym: str):
    if i < 0 or sym not in df.columns:
        return np.nan
    val = df.iat[i, df.columns.get_loc(sym)]
    return val


def tag_values(feats: Features, i: int, sym: str) -> dict:
    """RS30, RS60 and DMA flags/distances for `sym` at panel row `i`
    (pass i-1 for 'as of the day before')."""
    out = {}
    for n in config.RS_WINDOWS:
        out[f"RS{n}"] = _round(_v(feats.rs[n], i, sym))
    for n in config.DMA_WINDOWS:
        a = _v(feats.above_dma[n], i, sym)
        out[f"ABOVE_{n}DMA"] = None if a is None or (isinstance(a, float) and np.isnan(a)) else bool(a)
        out[f"DIST_{n}DMA"] = _round(_v(feats.dist_dma[n], i, sym))
    return out


def _round(x, nd: int = 2):
    try:
        if x is None or np.isnan(x):
            return None
    except TypeError:
        return None
    return round(float(x), nd)


def base_label(ret60, range6m):
    """Neglected / Extended / Beaten down, from values as of the day before the EP."""
    if ret60 is None or (isinstance(ret60, float) and np.isnan(ret60)):
        return None
    if ret60 > config.BASE_EXTENDED_MIN_RET_PCT:
        return config.LABEL_EXTENDED
    if ret60 < config.BASE_BEATEN_DOWN_MAX_RET_PCT:
        return config.LABEL_BEATEN_DOWN
    if (range6m is not None and not (isinstance(range6m, float) and np.isnan(range6m))
            and range6m <= config.BASE_NEGLECTED_MAX_RANGE_PCT
            and abs(ret60) <= config.BASE_NEGLECTED_MAX_ABS_RET_PCT):
        return config.LABEL_NEGLECTED
    return None
