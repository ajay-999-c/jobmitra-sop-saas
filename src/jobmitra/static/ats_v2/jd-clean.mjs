import {mouStatusHTML,openMouWorkspace} from './mou.mjs';
import {formatExperienceYears} from './candidate-format.mjs';
import {installPool} from './candidate-pool.mjs';
import {installDirectMovement} from './direct-movement.mjs';
// Presentation and sourcing adapter only. Canonical services own all recruitment facts.
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const closed=new Set(['NOT_SELECTED','NOT_JOINED','SELECTION_CANCELLED']);
export function allocation(candidate,job){
 const linked=job.candidates.some(c=>String(c.id)===String(candidate.id))||(candidate.participation||[]).some(p=>!p.attachment_removed&&String(p.job_id)===String(job.id));
 if(linked)return {allowed:false,label:'Already added',tone:'linked',reason:'Already linked to this JD'};
 if(job.status!=='ACTIVE')return {allowed:false,label:'Not eligible',tone:'unavailable',reason:'Only active JDs accept candidates'};
 if(candidate.is_active===false||candidate.can_allocate!==true)return {allowed:false,label:'Not eligible',tone:'unavailable',reason:({PLACED_LOCKED:'Confirmed joining; not eligible for a new JD',SELECTED_ON_HOLD:'Selected; new JD allocation is on hold'})[candidate.allocation_eligibility]||'Candidate is unavailable for new JD allocation'};
 return {allowed:true,label:'Available',tone:'good',reason:''};
}
export function salaryLabel(person){
 const amount=person.expected_salary_inr;
 if(amount===null||amount===undefined)return 'Not recorded';
 const raw=String(amount),match=raw.match(/^(\d+)(\.\d+)?$/);
 const value=match?BigInt(match[1]).toLocaleString('en-IN')+(match[2]||''):raw;
 const period=({MONTHLY:'month',ANNUAL:'year'})[person.expected_salary_period]||'period not recorded';
 const basis=({CTC:'CTC',GROSS:'gross',IN_HAND:'in hand'})[person.expected_salary_basis]||'basis not recorded';
 return '₹'+value+' / '+period+' · '+basis;
}
export function experienceLabel(person){
 const years=Number.isInteger(person.experience_months)&&person.experience_months>=0?person.experience_months/12:person.experience_years;
 return formatExperienceYears(years);
}
export function linkedRows(context,filter){
 const rows=context.reached(context.stage);
 if(filter==='here')return rows.filter(c=>context.stageOf(c)===context.stage&&!closed.has(context.stageOf(c)));
 if(filter==='selected')return rows.filter(c=>['SELECTED','JOINED'].includes(context.stageOf(c)));
 if(filter==='closed')return rows.filter(c=>closed.has(context.stageOf(c)));
 return rows.slice().sort((a,b)=>{const rank=c=>closed.has(context.stageOf(c))?2:context.stageOf(c)===context.stage&&context.stage!=='JOINED'?0:1;return rank(a)-rank(b);});
}
export function feedbackAtStage(candidate,stage,name){
 const round=stage.startsWith('ROUND:')?stage.slice(6):null,code=round?'ROUND':stage;
 return (candidate.journey||[]).filter(e=>{
  if(!e.feedback?.trim()||['MILESTONE','INTERVIEW_SCHEDULED'].includes(e.type))return false;
  if(e.feedback_stage)return e.feedback_stage.stage_code===code&&(code!=='ROUND'||e.feedback_stage.round_id===round);
  if(code!=='ROUND')return e.fromKey===code||e.toKey===code;
  const id=e.round_id||e.to_round_id||e.from_round_id;
  return id? id===round : [e.fromName,e.toName].includes(name);
 });
}
export function stagePresentation(context,c){
 const key=context.stageOf(c),decision=context.decision(c,context.stage);
 if(closed.has(key))return {tone:'red',label:context.label(c)};
 if(['ADVANCED','COMPLETED'].includes(decision))return {tone:'green',label:'Stage completed'};
 return {tone:'amber',label:'Awaiting action'};
}
export function createPoolAttacher(native){
 const owners=new Map(),pending=new Map();
 return (candidateId,jobId)=>{
  candidateId=String(candidateId);jobId=String(jobId);const key=jobId+':'+candidateId;
  if(pending.has(key))return pending.get(key);
  if(!owners.has(key))owners.set(key,{});
  const promise=(async()=>{
   await native.addToPool(candidateId,jobId,owners.get(key));
   const member=native.jobs.find(j=>String(j.id)===jobId)?.candidates.find(c=>String(c.id)===candidateId);
   if(!member)throw Error('The server has not confirmed this JD membership. Refresh and retry.');
   return member;
  })().finally(()=>pending.delete(key));
  pending.set(key,promise);return promise;
 };
}

