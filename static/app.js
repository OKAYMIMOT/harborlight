const $=s=>document.querySelector(s), content=$("#content");let view="home";
const VIEW_ALIASES={overview:"home",requests:"households",donors:"inventory",people:"volunteers",privacy:"settings"};
const VALID_VIEWS=new Set(["home","households","distribution","inventory","volunteers","reports","settings","messages","providers"]);
function normalizeView(v){const mapped=VIEW_ALIASES[v]||v;return VALID_VIEWS.has(mapped)?mapped:"home"}
function todayIso(){return new Date().toISOString().slice(0,10)}
function todayReadable(){return new Date().toLocaleDateString(undefined,{weekday:"long",year:"numeric",month:"long",day:"numeric"})}
function isSameDay(ts,iso){if(!ts)return false;return String(ts).slice(0,10)===iso}
let csrfToken="",currentUserRole="",currentMfaEnabled=false,demoLoginEnabled=false;
window.__hlGetCsrfToken=()=>csrfToken;
window.__hlRefreshView=()=>{apiCache.clear();render();};
function showLogin(){if(document.getElementById("hl-login"))return;const e=document.createElement("div");e.id="hl-login";const demoBtn=demoLoginEnabled?'<button type="button" id="hl-demo-login" class="secondary">Preview live nonprofit demo</button>':'';e.innerHTML='<div class="auth-backdrop"><form id="hl-login-form" class="auth-card"><div class="auth-header"><span class="brand-mark" aria-hidden="true"><span></span><span></span><span></span></span><div><h2 class="brand-title" style="font-size:1.35rem;margin:0">Harborlight</h2><p class="auth-subtitle">Community operations workspace</p></div></div><label>Email<input name="email" type="email" required autocomplete="username" placeholder="you@organization.org"></label><label>Password<input name="password" type="password" required autocomplete="current-password"></label><label id="hl-mfa-field" hidden>Authenticator or recovery code<input name="totp_code" type="text" inputmode="numeric" autocomplete="one-time-code" pattern="[A-Za-z0-9-]{6,64}"></label><button type="submit">Sign in</button>'+demoBtn+'<button type="button" id="hl-forgot-password" class="secondary">Forgot password?</button><div id="hl-login-error" class="auth-error" role="alert"></div></form></div>';document.body.appendChild(e);const demoEl=document.getElementById("hl-demo-login");if(demoEl){demoEl.onclick=async()=>{demoEl.disabled=true;try{const r=await fetch("/api/auth/demo-login",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:"{}"});const j=await r.json();if(!r.ok)throw Error(j.detail||"Demo sign in failed");csrfToken=j.csrf_token;currentUserRole=j.role||"admin";currentMfaEnabled=!!j.mfa_enabled;document.querySelectorAll("[data-admin-only]").forEach(el=>{el.hidden=currentUserRole!=="admin"});e.remove();installLogout(j.email||"demo");render()}catch(err){document.getElementById("hl-login-error").textContent=err.message;demoEl.disabled=false}}}document.getElementById("hl-forgot-password").onclick=async()=>{const email=prompt("Enter the email address associated with your Harborlight account:");if(!email)return;try{const r=await fetch("/api/auth/password-reset/request",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify({email})});const j=await r.json();if(!r.ok)throw Error(j.detail||"Unable to request recovery.");document.getElementById("hl-login-error").textContent=j.message}catch(err){document.getElementById("hl-login-error").textContent=err.message}};document.getElementById("hl-login-form").onsubmit=async ev=>{ev.preventDefault();const d=Object.fromEntries(new FormData(ev.target));try{const r=await fetch("/api/auth/login",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify(d)});const j=await r.json();if(j.mfa_required){const field=document.getElementById("hl-mfa-field");field.hidden=false;field.querySelector("input").required=true;field.querySelector("input").focus();document.getElementById("hl-login-error").textContent="Enter your six-digit authenticator code or an unused recovery code.";return}if(!r.ok)throw Error(j.detail||"Sign in failed");csrfToken=j.csrf_token;currentUserRole=j.role||"staff";currentMfaEnabled=!!j.mfa_enabled;document.querySelectorAll("[data-admin-only]").forEach(el=>{el.hidden=currentUserRole!=="admin"});e.remove();installLogout(j.email||d.email);if(j.mfa_enrollment_required){await requireAdminMfaEnrollment();return}render()}catch(err){document.getElementById("hl-login-error").textContent=err.message}}}
async function requireAdminMfaEnrollment(){
 const logoutAndLogin=async()=>{try{await api("/auth/logout",{method:"POST",body:"{}"})}catch(_){}csrfToken="";currentUserRole="";document.getElementById("hl-logout")?.remove();closeModal();showLogin();};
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
       openModal("Save Recovery Codes",'<p class="muted">Administrator MFA is enabled. Save these one-time recovery codes securely; they are shown only once:</p><pre style="user-select:all;padding:8px;background:#f4f4f6;border-radius:6px;overflow:auto">'+esc(result.recovery_codes.join("\n"))+'</pre><div class="actions"><button type="button" id="hl-mfa-done">Continue to Harborlight</button></div>',()=>{$("#hl-mfa-done").onclick=()=>{closeModal();render();};});
      }catch(err){$("#hl-mfa-err2").textContent=err.message;}
     };
    });
   }catch(err){$("#hl-mfa-err").textContent=err.message;}
  };
 });
}
function installLogout(email=""){const lbl=document.getElementById("user-label"),av=document.getElementById("user-avatar");if(lbl)lbl.textContent=email||(currentUserRole==="admin"?"Administrator":"Staff");if(av&&email)av.textContent=email.trim()[0].toUpperCase();if(document.getElementById("hl-logout"))return;const b=document.createElement("button");b.id="hl-logout";b.className="secondary";b.textContent="Sign out";b.onclick=async()=>{try{await api("/auth/logout",{method:"POST",body:"{}"})}finally{csrfToken="";currentUserRole="";document.querySelectorAll("[data-admin-only]").forEach(el=>{el.hidden=true});if(lbl)lbl.textContent="Team workspace";if(av)av.textContent="H";b.remove();showLogin()}};(document.querySelector(".topbar-right")||document.querySelector("header"))?.appendChild(b)}
function showPasswordReset(token){const existing=document.getElementById("hl-login");if(existing)existing.remove();const e=document.createElement("div");e.id="hl-login";e.innerHTML='<div class="auth-backdrop"><form id="hl-reset-form" class="auth-card"><div class="auth-header"><span class="brand-mark" aria-hidden="true"><span></span><span></span><span></span></span><div><h2 class="brand-title" style="font-size:1.35rem;margin:0">Harborlight</h2><p class="auth-subtitle">Reset your password (8+ characters)</p></div></div><label>New password<input name="new_password" type="password" minlength="8" maxlength="200" required autocomplete="new-password"></label><label>Confirm new password<input name="confirm_password" type="password" minlength="8" maxlength="200" required autocomplete="new-password"></label><button type="submit">Update password</button><div id="hl-reset-error" class="auth-error" role="alert"></div></form></div>';document.body.appendChild(e);document.getElementById("hl-reset-form").onsubmit=async ev=>{ev.preventDefault();const d=Object.fromEntries(new FormData(ev.target));if(d.new_password!==d.confirm_password){document.getElementById("hl-reset-error").textContent="The passwords do not match.";return}try{const r=await fetch("/api/auth/password-reset/confirm",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify({token,new_password:d.new_password})});const j=await r.json();if(!r.ok)throw Error(j.detail||"Unable to reset password.");history.replaceState(null,"",location.pathname);e.remove();showLogin();document.getElementById("hl-login-error").textContent=j.message}catch(err){document.getElementById("hl-reset-error").textContent=err.message}}}
async function initAuth(){const resetToken=new URLSearchParams(location.search).get("reset_token");if(resetToken){history.replaceState(null,"",location.pathname);showPasswordReset(resetToken);return}try{const r=await fetch("/api/auth/me",{credentials:"same-origin"});const d=await r.json();demoLoginEnabled=!!d.demo_login_enabled;if(!d.authenticated){showLogin();return}csrfToken=d.csrf_token||"";currentUserRole=d.role||"staff";currentMfaEnabled=!!d.mfa_enabled;document.querySelectorAll("[data-admin-only]").forEach(el=>{el.hidden=currentUserRole!=="admin"});if((location.hash==="#privacy"||location.hash==="#settings")&&currentUserRole!=="admin")location.hash="#home";installLogout(d.email||"");if(d.mfa_enrollment_required){await requireAdminMfaEnrollment();return}render()}catch(e){showLogin()}}
const apiCache=new Map();
const RETRYABLE_STATUSES=new Set([408,429,502,503,504]);
function makeIdempotencyKey(prefix="hl"){const rand=Math.random().toString(36).slice(2,10);return prefix+"-"+Date.now().toString(36)+"-"+rand}
function saveSafeDraft(key,data){try{const safe={};for(const [k,v] of Object.entries(data||{})){if(!/password|secret|token|totp|mfa|ssn/i.test(k))safe[k]=v}sessionStorage.setItem("hl_draft_"+key,JSON.stringify(safe))}catch(_){}}
function loadSafeDraft(key){try{const raw=sessionStorage.getItem("hl_draft_"+key);return raw?JSON.parse(raw):null}catch(_){return null}}
function clearSafeDraft(key){try{sessionStorage.removeItem("hl_draft_"+key)}catch(_){}}
function updateConnectionBadge(state,label){const top=$("#connection-status"),side=$("#sidebar-connection-status");if(top){top.innerHTML="<i></i>"+esc(label);top.dataset.state=state}if(side){side.innerHTML='<span class="workspace-dot"></span>'+esc(label);side.dataset.state=state}}
async function checkConnectionStatus(){if(typeof navigator!=="undefined"&&navigator.onLine===false){updateConnectionBadge("offline","Offline — drafts preserved");return false}try{const r=await fetch("/api/resilience/status",{cache:"no-store",credentials:"same-origin"});if(!r.ok){updateConnectionBadge("degraded","Service degraded");return false}const d=await r.json();updateConnectionBadge(d.status||"online",d.status==="online"?"Workspace online":d.status==="degraded"?"Service degraded":"Service offline");return d.status==="online"}catch(_){updateConnectionBadge("offline","Connection lost — retrying");return false}}
if(typeof window!=="undefined"){window.addEventListener("online",checkConnectionStatus);window.addEventListener("offline",checkConnectionStatus);setTimeout(checkConnectionStatus,1200)}
async function api(path,opts={}){const method=(opts.method||"GET").toUpperCase();if(method==="GET"&&!opts.noCache){const hit=apiCache.get(path);if(hit&&Date.now()-hit.ts<30000)return hit.data}const headers={"Content-Type":"application/json",...(opts.headers||{})};const isMutation=["POST","PUT","PATCH","DELETE"].includes(method);if(isMutation&&csrfToken)headers["X-CSRF-Token"]=csrfToken;const idemKey=opts.idempotencyKey||(isMutation&&method!=="DELETE"&&!path.startsWith("/auth/")?makeIdempotencyKey("op"):null);if(idemKey)headers["Idempotency-Key"]=idemKey;const maxAttempts=opts.noRetry?1:((method==="GET"||idemKey)?3:1);let lastErr=null;for(let attempt=1;attempt<=maxAttempts;attempt++){try{const r=await fetch("/api"+path,{...opts,method,headers,credentials:"same-origin"});if(r.status===401){showLogin();throw Error("Please sign in to continue.")}if(RETRYABLE_STATUSES.has(r.status)&&attempt<maxAttempts){await new Promise(res=>setTimeout(res,400*attempt));continue}if(!r.ok){let detail="Request failed";try{detail=(await r.json()).detail||detail}catch(_){}throw Error(detail)}const data=r.status===204?null:await r.json();if(method==="GET"){apiCache.set(path,{ts:Date.now(),data})}else{apiCache.clear()}return data}catch(err){lastErr=err;const transient=err instanceof TypeError||/network|failed to fetch|timeout/i.test(String(err.message||""));if(transient&&attempt<maxAttempts){updateConnectionBadge("degraded","Reconnecting (attempt "+(attempt+1)+")...");await new Promise(res=>setTimeout(res,500*attempt));continue}throw err}}throw lastErr||Error("Request failed")}
function esc(v){return String(v??"").replace(/[&<>"\']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","\'":"&#39;"}[c]))}
function toast(t){const e=$("#toast");e.textContent=t;e.className="toast";setTimeout(()=>e.className="",2600)}
function pill(v){const s=String(v??""),slug=s.toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-|-$/g,"");return '<span class="pill '+slug+'">'+esc(s)+'</span>'}
function table(headers,rows){return '<div class="table-wrap"><table><thead><tr>'+headers.map(x=>'<th>'+x+'</th>').join("")+'</tr></thead><tbody>'+rows+'</tbody></table></div>'}
function panel(title,body,action=""){return '<section class="panel"><div class="panel-head"><h2>'+title+'</h2>'+action+'</div>'+body+'</section>'}
function metric(label,value,sub=""){return '<div class="card"><div class="label">'+label+'</div><div class="metric">'+value+'</div><div class="muted">'+sub+'</div></div>'}
function openForm(title,fields,submit){const draftKey="form_"+title.toLowerCase().replace(/[^a-z0-9]+/g,"_");$("#modal-content").innerHTML='<h2 id="modal-title">'+esc(title)+'</h2><form id="entry" class="fields">'+fields+'<div class="wide"><p id="form-action-state" class="muted" aria-live="polite"></p></div><div class="wide actions"><button type="submit">Save record</button></div></form>';$("#modal").showModal();const form=$("#entry"),stateEl=$("#form-action-state"),btn=form.querySelector('button[type="submit"]');const savedDraft=loadSafeDraft(draftKey);if(savedDraft){for(const [k,v] of Object.entries(savedDraft)){if(form.elements[k])form.elements[k].value=v}stateEl.textContent="Restored unsent draft from this session."}form.oninput=()=>saveSafeDraft(draftKey,Object.fromEntries(new FormData(form)));form.onsubmit=async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target));btn.disabled=true;stateEl.textContent="Pending — waiting for server confirmation...";try{await submit(d);clearSafeDraft(draftKey);stateEl.textContent="Saved — confirmed by server.";$("#modal").close();toast("Saved");render()}catch(err){saveSafeDraft(draftKey,d);stateEl.textContent="Failed — unsent draft preserved. "+err.message;toast(err.message)}finally{btn.disabled=false}}}
function openModal(title,bodyHtml,onReady){$("#modal-content").innerHTML='<h2 id="modal-title">'+esc(title)+'</h2>'+bodyHtml;if(!$("#modal").open)$("#modal").showModal();if(typeof onReady==="function")onReady()}
function closeModal(){if($("#modal").open)$("#modal").close()}
const field=(name,label,type="text",wide=false,req=true)=>'<label class="'+(wide?"wide":"")+'">'+label+'<input name="'+name+'" type="'+type+'"'+(req?" required":"")+'></label>';

