"""
Shared processing used by both the daily run (src/run_daily.py) and the
full history rebuild (scripts/rebuild_history.py).

process_dates() runs the v2 engine over consecutive sessions, writing for
each date: anchor state, the labelled-rows CSV, the text report and the site
JSON (Calendar / Active EPs / RS Leaders). It then rebuilds the efficacy
tracker, Track Record and Audit from the events log, and writes each date's
research queue.
"""
from __future__ import annotations

import logging
from datetime import date

import pandas as pd

from src import config
from src.data import calendar
from src.data.price_store import Panel, build_panel, load_benchmarks
from src.efficacy import audit, events_log, track_record, tracker as tracker_mod
from src.enrichment.results_calendar import ResultsLookup
from src.ep import state_store
from src.ep.engine import SessionIndex, run_day
from src.ep.features import compute_features
from src.ep.regime import compute_regime
from src.ep import coverage
from src.data import index_members
from src.report import json_report, text_report
from src.research.trigger import build_research_queue, save_research_queue

logger = logging.getLogger(__name__)


def process_dates(dates: list[date], panel: Panel | None = None) -> dict:
    """Process `dates` (ascending trading sessions present in the archive).
    Anchors carry over from the snapshot immediately before the first date."""
    if not dates:
        return {"processed": 0}
    dates = sorted(dates)
    if panel is None:
        panel = build_panel(end_date=dates[-1])
    bench = load_benchmarks(panel.sessions)
    feats = compute_features(panel, bench)
    regime = compute_regime(panel, bench)
    cov_lists = coverage.load_lists(known=set(panel.close.columns))
    bands = coverage.load_bands()
    industries = index_members.industries()
    since = json_report.load_coverage_since(dates[0])
    lookup = ResultsLookup()
    sidx = SessionIndex(calendar.archived_sessions())

    events_log.drop_from(dates[0])
    ep_events = coverage.EpEvents(events_log.load_events_log())
    anchors = state_store.load_state_as_of(dates[0])
    outputs: dict[date, pd.DataFrame] = {}

    for d in dates:
        ts = pd.Timestamp(d)
        if ts not in panel.pos:
            logger.warning("No price data for %s — skipped.", d)
            continue
        res = run_day(ts, panel, feats, anchors, lookup, sidx)
        anchors = res.anchors
        state_store.save_state(anchors, d)
        res.output.to_csv(config.EP_OUTPUT_DIR / f"ep_snapshot_{d.isoformat()}.csv", index=False)
        regime_row = regime.loc[ts] if ts in regime.index else None
        text_report.save_text_report(
            text_report.build_daily_text_report(res.output, d, json_report.regime_line(regime_row)), d)
        json_report.save_day(res.output, res.active, res.rs_leaders, d)
        ep_events.add(res.output)
        list_date, cov_df = coverage.list_for(cov_lists, d)
        review = None
        if cov_df is not None:
            review = coverage.review(panel.pos[ts], ts, cov_df, bands, panel, feats, res.output,
                                     set(res.rs_leaders["SYMBOL"]) if not res.rs_leaders.empty else set(),
                                     res.anchors, lookup, sidx)
        pot = coverage.potential(panel.pos[ts], ts, panel, feats, res.anchors, ep_events,
                                 coverage.excluded_symbols(cov_lists, d), industries, since, sidx)
        unmatched = [] if cov_df is None else sorted(cov_df.loc[~cov_df["MATCHED"], "SOURCE_SYMBOL"])
        since = json_report.save_coverage(d, list_date, 0 if cov_df is None else len(cov_df), review, pot, unmatched)
        outputs[d] = res.output
        counts = res.output["LABEL"].value_counts().to_dict() if not res.output.empty else {}
        logger.info("%s: %d live anchors, labels %s, %d RS leaders.", d, len(anchors), counts, len(res.rs_leaders))

    json_report.save_regime(regime, list(outputs.keys()))
    events_log.append_events(list(outputs.values()))
    tracker = tracker_mod.build_tracker(events_log.load_events_log(), panel, bench)
    tracker_mod.save_tracker(tracker)
    track_record.save_track_record(tracker)
    audit.save_audit(tracker)

    for d, out in outputs.items():
        queue = build_research_queue(out, d, tracker_mod.windows_resolved_on(tracker, d))
        save_research_queue(queue, d)

    return {"processed": len(outputs), "last": max(outputs) if outputs else None}
