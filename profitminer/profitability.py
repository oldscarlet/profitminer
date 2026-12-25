"""Live market feed client and net profitability calculator."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

from .benchmarks import (
    COINS,
    GPU_PROFILES,
    MINER_DEV_FEES,
    AlgoBenchmark,
    CoinSpec,
    estimate_cpu_randomx_benchmark,
)
from .hardware import HardwareSnapshot

USER_AGENT = "ProfitMiner/1.0 (Linux Profit-Switching Manager)"
DEFAULT_EUR_PER_USD = 0.92


@dataclass
class MarketCoinData:
    """Live or fallback network & price metrics for a single coin."""

    symbol: str
    price_usd: float
    price_eur: float
    nethash_hs: float  # Network hashrate in H/s (0 if unavailable)
    block_time_s: float
    block_reward: float
    source: str  # "live" or "fallback"
    updated_at: float


@dataclass
class CoinProfitability:
    """Computed profitability breakdown for one coin on the current rig."""

    symbol: str
    name: str
    algorithm: str
    device_type: str  # "gpu" or "cpu"
    recommended_miner: str
    unit_label: str
    hashrate_display: float
    power_watts: float  # Device power + overhead
    device_power_watts: float
    price_eur: float
    coins_per_day: float
    gross_eur_day: float
    fees_eur_day: float
    power_eur_day: float
    net_eur_day: float
    net_eur_month: float
    break_even_eur_kwh: float
    eur_per_kwh_earned: float
    pool_url: str
    pool_fee_pct: float
    dev_fee_pct: float
    wallet_configured: bool
    disabled: bool
    market_source: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class MarketDataProvider:
    """Fetches and caches live coin prices (CoinGecko) and network difficulty (WhatToMine)."""

    def __init__(self, cache_ttl_seconds: int = 120, timeout_seconds: int = 8) -> None:
        self.cache_ttl_seconds = cache_ttl_seconds
        self.timeout_seconds = timeout_seconds
        self._lock = threading.RLock()
        self._last_fetch: float = 0.0
        self._eur_per_usd: float = DEFAULT_EUR_PER_USD
        self._btc_price_eur: float = 82000.0
        self._eth_price_eur: float = 2850.0
        self._coins: Dict[str, MarketCoinData] = self._build_fallback_market()
        self._last_status: str = "fallback"
        self._last_error: str = ""

    @property
    def eur_per_usd(self) -> float:
        with self._lock:
            return self._eur_per_usd

    @property
    def btc_price_eur(self) -> float:
        with self._lock:
            return self._btc_price_eur

    @property
    def eth_price_eur(self) -> float:
        with self._lock:
            return self._eth_price_eur

    @property
    def status_summary(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "source": self._last_status,
                "eur_per_usd": round(self._eur_per_usd, 4),
                "btc_price_eur": round(self._btc_price_eur, 2),
                "eth_price_eur": round(self._eth_price_eur, 2),
                "last_fetch": self._last_fetch,
                "last_error": self._last_error,
            }

    def get_market_data(self, force_refresh: bool = False) -> Dict[str, MarketCoinData]:
        with self._lock:
            age = time.time() - self._last_fetch
            if not force_refresh and self._last_fetch > 0 and age < self.cache_ttl_seconds:
                return dict(self._coins)

        # Fetch outside lock to avoid blocking UI reads
        fetched, eur_rate, status, err = self._fetch_remote()
        with self._lock:
            if fetched:
                self._coins.update(fetched)
            if eur_rate > 0:
                self._eur_per_usd = eur_rate
            self._last_fetch = time.time()
            self._last_status = status
            self._last_error = err
            return dict(self._coins)

    def _build_fallback_market(self) -> Dict[str, MarketCoinData]:
        now = time.time()
        result: Dict[str, MarketCoinData] = {}
        for symbol, spec in COINS.items():
            result[symbol] = MarketCoinData(
                symbol=symbol,
                price_usd=spec.fallback_price_usd,
                price_eur=spec.fallback_price_usd * DEFAULT_EUR_PER_USD,
                nethash_hs=0.0,
                block_time_s=0.0,
                block_reward=0.0,
                source="fallback",
                updated_at=now,
            )
        return result

    def _http_get_json(self, url: str) -> Any:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _fetch_remote(self) -> Tuple[Dict[str, MarketCoinData], float, str, str]:
        now = time.time()
        errors: List[str] = []
        prices_usd: Dict[str, float] = {}
        prices_eur: Dict[str, float] = {}
        eur_per_usd = self._eur_per_usd

        # 1. CoinGecko spot prices (EUR + USD, including BTC & ETH for wallet balance valuation)
        cg_ids = ",".join(sorted({spec.coingecko_id for spec in COINS.values()} | {"bitcoin", "ethereum"}))
        cg_url = f"https://api.coingecko.com/api/v3/simple/price?ids={cg_ids}&vs_currencies=usd,eur"
        try:
            cg_data = self._http_get_json(cg_url)
            if isinstance(cg_data, dict):
                btc = cg_data.get("bitcoin", {})
                if btc.get("eur"):
                    with self._lock:
                        self._btc_price_eur = float(btc["eur"])
                if btc.get("usd") and btc.get("eur"):
                    eur_per_usd = float(btc["eur"]) / float(btc["usd"])
                eth = cg_data.get("ethereum", {})
                if eth.get("eur"):
                    with self._lock:
                        self._eth_price_eur = float(eth["eur"])
                for symbol, spec in COINS.items():
                    entry = cg_data.get(spec.coingecko_id, {})
                    if entry.get("usd"):
                        prices_usd[symbol] = float(entry["usd"])
                    if entry.get("eur"):
                        prices_eur[symbol] = float(entry["eur"])
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"CoinGecko: {exc}")

        # 2. WhatToMine network emission & hashrate (GPU coins + Monero RandomX)
        wtm_by_tag: Dict[str, Dict[str, Any]] = {}
        try:
            wtm_data = self._http_get_json("https://whattomine.com/coins.json")
            coins_map = wtm_data.get("coins", {}) if isinstance(wtm_data, dict) else {}
            if isinstance(coins_map, dict):
                for entry in coins_map.values():
                    if isinstance(entry, dict) and entry.get("tag"):
                        wtm_by_tag[str(entry["tag"]).upper()] = entry
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"WhatToMine: {exc}")

        if "XMR" not in wtm_by_tag:
            try:
                xmr_data = self._http_get_json("https://whattomine.com/coins/101.json")
                if isinstance(xmr_data, dict) and xmr_data.get("nethash"):
                    wtm_by_tag["XMR"] = xmr_data
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
                pass

        updated: Dict[str, MarketCoinData] = {}
        live_count = 0
        for symbol, spec in COINS.items():
            wtm = wtm_by_tag.get(spec.whattomine_tag.upper(), {})
            nethash = float(wtm.get("nethash") or 0.0)
            block_time = float(wtm.get("block_time") or 0.0)
            block_reward = float(wtm.get("block_reward24") or wtm.get("block_reward") or 0.0)

            p_usd = prices_usd.get(symbol, spec.fallback_price_usd)
            p_eur = prices_eur.get(symbol, p_usd * eur_per_usd)
            is_live = (symbol in prices_usd) or (nethash > 0 and block_time > 0 and block_reward > 0)
            if is_live:
                live_count += 1

            updated[symbol] = MarketCoinData(
                symbol=symbol,
                price_usd=p_usd,
                price_eur=p_eur,
                nethash_hs=nethash,
                block_time_s=block_time,
                block_reward=block_reward,
                source="live" if is_live else "fallback",
                updated_at=now,
            )

        status = "live" if live_count >= 3 else ("partial" if live_count > 0 else "fallback")
        return updated, eur_per_usd, status, "; ".join(errors)


def select_best_miner_for_coin(
    spec: CoinSpec,
    hw: HardwareSnapshot,
    installed_miners: Optional[Dict[str, Optional[str]]] = None,
) -> str:
    """Choose the highest-efficiency miner engine for the coin & detected hardware."""
    if spec.device_type == "cpu":
        candidates = list(spec.preferred_miners_cpu)
    else:
        vendors = {g.vendor for g in hw.gpus}
        if "nvidia" in vendors and "amd" not in vendors:
            candidates = list(spec.preferred_miners_nvidia)
        elif "amd" in vendors and "nvidia" not in vendors:
            candidates = list(spec.preferred_miners_amd)
        else:
            # Mixed rig or no GPU detected yet: prefer cross-vendor miners
            candidates = ["lolMiner", "gminer", "rigel", "SRBMiner-MULTI"]
            candidates = [m for m in candidates if m in (spec.preferred_miners_nvidia + spec.preferred_miners_amd)]
            if not candidates:
                candidates = list(spec.preferred_miners_nvidia or spec.preferred_miners_amd)

    if not candidates:
        return "lolMiner"

    if installed_miners:
        for miner_name in candidates:
            if installed_miners.get(miner_name):
                return miner_name
    return candidates[0]


def estimate_rig_benchmark_for_algorithm(
    algorithm: str,
    device_type: str,
    hw: HardwareSnapshot,
    custom_benchmarks: Dict[str, Dict[str, float]],
) -> AlgoBenchmark:
    """Compute aggregate rig hashrate and device power draw for an algorithm."""
    if algorithm in custom_benchmarks:
        custom = custom_benchmarks[algorithm]
        hr = float(custom.get("hashrate_display", 0.0))
        pw = float(custom.get("power_watts", 0.0))
        if hr > 0:
            return AlgoBenchmark(hashrate_display=round(hr, 3), power_watts=round(pw, 1))

    if device_type == "cpu":
        return estimate_cpu_randomx_benchmark(hw.cpu.logical_cores, hw.cpu.model)

    total_hr = 0.0
    total_pw = 0.0
    for gpu in hw.gpus:
        profile = GPU_PROFILES.get(gpu.profile_id) if gpu.profile_id else None
        if profile and algorithm in profile.algorithms:
            bench = profile.algorithms[algorithm]
            total_hr += bench.hashrate_display
            total_pw += bench.power_watts
        else:
            # Conservative fallback for unknown GPU based on VRAM size
            scale = max(0.4, min(2.0, (gpu.vram_mb / 1024.0) / 8.0))
            base = GPU_PROFILES["rtx_3060"].algorithms.get(algorithm, AlgoBenchmark(20.0, 120.0))
            total_hr += base.hashrate_display * scale
            total_pw += base.power_watts * max(0.7, scale)

    return AlgoBenchmark(hashrate_display=round(total_hr, 2), power_watts=round(total_pw, 1))


def calculate_coin_profitability(
    spec: CoinSpec,
    market: MarketCoinData,
    hw: HardwareSnapshot,
    config: Dict[str, Any],
    eur_per_usd: float = DEFAULT_EUR_PER_USD,
    installed_miners: Optional[Dict[str, Optional[str]]] = None,
) -> CoinProfitability:
    """Calculate detailed daily/monthly net profit and break-even electricity price."""
    custom_benches = config.get("custom_benchmarks", {})
    bench = estimate_rig_benchmark_for_algorithm(spec.algorithm, spec.device_type, hw, custom_benches)

    miner_name = select_best_miner_for_coin(spec, hw, installed_miners)
    dev_fee_pct = MINER_DEV_FEES.get(miner_name, 1.0)
    pool_fee_pct = float(config.get("pool_fees_pct", {}).get(spec.symbol, spec.default_pool_fee_pct))
    from .miners import resolve_payout_target

    pool_url, _resolved_user, _payout_label, wallet_valid, _wallet_err = resolve_payout_target(
        coin_symbol=spec.symbol,
        config=config,
    )
    disabled = spec.symbol in set(config.get("disabled_coins", []))

    electricity_eur_kwh = float(config.get("electricity_eur_per_kwh", 0.0))
    overhead_w = float(config.get("system_overhead_watts", 0.0)) if bench.hashrate_display > 0 else 0.0
    total_power_w = bench.power_watts + overhead_w

    # Gross revenue calculation
    if bench.hashrate_display <= 0:
        coins_per_day = 0.0
        gross_eur_day = 0.0
    elif market.nethash_hs > 0 and market.block_time_s > 0 and market.block_reward > 0:
        user_hs = bench.hashrate_display * spec.unit_scale
        blocks_per_day = 86400.0 / market.block_time_s
        coins_per_day = blocks_per_day * market.block_reward * (user_hs / market.nethash_hs)
        gross_eur_day = coins_per_day * market.price_eur
    else:
        # Fallback estimation scaled with current spot price ratio
        price_ratio = (market.price_usd / spec.fallback_price_usd) if spec.fallback_price_usd > 0 else 1.0
        gross_usd_day = bench.hashrate_display * spec.fallback_usd_per_unit_day * price_ratio
        gross_eur_day = gross_usd_day * eur_per_usd
        coins_per_day = (gross_eur_day / market.price_eur) if market.price_eur > 0 else 0.0

    total_fee_fraction = min(0.5, (pool_fee_pct + dev_fee_pct) / 100.0)
    fees_eur_day = gross_eur_day * total_fee_fraction
    after_fees_eur_day = gross_eur_day - fees_eur_day

    kwh_per_day = (total_power_w / 1000.0) * 24.0
    power_eur_day = kwh_per_day * electricity_eur_kwh
    net_eur_day = after_fees_eur_day - power_eur_day
    net_eur_month = net_eur_day * 30.4375

    break_even_eur_kwh = (after_fees_eur_day / kwh_per_day) if kwh_per_day > 0 else 0.0
    eur_per_kwh_earned = break_even_eur_kwh

    return CoinProfitability(
        symbol=spec.symbol,
        name=spec.name,
        algorithm=spec.algorithm,
        device_type=spec.device_type,
        recommended_miner=miner_name,
        unit_label=spec.unit_label,
        hashrate_display=round(bench.hashrate_display, 2),
        power_watts=round(total_power_w, 1),
        device_power_watts=round(bench.power_watts, 1),
        price_eur=round(market.price_eur, 8),
        coins_per_day=round(coins_per_day, 6),
        gross_eur_day=round(gross_eur_day, 4),
        fees_eur_day=round(fees_eur_day, 4),
        power_eur_day=round(power_eur_day, 4),
        net_eur_day=round(net_eur_day, 4),
        net_eur_month=round(net_eur_month, 2),
        break_even_eur_kwh=round(break_even_eur_kwh, 4),
        eur_per_kwh_earned=round(eur_per_kwh_earned, 4),
        pool_url=pool_url,
        pool_fee_pct=pool_fee_pct,
        dev_fee_pct=dev_fee_pct,
        wallet_configured=wallet_valid,
        disabled=disabled,
        market_source=market.source,
    )


def rank_coins(
    hw: HardwareSnapshot,
    config: Dict[str, Any],
    market_map: Dict[str, MarketCoinData],
    eur_per_usd: float = DEFAULT_EUR_PER_USD,
    installed_miners: Optional[Dict[str, Optional[str]]] = None,
) -> List[CoinProfitability]:
    """Evaluate all coins for the current rig and sort by highest net profit descending."""
    results: List[CoinProfitability] = []
    for symbol, spec in COINS.items():
        market = market_map.get(symbol)
        if not market:
            continue
        prof = calculate_coin_profitability(
            spec=spec,
            market=market,
            hw=hw,
            config=config,
            eur_per_usd=eur_per_usd,
            installed_miners=installed_miners,
        )
        results.append(prof)

    results.sort(key=lambda item: (item.hashrate_display > 0, item.net_eur_day), reverse=True)
    return results
