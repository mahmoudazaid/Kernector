"""Standalone HTML renderer for the #734 competitive benchmark dashboard.

Single-file output: inline CSS + vanilla JS, no network dependencies. The
``dashboard_data`` payload is embedded as ``const DATA = ...``.

Invariants:
- Missing measurements are never drawn as zero; series are omitted / N/A.
- Competitors are never ranked on incomparable (documentation-only) evidence.
"""

from __future__ import annotations

import json
from html import escape
from typing import Any

SECTIONS: tuple[tuple[str, str, str], ...] = (
    ("sec-kpi", "Executive KPI Snapshot", "Headline counts, UNKNOWN reduction, eligibility funnel and measured-quality panels."),
    ("sec-heatmap", "Competitor Capability Heatmap", "Filter, search, sort and drill into every competitor x capability cell."),
    ("sec-config", "Configuration Comparison A–G", "Benchmark configurations, execution status and blockers. Null metrics render as N/A."),
    ("sec-config-a-phases", "Config A Exploratory Phases", "Original vs citation-fix replay vs 50-doc / 589-doc / 30-case reruns. No Precision/Recall/F1 without reviewed GT."),
    ("sec-scenario", "Scenario Matrix", "Capability scenarios vs documented competitor coverage. Counts, not rankings."),
    ("sec-positioning", "Competitive Positioning", "Per-competitor documentation profile. Evidence is not comparable across competitors; no ranking."),
    ("sec-regional", "Regional Presence — Germany, EU and MENA", "Verified presence classes per region. UNKNOWN is not absence."),
    ("sec-customers", "Named Customers and Adoption Evidence", "Vendor-published customers and adoption-cell evidence. No market share inferred."),
    ("sec-pricing", "Pricing and Total Cost of Ownership", "Evidence tier per vendor. No invoice amounts or TCO totals are fabricated."),
    ("sec-advantage", "Competitive Advantage Matrix", "Documentation-only differentiation claims; Kernector side is unmeasured."),
    ("sec-market-entry", "Market-Entry Opportunities", "Hypothesis classes only; willingness-to-pay deferred to #725 / #343."),
    ("sec-evidence", "Evidence Completeness", "Coverage of verified vs UNKNOWN cells across matrices and competitors."),
    ("sec-qa", "Strategic Questions and Answers", "Answers derived from the embedded data; unmeasured claims are labelled as such."),
    ("sec-sources", "Source Inventory", "Every URL cited across matrices, with the sections and competitors that use it."),
    ("sec-roadmap", "Roadmap Recommendations", "Spike-output recommendations conditional on measurement."),
)

STATUS_LABELS: tuple[tuple[str, str], ...] = (
    ("MEASURED", "Measured on frozen ground truth"),
    ("EXPLORATORY", "Measured, not acceptance-grade"),
    ("DOCUMENTATION_VERIFIED", "Verified from documentation only"),
    ("PARTIAL", "Partially covered / in progress"),
    ("UNKNOWN", "Not established; silence is not absence"),
    ("BLOCKED", "Cannot execute; blocker recorded"),
    ("NOT_APPLICABLE", "Category mismatch"),
    ("VERIFIED_SUPPORTED", "Docs verify support"),
    ("VERIFIED_UNSUPPORTED", "Docs verify no support"),
    ("VERIFIED_PARTIAL", "Docs verify partial support"),
    ("VERIFIED_OFFICE_OR_PARTNER", "Office or partner presence verified"),
)

