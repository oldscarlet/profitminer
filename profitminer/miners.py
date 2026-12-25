"""Miner binary discovery, safe command construction, and process lifecycle management."""

from __future__ import annotations

import collections
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

from .benchmarks import COINS, CoinSpec

MINER_BINARIES: Dict[str, List[str]] = {
    "xmrig": ["xmrig"],
    "rigel": ["rigel"],
    "lolMiner": ["lolMiner", "lolminer"],
    "SRBMiner-MULTI": ["SRBMiner-MULTI", "srbminer-multi"],
    "gminer": ["miner", "gminer"],
}

MINER_ALGO_MAP: Dict[str, Dict[str, str]] = {
    "xmrig": {
        "RandomX": "rx/0",
    },
    "rigel": {
        "KawPow": "kawpow",
        "Autolykos2": "autolykos2",
        "Octopus": "octopus",
        "Etchash": "etchash",
        "Ethash": "ethash",
        "NexaPow": "nexapow",
        "FiroPow": "firopow",
        "EvrProgPow": "evrprogpow",
    },
    "lolMiner": {
        "KawPow": "KAWPOW",
        "Autolykos2": "AUTOLYKOS2",
        "ZelHash": "FLUX",
        "Etchash": "ETCHASH",
        "Ethash": "ETHASH",
        "NexaPow": "NEXA",
    },
    "SRBMiner-MULTI": {
        "KawPow": "kawpow",
        "Autolykos2": "autolykos2",
        "Octopus": "octopus",
        "Etchash": "etchash",
        "Ethash": "ethash",
        "NexaPow": "nexapow",
        "FiroPow": "firopow",
        "EvrProgPow": "evrprogpow",
        "RandomX": "randomx",
    },
    "gminer": {
        "KawPow": "kawpow",
        "Autolykos2": "autolykos2",
        "Octopus": "octopus",
        "ZelHash": "equihash125_4",
        "Etchash": "etchash",
        "Ethash": "ethash",
        "FiroPow": "firopow",
        "EvrProgPow": "evrprogpow",
    },
}

MINER_API_PORTS: Dict[str, int] = {
    "xmrig": 16000,
    "rigel": 16001,
    "lolMiner": 16002,
    "SRBMiner-MULTI": 16003,
    "gminer": 16004,
}

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:/\-+@=]+$")
_ETH_ADDR_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
_BTC_ADDR_RE = re.compile(r"^(bc1[a-zA-HJ-NP-Z0-9]{25,62}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})$")

# Auto-Exchange Stratum pools that convert GPU/CPU PoW directly to BTC or ETH
UNMINEABLE_POOLS: Dict[str, str] = {
    "KawPow": "stratum+tcp://kp.unmineable.com:3333",
    "Autolykos2": "stratum+tcp://autolykos.unmineable.com:3333",
    "Etchash": "stratum+tcp://etchash.unmineable.com:3333",
    "Ethash": "stratum+tcp://ethash.unmineable.com:3333",
    "ZelHash": "stratum+tcp://zelhash.unmineable.com:3333",
    "Octopus": "stratum+tcp://octopus.unmineable.com:3333",
    "NexaPow": "stratum+tcp://nexapow.unmineable.com:3333",
    "FiroPow": "stratum+tcp://firopow.unmineable.com:3333",
    "RandomX": "stratum+tcp://rx.unmineable.com:3333",
}

NICEHASH_BTC_POOLS: Dict[str, str] = {
    "KawPow": "stratum+tcp://kawpow.auto.nicehash.com:9200",
    "Autolykos2": "stratum+tcp://autolykos.auto.nicehash.com:9200",
    "Etchash": "stratum+tcp://etchash.auto.nicehash.com:9200",
    "ZelHash": "stratum+tcp://zelhash.auto.nicehash.com:9200",
    "Octopus": "stratum+tcp://octopus.auto.nicehash.com:9200",
    "NexaPow": "stratum+tcp://nexapow.auto.nicehash.com:9200",
    "RandomX": "stratum+tcp://randomxmonero.auto.nicehash.com:9200",
}

