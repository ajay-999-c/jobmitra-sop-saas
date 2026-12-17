const $=id=>document.getElementById(id);
const modes={last24:'Regular',sync:'Regular',since:'Regular',custom:'Custom Date Range',retry:'Retry',verify:'Verification'};
const totals=r=>[r.retrieved+' retrieved',r.added+' new',r.duplicates+' duplicates',r.downloaded+' attachments',r.failed+' failed',r.quarantined+' quarantined'].join(' · ');
export function setupSync({api,date,notify,allow,refreshQueue}){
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
      $('connection').textContent=s.busy?'Syncing':s.error?'Check sync':s.authorized?'●':'Authorization required';
      $('connection').setAttribute('aria-label',s.authorized?'Saved Gmail authorization':'Authorization required');
      $('connection').title='Based on the saved authorization. Gmail verifies the account at sync.';
      $('connection').className=s.error||!s.authorized?'bad':'';
      $('retry').hidden=!s.pending||s.busy;
      $('sync').disabled=!s.authorized||s.busy;
      $('retry').disabled=!s.authorized||s.busy||!s.pending;
      $('retry').textContent='Retry Failed Items'+(s.pending?' ('+s.pending+')':'');
      const gaps=s.gaps?.map(([a,b])=>'Unsynced '+date(a)+' – '+date(b)+' IST').join(' · ');
      const info=s.progress?.processing?'Processing saved emails · ':s.progress?'Batch '+s.progress.batch+' of '+s.progress.total+' · ':'';
      const report=r&&(waiting||s.busy||r.status!=='complete')?info+r.status+' · '+totals(r):'';
      progress([s.error||r?.error,report,gaps].filter(Boolean).join(' · '),!!s.error||!!gaps);
      if(s.busy)timer=setTimeout(()=>refresh(true),1200);
      else if(waiting)await refreshQueue();
    }catch(e){
      $('sync').disabled=$('retry').disabled=true;
      $('connection').textContent='Sync unavailable';progress(e.message,true);
    }
  }
  async function start(mode,run_id){
    const data={mode,run_id};
    if(mode==='custom'){
      const start=Date.parse($('from_date').value+'T'+$('from_time').value+':00+05:30');
      const end=Date.parse($('to_date').value+'T'+$('to_time').value+':00+05:30');
      if(!Number.isFinite(start)||!Number.isFinite(end)||start>=end||end>Date.now()){
        progress('Enter both dates and times in IST. Start must precede end and neither can be in the future.',true);
        return;
      }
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
      page=n;$('historyPages').hidden=n===1&&!data.more;$('older').disabled=!data.more;$('newer').disabled=n===1;
      $('runs').replaceChildren();
      for(const r of data.items){
        const box=document.createElement('section');
        for(const line of ['#'+r.id+' · '+date(r.started)+' · '+(modes[r.kind]||r.kind)+' · '+r.status,
          r.start?date(r.start)+' – '+date(r.end):'',totals(r),[r.actor,r.finished?'Finished '+date(r.finished):''].filter(Boolean).join(' · '),r.error].filter(Boolean)){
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

  refresh();
}
