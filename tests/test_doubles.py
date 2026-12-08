"""Test the sampled classifier with deterministic model detections."""
import sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
from mediapipe.tasks.python import vision

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from doubles import detect_doubles


class DoublesTests(unittest.TestCase):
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
