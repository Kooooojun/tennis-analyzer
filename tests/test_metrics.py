# Run: .venv/bin/python tests/test_metrics.py   (plain asserts; failure list in testset/results/prep-contact_pred.md)
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from metrics import _rmed, _swing_dir, _swing_vec, _prep, PREP_WIN

np.testing.assert_array_equal(_rmed(np.arange(1., 7.), 2), [2., 2.5, 3., 4., 4.5, 5.])
mixed = np.array([np.nan, np.inf, -np.inf, np.inf, np.nan, 2., -1., np.nan, -0., 0.])
np.testing.assert_array_equal(_rmed(mixed, 1), [np.nan] * 4 + [np.inf, .5, .5, -.5, 0., 0.])
max_float = np.finfo(float).max
np.testing.assert_array_equal(_rmed(np.full(5, max_float), 2), [max_float, np.inf, max_float, np.inf, max_float])
tiny_negative = np.nextafter(0., -1.)
zeros = _rmed(np.array([tiny_negative, -0., -0., -0.]), 1)
np.testing.assert_array_equal(zeros, [0., 0., 0., 0.])
np.testing.assert_array_equal(np.signbit(zeros), [True, False, False, False])
single_precision = _rmed(np.array([np.nan, np.nan, np.nan, 0., 13.], dtype=np.float32), 2)
np.testing.assert_array_equal(single_precision, [np.nan, 0., 6.5, 6.5, 6.5])
assert single_precision.dtype == np.float64

J = dict(rw=0, lh=1, rh=2)


def clip(wx, hip=0.0):
    """Synthetic frames: wrist x track `wx`, both hips at `hip` (scalar or array)."""
    xy = np.zeros((len(wx), 3, 2)); xy[:, 0, 0] = wx; xy[:, 1, 0] = hip; xy[:, 2, 0] = hip; return xy


def P(*a):
    """_prep seconds only (it returns (seconds, truncated) or None)."""
    r = _prep(*a); return None if r is None else r[0]


c = 90; f = np.arange(150)
# wrist goes back to its furthest point 20 frames before contact, then swings forward through contact
wx = np.where(f < c - 20, -(f - (c - 60)) / 40, -1 + (f - (c - 20)) / 10)
wx[f < c - 60] = 0
xy = clip(wx)
near = lambda v: v is not None and abs(v - 20 / 60) <= 2.5 / 60  # the 5-frame median flattens a sharp tip, ties go to the earliest frame (<= 2 frames)
assert _swing_dir(xy, J, c) == 1
assert near(P(xy, J, c, 1))
# 3: mirrored camera (swing toward -x) gives the same answer
m = clip(-wx); assert _swing_dir(m, J, c) == -1 and near(P(m, J, c, -1))
# 16: walking (hips and wrist drift together) does not move the backswing end
drift = 0.01 * f; assert near(P(clip(wx + drift, drift), J, c, 1))
# 4: one-frame pose glitch further back than the real backswing end is ignored by the 5-frame median
g = wx.copy(); g[c - 45] = -5; assert near(P(clip(g), J, c, 1))
# 1: window is PREP_WIN frames; a backswing end before it is not reported as earlier than the window
assert P(xy, J, c, 1) <= PREP_WIN / 60
# no wrist data -> None, not a crash
assert P(clip(np.full(150, np.nan)), J, c, 1) is None and np.isnan(_swing_dir(clip(np.full(150, np.nan)), J, c))

