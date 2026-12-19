"""処理中の PC への負荷（設定 load。確認事項 174 回目）。

自動判定と追加学習は、このプロセスの中で CPU を使い切る計算で、Windows の電力の絞り込みからも外してある（paths.no_power_throttling。確認事項 151 回目）。
デスクトップでは速いが、ノート PC では、全部のコアが埋まって、処理の間、PC 全体が重くなる（熱で周波数も落ちる）。そこで、使うコアの数を決められるようにする。

  load = "auto"（既定）: コアを少し空ける。ノート PC（バッテリーのある PC）では 4 分の 1（最低 2 個）、それ以外では 1 個（4 コア以上のとき）
         "light"       : コアの半分だけを使う。一度にモデルに入れる枚数も 4 までにする
         "full"        : 全部のコアを使う（v0.4.2 までと同じ）

空けるのは、torch の計算に使うスレッドの数（torch.set_num_threads）。プロセスの優先度は下げない: P コアと E コアが混ざった CPU では、
優先度が「通常以下」のプロセスが E コアだけに回される（何倍も遅くなる）ことがあるため（確認事項 151 回目に測った PC でも、優先度でコアの割り当てが変わった）。
OpenCV の並列の数は変えない: MegaDetector を読み込むと、yolov5 / ultralytics が cv2.setNumThreads(0)（並列なし）にするので、検出の間は、もともと並列でない。
yolov5 は、読み込まれたときに環境変数 OMP_NUM_THREADS も書く。利用者がスレッドの数を決めているかどうかは、このモジュールを読み込んだとき（起動のとき）の環境変数で見る。
GPU（CUDA）のメモリが小さい PC では、一度にモデルに入れる枚数を減らす（メモリが足りなくなると、NVIDIA のドライバが PC のメモリに溢れさせて、PC ごと重くなるため）。

計算の結果は、スレッドの数を変えても、最後の層の丸めの誤差（float32 の 7〜8 桁め）のほかは変わらない（torch 2.16 の CPU 版で確かめた。畳み込みはビット単位で同じ。
最後の全結合だけが 1e-9 ほど違う）。CPU では、一度に入れる枚数を変えても、結果はビット単位で同じだった。

torch を読み込まずに使える（画面に出す見積もり plan は、torch がなければ OS のコア数から出す）。
"""
from __future__ import annotations

import logging
import os
import sys

from .lang import T

log = logging.getLogger(__name__)

LEVELS = ("auto", "light", "full")
THREAD_ENV = ("OMP_NUM_THREADS", "MKL_NUM_THREADS")      # 利用者がスレッドの数を決めていれば、それに従う（変えない）
_ENV_AT_START = {k: os.environ.get(k) for k in THREAD_ENV}       # 起動のときの値（あとで yolov5 が OMP_NUM_THREADS を書くので、いまの値では見ない）
GIB = 1024 ** 3
_base_threads: int | None = None        # torch がはじめに決めていたスレッドの数（このプロセスで、変える前の値）
_battery: list = []                     # has_battery の結果（1 回だけ調べる）


def level_of(settings) -> str:
    v = str((settings or {}).get("load") or "auto").strip().lower()
    return v if v in LEVELS else "auto"


# ---------- PC の様子 ----------
def has_battery() -> bool | None:
    """バッテリーのある PC（ノート PC）か。分からなければ None。結果は覚えておく"""
    if _battery:
        return _battery[0]
    r: bool | None = None
    try:
        if sys.platform.startswith("win"):
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                            ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
            st = Status()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
                r = None if st.BatteryFlag == 255 else not (st.BatteryFlag & 128)       # 128 = バッテリーなし、255 = 不明
        elif sys.platform == "darwin":
            import subprocess
            out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5).stdout
            r = "InternalBattery" in out
        else:
            base = "/sys/class/power_supply"
            if os.path.isdir(base):
                r = False
                for name in os.listdir(base):
                    try:
                        with open(os.path.join(base, name, "type"), encoding="utf-8") as fh:
                            if fh.read().strip().lower() == "battery":
                                r = True
                    except OSError:
                        pass
    except Exception:
        r = None
    _battery.append(r)
    return r


def memory_info() -> dict | None:
    """PC のメモリ（バイト）: dict(total, available)。読めなければ None"""
    try:
        if sys.platform.startswith("win"):
            import ctypes

            class Mem(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = Mem()
            m.dwLength = ctypes.sizeof(Mem)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return dict(total=int(m.ullTotalPhys), available=int(m.ullAvailPhys))
            return None
        if sys.platform == "darwin":
            import subprocess
            total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout.strip())
            vm = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
            page = 4096
            pages = 0
            for ln in vm.splitlines():
                if "page size of" in ln:
                    page = int("".join(c for c in ln.split("page size of")[1] if c.isdigit()) or 4096)
                for key in ("Pages free", "Pages inactive", "Pages speculative"):
                    if ln.startswith(key):
                        pages += int("".join(c for c in ln.split(":")[1] if c.isdigit()) or 0)
            return dict(total=total, available=pages * page)
        info = {}
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for ln in fh:
                k, _, v = ln.partition(":")
                if k in ("MemTotal", "MemAvailable"):
                    info[k] = int(v.split()[0]) * 1024
        return dict(total=info["MemTotal"], available=info.get("MemAvailable", 0)) if "MemTotal" in info else None
    except Exception:
        return None


