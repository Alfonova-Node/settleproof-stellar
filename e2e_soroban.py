#!/usr/bin/env python3
"""Settlement via Soroban SAC invoke (cara x402 settle) + decode envelope."""
import json
from stellar_sdk import Keypair, Server, Network, TransactionBuilder, Address, xdr, scval, Asset
from stellar_sdk.operation import InvokeHostFunction
from stellar_sdk.xdr import ContractIDPreimageType, ContractExecutableType, ContractExecutable

D = "/root/stellar_fullorbit"
NET = Network.TESTNET_NETWORK_PASSPHRASE
server = Server("https://horizon-testnet.stellar.org")

d = json.load(open(f"{D}/.secrets_testnet.json"))
payer = Keypair.from_secret(d["secret"])
payee = Keypair.from_secret(d["payee_secret"])

demo = Asset("DEMO", payer.public_key)
sac = demo.contract_id(NET)
print("DEMO SAC:", sac)

from stellar_sdk import SorobanServer
rpc = SorobanServer("https://soroban-testnet.stellar.org")

def soroban_submit(kp, op, note):
    """build -> simulate -> rebuild dgn soroban data -> sign -> submit."""
    acct = server.load_account(kp.public_key)
    tx1 = (TransactionBuilder(acct, NET, base_fee=100_000)
           .append_operation(op).set_timeout(60).build())
    sim = rpc.simulate_transaction(tx1)
    if sim.error:
        # diagnostic events utk debug
        try:
            pre = rpc.get_events if False else None
        except Exception:
            pass
        raise RuntimeError(f"simulate error {note}: {sim.error}")
    if sim.results:
        print(note, "simulate result:", str(sim.results)[:120])
    b2 = (TransactionBuilder(server.load_account(kp.public_key), NET,
                            base_fee=int(sim.min_resource_fee) + 100_000)
          .append_operation(op).set_timeout(60))
    b2.set_soroban_data(sim.transaction_data)
    tx2 = b2.build()
    tx2.sign(kp)
    r = server.submit_transaction(tx2)
    print(note, ":", r["successful"], r["hash"][:12])
    return r["hash"]

# aktivasi SAC utk custom asset (lazy on testnet)
act_hf = xdr.HostFunction(
    type=xdr.HostFunctionType.HOST_FUNCTION_TYPE_CREATE_CONTRACT,
    create_contract=xdr.CreateContractArgs(
        contract_id_preimage=xdr.ContractIDPreimage(
            type=xdr.ContractIDPreimageType.CONTRACT_ID_PREIMAGE_FROM_ASSET,
            from_asset=demo.to_xdr_object(),
        ),
        executable=xdr.ContractExecutable(
            type=xdr.ContractExecutableType.CONTRACT_EXECUTABLE_STELLAR_ASSET),
    ),
)
act_op = InvokeHostFunction(host_function=act_hf, source=payer.public_key)
try:
    soroban_submit(payer, act_op, "activate SAC")
except Exception as e:
    if "already" in str(e) or "ExistingValue" in str(e):
        print("activate SAC: already exists")
    else:
        raise

amount_stroops = 37_000_000
args = [
    scval.to_address(payer.public_key),
    scval.to_address(payee.public_key),
    scval.to_int128(amount_stroops),
]
host_fn = xdr.HostFunction(
    type=xdr.HostFunctionType.HOST_FUNCTION_TYPE_INVOKE_CONTRACT,
    invoke_contract=xdr.InvokeContractArgs(
        contract_address=Address(sac).to_xdr_sc_address(),
        function_name=xdr.SCSymbol(b"transfer"),
        args=args,
    ),
)
# auth entry SOURCE_ACCOUNT — ini mekanisme yang di-sign oleh x402 client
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
op = InvokeHostFunction(host_function=host_fn, auth=[auth], source=payer.public_key)
soroban_tx = soroban_submit(payer, op, "soroban settle")
print("soroban settle:", soroban_tx)

# decode envelope dari horizon
txd = server.transactions().transaction(soroban_tx).call()
env = xdr.TransactionEnvelope.from_xdr(txd["envelope_xdr"])
for opd in env.v1.tx.operations:
    ich = opd.body.invoke_host_function_op.host_function.invoke_contract
    ca = ich.contract_address
    cid = ca.contract_id.contract_id.hash.hex() if ca.contract_id is not None else ("acct:" + sa.account_id.account_id.ed25519.hex()[:12] if getattr(ca,"account_id",None) is not None else "?")
    print("contract:", cid[:16], "...")
    print("function:", ich.function_name.sc_symbol.decode())
    for a in ich.args:
        t = a.type.name
        if t in ("SCV_ADDRESS",):
            sa = a.address
            if sa.account_id is not None:
                print("  arg addr acct:", sa.account_id.account_id.ed25519.uint256.hex()[:24], "...")
            elif sa.contract_id is not None:
                print("  arg addr contract:", sa.contract_id.contract_id.hash.hex()[:24], "...")
            else:
                print("  arg addr other:", sa.type.name)
        elif t in ("SCV_I128", "SCV_U128"):
            print("  arg int:", a.i128.hi.int64 * (1 << 64) + a.i128.lo.uint64)
        else:
            print(f"  arg ({t}):", str(a)[:60])
    for ae in opd.body.invoke_host_function_op.auth:
        print("auth:", ae.credentials.type.name,
              "| root fn:", ae.root_invocation.function.type.name,
              "| fn:", ae.root_invocation.function.contract_fn.function_name.sc_symbol.decode())

json.dump({**d, "soroban_tx": soroban_tx}, open(f"{D}/.secrets_testnet.json", "w"))
