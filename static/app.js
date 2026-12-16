'use strict';
const $=id=>document.getElementById(id),all=selector=>Array.from(document.querySelectorAll(selector));
const token=document.querySelector('meta[name="facto-token"]').content;
const money=new Intl.NumberFormat('fr-FR',{style:'currency',currency:'EUR'});
let state={company:{},numbering:{},clients:[],projects:[],documents:[],stats:{},today:''},current=null,filter='all';
let editTick=0,savedTick=0,saveTimer,pendingSave=null,saveError='',toastTimer,paymentRequest='';
let companyLogo='',companyDirty=false,companyTick=0,companyInitialized=false;
let editorStep=0,clientExpanded=true;
const clone=value=>JSON.parse(JSON.stringify(value));
const currency=cents=>money.format(Number(cents||0)/100);
const day=value=>value?new Date(value+'T12:00:00').toLocaleDateString('fr-FR'):'—';
const node=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;};

async function api(path,options={}){
 const headers={'X-Facto-Token':token,...options.headers};if(options.body)headers['Content-Type']='application/json';
 const response=await fetch(path,{...options,headers,cache:'no-store'});
 if(!response.ok){let error;try{error=await response.json();}catch(_){error={error:'La demande n’a pas abouti.'};}throw Error(error.error||'Action impossible.');}
 return response.json();
}
const post=(path,data={})=>api(path,{method:'POST',body:JSON.stringify(data)});
function toast(message){clearTimeout(toastTimer);$('toast').textContent=message;$('toast').hidden=false;toastTimer=setTimeout(()=>$('toast').hidden=true,6500);}
function tone(status){return ['Payée','Accepté'].includes(status)?'green':['En retard','Refusé'].includes(status)?'red':['À régler','Partiellement payée','Expiré'].includes(status)?'orange':['Émis','Avoir émis','Avoir total'].includes(status)?'blue':'';}
function title(type){return {invoice:'Facture',quote:'Devis',credit:'Avoir'}[type]||'Document';}
function plannedInvoiceNumber(){if(current?.type!=='invoice')return '';return current.data.numbering_mode==='manual'?String(current.data.manual_number||'').trim():state.numbering.invoice_format==='date'?String(current.data.date||'').replace(/-/g,''):'';}
function renderNumberingChoice(){
 if(!current)return;const invoice=current.type==='invoice',manual=current.data.numbering_mode==='manual',locked=current.state!=='draft';
 $('invoice-numbering-choice').hidden=!invoice;$('manual-number-field').hidden=!manual;
 $('manual-number').disabled=locked||!manual;$('invoice-numbering-mode').disabled=locked;
 $('invoice-numbering-hint').textContent=manual?'Saisissez le numéro souhaité. Il doit être différent des numéros des documents actifs.':'Le numéro reprend la date d’émission. Le numéro d’une facture dans la corbeille peut être réutilisé.';
}
function syncInvoiceNumberingFields(){
 if(!current||current.type!=='invoice'||current.state!=='draft')return false;
 let changed=false;for(const[id,key]of[['invoice-numbering-mode','numbering_mode'],['manual-number','manual_number']]){const input=$(id);if(!input.disabled&&String(input.value).trim()!==String(current.data[key]||'').trim()){current.data[key]=input.value;changed=true;}}
 return changed;
}
for(const eventName of ['change','focusout','keyup'])document.addEventListener(eventName,event=>{if(event.target.matches('#invoice-numbering-mode,#manual-number')&&syncInvoiceNumberingFields())markDirty();});
function setBadge(element,status){element.textContent=status;element.dataset.tone=tone(status);}
async function refresh(){state=await api('/api/status');renderWorkspace();renderDocuments();renderClients();return state;}
function renderWorkspace(){
 $('workspace-name').textContent=state.company.name||'Votre entreprise';$('workspace-avatar').textContent=(state.company.name||'V').slice(0,1).toUpperCase();
 $('nav-count').textContent=state.documents.filter(d=>!d.demo).length;$('today-label').textContent=day(state.today);
 $('stat-due').textContent=currency(state.stats.due_cents);$('stat-invoices').textContent=state.stats.invoices||0;$('stat-drafts').textContent=state.stats.drafts||0;
 $('setup-banner').hidden=!!(state.company.name&&state.company.siren&&state.company.vat_number);
 $('quick-model').hidden=!state.projects?.length&&!state.documents.some(d=>d.reference_sample);
 $('quick-model').lastChild.textContent=state.projects?.length?' Reprendre un chantier':' Reprendre mon modèle';
}
async function showView(view,flush=true){
 if(view==='library')view='documents';
 if(flush&&current&&current.state==='draft')await flushSave();
 all('.view').forEach(e=>e.hidden=e.id!==view+'-view');
 all('[data-view]').forEach(e=>e.classList.toggle('active',e.dataset.view===(view==='editor'?'documents':view)));
 $('page-label').textContent={documents:'Documents',editor:'Préparer un document',company:'Mon entreprise',clients:'Clients',ledger:'Paiements',library:'Fichiers'}[view];
 document.body.dataset.activeView=view;
 if(view==='company'&&!companyDirty)fillCompany();
 if(view==='documents'){await refresh();await refreshExplorer();}
 if(view==='ledger')await refreshLedger();
 if(view==='library')await refreshLibrary();
 if(view!=='editor'&&view!=='documents')history.replaceState(null,'',location.pathname+(['ledger','library'].includes(view)?'?view='+view:''));
 window.scrollTo({top:0,behavior:'instant'});
 window.uiMotion?.view(view);
}
function renderDocuments(){
 const query=$('document-search').value.toLocaleLowerCase('fr-FR');
 const docs=state.documents.filter(d=>(filter==='all'||d.type===filter)&&(!query||[d.number,d.client_name,d.contact,d.title,d.work_reference,title(d.type)].join(' ').toLocaleLowerCase('fr-FR').includes(query)));
 $('document-rows').replaceChildren();$('empty-documents').hidden=docs.length>0||state.documents.length>0;$('empty-search').hidden=docs.length>0||state.documents.length===0;
 $('document-count').textContent=docs.length+' document'+(docs.length>1?'s':'');
 for(const doc of docs){
  const row=node('tr'),identifier=node('td'),open=node('button','document-link',doc.number||`${title(doc.type)} · ${doc.demo?'spécimen':'brouillon'}`);open.type='button';open.addEventListener('click',()=>openDocument(doc.id).catch(e=>toast(e.message)));
  identifier.append(open,node('small','',doc.title||doc.work_reference||'Sans objet'));row.append(identifier,node('td','',doc.client_name||'Client à renseigner'),node('td','',day(doc.date)),node('td','',currency(doc.totals.total_cents*(doc.type==='credit'?-1:1))));
  const status=node('td'),badge=node('span','badge');setBadge(badge,doc.status);status.append(badge);const mobileBadge=node('small','badge mobile-status');setBadge(mobileBadge,doc.status);identifier.append(mobileBadge);const last=node('td');const arrow=node('button','text-action','↗');arrow.type='button';arrow.setAttribute('aria-label','Ouvrir '+(doc.number||title(doc.type)));arrow.addEventListener('click',()=>openDocument(doc.id).catch(e=>toast(e.message)));last.append(arrow,deleteButton('document',doc.id,doc.number||title(doc.type)));row.append(status,last);row.addEventListener('click',event=>{if(!event.target.closest('button,a'))openDocument(doc.id).catch(e=>toast(e.message));});$('document-rows').append(row);
 }
}

