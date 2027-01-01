# M1 — Identity and workspaces

**Goal:** secure multi-user foundation before any financial feature exists, so tenant scoping is never retrofitted.

**Exit criteria:** first-run setup creates an admin + workspace; users can log in locally or via OIDC; roles are enforced; an automated test proves no cross-workspace data access for every workspace-owned model. Optional TOTP MFA for password sign-ins is specified in F1.6 below; OIDC and proxy sign-ins delegate MFA to their identity provider.

Every agent prompt starts with: *"Follow the standard workflow in docs/specs/00-overview.md §8 (plan first, wait for my go)."*

**Data model (sketch)**
- `User(id, email unique ci, display_name, password_hash?, locale, theme, is_active, is_instance_admin, created_at, last_login_at)`
- `ExternalIdentity(user_id, provider, subject, email_at_link, created_at)`; unique `(provider, subject)`
- `UserSession(id_hash, user_id, created_at, last_seen_at, expires_at, user_agent, ip_prefix)`
- `Workspace(id, name, base_currency, locale, timezone, country_code, created_at)`
- `Membership(workspace_id, user_id, role)`; unique `(workspace_id, user_id)`
- `Invitation(id, workspace_id, token_hash, role, email?, expires_at, used_at?, created_by)`; `email` is required for every new invitation since pre-release A (NULL only on older rows)
- `AuditEvent(...)` as defined in the overview §3.9

---

## F1.1 Local accounts, sessions and first-run setup

**Story:** On first start I create the admin account and my workspace; afterwards I log in with email + password.

