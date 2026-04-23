# Amazon Market Survey Tracker

A lightweight, open-source toolkit to track monthly Amazon market data — volumes, prices, rankings — across any product category and country.

Built around a clean **SQLite** schema and a set of **Python scripts** that replace a manual Access/VBA workflow. Designed to be extended: adding a new product category is a matter of adding one `ProductSpec_*` table and a few CSV rows.

---

## Features

- **Generic schema** — works for cameras, NVRs, doorbells, robot vacuums, or any Amazon product category
- **Kit-aware analytics** — tracks products sold standalone vs. bundled in kits, with price share allocation per component
- **Jungle Scout import** — parses JS CSV exports directly into the database (multi-file, multi-country)
- **Staging pipeline** — unknown ASINs land in a review queue rather than being silently dropped
- **Power BI ready** — denormalized `BI_*` tables for direct dashboard connection
- **Pure Python + SQLite** — no server, no ORM, no dependencies beyond the standard library

---

## Project Structure

```
amazon-market-survey-tracker/
│
├── schema.sql                  # Full SQLite schema (15 tables)
│
├── scripts/
│   ├── inject_sample.py        # Initialize DB and load sample data
│   ├── import_jungle_scout.py  # Import a Jungle Scout CSV export
│   └── populate_bi.py          # Refresh BI reporting tables
│
├── data/
│   └── sample/                 # Demo dataset (10 CSV files, 3 months × 3 countries)
│       ├── brand.csv
│       ├── product_category.csv
│       ├── product.csv
│       ├── productspec_camera.csv
│       ├── productspec_nvr.csv
│       ├── kit.csv
│       ├── kit_component.csv
│       ├── identifier.csv
│       ├── survey.csv
│       └── line_survey.csv
│
└── README.md
```

---

## Schema Overview

```
┌─────────────────────────────────────────────────────────────────┐
│  Reference          Product                  Market             │
│  ─────────          ───────                  ──────             │
│  Brand         ──►  Product  ──►  ProductSpec_Camera            │
│  ProductCategory──► Product  ──►  ProductSpec_NVR               │
│                     Product  ──►  ProductSpec_*  (extensible)   │
│                                                                 │
│                     Kit      ──►  KitComponent ──► Product      │
│                                                                 │
│                     Identifier (ASIN × country, XOR constraint) │
│                       └─► Product  OR  Kit                      │
│                                                                 │
│                     Survey ──► LineSurvey                       │
│                                 └─► Product  OR  Kit (XOR)      │
│                                                                 │
│  Pipeline           Power BI                                    │
│  ────────           ────────                                    │
│  StagingImport      BI_Dim_Date_Tbl                             │
│  StagingArchive     BI_Dim_Product_Tbl                          │
│                     BI_Fact_MarketMonthly_Tbl                   │
└─────────────────────────────────────────────────────────────────┘
```

**Key design rules enforced by the schema:**
- A `LineSurvey` row references *either* a `Product` *or* a `Kit` — never both, never neither (`CHECK` constraint)
- The same XOR rule applies to the `Identifier` table
- `KitComponent.priceShare` is `NOT NULL`; the sum per kit must equal 100% (enforced at application level)
- Kits can only contain `Product` entries — no nested kits

---

## Getting Started

### Requirements

- Python 3.9+
- No third-party packages required

### 1. Initialize the database with sample data

```bash
python scripts/inject_sample.py
```

This creates `market_survey.db` and loads the demo dataset:
- 5 brands, 3 product categories, 10 products
- 2 kits (NVR + 4 cameras each)
- 13 ASIN identifiers across FR, DE, IT
- 9 surveys (3 months × 3 countries) with 33 market lines

Output:
```
[init]  Schema applied from schema.sql
[load]  Brand                        5 rows
[load]  ProductCategory              3 rows
[load]  Product                     10 rows
...
[done]  87 rows inserted into market_survey.db

[check] priceShare sums to 100% for all kits ✓
[check] Identifier XOR constraint satisfied ✓
[check] LineSurvey XOR constraint satisfied ✓
```

### 2. Import a Jungle Scout CSV export

