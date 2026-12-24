from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from assetboard.clock import FixedClock
from assetboard.db.models.api import ApiToken
from assetboard.db.models.identity import Membership
from assetboard.db.models.ledger import Category, MonthState, Transaction
from assetboard.services import api_tokens
from tests.conftest import OwnerApp
from tests.tenant.factories import make_fire_scenario, make_scheduled_occurrence


def _issue(owner: OwnerApp, scope: str = "write", *, days: str = "") -> dict[str, str]:
    response = owner.post(
        "/workspace/api-tokens", {"name": "Test integration", "scope": scope, "days": days}
    )
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    match = re.search(r'value="([a-f0-9-]{36}\.[a-zA-Z0-9_-]{43})"', response.text)
    assert match is not None
    return {"Authorization": f"Bearer {match[1]}"}


def _transaction(owner: OwnerApp) -> dict[str, str | int]:
    with owner.db() as session:
        category = session.scalars(
            select(Category).where(
                Category.workspace_id == owner.home_id, Category.kind == "expense"
            )
        ).first()
        assert category is not None
        return {
            "date": owner.app.state.clock.today("UTC").isoformat(),
            "direction": "expense",
            "amount_minor": 123,
            "currency": "EUR",
            "category_id": str(category.id),
            "description": "Synthetic",
        }


def test_token_is_shown_once_and_revocable(owner: OwnerApp) -> None:
    headers = _issue(owner, "read")
    prefix = "/api/v1/categories"
    assert owner.client.get(prefix).status_code == 401
    assert owner.client.post("/api/v1/transactions", json={}).status_code == 401
    assert owner.client.get(prefix, headers=headers).status_code == 200
    with owner.db() as session:
        token = session.scalars(select(ApiToken)).one()
        assert token.token_hash not in headers["Authorization"]
        assert token.last_used_at is not None
        token_id = token.id
    assert headers["Authorization"].split()[1] not in owner.client.get("/workspace/api-tokens").text
    assert owner.post(f"/workspace/api-tokens/{token_id}/revoke").status_code == 303
    assert owner.client.get(prefix, headers=headers).status_code == 401


def test_role_scope_currency_and_workspace_are_enforced(owner: OwnerApp) -> None:
    read_headers = _issue(owner, "read")
    write_headers = _issue(owner)
    entry = _transaction(owner)
    path = "/api/v1/transactions"
    assert owner.client.post(path, json=entry, headers=read_headers).status_code == 403
    assert (
        owner.client.post(path, json=entry | {"currency": "USD"}, headers=write_headers).status_code
        == 422
    )
    created = owner.client.post(path, json=entry, headers=write_headers)
    assert created.status_code == 201, created.text
    tx = created.json()["id"]

    other = owner.add_workspace("Other")
    owner.join(owner.admin_id, other, "editor")
    assert owner.post("/workspace/switch", {"workspace_id": str(other)}).status_code == 303
    other_headers = _issue(owner)
    assert owner.client.get(f"{path}/{tx}", headers=other_headers).status_code == 404
    assert owner.client.post(path, json=entry, headers=other_headers).status_code == 422
    assert (
        owner.client.get(f"{path}/{tx}", headers=write_headers).json()["amount"]["amount_minor"]
        == 123
    )

    owner.set_admin_role("viewer")
    assert owner.client.post(path, json=entry, headers=write_headers).status_code == 403
    assert owner.client.get(path, headers=write_headers).status_code == 200


def test_removing_membership_permanently_invalidates_its_token(owner: OwnerApp) -> None:
    headers = _issue(owner, "read")
    path = "/api/v1/categories"
    assert owner.client.get(path, headers=headers).status_code == 200
    with owner.db() as session, session.begin():
        membership = session.get(Membership, owner.membership_id(owner.admin_id))
        assert membership is not None
        session.delete(membership)
    assert owner.client.get(path, headers=headers).status_code == 401
    owner.join(owner.admin_id, owner.home_id, "owner")
    assert owner.client.get(path, headers=headers).status_code == 401


def test_concurrent_idempotent_create_returns_one_transaction(owner: OwnerApp) -> None:
    headers = _issue(owner) | {"Idempotency-Key": "monthly-automation-1"}
    entry = _transaction(owner)
    path = "/api/v1/transactions"

    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(
            workers.map(lambda _: owner.client.post(path, json=entry, headers=headers), range(2))
        )
    assert all(response.status_code == 201 for response in responses)
    assert responses[0].json() == responses[1].json()
    with owner.db() as session:
        assert len(list(session.scalars(select(Transaction)))) == 1
    changed = owner.client.post(path, json=entry | {"amount_minor": 124}, headers=headers)
    assert (changed.status_code, changed.json()["detail"]) == (409, "idempotency_conflict")


