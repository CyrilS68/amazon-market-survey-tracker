"""
populate_bi.py
--------------
Populate the three BI reporting tables from core data tables.
Run this after each monthly import to refresh Power BI data.

Usage:
    python scripts/populate_bi.py

Ported from Access queries:
    qry_Dim_Date_Load
    qry_Dim_Device_Load  (BI_Dim_Device_Tbl → BI_Dim_Product_Tbl)
    BI_Fact_MarketMonthly (via qry_Kit_Attributes)

Conventions (users should follow these when populating reference tables):
    - ProductCategory.label containing 'Camera' → counted as cameras in CameraCount
    - ProductCategory.label = 'Base Station'    → marks hub/NVR in KitContainsHub
"""

import sqlite3
import sys
from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────────────────────
ROOT    = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "market_survey.db"

# ── SQL ───────────────────────────────────────────────────────────────────────

SQL_CLEAR_DATE = "DELETE FROM BI_Dim_Date_Tbl;"

SQL_LOAD_DATE = """
INSERT INTO BI_Dim_Date_Tbl (DateKey, DateMonth, Year, Month, MonthName, YearMonth)
SELECT DISTINCT
    CAST(strftime('%Y', s.surveyDate) AS INTEGER) * 100
        + CAST(strftime('%m', s.surveyDate) AS INTEGER)           AS DateKey,
    strftime('%Y-%m', s.surveyDate) || '-01'                      AS DateMonth,
    CAST(strftime('%Y', s.surveyDate) AS INTEGER)                 AS Year,
    CAST(strftime('%m', s.surveyDate) AS INTEGER)                 AS Month,
    CASE CAST(strftime('%m', s.surveyDate) AS INTEGER)
        WHEN 1  THEN 'January'   WHEN 2  THEN 'February'
        WHEN 3  THEN 'March'     WHEN 4  THEN 'April'
        WHEN 5  THEN 'May'       WHEN 6  THEN 'June'
        WHEN 7  THEN 'July'      WHEN 8  THEN 'August'
        WHEN 9  THEN 'September' WHEN 10 THEN 'October'
        WHEN 11 THEN 'November'  WHEN 12 THEN 'December'
    END                                                           AS MonthName,
    strftime('%Y%m', s.surveyDate)                                AS YearMonth
FROM Survey s;
"""

SQL_CLEAR_PRODUCT = "DELETE FROM BI_Dim_Product_Tbl;"

