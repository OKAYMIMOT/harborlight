const $=s=>document.querySelector(s), content=$("#content");let view="home";
const activeTabs={distribution:"give",inventory:"shelves",volunteers:"deliveries",reports:"report"};
let _lastRenderedView="",_savedOpenDrawers=[],_renderSeq=0,authReady=false,authEpoch=0;
/* Core date/a11y/i18n helpers are loaded from /static/js/core_utils.js (Phase 4 modularization). */
const VIEW_ALIASES={overview:"home",requests:"households",donors:"inventory",people:"volunteers",privacy:"settings"};
const VALID_VIEWS=new Set(["home","households","distribution","inventory","volunteers","reports","contacts","settings","messages","providers"]);
function normalizeView(v){const mapped=VIEW_ALIASES[v]||v;return VALID_VIEWS.has(mapped)?mapped:"home"}
if(typeof window!=="undefined")setInterval(()=>{const el=document.getElementById("topbar-date");if(el)el.textContent=shortReadableDate()},30000);
function subpageBackBar(_sub="",rightActionHtml=""){const prof=getWorkspaceProfile(),hasHome=prof.views.includes("home"),back=hasHome?"home":prof.defaultView;const extra=!hasHome&&view!=="settings"?'<a class="account-settings-link" href="#settings">Settings</a>':"";const backSvg='<svg class="hl-nav-chevron" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 18 9 12 15 6"/></svg>';return '<div class="subpage-back-row" style="justify-content:space-between;gap:10px;flex-wrap:wrap">'+(view===back?"":'<a class="home-return-link" href="#'+back+'" aria-label="'+(hasHome?"Back to Home":"Back to workspace")+'">'+backSvg+'<span>'+(hasHome?"Home":"Back")+'</span></a>')+extra+(rightActionHtml||"")+'</div>'}
if(typeof document!=="undefined")applyLargeTextMode(isLargeTextEnabled());
let csrfToken="",currentUserRole="",currentPantryRole="",currentMfaEnabled=false,demoLoginEnabled=false,pilotLoginEnabled=false,currentOrgName="",currentOrgSlug="";
const VOLUNTEER_WORKSPACE={views:["home","households","distribution","inventory"],defaultView:"home",badge:"Volunteer · Privacy Protected",canSeePii:false,label:"Volunteer"};
const ROLE_WORKSPACES={
director:{views:["home","households","distribution","inventory","volunteers","reports","contacts","settings"],defaultView:"home",badge:"Admin · Full Access",canSeePii:true,label:"Admin"},
volunteer:VOLUNTEER_WORKSPACE,
intake_staff:VOLUNTEER_WORKSPACE,
distribution_volunteer:VOLUNTEER_WORKSPACE,
inventory_staff:VOLUNTEER_WORKSPACE,
delivery_volunteer:VOLUNTEER_WORKSPACE,
volunteer_coordinator:VOLUNTEER_WORKSPACE,
finance_staff:VOLUNTEER_WORKSPACE,
partner_auditor:VOLUNTEER_WORKSPACE
};
function getWorkspaceProfile(){
if(currentUserRole==="admin")return ROLE_WORKSPACES.director;
return {...VOLUNTEER_WORKSPACE,views:[...VOLUNTEER_WORKSPACE.views,"settings"]};
}
function isViewAllowed(v){return getWorkspaceProfile().views.includes(normalizeView(v))}
function applyRoleWorkspaceUI(){
const prof=getWorkspaceProfile();
const isDriver=currentPantryRole==="delivery_volunteer"&&currentUserRole!=="admin";
window.__hlIsDriver=isDriver;
document.querySelectorAll(".sidebar nav a[data-view]").forEach(el=>{
const v=el.dataset.view;
el.hidden=!prof.views.includes(v);
});
if(window.HarborlightI18n?.applyNavTranslations){
window.HarborlightI18n.applyNavTranslations(isDriver);
}else{
document.querySelectorAll(".sidebar nav a[data-view='distribution']").forEach(el=>{
const icon=el.querySelector(".nav-icon");
el.innerHTML=(icon?icon.outerHTML:"")+(isDriver?" My Deliveries":" Distribution");
});
}
document.querySelectorAll("[data-admin-only]").forEach(el=>{el.hidden=currentUserRole!=="admin"});
let badgeEl=document.getElementById("sidebar-role-badge");
const sideBottom=document.querySelector(".sidebar-bottom");
if(sideBottom){
if(!badgeEl){badgeEl=document.createElement("div");badgeEl.id="sidebar-role-badge";badgeEl.className="role-privacy-badge";sideBottom.insertBefore(badgeEl,sideBottom.firstChild)}
badgeEl.textContent=prof.badge;
badgeEl.dataset.role=currentUserRole==="admin"?"admin":(currentPantryRole||"staff");
}
}
let currentBranding={org_name:"Harborlight Pantry",org_slug:"default",tagline:"Simple daily food pantry care.",city_region:"",primary_color:"#153c32",accent_color:"#2e6f5e",logo_data:""};
function applyPantryBranding(orgNameOrObj,orgSlug){
  if(orgNameOrObj&&typeof orgNameOrObj==="object"){
    currentBranding={...currentBranding,...orgNameOrObj};
  }else if(orgNameOrObj){
    currentBranding={...currentBranding,org_name:String(orgNameOrObj).trim(),org_slug:String(orgSlug||currentBranding.org_slug||"").trim()};
  }
  currentOrgName=String(currentBranding.org_name||"Harborlight Pantry").trim();
  currentOrgSlug=String(currentBranding.org_slug||"").trim();
  window.__hlPantryName=currentOrgName;
  window.__hlPantryRegion=String(currentBranding.city_region||"").trim();
  window.__hlPantryBranding=currentBranding;
  document.title=currentOrgName+" · Harborlight";
  const nameEl=document.getElementById("sidebar-pantry-name");
  if(nameEl)nameEl.textContent=currentOrgName;
  const tagEl=document.getElementById("sidebar-pantry-tagline");
  if(tagEl)tagEl.textContent=currentBranding.tagline||"Simple daily food pantry care.";
  const logoEl=document.getElementById("sidebar-pantry-logo");
  if(logoEl){
    if(currentBranding.logo_data){
      logoEl.innerHTML='<img src="'+currentBranding.logo_data+'" alt="" style="width:100%;height:100%;object-fit:cover;border-radius:8px">';
    }else{
      const initials=currentOrgName.split(/\s+/).filter(Boolean).slice(0,2).map(w=>w[0].toUpperCase()).join("")||"HL";
      logoEl.textContent=initials;
      logoEl.style.fontWeight="800";
      logoEl.style.fontSize="12px";
    }
  }
  const color=currentBranding.primary_color||"#153c32";
  if(/^#[0-9a-fA-F]{6}$/.test(color)){
    document.documentElement.style.setProperty("--pine",color);
    document.documentElement.style.setProperty("--accent",currentBranding.accent_color||color);
    const metaTheme=document.querySelector('meta[name="theme-color"]');
    if(metaTheme)metaTheme.setAttribute("content","#222226");
  }
  window.HarborlightI18n?.applyLocale?.(currentBranding);
  const sideBottom=document.querySelector(".sidebar-bottom");
  if(sideBottom&&window.HarborlightI18n&&!document.getElementById("hl-lang-select")){
    const row=document.createElement("div");
    row.className="sidebar-lang-row";
    row.innerHTML='<select id="hl-lang-select" aria-label="Language">'+window.HarborlightI18n.LANGUAGES.map(l=>'<option value="'+l.code+'"'+(window.HarborlightI18n.getLanguage()===l.code?' selected':'')+'>'+esc(l.label)+'</option>').join("")+'</select>';
    sideBottom.insertBefore(row,sideBottom.querySelector(".workspace-tag"));
    row.querySelector("select").onchange=ev=>{window.HarborlightI18n.setLanguage(ev.target.value,true);render()};
  }
}
function clearTenantCaches(){
  authEpoch++;apiCache.clear();apiInflight.clear();window.HarborlightOffline?.setScope(null);
  try{localStorage.removeItem("hl_assist_cache_v1");for(let i=sessionStorage.length-1;i>=0;i--){const k=sessionStorage.key(i);if(k?.startsWith("hl_draft_"))sessionStorage.removeItem(k)}}catch(_){}
}
window.__hlGetCsrfToken=()=>csrfToken;
window.__hlRefreshCsrfToken=async()=>{try{const r=await fetch("/api/auth/me",{credentials:"same-origin",cache:"no-store"});const d=await r.json().catch(()=>({}));if(d&&d.authenticated&&d.csrf_token){csrfToken=d.csrf_token;return csrfToken}}catch(_){}return ""};
window.__hlRefreshView=()=>{apiCache.clear();render();};
let preLoginBranding=null;
async function loadPreLoginPantryBranding(){
  const m=location.pathname.match(/^\/p\/([^/?#]+)/i);
  if(!m)return null;
  try{
    const r=await fetch("/api/public/pantry/"+encodeURIComponent(m[1]),{cache:"no-store"});
    if(!r.ok)return null;
    const b=await r.json();
    preLoginBranding=b;
    applyPantryBranding(b);
    return b;
  }catch(_){return null}
}
const HL_LOGO_SVG='<img src="/static/harborlight-logo-256.png?v=lighthouse-white1" alt="Harborlight" width="48" height="48" style="width:48px;height:48px;border-radius:12px;display:block;flex:none;box-shadow:0 4px 12px rgba(17,34,29,.16);transform:translateZ(0)">';
function showLogin(){if(document.getElementById("hl-login"))return;const e=document.createElement("div");e.id="hl-login";const brandTitle=preLoginBranding?.org_name||"Harborlight";const brandSub=preLoginBranding?.tagline||(preLoginBranding?.city_region||"Universal food pantry platform");const brandMarkHtml=preLoginBranding?.logo_data?'<img src="'+preLoginBranding.logo_data+'" alt="" style="width:46px;height:46px;border-radius:12px;object-fit:cover">':'<img src="/static/harborlight-signin.svg?v=lighthouse-white1" alt="" width="62" height="62" style="display:block;flex:none">';const demoBtn=demoLoginEnabled?'<button type="button" id="hl-demo-login" class="secondary">Preview live nonprofit demo</button>':'';const pilotBtn=pilotLoginEnabled?'<button type="button" id="hl-pilot-login" class="secondary" style="border-color:rgba(22,66,54,.35);font-weight:600">Launch Live Pilot (1,000 Households &middot; 2,000 People)</button>':'';e.innerHTML='<div class="auth-backdrop"><div class="auth-card"><div class="auth-header">'+brandMarkHtml+'<div><h2 class="brand-title" style="font-size:1.35rem;margin:0">'+esc(brandTitle)+'</h2><p class="auth-subtitle">'+esc(brandSub)+'</p></div></div><form id="hl-login-form" style="display:grid;gap:14px"><label>Email<input name="email" type="email" required autocomplete="username" placeholder="you@yourpantry.org"></label><div style="display:grid;gap:6px"><div style="display:flex;justify-content:space-between;align-items:center"><label for="hl-login-password" style="margin:0">Password</label><button type="button" id="hl-forgot-password" class="auth-link-btn">Forgot password?</button></div><input id="hl-login-password" name="password" type="password" required autocomplete="current-password" placeholder="Enter your password"></div><label id="hl-mfa-field" style="display:none">Authenticator or recovery code<input name="totp_code" type="text" inputmode="numeric" autocomplete="one-time-code" pattern="[A-Za-z0-9 -]{6,64}"></label><button type="submit" style="margin-top:4px">Sign in</button>'+pilotBtn+demoBtn+'<div class="auth-footer-switch">New food pantry? <button type="button" id="hl-switch-register" class="auth-link-btn">Register your pantry</button></div></form><form id="hl-register-form" style="display:none;gap:12px"><label>Food Pantry Name<input name="pantry_name" type="text" required minlength="2" maxlength="120" placeholder="e.g., Valley Hope Food Pantry"></label><label>City / Service Area (optional)<input name="city_region" type="text" maxlength="120" placeholder="e.g., Riverside, CA"></label><label>Theme Color<select name="primary_color"><option value="#153c32">Forest Pine</option><option value="#1b4965">Ocean Navy</option><option value="#9a3412">Warm Terracotta</option><option value="#5b21b6">Plum Berry</option><option value="#1e293b">Mountain Slate</option><option value="#3f6212">Harvest Olive</option></select></label><label>Admin Email<input name="email" type="email" required autocomplete="username" placeholder="director@yourpantry.org"></label><label>Admin Password (8+ chars)<input name="password" type="password" required minlength="8" autocomplete="new-password" placeholder="Create a password (8+ characters)"></label><button type="submit" style="margin-top:4px">Create Pantry Workspace</button><div class="auth-footer-switch">Already have an account? <button type="button" id="hl-switch-signin" class="auth-link-btn">Back to sign in</button></div></form><form id="hl-forgot-form" style="display:none;gap:14px"><p class="auth-subtitle" style="margin:0">Enter your email address and we will send you a password recovery link.</p><label>Email<input name="email" type="email" required autocomplete="email" placeholder="you@yourpantry.org"></label><button type="submit" style="margin-top:4px">Send Recovery Link</button><div class="auth-footer-switch"><button type="button" id="hl-forgot-back" class="auth-link-btn">&larr; Back to sign in</button></div></form><div id="hl-login-error" class="auth-error" role="alert"></div></div></div>';document.body.appendChild(e);const signInForm=document.getElementById("hl-login-form"),regForm=document.getElementById("hl-register-form"),forgotForm=document.getElementById("hl-forgot-form"),errBox=document.getElementById("hl-login-error");document.getElementById("hl-switch-register").onclick=()=>{signInForm.style.display="none";forgotForm.style.display="none";regForm.style.display="grid";errBox.textContent=""};document.getElementById("hl-switch-signin").onclick=()=>{signInForm.style.display="grid";regForm.style.display="none";forgotForm.style.display="none";errBox.textContent=""};document.getElementById("hl-forgot-back").onclick=()=>{signInForm.style.display="grid";regForm.style.display="none";forgotForm.style.display="none";errBox.textContent=""};regForm.onsubmit=async ev=>{ev.preventDefault();const d=Object.fromEntries(new FormData(ev.target));errBox.textContent="";try{const r=await fetch("/api/auth/register-pantry",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify(d)});const j=await r.json();if(!r.ok)throw Error(j.detail||"Could not register pantry.");clearTenantCaches();csrfToken=j.csrf_token;currentUserRole="admin";currentPantryRole="director";currentMfaEnabled=false;if(j.branding)applyPantryBranding(j.branding);applyRoleWorkspaceUI();e.remove();installLogout(j.email||d.email);initAuth()}catch(err){errBox.textContent=err.message}};const demoEl=document.getElementById("hl-demo-login");if(demoEl){demoEl.onclick=async()=>{demoEl.disabled=true;try{const r=await fetch("/api/auth/demo-login",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:"{}"});const j=await r.json();if(!r.ok)throw Error(j.detail||"Demo sign in failed");clearTenantCaches();csrfToken=j.csrf_token;currentUserRole=j.role||"admin";currentPantryRole=j.sj_role||(currentUserRole==="admin"?"director":"intake_staff");currentMfaEnabled=!!j.mfa_enabled;applyRoleWorkspaceUI();e.remove();installLogout(j.email||"demo");initAuth()}catch(err){errBox.textContent=err.message;demoEl.disabled=false}}}const pilotEl=document.getElementById("hl-pilot-login");if(pilotEl){pilotEl.onclick=async()=>{const origLabel=pilotEl.textContent;pilotEl.disabled=true;pilotEl.textContent="Loading 1,000-household live pilot...";errBox.textContent="";try{const r=await fetch("/api/auth/pilot-login",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:"{}"});const j=await r.json();if(!r.ok)throw Error(j.detail||"Live Pilot sign in failed");clearTenantCaches();csrfToken=j.csrf_token;currentUserRole=j.role||"admin";currentPantryRole=j.sj_role||"director";currentMfaEnabled=!!j.mfa_enabled;applyRoleWorkspaceUI();e.remove();installLogout(j.email||"pilot-director");initAuth()}catch(err){errBox.textContent=err.message;pilotEl.disabled=false;pilotEl.textContent=origLabel}}}document.getElementById("hl-forgot-password").onclick=()=>{signInForm.style.display="none";regForm.style.display="none";forgotForm.style.display="grid";errBox.textContent="";const pre=signInForm.querySelector('input[name="email"]')?.value||"";const finp=forgotForm.querySelector('input[name="email"]');if(finp){if(pre)finp.value=pre;finp.focus()}};forgotForm.onsubmit=async ev=>{ev.preventDefault();const email=new FormData(ev.target).get("email");if(!email)return;errBox.textContent="";const btn=forgotForm.querySelector('button[type="submit"]');if(btn)btn.disabled=true;try{const r=await fetch("/api/auth/password-reset/request",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify({email})});const j=await r.json();if(!r.ok)throw Error(j.detail||"Unable to request recovery.");errBox.style.color="#065f46";errBox.textContent=j.message||"If an account exists for that email, a recovery link has been sent."}catch(err){errBox.style.color="";errBox.textContent=err.message}finally{if(btn)btn.disabled=false}};signInForm.onsubmit=async ev=>{ev.preventDefault();const d=Object.fromEntries(new FormData(ev.target));try{const r=await fetch("/api/auth/login",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify(d)});const j=await r.json();if(j.mfa_required){const field=document.getElementById("hl-mfa-field");field.style.display="grid";field.querySelector("input").required=true;field.querySelector("input").focus();errBox.textContent="Enter your six-digit authenticator code or an unused recovery code.";return}if(!r.ok)throw Error(j.detail||"Sign in failed");clearTenantCaches();csrfToken=j.csrf_token;currentUserRole=j.role||"staff";currentPantryRole=j.sj_role||(currentUserRole==="admin"?"director":"intake_staff");currentMfaEnabled=!!j.mfa_enabled;applyRoleWorkspaceUI();e.remove();installLogout(j.email||d.email);if(j.mfa_enrollment_required){await requireAdminMfaEnrollment();return}initAuth()}catch(err){errBox.textContent=err.message}}}
async function requireAdminMfaEnrollment(){
 const logoutAndLogin=async()=>{window.__hlVoiceController?.clearSensitiveStateOnLogout?.();try{await api("/auth/logout",{method:"POST",body:"{}"})}catch(_){}csrfToken="";currentUserRole="";if($("#hl-logout"))$("#hl-logout").hidden=true;authReady=false;++_renderSeq;clearTenantCaches();content.replaceChildren();closeModal();showLogin();};
 openModal("Administrator MFA Enrollment",'<p class="muted">Administrator accounts must enroll in multi-factor authentication before using Harborlight.</p><form id="hl-mfa-step1" class="fields"><label class="wide">Current password<input name="password" type="password" required autocomplete="current-password"></label><div class="wide actions"><button type="submit">Continue</button><button type="button" id="hl-mfa-cancel" class="secondary">Cancel</button></div></form><div id="hl-mfa-err" class="auth-error" role="alert"></div>',()=>{
  $("#hl-mfa-cancel").onclick=logoutAndLogin;
  $("#hl-mfa-step1").onsubmit=async ev=>{
   ev.preventDefault();
   const password=new FormData(ev.target).get("password");
   try{
    const setup=await api("/auth/mfa/setup",{method:"POST",body:JSON.stringify({password})});
    openModal("Scan Authenticator Key",'<p class="muted">Add Harborlight to your authenticator app using this setup key:</p><pre style="user-select:all;padding:8px;background:#f4f4f6;border-radius:6px;overflow:auto">'+esc(setup.secret)+'</pre><form id="hl-mfa-step2" class="fields"><label class="wide">6-digit authenticator code<input name="totp_code" type="text" inputmode="numeric" required autocomplete="one-time-code"></label><div class="wide actions"><button type="submit">Confirm MFA</button><button type="button" id="hl-mfa-cancel2" class="secondary">Cancel</button></div></form><div id="hl-mfa-err2" class="auth-error" role="alert"></div>',()=>{
     $("#hl-mfa-cancel2").onclick=logoutAndLogin;
     $("#hl-mfa-step2").onsubmit=async ev2=>{
      ev2.preventDefault();
      const totp_code=new FormData(ev2.target).get("totp_code");
      try{
       const result=await api("/auth/mfa/confirm",{method:"POST",body:JSON.stringify({totp_code})});
       currentMfaEnabled=true;
       openModal("Save Recovery Codes",'<p class="muted">Administrator MFA is enabled. Save these one-time recovery codes securely; they are shown only once:</p><pre style="user-select:all;padding:8px;background:#f4f4f6;border-radius:6px;overflow:auto">'+esc(result.recovery_codes.join("\n"))+'</pre><div class="actions"><button type="button" id="hl-mfa-done">Continue to Harborlight</button></div>',()=>{$("#hl-mfa-done").onclick=()=>{closeModal();initAuth();};});
      }catch(err){$("#hl-mfa-err2").textContent=err.message;}
     };
    });
   }catch(err){$("#hl-mfa-err").textContent=err.message;}
  };
 });
}
function installLogout(email=""){const signout=$("#hl-logout");if(signout){signout.hidden=false;signout.onclick=()=>window.__hlSignOut?.()}window.HarborlightBackgrounds?.setUser?.(email||"default");window.__hlSignOut=async()=>{window.__hlVoiceController?.clearSensitiveStateOnLogout?.();try{await api("/auth/logout",{method:"POST",body:"{}"})}catch(err){toast("Could not confirm sign out. Reconnect and try again.");return}authReady=false;++_renderSeq;view="home";try{history.replaceState(null,"",location.pathname+location.search)}catch(_){}content.replaceChildren();if($("#hl-logout"))$("#hl-logout").hidden=true;clearTenantCaches();csrfToken="";currentUserRole="";currentPantryRole="";currentOrgName="";currentOrgSlug="";window.HarborlightBackgrounds?.setUser?.("default");document.querySelectorAll("[data-admin-only]").forEach(el=>{el.hidden=true});showLogin()}}
function showPasswordReset(token){const existing=document.getElementById("hl-login");if(existing)existing.remove();const e=document.createElement("div");e.id="hl-login";e.innerHTML='<div class="auth-backdrop"><form id="hl-reset-form" class="auth-card"><div class="auth-header">'+HL_LOGO_SVG+'<div><h2 class="brand-title" style="font-size:1.35rem;margin:0">Harborlight</h2><p class="auth-subtitle">Reset your password (8+ characters)</p></div></div><label>New password<input name="new_password" type="password" minlength="8" maxlength="200" required autocomplete="new-password"></label><label>Confirm new password<input name="confirm_password" type="password" minlength="8" maxlength="200" required autocomplete="new-password"></label><button type="submit">Update password</button><div id="hl-reset-error" class="auth-error" role="alert"></div></form></div>';document.body.appendChild(e);document.getElementById("hl-reset-form").onsubmit=async ev=>{ev.preventDefault();const d=Object.fromEntries(new FormData(ev.target));if(d.new_password!==d.confirm_password){document.getElementById("hl-reset-error").textContent="The passwords do not match.";return}try{const r=await fetch("/api/auth/password-reset/confirm",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify({token,new_password:d.new_password})});const j=await r.json();if(!r.ok)throw Error(j.detail||"Unable to reset password.");history.replaceState(null,"",location.pathname);e.remove();showLogin();document.getElementById("hl-login-error").textContent=j.message}catch(err){document.getElementById("hl-reset-error").textContent=err.message}}}
async function loadWorkspaceSwitcher(){
  try{
    const res=await api("/auth/workspaces",{noCache:true});
    const list=Array.isArray(res?.workspaces)?res.workspaces:[];
    const sideBottom=document.querySelector(".sidebar-bottom");
    let wrap=document.getElementById("sidebar-workspace-wrap");
    if(list.length<=1){if(wrap)wrap.remove();return}
    if(!sideBottom)return;
    if(!wrap){
      wrap=document.createElement("div");
      wrap.id="sidebar-workspace-wrap";
      wrap.style.cssText="margin-bottom:10px";
      sideBottom.insertBefore(wrap,sideBottom.firstChild);
    }
    wrap.innerHTML='<label style="display:block;font-size:11.5px;font-weight:700;color:var(--muted);margin-bottom:4px">Switch Food Pantry<select id="sidebar-workspace-switcher" style="width:100%;min-height:38px;font-size:13px;padding:4px 8px;margin-top:4px">'+list.map(w=>'<option value="'+w.org_id+'"'+(w.active?' selected':'')+'>'+esc(w.org_name)+'</option>').join("")+'</select></label>';
    const sel=document.getElementById("sidebar-workspace-switcher");
    if(sel)sel.onchange=async()=>{
      sel.disabled=true;
      try{
        const sw=await api("/auth/switch-workspace",{method:"POST",body:JSON.stringify({org_id:Number(sel.value)})});
        clearTenantCaches();
        currentUserRole=sw.role||"staff";
        currentPantryRole=sw.sj_role||(currentUserRole==="admin"?"director":"intake_staff");
        if(sw.branding)applyPantryBranding(sw.branding);
        applyRoleWorkspaceUI();
        const prof=getWorkspaceProfile();
        view=prof.defaultView;
        location.hash="#"+view;
        toast("Switched to "+(sw.branding?.org_name||"workspace"));
        await initAuth();
      }catch(err){toast(err.message);sel.disabled=false}
    };
  }catch(_){}
}
async function showInviteAccept(token){
  const existing=document.getElementById("hl-login");if(existing)existing.remove();
  try{
    const r=await fetch("/api/auth/invite/"+encodeURIComponent(token),{cache:"no-store"});
    const info=await r.json();
    if(!r.ok)throw Error(info.detail||"Invalid or expired invite link.");
    if(info.branding)applyPantryBranding(info.branding);
    const e=document.createElement("div");e.id="hl-login";
    e.innerHTML='<div class="auth-backdrop"><form id="hl-invite-form" class="auth-card"><div class="auth-header"><img src="/static/favicon.svg?v=lighthouse-white1" alt="Harborlight" style="width:44px;height:44px;border-radius:11px;display:block;flex:none;box-shadow:0 4px 12px rgba(17,34,29,.18)"><div><h2 class="brand-title" style="font-size:1.3rem;margin:0">Join '+esc(info.branding?.org_name||"Food Pantry")+'</h2><p class="auth-subtitle">'+esc(info.email)+'</p></div></div><label>Choose your password (8+ characters)<input name="password" type="password" minlength="8" maxlength="200" required autocomplete="new-password"></label><button type="submit">Accept Invite &amp; Enter Workspace</button><div id="hl-invite-err" class="auth-error" role="alert"></div></form></div>';
    document.body.appendChild(e);
    document.getElementById("hl-invite-form").onsubmit=async ev=>{
      ev.preventDefault();
      const pw=new FormData(ev.target).get("password");
      try{
        const acc=await fetch("/api/auth/invite/accept",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify({token,password:pw})});
        const j=await acc.json();
        if(!acc.ok)throw Error(j.detail||"Could not accept invite.");
        history.replaceState(null,"","/");
        e.remove();
        clearTenantCaches();
        initAuth();
      }catch(err){document.getElementById("hl-invite-err").textContent=err.message}
    };
  }catch(err){showLogin();const box=document.getElementById("hl-login-error");if(box)box.textContent=err.message}
}
async function initAuth(){const invMatch=location.pathname.match(/^\/invite\/([^/?#]+)/i);if(invMatch){await showInviteAccept(invMatch[1]);return}const resetToken=new URLSearchParams(location.search).get("reset_token");if(resetToken){history.replaceState(null,"",location.pathname);showPasswordReset(resetToken);return}try{const r=await fetch("/api/auth/me",{credentials:"same-origin",cache:"no-store"});const d=await r.json();demoLoginEnabled=r.ok&&d.demo_login_enabled===true;pilotLoginEnabled=r.ok&&d.pilot_login_enabled===true;if(!d.authenticated){authReady=false;++_renderSeq;clearTenantCaches();content.replaceChildren();if($("#hl-logout"))$("#hl-logout").hidden=true;await loadPreLoginPantryBranding();showLogin();return}csrfToken=d.csrf_token||"";currentUserRole=d.role||"staff";currentPantryRole=d.sj_role||(currentUserRole==="admin"?"director":"intake_staff");currentMfaEnabled=!!d.mfa_enabled;applyPantryBranding(d.branding||{org_name:d.org_name,org_slug:d.org_slug});window.HarborlightSafeguards?.renderPilotBannerAndBuildStamp?.(d);applyRoleWorkspaceUI();const prof=getWorkspaceProfile();const rawHash=location.hash?location.hash.slice(1):"";if(!rawHash||!isViewAllowed(rawHash)){view=prof.defaultView;if(location.hash!=="#"+view)location.hash="#"+view}installLogout(d.email||"");if(d.mfa_enrollment_required){await requireAdminMfaEnrollment();return}authReady=true;window.HarborlightOffline?.setScope(d);loadWorkspaceSwitcher();if(location.hash){syncViewFromHash()}else{render()}setTimeout(()=>{["home","households","distribution","inventory","volunteers","reports","contacts"].forEach(prefetchView);api("/assist/donations/suggest").then(res=>{try{const c=JSON.parse(localStorage.getItem("hl_assist_cache_v1")||"{}");c["/api/assist/donations/suggest"]={ts:Date.now(),data:res};localStorage.setItem("hl_assist_cache_v1",JSON.stringify(c))}catch(_){}}).catch(()=>{})},350)}catch(e){authReady=false;showLogin()}}
const apiCache=new Map(),apiInflight=new Map();
function invalidateCacheFor(path){
const p=String(path||"");
if(p.startsWith("/auth/")){apiCache.clear();return}
const clearKeys=(prefixes)=>{for(const k of apiCache.keys()){if(prefixes.some(pr=>k.startsWith(pr)))apiCache.delete(k)}};
if(p.startsWith("/st-josephs/give-bags")){clearKeys(["/requests","/reports","/st-josephs/home","/attention-queue","/inventory","/st-josephs/inventory"]);return}
if(p.startsWith("/requests")||p.startsWith("/st-josephs/household")||p.startsWith("/st-josephs/neighbor")){clearKeys(["/requests","/reports","/st-josephs/home","/attention-queue"]);return}
if(p.startsWith("/inventory")||p.startsWith("/st-josephs/inventory")||p.startsWith("/st-josephs/needs")||p.startsWith("/st-josephs/package-batches")||p.startsWith("/st-josephs/rotating-bag-plans")){clearKeys(["/inventory","/st-josephs/inventory","/st-josephs/needs","/st-josephs/package-batches","/st-josephs/rotating-bag-plans","/st-josephs/home","/attention-queue","/reports"]);return}
if(p.startsWith("/donors")){clearKeys(["/donors","/reports","/st-josephs/home"]);return}
if(p.startsWith("/shifts")||p.startsWith("/people")||p.startsWith("/st-josephs/deliveries")){clearKeys(["/shifts","/people","/st-josephs/deliveries","/st-josephs/home","/attention-queue"]);return}
if(p.startsWith("/st-josephs/expenses")){clearKeys(["/st-josephs/expenses","/reports","/st-josephs/home"]);return}
if(p.startsWith("/st-josephs/contacts")){clearKeys(["/st-josephs/contacts"]);return}
if(p.startsWith("/admin/")){clearKeys(["/admin/","/requests"]);return}
apiCache.clear();
}
const VIEW_PREFETCH_ENDPOINTS={
home:["/requests","/inventory","/people","/shifts","/donors","/reports/summary?period=today","/attention-queue","/st-josephs/home"],
households:["/requests"],
distribution:["/st-josephs/deliveries","/people","/requests"],
inventory:["/inventory","/donors","/inventory/intelligence","/st-josephs/inventory/lots","/st-josephs/needs"],
volunteers:["/people","/shifts","/st-josephs/deliveries"],
reports:["/reports/summary?period=month","/st-josephs/expenses","/donors"],
contacts:["/st-josephs/contacts"],
settings:["/admin/operations/status","/requests","/admin/users"]
};
function prefetchView(v){
if(!authReady)return;
const norm=normalizeView(v);
if(!isViewAllowed(norm))return;
if(norm==="settings"&&currentUserRole!=="admin")return;
let eps=VIEW_PREFETCH_ENDPOINTS[norm]||[];
if(norm==="distribution"&&currentUserRole!=="admin"&&currentPantryRole==="delivery_volunteer"){eps=["/st-josephs/deliveries"]}
if(norm==="inventory"&&currentUserRole!=="admin"&&currentPantryRole!=="inventory_staff"){eps=eps.filter(e=>e!=="/st-josephs/inventory/lots")}
for(const ep of eps){if(!apiCache.has(ep)&&!apiInflight.has(ep))api(ep).catch(()=>{})}
}
const RETRYABLE_STATUSES=new Set([408,429,502,503,504]);
function makeIdempotencyKey(prefix="hl"){const rand=Math.random().toString(36).slice(2,10);return prefix+"-"+Date.now().toString(36)+"-"+rand}
function saveSafeDraft(key,data){try{const safe={};for(const [k,v] of Object.entries(data||{})){if(!/password|secret|token|totp|mfa|ssn/i.test(k))safe[k]=v}sessionStorage.setItem("hl_draft_"+key,JSON.stringify(safe))}catch(_){}}
function loadSafeDraft(key){try{const raw=sessionStorage.getItem("hl_draft_"+key);return raw?JSON.parse(raw):null}catch(_){return null}}
function clearSafeDraft(key){try{sessionStorage.removeItem("hl_draft_"+key)}catch(_){}}
function updateConnectionBadge(state,label){const top=$("#connection-status"),side=$("#sidebar-connection-status");if(top){top.innerHTML="<i></i>"+esc(label);top.dataset.state=state}if(side){side.innerHTML='<span class="workspace-dot"></span>'+esc(label);side.dataset.state=state}}
async function checkConnectionStatus(){if(typeof navigator!=="undefined"&&navigator.onLine===false){updateConnectionBadge("offline","Offline — drafts preserved");return false}if(!authReady)return true;try{const r=await fetch("/api/resilience/status",{cache:"no-store",credentials:"same-origin"});if(!r.ok){updateConnectionBadge("degraded","Service degraded");return false}const d=await r.json();updateConnectionBadge(d.status||"online",d.status==="online"?"Workspace online":d.status==="degraded"?"Service degraded":"Service offline");return d.status==="online"}catch(_){updateConnectionBadge("offline","Connection lost — retrying");return false}}
if(typeof window!=="undefined"){window.addEventListener("online",checkConnectionStatus);window.addEventListener("offline",checkConnectionStatus);setTimeout(checkConnectionStatus,1200);const liveSync=()=>{if(document.hidden||!csrfToken)return;if(document.querySelector("dialog[open]")||document.querySelector("#content details[open]"))return;const ae=document.activeElement;if(ae&&["INPUT","TEXTAREA","SELECT"].includes(ae.tagName))return;if(document.querySelector("#content form[data-bg-dirty='1']"))return;for(const [k,v] of apiCache.entries()){if(Date.now()-v.ts>15000&&!v.revalidating){v.revalidating=true;api(k,{noCache:true}).catch(()=>{}).finally(()=>{v.revalidating=false})}}};setInterval(liveSync,15000);window.addEventListener("focus",liveSync);document.addEventListener("visibilitychange",()=>{if(!document.hidden)liveSync()})}
async function api(path,opts={}){const epoch=authEpoch;const method=(opts.method||"GET").toUpperCase();if(method==="GET"&&!opts.noCache){const hit=apiCache.get(path);if(hit&&Date.now()-hit.ts<600000){if((hit.stale||Date.now()-hit.ts>15000)&&!hit.revalidating){hit.revalidating=true;api(path,{...opts,noCache:true}).catch(()=>{}).finally(()=>{hit.revalidating=false})}return hit.data}if(apiInflight.has(path))return apiInflight.get(path)}const headers={"Content-Type":"application/json",...(opts.headers||{})};const isMutation=["POST","PUT","PATCH","DELETE"].includes(method);if(isMutation&&csrfToken)headers["X-CSRF-Token"]=csrfToken;const idemKey=opts.idempotencyKey||(isMutation&&method!=="DELETE"&&!path.startsWith("/auth/")?makeIdempotencyKey("op"):null);if(idemKey)headers["Idempotency-Key"]=idemKey;const maxAttempts=opts.noRetry?1:((method==="GET"||idemKey)?3:1);const runFetch=(async()=>{let lastErr=null;for(let attempt=1;attempt<=maxAttempts;attempt++){try{const r=await fetch("/api"+path,{...opts,method,headers,credentials:"same-origin"});if(epoch!==authEpoch)throw Error("Workspace changed — please retry.");if(r.status===401){authReady=false;++_renderSeq;clearTenantCaches();content.replaceChildren();if($("#hl-logout"))$("#hl-logout").hidden=true;showLogin();throw Error("Please sign in to continue.")}if(r.status===403&&isMutation&&!opts._csrfRetried){let j403=null;try{j403=await r.clone().json()}catch(_){}if(j403&&String(j403.detail||"").toLowerCase().includes("csrf")){const fresh=await window.__hlRefreshCsrfToken();if(fresh){return api(path,{...opts,idempotencyKey:idemKey,_csrfRetried:true,headers:{...(opts.headers||{}),"X-CSRF-Token":fresh}})}showLogin();throw Error("Session expired — please sign in again.")}}if(RETRYABLE_STATUSES.has(r.status)&&attempt<maxAttempts){await new Promise(res=>setTimeout(res,400*attempt));continue}if(!r.ok){let detail="Request failed ("+r.status+")";try{const j=await r.json();if(j&&j.detail)detail=typeof j.detail==="string"?j.detail:JSON.stringify(j.detail)}catch(_){}throw Error(detail)}const data=r.status===204?null:await r.json();if(epoch!==authEpoch)throw Error("Workspace changed — please retry.");if(method==="GET"){apiCache.set(path,{ts:Date.now(),data});window.HarborlightOffline?.cacheRead?.(path,data)}else{invalidateCacheFor(path)}return data}catch(err){lastErr=err;if(epoch!==authEpoch)throw err;const transient=err instanceof TypeError||/network|failed to fetch|timeout/i.test(String(err.message||""));if(transient&&method==="GET"){const offlineSnap=window.HarborlightOffline?.getCachedRead?.(path);if(offlineSnap!==null&&offlineSnap!==undefined){updateConnectionBadge("offline","Offline — showing saved pantry data");return offlineSnap}}if(transient&&isMutation&&window.HarborlightOffline&&/^\/(st-josephs\/(deliveries|give-bags|give-general-bags|households|neighbor-pickups|neighbor-authorizations|visits|package-batches|packages|inventory|expenses|needs|contacts)|requests|people|shifts|inventory|donors)/.test(path)){window.HarborlightOffline.enqueue(path,method,opts.body||"{}",idemKey);updateConnectionBadge("offline","Offline — saved locally for sync");return {ok:true,queued_offline:true}}if(transient&&attempt<maxAttempts){updateConnectionBadge("degraded","Reconnecting (attempt "+(attempt+1)+")...");await new Promise(res=>setTimeout(res,500*attempt));continue}throw err}}throw lastErr||Error("Request failed")})();if(method==="GET"&&!opts.noCache){apiInflight.set(path,runFetch);const cleanup=()=>{if(apiInflight.get(path)===runFetch)apiInflight.delete(path)};runFetch.then(cleanup,cleanup)}return runFetch}
function esc(v){return String(v??"").replace(/[&<>"\']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","\'":"&#39;"}[c]))}
window.__hlCachedGet=(path)=>api(path);
function isExpressCheckinEnabled(){try{return localStorage.getItem("hl_express_checkin")==="1"}catch(_){return false}}
function setExpressCheckinEnabled(on){try{localStorage.setItem("hl_express_checkin",on?"1":"0")}catch(_){}}
let _refocusReqSearchAfterRender=false;
function toast(t,opts={}){const e=$("#toast");if(!e)return;clearTimeout(e._hlToastTimer);e.replaceChildren();const span=document.createElement("span");span.textContent=t;e.appendChild(span);if(opts&&typeof opts.onUndo==="function"){e.style.pointerEvents="auto";e.style.zIndex="10000";const btn=document.createElement("button");btn.type="button";btn.id="toast-undo-btn";btn.textContent=opts.undoLabel||"Undo";btn.style.cssText="margin-left:12px;padding:4px 12px;min-height:32px;border-radius:8px;border:1px solid rgba(255,255,255,.5);background:rgba(255,255,255,.16);color:#fff;font-weight:700;cursor:pointer;pointer-events:auto";btn.onclick=async()=>{btn.disabled=true;clearTimeout(e._hlToastTimer);try{await opts.onUndo();e.className=""}catch(err){toast(err.message||"Could not undo.")}};e.appendChild(btn)}else{e.style.pointerEvents="";e.style.zIndex=""}e.className="toast show";e._hlToastTimer=setTimeout(()=>{e.className=""},Number(opts?.duration)||3800)}
function pill(v){const s=String(v??""),low=s.toLowerCase(),slug=low.replace(/[^a-z0-9]+/g,"-").replace(/^-|-$/g,"");let tone="pill--neutral";if(/^(confirmed|checked in|fulfilled|completed|active|in stock|ready to hand out|delivered|saved|approved|published|full\b)/.test(low))tone="pill--success";else if(/(of \d+ filled|low stock|waiting for|receipt to confirm|pending|in review|within 14 days|inspection pending)/.test(low))tone="pill--warning";else if(/^(assigned|scheduled|out for delivery|recorded|ready)$/.test(low))tone="pill--info";else if(/(urgent|out of stock|expired|quarantined|unable to deliver|cancelled|no-show|disabled|within 3 days)/.test(low))tone="pill--danger";return '<span class="pill '+slug+' '+tone+'">'+esc(s)+'</span>'}
function table(headers,rows){return '<div class="table-wrap" tabindex="0"><table><thead><tr>'+headers.map(x=>'<th>'+x+'</th>').join("")+'</tr></thead><tbody>'+rows+'</tbody></table></div>'}
function panel(title,body,action=""){return '<section class="panel"><div class="panel-head"><h2>'+title+'</h2>'+action+'</div>'+body+'</section>'}
function metric(label,value,sub=""){return '<div class="card"><div class="label">'+label+'</div><div class="metric">'+value+'</div><div class="muted">'+sub+'</div></div>'}
let _modalReturnFocus=null;
function rememberModalFocus(){if(!$("#modal")?.open&&document.activeElement&&document.activeElement!==document.body)_modalReturnFocus=document.activeElement}
function openForm(title,fields,submit){rememberModalFocus();const draftKey="form_"+title.toLowerCase().replace(/[^a-z0-9]+/g,"_");$("#modal-content").innerHTML='<h2 id="modal-title">'+esc(title)+'</h2><form id="entry" class="fields">'+fields+'<div class="wide"><p id="form-action-state" class="muted" aria-live="polite"></p></div><div class="wide actions"><button type="submit">Save record</button></div></form>';$("#modal").showModal();const form=$("#entry"),stateEl=$("#form-action-state"),btn=form.querySelector('button[type="submit"]');const savedDraft=loadSafeDraft(draftKey);if(savedDraft){for(const [k,v] of Object.entries(savedDraft)){if(form.elements[k])form.elements[k].value=v}stateEl.textContent="Restored unsent draft from this session."}form.oninput=()=>saveSafeDraft(draftKey,Object.fromEntries(new FormData(form)));form.onsubmit=async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target));btn.disabled=true;stateEl.textContent="Pending — waiting for server confirmation...";try{await submit(d);clearSafeDraft(draftKey);stateEl.textContent="Saved — confirmed by server.";$("#modal").close();toast("Saved");render()}catch(err){saveSafeDraft(draftKey,d);stateEl.textContent="Failed — unsent draft preserved. "+err.message;toast(err.message)}finally{btn.disabled=false}}}
function openModal(title,bodyHtml,onReady){rememberModalFocus();$("#modal-content").innerHTML='<h2 id="modal-title">'+esc(title)+'</h2>'+bodyHtml;if(!$("#modal").open)$("#modal").showModal();if(typeof onReady==="function")onReady()}
function hlConfirm(title,message,confirmLabel="Confirm",isDanger=false){
return new Promise(resolve=>{
let done=false;const finish=val=>{if(done)return;done=true;closeModal();resolve(val)};
openModal(title,'<p style="margin:0 0 18px;line-height:1.5;color:#11221d">'+esc(message)+'</p><div class="actions" style="justify-content:flex-end"><button type="button" class="secondary" id="hl-cf-cancel">Cancel</button><button type="button" class="'+(isDanger?'danger':'')+'" id="hl-cf-ok">'+esc(confirmLabel)+'</button></div>',()=>{
$("#hl-cf-cancel").onclick=()=>finish(false);
$("#hl-cf-ok").onclick=()=>finish(true);
$("#modal").addEventListener("close",()=>finish(false),{once:true});
});
});
}
function hlPrompt(title,label,placeholder="",defaultValue="",confirmLabel="Save"){
return new Promise(resolve=>{
let done=false;const finish=val=>{if(done)return;done=true;closeModal();resolve(val)};
openModal(title,'<form id="hl-pr-form" class="fields"><label class="wide">'+esc(label)+'<input id="hl-pr-input" name="val" type="text" value="'+esc(defaultValue)+'" placeholder="'+esc(placeholder)+'" required></label><div class="wide actions" style="justify-content:flex-end"><button type="button" class="secondary" id="hl-pr-cancel">Cancel</button><button type="submit">'+esc(confirmLabel)+'</button></div></form>',()=>{
const inp=$("#hl-pr-input");if(inp){inp.focus();inp.select();}
$("#hl-pr-cancel").onclick=()=>finish(null);
$("#hl-pr-form").onsubmit=ev=>{ev.preventDefault();finish(String(inp?.value||"").trim())};
$("#modal").addEventListener("close",()=>finish(null),{once:true});
});
});
}
function syncMobileKeyboardViewport(){
  try{
    const vv=window.visualViewport;
    if(!vv)return;
    const vvh=Math.max(180,Math.round(vv.height));
    const vvTop=Math.max(0,Math.round(vv.offsetTop||0));
    const root=document.documentElement;
    root.style.setProperty("--hl-vvh",vvh+"px");
    root.style.setProperty("--hl-vv-top",vvTop+"px");
    const ae=document.activeElement;
    const editing=!!(ae&&["INPUT","TEXTAREA","SELECT"].includes(ae.tagName)&&!["checkbox","radio","button","submit","file","range","color"].includes(String(ae.type||"").toLowerCase()));
    const kbOpen=(window.innerWidth<=900)&&((window.innerHeight-vvh)>100||(editing&&vvh<window.screen.height*0.72));
    root.classList.toggle("hl-kb-open",kbOpen);
    document.body?.classList.toggle("hl-kb-open",kbOpen);
    const modalEl=document.getElementById("modal");
    if(kbOpen&&modalEl?.open&&ae&&modalEl.contains(ae)&&typeof ae.scrollIntoView==="function"){
      requestAnimationFrame(()=>{try{ae.scrollIntoView({block:"nearest",behavior:"smooth"})}catch(_){}});
    }
  }catch(_){}
}
window.__hlSyncMobileKeyboardViewport=syncMobileKeyboardViewport;
if(typeof window!=="undefined"){
  if(window.visualViewport){
    window.visualViewport.addEventListener("resize",syncMobileKeyboardViewport);
    window.visualViewport.addEventListener("scroll",syncMobileKeyboardViewport);
  }
  window.addEventListener("orientationchange",()=>setTimeout(syncMobileKeyboardViewport,200));
  document.addEventListener("focusin",()=>{syncMobileKeyboardViewport();setTimeout(syncMobileKeyboardViewport,180);setTimeout(syncMobileKeyboardViewport,380);});
  document.addEventListener("focusout",()=>setTimeout(syncMobileKeyboardViewport,180));
}
function resetMobileViewportZoom(){
  try{
    if(document.activeElement&&document.activeElement!==document.body&&typeof document.activeElement.blur==="function"){
      document.activeElement.blur();
    }
    const modalEl=document.getElementById("modal");
    if(modalEl)modalEl.scrollLeft=0;
    window.scrollTo(0,window.scrollY||0);
    const vp=document.querySelector('meta[name="viewport"]');
    if(vp&&window.visualViewport&&window.visualViewport.scale>1.01){
      const orig=vp.getAttribute("content")||"width=device-width, initial-scale=1, viewport-fit=cover";
      vp.setAttribute("content","width=device-width, initial-scale=1, maximum-scale=1, viewport-fit=cover");
      requestAnimationFrame(()=>{setTimeout(()=>{vp.setAttribute("content",orig);},120);});
    }
  }catch(_){}
}
window.__hlResetMobileZoom=resetMobileViewportZoom;
if(typeof window!=="undefined"){
  const onReturnFromNativePicker=()=>{if(document.getElementById("modal")?.open)setTimeout(resetMobileViewportZoom,180);};
  window.addEventListener("focus",onReturnFromNativePicker);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)onReturnFromNativePicker();});
}
function closeModal(){const modal=$("#modal");if(modal?.open)modal.close();resetMobileViewportZoom()}
if(typeof document!=="undefined"){
 const modalEl=document.querySelector("#modal");
 modalEl?.addEventListener("close",()=>{const target=_modalReturnFocus;_modalReturnFocus=null;if(target&&target.isConnected&&typeof target.focus==="function"){try{target.focus()}catch(_){}}});
 const closeButton=document.querySelector("#modal > form[method=dialog] > button.close");
 closeButton?.addEventListener("click",e=>{e.preventDefault();closeModal()});
 document.addEventListener("click",e=>{
  const control=e.target?.closest?.("[data-close-modal]");
  if(control){if(control.tagName==="BUTTON")e.preventDefault();closeModal()}
 });
}
function accountSettingsPanel(){return '<section class="panel settings-account-actions" style="border:1.5px solid #fecaca;background:#fff5f5"><div class="panel-head"><h2 style="color:#991b1b">Account</h2></div><p class="muted" style="margin:0 0 14px">Finished with your shift? Sign out to protect pantry records.</p><button type="button" class="danger" id="settings-signout-btn" style="background:#dc2626;color:#fff;border:2px solid #991b1b;font-weight:800;font-size:17px;min-height:54px;padding:12px 28px;border-radius:12px;display:inline-flex;align-items:center;justify-content:center;gap:10px;box-shadow:0 4px 14px rgba(220,38,38,.32);width:100%;max-width:340px;cursor:pointer"><svg viewBox="0 0 24 24" width="22" height="22" stroke="currentColor" stroke-width="2.2" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16 17l5-5-5-5"/><path d="M21 12H9"/><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/></svg><span>Sign Out</span></button></section>'}
function pendingRequestRows(rows){return (Array.isArray(rows)?rows:[]).filter(x=>!["fulfilled","cancelled","canceled","deleted"].includes(String(x.status||"").trim().toLowerCase())&&!x.deleted_at&&x.deleted!==true)}
const field=(name,label,type="text",wide=false,req=true)=>'<label class="'+(wide?"wide":"")+'">'+label+'<input name="'+name+'" type="'+type+'"'+(req?" required":"")+'></label>';