TWOMINERS_BTC_SUPPORTED: set[str] = {"RVN", "ERG", "ETC", "FLUX", "NEOX", "CLORE", "XNA", "FIRO", "ETHW"}


def is_valid_btc_address(address: str) -> bool:
    """Check Bech32 (bc1...) or Base58 (1.../3...) Bitcoin address format."""
    return bool(_BTC_ADDR_RE.match(address.strip()))


def is_valid_eth_address(address: str) -> bool:
    """Check standard 0x + 40 hex char Ethereum address format."""
    return bool(_ETH_ADDR_RE.match(address.strip()))


def resolve_payout_target(
    *,
    coin_symbol: str,
    config: Dict[str, Any],
) -> tuple[str, str, str, bool, str]:
    """Resolve effective (pool_url, pool_user_wallet, payout_label, wallet_valid, error_msg).

    Supports:
    - payout_mode='eth': Auto-exchange via unMineable using ETH:<0x...>.worker
    - payout_mode='btc': Auto-exchange via unMineable (BTC:<addr>), 2Miners BTC, or NiceHash BTC
    - payout_mode='native': Standard per-coin pool & wallet
    """
    spec = COINS[coin_symbol]
    mode = str(config.get("payout_mode", "btc")).lower()
    provider = str(config.get("payout_provider", "unmineable")).lower()
    native_pool = str(config.get("pools", {}).get(coin_symbol, spec.default_pool))
    native_wallet = str(config.get("wallets", {}).get(coin_symbol, "")).strip()

    if mode == "eth":
        eth_addr = str(config.get("eth_wallet", "")).strip()
        pool = UNMINEABLE_POOLS.get(spec.algorithm, UNMINEABLE_POOLS["KawPow"])
        if not eth_addr:
            return pool, "", "ETH Auto-Auszahlung (unMineable)", False, "Bitte ETH-Adresse (0x...) eintragen."
        if not is_valid_eth_address(eth_addr):
            return pool, "", "ETH Auto-Auszahlung (unMineable)", False, "Ungültiges ETH-Adressformat (erwartet: 0x + 40 Hex-Zeichen)."
        return pool, f"ETH:{eth_addr}", "ETH Auto-Auszahlung (unMineable)", True, ""

    if mode == "btc":
        btc_addr = str(config.get("btc_wallet", "")).strip()
        if provider == "nicehash":
            pool = NICEHASH_BTC_POOLS.get(spec.algorithm, NICEHASH_BTC_POOLS["KawPow"])
            label = "BTC Auto-Auszahlung (NiceHash)"
            wallet_user = btc_addr
        elif provider == "2miners" and coin_symbol in TWOMINERS_BTC_SUPPORTED:
            pool = native_pool
            label = "BTC Auto-Auszahlung (2Miners)"
            wallet_user = btc_addr
        else:
            pool = UNMINEABLE_POOLS.get(spec.algorithm, UNMINEABLE_POOLS["KawPow"])
            label = "BTC Auto-Auszahlung (unMineable)"
            wallet_user = f"BTC:{btc_addr}" if btc_addr else ""

        if not btc_addr:
            return pool, "", label, False, "Bitte BTC-Adresse (bc1... / 1... / 3...) eintragen."
        if not is_valid_btc_address(btc_addr):
            return pool, "", label, False, "Ungültiges BTC-Adressformat (erwartet: bc1..., 1... oder 3...)."
        return pool, wallet_user, label, True, ""

    # Native per-coin payout
    if not native_wallet:
        return native_pool, "", f"Direkt ({coin_symbol})", False, f"Bitte {coin_symbol}-Wallet-Adresse eintragen."
    return native_pool, native_wallet, f"Direkt ({coin_symbol})", True, ""


