"""Sparse depth evidence for near-only mode. See docs/research/auto-doubles.md."""
from contextlib import ExitStack


def detect_doubles(proxy, poses, model):
    """Look for a much smaller, higher-standing player alongside the nearest tracked player."""
    import numpy as np
    from common import FPS
    from pose_full import crop_to_full, hip_torso, real

    tracks = [np.load(p, mmap_mode="r") for p in poses]
    frames = len(tracks[0])
    if frames < 10 * FPS:
        return False

    import cv2

    with ExitStack() as stack:
        cap = cv2.VideoCapture(str(proxy))
        stack.callback(cap.release)
        w, h = (int(cap.get(k)) for k in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT))
        side = int(0.30 * min(w, h))
        if side < 2:
            return False
        aspect = w / h
        samples = []
        for frame in np.linspace(0, frames - 1, 26, dtype=int)[1:-1]:
            nearest = None
            for track in tracks:
                if frame >= len(track) or not real(track[frame]):
                    continue
                hip, torso = hip_torso(track[frame], aspect)
                foot = track[frame, [27, 28], 1].mean()
                if np.isfinite([hip[1], torso, foot]).all() and torso >= 0.05 and (nearest is None or torso > nearest[1]):
                    nearest = hip[1], torso, foot
            if nearest is not None:
                samples.append((int(frame), *nearest))
        if len(samples) < 5:
            return False

        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        detector = stack.enter_context(vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model)), min_pose_detection_confidence=0.3,
        )))
        starts = sorted({*range(0, w - side, side // 2), w - side})
        votes = []
        for frame, hip_y, torso, foot in samples:
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
            ok, img = cap.read()
            if not ok:
                continue
            y = int(np.clip(round(hip_y * h - 0.42 * side), 0, h - side))
            for x in starts:
                tile = cv2.resize(img[y:y + side, x:x + side], (384, 384))
                rgb = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(tile, cv2.COLOR_BGR2RGB))
                result = detector.detect(rgb)
                if not result.pose_landmarks:
                    continue
                far = np.array([[p.x, p.y, p.visibility] for p in result.pose_landmarks[0]])
                if not real(far, 0.5):
                    continue
                far[:, :2] = crop_to_full(far[:, :2], (x, y, side), w, h)
                _, far_torso = hip_torso(far, aspect)
                far_x, far_foot = far[[27, 28], :2].mean(0)
                if (0.012 <= far_torso <= 0.42 * torso and 0.10 < far_x < 0.90 and 0.08 < far_foot < 0.95
                        and foot - far_foot >= 0.65 * torso and abs(far_foot - hip_y) <= 0.80 * torso):
                    votes.append(frame)
                    break
        # shortcut: projected depth is a proxy for a partner behind the net. Validate more camera angles before widening the gate.
        return len(votes) >= 5 and len(votes) * 4 >= len(samples) and len({frame * 3 // frames for frame in votes}) >= 2
