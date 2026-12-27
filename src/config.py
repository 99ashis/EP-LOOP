"""
Central configuration for the EP (Episodic Pivot) loop system — v2.

Every threshold here comes from the v2 spec agreed on 5 Dec 2026
(docs/METHODOLOGY.md has the full write-up). v1 (RETRO_NEW_EP promotion,
fixed 50-session anchors, repeating Fizzle labels, the 9-bucket Track
Record) has been removed in its entirety.
"""
from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
RAW_BHAVCOPY_DIR = DATA_DIR / "raw_bhavcopy"     # one untouched CSV per trading day — the permanent archive
PRICE_DIR = DATA_DIR / "prices"                  # local cache only (git-ignored), rebuilt from RAW_BHAVCOPY_DIR
PRICE_PANEL_CACHE_PATH = PRICE_DIR / "panel_cache.parquet"
EP_STATE_DIR = DATA_DIR / "ep_state"
EP_STATE_LATEST = EP_STATE_DIR / "ep_state_latest.parquet"
EP_STATE_HISTORY_DIR = EP_STATE_DIR / "history"  # one snapshot of live anchors per trading day
EP_OUTPUT_DIR = DATA_DIR / "ep_output"           # daily labelled rows (CSV) + text report
RESULTS_DIR = DATA_DIR / "results"
RESULTS_CALENDAR_PATH = RESULTS_DIR / "results_calendar.parquet"
NSE_HOLIDAYS_PATH = DATA_DIR / "nse_holidays.csv"

for d in [RAW_BHAVCOPY_DIR, PRICE_DIR, EP_STATE_DIR, EP_STATE_HISTORY_DIR, EP_OUTPUT_DIR, RESULTS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# NSE sources
# ---------------------------------------------------------------------------
# Current (post July-2024) CM-UDiFF Common Bhavcopy Final format.
NSE_BHAVCOPY_URL_TEMPLATE = (
    "https://nsearchives.nseindia.com/content/cm/"
    "BhavCopy_NSE_CM_0_0_0_{yyyymmdd}_F_0000.csv.zip"
)
NSE_BASE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/all-reports",
}
NSE_LANDING_URL = "https://www.nseindia.com/all-reports"
NSE_MARKET_REPORT_URL_TEMPLATE = (
    "https://nsearchives.nseindia.com/archives/equities/mkt/MA{ddmmyy}.csv"
)
NSE_EVENT_CALENDAR_URL = "https://www.nseindia.com/api/event-calendar"
NSE_FINANCIAL_RESULTS_URL = "https://www.nseindia.com/api/corporates-financial-results"

# Only ordinary equity is stored and scanned. No price/turnover filter is
# applied at storage time any more (v1 dropped low-turnover days, which left
# gaps in history and biased the volume baseline) — every rule below applies
# its own filter.
SERIES_FILTER = ["EQ"]

# ---------------------------------------------------------------------------
# Price history
# ---------------------------------------------------------------------------
# Sessions of history loaded for each daily run: enough for the 252-session
# 52-week high, the 100 DMA and RS60 as of the day before, with margin.
PANEL_SESSIONS = 320
# A day-over-day move between bhavcopy PREV_CLOSE and the previous session's
# CLOSE larger than this is treated as a corporate action (split, bonus,
# rights) and history before it is back-adjusted.
CORP_ACTION_ADJUST_THRESHOLD = 0.02
# If more than this share of stocks look "adjusted" on one date, a session is
# missing from the archive before it; then only split/bonus-sized ratios
# (below/above these bounds) are treated as corporate actions.
CORP_ACTION_GAP_DAY_SHARE = 0.20
CORP_ACTION_GAP_MIN_RATIO = 0.80
CORP_ACTION_GAP_MAX_RATIO = 1.25

# ---------------------------------------------------------------------------
# NEW_EP — trigger (all must hold on the EP day)
# ---------------------------------------------------------------------------
NEW_EP_MIN_MOVE_PCT = 4.0             # close >= 1.04 x previous close
NEW_EP_VOLUME_MULTIPLE = 5.0          # volume >= 5 x median volume of the previous 50 sessions
VOLUME_BASELINE_SESSIONS = 50
VOLUME_BASELINE_MIN_SESSIONS = 45     # stock must have traded on at least this many of those 50 sessions
NEW_EP_MIN_CLOSE_STRENGTH = 0.60      # (close - low) / (high - low) >= 0.60; high == low passes
NEW_EP_MIN_TRADED_VALUE_CR = 50.0     # EP-day traded value > Rs 50 crore
NEW_EP_MIN_CLOSE = 100.0              # close > Rs 100

