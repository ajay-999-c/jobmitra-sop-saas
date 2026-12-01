import test from 'node:test';
import assert from 'node:assert/strict';
import {jdDetailsHTML,installJDDetails} from '../src/jobmitra/static/ats_v2/jd-details.mjs';

const jd={id:7,title:'Already in header',location:'Already visible',salary_min_inr:40000,salary_max_inr:80000,salary_period:'MONTHLY',salary_basis:'CTC',experience_min:0,experience_max:2.5,qualification:'Graduate',work_mode:'HYBRID',company_contact_id:'contact',skills:['SQL','C++'],full_jd:'Responsibilities\nMaintain systems <securely>\n'+('Long description. '.repeat(1000))+'END OF JD',requirement_notes:'Weekend availability'};
test('all saved requirement fields render read-only without repeating the summary or inventing fields',()=>{
 const html=jdDetailsHTML(jd,[{id:'contact',name:'Synthetic HR',email:'hr@example.test'}]);
 for(const text of ['₹40,000 – ₹80,000 / month · CTC','0 – 2.5 years','Graduate','Hybrid','Synthetic HR','hr@example.test','SQL','C++','Maintain systems &lt;securely&gt;','END OF JD','Weekend availability'])assert.ok(html.includes(text),text);
 assert.ok(!/<(?:input|textarea|select|button)\b/.test(html));
 for(const text of ['Already in header','Already visible','Employment Type'])assert.ok(!html.includes(text));
});
test('empty optional fields are hidden, zero/single-ended amounts retained, and source text escaped',()=>{
 assert.equal(jdDetailsHTML(null),'');
 assert.match(jdDetailsHTML({id:1}),/No additional JD details recorded/);
 let html=jdDetailsHTML({id:1,salary_min_inr:0,experience_max:0});
 assert.ok(html.includes('From ₹0'));assert.ok(html.includes('Up to 0 years'));assert.ok(!html.includes('month'));assert.ok(!html.includes('Required Skills'));
 html=jdDetailsHTML({id:1,salary_max_inr:1000000,salary_period:'ANNUAL',salary_basis:'GROSS',full_jd:'<script>alert("x")</script>',skills:['<img src=x onerror=alert(1)>']});
 assert.ok(html.includes('Up to ₹10,00,000 / year · Gross'));assert.ok(!html.includes('<script>'));assert.ok(!html.includes('<img'));
 assert.ok(jdDetailsHTML({...jd,qualification:'Long qualification '.repeat(30)}).includes('jd-detail jd-detail-long"><dt>Educational Qualifications'));
});
test('contact selection uses the saved JD contact and preserves historical snapshots',()=>{
 const contacts=[{id:'other',name:'Unrelated HR'},{id:'contact',name:'Current HR'}];
 assert.ok(!jdDetailsHTML({...jd,company_contact_id:null},contacts).includes('Unrelated HR'));
 const html=jdDetailsHTML({...jd,company_contact_name_snapshot:'Historical HR'},contacts);
 assert.ok(html.includes('Historical HR'));assert.ok(!html.includes('Current HR'));
});
function fixture(){
 const label={textContent:''},attributes={},button={hidden:true,setAttribute(k,v){attributes[k]=v;},querySelector:()=>label,addEventListener(_,fn){this.click=fn;}};
 let writes=0,value='';const panel={hidden:true,scrollTop:0,replaceChildren(){value='';},get innerHTML(){return value;},set innerHTML(v){value=v;writes++;}};
 const root={getElementById:id=>id==='viewJDDetailsBtn'?button:panel};
 return {controller:installJDDetails(root),button,panel,label,attributes,writes:()=>writes};
}
test('expansion preserves stage/filter state, uses saved refreshes and collapses on every JD switch',()=>{
 const f=fixture();f.controller.update(jd);assert.equal(f.panel.hidden,true);assert.equal(f.writes(),0);assert.equal(f.label.textContent,'View JD');
 f.button.click();assert.equal(f.panel.hidden,false);assert.equal(f.attributes['aria-expanded'],'true');assert.equal(f.label.textContent,'Hide JD');assert.ok(f.panel.innerHTML.includes('END OF JD'));
 f.controller.update(jd);assert.equal(f.writes(),1,'stage navigation does not rebuild identical details');
 f.controller.update({...jd,full_jd:'Latest saved description'});assert.ok(f.panel.innerHTML.includes('Latest saved description'));assert.ok(!f.panel.innerHTML.includes('END OF JD'));
 f.button.click();assert.equal(f.panel.hidden,true);assert.equal(f.attributes['aria-expanded'],'false');
 f.button.click();f.panel.scrollTop=200;f.controller.update({id:8,full_jd:'Other JD'});assert.equal(f.panel.hidden,true);assert.equal(f.panel.innerHTML,'');assert.equal(f.panel.scrollTop,0);
 f.button.click();assert.ok(f.panel.innerHTML.includes('Other JD'));assert.ok(!f.panel.innerHTML.includes('Latest saved description'));
 f.controller.update(jd);assert.equal(f.panel.hidden,true,'returning to another JD also starts collapsed');
 f.controller.update(null);assert.equal(f.button.hidden,true);f.button.click();assert.equal(f.panel.hidden,true);
});
test('details are hidden outside the pipeline and never change the supplied canonical record',()=>{
 const f=fixture(),before=JSON.stringify(jd);f.controller.update(jd);f.button.click();
 f.controller.update(jd,false);assert.equal(f.button.hidden,true);assert.equal(f.panel.hidden,true);
 f.controller.update(jd,true);assert.equal(f.button.hidden,false);assert.equal(f.panel.hidden,false);
 assert.equal(JSON.stringify(jd),before);
});
