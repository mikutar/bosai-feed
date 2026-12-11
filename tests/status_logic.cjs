const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const path=require('path');
const html=fs.readFileSync(path.join(__dirname,'..','index.html'),'utf8');
class Element {
 constructor(){this.children=[];this.value='';this._text='';}
 set textContent(v){this._text=v;this.children=[];}
 get textContent(){return this._text+this.children.map(c=>c.textContent).join('\n');}
 append(...c){this.children.push(...c);}
 prepend(...c){this.children.unshift(...c);}
 replaceChildren(){this.children=[];this._text='';}
 addEventListener(){}
}
const el=Object.fromEntries(['status','results','query','category','region','count','refresh'].map(x=>['#'+x,new Element()]));
const document={querySelector:s=>el[s],createElement:()=>new Element(),addEventListener(){}};
const script=html.split('<script>')[1].split('</script>')[0].split('query.addEventListener')[0];
// Run rendering functions in a simulated DOM; no network or live alerts.
const ctx=vm.createContext({document,Date,Intl,Number});
vm.runInContext(script,ctx);
const now=Date.now(),iso=ms=>new Date(ms).toISOString();
const good={name:'気象',ok:true,updated:iso(now-1000),checked:iso(now),freshness:'recent'};
const bad={name:'地震・火山',ok:false,checked:iso(now),freshness:'unknown'};
function show(sources,retrieved=iso(now)){
 ctx.fixture={sources,retrieved,entries:[]};
 vm.runInContext('data=fixture;renderStatus();render()',ctx);
 return el['#status'].textContent;
}
assert.match(show([good,bad]),/取得失敗/);
assert.match(el['#results'].textContent,/安全や警報なしを意味するものではありません/);
assert.match(show([{...good,checked:iso(now-180000)},bad]),/確認時刻.*古い/);
assert.match(show([{...good,checked:'2026-12-08T12:30:00'},bad]),/確認時刻 時刻不明/);
assert.match(show([{...good,updated:'invalid',freshness:'unknown'}]),/配信停止とは限りません/);
assert.match(show([good]),/地震・火山　取得状況が不明/);
assert.match(show([good],iso(now-180000)),/不完全/);
assert.match(show([good],iso(now+120000)),/不完全/);
assert.equal(show([good,{...good,name:'地震・火山'}]).includes('不完全'),false);
console.log('Simulated DOM: partial failure, old/invalid check time, missing feed time, batch age, clock skew, recovery, empty results PASS');
