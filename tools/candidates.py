# candidates.py <session> — hit sounds where a tracked player's wrist swung, as contact sheets to label by eye.
# Writes work/<s>/cands.json, sheet<idx>.jpg (one candidate each: 12 wide crops around the estimated contact (hit sound - this video's lag) from the original video + 3 whole frames;
# --legacy: the old sheets, 24 candidates per sheet, 5 frames each: -0.75s -0.42s -0.13s contact +0.2s)
# and labels.txt with one "<idx> ? ?" line per candidate for you to fill in.
# Several people tracked (prep.sh people > 1): first writes work/<s>/players.jpg (each tracked person over time) and a players.txt
# template '<video no> <track> ?' to fill with names, then stops. Each hit goes to the person whose wrist swung most into it (swing()),
# and labels.txt lines carry '@name' so a wrong prefill can be corrected.
import hashlib, json, re, sys, cv2, numpy as np
import warnings; warnings.filterwarnings("ignore")
from itertools import groupby
from tempfile import NamedTemporaryFile
from common import ROOT, TOOLS, session, work, videos, tracks, track_file, players, size, FPS, profile_for, save
from common import file_sha256, read_cache, write_cache
from profiles import load_session_profiles
from kind import classify, prefill
from crop import square, wide, cut, brighten
from attrib import matched, wrist_hands, who_hit, unnamed
from match import edge_skipped, HEAD, TAIL
from assemble import cands_fp
from platform_util import imwrite, read_text, replace, unlink, write_text
from proxy import map_pose

OFF = [-45, -25, -8, 0, 12]  # --legacy sheets: 24 candidates per sheet, 5 small square crops each
PER_SHEET = 24
OFF_NEW = [-12, -9, -6, -3, -2, -1, 0, 1, 2, 3, 6, 9]  # default sheets: one candidate per sheet, frames around the estimated contact (60 fps)
WHOLE = [-45, -20, 0]
TILE = (375, 250)  # 4 x 3 crops + a row of whole frames = 1500 x 1000: small enough that an image reader does not shrink it
LEGACY = "--legacy" in sys.argv[2:]


def tile(cap, Ps, f, label, mark=None):
    """Square crop around the torsos of every pose in Ps at frame f (at least 220 px, so a lone player looks as before; with
    several people the crop grows to hold them all, so a hit by someone other than the prefilled player is visible).
    mark: index in Ps of the prefilled player, drawn as a dot on the hips."""
    cap.set(cv2.CAP_PROP_POS_FRAMES, f); ok, im = cap.read()
    H, W = im.shape[:2] if ok else (960, 540)
    cs = [np.nanmean(P[max(0, f - 5):f + 6, [11, 12, 23, 24], :2], axis=(0, 1)) * (W, H) for P in Ps]
    side, x0, y0 = square(np.array([c for c in cs if np.isfinite(c).all()]).reshape(-1, 2), W, H)
    t = cv2.resize(cut(im, x0, y0, side, side), (200, 200)) if ok else np.zeros((200, 200, 3), np.uint8)
    if mark is not None and len(Ps) > 1 and np.isfinite(cs[mark]).all():
        cv2.circle(t, (int((cs[mark][0] - x0) * 200 / side), int((cs[mark][1] - y0) * 200 / side)), 5, (0, 255, 255), -1)
    cv2.putText(t, label, (3, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
    return t


def frames(src, ts):
    """{t: frame} for times ts (s) from video src: one seek, then decode forward, keeping only the frame nearest each time
    (the source may be 59.94 fps: times, not frame numbers). None where the clip has no frame."""
    def scan(cap, sparse):
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, min(ts) - 0.1) * 1000)
        best = {t: (0.03, None) for t in ts}
        end = max(ts) + 0.05
        while True:
            ok, im = (cap.grab(), None) if sparse else cap.read()
            if not ok:
                break
            now = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            closer = [(t, abs(now - t)) for t in ts if abs(now - t) < best[t][0]]
            if sparse and closer:
                ok, im = cap.retrieve()
                if not ok or cap.get(cv2.CAP_PROP_POS_MSEC) / 1000 != now:
                    return None
            for t, dt in closer:
                best[t] = dt, im
            if now > end:
                break
        return {t: b[1] for t, b in best.items()}

    for try_sparse in (True, False):
        cap = cv2.VideoCapture(str(src))
        try:
            # FFmpeg timestamps are available after grab; other backends retain read().
            sparse = try_sparse and cap.isOpened() and cap.getBackendName() == "FFMPEG"
            result = scan(cap, sparse)
            if result is not None:
                return result
        finally:
            cap.release()


