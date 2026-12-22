"""同定会で出た点（確認事項 185 回目）

- フォルダの木と「地点」の欄の連動: facets が、フォルダごとの地点を返す。画面の側の決まりは、台本にあることを見る（動きは、ブラウザの試験で見た）
- 絞り込みの欄にフォーカスが残っていても、← → Enter PageUp PageDown は、いつもの意味
- 1 つ前の記録を写す（ボタンと C キー）
- 固定項目「視界不良」: 種ではない。種ごとの項目を持たない。学習に使わない。CSV は PoorVisibility。Camtrap DP は unknown ＋ 印
- Mac でフォルダを選ぶ窓を手前に出す（Mac でだけ動かす: 手前にする呼び出しが、落ちずに通るか）
"""
from __future__ import annotations

import ast
import csv
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from trapnote import camtrapdp, cross, dialogs, export, judge, scan, spot, train  # noqa: E402
from trapnote.fields import NO_SPECIES_FIELDS  # noqa: E402
from trapnote.project import Project  # noqa: E402
from trapnote.species import FIXED, FIXED_CODES  # noqa: E402

FILES = ["S1/A/v1.AVI", "S1/A/v2.AVI", "S1/B/v3.AVI", "S2/A/v4.AVI", "loose.AVI"]


def _read(name):
    with open(os.path.join(ROOT, "static", name), encoding="utf-8") as fh:
        return fh.read()


def _project(tmp_path):
    root = tmp_path / "season"
    for rel in FILES:
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(rel.encode() * 20)
    p = Project(str(root / "TrapNote"), root=str(root), create=True)
    p.species.add_defaults()
    scan.register(p, scan.walk_media(str(root), p.setting("skip_names")))
    ids = {r["rel_path"]: r["id"] for r in p.db.q("SELECT id, rel_path FROM items")}
    for rel, i in ids.items():                       # 地点は、フォルダの 2 段目（S1/A → A）。フォルダのない 1 本は、地点なし
        parts = rel.split("/")
        p.db.x("UPDATE items SET season=?, station=? WHERE id=?", (parts[0] if len(parts) > 2 else None, parts[1] if len(parts) > 2 else None, i))
    return p, ids


# ---------- フォルダの木と「地点」の欄 ----------
def test_facets_tell_the_stations_of_each_folder(tmp_path):
    p, ids = _project(tmp_path)
    f = judge.facets(p.db)
    assert f["folder_stations"] == [["S1/A", "A"], ["S1/B", "B"], ["S2/A", "A"]]      # 地点のないフォルダ（いちばん上の 1 本）は出ない
    p.db.x("UPDATE items SET missing=1 WHERE id=?", (ids["S1/B/v3.AVI"],))             # 見つからない動画だけのフォルダは、木にも出ないので、ここにも出ない
    assert judge.facets(p.db)["folder_stations"] == [["S1/A", "A"], ["S2/A", "A"]]


def test_screen_links_the_tree_and_the_station_box():
    js = _read("app.js")
    assert "function stationsUnder(prefix)" in js and "function treeStation()" in js and "function stationChosen(v)" in js
    # 欄には、木で選んだフォルダの地点を出す（条件そのものは、木が持つ）
    assert "S.filter.station || treeStation()" in js
    # 欄を変えたら、木の選択も合わせて、木と欄を描き直す
    assert "$('#fStation').addEventListener('change', () => { stationChosen($('#fStation').value); saveUi(); renderTree(); renderFilters(); reloadList(); });" in js
    assert "['fSeason', 'fBatch', 'fStatus', 'fAssignee'].forEach(id => {\n    $('#' + id).addEventListener('change'," in js      # 地点の欄は、ほかの欄と同じ扱いにしない
    # 木で選んだら、中にない地点の条件を外して、欄を描き直す
    assert "if (S.filter.station && (!stationsUnder(div.dataset.p).has(S.filter.station) || S.filter.station === treeStation())) S.filter.station = '';" in js