# ---------- 決まり ----------
def threads_for(base: int, level: str, laptop: bool | None) -> int:
    """使うスレッドの数。base = torch がはじめに決めていた数（ふつうは、コアの数）"""
    base = max(1, int(base))
    if level == "full":
        return base
    if level == "light":
        return max(1, base // 2)
    if laptop:                                   # ノート PC: 4 分の 1（最低 2 個）を空ける。4 コア → 2、6 → 4、8 → 6、10 → 8、12 → 9、16 → 12
        return base - max(2, base // 4) if base >= 4 else max(1, base - 1)
    return base - 1 if base >= 4 else base      # それ以外: 1 個空ける（4 コア以上のとき）


def batch_cap_for(level: str, device: str | None, vram_total: int | None) -> int | None:
    """一度にモデルに入れる枚数の上限（なければ None = 設定のまま）。
    GPU（CUDA）のメモリが小さいとき: 3.5 GiB 未満は 2、6.5 GiB 未満は 4（8 GB 以上の GPU は、そのまま）。「控えめ」は、どの機器でも 4 まで。「全力」は付けない"""
    if level == "full":
        return None
    cap = 4 if level == "light" else None
    if device == "cuda" and vram_total:
        v = 2 if vram_total < 3.5 * GIB else (4 if vram_total < 6.5 * GIB else None)
        if v is not None:
            cap = v if cap is None else min(cap, v)
    return cap


def _torch_loaded():
    return sys.modules.get("torch")


def base_threads() -> tuple[int, bool]:
    """(はじめのスレッドの数, torch から読めたか)。torch をまだ読み込んでいなければ、OS のコアの数（論理）から見積もる"""
    global _base_threads
    if _base_threads is not None:
        return _base_threads, True
    tc = _torch_loaded()
    if tc is not None:
        try:
            _base_threads = max(1, int(tc.get_num_threads()))
            return _base_threads, True
        except Exception:
            pass
    return max(1, int(os.cpu_count() or 1)), False


def plan(settings, device: str | None = None, vram_total: int | None = None) -> dict:
    """いまの設定で、何をどれだけ使うか（何も変えない。画面と記録に出す）"""
    level = level_of(settings)
    laptop = has_battery()
    base, exact = base_threads()
    fixed = next((k for k in THREAD_ENV if _ENV_AT_START.get(k)), None)
    threads = base if fixed else threads_for(base, level, laptop)
    try:
        bs = max(1, int((settings or {}).get("batch_size") or 8))
    except (TypeError, ValueError):
        bs = 8
    cap = batch_cap_for(level, device, vram_total)
    return dict(level=level, laptop=laptop, cores=base, cores_exact=exact, threads=threads, threads_env=fixed, logical=int(os.cpu_count() or 0),
                batch_size=bs, batch=min(bs, cap) if cap else bs, batch_cap=cap, device=device, vram_total=vram_total, memory=memory_info())


def apply(settings, device: str | None = None, vram_total: int | None = None) -> dict:
    """自動判定・追加学習を始めるときに呼ぶ: 計算に使うスレッドの数を、設定のとおりにする。返り値は plan と同じ（threads は、実際にした数）。
    torch がなければ（偽のモデルでの試験）、何もしない。環境変数でスレッドの数が決めてあれば、変えない"""
    tc = _torch_loaded()
    if tc is None:
        try:
            import importlib.util
            if importlib.util.find_spec("torch") is not None and not os.environ.get("TRAPNOTE_FAKE_ML"):
                import torch as tc      # noqa: F811
        except Exception:
            tc = None
    p = plan(settings, device, vram_total)
    if tc is None or p["threads_env"]:
        return p
    try:
        if int(tc.get_num_threads()) != p["threads"]:
            tc.set_num_threads(int(p["threads"]))
        p["threads"] = int(tc.get_num_threads())
    except Exception as e:
        log.warning(T("スレッドの数を変えられません: %s", "Could not set the number of threads: %s"), e)
    return p


def describe(p: dict) -> str:
    """記録に出す 1 行"""
    gb = lambda b: f"{b / GIB:.1f} GB"   # noqa: E731
    name = {"auto": T("自動", "automatic"), "light": T("控えめ", "light"), "full": T("全力", "full")}[p["level"]]
    kind = T("ノート PC", "laptop") if p["laptop"] else (T("バッテリーなし", "no battery") if p["laptop"] is False else T("種類は不明", "kind unknown"))
    parts = [T(f"負荷: {name}（{kind}）", f"load: {name} ({kind})"),
             T(f"CPU {p['cores']} コアのうち {p['threads']} スレッド", f"{p['threads']} threads of {p['cores']} cores") + (T(f"（{p['threads_env']} に従う）", f" (set by {p['threads_env']})") if p["threads_env"] else "")]
    if p.get("memory"):
        parts.append(T(f"メモリ {gb(p['memory']['total'])}（空き {gb(p['memory']['available'])}）", f"memory {gb(p['memory']['total'])} ({gb(p['memory']['available'])} available)"))
    if p.get("vram_total"):
        parts.append(T(f"GPU のメモリ {gb(p['vram_total'])}", f"GPU memory {gb(p['vram_total'])}"))
    if p["batch"] != p["batch_size"]:
        parts.append(T(f"一度に入れる枚数 {p['batch_size']} → {p['batch']}", f"batch size {p['batch_size']} -> {p['batch']}"))
    return T("、", ", ").join(parts)
