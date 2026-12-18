export function bindLogout(button){
  button.onclick=async()=>{
    if(!confirm('Sign out of Jobmitra? Unsaved edits will be lost.'))return;
    button.disabled=true;
    try{
      const result=await fetch('/api/v12/access',{method:'DELETE',headers:{'X-Jobmitra-UI':'1'},cache:'no-store'});
      if(result.ok||result.status===401){location.replace('/_pilot/login');return}
      throw Error();
    }catch{alert('Sign-out was not confirmed. Close this window and contact the office.')}
    finally{button.disabled=false}
  };
}
