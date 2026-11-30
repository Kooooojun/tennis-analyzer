"""#112 跨日對照：同一位球員、同機位、不同天，差值對照 #110 的同場抽樣門檻。
用法：python docs/research/cross_day_check.py web/sessions/trend.json 球員 拍種 場次A 場次B
只讀 trend.json 裡已算好的分數與 SEM，不碰影片。"""
import json, math, sys

path, player, kind, a, b = sys.argv[1:6]
g = next(g for g in json.load(open(path)) if g['player'] == player and g['kind'] == kind)
h = {x['session']: x for x in g['history']}
A, B = h[a], h[b]
assert A['series_key'] == B['series_key'], '機位／膝蓋來源／版本不同，不能比'
print(f"{a} n={A['n']}  vs  {b} n={B['n']}")
print('項目        前     後     差    門檻   差/門檻   z²')
z2s = []
for k in ('total', 'consistency', 'knee', 'prep', 'wrist_speed', 'leg_load'):
    ua, ub = A['uncertainty'].get(k), B['uncertainty'].get(k)
    if k == 'total' or k == 'consistency':
        va, vb = A['items'][k] if k in A['items'] else None, B['items'][k] if k in B['items'] else None
    else:
        va, vb = A['items'].get(k), B['items'].get(k)
    if not (ua and ub and va is not None and vb is not None):
        continue
    se = math.hypot(ua['sem'], ub['sem'])
    if se == 0:
        print(f'{k:<12}{va:>5}{vb:>7}{vb-va:>7.1f}  SEM=0，略過')
        continue
    z = (vb - va) / se
    z2s.append(z * z)
    print(f'{k:<12}{va:>5}{vb:>7}{vb-va:>7.1f}{1.96*se:>7.2f}{abs(z)/1.96:>9.2f}{z*z:>7.2f}')
print(f'有效項目 {len(z2s)}，z² 平均 {sum(z2s)/len(z2s):.2f}（純同場抽樣誤差時期望約 1）')
