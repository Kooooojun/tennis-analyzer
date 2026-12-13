# 明列方向嚴格核對，舊文字的否定與練習指令不冒充已觀察的變化。
import copy
import json
import runpy
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
import common
from check_findings import ChangeHistory, check
from trend import _entry, compare


def run(session, day, total, consistency):
    u = {'ci': [1, 10], 'sem': 0.3}
    group = dict(player='me', kind='FH', n=20, total=total, form=total,
                 consistency=consistency, power=None, uncapped=total,
                 score_version=10, knee_src='knee', form_metrics=['knee'], form_n=1,
                 uncertainty={k: copy.deepcopy(u) for k in ('total', 'form', 'consistency', 'uncapped')},
                 metrics={'knee': dict(score=total, cons=consistency, median=130, n=20,
                                       uncertainty={'score': copy.deepcopy(u), 'cons': copy.deepcopy(u)})})
    return dict(session=session, date=day, camera='側面', groups=[group])


noise = [run('a', '2026-01-01', 7, 7), run('b', '2026-01-02', 6.5, 6.5)]
down = [run('a', '2026-01-01', 9, 9), run('b', '2026-01-02', 6, 6)]
up = [run('a', '2026-01-01', 3, 3), run('b', '2026-01-02', 8, 8)]


def errors(text, runs=noise, metric='total', **cite):
    group = runs[-1]['groups'][0]
    value = group.get(metric) if metric in group else group['metrics'][metric][cite.get('stat', 'score')]
    finding = dict(title=text, cite=[dict(kind='FH', metric=metric, value=value, **cite)])
    notes = dict(findings=[finding])
    expected = check(notes, [], runs[-1], runs=runs)
    assert check(notes, [], runs[-1], runs=ChangeHistory(runs)) == expected
    return expected


failures = []
cases = [
    ('一致性比前場不穩', down, 'consistency', False),
    ('一致性比前場不穩', up, 'consistency', True),
    ('一致性變不穩', down, 'consistency', False),
    ('一致性變不穩', up, 'consistency', True),
    ('膝蓋不穩', [down[-1]], 'knee', False),
    ('一致性不穩', [down[-1]], 'consistency', False),
    ('一致性不穩', noise, 'consistency', False),
    *[(t, noise, 'total', False) for t in (
        '總分無法判定是否退步', '不能說膝蓋更穩', '沒有變好', '不算變差', '無法判定膝蓋改善')],
    *[(t, noise, 'total', True) for t in (
        '建議：總分比前場退步', '總分比前場進步請繼續維持')],
    ('下次練習改善膝蓋彎曲', noise, 'total', False),
    ('建議先改善膝蓋彎曲', noise, 'total', False),
    *[(t, noise, 'total', True) for t in ('總分下降', '總分降低', '一致性降低')],
    *[(t, down, 'total', False) for t in ('總分下降', '總分降低', '一致性降低')],
    *[(t, noise, 'total', False) for t in ('總分沒有下降', '無法判定總分降低', '下次練習降低失誤')],
    *[(f'無法確定位置{word}總分進步', noise, 'total', True) for word in ('但', '而', '所以', '因此')],
]
for text, runs, metric, expected in cases:
    actual = errors(text, runs, metric)
    if bool(actual) != expected:
        failures.append((text, expected, actual))

for text, runs, metric, direction, expected in [
    ('觀察結果', noise, 'total', 'up', True),
    ('觀察結果', noise, 'total', 'down', True),
    ('下次練習改善膝蓋彎曲', noise, 'total', 'up', True),
    ('膝蓋不穩', noise, 'knee', 'up', True),
    ('觀察結果', down, 'total', 'down', False),
    ('觀察結果', down, 'total', 'up', True),
    ('觀察結果', up, 'consistency', 'up', False),
    ('觀察結果', up, 'consistency', 'down', True),
    ('觀察結果', up, 'knee', 'up', False),
    ('觀察結果', up, 'total', 'flat', True),
]:
    actual = errors(text, runs, metric, change=direction)
    if bool(actual) != expected:
        failures.append((text, metric, direction, expected, actual))
if not errors('觀察結果', up, 'knee', stat='median', change='up'):
    failures.append('原始統計引用不得宣告分數方向')
if errors('觀察結果', up, 'knee', stat='cons', change='up'):
    failures.append('分項一致性應使用自己的方向與 SEM')
if not errors('觀察結果', [up[-1]], change='up'):
    failures.append('明列方向仍須有可比歷史')
mixed = dict(title='觀察結果', cite=[dict(stroke=1, field='knee', kind='FH', metric='total', value=8, change='up')])
if not check(dict(findings=[mixed]), [dict(kind='FH', knee=8)], up[-1], runs=up):
    failures.append('單拍引用不能混入分數方向')