_CSS = """
:root{--bg:#0e1319;--panel:#17202c;--panel2:#1d2938;--line:#27364a;--text:#e6ebf2;--muted:#93a1b5;--accent:#4aa3f2;
--ok:#3dbf8f;--warn:#e6a23c;--bad:#e35d6a;--neutral:#6b7a90;--violet:#9b8cf0;}
*{box-sizing:border-box}
html{scroll-behavior:smooth;scroll-padding-top:4.2rem}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
a{color:var(--accent)}
header.top{padding:1.1rem 1.5rem .6rem;border-bottom:1px solid var(--line)}
header.top h1{margin:0;font-size:1.35rem;letter-spacing:.01em}
header.top .sub{color:var(--muted);font-size:.85rem;margin-top:.2rem}
nav.toc{position:sticky;top:0;z-index:20;background:rgba(14,19,25,.96);border-bottom:1px solid var(--line);
display:flex;gap:.25rem;overflow-x:auto;padding:.45rem 1rem;white-space:nowrap}
nav.toc a{color:var(--muted);text-decoration:none;font-size:.78rem;padding:.3rem .55rem;border-radius:6px}
nav.toc a:hover,nav.toc a.active{background:var(--panel2);color:var(--text)}
main{max-width:1500px;margin:0 auto;padding:1rem 1.5rem 4rem}
section.sec{margin:1.8rem 0;padding-top:.2rem}
section.sec>h2{font-size:1.15rem;margin:0 0 .15rem;border-left:3px solid var(--accent);padding-left:.6rem}
section.sec>.lede{color:var(--muted);font-size:.85rem;margin:0 0 .9rem .85rem}
.legend{display:flex;flex-wrap:wrap;gap:.4rem;margin:.8rem 0}
.legend .item{display:flex;align-items:center;gap:.35rem;font-size:.72rem;color:var(--muted)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:.7rem;margin-bottom:1rem}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:.8rem .95rem}
.card .label{color:var(--muted);font-size:.7rem;text-transform:uppercase;letter-spacing:.05em}
.card .value{font-size:1.4rem;font-weight:650;margin-top:.15rem}
.card .hint{color:var(--muted);font-size:.72rem;margin-top:.1rem}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:1rem}
.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:1rem}
@media(max-width:1000px){.grid3{grid-template-columns:1fr 1fr}}
@media(max-width:760px){.grid2,.grid3{grid-template-columns:1fr}main{padding:1rem .8rem 3rem}}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:.85rem 1rem;margin-bottom:1rem;min-width:0}
.panel h3{margin:0 0 .5rem;font-size:.85rem;color:var(--muted);font-weight:600;text-transform:uppercase;letter-spacing:.04em}
.note{color:var(--muted);font-size:.8rem;margin:.35rem 0}
.na{color:var(--muted);font-style:italic}
.badge{display:inline-block;padding:.08rem .45rem;border-radius:999px;font-size:.68rem;font-weight:600;letter-spacing:.02em;
border:1px solid currentColor;white-space:nowrap}
.st-MEASURED{color:var(--ok)}
.st-EXPLORATORY{color:var(--violet)}
.st-DOCUMENTATION_VERIFIED{color:var(--accent)}
.st-PARTIAL,.st-VERIFIED_PARTIAL{color:#6fb7ff}
.st-UNKNOWN{color:var(--warn)}
.st-BLOCKED{color:var(--bad)}
.st-NOT_APPLICABLE{color:var(--neutral)}
.st-VERIFIED_SUPPORTED{color:var(--ok)}
.st-VERIFIED_UNSUPPORTED{color:var(--bad)}
.st-VERIFIED_OFFICE_OR_PARTNER{color:#58d0c0}
.st-VERIFIED_CUSTOMERS{color:var(--ok)}
.st-VERIFIED_MARKETPLACE_ONLY{color:#c7a6f5}
.st-NEUTRAL{color:var(--muted)}
.bgc-MEASURED{background:#1c5a45}.bgc-EXPLORATORY{background:#4a4192}.bgc-DOCUMENTATION_VERIFIED{background:#235a8a}
.bgc-PARTIAL,.bgc-VERIFIED_PARTIAL{background:#2c5f93}.bgc-UNKNOWN{background:#7a5a1e}.bgc-BLOCKED{background:#7b2f38}
.bgc-NOT_APPLICABLE{background:#3a4658}.bgc-VERIFIED_SUPPORTED{background:#1f6f52}.bgc-VERIFIED_UNSUPPORTED{background:#8a3340}
.bgc-VERIFIED_OFFICE_OR_PARTNER{background:#1f6a62}.bgc-VERIFIED_CUSTOMERS{background:#1f6f52}.bgc-VERIFIED_MARKETPLACE_ONLY{background:#5c477f}
.bgc-NEUTRAL{background:#3a4658}
.controls{display:flex;flex-wrap:wrap;gap:.5rem;align-items:flex-end;margin:.4rem 0 .8rem}
.controls label{font-size:.7rem;color:var(--muted);display:flex;flex-direction:column;gap:.15rem}
select,input[type=search],input[type=text],button{background:#111923;color:var(--text);border:1px solid var(--line);
border-radius:6px;padding:.35rem .5rem;font:inherit;font-size:.82rem}
button{cursor:pointer}button:hover{border-color:var(--accent)}
.tablewrap{overflow:auto;border:1px solid var(--line);border-radius:8px;max-height:560px;background:var(--panel)}
table{border-collapse:collapse;width:100%;font-size:.78rem}
th,td{padding:.38rem .55rem;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{position:sticky;top:0;background:#142030;cursor:pointer;user-select:none;white-space:nowrap;z-index:1}
th[data-nosort]{cursor:default}
th.asc::after{content:" \\25B2";font-size:.6rem}th.desc::after{content:" \\25BC";font-size:.6rem}
tbody tr:hover{background:var(--panel2)}
tr.clickable{cursor:pointer}
.tfilter{margin:.2rem 0 .4rem;width:min(320px,100%)}
.grid-heat{overflow:auto;border:1px solid var(--line);border-radius:8px;background:var(--panel);margin-bottom:.8rem}
.grid-heat table{width:auto;font-size:.7rem}
.grid-heat th.cap{writing-mode:vertical-rl;transform:rotate(180deg);height:9.5rem;white-space:nowrap;padding:.3rem .25rem}
.cellbtn{width:1.7rem;height:1.5rem;padding:0;border:0;border-radius:4px;color:#fff;font-weight:700;font-size:.7rem}
.cellbtn.dim{opacity:.12}
.bars .row{display:grid;grid-template-columns:minmax(110px,32%) 1fr auto;gap:.5rem;align-items:center;margin:.28rem 0;font-size:.78rem}
.bars .track{background:#0f1620;border-radius:4px;height:.85rem;overflow:hidden;display:flex}
.bars .fill{height:100%;min-width:2px}
.bars .lbl{color:var(--muted);overflow:hidden;text-overflow:ellipsis}
.bars .val{font-variant-numeric:tabular-nums;color:var(--text);min-width:3.5rem;text-align:right}
.stack .seg{height:100%}
#drawer{position:fixed;top:0;right:0;width:min(520px,100%);height:100%;background:var(--panel);border-left:1px solid var(--line);
z-index:40;padding:1rem 1.1rem;overflow:auto;transform:translateX(105%);transition:transform .18s ease;box-shadow:-8px 0 24px rgba(0,0,0,.4)}
#drawer.open{transform:none}
#drawer h3{margin-top:0}
#drawer .close{float:right}
dl.kv{display:grid;grid-template-columns:max-content 1fr;gap:.25rem .8rem;font-size:.82rem}
dl.kv dt{color:var(--muted)}dl.kv dd{margin:0;overflow-wrap:anywhere}
ul.compact{margin:.3rem 0;padding-left:1.1rem}
details.qa{background:var(--panel);border:1px solid var(--line);border-radius:8px;margin:.4rem 0;padding:.5rem .8rem}
details.qa summary{cursor:pointer;font-weight:600}
details.qa .ans{margin-top:.4rem;color:var(--text);font-size:.88rem}
details.qa .basis{color:var(--muted);font-size:.75rem;margin-top:.3rem}
.url{overflow-wrap:anywhere}
footer{color:var(--muted);font-size:.75rem;text-align:center;padding:1.5rem}
"""

