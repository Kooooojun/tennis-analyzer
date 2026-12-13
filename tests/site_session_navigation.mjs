// Real offline documents exercise selection, legacy manifests, deferred global views and recovery.
import fs from 'node:fs';
import {createHash} from 'node:crypto';
import os from 'node:os';
import path from 'node:path';
import assert from 'node:assert/strict';
import http from 'node:http';
import {pathToFileURL} from 'node:url';
const {chromium,webkit}=await import(pathToFileURL(process.env.PLAYWRIGHT_MODULE));
const root=fs.mkdtempSync(path.join(os.tmpdir(),'site-session-navigation-'));
fs.mkdirSync(path.join(root,'sessions'));
fs.copyFileSync(new URL('../web/index.html',import.meta.url),path.join(root,'index.html'));
const records=[['100','2025-01-02',1],['older','2025-01-01',1],['new-small','2026-01-03',1],['new-large','2026-01-03',3],['new-tie','2026-01-03',3],['undated','',1],['2','',1],['1','',1]];
const sessions=records.map(([id,date,n])=>({id,date,label:id,players:n===3?['amy','zed']:['me'],sub:'合成資料',camera:'側面',showOpen:true,findings:[],presets:id==='older'?[{a:1,b:['new-large',1],label:'跨場測試'}]:[],strokes:Array.from({length:n},(_,i)=>({id:i,video:'synthetic',src:'missing.mp4',n:60,frames:Array(60).fill(null),kind:'FH',drill:'rally',player:n===3?(i===0?'amy':'zed'):'me',clock:`0:0${i+1}`,contact:30,knee:120,prep:.5,size:[640,360],open_min:30,contact_h:.5}))}));
for(const s of sessions)for(const stroke of s.strokes)stroke.src=`sessions/${s.id}/clips/${stroke.id}.mp4`;
for(const s of sessions)s.scores={groups:s.players.map(player=>({player,kind:'FH',n:s.strokes.filter(x=>x.player===player).length,total:s.id==='older'?6:7,form:7,consistency:7,metrics:{}})),checks:[]};
const data=s=>`(window.SESSIONS=window.SESSIONS||[]).push(${JSON.stringify(s)});`;
for(const s of sessions){fs.mkdirSync(path.join(root,'sessions',s.id));fs.writeFileSync(path.join(root,'sessions',s.id,'data.js'),data(s));}
const manifest=(legacy=false,undated=false)=>fs.writeFileSync(path.join(root,'sessions','manifest.js'),`window.SESSION_IDS=${JSON.stringify(records.map(r=>r[0]))};window.SESSION_VER=${JSON.stringify(Object.fromEntries(records.map(r=>[r[0],"fixed-version"])))};`+(legacy?'':`window.SESSION_INDEX=${JSON.stringify(records.map(([id,date,n])=>({id,date:undated?'':date,n})))};`));
const catalogRows=()=>sessions.map(s=>({id:s.id,ver:'fixed-version',label:s.label,camera:s.camera,players:s.players,counts:Object.fromEntries(s.players.map(p=>[p,s.strokes.filter(x=>(x.player||'me')===p).length])),scores:{groups:s.scores.groups}}));
const writeCatalog=(rows=catalogRows(),broken=false)=>{
 const json=JSON.stringify(rows),version=createHash('sha256').update(json).digest('hex');manifest();
 fs.appendFileSync(path.join(root,'sessions','manifest.js'),`window.SESSION_CATALOG_VER=${JSON.stringify(version)};`);
 fs.writeFileSync(path.join(root,'sessions','catalog.js'),`window.SESSION_CATALOG=${JSON.stringify({version,json:broken?(json.includes('5.25')?json.replace('5.25','9.25'):json+' '):json})};`);
};
const trendData=[{player:'me',kind:'FH',history:[{session:'older',date:'2025-01-01',camera:'側面',knee_src:'knee',score_version:10,items:{total:6,consistency:7},comparable:true},{session:'new-small',date:'2026-01-03',camera:'側面',knee_src:'knee',score_version:10,items:{total:7,consistency:7},comparable:true}],flags:[{item:'total',flag:'改善',diff:1,base:6,now:7}]}];
fs.writeFileSync(path.join(root,'sessions','trend.js'),`window.TREND=${JSON.stringify(trendData)};`);
const url=pathToFileURL(path.join(root,'index.html')).href;
const server=http.createServer((req,res)=>{
 const file=path.join(root,decodeURIComponent(new URL(req.url,'http://fixture').pathname));
 const send=()=>{try{if(file.endsWith('data.js'))res.setHeader('Cache-Control','max-age=3600');res.end(fs.readFileSync(file));}catch{res.statusCode=404;res.end();}};
 if(req.url.includes('/older/data.js')||req.url.includes('/trend.js'))setTimeout(send,300);else send();
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
try{
for(const engine of [chromium,webkit]){
 const browser=await engine.launch();
 const open=async hash=>{
  const page=await browser.newPage(),requests=[],trendRequests=[],errors=[];page.setDefaultTimeout(5000);let active=0,maxActive=0;
  page.on('request',r=>{if(/\/trend\.js\?/.test(r.url()))trendRequests.push(r.url());if(/\/data\.js\?/.test(r.url())){requests.push(r.url());maxActive=Math.max(maxActive,++active);}});
  for(const event of ['requestfinished','requestfailed'])page.on(event,r=>{if(/\/data\.js\?/.test(r.url()))active--;});
  page.on('pageerror',e=>errors.push(e.message));await page.goto(url+'?keep=yes'+hash);
  return {page,requests,trendRequests,errors,max:()=>maxActive};
 };
 try{
  writeCatalog();
  const latestChoice=await browser.newPage();latestChoice.setDefaultTimeout(5000);
  let initial;await latestChoice.route('**/new-tie/data.js*',r=>{initial=r;});
  const loading=latestChoice.waitForRequest('**/new-tie/data.js*');
  await latestChoice.goto(`http://127.0.0.1:${server.address().port}/index.html`,{waitUntil:'domcontentloaded'});
  await loading;await latestChoice.locator('#homeLink').click();
  await latestChoice.locator('#home a[data-day="new-tie"][data-p="amy"]').click();
  await latestChoice.locator('#sessionStatus').filter({hasText:'場次載入中'}).waitFor();await initial.continue();
  await latestChoice.locator('#strokes button.cur').waitFor();
  const picked=await latestChoice.locator('#players button.on').getAttribute('data-p'),stroke=await latestChoice.locator('#strokes button.cur').getAttribute('data-id');
  await latestChoice.locator('#secNotes .sec-btn').click();await latestChoice.locator('#noteIn').fill('amy 的第一拍');await latestChoice.locator('#noteAdd').click();
  await latestChoice.locator('#players button[data-p="ALL"]').click();await latestChoice.locator('#strokes button[data-id="1"]').click();
  const zedNotes=await latestChoice.locator('#notes li span').allTextContents();
  await latestChoice.locator('#strokes button[data-id="0"]').click();
  const amyNotes=await latestChoice.locator('#notes li span').allTextContents();
  assert.deepEqual({picked,stroke,amyNotes,zedNotes},{picked:'amy',stroke:'0',amyNotes:['amy 的第一拍'],zedNotes:[]},'the chosen player must own the current stroke and its note');
  await latestChoice.close();
  for(const origin of ['secDays','home']){
  writeCatalog();
  const cancelled=await browser.newPage();
  await cancelled.route('**/new-large/data.js*',async r=>{await new Promise(resolve=>setTimeout(resolve,800));await r.continue();});
  await cancelled.goto(`http://127.0.0.1:${server.address().port}/index.html#dolder`);await cancelled.waitForSelector('#strokes button[data-id]');
  const previousPlayer=await cancelled.evaluate(()=>pfilter);
  if(origin==='home')await cancelled.locator('#homeLink').click();else await cancelled.locator('#secDays .sec-btn').click();
  const targetLink=cancelled.locator(`#${origin} a[data-day="new-large"][data-p="zed"]`);await targetLink.waitFor();
  for(const modifier of ['ctrlKey','metaKey']){
   await targetLink.evaluate((a,key)=>{a.addEventListener('click',e=>e.preventDefault(),{once:true});a.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,[key]:true}));},modifier);
   assert.equal(await cancelled.evaluate(()=>pfilter),previousPlayer);assert.equal(await cancelled.evaluate(()=>playerTarget),null,'modified clicks must not change this page’s pending player');
  }
  await targetLink.click();
  await cancelled.waitForFunction(()=>routePending);await cancelled.evaluate(()=>history.back());await cancelled.waitForFunction(()=>!routePending&&DAY==='older');
  assert.equal(await cancelled.evaluate(()=>pfilter),previousPlayer,'cancelled navigation must keep the current player');
  assert.equal(await cancelled.evaluate(()=>visible().length),1);await cancelled.keyboard.press('ArrowDown');assert.equal(await cancelled.evaluate(()=>S.day),'older');
  await cancelled.waitForTimeout(900);assert.equal(await cancelled.evaluate(()=>DAY),'older');await cancelled.close();
  }
  for(const origin of ['home','secDays']){
   writeCatalog(catalogRows(),true);const earlyRetry=await browser.newPage(),catalogAttempts=[];
   earlyRetry.setDefaultTimeout(5000);earlyRetry.on('request',r=>{if(r.url().includes('/catalog.js'))catalogAttempts.push(r.url());});
   let held;await earlyRetry.route('**/undated/data.js*',r=>{held=r;});
   const fallback=earlyRetry.waitForRequest('**/undated/data.js*');
   await earlyRetry.goto(`http://127.0.0.1:${server.address().port}/index.html#${origin==='home'?'home':'dolder'}`,{waitUntil:'domcontentloaded'});
   if(origin==='secDays')await earlyRetry.locator('#secDays .sec-btn').click();
   await fallback;await earlyRetry.locator('#catalogError button').click();await earlyRetry.locator('#catalogError').waitFor();
   assert.equal(catalogAttempts.length,2,'a failed retry must issue a request and remain recoverable');
   writeCatalog();await earlyRetry.locator('#catalogError button').click();await earlyRetry.waitForFunction(()=>!!catalogDays);
   assert.equal(catalogAttempts.length,3,'retry during fallback must issue a new catalog request');
   await earlyRetry.locator(`#${origin} a[data-day="new-large"][data-p="amy"]`).click();
   await earlyRetry.locator('#players button.on').waitFor();await held.continue();
   await earlyRetry.waitForFunction(()=>SESSION_LOADED.size===8&&!globalBusy);
   assert.match(await earlyRetry.locator('#h1Sub').textContent(),/new-large/);
   assert.equal(await earlyRetry.locator('#players button.on').getAttribute('data-p'),'amy');await earlyRetry.close();
  }
  for(const damaged of [{total:'7'},{uncertainty:{total:{ci:'bad'}}},{uncertainty:{total:{ci:[6,'8']}}}]){
   writeCatalog();const target=sessions.find(s=>s.id==='new-large'),file=path.join(root,'sessions','new-large','data.js');
   fs.writeFileSync(file,data({...target,scores:{groups:target.scores.groups.map(g=>({...g,...damaged}))}}));
   const bad=await open('#dolder');await bad.page.waitForSelector('#strokes button[data-id]');await bad.page.locator('#secCompare .sec-btn').click();
   await bad.page.waitForFunction(()=>!globalBusy&&SESSION_LOADED.size+SESSION_FAILED.size===8);
   assert.equal(await bad.page.evaluate(()=>SESSION_FAILED.has('new-large')&&!SESSION_LOADED.has('new-large')),true,'invalid card numbers must not be accepted as real session data');
   await bad.page.locator('#homeLink').click();await bad.page.waitForSelector('#home a[data-day="older"]');assert.equal(await bad.page.locator('#home a[data-day="new-large"]').count(),0);
   fs.writeFileSync(file,data(target));await bad.page.locator('#sessionFailures span').filter({hasText:'new-large'}).getByRole('button').click();
   await bad.page.waitForSelector('#home a[data-day="new-large"]');assert.deepEqual(bad.errors,[]);await bad.page.close();
  }
  writeCatalog();const failedFile=path.join(root,'sessions','new-large','data.js'),failedSaved=fs.readFileSync(failedFile);fs.writeFileSync(failedFile,'window.SESSIONS=[];');
  let failedChoice=await open('#dolder');await failedChoice.page.waitForSelector('#strokes button[data-id]');
  for(let attempt=0;attempt<2;attempt++){
   await failedChoice.page.locator('#homeLink').click();await failedChoice.page.locator('#home a[data-day="new-large"][data-p="zed"]').click();await failedChoice.page.locator('#sessionFailures').waitFor();
   assert.equal(await failedChoice.page.evaluate(()=>pfilter),'ALL');
   if(!attempt){await failedChoice.page.evaluate(()=>history.back());await failedChoice.page.waitForFunction(()=>!routePending&&!document.querySelector('#home').hidden);await failedChoice.page.evaluate(()=>{location.hash='#dolder';});await failedChoice.page.waitForFunction(()=>!routePending&&!document.querySelector('main').hidden);assert.equal(await failedChoice.page.evaluate(()=>visible().length),1);await failedChoice.page.close();failedChoice=await open('#dolder');await failedChoice.page.waitForSelector('#strokes button[data-id]');}
  }
  fs.writeFileSync(failedFile,failedSaved);await failedChoice.page.locator('#sessionFailures button').click();await failedChoice.page.waitForSelector('#strokes button[data-id]');
  assert.equal(await failedChoice.page.evaluate(()=>pfilter),'zed','a repaired target must retain the requested player');assert.deepEqual(failedChoice.errors,[]);await failedChoice.page.close();
  // Same cards through the catalog and through real data; no player/count/CI shortcuts.
  for(const s of sessions){for(const g of s.scores.groups){Object.assign(g,{uncertainty:s.id==='undated'?null:s.id==='2'?{total:null}:{total:{ci:[5.25,8.75]}},form_n:1,form_metrics:['knee']});if(s.id==='1')delete g.uncertainty;}fs.writeFileSync(path.join(root,'sessions',s.id,'data.js'),data(s));}
  manifest();let baseline=await open('#home');await baseline.page.waitForSelector('#home a[data-day]');
  const fullCards=await baseline.page.locator('#home .who').innerHTML();await baseline.page.close();
  writeCatalog();let directory=await open('#home');await directory.page.waitForSelector('#home a[data-day]');
  assert.equal(directory.requests.length,0,'direct home needs no stroke payload');
  assert.match(await directory.page.locator('#home a[data-day="undated"]').textContent(),/區間不足/);
  assert.equal(await directory.page.evaluate(()=>playerCount(catalogDays.older,'constructor')),0,'absent special player names count as zero');
  assert.equal(await directory.page.locator('#home .who').innerHTML(),fullCards,'summary cards must exactly match full cards including CI, dates and players');
  await directory.page.locator('#home a[data-day="new-large"][data-p="zed"]').click();await directory.page.waitForSelector('#strokes button[data-id]');
  assert.equal(directory.requests.length,1);assert.equal(await directory.page.evaluate(()=>pfilter),'zed');
  await directory.page.locator('#secDays .sec-btn').click();await directory.page.waitForSelector('#secDays a[data-day]');
  assert.equal(directory.requests.length,1);assert.match(await directory.page.locator('#secDays').textContent(),/5.3–8.8/);
  await directory.page.locator('#secDays a[data-day="new-large"][data-p="amy"]').click();assert.equal(await directory.page.evaluate(()=>pfilter),'amy','same-session player switching remains immediate');
  await directory.page.reload();await directory.page.waitForSelector('#strokes button[data-id]');await directory.page.locator('#secDays .sec-btn').click();await directory.page.waitForSelector('#secDays a[data-day]');assert.equal(directory.requests.length,2,'restored directory loads only selected session');
  assert.deepEqual(directory.errors,[]);await directory.page.close();
  // Digest damage, structurally invalid rehashed data, and stale source versions all fall back.
  for(const corrupt of ['digest','shape','version','missing']){
   const rows=catalogRows();if(corrupt==='shape')rows[0].counts={me:99};if(corrupt==='version')rows[0].ver='stale';writeCatalog(rows,corrupt==='digest');
   if(corrupt==='missing')fs.unlinkSync(path.join(root,'sessions','catalog.js'));
   directory=await open('#home');await directory.page.locator('#catalogError').waitFor();await directory.page.waitForSelector('#home a[data-day]');
   assert.equal(directory.requests.length,sessions.length);assert.equal(await directory.page.locator('#home .who').innerHTML(),fullCards);
   writeCatalog();if(corrupt==='shape'||corrupt==='version')await directory.page.reload();else await directory.page.locator('#catalogError button').click();await directory.page.waitForFunction(()=>!document.querySelector('#catalogError')&&!!catalogDays);
   assert.deepEqual(directory.errors,[]);await directory.page.close();
  }
  writeCatalog();const missingPath=path.join(root,'sessions','older','data.js'),saved=fs.readFileSync(missingPath);fs.unlinkSync(missingPath);
  directory=await open('#home');await directory.page.waitForSelector('#home a[data-day="older"]');assert.equal(directory.requests.length,0);
  await directory.page.locator('#home a[data-day="older"]').click();await directory.page.getByRole('alert').waitFor();assert.equal(await directory.page.locator('main').isVisible(),false);
  const beforeRepair=directory.requests.length;assert.equal(await directory.page.evaluate(()=>SESSION_FAILED.has("older")),true);
  fs.writeFileSync(missingPath,saved);await directory.page.getByRole('alert').getByRole('button',{name:'重試',exact:true}).click();await directory.page.waitForSelector('#strokes button[data-id]');
  assert.equal(await directory.page.evaluate(()=>DAY),'older');assert.equal(directory.requests.length,beforeRepair+1);assert.deepEqual(directory.errors,[]);await directory.page.close();
  writeCatalog();const raced=await browser.newPage(),raceRequests=[],raceCatalog=[],catalogRaceErrors=[];
  raced.on('request',r=>{if(r.url().includes('/data.js'))raceRequests.push(r.url());if(r.url().includes('/catalog.js'))raceCatalog.push(r.url());});raced.on('pageerror',e=>catalogRaceErrors.push(e.message));
  await raced.route('**/catalog.js*',async route=>{await new Promise(resolve=>setTimeout(resolve,700));await route.continue();});
  await raced.goto(`http://127.0.0.1:${server.address().port}/index.html#dolder`);await raced.waitForSelector('#strokes button[data-id]');
  await raced.locator('#secDays .sec-btn').click();await raced.evaluate(()=>{location.hash='#home';});
  await raced.waitForFunction(()=>!document.querySelector('#home').hidden);await raced.evaluate(()=>{location.hash='#dnew-large';});
  await raced.waitForSelector('#secDays a[data-day]');assert.equal(await raced.evaluate(()=>DAY),'new-large');assert.equal(raceRequests.length,2);assert.equal(raceCatalog.length,1);
  await raced.locator('#secScores .sec-btn').click();await raced.waitForFunction(()=>SESSION_LOADED.size===8&&!globalBusy);
  assert.equal(raceRequests.length,8,'scores still load all true sessions');assert.deepEqual(catalogRaceErrors,[]);await raced.close();
  manifest();
  const malformed=path.join(root,'sessions','older','data.js'), original=fs.readFileSync(malformed);
  let f;
  const otherFile=path.join(root,'sessions','new-large','data.js'), otherOriginal=fs.readFileSync(otherFile), otherSession=sessions.find(s=>s.id==='new-large');
  fs.writeFileSync(malformed,data({...otherSession,label:'誤放的舊場次'}));
  f=await open('#dolder');await f.page.getByRole('alert').waitFor();
  await f.page.evaluate(()=>{location.hash='#dnew-large';});await f.page.waitForSelector('#strokes button[data-id]');
  assert.equal(f.requests.filter(u=>u.includes('/new-large/data.js')).length,1,'a mismatched file must not poison another session cache');
  assert.doesNotMatch(await f.page.locator('#h1Sub').textContent(),/誤放/);assert.deepEqual(f.errors,[]);await f.page.close();
  const concurrent=await browser.newPage(),concurrentRequests=[];
  concurrent.on('request',r=>{if(r.url().includes('/new-large/data.js'))concurrentRequests.push(r.url());});
  await concurrent.route('**/new-large/data.js*',async route=>{await new Promise(resolve=>setTimeout(resolve,500));await route.continue();});
  await concurrent.goto(`http://127.0.0.1:${server.address().port}/index.html#home`);await concurrent.waitForSelector('#home a[data-day="new-large"]');
  assert.equal(concurrentRequests.length,1);assert.doesNotMatch(await concurrent.locator('#home a[data-day="new-large"]').first().textContent(),/誤放/,'overlapping loads must keep each file attributed to its own session');
  await concurrent.close();fs.writeFileSync(malformed,original);
  for(const broken of [{...otherSession,findings:{}},{...otherSession,scores:{groups:[{player:'amy',kind:'FH',n:1,metrics:null}]}}]){
   fs.writeFileSync(otherFile,data(broken));f=await open('#dolder');await f.page.waitForSelector('#strokes button[data-id]');
   await f.page.evaluate(()=>{location.hash='#dnew-large';});await f.page.getByRole('alert').waitFor();assert.equal(await f.page.locator('main').isVisible(),false);
   fs.writeFileSync(otherFile,otherOriginal);await f.page.getByRole('alert').getByRole('button',{name:'重試',exact:true}).click();
   await f.page.waitForSelector('#strokes button[data-id]');assert.equal(f.requests.filter(u=>u.includes('/new-large/data.js')).length,2,'failed rendering must reload the repaired file');
   assert.match(await f.page.locator('#h1Sub').textContent(),/new-large/);await f.page.evaluate(()=>scrollTo(0,0));
   await f.page.waitForFunction(()=>document.querySelector('#v').getAttribute('src')?.includes('/new-large/'));
   await f.page.locator('#secNotes .sec-btn').click();await f.page.locator('#noteIn').fill('B 修復後的筆記');await f.page.locator('#noteAdd').click();
   assert.match(await f.page.locator('#notes').textContent(),/B 修復後的筆記/);
   await f.page.evaluate(()=>{location.hash='#dolder';});await f.page.waitForFunction(()=>document.querySelector('#h1Sub').textContent.includes('2025/1/1'));
   assert.doesNotMatch(await f.page.locator('#notes').textContent(),/B 修復後的筆記/);assert.deepEqual(f.errors,[]);await f.page.close();
  }
  fs.renameSync(otherFile,otherFile+'.saved');f=await open('#dolder');await f.page.waitForSelector('#strokes button[data-id]');
  await f.page.locator('#secCompare .sec-btn').click();await f.page.waitForFunction(()=>document.querySelectorAll('#selA option').length===9);
  fs.renameSync(otherFile+'.saved',otherFile);await f.page.evaluate(()=>{location.hash='#dnew-large';});
  await f.page.waitForFunction(()=>document.querySelectorAll('#selA option').length===12&&document.querySelectorAll('#selB option').length===12);
  assert.equal(await f.page.locator('#selA option[value^="new-large:"]').count(),3);assert.equal(await f.page.locator('#selB option[value^="new-large:"]').count(),3);assert.deepEqual(f.errors,[]);await f.page.close();
  const oldPayload=JSON.parse(JSON.stringify(sessions.find(s=>s.id==='older')));
  delete oldPayload.players;for(const stroke of oldPayload.strokes){delete stroke.size;delete stroke.n;delete stroke.player;}
  fs.writeFileSync(malformed,data(oldPayload));f=await open('#dolder');await f.page.waitForSelector('#strokes button[data-id]');
  assert.equal(await f.page.getByRole('alert').count(),0,'pre-landscape payloads without size or n remain valid');assert.deepEqual(f.errors,[]);await f.page.close();fs.writeFileSync(malformed,original);
  for(const brokenData of [data({...sessions.find(s=>s.id==='older'),strokes:[null]}),data({...sessions.find(s=>s.id==='older'),strokes:[{...sessions.find(s=>s.id==='older').strokes[0],n:-1}]}),'window.SESSIONS={};']){
  fs.writeFileSync(malformed,brokenData);
  f=await open('#dolder');await f.page.getByRole('alert').waitFor();
  assert.match(await f.page.getByRole('alert').textContent(),/older/,'malformed payload must settle as a recoverable failure');
  assert.deepEqual(f.errors,[],'malformed payload must not escape the loader callback');
  fs.writeFileSync(malformed,original);await f.page.getByRole('button',{name:'重試',exact:true}).click();
  await f.page.waitForSelector('#strokes button[data-id]');assert.equal(f.requests.length,2);await f.page.close();
  }
  for(const legacy of [true,false]){
   manifest(legacy);fs.renameSync(malformed,malformed+'.saved');
   f=await open('#dnew-large');await f.page.waitForSelector('#strokes button[data-id]');
   await f.page.locator('#secCompare .sec-btn').click();
   await f.page.waitForFunction(()=>document.querySelectorAll('#selA option').length===11);
   assert.match(await f.page.getByRole('alert').textContent(),/older/,'partial comparison must disclose the missing session');
   const partialRequests=f.requests.length;
   assert.ok(partialRequests>=7&&partialRequests<=8,'later batches must load despite a failure');  // WebKit omits the request event for an absent local file.
   await f.page.locator('#homeLink').click();await f.page.waitForSelector('#home a[data-day="1"]');
   assert.equal(await f.page.locator('#home a[data-day]').count(),9,'home retains every available session');
   assert.equal(f.requests.length,partialRequests,'opening another view must not automatically retry a known failure');
   fs.renameSync(malformed+'.saved',malformed);await f.page.getByRole('alert').getByRole('button',{name:'重試',exact:true}).click();
   await f.page.waitForSelector('#home a[data-day="older"]');assert.equal(f.requests.length,partialRequests+1,'retry only the failed session');
   assert.equal(await f.page.getByRole('alert').count(),0);assert.deepEqual(f.errors,[]);await f.page.close();
  }
  manifest();
  const secondMissing=path.join(root,'sessions','2','data.js');
  for(const file of [malformed,secondMissing])fs.renameSync(file,file+'.saved');
  f=await open('#home');await f.page.waitForSelector('#home a[data-day="new-large"]');
  assert.equal(await f.page.getByRole('alert').getByRole('button',{name:'重試',exact:true}).count(),2,'each failed session has its own retry');
  const beforeRetry=f.requests.length;fs.renameSync(malformed+'.saved',malformed);
  await f.page.getByRole('alert').locator('span').filter({hasText:/^older /}).getByRole('button').click();
  await f.page.waitForSelector('#home a[data-day="older"]');assert.equal(f.requests.length,beforeRetry+1,'retrying one failure leaves the other untouched');
  assert.equal(await f.page.getByRole('alert').getByRole('button').count(),1);
  fs.renameSync(secondMissing+'.saved',secondMissing);await f.page.getByRole('alert').getByRole('button').click();
  await f.page.waitForSelector('#home a[data-day="2"]');assert.equal(await f.page.getByRole('alert').count(),0);assert.deepEqual(f.errors,[]);await f.page.close();
  manifest();
  f=await open('');await f.page.waitForSelector('#strokes button[data-id]');
  assert.match(await f.page.locator('#h1Sub').textContent(),/new-tie/,'same date: most strokes, then last sorted id');
  assert.match(await f.page.locator('#players button.on').textContent(),/^zed/,'most prolific player is the default');
  assert.equal(new URL(f.page.url()).search,'?keep=yes');assert.equal(f.requests.length,1);
  await f.page.close();
  f=await open('#dolder/stroke');await f.page.waitForSelector('#strokes button[data-id]');
  assert.equal(f.requests.length,1,'local deep links do not need other sessions');
  assert.equal(await f.page.locator('#secStroke .sec-btn').getAttribute('aria-expanded'),'true');
  await f.page.locator('#secCompare .sec-btn').click();
  await f.page.waitForFunction(()=>document.querySelectorAll('#selA option').length===12);
  assert.equal(f.requests.length,8);assert.ok(f.max()<=4,`bounded file requests: ${f.max()}`);
  await f.page.getByRole('button',{name:'跨場測試',exact:true}).click();
  assert.match(await f.page.locator('#capB').textContent(),/new-large/);
  await f.page.locator('#secScores .sec-btn').click();
  await f.page.waitForFunction(()=>document.querySelectorAll('#trend th').length===7);
  await f.page.locator('#secDays .sec-btn').click();await f.page.waitForSelector('#otherDays a[data-day="older"]');
  assert.equal(await f.page.locator('#otherDays a[aria-current="page"]').count(),1);
  await f.page.locator('#homeLink').click();await f.page.waitForSelector('#home a[data-day="new-large"]');
  assert.equal(await f.page.locator('#home a[data-day]').count(),10);assert.deepEqual(f.errors,[]);
  await f.page.close();
  // A missing requested session cannot silently select a different one; retry the same URL after restoring it.
  const missing=path.join(root,'sessions','older','data.js');fs.renameSync(missing,missing+'.saved');
  f=await open('#dolder');await f.page.getByRole('alert').waitFor();assert.match(await f.page.getByRole('alert').textContent(),/older/);
  assert.equal(await f.page.locator('main').isVisible(),false);
  fs.renameSync(missing+'.saved',missing);await f.page.getByRole('button',{name:'重試',exact:true}).click();
  await f.page.waitForSelector('#strokes button[data-id]');assert.equal(new URL(f.page.url()).hash,'#dolder');assert.deepEqual(f.errors,[]);await f.page.close();
  const latest=path.join(root,'sessions','new-tie','data.js');fs.renameSync(latest,latest+'.saved');
  f=await open('');await f.page.getByRole('alert').waitFor();
  fs.renameSync(latest+'.saved',latest);await f.page.getByRole('button',{name:'重試',exact:true}).click();
  await f.page.waitForSelector('#strokes button[data-id]');assert.match(await f.page.locator('#players button.on').textContent(),/^zed/,'default player survives a failed initial load');await f.page.close();
  const trend=path.join(root,'sessions','trend.js');fs.renameSync(trend,trend+'.saved');
  f=await open('#dolder');await f.page.waitForSelector('#strokes button[data-id]');
  assert.equal(f.trendRequests.length,0);assert.equal(await f.page.getByRole('alert').count(),0,'unused history must not report a missing file');
  await f.page.locator('#secScores .sec-btn').click();await f.page.getByRole('alert').waitFor();
  assert.match(await f.page.getByRole('alert').textContent(),/分數走勢/);
  const failedTrendRequests=f.trendRequests.length;fs.renameSync(trend+'.saved',trend);
  await f.page.getByRole('alert').getByRole('button',{name:'重試',exact:true}).click();await f.page.waitForFunction(()=>!document.querySelector('[role=alert]'));
  assert.equal(f.trendRequests.length,failedTrendRequests+1);
  await f.page.evaluate(()=>{location.hash='#dnew-small';});await f.page.waitForSelector('#overview .flags li');
  assert.match(await f.page.locator('#overview .flags').textContent(),/改善：總分 6 → 7/,'loaded history must repaint current-session flags');
  await f.page.locator('#homeLink').click();await f.page.waitForSelector('#home svg.spark');await f.page.waitForSelector('#home svg.spark polyline',{state:'attached'});assert.equal((await f.page.locator('#home svg.spark polyline').last().getAttribute('points')).split(' ').length,2);
  assert.match(await f.page.locator('#home .flags').textContent(),/改善：總分 6 → 7/);assert.equal(f.trendRequests.length,failedTrendRequests+1,'reuse the loaded history');await f.page.close();
  // Numeric ids must not reorder undated sessions; last manifest entry wins.
  manifest(false,true);f=await open('');await f.page.waitForSelector('#strokes button[data-id]');
  assert.equal(new URL(f.page.url()).hash,'#d1');await f.page.close();
  manifest();
  fs.writeFileSync(malformed,data({...sessions.find(s=>s.id==='older'),strokes:[null]}));
  const cached=await browser.newPage();cached.setDefaultTimeout(5000);
  await cached.goto(`http://127.0.0.1:${server.address().port}/index.html#dolder`);await cached.getByRole('alert').waitFor();
  fs.writeFileSync(malformed,original);await cached.getByRole('alert').getByRole('button',{name:'重試',exact:true}).click();
  await cached.waitForSelector('#strokes button[data-id]');assert.equal(await cached.getByRole('alert').count(),0,'retry must bypass a cached bad response with an unchanged manifest version');await cached.close();
  const historyRace=await browser.newPage(),historyRequests=[];
  historyRace.on('request',r=>{if(r.url().includes('/trend.js'))historyRequests.push(r.url());});
  await historyRace.goto(`http://127.0.0.1:${server.address().port}/index.html#dnew-small`);await historyRace.waitForSelector('#strokes button[data-id]');
  assert.equal(historyRequests.length,0);const historyRequest=historyRace.waitForRequest(r=>r.url().includes('/trend.js'));
  await historyRace.locator('#secScores .sec-btn').click();await historyRequest;
  await historyRace.evaluate(()=>{location.hash='#dolder';});await historyRace.waitForFunction(()=>document.querySelector('#h1Sub').textContent.includes('2025/1/1'));
  await historyRace.waitForTimeout(400);assert.equal(await historyRace.locator('#overview .flags li').count(),0,'late history must not apply another session’s flags');
  await historyRace.evaluate(()=>{location.hash='#dnew-small';});await historyRace.waitForSelector('#overview .flags li');
  assert.match(await historyRace.locator('#overview .flags').textContent(),/改善：總分 6 → 7/);assert.equal(historyRequests.length,1);await historyRace.close();
  const race=await browser.newPage(),raceErrors=[],pageMedia=[];race.on('pageerror',e=>raceErrors.push(e.message));race.on('request',r=>{if(r.resourceType()==='media'&&new URL(r.url()).pathname==='/index.html')pageMedia.push(r.url());});
  await race.goto(`http://127.0.0.1:${server.address().port}/index.html#dnew-large`);await race.waitForSelector('#strokes button[data-id]');
  const olderRequest=race.waitForRequest(r=>r.url().includes('/older/data.js'));
  await race.evaluate(()=>{location.hash='#dolder';});await olderRequest;
  assert.equal(await race.locator('main').isVisible(),false,'pending session hides the previous player');
  assert(await race.evaluate(()=>[...document.querySelectorAll('video')].every(v=>v.paused)));
  await race.keyboard.press('ArrowDown');await race.keyboard.press('n');
  await race.evaluate(()=>{location.hash='#home';});await race.waitForSelector('#home');
  assert.equal(await race.locator('main').isVisible(),false);
  await race.evaluate(()=>{location.hash='#dnew-small';});
  await race.waitForFunction(()=>document.querySelector('#h1Sub').textContent.includes('new-small'));
  await race.waitForTimeout(400);
  assert.match(await race.locator('#h1Sub').textContent(),/new-small/,'late data must not replace the latest requested session');
  assert.equal(await race.locator('#noteIn').inputValue(),'');assert.deepEqual(raceErrors,[]);assert.deepEqual(pageMedia,[],'navigation must never load the page as a video');await race.close();
  const goodIndex=records.map(([id,date,n])=>({id,date,n}));
  const badIndexes=[{},[],goodIndex.slice(1),goodIndex.map((d,i)=>i?d:{date:d.date,n:d.n}),goodIndex.map((d,i)=>i?d:{id:d.id,n:d.n}),goodIndex.map((d,i)=>i?d:{id:d.id,date:d.date}),goodIndex.map((d,i)=>i===1?goodIndex[0]:d),[...goodIndex].reverse(),goodIndex.map((d,i)=>i?d:{...d,n:'1'})];
  for(const index of badIndexes){
   manifest();fs.appendFileSync(path.join(root,'sessions','manifest.js'),`window.SESSION_INDEX=${JSON.stringify(index)};`);
   f=await open('');await f.page.waitForSelector('#strokes button[data-id]');
   assert.equal(new URL(f.page.url()).hash,'#dnew-tie','invalid index must fall back to actual session dates/counts');
   assert.match(await f.page.getByRole('alert').textContent(),/索引/);assert.equal(f.requests.length,8);assert.ok(f.max()<=4);assert.deepEqual(f.errors,[]);await f.page.close();
  }
  manifest();fs.appendFileSync(path.join(root,'sessions','manifest.js'),'window.SESSION_IDS=[];window.SESSION_INDEX=[];');
  f=await open('');assert.match(await f.page.locator('main').textContent(),/還沒有分析好的練習/);assert.equal(f.requests.length,0);assert.equal(await f.page.getByRole('alert').count(),0);await f.page.close();
  manifest(true);f=await open('');await f.page.waitForSelector('#strokes button[data-id]');
  assert.equal(new URL(f.page.url()).hash,'#dnew-tie');assert.ok(f.max()<=4);assert.deepEqual(f.errors,[]);await f.page.close();
  console.log(`${engine.name()}: selection, deep links, partial views, isolated retry, malformed payloads, legacy and races passed`);
 }finally{await browser.close();}
}
}finally{
 await new Promise(resolve=>server.close(resolve));
 for(const id of fs.readdirSync(path.join(root,'sessions'))){
  const entry=path.join(root,'sessions',id);
  if(fs.statSync(entry).isDirectory()){for(const file of fs.readdirSync(entry))fs.unlinkSync(path.join(entry,file));fs.rmdirSync(entry);}
  else fs.unlinkSync(entry);
 }
 fs.rmdirSync(path.join(root,'sessions'));fs.unlinkSync(path.join(root,'index.html'));fs.rmdirSync(root);
}
