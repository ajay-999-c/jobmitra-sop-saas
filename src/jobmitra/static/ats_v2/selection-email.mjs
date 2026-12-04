// Load only the selected template; all substitutions remain escaped canonical text.
let pending;
export function loadSelectionEmail(){return pending??=fetch('/static/ats-v2/selection-email.html',{credentials:'same-origin'}).then(async response=>{if(!response.ok)throw Error('Approved selection email is unavailable.');return response.text();}).catch(error=>{pending=null;throw error;});}
export function renderSelectionEmail(template,{name,company,role,location}){const fields={candidate_name:name,company_name:company,job_title:role,job_location:location};return template.replace(/{{\s*(\w+)\s*}}/g,(_,key)=>{if(!(key in fields))throw Error('Unsupported selection field.');return fields[key];});}
