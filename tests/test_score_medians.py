"""Compare session medians from the review page and scorer on the same strokes."""
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from score import score_session

# Mix players and kinds. Include both absent measurements and numbers the visibility gate removes.
strokes = [
    dict(player=player, kind=kind, knee=knee, contact_h=height, vis=vis)
    for player, kind, values in (
        (None, "FH", [(140, .4, 1), (110, .1, 1), (130, .3, 1), (120, .2, 1), (None, None, 1), (None, 1, .2)]),
        ("me", "BH", [(155, None, 1), (115, None, 1), (135, None, 1), (125, None, 1)]),
        ("pal", "FH", [(90, .8, 1), (60, .5, 1), (80, .7, 1), (70, .6, 1)]),
    )
    for knee, height, vis in values
]
groups = {}
for group in score_session(strokes, show_open=False):
    metrics = group["metrics"]
    height = metrics["contact_h"]["median"]
    groups[f'{group["player"]}/{group["kind"]}'] = dict(
        knee=metrics["knee"]["median"], height=None if height is None else height * 100,
    )
assert groups == {
    "me/FH": {"knee": 125, "height": 25},
    "me/BH": {"knee": 130, "height": None},
    "pal/FH": {"knee": 75, "height": 65},
}, groups
subprocess.run(
    ["node", str(Path(__file__).with_name("site_score_medians.mjs")), json.dumps(groups)],
    input=json.dumps(strokes), encoding="utf-8", check=True, timeout=10,
)
print("score medians match")
