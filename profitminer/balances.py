"""Live On-Chain (Bitcoin & Ethereum) and Mining-Pool unpaid balance provider.

Fetches real-time balances without requiring any API keys:
- BTC On-Chain: mempool.space REST API (fallback: blockstream.info)
- ETH On-Chain: Public Ethereum JSON-RPC eth_getBalance (publicnode.com / llamarpc.com)
- Mining Pool Unpaid Balance: unMineable v4 API (BTC & ETH) and NiceHash External API (BTC)
"""

from __future__ import annotations

import concurrent.futures
import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Tuple

from .miners import is_valid_btc_address, is_valid_eth_address

USER_AGENT = "ProfitMiner/1.0 (Linux Multi-Coin Wallet Balance Tracker)"


def _http_get_json(url: str, timeout: float = 5.0) -> Any:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_post_json(url: str, payload: Dict[str, Any], timeout: float = 5.0) -> Any:
    raw = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=raw,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_btc_onchain_balance(address: str, timeout: float = 5.0) -> Tuple[float, float, int, str]:
    """Return (confirmed_btc, pending_btc, tx_count, error_msg) for a Bitcoin address."""
    endpoints = [
        f"https://mempool.space/api/address/{address}",
        f"https://blockstream.info/api/address/{address}",
    ]
    last_err = ""
    for url in endpoints:
        try:
            data = _http_get_json(url, timeout=timeout)
            chain = data.get("chain_stats", {})
            mempool = data.get("mempool_stats", {})
            confirmed_sats = int(chain.get("funded_txo_sum", 0)) - int(chain.get("spent_txo_sum", 0))
            pending_sats = int(mempool.get("funded_txo_sum", 0)) - int(mempool.get("spent_txo_sum", 0))
            tx_count = int(chain.get("tx_count", 0)) + int(mempool.get("tx_count", 0))
            return max(0.0, confirmed_sats / 1e8), pending_sats / 1e8, tx_count, ""
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as exc:
            last_err = str(exc)
    return 0.0, 0.0, 0, last_err


def fetch_eth_onchain_balance(address: str, timeout: float = 5.0) -> Tuple[float, str]:
    """Return (confirmed_eth, error_msg) for an Ethereum 0x address via JSON-RPC."""
    rpc_urls = [
        "https://ethereum-rpc.publicnode.com",
        "https://eth.llamarpc.com",
    ]
    rpc_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "eth_getBalance",
        "params": [address, "latest"],
    }
    last_err = ""
    for url in rpc_urls:
        try:
            data = _http_post_json(url, rpc_body, timeout=timeout)
            hex_wei = data.get("result")
            if isinstance(hex_wei, str) and hex_wei.startswith("0x"):
                wei = int(hex_wei, 16)
                return wei / 1e18, ""
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as exc:
            last_err = str(exc)
    return 0.0, last_err


def fetch_unmineable_balance(address: str, coin: str, timeout: float = 5.0) -> Tuple[float, float, str]:
    """Return (unpaid_balance, payout_threshold, error_msg) from unMineable v4 API."""
    url = f"https://api.unminable.com/v4/address/{address}?coin={coin.upper()}"
    default_thresh = 0.00075 if coin.upper() == "BTC" else 0.025
    try:
        resp = _http_get_json(url, timeout=timeout)
        if isinstance(resp, dict) and resp.get("success") and isinstance(resp.get("data"), dict):
            d = resp["data"]
            bal = float(d.get("balance") or 0.0)
            thresh = float(d.get("payment_threshold") or default_thresh)
            return max(0.0, bal), max(1e-8, thresh), ""
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError) as exc:
        return 0.0, default_thresh, str(exc)
    return 0.0, default_thresh, ""


def fetch_nicehash_btc_balance(address: str, timeout: float = 5.0) -> Tuple[float, float, str]:
    """Return (unpaid_btc, payout_threshold, error_msg) for an external NiceHash BTC address."""
    url = f"https://api2.nicehash.com/main/api/v2/mining/external/{address}/rigs2"
    try:
        resp = _http_get_json(url, timeout=timeout)
        if isinstance(resp, dict):
            unpaid = float(resp.get("unpaidAmount") or 0.0)
            return max(0.0, unpaid), 0.001, ""
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError) as exc:
        return 0.0, 0.001, str(exc)
    return 0.0, 0.001, ""


