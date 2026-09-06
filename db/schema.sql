-- Clarifin fact store. Reasoning lives in docs/SCHEMA.md.
-- Runs on first `docker compose up`; ignored after that until `down -v`.

CREATE TABLE filing (
    id                          bigserial PRIMARY KEY,
    source_sha256               char(64) UNIQUE NOT NULL,
    ingested_at                 timestamptz NOT NULL DEFAULT now(),
    ticker                      text NOT NULL,
    entity_name                 text NOT NULL,
    fiscal_year                 int NOT NULL,
    quarter                     smallint NOT NULL CHECK (quarter BETWEEN 1 AND 4),
    entry_point                 char(1) NOT NULL,
    entity_main_industry        text NOT NULL,
    sector                      text NOT NULL,
    subsector                   text NOT NULL,
    industry                    text NOT NULL,
    subindustry                 text NOT NULL,
    controlling_shareholder     text,
    currency                    text NOT NULL,
    conversion_rate             numeric,
    level_of_rounding           text NOT NULL,
    audit_status                text NOT NULL,
    auditor_opinion             text,
    warnings                    jsonb NOT NULL DEFAULT '[]'
);


CREATE TABLE role (
    filing_id   bigint NOT NULL REFERENCES filing(id) ON DELETE CASCADE,
    role_code   text NOT NULL,
    role_title  text NOT NULL,
    statement   text NOT NULL CHECK (statement IN
                ('balance_sheet', 'income_statement', 'equity',
                 'cash_flow', 'notes', 'unknown')),

    PRIMARY KEY (filing_id, role_code)
);


CREATE TABLE fact (
    id           bigserial PRIMARY KEY,
    filing_id    bigint NOT NULL,
    role_code    text   NOT NULL,
    concept      text   NOT NULL,
    members      text[] NOT NULL DEFAULT '{}',
    is_instant   boolean NOT NULL,
    label        text,
    unit         text   NOT NULL,
    raw_text     text     NOT NULL,
    raw_scale    int      NOT NULL,
    raw_sign     smallint NOT NULL DEFAULT 1 CHECK (raw_sign IN (1, -1)),

    -- Computed in Python by read_numeric(); Postgres only verifies.
    value        numeric NOT NULL CHECK (
                 value = raw_sign * replace(raw_text, ',', '')::numeric
                                  * 10::numeric ^ raw_scale),

    FOREIGN KEY (filing_id, role_code) REFERENCES role(filing_id, role_code) ON DELETE CASCADE
);


CREATE TABLE disclosure (
    id           bigserial PRIMARY KEY,

    filing_id    bigint NOT NULL,
    role_code    text   NOT NULL,
    concept      text   NOT NULL,
    members      text[] NOT NULL DEFAULT '{}',
    is_instant   boolean NOT NULL,
    label        text,
    text         text   NOT NULL,

    FOREIGN KEY (filing_id, role_code) REFERENCES role(filing_id, role_code) ON DELETE CASCADE
);
