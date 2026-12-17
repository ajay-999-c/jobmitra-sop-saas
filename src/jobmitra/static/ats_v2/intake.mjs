import {uuid} from './crypto.mjs';
const $=id=>document.getElementById(id);
const make=(tag,value,cls)=>{
  const e=document.createElement(tag);
  if(value!=null)e.textContent=value;
  if(cls)e.className=cls;
  return e;
};
const show=(id,value)=>{$(id).textContent=value};
const display=s=>s?.toLowerCase().replaceAll('_',' ').replace(/^./,c=>c.toUpperCase())||'—';
const date=n=>new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric',hour:'numeric',minute:'2-digit'}).format(new Date(n));
const format=v=>Array.isArray(v)?v.join(', '):String(v??'');
const notify=(s,error=false)=>{show('notice',s);$('notice').hidden=!s;$('notice').className=error?'bad':'good'};
const fail=e=>notify(e.message,true);
const choices=(id,values,blank)=>$(id).replaceChildren(...(blank?[new Option(blank,'')]:[]),...values.map(v=>new Option(v.includes('_')?display(v):v,v)));
const button=(text,click)=>{const b=make('button',text);b.onclick=click;return b};
const titles={total:'Total Applications',new:'New Candidates',existing:'Existing Candidates',possible:'Possible Duplicates',pending:'Pending Review',added:'Added to JD',held:'On Hold',failed:'Processing Failed'};
const names={phone:'Mobile',alternative_phone:'Alternative mobile',experience_years:'Total experience (years)',relevant_experience:'Relevant experience (years)',notice_days:'Notice (days)',current_salary_inr:'Current salary (₹)',expected_salary_inr:'Expected salary (₹)',external_id:'Portal application ID',candidate_code:'Existing ATS code'};
const terminal=['NOT_A_CANDIDATE','REJECTED_FOR_JD','ADDED_TO_JD'];
let page=1,list,record,selectedJD,baseline={},saving=false,requestNumber=0;
async function api(path='',payload,key=uuid()){
  const headers={'X-Jobmitra-UI':'1'};
  if(payload)Object.assign(headers,{'Content-Type':'application/json','Idempotency-Key':key});
  const r=await fetch('/api/v12/intake'+path,{method:payload?'POST':'GET',headers,cache:'no-store',body:payload?JSON.stringify(payload):undefined});
  const data=await r.json();
  if(!r.ok){
    const fields=(data.fields||[]).map(path=>display(path.at(-1))).join(', ');
    throw Error([data.detail||'Operation failed. Reload the application.',fields].filter(Boolean).join(' · '));
  }
  return data;
}
async function browse(number=1){
  const version=++requestNumber;
  const params=new URLSearchParams(new FormData($('filters')));
  params.set('page',number);
  const data=await api('?'+params);
  if(version!==requestNumber)return;
  if(!list){
    choices('source',data.sources,'All sources');
    choices('status',['PENDING_REVIEW','DUPLICATE_REVIEW','ON_HOLD','SAVED_TO_DATABASE',...terminal,'PROCESSING_FAILED'],'All statuses');
    choices('dup',['NEW_CANDIDATE','EXISTING_CANDIDATE','POSSIBLE_DUPLICATE','CONFLICTING_IDENTITY'],'All identities');
    choices('category',data.categories);choices('channel',data.sources);
  }
  list=data; page=number;
  $('summary').replaceChildren(...Object.entries(titles).map(([k,v])=>{
    const c=make('div',v,'metric');c.append(make('b',list.summary[k]));return c;
  }));
  $('rows').replaceChildren(...list.items.map(r=>{
    const f=r.fields,j=r.best,tr=make('tr');
    const name=make('td');name.append(make('b',f.full_name||display(r.category)),make('small',display(r.status)));
    const action=make('td');
    action.append(r.status==='PROCESSING_FAILED'?button('Retry',()=>process(r)):button(terminal.includes(r.status)?'View':'Review',()=>open(r.id).catch(fail)));
    tr.append(name,...[f.applied_role,f.experience_years!=null?Number(f.experience_years.toFixed(2)):null,f.current_city,r.source,date(r.received),r.resume?'Available':'—',list.categories.slice(0,4).includes(r.category)?display(r.duplicate):'—',j?.title,j?.score!=null?j.score+'/100':'—'].map(t=>make('td',t??'—')),action);
    return tr;
  }));
  $('empty').hidden=!!data.items.length;
  show('pages',data.total+' applications · Page '+page+' of '+Math.max(1,Math.ceil(data.total/25)));
  $('prev').disabled=page===1;$('next').disabled=page*25>=data.total;
}
async function process(row){
  $('process').disabled=true;
  try{
    let total=0,failed=0,result;
    do{
      notify('Processing saved local emails… '+total+' reviewed for intake.');
      result=await api('/process'+(row?'?retry='+row.id+'&revision='+row.revision:''),{});
      total+=result.processed;failed+=result.failed;
    }while(result.more && result.processed);
    await browse();
    notify(total+' review records processed · '+failed+' failed. No Gmail sync or registration was requested.');
  }catch(e){fail(e)}finally{$('process').disabled=false}
}
function original(r){
  const m=r.message;
  $('original').replaceChildren(make('b',m.subject||'(No subject)'),make('p',m.sender_name+' <'+m.sender+'>'),make('small',date(m.received)+' IST'),make('pre',m.body||'(Empty message)'));
  $('files').replaceChildren();
  if(!r.item.files.length)$('files').append(make('small','No attachments'));
  const select=make('select');select.id='attachment';select.append(new Option('Do not attach a resume',''));
  for(const f of r.item.files){
    const card=make('div',null,'file');
    card.append(make('b',f.filename),make('small',display(f.review)+' · '+Math.ceil(f.size/1024)+' KB · '+f.validation));
    if(['RESUME','AMBIGUOUS'].includes(f.review)){
      if(!r.item.multiple||r.item.suggested_file===f.id)select.append(new Option(f.filename+' · #'+f.id,f.id));
      card.append(button('Preview text',async()=>{
        try{
          const data=await api('/'+r.id+'/preview/'+f.id);
          show('previewText',data.text||display(data.status));$('preview').showModal();
        }catch(e){fail(e)}
      }));
    }
    $('files').append(card);
  }
  if(r.item.multiple)$('files').append(make('p','Multiple resumes. Verify the person and explicitly choose the file for this record.','warn'));
  if(r.item.suggested_file)$('files').append(make('small','Extracted from attachment #'+r.item.suggested_file));
  if(r.item.draft?.attachment_id)select.value=r.item.draft.attachment_id;
  select.setAttribute('aria-label','Resume to save');$('files').append(select);
  const version=button('Save New Resume Version',()=>confirmAction('resume'));
  version.dataset.action='resume';$('files').append(version);
  $('log').replaceChildren(...r.history.map(h=>make('p',date(h.recorded)+' · '+h.actor+' · '+display(h.action)+(h.job_id?' · JD #'+h.job_id:''))));
}
function renderFields(r){
  const item=r.item;
  $('category').value=item.category;$('channel').value=item.source;
  show('signals',[item.original?.source,...item.signals].filter(Boolean).join(' · ')||'No clear application signal');
  $('verified').checked=false;$('reason').value=item.draft?.resolution||'';baseline={};
  $('fields').replaceChildren(...list.fields.map(k=>{
    const div=make('div'),label=make('label',names[k]||display(k));
    const input=make(k.endsWith('_period')||k.endsWith('_basis')?'select':'input');
    input.id='f_'+k;label.htmlFor=input.id;
    if(input.tagName==='SELECT'){
      const options=k.endsWith('_period')?['MONTHLY','ANNUAL']:['CTC','GROSS','IN_HAND','UNKNOWN'];
      input.append(new Option('Unknown',''),...options.map(v=>new Option(display(v),v)));
    }
    input.value=baseline[k]=format(item.fields[k]);input.placeholder='Missing';
    if(list.core.includes(k)){
      const check=make('input');check.type='checkbox';check.value=k;check.className='approve';
      check.setAttribute('aria-label','Update '+label.textContent);check.title='Approve this change on an existing profile';
      div.append(check);
    }
    div.append(label,input);
    const evidence=item.evidence[k]||[];
    if(evidence.length||k in item.corrections){
      const notes=make('details'),conflict=evidence.some(e=>e.conflict);
      notes.append(make('summary',(conflict?'Conflict · ':'')+(k in item.corrections?'Reviewer edit':evidence[0].source+' · '+evidence[0].confidence),conflict?'warn':''));
      for(const e of evidence)notes.append(make('p',e.source+' · '+e.confidence+' · '+e.raw+' → '+format(e.value)));
      div.append(notes);
    }
    return div;
  }));
}
function current(){
  const cid=Number(document.querySelector('input[name=existing]:checked')?.value);
  return record.comparison.matches.find(m=>m.id===cid);
}
function matches(r){
  const c=r.comparison;
  show('identity',display(c.status));
  $('comparison').replaceChildren();
  for(const p of c.previous)$('comparison').append(make('small','Application #'+p.id+' · '+display(p.status)+' · '+p.reasons.join(', ')));
  for(const m of c.matches){
    const card=make('div',null,'existing'),choice=make('input'),label=make('label',null,'line');
    choice.type='radio';choice.name='existing';choice.value=m.id;
    choice.checked=r.candidate_id===m.id;choice.onchange=()=>jobs();
    label.append(choice,m.profile.full_name+' · '+m.profile.candidate_code);
    card.append(label,make('small',m.reasons.join(', ')+' · '+display(m.allocation_eligibility)));
    const details=make('details');details.append(make('summary','Compare profile and memberships'));
    for(const [k,v] of Object.entries(m.profile))if(format(v))details.append(make('p',(names[k]||display(k))+' · '+format(v)));
    for(const j of m.memberships)details.append(make('p',j.jd_code+' · '+j.title+' · '+display(j.stage_code)+(j.attachment_removed?' (removed)':'')));
    card.append(details);$('comparison').append(card);
  }
}
function jobs(){
  const person=current(),query=$('search').value.toLowerCase();
  const names=j=>[j.jd_code,j.title,j.company_name,j.location].filter(Boolean).join(' · ');
  const options=record.jobs.filter(j=>names(j).toLowerCase().includes(query));
  $('manual').replaceChildren(new Option('Choose a JD',''),...options.map(j=>new Option(names(j),j.id)));
  $('manual').value=selectedJD||'';
  const suggested=record.jobs.filter(j=>j.suggest).slice(0,5);
  $('suggestions').replaceChildren(...suggested.map(j=>{
    const b=button('',()=>{selectedJD=j.id;$('search').value='';jobs()});
    b.className='match';b.setAttribute('aria-pressed',String(j.id===selectedJD));
    b.append(make('b',j.score+'/100'),j.title,make('small',j.jd_code+' · '+j.company_name),make('small','Evidence coverage '+j.coverage+'%'+(j.exact_reference?' · Exact reference':'')));
    return b;
  }));
  if(!suggested.length)show('suggestions','No role or skill evidence. Review active JDs manually.');
  const j=record.jobs.find(j=>j.id===selectedJD);
  const info=$('evaluation');info.replaceChildren();
  if(!j)return;
  const member=person?.memberships.find(m=>m.job_id===j.id);
  info.append(make('b',names(j)),make('p','Match '+j.score+'/100 · Evidence coverage '+j.coverage+'%'),
    make('p',person?(member?'Already associated · '+display(member.stage_code):display(person.allocation_eligibility)):'Eligibility will be checked at save.',member||person?.can_allocate===false?'warn':'muted'),
    make('p','Matching skills · '+(j.matched.join(', ')||'—')),make('p','Missing skills · '+(j.missing.join(', ')||'—')));
  for(const [k,v] of Object.entries(j.factors))info.append(make('p',display(k)+' · '+(v==null?'Unknown':v===false||v===0?'Mismatch':v===true||v===1?'Match':'Partial'),v==null?'muted':v?'good':'warn'));
  if(j.conflicts.length)info.append(make('p','Check requirements · '+j.conflicts.join(', '),'warn'));
}
async function open(id){
  const ticket=++requestNumber,r=await api('/'+id);
  if(ticket!==requestNumber)return;
  notify('');record=r;selectedJD=r.jobs.find(j=>j.id===r.item.draft?.job_id)?.id??null;$('search').value='';
  $('queue').hidden=true;$('review').hidden=false;
  show('name',r.item.fields.full_name||'Application #'+id);show('stage',display(r.status));
  original(r);renderFields(r);matches(r);jobs();
  for(const b of document.querySelectorAll('[data-action]'))b.disabled=terminal.includes(r.status);
  for(const panel of document.querySelectorAll('.pane'))panel.scrollTop=0;
  window.scrollTo(0,0);
}
function payload(action){
  const changes={};
  for(const k of list.fields)if($('f_'+k).value!==baseline[k])changes[k]=$('f_'+k).value;
  const person=current();
  return {action,revision:record.revision,actor_name:$('actor').value.trim(),confirmed:false,
    changes,category:$('category').value,source:$('channel').value,job_id:selectedJD,
    candidate_id:person?.id,profile_revision:person?.revision,resolution:$('reason').value,
    attachment_id:Number($('attachment').value)||null,notice_verified:$('verified').checked,
    approved:[...document.querySelectorAll('.approve:checked')].map(i=>i.value)};
}
let pending;
function confirmAction(action){
  if(saving)return;
  const d=payload(action);
  if(!d.actor_name){notify('Enter your reviewer name first.',true);$('actor').focus();return}
  if(['add','reject'].includes(action)&&!selectedJD){notify('Choose a JD first.',true);return}
  const job=record.jobs.find(j=>j.id===selectedJD);
  const actionName=document.querySelector('[data-action="'+action+'"]').textContent;
  const effects=['draft','hold','non_candidate'].includes(action)?'Only this intake record changes.':
    (d.candidate_id?'Use existing profile '+current().profile.candidate_code:'Register a candidate in the talent pool')+
    (action==='add'?'\nAdd to the initial pool for '+job.jd_code+' · '+job.title:'')+
    (action==='reject'?'\nDecline for '+job.jd_code+' only. Keep the candidate and prior memberships.':'')+
    (action==='update'?'\nUpdate only '+d.approved.join(', '):'')+
    (d.attachment_id?'\nSave attachment #'+d.attachment_id+' as a resume version.':'');
  show('question',actionName+' · '+($('f_full_name').value||'Application #'+record.id)+'\n'+effects);
  pending={id:record.id,data:{...d,confirmed:true},key:uuid()};
  $('confirm').showModal();
}
$('approve').onclick=async()=>{
  if(saving)return;
  saving=true;$('approve').disabled=true;
  const {id,data,key}=pending;
  try{
    await api('/'+id+'/decision',data,key);$('confirm').close();
    const nextIndex=list.items.findIndex(r=>r.id===id)+1;
    const actionable=r=>['PENDING_REVIEW','DUPLICATE_REVIEW'].includes(r.status);
    let next=list.items.slice(nextIndex).find(actionable);
    if(data.action==='next'&&!next&&page*25<list.total){
      await browse(page);
      next=list.items.slice(nextIndex-1).find(r=>r.id!==id&&actionable(r));
      if(!next&&page*25<list.total){
        await browse(page+1);
        next=list.items.find(actionable);
      }
    }
    if(data.action==='next'&&next)await open(next.id);
    else if(['draft','link','update','resume','talent'].includes(data.action))await open(id);
    else await back();
    notify('Decision saved for application #'+id+'.');
  }catch(e){$('confirm').close();fail(e)}
  finally{saving=false;$('approve').disabled=false}
};
async function back(){
  $('queue').hidden=false;$('review').hidden=true;record=null;notify('');
  await browse(page);
}
$('check').onclick=async()=>{
  try{
    const d=payload('draft');d.actor_name||='Preview';
    const fresh=await api('/'+record.id+'/check',d);
    if(record?.id!==fresh.id)return;
    record=fresh;matches(record);jobs();notify('Matches refreshed. Edits have not been saved.');
  }catch(e){fail(e)}
};
for(const b of document.querySelectorAll('[data-action]'))b.onclick=()=>confirmAction(b.dataset.action);
$('cancel').onclick=()=>$('confirm').close();
$('close').onclick=()=>$('preview').close();
$('search').oninput=jobs;
$('manual').onchange=()=>{selectedJD=Number($('manual').value)||null;jobs()};
$('back').onclick=()=>back().catch(fail);
$('process').onclick=()=>process();
$('filters').onsubmit=e=>{e.preventDefault();browse().catch(fail)};
$('filters').onreset=()=>setTimeout(()=>browse().catch(fail));
$('prev').onclick=()=>browse(page-1).catch(fail);
$('next').onclick=()=>browse(page+1).catch(fail);
browse().catch(fail);
