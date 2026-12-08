// Memory-only authoritative projections. This module has no document/composer UI.
import {candidateResult} from './candidate-directory.mjs';
const merge=(old,rows)=>{const result=new Map((old||[]).map(r=>[String(r.id??r.jd_candidate_id),r]));for(const row of rows||[]){const id=String(row.id??row.jd_candidate_id),prior=result.get(id),oldTime=prior?.updated_at||prior?.updated,newTime=row.updated_at||row.updated;if(oldTime&&newTime&&oldTime>newTime)continue;result.set(id,{...prior,...row});}return [...result.values()];};
export function installScopedReads(native){
 const reads=new Map(),loads=new Map(),metadata=new WeakMap();
 const stale=()=>Object.assign(Error('The record changed during loading. Please retry.'),{code:'STALE_READ',userFacing:true});
 native.readSerial=0;native.nextRead=()=>++native.readSerial;
 native.candidateReadOrder=new Map();native.candidateScopeReadOrder=new Map();native.directoryReadOrder=new Map();native.jdReadOrder=new Map();native.companyReadOrder=new Map();native.resumeReadOrder=new Map();
 native.isReadCurrent=data=>!metadata.has(data)||metadata.get(data).epoch===(native.readEpoch||0);
 const info=data=>{if(!native.isReadCurrent(data))throw stale();return metadata.get(data)?.order||native.nextRead();};
 native.companyLoaded=new Set();native.candidateHistory=new Map();
 native.read=async function(path){
  const epoch=this.readEpoch||0,key=epoch+' '+path;
  if(!reads.has(key)){const ticket={epoch,order:native.nextRead()};reads.set(key,(async()=>{
   const response=await fetch(path,{credentials:'same-origin',cache:'no-store',headers:{'X-Jobmitra-UI':'1'}});
   let data;try{data=await response.json();}catch{throw Error('The server returned an unreadable response (HTTP '+response.status+'). No action was confirmed.');}
   if(!response.ok){const error=Error(typeof data.detail==='string'?data.detail:'The record could not be loaded.');error.userFacing=true;error.httpStatus=response.status;throw error;}
   return {data,ticket};
  })().finally(()=>reads.delete(key)));}
  const result=await reads.get(key);
  // A confirmed or in-flight mutation invalidates any earlier read snapshot.
  if(epoch!==(this.readEpoch||0))return this.read(path);
  const copy=structuredClone(result.data);metadata.set(copy,result.ticket);return copy;
 };
 const load=(resource,fn)=>{const epoch=native.readEpoch||0,key=epoch+' '+resource;if(loads.has(key))return loads.get(key).promise;const entry={};loads.set(key,entry);entry.promise=Promise.resolve().then(()=>fn(epoch)).catch(error=>{if(error.code!=='STALE_READ')throw error;if(loads.get(key)===entry)loads.delete(key);return load(resource,fn);}).finally(()=>{if(loads.get(key)===entry)loads.delete(key);});return entry.promise;};
 native.loadDeskOptions=()=>load('desk-options',async()=>{const data=await native.api('/api/v12/approved/desk-options');info(data);native.snapshot.candidate_sources=data.sources;native.today=data.today;native.snapshot.today=data.today;});
 native.loadSkillOptions=()=>load('skill-options',async()=>{const data=await native.api('/api/v12/approved/desk-options?include_skills=true');info(data);native.skillSuggestions=data.skills;return data.skills;});
 native.adoptCandidates=(rows,source)=>{
  const order=source?info(source):native.nextRead();
  if(rows.some(row=>(native.candidateReadOrder.get(String(row.id))||0)>order))throw stale();
  const people=new Map(native.people.map(p=>[p.id,p])),accepted=[];
  for(const row of rows){const id=String(row.id),prior=people.get(id);if(prior?.updated&&row.updated_at&&prior.updated>row.updated_at)continue;if((native.candidateReadOrder.get(id)||0)>order)continue;people.set(id,candidateResult(row,prior));native.candidateReadOrder.set(id,order);if(Array.isArray(row.participation))native.directoryReadOrder.set(id,order);accepted.push(row);}
  native.people=[...people.values()];native.snapshot.candidates=merge(native.snapshot.candidates,accepted);native.version++;
 };
 native.loadCandidate=async(id,{notify=false}={})=>{id=String(id);const result=await load('candidate '+id,async()=>{
  const data=await native.api('/api/v12/approved/candidates/'+encodeURIComponent(id)+'/state'),order=info(data);if((native.candidateReadOrder.get(id)||0)>order)throw stale();native.candidateReadOrder.set(id,order);native.candidateScopeReadOrder.set(id,order);native.resumeReadOrder.set(id,order);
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
 });if(notify)window.dispatchEvent(new CustomEvent('jobmitra-candidate-update',{detail:{id}}));return result;};
 const histories=native.histories;
 native.histories=id=>native.candidateHistory.get(String(id))||histories.call(native,String(id));
 native.reconcileJDHistory=id=>{for(const [cid,prior]of native.candidateHistory){const current=histories.call(native,cid).find(j=>String(j.jobId)===String(id));if(!current&&!prior.some(j=>String(j.jobId)===String(id)))continue;const updated=prior.filter(j=>String(j.jobId)!==String(id));if(current)updated.push(current);updated.sort((a,b)=>BigInt(a.jobId)>BigInt(b.jobId)?-1:BigInt(a.jobId)<BigInt(b.jobId)?1:0);native.candidateHistory.set(cid,updated);}};
 native.loadCompany=id=>load('company '+id,async()=>{
  id=String(id);const row=await native.api('/api/v12/approved/companies/'+encodeURIComponent(id)+'/record'),order=info(row);if((native.companyReadOrder.get(id)||0)>order)throw stale();native.companyReadOrder.set(id,order);
  const contacts=row.contacts.filter(c=>!c.is_archived).map(c=>({id:c.id,name:c.contact_name||'',title:c.designation||'',email:c.email||'',phone:(c.phone_numbers||[]).join(', '),primary:!!c.is_primary_email}));
  const record={id:row.id,updated:row.updated_at,revision:row.revision,name:row.company_name,active:!!row.is_active,city:row.city||'',state:row.state||'',postal:row.postal_code||'',address:row.address_line||'',phone:row.phones.join('\n'),sourceId:row.source_ids.join(', ')||row.id,contacts};
  native.companies=merge(native.companies,[record]);native.snapshot.companies=merge(native.snapshot.companies,[row]);native.companyLoaded.add(id);native.version++;return native.companies.find(c=>c.id===id);
 });
 native.loadCompanyDesk=()=>load('company-desk',async()=>{
  const data=await native.api('/api/v12/approved/companies-summary'),order=info(data);native.today=data.today;native.companyJobSummaries=data.jobs;native.companyEligibility=new Map(data.placements.map(p=>[String(p.candidate_id),p.allocation_eligibility]));const signature=JSON.stringify(data),changed=native.companyDeskSignature!==signature;const complete=data.companies.every(c=>native.companies.some(old=>old.id===c.id&&Array.isArray(old.jobs)));if(!changed&&complete)return data;
  native.companies=data.companies.map(c=>({...native.companies.find(old=>old.id===c.id),id:c.id,...((native.companyReadOrder.get(String(c.id))||0)>order?{}:{name:c.company_name,city:c.city||'',active:!!c.is_active}),contacts:native.companies.find(old=>old.id===c.id)?.contacts||[],phone:native.companies.find(old=>old.id===c.id)?.phone||'',jobs:data.jobs.filter(j=>j.company_id===c.id).map(j=>({id:String(j.id),title:j.title,status:j.status==='ACTIVE'?'Active':j.status}))}));
  native.placements=data.placements.map(p=>({id:String(p.jd_candidate_id),candidateId:String(p.candidate_id),name:p.full_name,companyId:p.company_id,jdId:String(p.job_id),job:p.job_title,selected:p.selected_on||'',joined:p.joined_on||'',status:({PENDING_JOINING:'SELECTED',JOINED_CONFIRMED:'JOINED',SELECTION_CANCELLED:'SELECTION_CLOSED'})[p.selection_outcome]||p.selection_outcome||p.effective_status,linkedFromJD:true}));
  native.companyLoaded.clear();
  const id=window.JobmitraUnifiedCompanies?.getSelectedCompanyId?.()||native.companies[0]?.id;if(id)await native.loadCompany(id);
  info(data);native.companyDeskSignature=signature;if(changed)window.dispatchEvent(new Event('jobmitra-company-update'));return data;
 });
 native.optionJobs=()=>{const current=new Map([...(native.candidateJobMetadata||[]),...native.jobs.filter(j=>native.snapshot.jobs?.some(raw=>String(raw.id)===j.id))].map(j=>[j.id,j]));return (native.jobOptions||[]).map(j=>({...native.emptyJD(),...j,...current.get(j.id)}));};
 const originalPools=native.pools;
 native.pools=()=>{
  const pools={};
  for(const c of native.snapshot.candidates||[])for(const p of c.participation||[]){if(p.attachment_removed)continue;pools[String(p.job_id)]||={};pools[String(p.job_id)][String(c.id)]={stage:p.stage_code==='ROUND'?'ROUND:'+p.round_id:p.stage_code,addedAt:p.added_at,linkId:p.id};}
  for(const [candidate,entries]of native.candidateMemberships||[]){if((native.candidateScopeReadOrder.get(candidate)||0)<(native.directoryReadOrder.get(candidate)||0))continue;for(const members of Object.values(pools))delete members[candidate];for(const [job,members]of Object.entries(entries)){pools[job]||={};if(members[candidate])pools[job][candidate]=members[candidate];}}
  const full=originalPools?.call(native)||{};
  for(const job of native.snapshot.jobs||[]){const id=String(job.id),order=native.jdReadOrder.get(id)||0;pools[id]||={};for(const cid of new Set([...Object.keys(pools[id]),...Object.keys(full[id]||{})])){const newer=Math.max(native.candidateScopeReadOrder.get(cid)||0,native.directoryReadOrder.get(cid)||0);if(order<newer)continue;if(full[id]?.[cid])pools[id][cid]=full[id][cid];else delete pools[id][cid];}}
  return pools;
 };
 native.loadPool=id=>load('pool '+(id||''),async epoch=>{await native.loadOptions();if(epoch!==(native.readEpoch||0))throw stale();id=String(id||native.jobOptions.find(j=>j.status==='ACTIVE')?.id||'');if(id)await native.refreshJD(id);if(epoch!==(native.readEpoch||0))throw stale();const current=new Map(native.jobs.map(j=>[j.id,j]));native.jobs=native.jobOptions.map(j=>({...native.emptyJD(),...j,...current.get(j.id)}));return id;});
 native.loadResumeRegister=()=>load('resume-register',async()=>{const data=await native.api('/api/v12/approved/resume-register'),order=info(data);native.adoptCandidates(data.candidates,data);const ids=new Set([...data.resumes,...native.snapshot.resumes].map(r=>String(r.candidate_id)));for(const cid of ids){if((native.resumeReadOrder.get(cid)||0)>order)continue;native.snapshot.resumes=[...native.snapshot.resumes.filter(r=>String(r.candidate_id)!==cid),...data.resumes.filter(r=>String(r.candidate_id)===cid)];native.resumeReadOrder.set(cid,order);}for(const c of native.people){const versions=native.snapshot.resumes.filter(r=>String(r.candidate_id)===c.id);if(versions.length)c.resumeFile=versions.find(r=>r.resume_kind==='ORIGINAL')?.original_filename||null;}return data;});
}