# Populated from Product + ProductSpec_Camera (LEFT JOIN — NULLs for non-camera products)
# NetworkType, PowerType, IP_Index, AssistantProfile mirror Access logic
SQL_LOAD_PRODUCT = """
INSERT INTO BI_Dim_Product_Tbl (
    idProduct, productName, brandName, categoryName,
    networkType, powerType, ipIndex, assistantProfile
)
SELECT
    p.idProduct,
    p.name                                  AS productName,
    b.commonName                            AS brandName,
    COALESCE(pc.label, 'Unknown')           AS categoryName,

    -- NetworkType (camera specs only)
    CASE
        WHEN sc.cellular = 1 AND (sc.wifi24GHz = 1 OR sc.wifi5GHz = 1)
            THEN 'Hybrid-Cell'
        WHEN sc.lan = 1 AND (sc.wifi24GHz = 1 OR sc.wifi5GHz = 1)
            THEN 'Hybrid-LAN'
        WHEN sc.cellular = 1
            THEN 'Cellular'
        WHEN sc.wifi24GHz = 1 AND sc.wifi5GHz = 1
            THEN 'WiFi Dual'
        WHEN sc.wifi24GHz = 1
            THEN 'WiFi 2.4'
        WHEN sc.wifi5GHz = 1
            THEN 'WiFi 5'
        WHEN sc.lan = 1
            THEN 'Ethernet'
        WHEN sc.idProduct IS NOT NULL
            THEN 'None'
        ELSE NULL
    END AS networkType,

    -- PowerType (camera specs only)
    CASE
        WHEN sc.twoWire = 1 AND sc.battery = 1
            THEN 'Hybrid (2-Wire + Battery)'
        WHEN sc.twoWire = 1
            THEN '2-Wire'
        WHEN sc.battery = 1 AND sc.solar = 1
            THEN 'Battery + Solar Included'
        WHEN sc.battery = 1
            THEN 'Battery'
        WHEN sc.poeSupport = 1
            THEN 'PoE'
        WHEN sc.idProduct IS NOT NULL
            THEN 'DC'
        ELSE NULL
    END AS powerType,

    -- IP_Index (camera specs only)
    CASE
        WHEN sc.idProduct IS NULL THEN NULL
        ELSE 'Other'  -- extend here when Usage table is linked to ProductSpec
    END AS ipIndex,

    -- AssistantProfile (camera specs only)
    CASE
        WHEN sc.idProduct IS NULL THEN NULL
        WHEN sc.googleAssistant = 0 AND sc.alexa = 0 AND sc.appleHomeKit = 0
            THEN 'None'
        WHEN sc.googleAssistant = 1 AND sc.alexa = 0 AND sc.appleHomeKit = 0
            THEN 'Google only'
        WHEN sc.googleAssistant = 0 AND sc.alexa = 1 AND sc.appleHomeKit = 0
            THEN 'Alexa only'
        WHEN sc.googleAssistant = 0 AND sc.alexa = 0 AND sc.appleHomeKit = 1
            THEN 'Apple only'
        WHEN sc.googleAssistant = 1 AND sc.alexa = 1 AND sc.appleHomeKit = 0
            THEN 'Alexa + Google'
        ELSE 'Google + Alexa + Apple'
    END AS assistantProfile

FROM Product p
LEFT JOIN Brand           b  ON p.idBrand    = b.idBrand
LEFT JOIN ProductCategory pc ON p.idCategory = pc.idCategory
LEFT JOIN ProductSpec_Camera sc ON p.idProduct = sc.idProduct;
"""

SQL_CLEAR_FACT = "DELETE FROM BI_Fact_MarketMonthly_Tbl;"

