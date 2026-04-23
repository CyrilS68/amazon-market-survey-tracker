-- ============================================================
-- schema.sql
-- Amazon Market Survey Tracker - Generic SQLite schema
-- ============================================================
-- Designed to track monthly Amazon market data (via Jungle Scout)
-- for any product category (cameras, NVRs, baby monitors, etc.)
--
-- Key design decisions:
--   - Products and Kits are distinct entities
--   - A LineSurvey row references EITHER a Product OR a Kit (XOR enforced by CHECK)
--   - A single Identifier table handles ASINs for both Products and Kits (XOR enforced by CHECK)
--   - Category-specific specs are stored in dedicated ProductSpec_* tables
--   - Kit components can only be Products, not other Kits
--   - KitComponent.priceShare is mandatory; the sum across a Kit must equal 100.0
--     (100% rule cannot be enforced by SQLite constraints - enforced in application layer)
-- ============================================================

PRAGMA foreign_keys = ON;

-- ============================================================
-- REFERENCE TABLES
-- ============================================================

CREATE TABLE IF NOT EXISTS Brand (
    idBrand         INTEGER PRIMARY KEY AUTOINCREMENT,
    commonName      TEXT NOT NULL,      -- Common/commercial brand name
    mainBrand       TEXT,               -- Parent brand if applicable
    ownerBrand      TEXT                -- Legal owner company
);

CREATE TABLE IF NOT EXISTS ProductCategory (
    idCategory      INTEGER PRIMARY KEY AUTOINCREMENT,
    label           TEXT NOT NULL,      -- e.g. "Camera", "NVR", "Baby Monitor"
    description     TEXT
);

-- ============================================================
-- PRODUCT (universal fields only)
-- ============================================================

CREATE TABLE IF NOT EXISTS Product (
    idProduct       INTEGER PRIMARY KEY AUTOINCREMENT,
    idBrand         INTEGER REFERENCES Brand(idBrand),
    idCategory      INTEGER REFERENCES ProductCategory(idCategory),
    name            TEXT NOT NULL,
    name2           TEXT,               -- Alternative or full commercial name
    imageURL        TEXT,               -- Product image URL or filename
    isActive        INTEGER DEFAULT 1   -- BOOLEAN, soft delete flag
);

-- ============================================================
-- CATEGORY-SPECIFIC SPECS
-- Add new ProductSpec_* tables for each new product category
-- ============================================================

-- Specs for Camera products
CREATE TABLE IF NOT EXISTS ProductSpec_Camera (
    idProduct               INTEGER PRIMARY KEY REFERENCES Product(idProduct) ON DELETE CASCADE,

    -- Optics
    resolutionMP            REAL,               -- Megapixels
    hResolution             INTEGER,            -- Horizontal pixels
    vResolution             INTEGER,            -- Vertical pixels
    sensorSize              TEXT,               -- e.g. "1/2.8\""
    aperture                REAL,               -- f-number
    focalLength             REAL,               -- mm
    hFov                    INTEGER,            -- Horizontal FoV (degrees)
    vFov                    INTEGER,            -- Vertical FoV (degrees)

    -- PTZ
    PTRange                 TEXT,               -- e.g. "360/90"

    -- Night vision
    IR850nm                 INTEGER DEFAULT 0,  -- BOOLEAN
    IR940nm                 INTEGER DEFAULT 0,  -- BOOLEAN
    whiteLight              INTEGER DEFAULT 0,  -- BOOLEAN
    lightRangeM             INTEGER,            -- Light/IR range in meters
    privacyMode             INTEGER DEFAULT 0,  -- BOOLEAN

    -- Video
    H264                    INTEGER DEFAULT 0,  -- BOOLEAN
    H265                    INTEGER DEFAULT 0,  -- BOOLEAN
    ONVIF                   INTEGER DEFAULT 0,  -- BOOLEAN
    RTSP                    INTEGER DEFAULT 0,  -- BOOLEAN
    WDR                     INTEGER DEFAULT 0,  -- BOOLEAN

    -- Audio
    builtinMic              INTEGER DEFAULT 0,  -- BOOLEAN
    builtinSpeaker          INTEGER DEFAULT 0,  -- BOOLEAN

    -- Connectivity
    wifi24GHz               INTEGER DEFAULT 0,  -- BOOLEAN
    wifi5GHz                INTEGER DEFAULT 0,  -- BOOLEAN
    cellular                INTEGER DEFAULT 0,  -- BOOLEAN
    mobileNetwork           TEXT,               -- e.g. "4G", "5G"
    lan                     INTEGER DEFAULT 0,  -- BOOLEAN
    twoWire                 INTEGER DEFAULT 0,  -- BOOLEAN

    -- Storage
    microSDmaxGB            INTEGER,            -- Max SD card size in GB
    cloudStorage            INTEGER DEFAULT 0,  -- BOOLEAN

    -- AI Detection
    motionDetection         INTEGER DEFAULT 0,  -- BOOLEAN
    lineCrossing            INTEGER DEFAULT 0,  -- BOOLEAN
    peopleDetection         INTEGER DEFAULT 0,  -- BOOLEAN
    vehicleDetection        INTEGER DEFAULT 0,  -- BOOLEAN
    petDetection            INTEGER DEFAULT 0,  -- BOOLEAN
    otherDetection          TEXT,

    -- Power
    powerSupply             TEXT,               -- e.g. "DC12V", "PoE"
    poeSupport              INTEGER DEFAULT 0,  -- BOOLEAN
    poeClass                TEXT,               -- e.g. "Class 3"
    solar                   INTEGER DEFAULT 0,  -- BOOLEAN
    battery                 INTEGER DEFAULT 0,  -- BOOLEAN
    batteryCapacityMAh      INTEGER,

    -- Mounting
    indoorMount             INTEGER DEFAULT 0,  -- BOOLEAN
    outdoorMount            INTEGER DEFAULT 0,  -- BOOLEAN

    -- Environment
    minTempC                INTEGER,
    maxTempC                INTEGER,

    -- Smart home
    googleAssistant         INTEGER DEFAULT 0,  -- BOOLEAN
    alexa                   INTEGER DEFAULT 0,  -- BOOLEAN
    appleHomeKit            INTEGER DEFAULT 0,  -- BOOLEAN

    -- Other
    notes                   TEXT
);

