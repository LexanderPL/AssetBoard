from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, String, inspect
from sqlalchemy.exc import IntegrityError

from assetboard.config import Settings
from assetboard.db.engine import create_database_engine
from assetboard.db.migrate import (
    alembic_config,
    check_database_migrations,
    create_revision,
    database_is_at_head,
    upgrade_database,
)


def test_alembic_upgrade_and_check_on_empty_sqlite_database(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'empty.db'}"
    settings = Settings(_env_file=None, data_dir=tmp_path, database_url=database_url)

    upgrade_database(settings)
    check_database_migrations(settings)

    engine = create_database_engine(database_url)
    try:
        tables = set(inspect(engine).get_table_names())
        with engine.connect() as connection:
            current_heads = MigrationContext.configure(connection).get_current_heads()
            setup_rows = connection.exec_driver_sql("SELECT id FROM setup_state").scalars().all()
    finally:
        engine.dispose()

    assert tables == {
        "alembic_version",
        "api_tokens",
        "api_transaction_keys",
        "asset_classes",
        "audit_events",
        "backup_runs",
        "bond_terms",
        "auth_throttles",
        "budget_lines",
        "categories",
        "dashboard_preferences",
        "email_tokens",
        "fire_events",
        "fire_loan_settings",
        "fire_scenarios",
        "import_batches",
        "import_category_mappings",
        "external_identities",
        "income_source_tax_rules",
        "income_sources",
        "instance_settings",
        "installment_plans",
        "instrument_allocations",
        "instruments",
        "investment_transactions",
        "invitations",
        "item_valuations",
        "loan_balance_checkpoints",
        "loan_cost_components",
        "loan_overpayments",
        "loan_payments",
        "loan_rate_changes",
        "loan_transfers",
        "loan_scenarios",
        "loans",
        "login_tickets",
        "memberships",
        "month_states",
        "networth_categories",
        "networth_items",
        "networth_snapshots",
        "notification_preferences",
        "notification_reminder_slots",
        "email_deliveries",
        "price_alerts",
        "latest_alert_quotes",
        "price_points",
        "fx_rates",
        "price_source_configs",
        "provider_errors",
        "reference_rate_values",
        "reference_rates",
        "risk_target_policies",
        "setup_state",
        "transactions",
        "scheduled_items",
        "scheduled_occurrences",
        "totp_factors",
        "totp_recovery_codes",
        "tax_rules",
        "tax_rule_versions",
        "user_sessions",
        "users",
        "workspaces",
        "work_logs",
        "work_days",
    }
    assert setup_rows == [1]
    assert current_heads == tuple(ScriptDirectory.from_config(alembic_config(settings)).get_heads())
    config = alembic_config(settings)
    script_location = config.get_main_option("script_location")
    assert script_location is not None
    assert Path(script_location).is_dir()
    assert config.get_main_option("sqlalchemy.url") is None


def test_0035_net_worth_link_index_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'links.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        indexes = {index["name"] for index in inspect(engine).get_indexes("networth_items")}
        assert "uq_networth_items_active_link" in indexes
        command.downgrade(alembic_config(settings), "0034_f53_net_worth_snapshots")
        indexes = {index["name"] for index in inspect(engine).get_indexes("networth_items")}
        assert "uq_networth_items_active_link" not in indexes
        upgrade_database(settings)
        indexes = {index["name"] for index in inspect(engine).get_indexes("networth_items")}
        assert "uq_networth_items_active_link" in indexes
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0036_net_worth_archive_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'networth_archive.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    inspector = inspect(engine)
    try:
        for table in (
            "networth_categories",
            "networth_items",
            "item_valuations",
            "networth_snapshots",
        ):
            columns = {column["name"] for column in inspector.get_columns(table)}
            assert {"import_key", "import_batch_id"} <= columns
            indexes = {index["name"] for index in inspector.get_indexes(table)}
            assert f"uq_{table}_import_key" in indexes
        source_check = next(
            check
            for check in inspector.get_check_constraints("import_batches")
            if check["name"] == "ck_import_batches_source_valid"
        )
        assert "item_valuations_csv" in str(source_check["sqltext"])
        assert "investment_transactions_csv" in str(source_check["sqltext"])

        command.downgrade(alembic_config(settings), "0035_f54_net_worth_links")
        inspector = inspect(engine)
        for table in (
            "networth_categories",
            "networth_items",
            "item_valuations",
            "networth_snapshots",
        ):
            columns = {column["name"] for column in inspector.get_columns(table)}
            assert not {"import_key", "import_batch_id"} & columns
            indexes = {index["name"] for index in inspector.get_indexes(table)}
            assert f"uq_{table}_import_key" not in indexes
        source_check = next(
            check
            for check in inspector.get_check_constraints("import_batches")
            if "source_valid" in (check["name"] or "")
        )
        assert "item_valuations_csv" not in str(source_check["sqltext"])
        assert "investment_transactions_csv" not in str(source_check["sqltext"])

        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0037_estimate_between_migration_defaults_by_side_and_is_reversible(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'estimate_between.db'}",
    )
    config = alembic_config(settings)
    command.upgrade(config, "0036_f55_net_worth_archive")
    engine = create_database_engine(settings.database_url or "")
    stamp = "'2026-01-01 00:00:00'"
    workspace_id = "1" * 32
    asset_category = "2" * 32
    liability_category = "3" * 32
    try:

        def columns() -> dict[str, bool]:
            return {
                column["name"]: column["nullable"]
                for column in inspect(engine).get_columns("networth_items")
            }

        assert "estimate_between" not in columns()
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces (id, name, base_currency, locale, timezone, "
                f"created_at, updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', {stamp}, {stamp})",
                (workspace_id,),
            )
            for category_id, side, name in (
                (asset_category, "asset", "Vehicles"),
                (liability_category, "liability", "Mortgage"),
            ):
                connection.exec_driver_sql(
                    "INSERT INTO networth_categories (id, name, name_key, side, color, "
                    "sort_order, archived_at, created_at, updated_at, workspace_id) "
                    f"VALUES (?, ?, ?, ?, '#16a34a', 0, NULL, {stamp}, {stamp}, ?)",
                    (category_id, name, name.casefold(), side, workspace_id),
                )
            for item_id, side, category_id, name in (
                ("4" * 32, "asset", asset_category, "Car"),
                ("5" * 32, "liability", liability_category, "Loan"),
            ):
                connection.exec_driver_sql(
                    "INSERT INTO networth_items (id, side, category_id, name, currency, notes, "
                    "acquired_on, valuation_mode, link_type, link_id, include_in_net_worth, "
                    "investable, archived_at, created_at, updated_at, workspace_id) "
                    f"VALUES (?, ?, ?, ?, 'EUR', '', NULL, 'manual', NULL, NULL, 1, 0, NULL, "
                    f"{stamp}, {stamp}, ?)",
                    (item_id, side, category_id, name, workspace_id),
                )
        upgrade_database(settings)
        assert columns()["estimate_between"] is False
        with engine.connect() as connection:
            rows = connection.exec_driver_sql(
                "SELECT side, estimate_between FROM networth_items ORDER BY side"
            ).all()
        assert rows == [("asset", 1), ("liability", 0)]
        command.downgrade(config, "0036_f55_net_worth_archive")
        assert "estimate_between" not in columns()
        with engine.connect() as connection:
            count = connection.exec_driver_sql("SELECT count(*) FROM networth_items")
            assert count.scalar_one() == 2
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0038_investments_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'investments.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"asset_classes", "instruments", "instrument_allocations"} <= tables
        indexes = {index["name"] for index in inspect(engine).get_indexes("asset_classes")}
        assert "uq_asset_classes_active_name" in indexes
        command.downgrade(alembic_config(settings), "0037_f56_estimate_between")
        tables = set(inspect(engine).get_table_names())
        assert not {"asset_classes", "instruments", "instrument_allocations"} & tables
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0039_investment_transactions_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'investment_transactions.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        assert "investment_transactions" in inspector.get_table_names()
        assert "investment_cost_basis" in {
            column["name"] for column in inspector.get_columns("workspaces")
        }
        command.downgrade(alembic_config(settings), "0038_f61_investments")
        inspector = inspect(engine)
        assert "investment_transactions" not in inspector.get_table_names()
        assert "investment_cost_basis" not in {
            column["name"] for column in inspector.get_columns("workspaces")
        }
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0040_prices_fx_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'prices.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        assert {"price_points", "fx_rates"} <= set(inspector.get_table_names())
        assert "ix_price_points_workspace_instrument_date" in {
            index["name"] for index in inspector.get_indexes("price_points")
        }
        assert "ix_fx_rates_workspace_pair_date" in {
            index["name"] for index in inspector.get_indexes("fx_rates")
        }
        command.downgrade(alembic_config(settings), "0039_f62_investment_transactions")
        tables = set(inspect(engine).get_table_names())
        assert not {"price_points", "fx_rates"} & tables
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0041_price_sources_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'price_sources.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        assert {"price_source_configs", "provider_errors"} <= set(inspector.get_table_names())
        assert "provider_key" in {
            column["name"] for column in inspector.get_columns("price_points")
        }
        assert "fx_backfilled" in {
            column["name"] for column in inspector.get_columns("price_source_configs")
        }
        assert "provider_backfilled_at" in {
            column["name"] for column in inspector.get_columns("instruments")
        }
        command.downgrade(alembic_config(settings), "0040_f63_prices_fx")
        inspector = inspect(engine)
        assert not {"price_source_configs", "provider_errors"} & set(inspector.get_table_names())
        assert "provider_key" not in {
            column["name"] for column in inspector.get_columns("price_points")
        }
        assert "provider_backfilled_at" not in {
            column["name"] for column in inspector.get_columns("instruments")
        }
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0044_settlement_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'settlement.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    added = {
        "settlement_currency",
        "settlement_unit_price",
        "settlement_fee_minor",
        "import_batch_id",
    }
    try:
        inspector = inspect(engine)
        assert added <= {c["name"] for c in inspector.get_columns("investment_transactions")}
        checks = {c["name"] for c in inspector.get_check_constraints("investment_transactions")}
        assert "ck_investment_transactions_settlement_all_or_none" in checks
        command.downgrade(alembic_config(settings), "0043_f65_bond_terms")
        inspector = inspect(engine)
        assert not added & {c["name"] for c in inspector.get_columns("investment_transactions")}
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0043_bond_terms_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'bond_terms.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        assert "bond_terms" in inspector.get_table_names()
        assert {
            "instrument_id",
            "series_code",
            "face_value_minor",
            "maturity_date",
            "interest_mode",
            "rate_schedule",
            "tax_rate_bp",
            "early_redemption_fee_mode",
            "early_redemption_fee_rate_bp",
            "early_redemption_fee_minor",
            "workspace_id",
        } <= {column["name"] for column in inspector.get_columns("bond_terms")}
        command.downgrade(alembic_config(settings), "0042_f64b_quota")
        inspector = inspect(engine)
        assert "bond_terms" not in inspector.get_table_names()
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0042_provider_quota_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'provider_quota.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        columns = {column["name"] for column in inspect(engine).get_columns("price_source_configs")}
        assert {"daily_call_budget", "quota_day", "quota_used"} <= columns
        command.downgrade(alembic_config(settings), "0041_f64_price_sources")
        columns = {column["name"] for column in inspect(engine).get_columns("price_source_configs")}
        assert not {"daily_call_budget", "quota_day", "quota_used"} & columns
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0034_net_worth_snapshots_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'snapshots.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        assert "networth_snapshots" in inspect(engine).get_table_names()
        command.downgrade(alembic_config(settings), "0033_f51_net_worth")
        assert "networth_snapshots" not in inspect(engine).get_table_names()
        upgrade_database(settings)
        assert "networth_snapshots" in inspect(engine).get_table_names()
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0026_two_step_login_ticket_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'tickets.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        assert "login_tickets" in inspect(engine).get_table_names()
        command.downgrade(alembic_config(settings), "0025_amount_shading")
        assert "login_tickets" not in inspect(engine).get_table_names()
        upgrade_database(settings)
        assert "login_tickets" in inspect(engine).get_table_names()
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0018_tax_rules_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'tax.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        assert {"tax_rules", "tax_rule_versions"} <= set(inspect(engine).get_table_names())
        command.downgrade(alembic_config(settings), "0017_f32")
        assert not {"tax_rules", "tax_rule_versions"} & set(inspect(engine).get_table_names())
        upgrade_database(settings)
        assert {"tax_rules", "tax_rule_versions"} <= set(inspect(engine).get_table_names())
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0020_income_sources_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'income.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        assert {"income_sources", "income_source_tax_rules", "work_logs"} <= set(
            inspector.get_table_names()
        )
        assert {
            "income_source_id",
            "work_month",
            "parent_occurrence_id",
            "income_source_tax_rule_id",
        } <= {column["name"] for column in inspector.get_columns("scheduled_occurrences")}
        command.downgrade(alembic_config(settings), "0019_f32_prev_txn")
        assert not {
            "income_sources",
            "income_source_tax_rules",
            "work_logs",
        } & set(inspect(engine).get_table_names())
        assert "income_source_id" not in {
            column["name"] for column in inspect(engine).get_columns("scheduled_occurrences")
        }
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0021_notifications_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'notify.db'}"
    )
    command.upgrade(alembic_config(settings), "0021_f36")
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        assert {"notification_channels", "notification_log"} <= set(inspector.get_table_names())
        assert "reminder_lead_days" in {
            column["name"] for column in inspector.get_columns("scheduled_items")
        }
        unique = {
            tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("notification_log")
        }
        assert ("channel_id", "kind", "subject_key", "sent_on") in unique
        command.downgrade(alembic_config(settings), "0020_f34")
        assert not {"notification_channels", "notification_log"} & set(
            inspect(engine).get_table_names()
        )
        assert "reminder_lead_days" not in {
            column["name"] for column in inspect(engine).get_columns("scheduled_items")
        }
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0031_import_batches_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'imports.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        assert "import_batches" in inspector.get_table_names()
        for table in ("categories", "transactions", "budget_lines"):
            assert "import_batch_id" in {column["name"] for column in inspector.get_columns(table)}
        command.downgrade(alembic_config(settings), "0030_update_check")
        inspector = inspect(engine)
        assert "import_batches" not in inspector.get_table_names()
        for table in ("categories", "transactions", "budget_lines"):
            assert "import_batch_id" not in {
                column["name"] for column in inspector.get_columns(table)
            }
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0032_import_category_mappings_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'mappings.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        assert "import_category_mappings" in inspector.get_table_names()
        command.downgrade(alembic_config(settings), "0031_f42_import_batches")
        inspector = inspect(engine)
        assert "import_category_mappings" not in inspector.get_table_names()
        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0020_downgrade_drops_income_occurrences(tmp_path: Path) -> None:
    from datetime import date

    from sqlalchemy.orm import Session

    from assetboard.clock import FixedClock
    from assetboard.db.models.identity import Workspace
    from assetboard.db.models.scheduled import ScheduledOccurrence
    from tests.tenant.factories import make_income_source

    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'data.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        clock = FixedClock("2026-01-01T00:00:00+00:00")
        with Session(engine, info={"clock": clock}) as session, session.begin():
            workspace = Workspace(name="W", base_currency="EUR", locale="en", timezone="UTC")
            session.add(workspace)
            session.flush()
            source = make_income_source(session, workspace.id)
            session.add(source)
            session.flush()
            session.add(
                ScheduledOccurrence(
                    workspace_id=workspace.id,
                    income_source_id=source.id,
                    work_month=date(2026, 1, 1),
                    direction="income",
                    category_id=source.category_id,
                    nominal_date=date(2026, 2, 10),
                    due_date=date(2026, 2, 10),
                    expected_minor=100,
                    currency="EUR",
                    amount_state="estimated",
                    generated_by="income",
                    label="Salary",
                )
            )
        command.downgrade(alembic_config(settings), "0019_f32_prev_txn")
        with engine.connect() as connection:
            count = connection.exec_driver_sql("SELECT count(*) FROM scheduled_occurrences")
            assert count.scalar_one() == 0
        upgrade_database(settings)
    finally:
        engine.dispose()


