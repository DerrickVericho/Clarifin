BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 0001

CREATE TABLE filing (
    id BIGSERIAL NOT NULL, 
    source_sha256 CHAR(64) NOT NULL, 
    ingested_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    ticker TEXT NOT NULL, 
    entity_name TEXT NOT NULL, 
    fiscal_year INTEGER NOT NULL, 
    quarter SMALLINT NOT NULL, 
    entry_point CHAR(1) NOT NULL, 
    entity_main_industry TEXT NOT NULL, 
    sector TEXT NOT NULL, 
    subsector TEXT NOT NULL, 
    industry TEXT NOT NULL, 
    subindustry TEXT NOT NULL, 
    controlling_shareholder TEXT, 
    currency TEXT NOT NULL, 
    conversion_rate NUMERIC, 
    level_of_rounding TEXT NOT NULL, 
    audit_status TEXT NOT NULL, 
    auditor_opinion TEXT, 
    warnings JSONB DEFAULT '[]' NOT NULL, 
    CONSTRAINT filing_pkey PRIMARY KEY (id), 
    CONSTRAINT filing_quarter_check CHECK (quarter BETWEEN 1 AND 4), 
    CONSTRAINT filing_source_sha256_key UNIQUE (source_sha256)
);

CREATE TABLE role (
    filing_id BIGINT NOT NULL, 
    role_code TEXT NOT NULL, 
    role_title TEXT NOT NULL, 
    statement TEXT NOT NULL, 
    CONSTRAINT role_pkey PRIMARY KEY (filing_id, role_code), 
    CONSTRAINT role_statement_check CHECK (statement IN ('balance_sheet', 'income_statement', 'equity', 'cash_flow', 'notes', 'unknown')), 
    CONSTRAINT role_filing_id_fkey FOREIGN KEY(filing_id) REFERENCES filing (id) ON DELETE CASCADE
);

CREATE TABLE fact (
    id BIGSERIAL NOT NULL, 
    filing_id BIGINT NOT NULL, 
    role_code TEXT NOT NULL, 
    concept TEXT NOT NULL, 
    members TEXT[] DEFAULT '{}' NOT NULL, 
    is_instant BOOLEAN NOT NULL, 
    label TEXT, 
    unit TEXT NOT NULL, 
    raw_text TEXT NOT NULL, 
    raw_scale INTEGER NOT NULL, 
    raw_sign SMALLINT DEFAULT 1 NOT NULL, 
    value NUMERIC NOT NULL, 
    CONSTRAINT fact_pkey PRIMARY KEY (id), 
    CONSTRAINT fact_raw_sign_check CHECK (raw_sign IN (1, -1)), 
    CONSTRAINT fact_check CHECK (value = raw_sign * replace(raw_text, ',', '')::numeric * 10::numeric ^ raw_scale), 
    CONSTRAINT fact_filing_id_role_code_fkey FOREIGN KEY(filing_id, role_code) REFERENCES role (filing_id, role_code) ON DELETE CASCADE
);

CREATE TABLE disclosure (
    id BIGSERIAL NOT NULL, 
    filing_id BIGINT NOT NULL, 
    role_code TEXT NOT NULL, 
    concept TEXT NOT NULL, 
    members TEXT[] DEFAULT '{}' NOT NULL, 
    is_instant BOOLEAN NOT NULL, 
    label TEXT, 
    text TEXT NOT NULL, 
    CONSTRAINT disclosure_pkey PRIMARY KEY (id), 
    CONSTRAINT disclosure_filing_id_role_code_fkey FOREIGN KEY(filing_id, role_code) REFERENCES role (filing_id, role_code) ON DELETE CASCADE
);

INSERT INTO alembic_version (version_num) VALUES ('0001') RETURNING alembic_version.version_num;

-- Running upgrade 0001 -> 0002

ALTER TABLE fact RENAME CONSTRAINT fact_check TO fact_value_check;

CREATE INDEX fact_filing_id_role_code_idx ON fact (filing_id, role_code);

CREATE INDEX disclosure_filing_id_role_code_idx ON disclosure (filing_id, role_code);

UPDATE alembic_version SET version_num='0002' WHERE alembic_version.version_num = '0001';

-- Running upgrade 0002 -> 0003

CREATE TABLE api_key (
    id BIGSERIAL NOT NULL, 
    name TEXT NOT NULL, 
    key_sha256 CHAR(64) NOT NULL, 
    role TEXT NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    revoked_at TIMESTAMP WITH TIME ZONE, 
    CONSTRAINT api_key_pkey PRIMARY KEY (id), 
    CONSTRAINT api_key_role_check CHECK (role IN ('admin', 'uploader')), 
    CONSTRAINT api_key_key_sha256_check CHECK (key_sha256 ~ '^[0-9a-f]{64}$'), 
    CONSTRAINT api_key_name_key UNIQUE (name), 
    CONSTRAINT api_key_key_sha256_key UNIQUE (key_sha256)
);

UPDATE alembic_version SET version_num='0003' WHERE alembic_version.version_num = '0002';

-- Running upgrade 0003 -> 0004

ALTER TABLE api_key DROP CONSTRAINT api_key_role_check;

ALTER TABLE api_key ADD CONSTRAINT api_key_role_check CHECK (role IN ('admin', 'uploader', 'user'));

CREATE TABLE app_user (
    id BIGSERIAL NOT NULL, 
    email TEXT NOT NULL, 
    google_sub TEXT, 
    role TEXT NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    disabled_at TIMESTAMP WITH TIME ZONE, 
    CONSTRAINT app_user_pkey PRIMARY KEY (id), 
    CONSTRAINT app_user_role_check CHECK (role IN ('admin', 'uploader', 'user')), 
    CONSTRAINT app_user_email_check CHECK (email = lower(email)), 
    CONSTRAINT app_user_email_key UNIQUE (email), 
    CONSTRAINT app_user_google_sub_key UNIQUE (google_sub)
);

CREATE TABLE user_session (
    id BIGSERIAL NOT NULL, 
    user_id BIGINT NOT NULL, 
    token_sha256 CHAR(64) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    revoked_at TIMESTAMP WITH TIME ZONE, 
    client_ip INET, 
    user_agent TEXT, 
    CONSTRAINT user_session_pkey PRIMARY KEY (id), 
    CONSTRAINT user_session_token_sha256_check CHECK (token_sha256 ~ '^[0-9a-f]{64}$'), 
    CONSTRAINT user_session_expires_at_check CHECK (expires_at > created_at), 
    CONSTRAINT user_session_user_id_fkey FOREIGN KEY(user_id) REFERENCES app_user (id), 
    CONSTRAINT user_session_token_sha256_key UNIQUE (token_sha256)
);

UPDATE alembic_version SET version_num='0004' WHERE alembic_version.version_num = '0003';

COMMIT;