**Acceptance**
- With zero users, every route redirects to `/setup` (create admin: email, display name, password; workspace: name, country, base currency, timezone, locale; since W-1 the country comes first, a blank currency is derived from it and a blank time zone is UTC). `/setup` returns 404 once a user exists.
- Passwords: argon2id; minimum length 8 (10 until 0.2.0), no composition rules; check against a small bundled common-password list.
- Sessions are **server-side** (`UserSession`), cookie holds an opaque random id (stored hashed), `HttpOnly`, `SameSite=Lax`, `Secure` when `BASE_URL` is https; idle timeout 14 days, absolute 60 days (configurable); "log out other devices".
- Login/logout, change password (invalidates other sessions), CSRF on all forms.
- Login throttling per IP and per account (e.g., 5 failures → exponential backoff), generic error messages (no user enumeration), constant-time-ish comparison path for unknown users. Amended 2026-10-17 and 2026-11-20 (ADR-0012): unknown email and wrong password share one message; only an attempt refused by a blocked bucket says "Too many attempts. Try again in N minutes." (401 with `Retry-After`). The per-account (sign-in) bucket is keyed by the normalized email, counted identically for unknown emails, and decays with time only (fixed window equal to the per-IP window, 60 min by default): failures only, and nothing resets it (an attempt is taken back when no verify outcome exists, e.g. a busy hashing gate, or when the password proved correct — a successful sign-in releases its own attempt, never earlier failures). The state can therefore differ after a successful sign-in, which reveals only that a sign-in happened, not whether an account exists. Wrong current passwords on change-password and failed password confirmations (profile, admin, link) count in a separate per-user `confirm` bucket (5 free, same backoff, reset by a correct password) and never touch the sign-in bucket. Per-IP (IPv4 address / IPv6 /64, hashed) 20 free failures in a time window that decays only with time; backoff doubles from 60 s, capped at 15 min. Registration has its own per-IP limit (5 attempts per hour, success or not) and never resets a login counter. IPv4-mapped IPv6 client addresses are treated as IPv4. Stored IP prefixes on sessions and audit events are IPv4 /24 and IPv6 /48.
- Open registration disabled by default; `ALLOW_REGISTRATION` env flag creates a new user + new workspace (with the suggested categories since pre-release A, see M2 F2.1; before, an empty one). Replaced in pre-release B (see "Email, verified registration and password reset" below): the flag is retired and open registration is an instance setting that needs SMTP and email verification.
- Audit events: login success/failure, logout, password change.
- CLI: `assetboard create-admin`, `assetboard reset-password <email>` (sets a new password interactively or via `--password-stdin` and revokes all sessions; the one-time-link variant is deferred to F1.5). `create-admin` is a break-glass command: it also works when users exist, never modifies an existing user (duplicate email is an error), creates an owned workspace unless `--no-workspace`, and is audited with the CLI as actor. Both respect `AUTO_MIGRATE` (off + schema not at head = non-zero exit, nothing changed).
- Setup gate: while there are zero users, GET /setup returns 200 with a form that includes a "setup token" field. The token is ASSETBOARD_SETUP_TOKEN if set, otherwise generated per process start and logged once at WARNING. POST /setup compares it with secrets.compare_digest, throttled; it creates the admin, workspace and owner membership in ONE transaction. Two concurrent POSTs: exactly one creates the admin and the other gets a deterministic "setup already completed" response (test). /setup returns 404 once any user exists.
- The zero-user redirect to /setup exempts /healthz, /readyz, /static/* and /setup itself (test). Unauthenticated users otherwise go to /login; `next` accepts only relative paths (open-redirect test).
- Emails are stripped and lowercased on write, with a unique index on the normalized value. Setup-form lists come from existing dependencies: currencies via Babel/minor_unit_for, time zones via zoneinfo, countries via Babel; no new dependency for them.
- Sessions: rotate the session id on login; cookie is `__Host-`-prefixed when BASE_URL is https; `last_seen_at` is updated at most every 5 minutes (avoid a write per request on SQLite); expiry uses the injected Clock.
- Throttle counters are stored in the database, keyed by account and by request.client.host (the real client IP only when ASSETBOARD_TRUSTED_PROXIES is set correctly behind a proxy; document this). Unknown users go through a dummy argon2 verify (timing test).
- argon2-cffi is a new runtime dependency: justify it in the PR (purpose, license, maintenance). The common-password list records its source and license in a NOTICE file (verify the license; do not assume).
- CLI (assetboard create-admin, reset-password) is non-interactive-capable (password via --password-stdin or prompt) and needs no setup token.
- scripts/smoke_container.sh and the compose CI step are updated for the new first-run behaviour: assert / redirects to /setup, /setup is 200, then create an admin via `docker exec ... assetboard create-admin`, then /setup is 404 and / redirects to /login. /healthz and /readyz stay green throughout.
- Documentation: remove or reword every "no authentication until M1" statement (README, SECURITY.md, docs/deployment.md, compose comments); add the new settings (ALLOW_REGISTRATION, session timeouts, SETUP_TOKEN, throttle limits) to the docs/deployment.md table; add ADR-0012 (local auth, server-side sessions, argon2id, setup token) and its index entry. All new UI strings exist in en and pl.

**Agent prompt**
```
Follow the standard workflow in docs/specs/00-overview.md §8 (plan first, wait for my go).
Implement F1.1 from docs/specs/M1-identity-and-workspaces.md. In your plan, propose splitting it into two PRs:
(A) backend: User/Workspace/Membership/UserSession/AuditEvent models + migration, argon2id hashing, session service, throttle service, audit events, CLI create-admin/reset-password; no routes.
(B) web: setup-token-gated /setup wizard, login/logout/change-password, CSRF on all forms (must work with HTMX and the strict CSP, no inline scripts), the zero-user redirect middleware with the exemptions in the acceptance list, templates, en/pl translations, smoke-test and compose-CI updates, docs and ADR-0012.
Follow every bullet in the F1.1 acceptance list, including the extra bullets (setup token, concurrency, exemptions, cookie prefix, throttling, dummy verify, dependency justification, smoke test, docs).
Do not implement OIDC or invitations yet.
In the plan, list each acceptance criterion with the test that will prove it, and list every security assumption and open question. Do not write code until I say go.
```

---

## F1.2 Workspace context, roles and tenant isolation

**Story:** All data access is automatically scoped to my current workspace and my role.

**Acceptance**
- `Context(user, workspace, role, clock)` built per request from session + selected workspace (stored in session; workspace switcher in the top bar if the user has >1).
- `ScopedRepository[T]` base: every query adds `workspace_id = ctx.workspace.id`; inserts set it; there is no public method that bypasses scoping.
- `require_role("editor")`-style guard used in services; roles `owner > editor > viewer`.
- **Tenant isolation test:** a parametrized test discovers every mapped class with `workspace_id` and, using two workspaces, verifies that user B can never read, update or delete user A's rows through the repository API. Adding a new workspace-owned model without a repository fails this test (by design).
- Workspace settings page (owner): name, base currency, timezone, country, default locale, and
  a **Workspace members** panel with the member count, pending invitations and a **Manage
  members** link. Workspace members page (owner): list, change role, remove (cannot remove the
  last owner), invitations and the **Invite** dialog.
- Invitations: owner creates an invite link (role, expiry, email lock); invitee registers or logs in and accepts; token stored hashed, single use. (Changed in pre-release A: the email lock was optional except for owner invitations; it is now required for every role.)
- Workspace owners can choose a labeled accent swatch in
  Workspace settings. The selected workspace supplies the primary interface colors and browser
  tab icon to all members. Each member still controls their light or dark theme. Existing and
  new workspaces use Blue by default. The Blue swatch stays blue when another accent is active.
  Presets meet WCAG AA text contrast in both themes.
  Workspace ZIP restores and merges preserve the destination workspace's accent.

**Delivery and decisions (2026-10-12)**
- Split into two PRs. **Part A:** Context, selected workspace in the session, role guards,
  `ScopedRepository`, the tenant-isolation test and `docs/architecture.md`. **Part B:**
  workspace switcher, workspace settings, members page and invitations.
- The selected workspace is `user_sessions.current_workspace_id`, NULL when a session starts.
  When it is NULL or no longer a membership, the Context uses the oldest membership (by
  `created_at`, then `id`) without storing it. Only `select_workspace`, called by the switcher,
  writes it.
- A signed-in user with no membership gets a 403 "No workspace" page on workspace pages.
  Account pages and sign-out keep working.
- A row of another workspace is a 404 with no workspace hint, the same as a missing row.
- Audit events are append-only, so their repository has no update or delete. Instance-level
  events (`workspace_id` NULL) are read only by the instance administrator's audit view (F1.5).
- Foreign keys between workspace-owned tables must include `workspace_id`.
- The isolation test also includes a static scan for workspace-owned models used outside
  repositories. See ADR-0003 (amendment 2026-10-12).
- Part B is split again. **B1:** switcher, workspace settings, members page and the last-owner
  rule. **B2:** invitations.
- The switcher is a group of POST forms (one per other workspace, the current one marked
  `aria-current`) at the top of the account menu in the page header's top right, shown on every
  signed-in page with a workspace when the user has more than one membership; the header
  shows the current workspace's name above the title (UI batch 3). Account, error, "No workspace" and
  signed-out pages render without workspace parts.
- The account menu orders Workspaces, Personal, Current workspace, Instance administration
  (for instance admins), and Sign out. Personal links directly to Notifications for members
  outside the public demo. Account security links to personal API tokens for the current
  workspace. Workspace settings links to Manage members and the workspace audit log.
  Instance settings links to the instance audit log.
- Settings, members, role changes and removal are owners-only. Every write re-reads the
  actor's membership inside its `BEGIN IMMEDIATE` transaction (the request's Context can be
  stale) and checks the last-owner rule there. Owners cannot remove themselves (leaving a
  workspace uses its own confirmation). Self-demotion works only when another owner exists.
- The workspace "default locale" is labelled "Formatting default": it does not change the
  interface language, which follows the user and the browser.
- Changing the base currency is allowed for now; M2 must block or convert once amounts exist.
- Removing a member does not revoke their sessions: the Context checks membership on every
  request.
- **Self-service workspaces (owner, pre-release A, 2026-10-18).**
  - Any signed-in account can create a workspace (`/workspaces/new`) and becomes its owner,
    while the instance setting `allow_workspace_creation` is on (the default). Instance
    administrators always can. The setting covers only this self-service creation: open
    registration and OIDC/proxy auto-create keep following their own flags.
  - The setting is stored in the database (`instance_settings`, one row, migration 0013) and
    changed on `/admin/settings` (instance administrators), confirmed like every F1.5 admin
    action, and audited as the instance-level `instance.settings_updated`
    (`allow_workspace_creation`).
  - The form reuses first-run setup's workspace fields (name, country, base currency, time
    zone, language); a blank name becomes the display name. The workspace gets the suggested
    categories in the request's language (M2 F2.1), `workspace.created` is recorded in its own
    log only, and the session switches to it; the response redirects to `/`.
  - **Workspace country defaults (W-1, 2026-11-21).** First-run setup and Create workspace ask
    country before base currency. On a fresh form the time zone is seeded from the browser's
    IANA zone; selecting a country fills the base currency from Babel's first supported current
    tender currency. A time zone the user chose is never overwritten, and there is no
    country-to-time-zone table. The server keeps a no-JavaScript submission valid: a submitted
    currency always wins, a blank currency with a country is derived, and a blank time zone
    becomes UTC. Workspace settings keeps its own field order and does not auto-fill.
  - The "No workspace" page offers "Create workspace", and every workspace page offers "New
    workspace" in the account menu's workspace group, both only when allowed. The
    service re-reads the account and the setting inside its write transaction.
  - No limit on how many workspaces an account creates.
- **Workspace deletion (owner decision 2026-10-24, pulled forward from the post-1.0 backlog;
  ADR-0020).**
  - Owners only: "Delete workspace" at the bottom of the settings page leads to a confirmation
    page (`/workspace/delete`) where the owner types the workspace's exact name (surrounding
    spaces ignored, case sensitive) and submits a CSRF-protected POST. The page recommends
    exporting first and links to the transaction CSV export (F2.6), and says how many other
    members lose access.
  - The service checks the role on the Context and again inside its `BEGIN IMMEDIATE`
    transaction, takes the exclusive workspace lock and compares the name with the stored one.
    The form carries the id of the workspace it was shown for; a different current workspace
    (stale tab after a switch, repeated submit) is refused with 409 before any write, so a
    same-named workspace can never be deleted by mistake.
  - The workspace and every row with its `workspace_id` are deleted for good in that
    transaction (found from the metadata, children before parents), including its memberships,
    invitations and its own audit events. Sessions that had it selected fall back to the oldest
    remaining membership or the "No workspace" page.
  - One instance-level audit event `workspace.delete` (`workspace_id` NULL) records the id and
    name; no amounts.
  - The instance's last workspace can be deleted too; its owner then sees the "No workspace"
    page and can create a new workspace while creation is allowed.
- **Workspace membership lifecycle.** An owner can confirm a transfer to another active member.
  The recipient becomes an owner and the acting owner becomes an editor in one transaction.
  Members can confirm leaving from the workspace menu. Leaving removes only their membership
  and per-workspace preferences and channels. The last active owner must transfer ownership
  before leaving. Other sessions fall back to their oldest remaining membership when needed.
  The instance administrator's deactivation confirmation lists workspaces that would lose
  their last active owner. Deactivation remains available.
- B2 (invitations), see ADR-0013:
  - Tokens are 256-bit, stored as SHA-256, single use; expiry is 1, 7 (default) or 30 days;
    at most 50 pending invitations per workspace.
  - Invitation sign-up works even when open registration is off and never creates an own
    workspace.
  - Every invitation requires an email lock (owner decision 2026-10-18, pre-release A; before,
    only owner invitations did). Invitations created earlier without one stay valid for any
    account until they expire, are used or are revoked; the members page marks them "Anyone
    with the link". The locked address is never displayed or pre-filled on the invitee side
    (the owner sees it in the pending list). A wrong email is counted per invitation
    (`failed_email_attempts`) and the invitation is revoked after 5. The lock is not proof of
    ownership.
  - An existing member is told so; the role is unchanged and the invitation not consumed.
  - Invalid links (expired, revoked, used, unknown or malformed) all look the same.
  - The token is in the URL path. The request log redacts it, uvicorn's access log is off, and
    invite, sign-in and registration pages send `Referrer-Policy: same-origin`, and every page
    sends `Cache-Control: no-store`.

**Agent prompt**
```
Follow the standard workflow in docs/specs/00-overview.md §8 (plan first, wait for my go).
Implement F1.2 from docs/specs/M1-identity-and-workspaces.md: Context object, ScopedRepository base, role guards,
workspace switcher, workspace settings, members management, invitation links (hashed single-use tokens).
The key deliverable is the automated tenant-isolation test that introspects all mapped classes having workspace_id.
Also add a short docs/architecture.md section "How to add a new workspace-owned model" describing the required repository + test.
```

---

## F1.3 OIDC single sign-on

**Story:** I can sign in with my Authentik/Keycloak/Authelia/Google account.

**Acceptance**
- Generic OIDC via Authlib with discovery (`OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_SCOPES`, `OIDC_PROVIDER_NAME` for the button label); Authorization Code flow with **PKCE**; state + nonce validated.
- Account mapping: match existing `ExternalIdentity(provider, subject)`; otherwise, link to an existing user by email **only if** `OIDC_LINK_BY_EMAIL=true` **and** the IdP says `email_verified=true`; otherwise create a user if `OIDC_AUTO_CREATE=true`, else show "no account" page.
- Optional `OIDC_ALLOWED_DOMAINS`; optional group→role mapping via `OIDC_GROUPS_CLAIM` and `OIDC_ADMIN_GROUP`.
- `OIDC_ONLY=true` hides local login; a break-glass flag `ALLOW_LOCAL_ADMIN_LOGIN=true` keeps `/login/local` for instance admins.
- Optional RP-initiated logout.
- Tests use a fake in-process IdP (no network): happy path, wrong nonce/state, unverified email, domain restriction, account linking rules.
- Docs: `docs/auth/oidc.md` with setup notes for Authentik, Keycloak, Authelia (generic checklist; do not claim version-specific details you did not verify).

**Delivery and decisions (2026-10-12)**, see ADR-0014:
- Split into two PRs. **Part A:** settings, `ExternalIdentity` and `user_sessions.auth_method`,
  the OIDC client, the signed flow and pending-link payloads, account mapping, password
  confirmation, the fake provider and service tests. **Part B:** routes, templates,
  `OIDC_ONLY`/break-glass, RP logout, translations, the browser test and `docs/auth/oidc.md`.
- Linking by email needs the flag and the existing account's password, entered once (login
  throttle, dummy verify, generic error), and revokes that account's other sessions. Accounts without a
  password are never linked by email; the visitor is told the account exists.
- Apart from signing in with an already linked identity, OIDC needs a verified email, checked
  before any local account is looked at (an unverified claim cannot probe for accounts).
  Creating an account (auto-create or invitation) uses the registration throttle. An invitation creates the account even without
  `OIDC_AUTO_CREATE`. The domain allow-list needs a verified email and is checked at every
  sign-in.
- `email_verified` counts only as `true` or `"true"`; userinfo claims are used only when its
  `sub` equals the ID token's.
- `OIDC_ADMIN_GROUP` maps one group to instance administrator (grant and revoke); a missing or
  malformed claim changes nothing; the last active administrator is never demoted. Workspace
  roles are not mapped.
- Flow state is a signed cookie with `iat`/`exp` checked by the server (10 minutes), not a
  table. The provider is reached with the standard library (no new HTTP client).
- `BASE_URL` must be set and `https://` (as must the issuer and every discovered endpoint)
  unless `ENV=dev`. `OIDC_ONLY` refuses to start with `ALLOW_REGISTRATION` (until pre-release
  B; since then `OIDC_ONLY` keeps open registration and password reset off).
- `/auth/oidc/*` sends `Referrer-Policy: no-referrer` and `Cache-Control: no-store` and has no
  forms; the password confirmation page is under `/login/`.
- Part B: the callback answers every outcome with a 303 to a URL without a query; failures go
  to `/auth/oidc/failed/<reason>` (fixed messages; `busy` and `unavailable` answer 503 with
  `Retry-After`). A locked database at the callback therefore shows the busy page after the
  redirect. `next` is at most 512 ASCII characters. `/login/local` (break-glass) treats a
  non-administrator's correct password exactly like a wrong one. RP logout ends the local session,
  then shows a page that continues to the provider (meta refresh and a link).
- Part B review: failures before the provider accepted the code (token endpoint errors
  included) are logged, not audited (anyone can craft them); each flow state is accepted once (in-memory, per process, 10 minutes); the
  "account exists" page no longer mentions the profile until F1.5 adds linking there.

**Agent prompt**
```
Follow the standard workflow in docs/specs/00-overview.md §8 (plan first, wait for my go).
Implement F1.3 from docs/specs/M1-identity-and-workspaces.md: generic OIDC login with Authlib, PKCE, state/nonce,
account linking rules (verified email only, behind explicit flags), auto-create, domain allow-list, OIDC_ONLY mode with break-glass,
optional group->role mapping. Build a fake in-process IdP for tests; no network in tests.
Security is the priority: list every account-takeover scenario you considered in the PR description.
Write docs/auth/oidc.md.
```

---

## F1.4 Reverse-proxy header authentication (optional)

**Story:** If I already use forward-auth (Authelia/Authentik proxy), the app trusts the proxy's identity headers.

**Acceptance**
- Disabled by default. Enabled with `PROXY_AUTH_ENABLED=true`, `PROXY_AUTH_USER_HEADER`, `PROXY_AUTH_EMAIL_HEADER`, and **`TRUSTED_PROXIES` required** (CIDR list).
- Headers are honoured only if the TCP peer is inside `TRUSTED_PROXIES`; otherwise they are ignored and logged at WARNING.
- Same account-mapping rules as OIDC (`PROXY_AUTH_AUTO_CREATE`).
- Startup refuses to run with proxy auth enabled and empty `TRUSTED_PROXIES`.
- Tests: spoofed headers from untrusted peer are ignored; trusted peer works.

**Implementation notes (agreed in the F1.4 plan, [ADR-0015](../adr/0015-proxy-header-authentication.md))**
- Extra settings: `PROXY_AUTH_NAME_HEADER` (optional, names new accounts) and
  `PROXY_AUTH_LINK_BY_EMAIL` (default false). `PROXY_AUTH_AUTO_CREATE` defaults to false. No
  domain allow-list and no group mapping.
- The trusted peer is the TCP peer recorded by `PeerMiddleware` before forwarded headers apply.
  Startup also refuses `TRUSTED_PROXIES` entries wider than IPv4 /24 or IPv6 /64 or covering
  IPv4-mapped IPv6 addresses, and warns about every entry wider than one address.
- Delivered in two parts: A (settings and validation, peer capture, shared account mapping,
  migration 0006) and B (sign-in routes and session binding, logout, templates, user docs).

**Agent prompt**
```
Follow the standard workflow in docs/specs/00-overview.md §8 (plan first, wait for my go).
Implement F1.4 from docs/specs/M1-identity-and-workspaces.md: optional reverse-proxy header authentication,
disabled by default, honoured only from TRUSTED_PROXIES CIDRs, startup validation, tests for spoofed headers.
Add a prominent warning section to docs/auth/proxy-auth.md.
```

---

## F1.5 Profile, instance admin and audit log view

**Acceptance**
- Profile page: display name, locale, theme, password (if local), linked identities (unlink if another login method remains).
  Profile cards and Workspace settings cards share one consistent `max-w-4xl` single-column layout
  (owner, 2026-11-21); no half-width card leaves an empty column. All pages reached from the user
  menu use the same frame; focused create/confirm flows stay narrower.
  Locale: "Browser language" (stored as NULL, the default for every account) follows
  Accept-Language; a saved language wins over it. Sensitive actions (link, unlink, sign out
  everywhere) are confirmed with the password, or without one by a sign-in from the last
  10 minutes (ADR-0012 amendment).
- Instance admin page: users list, activate/deactivate, promote/demote instance admin, create
  user with temporary password, and delete a deactivated account.
- **Reset password** for another account uses the same administrator confirmation and the
  temporary password generator as account creation. The POST response shows the password
  once with `Cache-Control: no-store`. Reset sets `must_change_password`, ends every target
  session, and invalidates reset links in one transaction. Under `OIDC_ONLY` the target must
  already have a password. `admin.password_reset` records `temporary_password` and
  `sessions_revoked`.
  Every action is confirmed by the acting administrator (password, or a fresh external
  sign-in), with an authenticator or recovery code when the administrator has two-factor
  authentication enabled and the action is delete or reset 2FA. The temporary password is
  generated and shown once; the account must change it
  before anything else and starts without a workspace (it sees the "no workspace" page until
  it is invited, or creates its own workspace, pre-release A). Account creation is not
  offered under `OIDC_ONLY`.
  Deleting is a hard delete of an inactive account: its memberships, sessions, identities,
  tokens, 2FA rows, notification channels and dashboard preferences are removed, while audit
  rows are kept and target the deleted id. Active accounts, the acting account itself and the
  demo account are refused. An account that is the only owner of any workspace is refused
  until another member there is an owner; the confirmation lists every blocking workspace and
  links the one currently selected. The audit event is `admin.user_deleted` with
  `memberships_removed`.
  Instance settings page (pre-release A): who can create workspaces (see the F1.2 decisions).
- Audit log page (owner/instance admin): filterable list of `AuditEvent`s; auth and membership events appear.
- The top-right user menu is a `<details data-popover>`; it closes on a press outside, Escape,
  any menu link (including **Workspace settings**) and when the browser restores the page with
  Back/Forward (`pageshow`/`popstate`). The workspace switch stays a plain POST form.
  Two scopes: the owner sees the current workspace's events; an instance administrator sees
  instance-level events (`workspace_id IS NULL`) only, never another workspace's. Keyset
  pages; data rendered only through per-action key allowlists; IP prefixes and the affected
  account only in the instance scope. A deleted account reads "Deleted user" in the instance
  log; workspace member events keep "Former member".
- Deactivated users cannot log in and their sessions are revoked. A deactivated account can be
  permanently deleted by an instance administrator, subject to the owner policy above.

**Email, verified registration and password reset (owner, pre-release B, 2026-10-19)**, see
[ADR-0017](../adr/0017-email-and-account-recovery.md):
- SMTP from `ASSETBOARD_SMTP_*` (host, port, security `starttls`/`tls`/`none`, user, password,
  from, timeout); the password is never logged. Mail goes through an in-process outbox after the
  response; failures are logged by class only. `assetboard mail-test <to>` checks the settings.
- `ALLOW_REGISTRATION` is retired (`true` refuses to start, `false` warns). Open registration is
  the instance setting `allow_registration` (off by default) on `/admin/settings`, next to the
  workspace switch; it cannot be turned on without SMTP or under `OIDC_ONLY`, and is effective
  only while both hold. Audited as `instance.settings_updated` (`allow_registration`).
- Registration in two steps: the email form always answers the same ("check your inbox"); a
  link (24 h, single use, SHA-256 at rest, at most 3 live per address) leads to the form that
  creates the account, its workspace and the session; an existing active account gets a note
  instead, a deactivated one nothing. No account exists before the link is used.
- Forgot password: the email form always answers the same; an active account with a password
  gets a link (60 min, single use, at most 3 live); an account without a password gets a note.
  Setting the new password ends every session and spends every reset link; any password change
  or deactivation spends them too. No automatic sign-in. Audited as
  `auth.password_reset_requested` and `auth.password_reset`.
- No account-existence signal: identical responses and the same database work in the request
  for every address; the lookup, link, audit row and mail happen in the outbox worker after the
  response and a random 0.5-3 s wait; emails per address are limited silently
  (`MAIL_EMAIL_LIMIT`, counted for every address); the per-client limits (`REGISTRATION_IP_LIMIT`
  for both registration steps, `MAIL_IP_LIMIT`) may say "try later". Invitation sign-up keeps
  saying an address is taken (secret, email-locked link; outside the rule).
- Invitation, OIDC, proxy and administrator-created accounts need no verification.

**Agent prompt**
```
Follow the standard workflow in docs/specs/00-overview.md §8 (plan first, wait for my go).
Implement F1.5 from docs/specs/M1-identity-and-workspaces.md: profile page, linked identities management,
instance-admin user management, audit log viewer with filters and pagination. Deactivation must revoke sessions.
Tests for authorization (viewer/editor cannot reach admin pages).
```

---

## F1.6 TOTP two-factor authentication

Originally deferred to the post-1.0 backlog in PR #93; this contribution implements it earlier.

**Story:** A user with a local password can protect password sign-ins with an authenticator.
A workspace owner can require a verified second factor for password-based access to that
workspace, without affecting any other workspace or external sign-in method.

**Acceptance**
- Optional per user, using `pyotp`: six-digit SHA-1 TOTP, 30-second steps, accepting the current
  step and one adjacent step in either direction for clock drift. A step can succeed only once;
  accepting a future step also rejects earlier steps. The injected Clock determines the window.
- Profile links to enrollment: confirm the password through `web.confirm.run_confirmed`, then
  show a locally generated QR code and manual key. Pending enrollment belongs to that session,
  expires after ten minutes, and is enabled only after a valid code. Starting again replaces
  a pending key, never an enabled factor.
- Ten independent 128-bit recovery codes are shown once in the successful enrollment response.
  Store only SHA-256 hashes; each code can be consumed once, including concurrent attempts.
- A user can regenerate recovery codes after confirming their password and a current TOTP or
  unused recovery code. Invalidate every previous code atomically, show the new set once, and
  audit the action without code data.
- Password sign-in is two steps for accounts with enabled TOTP: `/login` and `/login/local`
  first accept email and password only. A correct password creates no session; it issues a
  five-minute, single-use ticket whose random value is held in an HttpOnly, SameSite=Lax cookie
  (Secure where the session cookie is) sent only to the `/login` routes, and whose SHA-256 hash
  and server-side state are stored in the database. The next page asks
  for an authenticator or recovery code (`autocomplete="one-time-code"`, CSRF-protected, with a
  "Start over" link to the password step). The ticket remains valid after a wrong code so the
  user can retry until success or expiry, up to five wrong codes per ticket; the fifth deletes it.
  The ticket is bound to its user, to that user's current password (an HMAC-SHA256 fingerprint of
  the stored hash under a subkey of the secret key; never a copy of the hash), to a factor enabled
  no later than the ticket was issued, and to the break-glass flag (a break-glass ticket also ends
  if the user stops being an instance administrator). The user's tickets are deleted when the
  factor is enabled, disabled or reset (account page, administrator, CLI) and whenever the user's
  sessions are revoked (sign out other devices, password change or reset, deactivation). An unknown, expired, consumed or used-up ticket clears the cookie and returns to
  `/login` (or `/login/local`) with a neutral "sign-in has expired" message. Expired tickets are
  deleted whenever a new ticket is issued and when an expired one is presented. Accounts
  without enabled TOTP still sign in after the password step. OIDC and proxy sign-in are unchanged.
  The emergency `/login/local` flow uses the same two steps and still refuses non-administrators.
  A wrong code says "The code is not correct." (the page is reachable only after a correct
  password, so this reveals nothing about accounts); it is audited as a sign-in failure. Password-hash upgrades are prepared after the
  password check and applied only when the second factor succeeds.
  Password-confirmed linking by email (`/login/link`) also needs the factor to prevent a bypass.
  Already-linked OIDC and proxy sign-ins skip local TOTP (the IdP's responsibility).
- The first code submission uses the sign-in reservation made by the password step. Further code
  retries on that ticket reserve another sign-in attempt each, so wrong codes count with wrong
  passwords in the same account/address throttle. A successful first code submission releases the
  password step's address reservation; a successful retry releases its own address reservation,
  while earlier failed attempts remain counted. Enrollment
  has a separate per-user bucket with the same free attempts, window and backoff, counted
  independently of password-confirmation successes and enrollment restarts.
- An owner can enable `Workspace.require_two_factor` (default false) in workspace settings.
  Service Context construction and write role guards refuse password sessions that have not
  verified TOTP for that workspace. Existing sessions are affected immediately; account security,
  enrollment, sign-out and switching to another workspace remain accessible. OIDC and proxy
  sessions are exempt. Owners are subject to the policy too, including the owner who enables it:
  an owner in a password session without a verified second factor cannot turn it on.
- Disabling requires the password and a current TOTP or unused recovery code, verified together
  by the service (`services.totp.disable`); recovery-code regeneration likewise. Enabling and disabling
  revoke other password sessions; the current password session is marked verified on enrollment
  and unverified on disable. Disabling can require re-enrollment to access a protected workspace.
- An instance administrator can reset another user's enabled factor after confirming their own
  account. Remove the factor and recovery codes, revoke all target sessions, and audit the reset
  without secrets. The user can sign in with their password and re-enroll; workspace enforcement
  remains in place until then. Administrators use their own account security page for self-service.
  `assetboard reset-mfa <email>` does the same from the shell: it removes the factor and recovery
  codes, revokes the user's password sessions and writes a `cli.reset_mfa` audit event.
- A correct password with a wrong code fails like a wrong password (identical response); the
  failure's audit data records the internal reason `second_factor`. A stale password hash is
  upgraded only after the whole sign-in, second factor included, succeeds.
- Encrypt shared secrets using a purpose-separated key derived from the existing persistent
  instance secret, bound to the account (`"<user_id>|<secret>"`). Do not reveal an enabled secret again or log secrets/codes. Audit enable and
  disable without secret data. Preserve the instance secret with backups; see ADR-0019.
- English and Polish UI, CSRF-protected forms, reversible migration and updated account docs.
