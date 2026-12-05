"""Harborlight V2 — nonprofit operations API.
Local-first pilot application. Use fictional data until security/privacy review.
"""
import os, secrets, hashlib, hmac, time, csv, io, contextvars
from datetime import datetime, date, timedelta
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from ai_provider import extract_intake, answer_staff_question, AIUnavailable

APP_ENV=os.getenv("APP_ENV","development").lower()
AUTH_DISABLED=os.getenv("AUTH_DISABLED","false").lower()=="true"
COOKIE_SECURE=os.getenv("COOKIE_SECURE","false").lower()=="true"
ADMIN_EMAIL=os.getenv("ADMIN_EMAIL","admin@harborlight.local").strip().lower()
ADMIN_PASSWORD=os.getenv("ADMIN_PASSWORD","")
SESSION_HOURS=int(os.getenv("SESSION_HOURS","12"))
_current_user_id=contextvars.ContextVar("current_user_id",default=None)
_login_attempts={}
if APP_ENV=="production":
    if AUTH_DISABLED: raise RuntimeError("AUTH_DISABLED must be false in production.")
    if not COOKIE_SECURE: raise RuntimeError("COOKIE_SECURE must be true in production HTTPS deployments.")
    if len(ADMIN_PASSWORD)<16: raise RuntimeError("Production requires an explicit ADMIN_PASSWORD of at least 16 characters.")
    if os.getenv("SEED_DEMO_DATA","false").lower()=="true": raise RuntimeError("SEED_DEMO_DATA must be false in production.")
app=FastAPI(title="Harborlight Operations",docs_url=None if APP_ENV=="production" else "/docs")
Path("static").mkdir(exist_ok=True)
app.mount("/static",StaticFiles(directory="static"),name="static")

from database import connect, query, one, run, init, DB_INTEGRITY_ERRORS, IS_POSTGRES

def stamp():return datetime.utcnow().isoformat(timespec="seconds")+"Z"
init()
if os.getenv("SEED_DEMO_DATA","false" if APP_ENV=="production" else "true").lower()=="true" and one("SELECT COUNT(*) AS n FROM inventory")["n"]==0:
    with connect() as c:
        c.executemany("INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at) VALUES(?,?,?,?,?,?,?)",[
            ("Rice, 5 lb","Dry goods",42,"bags",15,"Shelf A",stamp()),
            ("Canned vegetables","Canned goods",86,"cans",30,"Shelf B",stamp()),
            ("Peanut butter","Dry goods",18,"jars",20,"Shelf A",stamp()),
        ])

def password_hash(password):
    salt=secrets.token_bytes(16)
    return salt.hex()+"$"+hashlib.pbkdf2_hmac("sha256",password.encode(),salt,310000).hex()
def password_ok(password,encoded):
    try:
        salt,digest=encoded.split("$",1)
        return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(salt),310000).hex(),digest)
    except Exception:return False

if not AUTH_DISABLED and not one("SELECT id FROM users LIMIT 1"):
    initial=ADMIN_PASSWORD or secrets.token_urlsafe(20)
    run("INSERT INTO users(email,password_hash,role,active) VALUES(?,?,?,1)",(ADMIN_EMAIL,password_hash(initial),"admin"))
    print(f"Harborlight initial admin: {ADMIN_EMAIL}; temporary password: {initial}. Set ADMIN_PASSWORD and restart.")

@app.middleware("http")
async def security_auth_audit(request:Request,call_next):
    path=request.url.path; user=None
    if not AUTH_DISABLED and path.startswith("/api/") and path not in ("/api/health","/api/auth/login","/api/auth/me"):
        raw=request.cookies.get("hl_session",""); token_hash=hashlib.sha256(raw.encode()).hexdigest() if raw else ""
        session=one("SELECT s.*,u.email,u.role,u.active FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?",(token_hash,)) if token_hash else None
        if not session or not session["active"] or session["expires"]<time.time():
            return JSONResponse({"detail":"Authentication required"},401,headers={"Cache-Control":"no-store"})
        if request.method in ("POST","PUT","PATCH","DELETE"):
            csrf=request.headers.get("X-CSRF-Token","")
            if not csrf or not hmac.compare_digest(csrf,session["csrf"]):
                return JSONResponse({"detail":"CSRF validation failed"},403,headers={"Cache-Control":"no-store"})
        user={"uid":session["user_id"],"email":session["email"],"role":session["role"]}; request.state.user=user
    ctx=_current_user_id.set(user["uid"] if user else None)
    try:
        response=await call_next(request)
        audited_read = request.method=="GET" and path in ("/api/requests","/api/donors","/api/people","/api/messages","/api/report","/api/export/requests")
        audited_write = request.method in ("POST","PUT","PATCH","DELETE")
        if user and response.status_code<400 and (audited_read or audited_write):
            with connect() as c:
                c.execute("INSERT INTO audit_log(user_id,action,detail,created_at) VALUES(?,?,?,?)",(user["uid"],request.method+" "+path,"Successful API access; payload and returned records excluded.",stamp())); c.commit()
    finally:_current_user_id.reset(ctx)
    response.headers["X-Content-Type-Options"]="nosniff"; response.headers["X-Frame-Options"]="DENY"
    response.headers["Referrer-Policy"]="strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"]="camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
    if path.startswith("/api/"):response.headers["Cache-Control"]="no-store"
    return response

