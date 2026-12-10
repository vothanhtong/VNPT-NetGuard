from functools import cached_property

from pydantic import BaseModel

from . import ports


class ZabbixAlert(BaseModel):
    """Payload do media type webhook "NetGuard Gateway" trong Zabbix gửi sang."""
    event_id: str
    status: str                     # {EVENT.STATUS}: PROBLEM | RESOLVED
    severity: int = 0               # {EVENT.NSEVERITY}
    severity_name: str = ""         # {EVENT.SEVERITY}
    host: str
    host_ip: str = ""
    trigger: str
    opdata: str = ""
    event_time: str = ""
    recovery_time: str = ""
    duration: str = ""
    subject: str = ""
    message: str = ""
    interface: str = ""             # {EVENT.TAGS.interface}: cổng bị sự cố (nếu có)

    def model_post_init(self, _ctx) -> None:
        for k, v in self.__dict__.items():
            if isinstance(v, str):
                object.__setattr__(self, k, v.strip())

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
