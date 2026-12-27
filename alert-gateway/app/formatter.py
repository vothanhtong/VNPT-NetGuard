"""Định dạng nội dung cảnh báo cho từng kênh."""
import html
import re
import unicodedata
from datetime import datetime

from .config import settings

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


def email(a, level: str, ticket_id: int | None, escalation: bool,
          resolved_by: str | None = None) -> tuple[str, str]:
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
        *( [f"Người sửa  : {resolved_by}"] if resolved_by and a.state == "RESOLVED" else [] ),
        f"Event ID   : {a.event_id}",
        f"Ticket     : #{ticket_id}" if ticket_id else "",
        "",
        a.message or "",
        "",
        "-- VNPT-NetGuard Alert Gateway",
    ])
    return subject, body


def email_in_progress(ticket: dict, by: str, note: str) -> tuple[str, str]:
    """Kỹ thuật viên bấm "Đang khắc phục sự cố" trên NOC Dashboard."""
    level, host, trigger = ticket["level"], ticket["host"], ticket["trigger"]
    subject = re.sub(r"[\r\n]+", " ", f"[NetGuard][{level}] ĐANG KHẮC PHỤC: {host} - {trigger}")
    body = "\n".join([
        f"Mức độ     : {level}",
        "Trạng thái : ĐANG KHẮC PHỤC",
        f"Thiết bị   : {host}",
        f"Sự cố      : {trigger}",
        f"Người xử lý: {by}",
        f"Ghi chú    : {note or '-'}",
        f"Event ID   : {ticket['event_id']}",
        f"Ticket     : #{ticket['id']}",
        "",
        "Đã có người nhận xử lý sự cố này. Hệ thống sẽ gửi thêm email khi sự cố được khắc phục.",
        "",
        "-- VNPT-NetGuard Alert Gateway",
    ])
    return subject, body


def _when(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S %d/%m/%Y") if ts else "-"


def duration(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return " ".join(p for p in (f"{h} giờ" if h else "", f"{m} phút" if m else "", f"{s} giây" if s and not h else "") if p) or "0 giây"


# (tiêu đề ngắn, câu mở đầu) theo sự kiện và người nhận
_WO_INTRO = {
    ("assigned", "staff"): ("Giao phiếu", "Bạn được giao xử lý sự cố sau. Mở phiếu để xác nhận đã xem."),
    ("assigned", "manager"): ("Đã giao phiếu", "Phiếu đã được giao cho {assignee}."),
    ("reassigned", "staff"): ("Giao phiếu", "Bạn được giao tiếp nhận sự cố sau từ người xử lý trước. Mở phiếu để xác nhận đã xem."),
    ("reassigned", "manager"): ("Đổi người xử lý", "Phiếu đã được chuyển cho {assignee}."),
    ("completed", "manager"): ("Đã hoàn thành", "{assignee} báo đã xử lý xong. Hãy kiểm tra rồi đóng phiếu hoặc mở lại."),
    ("completed", "staff"): ("Đã ghi nhận hoàn thành", "Hệ thống đã ghi nhận bạn hoàn thành phiếu này và đang chờ quản lý kiểm tra."),
    ("reopened", "staff"): ("Mở lại phiếu", "{actor} đã mở lại phiếu, sự cố cần được xử lý tiếp."),
    ("closed", "staff"): ("Đã đóng phiếu", "{actor} đã kiểm tra và đóng phiếu. Cảm ơn bạn."),
}


def work_order_email(event: str, group: str, w: dict, to_name: str, actor: str, at: float, extra: dict) -> tuple[str, str]:
    title, intro = _WO_INTRO[event, group]
    subject = re.sub(r"[\r\n]+", " ", f"[NetGuard][{w['code']}] {title}: {w['title']}")
    place = " · ".join(p for p in (w["device"], w["location"]) if p)
    body = [
        f"Chào {to_name},", "", intro.format(assignee=w["assignee_name"], actor=actor), "",
        f"Mã phiếu   : {w['code']}",
        f"Tiêu đề    : {w['title']}",
        f"Thiết bị   : {place}",
        f"Mức độ     : {w['priority']}",
        f"Người xử lý: {w['assignee_name']}",
        f"Trạng thái : {w['status_label']}",
        f"Thời gian  : {_when(at)}",
    ]
    if w["due_at"] and event in ("assigned", "reassigned", "reopened"):
        body.append(f"Hạn xử lý  : {_when(w['due_at'])}")
    if w["description"] and event in ("assigned", "reassigned"):
        body += ["", "Mô tả:", w["description"]]
    if event == "reopened":
        body += ["", "Lý do mở lại:", extra["reason"]]
    if event == "completed":
        body += [f"Tổng thời gian xử lý: {duration(w['total_seconds'])}", "", "Nguyên nhân:", w["cause"], "",
                 "Cách khắc phục:", w["solution"]]
        if w["result_note"]:
            body += ["", "Ghi chú:", w["result_note"]]
        if w["zabbix_active"] and group == "manager":
            body += ["", "LƯU Ý: Zabbix vẫn đang báo sự cố này CHƯA được khắc phục. Hãy kiểm tra kỹ trước khi đóng phiếu."]
    body += ["", f"Mở phiếu: {settings.app_base_url}/phieu?id={w['id']}", "", "-- VNPT-NetGuard (thư tự động, vui lòng không trả lời)"]
    return subject, "\n".join(body)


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
