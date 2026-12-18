import {setupSync} from './inbox-sync.mjs';
import {uuid} from './crypto.mjs';
const $=id=>document.getElementById(id);
if($('remoteLogout'))import('./pilot-logout.mjs').then(({bindLogout})=>bindLogout($('remoteLogout')));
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
const choices=(id,values,blank)=>$(id).replaceChildren(...(blank?[new Option(blank,'')]:[]),...values.map(v=>new Option(v.includes('_')?display(v):v,v)));
const button=(text,click)=>{const b=make('button',text);b.onclick=click;return b};
async function api(path='',payload,key=uuid()){
  const headers={'X-Jobmitra-UI':'1'};
  if(payload)Object.assign(headers,{'Content-Type':'application/json','Idempotency-Key':key});
  const r=await fetch('/api/v12/intake'+path,{method:payload?'POST':'GET',headers,cache:'no-store',body:payload?JSON.stringify(payload):undefined});
  const data=await r.json();
  if(!dirty&&!saving&&r.status===403&&data.code==='OPERATOR_ACCESS_REQUIRED'){
    location.reload();
  }
  if(!r.ok){
    const fields=(data.fields||[]).map(path=>display(path.at(-1))).join(', ');
    throw Object.assign(Error([data.detail||'Operation failed. Reload the application.',fields].filter(Boolean).join(' · ')),{code:data.code});
  }
  return data;
}
const views={pending:'Pending',all:'All',processed:'Done',others:'Others'};
const names={full_name:'Full Name',phone:'Mobile',email:'Email',current_city:'Current City',
  applied_role:'Applied Role',job_title:'Current Job Title',experience_years:'Total Experience (years)',skills:'Skills',
  alternative_phone:'Alternative mobile',current_employer:'Current company',preferred_cities:'Preferred locations',
  relevant_experience:'Relevant experience (years)',notice_days:'Notice (days)',current_salary_inr:'Current CTC (₹)',
  expected_salary_inr:'Expected CTC (₹)',external_id:'Portal application ID',candidate_code:'Existing ATS code'};
const primary=Object.keys(names).slice(0,8);
const pendingStates=['PENDING_REVIEW','DUPLICATE_REVIEW','ON_HOLD'];
const matchingFields=new Set([...primary,'alternative_email','alternative_phone','candidate_code','preferred_role',
  'preferred_cities','current_employer','qualification','expected_salary_inr','expected_salary_basis','expected_salary_period']);
