import hashlib, json, sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from platform_util import read_text, replace, unlink, utf8_stdout, write_changed

utf8_stdout()

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
FPS = 60
PORTRAIT = (540, 960)  # proxy size before landscape support; strokes saved without "size" are this
# indices kept per frame in the web data: nose, shoulders, elbows, wrists, hips, knees, ankles, heels, toes
KEEP = [0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32]


def session(argv=None):
    argv = sys.argv if argv is None else argv
    if len(argv) < 2:
        sys.exit(f"usage: {Path(argv[0]).name} <session, e.g. 2026-11-05>")
    s = argv[1]
    if not (ROOT / "videos" / s).is_dir():
        sys.exit(f"videos/{s}/ not found")
    return s


def work(s):
    return ROOT / "work" / s


def web(s):
    return ROOT / "web" / "sessions" / s


def src_fps(s):
    """Lowest source fps prep.sh recorded for the session's videos, or None when unknown (older work dirs)."""
    fps = [int(t) for p in work(s).glob("*/src_fps.txt") if (t := read_text(p).strip()).isdigit() and int(t) > 0]
    return min(fps) if fps else None


def videos(s):
    """Work subdirs in clock order: the n-th video is shown as 'n·m:ss' on the page."""
    return json.loads(read_text(work(s) / "videos.json"))


def tracks(d):
    """Tracked people in one video's work dir d: [0, 1, ..]. pose.npy is track 0, pose_t1.npy track 1 (see pose_full.py)."""
    return [0] + sorted(int(p.stem[6:]) for p in d.glob("pose_t*.npy"))


def track_file(d, kind, k=0):
    """kind 'pose', 'pose_world' or 'match' -> d/pose.npy for track 0, d/pose_t2.npy for track 2."""
    return d / f"{kind}{f'_t{k}' if k else ''}.npy"


def players(s):
    """work/<s>/players.txt -> {(video no, track): name}. One line per tracked person: '<video no> <track> <name>', name x = ignore."""
    p = work(s) / "players.txt"
    if not p.exists(): return {}
    rows = [l.split("#")[0].split() for l in read_text(p).splitlines()]; rows = [r for r in rows if r]
    bad = [r for r in rows if len(r) != 3 or not (r[0].isdigit() and r[1].isdigit()) or r[2] == "?"]
    if bad: sys.exit(f"players.txt lines must be '<video no> <track> <name>' (fill in every ?): {bad[:5]}")
    return {(int(r[0]), int(r[1])): r[2] for r in rows}


def size(proxy):
    """(width, height) of a proxy.mp4: 540x960 portrait or 960x540 landscape."""
    import cv2
    cap = cv2.VideoCapture(str(proxy)); wh = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)); cap.release()
    if not all(wh): sys.exit(f"cannot read {proxy}")
    return wh


def load(p, default=None):
    p = Path(p)
    if not p.exists():
        if default is not None:
            return default
        sys.exit(f"missing {p.relative_to(ROOT)}")
    return json.loads(read_text(p))


def save(p, obj, compact=False):
    write_changed(p, json.dumps(obj, ensure_ascii=False, separators=(",", ":")) if compact
                  else json.dumps(obj, ensure_ascii=False, indent=1))


def file_sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_cache(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def write_cache(path, data):
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as f:
        tmp = f.name
    try:
        save(tmp, data, compact=True)
        replace(tmp, path)
    finally:
        unlink(tmp)


def load_profiles():
    """work/profiles.json (private, not in git): {"<player>": {"hand": "R"|"L", "backhand": "one"|"two"}}. Missing file = {}."""
    return load(ROOT / "work" / "profiles.json", {})


def profile_for(profiles, name):
    """Validated profile of one player, or None when not set (then the hand is guessed and flagged). Bad values raise, never default to R."""
    p = profiles.get(name)
    if p is None: return None
    if not isinstance(p, dict) or p.get("hand") not in ("R", "L") or p.get("backhand") not in (None, "one", "two"):
        raise ValueError(f"profiles.json['{name}'] must look like {{'hand': 'R'|'L', 'backhand': 'one'|'two'}}, got {p!r}")
    return {"hand": p["hand"], "backhand": p.get("backhand")}  # None = not said: no one-hand checks unless refine.json says so
