# export_session.py <session> [--summary] — one 150-frame clip per stroke (contact at frame 90; clamped to the video start/end, so shorter clips carry their own contact index) plus trimmed pose
# -> web/sessions/<s>/clips/sNN.mp4 and web/sessions/<s>/strokes_raw.json. Stroke numbers here are what refine.json refers to.
import hashlib, json, re, subprocess, sys, numpy as np
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from common import session, work, web, load, save, KEEP, PORTRAIT, track_file, file_sha256, read_cache, write_cache
from platform_util import replace, unlink

ENCODE = ["ffmpeg", "-v", "error", "-y", "-ss", "{seek}", "-i", "{proxy}", "-frames:v", "{frames}", "-an",
          "-c:v", "libx264", "-preset", "slow", "-crf", "26", "-g", "10", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "{output}"]
WORKERS = 2


def clip_binding(path, source):
    prefix = recipe_digest + source.encode("ascii") + b"\0"
    with path.open("rb") as f:
        return hashlib.file_digest(f, lambda: hashlib.sha256(prefix)).hexdigest()


def encode(job):
    proxy, seek, count, output, source = job
    args = [arg.format(seek=seek, proxy=proxy, frames=count, output=output) for arg in ENCODE]
    try:
        subprocess.run(args, check=True)
    except subprocess.CalledProcessError as err:
        sys.exit(f"ffmpeg failed for clip {output.name} from {proxy.parent.name} (exit {err.returncode})")
    return output.name, clip_binding(output, source)


def stroke_segments(strokes, wd):
    tracks = defaultdict(list)
    video_numbers = {}
    for i, x in enumerate(strokes):
        v = x["video"]
        tracks[v, x.get("track", 0)].append((i, x))
        video_numbers.setdefault(v, x["vn"])

    segments = [None] * len(strokes)
    for (v, track), hits in tracks.items():
        pose = np.load(track_file(wd / v, "pose", track), mmap_mode="r")
        world_path = track_file(wd / v, "pose_world", track)
        world_pose = np.load(world_path, mmap_mode="r") if world_path.exists() else None
        if world_pose is not None and len(world_pose) != len(pose):
            print(f"warning: video {video_numbers[v]} track {track}: pose_world has {len(world_pose)} frames, pose has {len(pose)}; using 2D only", file=sys.stderr)
            world_pose = None
        for i, x in hits:
            a = max(0, x["f"] - 90); n = min(150, len(pose) - a); name = f"s{i:02d}.mp4"
            seg = pose[a:a + n][:, KEEP]
            frames = [None if np.isnan(fr[0, 0]) else [[round(float(p[0]), 3), round(float(p[1]), 3), round(float(p[2]), 2)] for p in fr] for fr in seg]
            world = [None if np.isnan(fr[0, 0]) else [[round(float(c), 3) for c in p] for p in fr] for fr in world_pose[a:a + n][:, KEEP]] if world_pose is not None else None
            t = x["t"]
            row = dict(id=i, kind=x["kind"], t=t, video=x["vn"], clock=f"{x['vn']}·{int(t // 60)}:{t % 60:04.1f}", src=f"clips/{name}", contact=x["f"] - a,
                       knee=x["knee"], knee3d=x.get("knee3d"), knee_warn=x.get("knee_warn"), knee_warn_why=x.get("knee_warn_why"), cam_az=x.get("cam_az"), open_min=x["open_min"], open_contact=x["open_contact"], contact_h=x["contact_h"], contact_fwd=x.get("contact_fwd"), prep=x.get("prep"), prep_trunc=x.get("prep_trunc"), elbow=x["elbow"], vis=x["vis"],
                       drill=x["drill"], player=x.get("player") or "me", track=x.get("track", 0), **{k: x[k] for k in ("hand", "hand_guess", "backhand") if k in x}, size=x.get("size", PORTRAIT), frames=frames, **({"world": world} if world else {}))
            segments[i] = a, n, name, row
        del pose, world_pose
    return segments


s = session(); Wd = work(s); D = web(s); clips = D / "clips"; clips.mkdir(parents=True, exist_ok=True)
r = load(Wd / "strokes_all.json")
segments = stroke_segments(r, Wd)
proxies = {v: Wd / v / "proxy.mp4" for v in {x["video"] for x in r}}
proxy_hashes = {v: file_sha256(p) for v, p in proxies.items()}
version = subprocess.run(["ffmpeg", "-version"], check=True, capture_output=True, encoding="utf-8", errors="replace").stdout if r else ""
recipe = [version, ENCODE]
recipe_digest = hashlib.sha256(json.dumps(recipe, separators=(",", ":")).encode("utf-8")).digest()
cache_path = Wd / "export_cache.json"
cache = read_cache(cache_path)
previous = cache.get("clips")
if cache.get("recipe") != recipe or not isinstance(previous, dict):
    previous = {}
old_clips = [p for p in clips.glob("s*.mp4") if re.fullmatch(r"s[0-9]{2,}\.mp4", p.name) and not p.is_symlink() and p.is_file()]
donors = {}
for old_clip in old_clips:
    old = previous.get(old_clip.name)
    if isinstance(old, dict) and isinstance(old.get("source"), str) and isinstance(old.get("binding"), str):
        donors.setdefault(old["source"], {})[old_clip] = old["binding"]
entries = {}
out = []
with TemporaryDirectory(prefix=".export-", dir=clips) as tmp:
    staged = Path(tmp)
    new_clips = []
    jobs = []
    for x, (a, n, name, row) in zip(r, segments):
        clip = clips / name
        seek = f"{a / 60:.4f}"
        source = f"{proxy_hashes[x['video']]}:{a}:{n}:{seek}"
        matching = donors.get(source, {})
        if clip in matching and matching[clip] == clip_binding(clip, source):
            entries[name] = {"source": source, "binding": matching[clip]}
        else:
            new = staged / name
            donor = next((p for p, binding in matching.items() if p != clip and clip_binding(p, source) == binding), None)
            if donor is not None:
                copy2(donor, new)
            if donor is not None and clip_binding(new, source) == matching[donor]:
                entries[name] = {"source": source, "binding": matching[donor]}
            else:
                jobs.append((proxies[x["video"]], seek, n, new, source))
                entries[name] = {"source": source}
            new_clips.append(new)
        out.append(row)
    if jobs:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for start in range(0, len(jobs), WORKERS):
                for name, binding in pool.map(encode, jobs[start:start + WORKERS]):
                    entries[name]["binding"] = binding
    raw = staged / "strokes_raw.json"
    save(raw, out, compact=True)
    for new in new_clips:
        replace(new, clips / new.name)
    raw_out = D / raw.name
    if raw_out.is_symlink() or not raw_out.is_file() or file_sha256(raw) != file_sha256(raw_out):
        replace(raw, raw_out)
updated = {"recipe": recipe, "clips": entries}
if updated != cache:
    write_cache(cache_path, updated)
for old in old_clips:
    if old.name not in entries:
        unlink(old)
if "--summary" in sys.argv[2:]:
    print(f"{len(out)} clips -> {D} ({len(jobs)} encoded, {len(out) - len(jobs)} reused)")
else:
    for x in out: print(x["id"] + 1, x["kind"], x["drill"], x["clock"], x["knee"], None if x["contact_h"] is None else round(x["contact_h"] * 100))
    print(len(out), "clips ->", D)
