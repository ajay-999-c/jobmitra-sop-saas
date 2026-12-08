import fs from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';

import {copyEmailContent,installEmailCopy} from '../src/jobmitra/static/ats_v2/email-clipboard.mjs';
const source=fs.readFileSync('src/jobmitra/static/ats_v2/email-studio.mjs','utf8');
function fixture(mode){
 const handlers=new Map(),clipboard={'text/plain':'Previous subject','text/html':'<b>Previous subject</b>'},selection={rangeCount:0,removeAllRanges(){},addRange(){}};
 const win={Blob,focus(){},getSelection:()=>selection,navigator:{},addEventListener:(name,fn)=>handlers.set(name,fn),removeEventListener:name=>handlers.delete(name)};
 const active={focus(){this.restored=true;}},doc={defaultView:win,activeElement:active,body:{append(){}},createElement:()=>({style:{},focus(){doc.focusedCopyNode=true;},remove(){}}),createRange:()=>({selectNodeContents(){}}),execCommand:()=>{
  if(mode==='blocked')return false;
  if(mode!=='no-event')handlers.get('copy')({clipboardData:{clearData(){for(const key of Object.keys(clipboard))delete clipboard[key];},setData:(k,v)=>{clipboard[k]=v;},getData:k=>clipboard[k]},preventDefault(){},stopImmediatePropagation(){}});
  return true;
 }};
 if(mode==='modern'){doc.execCommand=()=>false;win.ClipboardItem=class{constructor(data){this.data=data;}};win.navigator.clipboard={write:async([item])=>{for(const [k,v] of Object.entries(item.data))clipboard[k]=await v.text();}};}
 return{copy:copyEmailContent,doc,clipboard,handlers,active};
}
for(const mode of ['http','modern'])test('copies actual formatted body instead of a stale subject: '+mode,async()=>{
 const f=fixture(mode);assert.equal(await f.copy(f.doc,'<table>Approved body</table>','Approved body'),true);assert.equal(f.clipboard['text/plain'],'Approved body');assert.equal(f.clipboard['text/html'],'<table>Approved body</table>');assert.equal(f.handlers.size,0);assert.ok(f.active.restored);assert.ok(f.doc.focusedCopyNode);
});
for(const mode of ['blocked','no-event'])test('never claims success without clipboard delivery: '+mode,async()=>{
 const f=fixture(mode);assert.equal(await f.copy(f.doc,'<table>Approved body</table>','Approved body'),false);assert.equal(f.clipboard['text/plain'],'Previous subject');assert.equal(f.handlers.size,0);
});
test('copies subject alone without adding email HTML',async()=>{const f=fixture('http');assert.equal(await f.copy(f.doc,null,'Approved subject'),true);assert.equal(f.clipboard['text/plain'],'Approved subject');assert.equal(f.clipboard['text/html'],undefined);});
test('rich copy never falls back to a plain-only write when HTML is unsupported',async()=>{
 const f=fixture('no-event');let plainCalls=0;f.doc.defaultView.navigator.clipboard={writeText:async()=>{plainCalls++;}};
 assert.equal(await f.copy(f.doc,'<table>Body</table>','Body'),false);assert.equal(plainCalls,0);assert.equal(f.clipboard['text/plain'],'Previous subject');
});
test('denied modern clipboard reports failure and restores the originating control',async()=>{
 const f=fixture('modern');f.doc.defaultView.navigator.clipboard.write=async()=>{throw Error('Denied');};
 assert.equal(await f.copy(f.doc,'<table>Body</table>','Body'),false);assert.ok(f.active.restored);assert.equal(f.handlers.size,0);
});
test('overlapping async copies cannot replace a pending body with a later subject',async()=>{
 const f=fixture('modern');let release;f.doc.defaultView.navigator.clipboard.write=()=>new Promise(resolve=>{release=resolve;});
 const first=f.copy(f.doc,'<table>Body</table>','Body');assert.equal(await f.copy(f.doc,null,'Later subject'),false);release();assert.equal(await first,true);
 assert.equal(await f.copy(f.doc,null,'Next intentional subject'),false); // Modern fixture has no plain-text writer.
 f.doc.execCommand=()=>{f.handlers.get('copy')({clipboardData:{clearData(){},setData:(k,v)=>f.clipboard[k]=v,getData:k=>f.clipboard[k]},preventDefault(){},stopImmediatePropagation(){}});return true;};
 assert.equal(await f.copy(f.doc,null,'Next intentional subject'),true);
});
test('a successful plain-body copy clears the previous rich subject payload',async()=>{
 const f=fixture('http');assert.equal(await f.copy(f.doc,null,'Body only'),true);assert.deepEqual(f.clipboard,{'text/plain':'Body only'});
});
test('unsupported HTML delivery cannot silently produce a plain-body fallback',async()=>{
 const f=fixture('http');f.doc.execCommand=()=>{f.handlers.get('copy')({clipboardData:{clearData(){for(const k of Object.keys(f.clipboard))delete f.clipboard[k];},setData:(k,v)=>{if(k!=='text/html')f.clipboard[k]=v;},getData:k=>f.clipboard[k]},preventDefault(){},stopImmediatePropagation(){}});return true;};
 assert.equal(await f.copy(f.doc,'<table>Body</table>','Body'),false);assert.equal(f.clipboard['text/plain'],undefined);assert.ok(f.active.restored);
});
test('blocked content validation replaces a stale subject-success notice',async()=>{
 let click;const button={addEventListener:(_,fn)=>{click=fn;}},notice={textContent:'Subject copied.'};
 const doc={querySelectorAll:selector=>selector==='[id="bodyCopy"]'?[button]:[],getElementById:()=>notice};
 installEmailCopy(doc,{emailIds:['bodyCopy'],subjectIds:[],plainIds:[],allowed:()=>false});
 await click({preventDefault(){},stopImmediatePropagation(){}});assert.match(notice.textContent,/Email body was not copied/);assert.match(notice.textContent,/previously copied subject/);
});
test('duplicate copy IDs fail closed rather than bind a different copy action',()=>{
 const buttons=[{},{ }],notice={};const doc={querySelectorAll:()=>buttons,getElementById:()=>notice};
 installEmailCopy(doc,{emailIds:['copyEmail'],subjectIds:[],plainIds:[]});assert.ok(buttons.every(b=>b.disabled));assert.match(notice.textContent,/Duplicate/);
});
test('contextual drafts distinguish historical stages sharing the same template',async()=>{
 const keys=[],node={querySelector:()=>({textContent:'Email Studio'}),addEventListener(){},shadowRoot:{addEventListener(){}}};
 const window={JobmitraUnified:{},addEventListener(){}},document={getElementById:()=>node,addEventListener(){}};
 const ctx=vm.createContext({window,document,loadCandidateEmail:async(...args)=>{keys.push(args[3]);return false;}});
 vm.runInContext(source.slice(source.indexOf('export function installContextualEmail')).replace('export ',''),ctx);
 ctx.installContextualEmail({run:fn=>fn()},'',async(_,value)=>({...value,status:'jobmitra_screening',candidateId:'1'}));
 for(const viewStage of ['CONTACT','SCREENING'])await window.JobmitraUnified.openEmailStudio({jobId:'1',viewStage,candidates:[{id:'1'}]});
 assert.equal(keys.length,2);assert.notEqual(keys[0],keys[1]);
});

