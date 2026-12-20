"""F4.4 archive restore and merge through the real services and repositories."""

from __future__ import annotations

import csv
import json
import zipfile
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update

from assetboard.clock import Clock
from assetboard.db.models.identity import AuditEvent, Workspace
from assetboard.db.models.import_batch import ImportBatch
from assetboard.db.models.income import IncomeSource
from assetboard.db.models.ledger import Category
from assetboard.db.repositories import (
    AssetClassRepository,
    AuditEventRepository,
    BondTermsRepository,
    BudgetLineRepository,
    CategoryRepository,
    FxRateRepository,
    InstrumentAllocationRepository,
    InstrumentRepository,
    InvestmentTransactionRepository,
    ItemValuationRepository,
    LoanTransferRepository,
    MonthStateRepository,
    NetWorthCategoryRepository,
    NetWorthItemRepository,
    NetWorthSnapshotRepository,
    PricePointRepository,
    PriceSourceConfigRepository,
    RiskTargetPolicyRepository,
    ScheduledItemRepository,
    TransactionRepository,
)
from assetboard.domain.archive import (
    ArchiveRows,
    AssetClassRow,
    BondTermsRow,
    BudgetLineRow,
    CategoryRow,
    FxRateRow,
    InstallmentPlanRow,
    InstrumentAllocationRow,
    InstrumentRow,
    InvestmentTransactionRow,
    ItemValuationRow,
    LoanBalanceCheckpointRow,
    LoanCostComponentRow,
    LoanOverpaymentRow,
    LoanPaymentRow,
    LoanRateChangeRow,
    LoanRow,
    LoanScenarioRow,
    LoanTransferRow,
    MonthRow,
    NetWorthCategoryRow,
    NetWorthItemRow,
    NetWorthSnapshotRow,
    ParsedArchive,
    PricePointRow,
    PriceSourceConfigRow,
    ReferenceRateRow,
    ReferenceRateValueRow,
    RiskTargetPolicyRow,
    TransactionRow,
    manifest_bytes,
    parse_archive,
    write_archive,
)
from assetboard.domain.categories import SEED, name_key
from assetboard.domain.instruments import ASSET_CLASS_SEED, ASSET_CLASS_SEED_V1
from assetboard.domain.money import Money
from assetboard.domain.months import YearMonth
from assetboard.domain.networth import (
    ASSET_SEED,
    ASSET_SEED_V1,
    ASSET_SEED_V2,
    LIABILITY_SEED,
    SeedNetWorthCategory,
)
from assetboard.domain.networth import SEED as NETWORTH_SEED
from assetboard.i18n import gettext
from assetboard.services.archive import export_workspace, workspace_is_empty
from assetboard.services.categories import seed_into
from assetboard.services.context import PermissionDenied
from assetboard.services.import_archive import _collect_sources, _source_categories
from assetboard.services.import_csv import default_import_adapters
from assetboard.services.imports import (
    ImportAdapterRegistry,
    ImportConfirmationRequired,
    ImportRefused,
    ImportRestoreRequiresArchive,
    ImportRestoreRollbackBlocked,
    ImportRestoreUnavailable,
    apply_import,
    plan_import,
    preview_rollback_import,
    rollback_import,
    update_import_preview,
    upload_import,
)
from assetboard.services.imports import (
    ImportError as ServiceImportError,
)
from assetboard.services.investments import seed_into as investment_seed_into
from assetboard.services.networth import seed_into as networth_seed_into
from assetboard.services.networth import update_category as networth_update_category
from assetboard.services.networth_history import networth_history
from assetboard.services.transactions import get_transaction as get_ledger_transaction
from tests.tenant.workspace_db import WorkspaceDb, workspace_db

EXPORTED_AT = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)
SOURCE = UUID("11111111-1111-4111-8111-111111111111")
FOOD = UUID("22222222-2222-4222-8222-222222222222")
ARCHIVED = UUID("33333333-3333-4333-8333-333333333333")
SALARY = UUID("44444444-4444-4444-8444-444444444444")
NW_VEHICLES = UUID("55555555-5555-4555-8555-555555555555")
NW_CAR = UUID("66666666-6666-4666-8666-666666666666")
NW_BROKERAGE = UUID("77777777-7777-4777-8777-777777777777")
NW_FIRST_VALUE = UUID("88888888-8888-4888-8888-888888888888")
NW_SECOND_VALUE = UUID("99999999-9999-4999-8999-999999999999")
NW_SNAPSHOT = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
NW_LINK = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
AC_STOCKS = UUID("c1c1c1c1-c1c1-4c1c-8c1c-c1c1c1c1c1c1")
AC_BONDS = UUID("c2c2c2c2-c2c2-4c2c-8c2c-c2c2c2c2c2c2")
INSTRUMENT_BOND = UUID("d1d1d1d1-d1d1-4d1d-8d1d-d1d1d1d1d1d1")
ALLOC_STOCKS = UUID("e1e1e1e1-e1e1-4e1e-8e1e-e1e1e1e1e1e1")
ALLOC_BONDS = UUID("e2e2e2e2-e2e2-4e2e-8e2e-e2e2e2e2e2e2")
INVESTMENT_TX = UUID("f1f1f1f1-f1f1-4f1f-8f1f-f1f1f1f1f1f1")
BOND_TERMS = UUID("f2f2f2f2-f2f2-4f2f-8f2f-f2f2f2f2f2f2")
PRICE_POINT = UUID("a1a1a1a1-a1a1-4a1a-8a1a-a1a1a1a1a1a1")
FX_RATE = UUID("a2a2a2a2-a2a2-4a2a-8a2a-a2a2a2a2a2a2")
PROVIDER_CONFIG = UUID("a3a3a3a3-a3a3-4a3a-8a3a-a3a3a3a3a3a3")
DIVIDEND_INCOME = UUID("a4a4a4a4-a4a4-4a4a-8a4a-a4a4a4a4a4a4")
DIVIDEND_TX = UUID("a5a5a5a5-a5a5-4a5a-8a5a-a5a5a5a5a5a5")
RATE = UUID("b0b0b0b0-b0b0-4b0b-8b0b-b0b0b0b0b0b0")
RATE_VALUE = UUID("b1b1b1b1-b1b1-4b1b-8b1b-b1b1b1b1b1b1")
MORTGAGE_LOAN = UUID("b2b2b2b2-b2b2-4b2b-8b2b-b2b2b2b2b2b2")
CAR_LOAN = UUID("b3b3b3b3-b3b3-4b3b-8b3b-b3b3b3b3b3b3")
PLAN_LOAN = UUID("b4b4b4b4-b4b4-4b4b-8b4b-b4b4b4b4b4b4")
RATE_CHANGE = UUID("b5b5b5b5-b5b5-4b5b-8b5b-b5b5b5b5b5b5")
CAR_VARIABLE_CHANGE = UUID("c3c3c3c3-c3c3-4c3c-8c3c-c3c3c3c3c3c3")
CAR_TRANSFER = UUID("c4c4c4c4-c4c4-4c4c-8c4c-c4c4c4c4c4c4")
COST_PERCENT = UUID("b6b6b6b6-b6b6-4b6b-8b6b-b6b6b6b6b6b6")
COST_FIXED = UUID("b7b7b7b7-b7b7-4b7b-8b7b-b7b7b7b7b7b7")
LOAN_OVERPAYMENT = UUID("b8b8b8b8-b8b8-4b8b-8b8b-b8b8b8b8b8b8")
LOAN_PAYMENT = UUID("b9b9b9b9-b9b9-4b9b-8b9b-b9b9b9b9b9b9")
CHECKPOINT = UUID("c0c0c0c0-c0c0-4c0c-8c0c-c0c0c0c0c0c0")
SCENARIO = UUID("c1c1c1c1-c1c1-4c1c-8c1c-c1c1c1c1c1c1")
PLAN = UUID("c2c2c2c2-c2c2-4c2c-8c2c-c2c2c2c2c2c2")
NW_LOANS = UUID("c3c3c3c3-c3c3-4c3c-8c3c-c3c3c3c3c3c3")
NW_MORTGAGE = UUID("c4c4c4c4-c4c4-4c4c-8c4c-c4c4c4c4c4c4")


@pytest.fixture
def db(tmp_path: Path) -> Iterator[WorkspaceDb]:
    for prepared in workspace_db(tmp_path):
        prepared.add_member("own", "owner")
        prepared.add_member("ed", "editor")
        yield prepared


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    path = tmp_path / "data"
    path.mkdir()
    return path


def _adapters() -> ImportAdapterRegistry:
    return ImportAdapterRegistry(default_import_adapters())


def _upload(
    db: WorkspaceDb,
    data_dir: Path,
    content: bytes,
    *,
    ctx: Any | None = None,
    mode: str = "restore",
) -> UUID:
    return upload_import(
        db.factory,
        ctx or db.ctx("own", "owner"),
        data_dir=data_dir,
        filename="archive.zip",
        content=content,
        options={},
        mode=cast("Literal['restore', 'merge']", mode),
    )


def _plan(
    db: WorkspaceDb, data_dir: Path, batch_id: UUID, *, ctx: Any | None = None
) -> dict[str, Any]:
    return plan_import(db.factory, ctx or db.ctx("own", "owner"), data_dir, batch_id, _adapters())


def _apply(
    db: WorkspaceDb,
    data_dir: Path,
    batch_id: UUID,
    *,
    ctx: Any | None = None,
) -> dict[str, Any]:
    return apply_import(
        db.factory,
        ctx or db.ctx("own", "owner"),
        data_dir,
        batch_id,
        _adapters(),
    )


def _archive(rows: ArchiveRows) -> bytes:
    return write_archive(
        rows,
        app_name="AssetBoard",
        app_version="test",
        exported_at=EXPORTED_AT,
        base_currency=str(rows.workspace["base_currency"]),
    )


def _with_version(content: bytes, version: str) -> bytes:
    with zipfile.ZipFile(BytesIO(content)) as source:
        members = {info.filename: source.read(info) for info in source.infolist()}
    manifest = json.loads(members["manifest.json"])
    manifest["format_version"] = version
    members["manifest.json"] = json.dumps(manifest).encode()
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for name, data in members.items():
            target.writestr(name, data)
    return output.getvalue()


def _rows(*, currency: str = "EUR", name: str = "Home") -> ArchiveRows:
    return ArchiveRows(
        workspace={
            "name": name,
            "base_currency": currency,
            "country_code": "PL",
            "timezone": "Europe/Warsaw",
            "locale": "pl",
            "auto_copy_plan": True,
            "taxes_enabled": True,
            "upcoming_days": 30,
            "investment_cost_basis": "fifo",
            "risk_target_policy": {
                "mode": "fixed",
                "safe_bp": 6000,
                "growth_bp": 3000,
                "speculative_bp": 1000,
                "tolerance_bp": 500,
            },
        },
        categories=(
            CategoryRow(str(FOOD), "expense", "Food", "regular", "#4f9d69", 0, None),
            CategoryRow(
                str(ARCHIVED),
                "expense",
                "Car",
                "regular",
                "#a35d3b",
                1,
                "2025-12-31T18:05:00Z",
            ),
            CategoryRow(str(SALARY), "income", "Salary", "regular", "#2f7f5f", 0, None),
        ),
        budget_lines=(
            BudgetLineRow("2026-02", "expense", "Food", "50.00", currency, str(FOOD)),
            BudgetLineRow("2026-02", "expense", "Car", "20.00", currency, str(ARCHIVED)),
        ),
        transactions=(
            TransactionRow(
                "2026-02-01",
                "income",
                "100.00",
                currency,
                "Salary",
                "February",
                str(SALARY),
                str(SOURCE),
                None,
            ),
            TransactionRow(
                "2026-02-02",
                "expense",
                "12.50",
                currency,
                "Food",
                "Bakery",
                str(FOOD),
                str(uuid4()),
                None,
            ),
            TransactionRow(
                "2026-02-02",
                "expense",
                "4.00",
                currency,
                "Car",
                "Old entry",
                str(ARCHIVED),
                str(uuid4()),
                "2026-02-03T07:12:44Z",
            ),
        ),
        months=(MonthRow("2026-02", "2026-02-28T20:00:00Z", "2026-02-01T08:00:00Z"),),
        networth_categories=(
            NetWorthCategoryRow(str(NW_VEHICLES), "asset", "Vehicles", "#3b6ea8", 0, None),
        ),
        networth_items=(
            NetWorthItemRow(
                str(NW_CAR),
                "asset",
                "Vehicles",
                str(NW_VEHICLES),
                "Car",
                currency,
                "Family car",
                "2025-04-01",
                "manual",
                None,
                None,
                "true",
                "false",
                None,
                "false",
            ),
            NetWorthItemRow(
                str(NW_BROKERAGE),
                "asset",
                "Vehicles",
                str(NW_VEHICLES),
                "Brokerage",
                currency,
                "",
                None,
                "linked",
                "portfolio_holding",
                str(NW_LINK),
                "true",
                "true",
                None,
                "true",
            ),
        ),
        item_valuations=(
            ItemValuationRow(
                str(NW_FIRST_VALUE),
                str(NW_CAR),
                "Car",
                "2026-02-01",
                "12000.00",
                currency,
                "Bought",
                "2026-02-01T08:00:00Z",
            ),
            ItemValuationRow(
                str(NW_SECOND_VALUE),
                str(NW_CAR),
                "Car",
                "2026-02-01",
                "12050.00",
                currency,
                "",
                "2026-02-01T09:00:00Z",
            ),
        ),
        networth_snapshots=(
            NetWorthSnapshotRow(
                str(NW_SNAPSHOT),
                "2026-01-31",
                "12000.00",
                "0.00",
                currency,
                (
                    '{"categories":[{"category_id":"'
                    + str(NW_VEHICLES)
                    + '","side":"asset","total_minor":1200000}],"not_counted":'
                    '{"non_base":0,"no_value":0,"unavailable":0},"v":1}'
                ),
                "auto",
            ),
        ),
        asset_classes=(
            AssetClassRow(str(AC_STOCKS), "Stocks", "true", "#2563eb", 0, "growth", None),
            AssetClassRow(str(AC_BONDS), "Bonds", "true", "#16a34a", 1, "safe", None),
        ),
        instruments=(
            InstrumentRow(
                str(NW_LINK),
                "World ETF",
                "VWCE",
                "etf",
                currency,
                "share",
                "manual",
                "",
                "",
                None,
                "",
                None,
            ),
            InstrumentRow(
                str(INSTRUMENT_BOND),
                "Treasury bond",
                "",
                "bond_model",
                currency,
                "bond",
                "bond_model",
                "",
                "",
                None,
                "",
                None,
            ),
        ),
        instrument_allocations=(
            InstrumentAllocationRow(
                str(ALLOC_STOCKS),
                str(NW_LINK),
                "World ETF",
                str(AC_STOCKS),
                "Stocks",
                10_000,
            ),
            InstrumentAllocationRow(
                str(ALLOC_BONDS),
                str(INSTRUMENT_BOND),
                "Treasury bond",
                str(AC_BONDS),
                "Bonds",
                10_000,
            ),
        ),
        investment_transactions=(
            InvestmentTransactionRow(
                str(INVESTMENT_TX),
                str(NW_LINK),
                "World ETF",
                "2026-02-01",
                "buy",
                "10",
                "100.5",
                currency,
                "1.00",
                "1",
                "First lot",
                "",
                "",
                "",
                None,
            ),
        ),
        bond_terms=(
            BondTermsRow(
                str(BOND_TERMS),
                str(INSTRUMENT_BOND),
                "Treasury bond",
                "EDO",
                "1000.00",
                "2030-01-01",
                "capitalized_annually",
                '[{"annual_rate_bp":500,"from_date":"2026-01-01"}]',
                1900,
                "percent",
                100,
                "",
            ),
        ),
        price_points=(
            PricePointRow(
                str(PRICE_POINT),
                str(NW_LINK),
                "World ETF",
                "2026-02-01",
                "101.25",
                "manual",
                "",
            ),
        ),
        fx_rates=(FxRateRow(str(FX_RATE), currency, "USD", "2026-02-01", "0.92", "nbp"),),
        price_source_configs=(
            PriceSourceConfigRow(str(PROVIDER_CONFIG), "nbp", "true", 20, '{"USD":"2026-02-01"}'),
        ),
        risk_target_policy=RiskTargetPolicyRow("fixed", 6000, 3000, 1000, 500),
    )


