"""What this computer has that matters for running a local model: memory, graphics card(s), free disk for models.

`probe()` returns a plain dict and never raises: whatever it could not read becomes a line in "notes". Standard
library only (ctypes, winreg, subprocess with fixed arguments); no network. The reading is done by a `System` object, so
tests hand in a fake one. The ratings that use this are in caezen_local_fit.py.
"""
import os
import platform
import re
import shutil
import subprocess
import sys

GB = 1024 ** 3
DISPLAY_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
NVIDIA_SMI = ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]
SKIP_ADAPTER = re.compile(r"microsoft (basic|remote|hyper-v)|remote display|virtual|indirect display|parsec|displaylink", re.I)
INTEGRATED = re.compile(r"intel.*(uhd|iris|hd graphics|arc\(tm\) graphics|arc graphics)|radeon\(tm\) graphics|radeon(?!.*\b(rx|pro|vii)\b).*vega|radeon \d{3}m\b", re.I)
INTEGRATED_BELOW = 1 * GB  # less dedicated memory than this: it is shared memory in all but name


def is_integrated(name: str, vram: int, known: bool = True) -> bool:
    """Shared-memory graphics, by name, or by having under 1 GB of its own. When the memory could not be read only the
    name decides: a missing figure says nothing about the card."""
    return bool(INTEGRATED.search(name or "")) or (known and vram < INTEGRATED_BELOW)


def _gpu(name: str, vram: int, **more) -> dict:
    return {"name": " ".join(str(name).split())[:80], "vram": int(vram), "integrated": is_integrated(name, vram, more.get("vram_known", True)),
            "unified": False, **more}


