import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';
import {renderSelectionEmail} from '../src/jobmitra/static/ats_v2/selection-email.mjs';
test('approved celebratory email preserves wording, emojis, review and disclosure with escaped context',()=>{
 const template=fs.readFileSync('src/jobmitra/static/ats_v2/selection-email.html','utf8');
 const result=renderSelectionEmail(template,{name:'Synthetic &lt;Candidate&gt;',company:'Synthetic Client',role:'Engineer',location:'Test City'});
 for(const text of ['Congratulations on your selection!','🎉','🌟','white-space:nowrap','Google Review','recruitment facilitator','Synthetic Client','Test City'])assert.ok(result.includes(text));
 assert.ok(!result.includes('{{'));assert.ok(!result.includes('Actual Joining Date'));
});
