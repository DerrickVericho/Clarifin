# IDX XBRL Taxonomy — Extraction Reference

Factual reference for Clarifin's extraction agents and functions. Describes the structure of
the Indonesia Stock Exchange XBRL taxonomy and how to read a filing package.

**Sources**
- *IDX Taxonomy 2020 — Instance Document Creation Illustration*, IDX XBRL Team, February 2020.
- Verified against seven live 2026 filings, one per entry point:

| Entry point | Role files | Tagged elements | Reported facts | Period |
|---|---|---|---|---|
| 1 General | 33 | 8,119 | 4,044 | Q2 |
| 2 Property | 35 | 7,917 | 814 | Q2 |
| 3 Infrastructure | 20 | 7,389 | 564 | Q2 |
| 4 Financial and Sharia | 23 | 5,393 | 3,020 | Q2 |
| 5 Securities | 15 | 4,619 | 336 | Q2 |
| 6 Insurance | 10 | 3,537 | 434 | Q2 |
| 8 Financing | 19 | 5,923 | 505 | Q1 |

Entry point 7 (Collective Investment Contract) has not been sampled.

Throughout this document a sampled filing is identified by its **entry point**, never by issuer.
The entry point is what determines structure; which particular company was sampled is incidental
and must not be treated as meaningful.

"Tagged elements" and "reported facts" differ because most tagged elements are empty
placeholders — see §5.

IDX Taxonomy 2020 is the current version. All seven 2026 filings use its role code structure.

**A note on parsing.** These files are XHTML carrying namespaced `ix:` elements. Regular
expressions are not adequate: this document's own verification produced four separate false
findings before the checks were redone with an XML parser. Parse them as XML (`lxml.etree`).
An HTML parser will lowercase both tag and attribute names, silently turning `unitRef` into
`unitref` and every lookup into a miss.

---

## 1. Filing package contents

One issuer, one period produces several files:

| File | Contents | Use it? |
|---|---|---|
| `inlineXBRL.zip` | One HTML file per statement, numbers XBRL-tagged | **Yes — primary source** |
| `instance.zip` | Raw XBRL instance document | Alternative |
| `FinancialStatement-<year>-<period>-<TICKER>.xlsx` | Excel export | Fallback |
| `FinancialStatement-<year>-<period>-<TICKER>.pdf` | Rendered PDF | Do not parse |
| `Lapkeu <issuer> <mon><yr>.pdf` | Issuer's own full report | Narrative material |

`inlineXBRL.zip` contains one HTML file per *presentation role*, named after its role code —
`4322000.html`, `1210000.html`. **IDX has already split the filing by statement type.**
No page-classification step is needed.

---

## 2. Entry points — the first digit of the role code

Sectors and subsectors are grouped into 8 *entry points* by similarity of statement layout.
**The first digit of the role code identifies the entry point.**

| Digit | Entry point | `EntityMainIndustry` | Verified |
|---|---|---|---|
| `1` | General / Umum | `Umum / General` | yes |
| `2` | Property / Properti | `Properti / Property` | yes |
| `3` | Infrastructure / Infrastruktur | `Infrastruktur / Infrastructure` | yes |
| `4` | Financial and Sharia | `Keuangan dan Syariah / Financial and Sharia` | yes |
| `5` | Securities / Sekuritas | `Sekuritas / Securities` | yes |
| `6` | Insurance / Asuransi | `Asuransi / Insurance` | yes |
| `7` | Collective Investment Contract | — | **no** |
| `8` | Financing / Pembiayaan | `Pembiayaan / Financing` | yes |

In all seven sampled filings the first digit and `EntityMainIndustry` agree, and **every role
file in a filing carries the same first digit** — the only shared code is `1000000` (DEI), which
is identical across entry points.

Every role file states its entry point in its own title:

```
[4322000] Statement of profit or loss and other comprehensive income,
          OCI components presented before tax, by nature - Financial and Sharia Industry

[1321000] Statement of profit or loss and other comprehensive income,
          OCI components presented before tax, by function - General Industry
```

**Design consequence.** The six digits after the first are *sector-independent*. Drop the
first digit and you get the same statement identifier across every sector: `X210000` is always
the current/non-current balance sheet, `X510000` always the direct-method cash flow statement.
One parser serves all eight entry points; only the metrics layer differs by sector.

