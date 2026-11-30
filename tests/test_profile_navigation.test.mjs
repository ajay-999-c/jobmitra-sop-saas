import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {parse} from '@babel/parser';
import traverse from '@babel/traverse';
import {createProfileNavigation} from '../src/jobmitra/static/ats_v2/profile-navigation.mjs';

function fixture(stage='SCREENING'){
 const calls=[],jd={id:'27',stage,view:'pipeline'},hostJD={hidden:false};
 const state={query:'Python Pune',filter:'here',page:3,results:[{id:'7'}]};
 const rail={scrollLeft:430,scrollTop:0},table={scrollLeft:12,scrollTop:9};
 const focus={isConnected:true,focus:options=>calls.push(['focus',options])};
 const windowRef={scrollY:650,requestAnimationFrame:callback=>callback(),scrollTo:options=>calls.push(['scroll',options]),
  JobmitraUnifiedJD:{navigationContext:()=>({...jd}),openJob:async(...args)=>{calls.push(['resetJD',...args]);return true;}},
  JobmitraUnifiedCandidate:{openProfile:(...args)=>calls.push(['profile',...args])}};
 const nav=createProfileNavigation({windowRef,hostJD,jdRoot:{activeElement:focus,querySelectorAll:()=>[rail,table]},candidateRoot:{querySelector:()=>({remove:()=>calls.push(['removeBack'])})},activate:async area=>{calls.push(['activate',area]);hostJD.hidden=area!=='jd';rail.scrollLeft=0;return true;}});
 return {nav,calls,jd,state,rail,table,hostJD};
}
test('all JD stages open Overview and return without resetting the mounted JD state',async()=>{
 for(const stage of ['POOL','CONTACT','SCREENING','COMPANY_SUBMISSION','ROUND:first','ROUND:second','SELECTED','JOINED','NOT_SELECTED','NOT_JOINED','SELECTION_CANCELLED']){
  const {nav,calls,jd,state,rail,table}=fixture(stage),before=structuredClone(state);
  await nav.openCandidate('7');
  assert.deepEqual(calls.at(-1),['profile','7','overview']);assert.equal(nav.hasJDOrigin(),true);
  await nav.backToJD();
  assert.equal(jd.stage,stage);assert.deepEqual(state,before);assert.equal(rail.scrollLeft,430);assert.equal(table.scrollTop,9);
  assert.ok(!calls.some(c=>c[0]==='resetJD'));assert.deepEqual(calls.at(-1),['scroll',{top:650,behavior:'instant'}]);
  assert.ok(calls.some(c=>c[0]==='focus'));assert.equal(nav.hasJDOrigin(),false);
 }
});
test('explicit history remains history and ordinary Candidate Desk profiles have no stale JD return',async()=>{
 const {nav,calls,hostJD}=fixture();
 await nav.openCandidate('7','history');assert.deepEqual(calls.at(-1),['profile','7','history']);
 nav.clear();assert.equal(nav.hasJDOrigin(),false);
 hostJD.hidden=true;await nav.openCandidate('8');assert.equal(nav.hasJDOrigin(),false);
 const length=calls.length;await nav.backToJD();assert.equal(calls.length,length);
});
test('if the active JD changed while hidden, return uses the captured JD and stage',async()=>{
 const {nav,calls,jd}=fixture('ROUND:first');await nav.openCandidate('7');jd.id='28';jd.stage='POOL';
 await nav.backToJD();assert.ok(calls.some(c=>c[0]==='resetJD'&&c[1]==='27'&&c[2]==='ROUND:first'));
});
test('a superseded activation does not open a profile in the wrong workspace',async()=>{
 let opened=false;const nav=createProfileNavigation({activate:async()=>false,hostJD:{hidden:true},windowRef:{JobmitraUnifiedCandidate:{openProfile:()=>{opened=true;}}}});
 await nav.openCandidate('7');assert.equal(opened,false);
});
test('the generated Candidate Overview bridge forwards explicit sections without changing the history opener',()=>{
 const source=fs.readFileSync('src/jobmitra/static/ats_v2/approved-candidate.mjs','utf8'),bridges={};
 traverse(parse(source,{sourceType:'module'}),{ObjectProperty(p){if(['openProfile','showCandidateHistory'].includes(p.node.key.name)&&p.node.value.type==='ArrowFunctionExpression')bridges[p.node.key.name]=source.slice(p.node.value.start,p.node.value.end);}});
 const calls=[],context=vm.createContext({bridge:{},showCandidateHistory:(id,section='history')=>calls.push([id,section])});
 for(const [key,value]of Object.entries(bridges))vm.runInContext('bridge.'+key+'='+value,context);
 context.bridge.openProfile('7');context.bridge.openProfile('7','resumes');context.bridge.showCandidateHistory('7');
 assert.deepEqual(calls,[['7','overview'],['7','resumes'],['7','history']]);
});
