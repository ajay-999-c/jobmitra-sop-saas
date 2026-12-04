import test from 'node:test';import assert from 'node:assert/strict';
import {documents} from '../src/jobmitra/static/ats_v2/onboarding-documents.mjs';
import {documentRequestContent} from '../src/jobmitra/static/ats_v2/onboarding-email.mjs';
import {onboardingProgress} from '../src/jobmitra/static/ats_v2/jd-clean.mjs';
import {onboardingStepStates,updateOnboardingSteps} from '../src/jobmitra/static/ats_v2/onboarding-progress.mjs';
test('fixed document request preserves all thirteen ordered entries, categories and applicability',()=>{
 assert.equal(documents.length,13);assert.equal(documents.filter(d=>d[2]).length,3);
 const content=documentRequestContent({}, {get:id=>({candidateName:'Synthetic Candidate',jobPosition:'Engineer',companyName:'Synthetic Client'})[id]||'',escapeHtml:s=>s.replaceAll('&','&amp;'),documents});
 assert.equal((content.body.match(/<li>/g)||[]).length,13);for(const d of documents)assert.ok(content.body.includes(d[1].replaceAll('&','&amp;')));
 assert.ok(!content.body.includes('upload'));assert.ok(content.body.includes('confirm the secure submission method'));
});
test('accepted saved steps remain green and checked when viewing later steps or reloading',()=>{
 const ctx={selection_outcome:'PENDING_JOINING',step:2,completed:[true,true,false,false]};
 for(const view of [0,2,3]){const states=onboardingStepStates(ctx,view);assert.deepEqual(states.map(s=>s.state),['done','done','current','upcoming']);assert.deepEqual(states.slice(0,2).map(s=>s.icon),['✓','✓']);}
 assert.equal(onboardingStepStates(JSON.parse(JSON.stringify(ctx)),2)[0].label,'Completed');
});
test('navigation cannot fabricate completion and closure is distinct from actual joining',()=>{
 const ctx={selection_outcome:'PENDING_JOINING',step:3,completed:[false,false,false,false]};
 assert.ok(onboardingStepStates(ctx,3).every(s=>!s.done));
 for(const outcome of ['NOT_JOINED','SELECTION_CANCELLED']){const states=onboardingStepStates({...ctx,selection_outcome:outcome},3);assert.equal(states[3].state,'closed');assert.equal(states[3].icon,'×');assert.ok(states.every(s=>!s.current&&!s.done));}
 assert.deepEqual(onboardingStepStates({...ctx,selection_outcome:'JOINED_CONFIRMED',completed:[false,false,false,true]},3).map(s=>s.state),['upcoming','upcoming','upcoming','done']);
});
test('live email-history refresh updates visual classes and icons, not just completion text',()=>{
 const buttons=Array.from({length:4},()=>{const elements={'.step-icon':{},'.step-state':{}},classes=new Set();return {dataset:{},classList:{toggle:(name,enabled)=>enabled?classes.add(name):classes.delete(name)},classes,setAttribute(name,value){this[name]=value;},removeAttribute(name){delete this[name];},querySelector:s=>elements[s]};});
 const root={querySelectorAll:()=>buttons},ctx={selection_outcome:'PENDING_JOINING',step:0,completed:[false,false,false,false]};updateOnboardingSteps(root,ctx,0);
 updateOnboardingSteps(root,{...ctx,completed:[true,false,false,false]},0);
 assert.ok(buttons[0].classes.has('done'));assert.equal(buttons[0].querySelector('.step-icon').textContent,'✓');assert.equal(buttons[0].querySelector('.step-state').className,'step-state done');assert.equal(buttons[1]['aria-current'],'step');
});
test('onboarding completion is based on accepted email facts and actual confirmed joining',()=>{
 const c={linkId:9,selectionOutcome:'PENDING_JOINING'},rows=[{jd_candidate_id:9,template_id:'selected',status:'Sending'},{jd_candidate_id:8,template_id:'document_request',status:'Accepted by Gmail'}];
 assert.deepEqual(onboardingProgress(c,rows).done,[false,false,false,false]);rows.push({jd_candidate_id:9,template_id:'selected',status:'Accepted by Gmail'});
 assert.equal(onboardingProgress(c,rows).label,'Document request pending');
 assert.equal(onboardingProgress({...c,selectionOutcome:'NOT_JOINED'},rows).label,'Not Joined');
});
