# Schema

What Clarifin's fact store holds, what each column means, and what real rows look like.

Written for two readers: a person deciding whether a number can be trusted, and an agent deciding which query to write. Every example below is a real row from a filing that was actually parsed — nothing here is invented.

One BBCA filing is included in `data-test/BBCAXBRL.zip` for automated tests. The other six sampled filings are not distributed with this repository. Filing data can be obtained from IDX's [Financial and Annual Reports page](https://www.idx.co.id/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan/); the measured examples below refer to specific filing versions and may differ from later revisions.

The extraction contract that produces these rows lives in [EXTRACTION_METHODOLOGY.md](EXTRACTION_METHODOLOGY.md). This document describes the destination, not the journey.

The SQLAlchemy mappings for these four persisted tables are in `src/shared/models/financial_report.py`, using the shared declarative registry in `src/shared/models/base.py` so future table groups can have their own model files. They include database-generated IDs and timestamps; `Role` uses its actual composite primary key. Parser records stay in `src/extraction/parser/models.py`, and the stored filing result stays in `src/extraction/records.py`. The mappings define the schema; Alembic migrations in `db/migrations/` apply it, and `db/schema.sql` is generated from those migrations. See section 8.

---

## 1. The shape in one picture

```
filing  ──►  role  ──┬──►  fact         (every reported number)
                     │
                     └──►  disclosure   (prose, and member names)
```

Three tables hang off `filing`, not four. There is no `context` table: everything it held is either constant per filing (the dates) or already parsed out of the `contextRef` string (`is_instant`, `members`), so it is stored on the fact itself. See section 4.

One uploaded package produces exactly one `filing` row. Everything else hangs off it and dies with it (`ON DELETE CASCADE`).

Measured across seven filings (those stocks for sample are not financial advice), one per IDX taxonomy entry point:

| Ticker | FY | Q | role | fact | disclosure | of the facts: plain / breakdown |
|---|---|---|---|---|---|---|
| ASII | 2026 | 2 | 26 | 1,917 | 184 | 428 / 1,673 |
| BBCA | 2026 | 2 | 18 | 1,478 | 39 | 436 / 1,081 |
| BFIN | 2026 | 1 | 14 | 231 | 99 | 141 / 189 |
| BSDE | 2026 | 2 | 18 | 364 | 111 | 212 / 263 |
| PANS | 2026 | 2 | 7 | 156 | 23 | 119 / 60 |
| PNLF | 2026 | 2 | 5 | 180 | 0 | 74 / 106 |
| PTPP | 2026 | 2 | 9 | 258 | 0 | 140 / 118 |

Two filings with zero `disclosure` rows are normal, not a failed run. Prose tagging is optional and some issuers do none.

---

## 2. `filing`

One row per uploaded package. This is the provenance record: everything else in the database is only meaningful relative to a row here.

```sql
CREATE TABLE filing (
    id                bigserial PRIMARY KEY,
    source_sha256     char(64) UNIQUE NOT NULL,
    ingested_at       timestamptz NOT NULL DEFAULT now(),
    ticker            text NOT NULL,
    entity_name       text NOT NULL,
    fiscal_year       int  NOT NULL,
    quarter           smallint NOT NULL CHECK (quarter BETWEEN 1 AND 4),
    entry_point       char(1) NOT NULL,
    entity_main_industry     text NOT NULL,
    sector, subsector, industry, subindustry  text NOT NULL,
    controlling_shareholder  text,
    currency          text NOT NULL,
    conversion_rate   numeric,
    level_of_rounding text NOT NULL,
    audit_status      text NOT NULL,
    auditor_opinion   text,
    warnings          jsonb NOT NULL DEFAULT '[]'
);
```

A real row:

```
ticker                      BBCA
entity_name                 PT Bank Central Asia Tbk.
fiscal_year                 2026
quarter                     2
entry_point                 4
entity_main_industry        Keuangan dan Syariah / Financial and Sharia
sector                      G. Financials
subsector                   G1. Banks
industry                    G11. Banks
subindustry                 G111. Banks
controlling_shareholder     National Corporation
currency                    Rupiah / IDR
conversion_rate             17880.00000
level_of_rounding           Jutaan / In Million
audit_status                Tidak Diaudit / Unaudit
auditor_opinion             NULL
source_sha256               247c28443d2ff38f0d77346ca1c42822bc56253d3600b1266940bad4715f61b7
warnings                    []
```

**`warnings` is the only run counter kept.** `extract_facts` produces ten more and none of them are columns here, for two different reasons.



### Columns that will bite you if you skim

