import test from 'node:test';
import {parse} from '@babel/parser';
import traverse from '@babel/traverse';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {directoryQuery,candidateResult} from '../src/jobmitra/static/ats_v2/candidate-directory.mjs';
import {candidateDeskMarkup} from '../scripts/v12-candidate-layout.mjs';

test('combined query preserves every existing matching and directory filter',()=>{
 const values={query:'Python SQL',location:'Pune',expMin:'3',expMax:'8',minSalary:'30000',maxSalary:'60000',salaryPeriod:'MONTHLY',salaryBasis:'CTC',sort:'registered',notice:'30',availability:'Available',directoryPeriod:'CUSTOM',directoryFrom:'2026-11-01',directoryTo:'2026-11-30',directorySource:'FOUNDIT_PASTE'};
 const root={getElementById:id=>({value:values[id]??'',checked:!['unknownSalary','includeInactive'].includes(id)})};
 const q=directoryQuery(root,'all',2,50);
 assert.deepEqual(Object.fromEntries(q),{keywords:'Python SQL',identity_lookup:'true',match:'ALL',salary_period:'MONTHLY',salary_basis:'CTC',sort:'registered',page:'2',page_size:'50',period:'CUSTOM',include_inactive:'false',location:'Pune',experience_min:'3',experience_max:'8',salary_min:'30000',salary_max:'60000',max_notice_days:'30',source:'FOUNDIT_PASTE',include_unknown_experience:'true',include_unknown_salary:'false',include_unknown_notice:'true',availability:'AVAILABLE',date_from:'2026-11-01',date_to:'2026-11-30'});
});

test('server result keeps salary precision, canonical IDs and profile attachments',()=>{
 const base={resumeVersions:[{id:7}],parsedVersions:[{id:8}],extraProfile:{hometown:'Indore'}};
 const result=candidateResult({id:4294967299,full_name:'Synthetic',expected_salary_inr:'12345.6789',expected_salary_period:'MONTHLY',expected_salary_basis:'CTC',is_active:1,availability:'AVAILABLE'},base);
 assert.equal(result.id,'4294967299');assert.equal(result.salary.amount,'12345.6789');assert.equal(result.availability,'Available');assert.equal(result.resumeVersions,base.resumeVersions);assert.equal(result.extraProfile,base.extraProfile);
});

test('only five candidate navigation tabs; search form and full profile remain in one directory',()=>{
 const source=readFileSync(new URL('../Jobmitra_Unified_Workspace_V12_Companies_Integrated (1).html',import.meta.url),'utf8');
 let markup;traverse(parse(source.match(/<script>([\s\S]*)<\/script>/)[1]),{AssignmentExpression(p){if(p.node.left.object?.name==='candidateShadow'&&p.node.left.property?.name==='innerHTML')markup=p.node.right.value;}});
 const output=candidateDeskMarkup(markup);
 const nav=output.slice(output.indexOf('<div aria-label="Candidate Desk sections"'),output.indexOf('<section class="hidden" id="poolView">'));
 assert.deepEqual([...nav.matchAll(/data-tab="([^"]+)"/g)].map(m=>m[1]),['dashboard','candidates','paste','pool','resumes']);
 assert.ok(!nav.includes('more-tabs'));assert.ok(!output.includes('id="searchView"'));assert.ok(!output.includes('id="resetBtn"'));
 const directory=output.slice(output.indexOf('id="candidatesView"'),output.indexOf('id="resumesView"'));
 for(const id of ['searchForm','query','location','notice','availability','salaryBasis','resultsList','detailPanel','candidateProfileScreen'])assert.ok(directory.includes(`id="${id}"`),id);
});
