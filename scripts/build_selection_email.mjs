import fs from 'node:fs';import crypto from 'node:crypto';
const reference='Jobmitra_Selection_Confirmation_Template (4).html',raw=fs.readFileSync(reference);
if(crypto.createHash('sha256').update(raw).digest('hex')!=='98d0d1b580fef588df203aca399bfbd5f6e663c5f20e1b5707ae4708d17ba6c7')throw Error('Approved selection reference changed');
const html=raw.toString('utf8'),css=html.match(/<style>([\s\S]*?)<\/style>/)[1],body=html.match(/<body style="([^"]*)">([\s\S]*?)<\/body>/);
const path='src/jobmitra/static/ats_v2/selection-email.html',value='<div style="'+body[1]+'"><style>'+css+'</style>'+body[2]+'</div>\n';
if(process.argv.includes('--check')){if(fs.readFileSync(path,'utf8')!==value)throw Error('Stale selection email asset');}else fs.writeFileSync(path,value);
console.log('Approved selection email verified.');
