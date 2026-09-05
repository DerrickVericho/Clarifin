-- Clarifin fact store.
--
-- The executable form of docs/SCHEMA.md; that document carries the reasoning, this
-- file carries only what Postgres needs. Run automatically on first `docker compose
-- up` (see docker-compose.yml); after that the volume is initialised and this file is
-- ignored until `docker compose down -v`.
--
-- Four tables. One uploaded XBRL package produces exactly one `filing` row, and
-- everything else hangs off it and dies with it.
--
--     filing --> role --+--> fact         every reported number
--                       |
--                       +--> disclosure   prose, and member names


-- ============================================================================
-- filing — one row per uploaded package. The provenance record.
-- ============================================================================
CREATE TABLE filing (
    id                          bigserial PRIMARY KEY,

    -- Identity is the content hash, never the ticker: a revised filing for a period
    -- already held is accepted as a second row on purpose, and re-uploading the same
    -- bytes hits ON CONFLICT DO NOTHING even if the folder was renamed.
    --
    -- The upload's FILENAME is deliberately not a column. It is an artifact of how the
    -- package reached us rather than anything the issuer filed, nothing joins on it,
    -- and identity is the hash — computed from the file CONTENTS exactly so that
    -- renaming a folder cannot disguise a re-upload. It stays in the run report, for a
    -- human tracing an upload back to a directory.
    source_sha256               char(64) UNIQUE NOT NULL,
    ingested_at                 timestamptz NOT NULL DEFAULT now(),

    ticker                      text NOT NULL,
    entity_name                 text NOT NULL,

    -- The reporting period, in full. Rule 3 keeps only the current period, so there
    -- is no second one to tell apart and no date to store. quarter 4 is the annual
    -- filing — IDX publishes no Kuartal IV. CAUTION: duration facts are cumulative
    -- year-to-date, so a Q2 filing reports six months, not the three months of Q2.
    fiscal_year                 int NOT NULL,
    quarter                     smallint NOT NULL CHECK (quarter BETWEEN 1 AND 4),

    -- Parser routing. entry_point comes from the role filenames, never from sector.
    entry_point                 char(1) NOT NULL,
    entity_main_industry        text NOT NULL,

    -- All four IDX-IC levels, because they disagree and the difference decides which
    -- analysis framework applies: G4. Insurance vs G413. Life Insurance is not the
    -- same ratio set.
    sector                      text NOT NULL,
    subsector                   text NOT NULL,
    industry                    text NOT NULL,
    subindustry                 text NOT NULL,
    controlling_shareholder     text,

    currency                    text NOT NULL,
    -- NOT a currency flag. BBCA reports in IDR and still carries a rate of 17,880,
    -- so branching on `conversion_rate IS NOT NULL` multiplies every BBCA figure by
    -- 17,880. Branch on `currency` instead.
    conversion_rate             numeric,
    -- Diagnostic only. Never use it for arithmetic: scale comes from each fact's own
    -- raw_scale, and one file can mix scales.
    level_of_rounding           text NOT NULL,

    audit_status                text NOT NULL,
    auditor_opinion             text,

    -- The one thing extract_facts produces that the rows cannot say for themselves and
    -- that is worth answering in SQL: an unknown statement digit, a role file that
    -- failed to parse, an unresolved contextRef. Empty is the normal case in all seven
    -- sampled packages.
    --
    -- The run's other counters are deliberately NOT here. facts_emitted / facts_plain /
    -- facts_dimensional are COUNT(*) on fact and disclosure - verified identical in all
    -- seven packages, so storing them would denormalise a count. facts_nil_skipped and
    -- facts_prior_period_skipped genuinely cannot be recovered from the stored rows, but
    -- they describe how the extraction went rather than what the filing reported, which
    -- is not a question this store answers. Both stay in the run report.
    warnings                    jsonb NOT NULL DEFAULT '[]'
);

CREATE INDEX filing_ticker ON filing (ticker, fiscal_year DESC, quarter DESC);


-- ============================================================================
-- role — one row per role file. 5–26 per filing.
-- ============================================================================
-- Exists so role_title, which runs ~120 characters, is stored once per role rather
-- than once per fact. Keyed naturally, unlike its own children: role_code is short,
-- and it is what fact and disclosure actually reference.
CREATE TABLE role (
    filing_id   bigint NOT NULL REFERENCES filing(id) ON DELETE CASCADE,

    -- The filename without .html, so the lettered and PY suffixes survive:
    -- 1634000a, 4611000PY. That suffix appears inside the contextRef of every
    -- dimensional fact in the file.
    role_code   text NOT NULL,
    role_title  text NOT NULL,

    -- The second digit of role_code, mapped through six entries. This is the main
    -- query filter. 'unknown' is permitted on purpose: an unrecognised digit is
    -- recorded with a warning rather than aborting the package.
    statement   text NOT NULL CHECK (statement IN
                ('balance_sheet', 'income_statement', 'equity',
                 'cash_flow', 'notes', 'unknown')),

    PRIMARY KEY (filing_id, role_code)
);