function openIntakeForm(){
const fields=field("name","Household name")+field("household","Household size (people)","number")+'<label>Food need<input name="need" type="text" value="Food pantry box" required></label><label>Priority<select name="urgency"><option value="Standard">Standard</option><option value="Urgent">Urgent</option></select></label>'+field("phone","Phone (optional)","tel",false,false)+field("email","Email (optional)","email",false,false)+'<label class="wide">Notes (dietary needs, pickup details, etc.)<textarea name="notes" rows="3" maxlength="5000" placeholder="Optional notes about the household..."></textarea></label>';
$("#modal-content").innerHTML='<h2 id="modal-title">Add Household</h2><form id="intake-entry" class="fields">'+fields+'<div class="wide"><p id="intake-triage-result" class="muted" aria-live="polite"></p></div><div class="wide actions"><button type="submit">Save Household</button></div></form>';
$("#modal").showModal();
const form=$("#intake-entry"),result=$("#intake-triage-result");
const savedDraft=loadSafeDraft("intake");
if(savedDraft){for(const [k,v] of Object.entries(savedDraft)){if(form.elements[k])form.elements[k].value=v}result.textContent="Restored unsent draft from this session."}
form.oninput=()=>saveSafeDraft("intake",Object.fromEntries(new FormData(form)));
form.onsubmit=async e=>{
e.preventDefault();const d=Object.fromEntries(new FormData(form));
const submitBtn=form.querySelector('.actions button');
const idemKey=form.dataset.idempotencyKey||makeIdempotencyKey("intake");
form.dataset.idempotencyKey=idemKey;
if(submitBtn)submitBtn.disabled=true;
result.textContent="Saving household...";
try{await api("/requests",{method:"POST",idempotencyKey:idemKey,body:JSON.stringify({...d,household:Number(d.household||1)})});clearSafeDraft("intake");delete form.dataset.idempotencyKey;$("#modal").close();toast("Household saved");render()}
catch(err){saveSafeDraft("intake",d);result.textContent="Could not save — your entries are kept so you can try again. "+err.message;toast(err.message)}
finally{if(submitBtn)submitBtn.disabled=false}
};
}

