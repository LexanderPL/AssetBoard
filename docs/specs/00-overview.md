# AssetBoard — product & technical overview (working title)

Status: draft v1. This file is the shared "constitution". Milestone specs (`M0`…`M10`) refer to it.

## 1. Vision and principles

A self-hosted web app that replaces a personal finance spreadsheet (monthly income/expense sheets with planned-vs-actual summaries, net worth, investment portfolio, mortgage calculator, FIRE projection) and adds what spreadsheets cannot do: recurring items with reminders, variable income, optional tax modelling, multi-user + SSO, derived history, backups.

1. **Spreadsheet-fast data entry.** Adding a transaction is a keyboard-driven inline row, not a modal form.
2. **Optional complexity.** Taxes, recurring items, loans, FIRE, multi-currency, work logs: all can be ignored; the app works with just categories and transactions.
3. **Correctness first.** Finance math lives in pure functions with golden tests against independent oracles.
4. **Self-hosting first.** One container, SQLite, no required external service. Online features (price feeds, notifications, SSO) degrade gracefully when unavailable.
5. **Your data is yours.** Full export, documented schema, no telemetry. The only outgoing request the app can make on its own is the opt-in daily update check (off by default, ADR-0023).
6. **Boring technology.** Fewer moving parts beats cleverness.

## 2. Glossary

- **Workspace**: a household/budget universe. All financial data belongs to exactly one workspace.
- **Member / role**: a user's membership in a workspace: `owner`, `editor`, `viewer`.
- **Category**: label for transactions. Has a `kind` (expense | income) and a `treatment` (regular | savings | transfer).
- **Planned / actual / difference**: budget per category per month vs. sum of transactions; see §3.5.
- **Scheduled item**: a recurring rule (insurance, rent, subscription). **Occurrence**: one due instance of it.
- **Income source**: a fixed or variable income (e.g., paid per day worked).
- **Tax rule**: optional, user-defined tax/levy (name, percent or fixed) applied to an income source.
- **Net-worth item**: asset or liability with manual or linked valuation.
- **Instrument / holding / lot**: a security or asset type / what you currently hold / a single buy.
- **Snapshot**: a stored point-in-time total (net worth) used for history charts.

## 3. Shared rules

### 3.1 Workspaces and roles
- Every workspace-owned table has `workspace_id` (non-null, indexed, FK). No exceptions.
- `viewer`: read-only. `editor`: create/update/delete data. `owner`: plus members, workspace settings, deletion.
- A user may belong to several workspaces; the UI has a workspace switcher. Single-user installs simply have one.

### 3.2 Money, quantities, currency
- Money columns are `(amount_minor BIGINT, currency CHAR(3))`. Domain type `Money`. Amounts stored positive; direction comes from the entity (income/expense, asset/liability).
- Workspace has a `base_currency` (default EUR). Reports and totals are in base currency. v1 ledger entries are entered in base currency; the schema carries `currency` everywhere so multi-currency can be added without migrations of meaning.
- Quantities and unit prices use `DecimalType`: TEXT on SQLite, `NUMERIC(38,18)` on PostgreSQL. Because SQL aggregates on TEXT are unreliable, **aggregate quantities/prices in Python (domain layer)**, not in SQL.
- Rates in integer basis points.
- **Display (owner, 2026-10-24: "native style everywhere"):** an amount is shown the way the
  home country of its currency writes it, whatever the interface language: PLN "1 234,50 zł"
  (also in English), USD "$1,234.50" and GBP "£1,234.50" (also in Polish). The currencies with
  one obvious home are an explicit map (`i18n.numbers.CURRENCY_HOME_LOCALES`: PLN→pl_PL,
  USD→en_US, GBP→en_GB, CHF→de_CH, CZK→cs_CZ, SEK→sv_SE, NOK→nb_NO, DKK→da_DK, HUF→hu_HU,
  JPY→ja_JP, UAH→uk_UA and a few more); EUR and every currency not in the map follow the
  interface locale. CAD, AUD, NZD and MXN are left out on purpose (owner, 2026-10-24): their
  home style is a bare "$", which could not be told apart from USD ("CA$1,234.50" in English). A letter code never touches the number (a no-break
  space is inserted: "CHF 1’234.50", "THB 1,234.50"). **Input** fields and their parsing
  (`format_amount_input`, `parse_amount`) stay in the interface locale, and so do CSV files
  (plain decimals, their own options).

