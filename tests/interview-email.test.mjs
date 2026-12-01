import fs from 'node:fs';import {parse} from '@babel/parser';import traverse from '@babel/traverse';
import test from 'node:test';import assert from 'node:assert/strict';
import {interviewContent} from '../src/jobmitra/static/ats_v2/interview-email.mjs';
import {pipelineEmailContext} from '../src/jobmitra/static/ats_v2/pipeline-email.mjs';
function render({round='L2 Interview',mode='Online',complete=false,attended=false,confirmed=true,recipients=[{type:'TO',source:'candidate'}],name='',position='',state='SCHEDULED',overrides={}}={}){
 const fields={candidateStatus:'custom_round',roundName:round,candidateName:'Synthetic Candidate',jobPosition:'Engineer',companyName:'Synthetic Company',interviewDate:'2030-01-01',interviewTime:'10:30',interviewMode:mode,interviewMeetingLink:'https://meeting.example.test/confirmed',interviewMeetingId:'',interviewerName:name,roundInterviewer:position,interviewVenue:'Synthetic Office',interviewCallingInstructions:'Jobmitra will arrange the call',...overrides};
 const escapeHtml=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
 return interviewContent({}, {signature:'preserved',footerText:'preserved',details:[]},{get:id=>fields[id]||'',escapeHtml,context:{roundCompleted:complete,attendanceConfirmed:attended,interviewStatus:state},recipients,readiness:mode=>'GUIDELINES '+mode,checked:id=>id==='interviewScheduleConfirmed'&&confirmed});
}
for(const round of ['Interview Round 1','Interview Round 2','L1 Interview','L2 Interview','Technical Interview','HR Interview','Face-to-Face Interview','Final Interview','Portfolio Discussion'])test(round+' supports scheduled and genuinely completed communication',()=>{
 const scheduled=render({round});assert.equal(scheduled.title,'Your '+round+' is Scheduled');assert.equal(scheduled.statusLabel,'INTERVIEW DETAILS');assert.ok(scheduled.intro.includes('has been scheduled'));assert.ok(scheduled.readinessHtml);
 const complete=render({round,complete:true,attended:true});assert.equal(complete.title,'Your '+round+' is Complete');assert.equal(complete.sub,'Thank you for your time and participation in the interview process.');assert.equal(complete.statusLabel,'INTERVIEW STATUS');assert.ok(complete.intro.includes('Thank you for attending'));assert.equal(complete.readinessHtml,'');assert.equal(complete.signature,'preserved');assert.equal(complete.footerText,'preserved');assert.deepEqual(complete.details.map(r=>r.label),['Position','Hiring Company','Interview Round','Interview Status']);assert.ok(!JSON.stringify(complete).includes('2030-01-01'));assert.ok(!JSON.stringify(complete).includes('meeting.example'));
});
test('direct progression is neutral and pending schedules never claim confirmation',()=>{
 const moved=render({complete:true,attended:false});assert.ok(!moved.title.includes('is Complete'));assert.ok(!moved.intro.includes('attending'));assert.equal(moved.details.at(-1).value,'Recruitment stage updated');
 const pending=render({confirmed:false,state:'PENDING'});assert.ok(!pending.title.includes('is Scheduled'));assert.ok(!pending.intro.includes('has been scheduled'));assert.equal(pending.readinessHtml,'GUIDELINES Online');
 const rescheduled=render({state:'RESCHEDULED'});assert.equal(rescheduled.title,'Your L2 Interview has been Rescheduled');
});
for(const [name,position,count]of [['','',0],['Interviewer','',1],['','HR Head',1],['Interviewer','HR Head',2]])test('optional interviewer rows '+JSON.stringify([name,position]),()=>{const content=render({name,position});assert.equal(content.details.filter(r=>r.label.startsWith('Interviewer')).length,count);assert.ok(!content.details.some(r=>!r.value));});
for(const mode of ['In person','Online','Telephone'])test('mode-specific fields and approved guidance: '+mode,()=>{const content=render({mode});const labels=content.details.map(r=>r.label);assert.equal(labels.includes('Venue'),mode==='In person');assert.equal(labels.includes('Meeting Link'),mode==='Online');assert.equal(labels.includes('Calling instructions'),mode==='Telephone');assert.equal(content.readinessHtml,'GUIDELINES '+mode);});
test('shared and company audiences use neutral wording and do not leak Bcc identities in greetings',()=>{
 for(const recipients of [[{source:'company_contact',type:'TO',name:'HR'}],[{source:'candidate',type:'TO'},{source:'company_contact',type:'BCC',name:'Hidden Company Person'}]]){const content=render({recipients});assert.ok(!content.title.startsWith('Your'));assert.ok(!content.intro.includes('your <strong>'));assert.ok(!content.greeting.includes('Hidden Company Person'));assert.ok(content.hideReview);}
 const safe=render({round:'HR & <script>alert(1)</script>'});assert.ok(safe.intro.includes('&lt;script&gt;'));assert.ok(!safe.intro.includes('<script>'));
});
test('internal metadata cannot cross the pipeline email allowlist',async()=>{
 const sentinel='PRIVATE DESCRIPTION SENTINEL';const result=await pipelineEmailContext({api:async()=>({candidate_id:1,candidate_name:'Candidate',candidate_email:'candidate@example.test',job_id:2,company_id:'company',company_name:'Company',company_disclosed:true,job_title:'Role',stage:'ROUND',round_id:'stable-round',round_name:'HR Interview',round_completed:true,interview_status:'STAGE_COMPLETE_UNCONFIRMED',communication_context:'mock-hash',external_interview:{interviewerName:'Allowed Interviewer',short_description:sentinel,feedback:sentinel},contacts:[]})},{jobId:'2',viewStage:'ROUND:stable-round',short_description:sentinel,candidates:[{id:'1',short_description:sentinel,experience:'3 years'}]});
 assert.ok(!JSON.stringify(result).includes(sentinel));assert.equal(result.externalInterview.interviewerName,'Allowed Interviewer');assert.equal(result.roundId,'stable-round');assert.equal(result.roundCompleted,true);assert.equal(result.candidates[0].experience,'3 years');
});

test('composer control callbacks have no unbound application variables',()=>{const source=fs.readFileSync('src/jobmitra/static/ats_v2/interview-controls.mjs','utf8'),unbound=new Set();traverse(parse(source,{sourceType:'module'}),{ReferencedIdentifier(p){if(!p.scope.hasBinding(p.node.name)&&!['Event','URL'].includes(p.node.name))unbound.add(p.node.name);}});assert.deepEqual([...unbound],[]);});

test('missing mode details keep the preview pending; only recognized platforms are labeled',()=>{
 for(const overrides of [{interviewVenue:'',interviewMode:'In person'},{interviewMeetingLink:'',interviewMeetingId:''}])assert.ok(!render({overrides}).title.includes('is Scheduled'));
 assert.equal(render({overrides:{interviewMeetingLink:'https://meet.google.com/abc'}}).details.find(r=>r.label==='Meeting Platform').value,'Google Meet');
 assert.ok(!render({overrides:{interviewMeetingLink:'javascript:alert(1)'}}).details.find(r=>r.label==='Meeting Link').value.includes('<a'));
});
