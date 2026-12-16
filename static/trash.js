'use strict';
let deletionPlan=null;
function deleteButton(kind,id,label){const button=node('button','text-action destructive trash-trigger','Supprimer');button.type='button';button.setAttribute('aria-label','Supprimer '+label);button.addEventListener('click',()=>requestDelete(kind,id).catch(e=>toast(e.message)));return button;}
async function requestDelete(kind,id){
 if(current?.state==='draft')await flushSave();
 deletionPlan=await post('/api/trash/preview',{kind,id});
 all('dialog[open]').forEach(dialog=>dialog.close());$('delete-title').textContent='Supprimer '+deletionPlan.label+' ?';$('delete-description').textContent=deletionPlan.detail;$('delete-eyebrow').textContent=kind==='client'?'SUPPRIMER UN CLIENT':'SUPPRIMER UN DOCUMENT';$('delete-note').textContent=kind==='client'?'Vous pourrez restaurer ce client et retrouver ses chantiers depuis la corbeille.':'Le numéro est libéré dans la corbeille. La restauration sera possible tant qu’aucun document actif ne reprend ce numéro.';$('delete-error').hidden=true;$('delete-dialog').showModal();
}
async function refreshAfterTrash(){
 await refresh();if(current&&!state.documents.some(d=>d.id===current.id)){current=null;editTick=0;savedTick=0;clearTimeout(saveTimer);if(document.body.dataset.activeView==='editor')await showView('documents',false);}
 if(current){renderClientSelect();renderContacts();renderProjects();}
 if(document.body.dataset.activeView==='ledger')await refreshLedger();if(['documents','library'].includes(document.body.dataset.activeView))await refreshLibrary();
}
$('delete-confirm').addEventListener('click',async()=>{if(!deletionPlan)return;$('delete-confirm').disabled=true;try{const client=deletionPlan.kind==='client';await post('/api/trash/delete',deletionPlan);$('delete-dialog').close();deletionPlan=null;await refreshAfterTrash();toast((client?'Client':'Élément')+' placé dans la corbeille. Vous pouvez le restaurer.');}catch(error){$('delete-error').textContent=error.message;$('delete-error').hidden=false;}finally{$('delete-confirm').disabled=false;}});
async function renderTrash(){
 const result=await api('/api/trash');$('trash-list').replaceChildren();$('trash-empty').hidden=result.items.length>0;
 for(const item of result.items){const line=node('div','trash-row'),info=node('div'),restore=node('button','button small','Restaurer');info.append(node('strong','',item.label),node('small','','Supprimé le '+new Date(item.deleted_at).toLocaleDateString('fr-FR')+(item.count>1?' · '+item.count+' éléments liés':'')));restore.type='button';restore.setAttribute('aria-label','Restaurer '+item.label);restore.addEventListener('click',async()=>{restore.disabled=true;try{await post('/api/trash/restore',{batch_id:item.batch_id});await refreshAfterTrash();await renderTrash();toast('Élément et données associées restaurés.');}catch(error){toast(error.message);restore.disabled=false;}});line.append(info,restore);$('trash-list').append(line);}
}
async function showTrash(){if(current?.state==='draft')await flushSave();await renderTrash();$('trash-dialog').showModal();}
for(const id of ['open-trash','mobile-trash'])$(id).addEventListener('click',()=>{if($('mobile-tools').open)$('mobile-tools').open=false;showTrash().catch(e=>toast(e.message));});
