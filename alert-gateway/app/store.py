"""Lưu sự kiện, kết quả gửi từng kênh và phiếu sự cố (SQLite)."""
import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT, status TEXT, severity INTEGER, level TEXT,
    host TEXT, host_ip TEXT, trigger TEXT, opdata TEXT,
    is_escalation INTEGER DEFAULT 0, suppressed TEXT,
    ticket_id INTEGER, received_at REAL, payload TEXT
);
CREATE TABLE IF NOT EXISTS deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_row INTEGER, channel TEXT, status TEXT, detail TEXT, sent_at REAL
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE, host TEXT, trigger TEXT, level TEXT,
    status TEXT DEFAULT 'OPEN', notified INTEGER DEFAULT 0,
    opened_at REAL, closed_at REAL
);
CREATE INDEX IF NOT EXISTS ix_events_recv ON events(received_at);
"""


class Store:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.conn.executescript(SCHEMA)

    def _exec(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur

    def _all(self, sql: str, args: tuple = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    # ---- events ----
    def add_event(self, a, level: str, received_at: float, escalation: bool,
                  suppressed: str | None, ticket_id: int | None) -> int:
        cur = self._exec(
            "INSERT INTO events(event_id,status,severity,level,host,host_ip,trigger,opdata,"
            "is_escalation,suppressed,ticket_id,received_at,payload) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (a.event_id, a.state, a.severity, level, a.host, a.host_ip, a.trigger, a.opdata,
             int(escalation), suppressed, ticket_id, received_at, json.dumps(a.model_dump(), ensure_ascii=False)),
        )
        return cur.lastrowid

    def add_delivery(self, event_row: int, channel: str, status: str, detail: str) -> None:
        self._exec("INSERT INTO deliveries(event_row,channel,status,detail,sent_at) VALUES(?,?,?,?,?)",
                   (event_row, channel, status, detail[:500], time.time()))

    def list_events(self, since: float = 0, host: str | None = None,
                    status: str | None = None, limit: int = 100) -> list[dict]:
        sql, args = "SELECT * FROM events WHERE received_at >= ?", [since]
        if host:
            sql += " AND host = ?"; args.append(host)
        if status:
            sql += " AND status = ?"; args.append(status.upper())
        sql += " ORDER BY id DESC LIMIT ?"; args.append(limit)
        events = self._all(sql, tuple(args))
        for e in events:
            e.pop("payload", None)
            e["deliveries"] = self._all(
                "SELECT channel,status,detail,sent_at, ROUND((sent_at-?)*1000) AS latency_ms "
                "FROM deliveries WHERE event_row=? ORDER BY id", (e["received_at"], e["id"]))
        return events

    # ---- tickets (mục 5.1.3: tự động tạo phiếu sự cố) ----
    def open_ticket(self, a, level: str) -> int:
        self._exec("INSERT OR IGNORE INTO tickets(event_id,host,trigger,level,opened_at) VALUES(?,?,?,?,?)",
                   (a.event_id, a.host, a.trigger, level, time.time()))
        return self._all("SELECT id FROM tickets WHERE event_id=?", (a.event_id,))[0]["id"]

    def get_ticket(self, event_id: str) -> dict | None:
        rows = self._all("SELECT * FROM tickets WHERE event_id=?", (event_id,))
        return rows[0] if rows else None

    def mark_notified(self, ticket_id: int) -> None:
        self._exec("UPDATE tickets SET notified=1 WHERE id=?", (ticket_id,))

    def close_ticket(self, event_id: str) -> None:
        self._exec("UPDATE tickets SET status='CLOSED', closed_at=? WHERE event_id=? AND status='OPEN'",
                   (time.time(), event_id))

    def open_ticket_exists(self, host: str, trigger: str, exclude_event: str) -> bool:
        return bool(self._all("SELECT 1 FROM tickets WHERE host=? AND trigger=? AND status='OPEN' AND event_id<>?",
                              (host, trigger, exclude_event)))

    def count_problems(self, host: str, trigger: str, since: float) -> int:
        return self._all("SELECT COUNT(*) n FROM tickets WHERE host=? AND trigger=? AND opened_at>=?",
                         (host, trigger, since))[0]["n"]

    def list_tickets(self, status: str | None = None, limit: int = 100) -> list[dict]:
        sql, args = "SELECT *, ROUND(COALESCE(closed_at, strftime('%s','now')) - opened_at) AS duration_s FROM tickets", []
        if status:
            sql += " WHERE status=?"; args.append(status.upper())
        sql += " ORDER BY id DESC LIMIT ?"; args.append(limit)
        return self._all(sql, tuple(args))

    def channel_counts(self, since: float) -> dict:
        rows = self._all("SELECT channel, status, COUNT(*) n FROM deliveries WHERE sent_at>=? GROUP BY channel, status",
                         (since,))
        out: dict = {}
        for r in rows:
            out.setdefault(r["channel"], {})[r["status"]] = r["n"]
        return out

    def stats(self) -> dict:
        return {
            "events": self._all("SELECT level, status, COUNT(*) n FROM events GROUP BY level, status"),
            "channel_latency_ms": self._all(
                "SELECT d.channel, COUNT(*) n, ROUND(AVG((d.sent_at-e.received_at)*1000)) avg_ms, "
                "ROUND(MAX((d.sent_at-e.received_at)*1000)) max_ms FROM deliveries d "
                "JOIN events e ON e.id=d.event_row WHERE d.status='ok' GROUP BY d.channel"),
            "mttr_s": self._all("SELECT ROUND(AVG(closed_at-opened_at)) v FROM tickets WHERE status='CLOSED'")[0]["v"],
            "open_tickets": self._all("SELECT COUNT(*) n FROM tickets WHERE status='OPEN'")[0]["n"],
        }
