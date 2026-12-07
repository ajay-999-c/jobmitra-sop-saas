// Lazy selected-candidate workspace. No prototype records or browser persistence.
import {updateOnboardingSteps} from './onboarding-progress.mjs';
import {documents} from './onboarding-documents.mjs';
import {openMouWorkspace} from './mou.mjs';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const labels=['Selection confirmation','Document request','Offer Letter / MoU','Confirm joining'];
const reasons=['Document verification failed','Candidate declined the offer','Candidate did not join','Candidate joined another company','Company withdrew the offer','Other'];
const aborted=()=>Object.assign(Error('No joining recorded.'),{cancelled:true});
export function styleDialog(dialog){dialog.dataset.onboardingDialog='';if(!document.head.querySelector('[data-onboarding-style]')){const link=document.createElement('link');link.rel='stylesheet';link.href='/static/ats-v2/onboarding-dialog.css';link.dataset.onboardingStyle='';document.head.append(link);}}
export const joiningDateInput=(name,value,max,min='')=>`<input type="date" name="${esc(name)}" value="${esc(value)}" max="${esc(max)}" min="${esc(min)}" required>`;
export function chooseJoiningDate(job,c,today){
 return new Promise((resolve,reject)=>{
  const dialog=document.createElement('dialog');dialog.setAttribute('aria-label','Confirm actual joining');dialog.innerHTML=`<form><h3>Confirm Joining</h3><p>${esc(c.name)} · ${esc(job.title)}</p><label>Actual Joining Date${joiningDateInput("actual","",today)}</label><label><input type="checkbox" name="confirmed" required> I confirm the candidate actually joined on this date.</label><p role="alert"></p><button type="button" data-cancel>Cancel</button><button type="submit">Confirm Joining</button></form>`;
  styleDialog(dialog);const end=()=>{dialog.close();dialog.remove();};dialog.querySelector('[data-cancel]').onclick=()=>{end();reject(aborted());};dialog.addEventListener('cancel',event=>{event.preventDefault();end();reject(aborted());});
  dialog.querySelector('form').onsubmit=event=>{event.preventDefault();const date=dialog.querySelector('[name=actual]').value;if(!date||date>today)return;end();resolve(date);};document.body.append(dialog);dialog.showModal();
 });
}
export async function openOnboarding(native,options,candidate,initialStep){
 const {root,job}=options,host=root.querySelector('#pipelineCandidateList');if(!host)throw Error('Open Candidate Pipeline first.');
 const previous=root.querySelector('#onboardingHost');previous?.dispatchEvent(new Event('jobmitra-onboarding-close'));previous?.remove();const container=document.createElement('div');container.id='onboardingHost';container.dataset.jobId=String(job.id);host.append(container);const shadow=container.attachShadow({mode:'open'});
 let ctx,step=initialStep??0,busy=false,disposed=false;
 const base='/api/v12/approved/jobs/'+job.id+'/candidates/'+candidate.id+'/onboarding';
 const load=async()=>{ctx=await native.api(base);if(initialStep===undefined)step=ctx.step;render();};
 const email=(status,offerDocument)=>window.JobmitraUnified.openEmailStudio({jobId:job.id,viewStage:'SELECTED',status,offerDocument,templateOverride:true,candidates:[{id:candidate.id}]});
 const post=async(action,owner,extra={})=>{await native.authorize();await native.api(base,{idempotency_key:native.key(owner),expected_context:ctx.expected_context,action,step,confirmed:true,...extra},'POST',owner);};
 async function run(fn){if(busy||disposed)return;busy=true;shadow.querySelector('section').inert=true;try{await fn();}catch(error){if(!error.cancelled)shadow.querySelector('[role=alert]').textContent=error.message;}finally{busy=false;if(shadow.querySelector('section'))shadow.querySelector('section').inert=false;}}
 function render(){
  if(disposed||!container.isConnected)return;
  const active=ctx.active;
  const outcome=ctx.selection_outcome==='JOINED_CONFIRMED'?'Joined on '+ctx.joined_on:ctx.selection_outcome==='NOT_JOINED'?'Not Joined':ctx.selection_outcome==='SELECTION_CANCELLED'?'Selection Cancelled':'Selection pending · JD '+(ctx.job_status||'not active');
  shadow.innerHTML='<link rel="stylesheet" href="/static/ats-v2/onboarding.css"><section class="panel"><div class="panel-heading"><div><h3>Candidate Onboarding</h3><div class="sub">'+esc(ctx.candidate_name)+' · '+esc(ctx.job_title)+' · '+esc(ctx.company_name)+'</div></div><div class="panel-tools">'+(active?'<button data-close-selection>Not Joined</button>':'')+'<button data-collapse>Collapse ↑</button></div></div><p role="alert" class="onboarding-error"></p>'+(!active?'<p class="outcome-label '+(['NOT_JOINED','SELECTION_CANCELLED'].includes(ctx.selection_outcome)?'closed':'')+'">'+esc(outcome)+(ctx.selection_outcome==='JOINED_CONFIRMED'?' <button type="button" data-edit-joining>Edit</button>':'')+'</p>':'')+'<div class="workspace"><aside class="steps">'+labels.map((name,i)=>'<button class="step '+(step===i?'active':'')+'" data-step="'+i+'"><span class="step-icon '+(ctx.completed[i]?'done':'')+'">'+(ctx.completed[i]?'✓':i+1)+'</span><span class="step-name">'+name+'<span class="step-state">'+(ctx.completed[i]?'Completed':i===3?'Awaiting actual joining':'Pending')+'</span></span></button>').join('')+'</aside><div class="detail"><h3>'+labels[step]+'</h3>'+(!active?'<p>'+esc(outcome+(ctx.closure_reason?' · '+ctx.closure_reason:''))+' · History retained</p>'+(step===2?'<div class="detail-card" data-offer></div>':''):step===0?'<div class="detail-card"><h4>Congratulations on your selection!</h4><p>'+esc(ctx.email||'Registered email missing')+'</p><button data-email="selected">Email</button></div><button data-continue="1">Continue to documents →</button>':step===1?'<div class="detail-card"><h4>Documents Required for Onboarding</h4><p>Standard 13-document list · PDF/JPG</p>'+documents.map(d=>'<p><strong>'+esc(d[0])+'</strong> · '+esc(d[1])+(d[2]?' — If applicable':'')+'</p>').join('')+'<button data-email="document_request">Email</button></div><button data-continue="2">Continue to Offer →</button>':step===2?'<div class="offer-choice"><div class="choice-card" data-offer><p>Loading saved Offer PDFs…</p></div><div class="choice-card"><h4>Contractual MoU</h4><p>e-Friend Technologies · Explicit contractual authorization required.</p><button data-mou>Generate MoU</button></div></div><button data-continue="3">Continue to Joining →</button>':'<form id="joiningForm" class="join-form"><label>Actual Joining Date<input type="date" name="joined" max="'+esc(ctx.today)+'" required></label><label><input type="checkbox" name="confirmed" required> I confirm actual joining on this date.</label><button type="submit">Confirm Joining</button></form>')+'</div></div></section>';
  updateOnboardingSteps(shadow,ctx,step);
  const offer=shadow.querySelector('[data-offer]');if(offer)void import('./onboarding-offer.mjs').then(({mountOffer})=>mountOffer(offer,{native,base,ctx,email,readOnly:!ctx.active})).catch(error=>{if(offer.isConnected)offer.textContent=error.message;});
 }
 shadow.addEventListener('click',event=>{const b=event.target.closest('button');if(!b)return;const d=b.dataset;
  if('editJoining'in d){void run(async()=>{const {editJoiningDate}=await import('./joining-date.mjs');await editJoiningDate(native,job.id,candidate.id);});return;}
  if('collapse'in d){disposed=true;container.remove();return;}
  if(d.step!==undefined){step=Number(d.step);render();return;}
  if(d.continue!==undefined)void run(async()=>{step=Number(d.continue);await post('STEP',b);render();});
  if(d.email)void run(()=>email(d.email));
  if('mou'in d)void run(()=>openMouWorkspace(native,job,candidate,b));
  if('closeSelection'in d)openClosure();
 });
 shadow.addEventListener('submit',event=>{if(event.target.id!=='joiningForm')return;event.preventDefault();const form=event.target;void run(async()=>{await native.outcome(job,candidate,'JOIN',form,null,'NOT_SPECIFIED',{actual_joining_date:form.elements.joined.value,confirmed:form.elements.confirmed.checked});await native.refreshJD(job.id,{force:true});await load();});});
 function openClosure(){
  const modal=document.createElement('dialog');modal.setAttribute('aria-label','Not Joined');modal.innerHTML='<form><h3>Not Joined</h3><p>'+esc(ctx.candidate_name)+' · '+esc(ctx.job_title)+'</p><label>Reason<select name="reason" required><option value="">Choose reason</option>'+reasons.map(r=>'<option>'+r+'</option>').join('')+'</select></label><label data-other hidden>Other explanation<textarea name="explanation" maxlength="1000"></textarea></label><label>Internal note (optional)<textarea name="note" maxlength="3000"></textarea></label><p>Only this JD candidature will close. History is retained. No email is sent.</p><p role="alert"></p><button type="button" data-cancel>Cancel</button><button type="submit">Mark as Not Joined</button></form>';
  styleDialog(modal);const end=()=>{modal.close();modal.remove();};modal.querySelector('[data-cancel]').onclick=end;modal.addEventListener('cancel',event=>{event.preventDefault();end();});modal.querySelector('select').onchange=event=>{const other=event.target.value==='Other';modal.querySelector('[data-other]').hidden=!other;modal.querySelector('[name=explanation]').required=other;};
  let saving=false;modal.querySelector('form').onsubmit=async event=>{event.preventDefault();if(saving)return;saving=true;const f=event.target;f.inert=true;try{await post('NOT_JOINED',f,{reason:f.elements.reason.value,explanation:f.elements.explanation.value,note:f.elements.note.value});await native.refreshJD(job.id,{force:true});await load();end();}catch(error){modal.querySelector('[role=alert]').textContent=error.message;}finally{saving=false;f.inert=false;}};document.body.append(modal);modal.showModal();
 }
 const controller=new AbortController();
 window.addEventListener('jobmitra-email-history-update',event=>{if(event.detail?.jobId&&String(event.detail.jobId)!==String(job.id))return;void native.run(async()=>{const fresh=await native.api(base);if(disposed||!container.isConnected)return;ctx={...ctx,...fresh};if(!ctx.active){render();return;}updateOnboardingSteps(shadow,ctx,step);});},{signal:controller.signal});
 window.addEventListener('jobmitra-joining-date-corrected',event=>{if(String(event.detail?.jobId)===String(job.id)&&String(event.detail?.candidateId)===String(candidate.id))void native.run(load);},{signal:controller.signal});
 const cleanup=()=>{disposed=true;controller.abort();observer.disconnect();};container.addEventListener('jobmitra-onboarding-close',cleanup);
 const observer=new MutationObserver(()=>{if(disposed){cleanup();return;}if(!container.isConnected){const anchor=root.querySelector('#pipelineCandidateList');if(options.isCurrent?.()&&anchor)anchor.append(container);else cleanup();}});observer.observe(root,{childList:true,subtree:true});
 await load();container.scrollIntoView({behavior:'smooth',block:'nearest'});return {select:async index=>{step=index;render();},closeSelection:openClosure};
}
