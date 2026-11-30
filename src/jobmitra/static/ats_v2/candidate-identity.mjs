// One contact-check controller for manual and pasted registrations. Matching stays server-side.
export function contactIdentity(phone,email){
 const p=String(phone||'').trim(),e=String(email||'').trim();
 return {phone:/^[0-9+() .-]+$/.test(p)&&p.replace(/\D/g,'').length>=8&&p.replace(/\D/g,'').length<=15?p:null,email:/^[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+$/.test(e)?e:null};
}
export function installCandidateIdentity({native,form,phone,email,host,profile,attach=null}){
 let epoch=0,timer,key='',pending=null,matches=[],failed=false,disposed=false;
 host.setAttribute('role','status');host.setAttribute('aria-live','polite');
 function show(list){
  matches=list||[];host.replaceChildren();
  if(!matches.length)return;
  const title=document.createElement('strong');title.textContent='A candidate with these contact details already exists.';host.append(title);
  for(const person of matches){const line=document.createElement('div');const info=document.createElement('span');info.textContent=[person.full_name,person.candidate_code,person.phone,person.email].filter(Boolean).join(' · ');const open=document.createElement('button');open.type='button';open.className='btn tiny outline';open.textContent='View Existing Profile';open.onclick=()=>{if(form.getAttribute('aria-busy')!=='true')profile(String(person.id));};line.append(info,open);if(attach){const add=document.createElement('button');add.type='button';add.className='btn tiny primary';add.textContent='Add Existing Candidate to JD';add.onclick=()=>{if(form.getAttribute('aria-busy')!=='true')void attach(String(person.id));};line.append(add);}host.append(line);}
 }
 async function check(force=false){
  clearTimeout(timer);const identity=contactIdentity(phone.value,email.value),next=JSON.stringify(identity);
  if(!force&&key===next)return pending;
  key=next;const token=++epoch;failed=false;show([]);
  if(!identity.phone&&!identity.email){pending=null;return;}
  host.textContent='Checking existing candidates…';
  pending=(async()=>{try{const data=await native.api('/api/v12/approved/candidates/identity-matches',identity,'POST',{});if(disposed||epoch!==token)return;show(data.matches);}catch{if(disposed||epoch!==token)return;failed=true;host.textContent='Could not check existing candidates. Please retry before saving.';}finally{if(epoch===token)pending=null;}})();
  return pending;
 }
 function changed(){clearTimeout(timer);++epoch;key='';matches=[];failed=false;host.textContent='';timer=setTimeout(()=>void check(),300);}
 phone.addEventListener('input',changed);email.addEventListener('input',changed);
 return{changed,show,async errors(){const before=JSON.stringify(contactIdentity(phone.value,email.value));await check(true);if(before!==JSON.stringify(contactIdentity(phone.value,email.value)))return[{field:phone.name,message:'Contact details changed. Please save again to check them.'}];if(disposed)return[{field:phone.name,message:'Registration was closed.'}];if(failed)return[{field:phone.name,message:'Please retry the existing-candidate check.'}];return matches.length?[{field:matches.some(m=>m.matched_fields?.includes('phone'))?phone.name:email.name,message:'Use View Existing Profile; this contact already belongs to a candidate.'}]:[];},dispose(){disposed=true;++epoch;clearTimeout(timer);phone.removeEventListener('input',changed);email.removeEventListener('input',changed);},get matches(){return matches;}};
}
