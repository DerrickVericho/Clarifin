# Filings

Column-level detail for the filings scope (`filing`, `role`, `fact`, `disclosure`): type, nullability, meaning, a real row, and the traps. Relations to other scopes are in [SCHEMA.md](SCHEMA.md). The extraction contract that produces these rows is in [EXTRACTION_METHODOLOGY.md](../EXTRACTION_METHODOLOGY.md).

Types follow `src/shared/models/financial_report.py`. If this file and the migrations disagree, the migrations win. Every example is a real row from a parsed filing.

---

## 1. `filing`

One row per uploaded package; the provenance record every other row hangs off.

| column | type | null | constraint / default | meaning |
|---|---|---|---|---|
| `id` | `bigint` | no | PK, generated | surrogate key |
| `source_sha256` | `char(64)` | no | `UNIQUE` | hash of the package contents; the filing identity |
| `ingested_at` | `timestamptz` | no | `now()` | load time |
| `ticker` | `text` | no | | IDX ticker; **not unique** |
| `entity_name` | `text` | no | | issuer name as filed |
| `fiscal_year` | `int` | no | | reporting year |
| `quarter` | `smallint` | no | `BETWEEN 1 AND 4` | 1–3 quarterly, 4 = annual |
| `entry_point` | `char(1)` | no | | IDX taxonomy entry point |
| `entity_main_industry` | `text` | no | | main industry, as filed |
| `sector` / `subsector` / `industry` / `subindustry` | `text` | no | | the four IDX-IC levels |
| `controlling_shareholder` | `text` | yes | | as filed |
| `currency` | `text` | no | | reporting currency; branch on this |
| `conversion_rate` | `numeric` | yes | | rate as filed; **not a currency flag** |
| `level_of_rounding` | `text` | no | | diagnostic only |
| `audit_status` | `text` | no | | separates annual from quarterly |
| `auditor_opinion` | `text` | yes | | NULL when unaudited |
| `warnings` | `jsonb` | no | `'[]'` | the only run counter stored |

```
ticker                      BBCA
entity_name                 PT Bank Central Asia Tbk.
fiscal_year / quarter       2026 / 2
entry_point                 4
entity_main_industry        Keuangan dan Syariah / Financial and Sharia
sector … subindustry        G. Financials · G1. Banks · G11. Banks · G111. Banks
controlling_shareholder     National Corporation
currency                    Rupiah / IDR
conversion_rate             17880.00000
level_of_rounding           Jutaan / In Million
audit_status                Tidak Diaudit / Unaudit
auditor_opinion             NULL
source_sha256               247c28443d2ff38f0d77346ca1c42822bc56253d3600b1266940bad4715f61b7
warnings                    []
```

**Traps**

- **`conversion_rate` is not a currency flag.** The IDR row above still carries 17,880. Branch on `currency`: `CASE WHEN currency LIKE '%IDR%' THEN value ELSE value * conversion_rate END`.
- **Values are stored as filed, never converted.** Converting at write time would apply one reporting-date rate to duration facts that need an average. No USD filing has been examined; this path is untested.
- **`quarter = 4` is the annual filing.** IDX has no Kuartal IV. `(fiscal_year, quarter)` sorts correctly.
- **No `period_start` / `period_end`.** Only the current period is kept, so `(fiscal_year, quarter)` names it and `fact.is_instant` picks instant vs duration. Duration facts are year-to-date: a Q2 filing reports six months.
- **`level_of_rounding` is never used for arithmetic.** Scale comes from each fact's `raw_scale`; one file can mix scales.
- **`ticker` is not unique.** A revised filing is accepted as a second row on purpose. Re-uploading the same bytes is a no-op (`ON CONFLICT DO NOTHING`), even from a renamed folder. The upload filename is not stored; the run report keeps it.
- **`warnings` is the only run counter stored.** Why the others are not: [EXTRACTION_METHODOLOGY.md](../EXTRACTION_METHODOLOGY.md), the paragraph after "nothing else does".
- **All four IDX-IC levels are stored** because they disagree, and the deepest one decides the analysis framework:

| Ticker | subsector | subindustry |
|---|---|---|
| PNLF | G4. Insurance | **G413. Life Insurance** |
| PANS | G3. Investment Service | **G312. Investment Banking & Brokerage** |
| BSDE | H1. Properties & Real Estate | **H111. Real Estate Development** |
| BFIN | G2. Financing Service | **G211. Consumer Financing** |

---

## 2. `role`

One row per role file in the package, so `role_title` is stored once per role instead of once per fact.

| column | type | null | constraint / default | meaning |
|---|---|---|---|---|
| `filing_id` | `bigint` | no | PK, FK `filing(id)` cascade | parent filing |
| `role_code` | `text` | no | PK | seven-digit role number |
| `role_title` | `text` | no | | title as filed |
| `statement` | `text` | no | `balance_sheet`, `income_statement`, `equity`, `cash_flow`, `notes`, `unknown` | from the second digit of `role_code` |

