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
4. **Three sibling folders, imported one way: `agents/` → `web_search/` → `llm/`.** `llm/` holds
   the model clients and how to call them, and imports neither of the others. `web_search/` is
   used only through its `service.py` and `records.py`, except by `dependencies.py`, and never
   imports `agents/`. `agents/` holds the agents, their prompts and the tools they call.
   Repositories and period logic stay at the package root. Tools share one `agents/tools.py`
   until a second tool arrives, then they get an `agents/tools/` folder.
5. **Wiring lives in `dependencies.py` only.** It picks the providers from the settings and
   builds the clients and agents; agents and writers receive ready clients, so the router
   stays short.
