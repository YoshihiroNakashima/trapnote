"""YOLO 形式の学習データ（<種>/images/*.png|jpg + <種>/labels/*.txt）を TrapNote のプロジェクトとして読む

フォルダの作り（例 F:\\Data）
  Boar/images/N180712_BSN0870_IMG0047_img450.png     … 1 枚 = 動画の 1 フレーム
  Boar/labels/N180712_BSN0870_IMG0047_img450.txt     … YOLO の枠: 「class cx cy w h」（0〜1 の正規化。class はこのフォルダでは 0 = 動物）
  Back/images/...                                     … 動物なし（labels なし）
読み方
  1. そのフォルダをプロジェクトとして開き、走査で画像を登録する（通常の流れ）
  2. 「YOLO ラベルを読む」: 最上位フォルダ名 → 種（対応表は画面で直せる）を確認済みの判定にし、labels の枠を検出枠（detections）として入れる。
     画像名の N180712_BSN0870_IMG0047_img450 から 季節 N180712・地点 BSN0870 を付ける（パターンに合えば）
枠は MegaDetector の枠と同じ表に入るので、重ね描きも、第 3 段階の追加学習（枠の切り出し）もそのまま使える"""
from __future__ import annotations

import json
import logging
import os
import re
from collections import Counter

from .db import now_iso
from .lang import T

log = logging.getLogger(__name__)
ITEM_RE = re.compile(r"^(?P<folder>[^/]+)/images/(?P<name>[^/]+)$")
NAME_RE = re.compile(r"^(?P<season>[A-Za-z]\d{6})_(?P<station>[A-Za-z]+\d+)_(?P<video>.+?)(?:_img(?P<frame>\d+)|_FPS_(?P<frame2>\d+)|_(?P<frame3>\d+))?$")   # N180712_BSN0870_IMG0047_img450 / N210415_BSN0553_IMG0472_FPS_0008 など
BACK_NAMES = {"back", "background", "empty", "blank", "none", "negative"}
from .species import _squash, is_bird_label     # 鳥の種名の当たり（種リストの guess_code と同じ表）


def _guess(sl, folder: str) -> str | None:
    f = folder.strip().lower()
    if f in BACK_NAMES:
        return "empty"
    code = sl.guess_code(folder)
    if code:
        return code
    rows = sl.by_code()
    if is_bird_label(_squash(folder)) and "bird" in rows:
        return "bird"
    return None


def preview(project) -> dict:
    """最上位フォルダごとの画像数・ラベル数と、種の当たり（画面の対応表の元）"""
    db = project.db
    rows = db.q("SELECT rel_path FROM items WHERE kind='image' AND missing=0")
    folders: Counter = Counter()
    for r in rows:
        m = ITEM_RE.match(r["rel_path"])
        if m:
            folders[m.group("folder")] += 1
    out = []
    for folder, n in sorted(folders.items()):
        ldir = os.path.join(project.root, folder, "labels")
        n_labels = len([f for f in os.listdir(ldir) if f.lower().endswith(".txt")]) if os.path.isdir(ldir) else 0
        out.append(dict(folder=folder, n_images=n, n_labels=n_labels, guess=_guess(project.species, folder)))
    n_named = sum(1 for r in rows if ITEM_RE.match(r["rel_path"]) and NAME_RE.match(os.path.splitext(os.path.basename(r["rel_path"]))[0]))
    return dict(folders=out, n_images=len(rows), n_matching=sum(folders.values()), n_named=n_named)


def parse_label_file(path: str) -> list[tuple[float, float, float, float, float, int]]:
    """YOLO の txt → [(x, y, w, h, conf, class)]（x, y は左上、0〜1）"""
    boxes = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) < 5:
                    continue
                try:
                    cls = int(float(parts[0]))
                    cx, cy, w, h = (float(v) for v in parts[1:5])
                    conf = float(parts[5]) if len(parts) > 5 else 1.0
                except ValueError:
                    continue
                x, y = max(0.0, cx - w / 2), max(0.0, cy - h / 2)
                w, h = min(w, 1.0 - x), min(h, 1.0 - y)
                if w <= 0 or h <= 0:
                    continue
                boxes.append((round(x, 4), round(y, 4), round(w, 4), round(h, 4), round(min(1.0, max(0.0, conf)), 4), cls))
    except OSError:
        pass
    return boxes


