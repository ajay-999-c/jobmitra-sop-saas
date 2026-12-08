// One visible-workspace read at a time. No browser reloads or draft persistence.
export function createSynchronizer({read,visible,onError=()=>{},interval=()=>15000,setTimer=setTimeout,clearTimer=clearTimeout}){
 let timer=null,running=null,stopped=false,again=false;
 const schedule=()=>{clearTimer(timer);if(!stopped&&visible())timer=setTimer(tick,interval());};
 async function tick(){
  clearTimer(timer);if(stopped||!visible())return false;
  if(running){again=true;return running;}
  running=Promise.resolve().then(read).catch(onError).finally(()=>{running=null;if(again){again=false;void tick();}else schedule();});
  return running;
 }
 return{tick,start(){stopped=false;schedule();},pause(){clearTimer(timer);},stop(){stopped=true;clearTimer(timer);},running:()=>!!running};
}
export function installJDSync(native,bridge){
 if(bridge)native.jdSyncBridge=bridge;
 if(native.workspaceSync)return native.workspaceSync;
 const visible=()=>!document.hidden&&['jd','candidate','companies'].includes(native.activeArea)&&!document.getElementById(({jd:'jdHost',candidate:'candidateHost',companies:'companiesHost'})[native.activeArea])?.hidden;
 const sync=createSynchronizer({visible,interval:()=>Math.max(5,native.pollSeconds||15)*1000,
  read:async()=>{const current=native.jdSyncBridge;if(native.activeArea==='candidate')await native.candidateRefresh?.();else if(native.activeArea==='companies')await native.companyRefresh?.();else if(current){if(current.view()==='dashboard')await native.jdDashboard?.refresh({passive:true});else if(current.id())await native.refreshJD(current.id());current.error('');}},
  onError:error=>{if(native.activeArea==='jd')native.jdSyncBridge?.error(error.message);else if(native.activeArea==='companies')native.companyReadError?.(error.message);else native.deskReadError?.(error.message);}});
 document.addEventListener('visibilitychange',()=>{if(document.hidden)sync.pause();else void sync.tick();});
 window.addEventListener('focus',()=>void sync.tick());
 window.addEventListener('jobmitra-workspace-visible',()=>void sync.tick());
 const nav=document.querySelector('[aria-label="Recruitment workspaces"]');if(nav)new MutationObserver(()=>{sync.pause();if(visible())sync.start();}).observe(nav,{subtree:true,attributes:true,attributeFilter:['aria-selected']});
 native.workspaceSync=sync;sync.start();return sync;
}
