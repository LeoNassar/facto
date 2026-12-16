'use strict';
// Accès à distance : présence sur les brouillons, réglages du PC principal, bandeau du PC admin.
(()=>{
 // 1. Prévenir quand un brouillon est aussi ouvert sur un autre poste.
 let editingId='';
 function warningBox(){
  let box=$('editing-elsewhere');if(box)return box;
  box=node('div','remote-warning');box.id='editing-elsewhere';box.setAttribute('role','status');box.hidden=true;
  const text=node('span');text.id='editing-elsewhere-text';
  const reload=node('button','button small','Recharger le document');reload.type='button';
  reload.addEventListener('click',async()=>{
   if(!current)return;
   if(editTick!==savedTick&&!saveError&&!confirm('Vos dernières modifications ne sont pas encore enregistrées. Recharger quand même ?'))return;
   const id=current.id;clearTimeout(saveTimer);current=null;saveError='';
   try{await openDocument(id);toast('Document rechargé.');}catch(error){toast(error.message);}
  });
  box.append(text,reload);$('editor-error').after(box);return box;
 }
 function showOthers(names){
  const box=warningBox();box.hidden=!names.length;
  if(names.length)$('editing-elsewhere-text').textContent='Ce brouillon est aussi ouvert sur '+names.join(' et ')+'. Évitez de le modifier en même temps : si les deux enregistrent, le second devra recharger le document.';
 }
 async function presence(){
  const id=(document.body.dataset.activeView==='editor'&&current?.state==='draft'&&!current.demo)?current.id:'';
  if(editingId&&editingId!==id)post('/api/editing',{id:editingId,active:false}).catch(()=>{});
  editingId=id;
  if(!id){if($('editing-elsewhere'))$('editing-elsewhere').hidden=true;return;}
  try{const result=await post('/api/editing',{id,active:true});if(current?.id===id)showOthers(result.others||[]);}catch(_){}
 }
 setInterval(presence,5000);
 new MutationObserver(()=>presence()).observe(document.body,{attributes:true,attributeFilter:['data-active-view']});

 // 2. PC principal : réglages de l'accès à distance (uniquement dans la fenêtre Windows locale).
 function setupRemoteAccess(){
  const call=(method,...args)=>window.factoDesktop.call(method,...args);
  const banner=node('button','remote-banner');banner.type='button';banner.hidden=true;document.body.prepend(banner);
  const dialog=node('dialog','remote-dialog'),top=node('div','dialog-top'),close=node('button','icon-button','×');
  close.type='button';close.setAttribute('aria-label','Fermer');close.addEventListener('click',()=>dialog.close());
  top.append(node('span','eyebrow','ACCÈS À DISTANCE'),close);
  const intro=node('p','remote-intro','Permet à un PC de confiance (par exemple celui d’un proche qui vous aide) d’ouvrir ce Facto à distance, sur les mêmes factures, à travers le réseau privé Tailscale.');
  const statusLine=node('p','remote-status'),toggle=node('button','button primary');toggle.type='button';
  const pairing=node('section','remote-pairing'),pairTitle=node('h3','','Autoriser un nouveau PC'),pairText=node('p','','Affichez un code, puis saisissez-le dans Facto admin sur l’autre PC. Le code ne sert qu’une fois et expire au bout de 10 minutes.');
  const code=node('div','remote-code'),pairButton=node('button','button','Afficher un code'),cancelPair=node('button','text-action','Annuler le code');
  pairButton.type=cancelPair.type='button';code.hidden=cancelPair.hidden=true;pairing.append(pairTitle,pairText,code,pairButton,cancelPair);
  const devicesTitle=node('h3','','PC autorisés'),devices=node('ul','remote-devices');
  dialog.append(top,node('h2','','Accès à distance'),intro,statusLine,toggle,pairing,devicesTitle,devices);document.body.append(dialog);
  let last=null,timer=null;
  function render(info){
   last=info;const active=info.devices.filter(d=>d.active);
   banner.hidden=!active.length;banner.textContent=active.length?active.map(d=>d.name).join(', ')+(active.length>1?' sont connectés':' est connecté')+' à distance à votre Facto':'';
   if(!dialog.open)return;
   statusLine.dataset.state=!info.enabled?'off':info.running?'on':'error';
   statusLine.textContent=!info.enabled?'Désactivé : personne ne peut se connecter à distance.':info.running?'Activé. Adresse de ce PC : '+info.hostname.toLowerCase()+' ('+info.address+')':info.error||'Démarrage en cours…';
   toggle.textContent=info.enabled?'Désactiver l’accès à distance':'Activer l’accès à distance';toggle.className='button'+(info.enabled?'':' primary');
   pairing.hidden=!info.enabled;
   code.hidden=cancelPair.hidden=!info.pairing;pairButton.hidden=!!info.pairing;
   if(info.pairing)code.textContent=info.pairing.code+'  ·  encore '+Math.max(1,Math.ceil(info.pairing.seconds_left/60))+' min';
   devices.replaceChildren();
   if(!info.devices.length)devices.append(node('li','remote-empty','Aucun PC autorisé pour le moment.'));
   for(const device of info.devices){
    const row=node('li'),label=node('div');label.append(node('strong','',device.name),node('span','',device.active?'Connecté maintenant':'Autorisé le '+day((device.created||'').slice(0,10))));
    const revoke=node('button','text-action danger','Retirer l’accès');revoke.type='button';
    revoke.addEventListener('click',async()=>{if(!confirm('Retirer l’accès de « '+device.name+' » ? Ce PC ne pourra plus se connecter sans un nouveau code.'))return;try{render(await call('remote_revoke',device.id));}catch(e){toast(e.message);}});
    row.append(label,revoke);devices.append(row);
   }
  }
  const poll=async()=>{try{render(await call('remote_status'));}catch(_){}};
  toggle.addEventListener('click',async()=>{toggle.disabled=true;try{render(await call('remote_enable',!last?.enabled));}catch(e){toast(e.message);}finally{toggle.disabled=false;}});
  pairButton.addEventListener('click',async()=>{try{render(await call('remote_pairing','start'));}catch(e){toast(e.message);}});
  cancelPair.addEventListener('click',async()=>{try{render(await call('remote_pairing','cancel'));}catch(e){toast(e.message);}});
  const open=()=>{dialog.showModal();poll();clearInterval(timer);timer=setInterval(poll,2000);};
  dialog.addEventListener('close',()=>{clearInterval(timer);timer=null;});
  banner.addEventListener('click',open);
  const side=node('button','side-action','Accès à distance');side.type='button';side.addEventListener('click',open);
  const bottom=document.querySelector('.sidebar-bottom');bottom.insertBefore(side,bottom.querySelector('.desktop-about')||bottom.querySelector('.local-note'));
  poll();setInterval(()=>{if(!dialog.open)poll();},5000);
 }

 // 3. PC admin : rappeler en permanence quel Facto est piloté.
 function setupAdmin(info){
  document.body.classList.add('admin-mode');
  window.factoSavedLabel='Enregistré sur le PC principal';
  const company=info.remote?.company||'PC principal';
  const banner=node('div','remote-banner admin'),text=node('span','','Mode admin · Facto de '+company+' ('+(info.remote?.host||'')+')'),leave=node('button','button small','Se déconnecter');
  leave.type='button';
  leave.addEventListener('click',async()=>{
   if(!confirm('Oublier la connexion à ce PC principal ? Il faudra un nouveau code pour vous reconnecter.'))return;
   try{await flushSave();await post('/admin/forget');location.replace('/');}catch(e){toast(e.message);}
  });
  banner.append(text,leave);document.body.prepend(banner);
  const note=document.querySelector('.local-note');if(note)note.lastChild.textContent=' Mode admin · données du PC principal';
  const about=document.querySelector('.desktop-about-dialog p:not(.desktop-data-location)');if(about)about.textContent='Version '+info.version+' · Vous pilotez à distance le Facto de '+company+'. Les factures restent sur le PC principal.';
  const location_=document.querySelector('.desktop-data-location');if(location_)location_.textContent=info.remote?.host||'';
 }

 document.addEventListener('facto-desktop-ready',event=>{
  const info=event.detail||{};
  try{if(info.admin)setupAdmin(info);else if(info.remote_access)setupRemoteAccess();}catch(error){toast(error.message);}
 });
})();
