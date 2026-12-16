'use strict';
let libraryState={items:[],categories:{},category_counts:{},years:[],summary:{}},libraryCategory='',libraryPage=1,libraryReview=false,libraryTimer,libraryRequest=0;
let librarySelected=null,libraryBlob=null,libraryObjectURL='',libraryPreviewURL='';
function fileSize(bytes){return bytes>=1e9?(bytes/1e9).toFixed(2)+' Go':bytes>=1e6?(bytes/1e6).toFixed(1)+' Mo':Math.max(1,Math.round(bytes/1000))+' Ko';}
async function refreshLibrary(page=1){
 if(typeof refreshExplorer==='function')return refreshExplorer(page);
 const sequence=++libraryRequest;libraryPage=page;$('library-loading').hidden=false;$('library-list').inert=true;
 const params=new URLSearchParams({q:$('library-search').value.trim(),category:libraryCategory,year:$('library-year').value,page:String(page),review:libraryReview?'1':'0'});
 try{const result=await api('/api/library?'+params);if(sequence!==libraryRequest)return;libraryState=result;renderLibrary();}finally{if(sequence===libraryRequest){$('library-loading').hidden=true;$('library-list').inert=false;}}
}
function renderLibrary(){
 const selectedYear=$('library-year').value;$('library-year').replaceChildren(new Option('Toutes les années',''),...libraryState.years.map(year=>new Option(year,year)));if(libraryState.years.includes(selectedYear))$('library-year').value=selectedYear;
 const summary=libraryState.summary;$('library-import-summary').hidden=!summary.source_files;
 $('library-import-summary').textContent=summary.scope?`${summary.kept_files||0} fichiers liés à ${summary.scope} · ${summary.scope_removed_files||0} autres fichiers retirés de l’application. L’archive d’origine est conservée.`:summary.source_files?`${summary.kept_files||0} fichiers conservés · ${summary.exact_duplicates||0} doublons regroupés · ${summary.excluded_files||0} fichiers hors entreprise mis à part. L’archive d’origine est conservée.`:'';
 const categories=$('library-categories');categories.replaceChildren();
 for(const [key,label]of[['','Tous les fichiers'],...Object.entries(libraryState.categories)]){
  const count=key?(libraryState.category_counts[key]||0):Object.values(libraryState.category_counts).reduce((a,b)=>a+b,0);if(!count&&key)continue;
  const button=node('button','library-category'+(libraryCategory===key?' active':''));button.type='button';button.append(node('span','',label),node('strong','',String(count)));button.addEventListener('click',()=>{libraryCategory=key;refreshLibrary().catch(e=>toast(e.message));});categories.append(button);
 }
 $('library-review').classList.toggle('active',libraryReview);$('library-review').textContent=libraryReview?'Afficher tous les fichiers':'Voir les points à vérifier';
 const list=$('library-list');list.replaceChildren();$('library-empty').hidden=libraryState.items.length>0;
 for(const item of libraryState.items){
  const row=node('article','library-row'),icon=node('div','library-file-icon',item.extension.replace('.','').toUpperCase()||'DOC'),info=node('div','library-row-info'),open=node('button','document-link',item.title);open.type='button';open.addEventListener('click',()=>openArchive(item.id).catch(e=>toast(e.message)));info.append(open);
  const meta=node('div','library-row-meta');meta.append(node('span','',libraryState.categories[item.category]||'Document'));for(const value of[item.date?day(item.date):item.year,item.client_name,fileSize(item.bytes)])if(value)meta.append(node('span','',value));info.append(meta);
  if(item.snippet)info.append(node('p','library-snippet',item.snippet));
  if(item.needs_review){const badge=node('span','badge','À vérifier');badge.dataset.tone='orange';info.append(badge);}
  if(item.source_count>1)info.append(node('span','library-copy-count',item.source_count+' exemplaires regroupés'));
  const actions=node('div','library-row-actions'),view=node('button','button small','Voir');view.type='button';view.setAttribute('aria-label','Voir '+item.title);view.addEventListener('click',()=>openArchive(item.id).catch(e=>toast(e.message)));actions.append(view);
  if(item.can_reuse){const reuse=node('button','text-action','Reprendre les travaux');reuse.type='button';reuse.addEventListener('click',()=>reuseArchive(item.id).catch(e=>toast(e.message)));actions.append(reuse);}
  actions.append(deleteButton('archive',item.id,item.title));row.append(icon,info,actions);list.append(row);
 }
 $('library-count').textContent=libraryState.total+' fichier'+(libraryState.total>1?'s':'');$('library-page').textContent='Page '+libraryState.page+' / '+libraryState.pages;$('library-previous').disabled=libraryState.page<=1;$('library-next').disabled=libraryState.page>=libraryState.pages;
}
async function openArchive(id){
 const item=await api('/api/library/item?id='+encodeURIComponent(id));librarySelected=item;libraryBlob=null;
 if(libraryObjectURL){URL.revokeObjectURL(libraryObjectURL);libraryObjectURL='';}if(libraryPreviewURL){URL.revokeObjectURL(libraryPreviewURL);libraryPreviewURL='';}
 const data=item.data;$('library-detail-title').textContent=item.title;$('library-detail-category').textContent=libraryState.categories[item.category]||'DOCUMENT ORIGINAL';
 const metadata=$('library-detail-metadata');metadata.replaceChildren();
 const own=data.own||{},entries=[['Fichier',item.name],['Numéro de suivi',own.tracking_number||own.number],['Numéro imprimé sur l’original',own.tracking_number?own.number:''],['Correction confirmée',own.correction_note||''],['Client / dossier',item.client_name],['Date',item.date?day(item.date):item.year],['Référence',own.work_reference||''],['Bon de commande',own.order_number||''],['Taille',fileSize(data.bytes)]];
 if(own.net_cents!==undefined)entries.push(['Total HT',currency(own.net_cents)],['TVA',currency(own.vat_cents)],['Total TTC',currency(own.total_cents)]);
 for(const [label,value]of entries)if(value){const row=node('div','library-property');row.append(node('span','',label),node('strong','',String(value)));metadata.append(row);}
 $('library-detail-review').hidden=!data.needs_review;$('library-detail-review').replaceChildren(node('strong','','À vérifier'),...((data.review_reasons||[]).map(reason=>node('p','',reason))));
 $('library-detail-sources').replaceChildren(...(data.sources||[]).map(path=>node('p','',path)));$('library-index-note').textContent=data.index_note||'';
 $('library-reuse').hidden=!(own.description&&own.net_cents!==undefined);$('library-show-payment').hidden=!item.ledger_id;$('library-original').replaceChildren(node('p','library-original-message','Ouverture de l’original…'));
 if(!$('library-dialog').open)$('library-dialog').showModal();
 if(window.factoDesktop&&data.workspace&&!['.png','.jpg','.jpeg'].includes(data.extension)){libraryBlob={native:true};$('library-original').replaceChildren(node('p','library-original-message','Ce fichier reste dans votre dossier. « Ouvrir avec Windows » permet de le consulter avec votre application habituelle.'));return;}
 const response=await fetch('/api/library/file?id='+encodeURIComponent(id),{headers:{'X-Facto-Token':token},cache:'no-store'});
 if(!response.ok)throw Error('L’original ne peut pas être ouvert.');
 const blob=await response.blob();if(librarySelected?.id!==id||!$('library-dialog').open)return;libraryBlob=blob;libraryObjectURL=URL.createObjectURL(blob);
 const holder=$('library-original');holder.replaceChildren();
 if(data.extension==='.pdf'){
  if(data.preview_path){const preview=await fetch('/api/library/preview?id='+encodeURIComponent(id),{headers:{'X-Facto-Token':token},cache:'no-store'});if(!preview.ok)throw Error('L’aperçu ne peut pas être ouvert.');const previewBlob=await preview.blob();if(librarySelected?.id!==id||!$('library-dialog').open)return;libraryPreviewURL=URL.createObjectURL(previewBlob);const img=document.createElement('img');img.alt='Aperçu de la première page de '+item.name;img.className='library-pdf-preview';img.src=libraryPreviewURL;holder.append(node('p','library-preview-caption','Première page'+(data.pages>1?' · '+data.pages+' pages dans l’original':'')+' · Télécharger l’original pour le consulter en entier'),img);}
  else holder.append(node('p','library-original-message','Le PDF original est disponible avec le bouton Télécharger l’original.'));
 }
 else if(['.jpg','.jpeg','.png'].includes(data.extension)){const img=document.createElement('img');img.alt=item.name;img.src=libraryObjectURL;holder.append(img);}
 else{holder.append(node('p','library-original-message',data.extension==='.lnk'?'Raccourci Windows original, disponible en téléchargement.':'Document original à télécharger pour l’ouvrir dans votre logiciel habituel.'));if(data.excerpt)holder.append(node('pre','library-text-excerpt',data.excerpt));}
}
async function reuseArchive(id){
 if(current?.state==='draft')await flushSave();const document=await post('/api/library/reuse',{id,type:'invoice'});if($('library-dialog').open)$('library-dialog').close();await openDocument(document);await refresh();setEditorStep(1);toast('Travaux repris depuis l’archive. Vérifiez le prix global et la TVA avant de terminer.');
}
$('library-search').addEventListener('input',()=>{clearTimeout(libraryTimer);libraryRequest++;$('library-list').inert=true;$('library-loading').hidden=false;libraryTimer=setTimeout(()=>refreshLibrary().catch(e=>toast(e.message)),250);});
$('library-year').addEventListener('change',()=>refreshLibrary().catch(e=>toast(e.message)));
$('library-reset').addEventListener('click',()=>{libraryCategory='';libraryReview=false;$('library-search').value='';$('library-year').value='';refreshLibrary().catch(e=>toast(e.message));});
$('library-review').addEventListener('click',()=>{libraryReview=!libraryReview;libraryCategory='';refreshLibrary().catch(e=>toast(e.message));});
$('library-previous').addEventListener('click',()=>refreshLibrary(Math.max(1,libraryPage-1)).catch(e=>toast(e.message)));$('library-next').addEventListener('click',()=>refreshLibrary(libraryPage+1).catch(e=>toast(e.message)));
$('library-download').addEventListener('click',()=>{if(!libraryBlob||!librarySelected)return;if(window.factoDesktop){window.factoDesktop.download('/api/library/file?id='+encodeURIComponent(librarySelected.id),librarySelected.name).catch(e=>toast(e.message));return;}const a=document.createElement('a');a.href=libraryObjectURL;a.download=librarySelected.name;document.body.append(a);a.click();a.remove();});
$('library-reuse').addEventListener('click',()=>{if(librarySelected)reuseArchive(librarySelected.id).catch(e=>toast(e.message));});
$('library-delete').addEventListener('click',()=>{if(librarySelected)requestDelete(librarySelected.entry_id?'entry':'archive',librarySelected.entry_id||librarySelected.id).catch(e=>toast(e.message));});
$('library-show-payment').addEventListener('click',async()=>{if(!librarySelected?.ledger_id)return;const id=librarySelected.ledger_id;$('library-dialog').close();try{await showView('ledger');openLedgerDetail(id);}catch(error){toast(error.message);}});
$('library-dialog').addEventListener('close',()=>{librarySelected=null;libraryBlob=null;$('library-original').replaceChildren();if(libraryObjectURL){URL.revokeObjectURL(libraryObjectURL);libraryObjectURL='';}if(libraryPreviewURL){URL.revokeObjectURL(libraryPreviewURL);libraryPreviewURL='';}});
