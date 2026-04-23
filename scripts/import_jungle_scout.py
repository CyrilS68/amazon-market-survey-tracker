"""
import_jungle_scout.py
----------------------
Import a Jungle Scout CSV export into the market survey database.
Ports the VBA modImportJS logic to Python.

Usage:
    python scripts/import_jungle_scout.py --survey 8 --rate 1.0 file1.csv [file2.csv ...]

Arguments:
    --survey  INT     idSurvey to attach imported lines to (must exist in Survey table)
    --rate    FLOAT   Exchange rate: local currency → reference currency (default: 1.0)
    CSV files         One or more Jungle Scout export files

Behaviour (mirrors VBA logic):
    - Rows where ASIN does not match Amazon format (B + 9 alphanumeric) are skipped.
    - Rows with volume <= 0 or price <= 0 are skipped.
    - If price is invalid but volume > 0 and revenue > 0, price is recalculated as revenue / volume.
    - Known ASINs (in Identifier table) → inserted into LineSurvey (with dedup check).
    - Unknown ASINs → inserted into StagingImport with status PENDING for manual review.
    - Duplicate lines (same survey + product/kit + volume) are counted but not re-inserted.
"""

import argparse
import csv
import io
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────────────────────
ROOT    = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "market_survey.db"

# ── ASIN validation (Amazon format: B + 9 alphanumeric chars) ─────────────────
ASIN_RE = re.compile(r"^B[A-Z0-9]{9}$", re.IGNORECASE)


# ── Money parser (mirrors VBA ParseMoneyString) ───────────────────────────────
def parse_money(raw: str) -> float:
    """
    Parse a money string from Jungle Scout CSV to float.
    Handles: currency symbols (€ £ $), thousands separators (,  .),
    non-breaking spaces (NBSP, narrow NBSP), decimal comma or dot.

    Examples:
        "€169.99"     → 169.99
        "€217,077"    → 217077.0   (thousands comma)
        "€1,299.00"   → 1299.0
        "0,39 kg"     → 0.0        (not a money value → 0)
    """
    t = raw
    # Remove currency symbols and special spaces
    for ch in ["€", "£", "$", "\u00a0", "\u202f"]:
        t = t.replace(ch, "")
    t = t.strip()

    if not t:
        return 0.0

    # Detect thousands vs decimal separator
    last_comma = t.rfind(",")
    last_dot   = t.rfind(".")

    if last_comma > last_dot:
        # Comma is the decimal separator  e.g. "1.299,99" or "0,39"
        t = t.replace(".", "")   # remove thousands dots
        t = t.replace(",", ".")  # normalise decimal
    else:
        # Dot is the decimal separator  e.g. "1,299.99" or "169.99"
        t = t.replace(",", "")   # remove thousands commas

    # Keep only digits, dot, minus
    cleaned = re.sub(r"[^\d.\-]", "", t)
    if not cleaned:
        return 0.0

    try:
        return float(cleaned)
    except ValueError:
        return 0.0


