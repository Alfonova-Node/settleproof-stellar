#!/usr/bin/env python3
"""Issue token DEMO dari payer account, trustline payee, payment, verify."""
import json
from stellar_sdk import Keypair, Server, Network, TransactionBuilder, Asset, ChangeTrust
import requests

D = "/root/stellar_fullorbit"
NET = Network.TESTNET_NETWORK_PASSPHRASE
server = Server("https://horizon-testnet.stellar.org")

d = json.load(open(f"{D}/.secrets_testnet.json"))
payer = Keypair.from_secret(d["secret"])
payee = Keypair.from_secret(d["payee_secret"])

# 1. trustline payee -> DEMO issued by payer
payee_acct = server.load_account(payee.public_key)
demo = Asset("DEMO", payer.public_key)
tx1 = (TransactionBuilder(payee_acct, NET, base_fee=500)
       .append_change_trust_op(asset=demo)
       .set_timeout(60).build())
tx1.sign(payee)
r1 = server.submit_transaction(tx1)
print("trustline:", r1["successful"], r1["hash"])

# 2. pay DEMO (issuer = payer, jadi payer 'mints' dengan mengirim)
payer_acct = server.load_account(payer.public_key)
demo = Asset("DEMO", payer.public_key)
tx2 = (TransactionBuilder(payer_acct, NET, base_fee=500)
       .append_payment_op(payee.public_key, demo, "7.25")
       .set_timeout(60).build())
tx2.sign(payer)
r2 = server.submit_transaction(tx2)
print("pay DEMO:", r2["successful"], r2["hash"])

json.dump({**d, "demo_tx_usdc_style": r2["hash"], "demo_asset": "DEMO:" + payer.public_key},
          open(f"{D}/.secrets_testnet.json", "w"))

# 3. verify pakai settleproof
import sys
sys.path.insert(0, D)
from settleproof import verify_settlement, Claim
v = verify_settlement(Claim(
    tx_hash=r2["hash"], payee=payee.public_key, amount="7.25",
    asset=f"DEMO:{payer.public_key}", payer=payer.public_key))
print("verdict:", v.verdict)
for c in v.checks:
    print(" -", c["check"], c["ok"])
