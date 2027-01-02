// Browser regression with synthetic fixtures only, never current warnings.
const {chromium}=require('playwright');
const http=require('node:http');
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const html=fs.readFileSync(path.join(__dirname,'..','index.html'));
(async()=>{
  const now=new Date().toISOString();
  const entry=(id,category,title,summary='',author='模擬発表元',updated=now)=>({id,category,title,summary,author,updated,url:''});
  const entries=[
    entry('city','気象','模擬：名古屋市'),
    entry('wide','気象','模擬：尾張東部'),
    entry('other','気象','模擬：豊田市'),
    entry('office','気象','模擬：豊田市（発表元のみ一致）','','名古屋地方気象台'),
    entry('epicenter','地震・火山','模擬：愛知県東部を震源'),
    entry('observation','地震・火山','模擬：愛知県東部を震源、観測点あり','観測点：名古屋千種区日和町'),
    entry('west','地震・火山','模擬：愛知県西部'),
    entry('wrong','地震・火山','模擬：尾張東部'),
    entry('width','気象','模擬：ＡＢＣ','','模擬発表元','2026-11-08T12:00:00')
  ];
  const fixture={retrieved:now,sources:[
    {name:'気象',ok:true,updated:now,checked:now,freshness:'recent'},
    {name:'地震・火山',ok:true,updated:now,checked:now,freshness:'recent'}
  ],entries};
  const server=http.createServer((req,res)=>{
    if(req.url==='/'){res.setHeader('Content-Type','text/html; charset=utf-8');res.end(html);}
    else if(req.url==='/api/feed'){res.setHeader('Content-Type','application/json');res.end(JSON.stringify(fixture));}
    else{res.statusCode=404;res.end();}
  });
  await new Promise(r=>server.listen(0,'127.0.0.1',r));
  let browser;
  try{
    browser=await chromium.launch(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{});
    const origin='http://127.0.0.1:'+server.address().port;
    const context=await browser.newContext({viewport:{width:390,height:844},serviceWorkers:'block'});
    const unexpected=[];
    await context.route('**/*',route=>{
      if(new URL(route.request().url()).origin===origin)return route.continue();
      unexpected.push(route.request().url());return route.abort();
    });
    const page=await context.newPage();
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.goto(origin);
    await page.locator('#count').getByText('表示 9 件（取得したフィード内）').waitFor();
    const cards=page.locator('#results article');
    const check=cards.filter({hasText:'模擬：愛知県東部を震源、観測点あり'});
    await check.getByText(/詳細未確認/).waitFor();
    assert.equal(await check.getByRole('link',{name:'気象庁の地震情報で確認'}).getAttribute('href'),'https://www.jma.go.jp/bosai/map.html#contents=earthquake_map');
    assert.equal(await cards.filter({hasText:'模擬：名古屋市'}).getByText(/詳細未確認/).count(),0);
    assert.match(await cards.filter({hasText:'ＡＢＣ'}).innerText(),/時刻不明/);
    await page.locator('#region').selectOption('nagoya');
    assert.equal(await cards.count(),5);
    assert.match(await cards.filter({hasText:'模擬：名古屋市'}).innerText(),/対象地域は未確認/);
    assert.match(await cards.filter({hasText:'模擬：尾張東部'}).innerText(),/広域の文字記載/);
    assert.match(await cards.filter({hasText:'発表元のみ一致'}).innerText(),/名古屋市への発表とは限りません/);
    assert.match(await cards.filter({hasText:'観測点あり'}).innerText(),/名古屋千種区日和町/);
    assert.equal(await cards.filter({has:page.getByRole('heading',{name:'模擬：豊田市',exact:true})}).count(),0);
    assert.equal(await cards.filter({has:page.getByRole('heading',{name:'模擬：愛知県東部を震源',exact:true})}).count(),0);
    await page.locator('#category').selectOption('地震・火山');
    assert.equal(await cards.count(),2);
    assert.equal(await cards.filter({hasText:'尾張東部'}).count(),0);
    await page.locator('#query').fill('該当なし');
    assert.match(await page.locator('#results').innerText(),/安全や警報なしを意味するものではありません/);
    await page.locator('#category').selectOption('');
    await page.locator('#region').selectOption('');
    await page.locator('#query').fill('abc');
    assert.equal(await cards.count(),1);
    assert.match(await cards.first().innerText(),/ＡＢＣ/);
    assert.equal(await page.getByRole('link',{name:'名古屋市防災ポータル'}).getAttribute('href'),'https://www.city.nagoya.jp/bousaiportal/index.html');
    assert.equal(await page.getByRole('link',{name:'愛知県災害関連情報'}).getAttribute('href'),'https://www.pref.aichi.jp/site/aichisaigai-portal/');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await page.setViewportSize({width:1280,height:900});
    await page.locator('#query').fill('');
    await page.locator('#region').selectOption('nagoya');
    assert.equal(await cards.count(),5);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    fixture.sources[1]={name:'地震・火山',ok:false,checked:now,freshness:'unknown'};
    fixture.entries=entries.filter(e=>e.category==='気象');
    await page.locator('#refresh').click();
    await page.locator('#status').getByText('取得失敗',{exact:false}).waitFor();
    assert.equal(await cards.count(),3);
    assert.match(await page.locator('#status').innerText(),/不完全/);
    assert.deepEqual(errors,[]);
    assert.deepEqual(unexpected,[]);
    console.log('Browser: Nagoya text matches, wider area, issuer only, unrelated, category, NFKC, empty warning, official links, failure, mobile/desktop and strict dates PASS');
  }finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1});