# ── CSV reader (handles Jungle Scout hybrid format) ───────────────────────────
def read_js_csv(filepath: Path) -> list[dict]:
    """
    Read a Jungle Scout CSV export and return a list of product row dicts.

    The format has:
        Col 0 : meta info (export time, Avg…, or empty)
        Col 1 : empty
        Col 2 : ASIN
        Col 3 : Product Name
        Col 4 : Brand
        Col 5 : Price
        Col 6 : Monthly Units Sold
        Col 7 : Daily Units Sold
        Col 8 : Monthly Revenue
        Col 9 : Date First Available
        Col 10: Net Revenue
        Col 11: Star Rating
        Col 12: Reviews
        Col 13: Amazon Fees
        Col 14: BSR
        Col 15: LQS
        Col 16: Fulfillment
        Col 17: No. of Sellers
        Col 18: Category
        Col 19: Product Tier
        Col 20: Dimensions
        Col 21: Weight
        Col 22: Link
        ...

    Rows where col[2] is not a valid ASIN are silently skipped
    (header row, aggregate stat rows, empty rows).
    """
    rows = []
    with open(filepath, encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        for line in reader:
            if len(line) < 9:
                continue
            asin = line[2].strip()
            if not ASIN_RE.match(asin):
                continue  # skip header, stat rows, empty rows
            rows.append({
                "ASIN":          asin,
                "productName":   _clean(line[3]),
                "brand":         _clean(line[4]),
                "priceRaw":      line[5].strip(),
                "volume30jRaw":  line[6].strip(),
                "revenueRaw":    line[8].strip(),
                "starRating":    line[11].strip() if len(line) > 11 else "",
                "reviews":       line[12].strip() if len(line) > 12 else "",
                "bsr":           line[14].strip() if len(line) > 14 else "",
                "fulfillment":   line[16].strip() if len(line) > 16 else "",
                "productTier":   line[19].strip() if len(line) > 19 else "",
                "dimensions":    line[20].strip() if len(line) > 20 else "",
                "weight":        line[21].strip() if len(line) > 21 else "",
                "amazonLink":    line[22].strip() if len(line) > 22 else "",
            })
    return rows


def _clean(s: str) -> str:
    """Remove non-breaking spaces, tabs; strip whitespace."""
    return s.replace("\u00a0", "").replace("\u202f", "").replace("\t", " ").strip()


# ── ASIN lookup ───────────────────────────────────────────────────────────────
def get_product_id(conn: sqlite3.Connection, asin: str):
    row = conn.execute(
        "SELECT idProduct FROM Identifier WHERE ASIN = ? AND idProduct IS NOT NULL",
        (asin,)
    ).fetchone()
    return row[0] if row else None


def get_kit_id(conn: sqlite3.Connection, asin: str):
    row = conn.execute(
        "SELECT idKit FROM Identifier WHERE ASIN = ? AND idKit IS NOT NULL",
        (asin,)
    ).fetchone()
    return row[0] if row else None


# ── Dedup check ───────────────────────────────────────────────────────────────
def line_survey_exists(conn, id_survey, id_product, id_kit, volume) -> bool:
    if id_product is not None:
        r = conn.execute(
            "SELECT 1 FROM LineSurvey WHERE idSurvey=? AND idProduct=? AND volume30j=?",
            (id_survey, id_product, volume)
        ).fetchone()
    else:
        r = conn.execute(
            "SELECT 1 FROM LineSurvey WHERE idSurvey=? AND idKit=? AND volume30j=?",
            (id_survey, id_kit, volume)
        ).fetchone()
    return r is not None


def staging_exists(conn, asin, volume, price) -> bool:
    r = conn.execute(
        "SELECT 1 FROM StagingImport WHERE ASIN=? AND volume30jRaw=? AND ABS(priceRaw - ?) < 0.01",
        (asin, volume, price)
    ).fetchone()
    return r is not None


# ── Core import logic ─────────────────────────────────────────────────────────
def import_one_file(
    conn: sqlite3.Connection,
    filepath: Path,
    id_survey: int,
    exchange_rate: float,
    survey_country: str,
    survey_date: str,
) -> dict:
    """
    Import a single Jungle Scout CSV file.
    Returns a summary dict: added, duplicates, unknown, skipped.
    """
    counts = {"added": 0, "duplicates": 0, "unknown": 0, "skipped": 0}
    batch  = f"{survey_date[:7]}_{survey_country}"
    now    = datetime.now().isoformat(timespec="seconds")

    rows = read_js_csv(filepath)

    for ordre, row in enumerate(rows, start=1):
        asin  = row["ASIN"]
        price = parse_money(row["priceRaw"])
        vol   = int(parse_money(row["volume30jRaw"])) if row["volume30jRaw"] else 0
        rev   = parse_money(row["revenueRaw"])

        # Recalculate price if absent but derivable (mirrors VBA logic)
        if (price <= 0 or price > 100_000) and vol > 0 and rev > 0:
            price = round(rev / vol, 2)

        # Skip non-exploitable rows
        if vol <= 0 or price <= 0:
            counts["skipped"] += 1
            continue

        id_product = get_product_id(conn, asin)
        id_kit     = get_kit_id(conn, asin)

        if id_product is not None:
            if line_survey_exists(conn, id_survey, id_product, None, vol):
                counts["duplicates"] += 1
            else:
                conn.execute(
                    """INSERT INTO LineSurvey
                       (idSurvey, idProduct, idKit, volume30j, localPrice, refPrice)
                       VALUES (?, ?, NULL, ?, ?, ?)""",
                    (id_survey, id_product, vol, price, round(price * exchange_rate, 2))
                )
                counts["added"] += 1

        elif id_kit is not None:
            if line_survey_exists(conn, id_survey, None, id_kit, vol):
                counts["duplicates"] += 1
            else:
                conn.execute(
                    """INSERT INTO LineSurvey
                       (idSurvey, idProduct, idKit, volume30j, localPrice, refPrice)
                       VALUES (?, NULL, ?, ?, ?, ?)""",
                    (id_survey, id_kit, vol, price, round(price * exchange_rate, 2))
                )
                counts["added"] += 1

        else:
            # Unknown ASIN → staging for manual review
            if staging_exists(conn, asin, vol, price):
                counts["duplicates"] += 1
            else:
                conn.execute(
                    """INSERT INTO StagingImport
                       (importBatch, ASIN, brandRaw, productNameRaw, priceRaw,
                        volume30jRaw, fileName, country, importDate, idSurvey,
                        productTier, dimensions, weight, amazonLink, status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING')""",
                    (
                        batch,
                        asin,
                        row["brand"],
                        row["productName"],
                        price,
                        vol,
                        filepath.name,
                        survey_country,
                        now,
                        id_survey,
                        row["productTier"] or None,
                        row["dimensions"]  or None,
                        row["weight"]      or None,
                        row["amazonLink"]  or None,
                    )
                )
                counts["unknown"] += 1

    return counts


# ── Main ──────────────────────────────────────────────────────────────────────
def main() -> None:
    parser = argparse.ArgumentParser(description="Import Jungle Scout CSV into market_survey.db")
    parser.add_argument("--survey", type=int, required=True, help="idSurvey (must exist)")
    parser.add_argument("--rate",   type=float, default=1.0,  help="Exchange rate (default: 1.0)")
    parser.add_argument("files",    nargs="+",                help="Jungle Scout CSV files")
    args = parser.parse_args()

    if not DB_PATH.exists():
        print(f"[ERROR] Database not found: {DB_PATH}", file=sys.stderr)
        print("        Run inject_sample.py first to initialise the database.", file=sys.stderr)
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")

    # Fetch survey context
    survey = conn.execute(
        "SELECT country, surveyDate FROM Survey WHERE idSurvey = ?", (args.survey,)
    ).fetchone()
    if not survey:
        print(f"[ERROR] No Survey found for idSurvey={args.survey}", file=sys.stderr)
        conn.close()
        sys.exit(1)

    survey_country, survey_date = survey
    print(f"[info]  Survey #{args.survey} | {survey_country} | {survey_date} | rate={args.rate}")
    print()

    total = {"added": 0, "duplicates": 0, "unknown": 0, "skipped": 0}

    try:
        for filepath_str in args.files:
            filepath = Path(filepath_str)
            if not filepath.exists():
                print(f"[WARN]  File not found: {filepath}")
                continue

            print(f"[file]  {filepath.name}")
            counts = import_one_file(
                conn, filepath, args.survey, args.rate, survey_country, survey_date
            )
            print(
                f"        added={counts['added']}  "
                f"duplicates={counts['duplicates']}  "
                f"unknown→staging={counts['unknown']}  "
                f"skipped={counts['skipped']}"
            )
            for k in total:
                total[k] += counts[k]

        conn.commit()
        print()
        print("── Summary ──────────────────────────────────────")
        print(f"  Lines added to LineSurvey  : {total['added']}")
        print(f"  Duplicates skipped         : {total['duplicates']}")
        print(f"  Unknown → StagingImport    : {total['unknown']}")
        print(f"  Rows skipped (bad data)    : {total['skipped']}")
        print("─────────────────────────────────────────────────")
        if total["unknown"] > 0:
            print(f"\n[next]  Review {total['unknown']} unknown ASIN(s) in StagingImport table.")

    except Exception as e:
        conn.rollback()
        print(f"\n[FAIL]  {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
