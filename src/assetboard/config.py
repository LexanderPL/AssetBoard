from __future__ import annotations

import logging
import os
import re
import secrets
import tempfile
from ipaddress import IPv4Network, IPv6Network, ip_network
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from assetboard.branding import ENV_PREFIX

# Proxy authentication (F1.4, ADR-0015): the narrowest TRUSTED_PROXIES entries allowed.
PROXY_AUTH_MIN_PREFIX = {4: 24, 6: 64}
# An operator-supplied SECRET_KEY (environment or *_FILE) feeds every derived key: CSRF,
# OIDC state/link cookies, TOTP-secret and notification/provider encryption (SEC-07).
MIN_SECRET_KEY_LENGTH = 32
DEFAULT_RECURRENCE_HORIZON_MONTHS = 13
# The Upcoming window (instance default and per-workspace setting), in days.
MIN_UPCOMING_DAYS = 1
MAX_UPCOMING_DAYS = 365
_IPV4_MAPPED = ip_network("::ffff:0:0/96")
_HEADER_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9a-z]{1,64}")
# Headers that carry something else (the connection, forwarding, cookies, the browser's own
# requests); an identity header must never share a name with one of them.
_RESERVED_PROXY_AUTH_HEADERS = frozenset(
    {
        "authorization",
        "connection",
        "content-length",
        "content-type",
        "cookie",
        "forwarded",
        "host",
        "origin",
        "proxy-authorization",
        "referer",
        "transfer-encoding",
        "upgrade",
        "user-agent",
        "x-forwarded-for",
        "x-forwarded-host",
        "x-forwarded-port",
        "x-forwarded-proto",
        "x-real-ip",
        "x-request-id",
    }
)
_RESERVED_PROXY_AUTH_PREFIXES = ("hx-", "sec-")
_DEMO_RESET_TIME = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")


# Apprise URL schemes members may use by default (ADR-0021): services with a fixed protocol.
# Generic webhooks (json, xml, form) and schemes acting on the server itself are left out.
DEFAULT_NOTIFICATION_SCHEMES = (
    "ntfy",
    "ntfys",
    "gotify",
    "gotifys",
    "tgram",
    "mailto",
    "mailtos",
    "discord",
    "slack",
    "matrix",
    "matrixs",
    "pover",
    "signal",
    "signals",
    "rocket",
    "rockets",
    "mmost",
    "mmosts",
    "apprise",
    "apprises",
)


# Settings that can also be read from a file named by ``<PREFIX>_<NAME>_FILE`` (Docker and
# Podman secrets, systemd credentials), so the value itself stays out of the environment.
FILE_SETTINGS = ("secret_key", "setup_token", "database_url", "oidc_client_secret", "smtp_password")


