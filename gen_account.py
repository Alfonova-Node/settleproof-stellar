#!/usr/bin/env python3
"""Generate keypair Stellar testnet + fund via friendbot + verifikasi saldo."""
import json, secrets
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import requests

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"

def crc16_xmodem(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc

def strkey(version: int, payload: bytes) -> str:
    data = bytes([version]) + payload
    crc = crc16_xmodem(data)
    raw = data + bytes([crc & 0xFF, (crc >> 8) & 0xFF])
    bits = 0; acc = 0; out = []
    for byte in raw:
        acc = (acc << 8) | byte
        bits += 8
        while bits >= 5:
            bits -= 5
            out.append(ALPHABET[(acc >> bits) & 31])
    if bits:
        out.append(ALPHABET[(acc << (5 - bits)) & 31])
    return "".join(out)

def gen_keypair():
    seed = secrets.token_bytes(32)
    sk = Ed25519PrivateKey.from_private_bytes(seed)
    pub = sk.public_key().public_bytes_raw()
    return strkey(0x90, seed), strkey(0x30, pub)  # S... seed, G... pubkey

if __name__ == "__main__":
    sk, addr = gen_keypair()
    assert addr.startswith("G") and len(addr) == 56, (addr, len(addr))
    assert sk.startswith("S") and len(sk) == 56
    r = requests.get(f"https://friendbot.stellar.org?addr={addr}", timeout=30)
    print("friendbot:", r.status_code)
    r2 = requests.get(f"https://horizon-testnet.stellar.org/accounts/{addr}", timeout=30)
    acct = r2.json()
    print("balance:", [b.get("balance") for b in acct.get("balances", [])])
    print("addr:", addr)
    with open("/root/stellar_fullorbit/.secrets_testnet.json", "w") as f:
        json.dump({"secret": sk, "address": addr}, f)
