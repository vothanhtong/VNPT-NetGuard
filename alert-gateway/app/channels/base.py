from dataclasses import dataclass

from ..models import ZabbixAlert


@dataclass(frozen=True)
class Outgoing:
    """Một tin cần gửi: mỗi kênh tự định dạng nội dung từ đây."""
    alert: ZabbixAlert
    level: str
    ticket_id: int | None
    escalation: bool = False
