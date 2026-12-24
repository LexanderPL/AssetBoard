# Deployment guide

This is the reference for running AssetBoard: settings, first run, reverse proxies, backups and
upgrade notes. For step-by-step installation (Docker, native with systemd, Proxmox LXC, Podman),
start with [the install guides](install/README.md). If something does not work, see
[Troubleshooting](troubleshooting.md) or the health endpoints described there.

## Environment variables

Application settings use the `ASSETBOARD_` prefix in the environment. Values shown as Compose
defaults are set or interpolated by `compose.example.yaml`; application defaults apply when the app
is run directly. `ASSETBOARD_BIND_ADDRESS`, `ASSETBOARD_HOST_PORT`, and `ASSETBOARD_IMAGE` are
Compose inputs only and are not application settings.

| Variable | Default | Scope | Description |
| --- | --- | --- | --- |
| `ASSETBOARD_ENV` | `dev` (Compose: `prod`) | App | Runtime mode: `dev` or `prod`. |
| `ASSETBOARD_DATA_DIR` | `./data` (Compose: `/data`) | App | Directory for SQLite data and generated secret key; must be writable. |
| `ASSETBOARD_MAX_REQUEST_BYTES` | `1048576` (1 MiB) | App | Maximum request body size on every route except the import upload; must be positive. |
| `ASSETBOARD_IMPORT_MAX_UPLOAD_BYTES` | `20971520` (20 MiB) | App | Maximum request body size for `POST /workspace/data/import`; archive members have separate uncompressed limits; must be positive. |
| `ASSETBOARD_DATABASE_URL` | `<DATA_DIR>/assetboard.db` | App | SQLite URL; this foundation supports SQLite only. |
| `ASSETBOARD_SECRET_KEY` | unset | App | Optional explicit secret, at least 32 characters when set. If absent, a random key is generated once and persisted under `DATA_DIR`. All derived keys (CSRF, OIDC state, TOTP and notification encryption) depend on it. |
| `ASSETBOARD_BASE_URL` | `http://localhost:8000` | App | Public base URL. Set to the external URL when using a reverse proxy. |
| `ASSETBOARD_LOG_LEVEL` | `INFO` | App | Minimum log level: `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`. |
| `ASSETBOARD_LOG_FORMAT` | `text` (Compose: `json`) | App | Log output format: `text` or `json`. |
| `ASSETBOARD_TRUSTED_PROXIES` | empty | App | Comma-separated proxy IPs/CIDRs allowed to supply forwarded headers. Empty trusts no proxy: forwarded headers are ignored and the TCP peer is the client address. `0.0.0.0/0` and `::/0` are refused; entries wider than IPv4 `/24` or IPv6 `/64` log a startup warning even when proxy authentication is off, because every host in the range could spoof its address. |
| `ASSETBOARD_DEFAULT_LOCALE` | `en` | App | Two-letter lowercase default locale. |
| `ASSETBOARD_DEFAULT_CURRENCY` | `EUR` | App | Three-letter ISO currency used as the default. |
| `ASSETBOARD_AUTO_MIGRATE` | `true` | App | Apply pending database migrations at startup when enabled. Only one instance/worker may use a data volume with automatic migrations enabled. |
| `ASSETBOARD_RECURRENCE_HORIZON_MONTHS` | `13` | App | Calendar months ahead for generating scheduled occurrences; must be positive. |
| `ASSETBOARD_UPCOMING_DAYS` | `30` | App | Days ahead shown on Upcoming payments and the Home page, in addition to all overdue occurrences; 1 to 365. A workspace owner can override it in Workspace settings. |
| `ASSETBOARD_SCHEDULER_ENABLED` | `true` | App | Enable in-process recurring generation and auto-post jobs. Disable for tests or when running jobs separately. |
| `ASSETBOARD_API_DOCS_ENABLED` | `true` | App | Serve the [REST API](api.md) OpenAPI document at `/api/docs`. |
| `ASSETBOARD_DEMO_ENABLED` | `false` | App | Public demo mode: anyone who can reach the instance can sign in to the shared demo workspace without a password. Only the operator can turn it on; there is no in-app switch. See [Demo mode](demo-mode.md). |
| `ASSETBOARD_DEMO_RESET_TIME` | `03:00` | App | Daily demo reset time in `HH:MM` (24-hour). |
| `ASSETBOARD_DEMO_TIMEZONE` | `UTC` | App | IANA time zone of the demo reset and of the demo workspace (for example `Europe/Warsaw`). |
| `ASSETBOARD_DEMO_IP_LIMIT` | `20` | App | Successful demo sign-ins allowed per client address in an hour; further attempts get the usual throttle message. Must be at least 1. |
| `ASSETBOARD_SETUP_TOKEN` | unset | App | First-run setup token (at least 22 characters; use a random value). If unset, a 256-bit token is generated at each process start and logged once at `WARNING` while no user exists. A configured token is never logged. |
| `ASSETBOARD_ALLOW_REGISTRATION` | unset | App | **Removed** (pre-release B). Open registration is turned on in **Instance settings** and needs SMTP. `true` refuses to start with a message; `false` is ignored with a warning. Remove the variable. |
| `ASSETBOARD_SESSION_IDLE_TIMEOUT_DAYS` | `14` | App | Sessions expire after this many days without activity. Must not exceed the absolute timeout. |
| `ASSETBOARD_SESSION_ABSOLUTE_TIMEOUT_DAYS` | `60` | App | Sessions expire this many days after login regardless of activity. |
| `ASSETBOARD_AUTH_ACCOUNT_FREE_FAILURES` | `5` | App | Failed sign-in attempts per email within the window of `ASSETBOARD_AUTH_IP_WINDOW_MINUTES` before exponential backoff starts. A successful sign-in takes back only its own attempt, so earlier failures stay counted but routine sign-ins never lock the account; nothing resets the count. The same number of wrong current passwords (password change, confirming a change) is allowed per user, in a separate count that a correct password resets. |
| `ASSETBOARD_AUTH_IP_FREE_FAILURES` | `20` | App | Failed logins per client address (IPv4 address or IPv6 /64) within the IP window before backoff starts. |
| `ASSETBOARD_AUTH_IP_WINDOW_MINUTES` | `60` | App | Window after which the per-address login and setup-token failure counters and the per-email failure counter decay. Successful logins do not reset them. |
| `ASSETBOARD_AUTH_THROTTLE_BASE_SECONDS` | `60` | App | First backoff delay; it doubles with each further failure. |
| `ASSETBOARD_AUTH_THROTTLE_MAX_SECONDS` | `900` | App | Maximum backoff delay (bounds how long an attacker can lock an account). |
| `ASSETBOARD_SETUP_THROTTLE_FREE_FAILURES` | `5` | App | Wrong setup-token attempts per client address before backoff starts. |
| `ASSETBOARD_REGISTRATION_IP_LIMIT` | `5` | App | Registration attempts (successful or not) allowed per client address within the registration window. Open registration counts both of its steps (the email form and the form behind the emailed link); accounts created through OIDC or the proxy count too. |
| `ASSETBOARD_REGISTRATION_WINDOW_MINUTES` | `60` | App | Window for the registration attempt limit. |
| `ASSETBOARD_AUTH_MAX_CONCURRENT_HASHES` | `2` | App | Password hashes (Argon2id, about 64 MiB of memory each) computed at the same time, 1 to 8. At most 16 further sign-in requests wait in total; when 16 are already waiting, or a wait exceeds 10 seconds, they get HTTP 503 with `Retry-After`. Health checks are not affected. |
| `ASSETBOARD_SMTP_HOST` | unset | App | SMTP server for outgoing email (registration links, password reset). Unset turns email off: no open registration, no "Forgot your password?". With it set, `BASE_URL` must be set explicitly (links in emails are built from it) and use `https://` unless `ENV=dev`. See [Email](#email). |
| `ASSETBOARD_SMTP_PORT` | by security | App | SMTP port; default 587 for `starttls`, 465 for `tls`, 25 for `none`. |
| `ASSETBOARD_SMTP_SECURITY` | `starttls` | App | `starttls`, `tls` (implicit TLS) or `none`. Certificates are always verified. A password with `none` refuses to start outside `ENV=dev`; `none` to a host other than this one logs a warning at startup. |
| `ASSETBOARD_SMTP_USERNAME` | unset | App | SMTP user name; set together with the password, or neither. |
| `ASSETBOARD_SMTP_PASSWORD` | unset | App | SMTP password. Never logged or shown. |
| `ASSETBOARD_SMTP_FROM` | unset | App | Sender address, required with `SMTP_HOST` (for example `budget@example.com`); the display name is the application name. |
| `ASSETBOARD_SMTP_TIMEOUT_SECONDS` | `10` | App | Connection and command timeout, 1 to 120 seconds. |
| `ASSETBOARD_MAIL_EMAIL_LIMIT` | `3` | App | Emails per address (registration and password reset together) within the mail window. Requests beyond it get the same answer, but no email is sent, and a `mail_address_limit` warning with a keyed hash of the address is logged. Counted the same way whether or not an account has the address, so anyone can use up an address's quota for one window. |
| `ASSETBOARD_MAIL_IP_LIMIT` | `10` | App | "Forgot your password?" requests and new passwords set from a link, per client address within the mail window; beyond it the page says to try later. |
| `ASSETBOARD_MAIL_WINDOW_MINUTES` | `60` | App | Window for the two mail limits, 1 to 1440 minutes. |
| `ASSETBOARD_NOTIFICATIONS_ENABLED` | `true` | App | Send reminders to members' notification channels (F3.6). `false` keeps the channels but sends nothing, test messages included. See [Notifications](#notifications). |
| `ASSETBOARD_NOTIFICATION_SCHEMES` | `ntfy,ntfys,gotify,gotifys,tgram,mailto,mailtos,discord,slack,matrix,matrixs,pover,signal,signals,rocket,rockets,mmost,mmosts,apprise,apprises` | App | Comma-separated Apprise URL schemes members may use. Replaces the default list; checked when a channel is saved and again before every send. |
| `ASSETBOARD_NOTIFICATION_TIMEOUT_SECONDS` | `10` | App | Network timeout for one notification send (connect and read), 1 to 60 seconds; a send is abandoned after it. |
| `ASSETBOARD_NOTIFICATION_TICK_SECONDS` | `45` | App | Time budget of one reminder tick (every minute), 5 to 600 seconds. Channels not reached run on the next tick. |
| `ASSETBOARD_OIDC_ISSUER` | unset | App | OIDC provider's issuer URL, exactly as its discovery document states it (trailing slash included). Setting it turns OIDC sign-in on; it must be `https://` unless `ASSETBOARD_ENV=dev`, and `ASSETBOARD_BASE_URL` must then be set explicitly (and `https://` outside dev). See [docs/auth/oidc.md](auth/oidc.md). |
| `ASSETBOARD_OIDC_CLIENT_ID` | unset | App | Client ID registered at the provider. Required with `OIDC_ISSUER`. The redirect URI to register is `<BASE_URL>/auth/oidc/callback`. |
| `ASSETBOARD_OIDC_CLIENT_SECRET` | unset | App | Client secret; never logged. Unset means a public client that relies on PKCE alone. |
| `ASSETBOARD_OIDC_SCOPES` | `openid email profile` | App | Space-separated scopes; must contain `openid`. Add your provider's groups scope when using `OIDC_ADMIN_GROUP`. |
| `ASSETBOARD_OIDC_PROVIDER_NAME` | `SSO` | App | Label on the sign-in button (1 to 40 characters). |
| `ASSETBOARD_OIDC_LINK_BY_EMAIL` | `false` | App | Link a first OIDC sign-in to an existing account with the same email, only when the provider says `email_verified` and after that account's password is entered once. |
| `ASSETBOARD_OIDC_AUTO_CREATE` | `false` | App | Create an account (with its own workspace) for an unknown identity with a verified email. Invitation links create accounts without it. |
| `ASSETBOARD_OIDC_ALLOWED_DOMAINS` | empty | App | Comma-separated email domains allowed to sign in with OIDC (exact match, verified email required). Empty allows any. Checked at every sign-in. |
| `ASSETBOARD_OIDC_GROUPS_CLAIM` | `groups` | App | Claim holding the user's groups; only read when `OIDC_ADMIN_GROUP` is set. |
| `ASSETBOARD_OIDC_ADMIN_GROUP` | unset | App | Members of this group become instance administrators at OIDC sign-in, and non-members lose it (never the last active one). A missing or malformed groups claim changes nothing. |
| `ASSETBOARD_OIDC_ONLY` | `false` | App | Hide password sign-in, open registration and password reset by email. Needs `OIDC_ISSUER`. |
| `ASSETBOARD_ALLOW_LOCAL_ADMIN_LOGIN` | `false` | App | Break-glass: with `OIDC_ONLY`, keep password sign-in at `/login/local` for instance administrators. No effect otherwise. |
| `ASSETBOARD_OIDC_RP_LOGOUT` | `false` | App | Signing out of an OIDC session also signs out at the provider (RP-initiated logout), if it publishes an `end_session_endpoint`. Register `<BASE_URL>/login` as the post-logout redirect URI. |
| `ASSETBOARD_PROXY_AUTH_ENABLED` | `false` | App | Reverse-proxy header authentication ([ADR-0015](adr/0015-proxy-header-authentication.md)). Requires `PROXY_AUTH_USER_HEADER`, `PROXY_AUTH_EMAIL_HEADER` and `TRUSTED_PROXIES` with no entry wider than IPv4 /24 or IPv6 /64. Read [docs/auth/proxy-auth.md](auth/proxy-auth.md) first. |
| `ASSETBOARD_PROXY_AUTH_USER_HEADER` | unset | App | Header with the proxy's stable user name (for example `Remote-User`), read only from `TRUSTED_PROXIES` peers. |
| `ASSETBOARD_PROXY_AUTH_EMAIL_HEADER` | unset | App | Header with the user's email (for example `Remote-Email`). Treated as verified: the proxy must only send verified addresses. |
| `ASSETBOARD_PROXY_AUTH_NAME_HEADER` | unset | App | Optional header with a display name, used only when an account is created. |
| `ASSETBOARD_PROXY_AUTH_AUTO_CREATE` | `false` | App | Proxy-authenticated people without an account get one with their own workspace. |
| `ASSETBOARD_PROXY_AUTH_LINK_BY_EMAIL` | `false` | App | A first proxy sign-in whose email matches an existing account with a password links them after that password is entered once. |
| `ASSETBOARD_BIND_ADDRESS` | `127.0.0.1` | Compose only | Host interface to publish. Use `0.0.0.0` to listen on all host interfaces. |
| `ASSETBOARD_HOST_PORT` | `8000` | Compose only | Host port mapped to the container's port 8000. |
| `ASSETBOARD_IMAGE` | `assetboard:local` | Compose only | Image reference interpolated by Compose. Set this when running a published image with `--no-build`. |

**Secrets from files.** `ASSETBOARD_SECRET_KEY`, `ASSETBOARD_SETUP_TOKEN`,
`ASSETBOARD_DATABASE_URL`, `ASSETBOARD_OIDC_CLIENT_SECRET` and `ASSETBOARD_SMTP_PASSWORD` can
instead be read from a file: set `ASSETBOARD_<NAME>_FILE` to its path (for example
`ASSETBOARD_SMTP_PASSWORD_FILE=/run/secrets/smtp_password` with Docker or Podman secrets, or a
systemd credential under `$CREDENTIALS_DIRECTORY`). A trailing newline is ignored. Setting both
the variable and its `_FILE` form is refused at startup.

The Compose file intentionally binds to loopback by default. Publishing on all interfaces exposes
the sign-in page to the LAN; put a reverse proxy with HTTPS in front before exposing it further.

## First run and sign-in

While no user exists, every page redirects to `/setup`. The setup form asks for a setup token:
`ASSETBOARD_SETUP_TOKEN` if you set it (never logged), otherwise a random token generated at each
process start and printed once at `WARNING` in the application log. Anyone who can read the log
can complete setup until it is done, so finish setup promptly or set the token yourself.
Internet-facing deployments should set `ASSETBOARD_SETUP_TOKEN` (preferably through the `_FILE`
form or a secret store), complete setup immediately, and follow the
[deployment profile](#deployment-profiles). Setup
creates the administrator and the first workspace and signs you in; afterwards `/setup` returns
404 and signed-out visitors are sent to `/login`. `assetboard create-admin` (below) is an
alternative that needs no token.

Sessions are stored on the server. The session cookie lasts for the absolute session lifetime
(`ASSETBOARD_SESSION_ABSOLUTE_TIMEOUT_DAYS`); the idle timeout is enforced on the server. A
daily housekeeping job (04:10 UTC) deletes sessions past either timeout, so their stored hash,
address prefix and user agent do not accumulate. For MFA, users with local passwords can enroll
TOTP in their profile (see [account security](accounts.md#two-factor-authentication)).
OIDC and reverse-proxy sign-ins delegate MFA to their identity provider. Run a single application
process (one Uvicorn worker): the setup token, the password-hashing limit and some caches live in
the process.

### Secret key and two-factor authentication

An operator-supplied `ASSETBOARD_SECRET_KEY` must be at least 32 characters (a short file under
`DATA_DIR/secret_key` is refused too). Leave it unset to let AssetBoard generate a strong key.

Back up `ASSETBOARD_SECRET_KEY` or the persistent `DATA_DIR/secret_key` together with the database:
TOTP secrets are encrypted with a key derived from it. Keep the key outside database-only exports.
Replacing or losing this key makes existing authenticator secrets unreadable: authenticator codes
then fail for those users (the log shows a warning "An authenticator secret could not be
decrypted"), while recovery codes still work. Restore the previous key, or have each affected
user sign in with a recovery code, disable two-factor authentication and enroll again; an
administrator can also reset it (**Users**, or `assetboard reset-mfa` below). A password reset
does not remove MFA.

### Recurring-item generation

`ASSETBOARD_RECURRENCE_HORIZON_MONTHS` is a positive integer (default `13`). Planned occurrences
are generated immediately on rule changes and workspace country changes, shortly after startup
(a background catch-up job, so startup does not wait for it) and daily at 03:00 in each
workspace's time zone. Keep one application process/worker: the scheduler lives in the process,
and the app logs a warning at startup when `WEB_CONCURRENCY` asks for more than one worker.
`ASSETBOARD_SCHEDULER_ENABLED=false` turns the scheduler off (generation on rule changes still
happens). New workspaces/time-zone changes are discovered within a minute. Calendars are local;
no external service is contacted. See [Recurring items](recurring.md).

### Notifications

Every member can add their own notification channels under **Notifications** (linked from
**Profile**, and for owners also from **Workspace settings**):
an [Apprise](https://github.com/caronc/apprise) URL such as `ntfys://ntfy.example.com/topic`,
`gotifys://gotify.example.com/token` or `tgram://bot-token/chat-id`
([ADR-0021](adr/0021-notifications.md)). Once a day, at the channel's time in the workspace
time zone, the in-process scheduler sends reminders for occurrences due soon, overdue
occurrences (at most once a day and seven times each) and work months that still need days
worked. It catches up after a restart; each reminder is sent at most once, and failed ones are
retried by the next daily run. Keep one worker, as for recurring generation.

- **URLs are secrets.** They are encrypted with a key derived from the instance secret key,
  never logged and never shown again after saving. Back up the secret key with the database;
  if it changes, members must enter their channel URLs again (the channel shows an error).
- **Outgoing requests.** The server connects to the hosts in these URLs, including hosts on
  your local network (a local ntfy or Gotify is the usual setup). Only the schemes in
  `ASSETBOARD_NOTIFICATION_SCHEMES` are accepted; generic webhooks (`json://`, `xml://`,
  `form://`) and schemes that act on the server itself are not in the default list. Members
  never see a service's reply. If people you do not trust can join, narrow the list or set
  `ASSETBOARD_NOTIFICATIONS_ENABLED=false`.
- **Content.** Messages name the item, its date and the work month; amounts only when the
  member ticks **Include amounts**. Messages pass through the chosen service and any push or
  mail servers on the way. A link to **Upcoming** is added when `ASSETBOARD_BASE_URL` is set.
- Each send is abandoned after `ASSETBOARD_NOTIFICATION_TIMEOUT_SECONDS`; a tick starts no new
  channel after `ASSETBOARD_NOTIFICATION_TICK_SECONDS`. Failures are logged with identifiers
  and an error code (`notification_delivery_failed`), never the URL or the service's reply.

### Update check

AssetBoard makes no outgoing request on its own. The one exception is opt-in: with **Check for
updates** turned on under **Instance settings** (off by default), the scheduler sends one HTTPS
GET a day (and one shortly after turning it on) to
`https://api.github.com/repos/LexanderPL/AssetBoard/releases/latest`, with a 5 second timeout
and only `User-Agent: AssetBoard`: no cookies, token, instance address, version or user data.
GitHub sees the server's IP address. Instance administrators then see "Update available" in the
sidebar when a newer release exists. A failure (no egress, rate limit, malformed answer) is
logged at INFO as `update_check_failed reason=...` and retried the next day; pages are never
affected. It needs the scheduler (`ASSETBOARD_SCHEDULER_ENABLED`, on by default). See
[ADR-0023](adr/0023-opt-in-update-check.md).

### Invitations

Workspace owners add people from **Workspace members** with an invitation link. AssetBoard does
not email invitations: copy the link (it is shown only once) and share it privately. The link works once
and expires after 1, 7 or 30 days. Whoever opens it can sign in, or create an account even when
open registration is off; an account created this way joins only that workspace.
Every invitation is locked to an email address: only an account with that address can accept
it. The lock is not proof that the person controls that address, since email addresses are not
verified. See
[ADR-0013](adr/0013-invitation-links.md).

### Email

With `ASSETBOARD_SMTP_HOST` and `ASSETBOARD_SMTP_FROM` set, AssetBoard sends plain-text email
for two things only ([ADR-0017](adr/0017-email-and-account-recovery.md)):

- **Open registration**, once an instance administrator turns it on under **Instance settings**
  (it cannot be turned on without SMTP, nor under `ASSETBOARD_OIDC_ONLY`). People enter their
  email address and get a link (valid 24 hours) to finish creating their account; nothing is
  created before that.
- **"Forgot your password?"** on the sign-in page (not under `ASSETBOARD_OIDC_ONLY`). The link
  is valid for 60 minutes; setting a new password signs out every device of that account.

Both forms answer the same way for every address, so they never tell whether an account exists.
Emails are sent from a queue in the application process, after the page has answered and a
random wait of 0.5 to 3 seconds: a send
that fails is logged (`mail_send_failed`, with the error class only) and not retried, and
emails still queued when the process stops are lost; people simply ask again. Run
`assetboard mail-test you@example.com` to check the settings: it prints "Test email sent" or the
class of the error, never the server's reply or the password.

### Database schema state

The schema is checked once at startup. With `ASSETBOARD_AUTO_MIGRATE=true` (the default) an older
schema is upgraded first, and the log shows one line such as
`database migrations applied at startup: 0001_f03 -> 0008_f15` (`empty` for a new database). With
`ASSETBOARD_AUTO_MIGRATE=false` and an older schema, the process still starts but no setup token is
created, `/readyz` returns 503 with `"database": "schema_outdated"`, and every page shows "The
database needs an upgrade" with the instruction to run `assetboard migrate` and then restart. If
the database was written by a newer version of AssetBoard, it is never changed: `/readyz` reports
`"schema_newer"` and pages ask you to install that version or a later one. `/healthz` stays green
in both cases.

## Administrator commands

These commands run inside the container (for example `docker exec -it <container> assetboard
create-admin`) and need no setup token. On a [native install](install/native.md), run them as the
service user with the service's settings:

```bash
sudo systemd-run --quiet --wait --pty --collect \
  -p User=assetboard -p Group=assetboard -p EnvironmentFile=/etc/assetboard/assetboard.env \
  -E ASSETBOARD_ENV=prod -E ASSETBOARD_DATA_DIR=/var/lib/assetboard \
  /opt/assetboard/current/bin/assetboard create-admin
```

(`--pipe` instead of `--pty` for scripts that use `--password-stdin`.) Running them as root
directly would leave root-owned files in the data directory. With `ASSETBOARD_AUTO_MIGRATE=true` they apply pending
migrations first, like application startup; with `false` they refuse to run until
`assetboard migrate` has brought the database to the latest schema.

- `assetboard create-admin` is a break-glass command: it creates a new instance administrator even
  when users already exist. It never modifies an existing user; an email that is already
  registered is an error. By default it also creates a workspace owned by the new administrator,
  as first-run setup does; `--no-workspace` skips that. On an empty instance it also closes
  first-run setup. For scripts, pass `--email`, `--display-name` and `--password-stdin`.
- `assetboard reset-password <email>` sets a new password for any user (prompted, or from stdin
  with `--password-stdin`) and signs that user out of every session. It does not change whether the
  account is active. Anyone who can run commands in the container can therefore take over any
  account; protect shell access accordingly. It does not remove two-factor authentication.
- `assetboard reset-mfa <email>` removes a user's two-factor authentication (authenticator and
  recovery codes) and signs that user out of every password session; identity provider and proxy
  sessions are unaffected. Use it when the user has lost every recovery method and no
  administrator can reset it from **Users**. The user then signs in with their password and can
  enroll again; a workspace that requires two-factor authentication stays inaccessible until they
  do.

Each command writes an audit event with the CLI as the actor.

## Run a published image

Release images are published on GHCR as `ghcr.io/lexanderpl/assetboard` for `linux/amd64` and
`linux/arm64` (see [Image tags](#image-tags)). Set `ASSETBOARD_IMAGE` to a version tag and start
Compose without building locally:

```bash
export ASSETBOARD_IMAGE=ghcr.io/lexanderpl/assetboard:1.0.0 # x-release-please-version
docker compose -f compose.example.yaml up -d --no-build
```

## Build from source

`docker compose -f compose.example.yaml build` (or `docker build .`) and `uv build` work from a
plain git checkout. The compiled translation catalogs (`messages.mo`) are not in the repository:
the wheel's build hook (`hatch_build.py`) compiles them from the committed `.po` files, using Babel
as a build requirement, so both the wheel and the image include them. The image build fails if
they are missing. To install from a checkout without Docker, `deploy/build-release.sh` builds
the wheel and the other native-install files; see
[From a git checkout](install/native.md#from-a-git-checkout).

## Release automation credentials

The release-please workflow uses `GITHUB_TOKEN`. Ensure repository Actions settings allow
GitHub Actions to create and approve pull requests. GitHub suppresses CI workflows triggered by
events from `GITHUB_TOKEN`, so release PRs created with that token do not get ordinary push/PR CI
runs. Options are to require no checks on release PRs, use a PAT or GitHub App token, or close and
reopen the release PR to trigger its checks.

If release automation is changed to rely on a separate `push`-tag workflow, configure a
fine-grained PAT or GitHub App token with repository contents, issues, and pull-request permissions
for release-please. With a PAT, the created `v*` tag triggers the Docker workflow's `push` event as
well as the release workflow's `workflow_call`, which would publish twice. If using a PAT, remove
the `push.tags` trigger from `docker.yml` and keep the explicit `workflow_call` publish path.

## GHCR visibility

The first successful tagged release creates the container package in GitHub Container Registry.
To make images pullable without authentication, open the repository's **Packages** section, open
the container package settings, and change its visibility to **Public**. Confirm the package
belongs to the intended repository before changing visibility. Private packages remain usable by
users who authenticate to GHCR with an account that has package access.

## Data directory ownership

The container runs as UID/GID `10001:10001`. A named Docker volume is initialized for this user.
For a host bind mount, create the directory and run `chown 10001:10001` on it before starting
Compose. The startup check reports this command when `DATA_DIR` is not writable.

## Deployment profiles

Choose the profile that matches who can reach the app. These are operator requirements and
recommendations, not new defaults: no existing administrator is locked out, no setting becomes
mandatory and no external service is required. The full decision matrix and priorities for
the 15 security-checklist gaps are in
[Account protection decisions for public self-hosting](security-checklist.md#account-protection-decisions-for-public-self-hosting).

| Control | Local-only (loopback or trusted home LAN) | Internet-facing (public or untrusted clients) |
| --- | --- | --- |
| Network and HTTPS | Loopback binding (`127.0.0.1`) or a trusted LAN address; HTTP is acceptable only here and `ASSETBOARD_BASE_URL` must match how people open it. | Put a reverse proxy with HTTPS in front, set `ASSETBOARD_BASE_URL` to that exact `https://` URL, pass the original `Host` header, apply proxy rate limits and the body cap, and never publish the app port directly. |
| Trusted proxies | Leave `ASSETBOARD_TRUSTED_PROXIES` empty without a proxy, or list only a local proxy's address; never list a network that clients can reach directly. | List only the proxy's own address/CIDR, never `0.0.0.0/0` or a shared client network; use the header-stripping setup from [proxy authentication](auth/proxy-auth.md) if proxy sign-in is enabled. |
| Accounts, MFA and recovery | Local passwords, optional OIDC or proxy sign-in; recommend TOTP to every administrator and use provider MFA where sign-in is delegated. | Recommend TOTP (or provider MFA for OIDC/proxy accounts) for every instance administrator; the app does not force MFA on admin pages by default. Test recovery codes, another administrator resetting MFA, and `assetboard reset-password <email>`, `assetboard reset-mfa <email>` or `assetboard create-admin` before relying on it. Back up `secret_key` with the database. |
| Email and setup | SMTP and self-service password reset are optional; CLI recovery works without email. Complete setup promptly and set `ASSETBOARD_SETUP_TOKEN` (or its `_FILE` form) if logs are accessible. | Configure SMTP only if self-service links are wanted; keep a break-glass path with `ASSETBOARD_ALLOW_LOCAL_ADMIN_LOGIN` under `ASSETBOARD_OIDC_ONLY` if needed. Set the setup token from a secret file and finish setup immediately, then remove the token if no longer needed. |
| Public demo | Never enable demo mode on an instance or volume holding personal data. | Use a separate instance, data volume, hostname and backups; never share the database, `secret_key` or backups with a personal instance, and apply the HTTPS/proxy/administrator controls to the demo instance too. See [Demo workspace](demo-mode.md#keeping-public-demo-separate-from-personal-data). |
| Outbound features | Notifications, price providers and the update check are optional; local notification targets such as ntfy or Gotify are normal. | Keep only the notification schemes you use and consider an egress/host restriction; built-in price providers call fixed HTTPS hosts, the update check is opt-in, and no external service is required. |

See [Your account](accounts.md#account-protection-mfa-and-recovery-decisions) for the account
recovery decisions and [Security and hardening](#security-and-hardening) for the short control
list.

## Security and hardening

The controls, their evidence and the known gaps are tracked in
[docs/security-checklist.md](security-checklist.md) against OWASP ASVS 4.0.3 Level 1, with
deployment-profile decisions in
[Account protection decisions for public self-hosting](security-checklist.md#account-protection-decisions-for-public-self-hosting).
The short version for operators:

- **TLS.** Put AssetBoard behind HTTPS and set `ASSETBOARD_BASE_URL` to the public `https://`
  URL. Session and CSRF cookies become `Secure` and `__Host-` prefixed (the path-scoped
  login-ticket cookie uses `__Secure-`), and the app sends HSTS (`max-age=31536000`). HSTS
  deliberately omits `includeSubDomains`: a self-hosted instance may share a parent domain. A
  single-host internet-facing deployment that owns its parent domain can instead send the
  complete HSTS header from the reverse proxy, replacing the app's `Strict-Transport-Security`
  header there (for example nginx `proxy_hide_header Strict-Transport-Security;` and
  `add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;`) so each
  response carries one header; an opt-in app control is a follow-up. Plain HTTP is intended
  only for local development or a loopback reverse proxy.
- **Trusted proxies and exposure.** Bind to loopback by default (as `compose.example.yaml`
  does) and set `ASSETBOARD_TRUSTED_PROXIES` to the reverse proxy's own address only. Never
  list `0.0.0.0/0` or a network untrusted clients can reach: forwarded headers from those
  addresses can spoof a client address. Apply proxy rate limits and the body cap before
  exposure; see [Deployment profiles](#deployment-profiles) and
  [Reverse proxies](#reverse-proxies).
- **Administrator MFA and recovery.** Local TOTP is optional per account and a workspace can
  require it, but instance-admin pages are not forced to require MFA by default. Recommend
  TOTP for every instance administrator and use provider MFA for internet-facing OIDC or
  proxy sign-in. Keep recovery paths tested: recovery codes, another administrator resetting
  MFA in **Users**, or the CLI commands `assetboard reset-mfa <email>`,
  `assetboard reset-password <email>` and `assetboard create-admin`; see
  [Your account](accounts.md#account-protection-mfa-and-recovery-decisions). Existing
  administrators, passwords and sessions are not invalidated by this guidance.
- **Public demo separation.** Demo mode (`ASSETBOARD_DEMO_ENABLED`) is a shared, writable,
  passwordless sample workspace and is for public sample-only instances. Never enable it on an
  instance holding real data or share its data directory, database, secret key or backups with
  a personal instance. Turning demo mode off does not delete its data; delete demo data before
  reusing the volume. See [Demo workspace](demo-mode.md#keeping-public-demo-separate-from-personal-data).
- **Optional services stay optional.** SMTP, OIDC, proxy authentication, notifications, price
  providers, the update check, breach-list services and antivirus scanning are not required by
  the defaults. Existing deployments do not need a new environment variable or external
  service after upgrading.
- **Container.** Run the published image with a read-only root filesystem, `cap_drop: [ALL]`,
  `no-new-privileges:true`, a writable `/data` volume and a `tmpfs` at `/tmp`, exactly as
  `compose.example.yaml` shows. The image runs as UID/GID `10001:10001` and contains no
  compiler, `pip`, `curl`, `wget`, `git` or netcat. Do not add `privileged`, host networking or
  the Docker socket.
- **Dependencies.** `.github/workflows/security.yml` runs `pip-audit` against the locked
  runtime requirements and fails on high or critical findings. A full report runs first and
  is non-blocking, so a newly published advisory is visible without blocking an unrelated
  fix. An advisory whose severity cannot be resolved from OSV is treated as high (fail
  closed). `THIRD_PARTY_LICENSES` lists every runtime package and its license; it is
  generated with `make licenses` and checked in CI.
- **Image scan and SBOM.** `.github/workflows/docker.yml` scans the amd64 and native arm64
  images with Trivy (report first, then a **fixed** HIGH/CRITICAL gate; unfixed base-image
  advisories stay visible but do not block). A weekly scheduled build scans the current
  image. The published manifest carries a BuildKit SBOM attestation, and each release also
  ships a CycloneDX SBOM next to the wheel and native-install files.
- **Errors.** Production responses never contain exception text or a stack trace; a 500 page
  carries only a request id that matches the server log.

## Backups

**What to back up:** the database `<DATA_DIR>/assetboard.db` **and** the secret key
`<DATA_DIR>/secret_key` (or the value of `ASSETBOARD_SECRET_KEY`, if you set it), always
together: two-factor secrets in the database can only be decrypted with that key (see
[Secret key and two-factor authentication](#secret-key-and-two-factor-authentication)). Keep your
settings (Compose file or env file) too. The backup holds all your financial data and the key to
parts of it: store it encrypted, and on another machine.

AssetBoard also takes a scheduled online backup itself (daily at 03:30 UTC, retained as 7
daily / 4 weekly / 6 monthly copies) and can download one or restore it with
`assetboard restore`. See [Backups and restore](backup.md) for the settings page, retention,
restore checks, volume snapshots and off-site advice; the manual methods below remain useful
for other schedules and for complete copies that include the key.

| Install | `DATA_DIR` |
| --- | --- |
| Docker Compose | `/data` in the named volume `assetboard-data` (Compose prefixes it with the project name) |
| Native / Proxmox LXC | `/var/lib/assetboard` (the install script also keeps pre-upgrade copies in `/var/backups/assetboard`) |
| Podman (Quadlet) | `/data` in the volume `assetboard-data` |

The database uses SQLite's write-ahead log: while the app runs, recent changes can sit in
`assetboard.db-wal`, so **never copy `assetboard.db` alone from a running app.** Use one of:

- **Stop and copy** (simplest). Stop the app, copy the whole data directory (the database, any
  `-wal`/`-shm` files and `secret_key`), start the app.
- **Online copy with SQLite's backup API**, which gives a consistent copy while the app runs.
  Native install:

  ```bash
  sudo runuser -u assetboard -- /opt/assetboard/current/bin/python -c \
    'import sqlite3, sys; d = sqlite3.connect(sys.argv[2]); sqlite3.connect(sys.argv[1]).backup(d); d.close()' \
    /var/lib/assetboard/assetboard.db /var/backups/assetboard/assetboard-manual.db
  sudo cp -p /var/lib/assetboard/secret_key /var/backups/assetboard/assetboard-manual.db.secret_key
  ```

  Docker Compose (the copies land in the current directory):

  ```bash
  docker compose -f compose.example.yaml exec assetboard python -c \
    'import sqlite3; d = sqlite3.connect("/data/backup.db"); sqlite3.connect("/data/assetboard.db").backup(d); d.close()'
  docker compose -f compose.example.yaml cp assetboard:/data/backup.db ./assetboard-backup.db
  docker compose -f compose.example.yaml cp assetboard:/data/secret_key ./assetboard-backup.db.secret_key
  docker compose -f compose.example.yaml exec assetboard rm /data/backup.db
  ```

- **Whole-machine backups** work when they are taken with the app stopped: for a Proxmox
  container, a `vzdump` backup in **stop** mode (see the
  [Proxmox guide](install/proxmox-lxc.md#backups)).

**Restoring:** stop the app and use `assetboard restore <file>` (or, for a hand-made copy,
delete `assetboard.db-wal` and `assetboard.db-shm` if present, put the backed-up database in
place as `assetboard.db` and the key as `secret_key`, owned by the app's user (`assetboard` for
native installs, UID 10001 in the container) with mode 0600). On a native install run the
command with the service's environment through `systemd-run`, and pass
`--data-dir /var/lib/assetboard`, so it cannot target a `./data` directory in your shell; see
[Backups and restore](backup.md#restore-a-backup). The command checks the file, refuses a newer
schema and saves the current database before replacing it. A backup from an older version is
migrated at startup; a database written by a newer version than the one you start is refused
(see [Database schema state](#database-schema-state)).

## Reverse proxies

> **Set `ASSETBOARD_TRUSTED_PROXIES` to your proxy's IP or CIDR.** Sign-in throttling counts
> failures per client address. The app only reads the TCP peer address that Uvicorn reports; Uvicorn
> replaces it with the forwarded client address only for requests from `ASSETBOARD_TRUSTED_PROXIES`.
> Without it, every visitor arriving through the proxy (or through Docker's port publishing, which
> can present the bridge gateway as the peer) shares one address, so one attacker can exhaust the
> per-address sign-in budget for everyone. Never list networks that untrusted clients can reach
> directly: they could then forge their address.

The Compose file binds the service to loopback by default. Configure a reverse proxy on the same
Docker network and set `ASSETBOARD_BASE_URL` to the public URL.

**HTTPS.** When `ASSETBOARD_BASE_URL` starts with `https://`, session and CSRF cookies are
marked `Secure` and use the `__Host-` prefix (the path-scoped login-ticket cookie uses
`__Secure-`), so the app must then be reached over HTTPS only: browsers do not send those
cookies over plain HTTP (for example to a LAN address), and sign-in fails there. Use an `http://`
`BASE_URL` only for local or LAN-only setups.

**Origin check.** Forms are accepted only from the `BASE_URL` origin or from the origin the
request was addressed to (scheme plus `Host`), and never when the browser reports a cross-site
request. Make sure the proxy passes the original `Host` header and scheme.

**Rate limiting.** In addition to the built-in throttling, rate-limit `POST /login`,
`POST /register`, `/invite/` (invitation sign-up), `/auth/oidc/` (OIDC sign-in, which can create
accounts) and `/auth/proxy` (proxy sign-in, which can too) at the reverse proxy (for example nginx
`limit_req`, the Traefik `RateLimit` middleware, or a Caddy rate-limit module), such as a few
requests per minute per client address. This keeps password-guessing floods from reaching the app
at all. The app also enforces `ASSETBOARD_MAX_REQUEST_BYTES` on every route and the larger
`ASSETBOARD_IMPORT_MAX_UPLOAD_BYTES` on `POST /workspace/data/import`; set the reverse proxy's
body cap to at least the import limit if imports are enabled (for example nginx
`client_max_body_size 20m;`, the Traefik `Buffering` middleware's `maxRequestBodyBytes`, or Caddy
`request_body { max_size 20MB }`). This layered cap applies even when the app is reached without a
proxy.

### Examples

These are minimal TLS-terminating configurations for the three common proxies. Replace the host
name and certificate paths, keep the app on loopback (or a private Docker network), and set
`ASSETBOARD_BASE_URL`, `ASSETBOARD_TRUSTED_PROXIES` and the import body cap together. Add the
rate limits described above. When proxy authentication is enabled, the identity headers must be
set and stripped as shown in [proxy authentication](auth/proxy-auth.md#header-stripping-per-proxy).

**nginx** (proxy and app on the same host, app on `127.0.0.1:8000`):

```nginx
server {
    listen 443 ssl http2;
    server_name money.example.com;
    ssl_certificate     /etc/letsencrypt/live/money.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/money.example.com/privkey.pem;

    client_max_body_size 20m;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

Set `ASSETBOARD_TRUSTED_PROXIES=127.0.0.1` (or the proxy's address when it is another host).

**Caddy** (TLS is automatic):

```caddyfile
money.example.com {
    request_body {
        max_size 20MiB
    }
    reverse_proxy 127.0.0.1:8000 {
        header_up Host {host}
    }
}
```

Caddy sets `X-Forwarded-For` and `X-Forwarded-Proto` itself. Set
`ASSETBOARD_TRUSTED_PROXIES` to Caddy's address.

**Traefik** (Docker provider labels on the AssetBoard service; TLS through an existing
`certResolver`):

```yaml
labels:
  - traefik.enable=true
  - traefik.http.routers.assetboard.rule=Host(`money.example.com`)
  - traefik.http.routers.assetboard.entrypoints=websecure
  - traefik.http.routers.assetboard.tls.certresolver=letsencrypt
  - traefik.http.services.assetboard.loadbalancer.server.port=8000
  - traefik.http.middlewares.assetboard-body.buffering.maxRequestBodyBytes=20971520
  - traefik.http.routers.assetboard.middlewares=assetboard-body
```

Traefik sets the forwarded headers. Give the proxy container a fixed address and list only that
address in `ASSETBOARD_TRUSTED_PROXIES`; a Docker network name is not an address the app can
verify.

## Image tags

For stable `v0.1.0`, the published tags are `0.1.0`, `0.1`, and `latest`. Stable `v1.2.3` publishes
`1.2.3`, `1.2`, `1`, and `latest`. The first stable 1.x release, `v1.0.0`, therefore publishes
`1.0.0`, `1.0`, `1`, and `latest`. The major-only tag is omitted for 0.x releases. Prerelease
`v1.0.0-rc.1` publishes only `1.0.0-rc.1`; prereleases do not move `latest`. The Docker workflow
checks the actual `docker/metadata-action` output against this rule before pushing.

## Rehearsing a release image

To rehearse a release image, open **Actions → Docker → Run workflow**, enter the existing release
tag, and leave **Publish the image to GHCR** unchecked. The workflow builds and tests both
architectures without logging in to GHCR or publishing. Check **Publish the image to GHCR** only
when you intend to upload the image and its release tags.

## Release checks on a tag

After a tag is published, the Docker workflow's `release-checks` job pulls the registry image and
runs `scripts/release_checks.sh`: a fresh install through `compose.example.yaml`, an upgrade from
the previous GitHub release with a populated demo database, a forward-only migration check from
the older `v0.8.2` schema, a backup/restore round trip and the tag/platform policy. It also
verifies that the expected image tags exist, share one manifest digest and carry `linux/amd64`
and `linux/arm64`. The workflow job log is the evidence; the operator records the result in
`docs/release-checklist.md`, which also gives the same commands for a local rehearsal.

The release checks use disposable Docker volumes. They never mount or touch an existing data
directory. They need Docker, `curl` and Python 3 on the host. `verify-tags` needs a registry login
for a private package; the workflow logs in with its own token.

## Releasing 1.0

`release-please-config.json` uses `bump-patch-for-minor-pre-major`, so ordinary `feat` commits
on the pre-1.0 series produce a 0.x patch release. To make the milestone release, include a
`Release-As: 1.0.0` footer in a conventional commit on `main` (for example
`chore: release 1.0.0`) and let Release Please rebuild its pull request. Do not hand-edit the
generated version files. The tag is `v1.0.0`; the image tags are the four listed above. The full
pre-tag and post-publish sequence, including the operator-only tag and publish step, is
[Release checklist — v1.0.0](release-checklist.md).

## Upgrading

### Upgrading to 1.0.0

- **Back up first.** Stop the app and copy the whole data directory (the database with its
  `-wal`/`-shm` files and `secret_key`), or use the in-app backup before upgrading. Rehearse the
  isolated [recovery drill](backup.md#recovery-drill) in a scratch directory (or run its
  synthetic `scripts/release_checks.sh` checks) before you upgrade. See
  [Backups](#backups) and [Backups and restore](backup.md).
- **Migrations run on the first start.** `ASSETBOARD_AUTO_MIGRATE` is `true` by default and in
  `compose.example.yaml`. The log shows `database migrations applied at startup: <from> -> <to>`
  when the schema changes, and `/readyz` returns `{"status":"ok","database":"ready"}` when it is
  done. An older image cannot read a database at a schema revision it does not recognize.
  Check the revisions printed by the release checks. To go back, restore the backup.
- **The 1.0 image tags are `1.0.0`, `1.0`, `1`, and `latest`.** The major-only tag appears for
  the first time with this release; `latest` follows only stable releases.
- **The release checks cover the upgrade path.** The tag workflow starts 1.0 with a populated
  database created by the previous release, restores a backup into a clean volume and checks
  that an older image refuses the newer schema. See
  [Release checklist — v1.0.0](release-checklist.md) for the commands and the operator-only
  tag/publish step.
- **No new required setting** was added for 1.0; upgrading from 0.9.4 uses the existing configuration.
  Review the release notes for optional features and any changed defaults.

### Unreleased: opt-in update check and account menu (ADR-0023)

- Migration `0030_update_check` adds **Check for updates** to the instance settings, **off by
  default** (also for existing instances). When an instance administrator turns it on, the
  application asks the GitHub releases API once a day for the latest release (see
  [Update check](#update-check)). No environment variable.
- The account menu moved to the top right of each page and now also holds the workspace
  switch; the page header shows the current workspace's name. The sidebar footer shows the
  running version.

### Unreleased: tax kinds, Taxes switch and other taxes (ADR-0022)

- Migration `0028_taxes_redesign` replaces each tax rule's effect and each income source's
  "record income as" choice with one kind per tax (added on top, paid by you, withheld by the
  payer) and moves the payment day, month and category to the tax. `withheld` taxes become
  "withheld by the payer" when an active source using them recorded take-home income, otherwise
  "paid by you". Per-source payment settings that differ from the tax's are kept as overrides.
- Taxes appear in the menu only for workspaces that already had a tax; others can turn them on
  in Workspace settings → Menu.
- On the first start after the upgrade (and every start), pending income occurrences and their
  planned tax payments are recalculated from the new model before the horizon is generated.
  Sources that recorded **net** income with an added tax (VAT) now expect net plus VAT and plan
  the VAT payment. Posted transactions never change.
- Downgrading to `0027_f41_lineage` is possible but lossy: see the migration's docstring.

### Unreleased: notifications and reminders (F3.6)

- Migration `0021_f36` adds the `notification_channels` and `notification_log` tables and the
  optional `scheduled_items.reminder_lead_days`. Nothing is sent until a member adds a channel.
- New dependency: Apprise. New settings: `ASSETBOARD_NOTIFICATIONS_ENABLED`,
  `ASSETBOARD_NOTIFICATION_SCHEMES`, `ASSETBOARD_NOTIFICATION_TIMEOUT_SECONDS` and
  `ASSETBOARD_NOTIFICATION_TICK_SECONDS`. See [Notifications](#notifications).

### Unreleased: two-factor authentication (F1.6)

- Migration `0016_f16_totp` adds the `totp_factors` and `totp_recovery_codes` tables, a session
  flag and the `require_two_factor` workspace setting (off). Nothing changes until a user enrolls
  or an owner turns the setting on. Back up the secret key with the database (see [Secret key and two-factor authentication](#secret-key-and-two-factor-authentication)).
- Migration `0026_two_step_login` adds short-lived, hashed login tickets. Password sign-in
  asks for a TOTP or recovery code on a second page when the account has two-factor authentication.

### Unreleased: workspace archive (F4.1)

- Migration `0027_f41_lineage` adds nullable `import_key` columns to categories and transactions,
  each with a unique index per workspace (only where it is set). Existing rows keep it empty.

### Unreleased: recurring items (F3.1)

- Migration `0015_f31` adds the `scheduled_items` and `scheduled_occurrences` tables.
- The in-process scheduler generates planned occurrences at startup (in the background) and
  daily at 03:00 workspace time. Run one worker; `ASSETBOARD_SCHEDULER_ENABLED=false` turns the
  scheduler off. See [Recurring-item generation](#recurring-item-generation).

### Unreleased: email, verified registration and password reset (pre-release B)

- **`ASSETBOARD_ALLOW_REGISTRATION` is removed.** With `true` the application refuses to start
  and says so; with `false` it logs a warning. Remove the variable. Open registration is now
  an instance setting (**Instance settings → Registration**, off by default) and needs SMTP
  (`ASSETBOARD_SMTP_*`, see [Email](#email)): registrants confirm their address through an
  emailed link before the account exists. Without SMTP there is no open registration.
- With SMTP configured, the sign-in page offers **Forgot your password?**.
- Migration `0014_email_tokens` adds the `email_tokens` table and the registration setting.

### Unreleased: self-service workspaces (pre-release A)

- Migration `0013_instance_settings` adds the `instance_settings` table with one row. Any
  signed-in account can now create a workspace from the "No workspace" page or "New workspace"
  in the account menu. Instance administrators turn this off under **Instance settings**
  (account menu); it is on by default, also for existing instances. No environment variable.

### Unreleased: new workspaces start with the suggested categories (pre-release A)

- Every workspace created from now on (first-run setup, registration, `assetboard create-admin`,
  OIDC or proxy auto-create) starts with the suggested categories, named in the language of the
  person creating it (`create-admin`: its `--locale`, else `ASSETBOARD_DEFAULT_LOCALE`). Existing
  workspaces are unchanged; one without any category still offers **Add suggested categories**.
  No setting or migration.

### Unreleased: every invitation needs an email address (pre-release A)

- Owners must now enter the invitee's email address for every invitation, not only for owner
  invitations. Links created earlier without an address keep working, for any account, until
  they expire (30 days at most), are used or are revoked; the members page marks them "Anyone
  with the link". No setting or migration.

### Unreleased: new look and sign-in messages (0.2 polish)

- **New colours.** The interface uses neutral greys with a blue primary colour, in both the
  light and the dark theme; the green brand colour is gone. An orange accent colour is defined
  but reserved for future highlights. Dropdowns have more room around their arrow. Theme
  choices (saved and per device) are kept. No setting or migration.
- **Separate sign-in messages.** A wrong email or password now says "The email or password is
  not correct."; only a throttled attempt says "Too many attempts. Try again in N minutes." The
  response is still `401`, now with a `Retry-After` header when throttled, so fail2ban or proxy
  rules that count 401s on `POST /login` keep working. Rules that match the old page text ("or
  there were too many attempts") need updating.
- **Sign-in counting changed.** The per-email sign-in count covers failed attempts only,
  within a window equal to `ASSETBOARD_AUTH_IP_WINDOW_MINUTES` (60 by default), and is never
  reset by the account owner. A successful sign-in takes back only the attempt it reserved,
  so routine sign-ins on several devices no longer use up the budget; after
  `ASSETBOARD_AUTH_ACCOUNT_FREE_FAILURES` (5) failures in the window the next failure starts
  a short pause. The response stays uniform, so the bucket reveals nothing about which
  accounts exist. Wrong passwords on password change and confirmation pages have their own
  per-user count and never block sign-in. Existing counters carry over; no migration
  ([ADR-0012](adr/0012-local-authentication.md), amendments of 2026-10-17 and 2026-11-20).

### Unreleased: navigation restructure (F2.7)

- **Home, Month, Transactions, History.** `/` is now a dashboard of the current month (flow bar,
  expense and income donuts, upcoming items). The month page `/m/YYYY-MM` is a summary; entries
  are made on `/transactions/YYYY-MM`. The cross-month search and CSV export moved from
  `/transactions` to `/history` (`/history/export.csv`). Old links redirect: a filtered
  `/transactions?...` (302), `/transactions/export.csv` (301), the bulk recategorize posts
  (308) and `/m/YYYY-MM?category=...` (302). Scripts that download the export should use the
  new address. No migration, no new setting. See [docs/months.md](months.md).

### Unreleased: transactions, data layer (F2.2 part A)

- The migration adds the `transactions` table and changes no existing data. No new setting. The
  month page does not show transactions yet (part B). Once a workspace has a transaction, its
  base currency can no longer change; see [docs/workspace-settings.md](workspace-settings.md).

### Unreleased: month pages (F2.5)

- **Month pages** at "Month" in the main navigation (`/m`, `/m/YYYY-MM`); see
  [docs/months.md](months.md). The migration adds the `month_states` table and changes no
  existing data. No new setting. "Today" follows each workspace's time zone setting.

### Unreleased: categories (F2.1)

- **Categories page** at "Categories" in the account menu (in the main navigation before the
  2026-10-24 UI polish); see
  [docs/categories.md](categories.md). The migration adds the `categories` table and changes no
  existing data. No new setting.

### Minimum password length 8

- **Passwords need at least 8 characters**, down from 10. Existing passwords keep working; the
  rule applies when a password is set or changed. Common passwords are still refused.

### Upgrading from 0.1.0 to 0.2.0

- **`ASSETBOARD_TRUSTED_PROXIES` empty now trusts no proxy.** 0.1.0 trusted forwarded headers
  from `127.0.0.1` when the setting was empty. If your reverse proxy runs on the same host and
  connects over loopback, set `ASSETBOARD_TRUSTED_PROXIES=127.0.0.1`; otherwise set it to the
  proxy's address or network. Without it, every visitor shares the proxy's address for sign-in
  throttling.
- **0.1.0 had no accounts.** 0.2.0 adds sign-in, workspaces, invitations, OIDC and proxy
  sign-in, account administration and the audit log; the sections below describe each part.
- **Back up first.** Stop the app and copy `<DATA_DIR>/assetboard.db`, together with any
  `assetboard.db-wal` and `assetboard.db-shm` beside it (copying the whole data directory is
  simplest). See [Backups](#backups).
- **Migrations run on the first start.** `ASSETBOARD_AUTO_MIGRATE` is `true` by default (and in
  `compose.example.yaml`). `/readyz` returns `{"status":"ok","database":"ready"}` once they
  have applied. 0.2.0 logs nothing for them; later versions log one line,
  `database migrations applied at startup: <from> -> <to>`.
- **Do not downgrade.** 0.1.0 cannot use the upgraded database. To go back, stop 0.2.0 and
  restore the backup instead.
- **The first visit redirects to `/setup`.** Use the setup token from the log, or run
  `assetboard create-admin`, to create the first administrator.
- **Start the app with `assetboard serve`** (as the image does). Uvicorn's own access log is off;
  the app's `request_complete` log line records every request (see the 0.2.0 notes below).
- **No new setting is required.** Every setting added in 0.2.0 has a default; see
  [Environment variables](#environment-variables).

### Audit log

- **Audit log pages** at "Audit log: workspace" (workspace owners) and "Audit log: instance"
  (instance administrators); see [docs/accounts.md](accounts.md#audit-log). No migration.

### Account administration and temporary passwords

- **Account administration** at "Users" (instance administrators): activate, deactivate,
  promote and demote accounts, each confirmed with the administrator's password. Deactivating
  ends every session of that account.
- **Create accounts with a temporary password** (not under `ASSETBOARD_OIDC_ONLY`). The
  migration adds `users.must_change_password` (false for existing accounts); such accounts can
  only change their password after signing in with it. See [docs/accounts.md](accounts.md).

### Profile, language and confirming changes

- **Language follows the browser.** The migration makes `users.locale` optional and clears it
  for every existing account, which keeps today's behaviour (the browser's language). Set a
  language on the profile page to pin one. New accounts also start without one; the workspace
  keeps its own language.
- **Signing out other devices asks for confirmation**: the password, or for accounts without
  one a sign-in from the last 10 minutes ([docs/accounts.md](accounts.md)).
- **Migrations on SQLite** now run with foreign-key enforcement off and verify all references
  before committing (the locale change rebuilds the `users` table).
- **Stricter display names.** Setup, registration, invitation sign-up and the profile now refuse
  names with control or invisible characters: tabs and newlines inside a name, and zero-width
  characters such as ZWNJ and ZWJ (which some Persian and emoji names use), and characters the
  Unicode data does not know yet. Existing names are unchanged; names from an identity provider
  are cleaned, or fall back to the email's local part.

### F1.4: reverse-proxy header authentication (part 2)

- **Proxy sign-in works** with `ASSETBOARD_PROXY_AUTH_ENABLED=true`: read
  [docs/auth/proxy-auth.md](auth/proxy-auth.md), including its test steps, before turning it on.
  Nothing changes while it is off; every `/auth/proxy*` URL answers 404.
- **The account-linking page** (`/login/link`) no longer names the OIDC provider, and its
  "Start over" link goes to the sign-in page.

### F1.4: reverse-proxy header authentication (part 1)

- **Forwarded headers are applied inside the app.** `assetboard serve` now runs uvicorn with
  its own forwarded-header handling off and applies `X-Forwarded-For` and `X-Forwarded-Proto`
  from `ASSETBOARD_TRUSTED_PROXIES` itself, with uvicorn's same code, so client addresses and
  the scheme are unchanged. Run the app with `assetboard serve` (as the image does); starting
  `uvicorn` directly applies uvicorn's own defaults instead.
- **The migration** widens the allowed `user_sessions.auth_method` values to include `proxy`.
  Downgrading deletes proxy sessions.
- **New settings** `ASSETBOARD_PROXY_AUTH_*` are off by default. With
  `PROXY_AUTH_ENABLED=true` the app refuses to start without both header names, or with
  `TRUSTED_PROXIES` empty, wider than IPv4 /24 or IPv6 /64, or covering IPv4-mapped IPv6
  addresses.

### F1.3: OIDC sign-in

- **Nothing changes until `ASSETBOARD_OIDC_ISSUER` is set.** The migration adds the
  `external_identities` table and a `user_sessions.auth_method` column; existing sessions are
  recorded as password sign-ins.
- **New runtime dependencies:** Authlib and joserfc (with cryptography). With OIDC on, the
  container needs outbound HTTPS access to the provider; a private CA is trusted through
  `SSL_CERT_FILE` (see [docs/auth/oidc.md](auth/oidc.md)).
- **Settings that refuse to start:** `OIDC_ONLY` without `OIDC_ISSUER`, `OIDC_ONLY` with
  `ALLOW_REGISTRATION` (removed since pre-release B), and OIDC without an explicit `BASE_URL` (or with an `http://` issuer or
  `BASE_URL` outside `ENV=dev`).
- **Before turning on `OIDC_ONLY`**, sign in once as an administrator through the provider, or
  set `ASSETBOARD_ALLOW_LOCAL_ADMIN_LOGIN=true` to keep `/login/local`.
- **Reverse-proxy logs record the callback query.** `/auth/oidc/callback?code=…&state=…` carries
  a one-time authorization code. It is useless without the browser's flow cookie and the PKCE
  verifier and expires within minutes, but exclude `/auth/oidc/` query strings from proxy logs
  if you can.

### F1.2: workspaces and invitations

- **Uvicorn's access log is off.** `assetboard serve` no longer prints uvicorn's access lines
  (`"GET /path HTTP/1.1" 200`): they show full URLs, and invitation links carry a token in the
  path and in `/login?next=…`. The application's own `request_complete` log line still records
  every request, with invitation tokens replaced by `[redacted]` and without query strings.
  There is no setting to turn the access log back on. If you parse access lines, switch to
  `request_complete`.
- **Reverse-proxy logs may still record invitation tokens.** A token can appear in the
  `/invite/<token>` path and in the query of `/login?next=%2Finvite%2F<token>`. Excluding `/invite/`
  from the proxy's access log is not enough: also exclude or strip query strings for `/login`
  and `/register`, and the `Referer` field if your log format records it (form submissions and
  links from these pages send a `Referer` to the app itself; their static files do not), or
  restrict who can read the proxy log. Invitations are
  single-use and expire, which limits the damage of a leaked token.

### F1.1: local accounts

- **`ASSETBOARD_TRUSTED_PROXIES` empty now trusts no proxy.** Earlier versions trusted forwarded
  headers from `127.0.0.1` when the setting was empty. If your reverse proxy runs on the same host
  and connects over loopback, set `ASSETBOARD_TRUSTED_PROXIES=127.0.0.1`; otherwise set it to the
  proxy's address or network.
- **First run needs setup.** After upgrading an existing instance, the app redirects to `/setup`
  until an administrator exists. Use the setup token from the log, or run
  `assetboard create-admin`.
