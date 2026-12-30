"""Harborlight V2 — nonprofit operations API.
Local-first pilot application. Use fictional data until security/privacy review.
"""
import os, sqlite3, secrets, hashlib, hmac, time, csv, io, contextvars, json, base64, struct, smtplib, ssl, re
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from cryptography.fernet import Fernet
from email.message import EmailMessage
from urllib.parse import quote
import httpx

APP_ENV_VALUE=os.getenv("APP_ENV","development").strip().lower()
if APP_ENV_VALUE in ("production","prod","staging"):
    APP_ENV="production"
elif APP_ENV_VALUE in ("development","dev","local","test","testing"):
    APP_ENV="development"
else:
    raise RuntimeError("Unsupported APP_ENV. Use development, test, staging, or production.")
DATABASE_URL=os.getenv("DATABASE_URL","").strip()
DB=os.getenv("DATABASE_PATH","./harborlight.db")
DB_BACKEND="postgresql" if DATABASE_URL else "sqlite"
try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg=None
    dict_row=None
if DATABASE_URL and psycopg is None:
    raise RuntimeError("DATABASE_URL is set but psycopg is not installed.")
DB_INTEGRITY_ERRORS=(sqlite3.IntegrityError,) + ((psycopg.IntegrityError,) if psycopg else ())
AUTH_DISABLED=os.getenv("AUTH_DISABLED","false").lower()=="true"
MFA_REQUIRED_FOR_ADMINS=os.getenv("MFA_REQUIRED_FOR_ADMINS","false").lower()=="true"
COOKIE_SECURE=os.getenv("COOKIE_SECURE","false").lower()=="true"
ADMIN_EMAIL=os.getenv("ADMIN_EMAIL","admin@harborlight.local").strip().lower()
ADMIN_PASSWORD=os.getenv("ADMIN_PASSWORD","")
PASSWORD_MIN_LENGTH=8
SESSION_HOURS=int(os.getenv("SESSION_HOURS","12"))
SESSION_IDLE_MINUTES=max(5,min(1440,int(os.getenv("SESSION_IDLE_MINUTES","60"))))
LOGIN_RATE_LIMIT_WINDOW_SECONDS=max(60,int(os.getenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS","900")))
LOGIN_RATE_LIMIT_LOCKOUT_SECONDS=max(60,int(os.getenv("LOGIN_RATE_LIMIT_LOCKOUT_SECONDS","900")))
LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS=max(3,int(os.getenv("LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS","8")))
LOGIN_RATE_LIMIT_IP_ATTEMPTS=max(LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS,int(os.getenv("LOGIN_RATE_LIMIT_IP_ATTEMPTS","40")))
LOGIN_RATE_LIMIT_SECRET_CONFIGURED=os.getenv("LOGIN_RATE_LIMIT_SECRET","")
PUBLIC_INTAKE_RATE_LIMIT_SECRET=os.getenv("PUBLIC_INTAKE_RATE_LIMIT_SECRET","").strip()
SEED_DEMO_DATA=os.getenv("SEED_DEMO_DATA","false").lower()=="true"
MFA_ENCRYPTION_KEY_CONFIGURED=os.getenv("MFA_ENCRYPTION_KEY","").strip()
SMTP_HOST=os.getenv("SMTP_HOST","").strip()
SMTP_PORT=int(os.getenv("SMTP_PORT","587"))
SMTP_USERNAME=os.getenv("SMTP_USERNAME","").strip()
SMTP_PASSWORD=os.getenv("SMTP_PASSWORD","")
SMTP_FROM=os.getenv("SMTP_FROM","").strip()
SMTP_USE_SSL=os.getenv("SMTP_USE_SSL","false").lower()=="true"
SMTP_TIMEOUT_SECONDS=max(3,min(30,int(os.getenv("SMTP_TIMEOUT_SECONDS","10"))))
OUTBOUND_EMAIL_ENABLED=os.getenv("OUTBOUND_EMAIL_ENABLED","false").lower()=="true"
APP_BASE_URL=os.getenv("APP_BASE_URL","").strip().rstrip("/")
MFA_FERNET=Fernet(MFA_ENCRYPTION_KEY_CONFIGURED.encode("ascii")) if MFA_ENCRYPTION_KEY_CONFIGURED else None
LOGIN_RATE_LIMIT_SECRET=(LOGIN_RATE_LIMIT_SECRET_CONFIGURED or ADMIN_PASSWORD or "harborlight-development-rate-limit-key").encode("utf-8")
_current_user_id=contextvars.ContextVar("current_user_id",default=None)
_current_org_id=contextvars.ContextVar("current_org_id",default=None)
_auth_lookup=contextvars.ContextVar("auth_lookup",default=False)
DEFAULT_ORG_ID=None

if APP_ENV=="production":
    if AUTH_DISABLED: raise RuntimeError("AUTH_DISABLED must be false in production.")
    if not DATABASE_URL: raise RuntimeError("Production requires DATABASE_URL with managed PostgreSQL; SQLite is development/test only.")
    if SEED_DEMO_DATA: raise RuntimeError("SEED_DEMO_DATA must be false in production.")
    if not COOKIE_SECURE: raise RuntimeError("COOKIE_SECURE must be true in production HTTPS deployments.")
    if not MFA_REQUIRED_FOR_ADMINS: raise RuntimeError("MFA_REQUIRED_FOR_ADMINS must be true in production.")
    if len(LOGIN_RATE_LIMIT_SECRET_CONFIGURED.encode("utf-8"))<32: raise RuntimeError("Production requires a dedicated LOGIN_RATE_LIMIT_SECRET of at least 32 characters.")
    if len(PUBLIC_INTAKE_RATE_LIMIT_SECRET)<32: raise RuntimeError("Production requires a dedicated PUBLIC_INTAKE_RATE_LIMIT_SECRET of at least 32 characters.")
    if MFA_FERNET is None: raise RuntimeError("Production requires a dedicated MFA_ENCRYPTION_KEY (Fernet key).")
    if not SMTP_HOST or not SMTP_FROM or not APP_BASE_URL.startswith("https://"): raise RuntimeError("Production requires SMTP_HOST, SMTP_FROM, and an HTTPS APP_BASE_URL for account recovery.")
    if bool(SMTP_USERNAME)!=bool(SMTP_PASSWORD): raise RuntimeError("SMTP_USERNAME and SMTP_PASSWORD must be configured together.")
app=FastAPI(title="Harborlight Operations",docs_url=None if APP_ENV=="production" else "/docs")
app.add_middleware(GZipMiddleware, minimum_size=500)
Path("static").mkdir(exist_ok=True)
app.mount("/static",StaticFiles(directory="static"),name="static")

class PostgresConnection:
    """Small DB-API adapter for the application qmark SQL."""
    def __init__(self,raw): self.raw=raw
    def execute(self,sql,args=()):
        stripped=sql.strip().upper()
        if APP_ENV=="production" and (
            stripped.startswith("CREATE TABLE IF NOT EXISTS")
            or stripped.startswith("CREATE INDEX IF NOT EXISTS")
            or stripped.startswith("CREATE UNIQUE INDEX IF NOT EXISTS")
        ):
            return self.raw.execute("SELECT 1")
        sql=sql.replace("BEGIN IMMEDIATE","BEGIN")
        return self.raw.execute(sql.replace("?","%s"),args)
    def executescript(self,script):
        for statement in script.split(";"):
            if statement.strip(): self.execute(statement)
    def executemany(self,sql,rows):
        with self.raw.cursor() as cur:
            return cur.executemany(sql.replace('?', '%s'),rows)
    def commit(self): self.raw.commit()
    def __enter__(self): return self
    def __exit__(self,exc_type,exc,tb):
        try:
            if exc_type is None: self.raw.commit()
            else: self.raw.rollback()
        finally: self.raw.close()

def connect():
    if DATABASE_URL:
        raw=psycopg.connect(DATABASE_URL,row_factory=dict_row,connect_timeout=10)
        org_id=_current_org_id.get() or DEFAULT_ORG_ID
        raw.execute("SELECT set_config('app.current_org_id', %s, false)",(str(org_id or ""),))
        raw.execute("SELECT set_config('app.auth_lookup', %s, false)",("true" if _auth_lookup.get() else "false",))
        return PostgresConnection(raw)
    c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON"); c.execute("PRAGMA busy_timeout=15000")
    c.execute("PRAGMA synchronous=NORMAL"); c.execute("PRAGMA temp_store=MEMORY")
    return c
def query(sql,args=()):
    with connect() as c: return [dict(x) for x in c.execute(sql,args).fetchall()]
def one(sql,args=()):
    with connect() as c:
        x=c.execute(sql,args).fetchone(); return dict(x) if x else None
def run(sql,args=()):
    with connect() as c:
        if DATABASE_URL and sql.lstrip().upper().startswith("INSERT INTO ") and not sql.lstrip().upper().startswith("INSERT INTO SESSIONS"):
            row=c.execute(sql.rstrip().rstrip(";")+" RETURNING id",args).fetchone()
            return row["id"]
        cur=c.execute(sql,args)
        if DATABASE_URL: return None
        return cur.lastrowid
def stamp():return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")+"Z"

def _normalize_email_recipient(value):
    address=str(value or "").strip().lower()
    if len(address)>254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",address):
        raise HTTPException(400,"A valid email recipient is required.")
    return address

def _recipient_hash(channel,address):
    return hashlib.sha256((channel+":"+address).encode("utf-8")).hexdigest()


def _record_fulfillment_event(c,request_id,event_type,note,actor,org_id):
    c.execute("INSERT INTO fulfillment_events(request_id,event_type,note,actor,created_at,org_id) VALUES(?,?,?,?,?,?)",
              (request_id,event_type,note or "",actor or "",stamp(),org_id))

from server.audit import _audit_digest, _audit_lock, append_audit_event, verify_audit_chain  # noqa: E402,F401

def init():
    with connect() as c:
        if not DATABASE_URL:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA cache_size=-16000")
        schema = """
        CREATE TABLE IF NOT EXISTS organizations(id INTEGER PRIMARY KEY,name TEXT NOT NULL,slug TEXT NOT NULL UNIQUE,created_at TEXT);
        CREATE TABLE IF NOT EXISTS login_rate_limits(bucket_hash TEXT PRIMARY KEY,window_started REAL NOT NULL,attempts INTEGER NOT NULL,blocked_until REAL NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS public_intake_rate_limits(bucket_hash TEXT PRIMARY KEY,window_started REAL NOT NULL,submissions INTEGER NOT NULL,blocked_until REAL NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,ref TEXT UNIQUE,name TEXT NOT NULL,phone TEXT DEFAULT '',email TEXT DEFAULT '',household INTEGER DEFAULT 1,need TEXT NOT NULL,urgency TEXT DEFAULT 'Standard',notes TEXT DEFAULT '',status TEXT DEFAULT 'New',assigned_to TEXT DEFAULT '',created_at TEXT,updated_at TEXT,follow_up TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS inventory(id INTEGER PRIMARY KEY,name TEXT NOT NULL,category TEXT NOT NULL,quantity INTEGER NOT NULL DEFAULT 0,unit TEXT DEFAULT 'items',reorder_at INTEGER DEFAULT 10,location TEXT DEFAULT 'Pantry',updated_at TEXT);
        CREATE TABLE IF NOT EXISTS movements(id INTEGER PRIMARY KEY,item_id INTEGER,delta INTEGER,reason TEXT,note TEXT DEFAULT '',created_at TEXT,FOREIGN KEY(item_id) REFERENCES inventory(id));
        CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY,name TEXT NOT NULL,role TEXT NOT NULL,email TEXT DEFAULT '',phone TEXT DEFAULT '',availability TEXT DEFAULT '',status TEXT DEFAULT 'Active',skills TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS shifts(id INTEGER PRIMARY KEY,person_id INTEGER,title TEXT,shift_date TEXT,start_time TEXT,end_time TEXT,location TEXT,status TEXT DEFAULT 'Scheduled',capacity INTEGER DEFAULT 1,required_skills TEXT DEFAULT '',FOREIGN KEY(person_id) REFERENCES people(id));
        CREATE TABLE IF NOT EXISTS volunteer_shift_assignments(id INTEGER PRIMARY KEY,shift_id BIGINT NOT NULL,person_id BIGINT NOT NULL,status TEXT NOT NULL DEFAULT 'Assigned' CHECK(status IN ('Assigned','Confirmed','Checked in','Completed','No-show','Cancelled')),check_in_at TEXT,check_out_at TEXT,notes TEXT DEFAULT '',created_by TEXT DEFAULT '',created_at TEXT NOT NULL,org_id BIGINT NOT NULL,UNIQUE(shift_id,person_id),FOREIGN KEY(shift_id) REFERENCES shifts(id),FOREIGN KEY(person_id) REFERENCES people(id),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS donors(id INTEGER PRIMARY KEY,name TEXT,donor_type TEXT DEFAULT 'Individual',email TEXT DEFAULT '',phone TEXT DEFAULT '',contribution TEXT DEFAULT '',amount REAL DEFAULT 0,last_gift TEXT DEFAULT '',notes TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS donations(id INTEGER PRIMARY KEY,donor_id BIGINT NOT NULL,receipt_ref TEXT NOT NULL UNIQUE,donation_type TEXT NOT NULL CHECK(donation_type IN ('Monetary','In-kind')),amount NUMERIC(14,2) NOT NULL DEFAULT 0,currency TEXT NOT NULL DEFAULT 'USD',payment_method TEXT DEFAULT '',received_at TEXT NOT NULL,restricted_purpose TEXT DEFAULT '',in_kind_description TEXT DEFAULT '',acknowledgement_status TEXT NOT NULL DEFAULT 'Pending' CHECK(acknowledgement_status IN ('Pending','Acknowledged','Not requested')),acknowledgement_note TEXT DEFAULT '',acknowledged_at TEXT,notes TEXT DEFAULT '',created_by TEXT DEFAULT '',created_at TEXT NOT NULL,org_id BIGINT NOT NULL,FOREIGN KEY(donor_id) REFERENCES donors(id),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,kind TEXT,recipient TEXT,subject TEXT,body TEXT,status TEXT DEFAULT 'Draft',created_at TEXT,approved_by TEXT,approved_at TEXT);
        CREATE TABLE IF NOT EXISTS communication_consents(id INTEGER PRIMARY KEY,recipient_hash TEXT NOT NULL,channel TEXT NOT NULL CHECK(channel='email'),status TEXT NOT NULL CHECK(status IN ('opted_in','opted_out')),consent_source TEXT NOT NULL,verified_at TEXT,updated_by TEXT DEFAULT '',created_at TEXT NOT NULL,updated_at TEXT NOT NULL,org_id BIGINT NOT NULL,UNIQUE(org_id,channel,recipient_hash),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS message_delivery_attempts(id INTEGER PRIMARY KEY,message_id BIGINT NOT NULL,recipient_hash TEXT NOT NULL,channel TEXT NOT NULL,status TEXT NOT NULL CHECK(status IN ('Sending','Accepted','Failed')),provider TEXT NOT NULL,attempted_at TEXT NOT NULL,completed_at TEXT,error_code TEXT DEFAULT '',org_id BIGINT NOT NULL,FOREIGN KEY(message_id) REFERENCES messages(id),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,password_hash TEXT,role TEXT DEFAULT 'admin',active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,user_id INTEGER,expires REAL,csrf TEXT,FOREIGN KEY(user_id) REFERENCES users(id));
        CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY,user_id INTEGER,action TEXT,detail TEXT,created_at TEXT);
        CREATE TABLE IF NOT EXISTS password_reset_tokens(id INTEGER PRIMARY KEY,user_id BIGINT NOT NULL,token_hash TEXT NOT NULL UNIQUE,expires_at DOUBLE PRECISION NOT NULL,used_at DOUBLE PRECISION,created_at DOUBLE PRECISION NOT NULL,org_id BIGINT NOT NULL,FOREIGN KEY(user_id) REFERENCES users(id),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS request_assessments(id INTEGER PRIMARY KEY,request_id BIGINT NOT NULL,result TEXT NOT NULL,notes TEXT DEFAULT '',assessed_by TEXT DEFAULT '',created_at TEXT NOT NULL,org_id BIGINT NOT NULL,FOREIGN KEY(request_id) REFERENCES requests(id),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS fulfillment_allocations(id INTEGER PRIMARY KEY,request_id BIGINT NOT NULL,item_id BIGINT NOT NULL,quantity INTEGER NOT NULL CHECK(quantity>0),status TEXT NOT NULL DEFAULT 'Reserved' CHECK(status IN ('Reserved','Fulfilled','Cancelled')),created_by TEXT DEFAULT '',created_at TEXT NOT NULL,fulfilled_at TEXT,org_id BIGINT NOT NULL,FOREIGN KEY(request_id) REFERENCES requests(id),FOREIGN KEY(item_id) REFERENCES inventory(id),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS fulfillment_events(id INTEGER PRIMARY KEY,request_id BIGINT NOT NULL,event_type TEXT NOT NULL,note TEXT DEFAULT '',actor TEXT DEFAULT '',created_at TEXT NOT NULL,org_id BIGINT NOT NULL,FOREIGN KEY(request_id) REFERENCES requests(id),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS providers(id INTEGER PRIMARY KEY,name TEXT NOT NULL,contact_name TEXT DEFAULT '',contact_email TEXT DEFAULT '',phone TEXT DEFAULT '',website TEXT DEFAULT '',services TEXT NOT NULL,service_areas TEXT DEFAULT '',eligibility TEXT DEFAULT '',referral_instructions TEXT DEFAULT '',active INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,org_id BIGINT NOT NULL,FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS referrals(id INTEGER PRIMARY KEY,request_id BIGINT NOT NULL,provider_id BIGINT NOT NULL,status TEXT NOT NULL DEFAULT 'Draft' CHECK(status IN ('Draft','Sent','Accepted','Declined','Completed','Cancelled')),referral_method TEXT DEFAULT '',follow_up_at TEXT DEFAULT '',notes TEXT DEFAULT '',outcome_note TEXT DEFAULT '',created_by TEXT DEFAULT '',created_at TEXT NOT NULL,updated_at TEXT NOT NULL,sent_at TEXT,responded_at TEXT,completed_at TEXT,org_id BIGINT NOT NULL,FOREIGN KEY(request_id) REFERENCES requests(id),FOREIGN KEY(provider_id) REFERENCES providers(id),FOREIGN KEY(org_id) REFERENCES organizations(id));

        CREATE TABLE IF NOT EXISTS provider_followup_tasks(id INTEGER PRIMARY KEY,referral_id BIGINT NOT NULL,follow_up_at TEXT NOT NULL,channel TEXT NOT NULL CHECK(channel IN ('Email','Phone','Portal','In person','Other')),status TEXT NOT NULL DEFAULT 'Scheduled' CHECK(status IN ('Scheduled','Completed','Cancelled')),notes TEXT DEFAULT '',outcome TEXT DEFAULT '',created_by TEXT DEFAULT '',created_at TEXT NOT NULL,completed_at TEXT,org_id BIGINT NOT NULL,FOREIGN KEY(referral_id) REFERENCES referrals(id),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS provider_communication_logs(id INTEGER PRIMARY KEY,referral_id BIGINT NOT NULL,message_id BIGINT NOT NULL,recipient_hash TEXT NOT NULL,created_by TEXT DEFAULT '',created_at TEXT NOT NULL,org_id BIGINT NOT NULL,FOREIGN KEY(referral_id) REFERENCES referrals(id),FOREIGN KEY(message_id) REFERENCES messages(id),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS resource_assets(id INTEGER PRIMARY KEY,name TEXT NOT NULL,category TEXT NOT NULL,tracking_mode TEXT NOT NULL DEFAULT 'lot' CHECK(tracking_mode IN ('lot','asset')),unit TEXT NOT NULL DEFAULT 'items',storage_location TEXT DEFAULT 'Warehouse',condition TEXT NOT NULL DEFAULT 'Good' CHECK(condition IN ('New','Good','Fair','Needs Repair')),expiration_date TEXT DEFAULT '',serial_number TEXT DEFAULT '',quantity_available INTEGER NOT NULL DEFAULT 0 CHECK(quantity_available>=0),quantity_reserved INTEGER NOT NULL DEFAULT 0 CHECK(quantity_reserved>=0),estimated_market_value NUMERIC(14,2) NOT NULL DEFAULT 0,contribution_value NUMERIC(14,2) NOT NULL DEFAULT 0,restrictions TEXT DEFAULT '',status TEXT NOT NULL DEFAULT 'Available' CHECK(status IN ('Available','Reserved','In Transit','Distributed','Reconciled')),created_at TEXT NOT NULL,updated_at TEXT NOT NULL,org_id BIGINT NOT NULL,FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS partner_organizations(id INTEGER PRIMARY KEY,name TEXT NOT NULL,partner_org_slug TEXT NOT NULL,relationship_status TEXT NOT NULL DEFAULT 'Pending' CHECK(relationship_status IN ('Pending','Active','Suspended')),share_inventory_offers INTEGER NOT NULL DEFAULT 0,share_requests INTEGER NOT NULL DEFAULT 0,contact_email TEXT DEFAULT '',service_area TEXT DEFAULT '',created_at TEXT NOT NULL,updated_at TEXT NOT NULL,org_id BIGINT NOT NULL,UNIQUE(org_id,partner_org_slug),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS partner_transfers(id INTEGER PRIMARY KEY,partner_id BIGINT NOT NULL,asset_id BIGINT NOT NULL,direction TEXT NOT NULL CHECK(direction IN ('Offer','Request')),quantity INTEGER NOT NULL CHECK(quantity>0),status TEXT NOT NULL DEFAULT 'Proposed' CHECK(status IN ('Proposed','Approved','In Transit','Received','Declined','Cancelled')),notes TEXT DEFAULT '',approved_by TEXT DEFAULT '',approved_at TEXT,received_at TEXT,receipt_note TEXT DEFAULT '',created_by TEXT DEFAULT '',created_at TEXT NOT NULL,updated_at TEXT NOT NULL,org_id BIGINT NOT NULL,FOREIGN KEY(partner_id) REFERENCES partner_organizations(id),FOREIGN KEY(asset_id) REFERENCES resource_assets(id),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS logistics_deliveries(id INTEGER PRIMARY KEY,transfer_id BIGINT,request_id BIGINT,operation_type TEXT NOT NULL CHECK(operation_type IN ('Pickup','Delivery')),assigned_to TEXT DEFAULT '',scheduled_date TEXT NOT NULL,time_window TEXT DEFAULT '',address TEXT NOT NULL,manifest_json TEXT NOT NULL DEFAULT '[]',status TEXT NOT NULL DEFAULT 'Scheduled' CHECK(status IN ('Scheduled','In Transit','Delivered','Failed','Rescheduled','Cancelled')),collection_evidence TEXT DEFAULT '',proof_of_delivery TEXT DEFAULT '',failure_reason TEXT DEFAULT '',created_by TEXT DEFAULT '',created_at TEXT NOT NULL,updated_at TEXT NOT NULL,org_id BIGINT NOT NULL,FOREIGN KEY(transfer_id) REFERENCES partner_transfers(id),FOREIGN KEY(request_id) REFERENCES requests(id),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS attention_dismissals(id INTEGER PRIMARY KEY,item_key TEXT NOT NULL,action TEXT NOT NULL CHECK(action IN ('dismissed','snoozed','restored')),reason TEXT DEFAULT '',snooze_until TEXT DEFAULT '',actor TEXT DEFAULT '',created_at TEXT NOT NULL,org_id BIGINT NOT NULL,FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS knowledge_documents(id INTEGER PRIMARY KEY,slug TEXT NOT NULL,title TEXT NOT NULL,category TEXT NOT NULL DEFAULT 'Operations',body TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'Published' CHECK(status IN ('Draft','Published','Archived')),updated_by TEXT DEFAULT '',created_at TEXT NOT NULL,updated_at TEXT NOT NULL,org_id BIGINT NOT NULL,UNIQUE(org_id,slug),FOREIGN KEY(org_id) REFERENCES organizations(id));
        CREATE TABLE IF NOT EXISTS nl_action_drafts(id INTEGER PRIMARY KEY,draft_token TEXT NOT NULL UNIQUE,action_type TEXT NOT NULL CHECK(action_type IN ('inventory_receipt','donation_record','household_request')),raw_instruction TEXT NOT NULL,parsed_json TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending','Confirmed','Cancelled')),idempotency_key TEXT DEFAULT '',result_json TEXT DEFAULT '',created_by TEXT DEFAULT '',confirmed_by TEXT DEFAULT '',created_at TEXT NOT NULL,confirmed_at TEXT,org_id BIGINT NOT NULL,FOREIGN KEY(org_id) REFERENCES organizations(id));        """
        if DATABASE_URL:
            schema=schema.replace("id INTEGER PRIMARY KEY","id BIGSERIAL PRIMARY KEY")
            schema=schema.replace("window_started REAL","window_started DOUBLE PRECISION").replace("blocked_until REAL","blocked_until DOUBLE PRECISION")
        c.executescript(schema)
        audit_columns={item[0] for item in c.execute("SELECT * FROM audit_log LIMIT 0").description}
        for column in ("previous_hash","entry_hash"):
            if column not in audit_columns:
                c.execute("ALTER TABLE audit_log ADD COLUMN "+column+" TEXT")
        # Additive session-hardening migration: existing cookies expire and users re-authenticate.
        user_columns={item[0] for item in c.execute("SELECT * FROM users LIMIT 0").description}
        if "session_version" not in user_columns:
            c.execute("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 1")
        for column,definition in (
            ("mfa_secret","TEXT"),
            ("mfa_enabled","INTEGER NOT NULL DEFAULT 0"),
            ("mfa_last_counter","INTEGER NOT NULL DEFAULT -1"),
            ("mfa_recovery_codes","TEXT NOT NULL DEFAULT '[]'"),
        ):
            if column not in user_columns:
                c.execute("ALTER TABLE users ADD COLUMN "+column+" "+definition)
        session_columns={item[0] for item in c.execute("SELECT * FROM sessions LIMIT 0").description}
        session_time_type="DOUBLE PRECISION" if DATABASE_URL else "REAL"
        for column,definition in (
            ("created_at",session_time_type+" NOT NULL DEFAULT 0"),
            ("last_seen_at",session_time_type+" NOT NULL DEFAULT 0"),
            ("ip_hash","TEXT NOT NULL DEFAULT ''"),
            ("user_agent_hash","TEXT NOT NULL DEFAULT ''"),
            ("session_version","INTEGER NOT NULL DEFAULT 1"),
        ):
            if column not in session_columns:
                c.execute("ALTER TABLE sessions ADD COLUMN "+column+" "+definition)
        org_columns={item[0] for item in c.execute("SELECT * FROM organizations LIMIT 0").description}
        for column,definition in (
            ("tagline","TEXT NOT NULL DEFAULT 'Simple daily food pantry care.'"),
            ("city_region","TEXT NOT NULL DEFAULT ''"),
            ("primary_color","TEXT NOT NULL DEFAULT '#153c32'"),
            ("accent_color","TEXT NOT NULL DEFAULT '#2e6f5e'"),
            ("logo_data","TEXT NOT NULL DEFAULT ''"),
            ("default_language","TEXT NOT NULL DEFAULT 'en'"),
            ("currency_code","TEXT NOT NULL DEFAULT 'USD'"),
            ("currency_symbol","TEXT NOT NULL DEFAULT '$'"),
            ("unit_system","TEXT NOT NULL DEFAULT 'imperial'"),
            ("country_code","TEXT NOT NULL DEFAULT 'US'"),
            ("custom_domain","TEXT NOT NULL DEFAULT ''"),
            ("suspended","INTEGER NOT NULL DEFAULT 0"),
        ):
            if column not in org_columns:
                c.execute("ALTER TABLE organizations ADD COLUMN "+column+" "+definition)
        global DEFAULT_ORG_ID
        organization=c.execute("SELECT id FROM organizations WHERE slug='harborlight-default'").fetchone()
        if not organization:
            c.execute("INSERT INTO organizations(name,slug,created_at) VALUES(?,?,?)",(os.getenv("ORGANIZATION_NAME","Harborlight Workspace"),"harborlight-default",stamp()))
            organization=c.execute("SELECT id FROM organizations WHERE slug='harborlight-default'").fetchone()
        DEFAULT_ORG_ID=organization["id"]
        tenant_tables=("requests","inventory","movements","people","shifts","volunteer_shift_assignments","donors","donations","messages","users","sessions","audit_log","password_reset_tokens","request_assessments","fulfillment_allocations","fulfillment_events","communication_consents","message_delivery_attempts","providers","referrals","provider_followup_tasks","provider_communication_logs","resource_assets","partner_organizations","partner_transfers","logistics_deliveries","attention_dismissals","knowledge_documents","nl_action_drafts")
        c.execute("CREATE INDEX IF NOT EXISTS idx_fulfillment_allocations_item_status ON fulfillment_allocations(item_id,status)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_message_delivery_attempts_message ON message_delivery_attempts(message_id,id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_communication_consents_recipient ON communication_consents(channel,recipient_hash)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_fulfillment_allocations_request ON fulfillment_allocations(request_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_fulfillment_events_request ON fulfillment_events(request_id,id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_request_assessments_request ON request_assessments(request_id,id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_providers_org_active ON providers(org_id,active)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_referrals_request ON referrals(org_id,request_id,id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_referrals_followup ON referrals(org_id,status,follow_up_at)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_provider_followup_due ON provider_followup_tasks(org_id,status,follow_up_at)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_provider_communications_referral ON provider_communication_logs(org_id,referral_id,id)")
        # Never disable tenant RLS during application startup. Fresh schemas have
        # RLS disabled until the policy installation below; already protected
        # tables remain protected throughout a restart. Legacy backfills must be
        # performed as an explicit, controlled migration rather than by briefly
        # exposing every tenant table to unrestricted queries.
        for table in tenant_tables:
            columns={item[0] for item in c.execute("SELECT * FROM "+table+" LIMIT 0").description}
            if "org_id" not in columns:
                c.execute("ALTER TABLE "+table+(" ADD COLUMN org_id BIGINT REFERENCES organizations(id)" if DATABASE_URL else " ADD COLUMN org_id INTEGER REFERENCES organizations(id)"))
            c.execute("UPDATE "+table+" SET org_id=? WHERE org_id IS NULL",(DEFAULT_ORG_ID,))
            if DATABASE_URL:
                c.execute("ALTER TABLE "+table+" ALTER COLUMN org_id SET NOT NULL")
            c.execute("CREATE INDEX IF NOT EXISTS idx_"+table+"_org_id ON "+table+"(org_id)")
        req_columns={item[0] for item in c.execute("SELECT * FROM requests LIMIT 0").description}
        for column,definition in (
            ("qr_token","TEXT NOT NULL DEFAULT ''"),
            ("children_count","INTEGER NOT NULL DEFAULT 0"),
            ("adults_count","INTEGER NOT NULL DEFAULT 0"),
            ("seniors_count","INTEGER NOT NULL DEFAULT 0"),
            ("dietary_flags","TEXT NOT NULL DEFAULT '[]'"),
        ):
            if column not in req_columns:
                c.execute("ALTER TABLE requests ADD COLUMN "+column+" "+definition)
        shift_columns={item[0] for item in c.execute("SELECT * FROM shifts LIMIT 0").description}
        if "capacity" not in shift_columns:c.execute("ALTER TABLE shifts ADD COLUMN capacity INTEGER DEFAULT 1")
        if "required_skills" not in shift_columns:c.execute("ALTER TABLE shifts ADD COLUMN required_skills TEXT DEFAULT ''")
        c.execute("CREATE INDEX IF NOT EXISTS idx_volunteer_shift_assignments_shift ON volunteer_shift_assignments(org_id,shift_id,status)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_volunteer_shift_assignments_person ON volunteer_shift_assignments(org_id,person_id,status)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_attention_dismissals_key ON attention_dismissals(org_id,item_key,id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_knowledge_documents_status ON knowledge_documents(org_id,status)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_nl_action_drafts_token ON nl_action_drafts(org_id,draft_token)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_requests_org_created ON requests(org_id,created_at)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_requests_org_status ON requests(org_id,status)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_inventory_org_name ON inventory(org_id,name)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_movements_org_created ON movements(org_id,created_at)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_people_org_name ON people(org_id,name)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_shifts_org_date ON shifts(org_id,shift_date,start_time)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_donors_org_gift ON donors(org_id,last_gift)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_donations_org_donor ON donations(org_id,donor_id,received_at)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_users_org_active ON users(org_id,active)")
        if DATABASE_URL:
            for table in tenant_tables:
                c.execute("ALTER TABLE "+table+" ENABLE ROW LEVEL SECURITY")
                c.execute("ALTER TABLE "+table+" FORCE ROW LEVEL SECURITY")
                policy="tenant_scope_"+table
                c.execute("DROP POLICY IF EXISTS "+policy+" ON "+table)
                if table in ("users","sessions","password_reset_tokens"):
                    expression="(org_id = NULLIF(current_setting('app.current_org_id', true), '')::BIGINT OR current_setting('app.auth_lookup', true) = 'true')"
                else:
                    expression="(org_id = NULLIF(current_setting('app.current_org_id', true), '')::BIGINT)"
                c.execute("CREATE POLICY "+policy+" ON "+table+" USING "+expression+" WITH CHECK (org_id = NULLIF(current_setting('app.current_org_id', true), '')::BIGINT)")
            c.execute("SELECT set_config('app.current_org_id', %s, false)",(str(DEFAULT_ORG_ID),))
            c.execute("SELECT set_config('app.auth_lookup', 'false', false)")
        if c.execute("SELECT count(*) AS total FROM inventory").fetchone()["total"]==0 and os.getenv("SEED_DEMO_DATA","false").lower()=="true":
            c.executemany("INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?)",[
            ("Rice, 5 lb","Dry goods",42,"bags",15,"Shelf A",stamp(),DEFAULT_ORG_ID),("Canned vegetables","Canned goods",86,"cans",30,"Shelf B",stamp(),DEFAULT_ORG_ID),("Peanut butter","Dry goods",18,"jars",20,"Shelf A",stamp(),DEFAULT_ORG_ID)])
        if c.execute("SELECT count(*) AS total FROM knowledge_documents").fetchone()["total"]==0 and os.getenv("SEED_DEMO_DATA","false").lower()=="true":
            now_ts=stamp()
            c.executemany("INSERT INTO knowledge_documents(slug,title,category,body,status,updated_by,created_at,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?,?)",[
                ("intake-dignity-guidelines","Household Intake & Dignity Guidelines","Intake","Greet every household warmly. Collect only the minimum information required for pantry service (household name, household size, food need, and optional contact details). Government ID is not required unless explicitly specified by an approved program policy. Staff — never software — make all service decisions.","Published","system",now_ts,now_ts,DEFAULT_ORG_ID),
                ("food-safety-receiving","Food Safety & Receiving Procedure","Food Safety","Inspect all incoming food donations for damaged packaging, expiration dates, and temperature safety. Place questionable or recalled items on Quarantine hold immediately and log the inspection outcome in the Inventory & Donations ledger. Follow First-Expired, First-Out (FEFO) rotation for perishable and shelf-stable goods.","Published","system",now_ts,now_ts,DEFAULT_ORG_ID),
                ("volunteer-shift-guide","Volunteer Shift & Distribution Guide","Volunteers","Confirm scheduled volunteers prior to pantry open hours. Check volunteers in when they arrive and check them out at shift end to maintain accurate attendance and hours records. Review low-stock alerts before opening distribution.","Published","system",now_ts,now_ts,DEFAULT_ORG_ID),
            ])
        from platform_core.memberships import ensure_platform_schema, backfill_user_memberships
        ensure_platform_schema(c)
        backfill_user_memberships(c)
        c.commit()
if APP_ENV!="production":
    init()

def _backfill_audit_chain():
    organizations=query("SELECT id FROM organizations ORDER BY id")
    for organization in organizations:
        org_id=organization["id"]
        token=_current_org_id.set(org_id)
        try:
            with connect() as c:
                _audit_lock(c,org_id)
                rows=c.execute("SELECT id,user_id,action,detail,created_at,org_id,previous_hash,entry_hash FROM audit_log WHERE org_id=? ORDER BY id",(org_id,)).fetchall()
                if not rows:continue
                # Backfill only a wholly legacy chain. Never rewrite an existing
                # hash or link: doing so could silently repair evidence of tampering.
                legacy=all(row["entry_hash"] is None and row["previous_hash"] in (None,"") for row in rows)
                if legacy:
                    previous_hash=""
                    for row in rows:
                        digest=_audit_digest(row["user_id"],row["action"],row["detail"],row["created_at"],row["org_id"],previous_hash)
                        c.execute("UPDATE audit_log SET previous_hash=?,entry_hash=? WHERE id=? AND entry_hash IS NULL AND (previous_hash IS NULL OR previous_hash='')",(previous_hash,digest,row["id"]))
                        previous_hash=digest
                else:
                    result=verify_audit_chain(org_id)
                    if not result["valid"]:
                        raise RuntimeError(
                            f"Audit chain integrity validation failed for organization {org_id} "
                            f"at entry {result['failed_entry_id']}; refusing startup without modifying audit evidence."
                        )
        finally:
            _current_org_id.reset(token)

def _install_audit_guards():
    with connect() as c:
        if DATABASE_URL:
            c.execute("""CREATE OR REPLACE FUNCTION harborlight_reject_audit_mutation() RETURNS trigger
                LANGUAGE plpgsql AS $function$ BEGIN RAISE EXCEPTION 'audit_log is append-only'; RETURN NEW; END $function$""")
            c.execute("DROP TRIGGER IF EXISTS audit_log_no_mutation ON audit_log")
            c.execute("""CREATE TRIGGER audit_log_no_mutation BEFORE UPDATE OR DELETE ON audit_log
                FOR EACH ROW EXECUTE FUNCTION harborlight_reject_audit_mutation()""")
        else:
            c.execute("""CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log
                BEGIN SELECT RAISE(ABORT,'audit_log is append-only'); END""")
            c.execute("""CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log
                BEGIN SELECT RAISE(ABORT,'audit_log is append-only'); END""")

def _verify_production_schema_and_role():
    """Read-only production startup checks; the runtime role must never migrate schema."""
    global DEFAULT_ORG_ID
    tenant_tables=(
        "requests","inventory","movements","people","shifts","volunteer_shift_assignments",
        "donors","donations","messages","users","sessions","audit_log","password_reset_tokens",
        "request_assessments","fulfillment_allocations","fulfillment_events","communication_consents",
        "message_delivery_attempts","providers","referrals","provider_followup_tasks","provider_communication_logs",
        "resource_assets","partner_organizations","partner_transfers","logistics_deliveries",
    )
    runtime_privileges={
        "organizations":("SELECT",),
        "login_rate_limits":("SELECT","INSERT","UPDATE","DELETE"),
        "public_intake_rate_limits":("SELECT","INSERT","UPDATE"),
        "requests":("SELECT","INSERT","UPDATE"),
        "inventory":("SELECT","INSERT","UPDATE"),
        "movements":("SELECT","INSERT"),
        "people":("SELECT","INSERT","UPDATE"),
        "shifts":("SELECT","INSERT","UPDATE"),
        "volunteer_shift_assignments":("SELECT","INSERT","UPDATE"),
        "donors":("SELECT","INSERT","UPDATE"),
        "donations":("SELECT","INSERT","UPDATE"),
        "messages":("SELECT","INSERT","UPDATE"),
        "users":("SELECT","INSERT","UPDATE"),
        "sessions":("SELECT","INSERT","UPDATE","DELETE"),
        "audit_log":("SELECT","INSERT"),
        "password_reset_tokens":("SELECT","INSERT","UPDATE","DELETE"),
        "request_assessments":("SELECT","INSERT","UPDATE"),
        "fulfillment_allocations":("SELECT","INSERT","UPDATE"),
        "fulfillment_events":("SELECT","INSERT","UPDATE"),
        "communication_consents":("SELECT","INSERT","UPDATE"),
        "message_delivery_attempts":("SELECT","INSERT","UPDATE"),
        "providers":("SELECT","INSERT","UPDATE"),
        "referrals":("SELECT","INSERT","UPDATE"),
        "provider_followup_tasks":("SELECT","INSERT","UPDATE"),
        "provider_communication_logs":("SELECT","INSERT"),
        "resource_assets":("SELECT","INSERT","UPDATE"),
        "partner_organizations":("SELECT","INSERT","UPDATE"),
        "partner_transfers":("SELECT","INSERT","UPDATE"),
        "logistics_deliveries":("SELECT","INSERT","UPDATE"),
    }
    with connect() as c:
        role=c.execute("""SELECT current_user AS role,rolsuper,rolbypassrls,rolcreatedb,
            rolcreaterole,rolreplication,rolinherit FROM pg_roles WHERE rolname=current_user""").fetchone()
        if not role or any(role[key] for key in ("rolsuper","rolbypassrls","rolcreatedb","rolcreaterole","rolreplication","rolinherit")):
            raise RuntimeError("Production DATABASE_URL must use a non-owner NOBYPASSRLS, NOINHERIT PostgreSQL runtime role without administrative attributes.")
        memberships=c.execute("""SELECT 1 FROM pg_auth_members m
            JOIN pg_roles member ON member.oid=m.member WHERE member.rolname=current_user LIMIT 1""").fetchone()
        if memberships:
            raise RuntimeError("Production runtime role must not inherit membership in other PostgreSQL roles.")
        if c.execute("SELECT has_schema_privilege(current_user,current_schema(),'CREATE') AS allowed").fetchone()["allowed"]:
            raise RuntimeError("Production runtime role must not have CREATE privilege on the application schema.")
        database_owner=c.execute("SELECT pg_get_userbyid(datdba) AS owner FROM pg_database WHERE datname=current_database()").fetchone()
        if not database_owner or database_owner["owner"]==role["role"]:
            raise RuntimeError("Production runtime role must not own the PostgreSQL database.")
        organization=c.execute("SELECT id FROM organizations WHERE slug='harborlight-default'").fetchone()
        if not organization:
            raise RuntimeError("Harborlight schema is not initialized; run scripts/initialize_schema.py with the migration role.")
        DEFAULT_ORG_ID=organization["id"]
        policies={row["tablename"]:row["policyname"] for row in c.execute(
            "SELECT tablename,policyname FROM pg_policies WHERE schemaname=current_schema()").fetchall()}
        application_tables=tenant_tables+("organizations","login_rate_limits","public_intake_rate_limits")
        for table in application_tables:
            owner=c.execute("""SELECT pg_get_userbyid(relowner) AS owner FROM pg_class
                WHERE oid=%s::regclass""",(table,)).fetchone()
            if not owner or owner["owner"]==role["role"]:
                raise RuntimeError("Production runtime role must not own application table "+table+"; use a separate schema migration role.")
        for table in tenant_tables:
            flags=c.execute("""SELECT relrowsecurity,relforcerowsecurity FROM pg_class
                WHERE oid=%s::regclass""",(table,)).fetchone()
            if not flags or not flags["relrowsecurity"] or not flags["relforcerowsecurity"]:
                raise RuntimeError("Production tenant table is missing forced row-level security: "+table)
            if policies.get(table)!="tenant_scope_"+table:
                raise RuntimeError("Production tenant table is missing its organization policy: "+table)
        for table,privileges in runtime_privileges.items():
            for privilege in privileges:
                allowed=c.execute("SELECT has_table_privilege(current_user,%s,%s) AS allowed",(table,privilege)).fetchone()["allowed"]
                if not allowed:
                    raise RuntimeError("Production runtime role is missing "+privilege+" privilege on "+table+". Run scripts/grant_runtime_permissions.py.")
        try:
            c.execute("SELECT request_id, stock_allocation_json FROM sj_deliveries LIMIT 0")
            c.execute("SELECT request_id FROM sj_visits LIMIT 0")
            c.execute("SELECT physical_counts_json FROM sj_eod_closeouts LIMIT 0")
        except Exception as exc:
            raise RuntimeError("Run the controlled operational schema migration before deploying this release.") from exc
        if not c.execute("""SELECT 1 FROM pg_trigger t JOIN pg_class r ON r.oid=t.tgrelid
                WHERE r.relname='audit_log' AND t.tgname='audit_log_no_mutation' AND NOT t.tgisinternal""").fetchone():
            raise RuntimeError("Production audit append-only trigger is missing; initialize schema with the migration role.")
        sequence_rows=c.execute("""SELECT sequence_name FROM information_schema.sequences
            WHERE sequence_schema=current_schema()""").fetchall()
        for sequence in sequence_rows:
            if not c.execute("SELECT has_sequence_privilege(current_user,%s,'USAGE') AS allowed",(sequence["sequence_name"],)).fetchone()["allowed"]:
                raise RuntimeError("Production runtime role is missing sequence USAGE on "+sequence["sequence_name"]+".")
            sequence_owner=c.execute("""SELECT pg_get_userbyid(relowner) AS owner FROM pg_class
                WHERE relname=%s AND relkind='S' AND relnamespace=current_schema()::regnamespace""",(sequence["sequence_name"],)).fetchone()
            if sequence_owner and sequence_owner["owner"]==role["role"]:
                raise RuntimeError("Production runtime role must not own sequence "+sequence["sequence_name"]+".")
    organizations=query("SELECT id FROM organizations ORDER BY id")
    for organization in organizations:
        token=_current_org_id.set(organization["id"])
        try:
            result=verify_audit_chain(organization["id"])
            if not result["valid"]:
                raise RuntimeError("Production audit-chain integrity check failed for organization "+str(organization["id"])+" at entry "+str(result["failed_entry_id"])+".")
        finally:
            _current_org_id.reset(token)

if APP_ENV=="production":
    _verify_production_schema_and_role()
else:
    _backfill_audit_chain()
    _install_audit_guards()

from server.crypto import (  # noqa: E402,F401
    _matching_totp_counter,
    _new_totp_secret,
    _recovery_hash,
    _totp_code,
    _verify_totp,
    password_hash,
    password_ok,
)

def _encrypt_mfa_secret(secret):
    if MFA_FERNET is None:raise HTTPException(503,"MFA_ENCRYPTION_KEY is not configured.")
    return MFA_FERNET.encrypt(secret.encode("ascii")).decode("ascii")

def _decrypt_mfa_secret(ciphertext):
    if MFA_FERNET is None:raise RuntimeError("MFA_ENCRYPTION_KEY is not configured.")
    return MFA_FERNET.decrypt(ciphertext.encode("ascii")).decode("ascii")

def _consume_mfa_code(user_id,org_id,secret,recovery_json,code):
    matched_counter=_matching_totp_counter(secret,code)
    if matched_counter is not None:
        org_token=_current_org_id.set(org_id)
        try:
            with connect() as c:
                cur=c.execute("UPDATE users SET mfa_last_counter=? WHERE id=? AND COALESCE(mfa_last_counter,-1)<?",
                              (matched_counter,user_id,matched_counter))
                return cur.rowcount==1
        finally:_current_org_id.reset(org_token)
    candidate=_recovery_hash(code)
    try:codes=json.loads(recovery_json or "[]")
    except (TypeError,ValueError):codes=[]
    if candidate not in codes:return False
    remaining=[item for item in codes if item!=candidate]
    org_token=_current_org_id.set(org_id)
    try:
        with connect() as c:
            cur=c.execute("UPDATE users SET mfa_recovery_codes=? WHERE id=? AND mfa_recovery_codes=?",
                          (json.dumps(remaining),user_id,recovery_json or "[]"))
            return cur.rowcount==1
    finally:_current_org_id.reset(org_token)

def _login_bucket(kind,value):
    digest=hmac.new(LOGIN_RATE_LIMIT_SECRET,(kind+"\\0"+value).encode("utf-8"),hashlib.sha256).hexdigest()
    return digest

def _login_blocked(bucket):
    row=one("SELECT blocked_until FROM login_rate_limits WHERE bucket_hash=?",(bucket,))
    return bool(row and row["blocked_until"]>time.time())

def _record_login_failure(bucket,limit):
    now=time.time()
    with connect() as c:
        row=c.execute("""INSERT INTO login_rate_limits(bucket_hash,window_started,attempts,blocked_until)
            VALUES(?,?,1,0)
            ON CONFLICT(bucket_hash) DO UPDATE SET
              window_started=CASE WHEN excluded.window_started-login_rate_limits.window_started>=? THEN excluded.window_started ELSE login_rate_limits.window_started END,
              attempts=CASE WHEN excluded.window_started-login_rate_limits.window_started>=? THEN 1 ELSE login_rate_limits.attempts+1 END,
              blocked_until=CASE WHEN excluded.window_started-login_rate_limits.window_started>=? THEN 0 ELSE login_rate_limits.blocked_until END
            RETURNING attempts""",(bucket,now,LOGIN_RATE_LIMIT_WINDOW_SECONDS,LOGIN_RATE_LIMIT_WINDOW_SECONDS,LOGIN_RATE_LIMIT_WINDOW_SECONDS)).fetchone()
        if row["attempts"]>=limit:
            c.execute("UPDATE login_rate_limits SET blocked_until=? WHERE bucket_hash=?",(now+LOGIN_RATE_LIMIT_LOCKOUT_SECONDS,bucket))
        c.execute("DELETE FROM login_rate_limits WHERE window_started<? AND blocked_until<?",(now-86400,now))

def _clear_login_buckets(*buckets):
    with connect() as c:
        for bucket in buckets:
            c.execute("DELETE FROM login_rate_limits WHERE bucket_hash=?",(bucket,))

if APP_ENV!="production" and not AUTH_DISABLED and not one("SELECT id FROM users LIMIT 1"):
    if ADMIN_PASSWORD:
        initial=ADMIN_PASSWORD
        run("INSERT INTO users(email,password_hash,role,active,org_id) VALUES(?,?,?,1,?)",(ADMIN_EMAIL,password_hash(initial),"admin",DEFAULT_ORG_ID))
        print(f"Harborlight initial admin provisioned: {ADMIN_EMAIL}.")
    else:
        initial=secrets.token_urlsafe(20)
        run("INSERT INTO users(email,password_hash,role,active,org_id) VALUES(?,?,?,1,?)",(ADMIN_EMAIL,password_hash(initial),"admin",DEFAULT_ORG_ID))
        print(f"Harborlight development admin: {ADMIN_EMAIL}; one-time password: {initial}. Set ADMIN_PASSWORD before deployment.")

def _apply_security_headers(response,path):
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["X-Frame-Options"]="SAMEORIGIN"
    response.headers["X-Permitted-Cross-Domain-Policies"]="none"
    response.headers["X-DNS-Prefetch-Control"]="off"
    response.headers["Referrer-Policy"]="strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"]="camera=(self), microphone=(self), geolocation=()"
    response.headers["Cross-Origin-Opener-Policy"]="same-origin"
    response.headers["Cross-Origin-Resource-Policy"]="same-origin"
    response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: https://api.qrserver.com; connect-src 'self'; frame-ancestors 'self'"
    if APP_ENV=="production":
        response.headers["Strict-Transport-Security"]="max-age=31536000"
    if path.startswith("/api/"):
        response.headers["Cache-Control"]="no-store"
        response.headers["Pragma"]="no-cache"
        response.headers["Expires"]="0"
    elif path.startswith("/static/"):
        response.headers["Cache-Control"]="public, max-age=3600"
    return response

from connectivity_resilience import connectivity_resilience_middleware

# Register first so the authentication and audit middleware wraps every replay.
app.middleware("http")(connectivity_resilience_middleware)

@app.middleware("http")
async def security_auth_audit(request:Request,call_next):
    from production_observability import (
        correlation_id_var,
        error_tracker,
        log_structured_event,
        resolve_correlation_id,
    )
    path=request.url.path; user=None
    req_started=time.perf_counter()
    cid=resolve_correlation_id(request.headers.get("X-Correlation-ID") or request.headers.get("X-Request-ID"))
    cid_token=correlation_id_var.set(cid)
    try:
        if not AUTH_DISABLED and path.startswith("/api/") and path not in ("/api/health","/api/health/live","/api/health/ready","/api/auth/login","/api/auth/register-pantry","/api/auth/demo-login","/api/auth/pilot-login","/api/auth/me","/api/auth/password-reset/request","/api/auth/password-reset/confirm","/api/auth/invite/accept","/api/integrations/movingon/webhook") and not path.startswith("/api/public/intake/") and not path.startswith("/api/public/pantry/") and not path.startswith("/api/public/media/") and not path.startswith("/api/auth/invite/"):
            raw=request.cookies.get("hl_session",""); token_hash=hashlib.sha256(raw.encode()).hexdigest() if raw else ""
            lookup_token=_auth_lookup.set(True)
            try: session=one("SELECT s.*,s.org_id AS session_org_id,u.email,u.role,u.active,u.org_id AS user_org_id,u.mfa_enabled,u.session_version AS current_session_version FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?",(token_hash,)) if token_hash else None
            finally: _auth_lookup.reset(lookup_token)
            now=time.time()
            if (not session or not session["active"] or session["expires"]<now
                    or session["session_version"]!=session["current_session_version"]
                    or now-session["last_seen_at"]>SESSION_IDLE_MINUTES*60):
                resp=_apply_security_headers(JSONResponse({"detail":"Authentication required"},401),path)
                resp.headers["X-Correlation-ID"]=cid
                return resp
            active_org_id=session["session_org_id"] or session["user_org_id"]
            from platform_core.memberships import get_membership_role
            active_role=get_membership_role(session["user_id"],active_org_id) or session["role"]
            if request.method in ("POST","PUT","PATCH","DELETE"):
                csrf=request.headers.get("X-CSRF-Token","")
                if not csrf or not hmac.compare_digest(csrf,session["csrf"]):
                    resp=_apply_security_headers(JSONResponse({"detail":"CSRF validation failed"},403),path)
                    resp.headers["X-Correlation-ID"]=cid
                    return resp
            mfa_setup_paths=("/api/auth/mfa/setup","/api/auth/mfa/confirm","/api/auth/logout")
            is_demo_walkthrough=(_demo_preview_enabled() and str(session.get("email","")).lower()==DEMO_WALKTHROUGH_EMAIL) or (_pilot_showcase_enabled() and str(session.get("email","")).lower()==PILOT_SHOWCASE_EMAIL)
            if MFA_REQUIRED_FOR_ADMINS and active_role=="admin" and not session["mfa_enabled"] and not is_demo_walkthrough and path not in mfa_setup_paths:
                resp=_apply_security_headers(JSONResponse({
                    "detail":"Administrator multi-factor authentication enrollment is required.",
                    "mfa_enrollment_required":True,
                },403),path)
                resp.headers["X-Correlation-ID"]=cid
                return resp
            if now-session["last_seen_at"]>300:
                touch_ctx=_current_org_id.set(active_org_id)
                try: run("UPDATE sessions SET last_seen_at=? WHERE token_hash=?",(now,token_hash))
                finally: _current_org_id.reset(touch_ctx)
            user={"uid":session["user_id"],"email":session["email"],"role":active_role,"org_id":active_org_id}; request.state.user=user
        ctx=_current_user_id.set(user["uid"] if user else None)
        org_ctx=_current_org_id.set(user["org_id"] if user else (DEFAULT_ORG_ID if AUTH_DISABLED else None))
        try:
            response=await call_next(request)
            audited_read = request.method=="GET" and (path in ("/api/requests","/api/donors","/api/people","/api/messages","/api/report","/api/export/requests","/api/search") or (path.startswith("/api/requests/") and path.endswith("/workflow")) or path.startswith("/api/admin/privacy/"))
            audited_write = request.method in ("POST","PUT","PATCH","DELETE")
            if user and response.status_code<400 and (audited_read or audited_write):
                with connect() as c:
                    append_audit_event(c,user["uid"],request.method+" "+path,"Successful API access; payload and returned records excluded.",stamp(),user["org_id"])
        except Exception as exc:
            error_tracker.record(
                error_type=type(exc).__name__,
                message=str(exc),
                path=path,
                method=request.method,
                status_code=500,
                correlation_id=cid,
            )
            raise
        finally:
            _current_user_id.reset(ctx)
            _current_org_id.reset(org_ctx)
        response=_apply_security_headers(response,path)
        response.headers["X-Correlation-ID"]=cid
        if path.startswith("/api/"):
            log_structured_event(
                "http_request",
                method=request.method,
                path=path,
                status_code=response.status_code,
                duration_ms=round((time.perf_counter()-req_started)*1000,2),
                correlation_id=cid,
            )
        return response
    finally:
        correlation_id_var.reset(cid_token)

@app.post("/api/auth/login")
def auth_login(payload:dict,request:Request):
    email=str(payload.get("email","")).strip().lower(); password=str(payload.get("password",""))
    ip=request.client.host if request.client else "unknown"
    ip_bucket=_login_bucket("ip",ip)
    account_bucket=_login_bucket("account",email)
    if _login_blocked(ip_bucket) or _login_blocked(account_bucket):
        raise HTTPException(429,"Too many sign-in attempts. Wait 15 minutes.")
    lookup_token=_auth_lookup.set(True)
    try: user=one("SELECT * FROM users WHERE email=? AND active=1",(email,))
    finally: _auth_lookup.reset(lookup_token)
    if not user or not password_ok(password,user["password_hash"]):
        _record_login_failure(ip_bucket,LOGIN_RATE_LIMIT_IP_ATTEMPTS)
        _record_login_failure(account_bucket,LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS)
        raise HTTPException(401,"Email or password is incorrect.")
    if user.get("mfa_enabled"):
        code=str(payload.get("totp_code","")).strip()
        if not code:return JSONResponse({"mfa_required":True})
        if not _consume_mfa_code(user["id"],user["org_id"],_decrypt_mfa_secret(user["mfa_secret"]),user.get("mfa_recovery_codes") or "[]",code):
            _record_login_failure(ip_bucket,LOGIN_RATE_LIMIT_IP_ATTEMPTS)
            _record_login_failure(account_bucket,LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS)
            raise HTTPException(401,"Verification code was not accepted. Wait for a fresh 6-digit code from your authenticator app (or enter a recovery code) and try again.")
    _clear_login_buckets(ip_bucket,account_bucket)
    token=secrets.token_urlsafe(36); csrf=secrets.token_urlsafe(24)
    org_token=_current_org_id.set(user["org_id"])
    now=time.time()
    user_agent=request.headers.get("user-agent","")
    try: run("INSERT INTO sessions(token_hash,user_id,expires,csrf,org_id,created_at,last_seen_at,ip_hash,user_agent_hash,session_version) VALUES(?,?,?,?,?,?,?,?,?,?)",(hashlib.sha256(token.encode()).hexdigest(),user["id"],now+SESSION_HOURS*3600,csrf,user["org_id"],now,now,ip_bucket,_login_bucket("user-agent",user_agent),user["session_version"]))
    finally: _current_org_id.reset(org_token)
    enrollment_required=bool(MFA_REQUIRED_FOR_ADMINS and user["role"]=="admin" and not user.get("mfa_enabled"))
    try:
        from st_josephs_ops import get_user_pantry_role
        sj_role=get_user_pantry_role(user["email"],user["role"],user["org_id"])
    except Exception:
        sj_role="director" if user["role"]=="admin" else "intake_staff"
    response=JSONResponse({"email":user["email"],"role":user["role"],"sj_role":sj_role,"csrf_token":csrf,
        "mfa_enabled":bool(user.get("mfa_enabled")),"mfa_enrollment_required":enrollment_required})
    response.set_cookie("hl_session",token,httponly=True,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    response.set_cookie("hl_csrf",csrf,httponly=False,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    return response
DEMO_WALKTHROUGH_EMAIL="director@stjosephs-demo.invalid"
DEMO_WALKTHROUGH_SLUG="st-josephs-demo-pantry"
PILOT_SHOWCASE_EMAIL="pilot-director@harborlight-pilot.local"
PILOT_SHOWCASE_SLUG="harborlight-pilot-1000"

def _pilot_showcase_enabled()->bool:
    raw=os.environ.get("PILOT_SHOWCASE_ENABLED","").strip().lower()
    if raw in ("1","true","yes","on"):return True
    if raw in ("0","false","no","off"):return False
    return True

def _ensure_isolated_pilot_showcase_user()->dict|None:
    """Create or return the isolated 1,000-household Live Pilot organization & director account."""
    lookup_token=_auth_lookup.set(True)
    try:
        existing=one("SELECT * FROM users WHERE lower(email)=lower(?) AND active=1 LIMIT 1",(PILOT_SHOWCASE_EMAIL,))
        if existing:
            return existing
    finally:
        _auth_lookup.reset(lookup_token)
    created=stamp()
    pw_hash=password_hash(secrets.token_urlsafe(24))
    branding=(
        "Harborlight Live Pilot — 1,000-Household Pantry",
        created,
        "Live 1,000-Household / 2,000-Individual Single-Day Operations Pilot",
        "Big Bear & Mountain Valley, CA",
        "#164236",
        "#164236",
        "en",
        "USD",
        "$",
        "imperial",
        "US",
    )
    lookup_token=_auth_lookup.set(True)
    try:
        with connect() as c:
            if not DATABASE_URL:
                c.execute("BEGIN IMMEDIATE")
            org_row=c.execute("SELECT id FROM organizations WHERE slug=?",(PILOT_SHOWCASE_SLUG,)).fetchone()
            if org_row and org_row["id"] is not None:
                org_id=int(org_row["id"])
            elif DATABASE_URL and APP_ENV=="production":
                row=c.execute("SELECT public.hl_create_pantry(?,?,?,?,?,?,?,?,?,?,?,?) AS id",(PILOT_SHOWCASE_SLUG,*branding)).fetchone()
                org_id=int(row["id"])
            else:
                row=c.execute("""INSERT INTO organizations(slug,name,created_at,tagline,city_region,
                    primary_color,accent_color,default_language,currency_code,currency_symbol,unit_system,country_code)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(slug) DO NOTHING RETURNING id""",
                    (PILOT_SHOWCASE_SLUG,*branding)).fetchone()
                if row and row["id"] is not None:
                    org_id=int(row["id"])
                else:
                    org_id=int(c.execute("SELECT id FROM organizations WHERE slug=?",(PILOT_SHOWCASE_SLUG,)).fetchone()["id"])
            if DATABASE_URL:
                c.execute("SELECT set_config('app.current_org_id', ?, true)",(str(org_id),))
            u_row=c.execute("SELECT * FROM users WHERE lower(email)=lower(?) LIMIT 1",(PILOT_SHOWCASE_EMAIL,)).fetchone()
            if not u_row:
                uid=c.execute("""INSERT INTO users(email,password_hash,role,active,org_id)
                    VALUES(?,?,'admin',1,?) RETURNING id""",(PILOT_SHOWCASE_EMAIL,pw_hash,org_id)).fetchone()["id"]
                c.execute("""INSERT INTO organization_memberships(user_id,org_id,role,status,created_by,created_at,updated_at)
                             VALUES(?,?,'admin','active','pilot-showcase',?,?)
                             ON CONFLICT(user_id,org_id) DO NOTHING""",(uid,org_id,created,created))
                u_row=c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
            return dict(u_row) if u_row else None
    finally:
        _auth_lookup.reset(lookup_token)

def _demo_preview_enabled()->bool:
    raw=os.environ.get("DEMO_PREVIEW_ENABLED","").strip().lower()
    if raw in ("1","true","yes","on"):return True
    if raw in ("0","false","no","off"):return False
    # Default off in strict production unless explicitly enabled via DEMO_PREVIEW_ENABLED=true.
    if APP_ENV=="production":
        return False
    return True

def _ensure_isolated_demo_walkthrough_user()->dict|None:
    """Create or return the isolated St. Joseph's Food Pantry demo user/org
    so live demo previews never touch any real customer organization.
    """
    lookup_token=_auth_lookup.set(True)
    try:
        existing=one("SELECT * FROM users WHERE lower(email)=lower(?) AND active=1 LIMIT 1",(DEMO_WALKTHROUGH_EMAIL,))
        if existing:
            return existing
    finally:
        _auth_lookup.reset(lookup_token)
    created=stamp()
    pw_hash=password_hash(secrets.token_urlsafe(24))
    branding=(
        "St. Joseph's Food Pantry (Demo)",
        created,
        "Fictional walkthrough replica · St. Joseph's Food Pantry",
        "Big Bear Valley, CA",
        "#164236",
        "#164236",
        "en",
        "USD",
        "$",
        "imperial",
        "US",
    )
    lookup_token=_auth_lookup.set(True)
    try:
        with connect() as c:
            if not DATABASE_URL:
                c.execute("BEGIN IMMEDIATE")
            org_row=c.execute("SELECT id FROM organizations WHERE slug=?",(DEMO_WALKTHROUGH_SLUG,)).fetchone()
            if org_row and org_row["id"] is not None:
                org_id=int(org_row["id"])
            elif DATABASE_URL and APP_ENV=="production":
                row=c.execute("SELECT public.hl_create_pantry(?,?,?,?,?,?,?,?,?,?,?,?) AS id",(DEMO_WALKTHROUGH_SLUG,*branding)).fetchone()
                org_id=int(row["id"])
            else:
                row=c.execute("""INSERT INTO organizations(slug,name,created_at,tagline,city_region,
                    primary_color,accent_color,default_language,currency_code,currency_symbol,unit_system,country_code)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(slug) DO NOTHING RETURNING id""",
                    (DEMO_WALKTHROUGH_SLUG,*branding)).fetchone()
                if row and row["id"] is not None:
                    org_id=int(row["id"])
                else:
                    org_id=int(c.execute("SELECT id FROM organizations WHERE slug=?",(DEMO_WALKTHROUGH_SLUG,)).fetchone()["id"])
            if DATABASE_URL:
                c.execute("SELECT set_config('app.current_org_id', ?, true)",(str(org_id),))
            u_row=c.execute("SELECT * FROM users WHERE lower(email)=lower(?) LIMIT 1",(DEMO_WALKTHROUGH_EMAIL,)).fetchone()
            if not u_row:
                uid=c.execute("""INSERT INTO users(email,password_hash,role,active,org_id)
                    VALUES(?,?,'admin',1,?) RETURNING id""",(DEMO_WALKTHROUGH_EMAIL,pw_hash,org_id)).fetchone()["id"]
                c.execute("""INSERT INTO organization_memberships(user_id,org_id,role,status,created_by,created_at,updated_at)
                             VALUES(?,?,'admin','active','demo-walkthrough',?,?)
                             ON CONFLICT(user_id,org_id) DO NOTHING""",(uid,org_id,created,created))
                u_row=c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
            return dict(u_row) if u_row else None
    finally:
        _auth_lookup.reset(lookup_token)

def _seed_realistic_nonprofit_demo(org_id:int)->None:
    existing=one("SELECT COUNT(*) c FROM requests WHERE org_id=?",(org_id,))
    if existing and int(existing["c"])>=3:return
    now=stamp()
    today=date.today().isoformat()
    people_seed=[
        ("Elena Vance","Pantry Director","elena@harborlight.demo","555-0101","Mon-Fri 8am-4pm","Operations, Grants, Bilingual","Active"),
        ("Marcus Chen","Intake Coordinator","marcus@harborlight.demo","555-0102","Mon-Thu 9am-5pm","Triage, Case Management","Active"),
        ("Sofia Ramirez","Bilingual Outreach Lead","sofia@harborlight.demo","555-0103","Tue-Sat 9am-3pm","Spanish, Family Services","Active"),
        ("David Okafor","Warehouse & Cold-Chain Lead","david@harborlight.demo","555-0104","Mon-Fri 7am-3pm","Inventory, Logistics","Active"),
        ("Hannah Brooks","Volunteer Driver","hannah@harborlight.demo","555-0105","Wed, Sat","Mobile Delivery, CDL","Active"),
    ]
    for nm,role,em,ph,av,sk,st in people_seed:
        if not one("SELECT id FROM people WHERE org_id=? AND name=?",(org_id,nm)):
            run("INSERT INTO people(name,role,email,phone,availability,skills,status,org_id) VALUES(?,?,?,?,?,?,?,?)",(nm,role,em,ph,av,sk,st,org_id))
    inv_seed=[
        ("Family Pantry Food Box (3-Day)","Food",42,"boxes",15,"Aisle A1"),
        ("Fresh Local Produce Share","Food",18,"crates",10,"Walk-In Cooler"),
        ("Infant Formula & Diaper Pack","Infant Care",6,"packs",10,"Shelf B2"),
        ("Winter Coat & Thermal Blanket Kit","Clothing",9,"kits",12,"Rack C1"),
        ("Household Hygiene & Personal Care Kit","Hygiene",28,"kits",10,"Shelf B4"),
        ("Long-Grain Rice & Dried Beans (10lb)","Food",54,"bags",20,"Pallet A3"),
    ]
    for nm,cat,qty,unit,reord,loc in inv_seed:
        if not one("SELECT id FROM inventory WHERE org_id=? AND name=?",(org_id,nm)):
            run("INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?)",(nm,cat,qty,unit,reord,loc,now,org_id))
    prov_seed=[
        ("Cascade Energy Assistance (LIHEAP)","Utility assistance","County-wide","Income-qualified households with shutoff notice","referrals@cascade-energy.demo","555-0201","https://cascade-energy.demo","Call intake desk before faxing pledge."),
        ("County WIC & SNAP Navigation Center","Food, Infant Care","Metro North & South","Families with children under 5","wic@county-nav.demo","555-0202","https://county-nav.demo","Warm phone handoff Tue-Thu."),
        ("SafeHarbor Housing Stability Clinic","Housing, Rent","City limits","Tenants facing eviction notice","intake@safeharbor.demo","555-0203","https://safeharbor.demo","Submit referral draft and follow up in 48h."),
    ]
    for nm,srv,area,elig,em,ph,web,inst in prov_seed:
        if not one("SELECT id FROM providers WHERE org_id=? AND name=?",(org_id,nm)):
            run("INSERT INTO providers(name,services,service_areas,eligibility,contact_email,phone,website,referral_instructions,active,created_at,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?,1,?,?,?)",(nm,srv,area,elig,em,ph,web,inst,now,now,org_id))
    req_seed=[
        ("HL-5A7EEF","Devon Carter",5,"Infant Care & Food","Urgent","New","Unassigned","555-0301","devon.c@example.org","Newborn at home; urgently needs infant formula, size 2 diapers, and family groceries."),
        ("HL-C0D3F8","Lucia Morales",2,"Food","Standard","New","Unassigned","555-0302","lucia.m@example.org","Spanish-speaking household requesting weekly produce share and rice/beans."),
        ("HL-FD3416","Maya & Jordan Alvarez",4,"Food","Urgent","Fulfilled","Marcus Chen","555-0303","alvarez@example.org","3-day family food box and fresh produce delivered."),
        ("HL-547884","Robert Kim",3,"Clothing & Food","Urgent","Ready","Sofia Ramirez","555-0304","r.kim@example.org","Winter coats for two kids plus pantry box ready for pickup."),
        ("HL-40F25E","Priya Patel",4,"Utilities & Food","Urgent","In review","Elena Vance","555-0305","priya.p@example.org","Pending LIHEAP utility referral with Cascade Energy Assistance."),
    ]
    for ref,nm,hh,nd,urg,st,asg,ph,em,notes in req_seed:
        if not one("SELECT id FROM requests WHERE org_id=? AND ref=?",(org_id,ref)):
            run("INSERT INTO requests(ref,name,household,need,urgency,status,assigned_to,phone,email,notes,created_at,org_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(ref,nm,hh,nd,urg,st,asg,ph,em,notes,now,org_id))
    shift_seed=[
        ("Morning Pantry Distribution",today,"08:30","12:30","Main Pantry Hall",6,"Bilingual helpful"),
        ("Cold-Chain Receiving & Sorting",today,"13:00","16:00","Warehouse Bay 2",4,"Lifting 25lb"),
        ("Saturday Mobile Pantry Route",today,"09:00","13:00","Eastside Community Center",5,"Driver / Loader"),
    ]
    for title,sdate,st_t,en_t,loc,cap,req_sk in shift_seed:
        if not one("SELECT id FROM shifts WHERE org_id=? AND title=?",(org_id,title)):
            run("INSERT INTO shifts(title,shift_date,start_time,end_time,location,capacity,required_skills,status,org_id) VALUES(?,?,?,?,?,?,?,'Scheduled',?)",(title,sdate,st_t,en_t,loc,cap,req_sk,org_id))
    donor_seed=[
        ("Harborview Community Foundation","Foundation","grants@harborview.demo","555-0401","Annual nutrition & cold-chain grant partner",25000,today),
        ("Pacific Fresh Grocers","Corporate","community@pacificfresh.demo","555-0402","Weekly surplus produce & dairy partner",8400,today),
        ("Dr. Samuel & Grace Lee","Individual","slee@example.org","555-0403","Monthly infant-care fund supporters",3200,today),
    ]
    for nm,dtype,em,ph,contrib,amt,lg in donor_seed:
        if not one("SELECT id FROM donors WHERE org_id=? AND name=?",(org_id,nm)):
            run("INSERT INTO donors(name,donor_type,email,phone,contribution,amount,last_gift,org_id) VALUES(?,?,?,?,?,?,?,?)",(nm,dtype,em,ph,contrib,amt,lg,org_id))

@app.post("/api/auth/demo-login")
def auth_demo_login(request:Request):
    if not _demo_preview_enabled():raise HTTPException(404,"Not found")
    if APP_ENV=="production":
        user=_ensure_isolated_demo_walkthrough_user()
    else:
        lookup_token=_auth_lookup.set(True)
        try: user=one("SELECT * FROM users WHERE role='admin' AND active=1 ORDER BY id LIMIT 1")
        finally: _auth_lookup.reset(lookup_token)
    if not user:raise HTTPException(404,"No active demo administrator account found.")
    ip=request.client.host if request.client else "unknown"
    ip_bucket=_login_bucket("ip",ip)
    token=secrets.token_urlsafe(36); csrf=secrets.token_urlsafe(24)
    org_token=_current_org_id.set(user["org_id"])
    now=time.time()
    user_agent=request.headers.get("user-agent","")
    try:
        run("INSERT INTO sessions(token_hash,user_id,expires,csrf,org_id,created_at,last_seen_at,ip_hash,user_agent_hash,session_version) VALUES(?,?,?,?,?,?,?,?,?,?)",(hashlib.sha256(token.encode()).hexdigest(),user["id"],now+SESSION_HOURS*3600,csrf,user["org_id"],now,now,ip_bucket,_login_bucket("user-agent",user_agent),user["session_version"]))
    finally: _current_org_id.reset(org_token)
    try:
        from st_josephs_demo_seed import seed_st_josephs_demo_replica
        seed_st_josephs_demo_replica(int(user["org_id"]), actor_email=str(user["email"]))
    except Exception:
        pass
    response=JSONResponse({"email":user["email"],"role":user["role"],"csrf_token":csrf,"mfa_enabled":bool(user.get("mfa_enabled")),"mfa_enrollment_required":False})
    response.set_cookie("hl_session",token,httponly=True,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    response.set_cookie("hl_csrf",csrf,httponly=False,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    return response

@app.post("/api/auth/pilot-login")
def auth_pilot_login(request:Request):
    """Sign into the isolated 1,000-Household / 2,000-Individual Live Pilot Showcase organization."""
    if not _pilot_showcase_enabled():raise HTTPException(404,"Not found")
    user=_ensure_isolated_pilot_showcase_user()
    if not user:raise HTTPException(500,"Unable to initialize live pilot workspace.")
    ip=request.client.host if request.client else "unknown"
    ip_bucket=_login_bucket("ip",ip)
    token=secrets.token_urlsafe(36); csrf=secrets.token_urlsafe(24)
    org_token=_current_org_id.set(user["org_id"])
    now=time.time()
    user_agent=request.headers.get("user-agent","")
    try:
        run("INSERT INTO sessions(token_hash,user_id,expires,csrf,org_id,created_at,last_seen_at,ip_hash,user_agent_hash,session_version) VALUES(?,?,?,?,?,?,?,?,?,?)",(hashlib.sha256(token.encode()).hexdigest(),user["id"],now+SESSION_HOURS*3600,csrf,user["org_id"],now,now,ip_bucket,_login_bucket("user-agent",user_agent),user["session_version"]))
    finally: _current_org_id.reset(org_token)
    pilot_summary={}
    try:
        from pilot_1000_seed import seed_pilot_1000_showcase
        pilot_summary=seed_pilot_1000_showcase(int(user["org_id"]),actor_email=str(user["email"]))
    except Exception as exc:
        import logging as _log
        _log.getLogger("harborlight.pilot").exception("Pilot 1000 showcase seed failed: %s",exc)
        pilot_summary={"seeded":False,"error":f"{type(exc).__name__}: {str(exc)[:180]}"}
    response=JSONResponse({"email":user["email"],"role":user["role"],"sj_role":"director","csrf_token":csrf,"mfa_enabled":bool(user.get("mfa_enabled")),"mfa_enrollment_required":False,"pilot_summary":pilot_summary})
    response.set_cookie("hl_session",token,httponly=True,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    response.set_cookie("hl_csrf",csrf,httponly=False,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    return response

@app.post("/api/pilot/reset-showcase")
def reset_pilot_showcase(request:Request):
    """Reset the isolated 1,000-household Pilot Showcase back to its clean mid-day starting state."""
    u=getattr(request.state,"user",None)
    if not u or str(u.get("email","")).lower()!=PILOT_SHOWCASE_EMAIL:
        raise HTTPException(403,"Reset is only permitted inside the isolated Live Pilot Showcase organization.")
    from pilot_1000_seed import seed_pilot_1000_showcase
    return seed_pilot_1000_showcase(int(u["org_id"]),actor_email=str(u["email"]),force_reset=True)
@app.post("/api/auth/register-pantry")
def auth_register_pantry(payload:dict,request:Request):
    """Self-service multi-pantry onboarding: creates a brand-new isolated organization + admin user + active session."""
    if os.environ.get("PANTRY_REGISTRATION_ENABLED", "true").strip().lower() != "true":
        raise HTTPException(403, "New pantry registration is closed.")
    ip=request.client.host if request.client else "unknown"
    reg_bucket=_login_bucket("register-ip",ip)
    if _login_blocked(reg_bucket):
        raise HTTPException(429,"Too many pantry registrations from this network. Please wait before trying again.")
    pantry_name=str(payload.get("pantry_name","") or "").strip()
    city_region=str(payload.get("city_region","") or "").strip()[:120]
    tagline=str(payload.get("tagline","") or "").strip()[:160] or "Simple daily food pantry care."
    primary_color=str(payload.get("primary_color","") or "").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}",primary_color):
        primary_color="#153c32"
    accent_color=str(payload.get("accent_color","") or "").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}",accent_color):
        accent_color=primary_color
    default_language=str(payload.get("default_language","en") or "en").strip().lower()[:10]
    if default_language not in ("en","es","fr","pt","ar","zh"):default_language="en"
    currency_code=str(payload.get("currency_code","USD") or "USD").strip().upper()[:6]
    currency_map={"USD":"$","EUR":"€","GBP":"£","CAD":"CA$","AUD":"A$","MXN":"MX$","BRL":"R$","AED":"AED ","INR":"₹","JPY":"¥","CNY":"¥"}
    currency_symbol=str(payload.get("currency_symbol","") or currency_map.get(currency_code,"$")).strip()[:6] or "$"
    unit_system=str(payload.get("unit_system","imperial") or "imperial").strip().lower()
    if unit_system not in ("imperial","metric"):unit_system="imperial"
    country_code=str(payload.get("country_code","US") or "US").strip().upper()[:4]
    email=str(payload.get("email","") or "").strip().lower()
    password=str(payload.get("password","") or "")
    if len(pantry_name)<2 or len(pantry_name)>120:
        raise HTTPException(400,"Pantry name must be between 2 and 120 characters.")
    if not email or "@" not in email or len(email)>254:
        raise HTTPException(400,"Please enter a valid admin email address.")
    if not PASSWORD_MIN_LENGTH <= len(password) <= 200:
        raise HTTPException(400, f"Password must be between {PASSWORD_MIN_LENGTH} and 200 characters.")
    base_slug = re.sub(r"[^a-z0-9]+", "-", pantry_name.lower()).strip("-")[:48] or "pantry"
    pw_hash = password_hash(password)
    token = secrets.token_urlsafe(36)
    csrf = secrets.token_urlsafe(24)
    now = time.time()
    created = stamp()
    branding = (pantry_name, created, tagline, city_region, primary_color, accent_color,
                default_language, currency_code, currency_symbol, unit_system, country_code)
    try:
        with connect() as c:
            if not DATABASE_URL:
                c.execute("BEGIN IMMEDIATE")
            for suffix in range(1, 101):
                slug = base_slug if suffix == 1 else f"{base_slug[:42]}-{suffix}"
                if DATABASE_URL and APP_ENV == "production":
                    row = c.execute("SELECT public.hl_create_pantry(?,?,?,?,?,?,?,?,?,?,?,?) AS id", (slug, *branding)).fetchone()
                else:
                    row = c.execute("""INSERT INTO organizations(slug,name,created_at,tagline,city_region,
                        primary_color,accent_color,default_language,currency_code,currency_symbol,unit_system,country_code)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(slug) DO NOTHING RETURNING id""",
                        (slug, *branding)).fetchone()
                if row and row["id"] is not None:
                    org_id = row["id"]
                    break
            else:
                raise HTTPException(409, "Choose another pantry name.")
            if DATABASE_URL:
                c.execute("SELECT set_config('app.current_org_id', ?, true)", (str(org_id),))
            user_id = c.execute("""INSERT INTO users(email,password_hash,role,active,org_id)
                VALUES(?,?,'admin',1,?) RETURNING id""", (email, pw_hash, org_id)).fetchone()["id"]
            c.execute("""INSERT INTO organization_memberships(user_id,org_id,role,status,created_by,created_at,updated_at)
                         VALUES(?,?,'admin','active','pantry-registration',?,?)""", (user_id, org_id, created, created))
            c.execute("""INSERT INTO sessions(token_hash,user_id,expires,csrf,org_id,created_at,last_seen_at,
                         ip_hash,user_agent_hash,session_version) VALUES(?,?,?,?,?,?,?,?,?,1)""",
                      (hashlib.sha256(token.encode()).hexdigest(), user_id, now + SESSION_HOURS*3600,
                       csrf, org_id, now, now, _login_bucket("ip", ip),
                       _login_bucket("user-agent",request.headers.get("user-agent",""))))
            append_audit_event(c,user_id,"pantry_registered","Created pantry and first administrator.",created,org_id)
            org = dict(c.execute("SELECT * FROM organizations WHERE id=?", (org_id,)).fetchone())
    except DB_INTEGRITY_ERRORS as err:
        duplicate_email = (getattr(getattr(err, "diag", None), "constraint_name", None) == "users_email_key"
                           or "UNIQUE constraint failed: users.email" in str(err))
        if duplicate_email:
            raise HTTPException(409, "An account with this email already exists. Please sign in instead.") from None
        raise
    response=JSONResponse({
        "ok":True,"email":email,"role":"admin","sj_role":"director","csrf_token":csrf,
        "org_id":org_id,"org_name":pantry_name,"org_slug":slug,
        "branding":_branding_fields(org, org_id),
        "mfa_enabled":False,"mfa_enrollment_required":MFA_REQUIRED_FOR_ADMINS,
    },status_code=201)
    response.set_cookie("hl_session",token,httponly=True,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    response.set_cookie("hl_csrf",csrf,httponly=False,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    return response

def _org_branding(org_id:int|None)->dict:
    oid=int(org_id) if org_id else int(DEFAULT_ORG_ID or 1)
    org = one("SELECT * FROM organizations WHERE id=?", (oid,))
    return _branding_fields(org, oid)

def _branding_fields(org, oid):
    if not org:
        return {"org_id":oid,"org_name":"Harborlight Pantry","org_slug":"default","tagline":"Simple daily food pantry care.","city_region":"","primary_color":"#153c32","accent_color":"#2e6f5e","logo_data":"","default_language":"en","currency_code":"USD","currency_symbol":"$","unit_system":"imperial","country_code":"US","custom_domain":"","suspended":False}
    return {
        "org_id":org["id"],
        "org_name":org["name"] or "Harborlight Pantry",
        "org_slug":org["slug"] or "default",
        "tagline":org.get("tagline") or "Simple daily food pantry care.",
        "city_region":org.get("city_region") or "",
        "primary_color":org.get("primary_color") or "#153c32",
        "accent_color":org.get("accent_color") or "#2e6f5e",
        "logo_data":org.get("logo_data") or "",
        "default_language":org.get("default_language") or "en",
        "currency_code":org.get("currency_code") or "USD",
        "currency_symbol":org.get("currency_symbol") or "$",
        "unit_system":org.get("unit_system") or "imperial",
        "country_code":org.get("country_code") or "US",
        "custom_domain":org.get("custom_domain") or "",
        "suspended":bool(org.get("suspended") or 0),
    }

@app.get("/api/pantry/branding")
def get_pantry_branding(request:Request):
    u=getattr(request.state,"user",None)
    oid=(u["org_id"] if u else None) or _current_org_id.get() or DEFAULT_ORG_ID
    return _org_branding(oid)

@app.patch("/api/pantry/branding")
def update_pantry_branding(payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):
        raise HTTPException(403,"Administrator access required to customize pantry branding.")
    oid=(u["org_id"] if u else None) or _current_org_id.get() or DEFAULT_ORG_ID
    current=_org_branding(oid)
    new_name=str(payload.get("org_name",current["org_name"]) or "").strip()
    if len(new_name)<2 or len(new_name)>120:
        raise HTTPException(400,"Pantry name must be between 2 and 120 characters.")
    new_tagline=str(payload.get("tagline",current["tagline"]) or "").strip()[:160] or "Simple daily food pantry care."
    new_region=str(payload.get("city_region",current["city_region"]) or "").strip()[:120]
    new_primary=str(payload.get("primary_color",current["primary_color"]) or "").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}",new_primary):
        raise HTTPException(400,"Primary color must be a valid hex color (e.g., #153c32).")
    new_accent=str(payload.get("accent_color",payload.get("primary_color",current["accent_color"])) or "").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}",new_accent):
        new_accent=new_primary
    new_logo=str(payload.get("logo_data",current["logo_data"]) or "").strip()
    if new_logo:
        try:
            from object_storage import store_tenant_media
            new_logo=store_tenant_media(int(oid),"branding",new_logo)
        except ValueError as err:
            raise HTTPException(400,str(err))
    new_lang=str(payload.get("default_language",current["default_language"]) or "en").strip().lower()[:10]
    if new_lang not in ("en","es","fr","pt","ar","zh"):new_lang=current["default_language"]
    new_curr=str(payload.get("currency_code",current["currency_code"]) or "USD").strip().upper()[:6]
    curr_map={"USD":"$","EUR":"€","GBP":"£","CAD":"CA$","AUD":"A$","MXN":"MX$","BRL":"R$","AED":"AED ","INR":"₹","JPY":"¥","CNY":"¥"}
    new_sym=str(payload.get("currency_symbol",curr_map.get(new_curr,current["currency_symbol"])) or "$").strip()[:6] or "$"
    new_units=str(payload.get("unit_system",current["unit_system"]) or "imperial").strip().lower()
    if new_units not in ("imperial","metric"):new_units=current["unit_system"]
    new_country=str(payload.get("country_code",current["country_code"]) or "US").strip().upper()[:4]
    new_domain=str(payload.get("custom_domain",current.get("custom_domain","")) or "").strip().lower()[:180]
    branding = (new_name,new_tagline,new_region,new_primary,new_accent,new_logo,new_lang,new_curr,
                new_sym,new_units,new_country,new_domain)
    with connect() as c:
        if DATABASE_URL and APP_ENV == "production":
            token_hash = hashlib.sha256(request.cookies.get("hl_session", "").encode()).hexdigest()
            updated = c.execute("SELECT public.hl_update_pantry_branding(?,?,?,?,?,?,?,?,?,?,?,?,?) AS ok",
                                (token_hash, *branding)).fetchone()["ok"]
            if not updated:
                raise HTTPException(403, "Active pantry administrator required.")
        else:
            c.execute("""UPDATE organizations SET name=?,tagline=?,city_region=?,primary_color=?,accent_color=?,
                         logo_data=?,default_language=?,currency_code=?,currency_symbol=?,unit_system=?,country_code=?,
                         custom_domain=? WHERE id=?""", (*branding, oid))
    return _org_branding(oid)

@app.get("/api/media/{media_key:path}")
def get_tenant_media(media_key:str,request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and not u:
        raise HTTPException(401,"Authentication required to access pantry media.")
    oid=(u["org_id"] if u else None) or _current_org_id.get() or DEFAULT_ORG_ID
    from object_storage import load_tenant_media
    try:
        blob,ctype=load_tenant_media(int(oid),media_key,branding_only=False)
    except PermissionError:
        raise HTTPException(403,"Cross-tenant media access denied.")
    except FileNotFoundError:
        raise HTTPException(404,"Media file not found.")
    return Response(
        content=blob,
        media_type=ctype,
        headers={
            "Cache-Control":"private, no-store",
            "X-Content-Type-Options":"nosniff",
            "Content-Disposition":"inline",
        },
    )

@app.get("/api/public/media/{media_key:path}")
def get_public_branding_media(media_key:str):
    m_org=re.match(r"^org_(\d+)/branding/",str(media_key or "").lstrip("/"))
    if not m_org:
        raise HTTPException(403,"Only pantry branding logos are publicly accessible.")
    from object_storage import load_tenant_media
    try:
        blob,ctype=load_tenant_media(int(m_org.group(1)),media_key,branding_only=True)
    except PermissionError:
        raise HTTPException(403,"Access denied.")
    except FileNotFoundError:
        raise HTTPException(404,"Logo not found.")
    return Response(content=blob,media_type=ctype,headers={"Cache-Control":"public, max-age=3600"})

from server.build_info import _build_metadata  # noqa: E402,F401

@app.get("/api/auth/me")
def auth_me(request:Request):
    build=_build_metadata()
    if AUTH_DISABLED:
        b=_org_branding(DEFAULT_ORG_ID)
        try:
            from st_josephs_ops import get_org_safeguards
            safeguards=get_org_safeguards(int(b["org_id"]))
        except Exception:
            safeguards={"simple_mode_locked":True,"external_ai_vendor_approved":False,"speech_third_party_consent_required":True}
        return {"authenticated":True,"user_id":0,"email":"local-development","role":"admin","sj_role":"director","csrf_token":"local-development",
                "org_id":b["org_id"],"org_name":b["org_name"],"org_slug":b["org_slug"],"branding":b,"build":build,"safeguards":safeguards}
    raw=request.cookies.get("hl_session",""); h=hashlib.sha256(raw.encode()).hexdigest() if raw else ""
    lookup_token=_auth_lookup.set(True)
    try:
        u=one("SELECT s.csrf,s.expires,s.last_seen_at,s.session_version,s.org_id AS session_org_id,u.session_version AS current_session_version,u.id AS user_id,u.email,u.role,u.active,u.org_id,u.mfa_enabled FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?",(h,)) if h else None
        active_org_id=(u["session_org_id"] or u["org_id"]) if u else None
    finally: _auth_lookup.reset(lookup_token)
    now=time.time()
    if (not u or not u["active"] or u["expires"]<now
            or u["session_version"]!=u["current_session_version"]
            or now-u["last_seen_at"]>SESSION_IDLE_MINUTES*60):return {"authenticated":False,"demo_login_enabled":_demo_preview_enabled(),"pilot_login_enabled":_pilot_showcase_enabled(),"build":build}
    if now-u["last_seen_at"]>300:
        touch_ctx=_current_org_id.set(active_org_id)
        try: run("UPDATE sessions SET last_seen_at=? WHERE token_hash=?",(now,h))
        finally: _current_org_id.reset(touch_ctx)
    is_demo_walkthrough=(_demo_preview_enabled() and str(u.get("email","")).lower()==DEMO_WALKTHROUGH_EMAIL) or (_pilot_showcase_enabled() and str(u.get("email","")).lower()==PILOT_SHOWCASE_EMAIL)
    enrollment_required=bool(MFA_REQUIRED_FOR_ADMINS and u["role"]=="admin" and not u["mfa_enabled"] and not is_demo_walkthrough)
    try:
        from st_josephs_ops import get_user_pantry_role, get_org_safeguards
        sj_role=get_user_pantry_role(u["email"],u["role"],active_org_id)
        safeguards=get_org_safeguards(int(active_org_id))
    except Exception:
        sj_role="director" if u["role"]=="admin" else "intake_staff"
        safeguards={"simple_mode_locked":True,"external_ai_vendor_approved":False,"speech_third_party_consent_required":True}
    b=_org_branding(active_org_id)
    return {"authenticated":True,"user_id":u["user_id"],"email":u["email"],"role":u["role"],"sj_role":sj_role,"csrf_token":u["csrf"],
        "org_id":b["org_id"],"org_name":b["org_name"],"org_slug":b["org_slug"],"branding":b,"build":build,"safeguards":safeguards,
        "demo_login_enabled":_demo_preview_enabled(),"pilot_login_enabled":_pilot_showcase_enabled(),
        "mfa_enabled":bool(u["mfa_enabled"]),"mfa_enrollment_required":enrollment_required}
@app.post("/api/auth/logout")
def auth_logout(request:Request):
    raw=request.cookies.get("hl_session","")
    if raw:run("DELETE FROM sessions WHERE token_hash=?",(hashlib.sha256(raw.encode()).hexdigest(),))
    r=JSONResponse({"ok":True});r.delete_cookie("hl_session",path="/");r.delete_cookie("hl_csrf",path="/");return r
@app.post("/api/auth/sessions/revoke")
def auth_revoke_sessions(request:Request):
    u=getattr(request.state,"user",None)
    if not u:raise HTTPException(401,"Authentication required.")
    run("UPDATE users SET session_version=session_version+1 WHERE id=?",(u["uid"],))
    run("DELETE FROM sessions WHERE user_id=?",(u["uid"],))
    r=JSONResponse({"ok":True,"message":"All active sessions have been revoked. Sign in again."})
    r.delete_cookie("hl_session",path="/");r.delete_cookie("hl_csrf",path="/")
    return r

@app.post("/api/auth/mfa/setup")
def auth_mfa_setup(payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not u:raise HTTPException(401,"Authentication required.")
    verify_bucket=_login_bucket("mfa-setup",str(u["uid"]))
    if _login_blocked(verify_bucket):raise HTTPException(429,"Too many MFA setup attempts. Wait before trying again.")
    row=one("SELECT password_hash,mfa_enabled FROM users WHERE id=?",(u["uid"],))
    if not row or not password_ok(str(payload.get("password","")),row["password_hash"]):
        _record_login_failure(verify_bucket,5)
        raise HTTPException(400,"Current password is incorrect.")
    if row["mfa_enabled"]:raise HTTPException(409,"Multi-factor authentication is already enabled.")
    _clear_login_buckets(verify_bucket)
    secret=_new_totp_secret()
    label=(u["email"] or "account").replace(" ","%20")
    uri=f"otpauth://totp/Harborlight:{label}?secret={secret}&issuer=Harborlight&algorithm=SHA1&digits=6&period=30"
    run("UPDATE users SET mfa_secret=?,mfa_enabled=0,mfa_last_counter=-1,mfa_recovery_codes='[]' WHERE id=?",(_encrypt_mfa_secret(secret),u["uid"]))
    return {"secret":secret,"otpauth_uri":uri,"message":"Add this account to an authenticator app, then confirm with its current six-digit code."}

@app.post("/api/auth/mfa/confirm")
def auth_mfa_confirm(payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not u:raise HTTPException(401,"Authentication required.")
    row=one("SELECT mfa_secret,mfa_enabled FROM users WHERE id=?",(u["uid"],))
    if not row or not row["mfa_secret"]:raise HTTPException(400,"Start multi-factor setup first.")
    if row["mfa_enabled"]:raise HTTPException(409,"Multi-factor authentication is already enabled.")
    verify_bucket=_login_bucket("mfa-enrollment",str(u["uid"]))
    if _login_blocked(verify_bucket):raise HTTPException(429,"Too many MFA verification attempts. Wait before trying again.")
    if not _verify_totp(_decrypt_mfa_secret(row["mfa_secret"]),payload.get("totp_code")):
        _record_login_failure(verify_bucket,5)
        raise HTTPException(400,"Verification code is invalid or expired.")
    _clear_login_buckets(verify_bucket)
    recovery=[secrets.token_hex(16).upper() for _ in range(10)]
    hashes=[_recovery_hash(code) for code in recovery]
    run("UPDATE users SET mfa_enabled=1,mfa_recovery_codes=? WHERE id=?",(json.dumps(hashes),u["uid"]))
    return {"enabled":True,"recovery_codes":recovery,"warning":"Save these recovery codes securely. They are shown only once."}

@app.post("/api/auth/mfa/disable")
def auth_mfa_disable(payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not u:raise HTTPException(401,"Authentication required.")
    if MFA_REQUIRED_FOR_ADMINS and u["role"]=="admin":
        raise HTTPException(403,"Administrator multi-factor authentication cannot be disabled while the production policy is active.")
    row=one("SELECT password_hash,mfa_secret,mfa_enabled,mfa_recovery_codes FROM users WHERE id=?",(u["uid"],))
    if not row or not password_ok(str(payload.get("password","")),row["password_hash"]):
        raise HTTPException(400,"Current password is incorrect.")
    if not row["mfa_enabled"]:raise HTTPException(409,"Multi-factor authentication is not enabled.")
    verify_bucket=_login_bucket("mfa-disable",str(u["uid"]))
    if _login_blocked(verify_bucket):raise HTTPException(429,"Too many MFA verification attempts. Wait before trying again.")
    if not _consume_mfa_code(u["uid"],u["org_id"],_decrypt_mfa_secret(row["mfa_secret"]),row["mfa_recovery_codes"],payload.get("totp_code")):
        _record_login_failure(verify_bucket,5)
        raise HTTPException(400,"Verification code is invalid.")
    _clear_login_buckets(verify_bucket)
    run("UPDATE users SET mfa_secret=NULL,mfa_enabled=0,mfa_recovery_codes='[]',session_version=session_version+1 WHERE id=?",(u["uid"],))
    run("DELETE FROM sessions WHERE user_id=?",(u["uid"],))
    response=JSONResponse({"disabled":True,"message":"Multi-factor authentication disabled. Sign in again."})
    response.delete_cookie("hl_session",path="/");response.delete_cookie("hl_csrf",path="/")
    return response

def _password_reset_smtp_configured():
    return bool(SMTP_HOST and SMTP_FROM and (bool(SMTP_USERNAME)==bool(SMTP_PASSWORD)))

def send_password_reset_email(recipient,reset_url):
    if not _password_reset_smtp_configured():
        raise RuntimeError("Transactional email is not configured.")
    message=EmailMessage()
    message["Subject"]="Reset your Harborlight password"
    message["From"]=SMTP_FROM
    message["To"]=recipient
    message.set_content(
        "A password reset was requested for your Harborlight account.\n\n"
        "Use this single-use link within 20 minutes:\n"+reset_url+
        "\n\nIf you did not request this change, ignore this message. "
        "Your password will not change unless the link is used.\n"
    )
    context=ssl.create_default_context()
    if SMTP_USE_SSL:
        with smtplib.SMTP_SSL(SMTP_HOST,SMTP_PORT,context=context,timeout=SMTP_TIMEOUT_SECONDS) as client:
            if SMTP_USERNAME:client.login(SMTP_USERNAME,SMTP_PASSWORD)
            client.send_message(message)
    else:
        with smtplib.SMTP(SMTP_HOST,SMTP_PORT,timeout=SMTP_TIMEOUT_SECONDS) as client:
            client.ehlo()
            client.starttls(context=context)
            client.ehlo()
            if SMTP_USERNAME:client.login(SMTP_USERNAME,SMTP_PASSWORD)
            client.send_message(message)

@app.post("/api/auth/password-reset/request")
def auth_password_reset_request(payload:dict,request:Request):
    email=str(payload.get("email","")).strip().lower()
    if len(email)>254:email=""
    ip=request.client.host if request.client else "unknown"
    ip_bucket=_login_bucket("password-reset-ip",ip)
    account_bucket=_login_bucket("password-reset-account",email or "invalid")
    blocked=_login_blocked(ip_bucket) or _login_blocked(account_bucket)
    if not blocked:
        _record_login_failure(ip_bucket,10)
        _record_login_failure(account_bucket,3)
        lookup_token=_auth_lookup.set(True)
        try:user=one("SELECT id,email,org_id FROM users WHERE email=? AND active=1",(email,)) if email else None
        finally:_auth_lookup.reset(lookup_token)
        if user and _password_reset_smtp_configured():
            raw_token=secrets.token_urlsafe(32)
            token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            now=time.time()
            org_token=_current_org_id.set(user["org_id"])
            try:
                with connect() as c:
                    c.execute("DELETE FROM password_reset_tokens WHERE org_id=? AND (expires_at<? OR (used_at IS NOT NULL AND used_at<?))",(user["org_id"],now,now-604800))
                    c.execute("UPDATE password_reset_tokens SET used_at=? WHERE user_id=? AND used_at IS NULL",(now,user["id"]))
                    c.execute("INSERT INTO password_reset_tokens(user_id,token_hash,expires_at,used_at,created_at,org_id) VALUES(?,?,?,?,?,?)",
                              (user["id"],token_hash,now+1200,None,now,user["org_id"]))
            finally:_current_org_id.reset(org_token)
            reset_url=(APP_BASE_URL or str(request.base_url).rstrip("/"))+"/?reset_token="+quote(raw_token,safe="")
            try:
                send_password_reset_email(user["email"],reset_url)
            except Exception:
                org_token=_current_org_id.set(user["org_id"])
                try:run("UPDATE password_reset_tokens SET used_at=? WHERE token_hash=? AND used_at IS NULL",(time.time(),token_hash))
                finally:_current_org_id.reset(org_token)
    return JSONResponse({"ok":True,"message":"If an active account matches that address, recovery instructions will be sent."},202)

@app.post("/api/auth/password-reset/confirm")
def auth_password_reset_confirm(payload:dict,request:Request):
    raw_token=str(payload.get("token","")).strip()
    new_password=str(payload.get("new_password",""))
    ip=request.client.host if request.client else "unknown"
    bucket=_login_bucket("password-reset-confirm-ip",ip)
    if _login_blocked(bucket):raise HTTPException(429,"Too many recovery attempts. Wait before trying again.")
    if not PASSWORD_MIN_LENGTH<=len(new_password)<=200:raise HTTPException(400,f"Password must be {PASSWORD_MIN_LENGTH}–200 characters.")
    if not 20<=len(raw_token)<=200:
        _record_login_failure(bucket,5)
        raise HTTPException(400,"Recovery link is invalid or expired.")
    token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    lookup_token=_auth_lookup.set(True)
    try:
        candidate=one("SELECT t.user_id,t.org_id,u.active FROM password_reset_tokens t JOIN users u ON u.id=t.user_id WHERE t.token_hash=? AND t.used_at IS NULL AND t.expires_at>?",(token_hash,time.time()))
    finally:_auth_lookup.reset(lookup_token)
    if not candidate or not candidate["active"]:
        _record_login_failure(bucket,5)
        raise HTTPException(400,"Recovery link is invalid or expired.")
    org_token=_current_org_id.set(candidate["org_id"])
    try:
        now=time.time()
        with connect() as c:
            consumed=c.execute("UPDATE password_reset_tokens SET used_at=? WHERE token_hash=? AND used_at IS NULL AND expires_at>? RETURNING user_id,org_id",(now,token_hash,now)).fetchone()
            if not consumed:
                raise HTTPException(400,"Recovery link is invalid or expired.")
            updated=c.execute("UPDATE users SET password_hash=?,session_version=session_version+1 WHERE id=? AND org_id=? AND active=1",
                              (password_hash(new_password),consumed["user_id"],consumed["org_id"]))
            if updated.rowcount!=1:raise HTTPException(400,"Recovery link is invalid or expired.")
            c.execute("DELETE FROM sessions WHERE user_id=? AND org_id=?",(consumed["user_id"],consumed["org_id"]))
            c.execute("UPDATE password_reset_tokens SET used_at=? WHERE user_id=? AND used_at IS NULL",(now,consumed["user_id"]))
            append_audit_event(c,consumed["user_id"],"PASSWORD_RESET","Password reset using a single-use email recovery token.",stamp(),consumed["org_id"])
    finally:_current_org_id.reset(org_token)
    _clear_login_buckets(bucket)
    response=JSONResponse({"ok":True,"message":"Password updated. Sign in with your new password."})
    response.delete_cookie("hl_session",path="/");response.delete_cookie("hl_csrf",path="/")
    return response

@app.post("/api/auth/change-password")
def auth_change_password(payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not u:raise HTTPException(401,"Authentication required.")
    row=one("SELECT password_hash FROM users WHERE id=?",(u["uid"],))
    if not row or not password_ok(str(payload.get("current_password","")),row["password_hash"]):raise HTTPException(400,"Current password is incorrect.")
    new=str(payload.get("new_password",""))
    if not PASSWORD_MIN_LENGTH<=len(new)<=200:raise HTTPException(400,f"New password must be {PASSWORD_MIN_LENGTH}–200 characters.")
    with connect() as c:
        c.execute("UPDATE users SET password_hash=?,session_version=session_version+1 WHERE id=?",(password_hash(new),u["uid"]))
        c.execute("DELETE FROM sessions WHERE user_id=?",(u["uid"],))
        c.execute("UPDATE password_reset_tokens SET used_at=? WHERE user_id=? AND used_at IS NULL",(time.time(),u["uid"]))
    r=JSONResponse({"ok":True,"message":"Password updated. Sign in again."});r.delete_cookie("hl_session",path="/");r.delete_cookie("hl_csrf",path="/");return r
@app.get("/api/auth/workspaces")
def auth_workspaces(request:Request):
    u=getattr(request.state,"user",None)
    if not u:
        if AUTH_DISABLED:
            b=_org_branding(DEFAULT_ORG_ID)
            return {"workspaces":[{"org_id":b["org_id"],"org_name":b["org_name"],"org_slug":b["org_slug"],"role":"admin","active":True}],"active_org_id":b["org_id"]}
        raise HTTPException(401,"Authentication required.")
    active_org_id=int(u["org_id"])
    lookup_token=_auth_lookup.set(True)
    try:
        mems=[]
        try:
            mems=query(
                "SELECT org_id,role FROM organization_memberships WHERE user_id=? AND status='active' ORDER BY id",
                (int(u["uid"]),),
            )
        except Exception:
            mems=[]
        seen=set()
        out=[]
        for m_row in mems:
            oid=int(m_row["org_id"])
            if oid in seen:continue
            seen.add(oid)
            b=_org_branding(oid)
            out.append({
                "org_id":b["org_id"],
                "org_name":b["org_name"],
                "org_slug":b["org_slug"],
                "primary_color":b["primary_color"],
                "role":m_row.get("role") or u["role"],
                "active":oid==active_org_id,
            })
        if active_org_id not in seen:
            b=_org_branding(active_org_id)
            out.insert(0,{
                "org_id":b["org_id"],
                "org_name":b["org_name"],
                "org_slug":b["org_slug"],
                "primary_color":b["primary_color"],
                "role":u["role"],
                "active":True,
            })
        return {"workspaces":out,"active_org_id":active_org_id}
    finally:
        _auth_lookup.reset(lookup_token)

@app.post("/api/auth/switch-workspace")
def auth_switch_workspace(payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not u:raise HTTPException(401,"Authentication required.")
    try:target_org_id=int(payload.get("org_id"))
    except (TypeError,ValueError):raise HTTPException(400,"Valid org_id required.")
    raw=request.cookies.get("hl_session","")
    if not raw and not AUTH_DISABLED:raise HTTPException(401,"Session cookie required.")
    token_hash=hashlib.sha256(raw.encode()).hexdigest() if raw else ""
    lookup_token=_auth_lookup.set(True)
    try:
        from platform_core.memberships import get_membership_role
        mem_role=get_membership_role(int(u["uid"]),target_org_id)
        if not mem_role:
            user_row=one("SELECT org_id,role FROM users WHERE id=?",(int(u["uid"]),))
            if user_row and int(user_row["org_id"])==target_org_id:
                mem_role=user_row["role"]
        if not mem_role:
            raise HTTPException(403,"You do not have access to that food pantry workspace.")
        if token_hash:
            run("UPDATE sessions SET org_id=? WHERE token_hash=?",(target_org_id,token_hash))
    finally:
        _auth_lookup.reset(lookup_token)
    try:
        from st_josephs_ops import get_user_pantry_role
        sj_role=get_user_pantry_role(u["email"],mem_role,target_org_id)
    except Exception:
        sj_role="director" if mem_role=="admin" else "intake_staff"
    return {"ok":True,"org_id":target_org_id,"role":mem_role,"sj_role":sj_role,"branding":_org_branding(target_org_id)}

@app.get("/api/admin/users")
def admin_users(request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):raise HTTPException(403,"Administrator access required.")
    org_id=(u["org_id"] if u else None) or _current_org_id.get() or DEFAULT_ORG_ID
    lookup_token=_auth_lookup.set(True)
    try:
        rows=query(
            """SELECT u.id,u.email,COALESCE(m.role,u.role) AS role,u.active
               FROM users u
               LEFT JOIN organization_memberships m ON m.user_id=u.id AND m.org_id=? AND m.status='active'
               WHERE u.org_id=? OR m.org_id=?
               ORDER BY u.id""",
            (org_id,org_id,org_id),
        )
    except Exception:
        rows=query("SELECT id,email,role,active FROM users WHERE org_id=? ORDER BY id",(org_id,))
    finally:
        _auth_lookup.reset(lookup_token)
    try:
        from st_josephs_ops import get_user_pantry_role
        for r in rows:
            r["sj_role"]=get_user_pantry_role(r["email"],r["role"],org_id)
    except Exception:
        for r in rows:
            r["sj_role"]="director" if r["role"]=="admin" else "intake_staff"
    return rows
@app.post("/api/admin/users")
def admin_create_user(payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):raise HTTPException(403,"Administrator access required.")
    email=str(payload.get("email","")).strip().lower();pw=str(payload.get("password",""));role=str(payload.get("role","staff"))
    if "@" not in email or len(email)>254:raise HTTPException(400,"Valid email required.")
    if not PASSWORD_MIN_LENGTH<=len(pw)<=200:raise HTTPException(400,f"Password must be {PASSWORD_MIN_LENGTH}–200 characters.")
    if role not in ("admin","staff"):raise HTTPException(400,"Role must be admin or staff.")
    org_id=u["org_id"] if u else DEFAULT_ORG_ID
    lookup_token=_auth_lookup.set(True)
    try:
        existing=one("SELECT id,email,role,active,org_id FROM users WHERE lower(email)=?",(email,))
        if existing:
            if int(existing["org_id"])==int(org_id):
                raise HTTPException(409,"Account already exists in this pantry.")
            from platform_core.memberships import ensure_platform_schema
            now_ts=stamp()
            with connect() as c:
                if not DATABASE_URL:
                    ensure_platform_schema(c)
                c.execute(
                    """INSERT INTO organization_memberships(user_id,org_id,role,status,created_by,created_at,updated_at)
                       VALUES(?,?,?,'active',?,?,?)
                       ON CONFLICT(user_id,org_id) DO UPDATE SET role=excluded.role,status='active',updated_at=excluded.updated_at""",
                    (int(existing["id"]),int(org_id),role,(u["email"] if u else "admin"),now_ts,now_ts),
                )
            return {"id":existing["id"],"email":existing["email"],"role":role,"active":existing["active"],"linked_existing_user":True}
    finally:
        _auth_lookup.reset(lookup_token)
    from platform_core.memberships import ensure_platform_schema
    now_ts=stamp()
    try:
        with connect() as c:
            if not DATABASE_URL:
                ensure_platform_schema(c)
            row=c.execute(
                "INSERT INTO users(email,password_hash,role,active,org_id) VALUES(?,?,?,1,?) RETURNING id",
                (email,password_hash(pw),role,org_id),
            ).fetchone()
            uid=int(row["id"])
            c.execute(
                """INSERT INTO organization_memberships(user_id,org_id,role,status,created_by,created_at,updated_at)
                   VALUES(?,?,?,'active',?,?,?)
                   ON CONFLICT(user_id,org_id) DO UPDATE SET role=excluded.role,status='active',updated_at=excluded.updated_at""",
                (uid,int(org_id),role,(u["email"] if u else "admin"),now_ts,now_ts),
            )
    except DB_INTEGRITY_ERRORS:
        raise HTTPException(409,"Account already exists.")
    return one("SELECT id,email,role,active FROM users WHERE id=?",(uid,))
@app.patch("/api/admin/users/{uid}")
def admin_update_user(uid:int,payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):raise HTTPException(403,"Administrator access required.")
    org_id=(u["org_id"] if u else None) or _current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        target=c.execute("SELECT id,email,role,active FROM users WHERE id=? AND org_id=?",(uid,org_id)).fetchone()
        if not target:raise HTTPException(404,"User not found.")
        new_email=str(payload.get("email",target["email"])).strip().lower()
        new_role=str(payload.get("role",target["role"])).strip().lower()
        new_active=payload.get("active",bool(target["active"]))
        new_pw=str(payload.get("password") or "").strip()
        if "@" not in new_email or len(new_email)>254:raise HTTPException(400,"Valid email required.")
        if new_role not in ("admin","staff"):raise HTTPException(400,"Role must be admin or staff.")
        if not isinstance(new_active,bool):raise HTTPException(400,"active must be boolean.")
        if new_pw and not PASSWORD_MIN_LENGTH<=len(new_pw)<=200:raise HTTPException(400,f"Password must be {PASSWORD_MIN_LENGTH}–200 characters.")
        if u and uid==u["uid"] and not new_active:raise HTTPException(400,"Cannot disable your own account.")
        demoting_or_disabling_admin=(target["role"]=="admin" and target["active"] and (new_role!="admin" or not new_active))
        if demoting_or_disabling_admin and c.execute("SELECT COUNT(*) AS total FROM users WHERE role='admin' AND active=1 AND org_id=?",(org_id,)).fetchone()["total"]<=1:
            raise HTTPException(400,"At least one active administrator must remain.")
        try:
            if new_pw:
                c.execute("UPDATE users SET email=?,role=?,active=?,password_hash=? WHERE id=? AND org_id=?",(new_email,new_role,int(new_active),password_hash(new_pw),uid,org_id))
            else:
                c.execute("UPDATE users SET email=?,role=?,active=? WHERE id=? AND org_id=?",(new_email,new_role,int(new_active),uid,org_id))
        except DB_INTEGRITY_ERRORS:
            raise HTTPException(409,"Another account already uses that email.")
        if not new_active:
            c.execute("DELETE FROM sessions WHERE user_id=?",(uid,))
        c.execute(
            "UPDATE organization_memberships SET role=?,status=?,updated_at=? WHERE user_id=? AND org_id=?",
            (new_role,"active" if new_active else "inactive",stamp(),uid,org_id),
        )
        c.commit()
    return one("SELECT id,email,role,active FROM users WHERE id=? AND org_id=?",(uid,org_id))

@app.patch("/api/admin/users/{uid}/active")
def admin_set_active(uid:int,payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):raise HTTPException(403,"Administrator access required.")
    active=payload.get("active")
    if not isinstance(active,bool):raise HTTPException(400,"active must be boolean.")
    if u and uid==u["uid"]:raise HTTPException(400,"Cannot disable your own account.")
    org_id=(u["org_id"] if u else None) or _current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        target=c.execute("SELECT id,role,active FROM users WHERE id=? AND org_id=?",(uid,org_id)).fetchone()
        if not target:raise HTTPException(404,"User not found.")
        if not active and target["role"]=="admin" and target["active"] and c.execute("SELECT COUNT(*) AS total FROM users WHERE role='admin' AND active=1 AND org_id=?",(org_id,)).fetchone()["total"]<=1:raise HTTPException(400,"At least one active administrator must remain.")
        c.execute("UPDATE users SET active=? WHERE id=? AND org_id=?",(int(active),uid,org_id))
        if not active:
            c.execute("DELETE FROM sessions WHERE user_id=?",(uid,))
            c.execute("UPDATE password_reset_tokens SET used_at=? WHERE user_id=? AND used_at IS NULL",(time.time(),uid))
        c.commit()
    return {"ok":True}
@app.get("/api/admin/audit")
def admin_audit(request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):raise HTTPException(403,"Administrator access required.")
    return query("SELECT a.*,u.email FROM audit_log a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 500")

@app.get("/api/admin/audit/verify")
def admin_audit_verify(request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):raise HTTPException(403,"Administrator access required.")
    org_id=u["org_id"] if u else DEFAULT_ORG_ID
    result=verify_audit_chain(org_id)
    if not result["valid"]:
        raise HTTPException(409,{"message":"Audit chain integrity check failed.","checked":result["checked"],"failed_entry_id":result["failed_entry_id"]})
    try:
        from st_josephs.rbac import verify_sj_audit_chain
        sj_result=verify_sj_audit_chain(org_id)
        if not sj_result["valid"]:
            raise HTTPException(409,{"message":"Operational sj_audit_log chain integrity check failed.","checked":sj_result["checked"],"failed_entry_id":sj_result["failed_entry_id"]})
        result={**result,"sj_audit":sj_result}
    except HTTPException:
        raise
    except Exception:
        pass
    return result


from server.models import (  # noqa: E402,F401
    Donation,
    Draft,
    Intake,
    Item,
    Movement,
    Person,
    PublicIntake,
    Shift,
)

@app.get("/")
def home():
    p=Path("static/index.html")
    return HTMLResponse(p.read_text() if p.exists() else "<h1>Harborlight API is running</h1>")
@app.get("/p/{org_slug}")
def branded_pantry_entry(org_slug:str):
    return FileResponse("static/index.html",headers={"Cache-Control":"no-store"})

@app.get("/invite/{token}")
def invite_accept_entry(token:str):
    return FileResponse("static/index.html",headers={"Cache-Control":"no-store"})

def _sign_invite_token(org_id:int,email:str,core_role:str,sj_role:str,expires_at:float)->str:
    import base64
    payload_bytes=json.dumps({
        "o":int(org_id),"e":email,"r":core_role,"s":sj_role,"x":int(expires_at),"n":secrets.token_hex(6)
    },separators=(",",":")).encode("utf-8")
    b64=base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig=hmac.new(LOGIN_RATE_LIMIT_SECRET,b"hl-invite-v1:"+b64.encode("ascii"),hashlib.sha256).hexdigest()[:32]
    return f"hlv1.{b64}.{sig}"

def _verify_signed_invite_token(token:str)->dict|None:
    import base64
    tok=str(token or "").strip()
    if not tok.startswith("hlv1."):
        return None
    parts=tok.split(".")
    if len(parts)!=3:
        return None
    _,b64,sig=parts
    expected=hmac.new(LOGIN_RATE_LIMIT_SECRET,b"hl-invite-v1:"+b64.encode("ascii"),hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig,expected):
        return None
    try:
        pad="="*((4-len(b64)%4)%4)
        data=json.loads(base64.urlsafe_b64decode((b64+pad).encode("ascii")).decode("utf-8"))
        if float(data.get("x",0))<time.time():
            return None
        return {
            "id":None,
            "org_id":int(data["o"]),
            "email":str(data["e"]).strip().lower(),
            "role":str(data.get("r") or "staff"),
            "sj_role":str(data.get("s") or "intake_staff"),
            "expires_at":float(data["x"]),
            "accepted_at":None,
            "revoked_at":None,
        }
    except Exception:
        return None

@app.post("/api/admin/invites")
def admin_create_invite(payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):
        raise HTTPException(403,"Administrator access required.")
    email=str(payload.get("email","") or "").strip().lower()
    if "@" not in email or len(email)>254:
        raise HTTPException(400,"Valid email required.")
    sj_role=str(payload.get("sj_role","intake_staff") or "intake_staff").strip().lower()
    core_role="admin" if sj_role in ("admin","director","director_admin") else "staff"
    org_id=int((u["org_id"] if u else None) or _current_org_id.get() or DEFAULT_ORG_ID)
    expires_at=time.time()+72*3600
    raw_token=_sign_invite_token(org_id,email,core_role,sj_role,expires_at)
    tok_hash=hashlib.sha256(raw_token.encode()).hexdigest()
    now_ts=stamp()
    lookup_token=_auth_lookup.set(True)
    try:
        with connect() as c:
            if APP_ENV!="production":
                from platform_core.memberships import ensure_platform_schema
                ensure_platform_schema(c)
            c.execute(
                "INSERT INTO organization_invitations(org_id,email,role,token_hash,expires_at,invited_by,created_at) VALUES(?,?,?,?,?,?,?)",
                (org_id,email,core_role,tok_hash,expires_at,(u["email"] if u else "admin"),now_ts),
            )
    except Exception:
        # Signed HMAC invite token remains valid for 72h even if organization_invitations is not yet migrated/granted on RDS.
        pass
    finally:
        _auth_lookup.reset(lookup_token)
    try:
        from st_josephs_ops import ensure_st_josephs_tables, ROLE_ALIASES
        ensure_st_josephs_tables()
        canon=ROLE_ALIASES.get(sj_role,sj_role)
        with connect() as c:
            c.execute(
                """INSERT INTO sj_role_assignments(org_id,user_email,role,assigned_by,updated_at)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(org_id,user_email) DO UPDATE SET role=excluded.role,assigned_by=excluded.assigned_by,updated_at=excluded.updated_at""",
                (org_id,email,canon,(u["email"] if u else "admin"),now_ts),
            )
    except Exception:
        pass
    return {"ok":True,"email":email,"role":core_role,"sj_role":sj_role,"invite_token":raw_token,"invite_path":f"/invite/{raw_token}","expires_at":expires_at}

@app.get("/api/auth/invite/{token}")
def inspect_invite(token:str):
    tok_hash=hashlib.sha256(str(token or "").encode()).hexdigest()
    inv=None
    lookup_token=_auth_lookup.set(True)
    try:
        with connect() as c:
            if APP_ENV!="production":
                from platform_core.memberships import ensure_platform_schema
                ensure_platform_schema(c)
            inv=c.execute(
                "SELECT id,org_id,email,role,expires_at,accepted_at,revoked_at FROM organization_invitations WHERE token_hash=?",
                (tok_hash,),
            ).fetchone()
    except Exception:
        inv=None
    finally:
        _auth_lookup.reset(lookup_token)
    if not inv:
        inv=_verify_signed_invite_token(token)
    if not inv or inv["accepted_at"] or inv["revoked_at"] or float(inv["expires_at"])<time.time():
        raise HTTPException(404,"Invite link is invalid or has expired.")
    b=_org_branding(inv["org_id"])
    return {"valid":True,"email":inv["email"],"role":inv["role"],"branding":b}

@app.post("/api/auth/invite/accept")
def accept_invite(payload:dict,request:Request):
    raw_token=str(payload.get("token","") or "").strip()
    pw=str(payload.get("password","") or "")
    if not PASSWORD_MIN_LENGTH<=len(pw)<=200:
        raise HTTPException(400,f"Password must be {PASSWORD_MIN_LENGTH}–200 characters.")
    tok_hash=hashlib.sha256(raw_token.encode()).hexdigest()
    now=time.time(); now_ts=stamp()
    inv=None
    lookup_token=_auth_lookup.set(True)
    try:
        try:
            with connect() as c:
                if APP_ENV!="production":
                    from platform_core.memberships import ensure_platform_schema
                    ensure_platform_schema(c)
                inv=c.execute(
                    "SELECT id,org_id,email,role,expires_at,accepted_at,revoked_at FROM organization_invitations WHERE token_hash=?",
                    (tok_hash,),
                ).fetchone()
        except Exception:
            inv=None
        if not inv:
            inv=_verify_signed_invite_token(raw_token)
        if not inv or inv["accepted_at"] or inv["revoked_at"] or float(inv["expires_at"])<now:
            raise HTTPException(400,"Invite link is invalid or has expired.")
        org_id=int(inv["org_id"]); email=str(inv["email"]).strip().lower(); role=inv["role"]
        with connect() as c:
            existing=c.execute("SELECT id,session_version FROM users WHERE lower(email)=?",(email,)).fetchone()
            if existing:
                uid=int(existing["id"]); sver=int(existing["session_version"] or 1)
            else:
                cur=c.execute(
                    "INSERT INTO users(email,password_hash,role,active,org_id) VALUES(?,?,?,1,?) RETURNING id",
                    (email,password_hash(pw),role,org_id),
                )
                uid=int(cur.fetchone()["id"]); sver=1
        try:
            with connect() as c:
                c.execute(
                    """INSERT INTO organization_memberships(user_id,org_id,role,status,created_by,created_at,updated_at)
                       VALUES(?,?,?,'active','invite',?,?)
                       ON CONFLICT(user_id,org_id) DO UPDATE SET role=excluded.role,status='active',updated_at=excluded.updated_at""",
                    (uid,org_id,role,now_ts,now_ts),
                )
        except Exception:
            pass
        if inv.get("id") is not None:
            try:
                with connect() as c:
                    c.execute("UPDATE organization_invitations SET accepted_at=? WHERE id=?",(now_ts,inv["id"]))
            except Exception:
                pass
    finally:
        _auth_lookup.reset(lookup_token)
    ip=request.client.host if request.client else "unknown"
    ip_bucket=_login_bucket("ip",ip)
    sess_tok=secrets.token_urlsafe(36); csrf=secrets.token_urlsafe(24)
    org_token=_current_org_id.set(org_id)
    try:
        run("INSERT INTO sessions(token_hash,user_id,expires,csrf,org_id,created_at,last_seen_at,ip_hash,user_agent_hash,session_version) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (hashlib.sha256(sess_tok.encode()).hexdigest(),uid,now+SESSION_HOURS*3600,csrf,org_id,now,now,ip_bucket,_login_bucket("user-agent",request.headers.get("user-agent","")),sver))
    finally:
        _current_org_id.reset(org_token)
    try:
        from st_josephs_ops import get_user_pantry_role
        sj_role=get_user_pantry_role(email,role,org_id)
    except Exception:
        sj_role="director" if role=="admin" else "intake_staff"
    b=_org_branding(org_id)
    resp=JSONResponse({"ok":True,"email":email,"role":role,"sj_role":sj_role,"csrf_token":csrf,"org_id":org_id,"branding":b})
    resp.set_cookie("hl_session",sess_tok,httponly=True,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    resp.set_cookie("hl_csrf",csrf,httponly=False,secure=COOKIE_SECURE,samesite="strict",max_age=SESSION_HOURS*3600,path="/")
    return resp

@app.get("/api/public/pantry/by-host")
def public_pantry_by_host(request:Request):
    host=str(request.headers.get("host","") or "").split(":")[0].strip().lower()
    if not host:raise HTTPException(404,"Not found.")
    lookup_token=_auth_lookup.set(True)
    try:
        org=one("SELECT id FROM organizations WHERE lower(custom_domain)=? AND custom_domain!=''",(host,))
    finally:
        _auth_lookup.reset(lookup_token)
    if not org:raise HTTPException(404,"No pantry mapped to this domain.")
    b=_org_branding(org["id"])
    return {k:b[k] for k in ("org_name","org_slug","tagline","city_region","primary_color","accent_color","logo_data","default_language","currency_code","currency_symbol","unit_system","country_code")}

@app.get("/api/public/pantry/{org_slug}")
def public_pantry_branding(org_slug:str):
    slug=str(org_slug or "").strip().lower()
    lookup_token=_auth_lookup.set(True)
    try:
        org=one("SELECT id FROM organizations WHERE lower(slug)=?",(slug,))
    finally:
        _auth_lookup.reset(lookup_token)
    if not org:
        raise HTTPException(404,"Food pantry workspace not found.")
    b=_org_branding(org["id"])
    return {
        "org_name":b["org_name"],
        "org_slug":b["org_slug"],
        "tagline":b["tagline"],
        "city_region":b["city_region"],
        "primary_color":b["primary_color"],
        "accent_color":b["accent_color"],
        "logo_data":b["logo_data"],
        "default_language":b["default_language"],
        "currency_code":b["currency_code"],
        "currency_symbol":b["currency_symbol"],
        "unit_system":b["unit_system"],
        "country_code":b["country_code"],
    }

@app.get("/api/public/pantry/{org_slug}/manifest.json")
def public_pantry_manifest(org_slug:str):
    b=public_pantry_branding(org_slug)
    return JSONResponse({
        "name":b["org_name"],
        "short_name":b["org_name"][:24],
        "description":b["tagline"],
        "start_url":f"/p/{b['org_slug']}",
        "display":"standalone",
        "background_color":"#f4f7f5",
        "theme_color":b["primary_color"],
        "icons":[{"src":b["logo_data"] or "/static/favicon-512.png","sizes":"512x512","type":"image/png"}],
    })

@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse("static/favicon.ico", media_type="image/x-icon", headers={"Cache-Control": "public, max-age=3600"})

@app.get("/apple-touch-icon.png", include_in_schema=False)
@app.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
def root_apple_touch_icon():
    return FileResponse("static/apple-touch-icon.png", media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})

@app.get("/sw.js", include_in_schema=False)
def root_service_worker():
    return FileResponse(
        "static/sw.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
    )
@app.get("/api/health")
def health():return {"status":"ok","database":"PostgreSQL" if DATABASE_URL else "SQLite","auth_enabled":not AUTH_DISABLED,"environment":APP_ENV,"build":_build_metadata()}
@app.get("/api/health/ready")
def readiness():
    from production_observability import get_readiness_status
    ready, payload = get_readiness_status()
    if APP_ENV == "production":
        return JSONResponse(status_code=200 if ready else 503, content={"status": payload["status"]})
    if not ready:
        return JSONResponse(status_code=503, content={"detail": "Application is not ready.", **payload})
    return payload

@app.get("/api/admin/scale-readiness")
def admin_scale_readiness(request:Request):
    u=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not u or u["role"]!="admin"):
        raise HTTPException(403,"Administrator access required.")
    lookup_token=_auth_lookup.set(True)
    try:
        org_count=one("SELECT COUNT(*) AS c FROM organizations")["c"]
    finally:
        _auth_lookup.reset(lookup_token)
    s3_bucket=os.getenv("S3_MEDIA_BUCKET","").strip()
    return {
        "database_engine":"postgresql" if DATABASE_URL else "sqlite",
        "rls_enforced":bool(DATABASE_URL),
        "object_storage_mode":"s3" if s3_bucket else "local_tenant_disk",
        "object_storage_bucket":s3_bucket or None,
        "tenant_count":int(org_count),
        "multi_pantry_ready":True,
    }

@app.get("/api/admin/operations/status")
def operations_status(request:Request):
    user=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not user or user.get("role")!="admin"):
        raise HTTPException(403,"Administrator access required.")
    org_id=(user or {}).get("org_id") or _current_org_id.get() or DEFAULT_ORG_ID
    try:
        with connect() as c:c.execute("SELECT 1").fetchone()
        database={"connected":True,"engine":"PostgreSQL" if DATABASE_URL else "SQLite"}
    except Exception:
        database={"connected":False,"engine":"PostgreSQL" if DATABASE_URL else "SQLite"}
    try:
        audit=verify_audit_chain(org_id)
    except Exception:
        audit={"valid":False,"checked":0,"failed_entry_id":None,"status":"unavailable"}
    s3_configured=all(os.getenv(key,"").strip() for key in ("AWS_REGION","S3_BACKUP_BUCKET","S3_BACKUP_KMS_KEY_ARN"))
    encryption_key_configured=bool(os.getenv("BACKUP_ENCRYPTION_KEY","").strip())
    try:
        with connect() as c:
            adm_row=c.execute("SELECT COUNT(*) AS cnt FROM users WHERE org_id=? AND role='admin' AND active=1",(org_id,)).fetchone()
            active_admin_count=int(adm_row["cnt"] or 0) if adm_row else 0
    except Exception:
        active_admin_count=0
    return {
        "database":database,
        "audit_chain":audit,
        "backup":{
            "s3_target_configured":s3_configured,
            "application_encryption_key_configured":encryption_key_configured,
            "automation_enabled":os.getenv("BACKUP_AUTOMATION_ENABLED","false").lower()=="true",
            "note":"Configuration indicators only; they do not prove that a scheduled backup or restore drill has succeeded."
        },
        "continuity":{
            "active_admin_count":active_admin_count,
            "second_admin_configured":active_admin_count>=2,
            "warning":None if active_admin_count>=2 else "Only one active administrator is configured. Add a second administrator for pantry continuity."
        },
        "monitoring":{
            "health_endpoint":"/api/health",
            "readiness_endpoint":"/api/health/ready",
            "incident_runbook":"docs/INCIDENT_RESPONSE.md",
            "alerts_verified":bool(database.get("connected"))
        },
        "outbound_email_enabled":OUTBOUND_EMAIL_ENABLED,
        "environment":APP_ENV
    }

@app.get("/intake/{org_slug}")
def public_intake_page(org_slug:str):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}",org_slug):
        raise HTTPException(404,"Intake page not found.")
    page=Path("static/intake.html")
    if not page.exists():raise HTTPException(404,"Intake page not found.")
    return HTMLResponse(page.read_text(),headers={"Cache-Control":"no-store"})

def _public_intake_org(org_slug):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}",org_slug):
        raise HTTPException(404,"Intake page not found.")
    organization=one("SELECT id,name,slug FROM organizations WHERE slug=?",(org_slug,))
    if not organization:raise HTTPException(404,"Intake page not found.")
    return organization

@app.get("/api/public/intake/{org_slug}")
def public_intake_config(org_slug:str):
    organization=_public_intake_org(org_slug)
    return {"organization_name":organization["name"],"categories":["Food assistance","Housing","Utilities","Transportation","Clothing","Health and wellness","Other"],"privacy_notice":"Only provide information needed to understand your request. Staff will review your submission. Submitting this form does not guarantee assistance or establish eligibility. Do not include Social Security numbers, financial account details, passwords, or medical records."}

@app.post("/api/public/intake/{org_slug}")
def submit_public_intake(org_slug:str,payload:PublicIntake,request:Request):
    organization=_public_intake_org(org_slug)
    name=payload.name.strip()
    need=payload.need.strip()
    email=payload.email.strip().lower()
    phone=payload.phone.strip()
    notes=payload.notes.strip()
    if payload.website.strip():
        return {"reference":"HL-"+secrets.token_hex(4).upper(),
                "message":"Your request has been submitted. Keep this reference number for follow-up."}
    if not payload.privacy_acknowledged:
        raise HTTPException(422,"Please confirm that you have read the privacy notice.")
    if len(name)<2 or len(need)<2:raise HTTPException(422,"Name and assistance category are required.")
    if email and not re.fullmatch(r"[^@\s]+@[^\s]+\.[^\s]+",email):
        raise HTTPException(422,"Enter a valid email address or leave it blank.")
    if not email and not phone:raise HTTPException(422,"Provide at least one way for staff to contact you.")
    if payload.urgency not in ("Standard","Urgent"):raise HTTPException(422,"Select a valid urgency.")
    ip=request.client.host if request.client else "unknown"
    rate_secret=PUBLIC_INTAKE_RATE_LIMIT_SECRET or "harborlight-development-only"
    bucket=hmac.new(rate_secret.encode(),(str(organization["id"])+":"+ip).encode(),hashlib.sha256).hexdigest()
    now=time.time()
    org_token=_current_org_id.set(organization["id"])
    try:
        with connect() as c:
            rate=c.execute("""INSERT INTO public_intake_rate_limits(bucket_hash,window_started,submissions,blocked_until)
                VALUES(?,?,1,0) ON CONFLICT(bucket_hash) DO UPDATE SET
                window_started=CASE WHEN public_intake_rate_limits.window_started<=? THEN excluded.window_started ELSE public_intake_rate_limits.window_started END,
                submissions=CASE WHEN public_intake_rate_limits.window_started<=? THEN 1 ELSE public_intake_rate_limits.submissions+1 END,
                blocked_until=CASE WHEN public_intake_rate_limits.window_started<=? THEN 0
                    WHEN public_intake_rate_limits.submissions+1>? THEN ? ELSE public_intake_rate_limits.blocked_until END
                RETURNING submissions,blocked_until""",
                (bucket,now,now-3600,now-3600,now-3600,5,now+3600)).fetchone()
            if rate["blocked_until"]>now or rate["submissions"]>5:
                raise HTTPException(429,"Too many submissions. Please try again later.")
            ref="HL-"+secrets.token_hex(4).upper()
            created=stamp()
            row=c.execute("""INSERT INTO requests(ref,name,phone,email,household,need,urgency,notes,status,assigned_to,created_at,updated_at,follow_up,org_id)
                VALUES(?,?,?,?,?,?,?,?,'New','',?,?, '',?) RETURNING id""",
                (ref,name,phone,email,payload.household,need,payload.urgency,notes,created,created,organization["id"])).fetchone()
            _record_fulfillment_event(c,row["id"],"Public intake received","Applicant submitted the public assistance form.","Public intake",organization["id"])
            _record_fulfillment_event(c,row["id"],"Public intake privacy notice acknowledged",
                "Applicant confirmed they reviewed the intake privacy notice (notice version 1).",
                "Public intake",organization["id"])
    finally:
        _current_org_id.reset(org_token)
    return {"reference":ref,"message":"Your request has been submitted. Keep this reference number for follow-up."}

def _is_admin_user(request:Request)->bool:
    if AUTH_DISABLED:return True
    u=getattr(request.state,"user",None)
    return bool(u and str(u.get("role","")).lower()=="admin")

def _request_pantry_role(request:Request)->str:
    if AUTH_DISABLED:return "director"
    u=getattr(request.state,"user",None)
    if not u:return ""
    try:
        from st_josephs_ops import get_user_pantry_role
        return get_user_pantry_role(str(u.get("email","")),str(u.get("role","")),u.get("org_id"))
    except Exception:
        return "director" if str(u.get("role","")).lower()=="admin" else "intake_staff"

def _require_pantry_roles(request:Request,allowed:set[str],detail:str="Your volunteer role does not have permission for this action.")->str:
    if AUTH_DISABLED or _is_admin_user(request):
        return "director"
    role=_request_pantry_role(request)
    if role not in allowed:
        raise HTTPException(403,detail)
    return role

def _redact_request_pii(row:dict)->dict:
    out=dict(row)
    out["phone"]=""
    out["email"]=""
    out["notes"]=""
    out["pii_redacted"]=True
    return out

@app.get("/api/requests")
def get_requests(request:Request,include_archived:bool=False):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer"},"Your role does not have access to household intake records.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    if include_archived:
        rows=query("SELECT * FROM requests WHERE org_id=? ORDER BY created_at DESC",(org_id,))
    else:
        rows=query("SELECT * FROM requests WHERE org_id=? AND COALESCE(status,'')!='Archived' ORDER BY created_at DESC",(org_id,))
    today_prefix=datetime.now(timezone.utc).date().isoformat()
    local_today=date.today().isoformat()
    today_prefixes={today_prefix,local_today}
    bags_by_req:Dict[int,int]={}
    bags_by_name:Dict[str,int]={}
    snap_reqs:set[int]=set()
    try:
        s_rows=query(
            "SELECT request_id, SUM(CASE WHEN voided_at IS NULL THEN COALESCE(quantity,1) ELSE 0 END) AS qty FROM distribution_snapshots WHERE org_id=? AND (created_at LIKE ? OR created_at LIKE ?) GROUP BY request_id",
            (org_id,f"{local_today}%",f"{today_prefix}%"),
        )
        for sr in s_rows:
            rid=int(sr.get("request_id") or 0)
            snap_reqs.add(rid)
            if int(sr.get("qty") or 0)>0:
                bags_by_req[rid]=int(sr.get("qty") or 0)
    except Exception:
        pass
    try:
        ev_rows=query(
            "SELECT request_id, event_type, note, created_at FROM fulfillment_events WHERE org_id=? AND (created_at LIKE ? OR created_at LIKE ?)",
            (org_id,f"{local_today}%",f"{today_prefix}%"),
        )
        for ev in ev_rows:
            rid=int(ev.get("request_id") or 0)
            if rid in snap_reqs:
                continue
            et=str(ev.get("event_type") or "").lower()
            if "void" in et:
                continue
            if "bag" in et or "distribut" in et or "fulfilled" in et:
                m_qty=re.search(r"gave\s+(\d+)\s+",str(ev.get("note") or ""),re.IGNORECASE)
                qty=int(m_qty.group(1)) if m_qty else 1
                bags_by_req[rid]=bags_by_req.get(rid,0)+qty
    except Exception:
        pass
    try:
        v_rows=query(
            """SELECT lower(h.primary_contact) AS cname, SUM(COALESCE(v.package_quantity,1)) AS qty
               FROM sj_visits v JOIN sj_households h ON h.id=v.household_id
               WHERE v.org_id=? AND v.visit_date IN (?,?) GROUP BY lower(h.primary_contact)""",
            (org_id,local_today,today_prefix),
        )
        for vr in v_rows:
            cname=str(vr.get("cname") or "").strip()
            if cname:
                bags_by_name[cname]=int(vr.get("qty") or 0)
    except Exception:
        pass
    enriched=[]
    for r in rows:
        item=dict(r)
        rid=int(item.get("id") or 0)
        cname=str(item.get("name") or "").strip().lower()
        upd_date=str(item.get("updated_at") or "")[:10]
        from_ev=bags_by_req.get(rid,0)
        from_sj=bags_by_name.get(cname,0)
        bags_today=max(from_ev,from_sj)
        checked_in=bags_today>0 or (str(item.get("status") or "")=="Fulfilled" and upd_date in today_prefixes)
        if checked_in and bags_today==0:
            bags_today=1
        item["checked_in_today"]=checked_in
        item["bags_given_today"]=bags_today
        enriched.append(_redact_request_pii(item) if not _is_admin_user(request) else item)
    return enriched

@app.post("/api/requests")
def add_request(x:Intake,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer"},"Your role cannot create household intake records.")
    ref="HL-"+secrets.token_hex(3).upper(); qr_tok="HLQ-"+secrets.token_hex(4).upper(); created=stamp()
    actor=(getattr(request.state,"user",None) or {}).get("email","local-development")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    diet_json=json.dumps([str(f).strip().lower() for f in (x.dietary_flags or []) if str(f).strip()])
    name_clean=x.name.strip()
    phone_clean=re.sub(r"\D+","",x.phone or "")
    with connect() as c:
        if not x.allow_duplicate:
            dup=c.execute(
                "SELECT id,ref,name,phone,household FROM requests WHERE org_id=? AND lower(trim(name))=lower(?) AND status!='Cancelled' ORDER BY id DESC LIMIT 5",
                (org_id,name_clean),
            ).fetchall()
            for cand in dup:
                cand_phone=re.sub(r"\D+","",cand["phone"] or "")
                same_phone=bool(phone_clean and cand_phone and phone_clean==cand_phone)
                same_size=int(cand["household"] or 1)==int(x.household or 1)
                if same_phone or same_size or (not phone_clean and not cand_phone):
                    raise HTTPException(
                        409,
                        f"Household '{cand['name']}' already exists (Ref {cand['ref']}, family of {cand['household']}). Search and check them in instead of creating a duplicate.",
                    )
            if len(phone_clean)>=7:
                phone_rows=c.execute(
                    "SELECT id,ref,name,phone,household FROM requests WHERE org_id=? AND phone!='' AND status!='Cancelled' ORDER BY id DESC LIMIT 500",
                    (org_id,),
                ).fetchall()
                for cand in phone_rows:
                    if re.sub(r"\D+","",cand["phone"] or "")==phone_clean:
                        raise HTTPException(
                            409,
                            f"Phone number matches existing household '{cand['name']}' (Ref {cand['ref']}, family of {cand['household']}). Check them in instead of creating a duplicate household.",
                        )
        row=c.execute(
            "INSERT INTO requests(ref,qr_token,name,phone,email,household,children_count,adults_count,seniors_count,dietary_flags,need,urgency,notes,created_at,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
            (ref,qr_tok,name_clean,x.phone,x.email,x.household,x.children_count,x.adults_count,x.seniors_count,diet_json,x.need,x.urgency,x.notes,created,created,org_id),
        ).fetchone()
        rid=row["id"]
        _record_fulfillment_event(c,rid,"Intake received","Assistance request recorded.",actor,org_id)
    created_row=one("SELECT * FROM requests WHERE id=?",(rid,))
    return created_row if _is_admin_user(request) else _redact_request_pii(created_row)

@app.get("/api/requests/by-qr/{qr_token}")
def get_request_by_qr(qr_token:str,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer"},"Your role does not have access to household pantry cards.")
    tok=str(qr_token or "").strip().upper()
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    try:
        row=one("SELECT * FROM requests WHERE org_id=? AND (upper(qr_token)=? OR upper(ref)=?)",(org_id,tok,tok))
    except Exception:
        row=one("SELECT * FROM requests WHERE org_id=? AND upper(ref)=?",(org_id,tok))
    if not row:
        raise HTTPException(404,"Pantry card not found in this workspace.")
    return row if _is_admin_user(request) else _redact_request_pii(row)

@app.get("/api/requests/{rid}/pantry-card")
def get_household_pantry_card(rid:int,request:Request):
    if not _is_admin_user(request):
        raise HTTPException(403,"Administrator access required to issue household pantry cards.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    try:
        row=one("SELECT id,ref,qr_token,name,household FROM requests WHERE id=? AND org_id=?",(rid,org_id))
    except Exception:
        row=one("SELECT id,ref,name,household FROM requests WHERE id=? AND org_id=?",(rid,org_id))
    if not row:
        raise HTTPException(404,"Household not found.")
    tok=row.get("qr_token") or ""
    if not tok:
        tok="HLQ-"+secrets.token_hex(4).upper()
        try:
            run("UPDATE requests SET qr_token=? WHERE id=? AND org_id=?",(tok,rid,org_id))
        except Exception:
            tok=row["ref"]
    b=_org_branding(org_id)
    return {
        "id":row["id"],
        "ref":row["ref"],
        "qr_token":tok,
        "household_name":row["name"],
        "household_size":row["household"],
        "pantry_name":b["org_name"],
        "pii_embedded":False,
    }

@app.get("/api/requests/{rid}/workflow")
def get_request_workflow(rid:int,request:Request,include_archived:bool=False):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer"},"Your role does not have access to household workflow records.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    request_row=one("SELECT * FROM requests WHERE id=? AND org_id=?",(rid,org_id))
    if not request_row or (not include_archived and request_row.get("status")=="Archived"):
        raise HTTPException(404,"Request not found.")
    is_adm=_is_admin_user(request)
    if not is_adm:
        request_row=_redact_request_pii(request_row)
    assessments=query("SELECT * FROM request_assessments WHERE request_id=? AND org_id=? ORDER BY id DESC",(rid,org_id))
    allocations=query("SELECT a.*,i.name item_name,i.unit FROM fulfillment_allocations a JOIN inventory i ON i.id=a.item_id WHERE a.request_id=? AND a.org_id=? ORDER BY a.id DESC",(rid,org_id))
    events=query("SELECT * FROM fulfillment_events WHERE request_id=? AND org_id=? ORDER BY id DESC",(rid,org_id))
    if not is_adm:
        assessments=[{**a,"notes":""} for a in assessments]
    return {"request":request_row,"assessments":assessments,"allocations":allocations,"events":events}

@app.patch("/api/requests/{rid}")
def update_request(rid:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer"},"Your role cannot modify household records.")
    allowed={"status","urgency","follow_up","notes","name","household","need","phone","email"}
    changes={k:v for k,v in payload.items() if k in allowed}
    if not changes:raise HTTPException(400,"No permitted fields supplied.")
    if "name" in changes:
        changes["name"]=str(changes["name"] or "").strip()
        if not changes["name"]:raise HTTPException(400,"Household name cannot be empty.")
    if "household" in changes:
        try:
            hh_val=int(changes["household"])
            if hh_val<1 or hh_val>50:raise ValueError
            changes["household"]=hh_val
        except (TypeError,ValueError):
            raise HTTPException(400,"Household size must be between 1 and 50.")
    if "need" in changes:
        changes["need"]=str(changes["need"] or "").strip() or "Standard Household Bag"
    if "phone" in changes:changes["phone"]=str(changes["phone"] or "").strip()[:60]
    if "email" in changes:changes["email"]=str(changes["email"] or "").strip()[:160]
    has_status="status" in changes
    target=changes.get("status")
    if has_status and (not isinstance(target,str) or not target.strip()):
        raise HTTPException(400,"A valid request status is required.")
    actor=(getattr(request.state,"user",None) or {}).get("email","local-development")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        if not DATABASE_URL:c.execute("BEGIN IMMEDIATE")
        current=c.execute("SELECT * FROM requests WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(rid,)).fetchone()
        if not current:raise HTTPException(404,"Request not found.")
        if has_status:
            transitions={"New":{"In review","Cancelled"},"In review":{"New","Ready","Cancelled"},"Ready":{"In review","Cancelled"},"Fulfilled":set(),"Cancelled":set()}
            if target=="Fulfilled":raise HTTPException(400,"Use the fulfillment action to complete a request.")
            if target not in transitions or (target!=current["status"] and target not in transitions.get(current["status"],set())):
                raise HTTPException(409,"That request status transition is not allowed.")
            if target=="Ready":
                assessment=c.execute("SELECT result FROM request_assessments WHERE request_id=? ORDER BY id DESC LIMIT 1",(rid,)).fetchone()
                if not assessment or assessment["result"]!="Approved":
                    raise HTTPException(409,"An approved assessment is required before a request can be marked ready.")
            if target=="Cancelled" and current["status"]!="Cancelled":
                c.execute("UPDATE fulfillment_allocations SET status='Cancelled' WHERE request_id=? AND status='Reserved'",(rid,))
            c.execute("UPDATE requests SET status=?,updated_at=? WHERE id=?",(target,stamp(),rid))
            if target!=current["status"]:
                _record_fulfillment_event(c,rid,"Status changed",f"Request status changed from {current['status']} to {target}.",actor,org_id)
            changes.pop("status")
        if changes:
            changes["updated_at"]=stamp()
            statement=",".join(f"{key}=?" for key in changes)
            c.execute(f"UPDATE requests SET {statement} WHERE id=?",(*changes.values(),rid))
    updated_row=one("SELECT * FROM requests WHERE id=?",(rid,))
    return updated_row if _is_admin_user(request) else _redact_request_pii(updated_row)

@app.post("/api/requests/{rid}/assign")
def assign_request(rid:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer"},"Your role cannot assign household requests.")
    person_id=payload.get("person_id")
    if person_id not in (None,""):
        try:person_id=int(person_id)
        except (TypeError,ValueError):raise HTTPException(400,"A valid staff or volunteer record is required.")
    actor=(getattr(request.state,"user",None) or {}).get("email","local-development")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        if not DATABASE_URL:c.execute("BEGIN IMMEDIATE")
        current=c.execute("SELECT status FROM requests WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(rid,)).fetchone()
        if not current:raise HTTPException(404,"Request not found.")
        if current["status"] in ("Fulfilled","Cancelled"):raise HTTPException(409,"Closed requests cannot be assigned.")
        person=None
        if person_id is not None:
            person=c.execute("SELECT id,name,status FROM people WHERE id=?",(person_id,)).fetchone()
            if not person or person["status"]!="Active":raise HTTPException(400,"Choose an active staff member or volunteer.")
        assigned=person["name"] if person else ""
        c.execute("UPDATE requests SET assigned_to=?,updated_at=? WHERE id=?",(assigned,stamp(),rid))
        _record_fulfillment_event(c,rid,"Assignment changed",("Assigned to "+assigned) if assigned else "Assignment cleared.",actor,org_id)
    updated_row=one("SELECT * FROM requests WHERE id=?",(rid,))
    return updated_row if _is_admin_user(request) else _redact_request_pii(updated_row)

@app.post("/api/requests/{rid}/assessment")
def assess_request(rid:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff"},"Your role cannot record household assessments.")
    result=str(payload.get("result","")).strip()
    if result not in ("Approved","Follow-up required","Not eligible"):raise HTTPException(400,"Assessment result must be Approved, Follow-up required, or Not eligible.")
    notes=str(payload.get("notes","")).strip()
    if len(notes)>2000:raise HTTPException(400,"Assessment notes must be 2,000 characters or fewer.")
    next_status={"Approved":"Ready","Follow-up required":"In review","Not eligible":"Cancelled"}[result]
    actor=(getattr(request.state,"user",None) or {}).get("email","local-development")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        if not DATABASE_URL:c.execute("BEGIN IMMEDIATE")
        current=c.execute("SELECT status FROM requests WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(rid,)).fetchone()
        if not current:raise HTTPException(404,"Request not found.")
        if current["status"]!="In review":raise HTTPException(409,"Move the request into review before recording an assessment.")
        c.execute("INSERT INTO request_assessments(request_id,result,notes,assessed_by,created_at,org_id) VALUES(?,?,?,?,?,?)",
                  (rid,result,notes,actor,stamp(),org_id))
        c.execute("UPDATE requests SET status=?,updated_at=? WHERE id=?",(next_status,stamp(),rid))
        if next_status=="Cancelled":
            c.execute("UPDATE fulfillment_allocations SET status='Cancelled' WHERE request_id=? AND status='Reserved'",(rid,))
        _record_fulfillment_event(c,rid,"Assessment recorded",result+((": "+notes) if notes else ""),actor,org_id)
        if next_status!=current["status"]:
            _record_fulfillment_event(c,rid,"Status changed",f"Request status changed from {current['status']} to {next_status}.",actor,org_id)
    req_row=one("SELECT * FROM requests WHERE id=?",(rid,))
    return {"request":req_row if _is_admin_user(request) else _redact_request_pii(req_row),"assessment":one("SELECT * FROM request_assessments WHERE request_id=? ORDER BY id DESC LIMIT 1",(rid,))}

@app.post("/api/requests/{rid}/allocations")
def reserve_request_allocation(rid:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer"},"Your role cannot reserve inventory for requests.")
    try:item_id=int(payload.get("item_id"));quantity=int(payload.get("quantity"))
    except (TypeError,ValueError):raise HTTPException(400,"Choose an inventory item and a whole-number quantity.")
    if quantity<1 or quantity>100000:raise HTTPException(400,"Quantity must be between 1 and 100,000.")
    actor=(getattr(request.state,"user",None) or {}).get("email","local-development")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        if not DATABASE_URL:c.execute("BEGIN IMMEDIATE")
        request_row=c.execute("SELECT status FROM requests WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(rid,)).fetchone()
        if not request_row:raise HTTPException(404,"Request not found.")
        if request_row["status"]!="Ready":raise HTTPException(409,"Only assessed, ready requests can reserve inventory.")
        item=c.execute("SELECT id,name,quantity FROM inventory WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(item_id,)).fetchone()
        if not item:raise HTTPException(404,"Inventory item not found.")
        reserved=c.execute("SELECT COALESCE(SUM(quantity),0) AS total FROM fulfillment_allocations WHERE item_id=? AND status='Reserved'",(item_id,)).fetchone()["total"]
        available=item["quantity"]-reserved
        if quantity>available:raise HTTPException(409,f"Only {max(0,available)} units are available to reserve.")
        row=c.execute("INSERT INTO fulfillment_allocations(request_id,item_id,quantity,status,created_by,created_at,org_id) VALUES(?,?,?,'Reserved',?,?,?) RETURNING id",
                      (rid,item_id,quantity,actor,stamp(),org_id)).fetchone()
        allocation_id=row["id"]
        _record_fulfillment_event(c,rid,"Resources reserved",f"Reserved {quantity} units of {item['name']}.",actor,org_id)
    return one("SELECT a.*,i.name item_name,i.unit FROM fulfillment_allocations a JOIN inventory i ON i.id=a.item_id WHERE a.id=?",(allocation_id,))

@app.delete("/api/requests/{rid}/allocations/{allocation_id}")
def cancel_request_allocation(rid:int,allocation_id:int,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer"},"Your role cannot cancel inventory reservations.")
    actor=(getattr(request.state,"user",None) or {}).get("email","local-development")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        if not DATABASE_URL:c.execute("BEGIN IMMEDIATE")
        request_row=c.execute("SELECT status FROM requests WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(rid,)).fetchone()
        if not request_row:raise HTTPException(404,"Request not found.")
        row=c.execute("SELECT id,status FROM fulfillment_allocations WHERE id=? AND request_id=?",(allocation_id,rid)).fetchone()
        if not row:raise HTTPException(404,"Reserved resource allocation not found.")
        if row["status"]!="Reserved":raise HTTPException(409,"Only reserved allocations can be cancelled.")
        c.execute("UPDATE fulfillment_allocations SET status='Cancelled' WHERE id=? AND status='Reserved'",(allocation_id,))
        _record_fulfillment_event(c,rid,"Reservation cancelled",f"Reservation {allocation_id} was released.",actor,org_id)
    return {"ok":True}

@app.delete("/api/requests/{rid}")
def delete_request(rid:int,request:Request):
    _require_pantry_roles(request,{"director","director_admin"},"Administrator access required to archive a household record.")
    user=getattr(request.state,"user",None)
    actor=(user or {}).get("email","local-development")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    now=stamp()
    with connect() as c:
        if not DATABASE_URL:c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT id,ref,name,status FROM requests WHERE id=? AND org_id=?",(rid,org_id)).fetchone()
        if not row or row["status"]=="Archived":raise HTTPException(404,"Household record not found.")
        ref_rows=c.execute("SELECT id FROM referrals WHERE request_id=? AND org_id=?",(rid,org_id)).fetchall()
        for rr in ref_rows:
            c.execute("UPDATE provider_followup_tasks SET status='Cancelled' WHERE referral_id=? AND org_id=? AND status NOT IN ('Completed','Cancelled')",(rr["id"],org_id))
        c.execute("UPDATE referrals SET status='Cancelled',updated_at=? WHERE request_id=? AND org_id=? AND status NOT IN ('Completed','Cancelled')",(now,rid,org_id))
        c.execute("UPDATE fulfillment_allocations SET status='Cancelled' WHERE request_id=? AND org_id=? AND status='Reserved'",(rid,org_id))
        c.execute("UPDATE logistics_deliveries SET request_id=NULL WHERE request_id=? AND org_id=?",(rid,org_id))
        c.execute("UPDATE requests SET status='Archived',updated_at=? WHERE id=? AND org_id=?",(now,rid,org_id))
        _record_fulfillment_event(c,rid,"Record archived",f"Household record {row['ref']} archived via traceable void flow.",actor,org_id)
        append_audit_event(c,(user or {}).get("id"),"request.archived",f"Archived household record {row['ref']} ({row['name']}).",now,org_id)
    return {"ok":True,"deleted_id":rid,"archived":True}

def _ensure_distribution_snapshots_table(c)->bool:
    """Return True if distribution_snapshots exists/is ready; never run DDL under restricted Postgres runtime."""
    if DATABASE_URL:
        try:
            row=c.execute("SELECT to_regclass('public.distribution_snapshots') IS NOT NULL AS ready").fetchone()
            return bool(row and row["ready"])
        except Exception:
            return False
    c.execute(
        """CREATE TABLE IF NOT EXISTS distribution_snapshots(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            request_id INTEGER NOT NULL,
            household_name TEXT NOT NULL,
            household_size_at_distribution INTEGER NOT NULL,
            item_id INTEGER,
            quantity INTEGER NOT NULL DEFAULT 1,
            actor TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            voided_at TEXT DEFAULT NULL,
            voided_by TEXT DEFAULT NULL
        )"""
    )
    return True

@app.post("/api/requests/{rid}/quick-distribute")
def quick_distribute_to_household(rid:int,payload:dict,request:Request):
    """One-step food pickup for an already-registered household (no duplicate household created)."""
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer"},"Your role cannot distribute household food packages.")
    item_id=int(payload.get("item_id") or 0)
    quantity=int(payload.get("quantity") or 0)
    note=str(payload.get("note") or "").strip()[:500]
    household_size=payload.get("household_size")
    allow_repeat_today=bool(payload.get("allow_repeat_today",False))
    if item_id<1:raise HTTPException(400,"Choose a food item or package.")
    if quantity<1 or quantity>1000:raise HTTPException(400,"Enter a quantity between 1 and 1,000.")
    actor=(getattr(request.state,"user",None) or {}).get("email","local-development")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    now=stamp()
    today_prefix=now[:10]
    with connect() as c:
        if not DATABASE_URL:c.execute("BEGIN IMMEDIATE")
        has_snaps=_ensure_distribution_snapshots_table(c)
        req=c.execute("SELECT * FROM requests WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(rid,)).fetchone()
        if not req:raise HTTPException(404,"Household record not found.")
        if not allow_repeat_today and has_snaps:
            already=c.execute(
                "SELECT id,created_at,quantity FROM distribution_snapshots WHERE org_id=? AND request_id=? AND substr(created_at,1,10)=? AND voided_at IS NULL ORDER BY id DESC LIMIT 1",
                (org_id,rid,today_prefix),
            ).fetchone()
            if already:
                raise HTTPException(
                    409,
                    f"{req['name']} already received food today ({already['quantity']} unit(s)). Use '+ Give More Bags' to confirm an additional pickup.",
                )
        item=c.execute("SELECT id,name,quantity,unit FROM inventory WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(item_id,)).fetchone()
        if not item:raise HTTPException(404,"Food item not found.")
        reserved=c.execute("SELECT COALESCE(SUM(quantity),0) AS total FROM fulfillment_allocations WHERE item_id=? AND status='Reserved'",(item_id,)).fetchone()["total"]
        available=int(item["quantity"])-int(reserved)
        if quantity>available:raise HTTPException(409,f"Only {max(0,available)} {item['unit']} of {item['name']} available.")
        # Enforce server-side food-safety lot checks (blocks expired, quarantined, recalled, pending stock)
        from st_josephs_ops import consume_safe_lots_fefo
        consume_safe_lots_fefo(c,org_id,str(item["name"]),float(quantity),f"request:{req['ref']}",actor,now)
        new_qty=int(item["quantity"])-quantity
        c.execute("UPDATE inventory SET quantity=?,updated_at=? WHERE id=?",(new_qty,now,item_id))
        c.execute("INSERT INTO movements(item_id,delta,reason,note,created_at,org_id) VALUES(?,?,?,?,?,?)",
                  (item_id,-quantity,"Food distribution",f"{req['name']} ({req['ref']}){(' · '+note) if note else ''}",now,org_id))
        hh_size=int(household_size) if household_size and int(household_size)>=1 else int(req["household"] or 1)
        c.execute("UPDATE requests SET status='Fulfilled',household=?,assigned_to=COALESCE(NULLIF(assigned_to,''),?),updated_at=? WHERE id=?",
                  (hh_size,actor,now,rid))
        snap_id=None
        if has_snaps:
            snap_row=c.execute(
                "INSERT INTO distribution_snapshots(org_id,request_id,household_name,household_size_at_distribution,item_id,quantity,actor,created_at) VALUES(?,?,?,?,?,?,?,?) RETURNING id",
                (org_id,rid,req["name"],hh_size,item_id,quantity,actor,now),
            ).fetchone()
            snap_id=snap_row["id"] if snap_row else None
        event_note=f"Gave {quantity} {item['unit']} of {item['name']} (household of {hh_size})."
        if note:event_note+=f" Note: {note}"
        _record_fulfillment_event(c,rid,"Food distributed",event_note,actor,org_id)
        append_audit_event(c,(getattr(request.state,"user",None) or {}).get("id"),"request.quick_distributed",f"Distributed {quantity} {item['unit']} of {item['name']} to {req['name']}.",now,org_id)
    return {"ok":True,"snapshot_id":snap_id,"request_id":rid,"item_id":item_id,"item_name":item["name"],"quantity":quantity,"household_size_snapshot":hh_size,"remaining_quantity":new_qty}

@app.post("/api/requests/{rid}/void-distribution")
def void_last_distribution(rid:int,request:Request):
    """Undo/void the most recent distribution recorded today for a household and restore inventory."""
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer"},"Your role cannot void pantry distributions.")
    actor=(getattr(request.state,"user",None) or {}).get("email","local-development")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    now=stamp()
    today_prefix=now[:10]
    with connect() as c:
        if not DATABASE_URL:c.execute("BEGIN IMMEDIATE")
        has_snaps=_ensure_distribution_snapshots_table(c)
        req=c.execute("SELECT * FROM requests WHERE id=? AND org_id=?",(rid,org_id)).fetchone()
        if not req:raise HTTPException(404,"Household record not found.")
        if not has_snaps:
            c.execute("UPDATE requests SET status='New',updated_at=? WHERE id=?",(now,rid))
            bag_item=c.execute("SELECT id,quantity FROM inventory WHERE org_id=? AND lower(name) IN ('standard household bag','general household bag') ORDER BY id ASC LIMIT 1",(org_id,)).fetchone()
            if bag_item:
                c.execute("UPDATE inventory SET quantity=?,updated_at=? WHERE id=?",(int(bag_item["quantity"] or 0)+1,now,bag_item["id"]))
                c.execute("INSERT INTO movements(item_id,delta,reason,note,created_at,org_id) VALUES(?,?,?,?,?,?)",
                          (bag_item["id"],1,"Distribution voided",f"Undo distribution for {req['name']} ({req['ref']})",now,org_id))
            _record_fulfillment_event(c,rid,"Distribution voided",f"Voided today's distribution by {actor}.",actor,org_id)
            append_audit_event(c,(getattr(request.state,"user",None) or {}).get("id"),"request.distribution_voided",f"Voided distribution for {req['name']}.",now,org_id)
            return {"ok":True,"voided_snapshot_id":None,"request_id":rid,"restored_quantity":1}
        snap=c.execute(
            "SELECT * FROM distribution_snapshots WHERE org_id=? AND request_id=? AND substr(created_at,1,10)=? AND voided_at IS NULL ORDER BY id DESC LIMIT 1",
            (org_id,rid,today_prefix),
        ).fetchone()
        if not snap:
            raise HTTPException(404,"No active distribution from today found to undo.")
        c.execute("UPDATE distribution_snapshots SET voided_at=?,voided_by=? WHERE id=?",(now,actor,snap["id"]))
        if snap["item_id"] and int(snap["quantity"] or 0)>0:
            item=c.execute("SELECT id,name,quantity,unit FROM inventory WHERE id=? AND org_id=?",(snap["item_id"],org_id)).fetchone()
            if item:
                restored_qty=int(item["quantity"])+int(snap["quantity"])
                c.execute("UPDATE inventory SET quantity=?,updated_at=? WHERE id=?",(restored_qty,now,item["id"]))
                c.execute("INSERT INTO movements(item_id,delta,reason,note,created_at,org_id) VALUES(?,?,?,?,?,?)",
                          (item["id"],int(snap["quantity"]),"Distribution voided",f"Undo distribution for {req['name']} ({req['ref']})",now,org_id))
        remaining_today=c.execute(
            "SELECT COUNT(*) AS cnt FROM distribution_snapshots WHERE org_id=? AND request_id=? AND substr(created_at,1,10)=? AND voided_at IS NULL",
            (org_id,rid,today_prefix),
        ).fetchone()["cnt"]
        if int(remaining_today or 0)==0:
            c.execute("UPDATE requests SET status='New',updated_at=? WHERE id=?",(now,rid))
        _record_fulfillment_event(c,rid,"Distribution voided",f"Voided distribution #{snap['id']} ({snap['quantity']} unit(s)) by {actor}.",actor,org_id)
        append_audit_event(c,(getattr(request.state,"user",None) or {}).get("id"),"request.distribution_voided",f"Voided distribution #{snap['id']} for {req['name']}.",now,org_id)
    return {"ok":True,"voided_snapshot_id":snap["id"],"request_id":rid,"restored_quantity":int(snap["quantity"] or 0)}

@app.post("/api/requests/{rid}/fulfill")
def fulfill_request(rid:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer"},"Your role cannot fulfill household requests.")
    note=str(payload.get("note","")).strip()
    service_only=payload.get("service_only",False)
    if not isinstance(service_only,bool):raise HTTPException(400,"service_only must be a boolean.")
    if len(note)<3 or len(note)>2000:raise HTTPException(400,"Add a fulfillment note of 3–2,000 characters.")
    actor=(getattr(request.state,"user",None) or {}).get("email","local-development")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        if not DATABASE_URL:c.execute("BEGIN IMMEDIATE")
        request_row=c.execute("SELECT * FROM requests WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(rid,)).fetchone()
        if not request_row:raise HTTPException(404,"Request not found.")
        if request_row["status"]!="Ready":raise HTTPException(409,"Only ready requests can be fulfilled.")
        if not request_row["assigned_to"]:raise HTTPException(409,"Assign an active staff member or volunteer before completing fulfillment.")
        allocations=c.execute("SELECT id,item_id,quantity FROM fulfillment_allocations WHERE request_id=? AND status='Reserved' ORDER BY item_id,id",(rid,)).fetchall()
        if not allocations and not service_only:raise HTTPException(400,"Reserve at least one resource, or mark this as a service-only fulfillment.")
        if allocations and service_only:raise HTTPException(400,"A service-only fulfillment cannot include inventory reservations.")
        now=stamp()
        for allocation in allocations:
            item=c.execute("SELECT id,name,quantity FROM inventory WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(allocation["item_id"],)).fetchone()
            if not item or item["quantity"]<allocation["quantity"]:raise HTTPException(409,"Reserved stock is no longer available; review inventory before completing.")
            # Enforce food-safety lot checks (blocks expired/quarantined/recalled stock)
            from st_josephs_ops import consume_safe_lots_fefo
            consume_safe_lots_fefo(c,org_id,str(item["name"]),float(allocation["quantity"]),f"request:{request_row['ref']}",actor,now)
            c.execute("UPDATE fulfillment_allocations SET status='Fulfilled',fulfilled_at=? WHERE id=? AND status='Reserved'",(now,allocation["id"]))
            updated=c.execute("UPDATE inventory SET quantity=quantity-?,updated_at=? WHERE id=? AND quantity>=?",
                              (allocation["quantity"],now,allocation["item_id"],allocation["quantity"]))
            if updated.rowcount!=1:raise HTTPException(409,"Inventory changed during fulfillment; retry after reviewing stock.")
            c.execute("INSERT INTO movements(item_id,delta,reason,note,created_at,org_id) VALUES(?,?,?,?,?,?)",
                      (allocation["item_id"],-allocation["quantity"],"Request fulfillment",f"Request {request_row['ref']}: {note}",now,org_id))
        c.execute("UPDATE requests SET status='Fulfilled',updated_at=? WHERE id=?",(now,rid))
        _record_fulfillment_event(c,rid,"Fulfillment completed",("Service-only: " if service_only else "")+note,actor,org_id)
    req_row=one("SELECT * FROM requests WHERE id=?",(rid,))
    return req_row if _is_admin_user(request) else _redact_request_pii(req_row)

@app.get("/api/inventory")
def get_inventory():return query("SELECT i.*,COALESCE((SELECT SUM(a.quantity) FROM fulfillment_allocations a WHERE a.item_id=i.id AND a.status='Reserved'),0) AS reserved_quantity,CASE WHEN i.quantity-COALESCE((SELECT SUM(a.quantity) FROM fulfillment_allocations a WHERE a.item_id=i.id AND a.status='Reserved'),0)<0 THEN 0 ELSE i.quantity-COALESCE((SELECT SUM(a.quantity) FROM fulfillment_allocations a WHERE a.item_id=i.id AND a.status='Reserved'),0) END AS available_quantity FROM inventory i WHERE i.org_id=? ORDER BY i.name",(_current_org_id.get() or DEFAULT_ORG_ID,))
@app.post("/api/inventory")
def add_item(x:Item,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer","inventory_staff"},"Your role cannot add food items.")
    iid=run("INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?)",(x.name,x.category,x.quantity,x.unit,x.reorder_at,x.location,stamp(),_current_org_id.get() or DEFAULT_ORG_ID))
    if x.quantity:run("INSERT INTO movements(item_id,delta,reason,created_at,org_id) VALUES(?,?,?,?,?)",(iid,x.quantity,"Opening balance",stamp(),_current_org_id.get() or DEFAULT_ORG_ID))
    return one("SELECT * FROM inventory WHERE id=?",(iid,))
@app.patch("/api/inventory/{iid}/threshold")
def update_inventory_threshold(iid:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer","inventory_staff"},"Your role cannot update low-stock minimum limits.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    try:
        reorder_at=max(0,min(100000,int(payload.get("reorder_at",0))))
    except Exception:
        raise HTTPException(400,"Minimum stock limit must be a whole number.")
    now=stamp()
    with connect() as c:
        row=c.execute("SELECT id FROM inventory WHERE id=? AND org_id=?",(iid,org_id)).fetchone()
        if not row:raise HTTPException(404,"Inventory item not found.")
        c.execute("UPDATE inventory SET reorder_at=?, updated_at=? WHERE id=? AND org_id=?",(reorder_at,now,iid,org_id))
        updated=dict(c.execute("SELECT * FROM inventory WHERE id=? AND org_id=?",(iid,org_id)).fetchone())
    return updated

@app.post("/api/inventory/{iid}/movement")
def post_movement(iid:int,x:Movement,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","distribution_volunteer","inventory_staff"},"Your role cannot adjust stock quantities.")
    return movement(iid, x, getattr(request.state, "movement_retry", None))

def movement(iid:int,x:Movement,retry=None):
    if x.delta==0:raise HTTPException(400,"Stock movement must be non-zero.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        if not DATABASE_URL: c.execute("BEGIN IMMEDIATE")
        lock_sql="SELECT name,quantity FROM inventory WHERE id=? AND org_id=?"+(" FOR UPDATE" if DATABASE_URL else "")
        item=c.execute(lock_sql,(iid,org_id)).fetchone()
        if not item:raise HTTPException(404,"Inventory item not found.")
        if retry:
            from connectivity_resilience import reserve_request, replay_response, save_result
            outcome, record = reserve_request(c, *retry)
            if outcome != "proceed":
                return replay_response(outcome, record, retry[3])
        reserved=c.execute("SELECT COALESCE(SUM(quantity),0) AS total FROM fulfillment_allocations WHERE item_id=? AND org_id=? AND status='Reserved'",(iid,org_id)).fetchone()["total"]
        if item["quantity"]+x.delta<reserved:raise HTTPException(409,"Movement would consume stock already reserved for an open request.")
        if x.delta < 0:
            from st_josephs_ops import consume_safe_lots_fefo
            consume_safe_lots_fefo(c,org_id,str(item["name"]),float(abs(x.delta)),x.reason or "inventory_movement","system",stamp())
        c.execute("UPDATE inventory SET quantity=quantity+?,updated_at=? WHERE id=? AND org_id=?",(x.delta,stamp(),iid,org_id))
        c.execute("INSERT INTO movements(item_id,delta,reason,note,created_at,org_id) VALUES(?,?,?,?,?,?)",(iid,x.delta,x.reason,x.note,stamp(),org_id))
        updated = dict(c.execute("SELECT * FROM inventory WHERE id=? AND org_id=?", (iid, org_id)).fetchone())
        if retry:
            response = JSONResponse(updated, headers={"X-Idempotency-Key": retry[3], "X-Idempotency-Replayed": "false", "X-Action-State": "saved"})
            save_result(c, *retry[:4], 200, response.body.decode(), "application/json")
            return response
        return updated
@app.get("/api/inventory/{iid}/movements")
def movements(iid:int):
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    return query("SELECT * FROM movements WHERE item_id=? AND org_id=? ORDER BY id DESC",(iid,org_id))
@app.get("/api/people")
def get_people(request:Request,include_inactive:bool=False):
    _require_pantry_roles(request,{"director","director_admin","volunteer_coordinator","intake_staff"},"Your role does not have access to the volunteer directory.")
    if include_inactive:
        return query("SELECT * FROM people WHERE org_id=? ORDER BY name",(_current_org_id.get() or DEFAULT_ORG_ID,))
    return query("SELECT * FROM people WHERE org_id=? AND COALESCE(status,'Active')!='Inactive' ORDER BY name",(_current_org_id.get() or DEFAULT_ORG_ID,))
@app.post("/api/people")
def add_person(x:Person,request:Request):
    _require_pantry_roles(request,{"director","director_admin","volunteer_coordinator"},"Only volunteer coordinators or admins can add volunteers.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        row=c.execute(
            "INSERT INTO people(name,role,email,phone,availability,skills,org_id) VALUES(?,?,?,?,?,?,?) RETURNING id",
            (x.name,x.role,x.email,x.phone,x.availability,x.skills,org_id),
        ).fetchone()
        pid=row["id"] if row else None
    return one("SELECT * FROM people WHERE id=?",(pid,)) if pid else {"ok":True,"name":x.name,"role":x.role}
@app.patch("/api/people/{person_id}")
def update_person(person_id:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","volunteer_coordinator"},"Only volunteer coordinators or admins can update volunteers.")
    allowed={"name","role","email","phone","availability","skills","status"}
    changes={k:v for k,v in payload.items() if k in allowed}
    if not changes:
        raise HTTPException(400,"No permitted fields supplied.")
    if "name" in changes:
        changes["name"]=str(changes["name"] or "").strip()
        if not changes["name"]:
            raise HTTPException(400,"Volunteer name cannot be empty.")
    if "status" in changes and changes["status"] not in ("Active","Inactive"):
        raise HTTPException(400,"Status must be Active or Inactive.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        existing=c.execute("SELECT id FROM people WHERE id=? AND org_id=?",(person_id,org_id)).fetchone()
        if not existing:
            raise HTTPException(404,"Volunteer not found.")
        stmt=",".join(f"{k}=?" for k in changes)
        c.execute(f"UPDATE people SET {stmt} WHERE id=? AND org_id=?",(*changes.values(),person_id,org_id))
    return one("SELECT * FROM people WHERE id=?",(person_id,))

@app.delete("/api/people/{person_id}")
def delete_person(person_id:int,request:Request):
    user=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not user or user.get("role")!="admin"):
        raise HTTPException(403,"Administrator access required to remove a volunteer.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    now=stamp()
    with connect() as c:
        existing=c.execute("SELECT id,name,status FROM people WHERE id=? AND org_id=?",(person_id,org_id)).fetchone()
        if not existing or existing["status"]=="Inactive":
            raise HTTPException(404,"Volunteer not found.")
        c.execute("UPDATE volunteer_shift_assignments SET status='Cancelled' WHERE person_id=? AND org_id=? AND status NOT IN ('Cancelled','Completed')",(person_id,org_id))
        c.execute("UPDATE shifts SET person_id=NULL WHERE person_id=? AND org_id=?",(person_id,org_id))
        c.execute("UPDATE people SET status='Inactive' WHERE id=? AND org_id=?",(person_id,org_id))
        append_audit_event(c,(user or {}).get("id"),"person.deactivated",f"Deactivated volunteer {existing['name']} (id={person_id}).",now,org_id)
    return {"deleted":True,"archived":True,"id":person_id,"name":existing["name"]}
@app.get("/api/shifts")
def get_shifts():
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    rows=query("""SELECT s.*,p.name person_name,
        (SELECT COUNT(*) FROM volunteer_shift_assignments a WHERE a.shift_id=s.id AND a.status NOT IN ('Cancelled','No-show'))+
        CASE WHEN s.person_id IS NOT NULL THEN 1 ELSE 0 END AS assigned_count
        FROM shifts s LEFT JOIN people p ON p.id=s.person_id WHERE s.org_id=? ORDER BY shift_date,start_time""",(org_id,))
    asgns=query("""SELECT a.id,a.shift_id,a.person_id,a.status,a.check_in_at,a.check_out_at,p.name person_name
        FROM volunteer_shift_assignments a JOIN people p ON p.id=a.person_id
        WHERE a.org_id=? AND a.status NOT IN ('Cancelled') ORDER BY a.created_at,a.id""",(org_id,))
    by_shift={}
    for a in asgns:
        by_shift.setdefault(a["shift_id"],[]).append(a)
    for r in rows:
        r["assignments"]=by_shift.get(r["id"],[])
    return rows
@app.post("/api/shifts")
def add_shift(x:Shift,request:Request):
    _require_pantry_roles(request,{"director","director_admin","volunteer_coordinator"},"Only volunteer coordinators or admins can create shifts.")
    try:
        date.fromisoformat(x.shift_date); a=datetime.strptime(x.start_time,"%H:%M"); b=datetime.strptime(x.end_time,"%H:%M")
    except ValueError:raise HTTPException(400,"Use YYYY-MM-DD and HH:MM time values.")
    if b<=a:raise HTTPException(400,"Shift end must follow shift start.")
    if x.person_id and not one("SELECT id FROM people WHERE id=?",(x.person_id,)):raise HTTPException(404,"Person not found.")
    if x.person_id and one("SELECT id FROM shifts WHERE person_id=? AND shift_date=? AND start_time<? AND end_time>? AND status='Scheduled'",(x.person_id,x.shift_date,x.end_time,x.start_time)):raise HTTPException(409,"This team member already has an overlapping shift.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        row=c.execute(
            "INSERT INTO shifts(person_id,title,shift_date,start_time,end_time,location,capacity,required_skills,org_id) VALUES(?,?,?,?,?,?,?,?,?) RETURNING id",
            (x.person_id,x.title,x.shift_date,x.start_time,x.end_time,x.location,x.capacity,x.required_skills,org_id),
        ).fetchone()
        sid=row["id"] if row else None
    return one("SELECT * FROM shifts WHERE id=?",(sid,)) if sid else {"ok":True,"title":x.title}

@app.get("/api/shifts/{shift_id}/assignments")
def get_shift_assignments(shift_id:int):
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    shift=one("SELECT id FROM shifts WHERE id=? AND org_id=?",(shift_id,org_id))
    if not shift:raise HTTPException(404,"Shift not found.")
    return query("""SELECT a.*,p.name person_name,p.role person_role,p.skills
        FROM volunteer_shift_assignments a JOIN people p ON p.id=a.person_id
        WHERE a.shift_id=? AND a.org_id=? ORDER BY a.created_at,a.id""",(shift_id,org_id))

@app.post("/api/shifts/{shift_id}/assignments")
def assign_volunteer(shift_id:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","volunteer_coordinator","intake_staff"},"Only volunteer coordinators or admins can assign shifts.")
    try:person_id=int(payload.get("person_id"))
    except (TypeError,ValueError):raise HTTPException(422,"Select a team member.")
    actor=(getattr(request.state,"user",None) or {}).get("email","local-development")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    with connect() as c:
        if DATABASE_URL:
            shift=c.execute("SELECT * FROM shifts WHERE id=? FOR UPDATE",(shift_id,)).fetchone()
        else:
            shift=c.execute("SELECT * FROM shifts WHERE id=?",(shift_id,)).fetchone()
            if shift:c.execute("UPDATE shifts SET capacity=capacity WHERE id=?",(shift_id,))
        if not shift:raise HTTPException(404,"Shift not found.")
        if shift["status"]!="Scheduled":raise HTTPException(409,"Only scheduled shifts can accept assignments.")
        person=c.execute("SELECT id,name,status FROM people WHERE id=?",(person_id,)).fetchone()
        if not person or person["status"]!="Active":raise HTTPException(404,"Active team member not found.")
        if shift["person_id"]==person_id:raise HTTPException(409,"This person is already assigned to the shift.")
        if c.execute("SELECT id FROM volunteer_shift_assignments WHERE shift_id=? AND person_id=?",(shift_id,person_id)).fetchone():
            raise HTTPException(409,"This person already has an assignment for the shift.")
        assigned=c.execute("SELECT COUNT(*) AS total FROM volunteer_shift_assignments WHERE shift_id=? AND status NOT IN ('Cancelled','No-show')",(shift_id,)).fetchone()["total"]+(1 if shift["person_id"] else 0)
        if assigned>=shift["capacity"]:raise HTTPException(409,"This shift has reached its volunteer capacity.")
        overlap=c.execute("""SELECT a.id FROM volunteer_shift_assignments a JOIN shifts s ON s.id=a.shift_id
            WHERE a.person_id=? AND a.status NOT IN ('Cancelled','No-show') AND s.status='Scheduled'
            AND s.shift_date=? AND s.start_time<? AND s.end_time>? LIMIT 1""",
            (person_id,shift["shift_date"],shift["end_time"],shift["start_time"])).fetchone()
        legacy_overlap=c.execute("""SELECT id FROM shifts WHERE person_id=? AND id<>? AND status='Scheduled'
            AND shift_date=? AND start_time<? AND end_time>? LIMIT 1""",
            (person_id,shift_id,shift["shift_date"],shift["end_time"],shift["start_time"])).fetchone()
        if overlap or legacy_overlap:raise HTTPException(409,"This team member already has an overlapping shift.")
        aid=c.execute("""INSERT INTO volunteer_shift_assignments(shift_id,person_id,status,created_by,created_at,org_id)
            VALUES(?,?,'Assigned',?,?,?) RETURNING id""",(shift_id,person_id,actor,stamp(),org_id)).fetchone()["id"]
    return one("SELECT * FROM volunteer_shift_assignments WHERE id=?",(aid,))


@app.patch("/api/shift-assignments/{assignment_id}")
def update_shift_assignment(assignment_id:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","volunteer_coordinator","intake_staff"},"Only volunteer coordinators or admins can update shift assignments.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    assignment=one("SELECT * FROM volunteer_shift_assignments WHERE id=? AND org_id=?",(assignment_id,org_id))
    if not assignment:raise HTTPException(404,"Assignment not found.")
    target=payload.get("status")
    transitions={"Assigned":("Confirmed","Checked in","No-show","Cancelled"),"Confirmed":("Checked in","No-show","Cancelled"),"Checked in":("Completed","Cancelled"),"Completed":(),"No-show":(),"Cancelled":()}
    if target not in transitions.get(assignment["status"],()):
        raise HTTPException(409,"This volunteer assignment transition is not permitted.")
    note=str(payload.get("notes","")).strip()
    check_in=stamp() if target=="Checked in" else assignment["check_in_at"]
    check_out=stamp() if target=="Completed" else assignment["check_out_at"]
    run("UPDATE volunteer_shift_assignments SET status=?,check_in_at=?,check_out_at=?,notes=? WHERE id=?",
        (target,check_in,check_out,note,assignment_id))
    return one("SELECT * FROM volunteer_shift_assignments WHERE id=?",(assignment_id,))

@app.patch("/api/shifts/{shift_id}")
def update_shift(shift_id:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","volunteer_coordinator","intake_staff"},"Only volunteer coordinators or admins can edit shifts.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    shift=one("SELECT * FROM shifts WHERE id=? AND org_id=?",(shift_id,org_id))
    if not shift:raise HTTPException(404,"Shift not found.")
    if "status" in payload:
        target=payload.get("status")
        if target!="Cancelled" or shift["status"]!="Scheduled":raise HTTPException(400,"Only scheduled shifts can be cancelled.")
        run("UPDATE shifts SET status='Cancelled' WHERE id=? AND org_id=?",(shift_id,org_id))
        return one("SELECT * FROM shifts WHERE id=?",(shift_id,))
    if shift["status"]!="Scheduled":raise HTTPException(409,"Only scheduled shifts can be edited.")
    title=str(payload.get("title",shift["title"]) or "").strip()
    if not title or len(title)>160:raise HTTPException(400,"Shift name is required (maximum 160 characters).")
    shift_date=str(payload.get("shift_date",shift["shift_date"]) or "").strip()
    start_time=str(payload.get("start_time",shift["start_time"]) or "").strip()
    end_time=str(payload.get("end_time",shift["end_time"]) or "").strip()
    location=str(payload.get("location",shift.get("location") or "Main pantry") or "Main pantry").strip()[:160]
    try:
        date.fromisoformat(shift_date)
        a=datetime.strptime(start_time,"%H:%M")
        b=datetime.strptime(end_time,"%H:%M")
    except ValueError:
        raise HTTPException(400,"Use YYYY-MM-DD and HH:MM time values.")
    if b<=a:raise HTTPException(400,"Shift end must follow shift start.")
    try:
        capacity=int(payload.get("capacity",shift["capacity"]))
    except (TypeError,ValueError):
        raise HTTPException(400,"Volunteers needed must be a whole number between 1 and 100.")
    if capacity<1 or capacity>100:raise HTTPException(400,"Volunteers needed must be between 1 and 100.")
    active_cnt_row=one("""SELECT (SELECT COUNT(*) FROM volunteer_shift_assignments a WHERE a.shift_id=? AND a.status NOT IN ('Cancelled','No-show'))+
        CASE WHEN ? IS NOT NULL THEN 1 ELSE 0 END AS total""",(shift_id,shift.get("person_id")))
    active_cnt=int((active_cnt_row or {}).get("total") or 0)
    if capacity<active_cnt:
        raise HTTPException(409,f"Cannot set volunteers needed below the {active_cnt} volunteer(s) already assigned.")
    run("UPDATE shifts SET title=?,shift_date=?,start_time=?,end_time=?,capacity=?,location=? WHERE id=? AND org_id=?",
        (title,shift_date,start_time,end_time,capacity,location,shift_id,org_id))
    return one("SELECT * FROM shifts WHERE id=?",(shift_id,))

@app.get("/api/donors")
def get_donors(request:Request):
    _require_pantry_roles(request,{"director","director_admin","finance_staff","intake_staff"},"Your role does not have access to donor records.")
    return query("""SELECT d.*,d.amount+COALESCE(SUM(g.amount),0) AS lifetime_amount,
        COUNT(g.id) AS donation_count FROM donors d LEFT JOIN donations g
        ON g.donor_id=d.id AND g.org_id=d.org_id
        WHERE d.org_id=?
        GROUP BY d.id ORDER BY d.last_gift DESC""",(_current_org_id.get() or DEFAULT_ORG_ID,))
@app.post("/api/donors")
def add_donor(payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","finance_staff","intake_staff"},"Your role cannot create donor records.")
    keys=("name","donor_type","email","phone","contribution","amount","last_gift","notes")
    name=str(payload.get("name","")).strip()
    if not name or len(name)>160:raise HTTPException(400,"Donor name is required (maximum 160 characters).")
    vals=[name]+[payload.get(k,"" if k!="amount" else 0) for k in keys[1:]]
    did=run("INSERT INTO donors(name,donor_type,email,phone,contribution,amount,last_gift,notes,org_id) VALUES(?,?,?,?,?,?,?,?,?)",(*vals,_current_org_id.get() or DEFAULT_ORG_ID))
    return one("SELECT * FROM donors WHERE id=?",(did,))

@app.get("/api/donors/{donor_id}/donations")
def get_donor_donations(donor_id:int,request:Request):
    _require_pantry_roles(request,{"director","director_admin","finance_staff","intake_staff"},"Your role does not have access to donation records.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    donor=one("SELECT id FROM donors WHERE id=? AND org_id=?",(donor_id,org_id))
    if not donor:raise HTTPException(404,"Donor not found.")
    return query("SELECT * FROM donations WHERE donor_id=? AND org_id=? ORDER BY received_at DESC,id DESC",(donor_id,org_id))

@app.post("/api/donors/{donor_id}/donations")
def record_donation(donor_id:int,payload:Donation,request:Request):
    _require_pantry_roles(request,{"director","director_admin","finance_staff","intake_staff"},"Your role cannot record donations.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    donor=one("SELECT id FROM donors WHERE id=? AND org_id=?",(donor_id,org_id))
    if not donor:raise HTTPException(404,"Donor not found.")
    kind=payload.donation_type
    if kind not in ("Monetary","In-kind"):raise HTTPException(422,"Select Monetary or In-kind.")
    method=payload.payment_method.strip()
    if kind=="In-kind":method="In-kind"
    if kind=="Monetary" and payload.amount<=0:raise HTTPException(422,"Monetary donations must have an amount greater than zero.")
    if kind=="In-kind" and not payload.in_kind_description.strip():raise HTTPException(422,"Describe the in-kind contribution.")
    if kind=="In-kind" and payload.amount<0:raise HTTPException(422,"Estimated value cannot be negative.")
    if method not in ("Cash","Check","Card","Bank transfer","Online","Other","In-kind"):raise HTTPException(422,"Select a valid payment method.")
    try:received=date.fromisoformat(payload.received_at).isoformat()
    except (TypeError,ValueError):raise HTTPException(422,"Received date must use YYYY-MM-DD.")
    currency=payload.currency.upper()
    if not re.fullmatch(r"[A-Z]{3}",currency):raise HTTPException(422,"Currency must be a three-letter code.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    receipt="DON-"+secrets.token_hex(4).upper()
    created=stamp()
    actor=(getattr(request.state,"user",None) or {}).get("email","local-development")
    with connect() as c:
        row=c.execute("""INSERT INTO donations(donor_id,receipt_ref,donation_type,amount,currency,payment_method,received_at,
            restricted_purpose,in_kind_description,acknowledgement_status,notes,created_by,created_at,org_id)
            VALUES(?,?,?,?,?,?,?,?,?,'Pending',?,?,?,?) RETURNING id""",
            (donor_id,receipt,kind,payload.amount,currency,method,received,payload.restricted_purpose.strip(),
             payload.in_kind_description.strip(),payload.notes.strip(),actor,created,org_id)).fetchone()
        did=int(row["id"])
        c.execute("UPDATE donors SET last_gift=? WHERE id=? AND org_id=?",(received,donor_id,org_id))
    return one("SELECT * FROM donations WHERE id=?",(did,))

@app.patch("/api/donations/{donation_id}/acknowledgement")
def update_donation_acknowledgement(donation_id:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin","finance_staff","intake_staff"},"Your role cannot update donation acknowledgements.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    status=payload.get("status")
    if status not in ("Acknowledged","Not requested"):raise HTTPException(400,"Choose Acknowledged or Not requested.")
    note=str(payload.get("note","")).strip()
    if status=="Acknowledged" and len(note)<3:raise HTTPException(400,"Record how the acknowledgement was sent or delivered.")
    donation=one("SELECT id FROM donations WHERE id=? AND org_id=?",(donation_id,org_id))
    if not donation:raise HTTPException(404,"Donation not found.")
    acknowledged=stamp() if status=="Acknowledged" else None
    run("UPDATE donations SET acknowledgement_status=?,acknowledgement_note=?,acknowledged_at=? WHERE id=? AND org_id=?",
        (status,note,acknowledged,donation_id,org_id))
    return one("SELECT * FROM donations WHERE id=?",(donation_id,))
@app.get("/api/reports/grant-pack")
def get_regional_grant_pack(request:Request,template:str="intl_ngo",start_date:str="",end_date:str=""):
    """Deterministic, zero-PII regional grant compliance report scoped strictly to the active pantry."""
    if _request_pantry_role(request)=="delivery_volunteer":
        raise HTTPException(403,"Delivery drivers do not have access to grant reports.")
    tpl=str(template or "intl_ngo").strip().lower()
    templates={
        "us_tefap":{"name":"US TEFAP / Feeding America Compliance Pack","region":"United States"},
        "ca_foodbanks":{"name":"Food Banks Canada HungerCount Pack","region":"Canada"},
        "uk_trussell":{"name":"UK Trussell Trust Impact Pack","region":"United Kingdom"},
        "intl_ngo":{"name":"International NGO / Humanitarian Impact Pack","region":"Global"},
    }
    if tpl not in templates:
        raise HTTPException(400,"Unsupported grant template.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    b=_org_branding(org_id)
    try:
        rows=query("SELECT id,name,household,children_count,adults_count,seniors_count,dietary_flags,status FROM requests WHERE org_id=?",(org_id,))
    except Exception:
        rows=query("SELECT id,name,household,status FROM requests WHERE org_id=?",(org_id,))
    from st_josephs_ops import ensure_st_josephs_tables, service_report_totals

    ensure_st_josephs_tables()
    with connect() as c:
        service_sizes, _, _, units_distributed = service_report_totals(c, org_id, start_date, end_date)
    served_ids = {int(key.split(":")[1]) for key in service_sizes if key.startswith("req:")}
    served_sj_ids = {int(key.split(":")[1]) for key in service_sizes if key.startswith("sj:")}
    served_rows = [row for row in rows if int(row["id"]) in served_ids]
    total_hh = fulfilled_hh = len(service_sizes)
    total_ind = sum(service_sizes.values())
    children=sum(int(r.get("children_count") or 0) for r in served_rows)
    adults=sum(int(r.get("adults_count") or 0) for r in served_rows)
    seniors=sum(int(r.get("seniors_count") or 0) for r in served_rows)
    # Include sj_households demographic fallback & county/ZIP geographic breakdown for TEFAP / Feeding America
    by_county:dict[str,int]={}
    by_zip:dict[str,int]={}
    if served_sj_ids:
        with connect() as c:
            sj_hh_rows=c.execute("SELECT id,household_size,county,zip_code FROM sj_households WHERE org_id=?",(org_id,)).fetchall()
        for sh in sj_hh_rows:
            if int(sh["id"]) in served_sj_ids:
                cnty=str(sh["county"] or "Unspecified").strip() or "Unspecified"
                zp=str(sh["zip_code"] or "Unspecified").strip() or "Unspecified"
                by_county[cnty]=by_county.get(cnty,0)+1
                by_zip[zp]=by_zip.get(zp,0)+1
    unclassified_ind=max(0,total_ind-(children+adults+seniors))
    if unclassified_ind>0:
        adults+=unclassified_ind
    # Feeding America standard conversion: ~15 lbs per standard household food bag / 1.2 lbs per meal
    estimated_pounds=round(float(units_distributed)*15.0,1)
    meal_equivalents=round(estimated_pounds/1.2)
    diet_counts={}
    for r in served_rows:
        try:
            flags=json.loads(r.get("dietary_flags") or "[]")
            for f in flags:
                diet_counts[f]=diet_counts.get(f,0)+1
        except Exception:
            pass
    return {
        "template":tpl,
        "template_name":templates[tpl]["name"],
        "template_region":templates[tpl]["region"],
        "pantry_name":b["org_name"],
        "city_region":b["city_region"],
        "currency_code":b["currency_code"],
        "unit_system":b["unit_system"],
        "pii_included":False,
        "partner_certified":False,
        "generated_at":stamp(),
        "metrics":{
            "unique_households":total_hh,
            "fulfilled_households":fulfilled_hh,
            "total_individuals":total_ind,
            "children_served":children,
            "adults_served":adults,
            "seniors_served":seniors,
            "units_distributed":units_distributed,
            "estimated_pounds_distributed":estimated_pounds,
            "meal_equivalents":meal_equivalents,
            "dietary_accommodations":diet_counts,
            "households_by_county":by_county,
            "households_by_zip":by_zip,
        },
    }

@app.get("/api/reports/grant-pack.csv")
def export_regional_grant_pack_csv(request:Request,template:str="us_tefap",start_date:str="",end_date:str=""):
    """Download zero-PII Feeding America / TEFAP / regional grant compliance summary as CSV."""
    pack=get_regional_grant_pack(request=request,template=template,start_date=start_date,end_date=end_date)
    met=pack["metrics"]
    buf=io.StringIO()
    w=csv.writer(buf)
    w.writerow(["Pantry","Template","Generated At","Start Date","End Date","Metric","Value"])
    for label,val in [
        ("Unique Households Served",met["unique_households"]),
        ("Total Individuals Served",met["total_individuals"]),
        ("Children Served",met["children_served"]),
        ("Adults Served",met["adults_served"]),
        ("Seniors Served",met["seniors_served"]),
        ("Food Bags / Units Distributed",met["units_distributed"]),
        ("Estimated Pounds Distributed (lbs)",met["estimated_pounds_distributed"]),
        ("Feeding America Meal Equivalents",met["meal_equivalents"]),
    ]:
        w.writerow([pack["pantry_name"],pack["template_name"],pack["generated_at"],start_date or "All-time",end_date or "Today",label,val])
    for cnty,cnt in sorted(met.get("households_by_county",{}).items()):
        w.writerow([pack["pantry_name"],pack["template_name"],pack["generated_at"],start_date or "All-time",end_date or "Today",f"County: {cnty}",cnt])
    for zp,cnt in sorted(met.get("households_by_zip",{}).items()):
        w.writerow([pack["pantry_name"],pack["template_name"],pack["generated_at"],start_date or "All-time",end_date or "Today",f"ZIP: {zp}",cnt])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition":f'attachment; filename="harborlight-{pack["template"]}-report.csv"'},
    )

@app.patch("/api/platform/pantries/{org_id}/status")
def platform_set_pantry_status(org_id:int,payload:dict,request:Request):
    u=getattr(request.state,"user",None)
    allowed={e.strip().lower() for e in os.getenv("SUPER_ADMIN_EMAILS","").split(",") if e.strip()}
    caller_email=str((u or {}).get("email","") or "").strip().lower()
    if not AUTH_DISABLED and (not u or u["role"]!="admin" or (allowed and caller_email not in allowed)):
        raise HTTPException(403,"Platform super-admin access required.")
    suspended=bool(payload.get("suspended",False))
    lookup_token=_auth_lookup.set(True)
    try:
        target=one("SELECT id,name FROM organizations WHERE id=?",(org_id,))
        if not target:raise HTTPException(404,"Pantry not found.")
        run("UPDATE organizations SET suspended=? WHERE id=?",(int(suspended),org_id))
    finally:
        _auth_lookup.reset(lookup_token)
    return {"ok":True,"org_id":org_id,"name":target["name"],"suspended":suspended}

@app.get("/api/platform/overview")
def platform_super_admin_overview(request:Request):
    """Zero-PII platform health overview for the Harborlight platform owner across all onboarded pantries."""
    u=getattr(request.state,"user",None)
    allowed={e.strip().lower() for e in os.getenv("SUPER_ADMIN_EMAILS","").split(",") if e.strip()}
    caller_email=str((u or {}).get("email","") or "").strip().lower()
    if not AUTH_DISABLED and (not u or u["role"]!="admin" or (allowed and caller_email not in allowed)):
        raise HTTPException(403,"Platform super-admin access required.")
    lookup_token=_auth_lookup.set(True)
    try:
        try:
            orgs=query("SELECT id,name,slug,city_region,country_code,currency_code,default_language,created_at FROM organizations ORDER BY id DESC")
        except Exception:
            orgs=query("SELECT id,name,slug,created_at FROM organizations ORDER BY id DESC")
        summaries=[]
        for o in orgs:
            uc=one("SELECT COUNT(*) AS c FROM users WHERE org_id=?",(o["id"],))["c"]
            summaries.append({
                "org_id":o["id"],
                "name":o["name"],
                "slug":o["slug"],
                "city_region":o.get("city_region") or "",
                "country_code":o.get("country_code") or "US",
                "currency_code":o.get("currency_code") or "USD",
                "default_language":o.get("default_language") or "en",
                "user_count":int(uc),
                "created_at":o.get("created_at") or "",
            })
        return {"total_pantries":len(summaries),"pii_exposed":False,"pantries":summaries}
    finally:
        _auth_lookup.reset(lookup_token)

def _compute_report_data()->dict:
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    status=query("SELECT status,count(*) count FROM requests WHERE org_id=? AND COALESCE(status,'')!='Archived' GROUP BY status",(org_id,))
    needs=query("SELECT need,count(*) count FROM requests WHERE org_id=? AND COALESCE(status,'')!='Archived' GROUP BY need ORDER BY count DESC",(org_id,))
    inv=query("SELECT name,quantity,unit,reorder_at FROM inventory WHERE org_id=? ORDER BY quantity",(org_id,))
    total=sum(x["count"] for x in status); done=sum(x["count"] for x in status if x["status"]=="Fulfilled")
    since=(date.today()-timedelta(days=6)).isoformat()
    movements=query("SELECT m.delta,m.reason,m.created_at,i.name item_name,i.unit FROM movements m JOIN inventory i ON i.id=m.item_id WHERE m.org_id=? AND substr(m.created_at,1,10)>=? ORDER BY m.id DESC",(org_id,since))
    # Exclude recalled/expired/write-off/damaged/quarantined adjustments from distributed count; net out returned bags
    _non_dist=("recall","expir","write-off","writeoff","damag","quarantin","spoil","discard","scrap")
    _return_kw=("return","void","revers","undeliver")
    distributed=0
    for x in movements:
        r_low=str(x.get("reason") or "").lower()
        if x["delta"]<0 and not any(k in r_low for k in _non_dist):
            distributed+=abs(x["delta"])
        elif x["delta"]>0 and any(k in r_low for k in _return_kw):
            distributed=max(0,distributed-x["delta"])
    received=sum(x["delta"] for x in movements if x["delta"]>0 and not any(k in str(x.get("reason") or "").lower() for k in _return_kw))
    # Canonical unique households served (exact parity with service_report_totals)
    canonical_unique_hh=done
    try:
        from st_josephs_ops import ensure_st_josephs_tables, service_report_totals
        ensure_st_josephs_tables()
        with connect() as c:
            svc_sizes, _, _, _ = service_report_totals(c, org_id)
        canonical_unique_hh=len(svc_sizes)
    except Exception:
        pass
    urgent=query("SELECT id,ref,need,urgency,status,created_at FROM requests WHERE org_id=? AND urgency='Urgent' AND status NOT IN ('Fulfilled','Archived') ORDER BY created_at",(org_id,))
    return {"generated_at":stamp(),"period_start":since,"pii_included":False,"status":status,"needs":needs,"inventory":inv,"total_requests":total,"fulfilled":done,"unique_households_served":canonical_unique_hh,"outstanding":total-done,"fulfillment_rate":round(done/max(1,total)*100,1),"resources_distributed_7d":distributed,"resources_received_7d":received,"urgent_open_requests":len(urgent),"urgent_requests":urgent,"movements_7d":movements}

@app.get("/api/report")
def report(request:Request):
    _require_pantry_roles(request,{"director","director_admin","finance_staff","partner_auditor","intake_staff"},"Your role does not have access to operational reports.")
    return _compute_report_data()
_GEMINI_MODEL_RE=re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

def _validate_gemini_model(model:str)->str|None:
    candidate=(model or "").strip()
    if not candidate or not _GEMINI_MODEL_RE.fullmatch(candidate):
        return None
    if ".." in candidate:
        return None
    return candidate

def _gemini_config():
    mode=os.environ.get("AI_MODE","local").strip().lower()
    key=os.environ.get("GEMINI_API_KEY","").strip()
    model=os.environ.get("GEMINI_MODEL","gemini-2.5-flash").strip() or "gemini-2.5-flash"
    return (mode=="gemini" and bool(key)),key,model

def _call_gemini(prompt:str)->tuple[str|None,str]:
    enabled,key,model=_gemini_config()
    if not enabled:return None,model
    safe_model=_validate_gemini_model(model)
    if not safe_model:return None,model
    url=f"https://generativelanguage.googleapis.com/v1beta/models/{quote(safe_model,safe='')}:generateContent"
    payload={"contents":[{"parts":[{"text":prompt}]}],"generationConfig":{"temperature":0.2,"maxOutputTokens":512}}
    try:
        resp=httpx.post(url,json=payload,headers={"Content-Type":"application/json","x-goog-api-key":key},timeout=12.0)
        if not resp.is_success:
            return None,model
        data=resp.json()
        if not isinstance(data,dict):
            return None,model
        candidates=data.get("candidates")
        if not isinstance(candidates,list) or not candidates:
            return None,model
        first=candidates[0] if isinstance(candidates[0],dict) else {}
        content=first.get("content") if isinstance(first.get("content"),dict) else {}
        parts=content.get("parts") if isinstance(content.get("parts"),list) else []
        text="".join(str(p.get("text","")) for p in parts if isinstance(p,dict)).strip()
        return (text or None),model
    except (httpx.HTTPError,ValueError,TypeError,KeyError):
        return None,model

def _aggregate_ai_context(d:dict)->dict:
    low=[x["name"] for x in d["inventory"] if x["quantity"]<=x["reorder_at"]]
    shifts=query("SELECT COUNT(*) c FROM shifts WHERE shift_date>=?",(date.today().isoformat(),))
    upcoming_shifts=int(shifts[0]["c"]) if shifts else 0
    return {
        "period_start":d["period_start"],
        "total_requests":d["total_requests"],
        "fulfilled":d["fulfilled"],
        "outstanding":d["outstanding"],
        "fulfillment_rate_pct":d["fulfillment_rate"],
        "urgent_open_requests":d["urgent_open_requests"],
        "resources_distributed_7d":d["resources_distributed_7d"],
        "resources_received_7d":d["resources_received_7d"],
        "low_stock_items":low[:12],
        "upcoming_shifts":upcoming_shifts,
        "needs_breakdown":d["needs"][:10],
    }

@app.post("/api/assistant")
def staff_assistant(payload:dict):
    from ai_operations import AI_ADVISORY_LABEL, detect_and_sanitize_injection, minimize_pii_for_provider
    question=str(payload.get("question","")).strip()
    if not question or len(question)>1000: raise HTTPException(400,"Enter a question of 1,000 characters or fewer.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    inj=detect_and_sanitize_injection(question)
    clean_question,redacted_pii=minimize_pii_for_provider(inj.sanitized_text)
    def _sq(sql:str,params:tuple=())->list[dict]:
        try:
            return query(sql,params)
        except Exception:
            return []
    def _so(sql:str,params:tuple=())->dict|None:
        try:
            return one(sql,params)
        except Exception:
            return None
    try:
        d=_compute_report_data()
    except Exception:
        d={"period_start":date.today().isoformat(),"generated_at":stamp(),"total_requests":0,"fulfilled":0,"outstanding":0,"fulfillment_rate":0,"urgent_open_requests":0,"resources_distributed_7d":0,"resources_received_7d":0,"inventory":[],"needs":[]}
    q=clean_question.lower()
    today_str=date.today().isoformat()
    inv_rows=_sq("""SELECT i.id,i.name,i.category,i.quantity,i.unit,i.reorder_at,i.location,i.updated_at,
        COALESCE((SELECT SUM(a.quantity) FROM fulfillment_allocations a WHERE a.item_id=i.id AND a.status='Reserved'),0) AS reserved_quantity
        FROM inventory i WHERE i.org_id=? ORDER BY i.name""",(org_id,))
    if not inv_rows:
        inv_rows=_sq("SELECT id,name,category,quantity,unit,reorder_at,location,updated_at,0 AS reserved_quantity FROM inventory WHERE org_id=? ORDER BY name",(org_id,))
    for item in inv_rows:
        item["available_quantity"]=max(0,int(item["quantity"] or 0)-int(item.get("reserved_quantity") or 0))
    low=[x for x in inv_rows if x["available_quantity"]<=int(x.get("reorder_at") or 0)]
    donations_7d=_sq("SELECT id,receipt_ref,donation_type,amount,received_at,acknowledgement_status FROM donations WHERE org_id=? AND received_at>=? ORDER BY id DESC",(org_id,d["period_start"]))
    donors_all=_sq("SELECT id,name,donor_type,amount,last_gift FROM donors WHERE org_id=? ORDER BY id DESC LIMIT 20",(org_id,))
    pending_ack=[x for x in donations_7d if x.get("acknowledgement_status")=="Pending"]
    all_reqs=_sq("SELECT id,status,household,urgency,need,created_at,updated_at FROM requests WHERE org_id=?",(org_id,))
    today_reqs=[x for x in all_reqs if str(x.get("updated_at") or "")[:10]==today_str or str(x.get("created_at") or "")[:10]==today_str]
    today_fulfilled=[x for x in today_reqs if x.get("status")=="Fulfilled"]
    total_individuals=sum(int(x.get("household") or 1) for x in all_reqs if x.get("status")=="Fulfilled")
    shifts=_sq("SELECT s.id,s.shift_date,s.start_time,s.end_time,s.title,s.location,s.capacity,(SELECT COUNT(*) FROM volunteer_shift_assignments a WHERE a.shift_id=s.id AND a.status!='Cancelled') AS assigned_count FROM shifts s WHERE s.org_id=? AND s.shift_date>=? ORDER BY s.shift_date,s.start_time LIMIT 15",(org_id,today_str))
    volunteers=_sq("SELECT id,role,status FROM people WHERE org_id=? AND status='Active'",(org_id,))
    # Optional St. Joseph's canonical operational aggregates (zero PII)
    sj_summary={"needs_count":0,"deliveries_waiting":0,"holiday_events":0,"expenses_total":0.0}
    sj_needs=_sq("SELECT item_name,target_quantity,priority FROM sj_pantry_needs WHERE org_id=?",(org_id,))
    sj_deliv=_so("SELECT COUNT(*) AS cnt FROM sj_deliveries WHERE org_id=? AND status IN ('waiting_assignment','assigned','out_for_delivery')",(org_id,)) or {"cnt":0}
    sj_hol=_so("SELECT COUNT(*) AS cnt FROM sj_holiday_events WHERE org_id=?",(org_id,)) or {"cnt":0}
    sj_exp=_so("SELECT COALESCE(SUM(amount),0) AS tot FROM sj_expenses WHERE org_id=?",(org_id,)) or {"tot":0}
    sj_summary={
        "needs_count":len(sj_needs),
        "needs_items":[{"item":n["item_name"],"target":n["target_quantity"],"priority":n["priority"]} for n in sj_needs[:10]],
        "deliveries_waiting":int(sj_deliv.get("cnt") or 0),
        "holiday_events":int(sj_hol.get("cnt") or 0),
        "expenses_total":round(float(sj_exp.get("tot") or 0),2),
    }

    # Search approved Knowledge Center documents (Published only, never beneficiary records)
    kb_docs=_sq("SELECT id,slug,title,category,body,updated_at FROM knowledge_documents WHERE org_id=? AND status='Published' ORDER BY updated_at DESC",(org_id,))
    q_tokens=[tok for tok in re.findall(r"[a-z0-9]{3,}",q) if tok not in {"the","and","for","are","how","what","who","when","where","can","our","with","from","that","this","have","has","any","about","pantry","policy","policies","procedure","procedures","guideline","guidelines","rule","rules","sop","much","many","left","currently","right","now"}]
    kb_matches=[]
    for doc in kb_docs:
        hay=(doc["title"]+" "+doc["category"]+" "+doc["body"]).lower()
        hits=sum(1 for tok in q_tokens if tok in hay)
        if hits>0:
            kb_matches.append((hits,doc))
    kb_matches.sort(key=lambda pair:pair[0],reverse=True)
    top_kb=[doc for _,doc in kb_matches[:3]]
    knowledge_citations=[{"id":doc["id"],"slug":doc["slug"],"title":doc["title"],"category":doc["category"],"updated_at":doc["updated_at"]} for doc in top_kb]

    # Match specific inventory items mentioned in the question
    matched_items=[x for x in inv_rows if any(tok in x["name"].lower() or tok in str(x["category"] or "").lower() for tok in q_tokens)]

    evidence_sources=[
        {"record_type":"aggregate_metrics","record_id":"workspace-report","summary":f"{d['total_requests']} total households/requests, {d['outstanding']} open, {d['fulfilled']} fulfilled, {len(inv_rows)} inventory items ({len(low)} low stock).","updated_at":d["generated_at"]}
    ]
    if any(k in q for k in ("policy","procedure","guideline","rule","sop","id required","government id","food safety","quarantine","fefo","dignity")):
        if top_kb:
            primary=top_kb[0]
            answer=f"According to approved procedure '{primary['title']}' (updated {primary['updated_at']}): {primary['body']}"
            evidence_sources.append({"record_type":"knowledge_document","record_id":primary["slug"],"summary":f"Approved Knowledge Center document: {primary['title']}","updated_at":primary["updated_at"]})
        else:
            answer="No approved Knowledge Center procedure matches that policy question. Harborlight does not invent pantry policies — please consult your pantry director or publish an approved procedure in the Knowledge Center."
    elif matched_items and any(k in q for k in ("how much","how many","left","stock","have","available","quantity","reorder","where","location","count")):
        details="; ".join(
            f"{x['name']}: {x['available_quantity']} {x['unit']} available ({x['quantity']} on hand, {x['reserved_quantity']} reserved, reorder at {x['reorder_at']}, stored in {x['location'] or 'Pantry'})"
            for x in matched_items[:8]
        )
        answer=f"Here is the live inventory for matching items: {details}."
        evidence_sources.append({"record_type":"inventory_lookup","record_id":"item-lookup","summary":f"Matched {len(matched_items)} inventory item(s).","updated_at":d["generated_at"]})
    elif any(k in q for k in ("low","shortage","reorder","running out","need to buy","restock","needs list")):
        if low:
            summary_list=", ".join(f"{x['name']} ({x['available_quantity']} {x['unit']} avail vs reorder level {x['reorder_at']})" for x in low[:10])
            answer=f"{len(low)} item(s) are at or below their low-stock threshold: {summary_list}."
        else:
            answer=f"All {len(inv_rows)} tracked inventory items are currently above their low-stock thresholds."
        evidence_sources.append({"record_type":"inventory_low_stock","record_id":"low-stock-watch","summary":f"{len(low)} of {len(inv_rows)} items at or below reorder threshold.","updated_at":d["generated_at"]})
    elif any(k in q for k in ("inventory","stock","food","items","available","in stock","what do we have")):
        if inv_rows:
            inv_list=", ".join(f"{x['name']} ({x['available_quantity']} {x['unit']})" for x in inv_rows[:12])
            answer=f"We currently track {len(inv_rows)} food/supply items ({len(low)} low stock): {inv_list}."
        else:
            answer="There are currently no inventory items recorded in Harborlight."
        evidence_sources.append({"record_type":"inventory_snapshot","record_id":"inventory-all","summary":f"{len(inv_rows)} items tracked; {len(low)} low stock.","updated_at":d["generated_at"]})
    elif any(k in q for k in ("donation","donor","gift","acknowledg")):
        monetary_total=sum(float(x["amount"] or 0) for x in donations_7d if x["donation_type"]=="Monetary")
        answer=f"We have {len(donors_all)} registered donor(s) and {len(donations_7d)} donation(s) recorded since {d['period_start']} (${monetary_total:,.2f} monetary total); {len(pending_ack)} have pending acknowledgements."
        evidence_sources.append({"record_type":"donations","record_id":"donations-7d","summary":f"{len(donations_7d)} gifts since {d['period_start']}; {len(donors_all)} donors.","updated_at":d["generated_at"]})
    elif any(k in q for k in ("household","family","families","client","people served","individuals","served","visit")):
        individuals_today=sum(int(x["household"] or 1) for x in today_fulfilled)
        answer=f"Harborlight has {len(all_reqs)} recorded household/assistance entries: {d['fulfilled']} fulfilled (serving {total_individuals} total individuals), {d['outstanding']} currently open ({d['urgent_open_requests']} urgent). Today ({today_str}), {len(today_fulfilled)} distribution(s) served {individuals_today} individuals."
        evidence_sources.append({"record_type":"households_summary","record_id":"households-stats","summary":f"{len(all_reqs)} total records; {d['fulfilled']} fulfilled; {d['outstanding']} open.","updated_at":d["generated_at"]})
    elif any(k in q for k in ("today","daily","activity","brief","summary","status","overview")):
        individuals_today=sum(int(x["household"] or 1) for x in today_fulfilled)
        answer=f"Today ({today_str}): {len(today_fulfilled)} distribution(s) completed serving {individuals_today} individuals; {d['outstanding']} requests remain open ({d['urgent_open_requests']} urgent); {len(inv_rows)} inventory items tracked ({len(low)} low stock); {len(shifts)} upcoming volunteer shift(s)."
        evidence_sources.append({"record_type":"daily_activity","record_id":f"daily-{today_str}","summary":f"{len(today_fulfilled)} fulfilled today, {d['outstanding']} open.","updated_at":d["generated_at"]})
    elif any(k in q for k in ("urgent","priority","outstanding","pending","overdue")):
        answer=f"{d['urgent_open_requests']} urgent request(s) remain open out of {d['outstanding']} total outstanding requests."
        evidence_sources.append({"record_type":"requests_queue","record_id":"open-requests","summary":f"{d['urgent_open_requests']} urgent open; {d['outstanding']} total open.","updated_at":d["generated_at"]})
    elif any(k in q for k in ("shift","volunteer","staff","schedule","delivery","deliveries")):
        understaffed=[s for s in shifts if int(s["assigned_count"] or 0)<int(s["capacity"] or 1)]
        shift_preview="; ".join(f"{s['title']} on {s['shift_date']} ({s['start_time']}-{s['end_time']}, {s['assigned_count']}/{s['capacity']} filled)" for s in shifts[:5])
        answer=f"There are {len(volunteers)} active team/volunteer records and {len(shifts)} upcoming shift(s) ({len(understaffed)} still need volunteers)" + (f": {shift_preview}." if shift_preview else ".")
        if sj_summary["deliveries_waiting"]>0:
            answer+=f" Also, {sj_summary['deliveries_waiting']} home delivery task(s) are active or waiting for assignment."
        evidence_sources.append({"record_type":"shifts","record_id":"upcoming-shifts","summary":f"{len(shifts)} upcoming shifts; {len(understaffed)} understaffed.","updated_at":d["generated_at"]})
    elif any(k in q for k in ("expense","budget","spent","spend","holiday","easter","thanksgiving","christmas")):
        answer=f"St. Joseph's operational summary: ${sj_summary['expenses_total']:,.2f} in recorded pantry expenses, {sj_summary['holiday_events']} holiday distribution event(s), {sj_summary['deliveries_waiting']} active/waiting deliveries, and {sj_summary['needs_count']} item(s) on the pantry needs list."
        evidence_sources.append({"record_type":"st_josephs_ops","record_id":"sj-summary","summary":"Live St. Joseph's expenses, holidays, and needs totals.","updated_at":d["generated_at"]})
    else:
        if top_kb and any(k in q for k in ("how do","how to","what is the","procedure","steps")):
            primary=top_kb[0]
            answer=f"From approved guide '{primary['title']}': {primary['body']}"
            evidence_sources.append({"record_type":"knowledge_document","record_id":primary["slug"],"summary":f"Approved Knowledge Center document: {primary['title']}","updated_at":primary["updated_at"]})
        else:
            answer=f"Pantry snapshot: {d['total_requests']} total household records ({d['outstanding']} open, {d['fulfilled']} fulfilled, {d['urgent_open_requests']} urgent), {len(inv_rows)} inventory items ({len(low)} low stock), {d['resources_distributed_7d']} units distributed in the last 7 days, {len(donations_7d)} recent donations, and {len(shifts)} upcoming shifts."

    source="live Harborlight database"
    used_fallback=True
    ctx=_aggregate_ai_context(d)
    ctx["today_date"]=today_str
    ctx["inventory_items"]=[
        {
            "name":x["name"],
            "category":x["category"],
            "on_hand":int(x["quantity"]),
            "reserved":int(x["reserved_quantity"]),
            "available":int(x["available_quantity"]),
            "unit":x["unit"],
            "reorder_at":int(x["reorder_at"] or 0),
            "location":x["location"],
            "low_stock":x["available_quantity"]<=int(x["reorder_at"] or 0),
        }
        for x in inv_rows[:60]
    ]
    ctx["low_stock_count"]=len(low)
    ctx["households_summary"]={
        "total_records":len(all_reqs),
        "open_requests":d["outstanding"],
        "urgent_open":d["urgent_open_requests"],
        "fulfilled_total":d["fulfilled"],
        "individuals_served_total":total_individuals,
        "fulfilled_today":len(today_fulfilled),
        "individuals_served_today":sum(int(x["household"] or 1) for x in today_fulfilled),
    }
    ctx["donations_summary"]={
        "donations_7d_count":len(donations_7d),
        "monetary_total_7d":round(sum(float(x["amount"] or 0) for x in donations_7d if x["donation_type"]=="Monetary"),2),
        "pending_acknowledgements":len(pending_ack),
        "registered_donors_count":len(donors_all),
    }
    ctx["volunteers_summary"]={
        "active_people_count":len(volunteers),
        "upcoming_shifts":[
            {"title":s["title"],"date":s["shift_date"],"time":f"{s['start_time']}-{s['end_time']}","location":s["location"],"assigned":int(s["assigned_count"] or 0),"capacity":int(s["capacity"] or 1)}
            for s in shifts[:10]
        ],
    }
    ctx["st_josephs_summary"]=sj_summary
    ctx["approved_knowledge_docs"]=[{"title":doc["title"],"category":doc["category"],"body":str(doc["body"] or "")[:500]} for doc in top_kb]

    if not inj.detected:
        try:
            gem_text,model=_call_gemini(
                "You are Harborlight's helpful, plain-English assistant for the St. Joseph's Food Pantry director (an older, non-technical director). "
                "Answer the user's question clearly, accurately, and directly in plain English (2-5 short sentences or bullet points if comparing multiple items). "
                "You may perform calculations, comparisons, prioritizations, and planning recommendations using ONLY the live operational data below. "
                "Never invent numbers, policies, or beneficiary names that are not in the data.\n\n"
                "LIVE PANTRY DATA:\n"+json.dumps(ctx,default=str)+"\n\n"
                "USER QUESTION: "+clean_question
            )
            if gem_text:
                answer=gem_text
                source=f"Google Gemini ({model}) + live Harborlight data"
                used_fallback=False
        except Exception:
            pass
    return {
        "answer":answer,
        "generated_at":d["generated_at"],
        "source":source,
        "requires_staff_verification":True,
        "requires_human_confirmation":True,
        "ai_generated":True,
        "ai_label":AI_ADVISORY_LABEL,
        "used_fallback":used_fallback,
        "prompt_injection_detected":inj.detected,
        "pii_redacted_before_egress":bool(redacted_pii),
        "evidence_sources":evidence_sources,
        "knowledge_citations":knowledge_citations,
        "external_ai_enabled":bool(_gemini_config()[0]),
        "limitations":"Answers reflect live authorized database records and approved Knowledge Center documents only. Staff must verify before taking operational action.",
    }

@app.post("/api/ai/weekly-report")
def weekly_report():
    from ai_operations import AI_ADVISORY_LABEL
    d=_compute_report_data()
    low=[x for x in d["inventory"] if x["quantity"]<=x["reorder_at"]]
    report_text="Weekly operations snapshot: "+str(d["total_requests"])+" total requests; "+str(d["outstanding"])+" outstanding; "+str(d["fulfilled"])+" fulfilled; "+str(d["resources_distributed_7d"])+" resource units distributed in the last 7 days; "+str(d["urgent_open_requests"])+" urgent open requests. Restock watch: "+(", ".join(x["name"] for x in low) if low else "none")+". Review urgent requests, replenishment, and shift coverage. This summary reflects entered records, not independently verified impact."
    source="local database summary"
    used_fallback=True
    ctx=_aggregate_ai_context(d)
    gem_text,model=_call_gemini("Write a concise, clear weekly operations and board-ready brief (1 short paragraph + 3 bullet priorities) for a community nonprofit using ONLY these live aggregate metrics. Do not invent numbers. End with a note that figures reflect entered records.\n"+json.dumps(ctx))
    if gem_text:
        report_text=gem_text
        source=f"Google Gemini ({model}) executive summary"
        used_fallback=False
    return {
        "report":report_text,
        "source":source,
        "data":d,
        "ai_generated":True,
        "ai_label":AI_ADVISORY_LABEL,
        "requires_human_confirmation":True,
        "used_fallback":used_fallback,
        "evidence_sources":[{"record_type":"weekly_aggregates","record_id":f"weekly-{d['period_start']}","summary":f"Period starting {d['period_start']}: {d['total_requests']} requests, {d['fulfilled']} fulfilled."}],
    }

@app.post("/api/ai/triage")
def triage(payload:dict):
    from ai_operations import AI_ADVISORY_LABEL, detect_and_sanitize_injection
    narrative=str(payload.get("text","")).strip()
    if not narrative or len(narrative)>5000:raise HTTPException(400,"Provide a request description up to 5,000 characters.")
    inj=detect_and_sanitize_injection(narrative)
    low=inj.sanitized_text.lower()
    categories={
        "Food assistance":("food","hungry","hunger","grocery","groceries","meal","pantry","rice","formula","canned"),
        "Hygiene supplies":("diaper","diapers","soap","hygiene","toothpaste","toothbrush","shampoo","sanitary","wipes"),
        "Clothing":("clothing","clothes","coat","shoes","jacket","uniform"),
        "Housing support":("housing","shelter","rent","eviction","homeless"),
        "Utility assistance":("utility","utilities","electricity","power bill","gas bill","water bill"),
        "Employment support":("employment","job","unemployed","resume","work"),
    }
    scores={name:[term for term in terms if term in low] for name,terms in categories.items()}
    ranked=sorted(((len(found),name,found) for name,found in scores.items()),reverse=True)
    hits,name,signals=ranked[0]
    need=name if hits else "Other"
    urgent_terms=("tonight","today","emergency","eviction notice","no food","no formula","infant formula","unsafe","violence","without shelter")
    urgency_signals=[term for term in urgent_terms if term in low]
    urgency="Urgent" if urgency_signals else "Standard"
    household_match=re.search(r"\b(?:household|family|people|persons|members)\s+(?:of\s+)?(\d{1,2})\b|\b(\d{1,2})\s+(?:people|persons|family members|household members)\b",low)
    household_size=int(next(group for group in household_match.groups() if group)) if household_match else None
    missing=[]
    if household_size is None:missing.append("Household size")
    if not any(term in low for term in ("call","text","email","phone")):missing.append("Preferred contact method")
    if not any(term in low for term in ("street","avenue","road","zip","postal","neighborhood","address")):missing.append("Service area or location")
    confidence=0.35 if not hits else min(0.92,0.5+0.12*hits)
    return {"need":need,"urgency":urgency,"household_size":household_size,
        "missing_information":missing,"signals":{"need":signals,"urgency":urgency_signals},
        "confidence":round(confidence,2),"suggested_next_step":"Confirm the suggested need, urgency, household size, contact method, and service area with the applicant; then route to an authorized staff reviewer.",
        "staff_summary":"Local rules suggest "+need.lower()+" with "+urgency.lower()+" priority. This is a draft classification, not an eligibility or service decision.",
        "source":"local rules","requires_staff_review":True,"requires_human_confirmation":True,"ai_generated":True,"ai_label":AI_ADVISORY_LABEL,"prompt_injection_detected":inj.detected,"decision_authority":"human staff"}
@app.get("/api/ai/resource-matches/{rid}")
def resource_matches(rid:int):
    request_row=one("SELECT id,need,notes,household FROM requests WHERE id=?",(rid,))
    if not request_row:raise HTTPException(404,"Assistance request not found.")
    need=request_row["need"].lower()
    rules={
        "food assistance":(("food","grocery","meal","pantry","rice","canned","beans","pasta","cereal","peanut","formula","produce","dry goods","canned goods"),("rice","canned","beans","pasta","cereal","peanut","formula","food","grocery","meal")),
        "hygiene supplies":(("hygiene","personal care","diaper","soap","toothpaste","toothbrush","shampoo","sanitary","wipes"),("diaper","soap","toothpaste","toothbrush","shampoo","sanitary","wipes","hygiene")),
        "clothing":(("clothing","apparel","coat","shoe","jacket","uniform"),("clothing","coat","shoe","jacket","uniform")),
    }
    rule=next((v for k,v in rules.items() if k in need),None)
    if not rule:
        return {"request_id":rid,"need":request_row["need"],"matches":[],"message":"No inventory match rule applies to this request type. A staff member should identify an appropriate external referral or service.","source":"local matching rules","requires_staff_review":True}
    category_terms,name_terms=rule
    stock=query("""SELECT i.id,i.name,i.category,i.quantity,i.unit,i.location,
        COALESCE((SELECT SUM(a.quantity) FROM fulfillment_allocations a WHERE a.item_id=i.id AND a.status='Reserved'),0) reserved_quantity
        FROM inventory i ORDER BY i.name""")
    matches=[]
    for item in stock:
        available=max(0,item["quantity"]-item["reserved_quantity"])
        if available<=0:continue
        category=(item["category"] or "").lower()
        item_name=(item["name"] or "").lower()
        category_hit=any(term in category for term in category_terms)
        name_hits=[term for term in name_terms if term in item_name]
        score=(0.35 if category_hit else 0)+(min(0.65,0.22*len(name_hits)))
        if score<0.35:continue
        rationale=[]
        if category_hit:rationale.append("Category aligns with the requested need.")
        if name_hits:rationale.append("Item description contains: "+", ".join(name_hits[:4])+".")
        matches.append({"id":item["id"],"name":item["name"],"category":item["category"],"unit":item["unit"],
            "on_hand":item["quantity"],"reserved":item["reserved_quantity"],"available":available,
            "location":item["location"],"score":round(min(score,1.0),2),"rationale":" ".join(rationale)})
    matches.sort(key=lambda item:(item["score"],item["available"]),reverse=True)
    return {"request_id":rid,"need":request_row["need"],"matches":matches[:10],
        "message":"Recommendations are based on need/category text and available stock. They do not establish eligibility, suitability, or an entitlement. Staff must verify item condition, dietary/accessibility constraints, and quantity before reserving.",
        "source":"local matching rules","requires_staff_review":True}
@app.post("/api/ai/draft")
def draft(payload:dict):
    context=str(payload.get("context","")).strip()
    if not context:raise HTTPException(400,"Draft context required.")
    return {"draft":"Hello,\n\nThank you for contacting our community pantry. A team member will review your message and follow up. This message does not confirm eligibility or guarantee services.\n\nThe Pantry Team","source":"local template","requires_human_approval":True}
@app.post("/api/messages/drafts")
def save_draft(x:Draft,request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","finance_staff"},"Your role cannot save message drafts.")
    mid=run("INSERT INTO messages(kind,recipient,subject,body,created_at,org_id) VALUES(?,?,?,?,?,?)",(x.kind,x.recipient,x.subject,x.body,stamp(),_current_org_id.get() or DEFAULT_ORG_ID))
    return one("SELECT * FROM messages WHERE id=?",(mid,))

@app.post("/api/admin/communications/consent")
def record_communication_consent(payload:dict,request:Request):
    user=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not user or user.get("role")!="admin"):
        raise HTTPException(403,"Administrator access required to change recipient consent.")
    channel=str(payload.get("channel","email")).strip().lower()
    if channel!="email":raise HTTPException(400,"Only email consent is supported by the current delivery adapter.")
    address=_normalize_email_recipient(payload.get("recipient"))
    status=str(payload.get("status","")).strip().lower()
    if status not in ("opted_in","opted_out"):raise HTTPException(400,"Consent status must be opted_in or opted_out.")
    source=str(payload.get("consent_source","")).strip()
    if len(source)<3 or len(source)>300:raise HTTPException(400,"Record a consent source of 3–300 characters.")
    verified=payload.get("verified") is True
    if status=="opted_in" and not verified:
        raise HTTPException(400,"An email opt-in must be verified outside Harborlight before it can be recorded.")
    now=stamp()
    org_id=(user or {}).get("org_id") or _current_org_id.get() or DEFAULT_ORG_ID
    actor=(user or {}).get("email","local-development")
    digest=_recipient_hash(channel,address)
    with connect() as c:
        if DATABASE_URL:
            c.execute("""INSERT INTO communication_consents(recipient_hash,channel,status,consent_source,verified_at,updated_by,created_at,updated_at,org_id)
                VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(org_id,channel,recipient_hash) DO UPDATE SET
                status=excluded.status,consent_source=excluded.consent_source,verified_at=excluded.verified_at,
                updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
                (digest,channel,status,source,now if verified else None,actor,now,now,org_id))
        else:
            c.execute("""INSERT INTO communication_consents(recipient_hash,channel,status,consent_source,verified_at,updated_by,created_at,updated_at,org_id)
                VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(org_id,channel,recipient_hash) DO UPDATE SET
                status=excluded.status,consent_source=excluded.consent_source,verified_at=excluded.verified_at,
                updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
                (digest,channel,status,source,now if verified else None,actor,now,now,org_id))
        append_audit_event(c,(user or {}).get("uid"),"COMMUNICATION_CONSENT_UPDATED",
            "channel=email; recipient_sha256="+digest+"; status="+status+"; verified="+str(verified).lower(),now,org_id)
        c.commit()
    return {"ok":True,"channel":channel,"recipient_hash":digest,"status":status,"verified":verified,
            "message":"Consent status recorded. Harborlight stores a hash rather than duplicating the recipient address."}

@app.post("/api/messages/{mid}/send")
def send_approved_message(mid:int,request:Request):
    user=getattr(request.state,"user",None)
    if not AUTH_DISABLED and (not user or user.get("role")!="admin"):
        raise HTTPException(403,"Administrator access required to send external communications.")
    if not OUTBOUND_EMAIL_ENABLED:
        raise HTTPException(503,"Outbound email is disabled. Enable OUTBOUND_EMAIL_ENABLED only after provider, consent, and privacy checks.")
    if not SMTP_HOST or not SMTP_FROM:
        raise HTTPException(503,"Outbound email SMTP host and sender are not configured.")
    if bool(SMTP_USERNAME)!=bool(SMTP_PASSWORD):
        raise HTTPException(503,"SMTP_USERNAME and SMTP_PASSWORD must be configured together.")
    org_id=(user or {}).get("org_id") or _current_org_id.get() or DEFAULT_ORG_ID
    actor=(user or {}).get("email","local-development")
    now=stamp()
    with connect() as c:
        if not DATABASE_URL:c.execute("BEGIN IMMEDIATE")
        message=c.execute("SELECT * FROM messages WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(mid,)).fetchone()
        if not message:raise HTTPException(404,"Message draft not found.")
        if message["status"]!="Approved":raise HTTPException(409,"Only approved messages can be sent.")
        if str(message["kind"] or "").strip().lower()!="email":raise HTTPException(400,"The current delivery adapter supports email drafts only.")
        address=_normalize_email_recipient(message["recipient"])
        digest=_recipient_hash("email",address)
        consent=c.execute("SELECT status,verified_at FROM communication_consents WHERE channel='email' AND recipient_hash=?",(digest,)).fetchone()
        if not consent or consent["status"]!="opted_in" or not consent["verified_at"]:
            raise HTTPException(409,"Verified email opt-in is required before sending.")
        previous=c.execute("SELECT status FROM message_delivery_attempts WHERE message_id=? ORDER BY id DESC LIMIT 1",(mid,)).fetchone()
        if previous and previous["status"] in ("Sending","Accepted"):
            raise HTTPException(409,"This message already has a pending or accepted delivery attempt.")
        if DATABASE_URL:
            row=c.execute("""INSERT INTO message_delivery_attempts(message_id,recipient_hash,channel,status,provider,attempted_at,org_id)
                VALUES(?,?,'email','Sending','smtp',?,?) RETURNING id""",(mid,digest,now,org_id)).fetchone()
            attempt_id=row["id"]
        else:
            cur=c.execute("""INSERT INTO message_delivery_attempts(message_id,recipient_hash,channel,status,provider,attempted_at,org_id)
                VALUES(?,?,'email','Sending','smtp',?,?)""",(mid,digest,now,org_id))
            attempt_id=cur.lastrowid
        c.commit()
    mail=EmailMessage()
    mail["From"]=SMTP_FROM
    mail["To"]=address
    mail["Subject"]=str(message["subject"] or "Message from your community organization").replace("\r"," ").replace("\n"," ")[:250]
    mail["X-Harborlight-Message-ID"]=str(mid)
    mail.set_content(str(message["body"] or "")+"\n\nTo change your email preferences, contact the organization directly.")
    error_code=""
    try:
        if SMTP_USE_SSL:
            with smtplib.SMTP_SSL(SMTP_HOST,SMTP_PORT,timeout=SMTP_TIMEOUT_SECONDS,context=ssl.create_default_context()) as server:
                if SMTP_USERNAME:server.login(SMTP_USERNAME,SMTP_PASSWORD)
                server.send_message(mail)
        else:
            with smtplib.SMTP(SMTP_HOST,SMTP_PORT,timeout=SMTP_TIMEOUT_SECONDS) as server:
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
                if SMTP_USERNAME:server.login(SMTP_USERNAME,SMTP_PASSWORD)
                server.send_message(mail)
    except Exception as exc:
        error_code=type(exc).__name__[:80]
        with connect() as c:
            c.execute("UPDATE message_delivery_attempts SET status='Failed',completed_at=?,error_code=? WHERE id=? AND status='Sending'",
                      (stamp(),error_code,attempt_id))
            append_audit_event(c,(user or {}).get("uid"),"COMMUNICATION_SEND_FAILED",
                "message_id="+str(mid)+"; attempt_id="+str(attempt_id)+"; error_code="+error_code,stamp(),org_id)
            c.commit()
        raise HTTPException(502,"The SMTP server did not accept the message. Review provider configuration before retrying.")
    completed=stamp()
    with connect() as c:
        c.execute("UPDATE message_delivery_attempts SET status='Accepted',completed_at=? WHERE id=? AND status='Sending'",(completed,attempt_id))
        append_audit_event(c,(user or {}).get("uid"),"COMMUNICATION_ACCEPTED_BY_SMTP",
            "message_id="+str(mid)+"; attempt_id="+str(attempt_id)+"; recipient_sha256="+digest,completed,org_id)
        c.commit()
    return {"ok":True,"message_id":mid,"attempt_id":attempt_id,"status":"Accepted by SMTP",
            "delivery_confirmed":False,"message":"The SMTP server accepted the message for processing. This does not confirm delivery to the recipient."}

@app.get("/api/messages")
def get_messages(request:Request):
    _require_pantry_roles(request,{"director","director_admin","intake_staff","finance_staff"},"Your role does not have access to outbound messages.")
    return query("SELECT m.*,(SELECT d.status FROM message_delivery_attempts d WHERE d.message_id=m.id ORDER BY d.id DESC LIMIT 1) AS delivery_status FROM messages m WHERE m.org_id=? ORDER BY m.id DESC",(_current_org_id.get() or DEFAULT_ORG_ID,))
@app.post("/api/messages/{mid}/approve")
def approve_message(mid:int,payload:dict,request:Request):
    _require_pantry_roles(request,{"director","director_admin"},"Administrator access required to approve outbound messages.")
    user=getattr(request.state,"user",None)
    if not AUTH_DISABLED and not user:
        raise HTTPException(401,"Sign in before approving a message.")
    approved_by=(user or {}).get("email") or str(payload.get("approved_by","")).strip()
    if not approved_by:raise HTTPException(400,"Approver identity is required.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    if not one("SELECT id FROM messages WHERE id=? AND org_id=?",(mid,org_id)):raise HTTPException(404,"Draft not found.")
    run("UPDATE messages SET status='Approved',approved_by=?,approved_at=? WHERE id=? AND org_id=?",(approved_by,stamp(),mid,org_id))
    return one("SELECT * FROM messages WHERE id=?",(mid,))
def _require_privacy_admin(request):
    user=getattr(request.state,"user",None)
    if AUTH_DISABLED:
        return {"uid":None,"org_id":_current_org_id.get() or DEFAULT_ORG_ID,"role":"admin"}
    if not user or user.get("role")!="admin":
        raise HTTPException(403,"Administrator access required.")
    return user

@app.get("/api/admin/privacy/requests/{rid}/export")
def privacy_export_request(rid:int,request:Request):
    """Export an assistance record and its associated workflow data for a verified access request."""
    _require_privacy_admin(request)
    record=one("SELECT ref,name,phone,email,household,need,urgency,notes,status,assigned_to,created_at,updated_at,follow_up FROM requests WHERE id=?",(rid,))
    if not record:
        raise HTTPException(404,"Assistance request not found.")
    assessments=query("SELECT result,notes,assessed_by,created_at FROM request_assessments WHERE request_id=? ORDER BY id",(rid,))
    allocations=query("SELECT a.quantity,a.status,a.created_by,a.created_at,a.fulfilled_at,i.name item_name,i.unit FROM fulfillment_allocations a JOIN inventory i ON i.id=a.item_id WHERE a.request_id=? ORDER BY a.id",(rid,))
    events=query("SELECT event_type,note,actor,created_at FROM fulfillment_events WHERE request_id=? ORDER BY id",(rid,))
    return JSONResponse({"record_type":"assistance_request","exported_at":stamp(),"record":record,
                         "assessments":assessments,"allocations":allocations,"events":events},
                        headers={"Cache-Control":"no-store","Pragma":"no-cache"})

@app.post("/api/admin/privacy/requests/{rid}/redact")
def privacy_redact_request(rid:int,payload:dict,request:Request):
    """Remove direct identifiers and free-text workflow details for one assistance request."""
    user=_require_privacy_admin(request)
    if payload.get("confirm") is not True:
        raise HTTPException(400,"Explicit confirmation is required.")
    verification_reference=str(payload.get("verification_reference","")).strip()
    if not 8<=len(verification_reference)<=120:
        raise HTTPException(400,"Provide an 8–120 character reference to the organization's identity-verification record.")
    org_id=user.get("org_id") or _current_org_id.get() or DEFAULT_ORG_ID
    verification_hash=hashlib.sha256(verification_reference.encode("utf-8")).hexdigest()
    with connect() as c:
        if not DATABASE_URL:
            c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT id,ref,name,phone,email,notes,follow_up FROM requests WHERE id=?"+(" FOR UPDATE" if DATABASE_URL else ""),(rid,)).fetchone()
        if not row:
            raise HTTPException(404,"Assistance request not found.")
        if row["name"]=="Redacted individual" and not row["email"] and not row["phone"]:
            raise HTTPException(409,"This assistance request has already been redacted.")
        c.execute("""UPDATE requests
            SET ref=?,name='Redacted individual',phone='',email='',notes='',follow_up='',updated_at=?
            WHERE id=?""",("HL-REDACTED-"+str(rid),stamp(),rid))
        c.execute("UPDATE request_assessments SET notes='' WHERE request_id=?",(rid,))
        c.execute("UPDATE fulfillment_events SET note='Redacted for privacy' WHERE request_id=?",(rid,))
        append_audit_event(c,user.get("uid"),"PRIVACY_REDACT_ASSISTANCE_REQUEST",
            "request_id="+str(rid)+"; verification_reference_sha256="+verification_hash,
            stamp(),org_id)
        c.commit()
    return {"ok":True,"request_id":rid,
            "redacted_fields":["ref","name","phone","email","notes","follow_up","assessment_notes","workflow_event_notes"],
            "retained_fields":["household","need","urgency","status","assigned_to","created_at","updated_at"],
            "message":"Direct identifiers and free-text workflow notes were redacted. Confirm any applicable legal, safeguarding, or records-retention hold before using this operation."}

@app.get("/api/export/requests")
def export_requests(request:Request):
    if not _is_admin_user(request):
        raise HTTPException(403,"Administrator access required to export household records.")
    org_id=_current_org_id.get() or DEFAULT_ORG_ID
    data=query("SELECT ref,name,household,need,urgency,status,assigned_to,created_at FROM requests WHERE org_id=? ORDER BY created_at DESC",(org_id,))
    out=io.StringIO(); writer=csv.DictWriter(out,fieldnames=list(data[0]) if data else ["ref"]); writer.writeheader()
    for row in data:
        for k,v in row.items():
            if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@","\t","\r")):row[k]="'"+v
        writer.writerow(row)
    return StreamingResponse(iter([out.getvalue()]),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=harborlight-requests.csv"})


# Centralized feature router & Big Bear Production Suite registration.
from database_changes import router as database_changes_router
from router_registry import register_all_routers
big_bear_production_app = register_all_routers(app)


def _run_one_time_clean_slate_wipe() -> None:
    """One-time wipe of all fictional/pilot operational data so the user can populate Harborlight fresh.

    Preserves all users, organizations, and active sessions. Records a completion marker in
    sj_audit_log so future restarts never touch real data entered by the user.
    """
    marker = "clean_slate_wipe_20261220_v2"
    try:
        from st_josephs_ops import ensure_st_josephs_tables, _SJ_MEM
        ensure_st_josephs_tables()
    except Exception:
        _SJ_MEM = None
    try:
        orgs = query("SELECT id FROM organizations ORDER BY id")
    except Exception:
        orgs = [{"id": DEFAULT_ORG_ID}]
    if not orgs:
        orgs = [{"id": DEFAULT_ORG_ID}]

    tables_to_clear = (
        "message_delivery_attempts",
        "communication_consents",
        "messages",
        "provider_followup_tasks",
        "provider_communication_logs",
        "referrals",
        "providers",
        "logistics_deliveries",
        "partner_transfers",
        "partner_organizations",
        "resource_assets",
        "volunteer_shift_assignments",
        "shifts",
        "fulfillment_allocations",
        "fulfillment_events",
        "request_assessments",
        "donations",
        "donors",
        "movements",
        "inventory",
        "requests",
        "people",
        "sj_visits",
        "sj_eligibility_reviews",
        "sj_neighbor_authorizations",
        "sj_deliveries",
        "sj_inventory_ledger",
        "sj_inventory_lots",
        "sj_package_batches",
        "sj_pantry_needs",
        "sj_holiday_events",
        "sj_expenses",
        "sj_contacts",
        "sj_ai_drafts",
        "sj_households",
        "household_pattern",
        "donor_pattern",
        "item_usage_rate",
        "storage_location",
        "vendor_category_map",
    )

    for org in orgs:
        oid = int(org["id"])
        tok = _current_org_id.set(oid)
        try:
            already = False
            try:
                with connect() as c:
                    row = c.execute(
                        "SELECT id FROM sj_audit_log WHERE org_id=? AND action=? LIMIT 1",
                        (oid, marker),
                    ).fetchone()
                    already = bool(row)
            except Exception:
                already = False
            if already:
                continue

            for tbl in tables_to_clear:
                try:
                    with connect() as c:
                        c.execute(f"DELETE FROM {tbl} WHERE org_id=?", (oid,))
                        c.commit()
                except Exception:
                    pass

            if isinstance(_SJ_MEM, dict):
                for k in list(_SJ_MEM.keys()):
                    _SJ_MEM[k] = []

            try:
                with connect() as c:
                    c.execute(
                        "INSERT INTO sj_audit_log (org_id, actor, action, target_type, target_id, detail, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (oid, "system", marker, "workspace", str(oid), "Cleared all fictional/pilot operational data for clean user population.", stamp()),
                    )
                    c.commit()
            except Exception:
                pass
        finally:
            _current_org_id.reset(tok)


def _ensure_starter_pantry_population() -> None:
    """Populate diverse starter pantry inventory, households, volunteers, shifts, and donors if empty."""
    from datetime import datetime, timezone, timedelta
    try:
        try:
            orgs = query("SELECT id FROM organizations ORDER BY id")
        except Exception:
            orgs = [{"id": DEFAULT_ORG_ID}]
        if not orgs:
            orgs = [{"id": DEFAULT_ORG_ID}]
        today_d = datetime.now(timezone.utc).date()
        today_s = today_d.isoformat()
        tomorrow_s = (today_d + timedelta(days=1)).isoformat()
        day2_s = (today_d + timedelta(days=2)).isoformat()
        now_s = datetime.now(timezone.utc).isoformat(timespec="seconds")

        starter_inventory = [
            ("Spaghetti", "Dry Goods", 48, "boxes", 12, "Shelf B1"),
            ("Ravioli", "Canned Goods", 42, "cans", 12, "Shelf B1"),
            ("Frozen Pizza", "Frozen", 24, "boxes", 8, "Freezer 1"),
            ("Hot Dogs", "Refrigerated", 30, "packs", 10, "Fridge 1"),
            ("Rice", "Dry Goods", 60, "bags", 15, "Shelf A1"),
            ("Peanut Butter", "Pantry Staples", 36, "jars", 10, "Shelf A2"),
            ("Canned Soup", "Canned Goods", 72, "cans", 20, "Shelf B2"),
            ("Pasta Sauce", "Canned Goods", 40, "jars", 12, "Shelf B1"),
            ("Canned Beans", "Canned Goods", 64, "cans", 15, "Shelf B2"),
            ("Oatmeal", "Breakfast", 28, "boxes", 8, "Shelf A3"),
            ("Cereal", "Breakfast", 32, "boxes", 10, "Shelf A3"),
            ("Bread", "Bakery", 22, "loaves", 8, "Table 1"),
            ("Milk", "Refrigerated", 18, "gallons", 8, "Fridge 2"),
            ("Fresh Produce", "Produce", 45, "bags", 12, "Cooler 1"),
            ("Eggs (Dozen)", "Refrigerated", 26, "cartons", 10, "Fridge 2"),
            ("Apples & Oranges", "Produce", 34, "bags", 10, "Cooler 1"),
            ("Canned Tuna", "Protein", 50, "cans", 15, "Shelf C1"),
            ("Chicken Broth", "Canned Goods", 30, "cartons", 10, "Shelf B3"),
            ("Tortillas", "Bakery", 28, "packs", 8, "Table 1"),
            ("Baby Formula", "Baby & Care", 6, "cans", 8, "Shelf D1"),
            ("Diapers (Size 3-4)", "Baby & Care", 14, "packs", 6, "Shelf D2"),
            ("Cooking Oil", "Pantry Staples", 9, "bottles", 10, "Shelf A2"),
        ]
        starter_households = [
            ("REQ-1001", "Maria Gonzalez", "909-555-0101", "maria.g@example.org", 4, "Standard Household Bag", "Standard", "County: San Bernardino · ZIP: 92315 · Prefers Spanish", "Ready"),
            ("REQ-1002", "Robert Henderson", "909-555-0102", "", 2, "Senior Nutrition Box", "Standard", "County: San Bernardino · ZIP: 92314 · Low-sodium items", "Ready"),
            ("REQ-1003", "Aisha Patel", "909-555-0103", "aisha.p@example.org", 5, "Family Produce & Staples", "High", "County: San Bernardino · ZIP: 92315 · Vegetarian family", "New"),
            ("REQ-1004", "David & Sarah Kim", "909-555-0104", "", 3, "Standard Household Bag", "Standard", "County: San Bernardino · ZIP: 92386 · Infant in home", "In review"),
            ("REQ-1005", "Carlos Morales", "909-555-0105", "", 6, "Large Family Bag", "High", "County: San Bernardino · ZIP: 92315 · Pickup by neighbor Elena", "Ready"),
            ("REQ-1006", "Evelyn Brooks", "909-555-0106", "", 1, "Senior Delivery Bag", "Standard", "County: San Bernardino · ZIP: 92333 · Homebound delivery", "New"),
            ("REQ-1007", "Marcus Washington", "909-555-0107", "marcus.w@example.org", 3, "Standard Household Bag", "Standard", "County: San Bernardino · ZIP: 92314 · Gluten-sensitive", "Fulfilled"),
            ("REQ-1008", "Linda Nguyen", "909-555-0108", "", 4, "Standard Household Bag", "Standard", "County: San Bernardino · ZIP: 92315 · Weekly visitor", "Ready"),
        ]
        starter_people = [
            ("Sandra Alvarez", "Intake Lead", "sandra@stjosephs.local", "909-555-0201", "Mon/Wed/Fri mornings", "Active", "Bilingual Spanish, Check-In"),
            ("Tom Gallagher", "Stockroom Coordinator", "tom@stjosephs.local", "909-555-0202", "Tue/Thu/Sat", "Active", "Inventory, Heavy Lifting, Forklift"),
            ("Grace Okafor", "Delivery Driver", "grace@stjosephs.local", "909-555-0203", "Wed/Fri afternoons", "Active", "Clean Driving Record, Senior Delivery"),
            ("Kenji Takahashi", "Volunteer", "kenji@stjosephs.local", "909-555-0204", "Weekends", "Active", "Bag Packing, Produce Sorting"),
            ("Patricia Miller", "Donor Liaison", "patricia@stjosephs.local", "909-555-0205", "Mon/Thu", "Active", "Store Pickups, Receipts"),
        ]
        starter_shifts = [
            ("Morning Intake & Check-In", today_s, "09:00", "12:00", "Main Desk", "Scheduled", 4),
            ("Stockroom & Bag Packing", today_s, "10:00", "13:00", "Pantry Stockroom", "Scheduled", 4),
            ("Afternoon Distribution & Delivery", today_s, "13:00", "16:00", "Loading Bay", "Scheduled", 3),
            ("Store Pickup — Stater Bros & Vons", tomorrow_s, "08:00", "10:00", "Big Bear Blvd", "Scheduled", 2),
            ("Tomorrow Morning Restock & Intake", tomorrow_s, "09:00", "12:00", "Main Desk", "Scheduled", 4),
            ("Senior Home Delivery Route", day2_s, "11:00", "14:00", "Big Bear Valley", "Scheduled", 3),
        ]
        starter_donors = [
            ("Stater Bros. Big Bear", "Business", "donations@staterbros.local", "909-555-0140", "In-Kind Groceries", 0.0, today_s, "Weekly grocery & produce donations"),
            ("Vons Big Bear Lake", "Business", "community@vons.local", "909-555-0141", "In-Kind Bakery & Dairy", 0.0, today_s, "Bakery, dairy, and shelf staples"),
            ("Mountain Pantry Partners", "Partner", "partners@bigbearpantry.local", "909-555-0142", "Surplus Sharing", 0.0, today_s, "Regional surplus food sharing"),
            ("Big Bear Valley Rotary Club", "Civic Group", "rotary@bigbear.local", "909-555-0143", "Monthly Grant", 750.0, today_s, "Supports fresh produce & dairy purchases"),
            ("Alpine Bakery & Cafe", "Business", "hello@alpinebakery.local", "909-555-0144", "Fresh Bread & Pastries", 0.0, today_s, "Day-old loaves every Tuesday & Friday"),
            ("Dr. Hannah Reyes", "Individual", "hreyes@example.org", "909-555-0145", "Recurring Monetary", 250.0, today_s, "Monthly supporter for baby formula & diapers"),
            ("St. Joseph's Parish Guild", "Faith Partner", "guild@stjosephs.local", "909-555-0146", "Monthly Food Drive", 400.0, today_s, "Monthly pantry staple drive"),
        ]
        with connect() as c:
            for o in orgs:
                oid = o["id"]
                inv_cnt = c.execute("SELECT COUNT(*) AS n FROM inventory WHERE org_id=?", (oid,)).fetchone()["n"]
                if inv_cnt == 0:
                    for name, cat, qty, unit, reorder, loc in starter_inventory:
                        c.execute(
                            "INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?)",
                            (name, cat, qty, unit, reorder, loc, now_s, oid),
                        )
                req_cnt = c.execute("SELECT COUNT(*) AS n FROM requests WHERE org_id=?", (oid,)).fetchone()["n"]
                if req_cnt == 0:
                    for ref, name, phone, email, hh, need, urg, notes, status in starter_households:
                        c.execute(
                            "INSERT INTO requests(ref,name,phone,email,household,need,urgency,notes,status,created_at,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                            (ref, name, phone, email, hh, need, urg, notes, status, now_s, now_s, oid),
                        )
                ppl_cnt = c.execute("SELECT COUNT(*) AS n FROM people WHERE org_id=?", (oid,)).fetchone()["n"]
                if ppl_cnt == 0:
                    for name, role, email, phone, avail, status, skills in starter_people:
                        c.execute(
                            "INSERT INTO people(name,role,email,phone,availability,status,skills,org_id) VALUES(?,?,?,?,?,?,?,?)",
                            (name, role, email, phone, avail, status, skills, oid),
                        )
                sh_cnt = c.execute("SELECT COUNT(*) AS n FROM shifts WHERE org_id=?", (oid,)).fetchone()["n"]
                if sh_cnt == 0:
                    for title, dt, st, et, loc, status, cap in starter_shifts:
                        c.execute(
                            "INSERT INTO shifts(title,shift_date,start_time,end_time,location,status,capacity,org_id) VALUES(?,?,?,?,?,?,?,?)",
                            (title, dt, st, et, loc, status, cap, oid),
                        )
                dn_cnt = c.execute("SELECT COUNT(*) AS n FROM donors WHERE org_id=?", (oid,)).fetchone()["n"]
                if dn_cnt == 0:
                    for name, dtype, email, phone, contrib, amt, lgift, notes in starter_donors:
                        c.execute(
                            "INSERT INTO donors(name,donor_type,email,phone,contribution,amount,last_gift,notes,org_id) VALUES(?,?,?,?,?,?,?,?,?)",
                            (name, dtype, email, phone, contrib, amt, lgift, notes, oid),
                        )
    except Exception:
        pass


# Production and schema-owner migrations must never wipe or seed tenant records.
if APP_ENV != "production" and not os.getenv("HARBORLIGHT_SCHEMA_MIGRATION") and not os.getenv("PYTEST_CURRENT_TEST"):
    _run_one_time_clean_slate_wipe()
    _ensure_starter_pantry_population()




