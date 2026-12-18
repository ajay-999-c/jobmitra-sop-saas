import {searchRequest} from './search-request.mjs';

const tabs={recommended:'Recommended',linked:'In This JD',all:'All Candidates'};
const description={
 recommended:'Direct registrations first, then similar JDs and profile matches.',
 linked:'Confirmed members of this JD, including earlier stages and outcomes.',
 all:'Search the candidate directory, including profiles already linked to this JD.'
};
const defaults=()=>({q:'',source:'',previous:'',availability:''});

export function installPool(native,options,{esc,salaryLabel,experienceLabel,memberActions}){
 const request=searchRequest();
 let current;
 function reset(){
  request.invalidate();
  current=null;
 }
 function mount(host){
  const ctx=options.context(),id=String(ctx.job.id);
  if(!current||current.id!==id){
   reset();
   current={id,tab:'recommended',filters:defaults(),page:1,selected:new Map(),busy:false,owner:{}};
  }
  const s=current;
  s.host=host;
  const path=`/api/v12/approved/jobs/${id}/pool`;
  const live=()=>current===s&&s.host===host&&host.isConnected&&String(options.context().job.id)===id&&options.context().stage==='POOL';
  const eligible=p=>!options.context().disabled&&!p.linked&&!p.removed&&p.can_allocate;
  const badge=(label,tone='')=>`<span class="cp-chip ${tone}">${esc(label)}</span>`;
  const check=(key,label,checked)=>`<input type="checkbox" data-pick="${key}" aria-label="${esc(label)}" ${checked?'checked':''}>`;
  function row(p){
   const member=ctx.job.candidates.find(c=>String(c.id)===String(p.id));
   const initials=p.full_name.trim().split(/\s+/).slice(0,2).map(w=>w[0]).join('').toUpperCase();
   const prior=p.previous;
   const selected=s.selected.has(p.id);
   const locked=p.allocation_eligibility;
   const status=!p.can_allocate?badge(locked==='PLACED_LOCKED'?'Joined':locked==='SELECTED_ON_HOLD'?(p.current_stage==='Selected by Company'?'Selected':'Selected elsewhere'):'Unavailable','restricted'):
    p.availability==='TO_CONFIRM'?badge('To confirm','gold'):badge('Available','green');
   const tags=p.reasons.filter(r=>r!=='Similar JD'||p.priority===4).slice(0,1);
   const action=p.linked?`<button class="cp-link" data-clean-open-member="${p.id}" ${member?'':'disabled'}>${esc(p.current_stage)} →</button>${member?memberActions(member):''}`:
    p.removed?`<button class="btn small" data-restore="${p.id}" ${ctx.disabled||!p.can_allocate?'disabled':''}>Restore attachment</button>`:
    `<button class="btn cp-add" data-add="${p.id}" ${eligible(p)?'':'disabled'}>${p.can_allocate?'＋ Add to JD':'Not eligible'}</button>`;
   const details=[p.current_city,p.experience_years!=null?experienceLabel(p):'',p.expected_salary_inr!=null?salaryLabel(p):''].filter(Boolean);
   return `<tr data-row="${p.id}" class="${selected?'picked':p.priority===1?'direct':''}">
    <td>${eligible(p)?check(p.id,'Select '+p.full_name,selected):''}</td>
    <td><div class="cp-who"><span aria-hidden="true">${esc(initials)}</span><div><button class="cp-name" data-clean-profile="${p.id}">${esc(p.full_name)}</button>
     <small>${esc(details.join(' · '))}</small></div></div></td>
    <td>${esc(p.job_title||'Role not recorded')}<div>${p.skills.map(skill=>badge(skill,p.matched.includes(skill)?'match':'')).join('')}</div></td>
    <td>${badge(p.channel,'source')}${p.portal&&p.portal!==p.channel?badge(p.portal):''}${tags.map(t=>badge(t,p.priority===1?'gold':'match')).join('')}
    ${prior?`<small>${esc(prior.title)} · ${esc(prior.stage)}</small>`:''}</td>
    <td>${status}<button class="cp-link cp-history" data-history="${p.id}" aria-expanded="false">${p.active_count} active ${p.active_count===1?'JD':'JDs'} · History ▾</button></td>
    <td>${action}</td></tr>`;
  }
  function draw(){
   if(!live())return;
   const focus=options.root.activeElement,search=focus?.id==='cleanCandidateQuery',pos=focus?.selectionStart;
   const focusSelector=focus?.dataset?.filter?'[data-filter="'+focus.dataset.filter+'"]':focus?.dataset?.list?'[data-list="'+focus.dataset.list+'"]':null;
   const d=s.data,items=d?.items||[],ready=items.filter(eligible),pages=Math.max(1,Math.ceil((d?.total||0)/20));
   const select=(key,label,values)=>`<select aria-label="${label}" data-filter="${key}"><option value="">${label}</option>${values.map(([v,t])=>`<option value="${esc(v)}" ${s.filters[key]===String(v)?'selected':''}>${esc(t)}</option>`).join('')}</select>`;
   const sources=new Set([...(d?.sources||[]),s.filters.source].filter(Boolean));
   host.innerHTML=`<section class="section pipeline smart-pool" aria-label="Candidate Pool" aria-busy="${!!s.loading}">
    <div class="pipeline-top"><div><h2>Candidate Pool</h2><p>${description[s.tab]}</p></div>
    <button class="btn primary" id="registerPipelineCandidate" ${ctx.disabled?'disabled':''}>＋ Register Candidate</button></div>
    <div class="cp-tabs" role="group" aria-label="Candidate lists">${Object.entries(tabs).map(([k,label])=>`<button data-list="${k}" aria-pressed="${k===s.tab}">${label} <span>${d?.counts[k]??'–'}</span></button>`).join('')}</div>
    <div class="cp-filters">
    <label><svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg><input id="cleanCandidateQuery" aria-label="Search candidates" type="search" maxlength="500" placeholder="Search name, mobile, email, role or skills" value="${esc(s.filters.q)}"></label>
    ${select('source','All sources',[...sources].map(v=>[v,v]))}
    ${select('previous','All previous JDs',(d?.previous||[]).map(j=>[j.id,j.label]))}
    ${select('availability','Availability',[['eligible','Eligible to add'],['available','Available'],['confirm','To confirm'],['restricted','Restricted']])}
    <button class="cp-link" data-clear>Clear filters</button></div>
    <div class="cp-bar"></div>
    <div role="status" class="cp-status">${esc(s.error||(s.loading?'Loading candidates…':''))}${s.error?' <button class="cp-link" data-reload>Refresh</button>':''}</div>
    <div class="cp-wrap"><table><thead><tr><th>${ready.length?check('page','Select eligible candidates on this page',ready.every(p=>s.selected.has(p.id))):''}</th><th>Candidate</th><th>Role &amp; skills</th><th>Source / last JD</th><th>Availability</th><th>Action</th></tr></thead>
    <tbody>${items.map(row).join('')}</tbody></table></div>
    ${!items.length&&!s.loading&&!s.error?`<div class="empty"><strong>${s.tab==='recommended'?'No matching recommendations':'No candidates in this view'}</strong>${s.tab==='recommended'?'<button class="cp-link" data-list="all">Search All Candidates</button>':'Try a different filter.'}</div>`:''}
    <div class="cp-end"><span>${d?.total||0} profiles · ${ctx.job.candidates.length} linked to this JD</span>${pages>1?`<button class="btn small" data-page="-1" ${s.page===1?'disabled':''}>Previous</button> ${s.page} / ${pages} <button class="btn small" data-page="1" ${s.page>=pages?'disabled':''}>Next</button>`:''}</div></section>`;
   const section=host.querySelector('.smart-pool');
   section.inert=s.busy;
   section.querySelector('table').inert=!!s.loading;
   if(search){const next=section.querySelector('input[type=search]');next.focus({preventScroll:true});next.setSelectionRange(pos,pos);}
   else if(focusSelector)section.querySelector(focusSelector)?.focus({preventScroll:true});
   function bar(){
    const count=s.selected.size;
    section.querySelector('.cp-bar').innerHTML=count?`<strong>${count} candidate${count===1?'':'s'} selected</strong><button class="cp-link" data-unpick>Clear selection</button><button class="btn primary" data-bulk>Add Selected to JD</button>`:'';
    const all=section.querySelector('[data-pick=page]');
    const n=ready.filter(p=>s.selected.has(p.id)).length;
    if(all){all.indeterminate=n>0&&n<ready.length;all.checked=n===ready.length;}
    section.querySelectorAll('tbody [data-pick]').forEach(box=>{
     box.checked=s.selected.has(Number(box.dataset.pick));
     box.closest('tr').classList.toggle('picked',box.checked);
    });
   }
   bar();
   section.onkeydown=e=>{
    if(e.target.id==='cleanCandidateQuery'&&e.key==='Enter'){e.preventDefault();load();}
   };
   section.oninput=e=>{
    if(e.target.id!=='cleanCandidateQuery')return;
    s.filters.q=e.target.value;s.page=1;s.selected.clear();bar();
    section.querySelector('tbody').inert=true;
    request.later(()=>load());
   };
   section.onchange=e=>{
    const {filter,pick}=e.target.dataset;
    if(filter){s.filters[filter]=e.target.value;s.page=1;s.selected.clear();load();return;}
    if(!pick)return;
    const changes=ready.filter(p=>pick==='page'||p.id===Number(pick));
    const next=new Map(s.selected);
    for(const p of changes)if(e.target.checked)next.set(p.id,p.full_name);else next.delete(p.id);
    if(next.size>100)options.toast('Select up to 100 candidates at a time.');else s.selected=next;
    bar();
   };
   section.onclick=e=>{
    const b=e.target.closest('button');if(!b||b.disabled||s.busy)return;
    const a=b.dataset;
    if(a.history)return void showHistory(b);
    if(a.add||a.bulk!==undefined)return void add(a.add?[Number(a.add)]:[...s.selected.keys()],!a.add);
    if(a.restore)return void native.run(async()=>{await native.authorize();await native.correctAttachment(ctx.job,ctx.job.removedCandidates.find(m=>String(m.id)===a.restore),'RESTORE');await native.refreshJD(id,{force:true});},options.toast);
    if(a.unpick!==undefined){s.selected.clear();bar();return;}
    if(a.list){s.tab=a.list;s.page=1;s.selected.clear();}
    else if(a.page)s.page+=Number(a.page);
    else if(a.clear!==undefined){s.filters=defaults();s.page=1;s.selected.clear();}
    else if(a.reload===undefined)return;
    load();
   };
  }
  async function showHistory(b){
   const tr=b.closest('tr');
   if(b.getAttribute('aria-expanded')==='true'){
    tr.nextElementSibling?.remove();b.setAttribute('aria-expanded','false');return;
   }
   b.setAttribute('aria-expanded','true');
   const detail=document.createElement('tr');detail.className='cp-detail';
   const cell=detail.insertCell();cell.colSpan=6;cell.textContent='Loading history…';tr.after(detail);
   try{
    const data=await native.api('/api/v12/approved/candidates/'+b.dataset.history+'/pool-history');
    const lines=data.jobs.map(j=>[j.company_name,j.title,j.stage,j.active?'Active':j.status==='CLOSED'?'Closed':''].filter(Boolean).join(' · '));
    if(data.method)lines.push('Registered via '+data.method);
    for(const app of data.applications)lines.push(['Gmail Inbox',app.source,app.original&&app.original!==app.source?'Originally '+app.original:'',app.role].filter(Boolean).join(' · '));
    cell.innerHTML=lines.map(t=>`<div>${esc(t)}</div>`).join('')||'No recorded JD history.';
   }catch(error){cell.textContent=error.message;}
  }
  async function add(ids,bulk){
   if(!live()||!ids.length||s.busy||s.loading||options.context().disabled)return;
   if(bulk&&!confirm(`Add ${ids.length} selected candidate${ids.length===1?'':'s'} to ${ctx.job.title} at ${ctx.job.company}?`))return;
   const y=window.scrollY;
   s.busy=true;s.error='';request.invalidate();draw();
   let committed=false;
   try{
    const actor_name=await native.authorize();
    if(!live()||options.context().disabled)return;
    const result=await native.api(path,{candidate_ids:ids,actor_name},'POST',s.owner,'assign:'+ids.join(','));
    committed=true;s.owner={};
    ids.forEach(cid=>s.selected.delete(cid));
    await native.refreshJD(id,{force:true});
    options.toast(`${result.added.length} added to JD${result.skipped.length?' · '+result.skipped.length+' already recorded':''}`);
   }catch(error){
    s.error=committed?'Saved. Refresh the JD to see updated counts.':error.message;
   }finally{
    s.busy=false;
    if(s===current){
     if(!s.error&&committed){s.snapshot=null;s.scroll=y;}
     if(s.host.isConnected)mount(s.host);
    }
   }
  }
  async function load(){
   if(!live())return;
   const ticket=request.begin(),snapshot=native.snapshot,params=new URLSearchParams({tab:s.tab,page:s.page});
   for(const [k,v] of Object.entries(s.filters))if(v)params.set(k,v);
   s.error='';s.loading=true;s.snapshot=snapshot;
   if(s.shown!==s.tab&&s.data)s.data={...s.data,items:[]};
   draw();
   try{
    const data=await native.api(path+'?'+params);
    if(!request.current(ticket)||!live())return;
    s.page=data.page;s.data=data;s.shown=s.tab;
    for(const p of data.items)if(!eligible(p))s.selected.delete(p.id);
   }catch(error){if(request.current(ticket)){s.error=error.message;s.data=null;}}
   finally{
    if(request.current(ticket)&&live()){
     s.loading=false;draw();
     if(s.scroll!=null){window.scrollTo({top:s.scroll,behavior:'instant'});s.scroll=null;}
    }
   }
  }
  if(!s.busy&&(s.snapshot!==native.snapshot||s.loading))void load();else draw();
 }
 return {mount,reset};
}
