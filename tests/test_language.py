"""はじめの画面の言語（確認事項 171 回目）: まだ言語を選んでいないときは、PC の表示の言語から決める。
日本語の PC では日本語、それ以外は英語。見分けられないときも英語（日本語を読めない人に、日本語の画面を出さない）"""
from __future__ import annotations

import ast
import os
import re
import string
import sys


def test_system_language_env_override(monkeypatch):
    from trapnote import config

    monkeypatch.setattr(config, "_windows_ui_langid", lambda: 0x0411)       # 日本語の Windows でも、環境変数が先
    monkeypatch.setenv(config.LANG_ENV, "en")
    assert config.system_language() == "en"
    monkeypatch.setenv(config.LANG_ENV, " JA ")
    assert config.system_language() == "ja"


def test_system_language_windows(monkeypatch):
    from trapnote import config

    monkeypatch.delenv(config.LANG_ENV, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    for langid, want in ((0x0411, "ja"), (0x0409, "en"), (0x0809, "en"), (0x0407, "en"), (0x0804, "en"), (0x0412, "en"), (0x0011, "ja")):
        monkeypatch.setattr(config, "_windows_ui_langid", lambda v=langid: v)
        assert config.system_language() == want, hex(langid)

    def broken():
        raise OSError("no kernel32")

    monkeypatch.setattr(config, "_windows_ui_langid", broken)               # 見分けられないときは英語
    assert config.system_language() == "en"
    monkeypatch.setenv(config.LANG_ENV, "xx")                               # 読めない値は、ないものとして扱う
    monkeypatch.setattr(config, "_windows_ui_langid", lambda: 0x0411)
    assert config.system_language() == "ja"


def test_system_language_posix(monkeypatch):
    from trapnote import config

    monkeypatch.delenv(config.LANG_ENV, raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    for k in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(k, raising=False)
    assert config.system_language() == "en"                                 # 何も分からなければ英語
    monkeypatch.setenv("LANG", "ja_JP.UTF-8")
    assert config.system_language() == "ja"
    monkeypatch.setenv("LANG", "en_JP.UTF-8")                               # 表示は英語、地域が日本
    assert config.system_language() == "en"
    monkeypatch.setenv("LANG", "ja_JP.UTF-8")
    monkeypatch.setenv("LC_ALL", "C")                                       # LC_ALL が先
    assert config.system_language() == "en"
    monkeypatch.setenv("LC_ALL", "")
    monkeypatch.setenv("LC_MESSAGES", "de_DE.UTF-8")                        # LC_MESSAGES は LANG より先
    assert config.system_language() == "en"
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("LC_MESSAGES", "ja_JP.utf8")
    assert config.system_language() == "ja"


def test_settings_language_default_and_saved(tmp_path, monkeypatch):
    """設定に言語がなければ PC の表示の言語。選んだ言語（保存してあるもの）は、PC の言語より先"""
    from trapnote import config, lang

    f = tmp_path / "settings.json"
    monkeypatch.setattr(config, "SETTINGS_FILE", f)
    assert config.DEFAULTS["language"] == ""
    for system in ("en", "ja"):
        monkeypatch.setenv(config.LANG_ENV, system)
        if f.exists():
            f.unlink()
        assert config.startup_language() == system
        s = config.Settings()
        assert s.get("language") == system and lang.language() == system
        assert not f.exists()                                               # 読んだだけでは保存しない
        for saved in ("ja", "en"):
            config.write_json(f, {"language": saved})
            assert config.startup_language() == saved
            assert config.Settings().get("language") == saved and lang.language() == saved
        for broken in ("", "fr", None, 3):
            config.write_json(f, {"language": broken})
            assert config.startup_language() == system
            assert config.Settings().get("language") == system
    # 画面で選ぶと保存され、次からは、それを使う
    monkeypatch.setenv(config.LANG_ENV, "en")
    f.unlink()
    s = config.Settings()
    assert s.update({"language": "ja"})["language"] == "ja" and lang.language() == "ja"
    assert config.read_json(f, {})["language"] == "ja"
    assert config.Settings().get("language") == "ja"
    assert s.update({"language": "zz"})["language"] == "en"                 # 読めない値は、PC の言語に戻る
    assert lang.T("日本語", "English") == "English"
    lang.set_language("ja")
    assert lang.T("日本語", "English") == "日本語"


def test_page_html_carries_language(monkeypatch):
    """ページは、いまの言語と版を埋めて出す（読み込んだ瞬間から、その言語で出すため）。下書きの文字は、言語を当てるまで見せない"""
    from trapnote import lang, server

    for name in ("index.html", "search.html"):
        for lg in ("en", "ja"):
            html = server.page_html(name, lg)
            assert f'<html lang="{lg}">' in html and f'window.TN_LANG = "{lg}";' in html
            assert "__LANG__" not in html and "__V__" not in html and "__EDITION__" not in html
            assert '<body style="visibility:hidden">' in html and "document.body.style.visibility = ''" in html
            assert html.index("applyLang();") < html.index("document.body.style.visibility = ''")
    assert 'window.TN_EDITION = "public";' in server.page_html("index.html", "en")
    lang.set_language("en")
    assert '<html lang="en">' in server.page_html("index.html", None)      # 言語が渡されなければ、サーバーのいまの言語
    lang.set_language("ja")
    assert '<html lang="ja">' in server.page_html("index.html", "xx")


def test_scripts_do_not_fall_back_to_japanese():
    """画面の台本は、言語が分からないときに日本語を既定にしない"""
    import os

    static = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
    for name in ("i18n.js", "app.js", "search.js"):
        src = open(os.path.join(static, name), encoding="utf-8").read()
        assert "|| 'ja';" not in src.replace("I18N.ja", ""), name
        assert "let LANG = 'ja'" not in src, name


# ---------- サーバーが出す文（処理の名前、進み具合、エラーの文、記録）: T(日本語, 英語) と N(日本語, 英語) ----------
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JA = re.compile("[぀-ヿ㐀-鿿！-～、-〟]")     # かな、漢字、全角の記号と英数、句読点とかっこ
PCT = re.compile(r"%(?:\([^)]*\))?[-+ #0]*(?:\*|\d+)?(?:\.(?:\*|\d+))?[sdifgGeExXrcoa]")

# 日本語のままでよい文字列（利用者に見せる文ではないもの）。(ファイル, 関数) → "*"（その中のぜんぶ）か、文字列の集まり。
# 関数の "*" は、そのファイルのぜんぶ。"<module>" は、関数の外（表など）
JA_DATA = {
    ("app.py", "<module>"): {"（研究用）"},                               # ショートカットの名前（インストーラが作るものと合わせる）
    ("trapnote/fastprobe.py", "*"): "*",                                  # ffprobe に回す理由（中だけで使う。画面にも記録にも出さない）
    ("trapnote/fields.py", "*"): "*",                                     # 追加項目の表（日本語の名前と英語の名前を別に持つ）、区切りの文字
    ("trapnote/species.py", "<module>"): "*",                             # 種の表、取り込む CSV の見出しの言い方、ひな形（言語ごとに持つ）
    ("trapnote/species.py", "_norm_row"): {"外来"},
    ("trapnote/species.py", "_head_key"): "*",                            # 正規表現
    ("trapnote/species.py", "SpeciesList.by_code"): {"固定"},
    ("trapnote/camtrapdp.py", "<module>"): "*",                           # 取り込む CSV の見出しの言い方、階級の対応
    ("trapnote/camtrapdp.py", "_hkey"): "*",                              # 正規表現
    ("trapnote/taxa.py", "<module>"): "*",                                # 階級の名前（データに入っている値）
    ("trapnote/taxa.py", "Taxa.level"): {"（"},
    ("trapnote/cross.py", "<module>"): "*",                               # 取り込む CSV の見出しの言い方
    ("trapnote/cross.py", "parse_csv_list"): "*",
    ("trapnote/cross.py", "catalog_where"): {"、"},                       # 入力の区切り
    ("trapnote/cross.py", "import_project_batch"): {"地点", "調査回", "評価", "検証"},     # 組の名前から読み取る言葉
    ("trapnote/db.py", "<module>"): "*",                                  # SQL（注釈が日本語）
    ("trapnote/project.py", "<module>"): "*",                             # 目印のファイルの名前（もうあるプロジェクトと合わせる）
    ("trapnote/project.py", "Project.marker_text"): "*",                  # 目印のファイルの中身（日本語と英語の両方を書く）
    ("trapnote/export.py", "csv_preview"): {"種", "日時"},                # CSV の見出しを探す
    ("trapnote/export.py", "<module>"): {"個体数", "頭数", "〇", "あり", "なし"},      # 取り込む CSV の、個体数の列の言い方と、印（check）の値の言い方
    ("trapnote/export.py", "parse_field_cell"): {"[;,、]"},              # 複数選択の値の区切り
    ("trapnote/detect.py", "build_label_map"): {"（"},
    ("trapnote/detect.py", "process_item"): {"綱", "目"},                 # 階級（データに入っている値）
    ("trapnote/train.py", "_is_enospc"): {"空き領域"},                    # OS のエラーの文を見分ける
    ("trapnote/server.py", "make_app.species_add_many"): {"種"},
}


def _py_files():
    tn = os.path.join(ROOT, "trapnote")
    return [os.path.join(ROOT, "app.py")] + [os.path.join(tn, n) for n in sorted(os.listdir(tn)) if n.endswith(".py")]


def _has_ja(node) -> bool:
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str) and JA.search(n.value) for n in ast.walk(node))


