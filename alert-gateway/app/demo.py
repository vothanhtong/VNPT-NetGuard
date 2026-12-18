"""Nút "Tạo sự cố demo" trên NOC Dashboard: tạo sự cố THẬT trong vài giây để trình diễn.

Bấm nút -> gateway tắt một cổng dữ liệu trên thiết bị mô phỏng (đầu "a" của một tuyến trong
lab/topology.json) -> yêu cầu Zabbix đọc ngay trạng thái cổng ("Execute now") thay vì chờ chu kỳ
poll 30 giây -> trigger "Interface ... bị DOWN" -> action -> webhook -> gateway gửi SMS/Email/Telegram.
Mọi bước sau khi tắt cổng là luồng thật của hệ thống, chỉ rút ngắn thời gian chờ.

Thiết bị nhận lệnh qua CGI nhỏ (lab/device/ctl.cgi) trên mạng quản lý: chỉ nhận từ IP của gateway,
cần DEMO_TOKEN, chỉ bật/tắt eth1–eth9. DEMO_TOKEN trống = tính năng tắt.
"""
import asyncio
import logging
import random

import httpx

from .noc import NocService
from .topology import DEVICE_BY_HOST, LINKS

log = logging.getLogger("netguard.demo")

CTL_PORT = 8088
# net-snmp giữ bảng interface trong bộ đệm ~2–3 giây (đo thực tế): đọc ngay sau khi bật/tắt cổng
# có thể ra trạng thái CŨ. Vì vậy kiểm tra lại sau khoảng này.
SNMP_CACHE_S = 4.0
LINK_BY_ID: dict[str, dict] = {ln["id"]: ln for ln in LINKS}


class DemoError(RuntimeError):
    pass


def _if_key(iface: str) -> str:
    return f"netguard.if.status[{iface}]"


class Demo:
    def __init__(self, http: httpx.AsyncClient, noc: NocService, token: str):
        self.http, self.noc, self.token = http, noc, token
        self._tasks: set[asyncio.Task] = set()

    @property
    def enabled(self) -> bool:
        return bool(self.token)

    @staticmethod
    def links() -> list[dict]:
        return [{"id": ln["id"], "name": ln["name"], "host": ln["a"], "if": ln["a_if"]} for ln in LINKS]

    async def _set(self, ln: dict, state: str) -> None:
        ip = DEVICE_BY_HOST[ln["a"]]["ip"]
        try:
            r = await self.http.post(f"http://{ip}:{CTL_PORT}/cgi-bin/ctl", timeout=5,
                                     content=f"token={self.token}&action={state}&if={ln['a_if']}",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        except httpx.HTTPError as exc:
            raise DemoError(f"Không gửi được lệnh tới {ln['a']}: {exc.__class__.__name__}") from exc
        if r.status_code != 200:
            raise DemoError(f"{ln['a']} từ chối lệnh: {r.status_code} {r.text.strip()[:200]}")
        log.info("demo: %s %s %s (%s)", ln["a"], ln["a_if"], state, ln["name"])

    async def _check_now(self, lns: list[dict]) -> None:
        try:
            await self.noc.check_now([(ln["a"], _if_key(ln["a_if"])) for ln in lns])
        except Exception as exc:  # noqa: BLE001 – không kiểm tra ngay được thì Zabbix vẫn phát hiện ở lần poll sau
            log.warning("demo: Zabbix check-now lỗi (%s), chờ chu kỳ poll bình thường", exc)

    async def _check_now_twice(self, lns: list[dict]) -> None:
        """Kiểm tra ngay (nếu bộ đệm SNMP đã mới thì phát hiện tức thì) và kiểm tra lại sau
        SNMP_CACHE_S (chạy nền, không bắt người bấm nút chờ)."""
        await self._check_now(lns)

        async def again():
            waited = 0.0
            for at in (2.5, SNMP_CACHE_S):   # bộ đệm thường làm mới sau ~2,5 giây; 4 giây để chắc chắn
                await asyncio.sleep(max(0.0, at - waited))
                waited = at
                await self._check_now(lns)
        task = asyncio.create_task(again())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _up_links(self) -> list[dict]:
        """Các tuyến mà cổng đầu "a" đang UP theo bản chụp Zabbix (để chọn ngẫu nhiên)."""
        try:
            snap = await self.noc.snapshot()
        except Exception:  # noqa: BLE001
            return list(LINKS)
        status = {ln["id"]: ln.get("status") for ln in snap.get("links", [])}
        return [ln for ln in LINKS if status.get(ln["id"]) != "down"]

    async def break_link(self, link_id: str | None) -> dict:
        if not link_id or link_id == "random":
            cands = await self._up_links()
            if not cands:
                raise DemoError("Mọi tuyến đều đang có sự cố")
            ln = random.choice(cands)
        elif link_id in LINK_BY_ID:
            ln = LINK_BY_ID[link_id]
        else:
            raise DemoError("Không có tuyến này")
        await self._set(ln, "down")
        await self._check_now_twice([ln])
        return {"id": ln["id"], "name": ln["name"], "host": ln["a"], "if": ln["a_if"]}

    async def restore(self, link_id: str | None) -> int:
        """Bật lại cổng của một tuyến, hoặc mọi tuyến (link_id trống)."""
        if link_id and link_id not in LINK_BY_ID:
            raise DemoError("Không có tuyến này")
        lns = [LINK_BY_ID[link_id]] if link_id else list(LINKS)
        for ln in lns:
            await self._set(ln, "up")
        await self._check_now_twice(lns)
        return len(lns)

    async def restore_for_ticket(self, ticket: dict) -> dict | None:
        """Kỹ thuật viên bấm "Đã khắc phục" trên sự cố cổng do demo tạo: bật lại cổng đó, để sau khi
        đóng sự cố Zabbix không mở lại ngay (lỗi thật đã được "sửa")."""
        if not self.enabled or not ticket:
            return None
        for ln in LINKS:
            if ticket.get("host") == ln["a"] and f"Interface {ln['a_if']} " in (ticket.get("trigger") or ""):
                await self._set(ln, "up")
                # Chờ bộ đệm SNMP làm mới rồi mới đóng sự cố: nếu không, lần poll ngay sau khi
                # đóng có thể đọc trạng thái DOWN cũ và Zabbix mở lại sự cố.
                await asyncio.sleep(SNMP_CACHE_S)
                return ln
        return None

    async def after_resolve(self, ln: dict) -> None:
        await self._check_now([ln])