def test_create_revision_migrates_a_temporary_database_first(tmp_path, monkeypatch) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path)
    calls: list[tuple[str, str]] = []

    def fake_upgrade(scratch_settings: Settings) -> None:
        assert scratch_settings.database_url is not None
        calls.append(("upgrade", scratch_settings.database_url))

    def fake_revision(config, *, message: str, autogenerate: bool) -> None:
        scratch_settings = config.attributes["settings"]
        assert scratch_settings.database_url is not None
        assert autogenerate
        calls.append(("revision", scratch_settings.database_url))

    monkeypatch.setattr("assetboard.db.migrate.upgrade_database", fake_upgrade)
    monkeypatch.setattr(command, "revision", fake_revision)
    original_database_url = settings.database_url

    create_revision(settings, "scratch revision")

    assert [call[0] for call in calls] == ["upgrade", "revision"]
    assert calls[0][1] == calls[1][1]
    assert calls[0][1] != original_database_url
    assert not Path(calls[0][1].removeprefix("sqlite:///")).parent.exists()


def test_0066_horizon_rule_constraint_accepts_the_new_value_and_downgrades(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'horizon_rule.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    workspace_id = "11111111111141118111111111111111"
    plan_id = "22222222222242228222222222222222"
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces "
                "(id, name, base_currency, locale, timezone, require_two_factor, "
                "auto_copy_plan, taxes_enabled, upcoming_days, investment_cost_basis, "
                "created_at, updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', 0, 0, 0, 30, "
                "'average', '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (workspace_id,),
            )
            connection.exec_driver_sql(
                "INSERT INTO fire_scenarios "
                "(id, workspace_id, currency, birth_year, stop_working_age, horizon_age, "
                "inflation_bp, real_return_bp, income_growth_bp, rule, swr_bp, income_minor, "
                "expenses_minor, portfolio_minor, needs_review, is_live, created_at, updated_at) "
                "VALUES (?, ?, 'EUR', 1985, 55, 90, 250, 500, 300, 'lasts_to_horizon', NULL, "
                "500000, 300000, 10000000, 0, 1, '2026-01-01 00:00:00', "
                "'2026-01-01 00:00:00')",
                (plan_id, workspace_id),
            )
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE fire_scenarios SET swr_bp = 400 WHERE id = ?", (plan_id,)
            )
        command.downgrade(alembic_config(settings), "0065_f912_sidebar_items")
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT rule, swr_bp FROM fire_scenarios WHERE id = ?", (plan_id,)
            ).one()
        assert row == ("returns_cover_expenses", None)
        upgrade_database(settings)
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT rule, swr_bp FROM fire_scenarios WHERE id = ?", (plan_id,)
            ).one()
        assert row == ("returns_cover_expenses", None)
    finally:
        engine.dispose()


def test_identity_migration_is_reversible_and_head_detection_is_read_only(tmp_path: Path) -> None:
    database_path = tmp_path / "reversible.db"
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{database_path}"
    )
    assert not database_is_at_head(settings)
    assert not database_path.exists()

    upgrade_database(settings)
    assert database_is_at_head(settings)
    engine = create_database_engine(f"sqlite:///{database_path}")
    try:
        unique = inspect(engine).get_unique_constraints("users")
        assert {"name": "uq_users_email_normalized", "column_names": ["email"]} in [
            {"name": item["name"], "column_names": item["column_names"]} for item in unique
        ]

        command.downgrade(alembic_config(settings), "0001_f03")
        assert set(inspect(engine).get_table_names()) == {"alembic_version"}
        assert not database_is_at_head(settings)

        upgrade_database(settings)
        assert database_is_at_head(settings)
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT count(*) FROM setup_state").scalar_one() == 1
    finally:
        engine.dispose()