### The entry point is a layout classification, not a business classification

This distinction matters more than it first appears, and getting it wrong mis-routes the whole
analysis layer.

An entry point tells you **how the statements are laid out** — which role codes exist, whether
the balance sheet runs by liquidity or by current/non-current, which notes are available. It
says nothing about what the company does, which metrics are meaningful, or who its peers are.

The two classifications diverge in practice:

| IDX-IC sector | IDX-IC subsector | Entry point |
|---|---|---|
| `G. Financials` | `G1. Banks` | Financial and Sharia |
| `G. Financials` | `G2. Financing Service` | Financing |
| `G. Financials` | `G3. Investment Service` | Securities |
| `G. Financials` | `G4. Insurance` | Insurance |
| `H. Properties & Real Estate` | `H1. Properties & Real Estate` | Property |
| `J. Infrastructures` | `J2. Heavy Constructions & Civil Eng.` | Infrastructure |
| `C. Industrials` | `C3. Multi-sector Holdings` | General |
| `H. Properties & Real Estate` | `H1. Properties & Real Estate` | **General** — same subsector, different entry point |

Two things to read out of that table.

**One sector fans out to four entry points.** `G. Financials` alone covers Financial and Sharia,
Financing, Securities and Insurance, split by subsector. Sector is not a substitute for entry
point even when the two look consistent.

**And the mapping is not a function.** Look at the last two rows: two issuers carrying the
identical IDX-IC subsector, filing under different entry points. A conglomerate has no dedicated
taxonomy and files under General; so does at least one property developer. Neither filing is
wrong — the taxonomy is coarser than the sector scheme, and an issuer's entry point reflects how
it chooses to present its accounts, not what industry it competes in.

Because the same subsector can map to more than one entry point, no lookup table can be built in
either direction. Both keys must be read from each filing individually.

**Two independent routing keys, which must never be conflated:**

| Key | Source | Consumer | Decides |
|---|---|---|---|
| Entry point | role code first digit · `EntityMainIndustry` | **parser** | which roles exist, how to read them |
| Business sector | `Sector` / `Subsector` · the accounts actually present | **analysis agent** | which metrics, which peers, what narrative |

The parser must never consult the business sector. The analysis agent must never assume the
entry point tells it what business it is looking at — a General-entry-point filing may be a
property developer, a coal miner, or a conglomerate.

**Leave the sector judgement to the analysis agent.** IDX-IC `Sector`/`Subsector` is the
strongest single hint, but it is a hint and not a verdict: `C3. Multi-sector Holdings` does not
by itself settle which metrics belong in a conglomerate's report. The set of note roles present is
corroborating evidence, and it is self-describing — an issuer filing `1630000` (inventories) and
`1670000` (cost of goods sold) runs a different business from one filing `4621100` (current
accounts) and `4631100` (interest income), whatever either one's entry point says.

For determining the entry point itself, two signals agree with each other:

1. the first digit of any role code filename
2. `idx-dei:EntityMainIndustry` in the DEI file — `Umum / General`, `Keuangan dan Syariah /
   Financial and Sharia`

---

## 3. Primary statement role codes

| Statement | General | Property | Infra | Financial | Securities | Insurance | CIC | Financing |
|---|---|---|---|---|---|---|---|---|
| DEI / general information | **1000000** | **1000000** | **1000000** | **1000000** | **1000000** | **1000000** | 1000000 | **1000000** |
| Balance sheet — current/non-current | **1210000** | **2210000** | **3210000** | n/a | n/a | n/a | n/a | n/a |
| Balance sheet — order of liquidity | 1220000 | 2220000 | 3220000 ⚠ | **4220000** | **5220000** | **6220000** | 7220000 | **8220000** |
| P&L — by function, after tax | 1311000 | **2311000** | **3311000** | n/a | **5311000** | n/a | n/a | n/a |
| P&L — by function, before tax | **1321000** | 2321000 | 3321000 | n/a | 5321000 | n/a | n/a | n/a |
| P&L — by nature, after tax | 1312000 | 2312000 | 3312000 | 4312000 | n/a | **6312000** | 7312000 | 8312000 |
| P&L — by nature, before tax | 1322000 | 2322000 | 3322000 | **4322000** | n/a | 6322000 | 7322000 | **8322000** |
| Changes in equity | **1410000** | **2410000** | **3410000** | **4410000** | **5410000** | **6410000** | 7410000 | **8410000** |
| Cash flows — direct method | **1510000** | **2510000** | **3510000** | **4510000** | **5510000** | **6510000** | 7510000 | **8510000** |
| Cash flows — indirect method | n/a | n/a | n/a | n/a | n/a | n/a | 7520000 | n/a |
| Significant accounting policies | **1610000** | **2610000** | **3610000** | **4610000** | **5610000** | **6610000** | 7610000 | **8610000** |

