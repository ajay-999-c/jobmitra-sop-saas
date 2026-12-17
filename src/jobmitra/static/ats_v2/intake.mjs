import {setupSync} from './inbox-sync.mjs';
import {uuid} from './crypto.mjs';
const $=id=>document.getElementById(id);
const make=(tag,value,cls)=>{
  const e=document.createElement(tag);
  if(value!=null)e.textContent=value;
  if(cls)e.className=cls;
  return e;
};
const show=(id,value)=>{$(id).textContent=value};
const display=s=>s?.toLowerCase().replaceAll('_',' ').replace(/\bjd\b/g,'JD').replace(/^./,c=>c.toUpperCase())||'—';
const date=n=>new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric',hour:'numeric',minute:'2-digit'}).format(new Date(n));
const format=v=>Array.isArray(v)?v.join(', '):String(v??'');
const notify=(s,error=false)=>{show('notice',s);$('notice').hidden=!s;$('notice').className=error?'bad':'good'};
const fail=e=>notify(e.message,true);
const choices=(id,values,blank)=>$(id).replaceChildren(...(blank?[new Option(blank,'')]:[]),...values.map(v=>new Option(v.includes('_')?display(v):v,v)));
const button=(text,click)=>{const b=make('button',text);b.onclick=click;return b};
const titles={total:'All Emails',applications:'Candidate Applications',new:'New Candidates',existing:'Existing Candidates',possible:'Possible Duplicates',pending:'Pending Review',processed:'Processed',held:'On Hold',company:'Company Emails',promotional:'Promotional',unclassified:'Unclassified',waiting:'Awaiting processing',failed:'Failed'};
const names={phone:'Mobile',alternative_phone:'Alternative mobile',experience_years:'Total experience (years)',relevant_experience:'Relevant experience (years)',notice_days:'Notice (days)',current_salary_inr:'Current salary (₹)',expected_salary_inr:'Expected salary (₹)',external_id:'Portal application ID',candidate_code:'Existing ATS code'};
const terminal=['NOT_A_CANDIDATE','REJECTED_FOR_JD','ADDED_TO_JD'];
let page=1,list,record,selectedJD,baseline={},saving=false,requestNumber=0;
async function api(path='',payload,key=uuid()){
  const headers={'X-Jobmitra-UI':'1'};
  if(payload)Object.assign(headers,{'Content-Type':'application/json','Idempotency-Key':key});
  const r=await fetch('/api/v12/intake'+path,{method:payload?'POST':'GET',headers,cache:'no-store',body:payload?JSON.stringify(payload):undefined});
  const data=await r.json();
  if(r.status===403&&user&&['INBOX_LOCKED','OPERATOR_ACCESS_REQUIRED'].includes(data.code)){
    dirty=false;location.reload();
  }
  if(!r.ok){
    const fields=(data.fields||[]).map(path=>display(path.at(-1))).join(', ');
    throw Error([data.detail||'Operation failed. Reload the application.',fields].filter(Boolean).join(' · '));
  }
  return data;
}
let tab='total',user,dirty=false,changeTimer,matchNumber=0;
const allow=right=>user.rights.includes(right);
function tabs(attr,part){
  for(const b of document.querySelectorAll('[data-'+attr+']')){
    const sel=b.dataset[attr]===part;
    b.setAttribute('aria-pressed',String(sel));$(b.dataset[attr]).hidden=!sel;
  }
}
function blank(){
  record=null;dirty=false;$('review').hidden=$('decisions').hidden=true;$('prompt').hidden=false;
  show('prompt','Choose a message to see candidate details.');
  show('original','Select an email to review.');show('files','');show('previewText','');
  tabs('part','original');
}
function leave(){return !dirty||window.confirm('Leave without saving these edits?')}
async function browse(number=1,preferred=null,advance=null){
  const ticket=++requestNumber;
  $('right').inert=$('decisions').inert=$('letter').inert=true;
  const params=new URLSearchParams(new FormData($('filters')));
  params.set('q',$('query').value);params.set('page',number);params.set('tab',tab);
  let data;
  try{data=await api('?'+params)}
  finally{
    if(ticket===requestNumber)$('right').inert=$('decisions').inert=$('letter').inert=false;
  }
  if(ticket!==requestNumber)return;
  if(!list){
    choices('source',data.sources,'All sources');
    choices('status',['IMPORTED','PENDING_REVIEW','DUPLICATE_REVIEW','ON_HOLD','SAVED_TO_DATABASE',...terminal,'PROCESSING_FAILED'],'All statuses');
    choices('dup',['NEW_CANDIDATE','EXISTING_CANDIDATE','POSSIBLE_DUPLICATE','CONFLICTING_IDENTITY'],'All identities');
    choices('category',data.categories);choices('channel',data.sources);
  }
  if(number>1&&!data.items.length)return browse(Math.max(1,Math.ceil(data.total/25)),preferred);
  list=data;page=number;
  $('summary').replaceChildren(...Object.entries(titles).filter(([k])=>!['waiting','failed'].includes(k)||data.summary[k]||tab===k).map(([k,v])=>{
    const c=button(v,()=>{if(leave()){tab=k;browse().catch(fail)}});
    c.setAttribute('aria-pressed',String(tab===k));c.append(make('b',list.summary[k]));return c;
  }));
  const pos=$('rows').scrollTop;
  $('rows').replaceChildren(...list.items.map(r=>{
    const f=r.fields,h=r.header||{};
    const el=button('',()=>{if(!leave())return;if(r.status==='PROCESSING_FAILED')process(r);else open(r.id).catch(fail)});
    el.dataset.id=r.id;
    const who=make('div',null,'bar');
    who.append(make('b',f.full_name||h.sender_name||h.sender||'Unknown sender'),make('time',date(r.received)));
    el.append(who,make('span',h.subject||'(No subject)','subject'));
    const meta=[r.source,f.applied_role,r.resume?'Resume':h.extensions?.toUpperCase()].filter(Boolean);
    el.append(make('small',meta.join(' · ')));
    const state=make('div',null,'line');
    state.append(make('span',r.status==='PROCESSING_FAILED'?'Retry import':display(r.status),'pill'));
    if(list.categories.slice(0,4).includes(r.category))state.append(make('small',(['ADDED_TO_JD','SAVED_TO_DATABASE','REJECTED_FOR_JD'].includes(r.status)?'At review · ':'')+display(r.duplicate),r.duplicate.includes('CONFLICT')||r.duplicate.includes('POSSIBLE')?'warn':''));
    el.append(state);return el;
  }));
  $('empty').hidden=!!list.items.length;
  show('pages',list.total+' records · '+page+' / '+Math.max(1,Math.ceil(list.total/25)));
  $('prev').disabled=page===1;$('next').disabled=page*25>=list.total;
  let row=list.items.find(r=>r.id===preferred);
  if(advance!=null){
    const index=row?list.items.indexOf(row)+1:advance;
    const pending=r=>['PENDING_REVIEW','DUPLICATE_REVIEW'].includes(r.status);
    row=list.items.slice(index).find(pending);
    if(!row&&page*25<list.total)return browse(page+1,null,0);
    row||=list.items.find(pending);
  }else row||=list.items.find(r=>r.status!=='PROCESSING_FAILED');
  blank();
  $('rows').scrollTop=preferred?pos:0;
  if(row&&row.status!=='PROCESSING_FAILED')await open(row.id);
}
let cursor=0;
async function index(){
  if(!allow('applications'))return;
  if(allow('mailbox')){
    let state;
    do{state=await api('/index?after='+cursor,{});cursor=state.after}while(state.more);
  }
  if(!dirty&&!$('confirm').open)await browse(page,record?.id);
}
async function process(row){
  if(!leave())return;
  dirty=false;$('process').disabled=true;
  try{
    let total=0,failed=0,result;
    do{
      notify('Processing saved emails… '+total+' processed.');
      result=await api('/process'+(row?'?retry='+row.id+'&revision='+row.revision:''),{});
      total+=result.processed;failed+=result.failed;
    }while(result.more&&result.processed);
    if(!dirty&&!saving)await browse(page,record?.id);
    notify(total+' records processed · '+failed+' failed. No candidates registered.');
  }catch(e){fail(e)}finally{$('process').disabled=false}
}
async function download(id,f){
  try{
    const res=await fetch('/api/v12/intake/'+id+'/download/'+f.id,{headers:{'X-Jobmitra-UI':'1'},cache:'no-store'});
    if(!res.ok)throw Error('Download unavailable. Check your access and the file status.');
    const link=make('a');link.href=URL.createObjectURL(await res.blob());link.download='resume-'+f.id+'.'+f.extension;link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),60000);
  }catch(e){fail(e)}
}
async function preview(r,fid){
  tabs('part','previewText');
  if(!fid){show('previewText','No readable resume selected. Check Attachments.');return}
  if($('previewText').dataset.fid===String(fid))return;
  show('previewText','Reading resume…');
  try{
    const data=await api('/'+r.id+'/preview/'+fid);
    if(record===r){show('previewText',data.text||display(data.status));$('previewText').dataset.fid=fid}
  }catch(e){show('previewText',e.message)}
}
function original(r){
  const m=r.message;
  tabs('part','original');
  $('previewText').dataset.fid='';
  $('original').replaceChildren(make('h2',m.subject||'(No subject)'),make('p',m.sender_name+' <'+m.sender+'>'),make('small',date(m.received)+' IST'),make('pre',m.body||'(Empty message)'));
  $('files').replaceChildren();
  const select=$('attachment');
  select.replaceChildren(new Option('Do not attach a resume',''));
  if(!r.item.files.length)show('files',m.files.length?'Process this message to verify and preview files.':'No attachments');
  if(!r.item.files.length)for(const f of m.files)$('files').append(make('p',f.filename+' · '+f.validation));
  for(const f of r.item.files){
    const card=make('div',null,'file');
    card.append(make('b',f.filename),make('small',display(f.review)+' · '+Math.ceil(f.size/1024)+' KB · '+f.validation));
    if(['RESUME','AMBIGUOUS'].includes(f.review)){
      if(!r.item.multiple||r.item.suggested_file===f.id)select.append(new Option(f.filename+' · #'+f.id,f.id));
      card.append(button('Preview text',()=>preview(r,f.id)));
      if(allow('download'))card.append(button('Download',()=>download(r.id,f)));
    }
    $('files').append(card);
  }
  if(r.item.multiple)$('files').append(make('p','Multiple resumes. Confirm the source attachment #'+r.item.suggested_file+' for this record.','warn'));
  if(r.item.draft?.attachment_id)select.value=r.item.draft.attachment_id;
  else if(!r.item.draft&&!r.item.multiple&&r.item.suggested_file&&r.comparison.status==='NEW_CANDIDATE')select.value=r.item.suggested_file;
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
    div.className=k in item.corrections?'corrected':item.evidence[k]?.some(e=>e.conflict)?'conflict':input.value?'extracted':'missing';
    if(list.core.includes(k)&&r.comparison.matches.length){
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
  if(!c.matches.length&&!c.previous.length)show('comparison','No matching profiles or prior applications.');
  for(const m of c.matches){
    const card=make('div',null,'existing'),choice=make('input'),label=make('label',null,'line');
    choice.type='radio';choice.name='existing';choice.value=m.id;
    choice.checked=(r.candidate_id||r.chosen)===m.id;choice.onchange=()=>jobs();
    label.append(choice,m.profile.full_name+' · '+m.profile.candidate_code);
    card.append(label,make('small',m.reasons.join(', ')+' · '+display(m.allocation_eligibility)));
    const details=make('details');details.append(make('summary','Compare profile and memberships'));
    for(const [k,v] of Object.entries(m.profile))if(format(v))details.append(make('p',(names[k]||display(k))+' · '+format(v)));
    details.open=c.matches.length===1;
    for(const v of m.versions)details.append(make('p','Resume #'+v.id+' · '+date(v.created_at)+(v.is_current?' · Current':'')));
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
    const membership=person?.memberships.find(m=>m.job_id===j.id);
    const exp=[j.experience_min??'—',j.experience_max??'—'].join('–');
    b.append(make('small',(j.location||'Location unspecified')+' · '+exp+' years'),
      make('small','Skills · '+(j.matched.join(', ')||'No confirmed matches')),
      make('small','Missing · '+([...j.missing,...j.conflicts].join(', ')||'—')),
      make('small',Object.entries(j.factors).filter(([,v])=>v).map(([k])=>display(k)).join(' · '),'good'),
      make('small',membership?'Already associated · '+display(membership.stage_code):person?display(person.allocation_eligibility):'Eligibility checked at save'));
    return b;
  }));
  if(!suggested.length)show('suggestions','No role or skill evidence. Review active JDs manually.');
  const j=record.jobs.find(j=>j.id===selectedJD);
  const info=$('evaluation');info.replaceChildren();
  show('selection',j?names(j):'No JD selected');if(!j)return;
  const member=person?.memberships.find(m=>m.job_id===j.id);
  info.append(make('b',names(j)),make('p','Match '+j.score+'/100 · Evidence coverage '+j.coverage+'%'),
    make('p',person?(member?'Already associated · '+display(member.stage_code):display(person.allocation_eligibility)):'Eligibility will be checked at save.',member||person?.can_allocate===false?'warn':'muted'),
    make('p','Matching skills · '+(j.matched.join(', ')||'—')),make('p','Missing skills · '+(j.missing.join(', ')||'—')));
  for(const [k,v] of Object.entries(j.factors))info.append(make('p',display(k)+' · '+(v==null?'Unknown':v===false||v===0?'Mismatch':v===true||v===1?'Match':'Partial'),v==null?'muted':v?'good':'warn'));
  if(j.conflicts.length)info.append(make('p','Check requirements · '+j.conflicts.join(', '),'warn'));
}
async function open(id){
  const ticket=++requestNumber;
  clearTimeout(changeTimer);++matchNumber;
  $('right').inert=$('decisions').inert=$('letter').inert=true;
  let r;
  try{r=await api('/'+id)}
  finally{
    if(ticket===requestNumber)$('right').inert=$('decisions').inert=$('letter').inert=false;
  }
  if(ticket!==requestNumber)return;
  notify('');record=r;selectedJD=r.jobs.find(j=>j.id===r.item.draft?.job_id)?.id??null;$('search').value='';
  dirty=false;clearTimeout(changeTimer);++matchNumber;
  for(const b of $('rows').children)b.setAttribute('aria-pressed',String(+b.dataset.id===id));
  const el=$('rows').querySelector('[aria-pressed=true]');
  if(el)el.scrollIntoView({block:'nearest'});
  const waiting=r.status==='IMPORTED';
  $('prompt').hidden=!waiting;$('review').hidden=waiting;
  show('prompt','Select Process Pending Emails to extract candidate details.');
  $('decisions').hidden=waiting||terminal.includes(r.status)||!allow('register');
  $('releaseLabel').hidden=!allow('mailbox');$('release').checked=!!r.item.released;
  tabs('side','profile');
  show('name',r.item.fields.full_name||'Application #'+id);show('stage',display(r.status));
  original(r);renderFields(r);matches(r);jobs();
  for(const input of $('review').querySelectorAll('input,select')){
    if(!['search','manual'].includes(input.id))input.disabled=terminal.includes(r.status)||!allow('register');
  }
  for(const b of document.querySelectorAll('[data-action]'))b.disabled=terminal.includes(r.status)||!allow("register")||
    (b.dataset.action==="add"&&!allow("assign"));
  for(const panel of document.querySelectorAll('.pane'))panel.scrollTop=0;

}
function payload(action){
  const changes={};
  for(const k of list.fields)if($('f_'+k).value!==baseline[k])changes[k]=$('f_'+k).value;
  const person=current();
  return {action,revision:record.revision,actor_name:user.name,release:allow('mailbox')?$('release').checked:undefined,confirmed:false,
    changes,category:$('category').value,source:$('channel').value,job_id:selectedJD,
    candidate_id:person?.id,profile_revision:person?.revision,resolution:$('reason').value,
    attachment_id:Number($('attachment').value)||null,notice_verified:$('verified').checked,
    approved:[...document.querySelectorAll('.approve:checked')].map(i=>i.value)};
}
let pending;
function confirmAction(action){
  if(saving)return;
  const advance=action==='next';
  if(advance&&selectedJD)action='add';
  if(action==='add'&&!allow('assign')){notify('JD assignment permission required.',true);return}
  const d=payload(action);
  if(!d.actor_name){notify('Enter your reviewer name first.',true);$('actor').focus();return}
  if(['add','reject'].includes(action)&&!selectedJD){tabs('side','openings');$('right').scrollTop=0;notify('Choose a JD first.',true);return}
  if(['update','link'].includes(action))d.attachment_id=null;
  const job=record.jobs.find(j=>j.id===selectedJD);
  const actionName=document.querySelector('[data-action="'+action+'"]').textContent+(advance&&action==='add'?' and continue':'');
  const effects=['draft','hold','non_candidate'].includes(action)?'Only this intake record changes.':
    (d.candidate_id?'Use existing profile '+current().profile.candidate_code:'Register a candidate in the talent pool')+
    (action==='add'?'\nAdd to the initial pool for '+job.jd_code+' · '+job.title:'')+
    (action==='reject'?'\nDecline for '+job.jd_code+' only. Keep the candidate and prior memberships.':'')+
    (action==='update'?'\nUpdate only '+d.approved.join(', '):'')+
    (d.attachment_id?'\nSave attachment #'+d.attachment_id+' as a resume version.':'');
  show('question',actionName+' · '+($('f_full_name').value||'Application #'+record.id)+'\n'+effects);
  pending={id:record.id,advance,data:{...d,confirmed:true},key:uuid()};
  $('confirm').showModal();
}
$('approve').onclick=async()=>{
  if(saving)return;
  saving=true;$('approve').disabled=true;
  const {id,data,key}=pending;clearTimeout(changeTimer);++matchNumber;
  try{
    await api('/'+id+'/decision',data,key);$('confirm').close();
    dirty=false;
    const offset=list.items.findIndex(r=>r.id===id);
    await browse(page,id,pending.advance?offset:null);
    notify('Decision saved for application #'+id+'.');
  }catch(e){$('confirm').close();fail(e)}
  finally{saving=false;$('approve').disabled=false}
};
async function recheck(manual){
  if(!record||saving||$('confirm').open)return;
  const ticket=++matchNumber,id=record.id;
  try{
    const fresh=await api('/'+id+'/check',payload('draft'));
    if(ticket!==matchNumber||record?.id!==id)return;
    record.chosen=current()?.id;
    Object.assign(record,fresh);matches(record);jobs();
    if(manual)notify('Matches refreshed. Changes are still unsaved.');
  }catch(e){if(ticket===matchNumber)fail(e)}
}
$('review').oninput=e=>{
  if(['search','manual'].includes(e.target.id))return;
  dirty=true;
  if(e.target.id.startsWith('f_')||['category','channel'].includes(e.target.id)){
    if(e.target.id.startsWith('f_'))e.target.parentElement.className='corrected';
    ++matchNumber;clearTimeout(changeTimer);changeTimer=setTimeout(()=>recheck(false),500);
  }
};
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=''}});
$('check').onclick=()=>recheck(true);
for(const b of document.querySelectorAll('[data-action]'))b.onclick=()=>confirmAction(b.dataset.action);
for(const b of document.querySelectorAll('[data-side]'))b.onclick=()=>{tabs('side',b.dataset.side);$('right').scrollTop=0};
for(const b of document.querySelectorAll('[data-part]'))b.onclick=()=>{
  $('letter').scrollTop=0;
  if(b.dataset.part==='previewText'&&record)preview(record,Number($('attachment').value)||record.item.suggested_file);
  else tabs('part',b.dataset.part);
};
$('cancel').onclick=()=>$('confirm').close();
$('search').oninput=jobs;
$('manual').onchange=()=>{selectedJD=Number($('manual').value)||null;jobs()};
$('process').onclick=()=>process();
$('filterToggle').onclick=()=>{
  $('filters').hidden=!$('filters').hidden;
  $('filterToggle').setAttribute('aria-expanded',String(!$('filters').hidden));
};
$('filters').onsubmit=e=>{
  e.preventDefault();if(!leave())return;
  $('filterToggle').click();
  $('filterToggle').textContent='Filters ('+[...new FormData($('filters')).values()].filter(Boolean).length+')';
  browse().catch(fail);
};
$('filters').onreset=()=>{if(!leave())return;show('filterToggle','Filters');$('query').value='';tab='total';setTimeout(()=>browse().catch(fail))};
let queryTimer;
$('query').oninput=()=>{clearTimeout(queryTimer);queryTimer=setTimeout(()=>{if(leave())browse().catch(fail)},350)};
$('prev').onclick=()=>{if(leave())browse(page-1).catch(fail)};
$('next').onclick=()=>{if(leave())browse(page+1).catch(fail)};
async function boot(){
  try{user=await api('/access')}
  catch(e){
    $('gate').hidden=false;show('why',e.message);
    $('workspaceKey').hidden=(await (await fetch('/api/v12/access')).json()).editing;return;
  }
  $('gate').hidden=true;$('app').hidden=false;
  if(!user.preview)setTimeout(()=>{dirty=false;location.reload()},4*3600*1000);
  $('lock').hidden=user.preview;show('actor',user.name);
  $('queue').hidden=!allow('applications');
  $('process').hidden=!allow('mailbox')||!allow('applications');
  $('bodyFilter').hidden=!allow('mailbox');
  setupSync({api,date,notify,allow,index});
  await index();
}
$('unlock').onclick=async()=>{
  try{
    if(location.protocol!=='https:')throw Error('Personal mailbox access requires HTTPS.');
    if(!$('workspaceKey').hidden){
      const r=await fetch('/api/v12/access',{method:'POST',headers:{'Content-Type':'application/json','X-Jobmitra-UI':'1'},body:JSON.stringify({token:$('operator').value})});
      if(!r.ok)throw Error('Workspace access denied.');
    }
    await api('/unlock',{key:$('key').value});notify('');await boot();
  }catch(e){fail(e)}finally{$('key').value=$('operator').value=''}
};
$('lock').onclick=async()=>{if(leave()){dirty=false;await api('/lock',{});location.reload()}};
boot().catch(fail);
