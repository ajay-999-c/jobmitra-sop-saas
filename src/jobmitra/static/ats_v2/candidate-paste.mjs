import {submitCreation,nativeFieldErrors,clearFormErrors} from './creation-forms.mjs';

// Draft state is memory-only. Only the explicit form submission writes a record.
export function mountCandidatePaste({host,native,bridge,fields,values}){
 host.className='candidate-paste';
 host.innerHTML=`<style>
 .candidate-paste{min-width:0}.candidate-paste-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;height:clamp(540px,70dvh,900px)}
 .paste-panel{display:flex;flex-direction:column;min-width:0;min-height:0;border:1px solid #e1e6ee;border-radius:12px;background:#fff;overflow:hidden}.paste-panel>header{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:14px 16px;border-bottom:1px solid #e5e9f0}.paste-panel h2{font-size:16px;margin:0}.paste-input{display:flex;flex-direction:column;flex:1;min-height:0;padding:14px 16px;gap:10px}.paste-input label{font-size:12px;font-weight:600}.paste-input textarea.control{flex:1;min-height:240px;resize:none;line-height:1.6;white-space:pre-wrap}.paste-toolbar{display:flex;align-items:center;gap:10px}.paste-toolbar select{min-width:0;flex:1}.paste-status{min-height:18px;color:#68778d;font-size:12px;margin:0}.candidate-paste .candidate-complete{width:100%!important;max-height:none;min-height:0;flex:1;margin:0;border:0;border-radius:0;box-shadow:none}.candidate-paste .edit-body{flex:1;min-height:0;overflow:auto;padding:14px}.candidate-paste .candidate-edit-grid{gap:10px}.candidate-paste .field label{display:flex;gap:7px;align-items:center;flex-wrap:wrap}.paste-extracted{font-size:10px;font-weight:500;color:#337762}.paste-edited{color:#7b6c50}.candidate-paste .candidate-complete footer{padding:12px 14px;border-top:1px solid #e5e9f0}.paste-contact-options{font-size:12px;padding:0 14px;max-height:120px;overflow:auto}.paste-contact-options:empty{display:none}.paste-contact-options button{margin:4px}.paste-matches{font-size:12px;margin:0}.paste-matches:empty{display:none}.paste-saved{font-size:12px;color:#337762;margin:0 0 8px}.candidate-paste .candidate-complete details{padding:10px}.candidate-paste .candidate-complete textarea{min-height:65px}
 @media(max-width:900px){.candidate-paste-grid{grid-template-columns:minmax(0,1fr);height:auto}.paste-input textarea.control{min-height:280px}.candidate-paste .edit-body{max-height:none}.paste-panel{overflow:visible}.candidate-paste .candidate-complete footer{position:static}}
 </style><div class="candidate-paste-grid"><section class="paste-panel" aria-labelledby="pasteInfoTitle"><header><h2 id="pasteInfoTitle">Paste Information</h2><button type="button" class="btn outline" data-paste-clear>Clear</button></header><div class="paste-input"><div class="paste-toolbar"><label for="pasteFormat">Format</label><select id="pasteFormat" class="control"><option value="AUTO">Auto detect</option><option value="RESUME_HEADER">Resume Header</option><option value="FOUNDIT">Foundit</option><option value="NAUKRI">Naukri</option></select></div><label for="candidatePasteText">Candidate information</label><textarea id="candidatePasteText" class="control" maxlength="50000" spellcheck="false" placeholder="Paste resume header, Foundit or Naukri information"></textarea><p class="paste-status" role="status" aria-live="polite"></p></div></section><section class="paste-panel" aria-labelledby="pasteDetailsTitle"><header><h2 id="pasteDetailsTitle">Candidate Details</h2></header><div class="paste-contact-options"></div><div data-paste-review></div></section></div>`;
 const $=s=>host.querySelector(s),raw=$('#candidatePasteText'),format=$('#pasteFormat'),status=$('.paste-status'),review=$('[data-paste-review]'),options=$('.paste-contact-options'),clear=$('[data-paste-clear]');
 review.style.cssText='display:flex;flex:1;min-height:0';
 let form,body,save,matches,result=null,parsedText='',dirty=new Set(),sequence=0,timer,saving=false,saved=false;
 const empty={candidate:{source:'OTHER'},extra:{}};
 function badge(control,edited=false){
  const label=body.querySelector(`label[for="${control.id}"]`);if(!label)return;
  label.querySelector('.paste-extracted')?.remove();
  if(!edited&&!control.value)return;
  const mark=document.createElement('small');mark.className='paste-extracted'+(edited?' paste-edited':'');mark.setAttribute('aria-hidden','true');mark.textContent=edited?'Edited':'✓ Extracted';label.append(mark);
 }
 function build(){
  form=document.createElement('form');form.id='candidatePasteForm';form.noValidate=true;form.className='candidate-complete';body=document.createElement('div');body.className='edit-body';form.append(body);fields(body,empty,true);
  body.querySelector('#core_source').disabled=false;
  for(const option of body.querySelector('#core_source').options)option.textContent=option.value.replaceAll('_',' ');
  for(const [id,label]of [['core_full_name','Candidate Name'],['core_phone','Mobile Number'],['core_email','Email Address']])body.querySelector(`label[for="${id}"]`).textContent=label;
  const footer=document.createElement('footer');footer.innerHTML='<div class="paste-matches"></div><p class="paste-saved" role="status"></p><details><summary>Separate person with matching contact details</summary><label>Separate-person justification<textarea class="control" name="separate_person_reason" maxlength="2000"></textarea></label></details><button type="submit" class="btn primary">Save Candidate</button>';form.append(footer);review.replaceChildren(form);matches=footer.querySelector('.paste-matches');save=footer.querySelector('button[type="submit"]');save.disabled=true;
  body.addEventListener('input',markEdited);body.addEventListener('change',markEdited);
  body.addEventListener('click',e=>{const add=e.target.closest('[data-add-row]'),rows=e.target.closest('[data-rows]');if(add)dirty.add('extra_'+add.dataset.addRow);if(rows&&e.target.closest('button'))dirty.add('extra_'+rows.dataset.rows);},true);
  form.onsubmit=submit;
 }
 function markEdited(e){
  const control=e.target;if(!control.id)return;const rows=control.closest('[data-rows]');dirty.add(rows?'extra_'+rows.dataset.rows:control.id);badge(control,true);
  if(['core_experience_years','extra_experience_months'].includes(control.id)){dirty.add('core_experience_years');dirty.add('extra_experience_months');}
 }
 function showMatches(list){
  matches.replaceChildren();
  for(const match of list||[]){const line=document.createElement('p');line.textContent='Possible duplicate: '+match.full_name+' · ';const open=document.createElement('button');open.type='button';open.className='btn tiny outline';open.textContent='View existing candidate';open.onclick=()=>bridge.profile(String(match.id),'overview');line.append(open);matches.append(line);}
 }
 function apply(preview){
  const incoming=document.createElement('div');fields(incoming,preview,true);
  for(const control of body.querySelectorAll('[id^="core_"],[id^="extra_"]')){
   if(dirty.has(control.id))continue;
   control.value=incoming.querySelector('#'+control.id)?.value??'';
   badge(control, false);
  }
  for(const rows of body.querySelectorAll('[data-rows]'))if(!dirty.has('extra_'+rows.dataset.rows))rows.replaceChildren(...incoming.querySelector(`[data-rows="${rows.dataset.rows}"]`).children);
  for(const rows of body.querySelectorAll('[data-rows]'))if(!dirty.has('extra_'+rows.dataset.rows))for(const control of rows.querySelectorAll('input,textarea,select'))badge(control);
  // Missing values are cleared only in fields the employee has not edited.
  options.replaceChildren();
  for(const [key,list]of Object.entries(preview.contact_options||{})){
   const line=document.createElement('p');line.textContent='Multiple '+(key==='phone'?'mobile numbers':'email addresses')+' — choose one:';
   for(const value of list){const choose=document.createElement('button');choose.type='button';choose.className='btn tiny outline';choose.textContent=value;choose.onclick=()=>{const control=body.querySelector('#core_'+key);control.value=value;dirty.add(control.id);badge(control,true);};line.append(choose);}options.append(line);
  }
  showMatches(preview.possible_matches);
 }
 function schedule(delay=120){
  if(saving||saved)return;clearTimeout(timer);const token=++sequence;result=null;save.disabled=true;
  if(!raw.value.trim()){apply(empty);status.textContent='';return;}
  status.textContent='Updating details…';
  timer=setTimeout(async()=>{
   const text=raw.value;
   try{
    const preview=await native.api('/api/v12/approved/foundit/preview',{raw:text,paste_format:format.value},'POST',{});
    if(token!==sequence||saving||saved)return;
    result=preview;parsedText=text;apply(preview);save.disabled=false;status.textContent=Object.keys(preview.contact_options||{}).length?'Choose a contact or enter the confirmed value.':'Details updated';
   }catch(error){if(token===sequence){status.textContent=error.userFacing?error.message:'Preview unavailable. Your text and edits are preserved.';}}
  },delay);
 }
 async function submit(event){
  event.preventDefault();if(saving||saved||!result||parsedText!==raw.value)return;
  const preview=result,text=parsedText;
  const outcome=await submitCreation(form,'candidate',async submission=>{
   const errors=nativeFieldErrors(form);
   for(const prefix of ['current','expected'])if(form.elements[prefix+'_salary_inr'].value!==''&&!form.elements[prefix+'_salary_period'].value)errors.push({field:prefix+'_salary_period',message:'Please select the '+prefix+' salary period.'});
   if(!submission.validate(errors))return;
   saving=true;raw.disabled=format.disabled=clear.disabled=true;body.inert=true;
   try{
    const reviewed=values(body);for(const key of Object.keys(reviewed.candidate))if(reviewed.candidate[key]===null)delete reviewed.candidate[key];
    const payload={...reviewed,raw_text:text,paste_format:preview.paste_format,source_digest:preview.source_digest,confirmed:true,separate_person_reason:form.elements.separate_person_reason.value,actor_name:await native.authorize()};
    payload.idempotency_key=native.key(form,'foundit:'+JSON.stringify(payload));
    const registered=await submission.request(native,'/api/v12/approved/foundit/candidates',payload);
    saved=true;form.querySelector('.paste-saved').textContent='Candidate saved. ';
    const open=document.createElement('button');open.type='button';open.className='btn tiny outline';open.textContent='View candidate';open.onclick=()=>bridge.profile(String(registered.candidate.id),'overview');form.querySelector('.paste-saved').append(open);status.textContent='Original text and reviewed details saved.';
    try{await native.refresh();}catch{status.textContent='Candidate saved. Refresh records before registering again.';}
   }finally{saving=false;raw.disabled=format.disabled=clear.disabled=false;body.inert=false;}
  },error=>{if(error.matches?.length)showMatches(error.matches);});
  save.disabled=saved||!result;return outcome;
 }
 raw.addEventListener('input',e=>schedule(e.inputType==='insertFromPaste'?0:120));format.addEventListener('change',()=>schedule(0));
 clear.onclick=()=>{if(saving)return;clearTimeout(timer);++sequence;dirty=new Set();result=null;parsedText='';saved=false;raw.value='';status.textContent='';options.replaceChildren();clearFormErrors(form);build();raw.focus();};
 build();
 return {get pending(){return !result;}};
}
