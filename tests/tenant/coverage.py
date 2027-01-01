"""Which test covers each public repository method (acceptance #11).

Every public method of every registered repository, and of ``UserMembershipReader``, must be
named here with the test that proves it cannot cross workspaces. A new public method without an
entry fails ``test_every_public_repository_method_is_covered``; an entry naming a method or test
that no longer exists fails too.
"""

from __future__ import annotations

ISOLATION_TEST = "test_user_b_cannot_read_update_or_delete_user_a_rows"

# Methods every ScopedRepository has, covered for every model by the parametrized check.
BASE_METHOD_COVERAGE: dict[str, str] = {
    "get": ISOLATION_TEST,
    "get_or_raise": ISOLATION_TEST,
    "list": ISOLATION_TEST,
    "any_exists": "test_any_exists_stays_in_its_workspace",
    "update": ISOLATION_TEST,
    "delete": ISOLATION_TEST,
    "add": "test_add_refuses_rows_of_another_workspace_or_type",
}

# Public methods a subclass adds: (repository class name, method) -> covering test.
EXTRA_METHOD_COVERAGE: dict[tuple[str, str], str] = {
    **{
        ("ApiTokenRepository", method): "test_api_credentials_are_scoped"
        for method in ("create", "for_membership", "authenticate", "lock")
    },
    ("ApiTransactionKeyRepository", "find"): "test_api_credentials_are_scoped",
    ("ApiTransactionKeyRepository", "remember"): "test_api_credentials_are_scoped",
    **{
        ("ScheduledItemRepository", method): "test_scheduled_queries_stay_in_their_workspace"
        for method in (
            "create",
            "ordered",
            "any_exists",
            "category_counts",
            "tax_items",
            "for_loan",
        )
    },
    **{
        ("ScheduledOccurrenceRepository", method): "test_scheduled_queries_stay_in_their_workspace"
        for method in (
            "create",
            "for_item",
            "for_items",
            "for_income_work_month",
            "for_income_source",
            "children",
            "for_tax_attachment",
            "get_for_update",
            "linked_to_transaction_for_update",
            "upcoming",
            "category_counts",
        )
    },
    **{
        ("ScheduledOccurrenceRepository", method): "test_income_queries_stay_in_their_workspace"
        for method in ("pending_for_month", "overdue_count")
    },
    **{
        ("IncomeSourceRepository", method): "test_income_queries_stay_in_their_workspace"
        for method in ("create", "ordered", "any_exists", "category_counts")
    },
    **{
        ("WorkDayRepository", method): "test_income_queries_stay_in_their_workspace"
        for method in ("create", "for_month")
    },
    **{
        ("WorkLogRepository", method): "test_income_queries_stay_in_their_workspace"
        for method in ("create", "for_source", "work_months_for_sources")
    },
    **{
        ("IncomeSourceTaxRuleRepository", method): "test_income_queries_stay_in_their_workspace"
        for method in (
            "create",
            "for_source",
            "for_source_and_rule",
            "payment_category_counts",
            "for_rule",
        )
    },
    **{
        ("TaxRuleRepository", method): "test_tax_rule_queries_stay_in_their_workspace"
        for method in (
            "create",
            "ordered",
            "effective_for_all",
            "payment_category_counts",
            "has_posted_income",
        )
    },
    **{
        ("TaxRuleVersionRepository", method): "test_tax_rule_queries_stay_in_their_workspace"
        for method in (
            "create",
            "for_rule",
            "all_for_rules",
            "effective",
            "any_fixed_amount",
            "update_future",
            "delete_for_restore",
        )
    },
    **{
        (
            "NotificationPreferenceRepository",
            method,
        ): "test_notification_queries_stay_in_their_workspace"
        for method in ("create", "for_user", "verified_users")
    },
    **{
        ("EmailDeliveryRepository", method): "test_notification_queries_stay_in_their_workspace"
        for method in (
            "create",
            "for_event",
            "for_alerts",
            "recent",
            "next_due",
            "stale_claims",
            "for_result",
            "cancel_pending",
            "cancel_for_alert",
            "retry",
            "prune",
        )
    },
    **{
        ("ReminderSlotRepository", method): "test_notification_queries_stay_in_their_workspace"
        for method in ("create", "for_user", "prune")
    },
    ("LatestAlertQuoteRepository", "create"): "test_price_alert_queries_stay_in_their_workspace",
    ("PriceAlertRepository", "create"): "test_price_alert_queries_stay_in_their_workspace",
    ("PriceAlertRepository", "matching"): "test_price_alert_queries_stay_in_their_workspace",
    ("DashboardPreferenceRepository", "for_user"): (
        "test_dashboard_preference_queries_stay_in_their_workspace"
    ),
    ("DashboardPreferenceRepository", "upsert"): (
        "test_dashboard_preference_queries_stay_in_their_workspace"
    ),
    ("DashboardPreferenceRepository", "delete_for_user"): (
        "test_dashboard_preference_queries_stay_in_their_workspace"
    ),
    ("MembershipRepository", "members"): "test_membership_queries_stay_in_their_workspace",
    ("MembershipRepository", "for_user"): "test_membership_queries_stay_in_their_workspace",
    ("MembershipRepository", "is_active"): "test_membership_queries_stay_in_their_workspace",
    (
        "MembershipRepository",
        "count_active_owners",
    ): "test_membership_queries_stay_in_their_workspace",
    ("MembershipRepository", "count_owners"): "test_membership_queries_stay_in_their_workspace",
    ("AuditEventRepository", "record"): "test_audit_record_writes_into_its_own_workspace",
    ("AuditEventRepository", "page"): "test_audit_pages_stay_in_their_scope",
    ("MembershipRepository", "add_member"): "test_membership_queries_stay_in_their_workspace",
    **{
        ("CategoryRepository", method): "test_category_queries_stay_in_their_workspace"
        for method in (
            "create",
            "ordered",
            "active_by_name_key",
            "count",
            "by_lineage_ids",
            "next_sort_order",
        )
    },
    **{
        ("AssetClassRepository", method): "test_investment_queries_stay_in_their_workspace"
        for method in (
            "create",
            "ordered",
            "active_by_name_key",
            "active_count",
            "next_sort_order",
            "for_import_batch",
        )
    },
    **{
        ("InstrumentRepository", method): "test_investment_queries_stay_in_their_workspace"
        for method in (
            "create",
            "ordered",
            "active_by_name_key",
            "get_for_update",
            "provider_instruments",
            "for_import_batch",
        )
    },
    **{
        ("RiskTargetPolicyRepository", method): "test_risk_policy_queries"
        for method in ("create", "for_workspace", "for_import_batch")
    },
    **{
        ("InstrumentAllocationRepository", method): (
            "test_investment_queries_stay_in_their_workspace"
        )
        for method in ("create", "for_instrument", "for_import_batch")
    },
    **{
        ("InvestmentTransactionRepository", method): (
            "test_investment_queries_stay_in_their_workspace"
        )
        for method in (
            "create",
            "for_instrument",
            "live",
            "live_for_instruments",
            "any_for_instrument",
            "instrument_ids",
            "get_for_update",
            "filtered",
            "count_filtered",
            "live_dated",
            "for_import_batch",
            "for_income_transaction",
            "income_links",
        )
    },
    **{
        ("BondTermsRepository", method): "test_bond_terms_queries_stay_in_their_workspace"
        for method in (
            "create",
            "for_instrument",
            "for_instruments",
            "instrument_ids",
            "for_import_batch",
            "delete_for_import_batch",
        )
    },
    **{
        ("PricePointRepository", method): "test_price_queries_stay_in_their_workspace"
        for method in (
            "create",
            "manual_on",
            "for_instruments_on_or_before",
            "for_instruments_in_window",
            "latest_for_instruments_on_or_before",
            "provider_on",
            "latest_provider_for_instrument",
            "any_provider_for_instrument",
            "for_import_batch",
        )
    },
    **{
        ("FxRateRepository", method): "test_price_queries_stay_in_their_workspace"
        for method in (
            "create",
            "for_base_on_or_before",
            "for_base_in_window",
            "latest_for_base_on_or_before",
            "rate_on",
            "for_base_source_on_or_before",
            "for_import_batch",
        )
    },
    **{
        ("PriceSourceConfigRepository", method): (
            "test_price_source_queries_stay_in_their_workspace"
        )
        for method in ("create", "for_provider", "enabled", "for_import_batch")
    },
    **{
        ("ProviderErrorRepository", method): ("test_price_source_queries_stay_in_their_workspace")
        for method in (
            "create",
            "latest_for_provider",
            "latest_for_instrument",
            "prune",
        )
    },
    **{
        ("NetWorthCategoryRepository", method): "test_networth_queries_stay_in_their_workspace"
        for method in (
            "create",
            "ordered",
            "active_by_name_key",
            "count",
            "next_sort_order",
            "for_import_batch",
        )
    },
    **{
        ("NetWorthItemRepository", method): "test_networth_queries_stay_in_their_workspace"
        for method in (
            "create",
            "ordered",
            "by_ids",
            "counts_by_category",
            "active_linked",
            "linked_any",
            "for_import_batch",
            "by_lineage_ids",
        )
    },
    **{
        ("ItemValuationRepository", method): "test_networth_queries_stay_in_their_workspace"
        for method in (
            "create",
            "get_for_item",
            "for_item",
            "for_items",
            "for_items_in_window",
            "earliest_as_of",
            "for_import_batch",
            "delete_for_import_batch",
        )
    },
    **{
        ("NetWorthSnapshotRepository", method): "test_networth_queries_stay_in_their_workspace"
        for method in ("create", "for_date", "for_range", "for_import_batch")
    },
    **{
        ("MonthStateRepository", method): "test_month_state_queries_stay_in_their_workspace"
        for method in (
            "for_month",
            "create",
            "create_restored",
            "delete_for_months",
            "delete_open",
            "count_open",
        )
    },
    **{
        ("MonthStateRepository", "closed_months"): (
            "test_month_state_queries_stay_in_their_workspace"
        ),
    },
    **{
        ("TransactionRepository", method): "test_transaction_queries_stay_in_their_workspace"
        for method in (
            "create",
            "get_for_update",
            "for_month",
            "counts_by_category",
            "active_months_by_category",
            "any_exists",
            "any_active_exists",
            "count_soft_deleted",
            "delete_soft_deleted",
            "description_keys",
            "description_details",
            "recent_expenses",
            "by_ids",
            "iter_ledger_columns",
            "currencies_in_window",
            "years_with_transactions",
        )
    },
    **{
        ("TransactionRepository", method): "test_transaction_search_stays_in_its_workspace"
        for method in ("search", "count_matching", "iter_matching", "matching_for_update")
    },
    **{
        ("BudgetLineRepository", method): "test_budget_line_queries_stay_in_their_workspace"
        for method in (
            "create",
            "for_month",
            "for_range",
            "line",
            "usage_by_category",
            "any_exists",
        )
    },
    **dict.fromkeys(
        (
            ("CategoryRepository", "for_import_batch"),
            ("BudgetLineRepository", "for_import_batch"),
            ("TransactionRepository", "create_imported"),
            ("TransactionRepository", "create_restored"),
            ("TransactionRepository", "delete_for_import_batch"),
            ("TransactionRepository", "for_import_batch"),
            ("TransactionRepository", "by_import_keys"),
            ("TransactionRepository", "by_lineage_ids"),
        ),
        "test_imported_ledger_rows_and_dedupe_lookups_stay_in_their_workspace",
    ),
    **{
        ("InvitationRepository", method): "test_invitation_transitions_stay_in_their_workspace"
        for method in (
            "create",
            "list_pending",
            "count_pending",
            "revoke",
            "mark_used",
            "record_failed_email",
        )
    },
    **{
        ("ImportBatchRepository", method): "test_import_batch_queries_stay_in_their_workspace"
        for method in ("create", "recent", "get_for_update", "expired_before", "awaiting_apply")
    },
    **{
        ("ImportCategoryMappingRepository", method): (
            "test_import_category_mapping_queries_stay_in_their_workspace"
        )
        for method in ("create", "for_kind", "get_for_source", "upsert", "delete_for_categories")
    },
    **{
        ("LoanRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("create", "ordered", "by_ids")
    },
    **{
        ("LoanRateChangeRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("create", "for_loan", "get_for_loan", "latest_on_or_before", "exists_on")
    },
    **{
        ("LoanTransferRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("create", "for_loan", "for_loans", "get_for_loan")
    },
    **{
        ("ReferenceRateRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("create", "ordered", "by_name_key", "used_by_loan")
    },
    **{
        ("ReferenceRateValueRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in (
            "create",
            "for_rate",
            "get_for_rate",
            "latest_on_or_before",
            "exists_on",
        )
    },
    **{
        ("LoanCostComponentRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("create", "for_loan", "get_for_loan")
    },
    **{
        ("LoanOverpaymentRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("create", "for_loan", "get_for_loan")
    },
    **{
        ("LoanBalanceCheckpointRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in (
            "create",
            "for_loan",
            "latest_on_or_before",
            "get_for_loan",
            "exists_on",
        )
    },
    **{
        ("LoanScenarioRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("create", "for_loan", "get_for_loan", "by_name_key")
    },
    **{
        ("InstallmentPlanRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("create", "for_loan", "get_for_loan", "ordered")
    },
    **{
        ("LoanPaymentRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in (
            "create",
            "for_loan",
            "get_for_loan",
            "for_loan_on_date",
            "reconciled_for_loans",
            "has_planned_overpayment",
        )
    },
    **{
        ("FireScenarioRepository", method): "test_fire_queries_stay_in_their_workspace"
        for method in ("create", "live", "legacy", "legacy_count")
    },
    **{
        ("FireEventRepository", method): "test_fire_queries_stay_in_their_workspace"
        for method in (
            "create",
            "for_plan",
            "for_plans",
            "count_for_plan",
            "counts_by_scenario",
            "saving_override_years",
        )
    },
    **{
        ("FireLoanSettingRepository", method): "test_fire_queries_stay_in_their_workspace"
        for method in ("create", "for_plan")
    },
    **{
        ("LoanRateChangeRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("for_loans",)
    },
    **{
        ("ReferenceRateRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("by_ids",)
    },
    **{
        ("ReferenceRateValueRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("for_rates",)
    },
    **{
        ("LoanCostComponentRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("for_loans",)
    },
    **{
        ("LoanOverpaymentRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("for_loans",)
    },
    **{
        ("LoanBalanceCheckpointRepository", method): "test_loan_queries_stay_in_their_workspace"
        for method in ("for_loans",)
    },
    ("TransactionRepository", "regular_window_totals"): (
        "test_transaction_queries_stay_in_their_workspace"
    ),
    ("TransactionRepository", "regular_window_loan_totals"): (
        "test_transaction_queries_stay_in_their_workspace"
    ),
}

READER_METHOD_COVERAGE: dict[str, str] = {
    "memberships": "test_user_membership_reader_returns_only_its_users_rows",
    "membership_in": "test_user_membership_reader_returns_only_its_users_rows",
    "sole_active_owner_workspaces": "test_user_membership_reader_returns_only_its_users_rows",
    "authorization_in": "test_user_membership_reader_returns_only_its_users_rows",
}

# CurrentWorkspaceRepository is not a ScopedRepository (Workspace is the tenant row itself).
CURRENT_WORKSPACE_METHOD_COVERAGE: dict[str, str] = {
    "get": "test_current_workspace_repository_touches_only_its_workspace",
    "update": "test_current_workspace_repository_touches_only_its_workspace",
    "lock": "test_current_workspace_repository_touches_only_its_workspace",
    "delete_with_all_data": "test_deleting_a_workspace_removes_every_owned_row_and_nothing_else",
}

# InstanceAuditReader reads only instance-level events (workspace_id IS NULL), never a
# workspace's (F1.5 part C).
INSTANCE_AUDIT_READER_METHOD_COVERAGE: dict[str, str] = {
    "page": "test_audit_pages_stay_in_their_scope",
}

# InvitationTokenReader is scoped by token hash (the invitee has no Context yet).
TOKEN_READER_METHOD_COVERAGE: dict[str, str] = {
    "locate": "test_invitation_token_reader_finds_only_the_matching_hash",
}