def test_0003_round_trip(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'f12.db'}"
    )
    upgrade_database(settings)
    script = ScriptDirectory.from_config(alembic_config(settings))
    revision = script.get_revision("0003_f12")
    assert revision is not None and revision.down_revision == "0002_f11"
    # Reachable from every head, so later migrations keep it in the chain.
    for head in script.get_heads():
        assert "0003_f12" in {rev.revision for rev in script.iterate_revisions(head, "base")}
    engine = create_database_engine(settings.database_url or "")
    try:
        columns = {column["name"] for column in inspect(engine).get_columns("user_sessions")}
        assert "current_workspace_id" in columns
        command.downgrade(alembic_config(settings), "0002_f11")
        columns = {column["name"] for column in inspect(engine).get_columns("user_sessions")}
        assert "current_workspace_id" not in columns
        assert "ix_user_sessions_user_expires" in {
            index["name"] for index in inspect(engine).get_indexes("user_sessions")
        }
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_session_workspace_is_nulled_on_workspace_delete(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'fk.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    workspace, user = "a" * 32, "b" * 32
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces (id, name, base_currency, locale, timezone, created_at, "
                f"updated_at) VALUES ('{workspace}', 'W', 'EUR', 'en', 'UTC', "
                "'2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
            connection.exec_driver_sql(
                "INSERT INTO users (id, email, display_name, locale, theme, is_active, "
                f"is_instance_admin, created_at, updated_at) VALUES ('{user}', 'u@example.com', "
                "'U', 'en', 'system', 1, 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
            connection.exec_driver_sql(
                "INSERT INTO user_sessions (id_hash, user_id, created_at, last_seen_at, "
                f"expires_at, current_workspace_id) VALUES ('{'c' * 64}', '{user}', "
                "'2026-01-01 00:00:00', '2026-01-01 00:00:00', '2026-02-01 00:00:00', "
                f"'{workspace}')"
            )
            connection.exec_driver_sql(f"DELETE FROM workspaces WHERE id = '{workspace}'")
            selected = connection.exec_driver_sql(
                "SELECT current_workspace_id FROM user_sessions"
            ).scalar_one()
        assert selected is None
    finally:
        engine.dispose()


def test_0004_round_trip(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'f12b.db'}"
    )
    upgrade_database(settings)
    script = ScriptDirectory.from_config(alembic_config(settings))
    revision = script.get_revision("0004_f12")
    assert revision is not None and revision.down_revision == "0003_f12"
    for head in script.get_heads():
        assert "0004_f12" in {rev.revision for rev in script.iterate_revisions(head, "base")}
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        assert "invitations" in inspector.get_table_names()
        unique = {item["name"] for item in inspector.get_unique_constraints("invitations")}
        assert "uq_invitations_token_hash" in unique
        command.downgrade(alembic_config(settings), "0003_f12")
        assert "invitations" not in inspect(engine).get_table_names()
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0005_round_trip_keeps_sessions_as_password_logins(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'f13.db'}"
    )
    upgrade_database(settings)
    script = ScriptDirectory.from_config(alembic_config(settings))
    revision = script.get_revision("0005_f13")
    assert revision is not None and revision.down_revision == "0004_f12"
    engine = create_database_engine(settings.database_url or "")
    try:
        unique = {
            item["name"] for item in inspect(engine).get_unique_constraints("external_identities")
        }
        assert "uq_external_identities_provider_subject" in unique
        command.downgrade(alembic_config(settings), "0004_f12")
        inspector = inspect(engine)
        assert "external_identities" not in inspector.get_table_names()
        # OIDC-only users need no schema change: the column was nullable from the start.
        password = {c["name"]: c for c in inspector.get_columns("users")}["password_hash"]
        assert password["nullable"] is True
        with engine.begin() as connection:
            user_id = "00000000000000000000000000000001"
            connection.exec_driver_sql(
                "INSERT INTO users (id, email, display_name, locale, theme, is_active, "
                "is_instance_admin, created_at, updated_at) VALUES (?, 'a@example.com', 'A', "
                "'en', 'system', 1, 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (user_id,),
            )
            connection.exec_driver_sql(
                "INSERT INTO user_sessions (id_hash, user_id, created_at, last_seen_at, "
                "expires_at) VALUES (?, ?, '2026-01-01 00:00:00', '2026-01-01 00:00:00', "
                "'2026-02-01 00:00:00')",
                ("a" * 64, user_id),
            )
        upgrade_database(settings)
        with engine.connect() as connection:
            methods = connection.exec_driver_sql("SELECT auth_method FROM user_sessions")
            assert methods.scalars().all() == ["password"]
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0006_round_trip_allows_proxy_sessions_and_drops_them_on_downgrade(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'f14.db'}"
    )
    upgrade_database(settings)
    script = ScriptDirectory.from_config(alembic_config(settings))
    revision = script.get_revision("0006_f14")
    assert revision is not None and revision.down_revision == "0005_f13"
    engine = create_database_engine(settings.database_url or "")
    user_id = "00000000000000000000000000000001"

    def add_session(connection: Connection, id_hash: str, method: str) -> None:
        connection.exec_driver_sql(
            "INSERT INTO user_sessions (id_hash, user_id, created_at, last_seen_at, "
            "expires_at, auth_method) VALUES (?, ?, '2026-01-01 00:00:00', "
            "'2026-01-01 00:00:00', '2026-02-01 00:00:00', ?)",
            (id_hash, user_id, method),
        )

    def methods() -> list[str]:
        with engine.connect() as connection:
            rows = connection.exec_driver_sql(
                "SELECT auth_method FROM user_sessions ORDER BY auth_method"
            )
            return list(rows.scalars())

    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO users (id, email, display_name, locale, theme, is_active, "
                "is_instance_admin, created_at, updated_at) VALUES (?, 'a@example.com', 'A', "
                "'en', 'system', 1, 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (user_id,),
            )
            add_session(connection, "a" * 64, "password")
            add_session(connection, "b" * 64, "oidc")
            add_session(connection, "c" * 64, "proxy")
        with pytest.raises(IntegrityError), engine.begin() as connection:
            add_session(connection, "d" * 64, "header")
        assert methods() == ["oidc", "password", "proxy"]

        command.downgrade(alembic_config(settings), "0005_f13")
        # Proxy sessions do not fit the old constraint; the others survive.
        assert methods() == ["oidc", "password"]
        with pytest.raises(IntegrityError), engine.begin() as connection:
            add_session(connection, "c" * 64, "proxy")

        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0007_round_trip_makes_the_user_locale_nullable_and_keeps_every_row(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'f15.db'}",
        default_locale="pl",
    )
    upgrade_database(settings)
    command.downgrade(alembic_config(settings), "0006_f14")
    engine = create_database_engine(settings.database_url or "")
    user_id, workspace_id = "00000000000000000000000000000001", "00000000000000000000000000000002"
    stamp = "'2026-01-01 00:00:00'"

    def counts() -> dict[str, int]:
        with engine.connect() as connection:
            return {
                table: connection.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one()
                for table in ("users", "user_sessions", "external_identities", "memberships")
            }

    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO users (id, email, display_name, locale, theme, is_active, "
                f"is_instance_admin, created_at, updated_at) VALUES (?, 'a@example.com', 'A', "
                f"'en', 'system', 1, 0, {stamp}, {stamp})",
                (user_id,),
            )
            connection.exec_driver_sql(
                "INSERT INTO workspaces (id, name, base_currency, locale, timezone, created_at, "
                f"updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', {stamp}, {stamp})",
                (workspace_id,),
            )
            connection.exec_driver_sql(
                "INSERT INTO memberships (id, workspace_id, user_id, role, created_at, "
                f"updated_at) VALUES ('00000000000000000000000000000003', ?, ?, 'owner', "
                f"{stamp}, {stamp})",
                (workspace_id, user_id),
            )
            connection.exec_driver_sql(
                "INSERT INTO user_sessions (id_hash, user_id, created_at, last_seen_at, "
                f"expires_at, auth_method) VALUES (?, ?, {stamp}, {stamp}, "
                "'2026-02-01 00:00:00', 'oidc')",
                ("a" * 64, user_id),
            )
            connection.exec_driver_sql(
                "INSERT INTO external_identities (id, user_id, provider, subject, created_at, "
                f"updated_at) VALUES ('00000000000000000000000000000004', ?, 'proxy', 'a', "
                f"{stamp}, {stamp})",
                (user_id,),
            )
        before = counts()
        assert before == {
            "users": 1,
            "user_sessions": 1,
            "external_identities": 1,
            "memberships": 1,
        }

        upgrade_database(settings)
        # Rebuilding users must not cascade into the rows that reference it.
        assert counts() == before
        columns = {c["name"]: c for c in inspect(engine).get_columns("users")}
        assert columns["locale"]["nullable"] is True
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT locale FROM users").scalar_one() is None
            # The workspace locale is untouched.
            assert connection.exec_driver_sql("SELECT locale FROM workspaces").scalar_one() == "en"

        command.downgrade(alembic_config(settings), "0006_f14")
        assert counts() == before
        columns = {c["name"]: c for c in inspect(engine).get_columns("users")}
        assert columns["locale"]["nullable"] is False
        with engine.connect() as connection:
            # NULL becomes DEFAULT_LOCALE on the way down.
            assert connection.exec_driver_sql("SELECT locale FROM users").scalar_one() == "pl"

        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0008_round_trip_adds_must_change_password_and_keeps_every_row(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'f15b.db'}"
    )
    upgrade_database(settings)
    command.downgrade(alembic_config(settings), "0007_f15")
    engine = create_database_engine(settings.database_url or "")
    user_id = "00000000000000000000000000000001"
    stamp = "'2026-01-01 00:00:00'"

    def counts() -> tuple[int, int]:
        with engine.connect() as connection:
            users = connection.exec_driver_sql("SELECT count(*) FROM users").scalar_one()
            sessions = connection.exec_driver_sql("SELECT count(*) FROM user_sessions").scalar_one()
            return users, sessions

    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO users (id, email, display_name, theme, is_active, "
                f"is_instance_admin, created_at, updated_at) VALUES (?, 'a@example.com', 'A', "
                f"'system', 1, 0, {stamp}, {stamp})",
                (user_id,),
            )
            connection.exec_driver_sql(
                "INSERT INTO user_sessions (id_hash, user_id, created_at, last_seen_at, "
                f"expires_at, auth_method) VALUES (?, ?, {stamp}, {stamp}, "
                "'2026-02-01 00:00:00', 'password')",
                ("a" * 64, user_id),
            )
        upgrade_database(settings)
        assert counts() == (1, 1)
        columns = {c["name"]: c for c in inspect(engine).get_columns("users")}
        assert columns["must_change_password"]["nullable"] is False
        with engine.connect() as connection:
            flag = connection.exec_driver_sql("SELECT must_change_password FROM users")
            assert flag.scalar_one() == 0  # existing accounts: false

        command.downgrade(alembic_config(settings), "0007_f15")
        assert counts() == (1, 1)
        assert "must_change_password" not in {
            c["name"] for c in inspect(engine).get_columns("users")
        }
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0009_round_trip_creates_categories_with_a_partial_unique_name_index(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'f21.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    workspace_id = "00000000000000000000000000000001"
    stamp = "'2026-01-01 00:00:00'"

    def insert(connection: Connection, row_id: str, name: str, archived: bool = False) -> None:
        connection.exec_driver_sql(
            "INSERT INTO categories (id, workspace_id, name, name_key, kind, treatment, color, "
            f"sort_order, archived_at, created_at, updated_at) VALUES (?, ?, ?, ?, 'expense', "
            f"'regular', '#16a34a', 0, ?, {stamp}, {stamp})",
            (row_id, workspace_id, name, name.casefold(), stamp.strip("'") if archived else None),
        )

    try:
        with engine.connect() as connection:
            indexes = dict(
                connection.exec_driver_sql(
                    "SELECT name, sql FROM sqlite_master WHERE type = 'index' "
                    "AND tbl_name = 'categories'"
                ).all()
            )
        assert "WHERE archived_at IS NULL" in indexes["uq_categories_active_name"]
        assert "UNIQUE" in indexes["uq_categories_active_name"]
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces (id, name, base_currency, locale, timezone, created_at, "
                f"updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', {stamp}, {stamp})",
                (workspace_id,),
            )
            insert(connection, "0" * 31 + "a", "Żywność")
            insert(connection, "0" * 31 + "b", "ŻYWNOŚĆ", archived=True)  # archived: no clash
        with pytest.raises(IntegrityError), engine.begin() as connection:
            insert(connection, "0" * 31 + "c", "żywność")

        command.downgrade(alembic_config(settings), "0008_f15")
        assert "categories" not in inspect(engine).get_table_names()
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0010_round_trip_creates_month_states_unique_per_workspace_month(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'f25.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    workspace_id, user_id = "0" * 31 + "1", "0" * 31 + "2"
    stamp = "'2026-01-01 00:00:00'"

    def insert(connection: Connection, row_id: str, closed_by: str | None = None) -> None:
        connection.exec_driver_sql(
            "INSERT INTO month_states (id, workspace_id, month, closed_at, closed_by_user_id, "
            f"created_at, updated_at) VALUES (?, ?, '2026-10-01', {stamp}, ?, {stamp}, {stamp})",
            (row_id, workspace_id, closed_by),
        )

    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces (id, name, base_currency, locale, timezone, created_at, "
                f"updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', {stamp}, {stamp})",
                (workspace_id,),
            )
            connection.exec_driver_sql(
                "INSERT INTO users (id, email, display_name, theme, is_active, is_instance_admin, "
                "must_change_password, created_at, updated_at) "
                f"VALUES (?, 'a@example.com', 'A', 'system', 1, 0, 0, {stamp}, {stamp})",
                (user_id,),
            )
            insert(connection, "0" * 31 + "a", closed_by=user_id)
        with pytest.raises(IntegrityError), engine.begin() as connection:
            insert(connection, "0" * 31 + "b")  # the same (workspace, month) again
        with engine.begin() as connection:
            connection.exec_driver_sql("DELETE FROM users WHERE id = ?", (user_id,))
            closed = connection.exec_driver_sql(
                "SELECT closed_at, closed_by_user_id FROM month_states"
            ).one()
        assert closed[0] is not None and closed[1] is None  # still closed, closer unknown

        command.downgrade(alembic_config(settings), "0009_f21")
        assert "month_states" not in inspect(engine).get_table_names()
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0011_round_trip_creates_transactions_with_checks_and_a_composite_category_key(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'f22.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    home, other = "0" * 31 + "1", "0" * 31 + "2"
    food, foreign_food = "0" * 31 + "c", "0" * 31 + "d"
    stamp = "'2026-01-01 00:00:00'"
    rows = iter(f"{n:032x}" for n in range(100, 200))

    def insert(connection: Connection, **values: object) -> None:
        row: dict[str, object] = {
            "workspace_id": home, "category_id": food, "direction": "expense",
            "date": "2026-10-07", "amount_minor": 1250, "currency": "EUR", "source": "manual",
        } | values  # fmt: skip
        connection.exec_driver_sql(
            "INSERT INTO transactions (id, workspace_id, category_id, direction, date, "
            "amount_minor, currency, description, description_key, source, created_at, "
            f"updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, '', '', ?, {stamp}, {stamp})",
            (
                next(rows), row["workspace_id"], row["category_id"], row["direction"],
                row["date"], row["amount_minor"], row["currency"], row["source"],
            ),
        )  # fmt: skip

    try:
        with engine.connect() as connection:
            indexes = {
                name
                for (name,) in connection.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type = 'index' "
                    "AND tbl_name = 'transactions'"
                )
            }
        assert {
            "ix_transactions_workspace_id",
            "ix_transactions_workspace_date",
            "ix_transactions_workspace_category_date",
            "ix_transactions_workspace_direction_description",
        } <= indexes
        with engine.begin() as connection:
            for workspace_id, category_id in ((home, food), (other, foreign_food)):
                connection.exec_driver_sql(
                    "INSERT INTO workspaces (id, name, base_currency, locale, timezone, "
                    "created_at, updated_at) "
                    f"VALUES (?, 'W', 'EUR', 'en', 'UTC', {stamp}, {stamp})",
                    (workspace_id,),
                )
                connection.exec_driver_sql(
                    "INSERT INTO categories (id, workspace_id, name, name_key, kind, treatment, "
                    f"color, sort_order, created_at, updated_at) VALUES (?, ?, 'Food', 'food', "
                    f"'expense', 'regular', '#16a34a', 0, {stamp}, {stamp})",
                    (category_id, workspace_id),
                )
            insert(connection)
            insert(connection, source="import", amount_minor=999_999_999_999_999)
        for bad in (
            {"category_id": foreign_food},  # another workspace's category
            {"amount_minor": 0},
            {"amount_minor": -1},
            {"amount_minor": 10**15},
            {"direction": "transfer"},
            {"currency": "EURO"},
            {"source": "api"},
            {"date": "1899-12-31"},
            {"date": "2200-01-01"},
        ):
            with pytest.raises(IntegrityError), engine.begin() as connection:
                insert(connection, **bad)

        command.downgrade(alembic_config(settings), "0010_f25")
        assert "transactions" not in inspect(engine).get_table_names()
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0013_round_trip_creates_the_instance_settings_row(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'is.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        with engine.connect() as connection:
            rows = connection.exec_driver_sql(
                "SELECT id, allow_workspace_creation, updated_at, updated_by_user_id "
                "FROM instance_settings"
            ).all()
        assert [tuple(row) for row in rows] == [(1, 1, None, None)]
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO instance_settings (id, allow_workspace_creation) VALUES (2, 1)"
            )
        command.downgrade(alembic_config(settings), "0012_f23")
        assert "instance_settings" not in inspect(engine).get_table_names()
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0017_round_trip_backfills_nominal_dates_and_keeps_occurrences(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'f32.db'}"
    )
    upgrade_database(settings)
    command.downgrade(alembic_config(settings), "0016_f16_totp")
    engine = create_database_engine(settings.database_url or "")
    home, rent, item, row = "0" * 31 + "1", "0" * 31 + "c", "0" * 31 + "e", "0" * 31 + "f"
    stamp = "'2026-01-01 00:00:00'"
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces (id, name, base_currency, locale, timezone, created_at, "
                f"updated_at) VALUES (?, 'W', 'EUR', 'en', 'UTC', {stamp}, {stamp})",
                (home,),
            )
            connection.exec_driver_sql(
                "INSERT INTO categories (id, workspace_id, name, name_key, kind, treatment, "
                "color, sort_order, created_at, updated_at) VALUES (?, ?, 'Rent', 'rent', "
                f"'expense', 'regular', '#16a34a', 0, {stamp}, {stamp})",
                (rent, home),
            )
            connection.exec_driver_sql(
                "INSERT INTO scheduled_items (id, workspace_id, name, direction, category_id, "
                "amount_mode, amount_minor, currency, start_date, freq, interval, weekdays, "
                "month_day, month, weekend_policy, notes, created_at, updated_at) VALUES "
                "(?, ?, 'Rent', 'expense', ?, 'fixed', 10000, 'EUR', '2026-03-01', 'monthly', "
                f"1, '[]', '1', 1, 'none', '', {stamp}, {stamp})",
                (item, home, rent),
            )
            connection.exec_driver_sql(
                "INSERT INTO scheduled_occurrences (id, workspace_id, scheduled_item_id, "
                "direction, category_id, due_date, expected_minor, currency, amount_state, "
                "status, label, created_at, updated_at) VALUES (?, ?, ?, 'expense', ?, "
                f"'2026-03-01', 10000, 'EUR', 'confirmed', 'pending', 'Rent', {stamp}, {stamp})",
                (row, home, item, rent),
            )
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
        with engine.connect() as connection:
            migrated = connection.exec_driver_sql(
                "SELECT nominal_date, due_date, generated_by, transaction_id, rescheduled_at, "
                "amount_overridden FROM scheduled_occurrences"
            ).all()
            auto_post = connection.exec_driver_sql("SELECT auto_post FROM scheduled_items").all()
        assert [tuple(value) for value in migrated] == [
            ("2026-03-01", "2026-03-01", "rule", None, None, 0)
        ]
        assert [tuple(value) for value in auto_post] == [(0,)]

        command.downgrade(alembic_config(settings), "0016_f16_totp")
        columns = {
            column["name"] for column in inspect(engine).get_columns("scheduled_occurrences")
        }
        assert "nominal_date" not in columns
        with engine.connect() as connection:
            count = connection.exec_driver_sql("SELECT COUNT(*) FROM scheduled_occurrences")
            assert count.scalar_one() == 1
        upgrade_database(settings)
        assert database_is_at_head(settings)
    finally:
        engine.dispose()


def test_0022_work_calendar_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'days.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        assert "work_days" in inspector.get_table_names()
        assert "derived_from_days" in {
            column["name"] for column in inspector.get_columns("work_logs")
        }
        command.downgrade(alembic_config(settings), "0021_f36")
        assert "work_days" not in inspect(engine).get_table_names()
        assert "derived_from_days" not in {
            column["name"] for column in inspect(engine).get_columns("work_logs")
        }
        upgrade_database(settings)
        assert "work_days" in inspect(engine).get_table_names()
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0023_one_time_items_round_trip_converts_once_to_a_single_monthly(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'once.db'}"
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    home, gift, item = "0" * 31 + "1", "0" * 31 + "c", "0" * 31 + "e"
    stamp = "'2026-01-01 00:00:00'"
    insert_item = (
        "INSERT INTO scheduled_items (id, workspace_id, name, direction, category_id, "
        "amount_mode, amount_minor, currency, start_date, freq, interval, weekdays, "
        "month_day, month, weekend_policy, notes, auto_post, created_at, updated_at) VALUES "
        "(?, ?, 'Gift', 'expense', ?, 'fixed', 5000, 'EUR', '2026-05-30', ?, "
        f"1, '[]', '1', 1, 'next_working_day', '', 0, {stamp}, {stamp})"
    )
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces (id, name, base_currency, locale, timezone, created_at, "
                f"updated_at) VALUES (?, 'W', 'EUR', 'en', 'UTC', {stamp}, {stamp})",
                (home,),
            )
            connection.exec_driver_sql(
                "INSERT INTO categories (id, workspace_id, name, name_key, kind, treatment, "
                "color, sort_order, created_at, updated_at) VALUES (?, ?, 'Gifts', 'gifts', "
                f"'expense', 'regular', '#16a34a', 0, {stamp}, {stamp})",
                (gift, home),
            )
            connection.exec_driver_sql(insert_item, (item, home, gift, "once"))
        command.downgrade(alembic_config(settings), "0022_f37")
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT freq, interval, month_day, max_count, end_date, start_date, "
                "weekend_policy FROM scheduled_items"
            ).one()
        assert tuple(row) == ("monthly", 1, "30", 1, None, "2026-05-30", "next_working_day")
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.exec_driver_sql(insert_item, ("0" * 31 + "f", home, gift, "once"))
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
        with engine.begin() as connection:
            connection.exec_driver_sql(insert_item, ("0" * 31 + "f", home, gift, "once"))
    finally:
        engine.dispose()