**`conversion_rate` is not a currency flag.** The row above reports in **IDR** and still carries a rate of 17,880. Branching on `conversion_rate IS NOT NULL` would multiply every BBCA figure by 17,880. Branch on `currency`:

```sql
-- correct
CASE WHEN currency LIKE '%IDR%' THEN value ELSE value * conversion_rate END
```

**Values are stored as filed, never converted.** A USD reporter's rows are in USD. The rate is kept so an analyst can convert at read time; converting at write time is not even expressible — `value` is derived from the three `raw_*` columns at extraction time (section 5) — and it would apply a single reporting-date rate to duration facts that need an average. No USD filing has been examined yet, so this path is untested.

**`quarter` 4 means the annual filing.** IDX publishes Kuartal I, II, III and Tahunan — there is no Kuartal IV. `(fiscal_year, quarter)` sorts correctly, which `'FY'` and `'TW1'` as text do not. What separates an annual filing from a quarterly one is `audit_status`.

**No `period_start` / `period_end`.** Rule 3 keeps only the current period, so a filing has exactly one duration and one instant and there is no second period left to tell apart. `(fiscal_year, quarter)` names it; `fact.is_instant` says which of the two a row belongs to. Note that duration facts are cumulative year-to-date — a Q2 filing reports six months.

**`level_of_rounding` is diagnostic only.** Never use it for arithmetic — scale comes from each fact's own `raw_scale`, and one file can mix scales (earnings per share carries `scale="0"` while currency figures do not).

**`ticker` is not unique.** A revised filing for a period already present is accepted as a second row on purpose; `source_sha256` is the only unique key. Re-uploading the same bytes hits `ON CONFLICT DO NOTHING` and changes nothing, even if the folder was renamed — the hash covers file contents, not the path.

**The upload's filename is not a column.** It is an artifact of how the package reached us rather than anything the issuer filed, nothing joins on it, and identity is the hash — computed from the contents precisely so a renamed folder cannot disguise a re-upload. The run report keeps it, for a human tracing an upload back to a directory.

**All four IDX-IC levels are stored**, because they disagree and the difference decides which analysis framework applies:

| Ticker | subsector | subindustry |
|---|---|---|
| PNLF | G4. Insurance | **G413. Life Insurance** |
| PANS | G3. Investment Service | **G312. Investment Banking & Brokerage** |
| BSDE | H1. Properties & Real Estate | **H111. Real Estate Development** |
| BFIN | G2. Financing Service | **G211. Consumer Financing** |

Life insurance and general insurance are not the same ratio set.

---

## 3. `role`

One row per role file in the package. Exists so `role_title` is stored 5–26 times per filing instead of once per fact.

```sql
CREATE TABLE role (
    filing_id   bigint NOT NULL REFERENCES filing(id) ON DELETE CASCADE,
    role_code   text NOT NULL,
    role_title  text NOT NULL,
    statement   text NOT NULL CHECK (statement IN
                ('balance_sheet','income_statement','equity','cash_flow','notes','unknown')),
    PRIMARY KEY (filing_id, role_code)
);
```

Real rows:

```
4220000  balance_sheet     [4220000] Statement of financial position presented using order of liquidity - Financial and Sharia Industry
4322000  income_statement  [4322000] Statement of profit or loss and other comprehensive income, OCI components presented before tax, by nature - Financial and Sharia Industry
4410000  equity            [4410000] Statement of changes in equity - Financial and Sharia Industry
4510000  cash_flow         [4510000] Statement of cash flows, direct method - Financial and Sharia Industry
4610000  notes             [4610000] Explanation for Significant Accounting Policy - Financial and Sharia Industry
4611000  notes             [4611000_BD] Notes to the financial statements - Property, Plant, and Equipement (breakdown) - Financial and Sharia Industry
```

**`statement` is the second digit of `role_code`**, mapped through six entries and nothing else. No sector knowledge, no per-entry-point lookup table.

| digit | statement |
|---|---|
| 2 | `balance_sheet` |
| 3 | `income_statement` |
| 4 | `equity` |
| 5 | `cash_flow` |
| 6 | `notes` |

Digit `0` belongs to the DEI role `1000000` — its second character — which is read into `filing` and emits no facts. Digits 1 and 7–9 have never been observed; an unrecognised digit is recorded as `unknown` with a warning rather than aborting the package.

**`_BD` in the title means a breakdown grid** — property by asset class, deposits by currency, borrowings by creditor. It is descriptive, not structural: dimensional facts are *not* confined to `_BD` roles. In this filing the statement of changes in equity (`4410000`, no `_BD`) contributes 910 dimensional facts on its own, more than every `_BD` role combined. Never route parsing on the suffix.

