# ADR-0028: Separate fixed loan payments from inflation in FIRE projections

**Status:** Accepted
**Date:** 2026-12-18

## Context

The F8.12 live-loan model treated the entered annual expenses as including loan payments, then
inflated the entire entered amount with inflation and subtracted each included loan's nominal
annual payment only from its payoff year onward. That left inflation on the loan payment during
every year before payoff and conflicted with the documented promise that loan payments are fixed
nominal amounts while the rest of the expense line inflates.

The issue's regression shows the effect: starting in 2025 with €36,000 annual expenses
including a €12,000 fixed loan ending in 2035 and 3% inflation, the old convention reported
€36,380.99 in 2035. Inflating only the €24,000 of living costs gives €32,253.99. The convention
also has to coexist with ignored loans, current-year payoffs, expense-change events, the
understated-expenses warning, structured negative-line errors and sensitivity scaling without
schema, migration or archive changes.

## Decision

- The entered annual expenses `E0` are expected to include loan payments. For every **included**
  loan, `S` is the sum of its recurring annual payments. The signed living baseline is
  `B0 = E0 - S`, deliberately unclamped; it may be negative when included payments exceed the
  entered expenses.
- For each projection year `y` with start-year offset `t`, the living baseline is
  `B_y = inflate(B0, inflation, t)` with one closed-form half-up rounding. Expense-change events
  stay separate components inflated from the start year and active from their event year. An
  included loan contributes its fixed nominal annual payment as `L_y` only while
  `y < payoff_year`. The yearly expense line is `expenses_y = B_y + A_y + L_y`.
- An **ignored** loan is not subtracted and has no fixed component or payoff drop: its payment
  stays entirely inside the entered expenses and inflates with `B_y` through the horizon.
- A payoff in the current year fails `y < payoff_year` in the first row, so the payment
  disappears from the first row and never inflates. Other payoff timing is unchanged: the full
  annual payment is absent from the payoff year. Since #491, the current-year row prorates
  active recurring payments with all other recurring expenses.
- `ProjectionRow.loan_payment` keeps its reporting semantics: included loans before payoff plus
  ignored loans throughout the horizon. It is part of `expenses`, not subtracted a second time.
  No-loan projections and all public projection signatures stay unchanged.
- A negative effective expense line raises the existing structured `expenses_negative` error
  with the row year. `field` is `loans` when the loan-adjusted base line before expense changes
  is negative and `events` when an expense change drives the line below zero; the line is never
  clamped and a plan cannot declare FIRE from negative expenses.
- The understated-expenses warning remains visible when active scheduled payments exceed the
  entered expenses, in saved results (including blocked saved projections) and in preview error
  paths using the posted expenses.
- Sensitivity scales the signed living baseline, each expense-change event and each recurring
  annual loan payment with one rounding per component. It reconstructs the entered expenses
  from the scaled living baseline and scaled included payments. Payoff years and include/ignore
  flags stay fixed. The base cell reuses the direct projection. A scaled negative cell raises
  the visible structured `SensitivityError`. An invalid saved plan keeps its projection error.
- Only the live-loan explanatory help copy and its EN/PL catalogs change on the UI side. There
  is no schema, migration, archive-format, dependency or route/template finance-math change.

## Consequences

- Living costs inflate while included loan payments stay fixed in nominal money through the
  year before payoff. Loan-heavy plans no longer have inflation left on payments that stop at
  payoff, which changes pre-payoff expenses, FIRE metrics and sensitivity cells for plans with
  included loans.
- Because the living baseline is unclamped, entered expenses below the included scheduled
  payments produce a negative line once the payment is no longer active (or in the first row for
  a current-year payoff). The projection blocks with the year and the warning remains visible
  instead of silently clamping or inventing spending.
- Ignored loans and plans without loans keep their previous expense paths; an ignored loan's
  payment is reported in `loan_payment` but is neither subtracted nor added separately.
- The fixed-nominal assumption remains an approximation when a loan's rate, payment or
  overpayment schedule changes in the future; the live annual payment and payoff year are read
  from the loan schedule on every calculation and documented as such in `docs/fire.md`.
- Rounding stays deterministic and integer-only. Scaling the living baseline directly keeps
  an exact zero baseline at zero, even when rounded loan payments sum to a different amount
  than rounding their unscaled total.
