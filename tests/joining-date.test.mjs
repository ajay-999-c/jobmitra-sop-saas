import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {joiningDateInput} from '../src/jobmitra/static/ats_v2/onboarding.mjs';
const email=fs.readFileSync('src/jobmitra/static/ats_v2/email-studio.mjs','utf8');
const code=email.slice(email.indexOf(' const correctedJoining=async'),email.indexOf(" window.addEventListener('jobmitra-joining-date-corrected'",email.indexOf(' const correctedJoining=async'))).replace('const correctedJoining=','globalThis.correctedJoining=');
function fixture(dirty){
 const notices=[],events=[],win={},doc={dispatchEvent:e=>events.push(e.type)},frame={contentDocument:null},context={jobId:'7',candidateId:'19'};frame.contentDocument=doc;let reloads=0;
 const env={doc,frame,win,context,window:{removeEventListener(){}},Event,hasEmailChanges:()=>dirty,reloadContext:async()=>{reloads++;win.JobmitraEmailContextPending=false;},notice:(_,m)=>notices.push(m)};
 vm.runInNewContext(code,env);return {...env,notices,events,reloads:()=>reloads};
}
test('native joining date picker retains exact canonical date and validation bounds',()=>{
 const html=joiningDateInput('actual','2026-12-03','2026-12-07','2026-11-30');
 assert.match(html,/type="date"/);assert.match(html,/value="2026-12-03"/);assert.match(html,/min="2026-11-30"/);assert.match(html,/max="2026-12-07"/);
 assert.ok(!joiningDateInput('actual','" onfocus="bad','2026-12-07').includes('value="" onfocus='));
});
test('a dirty email draft is preserved and blocked after its canonical joining date changes',async()=>{
 const f=fixture(true);await f.correctedJoining({detail:{jobId:'7',candidateId:'19'}});
 assert.equal(f.reloads(),0);assert.equal(f.win.JobmitraEmailContextPending,true);assert.match(f.notices[0],/unsaved edits are preserved/);assert.deepEqual(f.events,['jobmitra-context-ready']);
});
test('a pristine draft reloads canonical details without sending or changing its stage',async()=>{
 const f=fixture(false);await f.correctedJoining({detail:{jobId:'7',candidateId:'19'}});
 assert.equal(f.reloads(),1);assert.equal(f.win.JobmitraEmailContextPending,false);assert.match(f.notices[0],/canonical JD record/);
});
test('an unrelated correction cannot invalidate another candidate draft',async()=>{
 const f=fixture(true);await f.correctedJoining({detail:{jobId:'7',candidateId:'20'}});
 assert.equal(f.reloads(),0);assert.equal(f.win.JobmitraEmailContextPending,undefined);assert.equal(f.events.length,0);
});
test('reopened contextual draft key includes the latest canonical joining date',()=>{
 assert.match(email,/context\.candidateEmail,context\.joiningDate,context\.companyContacts/);
 assert.match(email,/Reload candidate details/);assert.match(email,/await reloadContext\(\)/);
});
const gmail=fs.readFileSync('src/jobmitra/static/ats_v2/gmail-send.mjs','utf8');
const refreshCode=gmail.slice(gmail.indexOf("doc.addEventListener('jobmitra-context-ready',()=>{"),gmail.indexOf("doc.addEventListener('jobmitra-attachment-change',update);"));
for(const fail of [false,true])test('Gmail refreshes only canonical date authorization context; fail='+fail,async()=>{
 let callback;const calls=[],win={},result={textContent:''},context={candidateId:'19',jobId:'7',companyId:'co',joiningDate:'2026-12-04'};
 const env={doc:{defaultView:win,addEventListener:(_,fn)=>{callback=fn;}},context,result,current:()=>true,update(){},encodeURIComponent,gmailRequest:async path=>{calls.push(path);if(fail)throw Error('Unavailable');return {candidate_id:19,job_id:7,company_id:'co',joined_on:'2026-12-04',draft_context:'fresh'};}};
 vm.createContext(env);vm.runInContext("let snapshot={joined_on:'2026-12-03',draft_context:'old'};globalThis.readSnapshot=()=>snapshot;"+refreshCode,env);
 callback();assert.equal(win.JobmitraEmailContextPending,true);await new Promise(setImmediate);
 assert.equal(calls.length,1);assert.match(calls[0],/^email-draft-context\/19\?job_id=7$/);
 assert.equal(env.readSnapshot().draft_context,fail?'old':'fresh');assert.equal(win.JobmitraEmailContextPending,fail);
 if(fail)assert.match(result.textContent,/Reload candidate details/);
});