def video_backend(p, check_frame=False):
    """Originals must decode a frame before use; opening alone does not prove codec support."""
    cap = cv2.VideoCapture(str(p))
    try:
        if cap.isOpened() and (not check_frame or cap.read()[0]):
            return cap.getBackendName()
    finally:
        cap.release()


def text(t, s, y=22, c=(0, 255, 255)):
    cv2.putText(t, s, (5, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3); cv2.putText(t, s, (5, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, c, 1)


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def write_sheet(path, image, quality):
    """Hash the rendered bytes before publishing, so a partial write cannot become a valid cache hit."""
    tmp = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.stem}.", suffix=".jpg", delete=False) as f:
            tmp = f.name
        if not imwrite(tmp, image, [cv2.IMWRITE_JPEG_QUALITY, quality]):
            return None
        sha = file_sha256(tmp)
        replace(tmp, path)
        return sha
    except OSError as err:
        print(f"warning: could not write {path}: {err}", file=sys.stderr)
        return None
    finally:
        if tmp is not None:
            unlink(tmp)


def sheet(c, idx, Ps, mark, src, low, padded=False):
    """One candidate, 1500x1000: 12 wide crops of the hitter around the estimated contact, hit sound - lag (events.py) (every 3 frames, every frame within 3), brightened,
    cut from the original video when there is one (low: proxy only, the ball is about half as big); under them 3 whole frames
    (-45 -20 0: a feed toss, and who else is there). padded=True 時先反映射所有人的 proxy 姿態到原片。"""
    f = int(round(c["t"] * FPS))
    T = {o: c["t"] + o / FPS for o in OFF_NEW + WHOLE}; F = frames(src, sorted(set(T.values())))
    if all(im is None for im in F.values()): print(f"WARNING: candidate {idx}: no frame decoded from {src.name} at {c['t']:.2f} s, its sheet is black")
    H, W = next((im.shape[:2] for im in F.values() if im is not None), (1080, 1920)); wh = np.array((W, H), float)
    if padded and not low: Ps = [map_pose(P.astype(float), W, H, inverse=True) for P in Ps]
    P = Ps[mark]
    rows, row = [], []
    for o in OFF_NEW:
        q = P[max(0, f + o - 5):f + o + 6].astype(float); sh = np.nanmean(q[:, [11, 12], :2], axis=(0, 1)) * wh; hp = np.nanmean(q[:, [23, 24], :2], axis=(0, 1)) * wh
        L = min(float(np.linalg.norm(sh - hp)), H / 3) if np.isfinite([*sh, *hp]).all() else H / 6  # cap: a pose glitch must not ask for a gigapixel crop
        x0, y0, w, h = wide((sh + hp) / 2 if np.isfinite([*sh, *hp]).all() else wh / 2, max(L, H / 20), W, H)
        t = cv2.resize(brighten(cut(F[T[o]], x0, y0, w, h)), TILE, interpolation=cv2.INTER_AREA if w > TILE[0] else cv2.INTER_CUBIC)
        text(t, f"{idx} {o:+d}" if o else f"{idx} v{c['vn']} {int(c['t'] // 60)}:{c['t'] % 60:04.1f}" + (f" @{c['player']}" if len(Ps) > 1 else ""))
        if o == 0:
            text(t, "est. contact (sound-lag)", y=44)  # ASCII hyphen: putText cannot draw U+2212
            t[:, :3] = t[:, -3:] = (0, 0, 255)
        row.append(t)
        if len(row) == 4: rows.append(np.hstack(row)); row = []
    gw = int(TILE[1] * W / H); g = []
    for o in WHOLE:
        t = cv2.resize(brighten(F[T[o]]), (gw, TILE[1]), interpolation=cv2.INTER_AREA) if F[T[o]] is not None else np.zeros((TILE[1], gw, 3), np.uint8)
        if len(Ps) > 1:
            hp = np.nanmean(P[max(0, f + o - 5):f + o + 6, [23, 24], :2].astype(float), axis=(0, 1))
            if np.isfinite(hp).all(): cv2.circle(t, (int(hp[0] * gw), int(hp[1] * TILE[1])), 6, (0, 255, 255), -1)
            for j, Q in enumerate(Ps):  # the others' wrists as small hollow rings (never cover the ball or racket); several people only
                if j != mark:
                    q = Q[max(0, f + o - 5):f + o + 6, [15, 16]].astype(float); q[q[..., 2] < 0.2] = np.nan
                    for w in np.nanmean(q[..., :2], axis=0):
                        if np.isfinite(w).all(): cv2.circle(t, (int(w[0] * gw), int(w[1] * TILE[1])), 5, (255, 160, 0), 1)
        text(t, f"whole frame {o:+d}"); g.append(t)
    g = np.hstack(g); pad = 4 * TILE[0] - g.shape[1]
    g = np.hstack([g, np.zeros((TILE[1], pad, 3), np.uint8)]) if pad >= 0 else cv2.resize(g, (4 * TILE[0], TILE[1]))
    if low: text(g, "proxy resolution only (no original video): the ball is small", TILE[1] - 12, (0, 0, 255))
    return np.vstack(rows + [g]), all(im is not None for im in F.values())


s = session(); Wd = work(s); V = videos(s); T = {v: tracks(Wd / v) for v in V}
names = players(s)
missing = unnamed(names, V, T)
if missing:  # who-is-who sheet: one row per tracked person, 10 moments spread over the frames where they were seen
    rows = []
    for vn, k in missing:
        v = V[vn - 1]; P = np.load(track_file(Wd / v, "pose", k)); cap = cv2.VideoCapture(str(Wd / v / "proxy.mp4"))
        seen = np.flatnonzero(~np.isnan(P[:, 0, 0]))
        fs = seen[np.linspace(0, len(seen) - 1, 10).astype(int)] if len(seen) else []
        row = [tile(cap, [P], int(f), f"v{vn} t{k} {int(f / 60 // 60)}:{f / 60 % 60:04.1f}") for f in fs]
        rows.append(np.hstack(row + [np.zeros((200, 200, 3), np.uint8)] * (10 - len(row))))
    if not imwrite(Wd / "players.jpg", np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 80]): sys.exit(f"could not write {Wd / 'players.jpg'}")
    with open(Wd / "players.txt", "a", encoding="utf-8", newline="\n") as fh:
        if not names: fh.write("# <video no> <track> <name>: who each tracked person is (see players.jpg). Same name across videos; x = not a player\n")
        fh.writelines(f"{vn} {k} ?\n" for vn, k in missing)
    sys.exit(f"{len(missing)} tracked people need a name: look at {Wd / 'players.jpg'} and replace the ? in {Wd / 'players.txt'}, then re-run")
