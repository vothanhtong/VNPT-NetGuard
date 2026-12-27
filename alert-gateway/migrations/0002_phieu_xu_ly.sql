-- Phiếu xử lý sự cố (quản lý giao cho nhân viên). Bảng `tickets` cũ giữ nguyên: nó mở/đóng tự động
-- theo Zabbix; phiếu xử lý chỉ liên kết tới nó qua ticket_id.
CREATE TABLE work_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,                  -- SC-2026-0001
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    device TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL CHECK (priority IN ('CRITICAL', 'MAJOR', 'MINOR', 'WARNING', 'INFO')),
    status TEXT NOT NULL DEFAULT 'NEW'
        CHECK (status IN ('NEW', 'ASSIGNED', 'SEEN', 'IN_PROGRESS', 'DONE', 'CLOSED')),
    created_by INTEGER NOT NULL REFERENCES users(id),
    assigned_by INTEGER REFERENCES users(id),
    assignee_id INTEGER REFERENCES users(id),
    due_at REAL,
    cause TEXT, solution TEXT, result_note TEXT,
    ticket_id INTEGER REFERENCES tickets(id),   -- cảnh báo Zabbix gần nhất của sự cố này
    incident_key TEXT,                          -- thiết bị + tên sự cố; NULL nếu phiếu tạo tay
    work_seconds REAL NOT NULL DEFAULT 0,       -- tổng thời gian xử lý đã cộng dồn (không tính lúc chờ duyệt)
    work_since REAL,                            -- đang xử lý từ lúc nào; NULL nếu không ở "Đang xử lý"
    created_at REAL NOT NULL, assigned_at REAL, seen_at REAL, started_at REAL, done_at REAL, closed_at REAL
);
-- Mỗi sự cố chỉ có tối đa một phiếu chưa đóng, kể cả khi hai quản lý bấm cùng lúc
CREATE UNIQUE INDEX ux_wo_incident ON work_orders(incident_key) WHERE incident_key IS NOT NULL AND status <> 'CLOSED';
CREATE INDEX ix_wo_assignee ON work_orders(assignee_id, status);
CREATE INDEX ix_wo_status ON work_orders(status);
CREATE TABLE work_order_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    wo_id INTEGER NOT NULL REFERENCES work_orders(id),
    at REAL NOT NULL,
    actor_id INTEGER REFERENCES users(id),      -- NULL = hệ thống (Zabbix)
    actor_name TEXT NOT NULL,
    action TEXT NOT NULL,
    from_status TEXT, to_status TEXT,
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_wo_history ON work_order_history(wo_id, id);
