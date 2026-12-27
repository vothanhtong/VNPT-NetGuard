-- Thông báo trong hệ thống (chuông) và hàng đợi email có gửi lại.
CREATE TABLE notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    wo_id INTEGER REFERENCES work_orders(id),
    event TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at REAL NOT NULL,
    read_at REAL
);
CREATE INDEX ix_notifications_user ON notifications(user_id, id);
CREATE INDEX ix_notifications_unread ON notifications(user_id) WHERE read_at IS NULL;
CREATE TABLE mail_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_key TEXT NOT NULL,        -- định danh sự kiện: wo:<dòng lịch sử> | alert:<events.id> | ack:<tickets.id>
    to_addr TEXT NOT NULL,          -- nhiều địa chỉ cách nhau dấu phẩy (thư cảnh báo gửi chung một thư)
    user_id INTEGER REFERENCES users(id),
    wo_id INTEGER REFERENCES work_orders(id),
    ticket_id INTEGER REFERENCES tickets(id),
    event_row INTEGER REFERENCES events(id),
    event TEXT NOT NULL,
    subject TEXT NOT NULL, body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sending', 'sent', 'failed', 'cancelled')),
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at REAL NOT NULL,
    last_error TEXT, created_at REAL NOT NULL, sent_at REAL,
    UNIQUE (event_key, to_addr)     -- một sự kiện chỉ có một thư cho mỗi người nhận
);
CREATE INDEX ix_outbox_due ON mail_outbox(next_attempt_at) WHERE status = 'pending';
CREATE INDEX ix_outbox_wo ON mail_outbox(wo_id);
CREATE INDEX ix_outbox_ticket ON mail_outbox(ticket_id);
