#!/usr/bin/env python3
"""End-to-end: payment XLM antar akun, lalu verify claim via Horizon."""
import json
from stellar_sdk import Keypair, Server, Network, TransactionBuilder, Asset
import requests

D = "/root/stellar_fullorbit"
NET = Network.TESTNET_NETWORK_PASSPHRASE
SRV = "https://horizon-testnet.stellar.org"

d = json.load(open(f"{D}/.secrets_testnet.json"))
if "payee_secret" not in d:
    kp2 = Keypair.random()
    r = requests.get(f"https://friendbot.stellar.org?addr={kp2.public_key}", timeout=30)
    print("payee friendbot:", r.status_code)
    d.update(payee_secret=kp2.secret, payee=kp2.public_key)
    json.dump(d, open(f"{D}/.secrets_testnet.json", "w"))

kp1 = Keypair.from_secret(d["secret"])
server = Server(SRV)
src = server.load_account(kp1.public_key)
tx = (TransactionBuilder(src, NET, base_fee=500)
      .append_payment_op(d["payee"], Asset.native(), "1.5")
      .set_timeout(60)
      .build())
tx.sign(kp1)
resp = server.submit_transaction(tx)
print("tx status:", resp["successful"], "| hash:", resp["hash"])
json.dump({**d, "demo_tx": resp["hash"]}, open(f"{D}/.secrets_testnet.json", "w"))

txd = server.transactions().transaction(resp["hash"]).call()
ops = txd["operations"]
print("ops:", [(o["type"], o.get("amount"), o.get("asset_type"), o.get("to")) for o in ops])