Bold codes were observed in the sampled filings. Every bold code matched its expected position
and its embedded title; nothing in the primary-statement table contradicted the handbook.

⚠ The handbook prints `3210000` in *both* Infrastructure balance-sheet columns. Given the
uniform `X210000` / `X220000` pattern, the liquidity variant is almost certainly `3220000`. The
Infrastructure sample files `3210000` (current/non-current), so the liquidity form for that entry
point remains unseen.

### Which variant was observed per entry point

| Entry point | Balance sheet | P&L |
|---|---|---|
| 1 General | `1210000` current/non-current | `1321000` by function, before tax |
| 2 Property | `2210000` current/non-current | `2311000` by function, after tax |
| 3 Infrastructure | `3210000` current/non-current | `3311000` by function, after tax |
| 4 Financial | `4220000` liquidity | `4322000` by nature, before tax |
| 5 Securities | `5220000` liquidity | `5311000` by function, after tax |
| 6 Insurance | `6220000` liquidity | `6312000` by nature, after tax |
| 8 Financing | `8220000` liquidity | `8322000` by nature, before tax |

Seven filings, six different P&L codes, two different balance-sheet forms. No two entry points
can be assumed to behave alike.

Treat this table as evidence that variants differ, **not** as a lookup. It records one filing per
entry point. The P&L variant is the issuer's presentation choice under PSAK, so a second issuer
at the same entry point may well file a different one. Always discover the variant that is
present.

### P&L variant encoding

For role `X3AB000`:

| Position | Value | Meaning |
|---|---|---|
| digit 3 (`A`) | `1` | OCI presented **net of tax** |
| | `2` | OCI presented **before tax** |
| digit 4 (`B`) | `1` | expenses **by function** |
| | `2` | expenses **by nature** |

`4322000` → Financial, before tax, by nature. `1321000` → General, before tax, by function.
Both match their embedded titles exactly.

### Balance sheet encoding

`X210000` = current/non-current · `X220000` = order of liquidity.

Financial, Securities, Insurance, CIC and Financing only have the liquidity form — confirmed by
all four such samples, every one of which files `X220000`. The General, Property and
Infrastructure samples all filed the current/non-current form.

**An issuer files exactly one variant of each statement.** The General sample carries `1321000`
and none of `1311000`, `1312000` or `1322000`. The parser must discover which P&L and which
balance sheet role is *present*, never assume a fixed code.

---

## 4. Note roles — read the title, don't hardcode the table

Note role codes follow the same pattern: first digit = entry point, rest = note identity.

Property, plant and equipment is the one note every sampled issuer files, which makes it a clean
control:

| Entry point | Breakdown | Prior-year | Disclosure (prose) |
|---|---|---|---|
| 1 General | `1611000` | `1611000PY` | `1611100` |
| 2 Property | `2611000` | `2611000PY` | `2611100` |
| 3 Infrastructure | `3611000` | `3611000PY` | `3611100` |
| 4 Financial | `4611000` | `4611000PY` | `4611100` |
| 5 Securities | `5611000` | `5611000PY` | `5611100` |
| 6 Insurance | `6611000` | `6611000PY` | `6611100` |
| 8 Financing | `8611000` | `8611000PY` | `8611100` |

Seven entry points, one uniform pattern, no exceptions.

That uniformity settles a discrepancy: the 2020 handbook lists `4611110` for the Financial-column
PPE disclosure, but the Financial sample files `4611100` like every other entry point. The
handbook entry is a typo, not a taxonomy change. The handbook contains other internal
inconsistencies of the same kind — it assigns `1621000` to two different notes in two different
rows.

**Rule: never hardcode a note role table.** Every HTML file states its own role title in its
opening block:

```
[1611100] Disclosure of Notes to the financial statements -
          Property, Plant and Equipment - General Industry
```

