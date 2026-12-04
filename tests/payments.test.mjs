import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';
import {money,rupees} from '../src/jobmitra/static/ats_v2/payments.mjs';
test('money display uses exact integer paise without binary floating point',()=>{
 assert.equal(money('10001'),'₹100.01');assert.equal(money('10000000000000'),'₹1,00,00,00,00,000.00');assert.equal(rupees('1500000'),'15000.00');assert.equal(money(null),'Not confirmed');
});
test('payment modules remain lazy and prototype includes no business records in application modules',()=>{
 const integration=fs.readFileSync('src/jobmitra/static/ats_v2/jd-clean.mjs','utf8');assert.ok(integration.includes("await import('./payments.mjs')"));assert.ok(!integration.includes("import {openPayments}"));
 const css=fs.readFileSync('src/jobmitra/static/ats_v2/payments.css','utf8');for(const state of ['NOT_DUE','DUE_SOON','OVERDUE','PAID'])assert.ok(css.includes('tr[data-status='+state+']>td'));
});
