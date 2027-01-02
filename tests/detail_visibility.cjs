// Offline UI safety baseline: until detail expiry is wired, never render an inferred number.
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
class E {constructor(){this.children=[];this.value='';this.t=''} set textContent(x){this.t=x;this.children=[]} get textContent(){return this.t+this.children.map(x=>x.textContent).join(' ')} append(...x){this.children.push(...x)} prepend(x){this.children.unshift(x)} replaceChildren(){this.children=[];this.t=''} addEventListener(){}}
const els={},events={},doc={hidden:false,querySelector:k=>els[k]??=new E(),createElement:()=>new E(),addEventListener:(k,f)=>events[k]=f};
let now=Date.UTC(2026,11,1),calls=0;
class D extends Date {static now(){return now}}
const time=new Date(now).toISOString(),entry={category:'地震・火山',title:'訓練 地震',observation_detail:{state:'not_fetched',expires_at:null},summary:'発表時の震度4',updated:time,url:'',author:'訓練'};
const fixture={sources:[],entries:[entry,{...entry,category:'気象',title:'訓練 気象',summary:'別カード'}]};
const ctx={document:doc,Date:D,Intl,AbortController,setInterval(){},setTimeout(){},clearTimeout(){},fetch:async()=>++calls===1?{ok:true,json:async()=>fixture}:new Promise(()=>{})};
vm.runInNewContext(fs.readFileSync(require.resolve('../index.html'),'utf8').split('<script>')[1].split('</script>')[0],ctx);
setImmediate(()=>{
 const check=()=>{const [quake,weather]=els['#results'].children;assert.match(quake.textContent,/発表時の概要（現在の観測値ではありません）：発表時の震度4/);const detail=quake.children.find(e=>e.textContent.includes('詳細未確認'));assert.ok(detail);assert.match(detail.textContent,/詳細電文は取得していません/);assert.doesNotMatch(detail.textContent,/震度4/);assert.equal(detail.children[0].href,'https://www.jma.go.jp/bosai/map.html#contents=earthquake_map');assert.doesNotMatch(weather.textContent,/詳細未確認/);return weather};
 now+=119000;const before=check();doc.hidden=true;events.visibilitychange();now+=2000;doc.hidden=false;events.visibilitychange();assert.equal(calls,2);assert.equal(check(),before);console.log('PASS: historical excerpt only on resumed tab while refresh pending');
});