# prep-window-direction: a backswing end on the window's first frame is followed back; the walk stops where the wrist moves forward (previous stroke)
f2 = np.arange(200); c2 = 120
long = np.where(f2 < c2 - 80, -(f2 - (c2 - 100)) / 20, -1 + (f2 - (c2 - 80)) / 80.0); long[f2 < c2 - 100] = 0  # back at c-80, 1.33 s before contact
r = _prep(clip(long), J, c2, 1); assert abs(r[0] - 80 / 60) <= 2.5 / 60 and r[1] is False, r  # c-80: past the 1.0 s window, before PREP_MAX
assert _prep(clip(np.zeros(200)), J, c2, 1) == (1.5, True)  # still back at the walk limit (c-90): lower bound
assert _prep(clip(np.zeros(200)), J, 50, 1)[1] is True  # clip starts inside the window
# 3D axis: swing along depth (z), image x carries nothing
Jw = dict(rw=0, lh=1, rh=2)
W = np.zeros((200, 3, 3)); W[:, 0, 2] = np.where(f2 < c2 - 20, -(f2 - (c2 - 60)) / 40, -1 + (f2 - (c2 - 20)) / 10); W[f2 < c2 - 60, 0, 2] = 0
u = _swing_vec(W, Jw, c2); assert u is not None and abs(u[2] - 1) < 1e-9 and u[1] == 0
r = _prep(W, Jw, c2, u); assert r is not None and abs(r[0] - 20 / 60) <= 2.5 / 60 and r[1] is False
assert _swing_vec(np.full((200, 3, 3), np.nan), Jw, c2) is None and _swing_vec(W, Jw, 10) is None
# 7: camera in front instead of behind: the swing runs along -z; the 3D axis follows the motion, so the answer is the same
Wm = W.copy(); Wm[:, 0, 2] *= -1
u = _swing_vec(Wm, Jw, c2); assert u is not None and abs(u[2] + 1) < 1e-9
r = _prep(Wm, Jw, c2, u); assert r is not None and abs(r[0] - 20 / 60) <= 2.5 / 60 and r[1] is False, r
# 1: two quick strokes 0.7 s apart, the wrist never moves forward past tol in between (e.g. the last stroke was the other side):
#    the walk stops after the previous hit instead of running into it
flat = np.zeros(200); flat[c2 - 25:] = np.arange(200 - (c2 - 25)) / 20.0  # back (0) until c-25, then forward
r = _prep(clip(flat), J, c2, 1, prev=c2 - 42); assert r is not None and r[0] <= (42 - 3) / 60 + 1e-9 and r[1] is False, r
assert _prep(clip(flat), J, c2, 1) == (1.5, True)  # no previous hit known: the clip limit
# 3: noise on a long backswing plateau does not stop the walk on a single spike
rng = np.random.default_rng(0); noisy = np.where(f2 < c2 - 25, -1.0, -1 + (f2 - (c2 - 25)) / 10.0); noisy[: c2 - 85] = 1.0
noisy[c2 - 85:c2 - 25] += rng.normal(0, 0.04, 60)
r = _prep(clip(noisy), J, c2, 1); assert r is not None and r[0] >= 75 / 60, r
# 5: contact in the first frames -> None, not a negative-index window
assert _prep(clip(np.zeros(200)), J, 5, 1) is None
print("prep-window tests ok")

# --- knee view gate (testset/results/knee-view-gate_pred.md) ---
from metrics import cam_az, measure_clip, arm_checks, KNEE_VIEW_MIN
CJ = dict(ls=1, rs=2, lh=7, rh=8)  # CLIP layout


def body(right, n=150):
    """CLIP world frames (metres, camera-aligned: x right, y down, z away from camera); `right` = body right direction (x, z).
    Legs bent 40 deg in the x-y plane, so 2D (orthographic x, y) and 3D knee angles agree."""
    rx, rz = np.array(right, float) / np.linalg.norm(right); W = np.zeros((17, 3))
    for i, (side, y) in {1: (-1, -0.5), 2: (1, -0.5), 7: (-1, 0), 8: (1, 0)}.items(): W[i] = (side * 0.15 * rx, y, side * 0.15 * rz)
    for hip, k, a in ((7, 9, 11), (8, 10, 12)):
        W[k] = W[hip] + (0.15, 0.4, 0); W[a] = W[k] + (-0.15 * 1.2, 0.4, 0)
    W[0] = (0, -0.7, 0); W[3:7] = W[1:3].repeat(2, 0) + (0, 0.2, 0)
    P = np.c_[W[:, :2] + 0.5, np.full(17, 0.9)]
    return [P.tolist()] * n, [W.tolist()] * n


