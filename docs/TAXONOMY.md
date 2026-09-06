# IDX XBRL Taxonomy — Format Reference

What the IDX taxonomy **is**. Every statement here describes the reporting format itself and is
traceable to a published source; nothing in this document is derived from any issuer's filing.

**Scope boundary.** This document answers *"what does the format look like?"* — it does not say how to extract it or how to store it.


---

## 1. What the taxonomy is

The IDX Taxonomy gives listed companies a set of financial-statement elements prepared in
accordance with `[SI p.1]`:

1. Indonesian GAAP — *Pernyataan Standar Akuntansi Keuangan* (PSAK)
2. The Statement of Sharia Accounting Standard
3. Capital-market regulations: Bapepam-LK No. VIII.G.7 (presentation and disclosure for listed
   entities), No. VIII.G.17 (accounting guidelines for securities companies), and circular
   No. SE-17/BL/2012 (financial-statement disclosure checklist)

| Property | Value | Source |
|---|---|---|
| Owner | Indonesia Stock Exchange | `[SI p.1]` |
| Version date | 2020-02-27 | `[SI p.1]` |
| Status | Final | `[SI p.1]` |
| Recognition | XBRL International "Acknowledged" | `[SI p.1]` |
| Built on | XBRL Specification 2.1 (2003-12-31, errata to 2013-02-20) · Dimensions (errata to 2012-01-25) · Formula 1.0 | `[SI p.1]` |
| References to other taxonomies | none | `[SI p.3]` |

**IDX does not claim the taxonomy is comprehensive**, and states that organisations using it may
need to add an extension taxonomy `[SI p.1]`. This is the taxonomy's own warning that an account
present in a financial report may have no exactly matching element — the handbook's tagging
instruction is to "select an account that closely represents that information" `[IL p.11]`.

IDX began developing XBRL-based reporting in 2012, and XBRL reporting became mandatory in 2015.
The taxonomy was initially limited to financial position, comprehensive income, changes in equity
and cash flow, and is being extended in stages to cover the Notes to the financial statements
`[XII]`.

### Namespaces

| Namespace URI | Name |
|---|---|
| `https://www.idx.co.id/xbrl/taxonomy/2020-01-01/cor` | Core Element Folder |
| `https://www.idx.co.id/xbrl/taxonomy/2020-01-01/dei` | Document Entity Folder |
| `https://www.idx.co.id/xbrl/taxonomy/2020-01-01/dei/cm` | Content Model Information |
| `https://www.idx.co.id/xbrl/taxonomy/2020-01-01/rt` | Role Type Information |
| `https://www.idx.co.id/xbrl/taxonomy/2020-01-01/ep/full` | All Entry Point Linkbase Information |
| `https://www.idx.co.id/xbrl/taxonomy/2020-01-01/ep/E24/DEI` | Document Entity Information |
| `https://www.idx.co.id/xbrl/taxonomy/2020-01-01/ep/E24/general` | General Industry Entry Point |
| `…/ep/E24/property` · `…/infrastructure` · `…/financesharia` · `…/securities` · `…/insurance` · `…/collective` · `…/financing` | the remaining seven entry points |

Source: `[SI pp.2–3]`. Two prefixes carry facts in a filing: **`idx-cor:`** for the core elements
(the reported figures) and **`idx-dei:`** for document and entity information. The taxonomy is
published as one entry-point schema per industry, all pointing into the shared core and DEI
folders — which is why the same element name means the same thing in every entry point.

---

## 2. Entry points

Because accounts vary across industries, the taxonomy is split into **eight entry points**, each a
separate schema `[SI pp.2–3]`. Creating an instance document begins by selecting the one that fits
the reporting company `[IL p.4]`.

