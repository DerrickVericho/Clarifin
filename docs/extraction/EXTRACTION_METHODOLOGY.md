# Extraction Methodology

The contract between an IDX filing package and Clarifin's fact store.

This document is written to be executed. Every step is mandatory unless marked optional, and every rule is stated as MUST / MUST NOT. Facts about the taxonomy itself live in [TAXONOMY.md](TAXONOMY.md); the tables the output lands in live in [schema/SCHEMA.md](../schema/SCHEMA.md), [schema/FILINGS.md](../schema/FILINGS.md) and [`db/schema.sql`](../../db/schema.sql). Neither is repeated here.

The reference implementation is [`notebook/extract_bbca.ipynb`](../../notebook/extract_bbca.ipynb). Every count in this document was measured by running that notebook's functions over all seven sampled packages, not estimated.

The seven-filing measurements below came from specific IDX filing versions. The repository includes one BBCA filing in `data-test/BBCAXBRL.zip` for automated regression tests; the other six are historical measurements, not test inputs. Filing data can be obtained from IDX's [Financial and Annual Reports page](https://www.idx.co.id/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan/), but another revision may produce different counts and digests. See the [test fixture description](../../README.md#filing-data-for-tests).

---

## 0. What this produces

One filing package in, four row sets out:

```
filing package  →  extract_filing(pkg)          →  1 × filing row  +  the contextRef → period map
                →  extract_facts(pkg, contexts) →  N × fact dicts  +  run counters
                                                     ↓ shaping
                                       role · fact · disclosure
```

Measured across the seven sampled filings, one per entry point:

| Entry point | Pkg | Role files | Tagged | Rule 1 nil | Rule 3 prior | Emitted | plain / grid | numeric / text |
|---|---|---|---|---|---|---|---|---|
| 1 General | ASII | 33 | 11,795 | 7,418 | 2,269 | **2,101** | 428 / 1,673 | 1,917 / 184 |
| 2 Property | BSDE | 35 | 11,588 | 10,583 | 527 | **475** | 212 / 263 | 364 / 111 |
| 3 Infrastructure | PTPP | 20 | 10,768 | 10,204 | 306 | **258** | 140 / 118 | 258 / 0 |
| 4 Financial and Sharia | BBCA | 23 | 5,491 | 2,425 | 1,549 | **1,517** | 436 / 1,081 | 1,478 / 39 |
| 5 Securities | PANS | 15 | 6,593 | 6,234 | 180 | **179** | 119 / 60 | 156 / 23 |
| 6 Insurance | PNLF | 10 | 3,582 | 3,148 | 254 | **180** | 74 / 106 | 180 / 0 |
| 8 Financing | BFIN | 19 | 7,743 | 7,063 | 349 | **330** | 141 / 189 | 231 / 99 |
| | | **155** | **57,560** | **47,075** | **5,434** | **5,040** | 1,550 / 3,490 | 4,584 / 456 |

**~180 to ~2,100 facts per filing, of which 74–436 are plain.** The two bands matter separately: grid cells scale with how many breakdown tables an issuer fills in, plain facts do not. If a run emits tens of thousands, a filter is not being applied. If it emits fewer than ~70 plain facts, something failed silently.

Treat this as a sanity band, not a per-sector expectation. Volume follows how much of the taxonomy template an individual issuer populates, which varies more between two issuers than between two entry points.

---

## 1. Scope

**In scope**
- Numeric facts (`ix:nonFraction`) from every role file except the DEI
- Prose and member names (`ix:nonNumeric`) from the same files, in the same pass
- Dimensional breakdown cells, with their grid coordinates
- Filing-level metadata from the DEI role

**Out of scope — do not extract, do not store**
- Every prior-period comparative (rule 3). To get FY2025, ingest the FY2025 filing.
- The rendered PDF and the Excel export. Do not parse either.
- Market data. XBRL contains no share price and no market capitalisation, so P/E, P/BV, dividend yield and peer comparison cannot be produced from this pipeline.
- Anything narrative that is not tagged — what the company actually does, recent events. That is a web search at report time, not a column here.

---

## 2. Input contract

A filing package is a directory containing the unpacked contents of one issuer's `inlineXBRL.zip` for one period:

```
<package>/
    1000000.html          ← DEI, always present
    <role_code>.html      ← one file per presentation role
    ...
```

The package's location and directory name carry no meaning. Issuer, period and entry point are read from the files inside, never inferred from a path.

The directory MUST contain `1000000.html`. If it does not, abort — nothing else can be interpreted without it.

MUST NOT use `glob` on a path that may contain `[` or `]`. Brackets are character-class syntax and the match silently returns nothing. Use `os.listdir` or `pathlib`, or `glob.escape()`.

A `role_code` is the filename minus `.html`, **suffix included**. `1634000a` and `4611000PY` keep their suffix: it appears inside the `contextRef` of every dimensional fact in that file, so stripping it breaks the round trip in #3 rule 2.

---

## 3. The three rules

Applied in this order, to numbers and prose alike, in one pass. They know nothing about sectors, so they need no per-sector maintenance.

| | rule | drops |
|---|---|---|
| 1 | no `xsi:nil` placeholders | 47,075 of 57,560 tagged elements (82%) |
| 2 | split the `contextRef`, keep the members | **nothing** — this rule *parses* |
| 3 | current period only | 5,434 prior-period comparatives |

### Rule 1 — Drop empty placeholders

```python
if el.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true":
    drop
```

Most of a role file is taxonomy line items the issuer did not report. Keeping them would put ~47,000 phantom rows into the store for the seven samples alone, and would make "does this issuer report account X?" unanswerable.

After this rule, `scale` is guaranteed present on every numeric survivor — it appears on exactly the non-nil elements and nowhere else.

### Rule 2 — Split the contextRef, keep the members

A `contextRef` is `<base>_<role_code>_<Member>[_<Member>…]`:

```
CurrentYearDuration_4611000_CarryingAmountGrossMember_LandDirectlyOwnedMember
|------- base ------|- role -|------------- members --------------------|
```

```python
base, *rest = context_ref.split("_")
members = rest[1:]  # rest[0] is the role code, already on the fact
```

**This rule drops no data.** Discarding any `contextRef` containing `_` would throw away 3,490 breakdown cells across the seven samples — 69% of everything kept. A grid cell is not noise: it is deposits by currency, equity movement by component, PPE by class. Those tables have no other representation in the filing.