-- Specs for NVR / recorder products
CREATE TABLE IF NOT EXISTS ProductSpec_NVR (
    idProduct               INTEGER PRIMARY KEY REFERENCES Product(idProduct) ON DELETE CASCADE,

    -- Channels
    videoChannels           INTEGER,            -- Number of camera channels
    playbackChannels        INTEGER,            -- Max channels for sync playback

    -- Network
    lanType                 TEXT,               -- e.g. "Gigabit"
    poePortCount            INTEGER,
    poeSupport              INTEGER DEFAULT 0,  -- BOOLEAN
    poeStandard             TEXT,               -- e.g. "802.3af"
    poeBudgetW              INTEGER,            -- Total PoE budget in Watts

    -- Storage
    sataCount               INTEGER,
    hddMaxSizeTB            INTEGER,
    externalSata            INTEGER DEFAULT 0,  -- BOOLEAN
    hddIncluded             INTEGER DEFAULT 0,  -- BOOLEAN

    -- Other
    notes                   TEXT
);

-- ============================================================
-- KITS (bundles of Products)
-- ============================================================

CREATE TABLE IF NOT EXISTS Kit (
    idKit           INTEGER PRIMARY KEY AUTOINCREMENT,
    idBrand         INTEGER REFERENCES Brand(idBrand),
    name            TEXT NOT NULL,
    imageURL        TEXT,
    isActive        INTEGER DEFAULT 1   -- BOOLEAN
);

-- Composition of a kit (only Products, not other Kits)
-- priceShare is MANDATORY: sum of priceShare across all components of a Kit must equal 100.0
-- This aggregate rule cannot be enforced by SQLite - it is enforced in the application layer
CREATE TABLE IF NOT EXISTS KitComponent (
    idKitComponent  INTEGER PRIMARY KEY AUTOINCREMENT,
    idKit           INTEGER NOT NULL REFERENCES Kit(idKit) ON DELETE CASCADE,
    idProduct       INTEGER NOT NULL REFERENCES Product(idProduct),
    quantity        INTEGER DEFAULT 1,
    priceShare      REAL NOT NULL       -- Percentage of kit price allocated to this product (sum must = 100.0)
);

-- ============================================================
-- UNIFIED IDENTIFIER TABLE
-- Stores ASINs for both Products and Kits in a single table
-- Exactly one of idProduct / idKit must be set (XOR enforced by CHECK)
-- ============================================================

CREATE TABLE IF NOT EXISTS Identifier (
    idIdentifier    INTEGER PRIMARY KEY AUTOINCREMENT,
    idProduct       INTEGER REFERENCES Product(idProduct) ON UPDATE CASCADE ON DELETE CASCADE,
    idKit           INTEGER REFERENCES Kit(idKit) ON UPDATE CASCADE ON DELETE CASCADE,
    ASIN            TEXT NOT NULL,
    country         TEXT,               -- ISO country code e.g. FR, DE, US

    -- Enforce: exactly one of idProduct / idKit must be set
    CHECK (
        (idProduct IS NOT NULL AND idKit IS NULL) OR
        (idProduct IS NULL     AND idKit IS NOT NULL)
    )
);

