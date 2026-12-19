"""処理中の PC への負荷（設定 load。trapnote/sysload.py。確認事項 174 回目）。

自動判定と追加学習は CPU を使い切る計算なので、ノート PC では、処理の間、PC 全体が重くなる。使うコア（torch のスレッド）の数を、設定で決める:
auto = 少し空ける（ノート PC では 4 分の 1・最低 2 個、ほかは 1 個）/ light = 半分 / full = 全部（v0.4.2 までと同じ）。
GPU のメモリが小さい PC では、一度にモデルに入れる枚数を減らす。プロセスの優先度は変えない（E コアだけに回されることがあるため）。
"""
from __future__ import annotations

import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from trapnote import config, detect, sysload  # noqa: E402

GIB = 1024 ** 3


def test_threads_for():
    laptop = {1: 1, 2: 1, 3: 2, 4: 2, 6: 4, 8: 6, 10: 8, 12: 9, 14: 11, 16: 12, 24: 18}
    other = {1: 1, 2: 2, 3: 3, 4: 3, 6: 5, 8: 7, 12: 11, 16: 15}
    for base, want in laptop.items():
        assert sysload.threads_for(base, "auto", True) == want, base                 # ノート PC: 4 分の 1（最低 2 個）を空ける
    for base, want in other.items():
        assert sysload.threads_for(base, "auto", False) == want, base                # それ以外: 1 個空ける（4 コア以上）
        assert sysload.threads_for(base, "auto", None) == want, base                 # 種類が分からなければ、ノート PC でない扱い
    for base in (1, 2, 4, 8, 12, 20):
        assert sysload.threads_for(base, "full", True) == base                       # 全力: 変えない（v0.4.2 までと同じ）
        assert sysload.threads_for(base, "light", False) == max(1, base // 2)        # 控えめ: 半分
        assert 1 <= sysload.threads_for(base, "auto", True) <= base


def test_batch_cap_for():
    assert sysload.batch_cap_for("auto", "cuda", 8 * GIB) is None                    # 8 GB 以上の GPU は、そのまま（論文の事例の PC = RTX 3070）
    assert sysload.batch_cap_for("auto", "cuda", int(7.9 * GIB)) is None
    assert sysload.batch_cap_for("auto", "cuda", 6 * GIB) == 4
    assert sysload.batch_cap_for("auto", "cuda", 4 * GIB) == 4
    assert sysload.batch_cap_for("auto", "cuda", 2 * GIB) == 2
    assert sysload.batch_cap_for("auto", "cpu", None) is None and sysload.batch_cap_for("auto", "mps", None) is None
    assert sysload.batch_cap_for("light", "cpu", None) == 4 and sysload.batch_cap_for("light", "cuda", 2 * GIB) == 2
    assert sysload.batch_cap_for("full", "cuda", 2 * GIB) is None                    # 全力: 上限を付けない


def test_level_and_default():
    assert config.DEFAULTS["load"] == "auto"
    assert sysload.level_of({}) == "auto" and sysload.level_of({"load": "LIGHT"}) == "light" and sysload.level_of({"load": "x"}) == "auto" and sysload.level_of(None) == "auto"


def test_memory_and_battery_do_not_fail():
    m = sysload.memory_info()
    assert m is None or (m["total"] > 0 and 0 <= m["available"] <= m["total"])
    assert sysload.has_battery() in (True, False, None)


class FakeTorch(types.SimpleNamespace):
    """torch の代わり（スレッドの数だけ）"""

    def __init__(self, n):
        super().__init__(n=n, calls=[])

    def get_num_threads(self):
        return self.n

    def set_num_threads(self, n):
        self.calls.append(n)
        self.n = n


@pytest.fixture()
def fake_torch(monkeypatch):
    ft = FakeTorch(12)
    monkeypatch.setitem(sys.modules, "torch", ft)
    monkeypatch.setattr(sysload, "_base_threads", None)
    monkeypatch.setattr(sysload, "_ENV_AT_START", {k: None for k in sysload.THREAD_ENV})
    monkeypatch.setattr(sysload, "_battery", [True])
    return ft


def test_apply_sets_threads(fake_torch):
    p = sysload.apply({"load": "auto", "batch_size": 8}, "cpu", None)
    assert (p["cores"], p["threads"], p["laptop"], p["batch"]) == (12, 9, True, 8) and fake_torch.n == 9
    p = sysload.apply({"load": "light", "batch_size": 8}, "cpu", None)                # はじめの数（12）から数え直す。前に変えた数（9）からではない
    assert (p["cores"], p["threads"], p["batch"], p["batch_cap"]) == (12, 6, 4, 4) and fake_torch.n == 6
    p = sysload.apply({"load": "full", "batch_size": 8}, "cpu", None)
    assert p["threads"] == 12 and fake_torch.n == 12 and p["batch"] == 8
    n_calls = len(fake_torch.calls)
    sysload.apply({"load": "full"}, "cpu", None)
    assert len(fake_torch.calls) == n_calls                                           # 同じ数なら、呼ばない
    sysload._battery[:] = [False]
    assert sysload.apply({"load": "auto"}, "cuda", 4 * GIB)["threads"] == 11          # ノート PC でなければ、1 個空ける
    p = sysload.plan({"load": "auto", "batch_size": 8}, "cuda", 4 * GIB)
    assert (p["batch_size"], p["batch"], p["batch_cap"]) == (8, 4, 4)
    assert sysload.plan({"load": "auto", "batch_size": 2}, "cuda", 4 * GIB)["batch"] == 2     # 設定の方が小さければ、設定のまま
    text = sysload.describe(p)
    assert "11" in text and "12" in text and "8 → 4" in text


def test_user_set_env_is_respected(fake_torch, monkeypatch):
    monkeypatch.setattr(sysload, "_ENV_AT_START", {"OMP_NUM_THREADS": "4", "MKL_NUM_THREADS": None})
    p = sysload.apply({"load": "light"}, "cpu", None)
    assert p["threads_env"] == "OMP_NUM_THREADS" and p["threads"] == 12 and fake_torch.calls == []      # 利用者が決めていれば、変えない
    # 起動のあとで、ML のライブラリ（yolov5）が書いた環境変数は、利用者の指定とみなさない
    monkeypatch.setattr(sysload, "_ENV_AT_START", {k: None for k in sysload.THREAD_ENV})
    monkeypatch.setenv("OMP_NUM_THREADS", "8")
    p = sysload.apply({"load": "light"}, "cpu", None)
    assert p["threads_env"] is None and p["threads"] == 6


def test_hub_batch_and_apply(fake_torch, monkeypatch):
    monkeypatch.setattr(detect, "probe_device", lambda pref="auto": ("cuda", "GPU (test)"))
    monkeypatch.setattr(detect, "gpu_memory_total", lambda: 4 * GIB)
    settings = {"load": "auto", "batch_size": 8, "device": "auto"}
    hub = detect.ModelHub(settings, "")
    assert hub.batch() == 8                                                           # まだ何も決めていない: 設定のまま
    p = hub.apply_load()
    assert hub.vram_total == 4 * GIB and hub.batch_cap == 4 and hub.batch() == 4 and p["threads"] == 9
    settings["load"] = "full"
    hub.apply_load()
    assert hub.batch_cap is None and hub.batch() == 8 and fake_torch.n == 12
    settings["batch_size"] = 2
    settings["load"] = "light"
    hub.apply_load()
    assert hub.batch() == 2 and fake_torch.n == 6


def test_wiring():
    jobs = open(os.path.join(ROOT, "trapnote", "jobs.py"), encoding="utf-8").read()
    det = open(os.path.join(ROOT, "trapnote", "detect.py"), encoding="utf-8").read()
    assert jobs.count("hub.apply_load()") == 3                                        # 自動判定、追加学習（方式 B）、判定の付け直し（本体を使うとき）
    assert det.count("bs = self.batch()") == 2 and 'int(self.settings.get("batch_size") or 8))\n        for i' not in det
    assert "from . import sysload" in det[:det.index("log = logging.getLogger")]       # 起動のときに読み込む（環境変数を、ML のライブラリが書き換える前に見る）
    src = open(os.path.join(ROOT, "trapnote", "sysload.py"), encoding="utf-8").read()
    assert "SetPriorityClass" not in src and "os.nice" not in src and "setNumThreads(" not in src.split('"""', 2)[2]      # 優先度と OpenCV の並列の数は変えない
    js = open(os.path.join(ROOT, "static", "dialogs.js"), encoding="utf-8").read()
    pub = open(os.path.join(ROOT, "static", "i18n_public.js"), encoding="utf-8").read()
    assert 'id="sLoad"' in js and "load: m.querySelector('#sLoad').value" in js and "loadLineHtml(env.load, true)" in js and "loadLineHtml(env.load, false)" in js
    for key in ("s_load", "s_load_help", "ld_title", "ld_auto", "ld_light", "ld_full", "ld_cpu", "ld_cpu_all", "ld_env", "ld_laptop", "ld_mem", "ld_mem_low", "ld_vram", "ld_batch", "ld_batch_only", "ld_change", "ld_vram_small"):
        assert pub.count(f" {key}: '") == 2, key


def test_env_status_has_load_plan(monkeypatch):
    monkeypatch.setenv("TRAPNOTE_FAKE_ML", "1")
    st = detect.env_status({"load": "light", "batch_size": 8}, "")
    assert st["load"]["level"] == "light" and st["load"]["batch"] == 4 and st["load"]["threads"] >= 1
