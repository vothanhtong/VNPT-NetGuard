"""Định dạng nội dung cảnh báo cho từng kênh."""
import html
import re
import unicodedata

ICON = {"CRITICAL": "🔴", "MAJOR": "🟠", "MINOR": "🟡", "WARNING": "🔵", "INFO": "⚪"}


def _head(a, level: str, escalation: bool) -> tuple[str, str]:
    if a.state == "RESOLVED":
        return "✅", "ĐÃ KHẮC PHỤC"
    if escalation:
        return "⏫", "LEO THANG – CHƯA XỬ LÝ"
    return ICON.get(level, "⚪"), "SỰ CỐ"


def _port_lines(a) -> list[tuple[str, str]]:
    """Dòng 'Cổng' và 'Ảnh hưởng' / 'Khôi phục' cho cảnh báo cổng hoặc mất kết nối."""
    p, out = a.port, []
    if p.get("port"):
        out.append(("Cổng", f"{p['port']} {p.get('label', '')}".strip()))
    if p.get("impact"):
        out.append(("Khôi phục" if a.state == "RESOLVED" else "Ảnh hưởng", p["impact"]))
    return out


def telegram(a, level: str, ticket_id: int | None, escalation: bool) -> str:
    icon, title = _head(a, level, escalation)
    e = html.escape
    lines = [
        f"{icon} <b>[{level}] {title}</b>",
        f"<b>Thiết bị:</b> {e(a.host)} ({e(a.host_ip)})",
        f"<b>Sự cố:</b> {e(a.trigger)}",
        *(f"<b>{k}:</b> {e(v)}" for k, v in _port_lines(a)),
    ]
    if a.opdata:
        lines.append(f"<b>Giá trị:</b> {e(a.opdata)}")
    lines.append(f"<b>Thời điểm:</b> {e(a.event_time)}")
    if a.state == "RESOLVED":
        lines.append(f"<b>Khắc phục lúc:</b> {e(a.recovery_time)} (kéo dài {e(a.duration)})")
    lines.append(f"<i>Event #{e(a.event_id)}" + (f" · Ticket #{ticket_id}" if ticket_id else "") + "</i>")
    return "\n".join(lines)


def email(a, level: str, ticket_id: int | None, escalation: bool) -> tuple[str, str]:
    _, title = _head(a, level, escalation)
    # Header email không được chứa xuống dòng (thư viện sẽ từ chối gửi cả thư)
    subject = re.sub(r"[\r\n]+", " ", f"[NetGuard][{level}] {title}: {a.host} - {a.trigger}")
    body = "\n".join([
        f"Mức độ     : {level} ({a.severity_name})",
        f"Trạng thái : {title}",
        f"Thiết bị   : {a.host} ({a.host_ip})",
        f"Sự cố      : {a.trigger}",
        *(f"{k:<11}: {v}" for k, v in _port_lines(a)),
        f"Giá trị    : {a.opdata or '-'}",
        f"Thời điểm  : {a.event_time}",
        *( [f"Khắc phục  : {a.recovery_time} (kéo dài {a.duration})"] if a.state == "RESOLVED" else [] ),
        f"Event ID   : {a.event_id}",
        f"Ticket     : #{ticket_id}" if ticket_id else "",
        "",
        a.message or "",
        "",
        "-- VNPT-NetGuard Alert Gateway",
    ])
    return subject, body


def _no_accent(s: str) -> str:
    s = s.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def sms(a, level: str, ticket_id: int | None, escalation: bool) -> str:
    # SMS không dấu để vừa 160 ký tự/tin (GSM-7)
    tag = "OK" if a.state == "RESOLVED" else ("ESC" if escalation else level)
    p = a.port
    link = f"cong {p['port']}->{p['peer']}" if p.get("port") and p.get("peer") and p.get("impact") else ""
    if a.state == "RESOLVED":
        what = f"{link} da ket noi lai" if link else f"Da khac phuc {a.trigger}"
        text = f"[{tag}] {a.host}: {what} luc {a.recovery_time[-8:]} (keo dai {a.duration})"
    else:
        what = f"{link} DOWN" if link else a.trigger
        text = f"[{tag}] {a.host}: {what} {a.event_time[-8:]}"
        if p.get("short"):
            text += f" AH: {p['short']}"
    if ticket_id:
        text += f" TK#{ticket_id}"
    return _no_accent(text)[:160]


def storm_summary(count: int, window: int) -> str:
    return (f"🌩 <b>ALARM STORM</b>\nPhát hiện {count} sự cố mới trong {window}s.\n"
            f"Các cảnh báo riêng lẻ tạm gom lại – kiểm tra sự cố diện rộng (nguồn/truyền dẫn lớp trên).")
