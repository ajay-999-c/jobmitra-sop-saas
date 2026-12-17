const $=id=>document.getElementById(id);
const modes={last24:'Last 24 Hours',since:'Since Last Successful Sync',custom:'Custom Date Range',retry:'Retry',verify:'Verification'};
const totals=r=>[r.retrieved+' retrieved',r.added+' new',r.duplicates+' duplicates',r.downloaded+' attachments',r.failed+' failed',r.quarantined+' quarantined'].join(' · ');
export function setupSync({api,date,notify,allow,index}){
  let page=1,timer;
  $('syncTools').hidden=!allow('sync');
  $('mode').onchange=()=>{$('custom').hidden=$('mode').value!=='custom'};
  const progress=(msg,error=false)=>{
    $('progress').hidden=!msg;$('progress').textContent=msg;$('progress').className=error?'bad':'';
  };
  async function refresh(waiting=false){
    clearTimeout(timer);
    try{
      const s=await api('/sync'),r=s.run;
      $('account').textContent=s.mailbox||'No Gmail account';
      $('last').textContent=' · Last regular sync '+(s.last?date(s.last)+' IST':'—');
      $('connection').textContent=s.busy?'Syncing':s.error?'Check sync':s.authorized?'Authorized':'Authorization required';
      $('connection').title='Based on the saved authorization. Gmail verifies the account at sync.';
      $('connection').className='pill '+(s.error||!s.authorized?'warn':'good');
      $('mode').options[1].disabled=!s.last;
      $('sync').disabled=!s.authorized||s.busy;
      $('retry').disabled=!s.authorized||s.busy||!s.pending;
      $('retry').textContent='Retry Failed Items'+(s.pending?' ('+s.pending+')':'');
      const gaps=s.gaps?.map(([a,b])=>'Unsynced '+date(a)+' – '+date(b)+' IST').join(' · ');
      const info=s.progress?'Batch '+s.progress.batch+' of '+s.progress.total+' · ':'';
      const report=r&&(waiting||s.busy||r.status!=='complete')?info+r.status+' · '+totals(r):'';
      progress([s.error||r?.error,report,gaps].filter(Boolean).join(' · '),!!s.error||!!gaps);
      if(s.busy)timer=setTimeout(()=>refresh(true),1200);
      else if(waiting)await index();
    }catch(e){
      $('sync').disabled=$('retry').disabled=true;
      $('connection').textContent='Sync unavailable';progress(e.message,true);
    }
  }
  async function start(mode,run_id){
    const data={mode,run_id};
    if(mode==='custom'){
      for(const field of ['from_date','from_time','to_date','to_time'])data[field]=$(field).value;
    }
    $('sync').disabled=$('retry').disabled=true;
    try{
      await api('/sync',data);
      $('historyPanel').close();await refresh(true);
    }catch(e){await refresh();progress(e.message,true)}
  }
  $('sync').onclick=()=>start($('mode').value);
  $('retry').onclick=()=>start('retry');
  async function history(n){
    try{
      const data=await api('/history?page='+n);
      page=n;$('older').disabled=!data.more;$('newer').disabled=n===1;
      $('runs').replaceChildren();
      for(const r of data.items){
        const box=document.createElement('section');
        for(const line of [date(r.started)+' · '+(modes[r.kind]||r.kind)+' · '+r.status,
          r.start?date(r.start)+' – '+date(r.end):'',totals(r),r.error].filter(Boolean)){
          const p=document.createElement('p');p.textContent=line;box.append(p);
        }
        if(['interrupted','partial'].includes(r.status)&&['last24','since','custom'].includes(r.kind)){
          const b=document.createElement('button');b.textContent='Rerun range';b.onclick=()=>start('rerun',r.id);box.append(b);
        }
        $('runs').append(box);
      }
      if(!data.items.length)$('runs').textContent='No sync history yet.';
      $('historyPanel').showModal();
    }catch(e){notify(e.message,true)}
  }
  $('history').onclick=()=>history(1);$('older').onclick=()=>history(page+1);$('newer').onclick=()=>history(page-1);
  $('close').onclick=()=>$('historyPanel').close();
  refresh();
}
