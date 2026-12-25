"""Local offline Bitcoin (Native SegWit bc1q + WIF) and Ethereum (EIP-55 0x) wallet generator.

Generates 256-bit cryptographically secure private keys locally on the user's machine
using OS CSPRNG (`secrets.token_bytes`), derives standard BTC and ETH receiving addresses,
stores private keys ONLY in a chmod-600 backup file outside the repository, and writes ONLY
the public receiving addresses into `config.json`.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import time
from pathlib import Path
from typing import Dict, Tuple

from .storage import ConfigStore

# --- secp256k1 domain parameters ---
_P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
_GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8


def _point_add(p1: Tuple[int, int] | None, p2: Tuple[int, int] | None) -> Tuple[int, int] | None:
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and y1 != y2:
        return None
    if x1 == x2:
        lam = (3 * x1 * x1 * pow(2 * y1, _P - 2, _P)) % _P
    else:
        lam = ((y2 - y1) * pow(x2 - x1, _P - 2, _P)) % _P
    x3 = (lam * lam - x1 - x2) % _P
    y3 = (lam * (x1 - x3) - y1) % _P
    return x3, y3


def secp256k1_public_point(privkey_bytes: bytes) -> Tuple[int, int]:
    """Multiply secp256k1 generator G by 32-byte private key scalar."""
    if len(privkey_bytes) != 32:
        raise ValueError("Private key must be 32 bytes.")
    k = int.from_bytes(privkey_bytes, "big")
    if not (1 <= k < _N):
        raise ValueError("Private key scalar out of secp256k1 range.")

    result: Tuple[int, int] | None = None
    addend: Tuple[int, int] | None = (_GX, _GY)
    while k:
        if k & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        k >>= 1
    assert result is not None
    return result


# --- Pure-Python RIPEMD-160 (independent of OpenSSL 3 legacy provider availability) ---
def ripemd160(data: bytes) -> bytes:
    """Compute 20-byte RIPEMD-160 digest."""
    rl = [
        0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
        7, 4, 13, 1, 10, 6, 15, 3, 12, 0, 9, 5, 2, 14, 11, 8,
        3, 10, 14, 4, 9, 15, 8, 1, 2, 7, 0, 6, 13, 11, 5, 12,
        1, 9, 11, 10, 0, 8, 12, 4, 13, 3, 7, 15, 14, 5, 6, 2,
        4, 0, 5, 9, 7, 12, 2, 10, 14, 1, 3, 8, 11, 6, 15, 13,
    ]
    rr = [
        5, 14, 7, 0, 9, 2, 11, 4, 13, 6, 15, 8, 1, 10, 3, 12,
        6, 11, 3, 7, 0, 13, 5, 10, 14, 15, 8, 12, 4, 9, 1, 2,
        15, 5, 1, 3, 7, 14, 6, 9, 11, 8, 12, 2, 10, 0, 4, 13,
        8, 6, 4, 1, 3, 11, 15, 0, 5, 12, 2, 13, 9, 7, 10, 14,
        12, 15, 10, 4, 1, 5, 8, 7, 6, 2, 13, 14, 0, 3, 9, 11,
    ]
    sl = [
        11, 14, 15, 12, 5, 8, 7, 9, 11, 13, 14, 15, 6, 7, 9, 8,
        7, 6, 8, 13, 11, 9, 7, 15, 7, 12, 15, 9, 11, 7, 13, 12,
        11, 13, 6, 7, 14, 9, 13, 15, 14, 8, 13, 6, 5, 12, 7, 5,
        11, 12, 14, 15, 14, 15, 9, 8, 9, 14, 5, 6, 8, 6, 5, 12,
        9, 15, 5, 11, 6, 8, 13, 12, 5, 12, 13, 14, 11, 8, 5, 6,
    ]
    sr = [
        8, 9, 9, 11, 13, 15, 15, 5, 7, 7, 8, 11, 14, 14, 12, 6,
        9, 13, 15, 7, 12, 8, 9, 11, 7, 7, 12, 7, 6, 15, 13, 11,
        9, 7, 15, 11, 8, 6, 6, 14, 12, 13, 5, 14, 13, 13, 7, 5,
        15, 5, 8, 11, 14, 14, 6, 14, 6, 9, 12, 9, 12, 5, 15, 8,
        8, 5, 12, 9, 12, 5, 14, 6, 8, 13, 6, 5, 15, 13, 11, 11,
    ]

    def rol(n: int, b: int) -> int:
        return ((n << b) | (n >> (32 - b))) & 0xFFFFFFFF

    def f(j: int, x: int, y: int, z: int) -> int:
        if j < 16:
            return x ^ y ^ z
        if j < 32:
            return (x & y) | (~x & z & 0xFFFFFFFF)
        if j < 48:
            return (x | (~y & 0xFFFFFFFF)) ^ z
        if j < 64:
            return (x & z) | (y & (~z & 0xFFFFFFFF))
        return x ^ (y | (~z & 0xFFFFFFFF))

    kl = [0x00000000, 0x5A827999, 0x6ED9EBA1, 0x8F1BBCDC, 0xA953FD4E]
    kr = [0x50A28BE6, 0x5C4DD124, 0x6D703EF3, 0x7A6D76E9, 0x00000000]

    bit_len = len(data) * 8
    padded = data + b"\x80"
    while (len(padded) % 64) != 56:
        padded += b"\x00"
    padded += bit_len.to_bytes(8, "little")

    h0, h1, h2, h3, h4 = 0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0

    for offset in range(0, len(padded), 64):
        block = padded[offset : offset + 64]
        x = [int.from_bytes(block[i * 4 : (i + 1) * 4], "little") for i in range(16)]
        al, bl, cl, dl, el = h0, h1, h2, h3, h4
        ar, br, cr, dr, er = h0, h1, h2, h3, h4

        for j in range(80):
            rnd = j // 16
            tl = (al + f(j, bl, cl, dl) + x[rl[j]] + kl[rnd]) & 0xFFFFFFFF
            tl = (rol(tl, sl[j]) + el) & 0xFFFFFFFF
            al, el, dl, cl, bl = el, dl, rol(cl, 10), bl, tl

            tr = (ar + f(79 - j, br, cr, dr) + x[rr[j]] + kr[rnd]) & 0xFFFFFFFF
            tr = (rol(tr, sr[j]) + er) & 0xFFFFFFFF
            ar, er, dr, cr, br = er, dr, rol(cr, 10), br, tr

        t = (h1 + cl + dr) & 0xFFFFFFFF
        h1 = (h2 + dl + er) & 0xFFFFFFFF
        h2 = (h3 + el + ar) & 0xFFFFFFFF
        h3 = (h4 + al + br) & 0xFFFFFFFF
        h4 = (h0 + bl + cr) & 0xFFFFFFFF
        h0 = t

    return b"".join(v.to_bytes(4, "little") for v in (h0, h1, h2, h3, h4))


# --- Pure-Python Keccak-256 (original Keccak padding 0x01 used by Ethereum) ---
_KECCAK_RC = [
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
]
_KECCAK_ROT = [
    [0, 36, 3, 41, 18],
    [1, 44, 10, 45, 2],
    [62, 6, 43, 15, 61],
    [28, 55, 25, 21, 56],
    [27, 20, 39, 8, 14],
]


def keccak256(data: bytes) -> bytes:
    """Compute Ethereum's 32-byte Keccak-256 digest (0x01 padding, rate=136 bytes)."""
    mask64 = 0xFFFFFFFFFFFFFFFF

    def rot64(val: int, n: int) -> int:
        return ((val << n) | (val >> (64 - n))) & mask64 if n else val

    rate = 136
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % rate != 0:
        padded.append(0x00)
    padded[-1] |= 0x80

    state = [[0] * 5 for _ in range(5)]

    for off in range(0, len(padded), rate):
        block = padded[off : off + rate]
        for i in range(rate // 8):
            lane = int.from_bytes(block[i * 8 : (i + 1) * 8], "little")
            state[i % 5][i // 5] ^= lane

        for rc in _KECCAK_RC:
            c = [state[x][0] ^ state[x][1] ^ state[x][2] ^ state[x][3] ^ state[x][4] for x in range(5)]
            d = [c[(x - 1) % 5] ^ rot64(c[(x + 1) % 5], 1) for x in range(5)]
            for x in range(5):
                for y in range(5):
                    state[x][y] ^= d[x]

            b = [[0] * 5 for _ in range(5)]
            for x in range(5):
                for y in range(5):
                    b[y][(2 * x + 3 * y) % 5] = rot64(state[x][y], _KECCAK_ROT[x][y])

            for x in range(5):
                for y in range(5):
                    state[x][y] = b[x][y] ^ ((~b[(x + 1) % 5][y] & mask64) & b[(x + 2) % 5][y])

            state[0][0] ^= rc

    out = bytearray()
    for y in range(5):
        for x in range(5):
            out.extend(state[x][y].to_bytes(8, "little"))
            if len(out) >= 32:
                return bytes(out[:32])
    return bytes(out[:32])


# --- Base58Check (WIF) & BIP-173 Bech32 (bc1q...) ---
_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_BECH32_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def base58check_encode(payload: bytes) -> str:
    checksum = hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    full = payload + checksum
    num = int.from_bytes(full, "big")
    chars: list[str] = []
    while num > 0:
        num, rem = divmod(num, 58)
        chars.append(_B58_ALPHABET[rem])
    leading_zeros = len(full) - len(full.lstrip(b"\x00"))
    return ("1" * leading_zeros) + "".join(reversed(chars))


def _bech32_polymod(values: list[int]) -> int:
    gen = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    chk = 1
    for v in values:
        top = chk >> 25
        chk = ((chk & 0x1FFFFFF) << 5) ^ v
        for i in range(5):
            if (top >> i) & 1:
                chk ^= gen[i]
    return chk


def _convertbits(data: bytes, frombits: int, tobits: int, pad: bool = True) -> list[int]:
    acc = 0
    bits = 0
    ret: list[int] = []
    maxv = (1 << tobits) - 1
    for value in data:
        acc = (acc << frombits) | value
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            ret.append((acc >> bits) & maxv)
    if pad and bits:
        ret.append((acc << (tobits - bits)) & maxv)
    return ret


def bech32_segwit_encode(hrp: str, witver: int, witprog: bytes) -> str:
    data = [witver] + _convertbits(witprog, 8, 5)
    hrp_exp = [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]
    polymod = _bech32_polymod(hrp_exp + data + [0, 0, 0, 0, 0, 0]) ^ 1
    checksum = [(polymod >> 5 * (5 - i)) & 31 for i in range(6)]
    return hrp + "1" + "".join(_BECH32_CHARSET[d] for d in data + checksum)


# --- High-level BTC & ETH Wallet Derivation ---
def derive_btc_wallet(privkey_bytes: bytes) -> Dict[str, str]:
    """Derive Bitcoin Native SegWit (bc1q...) address and compressed WIF private key."""
    x, y = secp256k1_public_point(privkey_bytes)
    prefix = b"\x02" if (y % 2 == 0) else b"\x03"
    compressed_pub = prefix + x.to_bytes(32, "big")
    pubkey_hash160 = ripemd160(hashlib.sha256(compressed_pub).digest())
    address = bech32_segwit_encode("bc", 0, pubkey_hash160)
    wif = base58check_encode(b"\x80" + privkey_bytes + b"\x01")
    return {
        "coin": "BTC",
        "network": "Bitcoin Mainnet (Native SegWit / BIP-84 P2WPKH)",
        "address": address,
        "private_key_wif": wif,
        "private_key_hex": privkey_bytes.hex(),
        "import_hint": "In Electrum, BlueWallet oder Sparrow über 'Private Key importieren' mit 'p2wpkh:' + WIF importierbar.",
    }


def derive_eth_wallet(privkey_bytes: bytes) -> Dict[str, str]:
    """Derive Ethereum EIP-55 checksummed (0x...) address and hex private key."""
    x, y = secp256k1_public_point(privkey_bytes)
    uncompressed_xy = x.to_bytes(32, "big") + y.to_bytes(32, "big")
    raw_addr_hex = keccak256(uncompressed_xy)[12:].hex()
    addr_hash_hex = keccak256(raw_addr_hex.encode("ascii")).hex()
    checksummed = "0x" + "".join(
        c.upper() if int(addr_hash_hex[i], 16) >= 8 else c
        for i, c in enumerate(raw_addr_hex)
    )
    return {
        "coin": "ETH",
        "network": "Ethereum Mainnet (ERC-20 kompatibel)",
        "address": checksummed,
        "private_key_hex": "0x" + privkey_bytes.hex(),
        "import_hint": "In MetaMask, Rabby oder Trust Wallet über 'Konto importieren -> Privater Schlüssel' importierbar.",
    }


def generate_fresh_btc_and_eth_wallets() -> Dict[str, Dict[str, str]]:
    """Generate two independent 256-bit cryptographically random wallets (BTC + ETH)."""
    while True:
        btc_priv = secrets.token_bytes(32)
        if 1 <= int.from_bytes(btc_priv, "big") < _N:
            break
    while True:
        eth_priv = secrets.token_bytes(32)
        if 1 <= int.from_bytes(eth_priv, "big") < _N:
            break

    return {
        "btc": derive_btc_wallet(btc_priv),
        "eth": derive_eth_wallet(eth_priv),
    }


def create_and_configure_local_wallets(
    config_path: Path,
    backup_dir: Path | None = None,
    default_payout: str = "btc",
) -> Tuple[Dict[str, Dict[str, str]], Path]:
    """Generate fresh BTC & ETH wallets locally, save chmod-600 backup, and update config.json."""
    wallets = generate_fresh_btc_and_eth_wallets()
    sec_dir = (backup_dir or (Path.home() / ".profitminer-wallets")).expanduser().resolve()
    sec_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(sec_dir, 0o700)
    except OSError:
        pass

    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup_file = sec_dir / f"wallets_GEHEIM_{stamp}.json"
    latest_link = sec_dir / "wallets_GEHEIM_AKTUELL.json"

    payload = {
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "WARNUNG": "GEHEIM! DIESE DATEI ENTHAELT DEINE PRIVATEN SCHLUESSEL. NIEMALS TEILEN ODER HOCHLADEN!",
        "btc": wallets["btc"],
        "eth": wallets["eth"],
    }
    raw = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"

    fd = os.open(str(backup_file), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(raw)

    fd_latest = os.open(str(latest_link), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd_latest, "w", encoding="utf-8") as fh:
        fh.write(raw)

    store = ConfigStore(config_path)
    store.update(
        {
            "payout_mode": "eth" if default_payout.lower() == "eth" else "btc",
            "payout_provider": "unmineable",
            "btc_wallet": wallets["btc"]["address"],
            "eth_wallet": wallets["eth"]["address"],
            "dry_run": False,
        }
    )
    return wallets, backup_file


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Erstellt lokal auf diesem PC neue BTC- und ETH-Wallets.")
    parser.add_argument("--config", default="config.json", help="Pfad zur ProfitMiner config.json")
    parser.add_argument("--payout", choices=["btc", "eth"], default="btc", help="Aktives Standard-Auszahlungsziel")
    args = parser.parse_args()

    wallets, backup_file = create_and_configure_local_wallets(
        config_path=Path(args.config),
        default_payout=args.payout,
    )
    btc = wallets["btc"]
    eth = wallets["eth"]

    print("\n======================================================================")
    print("  NEUE BTC- & ETH-WALLETS LOKAL AUF DEINEM GERÄT ERSTELLT")
    print("======================================================================")
    print(f"  BTC Empfangsadresse (öffentlich): {btc['address']}")
    print(f"  ETH Empfangsadresse (öffentlich): {eth['address']}")
    print("----------------------------------------------------------------------")
    print(f"  Geheimes Schlüssel-Backup (chmod 600, NIEMALS teilen!):")
    print(f"  -> {backup_file}")
    print("  Um deine Private Keys lokal anzuzeigen (für Import in Electrum/MetaMask):")
    print(f"     cat \"{backup_file}\"")
    print("----------------------------------------------------------------------")
    print(f"  Beide Empfangsadressen + Live-Modus wurden in '{args.config}' gespeichert!")
    print(f"  Aktives Auszahlungsziel: {args.payout.upper()} (im Dashboard jederzeit zwischen BTC/ETH wechselbar)")
    print("======================================================================\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
