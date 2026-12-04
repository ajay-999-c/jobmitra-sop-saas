import test from 'node:test';import assert from 'node:assert/strict';
import {documents} from '../src/jobmitra/static/ats_v2/onboarding-documents.mjs';
import {documentRequestContent} from '../src/jobmitra/static/ats_v2/onboarding-email.mjs';
import {onboardingProgress} from '../src/jobmitra/static/ats_v2/jd-clean.mjs';
test('fixed document request preserves all thirteen ordered entries, categories and applicability',()=>{
 assert.equal(documents.length,13);assert.equal(documents.filter(d=>d[2]).length,3);
 const content=documentRequestContent({}, {get:id=>({candidateName:'Synthetic Candidate',jobPosition:'Engineer',companyName:'Synthetic Client'})[id]||'',escapeHtml:s=>s.replaceAll('&','&amp;'),documents});
 assert.equal((content.body.match(/<li>/g)||[]).length,13);for(const d of documents)assert.ok(content.body.includes(d[1].replaceAll('&','&amp;')));
 assert.ok(!content.body.includes('upload'));assert.ok(content.body.includes('confirm the secure submission method'));
});
test('onboarding completion is based on accepted email facts and actual confirmed joining',()=>{
 const c={linkId:9,selectionOutcome:'PENDING_JOINING'},rows=[{jd_candidate_id:9,template_id:'selected',status:'Sending'},{jd_candidate_id:8,template_id:'document_request',status:'Accepted by Gmail'}];
 assert.deepEqual(onboardingProgress(c,rows).done,[false,false,false,false]);rows.push({jd_candidate_id:9,template_id:'selected',status:'Accepted by Gmail'});
 assert.equal(onboardingProgress(c,rows).label,'Document request pending');
 assert.equal(onboardingProgress({...c,selectionOutcome:'NOT_JOINED'},rows).label,'Not Joined');
});
