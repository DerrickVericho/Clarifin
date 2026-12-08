# Frameworks

Two layers turn stored facts into report metrics. They meet on input names.

**Status:** tentative, parked. This file, its loader and engine live in `stash/` until the report uses them. The meanings below are the contract the loader implements; TOML
itself gives these names no meaning. A file with an unknown key, a malformed concept, a
derived value built from itself, or an entry point claimed by two mappings fails to load.

## Layers

| Folder | Maps | Chosen by | Holds |
|---|---|---|---|
| `mappings/` | input name → XBRL concepts | the filing's entry point | `[mapping]`, `[inputs]` |
| `frameworks/` | business rules over input names | the issuer's business (IDX-IC subindustry) | `[framework]`, `[derived]`, `[metrics]`, `[checks]` |

In each folder, `common.toml` covers every issuer and other files add or replace. A key a
file redefines replaces the one in `common.toml`. A framework that uses an input the
filing's mapping does not provide gets "not available" for everything built on it.

A sector framework names `common` in `extends`. Inheritance is one level: a sector never
extends another sector.

## Sections

| Section | Holds | Names concepts |
|---|---|---|
| `[mapping]` | `name`; in entry-point files also `entry_point` | no |
| `[inputs]` | Each input as a list of concepts, summed | yes, the only section |
| `[framework]` | `name`; in sector files also `extends` and `subindustries` (the IDX-IC codes covered) | no |
| `[derived]` | Values built by summing inputs or other derived values | no |
| `[metrics]` | Ratios shown in a report | no |
| `[checks]` | Accounting identities a filing must satisfy | no |

## Keys

| Key | Meaning |
|---|---|
| `label` | Name printed in the report |
| `num`, `den` | Numerator and denominator |
| `annualize` | Scale a year-to-date numerator to twelve months |
| `average = "den"` | Average the denominator over the prior fiscal-year end and the period end |
| `left`, `right` | The two sums of a check, which must be exactly equal |

## Markers

| Marker | Where | Meaning |
|---|---|---|
| leading `-` | `[inputs]` | Negate the concept's value; only where the filed sign is the opposite of the input's meaning |
| leading `-` | `[derived]`, `[checks]` | Subtract |
| trailing `?` | `[inputs]` | The issuer may legitimately not have this concept; it counts as 0 when not tagged |

## Rules

1. **Read by code, never by a language model at report time.** Models receive the computed
   table.
2. **Mappings are decided once and reviewed by a person.** Nothing guesses a concept while a
   report is being made.
3. **Match on `fact.concept`, not on `label`.** Only plain facts count (`members = '{}'`).
   Whether a value is a balance or a year-to-date flow comes from `fact.is_instant`.
4. **Missing is not zero.** An input with no tagged concept is "not available", and so is
   everything built on it, unless its concepts are marked `?`.
5. **A failed check** makes the affected metrics "not available" and flags the filing for
   review.
6. **Values keep the filing's currency.** Nothing is converted here.
7. **Growth is not declared here.** It is computed for any input or derived value.
8. **No comments in the TOML files.** Anything that needs explaining belongs in this file.
