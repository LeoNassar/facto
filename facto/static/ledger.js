'use strict';
let ledgerState={rows:[],years:[]},ledgerSelected=null,ledgerEditing=null,ledgerImport=null,trackedPayment=null,orderEditing=null;

async function refreshLedger(){
 ledgerState=await api('/api/ledger');
 const selected=$('ledger-year').value;$('ledger-year').replaceChildren(new Option('Toutes les années',''),...ledgerState.years.map(year=>new Option(year,year)));
 if(ledgerState.years.includes(selected))$('ledger-year').value=selected;
 renderLedger();
}
function ledgerParams(){return new URLSearchParams({year:$('ledger-year').value,basis:$('ledger-basis').value,status:$('ledger-status').value,q:$('ledger-search').value.trim()});}
function ledgerFiltered(){
 const year=$('ledger-year').value,basis=$('ledger-basis').value,status=$('ledger-status').value,q=$('ledger-search').value.trim().toLocaleLowerCase('fr-FR');
 return ledgerState.rows.filter(row=>{
  const dates=basis==='payment'?row.payments.map(p=>p.date):[row.date];
  return(!year||dates.some(d=>d.startsWith(year+'-')))&&(!q||[row.number,row.label,row.work_reference,row.contact,row.work_display_label,row.client_name,row.notes,row.order_number].join(' ').toLocaleLowerCase('fr-FR').includes(q))&&
   (!status||(status==='due'&&row.remaining_cents>0)||(status==='paid'&&row.status==='Payée')||(status==='partial'&&row.status==='Partiellement payée')||(status==='review'&&row.needs_review)||(status==='order_missing'&&!row.order_number));
 });
}
function renderLedger(){
 const rows=ledgerFiltered(),sum=key=>rows.reduce((n,r)=>n+Number(r[key]||0),0),reviews=rows.filter(r=>r.needs_review);
 $('ledger-total').textContent=currency(sum('total_cents'));$('ledger-paid').textContent=currency(sum('paid_cents'));$('ledger-due').textContent=currency(sum('remaining_cents'));
 $('ledger-tax-summary').textContent=currency(sum('net_cents'))+' HT · '+currency(sum('vat_cents'))+' TVA';
 $('ledger-paid-tax-summary').textContent=currency(sum('paid_net_cents'))+' HT · '+currency(sum('paid_vat_cents'))+' TVA';
 $('ledger-due-tax-summary').textContent=currency(sum('remaining_net_cents'))+' HT · '+currency(sum('remaining_vat_cents'))+' TVA';
 $('ledger-review-summary').textContent=reviews.length?reviews.length+' solde'+(reviews.length>1?'s':'')+' à confirmer':'Soldes confirmés';
 const allReviews=ledgerState.rows.filter(r=>r.needs_review).length;
 $('ledger-review-notice').hidden=!allReviews;$('ledger-review-notice').firstElementChild.textContent=allReviews+' facture'+(allReviews>1?'s comportent':' comporte')+' des versements à vérifier. Les soldes concernés restent à confirmer.';
 $('ledger-count').textContent=rows.length+' facture'+(rows.length>1?'s':'');$('ledger-empty').hidden=rows.length>0;$('ledger-rows').replaceChildren();
 for(const row of rows){
  const tr=node('tr'),info=node('td','ledger-identity'),open=node('button','document-link',row.number);open.type='button';open.addEventListener('click',()=>openLedgerDetail(row.id));
  info.append(open);
  const badge=node('span','badge');setBadge(badge,row.status);if(row.needs_review)badge.dataset.tone='orange';info.append(badge);tr.append(info);
  const work=node('td','ledger-work');work.dataset.label='Chantier / chef de chantier';
  const workLabel=node('span','ledger-label ledger-work-inline',row.work_display_label||row.label||row.client_name);workLabel.title=workLabel.textContent;work.append(workLabel);
  tr.append(work);
  const order=node('td','ledger-order');order.dataset.label='Bon de commande';const orderButton=node('button','ledger-order-button'+(row.order_number?'':' is-missing'),row.order_number||(row.kind==='history'?'À renseigner':'À recevoir'));orderButton.type='button';orderButton.setAttribute('aria-label','Bon de commande de '+row.number);orderButton.addEventListener('click',()=>openOrder(row));order.append(orderButton);if(row.order_number)order.append(node('small','',row.order_received_date?'Reçu le '+day(row.order_received_date):'Reçu'));tr.append(order);
  for(const [key,label]of[['net_cents','HT'],['vat_cents','TVA']]){const td=node('td','ledger-cash',currency(row[key]));td.dataset.label=label;tr.append(td);}
  const dateCell=node('td','ledger-date',day(row.date));dateCell.dataset.label='Date facture';tr.append(dateCell);
  const dates=node('td','ledger-dates');dates.dataset.label='Payé le';
  const uniqueDates=[...new Set(row.payments.map(p=>p.date))];
  if(row.needs_review)dates.append(node('span','ledger-unknown','À vérifier'));
  else if(!uniqueDates.length)dates.append(node('span','ledger-unpaid','En attente'));
  else for(const when of uniqueDates)dates.append(node('span','',when?day(when):'Acompte antérieur'));
  tr.append(dates);
  const action=node('td','ledger-action'),button=node('button',row.remaining_cents>0?'button small':'text-action',row.remaining_cents>0?'Régler':'Voir');button.type='button';button.setAttribute('aria-label',(row.remaining_cents>0?'Régler ':'Voir ')+row.number);
  button.addEventListener('click',()=>row.remaining_cents>0?openTrackedPayment(row,true):openLedgerDetail(row.id));action.append(button);if(row.remaining_cents>0){const view=node('button','text-action','Voir');view.type='button';view.setAttribute('aria-label','Voir '+row.number);view.addEventListener('click',()=>openLedgerDetail(row.id));action.append(view);}action.append(deleteButton(row.kind,row.id,'la facture '+row.number));tr.append(action);$('ledger-rows').append(tr);
 }
}
function resetLedger(){ $('ledger-basis').value='invoice';$('ledger-year').value='';$('ledger-status').value='';$('ledger-search').value='';renderLedger(); }
for(const id of['ledger-year','ledger-basis','ledger-status'])$(id).addEventListener('change',renderLedger);
$('ledger-clear-filters').addEventListener('click',resetLedger);$('ledger-search').addEventListener('input',renderLedger);$('ledger-reset').addEventListener('click',resetLedger);
$('ledger-show-review').addEventListener('click',()=>{resetLedger();$('ledger-status').value='review';renderLedger();});
$('ledger-export').addEventListener('click',()=>download('/api/ledger/csv?'+ledgerParams(),'facto-suivi-paiements.csv').catch(e=>toast(e.message)));

