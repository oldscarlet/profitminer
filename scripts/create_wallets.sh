#!/usr/bin/env bash
# Erstellt lokal auf deinem PC / Chromebook neue BTC- (Native SegWit bc1q...) und ETH- (0x...) Wallets,
# sichert die Private Keys geschützt unter ~/.profitminer-wallets/ (chmod 600)
# und trägt beide Empfangsadressen + Live-Modus direkt in config.json ein.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

exec python3 -m profitminer.walletgen "$@"
