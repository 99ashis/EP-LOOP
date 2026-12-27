---
title: EP Loop — Methodology (v2)
---

# EP Loop — Methodology (v2)

EP Loop scans every NSE equity (EQ series) after each trading day, using
NSE's official bhavcopy, and tracks **Episodic Pivots** — big price moves on
unusually heavy volume — and what happens after them.

This is version 2 of the rules (agreed 5 Dec 2026). It replaces version 1
in full.

## 1. NEW EP — what triggers it

A stock with no live NEW EP fires a **NEW EP** when **all five** hold on
the same day:

| # | Condition | Rule |
|---|---|---|
| 1 | Price move | Close ≥ **+4%** vs the previous close |
| 2 | Volume | ≥ **5×** the **median** volume of the previous 50 sessions |
| 3 | Close strength | Close in the **top 60%** of the day's high–low range |
| 4 | Liquidity | Traded value that day > **₹50 crore** |
| 5 | Minimum price | Close > **₹100** |

The NEW EP becomes the stock's **anchor**:
* **Anchor price** = the NEW EP close (never re-based).
* **Floor** = the pre-anchor close (the close on the session before the NEW EP).

## 2. What ends a NEW EP

Whichever comes first:

| Exit | Rule |
|---|---|
| **Failed** | Any session **closes below the pre-anchor close** |
| **Expired** | **50 sessions** pass with **no Persistent EP**. The count **restarts at every Persistent EP** |

Once a NEW EP ends, the stock can fire a fresh NEW EP straight away. While
it is live, it cannot. Failed and Expired are recorded but not shown on
the site.

## 3. Persistent EP

Only while the stock's NEW EP is live. All must hold:

| Condition | Rule |
|---|---|
| Price move | Close ≥ **+3%** vs the previous close |
| Price level | Close > the **NEW EP close** |
| Volume | No check |
| Liquidity | Traded value that day > **₹20 crore** |

A move that meets the full NEW EP rules while the stock is already
anchored also counts as a Persistent EP (shown as *NEW-EP strength*).
Persistent EPs can fire on any number of days, consecutive days included,
and are counted 1, 2, 3 … against their NEW EP. **Each one restarts the
50-session count.**

## 4. Sustained EP

Only while the stock's NEW EP is live. All must hold:

| Condition | Rule |
|---|---|
| Daily move | Close ≥ **+1%** and < **+3%** vs the previous close |
| Price level | Close > the **NEW EP close** |
| Volume | No check |
| Liquidity | Traded value that day > **₹10 crore** |

Sustained EPs are counted 1, 2, 3 … against their NEW EP. They **do not**
restart the 50-session count.

## 5. Tags

On every **NEW EP** and **Persistent EP**, calculated fresh each time:

| Tag | Definition |
|---|---|
| **Results** | Results announced within **±3 trading sessions** of the EP, with the offset (negative = results still to come). Results filed after 15:30 count from the next session. |
| **RS30 / RS60 vs Nifty 500** | Stock's 30 / 60-session return minus Nifty 500's over the same sessions (% points), as of the **day before** the EP |
| **20 / 50 / 100 DMA** | Close above (▲) or below (▼) each simple moving average, as of the **day before** the EP |

Sustained EPs carry a lighter set: count, sessions since the NEW EP, and %
above the NEW EP close.

## 6. Site tabs

* **Today's Episodic Pivot** — each day's NEW, Persistent and Sustained EPs with tags (pick any date on the calendar).
* **Active EPs** — pick a day to see every NEW EP still live at that
  close: Persistent and Sustained counts, sessions since the NEW EP, %
  vs the NEW EP close, sessions left before Expired, and RS30 / RS60 / DMA
  both at the NEW EP and on that day.
* **RS Leaders** — pick a day to see every stock with close > ₹100,
  **RS30 or RS60 vs Nifty 500 above +20%**, and 50-day average traded
  value above ₹30 crore. A dot marks stocks with an active EP. **Liquidity
  trend** = 50-day average traded value now vs 60 sessions ago (above 1× =
  turnover rising; blank if the stock lacks that history).
* **Track Record** — see below.
* **Audit** — every NEW EP a stock has had, with the numbers behind it.

## 7. Track Record

For each NEW EP and each window of **5, 10, 15 and 20 sessions** after it,
the NEW EP is put in one group:

| Group | Meaning |
|---|---|
| NEW only | No Persistent EP inside the window |
| Persistent ×1 / ×2 / ×3+ | 1, 2, or 3 or more Persistent EPs inside the window |
| Failed in window | Closed below the pre-anchor close inside the window |

Returns are measured at **+5, +10, +20 and +30 sessions from the end of
the window** — the first day the group is actually known — so there is no
look-ahead. Excess return = stock return − benchmark return (Nifty 500 and
NIFTY MIDSML 400) over the same sessions. Sustained EPs can occur inside
any group; they don't define one.

## 8. Data handling

* **Prices:** NSE CM-UDiFF bhavcopy, EQ series. The raw daily files in
  `data/raw_bhavcopy/` are the permanent archive; everything else is
  rebuilt from them.
* **Corporate actions:** splits, bonuses and rights are detected from
  NSE's own previous-close field, and earlier prices are back-adjusted, so
  RS, DMAs and returns aren't distorted. Day-of rules (the +4% move, ₹100
  floor, traded value) use the raw prices.
* **Missing days:** the daily run processes every trading session since
  the last one it finished, using NSE's holiday list
  (`data/nse_holidays.csv`). A day NSE hasn't published yet is retried by
  the next run instead of being skipped. Update the holiday list each
  December for the following year.
* **Index history** starts on 20 Aug 2026. RS tags and excess returns
  before mid-November 2026 fill in once the index history is backfilled
  (Actions → *Rebuild history (v2)*).
* **Results dates** come from NSE's board-meeting calendar and filed
  results, collected daily from December 2026 (plus dates carried over from
  v1's October–November tags).

## Coverage tab

One tab, two sections. The top of the tab shows the date of the latest coverage
list ("Coverage list last refreshed"). The list is uploaded weekly as
`data/coverage/JEFFERIES_Coverage_List_YYYY-MM-DD.csv` (one set of files per
research house; see `data/coverage/README.md`);
each date uses the list in force on that date (dates before the first list use the first list). Analyst names are never shown.

**Coverage Review** (covered stocks; needs the list). Flags describe market data
only and are not a view on the rating:
- P1: upside outside the rating's band (if `JEFFERIES_Rating_Bands.csv` is present) ·
  price at/through target · NEW EP or EP failed today · day move of ±10% or more
- P2: Sell-rated stock is an RS Leader or had a Persistent EP today ·
  Buy-rated stock with RS60 below −20% · results within the next 5 sessions
- P3: no update for 90+ days while the price moved ±25% since the last report

**Potential Coverage** (stocks not in the list). All four must hold:
1. RS30 and RS60 vs Nifty 500 both above +20%
2. 50-day average traded value higher than 60 sessions ago
3. 50-day average traded value ≥ ₹60 cr (and close > ₹100)
4. active EP with 2+ EP events (NEW EP or Persistent) in the last 60 sessions

Ranked by RS60. "NEW" = first on the list within 5 sessions; ◆ = 3+ candidates
in the same NSE industry.