function openTrackedPayment(row,fromLedger){
 trackedPayment={row,fromLedger};$('payment-amount').value=(row.remaining_cents/100).toFixed(2);$('payment-date').value=state.today;
 $('payment-date').max=state.today;$('payment-date').min=row.date;$('payment-reference').value='';$('payment-error').hidden=true;paymentRequest=crypto.randomUUID();
 if($('ledger-detail-dialog').open)$('ledger-detail-dialog').close();$('payment-dialog').showModal();
}
function openLedgerDetail(id){
 const row=ledgerState.rows.find(r=>r.id===id);if(!row)return;ledgerSelected=row;
 $('ledger-detail-title').textContent='Facture '+row.number;$('ledger-detail-label').textContent=[row.work_display_label||row.label,row.client_name].filter(Boolean).join(' · ');
 $('ledger-detail-totals').replaceChildren();for(const [label,value]of[['Montant TTC',currency(row.total_cents)],['Déjà réglé',currency(row.paid_cents)],['Reste TTC',row.remaining_cents===null?'À confirmer':currency(row.remaining_cents)]]){const block=node('div');block.append(node('span','',label),node('strong','',value));$('ledger-detail-totals').append(block);}
 $('ledger-detail-notes').hidden=!row.notes&&!row.needs_review;$('ledger-detail-notes').textContent=(row.needs_review?'À vérifier : renseignez les montants TTC des anciens versements, puis décochez « à vérifier ». ':'')+(row.notes||'');
 $('ledger-detail-payments').replaceChildren();for(const p of row.payments){const item=node('div','payment-row'),description=node('div','',(p.date?day(p.date):'Date non précisée')+' · '+p.method);if(p.reference)description.append(node('small','',p.reference));item.append(description,node('strong','',currency(p.amount)));$('ledger-detail-payments').append(item);}
 if(!row.payments.length)$('ledger-detail-payments').append(node('p','muted-small',row.needs_review?'Les dates du tableau sont conservées dans la note ci-dessus.':'Aucun règlement enregistré.'));
 $('ledger-detail-original').hidden=!row.archive_id;$('ledger-detail-edit').textContent=row.kind==='history'?'Modifier la ligne':'Ouvrir la facture';$('ledger-detail-pay').hidden=!(row.remaining_cents>0);if(!$('ledger-detail-dialog').open)$('ledger-detail-dialog').showModal();
 $('ledger-detail-order-value').textContent=row.order_number||(row.kind==='history'?'Non renseigné':'À recevoir');$('ledger-detail-order-date').textContent=row.order_received_date?'Reçu le '+day(row.order_received_date):'';$('ledger-detail-order').textContent=row.order_number?'Modifier le bon':'Renseigner le bon';
}
$('ledger-detail-order').addEventListener('click',()=>openOrder(ledgerSelected));
$('ledger-detail-delete').addEventListener('click',()=>{if(ledgerSelected)requestDelete(ledgerSelected.kind,ledgerSelected.id).catch(e=>toast(e.message));});
function openOrder(row){
 if(!row)return;orderEditing=row;if($('ledger-detail-dialog').open)$('ledger-detail-dialog').close();$('order-title').textContent='Facture '+row.number;$('order-number').value=row.order_number||'';$('order-date').value=row.order_received_date||'';$('order-date').max=state.today;$('order-date').min=row.date;$('order-error').hidden=true;$('order-dialog').showModal();$('order-number').focus();
}
$('order-form').addEventListener('submit',async event=>{event.preventDefault();if(!orderEditing)return;$('order-save').disabled=true;try{await post('/api/ledger/order',{kind:orderEditing.kind,id:orderEditing.id,number:$('order-number').value,received_date:$('order-date').value,revision:orderEditing.order_revision});$('order-dialog').close();await refreshLedger();toast('Bon de commande enregistré dans le suivi.');}catch(error){$('order-error').textContent=error.message;$('order-error').hidden=false;}finally{$('order-save').disabled=false;}});
$('ledger-detail-original').addEventListener('click',()=>{const id=ledgerSelected?.archive_id;if(!id)return;$('ledger-detail-dialog').close();openArchive(id).catch(e=>toast(e.message));});
$('ledger-detail-pay').addEventListener('click',()=>openTrackedPayment(ledgerSelected,true));
$('ledger-detail-edit').addEventListener('click',()=>{const row=ledgerSelected;$('ledger-detail-dialog').close();if(row.kind==='history')openLedgerEdit(row);else openDocument(row.id).catch(e=>toast(e.message));});

