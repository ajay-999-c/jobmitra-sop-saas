import test from 'node:test';
import assert from 'node:assert/strict';
import {formatExperienceYears} from '../src/jobmitra/static/ats_v2/candidate-format.mjs';
import {experienceLabel} from '../src/jobmitra/static/ats_v2/jd-clean.mjs';
import {deadlineRowTone} from '../src/jobmitra/static/ats_v2/jd-dashboard.mjs';

test('experience is a presentation-only maximum-two-decimal value without trailing zeroes',()=>{
 for(const [input,expected]of [[0.6666666666666666,'0.67 yr'],[1.1666666666666667,'1.17 yr'],['2.500000000','2.5 yr'],['5.000000000','5 yr'],[0,'0 yr'],[null,'Not recorded']])assert.equal(formatExperienceYears(input),expected);
 const person=Object.freeze({experience_months:8,experience_years:8/12});assert.equal(experienceLabel(person),'0.67 yr');assert.equal(person.experience_years,8/12);
 assert.equal(experienceLabel({experience_years:14/12}),'1.17 yr');assert.equal(formatExperienceYears('invalid'),'Not recorded');
});
test('row tones map existing deadline results without calculating new deadlines or statuses',()=>{
 for(const [key,tone]of [['track','track'],['due','due'],['overdue','overdue'],['filled','track'],['unset','unset']])assert.equal(deadlineRowTone('ACTIVE',{key}),tone);
 for(const status of ['CLOSED','ON_HOLD','DRAFT'])for(const key of ['overdue','due','track','unset'])assert.equal(deadlineRowTone(status,{key}),'neutral');
});
