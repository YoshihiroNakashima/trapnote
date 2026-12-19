"""アプリ全体の設定（App/data/settings.json）と作業状態（state.json）。areacheck の config.py と同じ作り。
プロジェクトごとの設定（フォルダ名のパターン、閾値など）は project.py の project.json に持つ"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
from pathlib import Path

from . import lang
from .lang import T

APP_DIR = Path(__file__).resolve().parent.parent          # .../TrapNote
DATA_DIR = Path(os.environ.get("TRAPNOTE_DATA_DIR") or (APP_DIR / "data"))   # --data-dir で別の場所にできる（試験用）
STATIC_DIR = APP_DIR / "static"
RESOURCES_DIR = APP_DIR / "resources"
SETTINGS_FILE = DATA_DIR / "settings.json"
STATE_FILE = DATA_DIR / "state.json"
LOG_FILE = DATA_DIR / "app.log"

# 版（1 つのプログラムから 3 つの版を出す。確認事項 125 回目）: public = 公開版（既定）/ lite = 検出と目視の確認まで / research = 研究用（全部の機能）。
# 起動のしかたで決まる（app.py の --edition → 環境変数 TRAPNOTE_EDITION）。画面が出す機能を切り替えるだけで、サーバーの API とプロジェクトの形は、どの版でも同じ
EDITIONS = ("public", "lite", "research")


def edition() -> str:
    e = (os.environ.get("TRAPNOTE_EDITION") or "public").strip().lower()
    return e if e in EDITIONS else "public"

DEFAULTS = {
    "language": "",                 # 画面の言語（ja / en）。空 = まだ選んでいない → PC の表示の言語から決める（system_language）
    "user_name": "",                # 確認者として記録する名前
    "port": 8765,
    "ffmpeg_path": "",              # 空なら自動で探す（PATH、resources/ffmpeg、imageio_ffmpeg）
    "device": "auto",               # auto / cuda / mps / cpu（第 2 段階の検出・判別）
    "batch_size": 8,                # 検出・判別で一度にモデルに入れる枚数（GPU のメモリに合わせる。CPU なら 4 くらい）
    "models_dir": "",               # モデルファイルの置き場所（空なら data/models。MegaDetector の .pt と SpeciesNet の kagglehub キャッシュ）
    "load": "auto",                 # 自動判定・追加学習の間の PC への負荷: auto（コアを少し空ける。ノート PC では多めに）/ light（コアの半分）/ full（全部のコア。v0.4.2 までと同じ）。trapnote/sysload.py（確認事項 174 回目）
    "full_speed": True,             # Windows の電力の絞り込み（窓のないプロセスを裏の仕事と見て、E コアだけに回す扱い）を受けない。False = Windows まかせ（CPU での検出が何倍も遅くなる。確認事項 151 回目）
    "cache_limit_gb": 20,           # 再生用 MP4 とサムネイルの上限（GB）。超えたら古いものから消す
    "transcode_max_width": 1280,    # 再生用 MP4 の最大幅（px）
    "transcode_codec": "h264",      # 再生用の動画の codec。h264（MP4。既定）/ vp9（WebM。H.264 を再生できないブラウザの試験用）
    "avi_direct": True,             # MJPEG の AVI は変換せず、画面側でコマ（JPEG）を直接読んで再生する（音は出ない）
    "prefetch_n": 3,                # 開いた動画の次の何本を先に変換しておくか
    "copy_workers": 3,              # 動画を別のフォルダへ写すときの並列数（NAS からは 2〜4 本同時の方が速い）
    "copy_convert": True,           # 別のフォルダへ写すとき、ブラウザがそのまま再生できない動画（MJPEG の AVI など）は H.264 の MP4 に変換して写す
    "auto_advance": True,           # 確定したら次の対象へ進む
    "play_speed": 1.0,              # 再生の速さ（0.5 / 1 / 2 / 4）
    "loop": False,                  # ループ再生
    "show_boxes": True,             # 検出枠の重ね描き（第 2 段階）
    "box_mode": "all",              # 枠の表示: all（判定の閾値以上の全部）/ conf（学習に使う信頼度以上）/ train（学習に使う枠だけ）
    "enhance": 0,                   # 暗い動画の補正（0 なし / 1 弱 / 2 中 / 3 強 / 4 最強。画面側のガンマ補正。記録には影響しない）
    "open_mode": "play",            # 動画を開いたとき: play（先頭から自動再生）/ pause（先頭のフレームで停止）/ crop（学習に使う枠の最初のフレームで停止。枠がなければ先頭）
    "stay_panel": False,            # 右の欄に「有効範囲と滞在時間」を出す（上の「滞在時間」のボタンで切り替える。areacheck から移した機能。確認事項 175 回目）
    "stay_show_area": True,         # 有効範囲の枠を動画の上に出す（「滞在時間」を出している間）
    "stay_area_color": "#ff2fd6",   # 有効範囲の輪郭の色（#rrggbb。はじめは赤紫: 落ち葉・草・雪のどれとも紛れにくく、検出枠の緑・橙・青とも違う）
    "keys": {},                     # キー割当の上書き（画面側の既定に対して）
    "recent_projects": [],          # 最近開いたプロジェクトのフォルダ（新しい順、最大 10）
    "input_history": {},            # 入力欄の候補（欄の名前 → 過去に入れた値。× で消せる）
    "input_hidden": {},             # 候補から消したもの（欄の名前 → 値。組の名前など、実在するものを候補に出さないために）
}

log = logging.getLogger(__name__)
_lock = threading.Lock()

LANG_ENV = "TRAPNOTE_LANG"          # はじめの言語を決め打ちにする環境変数（ja / en）。試験と、表示の言語を見分けられない環境のため


def _windows_ui_langid() -> int:
    """Windows の表示の言語（LANGID）。インストーラ（CultureInfo.CurrentUICulture）と同じものを見る"""
    import ctypes
    return int(ctypes.windll.kernel32.GetUserDefaultUILanguage())


def system_language() -> str:
    """まだ言語を選んでいないときの画面の言語: PC の表示の言語が日本語なら ja、それ以外は en。見分けられないときも en
    （日本語を読めない人に、日本語の画面を出さないため。確認事項 171 回目）。
    Windows は表示の言語、macOS と Linux は LC_ALL / LC_MESSAGES / LANG（Mac 用の台本と同じ見方）。
    環境変数 TRAPNOTE_LANG（ja / en）があれば、それを使う"""
    v = (os.environ.get(LANG_ENV) or "").strip().lower()
    if v in ("ja", "en"):
        return v
    try:
        if sys.platform.startswith("win"):
            return "ja" if (_windows_ui_langid() & 0x3FF) == 0x11 else "en"      # 0x11 = LANG_JAPANESE
        for k in ("LC_ALL", "LC_MESSAGES", "LANG"):
            v = (os.environ.get(k) or "").strip().lower()
            if v:
                return "ja" if v.startswith("ja") else "en"
    except Exception:
        pass
    return "en"


def startup_language() -> str:
    """起動のときの言語: 設定に保存してあれば、それ。なければ system_language()。Settings を作る前（起動の記録）に使う"""
    raw = read_json(SETTINGS_FILE, {})
    v = raw.get("language") if isinstance(raw, dict) else None
    return v if v in ("ja", "en") else system_language()


def read_json(path: Path | str, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception as e:  # 壊れていても起動は止めない
        log.warning(T("%s を読めません: %s", "Cannot read %s: %s"), path, e)
        return default


def write_json(path: Path | str, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def enhance_from_brightness(b) -> int:
    """以前の「明るさ」（brightness、表示の倍率 ×0.5〜×3.0）を「補正」（enhance 0〜4）の段に読み替える。
    補正の段のガンマの指数（0.75 / 0.55 / 0.4 / 0.3）はおよそ倍率 1/指数（×1.33 / ×1.82 / ×2.5 / ×3.33）にあたるので、隣どうしの中ほどで区切る（×1.8 → 2 = 中）"""
    try:
        b = float(b)
    except (TypeError, ValueError):
        return 0
    for lv, upper in enumerate((1.17, 1.58, 2.16, 2.92)):
        if b < upper:
            return lv
    return 4


class Settings:
    def __init__(self):
        self.data = dict(DEFAULTS)
        raw = read_json(SETTINGS_FILE, {})
        if not isinstance(raw, dict):
            raw = {}
        self.data.update({k: v for k, v in raw.items() if k in DEFAULTS})
        if "enhance" not in raw and "brightness" in raw:     # 明るさは補正に一本化した（90 回目）。古い設定の明るさを一度だけ補正に読み替える（次に保存したとき brightness は消える）
            self.data["enhance"] = enhance_from_brightness(raw.get("brightness"))
        self._validate()

    def _validate(self) -> None:
        d = self.data
        if d.get("language") not in ("ja", "en"):
            d["language"] = system_language()
        lang.set_language(d["language"])            # サーバーが出す文（lang.T）も、同じ言語にする
        d["user_name"] = str(d.get("user_name") or "").strip()
        try:
            d["port"] = int(d["port"])
        except Exception:
            d["port"] = DEFAULTS["port"]
        d["ffmpeg_path"] = str(d.get("ffmpeg_path") or "").strip()
        if d.get("device") not in ("auto", "cuda", "mps", "cpu"):
            d["device"] = "auto"
        for k, lo, hi in (("cache_limit_gb", 1, 10000), ("transcode_max_width", 320, 4096), ("prefetch_n", 0, 20), ("copy_workers", 1, 8)):
            try:
                d[k] = min(hi, max(lo, float(d[k])))
            except Exception:
                d[k] = DEFAULTS[k]
        d["transcode_max_width"] = int(d["transcode_max_width"])
        if d.get("transcode_codec") not in ("h264", "vp9"):
            d["transcode_codec"] = "h264"
        d["prefetch_n"] = int(d["prefetch_n"])
        d["copy_workers"] = int(d["copy_workers"])
        d["copy_convert"] = bool(d.get("copy_convert", True))
        try:
            d["batch_size"] = min(64, max(1, int(d.get("batch_size") or 8)))
        except Exception:
            d["batch_size"] = DEFAULTS["batch_size"]
        d["models_dir"] = str(d.get("models_dir") or "").strip()
        d["full_speed"] = bool(d.get("full_speed", True))
        if d.get("load") not in ("auto", "light", "full"):
            d["load"] = "auto"
        d["auto_advance"] = bool(d.get("auto_advance", True))
        try:
            d["play_speed"] = float(d.get("play_speed") or 1.0)
        except Exception:
            d["play_speed"] = 1.0
        if d["play_speed"] not in (0.5, 1.0, 2.0, 4.0):
            d["play_speed"] = 1.0
        d["loop"] = bool(d.get("loop"))
        d["avi_direct"] = bool(d.get("avi_direct", True))
        d["show_boxes"] = bool(d.get("show_boxes", True))
        if d.get("box_mode") not in ("all", "conf", "train"):
            d["box_mode"] = "all"
        if d.get("open_mode") not in ("play", "pause", "crop"):
            d["open_mode"] = "play"
        try:
            d["enhance"] = max(0, min(4, int(d.get("enhance") or 0)))
        except (TypeError, ValueError):
            d["enhance"] = 0
        d["stay_panel"] = bool(d.get("stay_panel"))
        d["stay_show_area"] = bool(d.get("stay_show_area", True))
        c = str(d.get("stay_area_color") or "").strip().lower()
        d["stay_area_color"] = c if (len(c) == 7 and c[0] == "#" and all(ch in "0123456789abcdef" for ch in c[1:])) else DEFAULTS["stay_area_color"]
        if not isinstance(d.get("keys"), dict):
            d["keys"] = {}
        rp = d.get("recent_projects")
        d["recent_projects"] = [str(p) for p in (rp if isinstance(rp, list) else []) if str(p).strip()][:10]
        for k in ("input_history", "input_hidden"):           # 欄の名前 → 値の列（文字列。1 欄 30 個まで）
            h = d.get(k)
            d[k] = {str(a): [str(x) for x in v if str(x).strip()][:30] for a, v in (h.items() if isinstance(h, dict) else []) if isinstance(v, list)}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def __getitem__(self, key):
        return self.data[key]

    def update(self, changes: dict) -> dict:
        with _lock:
            for k, v in changes.items():
                if k in DEFAULTS:
                    self.data[k] = v
            self._validate()
            write_json(SETTINGS_FILE, self.data)
            return dict(self.data)

    def remember_project(self, path: str) -> None:
        with _lock:
            rp = [p for p in self.data.get("recent_projects", []) if p.lower() != path.lower()]
            self.data["recent_projects"] = [path] + rp[:9]
            write_json(SETTINGS_FILE, self.data)

    def to_dict(self) -> dict:
        return dict(self.data)


class State:
    """前回開いていたプロジェクトと対象、画面の状態"""

    def __init__(self):
        d = read_json(STATE_FILE, {})
        self.last_project: str | None = d.get("last_project")
        self.last_item: dict = d.get("last_item") or {}        # project path -> item id
        self.ui: dict = d.get("ui") or {}                      # 画面側が覚えたいもの（絞り込みなど）

    def save(self) -> None:
        with _lock:
            write_json(STATE_FILE, {"last_project": self.last_project, "last_item": self.last_item, "ui": self.ui})