function openCsvImportModal(defaultTarget="households"){
const canImportHouseholds=currentUserRole==="admin"&&view==="settings";
if(defaultTarget==="households"&&!canImportHouseholds){toast("Household imports are available in administrator Settings.");return}
openModal("Import Spreadsheet (CSV)",
'<p class="muted" style="margin-top:0">Move existing records from Excel or Google Sheets into Harborlight in 3 easy steps. Duplicates are flagged automatically and never merged without your review.</p>'+
'<form id="csv-import-form" class="fields">'+
'<label class="wide">What are you importing?<select id="csv-target" name="target">'+
(canImportHouseholds?'<option value="households"'+(defaultTarget==="households"?' selected':'')+'>Households (Name, Size, County, ZIP, Phone)</option>':'')+
'<option value="inventory"'+(defaultTarget==="inventory"?' selected':'')+'>Food Inventory (Item, Category, Quantity, Unit, Location)</option>'+
'<option value="donors"'+(defaultTarget==="donors"?' selected':'')+'>Donors (Name, Type, Email, Phone, Amount)</option>'+
'<option value="contacts"'+(defaultTarget==="contacts"?' selected':'')+'>Organization Contacts (Organization, Contact, Email, Phone)</option>'+
'</select></label>'+
'<label class="wide">1. Choose a .csv file from your computer<input id="csv-file-input" type="file" accept=".csv,text/csv"></label>'+
'<label class="wide">Or paste CSV rows directly<textarea id="csv-text-input" rows="4" placeholder="Name,Size,County,ZIP,Phone\nMaria Garcia,4,San Bernardino,92315,555-0142"></textarea></label>'+
'<div class="wide actions"><button type="button" id="csv-preview-btn">2. Preview Import</button><button type="button" class="secondary" data-close-modal>Cancel</button></div>'+
'</form>'+
'<div id="csv-preview-out" style="margin-top:14px" aria-live="polite"></div>',()=>{
const fileEl=$("#csv-file-input"),txtEl=$("#csv-text-input"),outEl=$("#csv-preview-out"),tgtEl=$("#csv-target");
fileEl.onchange=()=>{const f=fileEl.files&&fileEl.files[0];if(!f)return;const fr=new FileReader();fr.onload=()=>{txtEl.value=String(fr.result||"")};fr.readAsText(f)};
$("#csv-preview-btn").onclick=async()=>{
const csv_text=txtEl.value.trim(),target=tgtEl.value;
if(csv_text.length<3){outEl.innerHTML='<div class="ui-state state-error">Choose a CSV file or paste CSV rows first.</div>';return}
outEl.innerHTML='<div class="ui-state state-loading">Checking columns and duplicates…</div>';
try{
const p=await api("/import/preview",{method:"POST",body:JSON.stringify({target,csv_text,skip_duplicates:true})});
const rows=(p.preview||[]).slice(0,12).map(r=>'<tr><td>'+r.row+'</td><td>'+pill(r.status)+'</td><td>'+esc(Object.values(r.data||{}).filter(Boolean).slice(0,4).join(" · "))+'</td><td>'+esc((r.errors||[]).join(", ")||"—")+'</td></tr>').join("")||'<tr><td colspan="4">No rows found.</td></tr>';
outEl.innerHTML=
'<div class="pantry-badges"><span class="pantry-badge">Ready: '+p.ready_count+'</span><span class="pantry-badge">Duplicates (skipped): '+p.duplicate_count+'</span><span class="pantry-badge">Invalid: '+p.invalid_count+'</span></div>'+
table(["Row","Status","Parsed Data","Issues"],rows)+
'<div class="actions" style="margin-top:14px"><button type="button" id="csv-commit-btn"'+(p.ready_count?'':' disabled')+'>3. Confirm &amp; Import '+p.ready_count+' Record(s)</button></div>';
const commitBtn=$("#csv-commit-btn");
if(commitBtn)commitBtn.onclick=async()=>{
commitBtn.disabled=true;
try{
const res=await api("/import/commit",{method:"POST",body:JSON.stringify({target,csv_text,skip_duplicates:true})});
closeModal();
toast("Imported "+res.imported+" "+res.target+" record(s)");
render();
}catch(err){commitBtn.disabled=false;toast(err.message)}
};
}catch(err){outEl.innerHTML='<div class="ui-state state-error">'+esc(err.message)+'</div>'}
};
});
}

function openIntakeForm(){
const fields=field("name","Household name")+field("household","Usual household size (people)","number")+'<label>City / Region<input name="county" type="text" value="'+esc(currentBranding.city_region||"")+'" placeholder="e.g., London, Ontario, Riverside" required></label><label>Postal / ZIP Code<input name="zip_code" type="text" placeholder="e.g., SW1A 1AA or 92315" maxlength="16" required></label><label>Food need<input name="need" type="text" value="Standard Household Bag" required></label><label>Priority<select name="urgency"><option value="Standard">Standard</option><option value="Urgent">Urgent</option></select></label>'+field("phone","Phone (optional)","tel",false,false)+field("email","Email (optional)","email",false,false)+
'<details class="wide" style="border:1px solid var(--border);border-radius:10px;padding:10px 12px"><summary class="hl-disclosure"><span class="hl-disclosure-title">Optional: age breakdown &amp; dietary needs</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Open</span><span class="hl-disclosure-open">Close</span><span class="hl-disclosure-chevron"></span></span></summary>'+
'<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:10px"><label>Children (0–17)<input name="children_count" type="number" min="0" max="30" value="0"></label><label>Adults (18–64)<input name="adults_count" type="number" min="0" max="30" value="0"></label><label>Seniors (65+)<input name="seniors_count" type="number" min="0" max="30" value="0"></label></div>'+
'<div style="display:flex;gap:12px;flex-wrap:wrap;margin-top:10px;font-size:13.5px"><label style="display:inline-flex;align-items:center;gap:6px"><input type="checkbox" name="diet_halal" value="halal">Halal</label><label style="display:inline-flex;align-items:center;gap:6px"><input type="checkbox" name="diet_kosher" value="kosher">Kosher</label><label style="display:inline-flex;align-items:center;gap:6px"><input type="checkbox" name="diet_vegetarian" value="vegetarian">Vegetarian</label><label style="display:inline-flex;align-items:center;gap:6px"><input type="checkbox" name="diet_infant" value="infant_formula">Infant Formula</label><label style="display:inline-flex;align-items:center;gap:6px"><input type="checkbox" name="diet_gf" value="gluten_free">Gluten-Free</label></div></details>'+
'<label class="wide">Notes (pickup details, allergies, etc.)<textarea name="notes" rows="2" maxlength="5000" placeholder="Optional notes about the household..."></textarea></label>';
$("#modal-content").innerHTML='<h2 id="modal-title">Add Household</h2><form id="intake-entry" class="fields">'+fields+'<div class="wide"><p id="intake-triage-result" class="muted" aria-live="polite"></p></div><div class="wide actions"><button type="submit">Save Household</button></div></form>';
$("#modal").showModal();
const form=$("#intake-entry"),result=$("#intake-triage-result");
const savedDraft=loadSafeDraft("intake");
if(savedDraft){for(const [k,v] of Object.entries(savedDraft)){if(form.elements[k]&&form.elements[k].type!=="checkbox")form.elements[k].value=v}result.textContent="Restored unsent draft from this session."}
form.oninput=()=>saveSafeDraft("intake",Object.fromEntries(new FormData(form)));
form.onsubmit=async e=>{
e.preventDefault();const fd=new FormData(form);const d=Object.fromEntries(fd);
const dietaryFlags=["diet_halal","diet_kosher","diet_vegetarian","diet_infant","diet_gf"].map(k=>fd.get(k)).filter(Boolean);
const submitBtn=form.querySelector('.actions button');
const idemKey=form.dataset.idempotencyKey||makeIdempotencyKey("intake");
form.dataset.idempotencyKey=idemKey;
if(submitBtn)submitBtn.disabled=true;
result.textContent="Saving household...";
try{
const locNote=[d.county?"Region: "+d.county:"",d.zip_code?"Postal: "+d.zip_code:""].filter(Boolean).join(" · ");
const mergedNotes=[d.notes||"",locNote].filter(Boolean).join(" | ");
await api("/requests",{method:"POST",idempotencyKey:idemKey,body:JSON.stringify({name:d.name,need:d.need,urgency:d.urgency,phone:d.phone||"",email:d.email||"",notes:mergedNotes,household:Number(d.household||1),children_count:Number(d.children_count||0),adults_count:Number(d.adults_count||0),seniors_count:Number(d.seniors_count||0),dietary_flags:dietaryFlags})});
if(d.zip_code&&d.zip_code.trim().length>=2){
api("/st-josephs/households",{method:"POST",body:JSON.stringify({primary_contact:d.name.trim(),county:d.county||"Local",zip_code:d.zip_code.trim(),phone:d.phone||"",email:d.email||"",household_size:Number(d.household||1),notes:d.notes||""})}).catch(()=>{});
}
clearSafeDraft("intake");delete form.dataset.idempotencyKey;$("#modal").close();toast("Household saved");render()}
catch(err){saveSafeDraft("intake",d);result.textContent="Could not save — your entries are kept so you can try again. "+err.message;toast(err.message)}
finally{if(submitBtn)submitBtn.disabled=false}
};
}

async function openNewVisitModal(){
openModal("New Visit — Check In a Neighbor",
'<div class="returning-banner">'+
'<h3 style="margin:0 0 6px;font-size:19px">Returning neighbor?</h3>'+
'<p class="muted" style="margin:0 0 12px">Type their name or phone number to find them right away — no need to enter them twice.</p>'+
'<input id="nv-search-input" type="search" placeholder="Search by name or phone…" autocomplete="off" style="font-size:17px;min-height:50px">'+
'<div id="nv-search-results" style="margin-top:10px" aria-live="polite"><p class="muted" style="margin:6px 0 0">Loading households…</p></div>'+
'</div>'+
'<div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding-top:10px;border-top:1px solid var(--border)">'+
'<div><strong>First time here?</strong><div class="muted" style="font-size:14.5px">Register a new household (County &amp; ZIP) or print a neighbor proxy form.</div></div>'+
'<div class="actions" style="margin-top:0"><button type="button" id="nv-first-time-btn" style="min-height:48px">New Household</button><button type="button" class="secondary" id="nv-proxy-form-btn" style="min-height:48px">Print Proxy Form</button></div>'+
'</div>',async()=>{
$("#nv-first-time-btn").onclick=()=>openIntakeForm();
$("#nv-proxy-form-btn").onclick=()=>window.HarborlightStJosephsUI?.printNeighborProxyForm?.();
let allHouseholds=[];
try{allHouseholds=await api("/requests",{noCache:true})}catch(_){}
const input=$("#nv-search-input"),out=$("#nv-search-results");
function renderMatches(q){
const needle=String(q||"").trim().toLowerCase();
const list=(needle?allHouseholds.filter(h=>(String(h.name||"")+" "+String(h.phone||"")+" "+String(h.ref||"")).toLowerCase().includes(needle)):allHouseholds).slice(0,6);
if(!list.length){
out.innerHTML='<p class="muted" style="margin:8px 0 0">No matching returning neighbor found. Click <strong>New Household</strong> below to add them.</p>';
return;
}
out.innerHTML=list.map(h=>{
const last=String(h.updated_at||h.created_at||"").slice(0,10)||"First visit";
return '<div class="returning-result-item"><div><strong style="font-size:17px">'+esc(h.name)+'</strong><div class="muted" style="font-size:14.5px">Last visit '+esc(last)+' · usually <strong>'+Number(h.household||1)+'</strong> '+(Number(h.household||1)===1?'person':'people')+(h.phone?' · '+esc(h.phone):'')+'</div></div><button type="button" data-nv-pick="'+h.id+'" style="min-height:46px">Check in &amp; Give Food</button></div>';
}).join("");
out.querySelectorAll("[data-nv-pick]").forEach(btn=>btn.onclick=()=>{
const chosen=allHouseholds.find(x=>String(x.id)===String(btn.dataset.nvPick));
if(chosen)openQuickGiveFoodModal(chosen);
});
}
renderMatches("");
input.oninput=()=>renderMatches(input.value);
input.focus();
});
}

async function openQuickGiveFoodModal(reqObj){
const defaultBags=Number(reqObj.household||1)>=4?2:1;
openModal("Give General Household Bags — "+reqObj.name,
'<p class="muted" style="margin-top:0">Choose how many General Household Bags to give. Stock and visit history update automatically.</p>'+
'<form id="quick-give-form" class="fields">'+
'<div class="wide"><label>How many General Household Bags?</label>'+
'<div class="bag-qty-grid">'+
'<button type="button" class="bag-qty-btn'+(defaultBags===1?' is-selected':'')+'" data-bag-qty="1">1 Bag</button>'+
'<button type="button" class="bag-qty-btn'+(defaultBags===2?' is-selected':'')+'" data-bag-qty="2">2 Bags</button>'+
'<button type="button" class="bag-qty-btn" data-bag-qty="3">3 Bags</button>'+
'<button type="button" class="bag-qty-btn" data-bag-qty="4">4 Bags</button>'+
'</div></div>'+
'<label>Or type bag count<input id="qg-bag-qty" name="quantity" type="number" min="1" max="50" value="'+defaultBags+'" required></label>'+
'<label>People in household<input name="household_size" type="number" min="1" max="50" value="'+(reqObj.household||1)+'" required></label>'+
'<label class="wide" style="flex-direction:row;align-items:center;gap:10px;cursor:pointer"><input type="checkbox" id="qg-neighbor-chk" style="width:22px;min-height:22px"> Picked up by a neighbor / helper?</label>'+
'<div id="qg-neighbor-fields" class="wide" style="display:none;grid-template-columns:1fr;gap:12px;padding:14px;background:#f3f7f5;border-radius:12px;border:1px solid #d5e2dc">'+
'<label>Helper\'s Name<input name="rep_name" type="text" placeholder="Neighbor full name"></label>'+
'</div>'+
'<div class="wide"><p id="quick-give-state" class="muted" aria-live="polite" style="margin:0"></p></div>'+
'<div class="wide actions"><button type="submit" style="min-height:52px;font-size:17px">Save &amp; Give Bags</button><button type="button" class="secondary" id="quick-give-cancel" style="min-height:52px">Cancel</button></div>'+
'</form>',()=>{
const chk=$("#qg-neighbor-chk"),nf=$("#qg-neighbor-fields"),qtyEl=$("#qg-bag-qty");
$("#modal-content").querySelectorAll("[data-bag-qty]").forEach(b=>b.onclick=()=>{
qtyEl.value=b.dataset.bagQty;
$("#modal-content").querySelectorAll("[data-bag-qty]").forEach(x=>x.classList.toggle("is-selected",x===b));
});
qtyEl.oninput=()=>$("#modal-content").querySelectorAll("[data-bag-qty]").forEach(x=>x.classList.toggle("is-selected",x.dataset.bagQty===qtyEl.value));
if(chk)chk.onchange=()=>{nf.style.display=chk.checked?"grid":"none"};
$("#quick-give-cancel").onclick=closeModal;
$("#quick-give-form").onsubmit=async e=>{
e.preventDefault();
const d=Object.fromEntries(new FormData(e.target));
const st=$("#quick-give-state"),btn=e.target.querySelector('button[type="submit"]');
btn.disabled=true;st.textContent="Saving…";
try{
const res=await api("/st-josephs/give-bags",{method:"POST",body:JSON.stringify({request_id:Number(reqObj.id),household_name:reqObj.name,household_size:Number(d.household_size||reqObj.household||1),bag_quantity:Number(d.quantity||1),representative_name:(chk&&chk.checked)?String(d.rep_name||"").trim():""})});
closeModal();
toast("Saved! Gave "+res.bag_quantity+" General Household Bag(s) to "+reqObj.name);
_refocusReqSearchAfterRender=true;
apiCache.clear();
render();
}catch(err){st.textContent="Could not save: "+err.message;btn.disabled=false;toast(err.message)}
};
});
}

async function deleteHouseholdRecord(id,name){
if(!(await hlConfirm("Delete Household","Delete \""+name+"\" from Harborlight? This permanently removes this household record from the database.","Delete",true)))return;
try{
await api("/requests/"+id,{method:"DELETE"});
closeModal();
toast("Deleted "+name);
render();
}catch(err){toast("Could not delete: "+err.message)}
}

