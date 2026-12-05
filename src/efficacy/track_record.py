"""
Track Record: aggregate stats per window x horizon x group x benchmark,
all-time and by NEW_EP month. Groups: NEW only, Persistent x1, x2, x3+,
and Failed-in-window (see tracker.py). Returns start at the end of each
window.
"""
from __future__ import annotations

import json

import pandas as pd

from src import config
from src.efficacy import tracker as tracker_mod


def _stats(df: pd.DataFrame, col: str) -> dict:
    vals = pd.to_numeric(df[col], errors="coerce").dropna() if col in df.columns else pd.Series(dtype=float)
    n = len(vals)
    if n == 0:
        return {"n": 0, "mean_excess": None, "median_excess": None, "hit_rate": None}
    return {
        "n": n,
        "mean_excess": round(float(vals.mean()), 2),
        "median_excess": round(float(vals.median()), 2),
        "hit_rate": round(float((vals > 0).mean()) * 100, 1),
    }


def build_track_record(tracker: pd.DataFrame | None = None) -> dict:
    tracker = tracker_mod.load_tracker() if tracker is None else tracker
    result = {
        "windows": list(config.EFFICACY_CLASSIFICATION_WINDOWS.keys()),
        "horizons": list(config.EFFICACY_RETURN_HORIZONS),
        "benchmarks": list(config.BENCHMARK_INDICES.keys()),
        "groups": list(config.GROUP_ORDER),
        "group_labels": dict(config.GROUP_LABELS),
        "returns_from": "window_end",
        "all_time": {},
        "cohorts": {},
    }
    if tracker.empty:
        return result
    tracker = tracker.copy()
    tracker["_MONTH"] = pd.to_datetime(tracker["NEW_EP_DATE"]).dt.strftime("%Y-%m")

    for w in result["windows"]:
        result["all_time"][w], result["cohorts"][w] = {}, {}
        gcol = f"{w}__GROUP"
        for h in result["horizons"]:
            hs = str(h)
            result["all_time"][w][hs], result["cohorts"][w][hs] = {}, {}
            for g in result["groups"]:
                gdf = tracker[tracker[gcol] == g]
                result["all_time"][w][hs][g] = {
                    b: _stats(gdf, f"{w}__EXCESS_RETURN_{b}_{h}") for b in result["benchmarks"]
                }
                months = {}
                for m, mdf in gdf.groupby("_MONTH"):
                    months[m] = {b: _stats(mdf, f"{w}__EXCESS_RETURN_{b}_{h}") for b in result["benchmarks"]}
                if months:
                    result["cohorts"][w][hs][g] = months
    return result


def save_track_record(tracker: pd.DataFrame | None = None) -> None:
    data = build_track_record(tracker)
    (config.SITE_DATA_DIR / "track_record.json").write_text(json.dumps(data, indent=1))
