"""MPP push-mode verification: the `signedHash` credential.

Per stellar-mpp-sdk v0.7 semantics:
  credential = { tx hash, challenge id, sourceSignature over "{challenge.id}:{hash}" }
  verified against the key controlling the on-chain transfer's `from` account.

Legacy unsigned `hash` push is deprecated (weak binding) — verify_push_settlement
refuses unsigned credentials by default (allow_unsigned_push=False), matching
the SDK's hardened default, and every rejection reason is machine-readable.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from dataclasses import dataclass, field, asdict

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from stellar_sdk import Keypair

from .soroban_verify import verify_soroban_settlement
from .verify import Verdict, _check, Claim


@dataclass
class SignedHashCredential:
    """What an MPP push-mode client hands the server."""
    tx_hash: str                 # hex, 64 chars — the broadcast settlement tx
    challenge_id: str            # the MPP challenge this payment answers
    payer: str                   # G... claimed controlling key of `from`
    source_signature: str        # base64 Ed25519 sig over "{challenge_id}:{tx_hash}"
    scheme: str = "signedHash"   # "signedHash" (v0.7+) or legacy "hash"


class ReplayStore:
    """Consumed-credential tracking. In-memory default; JSON file for demo."""

    def __init__(self, path: str | None = None):
        self.path = path
        self._seen: set[str] = set()
        if path and os.path.exists(path):
            try:
                self._seen = set(json.load(open(path)))
            except (ValueError, OSError):
                self._seen = set()

    def consume(self, key: str) -> bool:
        """True = first use (accepted). False = replay."""
        if key in self._seen:
            return False
        self._seen.add(key)
        if self.path:
            json.dump(sorted(self._seen), open(self.path, "w"))
        return True


def signed_hash_message(challenge_id: str, tx_hash: str) -> bytes:
    """The exact byte string the client signs (mpp v0.7 sourceSignature)."""
    return f"{challenge_id}:{tx_hash}".encode()


def sign_credential(challenge_id: str, tx_hash: str, payer_keypair: Keypair) -> SignedHashCredential:
    """Client-side helper: produce a payer-bound signedHash credential."""
    msg = signed_hash_message(challenge_id, tx_hash)
    sig = payer_keypair.sign(msg)  # Ed25519 over the message bytes
    return SignedHashCredential(
        tx_hash=tx_hash,
        challenge_id=challenge_id,
        payer=payer_keypair.public_key,
        source_signature=base64.b64encode(sig).decode(),
    )


def verify_source_signature(cred: SignedHashCredential) -> bool:
    """Verify sourceSignature against the claimed payer key."""
    if cred.scheme != "signedHash" or not cred.source_signature:
        return False
    try:
        kp = Keypair.from_public_key(cred.payer)
        pub = Ed25519PublicKey.from_public_bytes(bytes(kp.raw_public_key()))
        pub.verify(base64.b64decode(cred.source_signature),
                   signed_hash_message(cred.challenge_id, cred.tx_hash))
        return True
    except (ValueError, InvalidSignature):
        return False


def verify_push_settlement(
    cred: SignedHashCredential,
    claim: Claim,
    contract_id: str,
    expected_challenge_id: str | None = None,
    replay_store: ReplayStore | None = None,
    allow_unsigned_push: bool = False,
    horizon: str = "https://horizon-testnet.stellar.org",
) -> Verdict:
    """Full MPP push verification: credential binding + chain state + replay."""
    v = Verdict(claim_tx=cred.tx_hash, verdict="FAIL")

    # 1. scheme check — unsigned push refused unless explicitly opted in
    if cred.scheme != "signedHash":
        if allow_unsigned_push:
            v.checks.append(_check(
                "credential_scheme", True,
                "legacy unsigned hash push ACCEPTED only via allow_unsigned_push=true"))
        else:
            v.checks.append(_check(
                "credential_scheme", False,
                "unsigned hash push refused (weak binding); require signedHash"))
            return v
    else:
        v.checks.append(_check("credential_scheme", True, "signedHash (payer-bound)"))

    # 2. source signature — proves the payer key signed THIS challenge+hash
    sig_ok = verify_source_signature(cred)
    v.checks.append(_check(
        "source_signature", sig_ok,
        f"Ed25519 over '{cred.challenge_id[:24]}...:{cred.tx_hash[:12]}...' "
        f"by {cred.payer[:12]}..." + (" OK" if sig_ok else " INVALID")))

    # 3. challenge binding — credential must answer THIS challenge
    if expected_challenge_id is not None:
        ok = cred.challenge_id == expected_challenge_id
        v.checks.append(_check("challenge_binding", ok,
                               f"cred={cred.challenge_id[:24]}... expected={expected_challenge_id[:24]}..."))

    # 4. replay — one credential instance, one use
    if replay_store is not None:
        first_use = replay_store.consume(f"{cred.payer}:{cred.challenge_id}:{cred.tx_hash}")
        v.checks.append(_check("replay_protection", first_use,
                               "first use" if first_use else "credential already consumed"))

    # 5. the payer key must control the on-chain transfer's `from`
    claim_bound = Claim(
        tx_hash=cred.tx_hash,
        payee=claim.payee,
        amount=claim.amount,
        payer=cred.payer,   # force: on-chain from must be the credential signer
    )
    sv = verify_soroban_settlement(claim_bound, contract_id, horizon=horizon)
    v.checks.extend(sv.checks)
    v.onchain = sv.onchain

    v.verdict = "PASS" if all(c["ok"] for c in v.checks) else "FAIL"
    return v
