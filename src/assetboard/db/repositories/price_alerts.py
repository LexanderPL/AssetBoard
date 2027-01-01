"""Scoped access to alert rules and eligible latest quotes."""

from __future__ import annotations

from uuid import UUID

from assetboard.db.models.price_alerts import LatestAlertQuote, PriceAlert
from assetboard.db.repositories.base import ScopedRepository


class LatestAlertQuoteRepository(ScopedRepository[LatestAlertQuote]):
    model = LatestAlertQuote

    def create(self, **values: object) -> LatestAlertQuote:
        return self.add(LatestAlertQuote(**values))


class PriceAlertRepository(ScopedRepository[PriceAlert]):
    model = PriceAlert

    def create(self, **values: object) -> PriceAlert:
        return self.add(PriceAlert(**values))

    def matching(
        self,
        *,
        user_id: UUID | None = None,
        instrument_id: UUID | None = None,
        alert_id: UUID | None = None,
        enabled_only: bool = False,
        lock: bool = False,
    ) -> list[PriceAlert]:
        statement = self._scoped_select().order_by(PriceAlert.id)
        if user_id is not None:
            statement = statement.where(PriceAlert.user_id == user_id)
        if instrument_id is not None:
            statement = statement.where(PriceAlert.instrument_id == instrument_id)
        if alert_id is not None:
            statement = statement.where(PriceAlert.id == alert_id)
        if enabled_only:
            statement = statement.where(PriceAlert.status == "enabled")
        if lock:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        return list(self._session.scalars(statement))