multi = bool(names)
names = names or {(vn, 0): "me" for vn in range(1, len(V) + 1)}
PROF = load_session_profiles(s)[0]
hand = lambda name: (profile_for(PROF, name) or {"hand": None})["hand"]  # racket hand; None = no profile yet: look at both wrists (assemble.py guesses it later)


def guess(c, pose, world, sz):
    """Pre-fill for labels.txt: the automatic stroke kind when confident, else '?' (you still confirm it and add the drill)."""
    if not c["hand"]: return "?"  # FH/BH flip with the hand: no profile, no guess
    k = classify(pose, int(round(c["t"] * FPS)), c["hand"], world, sz)  # a left-hander's backswing side mirrors
    return prefill(k["kind"], k["conf"])


def active_tracks(v, vn):
    return [k for k in T[v] if names[(vn, k)] != "x"]


def load_poses(directory, ks):
    return {k: np.load(track_file(directory, "pose", k)) for k in ks}


def video_candidates(v, vn):
    ks = active_tracks(v, vn)
    if not ks:
        return []
    directory = Wd / v
    Ps = {k: np.load(track_file(directory, "pose", k)).astype(float) for k in ks}
    prof = {k: hand(names[(vn, k)]) for k in ks}
    sz = size(directory / "proxy.mp4")
    wh = np.array(sz, float) / 540; E = np.load(directory / "events.npy")
    nframes = len(next(iter(Ps.values())))
    skipped = edge_skipped(E, nframes)
    if skipped:
        print(f"影片 {vn}：頭 {HEAD / FPS:g} 秒／尾 {TAIL / FPS:g} 秒內有 {skipped} 個擊球沒算（影片太靠近邊界"
              + ("，影片太短" if nframes < HEAD + TAIL else "") + "）", file=sys.stderr)
    Hd = wrist_hands(Ps, prof, E, wh, sz)
    M = {k: matched(Ps[k], E, wh, Hd[k]) for k in ks}
    hits = []
    for t in sorted({t for m in M.values() for t in m}):
        k = who_hit(Ps, Hd, t, wh)  # who hit it, then: is it a stroke for them
        if t not in M[k]: continue
        _, pk, on, sp, arc = M[k][t]
        if sp >= 0.05 and arc >= 0.7:
            hits.append(dict(v=v, vn=vn, t=float(t), arc=float(arc), sp=float(sp), track=k, player=names[(vn, k)], hand=prof[k]))  # profile hand only: a guessed hand must not pre-fill FH/BH (a wrong guess mirrors them)
    worlds = {}
    for c in hits:
        k = c["track"]
        if c["hand"] and k not in worlds:
            wp = track_file(directory, "pose_world", k)
            worlds[k] = np.load(wp) if wp.exists() else None
        c["prefill"] = guess(c, Ps[k], worlds.get(k), sz)
    return hits


