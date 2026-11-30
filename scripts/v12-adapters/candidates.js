// Function replacements are compiled into the approved component's lexical scope.
function editCandidateProfile(c){return native.run(()=>native.candidateDesk.edit(c.id),toast);}
function money(c){if(!c.salary||c.salary.amount==null)return 'Not recorded';let value=String(c.salary.amount);if(/[eE]/.test(value))value=Number(value).toLocaleString('en-IN',{useGrouping:false,maximumFractionDigits:20});const [whole,fraction]=value.split('.'),head=whole.slice(0,-3),amount=whole.length>3?head.replace(/\B(?=(\d{2})+(?!\d))/g,',')+','+whole.slice(-3):whole;return '₹'+amount+(fraction?'.'+fraction:'')+' / '+(c.salary.period==='MONTHLY'?'month':c.salary.period==='ANNUAL'?'year':'period not recorded')+' ('+String(c.salary.basis||'UNKNOWN').replace('_','-').toLowerCase()+')';}
function save(){state.selectedCandidate=selectedCandidate;state.selectedJob=selectedJob;state.poolJob=poolJob;}
function demoCandidate(){return null;}
function stageName(key){return jdStageName(key,jobs.flatMap(j=>j.rounds||[]));}
function getJDPreviewState(){return native.jobs;}
function candidateJDHistoryRecords(id){return native.histories(id);}
function openDocumentDB(){throw Error('Documents are stored on the server, never in browser storage.');}
function clearLocalDocumentLibrary(){throw Error('Preserved server documents cannot be reset.');}
async function downloadCandidateDocument(id,cid){return native.run(async()=>{await native.authorize();if(String(id).startsWith('parsed:')){const data=await native.api(`/api/v12/approved/candidates/${cid}/parsed/${String(id).slice(7)}`);const blob=new Blob([data.original_json_text||JSON.stringify(data.payload,null,2)],{type:'application/json'});const url=URL.createObjectURL(blob),a=window.document.createElement('a');a.href=url;a.download='parsed-'+String(id).slice(7)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}else{window.open(`/api/ats-v2/candidates/${cid}/resumes/${id}/download`,'_blank','noopener');}},toast);}
async function search(reset=true){return native.candidateDirectory?.load(reset);}
function setTab(next,load=true){
 if(['foundit','naukri'].includes(next))next='paste';
 if(!['dashboard','candidates','paste','pool','resumes'].includes(next))next='candidates';
 tab=next;
 jobs.splice(0,jobs.length,...structuredClone(native.jobs));state.pools=native.pools();
 $$('.tab[data-tab]').forEach(el=>{el.classList.toggle('active',el.dataset.tab===next);el.setAttribute('aria-selected',String(el.dataset.tab===next));});
 for(const id of ['poolView','dashboardView','candidatesView','resumesView','todayView','visitsView','requestsView','reservedView'])$('#'+id).classList.add('hidden');
 const panels={dashboard:'dashboardView',candidates:'candidatesView',pool:'poolView',resumes:'resumesView',paste:'reservedView'};
 $('#'+panels[next]).classList.remove('hidden');
 $('#currentCrumb').textContent={dashboard:'Candidate Dashboard',candidates:'Candidates',paste:'Candidate Paste',pool:'JD Pools',resumes:'Resumes'}[next];
 $('#pageSubtitle').textContent={dashboard:'Candidate readiness, new registrations and JD participation.',candidates:'Find, review and manage candidate profiles.',paste:'Paste and review candidate information.',pool:'Candidate participation within each JD.',resumes:'Candidate document history.'}[next];
 let result;
 if(next==='candidates'){closeCandidateHistory(false);if(load)result=search(false);}else native.candidateDirectory?.suspend();
 if(next==='dashboard')result=renderDashboard();
 if(next==='pool')renderPool();if(next==='resumes')renderResumes();
 native.candidateDesk?.section(next);window.scrollTo({top:0,behavior:'smooth'});return result;
}
function closeCandidateHistory(refresh=true){
 activeProfileCandidate=null;$('#candidateProfileScreen').classList.add('hidden');$('#candidateProfileScreen').innerHTML='';$('#candidateTable').classList.remove('hidden');
 if(refresh&&tab==='candidates')return search(false);
}
function showCandidateHistory(id,section='history'){
 closeDetail();setTab('candidates',false);native.candidateDirectory?.suspend();showFullProfilePanel(String(id),section);
}
function resetFilters(load=true){
 for(const id of ['query','location','expMin','expMax','minSalary','maxSalary','notice','availability'])$('#'+id).value='';
 $('#salaryPeriod').value='MONTHLY';$('#salaryBasis').value='ANY';
 for(const id of ['unknownExp','unknownSalary','unknownNotice'])$('#'+id).checked=true;
 matchMode='any';$$('[data-match]').forEach(b=>b.classList.toggle('active',b.dataset.match==='any'));
 native.candidateDirectory?.reset();if(load)return search();
}
async function attachOriginalResume(e,id){e.preventDefault();return native.run(async()=>{const form=e.currentTarget,file=$('#profileResumeFile').files[0];await validateOriginalDocument(file);await native.upload(id,file,form);await native.refresh();showFullProfilePanel(id,'resumes');renderResumes();toast('Original resume version saved to the server.');},toast);}
async function applyParsedJSON(id){return native.run(async()=>{const review=pendingParsedPreview,c=candidate(id);if(!review||!c)throw Error('Preview the parsed JSON first.');if(review.nameMismatch&&!$('#confirmParsedIdentity')?.checked)throw Error('Confirm candidate identity first.');const selected=$$('[data-parsed-apply]:checked').map(x=>x.dataset.parsedApply);if(!selected.length)throw Error('Select at least one field to apply.');const map={title:'job_title',summary:'professional_summary',employer:'current_employer',education:'qualification',location:'current_city',skills:'skills'},changes={},extras={},approved=[];for(const key of selected){if(key.startsWith('extra:')){extras[key.slice(6)]=review.parsed.extraProfile[key.slice(6)];approved.push(key);}else{const field=map[key];if(!field)throw Error('Unsupported field '+key);changes[field]=key==='skills'?[...new Map([...(c.skills||[]),...(review.parsed.skills||[])].map(x=>[x.toLowerCase(),x])).values()]:review.parsed[key];approved.push(field);}}const source=native.snapshot.resumes.find(r=>r.candidate_id===Number(id)&&r.resume_kind==='ORIGINAL'&&r.is_current);if(!source)throw Error('Upload and review the current original resume before applying JSON.');const button=$('#confirmParsedApply');await native.api(`/api/v12/approved/candidates/${id}/parsed`,{idempotency_key:native.key(button),actor_name:await native.authorize(),source_resume_id:source.id,raw_json:review.raw,filename:review.name,approved,changes,professional_extras:extras,identity_confirmed:!review.nameMismatch||!!$('#confirmParsedIdentity')?.checked},'POST',button);pendingParsedPreview=null;await native.refresh();showFullProfilePanel(id,'parsed');await search(false);toast('Reviewed JSON version saved; only approved professional fields changed.');},toast);}
function showRegistration(){return native.candidateRegistration.open();}
async function saveRegistration(e){
 e.preventDefault();const form=e.currentTarget;
 return submitCreation(form,'candidate',async submission=>{
  const errors=[...nativeFieldErrors(form),...candidatePeriodErrors(form)];
  if(!errors.length)errors.push(...await native.candidateRegistration.identity.errors());
  if(!submission.validate(errors))return;
  const f=new FormData(form);await native.authorize();
  const number=v=>v===''?null:Number(v),notice=String(f.get('notice')||'').trim(),source=String(f.get('source')||'Other'),file=$('#regResume').files[0];
  if(file)await validateOriginalDocument(file);
  const person={full_name:f.get('full_name'),phone:f.get('mobile')||null,email:f.get('email')||null,job_title:f.get('role')||null,current_city:f.get('location')||null,experience_years:yearsToMonths(f.get('years'))===null?null:yearsToMonths(f.get('years'))/12,skills:native.candidateRegistration.skills,current_salary_inr:number(f.get('current_salary')),current_salary_period:f.get('current_period')||null,current_salary_basis:'CTC',expected_salary_inr:number(f.get('expected_salary')),expected_salary_period:f.get('expected_period')||null,expected_salary_basis:'CTC',notice_days:/^immediate$/i.test(notice)?0:/^\d+\s*days?$/i.test(notice)?Number(notice.match(/\d+/)[0]):null,source:({'Foundit':'FOUNDIT_PASTE','Walk-in':'WALK_IN','Email':'EMAIL','Manual':'MANUAL','Resume upload':'RESUME_UPLOAD'})[source]||'OTHER'};
  const result=await submission.request(native,'/api/v12/approved/registration',{candidate:person,experience_months:yearsToMonths(f.get('years')),source_label:source,notice_text:notice,registration_purpose:String(f.get('registration_purpose')||'').trim()||null,filename:file?.name||null,file_base64:file?await native.base64(file):null});
  await native.refresh();native.candidateRegistration.close(true);selectedCandidate=String(result.id);resetFilters(false);await setTab('candidates');selectCandidate(String(result.id));toast('Candidate registered'+(file?' with the original resume.':'.'));
 });
}

function renderDashboard(){return native.candidateRegisters.dashboard();}
function renderCandidates(){return search(false);}
