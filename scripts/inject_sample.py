"""
inject_sample.py
----------------
Initialize the SQLite database from schema.sql and inject sample data.

Usage:
    python scripts/inject_sample.py          # script in a scripts/ subfolder

Folder structures supported:
            schema.sql
            scripts/
                inject_sample.py
                import_jungle_scout.py
            data/sample/  (CSVs)
            market_survey.db  (created on first run)
"""

import csv
import sqlite3
import sys
from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────────────────────
ROOT       = Path(__file__).resolve().parent.parent
SCHEMA     = ROOT / "schema.sql"
SAMPLE_DIR = ROOT / "data" / "sample"
DB_PATH    = ROOT / "market_survey.db"

# Injection order respects FK dependencies
TABLES = [
    ("Brand",                "brand.csv"),
    ("ProductCategory",      "product_category.csv"),
    ("Product",              "product.csv"),
    ("ProductSpec_Camera",   "productspec_camera.csv"),
    ("ProductSpec_NVR",      "productspec_nvr.csv"),
    ("Kit",                  "kit.csv"),
    ("KitComponent",         "kit_component.csv"),
    ("Identifier",           "identifier.csv"),
    ("Survey",               "survey.csv"),
    ("LineSurvey",           "line_survey.csv"),
]


# ── Helpers ───────────────────────────────────────────────────────────────────
def init_db(conn: sqlite3.Connection) -> None:
    """Create all tables from schema.sql."""
    schema = SCHEMA.read_text(encoding="utf-8")
    conn.executescript(schema)
    print(f"[init]  Schema applied from {SCHEMA.name}")


def load_csv(conn: sqlite3.Connection, table: str, filepath: Path) -> int:
    """
    Insert all rows from a CSV file into the given table.
    - Empty strings are converted to None (SQL NULL).
    - Returns the number of rows inserted.
    """
    if not filepath.exists():
        print(f"[WARN]  {filepath.name} not found — skipping {table}")
        return 0

    with open(filepath, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    if not rows:
        print(f"[WARN]  {filepath.name} is empty — skipping {table}")
        return 0

    cols         = list(rows[0].keys())
    placeholders = ", ".join("?" * len(cols))
    sql          = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})"

    # Convert empty strings → None
    data = [
        [None if v == "" else v for v in row.values()]
        for row in rows
    ]

    conn.executemany(sql, data)
    return len(data)


def validate_kit_price_shares(conn: sqlite3.Connection) -> None:
    """
    Verify that the sum of priceShare equals 100.0 for every Kit.
    Raises ValueError if any kit fails the check.
    """
    rows = conn.execute("""
        SELECT idKit, ROUND(SUM(priceShare), 2) AS total
        FROM   KitComponent
        GROUP  BY idKit
    """).fetchall()

    errors = [(kit_id, total) for kit_id, total in rows if abs(total - 100.0) > 0.01]
    if errors:
        for kit_id, total in errors:
            print(f"[ERROR] Kit {kit_id}: priceShare total = {total:.2f}% (expected 100%)")
        raise ValueError("priceShare validation failed — see errors above.")
    print("[check] priceShare sums to 100% for all kits ✓")


def validate_identifier_xor(conn: sqlite3.Connection) -> None:
    """
    Verify that every Identifier row has exactly one of idProduct / idKit set.
    """
    bad = conn.execute("""
        SELECT idIdentifier
        FROM   Identifier
        WHERE  NOT (
            (idProduct IS NOT NULL AND idKit IS NULL) OR
            (idProduct IS NULL     AND idKit IS NOT NULL)
        )
    """).fetchall()

    if bad:
        ids = [str(r[0]) for r in bad]
        raise ValueError(f"Identifier XOR violation on rows: {', '.join(ids)}")
    print("[check] Identifier XOR constraint satisfied ✓")


def validate_linesurvey_xor(conn: sqlite3.Connection) -> None:
    """
    Verify that every LineSurvey row has exactly one of idProduct / idKit set.
    """
    bad = conn.execute("""
        SELECT idLine
        FROM   LineSurvey
        WHERE  NOT (
            (idProduct IS NOT NULL AND idKit IS NULL) OR
            (idProduct IS NULL     AND idKit IS NOT NULL)
        )
    """).fetchall()

    if bad:
        ids = [str(r[0]) for r in bad]
        raise ValueError(f"LineSurvey XOR violation on rows: {', '.join(ids)}")
    print("[check] LineSurvey XOR constraint satisfied ✓")


# ── Main ──────────────────────────────────────────────────────────────────────
def main() -> None:
    if DB_PATH.exists():
        DB_PATH.unlink()
        print(f"[init]  Existing database removed: {DB_PATH.name}")

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        init_db(conn)

        total = 0
        for table, filename in TABLES:
            filepath = SAMPLE_DIR / filename
            n = load_csv(conn, table, filepath)
            print(f"[load]  {table:<25} {n:>4} rows")
            total += n

        conn.commit()
        print(f"\n[done]  {total} rows inserted into {DB_PATH.name}")

        # Post-insert validations
        print()
        validate_kit_price_shares(conn)
        validate_identifier_xor(conn)
        validate_linesurvey_xor(conn)

    except Exception as e:
        conn.rollback()
        print(f"\n[FAIL]  {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