def test_0025_amount_shading_round_trip_turns_the_setting_on_for_existing_users(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'shade.db'}"
    )
    upgrade_database(settings)
    command.downgrade(alembic_config(settings), "0024_tax_warning")
    engine = create_database_engine(settings.database_url or "")
    stamp = "'2026-01-01 00:00:00'"

    def columns() -> dict[str, bool]:  # name -> nullable
        return {c["name"]: c["nullable"] for c in inspect(engine).get_columns("users")}

    try:
        assert "highlight_large_amounts" not in columns()
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO users (id, email, display_name, theme, is_active, "
                "is_instance_admin, must_change_password, created_at, updated_at) VALUES "
                f"(?, 'a@example.com', 'A', 'system', 1, 0, 0, {stamp}, {stamp})",
                ("00000000000000000000000000000001",),
            )
        upgrade_database(settings)
        assert columns()["highlight_large_amounts"] is False  # NOT NULL
        with engine.connect() as connection:
            flag = connection.exec_driver_sql("SELECT highlight_large_amounts FROM users")
            assert flag.scalar_one() == 1  # existing accounts: on
        command.downgrade(alembic_config(settings), "0024_tax_warning")
        assert "highlight_large_amounts" not in columns()
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT count(*) FROM users").scalar_one() == 1
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0027_f41_lineage_round_trip_keeps_rows_and_scopes_keys(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'lineage.db'}"
    )
    upgrade_database(settings)
    command.downgrade(alembic_config(settings), "0026_two_step_login")
    engine = create_database_engine(settings.database_url or "")
    stamp = "'2026-01-01 00:00:00'"

    def columns(table: str) -> set[str]:
        return {c["name"] for c in inspect(engine).get_columns(table)}

    try:
        assert "import_key" not in columns("categories")
        assert "import_key" not in columns("transactions")
        with engine.begin() as connection:
            for workspace in ("0" * 31 + "1", "0" * 31 + "2"):
                connection.exec_driver_sql(
                    "INSERT INTO workspaces (id, name, base_currency, timezone, locale, "
                    "created_at, updated_at) "
                    f"VALUES (?, 'W', 'EUR', 'UTC', 'en', {stamp}, {stamp})",
                    (workspace,),
                )
        upgrade_database(settings)
        insert = (
            "INSERT INTO categories (id, workspace_id, name, name_key, kind, treatment, color, "
            "sort_order, import_key, created_at, updated_at) VALUES (?, ?, ?, ?, "
            f"'expense', 'regular', '#16a34a', 0, ?, {stamp}, {stamp})"
        )
        one, two = "0" * 31 + "1", "0" * 31 + "2"
        key = "id:2b0e8c1e-5f7a-4c6e-9a51-3f1d2c7b9e01"
        with engine.begin() as connection:
            connection.exec_driver_sql(insert, ("a" * 32, one, "A", "a", key))
            connection.exec_driver_sql(insert, ("b" * 32, two, "A", "a", key))  # other workspace
            connection.exec_driver_sql(insert, ("c" * 32, one, "C", "c", None))
            connection.exec_driver_sql(insert, ("d" * 32, one, "D", "d", None))  # NULLs repeat
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.exec_driver_sql(insert, ("e" * 32, one, "E", "e", key))
        command.downgrade(alembic_config(settings), "0026_two_step_login")
        assert "import_key" not in columns("categories")
        assert "import_key" not in columns("transactions")
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT count(*) FROM categories").scalar_one() == 4
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0028_taxes_redesign_maps_kinds_and_schedules_and_round_trips(tmp_path: Path) -> None:
    """ADR-0022 data mapping: effect + record_as -> kind, first attachment -> rule defaults,
    equal attachment values -> NULL; downgrade restores what the old model can express."""
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'taxes.db'}"
    )
    config = alembic_config(settings)
    command.upgrade(config, "0027_f41_lineage")
    engine = create_database_engine(settings.database_url or "")
    ws, empty_ws = "0" * 31 + "1", "0" * 31 + "2"
    salary, taxes_cat, social = "0" * 30 + "a1", "0" * 30 + "a2", "0" * 30 + "a3"
    contract, job = "0" * 30 + "b1", "0" * 30 + "b2"
    vat, pit, zus, orphan = ("0" * 30 + f"c{i}" for i in range(1, 5))
    stamp = "'2026-01-01 00:00:00'"
    try:
        with engine.begin() as c:
            for workspace in (ws, empty_ws):
                c.exec_driver_sql(
                    "INSERT INTO workspaces (id, name, base_currency, locale, timezone, "
                    "created_at, updated_at) VALUES "
                    f"(?, 'W', 'EUR', 'en', 'UTC', {stamp}, {stamp})",
                    (workspace,),
                )
            for category, name, kind, order in (
                (salary, "Salary", "income", 0),
                (taxes_cat, "Taxes", "expense", 1),
                (social, "Social", "expense", 2),
            ):
                c.exec_driver_sql(
                    "INSERT INTO categories (id, workspace_id, name, name_key, kind, treatment, "
                    "color, sort_order, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'regular', "
                    f"'#16a34a', ?, {stamp}, {stamp})",
                    (category, ws, name, name.lower(), kind, order),
                )
            for source, record_as in ((contract, "cash_received"), (job, "take_home")):
                c.exec_driver_sql(
                    "INSERT INTO income_sources (id, workspace_id, name, kind, category_id, "
                    "currency, fixed_minor, unit_label, pay_day, pay_lag_months, expected_mode, "
                    "average_months, record_as, active_from, created_at, updated_at) VALUES "
                    "(?, ?, 'S', 'fixed', ?, 'EUR', 100000, 'day', 10, 0, 'manual', 3, ?, "
                    f"'2026-01-01', {stamp}, {stamp})",
                    (source, ws, salary, record_as),
                )
            for rule, effect in (
                (vat, "added"),
                (pit, "withheld"),
                (zus, "withheld"),
                (orphan, "withheld"),
            ):
                c.exec_driver_sql(
                    "INSERT INTO tax_rules (id, workspace_id, name, effect, base, notes, "
                    f"created_at, updated_at) VALUES (?, ?, 'T', ?, 'net', '', {stamp}, {stamp})",
                    (rule, ws, effect),
                )
            attachments = (
                # id, source, rule, order, category, day, offset, created
                ("d1", contract, vat, 0, taxes_cat, 25, 1, "2026-01-01"),
                ("d2", contract, zus, 1, social, 15, 2, "2026-01-01"),
                ("d3", contract, pit, 2, taxes_cat, 5, 1, "2026-02-01"),
                ("d4", job, pit, 0, taxes_cat, 20, 0, "2026-01-15"),
                ("d5", job, zus, 1, taxes_cat, 15, 2, "2026-03-01"),
            )
            for key, source, rule, order, category, day, offset, created in attachments:
                c.exec_driver_sql(
                    "INSERT INTO income_source_tax_rules (id, workspace_id, income_source_id, "
                    "tax_rule_id, sort_order, generate_payment, payment_category_id, due_day, "
                    "due_month_offset, created_at, updated_at) VALUES "
                    f"(?, ?, ?, ?, ?, 1, ?, ?, ?, ?, {stamp})",
                    ("0" * 30 + key, ws, source, rule, order, category, day, offset, created),
                )
        upgrade_database(settings)
        with engine.connect() as c:
            rules = {
                row[0][-2:]: tuple(row[1:])
                for row in c.exec_driver_sql(
                    "SELECT id, kind, payment_day, payment_timing, payment_category_id "
                    "FROM tax_rules"
                )
            }
            rows = {
                row[0][-2:]: tuple(row[1:])
                for row in c.exec_driver_sql(
                    "SELECT id, due_day, due_month_offset, payment_category_id "
                    "FROM income_source_tax_rules"
                )
            }
            enabled = dict(c.exec_driver_sql("SELECT id, taxes_enabled FROM workspaces").all())
        assert rules == {
            "c1": ("added", 25, "next_month", taxes_cat),  # first attachment d1 (offset 1)
            "c2": ("payer_withheld", 20, "same_month", taxes_cat),  # on a take-home source; d4
            # Also on the take-home source (d5): payer-withheld; defaults from d2 (offset 2).
            "c3": ("payer_withheld", 15, "next_month", social),
            "c4": ("self_paid", 10, "next_month", None),  # no attachment
        }
        assert rows == {
            "d1": (None, None, None),
            "d2": (None, 2, None),  # offset 2 differs from next_month (1)
            "d3": (5, 1, None),  # day 5 and offset 1 differ from the rule (20, same month)
            "d4": (None, None, None),
            "d5": (None, 2, taxes_cat),
        }
        assert enabled == {ws: 1, empty_ws: 0}
        assert "record_as" not in {
            col["name"] for col in inspect(engine).get_columns("income_sources")
        }
        check_database_migrations(settings)

        command.downgrade(config, "0027_f41_lineage")
        with engine.connect() as c:
            effects = dict(c.exec_driver_sql("SELECT id, effect FROM tax_rules").all())
            record_as = dict(c.exec_driver_sql("SELECT id, record_as FROM income_sources").all())
            restored = {
                row[0][-2:]: tuple(row[1:])
                for row in c.exec_driver_sql(
                    "SELECT id, due_day, due_month_offset, payment_category_id "
                    "FROM income_source_tax_rules"
                )
            }
        assert effects == {vat: "added", pit: "withheld", zus: "withheld", orphan: "withheld"}
        # Lossy: the contract source has payer-withheld taxes attached (d2, d3): take-home.
        assert record_as == {contract: "take_home", job: "take_home"}
        assert restored == {
            "d1": (25, 1, taxes_cat),
            "d2": (15, 2, social),
            "d3": (5, 1, taxes_cat),
            "d4": (20, 0, taxes_cat),
            "d5": (15, 2, taxes_cat),
        }
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0029_upcoming_days_round_trip_keeps_workspaces_on_the_instance_default(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'upcoming.db'}"
    )
    config = alembic_config(settings)
    command.upgrade(config, "0028_taxes_redesign")
    engine = create_database_engine(settings.database_url or "")
    stamp = "'2026-01-01 00:00:00'"

    def columns() -> dict[str, bool]:  # name -> nullable
        return {c["name"]: c["nullable"] for c in inspect(engine).get_columns("workspaces")}

    try:
        assert "upcoming_days" not in columns()
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces (id, name, base_currency, locale, timezone, created_at, "
                f"updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', {stamp}, {stamp})",
                ("0" * 31 + "1",),
            )
        upgrade_database(settings)
        assert columns()["upcoming_days"] is True  # nullable
        with engine.begin() as connection:
            days = connection.exec_driver_sql("SELECT upcoming_days FROM workspaces")
            assert days.scalar_one() is None  # existing workspaces: the instance setting
            connection.exec_driver_sql("UPDATE workspaces SET upcoming_days = 45")
        command.downgrade(config, "0028_taxes_redesign")
        assert "upcoming_days" not in columns()
        with engine.connect() as connection:
            count = connection.exec_driver_sql("SELECT count(*) FROM workspaces").scalar_one()
            assert count == 1
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0030_update_check_round_trip_starts_off_and_keeps_the_settings_row(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'updates.db'}"
    )
    config = alembic_config(settings)
    command.upgrade(config, "0029_upcoming_days")
    engine = create_database_engine(settings.database_url or "")

    def columns() -> dict[str, bool]:  # name -> nullable
        return {c["name"]: c["nullable"] for c in inspect(engine).get_columns("instance_settings")}

    try:
        assert "check_for_updates" not in columns()
        upgrade_database(settings)
        assert columns()["check_for_updates"] is False
        assert columns()["latest_release_tag"] is True
        assert columns()["update_checked_at"] is True
        with engine.begin() as connection:
            row = connection.exec_driver_sql(
                "SELECT check_for_updates, latest_release_tag, update_checked_at "
                "FROM instance_settings"
            ).one()
            assert tuple(row) == (0, None, None)  # off by default (ADR-0023)
            connection.exec_driver_sql(
                "UPDATE instance_settings SET check_for_updates = 1, latest_release_tag = 'v1.0'"
            )
        command.downgrade(config, "0029_upcoming_days")
        assert "check_for_updates" not in columns()
        with engine.connect() as connection:
            count = connection.exec_driver_sql("SELECT count(*) FROM instance_settings")
            assert count.scalar_one() == 1
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0048_income_link_and_source_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'income_splits.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        assert "income_transaction_id" in {
            column["name"] for column in inspector.get_columns("investment_transactions")
        }
        assert any(
            "investment" in (check.get("sqltext") or "")
            for check in inspector.get_check_constraints("transactions")
        )

        command.downgrade(alembic_config(settings), "0047_f69_investment_import")
        inspector = inspect(engine)
        assert "income_transaction_id" not in {
            column["name"] for column in inspector.get_columns("investment_transactions")
        }
        assert not any(
            "investment" in (check.get("sqltext") or "")
            for check in inspector.get_check_constraints("transactions")
        )

        upgrade_database(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0049_auto_link_portfolio_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'auto_link.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        columns = {column["name"] for column in inspect(engine).get_columns("workspaces")}
        assert "auto_link_portfolio" in columns
        command.downgrade(alembic_config(settings), "0048_f610_income_splits")
        columns = {column["name"] for column in inspect(engine).get_columns("workspaces")}
        assert "auto_link_portfolio" not in columns
        upgrade_database(settings)
        columns = {column["name"] for column in inspect(engine).get_columns("workspaces")}
        assert "auto_link_portfolio" in columns
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0051_loans_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'loans.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        tables = set(inspect(engine).get_table_names())
        assert {
            "loans",
            "loan_rate_changes",
            "reference_rates",
            "reference_rate_values",
            "loan_cost_components",
            "loan_overpayments",
            "loan_balance_checkpoints",
        } <= tables
        command.downgrade(alembic_config(settings), "0050_demo_mode")
        tables = set(inspect(engine).get_table_names())
        assert (
            not {
                "loans",
                "loan_rate_changes",
                "reference_rates",
                "reference_rate_values",
                "loan_cost_components",
                "loan_overpayments",
                "loan_balance_checkpoints",
            }
            & tables
        )
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0052_loan_day_count_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'loan_day_count.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        columns = {column["name"]: column for column in inspector.get_columns("loans")}
        assert columns["day_count"]["nullable"] is False
        assert any(
            "day_count" in (check.get("sqltext") or "")
            for check in inspector.get_check_constraints("loans")
        )
        command.downgrade(alembic_config(settings), "0051_f71_loans")
        columns = {column["name"] for column in inspect(engine).get_columns("loans")}
        assert "day_count" not in columns
        upgrade_database(settings)
        columns = {column["name"] for column in inspect(engine).get_columns("loans")}
        assert "day_count" in columns
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0053_loan_scenarios_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'loan_scenarios.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        columns = {column["name"]: column for column in inspector.get_columns("loan_scenarios")}
        assert set(columns) >= {
            "workspace_id",
            "loan_id",
            "name",
            "name_key",
            "overpayment_mode",
            "overpayment_amount_minor",
            "overpayment_strategy",
            "rate_shift_bp",
            "rate_shift_from",
            "one_off_date",
            "one_off_amount_minor",
        }
        assert columns["rate_shift_bp"]["nullable"] is True
        checks = {
            check.get("sqltext") or ""
            for check in inspector.get_check_constraints("loan_scenarios")
        }
        assert any("rate_shift_bp" in sql and "rate_shift_from" in sql for sql in checks)
        assert any("one_off_amount_minor" in sql for sql in checks)
        command.downgrade(alembic_config(settings), "0052_f73_loan_day_count")
        assert "loan_scenarios" not in set(inspect(engine).get_table_names())
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0054_loan_payments_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'loan_payments.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        columns = {column["name"]: column for column in inspector.get_columns("loan_payments")}
        assert set(columns) >= {
            "workspace_id",
            "loan_id",
            "date",
            "kind",
            "total_minor",
            "principal_minor",
            "interest_minor",
            "costs_minor",
            "overpayment_minor",
            "note",
            "source",
            "transaction_id",
        }
        checks = {
            check.get("sqltext") or "" for check in inspector.get_check_constraints("loan_payments")
        }
        assert any("total_minor = principal_minor" in sql for sql in checks)
        assert any("kind IN" in sql for sql in checks)
        checkpoints = inspector.get_unique_constraints("loan_balance_checkpoints")
        assert any(
            constraint["column_names"] == ["workspace_id", "loan_id", "as_of"]
            for constraint in checkpoints
        )
        command.downgrade(alembic_config(settings), "0053_f74_loan_scenarios")
        tables = set(inspect(engine).get_table_names())
        assert "loan_payments" not in tables
        checkpoints = inspect(engine).get_unique_constraints("loan_balance_checkpoints")
        assert not any(
            constraint["column_names"] == ["workspace_id", "loan_id", "as_of"]
            for constraint in checkpoints
        )
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0055_loan_integrations_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'loan_integrations.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        loan_columns = {column["name"] for column in inspector.get_columns("loans")}
        assert {"property_item_id", "auto_record_payments"} <= loan_columns
        scheduled = {column["name"]: column for column in inspector.get_columns("scheduled_items")}
        assert "loan_id" in scheduled
        checks = {
            check.get("sqltext") or ""
            for check in inspector.get_check_constraints("scheduled_items")
        }
        assert any("from_loan" in sql for sql in checks)
        assert any("loan_id" in sql for sql in checks)
        command.downgrade(alembic_config(settings), "0054_f75_loan_payments")
        assert "property_item_id" not in {
            column["name"] for column in inspect(engine).get_columns("loans")
        }
        assert "loan_id" not in {
            column["name"] for column in inspect(engine).get_columns("scheduled_items")
        }
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0057_loan_import_sources_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'loan_import_sources.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        checks = {
            check.get("sqltext") or ""
            for check in inspect(engine).get_check_constraints("import_batches")
        }
        source_check = next(sql for sql in checks if "source IN" in sql)
        assert "reference_rate_values_csv" in source_check
        assert "installment_plans_csv" in source_check
        command.downgrade(alembic_config(settings), "0056_f77_installment_plans")
        checks = {
            check.get("sqltext") or ""
            for check in inspect(engine).get_check_constraints("import_batches")
        }
        source_check = next(sql for sql in checks if "source IN" in sql)
        assert "reference_rate_values_csv" not in source_check
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0056_installment_plans_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'installment_plans.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        columns = {column["name"]: column for column in inspector.get_columns("installment_plans")}
        assert set(columns) >= {
            "workspace_id",
            "loan_id",
            "category_id",
            "installment_minor",
            "remaining_count",
            "end_date",
            "closed_at",
        }
        checks = {
            check.get("sqltext") or ""
            for check in inspector.get_check_constraints("installment_plans")
        }
        assert any("installment_minor" in sql for sql in checks)
        assert any("remaining_count" in sql for sql in checks)
        loan_checks = {
            check.get("sqltext") or "" for check in inspector.get_check_constraints("loans")
        }
        assert any("installment_plan" in sql for sql in loan_checks)
        command.downgrade(alembic_config(settings), "0055_f76_loan_integrations")
        assert "installment_plans" not in set(inspect(engine).get_table_names())
        loan_checks = {
            check.get("sqltext") or "" for check in inspect(engine).get_check_constraints("loans")
        }
        assert not any("installment_plan" in sql for sql in loan_checks)
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0059_fire_scenarios_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'fire_scenarios.db'}",
    )
    command.upgrade(alembic_config(settings), "0059_f81_fire_scenarios")
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        scenario_columns = {column["name"] for column in inspector.get_columns("fire_scenarios")}
        assert set(scenario_columns) >= {
            "workspace_id",
            "name",
            "name_key",
            "currency",
            "birth_year",
            "start_year",
            "inflation_bp",
            "real_return_bp",
            "income_growth_bp",
            "stop_working_age",
            "horizon_age",
            "rule",
            "swr_bp",
            "income_mode",
            "income_manual_minor",
            "expenses_mode",
            "expenses_manual_minor",
            "portfolio_mode",
            "portfolio_manual_minor",
            "is_default",
            "archived_at",
        }
        checks = {
            check.get("sqltext") or ""
            for check in inspector.get_check_constraints("fire_scenarios")
        }
        assert any("horizon_age > start_year - birth_year" in sql for sql in checks)
        assert any("swr_bp" in sql and "returns_cover_expenses" in sql for sql in checks)
        assert any("NOT (is_default AND archived_at IS NOT NULL)" in sql for sql in checks)
        is_default_column = next(
            column
            for column in inspector.get_columns("fire_scenarios")
            if column["name"] == "is_default"
        )
        assert is_default_column["default"] is not None
        indexes = {index["name"] for index in inspector.get_indexes("fire_scenarios")}
        assert {
            "uq_fire_scenarios_active_name_key",
            "uq_fire_scenarios_active_default",
        } <= indexes

        contribution_columns = {
            column["name"] for column in inspector.get_columns("fire_contributions")
        }
        assert {"scenario_id", "year", "net_amount_minor"} <= contribution_columns
        contribution_checks = {
            check.get("sqltext") or ""
            for check in inspector.get_check_constraints("fire_contributions")
        }
        assert any("net_amount_minor BETWEEN -" in sql for sql in contribution_checks)

        event_columns = {column["name"] for column in inspector.get_columns("fire_events")}
        assert {"scenario_id", "year", "kind", "amount_minor", "label"} <= event_columns
        event_checks = {
            check.get("sqltext") or "" for check in inspector.get_check_constraints("fire_events")
        }
        assert any("expense_change" in sql for sql in event_checks)

        command.downgrade(alembic_config(settings), "0058_loan_mixed_rate_timeline")
        tables = set(inspect(engine).get_table_names())
        assert not {"fire_scenarios", "fire_contributions", "fire_events"} & tables
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0062_fire_archive_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'fire_archive.db'}",
    )
    command.upgrade(alembic_config(settings), "0062_f86_fire_archive")
    engine = create_database_engine(settings.database_url or "")
    tables_and_indexes = (
        ("fire_scenarios", "uq_fire_scenarios_import_key"),
        ("fire_contributions", "uq_fire_contributions_import_key"),
        ("fire_events", "uq_fire_events_import_key"),
        ("fire_expense_exclusions", "uq_fire_expense_exclusions_import_key"),
    )
    try:
        inspector = inspect(engine)
        for table, index_name in tables_and_indexes:
            column = next(
                column for column in inspector.get_columns(table) if column["name"] == "import_key"
            )
            assert column["nullable"] is True
            assert isinstance(column["type"], String)
            assert column["type"].length == 67
            index = next(
                index for index in inspector.get_indexes(table) if index["name"] == index_name
            )
            assert index["unique"]
            assert index["column_names"] == ["workspace_id", "import_key"]

        with engine.connect() as connection:
            index_sql = dict(
                connection.exec_driver_sql(
                    "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name IN "
                    "('fire_scenarios', 'fire_contributions', 'fire_events', "
                    "'fire_expense_exclusions')"
                ).all()
            )
        for _table, index_name in tables_and_indexes:
            assert "UNIQUE" in index_sql[index_name]
            assert "WHERE import_key IS NOT NULL" in index_sql[index_name]

        command.downgrade(alembic_config(settings), "0061_f710_loan_tranches")
        inspector = inspect(engine)
        for table, index_name in tables_and_indexes:
            columns = {column["name"] for column in inspector.get_columns(table)}
            assert "import_key" not in columns
            indexes = {index["name"] for index in inspector.get_indexes(table)}
            assert index_name not in indexes
        loan_columns = {column["name"] for column in inspector.get_columns("loans")}
        assert {"drawdown_mode", "interest_only_months"} <= loan_columns

        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0060_fire_expense_exclusions_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'fire_exclusions.db'}",
    )
    command.upgrade(alembic_config(settings), "0060_f84_fire_expense_exclusions")
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        columns = {column["name"] for column in inspector.get_columns("fire_expense_exclusions")}
        assert columns >= {
            "workspace_id",
            "scenario_id",
            "category_id",
            "created_at",
            "updated_at",
        }
        unique = {
            constraint["name"]
            for constraint in inspector.get_unique_constraints("fire_expense_exclusions")
        }
        assert "uq_fire_expense_exclusions_workspace_scenario_category" in unique
        indexes = {index["name"] for index in inspector.get_indexes("fire_expense_exclusions")}
        assert "ix_fire_expense_exclusions_workspace_scenario" in indexes
        foreign_keys = {
            (key["referred_table"], tuple(key["constrained_columns"]))
            for key in inspector.get_foreign_keys("fire_expense_exclusions")
        }
        assert ("fire_scenarios", ("workspace_id", "scenario_id")) in foreign_keys
        assert ("categories", ("workspace_id", "category_id")) in foreign_keys

        event_columns = {column["name"] for column in inspector.get_columns("fire_events")}
        assert "source_loan_id" in event_columns
        event_indexes = {index["name"] for index in inspector.get_indexes("fire_events")}
        assert "ix_fire_events_workspace_source_loan" in event_indexes
        event_foreign_keys = {
            (key["referred_table"], tuple(key["constrained_columns"]))
            for key in inspector.get_foreign_keys("fire_events")
        }
        assert ("loans", ("workspace_id", "source_loan_id")) in event_foreign_keys

        command.downgrade(alembic_config(settings), "0059_f81_fire_scenarios")
        inspector = inspect(engine)
        assert "fire_expense_exclusions" not in set(inspector.get_table_names())
        downgraded_event_columns = {
            column["name"] for column in inspector.get_columns("fire_events")
        }
        assert "source_loan_id" not in downgraded_event_columns
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0061_loan_tranches_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'loan_tranches.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        inspector = inspect(engine)
        loan_columns = {column["name"] for column in inspector.get_columns("loans")}
        assert {"drawdown_mode", "interest_only_months"} <= loan_columns
        checks = {check.get("sqltext") or "" for check in inspector.get_check_constraints("loans")}
        assert any("drawdown_mode IN ('full_at_origination', 'tranches')" in sql for sql in checks)
        assert any("interest_only_months" in sql for sql in checks)

        transfer_columns = {column["name"] for column in inspector.get_columns("loan_transfers")}
        assert transfer_columns >= {
            "id",
            "workspace_id",
            "loan_id",
            "date",
            "amount_minor",
            "note",
            "created_at",
            "updated_at",
        }
        indexes = {index["name"] for index in inspector.get_indexes("loan_transfers")}
        assert "ix_loan_transfers_workspace_id" in indexes
        assert "ix_loan_transfers_workspace_loan_date" in indexes
        unique = {
            constraint["name"] for constraint in inspector.get_unique_constraints("loan_transfers")
        }
        assert "uq_loan_transfers_workspace_id_id" in unique
        foreign_keys = {
            (key["referred_table"], tuple(key["constrained_columns"]))
            for key in inspector.get_foreign_keys("loan_transfers")
        }
        assert ("workspaces", ("workspace_id",)) in foreign_keys
        assert ("loans", ("workspace_id", "loan_id")) in foreign_keys

        command.downgrade(alembic_config(settings), "0060_f84_fire_expense_exclusions")
        inspector = inspect(engine)
        assert "loan_transfers" not in set(inspector.get_table_names())
        downgraded = {column["name"] for column in inspector.get_columns("loans")}
        assert "drawdown_mode" not in downgraded
        assert "interest_only_months" not in downgraded

        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0063_keeps_contribution_identity_and_drops_loan_payoff_events(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'one_plan_rows.db'}",
    )
    command.upgrade(alembic_config(settings), "0062_f86_fire_archive")
    engine = create_database_engine(settings.database_url or "")
    workspace = "11111111111141118111111111111111"
    first = "22222222222242228222222222222222"
    second = "33333333333343338333333333333333"
    contribution = "44444444444444448444444444444444"
    cash_event = "55555555555545558555555555555555"
    payoff_event = "66666666666646668666666666666666"
    loan = "77777777777747778777777777777777"
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces "
                "(id, name, base_currency, locale, timezone, require_two_factor, "
                "auto_copy_plan, taxes_enabled, upcoming_days, investment_cost_basis, "
                "created_at, updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', 0, 0, 0, 30, "
                "'average', '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (workspace,),
            )
            connection.exec_driver_sql(
                "INSERT INTO loans "
                "(name, kind, currency, first_payment_date, term_months, payment_day, rate_mode, "
                "overpayment_mode, overpayment_strategy, id, created_at, updated_at, workspace_id) "
                "VALUES ('Mortgage', 'annuity', 'EUR', '2026-05-01', 12, 5, 'fixed', 'none', "
                "'reduce_term', ?, '2026-01-01 00:00:00', '2026-01-01 00:00:00', ?)",
                (loan, workspace),
            )
            for scenario_id, name in ((first, "First plan"), (second, "Second plan")):
                connection.exec_driver_sql(
                    "INSERT INTO fire_scenarios "
                    "(id, workspace_id, name, name_key, currency, birth_year, start_year, "
                    "inflation_bp, real_return_bp, income_growth_bp, stop_working_age, "
                    "horizon_age, rule, swr_bp, income_mode, income_manual_minor, expenses_mode, "
                    "expenses_manual_minor, portfolio_mode, portfolio_manual_minor, is_default, "
                    "archived_at, created_at, updated_at) VALUES "
                    "(?, ?, ?, ?, 'EUR', 1985, 2026, 250, 500, 300, 55, 90, "
                    "'returns_cover_expenses', NULL, 'manual', 500000, 'manual', 300000, "
                    "'manual', 10000000, ?, NULL, '2026-01-01 00:00:00', "
                    "'2026-01-01 00:00:00')",
                    (scenario_id, workspace, name, name.casefold(), scenario_id == first),
                )
            connection.exec_driver_sql(
                "INSERT INTO fire_contributions "
                "(id, workspace_id, scenario_id, year, net_amount_minor, import_key, created_at, "
                "updated_at) VALUES (?, ?, ?, 2027, 120000, ?, '2025-06-01 01:02:03', "
                "'2025-06-02 04:05:06')",
                (contribution, workspace, first, f"id:{contribution}"),
            )
            connection.exec_driver_sql(
                "INSERT INTO fire_events "
                "(id, workspace_id, scenario_id, year, kind, amount_minor, label, import_key, "
                "created_at, updated_at) VALUES (?, ?, ?, 2030, 'cash', -500000, 'Renovation', "
                "?, '2025-07-01 00:00:00', '2025-07-02 00:00:00')",
                (cash_event, workspace, first, f"id:{cash_event}"),
            )
            connection.exec_driver_sql(
                "INSERT INTO fire_events "
                "(id, workspace_id, scenario_id, year, kind, amount_minor, label, "
                "source_loan_id, created_at, updated_at) VALUES (?, ?, ?, 2029, "
                "'expense_change', -100000, 'Loan repaid', ?, "
                "'2025-08-01 00:00:00', '2025-08-02 00:00:00')",
                (payoff_event, workspace, first, loan),
            )

        upgrade_database(settings)

        with engine.connect() as connection:
            scenarios = connection.exec_driver_sql(
                "SELECT id, is_live, legacy FROM fire_scenarios ORDER BY id"
            ).all()
            assert [row[0] for row in scenarios] == [first, second]
            assert all(row[1] == 0 for row in scenarios)
            assert "First plan" in scenarios[0][2] and "Second plan" in scenarios[1][2]
            event = connection.exec_driver_sql(
                "SELECT id, kind, label, import_key, created_at, updated_at FROM fire_events "
                "WHERE kind = 'saving_override'"
            ).one()
            assert event[0] == contribution
            assert event[1] == "saving_override"
            assert event[2] == "Saving override"
            assert event[3] == f"id:{contribution}"
            assert str(event[4]).startswith("2025-06-01 01:02:03")
            assert str(event[5]).startswith("2025-06-02 04:05:06")
            assert (
                connection.exec_driver_sql(
                    "SELECT COUNT(*) FROM fire_events WHERE id = ?", (payoff_event,)
                ).scalar_one()
                == 0
            )
            assert (
                connection.exec_driver_sql(
                    "SELECT COUNT(*) FROM fire_events WHERE id = ?", (cash_event,)
                ).scalar_one()
                == 1
            )

        with engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE fire_scenarios SET is_live = 1, legacy = NULL WHERE id = ?", (first,)
            )
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE fire_scenarios SET is_live = 1, legacy = NULL WHERE id = ?", (second,)
            )
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO fire_events "
                "(id, workspace_id, scenario_id, year, kind, amount_minor, label, created_at, "
                "updated_at) VALUES "
                "('88888888888848888888888888888888', ?, ?, 2027, 'saving_override', 1, "
                "'Duplicate', '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (workspace, first),
            )
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0063_f88_one_plan_migration_backfills_and_is_lossily_reversible(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'one_plan.db'}",
    )
    command.upgrade(alembic_config(settings), "0062_f86_fire_archive")
    engine = create_database_engine(settings.database_url or "")
    workspace_id = "11111111111141118111111111111111"
    scenario_id = "22222222222242228222222222222222"
    contribution_id = "33333333333343338333333333333333"
    event_id = "44444444444444448444444444444444"
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces "
                "(id, name, base_currency, locale, timezone, require_two_factor, "
                "auto_copy_plan, taxes_enabled, upcoming_days, investment_cost_basis, "
                "created_at, updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', 0, 0, 0, 30, "
                "'average', '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (workspace_id,),
            )
            connection.exec_driver_sql(
                "INSERT INTO fire_scenarios "
                "(id, workspace_id, name, name_key, currency, birth_year, start_year, "
                "inflation_bp, real_return_bp, income_growth_bp, stop_working_age, horizon_age, "
                "rule, swr_bp, income_mode, income_manual_minor, expenses_mode, "
                "expenses_manual_minor, portfolio_mode, portfolio_manual_minor, is_default, "
                "archived_at, created_at, updated_at) VALUES "
                "(?, ?, 'Old plan', 'old plan', 'EUR', 1985, 2026, 250, 500, 300, 55, 90, "
                "'returns_cover_expenses', NULL, 'manual', 500000, 'manual', 300000, 'manual', "
                "10000000, 1, NULL, '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (scenario_id, workspace_id),
            )
            connection.exec_driver_sql(
                "INSERT INTO fire_contributions "
                "(id, workspace_id, scenario_id, year, net_amount_minor, created_at, updated_at) "
                "VALUES (?, ?, ?, 2027, 120000, '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (contribution_id, workspace_id, scenario_id),
            )
            connection.exec_driver_sql(
                "INSERT INTO fire_events "
                "(id, workspace_id, scenario_id, year, kind, amount_minor, label, created_at, "
                "updated_at) VALUES (?, ?, ?, 2030, 'cash', -500000, 'Renovation', "
                "'2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (event_id, workspace_id, scenario_id),
            )
        upgrade_database(settings)
        inspector = inspect(engine)
        scenario_columns = {column["name"] for column in inspector.get_columns("fire_scenarios")}
        assert {
            "income_minor",
            "expenses_minor",
            "portfolio_minor",
            "needs_review",
            "is_live",
            "legacy",
        } <= scenario_columns
        assert (
            not {
                "name",
                "name_key",
                "start_year",
                "is_default",
                "archived_at",
                "income_mode",
                "expenses_mode",
                "portfolio_mode",
                "income_manual_minor",
            }
            & scenario_columns
        )
        event_columns = {column["name"] for column in inspector.get_columns("fire_events")}
        assert "source_loan_id" not in event_columns
        tables = set(inspector.get_table_names())
        assert not {"fire_contributions", "fire_expense_exclusions"} & tables
        indexes = {index["name"] for index in inspector.get_indexes("fire_scenarios")}
        assert "uq_fire_scenarios_live_workspace" in indexes
        event_indexes = {index["name"] for index in inspector.get_indexes("fire_events")}
        assert "uq_fire_events_saving_override" in event_indexes
        event_checks = {
            check.get("sqltext") or "" for check in inspector.get_check_constraints("fire_events")
        }
        assert any("saving_override" in sql for sql in event_checks)

        with engine.connect() as connection:
            rows = connection.exec_driver_sql(
                "SELECT is_live, needs_review, income_minor, legacy FROM fire_scenarios"
            ).all()
            assert len(rows) == 1
            assert rows[0][0] == 0
            assert rows[0][1] == 1
            assert rows[0][2] == 500000
            assert "Old plan" in rows[0][3]
            events = connection.exec_driver_sql(
                "SELECT kind, amount_minor, label FROM fire_events ORDER BY year"
            ).all()
            assert events == [
                ("saving_override", 120000, "Saving override"),
                ("cash", -500000, "Renovation"),
            ]

        check_database_migrations(settings)
        command.downgrade(alembic_config(settings), "0062_f86_fire_archive")
        inspector = inspect(engine)
        assert "fire_contributions" in set(inspector.get_table_names())
        assert "fire_expense_exclusions" in set(inspector.get_table_names())
        scenario_columns = {column["name"] for column in inspector.get_columns("fire_scenarios")}
        assert "name" in scenario_columns and "start_year" in scenario_columns
        event_columns = {column["name"] for column in inspector.get_columns("fire_events")}
        assert "source_loan_id" in event_columns
        with engine.connect() as connection:
            contribution = connection.exec_driver_sql(
                "SELECT net_amount_minor FROM fire_contributions"
            ).one()
            assert contribution[0] == 120000
        upgrade_database(settings)
        assert database_is_at_head(settings)
    finally:
        engine.dispose()


