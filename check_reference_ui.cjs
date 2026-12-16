const{chromium}=require('playwright');
const{expect}=require('@playwright/test');
const path=require('node:path'),fs=require('node:fs');
const root=__dirname,output=path.join(root,'.qa','reference');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
 try{
  const page=await browser.newPage({viewport:{width:1510,height:1100},acceptDownloads:true});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto('http://127.0.0.1:47833/');
  const token=await page.locator('meta[name="facto-token"]').getAttribute('content');
  const state=await(await page.request.get('http://127.0.0.1:47833/api/status',{headers:{'X-Facto-Token':token}})).json();
  const model=state.documents.find(d=>d.reference_sample);if(!model)throw Error('Reference model missing');
  await page.goto('http://127.0.0.1:47833/?document='+model.id);
  await expect(page.locator('[data-doc="layout"]')).toHaveValue('chantier');
  await expect(page.locator('#paper-preview')).toHaveClass(/chantier/);
  await expect(page.locator('#paper-preview')).toContainText('SOLDE À PAYER');
  await expect(page.locator('#total-gross')).toContainText('4 200,00');
  await expect(page.locator('#specimen-notice')).toContainText('Votre facture');
  await expect(page.locator('#issue-document')).toBeHidden();
  await page.locator('[data-step="2"]').click();
  await page.locator('#document-options > summary').click();
  await page.locator('[data-doc="layout"]').selectOption('modern');
  await expect(page.locator('#save-status')).toHaveText('Enregistré sur cet ordinateur');
  await expect(page.locator('#paper-preview')).not.toHaveClass(/chantier/);
  await page.locator('[data-doc="layout"]').selectOption('chantier');
  await expect(page.locator('#save-status')).toHaveText('Enregistré sur cet ordinateur');
  await expect(page.locator('#paper-preview')).toHaveClass(/chantier/);
  await page.screenshot({path:path.join(output,'application-chantier.png'),fullPage:true});
  const download=page.waitForEvent('download');await page.locator('#download-pdf').click();await(await download).saveAs(path.join(output,'ui-modele-chantier.pdf'));
  await page.locator('[data-view="company"]').click();
  await expect(page.locator('[data-company="pdf_template"]')).toHaveValue('chantier');
  await expect(page.locator('[data-company="bank_name"]')).not.toHaveValue('');
  await expect(page.locator('[data-company="vat_note"]')).toHaveValue(/encaissements/);
  await page.screenshot({path:path.join(output,'entreprise-preremplie.png'),fullPage:true});
  await page.goto('http://127.0.0.1:47833/?document='+model.id);
  await expect(page.locator('#paper-preview')).toHaveClass(/chantier/);
  for(const width of[390,320]){await page.setViewportSize({width,height:844});const size=await page.evaluate(()=>({width:innerWidth,scroll:document.body.scrollWidth}));if(size.scroll>width)throw Error('Page overflows at '+width);}
  await page.screenshot({path:path.join(output,'application-chantier-mobile.png'),fullPage:true});
  if(errors.length)throw Error(errors.join('; '));
  console.log(JSON.stringify({ok:true,document:model.id,companyConfigured:!!state.company.name,issuedDocuments:state.documents.filter(d=>d.state!=='draft').length,checks:['reference-template','same-totals','source-profile','no-issued-invoice','real-pdf-download','390px','320px'],errors}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
