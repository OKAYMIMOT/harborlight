"""Harborlight V2 — nonprofit operations API.
Local-first pilot application. Use fictional data until security/privacy review.
"""
import os, sqlite3, secrets, hashlib, hmac, time, csv, io
from datetime import datetime, date
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

APP_ENV=os.getenv("APP_ENV","development").lower()
DB=os.getenv("DATABASE_PATH","./harborlight.db")
AUTH_DISABLED=os.getenv("AUTH_DISABLED","false").lower()=="true"
COOKIE_SECURE=os.getenv("COOKIE_SECURE","false").lower()=="true"
if APP_ENV=="production":
    raise RuntimeError("This reconstructed build is development-only. Production startup is blocked until authentication, authorization, CSRF protection, and audit controls are implemented and tested.")
app=FastAPI(title="Harborlight Operations",docs_url=None if APP_ENV=="production" else "/docs")
Path("static").mkdir(exist_ok=True)
app.mount("/static",StaticFiles(directory="static"),name="static")

def connect():
    c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON"); c.execute("PRAGMA busy_timeout=15000")
    return c
def query(sql,args=()):
    with connect() as c:return [dict(x) for x in c.execute(sql,args).fetchall()]
def one(sql,args=()):
    with connect() as c:
        x=c.execute(sql,args).fetchone(); return dict(x) if x else None
def run(sql,args=()):
    with connect() as c:
        cur=c.execute(sql,args); c.commit(); return cur.lastrowid