def test_0064_fire_loan_settings_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'fire_loan_settings.db'}",
    )
    command.upgrade(alembic_config(settings), "0063_f88_one_fire_plan")
    engine = create_database_engine(settings.database_url or "")
    try:
        assert "fire_loan_settings" not in set(inspect(engine).get_table_names())
        command.upgrade(alembic_config(settings), "0064_f812_fire_loan_settings")
        inspector = inspect(engine)
        columns = {column["name"] for column in inspector.get_columns("fire_loan_settings")}
        assert {"id", "workspace_id", "scenario_id", "loan_id", "included"} <= columns
        unique = {
            constraint["name"]
            for constraint in inspector.get_unique_constraints("fire_loan_settings")
        }
        assert "uq_fire_loan_settings_plan_loan" in unique
        foreign_keys = {
            (tuple(key["constrained_columns"]), key["referred_table"])
            for key in inspector.get_foreign_keys("fire_loan_settings")
        }
        assert (("workspace_id", "scenario_id"), "fire_scenarios") in foreign_keys
        assert (("workspace_id", "loan_id"), "loans") in foreign_keys
        command.downgrade(alembic_config(settings), "0063_f88_one_fire_plan")
        assert "fire_loan_settings" not in set(inspect(engine).get_table_names())
        command.upgrade(alembic_config(settings), "0064_f812_fire_loan_settings")
        assert "fire_loan_settings" in set(inspect(engine).get_table_names())
        upgrade_database(settings)
        assert database_is_at_head(settings)
    finally:
        engine.dispose()


