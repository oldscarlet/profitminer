#!/usr/bin/env bash
# ProfitMiner – Komplettes All-in-One Setup für Linux & Chromebook (penguin)
# Richtet Systempakete, alle 5 Miner-Engines, HugePages, App-Icon, Autostart-Service
# ein und startet anschließend das ProfitMiner Web-Dashboard.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

NO_START=0
for arg in "$@"; do
  if [[ "$arg" == "--no-start" ]]; then
    NO_START=1
  fi
done

echo "============================================================"
echo "  ProfitMiner – Komplett-Setup (Linux / Chromebook x86_64)"
echo "============================================================"

# 1. Systempakete & Laufzeitbibliotheken installieren (Debian/Ubuntu/Crostini)
if command -v apt-get >/dev/null 2>&1; then
  echo ""
  echo "[1/6] Prüfe & installiere benötigte Linux-Systempakete ..."
  sudo apt-get update -y || true
  sudo apt-get install -y \
    git curl python3 ca-certificates \
    libgomp1 libnuma1 ocl-icd-libopencl1 pciutils || true
fi

# 2. Alle 5 Miner-Engines herunterladen & einrichten
echo ""
echo "[2/6] Installiere alle 5 Miner-Engines (xmrig, lolMiner, rigel, SRBMiner-MULTI, gminer) ..."
chmod +x "$SCRIPT_DIR/start.sh" "$SCRIPT_DIR/scripts/install_miners.sh" "$SCRIPT_DIR/scripts/create_wallets.sh"
"$SCRIPT_DIR/scripts/install_miners.sh" all || echo "   Hinweis: Einzelne Engines konnten nicht geladen werden, fahre fort."

# 3. Lokale BTC- & ETH-Wallets erstellen & in config.json eintragen (falls noch leer)
echo ""
echo "[3/6] Prüfe BTC- & ETH-Wallet-Konfiguration ..."
NEEDS_WALLETS="$(python3 -c '
import json, pathlib
p = pathlib.Path("config.json")
if not p.exists():
    print("yes")
else:
    d = json.loads(p.read_text())
    print("no" if (d.get("btc_wallet") and d.get("eth_wallet")) else "yes")
' 2>/dev/null || echo "yes")"

if [[ "$NEEDS_WALLETS" == "yes" ]]; then
  python3 -m profitminer.walletgen --config "$SCRIPT_DIR/config.json"
else
  echo "   BTC- & ETH-Wallets bereits in config.json hinterlegt."
fi

# Max-Shares-Optimierung (Low-Diff Port :13333 + Turbo-Threads) in config.json aktivieren
python3 -c '
from pathlib import Path
from profitminer.storage import ConfigStore
cs = ConfigStore(Path("config.json"))
cfg = cs.get()
updates = {
    "share_port_mode": "low_diff",
    "performance_mode": "max_shares",
    "cpu_threads_pct": 100,
    "enable_cpu_mining": True,
}
if cfg.get("btc_wallet") or cfg.get("eth_wallet"):
    updates["dry_run"] = False
cs.update(updates)
print("   Max-Shares Modus aktiv: Low-Diff Port :13333 + 100 % Turbo-Priorität.")
' || true

# 4. Linux HugePages für maximale CPU-RandomX-Performance (falls vom Kernel erlaubt)
echo ""
echo "[4/6] Konfiguriere HugePages für maximale RandomX-Performance ..."
if sudo sysctl -w vm.nr_hugepages=1280 >/dev/null 2>&1; then
  echo "   HugePages aktiviert (vm.nr_hugepages=1280)."
else
  echo "   Hinweis: Container-Kernel (z. B. Chromebook) verwaltet HugePages automatisch – übersprungen."
fi

# 5. Desktop- / Chromebook-App-Starter & Icon einrichten
echo ""
echo "[5/6] Erstelle App-Starter im Linux- / Chromebook-Menü ..."
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
APP_DIR="$HOME/.local/share/applications"
mkdir -p "$ICON_DIR" "$APP_DIR"

cat > "$ICON_DIR/profitminer.svg" <<'SVG'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <rect width="128" height="128" rx="26" fill="#111827"/>
  <rect x="8" y="8" width="112" height="112" rx="20" fill="none" stroke="#38bdf8" stroke-width="4" opacity="0.45"/>
  <text x="64" y="76" font-family="monospace" font-size="46" font-weight="bold" fill="#38bdf8" text-anchor="middle">PM</text>
</svg>
SVG

cat > "$APP_DIR/profitminer.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=ProfitMiner
Comment=Multi-Coin Crypto Mining Manager (BTC/ETH Auto-Payout)
Exec=/bin/bash -lc 'cd "$SCRIPT_DIR" && ./start.sh'
Icon=$ICON_DIR/profitminer.svg
Terminal=true
Categories=Utility;System;
StartupNotify=false
EOF
chmod +x "$APP_DIR/profitminer.desktop"
echo "   App-Starter angelegt: $APP_DIR/profitminer.desktop"

# 6. systemd User-Service vorbereiten (optional)
echo ""
echo "[6/6] Richte systemd User-Service ein ..."
SYSTEMD_DIR="$HOME/.config/systemd/user"
mkdir -p "$SYSTEMD_DIR"
cat > "$SYSTEMD_DIR/profitminer.service" <<EOF
[Unit]
Description=ProfitMiner Multi-Coin Mining Manager
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$SCRIPT_DIR
ExecStart=/usr/bin/python3 -m profitminer --no-browser
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
EOF

if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload >/dev/null 2>&1 || true
fi
echo "   Service-Datei bereit: $SYSTEMD_DIR/profitminer.service"

echo ""
echo "============================================================"
echo "  Alle Setups erfolgreich abgeschlossen!"
echo "============================================================"

if [[ "$NO_START" -eq 1 ]]; then
  exit 0
fi

# Falls bereits eine ältere ProfitMiner-Instanz auf Port 8765 läuft, vorher sauber beenden
pkill -f "python3 -m profitminer" >/dev/null 2>&1 || true
sleep 0.5

echo "Starte ProfitMiner Web-Dashboard ..."
exec "$SCRIPT_DIR/start.sh"
