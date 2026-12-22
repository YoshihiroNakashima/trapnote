"""追加項目の定義（<プロジェクト>/TrapNote/fields.json）

項目 = dict(key, label_ja, label_en, type, scope, repeat, group, options, default, required, order)
  type: select（1 つ）/ multiselect / check / number / text / time（動画内の秒）
  scope: item（対象ごと）/ species（種の行ごと）
  repeat: True なら ＋ で何件でも記録できる。同じ group の repeat 項目は 1 組として 1 行に並ぶ（例: 行動 + 開始秒 + 終了秒）
"""
from __future__ import annotations

import os
import re

from .config import read_json, write_json

TYPES = ("select", "multiselect", "check", "number", "text", "time")

DEFAULT_FIELDS = [
    dict(key="count", label_ja="個体数", label_en="Count", type="number", scope="species", repeat=False, group="",
         options=[], default="1", required=False),
    dict(key="behaviour", label_ja="行動", label_en="Behaviour", type="select", scope="species", repeat=True, group="behaviour",
         options=["移動", "採食", "休息", "警戒", "その他"], default="", required=False),
    dict(key="behaviour_start", label_ja="開始（秒）", label_en="Start (s)", type="time", scope="species", repeat=True, group="behaviour",
         options=[], default="", required=False),
    dict(key="behaviour_end", label_ja="終了（秒）", label_en="End (s)", type="time", scope="species", repeat=True, group="behaviour",
         options=[], default="", required=False),
    dict(key="sex", label_ja="性別", label_en="Sex", type="select", scope="species", repeat=False, group="",
         options=["不明", "オス", "メス"], default="", required=False),
    dict(key="juvenile", label_ja="幼獣あり", label_en="Juvenile present", type="check", scope="species", repeat=False, group="",
         options=[], default="", required=False),
    dict(key="memo", label_ja="メモ", label_en="Memo", type="text", scope="item", repeat=False, group="",
         options=[], default="", required=False),
]


# 種の行ごとの項目（個体数・性別など）を持たない固定項目。判定の欄（static/judge.js の renderFieldsPanel）も、この 2 つには項目を出さない
NO_SPECIES_FIELDS = ("empty", "area", "poor_visibility")


def species_values(defs: list[dict], stored: dict | None, species: str | None) -> dict:
    """種の行 1 つぶんの、書き出す値（項目のキー → {seq: 値}）。判定の欄に出ている値と同じにする（CSV・Timelapse・Camtrap DP・ファイルの書き出しで使う）。
      defs = 種の行ごとの項目の定義、stored = その行に保存されている値（項目のキー → {seq: 値}）、species = その行の種のコード
      - 「動物なし」「有効範囲」の行には、項目の値はない（保存されていても出さない。以前の版は、手で「動物なし」を選ぶと、個体数 1 を見えないまま保存していた）
      - 値が保存されていない項目は、既定値（個体数なら 1）。＋ で増やす項目（repeat）に既定値はない
    以前は、保存されている値だけを書いていた。自動判定をそのまま確定した対象（一括確定も）は、画面には既定値の 1 が出ているのに保存されていないので、
    CSV の count が空になっていた（高度な検索は、前から「値のない行は既定値」として当てている。search._field_term）"""
    if species in NO_SPECIES_FIELDS:
        return {}
    stored = stored or {}
    out: dict = {}
    for x in defs:
        vals = stored.get(x["key"])
        if vals and any((v or "") != "" for v in vals.values()):
            out[x["key"]] = vals
        elif not x.get("repeat") and str(x.get("default") or "") != "":
            out[x["key"]] = {0: str(x["default"])}
    return out


# CSV の決まった列の名前（export.py の BASE_COLS + ITEM_COLS + SP_COLS と、滞在時間の書き出しの列）。追加項目のキーは CSV の列名になるので、これと同じ名前（大文字と小文字の違いだけも）にはしない。
# 画面（「＋ 項目」の窓、設定 → 追加項目）が、足す前に確かめる。export.py はこのファイルを読み込むので、ここには写しを置く（tests/test_fields_add.py が、食い違いを見張る）
RESERVED_KEYS = ("Season", "Station", "File", "DateTime", "DateTimeCorrected", "Species",
                 "Path", "OriginalFile", "Kind", "DateTimeSource", "DateTimeChanged", "TimeOffset_s", "TimeNote", "Duration_s", "Width", "Height", "Status", "Verified", "VerifiedBy", "VerifiedAt",
                 "Assignee", "Favorite", "Note", "Flag", "DetAnimal", "DetPerson", "DetVehicle", "DetMaxConf", "DetModel", "AutoJudgement", "Agree", "Recheck", "TrainExclude",
                 "Species_ja", "Species_sci", "Confidence", "Origin", "AutoSpecies", "Seq",
                 "StayIn_s", "StayOut_s", "StayCensored", "Stay_s", "StayEntries")      # 終わりの 5 つは、滞在時間の列（stay.CSV_COLS）