def test_0068_work_logs_import_source_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'work_logs_import.db'}",
    )
    upgrade_database(settings)
    engine = create_database_engine(settings.database_url or "")
    try:
        checks = {
            check.get("sqltext") or ""
            for check in inspect(engine).get_check_constraints("import_batches")
        }
        source_check = next(sql for sql in checks if "source IN" in sql)
        assert "work_logs_csv" in source_check
        command.downgrade(alembic_config(settings), "0067_f91_dashboard")
        checks = {
            check.get("sqltext") or ""
            for check in inspect(engine).get_check_constraints("import_batches")
        }
        source_check = next(sql for sql in checks if "source IN" in sql)
        assert "work_logs_csv" not in source_check
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0067_dashboard_preferences_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'dashboard.db'}",
    )
    command.upgrade(alembic_config(settings), "0066_f821_horizon_rule")
    engine = create_database_engine(settings.database_url or "")
    try:
        assert "dashboard_preferences" not in set(inspect(engine).get_table_names())
        command.upgrade(alembic_config(settings), "0067_f91_dashboard")
        inspector = inspect(engine)
        columns = {column["name"] for column in inspector.get_columns("dashboard_preferences")}
        assert {"id", "workspace_id", "user_id", "widgets", "customised_at"} <= columns
        unique = {
            constraint["name"]
            for constraint in inspector.get_unique_constraints("dashboard_preferences")
        }
        assert "uq_dashboard_preferences_workspace_user" in unique
        command.downgrade(alembic_config(settings), "0066_f821_horizon_rule")
        assert "dashboard_preferences" not in set(inspect(engine).get_table_names())
        command.upgrade(alembic_config(settings), "head")
        assert database_is_at_head(settings)
    finally:
        engine.dispose()