test('an obsolete iframe load cannot populate a newer candidate draft',async()=>{
 const loader=source.slice(source.indexOf('async function load(frame,html)'),source.indexOf('export async function loadCandidateEmail'));
 const context=vm.createContext({pendingLoads:new WeakMap(),loadSerial:0});vm.runInContext(loader,context);
 const frame={},first=context.load(frame,'<html><head></head><body>First candidate</body></html>'),oldHandler=frame.onload;
 const token1=frame.srcdoc.match(/content="(\d+)"/)[1];
 const second=context.load(frame,'<html><head></head><body>Second candidate</body></html>'),token2=frame.srcdoc.match(/content="(\d+)"/)[1];
 assert.equal(await first,null);assert.notEqual(token1,token2);
 let resolved=false;second.then(()=>{resolved=true;});
 frame.contentDocument={querySelector:()=>({content:token1})};oldHandler();frame.onload();await Promise.resolve();assert.equal(resolved,false);
 const latest={querySelector:()=>({content:token2})};frame.contentDocument=latest;frame.onload();assert.equal(await second,latest);
});

test('standalone copy validates content independently while send retains recipient validation',()=>{
 assert.ok(source.includes('const allowed=doc.defaultView.JobmitraEmailContentCopyAllowed||'));
 const start=source.indexOf(' const validated=win.JobmitraEmailStudioCopyAllowed;'),end=source.indexOf('\n let editedWhileConnecting',start);
 const win={JobmitraEmailStudioCopyAllowed:()=>true,JobmitraDraftRecipientsValid:()=>false};
 vm.runInNewContext(source.slice(start,end),{win,doc:{},notice(){}});
 assert.equal(win.JobmitraEmailContentCopyAllowed(),true);assert.equal(win.JobmitraEmailStudioCopyAllowed(),false);
 win.JobmitraEmailContextPending=true;assert.equal(win.JobmitraEmailContentCopyAllowed(),false);
});

