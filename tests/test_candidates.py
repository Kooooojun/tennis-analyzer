"""候選 CLI 用真影片與合成姿態，不碰私人場次或模型。"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OLD_NS = 1_600_000_000_000_000_000


class CandidateSheets(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp)
        shutil.copytree(ROOT / "tools", self.root / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        self.work = self.root / "work" / "session"
        self.clip = self.work / "clip"
        self.clip.mkdir(parents=True)
        self.source = self.root / "videos" / "session" / "clip.mp4"
        self.source.parent.mkdir(parents=True)
        self.make_source(4)
        shutil.copy(self.source, self.clip / "proxy.mp4")
        (self.work / "videos.json").write_text('["clip"]', encoding="utf-8")
        self.pose = np.full((240, 33, 3), np.nan, dtype=np.float32)
        self.pose[:, 0] = [0.50, 0.20, 1.0]
        self.pose[:, [11, 12]] = [[0.45, 0.35, 1.0], [0.55, 0.35, 1.0]]
        self.pose[:, [23, 24]] = [[0.45, 0.55, 1.0], [0.55, 0.55, 1.0]]
        self.pose[:, [27, 28]] = [[0.45, 0.85, 1.0], [0.55, 0.85, 1.0]]
        self.pose[:, 15] = [0.40, 0.45, 1.0]
        self.pose[:, 16] = [0.60, 0.45, 1.0]
        for f in (75, 165):
            self.pose[f - 15:f + 16, 16, 0] = np.linspace(0.35, 0.95, 31)
        np.save(self.clip / "pose.npy", self.pose)
        self.events = np.array([[1.25, -20, 12], [2.75, -20, 12]])
        np.save(self.clip / "events.npy", self.events)
        self.sheets = [self.work / f"sheet{i}.jpg" for i in range(2)]

    def make_source(self, duration):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=320x240:r=60:d={duration}",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(self.source)], check=True, timeout=20)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(self.root / "tools" / "candidates.py"), "session", *args],
                              cwd=self.root, capture_output=True, encoding="utf-8", timeout=30)

    def render(self, *args):
        result = self.run_cli(*args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def add_clip(self, name, *, original=True):
        clip = self.work / name
        shutil.copytree(self.clip, clip)
        if original:
            shutil.copy(self.source, self.source.with_stem(name))
        return clip

    def launch_probe(self, code, *args):
        probe = self.root / "probe.py"
        probe.write_text("""
import cv2, json, numpy as np, runpy, sys
from pathlib import Path

root = Path(__file__).resolve().parent
script = root / 'tools' / 'candidates.py'
sys.path.insert(0, str(script.parent))
""" + code + """
runpy.run_path(str(script), run_name='__main__')
print(json.dumps(result))
""", encoding="utf-8")
        return subprocess.run([sys.executable, str(probe), "session", *args], cwd=self.root,
                              capture_output=True, encoding="utf-8", timeout=30)

    def run_probe(self, code, *args):
        process = self.launch_probe(code, *args)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        return json.loads(process.stdout.splitlines()[-1]), process.stdout

    def test_sources_are_listed_once_with_exact_stem_and_sorted_fallback(self):
        self.add_clip("other", original=False)
        self.add_clip("fallback", original=False)
        (self.work / "videos.json").write_text('["other", "clip", "fallback"]', encoding="utf-8")
        (self.source.parent / "clip.MOV").write_bytes(b"unreadable")
        for name in ("clip.0.mov", "other.avi", "other.MOV", "other.mp4", "fallback.0.mov"):
            shutil.copy(self.source, self.source.parent / name)
        counts, output = self.run_probe("""
source_dir = root / 'videos' / 'session'
result = {'listings': 0, 'sources': []}
list_dir = Path.iterdir
open_video = cv2.VideoCapture

def iterdir(path):
    if path == source_dir:
        result['listings'] += 1
    return list_dir(path)

def capture(path):
    path = Path(path)
    if path.parent == source_dir and path.name not in result['sources']:
        result['sources'].append(path.name)
    return open_video(str(path))

Path.iterdir = iterdir
cv2.VideoCapture = capture
""")
        self.assertEqual(counts["sources"], ["other.MOV", "clip.MOV", "clip.mp4"])
        self.assertIn("no original video for ['fallback']", output)
        self.assertEqual(counts["listings"], 1)

    def test_working_set_is_one_video_and_legacy_pages_cross_videos(self):
        tail = self.add_clip("tail")
        middle = self.add_clip("middle")
        np.save(self.clip / "events.npy", self.events[:1])
        np.save(tail / "events.npy", self.events[::-1])
        for clip in (self.clip, middle, tail):
            np.save(clip / "pose_world.npy", self.pose)
        (self.work / "profiles.json").write_text('{"me":{"hand":"R"}}', encoding="utf-8")
        (self.work / "videos.json").write_text('["clip", "tail", "middle"]', encoding="utf-8")

        probe = """
