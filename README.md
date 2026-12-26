# ProfitMiner – Linux Multi-Coin Mining Manager (BTC / ETH Auto-Auszahlung)

**ProfitMiner** ist eine leichtgewichtige Linux-App (ohne externe Python-Abhängigkeiten) für **Multi-Coin-Mining** auf NVIDIA-GPUs, AMD-GPUs und optional CPU – ohne Stromkosten-Abzug und mit **automatischer Auszahlung direkt auf dein Bitcoin- (`BTC`) oder Ethereum- (`ETH`) Konto**.

## Funktionen

- **Direkte Live-Auszahlung auf dein BTC- oder ETH-Konto:** Statt 15 verschiedene Wallets zu verwalten, wandeln unterstützte Auto-Exchange-Pools deine GPU-/CPU-Mining-Erträge automatisch um und zahlen direkt auf **eine einzige Wallet-Adresse** aus:
  - **Bitcoin (`BTC`):** `unMineable` (`BTC:<adresse>.<worker>`), `2Miners Auto-BTC` oder `NiceHash`
  - **Ethereum (`ETH`):** `unMineable` (`ETH:<0x...>.<worker>`)
  - **Eigene Coin-Wallets:** Optional weiterhin für alle 15 Coins separat konfigurierbar
- **15 unterstützte Coins über 8 Algorithmen:**
  - **GPU:** Conflux (`CFX` / Octopus), Ravencoin (`RVN` / KawPow), Neoxa (`NEOX` / KawPow), Neurai (`XNA` / KawPow), Clore.ai (`CLORE` / KawPow), Ergo (`ERG` / Autolykos2), Nexa (`NEXA` / NexaPow), Firo (`FIRO` / FiroPow), Evrmore (`EVR` / EvrProgPow), Ethereum Classic (`ETC` / Etchash), EthereumPoW (`ETHW` / Ethash), OctaSpace (`OCTA` / Ethash), Flux (`FLUX` / ZelHash)
  - **CPU:** Monero (`XMR` / RandomX), Zephyr (`ZEPH` / RandomX)
- **Zwei Multi-Coin-Strategien:**
  - **Max. Gewinn (Auto-Switch):** Wechselt automatisch auf den aktuell ertragreichsten Coin.
  - **Multi-Coin-Rotation:** Wechselt automatisch im Takt (z. B. alle 60 Min.) reihum durch deine aktivierten Coins.
- **Max-Shares-Modus (Low-Diff `:13333` & Turbo-Priorität):**
  - Nutzt automatisch den **Low-Difficulty-Stratum-Port `:13333`** (optional SSL `:443` oder `:3333`), damit CPUs, Laptops und Chromebooks **3–5× häufiger akzeptierte Shares** einreichen.
  - Startet `xmrig` mit TCP-Keepalive (`-k`), `COIN:WALLET.WORKER`-Format, 1 % Minimal-Dev-Fee, `--huge-pages-jit`, `--randomx-1gb-pages`, `--cpu-priority=3` und `--cpu-no-yield`.
  - Zeigt **Akzeptierte Shares, Shares/Minute, Annahmequote (%) und Live-Pool-Difficulty** direkt oben im Dashboard.
- **Automatische Linux-Hardware-Erkennung & Überhitzungsschutz:** Erkennt NVIDIA (`nvidia-smi`), AMD (`rocm-smi`/sysfs) & CPU-Sensoren und pausiert bei Überschreitung des Temperatur-Limits (mit 8 °C Abkühl-Hysterese).

## Schnellstart / Update auf Linux & Chromebook (`penguin`)

1. **Archiv auf deinem Linux-PC entpacken:**
   ```bash
   tar -xzf profitminer-linux.tar.gz
   cd profitminer
   ```

2. **Miner-Engines passend zu deiner Hardware laden:**
   ```bash
   # NVIDIA-GPU:
   ./scripts/install_miners.sh rigel lolminer

   # AMD-GPU:
   ./scripts/install_miners.sh srbminer lolminer

   # Optional für CPU (Monero / Zephyr):
   ./scripts/install_miners.sh xmrig
   ```

3. **Live-Modus mit BTC- oder ETH-Auszahlung starten:**
   - **Option A (mit exportierter `config.json` aus der Web-Version):**
     ```bash
     cp ~/Downloads/config.json ./config.json
     ./start.sh --live --autostart
     ```
   - **Option B (über das lokale Dashboard):**
     ```bash
     ./start.sh
     ```
     Im Browser auf deinem PC `http://127.0.0.1:8765` öffnen, unter **„BTC/ETH Auszahlung, Strategie & Wallets“** deine **BTC- oder ETH-Adresse** eintragen und speichern, oben rechts auf **Live-Modus** umschalten und **Mining starten** klicken.

## Tests ausführen

```bash
python3 -m unittest discover -s tests -v
```
