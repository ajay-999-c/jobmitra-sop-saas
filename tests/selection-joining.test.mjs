import test from 'node:test';import assert from 'node:assert/strict';
globalThis.window={addEventListener(){},dispatchEvent(){}};globalThis.document={querySelector:()=>null};
const {native}=await import('../src/jobmitra/static/ats_v2/approved-api.mjs');
test('selection omits date and uses audited direct progression when not at the final stage',async()=>{
 const calls=[],old=globalThis.prompt;globalThis.prompt=()=>{throw Error('Selection must not prompt for a date');};
 try{const n={...native,authorize:async()=> 'Declared employee',key:()=> 'reference',api:async(...args)=>{calls.push(args);}};
 for(const nextStage of ['ROUND','SELECTED'])await n.outcome({id:'7',workflowVersion:2},{linkId:9,stageCode:'ROUND',stageId:'round',nextStage},'SELECT',{});
 assert.ok(calls[0][0].endsWith('/advance-to'));assert.equal(calls[0][1].destination_stage,'SELECTED');assert.equal(calls[0][1].expected_round_id,'round');
 assert.ok(calls[1][0].endsWith('/outcome'));assert.ok(!('effective_on' in calls[1][1]));
 }finally{globalThis.prompt=old;}
});
test('joining uses an explicitly selected date and never silently defaults today',async()=>{
 const calls=[];const n={...native,authorize:async()=> 'Employee',key:()=> 'reference',chooseJoiningDate:async()=> '2026-12-04',api:async(...args)=>calls.push(args)};
 await n.outcome({id:'7',workflowVersion:2},{linkId:9,stageCode:'SELECTED'},'JOIN',{});
 assert.equal(calls[0][1].effective_on,'2026-12-04');assert.match(calls[0][1].confirmation_evidence,/explicitly confirmed/);
});