> ⚠️ Jungle Scout CSV exports require an active **Jungle Scout subscription** ([junglescout.com](https://www.junglescout.com)). The sample data in `data/sample/` is provided as a substitute for users who do not have an account.

```bash
python scripts/import_jungle_scout.py --survey 8 --rate 1.0 exports/2026_APR_DE.csv
```

Multi-file import (one survey, multiple files):
```bash
python scripts/import_jungle_scout.py --survey 8 --rate 1.0 \
    exports/2026_APR_DE_CAMERAS.csv \
    exports/2026_APR_DE_NVR.csv
```

| Argument | Description |
|---|---|
| `--survey` | `idSurvey` to attach lines to (must already exist in `Survey` table) |
| `--rate` | Exchange rate: local currency → reference currency (default: `1.0`) |
| `files...` | One or more Jungle Scout CSV export files |

Output:
```
[info]  Survey #8 | DE | 2026-04-01 | rate=1.0

[file]  2026_APR_DE_CAMERAS.csv
        added=12  duplicates=2  unknown→staging=38  skipped=5

── Summary ──────────────────────────────────────
  Lines added to LineSurvey  : 12
  Duplicates skipped         : 2
  Unknown → StagingImport    : 38
  Rows skipped (bad data)    : 5
─────────────────────────────────────────────────

[next]  Review 38 unknown ASIN(s) in StagingImport table.
```

### 3. Refresh the Power BI tables

After each import, populate the three `BI_*` tables:

```bash
python scripts/populate_bi.py
```

Output:
```
[populate] Refreshing BI tables...

[done] BI_Dim_Date_Tbl             3 rows
[done] BI_Dim_Product_Tbl         10 rows
[done] BI_Fact_MarketMonthly_Tbl  39 rows

[ok] All BI tables refreshed.
```

Run this script after every monthly import to keep Power BI up to date.

---

## Import Pipeline

```
Jungle Scout CSV
      │
      ▼
  parse_money()          Strips €/£/$, handles thousands separators,
  validate ASIN          normalises decimal comma/dot
      │
      ├─► ASIN known as Product? ──► INSERT INTO LineSurvey (idProduct)
      │
      ├─► ASIN known as Kit?     ──► INSERT INTO LineSurvey (idKit)
      │
      └─► Unknown ASIN           ──► INSERT INTO StagingImport (status=PENDING)
                                      └─► manual review → promote to Product/Kit
                                              or mark KO
```

**Rows are skipped silently when:**
- ASIN does not match Amazon format (`B` + 9 alphanumeric characters)
- Monthly volume = 0 or missing
- Price = 0 and cannot be recalculated from revenue ÷ volume

**Duplicate detection:** a line already exists in `LineSurvey` for the same `(idSurvey, idProduct/idKit, volume30j)` combination.

---

## Power BI Dashboard

### DAX measure

Create this measure in Power BI before building the visuals:

```dax
TAM = SUM( BI_Fact_MarketMonthly_Tbl[monthlyTurnover] )
```

### Sample visuals

> 📸 Screenshots are stored in `docs/images/`. Replace the placeholders below with your own captures after connecting Power BI to `market_survey.db`.

**1. Total Addressable Market**

![TAM card](docs/images/TAM.png)
*KPI card showing the total estimated market value across all surveyed countries and months.*

---

**2. Market trend over time**

![TAM by month and country](docs/images/TAM_Month_Country.png)
*Stacked bar chart — TAM per month, broken down by country. Shows market growth and seasonal patterns.*

---

**3. Brand and category mix**

![TAM by brand and category](docs/images/TAM_BRAND_Category.png)
*Side-by-side stacked bar charts — TAM by `brandName` and by `categoryName`. Reveals market share per brand and product mix.*

---

**4. Standalone vs. kit sales**

![Standalone vs kit donut](docs/images/Standalone_Kit.png)
*Donut chart — TAM split between standalone products and kit bundles (`isSoldAsKit`). This breakdown is a direct benefit of the kit decomposition model.*

---

**5. Technology segmentation**

![Network type and power type](docs/images/Technologies.png)
*Donut charts — TAM by `networkType` (WiFi 2.4 / Dual / Ethernet / Cellular...) and by `powerType` (Battery / PoE / Solar / DC). Shows technology trends across the market.*

---

**6. Volume vs. unit price positioning**

![Volume vs price scatter](docs/images/Product_Positioning.png)
*Scatter plot — monthly volume vs. unit price per product. Reveals premium vs. volume segments at a glance.*

---

**7. Geographic distribution**

![TAM by country map](docs/images/Map.png)
*European map — TAM per country. Shows which markets drive the most volume.*

---

## Analytical Queries

```sql
-- Total volume across all products and countries
SELECT SUM(volume30j) FROM LineSurvey;

-- Standalone vs. kit split
SELECT
    SUM(CASE WHEN idProduct IS NOT NULL THEN volume30j ELSE 0 END) AS standalone,
    SUM(CASE WHEN idKit     IS NOT NULL THEN volume30j ELSE 0 END) AS in_kit
FROM LineSurvey;

-- Volume by country and month
SELECT s.country, SUBSTR(s.surveyDate, 1, 7) AS month, SUM(ls.volume30j) AS units
FROM LineSurvey AS ls
JOIN Survey AS s ON ls.idSurvey = s.idSurvey
GROUP BY s.country, month
ORDER BY month, s.country;

-- Revenue estimate per product (standalone only)
SELECT p.name, s.country, SUM(ls.volume30j * ls.refPrice) AS revenue
FROM LineSurvey AS ls
JOIN Product AS p ON ls.idProduct = p.idProduct
JOIN Survey  AS s ON ls.idSurvey  = s.idSurvey
WHERE ls.idProduct IS NOT NULL
GROUP BY p.idProduct, s.country;

-- Decompose kit volume to individual products
SELECT p.name, SUM(ls.volume30j * kc.quantity) AS units_via_kit
FROM LineSurvey  AS ls
JOIN KitComponent AS kc ON ls.idKit     = kc.idKit
JOIN Product      AS p  ON kc.idProduct = p.idProduct
WHERE ls.idKit IS NOT NULL
GROUP BY p.idProduct;
```

---

## Adding a New Product Category

1. Add a row to `ProductCategory`:
```sql
INSERT INTO ProductCategory (label, description)
VALUES ('Robot Vacuum', 'Robotic vacuum cleaner');
```

2. Create a spec table:
```sql
CREATE TABLE ProductSpec_RobotVacuum (
    idProduct       INTEGER PRIMARY KEY REFERENCES Product(idProduct) ON DELETE CASCADE,
    suctionPa       INTEGER,
    batteryMinutes  INTEGER,
    mappingTech     TEXT,
    selfEmptying    INTEGER DEFAULT 0,
    notes           TEXT
);
```

3. Add products and their ASINs — the rest of the pipeline (import, analytics, Power BI) works unchanged.

---

## Power BI Connection

SQLite is a local file — there is no server, no user account, no password.
Connecting Power BI requires a free ODBC driver.

### Step 1 — Install the SQLite ODBC driver (once)

Download and run **sqliteodbc_w64.exe** (64-bit) from:
[http://www.ch-werner.de/sqliteodbc/](http://www.ch-werner.de/sqliteodbc/)

> ⚠️ Power BI Desktop is a 64-bit application — the 64-bit driver is required.
> You can verify the installation in the Windows ODBC manager:
> `Win + R` → `odbcad32` → tab **Drivers** → `SQLite3 ODBC Driver` should appear.

### Step 2 — Connect from Power BI Desktop

1. **Home → Get Data → ODBC**
2. Select **None (Enter connection string)**
3. Enter the following connection string (adjust the path to your `.db` file):
```
Driver={SQLite3 ODBC Driver};Database=C:\path	o\AMZ Market Survey Tracker\market_survey.db
```
4. When prompted for credentials, enter:
   - Username: `root` (or any value — SQLite ignores it)
   - Password: *(leave empty)*
5. Click **Connect**

### Step 3 — Load tables

In Power BI, **only load the three `BI_*` tables** — they are pre-aggregated and denormalized specifically for reporting. The other tables are for data management and import pipeline only.

| Table | Role |
|---|---|
| `BI_Dim_Date_Tbl` | Date dimension (year, month, quarter...) |
| `BI_Dim_Product_Tbl` | Product dimension (name, brand, category) |
| `BI_Fact_MarketMonthly_Tbl` | Monthly market facts (volume, price, revenue) |

### Step 4 — Define relationships in the model view

Key relationships to set manually if not auto-detected:

```
LineSurvey.idSurvey     → Survey.idSurvey
LineSurvey.idProduct    → Product.idProduct
LineSurvey.idKit        → Kit.idKit
Product.idBrand         → Brand.idBrand
KitComponent.idKit      → Kit.idKit
KitComponent.idProduct  → Product.idProduct
```

### Notes

- `kitContainsHub` is set to `1` only when a kit contains a product whose `ProductCategory.label` is exactly `Base Station` — follow this convention when creating hub/NVR categories
- When selecting tables, ignore **`sqlite_sequence`** — it is an internal SQLite table tracking auto-increment counters and contains no business data
- The `isSoldAsKit` flag in `BI_Fact_MarketMonthly_Tbl` enables direct slicer filtering on kit vs. standalone sales
- SQLite has no live push — refresh manually in Power BI after each monthly import
- The `.db` file can be on a shared network drive for team access

---

## Staging Review Workflow

After each Jungle Scout import, unknown ASINs land in `StagingImport` with `status = PENDING`.
These rows require a manual review to decide what to do with each one.

### The 4 decisions

**1. KNOWN — Product already exists under a different ASIN**

The product is already in the database but was listed under a different ASIN (e.g. a country variant).

→ Add the new ASIN to `Identifier` for that product, then promote the line to `LineSurvey`.

**2. NEW — Product does not exist yet**

The product is in scope and needs to be created.

→ Create a row in `Product` (and the matching `ProductSpec_*` table), register the ASIN in `Identifier`, then promote the line to `LineSurvey`. Product specs must be filled in manually.

**3. ARCHIVE — Keep for out-of-scope analysis**

The product is not tracked but its market data is useful for scope analysis (e.g. a competitor category).

→ Move the row to `StagingArchive`. It will not appear in `LineSurvey` or Power BI reports but remains available for hors-scope analysis.

**4. DELETE — Irrelevant product**

The product does not belong to the tracked market at all (e.g. a DVR appearing in NVR search results).

→ Delete the row from `StagingImport`.

### Workflow summary

```
StagingImport (status=PENDING)
      │
      ├─► KNOWN   → Identifier + LineSurvey  → remove from StagingImport
      ├─► NEW     → Product + ProductSpec_*
      │             + Identifier + LineSurvey → remove from StagingImport
      ├─► ARCHIVE → StagingArchive            → remove from StagingImport
      └─► DELETE  → discard                  → remove from StagingImport
```

---

## Roadmap

The following features are documented but not yet implemented.

**`process_staging.py` — Staging review automation**

A script to execute staging decisions in bulk after manual review.
Proposed approach: add two columns to `StagingImport`:
- `decision TEXT` — one of `KNOWN / NEW / ARCHIVE / DELETE`
- `linkedProductId INTEGER` — filled for `KNOWN` and `NEW` decisions

The script would read all rows with a non-null `decision` and execute the
corresponding database operations automatically, reducing manual SQL work.

~~**`populate_bi.py` — Populate BI reporting tables**~~ ✅ implemented

~~A script to refresh `BI_Dim_Date_Tbl`, `BI_Dim_Product_Tbl` and
`BI_Fact_MarketMonthly_Tbl` from the core tables after each monthly import,
so Power BI always reflects the latest data with a single command.~~

---

## Contributing

Contributions are welcome — whether it's a new `ProductSpec_*` table, an improved parser, or a bug fix.

1. Fork the repo
2. Create a branch: `git checkout -b feat/my-improvement`
3. Commit with conventional prefixes: `feat:`, `fix:`, `docs:`
4. Open a pull request

Please include at least a minimal test or sample CSV demonstrating your change.

---

## License

MIT — free to use, adapt, and redistribute.
