"""執行：.venv/bin/python tests/test_export_refine.py
export_session.py → refine.py 的端到端測試：合成骨架、ffmpeg testsrc 當 proxy，在暫存根目錄真的跑兩支腳本。
pose_world 長度和 pose 不同（另一輪的 3D）時，export 要當沒有 3D，跟 measure_full 同一條規則：較長不可靜默錯位，較短不可 IndexError。"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from metrics import measure_full
from platform_util import utf8_stdout

utf8_stdout()

S = "syn"; N = 480; FPS = 60; CONTACTS = [3.0, 6.0]; SIZE = [540, 960]


def nearest(f):
    return min((f - c * FPS for c in CONTACTS), key=abs)


def pose2d():
    """側身站姿，持拍腕在擊球前 40 格由後往前。"""
    P = np.full((N, 33, 3), np.nan); P[:, :, 2] = 1.0
    base = {0: (.50, .30), 11: (.48, .40), 12: (.52, .40), 13: (.50, .48), 14: (.50, .48), 15: (.48, .55), 16: (.52, .55),
            23: (.49, .60), 24: (.51, .60), 25: (.47, .74), 26: (.53, .74), 27: (.50, .88), 28: (.50, .88),
            29: (.49, .89), 30: (.51, .89), 31: (.47, .90), 32: (.53, .90)}
    for j, (x, y) in base.items(): P[:, j, 0] = x; P[:, j, 1] = y
    for f in range(N):
        d = nearest(f)
        x = .35 + (d + 40) / 40 * .30 if -40 <= d <= 0 else .65 - d / 20 * .1 if 0 < d <= 20 else .40
        P[f, 16, 0] = x; P[f, 16, 1] = .55 - (.05 if -5 <= d <= 5 else 0); P[f, 14, 0] = (x + .52) / 2
    return P


def world(facing):
    """facing 'side'（cam_az 90）或 'front'（cam_az 0）。公尺，x 右、y 下、z 遠離鏡頭。"""
    W = np.zeros((N, 33, 3))
    r = np.array([0, 0, .2]) if facing == "side" else np.array([-.2, 0, 0])  # 身體右半寬
    for j, p in {0: (0, -.6, 0), 13: (0, -.3, 0), 14: (0, -.3, 0), 15: (0, -.1, 0), 16: (0, -.1, 0),
                 29: (0, .9, 0), 30: (0, .9, 0), 31: (0, .9, 0), 32: (0, .9, 0)}.items(): W[:, j] = p
    W[:, 11] = np.array([0, -.5, 0]) - r; W[:, 12] = np.array([0, -.5, 0]) + r
    W[:, 23] = -r * .7; W[:, 24] = r * .7
    W[:, 25] = W[:, 23] + (.1, .4, 0); W[:, 26] = W[:, 24] + (.1, .4, 0)
    W[:, 27] = W[:, 23] + (0, .85, 0); W[:, 28] = W[:, 24] + (0, .85, 0)
    for f in range(N):
        d = nearest(f)
        if -40 <= d <= 0: W[f, 16] = (0, -.1, -.4 + (d + 40) / 40 * .8)
    return W


def run_case(pose_world, check_export=None):
    """回傳 (strokes_all 列, strokes_raw.json, refine 結果, strokes.json 或 None, export 的 stderr 行)。"""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        shutil.copytree(ROOT / "tools", root / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        (root / "videos" / S).mkdir(parents=True)
        v = root / "work" / S / "v1"; v.mkdir(parents=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=136x240:rate={FPS}", "-frames:v", str(N),
                        "-pix_fmt", "yuv420p", "-metadata", "comment=cache-source-A", str(v / "proxy.mp4")], check=True)
        P = pose2d(); np.save(v / "pose.npy", P)
        np.save(v / "pose_world.npy", pose_world)
        rows = [dict(t=t, video="v1", vn=1, track=0, player="me", size=SIZE, hand="R", hand_guess=False, kind="FH", drill="feed",
                     **measure_full(P, t, SIZE, pose_world, "R", CONTACTS[i - 1] if i else None))  # 同 assemble.py 的呼叫
                for i, t in enumerate(CONTACTS)]
        (root / "work" / S / "strokes_all.json").write_text(json.dumps(rows), encoding="utf-8")
        d = root / "web" / "sessions" / S
        run = lambda name, *args: subprocess.run([sys.executable, str(root / "tools" / name), S, *args], capture_output=True, text=True,
                                          encoding="utf-8", errors="replace", cwd=root)
        e = run("export_session.py"); assert e.returncode == 0, e.stderr
        raw = json.loads((d / "strokes_raw.json").read_text(encoding="utf-8"))
        r = run("refine.py")
        fin = json.loads((d / "strokes.json").read_text(encoding="utf-8")) if r.returncode == 0 else None
        if check_export:
            check_export(v, d, rows, run)
        return rows, raw, r, fin, e.stderr.splitlines()


side, front = world("side"), world("front")
fails = []


def check(name, cond, msg):
    print(("PASS" if cond else "FAIL"), name, "" if cond else msg)
    if not cond: fails.append(name)


def check_incremental(v, d, rows, run):
    raw = d / "strokes_raw.json"
    inputs = v.parent / "strokes_all.json"
    cache = v.parent / "export_cache.json"
    before = raw.read_bytes()
    clips = sorted((d / "clips").glob("*.mp4"))
    for p in [*clips, raw, cache]:
        os.utime(p, (1_700_000_000, 1_700_000_000))
    unchanged = [(p.stat().st_mtime_ns, p.read_bytes()) for p in clips]
    raw_stamp, cache_stamp = raw.stat().st_mtime_ns, cache.stat().st_mtime_ns

    e = run("export_session.py", "--summary")
    assert e.returncode == 0, e.stderr
    assert e.stdout.splitlines() == [f"2 clips -> {d.resolve()} (0 encoded, 2 reused)"], e.stdout
    assert raw.read_bytes() == before
    assert [(p.stat().st_mtime_ns, p.read_bytes()) for p in clips] == unchanged, "unchanged clips were rewritten"
    assert raw.stat().st_mtime_ns == raw_stamp, "unchanged JSON was rewritten"
    assert cache.stat().st_mtime_ns == cache_stamp, "unchanged cache was rewritten"

    changed_raw = before.replace(b'"drill":"feed"', b'"drill":"reed"', 1)
    assert changed_raw != before and len(changed_raw) == len(before)
    raw.write_bytes(changed_raw)
    os.utime(raw, ns=(raw_stamp, raw_stamp))
    e = run("export_session.py", "--summary")
    assert e.returncode == 0, e.stderr
    assert raw.read_bytes() == before, "same-size, same-mtime raw JSON corruption was not restored"
    assert "0 encoded, 2 reused" in e.stdout

    rows = [dict(rows[0], drill="rally"), rows[1]]
    inputs.write_text(json.dumps(rows), encoding="utf-8")
    e = run("export_session.py")
    assert e.returncode == 0, e.stderr
    assert json.loads(raw.read_bytes())[0]["drill"] == "rally"
    assert [(p.stat().st_mtime_ns, p.read_bytes()) for p in clips] == unchanged, "relabeling rewrote clips"

    before = raw.read_bytes()
    bad = v.with_name("broken")
    bad.mkdir()
    shutil.copyfile(v / "pose.npy", bad / "pose.npy")
    (bad / "proxy.mp4").write_bytes(b"this proxy cannot be decoded")
    changed = [dict(rows[0], f=rows[0]["f"] + 1), dict(rows[1], video=bad.name, vn=2)]
    inputs.write_text(json.dumps(changed), encoding="utf-8")
    e = run("export_session.py")
    assert e.returncode != 0, "export accepted an undecodable proxy"
    assert raw.read_bytes() == before
    assert [(p.stat().st_mtime_ns, p.read_bytes()) for p in clips] == unchanged, "failed export damaged published clips"
    print("PASS 快取重跑、只改標註、第二片編碼失敗保留原輸出")

    inputs.write_text(json.dumps(rows), encoding="utf-8")
    clips[0].write_bytes(b"corrupt clip")
    e = run("export_session.py")
    assert e.returncode == 0, e.stderr
    assert clips[0].read_bytes() == unchanged[0][1], "corrupt clip was not restored"
    assert clips[1].stat().st_mtime_ns == unchanged[1][0]
    clips[0].rename(v / "saved.mp4")
    e = run("export_session.py")
    assert e.returncode == 0, e.stderr
    assert clips[0].read_bytes() == unchanged[0][1], "missing clip was not restored"
    assert clips[1].stat().st_mtime_ns == unchanged[1][0]

    inputs.write_text(json.dumps([dict(rows[0], f=rows[0]["f"] + 3), rows[1]]), encoding="utf-8")
    e = run("export_session.py")
    assert e.returncode == 0, e.stderr
    assert clips[0].read_bytes() != unchanged[0][1], "changed range was not reencoded"
    assert clips[1].stat().st_mtime_ns == unchanged[1][0]
    print("PASS 只重編時間範圍有變、缺失或毀損的片段")

    cache.write_bytes(b"\xff")
    e = run("export_session.py")
    assert e.returncode == 0, e.stderr
    assert clips[1].stat().st_mtime_ns != unchanged[1][0], "invalid cache did not cause a cold run"
    print("PASS 快取 JSON 毀損時冷跑")

    legacy = json.loads(cache.read_bytes())
    for p in clips:
        entry = legacy["clips"][p.name]
        entry.pop("binding")
        entry["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    cache.write_text(json.dumps(legacy), encoding="utf-8")
    e = run("export_session.py", "--summary")
    assert e.returncode == 0, e.stderr
    assert "2 encoded, 0 reused" in e.stdout, e.stdout

    inputs.write_text(json.dumps(rows), encoding="utf-8")
    e = run("export_session.py")
    assert e.returncode == 0, e.stderr
    original_bytes = [p.read_bytes() for p in clips]
    assert original_bytes[0] != original_bytes[1]
    inputs.write_text(json.dumps(rows[::-1]), encoding="utf-8")
    # 第一次對調後錯誤來源會撞上原位，第二次則會指向另一個 clip。
    for _ in range(2):
        tampered = json.loads(cache.read_bytes())
        first, second = (tampered["clips"][p.name] for p in clips)
        first["source"], second["source"] = second["source"], first["source"]
        cache.write_text(json.dumps(tampered), encoding="utf-8")
        e = run("export_session.py", "--summary")
        assert e.returncode == 0, e.stderr
        assert [p.read_bytes() for p in clips] == original_bytes[::-1], "wrong cache sources silently swapped clips"
        assert "2 encoded, 0 reused" in e.stdout
    inputs.write_text(json.dumps(rows), encoding="utf-8")
    e = run("export_session.py")
    assert e.returncode == 0, e.stderr
    print("PASS 對調快取來源欄位時拒絕原位與重編號的錯誤命中")

    for i, p in enumerate(clips):
        os.utime(p, (1_700_000_000 + i, 1_700_000_000 + i))
    original = [(p.stat().st_mtime_ns, p.read_bytes()) for p in clips]
    inputs.write_text(json.dumps(rows[::-1]), encoding="utf-8")
    e = run("export_session.py")
    assert e.returncode == 0, e.stderr
    swapped = json.loads(raw.read_bytes())
    assert [x["t"] for x in swapped] == [x["t"] for x in rows[::-1]]
    assert [x["src"] for x in swapped] == ["clips/s00.mp4", "clips/s01.mp4"]
    assert [(p.stat().st_mtime_ns, p.read_bytes()) for p in clips] == original[::-1], "renumbered clips were reencoded"
    print("PASS 重編號沿用原片段")

    proxy = v / "proxy.mp4"
    src_times = proxy.stat()
    original_proxy = proxy.read_bytes()
    replaced_proxy = original_proxy.replace(b"cache-source-A", b"cache-source-B")
    assert original_proxy != replaced_proxy and len(original_proxy) == len(replaced_proxy)
    proxy.write_bytes(replaced_proxy)
    os.utime(proxy, ns=(src_times.st_atime_ns, src_times.st_mtime_ns))
    e = run("export_session.py")
    assert e.returncode == 0, e.stderr
    assert all(p.stat().st_mtime_ns != stamp for p, (stamp, _) in zip(clips, original[::-1]))
    print("PASS proxy 內容變更會重編，即使大小及 mtime 都相同")

    manual = clips[0].with_name("slow-motion.mp4")
    manual.write_bytes(b"manual clip")
    outside = d / "manual.mp4"
    outside.write_bytes(b"manual clip outside clips")
    tampered = json.loads(cache.read_bytes())
    tampered["clips"]["../manual.mp4"] = tampered["clips"]["s01.mp4"]
    cache.write_text(json.dumps(tampered), encoding="utf-8")
    inputs.write_text(json.dumps(rows[:1]), encoding="utf-8")
    e = run("export_session.py")
    assert e.returncode == 0, e.stderr
    assert json.loads(raw.read_bytes())[0]["src"] == "clips/s00.mp4"
    assert not clips[1].exists(), "obsolete numeric clip was left behind"
    assert manual.read_bytes() == b"manual clip"
    assert outside.read_bytes() == b"manual clip outside clips"
    print("PASS 只清理過期數字片段")

    jobs = [dict(row, f=row["f"] + shift) for shift in (5, 10) for row in rows]
    inputs.write_text(json.dumps(jobs), encoding="utf-8")
    wrapper = v.parents[2] / "tools" / "watch_ffmpeg.py"
    wrapper.write_text('''from pathlib import Path
import runpy, subprocess, threading

launch = subprocess.run
gate = threading.Barrier(2, timeout=5)
guard = threading.Lock()
active = 0

def observe(cmd, *args, **kwargs):
    if cmd[0] != "ffmpeg" or "-frames:v" not in cmd:
        return launch(cmd, *args, **kwargs)
    global active
    with guard:
        active += 1
        assert active <= 2, "more than two encodes started"
    try:
        try:
            gate.wait()
        except threading.BrokenBarrierError:
            raise AssertionError("two encodes did not run together") from None
        return launch(cmd, *args, **kwargs)
    finally:
        with guard:
            active -= 1

subprocess.run = observe
runpy.run_path(str(Path(__file__).with_name("export_session.py")), run_name="__main__")
''', encoding="utf-8")
    e = run(wrapper.name, "--summary")
    assert e.returncode == 0, e.stderr
    assert e.stdout.splitlines() == [f"4 clips -> {d.resolve()} (4 encoded, 0 reused)"], e.stdout
    assert len(json.loads(raw.read_bytes())) == 4
    print("PASS 冷跑兩路編碼，上限兩個 FFmpeg")


def check_many_tracks(v, d, rows, run):
    jobs = []
    warnings = []
    for track in (0, 1):
        suffix = "" if track == 0 else "_t1"
        for vn in range(2, 43):
            video = v.with_name(f"v{vn}")
            if track == 0:
                video.mkdir()
                shutil.copyfile(v / "proxy.mp4", video / "proxy.mp4")
            pose = np.ones((3, 33, 3))
            pose[:, 0, 0] = (vn * 10 + track) / 1000
            size = 2 if (vn, track) in {(3, 0), (2, 1)} else 3
            np.save(video / f"pose{suffix}.npy", pose)
            np.save(video / f"pose_world{suffix}.npy", pose[:size])
            jobs.append(dict(rows[0], vn=vn, video=video.name, track=track, f=0, t=0))
            if size != 3:
                warnings.append(f"warning: video {vn} track {track}: pose_world has 2 frames, pose has 3; using 2D only")
    jobs.append(jobs[0])  # 同一軌不相鄰的兩拍
    (v.parent / "strokes_all.json").write_text(json.dumps(jobs), encoding="utf-8")
    wrapper = v.parents[2] / "tools" / "limit_export_fds.py"
    wrapper.write_text('''from pathlib import Path
import resource, runpy

soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
resource.setrlimit(resource.RLIMIT_NOFILE, (64 if soft == resource.RLIM_INFINITY else min(soft, 64), hard))
runpy.run_path(str(Path(__file__).with_name("export_session.py")), run_name="__main__")
''', encoding="utf-8")
    e = run(wrapper.name, "--summary")
    assert e.returncode == 0, e.stderr
    raw = json.loads((d / "strokes_raw.json").read_bytes())
    assert [(x["id"], x["video"], x["track"]) for x in raw] == [(i, x["vn"], x["track"]) for i, x in enumerate(jobs)]
    assert [x["frames"][0][0][0] for x in raw] == [(x["vn"] * 10 + x["track"]) / 1000 for x in jobs]
    assert [(x["video"], x["track"]) for x in raw if "world" not in x] == [(3, 0), (2, 1)]
    assert e.stderr.splitlines() == warnings, e.stderr
    warm = run(wrapper.name, "--summary")
    assert warm.returncode == 0, warm.stderr
    assert f"0 encoded, {len(jobs)} reused" in warm.stdout
    assert warm.stderr.splitlines() == warnings, warm.stderr
    print("PASS 41 支雙軌影片可在 64 個檔案描述符上限下匯出及續跑")


# 同長：3D 照用，兩條路一致（側面 cam_az 90）
rows, raw, r, fin, warn = run_case(side, check_incremental)
check("同長不警告", warn == [], warn)
check("同長", r.returncode == 0 and all("world" in x for x in raw) and fin and
      all(s["knee3d"] is not None and s["cam_az"] == a["cam_az"] == 90 for s, a in zip(fin, rows)),
      (r.returncode, r.stderr[-300:], fin and [(s["knee3d"], s["cam_az"]) for s in fin]))

# 較長（前段是另一輪、面向鏡頭的 3D）：不可錯位用 3D，要跟 strokes_all（measure_full）一樣是 None
rows, raw, r, fin, warn = run_case(np.concatenate([front, side]))
check("較長警告", warn == [f"warning: video 1 track 0: pose_world has {2 * N} frames, pose has {N}; using 2D only"], warn)
check("較長", r.returncode == 0 and not any("world" in x for x in raw) and fin and
      all(s[k] is None and a[k] is None for s, a in zip(fin, rows) for k in ("knee3d", "cam_az", "knee_warn")) and
      all(s["contact_fwd"] == a["contact_fwd"] is not None for s, a in zip(fin, rows)),
      (r.returncode, fin and [{k: s[k] for k in ("knee3d", "cam_az", "knee_warn", "contact_fwd")} for s in fin]))

# 較短（第 2 拍片段只蓋到 30／150 格）：refine 不可 IndexError，整條 track 走 2D
rows, raw, r, fin, warn = run_case(side[:300])
check("較短警告", warn == [f"warning: video 1 track 0: pose_world has 300 frames, pose has {N}; using 2D only"], warn)
check("較短", r.returncode == 0 and not any("world" in x for x in raw) and fin and
      all(s["knee3d"] is None and s["cam_az"] is None for s in fin),
      (r.returncode, r.stderr.strip().splitlines()[-1:] if r.stderr.strip() else "", [len(x.get("world") or []) for x in raw]))

assert not fails, fails
print("export→refine pose_world length tests ok")
if os.name == "posix":
    run_case(side, check_many_tracks)
