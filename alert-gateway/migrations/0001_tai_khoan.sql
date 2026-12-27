-- Tài khoản cá nhân, phiên đăng nhập, giới hạn đăng nhập sai.
-- Chỉ THÊM bảng; không sửa/xoá bảng cũ (events, deliveries, tickets, inbox, recipients).
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('manager', 'staff')),
    password_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL
);
-- Chỉ lưu SHA-256 của token: lộ file DB cũng không dùng lại được phiên
CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX ix_sessions_user ON sessions(user_id);
CREATE TABLE login_failures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    at REAL NOT NULL
);
CREATE INDEX ix_login_failures ON login_failures(key, at);
