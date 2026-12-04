# Clarifin — Product Definition

*Clarify your financial statement.*

Clarifin turns Indonesian issuers' XBRL financial filings into equity research reports. It exists because the raw material for good analysis is public and free — IDX publishes every listed company's financials as machine-readable XBRL — while the analysis built on top of it is not.

The product is aimed at a retail investor working from free sources who wants a broker-grade written report on a company they follow, produced from filings they can verify themselves.

**The governing principle:** numbers never come from a language model. Figures are parsed from tagged filings and computed in code; the model reads prose, writes prose, and checks the draft against the computed table. A report whose numbers cannot be traced to a filing is not a feature of this product.

---

## The MVP: two services

The MVP is two independent services. Each is useful without the other, which is what makes them a sensible first cut — filings can accumulate from day one while report generation is still being built.

### Service 1 — Ingest a filing

**What the user does.** Downloads an issuer's `inlineXBRL.zip` from IDX's [Financial and Annual Reports page](https://www.idx.co.id/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan/). The folder watcher uploads it as soon as the download finishes; uploading it by hand in the browser also works.

**What the system does.** Parses it, normalises every reported figure, and stores it with full provenance. Governed end to end by [EXTRACTION_METHODOLOGY.md](EXTRACTION_METHODOLOGY.md).

**What the user gets back.** A confirmation naming the issuer, the period, and how many facts were stored — plus any warnings raised during the run.

The implemented interface is synchronous `POST /v1/filings`, accepting one ZIP via multipart field `file`. It returns 201 for a committed filing or 200 for an existing duplicate. Only a caller with the `admin` or `uploader` role may upload: a machine through an API key, or a person signed in with Google in the browser. Any Google account with a verified email can sign up, and starts as `user`, which cannot upload. Keys are issued and revoked, and people's roles raised or accounts disabled, from the terminal, never over HTTP. See [API.md](API.md) for request/response fields, limits and failure codes.

**Behaviour that matters to the user:**

- Uploading the same file twice changes nothing. Identity is the file's hash.
- An issuer that *revises* a filing for a period it already reported is accepted as a separate record, not rejected as a duplicate. Restatements are the thing being tracked, not an error.
- A filing the system cannot interpret with confidence is rejected with a clear reason. It is never partially imported and reported as successful.

**Upload is the foundation; the download stays manual.** `POST /v1/filings` is the one way a filing enters the store. Uploading by hand in the browser is optional, and automation is built as callers of that endpoint, never as a second ingest path. The download itself stays manual because `idx.co.id` refuses automated requests. The steps around it are automated:

- **Folder watcher.** A small client process watches one dedicated folder the browser downloads into, and uploads each finished `.zip` through the same endpoint with an `uploader` API key. Uploaded files move to `done/`, and rejected files move to `failed/` beside a note giving the reason, so nothing is lost silently. Because identity is the file's hash, dropping the same file twice is harmless. How to run it is in [OPERATIONS.md](OPERATIONS.md#folder-watcher).
- **Worklist** (planned next). A list of the issuer and period pairs not yet in the store, so the person downloading knows exactly what to fetch. It can be driven by the periods Service 2 reports as missing, so a backfill grows with demand rather than starting with every issuer at once.

### Service 2 — Generate an equity research report

**What the user does.** Asks for a report in plain language — *"generate &lt;ticker&gt;, 5 years"*.

**What the system does.**

1. Reads the request into a specification: which issuer, which periods.
2. Checks what is already stored, and answers precisely — which periods are present, which are missing, and whether a missing one is late or simply not yet published. A request for FY2025 in March 2026 is a calendar fact, not a data gap.
3. If coverage is sufficient, loads the facts, computes the metrics, writes the narrative, checks every number in that narrative against the computed table, and renders the PDF.

**What the user gets back.** Either a PDF, or a specific statement of what to upload first.

**Behaviour that matters to the user:**

- Coverage is answered by querying the store, never by asking a model what it thinks is there.
- Every figure in the report traces to a filing, a role, and a period.
- The draft is checked before it ships. A sentence whose number does not match the computed table is sent back for revision rather than published.

---

## Product flow

```
   ┌────────────┐
   │ FE Client  │  upload filing  ──────────────► Service 1
   │            │  ask for report ──────────────► Service 2
   └────────────┘
   ┌────────────┐
   │ Folder     │  upload each finished ZIP ────► Service 1
   │ watcher    │
   └────────────┘

Service 1  ─────────────────────────────────────────────────────────
   Extraction        deterministic, no model involved
     ├─ read DEI                     issuer, period, currency, dates
     ├─ read each role file          balance sheet, P&L, cash flow, notes
     └─ normalise and store          166–822 facts per filing
                                                              │
                                                              ▼
                                                        ┌──────────┐
                                                        │ Postgres │
                                                        └──────────┘
                                                              │
Service 2  ─────────────────────────────────────────────────────────
   Intake            model reads the request into a specification
   Coverage check    SQL; deterministic; decides nothing on its own
   Load              one query per report, then everything in memory
   Analysis          per-sector; metrics computed in code
   Narrative         model writes, using only the computed table and
                     the prose disclosures from the filing
   Guardrails        model re-checks every number in the draft against
                     the table; failures go back for one revision
   Render            charts and layout → PDF
```

The extraction stage carries no language model at all. IDX already splits a filing into one file per statement, and every figure inside carries its own concept, period, unit and scale — so reading it is parsing, not interpretation. The models earn their place further along, where judgement actually exists: reading the request, reading footnote prose, writing, and checking.

---

## What the report contains

- Company profile and reporting basis, from the filing itself
- Financial statements across the requested periods
- Sector-appropriate ratios, computed in code
- Growth analysis, year over year and quarter over quarter
- Narrative sections explaining what happened and why
- Commentary drawn from the filing's prose disclosures — write-offs, one-off items, segment notes
- Charts generated from the same tables the narrative cites

## What the report will not contain

Stated as decisions, so the boundary is deliberate and visible to the user.

**No forecasts.** No 2026F/2027F columns. Projections are analyst judgement applied to assumptions, not something derivable from filings. A model producing them would be inventing numbers, which the governing principle forbids.

**No target price and no BUY / HOLD / SELL rating.** Both follow from a forecast that does not exist here.

**No valuation multiples and no peer comparison.** P/E, P/BV, dividend yield and peer tables require share prices and market capitalisation. XBRL contains neither. Adding them requires a price source that is not part of this MVP.

**No management guidance.** That lives in public expose decks and earnings calls, which are out of scope for now. The consequence is real and worth naming: the report explains the past well and says little about the future.

**Not investment advice.** Clarifin is a personal analysis tool. It produces a document shaped like broker research; it is not broker research, and no part of it is a recommendation.

---

## Sector coverage

Two different things are meant by "sector", and they are covered to different depths.

**Parsing is sector-complete.** Seven of the eight IDX taxonomy entry points have been verified against live filings — General, Property, Infrastructure, Financial and Sharia, Securities, Insurance, Financing. Only Collective Investment Contract is unsampled. One parser handles all of them; see [TAXONOMY.md](TAXONOMY.md) §2.

**Analysis is not, and this is the main sizing decision left.** A bank's report is built from net interest margin, CASA and loan quality; a property developer's from marketing sales and inventory turnover. Each framework is separate work, and the taxonomy will not tell you which one to apply — property developers exist that file under the General entry point, so the entry point is no guide to the business. The analysis stage has to judge that, weighing the IDX-IC sector against the accounts the issuer actually reports.

Recommendation: ship two frameworks in v1 — banking, and a general non-financial one — and add sectors as separate increments. Two is enough to prove the seam is real rather than asserted. Shipping eight at once is not an MVP.

---

## Scope boundaries

| In | Out, for now |
|---|---|
| XBRL financial filings | Public expose decks, earnings calls, news |
| Upload through the API, by hand or by the folder watcher | Automated download from IDX |
| Historical analysis | Forecasts, target prices, ratings |
| Figures from filings | Market prices, valuation multiples, peer tables |
| Primary-statement facts | Dimensional breakdowns — stored as skipped, not lost |
| Indonesian issuers, IDR | Non-IDR reporters |

---

## Success criteria

The MVP is done when all of these hold:

1. A filing uploaded through Service 1 is queryable through Service 2 without manual steps.
2. Re-uploading a filing changes nothing; uploading a revision of the same period is kept alongside the original.
3. A request for a multi-year report either produces a PDF or names exactly which periods are missing.
4. Every number in a generated report traces to a filing, a role and a period.
5. The guardrail stage catches a number deliberately corrupted in the draft.
6. A banking report and a non-financial report are both produced from the same pipeline, with no sector knowledge anywhere in the extraction stage.

---

## Open decisions

- **Which sector frameworks ship in v1.** Recommendation above; the call is the owner's.
- **What counts as "having" a year.** Only an audited annual filing, or does TW4 suffice? This determines what the coverage check reports and what it asks the user to do.
- **Whether a price source enters the MVP.** It would unlock relative valuation. It also adds a dependency and a class of data the governing principle has to be extended to cover.
- **Report language.** Indonesian, English, or both.

---

## Related documents

| Document | Covers |
|---|---|
| [TAXONOMY.md](TAXONOMY.md) | How IDX XBRL filings are structured |
| [EXTRACTION_METHODOLOGY.md](EXTRACTION_METHODOLOGY.md) | How a filing becomes stored facts |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Services, agents, orchestration, schema |
| [EVAL.md](EVAL.md) | How report quality is measured |
