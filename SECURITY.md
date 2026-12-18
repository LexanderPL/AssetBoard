# Security policy

## Supported versions

During pre-alpha, security fixes are made against the current default branch. There are no stable
release lines yet.

## Reporting a vulnerability

Please report suspected vulnerabilities privately through GitHub's **Report a vulnerability**
control in the repository's Security tab (GitHub Security Advisories). Do not open a public issue
for an undisclosed vulnerability. Include the affected commit or version, impact, and steps to
reproduce when safe to do so. The maintainers will coordinate a response and disclosure there.

## Security model

AssetBoard uses local accounts with Argon2id password hashes, server-side sessions, CSRF tokens on
every form, and per-account and per-address sign-in throttling; first-run setup is protected by a
one-time setup token. The design and its accepted risks are recorded in
[ADR-0012](docs/adr/0012-local-authentication.md), with the 2026-12-18 review of public
self-hosting defaults in its [amendment](docs/adr/0012-local-authentication.md#amendment-2026-12-18-account-protection-defaults-for-public-self-hosting).
Run it behind HTTPS and a correctly configured reverse proxy as described in the
[deployment profiles](docs/deployment.md#deployment-profiles) and
[reverse proxy guide](docs/deployment.md#reverse-proxies). The accepted risks listed in ADR-0012
are known limitations, not vulnerability reports.

For internet-facing deployments, the operator expectations are HTTPS with a matching
`ASSETBOARD_BASE_URL`, only the proxy's address in `ASSETBOARD_TRUSTED_PROXIES`, administrator
TOTP or provider MFA with tested recovery, and a separate instance/volume for the public demo.
None of these changes the defaults or locks out existing administrators, and no external
service (SMTP, OIDC, proxy authentication, notifications or price providers) is required;
existing integrations stay optional and off unless configured, and any future breach-list or
antivirus integration must stay optional. The
[account protection decisions](docs/security-checklist.md#account-protection-decisions-for-public-self-hosting)
give the local-only and internet-facing rationale, priorities, core controls and follow-ups
for every known gap.

The current OWASP ASVS 4.0.3 Level 1 self-assessment, including every known gap and its
follow-up, is in [docs/security-checklist.md](docs/security-checklist.md).
