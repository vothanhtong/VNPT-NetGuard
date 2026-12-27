"""Lưu sự kiện, kết quả gửi từng kênh và phiếu sự cố (SQLite).

Ghi chú thiết kế:
- Một kết nối + khoá: gateway chạy 1 process, SQLite ở chế độ WAL; mỗi lệnh dưới 1 ms
  nhờ có index, nên gọi đồng bộ trong event loop là chấp nhận được. Nhờ vậy bước
  "kiểm tra trùng -> mở phiếu" trong pipeline không có `await` xen giữa, tự nhiên nguyên tử.
- Schema chỉ THÊM (bảng/index IF NOT EXISTS) nên DB cũ trong volume vẫn dùng tiếp được.
- Bảng mới (tài khoản, phiếu xử lý...) nằm trong migrations/*.sql, xem migrate.py.
"""
import json
import sqlite3
import threading
import time
from contextlib import contextmanager

from . import migrate
from .security import redact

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
-- Webhook đã nhận nhưng chưa xử lý xong: phát lại khi khởi động sau sự cố
CREATE TABLE IF NOT EXISTS inbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payload TEXT NOT NULL, received_at REAL NOT NULL, done_at REAL
);
-- Email người nhận cảnh báo, thêm/xoá từ NOC Dashboard (cộng thêm SMTP_TO trong .env)
CREATE TABLE IF NOT EXISTS recipients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, email TEXT NOT NULL UNIQUE COLLATE NOCASE, created_at REAL
);
CREATE INDEX IF NOT EXISTS ix_events_recv ON events(received_at);
CREATE INDEX IF NOT EXISTS ix_deliveries_event ON deliveries(event_row);
CREATE INDEX IF NOT EXISTS ix_deliveries_sent ON deliveries(sent_at);
CREATE INDEX IF NOT EXISTS ix_tickets_host_trigger ON tickets(host, trigger, opened_at);
CREATE INDEX IF NOT EXISTS ix_tickets_status ON tickets(status);
CREATE INDEX IF NOT EXISTS ix_inbox_pending ON inbox(id) WHERE done_at IS NULL;
"""

# Cột thêm vào bảng có sẵn (DB cũ trong volume): người nhận xử lý và người báo đã khắc phục
TICKET_COLUMNS = {"ack_by": "TEXT", "ack_at": "REAL", "resolved_by": "TEXT"}


class Store:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.executescript(SCHEMA)
            have = {r[1] for r in self.conn.execute("PRAGMA table_info(tickets)")}
            for col, typ in TICKET_COLUMNS.items():
                if col not in have:
                    self.conn.execute(f"ALTER TABLE tickets ADD COLUMN {col} {typ}")
            self.conn.commit()
            migrate.apply(self.conn)

    @contextmanager
    def tx(self):
        """Nhiều lệnh trong MỘT transaction. Trong khối này chỉ dùng kết nối được trả về:
        gọi _exec/_all sẽ tự khoá chết vì khoá không lồng nhau."""
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
                self.conn.commit()
            except BaseException:
                self.conn.rollback()
                raise

    def _exec(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur

    def _all(self, sql: str, args: tuple = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def _one(self, sql: str, args: tuple = ()):
        rows = self._all(sql, args)
        return rows[0] if rows else None

    # ---- inbox (at-least-once: không mất cảnh báo khi gateway khởi động lại) ----
    def inbox_add(self, payload: dict, received_at: float) -> int:
        return self._exec("INSERT INTO inbox(payload, received_at) VALUES(?,?)",
                          (json.dumps(payload, ensure_ascii=False), received_at)).lastrowid

    def inbox_done(self, inbox_id: int) -> None:
        self._exec("UPDATE inbox SET done_at=? WHERE id=?", (time.time(), inbox_id))

    def inbox_pending(self) -> list[dict]:
        rows = self._all("SELECT id, payload, received_at FROM inbox WHERE done_at IS NULL ORDER BY id")
        return [{**r, "payload": json.loads(r["payload"])} for r in rows]

    def inbox_prune(self, older_than: float) -> None:
        self._exec("DELETE FROM inbox WHERE done_at IS NOT NULL AND done_at < ?", (older_than,))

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
                   (event_row, channel, status, redact(detail)[:500], time.time()))

    def list_events(self, since: float = 0, host: str | None = None,
                    status: str | None = None, limit: int = 100) -> list[dict]:
        sql, args = "SELECT * FROM events WHERE received_at >= ?", [since]
        if host:
            sql += " AND host = ?"
            args.append(host)
        if status:
            sql += " AND status = ?"
            args.append(status.upper())
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        events = self._all(sql, tuple(args))
        if not events:
            return events

        # Một truy vấn cho toàn bộ deliveries (trước đây: 1 truy vấn / sự kiện, không index)
        ids = [e["id"] for e in events]
        rows = self._all(
            "SELECT d.event_row, d.channel, d.status, d.detail, d.sent_at, "
            "ROUND((d.sent_at - e.received_at) * 1000) AS latency_ms "
            "FROM deliveries d JOIN events e ON e.id = d.event_row "
            f"WHERE d.event_row IN ({','.join('?' * len(ids))}) ORDER BY d.id",
            tuple(ids))
        by_event: dict[int, list[dict]] = {}
        for r in rows:
            by_event.setdefault(r.pop("event_row"), []).append(r)
        for e in events:
            e.pop("payload", None)
            e["deliveries"] = by_event.get(e["id"], [])
        return events

    # ---- tickets (mục 6.3.5 của báo cáo: tự động tạo phiếu sự cố) ----
    def open_ticket(self, a, level: str) -> int:
        self._exec("INSERT OR IGNORE INTO tickets(event_id,host,trigger,level,opened_at) VALUES(?,?,?,?,?)",
                   (a.event_id, a.host, a.trigger, level, time.time()))
        return self._one("SELECT id FROM tickets WHERE event_id=?", (a.event_id,))["id"]

    def get_ticket(self, event_id: str) -> dict | None:
        return self._one("SELECT * FROM tickets WHERE event_id=?", (event_id,))

    def mark_notified(self, ticket_id: int) -> None:
        self._exec("UPDATE tickets SET notified=1 WHERE id=?", (ticket_id,))

    def close_ticket(self, event_id: str) -> None:
        self._exec("UPDATE tickets SET status='CLOSED', closed_at=? WHERE event_id=? AND status='OPEN'",
                   (time.time(), event_id))

    def set_ack(self, event_id: str, by: str) -> bool:
        """Ghi người nhận xử lý. False nếu phiếu đã có người nhận hoặc không còn mở:
        người bấm trước được giữ, hai người bấm cùng lúc chỉ một người thắng."""
        return self._exec("UPDATE tickets SET ack_by=?, ack_at=? WHERE event_id=? AND ack_by IS NULL AND status='OPEN'",
                          (by, time.time(), event_id)).rowcount > 0

    def clear_ack(self, event_id: str, by: str) -> None:
        """Zabbix từ chối ACK: trả phiếu về trạng thái chưa ai nhận."""
        self._exec("UPDATE tickets SET ack_by=NULL, ack_at=NULL WHERE event_id=? AND ack_by=?", (event_id, by))

    def set_resolved_by(self, event_id: str, by: str | None) -> None:
        self._exec("UPDATE tickets SET resolved_by=? WHERE event_id=?", (by, event_id))

    def tickets_by_events(self, event_ids: list[str]) -> dict[str, dict]:
        if not event_ids:
            return {}
        rows = self._all(f"SELECT * FROM tickets WHERE event_id IN ({','.join('?' * len(event_ids))})",
                         tuple(event_ids))
        return {r["event_id"]: r for r in rows}

    # ---- người nhận email ----
    def list_recipients(self) -> list[dict]:
        return self._all("SELECT id, name, email, created_at FROM recipients ORDER BY id")

    def recipient_emails(self) -> list[str]:
        return [r["email"] for r in self.list_recipients()]

    def add_recipient(self, name: str, email: str) -> dict | None:
        """None nếu email đã có trong danh sách."""
        try:
            rid = self._exec("INSERT INTO recipients(name, email, created_at) VALUES(?,?,?)",
                             (name, email, time.time())).lastrowid
        except sqlite3.IntegrityError:
            return None
        return self._one("SELECT id, name, email, created_at FROM recipients WHERE id=?", (rid,))

    def delete_recipient(self, rid: int) -> bool:
        return self._exec("DELETE FROM recipients WHERE id=?", (rid,)).rowcount > 0

    def open_ticket_events(self, host: str, trigger: str, exclude_event: str) -> list[str]:
        """event_id của các phiếu còn OPEN cho cùng host+trigger (trừ event đang xét)."""
        rows = self._all("SELECT event_id FROM tickets WHERE host=? AND trigger=? AND status='OPEN' AND event_id<>? "
                         "ORDER BY id", (host, trigger, exclude_event))
        return [r["event_id"] for r in rows]

    def open_ticket_exists(self, host: str, trigger: str, exclude_event: str,
                           ignore: frozenset[str] = frozenset()) -> bool:
        return any(e not in ignore for e in self.open_ticket_events(host, trigger, exclude_event))

    def expire_tickets(self, event_ids: list[str]) -> int:
        """Đóng phiếu mồ côi (Zabbix đã hết sự cố nhưng tin RESOLVED không tới gateway).
        Trạng thái riêng 'STALE' để không làm sai MTTR (chỉ tính phiếu 'CLOSED')."""
        if not event_ids:
            return 0
        return self._exec(
            f"UPDATE tickets SET status='STALE', closed_at=? WHERE status='OPEN' "
            f"AND event_id IN ({','.join('?' * len(event_ids))})",
            (time.time(), *event_ids)).rowcount

    def count_problems(self, host: str, trigger: str, since: float) -> int:
        return self._one("SELECT COUNT(*) n FROM tickets WHERE host=? AND trigger=? AND opened_at>=?",
                         (host, trigger, since))["n"]

    def list_tickets(self, status: str | None = None, limit: int = 100) -> list[dict]:
        # "now" truyền từ Python (có phần thập phân). strftime('%s','now') của SQLite
        # làm tròn xuống giây nên phiếu vừa mở hiện thời lượng -1s.
        sql, args = "SELECT *, ROUND(COALESCE(closed_at, ?) - opened_at) AS duration_s FROM tickets", [time.time()]
        if status:
            sql += " WHERE status=?"
            args.append(status.upper())
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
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
            "mttr_s": self._one("SELECT ROUND(AVG(closed_at-opened_at)) v FROM tickets WHERE status='CLOSED'")["v"],
            "open_tickets": self._one("SELECT COUNT(*) n FROM tickets WHERE status='OPEN'")["n"],
        }
