// Supplied split-panel form; canonical IDs and private immutable document versions.
import {uuid} from './crypto.mjs';
const $=id=>document.getElementById(id),jobId=document.body.dataset.jobId,candidateId=document.body.dataset.candidateId;
const base='/api/v12/approved/jobs/'+jobId+'/candidates/'+candidateId+'/mou';
let context=null,epoch=0,timer,previewUrl=null,busy=false,lastBody='',requestKey=uuid(),selected=null;
const keys=['candidate_name','mou_date','position','client_name','proposed_joining_date','contract_duration_months','monthly_ctc_amount','work_schedule','probation_period','signatory_designation'];
const terms=()=>Object.fromEntries(keys.map(key=>[key,['monthly_ctc_amount','contract_duration_months'].includes(key)?Number($(key).value):$(key).value.trim()]));
const notice=text=>{$('status').textContent=text;};
async function request(path,body){
 const response=await fetch(path,{method:body?'POST':'GET',credentials:'same-origin',cache:'no-store',headers:{'X-Jobmitra-UI':'1',...(body?{'Content-Type':'application/json','Idempotency-Key':body.idempotency_key||uuid()}:{})},...(body?{body:JSON.stringify(body)}:{})});
 if(!response.ok){let data;try{data=await response.json();}catch{}throw Error(typeof data?.detail==='string'?data.detail:'Check the MoU fields and authorization (HTTP '+response.status+').');}return response;
}
function invalidate(){selected=null;$('reviewed').checked=false;clearTimeout(timer);const ticket=++epoch;timer=setTimeout(()=>void livePreview(ticket),250);}
async function livePreview(ticket=++epoch){
 if(!context)return;
 try{
  const draft=terms();for(const key of ['candidate_name','position','client_name','signatory_designation'])if(!draft[key])draft[key]='['+key.replaceAll('_',' ')+']';
  const response=await request(base+'/preview',{terms:draft,expected_context:context.expected_context}),html=await response.text();if(ticket!==epoch)return;
  if(previewUrl){URL.revokeObjectURL(previewUrl);previewUrl=null;}$('preview').removeAttribute('src');$('preview').srcdoc=html;notice('Unsaved draft · review all reference values.');
 }catch(error){if(ticket!==epoch)return;$('preview').removeAttribute('srcdoc');$('preview').removeAttribute('src');if(previewUrl){URL.revokeObjectURL(previewUrl);previewUrl=null;}notice(error.message);}
}
async function draftPDF(){
 if(!keys.every(key=>$(key).reportValidity()))return;
 const response=await request(base+'/preview?pdf=true',{terms:terms(),expected_context:context.expected_context});
 const blob=await response.blob();if(previewUrl)URL.revokeObjectURL(previewUrl);previewUrl=URL.createObjectURL(blob);
 $('preview').removeAttribute('srcdoc');$('preview').src=previewUrl;notice('PDF preview · unsaved draft.');
}
async function refreshHistory(){
 const response=await request(base),{items}=await response.json();$('mou-history').replaceChildren();
 for(const item of items){const row=document.createElement('p'),label=document.createElement('span');label.textContent='Version '+item.version+' · '+item.status+' · '+item.created_at;row.append(label);
  for(const [text,download]of [['View MoU',false],['Download PDF',true]]){const a=document.createElement('a');a.textContent=text;a.href=base+'/'+item.id+'/pdf'+(download?'?download=true':'');a.target='_blank';a.rel='noopener';row.append(a);}
  const email=document.createElement('button');email.type='button';email.textContent='Attach to Email';email.addEventListener('click',()=>void run(()=>attach(item)));row.append(email);$('mou-history').append(row);
 }
 if(!items.length)$('mou-history').textContent='MoU not generated';
}
async function attach(item){
 if(window.parent===window||typeof window.parent.JobmitraOpenMouEmail!=='function')throw Error('Open Generate MoU from the selected candidate’s JD.');
 await window.parent.JobmitraOpenMouEmail({jobId,candidateId,document:item});
}
async function save(){
 if(!$('mou-form').reportValidity())return null;
 const body={terms:terms(),expected_context:context.expected_context,reviewed:$('reviewed').checked,authorized_contract:$('authorized').checked};
 const fingerprint=JSON.stringify(body);if(fingerprint!==lastBody){lastBody=fingerprint;requestKey=uuid();}
 const response=await request(base,{...body,idempotency_key:requestKey});selected=await response.json();notice('MoU ready to send · Version '+selected.version+'. Nothing sent.');
 await refreshHistory();window.parent.dispatchEvent(new CustomEvent('jobmitra-mou-update',{detail:{jobId}}));return selected;
}
async function finalize(){const item=await save();if(item)await attach(item);}
async function download(){const item=await save();if(!item)return;const a=document.createElement('a');a.href=base+'/'+item.id+'/pdf?download=true';a.download=item.filename;a.click();}
async function run(fn){if(busy)return;busy=true;$('mou-form').inert=true;try{await fn();}catch(error){notice(error.message);}finally{busy=false;$('mou-form').inert=false;}}
$('mou-form').addEventListener('submit',event=>{event.preventDefault();void run(finalize);});
for(const key of keys)$(key).addEventListener('input',invalidate);
$('preview-pdf').addEventListener('click',()=>void run(draftPDF));$('download-pdf').addEventListener('click',()=>void run(download));
window.addEventListener('pagehide',()=>{clearTimeout(timer);++epoch;if(previewUrl)URL.revokeObjectURL(previewUrl);});
void run(async()=>{context=await(await request(base+'/context')).json();$('candidate_name').value=context.candidate_name;$('mou_date').value=context.today;await refreshHistory();await livePreview();});
