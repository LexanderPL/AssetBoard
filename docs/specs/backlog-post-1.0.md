# Post-1.0 backlog

Work deliberately left out of 1.0. Each item keeps enough context to be planned later with the
standard workflow (docs/specs/00-overview.md §8); none is scheduled yet.

The [membership lifecycle](M1-identity-and-workspaces.md) and [REST API](../api.md)
were picked up after 1.0. The remaining items below have no planned release.

---

## Account protection follow-ups for issue 496

The [account protection decisions](../security-checklist.md#account-protection-decisions-for-public-self-hosting)
record the 15 ASVS gaps by deployment profile (local-only vs internet-facing) and priority.
These follow-ups are not scheduled and are not part of 1.0. Every implementation must keep
existing administrators and credentials usable (no forced reset, expiry or MFA enrollment
without a grace period and break-glass recovery), keep SMTP, OIDC, proxy authentication,
breach-list lookups, ClamAV and other external services optional, and update
`docs/security-checklist.md` and the ADR-0012 amendments when a gap closes.

### Password floor 12 and cap 128

**Gaps:** 2.1.1, 2.1.2. **Internet-facing priority:** P2 (floor), P3 (cap).

- Raise the minimum for newly set or changed passwords from 8 to 12 characters and cap them at
  128 (permitting at least 64), updating `validate_password`, password forms and messages, the
  password policy tests and the ADR-0012 amendment.
- Existing accounts with 8–11 or over-128-character passwords keep signing in; do not reject
  them at sign-in or force a reset. Apply the new policy on the next set/change and tell the
  user on the change form why the new rule applies.
- Keep no composition rules, keep paste/password-manager support, and translate every new
  string (including `pl`).

### Common-password recheck at sign-in

**Gaps:** 2.1.7. **Internet-facing priority:** P2.

- Keep the bundled local common-password list as the default check when a password is set or
  changed; no network call is required.
- Re-check the local list at sign-in and, when a list update makes an existing password
  common, require a password change after the correct password is verified without ending
  unrelated sessions before the change or locking out an administrator (keep break-glass
  recovery).
- Any HIBP-style breached-password lookup must be opt-in, use k-anonymity (never send the
  password or its full hash), fail open on network errors if the operator enabled it, and stay
  out of the default deployment.

### Password strength hint and reveal control

**Gaps:** 2.1.8, 2.1.12. **Internet-facing priority:** P3.

- Add a non-blocking strength hint to password fields that reflects length, the local
  common-password list and identity matching; it never blocks submission beyond the policy.
- Add an accessible show/hide control that keeps the value masked by default, works with
  keyboard and screen readers, and allows paste and password managers unchanged.
- Any new UI strings go through gettext with a `pl` translation and remain CSP-compatible.

### Optional account-change notifications

**Gaps:** 2.2.3, 2.5.5. **Internet-facing priority:** P2.

- When SMTP is already configured, optionally email the account's verified address after
  password reset/change, MFA enrollment/disable/reset and identity-link/unlink events.
- Never require SMTP, never fail or roll back the account action when mail is absent or
  sending fails, never include secrets or token links in the notice, and skip demo accounts.
- Keep the audit event authoritative; tests use the fake mailer only and cover a missing
  address, SMTP failure and disabled mail.

### Temporary-password expiry

**Gaps:** 2.3.1. **Internet-facing priority:** P2.

- Give administrator-created temporary passwords a short expiry for an unused temporary
  credential, cleared when the password changes or the account is deactivated; a used password
  becomes the user's own and never expires on a timer.
- Never expire normal passwords, never silently deactivate an account, and keep recovery
  possible: an administrator can create a new temporary password (the separate
  [Administrator password reset from the Users page](#administrator-password-reset-from-the-users-page)
  item covers replacing an existing password) and the CLI `assetboard reset-password <email>`
  still works.
- Document the expiry and show a clear message at sign-in when a temporary password expired;
  existing temporary passwords get a compatible upgrade path (no surprise lockout where
  practical).

### Instance-wide administrator MFA requirement

**Gaps:** 4.3.1. **Internet-facing priority:** P1.

- Add an opt-in instance setting (off by default) that requires MFA for instance administrators'
  password sessions; provider-delegated OIDC/proxy sessions rely on provider MFA as documented.
- Do not lock out existing administrators: require an enrollment grace period or explicit
  transition before enforcement, require saved recovery codes for enrollment, keep
  `ASSETBOARD_ALLOW_LOCAL_ADMIN_LOGIN` break-glass, another administrator's reset and
  `assetboard reset-mfa <email>` usable, and refuse a change that would leave no recoverable
  administrator.
- Confirm and audit setting changes; update accounts/deployment/security docs and tests.

### Outbound notification host and egress policy

**Gaps:** 5.2.6, 12.6.1. **Internet-facing priority:** P2.

- Add an optional host allow-list and/or private-address block for user-configured notification
  URLs while preserving local ntfy/Gotify use when the operator permits it; keep the URL scheme
  allow-list and encrypt URLs as now.
- Apply the same SSRF review to the future
  [generic user-configured HTTP price provider](#generic-user-configured-http-price-provider)
  and keep built-in providers restricted to their fixed HTTPS hosts.
- Findings must not log URLs or service replies; tests use a fake HTTP layer and cover DNS
  rebinding/private ranges/redirects as far as the plan requires. No external service is
  required.

### Setup token from a secret file only

**Gaps:** 7.1.1. **Internet-facing priority:** P1.

- Stop writing the generated first-run setup token to the log. When no
  `ASSETBOARD_SETUP_TOKEN` or `_FILE` value is configured, generate the token and write it to a
  mode-0600 file under `DATA_DIR` (logging only the path) or require an operator-supplied
  secret; keep configured tokens never logged.
- Existing completed setups are unaffected, and upgrades do not require a new variable. Update
  first-run/troubleshooting docs and logging tests; `assetboard create-admin` remains the
  no-token break-glass path.

### Short-lived token exchange page

**Gaps:** 8.3.1. **Internet-facing priority:** P2.

- Replace bearer tokens in invitation and password-reset paths with a short-lived exchange
  step: the one-use link is consumed server-side and sets short-lived HttpOnly state before
  redirecting to a tokenless URL, so subsequent pages, links and `next` parameters carry no
  token.
- Preserve single-use, expiry, email identity lock, log redaction and `Referrer-Policy`
  protections; keep GET-safe handling for mail scanners that prefetch links and keep the forms
  POST-only. Document the residual browser-history exposure and provide a compatible
  transition for unexpired old links.

### Optional archive antivirus scan

**Gaps:** 12.4.2. **Internet-facing priority:** P3.

- Add an optional ClamAV scan hook before import/restore content is accepted, behind an
  interface with a fake for tests. It is disabled by default and never requires a running
  daemon or new runtime dependency for normal use.
- Define timeout, failure and file-size behaviour in the plan (fail closed when the operator
  enabled scanning), keep archive validation/size limits, and never log file contents or
  amounts. Demo imports stay refused.

### HSTS includeSubDomains opt-in

**Gaps:** 14.4.5. **Internet-facing priority:** P3.

- Add an explicit opt-in control (default off) that adds `includeSubDomains` to the HSTS
  header only when the operator owns the whole parent domain; keep the default off so a shared
  parent domain's sibling services are not broken. The complete proxy-header guidance is
  already in the deployment and troubleshooting docs.
- Test both header values and document the shared-domain risk and rollback (existing HSTS in
  browsers persists until max-age expires).

---

## Administrator password reset from the Users page

Today an administrator can reset someone's password only on the command line
(`assetboard reset-password <email>`). The Users page can create an account with a temporary
password but cannot reset an existing one.

**Acceptance**
- A "Reset password" action on the Users page, with its own confirm page, confirmed by the
  acting administrator like every other admin action (`run_confirmed`).
- Generates a temporary password exactly as account creation does (16 characters, through the
  hash gate, shown once in the response, never logged or audited), sets
  `users.must_change_password`, and ends every session of the account.
- Not offered for the acting administrator's own account (they use the password page), and not
  under `OIDC_ONLY` for accounts without a password.
- Audit action `admin.password_reset` with data keys `temporary_password` and
  `sessions_revoked`, added to `AUDIT_DATA_KEYS` and the audit view's labels.

---

## Generic CSV import with column mapping

Moved out of M4 (owner decision, 2026-10-18; was the stretch feature F4.6). M4 imports only the
documented archive format and its CSV files (docs/specs/M4-ledger-export-import.md), so files
from banks or other apps must be converted first. This feature reads arbitrary CSV files
directly, on top of M4's import framework (upload limits, dry-run, `ImportBatch`, rollback,
dedupe, category mapping).

**Acceptance**
- Upload any CSV; encoding, delimiter and decimal separator are detected, with manual
  overrides; preview of the first 20 rows.
- Column mapping: date (with a date-format choice), amount, description, optional category, and
  either a direction column or a bank convention: **signed amounts** (negative = expense,
  positive = income) or separate **debit/credit columns**; no direction column needed.
- Saved mapping profiles (user-named, for example per bank), reused on the next upload.
- Dedupe as in M4 (content key with an occurrence number); category suggestions from previous
  descriptions.
- Synthetic sample files only in tests (no real bank exports).

**Agent prompt**
```
Follow the standard workflow in docs/specs/00-overview.md §8 (plan first, wait for my go).
Implement "Generic CSV import with column mapping" from docs/specs/backlog-post-1.0.md on top of the M4 import
framework: detection with overrides, preview, column mapping incl. signed amounts and debit/credit columns, saved
mapping profiles, dedupe and category suggestions. Synthetic sample CSVs for tests only.
```

---

## Public read-only demo (future hardening)

**Decision after 1.0.** Keep the [shared writable demo](../demo-mode.md). Visitors can try
creating and editing example data before its daily reset. The read-only showcase proposal
is closed. The environment toggle and the existing reset workflow stay in use.

---

## Generic user-configured HTTP price provider

ADR-0024 (2026-11-04) found no clean free provider for EU equities/ETFs in 2026, so v1 ships
equities manual-first with EODHD as the optional automated source. Some users will still want
prices from a source the app cannot ship — one whose terms the project cannot verify, or that
needs credentials and infrastructure we do not bundle. The escape hatch: the user configures
their own HTTP endpoint and mapping, at their own risk. The app stays neutral — the UI never
names or suggests specific providers, because naming one whose terms forbid automated access
would invite the user to break them.

**Acceptance sketch**
- Per-workspace user-named sources, configured by editors/owners: a request template (URL with
  a symbol placeholder, method, headers), an optional secret stored encrypted like other
  provider keys, a response mapping (where in the response the price, date and currency live),
  and a user-set rate limit.
- A "test lookup" against a real symbol shows the parsed price before the source is saved, as
  with the built-in providers.
- Price points record and display the user-named source like any other source label.
- The form says plainly that the user is responsible for complying with the source's terms;
  the help text points at manual entry and the built-in providers as the supported paths.
- Requests go to a user-chosen host, so the SSRF considerations of notification URLs
  (ADR-0021) apply; the plan settles the details (scheme handling, error reporting) and reuses
  the [outbound host and egress policy](#outbound-notification-host-and-egress-policy).
- Tests use a fake HTTP layer; no network in CI.

**Agent prompt**
```
Follow the standard workflow in docs/specs/00-overview.md §8 (plan first, wait for my go).
Implement "Generic user-configured HTTP price provider" from docs/specs/backlog-post-1.0.md: user-named HTTP price sources with
request templates, encrypted secrets, response mapping, test lookup, user-set rate limits, source labels, and terms-responsibility
framing that never names specific providers. Tests with a fake HTTP layer only.
```

---

## Explicit Plan/Actual entry choice

Owner decision, 2026-11-04 (issue #164). Today the date alone decides whether an entry is a plan
or an actual: a date after today plans it, a date today or in the past records it, on the entry
row, the edit row and the Upcoming one-time form. That is right for the common case, but intent
can differ from the date: a bill paid today but dated tomorrow, a post-dated payment, or
something deliberately planned for today all need a workaround (choose a nearby date, or plan it
and confirm it at once). The future-date conversion added by issue #164 makes this visible
because it can turn a posted row into a plan (and back on Upcoming) in one edit.

**Acceptance sketch**
- The entry row and the transaction edit row offer an explicit **Plan** / **Record** choice
  (segmented control or checkbox), with the date rule as the default: future → Plan, today or
  past → Record. The choice is kept per direction (or remembered per workspace; decide in the
  plan) so repeated entries do not need it twice.
- **Plan** with today or a past date creates the same one-time `ScheduledItem` and pending
  occurrence as a future-dated plan today (overdue when the date is past), not a transaction.
- **Record** with a future date creates a transaction with that date and marks it in the ledger
  as future-dated (a chip or icon), so a future Actual is never mistaken for an ordinary posted
  entry. It must not create a pending occurrence, so Actual and Expected never count the same
  payment twice.
- The Upcoming one-time edit offers the same choice; converting a plan to an actual when the
  date is today or in the past (or when Record is chosen) uses the existing reverse conversion
  and its audit pair. Converting an actual to a plan uses the existing forward conversion, and
  the undo guard still refuses to restore its tombstone.
- Explicit **Record** on a transaction posted from a recurring item is allowed only if it keeps
  that occurrence's date (the occurrence owns the date); otherwise the existing refusal stays.
  The plan decides whether a future-dated actual must still be linked to an occurrence or is
  always manual.
- Keyboard flow and the no-JavaScript fallback keep working, all strings go through gettext
  (including a pl translation), and docs/transactions.md, docs/recurring.md and the M2/M3 specs
  are updated. Tests cover both choices on create, edit and Upcoming, the defaulting rule, the
  no-double-count invariant, and the route redirects/notices.

**Agent prompt**
```
Follow the standard workflow in docs/specs/00-overview.md §8 (plan first, wait for my go).
Implement "Explicit Plan/Actual entry choice" from docs/specs/backlog-post-1.0.md (owner decision, 2026-11-04):
add a Plan/Record choice to the entry row, the transaction edit row and the Upcoming one-time edit, defaulting from
the date rule, keeping the chosen value, and never counting a payment as both Actual and Expected. Reuse the existing
forward/reverse conversions and their audit pairs, keep the posted-recurring-row date ownership and the undo guard,
translate every string (pl included), update the user docs and M2/M3 specs, and test both choices on every path.
```
