# Schema

What Clarifin's fact store holds, what each column means, and what real rows look like.

Written for two readers: a person deciding whether a number can be trusted, and an agent
deciding which query to write. Every example below is a real row from a filing that was
actually parsed — nothing here is invented.

The extraction contract that produces these rows lives in
[EXTRACTION_METHODOLOGY.md](EXTRACTION_METHODOLOGY.md). This document describes the
destination, not the journey.

---

## 1. The shape in one picture

```
filing  ──┬──►  role      ──┬──►  fact         (every reported number)
          │                 │
          └──►  context   ──┴──►  disclosure   (prose, and member names)
```

One uploaded package produces exactly one `filing` row. Everything else hangs off it and
dies with it (`ON DELETE CASCADE`).

Measured across seven filings, one per IDX taxonomy entry point:

| Ticker | FY | Q | role | context | fact | disclosure | of the facts: plain / breakdown |
|---|---|---|---|---|---|---|---|
| ASII | 2026 | 2 | 26 | 408 | 1,917 | 184 | 428 / 1,673 |
| BBCA | 2026 | 2 | 18 | 123 | 1,478 | 39 | 436 / 1,081 |
| BFIN | 2026 | 1 | 14 | 92 | 231 | 99 | 141 / 189 |
| BSDE | 2026 | 2 | 18 | 134 | 364 | 111 | 212 / 263 |
| PANS | 2026 | 2 | 7 | 34 | 156 | 23 | 119 / 60 |
| PNLF | 2026 | 2 | 5 | 59 | 180 | 0 | 74 / 106 |
| PTPP | 2026 | 2 | 9 | 68 | 258 | 0 | 140 / 118 |

Two filings with zero `disclosure` rows are normal, not a failed run. Prose tagging is
optional and some issuers do none.

---

## 2. `filing`

One row per uploaded package. This is the provenance record: everything else in the
database is only meaningful relative to a row here.

```sql
CREATE TABLE filing (
    id                bigserial PRIMARY KEY,
    source_sha256     char(64) UNIQUE NOT NULL,
    source_filename   text NOT NULL,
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

    facts_emitted, facts_plain, facts_dimensional,
    facts_nil_skipped, facts_prior_period_skipped   int NOT NULL,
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
source_filename             BBCAXBRL
source_sha256               247c28443d2ff38f0d77346ca1c42822bc56253d3600b1266940bad4715f61b7
facts_emitted               1517
facts_plain                  436
facts_dimensional           1081
facts_nil_skipped           2425
facts_prior_period_skipped  1549
warnings                    []
```

### Columns that will bite you if you skim

**`conversion_rate` is not a currency flag.** The row above reports in **IDR** and still
carries a rate of 17,880. Branching on `conversion_rate IS NOT NULL` would multiply every
BBCA figure by 17,880. Branch on `currency`:

```sql
-- correct
CASE WHEN currency LIKE '%IDR%' THEN value ELSE value * conversion_rate END
```

**Values are stored as filed, never converted.** A USD reporter's rows are in USD. The
rate is kept so an analyst can convert at read time; converting at write time would break
the `value = raw_text × 10^raw_scale` invariant that lets any figure be traced back to the
filing, and would apply a single reporting-date rate to duration facts that need an average.
No USD filing has been examined yet, so this path is untested.

**`quarter` 4 means the annual filing.** IDX publishes Kuartal I, II, III and Tahunan —
there is no Kuartal IV. `(fiscal_year, quarter)` sorts correctly, which `'FY'` and `'TW1'`
as text do not. What separates an annual filing from a quarterly one is `audit_status`.

**No `period_start` / `period_end`.** They would be exact duplicates of the dates already
on the `CurrentYearDuration` and `CurrentYearInstant` contexts. Read them from `context`.

**`level_of_rounding` is diagnostic only.** Never use it for arithmetic — scale comes from
each fact's own `raw_scale`, and one file can mix scales (earnings per share carries
`scale="0"` while currency figures do not).