-- ============================================================
-- MARKET SURVEY
-- ============================================================

CREATE TABLE IF NOT EXISTS Survey (
    idSurvey        INTEGER PRIMARY KEY AUTOINCREMENT,
    surveyDate      TEXT NOT NULL,      -- ISO date: YYYY-MM-DD
    country         TEXT NOT NULL,      -- ISO country code e.g. FR, DE, US
    exchangeRate    REAL DEFAULT 1.0    -- Local currency to reference currency
);

-- One row per ASIN observed in a survey
-- Exactly one of idProduct / idKit must be set (XOR enforced by CHECK)
CREATE TABLE IF NOT EXISTS LineSurvey (
    idLine          INTEGER PRIMARY KEY AUTOINCREMENT,
    idSurvey        INTEGER NOT NULL REFERENCES Survey(idSurvey),
    idProduct       INTEGER REFERENCES Product(idProduct),
    idKit           INTEGER REFERENCES Kit(idKit),
    volume30j       INTEGER,            -- Estimated sales volume over 30 days
    localPrice      REAL,               -- Price in local currency
    refPrice        REAL,               -- Price in reference currency

    -- Enforce: exactly one of idProduct / idKit must be set
    CHECK (
        (idProduct IS NOT NULL AND idKit IS NULL) OR
        (idProduct IS NULL     AND idKit IS NOT NULL)
    )
);

-- ============================================================
-- CSV IMPORT PIPELINE
-- ============================================================

-- Step 1: Raw staging table for monthly Jungle Scout CSV import
-- Column names mirror Jungle Scout export format (see import_jungle_scout.py)
CREATE TABLE IF NOT EXISTS StagingImport (
    idStaging       INTEGER PRIMARY KEY AUTOINCREMENT,
    importBatch     TEXT NOT NULL,      -- e.g. "2026-04_FR"
    ASIN            TEXT,
    brandRaw        TEXT,               -- Brand as exported by Jungle Scout
    productNameRaw  TEXT,               -- Full product name from CSV
    priceRaw        REAL,               -- Parsed unit price (local currency)
    volume30jRaw    INTEGER,            -- Monthly units sold
    fileName        TEXT,               -- Source CSV filename
    country         TEXT,               -- ISO country code from Survey
    importDate      TEXT,               -- ISO datetime of import
    idSurvey        INTEGER REFERENCES Survey(idSurvey),
    productTier     TEXT,               -- Jungle Scout: Product Tier (col 19)
    dimensions      TEXT,               -- Jungle Scout: Dimensions (col 20)
    weight          TEXT,               -- Jungle Scout: Weight (col 21)
    amazonLink      TEXT,               -- Jungle Scout: Product URL (col 22)
    status          TEXT DEFAULT 'PENDING',  -- PENDING / OK / KO / DUPLICATE
    notes           TEXT
);

-- Step 2: Validated and cleaned records (after manual review)
CREATE TABLE IF NOT EXISTS StagingArchive (
    idArchive       INTEGER PRIMARY KEY AUTOINCREMENT,
    importBatch     TEXT NOT NULL,
    ASIN            TEXT,
    brandRaw        TEXT,
    productNameRaw  TEXT,
    priceRaw        REAL,
    volume30jRaw    INTEGER,
    country         TEXT,
    surveyDate      TEXT,               -- ISO date YYYY-MM-DD
    processedAt     TEXT                -- ISO datetime of validation
    -- TODO: align columns with StagingImport once CSV structure is confirmed
);

-- ============================================================
-- POWER BI REPORTING TABLES
-- ============================================================

CREATE TABLE IF NOT EXISTS BI_Dim_Date_Tbl (
    DateKey         INTEGER PRIMARY KEY,  -- YYYYMM integer e.g. 202604
    DateMonth       TEXT NOT NULL,        -- ISO first day of month e.g. '2026-04-01'
    Year            INTEGER,
    Month           INTEGER,
    MonthName       TEXT,                 -- e.g. 'April'
    YearMonth       TEXT                  -- e.g. '202604'
);