def norm_key(s) -> str:
    """キーの形にそろえる: 英数字と _ だけ（ほかの文字は _ に）。前後の _ は落とす。画面（static/dialogs.js の fdKey）と同じ決め方"""
    return re.sub(r"[^A-Za-z0-9_]+", "_", str(s or "").strip()).strip("_")


def unique_key(key: str, taken) -> str:
    """ほかの項目と重ならないキー。taken = もう使っているキーの集まり。重なるときは _2, _3 … を付ける。
    ここでは、大文字と小文字が違えば別のキーとみなす（Timelapse から取り込んだ項目は、テンプレートの名前をそのままキーにしていて、値もその名前で入っている）。
    新しく足すときは、画面が、大文字と小文字の違いだけのものも避ける"""
    k, n = key, 2
    while k in taken:
        k = f"{key}_{n}"
        n += 1
    return k


def _norm(f: dict, i: int) -> dict:
    key = norm_key(f.get("key") or f.get("label_en") or f.get("label_ja") or f"field{i}") or f"field{i}"
    t = f.get("type") if f.get("type") in TYPES else "text"
    opts = f.get("options") or []
    if isinstance(opts, str):
        opts = [o.strip() for o in re.split(r"[,\n、]", opts) if o.strip()]
    return dict(key=key, label_ja=str(f.get("label_ja") or key), label_en=str(f.get("label_en") or f.get("label_ja") or key),
                type=t, scope="species" if f.get("scope") == "species" else "item",
                repeat=bool(f.get("repeat")), group=str(f.get("group") or ""),
                options=[str(o) for o in opts], default=str(f.get("default") or ""), required=bool(f.get("required")),
                help=str(f.get("help") or ""), order=int(f.get("order") if f.get("order") is not None else i))


class Fields:
    def __init__(self, path: str):
        self.path = path
        d = read_json(path, None)
        if isinstance(d, dict) and isinstance(d.get("fields"), list):
            self.fields = [_norm(f, i) for i, f in enumerate(d["fields"])]
        else:
            self.fields = [_norm(f, i) for i, f in enumerate(DEFAULT_FIELDS)]
            if not os.path.isfile(path):
                self.save()
        self._dedupe()

    def _dedupe(self) -> None:
        seen, out = set(), []
        for f in self.fields:
            if f["key"] in seen:
                continue
            seen.add(f["key"])
            out.append(f)
        self.fields = sorted(out, key=lambda f: f["order"])

    def save(self) -> None:
        write_json(self.path, dict(fields=self.fields))

    def update(self, fields: list[dict]) -> None:
        """画面から来た項目の並びで置き換える。同じキーが重なったら、後のものに _2, _3 … を付けて残す。
        以前は、後のものを黙って落としていた（_dedupe）。「＋ 項目」で、もうあるキー（count など）と同じ英語の名前の項目を足すと、
        「足しました」と出るのに、どこにも出なかった（画面が重なりを避けて付けた終わりの _ を、キーをそろえるときに落としていたため。確認事項 176 回目）"""
        out, taken = [], set()
        for i, f in enumerate(fields):
            n = _norm(f, i)
            n["key"] = unique_key(n["key"], taken)
            taken.add(n["key"])
            out.append(n)
        self.fields = sorted(out, key=lambda f: f["order"])
        self.save()

    def by_key(self) -> dict[str, dict]:
        return {f["key"]: f for f in self.fields}

    def of_scope(self, scope: str) -> list[dict]:
        return [f for f in self.fields if f["scope"] == scope]

    def to_dict(self) -> dict:
        return dict(fields=self.fields, reserved=list(RESERVED_KEYS))      # reserved = キーに使えない名前（CSV の決まった列）。画面が、足す前に確かめる
