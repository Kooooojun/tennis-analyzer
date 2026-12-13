"""CLI contract: unchanged bundles retain bytes and mtimes; scratch fixtures only."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def build(root, ok=True):
    result = subprocess.run([sys.executable, str(root / "tools/build_site.py")], capture_output=True, encoding="utf-8")
    assert (result.returncode == 0) == ok, result.stderr
    return result


def snapshot(root):
    return {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.glob("web/sessions/**/*.js")}


def peak_build(root):
    code = "import runpy,sys,tracemalloc; tracemalloc.start(); runpy.run_path(sys.argv[1]); print(tracemalloc.get_traced_memory()[1],file=sys.stderr)"
    result = subprocess.run([sys.executable, "-c", code, str(root / "tools/build_site.py")],
                            cwd=root / "tools", capture_output=True, encoding="utf-8", check=True)
    return int(result.stderr.strip())


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    shutil.copytree(ROOT / "tools", root / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    day = root / "web/sessions/2020-01-01"
    day.mkdir(parents=True)
    strokes = [dict(id=i, video="v1", src=f"clips/{i}.mp4", kind="FH", knee=125,
                    frames=[[[.5, .5, .9]]], world=None) for i in (1, 2)]
    save(day / "strokes.json", strokes)
    save(day / "notes.json", {"date": "2020-02-03"})
    build(root)
    before = snapshot(root)
    build(root)
    assert snapshot(root) == before, "unchanged build must not rewrite any bundle"
    # Real CLI allocations: a warm build must not deserialize the large skeleton arrays again.
    strokes[0]["frames"] = [[[.5, .5, .9]] * 17] * 12000
    save(day / "strokes.json", strokes)
    cold = peak_build(root)
    warm = peak_build(root)
    assert warm < cold / 2, ("warm build retains skeleton-sized allocations", cold, warm)
    for i in range(30):
        extra = day.parent / f"extra-{i:02d}"
        extra.mkdir()
        save(extra / "strokes.json", strokes[1:])
        save(extra / "notes.json", {"label": "ready"})
    assert len(build(root).stdout.splitlines()) <= 12, "successful builds must bound log volume"
    assert len(build(root).stdout.splitlines()) <= 4, "unchanged sessions need one aggregate result"
    manifest = (day.parent / "manifest.js").read_text(encoding="utf-8")
    assert "window.SESSION_INDEX=" in manifest, "manifest needs a compact date/count index"
    index = json.loads(manifest.split("window.SESSION_INDEX=", 1)[1].split(";", 1)[0])
    assert index[0] == {"id": "2020-01-01", "date": "2020-02-03", "n": 2}
    assert [x["id"] for x in index] == ["2020-01-01"] + [f"extra-{i:02d}" for i in range(30)]
    assert all(x["n"] == 1 for x in index[1:])
    catalog = json.loads((day.parent / "catalog.js").read_text(encoding="utf-8").split("=", 1)[1][:-1])
    assert catalog["version"] == json.loads(manifest.split("window.SESSION_CATALOG_VER=", 1)[1][:-1])
    assert hashlib.sha256(catalog["json"].encode()).hexdigest() == catalog["version"]
    catalog["sessions"] = json.loads(catalog["json"])
    versions = json.loads(manifest.split("window.SESSION_VER=", 1)[1].split(";", 1)[0])
    assert [d["id"] for d in catalog["sessions"]] == [d["id"] for d in index]
    assert all(d["ver"] == versions[d["id"]] for d in catalog["sessions"])
    assert catalog["sessions"][0]["counts"] == {"me": 2}
    assert catalog["sessions"][0]["label"] == "01/01"
    before = snapshot(root)
    invalid = [dict(strokes[1], id="../escape")]
    save(day / "strokes.json", invalid)
    build(root, ok=False)
    assert snapshot(root) == before, "invalid pose ids must fail before any output changes"
    save(day / "strokes.json", strokes)
    save(day / "notes.json", {"label": "changed"})
    (day.parent / "trend.json").write_text("{broken", encoding="utf-8")
    result = build(root, ok=False)
    assert snapshot(root) == before, "malformed trend must fail before changing session output"
    assert "Traceback" not in result.stderr and "trend.json" in result.stderr
    save(day.parent / "trend.json", [])
    save(day / "notes.json", {"date": "2020-02-03"})
    build(root)
    assert snapshot(root) == before
    cache = root / "work" / day.name / "build_site.json"
    original_cache = cache.read_bytes()
    for broken in (b"{broken", b"[]", b'{"version":0}', b'\xff'):
        cache.write_bytes(broken)
        build(root)
        assert snapshot(root) == before, "corrupt/old cache must rebuild identical bytes without rewriting"
    cache.unlink()
    build(root)
    assert snapshot(root) == before
    payload = json.loads(original_cache)
    payload["payload"]["strokes"][0]["knee"] = 999
    save(cache, payload)
    build(root)
    assert snapshot(root) == before, "compact data corruption must not change the published source values"
    pose = day / "pose/1.js"
    cached_before = (cache.read_bytes(), cache.stat().st_mtime_ns)
    pose_stamp = pose.stat()
    pose.write_bytes(b"!" + pose.read_bytes()[1:])
    os.utime(pose, ns=(pose_stamp.st_atime_ns, pose_stamp.st_mtime_ns))
    build(root)
    assert pose.read_bytes() == before[str(pose.relative_to(root))][0], "corrupt pose must be repaired"
    assert (cache.read_bytes(), cache.stat().st_mtime_ns) == cached_before, "repairing a pose must not rewrite identical validated cache"
    pose.unlink()
    build(root)
    assert pose.read_bytes() == before[str(pose.relative_to(root))][0], "missing pose must be restored"
    assert (cache.read_bytes(), cache.stat().st_mtime_ns) == cached_before, "restoring a pose must preserve identical validated cache"
    stamp = (day / "strokes.json").stat()
    strokes[0]["knee"] = 126
    save(day / "strokes.json", strokes)
    os.utime(day / "strokes.json", ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    build(root)
    assert '"knee":126' in (day / "data.js").read_text(encoding="utf-8"), "same-mtime source changes must invalidate cache"
    save(day / "scores.json", {"groups": []})
    before = snapshot(root)
    for field, value in (("n", 12000), ("knee", 999)):
        save(day / "notes.json", {"findings": [{"info": True, "title": "observation", "text": "", "cite": [{"stroke": 1, "field": field, "value": value}]}]})
        result = build(root, ok=False)
        assert field in result.stderr
        assert snapshot(root) == before, "invalid citations must leave every published file unchanged"
    save(day / "notes.json", {"date": "2020-02-03"})
    save(day / "strokes.json", strokes[1:])
    build(root)
    assert not (day / "pose/1.js").exists() and (day / "pose/2.js").exists(), "removed strokes must remove only obsolete poses"
    before = snapshot(root)
    (day / "strokes.json").write_text("{broken", encoding="utf-8")
    build(root, ok=False)
    assert snapshot(root) == before, "malformed source must fail without publishing"
    save(day / "strokes.json", strokes[1:])
    build(root)
    assert snapshot(root) == before, "repairing a source must resume safely"
    for extra in day.parent.glob("extra-*/notes.json"):
        extra.unlink()
    result = build(root)
    assert len(result.stdout.splitlines()) <= 12 and "30 without notes.json" in result.stdout, "missing notes must be counted with bounded details"
    foreign = day / "pose/helper.js"
    foreign.write_text("unrelated", encoding="utf-8")
    build(root)
    assert foreign.read_text(encoding="utf-8") == "unrelated", "pose cleanup owns numeric ids only"
    previous = day.parent / "extra-00"
    group = dict(player="me", kind="FH", n=10, total=4, consistency=None, metrics={},
                 score_version=1, form_n=1, form_metrics=["knee"], uncertainty={"total": {"sem": .1, "ci": [3.5, 4.5]}})
    old_scores = dict(session=previous.name, date="2019-01-01", camera="same", groups=[group])
    save(previous / "scores.json", old_scores)
    save(day / "scores.json", dict(session=day.name, date="2020-01-01", camera="same", groups=[dict(group, total=8)]))
    save(day / "notes.json", {"findings": [{"info": True, "title": "observation", "text": "", "cite": [{"kind": "FH", "metric": "total", "value": 8, "change": "up"}]}]})
    build(root)
    before = snapshot(root)
    directory = json.loads((day.parent / "catalog.js").read_text(encoding="utf-8").split("=", 1)[1][:-1])
    row = next(d for d in json.loads(directory["json"]) if d["id"] == previous.name)
    assert row["scores"]["groups"] == [dict(player="me", kind="FH", n=10, total=4, form_n=1, form_metrics=["knee"], uncertainty={"total": {"ci": [3.5, 4.5]}})]
    assert "strokes" not in row and "metrics" not in row["scores"]["groups"][0]
    original_notes = json.loads((day / "notes.json").read_text(encoding="utf-8"))
    save(day / "notes.json", {})
    original_uncertainty = group["uncertainty"]
    for uncertainty in (None, {"total": None}, {}):
        group["uncertainty"] = uncertainty
        save(previous / "scores.json", old_scores)
        build(root)
        directory = json.loads((day.parent / "catalog.js").read_text(encoding="utf-8").split("=", 1)[1][:-1])
        row = next(d for d in json.loads(directory["json"]) if d["id"] == previous.name)
        assert "uncertainty" not in row["scores"]["groups"][0]
    group["uncertainty"] = original_uncertainty
    save(day / "notes.json", original_notes)
    save(previous / "scores.json", old_scores)
    build(root)
    before = snapshot(root)
    group["total"] = 9
    save(previous / "scores.json", old_scores)
    build(root, ok=False)
    assert snapshot(root) == before, "a different session's scores must revalidate cached cross-session claims"
    group["total"] = 4
    save(previous / "scores.json", old_scores)
    vid = root / "work" / day.name / "v1"
    vid.mkdir()
    (vid / "src_fps.txt").write_text("30", encoding="utf-8")
    build(root)
    assert '"srcFps":30' in (day / "data.js").read_text(encoding="utf-8"), "metadata changes must bypass no stale summary"
    save(day / "notes.json", {})
    save(day / "strokes.json", [dict(strokes[1], knee_warn=True)])
    build(root)
    before = snapshot(root)
    forged = json.loads(cache.read_bytes())
    forged["payload"]["strokes"][0].update(knee_warn=False, knee=140)
    forged["sha256"] = hashlib.sha256(json.dumps(forged["payload"], ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    save(cache, forged)
    save(day / "notes.json", {"findings": [{"info": True, "title": "observation", "text": "", "cite": [{"stroke": 1, "field": "knee", "value": 140}]}]})
    result = build(root, ok=False)
    assert "品質閘門" in result.stderr
    assert snapshot(root) == before, "recomputed cache checksums must not bypass source quality gates or change any output"
    with patch("locale.getencoding", return_value="cp1252"):
        result = build(root, ok=False)
    assert "品質閘門" in result.stderr, "UTF-8 CLI errors must decode correctly with a non-UTF-8 host locale"
    save(day / "notes.json", {})
    save(day / "strokes.json", strokes[1:])
    build(root)
    save(day / "notes.json", {"findings": [{"info": True, "title": "observation", "text": "", "cite": [{"stroke": 1, "field": "knee", "value": 125}]}]})
    build(root)
    before = snapshot(root)
    forged = json.loads(cache.read_bytes())
    forged["payload"]["strokes"][0].update(knee_warn=True, knee=140)
    forged["sha256"] = hashlib.sha256(json.dumps(forged["payload"], ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    save(cache, forged)
    build(root)
    assert snapshot(root) == before, "valid source citations and data must survive a self-consistent forged cache"
    save(day / "notes.json", {})
    build(root)
    renamed = day.with_name("renamed")
    day.rename(renamed)
    (root / "work" / day.name).rename(root / "work" / renamed.name)
    build(root)
    assert (renamed / "pose/2.js").read_text(encoding="utf-8").startswith('POSE("renamed",2,'), "moving a session with its cache must rebuild pose ownership"

print(f"incremental build CLI: ok; cold peak {cold:,}, warm peak {warm:,} bytes")
