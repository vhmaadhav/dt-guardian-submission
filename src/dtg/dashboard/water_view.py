"""Self-contained interface for the validated trace and matched policy outcomes."""

from string import Template


def page(**values):
    return Template(_HTML).substitute(css=_CSS, js=_JS, **values)


_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';
script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>DT Guardian · Water replay / पानी की बारी</title><style>$css</style></head>
<body><header><div class="wrap row">
<div class="brand"><svg width="30" height="34" viewBox="0 0 30 34" aria-hidden="true">
<path d="M15 2C12 7 3 15 3 21a12 12 0 0 0 24 0C27 15 18 7 15 2Z" fill="#65efc8"/>
<path d="M4 21h7l3-6 3 11 2-5h8" fill="none" stroke="#082f39" stroke-width="2"/>
</svg> DT Guardian</div>
<nav>
<a href="#replay" data-hi="दिन का विवरण">Day replay</a>
<a href="#compare" data-hi="सभी सप्ताह">All weeks</a>
<a href="#review" data-hi="संचालक">Operator desk</a>
</nav>
<div class="lang"><button id="en" lang="en">EN</button><button id="hi" lang="hi">हिन्दी</button></div>
</div></header>
<noscript>Enable JavaScript for this offline replay. ऑफलाइन अभ्यास के लिए जावास्क्रिप्ट चालू करें।</noscript>
<main class="wrap">
<div class="toolbar row">
<div><div class="tag" data-hi="ऑफलाइन सिमुलेशन   /   लखनऊ">Offline simulation &nbsp; / &nbsp; Lucknow</div>
<h1 id="title"></h1></div>
<div id="pickers">
<label><span data-hi="दिन · भारतीय समय">Day · IST</span><select id="day">$dates</select></label>
<label><span data-hi="पंप नियम">Pump policy</span><select id="arm">$options</select></label>
</div></div>
<div class="scope" id="scope"></div>
<section data-view="replay">
<div class="stage">
<div class="balance" id="balance"></div>
<div class="visual">
<div class="history">
<div class="row"><h2 data-hi="चार टंकियों में कुल पानी">Water in all four tanks</h2>
<small data-hi="◆ पानी की बारी">◆ Collection</small></div>
<div class="plot">
<div class="levels"><span id="max"></span><span id="half"></span><span>0</span></div>
<div class="graph"><svg viewBox="0 0 960 120" preserveAspectRatio="none" aria-hidden="true">
<defs><linearGradient id="fill" x2="0" y2="1">
<stop stop-color="#60eec6" stop-opacity=".42"/><stop offset="1" stop-color="#60eec6" stop-opacity=".05"/>
</linearGradient></defs>
<path id="area" fill="url(#fill)"/><path id="line" fill="none" stroke="#65efc8"
stroke-width="2.5" vector-effect="non-scaling-stroke"/></svg>
<div id="draws"></div><div id="cursor"></div>
<input type="range" min="0" max="96" value="36" step="1" id="clock" aria-label="Time · समय">
<div class="axis" aria-hidden="true">
<span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
</div></div>
<div class="playback">
<button id="play"></button><span data-hi="ग्राफ़ पर समय चुनें · हर 15 मिनट">
Drag to explore · 15 min steps</span>
</div></div>
<div class="snapshot"><div class="row">
<b id="time"></b><small id="now"></small></div>
<div id="tanks"></div>
<div id="state"></div></div></div></div>
<p id="insight" class="note"></p>
<div class="panel">
<div class="row"><h2 data-hi="गली के अनुसार समय">Lane schedule</h2>
<small data-hi="▬ पंप चालू   ◆ पानी की बारी">▬ Pump on &nbsp; ◆ Collection</small></div>
$tables
<p data-hi="h = पूरे प्रवाह पर पंप चलने के घंटे। पहले पानी लिया जाता है, फिर पंप चलता है। हर टंकी का लक्ष्य शुरुआती स्तर है।">
One h is one hour at full pump flow. Collections precede pumping. Refill is measured against opening stock
in each tank.</p>
<a class="next" href="#review" data-hi="संचालक की सूची खोलें →">Inspect operator exceptions →</a></div>
</section>
<section data-view="compare" hidden>
<div class="filters"><div class="presets">
<button id="reset" data-hi="सभी मामले">All cases</button>
<button id="only-win" data-hi="मीटर का एकमात्र लाभ">Only meter gain</button>
<button id="without-four" data-hi="सप्ताह 4 हटाएँ">Exclude week 4</button></div>
<label><span data-hi="सप्ताह">Week</span><select id="week"></select></label>
<label><span data-hi="टंकी">Tank</span><select id="profile"></select></label>
<label><span data-hi="आयात सीमा">Import cap</span><select id="cap"></select></label>
</div>
<div class="panel" id="results" aria-live="polite">
<h2 id="subset"></h2>
<div id="comparison" role="table" aria-labelledby="subset"></div>
<p id="difference"></p>
</div>
<div id="verdict" class="panel" hidden></div>
<div class="panel">
<h2 data-hi="तुलना कैसे पढ़ें">Reading the comparison</h2>
<p data-hi="हर बारी पर पानी कम पड़ना एक चूक है। सप्ताह के अंत में किसी एक टंकी में
शुरुआती स्तर से कम पानी हो तो मामला गिना जाता है। दोनों में कम बेहतर है।">
Any short delivery counts as a miss. A case ends short if any tank finishes the week below its opening
level. Both bars use the full range for the selection. Full study scale · missed / $total collections.</p>
<p data-hi="टाइमर सुबह 9 बजे से पंप चलाने देता है। टंकी नियम पानी निकलने या स्तर कम होने पर पंप माँगता है।
मीटर भार देखकर अनुरोध सीमित करता है। सभी पर बिजली की एक ही सुरक्षा सीमा लागू है।">
The timer allows pumping from 09:00. The tank rule requests a refill after a draw or at low water.
The meter also limits starts using measured load. All share the same electrical interlock.</p>
<p data-hi="E पिछले दिन की माँग को आज का अनुमान मानता है। E* में भार मॉडल की भविष्यवाणी इस्तेमाल की जाती है।">
E uses the previous day’s demand as its forecast. E* substitutes a load model for that forecast.</p>
<p data-hi="भंडार की कमी हर टंकी को शुरुआती स्तर तक भरने के लिए ज़रूरी समय का योग है। एक टंकी का अतिरिक्त पानी
दूसरी की कमी पूरी नहीं करता।">
The refill gap adds up the hours needed to bring each tank back to opening stock.
Surplus in one lane cannot offset a shortage in another.</p>
<p data-hi="एक ही मौसम वाले सप्ताह अलग टंकी और सीमा के साथ दोहराए गए। हर सप्ताह
पानी फिर शुरुआती स्तर से गिना जाता है। ये स्वतंत्र मैदानी परीक्षण नहीं हैं।">
The same weather weeks recur under different assumptions. Inventory resets each week.
These simulations cannot establish field performance or long-term reserves.</p></div>
</section>
<section data-view="review" hidden>
<div class="panel desk">
<h2 data-hi="अभ्यास · केवल इसी टैब में">Rehearsal · This tab only</h2>
<p data-hi="निवासी समीक्षा माँग सकते हैं। केवल संचालक साझा पंप को रोक सकता है।
कोई संदेश नहीं भेजा जाता, कोई पंप नहीं चलता। पेज फिर खोलने पर नोट मिट जाते हैं।">
Residents can request review. Only the water operator can veto a shared pump.
No messages or commands leave this page. Recorded deliveries stay unchanged. Refresh to clear notes.</p>
<div class="steps">
<div><h3 data-hi="01  निवासी का अनुरोध">01 &nbsp; Resident request</h3>
<label><span data-hi="गली">Lane</span><select id="lane">
<option>1</option><option>2</option><option>3</option><option>4</option></select></label>
<button id="request" data-hi="SMS अनुरोध दर्ज करें">Log simulated SMS</button></div>
<div><h3 data-hi="02  संचालक का निर्णय">02 &nbsp; Operator response</h3>
<label><span data-hi="निर्णय">Decision</span><select id="decision">
<option value="keep" data-hi="समय वही रखें">Keep schedule</option>
<option value="veto" data-hi="अगला बदलाव रोकें">Veto next shift</option></select></label>
<button id="resolve" disabled data-hi="निर्णय दर्ज करें">Log decision</button></div></div>
<p id="pending"></p>
<ol id="log" aria-live="polite"></ol></div>
<div class="panel"><h2 data-hi="दर्ज अपवाद">Recorded exceptions</h2>
<p data-hi="हर पंप अंतराल 15 मिनट का है। समय की कमी का मतलब पानी की कमी नहीं है। घरों की बिजली नहीं काटी जाती।">
Each pump interval is 15 minutes. Stored water can cover a runtime gap.
The controller cannot shed household loads.</p>
$alerts</div>
</section>
<footer><span data-hi="कृत्रिम माँग, टंकियाँ और कटौती · बैटरी नहीं · कोई लाइव नियंत्रण नहीं">
Synthetic demand, tanks and outages · No battery or live controls</span>
<div>Open-Meteo.com (CC BY 4.0) · decision_log.jsonl · pairs.csv · $digest</div></footer>
<div id="current" class="sr" aria-live="polite"></div>
</main>
<script type="application/json" id="data">$payload</script><script>$js</script></body></html>"""

_JS = r"""
'use strict';
const $ = id => document.getElementById(id);
const all = selector => document.querySelectorAll(selector);
const data = JSON.parse($('data').textContent);
let hi = false, view, day, timer;
const t = (en, hindi) => hi ? hindi : en;
const sum = a => a.reduce((x,y) => x+y,0);
const count = n => n.toLocaleString('en-US');
const time = step => [Math.floor(step / 4), step % 4 * 15].map(n => String(n).padStart(2,'0')).join(':');
const policy = arm => data.names[arm].split(' · ')[+hi];
const tank = profile => profile === 'short' ? t('Short','छोटी') : t('Buffered','बड़ी');
const percent = cap => cap === 'unlimited' ? t('Uncapped','बिना सीमा') : Math.round(100*cap)+'%';
const set = (id,text) => $(id).textContent=text;
const pressed = (id,state) => $(id).setAttribute('aria-pressed',state);
for (const el of all('[data-hi]')) el.dataset.en = el.textContent;
function language(value){
  hi=value;
  document.documentElement.lang = hi?'hi':'en';
  for(const el of all('[data-hi]')) el.textContent=hi?el.dataset.hi:el.dataset.en;
  pressed('en',!hi);
  pressed('hi',hi);
  filters();
  render();
}
$('hi').onclick=()=>language(true);
$('en').onclick=()=>language(false);