async function openWorkflow(id){
openModal("Household Details & History",'<p class="muted" style="padding:18px 0">Loading household details…</p>');
const loadingTitle=$("#modal-title");
try{
const w=await api("/requests/"+id+"/workflow",{noCache:true});
const [people,inventory,matches,referrals,providers]=await Promise.all([
api("/people").catch(()=>[]),
api("/inventory").catch(()=>[]),
api("/ai/resource-matches/"+id).catch(()=>({matches:[],message:"No automated suggestions available."})),
api("/requests/"+id+"/referrals").catch(()=>[]),
api("/providers?active_only=true").catch(()=>[])
]);
if(!$("#modal").open||$("#modal-title")!==loadingTitle)return;
const r=w.request;
if(!r)throw Error("Household record could not be found.");
const open=!["Fulfilled","Cancelled"].includes(r.status);
const transitions={New:["In review","Ready","Fulfilled","Cancelled"],"In review":["New","Ready","Fulfilled","Cancelled"],Ready:["In review","Fulfilled","Cancelled"]}[r.status]||["New","Ready","Fulfilled"];
const statusForm='<form id="workflow-status" class="fields"><label>Status<select name="status">'+transitions.map(x=>'<option>'+esc(x)+'</option>').join("")+'</select></label><button type="submit">Update Status</button></form>';
const assignment=open?'<form id="workflow-assign" class="fields"><label>Assigned staff / volunteer<select name="person_id"><option value="">Unassigned</option>'+people.filter(x=>x.status==="Active").map(x=>'<option value="'+x.id+'" '+(x.name===r.assigned_to?"selected":"")+'>'+esc(x.name)+' · '+esc(x.role)+'</option>').join("")+'</select></label><button type="submit">Save Assignment</button></form>':'<p class="muted" style="margin:0">Assigned to: '+esc(r.assigned_to||"Unassigned")+'</p>';
const assessment=r.status==="In review"?'<form id="workflow-assessment" class="fields"><label>Assessment result<select name="result"><option>Approved</option><option>Follow-up required</option><option>Not eligible</option></select></label><label class="wide">Assessment notes<textarea name="notes" maxlength="2000" rows="3"></textarea></label><div class="wide actions"><button type="submit">Record Assessment</button></div></form>':'<p class="muted" style="margin:0">Set status to <strong>In review</strong> to record an eligibility assessment.</p>';
const reserved=(w.allocations||[]).filter(x=>x.status==="Reserved");
const allocationForm=r.status==="Ready"?'<form id="workflow-reserve" class="fields"><label>Food item<select name="item_id" required>'+inventory.map(x=>'<option value="'+x.id+'" '+(x.available_quantity<1?"disabled":"")+'>'+esc(x.name)+' · '+x.available_quantity+' available '+esc(x.unit)+'</option>').join("")+'</select></label><label>Quantity<input name="quantity" type="number" min="1" max="100000" value="1" required></label><div class="wide actions"><button type="submit">Reserve Item</button></div></form>':'';
const matchRows=(matches.matches||[]).map(x=>'<tr><td>'+esc(x.name)+'</td><td>'+esc(x.category)+'</td><td>'+x.available+' '+esc(x.unit)+'</td><td>'+Math.round(x.score*100)+'%</td><td>'+esc(x.rationale)+'</td></tr>').join("")||'<tr><td colspan="5">No inventory match suggestions yet.</td></tr>';
const matchingPanel=panel("Suggested Food Items",table(["Item","Category","Available","Match","Reason"],matchRows)+'<p class="muted">'+esc(matches.message||"")+'</p>');
const allocationRows=(w.allocations||[]).map(x=>'<tr><td>'+esc(x.item_name)+'</td><td>'+x.quantity+' '+esc(x.unit)+'</td><td>'+esc(x.status)+'</td><td>'+(x.status==="Reserved"?'<button class="secondary" data-cancel-allocation="'+x.id+'">Release</button>':'—')+'</td></tr>').join("")||'<tr><td colspan="4">No reserved items.</td></tr>';
const completeForm=r.status==="Ready"?'<form id="workflow-complete" class="fields"><label class="wide">Fulfillment note<textarea name="note" minlength="3" maxlength="2000" rows="3" required placeholder="Record what was provided and any handoff details."></textarea></label><label class="wide"><input name="service_only" type="checkbox" value="true" '+(reserved.length?"disabled":"")+' style="width:auto"> Service-only fulfillment (no inventory)</label><div class="wide actions"><button type="submit">Complete Fulfillment</button></div></form>':'';
const events=(w.events||[]).map(x=>'<li><strong>'+esc(x.event_type)+'</strong><div>'+esc(x.note)+'</div><small>'+esc(String(x.created_at||"").slice(0,16).replace("T"," "))+' · '+esc(x.actor)+'</small></li>').join("")||'<li>No visits or activity recorded yet. Click <strong>Give Food</strong> above to record a pickup.</li>';
const assessments=(w.assessments||[]).map(x=>'<li><strong>'+esc(x.result)+'</strong><div>'+esc(x.notes)+'</div><small>'+esc(String(x.created_at||"").slice(0,16).replace("T"," "))+' · '+esc(x.assessed_by)+'</small></li>').join("")||'<li>No eligibility assessment recorded yet.</li>';
const referralForm=open&&providers.length?'<form id="workflow-referral" class="fields"><label>External provider<select name="provider_id" required>'+providers.map(x=>'<option value="'+x.id+'">'+esc(x.name)+' · '+esc(x.services)+'</option>').join("")+'</select></label><label>Follow-up date<input name="follow_up_at" type="date"></label><label class="wide">Internal coordination notes<textarea name="notes" maxlength="2000" rows="2" placeholder="Do not include unnecessary beneficiary details."></textarea></label><div class="wide actions"><button type="submit">Create Referral Draft</button></div></form>':'<p class="muted">No active external providers configured.</p>';
const referralRows=(referrals||[]).map(x=>{let actions='';if(x.status==='Draft')actions='<button class="secondary" data-referral-action="Sent" data-referral-id="'+x.id+'">Mark sent</button>';if(x.status==='Sent')actions='<button class="secondary" data-referral-action="Accepted" data-referral-id="'+x.id+'">Accepted</button><button class="secondary" data-referral-action="Declined" data-referral-id="'+x.id+'">Declined</button>';if(x.status==='Accepted')actions='<button class="secondary" data-referral-action="Completed" data-referral-id="'+x.id+'">Verify received</button>';if(['Sent','Accepted'].includes(x.status))actions+='<button class="secondary" data-referral-followup="'+x.id+'">Schedule follow-up</button><button class="secondary" data-provider-email="'+x.id+'">Draft provider email</button>';return '<tr><td>'+esc(x.provider_name)+'</td><td>'+esc(x.status)+'</td><td>'+esc(x.follow_up_at||'—')+'</td><td>'+esc(x.referral_method||'—')+'</td><td><div class="actions" style="margin-top:0">'+actions+'</div></td></tr>'}).join('')||'<tr><td colspan="5">No external referrals recorded.</td></tr>';
const referralPanel=panel("External Referrals",'<div class="warning">Referrals are manually coordinated. Harborlight does not send beneficiary information to providers.</div>'+referralForm+table(["Provider","Status","Follow-up","Method","Update"],referralRows));
const contactLine=[r.phone?"Phone: "+r.phone:"",r.email?"Email: "+r.email:""].filter(Boolean).join(" · ")||"No phone or email on file";

$("#modal-content").innerHTML=
'<h2 id="modal-title">'+esc(r.name)+'</h2>'+
'<p class="muted" style="margin-top:-6px">Ref: '+esc(r.ref)+' · '+esc(contactLine)+'</p>'+
'<div class="actions" style="margin-top:8px;margin-bottom:16px"><button type="button" id="wf-give-food-btn">Give Food Now</button><button type="button" class="danger" id="wf-delete-btn">Delete Household</button></div>'+
'<div class="grid">'+metric("Status",esc(r.status))+metric("Household Size",r.household+" people")+metric("Food Need",esc(r.need))+metric("Last Activity",esc(String(r.updated_at||r.created_at||"—").slice(0,10)))+'</div>'+
(r.notes?'<p style="margin:12px 0"><strong>Notes:</strong> '+esc(r.notes)+'</p>':'')+
panel("Visit &amp; Activity History",'<ul class="timeline-list">'+events+'</ul>')+
panel("Update Status",statusForm)+
'<details class="advanced-details"><summary class="hl-disclosure"><span class="hl-disclosure-title">More options: volunteer, eligibility, stock &amp; referrals</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Open</span><span class="hl-disclosure-open">Close</span><span class="hl-disclosure-chevron"></span></span></summary><div style="margin-top:14px">'+
panel("Assignment",assignment)+panel("Eligibility Assessment",assessment)+matchingPanel+panel("Resource Reservations",allocationForm+table(["Resource","Quantity","State","Action"],allocationRows))+panel("Complete Fulfillment",completeForm)+referralPanel+panel("Assessment History",'<ul class="timeline-list">'+assessments+'</ul>')+
'</div></details>';

if(!$("#modal").open)$("#modal").showModal();
const finishWorkflowAction=(msg)=>{closeModal();toast(msg);apiCache.clear();render()};
$("#wf-give-food-btn").onclick=()=>openQuickGiveFoodModal(r);
$("#wf-delete-btn").onclick=()=>deleteHouseholdRecord(r.id,r.name);
const assign=$("#workflow-assign");if(assign)assign.onsubmit=async e=>{e.preventDefault();try{const d=Object.fromEntries(new FormData(e.target));await api("/requests/"+id+"/assign",{method:"POST",body:JSON.stringify({person_id:d.person_id||null})});finishWorkflowAction("Assignment saved")}catch(err){toast(err.message)}};
const assess=$("#workflow-assessment");if(assess)assess.onsubmit=async e=>{e.preventDefault();try{await api("/requests/"+id+"/assessment",{method:"POST",body:JSON.stringify(Object.fromEntries(new FormData(e.target)))});finishWorkflowAction("Assessment recorded")}catch(err){toast(err.message)}};
const status=$("#workflow-status");if(status)status.onsubmit=async e=>{e.preventDefault();try{await api("/requests/"+id,{method:"PATCH",body:JSON.stringify(Object.fromEntries(new FormData(e.target)))});finishWorkflowAction("Status updated")}catch(err){toast(err.message)}};
const reserve=$("#workflow-reserve");if(reserve)reserve.onsubmit=async e=>{e.preventDefault();try{const d=Object.fromEntries(new FormData(e.target));await api("/requests/"+id+"/allocations",{method:"POST",body:JSON.stringify({item_id:+d.item_id,quantity:+d.quantity})});finishWorkflowAction("Resource reserved")}catch(err){toast(err.message)}};
$("#modal-content").querySelectorAll("[data-cancel-allocation]").forEach(button=>button.onclick=async()=>{try{await api("/requests/"+id+"/allocations/"+button.dataset.cancelAllocation,{method:"DELETE"});finishWorkflowAction("Reservation released")}catch(err){toast(err.message)}});
const complete=$("#workflow-complete");if(complete)complete.onsubmit=async e=>{e.preventDefault();try{const d=Object.fromEntries(new FormData(e.target));await api("/requests/"+id+"/fulfill",{method:"POST",body:JSON.stringify({note:d.note,service_only:d.service_only==="true"})});finishWorkflowAction("Fulfillment completed")}catch(err){toast(err.message)}};

const referralEntry=$("#workflow-referral");if(referralEntry)referralEntry.onsubmit=async e=>{e.preventDefault();try{const d=Object.fromEntries(new FormData(e.target));await api("/requests/"+id+"/referrals",{method:"POST",body:JSON.stringify({...d,provider_id:+d.provider_id})});finishWorkflowAction("Referral draft created")}catch(err){toast(err.message)}};
$("#modal-content").querySelectorAll("[data-referral-action]").forEach(button=>button.onclick=async()=>{const status=button.dataset.referralAction,payload={status};if(status==="Sent"){const method=await hlPrompt("Referral Sent","How was the referral sent?","Phone, Email, Portal, In person, or Other","Phone","Save");if(!method)return;payload.referral_method=method.trim()}if(status==="Completed"){if(!(await hlConfirm("Verify Assistance","Confirm that the referred assistance was received by the household?","Confirm")))return;const outcome=await hlPrompt("Verify Assistance Receipt","Record how staff verified assistance receipt (minimum 3 characters):","e.g., Confirmed with neighbor by phone","","Save");if(!outcome)return;payload.assistance_verified=true;payload.outcome_note=outcome}button.disabled=true;try{await api("/referrals/"+button.dataset.referralId,{method:"PATCH",body:JSON.stringify(payload)});finishWorkflowAction("Referral updated")}catch(err){toast(err.message)}finally{button.disabled=false}});
$("#modal-content").querySelectorAll("[data-referral-followup]").forEach(button=>button.onclick=async()=>{const due=await hlPrompt("Schedule Follow-Up","Follow-up date (YYYY-MM-DD):",todayIso(),todayIso(),"Next");if(!due)return;const channel=await hlPrompt("Follow-Up Channel","Follow-up channel (Email, Phone, Portal, In person, or Other):","Phone","Phone","Next");if(!channel)return;const notes=await hlPrompt("Internal Note","Internal note (optional, avoid unnecessary details):","Short note","","Schedule");if(notes===null)return;try{await api("/referrals/"+button.dataset.referralFollowup+"/follow-ups",{method:"POST",body:JSON.stringify({follow_up_at:due,channel:channel.trim(),notes:notes||""})});finishWorkflowAction("Follow-up scheduled")}catch(err){toast(err.message)}});
$("#modal-content").querySelectorAll("[data-provider-email]").forEach(button=>button.onclick=async()=>{if(!(await hlConfirm("Create Email Draft","Create an email draft to the provider? No beneficiary identifiers will be included, and nothing will be sent.","Create Draft")))return;try{const result=await api("/referrals/"+button.dataset.providerEmail+"/communications/draft",{method:"POST",body:"{}"});finishWorkflowAction("Email draft #"+result.message_id+" created")}catch(err){toast(err.message)}});

}catch(err){
if(!$("#modal").open||$("#modal-title")!==loadingTitle)return;
$("#modal-content").innerHTML='<h2 id="modal-title">Household Details &amp; History</h2><div class="ui-state state-error" style="margin:12px 0">Could not load this household\'s details: '+esc(err.message)+'</div><div class="actions"><button type="button" id="wf-retry-btn">Try Again</button><button type="button" class="secondary" data-close-modal>Close</button></div>';
const retryBtn=$("#wf-retry-btn");if(retryBtn)retryBtn.onclick=()=>openWorkflow(id);
toast(err.message);
}
}
function openReceiveDonationModal(inventoryList,donorList){
const donorNames=(donorList||[]).map(d=>'<option value="'+esc(d.name)+'">').join("");
const itemNames=(inventoryList||[]).map(x=>'<option value="'+esc(x.name)+'">').join("");
openModal("Receive Donation",
'<p class="muted" style="margin-top:0">Record donated food. Inventory and expiration dates update automatically.</p>'+
'<form id="simple-donation-form" class="fields">'+
'<label class="wide">Who donated it?<input name="donor_name" list="hl-donor-datalist" required placeholder="e.g., Big Bear Market or Anonymous"><datalist id="hl-donor-datalist">'+donorNames+'</datalist></label>'+
'<label class="wide">What food was donated?<input name="item_name" list="hl-item-datalist" required placeholder="e.g., Soup, Produce, Milk"><datalist id="hl-item-datalist">'+itemNames+'</datalist></label>'+
'<label>How many?<input name="quantity" type="number" min="1" max="10000" value="10" required></label>'+
'<label>Expiration date (optional)<input name="use_by_date" type="date"></label>'+
'<div class="wide"><p id="don-form-state" class="muted" aria-live="polite" style="margin:0"></p></div>'+
'<div class="wide actions"><button type="submit" style="min-height:52px;font-size:17px">Save Donation</button><button type="button" class="secondary" data-close-modal style="min-height:52px">Cancel</button></div>'+
'</form>',()=>{
$("#simple-donation-form").onsubmit=async e=>{
e.preventDefault();
const d=Object.fromEntries(new FormData(e.target));
const btn=e.target.querySelector('button[type="submit"]'),st=$("#don-form-state");
const qty=Number(d.quantity||0);
if(qty<=0){st.textContent="Enter a number greater than 0.";return}
btn.disabled=true;st.textContent="Saving donation and updating inventory…";
try{
const donorName=String(d.donor_name||"Walk-in Donor").trim();
const itemName=String(d.item_name||"").trim();
await api("/st-josephs/inventory/receive",{method:"POST",body:JSON.stringify({source_type:"donated",donor_or_vendor:donorName,item_name:itemName,quantity:qty,use_by_date:d.use_by_date||"",inspection_status:"accepted"})});
let donorObj=(donorList||[]).find(x=>String(x.name||"").toLowerCase()===donorName.toLowerCase());
if(!donorObj){
donorObj=await api("/donors",{method:"POST",body:JSON.stringify({name:donorName,donor_type:"Food donor",email:"",phone:"",contribution:itemName,amount:0,last_gift:todayIso()})}).catch(()=>null);
}
if(donorObj&&donorObj.id){
await api("/donors/"+donorObj.id+"/donations",{method:"POST",body:JSON.stringify({donation_type:"In-kind",amount:qty,currency:"USD",payment_method:"In-kind",received_at:todayIso(),in_kind_description:qty+" × "+itemName,notes:"Donation received"})}).catch(()=>{});
}
closeModal();
toast("Saved donation: "+qty+" "+itemName+" from "+donorName);
apiCache.clear();
render();
}catch(err){st.textContent="Could not save: "+err.message;btn.disabled=false;toast(err.message)}
};
});
}

// PR-08: Optional browser speech-to-text (displays transcript before submission, never auto-executes, no audio retained)
function attachVoiceInput(btnEl,inputEl,statusEl){
if(!btnEl||!inputEl)return;
const SR=window.SpeechRecognition||window.webkitSpeechRecognition;
if(!SR){
btnEl.disabled=true;
btnEl.title="Voice input is not supported in this browser; please type normally.";
if(statusEl)statusEl.textContent="Voice input is unavailable in this browser. Ordinary text input is ready.";
return;
}
let recognition=null,listening=false,baseText="";
btnEl.onclick=()=>{
if(listening&&recognition){recognition.stop();return}
baseText=inputEl.value.trim();
recognition=new SR();
recognition.lang="en-US";
recognition.interimResults=true;
recognition.continuous=false;
recognition.maxAlternatives=1;
listening=true;
btnEl.classList.add("is-listening");
btnEl.textContent="Stop Listening";
if(statusEl)statusEl.textContent="Listening… Speak clearly. Your words will appear in the box above for review before sending.";
recognition.onresult=ev=>{
let finalChunk="",interimChunk="";
for(let idx=0;idx<ev.results.length;idx++){
const seg=String(ev.results[idx][0]?.transcript||"").trim();
if(!seg)continue;
if(ev.results[idx].isFinal){
finalChunk=(finalChunk?finalChunk+" ":"")+seg;
}else{
interimChunk=(interimChunk?interimChunk+" ":"")+seg;
}
}
const spoken=(finalChunk+(finalChunk&&interimChunk?" ":"")+interimChunk).trim();
if(spoken){
inputEl.value=(baseText?baseText+" ":"")+spoken;
inputEl.focus();
}
};
recognition.onerror=ev=>{
if(statusEl)statusEl.textContent="Voice input stopped ("+(ev.error||"cancelled")+"). You can type or edit your message normally.";
};
recognition.onend=()=>{
listening=false;
btnEl.classList.remove("is-listening");
btnEl.textContent="Voice";
if(inputEl.value.trim()&&statusEl){
statusEl.textContent="Got it! Review the text above, then click Send.";
}
};
try{recognition.start()}catch(_){listening=false;btnEl.classList.remove("is-listening");btnEl.textContent="Voice"}
};
}

// PR-04: Universal Action Launcher ("What would you like to do?")
async function openActionLauncher(){
openModal("What would you like to do?",
'<p class="muted" style="margin-top:0">Choose a pantry task below. Every button opens the single standard Harborlight workflow.</p>'+
'<div class="launcher-grid">'+
'<button type="button" class="launcher-card" id="ln-add-household"><strong>Add Household / Intake</strong><span>Register a household or assistance request</span></button>'+
'<button type="button" class="launcher-card" id="ln-record-dist"><strong>Record Distribution</strong><span>Log a walk-in or scheduled food package</span></button>'+
'<button type="button" class="launcher-card" id="ln-receive-donation"><strong>Receive Donation</strong><span>Record food or monetary gift into ledger</span></button>'+
'<button type="button" class="launcher-card" id="ln-add-inventory"><strong>Manage Inventory</strong><span>Check stock levels, thresholds, or add items</span></button>'+
'<button type="button" class="launcher-card" id="ln-volunteers"><strong>Volunteers &amp; Shifts</strong><span>Assign volunteers and record attendance</span></button>'+
'<button type="button" class="launcher-card" id="ln-ask-ai"><strong>Ask Pantry Assistant</strong><span>Ask live questions with source citations</span></button>'+
'<button type="button" class="launcher-card" id="ln-nl-action"><strong>Describe an Action</strong><span>Turn plain English into a previewed draft</span></button>'+
'<button type="button" class="launcher-card" id="ln-knowledge"><strong>Pantry Knowledge Center</strong><span>Search approved procedures and guides</span></button>'+
'<button type="button" class="launcher-card" id="ln-reports"><strong>Daily, Weekly &amp; Monthly Reports</strong><span>View deterministic totals and print summaries</span></button>'+
'</div>',()=>{
$("#ln-add-household").onclick=()=>{closeModal();openIntakeForm()};
$("#ln-record-dist").onclick=()=>{closeModal();location.hash="#distribution"};
$("#ln-receive-donation").onclick=async()=>{closeModal();try{const [inv,donors]=await Promise.all([api("/inventory"),api("/donors")]);openReceiveDonationModal(inv,donors)}catch(err){toast(err.message)}};
$("#ln-add-inventory").onclick=()=>{closeModal();location.hash="#inventory"};
$("#ln-volunteers").onclick=()=>{closeModal();location.hash="#volunteers"};
$("#ln-ask-ai").onclick=()=>openAssistantModal("ask");
$("#ln-nl-action").onclick=()=>openAssistantModal("nl");
$("#ln-knowledge").onclick=()=>openAssistantModal("knowledge");
$("#ln-reports").onclick=()=>{closeModal();location.hash="#reports"};
});
}

// PR-05, PR-06, PR-08, PR-10: Grounded Pantry Assistant + NL Operations + Voice + Knowledge Center
function openAssistantModal(initialTab="ask"){
openModal("Pantry Assistant & Knowledge Center",
'<div class="assistant-tabs" role="tablist" aria-label="Assistant modes">'+
'<button type="button" role="tab" class="assistant-tab" data-atab="ask">Ask a Question</button>'+
'<button type="button" role="tab" class="assistant-tab" data-atab="nl">Describe an Action</button>'+
'<button type="button" role="tab" class="assistant-tab" data-atab="knowledge">Knowledge Center</button>'+
'</div>'+
'<div id="assistant-tab-body"></div>',()=>{
const tabs=$("#modal-content").querySelectorAll("[data-atab]");
const body=$("#assistant-tab-body");

async function renderTab(tab){
tabs.forEach(t=>{const active=t.dataset.atab===tab;t.classList.toggle("active",active);t.setAttribute("aria-selected",String(active))});

if(tab==="ask"){
body.innerHTML=
'<div class="ui-state state-loading" style="margin-bottom:12px">Answers use live authorized pantry records and approved Knowledge Center documents only. External AI models remain disabled until privacy approval.</div>'+
'<form id="staffAssistantForm" class="fields">'+
'<label class="wide">Ask about requests, low stock, donations, shifts, daily activity, or approved procedures<textarea id="staffQuestion" name="question" rows="2" maxlength="1000" required placeholder="e.g., What items are low in stock? or What is our intake policy?"></textarea></label>'+
'<div class="wide voice-row"><button type="submit">Ask Assistant</button><button type="button" id="ask-voice-btn" class="secondary voice-btn">Voice Input</button><button type="button" id="ask-clear-btn" class="secondary">Clear</button></div>'+
'<div class="wide"><p id="ask-voice-status" class="muted" aria-live="polite" style="margin:4px 0 0"></p></div>'+
'</form>'+
'<div id="staffAnswer" style="margin-top:14px" aria-live="polite"></div>';
attachVoiceInput($("#ask-voice-btn"),$("#staffQuestion"),$("#ask-voice-status"));
$("#ask-clear-btn").onclick=()=>{$("#staffQuestion").value="";$("#staffAnswer").innerHTML="";$("#staffQuestion").focus()};
$("#staffAssistantForm").onsubmit=async e=>{
e.preventDefault();
const q=$("#staffQuestion").value.trim();
if(!q)return;
const out=$("#staffAnswer");
out.innerHTML='<div class="ui-state state-loading">Checking live pantry records and approved guides…</div>';
try{
const res=await api("/assistant",{method:"POST",body:JSON.stringify({question:q})});
const sources=(res.evidence_sources||[]).map(s=>'<li><strong>'+esc(s.record_type)+'</strong>: '+esc(s.summary)+(s.updated_at?' <small>('+esc(s.updated_at)+')</small>':'')+'</li>').join("");
const cites=(res.knowledge_citations||[]).map(c=>'<li><strong>'+esc(c.title)+'</strong> ('+esc(c.category)+', updated '+esc(c.updated_at)+')</li>').join("");
out.innerHTML='<div class="ui-state state-success"><p style="margin:0 0 8px"><strong>Answer:</strong> '+esc(res.answer)+'</p>'+
'<p class="muted" style="margin:0;font-size:.88rem">Source: '+esc(res.source)+' · Generated: '+esc(res.generated_at)+'</p>'+
(sources?'<div style="margin-top:8px"><strong>Source context:</strong><ul class="source-list">'+sources+'</ul></div>':'')+
(cites?'<div style="margin-top:8px"><strong>Approved Knowledge Center citations:</strong><ul class="source-list">'+cites+'</ul></div>':'')+
'<p class="muted" style="margin:8px 0 0;font-size:.85rem">'+esc(res.limitations||"Staff must verify before taking action.")+'</p></div>';
}catch(err){
out.innerHTML='<div class="ui-state state-error">'+esc(err.message)+'</div>';
}
};
}

if(tab==="nl"){
body.innerHTML=
'<div class="ui-state state-validation" style="margin-bottom:12px"><strong>Human confirmation required:</strong> Describe an inventory receipt, donation, or household request in plain English. Harborlight creates a preview draft first and never saves until you explicitly confirm.</div>'+
'<form id="nlDraftForm" class="fields">'+
'<label class="wide">Describe what happened<textarea id="nlInstruction" name="instruction" rows="3" maxlength="1000" required placeholder="Examples:\n• Received 24 cans of vegetables from Big Bear Market\n• Big Bear Market donated $250 today\n• Add household Maria Garcia, family of 4, urgent, phone 555-0142"></textarea></label>'+
'<div class="wide voice-row"><button type="submit">Preview Draft</button><button type="button" id="nl-voice-btn" class="secondary voice-btn">Voice Input</button><button type="button" id="nl-clear-btn" class="secondary">Clear</button></div>'+
'<div class="wide"><p id="nl-voice-status" class="muted" aria-live="polite" style="margin:4px 0 0"></p></div>'+
'</form>'+
'<div id="nlPreviewArea" aria-live="polite"></div>';
attachVoiceInput($("#nl-voice-btn"),$("#nlInstruction"),$("#nl-voice-status"));
$("#nl-clear-btn").onclick=()=>{$("#nlInstruction").value="";$("#nlPreviewArea").innerHTML="";$("#nlInstruction").focus()};
$("#nlDraftForm").onsubmit=async e=>{
e.preventDefault();
const instruction=$("#nlInstruction").value.trim();
if(!instruction)return;
const area=$("#nlPreviewArea");
area.innerHTML='<div class="ui-state state-loading" style="margin-top:12px">Building structured draft preview…</div>';
try{
const draft=await api("/assistant/nl-draft",{method:"POST",body:JSON.stringify({instruction,source:"text"})});
const warnHtml=(draft.warnings||[]).length?'<div class="ui-state state-validation" style="margin:10px 0"><strong>Please review:</strong><ul class="source-list">'+draft.warnings.map(w=>'<li>'+esc(w)+'</li>').join("")+'</ul></div>':'';
const fieldRows=Object.entries(draft.fields||{}).filter(([k])=>!k.endsWith("_id")).map(([k,v])=>'<tr><td><strong>'+esc(k.replace(/_/g," "))+'</strong></td><td>'+esc(v===null||v===undefined?"—":v)+'</td></tr>').join("");
area.innerHTML='<div class="nl-preview-box">'+
'<h3 style="margin:0 0 6px">Draft Preview · '+esc(draft.action_type.replace(/_/g," "))+'</h3>'+
'<p style="margin:0 0 10px">'+esc(draft.summary)+'</p>'+warnHtml+
table(["Field","Parsed Value"],fieldRows)+
'<div class="actions" style="margin-top:12px"><button type="button" id="nl-confirm-btn">Confirm &amp; Save</button><button type="button" id="nl-cancel-btn" class="secondary">Cancel Draft</button></div>'+
'<p id="nl-confirm-state" class="muted" aria-live="polite" style="margin-top:8px"></p></div>';
const idemKey=makeIdempotencyKey("nlconfirm");
$("#nl-confirm-btn").onclick=async()=>{
const btn=$("#nl-confirm-btn"),st=$("#nl-confirm-state");
btn.disabled=true;st.textContent="Saving confirmed record through Harborlight validation & audit log…";
try{
await api("/assistant/nl-confirm",{method:"POST",idempotencyKey:idemKey,body:JSON.stringify({draft_token:draft.draft_token,confirmed:true,idempotency_key:idemKey})});
area.innerHTML='<div class="ui-state state-success" style="margin-top:12px"><strong>Confirmed and saved.</strong> Audit log updated.</div>';
toast("Confirmed action saved");
render();
}catch(err){btn.disabled=false;st.textContent="Could not save: "+err.message;toast(err.message)}
};
$("#nl-cancel-btn").onclick=async()=>{
await api("/assistant/nl-cancel",{method:"POST",body:JSON.stringify({draft_token:draft.draft_token})}).catch(()=>{});
area.innerHTML='<div class="ui-state state-empty" style="margin-top:12px">Draft cancelled. No changes were made.</div>';
};
}catch(err){
area.innerHTML='<div class="ui-state state-error" style="margin-top:12px">'+esc(err.message)+'</div>';
}
};
}

if(tab==="knowledge"){
const isAdmin=currentUserRole==="admin";
body.innerHTML=
'<div class="search-bar-row" style="display:flex;gap:8px;flex-wrap:wrap"><input id="kbSearchInput" class="search-input-lg" type="search" placeholder="Search approved pantry procedures…" aria-label="Search Knowledge Center">'+(isAdmin?'<button type="button" id="kbAddBtn">Add Procedure</button>':'')+'</div>'+
'<div id="kbFormHost"></div>'+
'<div id="kbListArea"><div class="ui-state state-loading">Loading approved procedures…</div></div>';
async function loadKb(q=""){
try{
const data=await api("/knowledge?q="+encodeURIComponent(q)+(isAdmin?"&include_all=true":""),{noCache:true});
const docs=data.documents||[];
if(!docs.length){
$("#kbListArea").innerHTML='<div class="ui-state state-empty">No approved procedures matched your search.</div>';
return;
}
$("#kbListArea").innerHTML=docs.map(doc=>
'<article class="panel" style="margin-bottom:12px;padding:14px 16px"><div class="panel-head" style="margin-bottom:6px"><h3 style="margin:0">'+esc(doc.title)+'</h3><div>'+pill(doc.category)+' '+pill(doc.status)+'</div></div>'+
'<p style="margin:0 0 8px;white-space:pre-wrap">'+esc(doc.body)+'</p>'+
'<div class="muted" style="font-size:.85rem">Last updated: '+esc(doc.updated_at)+' by '+esc(doc.updated_by||"staff")+(isAdmin?' · <button type="button" class="secondary" style="min-height:34px;padding:4px 10px" data-kb-toggle="'+doc.id+'" data-kb-status="'+(doc.status==="Published"?"Draft":"Published")+'">'+(doc.status==="Published"?"Unpublish":"Publish")+'</button>':'')+'</div></article>'
).join("");
if(isAdmin){
$("#kbListArea").querySelectorAll("[data-kb-toggle]").forEach(btn=>btn.onclick=async()=>{
try{await api("/knowledge/"+btn.dataset.kbToggle,{method:"PATCH",body:JSON.stringify({status:btn.dataset.kbStatus})});toast("Procedure status updated");loadKb($("#kbSearchInput").value)}catch(err){toast(err.message)}
});
}
}catch(err){$("#kbListArea").innerHTML='<div class="ui-state state-error">'+esc(err.message)+'</div>'}
}
loadKb("");
let kbTimer=null;
$("#kbSearchInput").oninput=e=>{clearTimeout(kbTimer);kbTimer=setTimeout(()=>loadKb(e.target.value),220)};
if(isAdmin&&$("#kbAddBtn")){
$("#kbAddBtn").onclick=()=>{
$("#kbFormHost").innerHTML='<form id="kbCreateForm" class="fields" style="margin-bottom:14px;padding:14px;border:1px solid var(--line);border-radius:10px">'+
field("title","Procedure title")+field("category","Category")+
'<label>Status<select name="status"><option value="Published">Published (visible to all staff)</option><option value="Draft">Draft (admin only)</option></select></label>'+
'<label class="wide">Approved procedure text (do not include beneficiary personal data)<textarea name="body" rows="4" required minlength="10"></textarea></label>'+
'<div class="wide actions"><button type="submit">Save Procedure</button><button type="button" id="kbCancelAdd" class="secondary">Cancel</button></div></form>';
$("#kbCancelAdd").onclick=()=>{$("#kbFormHost").innerHTML=""};
$("#kbCreateForm").onsubmit=async ev=>{
ev.preventDefault();
try{await api("/knowledge",{method:"POST",body:JSON.stringify(Object.fromEntries(new FormData(ev.target)))});$("#kbFormHost").innerHTML="";toast("Procedure saved");loadKb($("#kbSearchInput").value)}catch(err){toast(err.message)}
};
};
}
}
}

tabs.forEach(t=>t.onclick=()=>renderTab(t.dataset.atab));
renderTab(initialTab);
});
}