import weakref

result = {'array_dirs': 0, 'captures': 0, 'worlds_loaded': 0}
arrays, captures = [], []
load_array = np.load
open_video = cv2.VideoCapture

def load(path, *args, **kwargs):
    array = load_array(path, *args, **kwargs)
    path = Path(path)
    if path.name.startswith('pose'):
        arrays.append((path.parent, weakref.ref(array)))
        active = {directory for directory, ref in arrays if ref() is not None}
        result['array_dirs'] = max(result['array_dirs'], len(active))
        result['worlds_loaded'] += path.name == 'pose_world.npy'
    return array

class Capture:
    def __init__(self, *args):
        self.cap = open_video(*args)
        captures.append(weakref.ref(self))
        active = sum(cap is not None and cap.isOpened() for cap in (ref() for ref in captures))
        result['captures'] = max(result['captures'], active)

    def __getattr__(self, name):
        return getattr(self.cap, name)

np.load = load
cv2.VideoCapture = Capture
"""
        default, _ = self.run_probe(probe)
        cands = (self.work / "cands.json").read_bytes()
        self.assertEqual([(c["vn"], c["v"], c["t"], c["hand"]) for c in json.loads(cands)],
                         [(1, "clip", 1.25, "R"), (2, "tail", 1.25, "R"), (2, "tail", 2.75, "R"),
                          (3, "middle", 1.25, "R"), (3, "middle", 2.75, "R")])
        review = (self.work / "labels.txt").read_bytes()
        legacy, _ = self.run_probe(probe, "--legacy")
        page = cv2.imread(str(self.sheets[0]))
        self.assertEqual(page.shape, (600, 2000, 3))
        self.assertGreater(page[400:, :950].max(), 100)
        self.assertFalse(page[416:, 1050:].any())
        self.assertEqual((self.work / "cands.json").read_bytes(), cands)
        self.assertEqual((self.work / "labels.txt").read_bytes(), review)
        expected = {"array_dirs": 1, "captures": 1, "worlds_loaded": 3}
        self.assertEqual((default, legacy), (expected, expected))

    def test_reuse_review_sheets_and_keep_labels(self):
        self.render()
        candidates = self.work / "cands.json"
        cands = candidates.read_bytes()
        self.assertEqual([c["t"] for c in json.loads(cands)], [1.25, 2.75])
        labels = self.work / "labels.txt"
        review = labels.read_bytes().replace(b"0 ? ?", b"0 FH rally reviewed")
        labels.write_bytes(review)
        for path in [candidates, *self.sheets]:
            os.utime(path, ns=(OLD_NS,) * 2)
        mtimes = [sheet.stat().st_mtime_ns for sheet in self.sheets]
        images = [sheet.read_bytes() for sheet in self.sheets]

        self.assertIn("labels.txt exists, left untouched", self.render())
        self.assertEqual([sheet.read_bytes() for sheet in self.sheets], images)
        self.assertEqual([sheet.stat().st_mtime_ns for sheet in self.sheets], mtimes)
        self.assertEqual(candidates.read_bytes(), cands)
        self.assertEqual(candidates.stat().st_mtime_ns, OLD_NS)
        self.assertEqual(labels.read_bytes(), review)

    def test_repair_only_the_missing_or_damaged_jpeg(self):
        self.render()
        for i, sheet in enumerate(self.sheets):
            healthy = self.sheets[1 - i]
            os.utime(healthy, ns=(OLD_NS,) * 2)
            image = sheet.read_bytes()
            if i:
                sheet.write_bytes(b"x" * len(image))
            else:
                sheet.unlink()
            self.render()
            self.assertEqual(sheet.read_bytes(), image)
            self.assertEqual(healthy.stat().st_mtime_ns, OLD_NS)

    def test_source_content_invalidates_at_same_mtime_and_size(self):
        self.render()
        image = self.sheets[0].read_bytes()
        other = self.root / "rotated.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "180", "-i", str(self.source),
                        "-c", "copy", str(other)], check=True, timeout=20)
        original, rotated = self.source.read_bytes(), other.read_bytes()
        common_size = max(len(original), len(rotated)) + 8
        self.source.write_bytes(original.ljust(common_size, b"\0"))
        self.render()
        self.assertEqual(self.sheets[0].read_bytes(), image)
        t = self.source.stat().st_mtime_ns
        self.source.write_bytes(rotated.ljust(common_size, b"\0"))
        os.utime(self.source, ns=(t, t))
        self.render()
        self.assertNotEqual(self.sheets[0].read_bytes(), image)
        self.source.write_bytes(b"not a video")
        self.assertIn("sheets from proxy.mp4 only", self.render())
        self.assertNotEqual(self.sheets[0].read_bytes(), image)

    def test_pose_padding_player_and_drawing_changes_update_sheet(self):
        self.render()
        base = self.sheets[0].read_bytes()
        self.pose[:, [11, 12, 23, 24], 0] -= 0.14
        np.save(self.clip / "pose.npy", self.pose)
        self.render()
        shifted = self.sheets[0].read_bytes()
        self.assertNotEqual(shifted, base)
        (self.clip / "proxy_filter.txt").write_text("scale=720:540,setsar=1,pad=960:540:120:0:black", encoding="utf-8")
        self.render()
        padded = self.sheets[0].read_bytes()
        self.assertNotEqual(padded, shifted)
        other = self.pose.copy()
        other[:, 16, 0] = 0.60
        np.save(self.clip / "pose_t1.npy", other)
        names = self.work / "players.txt"
        names.write_text("1 0 alpha\n1 1 beta\n", encoding="utf-8")
        self.assertIn("WARNING: it was written for other candidates", self.render())
        first_name = self.sheets[0].read_bytes()
        self.assertNotEqual(first_name, padded)
        names.write_text("1 0 gamma\n1 1 beta\n", encoding="utf-8")
        self.render()
        renamed = self.sheets[0].read_bytes()
        self.assertNotEqual(renamed, first_name)
        crop = self.root / "tools" / "crop.py"
        crop.write_text(crop.read_text(encoding="utf-8").replace("** 0.6", "** 1.0"), encoding="utf-8")
        self.render()
        self.assertNotEqual(self.sheets[0].read_bytes(), renamed)

    def test_corrupt_record_and_legacy_round_trip(self):
        self.render()
        default = [sheet.read_bytes() for sheet in self.sheets]
        cache = self.work / "candidate_sheets.json"
        cache.write_bytes(b"\xff{")
        for sheet in self.sheets:
            os.utime(sheet, ns=(OLD_NS,) * 2)
        self.render()
        self.assertNotEqual(self.sheets[0].stat().st_mtime_ns, OLD_NS)
        labels = self.work / "labels.txt"
        review = labels.read_bytes()
        unrelated = self.work / "sheet-draft.jpg"
        unrelated.write_text("draft", encoding="utf-8")
        self.render("--legacy")
        self.assertEqual(cv2.imread(str(self.sheets[0])).shape, (200, 2000, 3))
        self.assertFalse(self.sheets[1].exists())
        self.render()
        self.assertEqual([sheet.read_bytes() for sheet in self.sheets], default)
        self.assertEqual(labels.read_bytes(), review)
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "draft")

    def test_failed_write_keeps_old_sheets_until_success(self):
        self.render()
        labels = self.work / "labels.txt"
        reviewed = labels.read_bytes().replace(b"0 ? ?", b"0 FH rally reviewed")
        labels.write_bytes(reviewed)
        np.save(self.clip / "events.npy", self.events[1:])
        first, stale = self.sheets
        first.unlink()
        first.mkdir()
        failed = self.run_cli()
        self.assertNotEqual(failed.returncode, 0, failed.stdout + failed.stderr)
        self.assertTrue(stale.is_file())
        self.assertEqual(labels.read_bytes(), reviewed)
        first.rmdir()
        old = stale.read_bytes()
        self.assertIn("WARNING: it was written for other candidates", self.render())
        self.assertNotEqual(first.read_bytes(), old)  # 新的 sheet0 必須重畫編號。
        self.assertFalse(stale.exists())

    def test_write_failure_defers_new_labels_until_all_sheets_are_ready(self):
        self.render()
        labels = self.work / "labels.txt"
        review = labels.read_bytes().replace(b"1 ? ?", b"1 FH rally reviewed")
        labels.write_bytes(review)
        backup = labels.rename(self.work / "labels.txt.bak")
        first, second = self.sheets
        old_first = first.read_bytes()
        old_second = second.read_bytes()
        self.pose[189:220, 16, 0] = np.linspace(0.35, 0.95, 31)
        np.save(self.clip / "pose.npy", self.pose)
        np.save(self.clip / "events.npy", np.vstack((self.events[1:], [3.4, -20, 12])))

        failure = self.launch_probe("""
