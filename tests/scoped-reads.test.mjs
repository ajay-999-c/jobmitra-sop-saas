import test from 'node:test';
import assert from 'node:assert/strict';
import {installScopedReads} from '../src/jobmitra/static/ats_v2/scoped-reads.mjs';
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return{promise,resolve};};
const response=data=>({ok:true,status:200,json:async()=>data});
function model(){const n={readEpoch:0,people:[],companies:[],placements:[],snapshot:{candidates:[],candidate_sources:[]},api(path){return this.read(path);},histories(){return this.jobs||[];}};installScopedReads(n);return n;}
test('identical concurrent reads share a request and independent response objects',async()=>{
 const pending=deferred();let calls=0;globalThis.fetch=()=>{calls++;return pending.promise;};const n=model();
 const a=n.read('/directory'),b=n.read('/directory');assert.equal(calls,1);pending.resolve(response({items:[{id:1}]}));const [x,y]=await Promise.all([a,b]);x.items[0].id=2;assert.equal(y.items[0].id,1);assert.equal(calls,1);
});
test('a read invalidated by a mutation cannot publish its old snapshot',async()=>{
 const pending=deferred();let calls=0;globalThis.fetch=()=>++calls===1?pending.promise:Promise.resolve(response({version:2}));const n=model();const old=n.read('/record');n.readEpoch++;const current=n.read('/record');pending.resolve(response({version:1}));assert.deepEqual(await old,{version:2});assert.deepEqual(await current,{version:2});
});
test('errors remain visible, failed reads can be retried',async()=>{
 const n=model();globalThis.fetch=async()=>({ok:false,status:503,json:async()=>{throw Error();}});await assert.rejects(n.read('/record'),/unreadable response.*503/);globalThis.fetch=async()=>response({id:3});assert.deepEqual(await n.read('/record'),{id:3});
});
test('directory merges canonical IDs without loading a workspace or erasing enrichment',()=>{
 const n=model();n.people=[{id:'7',extraProfile:{hometown:'Reviewed'},resumeVersions:[{id:1}]}];n.adoptCandidates([{id:7,full_name:'Updated',skills:['Python'],is_active:true},{id:8,full_name:'New colleague',skills:[]}]);assert.equal(n.people.length,2);assert.equal(n.people[0].name,'Updated');assert.equal(n.people[0].extraProfile.hometown,'Reviewed');assert.equal(n.people[0].resumeVersions.length,1);assert.equal(n.snapshot.candidates.length,2);
});
test('candidate-only history never replaces a loaded full JD pipeline',async()=>{
 const n=model();n.jobs=[{id:'10',candidates:[1,2,3]}];n.applyState=function(s){this.jobs=s.jobs;this.people=s.candidates;this.companies=[];this.placements=[];this.emailEntries=[];};
 globalThis.fetch=async()=>response({candidates:[{id:'1',name:'Canonical'}],jobs:[{id:'10',candidates:[1]}],companies:[],resumes:[],events:[],activities:[],placements:[]});
 await n.loadCandidate('1');assert.deepEqual(n.jobs[0].candidates,[1,2,3]);assert.deepEqual(n.histories('1')[0].candidates,[1]);assert.equal(n.people[0].name,'Canonical');
});

test('an older directory row cannot overwrite a newer entity in either model',()=>{
 const n=model();n.people=[{id:'7',name:'Newest',updated:'2026-12-08T12:00:00Z'}];n.snapshot.candidates=[{id:7,full_name:'Newest',updated_at:'2026-12-08T12:00:00Z'}];n.adoptCandidates([{id:7,full_name:'Older',updated_at:'2026-12-08T11:00:00Z'}]);assert.equal(n.people[0].name,'Newest');assert.equal(n.snapshot.candidates[0].full_name,'Newest');
});

test('returning from a scoped JD restores the complete small company directory without repainting unchanged data',async()=>{
 let events=0;globalThis.window={dispatchEvent(){events++;}};const n=model();n.version=0;
 const summary={today:'2026-12-08',companies:[{id:'a',company_name:'A',is_active:true},{id:'b',company_name:'B',is_active:true}],jobs:[],placements:[]};
 globalThis.fetch=async path=>response(path.endsWith('companies-summary')?summary:{id:'a',company_name:'A',is_active:true,contacts:[],phones:[],source_ids:[],revision:'reviewed'});
 await n.loadCompanyDesk();assert.equal(n.companies.length,2);assert.equal(events,1);
 n.companies=n.companies.filter(c=>c.id==='a');await n.loadCompanyDesk();assert.equal(n.companies.length,2);assert.equal(events,1);delete globalThis.window;
});

test('a confirmed scoped JD refresh updates that cached history without dropping other JDs',()=>{
 const n={readEpoch:0,people:[],companies:[],snapshot:{},histories(){return [{jobId:'20',stage:'SELECTED'}];}};installScopedReads(n);n.candidateHistory.set('7',[{jobId:'20',stage:'SCREENING'},{jobId:'10',stage:'JOINED'}]);n.reconcileJDHistory('20');assert.deepEqual(n.histories('7'),[{jobId:'20',stage:'SELECTED'},{jobId:'10',stage:'JOINED'}]);
});