def _is_lit(node) -> bool:
    return (isinstance(node, ast.Constant) and isinstance(node.value, str)) or isinstance(node, ast.JoinedStr)


def _scan(path):
    """ファイルの中の、日本語の入った文字列と、T / N の呼び出しを拾う。
    lits: (行, 関数, どこ, 文字列の値)。どこ = "ja"（T か N の 1 つ目の引数の中）/ "en"（2 つ目の中）/ ""（外）
    calls: (行, 名前, 呼び出しの節, 関数の中か)"""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    doc = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body and isinstance(node.body[0], ast.Expr) \
                and isinstance(node.body[0].value, ast.Constant) and isinstance(node.body[0].value.value, str):
            doc.add(id(node.body[0].value))
    lits, calls = [], []

    def visit(node, qual, where, infunc):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            a = node.args
            for d in list(getattr(node, "decorator_list", [])) + list(a.defaults) + [x for x in a.kw_defaults if x is not None]:
                visit(d, qual, where, infunc)                   # 既定値とデコレータは、関数を作るとき（読み込みのとき）に決まる
            q = qual + [getattr(node, "name", "lambda")]
            for ch in (node.body if isinstance(node.body, list) else [node.body]):
                visit(ch, q, where, True)
            return
        if isinstance(node, ast.ClassDef):
            for ch in ast.iter_child_nodes(node):
                visit(ch, qual + [node.name], where, infunc)
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("T", "N"):
            calls.append((node.lineno, node.func.id, node, infunc))
            if len(node.args) == 2 and not node.keywords and not any(isinstance(x, ast.Starred) for x in node.args):
                visit(node.args[0], qual, where or "ja", infunc)
                visit(node.args[1], qual, where or "en", infunc)
                return
        if _is_lit(node):
            if id(node) not in doc and _has_ja(node):
                lits.append((node.lineno, ".".join(qual) or "<module>", where, node.value if isinstance(node, ast.Constant) else ast.unparse(node)))
            return
        for ch in ast.iter_child_nodes(node):
            visit(ch, qual, where, infunc)

    visit(tree, [], "", False)
    return lits, calls