def indexed_videos(candidates):
    return groupby(enumerate(candidates), key=lambda item: item[1]["vn"])


def legacy_rows(vn, hits):
    v = V[vn - 1]; ks = active_tracks(v, vn)
    Ps = list(load_poses(Wd / v, ks).values())
    cap = cv2.VideoCapture(str(Wd / v / "proxy.mp4"))
    try:
        for i, c in hits:
            f = int(round(c["t"] * 60))
            labs = [f"{i} v{c['vn']} {int(c['t'] // 60)}:{c['t'] % 60:04.1f}" + (f" @{c['player']}" if multi else "")] + [f"{o:+d}" for o in OFF[1:]]
            row = np.hstack([tile(cap, Ps, f + o, l, ks.index(c["track"])) for o, l in zip(OFF, labs)]); row[:, -3:] = (0, 0, 255)
            yield i, row
    finally:
        cap.release()


def legacy_sheets(candidates):
    rows, failed = [], []

    def write_page(index):
        if len(rows) % 2: rows.append(np.zeros_like(rows[0]))
        sheet_im = np.vstack([np.hstack(rows[i:i + 2]) for i in range(0, len(rows), 2)])
        path = Wd / f"sheet{index}.jpg"
        if write_sheet(path, sheet_im, 80) is None: failed.append(path.name)
        rows.clear()

    for vn, hits in indexed_videos(candidates):
        for i, row in legacy_rows(vn, hits):
            rows.append(row)
            if len(rows) == PER_SHEET:
                write_page(i // PER_SHEET)
    if rows:
        write_page(i // PER_SHEET)
    return failed


def cached_sheets(candidates):
    cache_path = Wd / "candidate_sheets.json"
    try:
        cached = read_cache(cache_path)
    except OSError as err:
        print(f"warning: could not read {cache_path}: {err}", file=sys.stderr)
        cached = {}
    rendered, failed, low = {}, [], set()
    version = fingerprint([FPS, cv2.__version__, cv2.getBuildInformation(), cv2.getCPUFeaturesLine(), np.__version__,
                           [file_sha256(TOOLS / p) for p in ("candidates.py", "crop.py", "proxy.py", "platform_util.py")]])
    by_stem = {}
    if candidates:
        for p in sorted((ROOT / "videos" / s).iterdir()):
            if p.suffix.lower() in (".mov", ".mp4", ".m4v"):
                by_stem.setdefault(p.stem, []).append(p)
    def render_video(vn, hits):
        v = V[vn - 1]; directory = Wd / v
        ks = active_tracks(v, vn)
        poses = load_poses(directory, ks)
        Ps = list(poses.values())
        originals = by_stem.get(v, ())
        src, backend = next(((p, backend) for p in originals if (backend := video_backend(p, check_frame=True))), (None, None))
        is_low = src is None
        if is_low:
            low.add(v)
            src = directory / "proxy.mp4"
            backend = video_backend(src)
        padding = directory / "proxy_filter.txt"
        padded = padding.is_file()
        pose_hashes = []
        for k, P in poses.items():
            pose_hashes.append((k, P.shape, P.dtype.str, hashlib.sha256(np.ascontiguousarray(P)).hexdigest()))
        input_sha = fingerprint([file_sha256(src), backend, is_low, file_sha256(padding) if padded else None, pose_hashes])
        for i, c in hits:  # each candidate decodes only ~0.9 s of its video
            path = Wd / f"sheet{i}.jpg"
            key = fingerprint([version, input_sha, i, c])
            entry = cached.get(str(i))
            if isinstance(entry, list) and len(entry) == 2 and entry[0] == key and not path.is_symlink():
                try:
                    if file_sha256(path) == entry[1]:
                        rendered[str(i)] = entry
                        continue
                except OSError:
                    pass  # An unreadable JPEG needs to be rendered again.
            im, complete = sheet(c, i, Ps, ks.index(c["track"]), src, is_low, padded=padded)
            sha = write_sheet(path, im, 85)
            if sha is None:
                failed.append(path.name)
            elif complete:
                rendered[str(i)] = [key, sha]

    for vn, hits in indexed_videos(candidates):
        render_video(vn, hits)
    if rendered != cached:
        try:
            write_cache(cache_path, rendered)
        except OSError as err:
            print(f"warning: could not write {cache_path}: {err}", file=sys.stderr)
    if low: print("no original video for", sorted(low), "- sheets from proxy.mp4 only (about half the resolution, the ball is small)")
    return failed


C = [c for vn, v in enumerate(V, 1) for c in video_candidates(v, vn)]
cands_path = Wd / "cands.json"
save(cands_path, C)

failed = legacy_sheets(C) if LEGACY else cached_sheets(C)
if failed:
    sys.exit(f"could not write {len(failed)} sheet(s) in {Wd}: {failed[:5]}. "
             "Any existing labels.txt was kept. Fix the sheet write errors and re-run before labelling.")
sheet_count = (len(C) + PER_SHEET - 1) // PER_SHEET if LEGACY else len(C)

lab = Wd / "labels.txt"
if lab.exists():
    old = next((l.split()[2] for l in read_text(lab).splitlines() if l.startswith("# cands ") and len(l.split()) > 2), None)
    print("labels.txt exists, left untouched" + ("" if old in (None, cands_fp(cands_path)) else
          ". WARNING: it was written for other candidates, its lines now point at other hits; assemble.py will refuse it. Move it aside and re-run to get a fresh one"))
else:
    G = [c["prefill"] for c in C]
    write_text(lab, "# idx kind drill [@player]   kind: FH BH SV OH, or x = not a player / not a hit (keep a line only if the sheet shows the ball on the strings or leaving them; else x + why: dropped in-hand shadow follow-through pickup no-swing). A kind already filled in is a guess about the swing, NOT proof of contact; fill each ? from its sheet, never in bulk."
                   "  drill: feed rally high unsure (SV takes none). @player: who hit it (prefilled from players.txt, change it if the crop shows someone else). Anything after is a comment\n"
                   + f"# cands {cands_fp(cands_path)}   (which candidates these lines belong to; leave it)\n"
                   + "".join(f"{i} {g} ?{' @' + c['player'] if multi else ''}\n" for i, (g, c) in enumerate(zip(G, C))))
    print("auto kind pre-filled for", sum(g != "?" for g in G), "of", len(G))
print(len(C), "candidates,", sheet_count, "sheets in", Wd)

expected = {f"sheet{i}.jpg" for i in range(sheet_count)}
for old in Wd.glob("sheet*.jpg"):
    if old.name not in expected and re.fullmatch(r"sheet[0-9]+\.jpg", old.name) and (old.is_file() or old.is_symlink()):
        try: unlink(old)
        except PermissionError: print(f"warning: cannot delete {old} (open in another program?), left it")
