'use strict';
const welcomeToken=document.querySelector('meta[name="facto-token"]').content;
const welcomeButton=document.getElementById('choose-workspace'),welcomeStatus=document.getElementById('workspace-status');
window.factoDesktop={requestClose:()=>window.pywebview.api.close_ready(welcomeToken,true)};
window.addEventListener('pywebviewready',async()=>{
 try{const info=await window.pywebview.api.ready(welcomeToken);welcomeButton.disabled=false;welcomeStatus.textContent=info.workspace_error||'Vous pourrez changer de dossier à tout moment.';}
 catch(error){welcomeStatus.textContent='La connexion avec Windows a échoué. Relancez Facto.';}
});
welcomeButton.addEventListener('click',async()=>{
 welcomeButton.disabled=true;welcomeStatus.textContent='Choisissez un dossier dans la fenêtre Windows. Son ouverture peut prendre quelques instants.';
 try{const result=await window.pywebview.api.choose_workspace(welcomeToken);if(!result.cancelled){location.replace('/');return;}welcomeStatus.textContent='Aucun dossier choisi. Vos fichiers restent à leur place.';}
 catch(error){welcomeStatus.textContent=error.message||String(error);}
 finally{welcomeButton.disabled=false;}
});
