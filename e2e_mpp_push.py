#!/usr/bin/env python3
"""MPP push-mode e2e: real Soroban settlement on testnet + signedHash credential
lengkap dengan vektor serangan (wrong signer, tampered challenge, tampered hash,
replay, legacy unsigned)."""
import json
import sys

sys.path.insert(0, "/root/stellar_fullorbit")
from stellar_sdk import Keypair, Server, Network, TransactionBuilder, Address, xdr, scval, Asset
from stellar_sdk.operation import InvokeHostFunction
from stellar_sdk import SorobanServer

from settleproof import verify_push_settlement, sign_credential, ReplayStore, Claim

D = "/root/stellar_fullorbit"
NET = Network.TESTNET_NETWORK_PASSPHRASE
server = Server("https://horizon-testnet.stellar.org")
rpc = SorobanServer("https://soroban-testnet.stellar.org")

d = json.load(open(f"{D}/.secrets_testnet.json"))
payer = Keypair.from_secret(d["secret"])
payee = Keypair.from_secret(d["payee_secret"])
demo = Asset("DEMO", payer.public_key)
sac = demo.contract_id(NET)


def soroban_transfer_tx(kp, to, amount_stroops):
    """Build the exact MPP charge settlement tx (SAC transfer, auth attached)."""
    args = [scval.to_address(kp.public_key), scval.to_address(to),
            scval.to_int128(amount_stroops)]
    hf = xdr.HostFunction(
        type=xdr.HostFunctionType.HOST_FUNCTION_TYPE_INVOKE_CONTRACT,
        invoke_contract=xdr.InvokeContractArgs(
            contract_address=Address(sac).to_xdr_sc_address(),
            function_name=xdr.SCSymbol(b"transfer"),
            args=args,
        ),
    )
    auth = xdr.SorobanAuthorizationEntry(
        credentials=xdr.SorobanCredentials(
            type=xdr.SorobanCredentialsType.SOROBAN_CREDENTIALS_SOURCE_ACCOUNT),
        root_invocation=xdr.SorobanAuthorizedInvocation(
            function=xdr.SorobanAuthorizedFunction(
                type=xdr.SorobanAuthorizedFunctionType.SOROBAN_AUTHORIZED_FUNCTION_TYPE_CONTRACT_FN,
                contract_fn=xdr.InvokeContractArgs(
                    contract_address=Address(sac).to_xdr_sc_address(),
                    function_name=xdr.SCSymbol(b"transfer"),
                    args=args)),
            sub_invocations=[]),
    )
    op = InvokeHostFunction(host_function=hf, auth=[auth], source=kp.public_key)
    acct = server.load_account(kp.public_key)
    tx1 = (TransactionBuilder(acct, NET, base_fee=100_000)
           .append_operation(op).set_timeout(60).build())
    sim = rpc.simulate_transaction(tx1)
    if sim.error:
        raise RuntimeError(f"simulate: {sim.error}")
    b2 = (TransactionBuilder(server.load_account(kp.public_key), NET,
                             base_fee=int(sim.min_resource_fee) + 100_000)
          .append_operation(op).set_timeout(60))
    b2.set_soroban_data(sim.transaction_data)
    tx2 = b2.build()
    tx2.sign(kp)
    return tx2


# --- MPP client (push mode): build, sign, broadcast, emit credential ---
challenge_id = "ch_testnet_" + Keypair.random().public_key[:16].lower()
tx = soroban_transfer_tx(payer, payee.public_key, 5_000_000)  # 0.5 DEMO
tx_hash = tx.hash_hex()
resp = server.submit_transaction(tx)
assert resp["successful"], resp
print("push settlement:", resp["hash"][:12], "challenge:", challenge_id)

# --- server side: verify credential ---
cred = sign_credential(challenge_id, tx_hash, payer)
store = ReplayStore(path=f"{D}/replay_store.json")

tests = []

# 1. honest push -> PASS
v = verify_push_settlement(cred, Claim(tx_hash=tx_hash, payee=payee.public_key, amount="0.5"),
                           sac, expected_challenge_id=challenge_id, replay_store=store)
tests.append(("honest signedHash push -> PASS", v.passed, [(c["check"], c["ok"]) for c in v.checks]))

# 2. wrong signer (payee signs instead of payer) -> FAIL
bad_cred = sign_credential(challenge_id, tx_hash, payee)
v = verify_push_settlement(bad_cred, Claim(tx_hash=tx_hash, payee=payee.public_key, amount="0.5"),
                           sac, expected_challenge_id=challenge_id)
tests.append(("wrong signer -> FAIL", not v.passed, v.verdict))

# 3. tampered challenge id -> FAIL
tampered = sign_credential("ch_evil_replay", tx_hash, payer)
v = verify_push_settlement(tampered, Claim(tx_hash=tx_hash, payee=payee.public_key, amount="0.5"),
                           sac, expected_challenge_id=challenge_id)
tests.append(("challenge mismatch -> FAIL", not v.passed, v.verdict))

# 4. tampered tx hash in credential -> FAIL (sig over different hash)
tampered2 = sign_credential(challenge_id, "ab" * 32, payer)
v = verify_push_settlement(tampered2, Claim(tx_hash=tx_hash, payee=payee.public_key, amount="0.5"),
                           sac, expected_challenge_id=challenge_id)
tests.append(("tampered hash -> FAIL", not v.passed, v.verdict))

# 5. replay same credential -> FAIL
v = verify_push_settlement(cred, Claim(tx_hash=tx_hash, payee=payee.public_key, amount="0.5"),
                           sac, expected_challenge_id=challenge_id, replay_store=store)
tests.append(("replayed credential -> FAIL", not v.passed, v.verdict))

# 6. legacy unsigned push -> refused by default
unsigned = type(cred)(tx_hash=tx_hash, challenge_id=challenge_id, payer=payer.public_key,
                      source_signature="", scheme="hash")
v = verify_push_settlement(unsigned, Claim(tx_hash=tx_hash, payee=payee.public_key, amount="0.5"),
                           sac, expected_challenge_id=challenge_id)
tests.append(("legacy unsigned push -> refused", not v.passed, v.verdict))

ok = 0
for name, expect, got in tests:
    mark = "OK " if expect else "BAD"
    ok += expect
    print(f"[{mark}] {name}")
    if not expect:
        for c in v.checks:
            print("      ", c["check"], c["ok"], c["detail"][:70])
print(f"\n{ok}/{len(tests)} checks as expected")
