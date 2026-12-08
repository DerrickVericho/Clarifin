# Clarifin — Product

*Clarify your financial statement.*

## What it is

Currently **Clarifin** writes equity research reports on companies listed on the Indonesia Stock Exchange (IDX). A user names a company and a span of periods; Clarifin returns a written report shaped like broker research: what the company does, how its numbers moved, and why.

## Who it is for

Investors who want a company research report quickly and accurately, without opening each financial report one by one. They want a company's financial track record in one document, and they want to be able to check any figure in it themselves.

## The problem it solves

A company's financial story is spread across many reports: one filing per period, each with several statements. Building a multi-year picture means opening them one by one, copying figures and computing ratios by hand, which is slow and easy to get wrong.

## What the user does and gets

The user asks in plain language, for example *"generate <ticker>, 5 years"*.

They get back one of two things:

- A PDF report covering the requested periods.
- A precise statement of what is missing: which periods, whether each is late or simply not yet published, and what to upload first.

## What the report contains

1. **Company profile** — who the issuer is, its business and reporting basis.
2. **Financial statements** — balance sheet, income statement and cash flow across the requested periods.
3. **Ratios** — chosen for the kind of business: a bank is read through different ratios than a non-financial company.
4. **Growth** — year over year and quarter over quarter.
5. **Narrative** — what happened in each period and why.
6. **Commentary from disclosures** — one-off items, write-offs, segment notes, drawn from the issuer's own prose.
7. **Market context** — valuation multiples and peer comparison, only when a market-data source is in use (see Open decisions).
8. **Charts** — drawn from the same tables the narrative cites.
9. **Sources** — every figure in the report listed with where it came from.

## Where the data comes from

| Source | Gives | Status |
|---|---|---|
| IDX filings (XBRL), uploaded into Clarifin | Financial statements, issuer profile, reporting basis | In use |
| Market-data API | Share prices, shares outstanding, market capitalisation | Open |
| Web search | News, corporate actions, context the filings do not hold | Open |
| Issuer publications | Annual report and public expose prose: strategy, guidance, segments | Open |

Filings are the backbone: every report starts from them. Other sources add context and market figures around them; none of them replaces a filed figure.

## How numbers are handled

**The governing principle:** numbers never come from a language model.

Every number in a report is one of:

- **Filed** — read from a filing, traceable to the filing, statement and period.
- **Computed** — calculated in code from filed or fetched numbers.
- **Fetched** — retrieved by code from an external source, labelled with the source and the access date.

Models read the request, read prose, write prose, and check the draft against the computed table. A sentence whose number does not match the table is sent back for revision rather than published.

## Behaviour that matters to the user

- What data is available is answered by querying Clarifin's store, never by asking a model.
- A request for a period that cannot exist yet (a fiscal year not yet over) is answered as a calendar fact, not reported as a gap.
- The draft is checked before it ships.
- When an issuer restates a period, both versions are kept; the report uses the latest and can say what changed.

## Getting filings in

IDX does not allow automated downloads, so the download stays manual: the user downloads an issuer's filing package from IDX. Clarifin takes it from there, either uploaded by hand in the browser or picked up by a folder watcher that uploads each finished download.

- Uploading the same file twice changes nothing.
- A revised filing for a period already stored is kept alongside the original.
- A filing Clarifin cannot interpret with confidence is rejected with a clear reason, never half-imported.

Only trusted uploaders can add filings; anyone signed in can request a report.

## What the report will not contain

- **No forecasts, target price or BUY / HOLD / SELL rating.** These are analyst judgement applied to assumptions; a model producing them would be inventing numbers.
- **No investment advice.** Clarifin produces a document shaped like broker research. It is a personal analysis tool, and nothing in it is a recommendation.

## Sector coverage

Every IDX filing can be read, whatever the sector. Analysis is sector-specific: a bank and a property developer are judged by different ratios. The kind of business is decided from the issuer's industry classification, not from the filing format.

Analysis starts with two frameworks, banking and general non-financial. Further sectors are added one at a time.

## Success criteria

The product works when all of these hold:

1. A request for a multi-year report either produces a PDF or names exactly what is missing.
2. A filing uploaded into Clarifin can be used in a report without manual steps.
3. Every number in a report traces to its source.
4. The draft check catches a number deliberately corrupted in the draft.
5. A banking report and a non-financial report are both produced by the same pipeline.

## Open decisions

- **Which external sources are used.** Market-data API, web search, issuer publications, or none yet.
- **How a web-found number is admitted.** Whether a figure found through web search may appear at all, and if so how code, not a model, confirms it.
- **What counts as having a year.** Only an audited annual filing, or does the fourth-quarter interim filing suffice.
- **Report language.** Indonesian, English, or both.
