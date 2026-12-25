#!/usr/bin/env bash
# Lädt offizielle Linux-x64-Miner-Engines von GitHub in ./bin/ herunter.
# Nutzung:
#   ./scripts/install_miners.sh            # Interaktive Auswahl / Hilfe
#   ./scripts/install_miners.sh xmrig      # Installiert XMRig (CPU RandomX)
#   ./scripts/install_miners.sh lolminer   # Installiert lolMiner (NVIDIA + AMD)
#   ./scripts/install_miners.sh rigel      # Installiert Rigel (NVIDIA)
#   ./scripts/install_miners.sh srbminer   # Installiert SRBMiner-MULTI (AMD + CPU)
#   ./scripts/install_miners.sh all        # Installiert alle oben genannten Engines

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_DIR="$ROOT_DIR/bin"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

mkdir -p "$BIN_DIR"

fetch_github_asset() {
  local repo="$1"
  local pattern="$2"
  local target_bin="$3"

  echo "-> Suche aktuelles Linux-Release für $repo ..."
  local url
  url="$(curl -fsSL "https://api.github.com/repos/${repo}/releases/latest" | python3 -c "
import json, re, sys
data = json.load(sys.stdin)
pat = re.compile(sys.argv[1], re.I)
for asset in data.get('assets', []):
    name = asset.get('name', '')
    if pat.search(name):
        print(asset['browser_download_url'])
        sys.exit(0)
sys.exit(1)
" "$pattern")"

  if [[ -z "$url" ]]; then
    echo "   FEHLER: Kein passendes Linux-Asset für $repo gefunden." >&2
    return 1
  fi

  local archive="$TMP_DIR/$(basename "$url")"
  echo "   Lade herunter: $url"
  curl -fL "$url" -o "$archive"
  echo "   SHA256: $(sha256sum "$archive" | awk '{print $1}')"

  local extract_dir="$TMP_DIR/extract_${target_bin}"
  mkdir -p "$extract_dir"
  case "$archive" in
    *.tar.gz|*.tgz) tar -xzf "$archive" -C "$extract_dir" ;;
    *.tar.xz)       tar -xJf "$archive" -C "$extract_dir" ;;
    *.zip)          unzip -q "$archive" -d "$extract_dir" ;;
    *)              echo "   Unbekanntes Archivformat: $archive" >&2; return 1 ;;
  esac

  local found
  found="$(find "$extract_dir" -type f -name "$target_bin" | head -n 1)"
  if [[ -z "$found" ]]; then
    echo "   FEHLER: Binary '$target_bin' im Archiv nicht gefunden." >&2
    return 1
  fi

  cp "$found" "$BIN_DIR/$target_bin"
  chmod +x "$BIN_DIR/$target_bin"
  echo "   Installiert: $BIN_DIR/$target_bin"
}

install_one() {
  case "${1,,}" in
    xmrig)
      fetch_github_asset "xmrig/xmrig" "linux-static-x64\.tar\.gz$" "xmrig"
      ;;
    lolminer)
      fetch_github_asset "Lolliedieb/lolMiner-releases" "Lin64\.tar\.gz$" "lolMiner"
      ;;
    rigel)
      fetch_github_asset "rigelminer/rigel" "linux\.tar\.gz$" "rigel"
      ;;
    srbminer)
      fetch_github_asset "doktor83/SRBMiner-Multi" "Linux\.tar\.gz$" "SRBMiner-MULTI"
      ;;
    all)
      install_one xmrig
      install_one lolminer
      install_one rigel
      install_one srbminer
      ;;
    *)
      echo "Unbekannter Miner: $1"
      echo "Verfügbar: xmrig | lolminer | rigel | srbminer | all"
      exit 1
      ;;
  esac
}

if [[ $# -eq 0 ]]; then
  echo "ProfitMiner – Miner-Engine-Installer für Linux (x86_64)"
  echo ""
  echo "Empfohlen nach GPU-Hersteller:"
  echo "  NVIDIA GPU:  ./scripts/install_miners.sh rigel lolminer"
  echo "  AMD GPU:     ./scripts/install_miners.sh srbminer lolminer"
  echo "  CPU (XMR):   ./scripts/install_miners.sh xmrig"
  echo "  Alle:        ./scripts/install_miners.sh all"
  exit 0
fi

for target in "$@"; do
  install_one "$target"
done

echo ""
echo "Fertig! Installierte Binaries in $BIN_DIR:"
ls -lh "$BIN_DIR"