test('accepted pipeline mail refreshes its own JD rather than the full workspace snapshot',async()=>{
 const handlers=new Map(),node={querySelector:()=>({textContent:'Email Studio'}),addEventListener(){},shadowRoot:{addEventListener(){}}};
 const window={JobmitraUnified:{},addEventListener:(name,fn)=>handlers.set(name,fn)},document={getElementById:()=>node,addEventListener(){}};
 const calls=[],ctx=vm.createContext({window,document,loadCandidateEmail:async()=>false});
 vm.runInContext(source.slice(source.indexOf('export function installContextualEmail')).replace('export ',''),ctx);
 ctx.installContextualEmail({run:fn=>fn(),refreshJD:async id=>calls.push('job:'+id),loadCandidate:async(id,options)=>{assert.equal(options.notify,true);calls.push('candidate:'+id);},refresh:async()=>calls.push('all')},'',async(_,x)=>x);
 await handlers.get('jobmitra-email-history-update')({detail:{jobId:'7'}});assert.deepEqual(calls,['job:7']);
 await handlers.get('jobmitra-email-history-update')({detail:{candidateId:'9'}});assert.deepEqual(calls,['job:7','candidate:9']);
});
test('manual selection loading blocks copying and an obsolete completion cannot replace a new draft',async()=>{
 const start=source.indexOf(" doc.getElementById('candidateStatus').addEventListener('change',async()=>{"),end=source.indexOf(" doc.getElementById('notSelectedQuick')",start);
 let handler,release,refreshed=0;const select={value:'selected',addEventListener:(_,fn)=>{handler=fn;}},doc={getElementById:()=>select},frame={contentDocument:doc},win={JobmitraEmailStudio:{refreshContext:()=>{refreshed++;}}};
 vm.runInNewContext('let contextEpoch=0;'+source.slice(start,end),{doc,frame,win,context:null,selection:()=>new Promise(resolve=>{release=resolve;}),notice(){}});
 const first=handler();assert.equal(win.JobmitraEmailContextPending,true);select.value='joined';await handler();assert.equal(win.JobmitraEmailContextPending,false);release();await first;assert.equal(refreshed,0);
 select.value='selected';const second=handler();assert.equal(win.JobmitraEmailContextPending,true);release();await second;assert.equal(refreshed,1);assert.equal(win.JobmitraEmailContextPending,false);
});
