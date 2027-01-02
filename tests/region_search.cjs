// Synthetic text examples only. No alert coverage is inferred from these tests.
const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const path=require('path');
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
const html=fs.readFileSync(path.join(__dirname,'..','index.html'),'utf8');
const script=html.split('<script>')[1].split('</script>')[0].split('query.addEventListener')[0];
const ctx=vm.createContext({document,Date,Intl,Number});
vm.runInContext(script,ctx);
const entry=(category,title,summary='',author='テスト発表元')=>({category,title,summary,author,updated:'2026-11-08T01:04:00+09:00',url:''});
const exact=entry('気象','テスト：名古屋市');
const wide=entry('気象','テスト：尾張東部');
const unrelated=entry('気象','テスト：豊田市');
const office=entry('気象','テスト：豊田市（発表元のみ一致）','','名古屋地方気象台');
const east=entry('地震・火山','テスト：愛知県東部を震源とする地震');
const observed=entry('地震・火山','テスト：愛知県東部を震源とする地震','観測点：名古屋千種区日和町（模擬）');
const quakeWest=entry('地震・火山','テスト：愛知県西部');
const wrongCategory=entry('地震・火山','テスト：尾張東部');
const ascii=entry('気象','テスト：ＡＢＣ');
ctx.fixture={entries:[exact,wide,unrelated,office,east,observed,quakeWest,wrongCategory,ascii]};
const show=()=>{vm.runInContext('data=fixture;render()',ctx);return el['#results'].textContent;};
el['#region'].value='nagoya';
let s=show();
assert.match(s,/名古屋の文字記載（対象地域は未確認）/);
assert.match(s,/広域の文字記載：尾張東部/);
assert.match(s,/広域の文字記載：愛知県西部/);
assert.match(s,/発表元の文字記載のみ/);
assert.match(s,/名古屋千種区日和町/);
const observedCard=el['#results'].children.find(c=>c.textContent.includes('日和町'));
assert.match(observedCard.textContent,/発表時の概要（現在の観測値ではありません）：/);
assert.match(observedCard.textContent,/詳細未確認/);
assert.equal(observedCard.children.flatMap(c=>c.children).find(c=>c.textContent==='気象庁の地震情報で確認').href,'https://www.jma.go.jp/bosai/map.html#contents=earthquake_map');
assert.ok(!el['#results'].children.find(c=>c.textContent.includes('尾張東部')).textContent.includes('詳細未確認'));
assert.equal(el['#count'].textContent,'表示 5 件（取得したフィード内）');
el['#query'].value='存在しない文字';
assert.match(show(),/安全や警報なしを意味するものではありません/);
el['#query'].value='';
el['#category'].value='地震・火山';
assert.equal(show().includes('尾張東部'),false);
assert.equal(el['#count'].textContent,'表示 2 件（取得したフィード内）');
el['#category'].value='';
el['#region'].value='';
el['#query'].value='abc';
assert.match(show(),/ＡＢＣ/);
assert.equal(el['#count'].textContent,'表示 1 件（取得したフィード内）');
console.log('PASS: exact text, labeled broader context, office-only, unrelated, distant epicenter/local observation, category separation, NFKC, empty warning');