function scaled(value,places){
 const string=String(value||'0').replace(/[,]/g,'.').replace(/[\s\u00a0]/g,'');
 if(!/^\d*(\.\d*)?$/.test(string))return 0n;
 const [whole='',fraction='']=string.split('.'),base=10n**BigInt(places),digits=(fraction+'0'.repeat(places)).slice(0,places);
 let result=BigInt(whole||'0')*base+BigInt(digits||'0');if(Number(fraction[places]||'0')>=5)result++;return result;
}
const rounded=(numerator,denominator)=>(numerator+denominator/2n)/denominator;
function calculate(items){
 const bases=new Map(),lines=[];let net=0n;
 for(const item of items){
  const quantity=scaled(item.quantity,3),price=scaled(item.unit_price,2),discount=scaled(item.discount,2),rate=scaled(item.vat,2);
  const amount=rounded(quantity*price*(10000n-(discount>10000n?10000n:discount)),10000000n);net+=amount;
  bases.set(rate,(bases.get(rate)||0n)+amount);lines.push(Number(amount));
 }
 const breakdown=Array.from(bases,([rate,base])=>({rate:Number(rate)/100,base:Number(base),vat:Number(rounded(base*rate,10000n))})).sort((a,b)=>b.rate-a.rate);
 const vat=breakdown.reduce((sum,row)=>sum+row.vat,0);return{net:Number(net),vat,total:Number(net)+vat,breakdown,lines};
}
function markDirty(){
 if(!current||current.state!=='draft')return;
 syncWorkFields();
 syncInvoiceNumberingFields();
 editTick++;saveError='';$('editor-error').hidden=true;$('save-status').textContent='Modifications en cours…';$('save-status').dataset.state='saving';
 clearTimeout(saveTimer);saveTimer=setTimeout(()=>saveCurrent().catch(()=>{}),650);renderPaper();renderTotals();renderReadiness();
}
async function saveCurrent(){
 if(!current||current.state!=='draft'||editTick===savedTick)return;
 if(pendingSave){await pendingSave;if(editTick!==savedTick)return saveCurrent();return;}
 const id=current.id,captured=editTick,revision=current.revision,payload=clone(current.data);
 pendingSave=(async()=>{
  try{
   const result=await post('/api/save',{id,data:payload,revision});
   if(current?.id===id){current.revision=result.revision;if(editTick===captured)current.data=result.data;savedTick=captured;saveError='';$('save-status').textContent=(window.factoSavedLabel||'Enregistré sur cet ordinateur');$('save-status').dataset.state='';renderTotals();renderPaper();renderReadiness();}
  }catch(error){saveError=error.message;$('save-status').textContent='À vérifier avant enregistrement';$('save-status').dataset.state='error';$('editor-error').textContent=error.message;$('editor-error').hidden=false;throw error;}
 })();
 try{await pendingSave;}finally{pendingSave=null;}
 if(current?.id===id&&editTick!==savedTick)return saveCurrent();
}
async function flushSave(){const workChanged=syncWorkFields(),numberChanged=syncInvoiceNumberingFields();if(workChanged||numberChanged)markDirty();clearTimeout(saveTimer);if(pendingSave)await pendingSave;if(current?.state==='draft'&&editTick!==savedTick)await saveCurrent();if(saveError)throw Error(saveError);}
async function openDocument(input){
 if(current?.state==='draft')await flushSave();
 current=typeof input==='string'?await api('/api/document?id='+encodeURIComponent(input)):input;
 preparePricingData(current.data);
 history.replaceState(null,'',location.pathname+'?document='+encodeURIComponent(current.id));
 editTick=savedTick=0;saveError='';clearTimeout(saveTimer);editorStep=current.state==='draft'?0:2;clientExpanded=!current.data.client_id;renderEditor();await showView('editor',false);await refreshInvoiceFile();
}
let invoiceFileRequest=0;
async function refreshInvoiceFile(){
 const sequence=++invoiceFileRequest,notice=$('invoice-file-notice');
 if(!current||current.type!=='invoice'||current.state==='draft'||current.demo){notice.hidden=true;return;}
 const id=current.id;
 try{
  const result=await api('/api/invoice-file?id='+encodeURIComponent(id));
  if(sequence!==invoiceFileRequest||current?.id!==id)return;
  notice.hidden=!result.enabled;if(!result.enabled)return;
  const saved=result.status==='saved';notice.dataset.state=saved?'saved':'pending';
  $('invoice-file-text').textContent=saved?'PDF enregistré automatiquement dans votre dossier : '+result.name:'Facture validée. '+(result.error||'L’enregistrement du PDF dans votre dossier est en attente.')+' Une nouvelle tentative sera faite automatiquement.';
  $('retry-invoice-file').hidden=saved;
 }catch(error){if(sequence===invoiceFileRequest&&current?.id===id){notice.hidden=false;notice.dataset.state='pending';$('invoice-file-text').textContent='Facture validée. Impossible de vérifier la copie PDF dans votre dossier.';$('retry-invoice-file').hidden=false;}}
}
async function newDocument(type){try{if(current?.state==='draft')await flushSave();await openDocument(await post('/api/new',{type}));await refresh();return true;}catch(error){toast(error.message);return false;}}
function renderEditor(){
 if(!current)return;
 const locked=current.state!=='draft',credit=current.type==='credit',data=current.data;
 $('editor-title').textContent=current.number||`${credit?'Avoir total':current.type==='quote'?'Nouveau devis':'Nouvelle facture'}`;
 setBadge($('editor-badge'),current.status);$('number-label').textContent=current.number||(plannedInvoiceNumber()?'Numéro prévu : '+plannedInvoiceNumber()+' · attribué à la validation':'Numéro attribué à la validation');
 $('save-status').textContent=locked?'Document figé à son émission':(window.factoSavedLabel||'Enregistré sur cet ordinateur');$('save-status').dataset.state='';$('editor-error').hidden=true;
 $('specimen-notice').hidden=!current.demo;$('issued-notice').hidden=!locked;
 $('invoice-file-notice').hidden=true;
 if(current.data.reference_sample){$('specimen-notice').querySelector('strong').textContent='Votre facture a servi de référence à ce modèle de chantier.';$('specimen-notice').querySelector('span').textContent='Aperçu non émis. Les identifiants client absents du PDF restent à compléter.';}else{$('specimen-notice').querySelector('strong').textContent='Un exemple pour explorer, avec des coordonnées fictives.';$('specimen-notice').querySelector('span').textContent='Ce document porte la mention SPÉCIMEN et ne peut pas être émis.';}
 $('issue-document').hidden=locked||!!current.demo;$('issue-document').textContent=current.type==='quote'?'Émettre le devis ↗':credit?'Émettre l’avoir ↗':'Émettre la facture ↗';
 $('new-from-specimen').textContent=data.reference_sample?'Créer depuis ce modèle':current.type==='quote'?'Créer mon devis':'Créer ma facture';
 $('convert-quote').hidden=!(locked&&current.type==='quote');$('accept-quote').hidden=!(locked&&current.type==='quote'&&current.state!=='accepted');
 $('create-credit').hidden=!(locked&&current.type==='invoice'&&!current.credit);
 $('add-payment').hidden=!(locked&&current.type==='invoice'&&!current.credit&&current.remaining_cents>0);
 $('delete-draft').hidden=false;$('delete-draft').textContent='Supprimer '+(current.type==='invoice'?'cette facture':current.type==='quote'?'ce devis':'cet avoir');$('duplicate-document').hidden=!!current.demo;
 $('source-reference').hidden=!data.reference;$('source-reference').textContent='Document d’origine : '+data.reference;
 all('.invoice-only').forEach(e=>e.hidden=current.type==='quote');all('.quote-only').forEach(e=>e.hidden=current.type!=='quote');
 all('.advance-only').forEach(e=>e.hidden=current.type!=='invoice');
 all('[data-doc]').forEach(input=>{input.value=data[input.dataset.doc]||'';input.disabled=locked;});
 all('[data-client]').forEach(input=>{const value=data.client[input.dataset.client];if(input.type==='checkbox')input.checked=!!value;else input.value=value||'';input.disabled=locked||credit;});
 renderClientSelect();$('client-select').disabled=locked||credit;$('save-client').hidden=locked||credit;$('add-line').hidden=locked||credit;
 $('advance-options').open=Number(data.advance_amount)>0;
 renderPricing();renderLines();renderNumberingChoice();renderBusinessFields();renderTotals();renderPaper();renderPayments();renderSelectedClient();renderContacts();renderProjects();renderReadiness();setEditorStep(editorStep,false);
}
function renderClientSelect(){
 const select=$('client-select');select.replaceChildren(node('option','','＋ Ajouter un nouveau client'));select.firstChild.value='';
 for(const client of state.clients){const duplicate=state.clients.filter(c=>c.name.toLocaleLowerCase('fr-FR')===client.name.toLocaleLowerCase('fr-FR')).length>1;const label=client.name+(duplicate?' · '+[client.postcode,client.city].filter(Boolean).join(' '):'');const option=node('option','',label);option.value=client.id;select.append(option);}
 if(current?.data.client_id&&!state.clients.some(client=>client.id===current.data.client_id)){const option=node('option','',(current.data.client.name||'Client')+' · retiré du carnet');option.value=current.data.client_id;select.append(option);}
 select.value=current?.data.client_id||'';
}
function renderBusinessFields(){const business=current?.data.client.type!=='person';all('.business-fields').forEach(e=>e.hidden=!business);}
function renderLines(){
 $('line-items').replaceChildren();const locked=current.state!=='draft'||current.type==='credit',global=current.data.pricing_mode==='global';
 const entries=global?current.data.work_entries:current.data.items.map(item=>item.description),amounts=calculate(current.data.items).lines;
 entries.forEach((entry,index)=>{
  const row=node('article','work-entry'),header=node('div','line-item-top'),label=node('label','field'),input=node('textarea');
  input.id='work-entry-'+index;label.htmlFor=input.id;label.append(document.createTextNode('Travail '+String(index+1).padStart(2,'0')));
  input.dataset.workIndex=String(index);
  input.value=entry;input.rows=Math.min(10,Math.max(2,String(entry).split('\n').length));input.maxLength=global?1200:12000;input.disabled=locked;input.placeholder='Ex. Réparation de 2 câbles endommagés';input.setAttribute('aria-label','Travail '+(index+1));
  const remove=node('button','remove-line','×');remove.type='button';remove.disabled=locked||entries.length===1;remove.setAttribute('aria-label','Supprimer le travail '+(index+1));remove.addEventListener('click',()=>{syncWorkFields();if(global)current.data.work_entries.splice(index,1);else current.data.items.splice(index,1);syncWorkDescription();renderLines();markDirty();});
  header.append(node('span','line-label',''),remove);row.append(header);label.append(input);row.append(label);
  if(!global){const fields=node('div','prestation-prices');for(const[key,caption,value]of[['unit_price','Montant HT',(amounts[index]/100).toFixed(2)],['vat','TVA en %',current.data.items[index].vat]]){const field=node('label','field',caption),control=node('input');control.inputMode='decimal';control.value=value;control.disabled=locked;control.dataset.priceIndex=String(index);control.dataset.priceKey=key;control.setAttribute('aria-label',caption+' prestation '+(index+1));field.append(control);fields.append(field);}row.append(fields);}
  $('line-items').append(row);
 });
 $('add-line').hidden=locked;
}
function syncWorkDescription(){if(current?.data.pricing_mode==='global')current.data.items[0].description=current.data.work_entries.filter(Boolean).join('\n\n');else if(current)current.data.work_entries=current.data.items.map(item=>item.description);}
function sameDecimal(left,right){
 const normalize=value=>String(value??'').replace(/[,]/g,'.').replace(/[\s\u00a0]/g,'');const a=normalize(left),b=normalize(right);
 if(!/^\d*(\.\d{0,6})?$/.test(a)||!/^\d*(\.\d{0,6})?$/.test(b))return a===b;
 return scaled(a,6)===scaled(b,6);
}
function syncWorkFields(){
 if(!current||current.state!=='draft'||current.type==='credit')return false;
 const fields=all('#line-items textarea[data-work-index]');if(!fields.length||fields.some(field=>field.disabled))return false;
 if(current.data.pricing_mode!=='global'){
  let changed=false;for(const field of fields){const item=current.data.items[Number(field.dataset.workIndex)];if(item&&item.description!==field.value.trim()){item.description=field.value;changed=true;}}
  const amounts=calculate(current.data.items).lines;
  for(const field of all('#line-items input[data-price-index]')){const index=Number(field.dataset.priceIndex),item=current.data.items[index],key=field.dataset.priceKey;if(!item||field.disabled)continue;const previous=key==='unit_price'?(amounts[index]/100).toFixed(2):item.vat;if(!sameDecimal(field.value,previous)){if(key==='unit_price'){item.quantity='1';item.discount='0';item.unit='forfait';}item[key]=field.value;changed=true;}}
  if(changed)syncWorkDescription();return changed;
 }
 const entries=fields.map(field=>field.value),price=$('global-price'),vat=$('global-vat');let changed=false;
 if(entries.length!==current.data.work_entries.length||entries.some((entry,index)=>entry.trim()!==String(current.data.work_entries[index]??'').trim())){current.data.work_entries=entries;syncWorkDescription();changed=true;}
 for(const[field,key]of[[price,'unit_price'],[vat,'vat']])if(!field.disabled&&!sameDecimal(field.value,current.data.items[0][key])){current.data.items[0][key]=field.value;changed=true;}
 return changed;
}
function workFieldEvent(event){
 if(!event.target.matches('#global-price,#global-vat,#line-items textarea[data-work-index],#line-items input[data-price-index]'))return;
 if(syncWorkFields())markDirty();
}
// Some browser editing/autofill paths commit a value on change or blur only.
for(const eventName of['input','change','focusout','keyup'])document.addEventListener(eventName,workFieldEvent);
function preparePricingData(data){
 data.pricing_mode=data.pricing_mode||(data.items.length===1&&data.items[0].unit==='forfait'?'global':'detailed');
 data.work_entries=data.pricing_mode==='global'?(data.work_entries||data.items[0].description.split(/\n\s*\n/)):data.items.map(item=>item.description);
}
function changePricingMode(mode){
 if(!current||current.state!=='draft'||current.type==='credit'||mode===current.data.pricing_mode)return;
 syncWorkFields();const data=current.data,totals=calculate(data.items);
 if(mode==='global'){
  const rates=new Set(data.items.map(item=>scaled(item.vat,2).toString())),entries=data.items.map(item=>item.description);
  if(rates.size!==1){toast('Pour utiliser un prix global, choisissez d’abord le même taux de TVA pour toutes les prestations.');return;}
  if(entries.length>50||entries.some(entry=>entry.length>1200)||entries.reduce((sum,entry)=>sum+entry.length,0)>12000){toast('Pour passer au prix global, limitez le descriptif à 50 travaux de 1 200 caractères et 12 000 caractères au total.');return;}
  data.work_entries=entries;data.items=[{description:entries.filter(Boolean).join('\n\n'),quantity:'1',unit:'forfait',unit_price:(totals.net/100).toFixed(2),vat:data.items[0].vat,discount:'0'}];
 }else{
  const vat=data.items[0].vat;
  data.items=data.work_entries.map((description,index)=>({description,quantity:'1',unit:'forfait',unit_price:index===0?(totals.net/100).toFixed(2):'0',vat,discount:'0'}));
  if(data.items.length>1&&totals.net)toast('Le prix global est placé sur la première prestation. Vous pouvez maintenant répartir les montants.');
 }
 data.pricing_mode=mode;renderPricing();renderLines();markDirty();
}
function renderTotals(){
 if(!current)return;const result=calculate(current.data.items),sign=current.type==='credit'?-1:1;
 all('[data-line-total]').forEach(e=>e.textContent=currency(result.lines[Number(e.dataset.lineTotal)]*sign));
 $('total-net').textContent=currency(result.net*sign);$('total-gross').textContent=currency(result.total*sign);
 $('preview-total').textContent=currency(result.total*sign);$('advance-value').textContent=Number(scaled(current.data.advance_amount,2))?currency(Number(scaled(current.data.advance_amount,2))):'Facultatif';
 const advance=Number(scaled(current.data.advance_amount,2));$('advance-summary').hidden=$('balance-summary').hidden=!(current.type==='invoice'&&advance>0);$('total-advance').textContent=currency(advance);$('total-balance').textContent=currency(result.total-advance);
 $('vat-breakdown').replaceChildren(...result.breakdown.map(item=>{const row=node('div');row.append(node('span','',`TVA ${item.rate.toLocaleString('fr-FR')} %`),node('strong','',currency(item.vat*sign)));return row;}));
}
function renderPaper(){
 if(!current)return;
 if(current.data.layout==='chantier'){renderChantierPaper();return;}$('paper-preview').classList.remove('chantier');
 const data=current.data,company=current.state!=='draft'||current.demo?current.company:state.company,sign=current.type==='credit'?-1:1,totals=calculate(data.items),paper=$('paper-preview');paper.replaceChildren();
 const top=node('div','paper-top'),sender=node('div','paper-company');
 if(company.logo){const img=document.createElement('img');img.className='paper-logo';img.src=company.logo;img.alt='Logo de l’entreprise';sender.append(img);}
 sender.append(document.createTextNode(company.name||'Votre entreprise'),node('small','',[company.address,[company.postcode,company.city].filter(Boolean).join(' '),company.email,company.phone].filter(Boolean).join('\n')));
 const heading=node('div','paper-title',title(current.type).toUpperCase());heading.append(node('small','',current.number||'Numéro attribué à la validation'));top.append(sender,heading);paper.append(top);
 const meta=node('div','paper-meta'),dates=node('div');
 dates.append(node('div','',`Émis le ${day(data.date)}`));
 if(current.type==='quote')dates.append(node('div','',`Valable jusqu’au ${day(data.valid_until)}`));
 if(data.reference)dates.append(node('div','',`Référence : ${data.reference}`));if(data.order_number)dates.append(node('div','',`Bon de commande : ${data.order_number}`));
 const recipient=node('div','paper-client');recipient.append(node('strong','',data.client.name||'Nom du client'),document.createTextNode([data.client.contact,data.client.address,[data.client.postcode,data.client.city].filter(Boolean).join(' '),data.client.type==='business'&&data.client.siren?'SIREN : '+data.client.siren:'',data.client.type==='business'&&data.client.vat_number?'TVA : '+data.client.vat_number:''].filter(Boolean).join('\n')));
 meta.append(dates,recipient);paper.append(meta,node('div','paper-object',data.title||'Objet du document'));
 paper.append(node('div','paper-operation',{'services':'Prestations de services','goods':'Livraisons de biens','mixed':'Biens et services'}[data.operation]||''));
 if(data.work_reference)paper.append(node('div','paper-object','Référence chantier : '+data.work_reference));
 if(data.client.delivery_address)paper.append(node('div','paper-notes','Livraison : '+data.client.delivery_address));
 const global=data.pricing_mode==='global',table=node('table','paper-lines paper-global-table'),head=node('thead'),headRow=node('tr');headRow.append(node('th','','TRAVAUX RÉALISÉS'),node('th','',global?'MONTANT GLOBAL HT':'MONTANT HT'));head.append(headRow);const body=node('tbody');
 const displayItems=global?[{description:data.items.map(item=>item.description).filter(Boolean).join('\n\n'),amount:totals.net}]:data.items.map((item,index)=>({...item,amount:totals.lines[index]}));
 for(const item of displayItems){const row=node('tr'),description=node('td','paper-description',item.description||'Description des travaux');if(!global)description.append(node('small','paper-item-vat','TVA '+Number(item.vat).toLocaleString('fr-FR')+' %'));row.append(description,node('td','',currency(item.amount*sign)));body.append(row);}table.append(head,body);paper.append(table);
 const summary=node('div','paper-summary');function summaryLine(label,amount,cls=''){const row=node('div',cls);row.append(node('span','',label),node('strong','',currency(amount*sign)));summary.append(row);}summaryLine('Total HT',totals.net);for(const item of totals.breakdown)summaryLine('TVA '+item.rate.toLocaleString('fr-FR')+' %',item.vat);summaryLine('TOTAL TTC',totals.total,'paper-ttc');paper.append(summary);
 const advance=Number(scaled(data.advance_amount,2));if(current.type==='invoice'&&advance>0){summaryLine('Acompte reçu',-advance);summaryLine('SOLDE À PAYER',totals.total-advance,'paper-ttc');}
 const customVat=current.type!=='credit'&&company.document_vat_footer,customPayment=current.type!=='credit'&&company.document_payment_footer;
 const terms=[company.payment_terms,company.bank_name,company.iban?'IBAN : '+company.iban:'',!customPayment&&company.discount_terms];
 if(!customPayment&&data.client.type==='business'){terms.push(company.late_rate?'Pénalités de retard : '+company.late_rate:'');terms.push('Indemnité forfaitaire de recouvrement : 40 € en cas de retard.');}
 if(!customVat&&company.vat_debits)terms.push("Option pour le paiement de la taxe d'après les débits.");
 else if(!customVat&&company.vat_note)terms.push(company.vat_note);
 paper.append(node('div','paper-notes',terms.filter(Boolean).join('\n')));
 if(customVat)paper.append(node('div','paper-notes custom-vat-footer',customVat));
 if(customPayment)paper.append(node('div','paper-notes custom-payment-footer',customPayment));
 for(const value of[data.notes,data.zero_vat_reason,data.consumer_warranty,company.legal_notes])if(value)paper.append(node('div','paper-notes',value));
 if(current.type==='quote')paper.append(node('div','paper-signature','BON POUR ACCORD\nDate et signature du client'));
 paper.append(node('div','paper-footer',[company.name,company.legal_form,company.capital?'Capital : '+company.capital:'',company.siren?'SIREN : '+company.siren:'',company.siret?'SIRET : '+company.siret:'',company.registration,company.vat_number?'TVA : '+company.vat_number:''].filter(Boolean).join(' · ')));
 if(current.demo||current.state==='draft')paper.append(node('div','paper-watermark',current.demo?'SPÉCIMEN':'BROUILLON'));
}
function renderChantierPaper(){
 const data=current.data,company=current.state!=='draft'||current.demo?current.company:state.company,sign=current.type==='credit'?-1:1,totals=calculate(data.items),paper=$('paper-preview');paper.replaceChildren();paper.classList.add('chantier');
 const header=node('div','chantier-head'),sender=node('div','chantier-sender');
 if(company.logo){const image=document.createElement('img');image.className='paper-logo';image.src=company.logo;image.alt='Logo de l’entreprise';sender.append(image);}
 sender.append(node('strong','',company.name||'Votre entreprise'));
 for(const value of[company.trade_label,company.address,[company.postcode,company.city].filter(Boolean).join(' '),'',company.phone?'Tél. : '+company.phone:'',company.email,company.siret?'SIRET : '+company.siret:''])if(value)sender.append(node('div','',value));
 const recipient=node('div','chantier-recipient');recipient.append(node('div','',`${title(current.type)} n° ${current.number||(data.reference_sample?'MODÈLE':'À la validation')}`),node('div','chantier-date','Date : '+day(data.date)),node('strong','',data.client.name||'Nom du client'));
 for(const value of[data.client.contact,data.client.address,[data.client.postcode,data.client.city].filter(Boolean).join(' '),data.client.siren?'SIREN : '+data.client.siren:'',data.client.vat_number?'TVA : '+data.client.vat_number:''])if(value)recipient.append(node('div','',value));
 header.append(sender,recipient);paper.append(header,node('h3','chantier-title',title(current.type).toUpperCase()));
 const dates=[];if(current.type==='quote')dates.push('Valable jusqu’au '+day(data.valid_until));if(data.reference)dates.push('Réf. : '+data.reference);if(data.order_number)dates.push('Commande : '+data.order_number);paper.append(node('div','chantier-meta',dates.join(' · ')));
 const table=node('table','chantier-table'),head=node('thead'),hr=node('tr');hr.append(node('th','','Travaux'),node('th','','Montant HT'));head.append(hr);const body=node('tbody');
 const global=data.pricing_mode==='global';
 if(global)table.classList.add('chantier-global-table');
 if(data.work_reference||data.title){const row=node('tr','chantier-reference-row'),description=node('td');if(data.work_reference)description.append(node('div','chantier-work-reference','Référence chantier : '+data.work_reference));if(data.title)description.append(node('div','chantier-work-reference',data.title));row.append(description,node('td'));body.append(row);}
 const entries=(data.work_entries||[]).filter(entry=>entry.trim());
 const displayItems=global?(entries.length?entries:data.items.map(item=>item.description)).map(description=>({description,amount:totals.net})):data.items.map((item,index)=>({...item,amount:totals.lines[index]}));
 displayItems.forEach((item,index)=>{const row=node('tr'),description=node('td','chantier-description');description.append(node('div','chantier-work-text',item.description||'Description des travaux'));if(!global)description.append(node('small','paper-item-vat','TVA '+Number(item.vat).toLocaleString('fr-FR')+' %'));const showAmount=!global||index===displayItems.length-1;row.append(description,node('td','chantier-amount'+(global&&showAmount?' chantier-amount-last':''),showAmount?currency(item.amount*sign):''));body.append(row);});table.append(head,body);paper.append(table);
 const bottom=node('div','chantier-bottom'),payment=node('div','chantier-payment');payment.append(node('strong','','CONDITIONS DE RÈGLEMENT'));for(const value of[company.payment_terms,company.bank_name,company.iban?'IBAN : '+company.iban:'',company.bic?'BIC : '+company.bic:''])if(value)payment.append(node('div','',value));
 const summary=node('div','chantier-totals');const summaryRow=(label,value,emphasis=false)=>{const row=node('div',emphasis?'chantier-summary-strong':'');row.append(node('span','',label),node('strong','',currency(value)));summary.append(row);};summaryRow('TOTAL H.T.',totals.net*sign,true);for(const line of totals.breakdown)summaryRow('T.V.A. '+line.rate.toLocaleString('fr-FR')+' %',line.vat*sign);summaryRow('TOTAL T.T.C.',totals.total*sign,true);if(current.type==='invoice'){const advance=Number(scaled(data.advance_amount,2));summaryRow('ACOMPTE REÇU',advance);summaryRow('SOLDE À PAYER',totals.total-advance,true);}bottom.append(payment,summary);paper.append(bottom);
 const customVat=current.type!=='credit'&&company.document_vat_footer,customPayment=current.type!=='credit'&&company.document_payment_footer;
 const vatNote=company.vat_debits?"Option pour le paiement de la taxe d'après les débits.":company.vat_note;paper.append(node('div','chantier-vat-note'+(customVat?' custom-vat-footer':''),customVat||[company.vat_number?'N° TVA intracommunautaire : '+company.vat_number:'',vatNote].filter(Boolean).join(' · ')));
 const terms=[];if(!customPayment&&data.client.type==='business'&&current.type!=='credit'){if(company.late_rate)terms.push('En cas de retard : '+company.late_rate+'.');terms.push('Indemnité forfaitaire de recouvrement : 40 €.');}if(!customPayment&&company.discount_terms)terms.push(company.discount_terms);paper.append(node('div','chantier-legal'+(customPayment?' custom-payment-footer':''),customPayment||terms.join(' ')));
 for(const value of[data.notes,data.zero_vat_reason,data.consumer_warranty,company.legal_notes])if(value)paper.append(node('div','paper-notes',value));if(current.type==='quote')paper.append(node('div','paper-signature','BON POUR ACCORD\nDate et signature du client'));
 paper.append(node('div','paper-footer',[company.name,company.legal_form,company.siren?'SIREN : '+company.siren:'',company.registration].filter(Boolean).join(' · ')));
 if(current.demo||current.state==='draft')paper.append(node('div','paper-watermark',current.demo?'SPÉCIMEN':'BROUILLON'));
}
function renderPayments(){
 $('payments-card').hidden=!(current.state!=='draft'&&current.type==='invoice');$('remaining-label').textContent='Reste à payer : '+currency(current.remaining_cents);
 $('payment-list').replaceChildren(...current.payments.map(payment=>{const row=node('div','payment-row'),label=node('div','',day(payment.date)+' · '+payment.method);if(payment.reference)label.append(node('small','',payment.reference));row.append(label,node('strong','',currency(payment.amount)));return row;}));
 if(current.data.advance_cents){const row=node('div','payment-row'),label=node('div','','Acompte antérieur à la facture');label.append(node('small','',current.data.advance_reference||''));row.append(label,node('strong','',currency(current.data.advance_cents)));$('payment-list').prepend(row);}
 if(!current.payments.length&&!current.data.advance_cents)$('payment-list').append(node('p','muted-small',current.credit?'Cette facture a fait l’objet d’un avoir total.':'Aucun règlement enregistré.'));
}

