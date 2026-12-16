'use strict';
(() => {
 const preference=window.matchMedia('(prefers-reduced-motion: reduce)');
 const active=new Set(),latest=new WeakMap();
 function play(element,keyframes,options={}){
  if(preference.matches||!element||!element.getClientRects().length||typeof element.animate!=='function')return;
  latest.get(element)?.cancel();
  const animation=element.animate(keyframes,{duration:260,easing:'cubic-bezier(.22,1,.36,1)',...options});
  latest.set(element,animation);active.add(animation);
  animation.finished.then(()=>active.delete(animation),()=>active.delete(animation));
 }
 window.uiMotion={
  view(name){
   play(document.getElementById(name+'-view'),[{opacity:0,transform:'translateY(9px)'},{opacity:1,transform:'translateY(0)'}],{duration:310});
   const current=document.querySelector('.sidebar .nav-item.active');
   play(current,[{opacity:.75,transform:'scale(.975)'},{opacity:1,transform:'scale(1)'}]);
  },
  folder(){
   play(document.getElementById('generated-documents'),[{opacity:0,transform:'translateY(7px)'},{opacity:1,transform:'translateY(0)'}],{duration:250});
   const rows=Array.from(document.querySelectorAll('#explorer-rows tr')).slice(0,9);
   rows.forEach((row,index)=>play(row,[{opacity:0,transform:'translateY(6px)'},{opacity:1,transform:'translateY(0)'}],{duration:230,delay:index*12}));
  },
  selection(){play(document.getElementById('explorer-details'),[{opacity:.25,transform:'translateX(6px)'},{opacity:1,transform:'translateX(0)'}],{duration:210});}
 };
 const observer=new MutationObserver(records=>{
  for(const record of records){
   const element=record.target;
   if(element.open)play(element,[{opacity:0,transform:'translateY(14px) scale(.965)'},{opacity:1,transform:'translateY(0) scale(1)'}],{duration:290});
  }
 });
 document.querySelectorAll('dialog').forEach(dialog=>observer.observe(dialog,{attributes:true,attributeFilter:['open']}));
 const toast=document.getElementById('toast');
 if(toast)new MutationObserver(()=>{if(!toast.hidden)play(toast,[{opacity:0,translate:'0 8px',scale:'.97'},{opacity:1,translate:'0 0',scale:'1'}],{duration:250});}).observe(toast,{attributes:true,attributeFilter:['hidden']});
 preference.addEventListener('change',()=>{if(preference.matches)for(const animation of active){try{animation.finish();}catch(_){animation.cancel();}}});
})();