def _fields(node) -> list[str]:
    """文字列に差し込むもの: f 文字列は {…} の式（中の文字列の定数は見ない）、ふつうの文字列は % の書式と {} の名前"""
    if isinstance(node, ast.JoinedStr):
        out = []
        for v in node.values:
            if isinstance(v, ast.FormattedValue):
                expr = ast.parse(ast.unparse(v.value), mode="eval").body
                for n in ast.walk(expr):
                    if isinstance(n, ast.Constant) and isinstance(n.value, str):
                        n.value = "S"
                out.append(f"{ast.unparse(expr)}!{v.conversion}:{ast.unparse(v.format_spec) if v.format_spec is not None else ''}")
        return sorted(out)
    out = PCT.findall(node.value)
    try:
        out += ["{" + f + "}" for _, f, _, _ in string.Formatter().parse(node.value) if f is not None]
    except ValueError:
        pass
    return out


def test_messages_are_written_in_both_languages():
    """利用者に見せる文を、日本語だけで書いていない（T か N で、英語も書く）。英語の側には、日本語を入れない"""
    problems = []
    for path in _py_files():
        rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        lits, _ = _scan(path)
        for line, qual, where, value in lits:
            if where == "ja":
                continue
            if where == "en":
                problems.append(f"{rel}:{line} 英語の側に日本語が入っています: {value[:60]}")
                continue
            ok = JA_DATA.get((rel, "*")) or JA_DATA.get((rel, qual))
            if ok == "*" or (ok and value in ok):
                continue
            problems.append(f"{rel}:{line}（{qual}）日本語だけの文字列です。利用者に見せる文は T(日本語, 英語) に。データなら、この試験の JA_DATA に: {value[:60]}")
    assert not problems, "\n" + "\n".join(problems)