def test_0070_home_widget_settings_migration_backfills_and_reverses(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'home_settings.db'}",
    )
    command.upgrade(alembic_config(settings), "0068_f38_work_logs_import")
    engine = create_database_engine(settings.database_url or "")
    workspace_id = "11111111111141118111111111111111"
    user_id = "22222222222242228222222222222222"
    preference_id = "33333333333343338333333333333333"
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces (id, name, base_currency, locale, timezone, "
                "created_at, updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', "
                "'2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (workspace_id,),
            )
            connection.exec_driver_sql(
                "INSERT INTO users (id, email, display_name, locale, theme, is_active, "
                "is_instance_admin, created_at, updated_at) VALUES (?, 'a@example.com', 'A', "
                "'en', 'system', 1, 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (user_id,),
            )
            connection.exec_driver_sql(
                "INSERT INTO dashboard_preferences "
                "(id, workspace_id, user_id, widgets, customised_at, created_at, updated_at) "
                "VALUES (?, ?, ?, '[\"month-in-out\"]', NULL, '2026-01-01 00:00:00', "
                "'2026-01-01 00:00:00')",
                (preference_id, workspace_id, user_id),
            )
        command.upgrade(alembic_config(settings), "head")
        inspector = inspect(engine)
        columns = {
            column["name"]: column for column in inspector.get_columns("dashboard_preferences")
        }
        assert columns["upcoming_limit"]["nullable"] is False
        assert columns["portfolio_range"]["nullable"] is False
        checks = {
            check["name"] for check in inspector.get_check_constraints("dashboard_preferences")
        }
        assert "ck_dashboard_preferences_upcoming_limit_valid" in checks
        assert "ck_dashboard_preferences_portfolio_range_valid" in checks
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT upcoming_limit, portfolio_range FROM dashboard_preferences WHERE id = ?",
                (preference_id,),
            ).one()
        assert row == (10, "1y")

        command.downgrade(alembic_config(settings), "0068_f38_work_logs_import")
        downgraded = {
            column["name"] for column in inspect(engine).get_columns("dashboard_preferences")
        }
        assert "upcoming_limit" not in downgraded and "portfolio_range" not in downgraded
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_loan_migrations_preserve_existing_terms_and_payments_through_downgrade(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'loan_reconciliation.db'}",
    )
    previous = "0073_income_click_units"
    command.upgrade(alembic_config(settings), previous)
    engine = create_database_engine(settings.database_url or "")
    workspace = "11111111111141118111111111111111"
    loan = "22222222222242228222222222222222"
    payment = "33333333333343338333333333333333"
    timestamp = "2026-01-01 00:00:00"
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces "
                "(id, name, base_currency, locale, timezone, require_two_factor, "
                "auto_copy_plan, taxes_enabled, upcoming_days, investment_cost_basis, "
                "created_at, updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', 0, 0, 0, 30, "
                "'average', ?, ?)",
                (workspace, timestamp, timestamp),
            )
            connection.exec_driver_sql(
                "INSERT INTO loans "
                "(name, kind, currency, first_payment_date, term_months, payment_day, rate_mode, "
                "day_count, overpayment_mode, overpayment_strategy, id, created_at, updated_at, "
                "workspace_id) VALUES ('Mortgage', 'annuity', 'EUR', '2026-02-01', 12, 1, 'fixed', "
                "'actual_365', 'none', 'reduce_term', ?, ?, ?, ?)",
                (loan, timestamp, timestamp, workspace),
            )
            connection.exec_driver_sql(
                "INSERT INTO loan_payments "
                "(id, workspace_id, loan_id, date, kind, total_minor, principal_minor, "
                "interest_minor, costs_minor, overpayment_minor, note, created_at, updated_at) "
                "VALUES (?, ?, ?, '2026-02-01', 'overpayment', 10000, 0, 0, 0, 10000, '', ?, ?)",
                (payment, workspace, loan, timestamp, timestamp),
            )
        command.upgrade(alembic_config(settings), "0075_actual_365_payment_mode")
        with engine.connect() as connection:
            assert connection.exec_driver_sql(
                "SELECT id, total_minor, planned_overpayment_id FROM loan_payments"
            ).one() == (payment, 10000, None)
            assert connection.exec_driver_sql(
                "SELECT day_count, actual_365_payment_mode FROM loans"
            ).one() == ("actual_365", "legacy")
            with pytest.raises(IntegrityError):
                connection.exec_driver_sql("UPDATE loans SET actual_365_payment_mode = 'unknown'")
            assert not connection.exec_driver_sql("PRAGMA foreign_key_check").all()
        command.downgrade(alembic_config(settings), previous)
        with engine.connect() as connection:
            assert connection.exec_driver_sql(
                "SELECT id, total_minor FROM loan_payments"
            ).one() == (payment, 10000)
            assert connection.exec_driver_sql("SELECT day_count FROM loans").scalar_one() == (
                "actual_365"
            )
        assert "actual_365_payment_mode" not in {
            column["name"] for column in inspect(engine).get_columns("loans")
        }
        assert "planned_overpayment_id" not in {
            column["name"] for column in inspect(engine).get_columns("loan_payments")
        }
    finally:
        engine.dispose()


