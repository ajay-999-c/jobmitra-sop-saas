// Saved facts determine completion. Viewing/continuing never implies an email was sent.
export function onboardingStepStates(ctx,view){
 const terminal=['JOINED_CONFIRMED','NOT_JOINED','SELECTION_CANCELLED'].includes(ctx.selection_outcome);
 const closure=ctx.selection_outcome==='NOT_JOINED'?'Not Joined':ctx.selection_outcome==='SELECTION_CANCELLED'?'Cancelled':'';
 const current=terminal?-1:ctx.completed[ctx.step]===true?ctx.completed.findIndex(done=>!done):ctx.step;
 return ctx.completed.map((done,index)=>({done:done===true,current:index===current,viewed:index===view,
  state:done?'done':closure&&index===3?'closed':index===current?'current':'upcoming',
  icon:done?'✓':closure&&index===3?'×':String(index+1),
  label:done?'Completed':closure&&index===3?closure:terminal?'Not recorded':index===current?(index===3?'Awaiting actual joining':'Email not confirmed'):index<current?'Not completed':'Upcoming'}));
}
export function updateOnboardingSteps(root,ctx,view){
 const states=onboardingStepStates(ctx,view);
 root.querySelectorAll('[data-step]').forEach((button,index)=>{const state=states[index];button.dataset.state=state.state;button.classList.toggle('done',state.done);button.classList.toggle('current',state.current);button.classList.toggle('active',state.viewed);button.setAttribute('aria-pressed',String(state.viewed));if(state.current)button.setAttribute('aria-current','step');else button.removeAttribute('aria-current');const icon=button.querySelector('.step-icon');icon.className='step-icon '+state.state;icon.textContent=state.icon;const label=button.querySelector('.step-state');label.className='step-state '+state.state;label.textContent=state.label;});
}
