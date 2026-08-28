# Extraction Methodology

The contract between an IDX filing package and Clarifin's fact store.

This document is written to be executed. Every step is mandatory unless marked optional, and
every rule is stated as MUST / MUST NOT. Facts about the taxonomy itself live in
[TAXONOMY.md](TAXONOMY.md) and are referenced by section, not repeated here.

The database schema is deliberately **not** defined here. Extraction defines the shape of what
comes out; the ERD is designed afterwards to hold it.

---

## 0. What this produces

One filing package in, two kinds of record out:

```
filing package  →  1 × FilingHeader   (who, what period, what currency)
                →  N × Fact           (one row per reported number)
```

Expected volume, measured across seven sampled quarterly filings, one per entry point:

| Entry point | Tagged elements | After rule 1 | After rule 2 (emitted) |
|---|---|---|---|
| 1 General | 8,119 | 4,044 | **798** |
| 2 Property | 7,917 | 814 | **364** |
| 3 Infrastructure | 7,389 | 564 | **284** |
| 4 Financial and Sharia | 5,393 | 3,020 | **822** |
| 5 Securities | 4,619 | 336 | **194** |
| 6 Insurance | 3,537 | 434 | **166** |
| 8 Financing | 5,923 | 505 | **232** |

**166 to 822 facts per filing.** If a run emits tens of thousands, a filter is not being
applied. If it emits fewer than ~100, something failed silently.

Treat this as a sanity band, not a per-sector expectation. Volume follows how much of the
taxonomy template an individual issuer populates, which varies more between two issuers than
between two entry points.

---

## 1. Scope

**In scope**
- Numeric facts from `inlineXBRL.zip`, all role files
- Filing-level metadata from the DEI role
- Everything needed for historical financial analysis: statement lines, ratios computed
  downstream, year-over-year comparison

**Out of scope — do not extract, do not store**
- Dimensional breakdowns (see rule 2). The marker is kept so they can be fetched later without
  re-downloading, but the values are not stored in v1.
- Prose disclosure blocks. A third or more of a filing's roles typically contain zero numeric
  facts and exist only as narrative; they are the footnote agent's input, not this pipeline's.
  Do not detect them by role code — they fall out naturally, having no facts to emit.
- The rendered PDF and the Excel export. Do not parse either.
- Market data. XBRL contains no share price and no market capitalisation, so P/E, P/BV,
  dividend yield and peer comparison cannot be produced from this pipeline. They require a
  separate price source that does not exist yet.

---

## 2. Input contract

A filing package is a directory containing the unpacked contents of one issuer's
`inlineXBRL.zip` for one period:

```
<package>/
    1000000.html          ← DEI, always present
    <role_code>.html      ← one file per presentation role
    ...
```

The package's location and directory name carry no meaning. Issuer, period and entry point are
read from the files inside, never inferred from a path.

The directory MUST contain `1000000.html`. If it does not, abort — nothing else can be
interpreted without it.

---

## 3. Procedure

### Step 1 — Inventory the package

List every `*.html` file. Record the filename minus extension as `role_code`.

Do not use `glob` with a path that may contain `[` or `]` — brackets are wildcard syntax and the
match will silently return nothing. Use `os.listdir` or `pathlib`, or wrap the path in
`glob.escape()`.

### Step 2 — Read the DEI file

Parse `1000000.html` and read the `ix:nonNumeric` elements. Build the FilingHeader from the
fields listed in TAXONOMY.md §7.

Parse as **XML**, never as HTML and never with regular expressions:

```python
from lxml import etree
root = etree.parse(path, etree.XMLParser(recover=True, huge_tree=True)).getroot()
```

An HTML parser lowercases tag and attribute names, turning `unitRef` into `unitref` so every
lookup misses. Regular expressions cannot pair these elements reliably.

Derive `fiscal_year` and `period` from `PeriodOfFinancialStatementsSubmissions` and
`CurrentPeriodEndDate`:

| `PeriodOfFinancialStatementsSubmissions` | `period` |
|---|---|
| Kuartal I / First Quarter | `TW1` |
| Kuartal II / Second Quarter | `TW2` |
| Kuartal III / Third Quarter | `TW3` |
| Tahunan / Annual | `FY` |

