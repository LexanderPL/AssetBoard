# Demo workspace

AssetBoard ships a deterministic demo dataset for screenshots, manual testing and the writable
public "Try the demo" mode. This page documents the builder, its command and the demo mode an
operator turns on for visitors.

> [!WARNING]
> Demo mode is for public, sample-only instances. Anyone who can reach the instance can sign in
> to the demo workspace without a password, and everything a visitor enters there is visible to
> other visitors until the next reset. Never enable it on an instance that holds real data.

## Keeping public demo separate from personal data

Demo mode is a shared, writable, passwordless sample workspace, not a private preview of a
personal instance. The safe separation is at the instance and volume level:

- **Never enable `ASSETBOARD_DEMO_ENABLED` on a personal instance or a data directory/volume
  that holds real data.** Use a separate instance, data directory or Docker/Podman volume,
  hostname and backups. Do not share `DATA_DIR`, `assetboard.db`, `secret_key`, notification
  channels, price-provider settings or backup copies between a personal instance and a demo
  instance: a shared data directory means the demo runs against the same database, instance
  secret and administrator accounts.
- **Keep the public demo behind the internet-facing controls.** A public demo instance still
  needs HTTPS with a matching `https://` `ASSETBOARD_BASE_URL`, a reverse proxy, only the
  proxy's address in `ASSETBOARD_TRUSTED_PROXIES`, and administrator TOTP or provider MFA with
  tested recovery. See [Deployment profiles](deployment.md#deployment-profiles) and the
  [account protection decisions](security-checklist.md#account-protection-decisions-for-public-self-hosting).
  Email/SMTP is not needed for the demo: demo accounts cannot receive or send mail.
- **Do not reuse the demo volume for personal data.** Turning demo mode off removes the login
  button and route, revokes demo sessions and deactivates the demo user, but leaves the workspace
  and user in place. Use **Delete demo data** on **Instance settings** (or discard the volume)
  before reusing storage; the administrator's explicit delete removes the demo workspace, its
  rows and the demo user. The seeded sample data is synthetic, but the instance database,
  `secret_key` and backups are still instance secrets.
- **The demo user is confined, not an administrator.** `demo@assetboard.invalid` has no
  password, is not an instance administrator, is hidden from the user list and workspace
  switchers, and is subject to the demo restrictions at the service layer. That confinement
  does not make it safe to expose a personal instance: keep real and public data apart by
  deployment, not by trust in the demo account.

## Configuration

Demo mode is off by default and only the operator can turn it on (there is no in-app switch).
It is configured through the environment; see the
[environment reference](deployment.md#environment-variables) for the full table.

| Variable | Default | Meaning |
| --- | --- | --- |
| `ASSETBOARD_DEMO_ENABLED` | `false` | Create the demo user/workspace at startup and show the login button. |
| `ASSETBOARD_DEMO_RESET_TIME` | `03:00` | Daily reset time, `HH:MM` (24-hour). |
| `ASSETBOARD_DEMO_TIMEZONE` | `UTC` | IANA time zone of the reset and of the demo workspace. |
| `ASSETBOARD_DEMO_IP_LIMIT` | `20` | Successful demo sign-ins per client address per hour. |

At startup with demo mode on, the log contains a warning that anyone who can reach the instance
can sign in to the demo workspace. The demo user is `demo@assetboard.invalid` (the reserved
`.invalid` domain), has no password, is never an instance administrator, and owns one workspace
flagged as the demo. It is hidden from the administrator's account list and from real users'
workspace switchers.

The first start creates the demo workspace and builds the dataset; later starts align its name,
default currency, language and time zone with the instance defaults and only rebuild when it is
empty, stale (older than 24 hours) or built by an older `DEMO_DATASET_VERSION`.

## What visitors see

- **Login button.** While demo mode is on and ready, `/login` shows a secondary **Try the demo**
  button below the password and SSO buttons with the hint "Shared sample workspace, resets daily
  at {time}". The button is a CSRF-protected `POST /login/demo`; it creates a normal session for
  the demo user (no password, no two-factor step) and lands on Home. Demo sign-ins are counted
  per client address in a dedicated throttle bucket; a refusal shows the usual throttle message.
- **Banner.** Every page of a demo session carries a non-dismissable server-rendered banner:
  "Demo workspace: shared with other visitors and reset every day at {time} ({timezone}). Don't
  enter real data."
- **Allowed.** Everything a normal workspace member can do with the sample data in the shared
  workspace, including archive export and the normal month, plan, net-worth, investment and
  report pages.
- **Restricted.** CSV imports, archive merge, restore and rollback are refused at the service
  layer with a `DemoRestricted` error (a translated 403 page) and the import form is hidden, so
  visitors cannot upload files or roll back the seeded import (SEC-05). The demo user cannot
  change its password, email, display name, language, TOTP, linked SSO accounts or profile
  fields; the account cannot be deleted. Demo users cannot create, rename, delete or leave
  workspaces, invite anyone or change members and roles.
  Notification channels and test sends, price-provider configuration and refresh, and any email
  to the demo user are refused at the service layer with a `DemoRestricted` error (a translated
  403 page); the UI hides those controls. The account, workspace settings, members,
  notifications and provider pages stay visible read-only with a short note. The scheduler skips
  every workspace job for the demo workspace except its reset. These guards are implemented by
  the F9.11b restriction work and use the same `Context` flags as the login and banner.

## Shipped mode vs. the read-only demo backlog

This shipped mode is writable by design: the demo user gets a normal owner session for the
sample workspace and may edit the sample data and export the archive, but CSV imports, archive
merge, restore and rollback are refused at the service layer. It is turned on by the operator
with `ASSETBOARD_DEMO_ENABLED`; there is no instance-admin switch.

The [post-1.0 backlog](specs/backlog-post-1.0.md#public-read-only-demo-future-hardening) keeps a
different "Public read-only demo" proposal: read-only, an instance-admin toggle and a separate
demo principal. It does not describe the mode on this page. If the owner chooses to build it, it
would replace or tighten this mode rather than run beside it.

## Reset

The dataset is rebuilt daily at `ASSETBOARD_DEMO_RESET_TIME` in `ASSETBOARD_DEMO_TIMEZONE`, and
at startup when the last successful reset is older than 24 hours or the builder's
`DEMO_DATASET_VERSION` changed. One transaction takes the instance lock and the workspace lock,
deletes every workspace-owned row except the workspace and its membership (children first, from
the tenant-coverage registry), and runs the F9.11a builder with `T` = today in the demo time
zone. The workspace id, its membership and demo sessions stay valid, so a visitor keeps their
session across a reset.

On success the instance settings record `demo_last_reset_at` and the dataset version, clear the
last error, and append the instance-level audit event `demo.reset` with the reason (`startup`,
`scheduled` or `manual`), status and version. On failure the transaction rolls back, the old
data and stored import files stay, only the exception class is logged and stored in
`demo_last_reset_error`, and `demo.reset` records `failed`. A failed reset never blocks startup
or stops the scheduler.

Stored upload files of the old import batches are removed only after the reset commits; the new
build's own upload file is kept for the next reset, and a failed reset deletes nothing.

## Turning demo mode off and deleting the data

Turning `ASSETBOARD_DEMO_ENABLED` off removes the login button and route (the route answers 404),
revokes every demo session at startup and deactivates the demo user. The workspace and user stay
so an administrator can inspect them; no data is deleted automatically.

Instance administrators get a **Demo mode** panel on **Instance settings**:

- while demo mode is on: status, last reset and its result, dataset version, next reset, and a
  CSRF-protected **Reset now** button that runs the same service with reason `manual`;
- while demo mode is off but a demo workspace exists: the panel stays visible and offers
  **Delete demo data** (CSRF-protected, instance administrators only). It revokes demo sessions,
  removes the demo workspace and every row that belongs to it, deletes the demo user and writes
  the instance-level audit event `demo.deleted`.

## Builder

The same builder is available to operators for screenshots and manual testing:

```console
assetboard demo-seed --workspace <workspace-id> [--date YYYY-MM-DD]
```

### What the builder creates

`assetboard demo-seed` fills an **empty** workspace with data relative to a reference date `T`
(the reset date), in the workspace's locale and base currency:

- the suggested ledger, net-worth and investment categories;
- four months of ledger activity (`M-3`…`M0`), planned values for every month and `M-3` closed;
- recurring items of every kind (once, weekly, monthly, yearly) with posted, pending, skipped
  and overdue occurrences;
- an hourly income source with a filled work calendar for `M-3`…`M0` and an attached tax rule
  (the Taxes switch is on, so the rule and its payments are reachable);
- three active loans: a fixed mortgage from its original terms (with a later fixed-rate change),
  a variable car loan from its current balance, and a fixed tranched renovation loan with its
  starting rate effective once at origination. All three have valid schedules; the car loan is
  explicitly excluded from FIRE, while the mortgage and renovation loan are included;
- net worth items (current account, savings, emergency fund, car, apartment, a mortgage and a
  car loan linked to their Loans entries, and a manual credit card); the manual items have
  monthly valuations (one deliberate gap) and the linked loans derive from their schedules, so
  the derived history chart has a year of points; no stored snapshots are created;
- a portfolio: a global ETF, an 80/20 fund, a USD stock (sells, quarterly dividends, linked
  income, a 2-for-1 split and a base-settled buy), gold, crypto, a bond-model instrument with
  terms and a currency cash holding, plus 24 months of weekly manual prices and FX rates;
- one live FIRE plan with every adjustment kind (a cash flow, an expense change, an income
  change and a saving override), one archived past adjustment and the car loan left out of the
  projection;
- one completed CSV import through the real import path, so its history and rollback show.

Nothing is dated after `T` except planned values, scheduled occurrences, the bond maturity and
the FIRE plan's future projection years (adjustments are plan years, not ledger dates).
Notification channels, price-provider keys, provider errors, invitations and other members are
intentionally not created (see `DEMO_EXCLUDED_MODELS` in `domain/demo.py`).

The dataset is deterministic: the same `T`, locale and base currency produce the same rows and
archive (compared byte-for-byte after normalising random ids), because the pure plan in
`domain/demo.py` seeds its `random.Random` from `T`, sorts every collection and the writer gives
each row a stable timestamp within its day. Amounts are defined once in EUR-scale and converted
with the fixed factor table in that module. `DEMO_DATASET_VERSION` is bumped whenever the
contents change; F9.11b's reset job compares it.

### Command

- `--workspace` is the id of an existing workspace. The command refuses a workspace that is not
  empty; an untouched suggested category/net-worth/investment set still counts as empty, exactly
  like archive restore.
- `--date` is `T`; it defaults to today in the workspace's time zone.
- The command prints counts only, never amounts. It does not enable a price provider or send any
  notification.
- The workspace owner's `birth_year` is filled when empty (and the default life expectancy
  becomes 88), so age-based risk modes have a profile. A real profile is never overwritten.

The builder writes everything in one `BEGIN IMMEDIATE` transaction through the normal services,
so validation, workspace locks, month guards and audit apply. Historical rows use a `Context`
whose fixed clock is at the row's date, and `M-3` is closed last because a closed month refuses
ledger writes (including linked dividend income). The generated import upload stays in the data
directory, like the reset's fresh build; the next reset removes it as an old batch after its own
commit.

## Related

- [Screenshots](screenshots.md) — the gallery and the Playwright capture script use this dataset.
- [Workspace archive format](archive-format.md) — the round-trip check uses the builder's data.
- [Import and export](import-export.md) — the generated import exercises this path.
