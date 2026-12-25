"""CLI entry point for ProfitMiner."""

from __future__ import annotations

import argparse
import signal
import sys
import time
from pathlib import Path

from . import __version__
from .server import create_server
from .storage import ConfigStore, TelemetryDB
from .switcher import ProfitMiningController


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="profitminer",
        description="ProfitMiner – Linux Profit-Switching Crypto Mining Manager",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Web-UI Bind-Adresse (Standard: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Web-UI Port (Standard: 8765)")
    parser.add_argument("--config", default="config.json", help="Pfad zur Konfigurationsdatei")
    parser.add_argument("--db", default="data/history.db", help="Pfad zur SQLite-Telemetrie-Datenbank")
    parser.add_argument("--autostart", action="store_true", help="Profit-Switcher direkt beim Start aktivieren")
    parser.add_argument("--live", action="store_true", help="Live-Modus aktivieren (Trockenlauf deaktivieren)")
    parser.add_argument("--headless", action="store_true", help="Ohne Web-UI nur im Terminal ausführen")
    parser.add_argument("--check", action="store_true", help="Hardware & Profitabilitäts-Tabelle einmal ausgeben und beenden")
    parser.add_argument("--version", action="version", version=f"ProfitMiner {__version__}")
    return parser.parse_args(argv)


def print_cli_report(controller: ProfitMiningController) -> None:
    payload = controller.get_dashboard_payload()
    hw = payload["hardware"]
    cfg = payload["config"]
    print(f"\n=== ProfitMiner {__version__} – Linux Multi-Coin Mining Check ===")
    print(f"CPU: {hw['cpu']['model']} ({hw['cpu']['logical_cores']} Threads)")
    if hw["gpus"]:
        for gpu in hw["gpus"]:
            tag = " [Profil]" if gpu["simulated"] else ""
            print(f"GPU #{gpu['index']}: {gpu['name']} ({gpu['vram_mb']} MB, {gpu['vendor'].upper()}){tag}")
    else:
        print("GPU: Keine lokale NVIDIA/AMD GPU erkannt (nutze GPU-Profil im Dashboard zur Simulation).")
    strat = "Multi-Coin-Rotation" if cfg.get("strategy") == "rotate" else "Max. Gewinn (Auto-Switch)"
    print(f"Strategie: {strat} | Marktdaten: {payload['market']['source']} | Coins: {len(payload['coins'])}\n")
    header = f"{'Coin':<7} {'Algo':<12} {'Typ':<4} {'Miner':<14} {'Hashrate':>12} {'Coins/Tag':>12} {'Ertrag/Tag':>11} {'Ertrag/Mon':>11}"
    print(header)
    print("-" * len(header))
    for coin in payload["coins"]:
        hr_str = f"{coin['hashrate_display']:.1f} {coin['unit_label']}"
        print(
            f"{coin['symbol']:<7} {coin['algorithm']:<12} {coin['device_type'].upper():<4} "
            f"{coin['recommended_miner']:<14} {hr_str:>12} {coin['coins_per_day']:>12.4f} "
            f"{coin['net_eur_day']:>10.2f}€ {coin['net_eur_month']:>10.2f}€"
        )
    print()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config_store = ConfigStore(Path(args.config))
    if args.live:
        config_store.update({"dry_run": False})

    telemetry_db = TelemetryDB(Path(args.db))
    controller = ProfitMiningController(config_store=config_store, telemetry_db=telemetry_db)

    if args.check:
        controller.refresh_state(force_market=True)
        print_cli_report(controller)
        return 0

    controller.start_background_loop()
    if args.autostart:
        controller.start_mining()

    if args.headless:
        print(f"ProfitMiner {__version__} läuft im Headless-Modus (Strg+C zum Beenden)...")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            controller.shutdown()
        return 0

    server = create_server(controller, host=args.host, port=args.port)

    def _handle_sig(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _handle_sig)
    print(f"ProfitMiner {__version__} Web-Dashboard aktiv auf http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBeende ProfitMiner sauber...")
    finally:
        server.shutdown()
        server.server_close()
        controller.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
