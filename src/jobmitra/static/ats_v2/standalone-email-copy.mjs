import {installEmailCopy} from './email-clipboard.mjs';
installEmailCopy(document,{
 subjectId:document.getElementById('emailSubject')?'emailSubject':'subjectText',
 allowed:()=>window.JobmitraStandaloneCopyAllowed?.()===true,
});
