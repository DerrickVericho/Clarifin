# Frameworks

Metric dictionaries in `frameworks/`. Each file says which XBRL concepts feed which report
metrics.

**Status:** tentative. No loader reads these files yet. The meanings below are the contract
the loader will implement; TOML itself gives these names no meaning.

## Files

| File | Covers |
|---|---|
| `common.toml` | What every issuer has, whatever its sector |
| `<sector>.toml` | What one sector adds or replaces |

A sector file names `common` in `extends`. Inheritance is one level: a sector never extends
another sector. A key the sector redefines replaces the one in `common.toml`, so a metric or
check that does not suit a sector is replaced in that sector's file.

## Sections

| Section | Holds | Names concepts |
|---|---|---|
| `[framework]` | `name`; in sector files also `extends` and `subindustries` (the IDX-IC codes covered) | no |
| `[inputs]` | Each input as a list of concepts, summed | yes, the only section |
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
