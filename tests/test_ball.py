"""執行：.venv/bin/python tests/test_ball.py"""
import subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock, patch
import numpy as np, torch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import ball
from events import ball_windows


class WindowTests(unittest.TestCase):
    def test_mask(self):
        self.assertTrue(ball.window_mask(None, 60).all())
        self.assertFalse(ball.window_mask([], 60).any())
        mask = ball.window_mask([[0, 1], [15, 18], [16, 20], [59, 60]], 60)
        self.assertEqual(np.flatnonzero(mask).tolist(), [0, 15, 16, 17, 18, 19, 59])
        self.assertFalse(ball.window_mask([[60, 60]], 60).any())

    def test_bad_windows(self):
        for windows in ([1, 2], [[1]], [[1, 2, 3]], [[1., 2.]], [[np.nan, 2]],
                        [[False, True]], [[-1, 2]], [[3, 2]], [[0, 61]], [[61, 61]]):
            with self.subTest(windows=windows), self.assertRaises(ValueError):
                ball.window_mask(windows, 60)

    def test_candidates(self):
        hand = np.full(120, 10.); who = np.zeros(120, int)
        rows = np.array([[0., -20, 12, 9], [1.5, -20, 12, 9], [1.99, -20, 12, 9]])
        with patch("events.pick", return_value=[(0., 0, 0), (.5, 0, 0), (1.99, 0, 0)]) as pick:
            windows = ball_windows(rows, hand, who, 120)
            pick.assert_called_once_with(rows, hand, lag=0, slack=15, who=who, low=False)
        self.assertEqual(windows.tolist(), [[0, 48], [91, 120]])
        self.assertEqual(ball_windows(rows[1:2], hand, who, 120).tolist(), [[61, 108]])
        with patch("events.pick", return_value=[(1.001, 0, 0)]):
            self.assertEqual(ball_windows(rows, hand, who, 120).tolist(), [[32, 78]])
        self.assertEqual(ball_windows(np.empty((0, 4)), hand, who, 120).shape, (0, 2))
        self.assertEqual(ball_windows(rows, np.zeros(120), who, 120).shape, (0, 2))


class Fake(torch.nn.Module):
    batches = []

    def forward(self, x):
        Fake.batches.append(x.clone())
        hm = torch.zeros((len(x), 1, ball.H_IN, ball.W_IN))
        for k in range(len(x)):
            col = int((x[k].mean() * 100).item()) % 100
            hm[k, 0, 20:23, 30 + col:33 + col] = .75
        return hm


class BatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.d = Path(temp.name)
        self.popen = subprocess.Popen
        self.commands = []
        self.stdout_chunks = []

    def clip(self, *, seconds=1, options=()):
        src = self.d / "clip.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=128x72:r=60:d={seconds}",
                        *options, "-c:v", "libx264", str(src)], check=True)
        return src

    def record_decode(self, cmd, **kwargs):
        self.commands.append(cmd)
        proc = self.popen(cmd, **kwargs)
        if cmd[0] == "ffmpeg":
            read = proc.stdout.read
            proc.stdout = Mock(wraps=proc.stdout)

            def measure(size):
                data = read(size)
                self.stdout_chunks.append(len(data))
                return data

            proc.stdout.read.side_effect = measure
        return proc

    def test_selected_inputs_and_history(self):
        d = self.d
        src = self.clip()
        with patch.object(ball, "Net", Fake), patch.object(ball, "load_weights"):
            Fake.batches = []; ball.main(str(src), d / "full.npy", "cpu")
            full_inputs = torch.cat(Fake.batches); full = np.load(d / "full.npy")
            for windows, needed, sent in (([[0, 1], [15, 34], [33, 35], [59, 60]], 28, 28), ([[20, 21]], 4, 5)):
                self.stdout_chunks = []
                Fake.batches = []
                with self.subTest(windows=windows), patch.object(ball.cv2, "resize", wraps=ball.cv2.resize) as resize, \
                        patch.object(ball.subprocess, "Popen", side_effect=self.record_decode):
                    ball.main(str(src), d / "window.npy", "cpu", windows)
                    self.assertNotIn("-fps_mode", self.commands[-1])  # unavailable on FFmpeg 4.4
                    self.assertNotIn("-vsync", self.commands[-1])  # removed in FFmpeg 9
                    self.assertEqual(sum(self.stdout_chunks), sent * 128 * 72 * 3)
                    self.assertEqual(resize.call_count, 25 + needed)
                    self.assertEqual([len(x) for x in Fake.batches], [16, 6] if sent == 28 else [1])
                    mask = ball.window_mask(windows, 60)
                    self.assertTrue(torch.equal(torch.cat(Fake.batches), full_inputs[mask]))
                    masked = np.load(d / "window.npy")
                    self.assertEqual(masked.shape, full.shape)
                    self.assertEqual(masked[mask].tobytes(), full[mask].tobytes())
                    self.assertTrue(np.isnan(masked[~mask]).all())

    def test_empty_windows(self):
        d = self.d
        src = self.clip()
        with patch.object(ball, "Net") as net, patch.object(ball, "load_weights") as load, \
                patch.object(ball.subprocess, "Popen", side_effect=self.record_decode):
            ball.main(str(src), d / "empty.npy", "cpu", [])
            self.assertEqual(sum(self.stdout_chunks), 128 * 72 * 3)
            net.assert_not_called(); load.assert_not_called()
            self.assertEqual(np.load(d / "empty.npy").shape, (60, 3))
            self.assertTrue(np.isnan(np.load(d / "empty.npy")).all())
        np.save(d / "windows.npy", np.empty((0, 2), dtype=np.int64))
        result = subprocess.run([sys.executable, str(Path(ball.__file__)), str(src), str(d / "cli.npy"), "cpu:0",
                                 "--windows", str(d / "windows.npy")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(np.isnan(np.load(d / "cli.npy")).all())

    def test_decoder_count_errors_do_not_save(self):
        src = self.clip()
        for case in ("short", "extra", "partial"):
            out = self.d / f"invalid-{case}.npy"

            def limited(cmd, **kwargs):
                if cmd[0] != "ffmpeg": return self.popen(cmd, **kwargs)
                cmd = cmd.copy()
                if case == "extra" and "-vf" in cmd:
                    cmd[cmd.index("-vf") + 1] = "select=1"
                cmd[-1:-1] = ["-frames:v", {"short": "4", "extra": "6", "partial": "5"}[case]]
                proc = self.popen(cmd, **kwargs)
                if case == "partial":
                    read = proc.stdout.read
                    proc.stdout = Mock(wraps=proc.stdout)
                    proc.stdout.read.side_effect = lambda size: read(size) or b"x"
                return proc

            with self.subTest(case=case), patch.object(ball, "Net", Fake), patch.object(ball, "load_weights"), \
                    patch.object(ball.subprocess, "Popen", side_effect=limited), self.assertRaisesRegex(SystemExit, "ffmpeg"):
                ball.main(str(src), out, "cpu", [[20, 21]])
            self.assertFalse(out.exists())

    def test_truncated_file_is_not_cached(self):
        src = self.clip(options=["-movflags", "faststart", "-bf", "0"])
        data = src.read_bytes()
        broken = self.d / "truncated.mp4"
        broken.write_bytes(data[:-16])
        out = self.d / "invalid.npy"
        with patch.object(ball, "Net", Fake), patch.object(ball, "load_weights"), self.assertRaisesRegex(SystemExit, "ffmpeg"):
            ball.main(str(broken), out, "cpu", [[20, 21]])
        self.assertFalse(out.exists())

    def test_dense_and_range_limit(self):
        fragmented = [[i * 10 + 3, i * 10 + 4] for i in range(ball.MAX_SELECT_RANGES + 1)]
        seconds = fragmented[-1][1] // 60 + 1
        src = self.clip(seconds=seconds)
        n = 60 * seconds
        at_limit = fragmented[:ball.MAX_SELECT_RANGES - 1]  # The tail adds one more range.
        with patch.object(ball, "Net", Fake), patch.object(ball, "load_weights"), \
                patch.object(ball, "W_IN", 32), patch.object(ball, "H_IN", 24), \
                patch.object(ball.subprocess, "Popen", side_effect=self.record_decode):
            for label, windows, sent in (("dense", [[0, n // 2 + 1]], n), ("above limit", fragmented, n),
                                         ("at limit", at_limit, len(at_limit) * ball.SEQ + 1)):
                Fake.batches = []
                self.commands.clear(); self.stdout_chunks.clear()
                with self.subTest(label=label):
                    ball.main(str(src), self.d / "range.npy", "cpu", windows)
                    self.assertEqual([cmd[0] for cmd in self.commands], ["ffmpeg"] if sent == n else ["ffprobe", "ffmpeg"])
                    self.assertEqual(sum(self.stdout_chunks), sent * 128 * 72 * 3)
                    self.assertEqual(np.load(self.d / "range.npy").shape, (n, 3))

    def test_vfr_with_sixty_fps_metadata_uses_full_pipe(self):
        # Keep duration and both advertised rates at 60 fps while moving one timestamp off the grid.
        cfr = self.clip(options=["-bf", "0", "-video_track_timescale", "60000"])
        src = self.d / "vfr.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(cfr), "-c", "copy",
                        "-bsf:v", r"setts=ts=TS+20*eq(N\,20)", str(src)], check=True)
        with patch.object(ball, "Net", Fake), patch.object(ball, "load_weights"), \
                patch.object(ball.subprocess, "Popen", side_effect=self.record_decode):
            Fake.batches = []
            ball.main(str(src), self.d / "vfr.npy", "cpu", [[20, 21]])
        self.assertEqual([cmd[0] for cmd in self.commands], ["ffprobe", "ffmpeg"])
        self.assertEqual(sum(self.stdout_chunks), 60 * 128 * 72 * 3)
        self.assertEqual(np.load(self.d / "vfr.npy").shape, (60, 3))


if __name__ == "__main__": unittest.main()
