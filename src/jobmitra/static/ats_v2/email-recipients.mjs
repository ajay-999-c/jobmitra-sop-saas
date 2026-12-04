// Draft-only recipients. Canonical identities are checked again by Gmail /review.
const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const companyTemplates=new Set(['candidate_submission','f2f_company']);
export function recipientError(rows){
 if(!rows.length||!rows.some(r=>r.type==='TO'))return 'Add at least one To recipient.';
 const seen=new Set();
 for(const r of rows){
  const email=r.email.trim().toLowerCase(),parts=email.split('@'),local=parts[0],domain=parts[1];
  if(parts.length!==2||email.length>254||local.length>64||!local||local.startsWith('.')||local.endsWith('.')||local.includes('..')||!/^[a-z0-9.!#$%&'*+/=?^_`{|}~-]+$/i.test(local)||!domain?.includes('.')||!domain.split('.').every(label=>/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(label))||!/\.[a-z]{2,}$/i.test(domain))return 'Enter one valid email address for each recipient.';
  if(!['TO','CC','BCC'].includes(r.type))return 'Choose To, Cc or Bcc for every recipient.';
  if(seen.has(email))return 'Remove duplicate recipients across To, Cc and Bcc.';
  seen.add(email);
 }
 return '';
}
export function defaultRecipients(snapshot,template){
 if(companyTemplates.has(template)){
  const contact=snapshot.contacts.find(c=>c.is_primary&&c.email)||snapshot.contacts.find(c=>c.email);
  return contact?[{type:'TO',source:'company_contact',contact_id:contact.id,name:contact.name,email:contact.email}]:[];
 }
 return snapshot.candidate_email?[{type:'TO',source:'candidate',contact_id:null,name:snapshot.candidate_name,email:snapshot.candidate_email}]:[];
}
export function createRecipientEditor(doc,snapshot,onChange){
 const host=doc.createElement('section'),style=doc.createElement('style'),drafts=new Map();let template=doc.getElementById('candidateStatus').value,rows=[],locked=false;
 host.className='draft-recipients';host.setAttribute('aria-label','Email recipients');
 style.textContent='.draft-recipients{margin:12px 0;padding:14px;border:1px solid #e5eaf1;border-radius:10px;background:white}.draft-recipient{display:grid;grid-template-columns:75px minmax(110px,1fr) minmax(180px,2fr) auto;gap:8px;margin:8px 0}.draft-recipients input,.draft-recipients select{min-width:0;width:100%;box-sizing:border-box;padding:9px;border:1px solid #dce3ed;border-radius:7px}.draft-recipient-actions{display:flex;gap:8px;flex-wrap:wrap}.draft-recipients p{font-size:12px;color:#607086;margin:8px 0}.draft-recipients [role=alert]{color:#b71924}@media(max-width:650px){.draft-recipient{grid-template-columns:75px 1fr}.draft-recipient input[type=email]{grid-column:1/-1}}';doc.head.append(style);
 for(const selector of ['.recipient-row','#recipientEmailHelp','#companyContactPanel']){const old=doc.querySelector(selector);if(old)old.style.display='none';}
 doc.querySelector('.preview-top').after(host);
 const get=()=>rows.map(r=>({...r,email:r.email.trim().toLowerCase(),name:r.name.trim()}));
 function changed(){
  const error=recipientError(get()),hint=host.querySelector('[data-recipient-error]');if(hint)hint.textContent=error;
  const field=doc.getElementById('recipientEmail');field.value=get().find(r=>r.type==='TO')?.email||'';field.dispatchEvent(new Event('input',{bubbles:true}));
  onChange();
 }
 function render(){
  host.innerHTML='<strong>Recipients</strong><p>Names and addresses are editable for this draft only.</p>'+rows.map((r,i)=>`<div class="draft-recipient" data-recipient-row="${i}"><select aria-label="Recipient ${i+1} type" data-recipient-field="type">${['TO','CC','BCC'].map(k=>`<option value="${k}" ${r.type===k?'selected':''}>${k==='TO'?'To':k==='CC'?'Cc':'Bcc'}</option>`).join('')}</select><input aria-label="Recipient ${i+1} name" data-recipient-field="name" maxlength="130" value="${escape(r.name)}" placeholder="Name"><input type="email" aria-label="Recipient ${i+1} email" data-recipient-field="email" maxlength="254" value="${escape(r.email)}" placeholder="Email address"><button type="button" class="secondary-btn compact-btn" data-remove-recipient="${i}" aria-label="Remove recipient ${i+1}">Remove</button></div>`).join('')+`<div class="draft-recipient-actions"><button type="button" class="secondary-btn compact-btn" data-add-candidate>Add Candidate</button><button type="button" class="secondary-btn compact-btn" data-add-contact>Add Contact Person</button><button type="button" class="secondary-btn compact-btn" data-add-manual>Add Recipient</button><select aria-label="Choose company contact" data-contact-choice hidden><option value="">Choose company contact</option>${snapshot.contacts.filter(c=>c.email).map(c=>`<option value="${escape(c.id)}">${escape(c.name)} — ${escape(c.email)}</option>`).join('')}</select></div><p data-recipient-error role="alert"></p><p>To and Cc addresses are visible to other recipients. Verify confidentiality before sharing. Bcc addresses are hidden.</p>`;
  host.querySelector('[data-add-candidate]').disabled=!snapshot.candidate_email;
  host.querySelector('[data-add-contact]').disabled=!snapshot.contacts.some(c=>c.email);
  if(['mou','offer_letter'].includes(template)){host.querySelector('.draft-recipient-actions').style.display='none';host.querySelector('p').textContent='This document is sent exclusively to this candidate’s registered address.';host.querySelector('p:last-child').textContent='The saved PDF and canonical candidate recipient are verified again before sending.';}setLocked(locked);changed();
 }
 function setLocked(value){locked=value;value=value||['mou','offer_letter'].includes(template);host.querySelectorAll('input,select,button').forEach(el=>{el.disabled=value;});if(!value){host.querySelector('[data-add-candidate]').disabled=!snapshot.candidate_email;host.querySelector('[data-add-contact]').disabled=!snapshot.contacts.some(c=>c.email);}}
 function add(row){rows.push(row);render();}
 host.addEventListener('input',event=>{const field=event.target.dataset.recipientField;if(!field)return;const row=rows[Number(event.target.closest('[data-recipient-row]').dataset.recipientRow)];row[field]=event.target.value;if(field==='email'){row.source='manual';row.contact_id=null;}changed();});
 host.addEventListener('change',event=>{if(event.target.dataset.recipientField==='type'){const row=rows[Number(event.target.closest('[data-recipient-row]').dataset.recipientRow)];row.type=event.target.value;changed();}if(event.target.matches('[data-contact-choice]')&&event.target.value){const c=snapshot.contacts.find(c=>c.id===event.target.value);if(c)add({type:'TO',name:c.name,email:c.email,source:'company_contact',contact_id:c.id});}});
 host.addEventListener('click',event=>{const b=event.target.closest('button');if(!b||b.disabled)return;const d=b.dataset;if(d.removeRecipient!==undefined){rows.splice(Number(d.removeRecipient),1);render();}else if(d.addCandidate!==undefined)add({type:'TO',name:snapshot.candidate_name,email:snapshot.candidate_email,source:'candidate',contact_id:null});else if(d.addContact!==undefined){const select=host.querySelector('[data-contact-choice]');select.hidden=false;select.focus();}else if(d.addManual!==undefined)add({type:'TO',name:'',email:'',source:'manual',contact_id:null});});
 const selectTemplate=next=>{drafts.set(template,rows);template=next;rows=(['mou','offer_letter'].includes(next)?null:drafts.get(next))||defaultRecipients(snapshot,next);render();};
 rows=defaultRecipients(snapshot,template);doc.defaultView.JobmitraDraftRecipients=get;doc.defaultView.JobmitraDraftRecipientsValid=()=>{const error=recipientError(get());if(error)host.querySelector('[data-recipient-error]').textContent=error;return !error;};render();
 return {get,selectTemplate,setLocked,error:()=>recipientError(get())};
}