# ---------------------------------------------------------------------------
# Anchor lifecycle
# ---------------------------------------------------------------------------
# The anchor ends on whichever comes first:
#   FAILED  — any session closes below the pre-anchor close
#   EXPIRED — this many sessions pass with no PERSISTENT_EP (the count
#             restarts at every PERSISTENT_EP)
EXPIRY_SESSIONS = 50

# ---------------------------------------------------------------------------
# PERSISTENT_EP (needs a live anchor)
# ---------------------------------------------------------------------------
PERSISTENT_MIN_MOVE_PCT = 3.0         # close >= 1.03 x previous close
PERSISTENT_MIN_TRADED_VALUE_CR = 20.0 # and close > NEW_EP close; no volume check

# ---------------------------------------------------------------------------
# SUSTAINED_EP (needs a live anchor; does NOT restart the expiry clock)
# ---------------------------------------------------------------------------
SUSTAINED_MIN_MOVE_PCT = 1.0          # close >= 1.01 x previous close
SUSTAINED_MAX_MOVE_PCT = 3.0          # and < 1.03 x previous close
SUSTAINED_MIN_TRADED_VALUE_CR = 10.0  # and close > NEW_EP close; no volume check

# ---------------------------------------------------------------------------
# Tags
# ---------------------------------------------------------------------------
RS_WINDOWS = [30, 60]                 # RS30 / RS60 vs Nifty 500, % points
DMA_WINDOWS = [20, 50, 100]           # simple moving averages of close
HIGH_52W_SESSIONS = 252
RESULTS_TAG_WINDOW_SESSIONS = 3       # results within +/-3 trading sessions
RESULTS_CUTOFF_HHMM = (15, 30)        # results filed after 15:30 count from the next session
RESULTS_FILED_LOOKBACK_DAYS = 10      # how far back each daily fetch of filed results reaches

# ---------------------------------------------------------------------------
# RS Leaders tab
# ---------------------------------------------------------------------------
RS_LEADERS_MIN_CLOSE = 100.0
RS_LEADERS_MIN_RS_PCT = 20.0          # RS30 > 20 or RS60 > 20 (vs Nifty 500, % points)
RS_LEADERS_MIN_AVG_TRADED_VALUE_CR = 30.0
RS_LEADERS_AVG_SESSIONS = 50

# ---------------------------------------------------------------------------
# Potential Coverage tab (public data; the internal version also drops
# stocks the firm already covers)
# ---------------------------------------------------------------------------
COVERAGE_MIN_CLOSE = 100.0
COVERAGE_MIN_AVG_TRADED_VALUE_CR = 25.0   # 50-session average
COVERAGE_MIN_HISTORY_SESSIONS = 30
COVERAGE_RS_DAYS_WINDOW = 20              # RS Leader on >= 10 of the last 20 sessions
COVERAGE_RS_DAYS_MIN = 10
COVERAGE_RANK_WINDOW = 60                 # ranking: days as RS Leader in the last 60 sessions
COVERAGE_MIN_PERSISTENTS = 3              # or an active EP with >= 3 Persistents and RS60 > +20% now
COVERAGE_TOP_N = 15                       # shown by default on the tab ("Show all" for the rest)
COVERAGE_RECENT_EP_SESSIONS = 20          # or a NEW_EP in the last 20 sessions from a Neglected base with results
COVERAGE_LIQUIDITY_TREND_SESSIONS = 120   # average traded value now vs ~6 months earlier
COVERAGE_CLUSTER_MIN = 3                  # 3+ candidates in the same industry = sector cluster
COVERAGE_NEW_SESSIONS = 5                 # "New" if first on the list within the last 5 sessions
# Optional: the firm's (published) coverage list. When present, covered stocks
# are left out of the Potential Coverage tab. Columns: nse_symbol (and/or isin).
COVERAGE_LIST_PATH = DATA_DIR / "coverage" / "coverage_list.csv"

# ---------------------------------------------------------------------------
# Prior 60-day return / base label on NEW_EP (as of the day before the EP)
# ---------------------------------------------------------------------------
BASE_RETURN_SESSIONS = 60
BASE_RANGE_SESSIONS = 120             # ~6 months
BASE_NEGLECTED_MAX_RANGE_PCT = 35.0   # 6-month high-low range, % of average price
BASE_NEGLECTED_MAX_ABS_RET_PCT = 15.0 # and 60-day return within +/-15%
BASE_EXTENDED_MIN_RET_PCT = 40.0      # 60-day return above +40%
BASE_BEATEN_DOWN_MAX_RET_PCT = -15.0  # 60-day return below -15%
LABEL_NEGLECTED = "Neglected"
LABEL_EXTENDED = "Extended"
LABEL_BEATEN_DOWN = "Beaten down"

# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------
STATUS_NEW = "NEW_EP"
STATUS_PERSISTENT = "PERSISTENT_EP"
STATUS_SUSTAINED = "SUSTAINED_EP"
STATUS_FAILED = "FAILED"
STATUS_EXPIRED = "EXPIRED"
UI_LABELS = [STATUS_NEW, STATUS_PERSISTENT, STATUS_SUSTAINED]   # FAILED/EXPIRED are recorded, never shown

# ---------------------------------------------------------------------------
# Research trigger loop
# ---------------------------------------------------------------------------
RESEARCH_QUEUE_DIR = DATA_DIR / "research_queue"
RESEARCH_OUTPUT_DIR = DATA_DIR / "research_output"
for d in [RESEARCH_QUEUE_DIR, RESEARCH_OUTPUT_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# GitHub Pages site data
# ---------------------------------------------------------------------------
SITE_DIR = ROOT_DIR / "docs"
SITE_DATA_DIR = SITE_DIR / "data"
SITE_ACTIVE_DIR = SITE_DATA_DIR / "active"
SITE_RS_DIR = SITE_DATA_DIR / "rs"
SITE_COVERAGE_DIR = SITE_DATA_DIR / "coverage"
for d in [SITE_DATA_DIR, SITE_ACTIVE_DIR, SITE_RS_DIR, SITE_COVERAGE_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Benchmarks (excess returns, RS tags)
# ---------------------------------------------------------------------------
BENCHMARK_INDICES = {
    "NIFTY500": "Nifty 500",              # exact string in NSE's INDEX column
    "MIDSMALL400": "NIFTY MIDSML 400",
}
RS_BENCHMARK = "NIFTY500"
BENCHMARK_DIR = DATA_DIR / "benchmarks"
BENCHMARK_HISTORY_PATH = BENCHMARK_DIR / "benchmark_history.parquet"
BENCHMARK_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Market regime badge (src/ep/regime.py)
# ---------------------------------------------------------------------------
REGIME_MA_SESSIONS = 50
REGIME_CHANGE_SESSIONS = 10            # breadth change and 50-DMA slope look-back
REGIME_MAIN_INDEX = "MIDSMALL400"      # headline phase uses this index
REGIME_BREADTH_MIN_STOCKS = 300        # need this many stocks with a 50-DMA to report breadth
SITE_REGIME_PATH = SITE_DATA_DIR / "regime.json"

# Very short term trend (10/20-day moving-average rule on each index)
REGIME_SHORT_MA = 10
REGIME_LONG_MA = 20

# 3-month movers: Nifty 500 members up / down this much over this many sessions
MOVERS_LOOKBACK_SESSIONS = 65
MOVERS_THRESHOLD_PCT = 25.0
MOVERS_VERDICT_MULTIPLE = 1.5          # winners > 1.5x losers = broad strength (and vice versa)
MOVERS_MIN_STOCKS = 300                # need this many members with 65 sessions of history

# Nifty 500 membership (NSE publishes the current list only; a copy is saved
# whenever it changes, so history builds up from the first download)
INDEX_MEMBERS_DIR = DATA_DIR / "index_members"
NIFTY500_MEMBERS_URLS = [
    "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
    "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
]

# ---------------------------------------------------------------------------
# Efficacy study (Track Record)
# ---------------------------------------------------------------------------
EFFICACY_DIR = DATA_DIR / "efficacy"
EFFICACY_EVENTS_LOG_PATH = EFFICACY_DIR / "events_log.parquet"
EFFICACY_TRACKER_PATH = EFFICACY_DIR / "new_ep_tracker.parquet"
EFFICACY_DIR.mkdir(parents=True, exist_ok=True)

# Windows after the NEW_EP in which PERSISTENT_EPs are counted, and the
# return horizons measured from the END of each window (no look-ahead).
EFFICACY_CLASSIFICATION_WINDOWS = {"5D": 5, "10D": 10, "15D": 15, "20D": 20}
EFFICACY_RETURN_HORIZONS = [5, 10, 20, 30]

GROUP_NEW_ONLY = "NEW_ONLY"
GROUP_P1 = "P1"
GROUP_P2 = "P2"
GROUP_P3PLUS = "P3PLUS"
GROUP_FAILED = "FAILED"
GROUP_ORDER = [GROUP_NEW_ONLY, GROUP_P1, GROUP_P2, GROUP_P3PLUS, GROUP_FAILED]
GROUP_LABELS = {
    GROUP_NEW_ONLY: "NEW only",
    GROUP_P1: "Persistent ×1",
    GROUP_P2: "Persistent ×2",
    GROUP_P3PLUS: "Persistent ×3+",
    GROUP_FAILED: "Failed in window",
}

# ---------------------------------------------------------------------------
# Storage backend — local files only in v2 (the v1 Supabase backend was
# coupled to the v1 anchor schema and has been removed).
# ---------------------------------------------------------------------------
STATE_BACKEND = os.environ.get("EP_STATE_BACKEND", "local").strip().lower()
