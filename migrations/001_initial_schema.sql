-- Harborlight PostgreSQL schema, migration 001.
CREATE TABLE IF NOT EXISTS requests(id BIGSERIAL PRIMARY KEY,ref TEXT UNIQUE,name TEXT NOT NULL,phone TEXT DEFAULT '',email TEXT DEFAULT '',household INTEGER DEFAULT 1,need TEXT NOT NULL,urgency TEXT DEFAULT 'Standard',notes TEXT DEFAULT '',status TEXT DEFAULT 'New',assigned_to TEXT DEFAULT '',created_at TEXT,updated_at TEXT,follow_up TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS inventory(id BIGSERIAL PRIMARY KEY,name TEXT NOT NULL,category TEXT NOT NULL,quantity INTEGER NOT NULL DEFAULT 0,unit TEXT DEFAULT 'items',reorder_at INTEGER DEFAULT 10,location TEXT DEFAULT 'Pantry',updated_at TEXT);
CREATE TABLE IF NOT EXISTS movements(id BIGSERIAL PRIMARY KEY,item_id BIGINT,delta INTEGER,reason TEXT,note TEXT DEFAULT '',created_at TEXT,FOREIGN KEY(item_id) REFERENCES inventory(id));
CREATE TABLE IF NOT EXISTS people(id BIGSERIAL PRIMARY KEY,name TEXT NOT NULL,role TEXT NOT NULL,email TEXT DEFAULT '',phone TEXT DEFAULT '',availability TEXT DEFAULT '',status TEXT DEFAULT 'Active',skills TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS shifts(id BIGSERIAL PRIMARY KEY,person_id BIGINT,title TEXT,shift_date TEXT,start_time TEXT,end_time TEXT,location TEXT,status TEXT DEFAULT 'Scheduled',FOREIGN KEY(person_id) REFERENCES people(id));
CREATE TABLE IF NOT EXISTS donors(id BIGSERIAL PRIMARY KEY,name TEXT,donor_type TEXT DEFAULT 'Individual',email TEXT DEFAULT '',phone TEXT DEFAULT '',contribution TEXT DEFAULT '',amount DOUBLE PRECISION DEFAULT 0,last_gift TEXT DEFAULT '',notes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS messages(id BIGSERIAL PRIMARY KEY,kind TEXT,recipient TEXT,subject TEXT,body TEXT,status TEXT DEFAULT 'Draft',created_at TEXT,approved_by TEXT,approved_at TEXT);
CREATE TABLE IF NOT EXISTS users(id BIGSERIAL PRIMARY KEY,email TEXT UNIQUE,password_hash TEXT,role TEXT DEFAULT 'admin',active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,user_id BIGINT,expires DOUBLE PRECISION,csrf TEXT,FOREIGN KEY(user_id) REFERENCES users(id));
CREATE TABLE IF NOT EXISTS audit_log(id BIGSERIAL PRIMARY KEY,user_id BIGINT,action TEXT,detail TEXT,created_at TEXT);
