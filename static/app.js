const $=s=>document.querySelector(s), content=$("#content");let view="overview";
let csrfToken="",currentUserRole="";
function showLogin(){if(document.getElementById("hl-login"))return;const e=document.createElement("div");e.id="hl-login";e.innerHTML='<div style="position:fixed;inset:0;background:#101b25ee;z-index:9999;display:grid;place-items:center;padding:20px"><form id="hl-login-form" style="background:white;color:#20313b;padding:30px;border-radius:16px;width:min(420px,100%);display:grid;gap:14px"><h2>Harborlight sign in</h2><label>Email<input name="email" type="email" required autocomplete="username"></label><label>Password<input name="password" type="password" required autocomplete="current-password"></label><button type="submit">Sign in</button><div id="hl-login-error" role="alert"></div></form></div>';document.body.appendChild(e);document.getElementById("hl-login-form").onsubmit=async ev=>{ev.preventDefault();const d=Object.fromEntries(new FormData(ev.target));try{const r=await fetch("/api/auth/login",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify(d)});const j=await r.json();if(!r.ok)throw Error(j.detail||"Sign in failed");csrfToken=j.csrf_token;currentUserRole=j.role||"staff";e.remove();installLogout();render()}catch(err){document.getElementById("hl-login-error").textContent=err.message}}}
function installLogout(){if(document.getElementById("hl-logout"))return;const b=document.createElement("button");b.id="hl-logout";b.textContent="Sign out";b.onclick=async()=>{try{await api("/auth/logout",{method:"POST",body:"{}"})}finally{csrfToken="";b.remove();showLogin()}};document.querySelector("header")?.appendChild(b)}
async function initAuth(){try{const r=await fetch("/api/auth/me",{credentials:"same-origin"});const d=await r.json();if(!d.authenticated){showLogin();return}csrfToken=d.csrf_token||"";currentUserRole=d.role||"staff";installLogout();render()}catch(e){showLogin()}}
async function api(path,opts={}){const method=(opts.method||"GET").toUpperCase(),headers={"Content-Type":"application/json",...(opts.headers||{})};if(["POST","PUT","PATCH","DELETE"].includes(method)&&csrfToken)headers["X-CSRF-Token"]=csrfToken;const r=await fetch("/api"+path,{...opts,method,headers,credentials:"same-origin"});if(r.status===401){showLogin();throw Error("Please sign in to continue.")}if(!r.ok)throw Error((await r.json()).detail||"Request failed");return r.status===204?null:r.json()}
function esc(v){return String(v??"").replace(/[&<>"\']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","\'":"&#39;"}[c]))}
function toast(t){const e=$("#toast");e.textContent=t;e.className="toast";setTimeout(()=>e.className="",2600)}
function table(headers,rows){return '<div style="overflow:auto"><table><thead><tr>'+headers.map(x=>'<th>'+x+'</th>').join("")+'</tr></thead><tbody>'+rows+'</tbody></table></div>'}
function panel(title,body,action=""){return '<section class="panel"><div class="panel-head"><h2>'+title+'</h2>'+action+'</div>'+body+'</section>'}
function metric(label,value,sub=""){return '<div class="card"><div class="label">'+label+'</div><div class="metric">'+value+'</div><div class="muted">'+sub+'</div></div>'}
function openForm(title,fields,submit){$("#modal-content").innerHTML='<h2>'+title+'</h2><form id="entry" class="fields">'+fields+'<div class="wide actions"><button>Save record</button></div></form>';$("#modal").showModal();$("#entry").onsubmit=async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target));try{await submit(d);$("#modal").close();toast("Saved");render()}catch(err){toast(err.message)}}}
const field=(name,label,type="text",wide=false)=>'<label class="'+(wide?"wide":"")+'">'+label+'<input name="'+name+'" type="'+type+'" required></label>';
async function render(){try{$("#page-title").textContent=({overview:"Overview",requests:"Assistance intake",inventory:"Inventory",people:"People & shifts",donors:"Donors",messages:"Communications",reports:"Impact reports"})[view];if(view==="overview"){const [r,i,p,s]=await Promise.all([api("/requests"),api("/inventory"),api("/people"),api("/shifts")]);content.innerHTML='<div class="grid">'+metric("Open requests",r.filter(x=>x.status!=="Fulfilled").length,"Awaiting completion")+metric("Inventory items",i.length,"Tracked resources")+metric("Active team",p.filter(x=>x.status==="Active").length,"Staff and volunteers")+metric("Upcoming shifts",s.length,"Scheduled shifts")+'</div>'+panel("Recent assistance requests",table(["Reference","Name","Need","Urgency","Status"],r.slice(0,6).map(x=>'<tr><td>'+esc(x.ref)+'</td><td>'+esc(x.name)+'</td><td>'+esc(x.need)+'</td><td>'+esc(x.urgency)+'</td><td><span class="pill">'+esc(x.status)+'</span></td></tr>').join("")))+panel("Inventory watch",table(["Item","Available","Reorder level"],i.filter(x=>x.quantity<=x.reorder_at).map(x=>'<tr><td>'+x.name+'</td><td>'+x.quantity+' '+x.unit+'</td><td>'+x.reorder_at+'</td></tr>').join("")||'<tr><td colspan="3">No items below reorder level.</td></tr>'))}
if(view==="requests"){
const r=await api("/requests");
content.innerHTML=panel("Assistance requests",table(["Reference","Name","Household","Need","Urgency","Status","Assigned","Fulfillment"],r.map(x=>'<tr><td>'+esc(x.ref)+'</td><td>'+esc(x.name)+'</td><td>'+x.household+'</td><td>'+esc(x.need)+'</td><td>'+esc(x.urgency)+'</td><td><span class="pill">'+esc(x.status)+'</span></td><td>'+esc(x.assigned_to)+'</td><td><button class="secondary" data-assign="'+x.id+'">Assign</button> <button class="secondary" data-fulfill="'+x.id+'">Manage</button></td></tr>').join(""),'<button id="add">New intake</button>'));
$("#add").onclick=()=>openForm("Record assistance request",field("name","Name")+field("need","Need")+field("household","Household size","number")+field("urgency","Urgency")+field("phone","Phone")+field("email","Email")+field("notes","Notes","text",true),d=>api("/requests",{method:"POST",body:JSON.stringify({...d,household:+d.household})}))
}
if(view==="inventory"){
const a=await api("/inventory");
content.innerHTML=panel("Pantry inventory",table(["Item","Category","Quantity","Unit","Reorder at","Location","Adjust"],a.map(x=>'<tr><td>'+esc(x.name)+'</td><td>'+esc(x.category)+'</td><td>'+x.quantity+'</td><td>'+esc(x.unit)+'</td><td>'+x.reorder_at+'</td><td>'+esc(x.location)+'</td><td><button class="secondary" data-adjust="'+x.id+'">Movement</button></td></tr>').join("")),'<button id="add">Add item</button>');
$("#add").onclick=()=>openForm("Add inventory item",field("name","Item")+field("category","Category")+field("quantity","Opening quantity","number")+field("unit","Unit")+field("reorder_at","Reorder threshold","number")+field("location","Location"),d=>api("/inventory",{method:"POST",body:JSON.stringify({...d,quantity:+d.quantity,reorder_at:+d.reorder_at})}))
}
if(view==="people"){
const [p,s]=await Promise.all([api("/people"),api("/shifts")]);
content.innerHTML=panel("Staff and volunteers",table(["Name","Role","Availability","Skills"],p.map(x=>'<tr><td>'+esc(x.name)+'</td><td>'+esc(x.role)+'</td><td>'+esc(x.availability)+'</td><td>'+esc(x.skills)+'</td></tr>').join("")),'<button id="add">Add person</button>')+panel("Scheduled shifts",table(["Shift","Date","Time","Assigned"],s.map(x=>'<tr><td>'+esc(x.title)+'</td><td>'+esc(x.shift_date)+'</td><td>'+esc(x.start_time)+'–'+esc(x.end_time)+'</td><td>'+(x.person_name||"Unassigned")+'</td></tr>').join("")));
$("#add").onclick=()=>openForm("Add team member",field("name","Name")+field("role","Role")+field("email","Email")+field("availability","Availability")+field("skills","Skills"),d=>api("/people",{method:"POST",body:JSON.stringify(d)}))
}
if(view==="donors"){
const d=await api("/donors");
content.innerHTML=panel("Donor records",table(["Name","Type","Contribution","Amount","Last gift"],d.map(x=>'<tr><td>'+esc(x.name)+'</td><td>'+esc(x.donor_type)+'</td><td>'+esc(x.contribution)+'</td><td>'+x.amount+'</td><td>'+esc(x.last_gift)+'</td></tr>').join("")),'<button id="add">Add donor</button>');
$("#add").onclick=()=>openForm("Add donor",field("name","Name")+field("donor_type","Type")+field("email","Email")+field("contribution","Contribution")+field("amount","Amount","number")+field("last_gift","Last gift date","date"),d=>api("/donors",{method:"POST",body:JSON.stringify({...d,amount:+d.amount})}))
}
if(view==="messages"){
const m=await api("/messages");
const warning='<div class="warning">Drafts are not sent by this application. A staff member must review and approve every message; approval records do not transmit email or SMS.</div>';
content.innerHTML=panel("Message drafts — approval required",warning+table(["Type","Recipient","Subject","Status","Created"],m.map(x=>'<tr><td>'+esc(x.kind)+'</td><td>'+esc(x.recipient)+'</td><td>'+esc(x.subject)+'</td><td>'+esc(x.status)+'</td><td>'+esc(x.created_at)+'</td></tr>').join("")),'<button id="add">Create draft</button>');
$("#add").onclick=()=>openForm("Create message draft",field("kind","Message type")+field("recipient","Recipient")+field("subject","Subject")+field("body","Message body","text",true),d=>api("/messages/drafts",{method:"POST",body:JSON.stringify(d)}))
}
if(view==="reports"){
const d=await api("/report");
content.innerHTML='<div class="grid">'+metric("Requests received",d.total_requests)+metric("Fulfilled",d.fulfilled)+metric("Outstanding",d.outstanding)+metric("Fulfillment rate",d.fulfillment_rate+"%")+'</div>'+panel("Request status",table(["Status","Count"],d.status.map(x=>'<tr><td>'+esc(x.status)+'</td><td>'+x.count+'</td></tr>').join("")))+panel("Needs and inventory",table(["Need","Requests"],d.needs.map(x=>'<tr><td>'+esc(x.need)+'</td><td>'+x.count+'</td></tr>').join("")))+panel("Weekly resource movement",'<p>Distributed: '+(d.resources_distributed_7d||0)+' units · Received: '+(d.resources_received_7d||0)+' units · Urgent open requests: '+(d.urgent_open_requests||0)+'</p>')+'<a href="/api/export/requests"><button>Export requests CSV</button></a>'+panel("Staff assistant",'<form id="staffAssistantForm"><input id="staffQuestion" maxlength="1000" placeholder="Ask about urgent requests, inventory, shifts, or intake" required><button>Ask</button></form><p id="staffAnswer" aria-live="polite"></p>')+panel("Weekly operations brief",'<button id="weeklyBriefButton">Generate weekly brief</button><p id="weeklyBriefText" aria-live="polite"></p>');

if(currentUserRole==="admin"){
content.innerHTML+=panel("Workspace access administration",'<form id="newTeamUser" class="fields"><input name="email" type="email" placeholder="Team member email" required><input name="password" type="password" minlength="12" placeholder="Temporary password (12+ characters)" required><select name="role"><option value="staff">Staff</option><option value="admin">Administrator</option></select><button>Create account</button></form><pre id="teamUserList"></pre>');
const refreshUsers=async()=>{const users=await api("/admin/users");$("#teamUserList").textContent=users.map(x=>x.email+" · "+x.role+" · "+(x.active?"Active":"Disabled")).join("\\n")};
refreshUsers().catch(err=>$("#teamUserList").textContent=err.message);
$("#newTeamUser").onsubmit=async e=>{e.preventDefault();try{await api("/admin/users",{method:"POST",body:JSON.stringify(Object.fromEntries(new FormData(e.target)))});e.target.reset();await refreshUsers();toast("Account created")}catch(err){toast(err.message)}};
}
}
content.querySelectorAll("[data-change-status]").forEach(el=>el.addEventListener("change",()=>changeStatus(Number(el.dataset.changeStatus),el.value)));content.querySelectorAll("[data-adjust]").forEach(el=>el.addEventListener("click",()=>adjust(Number(el.dataset.adjust))));
}catch(e){content.innerHTML='<section class="panel"><h2>Could not load workspace</h2><p>'+e.message+'</p></section>'}}

