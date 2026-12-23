"""Account protection documentation stays accurate and cross-linked (issue #496)."""

from __future__ import annotations

import re

import yaml
from typer.testing import CliRunner

from assetboard import cli
from assetboard.branding import ENV_PREFIX
from assetboard.config import FILE_SETTINGS, Settings
from tests.unit.doc_helpers import (
    ROOT,
    documented_commands,
    documented_env_names,
    link_errors,
    root_doc_link_errors,
)

MARKDOWN_DOCS = (
    "README.md",
    "SECURITY.md",
    "docs/security-checklist.md",
    "docs/specs/backlog-post-1.0.md",
    "docs/adr/0012-local-authentication.md",
    "docs/deployment.md",
    "docs/demo-mode.md",
    "docs/accounts.md",
    "docs/auth/oidc.md",
    "docs/auth/proxy-auth.md",
    "docs/install/README.md",
    "docs/install/docker.md",
    "docs/install/native.md",
    "docs/install/podman.md",
    "docs/install/proxmox-lxc.md",
    "docs/troubleshooting.md",
)
EXAMPLE_FILES = ("compose.example.yaml", "deploy/assetboard.env.example")
CHANGED_DOCS = MARKDOWN_DOCS + EXAMPLE_FILES
COMPOSE_ONLY = {
    "ASSETBOARD_BIND_ADDRESS",
    "ASSETBOARD_HOST_PORT",
    "ASSETBOARD_IMAGE",
}
RETIRED_ENV = "ASSETBOARD_ALLOW_REGISTRATION"
TEST_ONLY_ENV = {"ASSETBOARD_RUN_BROWSER_TESTS"}
GAP_IDS = (
    "2.1.1",
    "2.1.2",
    "2.1.7",
    "2.1.8",
    "2.1.12",
    "2.2.3",
    "2.3.1",
    "2.5.5",
    "4.3.1",
    "5.2.6",
    "7.1.1",
    "8.3.1",
    "12.4.2",
    "12.6.1",
    "14.4.5",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _section(document: str, heading: str) -> str:
    return document.split(heading, maxsplit=1)[1].split("\n## ", maxsplit=1)[0]


def test_every_changed_markdown_document_has_no_broken_local_links_or_anchors() -> None:
    errors = [error for relative in MARKDOWN_DOCS for error in link_errors(ROOT / relative)]
    assert errors == []


def test_example_comments_only_reference_existing_docs_and_anchors() -> None:
    errors = [
        error for relative in EXAMPLE_FILES for error in root_doc_link_errors(ROOT / relative)
    ]
    assert errors == []


def test_every_setting_named_in_changed_docs_is_a_real_setting_or_file_or_compose_only() -> None:
    real = {f"{ENV_PREFIX}_{name.upper()}" for name in Settings.model_fields}
    real |= {f"{ENV_PREFIX}_{name.upper()}_FILE" for name in FILE_SETTINGS}
    real |= COMPOSE_ONLY
    for relative in CHANGED_DOCS:
        text = _read(relative)
        for line_number, line in enumerate(text.splitlines(), start=1):
            for name in documented_env_names(line):
                if name == RETIRED_ENV:
                    lowered = line.lower()
                    assert any(
                        word in lowered for word in ("removed", "no longer exists", "old")
                    ), f"{relative}:{line_number} presents retired {name} as usable"
                    continue
                if name in TEST_ONLY_ENV:
                    assert (ROOT / "tests" / "browser").is_dir(), name
                    continue
                assert name in real, f"{relative}:{line_number}: unknown setting {name}"


def test_core_account_protection_defaults_are_unchanged() -> None:
    fields = Settings.model_fields
    assert fields["base_url"].default == "http://localhost:8000"
    assert fields["trusted_proxies"].default_factory is list
    assert fields["auto_migrate"].default is True
    assert fields["setup_token"].default is None
    assert fields["smtp_host"].default is None
    assert fields["oidc_issuer"].default is None
    assert fields["oidc_only"].default is False
    assert fields["allow_local_admin_login"].default is False
    assert fields["proxy_auth_enabled"].default is False
    assert fields["demo_enabled"].default is False
    assert fields["demo_ip_limit"].default == 20
    assert fields["auth_account_free_failures"].default == 5


def test_example_files_only_gained_comments_and_keep_their_defaults() -> None:
    compose = yaml.safe_load(_read("compose.example.yaml"))
    assert set(compose["services"]) == {"assetboard"}
    environment = compose["services"]["assetboard"]["environment"]
    assert environment == {
        "ASSETBOARD_ENV": "prod",
        "ASSETBOARD_DATA_DIR": "/data",
        "ASSETBOARD_BASE_URL": "${ASSETBOARD_BASE_URL:-http://localhost:8000}",
        "ASSETBOARD_DEFAULT_LOCALE": "${ASSETBOARD_DEFAULT_LOCALE:-en}",
        "ASSETBOARD_DEFAULT_CURRENCY": "${ASSETBOARD_DEFAULT_CURRENCY:-EUR}",
        "ASSETBOARD_LOG_FORMAT": "${ASSETBOARD_LOG_FORMAT:-json}",
        "ASSETBOARD_TRUSTED_PROXIES": "${ASSETBOARD_TRUSTED_PROXIES:-}",
        "ASSETBOARD_AUTO_MIGRATE": "true",
    }
    env_example = {
        key: value
        for line in _read("deploy/assetboard.env.example").splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
        for key, _, value in [line.partition("=")]
    }
    assert env_example == {
        "ASSETBOARD_BASE_URL": "http://localhost:8000",
        "ASSETBOARD_TRUSTED_PROXIES": "127.0.0.1",
        "ASSETBOARD_DEFAULT_LOCALE": "en",
        "ASSETBOARD_DEFAULT_CURRENCY": "EUR",
        "ASSETBOARD_LOG_FORMAT": "text",
        "ASSETBOARD_AUTO_MIGRATE": "true",
    }


def test_every_documented_cli_command_is_real_and_shown_in_help() -> None:
    registered: set[str] = set()
    for command in cli.app.registered_commands:
        name = command.name or getattr(command.callback, "__name__", None)
        assert name is not None
        registered.add(name)
    documented: set[str] = set()
    for relative in MARKDOWN_DOCS:
        documented |= documented_commands(_read(relative))
    assert documented
    assert documented - {"--help"} <= registered, documented - {"--help"} - registered
    result = CliRunner().invoke(cli.app, ["--help"])
    assert result.exit_code == 0
    for command in documented - {"--help", "revision"}:
        assert command in result.output, command


def test_adr_0012_records_the_account_protection_review() -> None:
    adr = _read("docs/adr/0012-local-authentication.md")
    assert "## Amendment (2026-12-18): account protection defaults for public self-hosting" in adr
    section = adr.split(
        "## Amendment (2026-12-18): account protection defaults for public self-hosting",
        maxsplit=1,
    )[1]
    compact = " ".join(section.split()).lower()
    for required in (
        "issue #496",
        "no default or schema change and no lockout",
        "existing passwords",
        "existing administrators remain valid",
        "local-only profile",
        "internet-facing profile",
        "assetboard_base_url",
        "assetboard_trusted_proxies",
        "totp",
        "assetboard reset-mfa",
        "assetboard reset-password",
        "assetboard create-admin",
        "assetboard_allow_local_admin_login",
        "public demo stays separate",
        "assetboard_demo_enabled",
        "no external service",
        "smtp",
        "oidc",
        "hibp",
        "clamav",
        "security-checklist.md#account-protection-decisions-for-public-self-hosting",
        "deployment.md#deployment-profiles",
        "backlog-post-1.0.md#account-protection-follow-ups-for-issue-496",
    ):
        assert required in compact, required


def test_deployment_profiles_and_security_section_cover_public_self_hosting() -> None:
    deployment = _read("docs/deployment.md")
    assert "## Deployment profiles" in deployment
    profiles = " ".join(_section(deployment, "## Deployment profiles").split()).lower()
    for required in (
        "local-only",
        "internet-facing",
        "https",
        "assetboard_base_url",
        "assetboard_trusted_proxies",
        "totp",
        "provider mfa",
        "recovery",
        "reset-mfa",
        "reset-password",
        "create-admin",
        "public demo",
        "separate instance",
        "no existing administrator is locked out",
        "no external service is required",
        "security-checklist.md#account-protection-decisions-for-public-self-hosting",
        "demo-mode.md#keeping-public-demo-separate-from-personal-data",
        "accounts.md#account-protection-mfa-and-recovery-decisions",
    ):
        assert required in profiles, required
    security = " ".join(_section(deployment, "## Security and hardening").split()).lower()
    for required in (
        "administrator mfa and recovery",
        "public demo separation",
        "optional services stay optional",
        "includesubdomains",
        "trusted proxies and exposure",
        "not forced to require mfa by default",
        "security-checklist.md#account-protection-decisions-for-public-self-hosting",
        "accounts.md#account-protection-mfa-and-recovery-decisions",
        "demo-mode.md#keeping-public-demo-separate-from-personal-data",
    ):
        assert required in security, required


def test_demo_guide_documents_safe_separation_from_personal_data() -> None:
    demo = _read("docs/demo-mode.md")
    section = " ".join(
        _section(demo, "## Keeping public demo separate from personal data").split()
    ).lower()
    for required in (
        "separate instance",
        "data directory",
        "volume",
        "assetboard_demo_enabled",
        "assetboard_base_url",
        "assetboard_trusted_proxies",
        "mfa",
        "delete demo data",
        "not an instance administrator",
        "deployment.md#deployment-profiles",
        "security-checklist.md#account-protection-decisions-for-public-self-hosting",
    ):
        assert required in section, required


def test_demo_guide_records_the_service_layer_import_restrictions() -> None:
    demo = " ".join(_read("docs/demo-mode.md").split()).lower()
    assert "csv imports, archive merge, restore and rollback are refused" in demo
    assert "import form is hidden" in demo
    assert "may use the import, export, merge and restore paths" not in demo


def test_recovery_guidance_matches_available_paths() -> None:
    accounts = " ".join(_read("docs/accounts.md").split()).lower()
    assert "an administrator reset or cli recovery" not in accounts
    assert "administrator resetting mfa in **users**" in accounts
    oidc = " ".join(_read("docs/auth/oidc.md").split()).lower()
    assert "shell commands alone do not bypass `assetboard_oidc_only`" in oidc
    proxy = " ".join(_read("docs/auth/proxy-auth.md").split()).lower()
    assert "proxy sessions are not honoured" in proxy
    assert "existing accounts and sessions are not invalidated" not in proxy


def test_hsts_proxy_guidance_replaces_the_app_header() -> None:
    for relative in ("docs/deployment.md", "docs/troubleshooting.md"):
        text = " ".join(_read(relative).split()).lower()
        assert "strict-transport-security" in text, relative
        assert "proxy_hide_header" in text, relative
    checklist = " ".join(_read("docs/security-checklist.md").split()).lower()
    assert "replace the app's `strict-transport-security` header" in checklist


def test_accounts_guide_records_mfa_and_recovery_decisions() -> None:
    accounts = _read("docs/accounts.md")
    section = " ".join(
        _section(accounts, "## Account protection, MFA and recovery decisions").split()
    ).lower()
    for required in (
        "totp is optional and recommended for administrators",
        "instance-administrator pages do not force mfa by default",
        "no existing account is forced to enroll",
        "recovery codes",
        "assetboard reset-mfa",
        "assetboard reset-password",
        "assetboard create-admin",
        "assetboard_allow_local_admin_login",
        "secret_key",
        "smtp",
        "not sent yet",
        "no timer expiry",
        "security-checklist.md#account-protection-decisions-for-public-self-hosting",
        "deployment.md#deployment-profiles",
    ):
        assert required in section, required


def test_auth_guides_cover_internet_facing_account_protection() -> None:
    oidc = _read("docs/auth/oidc.md")
    oidc_section = " ".join(_section(oidc, "## Account protection and recovery").split()).lower()
    for required in (
        "provider mfa is the delegated control",
        "mfa at the identity provider",
        "assetboard_oidc_only",
        "assetboard_allow_local_admin_login",
        "assetboard create-admin",
        "assetboard reset-password",
        "smtp",
        "deployment.md#deployment-profiles",
        "security-checklist.md#account-protection-decisions-for-public-self-hosting",
        "accounts.md#account-protection-mfa-and-recovery-decisions",
    ):
        assert required in oidc_section, required
    proxy = _read("docs/auth/proxy-auth.md")
    proxy_section = " ".join(_section(proxy, "## Account protection and recovery").split()).lower()
    for required in (
        "delegates sign-in and mfa",
        "local totp",
        "assetboard_trusted_proxies",
        "assetboard create-admin",
        "assetboard reset-password",
        "assetboard_proxy_auth_enabled",
        "smtp stays optional",
        "deployment.md#deployment-profiles",
        "security-checklist.md#account-protection-decisions-for-public-self-hosting",
        "accounts.md#account-protection-mfa-and-recovery-decisions",
    ):
        assert required in proxy_section, required


def test_install_guides_link_deployment_profiles_and_protection_decisions() -> None:
    for relative in (
        "docs/install/README.md",
        "docs/install/docker.md",
        "docs/install/native.md",
        "docs/install/podman.md",
        "docs/install/proxmox-lxc.md",
    ):
        text = _read(relative)
        assert "deployment.md#deployment-profiles" in text, relative
        decisions = "security-checklist.md#account-protection-decisions-for-public-self-hosting"
        assert decisions in text, relative
    install_readme = " ".join(_read("docs/install/README.md").split()).lower()
    for required in (
        "local-only",
        "internet-facing",
        "administrator totp",
        "trusted_proxies",
        "public demo",
        "accounts.md#account-protection-mfa-and-recovery-decisions",
    ):
        assert required in install_readme, required


def test_troubleshooting_covers_account_protection_symptoms_and_links() -> None:
    text = _read("docs/troubleshooting.md")
    compact = " ".join(text.split()).lower()
    for required in (
        "locked out after losing an authenticator",
        "assetboard reset-mfa",
        "no email arrived after a password",
        "short password or an administrator without mfa still works",
        "hsts does not cover subdomains",
        "includesubdomains",
        "public demo must not share a personal instance",
        "accounts.md#account-protection-mfa-and-recovery-decisions",
        "deployment.md#deployment-profiles",
        "security-checklist.md#account-protection-decisions-for-public-self-hosting",
        "demo-mode.md#keeping-public-demo-separate-from-personal-data",
    ):
        assert required in compact, required


def test_security_policy_and_readme_cross_link_the_review_without_status_changes() -> None:
    security = " ".join(_read("SECURITY.md").split()).lower()
    for required in (
        "deployment profiles",
        "deployment.md#deployment-profiles",
        "account protection decisions",
        "security-checklist.md#account-protection-decisions-for-public-self-hosting",
        "existing administrators",
        "no external service",
        "administrator totp",
        "trusted_proxies",
        "public demo",
        "amendment-2026-12-18-account-protection-defaults-for-public-self-hosting",
    ):
        assert required in security, required
    readme = _read("README.md")
    assert "docs/deployment.md#deployment-profiles" in readme
    assert (
        "docs/security-checklist.md#account-protection-decisions-for-public-self-hosting" in readme
    )
    assert "**Status: public beta.**" in readme
    assert "The v1.0 release is prepared but on hold" in " ".join(readme.split())
    release = _read("docs/release-checklist.md")
    assert "**Release hold (2026-11-20).**" in release
    assert "The owner's v1.0 hold remains in place" in release


def test_backlog_has_actionable_follow_ups_for_every_gap() -> None:
    backlog = _read("docs/specs/backlog-post-1.0.md")
    heading = "## Account protection follow-ups for issue 496"
    assert heading in backlog
    section = _section(backlog, heading)
    compact = " ".join(section.split()).lower()
    for required in (
        "not scheduled",
        "not part of 1.0",
        "existing administrators",
        "external services optional",
        "security-checklist.md#account-protection-decisions-for-public-self-hosting",
        "generic-user-configured-http-price-provider",
    ):
        assert required in compact, required
    for gap_id in GAP_IDS:
        assert gap_id in section, gap_id
    for required in (
        "### Password floor 12 and cap 128",
        "### Common-password recheck at sign-in",
        "### Password strength hint and reveal control",
        "### Optional account-change notifications",
        "### Temporary-password expiry",
        "### Instance-wide administrator MFA requirement",
        "### Outbound notification host and egress policy",
        "### Setup token from a secret file only",
        "### Short-lived token exchange page",
        "### Optional archive antivirus scan",
        "### HSTS includeSubDomains opt-in",
    ):
        assert required in section, required
    assert len(re.findall(r"^\*\*Gaps:\*\*", section, re.MULTILINE)) == 11
    assert section.count("**Internet-facing priority:**") == 11
