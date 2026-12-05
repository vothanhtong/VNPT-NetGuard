"""Chống nhiễu cảnh báo: trùng lặp, flapping, alarm storm (mục 2.4.3 & 5.1.2)."""
import time
from collections import deque

from .store import Store


class Correlator:
    def __init__(self, store: Store, cfg: dict):
        self.store = store
        self.flap_window = cfg.get("flap_window_seconds", 600)
        self.flap_max = cfg.get("flap_max_problems", 3)
        self.storm_window = cfg.get("storm_window_seconds", 60)
        self.storm_threshold = cfg.get("storm_threshold", 10)
        self.recent: deque[float] = deque()
        self.storm_summary_sent_at = 0.0

    def check_problem(self, a) -> tuple[str | None, bool]:
        """Trả về (lý do chặn hoặc None, có cần gửi tin tổng hợp storm không)."""
        now = time.time()

        if self.store.get_ticket(a.event_id):
            return "retry", False                       # Zabbix gửi lại cùng event
        if self.store.open_ticket_exists(a.host, a.trigger, a.event_id):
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
