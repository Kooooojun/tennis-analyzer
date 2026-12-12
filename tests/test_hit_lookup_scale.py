"""真跑 assemble／refine CLI，驗證拍數成長時不會逐拍重掃全場。"""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from metrics import index_hit_times, previous_hit

times = index_hit_times([(1, "me", 4.0), (1, "me", 4.0 - 1e-6), (1, "me", 3.8),
                         (1, "other", 3.9), (2, "me", 3.9), (1, "me", 4.0)])
assert previous_hit(times, 1, "me", 4.0) == 3.8
assert previous_hit(times, 1, "me", 3.8) is None
assert previous_hit(times, 1, "other", 4.0) == 3.9
assert previous_hit(times, 2, "me", 4.0) == 3.9

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    scripts = root / "tools"
    scripts.mkdir()
    for name in ("assemble", "refine", "common", "metrics", "profiles", "kind", "platform_util"):
        shutil.copyfile(ROOT / "tools" / f"{name}.py", scripts / f"{name}.py")
    (root / "videos" / "synthetic").mkdir(parents=True)
    work = root / "work" / "synthetic"
    (work / "a").mkdir(parents=True)
    np.save(work / "a" / "pose.npy", np.zeros((400, 33, 3), dtype=np.float32))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=32x32",
                    "-frames:v", "1", str(work / "a" / "proxy.mp4")], check=True)
    (work / "profiles.json").write_text('{"me":{"hand":"R","backhand":"two"}}', encoding="utf-8")
    cands = [
        dict(v="a", vn=1, t=(i % 20) / 60 + 3.0, arc=1) for i in reversed(range(80))
    ]
    (work / "cands.json").write_text(json.dumps(cands), encoding="utf-8")
    (work / "labels.txt").write_text("\n".join(f"{i} FH feed" for i in range(80)), encoding="utf-8")
    web = root / "web" / "sessions" / "synthetic"
    web.mkdir(parents=True)
    raw = [dict(id=i, video=1, kind="FH", t=c["t"], contact=10, contact_h=None,
                frames=[[[0, 0, 0]] * 17] * 25) for i, c in enumerate(cands)]
    (web / "strokes_raw.json").write_text(json.dumps(raw), encoding="utf-8")
    code = """import json, runpy, sys
sys.path.insert(0, sys.argv[1])
class Time(float):
    comparisons = 0
    def __lt__(self, other):
        Time.comparisons += 1
        return super().__lt__(other)
    def __add__(self, other):
        return Time(super().__add__(other))
loads = json.loads
json.loads = lambda text, **kwargs: loads(text, parse_float=Time, **kwargs)
sys.argv = [sys.argv[1] + '/' + sys.argv[2] + '.py', 'synthetic']
runpy.run_path(sys.argv[0], run_name='__main__')
assert Time.comparisons < 2_000, f'80 strokes made {Time.comparisons} time comparisons'
"""
    for script, output in (("assemble", work / "strokes_all.json"), ("refine", web / "strokes.json")):
        result = subprocess.run([sys.executable, "-c", code, str(scripts), script], capture_output=True, encoding="utf-8")
        assert result.returncode == 0, result.stderr
        assert len(json.loads(output.read_text(encoding="utf-8"))) == 80