-- Denormalized product dimension for Power BI
-- Covers all product types; spec-specific fields (camera, NVR...) are NULL when not applicable
-- Convention: TypeDevice labels containing 'Camera' are counted as cameras
--             TypeDevice label 'Base Station' marks hub/NVR components in kits
CREATE TABLE IF NOT EXISTS BI_Dim_Product_Tbl (
    idProduct           INTEGER PRIMARY KEY REFERENCES Product(idProduct),
    productName         TEXT,
    brandName           TEXT,
    categoryName        TEXT,

    -- Connectivity (from ProductSpec_Camera; NULL for other categories)
    networkType         TEXT,   -- 'WiFi 2.4' / 'WiFi 5' / 'WiFi Dual' / 'Ethernet' /
                                -- 'Cellular' / 'Hybrid-LAN' / 'Hybrid-Cell' / 'None'

    -- Power supply (from ProductSpec_Camera; NULL for other categories)
    powerType           TEXT,   -- 'Battery' / 'Battery + Solar Included' / 'PoE' /
                                -- 'DC' / '2-Wire' / 'Hybrid (2-Wire + Battery)'

    -- IP rating (from ProductSpec_Camera via Usage; NULL for other categories)
    ipIndex             TEXT,   -- 'IP67' / 'IP66' / 'IP65' / 'Other'

    -- Smart home ecosystem (from ProductSpec_Camera; NULL for other categories)
    assistantProfile    TEXT    -- 'None' / 'Alexa only' / 'Google only' / 'Apple only' /
                                -- 'Alexa + Google' / 'Google + Alexa + Apple'
);;

CREATE TABLE IF NOT EXISTS BI_Fact_MarketMonthly_Tbl (
    idFact              INTEGER PRIMARY KEY AUTOINCREMENT,
    idSurvey            INTEGER REFERENCES Survey(idSurvey),
    surveyDate          TEXT,               -- ISO date YYYY-MM-DD
    DateKey             INTEGER REFERENCES BI_Dim_Date_Tbl(DateKey),  -- YYYYMM
    DateMonth           TEXT,               -- ISO first day of month
    country             TEXT,
    idProduct           INTEGER REFERENCES BI_Dim_Product_Tbl(idProduct),
    monthlyVolume       INTEGER,            -- Units sold (kit-adjusted for kit lines)
    unitPrice           REAL,               -- Price in reference currency
    monthlyTurnover     REAL,               -- monthlyVolume × unitPrice × exchangeRate
    isSoldAsKit         INTEGER DEFAULT 0,  -- BOOLEAN
    kitContainsHub      INTEGER DEFAULT 0,  -- BOOLEAN: kit includes a Base Station / NVR
    cameraCount         INTEGER DEFAULT 0,  -- Number of camera units in this line
    monitorIncluded     INTEGER DEFAULT 0   -- BOOLEAN: kit or product includes a monitor
);

-- ============================================================
-- INDEXES
-- ============================================================

-- Product
CREATE INDEX IF NOT EXISTS idx_product_brand        ON Product(idBrand);
CREATE INDEX IF NOT EXISTS idx_product_category     ON Product(idCategory);

-- Identifier (unified)
CREATE INDEX IF NOT EXISTS idx_identifier_product   ON Identifier(idProduct);
CREATE INDEX IF NOT EXISTS idx_identifier_kit       ON Identifier(idKit);
CREATE INDEX IF NOT EXISTS idx_identifier_asin      ON Identifier(ASIN);

-- Kit
CREATE INDEX IF NOT EXISTS idx_kitcomponent_kit     ON KitComponent(idKit);
CREATE INDEX IF NOT EXISTS idx_kitcomponent_product ON KitComponent(idProduct);

-- Survey
CREATE INDEX IF NOT EXISTS idx_linesurvey_survey    ON LineSurvey(idSurvey);
CREATE INDEX IF NOT EXISTS idx_linesurvey_product   ON LineSurvey(idProduct);
CREATE INDEX IF NOT EXISTS idx_linesurvey_kit       ON LineSurvey(idKit);
CREATE INDEX IF NOT EXISTS idx_survey_date          ON Survey(surveyDate);

-- Staging
CREATE INDEX IF NOT EXISTS idx_staging_batch        ON StagingImport(importBatch);
CREATE INDEX IF NOT EXISTS idx_staging_asin         ON StagingImport(ASIN);
CREATE INDEX IF NOT EXISTS idx_archive_batch        ON StagingArchive(importBatch);

-- Power BI
CREATE INDEX IF NOT EXISTS idx_bi_fact_date         ON BI_Fact_MarketMonthly_Tbl(DateKey);
CREATE INDEX IF NOT EXISTS idx_bi_fact_product      ON BI_Fact_MarketMonthly_Tbl(idProduct);
CREATE INDEX IF NOT EXISTS idx_bi_fact_country      ON BI_Fact_MarketMonthly_Tbl(country);