import os
result = None
replace = os.replace

def replace_except_first(src, dst):
    if Path(dst) == root / 'work' / 'session' / 'sheet0.jpg':
        raise OSError('simulated JPEG publication failure')
    return replace(src, dst)

os.replace = replace_except_first
""")
        self.assertNotEqual(failure.returncode, 0, failure.stdout + failure.stderr)
        self.assertEqual(first.read_bytes(), old_first)
        self.assertFalse(labels.exists(), "failed publication must not pair the old JPEG with new labels")
        self.assertEqual(backup.read_bytes(), review)
        self.assertIn("before labelling", failure.stderr)
        self.assertIn("sheet0.jpg", failure.stderr)
        self.assertNotEqual(second.read_bytes(), old_second)
        os.utime(second, ns=(OLD_NS,) * 2)

        self.render()
        self.assertNotEqual(first.read_bytes(), old_first)
        self.assertEqual(second.stat().st_mtime_ns, OLD_NS)
        cands = (self.work / "cands.json").read_bytes()
        self.assertEqual([c["t"] for c in json.loads(cands)], [2.75, 3.4])
        ref = hashlib.sha256(cands).hexdigest()[:16]
        self.assertIn(f"# cands {ref} ", labels.read_text(encoding="utf-8"))
        self.assertEqual(labels.read_text(encoding="utf-8").splitlines()[2:], ["0 ? ?", "1 ? ?"])
        self.assertEqual(backup.read_bytes(), review)

    def test_legacy_replaces_existing_sheet_link(self):
        draft = self.work / "draft.jpg"
        draft.write_bytes(b"draft")
        try:
            self.sheets[0].symlink_to(draft)
        except OSError:
            self.skipTest("platform does not allow creating a symlink")
        self.render("--legacy")
        self.assertFalse(self.sheets[0].is_symlink())
        self.assertEqual(draft.read_bytes(), b"draft")

    def test_partial_or_missing_frames_are_rendered_again(self):
        first, second = self.sheets
        for duration in (2.8, 1.6):
            self.make_source(duration)
            self.assertEqual("no frame decoded" in self.render(), duration == 1.6)
            for sheet in self.sheets:
                os.utime(sheet, ns=(OLD_NS,) * 2)
            self.assertEqual("no frame decoded" in self.render(), duration == 1.6)
            self.assertEqual(first.stat().st_mtime_ns, OLD_NS)
            self.assertNotEqual(second.stat().st_mtime_ns, OLD_NS)

    def test_cold_vfr_rotated_sheets_skip_unused_frame_conversion(self):
        variable = self.root / "vfr.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.source),
                        "-vf", "select='not(eq(mod(n,7),3))'", "-fps_mode", "vfr", "-c:v", "libx264",
                        str(variable)], check=True, timeout=20)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", "90", "-i", str(variable),
                        "-c", "copy", str(self.source)], check=True, timeout=20)
        (self.clip / "proxy_filter.txt").write_text("present", encoding="utf-8")
        probe = self.root / "video_probe.py"
        probe.write_text("""