function addLedgerPaymentField(payment={}){
 const row=node('div','ledger-payment-edit');row.dataset.paymentId=payment.id||crypto.randomUUID();
 const dateLabel=node('label','field','Date de réception'),when=document.createElement('input');when.type='date';when.dataset.paymentField='date';when.value=payment.date||state.today;when.required=true;when.max=state.today;dateLabel.append(when);
 const amountLabel=node('label','field','Montant reçu TTC'),amount=document.createElement('input');amount.inputMode='decimal';amount.dataset.paymentField='amount';amount.value=payment.amount===undefined?'':(payment.amount/100).toFixed(2);amount.placeholder='0,00';amount.required=true;amountLabel.append(amount);
 const methodLabel=node('label','field','Mode'),method=document.createElement('select');method.dataset.paymentField='method';for(const name of['Virement','Chèque','Carte','Espèces','Non précisé','Autre'])method.append(new Option(name,name));method.value=payment.method||'Virement';if(!method.value){method.append(new Option(payment.method,payment.method));method.value=payment.method;}methodLabel.append(method);
 const remove=node('button','icon-button','×');remove.type='button';remove.setAttribute('aria-label','Retirer ce versement');remove.addEventListener('click',()=>row.remove());row.dataset.reference=payment.reference||'';row.append(dateLabel,amountLabel,methodLabel,remove);$('ledger-edit-payments').append(row);
}
function openLedgerEdit(row=null){
 ledgerEditing=row;$('ledger-edit-form').reset();$('ledger-edit-title').textContent=row?'Modifier la facture '+row.number:'Ajouter une ancienne facture';$('ledger-edit-error').hidden=true;
 for(const [id,key]of[['number','number'],['date','date'],['label','label'],['client','client_name'],['notes','notes']])$('ledger-edit-'+id).value=row?.[key]||(id==='date'?state.today:'');
 for(const key of['net','vat'])$('ledger-edit-'+key).value=row?(row[key+'_cents']/100).toFixed(2):(key==='vat'?'0.00':'');
 $('ledger-edit-date').max=state.today;$('ledger-edit-review').checked=!!row?.needs_review;$('ledger-edit-delete').hidden=!row;$('ledger-edit-payments').replaceChildren();for(const p of row?.payments||[])addLedgerPaymentField(p);$('ledger-edit-dialog').showModal();
 $('ledger-edit-order').value=row?.order_number||'';$('ledger-edit-order').closest('label').hidden=!!row;
}
$('ledger-new').addEventListener('click',()=>openLedgerEdit());$('ledger-edit-add-payment').addEventListener('click',()=>addLedgerPaymentField());
$('ledger-edit-form').addEventListener('submit',async event=>{event.preventDefault();$('ledger-edit-save').disabled=true;try{
 const data={};for(const [id,key]of[['number','number'],['date','date'],['label','label'],['client','client_name'],['notes','notes'],['net','net'],['vat','vat']])data[key]=$('ledger-edit-'+id).value;
 data.order_number=$('ledger-edit-order').value;data.needs_review=$('ledger-edit-review').checked;data.payments=Array.from($('ledger-edit-payments').children).map(row=>{const p={id:row.dataset.paymentId,reference:row.dataset.reference};row.querySelectorAll('[data-payment-field]').forEach(input=>p[input.dataset.paymentField]=input.value);return p;});
 const result=await post('/api/ledger/save',{id:ledgerEditing?.id||'',revision:ledgerEditing?.revision,data});$('ledger-edit-dialog').close();await refreshLedger();openLedgerDetail(result.id);toast('Suivi enregistré.');
 }catch(error){$('ledger-edit-error').textContent=error.message;$('ledger-edit-error').hidden=false;}finally{$('ledger-edit-save').disabled=false;}});
