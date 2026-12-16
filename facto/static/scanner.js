'use strict';
window.factoScanner=(()=>{
 let initialized=false,working=false,scanning=false,scanState={pages:[],options:{}},selected='',devices=[];
 const call=(action,data)=>window.factoDesktop.scanner(action,data);
 const dialog=()=>$('scanner-dialog');
 function message(text,error=false){$('scanner-message').textContent=text;$('scanner-message').classList.toggle('scan-error',error);}
 function setWorking(value,label='',isScan=false){
  working=value;scanning=value&&isScan;
  dialog().setAttribute('aria-busy',String(value));
  dialog().querySelectorAll('button,input,select').forEach(e=>e.disabled=value);
  $('scanner-stop').hidden=!scanning;$('scanner-stop').disabled=false;
  $('scanner-progress').hidden=!value;$('scanner-progress-text').textContent=label;
  if(!value)updateButtons();
 }
 function updateButtons(){
  const count=scanState.pages.length;
  $('scanner-capture').disabled=working||!devices.length||count>=100;
  $('scanner-save').disabled=working||!count||!/^[0-9]{1,100}$/.test($('scanner-name').value.trim());
  const index=scanState.pages.findIndex(p=>p.id===selected);
  $('scanner-up').disabled=working||index<=0;
  $('scanner-down').disabled=working||index<0||index===count-1;
  $('scanner-discard').hidden=!count;
  $('scanner-capture').textContent=count?'＋ Scanner une autre page':'Scanner la première page';
  $('scanner-save').textContent=count?'Enregistrer le PDF · '+count+' page'+(count>1?'s':''):'Enregistrer le PDF';
  $('scanner-count').textContent=count?count+' page'+(count>1?'s':'')+' dans ce document':'Votre document commence ici';
 }
 function render(){
  const pages=scanState.pages;
  if(!pages.some(p=>p.id===selected))selected=pages[0]?.id||'';
  $('scanner-pages').replaceChildren();
  pages.forEach((page,index)=>{
   const card=node('button','scan-page'+(page.id===selected?' selected':''));card.type='button';card.setAttribute('aria-label','Afficher la page '+(index+1));card.setAttribute('aria-pressed',String(page.id===selected));card.dataset.pageId=page.id;
   const image=node('img');image.src=page.preview;image.alt='';card.append(image,node('span','','Page '+(index+1)));
   card.addEventListener('click',()=>{selected=page.id;render();});$('scanner-pages').append(card);
  });
  const preview=pages.find(p=>p.id===selected),index=pages.findIndex(p=>p.id===selected);
  $('scanner-empty').hidden=!!preview;$('scanner-preview-area').hidden=!preview;
  if(preview){$('scanner-preview').src=preview.preview;$('scanner-preview').alt='Aperçu de la page '+(index+1);$('scanner-selected-label').textContent='Page '+(index+1)+' sur '+pages.length;}
  else $('scanner-preview').removeAttribute('src');
  $('scanner-up').disabled=index<=0;$('scanner-down').disabled=index<0||index===pages.length-1;
  $('scanner-destination').textContent=scanState.destination||'Choisissez un emplacement au premier enregistrement.';
  $('scanner-change-destination').textContent=scanState.destination?'Changer l’emplacement':'Choisir l’emplacement';
  updateButtons();
 }
 async function run(label,operation,isScan=false){
  if(working)return;
  setWorking(true,label,isScan);message('');
  try{await operation();}
  catch(error){message(error.message||String(error),true);}
  finally{setWorking(false);}
 }
 function fillOptions(){
  const options=scanState.options||{};
  if(options.source)$('scanner-source').value=options.source;
  if(options.dpi)$('scanner-dpi').value=String(options.dpi);
  if(options.color)$('scanner-color').value=options.color;
 }
 async function refreshDevices(){
  const result=await call('devices');devices=result.devices||[];
  const previous=$('scanner-device').value||scanState.options?.device_id;
  $('scanner-device').replaceChildren();
  for(const device of devices){const option=node('option','',device.name);option.value=device.id;$('scanner-device').append(option);}
  if(!devices.length){const option=node('option','','Aucun scanner détecté');option.value='';$('scanner-device').append(option);message('Allumez votre imprimante et vérifiez son câble. Si elle n’apparaît toujours pas, installez son pilote scanner WIA, puis cliquez sur Actualiser.',true);}
  else if(devices.some(d=>d.id===previous))$('scanner-device').value=previous;
 }
 async function open(){
  if(dialog().open)return;
  $('scanner-success').hidden=true;$('scanner-workspace').hidden=false;$('scanner-name').value='';$('scanner-later').textContent='Reprendre plus tard';message('');dialog().showModal();
  await run('Recherche des scanners…',async()=>{
   scanState=await call('status');fillOptions();render();
   if(scanState.pages.length)message('Votre document en cours a été retrouvé. Vous pouvez ajouter des pages ou enregistrer son PDF.');
   await refreshDevices();
  });
 }
 function close(){
  if(working){message('Patientez, ou arrêtez la numérisation avant de fermer.',true);return;}
  dialog().close();
 }
 async function edit(action){
  if(!selected)return;
  await run('Mise à jour de la page…',async()=>{scanState=await call('edit',{id:selected,action});render();});
 }
 async function chooseDestination(){
  const result=await call('choose_destination');
  if(result.cancelled)return false;
  scanState=result.status;render();return true;
 }
 function initialize(){
  if(initialized)return;initialized=true;
  const button=node('button','button primary small','Scanner un document');button.id='open-scanner';button.type='button';button.addEventListener('click',open);document.querySelector('.explorer-top-actions').prepend(button);
  const top=node('div','dialog-top'),closeButton=node('button','icon-button','×');closeButton.id='scanner-close';closeButton.type='button';closeButton.setAttribute('aria-label','Fermer le scanner');closeButton.addEventListener('click',close);top.append(node('span','eyebrow','NUMÉRISER UN DOCUMENT'),closeButton);
  const d=node('dialog','scanner-dialog');d.id='scanner-dialog';d.setAttribute('aria-labelledby','scanner-title');d.append(top);
  // Only fixed application markup is used here. File and device names use textContent.
  const content=node('div');content.innerHTML=`
   <h2 id="scanner-title">Du papier à vos documents.</h2>
   <p class="scan-intro">Scannez vos pages, vérifiez-les, puis réunissez-les dans un seul PDF.</p>
   <div id="scanner-workspace">
    <div class="scan-layout">
     <div class="scan-controls">
      <label class="field">Votre scanner<select id="scanner-device" aria-label="Votre scanner"><option>Recherche en cours…</option></select></label>
      <button type="button" class="text-action" id="scanner-refresh">Actualiser les appareils</button>
      <label class="field">Emplacement de la feuille<select id="scanner-source"><option value="flatbed">Vitre du scanner</option><option value="feeder">Chargeur de feuilles · une page à la fois</option></select></label>
      <div class="scan-settings"><label class="field">Qualité<select id="scanner-dpi"><option value="150">150 ppp · léger</option><option value="300" selected>300 ppp · conseillé</option><option value="600">600 ppp · fin</option></select></label><label class="field">Couleur<select id="scanner-color"><option value="color">Couleur</option><option value="gray">Niveaux de gris</option></select></label></div>
      <button type="button" class="button primary scan-capture" id="scanner-capture">Scanner la première page</button>
      <p class="scan-tip">Posez une feuille sur la vitre, ou dans le chargeur. Pour un verso, retournez la feuille et ajoutez une page.</p>
      <div id="scanner-progress" class="scan-progress" role="status" hidden><span class="scan-spinner" aria-hidden="true"></span><span id="scanner-progress-text"></span></div>
      <button type="button" class="button small" id="scanner-stop" hidden>Arrêter la numérisation</button>
     </div>
     <div class="scan-document">
      <div class="scan-document-heading"><strong id="scanner-count">Votre document commence ici</strong><span>100 pages maximum</span></div>
      <div id="scanner-empty" class="scan-empty"><span aria-hidden="true">▤</span><strong>Un PDF, autant de pages que nécessaire.</strong><p>La première page apparaîtra ici après la numérisation.</p></div>
      <div id="scanner-preview-area" hidden><div class="scan-preview"><img id="scanner-preview" alt="Aperçu de la page"></div><div class="scan-page-tools"><strong id="scanner-selected-label"></strong><div><button type="button" class="button small" id="scanner-up" title="Déplacer la page avant">← Avant</button><button type="button" class="button small" id="scanner-down" title="Déplacer la page après">Après →</button><button type="button" class="button small" id="scanner-rotate">↻ Tourner</button><button type="button" class="text-action destructive" id="scanner-remove">Retirer</button></div></div></div>
      <div id="scanner-pages" class="scan-pages" aria-label="Pages du document"></div>
     </div>
    </div>
    <div class="scan-save-area"><label class="field">Numéro du document <span>obligatoire</span><div class="scan-name"><input id="scanner-name" maxlength="100" inputmode="numeric" pattern="[0-9]+" required placeholder="Ex. 2598"></div></label><div><p class="scan-destination">Le sous-dossier et le PDF portent le même nom : client-exemple suivi du numéro.<span id="scanner-destination"></span></p><button type="button" class="text-action" id="scanner-change-destination">Choisir l’emplacement</button></div></div>
   </div>
   <p id="scanner-message" class="scan-message" role="status" aria-live="polite"></p>
   <div id="scanner-success" class="scan-success" hidden><span aria-hidden="true">✓</span><h3>Votre PDF est enregistré.</h3><strong id="scanner-saved-name"></strong><p id="scanner-saved-detail"></p><button type="button" class="button" id="scanner-new">Scanner un autre document</button></div>
   <div class="dialog-actions scan-footer"><button type="button" class="text-action destructive" id="scanner-discard" hidden>Abandonner ce document</button><button type="button" class="button" id="scanner-later">Reprendre plus tard</button><button type="button" class="button primary" id="scanner-save" disabled>Enregistrer le PDF</button></div>
  `;d.append(content);document.body.append(d);
  d.addEventListener('cancel',event=>{event.preventDefault();close();});
  $('scanner-later').addEventListener('click',close);
  $('scanner-name').addEventListener('input',updateButtons);
  $('scanner-change-destination').addEventListener('click',()=>run('Choix du dossier d’enregistrement…',chooseDestination));
  $('scanner-refresh').addEventListener('click',()=>run('Recherche des scanners…',refreshDevices));
  $('scanner-capture').addEventListener('click',()=>run('Numérisation de la page '+(scanState.pages.length+1)+'…',async()=>{
   scanState=await call('scan',{device_id:$('scanner-device').value,source:$('scanner-source').value,dpi:Number($('scanner-dpi').value),color:$('scanner-color').value});
   selected=scanState.pages.at(-1)?.id||'';render();message('Page ajoutée. Changez la feuille pour continuer, ou enregistrez votre PDF.');
  },true));
  $('scanner-stop').addEventListener('click',async()=>{if(!scanning)return;$('scanner-stop').disabled=true;try{await call('cancel');}catch(error){message(error.message,true);}});
  for(const action of ['up','down','rotate','remove'])$('scanner-'+action).addEventListener('click',()=>edit(action));
  $('scanner-discard').addEventListener('click',()=>{
   const confirmDialog=node('dialog','scan-confirm-dialog'),heading=node('h2','','Abandonner ce document ?'),description=node('p','','Les pages scannées de ce document seront effacées. Vos PDF déjà enregistrés sont conservés.'),actions=node('div','dialog-actions'),cancel=node('button','button','Conserver les pages'),confirm=node('button','button danger','Abandonner');
   cancel.type=confirm.type='button';cancel.addEventListener('click',()=>confirmDialog.close());confirm.addEventListener('click',async()=>{confirmDialog.close();await run('Suppression des pages…',async()=>{scanState=await call('discard');selected='';render();message('Vous pouvez commencer un nouveau document.');});});actions.append(cancel,confirm);confirmDialog.append(heading,description,actions);document.body.append(confirmDialog);confirmDialog.addEventListener('close',()=>confirmDialog.remove());confirmDialog.showModal();
  });
  $('scanner-save').addEventListener('click',()=>run('Assemblage et enregistrement du PDF…',async()=>{
   if(!scanState.destination_configured&&!await chooseDestination())return;
   const saved=await call('save',{name:$('scanner-name').value});
   scanState={...scanState,pages:[],saved};$('scanner-saved-name').textContent=saved.name;$('scanner-saved-detail').textContent=saved.pages+' page'+(saved.pages>1?'s':'')+' · '+saved.path;
   $('scanner-workspace').hidden=true;$('scanner-success').hidden=false;message('');$('scanner-later').textContent='Terminer';
   explorerFolder='root';$('explorer-search').value='';await showView('documents');
  }));
  $('scanner-new').addEventListener('click',()=>{dialog().close();$('scanner-later').textContent='Reprendre plus tard';open();});
 }
 return {initialize,open};
})();