def _loan_rows(*, currency: str = "EUR") -> ArchiveRows:
    """The base archive plus every loan table, with loan_balance and transaction links."""
    rows = _rows(currency=currency)
    return replace(
        rows,
        networth_categories=(
            *rows.networth_categories,
            NetWorthCategoryRow(str(NW_LOANS), "liability", "Loans", "#a35d3b", 0, None),
        ),
        networth_items=(
            *rows.networth_items,
            NetWorthItemRow(
                str(NW_MORTGAGE),
                "liability",
                "Loans",
                str(NW_LOANS),
                "Mortgage",
                currency,
                "",
                None,
                "linked",
                "loan_balance",
                str(MORTGAGE_LOAN),
                "true",
                "false",
                None,
                "false",
            ),
        ),
        reference_rates=(ReferenceRateRow(str(RATE), "WIBOR", "3M fixing"),),
        reference_rate_values=(
            ReferenceRateValueRow(str(RATE_VALUE), str(RATE), "WIBOR", "2026-01-01", 575),
        ),
        loans=(
            LoanRow(
                str(MORTGAGE_LOAN),
                "Home mortgage",
                "annuity",
                currency,
                "300000.00",
                "2026-01-01",
                "2026-02-01",
                240,
                1,
                "variable",
                "actual_365",
                "full_at_origination",
                0,
                150,
                str(RATE),
                "WIBOR",
                str(NW_CAR),
                "Car",
                "true",
                "",
                "fixed_extra",
                "100.00",
                "reduce_term",
                None,
            ),
            LoanRow(
                str(CAR_LOAN),
                "Car loan",
                "annuity",
                currency,
                "50000.00",
                "2026-01-15",
                "2026-02-15",
                24,
                15,
                "fixed",
                "monthly",
                "tranches",
                0,
                None,
                None,
                "",
                None,
                "",
                "false",
                "",
                "none",
                "",
                "reduce_term",
                None,
            ),
            LoanRow(
                str(PLAN_LOAN),
                "Phone",
                "installment_plan",
                currency,
                "3000.00",
                None,
                "2026-04-05",
                3,
                5,
                "fixed",
                "monthly",
                "full_at_origination",
                0,
                None,
                None,
                "",
                None,
                "",
                "false",
                "",
                "none",
                "",
                "reduce_term",
                None,
            ),
        ),
        loan_transfers=(
            LoanTransferRow(
                str(CAR_TRANSFER),
                str(CAR_LOAN),
                "Car loan",
                "2026-01-15",
                "50000.00",
                "First tranche",
            ),
        ),
        loan_rate_changes=(
            LoanRateChangeRow(str(RATE_CHANGE), str(CAR_LOAN), "Car loan", "2026-01-15", 650),
        ),
        loan_cost_components=(
            LoanCostComponentRow(
                str(COST_PERCENT),
                str(MORTGAGE_LOAN),
                "Home mortgage",
                "Account fee",
                "percent",
                20,
                "",
                "opening_balance",
                "2026-01-01",
                None,
            ),
            LoanCostComponentRow(
                str(COST_FIXED),
                str(MORTGAGE_LOAN),
                "Home mortgage",
                "Insurance",
                "fixed",
                None,
                "25.00",
                "opening_balance",
                "2026-01-01",
                None,
            ),
        ),
        loan_overpayments=(
            LoanOverpaymentRow(
                str(LOAN_OVERPAYMENT),
                str(MORTGAGE_LOAN),
                "Home mortgage",
                "2026-06-01",
                "1000.00",
                "Bonus",
            ),
        ),
        loan_payments=(
            LoanPaymentRow(
                str(LOAN_PAYMENT),
                str(MORTGAGE_LOAN),
                "Home mortgage",
                "2026-03-01",
                "installment",
                "2000.00",
                "1000.00",
                "990.00",
                "10.00",
                "0.00",
                "",
                "manual",
                str(SOURCE),
            ),
        ),
        loan_balance_checkpoints=(
            LoanBalanceCheckpointRow(
                str(CHECKPOINT),
                str(MORTGAGE_LOAN),
                "Home mortgage",
                "2026-07-01",
                "280000.00",
                "Bank statement",
            ),
        ),
        loan_scenarios=(
            LoanScenarioRow(
                str(SCENARIO),
                str(MORTGAGE_LOAN),
                "Home mortgage",
                "Faster",
                "fixed_extra",
                "2000.00",
                "reduce_term",
                None,
                None,
                None,
                "",
            ),
        ),
        installment_plans=(
            InstallmentPlanRow(
                str(PLAN),
                str(PLAN_LOAN),
                "Phone",
                str(FOOD),
                "Food",
                "1000.00",
                3,
                "2026-06-05",
                None,
            ),
        ),
    )


def _loan_source_workspace(db: WorkspaceDb) -> None:
    from assetboard.db.repositories import (
        InstallmentPlanRepository,
        LoanBalanceCheckpointRepository,
        LoanCostComponentRepository,
        LoanOverpaymentRepository,
        LoanPaymentRepository,
        LoanRateChangeRepository,
        LoanRepository,
        LoanScenarioRepository,
        LoanTransferRepository,
        ReferenceRateRepository,
        ReferenceRateValueRepository,
    )

    _source_workspace(db)
    ctx = db.ctx("own", "owner")
    with db.factory.begin() as session:
        car = next(
            row for row in NetWorthItemRepository(session, ctx).ordered() if row.name == "Car"
        )
        rate = ReferenceRateRepository(session, ctx).create(
            id=RATE, name="WIBOR", name_key="wibor", notes="3M fixing"
        )
        ReferenceRateValueRepository(session, ctx).create(
            id=RATE_VALUE,
            reference_rate_id=rate.id,
            effective_from=date(2026, 1, 1),
            value_bp=575,
        )
        loan = LoanRepository(session, ctx).create(
            id=MORTGAGE_LOAN,
            name="Home mortgage",
            kind="annuity",
            currency="EUR",
            principal_original_minor=30_000_000,
            origination_date=date(2026, 1, 1),
            first_payment_date=date(2026, 2, 1),
            term_months=240,
            payment_day=1,
            rate_mode="variable",
            day_count="actual_365",
            margin_bp=150,
            reference_rate_id=rate.id,
            property_item_id=car.id,
            auto_record_payments=True,
            overpayment_mode="fixed_extra",
            overpayment_amount_minor=10_000,
            overpayment_strategy="reduce_term",
        )
        LoanRepository(session, ctx).create(
            id=CAR_LOAN,
            name="Car loan",
            kind="annuity",
            currency="EUR",
            principal_original_minor=5_000_000,
            origination_date=date(2026, 1, 15),
            first_payment_date=date(2026, 2, 15),
            term_months=24,
            payment_day=15,
            rate_mode="fixed",
            day_count="monthly",
            drawdown_mode="tranches",
            interest_only_months=0,
            overpayment_mode="none",
            overpayment_strategy="reduce_term",
        )
        LoanTransferRepository(session, ctx).create(
            id=CAR_TRANSFER,
            loan_id=CAR_LOAN,
            date=date(2026, 1, 15),
            amount_minor=5_000_000,
            note="First tranche",
        )
        plan_loan = LoanRepository(session, ctx).create(
            id=PLAN_LOAN,
            name="Phone",
            kind="installment_plan",
            currency="EUR",
            principal_original_minor=300_000,
            origination_date=None,
            first_payment_date=date(2026, 4, 5),
            term_months=3,
            payment_day=5,
            rate_mode="fixed",
            day_count="monthly",
            overpayment_mode="none",
            overpayment_strategy="reduce_term",
        )
        LoanRateChangeRepository(session, ctx).create(
            id=RATE_CHANGE, loan_id=CAR_LOAN, effective_from=date(2026, 1, 15), rate_bp=650
        )
        LoanRateChangeRepository(session, ctx).create(
            id=CAR_VARIABLE_CHANGE,
            loan_id=CAR_LOAN,
            effective_from=date(2027, 6, 15),
            mode="variable",
            reference_rate_id=rate.id,
            margin_bp=100,
        )
        LoanCostComponentRepository(session, ctx).create(
            id=COST_PERCENT,
            loan_id=loan.id,
            name="Account fee",
            mode="percent",
            rate_bp=20,
            basis="opening_balance",
            effective_from=date(2026, 1, 1),
        )
        LoanCostComponentRepository(session, ctx).create(
            id=COST_FIXED,
            loan_id=loan.id,
            name="Insurance",
            mode="fixed",
            fixed_minor=2_500,
            basis="opening_balance",
            effective_from=date(2026, 1, 1),
        )
        LoanOverpaymentRepository(session, ctx).create(
            id=LOAN_OVERPAYMENT,
            loan_id=loan.id,
            date=date(2026, 6, 1),
            amount_minor=100_000,
            note="Bonus",
        )
        transaction = next(
            row
            for row in TransactionRepository(session, ctx).list()
            if row.import_key == f"id:{SOURCE}"
        )
        LoanPaymentRepository(session, ctx).create(
            id=LOAN_PAYMENT,
            loan_id=loan.id,
            date=date(2026, 3, 1),
            kind="installment",
            total_minor=200_000,
            principal_minor=100_000,
            interest_minor=99_000,
            costs_minor=1_000,
            overpayment_minor=0,
            source="manual",
            transaction_id=transaction.id,
        )
        LoanBalanceCheckpointRepository(session, ctx).create(
            id=CHECKPOINT,
            loan_id=loan.id,
            as_of=date(2026, 7, 1),
            remaining_principal_minor=28_000_000,
            note="Bank statement",
        )
        LoanScenarioRepository(session, ctx).create(
            id=SCENARIO,
            loan_id=loan.id,
            name="Faster",
            name_key="faster",
            overpayment_mode="fixed_extra",
            overpayment_amount_minor=200_000,
            overpayment_strategy="reduce_term",
        )
        food = next(
            row for row in CategoryRepository(session, ctx).list() if row.import_key == f"id:{FOOD}"
        )
        InstallmentPlanRepository(session, ctx).create(
            id=PLAN,
            loan_id=plan_loan.id,
            category_id=food.id,
            installment_minor=100_000,
            remaining_count=3,
            end_date=date(2026, 6, 5),
        )
        categories = NetWorthCategoryRepository(session, ctx)
        loans_category = categories.create(
            name="Loans",
            name_key="loans",
            side="liability",
            color="#a35d3b",
            sort_order=0,
            import_key=f"id:{NW_LOANS}",
        )
        NetWorthItemRepository(session, ctx).create(
            side="liability",
            category_id=loans_category.id,
            name="Mortgage",
            currency="EUR",
            valuation_mode="linked",
            link_type="loan_balance",
            link_id=loan.id,
            estimate_between=False,
            import_key=f"id:{NW_MORTGAGE}",
        )


def _source_workspace(db: WorkspaceDb) -> None:
    ctx = db.ctx("own", "owner")
    with db.factory.begin() as session:
        categories = CategoryRepository(session, ctx)
        food = categories.create(
            name="Food",
            name_key="food",
            kind="expense",
            treatment="regular",
            color="#4f9d69",
            sort_order=0,
            import_key=f"id:{FOOD}",
        )
        salary = categories.create(
            name="Salary",
            name_key="salary",
            kind="income",
            treatment="regular",
            color="#2f7f5f",
            sort_order=0,
            import_key=f"id:{SALARY}",
        )
        archived = categories.create(
            name="Car",
            name_key="car",
            kind="expense",
            treatment="regular",
            color="#a35d3b",
            sort_order=1,
            import_key=f"id:{ARCHIVED}",
            archived_at=datetime(2025, 12, 31, 18, 5, tzinfo=UTC),
        )
        transactions = TransactionRepository(session, ctx)
        transactions.create(
            direction="income",
            day=date(2026, 2, 1),
            amount_minor=10000,
            currency="EUR",
            category_id=salary.id,
            description="February",
            description_key="february",
            source="import",
            import_key=f"id:{SOURCE}",
            created_by_user_id=db.users["own"],
        )
        first = transactions.create(
            direction="expense",
            day=date(2026, 2, 2),
            amount_minor=1250,
            currency="EUR",
            category_id=food.id,
            description="Bakery",
            description_key="bakery",
            source="import",
            import_key=f"id:{uuid4()}",
            created_by_user_id=db.users["own"],
        )
        second = transactions.create(
            direction="expense",
            day=date(2026, 2, 2),
            amount_minor=400,
            currency="EUR",
            category_id=archived.id,
            description="Old entry",
            description_key="old entry",
            source="import",
            import_key=f"id:{uuid4()}",
            created_by_user_id=db.users["own"],
        )
        session.flush()
        second.deleted_at = datetime(2026, 2, 3, 7, 12, tzinfo=UTC)
        first.created_at = datetime(2026, 2, 3, 8, 0, tzinfo=UTC)
        second.created_at = datetime(2026, 2, 3, 9, 0, tzinfo=UTC)
        dividend_income = transactions.create(
            direction="income",
            day=date(2026, 2, 10),
            amount_minor=900,
            currency="EUR",
            category_id=salary.id,
            description="World ETF dividend",
            description_key="world etf dividend",
            source="investment",
            import_key=f"id:{DIVIDEND_INCOME}",
            created_by_user_id=db.users["own"],
        )
        BudgetLineRepository(session, ctx).create(
            month=YearMonth(2026, 2),
            category_id=food.id,
            planned_minor=5000,
            currency="EUR",
        )
        BudgetLineRepository(session, ctx).create(
            month=YearMonth(2026, 2),
            category_id=archived.id,
            planned_minor=2000,
            currency="EUR",
        )
        MonthStateRepository(session, ctx).create_restored(
            month=YearMonth(2026, 2),
            closed_at=datetime(2026, 2, 28, 20, 0, tzinfo=UTC),
            closed_by_user_id=db.users["own"],
            plan_started_at=datetime(2026, 2, 1, 8, 0, tzinfo=UTC),
            created_at=EXPORTED_AT,
            updated_at=EXPORTED_AT,
        )
        networth_categories = NetWorthCategoryRepository(session, ctx)
        vehicles = networth_categories.create(
            name="Vehicles",
            name_key="vehicles",
            side="asset",
            color="#3b6ea8",
            sort_order=0,
            import_key=f"id:{NW_VEHICLES}",
        )
        networth_items = NetWorthItemRepository(session, ctx)
        car = networth_items.create(
            side="asset",
            category_id=vehicles.id,
            name="Car",
            currency="EUR",
            notes="Family car",
            acquired_on=date(2025, 4, 1),
            estimate_between=True,
            import_key=f"id:{NW_CAR}",
        )
        valuations = ItemValuationRepository(session, ctx)
        valuations.create(
            item_id=car.id,
            as_of=date(2026, 2, 1),
            value_minor=1200000,
            currency="EUR",
            note="Bought",
            import_key=f"id:{NW_FIRST_VALUE}",
            created_at=datetime(2026, 2, 1, 8, 0, tzinfo=UTC),
        )
        valuations.create(
            item_id=car.id,
            as_of=date(2026, 2, 1),
            value_minor=1205000,
            currency="EUR",
            import_key=f"id:{NW_SECOND_VALUE}",
            created_at=datetime(2026, 2, 1, 9, 0, tzinfo=UTC),
        )
        NetWorthSnapshotRepository(session, ctx).create(
            as_of=date(2026, 1, 31),
            assets_minor=1200000,
            liabilities_minor=0,
            currency="EUR",
            breakdown={
                "v": 1,
                "categories": [
                    {
                        "category_id": str(vehicles.id),
                        "side": "asset",
                        "total_minor": 1200000,
                    }
                ],
                "not_counted": {"non_base": 0, "no_value": 0, "unavailable": 0},
            },
            source="auto",
            import_key=f"id:{NW_SNAPSHOT}",
        )
        asset_classes = AssetClassRepository(session, ctx)
        stocks = asset_classes.create(
            name="Stocks",
            name_key="stocks",
            investable=True,
            color="#2563eb",
            sort_order=0,
            risk_tier="growth",
            import_key=f"id:{AC_STOCKS}",
        )
        bond_class = asset_classes.create(
            name="Bonds",
            name_key="bonds",
            investable=True,
            color="#16a34a",
            sort_order=1,
            risk_tier="safe",
            import_key=f"id:{AC_BONDS}",
        )
        instruments = InstrumentRepository(session, ctx)
        etf = instruments.create(
            name="World ETF",
            name_key="world etf",
            symbol="VWCE",
            type="etf",
            quote_currency="EUR",
            unit_label="share",
            valuation_source="manual",
            import_key=f"id:{NW_LINK}",
        )
        bond = instruments.create(
            name="Treasury bond",
            name_key="treasury bond",
            symbol=None,
            type="bond_model",
            quote_currency="EUR",
            unit_label="bond",
            valuation_source="bond_model",
            import_key=f"id:{INSTRUMENT_BOND}",
        )
        allocations = InstrumentAllocationRepository(session, ctx)
        allocations.create(
            instrument_id=etf.id,
            asset_class_id=stocks.id,
            weight_bp=10_000,
            import_key=f"id:{ALLOC_STOCKS}",
        )
        allocations.create(
            instrument_id=bond.id,
            asset_class_id=bond_class.id,
            weight_bp=10_000,
            import_key=f"id:{ALLOC_BONDS}",
        )
        investment_transactions = InvestmentTransactionRepository(session, ctx)
        investment_transactions.create(
            instrument_id=etf.id,
            date=date(2026, 2, 1),
            type="buy",
            quantity=Decimal("10"),
            unit_price=Decimal("100.5"),
            quote_currency="EUR",
            fee_minor=100,
            fx_to_base=Decimal("1"),
            note="First lot",
            import_key=f"id:{INVESTMENT_TX}",
            created_at=datetime(2026, 2, 1, 8, 0, tzinfo=UTC),
        )
        investment_transactions.create(
            instrument_id=etf.id,
            date=date(2026, 2, 10),
            type="dividend",
            quantity=Decimal("1"),
            unit_price=Decimal("10"),
            quote_currency="EUR",
            fee_minor=100,
            fx_to_base=Decimal("1"),
            income_transaction_id=dividend_income.id,
            import_key=f"id:{DIVIDEND_TX}",
            created_at=datetime(2026, 2, 10, 8, 0, tzinfo=UTC),
        )
        BondTermsRepository(session, ctx).create(
            instrument_id=bond.id,
            series_code="EDO",
            face_value_minor=100000,
            maturity_date=date(2030, 1, 1),
            interest_mode="capitalized_annually",
            rate_schedule=[{"from_date": "2026-01-01", "annual_rate_bp": 500}],
            tax_rate_bp=1900,
            early_redemption_fee_mode="percent",
            early_redemption_fee_rate_bp=100,
            import_key=f"id:{BOND_TERMS}",
        )
        PricePointRepository(session, ctx).create(
            instrument_id=etf.id,
            date=date(2026, 2, 1),
            price=Decimal("101.25"),
            source="manual",
            import_key=f"id:{PRICE_POINT}",
        )
        FxRateRepository(session, ctx).create(
            base_currency="EUR",
            quote_currency="USD",
            date=date(2026, 2, 1),
            rate=Decimal("0.92"),
            source="nbp",
            import_key=f"id:{FX_RATE}",
        )
        PriceSourceConfigRepository(session, ctx).create(
            provider_key="nbp",
            enabled=True,
            settings_encrypted=None,
            fx_backfilled='{"USD":"2026-02-01"}',
            daily_call_budget=20,
            import_key=f"id:{PROVIDER_CONFIG}",
        )
        RiskTargetPolicyRepository(session, ctx).create(
            mode="fixed",
            safe_bp=6000,
            growth_bp=3000,
            speculative_bp=1000,
            tolerance_bp=500,
        )
        networth_items.create(
            side="asset",
            category_id=vehicles.id,
            name="Brokerage",
            currency="EUR",
            valuation_mode="linked",
            link_type="portfolio_holding",
            link_id=etf.id,
            investable=True,
            estimate_between=True,
            import_key=f"id:{NW_BROKERAGE}",
        )


