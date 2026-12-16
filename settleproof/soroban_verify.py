"""Soroban settlement verification — decode x402-style SAC transfers.

This is what the x402/MPP facilitator actually submits on Stellar: a
transaction with an invokeHostFunction op calling the asset's SEP-41 SAC
`transfer(from, to, amount)`. Classic payment-op verification (verify.py)
doesn't see it. This module decodes the Soroban envelope and checks the
claim against the *invocation arguments* and the *authorization entries*.
"""
from __future__ import annotations

import json
from typing import Optional

import requests
from stellar_sdk import xdr

HORIZON = "https://horizon-testnet.stellar.org"


def _addr_to_str(sa: xdr.SCAddress) -> str:
    """SCAddress -> readable form (G... account or C... contract)."""
    from stellar_sdk.address import Address
    return Address.from_xdr_sc_address(sa).address


def _i128_val(scv: xdr.SCVal) -> Optional[int]:
    """SCVal i128/u128 -> python int; None otherwise."""
    try:
        if scv.type.name == "SCV_I128":
            return scv.i128.hi.int64 * (1 << 64) + scv.i128.lo.uint64
        if scv.type.name == "SCV_U128":
            return scv.u128.hi.uint64 * (1 << 64) + scv.u128.lo.uint64
    except AttributeError:
        return None
    return None


def _stroops(decimal: str) -> int:
    """'1.5' -> 15000000 (1e-7 units)."""
    try:
        neg = decimal.startswith("-")
        s = decimal.lstrip("-")
        if "." in s:
            whole, frac = s.split(".", 1)
        else:
            whole, frac = s, ""
        frac = (frac + "0000000")[:7]
        val = int(whole or "0") * 10_000_000 + int(frac or "0")
        return -val if neg else val
    except (ValueError, AttributeError):
        return -1


def fetch_tx_envelope(tx_hash: str, horizon: str = HORIZON) -> Optional[str]:
    """Return envelope_xdr for a transaction, or None."""
    try:
        r = requests.get(f"{horizon}/transactions/{tx_hash}", timeout=30)
        if r.status_code != 200:
            return None
        return r.json().get("envelope_xdr")
    except requests.RequestException:
        return None


def decode_settlement_invocations(envelope_hex: str) -> list[dict]:
    """Extract every SAC transfer invocation from a tx envelope.

    Returns dicts with: contract, function, from, to, amount_stroops,
    auth_credentials (list of credential type names), auth_root_fns.
    """
    env = xdr.TransactionEnvelope.from_xdr(envelope_hex)
    out = []
    for op in env.v1.tx.operations:
        body = op.body
        if getattr(body, "invoke_host_function_op", None) is None:
            continue
        hf = body.invoke_host_function_op.host_function
        ic = hf.invoke_contract
        if ic is None:
            continue
        fn = ic.function_name.sc_symbol.decode()
        rec = {
            "contract": _addr_to_str(ic.contract_address),
            "function": fn,
            "args": [],
            "auth_credentials": [],
            "auth_root_fns": [],
        }
        for a in ic.args:
            if a.type.name == "SCV_ADDRESS":
                rec["args"].append(("address", _addr_to_str(a.address)))
            else:
                v = _i128_val(a)
                rec["args"].append(("int", v) if v is not None else (a.type.name, None))
        for ae in body.invoke_host_function_op.auth or []:
            rec["auth_credentials"].append(ae.credentials.type.name)
            ri = ae.root_invocation
            if ri.function.type.name == "SOROBAN_AUTHORIZED_FUNCTION_TYPE_CONTRACT_FN":
                rec["auth_root_fns"].append(
                    ri.function.contract_fn.function_name.sc_symbol.decode())
            else:
                rec["auth_root_fns"].append(ri.function.type.name)
        out.append(rec)
    return out


def verify_soroban_settlement(
    claim: "object",   # settleproof.Claim — imported lazily to avoid cycle
    contract_id: str,
    horizon: str = HORIZON,
) -> "object":        # -> Verdict
    """Verify a settlement claim against a Soroban SAC transfer.

    claim.tx_hash, claim.payee, claim.amount, claim.asset is ignored here —
    the asset is identified by `contract_id` (the SAC C... address).
    """
    from .verify import Verdict, _check

    v = Verdict(claim_tx=claim.tx_hash, verdict="FAIL")

    env_hex = fetch_tx_envelope(claim.tx_hash, horizon)
    if env_hex is None:
        v.checks.append(_check("tx_exists", False, "transaction not found"))
        v.verdict = "UNRESOLVED"
        return v

    env = xdr.TransactionEnvelope.from_xdr(env_hex)
    tx = env.v1.tx
    # source account readable
    from stellar_sdk.keypair import Keypair
    try:
        mux = tx.source_account
        pk = mux.muxed_account.ed25519
        source_str = "G" + Keypair.from_raw_public_key(pk.uint256.uint256).public_key
    except Exception:
        source_str = "?"

    invocations = decode_settlement_invocations(env_hex)
    matching = None
    for rec in invocations:
        if rec["contract"] != contract_id:
            continue
        if rec["function"] != "transfer":
            continue
        # transfer(from: Address, to: Address, amount: i128)
        addr_args = [a for a in rec["args"] if a[0] == "address"]
        int_args = [a for a in rec["args"] if a[0] == "int"]
        if len(addr_args) < 2 or len(int_args) < 1:
            continue
        frm, to = addr_args[0][1], addr_args[1][1]
        amt = int_args[0][1]
        if to != claim.payee:
            continue
        if amt is None or amt < _stroops(claim.amount):
            continue
        matching = {**rec, "from": frm, "to": to, "amount_stroops": amt}
        break

    if matching is None:
        v.checks.append(_check(
            "soroban_transfer_match", False,
            f"no SAC transfer to {claim.payee[:12]}... >= claimed amount on contract "
            f"{contract_id[:12]}... (found {len(invocations)} invocation(s))"))
        return v

    v.checks.append(_check(
        "soroban_transfer_match", True,
        f"transfer {matching['amount_stroops']} stroops from {matching['from'][:12]}... "
        f"to {matching['to'][:12]}... on {contract_id[:12]}..."))

    # payer check: claimant asserts who paid
    if claim.payer:
        ok = matching["from"] == claim.payer
        v.checks.append(_check("payer_match", ok,
                               f"onchain={matching['from'][:12]}... claimed={claim.payer[:12]}..."))

    # authorization: the `from` address must be covered by SOURCE_ACCOUNT creds
    # (the from == tx source) or by a signed auth entry
    auth_ok = False
    if matching["from"] == source_str:
        auth_ok = "SOROBAN_CREDENTIALS_SOURCE_ACCOUNT" in matching["auth_credentials"]
    else:
        auth_ok = len(matching["auth_credentials"]) > 0
    v.checks.append(_check(
        "authorization_present", auth_ok,
        f"from={'source account' if matching['from'] == source_str else 'address creds'} "
        f"creds={matching['auth_credentials']}"))

    # memo claim (tx-level)
    if claim.memo is not None:
        # soroban tx memo may be MEMO_NONE
        v.checks.append(_check(
            "memo_match", False,
            "soroban tx memo check: tx memo type not text or absent"))

    v.verdict = "PASS" if all(c["ok"] for c in v.checks) else "FAIL"
    return v
