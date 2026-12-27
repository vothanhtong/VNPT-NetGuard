"""Chạy các file migrations/NNNN_*.sql theo thứ tự, mỗi file một transaction, mỗi file chỉ một lần.

DB đã có dữ liệu thì được sao lưu (thư mục backups/ cạnh file DB) trước khi thay đổi.
Tự chạy khi gateway khởi động; chạy tay: python -m app.cli migrate
"""
import logging
import sqlite3
import time
from pathlib import Path

log = logging.getLogger("netguard.migrate")

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def _statements(sql: str):
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            yield buf
            buf = ""


def _files() -> list[tuple[int, Path]]:
    return sorted((int(p.name.split("_", 1)[0]), p) for p in MIGRATIONS.glob("[0-9]*_*.sql"))


def _done(conn: sqlite3.Connection) -> set[int]:
    return {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}


def backup(conn: sqlite3.Connection, label: str = "") -> Path | None:
    """Bản sao nhất quán (sqlite backup API, an toàn khi gateway đang chạy). None nếu DB trong RAM."""
    src = conn.execute("PRAGMA database_list").fetchone()[2]
    if not src:
        return None
    folder = Path(src).parent / "backups"
    folder.mkdir(exist_ok=True)
    out = folder / f"{Path(src).stem}-{time.strftime('%Y%m%d-%H%M%S')}{label}.db"
    dst = sqlite3.connect(out)
    try:
        conn.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")     # một file duy nhất, không kèm -wal/-shm
    finally:
        dst.close()
    return out


def apply(conn: sqlite3.Connection) -> list[str]:
    """Áp dụng các migration còn thiếu. Trả về tên file vừa chạy."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations "
                 "(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at REAL NOT NULL)")
    conn.commit()
    pending = [(v, p) for v, p in _files() if v not in _done(conn)]
    if not pending:
        return []
    if any(conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in ("events", "tickets", "recipients")):
        log.warning("sao lưu DB trước khi nâng cấp: %s", backup(conn, f"-truoc-{pending[0][0]:04d}"))
    ran = []
    for version, path in pending:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if version not in _done(conn):      # tiến trình khác (cli) vừa chạy xong
                for stmt in _statements(path.read_text(encoding="utf-8")):
                    conn.execute(stmt)
                conn.execute("INSERT INTO schema_migrations VALUES(?,?,?)", (version, path.name, time.time()))
                ran.append(path.name)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    log.warning("đã nâng cấp DB: %s", ", ".join(ran))
    return ran
