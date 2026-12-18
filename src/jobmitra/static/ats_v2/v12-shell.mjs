// Small integrations around the approved UI; original components and composers stay intact.
const workspaces=[['unifiedCompaniesTab','companies','companies'],['unifiedCandidateTab','candidates','candidate'],['unifiedJDTab','jobs','jd'],['unifiedEmailTab','email','email']];
export function installWorkspaceShell(native){
 const nav=document.querySelector('[aria-label="Recruitment workspaces"]');
 if(!nav)return;
 let initialized=false,proposal=null,proposalRequest=0;
 const current=()=>workspaces.find(([id])=>document.getElementById(id)?.getAttribute('aria-selected')==='true');
 const sync=()=>{
  const item=current();if(!item||!window.JobmitraUnified)return;
  const path='/workspace-v12/'+item[1];
  if(location.pathname!==path)history[initialized?'pushState':'replaceState']({workspace:item[1]},'',path);
  initialized=true;installProposalButton();
 };
 new MutationObserver(sync).observe(nav,{subtree:true,attributes:true,attributeFilter:['aria-selected']});
 window.addEventListener('popstate',()=>{
  const section=location.pathname.match(/^\/workspace-v12\/(companies|candidates|jobs|email)\/?$/)?.[1];
  const item=workspaces.find(x=>x[1]===section);if(item)window.JobmitraUnified?.show(item[2]);
 });
 function installProposalButton(){
  const root=document.getElementById('companiesHost')?.shadowRoot;
  const anchor=root?.getElementById('companyShowJDs');if(!anchor)return;
  let button=root.getElementById('prepareCompanyProposal');
  if(!button){
   button=document.createElement('button');button.id='prepareCompanyProposal';button.type='button';
   button.className=anchor.className;button.textContent='Prepare Proposal';anchor.after(button);
   button.addEventListener('click',()=>native.run(()=>openProposal(window.JobmitraUnifiedCompanies.getSelectedCompanyId(),button)));
  }
  button.disabled=!native.companies.some(c=>c.id===window.JobmitraUnifiedCompanies?.getSelectedCompanyId());
 }
 window.addEventListener('jobmitra-native-update',installProposalButton);
 if(window.JobmitraUnified)sync();
 const overlay=document.getElementById('emailStudioOverlay'),candidateFrame=document.getElementById('emailStudioFrame');
 if(!overlay||!candidateFrame)return;
 const frame=document.createElement('iframe');frame.id='proposalStudioFrame';frame.title='Company Proposal workflow';frame.allow=candidateFrame.allow;frame.hidden=true;candidateFrame.after(frame);let loadedCompany=null;
 const heading=overlay.querySelector('.studio-head strong'),originalHeading=heading.textContent;
 window.JobmitraProposalAuthorize=()=>native.authorize();
 const restore=()=>{
  if(!proposal)return;const state=proposal;proposal=null;++proposalRequest;
  frame.hidden=true;frame.inert=false;frame.removeAttribute('src');loadedCompany=null;
  candidateFrame.hidden=state.candidateHidden;
  heading.textContent=originalHeading;state.opener.focus();
 };
 // Companies loads before the optional Email Studio module. Own this dialog's
 // lifecycle here and intercept only its events when the shared overlay is visible.
 function closeProposal(event){
  if(!proposal||overlay.hidden)return;
  event?.preventDefault();event?.stopImmediatePropagation();
  if(frame.contentWindow?.JobmitraProposalBusy?.())return;
  if(frame.contentWindow?.JobmitraProposalEmailChanged?.()&&!confirm('Discard unsaved proposal or email changes?'))return;
  overlay.hidden=true;restore();
 }
 overlay.addEventListener('click',event=>{
  if(event.target===overlay||event.target.closest('#closeEmailStudio'))closeProposal(event);
 },true);
 document.addEventListener('keydown',event=>{if(event.key==='Escape')closeProposal(event)},true);
 frame.addEventListener('load',()=>{
  if(proposal)frame.contentDocument?.addEventListener('keydown',event=>{
   if(event.key==='Escape'&&!event.defaultPrevented)closeProposal(event);
  });
 });
 new MutationObserver(()=>{if(overlay.hidden)restore();}).observe(overlay,{attributes:true,attributeFilter:['hidden']});
 async function openProposal(companyId,opener){
  if(!companyId)throw Error('Choose an existing company first.');
  const request=++proposalRequest;
  const context=await native.api('/api/v12/approved/companies/'+encodeURIComponent(companyId)+'/proposal-context');
  if(request!==proposalRequest)return;
  if(loadedCompany!==companyId&&frame.contentWindow?.JobmitraProposalEmailChanged?.()&&!confirm('This proposal email has unsaved edits. Replace it with another company?'))return;
  proposal={opener,candidateHidden:candidateFrame.hidden};heading.textContent='Email Studio · Company Proposal · '+context.company_name;
  frame.inert=false;candidateFrame.hidden=true;frame.hidden=false;
  if(loadedCompany!==companyId){frame.src='/api/v12/approved/companies/'+encodeURIComponent(companyId)+'/proposal-workspace';loadedCompany=companyId;}
  overlay.hidden=false;document.getElementById('closeEmailStudio').focus();
 }
}
