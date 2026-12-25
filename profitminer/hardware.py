"""Linux hardware detection and live telemetry for NVIDIA, AMD GPUs and CPU."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from .benchmarks import GPU_PROFILES, GpuProfile, match_gpu_profile


@dataclass
class GpuDevice:
    """Telemetry and identity snapshot for a single GPU."""

    index: int
    name: str
    vendor: str  # "nvidia", "amd", "unknown"
    vram_mb: int
    temperature_c: float
    power_watts: float
    fan_pct: float
    utilization_pct: float
    driver: str = ""
    profile_id: Optional[str] = None
    simulated: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CpuInfo:
    """CPU identity and live telemetry snapshot."""

    model: str
    logical_cores: int
    load_1m: float
    temperature_c: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class HardwareSnapshot:
    """Combined system hardware snapshot."""

    cpu: CpuInfo
    gpus: List[GpuDevice]
    has_nvidia_smi: bool
    has_rocm_smi: bool

    @property
    def max_gpu_temp_c(self) -> float:
        return max((g.temperature_c for g in self.gpus), default=0.0)

    @property
    def total_gpu_power_watts(self) -> float:
        return round(sum(g.power_watts for g in self.gpus), 1)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cpu": self.cpu.to_dict(),
            "gpus": [g.to_dict() for g in self.gpus],
            "has_nvidia_smi": self.has_nvidia_smi,
            "has_rocm_smi": self.has_rocm_smi,
            "max_gpu_temp_c": self.max_gpu_temp_c,
            "total_gpu_power_watts": self.total_gpu_power_watts,
        }


def _safe_float(raw: str, default: float = 0.0) -> float:
    cleaned = raw.strip().replace("W", "").replace("%", "").replace("C", "")
    if not cleaned or cleaned.lower() in ("n/a", "[n/a]", "none", "unknown"):
        return default
    try:
        return float(cleaned)
    except ValueError:
        return default


def parse_nvidia_smi_output(output: str) -> List[GpuDevice]:
    """Parse CSV output from nvidia-smi."""
    gpus: List[GpuDevice] = []
    for line in output.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 7:
            continue
        try:
            idx = int(parts[0])
        except ValueError:
            idx = len(gpus)
        name = parts[1]
        vram_mb = int(round(_safe_float(parts[2], 0.0)))
        temp_c = _safe_float(parts[3], 0.0)
        power_w = _safe_float(parts[4], 0.0)
        fan_pct = _safe_float(parts[5], 0.0)
        util_pct = _safe_float(parts[6], 0.0)
        driver = parts[7] if len(parts) > 7 else ""
        profile = match_gpu_profile(name)
        gpus.append(
            GpuDevice(
                index=idx,
                name=name,
                vendor="nvidia",
                vram_mb=vram_mb,
                temperature_c=round(temp_c, 1),
                power_watts=round(power_w, 1),
                fan_pct=round(fan_pct, 1),
                utilization_pct=round(util_pct, 1),
                driver=driver,
                profile_id=profile.id if profile else None,
            )
        )
    return gpus


def detect_nvidia_gpus() -> List[GpuDevice]:
    """Query NVIDIA GPUs via nvidia-smi if present."""
    if not shutil.which("nvidia-smi"):
        return []
    cmd = [
        "nvidia-smi",
        "--query-gpu=index,name,memory.total,temperature.gpu,power.draw,fan.speed,utilization.gpu,driver_version",
        "--format=csv,noheader,nounits",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=4, check=False)
        if proc.returncode != 0:
            return []
        return parse_nvidia_smi_output(proc.stdout)
    except (OSError, subprocess.SubprocessError):
        return []


def parse_rocm_smi_json(raw_json: str) -> List[GpuDevice]:
    """Parse JSON output from rocm-smi."""
    try:
        data = json.loads(raw_json)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []

    gpus: List[GpuDevice] = []
    for idx, (card_key, card) in enumerate(sorted(data.items())):
        if not isinstance(card, dict) or not card_key.startswith("card"):
            continue
        name = (
            card.get("Card series")
            or card.get("Card Series")
            or card.get("Card model")
            or f"AMD Radeon GPU #{idx}"
        )
        temp = 0.0
        for tkey in ("Temperature (Sensor edge) (C)", "Temperature (Sensor junction) (C)", "Temperature (C)"):
            if tkey in card:
                temp = _safe_float(str(card[tkey]), 0.0)
                break
        power = 0.0
        for pkey in ("Average Graphics Package Power (W)", "Current Socket Graphics Package Power (W)", "Power (W)"):
            if pkey in card:
                power = _safe_float(str(card[pkey]), 0.0)
                break
        fan = _safe_float(str(card.get("Fan speed (%)", "0")), 0.0)
        util = _safe_float(str(card.get("GPU use (%)", "0")), 0.0)
        profile = match_gpu_profile(str(name))
        gpus.append(
            GpuDevice(
                index=idx,
                name=str(name),
                vendor="amd",
                vram_mb=(profile.vram_gb * 1024) if profile else 8192,
                temperature_c=round(temp, 1),
                power_watts=round(power, 1),
                fan_pct=round(fan, 1),
                utilization_pct=round(util, 1),
                driver="rocm",
                profile_id=profile.id if profile else None,
            )
        )
    return gpus


def _read_amd_lspci_names() -> List[str]:
    if not shutil.which("lspci"):
        return []
    try:
        proc = subprocess.run(["lspci", "-d", "1002:"], capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode != 0:
            return []
        names: List[str] = []
        for line in proc.stdout.splitlines():
            if "VGA" in line or "Display" in line or "3D" in line:
                match = re.search(r":\s*(.+)$", line)
                if match:
                    names.append(match.group(1).strip())
        return names
    except (OSError, subprocess.SubprocessError):
        return []


def detect_amd_gpus_sysfs(drm_root: Path = Path("/sys/class/drm")) -> List[GpuDevice]:
    """Detect AMD GPUs using Linux DRM sysfs hwmon sensors as fallback."""
    if not drm_root.exists():
        return []

    lspci_names = _read_amd_lspci_names()
    gpus: List[GpuDevice] = []
    card_dirs = sorted(p for p in drm_root.glob("card[0-9]*") if "-" not in p.name)
    for card in card_dirs:
        vendor_file = card / "device" / "vendor"
        if not vendor_file.exists():
            continue
        try:
            vendor_id = vendor_file.read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
        if vendor_id != "0x1002":
            continue

        idx = len(gpus)
        name = lspci_names[idx] if idx < len(lspci_names) else f"AMD Radeon GPU ({card.name})"
        temp_c = 0.0
        power_w = 0.0
        fan_pct = 0.0
        util_pct = 0.0
        vram_mb = 8192

        vram_file = card / "device" / "mem_info_vram_total"
        if vram_file.exists():
            try:
                vram_mb = int(int(vram_file.read_text().strip()) / (1024 * 1024))
            except (OSError, ValueError):
                pass

        busy_file = card / "device" / "gpu_busy_percent"
        if busy_file.exists():
            try:
                util_pct = float(busy_file.read_text().strip())
            except (OSError, ValueError):
                pass

        hwmon_root = card / "device" / "hwmon"
        if hwmon_root.exists():
            for hwmon in sorted(hwmon_root.glob("hwmon*")):
                t_file = hwmon / "temp1_input"
                if t_file.exists():
                    try:
                        temp_c = int(t_file.read_text().strip()) / 1000.0
                    except (OSError, ValueError):
                        pass
                p_file = hwmon / "power1_average"
                if not p_file.exists():
                    p_file = hwmon / "power1_input"
                if p_file.exists():
                    try:
                        power_w = int(p_file.read_text().strip()) / 1_000_000.0
                    except (OSError, ValueError):
                        pass
                pwm_file = hwmon / "pwm1"
                pwm_max = hwmon / "pwm1_max"
                if pwm_file.exists():
                    try:
                        max_val = int(pwm_max.read_text().strip()) if pwm_max.exists() else 255
                        fan_pct = (int(pwm_file.read_text().strip()) / max(1, max_val)) * 100.0
                    except (OSError, ValueError):
                        pass
                break

        profile = match_gpu_profile(name)
        gpus.append(
            GpuDevice(
                index=idx,
                name=name,
                vendor="amd",
                vram_mb=vram_mb,
                temperature_c=round(temp_c, 1),
                power_watts=round(power_w, 1),
                fan_pct=round(fan_pct, 1),
                utilization_pct=round(util_pct, 1),
                driver="amdgpu",
                profile_id=profile.id if profile else None,
            )
        )
    return gpus


def detect_amd_gpus() -> List[GpuDevice]:
    """Query AMD GPUs via rocm-smi or Linux sysfs fallback."""
    if shutil.which("rocm-smi"):
        try:
            proc = subprocess.run(
                ["rocm-smi", "--showproductname", "--showtemp", "--showpower", "--showfan", "--showuse", "--json"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                parsed = parse_rocm_smi_json(proc.stdout)
                if parsed:
                    return parsed
        except (OSError, subprocess.SubprocessError):
            pass
    return detect_amd_gpus_sysfs()


def detect_cpu() -> CpuInfo:
    """Read Linux CPU model, logical core count, 1-minute load average, and temperature."""
    model = "Linux CPU"
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        try:
            for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.lower().startswith("model name"):
                    _, val = line.split(":", 1)
                    model = val.strip()
                    break
        except OSError:
            pass

    cores = os.cpu_count() or 1
    try:
        load_1m = round(os.getloadavg()[0], 2)
    except OSError:
        load_1m = 0.0

    temp_c = _read_cpu_temp_c()
    return CpuInfo(model=model, logical_cores=cores, load_1m=load_1m, temperature_c=round(temp_c, 1))


def _read_cpu_temp_c() -> float:
    """Read CPU package temperature from Linux hwmon or thermal zones."""
    hwmon_root = Path("/sys/class/hwmon")
    preferred_drivers = ("coretemp", "k10temp", "zenpower", "acpitz")
    if hwmon_root.exists():
        candidates: List[tuple[int, float]] = []
        for hwmon in hwmon_root.glob("hwmon*"):
            name_file = hwmon / "name"
            temp_file = hwmon / "temp1_input"
            if not name_file.exists() or not temp_file.exists():
                continue
            try:
                drv = name_file.read_text().strip().lower()
                val = int(temp_file.read_text().strip()) / 1000.0
                if 5.0 <= val <= 120.0:
                    prio = preferred_drivers.index(drv) if drv in preferred_drivers else 99
                    candidates.append((prio, val))
            except (OSError, ValueError):
                continue
        if candidates:
            candidates.sort(key=lambda x: x[0])
            return candidates[0][1]

    thermal_root = Path("/sys/class/thermal")
    if thermal_root.exists():
        for zone in sorted(thermal_root.glob("thermal_zone*")):
            t_file = zone / "temp"
            if not t_file.exists():
                continue
            try:
                val = int(t_file.read_text().strip()) / 1000.0
                if 5.0 <= val <= 120.0:
                    return val
            except (OSError, ValueError):
                continue
    return 0.0


def build_virtual_gpus(profile_id: str, count: int) -> List[GpuDevice]:
    """Create simulated GPU entries when a user selects a manual GPU profile."""
    profile: Optional[GpuProfile] = GPU_PROFILES.get(profile_id)
    if not profile:
        return []
    return [
        GpuDevice(
            index=i,
            name=profile.name,
            vendor=profile.vendor,
            vram_mb=profile.vram_gb * 1024,
            temperature_c=58.0,
            power_watts=0.0,
            fan_pct=42.0,
            utilization_pct=0.0,
            driver="profile",
            profile_id=profile.id,
            simulated=True,
        )
        for i in range(max(1, count))
    ]


def collect_hardware_snapshot(
    manual_gpu_profile: str = "auto",
    manual_gpu_count: int = 1,
) -> HardwareSnapshot:
    """Collect full Linux CPU + NVIDIA/AMD GPU hardware snapshot."""
    cpu = detect_cpu()
    has_nv = bool(shutil.which("nvidia-smi"))
    has_rocm = bool(shutil.which("rocm-smi"))

    if manual_gpu_profile and manual_gpu_profile != "auto" and manual_gpu_profile in GPU_PROFILES:
        gpus = build_virtual_gpus(manual_gpu_profile, manual_gpu_count)
    else:
        gpus = detect_nvidia_gpus() + detect_amd_gpus()
        # Re-index sequentially across mixed rigs
        for i, gpu in enumerate(gpus):
            gpu.index = i

    return HardwareSnapshot(
        cpu=cpu,
        gpus=gpus,
        has_nvidia_smi=has_nv,
        has_rocm_smi=has_rocm,
    )
