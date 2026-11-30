import test from 'node:test';
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {gmailRequest,bindGmailSend} from '../src/jobmitra/static/ats_v2/gmail-send.mjs';

for(const status of [200,400,500]){
 test(`non-JSON HTTP ${status} is sanitized, unconfirmed and never retried`,async t=>{
  let calls=0;
  t.mock.method(globalThis,'fetch',async()=>{calls++;return new Response('Internal Server Error <private response>',{status});});
  await assert.rejects(gmailRequest('send',{reference:'same-reference'}),error=>{
   assert.equal(error.httpStatus,status);assert.equal(error.unconfirmed,true);
   assert.ok(error.message.includes('unreadable response'));
   assert.ok(!error.message.includes('Unexpected token'));assert.ok(!error.message.includes('private response'));
   return true;
  });
  assert.equal(calls,1);
 });
}
test('structured validation failures and accepted Gmail responses retain their existing semantics',async t=>{
 const responses=[new Response(JSON.stringify({detail:'Candidate context changed'}),{status:409}),new Response(JSON.stringify({status:'Accepted by Gmail',gmail_message_id:'mock-id'}))];
 t.mock.method(globalThis,'fetch',async()=>responses.shift());
 await assert.rejects(gmailRequest('send',{reference:'validation-reference'}),error=>{
  assert.equal(error.httpStatus,409);assert.equal(error.message,'Candidate context changed');assert.equal(error.unconfirmed,undefined);return true;
 });
 assert.equal((await gmailRequest('send',{reference:'accepted-reference'})).gmail_message_id,'mock-id');
});

// Only the surrounding send controls are simulated; the real adapter handles clicks.
class Element {
 constructor(){this.listeners=new Map();this.style={};this.children=[];this.value='';this.disabled=false;this.hidden=false;}
 addEventListener(name,fn){this.listeners.set(name,[...(this.listeners.get(name)||[]),fn]);}
 setAttribute(){}
 append(...children){this.children.push(...children);}
 after(element){this.inserted=element;}
 dispatchEvent(event){for(const fn of this.listeners.get(event.type)||[])fn(event);return true;}
 async click(){if(!this.disabled&&!this.hidden)for(const fn of this.listeners.get('click')||[])await fn();}
}
function composer(){
 const fields=Object.fromEntries(['candidateStatus','recipientEmail','recipientEmailHelp','emailSubject','emailBody'].map(id=>[id,new Element()]));
 fields.candidateStatus.value='jobmitra_screening';fields.recipientEmail.value='candidate@example.test';fields.emailSubject.value='Mock candidate update';
 fields.emailBody.firstElementChild={outerHTML:'<p>Mock candidate update</p>'};fields.emailBody.innerText='Mock candidate update';
 const top=new Element();let confirmations=0;
 const doc={createElement:()=>new Element(),getElementById:id=>fields[id],querySelector:selector=>selector==='.preview-top'?top:null,addEventListener(){},defaultView:{JobmitraEmailStudioCopyAllowed:()=>true,confirm:()=>{confirmations++;return true;},dispatchEvent(){}}};
 return {frame:{isConnected:true,contentDocument:doc,ownerDocument:{querySelector:()=>null}},top,fields,confirmations:()=>confirmations};
}
for(const [status,history] of [[500,'Sending'],[400,null],[500,'Accepted by Gmail']]){
 test(`non-JSON ${status} keeps Send disabled after history ${history||'unavailable'} without a second POST`,async t=>{
  const originalWindow=globalThis.window;
  globalThis.window={dispatchEvent(){}};
  t.after(()=>{if(originalWindow===undefined)delete globalThis.window;else globalThis.window=originalWindow;});
  if(!globalThis.crypto)t.mock.property(globalThis,'crypto',webcrypto);
  let posts=0,reference,historyReads=0;
  const recipient={allowed:true,candidate_id:42,candidate_name:'Mock Candidate',intended_recipient:'candidate@example.test',actual_recipient:'candidate@example.test',recipient_context:'mock-context'};
  t.mock.method(globalThis,'fetch',async(url,options)=>{
   if(url.endsWith('/status'))return new Response(JSON.stringify({enabled:true,mode:'live',deployment:'windows_office',status:'Gmail Connected'}));
   if(url.includes('/context/'))return new Response(JSON.stringify(recipient));
   if(url.endsWith('/send')){posts++;reference=JSON.parse(options.body).reference;assert.equal(options.headers['Idempotency-Key'],reference);return new Response('Internal Server Error',{status});}
   if(url.includes('/history/')){historyReads++;return new Response(JSON.stringify({items:history?[{status:history,email_reference:reference,gmail_message_id:history==='Accepted by Gmail'?'mock-accepted':null}]:[]}));}
   throw Error('Unexpected mocked request');
  });
  const c=composer();
  await bindGmailSend(c.frame,{candidateId:42,candidateName:'Mock Candidate',candidateEmail:'candidate@example.test'});
  const [,send,resend,result]=c.top.inserted.children;
  assert.equal(send.disabled,false);
  await send.click();
  assert.equal(posts,1);assert.equal(historyReads,1);assert.equal(send.disabled,true);
  await send.click();
  assert.equal(posts,1);assert.equal(c.confirmations(),1);
  assert.ok(!result.textContent.includes('Unexpected token'));
  if(history==='Accepted by Gmail')assert.ok(result.textContent.includes('mock-accepted'));
  if(!history)assert.ok(result.textContent.includes('Check email history'));
  if(history==='Sending')assert.equal(resend.hidden,true);
 });
}