async function openFulfillment(id){
 try{
  const [f,items,people]=await Promise.all([api("/requests/"+id+"/fulfillment"),api("/inventory"),api("/people")]);
  const q=f.request;
  const reservations=f.reservations.map(x=>'<tr><td>'+esc(x.item_name)+'</td><td>'+x.quantity+' '+esc(x.unit)+'</td><td>'+esc(x.status)+'</td></tr>').join("")||'<tr><td colspan="3">No resources reserved.</td></tr>';
  const deliveries=f.deliveries.map(x=>'<tr><td>'+esc(x.scheduled_date)+'</td><td>'+esc(x.start_time)+'–'+esc(x.end_time)+'</td><td>'+esc(x.assigned_person_name||"Unassigned")+'</td><td>'+esc(x.status)+'</td><td>'+esc(x.outcome)+'</td><td>'+(["Scheduled","In Progress"].includes(x.status)?'<button data-delivery="'+x.id+'" data-status="In Progress">Start</button> <button data-delivery="'+x.id+'" data-status="Completed">Complete</button> <button class="secondary" data-delivery="'+x.id+'" data-status="Failed">Failed</button> <button class="secondary" data-delivery="'+x.id+'" data-status="Cancelled">Cancel</button>':"—")+'</td></tr>').join("")||'<tr><td colspan="6">No delivery scheduled.</td></tr>';
  const events=f.events.map(x=>'<li><strong>'+esc(x.event_type.replaceAll("_"," "))+'</strong> · '+esc(x.detail)+' <span class="muted">'+esc(x.created_at)+'</span></li>').join("")||"<li>No events recorded.</li>";
  const itemOptions=items.map(x=>'<option value="'+x.id+'">'+esc(x.name)+' — '+x.available_quantity+' available '+esc(x.unit)+'</option>').join("");
  const peopleOptions='<option value="">Unassigned</option>'+people.filter(x=>x.status==="Active").map(x=>'<option value="'+x.id+'">'+esc(x.name)+' ('+esc(x.role)+')</option>').join("");
  $("#modal-content").innerHTML='<h2>Fulfillment · '+esc(q.ref)+'</h2><p><strong>'+esc(q.name)+'</strong> · '+esc(q.need)+' · Status: '+esc(q.status)+'</p><div class="warning">Reserved stock is deducted only when delivery is marked Completed. Verify the outcome before closing the request.</div><h3>Resource reservations</h3>'+table(["Item","Quantity","Status"],reservations)+'<form id="reserve-form" class="fields"><label>Inventory item<select name="inventory_item_id" required>'+itemOptions+'</select></label>'+field("quantity","Quantity","number")+'<div class="wide actions"><button '+(["Fulfilled","Cancelled"].includes(q.status)?"disabled":"")+'>Reserve resources</button></div></form><h3>Delivery schedule</h3>'+table(["Date","Time","Assigned team member","Status","Outcome","Actions"],deliveries)+'<form id="delivery-form" class="fields"><label>Team member<select name="assigned_person_id">'+peopleOptions+'</select></label>'+field("scheduled_date","Date","date")+field("start_time","Start time")+field("end_time","End time")+field("location","Location")+'<div class="wide actions"><button '+(["Fulfilled","Cancelled"].includes(q.status)?"disabled":"")+'>Schedule delivery</button></div></form><h3>Activity history</h3><ul>'+events+'</ul>';
  if(!$("#modal").open)$("#modal").showModal();
  $("#reserve-form").onsubmit=async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target));try{await api("/requests/"+id+"/fulfillment/reservations",{method:"POST",body:JSON.stringify({inventory_item_id:+d.inventory_item_id,quantity:+d.quantity})});toast("Resources reserved");await openFulfillment(id);render()}catch(err){toast(err.message)}};
  $("#delivery-form").onsubmit=async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target));try{await api("/requests/"+id+"/fulfillment/delivery",{method:"POST",body:JSON.stringify({...d,assigned_person_id:d.assigned_person_id?+d.assigned_person_id:null})});toast("Delivery scheduled");await openFulfillment(id);render()}catch(err){toast(err.message)}};
 }catch(err){toast(err.message)}
}
document.addEventListener("click",async e=>{
 const assign=e.target.closest("[data-assign]");
 if(assign){const id=Number(assign.dataset.assign),owner=prompt("Enter the staff owner name (blank to unassign):");if(owner!==null){try{await api("/requests/"+id,{method:"PATCH",body:JSON.stringify({assigned_to:owner.trim()})});toast("Staff assignment saved");render()}catch(err){toast(err.message)}}return}
 const manage=e.target.closest("[data-fulfill]");
 if(manage){openFulfillment(Number(manage.dataset.fulfill));return}
 const action=e.target.closest("[data-delivery]");
 if(action){
  const id=Number(action.dataset.delivery),status=action.dataset.status;
  let outcome="";
  if(status==="Completed"||status==="Failed")outcome=prompt("Enter delivery outcome / notes:")||"";
  try{
   await api("/fulfillment/deliveries/"+id,{method:"PATCH",body:JSON.stringify({status,outcome})});
   toast("Delivery updated");
   const heading=$("#modal-content").querySelector("h2")?.textContent||"";
   const reference=heading.split("·").pop().trim();
   const requests=await api("/requests");
   const request=requests.find(x=>x.ref===reference);
   render();
   if(request)openFulfillment(request.id);
  }catch(err){toast(err.message)}
 }
});
window.changeStatus=async(id,status)=>{try{await api("/requests/"+id,{method:"PATCH",body:JSON.stringify({status})});toast("Status updated")}catch(e){toast(e.message)}};
window.adjust=async id=>openForm("Record inventory movement",field("delta","Quantity change (+ receive, − distribute)","number")+field("reason","Reason")+field("note","Note"),d=>api("/inventory/"+id+"/movement",{method:"POST",body:JSON.stringify({...d,delta:+d.delta})}));
document.addEventListener("submit",async e=>{if(e.target.id!=="staffAssistantForm")return;e.preventDefault();const out=document.getElementById("staffAnswer");out.textContent="Checking live workspace data…";try{const a=await api("/assistant",{method:"POST",body:JSON.stringify({question:document.getElementById("staffQuestion").value})});out.textContent=a.answer+" Source: "+a.source+". Verify before acting."}catch(err){out.textContent=err.message}});
document.addEventListener("click",async e=>{const button=e.target.closest("#weeklyBriefButton");if(!button)return;const out=document.getElementById("weeklyBriefText");out.textContent="Generating…";try{const a=await api("/ai/weekly-report",{method:"POST",body:"{}"});out.textContent=a.report}catch(err){out.textContent=err.message}});
function syncViewFromHash(){const next=location.hash.slice(1);if(!["overview","requests","inventory","people","donors","messages","reports"].includes(next))return;view=next;document.querySelectorAll("[data-view]").forEach(x=>x.classList.toggle("active",x.dataset.view===view));render()}window.addEventListener("hashchange",syncViewFromHash);if(location.hash)syncViewFromHash();initAuth();