export function onboardingProgress(c,emails){
 const sent=new Set(emails.filter(e=>String(e.jd_candidate_id)===String(c.linkId)&&e.status==='Accepted by Gmail').map(e=>e.template_id));
 const done=[sent.has('selected'),sent.has('document_request'),sent.has('offer_letter')||sent.has('mou'),c.selectionOutcome==='JOINED_CONFIRMED'];
 return {done,label:c.selectionOutcome==='NOT_JOINED'||c.selectionOutcome==='SELECTION_CANCELLED'?'Not Joined':done.every(Boolean)?'Onboarding complete':!done[0]?'Selection email pending':!done[1]?'Document request pending':!done[2]?'Offer / MoU pending':'Awaiting joining'};
}

export function installCleanJD(native,options){
 installDirectMovement(native,options);
 window.addEventListener('jobmitra-mou-update',event=>void native.run(async()=>{await native.refreshJD(event.detail.jobId,{force:true});options.renderCandidates?.();}));
 const root=options.root;
 const style=document.createElement('link');
 style.rel='stylesheet';style.href=new URL('./candidate-pool.css',import.meta.url).href;root.append(style);
 const pool=installPool(native,options,{esc,salaryLabel,experienceLabel,memberActions});
 let paymentCleanup=null,paymentTicket=0,savedVisibility=null;
 const keepPaymentVisible=()=>{if(!savedVisibility)return;const host=root.getElementById('paymentsHost');for(const node of savedVisibility.keys())if(node!==host&&!node.hidden)node.hidden=true;};
 new MutationObserver(keepPaymentVisible).observe(root.querySelector('main'),{subtree:true,childList:true,attributes:true,attributeFilter:['hidden']});
 root.addEventListener('click',event=>{const button=event.target.closest('button');if(!button)return;
  if(button.dataset.paymentKind){event.stopImmediatePropagation();event.preventDefault();const ticket=++paymentTicket;paymentCleanup?.();const main=root.querySelector('main');let host=root.getElementById('paymentsHost');if(!host){host=document.createElement('div');host.id='paymentsHost';main.append(host);}savedVisibility??=new Map([...main.children].filter(c=>c!==host).map(c=>[c,c.hidden]));for(const child of savedVisibility.keys())child.hidden=true;host.hidden=false;root.querySelectorAll('.workspace-tab').forEach(b=>b.classList.toggle('active',b===button));void native.run(async()=>{const {openPayments}=await import('./payments.mjs');if(ticket!==paymentTicket)return;const dispose=await openPayments(host,native,button.dataset.paymentKind);if(ticket===paymentTicket)paymentCleanup=dispose;else dispose();},options.toast);return;}
  if(savedVisibility&&button.closest('.jd-sidebar')){paymentTicket++;paymentCleanup?.();root.getElementById('paymentsHost').hidden=true;root.querySelectorAll('[data-payment-kind]').forEach(b=>b.classList.remove('active'));for(const [node,hidden]of savedVisibility)node.hidden=hidden;savedVisibility=null;}
 },true);
 const $=id=>root.getElementById(id),context=()=>options.context();
 const stageState={filter:'reached'};
 function stageChanged(){pool.reset();stageState.filter='reached';}
 function summary(){
  const {job}=context(),t=options.target(job);
  const node=$('jdTargetSummary');if(!node)return;
  node.className='summary '+t.key;
  node.innerHTML=`<div><span class="label">Created</span><strong>${esc(options.created(job))}</strong></div><div><span class="label">Target date</span><strong>${esc(options.date(job.targetDate))}</strong><small><span class="status ${t.key==='overdue'?'red':t.key==='due'?'amber':t.key==='track'||t.key==='filled'?'green':'neutral'}"><i></i>${esc(t.key==='overdue'?'Overdue':t.label)}</span> · ${esc(t.detail)}</small></div><div><span class="label">Joined / vacancies</span><strong>${options.joined(job)} / ${esc(job.vacancies==null||job.vacancies===''?'Not set':job.vacancies)}</strong></div>`;
 }
 function workflow(){
  const ctx=context();
  const card=d=>`<button type="button" class="stage ${ctx.stage===d.key?'selected':''} ${d.key==='JOINED'?'joined':''}" data-kind="${d.kind==='standard'?'core':d.kind}" data-stage-filter="${esc(d.key)}" title="${esc(d.name+(ctx.job.rounds?.find(r=>'ROUND:'+r.id===d.key)?.description?' — '+ctx.job.rounds.find(r=>'ROUND:'+r.id===d.key).description:''))}" aria-pressed="${ctx.stage===d.key}" aria-label="${esc(d.name)}, ${options.count(d.key)} reached, ${options.awaiting(d.key)} awaiting action"><span class="stage-title">${esc(d.name)}</span><span class="stage-num">${options.count(d.key)}</span><span class="stage-meta"><b>${options.awaiting(d.key)}</b> awaiting action</span></button>`;
  const group=(label,kind)=>{const items=ctx.defs.filter(d=>d.kind===kind);return `<div class="group"><div class="group-label">${label}</div><div class="steps">${items.length?items.map(card).join('<span class="next-arrow" aria-hidden="true">›</span>'):`<p class="workflow-empty">${ctx.job.workflowMode==='UNKNOWN'?'Company interview plan not confirmed':ctx.job.workflowMode==='DIRECT'?'Direct selection · no company interview rounds':'No active company interview rounds'}</p>`}</div></div>`;};
  return `<section class="section workflow" aria-label="Hiring workflow"><div class="section-heading"><h2>Hiring Workflow</h2><span class="hint">Select a stage · cumulative stage reach</span></div><div class="rail">${group('Jobmitra Process','standard')}${group('Company Interview Process','interview')}${group('Hiring Outcomes','outcome')}</div></section>`;
 }
 function memberActions(c){
  const ctx=context(),key=ctx.stageOf(c),next=ctx.next(c),canAct=!ctx.disabled&&!closed.has(key)&&key!=='JOINED'&&key===ctx.stage;
  const email=ctx.canEmail(key)&&!(['NOT_JOINED','SELECTION_CANCELLED'].includes(key)&&['SELECTED','JOINED'].includes(ctx.stage));
  const menu=`<details class="jd-row-more"><summary role="button" aria-haspopup="menu" aria-expanded="false" aria-label="More actions for ${esc(c.name)}" title="More actions">⋯</summary><div class="jd-row-menu" role="menu"><button type="button" role="menuitem" data-clean-profile="${c.id}">Profile</button>${c.selectedOn?`<button type="button" role="menuitem" data-onboarding="${c.id}">Onboarding history</button>`:''}${!ctx.disabled?`<button type="button" role="menuitem" data-feedback-candidate="${c.id}">Feedback</button>${canAct&&key.startsWith('ROUND:')?`<button type="button" role="menuitem" data-schedule-interview="${c.id}">Schedule Interview</button>`:''}`:''}${canAct&&key==='CONTACT'?`<button type="button" role="menuitem" data-remove-attachment="${c.id}">Remove from JD</button>`:''}${['SELECTED','JOINED'].includes(key)?'<button type="button" role="menuitem" data-goto-view="placement">Placement &amp; Billing</button>':''}</div></details>`;
  return `<div class="rowactions">${email?`<button class="btn small" data-compose-candidate-email="${c.id}">Email</button>`:''}${key==='SELECTED'&&canAct?`<button class="btn small" data-onboarding="${c.id}">Onboarding ▾</button><button class="btn primary" data-confirm-joined="${c.id}">Confirm joining</button><button class="btn small" data-not-joined="${c.id}">Not Joined</button>`:''}${canAct&&next?`<button class="btn primary" data-move-next="${c.id}" title="Next: ${esc(options.stageName(next))}">Next Stage →</button>`:''}${canAct?`<button class="btn small" data-direct-stage="${c.id}">Move to Stage</button>`:''}${canAct&&key!=='SELECTED'?`<button class="btn small reject-visible" data-mark-not-selected="${c.id}">Not Selected</button>`:''}${menu}</div>`;
 }
 function tableMembers(items){
  const ctx=context();
  return items.map(c=>{
   const key=ctx.stageOf(c),next=ctx.next(c),canAct=!ctx.disabled&&!closed.has(key)&&key!=='JOINED'&&key===ctx.stage;
   const feedback=feedbackAtStage(c,ctx.stage,options.stageName(ctx.stage))[0],person=native.people.find(p=>p.id===c.id),presentation=stagePresentation(ctx,c),status=presentation.tone;
   const progress=onboardingProgress(c,native.emailEntries||[]);
   const decisionText=presentation.label;
   const rejection=key==='NOT_SELECTED'&&c.rejection?'Not Selected at '+(c.rejection.stageKey==='ROUND'?c.rejection.stageName:options.stageName(c.rejection.stageKey))+' · '+c.rejection.at:'';
   return `<tr><td><div class="person"><button type="button" class="profile-name" data-clean-profile="${c.id}">${esc(c.name)}</button><small>${esc(person?.title||'')}</small></div></td><td data-label="Current status"><span class="row-status ${status}">${esc(decisionText)}<small>Current: ${esc(ctx.label(c))}</small></span>${key==='SELECTED'||mouStatusHTML(native.snapshot.events,ctx.job.id,c.id).includes('View MoU')?mouStatusHTML(native.snapshot.events,ctx.job.id,c.id):''}${canAct&&next?`<small class="next-destination">Next: ${esc(options.stageName(next))}</small>`:''}</td><td data-label="${ctx.stage==='SELECTED'?'Onboarding status':'Latest feedback'}"><span>${ctx.stage==='SELECTED'?esc(progress.label)+'<small class="next-destination">'+progress.done.filter(Boolean).length+'/4 completed</small>':esc(feedback?.feedback||'No feedback recorded at this stage')}</span>${rejection?`<small class="next-destination">Rejection: ${esc(rejection)}</small>`:''}</td><td>${memberActions(c)}</td></tr>`;
  }).join('');
 }
 function panel(host){
  if(!host)return;
  const ctx=context(),s=stageState;
  if(ctx.stage==='POOL')return pool.mount(host);
  const members=linkedRows(ctx,s.filter);
  const preserved=host.querySelector('#onboardingHost');
  host.innerHTML=`<section class="section pipeline" aria-label="Candidate pipeline"><div class="pipeline-top"><div><h2>${esc(options.stageName(ctx.stage))}</h2><p>Review candidates and move them through this requirement.</p></div><div class="pipeline-actions"><span class="muted">${ctx.job.candidates.length} linked candidates</span><label class="sr-only" for="cleanStageFilter">Filter linked candidates</label><select id="cleanStageFilter">${[['reached','All reached'],['here','At this stage'],['selected','Selected / Joined'],['closed','Not Selected / Not Joined']].map(([v,t])=>`<option value="${v}" ${v===s.filter?'selected':''}>${t}</option>`).join('')}</select></div></div>
  <div class="results-header"><b>${members.length} candidates</b><span>${s.filter==='here'?'Currently at this stage':s.filter==='reached'?'Includes previously advanced candidates':'Filtered candidate history'}</span></div>${ctx.stage==='COMPANY_SUBMISSION'?'<div class="clean-batch"><button class="btn primary small" data-compose-submission id="composeBatchBtn" disabled>✉ Compose submission (0)</button></div>':''}<div class="table-wrap"><table class="candidate-table"><thead><tr><th>Candidate</th><th>Current status</th><th>${ctx.stage==='SELECTED'?'Onboarding status':'Latest feedback'}</th><th class="align-right">Actions</th></tr></thead><tbody>${tableMembers(members)}</tbody></table></div>${!members.length?'<div class="empty"><strong>No candidates in this view</strong>Select All reached to view historical participation.</div>':''}</section>`;
  if(preserved&&String(preserved.dataset.jobId)===String(ctx.job.id)&&ctx.stage==='SELECTED')host.append(preserved);
  if(ctx.stage==='COMPANY_SUBMISSION')host.querySelectorAll('tbody tr').forEach((row,i)=>{const cell=row.querySelector('td');const box=document.createElement('input');box.type='checkbox';box.dataset.submissionSelect=members[i].id;box.setAttribute('aria-label','Include '+members[i].name+' in candidate submission email');cell.prepend(box);});
 }
 const closeMenus=except=>root.querySelectorAll('.jd-row-more[open]').forEach(d=>{if(d!==except)d.open=false;});
 root.addEventListener('toggle',event=>{const details=event.target;if(!details.matches?.('.jd-row-more'))return;details.querySelector('summary').setAttribute('aria-expanded',String(details.open));if(!details.open)return;closeMenus(details);const menu=details.querySelector('.jd-row-menu'),rect=details.querySelector('summary').getBoundingClientRect();menu.style.left=Math.max(8,Math.min(rect.right-190,innerWidth-198))+'px';menu.style.top=Math.max(8,Math.min(rect.bottom+4,innerHeight-menu.scrollHeight-8))+'px';},true);
 root.addEventListener('click',event=>{if(!event.target.closest('.jd-row-more')||event.target.closest('.jd-row-menu button'))closeMenus();});
 window.addEventListener('keydown',event=>{if(event.key==='Escape')closeMenus();});
 root.addEventListener('click',event=>{const button=event.target.closest('[data-remove-attachment]');if(!button)return;void native.run(async()=>{const ctx=context(),c=ctx.job.candidates.find(c=>c.id===button.dataset.removeAttachment);await native.correctAttachment(ctx.job,c,'REMOVE',button);await native.refreshJD(ctx.job.id,{force:true});},options.toast);});
 root.addEventListener('change',event=>{if(event.target.id==='cleanStageFilter'){stageState.filter=event.target.value;options.renderCandidates();}});
 root.addEventListener('click',event=>{
  const button=event.target.closest('button');if(!button||button.disabled)return;const d=button.dataset;
  if(d.onboarding||d.notJoined){const ctx=context(),c=ctx.job.candidates.find(c=>String(c.id)===String(d.onboarding||d.notJoined));void native.run(async()=>{const {openOnboarding}=await import('./onboarding.mjs');const workspace=await openOnboarding(native,{root,job:ctx.job,isCurrent:()=>String(context().job.id)===String(ctx.job.id)&&context().stage===ctx.stage},c);if(d.notJoined)workspace.closeSelection();},options.toast);return;}
  if(d.generateMou){const ctx=context(),c=ctx.job.candidates.find(c=>String(c.id)===d.generateMou);void native.run(()=>openMouWorkspace(native,ctx.job,c,button),options.toast);return;}
  if(button.id==='registerPipelineCandidate'){
   const ctx=context(),position=window.scrollY;
   const job={id:String(ctx.job.id),title:ctx.job.title,company:ctx.job.company,stage:ctx.stage};
   void native.run(()=>window.JobmitraUnified.registerCandidate({job,onClose:()=>window.scrollTo({top:position,behavior:'instant'}),onComplete:async()=>{await native.refreshJD(job.id,{force:true});window.scrollTo({top:position,behavior:'instant'});options.toast('Candidate added to this JD.');}}),options.toast);return;
  }
  if(d.cleanOpenMember){native.openMembership(d.cleanOpenMember,context().job.id);return;}
  if(d.cleanProfile){void native.run(async()=>{await window.JobmitraUnified.openCandidate(d.cleanProfile);},options.toast);return;}
 });
 return {summary,workflow,panel,stageChanged,feedbackHistory:(c,key)=>feedbackAtStage(c,key,options.stageName(key))};
}