// PR-03: Keyboard-accessible Global Search in topbar
function initGlobalSearch(){
const input=$("#global-search-input"),box=$("#global-search-results");
if(!input||!box||input.dataset.bound)return;
input.dataset.bound="1";
let timer=null,activeIdx=-1,currentResults=[];
function closeResults(){box.hidden=true;input.setAttribute("aria-expanded","false");activeIdx=-1}
function selectItem(item){
closeResults();
input.value="";
if(item.action==="open_workflow"&&item.record_id){
location.hash="#"+(item.nav_view||"households");
setTimeout(()=>openWorkflow(Number(item.record_id)),180);
}else{
location.hash="#"+(item.nav_view||"home");
}
}
function renderResults(items,q){
currentResults=items||[];
activeIdx=-1;
if(!q||q.length<2){closeResults();return}
if(!currentResults.length){
box.innerHTML='<div class="ui-state state-empty" style="margin:4px">No authorized records matched "'+esc(q)+'".</div>';
box.hidden=false;
input.setAttribute("aria-expanded","true");
return;
}
box.innerHTML=currentResults.map((it,idx)=>'<button type="button" role="option" class="search-result-item" data-sr-idx="'+idx+'"><div class="search-result-head"><span>'+esc(it.title)+'</span>'+pill(it.type_label)+'</div><div class="search-result-sub">'+esc(it.subtitle)+'</div></button>').join("");
box.hidden=false;
input.setAttribute("aria-expanded","true");
box.querySelectorAll("[data-sr-idx]").forEach(btn=>btn.onclick=()=>selectItem(currentResults[Number(btn.dataset.srIdx)]));
}
input.addEventListener("input",()=>{
const q=input.value.trim();
clearTimeout(timer);
if(q.length<2){closeResults();return}
timer=setTimeout(async()=>{
try{const data=await api("/search?q="+encodeURIComponent(q),{noCache:true});renderResults(data.results||[],q)}catch(_){closeResults()}
},180);
});
input.addEventListener("keydown",e=>{
const items=box.querySelectorAll(".search-result-item");
if(e.key==="Escape"){closeResults();input.blur();return}
if(!items.length)return;
if(e.key==="ArrowDown"){e.preventDefault();activeIdx=(activeIdx+1)%items.length;items.forEach((el,i)=>el.classList.toggle("is-active",i===activeIdx));items[activeIdx].scrollIntoView({block:"nearest"})}
else if(e.key==="ArrowUp"){e.preventDefault();activeIdx=(activeIdx-1+items.length)%items.length;items.forEach((el,i)=>el.classList.toggle("is-active",i===activeIdx));items[activeIdx].scrollIntoView({block:"nearest"})}
else if(e.key==="Enter"&&activeIdx>=0){e.preventDefault();selectItem(currentResults[activeIdx])}
});
document.addEventListener("click",e=>{if(!box.contains(e.target)&&e.target!==input)closeResults()});
document.addEventListener("keydown",e=>{
if((e.key==="/"||(e.key.toLowerCase()==="k"&&(e.ctrlKey||e.metaKey)))&&!/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName||"")){
e.preventDefault();input.focus();input.select();
}
});
const launcherBtn=$("#universal-launcher-btn");
if(launcherBtn)launcherBtn.onclick=openActionLauncher;
const assistantBtn=$("#open-assistant-btn");
if(assistantBtn)assistantBtn.onclick=()=>openAssistantModal("ask");
}

