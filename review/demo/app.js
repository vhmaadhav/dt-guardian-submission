'use strict';
const byId = id => document.getElementById(id);
const put = (id, html) => { byId(id).innerHTML = html; };
const {trace, reserve, scenarios, solar, costs, storage, catchup, unmanaged} = JSON.parse(byId('data').textContent);
const names = {reserve_only:'Simple recharge', reserve_tariff:'Recharge + tariff', reserve_flex:'DT Guardian'};
const keys = Object.keys(names);
const F = 'reserve_flex', T = 'reserve_tariff', R = 'reserve_only';
const local = trace.policies[F];
const fixed = (x, n = 2) => x == null ? '—' : Number(x).toFixed(n);
const signed = x => (x > 0 ? '+' : '') + fixed(x);
const inr = n => '₹' + Math.round(n).toLocaleString('en-IN');
const sum = xs => xs.reduce((x, y) => x + y, 0);
const time = iso => iso.slice(11,16);
const table = (head, body) => `<table><thead><tr>${head.map(k=>`<th scope="col">${k}</th>`).join('')}</tr></thead>
  <tbody>${body.map(([k,...values])=>`<tr><th scope="row">${k}</th>${values.map(v=>`<td>${v}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
const metrics = {
  pump_shortfall_h:'Missed pump-hours', peak_kva:'Peak (kVA)', ev_unmet_kwh:'Unmet EV (kWh)', essential_eens_kwh:'Critical gap (kWh)'
};
function bars(family) {
  const m = reserve.families[family].means;
  const heads = ['Policy', ...Object.values(metrics)].map(v=>`<div class="legend">${v}</div>`).join('');
  return `<div class="bars">${heads}${keys.map((p, i) => {
    const style = ['simple','tariff','local'][i];
    return `<b class="${style}">${names[p]}</b>` + Object.keys(metrics).map(k => {
      const max = Math.max(...keys.map(q => m[q][k]));
      const pct = max === 0 ? 0 : 100 * m[p][k] / max;
      return `<div class="metric ${style}"><span class="track" aria-hidden="true"><i style="width:${pct}%"></i></span>${fixed(m[p][k])}</div>`;
    }).join('');
  }).join('')}</div>`;
}

function comparisons() {
  const family = byId('family').value;
  const {counts, means, paired} = reserve.families[family];
  const g = means[F], c = counts[F], p = paired[T], r = paired[R];
  const notes = {
    clustered:`Against tariff timing, local scheduling recovered <b>${fixed(-p.pump_shortfall_h.mean_delta)} pump-hours</b> and <b>${fixed(-p.ev_unmet_kwh.mean_delta)} kWh</b> of EV charging at a <b>${fixed(p.peak_kva.mean_delta)} kVA higher peak</b>. Critical shortfall tied.`,
    long:`One 4–8 hour cut per day. Even with daily pumping targets met, the clinic and telecom still missed <b>${fixed(g.essential_eens_kwh)} kWh</b> on average under each policy.`,
    sampled:`Only <b>${c.interruptions}/12</b> cases had interruptions. Treat this synthetic sample as a sensitivity. It cannot establish local outage rates.`,
    legacy:`No battery or interruptions. The local rule still exceeded the model’s 120 °C hot-spot criterion in <b>${c.over_120c}/12</b> cases and missed more EV energy than tariff timing in <b>${p.ev_unmet_kwh.higher}/12</b>.`
  };
  put('familyTitle', byId('family').selectedOptions[0].textContent + ' · means');
  put('chart', bars(family));
  put('chartnote', notes[family]);
  const deltas = Object.entries(metrics).map(([k,title]) => [title,...[r,p].map(b => {
    const d = b[k];
    return `${signed(d.mean_delta)} <span>[${fixed(d.ci_low)}, ${fixed(d.ci_high)}]</span>`;
  })]);
  put('delta', table(['Change', 'vs recharge', 'vs tariff timing'], deltas));
  const checks = [
    ['End battery (kWh)', 'final_battery_kwh'], ['Extra pump-hours','pump_excess_h'],
    ['PV used locally (kWh)','pv_self_consumption_kwh'],['Flex in solar hours (kWh)','flex_kwh_solar_window_kwh'],
    ['Grid cost proxy (₹)', 'tod_energy_cost_inr'],['Over normal limit (min)', 'minutes_over_normal_criterion_min']
  ];
  put('checks', table(['Mean per case','Recharge','Tariff','Local'],
    checks.map(([title,k])=>[title,...keys.map(q=>family==='legacy' && k==='final_battery_kwh'?'n/a':fixed(means[q][k]))])) +
    `<p class="source">${g.ev_eligible_sessions_n} fully observed EV sessions per case, ${g.ev_truncated_sessions} cut off and excluded. Local load exceeded the 200 kVA rating in ${c.over_rating}/12 cases. The model’s heat limit is a separate test.</p>`);
  byId('timerTest').hidden = family !== 'clustered';
  if(family==='clustered'){
    put('timerRows',table(['Rule','Missed pump-hours','Peak (kVA)','Unmet EV (kWh)','Energy proxy (₹)'],
       [['Timer · default EV',unmanaged],['Timer · tariff EV',catchup],['DT Guardian',g]].map(([label,m])=>
       [label,...['pump_shortfall_h','peak_kva','ev_unmet_kwh','tod_energy_cost_inr'].map(k=>fixed(m[k]))])));
    put('timerDelta',`With local scheduling, peak falls <b>${fixed(unmanaged.peak_kva-g.peak_kva)} kVA</b> and unmet charging falls <b>${fixed(unmanaged.ev_unmet_kwh-g.ev_unmet_kwh)} kWh</b> versus the timer with default chargers. Critical shortfall ties.`);
  }
  put('limits',`<p>Results use matched worlds and input hashes from results/reserve/samples.csv and paired.csv. Bars start at zero and use a separate maximum in each column. The local rule ignores forecasts. Simple recharge leaves loads on default schedules. The tariff comparator restricts pumping to 05:00–10:00 IST with no catch-up outside that window. It times EV charging separately.</p>
    <p>Across all ${reserve.runs} simulations, the three reserve policies each reached the battery-only mathematical bound on critical shortfall in ${reserve.interrupted_worlds}/${reserve.interrupted_worlds} interrupted cases. This bound omits network constraints. In a separate ${reserve.history.draws}-draw replay with fixed cuts, maximum recharge matched the archived optimiser on every draw.</p>
    <p>EV scores exclude unfinished observation windows. Peak does not certify thermal safety. Pump-hours do not measure water collected. The solar tariff window can overlap PV self-consumption. Adding the two would double count energy. No emissions or bill savings are inferred.</p>`);
}

put('headline',bars('clustered'));
const headline = reserve.families.clustered.paired[R];
put('headlineText',`Local scheduling recovered <b>${fixed(-headline.pump_shortfall_h.mean_delta)} pump-hours</b> and cut peak by <b>${fixed(-headline.peak_kva.mean_delta)} kVA</b> vs simple recharge. Critical shortfall tied.`);
byId('family').onchange = comparisons;
comparisons();

// Each row spans the same 96 quarter-hours. The step is held over its full interval.
function plot(id, series, grid, cursor, select) {
  const shades = grid.map((on,i) => on ? '' : `<rect x="${i*10}" width="10" height="100" fill="#ffdbba"/>`).join('');
  const ticks = [24,48,72].map(i=>`<path d="M${i*10} 0V100" stroke="#c1ccc3" stroke-dasharray="5 5" vector-effect="non-scaling-stroke"/>`).join('');
  const body = series.map(([title,unit,values,color,minimumTop=0]) => {
    const lo = Math.min(0,...values), hi = Math.max(1, minimumTop, ...values);
    const y = x => fixed(92 - 82*(x-lo)/(hi-lo),2);
    const line = values.map((v,i)=>`${i===0?'M':'L'}${i*10} ${y(v)}h10`).join('');
    const x = 10 * cursor + 5;
    return `<div>${title}<span class="value" style="color:${color}">${fixed(values[cursor],1)} ${unit}</span></div>
      <svg viewBox="0 0 960 100" preserveAspectRatio="none" aria-label="${title}, ${fixed(lo,1)} to ${fixed(hi,1)} ${unit}">
      ${shades}${ticks}
      <path d="M0 ${y(0)} H960" stroke="#9cb3a4" fill="none" vector-effect="non-scaling-stroke"/>
      <path d="${line} V${y(0)} H0Z" fill="${color}" opacity=".105"/>
      <path d="${line}" stroke="${color}" stroke-width="1.9" fill="none" vector-effect="non-scaling-stroke"/>
      <path d="M${x} 0V100" stroke="#113d33" stroke-width="1.3" vector-effect="non-scaling-stroke"/>
      <path d="M${x} ${y(values[cursor])}h.1" stroke-linecap="round" stroke-width="7" stroke="${color}" vector-effect="non-scaling-stroke"/></svg>`;
  }).join('');
  put(id,`<div class="plot">${body}<span>IST</span><span class="axis"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></span></div>`);
  byId(id).querySelectorAll('svg').forEach(svg => {
    svg.onclick = e => {
      const bounds = svg.getBoundingClientRect();
      select(Math.max(0,Math.min(95, Math.floor(96*(e.clientX - bounds.left)/bounds.width))));
    };
  });
}

let timer = null;
let index = 40;
const pumpSum = s => sum(s.pump_kw);
const energized = s => s.pump_kw.map((x,j)=>x>0?j+1:null).filter(Boolean);
function badges(s) {
  return `<div class="pumps" aria-label="${energized(s).length} running">${s.pump_kw.map((x,j)=>`<i class="${x>0?'running':''}" title="Pump ${j+1} · ${fixed(x)} kW">${j+1}</i>`).join('')}</div>`;
}
function missed(p,day) {
  return sum(trace.policies[p][(day+1)*96-1].pump_today_h.map(x=>Math.max(0,trace.daily_target_h-x)));
}
// The previous interval's meter value cannot describe restored demand.
const staleAfterCut = i => i > 0 && local[i].supply && !local[i-1].supply;
function decision() {
  const policy = byId('baseline').value;
  const s = local[index], b = trace.policies[policy][index];
  const day = Math.floor(index/96), start = day*96;
  const sample = local.slice(start,start+96);
  const restoration = index === trace.focus;
  byId('scrub').value = index;
  byId('scrub').setAttribute('aria-valuetext',`Day ${day+1} at ${time(s.t)}`);
  byId('previous').disabled = !index;
  byId('next').disabled = index>=local.length-1;
  byId('pumpEvent').classList.toggle('active',index===40);
  byId('restoreEvent').classList.toggle('active',restoration);
  put('clock', `D${day+1} · ${time(s.t)} IST`);
  const stale = staleAfterCut(index);
  const status = stale ? 'Grid back · stale meter' : s.supply ? 'Grid available' : 'Supply cut';
  put('supply',`<span class="state ${s.supply&&!stale?'on':''}">${status}</span>`);
  const inputs = stale
    ? [['Stale meter',s.meter_kva],['Rating',trace.rated_kva],['Available','Withheld']]
    : [['Last meter',s.meter_kva],['Model cap',s.cap_kva],['Est. available',s.available_kva]];
  put('inputs',inputs.map(([title,x])=>`<div><span>${title}</span><b>${typeof x==='string'?x:x==null?'—':fixed(x,1)+' kVA'}</b></div>`).join(''));
  plot('daychart', [
    ['Rooftop PV','kW',sample.map(x=>x.pv_kw),'#a55908'],
    ['Actual load','kVA',sample.map(x=>x.actual_kva),'#1c6481',trace.rated_kva],
    ['Backup · end','kWh',sample.map(x=>x.battery_after_kwh),'#16634a',trace.battery_kwh],
    ['Pumps','kW',sample.map(pumpSum),'#63528a',trace.pump_rating_kw * trace.pump_ids.length]
  ],sample.map(x=>x.supply),index-start,i=>go(start+i));
  put('daynote',stale ? '<strong>Proposed · wait for a fresh reading.</strong>' : `Day ${day+1} · 200 kVA rating · 30 kWh battery`);
  put('actions',table([stale?'Simulated only':'This interval',names[F],policy===R?'Recharge':'Tariff'],[
    ['Pumps on · filled',badges(s),badges(b)],
    ...[['Pump power (kW)',pumpSum],['EV charging (kW)',x=>x.ev_kw],
      [s.supply?'Charge (kW)':'Discharge (kW)',x=>s.supply?x.charge_kw:x.discharge_kw],
      ['Stored (kWh)',x=>`${fixed(x.battery_before_kwh)} → ${fixed(x.battery_after_kwh)}`],
      ['Critical gap (kWh)',x=>x.shortfall_kwh],['Actual load (kVA)',x=>x.actual_kva]]
      .map(([title,fn])=>[title,...[s,b].map(x=>typeof fn(x)==='string'?fn(x):fixed(fn(x)))])
  ]));
  let result;
  if (restoration) {
    const until = local.findIndex((x,i)=>i>index+1 && x.supply);
    const nextGap = sum(local.slice(index+1,until).map(x=>x.shortfall_kwh));
    result = `<b>Supply returned for just 15 minutes.</b> All three charged at ${fixed(s.charge_kw,0)} kW. Local pumping was already complete. None knew about the 15:45 cut. Each still missed ${fixed(nextGap)} kWh of critical energy during that next outage.`;
  } else if (!s.supply) {
    result = `<b>Supply interrupted.</b> Only the clinic and telecom can draw backup. They need ${fixed(s.critical_kw)} kW. The battery provided ${fixed(s.discharge_kw)} kW.${s.shortfall_kwh>0?' Escalate the shortfall to the utility and critical sites.':''}`;
  } else {
    result = `<b>Day ${day+1} outcome.</b> Local scheduling missed ${fixed(missed(F,day))} pump-hours vs ${fixed(missed(policy,day))} for ${names[policy].toLowerCase()}. Over all three days, the gap was ${fixed(reserve.example[F].pump_shortfall_h)} vs ${fixed(reserve.example[policy].pump_shortfall_h)} hours. Both left ${fixed(reserve.example[F].essential_eens_kwh)} kWh of critical demand unmet.`;
  }
  put('outcome', result);
}
function pause() {
  clearInterval(timer);
  timer = null;
  byId('play').textContent='▶ Play';
}
function go(i) {
  pause();
  index=Math.max(0,Math.min(local.length-1,i));
  decision();
}
byId('play').onclick = () => {
  if (timer !== null) return pause();
  if (index===local.length-1) go(0);
  byId('play').textContent='Ⅱ Pause';
  timer = setInterval(()=>{
    if (index<local.length-1) index++;
    decision();
    if (index===trace.focus || index===local.length-1) pause();
  },1200);
};
byId('previous').onclick=()=>go(index-1);
byId('next').onclick=()=>go(index+1);
byId('reset').onclick=()=>{byId('baseline').value=R;go(40);};
byId('pumpEvent').onclick=()=>go(40);
byId('restoreEvent').onclick=()=>go(trace.focus);
byId('baseline').onchange=()=>go(index);
byId('scrub').oninput=e=>go(Number(e.target.value));
document.addEventListener('visibilitychange',()=>{if (document.hidden) pause();});
decision();
const panel=byId('panel');
function showPanel(title,body) {
  pause();
  put('panelTitle',title);
  put('body',body);
  if (!panel.open) panel.showModal();
  panel.scrollTop=0;
}
byId('close').onclick=()=>panel.close();
panel.addEventListener('click',event=>{
  if (event.target!==panel) return;
  const {top,bottom,left,right}=panel.getBoundingClientRect();
  if (event.clientX<left||event.clientX>right||event.clientY<top||event.clientY>bottom) panel.close();
});
const endTime = i => i+1<local.length ? time(local[i+1].t) : '00:00';
byId('why').onclick=()=>{
  const s = local[index], ids = energized(s);
  const stale = staleAfterCut(index);
  const info = stale
    ? `The simulation subtracted a stale base of ${fixed(s.base_kva)} kVA from its ${fixed(s.cap_kva)} kVA model cap. Its recorded margin of ${fixed(s.available_kva)} kVA cannot establish available capacity on this ${trace.rated_kva} kVA transformer.`
    : s.supply
    ? `At ${fixed(s.ambient_c,1)} °C ambient, the one-hour thermal estimate allows ${fixed(s.cap_kva)} kVA. The last meter reading (${fixed(s.meter_kva)} kVA) minus prior dispatch gives an estimated base of ${fixed(s.base_kva)} kVA. That leaves <b>${fixed(s.available_kva)} kVA</b> before new actions.`
    : 'During an interruption the controller issues no dispatch. The simulated battery serves the critical bus automatically.';
  const pumpReason = ids.length ? `Simulated pump${ids.length>1?'s':''} ${ids.join(', ')} at ${fixed(trace.pump_rating_kw,1)} kW each.`
      : s.pump_today_h.every(h=>h>=trace.daily_target_h) ? 'All four pumps already met today’s runtime targets.' : 'No pump runs during this interval.';
  const reserveLine = s.supply ? `The simulation charged at ${fixed(s.charge_kw)} kW for clinic and telecom backup. Deadline-critical work gets the next share, then optional pumping and charging.`
    : `The clinic and telecom requested ${fixed(s.critical_kw)} kW. The battery supplied ${fixed(s.discharge_kw)} kW.`;
  const commands = s.reasons.filter(r=>r.id==='BESS'||trace.pump_ids.includes(r.id));
  const pump = commands.find(r=>r.id.startsWith('PUMP'));
  const exact = commands.length ? table(['Recorded setpoint','Power (kW)','Before this step'],
    commands.map(r=>[r.id,fixed(r.kw),r.requirement||'Critical reserve'])) : '';
  const caution = stale ? '<p class="warn"><b>Proposed safeguard · withhold advice.</b> The zero reading came from the outage. Do not use it to schedule loads. Wait for fresh, time-aligned data or escalate to the utility.</p>' : '';
  showPanel('Why this action?',`<div class="label">DT Guardian · ${time(s.t)}–${endTime(index)} IST · simulated</div>
    ${caution}<p>${info}</p><p>${reserveLine} <b>${pumpReason}</b></p>${exact}
    ${pump?`<p class="source">Recorded pump reason · “${pump.reason}”. The daily target is ${trace.daily_target_h} hours per pump.</p>`:''}
    <p><b>Observed outcome</b> · ${fixed(s.actual_kva)} kVA and ${fixed(s.hot_spot_c)} °C modelled hot spot. Charge ended at ${fixed(s.battery_after_kwh)} kWh. Reassess at ${endTime(index)}. The controller had no future outage schedule.</p>
    <button id="whyOverride">Try operator override</button>`);
  byId('whyOverride').onclick=operator;
};
const log = [];
function operator() {
  const s = local[index];
  const list = log.length ? table(['Time · IST', 'Operator entry'],log.slice(-4).reverse()) : '<p class="source">No entries in this tab.</p>';
  showPanel('Operator override',`<div class="label">Proposed workflow · rehearsal only</div>
    <p>At ${time(s.t)} the replay shows ${fixed(pumpSum(s))} kW of pumping. A local operator can veto a recommendation and refer the issue to the utility. Critical circuits stay outside this control.</p>
    <label>Reason <select id="reason"><option>Collection missed</option><option>Consent withdrawn</option><option>Stale meter</option><option>Hardware fault</option></select></label>
    <div class="stack"><button id="veto" class="primary">Veto this interval</button></div>
    <div id="receipt" role="status"></div>
    <h3>Local rehearsal log</h3><div id="entries">${list}</div>
    <p class="source">Expires at ${endTime(index)} IST. Recheck consent and equipment before any new recommendation. No network message, switching or change to recorded outcomes. Reload clears the log.</p>`);
  byId('veto').onclick=()=>{
    log.push([s.t.slice(0,10)+' · '+time(s.t),byId('reason').value]);
    byId('veto').disabled=true;
    put('receipt',`<div class="note">Veto recorded locally until ${endTime(index)}. Pause scheduling and call the named DISCOM contact. Log their response in the paper register.</div>`);
    put('entries',table(['Time · IST','Operator entry'],log.slice(-4).reverse()));
  };
}
byId('override').onclick=operator;
function resident(hindi=false) {
  const s=local[index], ids=energized(s), hour=time(s.t);
  const en=`<p>At ${hour} in this simulation, ${ids.length?'pumps '+ids.join(', ')+' are running':'no pumps are running'}. The replay cannot tell us whether each lane received water.</p>
    <h3>Missed a collection?</h3><p>Tell the pump operator at the collection point. Ask them to write down your lane, time and complaint, give you a reference and post the follow-up on the noticeboard. Escalate unresolved reports to the utility desk.</p>
    <h3>Opt out in person</h3><p>Tell the operator if you want to stop sharing data or leave the voluntary trial. Ask them to record your choice on paper. Your ordinary electricity service continues. There is no separate trial fee.</p>`;
  const hi=`<p>इस सिमुलेशन में ${hour} बजे ${ids.length?'पंप '+ids.join(', ')+' चल रहे हैं':'सभी पंप बंद हैं'}। पंप चलने से यह पता नहीं चलता कि हर गली तक पानी पहुँचा या नहीं।</p>
    <h3>पानी नहीं मिला?</h3><p>पानी लेने की जगह पर पंप संचालक से मिलें। रजिस्टर में अपनी गली, समय और शिकायत दर्ज कराएँ। शिकायत संख्या लें और सूचना पट्ट पर जवाब देखें। समाधान न मिले तो बिजली विभाग के कार्यालय में बताएँ।</p>
    <h3>सहमति वापस कैसे लें?</h3><p>डेटा साझा करना बंद करने या स्वैच्छिक परीक्षण से हटने के लिए संचालक को बताएँ। अपना निर्णय रजिस्टर में दर्ज कराएँ। आपकी सामान्य बिजली सेवा बनी रहेगी। अलग शुल्क नहीं है।</p>`;
  showPanel(hindi?'निवासी सूचना':'Resident notice', `<div class="row"><div class="label">${hindi?"प्रस्तावित · फ़ोन ज़रूरी नहीं":"Proposed · No phone required"}</div><button id="language">${hindi?'English':'हिन्दी'}</button></div><div lang="${hindi?'hi':'en'}">${hindi?hi:en}</div>`);
  byId('language').onclick=()=>resident(!hindi);
}
byId('resident').onclick=byId('pilotResident').onclick=()=>resident();
byId('failure').onclick=()=>{
  const f=trace.failure, s=f.step, example=reserve.example[F];
  const missedEV=Math.round(example.ev_eligible_sessions_n*(100-example.ev_completion_pct)/100);
  showPanel('Too little time to finish',`<div class="label">Separate reconstruction · ${f.world} · ${s.t.slice(0,10)} · ${time(s.t)} IST</div>
    <p class="warn"><b>Insufficient flexibility.</b> Three EVs ran out of time before departure. Actual load was ${fixed(s.actual_kva)} kVA on a ${f.rated_kva} kVA transformer.</p>
    <p><code>${s.alerts.join(' • ')}</code></p>
    <p>EVs drew ${fixed(s.ev_kw)} kW. The battery charged at ${fixed(s.charge_kw)} kW. This case had ${f.count} flagged intervals.</p>
    <p><b>Alerts missed some shortfalls.</b> In ${trace.world}, ${missedEV}/${example.ev_eligible_sessions_n} eligible EV sessions fell short by ${fixed(example.ev_unmet_kwh)} kWh in total, with ${example.insufficient_flex_events_n} insufficient-flexibility alerts.</p>
    <h3>Proposed response · no automatic switching</h3>
    <p>Check energy delivered against requests for every departure during a cut, even without an alert. Notify drivers and the DISCOM duty operator. Reassess at 05:15. Protect critical reserve.</p>
    <p class="source">Separate link-loss case · comms_failure_contiguous. A pump resumed its default schedule, adding ${fixed(reserve.comms_excess_h)} pump-hour. Treat disconnected loads as unavailable for control.</p>
    <button class="primary" id="ack">Log escalation locally</button> <span id="ackNote" role="status"></span>`);
  byId('ack').onclick=()=>{
    log.push([s.t.slice(0,10)+' · '+time(s.t),'Utility escalation · '+f.world]);
    byId('ack').disabled=true;
    put('ackNote','Saved in this tab. No message sent.');
  };
};

const solarNames={reserve_flex:'DT Guardian · local rule', reserve_tariff:'Recharge + tariff', reserve_only:'Simple recharge',
  battery_only:'Battery only', no_control:'No control', dt_guardian:'Archived optimiser'};
put('solarPolicy', Object.entries(solarNames).map(([k,v])=>`<option value="${k}">${v}</option>`).join(''));
function solarReplay() {
  const sid=byId('scenario').value, policy=byId('solarPolicy').value, i=Number(byId('solarScrub').value);
  const input=scenarios[sid], p=input.policies[policy], cloud=sid==='re_cloud_ramp';
  const row=solar.original.find(r=>r.scenario===sid&&r.controller===policy);
  const stamp=time(input.time[i]);
  byId('solarScrub').setAttribute('aria-valuetext',stamp+' IST');
  put('solarClock',`${stamp} IST · ${input.grid[i]?'grid available':'supply cut'}`);
  plot('solarChart',[
    ['PV output','kW',p.pv_kw,'#a55908',input.pv_kwp],
    ['Net grid draw','kW',p.net_kw,'#155946'],
    ['Transformer','kVA',p.loading_kva,'#225e89',input.rated_kva],
    ['Charge · end','%',p.soc.map(x=>x*100),'#73589b',100],
    ['Pumps','kW',p.pump_kw,'#9c3f42',14.8]
  ],input.grid,i,j=>{byId('solarScrub').value=j;solarReplay();});
  put('solarPlant',`${input.pv_kwp} kWp solar · 30 kWh ${cloud?'low-voltage busbar':'critical-bus'} battery · ${fixed(100*input.initial_soc,0)}% initial charge. Served demand ${fixed(p.demand_kw[i])} kW. ${row.fallback_n} fallback steps in this run.`);
  if (cloud) {
    const q = solar.paired.filter(r=>r.grid_case==='outage'&&r.pv_case==='variable');
    const a = q.find(r=>r.controller===T), b=q.find(r=>r.controller===F);
    put('solarResult',`<div class="note"><b>${fixed(solar.effect_h.outage)} extra pump-hours recovered.</b> Both policies met every runtime target with variable and smoothed solar, also with the grid kept on.</div>
      <p>Separate controlled test · 7 May, variable solar, imposed outage</p>`+
      table(['One day','Tariff','Local'],[['Missed pump-hours','pump_shortfall_h'],['PV used locally (kWh)','pv_self_consumption_kwh'],
      ['Peak (kVA)','peak_kva'],['Critical gap (kWh)','essential_eens_kwh'],['Copper losses (kWh)','losses_kwh']]
      .map(([t,k])=>[t,fixed(a[k]),fixed(b[k])]))+
      '<p class="source">The local rule used more PV, with a higher peak. All 20 EV sessions were truncated. No EV completion claim.</p>');
    put('solarNote',`<b>15:00 → 16:00 IST.</b> PV fell from ${fixed(p.pv_kw[60])} to ${fixed(p.pv_kw[64])} kW. Net grid draw changed from ${fixed(p.net_kw[60])} to ${fixed(p.net_kw[64])} kW. The simulation imposed a separate cut at 17:30. The weather did not trigger the cut.`);
  } else {
    put('solarResult',`<p>This case cannot isolate variability. It uses different weather, solar capacity, battery wiring and two imposed outages.</p>`+
      table(['29 June only','Missed pump h','Peak kVA','Critical kWh unmet'],solar.original.filter(r=>r.scenario===sid).map(r=>[solarNames[r.controller],fixed(r.pump_shortfall_h),fixed(r.peak_kva),fixed(r.essential_eens_kwh)]))+
      '<p class="source">Future interruptions were hidden. The archived optimiser had other forecast inputs. Compare only within this scenario.</p>');
    put('solarNote','<b>Two imposed cuts.</b> Grid supply stops from 18:30 to 20:30 and 21:30 to 23:30. The solar and battery assumptions differ from the cloud-ramp case.');
  }
}
byId('scenario').onchange=byId('solarPolicy').onchange=byId('solarScrub').oninput=solarReplay;
put('solarTable',`<p>7 May only. Both rules received current observations, public clock and tariff information and connected requests. Demand, weather, equipment, starting charge, limits and seed were fixed. A centred moving average preserves daily potential PV energy as an experimental input. Supply loss disconnects solar, so actual generation may differ.</p>
  <p>The test subtracts the tariff-minus-local missed pump-hour gap with smooth solar from that gap with variable solar. With the outage, the difference was ${fixed(solar.effect_h.outage)} h. With continuous supply, it was ${fixed(solar.effect_h.grid_on)} h.</p>
  <div class="scroller" role="region" tabindex="0" aria-label="Controlled solar results">${table(['Grid','Solar','Rule','Missed pump h','Peak kVA','Hot spot °C','Final charge %','PV potential kWh','PV generated kWh','PV used kWh','Copper loss kWh'],
    solar.paired.map(r=>[r.grid_case==='outage'?'Cut':'On',r.pv_case,r.controller===T?'Tariff':'Local',...[r.pump_shortfall_h,r.peak_kva,r.max_hot_spot_c,100*r.final_bess_soc,r.pv_potential_kwh,r.pv_total_kwh,r.pv_self_consumption_kwh,r.losses_kwh].map(v=>fixed(v))]))}</div>
  <p class="source">Sources · review/solar/summary.json and traces.json. The separate scenario replays include six policies. Future cuts were hidden. The archived optimiser can access other forecasts. Time in the solar tariff window is not PV self-consumption.</p>`);
solarReplay();
function prices() {
  const suffix=byId('cost').value, stock=storage[suffix.slice(1)||'central'];
  const rows = [['Four shared pumps','lean_core_pumps'],['Pumps + 20 charger controls','lean_core_yard'],['Above + 54 home relays','full_core']];
  const perHome=costs.lean_core_pumps['core_inr_per_household_month'+suffix];
  // The archive orders net benefit from worst to best. Lower costs give higher benefits.
  const benefitSuffix = {_low:'_high', '':'', _high:'_low'}[suffix];
  const net=costs.lean_core_pumps['core_net_inr_yr'+benefitSuffix];
  put('costs', table(['Illustrative scope','Upfront','Annualised'],[
    ...rows.map(([label,id])=>[label,inr(costs[id]['core_capex_inr'+suffix]),inr(costs[id]['core_annual_inr'+suffix])]),
    ['Optional 30 kWh battery',inr(stock.capex_inr),'Separate']
  ])+`<div class="note">Pump controls cost the funder <b>₹${fixed(perHome)}/home/month</b> across 315 households. No resident fee is proposed.</div>
    <p>The pump account keeps any tariff benefit. The utility would need funding for controls and upkeep. Mixed-load controls + separate storage total ${inr(Number(costs.lean_core_yard["core_capex_inr"+suffix])+Number(stock.capex_inr))} upfront before missing quotes.</p>
    <p class="source">Illustrative equipment only. Existing meter access assumed. For pumps alone, a one-day stress extrapolation gives a ${inr(Math.abs(net))}/year ${net<0?'gap':'surplus'} even with combined credits counted. Actual funding is unresolved.</p>`);
  put('funding',`<p>The team reported ₹0 new cash for the software prototype. This excludes student time, existing subscriptions and field equipment. Planning estimates use results/lean_core.csv and results/service_v1/payer/storage_costs.csv, reviewed 27 December 2026. They are not quotes.</p>
    <p>The central pump estimate includes installed starters, a gateway, data connectivity and ₹${fixed(costs.lean_core_pumps.operator_inr_month_per_dt,0)}/month for operator time and maintenance. A separate storage owner would pay for a 15 kW inverter, pack, isolation, installation, maintenance and ${stock.replacements} replacement(s) over ten years in this sensitivity. Confirm meter and data access, wiring, protection, servicing, insurance, training and installed prices before cost comparison.</p>
    <p>Without a transfer agreement the pump account keeps any bill change. No sale of flexibility, emissions credit, annual savings or battery procurement case follows from these stress runs. Equipment fit for the mixed-load case remains unverified.</p>`);
}
byId('cost').onchange=prices;
byId('meter').onclick=()=>showPanel('No timely meter data',`<div class="label">Proposed pilot decision · no switching</div>
  <p class="warn"><b>Stop the meter-aware comparison.</b> Late billing totals cannot establish current transformer capacity. Record the gap and ask the utility data owner to restore authorised 15-minute access or quote a retrofit.</p>
  <p><b>When supply returns, withhold capacity advice.</b> The first meter reading still represents the outage. The simulation used that stale zero. The proposed operator would wait for a fresh, time-aligned reading or escalate to the utility.</p>
  <p>Continue a read-only log of pump timers, tank levels and collections. Keep local operator control. Resume only after checking timestamp alignment and the agreed data threshold.</p>`);
prices();

function navigate() {
  pause();
  if (panel.open) panel.close();
  const sections=[...document.querySelectorAll('main>section')];
  const selected=sections.find(s=>'#'+s.id===location.hash)||sections[0];
  for (const section of sections) section.hidden=section!==selected;
  for (const link of document.querySelectorAll('nav a')) {
    if (link.hash==='#'+selected.id) link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  }
  window.scrollTo(0,0);
}
window.addEventListener('hashchange',navigate);
navigate();
