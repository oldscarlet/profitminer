"""Default GPU/CPU hashrate & power benchmark profiles and 15 mineable coin definitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass(frozen=True)
class CoinSpec:
    """Metadata and fallback network assumptions for a mineable coin."""

    symbol: str
    name: str
    algorithm: str
    device_type: str  # "gpu" or "cpu"
    unit_label: str  # Display unit: "MH/s", "kH/s", "Sol/s"
    unit_scale: float  # H/s per 1 display unit (e.g. 1e6 for MH/s)
    default_pool: str
    default_pool_fee_pct: float
    preferred_miners_nvidia: List[str]
    preferred_miners_amd: List[str]
    preferred_miners_cpu: List[str]
    coingecko_id: str
    whattomine_tag: str
    fallback_usd_per_unit_day: float
    fallback_price_usd: float


COINS: Dict[str, CoinSpec] = {
    "CFX": CoinSpec(
        symbol="CFX",
        name="Conflux",
        algorithm="Octopus",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://cfx.woolypooly.com:3094",
        default_pool_fee_pct=0.9,
        preferred_miners_nvidia=["rigel", "gminer"],
        preferred_miners_amd=["SRBMiner-MULTI"],
        preferred_miners_cpu=[],
        coingecko_id="conflux-token",
        whattomine_tag="CFX",
        fallback_usd_per_unit_day=0.0075,
        fallback_price_usd=0.03,
    ),
    "RVN": CoinSpec(
        symbol="RVN",
        name="Ravencoin",
        algorithm="KawPow",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://rvn.2miners.com:6060",
        default_pool_fee_pct=1.0,
        preferred_miners_nvidia=["rigel", "gminer", "lolMiner"],
        preferred_miners_amd=["SRBMiner-MULTI", "lolMiner"],
        preferred_miners_cpu=[],
        coingecko_id="ravencoin",
        whattomine_tag="RVN",
        fallback_usd_per_unit_day=0.0030,
        fallback_price_usd=0.001,
    ),
    "NEOX": CoinSpec(
        symbol="NEOX",
        name="Neoxa",
        algorithm="KawPow",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://neox.2miners.com:4040",
        default_pool_fee_pct=1.0,
        preferred_miners_nvidia=["rigel", "gminer", "lolMiner"],
        preferred_miners_amd=["SRBMiner-MULTI", "lolMiner"],
        preferred_miners_cpu=[],
        coingecko_id="neoxa",
        whattomine_tag="NEOX",
        fallback_usd_per_unit_day=0.0032,
        fallback_price_usd=0.0005,
    ),
    "XNA": CoinSpec(
        symbol="XNA",
        name="Neurai",
        algorithm="KawPow",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://xna.2miners.com:6060",
        default_pool_fee_pct=1.0,
        preferred_miners_nvidia=["rigel", "gminer", "lolMiner"],
        preferred_miners_amd=["SRBMiner-MULTI", "lolMiner"],
        preferred_miners_cpu=[],
        coingecko_id="neurai",
        whattomine_tag="XNA",
        fallback_usd_per_unit_day=0.0028,
        fallback_price_usd=0.0004,
    ),
    "CLORE": CoinSpec(
        symbol="CLORE",
        name="Clore.ai",
        algorithm="KawPow",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://clore.2miners.com:2020",
        default_pool_fee_pct=1.0,
        preferred_miners_nvidia=["rigel", "gminer", "lolMiner"],
        preferred_miners_amd=["SRBMiner-MULTI", "lolMiner"],
        preferred_miners_cpu=[],
        coingecko_id="clore-ai",
        whattomine_tag="CLORE",
        fallback_usd_per_unit_day=0.0025,
        fallback_price_usd=0.0025,
    ),
    "ERG": CoinSpec(
        symbol="ERG",
        name="Ergo",
        algorithm="Autolykos2",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://erg.2miners.com:8888",
        default_pool_fee_pct=1.0,
        preferred_miners_nvidia=["rigel", "lolMiner", "gminer"],
        preferred_miners_amd=["SRBMiner-MULTI", "lolMiner"],
        preferred_miners_cpu=[],
        coingecko_id="ergo",
        whattomine_tag="ERG",
        fallback_usd_per_unit_day=0.0009,
        fallback_price_usd=0.15,
    ),
    "NEXA": CoinSpec(
        symbol="NEXA",
        name="Nexa",
        algorithm="NexaPow",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://nexa.vipor.net:5084",
        default_pool_fee_pct=0.9,
        preferred_miners_nvidia=["rigel", "lolMiner"],
        preferred_miners_amd=["lolMiner", "SRBMiner-MULTI"],
        preferred_miners_cpu=[],
        coingecko_id="nexacoin",
        whattomine_tag="NEXA",
        fallback_usd_per_unit_day=0.0011,
        fallback_price_usd=0.000001,
    ),
    "FIRO": CoinSpec(
        symbol="FIRO",
        name="Firo",
        algorithm="FiroPow",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://firo.2miners.com:8181",
        default_pool_fee_pct=1.0,
        preferred_miners_nvidia=["gminer", "rigel"],
        preferred_miners_amd=["SRBMiner-MULTI"],
        preferred_miners_cpu=[],
        coingecko_id="zcoin",
        whattomine_tag="FIRO",
        fallback_usd_per_unit_day=0.0038,
        fallback_price_usd=1.20,
    ),
    "EVR": CoinSpec(
        symbol="EVR",
        name="Evrmore",
        algorithm="EvrProgPow",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://evr.2miners.com:5050",
        default_pool_fee_pct=1.0,
        preferred_miners_nvidia=["rigel", "gminer"],
        preferred_miners_amd=["SRBMiner-MULTI"],
        preferred_miners_cpu=[],
        coingecko_id="evrmore",
        whattomine_tag="EVR",
        fallback_usd_per_unit_day=0.0031,
        fallback_price_usd=0.0003,
    ),
    "ETC": CoinSpec(
        symbol="ETC",
        name="Ethereum Classic",
        algorithm="Etchash",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://etc.2miners.com:1010",
        default_pool_fee_pct=1.0,
        preferred_miners_nvidia=["lolMiner", "rigel", "gminer"],
        preferred_miners_amd=["lolMiner", "SRBMiner-MULTI"],
        preferred_miners_cpu=[],
        coingecko_id="ethereum-classic",
        whattomine_tag="ETC",
        fallback_usd_per_unit_day=0.0005,
        fallback_price_usd=5.0,
    ),
    "ETHW": CoinSpec(
        symbol="ETHW",
        name="EthereumPoW",
        algorithm="Ethash",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://ethw.2miners.com:2020",
        default_pool_fee_pct=1.0,
        preferred_miners_nvidia=["lolMiner", "rigel", "gminer"],
        preferred_miners_amd=["lolMiner", "SRBMiner-MULTI"],
        preferred_miners_cpu=[],
        coingecko_id="ethereum-pow-iou",
        whattomine_tag="ETHW",
        fallback_usd_per_unit_day=0.0014,
        fallback_price_usd=1.10,
    ),
    "OCTA": CoinSpec(
        symbol="OCTA",
        name="OctaSpace",
        algorithm="Ethash",
        device_type="gpu",
        unit_label="MH/s",
        unit_scale=1e6,
        default_pool="stratum+tcp://octa.2miners.com:3030",
        default_pool_fee_pct=1.0,
        preferred_miners_nvidia=["lolMiner", "rigel", "gminer"],
        preferred_miners_amd=["lolMiner", "SRBMiner-MULTI"],
        preferred_miners_cpu=[],
        coingecko_id="octaspace",
        whattomine_tag="OCTA",
        fallback_usd_per_unit_day=0.0018,
        fallback_price_usd=0.65,
    ),
    "FLUX": CoinSpec(
        symbol="FLUX",
        name="Flux",
        algorithm="ZelHash",
        device_type="gpu",
        unit_label="Sol/s",
        unit_scale=1.0,
        default_pool="stratum+tcp://flux.2miners.com:9090",
        default_pool_fee_pct=1.0,
        preferred_miners_nvidia=["lolMiner", "gminer"],
        preferred_miners_amd=["lolMiner"],
        preferred_miners_cpu=[],
        coingecko_id="zelcash",
        whattomine_tag="FLUX",
        fallback_usd_per_unit_day=0.0005,
        fallback_price_usd=0.04,
    ),
    "XMR": CoinSpec(
        symbol="XMR",
        name="Monero",
        algorithm="RandomX",
        device_type="cpu",
        unit_label="kH/s",
        unit_scale=1e3,
        default_pool="stratum+tcp://pool.supportxmr.com:3333",
        default_pool_fee_pct=0.6,
        preferred_miners_nvidia=[],
        preferred_miners_amd=[],
        preferred_miners_cpu=["xmrig", "SRBMiner-MULTI"],
        coingecko_id="monero",
        whattomine_tag="XMR",
        fallback_usd_per_unit_day=0.030,
        fallback_price_usd=350.0,
    ),
    "ZEPH": CoinSpec(
        symbol="ZEPH",
        name="Zephyr Protocol",
        algorithm="RandomX",
        device_type="cpu",
        unit_label="kH/s",
        unit_scale=1e3,
        default_pool="stratum+tcp://de.zephyr.herominers.com:1123",
        default_pool_fee_pct=0.9,
        preferred_miners_nvidia=[],
        preferred_miners_amd=[],
        preferred_miners_cpu=["xmrig", "SRBMiner-MULTI"],
        coingecko_id="zephyr-protocol",
        whattomine_tag="ZEPH",
        fallback_usd_per_unit_day=0.002,
        fallback_price_usd=0.06,
    ),
}

MINER_DEV_FEES: Dict[str, float] = {
    "xmrig": 1.0,
    "rigel": 0.7,
    "lolMiner": 0.7,
    "SRBMiner-MULTI": 0.85,
    "gminer": 1.0,
}


@dataclass(frozen=True)
class AlgoBenchmark:
    """Expected performance for one algorithm on one hardware model."""

    hashrate_display: float
    power_watts: float


@dataclass(frozen=True)
class GpuProfile:
    """Preset GPU hashrate and power profile."""

    id: str
    name: str
    vendor: str
    vram_gb: int
    match_tokens: List[str]
    algorithms: Dict[str, AlgoBenchmark] = field(default_factory=dict)


def _expand_algos(base: Dict[str, AlgoBenchmark]) -> Dict[str, AlgoBenchmark]:
    """Derive Ethash, FiroPow, and EvrProgPow benchmarks from Etchash & KawPow."""
    out = dict(base)
    if "Etchash" in base and "Ethash" not in out:
        et = base["Etchash"]
        out["Ethash"] = AlgoBenchmark(round(et.hashrate_display * 0.99, 1), et.power_watts)
    if "KawPow" in base:
        kp = base["KawPow"]
        out.setdefault("FiroPow", AlgoBenchmark(round(kp.hashrate_display * 0.96, 1), kp.power_watts))
        out.setdefault("EvrProgPow", AlgoBenchmark(round(kp.hashrate_display * 0.98, 1), kp.power_watts))
    return out


_RAW_GPU_PROFILES: List[GpuProfile] = [
    GpuProfile(
        id="rtx_5090",
        name="NVIDIA GeForce RTX 5090",
        vendor="nvidia",
        vram_gb=32,
        match_tokens=["5090"],
        algorithms={
            "KawPow": AlgoBenchmark(96.0, 390.0),
            "Autolykos2": AlgoBenchmark(385.0, 290.0),
            "Octopus": AlgoBenchmark(168.0, 360.0),
            "ZelHash": AlgoBenchmark(175.0, 330.0),
            "Etchash": AlgoBenchmark(180.0, 280.0),
            "NexaPow": AlgoBenchmark(340.0, 340.0),
        },
    ),
    GpuProfile(
        id="rtx_5080",
        name="NVIDIA GeForce RTX 5080",
        vendor="nvidia",
        vram_gb=16,
        match_tokens=["5080"],
        algorithms={
            "KawPow": AlgoBenchmark(64.0, 265.0),
            "Autolykos2": AlgoBenchmark(260.0, 200.0),
            "Octopus": AlgoBenchmark(112.0, 250.0),
            "ZelHash": AlgoBenchmark(118.0, 230.0),
            "Etchash": AlgoBenchmark(122.0, 195.0),
            "NexaPow": AlgoBenchmark(225.0, 240.0),
        },
    ),
    GpuProfile(
        id="rtx_4090",
        name="NVIDIA GeForce RTX 4090",
        vendor="nvidia",
        vram_gb=24,
        match_tokens=["4090"],
        algorithms={
            "KawPow": AlgoBenchmark(72.0, 330.0),
            "Autolykos2": AlgoBenchmark(275.0, 230.0),
            "Octopus": AlgoBenchmark(125.0, 310.0),
            "ZelHash": AlgoBenchmark(135.0, 285.0),
            "Etchash": AlgoBenchmark(128.0, 235.0),
            "NexaPow": AlgoBenchmark(260.0, 290.0),
        },
    ),
    GpuProfile(
        id="rtx_4080",
        name="NVIDIA GeForce RTX 4080 / Super",
        vendor="nvidia",
        vram_gb=16,
        match_tokens=["4080"],
        algorithms={
            "KawPow": AlgoBenchmark(52.0, 235.0),
            "Autolykos2": AlgoBenchmark(215.0, 170.0),
            "Octopus": AlgoBenchmark(94.0, 225.0),
            "ZelHash": AlgoBenchmark(98.0, 205.0),
            "Etchash": AlgoBenchmark(95.0, 175.0),
            "NexaPow": AlgoBenchmark(185.0, 215.0),
        },
    ),
    GpuProfile(
        id="rtx_4070_ti",
        name="NVIDIA GeForce RTX 4070 Ti",
        vendor="nvidia",
        vram_gb=12,
        match_tokens=["4070 ti"],
        algorithms={
            "KawPow": AlgoBenchmark(41.0, 190.0),
            "Autolykos2": AlgoBenchmark(168.0, 135.0),
            "Octopus": AlgoBenchmark(74.0, 180.0),
            "ZelHash": AlgoBenchmark(78.0, 165.0),
            "Etchash": AlgoBenchmark(72.0, 135.0),
            "NexaPow": AlgoBenchmark(145.0, 175.0),
        },
    ),
    GpuProfile(
        id="rtx_4070",
        name="NVIDIA GeForce RTX 4070",
        vendor="nvidia",
        vram_gb=12,
        match_tokens=["4070"],
        algorithms={
            "KawPow": AlgoBenchmark(32.5, 150.0),
            "Autolykos2": AlgoBenchmark(142.0, 110.0),
            "Octopus": AlgoBenchmark(61.0, 145.0),
            "ZelHash": AlgoBenchmark(62.0, 135.0),
            "Etchash": AlgoBenchmark(58.0, 110.0),
            "NexaPow": AlgoBenchmark(115.0, 140.0),
        },
    ),
    GpuProfile(
        id="rtx_4060_ti",
        name="NVIDIA GeForce RTX 4060 Ti",
        vendor="nvidia",
        vram_gb=8,
        match_tokens=["4060 ti"],
        algorithms={
            "KawPow": AlgoBenchmark(23.5, 115.0),
            "Autolykos2": AlgoBenchmark(95.0, 85.0),
            "Octopus": AlgoBenchmark(44.0, 110.0),
            "ZelHash": AlgoBenchmark(46.0, 105.0),
            "Etchash": AlgoBenchmark(35.0, 85.0),
            "NexaPow": AlgoBenchmark(82.0, 105.0),
        },
    ),
    GpuProfile(
        id="rtx_3090",
        name="NVIDIA GeForce RTX 3090",
        vendor="nvidia",
        vram_gb=24,
        match_tokens=["3090"],
        algorithms={
            "KawPow": AlgoBenchmark(56.0, 310.0),
            "Autolykos2": AlgoBenchmark(265.0, 240.0),
            "Octopus": AlgoBenchmark(98.0, 300.0),
            "ZelHash": AlgoBenchmark(92.0, 275.0),
            "Etchash": AlgoBenchmark(120.0, 285.0),
            "NexaPow": AlgoBenchmark(145.0, 280.0),
        },
    ),
    GpuProfile(
        id="rtx_3080",
        name="NVIDIA GeForce RTX 3080",
        vendor="nvidia",
        vram_gb=10,
        match_tokens=["3080"],
        algorithms={
            "KawPow": AlgoBenchmark(47.0, 250.0),
            "Autolykos2": AlgoBenchmark(225.0, 195.0),
            "Octopus": AlgoBenchmark(85.0, 240.0),
            "ZelHash": AlgoBenchmark(76.0, 220.0),
            "Etchash": AlgoBenchmark(98.0, 225.0),
            "NexaPow": AlgoBenchmark(118.0, 230.0),
        },
    ),
    GpuProfile(
        id="rtx_3070",
        name="NVIDIA GeForce RTX 3070",
        vendor="nvidia",
        vram_gb=8,
        match_tokens=["3070"],
        algorithms={
            "KawPow": AlgoBenchmark(29.5, 155.0),
            "Autolykos2": AlgoBenchmark(162.0, 125.0),
            "Octopus": AlgoBenchmark(56.0, 150.0),
            "ZelHash": AlgoBenchmark(54.0, 140.0),
            "Etchash": AlgoBenchmark(61.0, 125.0),
            "NexaPow": AlgoBenchmark(86.0, 145.0),
        },
    ),
    GpuProfile(
        id="rtx_3060_ti",
        name="NVIDIA GeForce RTX 3060 Ti",
        vendor="nvidia",
        vram_gb=8,
        match_tokens=["3060 ti"],
        algorithms={
            "KawPow": AlgoBenchmark(28.5, 150.0),
            "Autolykos2": AlgoBenchmark(156.0, 120.0),
            "Octopus": AlgoBenchmark(52.0, 145.0),
            "ZelHash": AlgoBenchmark(50.0, 135.0),
            "Etchash": AlgoBenchmark(60.0, 125.0),
            "NexaPow": AlgoBenchmark(80.0, 140.0),
        },
    ),
    GpuProfile(
        id="rtx_3060",
        name="NVIDIA GeForce RTX 3060",
        vendor="nvidia",
        vram_gb=12,
        match_tokens=["3060"],
        algorithms={
            "KawPow": AlgoBenchmark(23.0, 130.0),
            "Autolykos2": AlgoBenchmark(118.0, 105.0),
            "Octopus": AlgoBenchmark(42.0, 125.0),
            "ZelHash": AlgoBenchmark(39.0, 115.0),
            "Etchash": AlgoBenchmark(48.0, 110.0),
            "NexaPow": AlgoBenchmark(62.0, 120.0),
        },
    ),
    GpuProfile(
        id="rx_7900_xtx",
        name="AMD Radeon RX 7900 XTX",
        vendor="amd",
        vram_gb=24,
        match_tokens=["7900 xtx"],
        algorithms={
            "KawPow": AlgoBenchmark(52.0, 290.0),
            "Autolykos2": AlgoBenchmark(240.0, 210.0),
            "Octopus": AlgoBenchmark(72.0, 270.0),
            "ZelHash": AlgoBenchmark(95.0, 250.0),
            "Etchash": AlgoBenchmark(102.0, 220.0),
            "NexaPow": AlgoBenchmark(170.0, 255.0),
        },
    ),
    GpuProfile(
        id="rx_7900_xt",
        name="AMD Radeon RX 7900 XT",
        vendor="amd",
        vram_gb=20,
        match_tokens=["7900 xt"],
        algorithms={
            "KawPow": AlgoBenchmark(43.0, 245.0),
            "Autolykos2": AlgoBenchmark(205.0, 180.0),
            "Octopus": AlgoBenchmark(60.0, 230.0),
            "ZelHash": AlgoBenchmark(78.0, 210.0),
            "Etchash": AlgoBenchmark(86.0, 185.0),
            "NexaPow": AlgoBenchmark(142.0, 220.0),
        },
    ),
    GpuProfile(
        id="rx_7800_xt",
        name="AMD Radeon RX 7800 XT",
        vendor="amd",
        vram_gb=16,
        match_tokens=["7800 xt"],
        algorithms={
            "KawPow": AlgoBenchmark(33.0, 195.0),
            "Autolykos2": AlgoBenchmark(155.0, 145.0),
            "Octopus": AlgoBenchmark(44.0, 185.0),
            "ZelHash": AlgoBenchmark(58.0, 170.0),
            "Etchash": AlgoBenchmark(64.0, 145.0),
            "NexaPow": AlgoBenchmark(105.0, 175.0),
        },
    ),
    GpuProfile(
        id="rx_6800_xt",
        name="AMD Radeon RX 6800 XT",
        vendor="amd",
        vram_gb=16,
        match_tokens=["6800 xt", "6800"],
        algorithms={
            "KawPow": AlgoBenchmark(31.0, 185.0),
            "Autolykos2": AlgoBenchmark(148.0, 130.0),
            "Octopus": AlgoBenchmark(38.0, 175.0),
            "ZelHash": AlgoBenchmark(49.0, 160.0),
            "Etchash": AlgoBenchmark(62.0, 135.0),
            "NexaPow": AlgoBenchmark(88.0, 165.0),
        },
    ),
    GpuProfile(
        id="rx_6700_xt",
        name="AMD Radeon RX 6700 XT",
        vendor="amd",
        vram_gb=12,
        match_tokens=["6700 xt", "6700"],
        algorithms={
            "KawPow": AlgoBenchmark(23.0, 145.0),
            "Autolykos2": AlgoBenchmark(115.0, 105.0),
            "Octopus": AlgoBenchmark(29.0, 135.0),
            "ZelHash": AlgoBenchmark(36.0, 125.0),
            "Etchash": AlgoBenchmark(47.0, 110.0),
            "NexaPow": AlgoBenchmark(65.0, 130.0),
        },
    ),
    GpuProfile(
        id="rx_6600_xt",
        name="AMD Radeon RX 6600 XT",
        vendor="amd",
        vram_gb=8,
        match_tokens=["6600 xt", "6600"],
        algorithms={
            "KawPow": AlgoBenchmark(16.0, 95.0),
            "Autolykos2": AlgoBenchmark(66.0, 68.0),
            "Octopus": AlgoBenchmark(19.0, 90.0),
            "ZelHash": AlgoBenchmark(24.0, 82.0),
            "Etchash": AlgoBenchmark(32.5, 65.0),
            "NexaPow": AlgoBenchmark(45.0, 85.0),
        },
    ),
]

GPU_PROFILES: Dict[str, GpuProfile] = {
    p.id: GpuProfile(
        id=p.id,
        name=p.name,
        vendor=p.vendor,
        vram_gb=p.vram_gb,
        match_tokens=p.match_tokens,
        algorithms=_expand_algos(p.algorithms),
    )
    for p in _RAW_GPU_PROFILES
}


def match_gpu_profile(gpu_name: str) -> GpuProfile | None:
    """Match a detected GPU name string to the closest known benchmark profile."""
    lowered = gpu_name.lower()
    ordered_profiles = sorted(
        GPU_PROFILES.values(),
        key=lambda p: max(len(t) for t in p.match_tokens),
        reverse=True,
    )
    for profile in ordered_profiles:
        for token in profile.match_tokens:
            if token in lowered:
                return profile
    return None


def estimate_cpu_randomx_benchmark(logical_cores: int, cpu_model: str = "") -> AlgoBenchmark:
    """Estimate RandomX kH/s and power draw from CPU core count and model."""
    lowered = cpu_model.lower()
    if "ryzen 9" in lowered or "threadripper" in lowered or "epyc" in lowered:
        kh_per_thread = 0.72
        watts_per_thread = 5.5
    elif "ryzen 7" in lowered or "ryzen 5" in lowered:
        kh_per_thread = 0.65
        watts_per_thread = 5.2
    elif "i9" in lowered or "i7" in lowered or "ultra 9" in lowered or "ultra 7" in lowered:
        kh_per_thread = 0.52
        watts_per_thread = 6.2
    else:
        kh_per_thread = 0.45
        watts_per_thread = 5.5

    threads = max(1, logical_cores)
    return AlgoBenchmark(
        hashrate_display=round(threads * kh_per_thread, 2),
        power_watts=round(min(220.0, max(25.0, threads * watts_per_thread)), 1),
    )
