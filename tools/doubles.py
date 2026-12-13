"""Sparse depth evidence for near-only mode. See docs/research/auto-doubles.md."""
from contextlib import ExitStack
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import platform
import sys


def _file_states(paths):
    stats = [p.stat() for p in paths]
    return [(s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns) for s in stats]


def _cache_key(fingerprint, near):
    return sha256(fingerprint + bytes([near])).hexdigest()


def detect_doubles(proxy, poses, model):
    """Look for a much smaller, higher-standing player alongside the nearest tracked player."""
    import numpy as np
    from common import FPS, file_sha256, read_cache, write_cache
    from pose_full import METHOD, crop_to_full, hip_torso, real

    proxy = Path(proxy)
    poses = tuple(map(Path, poses))
    tools = Path(__file__).resolve().parent
    paths = [proxy, *poses, Path(model), *(tools / p for p in ("doubles.py", "pose_full.py", "proxy.py", "common.py"))]
    try:
        states = _file_states(paths)
    except OSError:
        states = None
    tracks = [np.load(p, mmap_mode="r") for p in poses]
    frames = len(tracks[0])
    if frames < 10 * FPS:
        return False

    import cv2

    cache = proxy.with_name("doubles_cache.json")
    fingerprint = None
    if states is not None and all(len(track) == frames for track in tracks):
        try:
            environment = [sys.version, platform.system(), platform.machine(), platform.release(), np.__version__,
                           cv2.__version__, cv2.getBuildInformation(), cv2.getCPUFeaturesLine(), version("mediapipe")]
            inputs = [file_sha256(path) for path in paths]
            if _file_states(paths) == states:
                fingerprint = json.dumps([METHOD, FPS, environment, inputs]).encode("utf-8")
                cached = read_cache(cache)
                near = cached.get("near")
                if type(near) is bool and cached.get("key") == _cache_key(fingerprint, near):
                    return near
        except (OSError, PackageNotFoundError):
            pass  # The optional cache must not mask the classifier's original result or error.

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
            if not cap.set(cv2.CAP_PROP_POS_FRAMES, frame):
                fingerprint = None
            ok, img = cap.read()
            if not ok:
                fingerprint = None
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
        near = len(votes) >= 5 and len(votes) * 4 >= len(samples) and len({frame * 3 // frames for frame in votes}) >= 2
    if fingerprint is not None:
        try:
            if _file_states(paths) == states:
                write_cache(cache, {"key": _cache_key(fingerprint, near), "near": near})
        except OSError:
            pass  # A failed cache write is retried on the next run.
    return near
