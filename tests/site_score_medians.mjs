import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const html = readFileSync(new URL('../web/index.html', import.meta.url), 'utf8');
const declarations = html.match(/^const (?:who|median|hPct|kneeSrc|kneeOk|kneeOf|stats|dayStats) = .*$/gm);
const strokes = JSON.parse(readFileSync(0, 'utf8'));
const groups = runInNewContext(`${declarations.join('\n')}
  const statsByPlayer = Object.fromEntries([...new Set(strokes.map(who))].map(player =>
    [player, dayStats(strokes.filter(s => who(s) === player))]));
  JSON.stringify(Object.fromEntries(strokes.map(s => [who(s) + '/' + s.kind, {
    knee: statsByPlayer[who(s)][s.kind].knee,
    height: statsByPlayer[who(s)][s.kind].h,
  }])));
`, {strokes});
const actual = JSON.parse(groups);
const expected = JSON.parse(process.argv[2]);
console.log(JSON.stringify(actual));
assert.deepEqual(actual, expected);