| No. | Entry point | Schema name |
|---|---|---|
| 1 | General / Umum | `general` |
| 2 | Property / Properti | `property` |
| 3 | Infrastructure / Infrastruktur | `infrastructure` |
| 4 | Financial and Sharia / Keuangan dan Syariah | `financesharia` |
| 5 | Securities / Sekuritas | `securities` |
| 6 | Insurance / Asuransi | `insurance` |
| 7 | Collective Investment Contract / Kontrak Investasi Kolektif | `collective` |
| 8 | Financing / Pembiayaan | `financing` |

### An entry point classifies the statement layout, not the business

The handbook selects an entry point from a sector/subsector table `[IL p.5]`, and two properties of
that table decide how the classification may be used.

**One sector maps to several entry points.** Sector 8 (Finance) alone fans out across five:

| JASICA subsector | Entry point |
|---|---|
| 81. Bank | Financial and Sharia |
| 82. Financial Institution | Financing |
| 83. Securities Company | Securities |
| 84. Insurance | Insurance |
| 85. Investment Fund / Mutual Fund | Collective |
| 89. Others | *"Sesuai Nature bisnis"* — according to the nature of the business |

**And the mapping is not exclusive.** The table annotates the Property and Infrastructure rows as
*"(juga bagian dari General / Umum)"* — also part of General `[IL p.5]`. A property or
infrastructure company filing under the General entry point is therefore contemplated by the
specification, not an anomaly. Row 89 goes further and defers the choice to judgement.

Two consequences follow, and they are the reason this section exists:

1. **No lookup table can be built in either direction.** Sector does not determine entry point, and
   entry point does not determine sector.
2. **The entry point says nothing about what a company does.** It selects which role codes exist
   and how the statements are laid out. Which metrics are meaningful, and who the peers are, is a
   separate question that the format does not answer.

### The handbook's sector table is obsolete

`[IL p.5]` maps entry points from **JASICA** sectors (`1. AGRICULTURE` … `9. TRADE, SERVICES &
INVESTMENT`), in use since 1996. IDX launched **IDX-IC** on 25 January 2021 and completed the
switch on 3 May 2021 `[IDX-IC]`. IDX-IC classifies on market exposure across four levels — sector,
subsector, industry, subindustry — where JASICA had two.