def import_yolo(project, mapping: dict[str, str | None], by: str | None, as_verified: bool = True, set_station: bool = True,
                overwrite_verified: bool = False, progress=None, station_only: bool = False) -> dict:
    """mapping = {フォルダ名: 種コード or None（読まない）}。返り値は件数。station_only なら枠も判定も触らず、画像名から季節・地点だけ付け直す"""
    from .judge import update_agree
    db = project.db
    if set_station and project.setting("pattern") in ("{station}/{file}", "{season}/{station}/{file}", ""):
        project.update_settings(dict(pattern="{species_folder}/{sub}/{file}"))      # 季節・地点は画像名から付けるので、フォルダのパターンでは付けない
    rows = db.q("SELECT id, rel_path, status FROM items WHERE kind='image' AND missing=0")
    n_items = n_boxes = n_skipped = n_noboxes = n_station = 0
    by = by or "yolo"
    ids = []
    for start in range(0, len(rows), 300):             # 300 件ずつ確定（走査やサムネイル作成を長く待たせない）
      with db.tx() as cur:
        for k in range(start, min(start + 300, len(rows))):
            r = rows[k]
            if progress and k % 100 == 0:
                progress(k, len(rows))
            m = ITEM_RE.match(r["rel_path"])
            if not m:
                continue
            folder, name = m.group("folder"), m.group("name")
            if folder not in mapping or mapping[folder] is None:
                continue
            code = mapping[folder]
            stem = os.path.splitext(name)[0]
            if station_only:
                nm = NAME_RE.match(stem)
                if nm:
                    cur.execute("UPDATE items SET season=?, station=? WHERE id=?", (nm.group("season"), nm.group("station"), r["id"]))
                    n_station += 1
                n_items += 1
                continue
            if r["status"] == "verified" and not overwrite_verified:
                n_skipped += 1
                continue
            boxes = parse_label_file(os.path.join(project.root, folder, "labels", stem + ".txt"))
            # 検出枠（MegaDetector の枠と同じ表）
            cur.execute("DELETE FROM detections WHERE item_id=?", (r["id"],))
            for x, y, w, h, conf, cls in boxes:
                cur.execute("INSERT INTO detections(item_id, t_sec, category, conf, x, y, w, h, species, sp_conf) VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (r["id"], 0.0, "animal", conf, x, y, w, h, code if code not in ("empty", "human", "vehicle", "area") else None, 1.0 if code not in ("empty", "human", "vehicle", "area") else None))
            summary = dict(n_frames=1, animal_frames=1 if boxes else 0, person_frames=0, vehicle_frames=0,
                           max_animal=max([b[4] for b in boxes], default=0.0), max_person=0.0, max_vehicle=0.0,
                           max_area=round(max([b[2] * b[3] for b in boxes], default=0.0), 4), animal_threshold=0.2, person_threshold=0.2,
                           animal=bool(boxes), person=False, vehicle=False, model="yolo-labels", at=now_iso())
            cur.execute("UPDATE items SET det_state=1, det_json=?, cls_state=0, cls_json=NULL, meta_error=NULL, n_boxes=? WHERE id=?",
                        (json.dumps(summary, ensure_ascii=False), len([b for b in boxes if b[4] >= 0.2]), r["id"]))
            n_boxes += len(boxes)
            if not boxes:
                n_noboxes += 1
            # 判定（フォルダ名の種。確認済み）
            cur.execute("DELETE FROM judgements WHERE item_id=?", (r["id"],))
            cur.execute("DELETE FROM field_values WHERE item_id=? AND judgement_id IS NOT NULL", (r["id"],))
            cur.execute("INSERT INTO judgements(item_id, species, confidence, origin, model, created_at, created_by) VALUES(?,?,?,?,?,?,?)",
                        (r["id"], code, None, "manual" if as_verified else "csv", "yolo:" + folder, now_iso(), by))
            if as_verified:
                cur.execute("UPDATE items SET status='verified', verified_by=?, verified_at=?, updated_at=? WHERE id=?", (by, now_iso(), now_iso(), r["id"]))
            else:
                cur.execute("UPDATE items SET status='auto', verified_by=NULL, verified_at=NULL, updated_at=? WHERE id=?", (now_iso(), r["id"]))
            # 画像名から季節・地点
            if set_station:
                nm = NAME_RE.match(stem)
                if nm:
                    cur.execute("UPDATE items SET season=?, station=?, pattern_json=? WHERE id=?",
                                (nm.group("season"), nm.group("station"), json.dumps(dict(video=nm.group("video"), frame=nm.group("frame") or nm.group("frame2") or nm.group("frame3") or "", species_folder=folder), ensure_ascii=False), r["id"]))
                    n_station += 1
                else:                                 # 名前から取れない画像は、フォルダのパターンで付いた "images" などの地点を消す
                    cur.execute("UPDATE items SET season=NULL, station=NULL, pattern_json=? WHERE id=?", (json.dumps(dict(species_folder=folder), ensure_ascii=False), r["id"]))
            n_items += 1
            ids.append(r["id"])
    for start in range(0, len(ids), 900):
        update_agree(db, ids[start:start + 900])
    return dict(items=n_items, boxes=n_boxes, no_boxes=n_noboxes, skipped_verified=n_skipped, station_set=n_station)


# ---------- 書き出し（YOLO 形式: images/ と labels/） ----------
def _yolo_line(cls: int, x: float, y: float, w: float, h: float) -> str:
    return f"{cls} {x + w / 2:.6f} {y + h / 2:.6f} {w:.6f} {h:.6f}"


def _out_stem(rel_path: str) -> str:
    """書き出すファイルの名前（拡張子なし）。YOLO の作り（<種>/images/<名前>）のプロジェクトでは元の名前、
    ふつうのプロジェクトでは、フォルダの各段を _ でつないだ名前（St01/IMG_0001.AVI → St01_IMG_0001。地点が違えば同じファイル名でも重ならない）"""
    m = ITEM_RE.match(rel_path)
    if m:
        return os.path.splitext(m.group("name"))[0]
    return "_".join(x for x in os.path.splitext(rel_path)[0].replace("\\", "/").split("/") if x)


def _same_box(d, t: float, bbox) -> bool:
    return abs(float(d["t_sec"]) - float(t)) < 0.011 and sum(abs(float(a) - float(b)) for a, b in zip((d["x"], d["y"], d["w"], d["h"]), bbox)) < 0.002


def frame_plan(project, it: dict, dets: list, a_th: float, p_th: float, frames: str = "anchor") -> tuple[list[float], list[tuple]]:
    """動画 1 本から書き出すフレームの時刻と、ラベルに書かない枠（「学習から外す」にした枠の (秒, [x, y, w, h])）。
    frames = "anchor": 学習フレーム（追加学習に使う枠。人が確定したときに選んでいた枠、選んでいなければ信頼度の最も高い枠。種が複数なら種ごとに 1 枚）のフレームだけ。
                       学習に使う枠の記録（特徴量）がない動画（検出のみ）は、信頼度の最も高い動物の枠のフレーム
    frames = "all":    閾値以上の枠のあるフレームを全部"""
    ok = [d for d in dets if float(d["conf"]) >= (a_th if d["category"] == "animal" else p_th)]
    if not ok:
        return [], []
    excl: list[tuple] = []
    anchor_t: list[float] = []
    try:
        from . import train
        ic = train.item_crops(project, it["id"])
        crops = {c["k"]: c for c in ic.get("crops") or []}
        excl = [(c["t"], c["bbox"]) for c in crops.values() if c.get("excluded")]
        anchor_t = sorted({float(crops[k]["t"]) for k in (ic.get("anchors") or {}).values() if k in crops})
    except Exception as e:                       # 特徴量を読めない・numpy がない（Lite）など: 枠だけで決める
        log.debug(T("学習フレームを決められません %s: %s", "Cannot decide the training frame %s: %s"), it.get("rel_path"), e)
    if frames == "all":
        return sorted({float(d["t_sec"]) for d in ok}), excl
    if anchor_t:
        return anchor_t, excl
    kept = [d for d in ok if not any(_same_box(d, t, b) for t, b in excl)] or ok
    best = max([d for d in kept if d["category"] == "animal"] or kept, key=lambda d: (float(d["conf"]), -float(d["t_sec"])))
    return [float(best["t_sec"])], excl


def export_yolo(project, out_dir: str, f: dict | None = None, per_species: bool = True, class_mode: str = "animal0", write_images: bool = True,
                in_place: bool = False, progress=None, stop=None, frames: str = "anchor") -> dict:
    """検出枠を YOLO 形式で書く（画像とラベルの組）。
    in_place: 「<種>/images/画像」の作りのプロジェクトで、元の「<種>/labels/同名.txt」に書き戻す（out_dir は使わない）
    そうでなければ out_dir の下に <種のフォルダ>/images（静止画はコピー、動画はフレームを切り出した JPEG）と <種のフォルダ>/labels（同じ名前の .txt）を作る
    frames: 動画から書き出すフレーム。anchor = 学習フレームだけ（1 動画 1 枚。種が複数なら種ごとに 1 枚）/ all = 枠のあるフレームを全部（frame_plan）
    class_mode: animal0 = 動物の枠を class 0（人・車は書かない）/ species = 種ごとの番号（人・車も）。番号と名前の対応は classes.txt
    ラベルに書くのは、判定の閾値（動物の信頼度、人・車の信頼度）以上の枠。「学習から外す」にした枠は書かない。
    枠のない静止画は空のラベル（背景）として書く。枠のない動画は書かない。人が「動物なし」と確定した動画に枠があれば、そのフレームを空のラベル（背景）で書く（animal0 のとき）"""
    import shutil
    from .export import _iter_items
    from .detect import read_frames
    from .judge import human_codes
    from .species import FIXED
    db = project.db
    sl = project.species
    label_of = {r["code"]: (r.get("csv_label") or r.get("name_en") or r["code"]) for r in sl.rows}
    for fx in FIXED:
        label_of.setdefault(fx["code"], fx["csv_label"])
    classes: list[str] = ["animal"]
    cidx: dict[str, int] = {}
    if class_mode == "species":
        classes = []
        for r in sl.rows:
            if r.get("enabled") and r["code"] not in cidx:
                cidx[r["code"]] = len(classes)
                classes.append(label_of[r["code"]])
        for code in ("human", "vehicle"):
            cidx[code] = len(classes)
            classes.append(label_of[code])
    a_th, p_th = float(project.setting("animal_threshold") or 0.2), float(project.setting("person_threshold") or 0.2)
    frames = frames if frames in ("anchor", "all") else "anchor"
    n_items = n_labels = n_boxes = n_images = n_skip = 0
    used: dict[str, str] = {}                # 書き出し先の名前（小文字）→ 元の相対パス（同じ名前になる別の対象には _2, _3 を付ける）
    if not in_place:
        os.makedirs(out_dir, exist_ok=True)
    rows_all = list(_iter_items(db, f or {}))
    for k, (it, js, fv, auto) in enumerate(rows_all):
        if stop and stop():
            break
        if progress and k % 50 == 0:
            progress(k, len(rows_all))
        human = human_codes(it["status"], [dict(species=j["species"], origin=j.get("origin")) for j in js])
        animals = [c for c in human if c not in ("area", "human", "vehicle", "empty", "unknown", "poor_visibility")]
        first = animals[0] if animals else (next(iter(human)) if human else None)
        folder = (label_of.get(first, first) if first else "Unlabeled") if per_species else ""
        folder = re.sub(r'[\\/:*?"<>|]+', "_", folder)
        dets = db.q("SELECT t_sec, category, conf, x, y, w, h, species FROM detections WHERE item_id=? ORDER BY t_sec, id", (it["id"],))
        src = project.abs_path(it["rel_path"])
        stem = _out_stem(it["rel_path"])

        def cls_of(d) -> int | None:
            if class_mode != "species":
                return 0 if d["category"] == "animal" else None
            if d["category"] == "person":
                return cidx.get("human")
            if d["category"] == "vehicle":
                return cidx.get("vehicle")
            code = d["species"] if d["species"] in animals else first
            return cidx.get(code) if code else None

        def lines_of(ds) -> list[str]:
            out = []
            if human and not animals and "empty" in human and class_mode != "species":   # 人が「動物なし」と確定した対象: 枠があっても背景として書く
                return out
            for d in ds:
                c = cls_of(d)
                if c is not None:
                    out.append(_yolo_line(c, d["x"], d["y"], d["w"], d["h"]))
            return out
        if in_place:
            m = ITEM_RE.match(it["rel_path"])
            if not m or it["kind"] != "image":
                n_skip += 1
                continue
            ldir = os.path.join(project.root, m.group("folder"), "labels")
            os.makedirs(ldir, exist_ok=True)
            lines = lines_of(dets)
            with open(os.path.join(ldir, os.path.splitext(m.group("name"))[0] + ".txt"), "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + ("\n" if lines else ""))
            n_labels += 1
            n_boxes += len(lines)
            n_items += 1
            continue
        idir = os.path.join(out_dir, folder, "images") if folder else os.path.join(out_dir, "images")
        ldir = os.path.join(out_dir, folder, "labels") if folder else os.path.join(out_dir, "labels")
        base, n_dup = stem, 1
        while used.get(f"{folder}/{stem}".lower(), it["rel_path"]) != it["rel_path"]:
            n_dup += 1
            stem = f"{base}_{n_dup}"
        used[f"{folder}/{stem}".lower()] = it["rel_path"]
        if it["kind"] == "image":
            os.makedirs(idir, exist_ok=True)
            os.makedirs(ldir, exist_ok=True)
            lines = lines_of([d for d in dets if float(d["conf"]) >= (a_th if d["category"] == "animal" else p_th)])
            if write_images and os.path.isfile(src):
                dst = os.path.join(idir, stem + os.path.splitext(it["rel_path"])[1])
                if not os.path.isfile(dst):
                    shutil.copy2(src, dst)
                n_images += 1
            with open(os.path.join(ldir, stem + ".txt"), "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + ("\n" if lines else ""))
            n_labels += 1
            n_boxes += len(lines)
        else:                                  # 動画: フレームを切り出して JPEG で書く
            times, excl = frame_plan(project, it, dets, a_th, p_th, frames)
            if not times:
                n_skip += 1
                continue
            have: dict[float, object] = {}
            if write_images:
                try:
                    have = {ft: im for ft, im in read_frames(src, times, it.get("fps"))}
                except Exception as e:
                    log.warning(T("フレームを読めません %s: %s", "Cannot read the frame %s: %s"), it["rel_path"], e)
                if not have:
                    n_skip += 1
                    continue
            os.makedirs(idir, exist_ok=True)
            os.makedirs(ldir, exist_ok=True)
            for t in times:
                name = f"{stem}_t{int(round(t * 1000)):07d}"
                if write_images:
                    ft = min(have.keys(), key=lambda x: abs(x - t))
                    have[ft].save(os.path.join(idir, name + ".jpg"), "JPEG", quality=92)
                    n_images += 1
                on = [d for d in dets if abs(float(d["t_sec"]) - t) < 0.011 and float(d["conf"]) >= (a_th if d["category"] == "animal" else p_th)
                      and not any(_same_box(d, et, eb) for et, eb in excl)]
                lines = lines_of(on)
                with open(os.path.join(ldir, name + ".txt"), "w", encoding="utf-8") as fh:
                    fh.write("\n".join(lines) + ("\n" if lines else ""))
                n_labels += 1
                n_boxes += len(lines)
        n_items += 1
    if not in_place:
        with open(os.path.join(out_dir, "classes.txt"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(classes) + "\n")
    return dict(out_dir=out_dir if not in_place else project.root, items=n_items, labels=n_labels, boxes=n_boxes, images=n_images, skipped=n_skip, classes=classes, frames=frames)