def test_0076_workspace_accent_defaults_existing_workspaces_and_downgrades(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'workspace_accent.db'}",
    )
    previous = "0075_actual_365_payment_mode"
    config = alembic_config(settings)
    command.upgrade(config, previous)
    engine = create_database_engine(settings.database_url or "")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces "
                "(id, name, base_currency, locale, timezone, created_at, updated_at) VALUES "
                "('11111111111141118111111111111111', 'Home', 'EUR', 'en', 'UTC', "
                "'2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
        command.upgrade(config, "0076_workspace_accent")
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT accent FROM workspaces").scalar_one() == (
                "default"
            )
            with pytest.raises(IntegrityError):
                connection.exec_driver_sql("UPDATE workspaces SET accent = 'unknown'")
            assert not connection.exec_driver_sql("PRAGMA foreign_key_check").all()
        with engine.begin() as connection:
            connection.exec_driver_sql("UPDATE workspaces SET accent = 'blue'")
        command.upgrade(config, "0077_accent_reference_palette")
        with engine.begin() as connection:
            assert connection.exec_driver_sql("SELECT accent FROM workspaces").scalar_one() == (
                "default"
            )
            connection.exec_driver_sql("UPDATE workspaces SET accent = 'orange'")
            assert not connection.exec_driver_sql("PRAGMA foreign_key_check").all()
        command.downgrade(config, "0076_workspace_accent")
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT accent FROM workspaces").scalar_one() == (
                "amber"
            )
        command.downgrade(config, previous)
        assert "accent" not in {
            column["name"] for column in inspect(engine).get_columns("workspaces")
        }
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT name FROM workspaces").scalar_one() == "Home"
    finally:
        engine.dispose()


def test_0073_income_click_units_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'income_click_units.db'}",
    )
    command.upgrade(alembic_config(settings), "0072_f1111_session_prune")
    engine = create_database_engine(settings.database_url or "")
    try:
        columns = {column["name"] for column in inspect(engine).get_columns("income_sources")}
        assert "default_units_per_click" not in columns
        command.upgrade(alembic_config(settings), "0073_income_click_units")
        columns = {column["name"] for column in inspect(engine).get_columns("income_sources")}
        assert "default_units_per_click" in columns
        command.downgrade(alembic_config(settings), "0072_f1111_session_prune")
        columns = {column["name"] for column in inspect(engine).get_columns("income_sources")}
        assert "default_units_per_click" not in columns
    finally:
        engine.dispose()


def test_0071_home_widget_split_migration_adds_the_net_worth_range(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'home_split.db'}",
    )
    command.upgrade(alembic_config(settings), "0070_f91_home_preferences")
    engine = create_database_engine(settings.database_url or "")
    workspace_id = "11111111111141118111111111111111"
    user_id = "22222222222242228222222222222222"
    preference_id = "33333333333343338333333333333333"
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO workspaces (id, name, base_currency, locale, timezone, "
                "created_at, updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', "
                "'2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (workspace_id,),
            )
            connection.exec_driver_sql(
                "INSERT INTO users (id, email, display_name, locale, theme, is_active, "
                "is_instance_admin, created_at, updated_at) VALUES (?, 'a@example.com', 'A', "
                "'en', 'system', 1, 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
                (user_id,),
            )
            connection.exec_driver_sql(
                "INSERT INTO dashboard_preferences "
                "(id, workspace_id, user_id, widgets, customised_at, created_at, updated_at) "
                "VALUES (?, ?, ?, '[]', NULL, '2026-01-01 00:00:00', "
                "'2026-01-01 00:00:00')",
                (preference_id, workspace_id, user_id),
            )
        command.upgrade(alembic_config(settings), "head")
        inspector = inspect(engine)
        columns = {
            column["name"]: column for column in inspector.get_columns("dashboard_preferences")
        }
        assert columns["net_worth_range"]["nullable"] is False
        checks = {
            check["name"] for check in inspector.get_check_constraints("dashboard_preferences")
        }
        assert "ck_dashboard_preferences_net_worth_range_valid" in checks
        with engine.connect() as connection:
            value = connection.exec_driver_sql(
                "SELECT net_worth_range FROM dashboard_preferences WHERE id = ?",
                (preference_id,),
            ).scalar_one()
        assert value == "1y"

        command.downgrade(alembic_config(settings), "0070_f91_home_preferences")
        downgraded = {
            column["name"] for column in inspect(engine).get_columns("dashboard_preferences")
        }
        assert "net_worth_range" not in downgraded
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0065_f912_sidebar_items_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'sidebar_items.db'}",
    )
    command.upgrade(alembic_config(settings), "0064_f812_fire_loan_settings")
    engine = create_database_engine(settings.database_url or "")
    try:
        columns = {column["name"] for column in inspect(engine).get_columns("users")}
        assert "sidebar_items" not in columns
        command.upgrade(alembic_config(settings), "0065_f912_sidebar_items")
        upgraded = {column["name"]: column for column in inspect(engine).get_columns("users")}
        assert "sidebar_items" in upgraded
        assert upgraded["sidebar_items"]["nullable"] is True
        command.downgrade(alembic_config(settings), "0064_f812_fire_loan_settings")
        downgraded = {column["name"] for column in inspect(engine).get_columns("users")}
        assert "sidebar_items" not in downgraded
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_0069_f94_backups_migration_is_reversible(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'backups.db'}",
    )
    command.upgrade(alembic_config(settings), "0068_f38_work_logs_import")
    engine = create_database_engine(settings.database_url or "")
    try:
        assert "backup_runs" not in set(inspect(engine).get_table_names())
        command.upgrade(alembic_config(settings), "0069_f94_backups")
        inspector = inspect(engine)
        assert "backup_runs" in set(inspector.get_table_names())
        columns = {column["name"] for column in inspector.get_columns("instance_settings")}
        assert {
            "backup_daily_retention",
            "backup_weekly_retention",
            "backup_monthly_retention",
        } <= columns
        with engine.connect() as connection:
            defaults = connection.exec_driver_sql(
                "SELECT backup_daily_retention, backup_weekly_retention, "
                "backup_monthly_retention FROM instance_settings WHERE id = 1"
            ).one()
        assert tuple(defaults) == (7, 4, 6)

        command.downgrade(alembic_config(settings), "0068_f38_work_logs_import")
        inspector = inspect(engine)
        assert "backup_runs" not in set(inspector.get_table_names())
        columns = {column["name"] for column in inspector.get_columns("instance_settings")}
        assert (
            not {
                "backup_daily_retention",
                "backup_weekly_retention",
                "backup_monthly_retention",
            }
            & columns
        )
        upgrade_database(settings)
        assert database_is_at_head(settings)
        check_database_migrations(settings)
    finally:
        engine.dispose()


def test_email_migration_preserves_reminder_choices_and_dedupe_without_destinations(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite:///{tmp_path / 'legacy-email.db'}"
    settings = Settings(_env_file=None, data_dir=tmp_path, database_url=database_url)
    config = alembic_config(settings)
    command.upgrade(config, "0078_api_tokens")
    engine = create_database_engine(database_url)
    workspace_id = "1" * 32
    stamp = "2026-03-01 08:00:00"
    users = ["2" * 32, "3" * 32, "4" * 32]
    channels = ["5" * 32, "6" * 32, "7" * 32]
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO workspaces (id, name, base_currency, locale, timezone, "
                "created_at, updated_at) VALUES (?, 'Home', 'EUR', 'en', 'UTC', ?, ?)",
                (workspace_id, stamp, stamp),
            )
            for index, user_id in enumerate(users):
                conn.exec_driver_sql(
                    "INSERT INTO users (id, email, display_name, locale, theme, is_active, "
                    "is_instance_admin, created_at, updated_at) "
                    "VALUES (?, ?, 'Member', 'en', 'system', 1, 0, ?, ?)",
                    (user_id, f"member{index}@example.test", stamp, stamp),
                )
                conn.exec_driver_sql(
                    "INSERT INTO memberships (id, workspace_id, user_id, role, created_at, "
                    "updated_at) VALUES (?, ?, ?, 'viewer', ?, ?)",
                    (f"{index + 10:032x}", workspace_id, user_id, stamp, stamp),
                )
            for channel, user in zip(channels, (users[1], users[2], users[2]), strict=True):
                conn.exec_driver_sql(
                    "INSERT INTO notification_channels (id, workspace_id, user_id, name, "
                    "url_encrypted, scheme, service_name, enabled, mode, digest_time, "
                    "default_lead_days, notify_due_soon, notify_overdue, notify_work_logs, "
                    "include_amounts, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'Phone', 'old-test-secret', 'ntfy', 'ntfy', 1, "
                    "'per_item', '09:30:00', 5, 1, 0, 0, 1, ?, ?)",
                    (channel, workspace_id, user, stamp, stamp),
                )
            for index, (channel, status) in enumerate(
                zip(channels, ("sent", "sending", "sent"), strict=True)
            ):
                conn.exec_driver_sql(
                    "INSERT INTO notification_log (id, workspace_id, channel_id, kind, "
                    "subject_key, sent_on, status, attempted_at, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'overdue', 'occurrence', '2026-03-01', ?, ?, ?, ?)",
                    (f"{index + 20:032x}", workspace_id, channel, status, stamp, stamp, stamp),
                )

        upgrade_database(settings)
        check_database_migrations(settings)
        tables = set(inspect(engine).get_table_names())
        assert not {"notification_channels", "notification_log"} & tables
        with engine.connect() as conn:
            assert conn.exec_driver_sql(
                "SELECT user_id, enabled, mode, digest_time, default_lead_days, include_amounts, "
                "migration_notice FROM notification_preferences ORDER BY user_id"
            ).all() == [
                (users[1], 0, "per_item", "09:30:00", 5, 1, "prefilled"),
                (users[2], 0, "digest", "08:00:00", 3, 0, "defaults"),
            ]
            assert conn.exec_driver_sql(
                "SELECT user_id, delivery_id FROM notification_reminder_slots ORDER BY user_id"
            ).all() == [(users[1], None), (users[2], None)]
            assert conn.exec_driver_sql("SELECT count(*) FROM email_deliveries").scalar_one() == 0
            assert (
                conn.exec_driver_sql(
                    "SELECT email_notifications_enabled FROM instance_settings"
                ).scalar_one()
                == 0
            )
        command.downgrade(config, "0078_api_tokens")
        with engine.connect() as conn:
            assert (
                conn.exec_driver_sql("SELECT count(*) FROM notification_channels").scalar_one() == 0
            )
            assert conn.exec_driver_sql("SELECT count(*) FROM notification_log").scalar_one() == 0
    finally:
        engine.dispose()