@app.post("/api/auth/login")
def auth_login(payload:dict,request:Request):
    email=str(payload.get("email","")).strip().lower(); password=str(payload.get("password",""))
    ip=request.client.host if request.client else "unknown"
    attempts=[x for x in _login_attempts.get(ip,[]) if time.time()-x<900]
    if len(attempts)>=8:raise HTTPException(429,"Too many sign-in attempts. Wait 15 minutes.")
    user=one("SELECT * FROM users WHERE email=? AND active=1",(email,))
    if not user or not password_ok(password,user["password_hash"]):
        attempts.append(time.time());_login_attempts[ip]=attempts; raise HTTPException(401,"Email or password is incorrect.")
    _login_attempts.pop(ip,None); token=secrets.token_urlsafe(36); csrf=secrets.token_urlsafe(24)
    run("INSERT INTO sessions(token_hash,user_id,expires,csrf) VALUES(?,?,?,?)",(hashlib.sha256(token.encode()).hexdigest(),user["id"],time.time()+SESSION_HOURS*3600,csrf))
    response=JSONResponse({"email":user["email"],"role":user["role"],"csrf_token":csrf})
    response.set_cookie("hl_session",token,httponly=True,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    response.set_cookie("hl_csrf",csrf,httponly=False,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    return response
@app.get("/api/auth/me")
def auth_me(request:Request):
    if AUTH_DISABLED:return {"authenticated":True,"email":"local-development","role":"admin","csrf_token":"local-development"}
    raw=request.cookies.get("hl_session",""); h=hashlib.sha256(raw.encode()).hexdigest() if raw else ""
    u=one("SELECT s.csrf,s.expires,u.email,u.role,u.active FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?",(h,)) if h else None
    if not u or not u["active"] or u["expires"]<time.time():return {"authenticated":False}
    return {"authenticated":True,"email":u["email"],"role":u["role"],"csrf_token":u["csrf"]}
@app.post("/api/auth/logout")
def auth_logout(request:Request):
    raw=request.cookies.get("hl_session","")
    if raw:run("DELETE FROM sessions WHERE token_hash=?",(hashlib.sha256(raw.encode()).hexdigest(),))
    r=JSONResponse({"ok":True});r.delete_cookie("hl_session",path="/");r.delete_cookie("hl_csrf",path="/");return r
@app.post("/api/auth/change-password")
def auth_change_password(payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not u:raise HTTPException(401,"Authentication required.")
    row=one("SELECT password_hash FROM users WHERE id=?",(u["uid"],))
    if not row or not password_ok(str(payload.get("current_password","")),row["password_hash"]):raise HTTPException(400,"Current password is incorrect.")
    new=str(payload.get("new_password",""))
    if not 12<=len(new)<=200:raise HTTPException(400,"New password must be 12–200 characters.")
    run("UPDATE users SET password_hash=? WHERE id=?",(password_hash(new),u["uid"]));run("DELETE FROM sessions WHERE user_id=?",(u["uid"],))
    r=JSONResponse({"ok":True,"message":"Password updated. Sign in again."});r.delete_cookie("hl_session",path="/");r.delete_cookie("hl_csrf",path="/");return r
@app.get("/api/admin/users")
def admin_users(request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):raise HTTPException(403,"Administrator access required.")
    return query("SELECT id,email,role,active FROM users ORDER BY id")
@app.post("/api/admin/users")
def admin_create_user(payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):raise HTTPException(403,"Administrator access required.")
    email=str(payload.get("email","")).strip().lower();pw=str(payload.get("password",""));role=str(payload.get("role","staff"))
    if "@" not in email or len(email)>254:raise HTTPException(400,"Valid email required.")
    if not 12<=len(pw)<=200:raise HTTPException(400,"Password must be 12–200 characters.")
    if role not in ("admin","staff"):raise HTTPException(400,"Role must be admin or staff.")
    try:uid=run("INSERT INTO users(email,password_hash,role,active) VALUES(?,?,?,1)",(email,password_hash(pw),role))
    except DB_INTEGRITY_ERRORS:raise HTTPException(409,"Account already exists.")
    return one("SELECT id,email,role,active FROM users WHERE id=?",(uid,))
@app.patch("/api/admin/users/{uid}/active")
def admin_set_active(uid:int,payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):raise HTTPException(403,"Administrator access required.")
    active=payload.get("active")
    if not isinstance(active,bool):raise HTTPException(400,"active must be boolean.")
    if u and uid==u["uid"]:raise HTTPException(400,"Cannot disable your own account.")
    with connect() as c:
        target=c.execute("SELECT id,role,active FROM users WHERE id=?",(uid,)).fetchone()
        if not target:raise HTTPException(404,"User not found.")
        if not active and target["role"]=="admin" and target["active"] and c.execute("SELECT COUNT(*) AS n FROM users WHERE role='admin' AND active=1").fetchone()["n"]<=1:raise HTTPException(400,"At least one active administrator must remain.")
        c.execute("UPDATE users SET active=? WHERE id=?",(int(active),uid))
        if not active:c.execute("DELETE FROM sessions WHERE user_id=?",(uid,))
        c.commit()
    return {"ok":True}
@app.get("/api/admin/audit")
def admin_audit(request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):raise HTTPException(403,"Administrator access required.")
    return query("SELECT a.*,u.email FROM audit_log a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 500")


class Intake(BaseModel):
    name:str=Field(min_length=1,max_length=160); need:str=Field(min_length=1,max_length=200)
    household:int=Field(default=1,ge=1,le=30); phone:str=""; email:str=""; urgency:str="Standard"; notes:str=""
class Item(BaseModel):
    name:str; category:str; quantity:int=Field(ge=0); unit:str="items"; reorder_at:int=Field(default=10,ge=0); location:str="Pantry"
class Movement(BaseModel):
    delta:int; reason:str=Field(min_length=1,max_length=100); note:str=""
class ReservationInput(BaseModel):
    inventory_item_id:int=Field(gt=0); quantity:int=Field(gt=0,le=100000)
class DeliveryInput(BaseModel):
    assigned_person_id:int|None=None; scheduled_date:str; start_time:str="09:00"; end_time:str="12:00"; location:str="Main pantry"
class Person(BaseModel):
    name:str; role:str; email:str=""; phone:str=""; availability:str=""; skills:str=""
class Shift(BaseModel):
    person_id:int|None=None; title:str; shift_date:str; start_time:str="09:00"; end_time:str="12:00"; location:str="Main pantry"
class Draft(BaseModel):
    kind:str="General"; recipient:str=""; subject:str=""; body:str=Field(min_length=1,max_length=10000)

@app.get("/")
def home():
    p=Path("static/index.html")
    return HTMLResponse(p.read_text() if p.exists() else "<h1>Harborlight API is running</h1>")
@app.get("/api/health")
def health():return {"status":"ok","database":"PostgreSQL" if IS_POSTGRES else "SQLite","auth_enabled":not AUTH_DISABLED,"environment":APP_ENV}

def fulfillment_event(request_id:int,event_type:str,detail:str):
    actor=_current_user_id.get()
    run("INSERT INTO request_events(request_id,event_type,detail,actor,created_at) VALUES(?,?,?,?,?)",
        (request_id,event_type,detail,str(actor) if actor is not None else "system",stamp()))

@app.get("/api/requests/{rid}/fulfillment")
def get_fulfillment(rid:int):
    if not one("SELECT id FROM requests WHERE id=?",(rid,)):raise HTTPException(404,"Request not found.")
    return {
        "request":one("SELECT id,ref,status,assigned_to,updated_at FROM requests WHERE id=?",(rid,)),
        "reservations":query("SELECT rr.*,i.name item_name,i.unit,i.location FROM resource_reservations rr JOIN inventory i ON i.id=rr.inventory_item_id WHERE rr.request_id=? ORDER BY rr.id",(rid,)),
        "deliveries":query("SELECT d.*,p.name assigned_person_name FROM deliveries d LEFT JOIN people p ON p.id=d.assigned_person_id WHERE d.request_id=? ORDER BY d.id DESC",(rid,)),
        "events":query("SELECT * FROM request_events WHERE request_id=? ORDER BY id",(rid,))
    }

@app.post("/api/requests/{rid}/fulfillment/reservations")
def reserve_resources(rid:int,x:ReservationInput):
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")
        req=c.execute("SELECT id,status FROM requests WHERE id=?" + (" FOR UPDATE" if IS_POSTGRES else ""),(rid,)).fetchone()
        if not req:raise HTTPException(404,"Request not found.")
        if req["status"] in ("Fulfilled","Cancelled"):raise HTTPException(409,"Closed requests cannot reserve resources.")
        item=c.execute("SELECT id,name,quantity,unit FROM inventory WHERE id=?" + (" FOR UPDATE" if IS_POSTGRES else ""),(x.inventory_item_id,)).fetchone()
        if not item:raise HTTPException(404,"Inventory item not found.")
        reserved=c.execute("SELECT COALESCE(SUM(quantity),0) AS n FROM resource_reservations WHERE inventory_item_id=? AND status='Reserved'",(x.inventory_item_id,)).fetchone()["n"]
        available=item["quantity"]-reserved
        if x.quantity>available:raise HTTPException(409,f"Only {available} {item['unit']} are available to reserve.")
        c.execute("INSERT INTO resource_reservations(request_id,inventory_item_id,quantity,status,reserved_by,created_at) VALUES(?,?,?,'Reserved',?,?)",
                  (rid,x.inventory_item_id,x.quantity,str(_current_user_id.get() or "system"),stamp()))
        c.execute("UPDATE requests SET status='Resources Reserved',updated_at=? WHERE id=?",(stamp(),rid))
        c.execute("INSERT INTO request_events(request_id,event_type,detail,actor,created_at) VALUES(?,?,?,?,?)",
                  (rid,"resources_reserved",f"Reserved {x.quantity} {item['unit']} of {item['name']}.",str(_current_user_id.get() or "system"),stamp()))
        c.commit()
    return query("SELECT * FROM resource_reservations WHERE request_id=? AND inventory_item_id=? AND status='Reserved' ORDER BY id DESC LIMIT 1",(rid,x.inventory_item_id))[0]

@app.post("/api/requests/{rid}/fulfillment/delivery")
def schedule_delivery(rid:int,x:DeliveryInput):
    try:
        date.fromisoformat(x.scheduled_date)
        start=datetime.strptime(x.start_time,"%H:%M"); end=datetime.strptime(x.end_time,"%H:%M")
    except ValueError:raise HTTPException(400,"Use YYYY-MM-DD and HH:MM time values.")
    if end<=start:raise HTTPException(400,"Delivery end must follow delivery start.")
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")
        req=c.execute("SELECT id,status FROM requests WHERE id=?" + (" FOR UPDATE" if IS_POSTGRES else ""),(rid,)).fetchone()
        if not req:raise HTTPException(404,"Request not found.")
        if req["status"] in ("Fulfilled","Cancelled"):raise HTTPException(409,"Closed requests cannot be scheduled.")
        if x.assigned_person_id:
            person=c.execute("SELECT id,status FROM people WHERE id=?" + (" FOR UPDATE" if IS_POSTGRES else ""),(x.assigned_person_id,)).fetchone()
            if not person:raise HTTPException(404,"Assigned team member not found.")
            if person["status"]!="Active":raise HTTPException(409,"Only active team members can be assigned.")
            overlap=c.execute("SELECT id FROM deliveries WHERE assigned_person_id=? AND scheduled_date=? AND status IN ('Scheduled','In Progress') AND start_time<? AND end_time>? LIMIT 1",
                (x.assigned_person_id,x.scheduled_date,x.end_time,x.start_time)).fetchone()
            shift_overlap=c.execute("SELECT id FROM shifts WHERE person_id=? AND shift_date=? AND status='Scheduled' AND start_time<? AND end_time>? LIMIT 1",
                (x.assigned_person_id,x.scheduled_date,x.end_time,x.start_time)).fetchone()
            if overlap or shift_overlap:raise HTTPException(409,"The assigned team member has an overlapping delivery or shift.")
        active=c.execute("SELECT id FROM deliveries WHERE request_id=? AND status IN ('Scheduled','In Progress') LIMIT 1",(rid,)).fetchone()
        if active:raise HTTPException(409,"This request already has an active delivery.")
        c.execute("INSERT INTO deliveries(request_id,assigned_person_id,scheduled_date,start_time,end_time,location,status,created_at,updated_at) VALUES(?,?,?,?,?,?,'Scheduled',?,?)",
            (rid,x.assigned_person_id,x.scheduled_date,x.start_time,x.end_time,x.location,stamp(),stamp()))
        c.execute("UPDATE requests SET status='Scheduled',updated_at=? WHERE id=?",(stamp(),rid))
        c.execute("INSERT INTO request_events(request_id,event_type,detail,actor,created_at) VALUES(?,?,?,?,?)",
            (rid,"delivery_scheduled",f"Delivery scheduled for {x.scheduled_date} {x.start_time}-{x.end_time}.",str(_current_user_id.get() or "system"),stamp()))
        c.commit()
    return query("SELECT * FROM deliveries WHERE request_id=? ORDER BY id DESC LIMIT 1",(rid,))[0]

@app.patch("/api/fulfillment/deliveries/{delivery_id}")
def update_delivery(delivery_id:int,payload:dict):
    status=payload.get("status")
    if status not in ("In Progress","Completed","Failed","Cancelled"):raise HTTPException(400,"Status must be In Progress, Completed, Failed, or Cancelled.")
    outcome=str(payload.get("outcome","")).strip()
    if len(outcome)>2000:raise HTTPException(400,"Outcome must be 2,000 characters or fewer.")
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")
        delivery=c.execute("SELECT * FROM deliveries WHERE id=?" + (" FOR UPDATE" if IS_POSTGRES else ""),(delivery_id,)).fetchone()
        if not delivery:raise HTTPException(404,"Delivery not found.")
        if delivery["status"] not in ("Scheduled","In Progress"):raise HTTPException(409,"This delivery is already closed.")
        rid=delivery["request_id"]
        c.execute("SELECT id FROM requests WHERE id=?" + (" FOR UPDATE" if IS_POSTGRES else ""),(rid,)).fetchone()
        if status=="Completed":
            reservations=c.execute("SELECT * FROM resource_reservations WHERE request_id=? AND status='Reserved' ORDER BY id",(rid,)).fetchall()
            for reservation in reservations:
                item=c.execute("SELECT id,name,quantity,unit FROM inventory WHERE id=?" + (" FOR UPDATE" if IS_POSTGRES else ""),(reservation["inventory_item_id"],)).fetchone()
                if not item or item["quantity"]<reservation["quantity"]:
                    raise HTTPException(409,"Reserved stock is no longer available; resolve inventory discrepancy before completing delivery.")
                c.execute("UPDATE inventory SET quantity=quantity-?,updated_at=? WHERE id=?",(reservation["quantity"],stamp(),item["id"]))
                c.execute("INSERT INTO movements(item_id,delta,reason,note,created_at) VALUES(?,?,?,?,?)",
                    (item["id"],-reservation["quantity"],"Fulfillment distribution",f"Request #{rid}; delivery #{delivery_id}",stamp()))
                c.execute("UPDATE resource_reservations SET status='Consumed',released_at=? WHERE id=?",(stamp(),reservation["id"]))
            request_status="Fulfilled"
        elif status=="Cancelled":
            c.execute("UPDATE resource_reservations SET status='Released',released_at=? WHERE request_id=? AND status='Reserved'",(stamp(),rid))
            request_status="Needs Follow-up"
        elif status=="Failed":
            request_status="Needs Follow-up"
        else:
            request_status="In Progress"
        c.execute("UPDATE deliveries SET status=?,outcome=?,updated_at=? WHERE id=?",(status,outcome,stamp(),delivery_id))
        c.execute("UPDATE requests SET status=?,updated_at=? WHERE id=?",(request_status,stamp(),rid))
        c.execute("INSERT INTO request_events(request_id,event_type,detail,actor,created_at) VALUES(?,?,?,?,?)",
            (rid,"delivery_"+status.lower().replace(" ","_"),outcome or f"Delivery marked {status}.",str(_current_user_id.get() or "system"),stamp()))
        c.commit()
    return one("SELECT * FROM deliveries WHERE id=?",(delivery_id,))

@app.get("/api/requests")
def get_requests():return query("SELECT * FROM requests ORDER BY created_at DESC")
@app.post("/api/requests")
def add_request(x:Intake):
    ref="HL-"+secrets.token_hex(3).upper(); t=stamp()
    rid=run("INSERT INTO requests(ref,name,phone,email,household,need,urgency,notes,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(ref,x.name,x.phone,x.email,x.household,x.need,x.urgency,x.notes,t,t))
    fulfillment_event(rid,"intake_created","Assistance request submitted.")
    return one("SELECT * FROM requests WHERE id=?",(rid,))
@app.patch("/api/requests/{rid}")
def update_request(rid:int,payload:dict):
    allowed={"status","assigned_to","urgency","follow_up","notes"}
    changes={k:v for k,v in payload.items() if k in allowed}
    if not changes:raise HTTPException(400,"No permitted fields supplied.")
    if "status" in changes:
        valid={"New","In review","Ready","Resources Reserved","Scheduled","In Progress","Needs Follow-up","Fulfilled","Cancelled"}
        if changes["status"] not in valid:raise HTTPException(400,"Unrecognized request status.")
        if changes["status"]=="Fulfilled":raise HTTPException(409,"A request can only be marked Fulfilled by completing its delivery.")
    if changes.get("status")=="Cancelled":
        with connect() as c:
            c.execute("BEGIN IMMEDIATE")
            req=c.execute("SELECT id,status FROM requests WHERE id=?" + (" FOR UPDATE" if IS_POSTGRES else ""),(rid,)).fetchone()
            if not req:raise HTTPException(404,"Request not found.")
            if req["status"] in ("Fulfilled","Cancelled"):raise HTTPException(409,"Closed requests cannot be changed.")
            c.execute("UPDATE resource_reservations SET status='Released',released_at=? WHERE request_id=? AND status='Reserved'",(stamp(),rid))
            c.execute("UPDATE deliveries SET status='Cancelled',outcome='Request cancelled',updated_at=? WHERE request_id=? AND status IN ('Scheduled','In Progress')",(stamp(),rid))
            changes["updated_at"]=stamp()
            sql=",".join(f"{k}=?" for k in changes)
            c.execute(f"UPDATE requests SET {sql} WHERE id=?",(*changes.values(),rid))
            c.execute("INSERT INTO request_events(request_id,event_type,detail,actor,created_at) VALUES(?,?,?,?,?)",
                (rid,"request_cancelled","Request cancelled; active resource reservations released.",str(_current_user_id.get() or "system"),stamp()))
            c.commit()
    else:
        with connect() as c:
            c.execute("BEGIN IMMEDIATE")
            req=c.execute("SELECT id,status FROM requests WHERE id=?" + (" FOR UPDATE" if IS_POSTGRES else ""),(rid,)).fetchone()
            if not req:raise HTTPException(404,"Request not found.")
            if req["status"] in ("Fulfilled","Cancelled"):raise HTTPException(409,"Closed requests cannot be changed.")
            changes["updated_at"]=stamp(); sql=",".join(f"{k}=?" for k in changes)
            c.execute(f"UPDATE requests SET {sql} WHERE id=?",(*changes.values(),rid))
            event_fields=", ".join(k for k in changes if k!="updated_at")
            c.execute("INSERT INTO request_events(request_id,event_type,detail,actor,created_at) VALUES(?,?,?,?,?)",
                (rid,"request_updated","Updated request fields: "+event_fields,str(_current_user_id.get() or "system"),stamp()))
            c.commit()
    return one("SELECT * FROM requests WHERE id=?",(rid,))
@app.get("/api/inventory")
def get_inventory():return query("SELECT i.*,COALESCE((SELECT SUM(rr.quantity) FROM resource_reservations rr WHERE rr.inventory_item_id=i.id AND rr.status='Reserved'),0) AS reserved_quantity,i.quantity-COALESCE((SELECT SUM(rr.quantity) FROM resource_reservations rr WHERE rr.inventory_item_id=i.id AND rr.status='Reserved'),0) AS available_quantity FROM inventory i ORDER BY i.name")
@app.post("/api/inventory")
def add_item(x:Item):
    iid=run("INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at) VALUES(?,?,?,?,?,?,?)",(x.name,x.category,x.quantity,x.unit,x.reorder_at,x.location,stamp()))
    if x.quantity:run("INSERT INTO movements(item_id,delta,reason,created_at) VALUES(?,?,?,?)",(iid,x.quantity,"Opening balance",stamp()))
    return one("SELECT * FROM inventory WHERE id=?",(iid,))
@app.post("/api/inventory/{iid}/movement")
def movement(iid:int,x:Movement):
    if x.delta==0:raise HTTPException(400,"Stock movement must be non-zero.")
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")
        item=c.execute("SELECT quantity FROM inventory WHERE id=?" + (" FOR UPDATE" if IS_POSTGRES else ""),(iid,)).fetchone()
        if not item:raise HTTPException(404,"Inventory item not found.")
        reserved=c.execute("SELECT COALESCE(SUM(quantity),0) AS n FROM resource_reservations WHERE inventory_item_id=? AND status='Reserved'",(iid,)).fetchone()["n"]
        if item["quantity"]+x.delta<reserved:raise HTTPException(409,f"Movement would consume stock reserved for active assistance requests ({reserved} units).")
        if item["quantity"]+x.delta<0:raise HTTPException(409,"Movement would make inventory negative.")
        c.execute("UPDATE inventory SET quantity=quantity+?,updated_at=? WHERE id=?",(x.delta,stamp(),iid))
        c.execute("INSERT INTO movements(item_id,delta,reason,note,created_at) VALUES(?,?,?,?,?)",(iid,x.delta,x.reason,x.note,stamp())); c.commit()
    return one("SELECT * FROM inventory WHERE id=?",(iid,))
@app.get("/api/inventory/{iid}/movements")
def movements(iid:int):return query("SELECT * FROM movements WHERE item_id=? ORDER BY id DESC",(iid,))
@app.get("/api/people")
def get_people():return query("SELECT * FROM people ORDER BY name")
@app.post("/api/people")
def add_person(x:Person):
    pid=run("INSERT INTO people(name,role,email,phone,availability,skills) VALUES(?,?,?,?,?,?)",(x.name,x.role,x.email,x.phone,x.availability,x.skills))
    return one("SELECT * FROM people WHERE id=?",(pid,))
@app.get("/api/shifts")
def get_shifts():return query("SELECT s.*,p.name person_name FROM shifts s LEFT JOIN people p ON p.id=s.person_id ORDER BY shift_date,start_time")
@app.post("/api/shifts")
def add_shift(x:Shift):
    try:
        date.fromisoformat(x.shift_date); a=datetime.strptime(x.start_time,"%H:%M"); b=datetime.strptime(x.end_time,"%H:%M")
    except ValueError:raise HTTPException(400,"Use YYYY-MM-DD and HH:MM time values.")
    if b<=a:raise HTTPException(400,"Shift end must follow shift start.")
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")
        if x.person_id:
            person=c.execute("SELECT id FROM people WHERE id=?" + (" FOR UPDATE" if IS_POSTGRES else ""),(x.person_id,)).fetchone()
            if not person:raise HTTPException(404,"Person not found.")
            overlap=c.execute("SELECT id FROM shifts WHERE person_id=? AND shift_date=? AND status='Scheduled' AND start_time<? AND end_time>? LIMIT 1",(x.person_id,x.shift_date,x.end_time,x.start_time)).fetchone()
            delivery_overlap=c.execute("SELECT id FROM deliveries WHERE assigned_person_id=? AND scheduled_date=? AND status IN ('Scheduled','In Progress') AND start_time<? AND end_time>? LIMIT 1",(x.person_id,x.shift_date,x.end_time,x.start_time)).fetchone()
            if overlap or delivery_overlap:raise HTTPException(409,"This team member already has an overlapping shift or delivery.")
        sql="INSERT INTO shifts(person_id,title,shift_date,start_time,end_time,location) VALUES(?,?,?,?,?,?)"
        args=(x.person_id,x.title,x.shift_date,x.start_time,x.end_time,x.location)
        if IS_POSTGRES:
            sid=c.execute(sql+" RETURNING id",args).fetchone()["id"]
        else:
            sid=c.execute(sql,args).lastrowid
        c.commit()
    return one("SELECT * FROM shifts WHERE id=?",(sid,))
@app.get("/api/donors")
def get_donors():return query("SELECT * FROM donors ORDER BY last_gift DESC")
@app.post("/api/donors")
def add_donor(payload:dict):
    keys=("name","donor_type","email","phone","contribution","amount","last_gift","notes")
    if not payload.get("name"):raise HTTPException(400,"Donor name required.")
    vals=[payload.get(k,"" if k!="amount" else 0) for k in keys]
    did=run("INSERT INTO donors(name,donor_type,email,phone,contribution,amount,last_gift,notes) VALUES(?,?,?,?,?,?,?,?)",vals)
    return one("SELECT * FROM donors WHERE id=?",(did,))
@app.get("/api/report")
def report():
    status=query("SELECT status,count(*) count FROM requests GROUP BY status")
    needs=query("SELECT need,count(*) count FROM requests GROUP BY need ORDER BY count DESC")
    inv=query("SELECT name,quantity,unit,reorder_at FROM inventory ORDER BY quantity")
    total=sum(x["count"] for x in status); done=sum(x["count"] for x in status if x["status"]=="Fulfilled")
    since=(date.today()-timedelta(days=6)).isoformat()
    movements=query("SELECT m.delta,m.reason,m.created_at,i.name item_name,i.unit FROM movements m JOIN inventory i ON i.id=m.item_id WHERE substr(m.created_at,1,10)>=? ORDER BY m.id DESC",(since,))
    distributed=sum(abs(x["delta"]) for x in movements if x["delta"]<0)
    received=sum(x["delta"] for x in movements if x["delta"]>0)
    urgent=query("SELECT id,ref,name,need,urgency,status,created_at FROM requests WHERE urgency='Urgent' AND status!='Fulfilled' ORDER BY created_at")
    return {"generated_at":stamp(),"period_start":since,"status":status,"needs":needs,"inventory":inv,"total_requests":total,"fulfilled":done,"outstanding":total-done,"fulfillment_rate":round(done/max(1,total)*100,1),"resources_distributed_7d":distributed,"resources_received_7d":received,"urgent_open_requests":len(urgent),"urgent_requests":urgent,"movements_7d":movements}
@app.post("/api/assistant")
def staff_assistant(payload:dict):
    question=str(payload.get("question","")).strip()
    if not question or len(question)>1000:
        raise HTTPException(400,"Enter a question of 1,000 characters or fewer.")

    # Construct a strictly allowlisted, aggregate-only context server-side.
    # No applicant names, contact details, free-text notes, or individual records
    # are sent to the external model.
    statuses=query("SELECT status,COUNT(*) AS count FROM requests GROUP BY status ORDER BY status")
    urgent_open=one("SELECT COUNT(*) AS count FROM requests WHERE urgency='Urgent' AND status NOT IN ('Fulfilled','Cancelled')")
    low_stock=query(
        "SELECT name,quantity,unit,reorder_at FROM inventory "
        "WHERE quantity<=reorder_at ORDER BY quantity,name LIMIT 25"
    )
    upcoming_shifts=query(
        "SELECT shift_date,COUNT(*) AS count FROM shifts "
        "WHERE status='Scheduled' AND shift_date>=? GROUP BY shift_date ORDER BY shift_date LIMIT 14",
        (date.today().isoformat(),)
    )
    upcoming_deliveries=query(
        "SELECT scheduled_date,COUNT(*) AS count FROM deliveries "
        "WHERE status IN ('Scheduled','In Progress') AND scheduled_date>=? "
        "GROUP BY scheduled_date ORDER BY scheduled_date LIMIT 14",
        (date.today().isoformat(),)
    )
    movement_since=(date.today()-timedelta(days=6)).isoformat()
    movement=query(
        "SELECT COALESCE(SUM(CASE WHEN delta<0 THEN -delta ELSE 0 END),0) AS distributed, "
        "COALESCE(SUM(CASE WHEN delta>0 THEN delta ELSE 0 END),0) AS received "
        "FROM movements WHERE substr(created_at,1,10)>=?",
        (movement_since,)
    )[0]
    context={
        "generated_at":stamp(),
        "request_status_counts":statuses,
        "urgent_open_request_count":urgent_open["count"],
        "low_stock_items":low_stock,
        "upcoming_shift_counts_by_day":upcoming_shifts,
        "upcoming_delivery_counts_by_day":upcoming_deliveries,
        "last_7_days_resource_units":{"distributed":movement["distributed"],"received":movement["received"]},
        "data_limitations":[
            "Counts reflect records entered into this application.",
            "No applicant identity, contact details, case notes, or individual records are included.",
            "Low-stock item names are operational inventory labels, not beneficiary data."
        ]
    }
    try:
        result=answer_staff_question(question,context)
        result["generated_at"]=context["generated_at"]
        return result
    except AIUnavailable as exc:
        # Retain a transparent local summary when the external AI feature is off.
        q=question.lower()
        if any(word in q for word in ("inventory","stock","reorder")):
            answer=str(len(low_stock))+" inventory items are at or below reorder level: "+", ".join(x["name"] for x in low_stock[:8])
        elif "shift" in q or "volunteer" in q:
            answer=str(sum(x["count"] for x in upcoming_shifts))+" upcoming scheduled shifts are recorded."
        elif "delivery" in q:
            answer=str(sum(x["count"] for x in upcoming_deliveries))+" upcoming active deliveries are scheduled."
        elif "urgent" in q or "priority" in q:
            answer=str(urgent_open["count"])+" urgent requests remain open. Review the Requests screen for case-level details."
        else:
            total=sum(x["count"] for x in statuses)
            fulfilled=next((x["count"] for x in statuses if x["status"]=="Fulfilled"),0)
            answer=f"{total} total requests; {total-fulfilled} not marked fulfilled; {fulfilled} fulfilled. {movement['distributed']} resource units distributed in the last 7 days."
        return {
            "answer":answer,
            "generated_at":context["generated_at"],
            "source":"local database aggregates; Claude disabled or unavailable",
            "requires_staff_verification":True,
            "ai_status":str(exc)
        }


@app.post("/api/ai/intake-extract")
def ai_intake_extract(payload:dict):
    applicant_text=str(payload.get("text","")).strip()
    if not applicant_text or len(applicant_text)>5000:
        raise HTTPException(400,"Provide applicant text up to 5,000 characters.")
    try:
        return extract_intake(applicant_text)
    except AIUnavailable as exc:
        raise HTTPException(503,str(exc))


@app.post("/api/ai/weekly-report")
def weekly_report():
    d=report()
    low=[x for x in d["inventory"] if x["quantity"]<=x["reorder_at"]]
    report_text="Weekly operations snapshot: "+str(d["total_requests"])+" total requests; "+str(d["outstanding"])+" outstanding; "+str(d["fulfilled"])+" fulfilled; "+str(d["resources_distributed_7d"])+" resource units distributed in the last 7 days; "+str(d["urgent_open_requests"])+" urgent open requests. Restock watch: "+(", ".join(x["name"] for x in low) if low else "none")+". Review urgent requests, replenishment, and shift coverage. This summary reflects entered records, not independently verified impact."
    return {"report":report_text,"source":"local database summary","data":d}

@app.post("/api/ai/triage")
def triage(payload:dict):
    text=str(payload.get("text","")).strip()
    if not text or len(text)>5000:raise HTTPException(400,"Provide a request description up to 5,000 characters.")
    low=text.lower()
    need="Food assistance" if any(w in low for w in ("food","hungry","grocery","meal","pantry")) else "Hygiene supplies" if any(w in low for w in ("diaper","soap","hygiene","toothpaste")) else "Referral" if any(w in low for w in ("housing","employment","rent","utility")) else "Other"
    urgency="Urgent" if any(w in low for w in ("tonight","today","no food","emergency","infant formula")) else "Standard"
    return {"need":need,"urgency":urgency,"household_size":None,"missing_information":["Household size","Preferred contact method"],"suggested_next_step":"Confirm missing details and assign a staff reviewer.","staff_summary":"Rules-based suggestion; staff must verify all details.","source":"local"}
@app.post("/api/ai/draft")
def draft(payload:dict):
    context=str(payload.get("context","")).strip()
    if not context:raise HTTPException(400,"Draft context required.")
    return {"draft":"Hello,\n\nThank you for contacting our community pantry. A team member will review your message and follow up. This message does not confirm eligibility or guarantee services.\n\nThe Pantry Team","source":"local template","requires_human_approval":True}
@app.post("/api/messages/drafts")
def save_draft(x:Draft):
    mid=run("INSERT INTO messages(kind,recipient,subject,body,created_at) VALUES(?,?,?,?,?)",(x.kind,x.recipient,x.subject,x.body,stamp()))
    return one("SELECT * FROM messages WHERE id=?",(mid,))
@app.get("/api/messages")
def get_messages():return query("SELECT * FROM messages ORDER BY id DESC")
@app.post("/api/messages/{mid}/approve")
def approve_message(mid:int,payload:dict):
    if not payload.get("approved_by"):raise HTTPException(400,"Approver identity is required.")
    if not one("SELECT id FROM messages WHERE id=?",(mid,)):raise HTTPException(404,"Draft not found.")
    run("UPDATE messages SET status='Approved',approved_by=?,approved_at=? WHERE id=?",(payload["approved_by"],stamp(),mid))
    return one("SELECT * FROM messages WHERE id=?",(mid,))
@app.get("/api/export/requests")
def export_requests():
    data=query("SELECT ref,name,household,need,urgency,status,assigned_to,created_at FROM requests ORDER BY created_at DESC")
    out=io.StringIO(); writer=csv.DictWriter(out,fieldnames=list(data[0]) if data else ["ref"]); writer.writeheader()
    for row in data:
        for k,v in row.items():
            if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@","\t","\r")):row[k]="'"+v
        writer.writerow(row)
    return StreamingResponse(iter([out.getvalue()]),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=harborlight-requests.csv"})