def expect_claim(label, text, runs, cites, expected, strokes=(), missing=False):
    try:
        actual = check(dict(findings=[dict(title=text, cite=cites)]), strokes, runs[-1], runs=runs)
        if bool(actual) != expected or missing and not any('沒有足夠的誤差估計' in x for x in actual):
            failures.append((label, actual))
    except Exception as exc:
        failures.append((label, type(exc).__name__, str(exc)))


raw = copy.deepcopy(noise)
raw[-1]['groups'][0]['metrics']['knee'].update(median=125, spread=5)
for text, metric, stat, value in (
    ('膝蓋降低重心', 'knee', 'score', 6.5),
    ('引拍時降低重心', 'total', 'score', 6.5),
    ('膝蓋角度下降到 125°', 'knee', 'median', 125),
    ('散佈下降', 'knee', 'spread', 5),
):
    finding = dict(title='觀察結果', text=text,
                   cite=[dict(kind='FH', metric=metric, stat=stat, value=value)])
    actual = check(dict(findings=[finding]), [], raw[-1], runs=raw)
    if actual: failures.append((text, '動作與原始統計不得當成分數退步', actual))


leg = copy.deepcopy(noise)
for r, value in zip(leg, (8, 7.8)):
    r['groups'][0]['metrics']['leg_load'] = dict(score=value, cons=None, uncertainty={'score': {'ci': [7, 9], 'sem': .3}})
    r['groups'][0]['form_metrics'] = ['knee']
leg_cite = dict(kind='FH', metric='leg_load', value=7.8)
expect_claim('指標名稱不是退步宣稱', '重心降低 7.8', leg, [leg_cite], False)
for word in ('下降', '降低'):
    expect_claim('指標名稱後仍可宣稱退步', '重心降低分數' + word, leg, [leg_cite], True)
expect_claim('下降明列方向超門檻放行', '總分下降', down,
             [dict(kind='FH', metric='total', value=6, change='down')], False)


scoped = copy.deepcopy(up)
for r, value in zip(scoped, (7, 7.1)):
    r['groups'][0]['metrics']['knee']['cons'] = value
expect_claim('多筆引用不改查整組一致性', '一致性改善', scoped,
             [dict(kind='FH', metric='knee', stat='cons', value=7.1), dict(kind='FH', metric='total', value=8)], True)
scoped = copy.deepcopy(up)
for r, value in zip(scoped, (7, 7.1)):
    r['groups'][0]['metrics']['contact_fwd'] = copy.deepcopy(r['groups'][0]['metrics']['knee'])
    r['groups'][0]['metrics']['contact_fwd'].update(score=4, cons=value)
expect_claim('更穩只查引用的 cons', '更穩', scoped,
             [dict(kind='FH', metric='knee', stat='cons', value=8), dict(kind='FH', metric='contact_fwd', value=4)], False)
expect_claim('每筆 cons 都須通過', '一致性改善', scoped,
             [dict(kind='FH', metric='knee', stat='cons', value=8), dict(kind='FH', metric='contact_fwd', stat='cons', value=7.1)], True)
expect_claim('未有評分組不能跳過', '總分進步', up,
             [dict(stroke=1, kind='OH', field='knee', value=130)], True, [dict(kind='OH', knee=130)], missing=True)
for where in ('missing', 'group', 'metric', 'history'):
    absent = copy.deepcopy(up)
    cite = dict(kind='FH', metric='total', value=8, change='up')
    if where == 'missing': del absent[-1]['groups'][0]['uncertainty']
    elif where == 'group': absent[-1]['groups'][0]['uncertainty'] = None
    elif where == 'metric':
        absent[-1]['groups'][0]['metrics']['knee']['uncertainty'] = None
        cite.update(metric='knee', stat='cons')
    else: absent[0]['groups'][0]['uncertainty'] = None
    expect_claim(f'缺估計或 null：{where}', '觀察結果', absent, [cite], True, missing=True)
try:
    rows = [_entry(r, r['groups'][0]) for r in up]
    rows[0]['uncertainty'] = None
    if compare(rows): failures.append('null 歷史列仍被比較')
except Exception as exc:
    failures.append(('null 歷史列', type(exc).__name__))
shared = [run('a', '2026-01-01', 9, 3), run('b', '2026-01-02', 6, 8)]
expect_claim('總分與一致性更穩不得漏總分', '總分與一致性更穩', shared,
             [dict(kind='FH', metric='total', value=6), dict(kind='FH', metric='consistency', value=8)], True)
expect_claim('未具名更穩維持原本的一致性判斷', '更穩', shared,
             [dict(kind='FH', metric='total', value=6)], False)
assert not failures, failures
print('方向引用、否定句與練習指令核對通過')


