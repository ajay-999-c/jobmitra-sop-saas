// Optional adapter around the unchanged approved Email Studio document.
import {uuid} from './crypto.mjs';
import {createRecipientEditor,companyTemplates} from './email-recipients.mjs';
export const candidateTemplates=new Set(['jobmitra_screening','screening_completed','screening_cleared','interview_scheduled','technical_interview','custom_round','round1_completed','round1_cleared','round2_completed','round2_cleared','final_completed','selected','offer_received','offer_letter','mou','document_request','joined','not_selected']);
const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function emailEntries(events,now=Date.now()){
 const entries=new Map();
 // State snapshots are newest-first; results may arrive before their attempts.
 for(const event of events.filter(e=>e.event_type==='EMAIL_SEND_ATTEMPT')){const p=event.payload||event.payload_json||{};entries.set(p.email_reference,{...p,created_at:event.created_at,candidate_id:event.candidate_id,job_id:event.job_id,jd_candidate_id:event.jd_candidate_id});}
 for(const event of events.filter(e=>e.event_type==='EMAIL_SEND_RESULT')){const p=event.payload||event.payload_json||{};if(entries.has(p.email_reference))Object.assign(entries.get(p.email_reference),p);}
 return [...entries.values()].sort((a,b)=>String(a.created_at).localeCompare(String(b.created_at))).map(e=>({...e,status:e.status==='Sending'&&now-Date.parse(e.created_at)>120000?'Send outcome unknown':e.status}));
}
export function emailHistoryHTML(entries,candidateId){
 const rows=entries.filter(e=>String(e.candidate_id)===String(candidateId));if(!rows.length)return '';
 return '<section class="profile-v9-card"><h3>Email history</h3>'+rows.slice().reverse().map(e=>'<p><strong>'+escape(e.status)+' · '+(e.test_mode?'Test email':'Email')+'</strong><br>'+escape(e.subject)+'<br>'+escape(e.recipients?.map(r=>r.type+': '+(r.name?r.name+' <'+r.email+'>':r.email)).join(' · ')||'To: '+e.actual_recipient)+' · '+escape(e.sent_at||e.created_at)+(e.communication?'<br>Stage: '+escape(e.communication.selected_stage)+(e.communication.round_name?' · '+escape(e.communication.round_name):'')+' · '+escape(e.communication.intent):'')+(e.attachment?'<br>Attachment: '+escape(e.attachment.filename)+' · '+escape(e.attachment.size)+' bytes · SHA-256 '+escape(e.attachment.sha256):'')+'<br><small>Reference: '+escape(e.email_reference)+(e.gmail_message_id?' · Gmail: '+escape(e.gmail_message_id):'')+'</small></p>').join('')+'</section>';
}
export async function gmailRequest(path,body,base='/api/v12/gmail/'){
 const response=await fetch(base+path,{method:body?'POST':'GET',credentials:'same-origin',cache:'no-store',headers:{'X-Jobmitra-UI':'1',...(body?{'Content-Type':'application/json','Idempotency-Key':body.reference}:{})},...(body?{body:JSON.stringify(body)}:{})});
 let data;
 try{data=await response.json();if(!data||typeof data!=='object'||Array.isArray(data))throw Error();}
 catch{const error=Error('Gmail returned an unreadable response (HTTP '+response.status+').');error.httpStatus=response.status;error.unconfirmed=true;throw error;}
 if(!response.ok){const error=Error(typeof data.detail==='string'?data.detail:'Gmail request could not be confirmed.');error.httpStatus=response.status;throw error;}return data;
}
export function recipientMatches(context,recipient){
 return !!(recipient?.allowed&&String(recipient.candidate_id)===String(context?.candidateId)&&recipient.candidate_name===context.candidateName&&recipient.intended_recipient===String(context.candidateEmail||'').trim().toLowerCase());
}
export function sendConfirmation(connection,recipient,subject,isResend=false,warnings=[],communication=null,attachment=null){
 const rows=Array.isArray(recipient)?recipient:[{type:'TO',email:recipient.actual_recipient}];
 return (isResend?'Send another copy? This may duplicate an earlier accepted/unknown email.\n':connection.mode==='live'?'Send this reviewed email?\n':'Send this reviewed test email?\n')+rows.map(r=>(r.type==='TO'?'To':r.type==='CC'?'Cc':'Bcc')+': '+(r.name?r.name+' <'+r.email+'>':r.email)).join('\n')+'\nSubject: '+subject+(attachment?'\nAttachment: '+attachment.filename+' · '+attachment.size+' bytes\nSHA-256: '+attachment.sha256:'')+(communication?'\nStage: '+(communication.round_name||communication.selected_stage)+' · '+communication.intent.replaceAll('_',' ').toLowerCase()+(communication.attendance_confirmed?'\nAttendance: confirmed':''):'')+(warnings.length?'\n\nConfirm recipient authorization and confidentiality:\n'+warnings.join('\n'):'');
}
export async function bindGmailSend(frame,context,{createEditor=createRecipientEditor}={}){
 const doc=frame.contentDocument,bar=doc.createElement('div'),state=doc.createElement('span'),button=doc.createElement('button'),result=doc.createElement('p'),resend=doc.createElement('button');
 bar.style.cssText='display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin:12px 0';state.setAttribute('role','status');result.setAttribute('role','status');result.style.cssText='width:100%;margin:0;font-size:13px';button.type=resend.type='button';button.className=resend.className='primary-btn';button.textContent='Send Email';resend.textContent='Resend Email';resend.hidden=true;bar.append(state,button,resend,result);doc.querySelector('.preview-top').after(bar);
 let connection,snapshot,editor,reference=uuid(),last=null,busy=false,pending=null,uncertain=false;
 const current=()=>frame.isConnected&&frame.contentDocument===doc;
 const supported=()=>candidateTemplates.has(doc.getElementById('candidateStatus').value)||companyTemplates.has(doc.getElementById('candidateStatus').value);
 const eligible=()=>supported()&&context?.candidateId&&(!context.candidates||context.candidates.length===1)&&snapshot&&editor&&!editor.error()&&!doc.defaultView.JobmitraEmailContextPending&&!doc.defaultView.JobmitraOfferAttachmentError?.()&&!doc.defaultView.JobmitraMouError?.();
 const update=()=>{button.disabled=busy||!!last||uncertain||!connection?.enabled||!eligible();button.hidden=!supported();resend.disabled=busy||!connection?.enabled||!eligible();resend.style.display=!last||last.status==='Sending'||!eligible()?'none':'';};
 state.textContent='Checking Gmail connection…';update();
 doc.getElementById('candidateStatus').addEventListener('change',()=>{editor?.selectTemplate(doc.getElementById('candidateStatus').value);update();});doc.addEventListener('input',update);doc.addEventListener('change',update);doc.addEventListener('jobmitra-context-ready',()=>{
  if(!snapshot||String(snapshot.joined_on||'')===String(context?.joiningDate||'')){update();return;}
  // A reviewed date correction invalidates the old server-side draft fingerprint.
  // Refresh authorization context without discarding manually edited recipients.
  const prior=snapshot;doc.defaultView.JobmitraEmailContextPending=true;update();
  void gmailRequest('email-draft-context/'+encodeURIComponent(context.candidateId)+(context.jobId?'?job_id='+encodeURIComponent(context.jobId):''),null,'/api/v12/').then(fresh=>{
   if(!current()||snapshot!==prior)return;
   if(String(fresh.candidate_id)!==String(context.candidateId)||String(fresh.job_id||'')!==String(context.jobId||'')||String(fresh.company_id||'')!==String(context.companyId||'')||String(fresh.joined_on||'')!==String(context.joiningDate||''))throw Error('Candidate details changed. Reopen this draft.');
   snapshot=fresh;doc.defaultView.JobmitraEmailContextPending=false;update();
  }).catch(error=>{if(current())result.textContent=error.message+' Reload candidate details before sending.';});
 });doc.addEventListener('jobmitra-attachment-change',update);
 // Recipients are part of draft preparation, including manual Copy Email.
 // Gmail availability must never hide editing controls or authorize a send.
 try{
  if(context?.candidateId){
   snapshot=await gmailRequest('email-draft-context/'+encodeURIComponent(context.candidateId)+(context.jobId?'?job_id='+encodeURIComponent(context.jobId):''),null,'/api/v12/');if(!current())return;
   if(String(snapshot.candidate_id)!==String(context.candidateId)||snapshot.candidate_name!==context.candidateName||String(snapshot.job_id||'')!==String(context.jobId||'')||String(snapshot.company_id||'')!==String(context.companyId||''))throw Error('Selected candidate or JD context changed. Reopen the draft.');
   editor=createEditor(doc,snapshot,update);
  }else{
   editor=createEditor(doc,{candidate_email:'',candidate_name:'',contacts:[]},update);
  }
 }catch(error){if(!current())return;result.textContent=error.message;snapshot=null;}
 try{
  connection=await gmailRequest('status');if(!current())return;
  state.textContent=connection.status+(connection.enabled?(connection.mode==='live'?' · Live mode':' · Test mode — approved Pooja recipient only'):'');
  if(connection.detail)result.textContent+=(result.textContent?' · ':'')+connection.detail;
 }catch(error){if(!current())return;state.textContent='Gmail Unavailable';result.textContent+=(result.textContent?' · ':'')+error.message;}
 if(!context?.candidateId)result.textContent='Open an existing candidate or a specific JD email context to enable sending. Manual copy remains available.';
 const show=entry=>{last=entry;if(entry.reconnect_required){connection.enabled=false;state.textContent='Reconnect Required';}result.textContent=entry.status+' · '+(entry.test_mode?'Test email':'Email')+' · '+entry.email_reference+(entry.gmail_message_id?' · Gmail message '+entry.gmail_message_id:'')+(entry.failure_reason?' · '+entry.failure_reason:'');resend.hidden=entry.status==='Sending';update();window.dispatchEvent(new CustomEvent('jobmitra-email-history-update',{detail:{jobId:context?.jobId||null,candidateId:context?.candidateId||null}}));if(entry.status==='Accepted by Gmail')doc.defaultView.dispatchEvent(new Event('jobmitra-email-sent'));};
 const draft=isResend=>{
  const body=doc.getElementById('emailBody'),recipients=editor.get(),first=recipients.find(r=>r.type==='TO'),field=id=>doc.getElementById(id)?.value||'';
  return {reference,candidate_id:Number(context.candidateId),job_id:context.jobId?Number(context.jobId):null,company_id:context.companyId||null,template_id:field('candidateStatus'),intended_recipient:first.email,actual_recipient:first.email,recipients,draft_context:snapshot.draft_context,context_fields:{candidate_name:field('candidateName'),job_title:field('jobPosition'),company_name:field('companyName'),location:field('jobLocation')},...(doc.defaultView.JobmitraOfferAttachment?.()?{attachment:doc.defaultView.JobmitraOfferAttachment()}:{}),...(doc.defaultView.JobmitraOfferDocument?.()?{offer_document_id:doc.defaultView.JobmitraOfferDocument()}:{}),...(doc.defaultView.JobmitraMouDocument?.()?{mou_document_id:doc.defaultView.JobmitraMouDocument()}:{}),subject:field('emailSubject'),html:body.firstElementChild.outerHTML,plain:body.innerText,...(doc.defaultView.JobmitraInterviewPayload?.()?{communication:doc.defaultView.JobmitraInterviewPayload()}:{}),...(isResend?{resend_of:last.email_reference,confirm_resend:true}:{})};
 };
 async function submit(isResend=false){
  if(!current()||busy||!connection?.enabled||!eligible())return;
  if(!doc.defaultView.JobmitraEmailStudioCopyAllowed?.())return;
  busy=true;editor.setLocked(true);doc.defaultView.JobmitraOfferSetLocked?.(true);update();result.textContent='Validating recipients and finalized content…';
  let posting=false;
  try{
   const proposed=draft(isResend),review=await gmailRequest('review',proposed);
   if(!current()||JSON.stringify(proposed)!==JSON.stringify(draft(isResend)))throw Error('The draft changed during review. Review the updated draft before sending.');
   if(!doc.defaultView.confirm(sendConfirmation(connection,review.recipients,proposed.subject,isResend,review.warnings,proposed.communication,review.attachment))){result.textContent='Nothing sent.';return;}
   if(isResend){reference=uuid();proposed.reference=reference;}
   pending={...proposed,recipients:review.recipients,review_digest:review.review_digest,acknowledge_recipient_risk:true};
   posting=true;result.textContent='Sending…';show(await gmailRequest('send',pending));
  }catch(error){
   result.textContent=error.message+(posting?' Check email history before any intentional resend.':' Nothing sent.');
   if(posting){
    // Never allocate a new reference or repeat a possibly accepted POST.
    if(!error.unconfirmed&&error.httpStatus>=400&&error.httpStatus<500)pending=null;else uncertain=true;
    try{const data=await gmailRequest('history/'+context.candidateId),entry=data.items.find(e=>e.email_reference===reference);if(entry)show(entry);}catch{}
   }
  }finally{busy=false;editor.setLocked(false);doc.defaultView.JobmitraOfferSetLocked?.(false);update();}
 }
 button.addEventListener('click',()=>submit());resend.addEventListener('click',()=>submit(true));update();
 if(connection?.enabled){const note=doc.querySelector('body > .note');if(note)note.textContent='Review every recipient, recipient type and the finalized preview. Explicit confirmation is required. Gmail acceptance does not confirm delivery.';const network=doc.querySelector('.header-right > span:first-child');if(network)network.textContent=connection.deployment==='windows_office'?'Office LAN shared access · individual identity unverified':'Local Mac development';const badge=doc.querySelector('.local-badge');if(badge)badge.lastChild.textContent=connection.mode==='live'?' Gmail live mode':' Gmail test mode';const help=frame.ownerDocument.querySelector('.studio-head small');if(help)help.textContent='Review recipients and confidentiality before sending';}
}