_JS = r"""
const $=id=>document.getElementById(id);
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const NA='<span class="na">N/A</span>';
const isNum=v=>typeof v==='number'&&isFinite(v);
const fmt=v=>(v===null||v===undefined||v==='')?NA:esc(v);
const num=(v,d=1,suf='')=>isNum(v)?esc(v.toFixed(d))+suf:NA;
const safeUrl=u=>/^https?:\/\//i.test(u||'')?u:null;
const link=(u,t)=>{const s=safeUrl(u);return s?`<a class="url" href="${esc(s)}" target="_blank" rel="noopener noreferrer">${esc(t||s)}</a>`:'<span class="na">no URL</span>';};
const KNOWN=new Set(DATA.status_legend.map(s=>s.id).concat(['VERIFIED_CUSTOMERS','VERIFIED_MARKETPLACE_ONLY']));
const scls=s=>KNOWN.has(s)?s:'NEUTRAL';
const badge=(s,label)=>`<span class="badge st-${scls(s)}">${esc(label||s)}</span>`;
const compName=id=>(DATA.competitors.find(c=>c.id===id)||{}).name||id;
const configName=id=>{const c=(DATA.configuration_comparison||[]).find(x=>x.id===id);return c?(c.title||c.name||id):id;};
const idName=(id,kind)=>{
  if(kind==='config'){const n=configName(id);return n&&n!==id?`${esc(id)} — ${esc(n)}`:esc(id);}
  const n=compName(id);return n&&n!==id?`${esc(id)} — ${esc(n)}`:esc(id);
};
const idNames=(ids,kind)=>(ids||[]).map(id=>idName(id,kind)).join(', ')||'—';
const SHORT={VERIFIED_SUPPORTED:'S',VERIFIED_PARTIAL:'P',VERIFIED_UNSUPPORTED:'X',UNKNOWN:'?',NOT_APPLICABLE:'-'};
let tableSeq=0;

function table(cols,rows,opts){
  opts=opts||{};const id='tbl'+(++tableSeq);
  const head=cols.map(c=>`<th${c.nosort?' data-nosort="1"':''}>${esc(c.h||c)}</th>`).join('');
  const body=rows.map(r=>{const cells=r.c||r;const attr=r.a||'';
    return `<tr${attr?' '+attr:''}${r.k?' class="clickable"':''}>`+cells.map(x=>`<td>${x}</td>`).join('')+'</tr>';}).join('');
  const f=opts.filter===false?'':`<input type="search" class="tfilter" data-filter="${id}" placeholder="Filter rows..." aria-label="Filter table rows"/>`;
  return `${f}<div class="tablewrap"${opts.maxh?` style="max-height:${opts.maxh}"`:''}><table id="${id}" class="sortable"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}
document.addEventListener('click',e=>{
  const th=e.target.closest('table.sortable th');
  if(th&&!th.hasAttribute('data-nosort')){
    const t=th.closest('table'),i=[...th.parentNode.children].indexOf(th);
    const dir=th.classList.contains('asc')?'desc':'asc';
    th.parentNode.querySelectorAll('th').forEach(x=>x.classList.remove('asc','desc'));th.classList.add(dir);
    const tb=t.tBodies[0],rows=[...tb.rows];
    rows.sort((a,b)=>{const x=a.cells[i].textContent.trim(),y=b.cells[i].textContent.trim();
      const nx=parseFloat(x),ny=parseFloat(y);
      const r=(!isNaN(nx)&&!isNaN(ny)&&/^-?[\d.]+/.test(x)&&/^-?[\d.]+/.test(y))?nx-ny:x.localeCompare(y,undefined,{numeric:true});
      return dir==='asc'?r:-r;});
    rows.forEach(r=>tb.appendChild(r));return;
  }
  const row=e.target.closest('tr[data-drill]');
  if(row&&!e.target.closest('a')){drill(row.getAttribute('data-drill'));}
});
document.addEventListener('input',e=>{
  const f=e.target.closest('input[data-filter]');if(!f)return;
  const q=f.value.toLowerCase(),t=$(f.getAttribute('data-filter'));
  [...t.tBodies[0].rows].forEach(r=>{r.style.display=r.textContent.toLowerCase().includes(q)?'':'none';});
});

/* charts: null/undefined values are rendered as N/A and never drawn as a zero-length bar */
function bars(items,o){
  o=o||{};const max=o.max||Math.max(1,...items.filter(i=>isNum(i.value)).map(i=>i.value));
  return '<div class="bars">'+items.map(i=>{
    if(!isNum(i.value))return `<div class="row"><span class="lbl">${esc(i.label)}</span><span class="track"></span><span class="val">${NA}</span></div>`;
    const w=Math.max(0,Math.min(100,100*i.value/max));
    return `<div class="row" title="${esc(i.title||'')}"><span class="lbl">${esc(i.label)}</span><span class="track"><span class="fill bgc-${scls(i.cls||'DOCUMENTATION_VERIFIED')}" style="width:${w}%"></span></span><span class="val">${esc(i.text!=null?i.text:i.value)}</span></div>`;
  }).join('')+'</div>';
}
function stack(counts,order){
  const tot=order.reduce((a,k)=>a+(counts[k]||0),0)||1;
  const segs=order.filter(k=>counts[k]).map(k=>`<span class="seg bgc-${scls(k)}" style="width:${100*counts[k]/tot}%" title="${esc(k)}: ${counts[k]}"></span>`).join('');
  return `<span class="track stack" style="display:flex">${segs}</span>`;
}
const STATUS_ORDER=['VERIFIED_SUPPORTED','VERIFIED_PARTIAL','VERIFIED_UNSUPPORTED','NOT_APPLICABLE','UNKNOWN'];
const section=id=>$('body-'+id);

/* drawer / drill-down */
function openDrawer(html){$('drawerBody').innerHTML=html;$('drawer').classList.add('open');}
function closeDrawer(){$('drawer').classList.remove('open');}
function kv(pairs){return '<dl class="kv">'+pairs.map(([k,v])=>`<dt>${esc(k)}</dt><dd>${v}</dd>`).join('')+'</dl>';}
function drill(spec){
  const [kind,a,b]=spec.split('|');
  if(kind==='comp')return drillComp(a);
  if(kind==='cell')return drillCell(a,b);
  if(kind==='cap')return drillCap(a);
}
function drillCell(c,k){
  const r=DATA.heatmap.find(x=>x.competitor===c&&x.capability===k);if(!r)return;
  openDrawer(`<button class="close" onclick="closeDrawer()">Close</button><h3>${esc(r.name)} — ${esc(r.capability)}</h3>`+kv([
    ['Status',badge(r.status)],['Evidence type',fmt(r.evidence_type)],['Verification date',fmt(r.verification_date)],
    ['Description',fmt(r.description)],['Limitations',fmt(r.limitations)],['Evidence URL',link(r.evidence_url)],
    ['Hands-on verified','No — documentation research only']])+
    `<p><button onclick="drill('comp|${esc(c)}')">Open competitor profile</button></p>`);
}
function drillComp(id){
  const c=DATA.competitors.find(x=>x.id===id);if(!c)return;
  const caps=DATA.heatmap.filter(h=>h.competitor===id).map(h=>`<tr><td>${esc(h.capability)}</td><td>${badge(h.status)}</td><td>${link(h.evidence_url,'source')}</td></tr>`).join('');
  const reg=(DATA.regional.matrix.find(m=>m.competitor===id)||{cells:{}}).cells;
  const regs=DATA.regional.regions.map(r=>`<li>${esc(r.label)}: ${badge((reg[r.id]||{}).status||'UNKNOWN')}</li>`).join('');
  const cust=DATA.customers.rows.filter(x=>x.competitor===id).map(x=>`<li>${esc(x.company)} (${esc(x.country)}) ${link(x.source_url,'case study')}</li>`).join('')||'<li class="na">No named customers recorded</li>';
  const pr=DATA.pricing.rows.find(x=>x.competitor===id)||{};
  openDrawer(`<button class="close" onclick="closeDrawer()">Close</button><h3>${esc(id)} — ${esc(c.name)}</h3>`+kv([
    ['Priority',fmt(c.priority)],['Execution',badge(c.status_label,c.execution_status)],['Official site',link(c.official_url)],
    ['UNKNOWN cells',`${c.counts.UNKNOWN||0} of ${c.cells}`],['Pricing tier',fmt(pr.pricing_evidence_tier)]])+
    `<h3>Regional presence</h3><ul class="compact">${regs}</ul><h3>Named customers</h3><ul class="compact">${cust}</ul>`+
    `<h3>Capabilities</h3><div class="tablewrap" style="max-height:340px"><table><tbody>${caps}</tbody></table></div>`);
}
function drillCap(k){
  const rows=DATA.heatmap.filter(h=>h.capability===k).map(h=>`<tr><td>${esc(h.competitor)} ${esc(h.name)}</td><td>${badge(h.status)}</td><td>${link(h.evidence_url,'source')}</td></tr>`).join('');
  openDrawer(`<button class="close" onclick="closeDrawer()">Close</button><h3>${esc(k)}</h3><p class="note">Kernector maturity: ${fmt((DATA.kernector[k]||{}).status)} (unmeasured)</p><div class="tablewrap" style="max-height:480px"><table><tbody>${rows}</tbody></table></div>`);
}

/* 1. KPI */
function renderKpi(){
  const k=DATA.kpis,ur=DATA.unknown_reduction;
  const cards=[['Competitors',k.competitors,'F1–F13 documentation matrix'],['Capability cells',k.capability_cells,''],
    ['UNKNOWN cells',`${k.unknown_cells} (${k.unknown_pct}%)`,`target < ${k.unknown_target_pct}%`],
    ['UNKNOWN reduction',`${(k.unknown_baseline_pct-k.unknown_pct).toFixed(1)} pp`,`from ${k.unknown_baseline_pct}%`],
    ['Hands-on competitors',k.hands_on_competitors,'documentation research only'],
    ['eligible_core',k.eligible_core,'needs >= 30 dual-reviewed'],
    ['Measured configs',k.measured_configs,'acceptance-grade runs: '+k.acceptance_grade_runs],
    ['Exploratory configs',k.exploratory_configs||0,'not planning-time validation'],
    ['Tickets inspected',k.tickets_inspected_exploratory!=null?k.tickets_inspected_exploratory:'N/A','ShopNova exploratory'],
    ['Acceptance',k.acceptance_status||'INCONCLUSIVE','gates preserved']];
  const prev=ur.scopes.map(s=>[{label:s.label+' — previous',value:s.before.pct,text:s.before.pct+'% ('+s.before.cells+'/'+s.before.total+')',cls:'UNKNOWN'},
    {label:s.label+' — current',value:s.after.pct,text:s.after.pct+'% ('+s.after.cells+'/'+s.after.total+')',cls:'VERIFIED_PARTIAL'}]).flat();
  prev.push({label:'Target (upper bound)',value:ur.target_pct,text:'< '+ur.target_pct+'%',cls:'MEASURED'});
  const f=DATA.eligibility_funnel;
  const funnel=[['Inventory tickets',f.inventory_tickets],['Primary candidates',f.primary_candidates],['Structurally eligible',f.structurally_eligible],['Dual-reviewed',f.dual_reviewed],['eligible_core',f.eligible_core]]
    .map(([l,v])=>({label:l,value:v,cls:'DOCUMENTATION_VERIFIED'}));
  const rej=Object.entries(f.rejection_breakdown).filter(([,v])=>v>0).map(([l,v])=>({label:l,value:v,cls:'BLOCKED'}));
  const prog=DATA.benchmark_execution_progress.map(p=>`<tr><td>${esc(p.config)}</td><td>${badge(p.status_label,p.status)}</td><td>${p.measured?badge('MEASURED'):NA}</td></tr>`).join('');
  const sc=DATA.status_counts;
  const stat=STATUS_ORDER.filter(s=>sc[s]!=null).map(s=>({label:s,value:sc[s],cls:s}));
  section('sec-kpi').innerHTML=
   `<div class="cards">${cards.map(([l,v,h])=>`<div class="card"><div class="label">${esc(l)}</div><div class="value">${esc(v)}</div><div class="hint">${esc(h)}</div></div>`).join('')}</div>`+
   `<div class="grid2"><div class="panel"><h3>UNKNOWN reduction — previous vs current</h3>${bars(prev,{max:100})}<p class="note">Remaining gap to target: ${esc(ur.remaining_gap_pp)} pp. Reduction is evidence-backed only; silence in docs stays UNKNOWN.</p></div>`+
   `<div class="panel"><h3>Capability status distribution (${k.capability_cells} cells)</h3>${bars(stat)}</div></div>`+
   `<div class="grid2"><div class="panel"><h3>Dataset eligibility funnel</h3>${bars(funnel)}<h3 style="margin-top:.8rem">Rejection reasons (tickets affected)</h3>${bars(rej)}</div>`+
   `<div class="panel"><h3>Benchmark execution progress</h3><div class="tablewrap" style="max-height:340px"><table><thead><tr><th>Config</th><th>Status</th><th>Measured</th></tr></thead><tbody>${prog}</tbody></table></div></div></div>`+
   `<h3 class="note" style="text-transform:uppercase;letter-spacing:.04em">Measured quality panels</h3><div class="grid3">`+
   metricPanel('chart-precision-recall','Precision / recall / F1',DATA.precision_recall)+
   metricPanel('chart-retrieval','Retrieval quality',DATA.retrieval_quality)+
   metricPanel('chart-failure','Failure distribution',DATA.failure_distribution)+
   metricPanel('chart-latency','Latency',DATA.latency)+
   metricPanel('chart-cost','Cost vs accuracy',DATA.cost_accuracy)+
   metricPanel('chart-unique','Unique valid findings',DATA.unique_findings)+`</div>`;
}
function metricPanel(id,title,m){
  const series=(m&&m.series)||(m&&m.points)||(m&&m.buckets)||[];
  let body;
  if(!series.length){body=`<p class="na">N/A — ${esc(String((m&&m.note)||'not measured').replace(/[.\s]+$/,''))}. No series drawn; missing values are never plotted as zero.</p>`;}
  else{
    const items=[];
    series.forEach(s=>{
      const tag=s.evidence_class||'EXPLORATORY';
      ['precision','recall','f1','p50_ms','p95_ms','cost_usd','accuracy','recall_at_k','mrr','count','value','coverage'].forEach(k=>{
        if(isNum(s[k]))items.push({label:`${s.label||s.config||s.name||s.metric||''} ${k}`,value:s[k],cls:tag,text:(k==='precision'||k==='recall'||k==='f1'||k==='accuracy'||k==='coverage'||k==='value'?(s[k]<=1?(100*s[k]).toFixed(1)+'%':s[k]):s[k])+(isNum(s.n)?` (n=${s.n})`:'')});
      });
    });
    body=items.length?bars(items,{max:(id==='chart-precision-recall'||id==='chart-retrieval')?1:undefined})+'<p class="note">Series flagged EXPLORATORY are not acceptance-grade.</p>':`<p class="na">N/A — series present but contains no numeric values.</p>`;
  }
  return `<div class="panel"><h3>${esc(title)}</h3><div id="${id}" data-series-count="${series.length}">${body}</div></div>`;
}

/* 2. Heatmap */
const HF={c:'',k:'',s:'',e:'',q:''};
function heatMatch(r){
  return(!HF.c||r.competitor===HF.c)&&(!HF.k||r.capability===HF.k)&&(!HF.s||r.status===HF.s)&&(!HF.e||r.evidence_type===HF.e)&&
    (!HF.q||(r.capability+' '+r.competitor+' '+(r.name||'')+' '+(r.evidence_url||'')+' '+(r.description||'')).toLowerCase().includes(HF.q));
}
function renderHeatmap(){
  const F=DATA.filters,opt=a=>'<option value="">All</option>'+a.map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join('');
  const optComp='<option value="">All</option>'+F.competitors.map(v=>`<option value="${esc(v)}">${idName(v,'comp')}</option>`).join('');
  section('sec-heatmap').innerHTML=
   `<div class="controls"><label>Competitor<select id="fComp">${optComp}</select></label>
    <label>Capability<select id="fCap">${opt(F.capabilities)}</select></label>
    <label>Status<select id="fStatus">${opt(F.statuses)}</select></label>
    <label>Evidence type<select id="fEv">${opt(F.evidence_types)}</select></label>
    <label>Search<input id="fSearch" type="search" placeholder="capability, URL, description"/></label>
    <button id="fReset" type="button">Reset</button><span class="note" id="heatCount"></span></div>
    <div class="grid-heat"><table id="heatGrid"><thead><tr><th>Competitor</th>${DATA.filters.capabilities.map(k=>`<th class="cap" data-nosort="1" title="${esc(k)}" data-cap="${esc(k)}">${esc(k)}</th>`).join('')}</tr></thead><tbody>
    ${DATA.competitors.map(c=>`<tr><td>${idName(c.id,'comp')}</td>${DATA.filters.capabilities.map(k=>{
      const h=DATA.heatmap.find(x=>x.competitor===c.id&&x.capability===k);if(!h)return '<td></td>';
      return `<td><button type="button" class="cellbtn bgc-${scls(h.status)}" data-c="${esc(c.id)}" data-k="${esc(k)}" title="${esc(c.id+' / '+k+': '+h.status)}">${SHORT[h.status]||'?'}</button></td>`;}).join('')}</tr>`).join('')}
    </tbody></table></div>
    <p class="note">Cell key: S supported, P partial, X unsupported, ? unknown, - not applicable. Click a cell for evidence drill-down; click a capability header for all competitors.</p>
    <div id="heatTable"></div>`;
  const apply=()=>{
    HF.c=$('fComp').value;HF.k=$('fCap').value;HF.s=$('fStatus').value;HF.e=$('fEv').value;HF.q=$('fSearch').value.toLowerCase();
    const rows=DATA.heatmap.filter(heatMatch);
    document.querySelectorAll('#heatGrid .cellbtn').forEach(b=>{
      const r=DATA.heatmap.find(x=>x.competitor===b.dataset.c&&x.capability===b.dataset.k);b.classList.toggle('dim',!(r&&heatMatch(r)));});
    $('heatCount').textContent=`${rows.length} of ${DATA.heatmap.length} cells match`;
    $('heatTable').innerHTML=table(['ID','Name','Capability','Status','Evidence type','Evidence'],
      rows.map(r=>({k:1,a:`data-drill="cell|${esc(r.competitor)}|${esc(r.capability)}"`,c:[idName(r.competitor,'comp'),esc(r.name),esc(r.capability),badge(r.status),fmt(r.evidence_type),link(r.evidence_url,'link')]})),{filter:false});
  };
  ['fComp','fCap','fStatus','fEv'].forEach(i=>$(i).addEventListener('change',apply));
  $('fSearch').addEventListener('input',apply);
  $('fReset').addEventListener('click',()=>{['fComp','fCap','fStatus','fEv','fSearch'].forEach(i=>$(i).value='');apply();});
  $('heatGrid').addEventListener('click',e=>{
    const b=e.target.closest('.cellbtn');if(b)return drillCell(b.dataset.c,b.dataset.k);
    const t=e.target.closest('th.cap');if(t)drillCap(t.dataset.cap);});
  apply();
}

/* 3. Configurations */
function renderConfig(){
  const rows=DATA.configuration_comparison.map(c=>({c:[idName(c.id,'config'),esc(c.title),badge(c.status_label,c.status),c.measured?badge('MEASURED'):NA,
    num(c.precision,3),num(c.recall,3),num(c.f1,3),fmt(c.sample_size||null),num(c.latency_p95_ms,0,' ms'),num(c.cost_per_analysis_usd,3),
    esc(c.blocker||''),esc(c.minimum_action||''),esc((c.related_issues||[]).join(', '))]}));
  section('sec-config').innerHTML=
   `<p class="note">Protocol acceptance: precision lower 95% bound &ge; ${DATA.protocol.precision_lb}, recall lower 95% bound &ge; ${DATA.protocol.recall_lb}; thresholds not relaxed. ${esc(DATA.benchmark_summary)}</p>`+
   table(['Config','Description','Status','Measured','Precision','Recall','F1','n','Latency p95','Cost / analysis','Blocker','Minimum action','Issues'],rows)+
   `<p class="note">Configuration F sub-configs (documentation-only unless noted):</p>`+
   table(['Sub-config','Competitor','Execution status'],DATA.competitors.map(c=>({k:1,a:`data-drill="comp|${esc(c.id)}"`,c:[idName(c.id,'comp'),esc(c.name),badge(c.status_label,c.execution_status)]})),{filter:false,maxh:'260px'});
}

/* 3b. Config A exploratory phase comparison */
function renderConfigAPhases(){
  const P=DATA.config_a_phase_comparison;if(!P){section('sec-config-a-phases').innerHTML='<p class="na">N/A — Config A phase results not loaded.</p>';return;}
  const order=P.phase_order||[],labels=P.phase_labels||{};
  const head=['Metric',...order.map(k=>labels[k]||k)];
  const rows=(P.rows||[]).map(r=>({c:[esc(r.metric),...order.map(k=>{const v=(r.values||{})[k];return v==null||v===''?NA:esc(v);})]}));
  const breakdown=order.map(k=>{
    const ph=(P.phases||{})[k]||{};const b=ph.outcome_breakdown||{};
    if(!ph.available)return null;
    return `<div class="panel"><h3>${esc(labels[k]||k)} — root-cause breakdown</h3>`+
      kv(Object.entries(b).map(([kk,vv])=>[kk,vv==null?NA:esc(vv)]))+
      `<p class="note">Cases: ${fmt(ph.case_count)} · Indexed docs: ${fmt(ph.indexed_documents)} · Path: ${esc(ph.path||'missing')}</p></div>`;
  }).filter(Boolean).join('');
  const caseRows=[];
  order.forEach(k=>{
    const ph=(P.phases||{})[k]||{};
    (ph.cases||[]).forEach(c=>caseRows.push({c:[
      esc(labels[k]||k),esc(c.case_id),fmt(c.outcome),fmt(c.impact_count),
      c.citations_valid===true?badge('VERIFIED_SUPPORTED','true'):c.citations_valid===false?badge('VERIFIED_UNSUPPORTED','false'):badge('NOT_APPLICABLE','N/A'),
      fmt(c.claim_citation_valid)+'/'+fmt(c.claim_citation_total),fmt(c.latency_ms),fmt(c.citation_error)
    ]}));
  });
  section('sec-config-a-phases').innerHTML=
   `<p class="note">${esc(P.note||'')}</p>`+
   table(head,rows,{filter:false})+
   `<div class="grid2" style="margin-top:1rem">${breakdown||'<p class="na">No phase payloads available yet.</p>'}</div>`+
   `<h3 class="note" style="margin-top:1rem;text-transform:uppercase">Per-case evidence and prediction comparison</h3>`+
   (caseRows.length?table(['Phase','Case','Outcome','Impacts','Citations valid','Claim cite valid/total','Latency ms','Citation error'],caseRows,{maxh:'520px'}):'<p class="na">N/A — no case rows.</p>');
}

/* 4. Scenario matrix */
function renderScenario(){
  const rows=DATA.scenario_matrix.map(s=>({k:1,a:`data-drill="cap|${esc(s.capability)}"`,c:[esc(s.capability),
    (DATA.kernector[s.capability]?`${esc(DATA.kernector[s.capability].status)}`:NA),
    ...STATUS_ORDER.map(k=>esc(s.counts[k]||0)),
    idNames(s.supported_by,'comp'),badge(s.measured_status),stack(s.counts,STATUS_ORDER)]}));
  section('sec-scenario').innerHTML=
   `<p class="note">Each scenario is a capability under test. Counts summarise documentation evidence across competitors and are <b>not</b> a ranking. Measured outcome is BLOCKED for every scenario until eligible_core &ge; 30.</p>`+
   table(['Scenario (capability)','Kernector maturity (unmeasured)',...STATUS_ORDER.map(s=>s.replace('VERIFIED_','')),'Competitors with VERIFIED_SUPPORTED','Measured','Mix'],rows);
}

/* 5. Positioning */
function renderPositioning(){
  const rows=DATA.competitors.map(c=>({k:1,a:`data-drill="comp|${esc(c.id)}"`,c:[esc(c.id),esc(c.name),esc(c.priority),
    badge(c.status_label,c.execution_status),esc(c.counts.VERIFIED_SUPPORTED||0),esc(c.counts.VERIFIED_PARTIAL||0),esc(c.counts.VERIFIED_UNSUPPORTED||0),
    esc(c.counts.NOT_APPLICABLE||0),esc(c.counts.UNKNOWN||0),c.unknown_pct+'%',fmt(c.pricing_tier),esc(c.verified_regions),esc(c.named_customers),link(c.official_url,'site')]}));
  section('sec-positioning').innerHTML=
   `<p class="note">${esc(DATA.positioning_note)}</p>`+
   table(['ID','Competitor','Priority','Execution','Supported','Partial','Unsupported','N/A','UNKNOWN','UNKNOWN %','Pricing tier','Regions verified','Named customers','Site'],rows)+
   `<div class="panel" style="margin-top:1rem"><h3>Evidence gaps by competitor (UNKNOWN share — a gap indicator, not a quality score)</h3>${bars(DATA.competitors.map(c=>({label:c.id+' '+c.name,value:c.unknown_pct,text:c.unknown_pct+'% ('+(c.counts.UNKNOWN||0)+'/'+c.cells+')',cls:'UNKNOWN'})),{max:100})}</div>`;
}

/* 6. Regional */
function renderRegional(){
  const R=DATA.regional,regions=R.regions;
  const rows=R.matrix.map(m=>({k:1,a:`data-drill="comp|${esc(m.competitor)}"`,c:[`<b>${esc(m.competitor)}</b> ${esc(m.name)}`,...regions.map(r=>{const x=m.cells[r.id]||{};
    return `${badge(x.status||'UNKNOWN')}<div class="note">${esc(x.notes||'')} ${x.source_url?link(x.source_url,'src'):''}</div>`;})]}));
  const sum=regions.map(r=>({label:r.label,value:R.summary[r.id].verified,text:`${R.summary[r.id].verified} verified / ${R.summary[r.id].unknown} UNKNOWN`,cls:'VERIFIED_OFFICE_OR_PARTNER'}));
  section('sec-regional').innerHTML=
   `<p class="note">${esc(R.disclaimer)}</p><div class="grid2"><div class="panel"><h3>Competitors with verified presence per region (of ${DATA.competitors.length})</h3>${bars(sum,{max:DATA.competitors.length})}</div>
    <div class="panel"><h3>Region groups</h3>${kv(R.groups.map(g=>[g.label,esc(g.region_ids.join(', '))+` — ${g.verified_competitors} competitor(s) with verified presence`]))}</div></div>`+
   table(['Competitor',...regions.map(r=>r.label)],rows,{maxh:'640px'});
}

/* 7. Customers */
function renderCustomers(){
  const C=DATA.customers;
  const rows=C.rows.map(c=>({k:1,a:`data-drill="comp|${esc(c.competitor)}"`,c:[esc(c.company),esc(c.country),esc(c.region_group),esc(c.industry),`${esc(c.competitor)} ${esc(compName(c.competitor))}`,
    esc(c.use_case),esc(c.business_outcome),esc(c.paid_usage),link(c.source_url,'case study'),esc(c.kernector_opportunity)]}));
  const adopt=DATA.adoption.rows.map(r=>({k:1,a:`data-drill="comp|${esc(r.competitor)}"`,c:[`<b>${esc(r.competitor)}</b> ${esc(r.name)}`,...DATA.adoption.dimensions.map(d=>badge((r.cells[d]||{}).status||'UNKNOWN'))]}));
  section('sec-customers').innerHTML=
   `<p class="note">${esc(C.notes)}</p><div class="grid2"><div class="panel"><h3>Named customers by region group</h3>${bars(C.by_region.map(r=>({label:r.group,value:r.count,cls:'VERIFIED_CUSTOMERS'})))}</div>
    <div class="panel"><h3>Named customers by competitor</h3>${bars(C.by_competitor.map(r=>({label:r.competitor+' '+compName(r.competitor),value:r.count,cls:'VERIFIED_CUSTOMERS'})))}</div></div>`+
   table(['Company','Country','Region','Industry','Competitor','Use case','Outcome','Paid usage','Source','Kernector opportunity (hypothesis)'],rows)+
   `<h3 class="note" style="margin-top:1rem;text-transform:uppercase">Adoption evidence (documentation; measured=false)</h3><p class="note">${esc(DATA.adoption.disclaimer)}</p>`+
   table(['Competitor',...DATA.adoption.dimensions],adopt,{maxh:'420px'});
}

/* 8. Pricing */
function renderPricing(){
  const P=DATA.pricing;
  const rows=P.rows.map(r=>({k:1,a:`data-drill="comp|${esc(r.competitor)}"`,c:[`<b>${esc(r.competitor)}</b> ${esc(r.name)}`,fmt(r.pricing_evidence_tier),fmt(r.pricing_unit),fmt(r.currency),fmt(r.billing_period),
    fmt(r.free_or_community),fmt(r.self_hosted_licensing),fmt(r.byok_availability),fmt(r.trial_availability),badge(r.integration_effort),badge(r.switching_costs),fmt(r.notes),link(r.source_url,'source')]}));
  section('sec-pricing').innerHTML=
   `<p class="note">${esc(P.disclaimer)}</p><div class="grid2"><div class="panel"><h3>Pricing evidence tier</h3>${bars(P.tier_counts.map(t=>({label:t.tier,value:t.count,cls:t.tier==='published_list'?'VERIFIED_SUPPORTED':t.tier==='quote_only'?'VERIFIED_PARTIAL':t.tier==='unknown'?'UNKNOWN':'NOT_APPLICABLE'})))}</div>
    <div class="panel"><h3>TCO inputs available</h3>${kv(P.tco_inputs.map(t=>[t.input,esc(t.status)]))}</div></div>`+
   table(['Competitor','Evidence tier','Unit','Currency','Billing','Free / community','Self-hosted licensing','BYOK','Trial','Integration effort','Switching costs','Notes','Source'],rows,{maxh:'640px'});
}

/* 9. Advantage */
function renderAdvantage(){
  const A=DATA.advantage_matrix;
  const rows=A.rows.map(r=>[esc(r.claim),esc(r.kernector),esc(r.competitors)]);
  const kr=Object.entries(DATA.kernector).map(([k,v])=>({k:1,a:`data-drill="cap|${esc(k)}"`,c:[esc(k),esc(v.status),esc(v.notes||''),idNames((DATA.scenario_matrix.find(s=>s.capability===k)||{supported_by:[]}).supported_by,'comp')]}));
  section('sec-advantage').innerHTML=
   `<p class="note">${esc(A.note)} Kernector entries are maturity labels, not measured results; competitors are not ranked.</p>`+
   table(['Claim','Kernector','Competitor documentation'],rows,{filter:false})+
   `<h3 class="note" style="margin-top:1rem;text-transform:uppercase">Kernector capability maturity vs documented support</h3>`+
   table(['Capability','Kernector maturity','Notes','Competitors with VERIFIED_SUPPORTED'],kr);
}

/* 10. Market entry */
function renderMarketEntry(){
  const rows=DATA.market_entry.map(m=>[`<b>${esc(m.title)}</b><div class="note">${esc(m.id)}</div>`,idNames(m.existing_competitors,'comp'),esc(m.target_customer_segment),
    badge('PARTIAL',m.opportunity_class),esc(m.evidence_strength),esc(m.recommended_action),esc(m.verified_competitor_coverage),esc(m.verified_differentiation),
    esc(m.adoption_friction),esc(m.switching_costs),esc((m.distribution_channels||[]).join('; ')),esc(m.implementation_readiness),
    esc((m.remaining_validation||[]).join('; ')),esc(m.customer_willingness_to_pay)]);
  section('sec-market-entry').innerHTML=`<p class="note">${esc(DATA.market_entry_disclaimer)}</p>`+
   table(['Opportunity','Competitors','Segment','Class','Evidence strength','Action','Verified competitor coverage','Differentiation','Adoption friction','Switching costs','Channels','Readiness','Remaining validation','WTP'],rows,{maxh:'640px'});
}

/* 11. Evidence completeness */
function renderEvidence(){
  const E=DATA.evidence_completeness;
  const per=E.by_competitor.map(c=>({k:1,a:`data-drill="comp|${esc(c.competitor)}"`,c:[`<b>${esc(c.competitor)}</b> ${esc(c.name)}`,esc(c.cells),esc(c.verified),esc(c.unknown),c.completeness_pct+'%',esc(c.with_url),esc(c.customer_case_study),stack(c.counts,STATUS_ORDER)]}));
  const mat=E.by_matrix.map(m=>({label:m.matrix,value:m.completeness_pct,text:`${m.completeness_pct}% (${m.known}/${m.cells})`,cls:'VERIFIED_PARTIAL'}));
  const ev=E.by_evidence_type.map(m=>({label:m.type,value:m.count,cls:'DOCUMENTATION_VERIFIED'}));
  section('sec-evidence').innerHTML=
   `<p class="note">${esc(E.note)}</p><div class="grid2"><div class="panel"><h3>Completeness by matrix (non-UNKNOWN share)</h3>${bars(mat,{max:100})}</div>
    <div class="panel"><h3>Evidence type</h3>${bars(ev)}<p class="note">Hands-on verified cells: ${E.hands_on_cells}</p></div></div>`+
   table(['Competitor','Cells','Verified (non-UNKNOWN)','UNKNOWN','Completeness','Cells with URL','Customer case-study cells','Mix'],per,{maxh:'520px'})+
   `<h3 class="note" style="margin-top:1rem;text-transform:uppercase">Completeness by capability</h3>`+
   table(['Capability','Verified','UNKNOWN','Completeness'],E.by_capability.map(c=>({k:1,a:`data-drill="cap|${esc(c.capability)}"`,c:[esc(c.capability),esc(c.verified),esc(c.unknown),c.completeness_pct+'%']})),{maxh:'420px'});
}

/* 12. QA */
function renderQa(){
  section('sec-qa').innerHTML=DATA.strategic_qa.map((q,i)=>`<details class="qa"${i<2?' open':''}><summary>${esc(q.q)}</summary><div class="ans">${esc(q.a)}</div><div class="basis">Basis: ${esc(q.basis)}${q.status?' '+badge(q.status):''}</div></details>`).join('');
}

/* 13. Sources */
function renderSources(){
  const rows=DATA.sources.map(s=>({c:[link(s.url),esc(s.count),esc(s.sections.join(', ')),idNames(s.competitors,'comp')]}));
  section('sec-sources').innerHTML=`<p class="note">${DATA.sources.length} unique URLs. Click a URL to open in a new tab.</p>`+table(['URL','Citations','Used in','Competitors'],rows,{maxh:'640px'});
}

/* 14. Roadmap */
function renderRoadmap(){
  const rows=DATA.roadmap.map(r=>[esc(r.rank),`<b>${esc(r.title)}</b>`,esc(r.rationale),esc(r.dependency),esc((r.issues||[]).join(', ')),badge(r.status)]);
  const bvi=DATA.build_vs_integrate.map(r=>[esc(r.area),esc(r.recommendation),esc(r.basis)]);
  section('sec-roadmap').innerHTML=table(['#','Recommendation','Rationale','Dependency','Issues','Status'],rows,{filter:false})+
   `<h3 class="note" style="margin-top:1rem;text-transform:uppercase">Build vs integrate (documentation-backed)</h3>`+table(['Area','Recommendation','Basis'],bvi,{filter:false})+
   `<p class="note">${esc(DATA.roadmap_note)}</p>`;
}

[renderKpi,renderHeatmap,renderConfig,renderConfigAPhases,renderScenario,renderPositioning,renderRegional,renderCustomers,renderPricing,renderAdvantage,renderMarketEntry,renderEvidence,renderQa,renderSources,renderRoadmap].forEach(f=>{try{f();}catch(err){console.error(f.name,err);}});
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeDrawer();});
const links=[...document.querySelectorAll('nav.toc a')];
if('IntersectionObserver' in window){
  const io=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting){links.forEach(a=>a.classList.toggle('active',a.getAttribute('href')==='#'+e.target.id));}}),{rootMargin:'-20% 0px -70% 0px'});
  document.querySelectorAll('section.sec').forEach(s=>io.observe(s));
}
"""


