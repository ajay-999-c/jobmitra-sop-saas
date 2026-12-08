// Keep the originating JD mounted: its filters, pagination and draft state stay local.
export function createProfileNavigation({activate,hostJD,jdRoot,candidateRoot,windowRef=window}){
 let origin=null;
 const clear=()=>{origin=null;candidateRoot.querySelector('[data-back-to-jd]')?.remove();};
 async function openCandidate(id,section='overview'){
  origin=hostJD.hidden?null:{jd:windowRef.JobmitraUnifiedJD.navigationContext(),top:windowRef.scrollY,
   focus:jdRoot.activeElement,scrolls:[...jdRoot.querySelectorAll('.rail,.table-wrap')].map(el=>({left:el.scrollLeft,top:el.scrollTop}))};
  if(await activate('candidate',{directory:false})===false)return;
  windowRef.JobmitraUnifiedCandidate.openProfile(id,section);
 }
 async function backToJD(){
  const saved=origin;if(!saved)return;
  if(await activate('jd')===false)return;
  const current=windowRef.JobmitraUnifiedJD.navigationContext();
  if(current.id!==saved.jd.id||current.stage!==saved.jd.stage||current.view!==saved.jd.view){
   if(!await windowRef.JobmitraUnifiedJD.openJob(saved.jd.id,saved.jd.stage))return;
  }
  clear();
  await new Promise(resolve=>windowRef.requestAnimationFrame(resolve));
  jdRoot.querySelectorAll('.rail,.table-wrap').forEach((el,index)=>{const scroll=saved.scrolls[index];if(scroll){el.scrollLeft=scroll.left;el.scrollTop=scroll.top;}});
  if(saved.focus?.isConnected)saved.focus.focus({preventScroll:true});
  windowRef.scrollTo({top:saved.top,behavior:'instant'});
 }
 return {openCandidate,backToJD,hasJDOrigin:()=>!!origin,clear};
}