function fillCompany(){
 all('[data-company]').forEach(input=>{const value=state.company[input.dataset.company];if(input.type==='checkbox')input.checked=!!value;else input.value=value??'';});
 companyLogo=state.company.logo||'';renderLogo();fillNumbering();companyInitialized=true;companyDirty=false;
}
function fillNumbering(){
 const value=state.numbering;all('[data-number]').forEach(input=>{input.value=value[input.dataset.number]??'';input.disabled=value[input.dataset.number.startsWith('invoice')?'invoice_locked':'quote_locked'];});
 $('invoice-numbering-example').textContent=value.invoice_format==='date'?`${day(state.today)} → n° ${state.today.replace(/-/g,'')}`:`Série existante : ${value.invoice_prefix}-${state.today.slice(0,4)}-${String(value.invoice_next||1).padStart(5,'0')}`;
 $('numbering-help').textContent=`Devis : ${value.quote_prefix||'DEV'}-${state.today.slice(0,4)}-${String(value.quote_next||1).padStart(5,'0')}. Les avoirs conservent une série distincte (${value.invoice_prefix||'FAC'}). Les documents déjà émis gardent leur numéro.`;
}
function renderLogo(){const box=$('company-logo-preview');box.replaceChildren();if(companyLogo){const img=document.createElement('img');img.src=companyLogo;img.alt='Logo';box.append(img);}else box.textContent='Votre logo';}
async function saveCompany(){
 const payload={...state.company,logo:companyLogo};all('[data-company]').forEach(input=>payload[input.dataset.company]=input.type==='checkbox'?input.checked:input.value);
 const captured=companyTick;$('save-company').disabled=true;
 try{state.company=await post('/api/company',payload);if(captured===companyTick){companyDirty=false;fillCompany();}$('save-company').textContent='Informations enregistrées ✓';renderWorkspace();renderPaper();toast('Les coordonnées de votre entreprise sont enregistrées.');}
 catch(error){toast(error.message);}finally{$('save-company').disabled=false;setTimeout(()=>$('save-company').textContent='Enregistrer les informations',2500);}
}
function renderClients(){
 $('clients-grid').replaceChildren();$('empty-clients').hidden=state.clients.length>0;
 for(const client of state.clients){const card=node('article','client-card');card.append(node('strong','',client.name),node('span','',[client.address,[client.postcode,client.city].filter(Boolean).join(' '),client.email,client.siren?'SIREN '+client.siren:''].filter(Boolean).join('\n')));const actions=node('div','client-card-actions'),edit=node('button','text-action','Modifier');edit.type='button';edit.addEventListener('click',()=>clientDialog(client));const invoice=node('button','button small','＋ Créer une facture');invoice.type='button';invoice.addEventListener('click',async()=>{if(await newDocument('invoice'))selectClient(client);});actions.append(edit,deleteButton('client',client.id,'le client '+client.name),invoice);card.append(actions);$('clients-grid').append(card);}
}
function clientDialog(client={}){$('client-edit-id').value=client.id||'';$('client-dialog-title').textContent=client.id?'Modifier le client':'Nouveau client';all('[data-client-form]').forEach(input=>{const value=client[input.dataset.clientForm];if(input.type==='checkbox')input.checked=value??true;else input.value=value??(input.dataset.clientForm==='type'?'business':'');});$('client-dialog').showModal();}
async function download(path,name){
 if(window.factoDesktop)return window.factoDesktop.download(path,name);
 const response=await fetch(path,{headers:{'X-Facto-Token':token},cache:'no-store'});
 if(!response.ok){const data=await response.json();throw Error(data.error||'Export impossible.');}
 const url=URL.createObjectURL(await response.blob()),link=document.createElement('a');link.href=url;link.download=name;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),20000);
}

