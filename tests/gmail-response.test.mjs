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
 constructor(){this.listeners=new Map();this.style={};this.children=[];this.value='';this.textContent='';this.disabled=false;this.hidden=false;}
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
for(const state of ['disabled','misconfigured','non_json'])test('draft recipients remain editable when Gmail is '+state,async t=>{
 const c=composer();let editors=0;const calls=[];
 t.mock.method(globalThis,'fetch',async(url,options)=>{
  calls.push(url);assert.equal(options.method,'GET');
  if(url==='/api/v12/email-draft-context/42?job_id=17')return new Response(JSON.stringify({candidate_id:42,candidate_name:'Mock Candidate',job_id:17,company_id:'company',contacts:[],draft_context:'canonical'}));
  assert.equal(url,'/api/v12/gmail/status');
  return state==='non_json'?new Response('Internal Server Error',{status:500}):new Response(JSON.stringify({enabled:false,status:state==='disabled'?'Gmail Disabled':'Gmail Unavailable',detail:state==='misconfigured'?'Deployment is not authorized.':undefined}));
 });
 await bindGmailSend(c.frame,{candidateId:42,candidateName:'Mock Candidate',jobId:17,companyId:'company'},{createEditor:()=>{editors++;return {error:()=>'',selectTemplate(){},get:()=>[],setLocked(){}};}});
 const [status,send,,result]=c.top.inserted.children;
 assert.equal(editors,1);assert.equal(send.disabled,true);await send.click();assert.equal(c.confirmations(),0);
 assert.equal(calls.length,2);assert.ok(!result.textContent.includes('Unexpected token'));
 assert.ok(status.textContent.includes(state==='disabled'?'Disabled':'Unavailable'));
});
test('stale draft identity never installs recipients or enables sending',async t=>{
 const c=composer();let editors=0;
 t.mock.method(globalThis,'fetch',async url=>new Response(JSON.stringify(url.includes('email-draft-context')?{candidate_id:99,candidate_name:'Other Candidate'}:{enabled:true,status:'Gmail Connected',mode:'live'})));
 await bindGmailSend(c.frame,{candidateId:42,candidateName:'Mock Candidate'},{createEditor:()=>{editors++;}});
 const [,send,,result]=c.top.inserted.children;
 assert.equal(editors,0);assert.equal(send.disabled,true);assert.match(result.textContent,/context changed/);
});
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
   if(url.includes('/email-draft-context/'))return new Response(JSON.stringify({candidate_id:42,candidate_name:'Mock Candidate',candidate_email:'candidate@example.test',job_id:null,company_id:null,draft_context:'mock-context',contacts:[]}));
   if(url.endsWith('/review')){const proposed=JSON.parse(options.body);return new Response(JSON.stringify({recipients:proposed.recipients,warnings:[],review_digest:'mock-review'}));}
   if(url.endsWith('/send')){posts++;reference=JSON.parse(options.body).reference;assert.equal(options.headers['Idempotency-Key'],reference);return new Response('Internal Server Error',{status});}
   if(url.includes('/history/')){historyReads++;return new Response(JSON.stringify({items:history?[{status:history,email_reference:reference,gmail_message_id:history==='Accepted by Gmail'?'mock-accepted':null}]:[]}));}
   throw Error('Unexpected mocked request');
  });
  const c=composer();
  await bindGmailSend(c.frame,{candidateId:42,candidateName:'Mock Candidate',candidateEmail:'candidate@example.test'},{createEditor:()=>({get:()=>[{type:'TO',name:'Mock Candidate',email:recipient.actual_recipient,source:'candidate',contact_id:null}],error:()=>'',setLocked(){},selectTemplate(){}})});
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

for(const mode of ['accepted','changed_during_review','cancelled']){
 test(`final recipient/content review ${mode} never sends an unconfirmed or stale draft`,async t=>{
  const originalWindow=globalThis.window;globalThis.window={dispatchEvent(){}};
  t.after(()=>{if(originalWindow===undefined)delete globalThis.window;else globalThis.window=originalWindow;});
  const c=composer(),rows=[{type:'TO',name:'Candidate',email:'candidate@example.test',source:'candidate',contact_id:null},{type:'BCC',name:'Manual contact',email:'manual@example.test',source:'manual',contact_id:null}];
  let reviews=0,posts=0,confirmation='';
  c.frame.contentDocument.defaultView.confirm=text=>{confirmation=text;return mode!=='cancelled';};
  t.mock.method(globalThis,'fetch',async(url,options)=>{
   if(url.endsWith('/status'))return new Response(JSON.stringify({enabled:true,mode:'live',status:'Gmail Connected'}));
   if(url.includes('/email-draft-context/'))return new Response(JSON.stringify({candidate_id:42,candidate_name:'Mock Candidate',job_id:null,company_id:null,draft_context:'canonical-snapshot'}));
   const body=JSON.parse(options.body);
   if(url.endsWith('/review')){reviews++;if(mode==='changed_during_review')c.fields.emailSubject.value='Changed during review';return new Response(JSON.stringify({recipients:body.recipients,warnings:['Confirm manual address authorization'],review_digest:'reviewed-content'}));}
   if(url.endsWith('/send')){posts++;assert.deepEqual(body.recipients,rows);assert.equal(body.review_digest,'reviewed-content');assert.equal(body.acknowledge_recipient_risk,true);assert.equal(body.html,c.fields.emailBody.firstElementChild.outerHTML);assert.equal(body.plain,c.fields.emailBody.innerText);return new Response(JSON.stringify({status:'Accepted by Gmail',email_reference:body.reference,gmail_message_id:'mock-review'}));}
   throw Error('Unexpected mocked request');
  });
  await bindGmailSend(c.frame,{candidateId:42,candidateName:'Mock Candidate',candidateEmail:'candidate@example.test'},{createEditor:()=>({get:()=>rows,error:()=>'',setLocked(){},selectTemplate(){}})});
  const [,send,,result]=c.top.inserted.children;await send.click();assert.equal(reviews,1);
  if(mode==='accepted'){assert.equal(posts,1);assert.ok(confirmation.includes('Bcc: Manual contact <manual@example.test>'));assert.ok(confirmation.includes('Confirm manual address authorization'));assert.ok(result.textContent.includes('mock-review'));await send.click();assert.equal(posts,1);}
  else{assert.equal(posts,0);if(mode==='changed_during_review'){assert.equal(confirmation,'');assert.ok(result.textContent.includes('draft changed'));}else assert.equal(result.textContent,'Nothing sent.');}
 });
}
