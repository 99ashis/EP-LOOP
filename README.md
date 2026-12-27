# EP Loop System — v2

Daily pipeline that reads NSE's bhavcopy, finds **Episodic Pivots** (big
moves on heavy volume), tracks what each one does next, and publishes the
results to a GitHub Pages site and a Telegram alert.

The full rules are in [`docs/METHODOLOGY.md`](docs/METHODOLOGY.md). In short:

| State | Rule |
|---|---|
| **NEW_EP** | Close ≥ +4%, volume ≥ 5× the 50-session median, close in the top 60% of the day's range, traded value > ₹50 cr, close > ₹100. Becomes the stock's anchor. |
| **PERSISTENT_EP** | While the anchor is live: close ≥ +3%, close > NEW_EP close, traded value > ₹20 cr. Restarts the 50-session clock. |
| **SUSTAINED_EP** | While the anchor is live: close +1% to < +3%, close > NEW_EP close, traded value > ₹10 cr. Doesn't restart the clock. |
| **FAILED** | Close below the pre-anchor close → anchor ends. |
| **EXPIRED** | 50 sessions with no PERSISTENT_EP → anchor ends. |

Tags on NEW_EP and PERSISTENT_EP: results within ±3 sessions, RS30 / RS60
vs Nifty 500 and above/below the 20/50/100 DMA (as of the day before).

## Repo layout

```
src/
  config.py                 every threshold (start here to tune)
  run_daily.py              daily entry point — catches up on every missed session
  pipeline.py               shared processing (daily run + history rebuild)
  data/
    bhavcopy_downloader.py  NSE CM-UDiFF download + parse
    calendar.py             trading calendar (archive + data/nse_holidays.csv)
    price_store.py          price panel from the raw archive, split/bonus adjusted
    benchmarks.py           Nifty 500 / MIDSML 400 closes
  ep/
    engine.py               the v2 rules (NEW / PERSISTENT / SUSTAINED / FAILED / EXPIRED)
    features.py             RS30/RS60, DMAs, median volume, 52-week high
    state_store.py          live anchors, one snapshot per day
  enrichment/
    results_calendar.py     NSE results dates (stored) + ±3-session tagging
  efficacy/
    events_log.py           every labelled day
    tracker.py              one row per NEW_EP: groups per window, returns from window end
    track_record.py         Track Record stats
    audit.py                per-stock Audit view
  report/
    json_report.py          site data (Today's Episodic Pivot, Active EPs, RS Leaders)
    text_report.py          daily text report
  research/trigger.py       research queue rules
  notify/telegram_sender.py
scripts/
  rebuild_history.py        rebuild every output from the raw archive
data/
  raw_bhavcopy/             one CSV per trading day — the permanent archive
  nse_holidays.csv          NSE trading holidays (update every December)
  benchmarks/               index closes
  results/                  results calendar
  ep_state/  ep_output/  efficacy/  research_queue/
docs/                       GitHub Pages site + METHODOLOGY.md
tests/                      offline tests on synthetic bhavcopy files
```

## Running it

```bash
pip install -r requirements.txt
python -m src.run_daily                      # catch up to today
python -m src.run_daily --date 2026-12-04    # catch up to a given date
python -m scripts.rebuild_history            # rebuild all outputs from the archive
python -m scripts.rebuild_history --download-missing   # fetch missing days + index closes first
python -m pytest -q
```

GitHub Actions:
* **EP Daily Loop** runs every weekday at ~6:30 pm and again at ~10:00 pm
  IST. Each run processes every trading session since the last one it
  finished, so a late NSE file is picked up by the next run.
* **Rebuild history (v2)** (manual) downloads any missing bhavcopy days
  and index closes, then rebuilds everything. Run it once after merging v2.

## Maintenance

* **Holiday list:** add next year's NSE holidays to `data/nse_holidays.csv`
  each December. Without it, the daily run can't tell a holiday from a file
  NSE hasn't published yet (it logs a warning and carries on).
* **Rule changes:** edit `src/config.py`, then run *Rebuild history (v2)*.

## v1 → v2

v2 replaces v1 entirely: no RETRO_NEW_EP promotion, no fixed 50-session
anchors, no repeating Fizzle labels, no 9-bucket Track Record, and no
Supabase backend (it was tied to the v1 schema). The v1 code is in git
history.