function renderSelectedClient(){
 if(!current)return;
 const client=current.data.client,selected=!!current.data.client_id&&!!client.name;
 $('selected-client').hidden=!selected;$('client-coordinates').hidden=selected&&!clientExpanded;
 $('selected-client-name').textContent=client.name||'';
 $('selected-client-address').textContent=[client.address,[client.postcode,client.city].filter(Boolean).join(' ')].filter(Boolean).join('\n');
 $('selected-client-avatar').textContent=(client.name||'').split(/\s+/).slice(0,2).map(word=>word[0]).join('').toUpperCase();
 $('edit-selected-client').textContent=clientExpanded?'Réduire':'Modifier';
}
function selectClient(client){
 if(!current||current.state!=='draft'||current.type==='credit')return;
 current.data.client=clone(client);delete current.data.client.id;current.data.client_id=client.id;current.data.project_id='';
 all('[data-client]').forEach(input=>{if(input.type==='checkbox')input.checked=!!current.data.client[input.dataset.client];else input.value=current.data.client[input.dataset.client]||'';});
 $('client-select').value=client.id;clientExpanded=false;renderBusinessFields();renderSelectedClient();renderContacts();renderProjects();markDirty();
}
function readiness(){
 if(!current)return[];
 const data=current.data,c=data.client,company=current.company&&current.state!=='draft'?current.company:state.company;
 const client=[];for(const[key,label]of[['name','nom'],['address','adresse'],['city','ville']])if(!c[key])client.push(label);
 if(c.type==='business'&&c.siren&&!/^\d{9}$/.test(c.siren.replace(/\s/g,'')))client.push('SIREN à 9 chiffres');
 const work=[];if(data.items.some(item=>!item.description.trim())||(data.pricing_mode==='global'&&data.work_entries.some(entry=>!entry.trim())))work.push('description des prestations');
 const dates=[];if(!data.date)dates.push('date du document');else if(data.date>state.today)dates.push('date d’émission dans le futur');
 if(current.type==='invoice'&&data.numbering_mode==='manual'&&!String(data.manual_number||'').trim())dates.push('numéro de facture choisi');
 
 if(current.type==='quote'&&(!data.valid_until||data.valid_until<data.date))dates.push('date de validité');
 if(data.items.some(item=>Number(String(item.vat).replace(',','.'))===0)&&!data.zero_vat_reason)dates.push('justification de la TVA à 0 %');
 if(Number(scaled(data.advance_amount,2))&&!data.advance_reference)dates.push('référence de l’acompte');
 if(c.type==='person'&&['goods','mixed'].includes(data.operation)&&!data.consumer_warranty)dates.push('garantie des biens');
 const companyMissing=['name','legal_form','address','postcode','city','vat_number'].some(key=>!company[key])||!/^\d{9}$/.test(company.siren||'')||(['SAS','SASU','SARL','EURL','SA','SNC','SCI'].includes((company.legal_form||'').toUpperCase())&&!company.capital);
 const result=[{step:0,label:'Client',missing:client},{step:1,label:'Prestations',missing:work},{step:2,label:'Dates & informations',missing:dates}];
 if(companyMissing)result.push({step:'company',label:'Votre entreprise',missing:['coordonnées à compléter']});
 return result;
}
function renderReadiness(){
 if(!current)return;
 renderNumberingChoice();
 $('number-label').textContent=current.number||(plannedInvoiceNumber()?'Numéro prévu : '+plannedInvoiceNumber()+' · attribué à la validation':'Numéro attribué à la validation');
 const checks=readiness(),missing=checks.filter(check=>check.missing.length);
 $('readiness-title').textContent=missing.length?'Encore quelques informations':'Vos informations sont renseignées';
 $('readiness-count').textContent=missing.length?missing.length+' point'+(missing.length>1?'s':'')+' à compléter':'Prêt pour la vérification finale';
 $('readiness-list').replaceChildren();
 for(const check of checks){const row=node('div','readiness-row'+(check.missing.length?' missing':''));row.append(node('span','',check.missing.length?'○':'✓'),node('span','',check.label+(check.missing.length?' : '+check.missing.join(', '):' · renseigné')));
  if(check.missing.length&&current.state==='draft'){const edit=node('button','text-action','Compléter ↗');edit.type='button';edit.addEventListener('click',()=>{if(check.step==='company'){showView('company').catch(e=>toast(e.message));return;}clientExpanded=true;renderSelectedClient();setEditorStep(check.step);if(check.step===2){$('advance-options').open=!!(Number(scaled(current.data.advance_amount,2))&&!current.data.advance_reference);$('document-options').open=!!(current.data.items.some(i=>Number(i.vat)===0)&&!current.data.zero_vat_reason)||!!(current.data.client.type==='person'&&['goods','mixed'].includes(current.data.operation)&&!current.data.consumer_warranty);}});row.append(edit);}
  $('readiness-list').append(row);
 }
 all('[data-step]').forEach(button=>button.classList.toggle('complete',!checks.find(check=>check.step===Number(button.dataset.step))?.missing.length));
 const locked=current.state!=='draft';all('[data-days]').forEach(button=>{const key='valid_until',expected=addDays(current.data.date,Number(button.dataset.days));button.classList.toggle('active',expected===current.data[key]);button.disabled=locked;});
 $('due-presets-label').textContent='Devis valable';document.querySelector('.due-presets').hidden=current.type!=='quote';
}
function setEditorStep(step,scroll=true){
 if(syncWorkFields())markDirty();
 editorStep=Number(step);all('[data-panel]').forEach(panel=>panel.hidden=Number(panel.dataset.panel)!==editorStep);
 all('[data-step]').forEach(button=>{const active=Number(button.dataset.step)===editorStep;button.classList.toggle('active',active);if(active)button.setAttribute('aria-current','step');else button.removeAttribute('aria-current');});
 $('previous-step').hidden=editorStep===0;$('next-step').hidden=editorStep===2;
 $('next-step').textContent=editorStep===0?'Continuer vers les travaux →':'Vérifier le document →';
 const canIssue=current?.state==='draft'&&!current.demo;$('finish-document').hidden=editorStep!==2||!canIssue;$('issue-document').hidden=editorStep!==2||!canIssue;
 $('finish-document').textContent=current?.type==='quote'?'Terminer le devis ↗':current?.type==='credit'?'Terminer l’avoir ↗':'Terminer la facture ↗';
 if(scroll){const steps=document.querySelector('.editor-steps'),bounds=steps.getBoundingClientRect();if(bounds.top<16||bounds.bottom>innerHeight)window.scrollTo({top:Math.max(0,scrollY+bounds.top-20),behavior:'instant'});const intro=document.querySelector('[data-panel="'+editorStep+'"] .step-intro');intro.tabIndex=-1;intro.focus({preventScroll:true});}
}
function addDays(value,days){if(!value)return'';const date=new Date(value+'T12:00:00Z');date.setUTCDate(date.getUTCDate()+days);return date.toISOString().slice(0,10);}
function addLine(){
 if(!current||current.state!=='draft'||current.type==='credit')return;
 syncWorkFields();const global=current.data.pricing_mode==='global',limit=global?50:100;
 if(current.data.work_entries.length>=limit){toast('Vous pouvez décrire jusqu’à '+limit+' travaux.');return;}
 if(global)current.data.work_entries.push('');else current.data.items.push({description:'',quantity:'1',unit:'forfait',unit_price:'0',vat:current.data.items.at(-1)?.vat||state.company.default_vat||'20',discount:'0'});
 syncWorkDescription();renderLines();markDirty();$('line-items').lastElementChild.querySelector('textarea').focus();
}
async function cloneReference(source){
 await flushSave();const content=clone(source.data),created=await post('/api/new',{type:source.type==='quote'?'quote':'invoice'});
 for(const key of['date','due_date','valid_until','service_date'])content[key]=created.data[key];
 content.reference_sample=false;content.reference='';content.advance_amount='0';content.advance_reference='';
 content.numbering_mode='auto';content.manual_number='';
 await openDocument(await post('/api/save',{id:created.id,revision:created.revision,data:content}));await refresh();
 toast('Votre modèle est repris. Vérifiez le client et adaptez les travaux.');
}
function renderLargePreview(){const paper=$('paper-preview').cloneNode(true);paper.removeAttribute('id');$('large-preview').replaceChildren(paper);}