Read it from the file. The data is self-describing, which makes the parser immune to taxonomy
drift and to handbook errors alike. Use the handbook table for documentation and sanity checks
only.

### Role label suffixes

| Suffix | Meaning |
|---|---|
| `_BD` in the label, e.g. `[1611000_BD]` | breakdown table — numeric detail, dimensional |
| `…100` / `…110` in the code | disclosure block — Indonesian/English prose |
| `PY` in the filename | prior-year comparative presentation |
| `a` / `b` in the code, e.g. `1634000a` | taxonomy variants of the same note; an issuer may file only one |

`_BD` appears in every entry point sampled, ranging from roughly a fifth to a third of a filing's
roles. Suffixes combine: one sample files `5621000a_BD`, which is variant `a` of a breakdown role.

The prose disclosure files are the input for the footnote agent. They contain sentences, not
tables — this is where non-recurring items, write-offs and segment commentary live.

### Note sets diverge sharply by entry point

The primary statements are structurally parallel across entry points; the note roles are not.

| Entry point | Characteristic note roles |
|---|---|
| 1 General | `1616000` `1617000` revenue · `1620100`–`1620500` trade receivables · `1630000` inventories · `1640100` trade payables · `1670000` cost of goods sold · `1691000a`–`1696000` bank loans |
| 4 Financial | `4614100` loans and sharia receivables · `4621100` current accounts · `4622100` savings · `4623100` time deposits · `4624100` third-party fund rates · `4631100` interest income · `4632100` interest expense · `4695000` borrowings |

A General-entry-point filing carries inventories, cost of goods sold and trade payables. A
Financial one carries loans, third-party funds and interest income and expense. Both are read by
the same parser with the same rules; only the accounts differ.

**This divergence is usable evidence.** Because the note set reflects what the business actually
does, it corroborates — or contradicts — the declared sector. An issuer filing `1630000`
(inventories) and `1670000` (cost of goods sold) is running a different business from one filing
`4621100` (current accounts) and `4631100` (interest income), whatever either one's entry point
or IDX-IC label says. See §2.

Do not treat these lists as complete or required. They are what two sampled filings happened to
contain; an issuer files the notes its accounts call for.

---

## 5. Anatomy of a numeric fact

Every number is an `ix:nonFraction` element:

```html
<ix:nonFraction name="idx-cor:InterestIncome"
                contextRef="CurrentYearDuration"
                unitRef="IDR"
                decimals="-6"
                scale="6"
                format="ixt:numcommadot"
                sign="-"                  <!-- optional -->
                id="IXF4322000E02_0745_00002_01_0001">49,765,390</ix:nonFraction>
```

Attribute frequency across all 42,897 `ix:nonFraction` elements in the sampled filings:

| Attribute | Present | Meaning | Must read |
|---|---|---|---|
| `name` | 100% | canonical concept, prefixed `idx-cor:` (figures) or `idx-dei:` (metadata) — the prefix is stripped on extraction, see EXTRACTION_METHODOLOGY.md §3 Step 6 | yes |
| `contextRef` | 100% | period identifier, see §6 | yes |
| `unitRef` | 100% | `IDR` or `IDRPerShares` in every filing sampled | yes |
| `id` | 100% | internal unique id | no |
| `xsi:nil="true"` | **77%** | **the element is an empty placeholder — no value reported** | **yes — skip these** |
| `scale` | 23% | power-of-ten multiplier | **yes — critical** |
| `decimals` | 23% | rounding precision | no |
| `format` | 23% | source number format | no |
| `sign` | 1% | `-` means the value is negative | yes |

### Most tagged elements are empty

Of 42,897 tagged numeric elements across the seven filings, **33,180 carry `xsi:nil="true"`** —
they are taxonomy line items the issuer did not report. Only 9,717 carry an actual value.

The three percentages line up exactly: `scale`, `decimals` and `format` appear on precisely the
9,717 non-nil elements and on nothing else. So an apparently "missing" `scale` is never a
malformed fact — it is always a nil placeholder.

```
skip when xsi:nil="true"    →  then scale, decimals and format are always present
```

Nil density varies enormously by issuer, because the taxonomy template is the same size for
everyone while the amount reported is not:

