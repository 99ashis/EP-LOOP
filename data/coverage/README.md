# Coverage list (weekly upload)

Upload the firm's published coverage list here, about once a week:

    data/coverage/coverage_list_YYYY-MM-DD.csv

The date in the file name is the list's "as of" date. It is shown at the top of
the Coverage tab as "Coverage list last refreshed". Keep older files: each past
date uses the list that applied on that date.

Columns (header row required; extra columns are ignored):

| column           | example     | notes                                   |
|------------------|-------------|-----------------------------------------|
| nse_symbol       | GLENMARK    | NSE symbol, required                    |
| company_name     | Glenmark Pharmaceuticals |                            |
| rating           | BUY         | BUY / HOLD / SELL (or the firm's terms) |
| target_price     | 1500        | ₹                                       |
| rating_date      | 2026-05-01  | YYYY-MM-DD                              |
| target_date      | 2026-05-01  | YYYY-MM-DD                              |
| last_report_date | 2026-07-20  | used for "no update for 90+ days"       |

Analyst names may be in the file but are never shown on the site.

Optional `rating_bands.csv` (upside band per rating, in %; blank = no limit):

    rating,min_upside_pct,max_upside_pct
    BUY,15,
    HOLD,-5,15
    SELL,,-5

After uploading, the next daily run picks the list up. To apply it to past dates
as well, run "Rebuild history (v2)".