near = lambda a, b, tol=1.0: a is not None and abs(a - b) <= tol
# 0 = camera in front of the chest, 90 = side, 180 = behind (ct_eval.az); facing the camera, the body's right is image left (-x)
for right, want in (((-1, 0), 0), ((1, 0), 180), ((0, -1), 90), ((0, 1), 90), ((-1, -1), 45), ((1, -1), 135)):
    fr, wd = body(right); assert near(cam_az(np.array(wd, float), CJ, range(0, 10)), want), (right, cam_az(np.array(wd, float), CJ, range(0, 10)))
# 2: all-NaN window -> None; 3: no horizontal body line (hips stacked vertically) -> None
assert cam_az(np.full((20, 17, 3), np.nan), CJ, range(0, 10)) is None
Wv = np.zeros((20, 17, 3)); Wv[:, 2, 1] = Wv[:, 8, 1] = 1; assert cam_az(Wv, CJ, range(0, 10)) is None
# Rotate the whole bent pose about the vertical axis, then reproject it for 2D measurement.
_, side = body((0, 1))
for azimuth, reason in ((0, "view"), (25, "view"), (45, None), (90, None), (135, None), (155, "view"), (180, "view")):
    a = np.deg2rad(azimuth - 90)
    yaw = np.array([[np.cos(a), 0, -np.sin(a)], [0, 1, 0], [np.sin(a), 0, np.cos(a)]])
    world = np.asarray(side[0]) @ yaw
    image = np.c_[world[:, :2] + 0.5, np.full(17, 0.9)]
    m = measure_clip([image.tolist()] * 150, 90, (540, 540), [world.tolist()] * 150)
    observed = (azimuth, m["knee_warn"], m.get("knee_warn_why"))
    print(observed, flush=True)
    assert m["knee3d"] is not None and m["knee"] is not None, m
    assert observed == (azimuth, reason is not None, reason), observed
# 5: view wins over gap; 6: no world -> no cam_az, gate falls back to gap only
fr, wd = body((-1, 0)); m = measure_clip(fr, 90, (540, 540), None); assert m["cam_az"] is None and m["knee_warn"] is None and m["knee_warn_why"] is None
# 8: a left-hander's shoulder remap does not flip the view
fr, wd = body((1, 0)); assert near(measure_clip(fr, 90, (540, 540), wd, "L")["cam_az"], 180)
# 4: window before the clip start -> None
fr, wd = body((0, 1)); assert measure_clip(fr, 30, (540, 540), wd)["cam_az"] is None
assert KNEE_VIEW_MIN == 30
# --- arm_checks: cannot measure -> conf 0.0 (counts as "cannot tell"); not applicable -> None ---
fr, wd = body((0, 1))
assert arm_checks(fr, 90, (540, 540), None, "SV")["serve_arm_conf"] == 0.0
assert arm_checks([None] * 150, 90, (540, 540), [None] * 150, "BH", one_hand=True)["bh_elbow_conf"] == 0.0
assert arm_checks(fr, 90, (540, 540), None, "FH")["serve_arm_conf"] is None and arm_checks(fr, 90, (540, 540), None, "BH")["bh_elbow_conf"] is None
# --- annotate: a stroke's tag window does not reach back into the previous stroke ---
from annotate import active, starts
S = starts([dict(c=100), dict(c=120)])
assert active(S, 95) is S[0] and active(S, 103) is S[0] and active(S, 104) is S[1] and active(S, 60) is None and active(S, 70) is S[0]
# two players hitting 2 frames apart: each track only looks at its own previous stroke, and a tag never starts after its contact
S = starts([dict(c=100, track=0), dict(c=102, track=1), dict(c=103, track=0)])
assert S[1]["a"] == 72 and S[2]["a"] == 103 and all(x["a"] <= x["c"] for x in S), S
print("metrics tests ok")
