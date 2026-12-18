from dataclasses import dataclass

from ..models import ZabbixAlert


@dataclass(frozen=True)
class Outgoing:
    """Một tin cần gửi: mỗi kênh tự định dạng nội dung từ đây."""
    alert: ZabbixAlert
    level: str
    ticket_id: int | None
    escalation: bool = False
    # Email thêm ngoài SMTP_TO (người nhận khai báo trên NOC Dashboard)
    recipients: tuple[str, ...] = ()
    # Người bấm "Đã khắc phục" trên dashboard (chỉ có ở tin RESOLVED đóng tay)
    resolved_by: str | None = None