def _target(db: WorkspaceDb) -> UUID:
    target = db.add_workspace("Restored")
    db.add_member("own", "owner", workspace_id=target)
    return target


def test_restore_round_trip_is_byte_identical(db: WorkspaceDb, data_dir: Path) -> None:
    _source_workspace(db)
    source_ctx = db.ctx("own", "owner")
    with db.factory.begin() as session:
        car = next(
            item
            for item in NetWorthItemRepository(session, source_ctx).ordered()
            if item.name == "Car"
        )
        values = ItemValuationRepository(session, source_ctx).for_item(car.id)
        ItemValuationRepository(session, source_ctx).update(
            values[-1].id, value_minor=1210000, note="Corrected"
        )
    first = export_workspace(db.factory, source_ctx).content
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, first, ctx=target_ctx)
    report = _plan(db, data_dir, batch_id, ctx=target_ctx)
    assert report["counts"]["invalid"] == 0, report
    _apply(db, data_dir, batch_id, ctx=target_ctx)

    second = export_workspace(db.factory, target_ctx).content
    first_parsed, errors = parse_archive(first)
    second_parsed, second_errors = parse_archive(second)
    assert errors == () and first_parsed is not None
    assert second_errors == () and second_parsed is not None
    assert first_parsed.files["workspace.json"] == second_parsed.files["workspace.json"]
    for name in (
        "categories.csv",
        "budget_lines.csv",
        "transactions.csv",
        "months.csv",
        "networth_categories.csv",
        "networth_items.csv",
        "item_valuations.csv",
        "networth_snapshots.csv",
        "asset_classes.csv",
        "instruments.csv",
        "instrument_allocations.csv",
        "investment_transactions.csv",
        "bond_terms.csv",
        "price_points.csv",
        "fx_rates.csv",
        "price_source_configs.csv",
        "reference_rates.csv",
        "reference_rate_values.csv",
        "loans.csv",
        "loan_rate_changes.csv",
        "loan_cost_components.csv",
        "loan_overpayments.csv",
        "loan_payments.csv",
        "loan_balance_checkpoints.csv",
        "loan_scenarios.csv",
        "installment_plans.csv",
    ):
        assert first_parsed.files[name] == second_parsed.files[name]
    assert first_parsed.manifest["files"] == second_parsed.manifest["files"]
    with db.factory() as session:
        car = next(
            item
            for item in NetWorthItemRepository(session, target_ctx).ordered()
            if item.name == "Car"
        )
        values = ItemValuationRepository(session, target_ctx).for_item(car.id)
        assert [(row.value_minor, row.note) for row in values] == [
            (1200000, "Bought"),
            (1210000, "Corrected"),
        ]


def test_loan_restore_round_trip_maps_references_and_keeps_schedule(
    db: WorkspaceDb, data_dir: Path
) -> None:
    from assetboard.db.repositories import (
        InstallmentPlanRepository,
        LoanPaymentRepository,
        LoanRepository,
        ReferenceRateRepository,
    )
    from assetboard.domain.loans import summarize_schedule
    from assetboard.services.loan_schedule import (
        build_inputs_schedule,
        load_loan_schedule_inputs,
    )

    _loan_source_workspace(db)
    source_ctx = db.ctx("own", "owner")
    with db.factory.begin() as session:
        source_loans = LoanRepository(session, source_ctx)
        source_loans.update(MORTGAGE_LOAN, day_count="actual_365", actual_365_payment_mode="fixed")
        source_loans.update(CAR_LOAN, day_count="actual_365", actual_365_payment_mode="variable")
        LoanPaymentRepository(session, source_ctx).create(
            loan_id=MORTGAGE_LOAN,
            date=date(2026, 3, 2),
            kind="overpayment",
            total_minor=50_000,
            principal_minor=0,
            interest_minor=0,
            costs_minor=0,
            overpayment_minor=50_000,
            source="manual",
            planned_overpayment_id=LOAN_OVERPAYMENT,
        )
    first = export_workspace(db.factory, source_ctx).content
    source_inputs = load_loan_schedule_inputs(db.factory, source_ctx, MORTGAGE_LOAN)
    source_schedule = build_inputs_schedule(source_inputs)
    source_summary = summarize_schedule(source_schedule, source_inputs.as_of)
    source_car_inputs = load_loan_schedule_inputs(db.factory, source_ctx, CAR_LOAN)
    source_car_schedule = build_inputs_schedule(source_car_inputs)

    parsed, errors = parse_archive(first)
    assert errors == () and parsed is not None
    assert len(parsed.rows.reference_rates) == 1
    assert len(parsed.rows.reference_rate_values) == 1
    assert len(parsed.rows.loans) == 3
    assert len(parsed.rows.loan_rate_changes) == 2
    assert len(parsed.rows.loan_transfers) == 1
    assert parsed.rows.loan_transfers[0].amount == "50000.00"
    assert {row.name: row.drawdown_mode for row in parsed.rows.loans}["Car loan"] == "tranches"
    assert {row.name: row.actual_365_payment_mode for row in parsed.rows.loans} == {
        "Home mortgage": "fixed",
        "Car loan": "variable",
        "Phone": "fixed",
    }
    assert [row.mode for row in parsed.rows.loan_rate_changes] == ["fixed", "variable"]
    assert len(parsed.rows.loan_cost_components) == 2
    assert len(parsed.rows.loan_overpayments) == 1
    assert len(parsed.rows.loan_payments) == 2
    assert parsed.rows.loan_payments[1].planned_overpayment_id == str(LOAN_OVERPAYMENT)
    assert len(parsed.rows.loan_balance_checkpoints) == 1
    assert len(parsed.rows.loan_scenarios) == 1
    assert len(parsed.rows.installment_plans) == 1
    assert parsed.rows.loan_payments[0].transaction_id == str(SOURCE)

    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, first, ctx=target_ctx)
    report = _plan(db, data_dir, batch_id, ctx=target_ctx)
    assert report["counts"]["invalid"] == 0, report
    assert report["counts"]["loans_created"] == 3
    assert report["counts"]["loan_transfers_created"] == 1
    _apply(db, data_dir, batch_id, ctx=target_ctx)

    with db.factory() as session:
        loans_by_name = {row.name: row for row in LoanRepository(session, target_ctx).ordered()}
        mortgage = loans_by_name["Home mortgage"]
        plan_loan = loans_by_name["Phone"]
        assert mortgage.property_item_id is not None
        property_item = NetWorthItemRepository(session, target_ctx).get(mortgage.property_item_id)
        assert property_item is not None and property_item.name == "Car"
        payment = next(
            row
            for row in LoanPaymentRepository(session, target_ctx).for_loan(mortgage.id)
            if row.kind == "installment"
        )
        assert payment.transaction_id is not None
        transaction = TransactionRepository(session, target_ctx).get(payment.transaction_id)
        assert transaction is not None and transaction.import_key == f"id:{SOURCE}"
        car = loans_by_name["Car loan"]
        restored_transfer = LoanTransferRepository(session, target_ctx).for_loan(car.id)[0]
        assert restored_transfer.amount_minor == 5_000_000
        assert restored_transfer.note == "First tranche"
        plan = InstallmentPlanRepository(session, target_ctx).for_loan(plan_loan.id)
        assert plan is not None and plan.remaining_count == 3
        plan_category = CategoryRepository(session, target_ctx).get(plan.category_id)
        assert plan_category is not None and plan_category.import_key == f"id:{FOOD}"
        linked_item = next(
            row
            for row in NetWorthItemRepository(session, target_ctx).ordered()
            if row.name == "Mortgage"
        )
        assert linked_item.valuation_mode == "linked"
        assert linked_item.link_type == "loan_balance"
        assert linked_item.link_id == mortgage.id
        assert [row.name for row in ReferenceRateRepository(session, target_ctx).ordered()] == [
            "WIBOR"
        ]

    target_inputs = load_loan_schedule_inputs(db.factory, target_ctx, mortgage.id)
    target_schedule = build_inputs_schedule(target_inputs)
    assert target_schedule.rows == source_schedule.rows
    assert summarize_schedule(target_schedule, target_inputs.as_of) == source_summary
    target_car = loans_by_name["Car loan"]
    target_car_inputs = load_loan_schedule_inputs(db.factory, target_ctx, target_car.id)
    target_car_schedule = build_inputs_schedule(target_car_inputs)
    assert target_car_schedule.rows == source_car_schedule.rows

    second = export_workspace(db.factory, target_ctx).content
    second_parsed, second_errors = parse_archive(second)
    assert second_errors == () and second_parsed is not None
    assert (
        second_parsed.rows.loan_payments[0].transaction_id
        == parsed.rows.loan_payments[0].transaction_id
    )
    restored_plan_id = second_parsed.rows.loan_overpayments[0].id
    assert restored_plan_id != str(LOAN_OVERPAYMENT)
    assert second_parsed.rows.loan_payments[1].planned_overpayment_id == restored_plan_id
    assert second_parsed.rows.loan_balance_checkpoints[0].remaining_principal == ("280000.00")
    second_transfer = second_parsed.rows.loan_transfers[0]
    assert second_transfer.date == parsed.rows.loan_transfers[0].date
    assert second_transfer.amount == parsed.rows.loan_transfers[0].amount
    assert second_transfer.note == parsed.rows.loan_transfers[0].note
    assert second_transfer.loan == "Car loan"
    assert second_parsed.rows.installment_plans[0].category == "Food"


def test_restore_preserves_a_linked_dividend_and_its_source(
    db: WorkspaceDb, data_dir: Path
) -> None:
    _source_workspace(db)
    content = export_workspace(db.factory, db.ctx("own", "owner")).content
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, content, ctx=target_ctx)
    report = _plan(db, data_dir, batch_id, ctx=target_ctx)
    assert report["counts"]["invalid"] == 0, report
    assert not any(w["code"] == "income_target_missing" for w in report["warnings"])
    _apply(db, data_dir, batch_id, ctx=target_ctx)

    with db.factory() as session:
        dividend = next(
            row
            for row in InvestmentTransactionRepository(session, target_ctx).list()
            if row.type == "dividend"
        )
        assert dividend.income_transaction_id is not None
        income = TransactionRepository(session, target_ctx).get(dividend.income_transaction_id)
        assert income is not None
        assert income.direction == "income"
        assert income.amount_minor == 900
        assert income.source == "investment"
        assert income.category_id is not None
    view = get_ledger_transaction(db.factory, target_ctx, dividend.income_transaction_id)
    assert view.investment_transaction_id == dividend.id


def test_restore_unlinks_a_dividend_with_a_missing_income_target(
    db: WorkspaceDb, data_dir: Path
) -> None:
    _source_workspace(db)
    content = export_workspace(db.factory, db.ctx("own", "owner")).content
    parsed, errors = parse_archive(content)
    assert errors == () and parsed is not None
    missing = uuid4()
    changed = replace(
        parsed.rows,
        investment_transactions=tuple(
            replace(row, income_transaction_id=str(missing)) if row.type == "dividend" else row
            for row in parsed.rows.investment_transactions
        ),
    )
    content = _archive(changed)
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, content, ctx=target_ctx)
    report = _plan(db, data_dir, batch_id, ctx=target_ctx)
    assert report["counts"]["invalid"] == 0, report
    assert any(
        entry["code"] == "income_target_missing" and entry["file"] == "investment_transactions.csv"
        for entry in report["warnings"]
    )
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    with db.factory() as session:
        dividend = next(
            row
            for row in InvestmentTransactionRepository(session, target_ctx).list()
            if row.type == "dividend"
        )
        assert dividend.income_transaction_id is None


def test_restore_refuses_non_empty_workspace_and_editor(db: WorkspaceDb, data_dir: Path) -> None:
    _source_workspace(db)
    content = export_workspace(db.factory, db.ctx("own", "owner")).content
    with pytest.raises(ImportRestoreUnavailable):
        _upload(db, data_dir, content, ctx=db.ctx("own", "owner"))
    with pytest.raises(PermissionDenied):
        _upload(db, data_dir, content, ctx=db.ctx("ed", "editor"))
    with pytest.raises(ImportRestoreRequiresArchive):
        _upload(db, data_dir, b"date,direction,amount,category\n", ctx=db.ctx("own", "owner"))


