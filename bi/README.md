# BI extracts

The same decisions the dashboard shows, shaped so a BI tool can chart them. Five flat tables,
one row per thing a chart needs, no nesting.

| File | Rows | What one row is |
|---|---:|---|
| `baskets.csv` | 419 | one order line that was shippable before the humidity event, with its verdict |
| `holds.csv` | 21 | one lot put on quality hold (all of them — the receipt caps its list at 20) |
| `bottlenecks.csv` | 3 | one component whose shortage blocks baskets after the event |
| `policy.csv` | 3 | one shelf-life window (0 / 21 / 35 days) and what it would let ship |
| `kpis.csv` | 16 | one metric, for number tiles |

`meta.json` records the `asOf` date, the rule version and the event parameters, so a chart can
be traced back to the run that produced it.

## Where the numbers come from

Not from a spreadsheet someone typed. `GET /bi?asOf=2026-12-11` computes them inside IRIS with
the same kernel that answers `/trace` and `/receipt` (Embedded Python in the `SC` namespace), and
`tools/make_bi_csv.py` writes them out:

```
./run_all.sh                      # stack up, 11 checks green
python3 tools/make_bi_csv.py      # -> bi/*.csv
```

Re-run it after any rule change and the CSVs move with the engine; nothing is hand-maintained.

## Tableau Public

Tableau Public Desktop is free and is the only Tableau edition that runs on macOS without a
licence. It connects to **files, not databases**, which is why the extract step above exists —
the connection is IRIS → REST → CSV, reproducible with one command, rather than a typed-in table.

1. Install Tableau Public Desktop for Mac, create the free account (the workbook is public).
2. `Text file` → `bi/baskets.csv`, then drag `bi/holds.csv`, `bi/bottlenecks.csv`,
   `bi/policy.csv` and `bi/kpis.csv` onto the canvas as separate sources.

### Sheets

**1. The verdict split** — `baskets`
Rows `verdict`, Columns `COUNTD(line)`. Colour by `verdict`. This is the 243 / 123 / 53 split:
ship as-is, recovered by swapping a lot, held with the store notified.

**2. Which category got hit** — `baskets`
Columns `COUNTD(line)`, Rows `category`, colour `verdict`, bars stacked. Answers "is this a candy
problem or a cookies problem" at a glance.

**3. Where the lost value sits** — `baskets`, filter `value_lost > 0`
Text/treemap: `product_name` sized by `SUM(value_lost)`. The 26 baskets that dropped out, by name
and by money, instead of one aggregate number.

**4. Bottleneck parts** — `bottlenecks`
Rows `part_name`, Columns `baskets_blocked`, sorted descending, `category` on colour. Gingerbread
cookies, candy canes, chocolate santas — the three parts that decide the answer.

**5. The price of the shelf-life rule** — `policy`
Columns `window_days` (dimension, continuous), Rows `packable` and `value_packable` on a dual axis.
The loosest policy ships 542 baskets, the strictest 343; the gap is what the 21-day rule buys.

**6. Hold risk** — `holds`
Columns `remaining_days`, Rows `units`, detail `part_name`, size `units`, colour `category`.
Every held lot is inside the shelf-life window: the x axis says how close to the edge it is.

### Dashboard

Top row: four number tiles from `kpis.csv` — `packable_after` (393), `baskets_lost` (26),
`value_lost` ($2,692.80), `units_on_hold` (28,561). Then sheet 1 and 4 side by side, sheet 5
underneath. Title: *StormTrace — one humidity event, 419 baskets, three decisions*.

### Publishing

`File → Save to Tableau Public` names the workbook and uploads it. Take the URL from the browser,
then paste it into the Open Exchange listing (`Edit → BI` link) and into the Technology Bonuses
table in the README, so the claim points at a live dashboard rather than a screenshot.

## Current build state

- **Done:** the five extract CSVs are committed in `bi/` (regenerated from the live `/bi` endpoint);
  `baskets.csv` has been connected in Tableau Public and reads as 14 fields / 419 rows.
- **Remainder, finished in the Tableau Desktop window** (the automation session lost the desktop
  input channel for the main window, so these steps are run by hand):
  1. `File → Save As` first, so the workbook is not lost on close.
  2. Drag `holds.csv`, `bottlenecks.csv`, `policy.csv`, `kpis.csv` onto the source canvas as
     separate sources; follow the six sheets and the dashboard layout above.
  3. `File → Save to Tableau Public`, sign in to the free account, copy the public URL.
  4. Backfill the URL into the Open Exchange edit page and the `Business Intelligence
     Visualization` row of the README Bonus Table, then mark that row `+`.
- Until step 4 lands a public URL, the BI bonus is **not claimed**; a screenshot alone does not
  satisfy the contest rule.
