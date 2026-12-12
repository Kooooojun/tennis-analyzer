# strip.py --stages: one row per stroke, four tiles (準備 / 引拍 / 擊球 / 收拍), the whole skeleton drawn on the clip frame,
# right side orange and left side blue (the same as the web page and the highlight reel), to check by eye that the body is not mirrored and the tracker did not follow someone else.
# Synthetic only (cv2 writes the clips; no user footage). Cases follow testset/results/method-notes/pred.md, failure modes 6 and 7.
import json, shutil, subprocess, sys, tempfile
from pathlib import Path
import cv2, numpy as np

R = Path(__file__).resolve().parent.parent
T = Path(tempfile.mkdtemp()) / "root"; shutil.copytree(R / "tools", T / "tools", ignore=shutil.ignore_patterns("__pycache__"))
s = "stages-1"; D = T / "web" / "sessions" / s; (D / "clips").mkdir(parents=True); (T / "videos" / s).mkdir(parents=True); (T / "work" / s).mkdir(parents=True)
W, H, N, C = 240, 320, 120, 60  # clip size, frames, contact frame; prep 0.5 s -> the stages are frames 12, 30, 60, 90


def clip(name, gray, length=N):
    w = cv2.VideoWriter(str(D / "clips" / name), cv2.VideoWriter_fourcc(*"mp4v"), 60, (W, H))
    assert w.isOpened(), name
    for i in range(length):
        im = np.full((H, W, 3), i * 2 if gray is None else gray, np.uint8)
        if gray is None:
            cv2.rectangle(im, (30 + i, 120), (80 + i, 220), (200, 170, 155), -1)
        w.write(im)
    w.release()


# 17 points (common.KEEP order); odd index = left side (landmark 11, 13, 15, 23, ...), even = right
P = {0: (.5, .2), 1: (.62, .35), 2: (.38, .35), 3: (.70, .50), 4: (.30, .50), 5: (.75, .65), 6: (.25, .65), 7: (.57, .60), 8: (.43, .60),
     9: (.58, .78), 10: (.42, .78), 11: (.58, .95), 12: (.42, .95), 13: (.56, .97), 14: (.44, .97), 15: (.62, .97), 16: (.38, .97)}
body = [[*P[i], 1.0] for i in range(17)]
frames = lambda hole=(): [None if f in hole else body for f in range(N)]
common = dict(kind="FH", contact=C, prep=0.5, size=[W, H])
clip("black.mp4", 0); clip("white.mp4", 255)
clip("short.mp4", None, 80)  # frame 79 is the last picture, and finish wants frame 90
clip("moving.mp4", None)
strokes = [dict(id=0, src="clips/black.mp4", frames=frames(), **common),
           dict(id=1, src="clips/white.mp4", frames=frames(hole=range(80, N)), **common),  # tracker lost the person after contact
           dict(id=2, src="clips/gone.mp4", frames=frames(), **common),  # the clip file is missing
           dict(id=3, src="clips/short.mp4", frames=frames(), **common)]
(D / "strokes.json").write_text(json.dumps(strokes), encoding="utf-8")
moving_stroke = dict(strokes[3], src="clips/moving.mp4")
(D / "strokes_raw.json").write_text(json.dumps([moving_stroke, strokes[3], dict(moving_stroke, contact=2, prep=None, frames=frames()[:10])]), encoding="utf-8")

for args in (("0",), ("1,5", "--stages")):
    result = subprocess.run([sys.executable, str(T / "tools" / "strip.py"), s, "final", *args], capture_output=True, text=True, encoding="utf-8")
    assert result.returncode != 0 and "拍號" in result.stderr and "1–4" in result.stderr and "Traceback" not in result.stderr, result