def test_untouched_suggested_categories_are_empty_enough_and_are_removed(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        seed_into(
            session,
            target_ctx,
            locale="en",
            actor_user_id=db.users["own"],
            actor_type="user",
            now=db.clock.now(),
            automatic=True,
        )
        networth_seed_into(
            session,
            target_ctx,
            locale="en",
            actor_user_id=db.users["own"],
            actor_type="user",
            now=db.clock.now(),
            automatic=True,
        )
    with db.factory() as session:
        assert workspace_is_empty(session, target_ctx)
        assert len(CategoryRepository(session, target_ctx).list()) == len(SEED)
        assert len(NetWorthCategoryRepository(session, target_ctx).list()) == len(NETWORTH_SEED)

    batch_id = _upload(db, data_dir, _archive(_rows()), ctx=target_ctx)
    report = _plan(db, data_dir, batch_id, ctx=target_ctx)
    assert report["counts"]["invalid"] == 0, report
    assert report["counts"]["suggested_categories_removed"] == len(SEED)
    assert report["counts"]["suggested_networth_categories_removed"] == len(NETWORTH_SEED)
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    with db.factory() as session:
        names = {row.name for row in CategoryRepository(session, target_ctx).list()}
        assert names == {"Food", "Car", "Salary"}
        networth_names = {
            row.name for row in NetWorthCategoryRepository(session, target_ctx).list()
        }
        assert networth_names == {"Vehicles"}

    # A restore rollback leaves the workspace empty; it does not re-seed.
    rollback_import(db.factory, target_ctx, batch_id)
    with db.factory() as session:
        assert CategoryRepository(session, target_ctx).list() == []
        assert NetWorthCategoryRepository(session, target_ctx).list() == []
        assert workspace_is_empty(session, target_ctx)


def test_untouched_suggested_asset_classes_are_empty_enough_and_are_removed(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        investment_seed_into(
            session,
            ctx,
            locale="en",
            actor_user_id=db.users["own"],
            actor_type="user",
            now=db.clock.now(),
            automatic=True,
        )
    with db.factory() as session:
        assert workspace_is_empty(session, ctx)
        assert len(AssetClassRepository(session, ctx).list()) == len(ASSET_CLASS_SEED)
    batch_id = _upload(db, data_dir, _archive(_rows()), ctx=ctx)
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["counts"]["invalid"] == 0, report
    assert report["counts"]["suggested_asset_classes_removed"] == len(ASSET_CLASS_SEED)
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        assert [row.name for row in AssetClassRepository(session, ctx).ordered()] == [
            "Stocks",
            "Bonds",
        ]
    rollback_import(db.factory, ctx, batch_id)
    with db.factory() as session:
        assert AssetClassRepository(session, ctx).list() == []
        assert workspace_is_empty(session, ctx)


def test_saved_risk_policy_does_not_make_the_workspace_non_empty(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        seed_into(
            session,
            ctx,
            locale="en",
            actor_user_id=db.users["own"],
            actor_type="user",
            now=db.clock.now(),
            automatic=True,
        )
        investment_seed_into(
            session,
            ctx,
            locale="en",
            actor_user_id=db.users["own"],
            actor_type="user",
            now=db.clock.now(),
            automatic=True,
        )
        RiskTargetPolicyRepository(session, ctx).create(
            mode="fixed",
            safe_bp=5000,
            growth_bp=4000,
            speculative_bp=1000,
            tolerance_bp=500,
        )
    with db.factory() as session:
        assert workspace_is_empty(session, ctx)

    batch_id = _upload(db, data_dir, _archive(_rows()), ctx=ctx)
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["counts"]["invalid"] == 0, report
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        policy = RiskTargetPolicyRepository(session, ctx).for_workspace()
    assert policy is not None
    assert (policy.safe_bp, policy.growth_bp, policy.speculative_bp) == (6000, 3000, 1000)

    preview = preview_rollback_import(db.factory, ctx, batch_id)
    assert preview.blocked_reasons == ()
    rollback_import(db.factory, ctx, batch_id)
    with db.factory() as session:
        policy = RiskTargetPolicyRepository(session, ctx).for_workspace()
    assert policy is not None
    assert (policy.safe_bp, policy.growth_bp, policy.speculative_bp) == (5000, 4000, 1000)


def test_old_suggested_asset_classes_without_tiers_are_still_empty(
    db: WorkspaceDb,
) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        repository = AssetClassRepository(session, ctx)
        for position, seed in enumerate(ASSET_CLASS_SEED_V1):
            name = gettext(seed.name, "en")
            repository.create(
                name=name,
                name_key=name_key(name),
                investable=seed.investable,
                color=seed.color,
                sort_order=position,
                risk_tier=None,
            )
        AuditEventRepository(session, ctx).record(
            actor_user_id=db.users["own"],
            actor_type="user",
            action="asset_class.seeded",
            entity_type="workspace",
            entity_id=str(target),
            ts=db.clock.now(),
            data={"count": len(ASSET_CLASS_SEED_V1), "automatic": True},
        )
    with db.factory() as session:
        assert workspace_is_empty(session, ctx)


def test_edited_suggested_asset_classes_are_not_empty(db: WorkspaceDb) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        investment_seed_into(
            session,
            ctx,
            locale="en",
            actor_user_id=db.users["own"],
            actor_type="user",
            now=db.clock.now(),
            automatic=True,
        )
        asset_class = AssetClassRepository(session, ctx).ordered()[0]
        AssetClassRepository(session, ctx).update(asset_class.id, name="Changed")
    with db.factory() as session:
        assert not workspace_is_empty(session, ctx)


@pytest.mark.parametrize(
    ("asset_seed", "locale"),
    [
        (ASSET_SEED_V1, "en"),
        (ASSET_SEED_V2, "en"),
        (ASSET_SEED_V2, "pl"),  # the pre-F5.7 set (no Real estate)
        (ASSET_SEED, "pl"),  # the current set, Real estate first
    ],
)
def test_workspace_seeded_with_the_old_asset_list_is_still_empty(
    db: WorkspaceDb, data_dir: Path, asset_seed: tuple[SeedNetWorthCategory, ...], locale: str
) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        repository = NetWorthCategoryRepository(session, ctx)
        positions: dict[str, int] = {}
        for seed in (*asset_seed, *LIABILITY_SEED):
            side = seed.side.value
            position = positions.get(side, 0)
            positions[side] = position + 1
            name = gettext(seed.name, locale)
            repository.create(
                name=name,
                name_key=name_key(name),
                side=side,
                color=seed.color,
                sort_order=position,
            )
        AuditEventRepository(session, ctx).record(
            actor_user_id=db.users["own"],
            actor_type="user",
            action="networth_category.seeded",
            entity_type="workspace",
            entity_id=str(target),
            ts=db.clock.now(),
            data={"count": len(asset_seed) + len(LIABILITY_SEED), "automatic": True},
        )
    with db.factory() as session:
        assert workspace_is_empty(session, ctx)
    batch_id = _upload(db, data_dir, _archive(_rows()), ctx=ctx)
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["counts"]["invalid"] == 0, report
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        assert {row.name for row in NetWorthCategoryRepository(session, ctx).list()} == {"Vehicles"}


def test_editing_a_seed_category_makes_it_user_data(db: WorkspaceDb) -> None:
    """An untouched pre-F5.7 workspace is empty; renaming a seed category is a user change,
    so the set is no longer an untouched suggested set."""
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        repository = NetWorthCategoryRepository(session, ctx)
        for position, seed in enumerate(ASSET_SEED_V2):
            repository.create(
                name=seed.name,
                name_key=name_key(seed.name),
                side=seed.side.value,
                color=seed.color,
                sort_order=position,
            )
        for position, seed in enumerate(LIABILITY_SEED):
            repository.create(
                name=seed.name,
                name_key=name_key(seed.name),
                side=seed.side.value,
                color=seed.color,
                sort_order=position,
            )
        vehicles_id = next(
            category.id for category in repository.ordered() if category.name == "Vehicles"
        )
        AuditEventRepository(session, ctx).record(
            actor_user_id=db.users["own"],
            actor_type="user",
            action="networth_category.seeded",
            entity_type="workspace",
            entity_id=str(target),
            ts=db.clock.now(),
            data={"count": len(ASSET_SEED_V2) + len(LIABILITY_SEED), "automatic": True},
        )
    with db.factory() as session:
        assert workspace_is_empty(session, ctx)
    db.clock._value += timedelta(minutes=1)
    networth_update_category(db.factory, ctx, vehicles_id, name="Cars", color="#16a34a")
    with db.factory() as session:
        assert not workspace_is_empty(session, ctx)


def test_polish_suggested_set_is_also_recognised(db: WorkspaceDb) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        seed_into(
            session,
            ctx,
            locale="pl",
            actor_user_id=db.users["own"],
            actor_type="user",
            now=db.clock.now(),
            automatic=True,
        )
    with db.factory() as session:
        assert workspace_is_empty(session, ctx)


def test_m3_rows_make_a_workspace_non_empty(db: WorkspaceDb) -> None:
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        seed_into(
            session,
            target_ctx,
            locale="en",
            actor_user_id=db.users["own"],
            actor_type="user",
            now=db.clock.now(),
            automatic=True,
        )
        category = CategoryRepository(session, target_ctx).ordered()[0]
        ScheduledItemRepository(session, target_ctx).create(
            name="Rent",
            direction="expense",
            category_id=category.id,
            amount_mode="fixed",
            amount_minor=1000,
            currency="EUR",
            start_date=date(2026, 3, 1),
            freq="monthly",
            interval=1,
            weekdays=[],
            month_day="first",
            month=1,
            weekend_policy="none",
        )
    with db.factory() as session:
        assert not workspace_is_empty(session, target_ctx)


def test_seed_set_that_was_edited_is_not_empty(db: WorkspaceDb) -> None:
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        seed_into(
            session,
            target_ctx,
            locale="en",
            actor_user_id=db.users["own"],
            actor_type="user",
            now=db.clock.now(),
            automatic=True,
        )
        category = CategoryRepository(session, target_ctx).ordered()[0]
        CategoryRepository(session, target_ctx).update(category.id, name="Changed")
    with db.factory() as session:
        assert not workspace_is_empty(session, target_ctx)


def test_restore_replaces_settings_and_seeds_and_rolls_back(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        categories = CategoryRepository(session, target_ctx)
        for index, (name, kind) in enumerate((("Food", "expense"), ("Salary", "income"))):
            categories.create(
                name=name,
                name_key=name.lower(),
                kind=kind,
                treatment="regular",
                color="#16a34a",
                sort_order=index,
            )
    # Seeded categories written by hand are only "untouched" with the automatic seed event, so
    # this workspace is deliberately not restorable.
    content = _archive(_rows())
    with pytest.raises(ImportRestoreUnavailable):
        _upload(db, data_dir, content, ctx=target_ctx)


def test_restore_into_truly_empty_workspace_applies_settings_and_rolls_back(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        workspace = session.get(Workspace, target)
        assert workspace is not None
        workspace.require_two_factor = True
    secure_ctx = replace(target_ctx, second_factor_verified=True)
    batch_id = _upload(db, data_dir, _archive(_rows()), ctx=secure_ctx)
    report = _plan(db, data_dir, batch_id, ctx=secure_ctx)
    assert report["counts"]["invalid"] == 0, report
    _apply(db, data_dir, batch_id, ctx=secure_ctx)

    with db.factory() as session:
        workspace = session.get(Workspace, target)
        assert workspace is not None
        assert workspace.name == "Home"
        assert workspace.require_two_factor is True
        assert workspace.timezone == "Europe/Warsaw"
        assert workspace.locale == "pl"
        assert workspace.auto_copy_plan is True
        assert workspace.taxes_enabled is True
        assert workspace.upcoming_days == 30
        rows = CategoryRepository(session, target_ctx).ordered()
        assert {(row.name, row.archived_at is not None) for row in rows} == {
            ("Food", False),
            ("Car", True),
            ("Salary", False),
        }
        assert len(TransactionRepository(session, target_ctx).list()) == 3
        assert len(BudgetLineRepository(session, target_ctx).list()) == 2
        months = MonthStateRepository(session, target_ctx).list()
        assert len(months) == 1 and months[0].closed_at is not None
        networth_categories = NetWorthCategoryRepository(session, target_ctx).ordered()
        assert [(row.name, row.side) for row in networth_categories] == [("Vehicles", "asset")]
        networth_items = NetWorthItemRepository(session, target_ctx).ordered()
        assert {row.name: row for row in networth_items}.keys() == {"Car", "Brokerage"}
        brokerage = next(row for row in networth_items if row.name == "Brokerage")
        instruments = InstrumentRepository(session, target_ctx).ordered()
        world_etf = next(row for row in instruments if row.name == "World ETF")
        assert brokerage.valuation_mode == "linked"
        assert brokerage.link_type == "portfolio_holding"
        assert brokerage.link_id == world_etf.id
        assert ItemValuationRepository(session, target_ctx).for_item(brokerage.id) == []
        assert {row.name: row.estimate_between for row in networth_items} == {
            "Car": False,
            "Brokerage": True,
        }
        car = next(row for row in networth_items if row.name == "Car")
        values = ItemValuationRepository(session, target_ctx).for_item(car.id)
        assert [row.value_minor for row in values] == [1200000, 1205000]
        assert [row.created_at for row in values] == [
            datetime(2026, 2, 1, 8, 0, tzinfo=UTC),
            datetime(2026, 2, 1, 9, 0, tzinfo=UTC),
        ]
        snapshots = NetWorthSnapshotRepository(session, target_ctx).for_range(None)
        assert len(snapshots) == 1
        assert snapshots[0].source == "auto" and snapshots[0].net_minor == 1200000
        assert snapshots[0].breakdown["categories"][0]["category_id"] == str(
            networth_categories[0].id
        )
        asset_classes = AssetClassRepository(session, target_ctx).ordered()
        assert [row.name for row in asset_classes] == ["Stocks", "Bonds"]
        assert [row.risk_tier for row in asset_classes] == ["growth", "safe"]
        assert [row.name for row in instruments] == ["Treasury bond", "World ETF"]
        assert world_etf.import_key == f"id:{NW_LINK}"
        assert world_etf.provider_backfilled_at is None
        assert len(InstrumentAllocationRepository(session, target_ctx).list()) == 2
        transactions = InvestmentTransactionRepository(session, target_ctx).list()
        assert len(transactions) == 1
        assert transactions[0].quantity == 10
        assert transactions[0].unit_price == 100.5
        assert transactions[0].fee_minor == 100
        assert transactions[0].import_key == f"id:{INVESTMENT_TX}"
        terms = BondTermsRepository(session, target_ctx).list()
        assert len(terms) == 1 and terms[0].series_code == "EDO"
        assert len(PricePointRepository(session, target_ctx).list()) == 1
        assert len(FxRateRepository(session, target_ctx).list()) == 1
        configs = PriceSourceConfigRepository(session, target_ctx).list()
        assert len(configs) == 1 and configs[0].provider_key == "nbp"
        assert configs[0].enabled is True and configs[0].fx_backfilled == '{"USD":"2026-02-01"}'
        policy = RiskTargetPolicyRepository(session, target_ctx).for_workspace()
        assert policy is not None
        assert (policy.mode, policy.safe_bp, policy.growth_bp, policy.speculative_bp) == (
            "fixed",
            6000,
            3000,
            1000,
        )
        actions = [
            event.action for event in session.query(AuditEvent).order_by(AuditEvent.ts).all()
        ]
        assert "workspace.restored" in actions
        assert "import.applied" not in actions
        batch = session.get(ImportBatch, batch_id)
        assert batch is not None
        assert batch.previous_settings is not None
        assert batch.previous_settings["name"] == "Restored"
        assert batch.previous_settings["timezone"] == "UTC"

    reparsed, errors = parse_archive(export_workspace(db.factory, secure_ctx).content)
    assert errors == () and reparsed is not None
    assert {row.name: row.estimate_between for row in reparsed.rows.networth_items} == {
        "Car": "false",
        "Brokerage": "true",
    }
    assert reparsed.rows.workspace["investment_cost_basis"] == "fifo"
    assert reparsed.rows.risk_target_policy == RiskTargetPolicyRow("fixed", 6000, 3000, 1000, 500)
    assert [row.name for row in reparsed.rows.asset_classes] == ["Stocks", "Bonds"]
    assert [row.name for row in reparsed.rows.instruments] == ["Treasury bond", "World ETF"]
    assert reparsed.rows.investment_transactions[0].quantity == "10"
    assert reparsed.rows.investment_transactions[0].unit_price == "100.5"
    assert reparsed.rows.price_points[0].price == "101.25"
    assert reparsed.rows.fx_rates[0].rate == "0.92"
    assert reparsed.rows.price_source_configs[0].provider_key == "nbp"

    preview = preview_rollback_import(db.factory, secure_ctx, batch_id)
    assert preview.mode == "restore"
    assert preview.blocked_reasons == ()
    rollback_import(db.factory, secure_ctx, batch_id)
    with db.factory() as session:
        assert CategoryRepository(session, target_ctx).list() == []
        assert TransactionRepository(session, target_ctx).list() == []
        assert BudgetLineRepository(session, target_ctx).list() == []
        assert MonthStateRepository(session, target_ctx).list() == []
        assert NetWorthCategoryRepository(session, target_ctx).list() == []
        assert NetWorthItemRepository(session, target_ctx).list() == []
        assert ItemValuationRepository(session, target_ctx).list() == []
        assert NetWorthSnapshotRepository(session, target_ctx).list() == []
        assert AssetClassRepository(session, target_ctx).list() == []
        assert InstrumentRepository(session, target_ctx).list() == []
        assert InstrumentAllocationRepository(session, target_ctx).list() == []
        assert InvestmentTransactionRepository(session, target_ctx).list() == []
        assert BondTermsRepository(session, target_ctx).list() == []
        assert PricePointRepository(session, target_ctx).list() == []
        assert FxRateRepository(session, target_ctx).list() == []
        assert PriceSourceConfigRepository(session, target_ctx).list() == []
        assert RiskTargetPolicyRepository(session, target_ctx).list() == []
        workspace = session.get(Workspace, target)
        assert workspace is not None and workspace.name == "Restored"
        event = session.query(AuditEvent).filter(AuditEvent.action == "import.rolled_back").one()
        assert event.data["mode"] == "restore"
        assert event.data["months_deleted"] == 1


def test_restore_rollback_is_refused_after_a_change(db: WorkspaceDb, data_dir: Path) -> None:
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, _archive(_rows()), ctx=target_ctx)
    _plan(db, data_dir, batch_id, ctx=target_ctx)
    _apply(db, data_dir, batch_id, ctx=target_ctx)

    later = db.clock.now() + timedelta(seconds=1)
    with db.factory.begin() as session:
        session.execute(
            update(Category)
            .where(Category.workspace_id == target)
            .values(name="Changed", updated_at=later)
        )
    preview = preview_rollback_import(db.factory, target_ctx, batch_id)
    assert "restore_rows_changed" in preview.blocked_reasons
    with pytest.raises(ImportRestoreRollbackBlocked):
        rollback_import(db.factory, target_ctx, batch_id)


@pytest.mark.parametrize(
    ("fixture", "taxes", "upcoming"),
    [
        ("workspace-archive-v1.0.zip", False, None),
        ("workspace-archive-v1.1.zip", True, 14),
        ("workspace-archive-v1.2.zip", True, 14),
        ("workspace-archive-v1.3.zip", True, 14),
        ("workspace-archive-v1.4.zip", True, 14),
        ("workspace-archive-v1.5.zip", True, 14),
        ("workspace-archive-v1.6.zip", True, 14),
        ("workspace-archive-v1.7.zip", True, 14),
        ("workspace-archive-v1.8.zip", True, 14),
        ("workspace-archive-v2.0.zip", True, 14),
        ("workspace-archive-v2.1.zip", True, 14),
        ("workspace-archive-v2.2.zip", True, 14),
        ("workspace-archive-v2.3.zip", True, 14),
        ("workspace-archive-v2.4.zip", True, 14),
        ("workspace-archive-v2.5.zip", True, 14),
        ("workspace-archive-v2.6.zip", True, 14),
        ("workspace-archive-v2.7.zip", True, 14),
    ],
)
def test_restore_reads_released_golden_archives(
    db: WorkspaceDb, data_dir: Path, fixture: str, taxes: bool, upcoming: int | None
) -> None:
    content = (Path(__file__).parents[1] / "fixtures" / fixture).read_bytes()
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, content, ctx=ctx)
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["counts"]["invalid"] == 0, report
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        workspace = session.get(Workspace, target)
        assert workspace is not None
        assert workspace.taxes_enabled is taxes
        assert workspace.upcoming_days == upcoming
        assert CategoryRepository(session, ctx).list()
        assert TransactionRepository(session, ctx).list()
        if fixture == "workspace-archive-v2.5.zip":
            source = session.scalars(select(IncomeSource)).one()
            assert source.default_units_per_click == Decimal("7.5")


def test_restore_reads_the_v1_2_golden_archive(db: WorkspaceDb, data_dir: Path) -> None:
    content = (Path(__file__).parents[1] / "fixtures" / "workspace-archive-v1.2.zip").read_bytes()
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, content, ctx=ctx)
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["counts"]["invalid"] == 0, report
    assert report["counts"]["networth_categories_created"] == 1
    assert report["counts"]["networth_items_created"] == 2
    assert report["counts"]["item_valuations_created"] == 2
    assert report["counts"]["networth_snapshots_created"] == 1
    assert report["counts"]["linked_items_unlinked"] == 1
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        categories = NetWorthCategoryRepository(session, ctx).ordered()
        items = NetWorthItemRepository(session, ctx).ordered()
        assert [row.name for row in categories] == ["Vehicles"]
        assert [row.name for row in items] == ["Car", "Brokerage"]
        assert {row.valuation_mode for row in items} == {"manual"}
        assert {row.name: row.estimate_between for row in items} == {
            "Car": True,
            "Brokerage": True,
        }
        car = next(row for row in items if row.name == "Car")
        values = ItemValuationRepository(session, ctx).for_item(car.id)
        assert [row.value_minor for row in values] == [1200000, 1205000]
        snapshots = NetWorthSnapshotRepository(session, ctx).for_range(None)
        assert snapshots[0].breakdown["categories"][0]["category_id"] == str(categories[0].id)


def test_restore_reads_the_v1_4_golden_archive_without_loan_files(
    db: WorkspaceDb, data_dir: Path
) -> None:
    from assetboard.db.repositories import LoanRepository, ReferenceRateRepository

    content = (Path(__file__).parents[1] / "fixtures" / "workspace-archive-v1.4.zip").read_bytes()
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, content, ctx=ctx)
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["counts"]["invalid"] == 0, report
    assert report["counts"]["loans_created"] == 0
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        assert LoanRepository(session, ctx).list() == []
        assert ReferenceRateRepository(session, ctx).list() == []


def test_v1_3_portfolio_link_restores_through_the_missing_target_fallback(
    db: WorkspaceDb, data_dir: Path
) -> None:
    content = (Path(__file__).parents[1] / "fixtures" / "workspace-archive-v1.3.zip").read_bytes()
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, content, ctx=ctx)
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["counts"]["invalid"] == 0, report
    assert report["counts"]["linked_items_unlinked"] == 1
    assert [warning["code"] for warning in report["warnings"]] == ["link_target_missing"]
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        items = NetWorthItemRepository(session, ctx).ordered()
        brokerage = next(row for row in items if row.name == "Brokerage")
        assert brokerage.valuation_mode == "manual"
        assert brokerage.link_type is None and brokerage.link_id is None
        assert AssetClassRepository(session, ctx).list() == []
        assert InstrumentRepository(session, ctx).list() == []