import cv2, runpy, sys
from pathlib import Path

mode = sys.argv.pop(1)
script = Path(__file__).parent / 'tools' / 'candidates.py'
sys.path.insert(0, str(script.parent))
open_video = cv2.VideoCapture
counts = [0, 0]

class VideoProbe:
    def __init__(self, *args):
        self.cap = open_video(*args)

    def __getattr__(self, name):
        return getattr(self.cap, name)

    def getBackendName(self):
        return 'compatibility' if mode == 'read' else self.cap.getBackendName()

    def read(self):
        counts[0] += 1
        counts[1] += 1
        return self.cap.read()

    def grab(self):
        counts[0] += 1
        return self.cap.grab()

    def retrieve(self):
        counts[1] += 1
        return (False, None) if mode == 'retrieve-failure' else self.cap.retrieve()

cv2.VideoCapture = VideoProbe
runpy.run_path(str(script), run_name='__main__')
print(*counts)
""", encoding="utf-8")

        def run(mode):
            (self.work / "candidate_sheets.json").unlink(missing_ok=True)
            result = subprocess.run([sys.executable, str(probe), mode, "session"], cwd=self.root,
                                    capture_output=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            grabs, conversions = map(int, result.stdout.splitlines()[-1].split())
            return grabs, conversions, [sheet.read_bytes() for sheet in self.sheets]

        grabs, conversions, optimized = run("native")
        self.assertLess(conversions, grabs)
        self.assertEqual(optimized, run("read")[2])
        self.assertEqual(optimized, run("retrieve-failure")[2])


if __name__ == "__main__":
    unittest.main()