**`statement = 'notes'` is not "the unimportant part".** For BBCA the notes roles hold the loan write-off (`4614100`) and the CASA components:

```
4614100   Penghapusbukuan       1,701,174,000,000
4621100   Giro                440,796,760,000,000
4622100   Tabungan            635,057,569,000,000
4623100   Deposito berjangka  192,970,355,000,000
```

Any query that filters to the three primary statements silently loses these.

---

## 4. Why there is no `context` table, and no `context_ref`

A `contextRef` is a concatenation, not a fact:

```
CurrentYearDuration _ 4611000 _ CarryingAmountGrossMember _ LandDirectlyOwnedMember
└──── base ───────┘  └─ role ┘ └──────────── members ─────────────────────────────┘
```

All three parts are already columns on the fact:

| part of the string | column | why the string adds nothing |
|---|---|---|
| `<base>` | `is_instant` | rule 3 keeps two bases only, so a boolean is the whole vocabulary |
| `<role_code>` | `role_code` | the fact's own role, already in its key |
| `<Member…>` | `members` | lifted out by rule 2, and the only usable query surface |

Measured over all 5,051 kept elements in the seven sampled packages, `"_".join([base, role_code] + members)` reproduces the original `contextRef` **exactly, in every case**. Nothing is lost by not storing it — it can be printed back for an audit trail whenever one is wanted.

**Both bases resolve to the same two dates, and both dates are constant per filing.** `CurrentYearDuration` is `CurrentPeriodStartDate → CurrentPeriodEndDate`, `CurrentYearInstant` is `NULL → CurrentPeriodEndDate`, and both come from the DEI. A `context` table would have stored two dates 123–408 times per filing to hold one fact.

**Only two bases reach the store**: `CurrentYearDuration` and `CurrentYearInstant`. Prior-period facts are not stored at all — a prior figure belongs to the filing that reported it as current. To compare against FY2025, ingest the FY2025 filing.

**`members` length is the level in the grid hierarchy.** For BBCA:

| members | rows | meaning |
|---|---|---|
| 0 | 436 | grand total — the plain fact |
| 1 | 939 | subtotal |
| 2 | 142 | leaf cell |

**A naive `SUM(value)` over a breakdown double-counts.** Filter to one level, or to `members = '{}'` for totals only, which reproduces the store as it behaved before breakdowns were ingested. Dropping the table removed a join from every one of those queries.

**`members` order is as filed and is never re-sorted.** Two rows that mean the same cell therefore compare equal, which is what lets `members` stand in the fact's natural identity (section 5). Match on content with `@>`, not on equality, unless you mean the exact cell.

---

## 5. `fact`

Every reported number.

```sql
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
    value        numeric  NOT NULL CHECK (
                 value = raw_sign * replace(raw_text, ',', '')::numeric
                                  * 10::numeric ^ raw_scale),

    FOREIGN KEY (filing_id, role_code) REFERENCES role(filing_id, role_code) ON DELETE CASCADE
);
```

A plain fact:

```
role_code    4322000
concept      InterestIncome
label        Pendapatan bunga
members      {}
is_instant   false
unit         IDR
raw_text     49,765,390
raw_scale    6
raw_sign     1
value        49765390000000     -- computed in Python, CHECKed on insert
```

A breakdown cell:

```
role_code    4410000
concept      BalanceBeforeRestatementAtBeginningOfPeriod
label        NULL
members      {CommonStocksMember}
is_instant   true
unit         IDR
raw_text     1,540,938
raw_scale    6
raw_sign     1
value        1540938000000      -- computed in Python, CHECKed on insert
```

**`label` is the Indonesian label read from the fact's own table row.** It is what makes concept lookup a `ILIKE` instead of a vector search, and every hit is guaranteed to exist in that filing rather than being a nearest neighbour:

```sql
SELECT concept, label, value FROM fact WHERE label ILIKE '%bunga%';
--  InterestIncome      Pendapatan bunga
--  InterestExpenses    Beban bunga
--  InterestPayables    Utang bunga
```

This matters because `InterestIncome`, `InterestIncomeFromSharia` and `RevenueFromFundManagementAsMudharib` are neighbours by meaning and different by accounting. A near-miss does not raise an error; it returns a plausible wrong number.

**`label` is NULL on every breakdown cell, deliberately.** A grid has several header axes and no single row label — for the first row of each group the HTML yields the *group* heading rather than the row's own, so any string pulled from that geometry is one axis picked arbitrarily. `members` is the precise identity and needs no HTML at all.

