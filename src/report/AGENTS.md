# AGENTS.md — report

Service 2: turns stored filings into a company report. The root `AGENTS.md` still applies;
this file adds what is specific here.

**Status:** tentative.

## Documents

| Document | Covers |
|---|---|
| `docs/FRAMEWORKS.md` | The metric dictionaries in `frameworks/` |

## Rules

1. **Numbers come from filings or from code.** Models read and write prose; they never
   compute, choose or look up a number from a filing.
2. **Every number carries a source label:** read from the filing, computed from the filing,
   or found on the web with its site and access date.
3. **Report code stays in this feature.** A capability moves to its own package only when a
   second feature uses it. Imports run feature → capability package → `shared`, never back.
