"""End-to-end tests of the v2 rules on synthetic bhavcopy files:
raw CSV -> panel -> features -> engine -> events -> tracker."""
from __future__ import annotations

from datetime import date

import pandas as pd

from src import config
from src.data import calendar
from src.data.price_store import build_panel, load_benchmarks
from src.efficacy import events_log, tracker as tracker_mod
from src.enrichment.results_calendar import ResultsLookup
from src.ep.engine import SessionIndex, run_day
from src.ep.features import compute_features
from src.pipeline import process_dates
from tests.conftest import Market, weekdays

BASE_VOL = 1_500_000      # at ~Rs 200 => ~Rs 30 cr a day (above the Persistent/Sustained floors)
EP_VOL = 8_000_000        # > 5x median, ~Rs 170 cr


def run_all(market: Market):
    market.write(config.RAW_BHAVCOPY_DIR, config.BENCHMARK_HISTORY_PATH)
    sessions = calendar.archived_sessions()
    process_dates(sessions, panel=build_panel(sessions=None))
    return events_log.load_events_log()


def labels_for(events, sym):
    ev = events[events["SYMBOL"] == sym].sort_values("DATE")
    return [(pd.Timestamp(d).date(), l) for d, l in zip(ev["DATE"], ev["LABEL"])]


def flat(n, price=200.0):
    return [price] * n


def test_new_ep_fires_only_when_all_conditions_hold():
    days = weekdays(date(2026, 1, 5), 70)
    m = Market(days)
    # GOOD: +6%, 8x volume, closes at the high, ~Rs 170 cr, close > 100
    m.series("GOOD", flat(60) + [212.0] + flat(9, 212.0), [BASE_VOL] * 60 + [EP_VOL] + [BASE_VOL] * 9)
    # WEAKCLOSE: same move but closes in the bottom of its range (strength 0.3)
    m.series("WEAKCLOSE", flat(60), [BASE_VOL] * 60)
    m.series("WEAKCLOSE", [212.0], [EP_VOL], strength=0.3, start=60)
    # THIN: traded value below Rs 50 cr (low price x volume)
    m.series("THIN", flat(60, 120.0) + [127.5], [200_000] * 60 + [2_000_000])
    # SMALLMOVE: only +3.5%
    m.series("SMALLMOVE", flat(60) + [207.0], [BASE_VOL] * 60 + [EP_VOL])
    # CHEAP: close below Rs 100
    m.series("CHEAP", flat(60, 80.0) + [85.0], [8_000_000] * 60 + [80_000_000])
    ev = run_all(m)
    new = set(ev.loc[ev["LABEL"] == config.STATUS_NEW, "SYMBOL"])
    assert new == {"GOOD"}


def test_persistent_and_sustained_counts_and_failure():
    days = weekdays(date(2026, 1, 5), 75)
    m = Market(days)
    closes = flat(60) + [212.0,          # NEW_EP (anchor 212, floor 200)
                         219.0,          # +3.3%, above anchor -> PERSISTENT 1
                         223.0,          # +1.8%, above anchor -> SUSTAINED 1
                         230.0,          # +3.1% -> PERSISTENT 2
                         225.0,          # down day, nothing
                         199.0,          # below pre-anchor close 200 -> FAILED
                         199.0, 199.0, 199.0, 199.0, 199.0, 199.0, 199.0, 199.0, 199.0]
    vols = [BASE_VOL] * 60 + [EP_VOL] + [BASE_VOL] * 14
    m.series("ABC", closes, vols)
    ev = run_all(m)
    got = [l for _, l in labels_for(ev, "ABC")]
    assert got == [config.STATUS_NEW, config.STATUS_PERSISTENT, config.STATUS_SUSTAINED,
                   config.STATUS_PERSISTENT, config.STATUS_FAILED]
    p = ev[(ev["SYMBOL"] == "ABC") & (ev["LABEL"] == config.STATUS_PERSISTENT)]
    assert list(p["PERSISTENT_COUNT"]) == [1, 2]


def test_persistent_needs_close_above_new_ep_close():
    days = weekdays(date(2026, 1, 5), 66)
    m = Market(days)
    # NEW_EP at 212, dip to 202, then +3.5% to 209 (still below 212) -> no Persistent
    m.series("DIP", flat(60) + [212.0, 202.0, 209.07, 209.0, 209.0, 209.0],
             [BASE_VOL] * 60 + [EP_VOL] + [BASE_VOL] * 5)
    ev = run_all(m)
    assert [l for _, l in labels_for(ev, "DIP")] == [config.STATUS_NEW]