**`concept` carries no namespace prefix.** The filing tags it `idx-cor:InterestIncome`; the store holds `InterestIncome`. Every fact in every filing comes from the one `idx-cor` namespace — `idx-dei` exists only in `1000000.html`, which produces no facts — so the prefix distinguishes nothing and would appear in every `WHERE concept = …` for free. The 1,229 distinct local names across the seven sampled packages are unique without it.

**`unit` lives here, not on a concept table.** It is `IDR` for almost everything and `IDRPerShares` for per-share figures today, but a USD reporter makes it `USD` — the unit belongs to the fact, not to the concept.

**`value` is computed in Python, then checked by Postgres.** The three `raw_*` columns are the filing as filed; `value` is what the filing means. `read_numeric` does the arithmetic during extraction as an exact `Decimal`, the loader sends it like any other column, and the column's `CHECK` re-derives the invariant

```
value = raw_sign × raw_text × 10^raw_scale
```

on the way in. One implementation of the arithmetic, in Python, where the parser can assert on the same number the database will hold; the engine still refuses a row whose `value` disagrees with its own audit trail, which is what a generated column used to provide.

Storing the product rather than deriving it at read time is deliberate. This store's whole job is arithmetic in SQL — `SUM`, `ORDER BY`, ratio, comparison across filings — and deriving it in the SELECT instead (`replace(raw_text,',','')::numeric * …`) would repeat the expression in every query an agent writes and forbid an index on the result.

The trade against `GENERATED ALWAYS`: the loader can now send a wrong `value`, and only the `CHECK` stands between that and the table. Keep the `CHECK`. It costs one expression evaluation per insert — the same one the generated column ran — and without it a parser bug lands a plausible wrong number beside the raw columns that contradict it.

**`raw_sign` is not decoration.** 210 of the 5,051 facts in the seven sampled packages carry `sign="-"` on the element while the element's own text is positive: the filing writes `609` and means `−609`. Without this column the invariant above is simply false, and a sign-flipped figure is the kind of error that reads as plausible.

**`raw_text` and `raw_scale` are the audit trail.** When a figure ever looks wrong by a factor of a thousand, these answer it without re-downloading the filing.

### The key, and why it is a surrogate

**`id bigserial`, not the natural key.** The natural identity of a fact is `(filing_id, role_code, concept, members)` — all four parts, verified: dropping `members` collapses 5,040 rows to 1,632, dropping `concept` to 701, dropping `role_code` to 4,982. That identity is real, but it is 80 bytes wide on average and up to 203, and making it the primary key means every index that leads with it carries all of it.

| design | index bytes at 13M facts |
|---|---|
| `PRIMARY KEY (filing_id, role_code, concept, members)` | 1.24 GB |
| `id` + `INDEX (filing_id, role_code)` | **0.82 GB** |
| `id` + `UNIQUE (filing_id, role_code, concept, members)` | 1.65 GB |

13M is 900 IDX issuers × 4 quarters × 5 years × 720 facts per filing.

**What the surrogate gives up is uniqueness enforcement, and that is a deliberate trade.** Four ways a duplicate could reach this table, and what stops each one today:

| how a duplicate arrives | what stops it |
|---|---|
| the same package uploaded twice | `filing.source_sha256 UNIQUE` — the second filing is rejected and the loader never reaches `fact` |
| the parser emits one cell twice | `assert seen[key] == (value, text)` in `extract_facts` |
| the loader dies mid-run and is retried | one transaction per package — there is no half-written state |
| a revised filing for a period already held | not a duplicate; accepted as a second `filing` on purpose |

All four are covered without a database constraint, so the constraint would be a second line of defence rather than the only one. `ALTER TABLE fact ADD CONSTRAINT … UNIQUE (filing_id, role_code, concept, members)` adds it back on any day that changes — and if duplicates have already crept in, that statement fails and names them, which is itself the audit. Add it the moment a second ingest path exists.

**UUID, not bigserial, would be the wrong surrogate.** It is 16 bytes instead of 8 and random, so inserts scatter across the whole index instead of appending at the end.

**The foreign key points at `role`, not at `filing`.** Same two columns either way, but this version also guarantees `role_code` resolves, so the `JOIN role` that supplies `statement` — the main query filter — cannot silently drop rows. `filing_id` still travels with it, and deletion cascades `filing → role → fact`. The `fact_role` index the FK wants is the same one every query needs.

