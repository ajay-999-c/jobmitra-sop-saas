// Registration dashboard only; the unified directory uses the existing search service.
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const periods=[['ALL','All Time'],['TODAY','Today'],['WEEK','This Week'],['MONTH','This Month'],['YEAR','This Year'],['CUSTOM','Custom Date Range']];
export function registrationDate(value){if(!value)return 'Not recorded';const d=new Date(value);return Number.isNaN(d.valueOf())?'Not recorded':new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'}).format(d);}
export function installCandidateRegisters(native,root){
 const $=id=>root.getElementById(id),initial=()=>({period:'ALL',source:'',date_from:'',date_to:''});
 const state={dashboard:initial()},epochs={dashboard:0},last=new Map(),lastStatus=new Map();
 const style=document.createElement('style');style.textContent=`.candidate-reg-toolbar{display:flex;flex-wrap:wrap;gap:10px;align-items:end;padding:14px;margin-bottom:12px;border:1px solid #e3e8f0;border-radius:10px;background:#fff}.candidate-reg-toolbar .field{flex:1;min-width:145px}.candidate-reg-toolbar .control{min-height:36px;font-size:12px}.candidate-reg-toolbar [hidden]{display:none!important}.candidate-reg-toolbar .reg-custom{display:flex;flex-wrap:wrap;gap:8px;flex:2}.candidate-reg-status{font-size:12px;color:#68778d;padding:0 14px 10px}.candidate-reg-empty{padding:20px;color:#68778d}@media(max-width:650px){.candidate-reg-toolbar{padding:10px;gap:8px}.candidate-reg-toolbar .field{min-width:0;flex-basis:100%}.candidate-reg-toolbar .reg-custom{flex-basis:100%}}`;root.append(style);
 function toolbar(area){
  const s=state[area],prefix='reg-'+area;
  return `<form class="candidate-reg-toolbar" id="${prefix}-filters" aria-label="Candidate Dashboard filters"><div class="field"><label for="${prefix}-period">Date Added</label><select class="control" id="${prefix}-period">${periods.map(([v,t])=>`<option value="${v}" ${v===s.period?'selected':''}>${t}</option>`).join('')}</select></div><div class="field"><label for="${prefix}-source">Candidate Source</label><select class="control" id="${prefix}-source"><option value="">All Sources</option>${(native.snapshot.candidate_sources||[]).map(o=>`<option value="${o.value}" ${o.value===s.source?'selected':''}>${esc(o.label)}</option>`).join('')}</select></div><div class="reg-custom" ${s.period==='CUSTOM'?'':'hidden'}><div class="field"><label for="${prefix}-from">From date</label><input class="control" type="date" id="${prefix}-from" value="${s.date_from}"></div><div class="field"><label for="${prefix}-to">To date · inclusive</label><input class="control" type="date" id="${prefix}-to" value="${s.date_to}"></div></div><button class="btn primary" type="submit">Apply Filters</button><button class="btn outline" type="button" data-clear-register="${area}">Clear Filters</button></form><div class="candidate-reg-status" id="${prefix}-status" role="status" aria-live="polite"></div>`;
 }
 function bind(area){
  const prefix='reg-'+area,form=$(prefix+'-filters');
  const apply=()=>{const s=state[area];s.period=$(prefix+'-period').value;s.source=$(prefix+'-source').value;s.date_from=$(prefix+'-from').value;s.date_to=$(prefix+'-to').value;form.querySelector('.reg-custom').hidden=s.period!=='CUSTOM';if(s.period==='CUSTOM'&&(!s.date_from||!s.date_to||s.date_from>s.date_to)){$(prefix+'-status').textContent='Choose both dates in order. Both dates are included.';++epochs[area];return;}load(area);};
  form.onsubmit=e=>{e.preventDefault();apply();};form.onchange=apply;
  form.querySelector('[data-clear-register]').onclick=()=>{state[area]=initial();$(prefix+'-period').value='ALL';$(prefix+'-source').value='';$(prefix+'-from').value='';$(prefix+'-to').value='';form.querySelector('.reg-custom').hidden=true;load(area);};
 }
 async function load(area,{passive=false}={}){
  const epoch=++epochs[area],s=state[area],prefix='reg-'+area,status=$(prefix+'-status');if(!status)return;
  const query=new URLSearchParams({period:s.period});if(s.source)query.set('source',s.source);if(s.period==='CUSTOM'){if(!s.date_from||!s.date_to){status.textContent='Choose both dates.';return;}query.set('date_from',s.date_from);query.set('date_to',s.date_to);}
  if(!passive)status.textContent='Loading registrations…';
  try{
   const result=await native.api('/api/v12/approved/candidate-dashboard?'+query);
   if(epoch!==epochs[area]||!status.isConnected)return;
   const signature=JSON.stringify(result);if(passive&&last.get(area)===signature){const prior=lastStatus.get(area);if(prior&&status.textContent!==prior)status.textContent=prior;return;}last.set(area,signature);
   const linked=result.metrics.linked,unknown=result.metrics.missing_skills;
    const stats=[['Total Candidates (All Time)',result.total_candidates_all_time,'All registered candidates'],['Linked to a JD',linked,'Across active and archived requirements'],['New Candidates (Selected Period)',result.new_candidates_selected_period,'Date and source filters combined'],['Skills to enrich',unknown,'All profiles without recorded skills']];
    $('dashboardStats').innerHTML=stats.map(([label,n,sub])=>`<div class="box today-stat"><strong>${n}</strong><small>${esc(label)}</small><div class="help" style="margin-top:7px">${esc(sub)}</div></div>`).join('');
    $('recentCandidates').innerHTML=result.recent.map(c=>`<div class="recent-row"><div><strong>${esc(c.full_name)}</strong><small>${esc(c.job_title||'Job title not recorded')} · Registered ${esc(registrationDate(c.created_at))}</small></div><button type="button" class="btn tiny outline" data-open-history="${c.id}">View →</button></div>`).join('')||'<p class="candidate-reg-empty">No registrations match these filters.</p>';
    $('recentCandidates').closest('section').querySelector('h2').textContent='Recently registered candidates';
    $('dashboardAttention').innerHTML=`<div class="miniStat"><strong>${unknown}</strong><span>Profiles needing skills enrichment</span></div><div class="miniStat"><strong>${result.metrics.missing_salary}</strong><span>Expected salary not recorded</span></div>`;
    status.textContent=result.new_candidates_selected_period+' registrations · '+(result.calendar.start_date?result.calendar.start_date+' to '+result.calendar.end_date:'All Time')+' · Asia/Kolkata';lastStatus.set(area,status.textContent);
  }catch(error){if(epoch===epochs[area])status.textContent=error.message;}
 }
 function dashboard(options={}){if(!$('reg-dashboard-filters')){const host=document.createElement('div');host.innerHTML=toolbar('dashboard');$('dashboardStats').before(host);bind('dashboard');}return load('dashboard',options);}
 return{dashboard};
}
