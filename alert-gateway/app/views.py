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
    # Cùng hệ thiết kế với NOC Dashboard (static/noc.html): slate tối, Fira Sans/Fira Code
    return f"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="10"><title>NetGuard Alert Gateway</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Fira+Code:wght@500;600&family=Fira+Sans:wght@400;600;700&display=swap">
<style>:root{{--bg:#0F172A;--card:#1B2336;--line:#334155;--fg:#F8FAFC;--muted:#94A3B8;
--mono:"Fira Code",ui-monospace,Menlo,monospace}}
html{{color-scheme:dark}}
body{{font:15px/1.5 "Fira Sans",system-ui,sans-serif;margin:0;padding:20px 24px;background:var(--bg);color:var(--fg)}}
h2{{margin:0 0 4px;font-size:20px}}h3{{margin:24px 0 8px;font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}}
.sum{{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 4px}}
.sum span{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:6px 12px;color:var(--muted);font-size:13px}}
.sum b{{color:var(--fg);font-family:var(--mono)}}
a{{color:#93C5FD}}
.wrap{{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:14px}}
table{{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}}
td,th{{border-bottom:1px solid var(--line);padding:7px 10px;text-align:left;vertical-align:top}}
th{{color:var(--muted);font-weight:600;font-size:13px;background:var(--card)}}
tr:last-child td{{border-bottom:0}}tr:hover td{{background:#222B40}}
td:first-child,td:nth-child(6),td:nth-child(7){{font-family:var(--mono);font-size:13px;white-space:nowrap}}
tr.problem td:nth-child(3){{color:#FCA5A5;font-weight:700}}tr.resolved td:nth-child(3){{color:#86EFAC;font-weight:700}}</style></head>
<body><h2>VNPT-NetGuard · Alert Gateway</h2>
<div class="sum"><span>Phiếu đang mở: <b>{s['open_tickets']}</b></span><span>MTTR: <b>{s['mttr_s'] or '-'}s</b></span>
<span>Độ trễ gửi: {lat}</span><span><a href="/">← NOC Dashboard</a> · tự làm mới mỗi 10 giây</span></div>
<h3>Phiếu sự cố</h3><div class="wrap"><table><tr><th>Ticket</th><th>Trạng thái</th><th>Mức</th><th>Thiết bị</th><th>Sự cố</th>
<th>Mở</th><th>Đóng</th><th>Thời gian</th></tr>{tk_rows}</table></div>
<h3>Sự kiện cảnh báo</h3><div class="wrap"><table><tr><th>Nhận lúc</th><th>Mức</th><th>Trạng thái</th><th>Thiết bị</th><th>Sự cố</th>
<th>Lọc</th><th>Kênh gửi</th></tr>{ev_rows}</table></div></body></html>"""
