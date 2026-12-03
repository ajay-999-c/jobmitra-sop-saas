// Existing JD actions + Email Studio; this adapter does not transition candidates.
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function mouSummary(events,jobId,candidateId){
 const versions=events.filter(e=>e.event_type==='MOU_GENERATED'&&String(e.job_id)===String(jobId)&&String(e.candidate_id)===String(candidateId)).sort((a,b)=>Number(b.id)-Number(a.id));
 const row=versions[0]?.payload||versions[0]?.payload_json;if(!row)return {status:'MoU not generated'};
 const sent=events.some(e=>e.event_type==='EMAIL_SEND_RESULT'&&String(e.job_id)===String(jobId)&&String(e.candidate_id)===String(candidateId)&&(e.payload||e.payload_json)?.status==='Accepted by Gmail'&&(e.payload||e.payload_json)?.attachment?.document_id===row.id&&(e.payload||e.payload_json)?.attachment?.sha256===row.sha256);
 return {...row,status:sent?'MoU sent':'MoU ready to send'};
}
export function mouStatusHTML(events,jobId,candidateId){
 const item=mouSummary(events,jobId,candidateId),base='/api/v12/approved/jobs/'+encodeURIComponent(jobId)+'/candidates/'+encodeURIComponent(candidateId)+'/mou/';
 return '<small class="next-destination">'+esc(item.status)+(item.id?' · <a target="_blank" rel="noopener" href="'+base+encodeURIComponent(item.id)+'/pdf">View MoU</a> · <a href="'+base+encodeURIComponent(item.id)+'/pdf?download=true">Download PDF</a>':'')+'</small>';
}
export async function openMouWorkspace(native,job,candidate,opener){
 await native.authorize();
 const dialog=document.createElement('dialog');dialog.setAttribute('aria-label','Generate contractual MoU');dialog.style.cssText='width:min(1500px,96vw);height:92vh;max-height:92vh;border:1px solid #dde3ed;border-radius:12px;padding:12px;background:#f5f7fb';
 const close=document.createElement('button');close.type='button';close.textContent='Close MoU';close.style.cssText='float:right;margin-bottom:8px';
 const frame=document.createElement('iframe');frame.title='Contractual MoU workspace';frame.style.cssText='width:100%;height:calc(100% - 45px);border:0';frame.src='/api/v12/approved/jobs/'+encodeURIComponent(job.id)+'/candidates/'+encodeURIComponent(candidate.id)+'/mou/workspace';dialog.append(close,frame);document.body.append(dialog);
 const finish=()=>{dialog.close();dialog.remove();opener?.focus();};close.addEventListener('click',finish);dialog.addEventListener('cancel',event=>{event.preventDefault();finish();});
 window.JobmitraOpenMouEmail=async value=>{
  if(String(value.jobId)!==String(job.id)||String(value.candidateId)!==String(candidate.id))throw Error('MoU candidate or JD context changed.');
  const item=value.document;await window.JobmitraUnified.openEmailStudio({jobId:String(job.id),viewStage:'SELECTED',status:'mou',templateOverride:true,candidates:[{id:String(candidate.id)}],mouDocument:item});finish();
 };
 dialog.addEventListener('close',()=>{delete window.JobmitraOpenMouEmail;});dialog.showModal();
}
export function mouEmailContent(data,{get,escapeHtml}){
 return {subject:'Memorandum of Understanding (MoU) | '+get('jobPosition')+' | e-Friend Technologies',eyebrow:'CONTRACTUAL EMPLOYMENT',title:'Your Memorandum of Understanding',sub:'Please review the attached contractual employment terms.',greeting:'Dear <strong>'+escapeHtml(get('candidateName'))+'</strong>,',intro:'Please find attached your Memorandum of Understanding for the <strong>'+escapeHtml(get('jobPosition'))+'</strong> position with <strong>e-Friend Technologies</strong>.',statusLabel:'MOU DETAILS',details:[{label:'Position',value:escapeHtml(get('jobPosition'))},{label:'Employer',value:'e-Friend Technologies'},{label:'Employment type',value:'Contract'}],body:'Please review the terms and conditions in the attached document. Sign, date and return a copy within one working day to confirm your acceptance.',next:'If you have any questions about these terms, please contact the Jobmitra team.',readinessHtml:''};
}
export function installMouEmail(doc,context){
 const select=doc.getElementById('candidateStatus'),option=doc.createElement('option');option.value='mou';option.textContent='Memorandum of Understanding · Candidate only';select.querySelector('option[value="offer_received"]').before(option);
 const box=doc.createElement('section');box.className='draft-recipients';box.id='mouAttachmentSection';doc.querySelector('.preview-top').after(box);
 const refresh=()=>{box.hidden=select.value!=='mou';if(box.hidden)return;box.replaceChildren();const item=context?.mouDocument;if(!item){box.textContent='Generate or select a saved MoU from Selected by Company before sending.';return;}box.textContent='Attached PDF: '+item.filename+' · '+item.size.toLocaleString()+' bytes · Version '+item.version;};
 doc.defaultView.JobmitraMouDocument=()=>select.value==='mou'?context?.mouDocument?.id||null:null;
 doc.defaultView.JobmitraMouError=()=>select.value==='mou'&&!context?.mouDocument?'Choose a generated MoU first.':'';
 select.addEventListener('change',refresh);refresh();return {refresh};
}