const rowVersions=new WeakMap();
let page=1,list,record,baseline={},saving=false,requestNumber=0,matchNumber=0,changeTimer,dirty=false;
let tab='pending',filters=new URLSearchParams(),selected=new Set(),queryTimer,checking=false,noticeTimer;
const notify=(s,error=false)=>{
  clearTimeout(noticeTimer);show('notice',s);$('notice').hidden=!s;$('notice').className=error?'bad':'good';
  noticeTimer=setTimeout(()=>$('notice').hidden=true,error?8500:4200);
};
const fail=e=>notify(e.message,true);
const isCandidate=category=>list.categories.slice(0,4).includes(category);
const asDate=new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'});
function state(r){
  switch(r.status){
    case 'SAVED_TO_DATABASE':return ['saved','✓ Saved'];
    case 'ADDED_TO_JD':return ['saved',r.job_count>1?'✓ Added to '+r.job_count+' JDs':'✓ Added to JD'];
    case 'REJECTED_FOR_JD':return ['rejected','✕ Rejected'];
    case 'NOT_A_CANDIDATE':return ['rejected','✕ Not a Candidate'];
    case 'PROCESSING_FAILED':return ['rejected','Retry processing'];
    case 'IMPORTED':return ['','Awaiting processing'];
  }
  if(r.category==='COMPANY_COMMUNICATION')return ['other','Company'];
  if(r.category==='PROMOTIONAL')return ['other','Promotional'];
  if(r.category==='SYSTEM_EMAIL'||(r.category==='UNCLASSIFIED'&&/^(mailer-daemon|postmaster|no[-_.]?reply)@/i.test(r.header?.sender)))return ['other','System'];
  if(r.status==='DUPLICATE_REVIEW'||(isCandidate(r.category)&&r.duplicate&&r.duplicate!=='NEW_CANDIDATE'))
    return ['duplicate-review',r.duplicate==='CONFLICTING_IDENTITY'?'Identity conflict':'Duplicate review'];
  return ['',isCandidate(r.category)?'Pending':'Unclassified'];
}
function clearPanels(){
  clearTimeout(changeTimer);++matchNumber;checking=false;
  record=null;dirty=false;selected.clear();
  for(const id of ['review','decisions','stage'])$(id).hidden=true;
  $('prompt').hidden=false;show('heading','Candidate details');show('prompt','Choose a message to see candidate details.');
  show('original','Select an email to review.');show('letterSource','');
  for(const id of ['more','identity','audit'])$(id).open=false;
  for(const id of ['fields','extra','attachments','comparison','suggestions','log','outcome'])$(id).replaceChildren();
  $('letter').inert=$('right').inert=false;
}
function leave(){return !saving&&(!dirty||window.confirm('Leave without saving these edits?'))}
function rowButton(r){
  const [cls,label]=state(r), h=r.header||{}, el=button('',()=>{
    if(!leave())return;
    if(r.status==='PROCESSING_FAILED')return process(r);
    openRow(r.id).catch(fail);
  });
  el.dataset.id=r.id;el.className=cls;
  const who=make('div',null,'line'),time=make('time',asDate.format(r.received));time.title=date(r.received)+' IST';
  who.append(make('b',r.fields.full_name||h.sender_name||h.sender||'Unknown sender'),time);
  const meta=make('div',null,'line');
  meta.append(make('small',r.source+(r.resume?' · CV':'')));
  meta.append(make('span',label,'state'));
  el.append(who,make('span',h.subject||'(No subject)','subject'),meta);
  return el;
}
function renderList(data,keep){
  if(!list){
    choices('source',data.sources,'All sources');
    choices('category',data.categories);choices('channel',data.sources);
    for(const [key,title] of Object.entries(views)){
      const b=button(title,()=>{if(tab!==key&&leave()){tab=key;browse().catch(fail)}});
      b.dataset.view=key;$('summary').append(b);
    }
  }
  list=data;page=data.page;
  for(const b of $('summary').children){
    const key=b.dataset.view;
    b.setAttribute('aria-pressed',String(tab===key));b.textContent=views[key]+' '+data.summary[key];
  }
  const rows=$('rows'),pos=rows.scrollTop;
  // Reuse unchanged buttons, including their focus and scroll anchors.
  const existing=new Map([...rows.children].map(b=>[+b.dataset.id,b]));
  for(const [index,r] of data.items.entries()){
    const key=JSON.stringify(r);let b=existing.get(r.id);
    if(!b||rowVersions.get(b)!==key){
      const fresh=rowButton(r);rowVersions.set(fresh,key);
      if(b)b.replaceWith(fresh);
      b=fresh;
    }
    existing.delete(r.id);
    if(b!==rows.children[index])rows.insertBefore(b,rows.children[index]||null);
    b.setAttribute('aria-pressed','false');
  }
  for(const b of existing.values())b.remove();
  rows.scrollTop=keep?pos:0;
  $('empty').hidden=!!data.items.length;$('pagesBar').hidden=data.total<=25;
  show('pages',data.total+' records · '+page+' / '+Math.max(1,Math.ceil(data.total/25)));
  $('prev').disabled=page===1;$('next').disabled=page*25>=data.total;
}
async function browse(number=1,preferred=null,advance=null){
  clearTimeout(queryTimer);
  const ticket=++requestNumber;
  const params=new URLSearchParams(filters);
  params.set('q',$('query').value.trim());params.set('page',number);params.set('tab',tab);
  if(advance)params.set('advance',advance);
  $('right').inert=true;
  let data;
  try{data=await api('?'+params)}
  finally{if(ticket===requestNumber)$('right').inert=false}
  if(ticket!==requestNumber)return;
  renderList(data,number===page&&!!preferred);
  const row=data.items.find(r=>r.id===(data.next_id||preferred))||
    (!advance&&data.items.find(r=>r.status!=='PROCESSING_FAILED'));
  if(row)await openRow(row.id);
  else clearPanels();
}
async function openRow(id){
  clearTimeout(queryTimer);
  const ticket=++requestNumber;clearPanels();
  for(const b of $('rows').children)b.setAttribute('aria-pressed',String(+b.dataset.id===id));
  const el=$('rows').querySelector('[aria-pressed=true]');
  if(el){
    const parent=$('rows'),rect=el.getBoundingClientRect(),area=parent.getBoundingClientRect();
    if(rect.bottom>area.bottom)parent.scrollTop+=rect.bottom-area.bottom;
    else if(rect.top<area.top)parent.scrollTop+=rect.top-area.top;
  }
  show('original','Loading email…');show('prompt','Checking application…');
  let r;
  try{r=await api('/'+id)}catch(e){if(ticket===requestNumber){clearPanels();throw e}return}
  if(ticket!==requestNumber)return;
  record=r;
  const item=r.item,draft=item.draft;
  selected=new Set(draft?.job_ids?.length?draft.job_ids:draft?.job_id?[draft.job_id]:[]);
  $('search').value='';expand(false);
  original(r);
  if(r.status==='IMPORTED'){show('prompt','Use Process Pending Emails under Filters.');return}
  $('prompt').hidden=true;$('review').hidden=false;
  $('category').value=item.category;$('channel').value=item.source;
  $('verified').checked=false;$('reason').value=draft?.resolution||'';
  const active=pendingStates.includes(r.status);
  $('stage').hidden=false;
  if(!active){
    const [cls,title]=state({status:r.status,job_count:item.job_ids?.length});
    show('heading','Application');show('stage',title);$('stage').className='pill '+cls;
    $('editor').hidden=$('other').hidden=true;$('outcome').hidden=false;
    const result=$('outcome');
    result.append(make('h3',item.fields.full_name||title));
    if(r.candidate_id)result.append(make('p','Candidate #'+r.candidate_id+' · '+(r.status==='REJECTED_FOR_JD'?'Retained in Candidate Desk':'Saved in Candidate Desk')));
    if(r.candidate_id)result.append(versionPanel(r.candidate_id,true));
    for(const [k,v] of Object.entries(item.fields))if(format(v))result.append(make('small',(names[k]||display(k))+' · '+format(v)));
    $('audit').open=true;
  }else{
    $('outcome').hidden=true;
    renderFields(r);matches();layout();
  }
  $('review').scrollTop=$('original').scrollTop=0;
}
async function refreshQueue(){
  if(!dirty&&!saving&&!$('confirm').open&&!$('conflict').open)await browse(page,record?.id);
}
async function process(row){
  if(!leave())return;
  dirty=false;$('filterPanel').close();$('process').disabled=true;
  try{
    let total=0,failed=0,result;
    if(!row){
      // Manual recovery also repairs a missing header below the normal high-water mark.
      let cursor=0;
      do{
        result=await api('/index?repair=true&after='+cursor,{});
        cursor=result.after;
      }while(result.more);
    }
    do{
      notify('Processing saved emails… '+total+' processed.');
      result=await api('/process'+(row?'?retry='+row.id+'&revision='+row.revision:''),{});
      total+=result.processed;failed+=result.failed;
    }while(result.more&&result.processed);
    await refreshQueue();
    notify(total+' processed · '+failed+' failed. No candidates registered.');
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
async function preview(r,f){
  const ticket=++previewNumber;
  show('filename',f.filename);show('previewText','Loading resume…');$('resumePanel').showModal();
  try{
    const data=await api('/'+r.id+'/preview/'+f.id);
    if(record===r&&ticket===previewNumber)show('previewText',data.text||display(data.status));
  }catch(e){if(ticket===previewNumber)show('previewText',e.message)}
}
let previewNumber=0;
function original(r){
  const m=r.message,item=r.item,original=$('original');
  show('letterSource',item.source);
  const sender=make('div',null,'line sender'),info=make('div');
  const who=m.sender_name||m.sender||'Unknown sender';
  info.append(make('b',who),make('small',m.sender),make('small',date(m.received)+' IST'));
  sender.append(make('span',who.split(/\s+/).slice(0,2).map(s=>s[0]).join('').toUpperCase(),'avatar'),info);
  original.replaceChildren(make('h2',m.subject||'(No subject)'),sender,make('pre',m.body||'(Empty message)'));
  const select=$('attachment');
  select.replaceChildren(new Option('Do not attach a resume',''));
  for(const f of item.files.length?item.files:m.files){
    const card=make('div',null,'line wrap file'),desc=make('div');
    desc.append(make('b',f.filename),make('small',display(f.review||f.validation)+' · '+Math.ceil(f.size/1024)+' KB'));
    card.append(make('strong',(f.extension||'File').toUpperCase()),desc);
    if(['RESUME','AMBIGUOUS'].includes(f.review)){
      if(!item.multiple||item.suggested_file===f.id)select.append(new Option(f.filename,f.id));
      const view=button('Preview',()=>preview(r,f));view.className='link';card.append(view);
      const dl=button('Download',()=>download(r.id,f));dl.className='link';card.append(dl);
    }
    original.append(card);
  }
  if(pendingStates.includes(r.status)){
    for(const row of r.siblings||[]){
      if(!pendingStates.includes(row.status))continue;
      const file=item.files.find(f=>f.id===row.file_id);
      const label=make('label',(file?.filename||'Attachment')+(row.name?' · '+row.name:''));
      const pick=make('select');pick.dataset.file=row.file_id;pick.dataset.revision=row.revision;
      pick.append(new Option('Review this attachment…',''),new Option('Same Candidate','same'),
        new Option('Different Candidates','different'),new Option('Exclude Attachment','exclude'));
      pick.value=item.draft?.attachments?.find(a=>a.file_id===row.file_id)?.choice||'';
      label.append(pick);$('attachments').append(label);
    }
  }
  $('attachLabel').hidden=select.options.length===1;
  const suggested=item.files.find(f=>f.id===item.suggested_file);
  select.value=(item.draft?item.draft.attachment_id:suggested?.review==='RESUME'?item.suggested_file:null)||'';
  if(item.multiple)select.options[0].textContent='Exclude Attachment';
  const log=$('log');
  log.append(make('small','Received · '+date(m.received)+' IST'));
  if(m.imported)log.append(make('small','Gmail import · '+date(m.imported)+' IST'));
  if(item.portal_application)log.append(make('small',item.portal_application.source+' application · '+date(item.portal_application.received)+' IST'));
  if(r.registered)log.append(make('small','Candidate registration · '+date(r.registered)+' IST'));
  for(const h of r.history){
    const jobs=h.jobs?.map(j=>j.jd_code).join(', ')||(h.job_id?'JD #'+h.job_id:'');
    log.append(make('small',[date(h.recorded)+' IST',h.actor,display(h.status||h.action),jobs].filter(Boolean).join(' · ')));
  }
}
function renderFields(r){
  const item=r.item;baseline={};
  const signals=$('signals');
  signals.replaceChildren(make('small',item.signals.join(' · ')));
  for(const k of [...primary,...list.fields.filter(k=>!primary.includes(k))]){
    const label=make('label',names[k]||display(k));
    const input=make(k.endsWith('_period')||k.endsWith('_basis')?'select':'input');
    input.id='f_'+k;
    if(input.tagName==='SELECT'){
      const options=k.endsWith('_period')?['MONTHLY','ANNUAL']:['CTC','GROSS','IN_HAND','UNKNOWN'];
      input.append(new Option('Unknown',''),...options.map(v=>new Option(display(v),v)));
    }
    input.value=baseline[k]=format(item.fields[k]);input.placeholder='—';
    if(k.includes('email'))input.type='email';
    if(k==='experience_years')input.inputMode='decimal';
    const evidence=item.evidence[k]||[],conflict=evidence.some(e=>e.conflict);
    label.className=k in item.corrections?'corrected':conflict?'conflict':'';
    if(conflict)label.append(' · Check');
    if(evidence.length||k in item.corrections){
      input.title=k in item.corrections?'Reviewer correction':evidence.map(e=>e.source+' · '+e.confidence).join(', ');
      const details=make('details');details.append(make('summary',label.textContent+' · '+input.title));
      for(const e of evidence)details.append(make('small',e.source+' · '+format(e.raw)+' → '+format(e.value)));
      signals.append(details);
    }
    label.append(input);$(primary.includes(k)?'fields':'extra').append(label);
  }
  $('verifyNotice').hidden=!$('f_notice_days').value;
}
function layout(){
  const candidate=isCandidate($('category').value);
  $('editor').hidden=!candidate;$('other').hidden=candidate;
  $('decisions').hidden=!candidate;
  show('heading',candidate?'Candidate details':'Email category');
  if(!candidate){
    show('stage',state({category:$('category').value})[1]);$('stage').className='pill other';
  }else{identityBadge();jobs()}
}
function current(){return record?.comparison.matches.find(m=>m.id===record.chosen)}
function identityBadge(){
  const status=record.comparison.status;
  show('stage',display(status));$('stage').className='pill '+(/POSSIBLE|CONFLICT/.test(status)?'duplicate':'');
}
const protectedFields=new Set(['full_name','phone','email','candidate_code']);
function mergeValue(key,old,input){
  if(!['skills','preferred_cities','qualification'].includes(key))return input.trim();
  const seen=new Map();
  for(const source of [old,input]){
    const tokens=Array.isArray(source)?source:String(source||'').split(key==='qualification'?/[,;\n]/:/[,;|•]/);
    for(const raw of tokens){
      const value=raw.trim(),id=value.toLowerCase();
      if(value&&!seen.has(id))seen.set(id,value);
    }
  }
  return [...seen.values()].join(', ');
}
function updatesFor(person,approved){
  const updates=make('details');updates.className='updates';
  for(const k of list.core){
    const field=$('f_'+k);
    if(!field||!field.value.trim()||protectedFields.has(k))continue;
    const old=person.profile[k],next=mergeValue(k,old,field.value);
    if(!next||next===format(old)||(/(_inr|_years|_days)$/.test(k)&&old!=null&&+next===+old))continue;
    const label=make('label',null,'line merge'),check=make('input');
    check.type='checkbox';check.className='approve';check.value=k;check.dataset.next=next;
    check.checked=approved.get(k)===next;
    label.append(check,(names[k]||display(k))+' · '+(format(old)||'Fill missing')+' → '+next);
    updates.append(label);
  }
  if(updates.childElementCount){
    updates.prepend(make('summary','Approve professional changes · '+updates.childElementCount));
    updates.open=true;
  }
  return updates;
}
function versionPanel(cid,editable){
  const panel=make('details',null,'versions'),box=make('div');
  panel.append(make('summary','Resume history'),box);
  let loaded=false;
  panel.ontoggle=async()=>{
    if(!panel.open||loaded)return;
    loaded=true;box.textContent='Loading versions…';
    try{
      const base='/profiles/'+cid+'/versions',rows=await api(base);
      const current=rows.find(r=>r.is_current);
      box.textContent=rows.length?'':'No original resumes yet.';
      for(const row of rows){
        const line=make('div',null,'line');
        line.append(make('b','V'+row.version+(row.is_current?' · Primary':'')),make('small',date(row.created_at)));
        if(row.available){
          line.append(button('Preview',async()=>{
            const ticket=++previewNumber;
            show('filename','Resume V'+row.version);show('previewText','Loading…');$('resumePanel').showModal();
            try{const result=await api(base+'/'+row.id+'/preview');
              if(ticket===previewNumber)show('previewText',result.text||display(result.status))}
            catch(e){show('previewText',e.message)}
          }));
          const url='/api/ats-v2/candidates/'+cid+'/resumes/'+row.id+'/download';
          const dl=make('a','Download');dl.href=url;dl.download='';line.append(dl);
          if(editable&&!row.is_current)line.append(button('Make primary',async e=>{
            if(saving||!confirm('Use V'+row.version+' as the primary resume in Candidate Desk?'))return;
            const b=e.currentTarget;b.disabled=true;
            try{
              const response=await fetch('/api/v12/approved/candidates/'+cid+'/resumes/'+row.id+'/current',
                {method:'POST',headers:{'X-Jobmitra-UI':'1','Content-Type':'application/json','Idempotency-Key':uuid()},
                 body:JSON.stringify({actor_name:'ATS reviewer',expected_current_id:current?.id||null})});
              if(!response.ok)throw Error((await response.json()).detail||'Could not select primary resume.');
              loaded=false;await panel.ontoggle();notify('Primary resume updated.');
            }catch(err){fail(err)}finally{b.disabled=false}
          }));
        }else line.append(make('small','File unavailable'));
        box.append(line);
      }
    }catch(e){loaded=false;box.textContent=e.message}
  };
  return panel;
}
function matches(){
  const c=record.comparison;
  identityBadge();
  const box=$('comparison'),old=current();
  const approved=new Map([...box.querySelectorAll('.approve:checked')].map(el=>[el.value,el.dataset.next]));
  box.replaceChildren();
  if(!old)record.chosen=record.candidate_id||null;
  $('identity').hidden=!c.matches.length&&!c.previous.length;
  show('identityLabel',c.matches.length?'Compare and link existing profiles':'Previous applications');
  if(c.matches.length&&!current())$('identity').open=true;
  for(const p of c.previous)box.append(make('small','Application #'+p.id+' · '+date(p.received)+' IST · '+display(p.status)+' · '+p.reasons.join(', ')));
  if(c.status==='POSSIBLE_DUPLICATE'&&c.matches.length&&!record.candidate_id){
    const label=make('label',null,'line'),choice=make('input');
    choice.type='radio';choice.name='existing';choice.checked=record.separate===true;
    choice.onchange=()=>{record.chosen=null;record.separate=true;matches();jobs()};
    label.append(choice,'Different person · Create a new profile');box.append(label);
  }
  for(const m of c.matches){
    const card=make('div',null,'existing'),choice=make('input'),label=make('label',null,'line');
    choice.type='radio';choice.name='existing';choice.value=m.id;choice.checked=record.chosen===m.id;
    choice.onchange=()=>{record.chosen=m.id;record.separate=false;matches();jobs()};
    label.append(choice,'Link '+m.profile.full_name+' · '+m.profile.candidate_code);
    card.append(label,make('small',m.reasons.join(', ')+' · '+display(m.allocation_eligibility)));
    const details=make('details');details.append(make('summary','Profile and memberships'));
    for(const [k,v] of Object.entries(m.profile))if(format(v))details.append(make('small',(names[k]||display(k))+' · '+format(v)));
    for(const j of m.memberships)details.append(make('small',j.jd_code+' · '+j.title+' · '+display(j.stage_code)+(j.attachment_removed?' (removed)':'')));
    card.append(details);
    card.append(versionPanel(m.id,choice.checked));
    if(choice.checked){
      const sameProfile=box.dataset.person===String(m.id)&&box.dataset.revision===m.revision;
      card.append(updatesFor(m,sameProfile?approved:new Map()));
      box.dataset.revision=m.revision;
    }
    box.append(card);
  }
  box.dataset.person=String(record.chosen);
}
function disputedFields(){
  return Object.keys(record.item.evidence).filter(k=>
    (protectedFields.has(k)||['alternative_email','alternative_phone'].includes(k))&&
    !(k in record.item.corrections)&&$('f_'+k)?.value===baseline[k]&&record.item.evidence[k].some(e=>e.conflict));
}
function needsResolution(){
  const c=record.comparison;
  return c.status==='CONFLICTING_IDENTITY'||disputedFields().length||
    (c.matches.length&&!current()&&!(record.separate&&c.status==='POSSIBLE_DUPLICATE'));
}
function resolveIdentity(data){
  const c=record.comparison,disputed=disputedFields(),dialog=$('conflict');
  const exact=['EXISTING_CANDIDATE','CONFLICTING_IDENTITY'].includes(c.status);
  const candidates=c.matches.filter(m=>(!record.candidate_id||m.id===record.candidate_id)&&
    (!exact||m.reasons.some(k=>['email','phone','candidate_code'].includes(k))));
  const profiles=$('conflictProfile'),action=$('identityAction'),remarks=$('reason');
  show('conflictHelp',c.status==='CONFLICTING_IDENTITY'?
    'The contact details match different profiles. Compare them and choose the person who applied.':
    disputed.length?'The email and résumé give different identity details. Check the highlighted values before continuing.':
    'A profile may already belong to this applicant. Compare the details before saving.');
  profiles.replaceChildren(...candidates.map(m=>new Option(
    m.profile.full_name+' · '+m.profile.candidate_code+' ('+m.reasons.map(k=>names[k]||display(k)).join(', ')+')',m.id)));
  $('profileLabel').hidden=candidates.length<2;
  if(candidates.some(m=>m.id===data.candidate_id))profiles.value=data.candidate_id;
  else if(candidates.length>1)profiles.add(new Option('Choose the matching candidate…','',true,true),0);
  const person=()=>candidates.find(m=>m.id===+profiles.value);
  const resetError=()=>show('conflictError','');
  const update=()=>{
    resetError();
    $('conflictUpdates').hidden=action.value!=='update';
  };
  function compare(){
    const m=person(),rows=$('identityRows');
    rows.replaceChildren();
    for(const k of new Set([...protectedFields,...disputed])){
      const incoming=$('f_'+k)?.value.trim()||'';
      const existing=m?format(m.profile[k]):candidates.map(p=>format(p.profile[k])||'—').join(' / ');
      const evidence=disputed.includes(k)?record.item.evidence[k].filter(e=>e.conflict):[];
      const differs=evidence.length||(existing&&incoming&&existing.toLowerCase()!==incoming.toLowerCase())||
        (c.status==='CONFLICTING_IDENTITY'&&candidates.some(p=>p.reasons.includes(k)));
      const tr=make('tr',null,differs?'mismatch':''),value=make('td',incoming||'—');
      for(const e of evidence)value.append(make('small',e.source+' · '+format(e.raw)));
      tr.append(make('th',(names[k]||display(k))+(differs?' · Check':'')),make('td',existing||'—'),value);
      rows.append(tr);
    }
    const approved=new Map();
    if(m&&m.id===current()?.id){
      for(const el of $('comparison').querySelectorAll('.approve:checked'))approved.set(el.value,el.dataset.next);
    }
    const changes=m&&updatesFor(m,approved);
    $('conflictUpdates').replaceChildren();
    action.replaceChildren();
    if(m){
      action.append(new Option('Use Existing Candidate','use'));
      if(changes.childElementCount){
        action.append(new Option('Update Existing Candidate','update'));
        $('conflictUpdates').append(changes);
        if(approved.size)action.value='update';
      }
    }
    if(!m&&candidates.length)action.append(new Option('Choose a profile above',''));
    if(!exact&&!record.candidate_id&&!(data.attachment_id&&c.matches.some(p=>p.reasons.includes('resume')))){
      action.append(new Option('Create Separate Candidate','new'));
      if(record.separate)action.value='new';
    }
    update();
  }
  profiles.onchange=compare;action.onchange=update;remarks.oninput=resetError;
  compare();
  const jobs=data.job_ids.map(id=>record.jobs.find(j=>j.id===id)?.jd_code).join(', ');
  show('conflictEffect',[(jobs?(data.action==='reject'?'Reject for ':'Add to ')+jobs:'Save without assigning a JD.'),
    data.attachment_id?'Resume · '+$('attachment').selectedOptions[0].textContent:'',
    ...[...$('attachments').querySelectorAll('select')].map(el=>el.parentElement.firstChild.textContent+' · '+el.selectedOptions[0].textContent)
  ].filter(Boolean).join('\n'));
  $('continueSave').onclick=()=>{
    const m=action.value==='new'?null:person(),note=remarks.value.trim();
    const approved=action.value==='update'?[...$('conflictUpdates').querySelectorAll('.approve:checked')].map(el=>el.value):[];
    if(!action.value)return show('conflictError','Choose the matching candidate before continuing.');
    if(action.value==='update'&&!approved.length)return show('conflictError','Select the professional fields to update.');
    if([...note].length<5){
      show('conflictError','Enter at least 5 characters in Resolution Remarks.');remarks.focus();return;
    }
    dialog.close();
    submit({...data,candidate_id:m?.id,profile_revision:m?.revision,identity_choice:m?'link':'new',approved,resolution:note});
  };
  dialog.showModal();dialog.scrollTop=0;
}
function expand(on){
  $('search').hidden=!on;$('expand').setAttribute('aria-expanded',String(on));
  show('expand',on?'Show recommended':'All Active JDs');
  if(on)$('search').focus();
}
function restriction(j){
  const c=record.comparison;
  const person=current()||(c.status==='EXISTING_CANDIDATE'&&c.matches.length===1?c.matches[0]:null);
  if(!j)return 'No longer active';
  if(person?.memberships.some(m=>m.job_id===j.id))return 'Already Added';
  if(person&&(person.can_allocate===false||!person.profile.is_active))return 'Ineligible for assignment';
  return '';
}
function updateAction(){
  const n=selected.size;
  const invalid=[...selected].some(id=>restriction(record.jobs.find(j=>j.id===id)));
  show('save',n>1?'Save & Add to '+n+' JDs':n?'Save & Add to JD':'Save Candidate');
  $('save').disabled=saving||checking||invalid;
  $('reject').disabled=saving;
  const resume=$('attachment').value?' · Resume selected':'';
  show('effect',checking?'Checking matches…':invalid?'Uncheck unavailable JDs to continue.':
    (n?n+' selected · One profile':'No JD selected · Save to Candidate Desk only')+resume);
  $('effect').className=invalid?'bad':'';
  $('effect').title=resume?$('attachment').selectedOptions[0].textContent:'';
}
function jobs(){
  const query=$('search').value.trim().toLowerCase(),box=$('suggestions');
  const best=record.jobs.filter(j=>j.suggest).slice(0,3);
  const byId=new Map(record.jobs.map(j=>[j.id,j]));
  const visible=new Set([...selected]);
  for(const j of record.jobs)if($('search').hidden?best.includes(j):
    [j.jd_code,j.title,j.company_name,j.location].join(' ').toLowerCase().includes(query))visible.add(j.id);
  box.replaceChildren();
  for(const id of visible){
    const j=byId.get(id),reason=restriction(j);
    const label=make('label',null,'opt line'),tick=make('input'),desc=make('span');
    tick.type='checkbox';tick.checked=selected.has(id);tick.value=id;
    tick.disabled=!!reason&&!tick.checked;
    tick.onchange=()=>{
      if(tick.checked)selected.add(id);else selected.delete(id);
      updateAction();
      if(reason||!tick.checked){jobs();$('suggestions').querySelector('input[value="'+id+'"]')?.focus({preventScroll:true})}
    };
    desc.append(make('b',j?j.title+' · '+(j.location||'Any location'):'JD #'+id));
    if(j){
      const match=j.matched.slice(0,3).join(', ')||(j.factors.role?'Role match':'');
      desc.append(make('small',[j.jd_code,j.company_name,match,j.conflicts.length?'Check '+j.conflicts.join(', '):''].filter(Boolean).join(' · ')));
      label.title=j.missing.length?'Missing skills · '+j.missing.join(', '):'';
    }
    label.append(tick,desc);
    if(reason||best.includes(j))label.append(make('em',reason||'Match',reason?'bad':''));
    box.append(label);
  }
  if(!visible.size)box.append(make('small',$('search').hidden?'No close matches. Browse all active JDs.':'No matching active JDs.'));
  updateAction();
}
function payload(action){
  const changes={};
  for(const k of list.fields)if($('f_'+k).value!==baseline[k])changes[k]=$('f_'+k).value;
  const person=current(),exclude=action==='non_candidate';
  return {action,revision:record.revision,
    changes,category:$('category').value,source:$('channel').value,job_ids:['add','reject','draft'].includes(action)?[...selected]:[],
    identity_choice:exclude||action==='draft'?null:person?'link':'new',
    attachments:exclude?[]:[...$('attachments').querySelectorAll('select')].filter(el=>el.value)
      .map(el=>({file_id:+el.dataset.file,choice:el.value,revision:+el.dataset.revision})),
    candidate_id:person?.id,profile_revision:person?.revision,resolution:action==='draft'?$('reason').value:'',
    attachment_id:exclude?null:Number($('attachment').value)||null,notice_verified:$('verified').checked,
    approved:exclude||action==='draft'?[]:[...$('comparison').querySelectorAll('.approve:checked')].map(i=>i.value)};
}
let pending,lastAttempt;
function confirmAction(action){
  if(saving||!record)return;
  const d=payload(action),reject=action==='reject';
  const jobs=d.job_ids.map(id=>record.jobs.find(j=>j.id===id));
  const blocked=jobs.some(j=>!j||restriction(j)==='Already Added');
  const effects=[(d.candidate_id?'Link '+current().profile.candidate_code:'Register in Candidate Desk')+
    ' · '+($('f_full_name').value||'Application #'+record.id)];
  if(d.identity_choice==='new'&&record.comparison.previous.length)effects.push('Create one profile after comparing previous applications. Review other emails separately.');
  if(action==='talent')effects.push('Save without assigning any JD.');
  if(jobs.length)effects.push((reject?'Reject only for ':'Add to ')+jobs.map(j=>j?j.jd_code+' '+j.title:'Unavailable JD').join(', '));
  if(d.attachment_id)effects.push('Link resume · '+$('attachment').selectedOptions[0].textContent);
  for(const pick of $('attachments').querySelectorAll('select')){
    if(pick.value)effects.push(pick.parentElement.firstChild.textContent+' · '+pick.selectedOptions[0].textContent);
  }
  if(d.attachment_id||d.attachments.some(a=>a.choice==='same'))effects.push('The last new version becomes primary. You can change it in Resume history.');
  if(d.approved.length)effects.push('Apply approved changes\n'+d.approved.map(k=>
    (names[k]||display(k))+' · '+(format(current().profile[k])||'—')+' → '+mergeValue(k,current().profile[k],$('f_'+k).value)).join('\n'));
  if(reject&&(!selected.size||blocked||checking))effects.splice(0,effects.length,
    'Select available JDs to reject for those roles and keep the candidate. Excluding an unrelated email will not create a profile.');
  show('decisionTitle',reject?'Reject application?':'Confirm candidate save');
  show('question',effects.join('\n'));
  $('exclude').hidden=!reject||!!record.candidate_id;
  $('approve').hidden=reject&&(!selected.size||blocked||checking);
  show('approve',reject?'Reject for selected JDs · Keep profile':'Confirm Save');
  if(!$('approve').hidden){
    const unanswered=[...$('attachments').querySelectorAll('select')].find(el=>!el.value);
    if(unanswered){
      const problem='Review the other attachments before saving.';
      if(!reject){notify(problem,true);unanswered.focus();return}
      $('approve').hidden=true;show('question',problem+' You can still exclude an unrelated email.');
    }else if(needsResolution()){
      if(!reject)return resolveIdentity(d);
      show('question','Review the candidate identity before rejecting for the selected JDs, or exclude an unrelated email.');
      show('approve','Review candidate identity');
    }
  }
  pending=d;$('confirm').showModal();
}
async function submit(data){
  if(saving||!record)return;
  const id=record.id,advance=data.action!=='draft';
  const fingerprint=JSON.stringify([id,data]);
  if(fingerprint!==lastAttempt?.fingerprint)lastAttempt={key:uuid(),fingerprint};
  saving=true;clearTimeout(queryTimer);clearTimeout(changeTimer);++matchNumber;
  $('confirm').close();$('queue').inert=true;
  let completed=false;
  try{
    const result=await api('/'+id+'/decision',{...data,confirmed:true,confirm_updates:!!data.approved.length},lastAttempt.key);
    completed=true;dirty=false;lastAttempt=null;
    const cursor=record.message.received+','+id;
    clearPanels();
    if(advance&&tab!=='all')tab='pending';
    await browse(page,id,advance?cursor:null);
    const count=result.jobs?.length;
    const message=advance?data.action==='non_candidate'?'Email excluded.':data.action==='reject'?
      'Rejected for '+count+' JD'+(count===1?'':'s')+'. Candidate retained.':
      'Candidate saved.'+(count?' Added to '+count+' JD pool'+(count===1?'':'s')+'.':'')+
      (result.resume_id?' Resume linked.':''):'Draft saved.';
    notify(message);
  }catch(e){
    if(completed)notify('Decision saved. Refresh the queue to continue.',true);
    else if(e.code==='INTAKE_IDENTITY_REQUIRED'){
      if(await recheck())resolveIdentity(payload(data.action));
    }else{
      fail(e);
      if(/JD no longer active|Already Added|unresolved selection/.test(e.message))await recheck();
    }
  }finally{
    saving=false;checking=false;$('queue').inert=false;
    if(record&&!$('decisions').hidden)updateAction();
  }
}
async function recheck(){
  if(!record)return;
  const ticket=++matchNumber,id=record.id;
  try{
    const fresh=await api('/'+id+'/check',payload('draft'));
    if(ticket!==matchNumber||record?.id!==id)return;
    if(record.comparison.matches.map(m=>m.id).join()!==fresh.comparison.matches.map(m=>m.id).join())record.separate=false;
    Object.assign(record,fresh);matches();jobs();return true;
  }catch(e){if(ticket===matchNumber)fail(e)}
  finally{if(ticket===matchNumber&&record?.id===id){checking=false;updateAction()}}
}
function scheduleCheck(){
  clearTimeout(changeTimer);++matchNumber;checking=true;updateAction();
  changeTimer=setTimeout(recheck,275);
}
$('review').oninput=e=>{
  const id=e.target.id;
  if(id==='search')return;
  dirty=true;
  if(id.startsWith('f_')){
    const k=id.slice(2),person=current();
    if(person&&list.core.includes(k)){
      const box=$('comparison').querySelector('.updates');
      const approved=new Map([...box.querySelectorAll('.approve:checked')].map(el=>[el.value,el.dataset.next]));
      box.replaceWith(updatesFor(person,approved));
    }
    e.target.parentElement.className='corrected';
    if(id==='f_notice_days'){$('verified').checked=false;$('verifyNotice').hidden=!e.target.value}
    if(matchingFields.has(id.slice(2)))scheduleCheck();
  }
  if(id==='attachment')updateAction();
};
$('category').onchange=()=>{
  if(!isCandidate($('category').value)){
    if(!confirm('Save this category and return the email to Others?')){$('category').value=record.item.category;return}
    submit(payload('draft'));
  }else scheduleCheck();
};
$('convert').onclick=()=>{$('category').value=list.categories[0];dirty=true;layout();scheduleCheck();$('f_full_name').focus()};
$('expand').onclick=()=>{expand($('search').hidden);jobs()};
$('search').oninput=jobs;
$('draft').onclick=()=>submit(payload('draft'));
$('save').onclick=()=>confirmAction(selected.size?'add':'talent');
$('reject').onclick=()=>confirmAction('reject');
$('approve').onclick=()=>{
  if(needsResolution()){$('confirm').close();resolveIdentity(pending)}
  else submit(pending);
};
$('exclude').onclick=()=>submit(payload('non_candidate'));
for(const b of document.querySelectorAll('[data-close]'))b.onclick=()=>b.closest('dialog').close();
$('process').onclick=()=>process();
$('filterToggle').onclick=()=>{
  for(const field of $('filters').elements)if(field.name)field.value=filters.get(field.name)||'';
  $('filterPanel').showModal();
};
$('filters').onsubmit=e=>{
  e.preventDefault();if(!leave())return;
  const params=new URLSearchParams([...new FormData($('filters'))].filter(([,value])=>value));
  if(params.get('from_date')&&params.get('to_date')&&params.get('from_date')>params.get('to_date')){
    $('filters').elements.to_date.setCustomValidity('Check your date range.');
    $('filters').reportValidity();$('filters').elements.to_date.setCustomValidity('');return;
  }
  filters=params;$('filterPanel').close();show('filterToggle','Filters'+(filters.size?' ('+filters.size+')':''));
  browse().catch(fail);
};
$('filters').onreset=e=>{
  if(!leave()){e.preventDefault();return}
  filters=new URLSearchParams();$('filterPanel').close();show('filterToggle','Filters');$('query').value='';tab='pending';
  browse().catch(fail);
};
$('query').oninput=()=>{clearTimeout(queryTimer);queryTimer=setTimeout(()=>{if(leave())browse().catch(fail)},180)};
$('prev').onclick=()=>{if(leave())browse(page-1).catch(fail)};
$('next').onclick=()=>{if(leave())browse(page+1).catch(fail)};
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=''}});
setupSync({api,date,notify,refreshQueue});
refreshQueue().catch(fail);