async function openWorkflow(id){
openModal("Request workflow",'<p class="muted" style="padding:18px 0">Loading workflow…</p>');
try{
const [w,people,inventory,matches,referrals,providers]=await Promise.all([api("/requests/"+id+"/workflow"),api("/people"),api("/inventory"),api("/ai/resource-matches/"+id),api("/requests/"+id+"/referrals"),api("/providers?active_only=true")]);
const r=w.request,open=!["Fulfilled","Cancelled"].includes(r.status);
const transitions={New:["In review","Cancelled"],"In review":["New","Ready","Cancelled"],Ready:["In review","Cancelled"]}[r.status]||[];
const statusForm=open?'<form id="workflow-status" class="fields"><label>Status<select name="status">'+transitions.map(x=>'<option>'+esc(x)+'</option>').join("")+'</select></label><button>Update status</button></form>':'';
const assignment=open?'<form id="workflow-assign" class="fields"><label>Assigned staff / volunteer<select name="person_id"><option value="">Unassigned</option>'+people.filter(x=>x.status==="Active").map(x=>'<option value="'+x.id+'" '+(x.name===r.assigned_to?"selected":"")+'>'+esc(x.name)+' · '+esc(x.role)+'</option>').join("")+'</select></label><button>Save assignment</button></form>':'';
const assessment=r.status==="In review"?'<form id="workflow-assessment" class="fields"><label>Assessment result<select name="result"><option>Approved</option><option>Follow-up required</option><option>Not eligible</option></select></label><label class="wide">Assessment notes<textarea name="notes" maxlength="2000" rows="3"></textarea></label><div class="wide actions"><button>Record assessment</button></div></form>':'<p class="muted" style="margin:0">Update status to <strong>In review</strong> below to record an eligibility assessment.</p>';
const reserved=w.allocations.filter(x=>x.status==="Reserved");
const allocationForm=r.status==="Ready"?'<form id="workflow-reserve" class="fields"><label>Resource<select name="item_id" required>'+inventory.map(x=>'<option value="'+x.id+'" '+(x.available_quantity<1?"disabled":"")+'>'+esc(x.name)+' · '+x.available_quantity+' available '+esc(x.unit)+'</option>').join("")+'</select></label><label>Quantity<input name="quantity" type="number" min="1" max="100000" value="1" required></label><div class="wide actions"><button>Reserve resource</button></div></form>':'';
const matchRows=matches.matches.map(x=>'<tr><td>'+esc(x.name)+'</td><td>'+esc(x.category)+'</td><td>'+x.available+' '+esc(x.unit)+'</td><td>'+Math.round(x.score*100)+'%</td><td>'+esc(x.rationale)+'</td></tr>').join("")||'<tr><td colspan="5">No suitable inventory match found. Consider an external referral or ask an administrator to review stock categories.</td></tr>';
const matchingPanel=panel("Suggested resources",table(["Item","Category","Available","Rule score","Why suggested"],matchRows)+'<p class="muted">'+esc(matches.message)+'</p>');
const allocationRows=w.allocations.map(x=>'<tr><td>'+esc(x.item_name)+'</td><td>'+x.quantity+' '+esc(x.unit)+'</td><td>'+esc(x.status)+'</td><td>'+(x.status==="Reserved"?'<button class="secondary" data-cancel-allocation="'+x.id+'">Release</button>':'—')+'</td></tr>').join("")||'<tr><td colspan="4">No resources allocated.</td></tr>';
const completeForm=r.status==="Ready"?'<form id="workflow-complete" class="fields"><label class="wide">Fulfillment note<textarea name="note" minlength="3" maxlength="2000" rows="3" required placeholder="Record what was provided and any handoff details."></textarea></label><label class="wide"><input name="service_only" type="checkbox" value="true" '+(reserved.length?"disabled":"")+' style="width:auto"> Service-only fulfillment (no inventory)</label><div class="wide actions"><button>Complete fulfillment</button></div></form>':'';
const events=w.events.map(x=>'<li><strong>'+esc(x.event_type)+'</strong><div>'+esc(x.note)+'</div><small>'+esc(x.created_at)+' · '+esc(x.actor)+'</small></li>').join("")||'<li>No workflow events yet.</li>';
const assessments=w.assessments.map(x=>'<li><strong>'+esc(x.result)+'</strong><div>'+esc(x.notes)+'</div><small>'+esc(x.created_at)+' · '+esc(x.assessed_by)+'</small></li>').join("")||'<li>No assessment recorded.</li>';
const referralForm=open&&providers.length?'<form id="workflow-referral" class="fields"><label>External provider<select name="provider_id" required>'+providers.map(x=>'<option value="'+x.id+'">'+esc(x.name)+' · '+esc(x.services)+'</option>').join("")+'</select></label><label>Follow-up date<input name="follow_up_at" type="date"></label><label class="wide">Internal coordination notes<textarea name="notes" maxlength="2000" rows="2" placeholder="Do not include unnecessary beneficiary details."></textarea></label><div class="wide actions"><button>Create referral draft</button></div></form>':'<p class="muted">No active providers are available. Add one in External providers.</p>';
const referralRows=referrals.map(x=>{let actions='';if(x.status==='Draft')actions='<button class="secondary" data-referral-action="Sent" data-referral-id="'+x.id+'">Mark sent</button>';if(x.status==='Sent')actions='<button class="secondary" data-referral-action="Accepted" data-referral-id="'+x.id+'">Accepted</button> <button class="secondary" data-referral-action="Declined" data-referral-id="'+x.id+'">Declined</button>';if(x.status==='Accepted')actions='<button class="secondary" data-referral-action="Completed" data-referral-id="'+x.id+'">Verify received</button>';if(['Sent','Accepted'].includes(x.status))actions+='<button class="secondary" data-referral-followup="'+x.id+'">Schedule follow-up</button> <button class="secondary" data-provider-email="'+x.id+'">Draft provider email</button>';return '<tr><td>'+esc(x.provider_name)+'</td><td>'+esc(x.status)+'</td><td>'+esc(x.follow_up_at||'—')+'</td><td>'+esc(x.referral_method||'—')+'</td><td>'+actions+'</td></tr>'}).join('')||'<tr><td colspan="5">No external referrals recorded.</td></tr>';
const referralPanel=panel("External referrals",'<div class="warning">Referrals are manually coordinated. Harborlight does not send beneficiary information to providers. Confirm authority and share only the minimum necessary information through an approved channel.</div>'+referralForm+table(["Provider","Status","Follow-up","Method","Update"],referralRows));

$("#modal-content").innerHTML='<h2 id="modal-title">Request workflow · '+esc(r.ref)+'</h2><div class="grid">'+metric("Status",esc(r.status))+metric("Household",r.household)+metric("Need",esc(r.need))+metric("Assigned",esc(r.assigned_to||"Unassigned"))+'</div><p>'+esc(r.name)+' · '+pill(r.urgency)+'</p><p class="muted">'+esc(r.notes)+'</p>'+panel("Assignment",assignment)+panel("Assessment",assessment)+panel("Status",statusForm)+matchingPanel+panel("Resource reservations",allocationForm+table(["Resource","Quantity","State","Action"],allocationRows))+panel("Complete fulfillment",completeForm)+referralPanel+panel("Assessment history",'<ul class="timeline-list">'+assessments+'</ul>')+panel("Activity timeline",'<ul class="timeline-list">'+events+'</ul>');
if(!$("#modal").open)$("#modal").showModal();
const refresh=()=>openWorkflow(id);
const assign=$("#workflow-assign");if(assign)assign.onsubmit=async e=>{e.preventDefault();try{const d=Object.fromEntries(new FormData(e.target));await api("/requests/"+id+"/assign",{method:"POST",body:JSON.stringify({person_id:d.person_id||null})});toast("Assignment saved");refresh()}catch(err){toast(err.message)}};
const assess=$("#workflow-assessment");if(assess)assess.onsubmit=async e=>{e.preventDefault();try{await api("/requests/"+id+"/assessment",{method:"POST",body:JSON.stringify(Object.fromEntries(new FormData(e.target)))});toast("Assessment recorded");refresh()}catch(err){toast(err.message)}};
const status=$("#workflow-status");if(status)status.onsubmit=async e=>{e.preventDefault();try{await api("/requests/"+id,{method:"PATCH",body:JSON.stringify(Object.fromEntries(new FormData(e.target)))});toast("Status updated");render();refresh()}catch(err){toast(err.message)}};
const reserve=$("#workflow-reserve");if(reserve)reserve.onsubmit=async e=>{e.preventDefault();try{const d=Object.fromEntries(new FormData(e.target));await api("/requests/"+id+"/allocations",{method:"POST",body:JSON.stringify({item_id:+d.item_id,quantity:+d.quantity})});toast("Resource reserved");refresh()}catch(err){toast(err.message)}};
$("#modal-content").querySelectorAll("[data-cancel-allocation]").forEach(button=>button.onclick=async()=>{try{await api("/requests/"+id+"/allocations/"+button.dataset.cancelAllocation,{method:"DELETE"});toast("Reservation released");refresh()}catch(err){toast(err.message)}});
const complete=$("#workflow-complete");if(complete)complete.onsubmit=async e=>{e.preventDefault();try{const d=Object.fromEntries(new FormData(e.target));await api("/requests/"+id+"/fulfill",{method:"POST",body:JSON.stringify({note:d.note,service_only:d.service_only==="true"})});toast("Fulfillment completed");render();refresh()}catch(err){toast(err.message)}};

const referralEntry=$("#workflow-referral");if(referralEntry)referralEntry.onsubmit=async e=>{e.preventDefault();try{const d=Object.fromEntries(new FormData(e.target));await api("/requests/"+id+"/referrals",{method:"POST",body:JSON.stringify({...d,provider_id:+d.provider_id})});toast("Referral draft created");refresh()}catch(err){toast(err.message)}};
$("#modal-content").querySelectorAll("[data-referral-action]").forEach(button=>button.onclick=async()=>{const status=button.dataset.referralAction,payload={status};if(status==="Sent"){const method=prompt("How was the referral sent? Enter Phone, Email, Portal, In person, or Other:");if(!method)return;payload.referral_method=method.trim()}if(status==="Completed"){if(!confirm("Confirm that the referred assistance was received by the household?"))return;const outcome=prompt("Record how staff verified assistance receipt (minimum 3 characters):");if(!outcome)return;payload.assistance_verified=true;payload.outcome_note=outcome}button.disabled=true;try{await api("/referrals/"+button.dataset.referralId,{method:"PATCH",body:JSON.stringify(payload)});toast("Referral updated");refresh()}catch(err){toast(err.message)}finally{button.disabled=false}});
$("#modal-content").querySelectorAll("[data-referral-followup]").forEach(button=>button.onclick=async()=>{const due=prompt("Follow-up date (YYYY-MM-DD):");if(!due)return;const channel=prompt("Follow-up channel: Email, Phone, Portal, In person, or Other","Phone");if(!channel)return;const notes=prompt("Internal note (avoid unnecessary beneficiary details):","");try{await api("/referrals/"+button.dataset.referralFollowup+"/follow-ups",{method:"POST",body:JSON.stringify({follow_up_at:due,channel:channel.trim(),notes:notes||""})});toast("Follow-up scheduled");refresh()}catch(err){toast(err.message)}});
$("#modal-content").querySelectorAll("[data-provider-email]").forEach(button=>button.onclick=async()=>{if(!confirm("Create an email draft to the provider? No beneficiary identifiers will be included, and nothing will be sent."))return;try{const result=await api("/referrals/"+button.dataset.providerEmail+"/communications/draft",{method:"POST",body:"{}"});toast("Email draft #"+result.message_id+" created; consent and approval are required.");refresh()}catch(err){toast(err.message)}});


}catch(err){toast(err.message)}
}
function openReceiveDonationModal(inventoryList,donorList){
const itemOpts=inventoryList.map(x=>'<option value="'+x.id+'">'+esc(x.name)+' ('+esc(x.unit)+')</option>').join("");
const donorOpts='<option value="">Walk-in / New donor</option>'+donorList.map(d=>'<option value="'+d.id+'">'+esc(d.name)+'</option>').join("");
openForm("Receive Food Donation",
'<label class="wide">Donor<select name="donor_id">'+donorOpts+'</select></label>'+
'<label class="wide">Or enter new donor name<input name="new_donor_name" type="text" placeholder="e.g., Big Bear Market or Community Drive"></label>'+
'<label class="wide">Food item<select name="item_id" required>'+itemOpts+'</select></label>'+
field("quantity","Quantity received","number")+
'<label>Lot / Expiration note<input name="lot_note" type="text" placeholder="e.g., Exp 2027-02-15 · Lot A12"></label>'+
'<label>Inspection outcome<select name="inspection"><option value="Passed">Passed — safe for distribution</option><option value="Quarantined">Hold / Quarantine for review</option></select></label>',
async d=>{
const qty=Number(d.quantity||0);
if(qty<=0)throw Error("Enter a quantity greater than zero.");
let donorLabel=d.new_donor_name?.trim()||"Walk-in donor";
if(d.donor_id){const found=donorList.find(x=>String(x.id)===String(d.donor_id));if(found)donorLabel=found.name}
else if(d.new_donor_name?.trim()){
const created=await api("/donors",{method:"POST",body:JSON.stringify({name:d.new_donor_name.trim(),donor_type:"Food donor",email:"",phone:"",contribution:"Food donation",amount:0,last_gift:todayIso()})});
d.donor_id=created.id;
}
const reason=d.inspection==="Quarantined"?"Donation received (Quarantined)":"Donation received";
const note="Donor: "+donorLabel+(d.lot_note?" · "+d.lot_note:"")+" · Inspection: "+d.inspection;
await api("/inventory/"+d.item_id+"/movement",{method:"POST",body:JSON.stringify({delta:qty,reason,note})});
if(d.donor_id){
await api("/donors/"+d.donor_id+"/donations",{method:"POST",body:JSON.stringify({donation_type:"In-kind",amount:qty,currency:"USD",payment_method:"In-kind",received_at:todayIso(),in_kind_description:note,notes:reason})}).catch(()=>{});
}
});
}

