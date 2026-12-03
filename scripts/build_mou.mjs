// Immutable supplied references; generated integration contains no contractual edits.
import fs from 'node:fs';
import crypto from 'node:crypto';
const check=process.argv.includes('--check');
const references={
 'Jobmitra_MoU_Fillable_Template.html':'fbf60920c868a508930f7fc3e538471a8171a45a189fe449961413f323132636',
 'Jobmitra_MoU_PDF_Template.html':'1f6ff7b74d00afbad4730a2f061816175203e74aa0cc8d28cb2e5d92ad9dd506'
};
const source={};
for(const [path,hash] of Object.entries(references)){const bytes=fs.readFileSync(path);if(crypto.createHash('sha256').update(bytes).digest('hex')!==hash)throw Error('MoU reference changed: '+path);source[path]=bytes.toString('utf8');}
let ui=source['Jobmitra_MoU_Fillable_Template.html'];
const css=ui.match(/<style>([\s\S]*?)<\/style>/)[1];
ui=ui.replace(/<style>[\s\S]*?<\/style>/,'<link rel="stylesheet" href="/static/ats-v2/mou-workspace.css">').replace(/<script\b[\s\S]*?<\/script>/g,'');
ui=ui.replace('<body>','<body data-job-id="{{ job_id }}" data-candidate-id="{{ candidate_id }}">');
ui=ui.replace('<input id="reviewed" type="checkbox">','<input id="reviewed" type="checkbox" required>');
ui=ui.replace('<div class="actions"><button type="button" id="reset-reference">Reset reference values</button><button type="button" class="primary" id="download" disabled>Download filled HTML</button></div>',`<label class="confirm"><input id="authorized" type="checkbox" required><span>I confirm this candidate is authorized for contractual employment with e-Friend Technologies.</span></label>
<div class="actions"><button type="button" id="preview-pdf">Preview PDF</button><button type="button" id="download-pdf">Download PDF</button><button type="submit" class="primary" id="attach-email">Generate &amp; Attach to Email</button></div>`);
ui=ui.replace('Standalone template preview only. Final paginated PDF generation and Gmail attachment will use the existing Jobmitra portal backend.','Preview is an unsaved draft. Final PDF versions are preserved; nothing is sent until confirmed in Email Studio.');
ui=ui.replace('</main>','</main><section class="panel history-panel"><h2>MoU History</h2><div id="mou-history"></div></section>');
ui=ui.replace('</body>','<script type="module" src="/static/ats-v2/mou-workspace.mjs"></script></body>');
const outputs={
 'src/jobmitra/templates/v12/mou.html':ui,
 'src/jobmitra/templates/v12/mou-document.html':source['Jobmitra_MoU_PDF_Template.html'],
 'src/jobmitra/static/ats_v2/mou-workspace.css':css+'\n.history-panel{margin:0 20px 20px}.history-panel p{display:flex;gap:12px;flex-wrap:wrap;align-items:center}.actions{flex-wrap:wrap}#status{white-space:pre-wrap}[hidden]{display:none!important}\n'
};
for(const [path,value] of Object.entries(outputs)){if(check){if(fs.readFileSync(path,'utf8')!==value)throw Error('Stale MoU asset: '+path);}else fs.writeFileSync(path,value);}
console.log('MoU references and integrated assets verified.');