| Entry point | Tagged | Reported | Nil |
|---|---|---|---|
| 4 Financial | 5,393 | 3,020 | 44% |
| 1 General | 8,119 | 4,044 | 50% |
| 6 Insurance | 3,537 | 434 | 88% |
| 2 Property | 7,917 | 814 | 90% |
| 8 Financing | 5,923 | 505 | 91% |
| 3 Infrastructure | 7,389 | 564 | 92% |
| 5 Securities | 4,619 | 336 | 93% |

Failing to skip nil elements would put roughly 33,000 phantom rows into the database for these
seven filings alone, and would make any "is this account present?" check meaningless.

Nil density is a property of the individual issuer, not of its entry point — it reflects how much
of the template that company's accounts actually populate. Use the 44–93% range as a sanity band,
never as a per-sector expectation.

**Normalisation:**

```
value = float(text without commas) × 10^scale        negated when sign="-"
49,765,390 × 10^6 = IDR 49,765,390,000,000           (Rp 49.8 trillion)
```

### Scale varies by issuer — this is the sharpest edge in the whole format

Three different roundings are in use across the seven filings, and `scale` tracks
`LevelOfRoundingUsedInFinancialStatements` exactly:

| Entry point | scale values | `LevelOfRounding` |
|---|---|---|
| 1 General | `9` (4,036) · `0` (8) | Miliaran / In Billion |
| 4 Financial | `6` (3,007) · `0` (13) | Jutaan / In Million |
| 8 Financing | `6` (501) · `0` (4) | Jutaan / In Million |
| 6 Insurance | `6` (430) · `0` (4) | Jutaan / In Million |
| 2 Property | `0` (814) | Satuan Penuh / Full Amount |
| 3 Infrastructure | `0` (564) | Satuan Penuh / Full Amount |
| 5 Securities | `0` (336) | Satuan Penuh / Full Amount |

Same quarter, **three different scales**. Hardcoding `× 10^6` would be wrong by a factor of a
thousand for the billions filer and by a factor of a million for the three full-amount filers.

Rounding is an issuer's presentation choice, not a property of its entry point. Two issuers at
the same entry point can and do round differently, so this table is evidence that scale varies —
never a table to look scale up in.

The rounding declared in the DEI is consistent with the per-fact `scale` in all seven filings —
but do not use it, for the reason in the next paragraph.

### Scale also varies *within* a single file

```
1321000.html   [0, 9]     MIXED — rupiah at scale 9, EPS at scale 0
4322000.html   [0, 6]     MIXED — rupiah at scale 6, EPS at scale 0
4614100.html   [0, 6]     MIXED — rupiah at scale 6, interest rates at scale 0
8322000.html   [0, 6]     MIXED
6312000.html   [0, 6]     MIXED
```

Every sampled filing whose monetary scale is non-zero has at least one mixed-scale file, and it is
always the P&L — because earnings per share sits in the same statement as the currency figures and
carries `scale="0"`. A document-level rounding value is therefore wrong for part of every such
file, which is why `LevelOfRoundingUsedInFinancialStatements` must stay informational.

**Rule: normalise at the boundary.** Multiply by `10^scale` the moment a fact is read and store
the absolute value. Nothing downstream should ever need to know `scale` existed.

### Units

```
every filing:   IDR × (nearly all)   +   IDRPerShares × 8
```

Exactly eight `IDRPerShares` facts per issuer — the EPS variants — in all seven filings. No
numeric fact in any sampled filing lacks a `unitRef`; the attribute is present on 100% of the
42,897 tagged elements.

Keep the `unit` column nullable anyway. Non-IDR reporters have not been sampled (§9), and a
`NOT NULL` constraint converts an unseen edge case into a rejected filing.

---

## 6. Contexts — period identifiers

Inline XBRL files carry `contextRef` values **without their date definitions**. The vocabulary is
seven base contexts, the same seven in every entry point:

| contextRef | Kind | Meaning | Present in |
|---|---|---|---|
| `CurrentYearDuration` | duration | current reporting period (year to date) | all 7 |
| `CurrentYearInstant` | instant | end of current period | all 7 |
| `PriorYearDuration` | duration | same period, prior year | all 7 |
| `PriorYearInstant` | instant | end of same period, prior year | all 7 |
| `PriorEndYearInstant` | instant | end of prior fiscal year | all 7 |
| `Prior2YearsInstant` | instant | end of fiscal year before that | all 7 |
| `PriorEndYearDuration` | duration | full prior fiscal year | **4 of 7** |

