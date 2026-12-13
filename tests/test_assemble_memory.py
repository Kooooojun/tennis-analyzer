"""多影片估算未填的持拍手，再逐拍量測，檢查程序的配置峰值。"""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    scripts = root / "tools"
    scripts.mkdir()
    for name in ("assemble", "common", "metrics", "profiles", "kind", "platform_util"):
        shutil.copyfile(ROOT / "tools" / f"{name}.py", scripts / f"{name}.py")
    (root / "videos" / "synthetic").mkdir(parents=True)
    work = root / "work" / "synthetic"
    work.mkdir(parents=True)
    proxy = root / "proxy.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=32x32",
                    "-frames:v", "1", str(proxy)], check=True)

    n = 12_000
    wave = np.sin(2 * np.pi * 1.5 * np.arange(n) / 60)
    pose = np.zeros((n, 33, 3), dtype=np.float32)
    pose[:, :, 2] = 1
    pose[:, 11, :2] = (.45, .4)
    pose[:, 12, :2] = (.55, .4)
    pose[:, 23, :2] = (.46, .6)
    pose[:, 24, :2] = (.54, .6)
    pose[:, 15, :2] = (.5, .5)
    pose[:, 15, 0] += .02 * wave
    pose[:, 16, 0] = .5 + .15 * wave
    pose[:, 16, 1] = .5 - .2 * np.maximum(0, wave)
    world = pose.copy()
    world[:, :, 2] = 0
    cands = []
    for vn in range(8, 0, -1):
        v = f"v{vn}"
        d = work / v
        d.mkdir()
        shutil.copyfile(proxy, d / "proxy.mp4")
        np.save(d / "pose.npy", pose)
        if vn != 2:
            np.save(d / "pose_world.npy", world[:-1] if vn == 3 else world)
        cands.extend(dict(v=v, vn=vn, t=t, arc=1) for t in (1.0, 2.0, 3.0))
    (work / "cands.json").write_text(json.dumps(cands), encoding="utf-8")
    (work / "labels.txt").write_text("\n".join(f"{i} FH feed" for i in range(len(cands))), encoding="utf-8")
    code = """import cv2, numpy, runpy, sys, tracemalloc
sys.path.insert(0, sys.argv[1])
sys.argv = [sys.argv[1] + '/assemble.py', 'synthetic']
tracemalloc.start()
runpy.run_path(sys.argv[0], run_name='__main__')
_, peak = tracemalloc.get_traced_memory()
print(f'peak {peak:,} bytes')
assert peak < 48_000_000
"""
    result = subprocess.run([sys.executable, "-c", code, str(scripts)], capture_output=True, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr
    output = work / "strokes_all.json"
    golden = output.read_bytes()
    rows = json.loads(golden)
    assert len(rows) == len(cands) and all(r["hand"] == "R" and r["hand_guess"] is True for r in rows)
    assert {r["vn"] for r in rows if r["cam_az"] is None} == {2, 3}
    print(result.stdout.splitlines()[-1])

    # 手腕速度有差、最高處卻不支持同一隻手時，保留前次成功輸出。
    for v in (f"v{vn}" for vn in range(1, 9)):
        pose[:, 16, 1] = .5
        np.save(work / v / "pose.npy", pose)
    result = subprocess.run([sys.executable, str(scripts / "assemble.py"), "synthetic"],
                            capture_output=True, encoding="utf-8")
    assert result.returncode != 0 and "wrist height says" in result.stderr, result.stderr
    assert output.read_bytes() == golden
