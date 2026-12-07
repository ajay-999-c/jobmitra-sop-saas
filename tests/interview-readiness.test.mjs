import fs from 'node:fs';
import vm from 'node:vm';
import {spawnSync} from 'node:child_process';
import test from 'node:test';
import assert from 'node:assert/strict';
import {contextualEmailDocument} from '../src/jobmitra/static/ats_v2/email-context.mjs';

const reference=fs.readFileSync('Jobmitra_Unified_Workspace_V12_Companies_Integrated (1).html','utf8');
const approved=JSON.parse(reference.match(/const EMAIL_STUDIO_DOCUMENT=("(?:\\.|[^"\\])*");/)[1]);
const corrected=contextualEmailDocument(approved);
const logo=approved.match(/const LOGO_DATA_URL = '(data:image\/jpeg;base64,[^']+)';/)[1];
const helper=corrected.slice(corrected.indexOf('function companyInterviewReadinessHtml'),corrected.indexOf('    let submissionSeq'));
const renderer=corrected.slice(corrected.indexOf('function stageContent'),corrected.indexOf('function updateStageFields'));
const heading='Interview Readiness Guidelines';
const intro='Please ensure you are fully prepared and interview-ready.';
const instructions=[
 ['Technical Setup','Stable internet and clear audio.'],
 ['Interview Environment','Choose a quiet, distraction-free place with good lighting and a clean, professional background.'],
 ['Professional Appearance','Wear formal attire and be well-groomed.'],
 ['Interview Readiness','Be ready and join the interview 5–10 minutes early.'],
];
const plain=html=>html.replace(/<[^>]+>/g,' ').replace(/\s+/g,' ').trim();