def _number(value):
    """A registry value as an integer: REG_QWORD/REG_DWORD arrive as int, REG_BINARY as little-endian bytes."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, (bytes, bytearray)) and value:
        return int.from_bytes(bytes(value)[:8], "little")
    return None


def registry_gpus(winreg) -> list:
    """The display adapters in the Windows registry. `winreg` is the module, or a fake with the same four calls."""
    gpus = []
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, DISPLAY_CLASS) as base:
        index = 0
        while True:
            try:
                sub = winreg.EnumKey(base, index)
            except OSError:
                break
            index += 1
            if not sub.isdigit():  # "Configuration", "Properties"
                continue
            try:
                with winreg.OpenKey(base, sub) as key:
                    name = winreg.QueryValueEx(key, "DriverDesc")[0]
                    vram = None
                    for field in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                        try:
                            vram = _number(winreg.QueryValueEx(key, field)[0])
                        except OSError:
                            continue
                        if vram:
                            break
            except OSError:
                continue
            if not isinstance(name, str) or SKIP_ADAPTER.search(name):
                continue
            gpus.append(_gpu(name, vram or 0, vram_known=bool(vram)))
    return gpus


NVSMI_FALLBACK = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe")


def nvidia_gpus(run, which=shutil.which) -> list:
    """Graphics cards that nvidia-smi reports (its memory figure is the reliable one), [] when it is not there."""
    exe = which("nvidia-smi") or (NVSMI_FALLBACK if os.path.isfile(NVSMI_FALLBACK) else "")  # never the current folder
    if not exe:
        return []
    try:
        done = run([exe] + NVIDIA_SMI[1:], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3,
                   stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    if done.returncode != 0:
        return []
    found = []
    for line in (done.stdout or "").splitlines():
        name, _, mib = line.rpartition(",")
        if name.strip() and mib.strip().isdigit():
            found.append(_gpu(name.strip(), int(mib) * 1024 * 1024, vram_known=True))
    return found


def models_folder(env=None) -> str:
    """Where Ollama keeps its models (OLLAMA_MODELS, else ~/.ollama/models), or the nearest folder above it that exists."""
    env = os.environ if env is None else env
    path = os.path.abspath(env.get("OLLAMA_MODELS") or os.path.join(os.path.expanduser("~"), ".ollama", "models"))
    while not os.path.isdir(path) and os.path.dirname(path) != path:
        path = os.path.dirname(path)
    return path


class System:
    """The real readings. Each returns None (or []) when it cannot read, and the caller turns that into a note."""

    def os_name(self) -> str:
        return {"win32": "Windows", "darwin": "macOS"}.get(sys.platform, "Linux" if sys.platform.startswith("linux") else sys.platform)

    def memory(self):
        """(total, available) bytes."""
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong), ("page_avail", ctypes.c_ulonglong),
                            ("virt_total", ctypes.c_ulonglong), ("virt_avail", ctypes.c_ulonglong), ("ext", ctypes.c_ulonglong)]
            status = Status()
            status.length = ctypes.sizeof(Status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return None
            return status.total, status.avail
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=3, stdin=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
            return (int(out), None) if out.isdigit() else None
        fields = {}
        with open("/proc/meminfo", encoding="ascii", errors="replace") as handle:
            for line in handle:
                key, _, rest = line.partition(":")
                parts = rest.split()
                if parts and parts[0].isdigit():
                    fields[key] = int(parts[0]) * 1024
        return (fields["MemTotal"], fields.get("MemAvailable")) if "MemTotal" in fields else None

    def gpus(self, notes: list) -> list:
        found = []
        if sys.platform == "win32":
            import winreg
            try:
                found = registry_gpus(winreg)
            except OSError:
                notes.append("Couldn't read the graphics card from Windows.")
        elif sys.platform == "darwin":
            if platform.machine() == "arm64":  # Apple silicon: one pool of memory shared by the processor and the GPU
                return [{"name": "Apple silicon", "vram": 0, "integrated": False, "unified": True, "vram_known": True}]
            notes.append("Couldn't read the graphics card on this Mac.")
        else:
            found = amdgpu_gpus()
            if not found:
                notes.append("Couldn't read the graphics card on this system.")
        smi = nvidia_gpus(subprocess.run)
        if smi:
            found = [g for g in found if "nvidia" not in g["name"].lower()] + smi
        return found

    def free_disk(self, path: str):
        return shutil.disk_usage(path).free

    def models_folder(self) -> str:
        return models_folder()


def amdgpu_gpus() -> list:
    """Linux: dedicated memory that the amdgpu driver reports in sysfs."""
    found = []
    base = "/sys/class/drm"
    try:
        cards = sorted(c for c in os.listdir(base) if re.fullmatch(r"card\d+", c))
    except OSError:
        return found
    for card in cards:
        try:
            with open(f"{base}/{card}/device/mem_info_vram_total", encoding="ascii") as handle:
                found.append(_gpu("AMD graphics card", int(handle.read().strip()), vram_known=True))
        except (OSError, ValueError):
            continue
    return found


def probe(system=None) -> dict:
    """{"os", "ram_total", "ram_available", "gpus": [{"name", "vram", "integrated", "unified"}], "disk_free", "notes": []}.
    A value that could not be read is None (ram, disk) and says why in "notes"."""
    system = system or System()
    notes = []
    hw = {"os": "", "ram_total": None, "ram_available": None, "gpus": [], "disk_free": None, "notes": notes, "remote": False}

    def attempt(what, fn):
        try:
            return fn()
        except Exception:  # a reading must never take the wizard down; the note says what is missing
            notes.append(f"Couldn't read {what}.")
            return None
    hw["os"] = attempt("the operating system", system.os_name) or ""
    mem = attempt("the memory", system.memory)
    if mem:
        hw["ram_total"], hw["ram_available"] = mem
    elif mem is None and not any("memory" in n for n in notes):
        notes.append("Couldn't read the memory.")
    hw["gpus"] = attempt("the graphics card", lambda: system.gpus(notes)) or []
    folder = attempt("the models folder", system.models_folder)
    if folder:
        free = attempt("the free disk space", lambda: system.free_disk(folder))
        hw["disk_free"] = free
    elif folder is None and not any("models folder" in n for n in notes):
        notes.append("Couldn't find the models folder.")
    for gpu in hw["gpus"]:
        if not gpu.get("vram_known", True):
            notes.append(f"Couldn't read the memory of {gpu['name']}.")
    return hw
