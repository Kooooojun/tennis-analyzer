"""執行：.venv/bin/python tests/test_prep_ball.py"""
import contextlib, io, json, os, subprocess, sys, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import prep
from pose_full import METHOD


class CacheTests(unittest.TestCase):
    def test_parallel_prep_keeps_order_and_stops_after_failed_batch(self):
        for fails in (False, True):
            with self.subTest(fails=fails), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source = root / "videos" / "sample"
                source.mkdir(parents=True)
                for name in ("d", "B", "c", "A"):
                    (source / f"{name}.mp4").touch()
                manifest = root / "work" / "sample" / "videos.json"
                manifest.parent.mkdir(parents=True)
                manifest.write_text('["before"]\n', encoding="utf-8")
                start = threading.Barrier(2, timeout=3)
                checked, processed = [], set()

                def probe(path):
                    checked.append(path.stem)
                    return 1920, 1080, 60

                def py(script, sounds, *_args, **_kwargs):
                    self.assertEqual(script, "events.py")
                    self.assertEqual(checked, ["A", "B", "c", "d"])
                    name = sounds.parent.name
                    processed.add(name)
                    start.wait()
                    if fails and name == "B":
                        raise SystemExit(17)

                with patch.object(prep, "R", root), patch.object(prep, "need_ffmpeg"), \
                     patch.object(prep, "probe", side_effect=probe), patch.object(prep, "h264_args", return_value=[]), \
                     patch.object(prep, "stale", side_effect=lambda p, *a: p.name == "events.npy"), \
                     patch.object(prep, "py", side_effect=py), contextlib.redirect_stdout(io.StringIO()), \
                     contextlib.redirect_stderr(io.StringIO()):
                    if fails:
                        with self.assertRaises(SystemExit) as error:
                            prep.main(["sample", "2", "--parallel"])
                        self.assertEqual(error.exception.code, 17)
                    else:
                        prep.main(["sample", "2", "near", "--parallel"])
                self.assertEqual(processed, {"A", "B"} if fails else {"A", "B", "c", "d"})
                self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), ["before"] if fails else ["A", "B", "c", "d"])

    def test_duplicate_preflight_scales_with_video_count(self):
        comparisons = 0

        class CountedName(str):
            __hash__ = str.__hash__

            def casefold(self):
                return CountedName(super().casefold())

            def __eq__(self, other):
                nonlocal comparisons
                comparisons += 1
                return super().__eq__(other)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "videos" / "sample"
            source.mkdir(parents=True)
            for i in range(300):
                (source / f"clip{i}.mp4").touch()
            (source / "CLIP12.MOV").touch()
            stem = Path.stem.fget
            with patch.object(prep, "R", root), patch.object(prep, "need_ffmpeg"), \
                 patch.object(prep, "probe") as probe, patch.object(Path, "stem", property(lambda p: CountedName(stem(p)))):
                with self.assertRaisesRegex(SystemExit, "same name, different extension in videos/sample: CLIP12, clip12"):
                    prep.main(["sample"])
            probe.assert_not_called()
            self.assertFalse((root / "work").exists())
            self.assertLess(comparisons, 4 * 301)

    def test_cpu_note_uses_selected_batches(self):
        err = io.StringIO()
        with patch.object(prep, "gpu", return_value=False), contextlib.redirect_stderr(err):
            prep.ball_note(960, 540, 160)
        self.assertIn("160 格預估 3 分鐘", err.getvalue())
        with patch.object(prep, "gpu") as gpu, contextlib.redirect_stderr(io.StringIO()) as err:
            prep.ball_note(960, 540, 0)
        gpu.assert_not_called(); self.assertEqual(err.getvalue(), "")

    def test_dependencies_and_legacy_superset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / "videos" / "sample"; source.mkdir(parents=True)
            (source / "clip.mp4").touch()
            d = root / "work" / "sample" / "clip"; d.mkdir(parents=True)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:r=60:d=1",
                            "-c:v", "libx264", str(d / "proxy.mp4")], check=True)
            np.save(d / "sounds.npy", np.empty((0, 4)))
            np.save(d / "ball.npy", np.zeros((60, 3), np.float32))
            np.save(d / "events.npy", np.empty((0, 3)))
            for p in ("pose.npy", "pose_t1.npy", "pose_world.npy", "pose_world_t1.npy"):
                np.save(d / p, np.full((60, 33, 3), np.nan))
            for p, text in (("people.txt", "2\n"), ("pose_method.txt", METHOD), ("audio.f32", ""), ("audio_hp.f32", "")):
                (d / p).write_text(text, encoding="utf-8")
            old = 1_600_000_000
            os.utime(source / "clip.mp4", (old - 10, old - 10))
            for p in d.iterdir(): os.utime(p, (old, old))

            calls = []; expected_windows = []
            def py(script, *args, **kwargs):
                calls.append(script)
                if script == "ball.py":
                    self.assertIn("--windows", args)
                    windows = np.load(args[args.index("--windows") + 1])
                    self.assertEqual(windows.tolist(), expected_windows)
                    np.save(d / "ball.npy", np.full((60, 3), np.nan, np.float32))
                elif script == "events.py":
                    np.save(d / "events.npy", np.empty((0, 3)))
                    marker = d / "near_only.txt"
                    near = (marker.is_file() and marker.read_text(encoding="utf-8").strip() != "off") or "--near" in args
                    kwargs["out"].write_text("synthetic result" + (" (near-only)" if near else "") + "\n", encoding="utf-8")
                    if not np.load(d / "sounds.npy").size:
                        (d / "lag.txt").write_text("0 pose\n", encoding="utf-8")
                else: self.fail(script)

            with patch.object(prep, "R", root), patch.object(prep, "need_ffmpeg"), \
                 patch.object(prep, "probe", return_value=(1920, 1080, 60)), patch.object(prep, "h264_args", return_value=[]), \
                 patch.object(prep, "gpu", return_value=True), patch.object(prep, "py", side_effect=py), contextlib.redirect_stdout(io.StringIO()):
                # A full legacy track is a safe superset and needs no migration.
                original = (d / "ball.npy").read_bytes()
                prep.main(["sample", "2"])
                self.assertEqual(calls, [])
                self.assertEqual((d / "ball.npy").read_bytes(), original)
                for dependency in ("sounds.npy", "pose.npy", "pose_t1.npy"):
                    calls.clear()
                    os.utime(d / "ball.npy", (old, old)); os.utime(d / "events.npy", (old, old))
                    os.utime(d / dependency, (old + 1, old + 1))
                    prep.main(["sample", "2"])
                    self.assertEqual(calls, ["ball.py", "events.py"], dependency)
                    os.utime(d / dependency, (old, old))
                calls.clear(); prep.main(["sample", "2"])
                self.assertEqual(calls, [])
                self.assertFalse(list(d.glob("*.part")))
                # Only the secondary person swings; the main track is entirely unseen.
                p = np.zeros((60, 33, 3), np.float32); p[..., 2] = 1
                p[:, [11, 12], 1] = .4; p[:, [23, 24], 1] = .6
                p[:, [11, 23], 0] = .45; p[:, [12, 24], 0] = .55
                p[:, 15] = [.4, .6, 1]; p[:, 16] = [.6, .6, 1]
                p[:, 16, 0] += np.interp(np.arange(60), [0, 24, 34, 59], [0, 0, .3, .3])
                np.save(d / "pose_t1.npy", p)
                np.save(d / "sounds.npy", [[.5, -20, 12, 9]])
                expected_windows = [[1, 48]]
                prep.main(["sample", "2"])
                self.assertEqual(calls, ["ball.py", "events.py"])
                os.utime(d / "ball.npy", (old, old))
                with patch("cv2.VideoCapture") as capture:
                    capture.return_value.get.return_value = 0
                    with self.assertRaises(SystemExit) as error: prep.main(["sample", "2"])
                    self.assertIn("cannot read", str(error.exception))
                # An empty cache from the old silent path is rebuilt using pose windows.
                np.save(d / "sounds.npy", np.empty((0, 4)))
                np.save(d / "ball.npy", np.full((60, 3), np.nan))
                np.save(d / "events.npy", np.empty((0, 3)))
                (d / "lag.txt").write_text("0 fallback\n", encoding="utf-8")
                calls.clear()
                expected_windows = [[3, 60]]
                prep.main(["sample", "2"])
                self.assertEqual(calls, ["ball.py", "events.py"])
                calls.clear()
                prep.main(["sample", "2"])
                self.assertEqual(calls, [])
                # Automatic decisions and overrides only invalidate events when the effective mode changes.
                marker = d / "near_only.txt"; self.assertFalse(marker.exists())
                np.save(d / "sounds.npy", [[.5, -20, 12, 9]])
                os.utime(d / "sounds.npy", (old, old))
                with patch.object(prep, "detect_doubles", return_value=True) as detect:
                    prep.main(["sample", "2"])
                    self.assertEqual(calls, ["events.py"]); self.assertFalse(marker.exists())
                    self.assertIn("(near-only)", (d / "events.log").read_text(encoding="utf-8"))
                    calls.clear(); prep.main(["sample", "2"]); self.assertEqual(calls, [])
                    detect.reset_mock()
                    marker.write_text("off\n", encoding="utf-8")
                    prep.main(["sample", "2"])
                    self.assertEqual(calls, ["events.py"]); self.assertNotIn("(near-only)", (d / "events.log").read_text(encoding="utf-8"))
                    detect.assert_not_called()
                    calls.clear(); prep.main(["sample", "2", "near"])
                    self.assertEqual(calls, ["events.py"]); self.assertEqual(marker.read_text(encoding="utf-8"), "near\n")
                    calls.clear(); prep.main(["sample", "2"]); self.assertEqual(calls, [])
                    detect.assert_not_called()
                    with self.assertRaises(SystemExit): prep.main(["sample", "2", "nearby"])
                    self.assertEqual(calls, [])
                    # Direct events.py runs can leave a cached result with no prep log.
                    (d / "events.log").unlink()
                    marker.write_text("off\n", encoding="utf-8")
                    prep.main(["sample", "2"])
                    self.assertEqual(calls, ["events.py"])


if __name__ == "__main__": unittest.main()
