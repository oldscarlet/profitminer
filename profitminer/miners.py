"""Miner binary discovery, Max-Shares command construction, and process lifecycle management."""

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

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:/\-+@=#]+$")
_ETH_ADDR_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
_BTC_ADDR_RE = re.compile(r"^(bc1[a-zA-HJ-NP-Z0-9]{25,62}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})$")

# Active unMineable Auto-Exchange hosts (verified via api.unminable.com/v4/pool)
UNMINEABLE_HOSTS: Dict[str, str] = {
    "RandomX": "rx.unmineable.com",
    "Octopus": "octopus.unmineable.com",
    "Autolykos2": "autolykos.unmineable.com",
    "Etchash": "etchash.unmineable.com",
    "Ethash": "ethash.unmineable.com",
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


def build_unmineable_url(algorithm: str, share_port_mode: str = "low_diff") -> Optional[str]:
    """Build unMineable Stratum endpoint using Low-Diff (:13333), Standard (:3333), or SSL (:443)."""
    host = UNMINEABLE_HOSTS.get(algorithm)
    if not host:
        return None
    mode = share_port_mode.strip().lower()
    if mode == "ssl_443":
        return f"stratum+ssl://{host}:443"
    if mode == "standard":
        return f"stratum+tcp://{host}:3333"
    # Default: low_diff (:13333) for fastest & most frequent accepted shares
    return f"stratum+tcp://{host}:13333"


def is_valid_btc_address(address: str) -> bool:
    """Check Bech32 (bc1...) or Base58 (1.../3...) Bitcoin address format."""
    return bool(_BTC_ADDR_RE.match(address.strip()))


def is_valid_eth_address(address: str) -> bool:
    """Check standard 0x + 40 hex char Ethereum address format."""
    return bool(_ETH_ADDR_RE.match(address.strip()))


def is_coin_supported_for_payout(coin_symbol: str, config: Dict[str, Any]) -> bool:
    """Check whether the coin's algorithm is supported by the selected auto-exchange payout mode."""
    spec = COINS.get(coin_symbol)
    if not spec:
        return False
    mode = str(config.get("payout_mode", "btc")).lower()
    provider = str(config.get("payout_provider", "unmineable")).lower()
    if mode == "native":
        return True
    if mode == "eth":
        return spec.algorithm in UNMINEABLE_HOSTS
    if mode == "btc":
        if provider == "nicehash":
            return spec.algorithm in NICEHASH_BTC_POOLS
        if provider == "2miners":
            return coin_symbol in TWOMINERS_BTC_SUPPORTED or spec.algorithm in UNMINEABLE_HOSTS
        # unmineable primary + automatic 2Miners Auto-BTC fallback for KawPow/FiroPow/ZelHash
        return (spec.algorithm in UNMINEABLE_HOSTS) or (coin_symbol in TWOMINERS_BTC_SUPPORTED)
    return True


def resolve_payout_target(
    *,
    coin_symbol: str,
    config: Dict[str, Any],
) -> tuple[str, str, str, bool, str]:
    """Resolve effective (pool_url, pool_user_wallet, payout_label, wallet_valid, error_msg)."""
    spec = COINS[coin_symbol]
    mode = str(config.get("payout_mode", "btc")).lower()
    provider = str(config.get("payout_provider", "unmineable")).lower()
    port_mode = str(config.get("share_port_mode", "low_diff")).lower()
    native_pool = str(config.get("pools", {}).get(coin_symbol, spec.default_pool))
    native_wallet = str(config.get("wallets", {}).get(coin_symbol, "")).strip()

    port_badge = "Low-Diff :13333" if port_mode == "low_diff" else ("SSL :443" if port_mode == "ssl_443" else ":3333")

    if mode == "eth":
        eth_addr = str(config.get("eth_wallet", "")).strip()
        pool = build_unmineable_url(spec.algorithm, port_mode) or f"stratum+tcp://rx.unmineable.com:13333"
        label = f"ETH Auto-Auszahlung (unMineable {port_badge})"
        if not eth_addr:
            return pool, "", label, False, "Bitte ETH-Adresse (0x...) eintragen."
        if not is_valid_eth_address(eth_addr):
            return pool, "", label, False, "Ungültiges ETH-Adressformat (erwartet: 0x + 40 Hex-Zeichen)."
        return pool, f"ETH:{eth_addr}", label, True, ""

    if mode == "btc":
        btc_addr = str(config.get("btc_wallet", "")).strip()
        unm_pool = build_unmineable_url(spec.algorithm, port_mode)

        if provider == "nicehash" and spec.algorithm in NICEHASH_BTC_POOLS:
            pool = NICEHASH_BTC_POOLS[spec.algorithm]
            label = "BTC Auto-Auszahlung (NiceHash)"
            wallet_user = btc_addr
        elif (provider == "2miners" or unm_pool is None) and coin_symbol in TWOMINERS_BTC_SUPPORTED:
            pool = native_pool
            label = "BTC Auto-Auszahlung (2Miners)"
            wallet_user = btc_addr
        else:
            pool = unm_pool or "stratum+tcp://rx.unmineable.com:13333"
            label = f"BTC Auto-Auszahlung (unMineable {port_badge})"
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
    total_session_shares: int
    shares_per_minute: float
    current_difficulty: int
    command_preview: str


def strip_stratum_scheme(pool_url: str) -> str:
    """Remove stratum+tcp:// or stratum+ssl:// prefix for miners expecting host:port."""
    for prefix in ("stratum+tcp://", "stratum+ssl://", "stratum2+tcp://", "tcp://", "ssl://"):
        if pool_url.lower().startswith(prefix):
            return pool_url[len(prefix) :]
    return pool_url


def is_tls_pool(pool_url: str) -> bool:
    """Detect whether the pool URL uses SSL/TLS encryption."""
    low = pool_url.lower()
    return low.startswith(("stratum+ssl://", "ssl://")) or low.endswith((":443", ":4444", ":14445"))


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
    performance_mode: str = "max_shares",
    cpu_threads_pct: int = 100,
) -> List[str]:
    """Construct an optimized, safe argument vector for maximum share throughput."""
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
    use_tls = is_tls_pool(safe_pool)
    api_port = MINER_API_PORTS.get(miner_name, 16000)
    turbo = performance_mode.strip().lower() == "max_shares"
    threads_hint = max(25, min(100, int(cpu_threads_pct)))

    if miner_name == "xmrig":
        # unMineable format requires COIN:ADDRESS.WORKER as -u and 'x' as -p
        if ":" in safe_wallet:
            xmrig_user = f"{safe_wallet}.{safe_worker}"
            xmrig_pass = "x"
        else:
            xmrig_user = safe_wallet
            xmrig_pass = safe_worker

        cmd = [
            binary_path,
            "-a",
            miner_algo,
            "-o",
            host_port,
            "-u",
            xmrig_user,
            "-p",
            xmrig_pass,
            "-k",
            "--donate-level=1",
            f"--cpu-max-threads-hint={threads_hint}",
            "--randomx-mode=auto",
            "--randomx-1gb-pages",
            "--huge-pages-jit",
            "--print-time=10",
            "--no-color",
            "--http-enabled",
            "--http-host=127.0.0.1",
            f"--http-port={api_port}",
        ]
        if use_tls:
            cmd.append("--tls")
        if turbo:
            cmd.extend(["--cpu-priority=3", "--cpu-no-yield"])
        else:
            cmd.append("--cpu-priority=2")
        return cmd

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
        cmd = [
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
        if use_tls:
            cmd.extend(["--tls", "on"])
        return cmd
    if miner_name == "SRBMiner-MULTI":
        cmd = [
            binary_path,
            "--algorithm",
            miner_algo,
            "--pool",
            host_port,
            "--wallet",
            f"{safe_wallet}.{safe_worker}",
            "--gpu-Auto-tune",
            "1",
            "--api-enable",
            "--api-port",
            str(api_port),
        ]
        if use_tls:
            cmd.extend(["--tls", "true"])
        if spec.device_type == "gpu":
            cmd.append("--disable-cpu")
        else:
            cmd.extend(["--disable-gpu", "--cpu-threads-intensity", "1"])
        return cmd
    if miner_name == "gminer":
        cmd = [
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
        if use_tls:
            cmd.extend(["--ssl", "1"])
        return cmd

    raise ValueError(f"Nicht unterstützter Miner: {miner_name}")


_STDOUT_SHARE_RE = re.compile(r"accepted\s*\((\d+)/(\d+)\)", re.IGNORECASE)
_STDOUT_DIFF_RE = re.compile(r"diff\s+(\d+)", re.IGNORECASE)
_STDOUT_XMRIG_SPEED_RE = re.compile(r"speed\s+10s/60s/15m\s+([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)
_ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


class MinerProcessManager:
    """Supervises a single active miner subprocess and tracks live shares & hashrate."""

    def __init__(self, max_log_lines: int = 220) -> None:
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
        self._sim_share_interval_s: float = 8.0
        self._last_share_ts: float = 0.0

        # Live stdout-parsed counters (instantaneous fallback + session accumulator)
        self._stdout_accepted: int = 0
        self._stdout_rejected: int = 0
        self._stdout_difficulty: int = 0
        self._stdout_hashrate_display: float = 0.0
        self._session_prior_shares: int = 0
        self._active_run_max_shares: int = 0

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
        performance_mode: str = "max_shares",
        cpu_threads_pct: int = 100,
        share_port_mode: str = "low_diff",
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
            # Low-diff port produces shares much more frequently
            self._sim_share_interval_s = 6.0 if share_port_mode == "low_diff" else 16.0
            self._last_share_ts = time.time()
            self._stdout_accepted = 0
            self._stdout_rejected = 0
            self._stdout_difficulty = 15000 if share_port_mode == "low_diff" else 50000
            self._stdout_hashrate_display = 0.0
            self._active_run_max_shares = 0

            if dry_run:
                demo_wallet = wallet or f"DEMO_{coin_symbol}_WALLET"
                cmd = build_miner_command(
                    miner_name=miner_name,
                    binary_path=binary_path or f"./bin/{miner_name}",
                    coin_symbol=coin_symbol,
                    pool_url=pool_url,
                    wallet=demo_wallet,
                    worker_name=worker_name,
                    performance_mode=performance_mode,
                    cpu_threads_pct=cpu_threads_pct,
                )
                self._command_preview = " ".join(cmd)
                self.append_log(
                    f"[TROCKENLAUF · MAX-SHARES] Starte {miner_name} für {coin_symbol} ({spec.algorithm}) @ {expected_hashrate_display} {spec.unit_label}"
                )
                self.append_log(f"[TROCKENLAUF] Befehl: {self._command_preview}")
                return

            if not binary_path or not Path(binary_path).is_file():
                raise FileNotFoundError(
                    f"Miner-Binary '{miner_name}' wurde nicht gefunden. Bitte im Tab 'Miner-Engines' installieren."
                )

            cmd = build_miner_command(
                miner_name=miner_name,
                binary_path=binary_path,
                coin_symbol=coin_symbol,
                pool_url=pool_url,
                wallet=wallet,
                worker_name=worker_name,
                performance_mode=performance_mode,
                cpu_threads_pct=cpu_threads_pct,
            )
            self._command_preview = " ".join(cmd)
            self.append_log(f"Starte Prozess: {miner_name} ({coin_symbol} / {spec.algorithm} · {performance_mode.upper()})")
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            self._reader_thread = threading.Thread(
                target=self._read_stdout,
                args=(self._proc, spec.unit_scale),
                daemon=True,
                name=f"miner-log-{miner_name}",
            )
            self._reader_thread.start()

    def _parse_stdout_metrics(self, clean_line: str, unit_scale: float) -> None:
        m_share = _STDOUT_SHARE_RE.search(clean_line)
        if m_share:
            acc = int(m_share.group(1))
            rej = int(m_share.group(2))
            m_diff = _STDOUT_DIFF_RE.search(clean_line)
            with self._lock:
                self._stdout_accepted = max(self._stdout_accepted, acc)
                self._stdout_rejected = max(self._stdout_rejected, rej)
                self._active_run_max_shares = max(self._active_run_max_shares, self._stdout_accepted)
                if m_diff:
                    self._stdout_difficulty = int(m_diff.group(1))
            return

        if "share accepted" in clean_line.lower():
            with self._lock:
                self._stdout_accepted += 1
                self._active_run_max_shares = max(self._active_run_max_shares, self._stdout_accepted)
            return

        m_speed = _STDOUT_XMRIG_SPEED_RE.search(clean_line)
        if m_speed and unit_scale > 0:
            try:
                hs = float(m_speed.group(1))
                with self._lock:
                    self._stdout_hashrate_display = round(hs / unit_scale, 2)
            except ValueError:
                pass

    def _read_stdout(self, proc: subprocess.Popen[str], unit_scale: float) -> None:
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                clean = _ANSI_ESCAPE_RE.sub("", line).strip()
                if clean:
                    self._parse_stdout_metrics(clean, unit_scale)
                    self.append_log(clean[:300])
        except OSError:
            pass

    def stop(self) -> None:
        with self._lock:
            self._session_prior_shares += max(self._active_run_max_shares, self._sim_shares)
            self._active_run_max_shares = 0
            self._sim_shares = 0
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

    def relabel_coin(self, coin_symbol: str) -> None:
        """Update active coin label without restarting process when algorithm & pool command match."""
        with self._lock:
            if coin_symbol in COINS:
                self._coin_symbol = coin_symbol
                self._algorithm = COINS[coin_symbol].algorithm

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
                    total_session_shares=self._session_prior_shares,
                    shares_per_minute=0.0,
                    current_difficulty=0,
                    command_preview="",
                )

            now = time.time()
            uptime_min = max((now - self._started_at) / 60.0, 1.0 / 60.0)

            if self._dry_run:
                if now - self._last_share_ts >= self._sim_share_interval_s:
                    self._sim_shares += 1
                    self._last_share_ts = now
                spm = round(self._sim_shares / uptime_min, 2) if self._sim_shares > 0 else 0.0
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
                    total_session_shares=self._session_prior_shares + self._sim_shares,
                    shares_per_minute=spm,
                    current_difficulty=self._stdout_difficulty,
                    command_preview=self._command_preview,
                )

            miner_name = self._miner_name
            coin_symbol = self._coin_symbol
            algorithm = self._algorithm
            pid = self._proc.pid if self._proc else None
            started_at = self._started_at
            preview = self._command_preview
            fallback_hr = self._stdout_hashrate_display or self._sim_hashrate
            stdout_acc = self._stdout_accepted
            stdout_rej = self._stdout_rejected
            diff = self._stdout_difficulty
            prior = self._session_prior_shares

        api_hr, api_acc, api_rej, api_diff = self._poll_miner_api(miner_name, coin_symbol, fallback_hr)
        acc = max(api_acc, stdout_acc)
        rej = max(api_rej, stdout_rej)
        eff_diff = api_diff or diff
        with self._lock:
            self._active_run_max_shares = max(self._active_run_max_shares, acc)
        spm = round(acc / uptime_min, 2) if acc > 0 else 0.0

        return ActiveMinerStatus(
            running=True,
            dry_run=False,
            miner_name=miner_name,
            coin_symbol=coin_symbol,
            algorithm=algorithm,
            pid=pid,
            started_at=started_at,
            live_hashrate_display=api_hr or fallback_hr,
            accepted_shares=acc,
            rejected_shares=rej,
            total_session_shares=prior + acc,
            shares_per_minute=spm,
            current_difficulty=eff_diff,
            command_preview=preview,
        )

    @staticmethod
    def _poll_miner_api(miner_name: str, coin_symbol: str, fallback_hr: float) -> tuple[float, int, int, int]:
        port = MINER_API_PORTS.get(miner_name)
        spec = COINS.get(coin_symbol)
        if not port or not spec:
            return fallback_hr, 0, 0, 0

        endpoints = (
            ["/2/summary", "/1/summary"]
            if miner_name == "xmrig"
            else (["/summary"] if miner_name == "lolMiner" else (["/stat"] if miner_name == "gminer" else ["/"]))
        )
        data: Optional[Dict[str, Any]] = None
        for ep in endpoints:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{ep}", timeout=1.5) as resp:
                    parsed = json.loads(resp.read().decode("utf-8"))
                    if isinstance(parsed, dict):
                        data = parsed
                        break
            except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
                continue

        if not data:
            return fallback_hr, 0, 0, 0

        try:
            if miner_name == "xmrig":
                hr_arr = data.get("hashrate", {}).get("total", [0])
                total_hs = float((hr_arr[0] if hr_arr else 0) or 0.0)
                results = data.get("results", {})
                good = int(results.get("shares_good", 0))
                total = int(results.get("shares_total", good))
                diff = int(results.get("diff_current", 0))
                return round(total_hs / spec.unit_scale, 2), good, max(0, total - good), diff
            if miner_name == "rigel":
                total_hs = float(data.get("hashrate", {}).get(spec.algorithm.lower(), 0.0) or 0.0)
                sol = data.get("solution_stat", {}).get(spec.algorithm.lower(), {})
                return round(total_hs / spec.unit_scale, 2), int(sol.get("accepted", 0)), int(sol.get("rejected", 0)), 0
            if miner_name == "lolMiner":
                session = data.get("Session", {})
                perf = float(session.get("Performance_Summary", 0.0) or 0.0)
                acc = int(session.get("Accepted", 0))
                sub = int(session.get("Submitted", acc))
                return round(perf, 2), acc, max(0, sub - acc), 0
            if miner_name == "SRBMiner-MULTI":
                algos = data.get("algorithms", [])
                if algos and isinstance(algos[0], dict):
                    a0 = algos[0]
                    total_hs = float(a0.get("hashrate", {}).get("1min", 0.0) or 0.0)
                    sh = a0.get("shares", {})
                    return round(total_hs / spec.unit_scale, 2), int(sh.get("accepted", 0)), int(sh.get("rejected", 0)), 0
            if miner_name == "gminer":
                devs = data.get("devices", [])
                total_hs = sum(float(d.get("speed", 0.0) or 0.0) for d in devs if isinstance(d, dict))
                acc = sum(int(d.get("accepted_shares", 0) or 0) for d in devs if isinstance(d, dict))
                rej = sum(int(d.get("rejected_shares", 0) or 0) for d in devs if isinstance(d, dict))
                return round(total_hs / spec.unit_scale, 2), acc, rej, 0
        except (TypeError, ValueError, KeyError, IndexError):
            pass
        return fallback_hr, 0, 0, 0
