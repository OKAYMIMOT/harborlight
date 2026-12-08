"use strict";
(async()=>{
  const I18N={
    en:{
      kicker:"HARBORLIGHT COMMUNITY SUPPORT",
      title:"Request assistance",
      orgPrefix:"Submit a request to ",
      nameLabel:"Your name",
      needLabel:"Type of assistance",
      chooseCategory:"Choose a category",
      householdLabel:"Household size",
      phoneLabel:"Phone number",
      emailLabel:"Email address",
      urgencyLabel:"How urgent is your request?",
      urgencyStandard:"Standard",
      urgencyUrgent:"Urgent",
      notesLabel:"Tell us briefly what you need",
      notesPlaceholder:"Do not include sensitive financial, identity, or medical information.",
      contactHelp:"Provide at least one contact method. Information is submitted securely to the organization for staff review. Please do not submit this form more than once for the same request.",
      privacyAck:"I have read the privacy notice above and understand that submitting a request does not guarantee assistance.",
      submitBtn:"Submit assistance request",
      submitting:"Submitting your request…",
      successTitle:"Your request was submitted.",
      refPrefix:"Reference: ",
      successNote:"Keep this reference number if you contact the organization about this request.",
      footerPowered:"Powered by Harborlight community operations",
      esNotice:null
    },
    es:{
      kicker:"APOYO COMUNITARIO HARBORLIGHT",
      title:"Solicitar asistencia",
      orgPrefix:"Enviar una solicitud a ",
      nameLabel:"Tu nombre",
      needLabel:"Tipo de asistencia",
      chooseCategory:"Elige una categoría",
      householdLabel:"Tamaño del hogar",
      phoneLabel:"Número de teléfono",
      emailLabel:"Correo electrónico",
      urgencyLabel:"¿Qué tan urgente es tu solicitud?",
      urgencyStandard:"Estándar",
      urgencyUrgent:"Urgente",
      notesLabel:"Cuéntanos brevemente qué necesitas",
      notesPlaceholder:"No incluyas información financiera, de identidad ni médica confidencial.",
      contactHelp:"Proporciona al menos un método de contacto. La información se envía de forma segura a la organización para revisión del personal. Por favor no envíes este formulario más de una vez para la misma solicitud.",
      privacyAck:"He leído el aviso de privacidad anterior y entiendo que enviar una solicitud no garantiza la asistencia.",
      submitBtn:"Enviar solicitud de asistencia",
      submitting:"Enviando tu solicitud…",
      successTitle:"Tu solicitud fue enviada.",
      refPrefix:"Referencia: ",
      successNote:"Guarda este número de referencia si te comunicas con la organización sobre esta solicitud.",
      footerPowered:"Impulsado por operaciones comunitarias Harborlight",
      esNotice:"Por favor comparte solo la información necesaria para entender tu solicitud. Enviar este formulario no garantiza asistencia ni establece elegibilidad. No incluyas números de Seguro Social, datos bancarios, contraseñas ni historiales médicos."
    }
  };
  const params=new URLSearchParams(location.search);
  let lang=params.get("lang")==="es"||(!params.get("lang")&&(navigator.language||"").toLowerCase().startsWith("es"))?"es":"en";
  let loadedConfig=null;
  let lastReference=null;

  function applyLang(next){
    lang=I18N[next]?next:"en";
    const t=I18N[lang];
    document.documentElement.lang=lang;
    const kicker=document.getElementById("public-kicker");if(kicker)kicker.textContent=t.kicker;
    const title=document.getElementById("public-title");if(title)title.textContent=t.title;
    const notes=document.getElementById("notes");if(notes)notes.placeholder=t.notesPlaceholder;
    document.querySelectorAll("[data-i18n]").forEach(el=>{const k=el.getAttribute("data-i18n");if(t[k])el.textContent=t[k]});
    if(loadedConfig){
      document.getElementById("organization-name").textContent=t.orgPrefix+loadedConfig.organization_name+".";
      document.getElementById("privacy-notice").textContent=t.esNotice||loadedConfig.privacy_notice;
    }
    if(lastReference){
      document.getElementById("reference-number").textContent=t.refPrefix+lastReference;
    }
    document.querySelectorAll("[data-lang]").forEach(btn=>{
      const active=btn.getAttribute("data-lang")===lang;
      btn.classList.toggle("secondary",!active);
      btn.setAttribute("aria-pressed",active?"true":"false");
    });
  }

  document.querySelectorAll("[data-lang]").forEach(btn=>btn.addEventListener("click",()=>applyLang(btn.getAttribute("data-lang"))));
  applyLang(lang);

  const form=document.getElementById("public-intake-form");
  const status=document.getElementById("public-status");
  const slug=location.pathname.split("/").filter(Boolean).pop();
  const endpoint="/api/public/intake/"+encodeURIComponent(slug);
  try{
    const response=await fetch(endpoint,{credentials:"same-origin",headers:{"Accept":"application/json"}});
    const config=await response.json();
    if(!response.ok)throw new Error(config.detail||"This intake form is unavailable.");
    loadedConfig=config;
    const select=document.getElementById("need");
    config.categories.forEach(category=>{const option=document.createElement("option");option.value=category;option.textContent=category;select.appendChild(option)});
    applyLang(lang);
    form.hidden=false;
  }catch(error){
    document.getElementById("organization-name").textContent=error.message;
    status.textContent=lang==="es"?"Por favor comunícate directamente con la organización para recibir asistencia.":"Please contact the organization directly for assistance.";
  }
  form.addEventListener("submit",async event=>{
    event.preventDefault();
    if(!form.reportValidity())return;
    const data=Object.fromEntries(new FormData(form));
    data.privacy_acknowledged=Boolean(data.privacy_acknowledged);
    data.website=String(data.website||"");
    data.household=Number(data.household);
    const button=form.querySelector("button[type=submit]");
    button.disabled=true;status.textContent=I18N[lang].submitting;
    try{
      const response=await fetch(endpoint,{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","Accept":"application/json"},body:JSON.stringify(data)});
      const result=await response.json();
      if(!response.ok)throw new Error(result.detail||"Unable to submit your request.");
      lastReference=result.reference;
      document.getElementById("reference-number").textContent=I18N[lang].refPrefix+result.reference;
      document.getElementById("public-success").style.display="block";
      form.hidden=true;status.textContent="";
    }catch(error){status.textContent=error.message;button.disabled=false}
  });
})();