async function render(){
const renderSeq=++_renderSeq;
const sameView=_lastRenderedView===view;
const prevScrollY=sameView?window.scrollY:0;
if(sameView){
_savedOpenDrawers=Array.from(content.querySelectorAll("details")).map((d,i)=>d.open?i:-1).filter(i=>i>=0);
}else{
_savedOpenDrawers=[];
}
try{
view=normalizeView(view);
const _prof=getWorkspaceProfile();
if(!isViewAllowed(view)){view=_prof.defaultView;if(location.hash!=="#"+view)location.hash="#"+view;return}
const tdEl=$("#topbar-date");if(tdEl)tdEl.textContent=shortReadableDate();
bindLargeTextToggles(document);
const titles={home:"Home",households:"Households & Intake",distribution:"Distribution",inventory:"Inventory",volunteers:"Volunteers",reports:"Reports & Money",contacts:"Contacts",settings:"Settings",messages:"Communications",providers:"External providers"};
$("#page-title").textContent=titles[view]||"Home";
document.querySelectorAll("[data-view]").forEach(x=>{const active=x.dataset.view===view;x.classList.toggle("active",active);if(active)x.setAttribute("aria-current","page");else x.removeAttribute("aria-current")});
const applyViewShell=()=>{
document.body.classList.toggle("is-home-view",view==="home");
if(!sameView&&content){content.classList.remove("hl-view-enter");void content.offsetWidth;content.classList.add("hl-view-enter")}
};

if(view==="home"){
const [r,i,p,s,donors,summary,attn,sjHome]=await Promise.all([
isViewAllowed("households")?api("/requests").catch(()=>[]):Promise.resolve([]),
isViewAllowed("inventory")?api("/inventory").catch(()=>[]):Promise.resolve([]),
isViewAllowed("volunteers")?api("/people").catch(()=>[]):Promise.resolve([]),
isViewAllowed("volunteers")?api("/shifts").catch(()=>[]):Promise.resolve([]),
isViewAllowed("inventory")?api("/donors").catch(()=>[]):Promise.resolve([]),
api("/reports/summary?period=today").catch(()=>null),
Promise.race([api("/attention-queue").catch(()=>({items:[],active_count:0,dismissed_count:0})),new Promise(res=>setTimeout(()=>res({items:[],active_count:0,dismissed_count:0}),1500))]),
api("/st-josephs/home").catch(()=>({priorities:{}}))
]);
applyViewShell();
// Each view loads its own resources; avoid speculative privileged requests.
const today=todayIso();
const m=summary?.metrics||{};
const sjP=sjHome?.priorities||{};
const householdsToday=m.households_served??0;
const individualsToday=m.individuals_served??0;
const distributionsToday=m.total_distributions??0;
const pendingList=pendingRequestRows(r);
const openRequests=pendingList.length;
const urgentOpenRequests=pendingList.filter(x=>String(x.urgency||"").toLowerCase()==="urgent").length;
const donationsToday=m.donations_count??0;
const lowStockItems=(Array.isArray(i)?i:[]).filter(x=>Number(x.available_quantity??x.quantity??0)<=Number(x.reorder_at??x.reorder_level??5));
const expiringCount=Number(sjP.food_expiring_soon||0);
const receiptsCount=Number(sjP.receipts_to_confirm||0);
const deliveriesWaiting=Number(sjP.deliveries_waiting_assignment||0);

const bentoAttentionRows=[];
if(expiringCount>0&&isViewAllowed("inventory")){
bentoAttentionRows.push('<li class="bento-attention-row"><span><strong>'+expiringCount+'</strong> '+(expiringCount===1?'item':'items')+' expiring soon</span><a class="bento-look-btn" href="#inventory">View &rsaquo;</a></li>');
}
if(receiptsCount>0&&isViewAllowed("reports")){
bentoAttentionRows.push('<li class="bento-attention-row"><span><strong>'+receiptsCount+'</strong> '+(receiptsCount===1?'receipt':'receipts')+' to confirm</span><a class="bento-look-btn" href="#reports">View &rsaquo;</a></li>');
}
if(lowStockItems.length>0&&isViewAllowed("inventory")){
bentoAttentionRows.push('<li class="bento-attention-row"><span><strong>'+lowStockItems.length+'</strong> '+(lowStockItems.length===1?'item':'items')+' low in stock</span><a class="bento-look-btn" href="#inventory">View &rsaquo;</a></li>');
}
if(deliveriesWaiting>0&&isViewAllowed("distribution")){
bentoAttentionRows.push('<li class="bento-attention-row"><span><strong>'+deliveriesWaiting+'</strong> '+(deliveriesWaiting===1?'delivery':'deliveries')+' waiting for a driver</span><a class="bento-look-btn" href="#distribution">View &rsaquo;</a></li>');
}
if(!bentoAttentionRows.length){
bentoAttentionRows.push('<li class="bento-attention-row bento-attention-row--empty"><span>No attention items in your workspace.</span></li>');
}

const canDist=isViewAllowed("distribution");
const canInv=isViewAllowed("inventory");
const canVol=isViewAllowed("volunteers");
const canRep=isViewAllowed("reports");
const canContacts=isViewAllowed("contacts");
const canHH=isViewAllowed("households");
const activeAttnAlerts=(expiringCount>0&&canInv?1:0)+(receiptsCount>0&&canRep?1:0)+(lowStockItems.length>0&&canInv?1:0)+(deliveriesWaiting>0&&canDist?1:0);
const bentoAttentionHtml=
'<div class="bento-attention'+(activeAttnAlerts>0?' has-alerts':'')+'" aria-label="Needs your attention">'+
'<div class="bento-attention-head"><span class="attn-alert-icon" aria-hidden="true">!</span><h3 class="bento-attention-title">Needs your attention</h3></div>'+
'<ul class="bento-attention-list" tabindex="0" aria-label="Pantry attention items">'+bentoAttentionRows.join("")+'</ul>'+
'</div>';

const bentoHomeHtml=
'<section class="bento-home" aria-label="'+esc(currentOrgName||"Food Pantry")+' Home">'+
'<div class="bento-grid">'+
(canHH?'<a class="bento-tile bento-tile--hero" href="#households" id="tile-new-visit">'+
'<span class="bento-tile-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><line x1="19" y1="8" x2="19" y2="14"/><line x1="22" y1="11" x2="16" y2="11"/></svg></span>'+
'<span class="bento-tile-text"><span class="bento-tile-title">Households &amp; Intake</span></span>'+
'</a>':'')+
(canInv?'<button type="button" class="bento-tile bento-tile--donation" id="tile-receive-donation">'+
'<span class="bento-tile-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m7.5 4.27 9 5.15"/><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/></svg></span>'+
'<span class="bento-tile-text"><span class="bento-tile-title">Receive donation</span></span>'+
'</button>':'')+
(canDist?'<a class="bento-tile bento-tile--distribution" href="#distribution" id="tile-distribution">'+
'<span class="bento-tile-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="1" y="3" width="15" height="13"/><polygon points="16 8 20 8 23 11 23 16 16 16 16 8"/><circle cx="5.5" cy="18.5" r="2.5"/><circle cx="18.5" cy="18.5" r="2.5"/></svg></span>'+
'<span class="bento-tile-text"><span class="bento-tile-title">Distribution</span></span>'+
'</a>':'')+
(canInv?'<a class="bento-tile bento-tile--compact bento-tile--inventory" href="#inventory" id="tile-inventory">'+
'<span class="bento-tile-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="6" x2="20" y2="6"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="18" x2="14" y2="18"/></svg></span>'+
'<span class="bento-tile-text"><span class="bento-tile-title">Inventory</span></span>'+
'</a>':'')+
(canVol?'<a class="bento-tile bento-tile--compact bento-tile--volunteers" href="#volunteers" id="tile-volunteers">'+
'<span class="bento-tile-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8a3 3 0 0 1 0 6"/></svg></span>'+
'<span class="bento-tile-text"><span class="bento-tile-title">Volunteers</span></span>'+
'</a>':'')+
(canRep?'<a class="bento-tile bento-tile--compact bento-tile--reports" href="#reports" id="tile-reports">'+
'<span class="bento-tile-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><line x1="6" y1="20" x2="6" y2="14"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="18" y1="20" x2="18" y2="10"/></svg></span>'+
'<span class="bento-tile-text"><span class="bento-tile-title">Reports &amp; money</span></span>'+
'</a>':'')+
(canContacts?'<a class="bento-tile bento-tile--compact bento-tile--contacts" href="#contacts" id="tile-contacts">'+
'<span class="bento-tile-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="3" width="16" height="18" rx="2"/><circle cx="12" cy="10" r="3"/><path d="M7.5 18a4.5 4.5 0 0 1 9 0"/></svg></span>'+
'<span class="bento-tile-text"><span class="bento-tile-title">Contacts</span></span>'+
'</a>':'')+
(isViewAllowed("settings")?'<a class="bento-tile bento-tile--settings" href="#settings" id="tile-settings">'+
'<span class="bento-tile-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg></span>'+
'<span class="bento-tile-text"><span class="bento-tile-title">Settings</span></span>'+
'</a>':'')+
'</div>'+
'</section>';

const attnItems=(attn.items||[]).map(item=>{
const openBtn=item.action==="open_workflow"&&item.record_id
?'<button type="button" class="secondary" data-open-workflow="'+item.record_id+'">Open record</button>'
:'<a class="btn secondary" href="#'+esc(item.nav_view||"home")+'">Open '+esc(item.nav_view||"section")+'</a>';
return '<li class="attention-item sev-'+esc(item.severity||"medium")+'"><div><strong>'+esc(item.title)+'</strong><div class="muted">'+esc(item.explanation)+'</div></div><div class="attention-actions">'+openBtn+'<button type="button" class="secondary" data-attn-dismiss="'+esc(item.item_key)+'">Dismiss</button></div></li>';
});

const serverToday=summary?.period_start||today;
const todayShifts=s.filter(x=>x.shift_date===serverToday||x.shift_date===today||!x.shift_date);
const shiftRows=(todayShifts.length?todayShifts:s).map(x=>'<li class="home-shift-row"><div class="home-shift-main"><strong class="home-shift-name">'+esc(x.person_name||x.title)+'</strong><span class="home-shift-time">'+esc(x.start_time||"—")+' – '+esc(x.end_time||"—")+'</span></div><div class="home-shift-status">'+pill(x.status||"Scheduled")+'</div></li>').join("")||'<li class="home-shift-empty">No volunteer shifts scheduled for today.</li>';

const clickableMetric=(key,label,value,sub)=>'<button type="button" class="card card-clickable" data-stat-card="'+key+'"><div class="card-top-row"><div class="label">'+label+'</div><span class="card-chevron" aria-hidden="true">&rsaquo;</span></div><div class="metric">'+value+'</div><div class="muted">'+sub+'</div></button>';
const activityHtml='<section class="panel"><div class="panel-head"><h2>Today\'s Activity</h2></div><div class="grid">'+clickableMetric("households","Households served today",householdsToday,"Unique households")+clickableMetric("individuals","Individuals served today",individualsToday,"Total people in households")+clickableMetric("distributions","Distributions completed today",distributionsToday,"Completed food packages")+clickableMetric("pending","Pending requests",openRequests,urgentOpenRequests+" urgent")+clickableMetric("donations","Donations recorded today",donationsToday,"Logged donations")+'</div></section>';

const homeChatHtml='<section class="panel" id="home-chat-panel" aria-label="Ask Harborlight" style="padding:18px 22px">'+
'<form id="home-chat-form" style="display:flex;flex-direction:column;gap:10px">'+
'<label for="home-chat-input" style="font-size:17px;font-weight:800;color:var(--ink)">Need quick help? Type or speak in plain English</label>'+
'<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:stretch">'+
'<input id="home-chat-input" type="text" placeholder="Example: What items are low in stock? or Received 20 cans of soup" autocomplete="off" style="flex:1;min-width:240px;min-height:50px;font-size:16px;padding:10px 16px" required>'+
'<button type="submit" id="home-chat-send" style="min-height:50px;padding:0 24px;font-size:16px">Send</button>'+
'<button type="button" id="home-chat-voice" class="secondary" style="min-height:50px;padding:0 18px;font-size:16px">Voice</button>'+
'</div>'+
'<div id="home-chat-voice-status" class="muted" style="font-size:13.5px" aria-live="polite"></div>'+
'<div id="home-chat-log" style="display:flex;flex-direction:column;gap:10px" aria-live="polite"></div>'+
'</form>'+
'</section>';

const attentionBody=attnItems.length
?'<ul class="attention-list">'+attnItems.join("")+'</ul>'
:'<div class="ui-state state-success">No active attention items right now. All monitored queues look healthy.</div>';
const attentionAction=attn.dismissed_count?'<button type="button" class="secondary" id="show-dismissed-attn">Show dismissed ('+attn.dismissed_count+')</button>':"";
const attentionHtml=panel("Needs Attention ("+(attn.active_count||0)+")",attentionBody,attentionAction);
const scheduleHtml='<section class="panel schedule-panel"><div class="panel-head"><h2>Today\'s Volunteer Schedule</h2></div><ul class="home-shift-list" aria-label="Volunteer schedule">'+shiftRows+'</ul></section>';

const attnBadge=activeAttnAlerts>0?' <span class="home-glance-badge">Needs Attention ('+activeAttnAlerts+')</span>':'';
const moreDetailsHtml='<details class="simple-more home-today-details"><summary class="hl-disclosure"><span class="hl-disclosure-title">Daily Overview'+attnBadge+'</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Show</span><span class="hl-disclosure-open">Hide</span><span class="hl-disclosure-chevron"><svg class="hl-nav-chevron" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="9 18 15 12 9 6"/></svg></span></span></summary>'+bentoAttentionHtml+activityHtml+scheduleHtml+'</details>';

if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML=bentoHomeHtml+moreDetailsHtml;
bindLargeTextToggles(content);
if($("#tile-receive-donation"))$("#tile-receive-donation").onclick=()=>{if(window.HarborlightSmart?.openSmartDonationFlow){window.HarborlightSmart.openSmartDonationFlow()}else{openReceiveDonationModal(i,donors)}};

const openStatModal=(statKey)=>{
const serverToday=summary?.period_start||today;
const summaryServed=Array.isArray(summary?.details?.households_served)?summary.details.households_served:null;
const servedToday=summaryServed!==null?summaryServed:(Array.isArray(r)?r:[]).filter(x=>x.status==="Fulfilled"&&(isSameDay(x.updated_at,serverToday)||isSameDay(x.created_at,serverToday)||isSameDay(x.updated_at,today)||isSameDay(x.created_at,today)));

const summaryDonations=Array.isArray(summary?.details?.donations)?summary.details.donations:null;
const todayDonations=summaryDonations!==null?summaryDonations:(Array.isArray(donors)?donors:[]).filter(d=>isSameDay(d.updated_at,serverToday)||isSameDay(d.created_at,serverToday)||isSameDay(d.last_gift,serverToday)||isSameDay(d.last_gift,today)).map(d=>({donor_name:d.name||"Donor",donation_type:d.donor_type||"Donation",amount:Number(d.amount||0),in_kind_description:d.contribution||""}));
const statRow=(title,meta,actionHtml="")=>'<div class="simple-row-card"><div class="simple-row-main"><div class="simple-row-title">'+esc(title)+'</div><div class="simple-row-meta">'+meta+'</div></div>'+(actionHtml?'<div class="simple-row-actions">'+actionHtml+'</div>':'')+'</div>';
const launchVisit=()=>{closeModal();if(window.HarborlightSmart?.openSmartIntakeFlow){window.HarborlightSmart.openSmartIntakeFlow()}else{openNewVisitModal()}};
const launchDonation=()=>{closeModal();if(window.HarborlightSmart?.openSmartDonationFlow){window.HarborlightSmart.openSmartDonationFlow()}else{openReceiveDonationModal(i,donors)}};

if(statKey==="households"){
const listHtml=servedToday.length
?servedToday.map(x=>statRow(x.name,"Family of <strong>"+(x.household||1)+"</strong> · "+esc(x.need||"Food box"))).join("")
:'<p class="muted">No households checked in yet today.</p>';
openModal("Households Served Today",'<div class="card" style="margin-bottom:14px"><div class="label">Unique households today</div><div class="metric">'+householdsToday+'</div></div><div class="simple-card-list" style="margin-bottom:16px">'+listHtml+'</div><div class="actions"><button type="button" id="stat-new-visit">+ Check In a Family</button><button type="button" class="secondary" data-close-modal>Close</button></div>',()=>{
if($("#stat-new-visit"))$("#stat-new-visit").onclick=launchVisit;
});
}else if(statKey==="individuals"){
const listHtml=servedToday.length
?servedToday.map(x=>statRow(x.name,"<strong>"+(x.household||1)+"</strong> "+(Number(x.household||1)===1?"person":"people")+" in household")).join("")
:'<p class="muted">No individuals recorded yet today.</p>';
openModal("Individuals Served Today",'<div class="card" style="margin-bottom:14px"><div class="label">Total people served today</div><div class="metric">'+individualsToday+'</div></div><div class="simple-card-list" style="margin-bottom:16px">'+listHtml+'</div><div class="actions"><button type="button" id="stat-new-visit">+ Check In a Family</button><button type="button" class="secondary" data-close-modal>Close</button></div>',()=>{
if($("#stat-new-visit"))$("#stat-new-visit").onclick=launchVisit;
});
}else if(statKey==="distributions"){
const listHtml=servedToday.length
?servedToday.map(x=>statRow(x.name,esc(x.need||"Food package")+" · Family of "+(x.household||1))).join("")
:'<p class="muted">No food packages completed yet today.</p>';
openModal("Distributions Completed Today",'<div class="card" style="margin-bottom:14px"><div class="label">Completed food packages</div><div class="metric">'+distributionsToday+'</div></div><div class="simple-card-list" style="margin-bottom:16px">'+listHtml+'</div><div class="actions"><button type="button" id="stat-new-visit">+ Record Distribution</button><button type="button" class="secondary" data-close-modal>Close</button></div>',()=>{
if($("#stat-new-visit"))$("#stat-new-visit").onclick=launchVisit;
});
}else if(statKey==="pending"){
const listHtml=pendingList.length
?pendingList.slice(0,25).map(x=>statRow(x.name,"Family of <strong>"+(x.household||1)+"</strong> · "+esc(x.need||"Food request")+(x.urgency==="Urgent"?" · <strong>Urgent</strong>":""),'<button type="button" data-quick-fulfill="'+x.id+'">Mark Fulfilled</button>')).join("")
:'<p class="muted">No pending requests right now — all caught up!</p>';
openModal("Pending Requests ("+pendingList.length+")",'<div class="simple-card-list" style="margin-bottom:16px;max-height:55vh;overflow:auto">'+listHtml+'</div><div class="actions"><button type="button" id="stat-new-visit">+ Intake</button><button type="button" class="secondary" data-close-modal>Close</button></div>',()=>{
if($("#stat-new-visit"))$("#stat-new-visit").onclick=launchVisit;
$("#modal-content").querySelectorAll("[data-quick-fulfill]").forEach(btn=>btn.onclick=async()=>{
const targetReq=pendingList.find(x=>String(x.id)===String(btn.dataset.quickFulfill));
btn.disabled=true;btn.textContent="Saving…";
try{
const qty=Number(targetReq?.household||1)>=4?2:1;
await api("/st-josephs/give-bags",{method:"POST",body:JSON.stringify({request_id:Number(btn.dataset.quickFulfill),household_name:targetReq?.name||"Neighbor",household_size:Number(targetReq?.household||1),bag_quantity:qty})});
toast("Marked fulfilled & gave "+qty+" bag"+(qty===1?"":"s"));
closeModal();
render();
}
catch(err){btn.disabled=false;btn.textContent="Mark Fulfilled";toast(err.message)}
});
});
}else if(statKey==="donations"){
const listHtml=todayDonations.length
?todayDonations.map(d=>{
const desc=d.in_kind_description?esc(d.in_kind_description):"";
const amtStr=Number(d.amount||0)>0?"$"+Number(d.amount).toLocaleString():"";
const metaParts=[esc(d.donation_type||"Donation"),amtStr,desc].filter(Boolean).join(" · ");
return statRow(d.donor_name||d.name||"Donor",metaParts||"Recorded donation");
}).join("")
:(donationsToday>0?'<p class="muted">'+donationsToday+' '+(donationsToday===1?'donation':'donations')+' logged today.</p>':'<p class="muted">No donations logged yet today.</p>');
openModal("Donations Recorded Today",'<div class="card" style="margin-bottom:14px"><div class="label">Logged donations today</div><div class="metric">'+donationsToday+'</div><div class="muted" style="margin-top:4px">'+(donationsToday>0?(donationsToday+' '+(donationsToday===1?'donation':'donations')+' logged today'):'No donations logged yet today')+'</div></div><div class="simple-card-list" style="margin-bottom:16px;max-height:52vh;overflow:auto">'+listHtml+'</div><div class="actions"><button type="button" id="stat-new-donation">+ Record Donation</button><button type="button" class="secondary" data-close-modal>Close</button></div>',()=>{
if($("#stat-new-donation"))$("#stat-new-donation").onclick=launchDonation;
});
}
};
content.querySelectorAll("[data-stat-card]").forEach(btn=>{btn.onclick=()=>openStatModal(btn.dataset.statCard)});

const chatInput=$("#home-chat-input"),chatLog=$("#home-chat-log"),chatForm=$("#home-chat-form");
if(chatForm&&chatInput)attachVoiceInput($("#home-chat-voice"),chatInput,$("#home-chat-voice-status"));
content.querySelectorAll(".home-chat-chip").forEach(ch=>ch.onclick=()=>{chatInput.value=ch.dataset.prompt;chatForm.requestSubmit()});

async function runHomeChatEdit(text){
const box=document.createElement("div");
box.className="ui-state state-loading";
box.textContent="Preparing your update preview…";
chatLog.appendChild(box);
try{
const draft=await api("/assistant/nl-draft",{method:"POST",body:JSON.stringify({instruction:text,source:"text"})});
const warnHtml=(draft.warnings||[]).length?'<div style="margin:8px 0;color:#92400e"><strong>Note:</strong> '+draft.warnings.map(w=>esc(w)).join(" · ")+'</div>':"";
box.className="nl-preview-box";
box.innerHTML='<div style="font-weight:700;margin-bottom:6px;color:#153c32">Ready to save: '+esc(draft.summary)+'</div>'+warnHtml+
'<div class="actions" style="margin-top:10px"><button type="button" class="home-nl-confirm">Confirm &amp; Save</button><button type="button" class="secondary home-nl-cancel">Cancel</button></div>'+
'<div class="muted home-nl-state" style="margin-top:6px;font-size:13px"></div>';
const idemKey=makeIdempotencyKey("homechat");
box.querySelector(".home-nl-confirm").onclick=async ev=>{
const b=ev.currentTarget,st=box.querySelector(".home-nl-state");
b.disabled=true;st.textContent="Saving to Harborlight…";
try{
await api("/assistant/nl-confirm",{method:"POST",idempotencyKey:idemKey,body:JSON.stringify({draft_token:draft.draft_token,confirmed:true,idempotency_key:idemKey})});
box.className="ui-state state-success";
box.innerHTML='<strong>Saved!</strong> '+esc(draft.summary);
toast("Update saved");
setTimeout(()=>render(),900);
}catch(err){b.disabled=false;st.textContent="Could not save: "+err.message;toast(err.message)}
};
box.querySelector(".home-nl-cancel").onclick=async()=>{
await api("/assistant/nl-cancel",{method:"POST",body:JSON.stringify({draft_token:draft.draft_token})}).catch(()=>{});
box.className="ui-state state-empty";
box.textContent="Cancelled — no changes were made.";
};
}catch(err){
box.className="ui-state state-error";
box.textContent=err.message;
}
}

if(chatForm)chatForm.onsubmit=async e=>{
e.preventDefault();
const text=chatInput.value.trim();
if(!text)return;
chatInput.value="";
const userMsg=document.createElement("div");
userMsg.style.cssText="align-self:flex-end;background:#e8f1ee;color:#132522;padding:10px 14px;border-radius:12px;max-width:85%;font-weight:500";
userMsg.textContent=text;
chatLog.appendChild(userMsg);

const isAction=/^(?:(?:please|can you|could you|we|i)\s+)?(add|create|record|received|receive|got|donated|donate|log|register|new household|restock|update|put|enter|remove|subtract|deduct|take|reduce|adjust|set|give|gave|distribute|delete|mark|assign|schedule|spent|bought|purchased|prepared|packed|assembled)\b/i.test(text)&&!text.endsWith("?");
if($("#home-chat-voice-status"))$("#home-chat-voice-status").textContent="";
if(isAction){
await runHomeChatEdit(text);
return;
}
const replyBox=document.createElement("div");
replyBox.className="ui-state state-loading";
replyBox.textContent="Checking live pantry records…";
chatLog.appendChild(replyBox);
try{
const res=await api("/assistant",{method:"POST",body:JSON.stringify({question:text})});
replyBox.className="ui-state state-success";
replyBox.innerHTML='<div style="white-space:pre-wrap;line-height:1.5">'+esc(res.answer)+'</div>'+
'<div class="muted" style="font-size:12.5px;margin-top:8px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap"><span>Source: '+esc(res.source)+'</span><button type="button" class="secondary home-try-edit" style="min-height:30px;padding:2px 10px;font-size:12px">Make this an update instead</button></div>';
replyBox.querySelector(".home-try-edit").onclick=()=>runHomeChatEdit(text);
}catch(err){
replyBox.className="ui-state state-error";
replyBox.textContent="Could not answer right now: "+err.message;
}
};
content.querySelectorAll("[data-attn-dismiss]").forEach(btn=>btn.onclick=async()=>{try{await api("/attention-queue/"+encodeURIComponent(btn.dataset.attnDismiss)+"/dismiss",{method:"POST",body:JSON.stringify({action:"dismissed",reason:"Dismissed from Home"})});toast("Item dismissed");render()}catch(err){toast(err.message)}});
const showDis=$("#show-dismissed-attn");
if(showDis)showDis.onclick=async()=>{
const allAttn=await api("/attention-queue?include_dismissed=true",{noCache:true});
const hidden=(allAttn.items||[]).filter(x=>x.dismissed);
openModal("Dismissed & Snoozed Attention Items",
hidden.length?'<ul class="attention-list">'+hidden.map(x=>'<li class="attention-item"><div><strong>'+esc(x.title)+'</strong><div class="muted">'+esc(x.explanation)+(x.snoozed_until?' · Snoozed until '+esc(x.snoozed_until):'')+'</div></div><button type="button" class="secondary" data-restore-attn="'+esc(x.item_key)+'">Restore</button></li>').join("")+'</ul>':'<p class="muted">No dismissed items.</p>',()=>{
$("#modal-content").querySelectorAll("[data-restore-attn]").forEach(b=>b.onclick=async()=>{try{await api("/attention-queue/"+encodeURIComponent(b.dataset.restoreAttn)+"/restore",{method:"POST",body:"{}"});toast("Attention item restored");closeModal();render()}catch(err){toast(err.message)}});
});
};
}

if(view==="households"){
const r=await api("/requests",{noCache:true});
const isAdmin=currentUserRole==="admin";
const intlOn=isInternationalMode();
const expressOn=isExpressCheckinEnabled();
const waitingList=r.filter(x=>!x.checked_in_today);
const checkedInList=r.filter(x=>Boolean(x.checked_in_today));
const bagsGivenToday=checkedInList.reduce((total,x)=>total+Math.max(0,Number(x.bags_given_today)||0),0);

const renderHouseholdCard=(x,isDone)=>{
const last=String(x.updated_at||x.created_at||"").slice(0,10)||"—";
const searchKey=isAdmin?(x.ref+" "+x.name+" "+x.need+" "+(x.phone||"")):(x.ref+" "+x.name+" "+x.need);
const phoneMeta=(isAdmin&&x.phone)?' · '+esc(x.phone):'';
const bagsToday=Math.max(1,Number(x.bags_given_today||1));
const usualBags=Math.max(1,Number(x.household||1));
const bagWord=bagsToday===1?"bag":"bags";
const doneBadge=isDone?'<span style="display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border-radius:999px;background:#e6f4ec;color:#065f46;border:1px solid #9ad3b5;font-size:13px;font-weight:700">&#10003; Checked in &middot; '+bagsToday+' '+bagWord+'</span>':'';
const adminActions=isAdmin?((intlOn?'<button type="button" class="secondary" data-qr-card="'+x.id+'">QR Card</button>':'')+'<button type="button" class="secondary" data-edit-hh="'+x.id+'">Edit</button><button type="button" class="secondary" data-open-workflow="'+x.id+'">Details</button>'):'';
const giveBtn=isDone
?'<button type="button" class="secondary" data-quick-give="'+x.id+'">+ Give More Bags</button><button type="button" class="secondary" data-void-dist="'+x.id+'" data-void-name="'+esc(x.name)+'">Undo</button>'
:(expressOn?'<button type="button" data-express-give="'+x.id+'">1-Tap Check In ('+usualBags+' '+(usualBags===1?'bag':'bags')+')</button>':'<button type="button" data-quick-give="'+x.id+'">Check In / Give Bags</button>');
return '<div class="simple-row-card'+(isDone?' is-checked-in':'')+'" data-req-row="'+esc(searchKey.toLowerCase())+'"'+(isDone?' style="background:#f6faf8;border-color:#c6dfd1;opacity:0.94"':'')+'>'+
'<div class="simple-row-main">'+
'<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap"><div class="simple-row-title">'+esc(x.name)+'</div>'+doneBadge+'</div>'+
'<div class="simple-row-meta">Family of <strong>'+x.household+'</strong>'+(isDone?' · Received <strong>'+bagsToday+' household '+bagWord+'</strong> today':' · Last visit '+esc(last))+phoneMeta+'</div>'+
'</div>'+
'<div class="simple-row-actions">'+
giveBtn+adminActions+
'</div>'+
'</div>';
};

const waitingCards=waitingList.map(x=>renderHouseholdCard(x,false)).join("")||(checkedInList.length?'<div class="ui-state state-success">All households on the list have been checked in today!</div>':'<div class="ui-state state-empty">No households yet. Tap <strong>+ Add New Neighbor</strong> to add and check in a family.</div>');
const checkedInSection=checkedInList.length
?'<div id="hh-checked-in-section" style="margin-top:24px;padding-top:18px;border-top:2px dashed #c2d4cb">'+
'<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;gap:8px;flex-wrap:wrap">'+
'<h3 style="margin:0;font-size:17px;color:#065f46">&#10003; Checked In Today ('+checkedInList.length+')</h3>'+
'<span class="muted" style="font-size:13.5px">Already served today — moved to the bottom automatically</span>'+
'</div>'+
'<div class="simple-card-list">'+checkedInList.map(x=>renderHouseholdCard(x,true)).join("")+'</div>'+
'</div>':'';

const privacyNotice=isAdmin?'':'<div class="privacy-shield-banner" role="note"><strong>Privacy Protected:</strong> Recipient phone numbers and home addresses are restricted to Admin only.</div>';
if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML=subpageBackBar("Unserved neighbors appear at the top. Checked-in households move to the bottom with bag counts.")+
'<div class="simple-page-head"><div class="simple-page-head-left"><h2 class="simple-page-title">Households &amp; Intake</h2></div><div class="simple-row-actions"><button type="button" class="'+(expressOn?'':'secondary')+'" id="express-checkin-toggle" aria-pressed="'+(expressOn?'true':'false')+'">'+(expressOn?'Express 1-Tap: ON':'Express 1-Tap: OFF')+'</button>'+(intlOn?'<button type="button" class="secondary" id="scan-qr-card-btn">Scan Pantry Card</button>':'')+'<button type="button" id="add">+ Add New Neighbor</button></div></div>'+
privacyNotice+
'<div class="graphite-overview intake-overview" aria-label="Today’s intake totals"><div><strong>'+checkedInList.length+'</strong><span>Households served today</span></div><div><strong>'+bagsGivenToday+'</strong><span>Bags given today</span></div></div>'+
'<div class="intake-search" style="position:relative"><label for="reqSearch">Find a neighbor</label><div class="intake-search-field"><svg viewBox="0 0 24 24" width="23" height="23" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true"><circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 5 5"/></svg><input id="reqSearch" class="search-input-lg" type="search" placeholder="'+(isAdmin?'Search by name or phone…':'Search by neighbor name…')+'" autocomplete="off" aria-autocomplete="list" aria-controls="reqSearchSuggest"></div><div id="reqSearchSuggest" class="hl-suggest-box" role="listbox" aria-label="Recommended households" hidden></div></div>'+
'<div id="reqSearchEmpty" class="ui-state state-empty" hidden style="margin-bottom:14px">No neighbors match your search. <button type="button" class="secondary" id="reqSearchClear" style="margin-left:8px">Clear search</button></div>'+
'<div class="simple-card-list">'+waitingCards+'</div>'+checkedInSection;
bindLargeTextToggles(content);
if($("#scan-qr-card-btn"))$("#scan-qr-card-btn").onclick=()=>{
openModal("Lookup Household Pantry Card",
'<p class="muted" style="margin-top:0">Enter a privacy-safe Pantry Card code (<code>HLQ-…</code>). No phone numbers or addresses are stored on the card.</p>'+
'<form id="qr-lookup-form" class="fields"><label class="wide">Pantry Card Code<input id="qr-token-input" name="qr_token" required placeholder="e.g., HLQ-1A2B3C4D" autocomplete="off"></label><div class="wide actions"><button type="submit">Find Family</button><button type="button" class="secondary" data-close-modal>Cancel</button></div></form><div id="qr-lookup-err" class="auth-error" role="alert"></div>',()=>{
$("#qr-lookup-form").onsubmit=async ev=>{
ev.preventDefault();
const tok=new FormData(ev.target).get("qr_token");
try{
const found=await api("/requests/by-qr/"+encodeURIComponent(String(tok).trim()));
closeModal();
openQuickGiveFoodModal(found);
}catch(err){$("#qr-lookup-err").textContent=err.message}
};
});
};
content.querySelectorAll("[data-qr-card]").forEach(b=>b.onclick=async()=>{
try{
const card=await api("/requests/"+b.dataset.qrCard+"/pantry-card");
openModal("Digital Pantry Card — "+card.household_name,
'<div style="border:2px solid var(--pine,#153c32);border-radius:16px;padding:20px;text-align:center;background:#fff">'+
'<div style="font-size:13px;font-weight:800;color:var(--pine,#153c32);text-transform:uppercase;letter-spacing:.06em">'+esc(card.pantry_name)+'</div>'+
'<h3 style="margin:8px 0 4px;font-size:22px">'+esc(card.household_name)+'</h3>'+
'<p class="muted" style="margin:0 0 14px">Household of '+card.household_size+'</p>'+
'<div style="display:inline-block;padding:14px 22px;border-radius:12px;background:#f4f7f5;border:1px dashed var(--pine,#153c32);font-family:monospace;font-size:22px;font-weight:800;letter-spacing:.08em">'+esc(card.qr_token)+'</div>'+
'<p class="muted" style="font-size:12px;margin:12px 0 0">Privacy-safe card · Contains zero phone numbers or addresses</p>'+
'</div><div class="actions" style="margin-top:14px"><button type="button" id="print-qr-card-btn">Print Card</button><button type="button" class="secondary" data-close-modal>Close</button></div>',()=>{
$("#print-qr-card-btn").onclick=()=>window.print();
});
}catch(err){toast(err.message)}
});
if($("#express-checkin-toggle"))$("#express-checkin-toggle").onclick=()=>{setExpressCheckinEnabled(!isExpressCheckinEnabled());toast(isExpressCheckinEnabled()?"Express 1-Tap Check-In ON — 1 click gives usual bags with 6s Undo.":"Express 1-Tap Check-In OFF");render()};
if($("#add"))$("#add").onclick=()=>{if(window.HarborlightSmart?.openSmartNewNeighborFlow){window.HarborlightSmart.openSmartNewNeighborFlow()}else{openIntakeForm()}};
const suggestBox=$("#reqSearchSuggest");
let suggestMatches=[],suggestIdx=0;
function highlightMatch(text,q){
const raw=String(text||""),low=raw.toLowerCase(),qi=low.indexOf(q);
if(qi<0||!q)return esc(raw);
return esc(raw.slice(0,qi))+'<mark class="hl-suggest-mark">'+esc(raw.slice(qi,qi+q.length))+'</mark>'+esc(raw.slice(qi+q.length));
}
function triggerSmartHouseholdAction(hh){
if(!hh)return;
if(suggestBox)suggestBox.hidden=true;
if(!hh.checked_in_today&&isExpressCheckinEnabled()){
const b=content.querySelector('[data-express-give="'+hh.id+'"]');
if(b){b.click();return}
}
openQuickGiveFoodModal(hh);
}
function renderSmartSuggestions(q){
if(!suggestBox)return;
if(!q){suggestMatches=[];suggestIdx=0;suggestBox.hidden=true;suggestBox.innerHTML="";return}
const scored=[];
for(const x of r){
const nameLow=String(x.name||"").toLowerCase();
const words=nameLow.split(/\s+/).filter(Boolean);
const phoneLow=isAdmin?String(x.phone||"").toLowerCase():"";
const refLow=String(x.ref||"").toLowerCase();
let score=0;
if(nameLow.startsWith(q))score=100;
else if(words.some(w=>w.startsWith(q)))score=85;
else if(nameLow.includes(q))score=60;
else if(phoneLow.includes(q)||refLow.includes(q))score=45;
if(score>0){
if(!x.checked_in_today)score+=10;
scored.push({x,score});
}
}
scored.sort((a,b)=>b.score-a.score||String(a.x.name||"").localeCompare(String(b.x.name||"")));
suggestMatches=scored.slice(0,6).map(s=>s.x);
suggestIdx=0;
if(!suggestMatches.length){suggestBox.hidden=true;suggestBox.innerHTML="";return}
const header='<div class="hl-suggest-head">Recommended Matches ('+suggestMatches.length+') &mdash; Click or press Enter</div>';
const rowsHtml=suggestMatches.map((x,idx)=>{
const isDone=Boolean(x.checked_in_today);
const usualBags=Math.max(1,Number(x.household||1));
const actTxt=isDone?'+ Give More':(expressOn?'1-Tap ('+usualBags+' '+(usualBags===1?'bag':'bags')+')':'Check In');
const badge=isDone?'<span class="hl-suggest-meta is-done">&#10003; Checked in</span>':'<span class="hl-suggest-meta">Family of '+Number(x.household||1)+'</span>';
return '<button type="button" role="option" class="hl-suggest-row" data-suggest-idx="'+idx+'" aria-selected="'+(idx===0?'true':'false')+'"><span class="hl-suggest-main"><span class="hl-suggest-name">'+highlightMatch(x.name,q)+'</span>'+badge+'</span><span class="hl-suggest-pill'+(isDone?' is-done':'')+'">'+actTxt+'</span></button>';
}).join("");
suggestBox.innerHTML=header+rowsHtml;
suggestBox.hidden=false;
suggestBox.querySelectorAll("[data-suggest-idx]").forEach(btn=>{
btn.onmouseenter=()=>{suggestIdx=Number(btn.dataset.suggestIdx);updateSuggestHighlight()};
btn.onclick=()=>{
const hh=suggestMatches[Number(btn.dataset.suggestIdx)];
triggerSmartHouseholdAction(hh);
};
});
}
function updateSuggestHighlight(){
if(!suggestBox)return;
suggestBox.querySelectorAll("[data-suggest-idx]").forEach((el,i)=>{
el.setAttribute("aria-selected",i===suggestIdx?"true":"false");
});
}
document.addEventListener("click",ev=>{
if(!suggestBox||suggestBox.hidden)return;
if(!ev.target.closest(".intake-search"))suggestBox.hidden=true;
},{passive:true});
if($("#reqSearch"))$("#reqSearch").oninput=e=>{const q=e.target.value.trim().toLowerCase();let visible=0;content.querySelectorAll("[data-req-row]").forEach(el=>{const show=!q||el.dataset.reqRow.includes(q);el.style.display=show?"":"none";if(show)visible++});const emptyEl=$("#reqSearchEmpty");if(emptyEl)emptyEl.hidden=!q||visible>0;renderSmartSuggestions(q)};
if($("#reqSearch"))$("#reqSearch").onkeydown=e=>{
if(e.key==="Escape"&&suggestBox){suggestBox.hidden=true;return}
if(e.key==="ArrowDown"&&suggestMatches.length){e.preventDefault();suggestIdx=(suggestIdx+1)%suggestMatches.length;updateSuggestHighlight();return}
if(e.key==="ArrowUp"&&suggestMatches.length){e.preventDefault();suggestIdx=(suggestIdx-1+suggestMatches.length)%suggestMatches.length;updateSuggestHighlight();return}
if(e.key==="Enter"){
if(suggestMatches.length&&suggestBox&&!suggestBox.hidden){e.preventDefault();triggerSmartHouseholdAction(suggestMatches[suggestIdx]||suggestMatches[0]);return}
const visibleBtns=Array.from(content.querySelectorAll("[data-req-row]:not(.is-checked-in)")).filter(el=>el.style.display!=="none").map(el=>el.querySelector("[data-express-give],[data-quick-give]")).filter(Boolean);
if(visibleBtns.length===1){e.preventDefault();visibleBtns[0].click()}
}
};
if($("#reqSearchClear"))$("#reqSearchClear").onclick=()=>{const inp=$("#reqSearch");if(inp){inp.value="";inp.dispatchEvent(new Event("input"));inp.focus()}};
if(_refocusReqSearchAfterRender){_refocusReqSearchAfterRender=false;const inp=$("#reqSearch");if(inp){inp.value="";inp.focus()}}
content.querySelectorAll("[data-quick-give]").forEach(b=>b.onclick=()=>{const found=r.find(x=>String(x.id)===String(b.dataset.quickGive));if(found)openQuickGiveFoodModal(found)});
content.querySelectorAll("[data-express-give]").forEach(b=>b.onclick=async()=>{
const found=r.find(x=>String(x.id)===String(b.dataset.expressGive));
if(!found)return;
const usualBags=Math.max(1,Number(found.household||1));
b.disabled=true;
try{
await api("/st-josephs/give-bags",{method:"POST",body:JSON.stringify({request_id:Number(found.id),household_name:found.name,household_size:Number(found.household||1),bag_quantity:usualBags,representative_name:""})});
_refocusReqSearchAfterRender=true;
apiCache.clear();
await render();
toast("Checked in "+found.name+" ("+usualBags+" "+(usualBags===1?"bag":"bags")+")",{duration:6000,undoLabel:"Undo",onUndo:async()=>{await api("/requests/"+found.id+"/void-distribution",{method:"POST",body:"{}"});apiCache.clear();await render();toast("Undid check-in for "+found.name)}});
}catch(err){b.disabled=false;toast(err.message)}
});
content.querySelectorAll("[data-void-dist]").forEach(b=>b.onclick=async()=>{
if(!(await hlConfirm("Undo Distribution","Undo today's last distribution for "+(b.dataset.voidName||"this household")+" and restore inventory?","Undo Distribution",true)))return;
b.disabled=true;
try{await api("/requests/"+b.dataset.voidDist+"/void-distribution",{method:"POST",body:"{}"});toast("Distribution undone & inventory restored.");apiCache.clear();render()}catch(err){b.disabled=false;toast(err.message)}
});
content.querySelectorAll("[data-edit-hh]").forEach(b=>b.onclick=()=>{
const hh=r.find(x=>String(x.id)===String(b.dataset.editHh));
if(!hh)return;
openModal("Edit Household — "+hh.name,
'<form id="edit-hh-form" class="fields">'+
'<label class="wide">Household name<input name="name" type="text" value="'+esc(hh.name||"")+'" required></label>'+
'<label>People in household<input name="household" type="number" min="1" max="50" value="'+Number(hh.household||1)+'" required></label>'+
'<label>Priority<select name="urgency"><option value="Standard"'+(hh.urgency!=="Urgent"?' selected':'')+'>Standard</option><option value="Urgent"'+(hh.urgency==="Urgent"?' selected':'')+'>Urgent</option></select></label>'+
'<label class="wide">Food need<input name="need" type="text" value="'+esc(hh.need||"Standard Household Bag")+'" required></label>'+
'<label>Phone<input name="phone" type="tel" value="'+esc(hh.phone||"")+'"></label>'+
'<label>Email<input name="email" type="email" value="'+esc(hh.email||"")+'"></label>'+
'<label class="wide">Notes<textarea name="notes" rows="3">'+esc(hh.notes||"")+'</textarea></label>'+
'<div class="wide actions"><button type="submit">Save Changes</button><button type="button" class="secondary" data-close-modal>Cancel</button></div>'+
'</form>',()=>{
$("#edit-hh-form").onsubmit=async ev=>{
ev.preventDefault();
const d=Object.fromEntries(new FormData(ev.target));
try{
await api("/requests/"+hh.id,{method:"PATCH",body:JSON.stringify({name:d.name.trim(),household:Number(d.household||1),urgency:d.urgency,need:d.need.trim(),phone:d.phone||"",email:d.email||"",notes:d.notes||""})});
closeModal();toast("Household updated!");apiCache.clear();render();
}catch(err){toast(err.message)}
};
});
});
}

if(view==="distribution"){
const isDriver=currentUserRole!=="admin"&&currentPantryRole==="delivery_volunteer";
if(isDriver){
const delRes=await api("/st-josephs/deliveries").catch(()=>({deliveries:[]}));
const deliveries=Array.isArray(delRes?.deliveries)?delRes.deliveries:[];
const activeStops=deliveries.filter(d=>d.status!=="delivered"&&d.status!=="returned").length;
const outCount=deliveries.filter(d=>d.status==="out_for_delivery").length;
const doneCount=deliveries.filter(d=>d.status==="delivered").length;
const stopCards=deliveries.map((d,idx)=>{
const addr=d.delivery_address||"No address listed";
const mapsUrl="https://www.google.com/maps/search/?api=1&query="+encodeURIComponent(addr);
let btns='';
if(d.status==="assigned")btns='<button type="button" class="secondary" data-del-status="'+d.id+'" data-next="out_for_delivery">Start Delivery</button>';
if(d.status==="out_for_delivery"||d.status==="assigned")btns+=' <button type="button" data-del-status="'+d.id+'" data-next="delivered">Mark Delivered</button> <button type="button" class="danger" data-del-status="'+d.id+'" data-next="unable_to_deliver">Couldn\'t Deliver</button>';
return '<div class="simple-row-card driver-stop-card"><div class="simple-row-main">'+
'<div class="driver-stop-num">Stop #'+(idx+1)+'</div>'+
'<div class="simple-row-title" style="font-size:1.15rem">'+esc(addr)+'</div>'+
'<div class="simple-row-meta" style="margin-top:6px"><strong>Packages:</strong> '+(d.package_quantity||1)+' &times; '+esc(d.package_type||"Household Bag")+(d.delivery_instructions?' · <strong>Notes:</strong> '+esc(d.delivery_instructions):'')+'</div>'+
'</div><div class="simple-row-actions">'+
pill(String(d.status||"assigned").replace(/_/g," "))+
'<a class="btn secondary" href="'+mapsUrl+'" target="_blank" rel="noopener noreferrer">Open in Maps</a>'+
btns+'</div></div>';
}).join("")||'<div class="ui-state state-empty">You have no scheduled deliveries right now. Check back after the pantry admin assigns your route.</div>';
if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML=subpageBackBar("")+
'<div class="simple-page-head"><div class="simple-page-head-left"><h2 class="simple-page-title">My Scheduled Deliveries</h2></div></div>'+
'<div class="privacy-shield-banner" role="note"><strong>Driver Route View:</strong> Showing only the delivery addresses personally scheduled for you by the pantry admin.</div>'+
'<div class="simple-kpi-strip">'+
'<div class="simple-kpi"><div class="simple-kpi-label">Remaining Stops</div><div class="simple-kpi-num">'+activeStops+'</div></div>'+
'<div class="simple-kpi"><div class="simple-kpi-label">Out for Delivery</div><div class="simple-kpi-num">'+outCount+'</div></div>'+
'<div class="simple-kpi"><div class="simple-kpi-label">Delivered</div><div class="simple-kpi-num">'+doneCount+'</div></div>'+
'</div>'+
'<div class="simple-card-list">'+stopCards+'</div>';
bindLargeTextToggles(content);
content.querySelectorAll("[data-del-status]").forEach(btn=>btn.onclick=async()=>{
const delId=btn.dataset.delStatus,next=btn.dataset.next;
const note=next==="unable_to_deliver"?await hlPrompt("Couldn't Deliver","Short note on why delivery could not be completed:","e.g., No one home, driveway blocked","","Save Status"):"";if(note===null)return;
if(note===null)return;
if(next==="unable_to_deliver"&&!note.trim()){toast("Please enter a reason or cancel.");return;}
btn.disabled=true;
try{
const result=next==="unable_to_deliver"
?await api("/st-josephs/deliveries/"+delId+"/exception",{method:"POST",body:JSON.stringify({reason:note,return_bags_to_stock:true,reopen_request:true})})
:await api("/st-josephs/deliveries/"+delId,{method:"PATCH",body:JSON.stringify({status:next,issue_note:note})});
toast(result?.queued_offline?"Delivery update queued — will sync when signal returns.":(next==="unable_to_deliver"?"Delivery marked unable to deliver & bags returned to stock.":"Delivery updated!"));
render();
}catch(err){btn.disabled=false;toast(err.message)}
});
}else{
const [delRes,pRaw,rRaw]=await Promise.all([
api("/st-josephs/deliveries").catch(()=>({deliveries:[]})),
api("/people").catch(()=>[]),
api("/requests").catch(()=>[])
]);
const deliveries=Array.isArray(delRes?.deliveries)?delRes.deliveries:[];
const people=Array.isArray(pRaw)?pRaw:[];
const reqs=Array.isArray(rRaw)?rRaw:[];
const reqById=new Map(reqs.map(x=>[Number(x.id),x]));
const volunteersOnly=people.filter(x=>x.status==="Active"&&String(x.role||"").toLowerCase()!=="client");
const sortedDrivers=[...volunteersOnly].sort((a,b)=>{
const am=/driver|deliver/i.test(String(a.role||"")+" "+String(a.skills||""))?0:1;
const bm=/driver|deliver/i.test(String(b.role||"")+" "+String(b.skills||""))?0:1;
return am-bm||String(a.name||"").localeCompare(String(b.name||""));
});
const driverStopCounts=new Map();
deliveries.forEach(d=>{
if(d.assigned_volunteer&&d.status!=="waiting_for_assignment"){
driverStopCounts.set(d.assigned_volunteer,(driverStopCounts.get(d.assigned_volunteer)||0)+1);
}
});
const driverNameFor=val=>{
const v=volunteersOnly.find(x=>(x.email&&x.email===val)||x.name===val);
return v?v.name:(val||"Unassigned");
};
const driverOptsHtml='<option value="">Choose a delivery driver…</option>'+sortedDrivers.map(v=>{
const isRec=/driver|deliver/i.test(String(v.role||"")+" "+String(v.skills||""));
const val=v.email||v.name;
const cnt=driverStopCounts.get(val)||0;
return '<option value="'+esc(val)+'">'+(isRec?'★ ':'')+esc(v.name)+(cnt?' ('+cnt+' stops)':'')+'</option>';
}).join("");
const topQuickDrivers=sortedDrivers.slice(0,3);
const waitingList=deliveries.filter(d=>!d.assigned_volunteer||d.status==="waiting_for_assignment");
const waitingCount=waitingList.length;
const outCount=deliveries.filter(d=>d.status==="out_for_delivery").length;
const doneCount=deliveries.filter(d=>d.status==="delivered").length;
const resettableCount=deliveries.filter(d=>d.status==="delivered"||d.status==="unable_to_deliver").length;

// Deduplicate driver filter tabs by resolved display name (prevents separate tabs for email vs name).
const driverTabsByName=new Map();
for(const d of deliveries){
if(!d.assigned_volunteer||d.status==="waiting_for_assignment")continue;
const label=driverNameFor(d.assigned_volunteer);
const key=label.toLowerCase();
const cur=driverTabsByName.get(key)||{key,label,count:0};
cur.count+=1;
driverTabsByName.set(key,cur);
}

const activeDriverFilter=activeTabs.distFilter||"all";
const filterPillsHtml='<div style="display:flex;gap:8px;flex-wrap:wrap;margin:0 0 14px">'+
'<button type="button" class="'+(activeDriverFilter==="all"?'':'secondary')+'" data-dist-filter="all" style="min-height:40px;padding:6px 14px">All ('+deliveries.length+')</button>'+
'<button type="button" class="'+(activeDriverFilter==="unassigned"?'':'secondary')+'" data-dist-filter="unassigned" style="min-height:40px;padding:6px 14px">Unassigned ('+waitingCount+')</button>'+
Array.from(driverTabsByName.values()).map(t=>'<button type="button" class="'+(activeDriverFilter===t.key?'':'secondary')+'" data-dist-filter="'+esc(t.key)+'" style="min-height:40px;padding:6px 14px">'+esc(t.label)+' ('+t.count+')</button>').join("")+
'</div>';

const quickAssignBar=waitingCount>0&&sortedDrivers.length>0
?'<section class="panel" style="padding:14px 16px;margin-bottom:16px;background:#f4f8f6;border:1.5px solid #b9cfc4">'+
'<div style="font-weight:700;margin-bottom:8px;color:#123529">Quick Batch Assign ('+waitingCount+' waiting for driver)</div>'+
'<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">'+
'<select id="dist-batch-driver" aria-label="Choose driver for batch assignment" style="flex:1;min-width:190px;min-height:44px">'+driverOptsHtml+'</select>'+
'<button type="button" id="dist-assign-all-btn" style="min-height:44px">Assign All Unassigned ('+waitingCount+')</button>'+
'<button type="button" class="secondary" id="dist-assign-selected-btn" style="min-height:44px">Assign Selected</button>'+
'</div>'+
'</section>':'';

const visibleDeliveries=deliveries.filter(d=>{
if(activeDriverFilter==="all")return true;
if(activeDriverFilter==="unassigned")return !d.assigned_volunteer||d.status==="waiting_for_assignment";
return d.assigned_volunteer&&d.status!=="waiting_for_assignment"&&driverNameFor(d.assigned_volunteer).toLowerCase()===activeDriverFilter;
});

const delCards=visibleDeliveries.map(d=>{
const hh=reqById.get(Number(d.household_id||d.request_id||0))||null;
const recipientName=d.household_name||d.recipient_name||(hh?hh.name:"")||"Household Delivery";
const phone=d.phone||d.recipient_phone||(hh?hh.phone:"")||"";
const phoneHtml=phone?'<a href="tel:'+esc(phone)+'" style="font-weight:700;color:var(--pine)">'+esc(phone)+'</a>':'<span class="muted">No phone on file</span>';
const volObj=volunteersOnly.find(v=>v.email===d.assigned_volunteer||v.name===d.assigned_volunteer);
const driverLabel=volObj?(volObj.name+(volObj.phone?' · '+volObj.phone:'')):(d.assigned_volunteer||"Not assigned yet");
const isUnassigned=!d.assigned_volunteer||d.status==="waiting_for_assignment";
let btns='';
if(isUnassigned){
const chips=topQuickDrivers.map(v=>{
const val=v.email||v.name;
const firstName=String(v.name||"Driver").split(" ")[0];
return '<button type="button" data-quick-assign-del="'+d.id+'" data-quick-driver="'+esc(val)+'" style="min-height:42px;padding:6px 14px">Assign '+esc(firstName)+'</button>';
}).join("");
const moreDrop=sortedDrivers.length>3?'<select class="del-driver-select" data-del-driver-for="'+d.id+'" aria-label="Choose a delivery driver">'+driverOptsHtml+'</select>':'';
btns=chips+moreDrop;
}else{
if(d.status!=="delivered")btns+='<button type="button" class="secondary" data-change-driver-del="'+d.id+'">Change Driver</button>';
if(d.status==="out_for_delivery"||d.status==="assigned")btns+=' <button type="button" class="danger" data-del-status="'+d.id+'" data-next="unable_to_deliver">Couldn\'t Deliver</button>';
if(d.status==="assigned")btns+=' <button type="button" class="secondary" data-del-status="'+d.id+'" data-next="out_for_delivery">Out for Delivery</button>';
if(d.status==="out_for_delivery"||d.status==="assigned")btns+=' <button type="button" data-del-status="'+d.id+'" data-next="delivered">Delivered</button>';
if(d.status==="delivered"||d.status==="unable_to_deliver"){
btns+=' <button type="button" class="secondary" data-reset-del="'+d.id+'">Reset for Next Week</button>';
}
}
const selectBox=isUnassigned?'<label style="display:inline-flex;align-items:center;gap:6px;margin:0 8px 0 0;cursor:pointer"><input type="checkbox" class="dist-select-cb" aria-label="Select delivery stop for '+esc(recipientName)+'" value="'+d.id+'" style="width:20px;height:20px;min-height:20px"></label>':'';
return '<div class="simple-row-card del-stop-card"><div class="simple-row-main">'+
'<div class="del-stop-header"><div style="display:flex;align-items:center">'+selectBox+'<div class="simple-row-title">'+esc(recipientName)+'</div></div><span class="del-stop-status">'+pill(String(d.status||"waiting_for_assignment").replace(/_/g," "))+'</span></div>'+
'<div class="del-stop-meta-grid">'+
'<div class="simple-row-meta"><strong>Address:</strong> '+esc(d.delivery_address||"No address")+' &middot; <strong>Phone:</strong> '+phoneHtml+'</div>'+
'<div class="simple-row-meta"><strong>Packages:</strong> '+(d.package_quantity||1)+' &times; '+esc(d.package_type||"Household Bag")+' &middot; <strong>Driver:</strong> '+esc(driverLabel)+(d.delivery_instructions?' &middot; '+esc(d.delivery_instructions):'')+'</div>'+
'</div>'+
'</div><div class="simple-row-actions del-stop-actions"><div class="del-stop-btns">'+btns+'</div></div></div>';
}).join("")||'<div class="ui-state state-empty">'+(activeDriverFilter==="all"?'No home deliveries scheduled yet. Tap <strong>+ Add Home Delivery</strong> to add one.':'No deliveries match this filter.')+'</div>';

const resetWeekBtn=resettableCount>0?'<button type="button" class="secondary" id="dist-reset-week-btn">Start New Week (Reset '+resettableCount+')</button>':'';
if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML=subpageBackBar("Regular weekly stops automatically reset every Monday, or tap Start New Week anytime.",'<button type="button" id="dist-add-delivery-btn">+ Add Home Delivery</button>'+resetWeekBtn)+
'<div class="simple-page-head"><div class="simple-page-head-left"><h2 class="simple-page-title">Distribution — Home Deliveries</h2></div></div>'+
'<div class="simple-kpi-strip">'+
'<div class="simple-kpi"><div class="simple-kpi-label">Waiting for Driver</div><div class="simple-kpi-num">'+waitingCount+'</div></div>'+
'<div class="simple-kpi"><div class="simple-kpi-label">Out for Delivery</div><div class="simple-kpi-num">'+outCount+'</div></div>'+
'<div class="simple-kpi"><div class="simple-kpi-label">Delivered</div><div class="simple-kpi-num">'+doneCount+'</div></div>'+
'</div>'+
filterPillsHtml+
quickAssignBar+
'<div class="simple-card-list">'+delCards+'</div>';
bindLargeTextToggles(content);
if($("#dist-add-delivery-btn"))$("#dist-add-delivery-btn").onclick=()=>window.HarborlightStJosephsUI?.openDeliveryForm?.();
if($("#dist-reset-week-btn"))$("#dist-reset-week-btn").onclick=async()=>{
try{
const res=await api("/st-josephs/deliveries/reset-week",{method:"POST",body:"{}"});
toast("Reset "+(res?.reset_count||resettableCount)+" regular stop(s) for the new week!");
render();
}catch(err){toast(err.message)}
};
content.querySelectorAll("[data-reset-del]").forEach(btn=>btn.onclick=async()=>{
try{
await api("/st-josephs/deliveries/reset-week",{method:"POST",body:JSON.stringify({delivery_id:Number(btn.dataset.resetDel)})});
toast("Stop reset for next week's route!");
render();
}catch(err){toast(err.message)}
});
content.querySelectorAll("[data-dist-filter]").forEach(btn=>btn.onclick=()=>{
activeTabs.distFilter=btn.dataset.distFilter;
render();
});
const assignBatch=async(ids,driver)=>{
if(!driver){toast("Choose a delivery driver first.");return}
if(!ids.length){toast("No stops selected to assign.");return}
try{
await Promise.all(ids.map(id=>api("/st-josephs/deliveries/"+id,{method:"PATCH",body:JSON.stringify({assigned_volunteer:driver,status:"assigned"})})));
toast("Assigned "+ids.length+" stop"+(ids.length===1?"":"s")+" to "+driverNameFor(driver)+"!");
render();
}catch(err){toast(err.message)}
};
if($("#dist-assign-all-btn"))$("#dist-assign-all-btn").onclick=()=>assignBatch(waitingList.map(x=>x.id),$("#dist-batch-driver")?.value||"");
if($("#dist-assign-selected-btn"))$("#dist-assign-selected-btn").onclick=()=>{
const ids=Array.from(content.querySelectorAll(".dist-select-cb:checked")).map(cb=>cb.value);
assignBatch(ids,$("#dist-batch-driver")?.value||"");
};
content.querySelectorAll("[data-quick-assign-del]").forEach(btn=>btn.onclick=async()=>{
btn.disabled=true;
await assignBatch([btn.dataset.quickAssignDel],btn.dataset.quickDriver);
});
content.querySelectorAll(".del-driver-select").forEach(sel=>sel.onchange=async()=>{
if(!sel.value)return;
await assignBatch([sel.dataset.delDriverFor],sel.value);
});
content.querySelectorAll("[data-change-driver-del]").forEach(btn=>btn.onclick=()=>{
const delId=btn.dataset.changeDriverDel;
openModal("Change Delivery Driver",
'<form id="change-driver-form" class="fields"><label class="wide">Select New Driver<select name="driver" required>'+driverOptsHtml+'</select></label><div class="wide actions"><button type="submit">Update Driver</button><button type="button" class="secondary" data-close-modal>Cancel</button></div></form>',()=>{
$("#change-driver-form").onsubmit=async ev=>{
ev.preventDefault();
const drv=new FormData(ev.target).get("driver");
if(!drv)return;
closeModal();
await assignBatch([delId],String(drv));
};
});
});
content.querySelectorAll("[data-del-status]").forEach(btn=>btn.onclick=async()=>{
const delId=btn.dataset.delStatus,next=btn.dataset.next;
const note=next==="unable_to_deliver"?await hlPrompt("Couldn't Deliver","Short note on why delivery could not be completed:","e.g., No one home, driveway blocked","","Save Status"):"";if(note===null)return;
if(note===null)return;
if(next==="unable_to_deliver"&&!note.trim()){toast("Please enter a reason or cancel.");return;}
btn.disabled=true;
try{
const result=next==="unable_to_deliver"
?await api("/st-josephs/deliveries/"+delId+"/exception",{method:"POST",body:JSON.stringify({reason:note,return_bags_to_stock:true,reopen_request:true})})
:await api("/st-josephs/deliveries/"+delId,{method:"PATCH",body:JSON.stringify({status:next,issue_note:note})});
toast(result?.queued_offline?"Delivery update queued — will sync when signal returns.":(next==="unable_to_deliver"?"Delivery marked unable to deliver & bags returned to stock.":"Delivery updated!"));
render();
}catch(err){btn.disabled=false;toast(err.message)}
});
}
}
if(view==="inventory"){
const canWriteLots=currentUserRole==="admin"||["inventory_staff","intake_staff"].includes(currentPantryRole);
const canReadLots=canWriteLots||["distribution_volunteer","finance_staff"].includes(currentPantryRole);
const [a,donors,intel,lotsRes,needsRes,bagPlansRes]=await Promise.all([
api("/inventory"),
api("/donors"),
api("/inventory/intelligence").catch(()=>({items:[]})),
canReadLots?api("/st-josephs/inventory/lots",{noCache:true}).catch(()=>null):Promise.resolve(null),
api("/st-josephs/needs").catch(()=>({needs:[]})),
api("/st-josephs/rotating-bag-plans").catch(()=>({active_week:1,plans:[]}))
]);
const intelById=new Map((intel.items||[]).map(x=>[x.id,x]));
const lots=Array.isArray(lotsRes?.lots)?lotsRes.lots:[];
const needs=needsRes?.needs||[];
const bagPlansList=Array.isArray(bagPlansRes?.plans)?bagPlansRes.plans:[];
const activeBagWeek=Number(bagPlansRes?.active_week||1);
const stockBadge=x=>{
const avail=Number(x.available_quantity??x.quantity);
if(avail<=0)return pill("Out of stock");
if(avail<=Number(x.reorder_at||0))return pill("Low stock");
return pill("In stock");
};
const forecastCell=x=>{
const info=intelById.get(x.id);
if(!info)return "—";
const fc=info.forecast||{};
if(fc.available){
return '<span class="estimate-badge" title="'+esc(fc.label)+'">Est. ~'+esc(fc.estimated_days_of_supply)+'d supply</span><div class="muted" style="font-size:.82rem">30d used: '+info.consumed_30d+'</div>';
}
return '<span class="muted" style="font-size:.85rem" title="'+esc(fc.label||"")+'">30d used: '+info.consumed_30d+' · Insufficient history for forecast</span>';
};
const isGeneralBagItem=x=>/^(standard|general)\s+household(\s+food)?\s+bag$/i.test(String(x.name||"").trim());
const generalBagItem=a.find(isGeneralBagItem)||null;
const regularItems=a.filter(x=>!isGeneralBagItem(x));
const bagsReadyCount=generalBagItem?Number(generalBagItem.available_quantity??generalBagItem.quantity??0):0;
const bagsLowThreshold=generalBagItem?Number(generalBagItem.reorder_at??10):10;
const bagsTone=bagsReadyCount<=0?'border:2px solid #dc2626;background:#fef2f2':(bagsReadyCount<=bagsLowThreshold?'border:2px solid #d97706;background:#fffbeb':'border:2px solid #15803d;background:#f0fdf4');
const bagsStatusPill=bagsReadyCount<=0?pill("Out of stock — Build Bags"):(bagsReadyCount<=bagsLowThreshold?pill("Low stock"):pill("Ready to hand out"));
const weekBagStrip=bagPlansList.length?'<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">'+bagPlansList.map(p=>'<span class="pill" style="display:inline-flex;align-items:center;gap:5px;background:'+(p.week_number===activeBagWeek?'#e8f3ec':'#f4f7f5')+';color:#11221d;font-weight:400;font-size:14px;border:1px solid rgba(22,66,54,.15)"><span>Week '+p.week_number+(p.week_number===activeBagWeek?' · Active':'')+':</span><span style="font-weight:600;font-variant-numeric:tabular-nums">'+Number(p.bags_on_hand||0)+'</span></span>').join("")+'</div>':'';
const generalBagsTopCard=
'<section id="inventory-general-bags-card" class="panel" style="padding:18px 20px;margin-bottom:18px;'+bagsTone+'">'+
'<div style="display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap">'+
'<div>'+
'<div style="font-size:16px;font-weight:600;letter-spacing:-.01em;color:#164236;margin-bottom:4px">General Household Bags</div>'+
'<div style="display:flex;align-items:baseline;gap:10px;flex-wrap:wrap"><span id="general-bags-count" style="font-size:28px;font-weight:650;letter-spacing:-.02em;font-variant-numeric:tabular-nums;line-height:1.15;color:#11221d">'+bagsReadyCount+'</span><span style="font-size:15px;font-weight:500;color:#42564f">'+(bagsReadyCount===1?'bag':'bags')+' ready to distribute</span>'+bagsStatusPill+'</div>'+
weekBagStrip+
'<div class="muted" style="font-size:14px;font-weight:400;margin-top:8px">'+(bagsReadyCount<=0?'Build General Household Bags to deduct pantry items and enable household check-ins.':'Building bags deducts each item from inventory; checking in households deducts from this bag count.')+'</div>'+
'</div>'+
'<div class="simple-row-actions"><button type="button" id="inv-bags-top-btn">+ Build General Bags</button>'+(generalBagItem?'<button type="button" class="secondary" data-adjust="'+generalBagItem.id+'">+ / &minus; Adjust</button>':'')+'</div>'+
'</div>'+
'</section>';
const shelfCards=regularItems.map(x=>{
const avail=Number(x.available_quantity??x.quantity);
const minLim=Number(x.reorder_at||0);
const isLow=avail<=minLim;
return '<div class="simple-row-card" data-inv-low="'+(isLow?"1":"0")+'">'+
'<div class="simple-row-main">'+
'<div class="simple-row-title">'+esc(x.name)+'</div>'+
'<div class="simple-row-meta"><strong>'+avail+' '+esc(x.unit)+'</strong> available · Low-stock min: '+minLim+'</div>'+
'</div>'+
'<div class="simple-row-actions">'+stockBadge(x)+'<button type="button" class="secondary" data-adjust="'+x.id+'">+ / &minus; Adjust</button></div>'+
'</div>';
}).join("")||'<div class="ui-state state-empty">No food items in inventory yet.</div>';


const activeLots=lots.filter(l=>l.inspection_status!=="written_off"&&(Number(l.available_quantity||0)>0||["expired","urgent_3d","soon_14d"].includes(l.expiry_state)||["pending","quarantined","recalled","rejected"].includes(l.inspection_status)));
const dateReviewCount=activeLots.filter(l=>["expired","urgent_3d","soon_14d"].includes(l.expiry_state)||["quarantined","recalled"].includes(l.inspection_status)).length;
const lotCards=lotsRes===null?'<p class="ui-state state-error" role="alert">Food dates could not be loaded. Refresh Inventory to try again.</p>':activeLots.map(l=>{
const status=l.inspection_status==="recalled"?"Recalled — Do not give":l.inspection_status==="quarantined"?"Quarantined — Do not give":l.inspection_status==="rejected"?"Rejected — Do not give":l.inspection_status==="pending"?"Inspection pending":l.expiry_state==="expired"?"Expired — Do not give":l.expiry_state==="urgent_3d"?"Date within 3 days":l.expiry_state==="soon_14d"?"Date within 14 days":"Recorded";
const dateLabel=[l.use_by_date?"Use by "+esc(l.use_by_date):"",l.best_by_date?"Best by "+esc(l.best_by_date):""].filter(Boolean).join(" · ")||"No date recorded";
const remove=canWriteLots&&Number(l.available_quantity||0)>0?'<button type="button" class="danger" data-lot-writeoff="'+esc(l.id)+'" data-lot-name="'+esc(l.item_name)+'">Remove lot</button>':'';
return '<div class="simple-row-card" data-inventory-lot="'+esc(l.id)+'"><div class="simple-row-main"><div class="simple-row-title">'+esc(l.item_name)+'</div><div class="simple-row-meta"><strong>'+esc(l.available_quantity)+' '+esc(l.unit)+'</strong> available · '+dateLabel+'</div></div><div class="simple-row-actions">'+pill(status)+remove+'</div></div>';
}).join("")||'<div class="ui-state state-empty">No active food lots recorded.</div>';
const expiryPanel=canReadLots?'<details class="simple-more" id="inventory-expiry"><summary class="hl-disclosure"><span class="hl-disclosure-title">Food dates &amp; expiration'+(lotsRes===null?'':' ('+dateReviewCount+' to review)')+'</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Open</span><span class="hl-disclosure-open">Close</span><span class="hl-disclosure-chevron"></span></span></summary><p class="muted">Review dated food, soonest first. Use-by and best-by dates are shown separately.</p>'+(canWriteLots?'<div class="actions"><button type="button" id="inv-receive-lot-btn">Receive Food with Dates</button></div>':'')+'<div class="simple-card-list">'+lotCards+'</div></details>':'';

const autoLowNeeds=regularItems.filter(x=>Number(x.available_quantity??x.quantity)<=Number(x.reorder_at||0)).map(x=>{
const have=Number(x.available_quantity??x.quantity);
const minLim=Number(x.reorder_at||0);
const needMore=Math.max(1,minLim-have);
return {item_name:x.name,available_quantity:have,target_quantity:minLim,shortage:needMore,unit:x.unit||"units",inventory_id:x.id};
});
const seenNeedNames=new Set(autoLowNeeds.map(n=>String(n.item_name||"").toLowerCase()));
const combinedNeeds=[
...autoLowNeeds,
...needs.filter(n=>!seenNeedNames.has(String(n.item_name||"").toLowerCase()))
];
const needCards=combinedNeeds.map(n=>'<div class="simple-row-card"><div class="simple-row-main"><div class="simple-row-title">'+esc(n.item_name)+'</div><div class="simple-row-meta">Have '+n.available_quantity+(n.unit?' '+esc(n.unit):'')+' · Need <strong>'+n.shortage+' more</strong> (Min limit: '+n.target_quantity+')</div></div>'+(n.inventory_id?'<div class="simple-row-actions"><button type="button" class="secondary" data-adjust="'+n.inventory_id+'">Adjust / Edit Min</button></div>':'')+'</div>').join("")||'<div class="ui-state state-empty">All items are above their minimum stock limits.</div>';

const donorCards=donors.map(x=>'<div class="simple-row-card"><div class="simple-row-main"><div class="simple-row-title">'+esc(x.name)+'</div><div class="simple-row-meta">'+esc(x.donor_type)+' · Last gift: '+esc(x.last_gift||"—")+'</div></div><div class="simple-row-actions"><button type="button" class="secondary" data-donor-ledger="'+x.id+'" data-donor-name="'+esc(x.name)+'">View History</button></div></div>').join("")||'<div class="ui-state state-empty">No donors added yet.</div>';

const lowCount=a.filter(x=>Number(x.available_quantity??x.quantity)<=Number(x.reorder_at||0)).length;
const lowToggleHtml=lowCount>0?'<div class="actions" style="margin:0 0 12px"><button type="button" class="secondary" id="filter-low-toggle" aria-pressed="false">Show Low Stock Only ('+lowCount+')</button></div>':'';
if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML=subpageBackBar("Check available food stock or update quantities in 2 simple steps.")+
'<section class="subpage-shell">'+
'<div class="simple-page-head"><div class="simple-page-head-left"><h2 class="simple-page-title">Inventory &amp; Donations ('+regularItems.length+')</h2></div><div class="simple-row-actions"><button type="button" id="receive-donation-btn">Receive Donation</button><button type="button" class="secondary" id="add">+ Add Item</button></div></div>'+
generalBagsTopCard+
lowToggleHtml+
'<div class="simple-card-list">'+shelfCards+'</div>'+
'</section>'+
expiryPanel+
'<details class="simple-more"><summary class="hl-disclosure"><span class="hl-disclosure-title">Pantry needs ('+combinedNeeds.length+')</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Open</span><span class="hl-disclosure-open">Close</span><span class="hl-disclosure-chevron"></span></span></summary><div class="actions"><button type="button" id="inv-set-need-btn">Add Need Target</button><button type="button" class="secondary" id="inv-print-needs-btn">Print Needs List</button></div><div class="simple-card-list">'+needCards+'</div></details>'+
'<details class="simple-more"><summary class="hl-disclosure"><span class="hl-disclosure-title">Donors &amp; donation history</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Open</span><span class="hl-disclosure-open">Close</span><span class="hl-disclosure-chevron"></span></span></summary><div class="actions"><button type="button" id="add-donor-btn">Add Donor</button></div><div class="simple-card-list">'+donorCards+'</div><div id="donation-ledger-empty" aria-live="polite"></div></details>';
bindLargeTextToggles(content);

const lowToggleBtn=$("#filter-low-toggle");
if(lowToggleBtn)lowToggleBtn.onclick=()=>{
const next=lowToggleBtn.getAttribute("aria-pressed")!=="true";
lowToggleBtn.setAttribute("aria-pressed",next?"true":"false");
lowToggleBtn.textContent=next?"Showing Low Stock Only ("+lowCount+") — Show All":"Show Low Stock Only ("+lowCount+")";
window.HarborlightWorkspace?.filterInventory();
};
$("#add").onclick=()=>{if(window.HarborlightSmart?.openSmartAddItemFlow){window.HarborlightSmart.openSmartAddItemFlow()}else{openForm("Add Food Item",field("name","Food item name")+field("category","Category")+field("quantity","Opening quantity","number")+field("unit","Unit (e.g., boxes, lbs, cans)")+field("reorder_at","Low-stock alert level","number"),d=>api("/inventory",{method:"POST",body:JSON.stringify({...d,quantity:+d.quantity,reorder_at:+d.reorder_at,location:"Pantry"})}))}};
if($("#inv-paste-codes-btn"))$("#inv-paste-codes-btn").onclick=()=>window.HarborlightSmart?.openSmartPasteCodesFlow?.("Stater Bros.");
if($("#inv-bags-btn"))$("#inv-bags-btn").onclick=()=>window.HarborlightStJosephsUI?.openBagsForm?.();
if($("#inv-bags-top-btn"))$("#inv-bags-top-btn").onclick=()=>window.HarborlightStJosephsUI?.openBagsForm?.();
if($("#inv-import-csv"))$("#inv-import-csv").onclick=()=>openCsvImportModal("inventory");
if($("#inv-receive-lot-btn"))$("#inv-receive-lot-btn").onclick=()=>window.HarborlightStJosephsUI?.openReceiveFoodForm?.();
if($("#inv-monthly-order-btn"))$("#inv-monthly-order-btn").onclick=()=>window.HarborlightSmart?.openMonthlyRestockOrderFlow?.();
if($("#inv-print-needs-btn"))$("#inv-print-needs-btn").onclick=()=>window.HarborlightStJosephsUI?.printNeedsList?.(combinedNeeds);
if($("#inv-set-need-btn"))$("#inv-set-need-btn").onclick=()=>openForm("Add Pantry Need Target",field("item_name","Item name")+field("target_quantity","Minimum stock target","number"),d=>api("/st-josephs/needs",{method:"POST",body:JSON.stringify({item_name:d.item_name,target_quantity:Number(d.target_quantity),priority:"medium"})}));
if($("#inv-trace-btn"))$("#inv-trace-btn").onclick=()=>{
openModal("Trace Donation or Lot",'<form id="trace-form" class="fields"><label>Donor or Vendor name<input name="donor" placeholder="e.g., Big Bear Community Market"></label><label>Item name<input name="item" placeholder="e.g., Fresh Milk"></label><div class="wide actions"><button type="submit">Trace</button></div></form><div id="trace-out" style="margin-top:14px"></div>',()=>{
$("#trace-form").onsubmit=async e=>{
e.preventDefault();
const fd=Object.fromEntries(new FormData(e.target));
const res=await api("/st-josephs/inventory/trace?donor="+encodeURIComponent(fd.donor||"")+"&item="+encodeURIComponent(fd.item||""),{noCache:true});
const trs=(res.traces||[]).map(t=>'<tr><td>#'+t.lot_id+' · <strong>'+esc(t.item_name)+'</strong></td><td>'+esc(t.donor_or_vendor)+'</td><td>'+t.received_qty+' recd · '+t.distributed_qty+' dist · '+t.available_qty+' left</td><td>'+esc(t.use_by_date||t.best_by_date||"—")+'</td></tr>').join("")||'<tr><td colspan="4">No matching lots found.</td></tr>';
$("#trace-out").innerHTML=table(["Lot / Item","Donor / Vendor","Trace (Received / Distributed / Left)","Expiry"],trs);
};
});
};
content.querySelectorAll("[data-lot-writeoff]").forEach(btn=>btn.onclick=async()=>{
btn.disabled=true;
const lotName=btn.dataset.lotName||"item";
if(!await hlConfirm("Remove food lot?","Remove "+lotName+" from recorded available lot stock?","Remove lot",true)){btn.disabled=false;return;}
const autoReason=/expired/i.test(lotName)?"Expired — removed from stock":(/quarantin|damaged/i.test(lotName)?"Damaged / quarantined — removed from stock":"Removed from stock");
try{await api("/st-josephs/inventory/lots/"+btn.dataset.lotWriteoff+"/write-off",{method:"POST",body:JSON.stringify({reason:autoReason})});toast("Removed "+lotName+" from stock");render()}catch(err){btn.disabled=false;toast(err.message)}
});
$("#receive-donation-btn").onclick=()=>openReceiveDonationModal(a,donors);
$("#add-donor-btn").onclick=()=>openForm("Add Donor",field("name","Donor name")+field("donor_type","Donor type")+field("email","Email (optional)","email",false,false)+field("phone","Phone (optional)","tel",false,false)+field("contribution","Notes", "text",true,false),d=>api("/donors",{method:"POST",body:JSON.stringify({...d,amount:0,last_gift:todayIso()})}));

async function loadDonorLedger(id,name){
const gifts=await api("/donors/"+id+"/donations");
const rows=gifts.map(g=>'<tr><td>'+esc(g.receipt_ref)+'</td><td>'+esc(g.received_at)+'</td><td>'+esc(g.donation_type)+'</td><td>'+esc(g.in_kind_description||g.amount+" "+g.currency)+'</td><td>'+esc(g.acknowledgement_status)+'</td></tr>').join("")||'<tr><td colspan="5">No donations recorded for this donor yet.</td></tr>';
const ledger=document.getElementById("donation-ledger-empty");
ledger.innerHTML='<h3>Donation History — '+esc(name)+'</h3>'+table(["Receipt Ref","Date","Type","Details","Status"],rows);
}
content.querySelectorAll("[data-donor-ledger]").forEach(button=>button.onclick=()=>loadDonorLedger(button.dataset.donorLedger,button.dataset.donorName||"Donor"));
}

if(view==="volunteers"){
const [pRaw,sRaw]=await Promise.all([api("/people").catch(()=>[]),api("/shifts",{noCache:true}).catch(()=>[])]);
const p=Array.isArray(pRaw)?pRaw:[];
const s=Array.isArray(sRaw)?sRaw:[];
const volunteersOnly=p.filter(x=>x.status==="Active"&&String(x.role||"").toLowerCase()!=="client");

const isoPlusDays=days=>{const d=new Date();d.setDate(d.getDate()+days);return [d.getFullYear(),String(d.getMonth()+1).padStart(2,"0"),String(d.getDate()).padStart(2,"0")].join("-")};
const todayStr=todayIso(),tomorrowStr=isoPlusDays(1);
const fmtShiftDate=iso=>{
if(!iso)return "—";
if(iso===todayStr)return "Today";
if(iso===tomorrowStr)return "Tomorrow";
const parts=String(iso).split("-").map(Number);
if(parts.length===3){const d=new Date(parts[0],parts[1]-1,parts[2]);if(!isNaN(d))return d.toLocaleDateString(undefined,{weekday:"short",month:"short",day:"numeric"})}
return iso;
};
const fmtTime12=hhmm=>{
const m=String(hhmm||"").match(/^(\d{1,2}):(\d{2})/);
if(!m)return hhmm||"—";
let h=Number(m[1]);const min=m[2],ampm=h>=12?"PM":"AM";
h=h%12||12;
return h+":"+min+" "+ampm;
};
function sortRecommendedVols(jobTitle,list){
const rules={
"deliver":/driver|deliver/i,
"distribut":/intake|distribut|bilingual|pantry|bag/i,
"inventory":/warehouse|inventory|stock|bag|scan|safety|expir/i,
"bag":/bag|pack|warehouse|pantry|distribut/i
};
const low=String(jobTitle||"").toLowerCase();
const rx=Object.entries(rules).find(([k])=>low.includes(k))?.[1]||/volunteer/i;
return [...list].sort((a,b)=>{
const am=rx.test(String(a.role||"")+" "+String(a.skills||""))?0:1;
const bm=rx.test(String(b.role||"")+" "+String(b.skills||""))?0:1;
return am-bm||String(a.name||"").localeCompare(String(b.name||""));
});
}
function recommendedVolOpts(jobTitle,list=volunteersOnly){
return sortRecommendedVols(jobTitle,list).map(v=>'<option value="'+esc(v.id)+'">'+esc(v.name)+' ('+esc(v.role)+')</option>').join("");
}

const allVolunteers=p.filter(x=>String(x.role||"").toLowerCase()!=="client");
const volCards=allVolunteers.map(x=>'<div class="simple-row-card"><div class="simple-row-main"><div class="simple-row-title">'+esc(x.name)+'</div><div class="simple-row-meta">'+esc(x.role)+(x.availability?' · '+esc(x.availability):'')+(x.phone?' · '+esc(x.phone):'')+'</div></div><div class="simple-row-actions">'+pill(x.status)+'<button type="button" class="secondary" data-edit-vol="'+x.id+'">Edit</button>'+(currentUserRole==="admin"?'<button type="button" class="danger" data-remove-vol="'+x.id+'" data-remove-vol-name="'+esc(x.name)+'">Remove</button>':'')+'</div></div>').join("")||'<div class="ui-state state-empty">No volunteers added yet. Tap <strong>+ Add Volunteer</strong>.</div>';

const shiftCards=s.map(x=>{
const asgns=Array.isArray(x.assignments)?x.assignments:[];
const filled=Math.max(Number(x.assigned_count||0),asgns.length);
const cap=Math.max(1,Number(x.capacity||1));
const openSpots=Math.max(0,cap-filled);
const isScheduled=x.status==="Scheduled";
const spotPill=isScheduled?(openSpots===0?pill("Full ("+filled+"/"+cap+")"):pill(filled+" of "+cap+" filled")):pill(x.status);
const rosterInline=asgns.length?'<div class="shift-roster-inline">'+asgns.map(a=>{
let quickBtn='';
if(isScheduled&&(a.status==="Assigned"||a.status==="Confirmed"))quickBtn='<button type="button" class="secondary hl-btn-checkin" data-inline-asgn="'+a.id+'" data-inline-next="Checked in" data-inline-name="'+esc(a.person_name)+'">Check In</button>';
else if(isScheduled&&a.status==="Checked in")quickBtn='<button type="button" class="secondary hl-btn-checkout" data-inline-asgn="'+a.id+'" data-inline-next="Completed" data-inline-name="'+esc(a.person_name)+'">Check Out</button>';
return '<div class="shift-roster-chip"><span><strong>'+esc(a.person_name)+'</strong> '+pill(a.status)+'</span>'+quickBtn+'</div>';
}).join("")+'</div>':(x.person_name?'<div class="simple-row-meta" style="margin-top:6px">Lead: <strong>'+esc(x.person_name)+'</strong></div>':'<div class="simple-row-meta" style="margin-top:6px">No volunteers assigned yet</div>');
const cardBtns=isScheduled
?'<button type="button" class="hl-btn-assign'+(openSpots===0?' is-full':'')+'" data-shift-roster="'+x.id+'">'+(openSpots>0?'+ Assign Volunteer':'Attendance')+'</button><button type="button" class="secondary hl-btn-edit-shift" data-edit-shift="'+x.id+'">Edit Shift</button>'
:'';
return '<div class="simple-row-card shift-card" data-shift-card="'+x.id+'">'+
'<div class="shift-card-header">'+
'<div class="shift-card-info">'+
'<div class="shift-card-title-row"><div class="simple-row-title">'+esc(x.title)+'</div>'+spotPill+'</div>'+
'<div class="simple-row-meta">'+esc(fmtShiftDate(x.shift_date))+' · '+esc(fmtTime12(x.start_time))+' – '+esc(fmtTime12(x.end_time))+'</div>'+
'</div>'+
(cardBtns?'<div class="shift-card-actions">'+cardBtns+'</div>':'')+
'</div>'+
rosterInline+
'</div>';
}).join("")||'<div class="ui-state state-empty">No shifts created yet. Tap <strong>+ Create Shift</strong> to set up a shift and assign volunteers.</div>';

if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML=subpageBackBar("Create shifts, adjust times and spots needed, and assign volunteers in one tap.")+
'<div class="simple-page-head"><div class="simple-page-head-left"><h2 class="simple-page-title">Volunteers &amp; Shifts</h2></div><div class="simple-row-actions"><button type="button" id="add-shift">+ Create Shift</button><button type="button" class="secondary" id="add">+ Add Volunteer</button></div></div>'+
panel("Today's & Upcoming Shifts",'<div class="simple-card-list">'+shiftCards+'</div>')+
panel("Volunteer Directory ("+allVolunteers.length+")",'<div class="simple-card-list">'+volCards+'</div>');
bindLargeTextToggles(content);

content.querySelectorAll("[data-inline-asgn]").forEach(btn=>btn.onclick=async()=>{
btn.disabled=true;
const nm=btn.dataset.inlineName||"Volunteer",next=btn.dataset.inlineNext;
try{
await api("/shift-assignments/"+btn.dataset.inlineAsgn,{method:"PATCH",body:JSON.stringify({status:next})});
toast(next==="Checked in"?(nm+" checked in!"):(nm+" checked out!"));
apiCache.clear();
render();
}catch(err){btn.disabled=false;toast(err.message)}
});

function openShiftEditor(existingShift=null){
const isEdit=!!existingShift;
const curTitle=existingShift?.title||"Food Distribution";
const curDate=existingShift?.shift_date||todayStr;
const curStart=existingShift?.start_time||"09:00";
const curEnd=existingShift?.end_time||"12:00";
const curCap=Number(existingShift?.capacity||3);
const namePresets=["Food Distribution","Home Deliveries","Bag Packing","Inventory & Stock"];
const timePresets=[
{label:"Morning (9–12)",s:"09:00",e:"12:00"},
{label:"Afternoon (1–4)",s:"13:00",e:"16:00"},
{label:"Early Prep (8–9:30)",s:"08:00",e:"09:30"}
];
const capPresets=[1,2,3,4,5];
openModal(isEdit?"Edit Shift":"Create Shift",
'<form id="shift-editor-form" class="fields">'+
'<div class="wide"><label>Shift name<input id="se-title" name="title" type="text" maxlength="160" value="'+esc(curTitle)+'" placeholder="e.g., Morning Food Distribution" required></label>'+
'<div class="shift-chip-row" style="margin-top:8px">'+namePresets.map(n=>'<button type="button" class="secondary shift-chip'+(curTitle===n?' is-selected':'')+'" data-se-name="'+esc(n)+'">'+esc(n)+'</button>').join("")+'</div></div>'+
'<div class="wide"><label>Date<input id="se-date" name="shift_date" type="date" value="'+esc(curDate)+'" required></label>'+
'<div class="shift-chip-row" style="margin-top:8px"><button type="button" class="secondary shift-chip'+(curDate===todayStr?' is-selected':'')+'" data-se-date="'+todayStr+'">Today</button><button type="button" class="secondary shift-chip'+(curDate===tomorrowStr?' is-selected':'')+'" data-se-date="'+tomorrowStr+'">Tomorrow</button></div></div>'+
'<div class="wide"><div style="font-weight:600;margin-bottom:6px">Quick time presets</div><div class="shift-chip-row">'+timePresets.map(tp=>'<button type="button" class="secondary shift-chip'+(curStart===tp.s&&curEnd===tp.e?' is-selected':'')+'" data-se-time="'+tp.s+'|'+tp.e+'">'+esc(tp.label)+'</button>').join("")+'</div></div>'+
'<label>Start time<input id="se-start" name="start_time" type="time" value="'+esc(curStart)+'" required></label>'+
'<label>End time<input id="se-end" name="end_time" type="time" value="'+esc(curEnd)+'" required></label>'+
'<div class="wide"><label>Volunteers needed<input id="se-cap" name="capacity" type="number" min="1" max="100" value="'+curCap+'" required></label>'+
'<div class="shift-chip-row" style="margin-top:8px">'+capPresets.map(c=>'<button type="button" class="secondary shift-chip'+(curCap===c?' is-selected':'')+'" data-se-cap="'+c+'">'+c+' '+(c===1?'person':'people')+'</button>').join("")+'</div></div>'+
(!isEdit?'<label class="wide">Assign a volunteer now (optional)<select name="person_id"><option value="">Leave open — assign later</option>'+recommendedVolOpts(curTitle)+'</select></label>':'')+
'<div class="wide actions"><button type="submit" id="se-submit-btn">'+(isEdit?'Save Shift Changes':'Create Shift')+'</button>'+(isEdit?'<button type="button" class="danger" id="se-cancel-shift">Cancel Shift</button>':'')+'<button type="button" class="secondary" data-close-modal>Close</button></div>'+
'</form>',()=>{
const titleInp=$("#se-title"),dateInp=$("#se-date"),startInp=$("#se-start"),endInp=$("#se-end"),capInp=$("#se-cap");
$("#modal-content").querySelectorAll("[data-se-name]").forEach(b=>b.onclick=()=>{
titleInp.value=b.dataset.seName;
$("#modal-content").querySelectorAll("[data-se-name]").forEach(x=>x.classList.toggle("is-selected",x===b));
});
$("#modal-content").querySelectorAll("[data-se-date]").forEach(b=>b.onclick=()=>{
dateInp.value=b.dataset.seDate;
$("#modal-content").querySelectorAll("[data-se-date]").forEach(x=>x.classList.toggle("is-selected",x===b));
});
$("#modal-content").querySelectorAll("[data-se-time]").forEach(b=>b.onclick=()=>{
const [st,en]=b.dataset.seTime.split("|");
startInp.value=st;endInp.value=en;
$("#modal-content").querySelectorAll("[data-se-time]").forEach(x=>x.classList.toggle("is-selected",x===b));
});
$("#modal-content").querySelectorAll("[data-se-cap]").forEach(b=>b.onclick=()=>{
capInp.value=b.dataset.seCap;
$("#modal-content").querySelectorAll("[data-se-cap]").forEach(x=>x.classList.toggle("is-selected",x===b));
});
if($("#se-cancel-shift"))$("#se-cancel-shift").onclick=async()=>{
if(!(await hlConfirm("Cancel Shift","Cancel \""+existingShift.title+"\"?","Cancel Shift",true)))return;
try{
await api("/shifts/"+existingShift.id,{method:"PATCH",body:JSON.stringify({status:"Cancelled"})});
closeModal();toast("Shift cancelled.");apiCache.clear();render();
}catch(err){toast(err.message)}
};
$("#shift-editor-form").onsubmit=async ev=>{
ev.preventDefault();
const btn=$("#se-submit-btn");if(btn)btn.disabled=true;
const fd=Object.fromEntries(new FormData(ev.target));
const payload={title:String(fd.title||"").trim(),shift_date:fd.shift_date,start_time:String(fd.start_time||"09:00").slice(0,5),end_time:String(fd.end_time||"12:00").slice(0,5),capacity:Number(fd.capacity||3),location:existingShift?.location||(currentOrgName||"Main Pantry")};
try{
if(isEdit){
await api("/shifts/"+existingShift.id,{method:"PATCH",body:JSON.stringify(payload)});
closeModal();toast("Saved shift: "+payload.title+"!");
}else{
const created=await api("/shifts",{method:"POST",body:JSON.stringify({...payload,required_skills:payload.title,person_id:null})});
if(fd.person_id&&created?.id){
await api("/shifts/"+created.id+"/assignments",{method:"POST",body:JSON.stringify({person_id:Number(fd.person_id)})});
closeModal();toast("Created shift & assigned volunteer!");
}else{
closeModal();toast("Shift created: "+payload.title+"!");
}
}
apiCache.clear();render();
}catch(err){if(btn)btn.disabled=false;toast(err.message)}
};
});
}

content.querySelectorAll("[data-edit-shift]").forEach(btn=>btn.onclick=()=>{
const found=s.find(x=>String(x.id)===String(btn.dataset.editShift));
if(found)openShiftEditor(found);
});

content.querySelectorAll("[data-edit-vol]").forEach(b=>b.onclick=()=>{
const v=allVolunteers.find(x=>String(x.id)===String(b.dataset.editVol));
if(!v)return;
const roles=["Food Distribution Volunteer","Delivery Driver","Warehouse / Inventory Volunteer","Intake Volunteer","Volunteer Coordinator","Pantry Volunteer"];
const roleOpts=(roles.includes(v.role)?roles:[v.role,...roles]).filter(Boolean).map(r=>'<option value="'+esc(r)+'"'+(r===v.role?' selected':'')+'>'+esc(r)+'</option>').join("");
openModal("Edit Volunteer — "+v.name,
'<form id="edit-vol-form" class="fields">'+
'<label class="wide">Full name<input name="name" type="text" value="'+esc(v.name||"")+'" required></label>'+
'<label>Primary Role<select name="role">'+roleOpts+'</select></label>'+
'<label>Status<select name="status"><option value="Active"'+(v.status!=="Inactive"?' selected':'')+'>Active</option><option value="Inactive"'+(v.status==="Inactive"?' selected':'')+'>Inactive</option></select></label>'+
'<label>Phone<input name="phone" type="tel" value="'+esc(v.phone||"")+'"></label>'+
'<label>Email<input name="email" type="email" value="'+esc(v.email||"")+'"></label>'+
'<label class="wide">Availability<input name="availability" type="text" value="'+esc(v.availability||"")+'" placeholder="e.g., Tue/Thu mornings"></label>'+
'<label class="wide">Skills / notes<input name="skills" type="text" value="'+esc(v.skills||"")+'"></label>'+
'<div class="wide actions"><button type="submit">Save Changes</button><button type="button" class="secondary" data-close-modal>Cancel</button></div>'+
'</form>',()=>{
$("#edit-vol-form").onsubmit=async ev=>{
ev.preventDefault();
const d=Object.fromEntries(new FormData(ev.target));
try{
await api("/people/"+v.id,{method:"PATCH",body:JSON.stringify({name:d.name.trim(),role:d.role,status:d.status,phone:d.phone||"",email:d.email||"",availability:d.availability||"",skills:d.skills||""})});
closeModal();toast("Volunteer updated!");apiCache.clear();render();
}catch(err){toast(err.message)}
};
});
});

content.querySelectorAll("[data-remove-vol]").forEach(b=>b.onclick=async()=>{
const name=b.dataset.removeVolName||"this volunteer";
if(!(await hlConfirm("Remove Volunteer","Remove "+name+" from the Volunteer Directory?","Remove",true)))return;
try{
await api("/people/"+b.dataset.removeVol,{method:"DELETE"});
toast("Removed "+name+" from Volunteer Directory.");
apiCache.clear();
render();
}catch(err){toast(err.message)}
});

const openAddVol=()=>{if(window.HarborlightSmart?.openSmartAddVolunteerFlow){window.HarborlightSmart.openSmartAddVolunteerFlow()}else{openForm("Add Volunteer",field("name","Full name")+'<label>Primary Role<select name="role"><option value="Food Distribution Volunteer">Food Distribution Volunteer</option><option value="Delivery Driver">Delivery Driver</option><option value="Warehouse / Inventory Volunteer">Warehouse / Inventory Volunteer</option><option value="Intake Volunteer">Intake Volunteer</option></select></label>'+field("email","Email (optional)","email",false,false)+field("phone","Phone (optional)","tel",false,false)+field("availability","Availability (e.g., Tue/Thu mornings)","text",true,false),d=>api("/people",{method:"POST",body:JSON.stringify({...d,skills:d.role})}))}};
if($("#add"))$("#add").onclick=openAddVol;
if($("#add-shift"))$("#add-shift").onclick=()=>openShiftEditor(null);

async function loadRoster(shiftId){
const shift=s.find(x=>String(x.id)===String(shiftId));if(!shift)return;
const assignments=await api("/shifts/"+shiftId+"/assignments",{noCache:true});
const activeIds=new Set(assignments.filter(a=>a.status!=="Cancelled").map(a=>Number(a.person_id)));
const availVols=sortRecommendedVols(shift.title,volunteersOnly.filter(v=>!activeIds.has(Number(v.id))));
const quickChips=availVols.slice(0,4).map(v=>'<button type="button" class="secondary shift-chip" data-quick-assign-vol="'+v.id+'" data-quick-vol-name="'+esc(v.name)+'">+ '+esc(v.name)+'</button>').join("");
const availOpts=availVols.map(v=>'<option value="'+esc(v.id)+'">'+esc(v.name)+' ('+esc(v.role)+')</option>').join("");
const rows=assignments.map(a=>{
let act='';
if(a.status==="Assigned"||a.status==="Confirmed")act='<button type="button" data-asgn-act="'+a.id+'" data-asgn-name="'+esc(a.person_name)+'" data-next="Checked in">Check In</button> <button type="button" class="danger" data-asgn-act="'+a.id+'" data-asgn-name="'+esc(a.person_name)+'" data-next="Cancelled">Remove</button>';
else if(a.status==="Checked in")act='<button type="button" data-asgn-act="'+a.id+'" data-asgn-name="'+esc(a.person_name)+'" data-next="Completed">Check Out</button> <button type="button" class="danger" data-asgn-act="'+a.id+'" data-asgn-name="'+esc(a.person_name)+'" data-next="Cancelled">Remove</button>';
const times=[a.check_in_at?'In: '+esc(a.check_in_at.slice(11,16)):'',a.check_out_at?'Out: '+esc(a.check_out_at.slice(11,16)):''].filter(Boolean).join(" · ");
return '<div class="simple-row-card" data-roster-row="'+a.id+'"><div class="simple-row-main"><div class="simple-row-title">'+esc(a.person_name)+'</div><div class="simple-row-meta">'+pill(a.status)+(times?' · '+times:'')+'</div></div><div class="simple-row-actions">'+act+'</div></div>';
}).join("")||'<p class="muted">No volunteers assigned yet. Tap a volunteer below to assign.</p>';
const quickAddHtml=quickChips?'<div style="margin-bottom:14px"><div style="font-weight:600;margin-bottom:8px">1-tap assign volunteer</div><div class="shift-chip-row">'+quickChips+'</div></div>':'';
openModal(shift.title,
'<p class="muted" style="margin-top:0">'+esc(fmtShiftDate(shift.shift_date))+' · '+esc(fmtTime12(shift.start_time))+' – '+esc(fmtTime12(shift.end_time))+' · <strong>'+activeIds.size+' of '+(shift.capacity||1)+' filled</strong></p>'+
'<div id="roster-status-msg" class="muted" role="status" aria-live="polite" style="margin-bottom:10px"></div>'+
'<div class="simple-card-list" style="margin-bottom:16px">'+rows+'</div>'+
quickAddHtml+
'<form id="roster-assign-form" class="fields"><label class="wide">Or choose from all volunteers<select name="person_id" required><option value="">'+(availVols.length?'Choose volunteer to assign…':'All active volunteers are already on this shift')+'</option>'+availOpts+'</select></label><div class="wide actions" style="margin-top:0"><button type="submit" id="roster-assign-btn"'+(availVols.length?'':' disabled')+'>Assign to Shift</button><button type="button" class="secondary" data-close-modal>Close</button></div></form>',()=>{
const msgEl=$("#roster-status-msg");
const assignOne=async(personId,label)=>{
try{
await api("/shifts/"+shiftId+"/assignments",{method:"POST",body:JSON.stringify({person_id:Number(personId)})});
closeModal();
toast("Assigned "+(label||"volunteer")+" to "+shift.title+"!");
apiCache.clear();
render();
}catch(err){if(msgEl)msgEl.textContent="Could not assign: "+err.message;toast(err.message)}
};
$("#modal-content").querySelectorAll("[data-quick-assign-vol]").forEach(btn=>btn.onclick=async()=>{
btn.disabled=true;
await assignOne(btn.dataset.quickAssignVol,btn.dataset.quickVolName);
if($("#modal").open)btn.disabled=false;
});
$("#roster-assign-form").onsubmit=async e=>{
e.preventDefault();
const fd=Object.fromEntries(new FormData(e.target));
if(!fd.person_id){if(msgEl)msgEl.textContent="Choose a volunteer first.";return}
const btn=$("#roster-assign-btn");if(btn)btn.disabled=true;
const vObj=availVols.find(x=>String(x.id)===String(fd.person_id));
await assignOne(fd.person_id,vObj?.name||"volunteer");
if($("#modal").open&&btn)btn.disabled=false;
};
$("#modal-content").querySelectorAll("[data-asgn-act]").forEach(btn=>btn.onclick=async()=>{
btn.disabled=true;
const nm=btn.dataset.asgnName||"Volunteer",next=btn.dataset.next;
try{
await api("/shift-assignments/"+btn.dataset.asgnAct,{method:"PATCH",body:JSON.stringify({status:next})});
closeModal();
toast(next==="Checked in"?(nm+" checked in!"):next==="Completed"?(nm+" checked out!"):(nm+" removed from shift."));
apiCache.clear();
render();
}catch(err){if(msgEl)msgEl.textContent="Could not update: "+err.message;toast(err.message);btn.disabled=false}
});
});
}
content.querySelectorAll("[data-shift-roster]").forEach(button=>button.onclick=()=>loadRoster(button.dataset.shiftRoster));
}

if(view==="reports"){
const [expRes,expSum,initReport]=await Promise.all([
api("/st-josephs/expenses").catch(()=>({expenses:[]})),
api("/st-josephs/expenses/summary").catch(()=>({total_spending:0,by_category:[]})),
api("/reports/summary?period=week",{noCache:true}).catch(()=>null)
]);
const expenses=expRes?.expenses||[];
const pendingReceipts=expenses.filter(ex=>ex.review_status==="pending_receipt"||(!ex.receipt_ref&&ex.review_status!=="confirmed")).length;
const fmtMoney=v=>window.HarborlightI18n?window.HarborlightI18n.formatMoney(v):("$"+Number(v||0).toFixed(2));
const expCards=expenses.map((ex,idx)=>{
const pending=ex.review_status==="pending_receipt"||(!ex.receipt_ref&&!ex.receipt_image_data&&ex.review_status!=="confirmed");
const recBadge=pending?pill("Receipt to confirm"):pill("Saved");
const safeSlug=String(ex.vendor||"expense").replace(/[^a-z0-9]+/gi,"-").toLowerCase()+"-"+String(ex.purchase_date||"date");
const dlHref=ex.receipt_image_data||("data:text/plain;charset=utf-8,"+encodeURIComponent("HARBORLIGHT PANTRY RECEIPT RECORD\nVendor: "+(ex.vendor||"")+"\nDate: "+(ex.purchase_date||"")+"\nAmount: "+fmtMoney(ex.amount)+"\nCategory: "+(ex.category||"")+"\nPurpose: "+(ex.purpose||"")+"\nReference: "+(ex.receipt_ref||"Confirmed")+"\nStatus: Saved & Confirmed\n"));
const dlName=ex.receipt_image_data?("receipt-"+safeSlug+".jpg"):("receipt-"+safeSlug+".txt");
const thumbHtml=ex.receipt_image_data?'<img class="receipt-thumb" src="'+ex.receipt_image_data+'" alt="Receipt photo" data-view-receipt-idx="'+idx+'">':'';
const savedControls=thumbHtml+'<button type="button" class="secondary" data-view-receipt-idx="'+idx+'">View</button><a class="btn secondary" href="'+dlHref+'" download="'+esc(dlName)+'">Download</a>'+pill("Saved");
const actionsHtml=pending?(thumbHtml+recBadge+'<button type="button" data-confirm-receipt="'+ex.id+'" data-exp-idx="'+idx+'">Confirm</button>'):savedControls;
return '<div class="simple-row-card" data-expense-row="'+ex.id+'"><div class="simple-row-main"><div class="simple-row-title">'+esc(ex.vendor)+' — '+esc(fmtMoney(ex.amount))+'</div><div class="simple-row-meta">'+esc(ex.purchase_date)+' · '+esc(ex.category)+(ex.purpose?' · '+esc(ex.purpose):'')+'</div></div><div class="simple-row-actions">'+actionsHtml+'</div></div>';
}).join("")||'<div class="ui-state state-empty">No expenses or receipts saved yet. Tap <strong>+ Record Expense / Receipt</strong> to add one.</div>';

const rTab=["report","money"].includes(activeTabs.reports)?activeTabs.reports:"report";
if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML=subpageBackBar("Print pantry totals for partner reports, or log receipts and spending.",'<button type="button" id="rep-money-add">+ Record Expense / Receipt</button>')+
'<div class="simple-page-head"><div class="simple-page-head-left"><h2 class="simple-page-title">Reports &amp; Money</h2></div></div>'+
'<div class="simple-tabs" role="group" aria-label="Report sections">'+
'<button type="button" class="simple-tab'+(rTab==="report"?" is-active":"")+'" data-rtab="report">1. Pantry Report</button>'+
'<button type="button" class="simple-tab'+(rTab==="money"?" is-active":"")+'" data-rtab="money">2. Receipts &amp; Expenses Library ('+expenses.length+')</button>'+
'</div>'+
'<div data-rpanel="report"'+(rTab!=="report"?" hidden":"")+'>'+
'<section class="panel" style="padding:18px 22px"><div class="actions" style="margin-top:0"><button type="button" class="secondary" data-period="today">Today</button><button type="button" data-period="week" aria-pressed="true">This Week</button><button type="button" class="secondary" data-period="month">This Month</button><button type="button" class="secondary" data-period="year">This Year</button></div><p class="muted" id="report-period-label" style="margin:10px 0 0">'+(initReport?("Showing: "+esc(initReport.period_label)):"Loading report…")+'</p></section>'+
'<div id="report-dynamic-area">'+(initReport?('<div class="simple-kpi-strip">'+
'<div class="simple-kpi"><div class="simple-kpi-label">Households served</div><div class="simple-kpi-num">'+initReport.metrics.households_served+'</div></div>'+
'<div class="simple-kpi"><div class="simple-kpi-label">Individuals served</div><div class="simple-kpi-num">'+initReport.metrics.individuals_served+'</div></div>'+
'<div class="simple-kpi"><div class="simple-kpi-label">Total visits</div><div class="simple-kpi-num">'+initReport.metrics.total_visits+'</div></div>'+
'<div class="simple-kpi"><div class="simple-kpi-label">Total distributions</div><div class="simple-kpi-num">'+initReport.metrics.total_distributions+'</div></div>'+
'</div>'+
'<section class="panel" style="padding:18px 22px"><div class="actions" style="margin-top:0"><a class="btn" id="downloadBoardPdfBtn" href="/api/reports/board.pdf?period=week">Download PDF Report</a><button class="secondary" id="printBoardReportBtn">Print Report</button><a class="btn secondary" href="/api/export/requests">Export CSV</a><button type="button" class="secondary" id="rep-partner-btn">Partner / Feeding America Preview</button><button type="button" class="secondary" id="rep-expense-btn" style="display:none">Record Expense</button><button type="button" class="secondary" id="rep-contact-btn" style="display:none">Add Contact</button></div></section>'):'<div class="ui-state state-loading">Calculating pantry totals…</div>')+'</div>'+
'<section class="panel" style="padding:18px 22px;margin-top:16px"><h3 style="margin:0 0 8px">Regional Grant &amp; Funder Packs (Zero-PII)</h3><p class="muted" style="margin:0 0 12px">Generate aggregate grant reports with age brackets and dietary accommodations for Feeding America, TEFAP, and regional funders.</p><div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center"><select id="grant-pack-template" aria-label="Regional grant report template" style="min-height:44px;max-width:300px"><option value="us_tefap">US TEFAP / Feeding America</option><option value="ca_foodbanks">Food Banks Canada (HungerCount)</option><option value="uk_trussell">UK Trussell Trust Impact Pack</option><option value="intl_ngo">International NGO / Global Pack</option></select><button type="button" id="generate-grant-pack-btn" style="min-height:44px">Generate Grant Pack</button></div><div id="grant-pack-output" style="margin-top:12px" aria-live="polite"></div></section>'+
'<details class="simple-more"><summary class="hl-disclosure"><span class="hl-disclosure-title">Custom dates, weekly brief &amp; metric definitions</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Open</span><span class="hl-disclosure-open">Close</span><span class="hl-disclosure-chevron"></span></span></summary>'+
'<div class="actions" style="margin-top:0;margin-bottom:14px"><input type="date" id="report-from" aria-label="Start date" style="max-width:180px"><input type="date" id="report-to" aria-label="End date" style="max-width:180px"><button type="button" class="secondary" id="apply-custom-period">Apply Custom Dates</button></div>'+
'<div class="actions" style="margin-bottom:14px"><button type="button" class="secondary" id="weeklyBriefButton">Generate Weekly Brief</button><button type="button" class="secondary" id="open-assistant-from-reports">Ask Pantry Assistant</button></div><div id="weeklyBriefText" style="margin-bottom:14px" aria-live="polite"></div>'+
'<h3>Metric Definitions</h3><ul class="definitions-list"><li><strong>Households served:</strong> Distinct households that received food in the selected period.</li><li><strong>Individuals served:</strong> Total people in those households.</li><li><strong>Total visits:</strong> All recorded household visits.</li><li><strong>Total distributions:</strong> Completed food bags given out.</li></ul>'+
'</details>'+
'</div>'+
'<div data-rpanel="money"'+(rTab!=="money"?" hidden":"")+'>'+
'<div class="simple-kpi-strip"><div class="simple-kpi"><div class="simple-kpi-label">Total Spent</div><div class="simple-kpi-num">'+esc(fmtMoney(expSum?.total_spending||0))+'</div></div><div class="simple-kpi"><div class="simple-kpi-label">Monthly Budget</div><div class="simple-kpi-num">'+(Number(expSum?.monthly_budget||0)>0?esc(fmtMoney(expSum.monthly_budget)):'Not set')+'</div></div><div class="simple-kpi"><div class="simple-kpi-label">'+(expSum?.over_budget?'Over Budget':'Remaining')+'</div><div class="simple-kpi-num"'+(expSum?.over_budget?' style="color:#b91c1c"':'')+'>'+(expSum?.remaining_budget!=null?esc(fmtMoney(expSum.remaining_budget)):'—')+'</div></div><div class="simple-kpi"><div class="simple-kpi-label">Saved Receipts</div><div class="simple-kpi-num">'+expenses.length+'</div></div></div>'+
'<section class="panel" style="padding:16px 20px;margin-bottom:16px"><div class="actions" style="margin-top:0"><a class="btn" id="downloadReceiptsPdfBtn" href="/api/st-josephs/expenses/report.pdf">Download Receipts PDF</a><button type="button" class="secondary" id="printReceiptsReportBtn">Print Receipts</button><a class="btn secondary" href="/api/st-josephs/expenses/export.csv">Download Expenses CSV</a><button type="button" class="secondary" id="set-monthly-budget-btn">Set Monthly Budget</button></div></section>'+
'<div class="simple-card-list">'+expCards+'</div>'+
'</div>';
bindLargeTextToggles(content);
if($("#generate-grant-pack-btn"))$("#generate-grant-pack-btn").onclick=async()=>{
const tpl=$("#grant-pack-template")?.value||"intl_ngo";
const out=$("#grant-pack-output");
if(out)out.innerHTML='<div class="ui-state state-loading">Generating regional grant pack…</div>';
try{
const g=await api("/reports/grant-pack?template="+encodeURIComponent(tpl),{noCache:true});
const m=g.metrics||{};
const diets=Object.entries(m.dietary_accommodations||{}).map(([k,v])=>esc(k)+": "+v).join(" · ")||"None recorded";
if(out)out.innerHTML='<div class="privacy-shield-banner"><strong>'+esc(g.template_name)+'</strong> ('+esc(g.pantry_name)+' · '+esc(g.currency_code)+' · '+esc(g.unit_system)+')<br>Households: <strong>'+m.unique_households+'</strong> · Individuals: <strong>'+m.total_individuals+'</strong> (Children: '+m.children_served+', Adults: '+m.adults_served+', Seniors: '+m.seniors_served+') · Dietary: '+diets+'</div>';
}catch(err){if(out)out.innerHTML='<div class="ui-state state-error">'+esc(err.message)+'</div>'}
};
content.querySelectorAll("[data-rtab]").forEach(t=>t.onclick=()=>{
activeTabs.reports=t.dataset.rtab;
content.querySelectorAll("[data-rtab]").forEach(b=>b.classList.toggle("is-active",b===t));
content.querySelectorAll("[data-rpanel]").forEach(pn=>pn.hidden=pn.dataset.rpanel!==t.dataset.rtab);
});
if($("#rep-money-add"))$("#rep-money-add").onclick=()=>window.HarborlightStJosephsUI?.openExpenseForm?.();
if($("#set-monthly-budget-btn"))$("#set-monthly-budget-btn").onclick=()=>openForm("Set Monthly Operating Budget",field("monthly_budget","Monthly food & operations budget ($)","number",true,true),d=>api("/st-josephs/expenses/budget",{method:"PUT",body:JSON.stringify({monthly_budget:Number(d.monthly_budget||0)})}));
if($("#printReceiptsReportBtn"))$("#printReceiptsReportBtn").onclick=()=>{
const w=window.open("","_blank","width=900,height=760");
if(!w){toast("Allow pop-ups to print or save the PDF receipts report.");return}
const rowsHtml=expenses.map(ex=>'<tr><td>'+esc(ex.purchase_date)+'</td><td>'+esc(ex.vendor)+'</td><td>'+esc(ex.category)+'</td><td>$'+Number(ex.amount||0).toFixed(2)+'</td><td>'+esc(ex.purpose||"")+'</td><td>'+(ex.receipt_image_data?'Attached':'—')+'</td></tr>').join("")||'<tr><td colspan="6">No expenses recorded.</td></tr>';
const photosHtml=expenses.filter(ex=>ex.receipt_image_data).map(ex=>'<div style="page-break-inside:avoid;margin:18px 0;padding:12px;border:1px solid #ddd;border-radius:10px"><strong>'+esc(ex.vendor)+' — $'+Number(ex.amount||0).toFixed(2)+' ('+esc(ex.purchase_date)+')</strong><br><img src="'+ex.receipt_image_data+'" style="max-width:100%;max-height:420px;margin-top:8px;border-radius:8px"></div>').join("");
w.document.write('<!doctype html><html><head><title>'+esc(currentOrgName||"Food Pantry")+' — Receipts &amp; Expenses Report</title><style>body{font-family:system-ui,sans-serif;padding:32px;color:#111;max-width:820px;margin:auto;line-height:1.5}h1{margin:0 0 6px}p.meta{color:#444;margin:0 0 20px}table{width:100%;border-collapse:collapse;margin:16px 0}th,td{border:1px solid #ccc;padding:8px 10px;text-align:left}th{background:#f5f5f5}</style></head><body><h1>'+esc(currentOrgName||"Food Pantry")+' — Receipts &amp; Expenses Library</h1><p class="meta">Total Spent: $'+Number(expSum?.total_spending||0).toFixed(2)+' · '+expenses.length+' saved record(s) · Generated: '+new Date().toLocaleString()+'</p><table><tr><th>Date</th><th>Vendor</th><th>Category</th><th>Amount</th><th>Notes</th><th>Receipt</th></tr>'+rowsHtml+'</table>'+(photosHtml?'<h2>Saved Receipt Photos</h2>'+photosHtml:'')+'</body></html>');
w.document.close();w.focus();w.print();
};
function openReceiptModal(ex){
if(!ex)return;
const safeSlug=String(ex.vendor||"expense").replace(/[^a-z0-9]+/gi,"-").toLowerCase()+"-"+String(ex.purchase_date||"date");
if(ex.receipt_image_data){
const dlName="receipt-"+safeSlug+".jpg";
openModal("Receipt — "+ex.vendor,'<p class="muted" style="margin-top:0">'+esc(ex.purchase_date)+' · '+esc(fmtMoney(ex.amount))+' · '+esc(ex.category)+'</p><img src="'+ex.receipt_image_data+'" alt="Saved receipt" style="width:100%;max-height:66vh;object-fit:contain;border-radius:12px;border:1px solid var(--border)"><div class="actions"><a class="btn" href="'+ex.receipt_image_data+'" download="'+esc(dlName)+'">Download Receipt Photo</a><button type="button" class="secondary" data-close-modal>Close</button></div>');
}else{
const txt="HARBORLIGHT PANTRY RECEIPT RECORD\nVendor: "+(ex.vendor||"")+"\nDate: "+(ex.purchase_date||"")+"\nAmount: "+fmtMoney(ex.amount)+"\nCategory: "+(ex.category||"")+"\nPurpose: "+(ex.purpose||"")+"\nReference: "+(ex.receipt_ref||"Confirmed")+"\nStatus: Saved & Confirmed\n";
const dlHref="data:text/plain;charset=utf-8,"+encodeURIComponent(txt);
const dlName="receipt-"+safeSlug+".txt";
openModal("Receipt — "+ex.vendor,'<div class="panel" style="margin-top:0"><p style="margin:0 0 8px"><strong>Vendor:</strong> '+esc(ex.vendor)+'</p><p style="margin:0 0 8px"><strong>Amount:</strong> '+esc(fmtMoney(ex.amount))+'</p><p style="margin:0 0 8px"><strong>Date:</strong> '+esc(ex.purchase_date)+'</p><p style="margin:0 0 8px"><strong>Category:</strong> '+esc(ex.category)+'</p>'+(ex.purpose?'<p style="margin:0 0 8px"><strong>Purpose:</strong> '+esc(ex.purpose)+'</p>':'')+'<p style="margin:0"><strong>Status:</strong> Saved &amp; Confirmed'+(ex.receipt_ref?' · Ref: '+esc(ex.receipt_ref):'')+'</p></div><div class="actions"><a class="btn" href="'+dlHref+'" download="'+esc(dlName)+'">Download Receipt</a><button type="button" class="secondary" data-close-modal>Close</button></div>');
}
}
content.querySelectorAll("[data-view-receipt-idx]").forEach(el=>el.onclick=()=>openReceiptModal(expenses[Number(el.dataset.viewReceiptIdx)]));
content.querySelectorAll("[data-confirm-receipt]").forEach(b=>b.onclick=async()=>{
b.disabled=true;
const expId=b.dataset.confirmReceipt;
const idx=Number(b.dataset.expIdx);
const ex=expenses[idx];
try{
await api("/st-josephs/expenses/"+expId+"/confirm-receipt",{method:"PATCH",body:"{}"});
if(ex)ex.review_status="confirmed";
toast("Receipt saved and confirmed");
const actionsBox=b.closest(".simple-row-actions");
if(actionsBox){
actionsBox.innerHTML=pill("Saved")+'<span class="muted" style="font-weight:600;color:#065f46">Confirmed</span>';
setTimeout(()=>{
if(!actionsBox.isConnected||!ex)return;
const safeSlug=String(ex.vendor||"expense").replace(/[^a-z0-9]+/gi,"-").toLowerCase()+"-"+String(ex.purchase_date||"date");
const dlHref=ex.receipt_image_data||("data:text/plain;charset=utf-8,"+encodeURIComponent("HARBORLIGHT PANTRY RECEIPT RECORD\nVendor: "+(ex.vendor||"")+"\nDate: "+(ex.purchase_date||"")+"\nAmount: "+fmtMoney(ex.amount)+"\nCategory: "+(ex.category||"")+"\nPurpose: "+(ex.purpose||"")+"\nReference: "+(ex.receipt_ref||"Confirmed")+"\nStatus: Saved & Confirmed\n"));
const dlName=ex.receipt_image_data?("receipt-"+safeSlug+".jpg"):("receipt-"+safeSlug+".txt");
const thumbHtml=ex.receipt_image_data?'<img class="receipt-thumb" src="'+ex.receipt_image_data+'" alt="Receipt photo" data-view-receipt-idx="'+idx+'">':'';
actionsBox.innerHTML=thumbHtml+'<button type="button" class="secondary" data-view-receipt-idx="'+idx+'">View</button><a class="btn secondary" href="'+dlHref+'" download="'+esc(dlName)+'">Download</a>'+pill("Saved");
actionsBox.querySelectorAll("[data-view-receipt-idx]").forEach(el=>el.onclick=()=>openReceiptModal(ex));
},2500);
}else{
render();
}
}catch(err){b.disabled=false;toast(err.message)}
});

let latestSummary=null;
async function loadReportPeriod(period,startDate="",endDate="",preloadedData=null){
content.querySelectorAll("[data-period]").forEach(b=>{const on=b.dataset.period===period;b.classList.toggle("secondary",!on);b.setAttribute("aria-pressed",on?"true":"false")});
const qs="period="+encodeURIComponent(period)+(startDate&&endDate?"&start_date="+encodeURIComponent(startDate)+"&end_date="+encodeURIComponent(endDate):"");
const data=preloadedData||await api("/reports/summary?"+qs,{noCache:true});
if(!data||!data.metrics)return;
latestSummary=data;
const m=data.metrics;
$("#report-period-label").textContent="Showing: "+data.period_label;
$("#report-dynamic-area").innerHTML=
'<div class="simple-kpi-strip">'+
'<div class="simple-kpi"><div class="simple-kpi-label">Households served</div><div class="simple-kpi-num">'+m.households_served+'</div></div>'+
'<div class="simple-kpi"><div class="simple-kpi-label">Individuals served</div><div class="simple-kpi-num">'+m.individuals_served+'</div></div>'+
'<div class="simple-kpi"><div class="simple-kpi-label">Total visits</div><div class="simple-kpi-num">'+m.total_visits+'</div></div>'+
'<div class="simple-kpi"><div class="simple-kpi-label">Total distributions</div><div class="simple-kpi-num">'+m.total_distributions+'</div></div>'+
'</div>'+
'<section class="panel" style="padding:18px 22px"><div class="actions" style="margin-top:0"><a class="btn" id="downloadBoardPdfBtn" href="/api/reports/board.pdf?'+qs+'">Download PDF Report</a><button class="secondary" id="printBoardReportBtn">Print Report</button><a class="btn secondary" href="/api/export/requests">Export CSV</a><button type="button" class="secondary" id="rep-partner-btn">Partner / Feeding America Preview</button><button type="button" class="secondary" id="rep-expense-btn" style="display:none">Record Expense</button><button type="button" class="secondary" id="rep-contact-btn" style="display:none">Add Contact</button></div></section>';
if($("#rep-expense-btn"))$("#rep-expense-btn").onclick=()=>window.HarborlightStJosephsUI?.openExpenseForm?.();
if($("#rep-contact-btn"))$("#rep-contact-btn").onclick=()=>window.HarborlightStJosephsUI?.openContactForm?.();
if($("#rep-partner-btn"))$("#rep-partner-btn").onclick=()=>window.HarborlightStJosephsUI?.openReconciledReport?.();

$("#printBoardReportBtn").onclick=()=>{
const w=window.open("","_blank","width=840,height=740");
if(!w){toast("Allow pop-ups to print or save the PDF report.");return}
const notesPrint=(data.incomplete_data_notes||[]).map(n=>'<li>'+esc(n)+'</li>').join("");
w.document.write('<!doctype html><html><head><title>'+esc(currentOrgName||"Food Pantry")+' Report — '+esc(data.period_label)+'</title><style>body{font-family:system-ui,sans-serif;padding:32px;color:#111;max-width:780px;margin:auto;line-height:1.5}h1{margin:0 0 6px}p.meta{color:#444;margin:0 0 20px}.brief{background:#f4f7f6;border-left:4px solid '+esc(currentBranding.primary_color||"#153c32")+';padding:12px 16px;margin-bottom:20px}table{width:100%;border-collapse:collapse;margin:16px 0}th,td{border:1px solid #ccc;padding:9px 12px;text-align:left}th{background:#f5f5f5}.notes{font-size:.9rem;color:#444;margin-top:18px}</style></head><body><h1>'+esc(currentOrgName||"Food Pantry")+' — Pantry Report</h1><p class="meta">Period: '+esc(data.period_label)+' · Generated: '+esc(data.generated_at)+' · Deterministic totals</p><div class="brief">'+esc(data.daily_briefing)+'</div><table><tr><th>Metric</th><th>Value</th></tr><tr><td>Households Served</td><td>'+m.households_served+'</td></tr><tr><td>Individuals Served</td><td>'+m.individuals_served+'</td></tr><tr><td>Total Visits</td><td>'+m.total_visits+'</td></tr><tr><td>Total Distributions</td><td>'+m.total_distributions+'</td></tr><tr><td>Food Received (units)</td><td>'+m.food_received+'</td></tr><tr><td>Food Distributed (units)</td><td>'+m.food_distributed+'</td></tr><tr><td>Donations Recorded</td><td>'+m.donations_count+' ($'+Number(m.monetary_donations_total||0).toFixed(2)+' monetary, '+m.in_kind_donations_count+' in-kind)</td></tr><tr><td>Estimated Volunteer Hours</td><td>'+m.estimated_volunteer_hours+'</td></tr></table>'+(notesPrint?'<div class="notes"><strong>Data Completeness Notes:</strong><ul>'+notesPrint+'</ul></div>':'')+'</body></html>');
w.document.close();w.focus();w.print();
};
}
content.querySelectorAll("[data-period]").forEach(btn=>btn.onclick=async()=>{try{await loadReportPeriod(btn.dataset.period);toast("Updated report: "+btn.textContent)}catch(err){toast(err.message)}});
$("#apply-custom-period").onclick=async()=>{
const from=$("#report-from").value,to=$("#report-to").value;
if(!from||!to){toast("Choose both a start date and an end date.");return}
try{await loadReportPeriod("custom",from,to);toast("Updated custom report range")}catch(err){toast(err.message)}
};
await loadReportPeriod("week","","",initReport);
$("#weeklyBriefButton").onclick=async()=>{
const el=$("#weeklyBriefText");
el.innerHTML='<div class="ui-state state-loading">Generating weekly operations snapshot…</div>';
try{const res=await api("/ai/weekly-report",{method:"POST",body:"{}"});el.innerHTML='<div class="ui-state state-success"><p style="margin:0 0 6px">'+esc(res.report)+'</p><small class="muted">Source: '+esc(res.source)+'</small></div>'}catch(err){el.innerHTML='<div class="ui-state state-error">'+esc(err.message)+'</div>'}
};
$("#open-assistant-from-reports").onclick=()=>openAssistantModal("ask");
}

if(view==="contacts"){
const res=await api("/st-josephs/contacts",{noCache:true}).catch(()=>({contacts:[]}));
const contacts=res?.contacts||[];
const cards=contacts.map(c=>'<div class="simple-row-card" data-contact-row="'+esc((c.organization_name+" "+c.contact_name+" "+(c.category||"")+" "+(c.email||"")+" "+(c.phone||"")).toLowerCase())+'"><div class="simple-row-main"><div class="simple-row-title">'+esc(c.organization_name)+'</div><div class="simple-row-meta">'+esc(c.contact_name)+(c.role?' · '+esc(c.role):'')+(c.phone?' · <a href="tel:'+esc(c.phone)+'">'+esc(c.phone)+'</a>':'')+(c.email?' · <a href="mailto:'+esc(c.email)+'">'+esc(c.email)+'</a>':'')+'</div></div><div class="simple-row-actions">'+pill(c.category||"partner")+'</div></div>').join("")||'<div class="ui-state state-empty">No contacts yet. Tap <strong>+ Add Contact</strong> to save a donor, church, or partner.</div>';
if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML=subpageBackBar("One simple phone book for every donor, partner agency, vendor, and church.")+
'<div class="simple-page-head"><div class="simple-page-head-left"><h2 class="simple-page-title">Contacts ('+contacts.length+')</h2></div><div class="simple-row-actions"><button type="button" id="contacts-add-btn">+ Add Contact</button></div></div>'+
'<div class="search-bar-row" style="margin-bottom:16px"><input id="contactSearch" class="search-input-lg" type="search" placeholder="Search by organization, person, phone, or email…" aria-label="Search contacts" style="min-height:52px;font-size:17px"></div>'+
'<div id="contactSearchEmpty" class="ui-state state-empty" hidden style="margin-bottom:14px">No contacts match your search. <button type="button" class="secondary" id="contactSearchClear" style="margin-left:8px">Clear search</button></div>'+
'<div class="simple-card-list">'+cards+'</div>'+
'<details class="simple-more"><summary class="hl-disclosure"><span class="hl-disclosure-title">Import contacts from spreadsheet (CSV)</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Open</span><span class="hl-disclosure-open">Close</span><span class="hl-disclosure-chevron"></span></span></summary><button type="button" class="secondary" id="contacts-import-btn">Import Contacts CSV</button></details>';
bindLargeTextToggles(content);
if($("#contacts-add-btn"))$("#contacts-add-btn").onclick=()=>window.HarborlightStJosephsUI?.openContactForm?.();
if($("#contacts-import-btn"))$("#contacts-import-btn").onclick=()=>openCsvImportModal("contacts");
if($("#contactSearch"))$("#contactSearch").oninput=e=>{const q=e.target.value.trim().toLowerCase();let visible=0;content.querySelectorAll("[data-contact-row]").forEach(el=>{const show=!q||el.dataset.contactRow.includes(q);el.style.display=show?"":"none";if(show)visible++});const emptyEl=$("#contactSearchEmpty");if(emptyEl)emptyEl.hidden=!q||visible>0};
if($("#contactSearchClear"))$("#contactSearchClear").onclick=()=>{const inp=$("#contactSearch");if(inp){inp.value="";inp.dispatchEvent(new Event("input"));inp.focus()}};
}

if(view==="settings"&&currentUserRole!=="admin"){
if(renderSeq!==_renderSeq||!authReady)return;
content.innerHTML=subpageBackBar("")+'<div class="simple-page-head"><div class="simple-page-head-left"><h2 class="simple-page-title">Settings</h2></div></div>'+accountSettingsPanel();
$("#settings-signout-btn").onclick=()=>window.__hlSignOut?.();
}else if(view==="settings"){
const [ops,records]=await Promise.all([api("/admin/operations/status"),api("/requests")]);
const backup=ops.backup;
const securityBody=currentMfaEnabled
?'<p>Two-step verification (MFA) is turned on for this account.</p><div class="actions"><button id="mfaDisable" class="secondary">Turn Off MFA</button></div>'
:'<p>Protect this administrator account with an authenticator app.</p><div class="actions"><button id="mfaEnable">Set up MFA</button></div>';
const rows=records.map(x=>'<tr><td>'+esc(x.ref)+'</td><td>'+esc(x.name)+'</td><td>'+esc(x.need)+'</td><td>'+esc(x.status)+'</td><td><div class="actions" style="margin-top:0"><button class="secondary" data-privacy-export="'+x.id+'">Export</button><button class="secondary" data-privacy-redact="'+x.id+'" '+(x.name==="Redacted individual"?"disabled":"")+'>Redact</button></div></td></tr>').join("")||'<tr><td colspan="5">No records found.</td></tr>';

const intlMode=isInternationalMode();
const showIntlModeToggle=false; // Preserved International Mode code — hidden from Settings until needed
const modeToggleHtml=showIntlModeToggle?('<section class="panel" style="padding:16px 20px;margin-bottom:16px;display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap"><div><strong style="font-size:15.5px">Workspace Version: '+(intlMode?'International Multi-Pantry Mode':'St. Joseph\'s Simple Mode')+'</strong><div class="muted" style="font-size:13.5px">'+(intlMode?'Showing international languages, currencies, QR cards, grant packs &amp; multi-pantry tools.':'Clean, simple St. Joseph\'s Food Pantry layout with international extras hidden.')+'</div></div><button type="button" id="toggle-intl-mode-btn" class="'+(intlMode?'secondary':'')+'" style="min-height:44px">'+(intlMode?'Switch to St. Joseph\'s Simple Mode':'Turn On International Mode')+'</button></section>'):'';
const intlBrandingFields=intlMode?(
'<label>Default Language<select name="default_language">'+
'<option value="en"'+(currentBranding.default_language==="en"?' selected':'')+'>English</option>'+
'<option value="es"'+(currentBranding.default_language==="es"?' selected':'')+'>Español</option>'+
'<option value="fr"'+(currentBranding.default_language==="fr"?' selected':'')+'>Français</option>'+
'<option value="pt"'+(currentBranding.default_language==="pt"?' selected':'')+'>Português</option>'+
'<option value="ar"'+(currentBranding.default_language==="ar"?' selected':'')+'>العربية (RTL)</option>'+
'<option value="zh"'+(currentBranding.default_language==="zh"?' selected':'')+'>中文</option>'+
'</select></label>'+
'<label>Currency<select name="currency_code">'+
'<option value="USD"'+(currentBranding.currency_code==="USD"?' selected':'')+'>USD ($)</option>'+
'<option value="EUR"'+(currentBranding.currency_code==="EUR"?' selected':'')+'>EUR (€)</option>'+
'<option value="GBP"'+(currentBranding.currency_code==="GBP"?' selected':'')+'>GBP (£)</option>'+
'<option value="CAD"'+(currentBranding.currency_code==="CAD"?' selected':'')+'>CAD (CA$)</option>'+
'<option value="MXN"'+(currentBranding.currency_code==="MXN"?' selected':'')+'>MXN (MX$)</option>'+
'<option value="AED"'+(currentBranding.currency_code==="AED"?' selected':'')+'>AED</option>'+
'<option value="INR"'+(currentBranding.currency_code==="INR"?' selected':'')+'>INR (₹)</option>'+
'</select></label>'+
'<label>Weight Units<select name="unit_system"><option value="imperial"'+(currentBranding.unit_system!=="metric"?' selected':'')+'>Imperial (lbs / oz)</option><option value="metric"'+(currentBranding.unit_system==="metric"?' selected':'')+'>Metric (kg / g)</option></select></label>'+
'<label>Custom Domain (optional)<input name="custom_domain" type="text" placeholder="e.g., app.yourpantry.org" value="'+esc(currentBranding.custom_domain||"")+'"></label>'
):'';
if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML=subpageBackBar("Manage your pantry, team accounts, and security.")+
'<div class="simple-page-head"><div class="simple-page-head-left"><h2 class="simple-page-title">Settings</h2></div></div>'+
modeToggleHtml+
(intlMode?panel("1. Pantry Branding & International Settings",
'<form id="pantryBrandingForm" class="fields">'+
'<label class="wide">Food Pantry Name<input name="org_name" type="text" required maxlength="120" value="'+esc(currentBranding.org_name||"")+'"></label>'+
'<label>Tagline / Subtitle<input name="tagline" type="text" maxlength="160" value="'+esc(currentBranding.tagline||"Simple daily food pantry care.")+'"></label>'+
'<label>City / Service Area<input name="city_region" type="text" maxlength="120" placeholder="e.g., Austin, TX" value="'+esc(currentBranding.city_region||"")+'"></label>'+
'<label>Workspace Theme Color<input name="primary_color" type="color" value="'+esc(currentBranding.primary_color||"#153c32")+'" style="min-height:46px;padding:4px"></label>'+
intlBrandingFields+
'<label>Custom Pantry Logo (optional)<input id="pantryLogoFile" type="file" accept="image/*"></label>'+
'<div class="wide" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;background:rgba(21,60,50,.06);padding:10px 12px;border-radius:10px"><span class="muted" style="font-size:13.5px"><strong>Branded Login Link:</strong> <code id="pantryBrandedUrl">'+esc(location.origin+"/p/"+(currentOrgSlug||"default"))+'</code></span><button type="button" class="secondary" id="copyPantryUrlBtn" style="min-height:36px;padding:4px 12px;font-size:13px">Copy Link</button></div>'+
'<div class="wide actions"><button type="submit">Save Pantry Branding</button><button type="button" class="secondary" id="clearPantryLogoBtn">Reset Logo</button></div>'+
'</form><div id="pantryBrandingMsg" class="muted" role="status" style="margin-top:8px"></div>'):'')+
panel((intlMode?"2. ":"1. ")+"Team Accounts & Roles",'<form id="inviteTeamForm" class="fields" style="margin-bottom:14px;padding-bottom:14px;border-bottom:1px solid var(--border)"><input name="email" type="email" placeholder="Team member email address" required><select name="sj_role" aria-label="Role"><option value="intake_staff">Volunteer</option><option value="director_admin">Admin</option></select><button type="submit" id="sendInviteLinkBtn">Generate Invite Link</button></form><div id="inviteLinkBox" style="margin-bottom:12px" aria-live="polite"></div><details style="margin-bottom:12px"><summary class="hl-disclosure"><span class="hl-disclosure-title">Or create account manually with temporary password</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Open</span><span class="hl-disclosure-open">Close</span><span class="hl-disclosure-chevron"></span></span></summary><form id="newTeamUser" class="fields" style="margin-top:10px"><input name="email" type="email" placeholder="Team member email" required><input name="password" type="password" minlength="8" placeholder="Temporary password (8+ chars)" required><select name="sj_role" aria-label="Role"><option value="intake_staff">Volunteer</option><option value="director_admin">Admin</option></select><button type="submit">Create Account</button></form></details><div id="teamUserMsg" class="muted" role="status" style="margin-top:8px"></div><div id="teamUserList" class="simple-card-list" style="margin-top:12px"></div>')+
panel((intlMode?"3. ":"2. ")+"Account Security (MFA)",securityBody)+
(intlMode?'<details class="simple-more" id="platform-overview-drawer"><summary class="hl-disclosure"><span class="hl-disclosure-title">Platform Super-Admin Overview (Zero-PII Multi-Pantry Health)</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Open</span><span class="hl-disclosure-open">Close</span><span class="hl-disclosure-chevron"></span></span></summary><div id="platformOverviewBody" class="muted">Loading platform overview…</div></details>':'')+
'<details class="simple-more"><summary class="hl-disclosure"><span class="hl-disclosure-title">System health, backups &amp; privacy tools</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Open</span><span class="hl-disclosure-open">Close</span><span class="hl-disclosure-chevron"></span></span></summary>'+
'<div class="grid" style="margin-bottom:14px">'+metric("Database",ops.database.connected?"Connected":"Unavailable",ops.database.engine)+metric("Audit Check",ops.audit_chain.valid?"Valid":"Review",ops.audit_chain.checked+" entries")+metric("Backups",backup.s3_target_configured?"Ready":"Not set","Off-site storage")+'</div>'+
'<div class="actions" style="margin-bottom:16px"><a class="btn secondary" href="/resilience">Connectivity &amp; Recovery</a></div>'+
'<h3>Privacy Export &amp; Redaction</h3>'+table(["Reference","Name","Need","Status","Actions"],rows)+
'</details>'+
'<section class="panel settings-spreadsheet-import"><div class="panel-head"><h2>Spreadsheet import</h2></div><p class="muted">Import existing household records from a CSV spreadsheet.</p><button type="button" class="secondary" id="settings-import-csv">Import households (CSV)</button></section>'+
accountSettingsPanel();
bindLargeTextToggles(content);

if($("#settings-signout-btn"))$("#settings-signout-btn").onclick=()=>window.__hlSignOut?.();
if($("#toggle-intl-mode-btn"))$("#toggle-intl-mode-btn").onclick=()=>{
setInternationalMode(!isInternationalMode());
toast(isInternationalMode()?"International Multi-Pantry Mode ON":"Switched to St. Joseph's Simple Mode");
render();
};
let pendingLogoData=currentBranding.logo_data||"";
const logoInput=$("#pantryLogoFile");
if(logoInput)logoInput.onchange=()=>{
const f=logoInput.files&&logoInput.files[0];if(!f)return;
const fr=new FileReader();
fr.onload=()=>{
const img=new Image();
img.onload=()=>{
const c=document.createElement("canvas");c.width=128;c.height=128;
c.getContext("2d").drawImage(img,0,0,128,128);
pendingLogoData=c.toDataURL("image/png");
toast("Logo ready — click Save Pantry Branding.");
};
img.src=String(fr.result||"");
};
fr.readAsDataURL(f);
};
if($("#clearPantryLogoBtn"))$("#clearPantryLogoBtn").onclick=()=>{pendingLogoData="";toast("Logo cleared — click Save Pantry Branding.")};
if($("#copyPantryUrlBtn"))$("#copyPantryUrlBtn").onclick=()=>{const url=location.origin+"/p/"+(currentOrgSlug||"default");navigator.clipboard?.writeText(url).then(()=>toast("Branded login link copied!")).catch(()=>toast(url))};
if($("#pantryBrandingForm"))$("#pantryBrandingForm").onsubmit=async e=>{
e.preventDefault();
const msg=$("#pantryBrandingMsg");
const d=Object.fromEntries(new FormData(e.target));
msg.textContent="Saving pantry branding…";
try{
const updated=await api("/pantry/branding",{method:"PATCH",body:JSON.stringify({org_name:d.org_name,tagline:d.tagline,city_region:d.city_region,primary_color:d.primary_color,accent_color:d.primary_color,logo_data:pendingLogoData,default_language:d.default_language,currency_code:d.currency_code,unit_system:d.unit_system,custom_domain:d.custom_domain||""})});
applyPantryBranding(updated);
msg.textContent="Pantry branding saved!";
toast("Pantry branding updated!");
}catch(err){msg.textContent=err.message;toast(err.message)}
};
if($("#settings-import-csv"))$("#settings-import-csv").onclick=()=>openCsvImportModal("households");
const refreshUsers=async()=>{
const users=await api("/admin/users",{noCache:true});
const listEl=$("#teamUserList");
if(!listEl)return;
listEl.innerHTML=users.map(u=>{
const roleLabel=u.role==="admin"?"Admin":"Volunteer";
return '<div class="simple-row-card"><div class="simple-row-main"><div class="simple-row-title">'+esc(u.email)+'</div><div class="simple-row-meta">Role: <strong>'+roleLabel+'</strong></div></div><div class="simple-row-actions">'+pill(u.active?"Active":"Disabled")+'<button type="button" class="secondary" data-edit-user="'+u.id+'">Edit</button></div></div>';
}).join("")||'<div class="ui-state state-empty">No accounts found.</div>';
listEl.querySelectorAll("[data-edit-user]").forEach(btn=>btn.onclick=()=>{
const u=users.find(x=>String(x.id)===String(btn.dataset.editUser));
if(!u)return;
openModal("Edit Team Account — "+u.email,
'<form id="edit-user-form" class="fields">'+
'<label class="wide">Email<input name="email" type="email" value="'+esc(u.email)+'" required></label>'+
'<label>Role<select name="sj_role" aria-label="Role">'+
'<option value="intake_staff"'+(u.role!=="admin"?' selected':'')+'>Volunteer</option>'+
'<option value="director_admin"'+(u.role==="admin"?' selected':'')+'>Admin</option>'+
'</select></label>'+
'<label>Account Status<select name="active"><option value="true"'+(u.active?' selected':'')+'>Active</option><option value="false"'+(!u.active?' selected':'')+'>Disabled</option></select></label>'+
'<label class="wide">New Password (leave blank to keep current)<input name="password" type="password" minlength="8" placeholder="Optional — 8+ characters"></label>'+
'<div class="wide actions"><button type="submit">Save Changes</button><button type="button" class="secondary" data-close-modal>Cancel</button></div>'+
'</form>',()=>{
$("#edit-user-form").onsubmit=async ev=>{
ev.preventDefault();
const d=Object.fromEntries(new FormData(ev.target));
const sjRole=d.sj_role||"intake_staff";
const coreRole=sjRole==="director_admin"?"admin":"staff";
const body={email:d.email.trim(),role:coreRole,active:d.active==="true"};
if(d.password&&d.password.trim())body.password=d.password.trim();
try{
await api("/admin/users/"+u.id,{method:"PATCH",body:JSON.stringify(body)});
api("/st-josephs/roles",{method:"POST",body:JSON.stringify({user_email:d.email.trim(),role:sjRole})}).catch(()=>{});
closeModal();toast("Account updated!");await refreshUsers();
}catch(err){toast(err.message)}
};
});
});
};
refreshUsers().catch(err=>{const el=$("#teamUserList");if(el)el.textContent=err.message});
$("#newTeamUser").onsubmit=async e=>{e.preventDefault();const msg=$("#teamUserMsg");msg.textContent="Creating account...";try{const fd=Object.fromEntries(new FormData(e.target));const sjRole=fd.sj_role||"intake_staff";const coreRole=sjRole==="director_admin"?"admin":"staff";await api("/admin/users",{method:"POST",body:JSON.stringify({email:fd.email,password:fd.password,role:coreRole})});api("/st-josephs/roles",{method:"POST",body:JSON.stringify({user_email:fd.email,role:sjRole})}).catch(()=>{});e.target.reset();await refreshUsers();msg.textContent="Account created with role "+sjRole+".";toast("Account created")}catch(err){msg.textContent=err.message;toast(err.message)}};
if($("#inviteTeamForm"))$("#inviteTeamForm").onsubmit=async e=>{
e.preventDefault();
const fd=Object.fromEntries(new FormData(e.target));
const box=$("#inviteLinkBox");
try{
const inv=await api("/admin/invites",{method:"POST",body:JSON.stringify({email:fd.email,sj_role:fd.sj_role})});
const fullUrl=location.origin+inv.invite_path;
if(box)box.innerHTML='<div class="privacy-shield-banner" style="display:flex;gap:8px;align-items:center;justify-content:space-between;flex-wrap:wrap"><span>Invite ready for <strong>'+esc(inv.email)+'</strong>: <code id="generatedInviteUrl">'+esc(fullUrl)+'</code></span><button type="button" class="secondary" id="copyGeneratedInviteBtn" style="min-height:34px;padding:4px 10px;font-size:12.5px">Copy Link</button></div>';
if($("#copyGeneratedInviteBtn"))$("#copyGeneratedInviteBtn").onclick=()=>navigator.clipboard?.writeText(fullUrl).then(()=>toast("Invite link copied!")).catch(()=>toast(fullUrl));
e.target.reset();toast("One-time invite link generated!");
}catch(err){if(box)box.innerHTML='<div class="ui-state state-error">'+esc(err.message)+'</div>';toast(err.message)}
};
const platDrawer=$("#platform-overview-drawer");
if(platDrawer)platDrawer.ontoggle=async()=>{
if(!platDrawer.open)return;
const body=$("#platformOverviewBody");
try{
const ov=await api("/platform/overview",{noCache:true});
body.innerHTML='<p style="margin:0 0 10px"><strong>'+ov.total_pantries+'</strong> active food pantries on platform · Zero recipient PII exposed.</p>'+
'<div class="simple-card-list">'+(ov.pantries||[]).map(p=>'<div class="simple-row-card"><div class="simple-row-main"><div class="simple-row-title">'+esc(p.name)+'</div><div class="simple-row-meta">/p/'+esc(p.slug)+' · '+esc(p.currency_code)+' · '+esc(p.default_language)+' · '+p.user_count+' user(s)</div></div></div>').join("")+'</div>';
}catch(err){body.textContent=err.message}
};
const enable=$("#mfaEnable");if(enable)enable.onclick=()=>openForm("Set up MFA",field("password","Confirm your current password","password"),async d=>{const setup=await api("/auth/mfa/setup",{method:"POST",body:JSON.stringify({password:d.password})});openForm("Verify authenticator app",'<p class="muted">Setup key:</p><pre style="user-select:all;padding:10px;border-radius:8px;background:#f5f2eb">'+esc(setup.secret)+'</pre>'+field("totp_code","Six-digit code"),async c=>{const result=await api("/auth/mfa/confirm",{method:"POST",body:JSON.stringify({totp_code:c.totp_code})});currentMfaEnabled=true;openModal("Save recovery codes",'<pre style="user-select:all;padding:10px;border-radius:8px;background:#f5f2eb">'+esc(result.recovery_codes.join("\n"))+'</pre><div class="actions"><button type="button" class="secondary" data-close-modal>Done</button></div>');render()})});
const disable=$("#mfaDisable");if(disable)disable.onclick=()=>openForm("Disable MFA",field("password","Confirm your current password","password")+field("totp_code","Authenticator or recovery code"),async d=>{await api("/auth/mfa/disable",{method:"POST",body:JSON.stringify({password:d.password,totp_code:d.totp_code})});currentMfaEnabled=false;csrfToken="";toast("MFA disabled");showLogin()});
content.querySelectorAll("[data-privacy-export]").forEach(button=>button.onclick=async()=>{const id=button.dataset.privacyExport;button.disabled=true;try{const response=await fetch("/api/admin/privacy/requests/"+id+"/export",{credentials:"same-origin",cache:"no-store",headers:{"Accept":"application/json"}});if(!response.ok)throw Error("Export failed ("+response.status+").");const blob=await response.blob(),url=URL.createObjectURL(blob),link=document.createElement("a");link.href=url;link.download="harborlight-record-"+id+".json";document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);toast("Record export downloaded.")}catch(err){toast(err.message)}finally{button.disabled=false}});
content.querySelectorAll("[data-privacy-redact]").forEach(button=>button.onclick=async()=>{const id=button.dataset.privacyRedact;if(!(await hlConfirm("Redact Identifiers","Permanently redact direct identifiers from this record?","Continue",true)))return;const reference=await hlPrompt("Verification Reference","Enter external verification reference (8–120 characters):","Reference ID","","Redact Identifiers");if(reference===null)return;button.disabled=true;try{await api("/admin/privacy/requests/"+id+"/redact",{method:"POST",body:JSON.stringify({confirm:true,verification_reference:reference})});toast("Identifiers redacted");render()}catch(err){toast(err.message)}finally{button.disabled=false}});
}

if(view==="messages"){
const m=await api("/messages");
if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML=panel("Communications (Deferred Module)",'<p class="muted">This module is hidden from primary daily navigation to keep the pantry workspace simple.</p>'+table(["Type","Recipient","Subject","Status","Created"],m.map(x=>'<tr><td>'+esc(x.kind)+'</td><td>'+esc(x.recipient)+'</td><td>'+esc(x.subject)+'</td><td>'+esc(x.status)+'</td><td>'+esc(x.created_at)+'</td></tr>').join("")||'<tr><td colspan="5">No messages.</td></tr>'));
}
if(view==="providers"){
const providers=await api("/providers");
if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML=panel("External Providers (Deferred Module)",'<p class="muted">This module is hidden from primary daily navigation to keep the pantry workspace simple.</p>'+table(["Provider","Services","Contact"],providers.map(x=>'<tr><td>'+esc(x.name)+'</td><td>'+esc(x.services)+'</td><td>'+esc(x.contact_email||x.phone||"—")+'</td></tr>').join("")||'<tr><td colspan="3">No providers.</td></tr>'));
}

if(renderSeq!==_renderSeq)return;
applyViewShell();
window.HarborlightWorkspace?.decorate(view,getWorkspaceProfile());
content.querySelectorAll("[data-change-status]").forEach(el=>el.addEventListener("change",()=>changeStatus(Number(el.dataset.changeStatus),el.value)));
content.querySelectorAll("[data-open-workflow]").forEach(el=>el.addEventListener("click",()=>openWorkflow(Number(el.dataset.openWorkflow))));
content.querySelectorAll("[data-adjust]").forEach(el=>el.addEventListener("click",()=>adjust(Number(el.dataset.adjust))));
_lastRenderedView=view;
if(_savedOpenDrawers.length){
const allD=content.querySelectorAll("details");
_savedOpenDrawers.forEach(idx=>{if(allD[idx])allD[idx].open=true});
}
if(sameView&&prevScrollY>0){
requestAnimationFrame(()=>window.scrollTo(0,prevScrollY));
}
}catch(e){if(renderSeq!==_renderSeq)return;if(e&&/sign in/i.test(String(e.message||"")))return;console.error("Harborlight workspace load failed",e);if(renderSeq!==_renderSeq||!authReady)return;content.innerHTML='<section class="panel" role="alert"><h2>Could not load workspace</h2><p>Please try again or return to your workspace home.</p><div class="actions"><button type="button" id="workspace-retry">Retry</button><a class="btn secondary" href="#'+esc(getWorkspaceProfile().defaultView)+'">Back to workspace home</a></div></section>';$("#workspace-retry").onclick=()=>render()}}
window.changeStatus=async(id,status)=>{try{await api("/requests/"+id,{method:"PATCH",body:JSON.stringify({status})});toast("Status updated")}catch(e){toast(e.message)}};
window.adjust=async id=>{
try{
const inv=await api("/inventory");
const item=inv.find(x=>Number(x.id)===Number(id));
if(!item)throw Error("Inventory item not found.");
const curQty=Number(item.quantity||0);
const unit=item.unit||"units";
let mode="add";
openModal("Adjust Stock — "+item.name,
'<div style="background:#f3f7f5;border:1px solid #d5e2dc;border-radius:12px;padding:14px 18px;margin-bottom:16px;display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:12px">'+
'<div><div class="muted" style="font-size:13.5px">Currently on hand</div><strong style="font-size:1.4rem;color:#11221d">'+curQty+' '+esc(unit)+'</strong></div>'+
'<div style="font-size:1.2rem;color:#50645c" aria-hidden="true">&rarr;</div>'+
'<div style="text-align:right"><div class="muted" style="font-size:13.5px">New total</div><strong id="adj-preview" style="font-size:1.4rem;color:#164236">'+(curQty+1)+' '+esc(unit)+'</strong></div>'+
'</div>'+
'<form id="easy-adjust-form" class="fields" style="display:grid;gap:14px">'+
'<div class="wide"><label style="display:block;margin-bottom:8px">1. Add or remove stock?</label>'+
'<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">'+
'<button type="button" id="adj-mode-add" style="min-height:48px">+ Add Stock</button>'+
'<button type="button" id="adj-mode-remove" class="secondary" style="min-height:48px">&minus; Remove Stock</button>'+
'</div></div>'+
'<div class="wide"><label style="display:block;margin-bottom:8px">2. How many '+esc(unit)+'?</label>'+
'<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:10px">'+
'<button type="button" class="secondary adj-quick" data-amt="1" style="min-height:46px">1</button>'+
'<button type="button" class="secondary adj-quick" data-amt="5" style="min-height:46px">5</button>'+
'<button type="button" class="secondary adj-quick" data-amt="10" style="min-height:46px">10</button>'+
'<button type="button" class="secondary adj-quick" data-amt="25" style="min-height:46px">25</button>'+
'</div>'+
'<input id="adj-amount" name="amount" aria-label="Exact quantity to adjust" type="number" min="0" max="100000" value="1" required style="width:100%;min-height:48px;font-size:17px;font-weight:600;text-align:center">'+
'</div>'+
'<label class="wide">3. Low-stock minimum limit (adds to Low Stock &amp; Pantry Needs when at or below this)<input id="adj-reorder-at" name="reorder_at" type="number" min="0" max="100000" value="'+Number(item.reorder_at||0)+'" required></label>'+
'<label class="wide">4. Reason<select id="adj-reason" name="reason" required>'+
'<option value="Restock">Restock / Delivery received</option>'+
'<option value="Donation received">Donation received</option>'+
'<option value="Distributed">Distributed / Used</option>'+
'<option value="Spoilage or expired">Spoilage / Expired</option>'+
'<option value="Count correction">Shelf count correction</option>'+
'</select></label>'+
'<label class="wide">Note (optional)<input name="note" type="text" placeholder="Optional short note…"></label>'+
'<div class="wide"><p id="adj-state" class="muted" aria-live="polite" style="margin:0"></p></div>'+
'<div class="wide actions" style="justify-content:flex-end"><button type="button" class="secondary" id="adj-cancel-btn" style="min-height:48px">Cancel</button><button type="submit" id="adj-submit-btn" style="min-height:48px;padding:0 24px">Save Stock Update</button></div>'+
'</form>',()=>{
const amtEl=$("#adj-amount"),prevEl=$("#adj-preview"),reasonEl=$("#adj-reason"),addBtn=$("#adj-mode-add"),remBtn=$("#adj-mode-remove"),minEl=$("#adj-reorder-at");
const origMin=Number(item.reorder_at||0);
function syncModeButtons(){
addBtn.className=mode==="add"?"":"secondary";
remBtn.className=mode==="remove"?"danger":"secondary";
}
function updatePreview(){
const n=Math.max(0,parseInt(amtEl.value,10)||0);
const next=mode==="add"?curQty+n:Math.max(0,curQty-n);
prevEl.textContent=next+" "+unit;
prevEl.style.color=mode==="add"?"#164236":"#b91c1c";
}
addBtn.onclick=()=>{mode="add";reasonEl.value="Restock";syncModeButtons();updatePreview()};
remBtn.onclick=()=>{mode="remove";reasonEl.value="Distributed";syncModeButtons();updatePreview()};
amtEl.oninput=updatePreview;
$("#modal-content").querySelectorAll(".adj-quick").forEach(b=>b.onclick=()=>{amtEl.value=b.dataset.amt;updatePreview()});
$("#adj-cancel-btn").onclick=closeModal;
$("#easy-adjust-form").onsubmit=async e=>{
e.preventDefault();
const d=Object.fromEntries(new FormData(e.target));
const n=Math.max(0,parseInt(d.amount,10)||0);
const newMin=Math.max(0,parseInt(d.reorder_at,10)||0);
const minChanged=newMin!==origMin;
if(n===0&&!minChanged){closeModal();return}
const delta=mode==="add"?n:-n;
const st=$("#adj-state"),sub=$("#adj-submit-btn");
sub.disabled=true;st.textContent="Saving stock update…";
try{
if(minChanged){
await api("/inventory/"+id+"/threshold",{method:"PATCH",body:JSON.stringify({reorder_at:newMin})});
}
let result=null;
if(n>0){
result=await api("/inventory/"+id+"/movement",{method:"POST",body:JSON.stringify({delta,reason:d.reason||"Count correction",note:d.note||""})});
}
closeModal();
if(result?.queued_offline){toast("Stock update queued — not yet saved on server.");}
else if(n>0&&minChanged){toast((mode==="add"?"Added ":"Removed ")+n+" "+unit+" & updated minimum limit to "+newMin);}
else if(minChanged){toast("Updated low-stock minimum for "+item.name+" to "+newMin);}
else{toast((mode==="add"?"Added ":"Removed ")+n+" "+unit+" ("+item.name+")");}
render();
}catch(err){st.textContent="Could not save: "+err.message;sub.disabled=false;toast(err.message)}
};
syncModeButtons();
updatePreview();
});
}catch(err){
openModal("Adjust Stock",'<div class="ui-state state-error">'+esc(err.message)+'</div><div class="actions"><button type="button" class="secondary" data-close-modal>Close</button></div>');
}
};
function syncViewFromHash(){const raw=location.hash.slice(1);if(!raw)return;const next=normalizeView(raw);const prof=getWorkspaceProfile();if(authReady&&!isViewAllowed(next)){location.hash="#"+prof.defaultView;return}view=next;document.querySelectorAll("[data-view]").forEach(x=>x.classList.toggle("active",x.dataset.view===view));if(authReady)render()}
function initMobileMenu(){
const menuButton=document.getElementById("mobile-menu");
const sidebar=document.getElementById("sidebar");
const backdrop=document.getElementById("sidebar-backdrop");
if(!menuButton||!sidebar||menuButton.dataset.bound)return;
menuButton.dataset.bound="1";
function setMenu(open){
sidebar.classList.toggle("is-open",open);
if(backdrop)backdrop.hidden=!open;
menuButton.setAttribute("aria-expanded",String(open));
menuButton.setAttribute("aria-label",open?"Close navigation":"Open navigation");
}
menuButton.addEventListener("click",()=>setMenu(!sidebar.classList.contains("is-open")));
backdrop?.addEventListener("click",()=>setMenu(false));
document.addEventListener("keydown",event=>{
if(event.key==="Escape"&&sidebar.classList.contains("is-open")){
setMenu(false);
menuButton.focus();
}
});
sidebar.querySelectorAll("nav a").forEach(link=>link.addEventListener("click",()=>{
setMenu(false);
if(link.hasAttribute("data-view")){
sidebar.querySelectorAll("nav a[aria-current]").forEach(a=>a.removeAttribute("aria-current"));
link.setAttribute("aria-current","page");
}
}));
}
if(typeof document!=="undefined"){
const warmLink=e=>{const a=e.target&&e.target.closest&&e.target.closest('a[href^="#"]');if(a){const h=a.getAttribute("href").slice(1);if(h)prefetchView(h)}};
document.addEventListener("pointerenter",warmLink,true);
document.addEventListener("touchstart",warmLink,{capture:true,passive:true});
}
window.addEventListener("hashchange",()=>{closeModal();syncViewFromHash()});initMobileMenu();initGlobalSearch();initAuth();