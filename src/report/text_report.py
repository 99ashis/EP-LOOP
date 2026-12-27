"""
Plain-text daily report (also sent to Telegram): NEW EP, PERSISTENT EP and
SUSTAINED EP sections. FAILED / EXPIRED are recorded in the data but not
reported (requirement R3).
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from src import config

DATE_FMT = "%d-%b-%y"


def _d(v) -> str:
    return "" if v is None or pd.isna(v) else pd.Timestamp(v).strftime(DATE_FMT)


def _p(v, signed=True) -> str:
    if v is None or pd.isna(v):
        return "-"
    return f"{'+' if signed and v >= 0 else ''}{v:.1f}%"


def _dma(row) -> str:
    parts = []
    for n in config.DMA_WINDOWS:
        v = row.get(f"ABOVE_{n}DMA")
        parts.append("-" if v is None or pd.isna(v) else ("Y" if bool(v) else "N"))
    return "/".join(parts)


def _results(row) -> str:
    if pd.isna(row.get("RESULT_DATE")):
        return ""
    off = int(row["RESULT_OFFSET"])
    when = "today" if off == 0 else (f"in {-off}d" if off < 0 else f"{off}d ago")
    return f"Results {_d(row['RESULT_DATE'])} ({when})"


def _table(rows: pd.DataFrame, kind: str) -> list[str]:
    if kind == "sustained":
        head = f"{'TICKER':<14}{'% CHG':>8}  {'NEW EP':<10}{'COUNT':>6}{'VS NEW EP':>11}"
    else:
        cnt = f"{'COUNT':>6}" if kind == "persistent" else ""
        head = f"{'TICKER':<14}{'% CHG':>8}  {'NEW EP':<10}{cnt}{'RS30':>8}{'RS60':>8}  DMA20/50/100  {'PRIOR 60D / RESULTS' if kind == 'new' else 'RESULTS'}"
    lines = [head, "-" * len(head)]
    if rows.empty:
        lines.append("None today")
        return lines
    for _, r in rows.iterrows():
        base = f"{r['SYMBOL']:<14}{_p(r['PCT_MOVE']):>8}  {_d(r['NEW_EP_DATE']):<10}"
        if kind == "sustained":
            lines.append(base + f"{int(r['SUSTAINED_COUNT']):>6}{_p(r['PCT_VS_NEW_EP_CLOSE']):>11}")
            continue
        cnt = f"{int(r['PERSISTENT_COUNT']):>6}" if kind == "persistent" else ""
        extra = _results(r)
        if kind == "new" and not pd.isna(r.get("PRIOR_60D_RET")):
            lbl = r.get("BASE_LABEL")
            extra = (f"60d {_p(r['PRIOR_60D_RET'])}" + (f" {lbl}" if isinstance(lbl, str) else "") + ("  " + extra if extra else ""))
        lines.append(base + cnt + f"{_p(r['RS30']):>8}{_p(r['RS60']):>8}  {_dma(r):<13} {extra}".rstrip())
    return lines


def build_daily_text_report(output: pd.DataFrame, as_of: date, market_line: str | None = None) -> str:
    header = f"EP DAILY ALERT — {as_of.strftime(DATE_FMT)}"
    parts = [header, "=" * 60] + ([market_line] if market_line else []) + [""]
    for label, title, kind in [
        (config.STATUS_NEW, "NEW EP", "new"),
        (config.STATUS_PERSISTENT, "PERSISTENT EP", "persistent"),
        (config.STATUS_SUSTAINED, "SUSTAINED EP", "sustained"),
    ]:
        rows = output[output["LABEL"] == label] if not output.empty else pd.DataFrame()
        parts += [title, "-" * 60] + _table(rows, kind) + [""]
    return "\n".join(parts).rstrip() + "\n"


def save_text_report(report_text: str, as_of: date):
    path = config.EP_OUTPUT_DIR / f"ep_report_{as_of.isoformat()}.txt"
    path.write_text(report_text)
    return path