def test_keyed_providers_restore_disabled_with_a_reentry_warning(
    db: WorkspaceDb, data_dir: Path
) -> None:
    rows = replace(
        _rows(),
        price_source_configs=(
            *_rows().price_source_configs,
            PriceSourceConfigRow(str(uuid4()), "eodhd", "true", 20, '{"USD":"2026-02-01"}'),
        ),
    )
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, _archive(rows), ctx=ctx)
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["counts"]["invalid"] == 0, report
    warnings = [
        warning for warning in report["warnings"] if warning["code"] == "provider_key_required"
    ]
    assert warnings == [
        {
            "file": "price_source_configs.csv",
            "line": 3,
            "column": "provider_key",
            "code": "provider_key_required",
            "message": "provider_key_required",
            "provider": "eodhd",
        }
    ]
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        configs = {
            row.provider_key: row for row in PriceSourceConfigRepository(session, ctx).list()
        }
    assert configs["nbp"].enabled is True
    assert configs["eodhd"].enabled is False
    assert configs["eodhd"].settings_encrypted is None
    assert configs["eodhd"].fx_backfilled == '{"USD":"2026-02-01"}'


def _as_v1_2_without_estimate(content: bytes) -> bytes:
    with zipfile.ZipFile(BytesIO(content)) as source:
        files = {name: source.read(name) for name in source.namelist()}
    rows = list(csv.reader(StringIO(files["networth_items.csv"].decode("utf-8"), newline="")))
    column = rows[0].index("estimate_between")
    for row in rows:
        del row[column]
    output = StringIO(newline="")
    csv.writer(output, lineterminator="\r\n").writerows(rows)
    files["networth_items.csv"] = output.getvalue().encode("utf-8")
    manifest = json.loads(
        manifest_bytes(
            files,
            app_name="AssetBoard",
            app_version="test",
            exported_at=EXPORTED_AT,
            base_currency="EUR",
        )
    )
    manifest["format_version"] = "1.2"
    files.pop("fire_plan.csv", None)
    files.pop("fire_events.csv", None)
    manifest["files"] = [
        entry
        for entry in manifest["files"]
        if entry["path"] not in {"fire_plan.csv", "fire_events.csv"}
    ]
    files["manifest.json"] = json.dumps(manifest).encode("utf-8")
    archive = BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for name, data in files.items():
            target.writestr(name, data)
    return archive.getvalue()


def test_restore_v1_2_applies_estimate_defaults_by_side(db: WorkspaceDb, data_dir: Path) -> None:
    rows = _rows()
    category_id = uuid4()
    rows = replace(
        rows,
        networth_categories=(
            *rows.networth_categories,
            NetWorthCategoryRow(str(category_id), "liability", "Mortgage", "#a35d3b", 0, None),
        ),
        networth_items=(
            *rows.networth_items,
            NetWorthItemRow(
                str(uuid4()),
                "liability",
                "Mortgage",
                str(category_id),
                "Loan",
                "EUR",
                "",
                None,
                "manual",
                None,
                None,
                "true",
                "false",
                None,
                "",
            ),
        ),
    )
    content = _as_v1_2_without_estimate(_archive(rows))
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, content, ctx=ctx)
    assert _plan(db, data_dir, batch_id, ctx=ctx)["counts"]["invalid"] == 0
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        items = NetWorthItemRepository(session, ctx).ordered()
    assert {row.name: row.estimate_between for row in items} == {
        "Car": True,
        "Brokerage": True,
        "Loan": False,
    }


def test_restored_legacy_snapshot_rows_are_ignored_by_history(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    rows = _rows()
    # Keep only the manual Car item: the linked brokerage would add portfolio value and blur
    # the exact total this test checks.
    rows = replace(rows, networth_items=(rows.networth_items[0],))
    batch_id = _upload(db, data_dir, _archive(rows), ctx=ctx)
    assert _plan(db, data_dir, batch_id, ctx=ctx)["counts"]["invalid"] == 0
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        snapshot = NetWorthSnapshotRepository(session, ctx).for_range(None)[0]
    assert (snapshot.as_of, snapshot.assets_minor) == (date(2026, 1, 31), 1_200_000)

    data = networth_history(db.factory, ctx, "all")
    assert data.points[0].as_of == date(2026, 2, 28)
    assert all(point.as_of != snapshot.as_of for point in data.points)
    # The corrected 12,050.00 valuation, not the stored 12,000.00 snapshot total.
    assert data.points[0].assets == Money(1_205_000, "EUR")


def test_restore_keeps_unknown_breakdown_category_ids(db: WorkspaceDb, data_dir: Path) -> None:
    rows = _rows()
    unknown = str(uuid4())
    snapshot = replace(
        rows.networth_snapshots[0],
        breakdown=(
            '{"categories":[{"category_id":"'
            + unknown
            + '","side":"asset","total_minor":1200000}],"not_counted":'
            '{"non_base":0,"no_value":0,"unavailable":0},"v":1}'
        ),
    )
    rows = replace(rows, networth_snapshots=(snapshot,))
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, _archive(rows), ctx=ctx)
    assert _plan(db, data_dir, batch_id, ctx=ctx)["counts"]["invalid"] == 0
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        stored = NetWorthSnapshotRepository(session, ctx).for_range(None)[0]
        assert stored.breakdown["categories"][0]["category_id"] == unknown


