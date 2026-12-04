import fs from 'node:fs';
import crypto from 'node:crypto';
import {parse} from '@babel/parser';
const reference='Jobmitra_Onboarding_Placement_Payment_Tracking (1).html';
const raw=fs.readFileSync(reference);
if(crypto.createHash('sha256').update(raw).digest('hex')!=='b20f957b36af75c2bfb35171a7db41eb4dc1427baa89f92de38e9fead14b948a')throw Error('Approved onboarding reference changed');
const html=raw.toString('utf8'),definition=html.match(/const docDefs=(\[[\s\S]*?\]);/)[1];
const node=parse('const docs='+definition).program.body[0].declarations[0].init;
const docs=node.elements.map(row=>row.elements.map(value=>{if(!['StringLiteral','BooleanLiteral'].includes(value.type))throw Error('Only literal document definitions are supported');return value.value;}));
if(docs.length!==13)throw Error('Approved 13-document list changed');
const outputs={
 'src/jobmitra/modules/ats_v2/onboarding_documents.json':JSON.stringify(docs,null,2)+'\n',
 'src/jobmitra/static/ats_v2/onboarding-documents.mjs':'// Exact approved categories, names and applicability flags. No upload workflow.\nexport const documents='+JSON.stringify(docs)+';\n',
 'src/jobmitra/static/ats_v2/onboarding.css':html.match(/<style>([\s\S]*?)<\/style>/)[1].replaceAll(':root',':host')+'\n:host{display:block;--ink:#243348;--muted:#718096;--line:#dfe5ed;font:13px Arial,sans-serif}.panel{display:block!important;border:1px solid #dfe5ed;margin:12px 0;border-radius:8px;padding:16px}.workspace{min-width:0}.detail{min-width:0}.step-name>.step-state{display:block;margin-top:4px}button{cursor:pointer}.join-form{display:flex;gap:12px;flex-wrap:wrap} .step.done,.step.done:hover{background:#eaf7ef;border-color:#b8ddc5}.step.done .step-name,.step-state.done{color:#187349}.step.current:not(.done){background:#fff1f2;border-color:#edb6be}.step.active{outline:1px solid #d51d28;outline-offset:1px}.step-icon.closed{background:#fff0f2;border-color:#e7adb4;color:#ac2634}.step[data-state=closed]{background:#fff3f4;border-color:#edc4c9}.outcome-label{font-size:12px;color:#526579}.outcome-label.closed{color:#ad2332;font-weight:650}.offer-actions{display:flex;flex-wrap:wrap;gap:7px;margin:8px 0}.offer-error{color:#a52332!important}.offer-meta{overflow-wrap:anywhere} .onboarding-error{color:#ae2430} [hidden]{display:none!important}\n'
};
for(const[path,value]of Object.entries(outputs)){if(process.argv.includes('--check')){if(fs.readFileSync(path,'utf8')!==value)throw Error('Stale generated onboarding asset: '+path);}else fs.writeFileSync(path,value);}
console.log('Approved onboarding reference and generated assets verified.');