### Step 3 — Establish the entry point

Take the first character of any `role_code` other than `1000000`. Cross-check it against
`EntityMainIndustry` using the table in TAXONOMY.md §2.

- If all role codes share the same first digit and it agrees with `EntityMainIndustry` → proceed.
- If the digits disagree with each other → abort. The package is mixed or corrupt.
- If the digit disagrees with `EntityMainIndustry` → abort and report both values. This has not
  been observed and is not a case to guess through.
- If the digit is `7` → abort with "entry point not yet verified". No filing of this type has
  been examined.

MUST NOT derive the entry point from `Sector` or `Subsector`. Those describe the business, not
the statement layout, and they disagree — see TAXONOMY.md §2.

### Step 4 — Resolve contexts to dates

Build a lookup from `contextRef` to a real period using the DEI dates:

| contextRef | period_start | period_end | is_instant |
|---|---|---|---|
| `CurrentYearDuration` | `CurrentPeriodStartDate` | `CurrentPeriodEndDate` | false |
| `CurrentYearInstant` | — | `CurrentPeriodEndDate` | true |
| `PriorYearDuration` | `PriorPeriodStartDate` | `PriorPeriodEndDate` | false |
| `PriorYearInstant` | — | `PriorPeriodEndDate` | true |
| `PriorEndYearDuration` | first day of prior fiscal year | `PriorYearEndDate` | false |
| `PriorEndYearInstant` | — | `PriorYearEndDate` | true |
| `Prior2YearsInstant` | — | `Prior2YearEndDate` | true |

Resolve only the contexts that actually appear. `PriorEndYearDuration` is absent from three of
the seven sampled filings; requiring all seven would reject them.

If a fact references a `contextRef` that cannot be resolved, drop the fact and record a warning
naming the role and the contextRef. Do not guess a period.

### Step 5 — Harvest facts

For every role file including `1000000.html`, collect every `ix:nonFraction` element, then apply
the two selection rules in §4.

Also capture the role title from the file's opening block — the bracketed text such as
`[4611100] Disclosure of Notes ... - General Industry`. Store it on each fact as `role_title`.
Read it from the file; MUST NOT look it up in a hardcoded table.

### Step 6 — Normalise

For each surviving element:

```
text   = element text, commas removed
scale  = int(element.get("scale"))          # always present after rule 1
value  = float(text) * 10 ** scale
if element.get("sign") == "-":
    value = -value
```

Store `value` as an exact decimal, not a float. Keep the original `text` and `scale` alongside
it — when a figure ever looks wrong by a factor of a thousand, these two fields answer the
question without re-downloading the filing.

Strip the namespace prefix from `name`: `idx-cor:InterestIncome` becomes
`InterestIncome`. Across the seven sampled packages there are 1,229 distinct local names and
none of them occurs under more than one prefix, so the strip cannot collide; the only other
prefix, `idx-dei:`, appears solely in `1000000.html`, which emits no facts. The prefix is
namespace bookkeeping the store has exactly one of — carrying it would put it in every query
predicate and every assertion for nothing.

MUST NOT derive scale from the issuer, the sector, or
`LevelOfRoundingUsedInFinancialStatements`. Three different scales are in use across issuers,
and the P&L file mixes scales internally because earnings per share carries `scale="0"` while
the currency figures do not.

### Step 7 — Emit

Write one FilingHeader and N Facts. Re-running Step 1–7 on the same package MUST produce
identical output.

---

## 4. The two selection rules

These are the whole of "store only what matters". They know nothing about sectors, so they need
no per-sector maintenance.

### Rule 1 — Drop empty placeholders

```
if element.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true":
    drop
```

77% of tagged elements are taxonomy line items the issuer did not report. Keeping them would put
roughly 33,000 phantom rows into the store for the seven sample filings alone, and would make
"does this issuer report account X?" unanswerable.

After this rule, `scale`, `decimals` and `format` are guaranteed present on every survivor — they
appear on exactly the non-nil elements and nowhere else.