### 3.3 Categories and treatment
- `kind=expense, treatment=regular`: spending. `treatment=savings`: money moved to savings/investments (counted as "saved", not "spent"). `treatment=transfer`: between own accounts (excluded from both).
- `kind=income, treatment=regular`: earnings. `treatment=savings`: withdrawal from savings (excluded from "earned").
- Derived KPIs: `earned`, `spent`, `saved`, `savings_rate = saved / earned` (guard divide-by-zero; owner, 2026-10-24: it was `(earned - spent) / earned`, which counted money merely left over as saved).
- Categories are flat in v1; a `parent_id` column will be added when a category hierarchy is implemented (not in F2.1). Archiving hides a category from entry but keeps history.

### 3.4 Months
- A "month" is a calendar month in the workspace timezone. Month pages are created lazily; nothing is "copied" like spreadsheet tabs.
- Budget (planned) lines are per (month, category). Opening a month with no budget lines offers/does carry-forward from the previous month.
- A month can be **closed** to prevent accidental edits: its entries and planned values are then read-only for everyone, owners included. Editors and owners can close the current or a past month; only owners can reopen (F2.5).

### 3.5 Variance convention
Positive variance is always *favorable*:
- Expenses: `difference = planned - actual` (positive = under budget).
- Income: `difference = actual - planned` (positive = more than planned).

### 3.6 `PercentOrFixed` value object
Used by tax rules, loan cost components and similar. `mode: percent | fixed`; `percent` stores basis points, `fixed` stores Money. One domain class, one set of tests, one form widget.

