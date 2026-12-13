"""Test the sampled classifier with deterministic model detections."""
import io, json, os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
from mediapipe.tasks.python import vision

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from doubles import detect_doubles


class DoublesTests(unittest.TestCase):
    def test_reuses_completed_result_only_for_identical_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            proxy, pose, extra, model = (d / name for name in ("proxy.mp4", "pose.npy", "pose_t1.npy", "pose.task"))
            proxy.write_bytes(b"proxy")
            model.write_bytes(b"model")
            near = np.full((600, 33, 3), (0.5, 0.6, 1.0), dtype=np.float32)
            near[:, [11, 12], 1] = 0.45
            near[:, [27, 28], 1] = 0.90
            distant = np.full_like(near, np.nan)
            np.save(pose, near)
            np.save(extra, distant)
            with patch("cv2.VideoCapture") as capture, patch.object(vision.PoseLandmarker, "create_from_options") as create:
                cap = capture.return_value
                cap.get.side_effect = lambda key: 180 if key == cv2.CAP_PROP_FRAME_WIDTH else 100
                cap.read.return_value = True, np.zeros((100, 180, 3), dtype=np.uint8)
                detector = create.return_value.__enter__.return_value
                detector.detect.return_value = SimpleNamespace(pose_landmarks=[])
                self.assertFalse(detect_doubles(proxy, [pose, extra], model))
                create.assert_called_once()
                create.reset_mock()
                self.assertFalse(detect_doubles(proxy, [pose, extra], model))
                self.assertFalse(create.called)

                updated = io.BytesIO()
                distant[0, 0, 0] = 0.25
                np.save(updated, distant)
                replacements = [
                    (proxy, b"other"),
                    (extra, updated.getvalue()),
                    (model, b"other"),
                ]
                for path, data in replacements:
                    with self.subTest(changed=path.name):
                        before = path.stat()
                        path.write_bytes(data)
                        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                        self.assertFalse(detect_doubles(proxy, [pose, extra], model))
                        create.assert_called_once()
                        create.reset_mock()
                        self.assertFalse(detect_doubles(proxy, [pose, extra], model))
                        self.assertFalse(create.called)

                cache = d / "doubles_cache.json"
                record = json.loads(cache.read_text(encoding="utf-8"))
                record["near"] = True
                cache.write_text(json.dumps(record), encoding="utf-8")
                self.assertFalse(detect_doubles(proxy, [pose, extra], model))
                create.assert_called_once()
                create.reset_mock()

                _, image = cap.read.return_value
                for stage, side_effect in ((cap.set, [False] + [True] * 23),
                                           (cap.read, [(False, None)] + [(True, image)] * 23)):
                    with self.subTest(failed_stage=stage):
                        proxy.write_bytes(proxy.read_bytes() + b"new")
                        stage.side_effect = side_effect
                        self.assertFalse(detect_doubles(proxy, [pose, extra], model))
                        create.assert_called_once()
                        create.reset_mock()
                        stage.side_effect = None
                        self.assertFalse(detect_doubles(proxy, [pose, extra], model))
                        create.assert_called_once()
                        create.reset_mock()
                        self.assertFalse(detect_doubles(proxy, [pose, extra], model))
                        self.assertFalse(create.called)

    def test_far_player_must_reappear_across_the_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            pose = Path(tmp) / "pose.npy"
            near = np.full((600, 33, 3), (0.5, 0.6, 1.0))
            near[:, [11, 12], 1] = 0.45
            near[:, [25, 26], 1] = 0.75
            near[:, [27, 28], 1] = 0.90
            np.save(pose, near)
            # The near hips are at y=60px. The 30px crop starts at y=47px, so this
            # detection has ankles at y=61px and a 4.5px torso in the full frame.
            far = [SimpleNamespace(x=0.7, y=0.3, visibility=1.0) for _ in range(33)]
            for i in (11, 12): far[i].y = 0.15
            for i in (27, 28): far[i].y = 0.45
            # Same-size bodies standing nearer cannot supply depth evidence.
            close = [SimpleNamespace(x=p.x, y=p.y, visibility=p.visibility) for p in far]
            for i in (11, 12): close[i].y = 0.05
            for i in (23, 24): close[i].y = 0.35
            with patch("cv2.VideoCapture") as capture, patch.object(vision.PoseLandmarker, "create_from_options") as create:
                cap = capture.return_value
                cap.get.side_effect = lambda key: 180 if key == cv2.CAP_PROP_FRAME_WIDTH else 100
                cap.read.return_value = True, np.zeros((100, 180, 3), dtype=np.uint8)
                detector = create.return_value.__enter__.return_value
                for detection, until, expected in ((far, 600, True), (far, 200, False), (close, 600, False)):
                    with self.subTest(until=until, expected=expected):
                        detector.detect.side_effect = lambda _: SimpleNamespace(
                            pose_landmarks=[detection] if cap.set.call_args.args[1] < until else [],
                        )
                        self.assertEqual(detect_doubles("proxy.mp4", [pose], "pose.task"), expected)


if __name__ == "__main__":
    unittest.main()
