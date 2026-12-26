"""Configuration management and SQLite telemetry history storage."""

from __future__ import annotations

import copy
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

from .benchmarks import COINS


DEFAULT_CONFIG: Dict[str, Any] = {
    "worker_name": "linux-rig-01",
    "electricity_eur_per_kwh": 0.0,
    "system_overhead_watts": 0.0,
    "currency": "EUR",
    "dry_run": True,
    "payout_mode": "btc",  # "btc", "eth", or "native"
    "payout_provider": "unmineable",  # "unmineable" (BTC/ETH), "2miners" (BTC), "nicehash" (BTC)
    "btc_wallet": "",
    "eth_wallet": "",
    "share_port_mode": "low_diff",  # "low_diff" (:13333 fast shares), "standard" (:3333), "ssl_443" (TLS :443)
    "performance_mode": "max_shares",  # "max_shares" (100% turbo + keepalive + no-yield) or "balanced"
    "cpu_threads_pct": 100,
    "enable_gpu_mining": True,
    "enable_cpu_mining": True,
    "strategy": "max_profit",  # "max_profit" (auto-switch #1) or "rotate" (cycle enabled coins)
    "rotation_interval_minutes": 60,
    "auto_switch": True,
    "pause_when_unprofitable": False,
    "min_net_profit_eur_day": 0.0,
    "min_switch_margin_pct": 8.0,
    "min_dwell_seconds": 300,
    "max_gpu_temp_c": 80,
    "max_cpu_temp_c": 85,
    "refresh_interval_seconds": 60,
    "manual_gpu_profile": "auto",  # "auto" or a key from GPU_PROFILES
    "manual_gpu_count": 1,
    "miner_bin_dir": "./bin",
    "disabled_coins": [],
    "pinned_coin": "",  # Empty means automatic multi-coin switching/rotation
    "wallets": {symbol: "" for symbol in COINS},
    "pools": {symbol: spec.default_pool for symbol, spec in COINS.items()},
    "pool_fees_pct": {symbol: spec.default_pool_fee_pct for symbol, spec in COINS.items()},
    "custom_benchmarks": {},
}


