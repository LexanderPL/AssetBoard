# REST API v1

The JSON API lets automations read one workspace, add transactions and act on scheduled
occurrences. In the account menu of that workspace, open **API tokens** and create a token.
Copy it when shown and store it with the client application's secrets. Send it as
`Authorization: Bearer <token>` on each API request. Browser sessions do not authenticate
API calls.

A read token can list and read resources. A write token also permits writes while its
account is an editor or owner in the token's workspace. Each token belongs to one membership.
Leaving or being removed invalidates it. Deactivation prevents its use. Revoking a token
ends its use immediately for subsequent requests. Tokens stay in instance backups and are
excluded from workspace archives. Public demo sessions cannot issue them.

Each token can make 120 requests per minute. On HTTP 429, wait for the number of seconds in
`Retry-After`. The token list displays the last successful authentication. The standard
workspace MFA policy applies. For a workspace requiring MFA, issue the token from a session
verified with a second factor or authenticated through the configured identity provider or
proxy.

## Read the workspace

Set `ASSETBOARD_URL` to the deployed base URL and `ASSETBOARD_API_TOKEN` from your secret store.

```bash
curl --fail-with-body -H "Authorization: Bearer $ASSETBOARD_API_TOKEN" \
  "$ASSETBOARD_URL/api/v1/categories"
curl --fail-with-body -H "Authorization: Bearer $ASSETBOARD_API_TOKEN" \
  "$ASSETBOARD_URL/api/v1/transactions?page=1"
```

| Method | Path under `/api/v1` | Operation |
| --- | --- | --- |
| GET | `/transactions` | List a page of transactions, newest first |
| GET | `/transactions/{id}` | Get a single transaction |
| POST | `/transactions` | Add an actual transaction |
| GET | `/categories` | List categories |
| GET | `/months/{YYYY-MM}/summary` | Read budget and actuals for the month |
| GET | `/occurrences?days=30` | List pending scheduled occurrences, including overdue ones |
| POST | `/occurrences/{id}/confirm` | Confirm an occurrence using `date` and `amount_minor` |
| POST | `/occurrences/{id}/skip` | Skip an occurrence |
| GET | `/net-worth/summary` | Read the current net-worth summary |
| GET | `/portfolio/summary` | Read the current valuation of the whole portfolio |
| GET | `/loans/summary` | Read totals for active loans |
| GET | `/fire/results` | Read projections or validation blocks for the current plan |

The OpenAPI JSON document is served at `/api/docs`. An operator can turn off access to the
document with `ASSETBOARD_API_DOCS_ENABLED=false`.

## Add a transaction with safe retries

Use a positive integer amount in the workspace currency's minor unit. For example, 1234
with `EUR` means €12.34. Use the ID of an active category of the matching direction. Use a
date on or before the workspace's current day. The usual closed-month rule applies.

```bash
curl --fail-with-body -X POST \
  -H "Authorization: Bearer $ASSETBOARD_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: lunch-2026-12-20' \
  --data '{
    "date": "2026-12-20",
    "direction": "expense",
    "amount_minor": 1234,
    "currency": "EUR",
    "category_id": "00000000-0000-4000-8000-000000000001",
    "description": "Lunch"
  }' \
  "$ASSETBOARD_URL/api/v1/transactions"
```

The response is HTTP 201 with the transaction `id`. Use the same token, key and payload
after a lost response. Repeating that request returns the same ID. Using the same key for
a different payload returns HTTP 409. Keys must be 1 to 128 printable non-space ASCII
characters and are retained with their token. Use a distinct key for each intended entry.
