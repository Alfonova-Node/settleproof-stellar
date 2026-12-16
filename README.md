# SettleProof — settlement verification for x402/MPP agent payments on Stellar

AI agents are starting to pay each other over HTTP (x402, MPP on Stellar). When a
facilitator or seller says "payment settled", nothing today forces that claim to
match what the ledger actually recorded.

**SettleProof checks the claim against the chain.** Same principle we run in
production on the EVM side of the x402 stack: never trust the claimant's word —
read the ledger.

## What it does

`settleproof.verify_settlement(claim)` takes a settlement claim — tx hash, payee,
amount, asset, optional payer and memo — and verifies it against Horizon chain
state:

- transaction exists **and succeeded** (failed txs can never satisfy a claim)
- a payment operation paid **≥ the claimed amount** of the **claimed asset** to
  the **claimed payee**
- optional: payer identity match, memo match
- decimal-amount comparisons done in **stroops** (1e-7) — no float traps
- `verify_batch()` additionally flags **double-claimed transactions** (one tx
  reused to settle two invoices)

Verdicts are explicit: `PASS` / `FAIL` / `UNRESOLVED` (tx not found — not the
same as forged).

## Why this matters for agent payments

Production forensics from the EVM x402 stack (documented in
[x402-agent-insight](https://github.com/Alfonova-Node/x402-agent-insight)):
three public facilitators failed in a single day. Resource servers had no
independent way to distinguish "facilitator is down" from "facilitator is
lying". SettleProof brings that independent verification layer to Stellar's
x402/MPP rails:

- **x402 pull mode**: the server broadcasts — verify what was actually settled
- **x402 facilitators**: verify settlement claims from Coinbase / OpenZeppelin
  Relayer / community facilitators against the ledger
- **MPP push mode**: clients self-broadcast and hand over a `signedHash` —
  verify the underlying tx really transferred the funds
- **MPP session channels**: verify channel deposits and closes

## Attack vectors covered (test suite)

| Vector | Result |
|---|---|
| **Classic payment ops** | |
| honest claim | PASS |
| inflated amount (claim 15.0, paid 1.5) | FAIL |
| wrong payee | FAIL |
| transaction not on ledger | UNRESOLVED |
| malformed hash | FAIL |
| **Soroban SAC invocations** | |
| payer identity mismatch | FAIL |
| memo mismatch | FAIL |
| same tx claimed for two invoices | 2nd claim FAIL |
| Soroban: inflated amount in claim | FAIL |
| Soroban: wrong SAC contract | FAIL |
| Soroban: payer mismatch | FAIL |
| Soroban: ghost tx | UNRESOLVED |
| **MPP push signedHash** | |
| honest credential | PASS |
| wrong signer key | FAIL |
| tampered challenge id | FAIL |
| tampered tx hash | FAIL |
| replayed credential | FAIL |
| legacy unsigned push | refused |

## Quick start

```bash
python3 -m pip install stellar-sdk
python3 test_verify.py   # runs 8 self-checks against Stellar testnet
```

```python
from settleproof import verify_settlement, Claim

v = verify_settlement(Claim(
    tx_hash="e7853cee1e03f63e695d8d0aaf3b1ca913a004a2475b952ea28acc368806cabe",
    payee="<payee G... address>",
    amount="1.5",
    asset="native",
))
print(v.verdict, v.checks)
```

## Roadmap (hackathon scope)

- [x] core settlement verifier (amount / asset / payee / payer / memo / replay)
- [x] MPP push-mode `signedHash` verification — Ed25519 `sourceSignature` over
      `{challenge.id}:{hash}` verified against the key controlling the on-chain
      transfer's `from` (matches stellar-mpp-sdk v0.7 hardening); replay store;
      legacy unsigned hash push refused by default (`verify_push_settlement`)
- [x] Soroban SAC transfer verification — decode x402-style invokeHostFunction
      settlements: contract, function, from/to/amount args + authorization
      entries (SOURCE_ACCOUNT creds), stroops-precise (`verify_soroban_settlement`)
- [ ] MPP signedHash credential verification
- [ ] threat model of x402/MPP settlement paths (facilitator SPOF, channel close)
- [ ] live demo: x402 seller on Stellar testnet with SettleProof integration

## Related work

- [x402-agent-insight](https://github.com/Alfonova-Node/x402-agent-insight) —
  our live x402 demo + ERC-8021 attribution verification on Base (EVM side)
- [stellar/x402-stellar](https://github.com/stellar/x402-stellar) — SDF's x402
  reference implementation
- [stellar/stellar-mpp-sdk](https://github.com/stellar/stellar-mpp-sdk) — MPP SDK

Built for [Stellar Hacks: Full Orbit](https://dorahacks.io/hackathon/stellar-hacks-full-orbit).