def test_lone_exported_item_valuations_import_as_duplicates(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    rows = _rows()
    batch_id = _upload(db, data_dir, _archive(rows), ctx=ctx)
    assert _plan(db, data_dir, batch_id, ctx=ctx)["counts"]["invalid"] == 0
    _apply(db, data_dir, batch_id, ctx=ctx)

    exported = export_workspace(db.factory, ctx).content
    with zipfile.ZipFile(BytesIO(exported)) as archive:
        content = archive.read("item_valuations.csv")
    lone = _upload(db, data_dir, content, ctx=ctx, mode="merge")
    report = _plan(db, data_dir, lone, ctx=ctx)
    assert report["source"] == "item_valuations_csv"
    assert report["counts"]["to_create"] == 0
    assert report["counts"]["duplicates_skipped"] == 2
    assert {entry["code"] for entry in report["skipped"]} == {"already_imported"}
    _apply(db, data_dir, lone, ctx=ctx)
    with db.factory() as session:
        assert len(ItemValuationRepository(session, ctx).list()) == 2


def test_newer_major_archive_is_refused_and_newer_minor_warns(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    major_batch = _upload(db, data_dir, _with_version(_archive(_rows()), "3.0"), ctx=ctx)
    major = _plan(db, data_dir, major_batch, ctx=ctx)
    assert major["errors"][0]["code"] == "newer_major_version"
    assert major["counts"]["invalid"] == 1

    minor_batch = _upload(db, data_dir, _with_version(_archive(_rows()), "2.8"), ctx=ctx)
    minor = _plan(db, data_dir, minor_batch, ctx=ctx)
    assert minor["counts"]["invalid"] == 0
    assert any(warning["code"] == "newer_minor_version" for warning in minor["warnings"])


def test_merge_settings_diff_uses_1_0_defaults(db: WorkspaceDb, data_dir: Path) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    content = (Path(__file__).parents[1] / "fixtures" / "workspace-archive-v1.0.zip").read_bytes()
    batch_id = _upload(db, data_dir, content, ctx=ctx, mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert "taxes_enabled" not in report["settings_diff"]
    assert "upcoming_days" not in report["settings_diff"]


def test_restore_apply_detects_a_workspace_that_became_non_empty(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    rows = _rows()
    batch_id = _upload(db, data_dir, _archive(rows), ctx=ctx)
    _plan(db, data_dir, batch_id, ctx=ctx)
    with db.factory.begin() as session:
        CategoryRepository(session, ctx).create(
            name="Added elsewhere",
            name_key="added elsewhere",
            kind="expense",
            treatment="regular",
            color="#111111",
            sort_order=0,
        )
    with pytest.raises(ImportConfirmationRequired):
        _apply(db, data_dir, batch_id, ctx=ctx)
    with pytest.raises(ImportRestoreUnavailable):
        _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        batch = session.get(ImportBatch, batch_id)
        assert batch is not None and batch.status == "planned"
        assert batch.report is not None
        assert batch.report["errors"][0]["code"] == "workspace_not_empty"


def test_merge_records_malformed_rows_instead_of_dropping_them() -> None:
    rows = ArchiveRows(
        workspace={
            "name": "Home",
            "base_currency": "EUR",
            "country_code": None,
            "timezone": "UTC",
            "locale": "en",
            "auto_copy_plan": False,
            "taxes_enabled": False,
            "upcoming_days": None,
        },
        categories=(CategoryRow(str(FOOD), "expense", "Food", "regular", "#111111", 0, None),),
        budget_lines=(BudgetLineRow("2026-02", "expense", "Food", "oops", "EUR", str(FOOD)),),
        transactions=(
            TransactionRow(
                "2026-02-02", "expense", "oops", "EUR", "Food", "Broken", str(FOOD),
                str(uuid4()), None,
            ),
        ),
        months=(),
    )  # fmt: skip
    archive = ParsedArchive(manifest={}, files={}, rows=rows)
    sources = _source_categories(rows.categories)
    collected = _collect_sources(
        archive,
        sources=sources,
        currency="EUR",
        today=date(2026, 3, 1),
        closed=frozenset(),
        out_of_time=lambda: False,
    )
    assert collected.invalid == 2
    assert {(entry["file"], entry["code"]) for entry in collected.errors} == {
        ("transactions.csv", "invalid_amount"),
        ("budget_lines.csv", "invalid_amount"),
    }


def test_restore_rejects_duplicate_active_category_names(db: WorkspaceDb, data_dir: Path) -> None:
    rows = _rows()
    duplicate = ArchiveRows(
        workspace=rows.workspace,
        categories=(
            *rows.categories,
            CategoryRow(
                str(uuid4()),
                "expense",
                "food",
                "regular",
                "#111111",
                2,
                None,
            ),
        ),
        budget_lines=(),
        transactions=(),
        months=(),
    )
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, _archive(duplicate), ctx=ctx)
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["errors"][0]["code"] == "duplicate_category_name"
    with pytest.raises(ServiceImportError):
        _apply(db, data_dir, batch_id, ctx=ctx)


def test_restore_rollback_refuses_a_row_added_after_it(db: WorkspaceDb, data_dir: Path) -> None:
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    rows = _rows()
    batch_id = _upload(db, data_dir, _archive(rows), ctx=ctx)
    _plan(db, data_dir, batch_id, ctx=ctx)
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory.begin() as session:
        category = CategoryRepository(session, ctx).ordered()[0]
        TransactionRepository(session, ctx).create(
            direction="expense",
            day=date(2026, 3, 2),
            amount_minor=100,
            currency="EUR",
            category_id=category.id,
            description="Added later",
            description_key="added later",
            source="manual",
            created_by_user_id=db.users["own"],
        )
    preview = preview_rollback_import(db.factory, ctx, batch_id)
    assert "restore_rows_added" in preview.blocked_reasons
    with pytest.raises(ImportRestoreRollbackBlocked):
        rollback_import(db.factory, ctx, batch_id)


def test_restore_rollback_refuses_settings_month_and_m3_changes(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, _archive(_rows()), ctx=target_ctx)
    _plan(db, data_dir, batch_id, ctx=target_ctx)
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    later_clock = type(db.clock)((db.clock.now() + timedelta(seconds=1)).isoformat())
    with db.factory.begin() as session:
        session.info["clock"] = later_clock
        workspace = session.get(Workspace, target)
        assert workspace is not None
        workspace.name = "Changed"
        session.flush()
        month = MonthStateRepository(session, target_ctx).list()[0]
        MonthStateRepository(session, target_ctx).update(month.id, closed_at=None)
        category = CategoryRepository(session, target_ctx).ordered()[0]
        ScheduledItemRepository(session, target_ctx).create(
            name="Rent",
            direction="expense",
            category_id=category.id,
            amount_mode="fixed",
            amount_minor=1000,
            currency="EUR",
            start_date=date(2026, 3, 1),
            freq="monthly",
            interval=1,
            weekdays=[],
            month_day="first",
            month=1,
            weekend_policy="none",
        )
    preview = preview_rollback_import(db.factory, target_ctx, batch_id)
    assert {
        "restore_months_changed",
        "restore_settings_changed",
        "restore_rows_added",
    } <= set(preview.blocked_reasons)
    with pytest.raises(ImportRestoreRollbackBlocked):
        rollback_import(db.factory, target_ctx, batch_id)


def test_restore_rollback_owner_only_and_stepping_clock(db: WorkspaceDb, data_dir: Path) -> None:
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, _archive(_rows()), ctx=target_ctx)
    _plan(db, data_dir, batch_id, ctx=target_ctx)

    class SteppingClock(Clock):
        def __init__(self) -> None:
            self.value = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)

        def now(self) -> datetime:
            self.value += timedelta(microseconds=1)
            return self.value

        def today(self, tz: str) -> date:
            del tz
            return self.value.date()

    stepping_clock = SteppingClock()
    db.factory.configure(info={"clock": stepping_clock})
    stepping = replace(target_ctx, clock=stepping_clock)
    _apply(db, data_dir, batch_id, ctx=stepping)
    preview = preview_rollback_import(db.factory, target_ctx, batch_id)
    assert preview.blocked_reasons == ()
    rollback_import(db.factory, target_ctx, batch_id)


def test_merge_into_source_workspace_creates_nothing(db: WorkspaceDb, data_dir: Path) -> None:
    _source_workspace(db)
    content = export_workspace(db.factory, db.ctx("own", "owner")).content
    batch_id = _upload(db, data_dir, content, ctx=db.ctx("own", "owner"), mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=db.ctx("own", "owner"))
    assert report["counts"]["to_create"] == 0, report
    assert [warning["code"] for warning in report["warnings"]] == [
        "networth_restore_only",
        "investment_restore_only",
        "loan_restore_only",
        "fire_restore_only",
        "recurring_restore_only",
    ]
    _apply(db, data_dir, batch_id, ctx=db.ctx("own", "owner"))
    with db.factory() as session:
        assert len(CategoryRepository(session, db.ctx("own", "owner")).list()) == 3
        assert len(TransactionRepository(session, db.ctx("own", "owner")).list()) == 4
        assert len(NetWorthItemRepository(session, db.ctx("own", "owner")).list()) == 2
        assert len(ItemValuationRepository(session, db.ctx("own", "owner")).list()) == 2


def test_merge_into_another_workspace_keeps_settings_and_maps_archived(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    content = _archive(_rows())
    batch_id = _upload(db, data_dir, content, ctx=target_ctx, mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=target_ctx)
    assert report["counts"]["invalid"] == 0, report
    assert report["archive_closed_months"] == ["2026-02"]
    assert "timezone" in report["settings_diff"]
    assert "investment_cost_basis" in report["settings_diff"]
    assert "risk_target_policy" in report["settings_diff"]
    assert [warning["code"] for warning in report["warnings"]] == [
        "networth_restore_only",
        "investment_restore_only",
        "loan_restore_only",
        "fire_restore_only",
        "recurring_restore_only",
    ]
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    with db.factory() as session:
        assert CategoryRepository(session, target_ctx).list()
        transactions = TransactionRepository(session, target_ctx).list()
        assert len(transactions) == 2  # the deleted Car row is not imported in merge mode
        assert {row.description for row in transactions} == {"February", "Bakery"}
        lines = BudgetLineRepository(session, target_ctx).list()
        assert [(line.month, line.planned_minor) for line in lines] == [(date(2026, 2, 1), 5000)]
        months = MonthStateRepository(session, target_ctx).list()
        assert len(months) == 1 and months[0].plan_started_at is not None
        workspace = session.get(Workspace, target)
        assert workspace is not None and workspace.name == "Restored"


def test_merge_keeps_active_and_archived_categories_with_one_name(
    db: WorkspaceDb, data_dir: Path
) -> None:
    active = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
    archived = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
    rows = ArchiveRows(
        workspace={
            "name": "Home",
            "base_currency": "EUR",
            "country_code": None,
            "timezone": "UTC",
            "locale": "en",
            "auto_copy_plan": False,
            "taxes_enabled": False,
            "upcoming_days": None,
        },
        categories=(
            CategoryRow(str(active), "expense", "Car", "regular", "#111111", 0, None),
            CategoryRow(
                str(archived),
                "expense",
                "Car",
                "regular",
                "#222222",
                1,
                "2025-12-31T18:05:00Z",
            ),
        ),
        budget_lines=(
            BudgetLineRow("2026-02", "expense", "Car", "10.00", "EUR", str(active)),
            BudgetLineRow("2026-02", "expense", "Car", "20.00", "EUR", str(archived)),
        ),
        transactions=(
            TransactionRow(
                "2026-02-02",
                "expense",
                "1.00",
                "EUR",
                "Car",
                "Active",
                str(active),
                str(uuid4()),
                None,
            ),
            TransactionRow(
                "2026-02-03",
                "expense",
                "2.00",
                "EUR",
                "Car",
                "Archived",
                str(archived),
                str(uuid4()),
                None,
            ),
        ),
        months=(),
    )
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, _archive(rows), ctx=ctx, mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    car_entries = [
        entry
        for entry in report["mapping"]
        if entry["kind"] == "expense" and entry["source_name_key"] == "car"
    ]
    assert {entry["source_id"] for entry in car_entries} == {str(active), str(archived)}
    assert {entry["action"] for entry in car_entries} == {"create"}
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        categories = CategoryRepository(session, ctx).list()
        cars = [row for row in categories if row.name == "Car"]
        assert len(cars) == 2
        assert {row.archived_at is not None for row in cars} == {False, True}
        transactions = TransactionRepository(session, ctx).list()
        assert len(transactions) == 2
        lines = BudgetLineRepository(session, ctx).list()
        assert [line.planned_minor for line in lines] == [1000]


def test_merge_skips_closed_and_future_rows_but_restore_keeps_them(
    db: WorkspaceDb, data_dir: Path
) -> None:
    rows = ArchiveRows(
        workspace={
            "name": "Home",
            "base_currency": "EUR",
            "country_code": None,
            "timezone": "UTC",
            "locale": "en",
            "auto_copy_plan": False,
            "taxes_enabled": False,
            "upcoming_days": None,
        },
        categories=(CategoryRow(str(FOOD), "expense", "Food", "regular", "#111111", 0, None),),
        budget_lines=(BudgetLineRow("2026-02", "expense", "Food", "10.00", "EUR", str(FOOD)),),
        transactions=(
            TransactionRow(
                "2026-02-02", "expense", "1.00", "EUR", "Food", "Closed", str(FOOD),
                str(uuid4()), None,
            ),
            TransactionRow(
                "2026-01-02", "expense", "2.00", "EUR", "Food", "Open", str(FOOD),
                str(uuid4()), None,
            ),
            TransactionRow(
                "2026-04-02", "expense", "3.00", "EUR", "Food", "Future", str(FOOD),
                str(uuid4()), None,
            ),
        ),
        months=(),
    )  # fmt: skip
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        MonthStateRepository(session, ctx).create_restored(
            month=YearMonth(2026, 2),
            closed_at=db.clock.now(),
            closed_by_user_id=db.users["own"],
            plan_started_at=None,
            created_at=db.clock.now(),
            updated_at=db.clock.now(),
        )
    batch_id = _upload(db, data_dir, _archive(rows), ctx=ctx, mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["counts"]["closed_months_skipped"] == 2
    assert report["counts"]["future_dates_skipped"] == 1
    assert report["counts"]["to_create"] == 2  # the category and the open transaction
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        assert [row.description for row in TransactionRepository(session, ctx).list()] == ["Open"]

    with pytest.raises(ImportRestoreUnavailable):
        _upload(db, data_dir, _archive(rows), ctx=ctx, mode="restore")


def test_merge_maps_one_archive_category_to_an_existing_one(
    db: WorkspaceDb, data_dir: Path
) -> None:
    source = UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")
    rows = ArchiveRows(
        workspace={
            "name": "Home",
            "base_currency": "EUR",
            "country_code": None,
            "timezone": "UTC",
            "locale": "en",
            "auto_copy_plan": False,
            "taxes_enabled": False,
            "upcoming_days": None,
        },
        categories=(CategoryRow(str(source), "expense", "Car", "regular", "#111111", 0, None),),
        budget_lines=(),
        transactions=(
            TransactionRow(
                "2026-02-02",
                "expense",
                "1.00",
                "EUR",
                "Car",
                "Fuel",
                str(source),
                str(uuid4()),
                None,
            ),
        ),
        months=(),
    )
    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        transport = CategoryRepository(session, ctx).create(
            name="Transport",
            name_key="transport",
            kind="expense",
            treatment="regular",
            color="#333333",
            sort_order=0,
        )
    batch_id = _upload(db, data_dir, _archive(rows), ctx=ctx, mode="merge")
    _plan(db, data_dir, batch_id, ctx=ctx)
    options = {
        "mappings": [
            {
                "source_id": str(source),
                "kind": "expense",
                "source_name_key": "car",
                "action": "map",
                "category_id": str(transport.id),
                "create_name": "Car",
                "create_treatment": "regular",
                "create_color": "#111111",
            }
        ]
    }
    update_import_preview(db.factory, ctx, data_dir, batch_id, _adapters(), options=options)
    apply_import(
        db.factory,
        ctx,
        data_dir,
        batch_id,
        _adapters(),
        options=options,
    )
    with db.factory() as session:
        categories = CategoryRepository(session, ctx).list()
        assert [row.name for row in categories] == ["Transport"]
        [transaction] = TransactionRepository(session, ctx).list()
        assert transaction.category_id == transport.id


def test_merge_refuses_currency_mismatch_and_restore_accepts_it(
    db: WorkspaceDb, data_dir: Path
) -> None:
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    content = _archive(_rows(currency="PLN"))
    batch_id = _upload(db, data_dir, content, ctx=target_ctx, mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=target_ctx)
    assert report["refused"] is True
    assert report["errors"][0]["code"] == "currency_mismatch"
    with pytest.raises(ImportRefused):
        _apply(db, data_dir, batch_id, ctx=target_ctx)

    restore_batch = _upload(db, data_dir, content, ctx=target_ctx, mode="restore")
    restore_report = _plan(db, data_dir, restore_batch, ctx=target_ctx)
    assert restore_report["counts"]["invalid"] == 0, restore_report
    _apply(db, data_dir, restore_batch, ctx=target_ctx)


def test_lone_reference_rate_values_merge_creates_reports_and_keeps_stored_values(
    db: WorkspaceDb, data_dir: Path
) -> None:
    from assetboard.db.repositories import ReferenceRateRepository, ReferenceRateValueRepository

    ctx = db.ctx("own", "owner")
    content = (
        b"reference_rate,effective_from,value_bp\r\n"
        b"WIBOR,2026-01-01,575\r\n"
        b"WIBOR,2026-06-01,600\r\n"
    )
    batch_id = _upload(db, data_dir, content, ctx=ctx, mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["source"] == "reference_rate_values_csv"
    assert report["counts"]["to_create"] == 2
    assert report["counts"]["reference_rates_created"] == 1
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        rate = ReferenceRateRepository(session, ctx).by_name_key("wibor")
        assert rate is not None
        values = ReferenceRateValueRepository(session, ctx).for_rate(rate.id)
        assert [(value.effective_from.isoformat(), value.value_bp) for value in values] == [
            ("2026-01-01", 575),
            ("2026-06-01", 600),
        ]

    batch_id = _upload(
        db,
        data_dir,
        (
            b"reference_rate,effective_from,value_bp\r\n"
            b"WIBOR,2026-01-01,575\r\n"
            b"WIBOR,2026-06-01,625\r\n"
            b"EURIBOR,2026-01-01,300\r\n"
        ),
        ctx=ctx,
        mode="merge",
    )
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["counts"]["to_create"] == 1
    assert report["counts"]["duplicates_skipped"] == 1
    assert report["counts"]["conflicts_skipped"] == 1
    assert report["counts"]["reference_rates_created"] == 1
    assert {entry["code"] for entry in report["skipped"]} == {
        "already_imported",
        "reference_rate_value_differs",
    }
    _apply(db, data_dir, batch_id, ctx=ctx)
    with db.factory() as session:
        rates = ReferenceRateRepository(session, ctx).ordered()
        assert [rate.name for rate in rates] == ["EURIBOR", "WIBOR"]
        wibor = next(rate for rate in rates if rate.name == "WIBOR")
        values = {
            value.effective_from.isoformat(): value.value_bp
            for value in ReferenceRateValueRepository(session, ctx).for_rate(wibor.id)
        }
        assert values == {"2026-01-01": 575, "2026-06-01": 600}


def test_lone_loan_archive_files_are_restore_only(db: WorkspaceDb, data_dir: Path) -> None:
    from assetboard.domain.archive import CSV_COLUMNS
    from assetboard.services.imports import ImportUnavailable

    ctx = db.ctx("own", "owner")
    output = StringIO()
    writer = csv.DictWriter(
        output,
        fieldnames=CSV_COLUMNS["loans.csv"],
        lineterminator="\r\n",
        extrasaction="ignore",
    )
    writer.writeheader()
    writer.writerow(
        {
            "id": str(MORTGAGE_LOAN),
            "name": "Loan",
            "kind": "annuity",
            "currency": "EUR",
            "first_payment_date": "2026-02-01",
            "term_months": "12",
            "payment_day": "1",
            "rate_mode": "fixed",
            "day_count": "monthly",
            "auto_record_payments": "false",
            "overpayment_mode": "none",
            "overpayment_strategy": "reduce_term",
        }
    )
    batch_id = _upload(db, data_dir, output.getvalue().encode(), ctx=ctx, mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["source"] == "loans_csv"
    with pytest.raises(ImportUnavailable):
        _apply(db, data_dir, batch_id, ctx=ctx)


def test_restore_into_a_fresh_database_preserves_loan_ids(db: WorkspaceDb, tmp_path: Path) -> None:
    from assetboard.db.repositories import (
        InstallmentPlanRepository,
        LoanRepository,
        ReferenceRateRepository,
        ReferenceRateValueRepository,
    )

    _loan_source_workspace(db)
    content = export_workspace(db.factory, db.ctx("own", "owner")).content
    fresh_dir = tmp_path / "fresh"
    fresh_dir.mkdir()
    fresh = workspace_db(fresh_dir)
    target_db = next(fresh)
    try:
        target_db.add_member("own", "owner")
        ctx = target_db.ctx("own", "owner")
        import_dir = tmp_path / "fresh-imports"
        import_dir.mkdir()
        batch_id = _upload(target_db, import_dir, content, ctx=ctx)
        report = _plan(target_db, import_dir, batch_id, ctx=ctx)
        assert report["counts"]["invalid"] == 0, report
        _apply(target_db, import_dir, batch_id, ctx=ctx)
        with target_db.factory() as session:
            assert LoanRepository(session, ctx).get(MORTGAGE_LOAN) is not None
            assert LoanRepository(session, ctx).get(PLAN_LOAN) is not None
            assert ReferenceRateRepository(session, ctx).get(RATE) is not None
            assert ReferenceRateValueRepository(session, ctx).get(RATE_VALUE) is not None
            plan = InstallmentPlanRepository(session, ctx).get(PLAN)
            assert plan is not None and plan.loan_id == PLAN_LOAN
            linked_item = next(
                row
                for row in NetWorthItemRepository(session, ctx).ordered()
                if row.name == "Mortgage"
            )
            assert linked_item.link_id == MORTGAGE_LOAN
    finally:
        target_db.engine.dispose()


def test_restore_rollback_removes_the_restored_loan_rows(db: WorkspaceDb, data_dir: Path) -> None:
    from assetboard.db.repositories import (
        InstallmentPlanRepository,
        LoanBalanceCheckpointRepository,
        LoanCostComponentRepository,
        LoanOverpaymentRepository,
        LoanPaymentRepository,
        LoanRateChangeRepository,
        LoanRepository,
        LoanScenarioRepository,
        LoanTransferRepository,
        ReferenceRateRepository,
        ReferenceRateValueRepository,
    )

    target = _target(db)
    ctx = db.ctx("own", "owner", workspace_id=target)
    rows = _loan_rows()
    payment = replace(
        rows.loan_payments[0],
        kind="overpayment",
        principal="0.00",
        interest="0.00",
        costs="0.00",
        overpayment=rows.loan_payments[0].total,
        planned_overpayment_id=rows.loan_overpayments[0].id,
    )
    batch_id = _upload(db, data_dir, _archive(replace(rows, loan_payments=(payment,))), ctx=ctx)
    report = _plan(db, data_dir, batch_id, ctx=ctx)
    assert report["counts"]["invalid"] == 0, report
    _apply(db, data_dir, batch_id, ctx=ctx)
    preview = preview_rollback_import(db.factory, ctx, batch_id)
    assert preview.blocked_reasons == ()
    rollback_import(db.factory, ctx, batch_id)
    with db.factory() as session:
        for repository in (
            ReferenceRateRepository,
            ReferenceRateValueRepository,
            LoanRepository,
            LoanRateChangeRepository,
            LoanCostComponentRepository,
            LoanOverpaymentRepository,
            LoanPaymentRepository,
            LoanBalanceCheckpointRepository,
            LoanScenarioRepository,
            LoanTransferRepository,
            InstallmentPlanRepository,
        ):
            assert repository(session, ctx).list() == []
        assert workspace_is_empty(session, ctx)


def test_loans_and_reference_rates_make_a_workspace_non_empty(db: WorkspaceDb) -> None:
    from assetboard.db.repositories import LoanRepository, ReferenceRateRepository

    ctx = db.ctx("own", "owner")
    with db.factory.begin() as session:
        assert workspace_is_empty(session, ctx)
        ReferenceRateRepository(session, ctx).create(name="WIBOR", name_key="wibor", notes="")
        assert not workspace_is_empty(session, ctx)
    with db.factory.begin() as session:
        LoanRepository(session, ctx).create(
            name="Mortgage",
            kind="annuity",
            currency="EUR",
            principal_original_minor=100_000,
            origination_date=date(2026, 1, 1),
            first_payment_date=date(2026, 2, 1),
            term_months=12,
            payment_day=1,
            rate_mode="fixed",
            margin_bp=None,
            reference_rate_id=None,
            installment_override_minor=None,
            overpayment_mode="none",
            overpayment_amount_minor=None,
            overpayment_strategy="reduce_term",
            archived_at=None,
        )
        assert not workspace_is_empty(session, ctx)


def _m3_source_workspace(db: WorkspaceDb) -> None:
    """One source with a tax rule, work logs, recurring rules and linked occurrences."""
    from assetboard.db.repositories import (
        IncomeSourceRepository,
        IncomeSourceTaxRuleRepository,
        ScheduledOccurrenceRepository,
        TaxRuleRepository,
        TaxRuleVersionRepository,
        WorkDayRepository,
        WorkLogRepository,
    )

    ctx = db.ctx("own", "owner")
    with db.factory.begin() as session:
        categories = CategoryRepository(session, ctx)
        food = categories.create(
            name="Food",
            name_key="food",
            kind="expense",
            treatment="regular",
            color="#4f9d69",
            sort_order=0,
        )
        salary = categories.create(
            name="Salary",
            name_key="salary",
            kind="income",
            treatment="regular",
            color="#2f7f5f",
            sort_order=0,
        )
        tax = TaxRuleRepository(session, ctx).create(
            name="VAT",
            kind="added",
            base="net",
            payment_day=20,
            payment_timing="next_month",
            payment_category_id=food.id,
        )
        TaxRuleVersionRepository(session, ctx).create(
            tax_rule_id=tax.id,
            effective_from=date(2026, 1, 1),
            mode="percent",
            rate_bp=2300,
        )
        source = IncomeSourceRepository(session, ctx).create(
            name="Clients",
            kind="variable",
            category_id=salary.id,
            currency="EUR",
            rate_minor=10_000,
            unit_label="day",
            pay_day=10,
            pay_lag_months=1,
            expected_mode="manual",
            average_months=3,
            active_from=date(2026, 1, 1),
        )
        attachment = IncomeSourceTaxRuleRepository(session, ctx).create(
            income_source_id=source.id,
            tax_rule_id=tax.id,
            sort_order=0,
            generate_payment=True,
            due_day=20,
            due_month_offset=1,
        )
        WorkLogRepository(session, ctx).create(
            income_source_id=source.id,
            work_month=date(2026, 2, 1),
            units=Decimal("12.5"),
        )
        WorkDayRepository(session, ctx).create(
            income_source_id=source.id,
            work_date=date(2026, 2, 2),
            units=Decimal("1"),
        )
        item = ScheduledItemRepository(session, ctx).create(
            name="Rent",
            direction="expense",
            category_id=food.id,
            amount_mode="fixed",
            amount_minor=100_000,
            currency="EUR",
            start_date=date(2026, 1, 1),
            freq="monthly",
            interval=1,
            weekdays=[],
            month_day="1",
            month=1,
            weekend_policy="none",
            notes="On the first",
            auto_post=False,
            reminder_lead_days=3,
        )
        occurrences = ScheduledOccurrenceRepository(session, ctx)
        occurrences.create(
            scheduled_item_id=item.id,
            income_source_id=None,
            work_month=None,
            parent_occurrence_id=None,
            income_source_tax_rule_id=None,
            direction="expense",
            category_id=food.id,
            nominal_date=date(2026, 2, 1),
            due_date=date(2026, 2, 1),
            expected_minor=100_000,
            currency="EUR",
            amount_state="confirmed",
            status="pending",
            generated_by="rule",
            label="Rent",
        )
        transaction = TransactionRepository(session, ctx).create(
            direction="expense",
            day=date(2026, 3, 1),
            amount_minor=100_000,
            currency="EUR",
            category_id=food.id,
            description="Rent paid",
            description_key="rent paid",
            source="recurring",
            created_by_user_id=db.users["own"],
        )
        occurrences.create(
            scheduled_item_id=item.id,
            income_source_id=None,
            work_month=None,
            parent_occurrence_id=None,
            income_source_tax_rule_id=None,
            direction="expense",
            category_id=food.id,
            nominal_date=date(2026, 3, 1),
            due_date=date(2026, 3, 1),
            expected_minor=100_000,
            currency="EUR",
            amount_state="confirmed",
            status="posted",
            generated_by="rule",
            transaction_id=transaction.id,
            label="Rent",
        )
        income_occurrence = occurrences.create(
            scheduled_item_id=None,
            income_source_id=source.id,
            work_month=date(2026, 2, 1),
            parent_occurrence_id=None,
            income_source_tax_rule_id=None,
            direction="income",
            category_id=salary.id,
            nominal_date=date(2026, 3, 10),
            due_date=date(2026, 3, 10),
            expected_minor=12_500,
            currency="EUR",
            amount_state="estimated",
            status="pending",
            generated_by="income",
            label="Clients, February",
        )
        occurrences.create(
            scheduled_item_id=None,
            income_source_id=None,
            work_month=None,
            parent_occurrence_id=income_occurrence.id,
            income_source_tax_rule_id=attachment.id,
            direction="expense",
            category_id=food.id,
            nominal_date=date(2026, 3, 20),
            due_date=date(2026, 3, 20),
            expected_minor=2_875,
            currency="EUR",
            amount_state="confirmed",
            status="pending",
            generated_by="tax",
            label="VAT on Clients",
        )


def test_m3_rows_export_restore_and_round_trip(db: WorkspaceDb, tmp_path: Path) -> None:
    _m3_source_workspace(db)
    source_ctx = db.ctx("own", "owner")
    first = export_workspace(db.factory, source_ctx).content
    parsed, errors = parse_archive(first)
    assert errors == (), errors
    assert parsed is not None
    assert parsed.manifest["format_version"] == "2.7"
    rows = parsed.rows
    assert [row.name for row in rows.tax_rules] == ["VAT"]
    assert rows.tax_rule_versions[0].rate_bp == 2300
    assert rows.income_sources[0].rate == "100.00"
    assert rows.income_sources[0].expected_mode == "manual"
    assert rows.income_source_tax_rules[0].generate_payment == "true"
    assert rows.work_logs[0].units == "12.5"
    assert rows.work_days[0].work_date == "2026-02-02"
    assert [row.name for row in rows.scheduled_items] == ["Rent"]
    assert rows.scheduled_items[0].weekdays == "[]"
    assert rows.scheduled_items[0].reminder_lead_days == 3
    assert len(rows.scheduled_occurrences) == 4
    posted = next(row for row in rows.scheduled_occurrences if row.status == "posted")
    assert any(row.id == posted.transaction_id for row in rows.transactions)
    assert any(
        row.generated_by == "tax" and row.parent_occurrence_id for row in rows.scheduled_occurrences
    )
    linked = next(row for row in rows.transactions if row.scheduled_occurrence_id)
    assert linked.scheduled_occurrence_id == posted.id
    assert linked.source == "recurring"

    fresh_dir = tmp_path / "fresh"
    fresh_dir.mkdir()
    fresh = workspace_db(fresh_dir)
    target_db = next(fresh)
    try:
        target_db.add_member("own", "owner")
        target_ctx = target_db.ctx("own", "owner")
        import_dir = tmp_path / "fresh-imports"
        import_dir.mkdir()
        batch_id = _upload(target_db, import_dir, first, ctx=target_ctx)
        report = _plan(target_db, import_dir, batch_id, ctx=target_ctx)
        assert report["counts"]["invalid"] == 0, report
        assert report["counts"]["scheduled_items_created"] == 1
        assert report["counts"]["scheduled_occurrences_created"] == 4
        assert report["counts"]["work_logs_created"] == 1
        assert report["counts"]["work_days_created"] == 1
        assert report["counts"]["tax_rule_versions_created"] == 1
        _apply(target_db, import_dir, batch_id, ctx=target_ctx)

        second = export_workspace(target_db.factory, target_ctx).content
        second_parsed, second_errors = parse_archive(second)
        assert second_errors == () and second_parsed is not None
        for name in (
            "scheduled_items.csv",
            "scheduled_occurrences.csv",
            "income_sources.csv",
            "tax_rules.csv",
            "tax_rule_versions.csv",
            "income_source_tax_rules.csv",
            "work_logs.csv",
            "work_days.csv",
            "transactions.csv",
        ):
            assert parsed.files[name] == second_parsed.files[name], name

        from assetboard.db.repositories import (
            IncomeSourceRepository,
            ScheduledOccurrenceRepository,
            WorkDayRepository,
            WorkLogRepository,
        )

        with target_db.factory() as session:
            source = IncomeSourceRepository(session, target_ctx).ordered()[0]
            assert source.rate_minor == 10_000
            assert WorkLogRepository(session, target_ctx).for_source(source.id)[0].units == Decimal(
                "12.5"
            )
            assert WorkDayRepository(session, target_ctx).for_month(
                source.id, date(2026, 2, 1), date(2026, 2, 28)
            )[0].units == Decimal("1")
            occurrences = ScheduledOccurrenceRepository(session, target_ctx)
            item = ScheduledItemRepository(session, target_ctx).ordered()[0]
            assert len(occurrences.for_item(item.id)) == 2
            assert len(occurrences.for_income_source(source.id)) == 1
    finally:
        target_db.engine.dispose()


def test_work_logs_merge_by_source_name_and_never_overwrite(
    db: WorkspaceDb, data_dir: Path
) -> None:
    from assetboard.db.repositories import IncomeSourceRepository, WorkLogRepository

    _m3_source_workspace(db)
    content = export_workspace(db.factory, db.ctx("own", "owner")).content

    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        category = CategoryRepository(session, target_ctx).create(
            name="Salary",
            name_key="salary",
            kind="income",
            treatment="regular",
            color="#2f7f5f",
            sort_order=0,
        )
        IncomeSourceRepository(session, target_ctx).create(
            name="Clients",
            kind="variable",
            category_id=category.id,
            currency="EUR",
            rate_minor=10_000,
            unit_label="day",
            pay_day=10,
            pay_lag_months=1,
            expected_mode="manual",
            average_months=3,
            active_from=date(2026, 1, 1),
        )
    batch_id = _upload(db, data_dir, content, ctx=target_ctx, mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=target_ctx)
    assert report["counts"]["invalid"] == 0, report
    assert report["counts"]["work_logs_created"] == 1
    assert any(warning["code"] == "recurring_restore_only" for warning in report["warnings"])
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    with db.factory() as session:
        source = IncomeSourceRepository(session, target_ctx).ordered()[0]
        logs = WorkLogRepository(session, target_ctx).for_source(source.id)
        assert [(row.work_month, row.units) for row in logs] == [
            (date(2026, 2, 1), Decimal("12.5"))
        ]
        assert not ScheduledItemRepository(session, target_ctx).any_exists()

    again = _upload(db, data_dir, content, ctx=target_ctx, mode="merge")
    repeated = _plan(db, data_dir, again, ctx=target_ctx)
    assert repeated["counts"]["to_create"] == 0
    assert any(entry["code"] == "already_logged" for entry in repeated["skipped"])

    standalone = b"income_source,work_month,units,derived_from_days\nClients,2026-03,9,false\n"
    batch_id = _upload(db, data_dir, standalone, ctx=target_ctx, mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=target_ctx)
    assert report["counts"]["invalid"] == 0, report
    assert report["counts"]["to_create"] == 1
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    with db.factory() as session:
        source = IncomeSourceRepository(session, target_ctx).ordered()[0]
        assert [
            row.work_month for row in WorkLogRepository(session, target_ctx).for_source(source.id)
        ] == [
            date(2026, 2, 1),
            date(2026, 3, 1),
        ]
    repeated_standalone = _upload(db, data_dir, standalone, ctx=target_ctx, mode="merge")
    repeated = _plan(db, data_dir, repeated_standalone, ctx=target_ctx)
    assert repeated["counts"]["to_create"] == 0
    assert any(entry["code"] == "already_logged" for entry in repeated["skipped"])


def test_restore_rollback_removes_the_restored_m3_rows(db: WorkspaceDb, data_dir: Path) -> None:
    from assetboard.db.repositories import (
        IncomeSourceRepository,
        ScheduledOccurrenceRepository,
        TaxRuleRepository,
        WorkLogRepository,
    )

    _m3_source_workspace(db)
    content = export_workspace(db.factory, db.ctx("own", "owner")).content
    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    batch_id = _upload(db, data_dir, content, ctx=target_ctx)
    assert _plan(db, data_dir, batch_id, ctx=target_ctx)["counts"]["invalid"] == 0
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    preview = preview_rollback_import(db.factory, target_ctx, batch_id)
    assert preview.blocked_reasons == ()
    result = rollback_import(db.factory, target_ctx, batch_id)
    assert result["m3_rows_deleted"] > 0
    with db.factory() as session:
        assert not ScheduledItemRepository(session, target_ctx).any_exists()
        assert not ScheduledOccurrenceRepository(session, target_ctx).any_exists()
        assert not IncomeSourceRepository(session, target_ctx).any_exists()
        assert not TaxRuleRepository(session, target_ctx).any_exists()
        assert not WorkLogRepository(session, target_ctx).any_exists()


def test_every_archive_parser_code_has_a_report_message() -> None:
    from assetboard.services.imports import _PARSER_CODES, REPORT_MESSAGES

    missing = set(_PARSER_CODES.values()) - set(REPORT_MESSAGES)
    assert not missing, sorted(missing)


def test_work_log_import_rollback_removes_logs_and_created_occurrences(
    db: WorkspaceDb, data_dir: Path
) -> None:
    from assetboard.db.repositories import (
        IncomeSourceRepository,
        ScheduledOccurrenceRepository,
        WorkLogRepository,
    )

    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        category = CategoryRepository(session, target_ctx).create(
            name="Salary",
            name_key="salary",
            kind="income",
            treatment="regular",
            color="#2f7f5f",
            sort_order=0,
        )
        IncomeSourceRepository(session, target_ctx).create(
            name="Clients",
            kind="variable",
            category_id=category.id,
            currency="EUR",
            rate_minor=10_000,
            unit_label="day",
            pay_day=10,
            pay_lag_months=1,
            expected_mode="manual",
            average_months=3,
            active_from=date(2026, 1, 1),
        )
    content = b"income_source,work_month,units\nClients,2026-03,10\n"
    batch_id = _upload(db, data_dir, content, ctx=target_ctx, mode="merge")
    assert _plan(db, data_dir, batch_id, ctx=target_ctx)["counts"]["invalid"] == 0
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    source = None
    with db.factory() as session:
        source = IncomeSourceRepository(session, target_ctx).ordered()[0]
        assert WorkLogRepository(session, target_ctx).for_source(source.id)
        assert ScheduledOccurrenceRepository(session, target_ctx).for_income_source(source.id)
    preview = preview_rollback_import(db.factory, target_ctx, batch_id)
    assert preview.counts["work_logs"] == 1
    assert preview.counts["work_log_occurrences"] >= 1
    counts = rollback_import(db.factory, target_ctx, batch_id)
    assert counts["work_logs"] == 1
    with db.factory() as session:
        assert not WorkLogRepository(session, target_ctx).for_source(source.id)
        assert not ScheduledOccurrenceRepository(session, target_ctx).for_income_source(source.id)


def test_work_log_merge_skips_a_closed_pay_month_and_a_fixed_source(
    db: WorkspaceDb, data_dir: Path
) -> None:
    from assetboard.db.repositories import (
        IncomeSourceRepository,
        MonthStateRepository,
        WorkLogRepository,
    )

    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        category = CategoryRepository(session, target_ctx).create(
            name="Salary",
            name_key="salary",
            kind="income",
            treatment="regular",
            color="#2f7f5f",
            sort_order=0,
        )
        IncomeSourceRepository(session, target_ctx).create(
            name="Clients",
            kind="variable",
            category_id=category.id,
            currency="EUR",
            rate_minor=10_000,
            unit_label="day",
            pay_day=10,
            pay_lag_months=1,
            expected_mode="manual",
            average_months=3,
            active_from=date(2026, 1, 1),
        )
        IncomeSourceRepository(session, target_ctx).create(
            name="Fixed",
            kind="fixed",
            category_id=category.id,
            currency="EUR",
            fixed_minor=100_000,
            unit_label="month",
            pay_day=10,
            pay_lag_months=0,
            expected_mode="manual",
            average_months=3,
            active_from=date(2026, 1, 1),
        )
        months = MonthStateRepository(session, target_ctx)
        state = months.create(YearMonth(2026, 4))
        months.update(state.id, closed_at=db.clock.now())
    content = b"income_source,work_month,units\nClients,2026-03,10\nFixed,2026-02,1\n"
    batch_id = _upload(db, data_dir, content, ctx=target_ctx, mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=target_ctx)
    assert report["counts"]["to_create"] == 0
    assert any(entry["code"] == "closed_month" for entry in report["skipped"])
    assert any(entry["code"] == "income_source_not_variable" for entry in report["skipped"])
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    with db.factory() as session:
        source = next(
            row
            for row in IncomeSourceRepository(session, target_ctx).ordered()
            if row.name == "Clients"
        )
        assert WorkLogRepository(session, target_ctx).for_source(source.id) == []


def test_archive_merge_duplicate_named_sources_do_not_fail(db: WorkspaceDb, data_dir: Path) -> None:
    from assetboard.db.repositories import IncomeSourceRepository, WorkLogRepository
    from assetboard.domain.archive import (
        ArchiveRows,
        CategoryRow,
        IncomeSourceRow,
        WorkLogRow,
    )

    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        category = CategoryRepository(session, target_ctx).create(
            name="Salary",
            name_key="salary",
            kind="income",
            treatment="regular",
            color="#2f7f5f",
            sort_order=0,
        )
        IncomeSourceRepository(session, target_ctx).create(
            name="Clients",
            kind="variable",
            category_id=category.id,
            currency="EUR",
            rate_minor=10_000,
            unit_label="day",
            pay_day=10,
            pay_lag_months=1,
            expected_mode="manual",
            average_months=3,
            active_from=date(2026, 1, 1),
        )
    category_id = str(uuid4())
    first = str(uuid4())
    second = str(uuid4())
    rows = ArchiveRows(
        workspace={
            "name": "Source",
            "base_currency": "EUR",
            "country_code": None,
            "timezone": "UTC",
            "locale": "en",
            "auto_copy_plan": False,
        },
        categories=(CategoryRow(category_id, "income", "Salary", "regular", "#2f7f5f", 0, None),),
        budget_lines=(),
        transactions=(),
        months=(),
        income_sources=(
            IncomeSourceRow(
                first,
                "Clients",
                "variable",
                category_id,
                "Salary",
                "EUR",
                "",
                "100.00",
                "day",
                "",
                10,
                1,
                "manual",
                "",
                3,
                "2026-01-01",
                None,
                None,
            ),
            IncomeSourceRow(
                second,
                "Clients",
                "variable",
                category_id,
                "Salary",
                "EUR",
                "",
                "100.00",
                "day",
                "",
                10,
                1,
                "manual",
                "",
                3,
                "2026-01-01",
                None,
                None,
            ),
        ),
        work_logs=(
            WorkLogRow(str(uuid4()), first, "Clients", "2026-02", "5", "false"),
            WorkLogRow(str(uuid4()), second, "Clients", "2026-02", "6", "false"),
        ),
    )
    content = _archive(rows)
    batch_id = _upload(db, data_dir, content, ctx=target_ctx, mode="merge")
    report = _plan(db, data_dir, batch_id, ctx=target_ctx)
    assert report["counts"]["invalid"] == 0, report
    assert report["counts"]["work_logs_created"] == 1
    assert report["counts"]["conflicts_skipped"] >= 1
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    with db.factory() as session:
        source = IncomeSourceRepository(session, target_ctx).ordered()[0]
        logs = WorkLogRepository(session, target_ctx).for_source(source.id)
        assert [(row.work_month, row.units) for row in logs] == [(date(2026, 2, 1), Decimal("5"))]


def test_work_log_rollback_restores_a_preexisting_occurrence_and_keeps_later_children(
    db: WorkspaceDb, data_dir: Path
) -> None:
    from assetboard.db.repositories import (
        IncomeSourceRepository,
        ScheduledOccurrenceRepository,
        WorkLogRepository,
    )

    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        category = CategoryRepository(session, target_ctx).create(
            name="Salary",
            name_key="salary",
            kind="income",
            treatment="regular",
            color="#2f7f5f",
            sort_order=0,
        )
        source = IncomeSourceRepository(session, target_ctx).create(
            name="Clients",
            kind="variable",
            category_id=category.id,
            currency="EUR",
            rate_minor=10_000,
            unit_label="day",
            pay_day=10,
            pay_lag_months=1,
            expected_mode="manual",
            average_months=3,
            active_from=date(2026, 1, 1),
        )
        parent = ScheduledOccurrenceRepository(session, target_ctx).create(
            scheduled_item_id=None,
            income_source_id=source.id,
            work_month=date(2026, 3, 1),
            parent_occurrence_id=None,
            income_source_tax_rule_id=None,
            direction="income",
            category_id=category.id,
            nominal_date=date(2026, 4, 10),
            due_date=date(2026, 4, 10),
            expected_minor=1234,
            currency="EUR",
            amount_state="estimated",
            status="pending",
            generated_by="income",
            label="Clients",
        )
    content = b"income_source,work_month,units\nClients,2026-03,10\n"
    batch_id = _upload(db, data_dir, content, ctx=target_ctx, mode="merge")
    _plan(db, data_dir, batch_id, ctx=target_ctx)
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    with db.factory.begin() as session:
        source = IncomeSourceRepository(session, target_ctx).ordered()[0]
        parent = ScheduledOccurrenceRepository(session, target_ctx).for_income_source(source.id)[0]
        assert parent.expected_minor == 100_000
        item = ScheduledItemRepository(session, target_ctx).create(
            name="Later tax",
            direction="expense",
            category_id=parent.category_id,
            amount_mode="fixed",
            amount_minor=1000,
            currency="EUR",
            start_date=date(2026, 4, 20),
            freq="once",
            interval=1,
            weekdays=[],
            month_day="1",
            month=1,
            weekend_policy="none",
        )
        ScheduledOccurrenceRepository(session, target_ctx).create(
            scheduled_item_id=item.id,
            income_source_id=None,
            work_month=None,
            parent_occurrence_id=parent.id,
            income_source_tax_rule_id=None,
            direction="expense",
            category_id=parent.category_id,
            nominal_date=date(2026, 4, 20),
            due_date=date(2026, 4, 20),
            expected_minor=1000,
            currency="EUR",
            amount_state="confirmed",
            status="pending",
            generated_by="rule",
            label="Later tax",
        )
    preview = preview_rollback_import(db.factory, target_ctx, batch_id)
    assert preview.counts["work_log_occurrences"] == 0
    rollback_import(db.factory, target_ctx, batch_id)
    with db.factory() as session:
        source = IncomeSourceRepository(session, target_ctx).ordered()[0]
        assert WorkLogRepository(session, target_ctx).for_source(source.id) == []
        parent = ScheduledOccurrenceRepository(session, target_ctx).for_income_source(source.id)[0]
        assert (parent.expected_minor, parent.amount_state) == (0, "estimated")
        children = ScheduledOccurrenceRepository(session, target_ctx).children(parent.id)
        assert [row.label for row in children] == ["Later tax"]


def test_work_log_rollback_removes_a_later_child_of_a_created_occurrence(
    db: WorkspaceDb, data_dir: Path
) -> None:
    from assetboard.db.repositories import (
        IncomeSourceRepository,
        ScheduledOccurrenceRepository,
        WorkLogRepository,
    )

    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        category = CategoryRepository(session, target_ctx).create(
            name="Salary",
            name_key="salary",
            kind="income",
            treatment="regular",
            color="#2f7f5f",
            sort_order=0,
        )
        source = IncomeSourceRepository(session, target_ctx).create(
            name="Clients",
            kind="variable",
            category_id=category.id,
            currency="EUR",
            rate_minor=10_000,
            unit_label="day",
            pay_day=10,
            pay_lag_months=1,
            expected_mode="manual",
            average_months=3,
            active_from=date(2026, 1, 1),
        )
    content = b"income_source,work_month,units\nClients,2026-03,10\n"
    batch_id = _upload(db, data_dir, content, ctx=target_ctx, mode="merge")
    _plan(db, data_dir, batch_id, ctx=target_ctx)
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    with db.factory.begin() as session:
        parent = ScheduledOccurrenceRepository(session, target_ctx).for_income_source(source.id)[0]
        item = ScheduledItemRepository(session, target_ctx).create(
            name="Later",
            direction="expense",
            category_id=parent.category_id,
            amount_mode="fixed",
            amount_minor=1000,
            currency="EUR",
            start_date=date(2026, 4, 20),
            freq="once",
            interval=1,
            weekdays=[],
            month_day="1",
            month=1,
            weekend_policy="none",
        )
        ScheduledOccurrenceRepository(session, target_ctx).create(
            scheduled_item_id=item.id,
            income_source_id=None,
            work_month=None,
            parent_occurrence_id=parent.id,
            income_source_tax_rule_id=None,
            direction="expense",
            category_id=parent.category_id,
            nominal_date=date(2026, 4, 20),
            due_date=date(2026, 4, 20),
            expected_minor=1000,
            currency="EUR",
            amount_state="confirmed",
            status="pending",
            generated_by="rule",
            label="Later",
        )
    preview = preview_rollback_import(db.factory, target_ctx, batch_id)
    assert preview.counts["work_log_occurrences"] == 2
    rollback_import(db.factory, target_ctx, batch_id)
    with db.factory() as session:
        assert WorkLogRepository(session, target_ctx).for_source(source.id) == []
        assert ScheduledOccurrenceRepository(session, target_ctx).for_income_source(source.id) == []


def test_work_log_rollback_refuses_a_closed_pay_month(db: WorkspaceDb, data_dir: Path) -> None:
    from assetboard.db.repositories import IncomeSourceRepository, MonthStateRepository
    from assetboard.services.imports import ImportClosedMonths

    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        category = CategoryRepository(session, target_ctx).create(
            name="Salary",
            name_key="salary",
            kind="income",
            treatment="regular",
            color="#2f7f5f",
            sort_order=0,
        )
        IncomeSourceRepository(session, target_ctx).create(
            name="Clients",
            kind="variable",
            category_id=category.id,
            currency="EUR",
            rate_minor=10_000,
            unit_label="day",
            pay_day=10,
            pay_lag_months=1,
            expected_mode="manual",
            average_months=3,
            active_from=date(2026, 1, 1),
        )
    content = b"income_source,work_month,units\nClients,2026-03,10\n"
    batch_id = _upload(db, data_dir, content, ctx=target_ctx, mode="merge")
    _plan(db, data_dir, batch_id, ctx=target_ctx)
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    with db.factory.begin() as session:
        months = MonthStateRepository(session, target_ctx)
        state = months.create(YearMonth(2026, 4))
        months.update(state.id, closed_at=db.clock.now())
    preview = preview_rollback_import(db.factory, target_ctx, batch_id)
    assert "2026-04" in preview.closed_months
    with pytest.raises(ImportClosedMonths):
        rollback_import(db.factory, target_ctx, batch_id)


def test_work_log_rollback_keeps_a_mixed_status_family(db: WorkspaceDb, data_dir: Path) -> None:
    from assetboard.db.repositories import (
        IncomeSourceRepository,
        IncomeSourceTaxRuleRepository,
        ScheduledOccurrenceRepository,
        TaxRuleRepository,
        TaxRuleVersionRepository,
        WorkLogRepository,
    )

    target = _target(db)
    target_ctx = db.ctx("own", "owner", workspace_id=target)
    with db.factory.begin() as session:
        categories = CategoryRepository(session, target_ctx)
        food = categories.create(
            name="Taxes",
            name_key="taxes",
            kind="expense",
            treatment="regular",
            color="#a35d3b",
            sort_order=0,
        )
        salary = categories.create(
            name="Salary",
            name_key="salary",
            kind="income",
            treatment="regular",
            color="#2f7f5f",
            sort_order=0,
        )
        tax = TaxRuleRepository(session, target_ctx).create(
            name="VAT",
            kind="added",
            base="net",
            payment_day=20,
            payment_timing="next_month",
            payment_category_id=food.id,
        )
        TaxRuleVersionRepository(session, target_ctx).create(
            tax_rule_id=tax.id,
            effective_from=date(2026, 1, 1),
            mode="percent",
            rate_bp=2300,
        )
        local = TaxRuleRepository(session, target_ctx).create(
            name="Local",
            kind="added",
            base="net",
            payment_day=21,
            payment_timing="next_month",
            payment_category_id=food.id,
        )
        TaxRuleVersionRepository(session, target_ctx).create(
            tax_rule_id=local.id,
            effective_from=date(2026, 1, 1),
            mode="percent",
            rate_bp=500,
        )
        source = IncomeSourceRepository(session, target_ctx).create(
            name="Clients",
            kind="variable",
            category_id=salary.id,
            currency="EUR",
            rate_minor=10_000,
            unit_label="day",
            pay_day=10,
            pay_lag_months=1,
            expected_mode="manual",
            average_months=3,
            active_from=date(2026, 1, 1),
        )
        attachments = IncomeSourceTaxRuleRepository(session, target_ctx)
        attachments.create(
            income_source_id=source.id,
            tax_rule_id=tax.id,
            sort_order=0,
            generate_payment=True,
            due_day=20,
            due_month_offset=0,
        )
        attachments.create(
            income_source_id=source.id,
            tax_rule_id=local.id,
            sort_order=1,
            generate_payment=True,
            due_day=21,
            due_month_offset=0,
        )
    content = b"income_source,work_month,units\nClients,2026-03,10\n"
    batch_id = _upload(db, data_dir, content, ctx=target_ctx, mode="merge")
    _plan(db, data_dir, batch_id, ctx=target_ctx)
    _apply(db, data_dir, batch_id, ctx=target_ctx)
    with db.factory.begin() as session:
        parent = ScheduledOccurrenceRepository(session, target_ctx).for_income_source(source.id)[0]
        children = ScheduledOccurrenceRepository(session, target_ctx).children(parent.id)
        assert len(children) == 2
        children[0].status = "skipped"
        session.flush()
    preview = preview_rollback_import(db.factory, target_ctx, batch_id)
    assert preview.counts["work_log_occurrences"] == 0
    assert preview.counts["work_log_occurrences_kept"] == 3
    rollback_import(db.factory, target_ctx, batch_id)
    with db.factory() as session:
        assert WorkLogRepository(session, target_ctx).for_source(source.id) == []
        parent = ScheduledOccurrenceRepository(session, target_ctx).for_income_source(source.id)[0]
        assert (parent.expected_minor, parent.amount_state) == (128_000, "confirmed")
        children = ScheduledOccurrenceRepository(session, target_ctx).children(parent.id)
        assert len(children) == 2
        assert sorted(child.status for child in children) == ["pending", "skipped"]