### 3.7 Linked valuations
A net-worth item is either `manual` (user enters value; every change is appended to a valuation history) or `linked` (value computed from another module: asset class in portfolio, a single holding, a loan's remaining principal). Links are by `(link_type, link_id)`; resolution lives in the owning module's service.

### 3.8 History and snapshots
Anything the user will want a trend of is stored historically: manual valuations (correctable, never deleted), price points, FX rates, loan balance checkpoints. Net-worth history is **derived on read** from those rows, linked resolvers and estimates; monthly net-worth snapshots are legacy archive data and are no longer written or displayed.

### 3.9 Audit and deletion
- Soft delete (`deleted_at`) for user-entered financial rows; UI offers undo for ~10 s and a trash view later.
- Exception: deleting a whole workspace (owners, typed-name confirmation) removes it and all its rows, its own audit events included, for good; one instance-level `workspace.delete` event remains ([ADR-0020](../adr/0020-hard-workspace-deletion.md)).
- `AuditEvent(workspace_id?, actor_user_id, action, entity_type, entity_id, data JSON, ts)` written by services for create/update/delete of financial data and for auth/admin events.

### 3.10 IDs and time
UUID primary keys (`Uuid` type). Dates are `DATE`; timestamps UTC. "Today" always comes from the injected `Clock` in the workspace timezone.

## 4. Domain model by milestone (key entities, not final DDL)

| Milestone | Entities |
|---|---|
| M1 | User, ExternalIdentity, UserSession, Workspace, Membership, Invitation, AuditEvent |
| M2 | Category, Transaction, BudgetLine, MonthState |
| M3 | ScheduledItem, ScheduledOccurrence, IncomeSource, WorkLog, (WorkDay), TaxRule, TaxRuleVersion, IncomeSourceTaxRule, NotificationChannel, NotificationLog |
| M4 | ImportBatch, ImportCategoryMapping (+ `import_batch_id`, `import_key` on Transaction and Category; `import_batch_id` on BudgetLine) |
| M5 | NetWorthCategory, NetWorthItem, ItemValuation, NetWorthSnapshot |
| M6 | AssetClass, Instrument, InstrumentAllocation, InvestmentTransaction, PricePoint, FxRate, PriceSourceConfig, BondTerms |
| M7 | Loan, LoanRateChange, ReferenceRate, ReferenceRateValue, LoanCostComponent, LoanOverpayment, LoanPayment, LoanBalanceCheckpoint, LoanScenario, InstallmentPlan |
| M8 | FireScenario (one plan per workspace in v2), FireEvent, FireLoanSetting; FireContribution is migrated into saving-override events and removed |
| M9 | DashboardPreference, BackupRun (ApiToken is deferred with F9.5) |
| M10 | none (reports read existing rows) |

Key fields for the shared entities:
- **Transaction**: id, workspace_id, direction (income|expense), date, amount (Money), category_id, description, source (manual|recurring|recurring_auto|import), scheduled_occurrence_id?, import_batch_id?, import_key?, account_id? (reserved), created_by, timestamps, deleted_at.
- **BudgetLine**: workspace_id, month (first day), category_id, planned (Money); unique (workspace, month, category).
- **Category**: workspace_id, name, kind, treatment, color, sort_order, archived_at.

## 5. Roadmap and dependencies

| Milestone | Theme | Depends on | Release tag |
|---|---|---|---|
| M0 | Foundations (repo, CI, Docker, DB, UI shell, i18n) | — | v0.0.x |
| M1 | Identity: local auth, workspaces, OIDC SSO | M0 | v0.1 |
| M2 | Ledger core: categories, transactions, month view, planned vs actual | M1 | v0.2 |
| M3 | Recurring items, variable income, taxes, reminders | M2 | v0.3 |
| M4 | Ledger export and import: a documented archive for full workspace backup and restore, and CSV import of your own history (dogfooding point: you can leave the spreadsheet for monthly tracking) | M2 | v0.4 |
| M5 | Net worth: assets, debts, derived history | M1 | v0.5 |
| M6 | Investments | M5 | v0.6 |
| M7 | Loans and mortgage | M5, M3 | v0.7 |
| M8 | FIRE planner; v2 rework in [M8-fire-planner-v2.md](M8-fire-planner-v2.md) | M2, M6, M7 | v0.8 |
| M9 | Dashboard, reports, export/backup, hardening (API deferred) | all | v1.0 |
| M10 | Reports: income vs expenses, savings rate, expenses by category over the years; later net worth and portfolio value | Phase A: M2 (after F2.7); Phase B: M5, M6 | Phase A: v1.0; Phase B: after 1.0 (2026-11-19) |

F9.11 (demo data builder and demo mode) is pulled forward and lands before M7; every later milestone extends its builder.

The number does not set the order: M10 Phase A (ledger reports) can ship as soon as M2 and F2.7 are done, before M5/M6. F2.7 (navigation restructure: Home, Month, Transactions, History) lands before F3.5.

M3 and M5–M8 each end with an "archive extension" feature that adds the module's data to the workspace archive of M4 (export, restore, and standalone CSV import where it makes sense), following [ADR-0016](../adr/0016-workspace-archive-format.md).

The FIRE planner v2 rework replaces the user-facing M8 v1 behaviour with one plan per
workspace, a current-year anchor, manual inputs with explicit suggestions, view/edit modes,
live loans and nominal-only results. It is specified in
[M8-fire-planner-v2.md](M8-fire-planner-v2.md) as F8.8–F8.21. Each feature is a separate PR;
the spec must be approved first. Archive format 2.7 includes the M3 extension from 2.3, the optional
encrypted secrets member from 2.4, the click-default column from 2.5, links between actual
and planned loan overpayments from 2.6, and the Actual/365 annuity payment mode. Archives from
versions 2.0–2.6 stay readable.

## 6. Non-goals (v1)
Bank sync/aggregation; receipt OCR; tax filing; advice of any kind; native mobile apps (a responsive PWA is enough); built-in country tax tables (tax rules are user-defined; labelled example templates may come later).

## 7. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Scope creep | Milestone gates; "optional complexity" principle; follow-ups go to the backlog, not the PR |
| Finance math errors | Pure domain functions, golden tests against oracles, property tests |
| Tenant data leaks | Scoped repositories + automated isolation test over all models |
| Fragile price feeds / ToS | Provider interface, manual fallback, ADR per provider before implementation |
| OIDC account takeover | Link by verified email only if explicitly enabled; PKCE; tests with fake IdP |
| SQLite limits | WAL + single-writer is fine at household scale; stay portable to PostgreSQL |
| Renaming later | All naming in `branding.py` |
| Users mistake tax modelling for advice | Disclaimer in UI and docs; rates are user-entered |

## 8. Workflow with coding agents

Specs live in the repo. Each **feature** (e.g. `F2.2`) is one GitHub issue and one PR. Every feature has an *Agent prompt*. Use this loop:

**Step 1 — Plan.** Paste the feature's Agent prompt. It begins by asking for a plan only:
> Do not write code yet. Reply with (1) your understanding in ≤5 lines, (2) files to create/change, (3) schema/migration changes, (4) test list, (5) assumptions and questions. Wait for my "go".

**Step 2 — Implement.** Answer questions, correct the plan, then say "go". The agent implements, runs `make check`, and finishes with a table mapping each acceptance criterion to the test that proves it.

**Step 3 — Review.** In a fresh agent session (or the same one) paste:
> Review the diff against feature <ID> acceptance criteria and AGENTS.md. List violations, missing tests, tenant-isolation risks, float usage, hardcoded strings, N+1 queries, missing migrations. Fix what you find, then re-run `make check`.

**Step 4 — Merge.** You read the diff yourself (at least the domain/service code and tests), squash-merge, let release-please do the rest.

Rules of thumb: one feature per PR; if an agent session grows past ~1 hour or touches more than ~15 files, split the feature.

## 9. Spec change protocol
If implementation reveals a spec problem, change the spec in the same PR and mention it in the PR description. Milestone specs for later milestones are deliberately detailed but not frozen: re-read and adjust them before starting each milestone.
