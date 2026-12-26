"""Automated unit and integration tests for ProfitMiner."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from profitminer.benchmarks import COINS, match_gpu_profile
from profitminer.hardware import (
    CpuInfo,
    GpuDevice,
    HardwareSnapshot,
    parse_nvidia_smi_output,
    parse_rocm_smi_json,
)
from profitminer.miners import (
    build_miner_command,
    is_valid_btc_address,
    is_valid_eth_address,
    resolve_payout_target,
    strip_stratum_scheme,
)
from profitminer.profitability import MarketCoinData, MarketDataProvider, calculate_coin_profitability, rank_coins
from profitminer.server import create_server
from profitminer.storage import ConfigStore, TelemetryDB
from profitminer.switcher import ProfitMiningController, evaluate_switch_decision


class HardwareParsingTests(unittest.TestCase):
    def test_parse_nvidia_smi(self) -> None:
        sample = "0, NVIDIA GeForce RTX 4070 Ti, 12282, 64, 185.4, 52, 99, 560.35.03\n"
        gpus = parse_nvidia_smi_output(sample)
        self.assertEqual(len(gpus), 1)
        self.assertEqual(gpus[0].vendor, "nvidia")
        self.assertEqual(gpus[0].profile_id, "rtx_4070_ti")
        self.assertAlmostEqual(gpus[0].power_watts, 185.4)
        self.assertEqual(gpus[0].temperature_c, 64.0)

    def test_parse_rocm_smi(self) -> None:
        raw = json.dumps(
            {
                "card0": {
                    "Card series": "AMD Radeon RX 7800 XT",
                    "Temperature (Sensor edge) (C)": "61.0",
                    "Average Graphics Package Power (W)": "182.5",
                    "Fan speed (%)": "45",
                    "GPU use (%)": "98",
                }
            }
        )
        gpus = parse_rocm_smi_json(raw)
        self.assertEqual(len(gpus), 1)
        self.assertEqual(gpus[0].vendor, "amd")
        self.assertEqual(gpus[0].profile_id, "rx_7800_xt")
        self.assertAlmostEqual(gpus[0].power_watts, 182.5)

    def test_profile_matching_prefers_more_specific_token(self) -> None:
        self.assertEqual(match_gpu_profile("GeForce RTX 4070 Ti SUPER").id, "rtx_4070_ti")
        self.assertEqual(match_gpu_profile("GeForce RTX 4070").id, "rtx_4070")
        self.assertEqual(match_gpu_profile("Radeon RX 7900 XTX").id, "rx_7900_xtx")


class ProfitabilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.hw = HardwareSnapshot(
            cpu=CpuInfo(model="AMD Ryzen 9 7950X", logical_cores=32, load_1m=0.5, temperature_c=52.0),
            gpus=[
                GpuDevice(
                    index=0,
                    name="NVIDIA GeForce RTX 4090",
                    vendor="nvidia",
                    vram_mb=24576,
                    temperature_c=62.0,
                    power_watts=300.0,
                    fan_pct=55.0,
                    utilization_pct=99.0,
                    profile_id="rtx_4090",
                )
            ],
            has_nvidia_smi=True,
            has_rocm_smi=False,
        )

    def test_exact_nethash_profitability_and_breakeven(self) -> None:
        spec = COINS["RVN"]
        # RTX 4090 KawPow benchmark = 72 MH/s @ 330W + 35W overhead = 365W => 8.76 kWh/day
        market = MarketCoinData(
            symbol="RVN",
            price_usd=0.05,
            price_eur=0.05,
            nethash_hs=72e9,  # user has exactly 0.1% of network (72e6 / 72e9)
            block_time_s=60.0,  # 1440 blocks/day
            block_reward=2500.0,  # 3,600,000 RVN/day => user gets 3600 RVN/day => 180 EUR gross
            source="live",
            updated_at=0.0,
        )
        cfg = {
            "electricity_eur_per_kwh": 0.30,
            "system_overhead_watts": 35.0,
            "pool_fees_pct": {"RVN": 1.0},
            "wallets": {"RVN": "RTestWallet123"},
            "pools": {"RVN": spec.default_pool},
            "disabled_coins": [],
            "custom_benchmarks": {},
        }
        prof = calculate_coin_profitability(spec, market, self.hw, cfg)
        self.assertAlmostEqual(prof.coins_per_day, 3600.0, places=3)
        self.assertAlmostEqual(prof.gross_eur_day, 180.0, places=2)
        # Rigel dev fee 0.7% + 1.0% pool fee = 1.7% => 3.06 EUR fees
        self.assertAlmostEqual(prof.fees_eur_day, 3.06, places=2)
        # Power = (330 + 35) / 1000 * 24 * 0.30 = 2.628 EUR/day
        self.assertAlmostEqual(prof.power_eur_day, 2.628, places=3)
        self.assertAlmostEqual(prof.net_eur_day, 180.0 - 3.06 - 2.628, places=2)
        self.assertGreater(prof.break_even_eur_kwh, 15.0)

    def test_zero_electricity_increases_net_profit(self) -> None:
        market_map = MarketDataProvider()._build_fallback_market()
        cfg_high = {"electricity_eur_per_kwh": 0.38, "system_overhead_watts": 35.0}
        cfg_free = {"electricity_eur_per_kwh": 0.0, "system_overhead_watts": 35.0}
        r_high = rank_coins(self.hw, cfg_high, market_map)
        r_free = rank_coins(self.hw, cfg_free, market_map)
        self.assertGreater(r_free[0].net_eur_day, r_high[0].net_eur_day)
        self.assertGreater(r_free[0].net_eur_day, 0.0)


class SwitcherDecisionTests(unittest.TestCase):
    def _make_hw(self, gpu_temp: float = 62.0) -> HardwareSnapshot:
        return HardwareSnapshot(
            cpu=CpuInfo(model="Test CPU", logical_cores=8, load_1m=0.2, temperature_c=50.0),
            gpus=[
                GpuDevice(
                    index=0,
                    name="NVIDIA GeForce RTX 4090",
                    vendor="nvidia",
                    vram_mb=24576,
                    temperature_c=gpu_temp,
                    power_watts=280.0,
                    fan_pct=50.0,
                    utilization_pct=95.0,
                    profile_id="rtx_4090",
                )
            ],
            has_nvidia_smi=True,
            has_rocm_smi=False,
        )

    def test_pauses_when_unprofitable(self) -> None:
        hw = self._make_hw()
        market_map = MarketDataProvider()._build_fallback_market()
        cfg = {
            "electricity_eur_per_kwh": 0.45,
            "system_overhead_watts": 35.0,
            "enable_gpu_mining": True,
            "enable_cpu_mining": False,
            "pause_when_unprofitable": True,
            "min_net_profit_eur_day": 0.0,
            "dry_run": True,
        }
        ranked = rank_coins(hw, cfg, market_map)
        decision = evaluate_switch_decision(
            ranked_coins=ranked,
            config=cfg,
            hw=hw,
            current_coin_symbol="",
            last_switch_ts=0.0,
            was_thermal_paused=False,
            installed_miners={},
        )
        self.assertEqual(decision.target_state, "PAUSED_UNPROFITABLE")

    def test_thermal_protection_and_hysteresis(self) -> None:
        hw_hot = self._make_hw(gpu_temp=83.0)
        market_map = MarketDataProvider()._build_fallback_market()
        cfg = {
            "electricity_eur_per_kwh": 0.0,
            "enable_gpu_mining": True,
            "max_gpu_temp_c": 80,
            "dry_run": True,
        }
        ranked = rank_coins(hw_hot, cfg, market_map)
        d1 = evaluate_switch_decision(
            ranked_coins=ranked,
            config=cfg,
            hw=hw_hot,
            current_coin_symbol="RVN",
            last_switch_ts=0.0,
            was_thermal_paused=False,
            installed_miners={},
        )
        self.assertEqual(d1.target_state, "PAUSED_THERMAL")

        # Still paused at 75°C because cooldown requires 80 - 8 = 72°C
        hw_warm = self._make_hw(gpu_temp=75.0)
        d2 = evaluate_switch_decision(
            ranked_coins=ranked,
            config=cfg,
            hw=hw_warm,
            current_coin_symbol="",
            last_switch_ts=0.0,
            was_thermal_paused=True,
            installed_miners={},
        )
        self.assertEqual(d2.target_state, "PAUSED_THERMAL")

        # Resumes once cooled below 72°C
        hw_cool = self._make_hw(gpu_temp=70.0)
        d3 = evaluate_switch_decision(
            ranked_coins=ranked,
            config=cfg,
            hw=hw_cool,
            current_coin_symbol="",
            last_switch_ts=0.0,
            was_thermal_paused=True,
            installed_miners={},
        )
        self.assertEqual(d3.target_state, "RUNNING")

    def test_dwell_time_prevents_flapping(self) -> None:
        hw = self._make_hw()
        market_map = MarketDataProvider()._build_fallback_market()
        cfg = {
            "electricity_eur_per_kwh": 0.0,
            "enable_gpu_mining": True,
            "enable_cpu_mining": False,
            "auto_switch": True,
            "min_dwell_seconds": 300,
            "min_switch_margin_pct": 5.0,
            "dry_run": True,
        }
        ranked = rank_coins(hw, cfg, market_map)
        best_sym = ranked[0].symbol
        second_sym = ranked[1].symbol

        # Only 60s elapsed -> should stay on second_sym
        d_hold = evaluate_switch_decision(
            ranked_coins=ranked,
            config=cfg,
            hw=hw,
            current_coin_symbol=second_sym,
            last_switch_ts=1000.0,
            was_thermal_paused=False,
            installed_miners={},
            now=1060.0,
        )
        self.assertEqual(d_hold.target_state, "RUNNING")
        self.assertEqual(d_hold.target_coin.symbol, second_sym)
        self.assertFalse(d_hold.switched)

        # 400s elapsed and best exceeds margin -> switches to best_sym
        d_switch = evaluate_switch_decision(
            ranked_coins=ranked,
            config=cfg,
            hw=hw,
            current_coin_symbol=second_sym,
            last_switch_ts=1000.0,
            was_thermal_paused=False,
            installed_miners={},
            now=1400.0,
        )
        self.assertEqual(d_switch.target_coin.symbol, best_sym)

    def test_multi_coin_rotation_cycles_enabled_coins(self) -> None:
        hw = self._make_hw()
        market_map = MarketDataProvider()._build_fallback_market()
        cfg = {
            "electricity_eur_per_kwh": 0.0,
            "enable_gpu_mining": True,
            "enable_cpu_mining": False,
            "strategy": "rotate",
            "rotation_interval_minutes": 30,
            "dry_run": True,
        }
        ranked = rank_coins(hw, cfg, market_map)
        gpu_coins = [c.symbol for c in ranked if c.device_type == "gpu"]
        self.assertGreaterEqual(len(gpu_coins), 10)

        # Before 30m -> stays on first coin
        d_stay = evaluate_switch_decision(
            ranked_coins=ranked,
            config=cfg,
            hw=hw,
            current_coin_symbol=gpu_coins[0],
            last_switch_ts=1000.0,
            was_thermal_paused=False,
            installed_miners={},
            now=1500.0,
        )
        self.assertEqual(d_stay.target_coin.symbol, gpu_coins[0])

        # After 30m -> advances to second coin
        d_next = evaluate_switch_decision(
            ranked_coins=ranked,
            config=cfg,
            hw=hw,
            current_coin_symbol=gpu_coins[0],
            last_switch_ts=1000.0,
            was_thermal_paused=False,
            installed_miners={},
            now=2900.0,
        )
        self.assertEqual(d_next.target_coin.symbol, gpu_coins[1])
        self.assertTrue(d_next.switched)


class MinerCommandTests(unittest.TestCase):
    def test_build_safe_commands(self) -> None:
        cmd = build_miner_command(
            miner_name="rigel",
            binary_path="/usr/local/bin/rigel",
            coin_symbol="RVN",
            pool_url="stratum+tcp://rvn.2miners.com:6060",
            wallet="RWalletAddress12345",
            worker_name="rig01",
        )
        self.assertEqual(cmd[0], "/usr/local/bin/rigel")
        self.assertIn("kawpow", cmd)
        self.assertIn("RWalletAddress12345", cmd)

    def test_rejects_shell_metacharacters_in_wallet(self) -> None:
        with self.assertRaises(ValueError):
            build_miner_command(
                miner_name="xmrig",
                binary_path="/usr/bin/xmrig",
                coin_symbol="XMR",
                pool_url="stratum+tcp://pool.supportxmr.com:3333",
                wallet="bad;rm -rf /",
                worker_name="rig01",
            )

    def test_strip_stratum_scheme(self) -> None:
        self.assertEqual(strip_stratum_scheme("stratum+tcp://rvn.2miners.com:6060"), "rvn.2miners.com:6060")

    def test_btc_and_eth_wallet_validation(self) -> None:
        self.assertTrue(is_valid_eth_address("0x742d35Cc6634C0532925a3b844Bc454e4438f44e"))
        self.assertFalse(is_valid_eth_address("0x12345"))
        self.assertTrue(is_valid_btc_address("bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4"))
        self.assertTrue(is_valid_btc_address("1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"))
        self.assertFalse(is_valid_btc_address("not-a-btc-address"))

    def test_resolve_eth_and_btc_auto_exchange_payouts(self) -> None:
        eth_addr = "0x742d35Cc6634C0532925a3b844Bc454e4438f44e"
        pool, user, _label, valid, err = resolve_payout_target(
            coin_symbol="CFX",
            config={"payout_mode": "eth", "eth_wallet": eth_addr, "share_port_mode": "low_diff"},
        )
        self.assertTrue(valid)
        self.assertEqual(err, "")
        self.assertEqual(pool, "stratum+tcp://octopus.unmineable.com:13333")
        self.assertEqual(user, f"ETH:{eth_addr}")

        btc_addr = "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4"
        pool_rx, user_rx, _label_rx, valid_rx, _ = resolve_payout_target(
            coin_symbol="XMR",
            config={
                "payout_mode": "btc",
                "payout_provider": "unmineable",
                "btc_wallet": btc_addr,
                "share_port_mode": "low_diff",
            },
        )
        self.assertTrue(valid_rx)
        self.assertEqual(pool_rx, "stratum+tcp://rx.unmineable.com:13333")
        self.assertEqual(user_rx, f"BTC:{btc_addr}")

        # KawPow falls back cleanly to 2Miners Auto-BTC when unMineable KawPow is unavailable
        pool_u, user_u, _label_u, valid_u, _ = resolve_payout_target(
            coin_symbol="RVN",
            config={"payout_mode": "btc", "payout_provider": "unmineable", "btc_wallet": btc_addr},
        )
        self.assertTrue(valid_u)
        self.assertIn("2miners.com", pool_u)
        self.assertEqual(user_u, btc_addr)

        pool_nh, user_nh, _label_nh, valid_nh, _ = resolve_payout_target(
            coin_symbol="ERG",
            config={"payout_mode": "btc", "payout_provider": "nicehash", "btc_wallet": btc_addr},
        )
        self.assertTrue(valid_nh)
        self.assertIn("nicehash.com", pool_nh)
        self.assertEqual(user_nh, btc_addr)

        pool_2m, user_2m, _label_2m, valid_2m, _ = resolve_payout_target(
            coin_symbol="RVN",
            config={"payout_mode": "btc", "payout_provider": "2miners", "btc_wallet": btc_addr},
        )
        self.assertTrue(valid_2m)
        self.assertIn("2miners.com", pool_2m)
        self.assertEqual(user_2m, btc_addr)

    def test_max_shares_xmrig_flags_and_stdout_parser(self) -> None:
        from profitminer.miners import MinerProcessManager, build_unmineable_url

        self.assertEqual(build_unmineable_url("RandomX", "low_diff"), "stratum+tcp://rx.unmineable.com:13333")
        self.assertEqual(build_unmineable_url("RandomX", "ssl_443"), "stratum+ssl://rx.unmineable.com:443")
        self.assertEqual(build_unmineable_url("RandomX", "standard"), "stratum+tcp://rx.unmineable.com:3333")

        btc_addr = "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4"
        cmd = build_miner_command(
            miner_name="xmrig",
            binary_path="/usr/local/bin/xmrig",
            coin_symbol="XMR",
            pool_url="stratum+ssl://rx.unmineable.com:443",
            wallet=f"BTC:{btc_addr}",
            worker_name="penguin01",
            performance_mode="max_shares",
            cpu_threads_pct=100,
        )
        self.assertIn(f"BTC:{btc_addr}.penguin01", cmd)
        self.assertIn("-k", cmd)
        self.assertIn("--tls", cmd)
        self.assertIn("--cpu-no-yield", cmd)
        self.assertIn("--cpu-priority=3", cmd)
        self.assertIn("--cpu-max-threads-hint=100", cmd)

        mgr = MinerProcessManager()
        mgr._parse_stdout_metrics("[2026-12-26] cpu accepted (7/0) diff 15000 (42 ms)", 1000.0)
        mgr._parse_stdout_metrics("[2026-12-26] miner speed 10s/60s/15m 2450.0 2400.0 2390.0 H/s", 1000.0)
        self.assertEqual(mgr._stdout_accepted, 7)
        self.assertEqual(mgr._stdout_difficulty, 15000)
        self.assertAlmostEqual(mgr._stdout_hashrate_display, 2.45, places=2)


class OfflineMarketProvider(MarketDataProvider):
    """Deterministic offline market provider for fast integration tests."""

    def _fetch_remote(self):  # type: ignore[override]
        return self._build_fallback_market(), 0.92, "fallback", ""


class OfflineBalanceProvider:
    """Deterministic offline wallet balance provider for fast integration tests."""

    def get_balances(
        self,
        *,
        btc_wallet: str,
        eth_wallet: str,
        payout_provider: str = "unmineable",
        btc_price_eur: float = 80000.0,
        eth_price_eur: float = 3000.0,
        force_refresh: bool = False,
        blocking: bool = False,
    ):
        from profitminer.balances import WalletBalanceProvider

        payload = WalletBalanceProvider._empty_payload(btc_wallet, eth_wallet, btc_price_eur, eth_price_eur)
        if payload["btc"]["configured"]:
            payload["btc"].update({"onchain": 0.001, "pool_unpaid": 0.00025, "total": 0.00125, "status": "live"})
        if payload["eth"]["configured"]:
            payload["eth"].update({"onchain": 0.05, "pool_unpaid": 0.01, "total": 0.06, "status": "live"})
        WalletBalanceProvider._recompute_eur(payload, btc_price_eur, eth_price_eur)
        payload["updated_at"] = 1700000000.0
        return payload


class ApiIntegrationTests(unittest.TestCase):
    def test_http_api_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_store = ConfigStore(Path(tmp) / "config.json")
            cfg_store.update(
                {
                    "manual_gpu_profile": "rtx_4070",
                    "dry_run": True,
                }
            )
            db = TelemetryDB(Path(tmp) / "history.db")
            ctrl = ProfitMiningController(
                config_store=cfg_store,
                telemetry_db=db,
                market_provider=OfflineMarketProvider(),
                balance_provider=OfflineBalanceProvider(),  # type: ignore[arg-type]
            )
            server = create_server(ctrl, host="127.0.0.1", port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"
                # GET status (default zero electricity, 15 coins)
                with urllib.request.urlopen(f"{base}/api/status", timeout=3) as resp:
                    status = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(status["state"], "STOPPED")
                self.assertEqual(status["config"]["electricity_eur_per_kwh"], 0.0)
                self.assertEqual(len(status["coins"]), 15)
                self.assertIn("balances", status)

                # POST start => RUNNING on #1 coin
                req = urllib.request.Request(f"{base}/api/start", data=b"{}", method="POST")
                with urllib.request.urlopen(req, timeout=3) as resp:
                    started = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(started["state"], "RUNNING")
                first_coin = started["active_coin"]["symbol"]

                # POST rotate-next => switches to another coin immediately
                req_rot = urllib.request.Request(f"{base}/api/rotate-next", data=b"{}", method="POST")
                with urllib.request.urlopen(req_rot, timeout=3) as resp:
                    rotated = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(rotated["state"], "RUNNING")
                self.assertNotEqual(rotated["active_coin"]["symbol"], first_coin)

                # POST install-miners with invalid target => HTTP 400
                req_bad = urllib.request.Request(
                    f"{base}/api/install-miners",
                    data=json.dumps({"target": "invalid;cmd"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req_bad, timeout=3)
                self.assertEqual(ctx.exception.code, 400)

                # POST generate-wallets => creates valid BTC & ETH addresses, never exposes private keys over HTTP
                ctrl._wallet_backup_dir = Path(tmp) / "wallet_backups"
                req_wal = urllib.request.Request(
                    f"{base}/api/generate-wallets",
                    data=json.dumps({"payout_mode": "btc"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_wal, timeout=3) as resp:
                    raw_wal_resp = resp.read().decode("utf-8")
                    wal_data = json.loads(raw_wal_resp)
                self.assertTrue(is_valid_btc_address(wal_data["config"]["btc_wallet"]))
                self.assertTrue(is_valid_eth_address(wal_data["config"]["eth_wallet"]))
                self.assertNotIn("private_key", raw_wal_resp)
                backup_path = Path(wal_data["wallet_backup_path"])
                self.assertTrue(backup_path.is_file())
                self.assertEqual(backup_path.stat().st_mode & 0o777, 0o600)

                # POST refresh-balances => returns live computed BTC + ETH balances and combined EUR total
                req_bal = urllib.request.Request(f"{base}/api/refresh-balances", data=b"{}", method="POST")
                with urllib.request.urlopen(req_bal, timeout=3) as resp:
                    bal_resp = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(bal_resp["balances"]["btc"]["configured"])
                self.assertTrue(bal_resp["balances"]["eth"]["configured"])
                self.assertGreater(bal_resp["balances"]["combined_total_eur"], 200.0)

                # GET HTML index page
                with urllib.request.urlopen(f"{base}/", timeout=3) as resp:
                    html = resp.read().decode("utf-8")
                self.assertIn("ProfitMiner", html)
                self.assertIn("btn-install-all-miners", html)
                self.assertIn("btn-generate-wallets", html)
                self.assertIn("wallet-balances-grid", html)
            finally:
                server.shutdown()
                server.server_close()
                ctrl.shutdown()


class WalletGeneratorTests(unittest.TestCase):
    def test_official_btc_and_eth_cryptographic_vectors(self) -> None:
        from profitminer.walletgen import derive_btc_wallet, derive_eth_wallet, keccak256, ripemd160

        self.assertEqual(ripemd160(b"").hex(), "9c1185a5c5e9fc54612808977ee8f548b2258d31")
        self.assertEqual(ripemd160(b"abc").hex(), "8eb208f7e05d987a9b044a8e98c6b087f15a0bfc")
        self.assertEqual(
            keccak256(b"").hex(),
            "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470",
        )

        priv_one = (1).to_bytes(32, "big")
        btc = derive_btc_wallet(priv_one)
        self.assertEqual(btc["address"], "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4")
        self.assertEqual(btc["private_key_wif"], "KwDiBf89QgGbjEhKnhXJuH7LrciVrZi3qYjgd9M7rFU73sVHnoWn")

        eth = derive_eth_wallet(priv_one)
        self.assertEqual(eth["address"], "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf")


if __name__ == "__main__":
    unittest.main()
