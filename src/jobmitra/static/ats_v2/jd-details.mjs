// Read-only presentation of the selected canonical JD, never its unsaved editor draft.
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const present=value=>value!==null&&value!==undefined&&String(value).trim()!=='';
const money=value=>'₹'+Number(value).toLocaleString('en-IN',{maximumFractionDigits:2});
function range(low,high,format=String,unit=''){
 if(!present(low)&&!present(high))return '';
 const value=present(low)&&present(high)?String(low)===String(high)?format(low):format(low)+' – '+format(high):present(low)?'From '+format(low):'Up to '+format(high);
 return value+unit;
}
export function jdDetailsHTML(job,contacts=[]){
 if(!job)return '';
 const fields=[],add=(label,value,long=false)=>{if(present(value))fields.push(`<div class="jd-detail${long?' jd-detail-long':''}"><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`);};
 const budget=range(job.salary_min_inr,job.salary_max_inr,money),period=({MONTHLY:'month',ANNUAL:'year'})[job.salary_period],basis=({CTC:'CTC',GROSS:'Gross',IN_HAND:'In-hand'})[job.salary_basis];
 add('Salary Budget',budget+(budget&&period?' / '+period:'')+(budget&&basis?' · '+basis:''));
 add('Experience Requirements',range(job.experience_min,job.experience_max,String,' years'));
 add('Educational Qualifications',job.qualification,String(job.qualification||'').length>160);
 add('Work Mode',({ONSITE:'On-site',HYBRID:'Hybrid',REMOTE:'Remote'})[job.work_mode]||job.work_mode);
 const contact=contacts.find(c=>String(c.id)===String(job.company_contact_id||job.company_contact)),name=job.company_contact_name_snapshot||contact?.name||contact?.contact_name||job.company_contact,email=job.company_contact_email_snapshot||contact?.email;
 add('Company Contact',[name,email].filter(present).join(' · '));
 const skills=(job.skills||[]).filter(present);
 if(skills.length)fields.push('<div class="jd-detail jd-detail-long"><dt>Required Skills</dt><dd class="jd-detail-skills">'+skills.map(skill=>'<span>'+esc(skill)+'</span>').join('')+'</dd></div>');
 add('Job Description',job.full_jd,true);
 add('Additional Requirements',job.requirement_notes,true);
 return fields.length?'<dl class="jd-detail-grid">'+fields.join('')+'</dl>':'<p class="muted">No additional JD details recorded.</p>';
}

export function installJDDetails(root){
 const button=root.getElementById('viewJDDetailsBtn'),panel=root.getElementById('jdReadOnlyDetails');
 let selected=null,job=null,contacts=[],open=false,visible=false,rendered='';
 function render(){
  button.hidden=!visible;panel.hidden=!visible||!open;
  button.setAttribute('aria-expanded',String(visible&&open));button.querySelector('[data-jd-details-label]').textContent=open?'Hide JD':'View JD';
  if(panel.hidden)return;
  const html=jdDetailsHTML(job,contacts);
  if(html!==rendered){panel.innerHTML=html;rendered=html;}
 }
 button.addEventListener('click',()=>{if(!visible)return;open=!open;render();});
 return {update(record,shown=true,companyContacts=[]){
  const id=record?.id==null?null:String(record.id);
  if(id!==selected){open=false;selected=id;panel.replaceChildren();panel.scrollTop=0;rendered='';}
  job=record;contacts=companyContacts;visible=!!record&&shown;render();
 }};
}
