import {registrationDate} from './candidate-registers.mjs';
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function directoryQuery(root,match,page=1,pageSize=20){
 const $=id=>root.getElementById(id),query=new URLSearchParams({keywords:$('query').value,identity_lookup:'true',match:match==='all'?'ALL':'ANY',salary_period:$('salaryPeriod').value,salary_basis:$('salaryBasis').value==='ANY'?'INDICATIVE':$('salaryBasis').value,sort:$('sort').value,page,page_size:pageSize,period:$('directoryPeriod').value,include_inactive:String($('includeInactive').checked)});
 for(const [id,key]of [['location','location'],['expMin','experience_min'],['expMax','experience_max'],['minSalary','salary_min'],['maxSalary','salary_max'],['notice','max_notice_days'],['directorySource','source']])if($(id).value!=='')query.set(key,$(id).value);
 for(const [id,key]of [['unknownExp','include_unknown_experience'],['unknownSalary','include_unknown_salary'],['unknownNotice','include_unknown_notice']])query.set(key,String($(id).checked));
 if($('availability').value)query.set('availability',({'Available':'AVAILABLE','To confirm':'TO_CONFIRM','Unavailable':'UNAVAILABLE'})[$('availability').value]);
 if($('directoryPeriod').value==='CUSTOM'){query.set('date_from',$('directoryFrom').value);query.set('date_to',$('directoryTo').value);}
 return query;
}
// Refresh the existing presentation model from the requested server page.
export function candidateResult(row,base={}){
 const salary=prefix=>row[prefix+'_salary_inr']==null?null:{amount:row[prefix+'_salary_inr'],period:row[prefix+'_salary_period'],basis:row[prefix+'_salary_basis']||'UNKNOWN'};
 return {...base,id:String(row.id),code:row.candidate_code,name:row.full_name,phone:row.phone,email:row.email,title:row.job_title||'',location:row.current_city||'',preferredLocations:row.preferred_cities||[],years:row.experience_years,education:row.qualification||'',skills:row.skills||[],summary:row.professional_summary||'',employer:row.current_employer||'',salary:salary('expected'),currentSalary:salary('current'),notice:row.notice_days,noticeText:row.notice_period_text||base.noticeText||'',source:row.source_original||row.source,availability:({AVAILABLE:'Available',TO_CONFIRM:'To confirm',UNAVAILABLE:'Unavailable'})[row.availability],created:row.created_at,updated:row.updated_at,eligibility:row.allocation_eligibility,canAllocate:row.can_allocate,tone:base.tone||'blue',resumeVersions:base.resumeVersions||[],parsedVersions:base.parsedVersions||[],extraProfile:base.extraProfile||{},active:!!row.is_active};
}
export function installCandidateDirectory(native,root,{match,onPage,profile,active}){
 const $=id=>root.getElementById(id);let page=1,pageSize=20,epoch=0,loading=false,loaded=false,timer;
 const filters=document.createElement('div');filters.className='candidate-directory-filters';filters.innerHTML=`<div class="field"><label for="directoryPeriod">Date Added</label><select class="control" id="directoryPeriod">${[['ALL','All Time'],['TODAY','Today'],['WEEK','This Week'],['MONTH','This Month'],['YEAR','This Year'],['CUSTOM','Custom Date Range']].map(([v,t])=>`<option value="${v}">${t}</option>`).join('')}</select></div><div class="field"><label for="directorySource">Candidate Source</label><select class="control" id="directorySource"><option value="">All Sources</option>${(native.snapshot.candidate_sources||[]).map(s=>`<option value="${s.value}">${esc(s.label)}</option>`).join('')}</select></div><div class="field" data-directory-date hidden><label for="directoryFrom">From date</label><input type="date" class="control" id="directoryFrom"></div><div class="field" data-directory-date hidden><label for="directoryTo">To date · inclusive</label><input type="date" class="control" id="directoryTo"></div><label class="check"><input id="includeInactive" type="checkbox" checked> Include inactive profiles</label>`;
 $('filtersPanel').append(filters);
 const style=document.createElement('style');style.textContent='.candidate-directory-filters{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;border-top:1px solid #e5e9f0;margin-top:12px;padding-top:12px}.candidate-directory-filters [hidden]{display:none!important}.directory-pages{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;padding:14px 0}.directory-pages .control{width:auto}.candidate-action [data-directory-profile]{max-width:100%;white-space:normal;overflow-wrap:anywhere}.directory-record-meta{font-size:11px;color:#6b7e94;margin-top:7px}@media(max-width:650px){.candidate-action{flex-wrap:wrap;min-width:0}.candidate-directory-filters{grid-template-columns:1fr}.directory-pages{font-size:12px}}';root.append(style);
 const pager=document.createElement('div');pager.className='directory-pages';pager.setAttribute('aria-label','Candidate directory pagination');$('resultsList').after(pager);
 for(const element of filters.querySelectorAll('select,input'))element.onchange=()=>{filters.querySelectorAll('[data-directory-date]').forEach(n=>n.hidden=$('directoryPeriod').value!=='CUSTOM');void load(true);};
 $('query').addEventListener('input',()=>{clearTimeout(timer);++epoch;timer=setTimeout(()=>void load(true),300);});
 function reset(){page=1;$('directoryPeriod').value='ALL';$('directorySource').value='';$('directoryFrom').value='';$('directoryTo').value='';$('includeInactive').checked=true;$('sort').value='registered';filters.querySelectorAll('[data-directory-date]').forEach(n=>n.hidden=true);}
 function decorate(){
  for(const card of root.querySelectorAll('#resultsList [data-candidate]')){
   const id=card.dataset.candidate,row=currentRows.get(id);if(!row)continue;
   const meta=document.createElement('div');meta.className='directory-record-meta';meta.textContent='Added '+registrationDate(row.created_at)+' · '+(native.snapshot.candidate_sources?.find(s=>s.value===row.source)?.label||row.source)+(row.is_active?'':' · Inactive');card.querySelector('.candidate-details').append(meta);
   const button=document.createElement('button');button.type='button';button.className='btn tiny outline';button.textContent='Full Candidate Profile';button.dataset.directoryProfile=id;card.querySelector('.candidate-action').append(button);
   card.addEventListener('keydown',event=>{if(event.target.closest('[data-directory-profile]'))event.stopImmediatePropagation();},true);
   card.addEventListener('click',event=>{const control=event.target.closest('[data-directory-profile]');if(control){event.stopImmediatePropagation();profile(control.dataset.directoryProfile);}},true);
  }
 }
 let currentRows=new Map(),lastPage;
 async function load(resetPage=true,{passive=false}={}){
  clearTimeout(timer);timer=null;if(resetPage)page=1;const token=++epoch;loading=false;pager.removeAttribute('aria-busy');if(!active())return;
  if($('directoryPeriod').value==='CUSTOM'&&(!$('directoryFrom').value||!$('directoryTo').value||$('directoryFrom').value>$('directoryTo').value)){$('resultExplain').textContent='Choose both dates in order. Both dates are included.';return;}
  loading=true;if(!passive){pager.setAttribute('aria-busy','true');$('resultExplain').textContent='Loading candidates…';}
  try{
   const data=await native.api('/api/v12/approved/search?'+directoryQuery(root,match(),page,pageSize));
   if(token!==epoch||!active())return;
   const signature=JSON.stringify(data);if(loaded&&lastPage===signature){if($('resultExplain').textContent)$('resultExplain').textContent='';return;}native.adoptCandidates(data.items,data);lastPage=signature;
   if(token!==epoch||!active())return;
   if(page>data.pages){page=data.pages;return load(false);}
   currentRows=new Map(data.items.map(r=>[String(r.id),r]));onPage(data.items,data);loaded=true;
   pager.innerHTML=`<button type="button" class="btn tiny outline" data-directory-page="previous" ${page<=1?'disabled':''}>Previous</button><span>Page ${data.page} of ${data.pages}</span><label>Per page <select class="control" aria-label="Candidates per page">${[20,50,100].map(n=>`<option ${n===pageSize?'selected':''}>${n}</option>`).join('')}</select></label><button type="button" class="btn tiny outline" data-directory-page="next" ${page>=data.pages?'disabled':''}>Next</button>`;
   pager.querySelectorAll('[data-directory-page]').forEach(b=>b.onclick=()=>{page+=b.dataset.directoryPage==='next'?1:-1;void load(false);});pager.querySelector('select').onchange=e=>{pageSize=Number(e.target.value);void load(true);};
  }catch(error){if(error.code==='STALE_READ'&&token===epoch&&active())return load(false,{passive});if(token===epoch)$('resultExplain').textContent=error.userFacing?error.message:'Candidates could not be loaded. Your filters are preserved.';}
  finally{if(token===epoch){loading=false;pager.removeAttribute('aria-busy');}}
 }
 return{load,reset,decorate,get loaded(){return loaded;},get loading(){return loading;},get pending(){return !!timer;},suspend(){clearTimeout(timer);timer=null;++epoch;loading=false;pager.removeAttribute('aria-busy');}};
}
