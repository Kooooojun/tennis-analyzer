"""#112 接觸格離群偵測重試：#113 的規則家族 + 新雙人調參片。本機研究，私人輸入由參數給。
用法：python docs/research/contact_suspicion_retry.py <i107 資料夾> <strokes.json> [...更多 strokes.json]
開發集 = i107 R01–R40（第二輪人工區間中點）＋ 各 strokes.json 已看圖定的接觸格。
不碰 H01–H31 保留集；聲音事件位置不用。"""
import json, math, sys, warnings
from pathlib import Path
import numpy as np

SHIFTS = [-30, -20, -10, -6, -3, 0, 3, 6, 10, 20, 30]
GRID = [(r, g, p) for r in (.4, .5, .6, .7, .8) for g in (3, 5, 7, 9) for p in (1, 2, 3.5)]
FROZEN = (.4, 9, 3.5)


def speed(r):
    p = np.array([np.full((17, 3), np.nan) if f is None else f for f in r['frames']], float)
    xy = p[:, :, :2] * np.array(r.get('size', [540, 960])) / 540
    hip = xy[:, [7, 8]].mean(1)
    torso = np.linalg.norm(xy[:, [1, 2]].mean(1) - hip, axis=1)
    wr = 5 if r.get('hand') == 'L' else 6
    pos = xy[:, wr] - hip
    good = (p[:, [1, 2, 7, 8, wr], 2] >= .3).all(1) & (torso > 0)
    pos[~good] = np.nan
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        sm = np.array([np.nanmedian(pos[max(0, i - 1):i + 2], axis=0) for i in range(len(pos))])
    v = np.r_[np.nan, np.linalg.norm(np.diff(sm, axis=0), axis=1) * 60 / torso[1:]]
    v[~good] = np.nan
    return v


def flag(v, c, ratio, gap, min_peak):
    a, b = max(0, c - 40), min(len(v), c + 41)
    w = v[a:b]
    if not len(w) or not np.isfinite(w).any():
        return False
    peak = np.nanmax(w)
    if peak < min_peak:
        return False
    high = np.flatnonzero(w >= peak * ratio) + a
    return bool(len(high) and np.min(np.abs(high - c)) > gap)


def rows_dev(old):
    man = json.loads((old / 'blind_manifest.json').read_text())
    lab = json.loads((old / 'second_labels.json').read_text())
    out = []
    for x in man:
        if x['blind'].startswith('R') and lab[x['blind']]['range'] is not None:
            iv = lab[x['blind']]['range']
            out.append(dict(tag=x['blind'], v=speed(x['r']), base=math.floor(sum(iv) / 2 + .5), orig=x['r']['contact']))
    return out


def rows_new(path):
    return [dict(tag=f'{Path(path).parent.name}#{s["id"]}', v=speed(s), base=s['contact'], orig=s['contact'])
            for s in json.load(open(path))]


def score(rows, rule):
    fp = sum(flag(r['v'], r['base'], *rule) for r in rows)
    big = [(r, d) for r in rows for d in SHIFTS if abs(d) >= 10]
    hit = sum(flag(r['v'], r['base'] + d, *rule) for r, d in big)
    return fp, len(rows), hit, len(big)


def main():
    old = Path(sys.argv[1])
    dev = rows_dev(old)
    new = [r for p in sys.argv[2:] for r in rows_new(p)]
    outlier = next(r for r in dev if r['tag'] == 'R02')
    for name, rows in (('開發 R01–R40', dev), ('新雙人片', new), ('合併', dev + new)):
        fp, n, hit, m = score(rows, FROZEN)
        print(f'凍結規則 {FROZEN} {name}: 誤標 {fp}/{n}={fp/n:.0%}，位移≥10 偵測 {hit}/{m}={hit/m:.1%}')
    print('已知離群 R02 凍結規則命中:', flag(outlier['v'], outlier['orig'], *FROZEN))
    pool = dev + new
    res = []
    for rule in GRID:
        fp, n, hit, m = score(pool, rule)
        res.append((rule, fp / n, hit / m, flag(outlier['v'], outlier['orig'], *rule)))
    ok = [x for x in res if x[1] <= .05 and x[2] >= .9 and x[3]]
    print(f'網格 {len(res)} 組（合併 {len(pool)} 拍）；同時過三門檻：{len(ok)} 組')
    print('誤標最少 3 組:', sorted(res, key=lambda x: (x[1], -x[2]))[:3])
    print('偵測最高 3 組:', sorted(res, key=lambda x: -x[2])[:3])
    print('誤標≤5% 的組數:', sum(x[1] <= .05 for x in res), '；偵測≥90% 的組數:', sum(x[2] >= .9 for x in res))


if __name__ == '__main__':
    main()
