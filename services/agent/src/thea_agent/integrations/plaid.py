"""Plaid: balances and spending, straight from the bank when asked. Read-only.

Only the `transactions` product is requested, which can't move money. Nothing it returns is stored: the
audit log keeps the call but not the answer. Zach signs in on Plaid's own page (Hosted Link); the bank tokens
live in the vault like every other sign-in, all banks in one credential.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Protocol
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx

from thea_agent.integrations.credentials import CredentialVault, VaultLocked
from thea_agent.integrations.oauth import Revocation, SignInError
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.oauth_state_store import STATE_TTL_S, OAuthStateStore

logger = logging.getLogger(__name__)

PLAID = "plaid"  # the thea.integrations row, and the sign-in's provider name
PRODUCTION = "https://production.plaid.com"
TIMEOUT_S = 15.0
PAGE = 500
MAX_PAGES = 4
MAX_DAYS = 90
SHOWN = 40
# Moving money between his own accounts is neither spending nor income.
TRANSFERS = {"TRANSFER_IN", "TRANSFER_OUT"}
PROBLEMS = {
    "ITEM_LOGIN_REQUIRED": "it wants Zach to sign in again: disconnect and reconnect it in Settings",
    "PRODUCT_NOT_READY": "it's still getting the transactions ready; try again in a few minutes",
}


class Bank(Protocol):
    async def summary(self, first: date, last: date) -> str: ...


def _money(amount: Decimal, currency: str) -> str:
    return f"{amount:,.2f} {currency}"


def _currency(raw: dict[str, Any]) -> str:
    return str(raw.get("iso_currency_code") or raw.get("unofficial_currency_code") or "")


def _account(account: dict[str, Any]) -> str:
    balances = account.get("balances") or {}
    current, available = balances.get("current"), balances.get("available")
    parts = []
    if account.get("type") in ("credit", "loan"):
        if current is not None:
            parts.append(f"{_money(Decimal(str(current)), _currency(balances))} owed")
    else:
        for value, word in ((available, "available"), (current, "current")):
            if value is not None:
                parts.append(f"{_money(Decimal(str(value)), _currency(balances))} {word}")
    return f"- {account.get('name')} ({account.get('type')}): {', '.join(parts) or 'balance unknown'}"


def _spending(transactions: list[dict[str, Any]]) -> list[str]:
    totals: dict[str, dict[bool, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    lines = []
    for t in transactions:
        amount, currency = Decimal(str(t["amount"])), _currency(t)  # positive is money going out
        transfer = (t.get("personal_finance_category") or {}).get("primary") in TRANSFERS
        if not transfer:
            totals[currency][amount > 0] += abs(amount)
        notes = "".join([" (transfer)" if transfer else "", " (pending)" if t.get("pending") else ""])
        sign = "" if amount > 0 else "+"
        lines.append(
            f"- {t['date']} {t.get('merchant_name') or t.get('name')}: {sign}{_money(abs(amount), currency)}{notes}"
        )
    sums = [
        f"Spent {_money(by[True], currency)}. Received {_money(by[False], currency)}. Transfers aren't counted."
        for currency, by in totals.items()
    ]
    more = [f"{len(lines) - SHOWN} more not shown."] if len(lines) > SHOWN else []
    return [*(sums or ["No spending or income."]), *lines[:SHOWN], *more]


class PlaidAccounts:
    def __init__(
        self,
        client_id: str | None,
        secret: str | None,
        web_base_url: str,
        vault: CredentialVault,
        states: OAuthStateStore,
        http: httpx.AsyncClient,
        *,
        base_url: str = PRODUCTION,
    ) -> None:
        self._id = client_id
        self._secret = secret
        self._return_to = f"{web_base_url.rstrip('/')}/settings/{PLAID}"
        self._vault = vault
        self._states = states
        self._http = http
        self._base = base_url.rstrip("/")
        self._lock = asyncio.Lock()  # adding a bank rewrites the whole credential

    @property
    def configured(self) -> bool:
        return bool(self._id and self._secret and self._vault.unlocked)

    async def _post(self, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        headers = {"PLAID-CLIENT-ID": self._id or "", "PLAID-SECRET": self._secret or ""}
        try:
            response = await self._http.post(f"{self._base}{path}", json=body, headers=headers, timeout=TIMEOUT_S)
            data = response.json()
        except (httpx.HTTPError, ValueError) as err:
            raise SignInError("Plaid didn't answer.") from err
        return response.status_code, data if isinstance(data, dict) else {}

    def _require_configured(self) -> None:
        if not self.configured:
            raise SignInError(
                "Set PLAID_CLIENT_ID, PLAID_SECRET and CREDENTIAL_ENCRYPTION_KEY in .env, then restart the agent."
            )

    async def start(self) -> str:
        """The address of Plaid's own sign-in page."""
        self._require_configured()
        state = secrets.token_urlsafe(32)
        status, data = await self._post(
            "/link/token/create",
            {
                "client_name": "THEA",
                "user": {"client_user_id": "owner"},  # one user; nothing personal goes to Plaid
                "products": ["transactions"],
                "transactions": {"days_requested": MAX_DAYS},
                "country_codes": ["US"],
                "language": "en",
                "hosted_link": {
                    "completion_redirect_uri": f"{self._return_to}?{urlencode({'state': state})}",
                    "url_lifetime_seconds": STATE_TTL_S,
                },
            },
        )
        if status != 200 or not data.get("hosted_link_url"):
            raise SignInError("Plaid wouldn't start a sign-in. Check the keys, and that Transactions is enabled there.")
        await self._states.put(PLAID, state, str(data["link_token"]))
        return str(data["hosted_link_url"])

    async def finish(self, state: str) -> None:
        self._require_configured()
        link_token = await self._states.take(PLAID, state)
        if link_token is None:
            raise SignInError("That sign-in has expired or was already used. Start again from Settings.")
        status, data = await self._post("/link/token/get", {"link_token": link_token})
        # Plaid sends the browser back even when he gave up, so only a result means a connected bank.
        added = [
            result
            for session in (data.get("link_sessions") or [] if status == 200 else [])
            for result in (session.get("results") or {}).get("item_add_results") or []
        ]
        if not added:
            raise SignInError("No bank was connected. Start again from Settings.")
        async with self._lock:
            banks = await self._banks()
            for result in added:
                status, item = await self._post("/item/public_token/exchange", {"public_token": result["public_token"]})
                if status != 200 or not item.get("access_token"):
                    raise SignInError("Plaid didn't complete the sign-in. Start again from Settings.")
                name = str((result.get("institution") or {}).get("name") or "Bank")
                banks.append({"name": name, "access_token": item["access_token"]})
                await self._vault.save(PLAID, {"banks": banks}, scopes="transactions")

    async def _banks(self) -> list[dict[str, str]]:
        try:
            credential = await self._vault.load(PLAID)
        except VaultLocked as err:
            raise SignInError("The saved bank sign-in can't be read; reconnect it in Settings.") from err
        return list(credential.bundle["banks"]) if credential else []

    async def disconnect(self) -> Revocation:
        async with self._lock:
            result: Revocation = "revoked"
            try:
                banks = await self._banks()
            except SignInError:  # unreadable, so it can't be revoked, but it can still be deleted
                banks, result = [], "unconfirmed"
            for bank in banks:
                try:
                    status, _ = await self._post("/item/remove", {"access_token": bank["access_token"]})
                except SignInError:
                    status = 0
                if status != 200:
                    result = "unconfirmed"
            await self._vault.forget(PLAID)
        if result == "unconfirmed":
            logger.warning("disconnected plaid, but Plaid didn't confirm removing every bank")
        return result

    async def _read(self, bank: dict[str, str], first: date, last: date) -> str:
        accounts: list[dict[str, Any]] = []
        transactions: list[dict[str, Any]] = []
        total = 0
        for _ in range(MAX_PAGES):
            status, data = await self._post(
                "/transactions/get",
                {
                    "access_token": bank["access_token"],
                    "start_date": first.isoformat(),
                    "end_date": last.isoformat(),
                    "options": {"count": PAGE, "offset": len(transactions)},
                },
            )
            if status != 200:
                why = PROBLEMS.get(str(data.get("error_code")), "Plaid couldn't read it")
                return f"{bank['name']}: {why}."
            accounts, total = data.get("accounts") or [], int(data.get("total_transactions") or 0)
            page = data.get("transactions") or []
            transactions += page
            if not page or len(transactions) >= total:
                break
        cut = (
            ["Too many transactions to read them all, so the totals are too low."] if len(transactions) < total else []
        )
        return "\n".join([bank["name"], *map(_account, accounts), *cut, *_spending(transactions)])

    async def summary(self, first: date, last: date) -> str:
        banks = await self._banks()
        if not banks:
            raise SignInError("The bank isn't connected. Zach can connect it in Settings.")
        parts = await asyncio.gather(*(self._read(b, first, last) for b in banks))
        heading = f"{first} to {last}. Balances are as of each bank's last update."
        return "\n\n".join([heading, *parts])


def finance_tool(bank: Bank) -> ToolSpec:
    async def report(args: dict[str, Any], ctx: ToolContext) -> str:
        today = ctx.now.astimezone(ZoneInfo(ctx.timezone or "UTC")).date()
        return await bank.summary(today - timedelta(days=int(args.get("days") or 30)), today)

    return ToolSpec(
        name="get_financial_summary",
        outside=False,
        group="get_financial_summary",
        description="Zach's bank balances and recent spending, live. Only when he asks about money. Read-only.",
        input_schema={
            "type": "object",
            "properties": {"days": {"type": "integer", "minimum": 1, "maximum": MAX_DAYS, "description": "Default 30"}},
        },
        handler=report,
        activity="Checking your accounts",
        keep_output=False,
        needs_connection=True,
    )


class NoBank:
    async def summary(self, first: date, last: date) -> str:
        raise ToolFailure("No bank account is connected.")