@dataclass
class ActiveMinerStatus:
    """Runtime status of the active mining process (or dry-run simulation)."""

    running: bool
    dry_run: bool
    miner_name: str
    coin_symbol: str
    algorithm: str
    pid: Optional[int]
    started_at: float
    live_hashrate_display: float
    accepted_shares: int
    rejected_shares: int
    command_preview: str


def strip_stratum_scheme(pool_url: str) -> str:
    """Remove stratum+tcp:// or stratum+ssl:// prefix for miners expecting host:port."""
    for prefix in ("stratum+tcp://", "stratum+ssl://", "stratum2+tcp://", "tcp://", "ssl://"):
        if pool_url.lower().startswith(prefix):
            return pool_url[len(prefix) :]
    return pool_url


def validate_mining_token(value: str, field_name: str) -> str:
    """Validate wallet, pool, or worker strings to reject unsafe characters."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} darf nicht leer sein.")
    if not _SAFE_TOKEN_RE.match(cleaned):
        raise ValueError(f"{field_name} enthält unzulässige Zeichen.")
    return cleaned


def discover_installed_miners(bin_dir: str = "./bin") -> Dict[str, Optional[str]]:
    """Locate supported miner binaries in local bin_dir or system PATH."""
    base = Path(bin_dir).expanduser().resolve()
    found: Dict[str, Optional[str]] = {}
    for miner_name, candidates in MINER_BINARIES.items():
        resolved: Optional[str] = None
        for cand in candidates:
            local_path = base / cand
            if local_path.is_file() and os.access(local_path, os.X_OK):
                resolved = str(local_path)
                break
            sys_path = shutil.which(cand)
            if sys_path:
                resolved = sys_path
                break
        found[miner_name] = resolved
    return found


def build_miner_command(
    *,
    miner_name: str,
    binary_path: str,
    coin_symbol: str,
    pool_url: str,
    wallet: str,
    worker_name: str,
) -> List[str]:
    """Construct a safe argument vector for the requested miner and coin."""
    spec: Optional[CoinSpec] = COINS.get(coin_symbol)
    if not spec:
        raise ValueError(f"Unbekannter Coin: {coin_symbol}")

    algo_map = MINER_ALGO_MAP.get(miner_name, {})
    miner_algo = algo_map.get(spec.algorithm)
    if not miner_algo:
        raise ValueError(f"Miner {miner_name} unterstützt Algorithmus {spec.algorithm} nicht.")

    safe_wallet = validate_mining_token(wallet, "Wallet-Adresse")
    safe_pool = validate_mining_token(pool_url, "Pool-URL")
    safe_worker = validate_mining_token(worker_name or "linux-rig-01", "Worker-Name")
    host_port = strip_stratum_scheme(safe_pool)
    api_port = MINER_API_PORTS.get(miner_name, 16000)

    if miner_name == "xmrig":
        return [
            binary_path,
            "-a",
            miner_algo,
            "-o",
            host_port,
            "-u",
            safe_wallet,
            "-p",
            safe_worker,
            "--donate-level=1",
            "--http-enabled",
            "--http-host=127.0.0.1",
            f"--http-port={api_port}",
        ]
    if miner_name == "rigel":
        return [
            binary_path,
            "-a",
            miner_algo,
            "-o",
            safe_pool,
            "-u",
            safe_wallet,
            "-w",
            safe_worker,
            "--api-bind",
            f"127.0.0.1:{api_port}",
        ]
    if miner_name == "lolMiner":
        return [
            binary_path,
            "--algo",
            miner_algo,
            "--pool",
            host_port,
            "--user",
            f"{safe_wallet}.{safe_worker}",
            "--apiport",
            str(api_port),
        ]
    if miner_name == "SRBMiner-MULTI":
        cmd = [
            binary_path,
            "--algorithm",
            miner_algo,
            "--pool",
            host_port,
            "--wallet",
            f"{safe_wallet}.{safe_worker}",
            "--api-enable",
            "--api-port",
            str(api_port),
        ]
        if spec.device_type == "gpu":
            cmd.append("--disable-cpu")
        else:
            cmd.append("--disable-gpu")
        return cmd
    if miner_name == "gminer":
        return [
            binary_path,
            "--algo",
            miner_algo,
            "--server",
            host_port,
            "--user",
            f"{safe_wallet}.{safe_worker}",
            "--api",
            f"127.0.0.1:{api_port}",
        ]

    raise ValueError(f"Nicht unterstützter Miner: {miner_name}")


class MinerProcessManager:
    """Supervises a single active miner subprocess (or dry-run mock) and reads its logs/API."""

    def __init__(self, max_log_lines: int = 200) -> None:
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._logs: Deque[str] = collections.deque(maxlen=max_log_lines)
        self._dry_run: bool = True
        self._miner_name: str = ""
        self._coin_symbol: str = ""
        self._algorithm: str = ""
        self._started_at: float = 0.0
        self._command_preview: str = ""
        self._sim_hashrate: float = 0.0
        self._sim_shares: int = 0
        self._last_share_ts: float = 0.0

    def append_log(self, line: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        with self._lock:
            self._logs.append(f"[{stamp}] {line.rstrip()}")

    def get_logs(self, limit: int = 80) -> List[str]:
        with self._lock:
            return list(self._logs)[-limit:]

    def start(
        self,
        *,
        miner_name: str,
        binary_path: Optional[str],
        coin_symbol: str,
        pool_url: str,
        wallet: str,
        worker_name: str,
        dry_run: bool,
        expected_hashrate_display: float,
    ) -> None:
        with self._lock:
            self.stop()
            spec = COINS[coin_symbol]
            self._dry_run = dry_run
            self._miner_name = miner_name
            self._coin_symbol = coin_symbol
            self._algorithm = spec.algorithm
            self._started_at = time.time()
            self._sim_hashrate = expected_hashrate_display
            self._sim_shares = 0
            self._last_share_ts = time.time()

            if dry_run:
                demo_wallet = wallet or f"DEMO_{coin_symbol}_WALLET"
                cmd = build_miner_command(
                    miner_name=miner_name,
                    binary_path=binary_path or f"./bin/{miner_name}",
                    coin_symbol=coin_symbol,
                    pool_url=pool_url,
                    wallet=demo_wallet,
                    worker_name=worker_name,
                )
                self._command_preview = " ".join(cmd)
                self.append_log(
                    f"[TROCKENLAUF] Starte {miner_name} für {coin_symbol} ({spec.algorithm}) @ {expected_hashrate_display} {spec.unit_label}"
                )
                self.append_log(f"[TROCKENLAUF] Befehl: {self._command_preview}")
                return

            if not binary_path or not Path(binary_path).is_file():
                raise FileNotFoundError(
                    f"Miner-Binary '{miner_name}' wurde nicht gefunden. Bitte ./scripts/install_miners.sh ausführen."
                )

            cmd = build_miner_command(
                miner_name=miner_name,
                binary_path=binary_path,
                coin_symbol=coin_symbol,
                pool_url=pool_url,
                wallet=wallet,
                worker_name=worker_name,
            )
            self._command_preview = " ".join(cmd)
            self.append_log(f"Starte Prozess: {miner_name} ({coin_symbol} / {spec.algorithm})")
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            self._reader_thread = threading.Thread(
                target=self._read_stdout,
                args=(self._proc,),
                daemon=True,
                name=f"miner-log-{miner_name}",
            )
            self._reader_thread.start()

    def _read_stdout(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                clean = line.strip()
                if clean:
                    self.append_log(clean[:300])
        except OSError:
            pass

    def stop(self) -> None:
        with self._lock:
            if self._proc is not None:
                if self._proc.poll() is None:
                    self.append_log(f"Stoppe {self._miner_name} (PID {self._proc.pid})...")
                    try:
                        self._proc.terminate()
                        self._proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self._proc.kill()
                        self._proc.wait(timeout=2)
                    except OSError:
                        pass
                self._proc = None
            elif self._dry_run and self._coin_symbol:
                self.append_log(f"[TROCKENLAUF] {self._miner_name} ({self._coin_symbol}) gestoppt.")
            self._coin_symbol = ""
            self._algorithm = ""
            self._miner_name = ""
            self._started_at = 0.0
            self._command_preview = ""

    def is_running(self) -> bool:
        with self._lock:
            if not self._coin_symbol:
                return False
            if self._dry_run:
                return True
            return self._proc is not None and self._proc.poll() is None

    def get_status(self) -> ActiveMinerStatus:
        with self._lock:
            running = self.is_running()
            if not running:
                return ActiveMinerStatus(
                    running=False,
                    dry_run=self._dry_run,
                    miner_name="",
                    coin_symbol="",
                    algorithm="",
                    pid=None,
                    started_at=0.0,
                    live_hashrate_display=0.0,
                    accepted_shares=0,
                    rejected_shares=0,
                    command_preview="",
                )

            if self._dry_run:
                now = time.time()
                if now - self._last_share_ts >= 18:
                    self._sim_shares += 1
                    self._last_share_ts = now
                return ActiveMinerStatus(
                    running=True,
                    dry_run=True,
                    miner_name=self._miner_name,
                    coin_symbol=self._coin_symbol,
                    algorithm=self._algorithm,
                    pid=None,
                    started_at=self._started_at,
                    live_hashrate_display=self._sim_hashrate,
                    accepted_shares=self._sim_shares,
                    rejected_shares=0,
                    command_preview=self._command_preview,
                )

            miner_name = self._miner_name
            coin_symbol = self._coin_symbol
            algorithm = self._algorithm
            pid = self._proc.pid if self._proc else None
            started_at = self._started_at
            preview = self._command_preview
            fallback_hr = self._sim_hashrate

        hr, acc, rej = self._poll_miner_api(miner_name, coin_symbol, fallback_hr)
        return ActiveMinerStatus(
            running=True,
            dry_run=False,
            miner_name=miner_name,
            coin_symbol=coin_symbol,
            algorithm=algorithm,
            pid=pid,
            started_at=started_at,
            live_hashrate_display=hr,
            accepted_shares=acc,
            rejected_shares=rej,
            command_preview=preview,
        )

    @staticmethod
    def _poll_miner_api(miner_name: str, coin_symbol: str, fallback_hr: float) -> tuple[float, int, int]:
        port = MINER_API_PORTS.get(miner_name)
        spec = COINS.get(coin_symbol)
        if not port or not spec:
            return fallback_hr, 0, 0
        endpoint = "/1/summary" if miner_name == "xmrig" else ("/summary" if miner_name == "lolMiner" else "/")
        url = f"http://127.0.0.1:{port}{endpoint}"
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                data: Dict[str, Any] = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            return fallback_hr, 0, 0

        try:
            if miner_name == "xmrig":
                total_hs = float(data.get("hashrate", {}).get("total", [0])[0] or 0.0)
                results = data.get("results", {})
                return round(total_hs / spec.unit_scale, 2), int(results.get("shares_good", 0)), int(results.get("shares_total", 0) - results.get("shares_good", 0))
            if miner_name == "rigel":
                total_hs = float(data.get("hashrate", {}).get(spec.algorithm.lower(), 0.0) or 0.0)
                sol = data.get("solution_stat", {}).get(spec.algorithm.lower(), {})
                return round(total_hs / spec.unit_scale, 2), int(sol.get("accepted", 0)), int(sol.get("rejected", 0))
            if miner_name == "lolMiner":
                session = data.get("Session", {})
                perf = float(session.get("Performance_Summary", 0.0) or 0.0)
                return round(perf, 2), int(session.get("Accepted", 0)), int(session.get("Submitted", 0) - session.get("Accepted", 0))
        except (TypeError, ValueError, KeyError, IndexError):
            pass
        return fallback_hr, 0, 0
