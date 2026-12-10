// Playwright optional browser regression; no live disaster data is used.
const {chromium}=require('playwright');
const http=require('http');
const fs=require('fs');
const path=require('path');
const assert=require('node:assert/strict');
const html=fs.readFileSync(path.join(__dirname,'..','index.html'));
(async()=>{
 let fixture;
 const server=http.createServer((req,res)=>{
   if(req.url==='/'){res.setHeader('Content-Type','text/html; charset=utf-8');res.end(html);}
   else if(req.url==='/api/feed'){res.setHeader('Content-Type','application/json');res.end(JSON.stringify(fixture));}
   else {res.statusCode=404;res.end();}
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 let browser;
 try{
 browser=await chromium.launch({...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{})});
 const page=await browser.newPage({viewport:{width:390,height:844}});
 const now=Date.now(), iso=ms=>new Date(ms).toISOString();
 const good={name:'気象',ok:true,updated:iso(now-10000),checked:iso(now),freshness:'recent'};
 const failed={name:'地震・火山',ok:false,checked:iso(now),freshness:'unknown'};
 fixture={retrieved:iso(now),sources:[good,failed],entries:[]};
 const url='http://127.0.0.1:'+server.address().port;
 await page.goto(url);
 await page.locator('#status').getByText('情報が古い、または不完全',{exact:false}).waitFor();
 assert.match(await page.locator('#status').innerText(),/取得失敗/);
 assert.match(await page.locator('#status').innerText(),/確認時刻/);
 assert.match(await page.locator('#results').innerText(),/安全や警報なしを意味するものではありません/);
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
 fixture={retrieved:iso(now),sources:[{...good,checked:iso(now-180000)},{...good,name:'地震・火山',updated:'invalid',freshness:'unknown'}],entries:[]};
 await page.locator('#refresh').click();
 await page.locator('#status').getByText('配信停止とは限りません',{exact:false}).waitFor();
 assert.match(await page.locator('#status').innerText(),/確認時刻.*古い/);
 fixture={retrieved:iso(now),sources:[failed,{...failed,name:'気象'}],entries:[]};
 await page.locator('#refresh').click();
 await page.waitForFunction(()=>document.querySelector('#status').textContent.match(/取得失敗/g)?.length===2);
 fixture={retrieved:iso(now),sources:[good,{...good,name:'地震・火山'}],entries:[]};
 await page.locator('#refresh').click();
 await page.waitForFunction(()=>!document.querySelector('#status').textContent.includes('不完全'));
 assert.match(await page.locator('#results').innerText(),/安全や警報なしを意味するものではありません/);
 console.log('Browser: partial failure, per-source times, stale/invalid, both failed, recovery, empty list, mobile width PASS');
 } finally {if(browser)await browser.close();await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1});