-- ============================================================================
-- fact — every reported number.
-- ============================================================================
-- Keyed by a surrogate. The natural identity is (filing_id, role_code, concept,
-- members) — all four parts, verified — but it averages 80 bytes and reaches 203,
-- and as a primary key that width lands in every index leading with it.
--
-- What the surrogate gives up is uniqueness ENFORCEMENT, deliberately: a re-upload
-- is stopped by filing.source_sha256, a doubled cell by the assert in extract_facts,
-- a half-written run by the ingest transaction. Add the constraint the day a second
-- ingest path exists:
--
--     ALTER TABLE fact ADD CONSTRAINT fact_natural_key
--         UNIQUE (filing_id, role_code, concept, members);
--
-- If duplicates have already crept in, that statement fails and names them.
CREATE TABLE fact (
    id           bigserial PRIMARY KEY,

    filing_id    bigint NOT NULL,
    role_code    text   NOT NULL,

    -- No namespace prefix: the filing tags idx-cor:InterestIncome, the store holds
    -- InterestIncome. Every fact comes from the one idx-cor namespace.
    concept      text   NOT NULL,

    -- Breakdown coordinates, empty for a plain fact. Length is the level in the grid
    -- hierarchy — 0 total, 1 subtotal, 2 leaf — so a naive SUM(value) across levels
    -- double-counts. Order is as filed and is never re-sorted.
    members      text[] NOT NULL DEFAULT '{}',

    -- Balance vs flow. Not part of the identity: an XBRL element is declared instant
    -- or duration in the taxonomy and cannot be both, so concept determines it.
    is_instant   boolean NOT NULL,

    -- The Indonesian label from the fact's own table row, which is what makes concept
    -- lookup an ILIKE instead of a vector search. NULL on every breakdown cell,
    -- deliberately: a grid row has no single header, so any string pulled from that
    -- geometry is one axis picked arbitrarily. members is the precise identity there.
    label        text,

    -- Belongs to the fact, not to a concept: a USD reporter makes this USD.
    unit         text   NOT NULL,

    -- The filing as filed — the audit trail that answers "is this wrong by a factor
    -- of a thousand?" without re-downloading anything.
    raw_text     text     NOT NULL,
    raw_scale    int      NOT NULL,
    -- The sign is an ATTRIBUTE on the element, not part of its text: 210 of the 5,051
    -- sampled facts are filed as a positive number carrying sign="-".
    raw_sign     smallint NOT NULL DEFAULT 1 CHECK (raw_sign IN (1, -1)),

    -- What the filing means. Computed in Python by read_numeric() and sent by the
    -- loader like any other column — the extraction owns the arithmetic, so there is
    -- one implementation of it and the notebook can assert on the same number the
    -- database will hold. Stored rather than derived at read time because this
    -- store's job is arithmetic in SQL.
    --
    -- The CHECK is what the GENERATED column used to buy: the engine still refuses a
    -- value that disagrees with its own audit trail, so a parser bug cannot land a
    -- plausible wrong number beside the raw_* columns that contradict it. It does not
    -- duplicate the computation anywhere — Python is the only place that computes,
    -- Postgres only verifies.
    value        numeric NOT NULL CHECK (
                 value = raw_sign * replace(raw_text, ',', '')::numeric
                                  * 10::numeric ^ raw_scale),

    FOREIGN KEY (filing_id, role_code)
        REFERENCES role(filing_id, role_code) ON DELETE CASCADE
);

-- Wanted by the FK for cascade deletes and by every query that filters a filing or a
-- statement. One index, both jobs.
CREATE INDEX fact_role     ON fact (filing_id, role_code);
-- For members @> ARRAY[...] — reading one row of a breakdown grid.
CREATE INDEX fact_members  ON fact USING gin (members);
-- For the "find a concept without knowing its taxonomy name" path.
CREATE INDEX fact_concept  ON fact (filing_id, concept);


-- ============================================================================
-- disclosure — prose, and the issuer's own names for grid members.
-- ============================================================================
-- Separate from fact because the two share no columns: prose has no unit, no scale
-- and no value, which is what lets those stay NOT NULL over there and keeps the
-- value CHECK well defined.
--
-- Same key shape as fact, and here the surrogate has a second job already waiting:
-- when prose is chunked for embedding, disclosure_chunk points at `id` with one
-- bigint instead of copying four columns, one of them an array, onto every chunk.
--
-- Two kinds live here, told apart by members:
--   members = '{}'  accounting policy and note text, 200–3,000 characters
--   members <> '{}' the decoder ring that turns RelatedParty3Member into a name
--
-- CAUTION: a text fact can contain a number. AnnualYieldRateofRupiahLoans is filed as
-- the string '0.0712', with no unit and no scale. Never do arithmetic on `text`.
CREATE TABLE disclosure (
    id           bigserial PRIMARY KEY,

    filing_id    bigint NOT NULL,
    role_code    text   NOT NULL,
    concept      text   NOT NULL,
    members      text[] NOT NULL DEFAULT '{}',
    is_instant   boolean NOT NULL,
    label        text,
    text         text   NOT NULL,

    FOREIGN KEY (filing_id, role_code)
        REFERENCES role(filing_id, role_code) ON DELETE CASCADE
);

CREATE INDEX disclosure_role    ON disclosure (filing_id, role_code);
CREATE INDEX disclosure_members ON disclosure USING gin (members);


-- ============================================================================
-- issuer — the latest filing per ticker.
-- ============================================================================
-- A view, not a table. ticker -> entity_name happens to hold in the current data, but
-- that is an artefact of one filing per issuer, not a constraint: companies rename and
-- sectors get reclassified, and a mutable issuer row would make a FY2024 report cite a
-- 2026 name. The filing keeps the name as filed, which is what equity research must
-- cite. A real issuer table earns its place only when there is data no filing
-- contains: listing date, shares outstanding, price.
CREATE VIEW issuer AS
SELECT DISTINCT ON (ticker)
       ticker, entity_name, entry_point, entity_main_industry,
       sector, subsector, industry, subindustry, controlling_shareholder,
       fiscal_year, quarter
FROM filing
ORDER BY ticker, fiscal_year DESC, quarter DESC, ingested_at DESC;
