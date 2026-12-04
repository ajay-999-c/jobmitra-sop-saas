import {sha256} from './crypto.mjs';
export const OFFER_LIMIT=5*1024*1024;
export function offerLetterContent(data,{get,escapeHtml}){
 const name=escapeHtml(get('candidateName')),role=escapeHtml(get('jobPosition')),company=escapeHtml(get('companyName'));
 return {subject:'Offer Letter | '+get('jobPosition')+' | '+get('companyName')+' | Jobmitra',eyebrow:'OFFER LETTER',title:'Congratulations on Your Selection',sub:'Please find your offer letter attached for review.',greeting:`Dear <strong>${name}</strong>,`,intro:`Congratulations on your selection for the <strong>${role}</strong> position at <strong>${company}</strong>.`,statusLabel:'OFFER DETAILS',details:[{label:'Position',value:role},{label:'Company',value:company}],body:'Please find the attached offer letter outlining the terms of your employment. Kindly review the document and confirm your acceptance as applicable.',next:'Should you have any questions regarding the offer, please contact the Jobmitra team.',readinessHtml:''};
}
export function offerFileError(file){
 if(!file)return 'Attach an offer letter before sending.';
 if(!file.size||file.size>OFFER_LIMIT)return 'Choose a PDF or DOCX up to 5 MB.';
 if(!/\.(pdf|docx)$/i.test(file.name)||/[\x00-\x1f\x7f/\\:<>"|?*]/.test(file.name)||file.name.length>200)return 'Choose a PDF or DOCX with a plain filename.';
 return '';
}
export function installOfferLetterControls(doc,context){
 const select=doc.getElementById('candidateStatus'),option=doc.createElement('option');option.value='offer_letter';option.textContent='Offer Letter · Attachment required';select.querySelector('option[value="offer_received"]').before(option);
 if(context?.offerDocument){
  const item=context.offerDocument,box=doc.createElement('section');box.className='draft-recipients';box.id='offerAttachmentSection';const refresh=()=>{box.hidden=select.value!=='offer_letter';box.textContent='Attached saved PDF: '+item.filename+' · '+item.size.toLocaleString()+' bytes · Version '+item.version;};doc.querySelector('.preview-top').after(box);select.addEventListener('change',refresh);doc.defaultView.JobmitraOfferDocument=()=>select.value==='offer_letter'?item.id:null;doc.defaultView.JobmitraOfferAttachmentError=()=>'';refresh();return {refresh};
 }
 const box=doc.createElement('section');box.id='offerAttachmentSection';box.className='draft-recipients';box.hidden=true;
 box.innerHTML='<label for="offerLetterFile"><strong>Offer Letter attachment</strong> · PDF / DOCX · up to 5 MB</label><input id="offerLetterFile" type="file" accept=".pdf,.docx"><p id="offerAttachmentStatus" role="status">Select the authoritative offer document before sending.</p><button id="removeOfferAttachment" type="button" class="secondary-btn compact-btn" hidden>Remove attachment</button><p>Copy Email copies text only. Attach the document separately when sending manually.</p>';
 doc.querySelector('.preview-top').after(box);
 const input=doc.getElementById('offerLetterFile'),status=doc.getElementById('offerAttachmentStatus'),remove=doc.getElementById('removeOfferAttachment');let attachment=null,reading=false,epoch=0;
 const notify=()=>doc.dispatchEvent(new Event('jobmitra-attachment-change'));
 const clear=()=>{epoch++;attachment=null;reading=false;input.value='';delete input.dataset.attachmentHash;remove.hidden=true;status.textContent='Select the authoritative offer document before sending.';notify();};
 input.addEventListener('change',async()=>{
  const ticket=++epoch,file=input.files?.[0];attachment=null;delete input.dataset.attachmentHash;remove.hidden=!file;const error=offerFileError(file);if(error){reading=false;status.textContent=error;notify();return;}
  reading=true;status.textContent='Reading selected document…';notify();
  try{const buffer=await file.arrayBuffer(),bytes=new Uint8Array(buffer);let binary='';for(let i=0;i<bytes.length;i+=32768)binary+=String.fromCharCode(...bytes.subarray(i,i+32768));const hash=await sha256(buffer);if(ticket!==epoch)return;
   if(!context?.candidateId||!context?.jobId)throw Error('Open Offer Letter from the selected candidate’s JD.');
   attachment={candidate_id:Number(context.candidateId),job_id:Number(context.jobId),filename:file.name,file_base64:btoa(binary)};input.dataset.attachmentHash=hash;status.textContent=file.name+' · '+file.size.toLocaleString()+' bytes · selected; validated during send review.';
  }catch(error){if(ticket===epoch)status.textContent=error.message||'Document could not be read.';}finally{if(ticket===epoch){reading=false;notify();}}
 });
 remove.addEventListener('click',clear);
 const refresh=()=>{box.hidden=select.value!=='offer_letter';};select.addEventListener('change',refresh);
 doc.defaultView.JobmitraOfferAttachment=()=>select.value==='offer_letter'?attachment:null;
 doc.defaultView.JobmitraOfferAttachmentError=()=>select.value==='offer_letter'?(reading?'Wait for the document to finish loading.':attachment?'':'Attach a valid offer letter before sending.'):'';
 doc.defaultView.JobmitraOfferSetLocked=value=>{input.disabled=remove.disabled=value;};
 return {refresh};
}
