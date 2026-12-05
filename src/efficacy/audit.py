"""
Per-stock audit view (Audit tab): for each symbol, every NEW_EP episode with
its status, the group each window landed in, that stock's own returns from
each window's end, and the timeline of Persistent / Sustained / Failed /
Expired events. Every number is read straight off the tracker and events
log — nothing blended.
"""
from __future__ import annotations

import json

import pandas as pd

from src import config
from src.efficacy import events_log, tracker as tracker_mod

AUDIT_OUTPUT_PATH = config.SITE_DATA_DIR / "efficacy_audit.json"
BENCH_LABELS = {"NIFTY500": "Nifty 500", "MIDSMALL400": "Midsmall 400"}


def _d(x):
    return None if x is None or pd.isna(x) else pd.Timestamp(x).strftime("%Y-%m-%d")


def _f(x):
    return None if x is None or pd.isna(x) else round(float(x), 2)


def build_audit(tracker: pd.DataFrame | None = None, events: pd.DataFrame | None = None) -> dict:
    tracker = tracker_mod.load_tracker() if tracker is None else tracker
    events = events_log.load_events_log() if events is None else events
    out = {"windows": list(config.EFFICACY_CLASSIFICATION_WINDOWS.keys()),
           "horizons": list(config.EFFICACY_RETURN_HORIZONS),
           "group_labels": dict(config.GROUP_LABELS), "stocks": {}}
    if tracker.empty:
        return out
    ev = events.copy()
    ev["DATE"] = pd.to_datetime(ev["DATE"])
    ev["NEW_EP_DATE"] = pd.to_datetime(ev["NEW_EP_DATE"])
    ev = ev[ev["LABEL"] != config.STATUS_NEW]
    ev_by = {k: g.sort_values("DATE") for k, g in ev.groupby(["SYMBOL", "NEW_EP_DATE"])}

    for _, r in tracker.sort_values("NEW_EP_DATE", ascending=False).iterrows():
        sym, d0 = r["SYMBOL"], pd.Timestamp(r["NEW_EP_DATE"])
        windows = {}
        for w in out["windows"]:
            group = r.get(f"{w}__GROUP")
            if group is None or pd.isna(group):
                windows[w] = None
                continue
            rets = {}
            for h in out["horizons"]:
                sr = r.get(f"{w}__RETURN_{h}")
                if sr is None or pd.isna(sr):
                    rets[str(h)] = {"matured": False}
                    continue
                rets[str(h)] = {
                    "matured": True, "stock_return": _f(sr),
                    "benchmarks": {b: {"label": BENCH_LABELS.get(b, b),
                                       "benchmark_return": _f(r.get(f"{w}__{b}_RETURN_{h}")),
                                       "excess_return": _f(r.get(f"{w}__EXCESS_RETURN_{b}_{h}"))}
                                   for b in config.BENCHMARK_INDICES},
                }
            windows[w] = {"group": group, "group_label": config.GROUP_LABELS.get(group, group),
                          "persistent_in_window": int(r.get(f"{w}__PERSISTENT_IN_WINDOW") or 0),
                          "base_date": _d(r.get(f"{w}__BASE_DATE")), "base_close": _f(r.get(f"{w}__BASE_CLOSE")),
                          "returns": rets}
        g = ev_by.get((sym, d0))
        timeline = [] if g is None else [
            {"date": _d(e["DATE"]), "label": e["LABEL"], "close": _f(e["CLOSE"])} for _, e in g.iterrows()
        ]
        out["stocks"].setdefault(sym, []).append({
            "new_ep_date": _d(d0), "new_ep_close": _f(r["NEW_EP_CLOSE"]), "status": r["STATUS"],
            "end_date": _d(r["END_DATE"]), "persistent_total": int(r["PERSISTENT_TOTAL"] or 0),
            "sustained_total": int(r["SUSTAINED_TOTAL"] or 0), "windows": windows, "events": timeline,
        })
    return out


def save_audit(tracker: pd.DataFrame | None = None, events: pd.DataFrame | None = None) -> None:
    AUDIT_OUTPUT_PATH.write_text(json.dumps(build_audit(tracker, events), separators=(",", ":")))
