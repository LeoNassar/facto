'use strict';
const adminToken=document.querySelector('meta[name="facto-token"]').content;
const el=id=>document.getElementById(id);
window.factoDesktop={requestClose:()=>window.pywebview.api.close_ready(adminToken,true)};
async function adminApi(path,body){
 const options={headers:{'X-Facto-Token':adminToken},cache:'no-store'};
 if(body!==undefined){options.method='POST';options.headers['Content-Type']='application/json';options.body=JSON.stringify(body);}
 const response=await fetch(path,options);let data={};try{data=await response.json();}catch(_){}
 if(!response.ok)throw Error(data.error||'La demande n’a pas abouti.');return data;
}
function message(text){el('admin-message').textContent=text||'';el('admin-message').hidden=!text;}
async function load(){
 message('');el('admin-form').hidden=el('admin-known').hidden=true;el('admin-title').textContent='Connexion…';
 try{
  const state=await adminApi('/admin/state');
  if(!state.configured){el('admin-title').textContent='Se connecter au PC principal';el('admin-form').hidden=false;el('admin-host').focus();return;}
  if(state.reachable&&!state.error){location.replace('/');return;}
  el('admin-title').textContent='PC principal injoignable';
  el('admin-intro').textContent='Ce PC est appairé avec '+(state.company?'le Facto de '+state.company:'un PC principal')+' ('+state.host+').';
  message(state.error);el('admin-known').hidden=false;
  if(state.revoked)el('admin-retry').hidden=true;
 }catch(error){el('admin-title').textContent='Facto admin';message(error.message);el('admin-known').hidden=false;}
}
el('admin-retry').addEventListener('click',load);
el('admin-forget').addEventListener('click',async()=>{
 if(!confirm('Oublier ce PC principal ? Il faudra un nouveau code pour vous reconnecter.'))return;
 try{await adminApi('/admin/forget',{});el('admin-intro').textContent='Sur le PC principal, ouvrez Facto, cliquez sur « Accès à distance », activez-le puis affichez un code.';el('admin-retry').hidden=false;await load();}catch(error){message(error.message);}
});
el('admin-form').addEventListener('submit',async event=>{
 event.preventDefault();const button=el('admin-submit');button.disabled=true;message('');button.textContent='Connexion…';
 try{await adminApi('/admin/pair',{host:el('admin-host').value,code:el('admin-code').value,name:el('admin-name').value});location.replace('/');}
 catch(error){message(error.message);}
 finally{button.disabled=false;button.textContent='Se connecter';}
});
window.addEventListener('pywebviewready',()=>{window.pywebview.api.ready(adminToken).catch(()=>{});});
load();
