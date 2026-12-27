-- Cấu trúc database trước khi có đăng nhập và phiếu xử lý (commit 01ca361), kèm vài dòng dữ liệu giả.
-- Dùng cho tests/startup.py: gateway mới phải nâng cấp được database cũ mà không mất dữ liệu.
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT, status TEXT, severity INTEGER, level TEXT,
    host TEXT, host_ip TEXT, trigger TEXT, opdata TEXT,
    is_escalation INTEGER DEFAULT 0, suppressed TEXT,
    ticket_id INTEGER, received_at REAL, payload TEXT
);
CREATE TABLE deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_row INTEGER, channel TEXT, status TEXT, detail TEXT, sent_at REAL
);
CREATE TABLE tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE, host TEXT, trigger TEXT, level TEXT,
    status TEXT DEFAULT 'OPEN', notified INTEGER DEFAULT 0,
    opened_at REAL, closed_at REAL
, ack_by TEXT, ack_at REAL, resolved_by TEXT);
CREATE TABLE inbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payload TEXT NOT NULL, received_at REAL NOT NULL, done_at REAL
);
CREATE TABLE recipients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, email TEXT NOT NULL UNIQUE COLLATE NOCASE, created_at REAL
);
CREATE INDEX ix_events_recv ON events(received_at);
CREATE INDEX ix_deliveries_event ON deliveries(event_row);
CREATE INDEX ix_deliveries_sent ON deliveries(sent_at);
CREATE INDEX ix_tickets_host_trigger ON tickets(host, trigger, opened_at);
CREATE INDEX ix_tickets_status ON tickets(status);
CREATE INDEX ix_inbox_pending ON inbox(id) WHERE done_at IS NULL;

INSERT INTO tickets(id,event_id,host,trigger,level,status,notified,opened_at,closed_at) VALUES
 (1,'cu-1','olt-nt01','Mất kết nối','CRITICAL','CLOSED',1,1796000000.5,1796000120.5),
 (2,'cu-2','agg-nh01','Interface eth4 bị DOWN','MAJOR','OPEN',1,1796100000.5,NULL);
INSERT INTO events(id,event_id,status,severity,level,host,host_ip,trigger,opdata,is_escalation,suppressed,ticket_id,received_at,payload) VALUES
 (1,'cu-1','PROBLEM',5,'CRITICAL','olt-nt01','10.0.0.1','Mất kết nối','',0,NULL,1,1796000000.5,'{}'),
 (2,'cu-1','RESOLVED',5,'CRITICAL','olt-nt01','10.0.0.1','Mất kết nối','',0,NULL,1,1796000120.5,'{}'),
 (3,'cu-2','PROBLEM',4,'MAJOR','agg-nh01','10.0.0.2','Interface eth4 bị DOWN','',0,NULL,2,1796100000.5,'{}');