**The vocabulary is fixed; an issuer's use of it is not.** `PriorEndYearDuration` was absent
altogether from three of the seven sampled filings. A parser that requires all seven contexts to
resolve will reject them. Resolve the contexts that appear and leave the rest unpopulated.

The actual dates live in `1000000.html` (DEI):

```
CurrentPeriodStartDate  → January 01, 2026     ┐ CurrentYearDuration
CurrentPeriodEndDate    → June 30, 2026        ┘ and CurrentYearInstant
PriorPeriodStartDate    → January 01, 2025     ┐ PriorYearDuration
PriorPeriodEndDate      → June 30, 2025        ┘ and PriorYearInstant
PriorYearEndDate        → December 31, 2025      PriorEndYearInstant
Prior2YearEndDate       → December 31, 2024      Prior2YearsInstant
```

**Parse `1000000.html` first.** Without it every `contextRef` is meaningless.

### Dimensional contexts

Breakdown tables use suffixed context references:

```
CurrentYearDuration_4410000_CommonStocksMember
CurrentYearInstant_4611000_CarryingAmountAccumulatedDepreciationMember
└──── base context ────┘└─ role ─┘└──────── member ────────┘
```

The count of distinct dimensional contexts varies widely across the samples — from 68 to 953 —
with no relationship to entry point. Primary-statement facts are those whose `contextRef` has
**no** suffix. This filter decides what belongs in the headline financial tables.

---

## 7. DEI — `1000000.html`

Identical across all eight entry points. All fourteen fields below were present in all seven
sampled filings — no entry point omits any of them.

| `idx-dei:` concept | Example value | Used for |
|---|---|---|
| `EntityName` | `PT Contoh Tbk.` | issuer name |
| `EntityCode` | four-letter ticker | issuer identity |
| `EntityMainIndustry` | `Umum / General` | **entry point** — parser |
| `Sector` | `G. Financials` | analysis routing hint (§2) |
| `Subsector` | `G1. Banks` | analysis routing hint (§2) |
| `Industry` / `Subindustry` | `G11` / `G111. Banks` | analysis routing hint (§2) |
| `PeriodOfFinancialStatementsSubmissions` | `Kuartal II / Second Quarter` | period kind |
| `CurrentPeriodStartDate` / `EndDate` | `2026-01-01` / `2026-06-30` | context resolution |
| `PriorPeriodStartDate` / `EndDate` | `2025-01-01` / `2025-06-30` | context resolution |
| `PriorYearEndDate` | `2025-12-31` | context resolution |
| `Prior2YearEndDate` | `2024-12-31` | context resolution |
| `DescriptionOfPresentationCurrency` | `Rupiah / IDR` | presentation currency |
| `ConversionRateAtReportingDateIfPresentationCurrencyIsOtherThanRupiah` | `17,880` | non-IDR conversion |
| `SelectedAccountingStandards` | `PSAK` | |
| `TypeOfReportOnFinancialStatements` | `Diaudit / Audited` | audited or not |
| `TypeOfAuditorsOpinion` | `Wajar Tanpa Pengecualian` | audit opinion |
| `LevelOfRoundingUsedInFinancialStatements` | `Jutaan / In Million` | **informational only** |

Note the last row. It agreed with the per-fact `scale` in all seven filings, but it must still not
drive normalisation — mixed-scale files (§5) make any document-level rounding value wrong for
part of the data. Read it for display and diagnostics, never for arithmetic.

Observed `LevelOfRounding` values: `Satuan Penuh / Full Amount` (scale 0), `Jutaan / In Million`
(scale 6), `Miliaran / In Billion` (scale 9).

**Sector classification changed.** The 2020 handbook uses the old JASICA scheme
(`1. AGRICULTURE` … `8. FINANCE`); filings since 2021 use IDX-IC letter codes (`G. Financials`,
`C. Industrials`). The handbook's sector→entry-point mapping table is therefore obsolete — and
unnecessary, because the entry point is available directly from `EntityMainIndustry` and from
the role code prefix.

---

## 8. Extraction rules

1. **Parse as XML, not HTML, and never with regular expressions.** The `ix:` elements are
   namespaced; an HTML parser lowercases tag and attribute names and `unitRef` stops resolving.