### Rule 2 — Drop dimensional breakdowns

```
if "_" in element.get("contextRef"):
    drop
```

A suffixed `contextRef` such as `CurrentYearDuration_4410000_CommonStocksMember` marks a cell in
a breakdown table — equity movement by component, deposits by currency, loans by economic sector.
The totals those tables roll up to are already present as plain facts in the primary statements.

Record on the FilingHeader that dimensional facts were skipped and how many, so a later version
can decide to ingest them without re-deriving that they exist.

### Why not select by role instead

Selecting a list of "important" roles would require a different list per sector, which is exactly
the hardcoded table TAXONOMY.md §4 warns against maintaining. It also loses data silently.

Worked case: in a Financial-entry-point filing, the loans note role `4614100` is not one of the
three primary statements, yet it is the only place non-performing loans and loan write-offs
appear. A published research note on that issuer opens with its write-off figure, which comes
from this fact:

```
WritingOffofAllowanceforImpairmentLossesonLoans
  contextRef  PriorEndYearDuration
  scale       6
  text        7,734,297           →  IDR 7.73 trillion
```

A role allowlist built around "the three statements" would have dropped it. The two rules keep it
without anyone having to know in advance that banks need it — which is the point, because the
equivalent role differs at every entry point and no such list would stay correct.

---

## 5. Output records

Shape only. Types and constraints belong to the ERD, which comes later.

### FilingHeader — one per package

| Field | Source | Notes |
|---|---|---|
| `ticker` | `EntityCode` | |
| `entity_name` | `EntityName` | |
| `fiscal_year` | derived, Step 2 | |
| `period` | derived, Step 2 | `TW1` `TW2` `TW3` `FY` |
| `period_start`, `period_end` | `CurrentPeriodStartDate` / `EndDate` | |
| `entry_point` | Step 3 | digit `1`–`8`; parser routing key |
| `entity_main_industry` | `EntityMainIndustry` | corroborates `entry_point` |
| `sector`, `subsector`, `industry`, `subindustry` | DEI | analysis routing hint — never used by the parser |
| `currency` | `DescriptionOfPresentationCurrency` | |
| `conversion_rate` | `ConversionRateAtReportingDate...` | only when currency is not IDR |
| `level_of_rounding` | `LevelOfRoundingUsedInFinancialStatements` | diagnostics only, never arithmetic |
| `is_audited` | `TypeOfReportOnFinancialStatements` | |
| `auditor_opinion` | `TypeOfAuditorsOpinion` | |
| `source_filename` | package name | |
| `source_sha256` | hash of the source zip | identity for idempotency |
| `facts_emitted`, `facts_nil_skipped`, `facts_dimensional_skipped` | counters | run health check |

### Fact — one per reported number

| Field | Source | Notes |
|---|---|---|
| `role_code` | filename | e.g. `4322000` |
| `role_title` | read from the file | e.g. `Statement of profit or loss ... - Financial and Sharia Industry` |
| `concept` | `name` attribute, prefix stripped | e.g. `InterestIncome` |
| `context_ref` | `contextRef` attribute | e.g. `CurrentYearDuration` |
| `period_start`, `period_end`, `is_instant` | Step 4 | resolved dates |
| `unit` | `unitRef` | `IDR` or `IDRPerShares` in every filing sampled |
| `value` | Step 6 | normalised, exact decimal |
| `raw_text`, `raw_scale` | as filed | audit trail |

**`role_code` MUST be part of the fact's identity.** The same concept appears under several
roles with matching values — `PropertyPlantAndEquipment` sits in both the balance sheet and the
PPE note. Without `role_code`, those legitimate rows overwrite each other.

When analysis needs a single value for a concept that appears in more than one role, prefer the
primary statement role (`X210000`/`X220000`, `X3xx000`, `X510000`) over a note role.

---

## 6. Working across filings

A single filing carries only two periods. Anything longer must be stitched from several.

### Building a multi-year series

To compare equity, cash flow or any other line across years, ingest one filing per period and
query across them. Do not attempt to obtain a third year from a single filing.

### Restatements