function render(status,{round='Custom Portfolio Interview',mode='Online',confirmed=true,completed=false,state='SCHEDULED'}={}){
 const fields={candidateStatus:status,candidateName:'Synthetic Candidate',jobPosition:'Synthetic Engineer',companyName:'Synthetic Company',jobLocation:'Test City',roundName:round,interviewMode:mode,interviewDate:'2030-01-01',interviewTime:'10:00',technicalDate:'2030-01-01',technicalTime:'10:00',finalDate:'2030-01-01',finalTime:'10:00',f2fDate:'2030-01-01',f2fTime:'10:00',f2fVenue:'Synthetic Office',interviewVenue:'Synthetic Office',interviewMeetingLink:'https://meet.google.com/synthetic',technicalMeetingLink:'https://meet.google.com/synthetic',finalMeetingLink:'https://meet.google.com/synthetic'};
 const get=id=>fields[id]||'',escapeHtml=value=>String(value??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
 const context={roundCompleted:completed,attendanceConfirmed:completed,interviewStatus:state};
 const scope=vm.createContext({window:{JobmitraDraftRecipients:()=>[{type:'TO',source:'candidate',email:'synthetic@example.test'}]},$:id=>({checked:id==='interviewScheduleConfirmed'?confirmed:id==='interviewAttendanceConfirmed'&&completed}),get,val:(id,fallback)=>escapeHtml(get(id)||fallback),escapeHtml,integratedContext:context,completedCustom:()=>status==='custom_round'&&completed,discloseCompany:s=>!['jobmitra_screening','screening_completed','screening_cleared','not_selected'].includes(s),joinDateTime:(date,time)=>date&&time?date+' '+time:'',formatDate:x=>x,formatTime:x=>x,formatWeekday:()=> 'Tuesday',formatNumericDate:x=>x,getMeetingUrl:(id='interviewMeetingLink')=>get(id),companyRecipient:()=> 'Synthetic HR',LOGO_DATA_URL:logo,WEBSITE_URL:'https://www.jobmitra.com/',REVIEW_URL:'https://g.page/review'});
 vm.runInContext(helper+'\n'+renderer,scope);
 const data={status,name:fields.candidateName,role:fields.jobPosition,company:fields.companyName,location:fields.jobLocation};
 const content=scope.stageContent(data),html=scope.makeEmailHTML(data,content);
 return {content,html,subject:content.subject,plain:plain(html)};
}

function assertGuidelines(draft){
 assert.equal(draft.html.split('>'+heading+'<').length-1,1,'exactly one guidelines heading');
 assert.ok(draft.html.includes('>'+intro+'<'));
 for(const [label,text] of instructions)assert.ok(draft.html.includes(`<strong>${label}:</strong> ${text}</li>`),label+' exact wording');
 const index=draft.html.indexOf('>'+heading+'<');
 assert.ok(index>draft.html.indexOf(draft.content.statusLabel));
 assert.ok(index<draft.html.indexOf(draft.content.body));
 if(draft.content.next)assert.ok(index<draft.html.indexOf(draft.content.next));
 assert.ok(index<draft.html.indexOf('Warm regards,'));
}

for(const status of ['interview_scheduled','technical_interview','final_completed','custom_round']){
 for(const state of ['PENDING','SCHEDULED','RESCHEDULED'])test(`${status}: exact online guidelines survive dynamic ${state.toLowerCase()} rendering`,()=>{
  assertGuidelines(render(status,{state,confirmed:state!=='PENDING'}));
 });
}
for(const round of ['Interview Round 1','Interview Round 2','L1 Interview','L2 Interview','HR Interview','Final Interview','Custom Portfolio Interview'])test('online guidelines are independent of round name: '+round,()=>assertGuidelines(render('custom_round',{round})));
for(const status of ['round1_completed','round2_completed','screening_completed','not_selected','selected','offer_received','joined'])test('excluded template has no readiness section: '+status,()=>assert.ok(!render(status).html.includes(heading)));
test('completed custom round omits guidelines even when its last mode was online',()=>assert.ok(!render('custom_round',{completed:true}).html.includes(heading)));
test('face-to-face and telephone retain their own guidance without online technical instructions',()=>{
 for(const [status,mode] of [['custom_round','In person'],['f2f_company','In person'],['custom_round','Telephone']]){
  const draft=render(status,{mode});assert.ok(!draft.html.includes('Stable internet and clear audio.'));assert.ok(!draft.html.includes('join the interview 5–10 minutes early.'));
  assert.ok(draft.html.includes(mode==='In person'?'Confirm the venue and plan your travel in advance.':'Keep your phone charged, with stable network coverage and clear audio.'));
 }
});
test('backend MIME preserves the reviewed scheduling and rescheduling HTML and exact guidelines',()=>{
 const drafts=['SCHEDULED','RESCHEDULED'].map(state=>render('custom_round',{state}));
 const python=`import sys,json,base64
from types import SimpleNamespace
from uuid import uuid4
from email import policy
from email.parser import BytesParser
from jobmitra.modules.email_studio.gmail_service import message,approved_logo
rows=[]
for d in json.load(sys.stdin):
 raw=message(SimpleNamespace(gmail_sender='sender@example.test',gmail_mode='live'),SimpleNamespace(template_id='custom_round',**d),uuid4(),recipient='synthetic@example.test')
 m=BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw))
 rows.append({'html':m.get_body(preferencelist=('html',)).get_content(),'plain':m.get_body(preferencelist=('plain',)).get_content(),'subject':str(m['Subject'])})
print(json.dumps({'rows':rows,'logo':approved_logo()}))`;
 const run=spawnSync('.venv/bin/python',['-c',python],{env:{...process.env,PYTHONPATH:'src'},input:JSON.stringify(drafts.map(({subject,html,plain})=>({subject,html,plain}))),encoding:'utf8',maxBuffer:2*1024*1024});
 assert.equal(run.status,0,run.stderr);
 const result=JSON.parse(run.stdout);
 result.rows.forEach((row,index)=>{const draft=drafts[index];assert.equal(row.html.trim(),draft.html.replaceAll(result.logo,'cid:jobmitra-logo').trim());assert.equal(row.plain.trim(),draft.plain);assert.equal(row.subject.replace(/\s+/g,' '),draft.subject.replace(/\s+/g,' '));for(const [label,text] of instructions)assert.ok(row.plain.includes(label+': '+text));});
});

test('Offer Letter uses the actual approved renderer without joining-date or interview content',()=>{
 const draft=render('offer_letter');assert.equal(draft.content.details.length,2,'Position and Company are not duplicated');
 for(const text of ['OFFER LETTER','Congratulations on Your Selection','Please find your offer letter attached for review.','OFFER DETAILS','Synthetic Engineer','Synthetic Company','Please find the attached offer letter outlining the terms of your employment.'])assert.ok(draft.plain.includes(text),text);
 for(const text of ['Interview Readiness Guidelines','Meeting Link','Confirmed joining date','Salary'])assert.ok(!draft.plain.includes(text),text);
 assert.ok(draft.html.includes('Warm regards,'));
});
