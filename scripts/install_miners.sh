#!/usr/bin/env bash
# Lädt offizielle Linux-x64-Miner-Engines von GitHub in ./bin/ herunter.
# Nutzung:
#   ./scripts/install_miners.sh all        # Installiert alle 5 Miner-Engines
#   ./scripts/install_miners.sh xmrig      # XMRig (CPU RandomX)
#   ./scripts/install_miners.sh lolminer   # lolMiner (NVIDIA + AMD)
#   ./scripts/install_miners.sh rigel      # Rigel (NVIDIA)
#   ./scripts/install_miners.sh srbminer   # SRBMiner-MULTI (AMD + NVIDIA + CPU)
#   ./scripts/install_miners.sh gminer     # GMiner (NVIDIA + AMD)

set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_DIR="$ROOT_DIR/bin"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

mkdir -p "$BIN_DIR"

fetch_github_asset() {
  local repo="$1"
  local pattern="$2"
  local archive_bin="$3"
  local dest_bin="${4:-$3}"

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
" "$pattern")" || url=""

  if [[ -z "$url" ]]; then
    echo "   FEHLER: Kein passendes Linux-Asset für $repo gefunden." >&2
    return 1
  fi

  local archive="$TMP_DIR/$(basename "$url")"
  echo "   Lade herunter: $url"
  if ! curl -fL "$url" -o "$archive"; then
    echo "   FEHLER: Download fehlgeschlagen für $url" >&2
    return 1
  fi
  echo "   SHA256: $(sha256sum "$archive" | awk '{print $1}')"

  local extract_dir="$TMP_DIR/extract_${dest_bin}"
  mkdir -p "$extract_dir"

  # Nutzt Python stdlib (tarfile + zipfile + lzma), funktioniert auch ohne xz-utils/unzip auf Chromebook
  if ! python3 - "$archive" "$extract_dir" <<'PY'
import os, sys, tarfile, zipfile

archive, out_dir = sys.argv[1], os.path.realpath(sys.argv[2])

def safe_join(base, member_name):
    target = os.path.realpath(os.path.join(base, member_name))
    if not target.startswith(base + os.sep) and target != base:
        raise ValueError(f"Unsafe path in archive: {member_name}")
    return target

if archive.lower().endswith(".zip"):
    with zipfile.ZipFile(archive, "r") as zf:
        for info in zf.infolist():
            safe_join(out_dir, info.filename)
        zf.extractall(out_dir)
else:
    with tarfile.open(archive, "r:*") as tf:
        for member in tf.getmembers():
            safe_join(out_dir, member.name)
        tf.extractall(out_dir)
PY
  then
    echo "   FEHLER: Entpacken fehlgeschlagen für $archive" >&2
    return 1
  fi

  local found
  found="$(find "$extract_dir" -type f -name "$archive_bin" | head -n 1)"
  if [[ -z "$found" ]]; then
    echo "   FEHLER: Binary '$archive_bin' im Archiv nicht gefunden." >&2
    return 1
  fi

  cp "$found" "$BIN_DIR/$dest_bin"
  chmod +x "$BIN_DIR/$dest_bin"
  echo "   Installiert: $BIN_DIR/$dest_bin"
}

install_one() {
  case "${1,,}" in
    xmrig)
      fetch_github_asset "xmrig/xmrig" "linux-static-x64\.tar\.gz$" "xmrig" "xmrig"
      ;;
    lolminer)
      fetch_github_asset "Lolliedieb/lolMiner-releases" "Lin64\.tar\.gz$" "lolMiner" "lolMiner"
      ;;
    rigel)
      fetch_github_asset "rigelminer/rigel" "linux\.tar\.gz$" "rigel" "rigel"
      ;;
    srbminer|srbminer-multi)
      fetch_github_asset "doktor83/SRBMiner-Multi" "Linux\.tar\.(gz|xz)$" "SRBMiner-MULTI" "SRBMiner-MULTI"
      ;;
    gminer)
      fetch_github_asset "develsoftware/GMinerRelease" "linux64\.tar\.(xz|gz)$" "miner" "gminer"
      ;;
    all)
      local rc=0
      for m in xmrig lolminer rigel srbminer gminer; do
        install_one "$m" || rc=1
      done
      return "$rc"
      ;;
    *)
      echo "Unbekannter Miner: $1"
      echo "Verfügbar: xmrig | lolminer | rigel | srbminer | gminer | all"
      return 1
      ;;
  esac
}

if [[ $# -eq 0 ]]; then
  echo "ProfitMiner – Miner-Engine-Installer für Linux (x86_64)"
  echo ""
  echo "Verfügbare Befehle:"
  echo "  Alle 5 Engines:  ./scripts/install_miners.sh all"
  echo "  NVIDIA GPU:      ./scripts/install_miners.sh rigel lolminer gminer"
  echo "  AMD GPU:         ./scripts/install_miners.sh srbminer lolminer gminer"
  echo "  CPU (RandomX):   ./scripts/install_miners.sh xmrig srbminer"
  exit 0
fi

OVERALL_RC=0
for target in "$@"; do
  install_one "$target" || OVERALL_RC=1
done

echo ""
echo "Fertig! Installierte Binaries in $BIN_DIR:"
ls -lh "$BIN_DIR"
exit "$OVERALL_RC"
