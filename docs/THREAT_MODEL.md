# Threat Model: Settlement Claims in x402 / MPP Agent Payments on Stellar

**SettleProof** · v0.1 · Dec 2026 · Author: Alfonova (solo)

This document models the trust surface of the two HTTP-native payment rails on
Stellar — **x402** (facilitator-based, Soroban auth entries) and **MPP**
(direct SAC settlement, optional payment channels) — from the perspective of
the party that must decide whether a *settlement claim* is true.

## 1. The core problem

An agent economy runs on claims. After an HTTP request is served, the seller
(or its facilitator) asserts: *"the client paid — here is the proof."* Today
that proof is usually a facilitator's API response or an SDK callback. Nothing
forces the claim to match the ledger. Three failure classes follow:

1. **Lying** — the claim describes a payment that never happened.
2. **Mis-describing** — a real payment is claimed with wrong amount, asset,
   payee or invoice binding.
3. **Reusing** — one real payment is claimed against multiple invoices.

Classes 2 and 3 do not require any malice: retry logic, idempotency bugs and
multi-facilitator fallbacks (observed in production on the EVM x402 stack,
where three facilitators failed in one day) produce them naturally.

## 2. Assets & actors

| Actor | Interests | Capabilities |
|---|---|---|
| Resource server (seller) | get paid for what it serves | sees claim payloads, may trust facilitator blindly |
| AI agent (payer) | not double-charged | signs auth entries / broadcasts txs |
| Facilitator | verify + settle on behalf | can sign, submit, and *describe* settlements |
| Settlement verifier (this work) | decide if a claim matches chain | read-only Horizon / Soroban RPC access |

Asset at stake: settled value (USDC or any SEP-41 token, XLM for fees). Side
effects at stake: wrongly-released paid content (seller loss) and
wrongly-refused service (agent loss).

## 3. Attack surface per rail

### 3.1 x402 on Stellar (facilitator path)

Flow: client signs a Soroban authorization entry for a SAC `transfer` →
facilitator `verify` → facilitator `settle` (submits the tx) → server gets a
settlement response.

| # | Attack / failure | Mechanism | Detection (SettleProof) |
|---|---|---|---|
| A1 | Facilitator claims settlement without submitting | server trusts JSON response | no tx at claimed hash → `UNRESOLVED`; no matching payment op → `FAIL` |
| A2 | Submitted-but-failed tx claimed as settled | fee spikes, bad auth | `tx_successful=false` → `FAIL` |
| A3 | Amount/asset inflation in claim | facilitator or seller-side bug inflates the "settled" figure | stroops-precise comparison vs payment op → `FAIL` |
| A4 | Payee substitution | settlement routed to a different account than the seller's | `to != claimed payee` → `FAIL` |
| A5 | Payer substitution (stolen client credit) | claim attributes someone else's payment to this request | optional payer check vs `from` |
| A6 | Replay / double-claim | one settlement tx presented for N invoices | `verify_batch` replay guard → 2nd claim `FAIL` |
| A7 | Facilitator SPOF | the three public facilitators failing in one day (observed on EVM) | verifier distinguishes *down* from *dishonest* |
| A8 | Auth-entry misuse | replayed or re-bound Soroban auth entry (valid signature, wrong semantic content) | roadmap: auth-entry claim verification (§5) |

### 3.2 MPP (direct settlement path)

Flow: client prepares & signs SAC transfer; **pull mode** = server broadcasts;
**push mode** = client broadcasts and hands a `signedHash` credential.

| # | Attack / failure | Mechanism | Detection |
|---|---|---|---|
| B1 | Pull mode: server says "verified" without broadcasting | server-side bug or dishonesty | same as A1–A6: read the chain |
| B2 | Push mode: valid `signedHash` for a *different* amount/payee | credential proves control of the from-account, not the amount | verify the tx *content*, not just the signature |
| B3 | Push mode: client re-broadcasts modified tx | signedHash bound to wrong hash | tx lookup by claimed hash returns different content |
| B4 | Session channel: closed channel claimed as "all sessions settled" | funder departs before server closes; server assumes | verify channel deposit/close on chain (roadmap) |

### 3.3 Cross-cutting

- **C1 — decimal traps**: string/float comparisons of amounts ("0.1" + "0.2").
  SettleProof compares in stroops (integers, 1e-7).
- **C2 — memo binding loss**: payments with no memo cannot be bound to a
  specific invoice after the fact; claims should carry memos, verifiers should
  require them where the invoice model needs them.
- **C3 — timing**: a claim may be checked before the tx is in a ledger
  boundary; verifiers must treat "not found yet" (`UNRESOLVED`) differently
  from "not found ever".

## 4. What SettleProof guarantees (v0.1)

Given a claim, SettleProof returns a machine-readable verdict with per-check
detail. A `PASS` means: the transaction exists, succeeded, and contains a
payment op paying at least the claimed amount of the claimed asset to the
claimed payee, with optional payer/memo binding and cross-claim replay
detection. It does **not** mean the agent got the resource it paid for —
service-delivery binding is a separate problem (see §5).

## 5. Roadmap to full coverage

1. **x402 auth-entry verification** — decode the Soroban invoke ops from the
   settlement tx and confirm the authorization entry matches the claimed
   invoice (asset, amount, from, to) — closes A8.
2. **MPP signedHash verification** ✓ DONE — Ed25519 `sourceSignature` over
   `{challenge.id}:{hash}` verified against the from-account key (matching
   stellar-mpp-sdk v0.7 hardening), challenge binding, replay store, and
   refusal of legacy unsigned push by default — closes B2/B3.
3. **Channel probes** — verify one-way-channel deposit/close state for MPP
   sessions — closes B4.
4. **Service-delivery binding** — optional: on-chain attestation registry
   (Soroban) where sellers anchor invoice↔settlement bindings, making replay
   detectable by anyone, not only the seller.

## 6. Out of scope

- Key custody and wallet compromise (orthogonal; assume keys are held per the
  wallet's threat model).
- Facilitator availability engineering (a monitoring problem — the verifier's
  job is to make *dishonest* distinguishable from *down*).
- Mainnet fee economics (all validation is read-only; SettleProof adds zero
  on-chain cost to verify).
