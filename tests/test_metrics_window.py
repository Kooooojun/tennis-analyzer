"""量測長片的單拍時，不應因影片長度分配額外記憶體。"""
from pathlib import Path
import sys
import tracemalloc

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from metrics import measure_full


def test_measure_full_bounded():
    rng = np.random.default_rng(77)
    short = rng.uniform(.2, .8, (230, 33, 3)).astype(np.float32)
    short[:, :, 2] = 1
    short[99, 12, :2] = np.nan
    world = rng.uniform(-.5, .5, short.shape).astype(np.float32)
    world[:, (11, 23)] = (.1, .2, 0)
    world[:, (12, 24)] = (.4, .2, 0)  # 怕把 f 當成絕對格時，也會失去正／背面的 3D 引拍。
    pose_long = np.zeros((100_000, 33, 3), np.float32)
    world_long = np.zeros_like(pose_long)
    start = 50_000
    pose_long[start:start + len(short)] = short
    world_long[start:start + len(world)] = world
    size = (960, 540)
    f, prev = 125, 101
    expected = measure_full(short, f / 60, size, world, "L", prev / 60)
    expected["f"] += start
    tracemalloc.start()
    try:
        got = measure_full(pose_long, (start + f) / 60, size, world_long, "L", (start + prev) / 60)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert got == expected
    assert got["knee_warn_why"] == "view" and got["prep"] is not None
    assert peak < 1_000_000, f"單拍量測配置了 {peak:,} bytes"


if __name__ == "__main__":
    test_measure_full_bounded()
