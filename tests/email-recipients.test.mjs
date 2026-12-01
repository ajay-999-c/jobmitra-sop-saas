import test from 'node:test';
import assert from 'node:assert/strict';
import {defaultRecipients,recipientError,companyTemplates} from '../src/jobmitra/static/ats_v2/email-recipients.mjs';
import {candidateTemplates,sendConfirmation,emailHistoryHTML} from '../src/jobmitra/static/ats_v2/gmail-send.mjs';
import {pipelineEmailContext} from '../src/jobmitra/static/ats_v2/pipeline-email.mjs';
const snapshot={candidate_email:'candidate@example.test',candidate_name:'Synthetic Candidate',contacts:[{id:'one',name:'HR',email:'hr@example.test',is_primary:true},{id:'two',name:'Manager',email:'manager@example.test'}]};
test('all approved templates default to their own audience without adding confidential recipients',()=>{
 for(const template of candidateTemplates){const rows=defaultRecipients(snapshot,template);assert.equal(rows.length,1);assert.equal(rows[0].email,snapshot.candidate_email);assert.equal(rows[0].source,'candidate');}
 for(const template of companyTemplates){const rows=defaultRecipients(snapshot,template);assert.equal(rows.length,1);assert.equal(rows[0].email,snapshot.contacts[0].email);assert.equal(rows[0].source,'company_contact');assert.equal(rows[0].contact_id,'one');}
 assert.deepEqual(defaultRecipients({...snapshot,candidate_email:''},'screening_completed'),[]);
 assert.equal(defaultRecipients({...snapshot,candidate_email:''},'f2f_company')[0].email,'hr@example.test');
 assert.deepEqual(defaultRecipients({...snapshot,contacts:[]},'f2f_company'),[]);
});
test('To Cc Bcc validate duplicates case-insensitively and never manufacture addresses',()=>{
 const rows=[{type:'TO',email:'candidate@example.test'},{type:'CC',email:'hr@example.test'},{type:'BCC',email:'manager@example.test'}];assert.equal(recipientError(rows),'');
 assert.match(recipientError([...rows,{type:'BCC',email:' Candidate@example.test '}]),/duplicate/);
 for(const email of ['','invalid','a@example..test','..a@example.test','a@-example.test','a@example.test\r\nBcc:x@example.test','a@example.test,b@example.test'])assert.match(recipientError([{type:'TO',email}]),/valid email/);
 assert.match(recipientError([{type:'BCC',email:'valid@example.test'}]),/To recipient/);
});
test('confirmation and persistent history enumerate all recipients, types and privacy warnings',()=>{
 const recipients=[{type:'TO',name:'Candidate',email:'candidate@example.test'},{type:'CC',name:'HR',email:'hr@example.test'},{type:'BCC',name:'Internal',email:'internal@example.test'}];
 const confirmation=sendConfirmation({mode:'live'},recipients,'Finalized subject',false,['Confirm candidate privacy']);
 for(const expected of ['To: Candidate <candidate@example.test>','Cc: HR <hr@example.test>','Bcc: Internal <internal@example.test>','Finalized subject','Confirm candidate privacy'])assert.ok(confirmation.includes(expected));
 const html=emailHistoryHTML([{candidate_id:1,recipients,subject:'Reviewed draft',status:'Accepted by Gmail',email_reference:'ref'}],1);
 for(const expected of ['CC: HR','BCC: Internal','candidate@example.test','internal@example.test'])assert.ok(html.includes(expected));
 assert.ok(!html.includes('<internal@example.test>'));
});
test('explicit template context refresh stays bound to the selected JD and preserves the requested template',async()=>{
 const requested=[];
 const native={api:async path=>{const p=new URL('http://fixture'+path).searchParams;requested.push(p);return {candidate_id:1,candidate_name:'Candidate',candidate_email:'candidate@example.test',job_id:Number(p.get('job_id')),company_id:'company-'+p.get('job_id'),company_name:'Company '+p.get('job_id'),company_disclosed:true,stage:'SCREENING',job_title:'Role '+p.get('job_id'),contacts:[]};}};
 for(const job of ['17','23']){
  const ctx=await pipelineEmailContext(native,{jobId:job,candidates:[{id:'1'}],status:'round1_cleared',templateOverride:true});
  assert.equal(ctx.companyName,'Company '+job);assert.equal(ctx.jobTitle,'Role '+job);assert.equal(ctx.status,'round1_cleared');assert.equal(ctx.jobId,job);
 }
 assert.ok(requested.every(p=>p.get('template_id')==='round1_cleared'));
});
