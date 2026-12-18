import {installCandidateIdentity} from './candidate-identity.mjs';
import {submitCreation,nativeFieldErrors} from './creation-forms.mjs';
export function yearsToMonths(value){
 if(String(value).trim()==='')return null;
 const years=Number(value);if(!Number.isFinite(years)||years<0||years>100)throw Error('Enter experience between 0 and 100 years.');
 return Math.round(years*12);
}
export function uniqueSkills(values){const entries=new Map();for(const raw of values){const s=raw.trim(),key=s.toLocaleLowerCase('en-IN');if(s&&!entries.has(key))entries.set(key,s);}return [...entries.values()];}
// Each completed step is retained in memory; server receipts protect uncertain retries.
export async function finishRegistration(state,steps){
 if(!state.id)state.id=String(await steps.register());
 if(!state.uploaded){await steps.upload(state.id);state.uploaded=true;}
 if(!state.attached){await steps.attach(state.id);state.attached=true;}
 await steps.finish(state.id);return state.id;
}
export function installCandidateRegistration(native,{root:defaultRoot,fields,values,saved,profile}){
 let root=defaultRoot,host=root.getElementById('modalHost'),onClose=null,onComplete=null;let form,body,identity,opener,job=null,preview=null,previewText='',dirty,sequence=0,timer,busy=false,progress,uploadFile,reviewed;
 const defaults=()=>({candidate:{source:'OTHER',availability:'TO_CONFIRM',current_salary_period:'MONTHLY',expected_salary_period:'MONTHLY',current_salary_basis:'CTC',expected_salary_basis:'CTC'},extra:{}});
 const style=document.createElement('style');style.textContent=`
 .registration-backdrop *{box-sizing:border-box}.registration .btn{display:inline-flex;align-items:center;justify-content:center;gap:5px;border:1px solid #dce3ed;border-radius:8px;background:white;color:#4d5e75;font:700 12px/1.3 Inter,"Segoe UI",Arial,sans-serif;min-height:38px;padding:8px 12px;cursor:pointer}.registration .btn.primary{background:#d51e29;border-color:#d51e29;color:white}.registration .btn.tiny{min-height:28px;padding:5px 8px;font-size:11px}.registration .btn.square{width:36px;padding:6px}.registration .btn:disabled{cursor:default;opacity:.6}.registration .control:focus-visible,.registration button:focus-visible,.registration summary:focus-visible{outline:2px solid #d51e29;outline-offset:2px}
 .modal-backdrop.registration-backdrop{position:fixed;inset:0;z-index:2000;display:flex;padding:14px;background:#1c283f66;align-items:center!important;justify-content:center;overflow:hidden!important}.registration.modal{background:#fff;border:1px solid #e3e8f0;border-radius:14px;box-shadow:0 20px 70px #1c283f33;color:#203046;font:14px/1.45 Inter,"Segoe UI",Arial,sans-serif;width:min(1160px,calc(100vw - 28px));max-width:1160px;max-height:85vh!important;max-height:85dvh!important;display:flex;flex-direction:column;overflow:hidden!important;margin:auto!important;padding:0}.registration .reg-head{height:auto;min-height:0;position:static;display:flex;align-items:center;justify-content:space-between;padding:10px 14px;flex-shrink:0}.registration .reg-head h2{font-size:19px;line-height:1.3;padding:0;margin:0;border:0}.registration .reg-context{font-size:12px;color:#68778d;margin:4px 0 0}.registration .reg-body{display:grid;grid-template-columns:minmax(0,35fr) minmax(0,65fr);gap:0;padding:0;overflow:hidden;min-height:0}.registration .paste-panel{display:flex;flex-direction:column;min-height:0;min-width:0;padding:12px;border-right:1px solid #e3e8f0;background:#fafbfd;gap:9px}.registration .paste-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;font-weight:700;font-size:13px}.registration .paste-panel textarea{flex:1;min-height:200px;height:auto;resize:none;line-height:1.5;white-space:pre-wrap}.registration .paste-panel label{font-size:12px}.registration .paste-status{font-size:11px;color:#68778d;margin:0;min-height:15px}.registration .registration-review{overflow-y:auto;overscroll-behavior:contain;min-width:0;min-height:0;padding:12px}.registration .registration-primary{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px 12px}.registration .field{display:flex;flex-direction:column;gap:4px;min-width:0;margin:0}.registration .field label{font-size:12px}.registration .control{width:100%;border:1px solid #dce3ed;border-radius:8px;background:white;color:inherit;min-height:38px;height:38px;padding:7px 9px;font-size:13px}.registration textarea.control{height:60px;min-height:60px;resize:vertical}.registration .paste-panel textarea.control{height:auto;resize:none;min-height:240px}.registration .salary-pair{display:grid;grid-template-columns:minmax(0,1fr) 105px;gap:7px}.registration .reg-help{font-size:10px;color:#68778d;margin:0}.registration .reg-footer{padding:10px 14px;display:flex;justify-content:flex-end;flex-wrap:wrap;gap:8px;flex-shrink:0;border-top:1px solid #e3e8f0;background:white}.registration .reg-footer [role=status]{flex:1;align-self:center;min-width:0;font-size:12px;color:#68778d}.registration .registration-optional{border:1px solid #e3e8f0;border-radius:8px;padding:9px;margin-top:10px}.registration summary{font-weight:650;cursor:pointer}.registration .registration-optional>div{display:grid;gap:10px;margin-top:9px}.registration .registration-optional details{border:1px solid #e3e8f0;border-radius:7px;padding:8px}.registration .candidate-edit-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.registration .candidate-structure{border:1px solid #e3e8ef;border-radius:8px;padding:12px;margin-bottom:10px}.registration .resume-upload{display:flex;flex-wrap:wrap;align-items:center;gap:7px;margin-top:10px;padding:0;border:0;background:none}.registration .resume-upload label{font-size:12px}.registration .resume-upload input{flex:1;min-width:0;padding:5px;height:38px}.registration .skill-tags{display:flex;flex-wrap:wrap;gap:5px;margin-bottom:6px}.registration .skill-tag{background:#fff1f2;border:1px solid #f1cbd0;border-radius:6px;padding:3px 6px;display:inline-flex;gap:6px;align-items:center;font-size:12px}.registration .skill-tag button{border:0;background:none;color:#b31624;cursor:pointer;padding:0 2px}.candidate-identity:not(:empty){padding:9px;border:1px solid #e9c9ce;border-radius:8px;color:#92313f;font-size:12px;overflow-wrap:anywhere;margin-top:10px}.candidate-identity>div{display:flex;flex-wrap:wrap;gap:7px;align-items:center;margin-top:6px}.registration .paste-contacts{font-size:12px}.registration .paste-contacts button{margin:3px}.registration .paste-extracted{font-size:10px;font-weight:500;color:#337762;margin-left:5px}.registration .paste-edited{color:#7b6c50}
 @media(max-width:780px){.registration .reg-body{display:block;overflow-y:auto;overscroll-behavior:contain}.registration .paste-panel{border-right:0;border-bottom:1px solid #e3e8f0}.registration .paste-panel textarea.control{height:180px;min-height:180px;flex:none}.registration .registration-review{overflow:visible}.registration .reg-footer [role=status]{flex-basis:100%}}@media(max-width:520px){.registration .registration-primary,.registration .candidate-edit-grid{grid-template-columns:1fr}.registration .resume-upload input{flex-basis:100%}}
 `;root.append(style);
 const $=s=>form.querySelector(s);
 function close(force=false){if(!force&&(busy||form?.getAttribute('aria-busy')==='true'))return;clearTimeout(timer);++sequence;identity?.dispose();host.replaceChildren();opener?.focus?.({preventScroll:true});const closed=onClose;onClose=null;closed?.();}
 function badge(control,edited=false){const label=body.querySelector(`label[for="${control.id}"]`);if(!label)return;label.querySelector('.paste-extracted')?.remove();if(!control.value)return;const span=document.createElement('small');span.className='paste-extracted'+(edited?' paste-edited':'');span.textContent=edited?'Edited':'✓ Extracted';label.append(span);}
 function skills(){return uniqueSkills($('#core_skills').value.split(/[,\n]+/));}
 function renderSkills(){const tags=$('.skill-tags');tags.replaceChildren();for(const value of skills()){const tag=document.createElement('span');tag.className='skill-tag';tag.append(document.createTextNode(value));const remove=document.createElement('button');remove.type='button';remove.textContent='×';remove.setAttribute('aria-label','Remove '+value);remove.onclick=()=>{setSkills(skills().filter(s=>s!==value));dirty.add('core_skills');};tag.append(remove);tags.append(tag);}}
 function setSkills(list){$('#core_skills').value=uniqueSkills(list).join('\n');renderSkills();}
 function addSkills(){const input=$('#regSkill');if(input.value.trim()){setSkills([...skills(),...input.value.split(/[,\n]+/)]);dirty.add('core_skills');input.value='';}}
 function syncMode(){const pasted=$('#candidatePasteText').value.trim()!=='';$('#core_phone').required=!pasted;body.querySelector('label[for=core_phone]').firstChild.textContent=pasted?'Mobile Number':'Mobile Number *';for(const prefix of ['current','expected'])$('#core_'+prefix+'_salary_inr').step=pasted?'any':'1';}
 function buildReview(){
  const generated=document.createElement('div');fields(generated,defaults(),false);body=$('.registration-review');
  const primary=document.createElement('div');primary.className='registration-primary';body.append(primary);
  const move=id=>{const control=generated.querySelector('#'+id),field=control.closest('.field');primary.append(field);return control;};
  for(const [id,label]of [['core_full_name','Full Name *'],['core_phone','Mobile Number *'],['core_email','Email (optional)'],['core_job_title','Current / Last Job'],['core_experience_years','Total Experience (Years)']]){const control=move(id);control.closest('.field').querySelector('label').textContent=label;}
  $('#core_full_name').maxLength=300;$('#core_phone').maxLength=40;$('#core_phone').inputMode='tel';$('#core_phone').required=true;$('#core_experience_years').max=100;$('#core_experience_years').placeholder='e.g. 2.5';
  for(const [prefix,label]of [['current','Current'],['expected','Expected']]){const amount=move('core_'+prefix+'_salary_inr'),period=generated.querySelector('#core_'+prefix+'_salary_period');const field=amount.closest('.field');field.querySelector('label').textContent=label+' CTC (₹)';const pair=document.createElement('div');pair.className='salary-pair';field.append(pair);pair.append(amount);period.closest('.field').remove();period.setAttribute('aria-label',label+' CTC salary period');for(const option of period.options)option.textContent=({MONTHLY:'Monthly',ANNUAL:'Annual','':'Unknown'})[option.value];pair.append(period);}
  for(const [id,label]of [['extra_notice_period_text','Notice Period'],['core_current_city','Current Location'],['core_source','Candidate Source']]){const control=move(id);control.closest('.field').querySelector('label').textContent=label;if(id==='extra_notice_period_text'){control.rows=1;control.style.cssText='height:38px;min-height:38px';}}
  for(const option of $('#core_source').options)option.textContent=native.snapshot.candidate_sources?.find(s=>s.value===option.value)?.label||option.textContent;
  for(const label of ['Referral','LinkedIn','Direct call'])$('#core_source').add(new Option(label,'OTHER:'+label));
  const optional=document.createElement('details');optional.className='registration-optional';optional.innerHTML='<summary>Optional Details</summary><div></div>';body.append(optional);const content=optional.querySelector('div'),skillField=generated.querySelector('#core_skills').closest('.field');content.append(skillField);$('#core_skills').hidden=true;
  const widget=document.createElement('div');widget.innerHTML='<div class="skill-tags" aria-label="Selected skills"></div><div style="display:flex;gap:7px"><input id="regSkill" class="control" list="regSkillSuggestions" maxlength="1000" placeholder="Add a skill" aria-label="Add a skill"><button type="button" class="btn outline" data-add-skill>Add</button></div><datalist id="regSkillSuggestions"></datalist>';skillField.append(widget);
  for(const value of uniqueSkills([...(native.skillSuggestions||[]),...native.people.flatMap(c=>c.skills||[])]).sort((a,b)=>a.localeCompare(b))){const option=document.createElement('option');option.value=value;$('#regSkillSuggestions').append(option);}
  const purpose=generated.querySelector('#extra_registration_purpose').closest('.field');content.append(purpose);for(const d of generated.querySelectorAll('details'))d.open=false;content.append(generated);
  $('#noticeVerified').parentElement.hidden=true; // New registration, not an approval of an existing profile.
  const hint=document.createElement('small');hint.className='reg-help';hint.id='regExperienceHelp';$('#core_experience_years').after(hint);
  function experience(fromMonths=false){const months=fromMonths?($('#extra_experience_months').value===''?null:Number($('#extra_experience_months').value)):yearsToMonths($('#core_experience_years').value);$('#extra_experience_months').value=months??'';if(fromMonths)$('#core_experience_years').value=months===null?'':String(months/12);hint.textContent=months===null?'':`Saved as ${months} whole months`;dirty.add('core_experience_years');dirty.add('extra_experience_months');}
  $('#core_experience_years').oninput=()=>{try{experience();}catch{hint.textContent='Enter 0–100 years.';}};$('#extra_experience_months').oninput=()=>experience(true);
  $('[data-add-skill]').onclick=addSkills;$('#regSkill').onkeydown=e=>{if(e.key==='Enter'||e.key===','){e.preventDefault();addSkills();}};
  body.addEventListener('input',mark);body.addEventListener('change',mark);body.addEventListener('click',e=>{const add=e.target.closest('[data-add-row]'),rows=e.target.closest('[data-rows]');if(add)dirty.add('extra_'+add.dataset.addRow);if(rows&&e.target.closest('button'))dirty.add('extra_'+rows.dataset.rows);},true);
 }
 function mark(e){const control=e.target,rows=control.closest('[data-rows]');if(!control.id||(!rows&&!/^(core_|extra_)/.test(control.id)))return;dirty.add(rows?'extra_'+rows.dataset.rows:control.id);if(preview)badge(control,true);}
 function apply(data){
  const incoming=document.createElement('div'),state={candidate:{...defaults().candidate,...data.candidate},extra:data.extra||{}};
  for(const prefix of ['current','expected'])state.candidate[prefix+'_salary_period']||='MONTHLY';fields(incoming,state,false);
  for(const control of body.querySelectorAll('[id^="core_"],[id^="extra_"]'))if(!dirty.has(control.id)){control.value=incoming.querySelector('#'+control.id)?.value??'';badge(control);}
  for(const rows of body.querySelectorAll('[data-rows]'))if(!dirty.has('extra_'+rows.dataset.rows))rows.replaceChildren(...incoming.querySelector(`[data-rows="${rows.dataset.rows}"]`).children);
  const months=yearsToMonths($('#core_experience_years').value);$('#regExperienceHelp').textContent=months===null?'':`Saved as ${months} whole months`;
  renderSkills();identity.changed();const options=$('.paste-contacts');options.replaceChildren();
  for(const [key,list]of Object.entries(data.contact_options||{})){const p=document.createElement('p');p.textContent='Choose '+(key==='phone'?'mobile number':'email')+': ';for(const value of list){const b=document.createElement('button');b.type='button';b.className='btn tiny outline';b.textContent=value;b.onclick=()=>{const control=$('#core_'+key);control.value=value;dirty.add(control.id);badge(control,true);identity.changed();};p.append(b);}options.append(p);}
 }
 function schedule(delay=180){
  if(busy||progress.id)return;clearTimeout(timer);const token=++sequence,raw=$('#candidatePasteText').value;preview=null;syncMode();
  if(!raw.trim()){apply(defaults());$('.paste-status').textContent='';return;}
  $('.paste-status').textContent='Updating details…';timer=setTimeout(async()=>{try{const result=await native.api('/api/v12/approved/foundit/preview',{raw,paste_format:$('#pasteFormat').value},'POST',{});if(token!==sequence||busy||progress.id)return;preview=result;previewText=raw;apply(result);$('.paste-status').textContent='Details updated';}catch(error){if(token===sequence)$('.paste-status').textContent=error.userFacing?error.message:'Preview unavailable. Text and edits are preserved.';}},delay);
 }
 function normalizedReview(){
  addSkills();const result=values(body),source=result.candidate.source||'OTHER';result.source_label=source.startsWith('OTHER:')?source.slice(6):source;result.candidate.source=source.startsWith('OTHER:')?'OTHER':source;
  const months=yearsToMonths($('#core_experience_years').value);result.extra.experience_months=months;result.candidate.experience_years=months===null?null:months/12;
  const notice=result.extra.notice_period_text||'';if(result.candidate.notice_days===null)result.candidate.notice_days=/^immediate$/i.test(notice)?0:/^\d+\s*days?$/i.test(notice)?Number(notice.match(/\d+/)[0]):null;
  for(const key of Object.keys(result.candidate))if(result.candidate[key]===null)delete result.candidate[key];return result;
 }
 async function submit(event){
  event.preventDefault();if(busy)return;
  return submitCreation(form,'candidate',async submission=>{
   if(!progress.id){
    const errors=nativeFieldErrors(form),raw=$('#candidatePasteText').value,revision=sequence;
    if(raw.trim()&&(!preview||raw!==previewText))errors.push({field:'raw_text',message:'Wait for the latest pasted details before saving.'});
    for(const prefix of ['current','expected'])if($('#core_'+prefix+'_salary_inr').value!==''&&!$('#core_'+prefix+'_salary_period').value)errors.push({field:prefix+'_salary_period',message:'Choose the salary period.'});
    if(!errors.length)errors.push(...await identity.errors());
    if(revision!==sequence||raw!==$('#candidatePasteText').value)errors.push({field:'raw_text',message:'Pasted text changed. Please review and save again.'});
    if(!submission.validate(errors))return;
    reviewed=normalizedReview();uploadFile=$('#regResume').files[0];
    if(uploadFile&&(!/\.(pdf|docx)$/i.test(uploadFile.name)||uploadFile.size>10*1024*1024))throw Object.assign(Error('Use PDF or DOCX up to 10 MB.'),{userFacing:true});
    reviewed.raw=raw;reviewed.preview=preview;
   }
   busy=true;$('.registration-inputs').inert=true;
   try{await finishRegistration(progress,{
    register:async()=>{
     const actor=await native.authorize();
     if(reviewed.raw.trim()){
      const payload={...(job?{registration_job_id:Number(job.id)}:{}),candidate:reviewed.candidate,extra:reviewed.extra,raw_text:reviewed.raw,paste_format:reviewed.preview.paste_format,source_digest:reviewed.preview.source_digest,confirmed:true,separate_person_reason:'',actor_name:actor};payload.idempotency_key=native.key(form,'paste:'+JSON.stringify(payload));
      const result=await submission.request(native,'/api/v12/approved/foundit/candidates',payload);return result.candidate.id;
     }
     const payload={...(job?{registration_job_id:Number(job.id)}:{}),candidate:reviewed.candidate,experience_months:reviewed.extra.experience_months,professional_extras:reviewed.extra,source_label:reviewed.source_label,notice_text:reviewed.extra.notice_period_text||'',registration_purpose:reviewed.extra.registration_purpose||null,filename:uploadFile?.name||null,file_base64:uploadFile?await native.base64(uploadFile):null};
     const result=await submission.request(native,'/api/v12/approved/registration',payload);progress.uploaded=true;return result.id;
    },
    upload:async id=>{if(uploadFile)await native.upload(id,uploadFile,form);},
    attach:async id=>{if(job)await submission.request(native,`/api/v12/approved/jobs/${job.id}/attach`,{candidate_id:Number(id)});},
    finish:async id=>{if(job){if(onComplete)await onComplete(id);else await native.refreshJD(job.id,{force:true});close(true);}else{await saved(id);close(true);}}
   });}finally{busy=false;if(form.isConnected)$('.registration-inputs').inert=!!progress.id;}
  },error=>{if(error.matches?.length)identity.show(error.matches);if(progress.id){$('.registration-progress').textContent='Candidate saved (ID '+progress.id+'). Retry to finish '+(job?'JD attachment and refresh.':'loading.');$('.reg-footer [type=submit]').textContent='Retry remaining steps';}});
 }
 async function attachExisting(id){
  if(busy)return;progress.id=String(id);progress.uploaded=true;$('.registration-progress').textContent='Using existing candidate '+id+'.';
  return submit({preventDefault(){}});
 }
 function open(context={}){
  if(busy||form?.getAttribute('aria-busy')==='true')return;close(true);root=context.root||defaultRoot;host=root.getElementById('modalHost');root.append(style);onClose=context.onClose||null;onComplete=context.onComplete||null;opener=root.activeElement;job=context.job?{id:String(context.job.id),title:context.job.title,company:context.job.company}:null;progress={id:null,uploaded:false,attached:false};preview=null;previewText='';dirty=new Set();reviewed=null;uploadFile=null;
  host.innerHTML='<div class="modal-backdrop registration-backdrop" role="presentation"><form class="modal registration" id="registrationForm" novalidate role="dialog" aria-modal="true" aria-labelledby="registerTitle"><header class="reg-head"><div><h2 id="registerTitle">Register Candidate</h2><p class="reg-context"></p></div><button type="button" class="btn square" data-close aria-label="Close registration">✕</button></header><div class="reg-body registration-inputs"><section class="paste-panel"><div class="paste-heading"><span>Paste Information</span><button type="button" class="btn outline" data-clear>Clear</button></div><label for="pasteFormat">Format (optional)</label><select id="pasteFormat" class="control"><option value="AUTO">Auto detect</option><option value="RESUME_HEADER">Resume Header</option><option value="FOUNDIT">Foundit</option><option value="NAUKRI">Naukri</option></select><label for="candidatePasteText">Candidate information</label><textarea id="candidatePasteText" name="raw_text" class="control" maxlength="50000" spellcheck="false"></textarea><p class="paste-status" role="status" aria-live="polite"></p><div class="paste-contacts"></div></section><section class="registration-review" aria-label="Candidate Details"></section></div><footer class="reg-footer"><span class="registration-progress" role="status" aria-live="polite"></span><button type="button" class="btn outline" data-cancel>Cancel</button><button type="submit" class="btn primary"></button></footer></form></div>';
  form=host.querySelector('form');$('.reg-context').textContent=job?job.title+' · '+job.company:'';$('.reg-context').hidden=!job;$('.reg-footer [type=submit]').textContent=job?'Save & Add to JD':'Save Candidate';
  buildReview();const duplicate=document.createElement('div');duplicate.className='candidate-identity';body.append(duplicate);
  const resume=document.createElement('div');resume.className='resume-upload';resume.innerHTML='<label for="regResume">Resume (optional)</label><input id="regResume" name="resume" class="control" type="file" accept=".pdf,.docx" aria-describedby="regResumeHelp"><span class="reg-help" id="regResumeHelp">PDF/DOCX · 10 MB</span>';body.append(resume);
  identity=installCandidateIdentity({native,form,phone:$('#core_phone'),email:$('#core_email'),host:duplicate,profile:id=>{if(job&&root!==defaultRoot){window.open('/workspace-v12/candidates?candidate_id='+encodeURIComponent(id),'_blank','noopener');}else{close();profile(id,'overview');}},attach:job?attachExisting:null});
  $('[data-close]').onclick=$('[data-cancel]').onclick=()=>close();$('[data-clear]').onclick=()=>{if(busy||progress.id)return;$('#candidatePasteText').value='';schedule(0);};$('#candidatePasteText').oninput=e=>schedule(e.inputType==='insertFromPaste'?0:180);$('#pasteFormat').onchange=()=>schedule(0);form.onsubmit=submit;
  form.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();close();}if(e.key==='Tab'){const list=[...form.querySelectorAll('button,input:not([hidden]),select,textarea:not([hidden]),summary')].filter(c=>!c.disabled&&c.getClientRects().length);if(e.shiftKey&&root.activeElement===list[0]){e.preventDefault();list.at(-1).focus();}else if(!e.shiftKey&&root.activeElement===list.at(-1)){e.preventDefault();list[0].focus();}}});
  syncMode();$('#core_full_name').focus();
 }
 return{open,close,submit,get identity(){return identity;}};
}
