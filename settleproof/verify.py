"""Settlement claim verification against Stellar chain state.

A "settlement claim" is what a seller/facilitator asserts after an x402 or
MPP payment: that a transaction moved a specific amount of a specific asset
to a specific recipient. This module checks the claim against what the
ledger actually records — the same trust model as x402-sec on EVM: never
trust the claimant's word, read the chain.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict
from typing import Optional

import requests

HORIZON = "https://horizon-testnet.stellar.org"
PASSPHRASE_TESTNET = "Test SDF Network ; September 2015"


@dataclass
class Claim:
    """What the payee/facilitator asserts about a settlement."""
    tx_hash: str
    payee: str                       # expected recipient G...
    amount: str                      # decimal string, e.g. "0.01"
    asset: str = "native"            # "native" or "USDC:<issuer>"
    payer: Optional[str] = None      # optional: expected sender G...
    memo: Optional[str] = None       # optional: expected memo text


@dataclass
class Verdict:
    """Verification outcome with per-check detail."""
    claim_tx: str
    verdict: str                     # PASS / FAIL / UNRESOLVED
    checks: list = field(default_factory=list)
    onchain: dict = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.verdict == "PASS"

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)


def _check(name: str, ok: bool, detail: str) -> dict:
    return {"check": name, "ok": ok, "detail": detail}


def _resolve_asset(asset_type: str, code: Optional[str], issuer: Optional[str]) -> str:
    if asset_type == "native":
        return "native"
    return f"{code}:{issuer}"


def fetch_tx(tx_hash: str, horizon: str = HORIZON) -> Optional[dict]:
    """Fetch a transaction by hash; None if not found."""
    try:
        r = requests.get(f"{horizon}/transactions/{tx_hash}", timeout=30,
                         headers={"Accept": "application/json"})
        if r.status_code != 200:
            return None
        tx = r.json()
        r2 = requests.get(f"{horizon}/transactions/{tx_hash}/operations?limit=20",
                          timeout=30, headers={"Accept": "application/json"})
        tx["operations"] = r2.json().get("_embedded", {}).get("records", []) if r2.status_code == 200 else []
        return tx
    except requests.RequestException:
        return None


def verify_settlement(claim: Claim, horizon: str = HORIZON) -> Verdict:
    """Verify a settlement claim against Horizon chain state."""
    v = Verdict(claim_tx=claim.tx_hash, verdict="FAIL")

    if not (len(claim.tx_hash) == 64 and _is_hex(claim.tx_hash)):
        v.checks.append(_check("tx_hash_format", False, "not a 64-char hex hash"))
        return v

    tx = fetch_tx(claim.tx_hash, horizon)
    if tx is None:
        v.checks.append(_check("tx_exists", False, "transaction not found on ledger"))
        v.verdict = "UNRESOLVED"
        return v

    v.onchain = {
        "successful": tx.get("successful"),
        "ledger": tx.get("ledger"),
        "source": tx.get("source_account"),
        "memo": tx.get("memo"),
        "created_at": tx.get("created_at"),
    }

    # 1. transaction actually succeeded
    ok = tx.get("successful") is True
    v.checks.append(_check("tx_successful", ok, f"successful={tx.get('successful')}"))
    if not ok:
        return v  # failed tx can never satisfy a settlement claim

    # 2. find a payment operation matching the claim
    matching = None
    for op in tx.get("operations", []):
        if op.get("type") not in ("payment", "path_payment_strict_send",
                                  "path_payment_strict_receive"):
            continue
        onchain_asset = _resolve_asset(op.get("asset_type", ""),
                                       op.get("asset_code"), op.get("asset_issuer"))
        want_asset = claim.asset
        if onchain_asset != want_asset:
            continue
        if op.get("to") != claim.payee:
            continue
        # compare decimal amounts as integers (stroops)
        if _to_stroops(op.get("amount", "0")) >= _to_stroops(claim.amount):
            matching = op
            break

    if matching is None:
        v.checks.append(_check(
            "payment_match", False,
            "no payment op found paying >= claimed amount of claimed asset to claimed payee"))
        return v

    v.checks.append(_check(
        "payment_match", True,
        f"found {matching.get('type')} {matching.get('amount')} "
        f"{_resolve_asset(matching.get('asset_type',''), matching.get('asset_code'), matching.get('asset_issuer'))} "
        f"-> {matching.get('to')}"))

    # 3. optional payer check
    if claim.payer:
        op_from = matching.get("from") or tx.get("source_account")
        ok = op_from == claim.payer
        v.checks.append(_check("payer_match", ok, f"onchain={op_from} claimed={claim.payer}"))

    # 4. optional memo check
    if claim.memo is not None:
        ok = tx.get("memo") == claim.memo
        v.checks.append(_check("memo_match", ok, f"onchain={tx.get('memo')!r} claimed={claim.memo!r}"))

    # 5. replay guard: same tx cannot be double-claimed for MORE than it paid
    if _to_stroops(matching.get("amount", "0")) < _to_stroops(claim.amount):
        v.checks.append(_check("amount_exact", False, "claimed more than settled"))
        return v

    v.verdict = "PASS" if all(c["ok"] for c in v.checks) else "FAIL"
    return v


def verify_batch(claims: list[Claim], horizon: str = HORIZON) -> list[Verdict]:
    """Verify many claims; also detects replay (same tx claimed twice)."""
    verdicts = [verify_settlement(c, horizon) for c in claims]
    seen: dict[str, int] = {}
    for i, c in enumerate(claims):
        if c.tx_hash in seen:
            verdicts[i].checks.append(_check(
                "no_double_claim", False,
                f"tx already claimed at index {seen[c.tx_hash]}"))
            verdicts[i].verdict = "FAIL"
        else:
            seen[c.tx_hash] = i
    return verdicts


def _to_stroops(amount: str) -> int:
    """Parse a decimal string into 1e-7 units (stroops)."""
    try:
        neg = amount.startswith("-")
        s = amount.lstrip("-")
        if "." in s:
            whole, frac = s.split(".", 1)
        else:
            whole, frac = s, ""
        frac = (frac + "0000000")[:7]
        val = int(whole or "0") * 10_000_000 + int(frac or "0")
        return -val if neg else val
    except (ValueError, AttributeError):
        return -1


def _is_hex(s: str) -> bool:
    try:
        bytes.fromhex(s)
        return True
    except ValueError:
        return False
