#!/usr/bin/env python3
"""Self-test verify_settlement: klaim benar, klaim palsu (amount), payee salah, tx ghost, replay."""
import json
import sys
sys.path.insert(0, "/root/stellar_fullorbit")
from settleproof import verify_settlement, verify_batch, Claim

D = "/root/stellar_fullorbit"
d = json.load(open(f"{D}/.secrets_testnet.json"))
TX = d["demo_tx"]

tests = []

# 1. klaim jujur -> PASS
v = verify_settlement(Claim(tx_hash=TX, payee=d["payee"], amount="1.5", asset="native"))
tests.append(("honest claim -> PASS", v.passed, v.verdict))

# 2. klaim amount digede-gedein -> FAIL (klaim 15.0, bayar 1.5)
v = verify_settlement(Claim(tx_hash=TX, payee=d["payee"], amount="15.0", asset="native"))
tests.append(("inflated amount -> FAIL", not v.passed, v.verdict))

# 3. payee salah -> FAIL
v = verify_settlement(Claim(tx_hash=TX, payee="GBBD47IF6LWK7P7MDEVSCWR7DPUWV3NY3DTQEVFL4NAT4AQH3ZLLFLA5", amount="1.5", asset="native"))
tests.append(("wrong payee -> FAIL", not v.passed, v.verdict))

# 4. tx hantu -> UNRESOLVED
v = verify_settlement(Claim(tx_hash="ab" * 32, payee=d["payee"], amount="1.5", asset="native"))
tests.append(("ghost tx -> UNRESOLVED", v.verdict == "UNRESOLVED", v.verdict))

# 5. hash format rusak -> FAIL
v = verify_settlement(Claim(tx_hash="xyz", payee=d["payee"], amount="1.5", asset="native"))
tests.append(("bad hash -> FAIL", not v.passed, v.verdict))

# 6. payer check
v = verify_settlement(Claim(tx_hash=TX, payee=d["payee"], amount="1.5", asset="native", payer=d["address"]))
tests.append(("payer match -> PASS", v.passed, v.verdict))

# 7. memo check (akan FAIL karena demo tx tanpa memo; claim memo lain)
v = verify_settlement(Claim(tx_hash=TX, payee=d["payee"], amount="1.5", asset="native", memo="invoice-42"))
tests.append(("memo mismatch -> FAIL", not v.passed, v.verdict))

# 8. replay: batch dengan tx sama dua kali -> kedua FAIL
vs = verify_batch([
    Claim(tx_hash=TX, payee=d["payee"], amount="1.5", asset="native"),
    Claim(tx_hash=TX, payee=d["payee"], amount="1.5", asset="native"),
])
tests.append(("double claim -> 1st PASS, 2nd FAIL", vs[0].passed and not vs[1].passed, f"{vs[0].verdict}/{vs[1].verdict}"))

ok = 0
for name, expect, got in tests:
    mark = "OK " if expect else "BAD"
    ok += expect
    print(f"[{mark}] {name} (got: {got})")
print(f"\n{ok}/{len(tests)} checks as expected")
