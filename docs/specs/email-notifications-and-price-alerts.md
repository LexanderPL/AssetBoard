# Email notifications and instrument price alerts

Status: approved for implementation. This is the second PR in the Notifications change. The
[account menu PR](https://github.com/LexanderPL/AssetBoard/pull/577) introduces the direct
Notifications destination. This feature uses that page for settings and rules.

## Goal

An admin sets up one SMTP sender for the instance. Members manage their own reminders and price
alerts for each workspace, delivered by email to their verified account address. Every
workspace member can use the feature, including viewers. The instrument page provides a
shortcut into the same alert editor.

## Implementation baseline

- `src/assetboard/services/mail.py` already has the SMTP transport, rendering, and a test-mail
  template. Its account mail outbox is in memory. Reuse the transport and rendering, and store
  notification delivery jobs durably.
- `src/assetboard/services/notifications.py` owns the existing reminder schedule, time zone logic,
  and deduplication. Retain the due-soon, overdue and missing-work-log behavior and move its
  delivery onto email.
- `src/assetboard/services/price_refresh.py` separates latest quotes from historical backfill and
  currently builds automatic price targets from held instruments. Add the subset of unheld,
  provider-priced instruments with active, deliverable rules to **latest quotes** only.
- Legacy workspace archives can carry Apprise channel credentials in the optional encrypted
  secrets member. Readers must still accept those archives and restore unrelated provider data.

## Email settings

### Instance settings

Expose **Email notifications** with configuration status, a setup guide, an enable switch
(default off) and **Send test email**. The operator configures SMTP through the existing
`ASSETBOARD_SMTP_*` environment or secret-file settings. The test only addresses the current
administrator's syntactically valid account email. It is rate limited and reports success
when SMTP accepts it. The admin switch controls notification delivery only. The operator's
existing `ASSETBOARD_NOTIFICATIONS_ENABLED=false` remains a hard stop, including notification
test mail. Account recovery and registration continue to use their existing SMTP controls.

### Notifications

Open **Notifications** directly from the account menu. Show the active workspace, the member's
masked account address and the status of email setup. Use three sections in this order.

1. **Email.** A workspace opt-in switch and a confirmation flow tied to the current account
   address. Email ownership is confirmed once across workspaces. Opt-in is separate per
   workspace and starts off. Store proof for the specific user and address. The confirmation
   is single-use, expiring and rate limited. A GET opens a confirmation page, and a signed-in,
   CSRF-protected POST consumes the token. An address change invalidates prior verification.
2. **Reminders.** Per-member, per-workspace options for due-soon, overdue and missing work logs.
   Keep the existing lead time, workspace-time-zone digest behavior, and daily digest versus
   per-item delivery choices. Amounts are optional and off by default. Price alert emails are
   independent of the reminder digest.
3. **Price alerts.** Show the instrument, threshold, mode, state, last event and delivery result.
   Members can create, edit, pause, resume, retry a failed delivery, and delete their own rules.

If SMTP, verification or consent is unavailable, explain the missing step. Members can save
rules while delivery is paused. Turning email off cancels queued deliveries for that member
and workspace. After eligibility returns, the current quote establishes a fresh baseline.
A previous crossing does not produce a new email on opt-in, re-verification or restored service.

## Replacing Apprise

Remove user-managed channels, Apprise-specific configuration and transport. Remove the runtime
dependency and update the lockfile, generated dependency/license inventory, settings examples,
and documentation. Notify affected members on the Notifications page after upgrade. If the
member had exactly one enabled channel, prefill its non-secret reminder settings for review.
If they had multiple enabled channels, use the standard defaults and explain the change.
Never copy the old destination, URL, credentials or enabled state. Delivery requires fresh
opt-in and address confirmation.

New workspace archives omit notification preferences, rules and delivery history. They can
still carry provider credentials as before. Older archives restore the rest of the archive
and skip legacy notification channels, with a count in the import report when present. Remove
the old channel credentials from the live database as part of the migration. Downgrading can
restore schema but cannot recover deleted credentials. Document the pre-upgrade backup path.
Maintain membership, workspace and account cleanup for the new records. Full instance backups
retain the new preferences and rules. Restores must avoid replaying a previously sent alert when
delivery outcome is uncertain; mark restored pending jobs for user review or cancellation.

## Instrument price alerts

**Entry point.** On Investments → Instruments → instrument detail, place **Set price alert**
beside the latest price. It opens the Notifications alert form with the instrument selected.
Display its quote currency and latest provider quote date if available. Use localized decimal
input and store the threshold at the same precision as provider prices. Prices represent
one unit of the instrument in its quote currency.

**Eligible instruments and quotes.** Active provider-priced instruments supported by the
existing latest-price pipeline, held or unheld. Exclude manual prices, transaction-derived
prices, unsupported instrument types and historical backfills. Use the existing refresh
schedule, provider quotas and freshness policy. A qualifying latest quote must come from
the configured provider, on or before the workspace's current date, and be newer by quote
date than the last quote processed by the rule. The current model stores daily observations,
so same-date corrections and provider retries do not restart alert state. A provider or
quote-currency change pauses matching rules for review. Archiving an instrument suspends them.

| Rule | Crossing | Rearm for Every crossing |
| --- | --- | --- |
| Rises to or above X | Previous quote below X and new quote at or above X | Quote strictly below X |
| Falls to or below X | Previous quote above X and new quote at or below X | Quote strictly above X |

**Once** is the default. The first eligible quote establishes the baseline if one is
unavailable at creation. If the current quote is already on the trigger side, show that the
rule is waiting for the next crossing. A suspension or change to the threshold, direction or
mode resets the baseline. For a repeat alert falling to or below 150 USD, the sequence
155 → 150 → 147 → 152 → 148 creates two events, at 150 and 148.

Each email describes the instrument, direction, threshold, observed quote and currency,
provider, quote date, and a link back to the instrument. The quote date communicates the data's
resolution. No new polling loop or real-time market data connection is required.

## Delivery and storage

- Persist the member's workspace preferences, account-address verification, rule state and
  notification jobs. Keep writes tenant-scoped and use DB constraints and transactional claims
  to prevent duplicate events for one rule and quote date. Use the injected clock.
- Evaluate alerts only from successful **latest** price writes. Write the new baseline and a
  crossing's delivery record in the same transaction. Use an existing background scheduler
  hook to claim committed jobs, recheck consent, membership, instrument and destination, and
  send outside the write transaction.
- Preserve the existing dedupe keys for reminder slots. Use a unique logical event for each
  price crossing and a stable message identifier on retries. A one-time rule can have only one
  unresolved event, and it completes when SMTP accepts the message.
- Retry transient failures with bounded backoff. Show a permanent or exhausted failure and make
  an explicit retry of the same event available. If the process dies after SMTP may have accepted
  a message but before the outcome was saved, mark delivery uncertain. Automatic retry could
  duplicate the message, so surface the result and let the member decide whether to retry.
- Apply role and membership checks on every write and immediately before sending. Demo sessions
  cannot send or enable mail. Use English and Polish UI and templates. Keep addresses, financial
  values, SMTP replies and credentials out of operational logs.

## Acceptance and verification

| Acceptance | Verification |
| --- | --- |
| An admin sees SMTP readiness and tests their own address; members find settings in one place | Admin and member web tests with a fake SMTP transport, including the operator override and demo restriction |
| Each workspace opts in independently and shares verification for the same account address | Service and web tests for confirmation, expiry, replay, address changes, two workspaces and role isolation |
| Reminder options and dedupe survive migration without sending to legacy destinations | Migration and reminder tests for zero, one and several old channels, with fresh opt-in before send |
| Old encrypted exports skip channels and still restore provider configuration and financial rows | Archive round-trip and backward-compatibility tests |
| Instrument and central alert editor agree; unheld instruments get latest quotes | Web and browser tests plus fake-provider coverage for target selection and unchanged backfill scope |
| Threshold equality, baseline, rearm, once and repeated alerts behave deterministically | Table-driven domain tests for both directions, stale/out-of-order quotes, equal dates, gaps and rule edits |
| Delivery survives a restart and does not create duplicate events | Fake-mailer integration tests for retries, concurrent claims, uncertain outcomes, consent changes and cancellation |

## Agent prompt

Before coding, outline the files and migration, the legacy notification and archive handling,
the quote ingestion hook, and the tests against the acceptance table. Wait for the owner's
approval of the spec and implementation plan. Implement the feature in this PR, run
`make check`, and report acceptance coverage. Review the diff against AGENTS.md before merge.
