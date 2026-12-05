"""Text report shows only NEW / PERSISTENT / SUSTAINED; research queue rules."""
from datetime import date

import pandas as pd

from src import config
from src.ep.engine import OUTPUT_COLUMNS
from src.report.text_report import build_daily_text_report
from src.research.trigger import build_research_queue


def _rows(*items):
    base = {c: None for c in OUTPUT_COLUMNS}
    out = []
    for sym, label, pc, sc in items:
        r = dict(base, SYMBOL=sym, LABEL=label, PCT_MOVE=5.0, CLOSE=200.0, NEW_EP_DATE=pd.Timestamp("2026-12-01"),
                 NEW_EP_CLOSE=190.0, PERSISTENT_COUNT=pc, SUSTAINED_COUNT=sc, SESSIONS_SINCE_NEW_EP=3,
                 PCT_VS_NEW_EP_CLOSE=5.3)
        out.append(r)
    return pd.DataFrame(out, columns=OUTPUT_COLUMNS)


def test_text_report_hides_failed_and_expired():
    df = _rows(("AAA", config.STATUS_NEW, 0, 0), ("BBB", config.STATUS_PERSISTENT, 2, 0),
               ("CCC", config.STATUS_SUSTAINED, 0, 1), ("DDD", config.STATUS_FAILED, 0, 0),
               ("EEE", config.STATUS_EXPIRED, 0, 0))
    txt = build_daily_text_report(df, date(2026, 12, 4))
    for s in ["NEW EP", "PERSISTENT EP", "SUSTAINED EP", "AAA", "BBB", "CCC"]:
        assert s in txt
    for s in ["FIZZLE", "RETRO", "DDD", "EEE"]:
        assert s not in txt


def test_research_queue_rules():
    df = _rows(("P1", config.STATUS_PERSISTENT, 1, 0), ("P2", config.STATUS_PERSISTENT, 2, 0),
               ("S3", config.STATUS_SUSTAINED, 0, 3), ("S2", config.STATUS_SUSTAINED, 0, 2),
               ("N", config.STATUS_NEW, 0, 0))
    resolved = pd.DataFrame([
        {"SYMBOL": "W2", "WINDOW_KEY": "5D", "GROUP": config.GROUP_P2, "NEW_EP_DATE": None, "NEW_EP_CLOSE": None},
        {"SYMBOL": "W20", "WINDOW_KEY": "20D", "GROUP": config.GROUP_P3PLUS, "NEW_EP_DATE": None, "NEW_EP_CLOSE": None},
        {"SYMBOL": "P1", "WINDOW_KEY": "10D", "GROUP": config.GROUP_P3PLUS, "NEW_EP_DATE": None, "NEW_EP_CLOSE": None},
    ])
    q = build_research_queue(df, date(2026, 12, 4), resolved)
    assert sorted(q["SYMBOL"]) == ["P1", "S3", "W2"]
