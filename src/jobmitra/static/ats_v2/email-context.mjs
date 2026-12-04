import {renderSelectionEmail} from './selection-email.mjs';
import {documentRequestContent} from './onboarding-email.mjs';
import {documents} from './onboarding-documents.mjs';
import {mouEmailContent} from './mou.mjs';
import {offerLetterContent} from './offer-letter.mjs';
import {interviewContent} from './interview-email.mjs';
// Correct contextual fields/wording inside the immutable approved composer.
// The document's HTML/CSS, centered tables, logo and MIME adapter stay unchanged.
export function contextualEmailDocument(html){
 const replace=(before,after)=>{if(!html.includes(before)||html.indexOf(before)!==html.lastIndexOf(before))throw Error('Approved email context boundary changed.');html=html.replace(before,after);};
 replace('const get = (id) => $(id).value.trim();',"const get = (id) => $(id)?.value?.trim()||'';");
 replace("let isDemo = false;",`let isDemo = false;
 let integratedContext={};
 const companyTemplates=new Set(['interview_scheduled','technical_interview','custom_round','round1_completed','round1_cleared','round2_completed','round2_cleared','final_completed','selected','offer_received','offer_letter','mou','document_request','joined']);
 const discloseCompany=s=>companyTemplates.has(s);
 const completedCustom=()=>get('candidateStatus')==='custom_round'&&integratedContext.roundCompleted===true;
 const companyRecipient=()=>window.JobmitraDraftRecipients?.().find(r=>r.type==='TO')?.name||companyContactOptions.find(c=>c.email.toLowerCase()===get('recipientEmail').toLowerCase())?.name||(integratedContext.companyEmail?.toLowerCase()===get('recipientEmail').toLowerCase()?integratedContext.companyContactName:'')||'Hiring Team';`);
 replace('window.JobmitraEmailStudio=Object.freeze({setContext:applyStudioContext});',`window.JobmitraEmailStudio=Object.freeze({setContext:applyStudioContext,refreshContext:ctx=>{
      integratedContext={...integratedContext,...ctx};
      for(const [id,key] of Object.entries({candidateName:'candidateName',jobPosition:'jobTitle',companyName:'companyName',jobLocation:'location'}))if(ctx[key]||id==='companyName')$(id).value=ctx[key]||'';
      $('submissionContact').value=ctx.companyContactName||'';
      setCompanyContactOptions(ctx.companyContacts||[]);build();
    }});`);
 replace('      clearRecipientState();\n      // Context may',`      clearRecipientState();
      integratedContext={...ctx};
      for(const id of ['candidateName','jobPosition','companyName','jobLocation','roundName','interviewDate','interviewTime','joiningDate','technicalDate','technicalTime','technicalMeetingLink','technicalMeetingId','finalDate','finalTime','finalMeetingLink','finalMeetingId','f2fDate','f2fTime','f2fVenue','nextDate','nextTime','personalNote','interviewerName','roundInterviewer','interviewVenue','interviewCallingInstructions'])if($(id))$(id).value='';
      $('roundName').value=ctx.roundName||'';
      $('submissionContact').value=ctx.companyContactName||'';
      // Context may`);
 const required=html.match(/    const getRequiredFields = \(\) =>[^\n]+;/)?.[0];
 if(!required)throw Error('Approved required-field boundary changed.');
 replace(required,required.replace('getRequiredFields','originalRequiredFields')+`
    const getRequiredFields=()=>{const s=get('candidateStatus'),fields=originalRequiredFields().filter(id=>!completedCustom()||!['interviewDate','interviewTime'].includes(id));if(discloseCompany(s))fields.push('companyName');if(['interview_scheduled','round1_completed','round1_cleared','round2_completed','round2_cleared','selected','offer_received','joined'].includes(s))fields.push('jobLocation');return [...new Set(fields)];};`);
 replace("const companyDisclosed = ['selected','offer_received','joined'].includes(status);",'const companyDisclosed = discloseCompany(status);');
 replace("if(!first && !['selected','offer_received','joined','f2f_company','candidate_submission'].includes(s)){","if(!first && !discloseCompany(s) && !['f2f_company','candidate_submission'].includes(s)){");
 replace("if(['interview_scheduled','jobmitra_screening','custom_round'].includes(s))requiredFields.push('interviewDate','interviewTime');","if(['interview_scheduled','jobmitra_screening','custom_round'].includes(s)&&!completedCustom())requiredFields.push('interviewDate','interviewTime');");
 replace("$('candidatePrivacyNotice').classList.toggle('hidden',['candidate_submission','f2f_company','selected','offer_received','joined'].includes(s));","$('candidatePrivacyNotice').classList.toggle('hidden',discloseCompany(s)||['candidate_submission','f2f_company'].includes(s));");
 replace("$('companyNameField').classList.toggle('hidden',!['candidate_submission','f2f_company','selected','offer_received','joined'].includes(s));","$('companyNameField').classList.toggle('hidden',!discloseCompany(s)&&!['candidate_submission','f2f_company'].includes(s));");
 replace("$('jobLocationField').classList.toggle('hidden',s!=='f2f_company'&&s!=='selected'&&s!=='offer_received'&&s!=='joined');","$('jobLocationField').classList.toggle('hidden',!discloseCompany(s)&&s!=='f2f_company');");
 replace("$('interviewScheduleFields').classList.toggle('hidden',!['interview_scheduled','jobmitra_screening','custom_round'].includes(s));","$('interviewScheduleFields').classList.toggle('hidden',completedCustom()||!['interview_scheduled','jobmitra_screening','custom_round'].includes(s));");
 replace("const companyInvitation=['interview_scheduled','technical_interview','custom_round'].includes(status);",`if(status==='custom_round'&&completedCustom()){
          const round=val('roundName','[Interview Round]'),next=escapeHtml(integratedContext.nextRoundName||'');
          content={...content,subject:get('roundName')+' Completed | '+get('jobPosition')+' — '+get('companyName'),eyebrow:'INTERVIEW PROGRESS',title:get('roundName')+' completed',sub:'Your recruitment progress update.',intro:'You have completed <strong>'+round+'</strong> for the <strong>'+role+'</strong> position at <strong>'+company+'</strong>.',statusLabel:get('roundName')+' Completed',details:[{label:'Position',value:role},{label:'Completed round',value:round},...(next?[{label:'Next round',value:next}]:[])],body:next?'The next configured interview round is <strong>'+next+'</strong>. Its schedule will be shared once confirmed.':'Our team will share the next confirmed recruitment update.',next:'Thank you for your time and effort.'};
        }
        const companyInvitation=['interview_scheduled','technical_interview','custom_round'].includes(status)&&!completedCustom();`);
 replace('position on <strong>${f2fDay}, ${f2fDate}</strong>.','position at <strong>${company}</strong> on <strong>${f2fDay}, ${f2fDate}</strong>.');
 replace("{label:'Candidate',value:name},","{label:'Candidate',value:name},\n              {label:'Hiring company',value:company},");
 replace('`Hi <strong>${data.company}</strong>,`','`Dear <strong>${escapeHtml(companyRecipient())}</strong>,`');
 replace('      return content;\n    }\n    function detailRow', `      return (${interviewContent.toString()})(data,content,{get,escapeHtml,context:integratedContext,recipients:window.JobmitraDraftRecipients?.()||[],readiness:companyInterviewReadinessHtml,checked:id=>!!$(id)?.checked,formatDate,formatTime});\n    }\n    function detailRow`);
 replace("const customNote = get('personalNote');","const customNote = content.suppressNote?'':get('personalNote');");
 // Keep preparation after the details table and before closing text/signature.
 replace("      ${stageBodyHtml}\n      ${content.readinessHtml||''}","      ${content.readinessHtml||''}\n      ${stageBodyHtml}");
 replace("title:roleRaw,\n            sub:'',", "title:'Candidate Profiles for Your Review',\n            sub:'Please advise which profiles should proceed to the next recruitment stage.',");
 // Complete the short non-interview follow-ups without changing approved
 // subjects, decisions, field mappings, branding or the shared renderer.
 replace("title:'Your screening with Jobmitra',sub:'A step towards exploring your next opportunity.'", "title:'Your Jobmitra Screening Invitation',sub:'Please review the screening details and share your availability.'");
 replace("body:'Our team is reviewing the information discussed. No decision regarding progression has been communicated at this stage.'", "body:'Our team is reviewing the information discussed. No decision regarding progression has been communicated at this stage. If your availability or contact details have changed, please let us know so we can keep your profile up to date.'");
 replace("body:'We are glad to have supported you through the recruitment process. We hope your new role brings meaningful opportunities, learning and growth.'", "body:'We are glad to have supported you through the recruitment process. We hope your new role brings meaningful opportunities, learning and growth. Please follow the hiring company’s onboarding instructions and contact its HR team for employment-related queries.'");
 replace("case 'selected':", `case 'document_request': content=(${documentRequestContent.toString()})(data,{get,escapeHtml,documents:${JSON.stringify(documents)}});break;\n        case 'mou': content=(${mouEmailContent.toString()})(data,{get,escapeHtml});break;\n        case 'offer_letter': content=(${offerLetterContent.toString()})(data,{get,escapeHtml});break;\n        case 'selected':`);
 replace("if(get('companyName'))content.details=","if(!['offer_letter','mou'].includes(status)&&get('companyName'))content.details=");
 // Same validator is used by Copy and Gmail Send; no separate rendered body.
 replace('    function makeEmailHTML(data,content) {',`    function makeEmailHTML(data,content) {\n      if(data.status==='selected'&&window.JobmitraSelectionTemplate)return (${renderSelectionEmail.toString()})(window.JobmitraSelectionTemplate,data);`);
 replace('    function validate() {','    function originalValidate() {');
 replace('    function originalValidate() {',`    function validate(){
      const interviewValidation=window.JobmitraInterviewValidate?.();if(interviewValidation===false)return false;if(interviewValidation!==true&&!originalValidate())return false;
      const s=get('candidateStatus'),body=$('emailBody').innerText,subject=$('emailSubject').value;
      if(integratedContext.candidateId&&get('candidateName')!==integratedContext.candidateName){showToast('Candidate name does not match this canonical profile. Reload candidate details.',true);return false;}
      if(integratedContext.jobId&&(discloseCompany(s)||['candidate_submission','f2f_company'].includes(s))&&(!integratedContext.companyDisclosed||(integratedContext.companyName&&get('companyName')!==integratedContext.companyName))){showToast('Hiring company is unavailable or differs from the selected JD. Open the correct interview context.',true);return false;}
      if(integratedContext.jobId&&get('jobPosition')!==integratedContext.jobTitle){showToast('Job title does not match the selected JD. Reload candidate details.',true);return false;}
      if(/\\[(?:company|candidate name|position|job title|location|interview round|interview date|interview time|date|time|day)\\]/i.test(subject+' '+body)){showToast('Complete the missing contextual fields shown in brackets before copying or sending.',true);return false;}
      return true;
    }
    function originalValidate() {`);
 return html;
}
