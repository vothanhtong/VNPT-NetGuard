"""Điện thoại giả lập cho kênh SMS.

Mô phỏng app "SMS Gateway for Android" (sms-gate.app) ở chế độ Local Server, đúng API mà
alert-gateway gọi khi SMS_MODE=android:

    POST /message        Basic Auth, JSON {"message": "...", "phoneNumbers": ["+84..."]}
                         -> 202 {"id", "state": "Pending", "recipients": [...]}
    GET  /message/<id>   trạng thái tin (Pending -> Sent -> Delivered)
    GET  /health

Giao diện xem tin (như màn hình điện thoại) ở "/", lấy dữ liệu qua /api/messages.
POST /api/offline {"offline": true} giả lập điện thoại mất sóng: /message trả 503, để thử
cơ chế gửi lại và ghi nhận "failed" của gateway.

Chỉ dùng thư viện chuẩn; tin lưu trong RAM (khởi động lại là mất).
"""
from __future__ import annotations

import base64
import hmac
import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

USER = os.environ.get("SMS_SIM_USER", "sms")
PASSWORD = os.environ.get("SMS_SIM_PASSWORD", "")
MAX_MESSAGES = 1000
SENT_AFTER_S, DELIVERED_AFTER_S = 1.0, 3.0
# Nhãn cho từng số trên giao diện
LABELS = {n.strip(): "Trực ca" for n in os.environ.get("SMS_TO", "").split(",") if n.strip()}
LABELS.update({n.strip(): "Trưởng ca" for n in os.environ.get("SMS_ESCALATION_TO", "").split(",") if n.strip()})
# Chống DNS rebinding cho các API đổi trạng thái của giao diện
ALLOWED_HOSTS = {h.strip() for h in os.environ.get(
    "SMS_SIM_ALLOWED_HOSTS", "localhost,127.0.0.1,::1,sms-sim").split(",") if h.strip()}

INDEX = (Path(__file__).parent / "index.html").read_bytes()

# Bảng ký tự GSM 03.38 cơ bản (+ bảng mở rộng tính 2 ký tự)
GSM7 = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
           "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà")
GSM7_EXT = set("^{}\\[~]|€")

_lock = threading.Lock()
_messages: list[dict] = []
_seq = 0
_offline = False


def sms_info(text: str) -> dict:
    """Bảng mã và số tin (segment) mà nhà mạng sẽ tính cước."""
    if all(c in GSM7 or c in GSM7_EXT for c in text):
        units = sum(2 if c in GSM7_EXT else 1 for c in text)
        single, multi, enc = 160, 153, "GSM-7"
    else:
        units = len(text.encode("utf-16-le")) // 2
        single, multi, enc = 70, 67, "UCS-2"
    parts = 1 if units <= single else -(-units // multi)
    return {"encoding": enc, "chars": units, "parts": parts}


def _state(m: dict, now: float) -> str:
    age = now - m["ts"]
    return "Delivered" if age >= DELIVERED_AFTER_S else "Sent" if age >= SENT_AFTER_S else "Pending"


def _public(m: dict, now: float) -> dict:
    st = _state(m, now)
    return {**m, "state": st,
            "recipients": [{"phoneNumber": n, "state": st} for n in m["phoneNumbers"]]}


class Handler(BaseHTTPRequestHandler):
    server_version = "NetGuard-SMS-Sim/1.0"

    # ---------- tiện ích ----------
    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8",
              headers: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode())

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 64 * 1024:
            raise ValueError("body quá lớn")
        return json.loads(self.rfile.read(n) or b"{}")

    def _authorized(self) -> bool:
        h = self.headers.get("Authorization", "")
        if not h.startswith("Basic "):
            return False
        try:
            user, _, pw = base64.b64decode(h[6:], validate=True).decode().partition(":")
        except (ValueError, UnicodeDecodeError):
            return False
        return hmac.compare_digest(user.encode(), USER.encode()) & \
            hmac.compare_digest(pw.encode(), PASSWORD.encode())

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):
            host = host[1:host.find("]")] if "]" in host else host
        else:
            host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
        return "*" in ALLOWED_HOSTS or host in ALLOWED_HOSTS

    def log_message(self, fmt, *args):  # gọn log: không in /api/messages (giao diện hỏi liên tục)
        if not self.path.startswith("/api/messages"):
            super().log_message(fmt, *args)

    # ---------- định tuyến ----------
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        now = time.time()
        if path == "/health":
            return self._json(200, {"status": "fail" if _offline else "pass"})
        if path.startswith("/message/"):
            if not self._authorized():
                return self._send(401, b'{"message":"Unauthorized"}',
                                  headers={"WWW-Authenticate": 'Basic realm="sms-sim"'})
            mid = path[len("/message/"):]
            with _lock:
                m = next((x for x in _messages if x["id"] == mid), None)
            return self._json(200, _public(m, now)) if m else self._json(404, {"message": "not found"})
        if not self._host_ok():
            return self._send(400, b"Invalid host header", "text/plain")
        if path == "/":
            return self._send(200, INDEX, "text/html; charset=utf-8")
        if path == "/api/messages":
            with _lock:
                items = [_public(m, now) for m in _messages]
            return self._json(200, {"offline": _offline, "labels": LABELS, "messages": items})
        return self._json(404, {"message": "not found"})

    do_HEAD = do_GET

    def do_POST(self):
        global _seq, _offline
        path = self.path.split("?", 1)[0]
        if path == "/message":
            if not self._authorized():
                return self._send(401, b'{"message":"Unauthorized"}',
                                  headers={"WWW-Authenticate": 'Basic realm="sms-sim"'})
            if _offline:
                return self._json(503, {"message": "Điện thoại giả lập đang mất sóng"})
            try:
                data = self._body()
                text = data.get("message") or (data.get("textMessage") or {}).get("text") or ""
                numbers = [str(n) for n in data.get("phoneNumbers") or []]
            except (ValueError, AttributeError):
                return self._json(400, {"message": "JSON không hợp lệ"})
            if not text or not numbers:
                return self._json(400, {"message": "cần message và phoneNumbers"})
            now = time.time()
            with _lock:
                _seq += 1
                m = {"id": uuid.uuid4().hex[:21], "seq": _seq, "ts": now,
                     "message": text, "phoneNumbers": numbers, **sms_info(text)}
                _messages.append(m)
                del _messages[:-MAX_MESSAGES]
            print(f"[SMS] -> {','.join(numbers)} ({m['encoding']}, {m['parts']} tin): {text}", flush=True)
            return self._json(202, _public(m, now))
        if path == "/api/offline":
            if not self._host_ok():
                return self._send(400, b"Invalid host header", "text/plain")
            try:
                _offline = bool(self._body().get("offline"))
            except (ValueError, AttributeError):
                return self._json(400, {"message": "JSON không hợp lệ"})
            print(f"[SIM] điện thoại {'MẤT SÓNG' if _offline else 'có sóng lại'}", flush=True)
            return self._json(200, {"offline": _offline})
        return self._json(404, {"message": "not found"})


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    if not PASSWORD:
        print("[SIM] cảnh báo: SMS_SIM_PASSWORD trống – chỉ chấp nhận mật khẩu rỗng", flush=True)
    print(f"[SIM] điện thoại giả lập nghe ở :{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
