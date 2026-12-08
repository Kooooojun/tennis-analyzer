import assert from 'node:assert/strict';
import {mkdtempSync, rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {fixture} from './site_i93_fixture.mjs';

const {webkit} = await import(pathToFileURL(process.env.PLAYWRIGHT_MODULE));
const root = mkdtempSync(join(tmpdir(), 'site-player-requests-'));
process.env.SITE_FIXTURE_ROOT = root;
let f, browser;
try {
  f = await fixture();
  browser = await webkit.launch();
  const page = await browser.newPage();
  page.setDefaultTimeout(4000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    window.mainSources = [];
    const src = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'src');
    Object.defineProperty(HTMLMediaElement.prototype, 'src', {...src, set(value) {
      if (this.id === 'v') mainSources.push(new URL(value, location.href));
      src.set.call(this, value);
    }});
  });
  const open = async url => {
    await page.goto(url, {waitUntil: 'domcontentloaded'});
    await page.waitForFunction(() => S != null);
    await page.evaluate(() => load(0, false));
    await page.waitForFunction(() => S?.id === 0 && v.readyState >= 2);
  };
  await open(`${pathToFileURL(join(root, 'index.html'))}#dsynthetic/stroke`);
  await page.evaluate(() => {
    mainSources.length = 0;
    // Three clicks within a single task so the deferred request cannot fire between clicks.
    for (let i = 0; i < 3; i++) document.getElementById('nextS').click();
  });
  await page.waitForFunction(() => S.id === 3 && v.currentSrc.endsWith('/3.mp4') && v.readyState >= 2);
  const fileRequests = await page.evaluate(() => mainSources.map(url => `${url.protocol}${url.pathname.split('/').at(-1)}`));
  console.log('file navigation:', JSON.stringify(fileRequests));
  assert.deepEqual(fileRequests, ['file:1.mp4', 'file:3.mp4']);

  await open(`${f.url}#dsynthetic/stroke`);
  await page.evaluate(() => {
    ALL[1].src += '?hang=always';
    ALL[3].src += '?missingOnce&case=latest';
    mainSources.length = 0;
    for (let i = 0; i < 3; i++) document.getElementById('nextS').click();
  });
  await page.locator('#stage [data-fail]').waitFor();
  // Same WebKit protocol as site_cache_background.mjs. Record native visibility events.
  const session = page._connection.toImpl(page).delegate._pageProxySession;
  await page.evaluate(() => {
    window.visibility = [];
    document.addEventListener('visibilitychange', e => { if (e.isTrusted) visibility.push(document.visibilityState); });
  });
  await session.send('Emulation.setActiveAndFocused', {active: false});
  await page.waitForFunction(() => document.hidden && visibility.at(-1) === 'hidden', null, {polling: 50});
  assert.equal(await page.evaluate(() => mainSources.some(url => url.searchParams.has('_retry'))), false);
  // Foregrounding the failed player retries the current stroke automatically.
  await session.send('Emulation.setActiveAndFocused', {active: true});
  await page.waitForFunction(() => !document.hidden && visibility.at(-1) === 'visible' &&
    S.id === 3 && v.readyState >= 2 && new URL(v.currentSrc).searchParams.has('_retry'));
  const retry = await page.evaluate(() => ({
    visibility, sources: mainSources.map(url => [url.pathname.split('/').at(-1), url.searchParams.has('_retry')]),
    latest: new URL(v.currentSrc).searchParams.get('case'),
  }));
  console.log('visibility/retry:', JSON.stringify(retry));
  assert.deepEqual(retry, {visibility: ['hidden', 'visible'], sources: [['1.mp4', false], ['3.mp4', false], ['3.mp4', true]], latest: 'latest'});
  assert(f.events.some(event => event.file.endsWith('/3.mp4') && event.query.includes('_retry=') && event.bytes > 64));
  assert.deepEqual(errors, []);
} finally {
  await browser?.close();
  await f?.close();
  rmSync(root, {recursive: true});
}