**`role_code` belongs in that identity even though it separates only 58 of 5,040 rows.** 55 of those carry the same value under both roles and would collapse harmlessly. The other 3 do not:

```
ASII  ShortTermBankLoanAmountInForeignCurrency
    1693000  notes  118000000000000000
    1696000  notes  118000000000
```

The same concept filed at two different scales, a factor of 10⁶ apart. Whichever landed second would win, and which one that is depends on insert order.

`is_instant` is **not** part of the identity: an XBRL element is declared `instant` or `duration` in the taxonomy and cannot be both, so it is functionally determined by `concept`. Confirmed across the seven packages — 5,040 distinct keys with or without it. It stays a column because it is the distinction readers most often get wrong.

When a single value is needed for a concept that appears under several roles, prefer the row whose `statement <> 'notes'`.

---

## 6. `disclosure`

Prose, and the issuer's own names for grid members. Separate from `fact` because the two share no columns: prose has no unit, no scale, no value.

```sql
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
```

Same key shape as `fact`, for the same reasons — and here the surrogate has a second job waiting for it. When prose is chunked for embedding, `disclosure_chunk` points at `id` with one `bigint` column instead of copying four, one of them an array, onto every chunk of every paragraph. That is the case where a wide key stops being free.

Two kinds live here, told apart by `members`:

**Prose** (`members = '{}'`) — accounting policy and note text, 200 to 3,000 characters:

```
role_code    4610000
concept      BasisOfPreparationOfConsolidatedFinancialStatementsTextBlock
label        Dasar penyusunan laporan keuangan konsolidasian
text         Laporan keuangan konsolidasian ini disajikan dalam Rupiah, yang merupakan
             mata uang fungsional Bank. …
```

**Member names** (`members <> '{}'`) — the decoder ring that turns `RelatedParty3Member` into a counterparty a reader recognises. `PartyName`, `CounterpartyName`, `ServiceOrProductName`. Their count varies widely: 149 for ASII, 0 for three of the seven.

**A text fact can contain a number.** `AnnualYieldRateofRupiahLoans` is filed as the string `0.0712`, with no unit and no scale. Never do arithmetic on `disclosure.text`.

**The same uniqueness caveat as `fact` applies here**, and the same remedy: nothing in the database stops two identical disclosure rows, because nothing upstream produces them. Add `UNIQUE (filing_id, role_code, concept, members)` the day a second ingest path exists.

---

## 7. What is not in here

Stated so the boundary is a decision rather than a gap.

- **Prior-period figures.** Deliberate, by rule 3. Ingest the prior filing.
- **Market data.** XBRL carries no share price and no market capitalisation, so P/E, P/BV, dividend yield and peer tables cannot be produced from this store.
- **Company narrative** — what the business does, its history, its management. Not in the DEI in any usable form; a web search at report time covers it. The line: anything the report **cites as data** comes from a filing and is stored here; anything that only **supplies context** may come from the web.
- **Entry point 7** (Collective Investment Contract), unverified — no filing examined.
- **Non-IDR reporters**, unverified — all seven samples report IDR.

---

## 8. Changing the schema

One direction, so the three copies of the schema cannot drift:

```
models (src/shared/models)  ──►  migration (db/migrations/versions)  ──►  db/schema.sql
```

1. Change the mapping in `src/shared/models/`. Name every CHECK constraint and index explicitly; `Base.metadata` names primary keys, unique keys and foreign keys the way PostgreSQL would.
2. `uv run alembic revision --autogenerate -m "<what changes>"` drafts the migration. Read and correct it: autogenerate reports a renamed table or column as a drop plus an add, which loses data, and it does not compare CHECK expressions, so those changes are written by hand.
3. `uv run alembic upgrade head`, then `uv run alembic downgrade -1` and `upgrade head` again, against the local database.
4. Regenerate the offline script from Git Bash: `uv run alembic upgrade head --sql > db/schema.sql`. It also creates and stamps `alembic_version`, so a database built by hand from it continues with the next migration.
5. Commit model, migration and `db/schema.sql` together. `tests/test_migrations.py` fails when `db/schema.sql` is stale, or when the migrated database differs from the models.

The backend container runs `alembic upgrade head` before it starts serving. Postgres no longer runs `db/schema.sql` at first start. A database created before Alembic is adopted with `alembic stamp 0001` followed by `alembic upgrade head`; it keeps its rows.

Prefer additive migrations: a new table or a nullable column. Rename or drop in two releases (add the new shape and copy the data, move the code, then drop the old shape), and take a `pg_dump` before migrating a database whose rows matter.