# ---------- 絞り込みの欄にフォーカスが残っているときのキー ----------
def test_keys_work_while_a_filter_control_keeps_the_focus():
    js = _read("app.js")
    i = js.index("function onKey(e) {")
    body = js[i:js.index("async function quitApp()", i)]
    assert "const stray = inInput(e) && !isTextEntry(e.target) && !!(e.target.closest && e.target.closest('.list-tools'))" in body
    assert "['ArrowLeft', 'ArrowRight', 'Enter', 'PageUp', 'PageDown'].includes(key0);" in body
    assert "if (stray) e.target.blur();\n  else if (inInput(e)) { if (e.key === 'Escape') e.target.blur(); return; }" in body
    # 欄を選び直したときに、フォーカスを外す決まり（v0.5.0 で入れたもの）も残っている
    assert "document.querySelectorAll('.list-tools select, .list-tools input[type=checkbox]').forEach(el => el.addEventListener('change', () => el.blur()));" in js
    assert 'class="list-tools"' in _read("index.html")


# ---------- 1 つ前の記録を写す ----------
def test_copy_previous_is_wired():
    html, js, app = _read("index.html"), _read("judge.js"), _read("app.js")
    assert '<button id="btnCopyPrev" data-t="copy_prev" data-title="copy_prev_tip">' in html
    assert "$('#btnCopyPrev').onclick = copyPrevious;" in js and "async function copyPrevious()" in js
    i = js.index("async function copyPrevious()")
    body = js[i:js.index("\n}\n", i)]
    assert "const js = humanJudgements(d);" in body                                     # AI の判定のままのものは写さない
    assert "f.type === 'time'" in body                                                  # 秒を入れる項目は写さない
    assert "S.dirty = true;" in body and "/save" not in body                            # 写すだけで、保存はしない
    assert "noteInput" not in body                                                      # メモは写さない
    # C キー。種のキーにしていれば、種のほう。種のキーを引く行より前
    line = "if (k.toLowerCase() === 'c' && !speciesKeyMap()['C']) { e.preventDefault(); copyPrevious(); return; }"
    assert line in app and app.index(line) < app.index("const code = speciesKeyMap()[k.toUpperCase()]")
    pub = _read("i18n_public.js")
    assert pub.count("copy_prev:") == 2 and pub.count("cp_none:") == 2 and pub.count("cp_first:") == 2 and pub.count("cp_done:") == 2


# ---------- 視界不良 ----------
def test_poor_visibility_is_a_fixed_tag_and_not_a_species(tmp_path):
    f = next(x for x in FIXED if x["code"] == "poor_visibility")
    assert (f["name_ja"], f["name_en"], f["csv_label"], f["key"], f["speciesnet"]) == ("視界不良", "Poor visibility", "PoorVisibility", "", "")
    assert "poor_visibility" in FIXED_CODES and "poor_visibility" in NO_SPECIES_FIELDS
    assert "poor_visibility" in train.SKIP_CODES and "poor_visibility" in cross.NOT_SPECIES and "poor_visibility" in spot.NOT_ANIMAL
    assert "const SP_NO_FIELDS = ['empty', 'area', 'poor_visibility'];" in _read("judge.js")
    p, ids = _project(tmp_path)
    sl = p.species
    for label in ("PoorVisibility", "poorvisibility", "Poor visibility", "視界不良", "poor_visibility"):
        assert sl.guess_code(label) == "poor_visibility", label
    assert [x["code"] for x in sl.to_dict()["fixed"]][-1] == "poor_visibility"
    # 種ごとの項目（個体数など）は、付けても保存しない
    judge.save(p.db, ids["S1/A/v1.AVI"], dict(species=["poor_visibility"], species_fields=dict(poor_visibility=dict(count=["2"]))), "me")
    judge.save(p.db, ids["S1/A/v2.AVI"], dict(species=["deer", "poor_visibility"], species_fields=dict(deer=dict(count=["2"]))), "me")
    st = judge.item_state(p.db, ids["S1/A/v1.AVI"])
    assert st["status"] == "verified" and [(j["species"], j["fields"]) for j in st["judgements"]] == [("poor_visibility", {})]
    # 「2 種以上」の数え方に入らない（シカ ＋ 視界不良 は、1 種）
    assert judge.list_items(p.db, dict(species="multi"), "station", False, 0, 50) == []
    judge.save(p.db, ids["S1/B/v3.AVI"], dict(species=["deer", "boar", "poor_visibility"]), "me")
    assert [r["id"] for r in judge.list_items(p.db, dict(species="multi"), "station", False, 0, 50)] == [ids["S1/B/v3.AVI"]]
    # CSV: Species は PoorVisibility。個体数の列は空
    out = str(tmp_path / "out.csv")
    export.export_csv(p, out, {})
    rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
    r1 = [r for r in rows if r["File"] == "v1.AVI"]
    assert len(r1) == 1 and r1[0]["Species"] == "PoorVisibility" and r1[0]["count"] == ""
    assert sorted((r["Species"], r["count"]) for r in rows if r["File"] == "v2.AVI") == [("Deer", "2"), ("PoorVisibility", "")]
    # その CSV を読み直すと、同じ判定に戻る
    p.db.x("DELETE FROM judgements"); p.db.x("UPDATE items SET status='new'")
    r = export.import_csv(p, out, ["Path"], "Species", None, {}, "me")
    assert r["unmatched_labels"] == [] and [j["species"] for j in judge.item_state(p.db, ids["S1/A/v1.AVI"])["judgements"]] == ["poor_visibility"]