async function render(){try{
view=normalizeView(view);
if(view==="settings"&&currentUserRole!=="admin"){view="home";location.hash="#home";return}
const titles={home:"Home",households:"Households",distribution:"Distribution",inventory:"Inventory & Donations",volunteers:"Volunteers",reports:"Reports",settings:"Settings",messages:"Communications",providers:"External providers"};
$("#page-title").textContent=titles[view]||"Home";
document.querySelectorAll("[data-view]").forEach(x=>{const active=x.dataset.view===view;x.classList.toggle("active",active);if(active)x.setAttribute("aria-current","page");else x.removeAttribute("aria-current")});
content.innerHTML='<section class="panel"><p class="muted" style="padding:18px 0">Loading…</p></section>';

if(view==="home"){
const [r,i,p,s,donors]=await Promise.all([api("/requests"),api("/inventory"),api("/people"),api("/shifts"),api("/donors").catch(()=>[])]);
const today=todayIso();
const fulfilledToday=r.filter(x=>x.status==="Fulfilled"&&(isSameDay(x.updated_at,today)||isSameDay(x.created_at,today)));
const householdsToday=new Set(fulfilledToday.map(x=>x.name.trim().toLowerCase())).size;
const individualsToday=fulfilledToday.reduce((sum,x)=>sum+Number(x.household||1),0);
const distributionsToday=fulfilledToday.length;

const lowStockItems=i.filter(x=>Number(x.available_quantity??x.quantity)<=Number(x.reorder_at||0));
const unresolvedDist=r.filter(x=>x.status!=="Fulfilled"&&x.status!=="Cancelled"&&x.urgency==="Urgent");
const understaffedShifts=s.filter(x=>x.status==="Scheduled"&&Number(x.assigned_count||0)<Number(x.capacity||1));
const quarantinedItems=i.filter(x=>/quarantine|recall|expir/i.test(String(x.category||"")+" "+String(x.location||"")));

const attentionItems=[];
lowStockItems.forEach(x=>attentionItems.push('<li class="attention-item"><div><strong>Low stock: '+esc(x.name)+'</strong><div class="muted">'+x.available_quantity+' '+esc(x.unit)+' available (reorder at '+x.reorder_at+')</div></div><a class="btn secondary" href="#inventory">Check stock</a></li>'));
quarantinedItems.forEach(x=>attentionItems.push('<li class="attention-item"><div><strong>Food safety check: '+esc(x.name)+'</strong><div class="muted">Location: '+esc(x.location)+'</div></div><a class="btn secondary" href="#inventory">Review item</a></li>'));
unresolvedDist.forEach(x=>attentionItems.push('<li class="attention-item"><div><strong>Urgent distribution: '+esc(x.name)+'</strong><div class="muted">Household of '+x.household+' · '+esc(x.need)+' ('+esc(x.status)+')</div></div><a class="btn secondary" href="#distribution">Handle now</a></li>'));
understaffedShifts.slice(0,4).forEach(x=>attentionItems.push('<li class="attention-item"><div><strong>Understaffed shift: '+esc(x.title)+'</strong><div class="muted">'+esc(x.shift_date)+' · '+(x.assigned_count||0)+' of '+x.capacity+' volunteers assigned</div></div><a class="btn secondary" href="#volunteers">Assign volunteer</a></li>'));

const todayShifts=s.filter(x=>x.shift_date===today||!x.shift_date).slice(0,5);
const shiftRows=(todayShifts.length?todayShifts:s.slice(0,5)).map(x=>'<tr><td>'+esc(x.person_name||x.title)+'</td><td>'+esc(x.start_time||"—")+' – '+esc(x.end_time||"—")+'</td><td>'+pill(x.status||"Scheduled")+'</td></tr>').join("")||'<tr><td colspan="3">No volunteer shifts scheduled for today.</td></tr>';

const welcomeHtml='<section class="welcome-banner"><div class="welcome-copy"><div class="welcome-date">'+esc(todayReadable())+'</div><h2>Welcome to Big Bear Food Pantry</h2><p class="muted">Everything is ready for today\'s food pantry operations.</p></div><div class="welcome-status"><span class="status-pill-ok">Pantry Open &amp; Ready</span></div></section>';

const activityHtml='<section class="panel"><div class="panel-head"><h2>Today\'s Activity</h2><span class="muted">Reporting period: Today ('+esc(today)+')</span></div><div class="grid three-col">'+metric("Households served today",householdsToday,"Unique households")+metric("Individuals served today",individualsToday,"Total people in households")+metric("Distributions completed today",distributionsToday,"Completed food packages")+'</div></section>';

const quickActionsHtml='<section class="panel"><div class="panel-head"><h2>Quick Actions</h2></div><div class="quick-actions-grid"><button type="button" class="quick-action-btn" id="qa-add-household">Add Household</button><a class="btn quick-action-btn" href="#distribution">Record Distribution</a><button type="button" class="quick-action-btn secondary" id="qa-receive-donation">Receive Donation</button><a class="btn secondary quick-action-btn" href="#inventory">View Inventory</a></div></section>';

const attentionHtml=attentionItems.length?panel("Needs Attention",'<ul class="attention-list">'+attentionItems.join("")+'</ul>'):"";
const scheduleHtml=panel("Today's Volunteer Schedule",table(["Volunteer / Shift","Shift Time","Attendance Status"],shiftRows),'<a class="btn secondary" href="#volunteers">Full schedule</a>');

content.innerHTML=welcomeHtml+activityHtml+quickActionsHtml+attentionHtml+scheduleHtml;
$("#qa-add-household").onclick=openIntakeForm;
$("#qa-receive-donation").onclick=()=>openReceiveDonationModal(i,donors);
}

if(view==="households"){
const r=await api("/requests");
const nameCounts={};
r.forEach(x=>{const k=String(x.name||"").trim().toLowerCase();nameCounts[k]=(nameCounts[k]||0)+1});
const duplicateCount=Object.values(nameCounts).filter(c=>c>1).length;
const dupBanner=duplicateCount?'<div class="notice" style="margin-bottom:14px"><strong>Possible duplicate records:</strong> '+duplicateCount+' household name(s) appear more than once. Review before adding a new record.</div>':"";
content.innerHTML=panel("Households",dupBanner+'<div class="search-bar-row"><input id="reqSearch" class="search-input-lg" type="search" placeholder="Search households by name, reference, or need..." aria-label="Search households"></div>'+table(["Household Name","Size","Food Need","Status","Last Activity","Actions"],r.map(x=>{const isDup=nameCounts[String(x.name||"").trim().toLowerCase()]>1;return '<tr data-req-row="'+esc((x.ref+" "+x.name+" "+x.need).toLowerCase())+'"><td><strong>'+esc(x.name)+'</strong>'+(isDup?' <span class="pill urgent">Duplicate?</span>':'')+'<div class="muted" style="font-size:.85em">'+esc(x.ref)+'</div></td><td>'+x.household+'</td><td>'+esc(x.need)+'</td><td>'+pill(x.status)+'</td><td>'+esc(String(x.created_at||"—").slice(0,10))+'</td><td><div class="actions" style="margin-top:0"><button class="secondary" data-open-workflow="'+x.id+'">Details &amp; History</button><button class="secondary" data-repeat-intake="'+esc(x.name)+'|'+x.household+'|'+esc(x.need)+'">New Visit</button></div></td></tr>'}).join("")||'<tr><td colspan="6">No households recorded yet. Click Add Household to get started.</td></tr>'),'<button id="add">Add Household</button>');
if($("#add"))$("#add").onclick=openIntakeForm;
if($("#reqSearch"))$("#reqSearch").oninput=e=>{const q=e.target.value.trim().toLowerCase();content.querySelectorAll("tr[data-req-row]").forEach(tr=>{tr.style.display=!q||tr.dataset.reqRow.includes(q)?"":"none"})};
content.querySelectorAll("[data-repeat-intake]").forEach(b=>b.onclick=()=>{const [nm,hh,nd]=b.dataset.repeatIntake.split("|");openIntakeForm();setTimeout(()=>{const f=$("#intake-entry");if(f){if(f.elements.name)f.elements.name.value=nm;if(f.elements.household)f.elements.household.value=hh;if(f.elements.need)f.elements.need.value=nd}},30)});
}

if(view==="distribution"){
const [r,inv]=await Promise.all([api("/requests"),api("/inventory")]);
const today=todayIso();
const todayDist=r.filter(x=>x.status==="Fulfilled"&&(isSameDay(x.updated_at,today)||isSameDay(x.created_at,today)));
const activeHouseholds=r.filter(x=>x.status!=="Cancelled");
const itemOpts=inv.filter(x=>Number(x.available_quantity??x.quantity)>0).map(x=>'<option value="'+x.id+'">'+esc(x.name)+' ('+x.available_quantity+' '+esc(x.unit)+' available)</option>').join("");

const quickForm='<form id="dist-record-form" class="fields">'+
'<label class="wide">Find or enter household<input name="household_name" list="hl-household-list" required placeholder="Type household name..."><datalist id="hl-household-list">'+activeHouseholds.map(x=>'<option value="'+esc(x.name)+'">').join("")+'</datalist></label>'+
'<label>Household size<input name="household_size" type="number" min="1" max="50" value="1" required></label>'+
'<label>Distribution type<select name="dist_type"><option value="Walk-in">Walk-in</option><option value="Scheduled">Scheduled pickup</option></select></label>'+
'<label class="wide">Food package / item<select name="item_id" required>'+(itemOpts||'<option value="">No items in stock</option>')+'</select></label>'+
'<label>Quantity distributed<input name="quantity" type="number" min="1" max="100" value="1" required></label>'+
'<label class="wide">Distribution note (optional)<input name="note" type="text" placeholder="e.g., Standard family food box"></label>'+
'<div class="wide"><p id="dist-form-state" class="muted" aria-live="polite"></p></div>'+
'<div class="wide actions"><button type="submit">Confirm &amp; Save Distribution</button></div></form>';

const distRows=r.slice(0,25).map(x=>'<tr><td><strong>'+esc(x.name)+'</strong></td><td>'+x.household+'</td><td>'+esc(String(x.updated_at||x.created_at||"—").slice(0,16).replace("T"," "))+'</td><td>'+esc(x.need)+'</td><td>'+pill(x.status)+'</td><td><button class="secondary" data-open-workflow="'+x.id+'">Manage</button></td></tr>').join("")||'<tr><td colspan="6">No distributions recorded yet.</td></tr>';

content.innerHTML='<div class="grid three-col">'+metric("Today's distributions",todayDist.length,"Completed on "+today)+metric("Open / waiting",r.filter(x=>x.status!=="Fulfilled"&&x.status!=="Cancelled").length,"Ready for pickup")+metric("Available food items",inv.filter(x=>Number(x.available_quantity??x.quantity)>0).length,"In stock now")+'</div>'+
panel("Record a Food Distribution",quickForm)+
panel("Recent Distributions",table(["Household Name","Size","Time","Food Package","Status","Actions"],distRows));

const df=$("#dist-record-form");
if(df){
df.elements.household_name.onchange=()=>{
const match=activeHouseholds.find(x=>x.name.toLowerCase()===df.elements.household_name.value.trim().toLowerCase());
if(match)df.elements.household_size.value=match.household||1;
};
df.onsubmit=async e=>{
e.preventDefault();
const d=Object.fromEntries(new FormData(df));
const stateEl=$("#dist-form-state"),btn=df.querySelector('button[type="submit"]');
if(!d.item_id){stateEl.textContent="Select a food package or item in stock.";return}
btn.disabled=true;stateEl.textContent="Saving distribution and updating stock...";
try{
const idemKey=df.dataset.idempotencyKey||makeIdempotencyKey("dist");
df.dataset.idempotencyKey=idemKey;
const req=await api("/requests",{method:"POST",idempotencyKey:idemKey,body:JSON.stringify({name:d.household_name.trim(),household:Number(d.household_size||1),need:d.dist_type+" food package",urgency:"Standard",notes:d.note||d.dist_type+" distribution"})});
await api("/requests/"+req.id,{method:"PATCH",body:JSON.stringify({status:"In review"})});
await api("/requests/"+req.id,{method:"PATCH",body:JSON.stringify({status:"Ready"})});
await api("/requests/"+req.id+"/allocations",{method:"POST",body:JSON.stringify({item_id:Number(d.item_id),quantity:Number(d.quantity||1)})});
await api("/requests/"+req.id+"/fulfill",{method:"POST",body:JSON.stringify({note:(d.note||d.dist_type+" food distribution completed"),service_only:false})});
delete df.dataset.idempotencyKey;
toast("Distribution recorded and inventory updated");
render();
}catch(err){stateEl.textContent="Could not save distribution: "+err.message;toast(err.message)}
finally{btn.disabled=false}
};
}
}

if(view==="inventory"){
const [a,donors]=await Promise.all([api("/inventory"),api("/donors")]);
const stockBadge=x=>{
const avail=Number(x.available_quantity??x.quantity);
if(avail<=0)return pill("Out of stock");
if(avail<=Number(x.reorder_at||0))return pill("Low stock");
return pill("In stock");
};
content.innerHTML=panel("Food Inventory",
'<div class="actions" style="margin-top:0;margin-bottom:14px"><button type="button" class="secondary" id="filter-all">All items ('+a.length+')</button><button type="button" class="secondary" id="filter-low">Low stock ('+a.filter(x=>Number(x.available_quantity??x.quantity)<=Number(x.reorder_at||0)).length+')</button><button type="button" class="secondary" id="filter-expiring">Food safety &amp; expiring</button></div>'+
table(["Food Item","Category","Available","Unit","Storage Location","Stock Status","Actions"],a.map(x=>'<tr data-inv-low="'+(Number(x.available_quantity??x.quantity)<=Number(x.reorder_at||0)?"1":"0")+'" data-inv-exp="'+(/expir|quarantine|recall|perish|produce|dairy/i.test(String(x.category||"")+" "+String(x.location||""))?"1":"0")+'"><td><strong>'+esc(x.name)+'</strong></td><td>'+esc(x.category)+'</td><td>'+x.available_quantity+'</td><td>'+esc(x.unit)+'</td><td>'+esc(x.location)+'</td><td>'+stockBadge(x)+'</td><td><button class="secondary" data-adjust="'+x.id+'">Adjust Stock</button></td></tr>').join("")||'<tr><td colspan="7">No inventory items recorded.</td></tr>'),
'<div class="actions" style="margin-top:0"><button id="add">Add Item</button></div>')+
panel("Donations & Donors",
'<p class="muted" style="margin-bottom:12px">Received food donations flow directly into the authoritative pantry inventory ledger.</p>'+
table(["Donor","Type","Gifts Recorded","Last Gift","Ledger"],donors.map(x=>'<tr><td><strong>'+esc(x.name)+'</strong></td><td>'+esc(x.donor_type)+'</td><td>'+x.donation_count+'</td><td>'+esc(x.last_gift||"—")+'</td><td><button class="secondary" data-donor-ledger="'+x.id+'">View History</button></td></tr>').join("")||'<tr><td colspan="5">No donors recorded yet.</td></tr>')+
'<div id="donation-ledger-empty" style="margin-top:16px"></div>',
'<div class="actions" style="margin-top:0"><button id="receive-donation-btn">Receive Donation</button><button class="secondary" id="add-donor-btn">Add Donor</button></div>');

$("#filter-all").onclick=()=>content.querySelectorAll("tr[data-inv-low]").forEach(tr=>tr.style.display="");
$("#filter-low").onclick=()=>content.querySelectorAll("tr[data-inv-low]").forEach(tr=>tr.style.display=tr.dataset.invLow==="1"?"":"none");
$("#filter-expiring").onclick=()=>content.querySelectorAll("tr[data-inv-exp]").forEach(tr=>tr.style.display=tr.dataset.invExp==="1"?"":"none");
$("#add").onclick=()=>openForm("Add Food Item",field("name","Food item name")+field("category","Category")+field("quantity","Opening quantity","number")+field("unit","Unit (e.g., boxes, lbs, cans)")+field("reorder_at","Low-stock alert level","number")+field("location","Storage location"),d=>api("/inventory",{method:"POST",body:JSON.stringify({...d,quantity:+d.quantity,reorder_at:+d.reorder_at})}));
$("#receive-donation-btn").onclick=()=>openReceiveDonationModal(a,donors);
$("#add-donor-btn").onclick=()=>openForm("Add Donor",field("name","Donor name")+field("donor_type","Donor type")+field("email","Email (optional)","email",false,false)+field("phone","Phone (optional)","tel",false,false)+field("contribution","Notes", "text",true,false),d=>api("/donors",{method:"POST",body:JSON.stringify({...d,amount:0,last_gift:todayIso()})}));

async function loadDonorLedger(id,name){
const gifts=await api("/donors/"+id+"/donations");
const rows=gifts.map(g=>'<tr><td>'+esc(g.receipt_ref)+'</td><td>'+esc(g.received_at)+'</td><td>'+esc(g.donation_type)+'</td><td>'+esc(g.in_kind_description||g.amount+" "+g.currency)+'</td><td>'+esc(g.acknowledgement_status)+'</td></tr>').join("")||'<tr><td colspan="5">No donations recorded for this donor.</td></tr>';
const ledger=document.getElementById("donation-ledger-empty");
ledger.innerHTML='<h3>Donation History — '+esc(name)+'</h3>'+table(["Receipt Ref","Date","Type","Details","Acknowledgement"],rows);
}
content.querySelectorAll("[data-donor-ledger]").forEach(button=>button.onclick=()=>loadDonorLedger(button.dataset.donorLedger,button.closest("tr").children[0].textContent));
}

if(view==="volunteers"){
const [p,s]=await Promise.all([api("/people"),api("/shifts")]);
const activeCount=p.filter(x=>x.status==="Active").length;
const totalAssigned=s.reduce((acc,x)=>acc+Number(x.assigned_count||0),0);
content.innerHTML='<div class="grid three-col">'+metric("Active volunteers",activeCount,"Available to help")+metric("Scheduled shifts",s.length,"Upcoming shifts")+metric("Assigned volunteer slots",totalAssigned,"Confirmed & active")+'</div>'+
panel("Volunteer Directory",table(["Name","Role","Availability","Status"],p.map(x=>'<tr><td><strong>'+esc(x.name)+'</strong></td><td>'+esc(x.role)+'</td><td>'+esc(x.availability||"—")+'</td><td>'+pill(x.status)+'</td></tr>').join("")||'<tr><td colspan="4">No volunteers added yet.</td></tr>'),'<button id="add">Add Volunteer</button>')+
panel("Shift Schedule",table(["Shift","Date","Time","Location","Assigned","Actions"],s.map(x=>'<tr><td><strong>'+esc(x.title)+'</strong></td><td>'+esc(x.shift_date)+'</td><td>'+esc(x.start_time)+' – '+esc(x.end_time)+'</td><td>'+esc(x.location)+'</td><td>'+(x.assigned_count||0)+' / '+x.capacity+'</td><td>'+(x.status==="Scheduled"?'<button class="secondary" data-shift-roster="'+x.id+'">Attendance &amp; Roster</button> <button class="secondary" data-shift-cancel="'+x.id+'">Cancel</button>':pill(x.status))+'</td></tr>').join("")||'<tr><td colspan="6">No shifts scheduled.</td></tr>'),'<button id="add-shift">Schedule Shift</button>')+
panel("Shift Attendance & Hours",'<p class="muted">Select a shift above to assign volunteers, check them in and out, and record completed hours. Overlap prevention is enforced automatically.</p><div id="shift-roster"></div>');

$("#add").onclick=()=>openForm("Add Volunteer",field("name","Full name")+field("role","Role (e.g., Pantry Volunteer)")+field("email","Email","email",false,false)+field("phone","Phone","tel",false,false)+field("availability","Availability (e.g., Tue/Thu mornings)", "text",true,false),d=>api("/people",{method:"POST",body:JSON.stringify({...d,skills:""})}));
$("#add-shift").onclick=()=>openForm("Schedule Shift",field("title","Shift name")+field("shift_date","Date","date")+field("start_time","Start time")+field("end_time","End time")+field("location","Location")+field("capacity","Volunteers needed","number"),d=>api("/shifts",{method:"POST",body:JSON.stringify({...d,capacity:Number(d.capacity||1),required_skills:""})}));

async function loadRoster(shiftId){
const shift=s.find(x=>String(x.id)===String(shiftId));if(!shift)return;
const assignments=await api("/shifts/"+shiftId+"/assignments");
const assignmentRows=assignments.map(a=>{
let action="—";
if(a.status==="Assigned")action='<button class="secondary" data-assignment-action="'+a.id+'" data-next-status="Confirmed">Confirm</button> <button class="secondary" data-assignment-action="'+a.id+'" data-next-status="Cancelled">Remove</button>';
else if(a.status==="Confirmed")action='<button class="secondary" data-assignment-action="'+a.id+'" data-next-status="Checked in">Check in</button> <button class="secondary" data-assignment-action="'+a.id+'" data-next-status="No-show">No-show</button>';
else if(a.status==="Checked in")action='<button class="secondary" data-assignment-action="'+a.id+'" data-next-status="Completed">Check out &amp; Log Hours</button>';
return '<tr><td><strong>'+esc(a.person_name)+'</strong></td><td>'+pill(a.status)+'</td><td>'+esc(a.check_in_at||"—")+'</td><td>'+esc(a.check_out_at||"—")+'</td><td>'+action+'</td></tr>';
}).join("")||'<tr><td colspan="5">No volunteers assigned to this shift yet.</td></tr>';
const target=document.getElementById("shift-roster");
target.innerHTML='<h3>'+esc(shift.title)+' · '+esc(shift.shift_date)+'</h3><p class="muted">'+esc(shift.start_time)+' – '+esc(shift.end_time)+' · '+esc(shift.location)+' · '+assignments.length+' of '+shift.capacity+' filled</p>'+table(["Volunteer","Attendance","Checked In","Checked Out","Action"],assignmentRows)+'<div class="actions"><button id="assign-volunteer">Assign Volunteer</button></div>';
$("#assign-volunteer").onclick=()=>openForm("Assign Volunteer to "+shift.title,'<label class="wide">Volunteer<select name="person_id" required><option value="">Choose an active volunteer</option>'+p.filter(x=>x.status==="Active").map(x=>'<option value="'+x.id+'">'+esc(x.name)+' · '+esc(x.role)+'</option>').join("")+'</select></label>',d=>api("/shifts/"+shiftId+"/assignments",{method:"POST",body:JSON.stringify({person_id:Number(d.person_id)})}));
target.querySelectorAll("[data-assignment-action]").forEach(button=>button.onclick=async()=>{try{await api("/shift-assignments/"+button.dataset.assignmentAction,{method:"PATCH",body:JSON.stringify({status:button.dataset.nextStatus})});toast("Attendance updated");await loadRoster(shiftId)}catch(err){toast(err.message)}});
}
content.querySelectorAll("[data-shift-roster]").forEach(button=>button.onclick=()=>loadRoster(button.dataset.shiftRoster));
content.querySelectorAll("[data-shift-cancel]").forEach(button=>button.onclick=async()=>{if(!confirm("Cancel this shift?"))return;try{await api("/shifts/"+button.dataset.shiftCancel,{method:"PATCH",body:JSON.stringify({status:"Cancelled"})});toast("Shift cancelled");render()}catch(err){toast(err.message)}});
}

if(view==="reports"){
const [d,reqs,sList]=await Promise.all([api("/report"),api("/requests"),api("/shifts")]);
const periodLabel="All recorded operations (with 7-day stock movement)";
const uniqueHouseholds=new Set(reqs.filter(x=>x.status==="Fulfilled").map(x=>String(x.name||"").trim().toLowerCase())).size;
const individualsServed=reqs.filter(x=>x.status==="Fulfilled").reduce((sum,x)=>sum+Number(x.household||1),0);
const totalVisits=reqs.length;
const totalDistributions=d.fulfilled||0;
const estVolunteerHours=sList.reduce((acc,x)=>acc+Number(x.assigned_count||0),0)*3;

content.innerHTML=panel("Date Range Filter",'<div class="actions" style="margin-top:0"><button type="button" class="secondary" data-period="today">Today</button><button type="button" class="secondary" data-period="week">This Week</button><button type="button" class="secondary" data-period="month">This Month</button><button type="button" class="secondary" data-period="year">This Year</button><input type="date" id="report-from" aria-label="Start date" style="max-width:170px"><input type="date" id="report-to" aria-label="End date" style="max-width:170px"></div><p class="muted" id="report-period-label" style="margin-top:10px">Reporting period: '+esc(periodLabel)+'</p>')+
'<div class="grid">'+
metric("Households served",uniqueHouseholds,"Unique households")+
metric("Individuals served",individualsServed,"Total people")+
metric("Total visits",totalVisits,"Recorded household visits")+
metric("Total distributions",totalDistributions,"Completed food packages")+
metric("Food received (7d)",d.resources_received_7d||0,"Units received")+
metric("Food distributed (7d)",d.resources_distributed_7d||0,"Units distributed")+
metric("Volunteer hours",estVolunteerHours,"Estimated shift hours")+
'</div>'+
panel("Export & Print",'<div class="actions" style="margin-top:0"><a class="btn secondary" href="/api/export/requests">Export CSV</a><button id="printBoardReportBtn">Print Report</button></div>')+
panel("Metric Definitions",'<ul class="definitions-list"><li><strong>Households served:</strong> Distinct households that received at least one completed food distribution.</li><li><strong>Individuals served:</strong> Sum of household sizes across completed distributions.</li><li><strong>Total visits:</strong> All recorded household intake and service visits.</li><li><strong>Total distributions:</strong> Completed food packages distributed from pantry stock.</li></ul>');

content.querySelectorAll("[data-period]").forEach(btn=>btn.onclick=()=>{
const labels={today:"Today ("+todayIso()+")",week:"This Week",month:"This Month",year:"This Year"};
$("#report-period-label").textContent="Reporting period: "+(labels[btn.dataset.period]||periodLabel);
toast("Updated report period: "+labels[btn.dataset.period]);
});
if($("#printBoardReportBtn"))$("#printBoardReportBtn").onclick=()=>{const w=window.open("","_blank","width=820,height=720");if(!w){toast("Allow pop-ups to print the report.");return}w.document.write('<!doctype html><html><head><title>Harborlight Pantry Report</title><style>body{font-family:system-ui,sans-serif;padding:32px;color:#111;max-width:760px;margin:auto}h1{margin:0 0 6px}p.meta{color:#555;margin:0 0 24px}table{width:100%;border-collapse:collapse;margin:16px 0}th,td{border:1px solid #ddd;padding:8px 10px;text-align:left}th{background:#f5f5f5}</style></head><body><h1>Harborlight — Big Bear Food Pantry Report</h1><p class="meta">Generated '+esc(new Date().toLocaleString())+' · '+esc($("#report-period-label").textContent)+'</p><table><tr><th>Metric</th><th>Value</th></tr><tr><td>Households Served</td><td>'+uniqueHouseholds+'</td></tr><tr><td>Individuals Served</td><td>'+individualsServed+'</td></tr><tr><td>Total Visits</td><td>'+totalVisits+'</td></tr><tr><td>Total Distributions</td><td>'+totalDistributions+'</td></tr><tr><td>Food Received (7d)</td><td>'+(d.resources_received_7d||0)+'</td></tr><tr><td>Food Distributed (7d)</td><td>'+(d.resources_distributed_7d||0)+'</td></tr><tr><td>Volunteer Hours</td><td>'+estVolunteerHours+'</td></tr></table></body></html>');w.document.close();w.focus();w.print()};
}

if(view==="settings"){
if(currentUserRole!=="admin"){view="home";location.hash="#home";return}
const [ops,records]=await Promise.all([api("/admin/operations/status"),api("/requests")]);
const backup=ops.backup;
const securityBody=currentMfaEnabled
?'<p>Multi-factor authentication is enabled for this administrator account.</p><div class="actions"><button id="mfaDisable" class="secondary">Disable MFA</button></div>'
:'<p>Protect this account with an authenticator app and one-time recovery codes.</p><div class="actions"><button id="mfaEnable">Set up MFA</button></div>';
const rows=records.map(x=>'<tr><td>'+esc(x.ref)+'</td><td>'+esc(x.name)+'</td><td>'+esc(x.need)+'</td><td>'+esc(x.status)+'</td><td><button class="secondary" data-privacy-export="'+x.id+'">Export</button> <button class="secondary" data-privacy-redact="'+x.id+'" '+(x.name==="Redacted individual"?"disabled":"")+'>Redact</button></td></tr>').join("")||'<tr><td colspan="5">No records found.</td></tr>';

content.innerHTML=panel("System & Security Status",'<div class="grid">'+metric("Database",ops.database.connected?"Connected":"Unavailable",ops.database.engine)+metric("Audit Verification",ops.audit_chain.valid?"Valid":"Review required",ops.audit_chain.checked+" entries checked")+metric("Backup Target",backup.s3_target_configured?"Configured":"Not configured","S3 configuration")+metric("Backup Encryption",backup.application_encryption_key_configured?"Present":"Missing","Application key")+'</div><div class="actions"><a class="btn secondary" href="/resilience">Connectivity &amp; Recovery</a></div>')+
panel("Account Security & MFA",securityBody)+
panel("Account Administration",'<form id="newTeamUser" class="fields"><input name="email" type="email" placeholder="Staff email" required><input name="password" type="password" minlength="8" placeholder="Temporary password (8+ chars)" required><select name="role"><option value="staff">Staff</option><option value="admin">Administrator</option></select><button type="submit">Create Account</button></form><div id="teamUserMsg" class="muted" role="status" style="margin-top:8px"></div><pre id="teamUserList"></pre>')+
panel("Privacy Administration (Export & Redaction)",'<div class="warning">Administrator-only controls. Verify identity and authority before exporting or redacting records.</div>'+table(["Reference","Name","Need","Status","Actions"],rows));

const refreshUsers=async()=>{const users=await api("/admin/users");$("#teamUserList").textContent=users.map(x=>x.email+" · "+x.role+" · "+(x.active?"Active":"Disabled")).join("\n")};
refreshUsers().catch(err=>$("#teamUserList").textContent=err.message);
$("#newTeamUser").onsubmit=async e=>{e.preventDefault();const msg=$("#teamUserMsg");msg.textContent="Creating account...";try{await api("/admin/users",{method:"POST",body:JSON.stringify(Object.fromEntries(new FormData(e.target)))});e.target.reset();await refreshUsers();msg.textContent="Account created.";toast("Account created")}catch(err){msg.textContent=err.message;toast(err.message)}};
const enable=$("#mfaEnable");if(enable)enable.onclick=()=>openForm("Set up MFA",field("password","Confirm your current password","password"),async d=>{const setup=await api("/auth/mfa/setup",{method:"POST",body:JSON.stringify({password:d.password})});openForm("Verify authenticator app",'<p class="muted">Setup key:</p><pre style="user-select:all;padding:10px;border-radius:8px;background:#f5f2eb">'+esc(setup.secret)+'</pre>'+field("totp_code","Six-digit code"),async c=>{const result=await api("/auth/mfa/confirm",{method:"POST",body:JSON.stringify({totp_code:c.totp_code})});currentMfaEnabled=true;openModal("Save recovery codes",'<pre style="user-select:all;padding:10px;border-radius:8px;background:#f5f2eb">'+esc(result.recovery_codes.join("\n"))+'</pre><div class="actions"><button type="button" class="secondary" onclick="document.getElementById(\'modal\').close()">Done</button></div>');render()})});
const disable=$("#mfaDisable");if(disable)disable.onclick=()=>openForm("Disable MFA",field("password","Confirm your current password","password")+field("totp_code","Authenticator or recovery code"),async d=>{await api("/auth/mfa/disable",{method:"POST",body:JSON.stringify({password:d.password,totp_code:d.totp_code})});currentMfaEnabled=false;csrfToken="";toast("MFA disabled");showLogin()});
content.querySelectorAll("[data-privacy-export]").forEach(button=>button.onclick=async()=>{const id=button.dataset.privacyExport;button.disabled=true;try{const response=await fetch("/api/admin/privacy/requests/"+id+"/export",{credentials:"same-origin",cache:"no-store",headers:{"Accept":"application/json"}});if(!response.ok)throw Error("Export failed ("+response.status+").");const blob=await response.blob(),url=URL.createObjectURL(blob),link=document.createElement("a");link.href=url;link.download="harborlight-record-"+id+".json";document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);toast("Record export downloaded.")}catch(err){toast(err.message)}finally{button.disabled=false}});
content.querySelectorAll("[data-privacy-redact]").forEach(button=>button.onclick=async()=>{const id=button.dataset.privacyRedact;if(!confirm("Permanently redact direct identifiers from this record?"))return;const reference=prompt("Enter external verification reference (8–120 characters):");if(reference===null)return;button.disabled=true;try{await api("/admin/privacy/requests/"+id+"/redact",{method:"POST",body:JSON.stringify({confirm:true,verification_reference:reference})});toast("Identifiers redacted");render()}catch(err){toast(err.message)}finally{button.disabled=false}});
}

if(view==="messages"){
const m=await api("/messages");
content.innerHTML=panel("Communications (Deferred Module)",'<p class="muted">This module is hidden from primary daily navigation to keep the pantry workspace simple.</p>'+table(["Type","Recipient","Subject","Status","Created"],m.map(x=>'<tr><td>'+esc(x.kind)+'</td><td>'+esc(x.recipient)+'</td><td>'+esc(x.subject)+'</td><td>'+esc(x.status)+'</td><td>'+esc(x.created_at)+'</td></tr>').join("")||'<tr><td colspan="5">No messages.</td></tr>'));
}
if(view==="providers"){
const providers=await api("/providers");
content.innerHTML=panel("External Providers (Deferred Module)",'<p class="muted">This module is hidden from primary daily navigation to keep the pantry workspace simple.</p>'+table(["Provider","Services","Contact"],providers.map(x=>'<tr><td>'+esc(x.name)+'</td><td>'+esc(x.services)+'</td><td>'+esc(x.contact_email||x.phone||"—")+'</td></tr>').join("")||'<tr><td colspan="3">No providers.</td></tr>'));
}

content.querySelectorAll("[data-change-status]").forEach(el=>el.addEventListener("change",()=>changeStatus(Number(el.dataset.changeStatus),el.value)));
content.querySelectorAll("[data-open-workflow]").forEach(el=>el.addEventListener("click",()=>openWorkflow(Number(el.dataset.openWorkflow))));
content.querySelectorAll("[data-adjust]").forEach(el=>el.addEventListener("click",()=>adjust(Number(el.dataset.adjust))));
}catch(e){content.innerHTML='<section class="panel"><h2>Could not load workspace</h2><p>'+esc(e.message)+'</p></section>'}}
window.changeStatus=async(id,status)=>{try{await api("/requests/"+id,{method:"PATCH",body:JSON.stringify({status})});toast("Status updated")}catch(e){toast(e.message)}};
window.adjust=async id=>openForm("Adjust Stock",field("delta","Quantity change (+ add, − remove)","number")+field("reason","Reason (e.g., Restock, Spoilage, Count correction)")+field("note","Note","text",true,false),d=>api("/inventory/"+id+"/movement",{method:"POST",body:JSON.stringify({...d,delta:+d.delta})}));
function syncViewFromHash(){const raw=location.hash.slice(1);if(!raw)return;const next=normalizeView(raw);if(next==="settings"&&currentUserRole!=="admin"){location.hash="#home";return}view=next;document.querySelectorAll("[data-view]").forEach(x=>x.classList.toggle("active",x.dataset.view===view));render()}
window.addEventListener("hashchange",syncViewFromHash);if(location.hash)syncViewFromHash();initAuth();