class WalletBalanceProvider:
    """Thread-safe live wallet & pool balance fetcher with TTL caching."""

    def __init__(self, cache_ttl_seconds: int = 45, timeout_seconds: float = 5.0) -> None:
        self.cache_ttl_seconds = cache_ttl_seconds
        self.timeout_seconds = timeout_seconds
        self._lock = threading.RLock()
        self._cache_key: Tuple[str, str, str] = ("", "", "")
        self._last_fetch_ts: float = 0.0
        self._fetching: bool = False
        self._cached: Dict[str, Any] = self._empty_payload("", "", 82000.0, 2850.0)

    @staticmethod
    def _empty_payload(btc_addr: str, eth_addr: str, btc_eur: float, eth_eur: float) -> Dict[str, Any]:
        btc_valid = is_valid_btc_address(btc_addr) if btc_addr else False
        eth_valid = is_valid_eth_address(eth_addr) if eth_addr else False
        return {
            "updated_at": 0.0,
            "fetching": False,
            "combined_total_eur": 0.0,
            "btc": {
                "configured": btc_valid,
                "address": btc_addr,
                "onchain": 0.0,
                "pending": 0.0,
                "tx_count": 0,
                "pool_unpaid": 0.0,
                "pool_threshold": 0.00075,
                "pool_progress_pct": 0.0,
                "total": 0.0,
                "price_eur": round(btc_eur, 2),
                "total_eur": 0.0,
                "explorer_url": f"https://mempool.space/address/{btc_addr}" if btc_valid else "",
                "pool_dashboard_url": f"https://unmineable.com/coins/BTC/address/{btc_addr}" if btc_valid else "",
                "status": "ready" if btc_valid else "not_configured",
                "error": "",
            },
            "eth": {
                "configured": eth_valid,
                "address": eth_addr,
                "onchain": 0.0,
                "pending": 0.0,
                "tx_count": 0,
                "pool_unpaid": 0.0,
                "pool_threshold": 0.025,
                "pool_progress_pct": 0.0,
                "total": 0.0,
                "price_eur": round(eth_eur, 2),
                "total_eur": 0.0,
                "explorer_url": f"https://etherscan.io/address/{eth_addr}" if eth_valid else "",
                "pool_dashboard_url": f"https://unmineable.com/coins/ETH/address/{eth_addr}" if eth_valid else "",
                "status": "ready" if eth_valid else "not_configured",
                "error": "",
            },
        }

    def get_balances(
        self,
        *,
        btc_wallet: str,
        eth_wallet: str,
        payout_provider: str = "unmineable",
        btc_price_eur: float = 82000.0,
        eth_price_eur: float = 2850.0,
        force_refresh: bool = False,
        blocking: bool = False,
    ) -> Dict[str, Any]:
        """Return cached balances immediately and trigger background refresh when stale."""
        btc_addr = btc_wallet.strip()
        eth_addr = eth_wallet.strip()
        provider = payout_provider.strip().lower() or "unmineable"
        key = (btc_addr, eth_addr, provider)

        with self._lock:
            key_changed = key != self._cache_key
            if key_changed:
                self._cache_key = key
                self._last_fetch_ts = 0.0
                self._cached = self._empty_payload(btc_addr, eth_addr, btc_price_eur, eth_price_eur)

            stale = (time.time() - self._last_fetch_ts) >= self.cache_ttl_seconds
            has_any_valid = is_valid_btc_address(btc_addr) or is_valid_eth_address(eth_addr)
            should_fetch = has_any_valid and (force_refresh or stale or self._last_fetch_ts == 0.0)

            if should_fetch and not self._fetching:
                if blocking:
                    pass
                else:
                    self._fetching = True
                    threading.Thread(
                        target=self._refresh_worker,
                        args=(btc_addr, eth_addr, provider, btc_price_eur, eth_price_eur),
                        daemon=True,
                        name="wallet-balance-fetcher",
                    ).start()

            if not (should_fetch and blocking):
                snap = json.loads(json.dumps(self._cached))
                snap["fetching"] = self._fetching
                # Always keep EUR values synced with latest spot prices
                self._recompute_eur(snap, btc_price_eur, eth_price_eur)
                return snap

        # Blocking refresh (used on explicit manual refresh button)
        with self._lock:
            self._fetching = True
        self._refresh_worker(btc_addr, eth_addr, provider, btc_price_eur, eth_price_eur)
        with self._lock:
            snap = json.loads(json.dumps(self._cached))
            snap["fetching"] = self._fetching
            return snap

    @staticmethod
    def _recompute_eur(payload: Dict[str, Any], btc_eur: float, eth_eur: float) -> None:
        if btc_eur > 0:
            payload["btc"]["price_eur"] = round(btc_eur, 2)
            payload["btc"]["total_eur"] = round(float(payload["btc"]["total"]) * btc_eur, 4)
        if eth_eur > 0:
            payload["eth"]["price_eur"] = round(eth_eur, 2)
            payload["eth"]["total_eur"] = round(float(payload["eth"]["total"]) * eth_eur, 4)
        payload["combined_total_eur"] = round(
            float(payload["btc"]["total_eur"]) + float(payload["eth"]["total_eur"]),
            4,
        )

    def _refresh_worker(
        self,
        btc_addr: str,
        eth_addr: str,
        provider: str,
        btc_eur: float,
        eth_eur: float,
    ) -> None:
        try:
            result = self._empty_payload(btc_addr, eth_addr, btc_eur, eth_eur)
            btc_valid = is_valid_btc_address(btc_addr)
            eth_valid = is_valid_eth_address(eth_addr)

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                fut_btc_chain = pool.submit(fetch_btc_onchain_balance, btc_addr, self.timeout_seconds) if btc_valid else None
                fut_btc_pool = (
                    pool.submit(
                        fetch_nicehash_btc_balance if provider == "nicehash" else fetch_unmineable_balance,
                        *([btc_addr, self.timeout_seconds] if provider == "nicehash" else [btc_addr, "BTC", self.timeout_seconds]),
                    )
                    if btc_valid
                    else None
                )
                fut_eth_chain = pool.submit(fetch_eth_onchain_balance, eth_addr, self.timeout_seconds) if eth_valid else None
                fut_eth_pool = pool.submit(fetch_unmineable_balance, eth_addr, "ETH", self.timeout_seconds) if eth_valid else None

                if fut_btc_chain and fut_btc_pool:
                    onchain, pending, txs, err1 = fut_btc_chain.result()
                    unpaid, thresh, err2 = fut_btc_pool.result()
                    total_btc = max(0.0, onchain + pending + unpaid)
                    prog = min(100.0, (unpaid / thresh) * 100.0) if thresh > 0 else 0.0
                    pool_dash = (
                        f"https://www.nicehash.com/my/mining/rigs/{btc_addr}"
                        if provider == "nicehash"
                        else f"https://unmineable.com/coins/BTC/address/{btc_addr}"
                    )
                    result["btc"].update(
                        {
                            "onchain": round(onchain, 8),
                            "pending": round(pending, 8),
                            "tx_count": txs,
                            "pool_unpaid": round(unpaid, 8),
                            "pool_threshold": thresh,
                            "pool_progress_pct": round(prog, 2),
                            "total": round(total_btc, 8),
                            "pool_dashboard_url": pool_dash,
                            "status": "live" if not err1 else "partial",
                            "error": err1 or err2,
                        }
                    )

                if fut_eth_chain and fut_eth_pool:
                    eth_onchain, err_e1 = fut_eth_chain.result()
                    eth_unpaid, eth_thresh, err_e2 = fut_eth_pool.result()
                    total_eth = max(0.0, eth_onchain + eth_unpaid)
                    eth_prog = min(100.0, (eth_unpaid / eth_thresh) * 100.0) if eth_thresh > 0 else 0.0
                    result["eth"].update(
                        {
                            "onchain": round(eth_onchain, 8),
                            "pool_unpaid": round(eth_unpaid, 8),
                            "pool_threshold": eth_thresh,
                            "pool_progress_pct": round(eth_prog, 2),
                            "total": round(total_eth, 8),
                            "status": "live" if not err_e1 else "partial",
                            "error": err_e1 or err_e2,
                        }
                    )

            self._recompute_eur(result, btc_eur, eth_eur)
            result["updated_at"] = time.time()

            with self._lock:
                if self._cache_key == (btc_addr, eth_addr, provider):
                    self._cached = result
                    self._last_fetch_ts = result["updated_at"]
        finally:
            with self._lock:
                self._fetching = False