function renderContacts(){
 if(!current)return;const saved=state.clients.find(c=>c.id===current.data.client_id),values=[...(saved?.contacts||[]),saved?.contact,...(current.data.client.contacts||[]),current.data.client.contact].filter(Boolean);
 const seen=new Set();$('contact-suggestions').replaceChildren();for(const name of values){const key=name.toLocaleLowerCase('fr-FR');if(seen.has(key))continue;seen.add(key);const option=node('option');option.value=name;$('contact-suggestions').append(option);}
}
function renderPricing(){
 if(!current)return;const global=current.data.pricing_mode==='global',locked=current.state!=='draft'||current.type==='credit';
 all('[data-pricing-mode]').forEach(button=>{button.disabled=locked;button.setAttribute('aria-pressed',String(button.dataset.pricingMode===current.data.pricing_mode));});
 $('pricing-hint').textContent=global?'Un seul montant pour l’ensemble des travaux.':'Un montant HT et un taux de TVA pour chaque prestation.';
 document.querySelector('[data-panel="1"] .step-intro p').textContent='Choisissez un prix global ou un montant par prestation.';
 document.querySelector('.line-card .card-heading>span').textContent=global?'Décrivez les prestations, sans prix individuel':'Indiquez le montant de chaque prestation';
 document.querySelector('.global-price-fields').hidden=!global;
 document.querySelector('.global-price-card .card-heading h2').textContent=!global?'Récapitulatif':current.type==='quote'?'Prix global du devis':current.type==='credit'?'Montant global de l’avoir':'Prix global de la facture';
 document.querySelector('.global-price-card .card-heading>span').textContent=global?'Pour l’ensemble des travaux ci-dessus':'Calculé à partir de vos prestations';
 $('global-price').value=global?current.data.items[0].unit_price:(calculate(current.data.items).net/100).toFixed(2);$('global-vat').value=global?current.data.items[0].vat:'';
 $('global-price').disabled=$('global-vat').disabled=locked||!global;
 $('global-compatibility').hidden=true;
}
function projectHint(){
 const project=(state.projects||[]).find(p=>p.id===$('project-select').value);$('apply-project').disabled=!project||current?.state!=='draft'||current?.type==='credit';
 $('project-hint').textContent=project?[project.contact,currency(calculate(project.items).net)+' HT','Reprend la référence, le contact et les travaux de ce brouillon.'].filter(Boolean).join(' · '):'';
}
function renderProjects(){
 if(!current)return;const projects=(state.projects||[]).filter(p=>p.client_id===current.data.client_id),select=$('project-select');select.replaceChildren(node('option','','Choisir un chantier enregistré'));select.firstChild.value='';for(const project of projects){const option=node('option','',project.work_reference);option.value=project.id;select.append(option);}select.value=current.data.project_id||'';
 $('project-picker').hidden=!projects.length;select.disabled=current.state!=='draft'||current.type==='credit';$('save-project').hidden=current.state!=='draft'||current.type==='credit';projectHint();
}
function applyProject(project){
 if(!current||current.state!=='draft'||current.type==='credit')return false;
 if(Number(scaled(current.data.advance_amount,2))>0&&current.data.project_id!==project.id){toast('Retirez ou vérifiez l’acompte de ce brouillon avant de changer de chantier.');return false;}
 const client=state.clients.find(c=>c.id===project.client_id);if(!client){toast('Le client de ce chantier est introuvable.');return false;}
 if(current.data.client_id!==client.id)selectClient(client);
 for(const key of['work_reference','title','items','operation','pricing_mode','zero_vat_reason','consumer_warranty'])current.data[key]=clone(project[key]??(key==='items'?[]:''));
 current.data.work_entries=clone(project.work_entries||(project.pricing_mode==='global'?project.items[0].description.split(/\n\s*\n/):project.items.map(item=>item.description)));preparePricingData(current.data);current.data.project_id=project.id;current.data.client.contact=project.contact||'';renderEditor();markDirty();return true;
}
function projectDialog(){
 $('project-options').replaceChildren();for(const project of state.projects||[]){const client=state.clients.find(c=>c.id===project.client_id),button=node('button','project-option');button.type='button';button.append(node('strong','',project.work_reference),node('span','',[client?.name,project.contact].filter(Boolean).join(' · ')),node('b','',currency(calculate(project.items).net)+' HT →'));
  button.addEventListener('click',async()=>{button.disabled=true;try{if(await newDocument('invoice')){if(applyProject(project)){setEditorStep(1,false);$('project-dialog').close();toast('Chantier repris dans une nouvelle facture. Les dates ont été actualisées.');}}}finally{button.disabled=false;}});$('project-options').append(button);}
 $('project-dialog').showModal();
}
$('project-select').addEventListener('change',projectHint);$('apply-project').addEventListener('click',()=>{const project=(state.projects||[]).find(p=>p.id===$('project-select').value);if(project&&applyProject(project))toast('Référence, contact et travaux repris. Vérifiez les montants avant de terminer.');});
$('save-project').addEventListener('click',async()=>{const button=$('save-project');button.disabled=true;try{await flushSave();const old=(state.projects||[]).find(p=>p.id===current.data.project_id),id=old?.client_id===current.data.client_id&&old.work_reference===current.data.work_reference?old.id:'';const project=await post('/api/project',{id,data:current.data});current.data.project_id=project.id;await refresh();renderContacts();renderProjects();markDirty();toast('Chantier mémorisé avec ce contact et ces travaux.');}catch(error){toast(error.message);}finally{button.disabled=false;}});