The same `(ticker, concept, period)` can arrive from two filings with different values — FY2024
as originally reported, and FY2024 as restated in the FY2025 comparative.

- MUST keep both. Never overwrite.
- Every fact carries the filing it came from, which is what makes them distinguishable.
- For analysis, default to the value from the **most recent** filing that reports that period;
  it matches current presentation.
- When the two differ by more than a rounding tolerance, surface it. A silently changed prior-year
  figure produces a wrong growth rate that looks entirely plausible.

### Quarterly figures are year-to-date

`CurrentYearDuration` in a TW2 filing means January–June, not April–June. A standalone quarter
must be derived:

```
Q2 = YTD(TW2) − YTD(TW1)
Q4 = FY − YTD(TW3)
```

This applies only to duration facts. Instant facts — balance sheet positions — are point-in-time
and MUST NOT be subtracted.

Do not assume a filing's period. Read it from the DEI — a package handed to the pipeline may hold
any quarter or an annual filing.

---

## 7. Failure behaviour

Fail loudly. A silent partial extraction is worse than a stopped one, because the numbers that
do arrive look complete.

| Condition | Action |
|---|---|
| `1000000.html` missing | Abort the package |
| Role codes disagree on the first digit | Abort, report the digits found |
| Entry point disagrees with `EntityMainIndustry` | Abort, report both |
| Entry point is `7`, or any unverified value | Abort with "entry point not verified" |
| `contextRef` cannot be resolved | Drop that fact, warn with role and contextRef |
| A role file fails to parse | Continue with the others, warn, record it on the header |
| Fewer than 100 facts emitted | Complete the run, then warn — likely a filter or parse problem |
| Currency is not IDR | Continue, but flag the filing — this case is unsampled |

A role file that fails to parse MUST NOT abort the package. Per-role isolation is the point of
the files being separate.

---

## 8. Out of scope for v1

Recorded so the boundary is a decision, not an oversight.

- Dimensional breakdowns — segment detail, deposits by currency, equity movement by component
- Prose disclosure roles — the footnote agent's input, handled elsewhere
- Public expose decks and any other narrative source
- Market data of any kind, and therefore every valuation multiple
- Entry point 7, and the Infrastructure liquidity balance sheet — both unverified
- Non-IDR reporters
- Automatic download from IDX. `idx.co.id` refuses automated requests; packages arrive by manual
  upload.

---

## 9. Worked example

One fact, end to end.

**Input** — an element inside the P&L role file of a Financial-entry-point filing:

```html
<ix:nonFraction name="idx-cor:InterestIncome"
                contextRef="CurrentYearDuration"
                unitRef="IDR" decimals="-6" scale="6"
                format="ixt:numcommadot"
                id="IXF4322000E02_0745_00002_01_0001">49,765,390</ix:nonFraction>
```

**Rule 1** — no `xsi:nil` → keep.
**Rule 2** — `contextRef` has no `_` → keep.

**Step 4** — `CurrentYearDuration` resolves via the DEI to 2026-01-01 → 2026-06-30.

**Step 6** — `49765390 × 10^6 = 49,765,390,000,000`. No `sign` attribute, so positive.

**Emitted:**

```
role_code     4322000
role_title    Statement of profit or loss and other comprehensive income,
              OCI components presented before tax, by nature - Financial and Sharia Industry
concept       InterestIncome
context_ref   CurrentYearDuration
period_start  2026-01-01
period_end    2026-06-30
is_instant    false
unit          IDR
value         49765390000000
raw_text      "49,765,390"
raw_scale     6
```

Cross-check the result against an independent source before trusting a run — published research
or the issuer's own PDF. Here, IDR 49.8 trillion of interest income for the first half against a
prior full year of IDR 98.9 trillion is consistent. A scale error would show up immediately as a
figure off by a factor of a thousand or a million.

---

## 10. Verification

Before trusting a run:

1. Emitted count falls in the 150–900 band for a single quarterly filing.
2. `facts_nil_skipped` is large — typically 3–20× the emitted count.
3. Re-running the same package produces byte-identical output.
4. One known figure ties out to an external source, as in §9.
5. Every emitted fact has a resolved `period_end`.