class ConfigStore:
    """Thread-safe persistent JSON configuration store."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._data: Dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def load(self) -> Dict[str, Any]:
        with self._lock:
            self._data = copy.deepcopy(DEFAULT_CONFIG)
            if self.path.exists():
                try:
                    raw = json.loads(self.path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        self._deep_merge(self._data, raw)
                except (OSError, json.JSONDecodeError):
                    pass
            return copy.deepcopy(self._data)

    def get(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    def update(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            sanitized = self._sanitize_patch(patch)
            self._deep_merge(self._data, sanitized)
            self.save()
            return copy.deepcopy(self._data)

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.path.with_suffix(".tmp")
            tmp_path.write_text(
                json.dumps(self._data, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            tmp_path.replace(self.path)

    @staticmethod
    def _deep_merge(base: Dict[str, Any], patch: Dict[str, Any]) -> None:
        for key, value in patch.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                ConfigStore._deep_merge(base[key], value)
            else:
                base[key] = value

    @staticmethod
    def _sanitize_patch(patch: Dict[str, Any]) -> Dict[str, Any]:
        cleaned: Dict[str, Any] = {}
        numeric_bounds = {
            "electricity_eur_per_kwh": (0.0, 5.0),
            "system_overhead_watts": (0.0, 1000.0),
            "rotation_interval_minutes": (1, 1440),
            "min_net_profit_eur_day": (-100.0, 1000.0),
            "min_switch_margin_pct": (0.0, 100.0),
            "min_dwell_seconds": (10, 86400),
            "max_gpu_temp_c": (45, 95),
            "max_cpu_temp_c": (50, 100),
            "refresh_interval_seconds": (15, 3600),
            "manual_gpu_count": (1, 16),
            "cpu_threads_pct": (25, 100),
        }
        bool_keys = {
            "dry_run",
            "enable_gpu_mining",
            "enable_cpu_mining",
            "auto_switch",
            "pause_when_unprofitable",
        }
        str_keys = {
            "worker_name",
            "currency",
            "manual_gpu_profile",
            "miner_bin_dir",
            "pinned_coin",
            "btc_wallet",
            "eth_wallet",
        }

        for key, value in patch.items():
            if key == "strategy" and isinstance(value, str):
                if value in ("max_profit", "rotate"):
                    cleaned[key] = value
            elif key == "payout_mode" and isinstance(value, str):
                if value.lower() in ("btc", "eth", "native"):
                    cleaned[key] = value.lower()
            elif key == "payout_provider" and isinstance(value, str):
                if value.lower() in ("unmineable", "2miners", "nicehash"):
                    cleaned[key] = value.lower()
            elif key == "share_port_mode" and isinstance(value, str):
                if value.lower() in ("low_diff", "standard", "ssl_443"):
                    cleaned[key] = value.lower()
            elif key == "performance_mode" and isinstance(value, str):
                if value.lower() in ("max_shares", "balanced"):
                    cleaned[key] = value.lower()
            elif key in numeric_bounds:
                low, high = numeric_bounds[key]
                try:
                    num = float(value)
                    if key in (
                        "rotation_interval_minutes",
                        "min_dwell_seconds",
                        "max_gpu_temp_c",
                        "max_cpu_temp_c",
                        "refresh_interval_seconds",
                        "manual_gpu_count",
                        "cpu_threads_pct",
                    ):
                        num = int(round(num))
                    cleaned[key] = max(low, min(high, num))
                except (TypeError, ValueError):
                    continue
            elif key in bool_keys:
                cleaned[key] = bool(value)
            elif key in str_keys and isinstance(value, str):
                cleaned[key] = value.strip()[:120]
            elif key == "disabled_coins" and isinstance(value, list):
                cleaned[key] = [str(c).upper() for c in value if str(c).upper() in COINS]
            elif key in ("wallets", "pools") and isinstance(value, dict):
                cleaned[key] = {
                    str(k).upper(): str(v).strip()[:256]
                    for k, v in value.items()
                    if str(k).upper() in COINS
                }
            elif key == "pool_fees_pct" and isinstance(value, dict):
                fees: Dict[str, float] = {}
                for k, v in value.items():
                    sym = str(k).upper()
                    if sym in COINS:
                        try:
                            fees[sym] = max(0.0, min(20.0, float(v)))
                        except (TypeError, ValueError):
                            pass
                cleaned[key] = fees
            elif key == "custom_benchmarks" and isinstance(value, dict):
                benches: Dict[str, Dict[str, float]] = {}
                for algo, entry in value.items():
                    if isinstance(entry, dict):
                        try:
                            hr = max(0.0, float(entry.get("hashrate_display", 0)))
                            pw = max(0.0, float(entry.get("power_watts", 0)))
                            benches[str(algo)] = {"hashrate_display": hr, "power_watts": pw}
                        except (TypeError, ValueError):
                            pass
                cleaned[key] = benches
        return cleaned


class TelemetryDB:
    """SQLite database for profitability history and switch events."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    state TEXT NOT NULL,
                    active_coin TEXT NOT NULL,
                    algorithm TEXT NOT NULL,
                    hashrate_display REAL NOT NULL,
                    unit_label TEXT NOT NULL,
                    power_watts REAL NOT NULL,
                    gross_eur_day REAL NOT NULL,
                    power_eur_day REAL NOT NULL,
                    net_eur_day REAL NOT NULL,
                    max_temp_c REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_snapshots_ts ON snapshots(ts);

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    level TEXT NOT NULL,
                    category TEXT NOT NULL,
                    message TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
                """
            )

    def record_snapshot(
        self,
        *,
        state: str,
        active_coin: str,
        algorithm: str,
        hashrate_display: float,
        unit_label: str,
        power_watts: float,
        gross_eur_day: float,
        power_eur_day: float,
        net_eur_day: float,
        max_temp_c: float,
        ts: float | None = None,
    ) -> None:
        now = ts if ts is not None else time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO snapshots (
                    ts, state, active_coin, algorithm, hashrate_display, unit_label,
                    power_watts, gross_eur_day, power_eur_day, net_eur_day, max_temp_c
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    state,
                    active_coin,
                    algorithm,
                    hashrate_display,
                    unit_label,
                    power_watts,
                    gross_eur_day,
                    power_eur_day,
                    net_eur_day,
                    max_temp_c,
                ),
            )
            # Keep last 7 days of telemetry (~10,000 rows max)
            cutoff = now - 7 * 86400
            conn.execute("DELETE FROM snapshots WHERE ts < ?", (cutoff,))

    def record_event(self, level: str, category: str, message: str, ts: float | None = None) -> None:
        now = ts if ts is not None else time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO events (ts, level, category, message) VALUES (?, ?, ?, ?)",
                (now, level, category, message),
            )
            conn.execute(
                "DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 500)"
            )

    def get_snapshots(self, limit: int = 120) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM snapshots ORDER BY ts DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def get_events(self, limit: int = 60) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY ts DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]
