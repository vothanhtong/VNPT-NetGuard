"""Chống nhiễu cảnh báo: trùng lặp, flapping, alarm storm (mục 6.3.5 của báo cáo).

Cửa sổ storm giữ trong RAM: gateway phải chạy đúng 1 process (xem Dockerfile).
"""
import time
from collections import deque

from .config import Correlation
from .store import Store


class Correlator:
    def __init__(self, store: Store, cfg: Correlation):
        self.store = store
        self.flap_window = cfg.flap_window_seconds
        self.flap_max = cfg.flap_max_problems
        self.storm_window = cfg.storm_window_seconds
        self.storm_threshold = cfg.storm_threshold
        self.recent: deque[float] = deque()
        self.storm_summary_sent_at = 0.0

    def check_problem(self, a, ignore_open: frozenset[str] = frozenset()) -> tuple[str | None, bool]:
        """Trả về (lý do chặn hoặc None, có cần gửi tin tổng hợp storm không).

        ignore_open: event_id của phiếu OPEN không được tính là trùng (pipeline đã
        không xác minh được chúng với Zabbix và chọn gửi cảnh báo thay vì im lặng)."""
        now = time.time()

        if self.store.get_ticket(a.event_id):
            return "retry", False                       # Zabbix gửi lại cùng event
        if self.store.open_ticket_exists(a.host, a.trigger, a.event_id, ignore_open):
            return "duplicate", False                   # đã có phiếu mở cho cùng sự cố
        if self.store.count_problems(a.host, a.trigger, now - self.flap_window) >= self.flap_max:
            return "flapping", False

        self.recent.append(now)
        while self.recent and self.recent[0] < now - self.storm_window:
            self.recent.popleft()
        if len(self.recent) > self.storm_threshold:
            need_summary = now - self.storm_summary_sent_at > self.storm_window
            if need_summary:
                self.storm_summary_sent_at = now
            return "storm", need_summary

        return None, False

    def storm_size(self) -> int:
        return len(self.recent)
