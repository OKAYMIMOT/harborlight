"use strict";
(async()=>{
  const form=document.getElementById("public-intake-form");
  const status=document.getElementById("public-status");
  const slug=location.pathname.split("/").filter(Boolean).pop();
  const endpoint="/api/public/intake/"+encodeURIComponent(slug);
  try{
    const response=await fetch(endpoint,{credentials:"same-origin",headers:{"Accept":"application/json"}});
    const config=await response.json();
    if(!response.ok)throw new Error(config.detail||"This intake form is unavailable.");
    document.getElementById("organization-name").textContent="Submit a request to "+config.organization_name+".";
    document.getElementById("privacy-notice").textContent=config.privacy_notice;
    const select=document.getElementById("need");
    config.categories.forEach(category=>{const option=document.createElement("option");option.value=category;option.textContent=category;select.appendChild(option)});
    form.hidden=false;
  }catch(error){
    document.getElementById("organization-name").textContent=error.message;
    status.textContent="Please contact the organization directly for assistance.";
  }
  form.addEventListener("submit",async event=>{
    event.preventDefault();
    if(!form.reportValidity())return;
    const data=Object.fromEntries(new FormData(form));
    if(!data.acknowledge){status.textContent="Please confirm that you have read the notice.";return}
    delete data.acknowledge;
    data.household=Number(data.household);
    const button=form.querySelector("button[type=submit]");
    button.disabled=true;status.textContent="Submitting your request…";
    try{
      const response=await fetch(endpoint,{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","Accept":"application/json"},body:JSON.stringify(data)});
      const result=await response.json();
      if(!response.ok)throw new Error(result.detail||"Unable to submit your request.");
      document.getElementById("reference-number").textContent="Reference: "+result.reference;
      document.getElementById("public-success").style.display="block";
      form.hidden=true;status.textContent="";
    }catch(error){status.textContent=error.message;button.disabled=false}
  });
})();