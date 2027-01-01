# Your account

The profile page (`/account`, "Profile" in the account menu) holds your details, your sidebar,
your language and theme, and the ways you sign in. Password changes, signing out other devices
and two-factor authentication are on "Account security".

Screenshots: [desktop light](assets/screenshots/desktop/light/account.jpg) ·
[desktop dark](assets/screenshots/desktop/dark/account.jpg) ·
[phone light](assets/screenshots/phone/light/account.jpg) ·
[phone dark](assets/screenshots/phone/dark/account.jpg). See the [gallery](screenshots.md#account).

## Signing in

- A wrong email or password shows "The email or password is not correct." The page never says
  whether an account exists.
- By default, 5 failed sign-in attempts for an email per hour are free (and 20 failed
  attempts from one network address); the next failure starts a pause, and attempts during it
  say "Too many attempts. Try again in N minutes." The pause starts at 1 minute and doubles
  with each further failure, up to 15 minutes. A successful sign-in never uses up the budget:
  it takes back only its own attempt. Earlier failures for that email still count until the
  hour is over, so a burst of wrong passwords can still pause sign-in until it expires.
  Your administrator can change these limits.
- Wrong passwords when changing your password or confirming a change are counted separately
  (5 free, then the same pause); they never block signing in, and a correct password clears
  them.

## Creating an account and forgotten passwords

These need email, which your administrator sets up ([Email](deployment.md#email)).

- **Reset password** opens a confirmation for another account. After confirming, the
  administrator receives a temporary password on that page once and shares it with the
  account holder. The reset ends all existing sessions and invalidates password reset links.
  The next password sign-in requires setting a new password. Use the password page for your
  own account. In `ASSETBOARD_OIDC_ONLY` mode, the action is available only for accounts that
  already have a password.
- **Create an account** (on the sign-in page, when an instance administrator turned open
  registration on): enter your email address. The page always says "Check your inbox", whether
  or not the address can be registered. The email holds a link, valid for 24 hours and usable
  once, where you choose your display name, password and workspace name; the account and its
  workspace are created only then, and you are signed in. If the address already has an
  account, the email says so instead and links to sign-in and to "Forgot your password?".
  Nothing arrived? Check your spam folder, or ask again a little later.
- **Forgot your password?** (on the sign-in page): enter your email address. The page always
  gives the same answer. If your account has a password, the email holds a link, valid for
  60 minutes and usable once, to choose a new one; doing so signs out every device signed in to
  your account, and you then sign in with the new password. It does not remove two-factor
  authentication: you still need your authenticator or a recovery code. If your account signs in through
  an identity provider or a proxy, the email says there is no password to reset.
- At most 3 such emails are sent to one address per hour; further requests get the same answer
  but no email. Changing your password, or an administrator deactivating the account, makes
  every reset link sent earlier stop working.

## Two-factor authentication

Use **Manage two-factor authentication** in the **Two-factor authentication** section of
**Account security**. Confirm your password, scan the QR code
with an authenticator app (or enter its manual key), then enter a six-digit code within ten
minutes. Nothing is enabled until that code succeeds. Enrollment ends other password sessions.
Save the ten recovery codes shown on completion: this is the only time they are displayed.
Each code can replace the authenticator code for one sign-in. Store them separately from your
password. The enrollment code has already been used; wait for the next code before signing in
on another device.

After enrollment, enter your email and password on the first sign-in page. If two-factor
authentication is enabled, the next page asks for a code from your authenticator app or a
recovery code. A wrong code says "The code is not correct." and you can
try again on the same page, up to five times within five minutes; after that, or once five
minutes have passed, you return to the first page with "Your sign-in has expired" and enter your
password again. "Start over" on the code page also takes you back. Code attempts use the same
sign-in throttle as incorrect passwords. The emergency local administrator login uses the same
two steps.
When linking a new identity provider or proxy identity by email during sign-in, enter the code
alongside the existing account's password too. Already-linked external sign-ins rely on their
provider's MFA instead. Accounts without passwords configure MFA at their identity provider.

Workspace owners can select **Require two-factor authentication for password-based access to
this workspace** in workspace settings. It applies to every member, including owners, and to
existing password sessions immediately. To avoid locking yourself out, an owner signed in with a
password must first enable two-factor authentication and sign in with it before turning this on. A member without verified enrollment is sent to the
security page before accessing workspace data. They can still manage their account, enroll,
sign out, or switch to an unrelated workspace. Other workspaces and OIDC/proxy sessions are
unaffected.

Disabling on the same security page requires your password and a current authenticator code or
an unused recovery code; it removes the authenticator and all recovery codes, and signs out other password sessions. A workspace requiring MFA stays protected
and will ask you to enroll again. To replace a lost authenticator, sign in with a recovery code,
disable, then enroll the replacement. You can also generate a replacement set of recovery codes
on the security page; confirm your password and enter your current authenticator code or an
unused recovery code. This immediately invalidates every previous recovery code, and the new
codes are shown only once. Recovery codes are shown in groups such as `1a2b-3c4d-…`; you can
type them with or without the dashes.

If you lose your authenticator and every recovery code, contact an instance administrator. In
**Users**, the administrator can reset your two-factor authentication after confirming their own
account. This removes your authenticator and recovery codes and ends all your sessions. You can
then sign in with your password and enroll again; a workspace that requires two-factor
authentication remains inaccessible until you do. Administrators cannot use this action on
their own account; use the account security page instead. An operator with shell access can
also run `assetboard reset-mfa <email>` (see [administrator commands](deployment.md#administrator-commands)).
A CLI password reset does not remove your second factor.

## Account protection, MFA and recovery decisions

TOTP and email remain optional, and the defaults do not lock out existing accounts. The
[account protection decisions](security-checklist.md#account-protection-decisions-for-public-self-hosting)
record what is accepted for local-only deployments and what is recommended for internet-facing
ones; [Deployment profiles](deployment.md#deployment-profiles) is the operator summary.

- **TOTP is optional and recommended for administrators.** Any account with a password can
  enroll TOTP from **Account security**, and a workspace owner can require it for
  password-based access to that workspace. Instance-administrator pages do not force MFA by
  default, and no existing account is forced to enroll. Enable TOTP for every instance
  administrator, especially on an internet-facing deployment, and use the identity provider's
  MFA where sign-in goes through OIDC or a reverse proxy (local TOTP covers password sessions
  only). An opt-in instance-wide administrator requirement with an enrollment grace period is
  a post-1.0 follow-up; it must keep break-glass recovery and never lock out an existing
  administrator.
- **Recovery paths stay available without email.** Save the ten recovery codes shown at
  enrollment; each replaces an authenticator code once. If the authenticator and every
  recovery code are lost, another instance administrator can reset the factor in **Users**
  after confirming their own account, or an operator with shell access can run
  `assetboard reset-mfa <email>`. The user signs in with their password and enrolls again;
  password access to a workspace that requires two-factor authentication stays blocked until
  they do.
  `assetboard reset-password <email>` sets a new password and ends every session but does not
  remove TOTP, while `assetboard create-admin` adds a break-glass administrator without
  modifying existing users. With `ASSETBOARD_OIDC_ONLY`, local password sign-in (including
  `/login/local`) stays hidden unless `ASSETBOARD_ALLOW_LOCAL_ADMIN_LOGIN` is enabled.
  Back up `secret_key` (or `ASSETBOARD_SECRET_KEY`) with the database: replacing it makes
  stored authenticator secrets unreadable, though recovery codes still work until used or
  reset.
- **Account-change email is not sent yet.** Password resets, MFA changes and identity-link
  changes are audited in the instance audit log, but no outbound email notice is sent when
  they happen. Self-service "Forgot your password?" and open registration need SMTP; an
  administrator resetting MFA in **Users** and the CLI recovery commands
  (`assetboard reset-password <email>`, `assetboard reset-mfa <email>`,
  `assetboard create-admin`) work without email. Optional account-change notices
  are a follow-up and would only send when SMTP is already configured. An unused temporary
  password from **Create an account** is random, shown once and must be changed at first
  sign-in; it has no timer expiry yet (tracked in the [decision matrix](security-checklist.md#account-protection-decisions-for-public-self-hosting)).

## Details, language, theme, planning and sidebar

- **Display name**: 1 to 120 characters, no control or invisible characters.
- **Language**: "Browser language" (the default) follows your browser's language setting;
  English or Polish pins that language on every device.
- **Theme**: the saved theme applies on every device. The dark-mode button in the menu changes
  the theme on one device only; "Use the saved theme on this device" undoes that.
- **Highlight large transactions** (on by default): tints genuinely large entries on the
  Transactions page, red for expenses and green for income. A month needs at least three
  entries of the same kind and currency; only amounts at least twice their median can be
  tinted (see [Transactions](transactions.md#larger-entries-stand-out)).
- **Birth year** (optional) and **Life expectancy** (50–120, default 90): used by age-based
  investment risk targets (see [Investments](investments.md#risk-balance)) and by the FIRE
  projection. Leave the birth year empty to disable age-based targets for yourself.
- **Sidebar** (the Sidebar panel): choose which pages appear in the main sidebar and in which
  order. The arrow buttons reorder the list in place; press **Save sidebar** (next to **Reset
  to default**) to apply the order and visibility, and only then does the page reload. "Reset
  to default" restores the canonical order with every page shown. The choice belongs to your
  account, so it follows you across workspaces; Home always stays first and shown. Hiding a
  page only removes its link: the page
  remains reachable by its address, and it is not a permission change. A page whose feature the
  workspace has not enabled, such as Taxes, stays hidden there whatever your choice; its pages
  and forms answer 404 while the feature is off, and the legacy calculator URL redirects to the
  Taxes page, which then answers 404. Without JavaScript, moving a page saves the new
  order immediately.

## Sign-in methods

The profile lists the identity providers (OIDC) and the proxy sign-in linked to your account.

- **Link your identity provider**: choose "Link <provider>", confirm, and sign in at the
  provider. You come back to the profile; nothing else about your session changes. The profile
  does not link a second account of a provider that is already linked: remove the old link
  first. (Linking by email at sign-in can still add one; the list shows every linked account
  and each can be removed.)
- **Link the proxy sign-in**: shown when you browse through a reverse proxy that signs you in
  (see [docs/auth/proxy-auth.md](auth/proxy-auth.md)) and that proxy user is not linked yet.
- **Remove a method**: allowed only if another way to sign in remains: a password the current
  settings allow, your identity provider, or the proxy. Removing an identity provider also
  signs out the other devices that signed in with it.

## Confirming changes

Linking, removing a sign-in method and signing out other devices ask for confirmation:

- **With a password**, you enter it. Wrong passwords are counted (separately from sign-in);
  after too many, the page says how many minutes to wait.
- **Without a password** (your account was created through an identity provider or the proxy),
  a sign-in from the last 10 minutes confirms it. After that, the page says "sign in again":
  - with an identity provider: sign out, then "Continue with <provider>" on the sign-in page;
  - through a proxy: sign out, then open any page; the proxy signs you in again.

  You then have 10 minutes for the change. For linking an identity provider, the 10 minutes
  are for starting the link; finishing the sign-in at the provider may take up to 10 more
  minutes. This is weaker than a password: anyone holding your signed-in browser during those
  minutes could make the change.

## Managing accounts (instance administrators)

"Users" in the account menu lists every account with its sign-in methods (password, identity
provider, proxy), its status and its last sign-in. Each change has its own confirmation page
and is confirmed like a profile change: your password, or a sign-in from the last 10 minutes
if your account has none.

- **Deactivate**: the person can no longer sign in, and every session of the account ends at
  once (password, identity provider and proxy sessions alike). **Activate** undoes it.
  Deactivating the only owner of a workspace leaves that workspace without an active owner
  until the account is activated again. The confirmation names each affected workspace.
- **Delete account** (only for a deactivated account): permanently removes the account, its
  workspace memberships, sessions, linked sign-in methods, two-factor authentication, reset
  links, notification preferences, delivery records, price alerts and dashboard preferences. Audit log entries are kept; the
  account then shows as "Deleted user" in the instance log. An account that is the only owner
  of a workspace cannot be deleted until another member there is made an owner; the confirmation
  page lists the blocking workspaces. You cannot delete your own account or the demo account.
  When the acting administrator has two-factor authentication enabled, deleting also asks for a
  current authenticator or recovery code. This cannot be undone.
- **Make administrator / Remove administrator**: instance administrators manage every account.
  With `ASSETBOARD_OIDC_ADMIN_GROUP` set, the provider's group decides again at each OIDC
  sign-in of that person ([docs/auth/oidc.md](auth/oidc.md#administrators-from-a-group)), so a
  change made here lasts only until then; the Users page says so and marks those accounts
  "(from the identity provider)". Deactivation does not depend on the group: a deactivated
  account stays deactivated whatever the provider says.
- You cannot deactivate yourself or remove your own administrator role, and the last active
  administrator always stays.
- **Create an account** (not under `ASSETBOARD_OIDC_ONLY`): enter an email and a display name.
  A temporary password is generated and shown **once**, on the page that confirms the account;
  it is not stored in readable form, logged or sent anywhere. Give it to the person. At the
  first sign-in they can only change it (or sign out) until they choose a new password, which
  must differ from the temporary one. An unused temporary password stays valid until it is
  used or the account is deactivated. The new account has no workspace: it sees "Your account
  is not a member of any workspace" until a workspace owner invites it, or until it creates
  its own (see below).

## Creating a workspace

Any signed-in account can create a workspace and becomes its owner, unless an instance
administrator has turned this off. "Create workspace" appears on the "No workspace" page, and
"New workspace" in the account menu (top right) and on the workspace settings page. The form asks
for the same details as first-run setup: a name (your display name unless you change it), country,
base currency, time zone and language. The country fills the base currency with that country's
currency, and your browser's time zone is suggested; change either before you create the
workspace. The new workspace starts with the suggested categories in your language
([categories](categories.md#suggested-categories)), and you switch to it straight away. Its log
records "Workspace created".

**Instance settings** (instance administrators, "Instance settings" in the account menu or on
the Users page): "Who can create workspaces" is "Every signed-in user" (the default) or "Only
instance administrators". Instance administrators can always create workspaces. The setting
does not affect open registration or accounts created at the
first sign-in through an identity provider or a proxy (`ASSETBOARD_OIDC_AUTO_CREATE`,
`ASSETBOARD_PROXY_AUTH_AUTO_CREATE`): those keep creating their own workspace. A change is
confirmed like the other administrator actions and appears in the instance audit log
("Instance settings changed").

"Open registration" (Instance settings, off by default) lets anyone create an account with an
email address they confirm through a link (see above); each such account gets its own
workspace. It can be turned on only when email is set up and password sign-in is not turned off
(`ASSETBOARD_OIDC_ONLY`); the page says why when it cannot. Accounts from invitations, identity
providers, the proxy or an administrator do not depend on it.

"Check for updates" (Instance settings, off by default): once a day, ask GitHub for the latest
release of AssetBoard. Nothing else is sent: no instance address, version, account or workspace
data, no cookies (GitHub does see the server's IP address). While it is on, instance
administrators see "Update available: X.Y.Z" under the version at the bottom of the sidebar
when a newer release exists, linking to its release page. Turning it off stops the checks and
forgets the last result. See [ADR-0023](adr/0023-opt-in-update-check.md).

## The account menu

The account menu opens from your name or avatar at the top right. **Workspaces** shows the
current workspace with a check mark and lets you switch or create another when available.
**Personal** contains Notifications, Profile, and Account security. Notifications show your
preferences for the current workspace. Account security links to your API tokens for that workspace.

**Current workspace** contains Categories, Export and import for editors and owners, Workspace
settings for owners, and Leave workspace when available. Owners can manage members and open the
workspace audit log from Workspace settings. Instance admins have **Instance administration**
with Instance settings and Users. The instance audit log is linked from Instance settings.
**Sign out** sits at the bottom. Escape closes the menu and returns focus to the avatar.


## Audit log

The audit log lists who did what and when (in UTC, to the second), newest first, in pages of
50. Each log is linked from its settings page. The address `/audit` on its own opens the
workspace log for the owner of the current workspace, otherwise the instance log for an
instance administrator.

- **Workspace** ("Audit log: workspace", for the owner of the current workspace): that
  workspace's events: setup, member role changes and removals, invitations, settings. Each row
  shows who acted and which member it is about, by display name only ("Former member" if that
  account no longer exists).
- **Instance** ("Audit log: instance", for instance administrators): sign-ins and sign-outs,
  failed and refused sign-ins, linked and removed sign-in methods, password changes and account
  administration. Each row also shows the account it is about, the acting account's email and
  the network (an IPv4 /24 or IPv6 /48 prefix, never the full address). An account that was
  deleted shows as "Deleted user"; its earlier events stay in the log. It never shows any
  workspace's events: those are only in that workspace's log.

Filters: the kind of event and a date range in UTC (both days included). In the instance log,
"History" next to an account on the Users page shows only the events about that account.
Details are shown only for known events and known fields: reasons, methods, roles and counts.
Names are shown as they are now, not as they were when the event happened. Identity-provider
subjects, tokens and the email addresses a provider reported are never recorded, so they never
appear.