2. **Parse `1000000.html` first.** It carries issuer identity, sector, currency and the dates
   that give every `contextRef` its meaning.
3. **Skip every element with `xsi:nil="true"`.** They are 77% of what is tagged and carry no
   value. Everything else in these rules applies only to the survivors.
4. **Determine the entry point** from the role code's first digit, cross-checked against
   `EntityMainIndustry`. Never from the IDX-IC sector — the two disagree (§2).
5. **Never use the entry point to decide what business the issuer is in.** It classifies
   statement layout only. Sector judgement belongs to the analysis agent, which weighs
   `Sector`/`Subsector` alongside the accounts actually present. Record both keys on the filing
   and let each consumer take the one it needs.
6. **Discover which statement variants are present** rather than assuming fixed codes. Seven
   sampled filings produced six different P&L codes; none was predictable from the sector.
7. **Read each role's title from its own file.** Do not hardcode a role→statement table.
8. **Normalise every fact at the boundary** — `× 10^scale`, negate on `sign="-"`. Three
   different scales are in use across issuers, and the P&L mixes scales within one file.
9. **Resolve only the contexts that appear.** `PriorEndYearDuration` is absent from three of the
   seven sampled filings; requiring all seven would reject them.
10. **Keep `unit` nullable** even though every sampled fact carries one — non-IDR reporters are
    unsampled.
11. **Store `role_code` with every fact.** The same concept can appear under several roles
    (`PropertyPlantAndEquipment` sits in both the balance sheet and the PPE note, with matching
    values). Without `role_code`, legitimate rows overwrite each other.
12. **Separate primary-statement facts from breakdowns** by the presence of a `contextRef`
    suffix.
13. **Fail loudly on an unverified entry point.** Better a clear error than a mining balance
    sheet silently mapped into banking slots. Note this is a *layout* check — it says nothing
    about whether the analysis layer knows how to handle the business.
14. **Quarterly figures are year-to-date, not standalone.** `CurrentYearDuration` in a Q2 filing
    means January–June. Single-quarter figures must be derived by subtracting the prior filing.
    Read the period from the DEI; never assume which quarter a package holds.
15. **One filing carries only two periods.** Multi-year ranges must be stitched from several
    filings, and every fact must record which filing it came from so restatements stay
    distinguishable.

---

## 9. Still unverified

- **Entry point 7** (Collective Investment Contract). The first-digit convention holds across the
  other seven; 7 is expected to follow but has not been sampled. It is also the only entry point
  with an indirect-method cash flow statement (`7520000`), so that variant is untested.
- **The Infrastructure liquidity balance sheet.** The handbook prints `3210000` in both columns;
  `3220000` is inferred from the uniform pattern, not observed. The Infrastructure sample files
  current/non-current.
- **Issuers reporting in a currency other than IDR** — whether `unitRef` becomes `USD` and how
  `ConversionRateAtReportingDateIfPresentationCurrencyIsOtherThanRupiah` is applied. All seven
  samples report in IDR.
- **Annual (`Tahunan`) filings.** All samples are quarterly — six Q2, one Q1. Whether an annual
  filing changes the context set or adds roles is untested.
- **Tagging completeness for small-cap issuers.** The seven sampled are large caps and file
  thoroughly, though nil density already ranges from 44% to 93% among them.
- **A second issuer at the same entry point.** Every observation here rests on one filing per
  entry point, so anything recorded as an issuer's presentation choice — P&L variant, rounding
  scale, which notes are filed — is a single data point, not a pattern.
- Whether `instance.zip` carries full context definitions with dates, which would remove the
  need to resolve contexts through the DEI file.

---

## References

- [IDX — XBRL](https://www.idx.co.id/id/perusahaan-tercatat/xbrl)
- [Summary Information for IDX Taxonomy 2020](https://idx.co.id/media/8133/03_summary-information-for-idx-taxonomy-2020.pdf)
- [IDX Taxonomy 2020 Guide ver. 2](https://www.idx.co.id/media/oxziiysv/04_idx_taxonomy_2020_guide_ver_2.pdf)
- [XBRL International — Indonesia Extends XBRL to Notes](https://www.xbrl.org/news/indonesia-extends-xbrl-to-notes/)
- IDX XBRL team: `xbrl@idx.co.id`