The full string MUST NOT be stored. Rejoining `base`, `role_code` and `members` reproduces it exactly on all 5,051 kept elements across the seven samples, which makes it reconstructible rather than storable (schema/FILINGS.md #5).

`members` order is **as filed** and MUST NOT be re-sorted, so two rows meaning the same cell compare equal. `len(members)` is the level in the grid hierarchy:

| `len(members)` | meaning | count in the samples |
|---|---|---|
| 0 | grand total — the plain fact | 1,550 |
| 1 | subtotal | 2,249 |
| 2 | leaf cell | 1,241 |

A naive `SUM(value)` across levels therefore double-counts. Filter to one level, or to `members = '{}'` for totals only.

### Rule 3 — Current period only

```python
CURRENT = {"CurrentYearDuration", "CurrentYearInstant"}
if base not in CURRENT:
    drop
```

A prior-period figure belongs to the filing that reported it as current. To get FY2025, ingest the FY2025 filing. That gives `(ticker, period)` exactly one authoritative source instead of several comparatives that may quietly disagree after a restatement.

The consequence to state plainly: **a rollforward cannot be reconciled inside a single filing.** The opening balance is `PriorEndYearInstant` and is dropped. It stays derivable (`opening = closing − movements`), and the prior filing reports it directly as its closing.

All seven contextRef names in the IDX vocabulary MUST still be *resolved* even though only two survive, so that an unrecognised name can be told apart from a recognised one that simply does not pass rule 3. An unresolvable name is dropped **with a warning**, never guessed.

### Why not select by role instead

A list of "important" roles would need a different list per sector — the hardcoded table TAXONOMY.md #4 warns against — and it loses data silently. In a Financial-entry-point filing the loans note role `4614100` is not a primary statement, yet it is the only place non-performing loans and write-offs appear. The three rules keep it without anyone knowing in advance that banks need it.

---

## 4. Extraction 1 of 2 — `extract_filing(pkg)`

**The fixed half.** Reads `1000000.html` and nothing else. The same code runs for every sector: the 41 DEI fields do not vary by entry point, which is what makes this a fixed field list rather than a parser.

Returns `(filing, contexts)`. Both are real outputs — `extract_facts` cannot resolve a single fact without `contexts`, and only the DEI can build it.

### Step 1 — Parse as XML

```python
root = etree.parse(path, etree.XMLParser(recover=True, huge_tree=True)).getroot()
```

MUST NOT use an HTML parser and MUST NOT use regular expressions on the markup. An HTML parser lowercases attribute names, turning `unitRef` into `unitref` and `contextRef` into `contextref`, so every subsequent lookup misses — silently, returning `None` rather than raising.

### Step 2 — Read the DEI fields

Collect both `ix:nonNumeric` (40 text fields) and `ix:nonFraction` (1 numeric field, the conversion rate) in one pass. A field tagged `xsi:nil` MUST map to `None` rather than be absent: a missing key means the taxonomy never defined it, a `None` means the issuer left it blank.

41 fields in, **21 kept**. A field earns a column only if a query or the report uses it:

| group | fields |
|---|---|
| identity and period | ticker, entity name, the period fields |
| routing | entry point, and **all four** IDX-IC levels |
| money | currency, conversion rate, level of rounding |
| trust | audit status, auditor opinion |
| ownership | `ControllingShareholderInformation` |

All four classification levels, because `subsector` and `subindustry` differ in **7 of the 7** samples and the difference decides the analysis framework.

Four prior-period dates are **parsed but never stored**: `PriorYearEndDate`, `PriorPeriodStartDate`, `PriorPeriodEndDate`, `Prior2YearEndDate`. Rule 3 discards every fact that would use them. They exist only so an unrecognised context raises a warning instead of being waved through.

Dropped entirely: the auditor block beyond the opinion, the BAPEPAM compliance flags, and `TypeOfEntity` (identical in all seven, so it carries no information).

### Step 3 — Derive the period

```
fiscal_year = CurrentPeriodEndDate.year
quarter     = {"Kuartal I": 1, "Kuartal II": 2, "Kuartal III": 3, "Tahunan": 4}
```

matched against `PeriodOfFinancialStatementsSubmissions`. IDX publishes no *Kuartal IV* — the annual filing is the fourth, and `audit_status` is what separates it from a quarterly one.

`period_start` and `period_end` are **not** stored. Rule 3 keeps only the current period, so `(fiscal_year, quarter)` names it and a stored date would duplicate what the contexts say.

Every DEI date is tagged `format="ixt:datelongus"` and parses with `%B %d, %Y`.

### Step 4 — Establish the entry point

The first character of every `role_code` other than `1000000`, which must agree across the package. The role codes are the only source of `entry_point`. `EntityMainIndustry` is stored as read (`filing.entity_main_industry`) and is not compared against the digit.

MUST NOT derive it from `Sector` or `Subsector`. Those describe the business, not the statement layout, and because the same subsector maps to more than one entry point, no lookup table can be built in either direction.

- Digits disagree with each other → abort. The package is mixed or corrupt.
- Digit is `7` (Collective Investment Contract) → abort with "entry point not verified".

### Step 5 — Resolve contexts to dates

| contextRef | period_start | period_end | is_instant | kept by rule 3 |
|---|---|---|---|---|
| `CurrentYearDuration` | `CurrentPeriodStartDate` | `CurrentPeriodEndDate` | false | **yes** |
| `CurrentYearInstant` | — | `CurrentPeriodEndDate` | true | **yes** |
| `PriorYearDuration` | `PriorPeriodStartDate` | `PriorPeriodEndDate` | false | no |
| `PriorYearInstant` | — | `PriorPeriodEndDate` | true | no |
| `PriorEndYearDuration` | 1 Jan of the prior fiscal year | `PriorYearEndDate` | false | no |
| `PriorEndYearInstant` | — | `PriorYearEndDate` | true | no |
| `Prior2YearsInstant` | — | `Prior2YearEndDate` | true | no |

`period_start` is `None` exactly when `is_instant` is true — a balance sheet position is a point in time and has no start.

`PriorEndYearDuration` has no start date of its own; it is the prior fiscal year, so its start is 1 January of the year its end date falls in. It is absent entirely from three of the seven samples. Resolution MUST tolerate a missing *date* while staying strict about an unknown *name*.

### Step 6 — Read the conversion rate

The single `ix:nonFraction` in the DEI. It is a `filing` column, not a fact. Present in all seven packages but `xsi:nil` in six — only an issuer that actually applies a rate fills it in.

**CAUTION: this is not a currency flag.** BBCA reports in IDR and still carries a rate of 17,880, so branching on `conversion_rate is not None` would multiply every BBCA figure by 17,880. Branch on `filing["currency"]`.

### Step 7 — Hash the package

`source_sha256` hashes each filename and its bytes in sorted order, so the same package under a different directory name still hashes the same and is recognised as already ingested. This is the `UNIQUE` column that makes a re-upload hit `ON CONFLICT DO NOTHING`.

The HTTP archive boundary validates and unpacks the ZIP first. ZIP container bytes, compression settings and an optional wrapper directory are not hashed. Identity is computed from the flat package's sorted filenames and contents, before XML parsing.

---

## 5. Extraction 2 of 2 — `extract_facts(pkg, contexts)`

**The dynamic half.** Every role file except the DEI. Role codes, concepts and the shape of every table differ per entry point, so this side cannot be a fixed field list. What keeps it sector-agnostic is that it knows only the three rules — **no role allowlist, no concept whitelist**.

Numbers (`ix:nonFraction`) and prose (`ix:nonNumeric`) come out of one pass in one row shape, with `value` or `text` filled and never both.

### Step 1 — Skip the DEI role

`1000000.html` MUST be skipped outright. Its elements *are* the `filing` row, already read by `extract_filing`, and its one numeric element is the conversion rate, which belongs on the filing. Reading it here too put one value in two places for the one issuer that reports it, and gave the other six an always-empty statement.

### Step 2 — Read the role title

Read from the file, MUST NOT be looked up in a hardcoded table.

```python
TITLE_RE = re.compile(r"\[\d{7}[A-Za-z_]*\][^<\r\n]*")
```

The bracketed code is **not** always seven bare digits. Two suffix families exist — `[4611000_BD]` a breakdown table, `[1634000a]` a lettered variant. Requiring `]` straight after seven digits matches only 101 of the 155 sampled role files and silently leaves the other 54 with a NULL `role_title`. This pattern matches all 155, and the measured NULL count across the seven packages is **0**.

### Step 3 — Classify the statement

The **second digit** of the role code, mapped through six entries:

| digit | `statement` |
|---|---|
| 0 | `dei` |
| 2 | `balance_sheet` |
| 3 | `income_statement` |
| 4 | `equity` |
| 5 | `cash_flow` |
| 6 | `notes` |

This is the key an agent filters on — "give me the income statement" is a `WHERE`, not a guess about which role codes a bank happens to use. Checked against the role titles in all seven packages: digit and title agree everywhere.

The digit comes from the **filename**, which every role file has by definition, so `statement` cannot go missing even if `TITLE_RE` ever regresses. That independence is deliberate.

An unrecognised digit maps to `unknown` and raises a warning. It MUST NOT abort — the facts in that file are still good.

Measured distribution across the seven samples: `equity` 1,958 · `notes` 1,929 · `balance_sheet` 611 · `cash_flow` 298 · `income_statement` 244.

### Step 4 — Apply the three rules

In the order of #3, per element. Count what each rule drops; those counters are the run report.

### Step 5 — Read the numeric columns

```
value = raw_sign × raw_text × 10^raw_scale
```

| column | source |
|---|---|
| `unit` | `unitRef` — `IDR` (4,566) or `IDRPerShares` (18) in every sample |
| `raw_text` | the element text, whitespace-collapsed, commas intact |
| `raw_scale` | the `scale` attribute — `0`, `6` and `9` all occur |
| `raw_sign` | `-1` when the element carries `sign="-"`, else `1` |

**`raw_sign` is not optional.** 210 of the 5,051 kept elements are filed as a positive number carrying `sign="-"`. A parser that reads only the text emits those 210 figures with the wrong sign — an error that reads as entirely plausible.

The raw trio is the audit trail: it answers "is this wrong by a factor of a thousand?" without re-downloading anything.

MUST NOT derive scale from the issuer, the sector, or `LevelOfRoundingUsedInFinancialStatements`. Three different roundings are in use across the seven issuers — *In Million*, *In Billion*, *Full Amount* — and one file mixes scales internally because earnings per share carries `scale="0"` while the currency figures do not.

MUST store `value` as an exact decimal, never a float. The arithmetic happens **here, in Python** — one implementation, in the place that can assert on the result. Postgres holds `value` as an ordinary column carrying a `CHECK` that re-derives the same expression, so it verifies what the loader sends without computing anything itself.

### Step 6 — Read the label

The Indonesian label sitting in the same `<tr>` as the fact — *Pendapatan bunga* next to `InterestIncome`. The label cell is the **first cell in the row that carries no `ix:` element of its own**. Read from the file, never from a hardcoded lookup.

**This is what removes the need for a vector index.** Concept lookup becomes an `ILIKE` whose every hit is guaranteed to exist in *this* filing, rather than an embedding search that returns the nearest neighbour whether or not it is right. `InterestIncome`, `InterestIncomeFromSharia` and `RevenueFromFundManagementAsMudharib` are neighbours by meaning and different by accounting; a near-miss does not raise an error, it returns a plausible wrong number.

Measured coverage: **1,550 of 1,550 plain facts** across the seven samples carry a label.

**`label` MUST be NULL on a dimensional cell.** A breakdown grid has several header axes and no single row label; for the first row of each group the HTML yields the *group* heading rather than the row's own, so any string picked out of that geometry is one axis chosen arbitrarily. `members` is the precise identity there, and it needs no HTML at all.

### Step 7 — Strip the namespace prefix

`idx-cor:InterestIncome` becomes `InterestIncome`. Verified across the seven packages: 1,229 distinct local names, **not one appearing under more than one prefix**. The only other prefix is `idx-dei:` (41 names), which never occurs outside `1000000.html` — a file that emits no facts. Carrying the prefix would put a namespace the store only ever has one of into every query predicate and every assertion.

### Step 8 — Collapse duplicates

On `(role_code, concept, members)` — the natural identity of a fact row. A rollforward tags the same number twice, once as *saldo awal* and once as *saldo akhir*.

The collapse MUST verify the two values are equal before discarding one. Production raises `ConflictingFactException` on disagreement, including under `python -O`. They were identical in all seven samples (11 collapses in total), so it is lossless — and since the table carries no `UNIQUE` constraint (schema/FILINGS.md #6), that validation is the only thing standing between a parser bug and a silently doubled total.

### Step 9 — Isolate parse failures

A role file that fails to parse is warned about and skipped. The warning reads `parse failed <role>: <reason>`: the reason is the message of a filing-validation error, or only the exception type for a foreign XML or I/O error, whose text can carry file paths. The full error goes to the application log. Per-role isolation is the whole point of the files being separate, so one bad file MUST NOT abort a package.

---

## 6. `extract_package(pkg)` — the pipeline entry point

```python
filing, contexts = extract_filing(pkg)
facts, stats = extract_facts(pkg, contexts)
filing.update(
    {k: stats[k] for k in FILING_COUNTERS}
)  # FILING_COUNTERS == ("warnings",)
return filing, facts, stats
```

The notebook returns one `filing` dict and one `list[dict]` of facts. Production parsing uses typed dataclasses from `src/extraction/parser/models.py` (`ExtractedPackage`, `ParsedFiling`, `ParsedFact`, `Numeric`, `Period`, `Statistics`) for the same data. `ParsedFact.numeric` holds the numeric audit trail or is absent for prose; members retain their filed order. The merge is where the two halves meet: `warnings` from the fact loop becomes a column on the filing row, and **nothing else does**.

The other counters stay in `stats` and stay in the run report, for two different reasons:

- `facts_emitted`, `facts_plain`, `facts_dimensional` are `COUNT(*)` on rows the database already holds — verified identical in all seven packages. Storing them denormalises a count.
- `facts_nil_skipped` and `facts_prior_period_skipped` genuinely cannot be recovered from the stored rows, but they describe *how the extraction went* rather than what the filing reported, and that is not a question a fact store answers.

This is the function that moves to `src/` when the notebook stops being a walkthrough. Its signature is already the one the ingest path wants.

---

## 7. Output records

The notebook's plain dicts describe the fields below; production dataclasses carry parsed information and shaping produces mapped child records. Nothing here is a "header" — `filing` is a row in a table, exactly like a fact is.

### The fact dict

| key | source | notes |
|---|---|---|
| `role_code` | filename | e.g. `4322000`, suffix kept |
| `role_title` | `TITLE_RE`, #5 step 2 | collapsed onto `role` at load time |
| `statement` | role code digit 2, #5 step 3 | collapsed onto `role` at load time |
| `concept` | `name`, prefix stripped | e.g. `InterestIncome` |
| `label` | the row's label cell | **NULL on every dimensional cell** |
| `members` | rule 2 | grid coordinates, `[]` for a plain fact |
| `is_instant` | the resolved context | balance vs flow |
| `unit`, `raw_text`, `raw_scale`, `raw_sign`, `value` | #5 step 5 | all `None` on a prose row |
| `text` | element text | `None` on a numeric row |

**`context_ref` is not an output field** — #3 rule 2.

**`role_code` MUST be part of the fact's identity.** `PropertyPlantAndEquipment` sits in both the balance sheet and the PPE note with matching values; without `role_code` those legitimate rows overwrite each other. When analysis needs one value for a concept appearing in several roles, prefer the primary statement role (`X21xxxx`/`X22xxxx`, `X3xxxxx`, `X51xxxx`) over a note role.

### Two kinds of text row

Told apart by `members` — 154 prose, 302 member names across the seven samples:

- `members = []` → **disclosure prose**: accounting policy and note text, 200–3,000 characters.
- `members ≠ []` → **member names**: `PartyName`, `CounterpartyName`, `ServiceOrProductName`. These are the issuer's own names for the grid coordinates — the decoder ring that turns `RelatedParty3Member` into a counterparty a reader recognises.

**CAUTION: a text fact can contain a number.** `AnnualYieldRateofRupiahLoans` is filed as the string `0.0712`, with no unit and no scale. MUST NOT do arithmetic on `text`.

### Reading a breakdown grid

No HTML geometry required — the grid is already in the two fields extracted anyway:

```
contextRef = CurrentYearDuration _ 4611000 _ CarryingAmountGrossMember _ LandDirectlyOwnedMember
concept    = AdditionInPropertyPlantAndEquipment              ← this is the COLUMN
```

The **columns** of the grid are concepts; the **rows** are member combinations. Opening and closing balances are the same concept at two `is_instant` dates, exactly like the *saldo awal / saldo akhir* pairs in a flat note.

---

## 8. Shaping into table rows

`extract_package` returns a parsed filing and facts; the database wants four tables. No `INSERT` happens in child shaping, so the records can be inspected before any of them reach Postgres.

| variable | table | derived from |
|---|---|---|
| `filing` | `filing` | `ParsedFiling` fields, with `warnings` stored as JSONB |
| `roles` | `role` | `facts`, collapsed on `role_code` |
| `facts` | `fact` | numeric parsed facts |
| `disclosures` | `disclosure` | prose parsed facts |

`shared/models/financial_report.py` maps the four tables with SQLAlchemy. `ParsedFiling` supplies the parent values; `shape_children` builds `Role`, `Fact`, and `Disclosure` instances. Tests compare mapped columns with the parsed filing contract and run inserts against temporary copies of the tables in `db/schema.sql`, which is generated from the Alembic migrations. Alembic, not the mappings, creates the production schema; see [schema/SCHEMA.md](../schema/SCHEMA.md) section 3.

**`role` has to be collapsed.** `role_title` runs ~120 characters and rides on every fact — 1,517 copies for BBCA alone. The `role` table exists precisely so it is stored 5–35 times per filing instead. Verified across the seven packages: `role_code` determines both `role_title` and `statement`, so the collapse cannot lose anything; production raises `RoleIdentityException` on disagreement.

**`facts` is one list but two tables.** `fact` and `disclosure` share no columns beyond the identity: prose has no unit, no scale and no value. Splitting on `text is None` is what lets `unit`, `raw_text`, `raw_scale` and `raw_sign` stay `NOT NULL` on `fact`.

### Two columns the loader MUST NOT send

| column | why |
|---|---|
| `id` | `bigserial`. Postgres assigns it; the filing's comes back from `RETURNING id` |
| `ingested_at` | `DEFAULT now()`. When the row was written is the database's fact, not the parser's |

`fact.value` is **not** one of them. It is computed by `read_numeric` during extraction and sent like any other column; the column's `CHECK` re-derives `raw_sign * raw_text * 10^raw_scale` on the way in and rejects a row whose `value` disagrees with its own audit trail. Keep that `CHECK` — it is the only thing left standing between a parser bug and a plausible wrong number.

### Insert order

`filing_id` does not exist until the parent is inserted, which fixes the order:

```
BEGIN
  INSERT INTO filing … RETURNING id     →  filing_id
  INSERT INTO role       (filing_id, …)
  INSERT INTO fact       (filing_id, …)     ORM flush
  INSERT INTO disclosure (filing_id, …)     ORM flush
COMMIT
```

**One transaction per package.** A half-written filing is worse than none: the counts would look plausible.

Two loader notes:
- `warnings` is a Python list stored through SQLAlchemy's JSONB mapping.
- `members` stays a Python list stored through SQLAlchemy's PostgreSQL array mapping. MUST NOT be stringified.

MUST NOT put pandas in the ingest path. It infers `str` for the text column and turns `None` into `nan`, which lands in Postgres as the string `'nan'` rather than NULL. `facts` is already `list[dict]` in the notebook; production emits typed parsed facts and mapped database records.

---

## 9. Failure behaviour

Fail loudly. A silent partial extraction is worse than a stopped one, because the numbers that do arrive look complete.

| Condition | Action |
|---|---|
| `1000000.html` missing | **Abort the package** |
| Role codes disagree on the first digit | **Abort**, report the digits found |
| Entry point is `7`, or any unverified value | **Abort** with "entry point not verified" |
| Two facts share `(role_code, concept, members)` with different values | **Abort** — `ConflictingFactException` in #5 step 8 |
| One `role_code` carries two titles or two statements | **Abort** — `RoleIdentityException` in #8 |
| Unknown statement digit | Warn, set `statement = 'unknown'`, keep the facts |
| `contextRef` cannot be resolved | Drop that fact, warn with role and contextRef |
| A role file fails to parse | Continue with the others, warn `parse failed <role>: <reason>` (Step 9) |
| Fewer than ~70 plain facts emitted | Complete the run, then warn — likely a filter or parse problem |
| Currency is not IDR | Continue, but flag the filing — this case is unsampled |
| Required DEI metadata/dates or submission period missing or invalid | **Abort** with a filing-validation error |
| Surviving numeric content, unit or scale invalid; non-finite number; absolute scale above 1,000 | **Abort** with a filing-validation error |
| A surviving fact has neither or both numeric and prose content | **Abort** before persistence |
| A surviving role has no title | **Abort** before persistence; the authoritative role column is NOT NULL |
| DEI XML empty, unrecoverable or contains a DTD | **Abort**; external entities are never resolved |
| Other role XML empty, unrecoverable or contains a DTD | Warn and skip that role, following per-role isolation |
| Invalid or unsafe ZIP, missing DEI, ambiguous layout | **Reject** before XML parsing; see [API.md](../API.md) |
| Upload or extracted-resource limit exceeded | **Reject** with HTTP 413; see [API.md](../API.md) |
| Database or row-insert failure | Roll back the entire package and return no success: 503 when the database is unavailable, 500 otherwise; see [API.md](../API.md) |

Warnings are the only counter that reaches the database: `filing.warnings jsonb`, empty in all seven sampled packages.

---

## 10. The two hashes

They answer different questions and only one of them reaches the database.

| | hashes | answers | stored |
|---|---|---|---|
| `source_sha256` | sorted package filenames and their **input** bytes, before XML parsing | *has this upload already been ingested?* | yes — `filing.source_sha256 UNIQUE` |
| `digest(facts)` | the **output** rows | *does my parser still behave the same?* | no |

You need both. The input hash cannot tell you the parser started producing different facts from the same file — the database would accept that in silence. The output hash cannot detect a re-upload without parsing the whole package again.

Two requirements on `digest`:

- Rows MUST be **sorted** before hashing. Facts currently come out in `sorted(files)` order, so it is deterministic today — but parallelise the role parsing and the order changes while the data does not. Sorting means the digest tracks the data, not the schedule.
- **Every derived field MUST be included** — `role_title`, `statement`, `label`. Learned the hard way: an earlier digest omitted `role_title`, and when `TITLE_RE` was fixed to match the `[4611000_BD]` form, 54 role files went from no title to having one and the digest did not move at all. A canary that ignores a field cannot see that field change.

The automated regression digest for the checked-in BBCA package is:

| ticker | `digest(facts)`, first 12 hex |
|---|---|
| BBCA | `ae89bd153a33` |

---

## 11. Working across filings

A single filing contributes **one** period — rule 3 sees to that. Anything longer must be stitched from several.

### Building a multi-year series

Ingest one filing per period and query across them. Do not attempt to obtain a prior year from a single filing; rule 3 dropped it on purpose, and the filing that reported it as current is the authoritative source.

### Restatements

The same `(ticker, fiscal_year, quarter)` can arrive from two filings — as originally reported, and as revised. `filing.source_sha256` is the identity, so a revised package is accepted as a second row deliberately.

- MUST keep both. Never overwrite.
- For analysis, default to the **most recently ingested** filing for that period.
- When the two differ by more than a rounding tolerance, surface it. A silently changed figure produces a wrong growth rate that looks entirely plausible.

Rule 3 is what keeps this tractable: a restatement can only ever come from the issuer refiling that period, never from a comparative buried in a later filing.

### Quarterly figures are year-to-date

`CurrentYearDuration` in a Q2 filing means January–June, not April–June. A standalone quarter must be derived across filings:

```
Q2 = YTD(q=2) − YTD(q=1)
Q4 = YTD(q=4) − YTD(q=3)
```

This applies only to duration facts. **Instant facts — balance sheet positions — are point-in-time and MUST NOT be subtracted.**

Do not assume a filing's period. Read it from the DEI — a package handed to the pipeline may hold any quarter or an annual filing.

---

## 12. Worked example

`InterestIncome` in role `4322000` of a Financial-entry-point filing.

**Input:**

```html
<ix:nonFraction name="idx-cor:InterestIncome"
                contextRef="CurrentYearDuration"
                unitRef="IDR" decimals="-6" scale="6"
                format="ixt:numcommadot"
                id="IXF4322000E02_0745_00002_01_0001">49,765,390</ix:nonFraction>
```

| | |
|---|---|
| Rule 1 | not `xsi:nil` → keep |
| Rule 2 | base `CurrentYearDuration`, role `4322000`, members `[]` → a plain fact |
| Rule 3 | base is in `CURRENT` → keep |
| #5 step 3 | second digit `3` → `income_statement` |
| #5 step 5 | `1 × 49,765,390 × 10^6 = 49,765,390,000,000` |
| #5 step 6 | label read from the row: *Pendapatan bunga* |

**Emitted:**

```
role_code   4322000
role_title  [4322000] Statement of profit or loss and other comprehensive income,
            OCI components presented before tax, by nature - Financial and Sharia Industry
statement   income_statement
concept     InterestIncome
label       Pendapatan bunga
members     []
is_instant  false
unit        IDR
raw_text    "49,765,390"
raw_scale   6
raw_sign    1
value       49765390000000
text        None
```

IDR 49.8 trillion of interest income for the first half against a prior full year of IDR 98.9 trillion is consistent. A scale error would show up immediately as a figure off by a factor of a thousand.

Cross-check one known figure against an independent source — published research or the issuer's own PDF — before trusting any run.

### The write-off a role allowlist would have dropped

Role `4614100` is not a primary statement, but it is where the loan write-offs live. A list built around "the three statements" drops it; the three rules keep it.

### A rollforward, and what rule 3 costs

The PPE grid in role `4611000`, one row rebuilt from `members` alone — no HTML geometry:

```
closing   (stored, CurrentYearInstant)     16,172,781 × 10^6
movements (stored)                             15,210 × 10^6
opening   (derived, rule 3 dropped it)     16,157,571 × 10^6   ← ties to the filing's own figure
```

The opening balance is `PriorEndYearInstant`. It is not missing — it belongs to the FY2025 filing, which reports it as *its* closing.