def test_poor_visibility_in_camtrap_dp(tmp_path):
    from tests.test_camtrapdp import META, _project as dp_project, _read as dp_read, _stations_csv
    p, ids = dp_project(tmp_path)
    try:
        judge.save(p.db, ids["St01/IMG_0001.AVI"], dict(species=["poor_visibility"]), "me")
        judge.save(p.db, ids["St01/IMG_0002.AVI"], dict(species=["unknown"]), "me")
        camtrapdp.import_stations(p, _stations_csv(tmp_path, "地点,緯度,経度\nSt01,35.2101,140.1012\nSt02,35.2202,140.1103\n"))
        out = str(tmp_path / "dp")
        res = camtrapdp.export_camtrapdp(p, out, dict(status="verified"), META)
        assert res["problems"] == [] and res["valid"], res["problems"]
        obs = {o["observationID"]: o for o in dp_read(out, "observations")}
        a, b = obs["St01/IMG_0001.AVI#poor_visibility"], obs["St01/IMG_0002.AVI#unknown"]
        assert a["observationType"] == "unknown" and "visibility:poor" in a["observationTags"].split(" | ") and a["classificationMethod"] == "human"
        assert b["observationType"] == "unknown" and "visibility:poor" not in b["observationTags"]
    finally:
        p.close()


# ---------- Mac でフォルダを選ぶ窓 ----------
def test_picker_script_brings_itself_to_the_front_on_a_mac():
    ast.parse(dialogs.SCRIPT)                                                           # 別プロセスに渡す台本が、Python として読める
    s = dialogs.SCRIPT
    assert 'if sys.platform != "darwin":\n        return None' in s and 'activateIgnoringOtherApps:' in s and "front = mac_front()" in s
    assert s.index("front = mac_front()") < s.index('if kind == "folder":')            # 窓を出す前に、手前にする
    assert 'if kind == "selfcheck":' in s


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS だけ")
def test_picker_selfcheck_on_a_mac(capsys):
    """Mac で、手前にする呼び出し（ctypes から AppKit）が、落ちずに通るか。窓は出さない。手前になったかどうか（front=）は、記録に出す"""
    pytest.importorskip("tkinter")
    r = subprocess.run([sys.executable, "-I", "-c", dialogs.SCRIPT, "selfcheck", "", ""], capture_output=True, text=True, timeout=120)
    with capsys.disabled():
        print(f"\n::notice title=picker self-check (macOS)::exit {r.returncode} | {r.stdout.strip()} | {r.stderr.strip()[-200:]}")
    if r.returncode != 0 and "no display" in (r.stderr or "").lower():
        pytest.skip("画面のない計算機")
    assert r.returncode == 0, r.stderr[-500:]
    assert r.stdout.startswith("front=") and "platform=darwin" in r.stdout
    assert r.stdout.split()[0] in ("front=True", "front=False")                         # None = 呼び出せなかった
