#!/usr/bin/env python3
"""Test verify_soroban_settlement: tx Soroban asli (SAC transfer) + vektor serangan."""
import json
import sys
sys.path.insert(0, "/root/stellar_fullorbit")
from stellar_sdk import Asset, Network
from settleproof import verify_soroban_settlement, decode_settlement_invocations, Claim

D = "/root/stellar_fullorbit"
d = json.load(open(f"{D}/.secrets_testnet.json"))
payer = d["address"]
payee = d["payee"]
tx = d["soroban_tx"]
sac = Asset("DEMO", payer).contract_id(Network.TESTNET_NETWORK_PASSPHRASE)

# decode dulu buat sanity
envs = decode_settlement_invocations.__wrapped__ if hasattr(decode_settlement_invocations, "__wrapped__") else None
import requests
env_hex = requests.get(f"https://horizon-testnet.stellar.org/transactions/{tx}").json()["envelope_xdr"]
recs = decode_settlement_invocations(env_hex)
print("invocations found:", len(recs), "| fn:", recs[0]["function"], "| creds:", recs[0]["auth_credentials"])

tests = []

# 1. klaim jujur -> PASS
v = verify_soroban_settlement(Claim(tx_hash=tx, payee=payee, amount="3.7"), sac)
tests.append(("honest soroban claim -> PASS", v.passed, [(c["check"], c["ok"]) for c in v.checks]))

# 2. amount digede-gedein -> FAIL
v = verify_soroban_settlement(Claim(tx_hash=tx, payee=payee, amount="37.0"), sac)
tests.append(("inflated amount -> FAIL", not v.passed, v.verdict))

# 3. payee salah -> FAIL
v = verify_soroban_settlement(Claim(tx_hash=tx, payee="GBBD47IF6LWK7P7MDEVSCWR7DPUWV3NY3DTQEVFL4NAT4AQH3ZLLFLA5", amount="3.7"), sac)
tests.append(("wrong payee -> FAIL", not v.passed, v.verdict))

# 4. contract salah (token beda) -> FAIL
v = verify_soroban_settlement(Claim(tx_hash=tx, payee=payee, amount="3.7"),
                              "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHO6AA")
tests.append(("wrong contract -> FAIL", not v.passed, v.verdict))

# 5. payer beda -> FAIL
v = verify_soroban_settlement(Claim(tx_hash=tx, payee=payee, amount="3.7", payer=payee), sac)
tests.append(("payer mismatch -> FAIL", not v.passed, v.verdict))

# 6. tx hantu -> UNRESOLVED
v = verify_soroban_settlement(Claim(tx_hash="cd" * 32, payee=payee, amount="3.7"), sac)
tests.append(("ghost tx -> UNRESOLVED", v.verdict == "UNRESOLVED", v.verdict))

ok = 0
for name, expect, got in tests:
    mark = "OK " if expect else "BAD"
    ok += expect
    print(f"[{mark}] {name}")
print(f"\n{ok}/{len(tests)} checks as expected")