def test_T_and_N_are_used_correctly():
    """T と N の引数は 2 つ（T は、N の組を T(*組) で受けてもよい）。T は、読み込みのときや既定値では呼ばない。
    日本語と英語で、差し込むもの（% の書式、{…} の式）が合っている（英語の文だけが、ない名前を使って失敗することがない）"""
    problems = []
    n_pairs = 0
    for path in _py_files():
        rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        if rel == "trapnote/lang.py":
            continue
        _, calls = _scan(path)
        for line, name, node, infunc in calls:
            star = len(node.args) == 1 and isinstance(node.args[0], ast.Starred) and not node.keywords
            if name == "T" and not infunc:
                problems.append(f"{rel}:{line} T を、関数の外か既定値で呼んでいます（そのときの言語で固まる。表には N を使う）")
            if name == "T" and star:
                continue
            if len(node.args) != 2 or node.keywords or any(isinstance(x, ast.Starred) for x in node.args):
                problems.append(f"{rel}:{line} {name} の引数は（日本語, 英語）の 2 つ")
                continue
            ja, en = node.args
            if not (_is_lit(ja) and _is_lit(en)):
                continue
            n_pairs += 1
            fj, fe = _fields(ja), _fields(en)
            if isinstance(ja, ast.JoinedStr) or isinstance(en, ast.JoinedStr):
                left = list(fj)
                for x in fe:
                    if x in left:
                        left.remove(x)
                    else:
                        problems.append(f"{rel}:{line} 英語の {{…}} に、日本語の側にない式があります: {x}")
            elif fj != fe:
                problems.append(f"{rel}:{line} 差し込みの書式が、日本語と英語で違います: {fj} / {fe}")
    assert not problems, "\n" + "\n".join(problems)
    assert n_pairs > 400            # 走査そのものが空振りしていないこと


def test_messages_follow_the_language():
    """処理の名前、選択肢の説明が、設定の言語で出る"""
    from trapnote import detect, jobs, lang

    lang.set_language("en")
    try:
        en = [jobs.ScanJob().label, jobs.MetaJob().label, jobs.TranscodeJob([]).label, jobs.TranscodeJob([], "x").label] + [v for _, v in detect.md_choices()]
        assert en[:4] == ["Folder scan", "Reading metadata", "Playback conversion", "x"]
        assert not [x for x in en if JA.search(x)], en
    finally:
        lang.set_language("ja")
    ja = [jobs.ScanJob().label, jobs.TranscodeJob([]).label] + [v for _, v in detect.md_choices()]
    assert ja[:2] == ["フォルダの走査", "再生用の変換"] and all(JA.search(x) for x in ja), ja