# ── Fact table ────────────────────────────────────────────────────────────────
# Part 1: standalone product lines
# Part 2: kit lines — decomposed to individual products with volume/price adjustment
# Kit attributes (HasHub, HasMonitor) computed inline via subqueries
SQL_LOAD_FACT = """
INSERT INTO BI_Fact_MarketMonthly_Tbl (
    idSurvey, surveyDate, DateKey, DateMonth, country,
    idProduct, monthlyVolume, unitPrice, monthlyTurnover,
    isSoldAsKit, kitContainsHub, cameraCount, monitorIncluded
)

-- Part 1: standalone products
SELECT
    s.idSurvey,
    s.surveyDate,
    CAST(strftime('%Y', s.surveyDate) AS INTEGER) * 100
        + CAST(strftime('%m', s.surveyDate) AS INTEGER)           AS DateKey,
    strftime('%Y-%m', s.surveyDate) || '-01'                      AS DateMonth,
    s.country,
    ls.idProduct,
    ls.volume30j                                                   AS monthlyVolume,
    ls.refPrice                                                    AS unitPrice,
    ls.volume30j * ls.refPrice * s.exchangeRate                   AS monthlyTurnover,
    0                                                              AS isSoldAsKit,
    0                                                              AS kitContainsHub,
    CASE WHEN pc.label LIKE '%Camera%' THEN 1 ELSE 0 END          AS cameraCount,
    CASE WHEN p.name LIKE '%Monitor%'  THEN 1 ELSE 0 END          AS monitorIncluded
FROM LineSurvey ls
JOIN Survey         s  ON ls.idSurvey  = s.idSurvey
JOIN Product        p  ON ls.idProduct = p.idProduct
LEFT JOIN ProductCategory pc ON p.idCategory = pc.idCategory
WHERE ls.idProduct IS NOT NULL

UNION ALL

-- Part 2: kit lines — decomposed per component product
SELECT
    s.idSurvey,
    s.surveyDate,
    CAST(strftime('%Y', s.surveyDate) AS INTEGER) * 100
        + CAST(strftime('%m', s.surveyDate) AS INTEGER)           AS DateKey,
    strftime('%Y-%m', s.surveyDate) || '-01'                      AS DateMonth,
    s.country,
    kc.idProduct,
    ls.volume30j * kc.quantity                                     AS monthlyVolume,
    ls.refPrice * (kc.priceShare / 100.0)                         AS unitPrice,
    (ls.volume30j * kc.quantity)
        * (ls.refPrice * kc.priceShare / 100.0)
        * s.exchangeRate                                           AS monthlyTurnover,
    1                                                              AS isSoldAsKit,

    -- KitContainsHub: 1 if any component has category label = 'Base Station'
    COALESCE((
        SELECT MAX(CASE WHEN pc2.label = 'Base Station' THEN 1 ELSE 0 END)
        FROM   KitComponent kc2
        JOIN   Product      p2  ON kc2.idProduct = p2.idProduct
        LEFT JOIN ProductCategory pc2 ON p2.idCategory = pc2.idCategory
        WHERE  kc2.idKit = ls.idKit
    ), 0)                                                          AS kitContainsHub,

    -- CameraCount: quantity of this component if it is a Camera
    CASE WHEN pc.label LIKE '%Camera%' THEN kc.quantity ELSE 0 END AS cameraCount,

    -- MonitorIncluded: 1 if any component name contains 'Monitor'
    COALESCE((
        SELECT MAX(CASE WHEN p3.name LIKE '%Monitor%' THEN 1 ELSE 0 END)
        FROM   KitComponent kc3
        JOIN   Product      p3 ON kc3.idProduct = p3.idProduct
        WHERE  kc3.idKit = ls.idKit
    ), 0)                                                          AS monitorIncluded

FROM LineSurvey ls
JOIN Survey         s   ON ls.idSurvey  = s.idSurvey
JOIN KitComponent   kc  ON ls.idKit     = kc.idKit
JOIN Product        p   ON kc.idProduct = p.idProduct
LEFT JOIN ProductCategory pc ON p.idCategory = pc.idCategory
WHERE ls.idKit IS NOT NULL;
"""


# ── Runner ────────────────────────────────────────────────────────────────────
def run(conn: sqlite3.Connection, label: str, sql_clear: str, sql_load: str) -> int:
    conn.execute(sql_clear)
    conn.execute(sql_load)
    count = conn.execute(
        f"SELECT COUNT(*) FROM {label}"
    ).fetchone()[0]
    return count


def main() -> None:
    if not DB_PATH.exists():
        print(f"[ERROR] Database not found: {DB_PATH}", file=sys.stderr)
        print("        Run inject_sample.py first.", file=sys.stderr)
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        print("[populate] Refreshing BI tables...\n")

        n = run(conn, "BI_Dim_Date_Tbl",          SQL_CLEAR_DATE,    SQL_LOAD_DATE)
        print(f"[done] BI_Dim_Date_Tbl          {n:>4} rows")

        n = run(conn, "BI_Dim_Product_Tbl",        SQL_CLEAR_PRODUCT, SQL_LOAD_PRODUCT)
        print(f"[done] BI_Dim_Product_Tbl        {n:>4} rows")

        n = run(conn, "BI_Fact_MarketMonthly_Tbl", SQL_CLEAR_FACT,    SQL_LOAD_FACT)
        print(f"[done] BI_Fact_MarketMonthly_Tbl {n:>4} rows")

        conn.commit()
        print("\n[ok] All BI tables refreshed.")

    except Exception as e:
        conn.rollback()
        print(f"\n[FAIL] {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
