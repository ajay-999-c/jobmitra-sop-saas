// One clipboard policy for standalone tools, contextual drafts and V12 workspaces.
// Never substitute a subject or a plain-only payload for a requested rich body.
const busy=new WeakSet(),bound=Symbol.for('jobmitra.email.clipboard.bindings');
const properties=['color','background-color','font-family','font-size','font-weight','font-style','line-height','text-align','text-decoration','vertical-align','white-space','border-collapse','border-spacing','border-top','border-right','border-bottom','border-left','padding-top','padding-right','padding-bottom','padding-left','margin-top','margin-right','margin-bottom','margin-left'];
export function emailBodyPayload(doc,body){
 if(!body||!body.textContent.trim())throw Error('Email body is empty.');
 const clone=body.cloneNode(true),originals=[body,...body.querySelectorAll('*')],copies=[clone,...clone.querySelectorAll('*')];
 clone.removeAttribute('id');
 for(let i=0;i<copies.length;i++){
  copies[i].removeAttribute('contenteditable');copies[i].removeAttribute('tabindex');
  const style=doc.defaultView.getComputedStyle(originals[i]);
  for(const property of properties){const value=style.getPropertyValue(property);if(value)copies[i].style.setProperty(property,value);}
 }
 return {html:clone.outerHTML,text:body.innerText};
}
export async function copyEmailContent(doc,html,text){
 if(busy.has(doc))return false;
 busy.add(doc);
 const win=doc.defaultView,active=doc.activeElement,selection=win.getSelection(),ranges=[];
 let node,supplied=false;
 const onCopy=event=>{
  // Cancel native selection copying even when setData fails: it may be a subject input.
  event.preventDefault();event.stopImmediatePropagation();
  try{
   if(!event.clipboardData)return;
   event.clipboardData.clearData();
   if(html!==null){event.clipboardData.setData('text/html',html);if(event.clipboardData.getData('text/html')!==html){event.clipboardData.clearData();return;}}
   event.clipboardData.setData('text/plain',text);
   supplied=event.clipboardData.getData('text/plain')===text&&(html===null||event.clipboardData.getData('text/html')===html);
   if(!supplied)event.clipboardData.clearData();
  }catch{supplied=false;}
 };
 try{
  win.focus();for(let i=0;i<selection.rangeCount;i++)ranges.push(selection.getRangeAt(i).cloneRange());
  node=doc.createElement('div');node.contentEditable='true';node.tabIndex=-1;
  node.style.cssText='position:fixed;left:-10000px;top:0;background:white';
  if(html!==null)node.innerHTML=html;else node.textContent=text;
  doc.body.append(node);node.focus({preventScroll:true});
  const range=doc.createRange();range.selectNodeContents(node);selection.removeAllRanges();selection.addRange(range);
  win.addEventListener('copy',onCopy,true);
  try{if(doc.execCommand('copy')&&supplied)return true;}catch{}
  finally{win.removeEventListener('copy',onCopy,true);}
  try{
   if(html!==null&&win.navigator.clipboard?.write&&win.ClipboardItem){
    await win.navigator.clipboard.write([new win.ClipboardItem({'text/html':new win.Blob([html],{type:'text/html'}),'text/plain':new win.Blob([text],{type:'text/plain'})})]);return true;
   }
   if(html===null&&win.navigator.clipboard?.writeText){await win.navigator.clipboard.writeText(text);return true;}
  }catch{}
  return false;
 }finally{
  try{
   win.removeEventListener('copy',onCopy,true);node?.remove();
   selection.removeAllRanges();for(const range of ranges)try{selection.addRange(range);}catch{}
   active?.focus?.({preventScroll:true});
  }finally{busy.delete(doc);}
 }
}
export function clipboardNotice(doc,message){
 let node=doc.getElementById('integratedEmailNotice');
 if(!node){node=doc.createElement('p');node.id='integratedEmailNotice';node.setAttribute('role','status');node.style.cssText='margin:12px;padding:12px;background:#fff6f6;color:#92303a;border:1px solid #efd5d8;border-radius:8px';doc.body.prepend(node);}
 node.textContent=message;return node;
}
export function selectEmailBody(doc){
 const body=doc.getElementById('emailBody');doc.defaultView.focus();body.tabIndex=-1;body.focus();body.scrollIntoView({block:'center'});
 const range=doc.createRange();range.selectNodeContents(body);const selection=doc.defaultView.getSelection();selection.removeAllRanges();selection.addRange(range);
 clipboardNotice(doc,'Email body selected. Press Ctrl+C (Windows) or Command+C (Mac), then paste into the message body. The subject and attachments are not selected.');
}
export function installEmailCopy(doc,{emailIds=['copyEmailBtn','copyEmail'],subjectIds=['copySubjectBtn','copySubject'],plainIds=['copyPlainTextBtn','copyPlainBtn','copyTextBtn'],subjectId='emailSubject',allowed=()=>true}={}){
 const bindings=doc[bound]??(doc[bound]=new Map());
 for(const [mode,ids] of [['formatted',emailIds],['subject',subjectIds],['plain',plainIds]])for(const id of ids){
  const buttons=doc.querySelectorAll('[id="'+id+'"]');if(!buttons.length)continue;
  if(buttons.length!==1){for(const button of buttons)button.disabled=true;clipboardNotice(doc,'Duplicate email copy controls detected. Reload this composer before copying.');continue;}
  const button=buttons[0],options={mode,subjectId,allowed};
  if(bindings.has(button)){Object.assign(bindings.get(button),options);continue;}
  bindings.set(button,options);
  button.addEventListener('click',async event=>{
   event.preventDefault();event.stopImmediatePropagation();
   try{
    if(!options.allowed()){clipboardNotice(doc,options.mode==='subject'?'Subject was not copied. Complete the highlighted fields or wait for the template to finish loading. The clipboard may still contain earlier content.':'Email body was not copied. Complete the highlighted fields or wait for the template to finish loading. The clipboard may still contain the previously copied subject.');return;}
    if(doc.querySelectorAll('#emailBody').length!==1)throw Error('Email preview is missing or duplicated.');
    const body=doc.getElementById('emailBody');let html=null,text;
    if(options.mode==='subject'){
     const subjects=doc.querySelectorAll('[id="'+options.subjectId+'"]');if(subjects.length!==1)throw Error('Email subject is missing or duplicated.');
     text=subjects[0].value??subjects[0].textContent;
    }else if(options.mode==='plain')text=body.innerText;
    else({html,text}=emailBodyPayload(doc,body));
    if(!await copyEmailContent(doc,html,text))throw Error(options.mode==='formatted'?'Formatted copying could not be verified. The clipboard may still contain earlier content.':'Copying failed. The clipboard may still contain earlier content.');
    clipboardNotice(doc,options.mode==='subject'?'Subject copied.':options.mode==='plain'?'Plain-text email body copied.':'Formatted email body copied. The subject and attachments were not copied.');
   }catch(error){
    const notice=clipboardNotice(doc,error.message);
    if(options.mode!=='subject'){const select=doc.createElement('button');select.type='button';select.textContent='Select email body for manual copy';select.onclick=()=>selectEmailBody(doc);notice.append(' ',select);}
   }
  },true);
 }
}
