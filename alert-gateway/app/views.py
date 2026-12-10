"""Trang HTML đơn giản /alerts: phiếu sự cố + nhật ký cảnh báo (tự làm mới 10s)."""
import html
from datetime import datetime

from .store import Store


def _t(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).strftime("%d/%m %H:%M:%S") if ts else "-"


def alerts_page(store: Store) -> str:
    e = html.escape
    ev_rows = "".join(
        f"<tr class='{x['status'].lower()}'><td>{_t(x['received_at'])}</td><td>{e(x['level'])}</td>"
        f"<td>{e(x['status'])}{' ⏫' if x['is_escalation'] else ''}</td><td>{e(x['host'])}</td>"
        f"<td>{e(x['trigger'])}</td><td>{e(x['suppressed'] or '')}</td><td>"
        + " ".join(f"{d['channel']}:{d['status']}({int(d['latency_ms'] or 0)}ms)" for d in x["deliveries"])
        + "</td></tr>"
        for x in store.list_events(limit=50))
    tk_rows = "".join(
        f"<tr><td>#{t['id']}</td><td>{e(t['status'])}</td><td>{e(t['level'])}</td><td>{e(t['host'])}</td>"
        f"<td>{e(t['trigger'])}</td><td>{_t(t['opened_at'])}</td><td>{_t(t['closed_at'])}</td>"
        f"<td>{int(t['duration_s'] or 0)}s</td></tr>"
        for t in store.list_tickets(limit=30))
    s = store.stats()
    lat = " · ".join(f"{c['channel']}: TB {c['avg_ms']}ms" for c in s["channel_latency_ms"]) or "-"
    return f"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="10"><title>NetGuard Alert Gateway</title>
<style>body{{font:14px system-ui;margin:24px;color:#222}}table{{border-collapse:collapse;width:100%;margin-bottom:28px}}
td,th{{border-bottom:1px solid #ddd;padding:6px 8px;text-align:left}}th{{background:#f4f4f4}}
tr.problem td:nth-child(3){{color:#c0392b;font-weight:600}}tr.resolved td:nth-child(3){{color:#27ae60;font-weight:600}}</style></head>
<body><h2>VNPT-NetGuard · Alert Gateway</h2>
<p>Phiếu đang mở: <b>{s['open_tickets']}</b> · MTTR: <b>{s['mttr_s'] or '-'}s</b> · Độ trễ gửi: {lat}</p>
<h3>Phiếu sự cố</h3><table><tr><th>Ticket</th><th>Trạng thái</th><th>Mức</th><th>Thiết bị</th><th>Sự cố</th>
<th>Mở</th><th>Đóng</th><th>Thời gian</th></tr>{tk_rows}</table>
<h3>Sự kiện cảnh báo</h3><table><tr><th>Nhận lúc</th><th>Mức</th><th>Trạng thái</th><th>Thiết bị</th><th>Sự cố</th>
<th>Lọc</th><th>Kênh gửi</th></tr>{ev_rows}</table></body></html>"""