def _settings_from_files(values: dict[str, Any]) -> dict[str, Any]:
    for name in FILE_SETTINGS:
        variable = f"{ENV_PREFIX}_{name.upper()}_FILE"
        path = os.environ.get(variable)
        if not path:
            continue
        if values.get(name) not in (None, ""):
            raise ValueError(f"set either {ENV_PREFIX}_{name.upper()} or {variable}, not both")
        try:
            # Only the trailing newline editors and ``echo`` add; the value is never echoed.
            values[name] = Path(path).read_text(encoding="utf-8").rstrip("\r\n")
        except OSError as error:
            raise ValueError(f"{variable}: cannot read the file ({error.strerror})") from None
    return values


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=f"{ENV_PREFIX}_",
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # Validation errors never repeat the values (SMTP password, OIDC secret, ...).
        hide_input_in_errors=True,
    )

    env: str = Field(default="dev")
    data_dir: Path = Field(default=Path("./data"))
    max_request_bytes: int = Field(default=1024 * 1024, ge=1)
    import_max_upload_bytes: int = Field(default=20 * 1024 * 1024, ge=1)
    database_url: str | None = None
    secret_key: str | None = None
    base_url: str = "http://localhost:8000"
    log_level: str = "INFO"
    log_format: str = "text"
    trusted_proxies: Annotated[list[str], NoDecode] = Field(default_factory=list)
    default_locale: str = "en"
    default_currency: str = "EUR"
    auto_migrate: bool = True
    setup_token: SecretStr | None = None
    # Retired in pre-release B: open registration is an instance setting now (ADR-0017). Kept
    # only to refuse ``true`` at startup with a clear message; ``false`` is ignored.
    allow_registration: bool | None = None
    recurrence_horizon_months: int = Field(default=DEFAULT_RECURRENCE_HORIZON_MONTHS, ge=1)
    upcoming_days: int = Field(default=30, ge=MIN_UPCOMING_DAYS, le=MAX_UPCOMING_DAYS)
    scheduler_enabled: bool = True
    # Public demo mode (F9.11b): only the operator can turn it on, through the environment.
    api_docs_enabled: bool = True
    demo_enabled: bool = False
    demo_reset_time: str = "03:00"
    demo_timezone: str = "UTC"
    demo_ip_limit: int = Field(default=20, ge=1)
    session_idle_timeout_days: int = Field(default=14, ge=1, le=365)
    session_absolute_timeout_days: int = Field(default=60, ge=1, le=365)
    auth_account_free_failures: int = Field(default=5, ge=1)
    auth_ip_free_failures: int = Field(default=20, ge=1)
    auth_ip_window_minutes: int = Field(default=60, ge=1, le=1440)
    auth_throttle_base_seconds: int = Field(default=60, ge=1)
    auth_throttle_max_seconds: int = Field(default=900, ge=1)
    setup_throttle_free_failures: int = Field(default=5, ge=1)
    registration_ip_limit: int = Field(default=5, ge=1)
    registration_window_minutes: int = Field(default=60, ge=1, le=1440)
    auth_max_concurrent_hashes: int = Field(default=2, ge=1, le=8)
    # OIDC sign-in (F1.3, ADR-0014): on when ``oidc_issuer`` is set.
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_scopes: str = "openid email profile"
    oidc_provider_name: str = "SSO"
    oidc_link_by_email: bool = False
    oidc_auto_create: bool = False
    oidc_allowed_domains: Annotated[list[str], NoDecode] = Field(default_factory=list)
    oidc_groups_claim: str = "groups"
    oidc_admin_group: str | None = None
    oidc_only: bool = False
    allow_local_admin_login: bool = False
    oidc_rp_logout: bool = False
    # Reverse-proxy header authentication (F1.4, ADR-0015): off unless explicitly enabled.
    proxy_auth_enabled: bool = False
    proxy_auth_user_header: str | None = None
    proxy_auth_email_header: str | None = None
    proxy_auth_name_header: str | None = None
    proxy_auth_auto_create: bool = False
    proxy_auth_link_by_email: bool = False
    # Outgoing email (pre-release B, ADR-0017): on when ``smtp_host`` is set.
    smtp_host: str | None = None
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None
    smtp_timeout_seconds: int = Field(default=10, ge=1, le=120)
    # Emails (registration, password reset) per address and requests per client address,
    # within the window; see ADR-0017.
    mail_email_limit: int = Field(default=3, ge=1)
    mail_ip_limit: int = Field(default=10, ge=1)
    mail_window_minutes: int = Field(default=60, ge=1, le=1440)
    # Reminders through Apprise channels (F3.6, ADR-0021).
    notifications_enabled: bool = True
    notification_schemes: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: list(DEFAULT_NOTIFICATION_SCHEMES)
    )
    notification_timeout_seconds: int = Field(default=10, ge=1, le=60)
    notification_tick_seconds: int = Field(default=45, ge=5, le=600)

    def __init__(self, *, _env_file: str | Path | None = ".env", **values: Any) -> None:
        super().__init__(_env_file=_env_file, **values)

    @field_validator("data_dir", mode="before")
    @classmethod
    def validate_data_dir(cls, value: str | Path) -> Path:
        if not str(value).strip():
            raise ValueError("DATA_DIR must not be empty")
        path = Path(value).expanduser()
        if path.exists() and not path.is_dir():
            raise ValueError("DATA_DIR must be a directory")
        return path

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        try:
            parsed = urlsplit(value)
            valid = (
                parsed.scheme in {"http", "https"}
                and parsed.hostname is not None
                and parsed.port != 0
                and not parsed.username
                and not parsed.password
                and not parsed.query
                and not parsed.fragment
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("BASE_URL must be an absolute HTTP or HTTPS URL without credentials")
        return value.rstrip("/")

    @field_validator("secret_key", mode="before")
    @classmethod
    def validate_secret_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError("SECRET_KEY must not be empty")
        secret = value.strip()
        if len(secret) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters; use a "
                "random value (for example `openssl rand -base64 32`) or leave it unset to "
                "generate one under DATA_DIR"
            )
        return secret

    @field_validator("env")
    @classmethod
    def validate_env(cls, value: str) -> str:
        if value not in {"dev", "prod"}:
            raise ValueError("ENV must be 'dev' or 'prod'")
        return value

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        valid = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if value.upper() not in valid:
            raise ValueError("LOG_LEVEL must be one of: DEBUG, INFO, WARNING, ERROR, CRITICAL")
        return value.upper()

    @field_validator("log_format")
    @classmethod
    def validate_log_format(cls, value: str) -> str:
        if value not in {"text", "json"}:
            raise ValueError("LOG_FORMAT must be 'text' or 'json'")
        return value

    @field_validator("default_locale")
    @classmethod
    def validate_locale(cls, value: str) -> str:
        if len(value) != 2 or not value.islower():
            raise ValueError("DEFAULT_LOCALE must be a two-letter lowercase language code")
        return value

    @field_validator("default_currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("DEFAULT_CURRENCY must be a three-letter ISO currency code")
        return normalized

    @field_validator("demo_reset_time")
    @classmethod
    def validate_demo_reset_time(cls, value: str) -> str:
        if not _DEMO_RESET_TIME.fullmatch(value):
            raise ValueError("DEMO_RESET_TIME must be a time in HH:MM format")
        return value

    @field_validator("demo_timezone")
    @classmethod
    def validate_demo_timezone(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            ZoneInfo(cleaned)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError(
                "DEMO_TIMEZONE must be an IANA time zone such as Europe/Warsaw"
            ) from None
        return cleaned

    @field_validator("trusted_proxies", mode="before")
    @classmethod
    def split_trusted_proxies(cls, value: list[str] | str) -> list[str]:
        if isinstance(value, str):
            value = [proxy.strip() for proxy in value.split(",") if proxy.strip()]
        if not isinstance(value, list):
            raise ValueError("TRUSTED_PROXIES must be a comma-separated list")
        return value

    @field_validator("trusted_proxies")
    @classmethod
    def validate_trusted_proxies(cls, value: list[str]) -> list[str]:
        for proxy in value:
            try:
                network = ip_network(proxy, strict=False)
            except ValueError as exc:
                raise ValueError(
                    "TRUSTED_PROXIES must contain valid IPv4 or IPv6 CIDR networks"
                ) from exc
            if network.prefixlen == 0:
                raise ValueError(
                    f"TRUSTED_PROXIES entry {network} would trust every address, so any "
                    "client could forge a forwarded address; list the proxy's own address"
                )
        return value

    @field_validator(
        "proxy_auth_user_header",
        "proxy_auth_email_header",
        "proxy_auth_name_header",
        mode="before",
    )
    @classmethod
    def validate_proxy_auth_header(cls, value: str | None) -> str | None:
        # Stored lowercase: ASGI servers deliver header names lowercased.
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if not isinstance(value, str):
            raise ValueError("PROXY_AUTH_*_HEADER must be a header name")
        name = value.strip().lower()
        if not _HEADER_NAME.fullmatch(name):
            raise ValueError("PROXY_AUTH_*_HEADER must be an HTTP header name such as Remote-User")
        if name in _RESERVED_PROXY_AUTH_HEADERS or name.startswith(_RESERVED_PROXY_AUTH_PREFIXES):
            raise ValueError(f"PROXY_AUTH_*_HEADER cannot use the reserved header {value.strip()}")
        return name

    @field_validator("oidc_issuer", "oidc_client_id", "oidc_admin_group", mode="before")
    @classmethod
    def blank_is_unset(cls, value: str | None) -> str | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    @field_validator("smtp_host", "smtp_username", "smtp_from", mode="before")
    @classmethod
    def blank_mail_setting_is_unset(cls, value: str | None) -> str | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    @field_validator("smtp_host")
    @classmethod
    def validate_smtp_host(cls, value: str | None) -> str | None:
        if value is not None and (len(value) > 253 or any(c.isspace() for c in value)):
            raise ValueError("SMTP_HOST must be a host name or an IP address")
        return value

    @field_validator("smtp_from")
    @classmethod
    def validate_smtp_from(cls, value: str | None) -> str | None:
        if value is None:
            return None
        local, _, domain = value.rpartition("@")
        if (
            not local
            or not domain
            or len(value) > 320
            or any(c.isspace() or c in '<>,;"' or ord(c) < 32 for c in value)
        ):
            raise ValueError("SMTP_FROM must be a plain email address like budget@example.com")
        return value

    @field_validator("smtp_password", "oidc_client_secret", mode="before")
    @classmethod
    def blank_secret_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("oidc_issuer")
    @classmethod
    def validate_oidc_issuer(cls, value: str | None) -> str | None:
        # Kept exactly as given (trailing slash included): discovery must return the same string.
        if value is None:
            return None
        if len(value) > 512 or not value.isascii():
            raise ValueError(
                "OIDC_ISSUER must be at most 512 ASCII characters (use punycode for IDN hosts)"
            )
        try:
            parsed = urlsplit(value)
            valid = (
                parsed.scheme in {"http", "https"}
                and parsed.hostname is not None
                and not parsed.username
                and not parsed.password
                and not parsed.query
                and not parsed.fragment
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("OIDC_ISSUER must be an absolute URL without query or fragment")
        return value

    @field_validator("oidc_scopes")
    @classmethod
    def validate_oidc_scopes(cls, value: str) -> str:
        scopes = value.split()
        if "openid" not in scopes:
            raise ValueError("OIDC_SCOPES must contain 'openid'")
        return " ".join(scopes)

    @field_validator("oidc_provider_name")
    @classmethod
    def validate_oidc_provider_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or len(cleaned) > 40:
            raise ValueError("OIDC_PROVIDER_NAME must contain 1 to 40 characters")
        return cleaned

    @field_validator("oidc_groups_claim")
    @classmethod
    def validate_oidc_groups_claim(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("OIDC_GROUPS_CLAIM must not be empty")
        return cleaned

    @field_validator("notification_schemes", mode="before")
    @classmethod
    def split_notification_schemes(cls, value: list[str] | str) -> list[str]:
        if isinstance(value, str):
            value = value.split(",")
        if not isinstance(value, list):
            raise ValueError("NOTIFICATION_SCHEMES must be a comma-separated list")
        schemes = [scheme.strip().lower() for scheme in value if scheme.strip()]
        for scheme in schemes:
            if not scheme.isascii() or not scheme.replace("+", "").replace("-", "").isalnum():
                raise ValueError("NOTIFICATION_SCHEMES must list URL schemes such as ntfys")
        return schemes

    @field_validator("oidc_allowed_domains", mode="before")
    @classmethod
    def split_oidc_allowed_domains(cls, value: list[str] | str) -> list[str]:
        if isinstance(value, str):
            value = value.split(",")
        if not isinstance(value, list):
            raise ValueError("OIDC_ALLOWED_DOMAINS must be a comma-separated list")
        domains = [domain.strip().lower().rstrip(".") for domain in value if domain.strip()]
        for domain in domains:
            labels = domain.split(".")
            # ASCII labels only (str.isalnum also accepts other scripts); IDNs go in as punycode.
            if len(labels) < 2 or not all(
                label
                and len(label) <= 63
                and label.isascii()
                and label.replace("-", "").isalnum()
                and not label.startswith("-")
                and not label.endswith("-")
                for label in labels
            ):
                raise ValueError(
                    "OIDC_ALLOWED_DOMAINS must contain ASCII domain names like example.com "
                    "(punycode for internationalized names)"
                )
        return domains

    @property
    def demo_reset_hour_minute(self) -> tuple[int, int]:
        hour, minute = self.demo_reset_time.split(":", maxsplit=1)
        return int(hour), int(minute)

    @property
    def oidc_enabled(self) -> bool:
        return self.oidc_issuer is not None

    @property
    def oidc_redirect_uri(self) -> str:
        """Always built from BASE_URL, never from request headers."""
        return f"{self.base_url}/auth/oidc/callback"

    @property
    def trusted_proxy_networks(self) -> tuple[IPv4Network | IPv6Network, ...]:
        return tuple(ip_network(proxy, strict=False) for proxy in self.trusted_proxies)

    def wide_trusted_proxies(self) -> list[str]:
        """Entries that cover more than one address (logged at startup with proxy auth on)."""
        return [
            str(network)
            for network in self.trusted_proxy_networks
            if network.prefixlen < network.max_prefixlen
        ]

    def broad_trusted_proxies(self) -> list[str]:
        """Entries wider than /24 (IPv4) or /64 (IPv6).

        Forwarded headers are trusted from these addresses even when proxy authentication is
        off, so one reachable host in the range can spoof its client address and bypass the
        per-address throttles. The audit hardening (SEC-06) warns about them at startup.
        """
        return [
            str(network)
            for network in self.trusted_proxy_networks
            if network.prefixlen < PROXY_AUTH_MIN_PREFIX[network.version]
        ]

    def _validate_proxy_auth(self) -> None:
        if not self.proxy_auth_enabled:
            return
        if self.proxy_auth_user_header is None or self.proxy_auth_email_header is None:
            raise ValueError(
                "PROXY_AUTH_USER_HEADER and PROXY_AUTH_EMAIL_HEADER are required when "
                "PROXY_AUTH_ENABLED is true"
            )
        names = [
            name
            for name in (
                self.proxy_auth_user_header,
                self.proxy_auth_email_header,
                self.proxy_auth_name_header,
            )
            if name is not None
        ]
        if len(set(names)) != len(names):
            raise ValueError("PROXY_AUTH_*_HEADER settings must name different headers")
        if not self.trusted_proxies:
            raise ValueError(
                "TRUSTED_PROXIES is required when PROXY_AUTH_ENABLED is true: list the "
                "addresses of the reverse proxy that sets the identity headers"
            )
        for network in self.trusted_proxy_networks:
            if network.prefixlen < PROXY_AUTH_MIN_PREFIX[network.version]:
                raise ValueError(
                    f"TRUSTED_PROXIES entry {network} is too wide for proxy authentication: "
                    "use at most /24 for IPv4 and /64 for IPv6, ideally the proxy's own address"
                )
            # IPv4-mapped peers (::ffff:a.b.c.d) are compared as IPv4, so such an entry would
            # never match what it seems to say.
            if isinstance(network, IPv6Network) and network.overlaps(_IPV4_MAPPED):
                raise ValueError(
                    f"TRUSTED_PROXIES entry {network} covers IPv4-mapped IPv6 addresses "
                    "(::ffff:0:0/96); write IPv4 proxies as IPv4 networks"
                )

    @property
    def mail_enabled(self) -> bool:
        return self.smtp_host is not None

    @property
    def smtp_effective_port(self) -> int:
        if self.smtp_port is not None:
            return self.smtp_port
        return {"starttls": 587, "tls": 465, "none": 25}[self.smtp_security]

    def _validate_mail(self) -> None:
        if not self.mail_enabled:
            return
        if self.smtp_from is None:
            raise ValueError("SMTP_FROM is required when SMTP_HOST is set")
        if (self.smtp_username is None) != (self.smtp_password is None):
            raise ValueError("SMTP_USERNAME and SMTP_PASSWORD must be set together")
        insecure_allowed = self.env == "dev"
        if self.smtp_password is not None and self.smtp_security == "none" and not insecure_allowed:
            raise ValueError(
                "SMTP_PASSWORD cannot be sent without encryption: use SMTP_SECURITY=starttls "
                "or tls (none is allowed with a password only with ENV=dev)"
            )
        # Links in emails are built from BASE_URL only, never from request headers.
        if "base_url" not in self.model_fields_set:
            raise ValueError("BASE_URL must be set when SMTP_HOST is set (links in emails)")
        if not insecure_allowed and urlsplit(self.base_url).scheme != "https":
            raise ValueError(
                "BASE_URL must use https when SMTP_HOST is set (http only with ENV=dev)"
            )

    def _validate_oidc(self) -> None:
        if not self.oidc_enabled:
            if self.oidc_only:
                raise ValueError("OIDC_ONLY needs OIDC_ISSUER")
            return
        insecure_allowed = self.env == "dev"
        if self.oidc_client_id is None:
            raise ValueError("OIDC_CLIENT_ID is required when OIDC_ISSUER is set")
        if not insecure_allowed and urlsplit(self.oidc_issuer or "").scheme != "https":
            raise ValueError("OIDC_ISSUER must use https (http is allowed only with ENV=dev)")
        if "base_url" not in self.model_fields_set:
            raise ValueError("BASE_URL must be set when OIDC is enabled")
        if not insecure_allowed and urlsplit(self.base_url).scheme != "https":
            raise ValueError(
                "BASE_URL must use https when OIDC is enabled (http only with ENV=dev)"
            )

    @model_validator(mode="before")
    @classmethod
    def read_file_settings(cls, values: Any) -> Any:
        return _settings_from_files(dict(values)) if isinstance(values, dict) else values

    @model_validator(mode="after")
    def finalize_settings(self) -> Settings:
        if self.setup_token is not None:
            token = self.setup_token.get_secret_value()
            if len(token) < 22:
                raise ValueError(
                    "SETUP_TOKEN must be at least 22 characters (128 bits when generated randomly)"
                )
        if self.session_idle_timeout_days > self.session_absolute_timeout_days:
            raise ValueError("SESSION_IDLE_TIMEOUT_DAYS must be <= SESSION_ABSOLUTE_TIMEOUT_DAYS")
        if self.auth_throttle_max_seconds < self.auth_throttle_base_seconds:
            raise ValueError("AUTH_THROTTLE_MAX_SECONDS must be >= AUTH_THROTTLE_BASE_SECONDS")
        if self.allow_registration:
            raise ValueError(
                "ALLOW_REGISTRATION was removed: an instance administrator turns open "
                "registration on in Instance settings, and it needs SMTP for email "
                "verification. Remove ALLOW_REGISTRATION from the environment."
            )
        self._validate_oidc()
        self._validate_proxy_auth()
        self._validate_mail()
        if self.database_url is None:
            database_filename = self.data_dir / "assetboard.db"
            self.database_url = f"sqlite:///{database_filename}"
        elif not self.database_url.startswith("sqlite://"):
            raise ValueError("DATABASE_URL must use the SQLite scheme for this foundation")

        return self

    def ensure_data_dir_writable(self) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=self.data_dir):
                pass
        except OSError as exc:
            raise RuntimeError(
                f"DATA_DIR {self.data_dir} is not writable. For a host bind mount, run "
                "'chown 10001:10001 <host-data-directory>' or use a named Docker volume."
            ) from exc

    def ensure_secret_key(self) -> str:
        if self.secret_key is not None:
            return self.secret_key

        secret_file = self.data_dir / "secret_key"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        temporary_file: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.data_dir,
                prefix=".secret_key.",
                delete=False,
            ) as secret_stream:
                temporary_file = Path(secret_stream.name)
                os.chmod(temporary_file, 0o600)
                secret = secrets.token_urlsafe(32)
                secret_stream.write(secret)
                secret_stream.flush()
                os.fsync(secret_stream.fileno())

            try:
                os.link(temporary_file, secret_file)
            except FileExistsError:
                existing_secret = secret_file.read_text(encoding="utf-8").strip()
                if not existing_secret:
                    raise ValueError(
                        f"SECRET_KEY file {secret_file} is empty; delete it to regenerate."
                    ) from None
                if len(existing_secret) < MIN_SECRET_KEY_LENGTH:
                    raise ValueError(
                        f"SECRET_KEY file {secret_file} is shorter than "
                        f"{MIN_SECRET_KEY_LENGTH} characters. Restore the original key from a "
                        "backup; replacing it makes encrypted authenticator secrets unreadable."
                    ) from None
                self.secret_key = existing_secret
                return existing_secret

            self.secret_key = secret
            logging.getLogger(__name__).warning(
                "Generated a new secret key and saved it to %s",
                secret_file,
            )
            return secret
        finally:
            if temporary_file is not None:
                temporary_file.unlink(missing_ok=True)