def test_expiry_after_50_sessions_and_clock_restart():
    days = weekdays(date(2026, 1, 5), 60 + 1 + 30 + 52)
    m = Market(days)
    # QUIET: NEW_EP then flat above the floor -> EXPIRED exactly 50 sessions later
    m.series("QUIET", flat(60) + [212.0] + flat(82, 212.0), [BASE_VOL] * 60 + [EP_VOL] + [BASE_VOL] * 82)
    # RESTART: a Persistent 30 sessions in restarts the clock -> expires 50 sessions after it
    closes = flat(60) + [212.0] + flat(29, 212.0) + [220.0] + flat(52, 220.0)
    m.series("RESTART", closes, [BASE_VOL] * 60 + [EP_VOL] + [BASE_VOL] * 82)
    ev = run_all(m)
    sidx = SessionIndex(calendar.archived_sessions())

    q = labels_for(ev, "QUIET")
    assert [l for _, l in q] == [config.STATUS_NEW, config.STATUS_EXPIRED]
    assert sidx.between(q[0][0], q[1][0]) == config.EXPIRY_SESSIONS

    r = labels_for(ev, "RESTART")
    assert [l for _, l in r] == [config.STATUS_NEW, config.STATUS_PERSISTENT, config.STATUS_EXPIRED]
    assert sidx.between(r[1][0], r[2][0]) == config.EXPIRY_SESSIONS


def test_stock_can_fire_new_ep_again_after_failure():
    days = weekdays(date(2026, 1, 5), 130)
    m = Market(days)
    closes = flat(60) + [212.0, 195.0] + flat(58, 195.0) + [207.0] + flat(9, 207.0)
    vols = [BASE_VOL] * 60 + [EP_VOL] + [BASE_VOL] * 59 + [EP_VOL] + [BASE_VOL] * 9
    m.series("AGAIN", closes, vols)
    ev = run_all(m)
    assert [l for _, l in labels_for(ev, "AGAIN")] == [config.STATUS_NEW, config.STATUS_FAILED, config.STATUS_NEW]


def test_tracker_groups_returns_from_window_end_and_no_duplicates():
    days = weekdays(date(2026, 1, 5), 60 + 1 + 5 + 10 + 5)
    m = Market(days)
    closes = flat(60) + [212.0, 219.0, 226.0, 226.0, 226.0, 226.0] + flat(15, 248.6)
    m.series("TRK", closes, [BASE_VOL] * 60 + [EP_VOL] + [BASE_VOL] * 20)
    run_all(m)
    # re-processing the same dates must not duplicate anything
    sessions = calendar.archived_sessions()
    process_dates(sessions[-10:], panel=build_panel(sessions=None))
    t = tracker_mod.load_tracker()
    assert len(t) == 1
    row = t.iloc[0]
    assert row["5D__GROUP"] == config.GROUP_P2               # two Persistents inside 5 sessions
    # base = close at end of the 5D window (226), +5 sessions later = 248.6 -> +10%
    assert abs(row["5D__RETURN_5"] - 10.0) < 0.01
    assert abs(row["5D__EXCESS_RETURN_NIFTY500_5"] - 10.0) < 0.01   # flat benchmark


def test_results_lookup_offset_sign_and_cutoff():
    from src.enrichment import results_calendar as rc
    days = weekdays(date(2026, 3, 2), 20)
    for d in days:
        (config.RAW_BHAVCOPY_DIR / f"{d.isoformat()}.csv").write_text("x\n")
    known = calendar.archived_sessions()
    # filed after 15:30 on day 5 -> effective session is day 6
    ts = rc.parse_nse_datetime(f"{days[5].strftime('%d-%b-%Y')} 18:45")
    assert rc.effective_session(ts, True, known) == days[6]
    store = pd.DataFrame([{"SYMBOL": "XYZ", "RESULT_DATE": pd.Timestamp(days[6]), "RAW_TIMESTAMP": "",
                           "SOURCE": "filed", "FETCHED_ON": pd.Timestamp(days[6])}])
    lk = rc.ResultsLookup(store)
    assert lk.tag("XYZ", days[4]) == (days[6], -2)   # results still to come
    assert lk.tag("XYZ", days[9]) == (days[6], 3)    # results 3 sessions earlier
    assert lk.tag("XYZ", days[10]) == (None, None)   # outside +/-3


def test_parse_handles_nse_formats():
    from src.enrichment.results_calendar import parse_nse_datetime
    for s in ["14-Nov-2026 19:45", "14-Nov-2026 19:45:10", "14-Nov-2026", "2026-11-14", "14-11-2026"]:
        assert parse_nse_datetime(s).date() == date(2026, 11, 14), s
