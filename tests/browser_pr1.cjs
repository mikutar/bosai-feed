const { chromium } = require('playwright');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'));
const iso = t => new Date(t).toISOString();
(async () => {
  let fixture, failHttp = false;
  const server = http.createServer((req, res) => {
    if (req.url === '/') {
      res.setHeader('Content-Type', 'text/html; charset=utf-8');
      return res.end(html);
    }
    if (req.url === '/api/feed') {
      res.statusCode = failHttp ? 503 : 200;
      res.setHeader('Content-Type', 'application/json');
      return res.end(JSON.stringify(fixture));
    }
    res.statusCode = 404; res.end();
  });
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  let browser;
  try {
    browser = await chromium.launch();
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    const now = Date.now();
    const good = {name:'気象',ok:true,updated:iso(now-10000),freshness:'recent'};
    const other = {...good,name:'地震・火山'};
    const failed = {name:'地震・火山',ok:false,freshness:'unknown'};
    const entry = {category:'気象',title:'テスト専用・名古屋市（実際の警報ではない）',summary:'模擬情報',author:'テスト',updated:iso(now),url:''};
    const make = (sources, entries=[], retrieved=iso(now)) => ({sources, entries, retrieved});
    const status = page.locator('#status');
    const results = page.locator('#results');
    const wait = s => page.waitForFunction(s => document.querySelector('#status').textContent.includes(s),s);
    const refresh = async (f, match) => {
      fixture=f;
      const response=page.waitForResponse(r=>r.url().endsWith('/api/feed'));
      await page.locator('#refresh').click();
      await response;
      await page.waitForFunction(() => !/取得中…|更新中/.test(document.querySelector('#status').textContent));
      await wait(match);
    };
    fixture=make([good,failed],[entry]);
    await page.goto('http://127.0.0.1:'+server.address().port);
    await wait('取得失敗');
    assert.match(await status.innerText(),/古い、または不完全/);
    assert.match(await results.innerText(),/名古屋市/);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await page.locator('#query').fill('存在しない模擬地名');
    assert.match(await results.innerText(),/安全や警報なしを意味するものではありません/);
    await page.locator('#query').clear();
    await refresh(make([{...good,updated:iso(now-360000),freshness:'stale'}, {...other,updated:'invalid',freshness:'unknown'}]),'時刻不明');
    assert.match(await status.innerText(),/古い、または不完全/);
    assert.match(await results.innerText(),/安全や警報なしを意味するものではありません/);
    await refresh(make([{...failed,name:'気象'},failed]),'取得失敗');
    await page.waitForFunction(()=>document.querySelector('#status').textContent.match(/取得失敗/g)?.length===2);
    await refresh(make([good,other],[],iso(now-180000)),'古い、または不完全');
    await page.waitForFunction(()=>!document.querySelector('#status').textContent.includes('取得失敗'));
    await refresh(make([good,other],[],iso(now+180000)),'古い、または不完全');
    failHttp=true;
    await refresh(fixture,'取得に失敗しました');
    assert.equal(await results.innerText(),'');
    failHttp=false;
    await refresh(make([good,other]),'フィード更新');
    await page.waitForFunction(()=>!document.querySelector('#status').textContent.includes('不完全'));
    assert.match(await results.innerText(),/安全や警報なしを意味するものではありません/);
    await page.setViewportSize({width:1280,height:800});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    assert.deepEqual(errors,[]);
    console.log('PASS: actual Chromium; partial/both source failures, invalid/stale feed times, stale/future retrieval, HTTP failure/recovery, empty/search, mobile/desktop width, no JS errors');
  } finally {
    if(browser) await browser.close();
    await new Promise(r=>server.close(r));
  }
})().catch(e=>{console.error(e);process.exitCode=1});
