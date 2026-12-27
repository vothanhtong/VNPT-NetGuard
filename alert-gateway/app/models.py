from functools import cached_property

from pydantic import BaseModel, Field, field_validator

from . import ports


STATUSES = ("PROBLEM", "RESOLVED", "OK")
MAX_TEXT = 2048     # bằng độ dài tối đa tên sự kiện trong Zabbix


class ZabbixAlert(BaseModel):
    """Payload do media type webhook "NetGuard Gateway" trong Zabbix gửi sang.

    Trường định danh sai (thiếu tên máy, trạng thái lạ, mức ngoài 0–5) thì từ chối; phần mô tả
    quá dài thì cắt bớt chứ không từ chối, để không mất một cảnh báo thật."""
    event_id: str = Field(min_length=1, max_length=64, pattern=r"^[\w.-]+$")
    status: str                     # {EVENT.STATUS}: PROBLEM | RESOLVED
    severity: int = Field(default=0, ge=0, le=5)    # {EVENT.NSEVERITY}
    severity_name: str = ""         # {EVENT.SEVERITY}
    host: str = Field(min_length=1, max_length=255)
    host_ip: str = ""
    trigger: str = Field(min_length=1)
    opdata: str = ""
    event_time: str = ""
    recovery_time: str = ""
    duration: str = ""
    subject: str = ""
    message: str = ""
    interface: str = ""             # {EVENT.TAGS.interface}: cổng bị sự cố (nếu có)

    @field_validator("*", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip()[:MAX_TEXT] if isinstance(v, str) else v

    @field_validator("status")
    @classmethod
    def _known_status(cls, v: str) -> str:
        if v.upper() not in STATUSES:
            raise ValueError(f"status phải là một trong {STATUSES}")
        return v

    @property
    def state(self) -> str:
        return "RESOLVED" if self.status.upper() in ("RESOLVED", "OK") else "PROBLEM"

    @property
    def is_escalation(self) -> bool:
        return self.subject.startswith("[ESCALATION]")

    @cached_property
    def port(self) -> dict:
        """Cổng nối tới thiết bị nào, ảnh hưởng tới đâu (tra lab/topology.json).
        Một cảnh báo đọc thuộc tính này 4–6 lần (phân kênh + định dạng từng kênh),
        nên chỉ tính một lần."""
        return ports.describe(self.host, self.trigger, self.interface)
