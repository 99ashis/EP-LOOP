# Coverage lists (weekly upload)

Upload each research house's published coverage list here, about once a week.
File name:

    <HOUSE>_Coverage_List_YYYY-MM-DD.csv      e.g. JEFFERIES_Coverage_List_2026-12-27.csv

(YYYY_MM_DD, e.g. JEFFERIES_Coverage_List_2026_12_27.csv, also works.)

The date in the file name is the list's "as of" date. It is shown at the top of
the Coverage tab as "Jefferies Coverage list last refreshed". Keep older files:
each past date uses the list that applied on that date (dates before
the first list use the first list). The Coverage tab
currently reads the JEFFERIES files; other houses can be added later with
their own files (e.g. OTHERHOUSE_Coverage_List_2027-01-03.csv).

Columns (header row required; extra columns are ignored). Common names are
recognised: Company / company_name, Symbol / nse_symbol, Rating,
Price Target / target_price ("INR1,340" is fine). Dates are optional.

Symbols may be NSE symbols or other tickers (e.g. Bloomberg codes like HDFCB);
other tickers are translated with symbol_map.csv (alias,nse_symbol,company_name).
Symbols that still don't match NSE are listed as "not matched" at the top of the
tab: add a line to symbol_map.csv for them. Ratings: BUY/OUTPERFORM are treated
as Buy, SELL/UNDERPERFORM as Sell; RESTRICTED stocks are shown without flags.

| column           | example     | notes                                   |
|------------------|-------------|-----------------------------------------|
| nse_symbol       | GLENMARK    | NSE symbol, required                    |
| company_name     | Glenmark Pharmaceuticals |                            |
| rating           | BUY         | BUY / HOLD / SELL (or the house's terms)|
| target_price     | 1500        | ₹                                       |
| rating_date      | 2026-05-01  | YYYY-MM-DD                              |
| target_date      | 2026-05-01  | YYYY-MM-DD                              |
| last_report_date | 2026-07-20  | used for "no update for 90+ days"       |

This repository is public: anyone can open these files. Do not include analyst
names or anything not already public (the site never shows analyst names).

Optional upside band per rating, in % (blank = no limit):

    JEFFERIES_Rating_Bands.csv
    rating,min_upside_pct,max_upside_pct
    BUY,15,
    HOLD,-5,15
    SELL,,-5

After uploading, the next daily run picks the list up. To apply it to past dates
as well, run "Rebuild history (v2)".