def test_expiry_and_rate_limit_are_per_token(
    owner: OwnerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api_tokens, "REQUESTS_PER_MINUTE", 1)
    path = "/api/v1/categories"
    expiring = _issue(owner, "read", days="1")
    independent = _issue(owner, "read")
    assert owner.client.get(path, headers=expiring).status_code == 200
    limited = owner.client.get(path, headers=expiring)
    assert (limited.status_code, limited.headers["Retry-After"]) == (429, "60")
    assert owner.client.get(path, headers=independent).status_code == 200
    clock = owner.app.state.clock
    owner.app.state.clock = FixedClock((clock.now() + timedelta(days=1)).isoformat())
    assert owner.client.get(path, headers=expiring).status_code == 401
    assert owner.client.get(path, headers=independent).status_code == 200


def test_read_endpoints_and_openapi(owner: OwnerApp) -> None:
    headers = _issue(owner, "read")
    day = owner.app.state.clock.today("UTC")
    for path in (
        "/transactions",
        "/categories",
        f"/months/{day:%Y-%m}/summary",
        "/occurrences",
        "/net-worth/summary",
        "/portfolio/summary",
        "/loans/summary",
    ):
        response = owner.client.get(f"/api/v1{path}", headers=headers)
        assert response.status_code == 200, (path, response.text)
    assert owner.client.get("/api/v1/fire/results", headers=headers).status_code == 404
    assert (
        owner.client.post(f"/api/v1/occurrences/{uuid4()}/skip", headers=headers).status_code == 403
    )
    schema = owner.client.get("/api/docs").json()
    assert all(path.startswith("/api/v1/") for path in schema["paths"])
    assert schema["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"
    assert all(
        operation["security"] == [{"HTTPBearer": []}]
        for resource in schema["paths"].values()
        for operation in resource.values()
    )
    owner.app.state.settings.api_docs_enabled = False
    assert owner.client.get("/api/docs").status_code == 404


def test_occurrence_list_confirm_and_skip(owner: OwnerApp) -> None:
    headers = _issue(owner)
    today = owner.app.state.clock.today("UTC")
    path = "/api/v1/occurrences"
    with owner.db() as session, session.begin():
        first = make_scheduled_occurrence(session, owner.home_id)
        second = make_scheduled_occurrence(session, owner.home_id)
        for occurrence in (first, second):
            occurrence.nominal_date = today
            occurrence.due_date = today
            session.add(occurrence)
        session.flush()
        first_id, second_id = first.id, second.id

    upcoming = owner.client.get(path, headers=headers)
    assert upcoming.status_code == 200
    assert str(first_id) in upcoming.text and str(second_id) in upcoming.text
    posted = owner.client.post(
        f"{path}/{first_id}/confirm",
        headers=headers,
        json={"date": today.isoformat(), "amount_minor": 1200},
    )
    assert posted.status_code == 200, posted.text
    assert owner.client.post(f"{path}/{second_id}/skip", headers=headers).status_code == 204
    assert owner.client.get(path, headers=headers).json() == []
    tx = owner.client.get(f"/api/v1/transactions/{posted.json()['id']}", headers=headers)
    assert tx.json()["amount"]["amount_minor"] == 1200


def test_closed_month_and_live_fire_results(owner: OwnerApp) -> None:
    headers = _issue(owner)
    entry = _transaction(owner)
    clock = owner.app.state.clock
    today = clock.today("UTC")
    workspace_id = owner.home_id
    with owner.db() as session, session.begin():
        session.add(
            MonthState(workspace_id=workspace_id, month=today.replace(day=1), closed_at=clock.now())
        )
        plan = make_fire_scenario(session, workspace_id)
        plan.is_live = True
        plan.legacy = None
        session.add(plan)
    response = owner.client.post("/api/v1/transactions", headers=headers, json=entry)
    assert (response.status_code, response.json()["detail"]) == (409, "month_closed")
    result = owner.client.get("/api/v1/fire/results", headers=headers)
    assert result.status_code == 200, result.text
    assert set(result.json()) == {"projection", "blocks"}


def test_api_middleware_errors_are_json(owner: OwnerApp) -> None:
    headers = _issue(owner)
    path = "/api/v1/transactions"
    origin = owner.client.post(path, headers=headers | {"Origin": "https://other.example"}, json={})
    assert (origin.status_code, origin.json()["detail"]) == (403, "origin_refused")
    body_limit = owner.app.state.settings.max_request_bytes
    oversized = owner.client.post(
        path, headers=headers | {"Content-Length": str(body_limit + 1)}, content=b"{}"
    )
    assert (oversized.status_code, oversized.json()["detail"]) == (413, "body_too_large")