function historyPlot(){
  const max = data.capacity*4;
  const y = n => 120-120*n/max;
  set('max',max+' h'); set('half',max/2);
  let path='M0 '+y(sum(day.stock[0]));
  let marks='';
  for(let i=0;i<96;i++){
    const start = sum(day.stock[i]);
    if(day.due[i].length){
      path+=' V'+y(start-day.due[i].length*data.size+day.short[i]);
      marks+='<i style="left:'+100*i/96+'%;top:'+y(start)/1.2+'%"></i>';
    }
    path+=' H'+10*(i+1)+' V'+y(sum(day.stock[i+1]));
  }
  $('line').setAttribute('d',path);
  $('area').setAttribute('d',path+' V120 H0 Z');
  $('draws').innerHTML=marks;
  snapshot();
}
function snapshot(){
  const step=+$('clock').value;
  const stock = day.stock[step];
  const stamp = time(step)+' IST';
  const due = day.due[step] || [];
  const on = day.on[step] || [];
  $('cursor').style.left=100*step/96+'%';
  set('time',stamp);
  set('now',sum(stock)+' / '+4*data.capacity+' h');
  const lane = t('Lane','गली');
  $('tanks').innerHTML=stock.map((v,i)=>
    '<div><b>'+v+' h</b><div class="tank"><i style="height:'+100*v/data.capacity+'%"></i></div>'+
    lane+' '+(i+1)+'</div>').join('');
  const message = step===96 ? t('End of day','दिन का अंत') :
    (due.length?lane+' '+(due[0]+1)+t(' draw next · ',' की बारी · '):'')+
    (on.length?t('Pumps on ','चालू पंप ')+on.map(x=>x+1).join(', '):t('Pumps off','पंप बंद'));
  set('state',message);
  $('clock').setAttribute('aria-valuetext',stamp+' · '+sum(stock)+' h · '+message);
}
function playback(){
  if(timer) clearInterval(timer);
  timer=null;
  set('play',t('▶  Play day','▶  दिन देखें'));
}
$('clock').oninput=()=>{playback();snapshot()};
$('play').onclick=()=>{
  if(timer) return playback();
  if(+$('clock').value===96) $('clock').value=0;
  set('play',t('Ⅱ  Pause','Ⅱ  रोकें'));
  timer=setInterval(()=>{
    $('clock').stepUp();
    snapshot();
    if(+$('clock').value===96) playback();
  },170);
};
function replay(){
  const opening=sum(day.stock[0]), closing=sum(day.stock[96]);
  const empty = closing===0;
  const spill=opening+day.pumped-day.delivered-closing;
  const met=day.windows-day.missed;
  set('title',t(met+' of '+day.windows+' collections met. '+
    (empty?'Tanks empty by midnight.':closing+' h left.'),
    day.windows+' में से '+met+' बार पूरा पानी मिला। '+(empty?'रात तक टंकियाँ खाली।':closing+' h बाकी।')));
  const metrics=[[t('Opening stock','शुरुआती पानी'),opening,''],
    [t('Pumped','पंप से भरा'),day.pumped,'+'],[t('Delivered','वितरण'),day.delivered,'−']];
  if(spill) metrics.push([t('Spilled','छलका'),spill,'−']);
  metrics.push([t('Closing stock','अंत में पानी'),closing,'=']);
  $('balance').innerHTML=metrics.map(([name,value,sign])=>
    '<div><i>'+sign+'</i><span>'+name+'</span><b>'+value+' h</b></div>').join('');
  set('insight',empty && !day.missed && opening>0 ?
    t('Opening stock supplied '+opening+' h of today’s water. The next day starts with empty tanks.',
      'आज '+opening+' h पानी शुरुआती भंडार से मिला। अगले दिन की शुरुआत खाली टंकियों से होगी।') :
    empty && !day.missed && day.pumped===16 ?
    t('Each pump ran the full 4 h allowed. Both draws took 2 h each, leaving no time to rebuild reserves.',
      'हर पंप पूरे 4 घंटे चला। दोनों बार 2-2 घंटे का पानी लगा। भंडार दोबारा भरने का समय नहीं बचा।') :
    t('A later refill cannot make up a missed collection.','बाद में टंकी भरने से छूटी बारी नहीं बदलती।'));
  historyPlot();
}
const cases=data.cases;
const unique=key=>[...new Set(cases.map(c=>c[key]))];
const gains=cases.filter(c=>c.policies.C && c.policies.D && c.policies.C[0]>c.policies.D[0]);
const win=gains.length===1?gains[0]:null;
function filters(){
  for(const key of ['week','profile','cap']){
    const selected=$(key).value;
    $(key).replaceChildren(new Option(t('All','सभी'),''));
    for(const v of unique(key)){
      $(key).add(new Option(key==='profile'?tank(v):key==='cap'?percent(v):v,v));
    }
    if(key==='week'&&win) $(key).add(new Option('− '+win.week,'exclude'));
    $(key).value=selected;
  }
  $('only-win').hidden=$('without-four').hidden=!win;
  if(win) set('without-four',t('Exclude week ','सप्ताह ')+win.week+t('',' हटाएँ'));
}
function preset(source){
  for(const k of ['week','profile','cap']) $(k).value=source[k]??'';
  compare();
}
$('reset').onclick=()=>preset({});
$('only-win').onclick=()=>preset(win);
$('without-four').onclick=()=>preset({week:'exclude'});
for(const k of ['week','profile','cap']) $(k).onchange=compare;
function compare(){
  const rows = cases.filter(c=>['week','profile','cap'].every(k=>{
    const value=$(k).value;
    return !value || (value==='exclude'?c.week!==win.week:String(c[k])===value);
  }));
  const n=rows.length;
  const full=n===cases.length;
  pressed('reset',full);
  pressed('only-win',n===1&&rows[0]===win);
  pressed('without-four',$('week').value==='exclude'&&!$('profile').value&&!$('cap').value);
  if(!n){
    set('subset',t('No matching cases','कोई मामला नहीं मिला'));
    set('comparison','');set('difference','');return;
  }
  const values={};
  for(const a of ['B','C','D','A','E','E_model']){
    if(!rows[0].policies[a]) continue;
    const v=rows.map(r=>r.policies[a]);
    values[a]=[sum(v.map(x=>x[0])),v.filter(x=>x[2]>1e-8).length,sum(v.map(x=>x[2]))];
  }
  const windows=sum(rows.map(r=>Object.values(r.policies)[0][1]));
  set('subset',n+t(n===1?' case · ':' cases · ',n===1?' मामला · ':' मामले · ')+
    count(windows)+t(' collections per policy',' बारी प्रति नियम'));
  const bar=(v,denom)=>'<div><b>'+count(v)+'</b><i style="--pct:'+100*v/denom+'%"></i></div>';
  $('comparison').innerHTML='<div class="pair headings" role="row"><span>'+t('Policy','नियम')+'</span><span>'+
    t('Missed collections','छूटी बारी')+'</span><span>'+t('Cases ending short','कम पानी वाले मामले')+
    '</span><span>'+t('Refill gap','भरना बाकी')+'</span></div>'+
    Object.entries(values).map(([a,[m,d,h]])=>
    '<div class="pair" role="row"><span><b>'+(a==='E_model'?'E*':a)+'</b> '+policy(a)+'</span>'+
    bar(m,windows)+bar(d,n)+'<span>'+h+' h</span></div>').join('');
  for(const row of all('#comparison .pair')){
    Array.from(row.children).forEach((cell,i)=>cell.setAttribute('role',
      row.classList.contains('headings')?'columnheader':(i===0?'rowheader':'cell')));
  }
  const {B,C,D}=values;
  set('difference',C&&D ?
    t('Misses prevented · ','बचाई गई बारी · ')+(B?'B → C  '+(B[0]-C[0])+'     /     ':'')+
    'C → D  '+(C[0]-D[0])+t('     ·     Bars show 0–100%.','     ·     पट्टियाँ 0–100% दिखाती हैं।'):'');
  const e=data.evidence;
  $('verdict').hidden=!e;
  if(e){
    const spread=new Set(cases.filter(c=>c.policies.C[0]).map(c=>c.week)).size;
    const interval=e.ci_pp.map(v=>v.toFixed(3)).join('–');
    const checks = [
      t('Weeks with tank misses','चूक वाले सप्ताह')+' · '+spread+t(' (min 6)',' (न्यूनतम 6)'),
      t('Miss reduction','चूक में कमी')+' · '+e.relative_pct.toFixed(2)+t('% (min 20%)','% (न्यूनतम 20%)'),
      t('95% paired interval','95% युग्मित अंतराल')+' · '+interval+' pp',
      t('Cases short with meter','मीटर में कमी वाले मामले')+' · '+e.terminal_failures[1]+
        t(' (target 0)',' (लक्ष्य 0)')
    ];
    $('verdict').innerHTML='<h2>'+t('Full study · Meter premium test',
        'पूरा अध्ययन · मीटर की अतिरिक्त लागत का परीक्षण')+
      (e.passed?t(' passed',' सफल'):t(' failed',' असफल'))+'</h2><p>'+
      t('The gain was ','लाभ ')+e.diff_pp.toFixed(3)+
      t(' percentage points (pp). At least 2 pp and an interval above zero were required.',
        ' प्रतिशत अंक (pp) था। कम से कम 2 pp और शून्य से ऊपर का अंतराल ज़रूरी था।')+
      '</p><div class="checks">'+checks.map(s=>'<div>'+s+'</div>').join('')+'</div>'+
      (e.passed?'':'<p>'+t('Compare local tank sensing with the timer in a read-only trial.',
        'टाइमर के साथ टंकी का स्तर मापें। केवल निरीक्षण करें।')+'</p>');
  }
}
const pending=new Set(), log=[];
const key=()=> $('day').selectedOptions[0].text+' · '+$('arm').value+' · '+$('lane').value;
function review(){
  const waiting=pending.has(key());
  $('request').disabled=waiting;
  $('resolve').disabled=$('decision').disabled=!waiting;
  set('pending',waiting?t('Waiting for the operator','संचालक के निर्णय की प्रतीक्षा'):
    t('No pending request for this day, policy and lane.','इस दिन, नियम और गली के लिए कोई अनुरोध बाकी नहीं है।'));
  $('log').replaceChildren();
  for(const [date,arm,lane,action] of log){
    const entry=document.createElement('li');
    entry.textContent=date+' · '+arm+' · '+t('Lane ','गली ')+lane+' · '+(action===null?
      t('Review requested','जाँच का अनुरोध'):t('Operator · ','संचालक · ')+$('decision').options[action].text);
    $('log').append(entry);
  }
}
function record(action){
  log.unshift([...key().split(' · '),action]);
  $('decision').selectedIndex=0;
  review();
}
function resetDecision(){
  $('decision').selectedIndex=0;
}
$('lane').onchange=()=>{resetDecision();review()};
$('request').onclick=()=>{pending.add(key());record(null)};
$('resolve').onclick=()=>{if(pending.delete(key()))record($('decision').selectedIndex)};
function render(){
  playback();
  view=['compare','review'].includes(location.hash.slice(1))?location.hash.slice(1):'replay';
  for(const el of all('[data-view]')) el.hidden=el.dataset.view!==view;
  for(const el of all('nav a')) el.setAttribute('aria-current',el.hash==='#'+view?'page':'false');
  const id=$('arm').value+'-'+$('day').value;
  day=data.trace[id];
  for(const el of all('[data-case]')) el.hidden=el.dataset.case!==id;
  $('pickers').hidden=view==='compare';
  set('scope',view==='compare'?
    unique('week').length+' '+t('weather weeks · Original solar profile · Synthetic cases · Lower is better',
      'मौसम के सप्ताह · मूल सौर उत्पादन · कृत्रिम मामले · कम बेहतर है'):
    t('Week ','सप्ताह ')+data.week+'   /   '+tank(data.profile)+t(' tanks · ',' टंकी · ')+data.capacity+
    t(' h each   /   Import cap ',' h प्रति टंकी   /   आयात सीमा ')+percent(data.cap)+
    t('   /   h = hours at full pump flow','   /   h = पूरे प्रवाह पर पंप के घंटे'));
  if(view==='replay') replay();
  if(view==='compare'){
    set('title',t('Which policy leaves water for tomorrow?','कौन सा नियम अगले दिन के लिए पानी बचाता है?'));
    compare();
  }
  if(view==='review'){
    set('title',t('Operator desk','संचालक का पटल'));
    review();
  }
  const selected=view==='compare'?'':$('day').selectedOptions[0].text+' · '+$('arm').selectedOptions[0].text;
  set('current',selected+' '+$('title').textContent);
}
$('day').onchange=$('arm').onchange=()=>{resetDecision();render()};
window.onhashchange=()=>{render();window.scrollTo(0,0)};
language(false);
"""

_CSS = """
*{box-sizing:border-box}
:root{--navy:#082f39;--mint:#65efc8;--teal:#006c61;--muted:#45626a;--line:#d8e5e6}
body{margin:0;color:var(--navy);background:#eef4f4;font:15px/1.45 system-ui,sans-serif;
font-variant-numeric:tabular-nums}
[hidden]{display:none!important}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.wrap{width:min(1160px,92%);margin:auto}
.row,.brand,nav,.lang,#pickers,.filters,.playback,.axis,header .wrap{display:flex;align-items:center}
.row,.axis{justify-content:space-between}
header,.stage,#verdict{background:var(--navy);color:white}
header .wrap{gap:30px}
.brand{gap:9px;font-weight:720;font-size:21px;letter-spacing:-.6px}
nav{gap:26px}
nav a{color:#c4d7d9;text-decoration:none;padding:18px 0 15px;border-bottom:3px solid transparent;
font-weight:600;font-size:14px}
nav a[aria-current=page],nav a:hover{color:var(--mint);border-color:currentColor}
.lang{margin-left:auto;border:1px solid #477077;border-radius:8px;padding:2px}
.lang button{border:0;color:white;background:transparent;min-height:30px;padding:3px 9px;font-size:13px}
.lang button[aria-pressed=true],#play{color:var(--navy);background:var(--mint)}
button,select{font:600 14px/1.3 system-ui,sans-serif;border:1px solid #bbced0;border-radius:6px;
background:white;color:var(--navy);padding:8px 12px;cursor:pointer;min-height:39px;max-width:100%}
button:disabled,select:disabled{opacity:.55;cursor:default}
button:not(:disabled):hover,select:not(:disabled):hover{box-shadow:0 0 0 2px #10ad96}
:focus-visible{outline:3px solid #ee9327;outline-offset:3px}
label{font-size:13px;font-weight:600;color:var(--muted)}
label span{display:block;margin-bottom:3px}
.presets{display:flex}
#pickers,.filters,.presets{gap:10px;align-items:end;flex-wrap:wrap}
.toolbar{padding-top:23px;gap:12px;align-items:end}
.tag{font-size:12px;font-weight:700;letter-spacing:1.4px;color:var(--teal);text-transform:uppercase}
h1,h2,h3,p{margin:0}
h1{font-size:clamp(24px,2.5vw,34px);letter-spacing:-.04em;line-height:1.22;margin-top:5px}
:lang(hi){letter-spacing:normal}
.scope{margin:7px 0 17px;color:var(--muted);font-size:14px;white-space:pre-wrap}
h2{font-size:19px;letter-spacing:-.025em}
h3{font-size:16px;margin-bottom:12px}
small{font-size:13px}
.stage,.panel{border-radius:16px;padding:20px 26px}
.stage{background:linear-gradient(115deg,#082f39 36%,#0c4249);padding-top:16px}
.balance{display:flex;border-bottom:1px solid #356067;padding-bottom:14px}
.balance>div{flex:1;position:relative;color:#c2d9da;font-size:14px;padding-left:7%}
.balance>div:first-child{padding:0;flex:.7}
.balance i{position:absolute;left:4%;top:10%;font-style:normal;color:#94b4b7;font-size:29px}
.balance b{display:block;font-size:32px;line-height:1.2;color:white;letter-spacing:-1px}
.balance>div:last-child b{color:#ffbf76}
.visual{display:grid;grid-template-columns:2.3fr 1fr;gap:35px;padding-top:17px}
.visual small,.snapshot,.playback{color:#b3d5d5}
.plot{height:118px;display:flex;margin:20px 5px 28px 0;gap:14px}
.levels{display:flex;flex-direction:column;justify-content:space-between;font-size:12px;
margin:-8px 0;color:#cae3e3}
.graph{position:relative;flex:1;background:
linear-gradient(to right,#ffffff20 1px,transparent 1px) 0 0/25% 100%,
linear-gradient(#ffffff26 1px,transparent 1px) 0 0/100% 50%;box-shadow:inset -1px -1px #ffffff26}
.graph svg{position:absolute;width:100%;height:100%;overflow:visible}
.graph .axis{position:absolute;top:100%;width:100%;color:#c8dcde;font-size:12px;margin-top:4px}
#clock{position:absolute;inset:-10px;width:calc(100% + 20px);height:calc(100% + 20px);
margin:0;opacity:0;cursor:ew-resize}
.graph:focus-within{outline:2px solid #ffbf76;outline-offset:6px}
#cursor{position:absolute;top:-5px;bottom:-5px;width:2px;background:white}
#cursor:after{content:'';position:absolute;left:-5px;bottom:-2px;background:white;
width:12px;height:12px;border-radius:50%}
#draws i,.track i{position:absolute;width:9px;height:9px;transform:translate(-50%,-50%) rotate(45deg);
background:#ffbf76;box-shadow:0 0 0 2px var(--navy)}
.playback{font-size:13px;gap:14px;padding-top:5px}
#play{border:0;min-height:34px;min-width:100px}
.snapshot{padding:0 0 0 30px;border-left:1px solid #356067}
#time{font-size:20px;color:white}
#tanks{display:flex;justify-content:space-between;text-align:center;font-size:13px;margin:15px 0}
#tanks b{color:white;font-size:14px}
.tank{position:relative;width:46px;height:84px;border:2px solid #b3d5d5;
border-radius:5px 5px 10px 10px;overflow:hidden;margin:6px auto}
.tank i{position:absolute;bottom:0;left:0;width:100%;background:linear-gradient(#65efc8,#23aa9f)}
.tank:after{content:'';position:absolute;inset:0 0 0 77%;
background:linear-gradient(#082f3977 1px,transparent 1px) 0 0/100% 25%}
#state{font-size:14px;color:var(--mint)}
p,.scope,footer{font-size:14px;color:var(--muted)}
.note{padding:12px 16px;background:#fff3dc;color:#704100;border-left:4px solid #c27715;
border-radius:4px;margin-top:14px;font-weight:600}
.panel{background:white;border:1px solid var(--line);margin-top:16px}
.panel p{margin-top:10px}
.next{display:inline-block;margin-top:12px;color:var(--teal);font-weight:600}
table{width:100%;border-collapse:collapse;text-align:left;margin-top:10px}
th,td{padding:8px 10px;border-bottom:1px solid var(--line)}
thead th{font-size:13px;color:var(--muted)}
th:nth-child(2){width:41%}
.track{position:relative;height:14px;background:
repeating-linear-gradient(90deg,#c6d6d4 0 1px,#edf2f1 1px 25%);border-radius:3px;margin:4px 0}
.track b{position:absolute;background:#008374;width:1.05%;height:100%}
.track i{top:50%;background:#12454d;box-shadow:0 0 0 2px white}
td>span{display:block;font-size:14px}
td .met{color:var(--teal)}
td .miss{color:#aa3018}
.track i.miss{background:#aa3018}
.filters button[aria-pressed=true],.steps button{background:var(--teal);color:white;border-color:var(--teal)}
.filters label:first-of-type{margin-left:auto}
.pair{display:grid;grid-template-columns:1.1fr 1.3fr 1.3fr .6fr;gap:24px;align-items:center;
border-bottom:1px solid var(--line);padding:9px 0}
.pair span:first-child b{display:inline-block;width:28px;color:var(--teal)}
.pair span:last-child{text-align:right}
.pair>div{display:flex;align-items:center;gap:10px}
.pair>div b{width:44px}
.pair i{flex:1;border-radius:3px;height:10px;
background:linear-gradient(to right,#00796b var(--pct),#e2efec var(--pct))}
.pair div:nth-child(3) i{background:linear-gradient(to right,#b46222 var(--pct),#f3ece1 var(--pct))}
.headings{color:var(--muted);font-weight:600;font-size:13px}
#difference{color:var(--teal);font-weight:650;white-space:pre-wrap}
#verdict p{color:#d1e2e3}
#verdict h2{color:#ffbf76}
.checks,.facts,.steps{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-top:16px}
.checks{font-size:14px;font-weight:600}
.facts>div,.steps>div{padding:15px;border-radius:9px;background:#eff5f5;font-size:14px}
.facts b{display:block;font-size:19px}
.steps{grid-template-columns:1fr 1fr}
.steps label{display:inline-block;margin-right:8px}
.steps button{margin-top:10px}
#log:empty{display:none}
footer{padding:20px 0;font-size:13px;display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px}
@media(max-width:960px){
.wrap{width:94%}.visual{grid-template-columns:1.75fr 1fr;gap:18px}
.snapshot{padding-left:16px}.filters label:first-of-type{margin:0}
.checks,.facts{grid-template-columns:1fr 1fr}.pair{gap:10px}
.toolbar{flex-wrap:wrap}
}
@media(max-width:760px){
header .wrap{flex-wrap:wrap;gap:0;padding-top:10px}.brand{font-size:18px}
nav{order:3;width:100%;gap:8px;justify-content:space-between}nav a{padding:10px 0;font-size:14px}
.toolbar{padding-top:16px}.scope{white-space:normal;font-size:13px;margin-bottom:12px}
#pickers{width:100%;display:grid;grid-template-columns:1fr 1.1fr}
#pickers select{width:100%;padding:6px;font-size:14px}
.stage,.panel{padding:14px;border-radius:11px}
.balance>div{font-size:12px;padding-left:6%;line-height:1.3}.balance i{font-size:18px;top:33%;left:0}
.balance b{font-size:21px}.balance span{display:block;min-height:32px}
h2{font-size:16px}.visual{grid-template-columns:100%;padding-top:14px;gap:14px}
small,.playback{font-size:12px}.plot{height:86px;gap:7px}
.snapshot{padding:12px 0 0;border:0;border-top:1px solid #356067}
#tanks{margin:8px 0}.tank{height:54px}.note{padding:10px}
table,tbody,tfoot{display:block}
thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
tr{display:grid;grid-template-columns:1fr 1fr;gap:6px;border-top:1px solid var(--line);padding:12px 0}
td,th{padding:0;border:0}
tbody td:nth-child(2){grid-column:1/-1;grid-row:3}
tbody td:nth-child(4){grid-column:1/-1;grid-row:4;display:flex;gap:16px;flex-wrap:wrap}
td:nth-child(5){grid-column:1;grid-row:2}
td:nth-child(5):before{content:"To refill "}
td:nth-child(3):before{content:"Run / required";display:block;font-size:12px;color:var(--muted)}
:lang(hi) td:nth-child(5):before{content:"बाकी "}
:lang(hi) td:nth-child(3):before{content:"चला / ज़रूरी"}
td:nth-child(3){grid-column:2;grid-row:1/3}
tfoot td:nth-child(2){display:none}
.pair{grid-template-columns:1fr 1fr;gap:4px 12px;font-size:14px}
.pair>span:last-child{grid-row:1;grid-column:2}
.headings{font-size:12px}
.pair>div{gap:2px}
.filters,.presets{gap:6px}.presets{width:100%}
.presets button,.filters label{flex:1}.filters select{width:100%}
.filters button,.filters select{font-size:13px;padding:7px}
.checks,.steps{grid-template-columns:1fr}
.facts>div{font-size:12px;padding:8px}
.facts b{font-size:15px}
}
"""
