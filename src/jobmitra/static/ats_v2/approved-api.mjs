import {uuid,sha256} from './crypto.mjs';
import {emailEntries,emailHistoryHTML} from './email-history.mjs';
// Canonical data and service boundary for the immutable approved V12 presentation.
// No demo masters, browser storage, name-based identity joins, or optimistic success.
import {installScopedReads} from './scoped-reads.mjs';
import {installWorkspaceShell} from './v12-shell.mjs';
const keys=new WeakMap();
export const native={snapshot:null,people:[],jobs:[],companies:[],placements:[],actor:'',version:0,
 key(owner,scope='default'){if(!owner||typeof owner!=='object')return uuid();if(!keys.has(owner))keys.set(owner,new Map());const scoped=keys.get(owner);if(!scoped.has(scope))scoped.set(scope,uuid());return scoped.get(scope);},
 async api(path,body,method='GET',owner,requestScope='default'){
  const headers={'X-Jobmitra-UI':'1'};if(method!=='GET'){this.readEpoch=(this.readEpoch||0)+1;headers['Idempotency-Key']=body?.idempotency_key||this.key(owner,requestScope);if(!(body instanceof Blob))headers['Content-Type']='application/json';}
  if(method==='GET')return this.read(path);
  const response=await fetch(path,{method,credentials:'same-origin',cache:'no-store',headers,...(body===undefined?{}:{body:body instanceof Blob?body:JSON.stringify(body)})});
  const result=await response.json();this.readEpoch=(this.readEpoch||0)+1;if(!response.ok){const error=Error(typeof result.detail==='string'?result.detail:'Check the required fields and valid values.');error.userFacing=true;error.matches=result.matches||[];error.fieldErrors=result.field_errors||[];if(result.code==='CONTACT_REQUIRED')error.fieldErrors=[{field:'phone',message:error.message}];if(result.code==='DUPLICATE_PHONE')error.fieldErrors=[{field:'phone',message:'A candidate with this mobile number already exists.'}];if(result.code==='DUPLICATE_EMAIL')error.fieldErrors=[{field:'email',message:'A candidate with this email already exists.'}];if(result.code==='CURRENT_SALARY_PERIOD_REQUIRED'||result.code==='EXPECTED_SALARY_PERIOD_REQUIRED')error.fieldErrors=[{field:result.code.startsWith('CURRENT')?'current_salary_period':'expected_salary_period',message:error.message}];throw error;}return result;
 },
 renderAccess(){
  const label=document.querySelector('.unified-trailing');if(!label)return;
  label.hidden=!!this.directAccess;label.style.display=this.directAccess?'none':'';label.onclick=this.directAccess?null:()=>this.run(()=>this.authorize());
  if(this.directAccess){label.removeAttribute('role');label.removeAttribute('tabindex');}
  else{label.textContent='SQLITE WORKSPACE · '+(this.actor||'Unlock editing');label.tabIndex=0;label.setAttribute('role','button');}
 },
 async loadAccess(){
  const access=await this.api('/api/v12/access');this.localDevelopment=!!access.local_development;this.officeLAN=!!access.office_lan;this.directAccess=this.localDevelopment||this.officeLAN||access.remote_employee;
  if(access.remote_employee&&!document.getElementById('remoteLogout')){
   const button=document.createElement('button');button.id='remoteLogout';button.type='button';button.textContent='Sign out';
   document.querySelector('.unified-header').append(button);
   const {bindLogout}=await import('./pilot-logout.mjs');bindLogout(button);
  }
  if(this.directAccess)this.actor=access.actor_name;this.renderAccess();return access;
 },
 async authorize(){
  const access=await this.loadAccess();
  if(this.directAccess)return this.actor;
  if(!access.editing){const token=prompt('Unlock workspace editing · operator or supervisor access key');if(!token)throw Error('Editing remains locked.');await this.api('/api/v12/access',{token},'POST');}
  if(!this.actor){this.actor=(prompt('Recorded by · your declared name')||'').trim();if(!this.actor)throw Error('A declared actor name is required.');}
  this.renderAccess();
  return this.actor;
 },
 async run(fn,notify){try{return await fn();}catch(error){if(!error.cancelled)(notify||alert)(error.message);return null;}},
 async loadEmployees(){this.employees=(await this.api('/api/v12/approved/employee-options')).map(e=>({id:e.id,name:e.display_name,active:!!e.is_active}));return this.employees;},
 emptyJD(){return{id:'',company:'',companyId:'',companyContact:'',recruiterId:'',recruiterName:'Unassigned',revision:null,title:'',location:'',workMode:'',skills:'',notes:'',fullJD:'',qualification:'',experienceMin:'',experienceMax:'',salaryMin:'',salaryMax:'',salaryPeriod:'MONTHLY',salaryBasis:'UNKNOWN',vacancies:'',status:'ACTIVE',workflowMode:'UNKNOWN',workflowVersion:0,rounds:[],candidates:[],events:[],createdAt:null,targetDate:null};},
 event(e){const p=e.payload||e.payload_json||{},a=e.after||e.after_json||{};return{type:e.event_type==='COMPANY_SELECTED'||e.event_type==='JOINING_CONFIRMED'?'MOVED':e.event_type==='POOL_ADDED'?'ADDED':e.event_type,at:e.created_at,fromKey:e.from_stage,toKey:e.to_stage,fromName:e.from_label_snapshot,toName:e.to_label_snapshot,fromRoundId:p.from_round_id||e.before?.round_id||e.before_json?.round_id||p.feedback_stage?.round_id||null,toRoundId:p.to_round_id||a.round_id||p.feedback_stage?.round_id||null,feedback:e.event_type==='JOINING_DATE_CORRECTED'?('Joining date: '+(e.before?.joined_on||e.before_json?.joined_on)+' → '+a.joined_on+' · '+(p.reason||'')+' · '+(p.actor_name||'')+' (declared name)'):e.feedback||a.notes||'',feedbackSource:e.feedback_source,workflowVersion:e.workflow_version,scheduledAt:p.scheduledAt||a.details?.scheduledAt,...p};},
 async bootstrap(section='jobs'){
  if(['candidates','companies'].includes(section)){this.snapshot={jobs:[],candidates:[],companies:[],employees:[],resumes:[],events:[],activities:[],placements:[],candidate_sources:[],today:null};this.employees=[];return;}
  const result=await this.api('/api/v12/approved/jd-dashboard');this.dashboardInitial=result;
  this.snapshot={jobs:[],candidates:[],companies:[],resumes:[],events:[],activities:[],placements:[],candidate_sources:[],today:result.calendar.today};
  this.today=result.calendar.today;this.adoptDashboard(result);
 },
 adoptDashboard(result){
  this.today=result.calendar.today;this.employees=(result.employees||[]).map(e=>({id:e.id,name:e.display_name,active:!!e.is_active}));
  const prior=new Map(this.companies.map(c=>[c.id,c]));this.companies=result.companies.map(c=>({...prior.get(c.id),id:c.id,name:c.company_name,active:!!c.is_active,contacts:prior.get(c.id)?.contacts||[],phone:prior.get(c.id)?.phone||''}));
 },
 async loadOptions(){
  if(this.optionsRead)return this.optionsRead;
  return this.optionsRead=(async()=>{const data=await this.api('/api/v12/approved/workspace-options');this.jobOptions=data.jobs.map(j=>({id:String(j.id),code:j.jd_code,title:j.title,company:j.company_name,status:j.status}));this.employees=data.employees.map(e=>({id:e.id,name:e.display_name,active:!!e.is_active}));
   const old=new Map(this.companies.map(c=>[c.id,c]));this.companies=data.companies.map(c=>({...old.get(c.id),id:c.id,name:c.company_name,active:!!c.is_active,contacts:JSON.parse(c.contacts_json).filter(x=>!x.is_archived).map(x=>({id:x.id,name:x.contact_name||'',title:x.designation||'',email:x.email||'',phone:(x.phone_numbers||[]).join(', '),primary:!!x.is_primary_email}))}));return data;})().finally(()=>this.optionsRead=null);
 },
 async refresh(emit=true){
  if(this.fullRead)return this.fullRead.promise;
  const request={};this.fullRead=request;
  request.promise=(async()=>{
   if(this.localDevelopment===undefined)await this.loadAccess();
   const epoch=this.readEpoch||0,version=this.version||0;
   const s=await this.api('/api/v12/approved/state');
   if(epoch!==(this.readEpoch||0)||version!==(this.version||0)){if(this.fullRead===request)this.fullRead=null;return this.refresh(emit);}
   this.fullLoaded=true;return this.applyState(s,emit);
  })().finally(()=>{if(this.fullRead===request)this.fullRead=null;});return request.promise;
 },
 applyState(s,emit=true){
  this.version=(this.version||0)+1;this.snapshot=s;this.employees=(s.employees||[]).map(e=>({id:e.id,name:e.display_name,active:!!e.is_active}));this.today=s.today;this.emailEntries=emailEntries(s.events);
  this.companies=s.companies.map(c=>({id:c.id,revision:c.revision,sourceId:(c.source_ids||[]).join(', ')||c.id,name:c.company_name,city:c.city||'',state:c.state||'',postal:c.postal_code||'',address:c.address_line||'',phone:c.phones.join('\n'),active:!!c.is_active,contacts:c.contacts.filter(x=>!x.is_archived).map(x=>({id:x.id,name:x.contact_name||'',title:x.designation||'',email:x.email||'',phone:(x.phone_numbers||[]).join(', '),primary:!!x.is_primary_email})),jobs:s.jobs.filter(j=>j.company_id===c.id).map(j=>({id:String(j.id),title:j.title,status:j.status==='ACTIVE'?'Active':j.status}))}));
  this.people=s.candidates.map(c=>{
   const versions=s.resumes.filter(r=>r.candidate_id===c.id);const reviewed=versions.find(r=>r.resume_kind==='PARSED_TEXT'&&r.is_current&&!r.requires_review);const raw=s.events.find(e=>e.candidate_id===c.id&&e.event_type==='REGISTRATION_DETAILS')?.payload||{};
   return{id:String(c.id),code:c.candidate_code,name:c.full_name,phone:c.phone,email:c.email,title:c.job_title||'',location:c.current_city||'',preferredLocations:c.preferred_cities,years:c.experience_years,education:c.qualification||'',skills:c.skills,summary:c.professional_summary||'',employer:c.current_employer||'',salary:c.expected_salary_inr==null?null:{amount:c.expected_salary_inr,period:c.expected_salary_period,basis:c.expected_salary_basis||'UNKNOWN'},currentSalary:c.current_salary_inr==null?null:{amount:c.current_salary_inr,period:c.current_salary_period,basis:c.current_salary_basis||'UNKNOWN'},notice:c.notice_days,noticeText:c.notice_period_text||raw.notice_text||'',source:c.source_original||raw.source_label||c.source,availability:({AVAILABLE:'Available',TO_CONFIRM:'To confirm',UNAVAILABLE:'Unavailable'})[c.availability],created:c.created_at,updated:c.updated_at,registrationPurpose:Object.hasOwn(c.reviewed_details||{},'registration_purpose')?c.reviewed_details.registration_purpose:raw.registration_purpose,tone:'blue',eligibility:c.allocation_eligibility,canAllocate:c.can_allocate,resumeFile:versions.find(r=>r.resume_kind==='ORIGINAL')?.original_filename||null,resumeVersions:versions.filter(r=>r.resume_kind!=='PARSED_TEXT').map(r=>({documentId:r.downloadable?r.id:null,name:r.original_filename||r.resume_kind,at:r.created_at,imported:!r.downloadable,current:r.is_current,kind:r.resume_kind})),parsedVersions:versions.filter(r=>r.resume_kind==='PARSED_TEXT').map(r=>({documentId:'parsed:'+r.id,name:r.original_filename||'Parsed version #'+r.id,at:r.created_at,status:r.requires_review?'Historical evidence · review required':'Reviewed version',fields:Object.keys(r.profile||{})})),extraProfile:{...(reviewed?.profile||{}),...(c.reviewed_details||{}),qualifications:c.reviewed_details?.education_history||reviewed?.profile?.qualifications},experienceMonths:c.reviewed_details?.experience_months??c.experience_months};
  });
  this.jobs=s.jobs.map(j=>{const c=this.companies.find(c=>c.id===j.company_id);return{...this.emptyJD(),id:String(j.id),code:j.jd_code,revision:j.revision,recruiterId:j.assigned_recruiter_id||'',recruiterName:j.assigned_recruiter_name||'Unassigned',recruiterActive:j.assigned_recruiter_active,companyId:j.company_id,company:c?.name||'Company unavailable',companyContact:j.company_contact||'',title:j.title,location:j.location||'',workMode:j.work_mode||'',skills:j.skills.join(', '),notes:j.requirement_notes||'',fullJD:j.full_jd||'',qualification:j.qualification||'',experienceMin:j.experience_min??'',experienceMax:j.experience_max??'',salaryMin:j.salary_min_inr??'',salaryMax:j.salary_max_inr??'',salaryPeriod:j.salary_period||'MONTHLY',salaryBasis:j.salary_basis||'UNKNOWN',vacancies:j.vacancies??'',status:j.status,createdAt:j.created_at,targetDate:j.target_date,workflowMode:j.workflow.workflow_mode,workflowVersion:j.workflow.workflow_version,rounds:j.workflow.rounds.map(r=>({id:r.id,name:r.round_name,description:r.short_description||'',mode:r.mode,active:!!r.is_active,history:true})),removedCandidates:(j.pipeline.removed_items||[]).map(l=>({id:String(l.candidate_id),linkId:l.id,name:l.full_name,addedAt:l.added_at,journey:s.events.filter(e=>e.jd_candidate_id===l.id).map(e=>this.event(e)),removed:true})),candidates:(j.pipeline.items||j.pipeline.candidates||j.pipeline).map(l=>{const person=this.people.find(p=>p.id===String(l.candidate_id)),ev=[...s.events.filter(e=>e.jd_candidate_id===l.id&&!e.event_type.startsWith('EMAIL_SEND_')).map(e=>this.event(e)),...this.emailEntries.filter(e=>e.jd_candidate_id===l.id).map(e=>({type:'EMAIL',at:e.sent_at||e.created_at,feedback:(e.test_mode?'Test email':'Email')+' · '+e.status+' · '+e.subject+' · To: '+e.actual_recipient,emailReference:e.email_reference}))],activity=s.activities.filter(a=>a.candidate_id===l.candidate_id&&a.job_id===j.id);return{id:String(l.candidate_id),linkId:l.id,name:person?.name||'Candidate '+l.candidate_id,stageKey:l.selection_outcome==='NOT_JOINED'||l.selection_outcome==='SELECTION_CANCELLED'?l.selection_outcome:l.stage_code==='ROUND'?null:l.stage_code,stageId:l.round_id||null,stageCode:l.stage_code,nextStage:l.next_stage,nextRoundId:l.next_round_id,nextStageLabel:l.next_stage_label,status:l.stage_label||l.stage_code,addedAt:l.added_at,selectedOn:l.selected_on,joinedOn:l.joined_on,selectionOutcome:l.selection_outcome,journey:[...ev,...activity.map(a=>({type:['INTERVIEW_SCHEDULED','INTERVIEW_RESCHEDULED','INTERVIEW_COMPLETED'].includes(a.details?.kind)?a.details.kind:'MILESTONE',at:a.created_at,feedback:a.notes,fromKey:l.stage_code,toKey:l.stage_code,...a.details}))].sort((a,b)=>b.at.localeCompare(a.at)),placement:Object.fromEntries(activity.filter(a=>a.details?.milestone).map(a=>[a.details.milestone,a.details.value]).reverse()),rejection:l.rejected_at?{stageKey:l.rejected_from_stage,stageName:l.rejected_round_name||l.rejected_from_stage,at:l.rejected_at}:null};}),events:[...s.events.filter(e=>e.job_id===j.id&&!e.event_type.startsWith('EMAIL_SEND_')).map(e=>({type:e.event_type,info:e.event_type==='JD_RECRUITER_ASSIGNED'?((e.payload?.previous_employee_name||'Unassigned')+' → '+(e.payload?.employee_name||'Unassigned')):e.feedback||e.payload?.reason||JSON.stringify(e.after||{}),time:e.created_at,at:e.created_at,candidateId:e.candidate_id&&String(e.candidate_id)})),...this.emailEntries.filter(e=>e.job_id===j.id).map(e=>({type:'EMAIL',info:(e.test_mode?'Test email':'Email')+' · '+e.status+' · '+e.subject,time:e.sent_at||e.created_at,at:e.sent_at||e.created_at,candidateId:String(e.candidate_id)}))].sort((a,b)=>b.at.localeCompare(a.at))};});
  this.placements=s.placements.map(p=>({id:String(p.jd_candidate_id),candidateId:String(p.candidate_id),name:p.full_name,companyId:p.company_id,jdId:String(p.job_id),job:p.job_title,selected:p.selected_on||'',joined:p.joined_on||'',status:({PENDING_JOINING:'SELECTED',JOINED_CONFIRMED:'JOINED',SELECTION_CANCELLED:'SELECTION_CLOSED'})[p.selection_outcome]||p.selection_outcome||p.effective_status,linkedFromJD:true}));
  if(emit)window.dispatchEvent(new Event('jobmitra-native-update'));return s;
 },
 async refreshJD(id,{force=false}={}){
  id=String(id);this.jdReads||=new Map();this.jdEtags||=new Map();
  const epoch=this.readEpoch||0;
  const existing=this.jdReads.get(id),tag=!force?this.jdEtags.get(id):null;
  if(existing&&existing.epoch===epoch&&(!force||!existing.tag))return existing.promise;
  const ticket={epoch,force,tag,order:this.nextRead()};this.jdReads.set(id,ticket);
  ticket.promise=(async()=>{
   const headers={'X-Jobmitra-UI':'1'};if(tag)headers['If-None-Match']=tag;
   const response=await fetch(`/api/v12/approved/jobs/${id}/state?compact=true`,{credentials:'same-origin',cache:'no-store',headers});
   if(response.status===304)return false;
   const data=await response.json();if(!response.ok)throw Error(data.detail||'Unable to refresh this JD.');
   if(this.jdReads.get(id)!==ticket||epoch!==(this.readEpoch||0))return false;
   if(data.candidates.some(c=>(this.candidateReadOrder.get(String(c.id))||0)>ticket.order)){if(this.jdReads.get(id)===ticket)this.jdReads.delete(id);return this.refreshJD(id,{force:true});}
   this.jdReadOrder.set(id,ticket.order);for(const c of data.candidates)this.candidateReadOrder.set(String(c.id),ticket.order);
   const old=this.snapshot||{jobs:[],candidates:[],companies:[],events:[],activities:[],placements:[],resumes:[]};
   const merge=(a,b)=>{const rows=new Map(a.map(r=>[String(r.id),r]));for(const row of b)rows.set(String(row.id),{...rows.get(String(row.id)),...row});return [...rows.values()];};
   const combined={...old,...data,jobs:merge(old.jobs,data.jobs),candidates:merge(old.candidates,data.candidates),companies:merge(old.companies,data.companies),resumes:old.resumes,candidate_sources:old.candidate_sources||[],events:[...old.events.filter(e=>String(e.job_id)!==id),...data.events],activities:[...old.activities.filter(e=>String(e.job_id)!==id),...data.activities],placements:[...old.placements.filter(e=>String(e.job_id)!==id),...data.placements]};
   this.jdEtags.set(id,response.headers.get('ETag'));this.pollSeconds=data.poll_seconds||15;
   this.applyState(combined,false);this.reconcileJDHistory?.(id);window.dispatchEvent(new CustomEvent('jobmitra-jd-update',{detail:{id,force}}));
   return true;
  })().finally(()=>{if(this.jdReads.get(id)===ticket)this.jdReads.delete(id);});
  return ticket.promise;
 },
 pools(){return Object.fromEntries(this.jobs.map(j=>[j.id,Object.fromEntries(j.candidates.map(c=>[c.id,{stage:c.stageId?'ROUND:'+c.stageId:c.stageKey,addedAt:c.addedAt,linkId:c.linkId}]))]));},
 emailHistoryHTML(cid){return emailHistoryHTML(this.emailEntries||[],cid);},
 histories(cid){return this.jobs.filter(j=>[...j.candidates,...(j.removedCandidates||[])].some(c=>c.id===cid)).map(j=>{const c=[...j.candidates,...(j.removedCandidates||[])].find(c=>c.id===cid);return{jobId:j.id,title:j.title,company:j.company,stage:c.removed?'Attachment corrected':c.stageId?'ROUND:'+c.stageId:c.stageKey,addedAt:c.addedAt,journey:c.journey,rounds:j.rounds,rejection:c.rejection};});},
 async upload(cid,file,owner,kind='ORIGINAL',metadata={},options={}){
  const actor=await this.authorize();if(!file||!/\.(pdf|docx)$/i.test(file.name)||!file.size||file.size>10*1024*1024)throw Error('Choose a PDF or DOCX up to 10 MB.');
  const digest=await sha256(await file.arrayBuffer());
  const details={...metadata,uploaded_by:actor};
  this.readEpoch=(this.readEpoch||0)+1;
  const response=await fetch('/api/ats-v2/candidates/'+cid+'/resumes',{method:'POST',credentials:'same-origin',headers:{'X-Jobmitra-UI':'1','Idempotency-Key':this.key(owner,kind+digest+JSON.stringify(details)+JSON.stringify(options)),'X-Resume-Filename':encodeURIComponent(file.name),'X-Resume-Kind':kind,'X-Resume-Reuse-Existing':options.reuseExisting?'1':'0','X-Resume-Metadata':encodeURIComponent(JSON.stringify(details)),'Content-Type':'application/octet-stream'},body:file});
  const data=await response.json();this.readEpoch=(this.readEpoch||0)+1;if(!response.ok)throw Error(data.detail||'Resume was not saved.');
  const actual=await this.api(`/api/ats-v2/candidates/${cid}/resumes`);if(!actual.some(r=>r.id===data.id&&r.sha256===digest))throw Error('Resume read-back did not confirm the uploaded bytes.');return data;
 },
 async activity(cid,body,owner){await this.authorize();return this.api('/api/v12/approved/candidates/'+cid+'/activity',body,'POST',owner);},
 async chooseJoiningDate(job,c){const {chooseJoiningDate}=await import('./onboarding.mjs');return chooseJoiningDate(job,c,this.today);},
 async outcome(job,c,action,owner,feedback=null,feedback_source='NOT_SPECIFIED',facts=null){
  const actor_name=await this.authorize(),automatic=action==='SELECT';
  const effective_on=action==='JOIN'?(facts?.confirmed===true?facts.actual_joining_date:await this.chooseJoiningDate(job,c)):automatic?null:prompt('Effective date (YYYY-MM-DD)',this.today);if(!automatic&&!effective_on)throw Error('Enter the actual outcome date.');
  const reason=['NOT_JOINED','CANCEL','REACTIVATE'].includes(action)?prompt('Reason for this outcome')||'':'';
  const confirmation_evidence=action==='JOIN'?'Employee explicitly confirmed actual joining on '+effective_on:'';
  if(action==='JOIN'&&!confirmation_evidence.trim())throw Error('Actual joining must be explicitly confirmed.');
  if(action==='SELECT'&&c.nextStage!=='SELECTED')return this.api(`/api/v12/approved/jobs/${job.id}/candidates/${c.linkId}/advance-to`,{destination_stage:'SELECTED',destination_round_id:null,expected_stage:c.stageCode,expected_round_id:c.stageId||null,workflow_version:job.workflowVersion,idempotency_key:this.key(owner)},'POST',owner);
  return this.api(`/api/v12/approved/jobs/${job.id}/candidates/${c.linkId}/outcome`,{action,actor_name,...(effective_on?{effective_on}:{}),reason,confirmation_evidence,feedback,feedback_source,workflow_version:job.workflowVersion,expected_stage:c.stageCode,idempotency_key:this.key(owner)},'POST',owner);
 },
 openMembership(cid,jid){const member=this.jobs.find(j=>j.id===String(jid))?.candidates.find(c=>c.id===String(cid));if(!member)throw Error('The server has not confirmed this JD membership. Refresh and retry.');window.JobmitraUnified?.openJD?.(String(jid),member.stageId?'ROUND:'+member.stageId:member.stageKey);return member;},
 async correctAttachment(job,c,action,owner={}){await this.authorize();const path=`/api/v12/approved/jobs/${job.id}/candidates/${c.linkId}/attachment-correction`,facts=await this.api(path);if(!facts.allowed)throw Error(facts.reason);if(!confirm(`${action==='REMOVE'?'Remove this accidental attachment':'Restore this corrected attachment'}? The candidate and original history will remain intact.`))throw Error('No attachment change was recorded.');const reason=prompt('Reason for attachment correction');if(!reason?.trim())throw Error('A correction reason is required.');await this.api(path,{action,reason,expected_revision:facts.revision,idempotency_key:this.key(owner)},'POST',owner);},
 async addToPool(cid,jid,owner){await this.authorize();const job=this.jobs.find(j=>j.id===String(jid)),removed=job?.removedCandidates?.find(c=>c.id===String(cid));if(removed){await this.correctAttachment(job,removed,'RESTORE',owner);await this.refreshJD(jid,{force:true});return this.openMembership(cid,jid);}await this.api(`/api/v12/approved/jobs/${jid}/attach`,{candidate_id:Number(cid)},'POST',owner);await this.refreshJD(jid,{force:true});return this.openMembership(cid,jid);},
 historyActivities(kind){return this.snapshot.activities.filter(a=>a.activity_type===kind).map(a=>({id:String(a.id),candidateId:String(a.candidate_id),date:(a.occurred_at||a.created_at).slice(0,10),at:a.created_at,status:a.status,notes:a.notes,...a.details}));},
 async base64(file){const bytes=new Uint8Array(await file.arrayBuffer());let text='';for(let i=0;i<bytes.length;i+=32768)text+=String.fromCharCode(...bytes.subarray(i,i+32768));return btoa(text);}
};
window.addEventListener('jobmitra-employees-update',()=>native.run(()=>native.loadEmployees()));
window.addEventListener('unhandledrejection',e=>{e.preventDefault();alert(e.reason?.message||'The action failed. No success was confirmed.');});
installScopedReads(native);
installWorkspaceShell(native);
