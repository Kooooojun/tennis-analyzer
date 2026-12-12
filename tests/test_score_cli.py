"""分數、拍攝建議與覆蓋率應取自同一次讀入的 strokes.json。"""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    scripts = root / "tools"
    scripts.mkdir()
    for name in ("score", "common", "metrics", "kind", "platform_util"):
        shutil.copyfile(ROOT / "tools" / f"{name}.py", scripts / f"{name}.py")
    (root / "videos" / "synthetic").mkdir(parents=True)
    web = root / "web" / "sessions" / "synthetic"
    web.mkdir(parents=True)
    rows = [dict(kind="FH", knee=125, prep=.7, vis=.9)] * 10 + [
        dict(kind="FH", knee_warn=True, knee_warn_why="contact", contact_untrusted=True)
    ]
    (web / "strokes.json").write_text(json.dumps(rows), encoding="utf-8")
    code = """from pathlib import Path
import runpy, sys
sys.path.insert(0, sys.argv[1])
reads = []
def audit(event, args):
    if event == 'open' and isinstance(args[0], str) and Path(args[0]).name == 'strokes.json':
        reads.append(args[0])
sys.addaudithook(audit)
sys.argv = [sys.argv[1] + '/score.py', 'synthetic']
runpy.run_path(sys.argv[0], run_name='__main__')
assert len(reads) == 1, f'strokes.json was opened {len(reads)} times'
"""
    result = subprocess.run([sys.executable, "-c", code, str(scripts)], capture_output=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    (group,) = json.loads((web / "scores.json").read_text(encoding="utf-8"))["groups"]
    assert group["n"] == 11 and group["metrics"]["knee"]["n"] == 10 and group["total"] == 10
    assert group["uncertainty"]["total"]["samples"] == 1000
    assert "拍攝依據" in result.stdout and "來源 fps 未知" in result.stdout