def _json_payload(data: dict[str, Any]) -> str:
    # `</` escaped so embedded text can never terminate the <script> block.
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def render_html(data: dict[str, Any]) -> str:
    nav = "".join(f'<a href="#{sid}">{i}. {escape(title)}</a>' for i, (sid, title, _) in enumerate(SECTIONS, 1))
    legend = "".join(
        f'<span class="item"><span class="badge st-{sid}">{sid}</span>{escape(desc)}</span>' for sid, desc in STATUS_LABELS
    )
    sections = "".join(
        f'<section class="sec" id="{sid}"><h2>{i}. {escape(title)}</h2><p class="lede">{escape(lede)}</p>'
        f'<div id="body-{sid}"></div></section>'
        for i, (sid, title, lede) in enumerate(SECTIONS, 1)
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Kernector #734 Competitive Benchmark Dashboard</title>
<style>{_CSS}</style>
</head>
<body>
<header class="top">
  <h1>Kernector #734 Competitive Benchmark Dashboard</h1>
  <div class="sub">Verification {escape(str(data.get("verification_date")))} &middot; commit {escape(str(data.get("commit_sha", "unknown"))[:12])} &middot; Missing measurements are shown as N/A and never zero-filled &middot; Documentation evidence is not ranked</div>
  <div class="legend" id="status-legend" aria-label="Status legend">{legend}</div>
</header>
<nav class="toc" aria-label="Sections">{nav}</nav>
<main>{sections}</main>
<aside id="drawer" aria-label="Details"><div id="drawerBody"></div></aside>
<footer>Standalone dashboard &mdash; generated by regenerate_deliverables.py &mdash; no external requests.</footer>
<script>
const DATA = {_json_payload(data)};
{_JS}
</script>
</body>
</html>
"""
