"""Luồng xử lý một cảnh báo Zabbix: phân loại -> chống nhiễu -> phiếu -> gửi kênh.

Tách khỏi main.py để không phụ thuộc HTTP: test và phát lại inbox gọi trực tiếp.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

import httpx

from . import formatter
from .channels import CHANNELS, Outgoing, telegram
from .config import Routing
from .correlator import Correlator
from .mailer import Mailer
from .models import ZabbixAlert
from .store import Store
from .workorders import WorkOrders

log = logging.getLogger("netguard")

# RESOLVED chờ tối đa chừng này để PROBLEM cùng event gửi xong (Telegram/SMTP timeout 15s)
INFLIGHT_WAIT_S = 30
# Hỏi Zabbix xem phiếu cũ còn là sự cố không: không chờ lâu hơn thế này trước khi gửi
VERIFY_TIMEOUT_S = 5

# event_ids -> tập event_id Zabbix còn coi là sự cố (problem.get). Lỗi = không xác minh được.
ActiveProblems = Callable[[list[str]], Awaitable[set[str]]]


class Pipeline:
    def __init__(self, store: Store, routing: Routing, http: httpx.AsyncClient,
                 active_problems: ActiveProblems | None = None, work_orders: WorkOrders | None = None,
                 mailer: Mailer | None = None):
        self.store = store
        self.routing = routing
        self.http = http
        self.correlator = Correlator(store, routing.correlation)
        # event_id -> tín hiệu "đã gửi xong tin PROBLEM" (xem _resolved)
        self._inflight: dict[str, asyncio.Event] = {}
        self.active_problems = active_problems
        self.work_orders = work_orders or WorkOrders(store)
        self.mailer = mailer or Mailer(store)

    def channels_for(self, a: ZabbixAlert, level: str) -> list[str]:
        """Kênh theo mức độ; đứt cổng nối tới trạm khác thì thêm các kênh trong link_down_extra.
        Dùng chung cho cả SỰ CỐ và ĐÃ KHẮC PHỤC để người nhận tin sự cố cũng nhận tin khắc phục."""
        chs = list(self.routing.channels.get(level, []))
        if a.port.get("impact") and a.port.get("port"):
            chs += [c for c in self.routing.link_down_extra if c not in chs]
        return chs

    async def deliver(self, event_row: int, a: ZabbixAlert, level: str, ticket_id: int | None,
                      channels: list[str], escalation: bool = False, resolved_by: str | None = None) -> bool:
        """Gửi song song mọi kênh; lỗi một kênh không ảnh hưởng kênh khác. True nếu ≥1 kênh thành công."""
        out = Outgoing(a, level, ticket_id, escalation,
                       recipients=tuple(self.store.recipient_emails()), resolved_by=resolved_by)

        async def run(ch: str) -> bool:
            queued = False
            try:
                if ch == "email" and self.mailer.blocked(ticket_id):
                    await self.mailer.flush(ticket_id)      # thư SỰ CỐ trước đó chưa đi: thử gửi ngay
                    queued = self.mailer.blocked(ticket_id)
                status, detail = ("failed", "chờ gửi sau thư trước của cùng sự cố") if queued \
                    else await CHANNELS[ch](self.http, out)
            except Exception as exc:  # noqa: BLE001 – ghi nhận lỗi kênh, không làm hỏng kênh khác
                status, detail = "failed", repr(exc)
            if ch == "email" and status == "failed":        # xếp hàng để tự gửi lại
                kind = "recovery" if a.state == "RESOLVED" else "escalation" if escalation else "alert"
                self.mailer.enqueue_alert(f"alert:{event_row}", kind,
                                          *formatter.email(a, level, ticket_id, escalation, resolved_by),
                                          ticket_id, event_row, None if queued else detail)
            self.store.add_delivery(event_row, ch, status, detail)
            log.info("event=%s %s -> %s: %s %s", a.event_id, a.state, ch, status, detail)
            return status == "ok"

        return any(await asyncio.gather(*(run(ch) for ch in channels)))

    @staticmethod
    def _tell_work_order(fn: Callable, *args) -> None:
        """Lỗi ở phần phiếu xử lý không được làm mất cảnh báo."""
        try:
            fn(*args)
        except Exception:
            log.exception("không cập nhật được phiếu xử lý %s", args)

    async def process(self, a: ZabbixAlert, received_at: float) -> None:
        level = self.routing.level_of(a.severity)
        if a.state == "RESOLVED":
            await self._resolved(a, level, received_at)
        elif a.is_escalation:
            await self._escalation(a, level, received_at)
        else:
            await self._problem(a, level, received_at)

    async def _resolved(self, a: ZabbixAlert, level: str, received_at: float) -> None:
        """Đóng phiếu, báo qua đúng các kênh đã báo sự cố.

        Nếu tin PROBLEM của cùng event còn đang gửi (sự cố rất ngắn, hoặc kênh chậm),
        chờ nó xong trước: nếu không, phiếu chưa kịp đánh dấu 'notified' và trực ca
        nhận tin sự cố nhưng không bao giờ nhận tin khắc phục.
        """
        if pending := self._inflight.get(a.event_id):
            try:
                await asyncio.wait_for(pending.wait(), INFLIGHT_WAIT_S)
            except TimeoutError:
                log.warning("event=%s RESOLVED: hết thời gian chờ tin PROBLEM gửi xong", a.event_id)

        ticket = self.store.get_ticket(a.event_id)
        self.store.close_ticket(a.event_id)
        # Thư SỰ CỐ gửi lỗi vẫn đang chờ gửi lại: người nhận sẽ biết có sự cố, nên cũng phải nhận tin khắc phục
        notified = bool(ticket and (ticket["notified"] or self.mailer.tried_alert(ticket["id"])))
        ticket_id = ticket["id"] if ticket else None
        if ticket and ticket["status"] == "OPEN":
            self._tell_work_order(self.work_orders.zabbix_resolved, ticket_id)
        row = self.store.add_event(a, level, received_at, False, None if notified else "not-notified", ticket_id)
        if notified:
            await self.deliver(row, a, level, ticket_id, self.channels_for(a, level),
                               resolved_by=ticket.get("resolved_by"))

    async def _escalation(self, a: ZabbixAlert, level: str, received_at: float) -> None:
        """Leo thang: luôn gửi, không qua bộ lọc trùng."""
        ticket = self.store.get_ticket(a.event_id)
        ticket_id = ticket["id"] if ticket else None
        row = self.store.add_event(a, level, received_at, True, None, ticket_id)
        await self.deliver(row, a, level, ticket_id, self.routing.escalation, escalation=True)

    async def _problem(self, a: ZabbixAlert, level: str, received_at: float) -> None:
        """Sự cố mới -> lọc nhiễu, mở phiếu, phân kênh theo mức độ.
        Từ check_problem tới add_event không có `await` nên không xen kẽ với request khác."""
        suppressed, storm_summary = self.correlator.check_problem(a)
        if suppressed == "duplicate" and self.active_problems:
            # Có `await` ở đây, nên sau đó CHẠY LẠI toàn bộ check_problem: trong lúc chờ
            # Zabbix, một webhook khác (vd. Zabbix gửi lại chính event này) có thể đã mở phiếu.
            ignore = await self._release_orphans(a)
            suppressed, storm_summary = self.correlator.check_problem(a, ignore)
        ticket_id = None if suppressed in ("retry", "duplicate") else self.store.open_ticket(a, level)
        if ticket_id:
            self._tell_work_order(self.work_orders.zabbix_problem, ticket_id, a.host, a.trigger)
        row = self.store.add_event(a, level, received_at, False, suppressed, ticket_id)

        if suppressed is None:
            done = self._inflight[a.event_id] = asyncio.Event()
            try:
                if await self.deliver(row, a, level, ticket_id, self.channels_for(a, level)):
                    self.store.mark_notified(ticket_id)
            finally:
                done.set()
                self._inflight.pop(a.event_id, None)
        elif storm_summary:
            window = self.routing.correlation.storm_window_seconds
            status, detail = await telegram.send(self.http, formatter.storm_summary(self.correlator.storm_size(), window))
            self.store.add_delivery(row, "telegram-storm", status, detail)
        else:
            log.info("event=%s bị chặn (%s)", a.event_id, suppressed)

    async def _release_orphans(self, a: ZabbixAlert) -> frozenset[str]:
        """Phiếu OPEN cùng host+trigger nhưng khác event: còn là sự cố trong Zabbix không?

        Trigger NetGuard sinh event ở chế độ "single problem": Zabbix chỉ tạo event PROBLEM
        mới sau khi event cũ đã OK. Phiếu cũ còn OPEN nghĩa là tin RESOLVED của nó không
        tới gateway (`make reset` xoá host, gateway tắt lâu hơn số lần Zabbix thử lại,
        sai token...). Nếu cứ coi là "trùng" thì thiết bị đó im lặng VĨNH VIỄN.

        - Zabbix nói đã hết sự cố  -> đóng phiếu mồ côi (STALE), xử lý cảnh báo mới bình thường.
        - Zabbix nói vẫn đang mở  -> trùng thật, giữ nguyên chặn.
        - Không hỏi được Zabbix   -> gửi cảnh báo (bỏ qua các phiếu này), không đóng phiếu nào.
        Trả về event_id cần bỏ qua khi kiểm tra trùng lần hai.
        """
        older = self.store.open_ticket_events(a.host, a.trigger, a.event_id)
        if not older:
            return frozenset()
        try:
            active = await asyncio.wait_for(self.active_problems(older), VERIFY_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 – mọi lỗi xác minh đều dẫn tới "gửi cho chắc"
            log.warning("event=%s không xác minh được phiếu cũ %s với Zabbix (%s): vẫn gửi cảnh báo",
                        a.event_id, older, exc or type(exc).__name__)
            return frozenset(older)
        orphans = [e for e in older if e not in active]
        # Hai webhook đồng thời có thể cùng thấy phiếu mồ côi: chỉ bên thực sự đóng mới ghi log
        if orphans and self.store.expire_tickets(orphans):
            log.warning("event=%s: đóng phiếu mồ côi của event %s (Zabbix đã hết sự cố, gateway không nhận RESOLVED)",
                        a.event_id, orphans)
        return frozenset()
