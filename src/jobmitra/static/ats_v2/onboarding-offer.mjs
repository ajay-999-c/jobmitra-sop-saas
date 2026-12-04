// Private version history; uploading never sends or changes recruitment stages.
export async function mountOffer(host,{native,base,ctx,email,readOnly=false}){
 const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 let busy=false,owner={},rows=[];
 host.innerHTML='<h4>Offer Letter</h4><label>Existing Offer Letter PDF<input type="file" accept=".pdf" aria-label="Offer Letter PDF"></label><p role="status"></p><div data-current></div><details><summary>Offer Letter history</summary><div data-history></div></details>';
 const input=host.querySelector('input'),message=host.querySelector('[role=status]');
 const url=(r,download=false)=>base+'/offer/'+r.id+'/pdf'+(download?'?download=true':'');
 const links=r=>'<a target="_blank" rel="noopener" href="'+url(r)+'">Preview PDF</a> · <a href="'+url(r,true)+'">Download PDF</a>';
 function paint(){const item=rows[0];host.querySelector('[data-current]').innerHTML=!item||item.removal_id?'<p>No active Offer Letter PDF.</p>':'<p><strong>'+esc(item.filename)+'</strong> · '+item.size.toLocaleString()+' bytes · v'+item.version+'<br>'+links(item)+'</p><button type="button" data-email>Prepare Email</button> <button type="button" data-remove>Remove from draft</button>';
 if(readOnly)host.querySelectorAll('[data-email],[data-remove]').forEach(b=>b.hidden=true);
 host.querySelector('[data-history]').innerHTML=rows.map(r=>'<p>'+esc(r.filename)+' · v'+r.version+' · '+esc(r.status)+'<br>'+links(r)+'</p>').join('')||'<p>No saved versions.</p>';}
 async function load(){rows=(await native.api(base+'/offer')).items;if(host.isConnected)paint();}
 async function run(fn){if(busy)return;busy=true;input.disabled=true;host.querySelectorAll('button').forEach(b=>b.disabled=true);try{await fn();}catch(error){message.textContent=error.message;}finally{busy=false;input.disabled=false;host.querySelectorAll('button').forEach(b=>b.disabled=false);}}
 if(readOnly)input.closest('label').hidden=true;
 input.onchange=()=>{owner={};void run(async()=>{const file=input.files?.[0];if(!file)return;if(!/\.pdf$/i.test(file.name)||!file.size||file.size>5*1024*1024)throw Error('Choose an existing PDF up to 5 MB.');const buffer=new Uint8Array(await file.arrayBuffer());let binary='';for(let i=0;i<buffer.length;i+=32768)binary+=String.fromCharCode(...buffer.subarray(i,i+32768));await native.authorize();await native.api(base+'/offer',{idempotency_key:native.key(owner),expected_context:ctx.expected_context,reviewed:true,attachment:{candidate_id:ctx.candidate_id,job_id:ctx.job_id,filename:file.name,file_base64:btoa(binary)}},'POST',owner);input.value='';message.textContent='Offer PDF saved privately. No email sent.';await load();});};
 host.addEventListener('click',event=>{const b=event.target.closest('button');if(!b)return;if('email'in b.dataset)void run(()=>email('offer_letter',rows[0]));if('remove'in b.dataset)void run(async()=>{if(!window.confirm('Remove this PDF from the active draft? The saved version will remain in history.'))return;await native.authorize();await native.api(base+'/offer/'+rows[0].id+'/remove',{idempotency_key:native.key(b),expected_context:ctx.expected_context,confirmed:true,note:'Employee removed the active draft; original bytes retained.'},'POST',b);await load();});});
 await load();
}
