"""Tests for the hardware reading and the ratings: fakes only (no real registry, ctypes or nvidia-smi), invented data."""
import subprocess

import pytest

import caezen_local_fit as fit
import caezen_local_hardware as hardware
from caezen_local_hardware import GB, probe


class FakeSystem:
    def __init__(self, memory=(16 * GB, 9 * GB), gpus=(), disk=100 * GB, os_name="Windows", folder="/models"):
        self._memory, self._gpus, self._disk, self._os, self._folder = memory, list(gpus), disk, os_name, folder

    def os_name(self):
        return self._os

    def memory(self):
        if isinstance(self._memory, Exception):
            raise self._memory
        return self._memory

    def gpus(self, notes):
        return self._gpus

    def free_disk(self, path):
        if isinstance(self._disk, Exception):
            raise self._disk
        return self._disk

    def models_folder(self):
        return self._folder


def card(name, gb, **more):
    return {"name": name, "vram": int(gb * GB), "integrated": hardware.is_integrated(name, int(gb * GB)), "unified": False, **more}


# ----- probe -----

def test_probe_collects_plain_values():
    hw = probe(FakeSystem(gpus=[card("Invented RTX 9000", 12)]))
    assert hw["ram_total"] == 16 * GB and hw["ram_available"] == 9 * GB and hw["disk_free"] == 100 * GB and hw["os"] == "Windows"
    assert hw["gpus"][0]["vram"] == 12 * GB and not hw["gpus"][0]["integrated"] and hw["notes"] == []


def test_probe_never_raises_and_says_what_is_missing():
    hw = probe(FakeSystem(memory=OSError("denied"), disk=OSError("gone")))
    assert hw["ram_total"] is None and hw["disk_free"] is None
    assert any("memory" in n for n in hw["notes"]) and any("disk" in n for n in hw["notes"])
    assert probe(FakeSystem(memory=None))["notes"] == ["Couldn't read the memory."]


def test_probe_notes_a_card_whose_memory_could_not_be_read():
    hw = probe(FakeSystem(gpus=[{"name": "Odd card", "vram": 0, "integrated": True, "unified": False, "vram_known": False}]))
    assert any("Odd card" in n for n in hw["notes"])


@pytest.mark.parametrize("name,gb,integrated", [
    ("Intel(R) UHD Graphics 770", 0.125, True), ("Intel(R) Iris(R) Xe Graphics", 0.5, True), ("Intel(R) Arc(TM) Graphics", 0.1, True),
    ("AMD Radeon(TM) Graphics", 0.5, True), ("AMD Radeon(TM) Vega 8 Graphics", 2, True), ("AMD Radeon 780M Graphics", 4, True),
    ("Invented RTX 9000", 12, False), ("Intel(R) Arc(TM) A770 Graphics", 16, False), ("Invented card", 0.5, True),
    ("AMD Radeon RX Vega 56", 8, False), ("AMD Radeon RX Vega 64", 8, False), ("AMD Radeon Pro W7800 Graphics", 32, False),
    ("AMD Radeon VII", 16, False), ("AMD Radeon RX 580 Series", 8, False), ("AMD Radeon RX 7900 XTX", 24, False),
    ("AMD Radeon Vega 8 Graphics", 2, True), ("Intel(R) Iris(R) Xe Graphics", 2, True), ("Intel(R) HD Graphics 530", 1, True),
    ("Intel(R) Arc(TM) Graphics", 2, True)])
def test_integrated_graphics_are_recognised(name, gb, integrated):
    assert hardware.is_integrated(name, int(gb * GB)) is integrated


class FakeKey:
    def __init__(self, values, children=()):
        self.values, self.children = values, list(children)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeWinreg:
    HKEY_LOCAL_MACHINE = "HKLM"

    def __init__(self, adapters):
        self.base = FakeKey({}, ["Configuration", *(f"{i:04d}" for i in range(len(adapters))), "Properties"])
        self.subs = {f"{i:04d}": FakeKey(a) for i, a in enumerate(adapters)}

    def OpenKey(self, parent, name):
        if name == hardware.DISPLAY_CLASS:
            return self.base
        if name in self.subs:
            return self.subs[name]
        raise OSError(name)

    def EnumKey(self, key, i):
        try:
            return key.children[i]
        except IndexError:
            raise OSError("done") from None

    def QueryValueEx(self, key, name):
        if name not in key.values:
            raise OSError(name)
        return key.values[name], 0


