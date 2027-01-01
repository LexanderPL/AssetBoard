"""ORM model declarations imported for Alembic metadata registration."""

from assetboard.db.models.api import ApiToken, ApiTransactionKey
from assetboard.db.models.backups import BackupRun
from assetboard.db.models.dashboard import DashboardPreference
from assetboard.db.models.fire import FireEvent, FireLoanSetting, FireScenario
from assetboard.db.models.identity import (
    AuditEvent,
    AuthThrottle,
    EmailToken,
    ExternalIdentity,
    InstanceSettings,
    Invitation,
    LoginTicket,
    Membership,
    SetupState,
    User,
    UserSession,
    Workspace,
)
from assetboard.db.models.import_batch import ImportBatch, ImportCategoryMapping
from assetboard.db.models.income import IncomeSource, IncomeSourceTaxRule, WorkDay, WorkLog
from assetboard.db.models.investments import (
    AssetClass,
    Instrument,
    InstrumentAllocation,
    InvestmentTransaction,
)
from assetboard.db.models.ledger import BudgetLine, Category, MonthState, Transaction
from assetboard.db.models.loans import (
    InstallmentPlan,
    Loan,
    LoanBalanceCheckpoint,
    LoanCostComponent,
    LoanOverpayment,
    LoanPayment,
    LoanRateChange,
    LoanScenario,
    LoanTransfer,
    ReferenceRate,
    ReferenceRateValue,
)
from assetboard.db.models.networth import (
    ItemValuation,
    NetWorthCategory,
    NetWorthItem,
    NetWorthSnapshot,
)
from assetboard.db.models.notifications import EmailDelivery, NotificationPreference, ReminderSlot
from assetboard.db.models.price_alerts import LatestAlertQuote, PriceAlert
from assetboard.db.models.prices import (
    FxRate,
    PricePoint,
    PriceSourceConfig,
    ProviderError,
)
from assetboard.db.models.scheduled import ScheduledItem, ScheduledOccurrence
from assetboard.db.models.tax import TaxRule, TaxRuleVersion
from assetboard.db.models.totp import TotpFactor, TotpRecoveryCode

__all__ = [
    "ApiToken",
    "ApiTransactionKey",
    "BackupRun",
    "DashboardPreference",
    "FireEvent",
    "FireLoanSetting",
    "FireScenario",
    "NotificationPreference",
    "EmailDelivery",
    "ReminderSlot",
    "FxRate",
    "PricePoint",
    "LatestAlertQuote",
    "PriceAlert",
    "PriceSourceConfig",
    "ProviderError",
    "ScheduledItem",
    "ScheduledOccurrence",
    "IncomeSource",
    "IncomeSourceTaxRule",
    "ImportBatch",
    "ImportCategoryMapping",
    "AssetClass",
    "Instrument",
    "InstrumentAllocation",
    "InvestmentTransaction",
    "ItemValuation",
    "InstallmentPlan",
    "Loan",
    "LoanBalanceCheckpoint",
    "LoanCostComponent",
    "LoanOverpayment",
    "LoanPayment",
    "LoanRateChange",
    "LoanScenario",
    "LoanTransfer",
    "ReferenceRate",
    "ReferenceRateValue",
    "NetWorthCategory",
    "NetWorthItem",
    "NetWorthSnapshot",
    "WorkDay",
    "WorkLog",
    "TaxRule",
    "TaxRuleVersion",
    "AuditEvent",
    "AuthThrottle",
    "BudgetLine",
    "Category",
    "EmailToken",
    "ExternalIdentity",
    "InstanceSettings",
    "Invitation",
    "LoginTicket",
    "Membership",
    "MonthState",
    "SetupState",
    "Transaction",
    "TotpFactor",
    "TotpRecoveryCode",
    "User",
    "UserSession",
    "Workspace",
]
