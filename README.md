# AssetBoard

**Status: stable.** AssetBoard is a self-hosted personal-finance web app for tracking monthly
income and expenses, comparing planned with actual spending, and planning net worth, investments,
loans, and financial independence. It aims to give homelab users a private, user-controlled
alternative to spreadsheets and hosted finance services.

**What works today:** local, OIDC and reverse-proxy sign-in with workspaces and roles; categories,
monthly planned-vs-actual budgets, transactions, search, bulk actions and CSV export; recurring
items, variable income, work logs, tax rules and reminders; workspace archive export, import,
restore and merge; net worth, investments with price providers, loans and mortgages, and the FIRE
planner; a configurable Home dashboard, reports including net-worth and portfolio history, an
installable web app and English/Polish UI; scheduled SQLite backups and restore; and a
deterministic demo workspace.

[AssetBoard 1.0.0](https://github.com/LexanderPL/AssetBoard/releases/tag/v1.0.0) is the
first stable release. Back up your data before upgrading and read the
[upgrade instructions](docs/deployment.md#upgrading-to-100). The
[release checklist](docs/release-checklist.md#execution-record) records the verification results.

See [REST API v1](docs/api.md) for token-based integrations.

## Demo, backups and limitations

- **Try the demo:** [Demo workspace](docs/demo-mode.md) documents the deterministic sample dataset,
  the `assetboard demo-seed` command and the operator-enabled shared public demo mode (off by
  default, writable by visitors, reset daily; never enable it on an instance holding real data).
  [Screenshots](docs/screenshots.md) shows every main page from the same dataset.
- **Back up before upgrading:** [Backups and restore](docs/backup.md) covers scheduled SQLite
  backups, retention, restoring the database and `secret_key`, volume snapshots and off-site
  copies. See [Upgrading](docs/deployment.md#upgrading) for version notes.
- **Known limitations:** the [security checklist's known gaps](docs/security-checklist.md#genuine-gaps-and-follow-ups),
  the [post-1.0 backlog](docs/specs/backlog-post-1.0.md) and the
  [non-goals](docs/specs/00-overview.md#6-non-goals-v1) list accepted risks and deferred work.
  Current scope limits include SQLite only, one app process/worker, ledger entries in the
  workspace base currency only (multi-currency ledger entry is future work), no bank sync,
  account reconciliation, split transactions, generic bank-CSV mapping or trash view, and
  optional integrations (SMTP, OIDC, notifications, price providers, update check) that stay off
  unless you configure them. Before exposing an instance beyond your machine, follow the
  [deployment profiles](docs/deployment.md#deployment-profiles) and the
  [account protection decisions](docs/security-checklist.md#account-protection-decisions-for-public-self-hosting):
  HTTPS, a single trusted proxy, administrator MFA/recovery, and a separate instance for the
  public demo.

## Quick start

Docker Compose is the recommended way to run AssetBoard, not the only one: the
[install guides](docs/install/README.md) also cover a native install with systemd on Debian or
Ubuntu, a Proxmox LXC container and rootless Podman. With Docker Engine and Docker Compose v2:

```bash
docker compose -f compose.example.yaml up -d --build
```

Open <http://localhost:8000> and complete first-run setup. The setup form asks for a one-time
setup token, which the container prints once in its log at startup
(`docker compose -f compose.example.yaml logs assetboard | grep "setup token"`), unless you set
`ASSETBOARD_SETUP_TOKEN`. You can also create the administrator from the command line with
`docker compose -f compose.example.yaml exec assetboard assetboard create-admin`. Compose stores the
database and generated secret in a named volume. See the [deployment guide](docs/deployment.md) for
reverse proxies (recommended before exposing the app beyond your machine), bind mounts, image
publishing, and the complete environment-variable reference. The
[security checklist](docs/security-checklist.md) records the ASVS Level 1 review and the known
gaps; before exposing an instance beyond your machine, choose a
[deployment profile](docs/deployment.md#deployment-profiles) and review the
[account protection decisions](docs/security-checklist.md#account-protection-decisions-for-public-self-hosting)
for HTTPS, trusted proxies, administrator MFA/recovery and keeping the public demo separate.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ASSETBOARD_BASE_URL` | `http://localhost:8000` | Public URL used by the app |
| `ASSETBOARD_DEFAULT_LOCALE` | `en` | Default UI language |
| `ASSETBOARD_DEFAULT_CURRENCY` | `EUR` | Default currency |
| `ASSETBOARD_LOG_FORMAT` | `json` in Compose | `text` or `json` logs |
| `ASSETBOARD_TRUSTED_PROXIES` | empty | Proxy IPs/CIDRs allowed to supply forwarded headers; empty trusts no proxy |
| `ASSETBOARD_BIND_ADDRESS` | `127.0.0.1` | Compose-only host interface |
| `ASSETBOARD_HOST_PORT` | `8000` | Compose-only host port |

The full configuration table, including application defaults, is in the
[deployment guide](docs/deployment.md#environment-variables).

## Screenshots

| Home | Month | FIRE |
| --- | --- | --- |
| ![Home dashboard](docs/assets/screenshots/desktop/light/home.jpg) | ![Month summary](docs/assets/screenshots/desktop/light/month.jpg) | ![FIRE plan](docs/assets/screenshots/desktop/light/fire.jpg) |

The [screenshot gallery](docs/screenshots.md) has every main page in light and dark mode on
desktop and phone. The images come from the deterministic demo dataset; the
[capture script](scripts/capture_screenshots.py) regenerates them.

## Development

```bash
make setup
make dev
make check
```

`make dev` builds local CSS, compiles translations, and starts the reload-enabled server at
`http://127.0.0.1:8000`. See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow and checks, and
[docs/architecture.md](docs/architecture.md) for the layers and how workspace data is isolated.

## Documentation

**Install and operate**

- [Install guides](docs/install/README.md): Docker Compose, native systemd, Proxmox LXC and rootless Podman.
- [Deployment guide](docs/deployment.md): the complete environment reference, first run, reverse proxies, backups and upgrading.
- [Deployment profiles](docs/deployment.md#deployment-profiles) and [account protection decisions](docs/security-checklist.md#account-protection-decisions-for-public-self-hosting): local-only vs internet-facing controls, administrator MFA/recovery and public-demo separation.
- [First run and sign-in](docs/deployment.md#first-run-and-sign-in): the setup token and the first administrator.
- [Reverse proxies](docs/deployment.md#reverse-proxies): nginx, Caddy and Traefik examples, TLS, trusted proxies and body limits.
- [OIDC sign-in](docs/auth/oidc.md) and [proxy authentication](docs/auth/proxy-auth.md): SSO and header-based sign-in.
- [Notifications](docs/deployment.md#notifications): email reminders and price alerts; [price providers](docs/investments.md#price-providers): NBP, ECB, CoinGecko, EODHD and GoldAPI.io.
- [Backups and restore](docs/backup.md) and [Upgrading](docs/deployment.md#upgrading).
- [Troubleshooting](docs/troubleshooting.md): start with the log and health endpoints for each symptom.

## User guides

- [Install on your phone](docs/install-on-your-phone.md): add AssetBoard to an Android or iOS home screen (HTTPS required).
- [Home dashboard](docs/dashboard.md): the widget catalogue, defaults and how to customise Home.
- [Your account](docs/accounts.md): profile, sign-in methods and the audit log.
- [Categories](docs/categories.md): expense and income categories, savings and transfers.
- [Months](docs/months.md): moving between months, closing and reopening a month.
- [Import and export](docs/import-export.md): downloading, restoring and merging workspace archives; importing CSV files and converting a spreadsheet.
- [Archive format](docs/archive-format.md): the files and columns of the workspace archive and of importable CSV files.
- [Transactions](docs/transactions.md): entering, editing and deleting expenses and income; searching, CSV export and changing the category of many entries.
- [Reports](docs/reports.md): income against expenses and savings per month or year, the savings-rate trend including a 12-month rolling rate, spending by category over time with a top-8/Other stack, a heat-shaded category × month year overview, 3/12-month category trends, a year-by-year income/expense comparison, planned-vs-actual accuracy, and net-worth/portfolio history, all under the shared year, granularity and currency filters.
- [Net worth](docs/net-worth.md): assets and liabilities, categories, values and value history.
- [Investments](docs/investments.md): asset classes, instruments, allocation weights and price providers.
- [Loans](docs/loans.md): mortgage and loan terms, rates, costs, overpayments and reference rates.
- [FIRE planner](docs/fire.md): independence scenarios, assumptions, contribution overrides and events.
- [Backups and restore](docs/backup.md): scheduled copies, retention, restore checks, volume snapshots and off-site advice.
- [Workspace settings](docs/workspace-settings.md): name, base currency, time zone and formats.
- [Demo workspace](docs/demo-mode.md): the deterministic sample data, the `demo-seed` command and public demo mode.
- [Screenshots](docs/screenshots.md): every main page in light/dark mode on desktop and phone.

## Roadmap

See the [milestone roadmap](docs/specs/00-overview.md#5-roadmap-and-dependencies) and feature
specifications under `docs/specs/`.

## License

AssetBoard is licensed under the GNU Affero General Public License v3.0 or later. See [LICENSE](LICENSE).