```
4220000  balance_sheet     [4220000] Statement of financial position presented using order of liquidity - Financial and Sharia Industry
4322000  income_statement  [4322000] Statement of profit or loss and other comprehensive income, … - Financial and Sharia Industry
4410000  equity            [4410000] Statement of changes in equity - Financial and Sharia Industry
4510000  cash_flow         [4510000] Statement of cash flows, direct method - Financial and Sharia Industry
4611000  notes             [4611000_BD] Notes to the financial statements - Property, Plant, and Equipement (breakdown) - …
```

**`statement` mapping**: second digit `2` balance_sheet, `3` income_statement, `4` equity, `5` cash_flow, `6` notes. Digit `0` is the DEI role `1000000`, read into `filing`, no facts. Any other digit is stored as `unknown` with a warning. No sector or entry-point lookup.

**Traps**

- **`_BD` in the title is descriptive, not structural.** Dimensional facts also live outside `_BD` roles: BBCA's equity statement (`4410000`) alone holds 910 of them. Never route parsing on the suffix.
- **`notes` is not the unimportant part.** BBCA's loan write-off (`4614100`) and CASA components (`4621100` Giro, `4622100` Tabungan, `4623100` Deposito berjangka) live there. Filtering to the primary statements silently loses them.

---

## 3. `fact`

Every reported number.

| column | type | null | constraint / default | meaning |
|---|---|---|---|---|
| `id` | `bigint` | no | PK, generated | surrogate key (section 6) |
| `filing_id` | `bigint` | no | FK `role` cascade | parent filing |
| `role_code` | `text` | no | FK `role` cascade | the role that reported it |
| `concept` | `text` | no | | element name without the `idx-cor:` prefix |
| `members` | `text[]` | no | `'{}'` | breakdown coordinates, in filed order |
| `is_instant` | `boolean` | no | | instant vs year-to-date duration |
| `label` | `text` | yes | | Indonesian row label; NULL on breakdown cells |
| `unit` | `text` | no | | `IDR`, `IDRPerShares`, … |
| `raw_text` | `text` | no | | number as printed |
| `raw_scale` | `int` | no | | power of ten as filed |
| `raw_sign` | `smallint` | no | `IN (1, -1)`, default 1 | sign attribute as filed |
| `value` | `numeric` | no | `= raw_sign × raw_text × 10^raw_scale` | the number the filing means |

Index: `fact_filing_id_role_code_idx (filing_id, role_code)`.

```
                plain fact            breakdown cell
role_code       4322000               4410000
concept         InterestIncome        BalanceBeforeRestatementAtBeginningOfPeriod
label           Pendapatan bunga      NULL
members         {}                    {CommonStocksMember}
is_instant      false                 true
unit            IDR                   IDR
raw_text        49,765,390            1,540,938
raw_scale       6                     6
raw_sign        1                     1
value           49765390000000        1540938000000
```

**Traps**

- **`label` makes lookup an `ILIKE`, not a vector search.** `WHERE label ILIKE '%bunga%'` returns `InterestIncome`, `InterestExpenses`, `InterestPayables`, each guaranteed to exist in that filing. Neighbours by meaning (`InterestIncome` vs `InterestIncomeFromSharia`) are different by accounting; a near miss returns a plausible wrong number.
- **`label` is NULL on every breakdown cell, deliberately.** A grid has several header axes and no single row label; `members` is the identity.
- **A naive `SUM(value)` over a breakdown double-counts.** `cardinality(members)` is the level: for BBCA 0 = 436 totals, 1 = 939 subtotals, 2 = 142 leaf cells. Filter to one level, or `members = '{}'` for totals.
- **`members` order is as filed, never re-sorted.** Match on content with `@>` unless you mean the exact cell.
- **`concept` has no namespace prefix.** Every fact comes from `idx-cor`; the 1,229 local names across seven packages are unique without it.
- **`unit` belongs to the fact**, not to the concept: a USD reporter makes it `USD`.
- **`value` is computed in Python and checked by Postgres.** `read_numeric` computes an exact `Decimal`; the `CHECK` re-derives it on insert and rejects a disagreeing row. Keep the `CHECK`: it is the only thing between a parser bug and a wrong number beside raw columns that contradict it. It is stored, not derived at read time, so queries stay short and the result can be indexed.
- **`raw_sign` matters.** 210 of 5,051 facts in the samples file `609` and mean `−609`.
- **`raw_text` and `raw_scale` are the audit trail** for a figure that looks off by a factor of a thousand.
- **Prior-period facts are not stored.** Compare years by ingesting the earlier filing.
- When one value is needed for a concept reported under several roles, prefer the row whose `statement <> 'notes'`.

---

## 4. `disclosure`

Prose, and the issuer's own names for grid members. Separate from `fact` because prose has no unit, scale or value.

| column | type | null | constraint / default | meaning |
|---|---|---|---|---|
| `id` | `bigint` | no | PK, generated | surrogate key; future `disclosure_chunk` points here |
| `filing_id` | `bigint` | no | FK `role` cascade | parent filing |
| `role_code` | `text` | no | FK `role` cascade | the role that reported it |
| `concept` | `text` | no | | element name without prefix |
| `members` | `text[]` | no | `'{}'` | `{}` = prose, otherwise a member name |
| `is_instant` | `boolean` | no | | as on `fact` |
| `label` | `text` | yes | | Indonesian row label |
| `text` | `text` | no | | the disclosed text |

