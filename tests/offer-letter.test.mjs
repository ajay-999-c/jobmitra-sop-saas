import test from 'node:test';import assert from 'node:assert/strict';
import {offerFileError,OFFER_LIMIT,offerLetterContent} from '../src/jobmitra/static/ats_v2/offer-letter.mjs';
import {sendConfirmation,emailHistoryHTML} from '../src/jobmitra/static/ats_v2/gmail-send.mjs';
import {defaultRecipients} from '../src/jobmitra/static/ats_v2/email-recipients.mjs';
test('Offer Letter uses exact approved wording, canonical fields and no invented terms',()=>{
 const values={candidateName:'Synthetic Candidate',jobPosition:'Engineer',companyName:'Synthetic Company'},get=id=>values[id]||'';
 const c=offerLetterContent({}, {get,escapeHtml:s=>s});
 assert.equal(c.subject,'Offer Letter | Engineer | Synthetic Company | Jobmitra');assert.equal(c.eyebrow,'OFFER LETTER');assert.equal(c.title,'Congratulations on Your Selection');assert.equal(c.sub,'Please find your offer letter attached for review.');assert.equal(c.statusLabel,'OFFER DETAILS');assert.equal(c.details.length,2);
 assert.equal(c.body,'Please find the attached offer letter outlining the terms of your employment. Kindly review the document and confirm your acceptance as applicable.');
 assert.equal(c.next,'Should you have any questions regarding the offer, please contact the Jobmitra team.');
 assert.ok(!JSON.stringify(c).includes('Joining date'));assert.equal(c.readinessHtml,'');
 assert.deepEqual(defaultRecipients({candidate_name:'Candidate',candidate_email:'candidate@example.test',contacts:[{id:'hr',email:'hr@example.test',is_primary:true}]},'offer_letter').map(r=>r.email),['candidate@example.test']);
});
test('attachment selection is bounded and final confirmation/history enumerate document identity',()=>{
 for(const file of [null,{name:'../offer.pdf',size:20},{name:'offer.exe',size:20},{name:'offer.pdf',size:OFFER_LIMIT+1},{name:'offer.docx',size:0}])assert.ok(offerFileError(file));
 assert.equal(offerFileError({name:'offer.pdf',size:100}), '');assert.equal(offerFileError({name:'offer.docx',size:100}), '');
 const attachment={filename:'offer.pdf',size:100,sha256:'a'.repeat(64)},confirmation=sendConfirmation({mode:'live'},[{type:'TO',email:'candidate@example.test'}],'Reviewed offer',false,[],null,attachment);
 for(const value of ['offer.pdf','100 bytes',attachment.sha256])assert.ok(confirmation.includes(value));
 const html=emailHistoryHTML([{candidate_id:1,attachment,status:'Accepted by Gmail'}],1);assert.ok(html.includes('Attachment: offer.pdf'));assert.ok(html.includes(attachment.sha256));
});