const iconPaths={calendar:'M4 5h16v16H4V5m3-3v6m10-6v6M4 10h16m-12 4h2m4 0h2m-8 3h2',documents:'M7 3h7l4 4v14H4V3h3m7 0v5h5M8 12h6M8 16h6',invoice:'M6 3h12v18l-3-2-3 2-3-2-3 2V3m3 5h6m-6 4h6m-6 4h3',quote:'M5 3h14v18l-7-4-7 4V3m4 4h6m-6 4h6',users:'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m18 0v-2a4 4 0 0 0-3-3.87M9 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8m8 .13a4 4 0 0 1 0 7.75',settings:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8m-2-5h4l.7 3 2.3 1.3 3-.8 2 3.5-2.3 2v2l2.3 2-2 3.5-3-.8-2.3 1.3-.7 3h-4l-.7-3L7 18.7l-3 .8L2 16l2.3-2v-2L2 10l2-3.5 3 .8L9.3 6l.7-3',download:'M12 3v12m-4-4 4 4 4-4M4 16v5h16v-5',power:'M12 2v10m-6-8a9 9 0 1 0 12 0',spark:'M12 3l2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5L12 3',plus:'M12 5v14M5 12h14',copy:'M9 9h11v12H9V9M15 9V3H3v12h6',search:'M10.5 3a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15M16 16l5 5',check:'M5 12l4 4L19 6',building:'M4 21V3h12v18m0-12h4v12M8 7h4m-4 4h4m-4 4h4M2 21h20',expand:'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5'};
all('[data-icon]').forEach(host=>{const svg=document.createElementNS('http://www.w3.org/2000/svg','svg'),path=document.createElementNS('http://www.w3.org/2000/svg','path');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('class','icon');svg.setAttribute('aria-hidden','true');path.setAttribute('d',iconPaths[host.dataset.icon]||iconPaths.documents);svg.append(path);host.append(svg);});

all('[data-step]').forEach(button=>button.addEventListener('click',()=>setEditorStep(button.dataset.step)));
$('next-step').addEventListener('click',()=>setEditorStep(Math.min(2,editorStep+1)));$('previous-step').addEventListener('click',()=>setEditorStep(Math.max(0,editorStep-1)));
$('finish-document').addEventListener('click',()=>$('issue-document').click());
$('quick-model').addEventListener('click',async()=>{if(state.projects?.length){projectDialog();return;}const reference=state.documents.find(d=>d.reference_sample);if(!reference)return;try{await cloneReference(await api('/api/document?id='+encodeURIComponent(reference.id)));}catch(error){toast(error.message);}});
$('clear-search').addEventListener('click',()=>{$('document-search').value='';filter='all';all('[data-filter]').forEach(button=>button.classList.toggle('active',button.dataset.filter==='all'));renderDocuments();});
$('edit-selected-client').addEventListener('click',()=>{clientExpanded=!clientExpanded;renderSelectedClient();});
all('[data-days]').forEach(button=>button.addEventListener('click',()=>{const key='valid_until';current.data[key]=addDays(current.data.date,Number(button.dataset.days));document.querySelector('[data-doc="'+key+'"]').value=current.data[key];markDirty();}));
$('preview-fullscreen').addEventListener('click',()=>{renderLargePreview();$('preview-dialog').showModal();});$('preview-download').addEventListener('click',()=>$('download-pdf').click());
$('mobile-backup').addEventListener('click',()=>{$('mobile-tools').open=false;$('backup').click();});$('mobile-quit').addEventListener('click',()=>{$('mobile-tools').open=false;$('quit').click();});

all('[data-view]').forEach(button=>button.addEventListener('click',()=>showView(button.dataset.view).catch(e=>toast(e.message))));
$('setup-company').addEventListener('click',()=>showView('company').catch(e=>toast(e.message)));
$('new-invoice').addEventListener('click',()=>newDocument('invoice'));$('new-quote').addEventListener('click',()=>newDocument('quote'));$('empty-new').addEventListener('click',()=>newDocument('invoice'));
$('try-specimen').addEventListener('click',async()=>{try{if(current?.state==='draft')await flushSave();await openDocument(await post('/api/specimen',{type:'invoice'}));await refresh();}catch(error){toast(error.message);}});
$('new-from-specimen').addEventListener('click',async()=>{if(!current?.data.reference_sample){newDocument(current?.type==='quote'?'quote':'invoice');return;}try{await cloneReference(current);}catch(error){toast(error.message);}});
$('document-search').addEventListener('input',renderDocuments);all('[data-filter]').forEach(button=>button.addEventListener('click',()=>{filter=button.dataset.filter;all('[data-filter]').forEach(b=>b.classList.toggle('active',b===button));renderDocuments();}));
$('back-documents').addEventListener('click',()=>showView('documents').catch(e=>toast(e.message)));
all('[data-doc]').forEach(input=>input.addEventListener('input',()=>{if(!current)return;current.data[input.dataset.doc]=input.value;markDirty();}));
all('[data-client]').forEach(input=>input.addEventListener('input',()=>{if(!current)return;current.data.client[input.dataset.client]=input.type==='checkbox'?input.checked:input.value;renderBusinessFields();renderSelectedClient();markDirty();}));
$('client-select').addEventListener('change',()=>{const client=state.clients.find(c=>c.id===$('client-select').value);if(client){selectClient(client);return;}if(!current||current.state!=='draft'||current.type==='credit')return;current.data.client={type:'business',vat_liable:true};current.data.client_id='';current.data.project_id='';clientExpanded=true;all('[data-client]').forEach(input=>{if(input.type==='checkbox')input.checked=!!current.data.client[input.dataset.client];else input.value=current.data.client[input.dataset.client]||'';});renderBusinessFields();renderSelectedClient();renderContacts();renderProjects();markDirty();});
$('save-client').addEventListener('click',async()=>{try{const client=await post('/api/client',{data:current.data.client,id:state.clients.some(c=>c.id===current.data.client_id)?current.data.client_id:''});current.data.client_id=client.id;await refresh();renderClientSelect();clientExpanded=false;renderSelectedClient();renderContacts();renderProjects();markDirty();toast('Client enregistré dans votre carnet.');}catch(error){toast(error.message);}});
$('add-line').addEventListener('click',()=>addLine());
all('[data-pricing-mode]').forEach(button=>button.addEventListener('click',()=>changePricingMode(button.dataset.pricingMode)));
function updateIssueExportPreview(){
 const number=$('issue-export-number').value.trim()||'[numéro]',city=$('issue-export-city').value.trim()||'[ville]';
 $('issue-export-preview').textContent='Facture Client-Exemple '+number+' '+city+'.pdf';
}
function prepareIssueExport(){
 const invoice=current.type==='invoice';$('issue-export-fields').hidden=!invoice;$('issue-error').hidden=true;
 $('issue-export-number').required=$('issue-export-city').required=invoice;
 if(invoice){
  const reference=(current.data.work_reference||'').trim().replace(/\s+/g,' '),parts=reference.split(' ');
  if(/^(?=.*\d)[A-Za-z0-9][A-Za-z0-9._/-]*$/.test(parts[0]))parts.shift();
  $('issue-export-number').value='';$('issue-export-city').value=parts.join(' ');updateIssueExportPreview();
 }
}
for(const id of ['issue-export-number','issue-export-city'])$(id).addEventListener('input',updateIssueExportPreview);
$('download-pdf').addEventListener('click',async()=>{const button=$('download-pdf');button.disabled=true;try{await flushSave();await download('/api/pdf?id='+current.id,current.download_name||((current.number|| (current.demo?'SPECIMEN':'BROUILLON'))+'.pdf'));}catch(error){toast(error.message);}finally{button.disabled=false;}});
$('issue-document').addEventListener('click',async()=>{try{await flushSave();setEditorStep(2,false);renderReadiness();if(readiness().some(check=>check.missing.length)){toast('Complétez les informations indiquées avant de terminer.');$('readiness-card').scrollIntoView({behavior:'instant',block:'center'});return;}const totals=calculate(current.data.items);$('issue-dialog-title').textContent=`Émettre ${current.type==='quote'?'ce devis':current.type==='credit'?'cet avoir':'cette facture'} ?`;$('issue-summary').replaceChildren(node('div','',current.data.client.name||'Client à renseigner'),node('div','',day(current.data.date)),...(plannedInvoiceNumber()?[node('div','','N° '+plannedInvoiceNumber())]:[]),node('strong','',currency(totals.total*(current.type==='credit'?-1:1))));prepareIssueExport();$('issue-dialog').showModal();}catch(error){toast(error.message);}});
$('confirm-issue').addEventListener('click',async()=>{const button=$('confirm-issue');button.disabled=true;try{await flushSave();const details=current.type==='invoice'?{number:$('issue-export-number').value.trim(),city:$('issue-export-city').value.trim()}:undefined;if(current.type==='invoice'&&(!$('issue-export-number').reportValidity()||!$('issue-export-city').reportValidity()))return;const result=await post('/api/issue',{id:current.id,revision:current.revision,export_details:details});$('issue-dialog').close();await openDocument(result);await refresh();toast(result.pdf_file?.status==='saved'?'Facture émise et PDF enregistré automatiquement dans votre dossier.':result.pdf_file?'Facture émise. La copie PDF dans votre dossier est en attente.':`${title(current.type)} ${current.number} émis${current.type==='invoice'?'e':''} et enregistré${current.type==='invoice'?'e':''}.`);}catch(error){$('issue-error').textContent=error.message;$('issue-error').hidden=false;$('editor-error').textContent=error.message;$('editor-error').hidden=false;toast(error.message);}finally{button.disabled=false;}});
$('retry-invoice-file').addEventListener('click',async()=>{const button=$('retry-invoice-file');button.disabled=true;try{await post('/api/invoice-file',{id:current.id});await refreshInvoiceFile();}catch(error){toast(error.message);}finally{button.disabled=false;}});
all('[data-close]').forEach(button=>button.addEventListener('click',()=>$(button.dataset.close).close()));
$('convert-quote').addEventListener('click',async()=>{try{await openDocument(await post('/api/convert',{id:current.id}));await refresh();toast('Le devis a été repris dans un brouillon de facture.');}catch(error){toast(error.message);}});
$('create-credit').addEventListener('click',async()=>{try{await openDocument(await post('/api/credit',{id:current.id}));await refresh();toast('Avoir total préparé. Vérifiez sa date avant de le valider.');}catch(error){toast(error.message);}});
$('accept-quote').addEventListener('click',async()=>{try{await openDocument(await post('/api/quote-state',{id:current.id,state:'accepted'}));await refresh();toast('Devis marqué accepté. Conservez l’accord du client avec vos pièces.');}catch(error){toast(error.message);}});
$('add-payment').addEventListener('click',()=>openTrackedPayment({id:current.id,kind:'document',remaining_cents:current.remaining_cents,date:current.data.date},false));
$('payment-form').addEventListener('submit',async event=>{event.preventDefault();$('confirm-payment').disabled=true;try{const target=trackedPayment;const result=await post(target.row.kind==='history'?'/api/ledger/payment':'/api/payment',{id:target.row.id,amount:$('payment-amount').value,date:$('payment-date').value,method:$('payment-method').value,reference:$('payment-reference').value,request_id:paymentRequest});$('payment-dialog').close();if(target.fromLedger){await refreshLedger();openLedgerDetail(target.row.id);}else await openDocument(result);await refresh();toast('Règlement enregistré.');}catch(error){$('payment-error').textContent=error.message;$('payment-error').hidden=false;}finally{$('confirm-payment').disabled=false;}});
$('delete-draft').addEventListener('click',()=>{if(current)requestDelete('document',current.id).catch(e=>toast(e.message));});
$('duplicate-document').addEventListener('click',async()=>{try{await cloneReference(current);}catch(error){toast(error.message);}});
all('[data-company]').forEach(input=>input.addEventListener('input',()=>{companyDirty=true;companyTick++;$('save-company').textContent='Enregistrer les modifications';}));
$('company-form').addEventListener('submit',event=>event.preventDefault());$('save-company').addEventListener('click',saveCompany);
$('save-numbering').addEventListener('click',async()=>{const payload={};all('[data-number]').forEach(input=>payload[input.dataset.number]=input.value);try{state.numbering=await post('/api/numbering',payload);fillNumbering();toast('Numérotation enregistrée.');}catch(error){toast(error.message);}});
$('choose-logo').addEventListener('click',()=>$('logo-input').click());$('remove-logo').addEventListener('click',()=>{companyLogo='';companyDirty=true;companyTick++;renderLogo();});
$('logo-input').addEventListener('change',async event=>{const file=event.target.files[0];event.target.value='';if(!file)return;if(file.size>3*1024*1024){toast('Choisissez un logo de 3 Mo maximum.');return;}const url=URL.createObjectURL(file),image=new Image();image.onload=()=>{const ratio=Math.min(1,800/image.width,280/image.height),canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(image.width*ratio));canvas.height=Math.max(1,Math.round(image.height*ratio));canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);companyLogo=canvas.toDataURL('image/png');companyDirty=true;companyTick++;renderLogo();URL.revokeObjectURL(url);};image.onerror=()=>{URL.revokeObjectURL(url);toast('Cette image ne peut pas être lue.');};image.src=url;});
$('new-client').addEventListener('click',()=>clientDialog());$('client-form').addEventListener('submit',async event=>{event.preventDefault();const data={};all('[data-client-form]').forEach(input=>data[input.dataset.clientForm]=input.type==='checkbox'?input.checked:input.value);try{await post('/api/client',{id:$('client-edit-id').value,data});$('client-dialog').close();await refresh();toast('Client enregistré.');}catch(error){toast(error.message);}});
$('backup').addEventListener('click',async()=>{try{if(window.factoDesktop){await window.factoDesktop.backup();return;}await flushSave();const link=await post('/api/backup-link');const a=document.createElement('a');a.href=link.url;a.download='facto-sauvegarde-'+state.today+'.zip';document.body.append(a);a.click();a.remove();toast('La sauvegarde complète se prépare avec les fichiers originaux. Le téléchargement peut prendre quelques minutes.');}catch(error){toast(error.message);}});
$('export-csv').addEventListener('click',()=>download('/api/csv','facto-documents.csv').catch(error=>toast(error.message)));
$('quit').addEventListener('click',async()=>{try{if(window.factoDesktop){await window.factoDesktop.requestClose();return;}await flushSave();await post('/api/shutdown');toast('Facto est arrêté. LANCER.cmd permet de le rouvrir.');}catch(error){toast(error.message);}});
window.addEventListener('beforeunload',event=>{if(companyDirty||editTick!==savedTick){event.preventDefault();event.returnValue='';}});
window.addEventListener('DOMContentLoaded',async()=>{try{await refresh();const params=new URLSearchParams(location.search);if(params.get('document'))await openDocument(params.get('document'));else if(['ledger','library'].includes(params.get('view')))await showView(params.get('view'));else if(params.get('demo')==='1')await openDocument(await post('/api/specimen',{type:'invoice'}));else await showView('documents',false);}catch(error){toast('Facto ne répond pas : '+error.message);}});