Index: `disclosure_filing_id_role_code_idx (filing_id, role_code)`.

```
role_code    4610000
concept      BasisOfPreparationOfConsolidatedFinancialStatementsTextBlock
label        Dasar penyusunan laporan keuangan konsolidasian
text         Laporan keuangan konsolidasian ini disajikan dalam Rupiah, …
```

**Traps**

- **Two kinds share the table.** Prose (`members = '{}'`) is policy and note text, 200–3,000 characters. Member names (`members <> '{}'`: `PartyName`, `CounterpartyName`, `ServiceOrProductName`) turn `RelatedParty3Member` into a name a reader recognises; 149 for ASII, 0 for three of seven samples.
- **Zero rows is normal.** Prose tagging is optional.
- **Never do arithmetic on `text`.** `AnnualYieldRateofRupiahLoans` is filed as the string `0.0712`, with no unit or scale.
- **No `UNIQUE` constraint**, same as `fact` (section 6).

---

## 5. Why there is no `context` table

A `contextRef` is a concatenation of values already stored on the fact:

```
CurrentYearDuration _ 4611000 _ CarryingAmountGrossMember _ LandDirectlyOwnedMember
└──── base ───────┘  └─ role ┘ └──────────── members ─────────────────────────────┘
```

| part | column |
|---|---|
| base | `is_instant` (only two bases are kept) |
| role | `role_code` |
| members | `members` |

`"_".join([base, role_code] + members)` reproduces the original string for all 5,051 kept elements in the seven samples, so nothing is lost. Both bases resolve to the same two DEI dates, constant per filing, so a `context` table would have repeated two dates 123–408 times per filing.

---

## 6. Fact identity and the surrogate key

Applies to `fact` and `disclosure`.

**Natural identity is `(filing_id, role_code, concept, members)`.** Dropping any part collapses rows (5,040 distinct keys; without `members` 1,632, without `concept` 701, without `role_code` 4,982). `is_instant` is not part of it: it is determined by `concept`.

`role_code` is needed even though it separates only 58 rows, because 3 of them differ in value. ASII files `ShortTermBankLoanAmountInForeignCurrency` under `1693000` as `118000000000000000` and under `1696000` as `118000000000`.

**The primary key is a `bigint` surrogate because the natural key is wide** (80 bytes on average, up to 203):

| design | index bytes at 13M facts* |
|---|---|
| `PRIMARY KEY (filing_id, role_code, concept, members)` | 1.24 GB |
| `id` + `INDEX (filing_id, role_code)` | **0.82 GB** |
| `id` + `UNIQUE (filing_id, role_code, concept, members)` | 1.65 GB |

\*900 issuers × 4 quarters × 5 years × 720 facts. UUID would be 16 bytes and random, scattering inserts.

**Uniqueness is enforced upstream, not by a constraint:**

| how a duplicate arrives | what stops it |
|---|---|
| same package uploaded twice | `filing.source_sha256 UNIQUE` |
| parser emits one cell twice | `ConflictingFactException` in `extract_facts` |
| loader dies and is retried | one transaction per package |
| revised filing for a held period | not a duplicate; a second `filing` on purpose |

Add `UNIQUE (filing_id, role_code, concept, members)` the day a second ingest path exists. If duplicates already crept in, that statement fails and names them.

**The foreign key points at `role`, not `filing`**, so every `role_code` resolves and the `JOIN role` that supplies `statement` cannot drop rows.

---

## 7. Measured volumes

Seven filings, one per IDX taxonomy entry point (not financial advice):

| Ticker | FY | Q | role | fact | disclosure | fact: plain / breakdown |
|---|---|---|---|---|---|---|
| ASII | 2026 | 2 | 26 | 1,917 | 184 | 428 / 1,673 |
| BBCA | 2026 | 2 | 18 | 1,478 | 39 | 436 / 1,081 |
| BFIN | 2026 | 1 | 14 | 231 | 99 | 141 / 189 |
| BSDE | 2026 | 2 | 18 | 364 | 111 | 212 / 263 |
| PANS | 2026 | 2 | 7 | 156 | 23 | 119 / 60 |
| PNLF | 2026 | 2 | 5 | 180 | 0 | 74 / 106 |
| PTPP | 2026 | 2 | 9 | 258 | 0 | 140 / 118 |

---

## 8. What is not in here

A decision, not a gap.

- **Prior-period figures.** By rule 3. Ingest the prior filing.
- **Market data.** XBRL has no price or market cap, so no P/E, P/BV, dividend yield or peer tables.
- **Company narrative.** Not in the DEI in usable form; a web search at report time covers it. Anything the report **cites as data** comes from a filing; anything that only **supplies context** may come from the web.
- **Entry point 7** (Collective Investment Contract): unverified, no filing examined.
- **Non-IDR reporters**: unverified, all seven samples report IDR.
