import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {mouEmailContent,mouSummary,mouStatusHTML} from '../src/jobmitra/static/ats_v2/mou.mjs';
import {defaultRecipients} from '../src/jobmitra/static/ats_v2/email-recipients.mjs';
import {pipelineEmailContext} from '../src/jobmitra/static/ats_v2/pipeline-email.mjs';

test('MoU has candidate-only defaults and fixed employer without inferred joining or interview content',()=>{
 const values={candidateName:'Synthetic Candidate',jobPosition:'Engineer'},get=id=>values[id]||'';
 const content=mouEmailContent({}, {get,escapeHtml:s=>s});
 assert.equal(content.subject,'Memorandum of Understanding (MoU) | Engineer | e-Friend Technologies');
 assert.equal(content.details[1].value,'e-Friend Technologies');assert.equal(content.details[2].value,'Contract');
 assert.equal(content.readinessHtml,'');assert.ok(!JSON.stringify(content).includes('Joining date'));
 const recipients=defaultRecipients({candidate_name:'Synthetic Candidate',candidate_email:'candidate@example.test',contacts:[{email:'hr@example.test',is_primary:true}]},'mou');
 assert.deepEqual(recipients.map(r=>r.email),['candidate@example.test']);
});
test('status uses latest immutable version and only confirmed, scoped Gmail acceptance',()=>{
 const generated={id:7,event_type:'MOU_GENERATED',candidate_id:1,job_id:2,payload:{id:'a',sha256:'hash',version:1}};
 const result={event_type:'EMAIL_SEND_RESULT',candidate_id:1,job_id:2,payload:{status:'Accepted by Gmail',attachment:{document_id:'a',sha256:'hash'}}};
 assert.equal(mouSummary([],2,1).status,'MoU not generated');
 for(const status of ['Sending','Send outcome unknown','Failed'])assert.equal(mouSummary([generated,{...result,payload:{...result.payload,status}}],2,1).status,'MoU ready to send');
 assert.equal(mouSummary([generated,result],2,1).status,'MoU sent');
 assert.equal(mouSummary([generated,{...result,job_id:9}],2,1).status,'MoU ready to send');
 assert.equal(mouSummary([generated,result,{...generated,id:8,payload:{id:'b',sha256:'new',version:2}}],2,1).status,'MoU ready to send');
 const html=mouStatusHTML([generated,result],2,1);assert.ok(html.includes('/jobs/2/candidates/1/mou/a/pdf'));assert.ok(html.includes('download=true'));
});
test('canonical pipeline resolution preserves chosen immutable document reference',async()=>{
 const context={jobId:'2',viewStage:'SELECTED',status:'mou',templateOverride:true,candidates:[{id:'1'}],mouDocument:{id:'document'}};
 const native={api:async()=>({job_id:2,candidate_id:1,stage:'SELECTED',company_id:'company',candidate_name:'Synthetic Candidate',candidate_email:'candidate@example.test',company_name:'Client',job_title:'Engineer',contacts:[],company_disclosed:true})};
 const resolved=await pipelineEmailContext(native,context);assert.equal(resolved.mouDocument.id,'document');assert.equal(resolved.status,'mou');assert.equal(resolved.candidateEmail,'candidate@example.test');
});
test('integrated supplied form keeps exact work/probation inputs, review and live preview without auto saving',()=>{
 const form=fs.readFileSync('src/jobmitra/templates/v12/mou.html','utf8'),script=fs.readFileSync('src/jobmitra/static/ats_v2/mou-workspace.mjs','utf8');
 for(const field of ['work_schedule','probation_period','signatory_designation'])assert.equal(form.split('id="'+field+'"').length-1,1);
 for(const field of ['work_shift','working_days','working_hours','break_duration'])assert.ok(!form.includes('id="'+field+'"'));
 assert.ok(form.includes('Generate &amp; Attach to Email'));assert.ok(form.includes('id="authorized"'));
 assert.ok(script.includes("addEventListener('input',invalidate)"));assert.ok(script.includes("addEventListener('submit'"));
});
