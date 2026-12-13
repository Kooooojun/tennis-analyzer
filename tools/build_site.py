# build_site.py — bundle every finished session for web/index.html (works from file://, no server needed).
# Reads web/sessions/<s>/strokes.json + notes.json (+ scores.json, reel.mp4 if present) and web/sessions/trend.json,
# writes web/sessions/<s>/data.js (per-stroke summary), web/sessions/<s>/pose/<id>.js (one stroke's frames/world, loaded on demand),
# web/sessions/manifest.js, catalog.js (verified player/session directory) and trend.js. data.js also carries methodVer: prep's work/<s>/<video>/versions.txt (package, model, skeleton
# frame counts) folded for the page's method note; null for work dirs made before versions.txt existed (the page says 未記錄).
import hashlib, json, re, sys
from collections import Counter
from check_findings import ChangeHistory, check
from common import ROOT, file_sha256, load, read_cache, src_fps, work, write_cache
from platform_util import unlink, write_changed
from trend import _score_set

S = ROOT / "web" / "sessions"
POSE = ("frames", "world")  # per-frame arrays: ~99% of the bytes, only needed for the stroke on screen


def compact_hash(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def source_json(path, default=None):
    try: return load(path, default)
    except (OSError, ValueError) as e:
        sys.exit(f"{path.relative_to(ROOT)}: 無法讀取來源 JSON：{e}")


def summaries(d, verify=False):
    """Cache only raw scalar fields; generated n must never become valid citation evidence."""
    source = file_sha256(d / "strokes.json")
    cached = read_cache(work(d.name) / "build_site.json")
    payload = cached.get("payload")
    valid = (cached.get("version") == 1 and cached.get("session") == d.name and cached.get("source") == source
            and isinstance(payload, dict) and cached.get("sha256") == compact_hash(payload)
            and isinstance(payload.get("strokes"), list) and isinstance(payload.get("n"), list)
            and isinstance(payload.get("poses"), list)
            and len(payload["strokes"]) == len(payload["n"]) == len(payload["poses"])
            and all(isinstance(x, dict) and type(x.get("id")) is int and x["id"] >= 0 and "video" in x and "src" in x and not any(k in x for k in POSE)
                    for x in payload["strokes"])
            and all(type(n) is int and n >= 0 for n in payload["n"]))
    if valid and not verify:
        return payload, source, True
    strokes = source_json(d / "strokes.json")
    if not isinstance(strokes, list) or any(not isinstance(x, dict) or type(x.get("id")) is not int or x["id"] < 0 for x in strokes):
        sys.exit(f"{d.name}: strokes.json 的 id 必須是非負整數，沒有寫出任何檔案")
    raw = dict(strokes=[{k: v for k, v in x.items() if k not in POSE} for x in strokes],
               n=[len(x["frames"]) for x in strokes], poses=[])
    # A cache checksum detects damage, not forged evidence: findings always use authoritative source fields.
    if valid and raw["strokes"] == payload["strokes"] and raw["n"] == payload["n"]:
        raw["poses"] = payload["poses"]
        return raw, source, True
    return raw, source, False


def method_ver(s):
    """prep's work/<s>/<video>/versions.txt of every video, folded into one dict for the page's method note.
    None when no video has a readable one (old work dirs: the page says 未記錄); `recorded` of `videos` folders had it."""
    try: names = load(work(s) / "videos.json", False)  # the session's own videos; a folder left behind by a removed video does not count
    except (OSError, ValueError): names = None  # empty or broken file: count the folders instead, never stop the whole build
    dirs = [work(s) / n for n in names if (work(s) / n).is_dir()] if isinstance(names, list) else [p for p in work(s).glob("*") if p.is_dir()]; recs = []
    for p in dirs:
        f = p / "versions.txt"
        kv = dict(l.split("=", 1) for l in f.read_text(encoding="utf-8", errors="replace").splitlines() if "=" in l) if f.is_file() else {}  # never exits: a bad file is just "not recorded"
        if kv.get("mediapipe") and all(kv.get(k, "").isdecimal() for k in ("pose_frames", "pose_detected", "pose_interpolated")): recs.append(kv)
    if not recs: return None
    same = lambda k: " / ".join(sorted({r[k] for r in recs if r.get(k)}))  # videos made with different versions list every one
    total = lambda k: sum(int(r[k]) for r in recs)
    return dict(mediapipe=same("mediapipe"), model=same("pose_model"), sha256=same("pose_model_sha256"), url=same("pose_model_url"), method=same("pose_method"),
                frames=total("pose_frames"), detected=total("pose_detected"), interpolated=total("pose_interpolated"), videos=len(dirs), recorded=len(recs))


ids, ver, built, bad = [], {}, [], []
scores = {p.parent.name: source_json(p) for p in S.glob("*/scores.json")}
runs = ChangeHistory(scores.values())
for d in sorted(p for p in S.iterdir() if p.is_dir()):  # pass 1: build and check everything, write nothing
    if not (d / "strokes.json").exists():
        print(f"skip {d.name}: no strokes.json yet"); continue
    s = d.name; notes = source_json(d / "notes.json", {})
    payload, source, cached = summaries(d, verify=bool(notes.get("findings") or notes.get("overall"))); strokes = payload["strokes"]
    vids = sorted({x["video"] for x in strokes})
    sc = scores.get(s)
    for g in (sc or {}).get("groups", []):
        g["score_set"] = _score_set(g)
    errs = check(notes, strokes, sc, runs=runs) if sc is not None else []  # {} still checks: cites that need scores fail
    bad += [f"{s}: {e}" for e in errs]
    sess = dict(id=s, label=notes.get("label", s[5:].replace("-", "/") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else s),
                checked=sc is not None, srcFps=src_fps(s), methodVer=method_ver(s),
                sub=notes.get("sub", f"{len(vids)} 支影片"), camera=notes.get("camera", ""), showOpen=notes.get("showOpen", False),
                date=notes.get("date", s), players=sorted({x.get("player") or "me" for x in strokes}), scores=sc,
                caveat=notes.get("caveat", ""), findings=notes.get("findings", []), overall=notes.get("overall", []), presets=notes.get("presets", []),
                reel=f"sessions/{s}/reel.mp4" if (d / "reel.mp4").exists() else None)
    n = len(strokes)
    for f in sess["findings"]:
        assert all(1 <= j[0] <= n for j in f.get("jump", [])), f"{s}: finding '{f['title']}' jumps past #{n}"
    built.append((d, s, sess, bool(notes), payload, source, cached))  # only compact fields survive pass 1
if bad: sys.exit("建議的數字對不上（docs/scoring.md §8），沒有寫出任何檔案：\n" + "\n".join(bad))
trend_js = "window.TREND=" + json.dumps(source_json(S / "trend.json", []), ensure_ascii=False, separators=(",", ":")) + ";"
changed = unchanged = shown = no_notes = 0
for d, s, sess, has_notes, payload, source, cached in built:  # pass 2: write
    n = len(payload["strokes"])
    sess["strokes"] = [{**x, "n": n, "src": f"sessions/{s}/{x['src']}"} for x, n in zip(payload["strokes"], payload["n"])]
    js = "(window.SESSIONS=window.SESSIONS||[]).push(" + json.dumps(sess, ensure_ascii=False, separators=(",", ":")) + ");"
    del sess["strokes"]
    (d / "pose").mkdir(exist_ok=True); h = hashlib.sha1(js.encode()); updated = False
    keep = {str(x["id"]) for x in payload["strokes"]}
    for old in (d / "pose").glob("*.js"):  # a re-analysis with fewer strokes must not leave stale skeletons behind
        if re.fullmatch(r"[0-9]+", old.stem) and old.stem not in keep: unlink(old); updated = True
    if cached:
        for x, expected in zip(payload["strokes"], payload["poses"]):
            path = d / "pose" / f"{x['id']}.js"
            data = path.read_bytes() if path.is_file() else b""
            if hashlib.sha256(data).hexdigest() != expected:
                cached = False; break
            h.update(data)
    if not cached:
        h = hashlib.sha1(js.encode()); payload["poses"] = []
        for x in source_json(d / "strokes.json"):  # only one session's skeletons sit in memory, even on a cold build
            pj = f"POSE({json.dumps(s)},{x['id']}," + json.dumps({k: x.get(k) for k in POSE}, separators=(",", ":")) + ");"
            updated = write_changed(d / "pose" / f"{x['id']}.js", pj) or updated; h.update(pj.encode())
            payload["poses"].append(hashlib.sha256(pj.encode()).hexdigest())
        work(s).mkdir(parents=True, exist_ok=True)
        cache_path = work(s) / "build_site.json"
        cache_data = dict(version=1, session=s, source=source, payload=payload, sha256=compact_hash(payload))
        if read_cache(cache_path) != cache_data: write_cache(cache_path, cache_data)
    updated = write_changed(d / "data.js", js) or updated; ver[s] = h.hexdigest()[:10]  # page loads data.js and pose/*.js with ?v=<hash> so browsers cache them
    ids.append(s)
    changed += updated; unchanged += not updated
    no_notes += not has_notes
    if (not has_notes or updated) and shown < 8:
        print(f"{s}: {n} strokes, {len(sess['findings'])} findings{', reel' if sess['reel'] else ''}{'' if has_notes else '  (no notes.json yet)'}")
        shown += 1
index = [dict(id=s, date=sess["date"], n=len(payload["strokes"])) for _, s, sess, _, payload, *_ in built]
# A separate verified directory keeps full-session data out of everyday navigation.
catalog = []
for _, s, sess, _, payload, *_ in built:
    groups = []
    for g in (sess["scores"] or {}).get("groups", []):
        row = {k: g[k] for k in ("player", "kind", "n", "total", "form_n", "form_metrics") if k in g}
        ci = ((g.get("uncertainty") or {}).get("total") or {}).get("ci")
        if ci is not None: row["uncertainty"] = {"total": {"ci": ci}}
        groups.append(row)
    catalog.append(dict(id=s, ver=ver[s], label=sess["label"], camera=sess["camera"], players=sess["players"],
                        counts=dict(Counter(x.get("player") or "me" for x in payload["strokes"])), scores=dict(groups=groups)))
catalog_json = json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))
catalog_ver = hashlib.sha256(catalog_json.encode()).hexdigest()
write_changed(S / "catalog.js", "window.SESSION_CATALOG=" + json.dumps(dict(version=catalog_ver, json=catalog_json), ensure_ascii=False, separators=(",", ":")) + ";")
write_changed(S / "manifest.js", "window.SESSION_IDS=" + json.dumps(ids) + ";window.SESSION_VER=" + json.dumps(ver) + ";window.SESSION_INDEX=" + json.dumps(index) + ";window.SESSION_CATALOG_VER=" + json.dumps(catalog_ver) + ";")
write_changed(S / "trend.js", trend_js)
print(f"{changed} sessions updated, {unchanged} unchanged, {no_notes} without notes.json; open web/index.html")
