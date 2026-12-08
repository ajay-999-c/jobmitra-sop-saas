// Correct the canonical fact only. Financial history and recruitment stages stay intact.
import {joiningDateInput,styleDialog} from './onboarding.mjs';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const open=new Map();
export async function editJoiningDate(native,jobId,candidateId){
 const key=String(jobId)+':'+String(candidateId);if(open.has(key)){open.get(key)?.focus();return;}
 open.set(key,null);let dialog;
 try{
  const base='/api/v12/approved/jobs/'+encodeURIComponent(jobId)+'/candidates/'+encodeURIComponent(candidateId)+'/joining-date';
  const initial=await native.api(base);let preview=initial,epoch=0,busy=false,closed=false,timer,submitted=null;
  dialog=document.createElement('dialog');dialog.setAttribute('aria-label','Edit Joining Date');
  dialog.innerHTML='<form><h3>Edit Joining Date</h3><p>'+esc(initial.candidate_name)+' · '+esc(initial.job_title)+'</p><label>Actual Joining Date'+joiningDateInput('actual',initial.joined_on)+'</label><label>Recorded by · declared name<input name="actor" required minlength="2" maxlength="120" autocomplete="name"></label><label>Correction reason<textarea name="reason" required minlength="5" maxlength="2000"></textarea></label><p data-derived></p><div data-conflicts role="status"></div><label data-review hidden><input type="checkbox" name="reviewed"> I reviewed these conflicts. Preserve the agreed due dates and original financial records.</label><p>Only the actual date is corrected. Joined status, onboarding progress and original confirmation remain unchanged. No email is sent.</p><p role="alert"></p><div><button type="button" data-cancel>Cancel</button> <button type="submit" disabled>Save Joining Date</button></div></form>';
  styleDialog(dialog);open.set(key,dialog);const form=dialog.querySelector('form'),input=form.elements.actual,save=dialog.querySelector('[type=submit]'),alert=dialog.querySelector('[role=alert]');
  const end=()=>{closed=true;epoch++;clearTimeout(timer);dialog.close();dialog.remove();open.delete(key);};
  const show=()=>{dialog.querySelector('[data-derived]').textContent='Invoice eligibility: '+(preview.invoice_eligibility_on||'Outside calendar range')+' · Follow-up: '+(preview.follow_up_on||'Outside calendar range');dialog.querySelector('[data-conflicts]').innerHTML=preview.conflicts.map(c=>'<p>'+esc(c)+'</p>').join('');dialog.querySelector('[data-review]').hidden=!preview.conflicts.length;save.disabled=!initial.ready||input.value===initial.joined_on||!input.validity.valid||busy;};
  if(!initial.ready)alert.textContent='The reviewed joining-date correction migration is required. No database changes have been made.';
  show();
  input.addEventListener('input',()=>{clearTimeout(timer);const ticket=++epoch;save.disabled=true;form.elements.reviewed.checked=false;submitted=null;if(!input.validity.valid)return;timer=setTimeout(async()=>{try{const next=await native.api(base+'?'+new URLSearchParams({proposed:input.value}));if(closed||ticket!==epoch)return;preview=next;show();if(initial.ready)alert.textContent='';}catch(error){if(!closed&&ticket===epoch)alert.textContent=error.message;}},200);});
  for(const name of ['actor','reason','reviewed'])form.elements[name].addEventListener('input',()=>{submitted=null;});
  dialog.querySelector('[data-cancel]').onclick=()=>{if(!busy)end();};dialog.addEventListener('cancel',event=>{event.preventDefault();if(!busy)end();});
  form.onsubmit=async event=>{event.preventDefault();if(busy||save.disabled||!form.reportValidity())return;if(preview.conflicts.length&&!form.elements.reviewed.checked){alert.textContent='Review and acknowledge the financial date conflicts first.';return;}
   busy=true;form.inert=true;save.disabled=true;
   try{await native.authorize();if(!submitted)submitted={idempotency_key:native.key({},'joining-date'),expected_joined_on:initial.joined_on,expected_financial_context:preview.expected_financial_context,joined_on:input.value,actor_name:form.elements.actor.value.trim(),reason:form.elements.reason.value.trim(),conflicts_reviewed:form.elements.reviewed.checked,confirmed:true};
    const result=await native.api(base,submitted,'PATCH',form);end();
    // Notify before refreshing views so dirty contextual drafts cannot send stale facts.
    window.dispatchEvent(new CustomEvent('jobmitra-joining-date-corrected',{detail:{jobId:String(jobId),candidateId:String(candidateId),oldDate:initial.joined_on,newDate:result.joined_on}}));
    await native.refreshJD(jobId,{force:true});
    await native.loadCandidate(candidateId,{notify:true});
    native.companyDeskSignature=null;
    if(!document.getElementById('companiesHost')?.hidden)window.dispatchEvent(new Event('jobmitra-company-update'));
   }catch(error){if(!closed)alert.textContent=error.message;}finally{busy=false;if(!closed){form.inert=false;show();}}
  };
  document.body.append(dialog);dialog.showModal();input.focus();
 }catch(error){open.delete(key);dialog?.remove();throw error;}
}