def run(*args, which="final", script="strip.py"):
    r = subprocess.run([sys.executable, str(T / "tools" / script), s, which, *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return r


def tiles(img, rows):
    th, tw = img.shape[0] // rows, img.shape[1] // 4
    assert img.shape[0] == th * rows and img.shape[1] == tw * 4, img.shape
    return th, tw


def colour_near(tile, x, y, want):
    """True when a pixel within 2 px of (x, y) in tile (BGR) is blue ('L', the left side) or orange ('R', the right side)."""
    th, tw = tile.shape[:2]; px, py = int(x * tw), int(y * th)
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            b, g, r = (int(v) for v in tile[py + dy, px + dx])
            if want == "R" and r > 200 and r > b + 120: return True
            if want == "L" and b > 200 and b > r + 120: return True
    return False


def read_clip(name):
    cap = cv2.VideoCapture(str(D / "clips" / name))
    frames = []
    try:
        while True:
            ok, im = cap.read()
            if not ok:
                return frames
            frames.append(im)
    finally:
        cap.release()


def check_strip(no, clip_frames, offsets, indices, *args):
    run(str(no), *args, which="raw")
    radius = int(H * 0.17)
    x, y = (int(p * size) for p, size in zip(np.mean(np.array(body[:9])[:, :2], axis=0), (W, H)))
    expected = []
    for offset, index in zip(offsets, indices, strict=True):
        im = cv2.copyMakeBorder(clip_frames[index], radius, radius, radius, radius, cv2.BORDER_CONSTANT)
        tile = cv2.resize(im[y:y + 2 * radius, x:x + 2 * radius], (200, 200))
        cv2.putText(tile, f"#{no} {offset:+d}", (4, 18), 0, 0.55, (0, 255, 255), 2)
        expected.append(tile)
    ok, jpeg = cv2.imencode(".jpg", np.hstack(expected))
    assert ok and jpeg.tobytes() == (T / "work" / s / "strip.jpg").read_bytes(), (no, args)


moving, short = read_clip("moving.mp4"), read_clip("short.mp4")
assert (len(moving), len(short)) == (N, 80)
check_strip(1, moving, range(-8, 5), range(52, 65))
check_strip(1, moving, (-67, -64, -61, -58), (0, 0, 0, 2), "-67", "-58", "3")
check_strip(2, short, (35, 28, 21, 14), (79, 79, 79, 74), "35", "10", "-7")
broken = subprocess.run([sys.executable, str(T / "tools" / "strip.py"), s, "final", "3"], capture_output=True)
assert broken.returncode != 0, broken


# the old call keeps working (positional frame range, strip.jpg), with or without the new flag next to it
run("1,2", "-8", "4", "2"); assert cv2.imread(str(T / "work" / s / "strip.jpg")).shape[0] == 2 * 200
for f in ("strip.jpg", "stages.jpg"): (T / "work" / s / f).unlink(missing_ok=True)  # the check must see this call's file, not the one left by the call above
run("1", "--stages", "-8", "4", "2")
assert cv2.imread(str(T / "work" / s / "stages.jpg")) is not None and not (T / "work" / s / "strip.jpg").exists(), "the flag makes stages.jpg, not a strip, and the frame numbers next to it are ignored"

r = run("1,2,3,4", "--stages")
out = T / "work" / s / "stages.jpg"; assert str(out.name) in r.stdout, r.stdout
img = cv2.imread(str(out)); th, tw = tiles(img, 4)
assert "沒有原片" in r.stderr or "沒有原片" in r.stdout, "a missing clip is reported, not silent"
mid = lambda a, b: ((P[a][0] + P[b][0]) / 2, (P[a][1] + P[b][1]) / 2)
for row in range(4):
    for col in range(4):
        tile = img[row * th:(row + 1) * th, col * tw:(col + 1) * tw]
        lost = (row == 1 and col == 3) or (row == 3 and col == 3)  # stroke 2 finish: tracker lost; stroke 4 finish: the clip ended, the last picture must not carry frame 90's skeleton
        for side, a, b in (("L", 1, 3), ("L", 3, 5), ("L", 7, 9), ("L", 9, 11), ("R", 2, 4), ("R", 4, 6), ("R", 8, 10), ("R", 10, 12)):
            x, y = mid(a, b)
            assert colour_near(tile, x, y, side) == (not lost), (row, col, side, a, b)  # left blue / right orange (as on the page); none where there is no skeleton
        if lost:  # nothing orange or blue anywhere: the gap is visible as a gap, not as a skeleton drawn at the corner
            hsv = cv2.cvtColor(tile, cv2.COLOR_BGR2HSV); assert not ((hsv[..., 1] > 150) & (hsv[..., 2] > 150))[30:].any()
# a dark and a bright picture both carry the colours (checked above); the missing clip falls back to a plain mid-grey picture
means = [img[row * th:(row + 1) * th, :tw].mean() for row in range(4)]
assert means[0] < 70 and means[1] > 180 and 40 < means[2] < 140, means
for col, index in enumerate((12, 30, 60, 60)):
    assert np.max(np.abs(img[3 * th + 230, col * tw + 10].astype(int) - short[index][230, 10])) <= 3, (col, index)
run("3", "--stages", which="raw")
img = cv2.imread(str(out)); th, tw = tiles(img, 1)
for col, index in enumerate((0, 0, 2, 9)):
    assert np.max(np.abs(img[230, col * tw + 10].astype(int) - moving[index][230, 10])) <= 3, (col, index)

# Probe the real decoder so the speedup cannot pass by returning fewer tiles or reading the whole clip.
probe = T / "tools" / "strip_probe.py"
probe.write_text("""
import atexit, cv2, runpy
from pathlib import Path

open_video = cv2.VideoCapture
counts = [0, 0, 0]

class Capture:
    def __init__(self, *args):
        self.cap = open_video(*args)

    def __getattr__(self, name):
        return getattr(self.cap, name)

    def read(self):
        counts[0] += 1
        counts[1] += 1
        return self.cap.read()

    def grab(self):
        counts[0] += 1
        return self.cap.grab()

    def retrieve(self):
        counts[1] += 1
        return self.cap.retrieve()

    def release(self):
        counts[2] += 1
        self.cap.release()

cv2.VideoCapture = Capture
atexit.register(lambda: print(*counts))
runpy.run_path(str(Path(__file__).with_name('strip.py')), run_name='__main__')
""", encoding="utf-8")
counts = [tuple(map(int, run("1", *args, which="raw", script=probe.name).stdout.splitlines()[-1].split()))
          for args in ((), ("--stages",))]
assert counts == [(65, 14, 1), (91, 4, 1)], counts
print("ok")
shutil.rmtree(T.parent)