def stamp():return datetime.utcnow().isoformat(timespec="seconds")+"Z"
def init():
    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,ref TEXT UNIQUE,name TEXT NOT NULL,phone TEXT DEFAULT '',email TEXT DEFAULT '',household INTEGER DEFAULT 1,need TEXT NOT NULL,urgency TEXT DEFAULT 'Standard',notes TEXT DEFAULT '',status TEXT DEFAULT 'New',assigned_to TEXT DEFAULT '',created_at TEXT,updated_at TEXT,follow_up TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS inventory(id INTEGER PRIMARY KEY,name TEXT NOT NULL,category TEXT NOT NULL,quantity INTEGER NOT NULL DEFAULT 0,unit TEXT DEFAULT 'items',reorder_at INTEGER DEFAULT 10,location TEXT DEFAULT 'Pantry',updated_at TEXT);
        CREATE TABLE IF NOT EXISTS movements(id INTEGER PRIMARY KEY,item_id INTEGER,delta INTEGER,reason TEXT,note TEXT DEFAULT '',created_at TEXT,FOREIGN KEY(item_id) REFERENCES inventory(id));
        CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY,name TEXT NOT NULL,role TEXT NOT NULL,email TEXT DEFAULT '',phone TEXT DEFAULT '',availability TEXT DEFAULT '',status TEXT DEFAULT 'Active',skills TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS shifts(id INTEGER PRIMARY KEY,person_id INTEGER,title TEXT,shift_date TEXT,start_time TEXT,end_time TEXT,location TEXT,status TEXT DEFAULT 'Scheduled',FOREIGN KEY(person_id) REFERENCES people(id));
        CREATE TABLE IF NOT EXISTS donors(id INTEGER PRIMARY KEY,name TEXT,donor_type TEXT DEFAULT 'Individual',email TEXT DEFAULT '',phone TEXT DEFAULT '',contribution TEXT DEFAULT '',amount REAL DEFAULT 0,last_gift TEXT DEFAULT '',notes TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,kind TEXT,recipient TEXT,subject TEXT,body TEXT,status TEXT DEFAULT 'Draft',created_at TEXT,approved_by TEXT,approved_at TEXT);
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,password_hash TEXT,role TEXT DEFAULT 'admin',active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,user_id INTEGER,expires REAL,csrf TEXT,FOREIGN KEY(user_id) REFERENCES users(id));
        CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY,user_id INTEGER,action TEXT,detail TEXT,created_at TEXT);
        """)
        if c.execute("SELECT count(*) FROM inventory").fetchone()[0]==0 and os.getenv("SEED_DEMO_DATA","true").lower()=="true":
            c.executemany("INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at) VALUES(?,?,?,?,?,?,?)",[
            ("Rice, 5 lb","Dry goods",42,"bags",15,"Shelf A",stamp()),("Canned vegetables","Canned goods",86,"cans",30,"Shelf B",stamp()),("Peanut butter","Dry goods",18,"jars",20,"Shelf A",stamp())])
        c.commit()
init()

class Intake(BaseModel):
    name:str=Field(min_length=1,max_length=160); need:str=Field(min_length=1,max_length=200)
    household:int=Field(default=1,ge=1,le=30); phone:str=""; email:str=""; urgency:str="Standard"; notes:str=""
class Item(BaseModel):
    name:str; category:str; quantity:int=Field(ge=0); unit:str="items"; reorder_at:int=Field(default=10,ge=0); location:str="Pantry"
class Movement(BaseModel):
    delta:int; reason:str=Field(min_length=1,max_length=100); note:str=""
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
def health():return {"status":"ok","database":"SQLite","auth_enabled":not AUTH_DISABLED,"environment":APP_ENV}
@app.get("/api/requests")
def get_requests():return query("SELECT * FROM requests ORDER BY created_at DESC")
@app.post("/api/requests")
def add_request(x:Intake):
    ref="HL-"+secrets.token_hex(3).upper(); t=stamp()
    rid=run("INSERT INTO requests(ref,name,phone,email,household,need,urgency,notes,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(ref,x.name,x.phone,x.email,x.household,x.need,x.urgency,x.notes,t,t))
    return one("SELECT * FROM requests WHERE id=?",(rid,))
@app.patch("/api/requests/{rid}")
def update_request(rid:int,payload:dict):
    allowed={"status","assigned_to","urgency","follow_up","notes"}
    changes={k:v for k,v in payload.items() if k in allowed}
    if not changes:raise HTTPException(400,"No permitted fields supplied.")
    if not one("SELECT id FROM requests WHERE id=?",(rid,)):raise HTTPException(404,"Request not found.")
    changes["updated_at"]=stamp(); sql=",".join(f"{k}=?" for k in changes)
    run(f"UPDATE requests SET {sql} WHERE id=?",(*changes.values(),rid))
    return one("SELECT * FROM requests WHERE id=?",(rid,))
@app.get("/api/inventory")
def get_inventory():return query("SELECT * FROM inventory ORDER BY name")
@app.post("/api/inventory")
def add_item(x:Item):
    iid=run("INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at) VALUES(?,?,?,?,?,?,?)",(x.name,x.category,x.quantity,x.unit,x.reorder_at,x.location,stamp()))
    if x.quantity:run("INSERT INTO movements(item_id,delta,reason,created_at) VALUES(?,?,?,?)",(iid,x.quantity,"Opening balance",stamp()))
    return one("SELECT * FROM inventory WHERE id=?",(iid,))
@app.post("/api/inventory/{iid}/movement")
def movement(iid:int,x:Movement):
    with connect() as c:
        item=c.execute("SELECT quantity FROM inventory WHERE id=?",(iid,)).fetchone()
        if not item:raise HTTPException(404,"Inventory item not found.")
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
    if x.person_id and not one("SELECT id FROM people WHERE id=?",(x.person_id,)):raise HTTPException(404,"Person not found.")
    sid=run("INSERT INTO shifts(person_id,title,shift_date,start_time,end_time,location) VALUES(?,?,?,?,?,?)",(x.person_id,x.title,x.shift_date,x.start_time,x.end_time,x.location))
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
    return {"generated_at":stamp(),"status":status,"needs":needs,"inventory":inv,"total_requests":total,"fulfilled":done,"outstanding":total-done,"fulfillment_rate":round(done/max(1,total)*100,1)}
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