def test_registry_gpus_read_qword_dword_and_bytes_and_skip_virtual_adapters():
    reg = FakeWinreg([
        {"DriverDesc": "Invented RTX 9000", "HardwareInformation.qwMemorySize": 12 * GB},
        {"DriverDesc": "Invented old card", "HardwareInformation.MemorySize": (2 * GB).to_bytes(4, "little")},
        {"DriverDesc": "Microsoft Basic Display Adapter", "HardwareInformation.qwMemorySize": 0},
        {"DriverDesc": "Intel(R) UHD Graphics"},
        {"DriverDesc": 7},
    ])
    gpus = hardware.registry_gpus(reg)
    assert [(g["name"], g["vram"], g["integrated"]) for g in gpus] == [
        ("Invented RTX 9000", 12 * GB, False), ("Invented old card", 2 * GB, False), ("Intel(R) UHD Graphics", 0, True)]
    assert gpus[2]["vram_known"] is False


def test_nvidia_smi_reading_uses_fixed_arguments_and_survives_failure():
    seen = []

    def run(cmd, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "Invented RTX 9000, 12288\nbroken line\n", "")

    def missing(cmd, **kw):
        raise FileNotFoundError()
    gpus = hardware.nvidia_gpus(run, which=lambda name: "C:/found/nvidia-smi.exe")
    assert [(g["name"], g["vram"]) for g in gpus] == [("Invented RTX 9000", 12288 * 1024 * 1024)]
    assert seen == [["C:/found/nvidia-smi.exe"] + hardware.NVIDIA_SMI[1:]]  # the path PATH found, fixed arguments
    found = lambda name: "nvidia-smi"  # noqa: E731
    assert hardware.nvidia_gpus(missing, which=found) == []
    assert hardware.nvidia_gpus(lambda cmd, **kw: subprocess.CompletedProcess(cmd, 9, "", ""), which=found) == []
    assert hardware.nvidia_gpus(lambda cmd, **kw: (_ for _ in ()).throw(UnicodeDecodeError("utf-8", b"", 0, 1, "bad")), which=found) == []


def test_models_folder_uses_ollama_models_then_the_nearest_existing_parent(tmp_path):
    assert hardware.models_folder({"OLLAMA_MODELS": str(tmp_path)}) == str(tmp_path)
    assert hardware.models_folder({"OLLAMA_MODELS": str(tmp_path / "a" / "b")}) == str(tmp_path)


def test_the_real_probe_does_not_raise():
    hw = probe()
    assert isinstance(hw["notes"], list) and (hw["ram_total"] is None or hw["ram_total"] > 0)


# ----- ratings -----

def hw_of(ram, *gpus, **more):
    return {"ram_total": int(ram * GB), "gpus": list(gpus), "disk_free": 50 * GB, "notes": [], **more}


def test_rating_thresholds():
    big = hw_of(32, card("Invented RTX 9000", 12))
    assert fit.rate(int(5.2 * GB), big) == "fast"  # needs 5.2*1.2+0.75 = 6.99 GB
    assert fit.rate(int(9.0 * GB), big) == "fast"  # 11.55 GB still fits 12
    assert fit.rate(int(9.5 * GB), big) == "slow"  # 12.15 GB does not, but fits 32 - 4
    assert fit.rate(int(22 * GB), big) == "slow"  # 27.15 GB fits in 28
    assert fit.rate(int(24 * GB), big) == "too_big"  # 29.55 GB > 28


def test_integrated_graphics_rate_as_the_processor():
    hw = hw_of(16, card("Intel(R) UHD Graphics", 0.5))
    assert fit.rate(int(2.6 * GB), hw) == "slow"  # never "fast" on shared memory
    assert fit.rate(int(9.3 * GB), hw) == "slow"  # 11.9 GB just fits 16 - 4
    assert fit.rate(int(10 * GB), hw) == "too_big"  # 12.75 GB does not