def check_history_equivalence():
    older = [run(name, "2026-01-01", value, value) for name, value in zip("dbac", [4, 4, 10, 4])]
    recent = run("g", "2026-01-03", 10, 10)
    latest = run("h", "2026-01-03", 6, 6)
    future = run("i", "2026-01-03", 10, 10)

    def claims(history, metric="total", stat="score", reason=None):
        candidates = [future, *history, latest]
        cite = dict(kind="FH", metric=metric, value=6, stat=stat, change="up")
        notes = dict(findings=[dict(title="方向檢核", cite=[cite])])
        expected = check(notes, [], latest, runs=candidates)
        assert check(notes, [], latest, runs=ChangeHistory(candidates)) == expected
        if reason is None:
            assert not expected, expected
        else:
            assert len(expected) == 1 and reason in expected[0], expected

    claims(older)
    claims([*older, recent], reason="在誤差內")
    claims([*older, dict(recent, camera="正面")])
    claims([*older, dict(recent, date="未填")])
    claims([*older, dict(recent, session="h", date="2026-01-02")])
    for change in (dict(n=9), dict(knee_src="knee3d"), dict(score_version=9), dict(score_version=None),
                   dict(player="white"), dict(kind="BH")):
        claims([*older, dict(recent, groups=[dict(recent["groups"][0], **change)])])

    group = recent["groups"][0]
    knee = group["metrics"]["knee"]
    for extra in (knee, dict(knee, score=None)):
        incompatible = dict(recent, groups=[dict(group, metrics={"knee": knee, "prep": extra})])
        claims([*older, incompatible])
        claims([*older, incompatible], "consistency")
        claims([*older, incompatible], "knee", "cons", reason="在誤差內")
    incompatible = dict(recent, groups=[dict(group, metrics={"knee": knee, "prep": knee})])
    claims([*older, incompatible], "form")
    claims([*older, incompatible], "uncapped")
    absent = dict(recent, groups=[dict(group, total=None, form=None, metrics={})])
    claims([*older, absent], "knee", "cons")
    missing = dict(recent, groups=[dict(group, uncertainty=None)])
    claims([*older, missing], reason="沒有足夠的誤差估計")
    no_cons_sem = dict(knee, uncertainty={"score": knee["uncertainty"]["score"], "cons": None})
    claims([*older, dict(recent, groups=[dict(group, metrics={"knee": no_cons_sem})])],
           "knee", "cons", reason="沒有足夠的誤差估計")
    duplicate = dict(recent, groups=[dict(group, total=4), group])
    claims([*older, duplicate])
    malformed = dict(recent, session="g", date="2026-02-01", groups=[dict(group, metrics=None)])
    claims([*older, malformed])
    for source in [*older, latest]:
        power_group = source["groups"][0]
        power_group["power"] = power_group["total"]
        power_group["uncertainty"]["power"] = power_group["uncertainty"]["total"]
        power_group["metrics"]["wrist_speed"] = dict(power_group["metrics"]["knee"], cons=None)
    power_group = dict(group, power=10, uncertainty={**group["uncertainty"], "power": group["uncertainty"]["total"]},
                       metrics={"knee": knee, "leg_load": dict(knee, cons=None)})
    claims([*older, dict(recent, groups=[power_group])], "power")


check_history_equivalence()


def check_site_history_reads():
    n = 128
    reads = []
    history_accesses = 0
    load = common.load

    class ScoreSource(dict):
        def get(self, key, default=None):
            nonlocal history_accesses
            history_accesses += key == "session"
            return super().get(key, default)

        def __getitem__(self, key):
            nonlocal history_accesses
            history_accesses += key == "session"
            return super().__getitem__(key)

    def count_reads(path, default=None):
        result = load(path, default)
        if path.name != "scores.json":
            return result
        reads.append(path)
        return ScoreSource(result)

    script = common.ROOT / "tools" / "build_site.py"
    with TemporaryDirectory() as temp:
        root = Path(temp)
        sessions = root / "web" / "sessions"
        for i in range(n):
            directory = sessions / f"synthetic-{i:03}"
            directory.mkdir(parents=True)
            # All sessions on the same day: directory/session order breaks the tie.
            value = 8 if i % 2 else 4
            common.save(directory / "scores.json", run(directory.name, "2026-01-01", value, value))
            common.save(directory / "strokes.json", [dict(id=1, kind="FH", video="v1", src="clip.mp4", frames=[])])
            if i:
                cite = dict(kind="FH", metric="total", value=value, change="up" if i % 2 else "down")
                common.save(directory / "notes.json", dict(findings=[dict(title="跨場檢核", cite=[cite])]))
        with patch.object(common, "ROOT", root), patch.object(common, "load", count_reads):
            runpy.run_path(str(script))
        manifest = (sessions / "manifest.js").read_text(encoding="utf-8").split(";")[0]
        assert len(json.loads(manifest.split("=", 1)[1])) == n
        assert len(reads) == len(set(reads)) == n
        assert history_accesses <= 6 * n, (history_accesses, n)


check_site_history_reads()
