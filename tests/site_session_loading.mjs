// Public boundary: real file:// page, synthetic sessions only. No private footage.
import fs from 'node:fs';
import {createHash} from 'node:crypto';
import os from 'node:os';
import path from 'node:path';
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
const {chromium,webkit}=await import(pathToFileURL(process.env.PLAYWRIGHT_MODULE));
const root=fs.mkdtempSync(path.join(os.tmpdir(),'site-session-loading-'));
const count=Number(process.env.SITE_SESSION_COUNT||10000);
fs.mkdirSync(path.join(root,'sessions'));
fs.copyFileSync(new URL('../web/index.html',import.meta.url),path.join(root,'index.html'));
const index=[],catalog=[],versions={};
for(let i=0;i<count;i++){
 const id=`practice-${String(i).padStart(5,'0')}`,date=new Date(Date.UTC(2000,0,i+1)).toISOString().slice(0,10);
 versions[id]='synthetic';catalog.push({id,ver:'synthetic',label:id,camera:'側面',players:['me'],counts:{me:1},scores:{groups:[]}});
 index.push({id,date,n:1});fs.mkdirSync(path.join(root,'sessions',id));
 const strokes=[{id:0,video:'synthetic',src:'missing.mp4',n:60,frames:Array(60).fill(null),kind:'FH',drill:'rally',player:'me',clock:'0:01',contact:30,knee:120,prep:.5,size:[640,360],open_min:30,contact_h:.5}];
 const session={id,date,label:id,players:['me'],sub:'合成資料',camera:'側面',showOpen:true,findings:[],presets:[],strokes};
 fs.writeFileSync(path.join(root,'sessions',id,'data.js'),`(window.SESSIONS=window.SESSIONS||[]).push(${JSON.stringify(session)});`);
}
const catalogJson=JSON.stringify(catalog),catalogVersion=createHash('sha256').update(catalogJson).digest('hex');
fs.writeFileSync(path.join(root,'sessions','manifest.js'),`window.SESSION_IDS=${JSON.stringify(index.map(d=>d.id))};window.SESSION_INDEX=${JSON.stringify(index)};window.SESSION_VER=${JSON.stringify(versions)};window.SESSION_CATALOG_VER=${JSON.stringify(catalogVersion)};`);
fs.writeFileSync(path.join(root,'sessions','catalog.js'),`window.SESSION_CATALOG=${JSON.stringify({version:catalogVersion,json:catalogJson})};`);
const history=index.map(d=>({session:d.id,date:d.date,camera:'側面',knee_src:'knee',score_version:10,items:{total:7,form:7,consistency:7,knee:7,prep:7,contact_h:7},uncertainty:{total:{ci:[6,8]},form:{ci:[6,8]},consistency:{ci:[6,8]}},form_n:2,form_metrics:['knee','prep'],score_set:[['knee','prep'],['prep']],comparable:true}));
fs.writeFileSync(path.join(root,'sessions','trend.js'),`window.TREND=${JSON.stringify([{player:'me',kind:'FH',history,flags:[]}])};`);
try{
for(const engine of [chromium,webkit]){
 const browser=await engine.launch(),page=await browser.newPage(),requests=[],trendRequests=[],catalogRequests=[],errors=[];
 page.on('request',r=>{if(/\/data\.js\?/.test(r.url()))requests.push(r.url());if(/\/trend\.js\?/.test(r.url()))trendRequests.push(r.url());if(/\/catalog\.js\?/.test(r.url()))catalogRequests.push(r.url());});page.on('pageerror',e=>errors.push(e.message));
 try{
  const started=performance.now();await page.goto(pathToFileURL(path.join(root,'index.html')).href+'?offline=1');
  await page.waitForFunction(()=>document.querySelector('#strokes button[data-id]'));
  const firstStrokeMs=Math.round(performance.now()-started);
  assert.equal(catalogRequests.length,0,'A single session does not download the directory');
  assert.equal(trendRequests.length,0,'A single session must not download the entire score history');
  assert.equal(requests.length,1,'Opening latest must read exactly one session, even at 10000 sessions');
  assert.equal(await page.locator('#h1Sub').textContent(),` · ${index.at(-1).date.replace(/-0?/g,'/')}`);
  assert.ok(await page.locator('*').count()<2000,'Hidden global views must not build 10000-session DOM');
  await page.waitForTimeout(250);assert.equal(requests.length,1,'No background loading after the first stroke');
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({engine:engine.name(),sessions:count,requests:requests.length,trendRequests:trendRequests.length,trendBytes:fs.statSync(path.join(root,'sessions','trend.js')).size,firstStrokeMs,nodes:await page.locator('*').count()}));
  await page.locator('#secDays .sec-btn').click();
  await page.waitForFunction(n=>document.querySelectorAll('#secDays a[data-day]').length===n,count,{timeout:120000});
  assert.equal(requests.length,1,'The session directory must not load all strokes');assert.equal(catalogRequests.length,1);
  const directoryScans=await page.evaluate(()=>{
   let scans=0;
   const values=Object.values;
   Object.values=value=>{if(value===DAYS) scans++;return values(value);};
   try{ drawDays(); }finally{ Object.values=values; }
   return scans;
  });
  assert.ok(directoryScans<=1,'Rendering the directory must not repeatedly scan the session list');
  await page.evaluate(id=>location.hash='#d'+id,index[0].id);
  await page.waitForFunction(id=>DAY===id&&!routePending,index[0].id);
  assert.equal(requests.length,2,'Selecting a directory entry loads only that session');
  await page.locator('#secCompare .sec-btn').click();
  await page.waitForFunction(n=>document.querySelectorAll('#selA option').length===n,count,{timeout:120000});
  assert.equal(trendRequests.length,0,'Comparison does not need aggregate score history');
  assert.equal(requests.length,count,'Every session remains available when requested');assert.equal(catalogRequests.length,1,'Directory data is reused');
  assert.deepEqual(errors,[]);
  console.log(`${engine.name()}: all ${count} sessions available in comparison`);
 }finally{await browser.close();}
}
}finally{
 for(const id of fs.readdirSync(path.join(root,'sessions'))){
  const entry=path.join(root,'sessions',id);
  if(fs.statSync(entry).isDirectory()){for(const file of fs.readdirSync(entry))fs.unlinkSync(path.join(entry,file));fs.rmdirSync(entry);}
  else fs.unlinkSync(entry);
 }
 fs.rmdirSync(path.join(root,'sessions'));fs.unlinkSync(path.join(root,'index.html'));fs.rmdirSync(root);
}
