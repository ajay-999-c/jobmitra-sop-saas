// Pure history projection; no Gmail UI or sending dependencies.
const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function emailEntries(events,now=Date.now()){
 const entries=new Map();
 // State snapshots are newest-first; results may arrive before their attempts.
 for(const event of events.filter(e=>e.event_type==='EMAIL_SEND_ATTEMPT')){const p=event.payload||event.payload_json||{};entries.set(p.email_reference,{...p,created_at:event.created_at,candidate_id:event.candidate_id,job_id:event.job_id,jd_candidate_id:event.jd_candidate_id});}
 for(const event of events.filter(e=>e.event_type==='EMAIL_SEND_RESULT')){const p=event.payload||event.payload_json||{};if(entries.has(p.email_reference))Object.assign(entries.get(p.email_reference),p);}
 return [...entries.values()].sort((a,b)=>String(a.created_at).localeCompare(String(b.created_at))).map(e=>({...e,status:e.status==='Sending'&&now-Date.parse(e.created_at)>120000?'Send outcome unknown':e.status}));
}
export function emailHistoryHTML(entries,candidateId){
 const rows=entries.filter(e=>String(e.candidate_id)===String(candidateId));if(!rows.length)return '';
 return '<section class="profile-v9-card"><h3>Email history</h3>'+rows.slice().reverse().map(e=>'<p><strong>'+escape(e.status)+' · '+(e.test_mode?'Test email':'Email')+'</strong><br>'+escape(e.subject)+'<br>'+escape(e.recipients?.map(r=>r.type+': '+(r.name?r.name+' <'+r.email+'>':r.email)).join(' · ')||'To: '+e.actual_recipient)+' · '+escape(e.sent_at||e.created_at)+(e.communication?'<br>Stage: '+escape(e.communication.selected_stage)+(e.communication.round_name?' · '+escape(e.communication.round_name):'')+' · '+escape(e.communication.intent):'')+(e.attachment?'<br>Attachment: '+escape(e.attachment.filename)+' · '+escape(e.attachment.size)+' bytes · SHA-256 '+escape(e.attachment.sha256):'')+'<br><small>Reference: '+escape(e.email_reference)+(e.gmail_message_id?' · Gmail: '+escape(e.gmail_message_id):'')+'</small></p>').join('')+'</section>';
}