Filings from 2021 onward therefore carry IDX-IC codes (`G. Financials`, `C. Industrials`) that do
not appear anywhere in the handbook's table, and the four DEI fields `Sector`, `Subsector`,
`Industry` and `Subindustry` ([#6](#7-dei--the-1000000-role)) are the four IDX-IC levels. The
sector→entry-point table cannot be applied to a current filing.

It is also unnecessary. The entry point is stated directly in each filing, twice: as the first
digit of the role codes ([#3](#3-role-code-grammar)) and as `idx-dei:EntityMainIndustry`, whose
values are the entry-point names in the table above.

---

## 3. Role code grammar

Every presentation role — and so every statement and every note — is identified by a seven-digit
code. The handbook publishes the codes as tables `[IL pp.7–9]` but never states the encoding; the
structure below is the invariant of those published tables.

```
X A B C D 0 0
│ │ │
│ │ └── variant within the statement type
│ └──── statement type
└────── entry point (1–8)
```

**Digit 1 — entry point.** `1`…`8` as listed in [#2](#2-entry-points). The six digits that follow
are the same across entry points for the same concept: `X210000` is the current/non-current
balance sheet in every industry that has one, `X510000` the direct-method cash flow statement.

> **Exception: the DEI role is `1000000` in every entry point** `[IL p.7]`. Its leading `1` is not
> an entry-point marker. It is the only role code shared verbatim across all eight, and the
> handbook is explicit that the DEI form is identical for all of them `[IL p.10]`.

**Digit 2 — statement type.**

| Digit | Statement type |
|---|---|
| `0` | DEI — only in `1000000` |
| `2` | Statement of financial position |
| `3` | Statement of comprehensive income |
| `4` | Statement of changes in equity |
| `5` | Statement of cash flows |
| `6` | Significant accounting policies and notes |

Digits `1`, `7`, `8` and `9` are not used in any published role code.

**Digits 3–4 — variant.** Two statements have variants, and both are the preparer's choice under
PSAK rather than a property of the industry.

*Statement of financial position:*

| Code | Presentation |
|---|---|
| `X210000` | current and non-current |
| `X220000` | order of liquidity |

*Statement of comprehensive income* — four combinations, encoded as `X3AB000` `[IL p.7]`:

| Digit 3 (`A`) | | Digit 4 (`B`) | |
|---|---|---|---|
| `1` | OCI presented net of tax (after tax) | `1` | expenses by function |
| `2` | OCI presented before tax | `2` | expenses by nature |

So `X311000` is by function / after tax, `X321000` by function / before tax, `X312000` by nature /
after tax, `X322000` by nature / before tax. PSAK 1 permits expenses to be presented by function or
by nature, and OCI to be presented after or before tax `[IL p.6]`.

*Statement of cash flows:* `X510000` direct method, `X520000` indirect method.

**A preparer files one variant of each statement, not all of them.** The handbook's process
selects a single presentation linkbase per statement `[IL p.6]`. Which variant a given filing
contains is therefore discoverable only from the filing itself.

**Note-role suffixes.** Beyond the seven digits, the published tables use two suffix conventions:

| Form | Meaning | Example from the handbook |
|---|---|---|
| trailing `100` / `110` in digits 5–7 | a disclosure block — the prose notes accompanying a numeric note | `X611000` fixed assets → `X611100` disclosure of notes for it |
| trailing letter `a` / `b` | two published variants of the same note; a preparer files one | `X691000a` / `X691000b` long-term bank loans |

---

## 4. Primary statement role codes

Reproduced from the handbook's *Table of Presentation Link selection* `[IL p.7]`.

| No. | Entry point | DEI | SoFP current/non-current | SoFP liquidity | SCI function, after tax | SCI function, before tax | SCI nature, after tax | SCI nature, before tax | Changes in equity | Cash flow direct | Cash flow indirect |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | General | 1000000 | 1210000 | 1220000 | 1311000 | 1321000 | 1312000 | 1322000 | 1410000 | 1510000 | n/a |
| 2 | Property | 1000000 | 2210000 | 2220000 | 2311000 | 2321000 | 2312000 | 2322000 | 2410000 | 2510000 | n/a |
| 3 | Infrastructure | 1000000 | 3210000 | 3210000 ⚠ | 3311000 | 3321000 | 3312000 | 3322000 | 3410000 | 3510000 | n/a |
| 4 | Financial and Sharia | 1000000 | n/a | 4220000 | n/a | n/a | 4312000 | 4322000 | 4410000 | 4510000 | n/a |
| 5 | Securities | 1000000 | n/a | 5220000 | 5311000 | 5321000 | n/a | n/a | 5410000 | 5510000 | n/a |
| 6 | Insurance | 1000000 | n/a | 6220000 | n/a | n/a | 6312000 | 6322000 | 6410000 | 6510000 | n/a |
| 7 | Collective Investment Contract | 1000000 | n/a | 7220000 | n/a | n/a | 7312000 | 7322000 | 7410000 | 7510000 | 7520000 |
| 8 | Financing | 1000000 | n/a | 8220000 | n/a | n/a | 8312000 | 8322000 | 8410000 | 8510000 | n/a |

Read from this table:

- **Only entry points 1, 2 and 3 publish a current/non-current balance sheet.** Financial, Securities,
  Insurance, Collective and Financing publish the liquidity form only.
- **The income-statement variants available differ by entry point.** Financial, Insurance,
  Collective and Financing publish the by-nature pair only; Securities publishes the by-function
  pair only; General, Property and Infrastructure publish all four.
- **Changes in equity has exactly one code per entry point** — the handbook states each entry point
  has only one `[IL p.6]`.
- **Cash flow is direct-method** for every entry point. The handbook's prose says operating cash
  flow may be prepared by the direct method "except for the collective investment contract which
  can still be prepared using the indirect method" `[IL p.6]` — see the contradiction noted in
  [§8](#8-known-defects-in-the-published-specification).

⚠ marks a published defect, not a real code. See [#7](#8-known-defects-in-the-published-specification).

---

## 5. Roles are self-describing

A presentation role carries a human-readable title, and the handbook writes role codes and titles
together throughout `[IL pp.6–9]`:

```
[1210000] Statement of financial position presented using current and non-current
          - General Industry
[1311000] Statement of comprehensive income, OCI components presented net of tax,
          by function - General Industry
[1510000] Statement of cash flows, direct method - General Industry
[1410000] Statement of changes in equity - General Industry
```

Three fields are recoverable from the title alone: the statement, the variant, and the industry —
that is, the entry point. This is what makes the format robust against the defects in #7 and
against taxonomy drift between versions: the authoritative statement of what a role is travels
with the role, not with the handbook.

---

## 6. DEI — the `1000000` role

**All reports begin with the DEI form, and it is identical for all entry points** `[IL p.10]`. Its
elements carry the `idx-dei:` prefix `[SI p.2]`.

Fields published in the handbook's completed DEI example `[IL p.10]`:

| Field | Notes |
|---|---|
| Entity name | |
| Explanation of change in name from the end of the preceding reporting period | |
| Entity code | the exchange ticker |
| Entity identification number | |
| Entity main industry | the **entry point** name, e.g. `Umum / General` |
| Sector · Subsector | IDX-IC levels 1–2 in current filings (see §2) |
| Controlling shareholder information | |
| Type of entity | e.g. local company, Indonesian jurisdiction |
| Type of listed securities | e.g. `Saham / Stock` |
| Type of board on which the entity is listed | e.g. `Utama / Main` |
| Whether the financial statements are of an individual entity or a group | e.g. `Entitas grup / Group entity` |
| Period of financial statements submissions | e.g. `Tahunan / Annual` |
| Current period start date · Current period end date | |
| Prior period start date · Prior period end date | |
| Prior year end date | |
| Description of presentation currency | e.g. `Rupiah / IDR` |
| Conversion rate at reporting date if presentation currency is other than rupiah | |
| Level of rounding used in financial statements | e.g. `Satuan Penuh / Full Amount` |
| Type of report on financial statements | e.g. `Diaudit / Audited` |
| Type of auditor's opinion | e.g. `Wajar Tanpa Pengecualian / Unqualified` |
| Matters disclosed in emphasis-of-matter or other-matter paragraph, if any | |
| Result of review engagement | |
| Date of auditor's opinion or result of review report | |
| Current year auditor · Name of current year audit signing partner | |
| Number of years served as audit signing partner | |
| Prior year auditor · Name of prior year audit signing partner | |
| Whether in compliance with Bapepam-LK VIII.G.11 (board responsibility for financial statements) | |
| Whether in compliance with Bapepam-LK VIII.A.2 (independence of the accountant providing audit services) | |

Two fields need care because the format itself limits what they can be used for:

- **Conversion rate** is defined only for a presentation currency other than rupiah `[IL p.10]`. Its
  field name states the condition; the currency field is what says whether the condition holds.
- **Level of rounding** is a document-level statement, while `scale` is an attribute of each
  individual fact ([#6.1 of the Inline XBRL model](#71-the-tagged-element)). A single value for the
  whole document cannot describe facts that carry different scales.

### 6.1 The tagged element

Reported values are carried by the Inline XBRL elements `ix:nonFraction` (numeric) and
`ix:nonNumeric` (non-numeric). Their attributes are defined by `[iXBRL]`, not by IDX:

| Attribute | On | Required | Meaning |
|---|---|---|---|
| `name` | both | yes | the concept, as a QName — hence the `idx-cor:` / `idx-dei:` prefix |
| `contextRef` | both | yes | references an `xbrli:context` by id — the period and dimensions |
| `unitRef` | `nonFraction` | yes | references an `xbrli:unit` by id |
| `decimals` / `precision` | `nonFraction` | one of the two, unless nil | rounding precision / significant figures |
| `scale` | `nonFraction` | no | power-of-ten multiplier |
| `sign` | `nonFraction` | no | when present its value is `-`, meaning the value is negative |
| `format` | both | no | a transformation rule, by QName, from the displayed text to an XBRL-valid value |
| `escape` | `nonNumeric` | no | whether the content is HTML-escaped |
| `xsi:nil="true"` | both | no | the element carries **no value** |

**The value of a numeric fact** is defined by the specification as: take the element's text, apply
the `format` transformation if present, multiply by `10^scale` if `scale` is present, and change
the sign if `sign` is present `[iXBRL]`.

```
value = transform(text) × 10^scale        negated when sign="-"
```

Three properties of this definition matter downstream:

- **`scale` is per element, not per document.** Nothing in the format prevents one file from
  carrying facts at different scales — and nothing makes the DEI's level-of-rounding authoritative
  for any particular fact.
- **`sign` is independent of the text.** A negative fact may be written with positive text and
  `sign="-"`; dropping the attribute silently changes the number.
- **A nil element carries no value at all**, and `decimals`/`precision` are not required on it
  `[iXBRL]`. A nil element is a taxonomy line item the preparer did not report — an absence, not a
  zero.

Element and attribute names are **namespaced and case-sensitive** (`unitRef`, `contextRef`,
`nonFraction`), as required of any XML vocabulary.

### 6.2 Contexts

`contextRef` is a reference: it names an `xbrli:context` element that carries the actual period and
any dimensional members `[iXBRL]`. The identifiers themselves are opaque strings — the format
assigns them no meaning, so the mapping from a `contextRef` to a period is only ever what the
instance document says it is.

---

## 7. Known defects in the published specification

Each of these is an inconsistency **inside the published documents**, verifiable by reading them
against themselves. They are the reason §5 says to read roles from the filing rather than from the
table.

| # | Defect | Where |
|---|---|---|
| 1 | The Infrastructure row prints **`3210000` in both balance-sheet columns** — current/non-current *and* order of liquidity. By the uniform `X210000` / `X220000` pattern the liquidity code should be `3220000`, but no such code is published. | `[IL p.7]` |
| 2 | The disclosure of notes for PPE is **`4611110` in the Financial column** while every other entry point uses `X611100`. The pattern is otherwise exact across all eight. | `[IL p.8]` |
| 3 | **`X621100` is assigned to two different notes** in adjacent rows: "notes payable interest information" and "disclosure of notes for notes payable". | `[IL p.8]` |
| 4 | **`X621000` collides across sections**: "disclosure of notes for trade receivables" on one page, "notes payable" (`X621000a` / `X621000b`) on the next. | `[IL pp.7–8]` |
| 5 | The indirect-method cash flow statement is **listed two ways**: the note table publishes `1520000`, `2520000`, `3520000` and `7520000`, while the summary table shows an indirect code for the Collective entry point only, and the prose restricts the indirect method to collective investment contracts. | `[IL pp.6–7]` |
| 6 | The section heading for the statement of comprehensive income prints **`[1210000]`** — the balance-sheet code — while the text below it correctly selects `[1311000]`. | `[IL p.6]` |
| 7 | **"Annual average interest rate Third Party Funds" appears twice**, as `4624100` under third-party funds and again as `4626100` under temporary syirkah funds, where the label should refer to syirkah funds. | `[IL p.9]` |
| 8 | Typographic errors in the summary: **"Propertiey"** Industry Entry Point, Document Entity **"Infirmation"**, and the entry-point linkbase file given as **`ep-full.sxd`** rather than `.xsd`. | `[SI pp.2–3]` |

### Gaps rather than defects

- **The sector→entry-point table cannot be applied to current filings** — it is built on JASICA,
  retired in 2021 (§2).
- **Entry point 7 (Collective Investment Contract) is published but rarely exercised.** It is the
  only entry point with an indirect-method cash flow statement in the summary table, and defect 5
  leaves its status ambiguous.
- **The taxonomy is declared non-comprehensive** `[SI p.1]`, so no enumeration in this document —
  including §5 — can be treated as closed.

---

## 8. Conventions not defined in the published specification
 
Everything above is sourced. The conventions below govern IDX inline XBRL filing packages but are
**not** described in either IDX document or in `[iXBRL]`. They are recorded here as unsourced, and
should be treated as facts about a generator's output rather than as part of the taxonomy: not
versioned, not guaranteed, and subject to change without any published notice.

- **Packaging.** The handbook describes the deliverable as an instance document plus a schema
  (`.xbrl` + `.xsd`) `[IL p.12]`. Inline XBRL packages distributed for listed companies instead
  contain one XHTML file per presentation role, named after the role code. The consequence is
  useful — the filing arrives already split by statement — but it is not a published guarantee.
- **`contextRef` identifiers.** The specification treats these as opaque ids (§7.2). IDX filings
  use a fixed vocabulary of readable names distinguishing the current period from prior ones, in
  both duration and instant forms, and compose dimensional identifiers by appending the role code
  and member names to a base identifier. Neither the vocabulary nor the composition rule is
  published.
- **Role-code suffixes beyond `a` / `b`.** The letter variants in §3 are published. Suffixes marking
  a breakdown table or a prior-year presentation are not.

**The mitigation for all three is the same** and it is available in the format itself: roles state
their own identity (§6), and an instance document defines its own contexts (§7.2). Read both from
the file rather than from a rule.

---

## References

- *IDX Taxonomy 2020 — Instance Document Creation Illustration*, IDX XBRL Team, Jakarta, February
  2020 — [idx.co.id/media/oxziiysv/04_idx_taxonomy_2020_guide_ver_2.pdf](https://www.idx.co.id/media/oxziiysv/04_idx_taxonomy_2020_guide_ver_2.pdf)
- *Summary Information for IDX Taxonomy 2020*, IDX, 2020-02-27 —
  [idx.co.id/media/8133/03_summary-information-for-idx-taxonomy-2020.pdf](https://idx.co.id/media/8133/03_summary-information-for-idx-taxonomy-2020.pdf)
- IDX — XBRL landing page: [idx.co.id/en/listed-companies/xbrl](https://www.idx.co.id/en/listed-companies/xbrl/)
- *Inline XBRL 1.1*, XBRL International Recommendation 2013-11-18 —
  [xbrl.org/Specification/inlineXBRL-part1](https://www.xbrl.org/Specification/inlineXBRL-part1/REC-2013-11-18/inlineXBRL-part1-REC-2013-11-18.html)
- XBRL International — *Indonesia Extends XBRL to Notes*:
  [xbrl.org/news/indonesia-extends-xbrl-to-notes](https://www.xbrl.org/news/indonesia-extends-xbrl-to-notes/)
- IDX-IC replacing JASICA, January 2021 —
  [antaranews](https://jabar.antaranews.com/berita/236912/bei-implementasikan-klasifikasi-industri-baru-idx-ic-gantikan-jasica) ·
  [CNBC Indonesia](https://www.cnbcindonesia.com/market/20210129110745-19-219615/pertajam-klasifikasi-industrial-bei-ganti-jasica-jadi-idx-ic)
- IDX XBRL team: `xbrl@idx.co.id`

### Copyright

The IDX Taxonomy is Copyright © 2014-04-08, Indonesia Stock Exchange, and Copyright © XBRL
International. Its licence permits derivative works that comment on or otherwise explain the
taxonomy, provided the copyright notice is reproduced and a link to the original taxonomy is
included — both conditions are met by this section and by the References above. The taxonomy is
provided on an "AS IS" basis with all warranties disclaimed. See *Summary Information*, Appendix A
`[SI pp.4–5]`.
