/* Shared presentation layer. Called after the view has rendered; no API calls or role changes. */
(function(){
 const content=document.querySelector("#content");
 function filterInventory(){
   const q=(content.querySelector("#inventory-search")?.value||"").trim().toLowerCase();
   const low=content.querySelector("#filter-low-toggle")?.getAttribute("aria-pressed")==="true";
   content.querySelectorAll("[data-inv-low]").forEach(item=>{
     item.hidden=!( (!low||item.dataset.invLow==="1") && (!q||item.textContent.toLowerCase().includes(q)) );
   });
 }
 function decorate(page,profile){
   const isSubpage=page!=="home"&&!!content.querySelector(".simple-page-head");
   document.body.classList.toggle("graphite-subpage",isSubpage);
   if(!isSubpage){
     if(page==="home"){
       const settings=content.querySelector(".bento-tile--settings"),attention=content.querySelector(".bento-attention");
       if(settings&&attention&&settings.nextElementSibling!==attention)attention.before(settings);
     }
     return;
   }
   const head=content.querySelector(".simple-page-head"),title=head?.querySelector("h2");
   if(!title||head.closest(".graphite-heading"))return;
   const back=content.querySelector(".subpage-back-row");
   const heading=document.createElement("section");heading.className="graphite-heading";
   const nav=document.createElement("div");nav.className="subpage-back-row";
   const actions=document.createElement("div");actions.className="graphite-actions";
   if(back){
     [...back.children].forEach(el=>{
       if(el.matches(".home-return-link,.account-settings-link"))nav.append(el);
       else actions.append(el);
     });
     back.remove();
   }
   [...head.querySelectorAll("button,a.btn")].forEach(el=>actions.append(el));
   const count=title.textContent.match(/^(.*?)\s*\((\d+)\)$/);
   if(count)title.textContent=count[1];
   if(nav.childElementCount)heading.append(nav);
   head.before(heading);heading.append(head);
   if(actions.childElementCount)heading.after(actions);
   if(page==="contacts"&&count){
     const p=document.createElement("p");p.className="graphite-record-count";p.textContent=count[2]+" contacts";
     (actions.childElementCount?actions:heading).after(p);
   }
   if(page==="inventory"){
     const list=content.querySelector(".simple-card-list");
     if(!list||content.querySelector("#inventory-search"))return;
     const items=[...list.querySelectorAll("[data-inv-low]")];
     const metrics=document.createElement("div");metrics.className="graphite-overview";
     metrics.innerHTML='<div><strong>'+items.length+'</strong><span>Items tracked</span></div><div><strong>'+items.filter(i=>i.dataset.invLow==="1").length+'</strong><span>Low stock</span></div>';
     const search=document.createElement("div");search.className="graphite-inv-search intake-search";
     search.innerHTML='<label for="inventory-search">Find an inventory item</label><input id="inventory-search" type="search" placeholder="Item name" autocomplete="off">';
     search.querySelector("input").addEventListener("input",filterInventory);
     (content.querySelector("#filter-low-toggle")?.parentElement||list).before(metrics,search);
   }
 }
 window.HarborlightWorkspace={decorate,filterInventory};
})();
