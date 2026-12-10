# AGENTS.md — report

Turns stored filings into a company report. The root `AGENTS.md` still applies;
this file adds what is specific here.

**Status:** tentative.

## Documents

| Document | Covers |
|---|---|
| `stash/FRAMEWORKS.md` | Concept mappings and metric frameworks. Parked in `stash/` with their loader and engine; nothing outside `stash/` imports them yet |
| `stash/` | This folder are currently inactive and draft for mapping to DB. Will be continue when need access to DB after web search done. 

## Rules

1. **Numbers come from filings or from code.** Models read and write prose; they never
   compute, choose or look up a number from a filing.
2. **Every number carries a source label:** read from the filing, computed from the filing,
   or found on the web with its site and access date.
3. **Report code stays in this feature.** A capability moves to its own package only when a
   second feature uses it. Imports run feature → capability package → `shared`, never back.
4. **LLM code lives in `agents/`.** Model clients, agents, prompts and the tools they call go
   there; plain search, repositories and period logic stay at the package root. Tools share one
   `agents/tools.py` until a second tool arrives, then they get an `agents/tools/` folder.
