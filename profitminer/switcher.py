"""Autonomous profit-switching controller with electricity and thermal guards."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .balances import WalletBalanceProvider
from .benchmarks import COINS, GPU_PROFILES
from .hardware import HardwareSnapshot, collect_hardware_snapshot
from .miners import (
    ActiveMinerStatus,
    MinerProcessManager,
    build_miner_command,
    discover_installed_miners,
    is_coin_supported_for_payout,
    resolve_payout_target,
)
from .profitability import CoinProfitability, MarketDataProvider, rank_coins
from .storage import ConfigStore, TelemetryDB


@dataclass
class SwitchDecision:
    """Result of one profit-switching evaluation cycle."""

    target_state: str  # RUNNING, PAUSED_UNPROFITABLE, PAUSED_THERMAL, WAITING_SETUP, STOPPED
    target_coin: Optional[CoinProfitability]
    reason: str
    switched: bool = False


def evaluate_switch_decision(
    *,
    ranked_coins: List[CoinProfitability],
    config: Dict[str, Any],
    hw: HardwareSnapshot,
    current_coin_symbol: str,
    last_switch_ts: float,
    was_thermal_paused: bool,
    installed_miners: Dict[str, Optional[str]],
    now: Optional[float] = None,
    force_rotate: bool = False,
) -> SwitchDecision:
    """Pure decision function for selecting the optimal mining state & coin."""
    ts = now if now is not None else time.time()
    enable_gpu = bool(config.get("enable_gpu_mining", True))
    enable_cpu = bool(config.get("enable_cpu_mining", False))
    pinned_coin = str(config.get("pinned_coin", "")).upper().strip()
    strategy = str(config.get("strategy", "max_profit"))
    max_gpu_temp = float(config.get("max_gpu_temp_c", 80))
    max_cpu_temp = float(config.get("max_cpu_temp_c", 85))
    dry_run = bool(config.get("dry_run", True))

    # 1. Thermal protection with 8°C cooldown hysteresis
    gpu_limit = (max_gpu_temp - 8.0) if was_thermal_paused else max_gpu_temp
    cpu_limit = (max_cpu_temp - 8.0) if was_thermal_paused else max_cpu_temp
    if enable_gpu and hw.max_gpu_temp_c >= gpu_limit and hw.max_gpu_temp_c > 0:
        return SwitchDecision(
            target_state="PAUSED_THERMAL",
            target_coin=None,
            reason=f"GPU-Überhitzungsschutz aktiv ({hw.max_gpu_temp_c:.1f}°C ≥ {gpu_limit:.0f}°C).",
        )
    if enable_cpu and hw.cpu.temperature_c >= cpu_limit and hw.cpu.temperature_c > 0:
        return SwitchDecision(
            target_state="PAUSED_THERMAL",
            target_coin=None,
            reason=f"CPU-Überhitzungsschutz aktiv ({hw.cpu.temperature_c:.1f}°C ≥ {cpu_limit:.0f}°C).",
        )

    # 2. Filter eligible coins by enabled device types and auto-exchange pool support
    eligible = [
        c
        for c in ranked_coins
        if not c.disabled
        and c.hashrate_display > 0
        and ((c.device_type == "gpu" and enable_gpu) or (c.device_type == "cpu" and enable_cpu))
        and (dry_run or is_coin_supported_for_payout(c.symbol, config))
    ]
    if not eligible:
        return SwitchDecision(
            target_state="WAITING_SETUP",
            target_coin=None,
            reason="Keine geeignete GPU/CPU-Konfiguration oder keine aktivierten Coins verfügbar.",
        )

    # 3. Pick target coin according to pin, rotation, or max-profit strategy
    chosen = eligible[0]
    switched = False

    if pinned_coin:
        matched = next((c for c in eligible if c.symbol == pinned_coin), None)
        if matched:
            chosen = matched
        switched = current_coin_symbol != chosen.symbol
    elif strategy == "rotate" and len(eligible) > 1:
        rot_seconds = max(60.0, float(config.get("rotation_interval_minutes", 60)) * 60.0)
        symbols = [c.symbol for c in eligible]
        if not current_coin_symbol or current_coin_symbol not in symbols:
            chosen = eligible[0]
            switched = True
        else:
            idx = symbols.index(current_coin_symbol)
            elapsed = ts - last_switch_ts
            if force_rotate or elapsed >= rot_seconds:
                chosen = eligible[(idx + 1) % len(eligible)]
                switched = True
            else:
                chosen = eligible[idx]
    else:
        best = eligible[0]
        chosen = best
        if current_coin_symbol and current_coin_symbol != best.symbol:
            current_prof = next((c for c in eligible if c.symbol == current_coin_symbol), None)
            if current_prof is not None and bool(config.get("auto_switch", True)):
                min_dwell = float(config.get("min_dwell_seconds", 300))
                margin_pct = float(config.get("min_switch_margin_pct", 5.0))
                elapsed = ts - last_switch_ts
                baseline = max(abs(current_prof.net_eur_day), 0.05)
                required_gain = baseline * (margin_pct / 100.0)
                actual_gain = best.net_eur_day - current_prof.net_eur_day

                if elapsed < min_dwell or actual_gain < required_gain:
                    chosen = current_prof
                else:
                    switched = True
            elif current_prof is not None and not bool(config.get("auto_switch", True)):
                chosen = current_prof
        elif current_coin_symbol != best.symbol:
            switched = True

    # 4. Optional electricity profit-guard (off by default)
    pause_unprof = bool(config.get("pause_when_unprofitable", False))
    min_net = float(config.get("min_net_profit_eur_day", 0.0))
    if pause_unprof and chosen.net_eur_day < min_net:
        return SwitchDecision(
            target_state="PAUSED_UNPROFITABLE",
            target_coin=chosen,
            reason=(
                f"Stromkosten-Schutz: {chosen.symbol} liegt bei "
                f"{chosen.net_eur_day:+.2f} €/Tag (Limit: {min_net:+.2f} €/Tag)."
            ),
        )

    # 5. Resolve BTC/ETH/native payout target & validate in live mode
    _pool_url, _wallet_user, payout_label, wallet_valid, wallet_err = resolve_payout_target(
        coin_symbol=chosen.symbol,
        config=config,
    )
    if not dry_run:
        if not wallet_valid:
            return SwitchDecision(
                target_state="WAITING_SETUP",
                target_coin=chosen,
                reason=f"Live-Modus ({payout_label}): {wallet_err}",
            )
        if not installed_miners.get(chosen.recommended_miner):
            return SwitchDecision(
                target_state="WAITING_SETUP",
                target_coin=chosen,
                reason=(
                    f"Live-Modus: Miner-Engine '{chosen.recommended_miner}' nicht installiert. "
                    "Bitte ./scripts/install_miners.sh auf deinem Linux-PC ausführen."
                ),
            )

    mode_label = "Multi-Coin-Rotation" if strategy == "rotate" and not pinned_coin else "Auto-Profit-Switch"
    if switched:
        action = (
            f"{mode_label} auf {chosen.symbol} ({chosen.algorithm}) via {chosen.recommended_miner} · "
            f"{payout_label} · {chosen.net_eur_day:.2f} €/Tag."
        )
    else:
        action = (
            f"Aktiv auf {chosen.symbol} ({chosen.algorithm}) via {chosen.recommended_miner} · "
            f"{payout_label} · {chosen.net_eur_day:.2f} €/Tag."
        )
    return SwitchDecision(
        target_state="RUNNING",
        target_coin=chosen,
        reason=action,
        switched=switched,
    )


class ProfitMiningController:
    """Background daemon coordinating hardware polling, market feeds, and miner switching."""

    def __init__(
        self,
        config_store: ConfigStore,
        telemetry_db: TelemetryDB,
        market_provider: Optional[MarketDataProvider] = None,
        miner_manager: Optional[MinerProcessManager] = None,
        balance_provider: Optional[WalletBalanceProvider] = None,
    ) -> None:
        self.config_store = config_store
        self.telemetry_db = telemetry_db
        self.market_provider = market_provider or MarketDataProvider()
        self.miner_manager = miner_manager or MinerProcessManager()
        self.balance_provider = balance_provider or WalletBalanceProvider()

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._enabled: bool = False
        self._state: str = "STOPPED"
        self._status_reason: str = "Mining gestoppt. Klicke auf 'Starten', um den Profit-Switcher zu aktivieren."
        self._last_switch_ts: float = 0.0
        self._last_eval_ts: float = 0.0
        self._last_snapshot_ts: float = 0.0

        self._hw: HardwareSnapshot = collect_hardware_snapshot()
        self._ranked: List[CoinProfitability] = []
        self._installed_miners: Dict[str, Optional[str]] = {}
        self._active_coin_prof: Optional[CoinProfitability] = None
        self._installing_miners: bool = False
        self._wallet_backup_dir: Optional[Any] = None

        self.refresh_state(force_market=False)

    def refresh_balances(self) -> Dict[str, Any]:
        """Force an immediate synchronous live check of BTC & ETH wallet and pool balances."""
        cfg = self.config_store.get()
        self.balance_provider.get_balances(
            btc_wallet=str(cfg.get("btc_wallet", "")),
            eth_wallet=str(cfg.get("eth_wallet", "")),
            payout_provider=str(cfg.get("payout_provider", "unmineable")),
            btc_price_eur=self.market_provider.btc_price_eur,
            eth_price_eur=self.market_provider.eth_price_eur,
            force_refresh=True,
            blocking=True,
        )
        return self.get_dashboard_payload()

    def generate_local_wallets(self, default_payout: str = "btc") -> Dict[str, Any]:
        """Generate fresh BTC & ETH wallets locally; private keys stay in chmod-600 backup file."""
        from pathlib import Path
        from .walletgen import create_and_configure_local_wallets

        bdir = Path(self._wallet_backup_dir) if self._wallet_backup_dir else None
        wallets, backup_file = create_and_configure_local_wallets(
            config_path=self.config_store.path,
            backup_dir=bdir,
            default_payout=default_payout,
        )
        self.config_store.load()
        msg = (
            f"Neue BTC- & ETH-Wallets lokal erstellt. Geheimes Schlüssel-Backup gespeichert unter: {backup_file}"
        )
        self.miner_manager.append_log(f"[WALLET] {msg}")
        self.telemetry_db.record_event("info", "wallet", msg)
        if self._enabled:
            self.evaluate_cycle(force_market=False)
        else:
            self.refresh_state(force_market=False)
        payload = self.get_dashboard_payload()
        payload["wallet_backup_path"] = str(backup_file)
        return payload

    def install_miners_async(self, target: str = "all") -> Dict[str, Any]:
        """Run scripts/install_miners.sh asynchronously on the local host and stream output to logs."""
        import subprocess
        from pathlib import Path

        allowed = {
            "all": "all",
            "xmrig": "xmrig",
            "lolminer": "lolminer",
            "rigel": "rigel",
            "srbminer": "srbminer",
            "srbminer-multi": "srbminer",
            "gminer": "gminer",
        }
        clean_target = allowed.get(target.strip().lower(), "")
        if not clean_target:
            raise ValueError(f"Unbekanntes Miner-Ziel: {target}")

        script_path = Path(__file__).resolve().parent.parent / "scripts" / "install_miners.sh"
        if not script_path.is_file():
            raise FileNotFoundError(f"Installer-Skript nicht gefunden: {script_path}")

        with self._lock:
            if self._installing_miners:
                return self.get_dashboard_payload()
            self._installing_miners = True

        self.miner_manager.append_log(f"[SETUP] Starte Miner-Installation ({clean_target})...")
        self.telemetry_db.record_event("info", "setup", f"Miner-Installation gestartet ({clean_target}).")

        def _worker() -> None:
            rc = 1
            try:
                proc = subprocess.Popen(
                    ["bash", str(script_path), clean_target],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                assert proc.stdout is not None
                for line in proc.stdout:
                    stripped = line.strip()
                    if stripped:
                        self.miner_manager.append_log(f"[SETUP] {stripped[:280]}")
                rc = proc.wait()
            except OSError as exc:
                self.miner_manager.append_log(f"[SETUP] Fehler: {exc}")
            finally:
                with self._lock:
                    self._installing_miners = False
                self.refresh_state(force_market=False)
                if rc == 0:
                    self.telemetry_db.record_event("info", "setup", f"Miner-Installation ({clean_target}) abgeschlossen.")
                else:
                    self.telemetry_db.record_event("warn", "setup", f"Miner-Installation ({clean_target}) beendet (Code {rc}).")

        threading.Thread(target=_worker, daemon=True, name="miner-installer").start()
        return self.get_dashboard_payload()

    def start_background_loop(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="profitminer-loop")
        self._thread.start()

    def shutdown(self) -> None:
        self._stop_event.set()
        self.stop_mining()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)

    def start_mining(self) -> Dict[str, Any]:
        with self._lock:
            self._enabled = True
            self.telemetry_db.record_event("info", "control", "Profit-Switcher gestartet.")
        self.evaluate_cycle(force_market=False)
        return self.get_dashboard_payload()

    def stop_mining(self) -> Dict[str, Any]:
        with self._lock:
            self._enabled = False
            self._state = "STOPPED"
            self._status_reason = "Mining manuell gestoppt."
            self._active_coin_prof = None
            self.miner_manager.stop()
            self.telemetry_db.record_event("info", "control", "Mining manuell gestoppt.")
        return self.get_dashboard_payload()

    def refresh_state(self, force_market: bool = False) -> None:
        cfg = self.config_store.get()
        hw = collect_hardware_snapshot(
            manual_gpu_profile=str(cfg.get("manual_gpu_profile", "auto")),
            manual_gpu_count=int(cfg.get("manual_gpu_count", 1)),
        )
        installed = discover_installed_miners(str(cfg.get("miner_bin_dir", "./bin")))
        market_map = self.market_provider.get_market_data(force_refresh=force_market)
        ranked = rank_coins(
            hw=hw,
            config=cfg,
            market_map=market_map,
            eur_per_usd=self.market_provider.eur_per_usd,
            installed_miners=installed,
        )
        with self._lock:
            self._hw = hw
            self._installed_miners = installed
            self._ranked = ranked
            self._last_eval_ts = time.time()

    def rotate_next_coin(self) -> Dict[str, Any]:
        with self._lock:
            self.config_store.update({"strategy": "rotate", "pinned_coin": ""})
            if not self._enabled:
                self._enabled = True
        self.evaluate_cycle(force_market=False, force_rotate=True)
        return self.get_dashboard_payload()

    def evaluate_cycle(self, force_market: bool = False, force_rotate: bool = False) -> None:
        self.refresh_state(force_market=force_market)
        cfg = self.config_store.get()

        with self._lock:
            if not self._enabled:
                return

            miner_status = self.miner_manager.get_status()
            current_symbol = miner_status.coin_symbol if miner_status.running else ""
            was_thermal = self._state == "PAUSED_THERMAL"

            decision = evaluate_switch_decision(
                ranked_coins=self._ranked,
                config=cfg,
                hw=self._hw,
                current_coin_symbol=current_symbol,
                last_switch_ts=self._last_switch_ts,
                was_thermal_paused=was_thermal,
                installed_miners=self._installed_miners,
                force_rotate=force_rotate,
            )

            prev_state = self._state
            self._state = decision.target_state
            self._status_reason = decision.reason

            if decision.target_state != "RUNNING":
                if miner_status.running:
                    self.miner_manager.stop()
                self._active_coin_prof = None
                if prev_state != decision.target_state:
                    lvl = "warn" if decision.target_state.startswith("PAUSED") else "error"
                    self.telemetry_db.record_event(lvl, "guard", decision.reason)
            else:
                target = decision.target_coin
                assert target is not None
                self._active_coin_prof = target
                is_dry = bool(cfg.get("dry_run", True))
                perf_mode = str(cfg.get("performance_mode", "max_shares"))
                threads_pct = int(cfg.get("cpu_threads_pct", 100))
                port_mode = str(cfg.get("share_port_mode", "low_diff"))
                worker = str(cfg.get("worker_name", "linux-rig-01"))
                bin_path = self._installed_miners.get(target.recommended_miner)

                try:
                    resolved_pool, resolved_wallet, _label, _valid, _err = resolve_payout_target(
                        coin_symbol=target.symbol,
                        config=cfg,
                    )
                    if is_dry and not resolved_wallet:
                        pmode = str(cfg.get("payout_mode", "btc")).upper()
                        resolved_wallet = (
                            f"{pmode}:DEMO_{pmode}_WALLET"
                            if pmode in ("BTC", "ETH")
                            else f"DEMO_{target.symbol}_WALLET"
                        )
                    expected_cmd = " ".join(
                        build_miner_command(
                            miner_name=target.recommended_miner,
                            binary_path=bin_path or f"./bin/{target.recommended_miner}",
                            coin_symbol=target.symbol,
                            pool_url=resolved_pool,
                            wallet=resolved_wallet,
                            worker_name=worker,
                            performance_mode=perf_mode,
                            cpu_threads_pct=threads_pct,
                        )
                    )
                    same_process = (
                        miner_status.running
                        and miner_status.miner_name == target.recommended_miner
                        and miner_status.dry_run == is_dry
                        and miner_status.command_preview == expected_cmd
                    )
                    if same_process:
                        if miner_status.coin_symbol != target.symbol:
                            self.miner_manager.relabel_coin(target.symbol)
                            self._last_switch_ts = time.time()
                    else:
                        self.miner_manager.start(
                            miner_name=target.recommended_miner,
                            binary_path=bin_path,
                            coin_symbol=target.symbol,
                            pool_url=resolved_pool,
                            wallet=resolved_wallet,
                            worker_name=worker,
                            dry_run=is_dry,
                            expected_hashrate_display=target.hashrate_display,
                            performance_mode=perf_mode,
                            cpu_threads_pct=threads_pct,
                            share_port_mode=port_mode,
                        )
                        self._last_switch_ts = time.time()
                        self.telemetry_db.record_event("info", "switch", decision.reason)
                except (OSError, ValueError) as exc:
                    self._state = "WAITING_SETUP"
                    self._status_reason = f"Startfehler: {exc}"
                    self._active_coin_prof = None
                    self.telemetry_db.record_event("error", "miner", self._status_reason)

            # Record telemetry snapshot every 30s or on state transition
            now = time.time()
            if (now - self._last_snapshot_ts >= 30.0) or (prev_state != self._state):
                self._record_current_snapshot(now)
                self._last_snapshot_ts = now

    def _record_current_snapshot(self, now: float) -> None:
        prof = self._active_coin_prof
        miner_status = self.miner_manager.get_status()
        if prof and self._state == "RUNNING":
            hr = miner_status.live_hashrate_display or prof.hashrate_display
            self.telemetry_db.record_snapshot(
                state=self._state,
                active_coin=prof.symbol,
                algorithm=prof.algorithm,
                hashrate_display=hr,
                unit_label=prof.unit_label,
                power_watts=prof.power_watts,
                gross_eur_day=prof.gross_eur_day,
                power_eur_day=prof.power_eur_day,
                net_eur_day=prof.net_eur_day,
                max_temp_c=max(self._hw.max_gpu_temp_c, self._hw.cpu.temperature_c),
                ts=now,
            )
        else:
            self.telemetry_db.record_snapshot(
                state=self._state,
                active_coin="-",
                algorithm="-",
                hashrate_display=0.0,
                unit_label="-",
                power_watts=0.0,
                gross_eur_day=0.0,
                power_eur_day=0.0,
                net_eur_day=0.0,
                max_temp_c=max(self._hw.max_gpu_temp_c, self._hw.cpu.temperature_c),
                ts=now,
            )

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            cfg = self.config_store.get()
            interval = max(10, int(cfg.get("refresh_interval_seconds", 60)))
            try:
                if self._enabled:
                    self.evaluate_cycle(force_market=False)
                else:
                    self.refresh_state(force_market=False)
            except Exception as exc:  # pragma: no cover
                self.telemetry_db.record_event("error", "system", f"Loop-Fehler: {exc}")
            self._stop_event.wait(timeout=min(interval, 15))

    def get_dashboard_payload(self) -> Dict[str, Any]:
        with self._lock:
            cfg = self.config_store.get()
            miner: ActiveMinerStatus = self.miner_manager.get_status()
            active = self._active_coin_prof

            # Enrich simulated GPU telemetry when running in dry-run with a selected profile
            hw_dict = self._hw.to_dict()
            if active and self._state == "RUNNING" and hw_dict["gpus"]:
                gpu_count = len(hw_dict["gpus"])
                per_gpu_w = round(active.device_power_watts / max(1, gpu_count), 1)
                for gpu in hw_dict["gpus"]:
                    if gpu.get("simulated"):
                        gpu["power_watts"] = per_gpu_w
                        gpu["utilization_pct"] = 99.0
                        gpu["temperature_c"] = 66.0
                        gpu["fan_pct"] = 58.0
                hw_dict["total_gpu_power_watts"] = round(sum(g["power_watts"] for g in hw_dict["gpus"]), 1)
                hw_dict["max_gpu_temp_c"] = max(g["temperature_c"] for g in hw_dict["gpus"])

            best_coin = self._ranked[0].to_dict() if self._ranked else None
            focus_sym = active.symbol if active else (self._ranked[0].symbol if self._ranked else "RVN")
            p_pool, _p_user, p_label, p_valid, p_err = resolve_payout_target(coin_symbol=focus_sym, config=cfg)
            balances = self.balance_provider.get_balances(
                btc_wallet=str(cfg.get("btc_wallet", "")),
                eth_wallet=str(cfg.get("eth_wallet", "")),
                payout_provider=str(cfg.get("payout_provider", "unmineable")),
                btc_price_eur=self.market_provider.btc_price_eur,
                eth_price_eur=self.market_provider.eth_price_eur,
                force_refresh=False,
                blocking=False,
            )
            return {
                "enabled": self._enabled,
                "state": self._state,
                "reason": self._status_reason,
                "dry_run": bool(cfg.get("dry_run", True)),
                "payout": {
                    "mode": str(cfg.get("payout_mode", "btc")),
                    "provider": str(cfg.get("payout_provider", "unmineable")),
                    "label": p_label,
                    "pool_url": p_pool,
                    "wallet_valid": p_valid,
                    "error": p_err,
                },
                "balances": balances,
                "last_eval_ts": self._last_eval_ts,
                "active_coin": active.to_dict() if active else None,
                "best_coin": best_coin,
                "miner": {
                    "running": miner.running,
                    "dry_run": miner.dry_run,
                    "miner_name": miner.miner_name,
                    "coin_symbol": miner.coin_symbol,
                    "algorithm": miner.algorithm,
                    "pid": miner.pid,
                    "uptime_seconds": int(time.time() - miner.started_at) if miner.running and miner.started_at else 0,
                    "live_hashrate_display": miner.live_hashrate_display,
                    "accepted_shares": miner.accepted_shares,
                    "rejected_shares": miner.rejected_shares,
                    "total_session_shares": miner.total_session_shares,
                    "shares_per_minute": miner.shares_per_minute,
                    "current_difficulty": miner.current_difficulty,
                    "share_port_mode": str(cfg.get("share_port_mode", "low_diff")),
                    "performance_mode": str(cfg.get("performance_mode", "max_shares")),
                    "cpu_threads_pct": int(cfg.get("cpu_threads_pct", 100)),
                    "command_preview": miner.command_preview,
                },
                "hardware": hw_dict,
                "market": self.market_provider.status_summary,
                "installed_miners": dict(self._installed_miners),
                "installing_miners": self._installing_miners,
                "coins": [c.to_dict() for c in self._ranked],
                "gpu_profiles": [
                    {"id": p.id, "name": p.name, "vendor": p.vendor, "vram_gb": p.vram_gb}
                    for p in GPU_PROFILES.values()
                ],
                "config": cfg,
                "logs": self.miner_manager.get_logs(limit=60),
                "events": self.telemetry_db.get_events(limit=30),
                "history": self.telemetry_db.get_snapshots(limit=96),
                "supported_coins": list(COINS.keys()),
            }