**`ticker` is not unique.** A revised filing for a period already present is accepted as a
second row on purpose; `source_sha256` is the only unique key. Re-uploading the same bytes
hits `ON CONFLICT DO NOTHING` and changes nothing, even if the folder was renamed —
the hash covers file contents, not the path.

**All four IDX-IC levels are stored**, because they disagree and the difference decides
which analysis framework applies:

| Ticker | subsector | subindustry |
|---|---|---|
| PNLF | G4. Insurance | **G413. Life Insurance** |
| PANS | G3. Investment Service | **G312. Investment Banking & Brokerage** |
| BSDE | H1. Properties & Real Estate | **H111. Real Estate Development** |
| BFIN | G2. Financing Service | **G211. Consumer Financing** |

Life insurance and general insurance are not the same ratio set.

---

## 3. `role`

One row per role file in the package. Exists so `role_title` is stored 5–26 times per
filing instead of once per fact.

```sql
CREATE TABLE role (
    filing_id   bigint NOT NULL REFERENCES filing(id) ON DELETE CASCADE,
    role_code   text NOT NULL,
    role_title  text NOT NULL,
    statement   text NOT NULL CHECK (statement IN
                ('balance_sheet','income_statement','equity','cash_flow','notes')),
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

**`statement` is the second digit of `role_code`**, mapped through six entries and nothing
else. No sector knowledge, no per-entry-point lookup table.

| digit | statement |
|---|---|
| 2 | `balance_sheet` |
| 3 | `income_statement` |
| 4 | `equity` |
| 5 | `cash_flow` |
| 6 | `notes` |

Digit 1 belongs to the DEI role, which is read into `filing` and emits no facts. Digits
7–9 have never been observed; an unrecognised digit is recorded as `unknown` with a
warning rather than aborting the package.

**`_BD` in the title means a breakdown grid** — property by asset class, deposits by
currency, borrowings by creditor. It is descriptive, not structural: dimensional facts are
*not* confined to `_BD` roles. In this filing the statement of changes in equity
(`4410000`, no `_BD`) contributes 910 dimensional facts on its own, more than every `_BD`
role combined. Never route parsing on the suffix.

**`statement = 'notes'` is not "the unimportant part".** For BBCA the notes roles hold the
loan write-off (`4614100`) and the CASA components:

```
4614100   Penghapusbukuan       1,701,174,000,000
4621100   Giro                440,796,760,000,000
4622100   Tabungan            635,057,569,000,000
4623100   Deposito berjangka  192,970,355,000,000
```

Any query that filters to the three primary statements silently loses these.

---

## 4. `context`

One row per distinct `contextRef`. Holds the period resolution and the breakdown
coordinates, so neither is repeated on every fact.

```sql
CREATE TABLE context (
    filing_id     bigint NOT NULL REFERENCES filing(id) ON DELETE CASCADE,
    context_ref   text NOT NULL,
    base          text NOT NULL,
    period_start  date,
    period_end    date NOT NULL,
    is_instant    boolean NOT NULL,
    members       text[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (filing_id, context_ref)
);
```

Real rows:

```
context_ref   CurrentYearDuration
base          CurrentYearDuration    period 2026-01-01 → 2026-06-30   is_instant false   members {}

context_ref   CurrentYearInstant
base          CurrentYearInstant     period NULL → 2026-06-30         is_instant true    members {}

context_ref   CurrentYearDuration_4611000_CarryingAmountGrossMember_LandDirectlyOwnedMember
base          CurrentYearDuration    period 2026-01-01 → 2026-06-30   is_instant false
members       {CarryingAmountGrossMember, LandDirectlyOwnedMember}
```

A `contextRef` decomposes as `<base>_<role_code>_<Member…>`. The role code is dropped —
it is already on the fact — and the rest becomes `members`.

**`period_start` is NULL exactly when `is_instant` is true.** Balance-sheet positions are
points in time and have no start.

**Only two bases exist in the store**: `CurrentYearDuration` and `CurrentYearInstant`.
Prior-period facts are not stored at all — a prior figure belongs to the filing that
reported it as current. To compare against FY2025, ingest the FY2025 filing.

**`members` length is the level in the grid hierarchy.** For BBCA:

| members | rows | meaning |
|---|---|---|
| 0 | 436 | grand total — the plain fact |
| 1 | 939 | subtotal |
| 2 | 142 | leaf cell |

**A naive `SUM(value)` over a breakdown double-counts.** Filter to one level, or to
`members = '{}'` for totals only, which reproduces the store as it behaved before
breakdowns were ingested.

---

## 5. `fact`

Every reported number.

```sql
CREATE TABLE fact (
    filing_id    bigint NOT NULL,
    role_code    text   NOT NULL,
    concept      text   NOT NULL,
    context_ref  text   NOT NULL,
    label        text,
    unit         text   NOT NULL,
    value        numeric NOT NULL,
    raw_text     text   NOT NULL,
    raw_scale    int    NOT NULL,
    PRIMARY KEY (filing_id, role_code, concept, context_ref),
    FOREIGN KEY (filing_id, role_code)   REFERENCES role(filing_id, role_code)      ON DELETE CASCADE,
    FOREIGN KEY (filing_id, context_ref) REFERENCES context(filing_id, context_ref) ON DELETE CASCADE
);
```

A plain fact:

```
role_code    4322000
concept      InterestIncome
label        Pendapatan bunga
context_ref  CurrentYearDuration
unit         IDR
value        49765390000000
raw_text     49,765,390
raw_scale    6
```

A breakdown cell:

```
role_code    4410000
concept      BalanceBeforeRestatementAtBeginningOfPeriod
label        NULL
context_ref  CurrentYearInstant_4410000_CommonStocksMember
unit         IDR
value        1540938000000
raw_text     1,540,938
raw_scale    6
```

**`label` is the Indonesian label read from the fact's own table row.** It is what makes
concept lookup a `ILIKE` instead of a vector search, and every hit is guaranteed to exist
in that filing rather than being a nearest neighbour:

```sql
SELECT concept, label, value FROM fact WHERE label ILIKE '%bunga%';
--  InterestIncome      Pendapatan bunga
--  InterestExpenses    Beban bunga
--  InterestPayables    Utang bunga
```

This matters because `InterestIncome`, `InterestIncomeFromSharia` and
`RevenueFromFundManagementAsMudharib` are neighbours by meaning and different by
accounting. A near-miss does not raise an error; it returns a plausible wrong number.

**`label` is NULL on every breakdown cell, deliberately.** A grid has several header axes
and no single row label — for the first row of each group the HTML yields the *group*
heading rather than the row's own, so any string pulled from that geometry is one axis
picked arbitrarily. `members` is the precise identity and needs no HTML at all.

**`concept` carries no namespace prefix.** The filing tags it `idx-cor:InterestIncome`;
the store holds `InterestIncome`. Every fact in every filing comes from the one `idx-cor`
namespace — `idx-dei` exists only in `1000000.html`, which produces no facts — so the prefix
distinguishes nothing and would appear in every `WHERE concept = …` for free. The 1,229
distinct local names across the seven sampled packages are unique without it.

**`unit` lives here, not on a concept table.** It is `IDR` for almost everything and
`IDRPerShares` for per-share figures today, but a USD reporter makes it `USD` — the unit
belongs to the fact, not to the concept.

**`raw_text` and `raw_scale` are the audit trail.** When a figure ever looks wrong by a
factor of a thousand, these two answer it without re-downloading the filing.
`value = raw_text × 10^raw_scale` always holds.

**The same concept legitimately appears under several roles.** `PropertyPlantAndEquipment`
sits in both the balance sheet and the PPE note with matching values, which is why
`role_code` is part of the primary key. When a single value is needed, prefer the row whose
`statement <> 'notes'`.

---

## 6. `disclosure`

Prose, and the issuer's own names for grid members. Separate from `fact` because the two
share no columns: prose has no unit, no scale, no value.

```sql
CREATE TABLE disclosure (
    id           bigserial PRIMARY KEY,
    filing_id    bigint NOT NULL,
    role_code    text   NOT NULL,
    concept      text   NOT NULL,
    context_ref  text   NOT NULL,
    label        text,
    text         text   NOT NULL,
    UNIQUE (filing_id, role_code, concept, context_ref),
    FOREIGN KEY (filing_id, role_code)   REFERENCES role(filing_id, role_code)      ON DELETE CASCADE,
    FOREIGN KEY (filing_id, context_ref) REFERENCES context(filing_id, context_ref) ON DELETE CASCADE
);
```

Two kinds live here, told apart by the context's `members`:

**Prose** (`members = '{}'`) — accounting policy and note text, 200 to 3,000 characters:

```
role_code    4610000
concept      BasisOfPreparationOfConsolidatedFinancialStatementsTextBlock
label        Dasar penyusunan laporan keuangan konsolidasian
text         Laporan keuangan konsolidasian ini disajikan dalam Rupiah, yang merupakan
             mata uang fungsional Bank. …
```

**Member names** (`members <> '{}'`) — the decoder ring that turns `RelatedParty3Member`
into a counterparty a reader recognises. `PartyName`, `CounterpartyName`,
`ServiceOrProductName`. Their count varies widely: 149 for ASII, 0 for three of the seven.

**A text fact can contain a number.** `AnnualYieldRateofRupiahLoans` is filed as the string
`0.0712`, with no unit and no scale. Never do arithmetic on `disclosure.text`.

The surrogate `id` exists because a future `disclosure_chunk` table will point at these
rows when prose is chunked for embedding. `fact` has no surrogate key because nothing
references a fact row.

---

## 7. Queries an agent will actually write

```sql
-- the income statement of one filing
SELECT f.concept, f.label, f.value
FROM fact f JOIN role r USING (filing_id, role_code)
JOIN context c USING (filing_id, context_ref)
WHERE f.filing_id = $1 AND r.statement = 'income_statement' AND c.members = '{}';

-- find a concept without knowing its taxonomy name
SELECT DISTINCT concept, label FROM fact
WHERE filing_id = $1 AND label ILIKE '%' || $2 || '%';

-- coverage: which periods are held for a ticker
SELECT fiscal_year, quarter, audit_status FROM filing
WHERE ticker = $1 ORDER BY fiscal_year DESC, quarter DESC;

-- the latest filing per issuer, as a view
CREATE VIEW issuer AS
SELECT DISTINCT ON (ticker)
       ticker, entity_name, entry_point, entity_main_industry,
       sector, subsector, industry, subindustry, controlling_shareholder,
       fiscal_year, quarter
FROM filing
ORDER BY ticker, fiscal_year DESC, quarter DESC, ingested_at DESC;

-- one row of a breakdown grid: columns are concepts, rows are member sets
SELECT f.concept, f.value
FROM fact f JOIN context c USING (filing_id, context_ref)
WHERE f.filing_id = $1 AND f.role_code = '4611000'
  AND c.members @> ARRAY['LandDirectlyOwnedMember','CarryingAmountGrossMember'];
```

There is **no `issuer` table**, only that view. In the current data `ticker → entity_name`
happens to hold, but that is an artefact of one filing per issuer, not a constraint:
companies rename — the DEI even carries a field for explaining a name change — and sectors
get reclassified. Storing the name on a mutable issuer row would make a FY2024 report cite
a 2026 name. The filing keeps the name as filed, which is what equity research must cite.

A real `issuer` table earns its place only when there is data no filing contains: listing
date, shares outstanding, price.

---

## 8. What is not in here

Stated so the boundary is a decision rather than a gap.

- **Prior-period figures.** Deliberate, by rule 3. Ingest the prior filing.
- **Market data.** XBRL carries no share price and no market capitalisation, so P/E, P/BV,
  dividend yield and peer tables cannot be produced from this store.
- **Company narrative** — what the business does, its history, its management. Not in the
  DEI in any usable form; a web search at report time covers it. The line: anything the
  report **cites as data** comes from a filing and is stored here; anything that only
  **supplies context** may come from the web.
- **Entry point 7** (Collective Investment Contract), unverified — no filing examined.
- **Non-IDR reporters**, unverified — all seven samples report IDR.
