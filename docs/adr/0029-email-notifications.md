# ADR-0029: Workspace notifications through instance SMTP

**Status:** Accepted

## Context

Members set up their own Apprise channels for payment and work-log reminders. AssetBoard
already has SMTP configuration for account email. Price alerts need durable delivery and
per-member settings in each workspace.

## Decision

Use the instance SMTP transport for all workspace notifications. Administrators enable
notification delivery and can send a test to their account address. Members confirm their
account address once and opt in separately in each workspace. The account menu opens their
notification settings. Remove the Apprise dependency and legacy destinations.

Store notification jobs in the database with each originating event. If SMTP might have
accepted an email before an interruption, mark it uncertain. Members can decide whether to
retry a price alert. Use latest daily provider quotes for price alerts, through the existing
price scheduler and quotas.

## Consequences

Deployments upgrading from Apprise need SMTP configuration and fresh member consent. Keep a
pre-upgrade instance backup if the old destinations might be needed. Workspace archives omit
notification records. Full instance restores hold queued deliveries to prevent replay.

See the [implementation spec](../specs/email-notifications-and-price-alerts.md) and
[deployment guide](../deployment.md#notifications). Supersedes [ADR-0021](0021-notifications.md).