$('ledger-edit-delete').addEventListener('click',()=>{if(ledgerEditing)requestDelete('history',ledgerEditing.id).catch(e=>toast(e.message));});

$('ledger-import').addEventListener('click',()=>$('ledger-file').click());
$('ledger-file').addEventListener('change',async event=>{
 const file=event.target.files[0];event.target.value='';if(!file)return;
 if(!file.name.toLowerCase().endsWith('.odt')||file.size>800000){toast('Choisissez un tableau ODT de 800 Ko maximum.');return;}
 $('ledger-import').disabled=true;
 try{const content=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=()=>reject(Error('Lecture du fichier impossible.'));reader.readAsDataURL(file);});
  ledgerImport=await post('/api/ledger/preview',{content,filename:file.name});$('ledger-import-summary').textContent=ledgerImport.count+' factures · '+currency(ledgerImport.net_cents)+' HT · '+ledgerImport.review_count+' à vérifier';
  const preview=$('ledger-import-preview');preview.replaceChildren();for(const warning of ledgerImport.warnings)preview.append(node('p','form-error',warning));
  for(const row of ledgerImport.rows){const line=node('div','ledger-import-row');line.append(node('strong','',row.number),node('span','',row.label),node('b','',currency(row.total_cents)),node('small','',row.needs_review?'Versements à vérifier':row.payments.length?'Payée le '+day(row.payments[0].date):'En attente'));preview.append(line);}
  $('ledger-import-error').hidden=true;$('ledger-import-dialog').showModal();
 }catch(error){toast(error.message);}finally{$('ledger-import').disabled=false;}
});
$('ledger-import-confirm').addEventListener('click',async()=>{if(!ledgerImport)return;$('ledger-import-confirm').disabled=true;try{const result=await post('/api/ledger/import',{rows:ledgerImport.rows});$('ledger-import-dialog').close();await refreshLedger();toast(result.imported+' factures importées'+(result.skipped?' · '+result.skipped+' déjà présentes':'')+'.');}catch(error){$('ledger-import-error').textContent=error.message;$('ledger-import-error').hidden=false;}finally{$('ledger-import-confirm').disabled=false;}});
