// Memory-only authoritative projections. This module has no document/composer UI.
import {candidateResult} from './candidate-directory.mjs';
const merge=(old,rows)=>{const result=new Map((old||[]).map(r=>[String(r.id??r.jd_candidate_id),r]));for(const row of rows||[]){const id=String(row.id??row.jd_candidate_id),prior=result.get(id),oldTime=prior?.updated_at||prior?.updated,newTime=row.updated_at||row.updated;if(oldTime&&newTime&&oldTime>newTime)continue;result.set(id,{...prior,...row});}return [...result.values()];};
export function installScopedReads(native){
 const reads=new Map(),loads=new Map();
 native.companyLoaded=new Set();native.candidateHistory=new Map();
 native.read=async function(path){
  const epoch=this.readEpoch||0,key=epoch+' '+path;
  if(!reads.has(key))reads.set(key,(async()=>{
   const response=await fetch(path,{credentials:'same-origin',cache:'no-store',headers:{'X-Jobmitra-UI':'1'}});
   let data;try{data=await response.json();}catch{throw Error('The server returned an unreadable response (HTTP '+response.status+'). No action was confirmed.');}
   if(!response.ok){const error=Error(typeof data.detail==='string'?data.detail:'The record could not be loaded.');error.userFacing=true;error.httpStatus=response.status;throw error;}
   return data;
  })().finally(()=>reads.delete(key)));
  const data=await reads.get(key);
  // A confirmed or in-flight mutation invalidates any earlier read snapshot.
  if(epoch!==(this.readEpoch||0))return this.read(path);
  return structuredClone(data);
 };
 const load=(key,fn)=>{key=(native.readEpoch||0)+' '+key;if(!loads.has(key))loads.set(key,Promise.resolve().then(fn).finally(()=>loads.delete(key)));return loads.get(key);};
 native.loadDeskOptions=()=>load('desk-options',async()=>{const data=await native.api('/api/v12/approved/desk-options');native.snapshot.candidate_sources=data.sources;native.today=data.today;native.snapshot.today=data.today;});
 native.loadSkillOptions=()=>load('skill-options',async()=>{const data=await native.api('/api/v12/approved/desk-options?include_skills=true');native.skillSuggestions=data.skills;return data.skills;});
 native.adoptCandidates=rows=>{
  const people=new Map(native.people.map(p=>[p.id,p])),accepted=[];
  for(const row of rows){const id=String(row.id),prior=people.get(id);if(prior?.updated&&row.updated_at&&prior.updated>row.updated_at)continue;people.set(id,candidateResult(row,prior));accepted.push(row);}
  native.people=[...people.values()];native.snapshot.candidates=merge(native.snapshot.candidates,accepted);native.version++;
 };
 native.loadCandidate=id=>load('candidate '+id,async()=>{
  id=String(id);const data=await native.api('/api/v12/approved/candidates/'+encodeURIComponent(id)+'/state');
  // Project this candidate's complete history independently. A partial membership
  // projection must never replace the full pipeline of a previously loaded JD.
  const projection=Object.create(native);projection.applyState(data,false);
  native.candidateMemberships||=new Map();native.candidateMemberships.set(id,originalPools?.call(projection)||{});
  native.candidateJobMetadata=merge(native.candidateJobMetadata||[],projection.jobs.map(j=>({...j,candidates:[],events:[]})));
  native.candidateHistory.set(id,histories.call(projection,id));
  native.people=merge(native.people,projection.people);
  for(const key of ['candidates','companies','resumes','events','activities','placements']){
   const old=native.snapshot[key]||[];
   const retained=['resumes','events','activities','placements'].includes(key)?old.filter(r=>String(r.candidate_id)!==id):old;
   native.snapshot[key]=merge(retained,data[key]);
  }
  native.companies=merge(projection.companies,native.companies);
  native.placements=[...native.placements.filter(p=>p.candidateId!==id),...projection.placements];
  native.emailEntries=[...native.emailEntries||[]].filter(e=>String(e.candidate_id)!==id).concat(projection.emailEntries);
  native.version++;return native.people.find(p=>p.id===id);
 });
 const histories=native.histories;
 native.histories=id=>native.candidateHistory.get(String(id))||histories.call(native,String(id));
 native.reconcileJDHistory=id=>{for(const [cid,prior]of native.candidateHistory){const current=histories.call(native,cid).find(j=>String(j.jobId)===String(id));if(!current&&!prior.some(j=>String(j.jobId)===String(id)))continue;const updated=prior.filter(j=>String(j.jobId)!==String(id));if(current)updated.push(current);updated.sort((a,b)=>BigInt(a.jobId)>BigInt(b.jobId)?-1:BigInt(a.jobId)<BigInt(b.jobId)?1:0);native.candidateHistory.set(cid,updated);}};
 native.loadCompany=id=>load('company '+id,async()=>{
  id=String(id);const row=await native.api('/api/v12/approved/companies/'+encodeURIComponent(id)+'/record');
  const contacts=row.contacts.filter(c=>!c.is_archived).map(c=>({id:c.id,name:c.contact_name||'',title:c.designation||'',email:c.email||'',phone:(c.phone_numbers||[]).join(', '),primary:!!c.is_primary_email}));
  const record={id:row.id,updated:row.updated_at,revision:row.revision,name:row.company_name,active:!!row.is_active,city:row.city||'',state:row.state||'',postal:row.postal_code||'',address:row.address_line||'',phone:row.phones.join('\n'),sourceId:row.source_ids.join(', ')||row.id,contacts};
  native.companies=merge(native.companies,[record]);native.snapshot.companies=merge(native.snapshot.companies,[row]);native.companyLoaded.add(id);native.version++;return native.companies.find(c=>c.id===id);
 });
 native.loadCompanyDesk=()=>load('company-desk',async()=>{
  const data=await native.api('/api/v12/approved/companies-summary');native.today=data.today;native.companyJobSummaries=data.jobs;native.companyEligibility=new Map(data.placements.map(p=>[String(p.candidate_id),p.allocation_eligibility]));const signature=JSON.stringify(data),changed=native.companyDeskSignature!==signature;const complete=data.companies.every(c=>native.companies.some(old=>old.id===c.id&&Array.isArray(old.jobs)));if(!changed&&complete)return data;
  native.companies=data.companies.map(c=>({...native.companies.find(old=>old.id===c.id),id:c.id,name:c.company_name,city:c.city||'',active:!!c.is_active,contacts:native.companies.find(old=>old.id===c.id)?.contacts||[],phone:native.companies.find(old=>old.id===c.id)?.phone||'',jobs:data.jobs.filter(j=>j.company_id===c.id).map(j=>({id:String(j.id),title:j.title,status:j.status==='ACTIVE'?'Active':j.status}))}));
  native.placements=data.placements.map(p=>({id:String(p.jd_candidate_id),candidateId:String(p.candidate_id),name:p.full_name,companyId:p.company_id,jdId:String(p.job_id),job:p.job_title,selected:p.selected_on||'',joined:p.joined_on||'',status:({PENDING_JOINING:'SELECTED',JOINED_CONFIRMED:'JOINED',SELECTION_CANCELLED:'SELECTION_CLOSED'})[p.selection_outcome]||p.selection_outcome||p.effective_status,linkedFromJD:true}));
  native.companyLoaded.clear();
  const id=window.JobmitraUnifiedCompanies?.getSelectedCompanyId?.()||native.companies[0]?.id;if(id)await native.loadCompany(id);
  native.companyDeskSignature=signature;if(changed)window.dispatchEvent(new Event('jobmitra-company-update'));return data;
 });
 native.optionJobs=()=>{const current=new Map([...(native.candidateJobMetadata||[]),...native.jobs.filter(j=>native.snapshot.jobs?.some(raw=>String(raw.id)===j.id))].map(j=>[j.id,j]));return (native.jobOptions||[]).map(j=>({...native.emptyJD(),...j,...current.get(j.id)}));};
 const originalPools=native.pools;
 native.pools=()=>{const pools={};for(const c of native.snapshot.candidates||[])for(const p of c.participation||[]){if(p.attachment_removed)continue;pools[String(p.job_id)]||={};pools[String(p.job_id)][String(c.id)]={stage:p.stage_code==='ROUND'?'ROUND:'+p.round_id:p.stage_code,addedAt:p.added_at,linkId:p.id};}for(const [candidate,entries]of native.candidateMemberships||[])for(const [job,members]of Object.entries(entries)){pools[job]||={};if(members[candidate])pools[job][candidate]=members[candidate];}const full=originalPools?.call(native)||{};for(const job of native.snapshot.jobs||[])pools[String(job.id)]=full[String(job.id)]||{};return pools;};
 native.loadPool=id=>load('pool '+(id||''),async()=>{await native.loadOptions();id=String(id||native.jobOptions.find(j=>j.status==='ACTIVE')?.id||'');if(id)await native.refreshJD(id);const current=new Map(native.jobs.map(j=>[j.id,j]));native.jobs=native.jobOptions.map(j=>({...native.emptyJD(),...j,...current.get(j.id)}));return id;});
 native.loadResumeRegister=()=>load('resume-register',async()=>{const data=await native.api('/api/v12/approved/resume-register');native.adoptCandidates(data.candidates);native.snapshot.resumes=data.resumes;for(const c of native.people){const versions=data.resumes.filter(r=>String(r.candidate_id)===c.id);if(versions.length)c.resumeFile=versions.find(r=>r.resume_kind==='ORIGINAL')?.original_filename||null;}return data;});
}
