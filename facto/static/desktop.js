'use strict';
if(document.querySelector('meta[name="facto-desktop"]')?.content==='true'){
 let nativeReadyResolve,busy=0;
 const nativeReady=new Promise(resolve=>nativeReadyResolve=resolve);
 const native=async(method,...args)=>{await nativeReady;return window.pywebview.api[method](token,...args);};
 window.factoDesktop={
  call:native,
  async scanner(action,data){
   if(action==='cancel')return native('scanner',action);
   busy++;try{return await native('scanner',action,data);}finally{busy--;}
  },
  async chooseWorkspace(){
   if(busy){toast('Attendez la fin de l’enregistrement avant de changer de dossier.');return;}
   const button=$('workspace-change');if(button)button.disabled=true;
   try{await flushSave();if(companyDirty){await saveCompany();if(companyDirty)throw Error('Enregistrez les coordonnées de l’entreprise avant de changer de dossier.');}document.body.classList.add('workspace-switching');const result=await native('choose_workspace');if(!result.cancelled)location.replace('/');}
   catch(error){toast(error.message||String(error));}
   finally{document.body.classList.remove('workspace-switching');if(button)button.disabled=false;}
  },
  async workspaceChanged(){if(document.querySelector('dialog[open]'))return;const view=document.body.dataset.activeView,typing=document.activeElement?.matches('input,textarea,select');try{if(view==='documents'&&!typing){await refresh();await refreshExplorer();}else if(view==='ledger'&&!typing)await refreshLedger();else if(view==='editor')await refreshInvoiceFile();}catch(error){toast(error.message);}},
  async download(path,name){busy++;try{const result=await native('export',path,name);if(!result.cancelled)toast('Fichier enregistré : '+result.name);return result;}finally{busy--; }},
  async backup(){await flushSave();return this.download('/api/backup','facto-sauvegarde-'+state.today+'.zip');},
  async requestClose(){
   try{if(busy)throw Error('Un fichier est en cours d’enregistrement. Patientez avant de fermer.');await flushSave();if(companyDirty){await saveCompany();if(companyDirty)throw Error('Les informations de l’entreprise ne sont pas encore enregistrées.');}await native('close_ready',true);}
   catch(error){toast('Facto reste ouvert : '+error.message);await native('close_ready',false);}
  }
 };
 window.addEventListener('pywebviewready',async()=>{
  nativeReadyResolve();
  try{
   const info=await native('ready');
   document.body.classList.add('desktop-app');
   if(info.workspace&&window.factoScanner)window.factoScanner.initialize();
   const note=document.querySelector('.local-note');if(note)note.lastChild.textContent=' Application Windows · données locales';
   $('quit').lastChild.textContent=' Fermer Facto';$('mobile-quit').textContent='Fermer Facto';
   const about=node('button','side-action desktop-about','Facto pour Windows · '+info.version);about.type='button';
   const dialog=node('dialog','desktop-about-dialog'),top=node('div','dialog-top'),close=node('button','icon-button','×');close.type='button';close.setAttribute('aria-label','Fermer les informations');close.addEventListener('click',()=>dialog.close());top.append(node('span','eyebrow','FACTO POUR WINDOWS'),close);
   const folder=node('button','button','Ouvrir mon dossier'),backup=node('button','button primary','Créer une sauvegarde');folder.addEventListener('click',()=>native('open_data_folder').catch(e=>toast(e.message)));backup.addEventListener('click',async()=>{dialog.close();try{await window.factoDesktop.backup();}catch(e){toast(e.message);}});
   const actions=node('div','dialog-actions');if(info.admin)actions.append(backup);else actions.append(folder,backup);
   dialog.append(top,node('h2','','Facto, sur votre PC.'),node('p','','Version '+info.version+' · Vos fichiers et vos factures restent sur cet ordinateur.'),node('p','desktop-data-location',info.workspace?.path||info.data_directory),actions);document.body.append(dialog);
   about.addEventListener('click',()=>dialog.showModal());document.querySelector('.sidebar-bottom').insertBefore(about,note);
   if(info.can_choose_workspace){
    const bar=node('div','workspace-folder-bar'),identity=node('div'),name=node('strong','',info.workspace?.name||'Dossier suivi'),path=node('span','',info.workspace?.path||''),change=node('button','button small','Changer de dossier'),refresh=node('button','text-action','Actualiser');
    change.id='workspace-change';change.type='button';change.addEventListener('click',()=>window.factoDesktop.chooseWorkspace());refresh.type='button';refresh.addEventListener('click',()=>refreshExplorer().catch(e=>toast(e.message)));identity.append(name,path);bar.append(identity,refresh,change);document.querySelector('.explorer-heading').after(bar);
    const switcher=node('button','side-action','Changer de dossier');switcher.type='button';switcher.addEventListener('click',()=>window.factoDesktop.chooseWorkspace());document.querySelector('.sidebar-bottom').insertBefore(switcher,about);
    const aboutChange=node('button','button','Changer de dossier');aboutChange.addEventListener('click',()=>{dialog.close();window.factoDesktop.chooseWorkspace();});actions.prepend(aboutChange);
   }
   const openOriginal=node('button','button','Ouvrir avec Windows');openOriginal.type='button';openOriginal.addEventListener('click',()=>{if(librarySelected)native('open_original',librarySelected.id).catch(e=>toast(e.message));});$('library-download').before(openOriginal);
   document.dispatchEvent(new CustomEvent('facto-desktop-ready',{detail:info}));
  }catch(error){toast('La connexion avec Windows n’a pas abouti : '+error.message);}
 });
}
