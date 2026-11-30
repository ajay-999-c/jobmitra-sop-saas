import {test} from 'node:test';
import assert from 'node:assert/strict';
import {yearsToMonths,uniqueSkills,finishRegistration} from '../src/jobmitra/static/ats_v2/candidate-registration.mjs';
import {contactIdentity,installCandidateIdentity} from '../src/jobmitra/static/ats_v2/candidate-identity.mjs';

test('decimal years become whole months; existing month representations round-trip without loss',()=>{
 assert.equal(yearsToMonths(''),null);assert.equal(yearsToMonths('2.5'),30);assert.equal(yearsToMonths('2.25'),27);assert.equal(yearsToMonths('2.1'),25);
 for(let n=0;n<=1200;n++)assert.equal(yearsToMonths(String(n/12)),n);
 for(const invalid of ['-1','Infinity','NaN','100.1'])assert.throws(()=>yearsToMonths(invalid));
});
test('skill tags deduplicate and contact validation does not attempt local matching',()=>{
 assert.deepEqual(uniqueSkills(['Python','python',' SQL ','','SQL']),['Python','SQL']);
 assert.deepEqual(contactIdentity('+91 98765-43210','CHECK@example.test'),{phone:'+91 98765-43210',email:'CHECK@example.test'});
 assert.deepEqual(contactIdentity('123','bad@'),{phone:null,email:null});
});
function node(){return{children:[],setAttribute(){},append(...n){this.children.push(...n);},replaceChildren(){this.children=[];},textContent:''};}
function input(name,value){return{name,value,addEventListener(){},removeEventListener(){}};}
test('one shared contact checker blocks confirmed duplicates, changed contacts and lookup failures',async()=>{
 globalThis.document={createElement:()=>node()};const calls=[];let reply={matches:[]},error=false;
 const phone=input('mobile','9876543210'),email=input('email','check@example.test'),host=node();
 const guard=installCandidateIdentity({native:{async api(...args){calls.push(args);if(error)throw Error('offline');return reply;}},form:{getAttribute(){return null;}},phone,email,host,profile(){}});
 assert.deepEqual(await guard.errors(),[]);assert.equal(calls[0][0],'/api/v12/approved/candidates/identity-matches');
 reply={matches:[{id:7,full_name:'Synthetic',matched_fields:['phone']}]};assert.equal((await guard.errors())[0].field,'mobile');
 phone.value='';email.value='bad';assert.deepEqual(await guard.errors(),[]);assert.equal(calls.length,2);
 phone.value='9876543210';error=true;assert.match((await guard.errors())[0].message,/retry/);
 guard.dispose();
});
test('typing is debounced and a changed contact cannot reuse a pending no-match result',async()=>{
 globalThis.document={createElement:()=>node()};const phone=input('mobile','9876543210'),email=input('email',''),host=node();let calls=0,release;
 const native={async api(){calls++;return {matches:[]};}};
 const guard=installCandidateIdentity({native,form:{getAttribute(){return null;}},phone,email,host,profile(){}});
 guard.changed();phone.value='9876543211';guard.changed();email.value='next@example.test';guard.changed();
 await new Promise(resolve=>setTimeout(resolve,350));assert.equal(calls,1);
 native.api=()=>new Promise(resolve=>release=resolve);
 const checked=guard.errors();phone.value='9876543212';guard.changed();release({matches:[]});
 assert.match((await checked)[0].message,/changed/);guard.dispose();
});

test('registration, resume and attachment retries resume after the last confirmed step',async()=>{
 const state={};let created=0,uploaded=0,attached=0,finished=0;
 const steps={register:async()=>{created++;return 72;},upload:async()=>{if(++uploaded===1)throw Error('upload unavailable');},attach:async()=>{if(++attached===1)throw Error('attachment unavailable');},finish:async()=>{finished++;}};
 await assert.rejects(finishRegistration(state,steps),/upload/);assert.equal(state.id,'72');
 await assert.rejects(finishRegistration(state,steps),/attachment/);assert.equal(state.uploaded,true);
 assert.equal(await finishRegistration(state,steps),'72');assert.deepEqual([created,uploaded,attached,finished],[1,2,2,1]);
 await finishRegistration(state,steps);assert.deepEqual([created,uploaded,attached,finished],[1,2,2,2]);
});
test('attaching a duplicate candidate uses its existing identity without registration or resume writes',async()=>{
 const state={id:'19',uploaded:true};let attached=0;
 await finishRegistration(state,{register:async()=>{throw Error('must not create');},upload:async()=>{throw Error('must not upload');},attach:async id=>{assert.equal(id,'19');attached++;},finish:async()=>{}});
 assert.equal(attached,1);
});