def test_apple_silicon_unified_memory_counts_as_the_graphics_card():
    hw = hw_of(32, {"name": "Apple silicon", "vram": 0, "integrated": False, "unified": True})
    assert fit.rate(int(9.3 * GB), hw) == "fast"  # 11.9 GB <= 24
    assert fit.rate(int(20 * GB), hw) == "slow"


def test_missing_values_rate_unknown():
    assert fit.rate(0, hw_of(16)) == "unknown" and fit.rate(None, hw_of(16)) == "unknown" and fit.rate(1, None) == "unknown"
    assert fit.rate(int(2 * GB), {"ram_total": None, "gpus": []}) == "unknown"
    unread = hw_of(16, {"name": "Odd", "vram": 0, "integrated": True, "unified": False, "vram_known": False})
    assert fit.rate(int(20 * GB), unread) == "unknown"  # the card might hold it
    assert fit.rate(int(2 * GB), unread) == "slow"


def test_a_card_with_unreadable_memory_is_not_called_integrated_and_is_not_rated_on_a_guess():
    gpus = hardware.registry_gpus(FakeWinreg([{"DriverDesc": "Invented RTX 9000"}]))
    assert gpus[0]["integrated"] is False and gpus[0]["vram_known"] is False
    hw = hw_of(16, *gpus)
    assert fit.rate(int(20 * GB), hw) == "unknown" and fit.rate(int(2 * GB), hw) == "slow"
    assert "depends on its graphics card" in fit.fit(int(2 * GB), hw)["hint"]


def test_no_card_listed_because_the_reading_failed_is_not_no_card():
    failed = hw_of(16, notes=["Couldn't read the graphics card."])
    assert fit.rate(int(20 * GB), failed) == "unknown"
    assert fit.rate(int(20 * GB), hw_of(16)) == "too_big"  # a clean reading with no card really is no card


def test_fit_has_text_for_every_rating():
    for size in (2, 6, 40):
        got = fit.fit(int(size * GB), hw_of(16, card("Invented RTX 9000", 8)))
        assert got["label"] in ("Fast", "Works, slower", "Too big") and got["hint"].endswith(".")
    assert fit.fit(None, None) == {"rating": "unknown", "label": "Unknown", "hint": "Not enough is known to say."}


def test_remote_choice_drives_the_same_ratings():
    hw = fit.remote_hardware("8", "32")
    assert hw["remote"] and fit.rate(int(4 * GB), hw) == "fast" and fit.rate(int(10 * GB), hw) == "slow"
    none = fit.remote_hardware("none", "16")
    assert fit.rate(int(2.6 * GB), none) == "slow" and fit.rate(int(14 * GB), none) == "too_big"
    unsure = fit.remote_hardware("unknown", "16")
    assert fit.rate(int(14 * GB), unsure) == "unknown" and fit.rate(int(2.6 * GB), unsure) == "slow"
    assert "graphics card" in fit.fit(int(2.6 * GB), unsure)["hint"]
    assert fit.rate(int(2.6 * GB), fit.remote_hardware("unknown", "unknown")) == "unknown"
    assert fit.remote_hardware("99", "16") is None and fit.remote_hardware("8", "-1") is None


def test_disk_warning_needs_the_download_plus_a_gigabyte():
    assert fit.disk_warning(5 * GB, 7 * GB) == "" and fit.disk_warning(5 * GB, None) == "" and fit.disk_warning(None, 1) == ""
    warning = fit.disk_warning(int(5.2 * GB), 3 * GB)
    assert "3.0 GB is free" in warning and "5.2 GB" in warning
    assert fit.disk_warning(5 * GB, 5 * GB + GB - 1) != ""


@pytest.mark.parametrize("size,vram,text", [
    (1000, 1000, "Ran fully on the graphics card"), (1000, 995, "Ran fully on the graphics card"),
    (1000, 600, "Ran partly on the graphics card (60%)"), (1000, 0, "Ran on the processor"),
    (0, 0, "Couldn't tell where it ran"), (None, 5, "Couldn't tell where it ran"), (1000, -1, "Couldn't tell where it ran"),
    (1000, None, "Couldn't tell where it ran"), (1000, True, "Couldn't tell where it ran")])
def test_placement_wording(size, vram, text):
    assert fit.placement(size, vram) == text
